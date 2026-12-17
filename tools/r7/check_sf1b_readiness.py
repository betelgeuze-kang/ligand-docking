#!/usr/bin/env python3
"""Static readiness check for the R7 SF-1B Wave 11 prepared reentry.

The check is intentionally read-only and synthetic-safe:

* it pins the SF-1B / SF-1A source contracts and entry points,
* it verifies that the native worker module is static-ready and that the
  production real-scorer seam remains blocked,
* it inspects only the SF-1A ``artifact_manifest.json`` schema plus file
  metadata (existence and size), never a molecular payload, and
* it never calls a scorer, docking, or minimization.

Missing SF-1A run output is reported as ``NOT_READY`` (exit 0), not an error.
A malformed manifest, a pin mismatch, or a broken source contract is
``FAILED`` (exit 1).
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

READINESS_CONTRACT = "r7-sf1b-wave11-readiness/1.0.0"
DEFAULT_RUN_DIR = REPO_ROOT / "r7-evidence" / "r7-sf1a-1gpk-001" / "sf1a-run"

EXPECTED_TARGET = "1gpk"
EXPECTED_CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
EXPECTED_EVALUATOR_GLOBAL_CALLS = 104
EXPECTED_REFERENCE_LIGAND_KEY = "HUP:A:1540 "
EXPECTED_REFERENCE_LIGAND_DISPLAY = "HUP:A:1540"
EXPECTED_REFERENCE_ATOM_COUNT = 18
EXPECTED_LIGAND_ATOM_COUNT = 37
EXPECTED_LIGAND_HEAVY_ATOM_COUNT = 18
EXPECTED_LIGAND_EXPLICIT_H_COUNT = 19
EXPECTED_PREPARATION_POLICY = "r7-sf1a-preserve-explicit-h/1.0.0"
EXPECTED_MANIFEST_CONTRACT = "r7-sf1a-artifact-manifest/1.0.0"
EXPECTED_STORE_CONTRACT = "r7-sf1a-artifact-store/1.0.0"
EXPECTED_REENTRY_CONTRACT = "r7-sf1b-reentry/1.0.0"

SOURCE_DOCUMENT_PATHS = (
    "docs/r7/R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md",
    "tools/r7/run_sf1b_prepared_reentry.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_contract_registry.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
    "betelgeuze_engine_v2/docking/external_scorer_connector.py",
)

MODULE_PINS: dict[str, dict[str, Any]] = {
    "r7_1gpk_preparation": {
        "module": "betelgeuze_engine_v2.docking.r7_1gpk_preparation",
        "constants": {
            "PREPARATION_CONTRACT": "r7-sf1a-input-preparation/2.0.0",
            "BOUND_SET_CONTRACT": "r7-sf1a-bound-candidate-set/2.0.0",
            "TARGET_ID": EXPECTED_TARGET,
            "APPROVED_CANDIDATE_IDS": EXPECTED_CANDIDATE_IDS,
            "REFERENCE_LIGAND_KEY": EXPECTED_REFERENCE_LIGAND_KEY,
            "REFERENCE_LIGAND_ATOM_COUNT": EXPECTED_REFERENCE_ATOM_COUNT,
            "APPROVED_HEAVY_ATOM_COUNT": EXPECTED_LIGAND_HEAVY_ATOM_COUNT,
            "EXPECTED_CANDIDATE_ATOM_COUNT": EXPECTED_LIGAND_ATOM_COUNT,
            "DEFAULT_PREPARATION_POLICY": EXPECTED_PREPARATION_POLICY,
            "EVALUATOR_GLOBAL_CALLS_AT_AUTHORING": (
                EXPECTED_EVALUATOR_GLOBAL_CALLS
            ),
            "EVALUATOR_CALLS_THIS_CONTRACT": 0,
            "EVALUATOR_CALLS_ALLOWED": 0,
        },
        "callables": (),
    },
    "r7_sf1a_artifact_store": {
        "module": "betelgeuze_engine_v2.docking.r7_sf1a_artifact_store",
        "constants": {
            "SF1A_ARTIFACT_STORE_CONTRACT": EXPECTED_STORE_CONTRACT,
            "SF1A_ARTIFACT_MANIFEST_CONTRACT": EXPECTED_MANIFEST_CONTRACT,
        },
        "callables": ("load_sf1a_run", "verify_artifact_manifest"),
    },
    "r7_sf1b_prepared_context": {
        "module": "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context",
        "constants": {
            "CONTEXT_CONTRACT": "r7-sf1b-prepared-context/1.1.0",
            "CONVERSION_CONTRACT": "r7-sf1b-prepared-all-atom-conversion/1.0.0",
            "PROPOSAL_BINDING_CONTRACT": (
                "r7-sf1b-candidate-proposal-binding/1.0.0"
            ),
            "DRY_RUN_CONTRACT": (
                "r7-sf1b-worker-serialization-dry-run/1.0.0"
            ),
            "SF1B_APPROVAL_STATUS": "HOLD",
        },
        "callables": (
            "rdkit_molecule_to_all_atom_system",
            "prepared_ligand_to_all_atom_system",
            "receptor_to_all_atom_system",
            "build_authenticated_context",
            "candidate_proposal_identities",
            "dry_run_worker_serialization",
        ),
    },
    "r7_sf1b_prepared_run": {
        "module": "betelgeuze_engine_v2.docking.r7_sf1b_prepared_run",
        "constants": {
            "PREPARED_RUN_CONTEXT_CONTRACT": (
                "r7-sf1b-prepared-run-context/1.0.0"
            ),
            "NATIVE_WORKER_REQUEST_CONTRACT": (
                "r7-sf1b-native-worker-request/1.0.0"
            ),
            "NATIVE_WORKER_DRY_RUN_STATUS": "HOLD",
        },
        "callables": ("build_prepared_run_context",),
    },
    "r7_sf1b_contract_registry": {
        "module": (
            "betelgeuze_engine_v2.docking.r7_sf1b_contract_registry"
        ),
        "constants": {
            "REENTRY_CLI_CONTRACT": EXPECTED_REENTRY_CONTRACT,
            "SF1B_APPROVAL_CONTRACTS": {
                "sf1b_context": "r7-sf1b-prepared-context/1.1.0",
                "context_conversion": (
                    "r7-sf1b-prepared-all-atom-conversion/1.0.0"
                ),
                "proposal_binding": (
                    "r7-sf1b-candidate-proposal-binding/1.0.0"
                ),
                "worker_serialization_dry_run": (
                    "r7-sf1b-worker-serialization-dry-run/1.0.0"
                ),
                "prepared_run_context": (
                    "r7-sf1b-prepared-run-context/1.0.0"
                ),
                "reentry_cli": EXPECTED_REENTRY_CONTRACT,
            },
        },
        "callables": (),
    },
    "external_real_scorer_worker": {
        "module": (
            "betelgeuze_engine_v2.docking.external_real_scorer_worker"
        ),
        "constants": {
            "WORKER_MODULE": (
                "betelgeuze_engine_v2.docking.external_real_scorer_worker"
            ),
            "WORKER_ATTR": "score_pose",
            "WORKER_REQUEST_CONTRACT": (
                "r7-sf1-native-scorer-worker-request/1.0.0"
            ),
            "WORKER_RESPONSE_CONTRACT": (
                "r7-sf1-native-scorer-worker-response/1.0.0"
            ),
        },
        "callables": ("score_pose",),
    },
    "external_real_scorer_adapter": {
        "module": (
            "betelgeuze_engine_v2.docking.external_real_scorer_adapter"
        ),
        "constants": {
            "APPROVED_WORKER_MODULE": (
                "betelgeuze_engine_v2.docking.external_real_scorer_worker"
            ),
            "APPROVED_WORKER_ATTR": "score_pose",
        },
        "callables": ("build_production_scorer_factory",),
    },
    "external_scorer_connector": {
        "module": "betelgeuze_engine_v2.docking.external_scorer_connector",
        "constants": {
            "REAL_SCORER_CALL_BLOCKED": "REAL_SCORER_CALL_BLOCKED",
        },
        "callables": ("request_real_scorer_call", "build_real_scorer_call_plan"),
    },
}

CONTRACT_REPORT_FIELDS: tuple[tuple[str, str, str], ...] = (
    (
        "sf1a_preparation_contract",
        "r7_1gpk_preparation",
        "PREPARATION_CONTRACT",
    ),
    (
        "sf1a_bound_candidate_set_contract",
        "r7_1gpk_preparation",
        "BOUND_SET_CONTRACT",
    ),
    (
        "sf1a_preparation_policy",
        "r7_1gpk_preparation",
        "DEFAULT_PREPARATION_POLICY",
    ),
    (
        "sf1a_artifact_store_contract",
        "r7_sf1a_artifact_store",
        "SF1A_ARTIFACT_STORE_CONTRACT",
    ),
    (
        "sf1a_artifact_manifest_contract",
        "r7_sf1a_artifact_store",
        "SF1A_ARTIFACT_MANIFEST_CONTRACT",
    ),
    (
        "sf1b_prepared_context_contract",
        "r7_sf1b_prepared_context",
        "CONTEXT_CONTRACT",
    ),
    (
        "sf1b_prepared_all_atom_conversion_contract",
        "r7_sf1b_prepared_context",
        "CONVERSION_CONTRACT",
    ),
    (
        "sf1b_candidate_proposal_binding_contract",
        "r7_sf1b_prepared_context",
        "PROPOSAL_BINDING_CONTRACT",
    ),
    (
        "sf1b_worker_serialization_dry_run_contract",
        "r7_sf1b_prepared_context",
        "DRY_RUN_CONTRACT",
    ),
    (
        "sf1b_approval_contracts",
        "r7_sf1b_contract_registry",
        "SF1B_APPROVAL_CONTRACTS",
    ),
    (
        "sf1b_reentry_cli_contract",
        "r7_sf1b_contract_registry",
        "REENTRY_CLI_CONTRACT",
    ),
    (
        "sf1b_prepared_run_context_contract",
        "r7_sf1b_prepared_run",
        "PREPARED_RUN_CONTEXT_CONTRACT",
    ),
    (
        "sf1b_native_worker_request_contract",
        "r7_sf1b_prepared_run",
        "NATIVE_WORKER_REQUEST_CONTRACT",
    ),
    (
        "sf1b_approval_status",
        "r7_sf1b_prepared_context",
        "SF1B_APPROVAL_STATUS",
    ),
    (
        "native_worker_request_contract",
        "external_real_scorer_worker",
        "WORKER_REQUEST_CONTRACT",
    ),
    (
        "native_worker_response_contract",
        "external_real_scorer_worker",
        "WORKER_RESPONSE_CONTRACT",
    ),
    (
        "native_worker_attr",
        "external_real_scorer_worker",
        "WORKER_ATTR",
    ),
    (
        "native_worker_module",
        "external_real_scorer_worker",
        "WORKER_MODULE",
    ),
    (
        "evaluator_global_calls_at_authoring",
        "r7_1gpk_preparation",
        "EVALUATOR_GLOBAL_CALLS_AT_AUTHORING",
    ),
    (
        "evaluator_calls_this_contract",
        "r7_1gpk_preparation",
        "EVALUATOR_CALLS_THIS_CONTRACT",
    ),
    (
        "evaluator_calls_allowed",
        "r7_1gpk_preparation",
        "EVALUATOR_CALLS_ALLOWED",
    ),
)

REQUIRED_REENTRY_CLI_OPTIONS = {
    "--run-dir",
    "--out",
    "--expected-target",
    "--expected-candidates",
}

REQUIRED_MANIFEST_KEYS = frozenset(
    {
        "contract",
        "store_contract",
        "run_identity",
        "status",
        "complete",
        "required_candidate_ids",
        "candidates",
        "candidate_statuses",
        "receptor",
        "reference",
        "molecule_digests",
        "approval_file_sha256",
        "claim_receipt_file_sha256",
        "result_file_sha256",
        "failure_ledger_file_sha256",
        "result_sha256",
        "failure_ledger_digest_sha256",
        "file_digests",
        "artifact_files",
        "counts",
    }
)
REQUIRED_RUN_IDENTITY_KEYS = frozenset(
    {
        "approval_id",
        "approval_nonce",
        "approval_sha256",
        "candidate_ids",
        "claim_sha256",
        "preparation_policy",
        "target_id",
    }
)
REQUIRED_CANDIDATE_ENTRY_KEYS = frozenset(
    {
        "artifact",
        "artifact_directory",
        "candidate_id",
        "failure",
        "failure_recorded_in_failure_ledger",
        "status",
    }
)
REQUIRED_COUNT_KEYS = frozenset(
    {
        "artifact_files",
        "completed_candidates",
        "failed_candidates",
        "not_run_candidates",
        "required_candidates",
    }
)
REQUIRED_REFERENCE_KEYS = frozenset(
    {"artifact", "artifact_directory", "ligand_key", "record"}
)
REQUIRED_REFERENCE_RECORD_KEYS = frozenset(
    {
        "atom_count",
        "coordinate_frame",
        "frame_complex_sha256",
        "frame_evidence_contract",
        "frame_freeze_sha256",
        "ligand_key",
        "mapping_sha256",
        "target_id",
    }
)
REQUIRED_RECEPTOR_KEYS = frozenset(
    {"artifact", "artifact_directory", "target_id"}
)
REQUIRED_SHA_FIELDS = (
    "approval_file_sha256",
    "claim_receipt_file_sha256",
    "failure_ledger_file_sha256",
    "failure_ledger_digest_sha256",
    "result_file_sha256",
    "result_sha256",
)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _record(
    checks: list[dict[str, Any]],
    check_id: str,
    ok: bool,
    detail: str,
) -> bool:
    checks.append({"id": check_id, "ok": bool(ok), "detail": detail})
    return bool(ok)


def _module_contracts(modules: dict[str, Any]) -> dict[str, Any]:
    contracts: dict[str, Any] = {}
    for label, module_key, attr in CONTRACT_REPORT_FIELDS:
        module = modules.get(module_key)
        contracts[label] = (
            getattr(module, attr, None) if module is not None else None
        )
    return contracts


def _argparse_options(tree: ast.AST) -> set[str]:
    options: set[str] = set()
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_argument"
        ):
            continue
        for argument in node.args:
            if isinstance(argument, ast.Constant) and isinstance(
                argument.value, str
            ):
                options.add(argument.value)
    return options


def _function_always_raises(
    tree: ast.Module, function_name: str, exception_name: str
) -> bool:
    for node in tree.body:
        if not (
            isinstance(node, ast.FunctionDef) and node.name == function_name
        ):
            continue
        if not node.body:
            return False
        last = node.body[-1]
        if not isinstance(last, ast.Raise) or last.exc is None:
            return False
        exc = last.exc
        return (
            isinstance(exc, ast.Call)
            and isinstance(exc.func, ast.Name)
            and exc.func.id == exception_name
        )
    return False


def _worker_import_guard() -> tuple[bool, list[str], list[str]]:
    worker_path = (
        REPO_ROOT
        / "betelgeuze_engine_v2"
        / "docking"
        / "external_real_scorer_worker.py"
    )
    text = worker_path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    allowed_stdlib = set(getattr(sys, "stdlib_module_names", ()))
    roots: list[str] = []
    problems: list[str] = []
    for node in tree.body:
        imported: list[str] = []
        if isinstance(node, ast.Import):
            imported = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                problems.append("relative import at module level")
                continue
            if node.module:
                imported = [node.module]
        for name in imported:
            root = name.split(".", 1)[0]
            roots.append(root)
            if allowed_stdlib and root not in allowed_stdlib:
                problems.append(f"non-stdlib module-level import: {name}")
            if root in {
                "rdkit",
                "numpy",
                "torch",
                "unittest",
                "betelgeuze_engine_v2",
            }:
                problems.append(f"forbidden module-level import: {name}")
    return not problems, sorted(set(roots)), problems


def _worker_score_pose_defined() -> tuple[bool, str]:
    worker_path = (
        REPO_ROOT
        / "betelgeuze_engine_v2"
        / "docking"
        / "external_real_scorer_worker.py"
    )
    tree = ast.parse(worker_path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "score_pose":
            if len(node.args.args) < 1:
                return False, "score_pose must accept a payload argument"
            return True, "score_pose(payload) defined at module scope"
    return False, "score_pose is missing"


def check_source_pins() -> dict[str, Any]:
    """Verify pinned source contracts, entry points, and static worker guards."""

    checks: list[dict[str, Any]] = []
    modules: dict[str, Any] = {}
    reasons: list[str] = []
    contracts: dict[str, Any] = {}
    source_sha256: dict[str, str] = {}
    cli_options: set[str] = set()
    cli_contract: str | None = None

    for module_key, spec in MODULE_PINS.items():
        try:
            module = importlib.import_module(spec["module"])
        except Exception as exc:  # pragma: no cover - source failure path
            reason = f"{module_key}: import failed: {type(exc).__name__}: {exc}"
            _record(checks, f"source:{module_key}:import", False, reason)
            reasons.append(reason)
            continue
        modules[module_key] = module
        _record(
            checks,
            f"source:{module_key}:import",
            True,
            spec["module"],
        )
        for constant, expected in spec["constants"].items():
            actual = getattr(module, constant, None)
            ok = actual == expected
            detail = (
                f"{constant} == {expected!r}"
                if ok
                else f"{constant}: expected {expected!r}, got {actual!r}"
            )
            _record(
                checks,
                f"source:{module_key}:{constant}",
                ok,
                detail,
            )
            if not ok:
                reasons.append(f"{module_key}.{constant}: {detail}")
        for callable_name in spec["callables"]:
            actual = getattr(module, callable_name, None)
            ok = callable(actual)
            detail = (
                f"{callable_name} callable"
                if ok
                else f"{callable_name} missing or not callable"
            )
            _record(
                checks,
                f"source:{module_key}:{callable_name}",
                ok,
                detail,
            )
            if not ok:
                reasons.append(f"{module_key}.{callable_name}: {detail}")

    contracts = _module_contracts(modules)

    for relative in SOURCE_DOCUMENT_PATHS:
        path = REPO_ROOT / relative
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            reason = f"source file missing or unreadable: {relative}: {exc}"
            _record(checks, f"source_file:{relative}", False, reason)
            reasons.append(reason)
            continue
        source_sha256[relative] = _sha256_text(text)
        _record(
            checks,
            f"source_file:{relative}",
            True,
            f"present sha256={source_sha256[relative]}",
        )

    cli_path = REPO_ROOT / "tools" / "r7" / "run_sf1b_prepared_reentry.py"
    try:
        cli_text = cli_path.read_text(encoding="utf-8")
        cli_tree = ast.parse(cli_text)
        cli_options = _argparse_options(cli_tree)
        spec = importlib.util.spec_from_file_location(
            "r7_sf1b_reentry_cli_readiness", cli_path
        )
        if spec is None or spec.loader is None:
            raise RuntimeError("cannot create import spec for reentry CLI")
        cli_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli_module)
        cli_contract = getattr(cli_module, "REENTRY_CONTRACT", None)
        cli_functions_ok = all(
            callable(getattr(cli_module, name, None))
            for name in ("build_reentry", "main")
        )
        cli_ok = (
            cli_contract == EXPECTED_REENTRY_CONTRACT
            and cli_functions_ok
            and REQUIRED_REENTRY_CLI_OPTIONS <= cli_options
        )
        detail = (
            f"contract={cli_contract!r}, functions_ok={cli_functions_ok}, "
            f"options={sorted(cli_options)}"
        )
        _record(checks, "source:reentry_cli", cli_ok, detail)
        if not cli_ok:
            reasons.append(f"reentry CLI contract mismatch: {detail}")
    except Exception as exc:  # pragma: no cover - source failure path
        reason = f"reentry CLI check failed: {type(exc).__name__}: {exc}"
        _record(checks, "source:reentry_cli", False, reason)
        reasons.append(reason)

    worker_guard_ok, worker_import_roots, worker_import_problems = (
        _worker_import_guard()
    )
    _record(
        checks,
        "native_worker:module_level_imports_stdlib_only",
        worker_guard_ok,
        (
            f"roots={worker_import_roots}"
            if worker_guard_ok
            else "; ".join(worker_import_problems)
        ),
    )
    if not worker_guard_ok:
        reasons.append(
            "native worker module-level import guard failed: "
            + "; ".join(worker_import_problems)
        )

    score_ok, score_detail = _worker_score_pose_defined()
    _record(
        checks,
        "native_worker:score_pose_defined",
        score_ok,
        score_detail,
    )
    if not score_ok:
        reasons.append(score_detail)

    connector_path = (
        REPO_ROOT
        / "betelgeuze_engine_v2"
        / "docking"
        / "external_scorer_connector.py"
    )
    connector_tree = ast.parse(connector_path.read_text(encoding="utf-8"))
    always_raises = _function_always_raises(
        connector_tree, "request_real_scorer_call", "RealScorerCallBlockedError"
    )
    _record(
        checks,
        "native_worker:connector_always_blocks_real_call",
        always_raises,
        (
            "request_real_scorer_call ends in unconditional "
            "raise RealScorerCallBlockedError"
            if always_raises
            else "request_real_scorer_call no longer ends in unconditional block"
        ),
    )
    if not always_raises:
        reasons.append(
            "external_scorer_connector.request_real_scorer_call block removed"
        )

    return {
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
        "reasons": reasons,
        "contracts": contracts,
        "reentry_cli_contract": cli_contract,
        "reentry_cli_options": sorted(cli_options),
        "worker_module_level_import_roots": worker_import_roots,
        "source_sha256": source_sha256,
        "modules": modules,
    }


def check_real_scorer_blocked() -> dict[str, Any]:
    """Probe only the no-hook adapter seam; never invoke a real scorer."""

    checks: list[dict[str, Any]] = []
    reasons: list[str] = []
    detail: dict[str, Any] = {
        "ok": False,
        "blocked": False,
        "blocked_code": None,
        "blocked_message": None,
        "is_production_seam": False,
        "scorer_called": False,
    }

    try:
        adapter = importlib.import_module(
            "betelgeuze_engine_v2.docking.external_real_scorer_adapter"
        )
    except Exception as exc:  # pragma: no cover - source failure path
        reason = f"adapter import failed: {type(exc).__name__}: {exc}"
        _record(checks, "native_worker:adapter_import", False, reason)
        reasons.append(reason)
        detail["checks"] = checks
        detail["reasons"] = reasons
        return detail

    try:
        factory = adapter.build_production_scorer_factory(None, None)
        seam = getattr(factory, "is_production_seam", None) is True
        detail["is_production_seam"] = seam
        _record(
            checks,
            "native_worker:production_seam_without_hooks",
            seam,
            "build_production_scorer_factory(None, None) returned a seam",
        )
        if not seam:
            reasons.append("production seam lacks is_production_seam=True")
        try:
            factory(None)
        except adapter.RealScorerCallBlockedError as exc:
            code = getattr(exc, "code", None)
            detail.update(
                {
                    "blocked": True,
                    "blocked_code": code,
                    "blocked_message": str(exc),
                }
            )
            ok = code == "REAL_SCORER_GATE_MISSING"
            _record(
                checks,
                "native_worker:real_call_blocked",
                ok,
                f"raised {type(exc).__name__} code={code!r}",
            )
            if not ok:
                reasons.append(f"unexpected real-scorer block code: {code!r}")
        except Exception as exc:  # pragma: no cover - unexpected failure
            reason = (
                f"scorer seam raised {type(exc).__name__} instead of "
                f"RealScorerCallBlockedError: {exc}"
            )
            _record(
                checks,
                "native_worker:real_call_blocked",
                False,
                reason,
            )
            reasons.append(reason)
    except Exception as exc:  # pragma: no cover - source failure path
        reason = f"production seam probe failed: {type(exc).__name__}: {exc}"
        _record(
            checks,
            "native_worker:production_seam_without_hooks",
            False,
            reason,
        )
        reasons.append(reason)

    detail["ok"] = bool(checks) and all(check["ok"] for check in checks)
    detail["checks"] = checks
    detail["reasons"] = reasons
    return detail


def _strict_json_load(path: Path) -> Any:
    def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value: str) -> Any:
        raise ValueError(f"invalid JSON constant: {value}")

    raw = path.read_bytes().decode("utf-8")
    return json.loads(
        raw,
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_constant,
    )


def _safe_relative_path(value: Any) -> str | None:
    if not isinstance(value, str) or not value or "\\" in value:
        return None
    path = PurePosixPath(value)
    if path.is_absolute():
        return None
    if any(part in {"", ".", ".."} for part in path.parts):
        return None
    if str(path) != value:
        return None
    return value


def _required_artifact_paths() -> set[str]:
    required = {
        "approval.json",
        "claim_receipt.json",
        "failure_ledger.json",
        "progress.json",
        "receptor_reference.json",
        "result.json",
        "receptor/topology.json",
        "receptor/coordinates.npy",
        "receptor/record.json",
        "reference/topology.json",
        "reference/coordinates.npy",
        "reference/record.json",
    }
    for candidate_id in EXPECTED_CANDIDATE_IDS:
        required.add(f"candidate_arrays/{candidate_id}.json")
        for filename in ("topology.json", "coordinates.npy", "record.json"):
            required.add(f"ligands/{candidate_id}/{filename}")
    return required


def _manifest_artifact_shape_ok(artifact: Any) -> bool:
    if not isinstance(artifact, dict):
        return False
    required = {
        "atom_count",
        "bond_count",
        "charge_sha256",
        "contract",
        "coordinates_sha256",
        "explicit_hydrogen_count",
        "file_sha256",
        "heavy_atom_count",
        "identity_sha256",
        "residue_identity_sha256",
        "topology_sha256",
    }
    if not required <= set(artifact):
        return False
    if artifact.get("contract") != "r7-sf1a-molecule-artifact/1.0.0":
        return False
    if not all(_is_int(artifact.get(key)) for key in (
        "atom_count",
        "bond_count",
        "explicit_hydrogen_count",
        "heavy_atom_count",
    )):
        return False
    if not all(
        _is_sha256(artifact.get(key))
        for key in (
            "charge_sha256",
            "coordinates_sha256",
            "identity_sha256",
            "residue_identity_sha256",
            "topology_sha256",
        )
    ):
        return False
    file_sha256 = artifact.get("file_sha256")
    return isinstance(file_sha256, dict) and all(
        _is_sha256(file_sha256.get(name))
        for name in ("coordinates.npy", "record.json", "topology.json")
    )


def _artifact_state(
    state: str,
    reasons: list[str],
    checks: list[dict[str, Any]],
    info: dict[str, Any],
) -> dict[str, Any]:
    return {
        "state": state,
        "ready": state == "READY",
        "reasons": reasons,
        "checks": checks,
        "info": info,
    }


def check_sf1a_artifact_readiness(run_dir: Path) -> dict[str, Any]:
    """Inspect SF-1A artifact metadata without opening molecular payloads."""

    checks: list[dict[str, Any]] = []
    reasons: list[str] = []
    info: dict[str, Any] = {
        "path": run_dir.as_posix(),
        "exists": False,
        "manifest_present": False,
        "complete": False,
        "status": None,
        "read_payload_files": False,
    }

    def fail(check_id: str, detail: str) -> None:
        _record(checks, check_id, False, detail)
        reasons.append(f"{check_id}: {detail}")

    if not run_dir.is_dir():
        fail(
            "sf1a:artifact_dir_exists",
            f"SF-1A artifact directory is not present: {run_dir.as_posix()}",
        )
        return _artifact_state("NOT_READY", reasons, checks, info)

    info["exists"] = True
    _record(
        checks,
        "sf1a:artifact_dir_exists",
        True,
        run_dir.as_posix(),
    )

    manifest_path = run_dir / "artifact_manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        fail(
            "sf1a:artifact_manifest_present",
            "artifact_manifest.json is missing or is a symlink",
        )
        return _artifact_state("NOT_READY", reasons, checks, info)

    info["manifest_present"] = True
    try:
        manifest = _strict_json_load(manifest_path)
    except Exception as exc:
        fail(
            "sf1a:artifact_manifest_parses",
            f"strict JSON parse failed: {type(exc).__name__}: {exc}",
        )
        return _artifact_state("FAILED", reasons, checks, info)

    if not isinstance(manifest, dict):
        fail(
            "sf1a:artifact_manifest_shape",
            "artifact_manifest.json root must be a JSON object",
        )
        return _artifact_state("FAILED", reasons, checks, info)

    missing_keys = sorted(REQUIRED_MANIFEST_KEYS - set(manifest))
    extra_keys = sorted(set(manifest) - REQUIRED_MANIFEST_KEYS)
    if missing_keys or extra_keys:
        fail(
            "sf1a:artifact_manifest_shape",
            f"top-level keys mismatch missing={missing_keys} extra={extra_keys}",
        )
        return _artifact_state("FAILED", reasons, checks, info)

    info["complete"] = manifest.get("complete")
    info["status"] = manifest.get("status")
    if manifest.get("complete") is not True or manifest.get("status") != (
        "COMPLETED"
    ):
        fail(
            "sf1a:artifact_manifest_complete",
            (
                "SF-1A manifest is not complete: "
                f"complete={manifest.get('complete')!r} "
                f"status={manifest.get('status')!r}"
            ),
        )
        return _artifact_state("NOT_READY", reasons, checks, info)

    _record(
        checks,
        "sf1a:artifact_manifest_complete",
        True,
        "complete=True status=COMPLETED",
    )

    if manifest.get("contract") != EXPECTED_MANIFEST_CONTRACT:
        fail(
            "sf1a:manifest_contract",
            (
                f"expected {EXPECTED_MANIFEST_CONTRACT!r}, "
                f"got {manifest.get('contract')!r}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:manifest_contract",
            True,
            EXPECTED_MANIFEST_CONTRACT,
        )
    if manifest.get("store_contract") != EXPECTED_STORE_CONTRACT:
        fail(
            "sf1a:store_contract",
            (
                f"expected {EXPECTED_STORE_CONTRACT!r}, "
                f"got {manifest.get('store_contract')!r}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:store_contract",
            True,
            EXPECTED_STORE_CONTRACT,
        )

    run_identity = manifest.get("run_identity")
    if not isinstance(run_identity, dict):
        fail("sf1a:run_identity", "run_identity must be an object")
        run_identity = {}
    elif set(run_identity) != REQUIRED_RUN_IDENTITY_KEYS:
        fail(
            "sf1a:run_identity",
            (
                "run_identity keys mismatch missing="
                f"{sorted(REQUIRED_RUN_IDENTITY_KEYS - set(run_identity))} "
                f"extra={sorted(set(run_identity) - REQUIRED_RUN_IDENTITY_KEYS)}"
            ),
        )
    else:
        _record(checks, "sf1a:run_identity", True, "keys pinned")

    if run_identity.get("target_id") != EXPECTED_TARGET:
        fail(
            "sf1a:run_identity:target",
            (
                f"expected target {EXPECTED_TARGET!r}, "
                f"got {run_identity.get('target_id')!r}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:run_identity:target",
            True,
            EXPECTED_TARGET,
        )
    if run_identity.get("candidate_ids") != list(EXPECTED_CANDIDATE_IDS):
        fail(
            "sf1a:run_identity:candidates",
            (
                f"expected {list(EXPECTED_CANDIDATE_IDS)!r}, "
                f"got {run_identity.get('candidate_ids')!r}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:run_identity:candidates",
            True,
            "candidate order pinned",
        )
    if run_identity.get("preparation_policy") != EXPECTED_PREPARATION_POLICY:
        fail(
            "sf1a:run_identity:policy",
            (
                f"expected {EXPECTED_PREPARATION_POLICY!r}, "
                f"got {run_identity.get('preparation_policy')!r}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:run_identity:policy",
            True,
            EXPECTED_PREPARATION_POLICY,
        )
    for field in ("approval_sha256", "claim_sha256"):
        if not _is_sha256(run_identity.get(field)):
            fail(
                f"sf1a:run_identity:{field}",
                f"expected a 64-hex digest, got {run_identity.get(field)!r}",
            )
        else:
            _record(
                checks,
                f"sf1a:run_identity:{field}",
                True,
                "64-hex digest",
            )
    for field in ("approval_id", "approval_nonce"):
        value = run_identity.get(field)
        if not isinstance(value, str) or not value:
            fail(
                f"sf1a:run_identity:{field}",
                f"expected non-empty string, got {value!r}",
            )
        else:
            _record(
                checks,
                f"sf1a:run_identity:{field}",
                True,
                value,
            )

    if manifest.get("required_candidate_ids") != list(
        EXPECTED_CANDIDATE_IDS
    ):
        fail(
            "sf1a:required_candidate_ids",
            (
                f"expected {list(EXPECTED_CANDIDATE_IDS)!r}, "
                f"got {manifest.get('required_candidate_ids')!r}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:required_candidate_ids",
            True,
            "4 candidates pinned",
        )

    candidate_statuses = manifest.get("candidate_statuses")
    if (
        not isinstance(candidate_statuses, dict)
        or set(candidate_statuses) != set(EXPECTED_CANDIDATE_IDS)
        or any(value != "COMPLETED" for value in candidate_statuses.values())
    ):
        fail(
            "sf1a:candidate_statuses",
            (
                "all four candidates must be COMPLETED, got "
                f"{candidate_statuses!r}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:candidate_statuses",
            True,
            "4/4 COMPLETED",
        )

    counts = manifest.get("counts")
    if not isinstance(counts, dict) or set(counts) != REQUIRED_COUNT_KEYS:
        fail(
            "sf1a:counts",
            f"counts keys must be {sorted(REQUIRED_COUNT_KEYS)}",
        )
        counts = {}
    else:
        expected_counts = {
            "required_candidates": 4,
            "completed_candidates": 4,
            "failed_candidates": 0,
            "not_run_candidates": 0,
        }
        count_problems = [
            f"{key}: expected {expected}, got {counts.get(key)!r}"
            for key, expected in expected_counts.items()
            if counts.get(key) != expected
        ]
        if count_problems:
            fail("sf1a:counts", "; ".join(count_problems))
        else:
            _record(
                checks,
                "sf1a:counts",
                True,
                "required=4 completed=4 failed=0 not_run=0",
            )

    candidates = manifest.get("candidates")
    if not isinstance(candidates, dict):
        fail("sf1a:candidates", "candidates must be an object")
        candidates = {}
    for candidate_id in EXPECTED_CANDIDATE_IDS:
        entry = candidates.get(candidate_id)
        if not isinstance(entry, dict):
            fail(
                f"sf1a:candidate:{candidate_id}",
                "candidate entry missing or not an object",
            )
            continue
        if set(entry) != REQUIRED_CANDIDATE_ENTRY_KEYS:
            fail(
                f"sf1a:candidate:{candidate_id}",
                (
                    "entry keys mismatch missing="
                    f"{sorted(REQUIRED_CANDIDATE_ENTRY_KEYS - set(entry))} "
                    f"extra={sorted(set(entry) - REQUIRED_CANDIDATE_ENTRY_KEYS)}"
                ),
            )
            continue
        if (
            entry.get("candidate_id") != candidate_id
            or entry.get("status") != "COMPLETED"
            or entry.get("failure") is not None
            or entry.get("failure_recorded_in_failure_ledger") is not False
            or entry.get("artifact_directory") != f"ligands/{candidate_id}"
        ):
            fail(
                f"sf1a:candidate:{candidate_id}",
                (
                    "candidate identity/status/failure/directory mismatch: "
                    f"candidate_id={entry.get('candidate_id')!r} "
                    f"status={entry.get('status')!r} "
                    f"failure={entry.get('failure')!r} "
                    "failure_recorded="
                    f"{entry.get('failure_recorded_in_failure_ledger')!r} "
                    f"dir={entry.get('artifact_directory')!r}"
                ),
            )
            continue
        artifact = entry.get("artifact")
        if not _manifest_artifact_shape_ok(artifact):
            fail(
                f"sf1a:candidate:{candidate_id}:artifact",
                "artifact metadata shape invalid",
            )
            continue
        if (
            artifact.get("atom_count") != EXPECTED_LIGAND_ATOM_COUNT
            or artifact.get("heavy_atom_count")
            != EXPECTED_LIGAND_HEAVY_ATOM_COUNT
            or artifact.get("explicit_hydrogen_count")
            != EXPECTED_LIGAND_EXPLICIT_H_COUNT
        ):
            fail(
                f"sf1a:candidate:{candidate_id}:atom_counts",
                (
                    "expected atom_count=37 heavy=18 explicit_h=19, got "
                    f"{artifact.get('atom_count')}, "
                    f"{artifact.get('heavy_atom_count')}, "
                    f"{artifact.get('explicit_hydrogen_count')}"
                ),
            )
            continue
        _record(
            checks,
            f"sf1a:candidate:{candidate_id}",
            True,
            "COMPLETED artifact metadata pinned",
        )

    if set(candidates) != set(EXPECTED_CANDIDATE_IDS):
        fail(
            "sf1a:candidates",
            (
                "candidate set mismatch expected "
                f"{sorted(EXPECTED_CANDIDATE_IDS)}, got {sorted(candidates)}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:candidates",
            True,
            "exactly 4 candidates",
        )

    reference = manifest.get("reference")
    if not isinstance(reference, dict) or set(reference) != (
        REQUIRED_REFERENCE_KEYS
    ):
        fail(
            "sf1a:reference",
            "reference keys must be "
            f"{sorted(REQUIRED_REFERENCE_KEYS)}, got "
            f"{sorted(reference) if isinstance(reference, dict) else reference!r}",
        )
        reference = {}
    if reference.get("artifact_directory") != "reference":
        fail(
            "sf1a:reference:directory",
            f"got {reference.get('artifact_directory')!r}",
        )
    if reference.get("ligand_key") != EXPECTED_REFERENCE_LIGAND_KEY:
        fail(
            "sf1a:reference:ligand_key",
            (
                f"expected {EXPECTED_REFERENCE_LIGAND_DISPLAY!r} "
                "(source key includes one trailing field separator), got "
                f"{reference.get('ligand_key')!r}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:reference:ligand_key",
            True,
            f"{EXPECTED_REFERENCE_LIGAND_DISPLAY} (pinned source key)",
        )
    reference_record = reference.get("record")
    if not isinstance(reference_record, dict) or set(
        reference_record
    ) != REQUIRED_REFERENCE_RECORD_KEYS:
        fail(
            "sf1a:reference:record",
            "reference record keys must be "
            f"{sorted(REQUIRED_REFERENCE_RECORD_KEYS)}",
        )
        reference_record = {}
    pinned_reference = {
        "atom_count": EXPECTED_REFERENCE_ATOM_COUNT,
        "frame_complex_sha256": (
            "e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08"
        ),
        "frame_freeze_sha256": (
            "a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30"
        ),
        "ligand_key": EXPECTED_REFERENCE_LIGAND_KEY,
        "mapping_sha256": (
            "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645"
        ),
        "target_id": EXPECTED_TARGET,
    }
    reference_problems = [
        f"{key}: expected {expected!r}, got {reference_record.get(key)!r}"
        for key, expected in pinned_reference.items()
        if reference_record.get(key) != expected
    ]
    if reference_problems:
        fail(
            "sf1a:reference:record_pins",
            "; ".join(reference_problems),
        )
    else:
        _record(
            checks,
            "sf1a:reference:record_pins",
            True,
            "target/reference mapping/frame pins match",
        )
    reference_artifact = reference.get("artifact")
    if not _manifest_artifact_shape_ok(reference_artifact):
        fail(
            "sf1a:reference:artifact",
            "reference artifact metadata shape invalid",
        )
    elif (
        reference_artifact.get("atom_count")
        != EXPECTED_REFERENCE_ATOM_COUNT
        or reference_artifact.get("heavy_atom_count")
        != EXPECTED_REFERENCE_ATOM_COUNT
    ):
        fail(
            "sf1a:reference:artifact",
            (
                "expected reference atom_count=heavy_atom_count=18, got "
                f"{reference_artifact.get('atom_count')}/"
                f"{reference_artifact.get('heavy_atom_count')}"
            ),
        )
    else:
        _record(
            checks,
            "sf1a:reference:artifact",
            True,
            "18-atom reference artifact metadata",
        )

    receptor = manifest.get("receptor")
    if (
        not isinstance(receptor, dict)
        or set(receptor) != REQUIRED_RECEPTOR_KEYS
        or receptor.get("target_id") != EXPECTED_TARGET
        or receptor.get("artifact_directory") != "receptor"
        or not _manifest_artifact_shape_ok(receptor.get("artifact"))
    ):
        fail(
            "sf1a:receptor",
            "receptor entry target/directory/artifact metadata invalid",
        )
    else:
        _record(
            checks,
            "sf1a:receptor",
            True,
            "receptor artifact metadata present",
        )

    molecule_digests = manifest.get("molecule_digests")
    if not isinstance(molecule_digests, dict):
        fail("sf1a:molecule_digests", "molecule_digests must be an object")
    else:
        ligands_digests = molecule_digests.get("ligands")
        digest_problems: list[str] = []
        if not isinstance(ligands_digests, dict) or set(
            ligands_digests
        ) != set(EXPECTED_CANDIDATE_IDS):
            digest_problems.append("ligands digest keys mismatch")
        else:
            for candidate_id in EXPECTED_CANDIDATE_IDS:
                entry = candidates.get(candidate_id)
                if not isinstance(entry, dict) or ligands_digests.get(
                    candidate_id
                ) != entry.get("artifact"):
                    digest_problems.append(
                        f"ligand {candidate_id} digest mismatch"
                    )
        if molecule_digests.get("receptor") != (
            receptor.get("artifact") if isinstance(receptor, dict) else None
        ):
            digest_problems.append("receptor digest mismatch")
        if molecule_digests.get("reference") != reference_artifact:
            digest_problems.append("reference digest mismatch")
        if digest_problems:
            fail("sf1a:molecule_digests", "; ".join(digest_problems))
        else:
            _record(
                checks,
                "sf1a:molecule_digests",
                True,
                "receptor/reference/4 ligands bound",
            )

    for field in REQUIRED_SHA_FIELDS:
        value = manifest.get(field)
        if not _is_sha256(value):
            fail(
                f"sf1a:{field}",
                f"expected a 64-hex digest, got {value!r}",
            )
        else:
            _record(
                checks,
                f"sf1a:{field}",
                True,
                "64-hex digest",
            )

    file_digests = manifest.get("file_digests")
    if not isinstance(file_digests, dict):
        fail("sf1a:file_digests", "file_digests must be an object")
        file_digests = {}
    artifact_files = manifest.get("artifact_files")
    if not isinstance(artifact_files, list):
        fail("sf1a:artifact_files", "artifact_files must be a list")
        artifact_files = []

    required_paths = _required_artifact_paths()
    missing_required = sorted(required_paths - set(file_digests))
    if missing_required:
        fail(
            "sf1a:file_digests:required_paths",
            f"required artifact entries missing: {missing_required}",
        )
    else:
        _record(
            checks,
            "sf1a:file_digests:required_paths",
            True,
            f"{len(required_paths)} required artifacts listed",
        )
    if "artifact_manifest.json" in file_digests:
        fail(
            "sf1a:file_digests:manifest_self_hash",
            "artifact_manifest.json must not hash itself",
        )

    listed_paths: set[str] = set()
    file_problems: list[str] = []
    for rel_path, metadata in file_digests.items():
        safe_path = _safe_relative_path(rel_path)
        if safe_path is None:
            file_problems.append(f"unsafe artifact path: {rel_path!r}")
            continue
        listed_paths.add(safe_path)
        if not isinstance(metadata, dict):
            file_problems.append(f"{safe_path}: metadata must be an object")
            continue
        digest = metadata.get("sha256")
        size = metadata.get("size")
        if not _is_sha256(digest) or not _is_int(size) or size < 0:
            file_problems.append(
                f"{safe_path}: sha256/size metadata invalid"
            )
            continue
        artifact_path = run_dir / safe_path
        if (
            artifact_path.is_symlink()
            or not artifact_path.is_file()
            or artifact_path.stat().st_size != size
        ):
            file_problems.append(
                f"{safe_path}: missing, symlinked, or size mismatch"
            )
    if file_problems:
        fail(
            "sf1a:file_digests:files",
            "; ".join(file_problems[:10])
            + (
                f" (+{len(file_problems) - 10} more)"
                if len(file_problems) > 10
                else ""
            ),
        )
    else:
        _record(
            checks,
            "sf1a:file_digests:files",
            True,
            f"{len(file_digests)} files present with manifest sizes",
        )

    artifact_list_paths: list[str] = []
    artifact_list_problems: list[str] = []
    for index, entry in enumerate(artifact_files):
        if not isinstance(entry, dict) or set(entry) != {
            "path",
            "sha256",
            "size",
        }:
            artifact_list_problems.append(
                f"entry {index}: expected path/sha256/size object"
            )
            continue
        rel_path = _safe_relative_path(entry.get("path"))
        if rel_path is None:
            artifact_list_problems.append(
                f"entry {index}: unsafe path {entry.get('path')!r}"
            )
            continue
        artifact_list_paths.append(rel_path)
        metadata = file_digests.get(rel_path)
        if not isinstance(metadata, dict) or (
            entry.get("sha256"),
            entry.get("size"),
        ) != (metadata.get("sha256"), metadata.get("size")):
            artifact_list_problems.append(
                f"entry {index}: {rel_path} disagrees with file_digests"
            )
    if (
        len(artifact_list_paths) != len(set(artifact_list_paths))
        or set(artifact_list_paths) != listed_paths
    ):
        artifact_list_problems.append(
            "artifact_files paths are duplicated or differ from file_digests"
        )
    if counts.get("artifact_files") != len(file_digests):
        artifact_list_problems.append(
            "counts.artifact_files != len(file_digests): "
            f"{counts.get('artifact_files')!r} vs {len(file_digests)}"
        )
    if artifact_list_problems:
        fail(
            "sf1a:artifact_files",
            "; ".join(artifact_list_problems[:10])
            + (
                f" (+{len(artifact_list_problems) - 10} more)"
                if len(artifact_list_problems) > 10
                else ""
            ),
        )
    else:
        _record(
            checks,
            "sf1a:artifact_files",
            True,
            f"{len(artifact_files)} manifest entries consistent",
        )

    info["artifact_count"] = len(file_digests)
    info["required_inputs"] = {
        "artifact_manifest": "artifact_manifest.json",
        "approval": {
            "file": "approval.json",
            "sha256": manifest.get("approval_file_sha256"),
            "run_identity_sha256": run_identity.get("approval_sha256"),
        },
        "claim_receipt": {
            "file": "claim_receipt.json",
            "sha256": manifest.get("claim_receipt_file_sha256"),
            "run_identity_sha256": run_identity.get("claim_sha256"),
        },
        "failure_ledger": {
            "file": "failure_ledger.json",
            "sha256": manifest.get("failure_ledger_file_sha256"),
            "digest_sha256": manifest.get(
                "failure_ledger_digest_sha256"
            ),
        },
        "result": {
            "file": "result.json",
            "file_sha256": manifest.get("result_file_sha256"),
            "result_sha256": manifest.get("result_sha256"),
        },
    }

    state = "READY" if not reasons else "FAILED"
    if state == "READY":
        _record(
            checks,
            "sf1a:artifact_readiness",
            True,
            "SF-1A saved artifact directory is ready for SF-1B",
        )
    return _artifact_state(state, reasons, checks, info)


def check_sf1b_readiness(run_dir: Path | None = None) -> dict[str, Any]:
    """Build the complete Wave 11 SF-1B static readiness report."""

    target_run_dir = run_dir if run_dir is not None else DEFAULT_RUN_DIR
    source = check_source_pins()
    scorer_block = check_real_scorer_blocked()
    artifact = check_sf1a_artifact_readiness(target_run_dir)

    checks: list[dict[str, Any]] = []
    checks.extend(source["checks"])
    checks.extend(scorer_block["checks"])
    checks.extend(artifact["checks"])
    reasons: list[str] = []
    reasons.extend(source["reasons"])
    reasons.extend(scorer_block["reasons"])
    reasons.extend(artifact["reasons"])

    if not source["ok"] or not scorer_block["ok"]:
        status = "FAILED"
    elif artifact["state"] == "FAILED":
        status = "FAILED"
    elif artifact["state"] == "NOT_READY":
        status = "NOT_READY"
    else:
        status = "READY"

    if status == "READY":
        _record(
            checks,
            "readiness:sf1b",
            True,
            "source pins, native block, and SF-1A artifact schema ready",
        )
    else:
        _record(
            checks,
            "readiness:sf1b",
            False,
            f"status={status}",
        )
        if not reasons:
            reasons.append(f"readiness failed with status={status}")
    ready = status == "READY"
    return {
        "contract": READINESS_CONTRACT,
        "status": status,
        "ready": ready,
        "reasons": reasons,
        "checks": checks,
        "target_id": EXPECTED_TARGET,
        "expected_candidates": list(EXPECTED_CANDIDATE_IDS),
        "reference_ligand": EXPECTED_REFERENCE_LIGAND_DISPLAY,
        "sf1a_run_dir": target_run_dir.as_posix(),
        "evaluator_calls": 0,
        "cumulative_evaluator_calls": EXPECTED_EVALUATOR_GLOBAL_CALLS,
        "scorer_called": False,
        "docking_called": False,
        "minimization_called": False,
        "real_molecular_input_opened": False,
        "read_payload_files": False,
        "source": {
            "ok": source["ok"],
            "contracts": source["contracts"],
            "reentry_cli_contract": source["reentry_cli_contract"],
            "reentry_cli_options": source["reentry_cli_options"],
            "worker_module_level_import_roots": source[
                "worker_module_level_import_roots"
            ],
            "source_sha256": source["source_sha256"],
        },
        "native_worker": {
            "ok": scorer_block["ok"],
            "blocked": scorer_block["blocked"],
            "blocked_code": scorer_block["blocked_code"],
            "blocked_message": scorer_block["blocked_message"],
            "is_production_seam": scorer_block["is_production_seam"],
            "scorer_called": False,
            "real_scorer_call_count": 0,
        },
        "sf1a_artifacts": artifact["info"],
        "artifact_state": artifact["state"],
    }


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(
                payload,
                handle,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Static SF-1B Wave 11 readiness check. Reads only source pins "
            "and SF-1A artifact metadata; never opens molecular payloads."
        )
    )
    parser.add_argument(
        "--run-dir",
        default=str(DEFAULT_RUN_DIR),
        help="SF-1A saved artifact directory (default: %(default)s)",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional path for the readiness JSON evidence file",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the complete readiness JSON to stdout",
    )
    args = parser.parse_args(argv)

    try:
        report = check_sf1b_readiness(Path(args.run_dir))
    except Exception as exc:  # pragma: no cover - defensive top-level guard
        sys.stderr.write(
            "SF1B_READINESS status=FAILED error="
            f"{type(exc).__name__}: {exc}\n"
        )
        return 2

    if args.json_out:
        try:
            _write_json_atomic(Path(args.json_out), report)
        except OSError as exc:
            sys.stderr.write(
                f"SF1B_READINESS status=FAILED error=json_out: {exc}\n"
            )
            return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(
            f"SF1B_READINESS status={report['status']} "
            f"ready={str(report['ready']).lower()} "
            "evaluator_calls=0 cumulative_evaluator_calls=104"
        )
        print(
            "artifact_state="
            f"{report['artifact_state']} run_dir={report['sf1a_run_dir']}"
        )
        for reason in report["reasons"]:
            print(f"reason: {reason}")

    return 1 if report["status"] == "FAILED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
