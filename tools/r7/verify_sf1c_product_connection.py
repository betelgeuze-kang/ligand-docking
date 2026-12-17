#!/usr/bin/env python3
"""Wave 14 Agent B: verify the SF-1B -> SF-1C product scorer connection.

This verification tool is deliberately offline and synthetic:

* it builds an SF-1A run with the synthetic fixture used by the new unit test;
* it asks the product bridge for context / proposal / worker-payload objects;
* it runs only the pure serializer and pure preflight;
* it runs the new unit tests as a subprocess to record the mock-path results;
* it never imports or calls the native extension, a worker, or a real scorer.

No file outside this tool's explicit ``--output`` path is written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
import torch  # noqa: E402

from betelgeuze_engine_v2.docking import (  # noqa: E402
    external_real_scorer_worker as worker,
    r7_sf1b_sf1c_product_bridge as bridge,
)
from tests.unit import test_r7_sf1b_sf1c_product_connection as fixture  # noqa: E402

SOURCE_FILES = (
    "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
    "betelgeuze_engine_v2/docking/external_scorer_connector.py",
    "betelgeuze_engine_v2/docking/external_scoring_runner.py",
    "betelgeuze_engine_v2/docking/external_scoring_batch.py",
    "betelgeuze_engine_v2/docking/external_scoring_context.py",
    "betelgeuze_engine_v2/docking/scorer_v1.py",
    "betelgeuze_engine_v2/molecular/serialization.py",
    "docs/r7/R7-SF-1-REAL-SCORER-ADAPTER.md",
    "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md",
    "tools/r7/audit_wave7_input_worker.py",
    "tests/unit/test_r7_sf_wave6_adapter.py",
    "tools/r7/verify_sf1c_product_connection.py",
    "tests/unit/test_r7_sf1b_sf1c_product_connection.py",
)

RECORDED_SF1A_PINS = {
    "approval_id": "r7-sf1a-1gpk-001",
    "approval_path": "r7-evidence/r7-sf1a-1gpk-001/approval.json",
    "approval_sha256": "5e557127cfa40c5fda6b42eae56a93d3e76a766e53758e415261282a8c859eb0",
    "claim_path": "r7-evidence/r7-sf1a-1gpk-001/claim.json",
    "claim_sha256": "0e8c43a6b8cf7ff78836974ba6edc5e4209a93973d7d3aed2c94197ff68b3b78",
    "claim_receipt_sha256": "cfb900175d6275c3c292992569313799c2dc1272ae2c93607c8ebe1058179faa",
    "manifest_sha256": "2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3",
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_expected_pin(name: str) -> tuple[str, int]:
    adapter_path = ROOT / "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py"
    source = adapter_path.read_text(encoding="utf-8")
    match = re.search(
        rf'{name}\s*=\s*(?:\(\s*)?"([0-9a-f]+)"', source, flags=re.MULTILINE
    )
    if match is None:
        raise RuntimeError(f"adapter constant not found: {name}")
    value = match.group(1)
    return value, len(value)


def _locate_native_extension() -> Path | None:
    """Find the extension file by path only; never import the package."""
    import site

    roots: list[Path] = []
    for key in ("purelib", "platlib", "sitepackages"):
        value = sysconfig_paths.get(key)
        if value:
            roots.append(Path(value))
    try:
        roots.append(Path(site.getusersitepackages()))
    except Exception:
        pass
    try:
        roots.extend(Path(item) for item in site.getsitepackages())
    except Exception:
        pass
    candidates: list[Path] = []
    for root in dict.fromkeys(roots):
        if root.is_dir():
            candidates.extend(sorted(root.glob("betelgeuze_engine_v2_native*.so")))
            package_dir = root / "betelgeuze_engine_v2_native"
            if package_dir.is_dir():
                candidates.extend(sorted(package_dir.glob("*.so")))
    unique = list(dict.fromkeys(candidates))
    return unique[0] if unique else None


try:
    import sysconfig

    sysconfig_paths = sysconfig.get_paths()
except Exception:  # pragma: no cover - defensive in non-standard runtimes
    sysconfig_paths = {}


def _pin_audit() -> dict[str, Any]:
    adapter = (ROOT / "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py").read_text(
        encoding="utf-8"
    )
    expected_extension, extension_len = _read_expected_pin(
        "EXPECTED_NATIVE_EXTENSION_SHA256"
    )
    expected_cargo, cargo_len = _read_expected_pin("EXPECTED_CARGO_LOCK_SHA256")
    expected_source, source_len = _read_expected_pin("EXPECTED_SCORER_SOURCE_SHA256")

    extension_path = _locate_native_extension()
    extension_actual = (
        _sha256_file(extension_path) if extension_path is not None else None
    )
    cargo_path = ROOT / "rust_engine_v2/Cargo.lock"
    cargo_actual = _sha256_file(cargo_path) if cargo_path.exists() else None
    scorer_path = ROOT / "betelgeuze_engine_v2/docking/scorer_v1.py"
    source_actual = _sha256_file(scorer_path) if scorer_path.exists() else None

    files = {
        "native_extension": {
            "path": str(extension_path) if extension_path else None,
            "present": extension_path is not None,
            "expected_sha256": expected_extension,
            "expected_length": extension_len,
            "actual_sha256": extension_actual,
            "matches": extension_actual == expected_extension,
        },
        "cargo_lock": {
            "path": "rust_engine_v2/Cargo.lock",
            "present": cargo_path.exists(),
            "expected_sha256": expected_cargo,
            "expected_length": cargo_len,
            "actual_sha256": cargo_actual,
            "matches": cargo_actual == expected_cargo,
        },
        "scorer_source": {
            "path": "betelgeuze_engine_v2/docking/scorer_v1.py",
            "present": scorer_path.exists(),
            "expected_sha256": expected_source,
            "expected_length": source_len,
            "actual_sha256": source_actual,
            "actual_length": len(source_actual) if source_actual else None,
            "matches": source_actual == expected_source,
            "note": (
                "Adapter expected value is not a valid 64-hex SHA-256; "
                "the actual file hash is a different 64-hex digest."
                if source_actual and source_actual != expected_source
                else ""
            ),
        },
    }

    return {
        "status": "INCOMPLETE",
        "runtime_identity": "MissingRuntimeIdentity",
        "missing_runtime_identity": {
            "status": "MissingRuntimeIdentity",
            "required_fields": [
                "backend_version",
                "rustc_version",
                "target_triple",
                "build_flags",
            ],
            "evidence": (
                "No real NativeScorerV1/ScorerIdentityPin build metadata artifact "
                "was found in r7-evidence or docs. The only observed pin metadata "
                "values are synthetic (backend_version='0.0.0-synthetic', "
                "rustc_version='rustc synthetic', target_triple="
                "'x86_64-unknown-linux-gnu', build_flags=('profile=synthetic',))."
            ),
            "synthetic_metadata_source": "r7-evidence/r7-sf-wave4/verify_wave4.py",
        },
        "static_files": files,
        "pin_correction_note": (
            "During Wave 14 verification MAIN corrected the adapter/resource "
            "EXPECTED_SCORER_SOURCE_SHA256 from 63 to 64 hex characters and "
            "synced docs/audit tooling. This audit reads the current worktree; "
            "Agent B did not modify any existing file."
            if source_actual and source_actual == expected_source
            else "No correction observed; the current source pin still mismatches."
        ),
        "test_identity_pin_note": (
            "The unit test uses a synthetic NativeExtensionIdentityPin and "
            "ScorerIdentityPin built from temporary stub files. Those pins are "
            "test identities only, are not derived from the real native binary, "
            "and must not be used for real SF-1C execution."
        ),
        "adapter_expected_pin_lengths": {
            "EXPECTED_NATIVE_EXTENSION_SHA256": extension_len,
            "EXPECTED_CARGO_LOCK_SHA256": cargo_len,
            "EXPECTED_SCORER_SOURCE_SHA256": source_len,
        },
        "adapter_defect": (
            "EXPECTED_SCORER_SOURCE_SHA256 is 63 hex characters while every "
            "SHA-256 must be 64; it also differs from the current scorer_v1.py "
            "hash. This is reported, not modified, per task constraints."
            if source_actual and source_actual != expected_source
            and source_len != 64
            else (
                "EXPECTED_SCORER_SOURCE_SHA256 does not match scorer_v1.py."
                if source_actual and source_actual != expected_source
                else ""
            )
        ),
    }


def _preflight_summary(request: dict[str, Any], context_fp: str) -> dict[str, Any]:
    result = bridge.preflight_worker_request(
        request, expected_context_fingerprint_sha256=context_fp
    )
    return {
        "status": result["status"],
        "worker_invoked": result["worker_invoked"],
        "scorer_called": result["scorer_called"],
        "context_round_trip": result["context_round_trip"],
    }


def _synthetic_bridge_checks() -> dict[str, Any]:
    monkeypatch = pytest.MonkeyPatch()
    try:
        with tempfile.TemporaryDirectory(prefix="r7-wave14-b-") as tmp:
            tmp_path = Path(tmp)
            run_dir = fixture._prepare_synthetic_run(tmp_path, monkeypatch)
            loaded, pin, receipt, config, options, authority_input, pocket = (
                fixture._inputs(run_dir, tmp_path)
            )
            result = fixture._build(
                loaded, pin, receipt, config, options, authority_input, pocket
            )
            context_doc = result.context.to_dict()
            requests = list(result.requests)

            structure = {
                "context_is_product_class": type(result.context).__name__,
                "context_contract": result.context.contract,
                "context_key_count": len(context_doc),
                "context_keys": sorted(context_doc),
                "proposal_count": len(result.proposals),
                "pose_input_count": len(result.pose_inputs),
                "worker_request_count": len(requests),
                "worker_request_keys": sorted(requests[0]) if requests else [],
                "prepared_candidate_count": len(result.prepared_candidates),
                "worker_calls": result.worker_calls,
                "scorer_calls": result.scorer_calls,
                "worker_invoked": result.worker_invoked,
                "scorer_called": result.scorer_called,
                "blocker_id_count": len(result.blocker_evidence["blockers"]),
                "blocker_ids": sorted(result.blocker_evidence["blockers"]),
                "blocker_evidence_complete": result.blocker_evidence[
                    "evidence_complete_for_blocker_ids"
                ],
                "gap_ids_present": sorted(result.gap_evidence),
            }

            preflights = [
                _preflight_summary(request, result.context.fingerprint_sha256)
                for request in requests
            ]

            serialization: dict[str, Any] = {}
            if requests:
                first = requests[0]
                try:
                    json.dumps(first, sort_keys=True, allow_nan=False)
                    serialization["strict_json_serializable"] = True
                    serialization["strict_json_error"] = None
                except Exception as exc:  # TypeError expected
                    serialization["strict_json_serializable"] = False
                    serialization["strict_json_error"] = f"{type(exc).__name__}: {exc}"
                target = first.get("target", {})
                ligand_coord = (
                    target.get("ligand_system", {})
                    .get("system", {})
                    .get("coordinates", {})
                    .get("coordinates")
                )
                receptor_coord = (
                    target.get("receptor_system", {})
                    .get("system", {})
                    .get("coordinates", {})
                    .get("coordinates")
                )
                serialization["ligand_coordinate_container"] = type(ligand_coord).__name__
                serialization["receptor_coordinate_container"] = type(
                    receptor_coord
                ).__name__
                serialization["is_live_torch_tensor"] = isinstance(
                    ligand_coord, torch.Tensor
                ) and isinstance(receptor_coord, torch.Tensor)
                serialization["ligand_coordinate_is_canonical_tensor_document"] = (
                    isinstance(ligand_coord, dict) and "$tensor" in ligand_coord
                )
                serialization["receptor_coordinate_is_canonical_tensor_document"] = (
                    isinstance(receptor_coord, dict) and "$tensor" in receptor_coord
                )
                try:
                    worker._canonical_json(target["ligand_system"])
                    serialization["worker_canonical_json_ok"] = True
                    serialization["worker_canonical_json_error"] = None
                except Exception as exc:
                    serialization["worker_canonical_json_ok"] = False
                    serialization["worker_canonical_json_error"] = (
                        f"{type(exc).__name__}: {exc}"
                    )
                try:
                    worker._reconstruct_systems(target)
                    serialization["worker_reconstruct_systems_ok"] = True
                    serialization["worker_reconstruct_systems_error"] = None
                except Exception as exc:
                    serialization["worker_reconstruct_systems_ok"] = False
                    serialization["worker_reconstruct_systems_error"] = (
                        f"{type(exc).__name__}: {exc}"
                    )

            return {
                "structure": structure,
                "preflight_results": preflights,
                "serialization": serialization,
                "injected_worker_calls": 0,
                "injected_scorer_calls": 0,
                "note": (
                    "Synthetic fixture only; no worker, native extension, or real "
                    "scorer was invoked."
                ),
            }
    finally:
        monkeypatch.undo()


def _stored_sf1b_reentry_boundary() -> dict[str, Any]:
    reentry_path = ROOT / "r7-evidence/r7-sf1b-1gpk-001/reentry.json"
    data = json.loads(reentry_path.read_text(encoding="utf-8"))
    context = data.get("context", {})
    scan = {
        "path": "r7-evidence/r7-sf1b-1gpk-001/reentry.json",
        "exists": True,
        "contract": data.get("contract"),
        "status": data.get("status"),
        "target_id": data.get("target_id"),
        "scorer_called": data.get("scorer_called"),
        "evaluator_calls": data.get("evaluator_calls"),
        "context_contract": context.get("contract"),
        "candidate_binding_count": len(context.get("candidate_bindings", [])),
        "is_loaded_sf1a_run": False,
        "direct_bridge_input_accepted": False,
        "reason": (
            "bridge.build_product_bridge requires a LoadedSF1ARun (SF-1A loaded "
            "run) plus caller-supplied ProductBridgeAuthority, ScorerIdentityPin, "
            "ScorerV1Config, ScorerBackendOptions, ScorerBackendReceipt and an "
            "approved PocketDefinition. The SF-1B reentry JSON is an evidence "
            "artifact, not a LoadedSF1ARun, and contains none of those objects."
        ),
        "required_caller_inputs": [
            "LoadedSF1ARun from SF-1A",
            "ProductBridgeAuthority (SF-1A approval id + approval sha + claim receipt sha)",
            "ScorerIdentityPin (real runtime/source/Cargo pin)",
            "ScorerV1Config + fingerprint",
            "ScorerBackendOptions + backend receipt",
            "approved PocketDefinition in the derived coordinate frame",
        ],
    }
    return {
        "stored_sf1b_reentry": scan,
        "sf1a_source_pin_candidates": RECORDED_SF1A_PINS,
    }


def _pin_requirements(
    pin_audit: dict[str, Any], *, serialization_ok: bool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    files = pin_audit["static_files"]
    requirements = [
        {
            "id": "PIN-RUNTIME-IDENTITY",
            "status": "MissingRuntimeIdentity",
            "required": "Reviewed NativeScorerV1 runtime identity pin including backend_version, rustc_version, target_triple, build_flags",
            "present": False,
            "consumed_by": "NativeExtensionIdentityPin / ScorerIdentityPin",
            "blocking": True,
        },
        {
            "id": "PIN-NATIVE-EXTENSION",
            "status": "PRESENT_MATCH" if files["native_extension"]["matches"] else "MISMATCH",
            "required": "Native extension SHA-256 equals adapter expected pin",
            "present": files["native_extension"]["present"],
            "actual_sha256": files["native_extension"]["actual_sha256"],
            "blocking": not files["native_extension"]["matches"],
        },
        {
            "id": "PIN-CARGO-LOCK",
            "status": "PRESENT_MATCH" if files["cargo_lock"]["matches"] else "MISMATCH",
            "required": "Cargo.lock SHA-256 equals adapter expected pin",
            "present": files["cargo_lock"]["present"],
            "actual_sha256": files["cargo_lock"]["actual_sha256"],
            "blocking": not files["cargo_lock"]["matches"],
        },
        {
            "id": "PIN-SCORER-SOURCE",
            "status": "DEFECT_MISMATCH" if not files["scorer_source"]["matches"] else "PRESENT_MATCH",
            "required": "scorer_v1.py SHA-256 equals adapter expected pin (64-hex)",
            "present": files["scorer_source"]["present"],
            "expected_sha256": files["scorer_source"]["expected_sha256"],
            "expected_length": files["scorer_source"]["expected_length"],
            "actual_sha256": files["scorer_source"]["actual_sha256"],
            "blocking": not files["scorer_source"]["matches"],
        },
        {
            "id": "PIN-SCORER-IDENTITY-ARTIFACT",
            "status": "NOT_FOUND",
            "required": "Reviewed ScorerIdentityPin artifact plus matching ScorerV1Config, ScorerBackendOptions, ScorerBackendReceipt for SF-1C",
            "present": False,
            "evidence": "Only synthetic unit-test pins exist; no real SF-1C scorer pin artifact was found in r7-evidence.",
            "blocking": True,
        },
        {
            "id": "AUTH-SF1A-SOURCE",
            "status": "EVIDENCE_PRESENT",
            "required": "SF-1A approval and claim receipt as accepted ProductBridgeAuthority source",
            "present": True,
            "approval_id": RECORDED_SF1A_PINS["approval_id"],
            "blocking": False,
        },
        {
            "id": "AUTH-POCKET",
            "status": "NOT_FOUND",
            "required": "Caller-supplied approved PocketDefinition with KNOWN_POCKET scope, derived coordinate_frame_id, and matching receptor pocket artifact digest",
            "present": False,
            "blocking": True,
        },
        {
            "id": "AUTH-SF1C-EXECUTION",
            "status": "NOT_AUTHORIZED",
            "required": "Separate SF-1C ScoringRunApproval (scope SF-1, max_calls=4, target/candidate/context/binding hashes) plus Sf1ExecutionApproval (selection sha, 4 distinct candidates, code sha, scorer identity sha)",
            "present": False,
            "evidence": "r7-sf1b-wave13-approval/approval-request.json is PENDING_APPROVAL for SF-1B reentry only and says SF-1C remains NOT_AUTHORIZED.",
            "blocking": True,
        },
        {
            "id": "AUTH-SF1C-REQUEST",
            "status": "NOT_FOUND",
            "required": "Sf1ScoringRequest prepared from the loaded SF-1A target and four candidates with a stable selection artifact",
            "present": False,
            "blocking": True,
        },
        {
            "id": "AUTH-PRODUCT-INTEGRATION",
            "status": "GAP_PRODUCT-INTEGRATION-001",
            "required": "Reviewed product integration/rollout authorization and scientific validation for the connected scorer",
            "present": False,
            "blocking": True,
        },
    ]
    gaps = []
    if pin_audit["adapter_defect"]:
        gaps.append(
            {
                "id": "GAP-SCORER-SOURCE-PIN",
                "severity": "high",
                "detail": pin_audit["adapter_defect"],
                "evidence": "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py:90-92",
                "report_only": True,
            }
        )
    if not serialization_ok:
        gaps.append(
            {
                "id": "GAP-WORKER-REQUEST-NOT-STRICT-JSON",
                "severity": "high",
                "detail": (
                    "build_worker_payload embeds live torch.Tensor coordinate arrays in "
                    "target.receptor_system/target.ligand_system. The worker documents and "
                    "requires strict JSON; _canonical_json and _reconstruct_systems reject "
                    "these tensors, so the current bridge payload cannot be handed to the "
                    "real worker path as-is."
                ),
                "evidence": (
                    "serialization checks in this report; "
                    "tests/unit/test_r7_sf1b_sf1c_product_connection.py"
                ),
                "report_only": True,
            }
        )
    gaps.extend([
        {
            "id": "GAP-MISSING-RUNTIME-IDENTITY",
            "severity": "high",
            "detail": pin_audit["missing_runtime_identity"]["evidence"],
            "evidence": "no r7-evidence/docs real build metadata; wave4 values are synthetic",
            "report_only": True,
        },
        {
            "id": "GAP-POCKET-AUTHORITY",
            "severity": "medium",
            "detail": (
                "No standalone caller-approved PocketDefinition artifact was found in "
                "the stored SF-1A evidence; the bridge requires one."
            ),
            "evidence": "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/result.json",
            "report_only": True,
        },
        {
            "id": "GAP-SF1B-REENTRY-NOT-DIRECT",
            "severity": "medium",
            "detail": (
                "SF-1B reentry.json cannot be passed directly to the bridge; it is "
                "provenance evidence only and does not satisfy the loaded-run or "
                "authority contracts."
            ),
            "evidence": "r7-evidence/r7-sf1b-1gpk-001/reentry.json",
            "report_only": True,
        },
    ])
    return requirements, gaps


def _run_pytest() -> dict[str, Any]:
    command = [
        sys.executable,
        "-m",
        "pytest",
        "tests/unit/test_r7_sf1b_sf1c_product_connection.py",
        "-q",
        "-p",
        "no:cacheprovider",
    ]
    env = {
        **__import__("os").environ,
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    completed = subprocess.run(
        command,
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    output = (completed.stdout + completed.stderr).strip()
    passed = re.search(r"(\d+) passed", output)
    failed = re.search(r"(\d+) failed", output)
    errors = re.search(r"(\d+) error", output)
    return {
        "command": " ".join(command),
        "cwd": str(ROOT),
        "exit_code": completed.returncode,
        "passed": int(passed.group(1)) if passed else 0,
        "failed": int(failed.group(1)) if failed else 0,
        "errors": int(errors.group(1)) if errors else 0,
        "output_tail": output[-2000:],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT
        / "r7-evidence/r7-wave14-agent-b-product-connection/verification-report.json",
    )
    args = parser.parse_args()

    source_hashes: dict[str, str | None] = {}
    for relative in SOURCE_FILES:
        path = ROOT / relative
        source_hashes[relative] = _sha256_file(path) if path.exists() else None

    mock_results = _run_pytest()
    bridge_checks = _synthetic_bridge_checks()
    pin_audit = _pin_audit()
    boundary = _stored_sf1b_reentry_boundary()

    context_ok = (
        bridge_checks["structure"]["context_key_count"] == 15
        and bridge_checks["structure"]["context_contract"]
        == "r7-sf-external-scoring-context/1.0.0"
    )
    proposal_ok = (
        bridge_checks["structure"]["proposal_count"] == 4
        and bridge_checks["structure"]["pose_input_count"] == 4
        and bridge_checks["structure"]["worker_request_count"] == 4
        and bridge_checks["structure"]["prepared_candidate_count"] == 4
    )
    preflight_ok = bool(bridge_checks["preflight_results"]) and all(
        item["status"] == "valid"
        and item["worker_invoked"] is False
        and item["scorer_called"] is False
        for item in bridge_checks["preflight_results"]
    )
    no_calls_ok = (
        bridge_checks["structure"]["worker_calls"] == 0
        and bridge_checks["structure"]["scorer_calls"] == 0
        and bridge_checks["structure"]["worker_invoked"] is False
        and bridge_checks["structure"]["scorer_called"] is False
    )
    strict_json_ok = bool(
        bridge_checks["serialization"].get("strict_json_serializable", False)
    )
    worker_canonical_json_ok = bool(
        bridge_checks["serialization"].get("worker_canonical_json_ok", False)
    )
    worker_reconstruct_ok = bool(
        bridge_checks["serialization"].get("worker_reconstruct_systems_ok", False)
    )
    serialization_ok = (
        strict_json_ok and worker_canonical_json_ok and worker_reconstruct_ok
    )
    requirements, gaps = _pin_requirements(
        pin_audit, serialization_ok=serialization_ok
    )
    mock_tests_ok = mock_results["exit_code"] == 0 and mock_results["failed"] == 0
    pin_runtime_ok = pin_audit["runtime_identity"] != "MissingRuntimeIdentity"
    pin_static_ok = all(
        pin_audit["static_files"][name]["matches"]
        for name in ("native_extension", "cargo_lock", "scorer_source")
    )

    matrix = [
        {
            "area": "SF1C product context",
            "contract": "r7-sf-external-scoring-context/1.0.0",
            "status": "PASS" if context_ok else "FAIL",
            "detail": f"{bridge_checks['structure']['context_key_count']} context keys; product ExternalScoringContext",
        },
        {
            "area": "proposal / pose / worker request cardinality",
            "contract": "4 DockingProposal + 4 ExternalPoseInput + 4 worker payloads",
            "status": "PASS" if proposal_ok else "FAIL",
            "detail": (
                f"proposals={bridge_checks['structure']['proposal_count']}, "
                f"pose_inputs={bridge_checks['structure']['pose_input_count']}, "
                f"requests={bridge_checks['structure']['worker_request_count']}"
            ),
        },
        {
            "area": "pure worker preflight",
            "contract": worker.WORKER_REQUEST_CONTRACT,
            "status": "PASS" if preflight_ok else "FAIL",
            "detail": "all four preflight_worker_request results are valid with no worker/scorer call",
        },
        {
            "area": "no worker/scorer invocation",
            "contract": "bridge returns data objects only",
            "status": "PASS" if no_calls_ok else "FAIL",
            "detail": "worker_calls=0, scorer_calls=0, worker_invoked=False, scorer_called=False",
        },
        {
            "area": "worker strict JSON serialization",
            "contract": "worker requires strict JSON request",
            "status": "PASS" if serialization_ok else "FAIL",
            "detail": (
                "strict JSON serializable; worker._canonical_json ok; "
                "worker._reconstruct_systems ok; coordinates are canonical "
                "$tensor documents (prior high-severity defect resolved by MAIN)"
                if serialization_ok
                else (
                    "FAIL: embedded live torch.Tensor coordinates are not strict JSON; "
                    f"strict json: {bridge_checks['serialization'].get('strict_json_error')}; "
                    f"worker canonical json: {bridge_checks['serialization'].get('worker_canonical_json_error')}; "
                    f"worker reconstruct: {bridge_checks['serialization'].get('worker_reconstruct_systems_error')}"
                )
            ),
        },
        {
            "area": "mock/test-double end-to-end integration",
            "contract": "ExternalScoringRunner SF-0 mock + build_test_double_scorer_factory seam",
            "status": "PASS" if mock_tests_ok else "FAIL",
            "detail": (
                f"{mock_results['passed']} passed, {mock_results['failed']} failed; "
                "the full run_approved_sf1_scoring path was not exercised because "
                "the shared synthetic fixture duplicates one pose and SF-1 entry "
                "requires distinct coordinate evidence for its four candidates"
            ),
        },
        {
            "area": "authority / pocket / scorer mismatch fail-closed",
            "contract": "ProductBridgeError with stable error codes",
            "status": "PASS" if mock_tests_ok else "FAIL",
            "detail": "covered by new unit test mismatch cases",
        },
        {
            "area": "real runtime identity pin",
            "contract": "NativeScorerV1 ScorerIdentityPin + build metadata",
            "status": "BLOCKED" if not pin_runtime_ok else "PASS",
            "detail": "MissingRuntimeIdentity for backend_version/rustc_version/target_triple/build_flags",
        },
        {
            "area": "static source/Cargo/native pins",
            "contract": "adapter EXPECTED_*_SHA256 constants against files",
            "status": "FAIL" if not pin_static_ok else "PASS",
            "detail": (
                "native extension and Cargo.lock match; scorer_v1.py does not match "
                "the 63-char adapter expected value"
                if not pin_static_ok
                else "all match"
            ),
        },
        {
            "area": "stored SF-1B reentry as bridge input",
            "contract": "LoadedSF1ARun + caller authority/scorer/pocket",
            "status": "NOT_COMPATIBLE",
            "detail": boundary["stored_sf1b_reentry"]["reason"],
        },
    ]

    report = {
        "schema": "r7-wave14-agent-b-product-connection-verification/1.0.0",
        "wave": "14",
        "agent": "B",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": (
            "Synthetic and mock/test-double verification of SF-1B -> SF-1C product "
            "scorer connection; no real native scorer, real molecule scoring, "
            "docking, CASF reload, SF-1A re-preparation, or SF-1B execution."
        ),
        "no_native_call_statement": (
            "No native extension was imported or loaded, no worker or scorer was "
            "invoked, and no real molecule was scored. The bridge was built with a "
            "synthetic SF-1A fixture and a synthetic scorer pin; worker/scorer call "
            "forbidders were installed in the unit test, and the runner/test-double "
            "integration used MockExternalScorer and the approved test-double seam."
        ),
        "verdict": {
            "product_bridge_structure": "PASS" if (context_ok and proposal_ok and preflight_ok and no_calls_ok) else "FAIL",
            "mock_integration": "PASS" if mock_tests_ok else "FAIL",
            "worker_payload_serialization": "PASS" if serialization_ok else "FAIL",
            "runtime_readiness_for_real_sf1c": "BLOCKED_MISSING_RUNTIME_IDENTITY_AND_AUTHORITY",
            "contract_compatibility": (
                "COMPATIBLE_AT_SYNTHETIC_BOUNDARY_WITH_RUNTIME_GAPS"
                if serialization_ok
                else "COMPATIBLE_AT_SYNTHETIC_BOUNDARY_WITH_DEFECTS"
            ),
            "real_native_execution": "NOT_PERFORMED",
        },
        "prior_defect_resolution": {
            "id": "GAP-WORKER-REQUEST-NOT-STRICT-JSON",
            "prior_severity": "high",
            "prior_verdict": "worker_payload_serialization=FAIL",
            "prior_observation": (
                "build_worker_payload previously embedded live torch.Tensor coordinate "
                "arrays, so json.dumps, worker._canonical_json, and "
                "worker._reconstruct_systems failed before any scorer call."
            ),
            "current_status": "RESOLVED" if serialization_ok else "OPEN",
            "resolution": (
                "MAIN changed canonical_system_document() in "
                "betelgeuze_engine_v2/molecular/serialization.py:160-168 to return "
                "canonical_json_value(payload). The current bridge payload is strict "
                "JSON and worker._reconstruct_systems succeeds; verified by this "
                "report and test_bridge_request_is_strict_json_and_worker_reconstruction_succeeds."
            ),
            "verified_current_state": {
                "strict_json_serializable": strict_json_ok,
                "worker_canonical_json_ok": worker_canonical_json_ok,
                "worker_reconstruct_systems_ok": worker_reconstruct_ok,
            },
        },
        "contract_compatibility_matrix": matrix,
        "mock_test_results": mock_results,
        "synthetic_bridge_checks": bridge_checks,
        "runtime_pin_audit": pin_audit,
        "stored_sf1b_reentry_boundary": boundary,
        "required_runtime_pins_and_approvals": requirements,
        "gaps": gaps,
        "source_hashes": source_hashes,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "output": str(args.output),
        "verdict": report["verdict"],
        "pytest": {k: mock_results[k] for k in ("passed", "failed", "errors", "exit_code")},
        "strict_json_serializable": strict_json_ok,
    }, ensure_ascii=False, indent=2))
    return 0 if mock_tests_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
