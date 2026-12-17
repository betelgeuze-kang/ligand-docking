#!/usr/bin/env python3
"""Wave 4 synthetic verification (no real scorer call, no CASF input load).

Checks:
- the persistent single-use call ledger survives a process restart and replays
  are rejected from disk;
- the real-scorer input-preparation path uses synthetic file pins and produces
  independent original/successor inputs with no inherited score;
- actual native extension file identity is recorded by hashing bytes only
  (no native/scorer import).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import site
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (  # noqa: E402
    NativeExtensionIdentityPin,
    ScorerBackendReceiptBinding,
    ScorerIdentityPin,
    prepare_candidate_scoring_inputs,
    prepare_target_scoring_inputs,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (  # noqa: E402
    REAL_SCORER_MODULE,
    REAL_SCORER_QUALNAME,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (  # noqa: E402
    SharedExternalScoringContextRegistry,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (  # noqa: E402
    APPROVAL_REUSED,
    ExternalScoringRunner,
    PersistentScoringCallLedger,
    ScoringRunnerError,
)
from tests.unit.r7_sf_wave3_fixtures import (  # noqa: E402
    batch_for,
    four_candidates,
    make_approval,
    make_mock_scorer,
    synthetic_facts,
    target_context_inputs,
    wave3_context,
)

SHA_B = "b" * 64
SHA_D = "d" * 64
SHA_F = "f" * 64


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _synthetic_pin(tmp_path: Path, context):
    source = tmp_path / "synthetic_scorer_v1.py"
    source.write_bytes(b"# synthetic scorer source for wave4 verification\n")
    extension = tmp_path / "betelgeuze_engine_v2_native.synthetic.so"
    extension.write_bytes(b"synthetic native extension bytes")
    cargo = tmp_path / "Cargo.lock"
    cargo.write_bytes(b"synthetic cargo lock bytes\n")
    native = NativeExtensionIdentityPin.from_files(
        extension_path=extension,
        cargo_lock_path=cargo,
        backend_version="0.0.0-synthetic",
        rustc_version="rustc synthetic",
        target_triple="x86_64-unknown-linux-gnu",
        build_flags=("profile=synthetic",),
    )
    receipt = ScorerBackendReceiptBinding.from_native_pin(
        native,
        implementation_source_sha256=_sha(source.read_bytes()),
        options_fingerprint_sha256=SHA_D,
    )
    pin = ScorerIdentityPin(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        scorer_module=REAL_SCORER_MODULE,
        scorer_qualname=REAL_SCORER_QUALNAME,
        scorer_source_path=str(source),
        implementation_source_sha256=_sha(source.read_bytes()),
        scorer_config_sha256=context.scorer_config_sha256,
        scorer_context_fingerprint_sha256=SHA_F,
        backend_id="wave4-synthetic-backend",
        native_extension=native,
        backend_receipt=receipt,
    )
    return pin


def runner_now():
    from datetime import datetime, timezone

    return datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def _persistent_ledger_check(root: Path, context, prepared):
    ledger = PersistentScoringCallLedger(root / "ledger")
    candidates = four_candidates(context)
    batch = batch_for(context, candidates)
    approval = make_approval(
        batch,
        prepared.scorer_binding,
        scope="SF-0",
        max_calls=4,
        approval_id="wave4-verify-approval",
    )
    runner = ExternalScoringRunner(
        context=context,
        binding=prepared.scorer_binding,
        facts=synthetic_facts(context),
        ledger=ledger,
    )
    result = runner.run_sf0(
        approval, batch, scorer=make_mock_scorer(context, prepared.scorer_binding), now=runner_now()
    )
    claimed = ledger.is_consumed(approval.approval_digest_sha256)
    # A fresh ledger instance models a restarted process reading only disk.
    resumed = PersistentScoringCallLedger(root / "ledger")
    replay_rejected = False
    replay_code = None
    try:
        resumed.claim_approval(approval, run_id=result.run_id, now=runner_now())
    except ScoringRunnerError as exc:
        replay_rejected = True
        replay_code = exc.code
    states = resumed.state_counts(approval.approval_digest_sha256)
    failure_classes = resumed.failure_class_counts(approval.approval_digest_sha256)
    snapshot = resumed.snapshot()
    return {
        "rows": len(result.rows),
        "requested": result.summary()["requested"],
        "denominator_preserved": result.summary()["denominator_preserved"],
        "call_attempted": result.summary()["call_attempted"],
        "real_scorer_called": result.summary()["real_scorer_called"],
        "claim_persisted": claimed,
        "replay_rejected_after_restart": replay_rejected,
        "replay_error_code": replay_code,
        "replay_is_approval_reused": replay_code == APPROVAL_REUSED,
        "entries_reloaded": snapshot["entry_count"],
        "used_approvals_reloaded": snapshot["used_approval_count"],
        "state_counts": states,
        "failure_class_counts": failure_classes,
    }


def _input_check(root: Path, context):
    pin = _synthetic_pin(root, context)
    registry = SharedExternalScoringContextRegistry()
    inputs = target_context_inputs(context)
    prepared = prepare_target_scoring_inputs(
        context.target_id,
        loader=lambda target_id: inputs,
        registry=registry,
        scorer_pin=pin,
    )
    candidates = prepare_candidate_scoring_inputs(
        four_candidates(context), prepared
    )
    return {
        "pin_verified": pin.verify() is pin,
        "target_context_reused": prepared.context is registry.get(context.target_id),
        "candidate_count": len(candidates),
        "independent_records": all(
            "score" not in item.to_dict() and "parent" not in item.to_dict()
            for item in candidates
        ),
        "shared_target_identity": len(
            {item.context_fingerprint_sha256 for item in candidates}
        )
        == 1,
        "shared_binding_identity": len(
            {item.scorer_binding_sha256 for item in candidates}
        )
        == 1,
        "original_and_successor_distinct": len(
            {item.candidate_id for item in candidates}
        )
        == 4,
        "no_inherited_score": all(
            (item.source_kind == "ORIGINAL_POSE" and item.source_receipt_sha256 is None)
            or (item.source_kind == "SUCCESSOR" and item.source_receipt_sha256 is not None)
            for item in candidates
        ),
    }


def _static_native_evidence():
    site_dirs = list(site.getsitepackages())
    try:
        user_site = site.getusersitepackages()
    except Exception:  # pragma: no cover - defensive for unusual site configs
        user_site = ""
    if isinstance(user_site, str):
        if user_site:
            site_dirs.append(user_site)
    else:
        site_dirs.extend(str(path) for path in user_site)
    extension = None
    for base in site_dirs:
        matches = sorted(
            Path(base).glob("betelgeuze_engine_v2_native/betelgeuze_engine_v2_native*.so")
        )
        if matches:
            extension = matches[0]
            break
    cargo_lock = REPO_ROOT / "rust_engine_v2" / "Cargo.lock"
    scorer_source = REPO_ROOT / "betelgeuze_engine_v2" / "docking" / "scorer_v1.py"
    evidence = {
        "extension_path": str(extension) if extension else None,
        "extension_sha256": _sha_file(extension) if extension and extension.is_file() else None,
        "cargo_lock_path": str(cargo_lock),
        "cargo_lock_sha256": _sha_file(cargo_lock) if cargo_lock.is_file() else None,
        "scorer_source_path": str(scorer_source),
        "scorer_source_sha256": (
            _sha_file(scorer_source) if scorer_source.is_file() else None
        ),
        "native_extension_imported": "betelgeuze_engine_v2_native" in sys.modules,
        "scorer_v1_imported_by_package_init": (
            "betelgeuze_engine_v2.docking.scorer_v1" in sys.modules
        ),
        "scorer_instantiated_or_called": False,
        "note": (
            "static file hashes only; build receipt/config pin fields are "
            "supplied by the approval package, not inferred by importing"
        ),
    }
    evidence["all_static_files_present"] = all(
        evidence[key]
        for key in (
            "extension_sha256",
            "cargo_lock_sha256",
            "scorer_source_sha256",
        )
    )
    return evidence


def main() -> int:
    # Importing any betelgeuze_engine_v2.docking submodule executes the
    # package __init__, which imports scorer_v1; that is an import only, not a
    # scorer instantiation or call. The static native pin code itself never
    # resolves or imports the scorer module.
    if "betelgeuze_engine_v2_native" in sys.modules:
        raise SystemExit("native extension was imported; verification aborted")
    context = wave3_context(
        scorer_id="betelgeuze.engine_v2_chemistry_pose_scorer",
        scorer_version="1.0.0",
        scorer_config_sha256=SHA_B,
    )
    with tempfile.TemporaryDirectory(prefix="r7-sf-wave4-verify-") as tmp:
        root = Path(tmp)
        pin = _synthetic_pin(root, context)
        registry = SharedExternalScoringContextRegistry()
        inputs = target_context_inputs(context)
        prepared = prepare_target_scoring_inputs(
            context.target_id,
            loader=lambda target_id: inputs,
            registry=registry,
            scorer_pin=pin,
        )
        ledger_check = _persistent_ledger_check(root, context, prepared)
        input_check = _input_check(root, context)
    native = _static_native_evidence()
    document = {
        "schema": "r7-sf-wave4-verification/1.0.0",
        "scope": {
            "wave": "4",
            "real_scorer_calls": 0,
            "real_casf_inputs_loaded": False,
            "minimization_or_docking": False,
            "approval_issued": False,
            "real_scoring_status": "HOLD",
            "synthetic_fixtures_only": True,
        },
        "persistent_ledger": ledger_check,
        "input_preparation": input_check,
        "native_identity_static": native,
        "scorer_instantiated_or_called_during_verification": False,
        "scorer_v1_loaded_by_package_import": (
            "betelgeuze_engine_v2.docking.scorer_v1" in sys.modules
        ),
    }
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        Path(__file__).resolve().parent / "wave4-verification.json"
    )
    output.write_text(
        json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(document, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
