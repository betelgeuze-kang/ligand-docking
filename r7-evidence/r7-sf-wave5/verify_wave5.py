#!/usr/bin/env python3
"""Static + synthetic verification for the R7-SF Wave 5 evidence bundle.

Never calls a real scorer, loads a real CASF input, or imports the native
extension.  Mock scorers only.  Writes ``wave5-verification.json`` by default;
pass ``--check-manifest`` to validate ``FILE-SHA.tsv`` without rewriting the
verification JSON (used after the manifest is generated).
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry  # noqa: E402
from betelgeuze_engine_v2.docking.external_scoring_runner import (  # noqa: E402
    FAILED_PERSISTENCE,
)
from tests.unit.r7_sf_wave5_fixtures import (  # noqa: E402
    CANDIDATE_SET_SHA256,
    SELECTION_PATH,
    SELECTION_SHA256,
    FakeResourceMonitor,
    fixed_clock,
    make_execution_approval,
    make_request,
    mock_scorer,
)

BUNDLE_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = BUNDLE_DIR / "FILE-SHA.tsv"
SELECTION_RECORD_SHA256 = (
    "5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996"
)
SELECTED_IDS = ["1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231"]


def _sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _verify_manifest(manifest: Path = MANIFEST_PATH) -> dict[str, Any]:
    if not manifest.is_file():
        return {"status": "MISSING", "manifest": str(manifest), "entries": 0}
    lines = manifest.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "sha256\tfiles":
        raise SystemExit("FILE-SHA.tsv header must be 'sha256<TAB>files'")
    seen: set[str] = set()
    checked = 0
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 2:
            raise SystemExit(f"manifest line {number} is not sha256<TAB>path")
        digest, rel = parts
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise SystemExit(f"manifest line {number} has an invalid sha256")
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise SystemExit(f"manifest line {number} has an unsafe path: {rel}")
        if rel in seen:
            raise SystemExit(f"manifest line {number} duplicates path: {rel}")
        seen.add(rel)
        target = REPO_ROOT / rel
        if target.is_symlink() or not target.is_file():
            raise SystemExit(f"manifest line {number} is missing/non-regular: {rel}")
        if _sha_file(target) != digest:
            raise SystemExit(f"manifest line {number} digest mismatch: {rel}")
        checked += 1
    return {
        "status": "PASS",
        "manifest": str(manifest.relative_to(REPO_ROOT)),
        "manifest_sha256": _sha_file(manifest),
        "entries": checked,
    }


def _selection_checks() -> dict[str, Any]:
    payload = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
    record_sha = _sha_file(SELECTION_PATH)
    internal_sha = payload["selection_sha256"]
    ids = list(payload["candidate_ids"])
    candidate_set_sha = payload["candidate_set_sha256"]
    passed = (
        record_sha == SELECTION_RECORD_SHA256
        and internal_sha == SELECTION_SHA256
        and ids == SELECTED_IDS
        and candidate_set_sha == CANDIDATE_SET_SHA256
    )
    return {
        "status": "PASS" if passed else "MISMATCH",
        "path": str(SELECTION_PATH.relative_to(REPO_ROOT)),
        "record_sha256": record_sha,
        "selection_sha256": internal_sha,
        "candidate_ids": ids,
        "candidate_set_sha256": candidate_set_sha,
    }


def _behavior_checks() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="r7-sf-wave5-verify-") as tmp:
        root = Path(tmp)
        request, prepared, _shared = make_request(root)
        approval = make_execution_approval(request, prepared)
        scorer, calls = mock_scorer()
        factory_calls: list[object] = []

        def factory(inner_request):
            factory_calls.append(inner_request)
            return scorer

        result = entry.run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root / "ledger",
            scorer_factory=factory,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
        rows = list(result.rows)
        happy = {
            "scorer_calls": len(calls),
            "factory_calls": len(factory_calls),
            "rows": len(rows),
            "score_statuses": [row.score_status for row in rows],
            "scores": [row.score for row in rows],
            "summary": dict(result.summary),
            "result_sha256": result.result_sha256,
            "all_scored_no_inherited_score": all(
                row.score_status == "SCORED" and row.score is not None for row in rows
            ),
        }
        happy["passed"] = (
            len(calls) == 4
            and len(factory_calls) == 1
            and len(rows) == 4
            and all(row.score_status == "SCORED" for row in rows)
            and happy["all_scored_no_inherited_score"]
            and result.summary.get("requested_candidates") == 4
            and result.summary.get("attempted") == 4
            and result.summary.get("scored") == 4
            and result.summary.get("failed") == 0
            and result.summary.get("denominator_preserved") is True
        )

        blocked_factory_calls: list[object] = []

        def blocked_factory(inner_request):
            blocked_factory_calls.append(inner_request)
            return scorer

        missing_approval: dict[str, Any] = {}
        try:
            entry.run_approved_sf1_scoring(
                request,
                None,
                ledger_root=root / "ledger-blocked",
                scorer_factory=blocked_factory,
                clock=fixed_clock,
                resource_monitor=FakeResourceMonitor(),
            )
        except entry.ApprovalMissingError as exc:
            missing_approval = {
                "raised": type(exc).__name__,
                "factory_calls": len(blocked_factory_calls),
                "scorer_calls_after_block": len(calls),
                "passed": len(blocked_factory_calls) == 0,
            }
        else:
            missing_approval = {
                "raised": None,
                "factory_calls": len(blocked_factory_calls),
                "passed": False,
            }

        claims_root = root / "ledger-claims-file"
        claims_root.mkdir()
        (claims_root / "claims").write_text("not a directory", encoding="utf-8")
        f1_calls: list[object] = []

        def f1_factory(inner_request):
            f1_calls.append(inner_request)
            return scorer

        f1_check: dict[str, Any]
        try:
            entry.run_approved_sf1_scoring(
                request,
                approval,
                ledger_root=claims_root,
                scorer_factory=f1_factory,
                clock=fixed_clock,
                resource_monitor=FakeResourceMonitor(),
            )
        except Exception as exc:  # the explicit storage failure is asserted below
            message = str(exc)
            f1_check = {
                "raised": type(exc).__name__,
                "code": getattr(exc, "code", None),
                "message": message,
                "factory_calls": len(f1_calls),
                "passed": (
                    getattr(exc, "code", None) == FAILED_PERSISTENCE
                    and "APPROVAL_REUSED" not in message
                    and len(f1_calls) == 0
                ),
            }
        else:
            f1_check = {"raised": None, "passed": False}

        identity = entry.verify_scorer_identity(prepared.scorer_pin)
        identity_check = {
            "status": identity.status,
            "detail": identity.detail,
            "checks": list(identity.checks),
            "passed": identity.status in ("VERIFIED", "UNAVAILABLE"),
        }

    return {
        "happy_path": happy,
        "missing_approval": missing_approval,
        "ledger_f1_claims_file": f1_check,
        "identity_static_only": identity_check,
    }


def _static_checks() -> dict[str, Any]:
    source = (
        REPO_ROOT / "betelgeuze_engine_v2" / "docking" / "external_real_scorer_entry.py"
    )
    contract_module = (
        REPO_ROOT
        / "betelgeuze_engine_v2"
        / "docking"
        / "external_synthetic_target_context.py"
    )
    code_sha = entry.entry_module_source_sha256()
    constants = {
        "sf1_entry_contract": entry.SF1_ENTRY_CONTRACT,
        "sf1_execution_approval_contract": entry.SF1_EXECUTION_APPROVAL_CONTRACT,
        "max_calls": entry.SF1_MAX_CALLS,
        "max_wall_seconds": entry.SF1_MAX_WALL_SECONDS,
        "max_rss_bytes": entry.SF1_MAX_RSS_BYTES,
    }
    expected = {
        "sf1_entry_contract": "r7-sf1-real-scorer-entry/1.0.0",
        "sf1_execution_approval_contract": "r7-sf1-execution-approval/1.0.0",
        "max_calls": 4,
        "max_wall_seconds": 300.0,
        "max_rss_bytes": 4 * 1024**3,
    }
    native_imported = any(
        name.startswith("betelgeuze_engine_v2_native") for name in sys.modules
    )
    return {
        "entry_source_path": str(source.relative_to(REPO_ROOT)),
        "entry_source_sha256": _sha_file(source),
        "entry_module_source_sha256": code_sha,
        "entry_source_sha_matches": _sha_file(source) == code_sha,
        "synthetic_context_source_path": str(contract_module.relative_to(REPO_ROOT)),
        "synthetic_context_source_sha256": _sha_file(contract_module),
        "constants": constants,
        "constants_match": constants == expected,
        "native_extension_imported": native_imported,
        "scorer_v1_imported_by_package_init": (
            "betelgeuze_engine_v2.docking.scorer_v1" in sys.modules
        ),
        "scorer_instantiated_or_called_during_verification": False,
        "note": (
            "static hashes and constant checks; the only scorer used in behavior "
            "checks is the synthetic mock scorer from tests/unit/"
            "r7_sf_wave5_fixtures.py"
        ),
    }


def main() -> int:
    if "--check-manifest" in sys.argv:
        print(
            json.dumps(
                _verify_manifest(), indent=2, sort_keys=True, allow_nan=False
            )
        )
        return 0
    native_imported = any(
        name.startswith("betelgeuze_engine_v2_native") for name in sys.modules
    )
    if native_imported:
        raise SystemExit("native extension was imported; verification aborted")
    static = _static_checks()
    selection = _selection_checks()
    behavior = _behavior_checks()
    manifest = (
        _verify_manifest()
        if MANIFEST_PATH.is_file()
        else {"status": "NOT_GENERATED_YET", "entries": 0}
    )
    all_passed = (
        static["entry_source_sha_matches"]
        and static["constants_match"]
        and not static["native_extension_imported"]
        and selection["status"] == "PASS"
        and behavior["happy_path"]["passed"]
        and behavior["missing_approval"]["passed"]
        and behavior["ledger_f1_claims_file"]["passed"]
        and behavior["identity_static_only"]["passed"]
        and manifest["status"] in ("PASS", "NOT_GENERATED_YET")
    )
    document = {
        "schema": "r7-sf-wave5-verification/1.0.0",
        "status": "SF1_EXECUTABLE_READY_FOR_REVIEW",
        "scope": {
            "wave": "5",
            "real_scorer_calls": 0,
            "real_casf_inputs_loaded": False,
            "minimization_or_docking": False,
            "approval_issued": False,
            "real_scoring_status": "PENDING APPROVAL / HOLD",
            "synthetic_fixtures_only": True,
        },
        "static": static,
        "selection": selection,
        "behavior_mock_only": behavior,
        "manifest": manifest,
        "all_checks_passed": all_passed,
        "scorer_instantiated_or_called_during_verification": False,
        "scorer_v1_loaded_by_package_import": (
            "betelgeuze_engine_v2.docking.scorer_v1" in sys.modules
        ),
    }
    output = BUNDLE_DIR / "wave5-verification.json"
    positional = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
    if positional:
        output = Path(positional[0])
    output.write_text(
        json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(document, indent=2, sort_keys=True, allow_nan=False))
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
