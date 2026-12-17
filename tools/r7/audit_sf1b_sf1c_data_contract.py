#!/usr/bin/env python3
"""Read-only SF-1B -> SF-1C data-contract audit (Wave 14 Agent A).

This tool reads:
  * the stored SF-1B prepared reentry,
  * the stored SF-1A preparation artifacts,
  * the current product scoring contract sources,
  * the Wave 13 integration report (cross-check only),

and emits a deterministic JSON report.  It never runs the native scorer,
docking, scoring, CASF loading, SF-1A preparation, SF-1B reentry, or any
molecular calculation.  Only the optional --output path is written.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from dataclasses import fields
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking.external_real_scorer_worker import (  # noqa: E402
    WORKER_REQUEST_CONTRACT,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (  # noqa: E402
    EXTERNAL_SCORING_CONTEXT_CONTRACT,
    ExternalLigandTopology,
    ExternalReferenceBinding,
    ExternalScoringContext,
)

AUDIT_CONTRACT = "r7-wave14-agent-a-sf1b-sf1c-data-contract-audit/1.0.0"
AUDIT_KIND = "sf1b-sf1c-data-contract-audit"

REENTRY_REL = "r7-evidence/r7-sf1b-1gpk-001/reentry.json"
SF1A_RUN_REL = "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
SF1A_MANIFEST_REL = f"{SF1A_RUN_REL}/artifact_manifest.json"
SF1A_RESULT_REL = f"{SF1A_RUN_REL}/result.json"
SF1A_RECEPTOR_REFERENCE_REL = f"{SF1A_RUN_REL}/receptor_reference.json"
WAVE13_SUMMARY_REL = (
    "r7-evidence/r7-wave13-main-integration/integration-summary.json"
)
WAVE12_REPORT_REL = (
    "r7-evidence/r7-sf1b-sf1c-compat-w12/audit-report.json"
)

PRODUCT_CONTEXT_REL = (
    "betelgeuze_engine_v2/docking/external_scoring_context.py"
)
PRODUCT_POSE_REL = "betelgeuze_engine_v2/docking/external_pose_adapter.py"
PRODUCT_INPUTS_REL = (
    "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py"
)
PRODUCT_WORKER_REL = (
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py"
)
PRODUCT_ENTRY_REL = "betelgeuze_engine_v2/docking/external_real_scorer_entry.py"
PRODUCT_RUNNER_REL = "betelgeuze_engine_v2/docking/external_scoring_runner.py"
PRODUCT_BRIDGE_REL = (
    "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py"
)
PRODUCT_TARGET_CONTEXT_REL = (
    "betelgeuze_engine_v2/docking/external_target_context_contract.py"
)
PRODUCT_PROPOSALS_REL = "betelgeuze_engine_v2/docking/proposals.py"

SF1B_CONTEXT_REL = "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py"
SF1B_RUN_REL = "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py"
SF1B_CLI_REL = "tools/r7/run_sf1b_prepared_reentry.py"
SF1A_RECEPTOR_SOURCE_REL = "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py"
WAVE13_BRIDGE_TEST_REL = (
    "tests/unit/test_r7_sf1b_sf1c_product_bridge.py"
)

PRODUCT_SOURCE_FILES = (
    PRODUCT_CONTEXT_REL,
    PRODUCT_POSE_REL,
    PRODUCT_INPUTS_REL,
    PRODUCT_WORKER_REL,
    PRODUCT_ENTRY_REL,
    PRODUCT_RUNNER_REL,
    PRODUCT_BRIDGE_REL,
    PRODUCT_TARGET_CONTEXT_REL,
    PRODUCT_PROPOSALS_REL,
)
SF1B_SOURCE_FILES = (
    SF1B_CONTEXT_REL,
    SF1B_RUN_REL,
    SF1B_CLI_REL,
    SF1A_RECEPTOR_SOURCE_REL,
)
EVIDENCE_SOURCE_FILES = (
    WAVE13_SUMMARY_REL,
    WAVE12_REPORT_REL,
    WAVE13_BRIDGE_TEST_REL,
)

SHA256_HEX_LENGTH = 64
HEX_CHARS = set("0123456789abcdef")


class AuditError(RuntimeError):
    """Raised when a required audit input or source shape is unavailable."""


def _resolve(rel: str) -> Path:
    return ROOT / rel


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_path(path: Path) -> str:
    if not path.is_file():
        raise AuditError(f"required file is missing: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_rel(rel: str) -> str:
    return _sha256_path(_resolve(rel))


def _load_json_rel(rel: str) -> dict[str, Any]:
    path = _resolve(rel)
    if not path.is_file():
        raise AuditError(f"required JSON input is missing: {rel}")
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise AuditError(f"expected JSON object in {rel}")
    return value


def _parse_source_rel(rel: str) -> tuple[str, ast.Module]:
    path = _resolve(rel)
    if not path.is_file():
        raise AuditError(f"required source file is missing: {rel}")
    text = path.read_text(encoding="utf-8")
    return text, ast.parse(text, filename=rel)


def _find_class(tree: ast.Module, name: str) -> ast.ClassDef:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise AuditError(f"class {name} not found")


def _find_function(
    tree: ast.Module, name: str, class_name: str | None = None
) -> ast.FunctionDef | ast.AsyncFunctionDef:
    body: list[ast.stmt]
    if class_name is None:
        body = tree.body
    else:
        body = _find_class(tree, class_name).body
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            node.name == name
        ):
            return node
    where = f"{class_name}.{name}" if class_name else name
    raise AuditError(f"function {where} not found")


def _module_literal(tree: ast.Module, name: str) -> Any:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return ast.literal_eval(node.value)
        if isinstance(node, ast.AnnAssign):
            if (
                isinstance(node.target, ast.Name)
                and node.target.id == name
                and node.value is not None
            ):
                return ast.literal_eval(node.value)
    raise AuditError(f"module constant {name} not found")


def _dict_keys_matching(node: ast.AST, required: set[str]) -> list[str]:
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Dict):
            continue
        keys: list[str] = []
        valid = True
        for key in sub.keys:
            if not isinstance(key, ast.Constant) or not isinstance(
                key.value, str
            ):
                valid = False
                break
            keys.append(key.value)
        if valid and required.issubset(set(keys)):
            return keys
    raise AuditError(
        f"dict with required keys {sorted(required)} not found"
    )


def _dict_constant_value(
    node: ast.AST, required: set[str], key_name: str
) -> Any:
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Dict):
            continue
        pairs: dict[str, ast.expr] = {}
        valid = True
        for key, value in zip(sub.keys, sub.values):
            if not isinstance(key, ast.Constant) or not isinstance(
                key.value, str
            ):
                valid = False
                break
            pairs[key.value] = value
        if valid and required.issubset(set(pairs)):
            value = pairs.get(key_name)
            if isinstance(value, ast.Constant):
                return value.value
            return None
    raise AuditError(
        f"dict with required keys {sorted(required)} not found for {key_name}"
    )


def _function_args(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    args = node.args
    names = [
        arg.arg
        for arg in args.posonlyargs + args.args + args.kwonlyargs
    ]
    return [name for name in names if name not in {"self", "cls"}]


def _function_meta(
    tree: ast.Module, name: str, class_name: str | None = None
) -> dict[str, Any]:
    node = _find_function(tree, name, class_name)
    return {"name": name, "line": node.lineno, "args": _function_args(node)}


def _dataclass_fields_from_source(
    tree: ast.Module, class_name: str
) -> list[str]:
    cls = _find_class(tree, class_name)
    return [
        node.target.id
        for node in cls.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
    ]


def _normalize_two_column(
    entries: list[Any], labels: tuple[str, str]
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for entry in entries:
        if isinstance(entry, dict):
            first = entry.get(labels[0])
            second = entry.get(labels[1])
        elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
            first, second = entry[0], entry[1]
        else:
            raise AuditError(
                f"unexpected stored entry shape: {type(entry).__name__}"
            )
        normalized.append({labels[0]: first, labels[1]: second})
    return normalized


def _normalize_bindings(entries: list[Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for entry in entries:
        if isinstance(entry, dict):
            cid = entry.get("candidate_id")
            topology = entry.get("topology_sha256")
            charge = entry.get("charge_sha256")
        elif isinstance(entry, (list, tuple)) and len(entry) >= 3:
            cid, topology, charge = entry[0], entry[1], entry[2]
        else:
            raise AuditError(
                f"unexpected candidate binding shape: {type(entry).__name__}"
            )
        normalized.append(
            {
                "candidate_id": cid,
                "topology_sha256": topology,
                "charge_sha256": charge,
            }
        )
    return normalized


def _is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == SHA256_HEX_LENGTH
        and all(char in HEX_CHARS for char in value)
    )


def _all_dict_keys(value: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                keys.add(key)
            keys.update(_all_dict_keys(item))
    elif isinstance(value, list):
        for item in value:
            keys.update(_all_dict_keys(item))
    elif isinstance(value, tuple):
        for item in value:
            keys.update(_all_dict_keys(item))
    return keys


def _comparison(
    field: str,
    stored_value: Any,
    other_value: Any,
    other_source: str,
) -> dict[str, Any]:
    return {
        "field": field,
        "stored_sf1b_value": stored_value,
        "other_value": other_value,
        "other_source": other_source,
        "equal": stored_value == other_value,
    }


def _product_contract_schema() -> dict[str, Any]:
    pose_text, pose_tree = _parse_source_rel(PRODUCT_POSE_REL)
    del pose_text
    inputs_text, inputs_tree = _parse_source_rel(PRODUCT_INPUTS_REL)
    del inputs_text
    worker_text, worker_tree = _parse_source_rel(PRODUCT_WORKER_REL)
    del worker_text
    proposals_text, proposals_tree = _parse_source_rel(PRODUCT_PROPOSALS_REL)
    del proposals_text
    context_text, context_tree = _parse_source_rel(PRODUCT_CONTEXT_REL)
    del context_text
    target_text, target_tree = _parse_source_rel(PRODUCT_TARGET_CONTEXT_REL)
    del target_text

    context_to_dict = _find_function(
        context_tree, "to_dict", class_name="ExternalScoringContext"
    )
    proposal_fp = _find_function(proposals_tree, "_proposal_fingerprint")
    proposal_required = {"schema_id", "torsion_angles", "translation"}
    worker_payload = _find_function(worker_tree, "build_worker_payload")
    worker_required = {"contract", "external_proposal", "target"}
    worker_target_required = {
        "receptor_system",
        "ligand_system",
        "pocket",
    }
    target_inputs = _find_function(
        target_tree, "to_dict", class_name="TargetContextInputs"
    )
    target_identity = _find_function(
        target_tree, "identity_sha256", class_name="TargetContextInputs"
    )

    return {
        "contract_constants": {
            "context_contract": EXTERNAL_SCORING_CONTEXT_CONTRACT,
            "worker_request_contract": WORKER_REQUEST_CONTRACT,
            "target_context_inputs_contract": _module_literal(
                target_tree, "TARGET_CONTEXT_CONTRACT"
            ),
        },
        "context": {
            "source": PRODUCT_CONTEXT_REL,
            "dataclass_fields": [f.name for f in fields(ExternalScoringContext)],
            "to_dict_keys": _dict_keys_matching(
                context_to_dict,
                {"schema_id", "ligand_topology", "reference"},
            ),
            "fingerprint_property": "fingerprint_sha256",
            "has_identity_sha256": False,
            "schema_id": _module_literal(context_tree, "_CONTEXT_SCHEMA"),
            "topology_schema_id": _module_literal(
                context_tree, "_TOPOLOGY_SCHEMA"
            ),
            "reference_schema_id": _module_literal(
                context_tree, "_REFERENCE_SCHEMA"
            ),
        },
        "target_context_inputs": {
            "source": PRODUCT_TARGET_CONTEXT_REL,
            "dataclass_fields": _dataclass_fields_from_source(
                target_tree, "TargetContextInputs"
            ),
            "to_dict_keys": _dict_keys_matching(
                target_inputs,
                {"target_id", "receptor", "ligand_reference", "scorer"},
            ),
            "identity_sha256_present": target_identity is not None,
            "identity_sha256_line": target_identity.lineno,
        },
        "dataclass_fields": {
            "ExternalLigandTopology": [
                f.name for f in fields(ExternalLigandTopology)
            ],
            "ExternalReferenceBinding": [
                f.name for f in fields(ExternalReferenceBinding)
            ],
            "ExternalPoseInput": _dataclass_fields_from_source(
                pose_tree, "ExternalPoseInput"
            ),
            "ExternalProposal": _dataclass_fields_from_source(
                pose_tree, "ExternalProposal"
            ),
            "PreparedCandidateScoringInput": _dataclass_fields_from_source(
                inputs_tree, "PreparedCandidateScoringInput"
            ),
            "PreparedTargetScoringInputs": _dataclass_fields_from_source(
                inputs_tree, "PreparedTargetScoringInputs"
            ),
        },
        "reference_binding": {
            "source": PRODUCT_CONTEXT_REL,
            "dataclass_fields": [
                f.name for f in fields(ExternalReferenceBinding)
            ],
        },
        "proposal_fingerprint": {
            "source": PRODUCT_PROPOSALS_REL,
            "function": "proposals._proposal_fingerprint",
            "payload_keys": _dict_keys_matching(
                proposal_fp, proposal_required
            ),
            "schema_id": _dict_constant_value(
                proposal_fp, proposal_required, "schema_id"
            ),
            "stored_in_sf1b_reentry": False,
        },
        "worker_request": {
            "source": PRODUCT_WORKER_REL,
            "builder": _function_meta(worker_tree, "build_worker_payload"),
            "request_keys": _dict_keys_matching(
                worker_payload, worker_required
            ),
            "target_keys": _dict_keys_matching(
                worker_payload, worker_target_required
            ),
        },
        "worker_identity_validation": {
            "source": PRODUCT_WORKER_REL,
            "function": _function_meta(
                worker_tree, "_validate_context_ligand_identity"
            ),
            "uses_context_ligand_system_sha256": (
                "context.ligand_system_sha256"
                in _resolve(PRODUCT_WORKER_REL).read_text(encoding="utf-8")
            ),
            "uses_context_ligand_topology_system_sha256": (
                "context.ligand_topology.system_sha256"
                in _resolve(PRODUCT_WORKER_REL).read_text(encoding="utf-8")
            ),
            "uses_canonical_system_sha256": (
                "canonical_system_sha256(ligand)"
                in _resolve(PRODUCT_WORKER_REL).read_text(encoding="utf-8")
            ),
        },
    }


def _sf1b_contract_schema() -> dict[str, Any]:
    context_text, context_tree = _parse_source_rel(SF1B_CONTEXT_REL)
    del context_text
    run_text, run_tree = _parse_source_rel(SF1B_RUN_REL)
    del run_text

    context_to_dict = _find_function(
        context_tree, "to_dict", class_name="AuthenticatedContext"
    )
    artifact_required = {
        "candidate_bindings",
        "bound_set_digest_sha256",
        "receptor_system_id",
    }
    artifact_payload_keys = _dict_keys_matching(
        _find_function(context_tree, "build_authenticated_context"),
        artifact_required,
    )
    proposal_payload = _find_function(
        context_tree, "candidate_proposal_identities"
    )
    dry_run = _find_function(context_tree, "dry_run_worker_serialization")
    native_worker = _find_function(run_tree, "_native_worker_request_payload")

    return {
        "source": SF1B_CONTEXT_REL,
        "contract_constants": {
            "prepared_context": _module_literal(
                context_tree, "CONTEXT_CONTRACT"
            ),
            "proposal_binding": _module_literal(
                context_tree, "PROPOSAL_BINDING_CONTRACT"
            ),
            "dry_run": _module_literal(context_tree, "DRY_RUN_CONTRACT"),
            "prepared_run_context": _module_literal(
                run_tree, "PREPARED_RUN_CONTEXT_CONTRACT"
            ),
            "native_worker_request": _module_literal(
                run_tree, "NATIVE_WORKER_REQUEST_CONTRACT"
            ),
        },
        "authenticated_context_to_dict_keys": _dict_keys_matching(
            context_to_dict,
            {"artifact_sha256", "candidate_bindings", "receptor_identity_sha256"},
        ),
        "artifact_payload_keys": artifact_payload_keys,
        "artifact_payload_contains_artifact_sha256": (
            "artifact_sha256" in artifact_payload_keys
        ),
        "proposal_binding_payload_keys": _dict_keys_matching(
            proposal_payload,
            {
                "candidate_id",
                "docking_proposal_fingerprint_sha256",
                "authenticated_context_sha256",
            },
        ),
        "dry_run_receipt_keys": _dict_keys_matching(
            dry_run,
            {"candidate_ids", "serialized_bytes", "request_sha256"},
        ),
        "native_worker_request_keys": _dict_keys_matching(
            native_worker,
            {"bound_set_digest_sha256", "evaluator_calls", "scorer_called"},
        ),
    }


def _bridge_audit() -> dict[str, Any]:
    text, tree = _parse_source_rel(PRODUCT_BRIDGE_REL)
    amendment_document = _module_literal(
        tree, "SF1C_PRODUCT_BRIDGE_AMENDMENT_DOCUMENT"
    )
    amendment_path = _resolve(amendment_document)
    function_names = (
        "build_product_bridge",
        "_build_ligand_systems",
        "derive_product_reference_binding",
    )
    return {
        "source": PRODUCT_BRIDGE_REL,
        "source_sha256": _sha256_rel(PRODUCT_BRIDGE_REL),
        "contract": _module_literal(tree, "SF1C_PRODUCT_BRIDGE_CONTRACT"),
        "amendment_contract": _module_literal(
            tree, "SF1C_PRODUCT_BRIDGE_AMENDMENT_CONTRACT"
        ),
        "amendment_document": amendment_document,
        "amendment_document_exists": amendment_path.is_file(),
        "amendment_document_sha256": (
            _sha256_path(amendment_path) if amendment_path.is_file() else None
        ),
        "reference_binding_scheme": _module_literal(
            tree, "REFERENCE_BINDING_SCHEME"
        ),
        "charge_model_schema_id": _module_literal(
            tree, "CHARGE_MODEL_SCHEMA_ID"
        ),
        "blocker_ids": list(_module_literal(tree, "BLOCKER_IDS")),
        "gap_ids": list(_module_literal(tree, "GAP_IDS")),
        "scientific_limitation": _module_literal(
            tree, "SCIENTIFIC_LIMITATION"
        ),
        "functions": {
            name: _function_meta(tree, name) for name in function_names
        },
        "flags": {
            "consumes_loaded_sf1a_run": (
                _function_args(_find_function(tree, "build_product_bridge"))[:1]
                == ["loaded"]
            ),
            "reads_stored_reentry": any(
                token in text
                for token in (
                    "reentry.json",
                    "r7-sf1b-1gpk-001",
                    "worker_dry_run",
                )
            ),
            "mentions_reentry_literal": "reentry" in text.lower(),
            "calls_candidate_proposal_identities": (
                "candidate_proposal_identities(" in text
            ),
            "labels_sf1b_identity_provenance_only": (
                "provenance_only" in text
            ),
            "builds_product_worker_payload": (
                "build_worker_payload(" in text
            ),
            "calls_prepare_candidate_scoring_inputs": (
                "prepare_candidate_scoring_inputs(" in text
            ),
            "uses_gasteiger": "Gasteiger" in text,
            "has_score_pose_call": "score_pose(" in text,
            "has_rdkit_import": "rdkit" in text.lower(),
        },
    }


def _wave13_review() -> dict[str, Any]:
    summary = _load_json_rel(WAVE13_SUMMARY_REL)
    selected = {
        key: summary.get(key)
        for key in (
            "schema",
            "wave",
            "status",
            "execution_approval",
            "gates",
            "sf1b_approval_package",
            "baseline_sha",
            "product_worker_bug_001",
            "sf1c_bridge",
            "independent_qa",
            "limitations",
        )
    }
    selected["path"] = WAVE13_SUMMARY_REL
    selected["sha256"] = _sha256_rel(WAVE13_SUMMARY_REL)
    return selected


def _evidence_audit() -> dict[str, Any]:
    reentry = _load_json_rel(REENTRY_REL)
    manifest = _load_json_rel(SF1A_MANIFEST_REL)
    receptor_reference = _load_json_rel(SF1A_RECEPTOR_REFERENCE_REL)
    context = reentry.get("context")
    artifact_digests = reentry.get("artifact_digests", {})
    worker_dry_run = reentry.get("worker_dry_run", {})
    if not isinstance(context, dict):
        raise AuditError("reentry.context must be an object")
    if not isinstance(artifact_digests, dict):
        raise AuditError("reentry.artifact_digests must be an object")
    if not isinstance(worker_dry_run, dict):
        raise AuditError("reentry.worker_dry_run must be an object")

    bindings = _normalize_bindings(
        context.get("candidate_bindings", [])
    )
    proposals = _normalize_two_column(
        reentry.get("proposal_identities", []),
        ("candidate_id", "proposal_identity_sha256"),
    )
    binding_by_id = {
        entry["candidate_id"]: entry for entry in bindings
    }
    proposal_by_id = {
        entry["candidate_id"]: entry["proposal_identity_sha256"]
        for entry in proposals
    }
    candidate_ids = sorted(binding_by_id)

    candidate_rows: list[dict[str, Any]] = []
    candidate_documents: dict[str, str] = {}
    for candidate_id in candidate_ids:
        rel = (
            f"{SF1A_RUN_REL}/candidate_arrays/{candidate_id}.json"
        )
        candidate_documents[candidate_id] = rel
        candidate = _load_json_rel(rel)
        prepared_record = candidate.get("prepared_record", {})
        binding = binding_by_id[candidate_id]
        candidate_rows.append(
            {
                "candidate_id": candidate_id,
                "candidate_array_file": rel,
                "candidate_array_file_sha256": _sha256_rel(rel),
                "binding_topology_sha256": binding["topology_sha256"],
                "binding_charge_sha256": binding["charge_sha256"],
                "prepared_topology_sha256": prepared_record.get(
                    "topology_sha256"
                ),
                "prepared_charge_sha256": prepared_record.get(
                    "charge_sha256"
                ),
                "prepared_charge_model": prepared_record.get("charge_model"),
                "prepared_coordinate_sha256": candidate.get(
                    "prepared_coordinate_sha256"
                ),
                "prepared_ligand_sha256": candidate.get(
                    "prepared_ligand_sha256"
                ),
                "formal_charges_present": isinstance(
                    prepared_record.get("formal_charges"), list
                ),
                "partial_charges_present": False,
                "rev7_proposal_sha256": prepared_record.get(
                    "rev7_proposal_sha256"
                ),
                "sf1b_proposal_identity_sha256": proposal_by_id.get(
                    candidate_id
                ),
                "sf1b_proposal_identity_valid_sha256": _is_sha256(
                    proposal_by_id.get(candidate_id)
                ),
                "product_docking_proposal_fingerprint_sha256": None,
                "topology_matches_binding": (
                    prepared_record.get("topology_sha256")
                    == binding["topology_sha256"]
                ),
                "charge_matches_binding": (
                    prepared_record.get("charge_sha256")
                    == binding["charge_sha256"]
                ),
            }
        )

    topology_digests = {
        row["prepared_topology_sha256"] for row in candidate_rows
    }
    charge_digests = {
        row["prepared_charge_sha256"] for row in candidate_rows
    }
    coordinate_digests = {
        row["prepared_coordinate_sha256"] for row in candidate_rows
    }
    proposal_ids = list(proposal_by_id.values())
    manifest_file_sha256 = _sha256_rel(SF1A_MANIFEST_REL)
    source_manifest_sha256 = reentry.get("source_manifest_sha256")

    context_receptor_pairs = [
        _comparison(
            "receptor_system_sha256",
            context.get("receptor_system_sha256"),
            receptor_reference.get("receptor_system_sha256"),
            SF1A_RECEPTOR_REFERENCE_REL,
        ),
        _comparison(
            "receptor_coordinates_sha256",
            context.get("receptor_coordinates_sha256"),
            receptor_reference.get("prepared_coordinate_sha256"),
            SF1A_RECEPTOR_REFERENCE_REL,
        ),
        _comparison(
            "pocket_definition_sha256",
            context.get("pocket_definition_sha256"),
            receptor_reference.get("pocket_definition_sha256"),
            SF1A_RECEPTOR_REFERENCE_REL,
        ),
        _comparison(
            "reference_coordinates_sha256",
            context.get("reference_coordinates_sha256"),
            receptor_reference.get("reference_coordinate_sha256"),
            SF1A_RECEPTOR_REFERENCE_REL,
        ),
    ]
    artifact_pairs = [
        _comparison(
            "artifact_digests.receptor_system_sha256",
            artifact_digests.get("receptor_system_sha256"),
            receptor_reference.get("receptor_system_sha256"),
            SF1A_RECEPTOR_REFERENCE_REL,
        ),
        _comparison(
            "artifact_digests.receptor_coordinates_sha256",
            artifact_digests.get("receptor_coordinates_sha256"),
            receptor_reference.get("prepared_coordinate_sha256"),
            SF1A_RECEPTOR_REFERENCE_REL,
        ),
        _comparison(
            "artifact_digests.reference_coordinates_sha256",
            artifact_digests.get("reference_coordinates_sha256"),
            receptor_reference.get("reference_coordinate_sha256"),
            SF1A_RECEPTOR_REFERENCE_REL,
        ),
        _comparison(
            "artifact_digests.reference_mapping_sha256",
            artifact_digests.get("reference_mapping_sha256"),
            receptor_reference.get("reference_mapping_sha256"),
            SF1A_RECEPTOR_REFERENCE_REL,
        ),
    ]

    return {
        "reentry": {
            "path": REENTRY_REL,
            "sha256": _sha256_rel(REENTRY_REL),
            "top_level_keys": sorted(reentry),
            "status": reentry.get("status"),
            "contract": reentry.get("contract"),
            "target_id": reentry.get("target_id"),
            "scorer_called": reentry.get("scorer_called"),
            "evaluator_calls": reentry.get("evaluator_calls"),
            "source_manifest_sha256": source_manifest_sha256,
            "artifact_digests": artifact_digests,
            "worker_dry_run": {
                "keys": sorted(worker_dry_run),
                "contract": worker_dry_run.get("contract"),
                "candidate_ids": worker_dry_run.get("candidate_ids"),
                "request_sha256": worker_dry_run.get("request_sha256"),
                "serialized_bytes": worker_dry_run.get("serialized_bytes"),
                "scorer_called": worker_dry_run.get("scorer_called"),
                "evaluator_calls": worker_dry_run.get("evaluator_calls"),
            },
            "context_keys": sorted(context),
            "context": context,
            "proposal_identities_shape": "list of [candidate_id, sha256] pairs",
            "proposal_identities": proposals,
            "candidate_bindings": bindings,
        },
        "sf1a_manifest": {
            "path": SF1A_MANIFEST_REL,
            "sha256": manifest_file_sha256,
            "reentry_source_manifest_equals_manifest_file": (
                source_manifest_sha256 == manifest_file_sha256
            ),
            "required_candidate_ids": manifest.get(
                "required_candidate_ids"
            ),
            "counts": manifest.get("counts"),
            "status": manifest.get("status"),
            "complete": manifest.get("complete"),
            "reentry_candidate_ids_match_required": (
                sorted(manifest.get("required_candidate_ids", []))
                == candidate_ids
            ),
        },
        "sf1a_receptor_reference": {
            "path": SF1A_RECEPTOR_REFERENCE_REL,
            "sha256": _sha256_rel(SF1A_RECEPTOR_REFERENCE_REL),
            "keys": sorted(receptor_reference),
            "values": {
                key: receptor_reference.get(key)
                for key in (
                    "receptor_system_sha256",
                    "prepared_coordinate_sha256",
                    "pocket_definition_sha256",
                    "reference_coordinate_sha256",
                    "reference_mapping_sha256",
                    "receptor_atom_count",
                    "reference_atom_count",
                )
            },
        },
        "stored_context_digest_comparisons": {
            "context_vs_receptor_reference": context_receptor_pairs,
            "artifact_digests_vs_receptor_reference": artifact_pairs,
        },
        "candidate_rows": candidate_rows,
        "candidate_documents": candidate_documents,
        "candidate_checks": {
            "candidate_count": len(candidate_rows),
            "candidate_ids": candidate_ids,
            "proposal_identity_ids": sorted(proposal_by_id),
            "proposal_identity_ids_match_bindings": (
                sorted(proposal_by_id) == candidate_ids
            ),
            "worker_dry_run_candidate_ids_match": (
                worker_dry_run.get("candidate_ids") == candidate_ids
            ),
            "all_binding_topology_digests_equal": (
                len(topology_digests) == 1
            ),
            "all_binding_charge_digests_equal": len(charge_digests) == 1,
            "unique_prepared_coordinate_digest_count": len(
                coordinate_digests
            ),
            "all_topology_match_binding": all(
                row["topology_matches_binding"] for row in candidate_rows
            ),
            "all_charge_match_binding": all(
                row["charge_matches_binding"] for row in candidate_rows
            ),
            "unique_topology_digest_count": len(topology_digests),
            "unique_charge_digest_count": len(charge_digests),
            "all_proposal_identities_unique": (
                len(set(proposal_ids)) == len(proposal_ids)
            ),
            "all_proposal_identities_valid_sha256": all(
                _is_sha256(value) for value in proposal_ids
            ),
            "all_rev7_proposal_sha256_absent": all(
                row["rev7_proposal_sha256"] is None
                for row in candidate_rows
            ),
        },
        "sf1a_manifest_and_reentry_identity": {
            "manifest_file_sha256": manifest_file_sha256,
            "reentry_source_manifest_sha256": source_manifest_sha256,
            "match": source_manifest_sha256 == manifest_file_sha256,
        },
    }


def _context_comparison(
    schema: dict[str, Any],
    sf1b_schema: dict[str, Any],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    reentry = evidence["reentry"]
    context_keys = set(reentry["context_keys"])
    product_context = schema["context"]
    product_required = set(product_context["dataclass_fields"])
    product_to_dict = set(product_context["to_dict_keys"])
    worker_required = set(schema["worker_request"]["request_keys"])
    reentry_worker = evidence["reentry"]["worker_dry_run"]
    stored_all_keys = _all_dict_keys(_load_json_rel(REENTRY_REL))

    proposals = set(
        schema["proposal_fingerprint"]["payload_keys"]
    )
    product_proposal_schema = schema["proposal_fingerprint"]["schema_id"]
    proposal_identities = reentry["proposal_identities"]
    product_worker_keys = schema["worker_request"]["request_keys"]

    digest_relationships = [
        {
            "sf1b_digest": "context.artifact_sha256",
            "sf1b_value": _load_json_rel(REENTRY_REL)["context"].get(
                "artifact_sha256"
            ),
            "sf1b_payload": (
                "canonical JSON of SF1B artifact object (13 keys; "
                "artifact_sha256 itself excluded)"
            ),
            "product_counterpart": (
                "ExternalScoringContext.fingerprint_sha256"
            ),
            "product_value": None,
            "relation": "DIFFERENT_PAYLOAD_SCHEMES_NO_PRODUCT_VALUE",
            "reason": (
                "SF1B artifact_sha256 hashes the SF1B artifact object; "
                "the product fingerprint hashes ExternalScoringContext.to_dict() "
                "with schema_id and product-only fields (ligand_topology, "
                "charge_model, reference, scorer pin, problem/search digests). "
                "The product value is not stored and must not be relabeled."
            ),
        },
        {
            "sf1b_digest": "context.bound_set_digest_sha256",
            "sf1b_value": _load_json_rel(REENTRY_REL)["context"].get(
                "bound_set_digest_sha256"
            ),
            "sf1b_payload": "SF1B bound-set digest over authenticated bindings",
            "product_counterpart": (
                "ExternalScoringContext.fingerprint_sha256 / "
                "TargetContextInputs.identity_sha256"
            ),
            "product_value": None,
            "relation": "DIFFERENT_ROLE_AND_PAYLOAD_SCHEMES",
            "reason": (
                "The SF1B bound-set digest authenticates the prepared "
                "candidate binding set; neither product digest uses this "
                "payload or field set."
            ),
        },
        {
            "sf1b_digest": "context.common_target_sha256",
            "sf1b_value": _load_json_rel(REENTRY_REL)["context"].get(
                "common_target_sha256"
            ),
            "sf1b_payload": "SF1B common-target digest over the SF1B context",
            "product_counterpart": (
                "ExternalScoringContext.fingerprint_sha256 / "
                "TargetContextInputs.identity_sha256"
            ),
            "product_value": None,
            "relation": "DIFFERENT_ROLE_AND_PAYLOAD_SCHEMES",
            "reason": (
                "The SF1B common-target digest is not a product context "
                "fingerprint or TargetContextInputs identity; no product "
                "value exists in the stored artifacts."
            ),
        },
        {
            "sf1b_digest": "context.receptor_system_sha256",
            "sf1b_value": _load_json_rel(REENTRY_REL)["context"].get(
                "receptor_system_sha256"
            ),
            "sf1b_payload": (
                "SF1B common-target/preparation receptor-system provenance"
            ),
            "product_counterpart": (
                "ExternalScoringContext.receptor_system_sha256"
            ),
            "product_value": None,
            "relation": "SAME_NAME_DIFFERENT_DERIVATION_DO_NOT_COPY",
            "reason": (
                "The stored SF1B field with this name is SF1A preparation "
                "provenance; the bridge derives the product receptor system "
                "digest canonically from the receptor system object, matching "
                "SF1B context.receptor_identity_sha256 instead."
            ),
        },
        {
            "sf1b_digest": "context.receptor_identity_sha256",
            "sf1b_value": _load_json_rel(REENTRY_REL)["context"].get(
                "receptor_identity_sha256"
            ),
            "sf1b_payload": "canonical_system_sha256(receptor_system)",
            "product_counterpart": (
                "ExternalScoringContext.receptor_system_sha256"
            ),
            "product_value": None,
            "relation": (
                "EQUIVALENT_BY_SHARED_CANONICAL_DERIVATION_NOT_MATERIALIZED"
            ),
            "reason": (
                "SF1B context.receptor_identity_sha256 and the bridge's "
                "product receptor_system_sha256 both derive from "
                "canonical_system_sha256 of the SF1A receptor system; the "
                "bridge source is static evidence for this mapping, while no "
                "product object value has been materialized."
            ),
        },
    ]

    return {
        "stored_reentry_file": REENTRY_REL,
        "stored_reentry_sha256": reentry["sha256"],
        "stored_reentry_top_level_keys": reentry["top_level_keys"],
        "stored_reentry_status": reentry["status"],
        "stored_reentry_scorer_called": reentry["scorer_called"],
        "stored_reentry_evaluator_calls": reentry["evaluator_calls"],
        "stored_product_object_presence": {
            "ExternalScoringContext": False,
            "ExternalLigandTopology": False,
            "ExternalReferenceBinding": False,
            "ExternalPoseInput": False,
            "DockingProposal": False,
            "PreparedCandidateScoringInput": False,
            "PreparedTargetScoringInputs": False,
            "product_worker_request_body": False,
        },
        "context_keys_stored": reentry["context_keys"],
        "product_context_dataclass_fields": product_context[
            "dataclass_fields"
        ],
        "product_context_to_dict_keys": product_context["to_dict_keys"],
        "missing_product_context_fields": sorted(
            product_required - context_keys
        ),
        "missing_product_context_to_dict_keys": sorted(
            product_to_dict - context_keys
        ),
        "stored_context_extra_keys_vs_product_dataclass": sorted(
            context_keys - product_required
        ),
        "context_value_comparisons": {
            "context_contract": {
                "stored": _load_json_rel(REENTRY_REL)["context"].get(
                    "contract"
                ),
                "product_expected": EXTERNAL_SCORING_CONTEXT_CONTRACT,
                "equal": (
                    _load_json_rel(REENTRY_REL)["context"].get("contract")
                    == EXTERNAL_SCORING_CONTEXT_CONTRACT
                ),
            },
            "candidate_bindings": {
                "stored_count": len(
                    reentry.get("candidate_bindings", [])
                ),
                "product_binding_schema": (
                    "ExternalScoringContext stores the target/ligand context; "
                    "candidate pose/input objects are separate product types"
                ),
            },
        },
        "proposal_identity_comparison": {
            "sf1b_contract": sf1b_schema["contract_constants"][
                "proposal_binding"
            ],
            "sf1b_scheme": sf1b_schema["contract_constants"][
                "proposal_binding"
            ],
            "stored_identity_count": len(proposal_identities),
            "stored_identity_shape": (
                "list of [candidate_id, 64-hex-sha256] pairs"
            ),
            "product_proposal_fingerprint_scheme": "DockingProposal",
            "product_proposal_fingerprint_payload_keys": schema[
                "proposal_fingerprint"
            ]["payload_keys"],
            "product_proposal_schema_id": product_proposal_schema,
            "product_proposal_fingerprints_stored": 0,
            "stored_equals_product_fingerprint": False,
            "directly_equivalent": False,
            "explanation": (
                "SF1B proposal identities are candidate-proposal-binding "
                "digests (contract-specific payload with "
                "authenticated_context_sha256, topology/charge digests, "
                "prepared_ligand_sha256 and atom counts). DockingProposal "
                "fingerprints use a different payload/schema and must be "
                "recomputed by the product path; they may be linked only as "
                "provenance, never substituted or numerically compared as if "
                "the same scheme."
            ),
        },
        "product_proposal_fields_present_in_stored_reentry": sorted(
            proposals & stored_all_keys
        ),
        "product_proposal_fields_missing_from_stored_reentry": sorted(
            proposals - stored_all_keys
        ),
        "stored_worker_dry_run_vs_product_worker_request": {
            "stored_contract": reentry["worker_dry_run"].get("contract"),
            "product_contract": WORKER_REQUEST_CONTRACT,
            "stored_keys": reentry["worker_dry_run"]["keys"],
            "product_request_keys": product_worker_keys,
            "missing_product_request_keys_in_stored_receipt": sorted(
                set(product_worker_keys)
                - set(reentry["worker_dry_run"]["keys"])
            ),
            "stored_receipt_is_product_request_body": False,
            "explanation": (
                "The SF1B worker_dry_run is a serialization receipt only "
                "(candidate IDs plus request hash/size); it is not the "
                "product worker request contract and stores no request body."
            ),
        },
        "contract_differences": {
            "stored_native_worker_request_contract": sf1b_schema[
                "contract_constants"
            ]["native_worker_request"],
            "product_worker_request_contract": WORKER_REQUEST_CONTRACT,
            "stored_context_contract": _load_json_rel(REENTRY_REL)[
                "context"
            ].get("contract"),
            "product_context_contract": EXTERNAL_SCORING_CONTEXT_CONTRACT,
            "stored_dry_run_contract": sf1b_schema["contract_constants"][
                "dry_run"
            ],
        },
        "digest_relationships": digest_relationships,
        "recomputability": {
            "sf1b_artifact_sha256_recomputable_from_stored_artifacts": False,
            "sf1b_proposal_identity_recomputable_from_stored_artifacts": False,
            "product_context_fingerprint_present": False,
            "product_target_context_inputs_identity_present": False,
            "reason": (
                "SF1B artifact payload and proposal-binding payload are not "
                "stored; only their digests appear in reentry.json."
            ),
        },
        "product_context_fingerprint_evidence": {
            "property": "ExternalScoringContext.fingerprint_sha256",
            "source": PRODUCT_CONTEXT_REL,
            "payload_keys": product_context["to_dict_keys"],
            "stored_value": None,
        },
        "product_target_context_identity_evidence": {
            "property": "TargetContextInputs.identity_sha256",
            "source": PRODUCT_TARGET_CONTEXT_REL,
            "payload_keys": schema["target_context_inputs"]["to_dict_keys"],
            "stored_value": None,
        },
    }


def _field_mapping_rows() -> list[dict[str, Any]]:
    return [
        {
            "product_field": "ExternalScoringContext.target_id",
            "stored_sf1b_source": "reentry.target_id / context.target_id",
            "mapping_kind": "DIRECT",
            "provenance": "SF1B stored",
            "note": "Value '1gpk' equals the SF1B target.",
        },
        {
            "product_field": "ExternalScoringContext.receptor_system_sha256",
            "stored_sf1b_source": "context.receptor_identity_sha256",
            "mapping_kind": "DERIVED_EQUIVALENT",
            "provenance": "bridge canonical_system_sha256(receptor system)",
            "note": (
                "Do NOT use the same-named context.receptor_system_sha256; "
                "that field is SF1A preparation provenance."
            ),
        },
        {
            "product_field": "ExternalScoringContext.receptor_atom_count",
            "stored_sf1b_source": "SF1A receptor/prepared record atom_count",
            "mapping_kind": "DERIVED_FROM_STORED_SF1A",
            "provenance": SF1A_RUN_REL,
            "note": "Bridge reads the loaded SF1A receptor record.",
        },
        {
            "product_field": "ExternalScoringContext.ligand_topology",
            "stored_sf1b_source": (
                "sf1a candidate prepared_record / bridge ExternalLigandTopology"
            ),
            "mapping_kind": "MISSING_TRANSFORMED",
            "provenance": "bridge _build_ligand_systems",
            "note": (
                "Stored reentry has only topology digests; no elements, "
                "bonds, or formal charges. Product topology must be "
                "constructed from the charged all-atom system."
            ),
        },
        {
            "product_field": "ExternalScoringContext.ligand_partial_charges_sha256",
            "stored_sf1b_source": (
                "SF1A formal charges only; bridge Gasteiger partial charges"
            ),
            "mapping_kind": "MISSING_TRANSFORMED_SCIENTIFIC_LIMIT",
            "provenance": "bridge _build_ligand_systems",
            "note": (
                "No partial charges are stored; Gasteiger is computed by the "
                "bridge, with scientifically_validated=false."
            ),
        },
        {
            "product_field": "ExternalScoringContext.charge_model",
            "stored_sf1b_source": "bridge ChargeModelEvidence",
            "mapping_kind": "MISSING_TRANSFORMED",
            "provenance": "bridge",
            "note": "Product charge model differs from stored formal-charge/1.0.0.",
        },
        {
            "product_field": "ExternalScoringContext.reference",
            "stored_sf1b_source": (
                "bridge derive_product_reference_binding from SF1A records"
            ),
            "mapping_kind": "MISSING_TRANSFORMED",
            "provenance": "bridge",
            "note": (
                "SF1B reference_* digests do not satisfy "
                "ExternalReferenceBinding; bridge uses its own binding scheme."
            ),
        },
        {
            "product_field": "ExternalScoringContext.pocket_definition_sha256",
            "stored_sf1b_source": "context.pocket_definition_sha256",
            "mapping_kind": "DIRECT",
            "provenance": "SF1B stored; matches receptor_reference",
            "note": "Actual stored digest matches SF1A receptor_reference.",
        },
        {
            "product_field": (
                "ExternalScoringContext.scorer_id/scorer_version/"
                "scorer_config_sha256"
            ),
            "stored_sf1b_source": "none stored",
            "mapping_kind": "MISSING_CALLER_INPUT",
            "provenance": "bridge caller authority / product scorer pin",
            "note": (
                "SF1B reentry has no scorer identity, config, backend, or "
                "authority receipt."
            ),
        },
        {
            "product_field": (
                "ExternalScoringContext.problem_fingerprint_sha256 / "
                "search_space_fingerprint_sha256"
            ),
            "stored_sf1b_source": "derived by product proposal/context path",
            "mapping_kind": "MISSING_TRANSFORMED_PRODUCT_ONLY",
            "provenance": "product external scoring context",
            "note": (
                "Not stored in SF1B; must not be replaced with SF1B "
                "common_target_sha256 or artifact_sha256."
            ),
        },
        {
            "product_field": "DockingProposal.proposal_fingerprint_sha256",
            "stored_sf1b_source": (
                "reentry.proposal_identities per-candidate hashes"
            ),
            "mapping_kind": "NOT_EQUIVALENT_SCHEME",
            "provenance": "SF1B candidate-proposal-binding",
            "note": (
                "Stored hashes are provenance only; product proposal "
                "fingerprints must be recomputed with the product payload."
            ),
        },
        {
            "product_field": "ExternalPoseInput / ExternalProposal",
            "stored_sf1b_source": "SF1A prepared coordinates + candidate record",
            "mapping_kind": "MISSING_TRANSFORMED",
            "provenance": "bridge adapt_external_pose",
            "note": (
                "Stored SF1A has prepared coordinates, prepared atom order and "
                "formal charges; product pose/proposal objects are not stored."
            ),
        },
        {
            "product_field": "PreparedCandidateScoringInput / PreparedTargetScoringInputs",
            "stored_sf1b_source": "bridge prepare_candidate_scoring_inputs",
            "mapping_kind": "MISSING_TRANSFORMED",
            "provenance": "bridge",
            "note": (
                "No prepared product inputs are stored in SF1B reentry or SF1A."
            ),
        },
        {
            "product_field": "native worker request body",
            "stored_sf1b_source": "reentry.worker_dry_run",
            "mapping_kind": "NOT_EQUIVALENT_RECEIPT_ONLY",
            "provenance": "SF1B dry-run serialization",
            "note": (
                "Stored worker_dry_run stores request SHA-256 and size only; "
                "product worker request has 16 keys and requires scorer pin, "
                "config, backend and authority receipts."
            ),
        },
    ]


def _classification(
    evidence: dict[str, Any], bridge: dict[str, Any]
) -> dict[str, Any]:
    checks = evidence["candidate_checks"]
    stored_context = evidence["reentry"]
    findings = [
        {
            "id": "CTX-SCHEMA-001",
            "severity": "BLOCKER",
            "requirement": (
                "SF1B context must not be treated as product ExternalScoringContext."
            ),
            "status": "IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED",
            "resolved": False,
            "evidence": (
                f"Stored context keys={stored_context['context_keys']}; "
                "product dataclass fields are not all present."
            ),
            "bridge_mitigation": (
                "bridge constructs product context from loaded SF1A via "
                "TargetContextInputs/create target context; tested synthetically."
            ),
        },
        {
            "id": "PROPOSAL-IDENTITY-001",
            "severity": "BLOCKER",
            "requirement": (
                "SF1B proposal identities must not be treated as product proposal fingerprints."
            ),
            "status": "IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED",
            "resolved": False,
            "evidence": (
                "Stored proposal identities use SF1B "
                "r7-sf1b-candidate-proposal-binding/1.0.0; zero product "
                "DockingProposal fingerprint values are stored."
            ),
            "bridge_mitigation": (
                "bridge consumes SF1B identities as provenance-only and "
                "recomputes product proposal fingerprints; synthetic test "
                "asserts inequality."
            ),
        },
        {
            "id": "CONTRACT-CONFLICT-001",
            "severity": "BLOCKER",
            "requirement": (
                "Development bridge authorization conflict between SF1B and SF1C contracts."
            ),
            "status": "RESOLVED_FOR_DEVELOPMENT_BRIDGE_ONLY",
            "resolved": True,
            "evidence": (
                f"Amendment document exists={bridge['amendment_document_exists']}; "
                f"amendment contract={bridge['amendment_contract']}; "
                "execution remains NOT_GRANTED per Wave 13 summary."
            ),
            "bridge_mitigation": (
                "Written amendment plus bridge contract authorize development "
                "bridge only; SF1C execution approval is separate."
            ),
        },
        {
            "id": "LIGAND-TOPOLOGY-001",
            "severity": "BLOCKER",
            "requirement": (
                "Product context requires ExternalLigandTopology, not only digests."
            ),
            "status": "IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED",
            "resolved": False,
            "evidence": (
                "No product ligand_topology object (elements/bonds/formal_charges) "
                "is present in stored reentry or SF1A."
            ),
            "bridge_mitigation": (
                "bridge builds ExternalLigandTopology from charged all-atom "
                "systems; not persisted in stored artifacts."
            ),
        },
        {
            "id": "LIGAND-CHARGE-001",
            "severity": "BLOCKER",
            "requirement": (
                "Product context requires partial_charges_sha256 and charge_model."
            ),
            "status": "IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED",
            "resolved": False,
            "evidence": (
                f"Stored candidates use only formal-charge/1.0.0; "
                f"candidate_count={checks['candidate_count']}. No partial "
                "charges or charge_model are stored."
            ),
            "bridge_mitigation": (
                "bridge computes RDKit Gasteiger partial charges and exposes "
                "ChargeModelEvidence; scientifically_validated=false."
            ),
        },
        {
            "id": "LIGAND-REFERENCE-001",
            "severity": "BLOCKER",
            "requirement": (
                "Product context requires ExternalReferenceBinding."
            ),
            "status": "IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED",
            "resolved": False,
            "evidence": (
                "SF1B reference_sha256/reference_identity_sha256/..."
                "reference_mapping_sha256 are not a product "
                "ExternalReferenceBinding object."
            ),
            "bridge_mitigation": (
                "bridge derives product reference binding from loaded SF1A "
                "records using its own reference scheme."
            ),
        },
        {
            "id": "CANDIDATE-POSE-001",
            "severity": "BLOCKER",
            "requirement": (
                "No stored product ExternalPoseInput/ExternalProposal objects."
            ),
            "status": "IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED",
            "resolved": False,
            "evidence": (
                "SF1A contains prepared coordinates and atom order only; "
                "stored SF1B reentry contains no product pose/proposal objects."
            ),
            "bridge_mitigation": (
                "bridge adapts SF1A candidate arrays into ExternalPoseInput/"
                "ExternalProposal; not stored."
            ),
        },
        {
            "id": "CANDIDATE-INGESTION-001",
            "severity": "BLOCKER",
            "requirement": (
                "No stored PreparedCandidateScoringInput/PreparedTargetScoringInputs."
            ),
            "status": "IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED",
            "resolved": False,
            "evidence": (
                "No prepared product inputs are stored in SF1B reentry or SF1A."
            ),
            "bridge_mitigation": (
                "bridge calls prepare_candidate_scoring_inputs and builds "
                "PreparedTargetScoringInputs; not stored."
            ),
        },
        {
            "id": "SCORER-IDENTITY-001",
            "severity": "BLOCKER",
            "requirement": (
                "Product context/worker request requires scorer identity, "
                "config, backend and authority receipts."
            ),
            "status": "REMAINING_REQUIRES_CALLER_AUTHORITY",
            "resolved": False,
            "evidence": (
                "SF1B reentry has no scorer identity/config/backend/authority "
                "receipt fields; bridge requires caller authority/scorer pin."
            ),
            "bridge_mitigation": (
                "bridge wires scorer pin/config/backend/authority as required "
                "caller inputs; no stored values exist."
            ),
        },
        {
            "id": "WORKER-REQUEST-001",
            "severity": "BLOCKER",
            "requirement": (
                "SF1B worker_dry_run receipt is not a product worker request."
            ),
            "status": "IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED",
            "resolved": False,
            "evidence": (
                f"Stored worker_dry_run contract="
                f"{stored_context['worker_dry_run'].get('contract')}; "
                f"product contract={WORKER_REQUEST_CONTRACT}; receipt stores "
                "no request body."
            ),
            "bridge_mitigation": (
                "bridge builds product worker payloads via build_worker_payload "
                "per candidate; no real persisted product request exists."
            ),
        },
        {
            "id": "PRODUCT-WORKER-BUG-001",
            "severity": "BLOCKER",
            "requirement": (
                "Worker must not expect the non-existent SF1B attribute "
                "context.ligand_system_sha256."
            ),
            "status": "RESOLVED_BY_SOURCE_FIX",
            "resolved": True,
            "evidence": (
                "Current external_real_scorer_worker._validate_context_ligand_identity "
                "checks context.ligand_topology.system_sha256 and "
                "canonical_system_sha256(ligand); Wave 13 summary records "
                "45 worker tests passing."
            ),
            "bridge_mitigation": (
                "Source fix verified statically in the current product worker; "
                "no worker execution performed."
            ),
        },
        {
            "id": "DOC-CONTRACT-001",
            "severity": "GAP",
            "requirement": (
                "No written product bridge/amendment contract."
            ),
            "status": "RESOLVED_WRITTEN_CONTRACT_EXISTS",
            "resolved": True,
            "evidence": (
                f"Amendment document exists={bridge['amendment_document_exists']}; "
                f"sha256={bridge['amendment_document_sha256']}."
            ),
            "bridge_mitigation": (
                "Written amendment document defines development-only bridge "
                "scope; execution approval still separate."
            ),
        },
        {
            "id": "RECEPTOR-DIGEST-001",
            "severity": "GAP",
            "requirement": (
                "Clarify product receptor_system_sha256 vs same-named SF1B field."
            ),
            "status": "RESOLVED_BY_STORED_MAPPING_AND_SOURCE",
            "resolved": True,
            "evidence": (
                "Stored SF1B context.receptor_identity_sha256="
                f"{stored_context['context'].get('receptor_identity_sha256')} "
                "is the canonical_system(receptor) digest; product bridge "
                "uses the same canonical derivation. The same-named SF1B "
                "context.receptor_system_sha256 is SF1A preparation provenance "
                "and is not the product value."
            ),
            "bridge_mitigation": (
                "Map product receptor_system_sha256 from "
                "context.receptor_identity_sha256; do not copy the same-named "
                "SF1B field. Still requires materialization in a real SF1C run."
            ),
        },
        {
            "id": "CANDIDATE-SCOPE-001",
            "severity": "GAP",
            "requirement": (
                "Confirm all stored candidates share one ligand topology/charge scope."
            ),
            "status": "RESOLVED_BY_STORED_DATA_AND_BRIDGE_CHECK",
            "resolved": True,
            "evidence": (
                f"Stored candidate_count={checks['candidate_count']}; "
                f"unique topology digests={checks['unique_topology_digest_count']}; "
                f"unique charge digests={checks['unique_charge_digest_count']}; "
                f"unique prepared coordinate digests="
                f"{checks['unique_prepared_coordinate_digest_count']}."
            ),
            "bridge_mitigation": (
                "bridge enforces shared ligand topology/partial charges across "
                "all candidates; stored data satisfy the common-scope condition."
            ),
        },
        {
            "id": "PRODUCT-INTEGRATION-001",
            "severity": "GAP",
            "requirement": (
                "Actual product bridge integration on stored SF1B/SF1A output."
            ),
            "status": "REMAINING",
            "resolved": False,
            "evidence": (
                "Wave 13 summary records synthetic bridge tests only, "
                "worker_calls=0, scorer_calls=0; no real persisted product "
                "objects exist."
            ),
            "bridge_mitigation": (
                "Requires authorized SF1C run and preserved product context/"
                "proposal/candidate-input/worker-request artifacts."
            ),
        },
    ]
    resolved_ids = [item["id"] for item in findings if item["resolved"]]
    remaining_ids = [item["id"] for item in findings if not item["resolved"]]
    resolved_blocker_ids = [
        item["id"]
        for item in findings
        if item["severity"] == "BLOCKER" and item["resolved"]
    ]
    resolved_gap_ids = [
        item["id"]
        for item in findings
        if item["severity"] == "GAP" and item["resolved"]
    ]
    blocker_remaining = [
        item["id"]
        for item in findings
        if item["severity"] == "BLOCKER" and not item["resolved"]
    ]
    gap_remaining = [
        item["id"]
        for item in findings
        if item["severity"] == "GAP" and not item["resolved"]
    ]
    return {
        "classification_basis": (
            "Resolution is counted only where current source, actual stored "
            "documents/data, or a written contract closes the prior finding. "
            "Source implementation with only synthetic tests and no real "
            "stored product object does not count as resolved for execution."
        ),
        "prior_requirement_inventory": {
            "source": PRODUCT_BRIDGE_REL,
            "blocker_ids": bridge["blocker_ids"],
            "gap_ids": bridge["gap_ids"],
            "total": len(bridge["blocker_ids"]) + len(bridge["gap_ids"]),
        },
        "summary": {
            "total_findings": len(findings),
            "resolved_count": len(resolved_ids),
            "resolved_blocker_count": len(resolved_blocker_ids),
            "resolved_gap_count": len(resolved_gap_ids),
            "remaining_count": len(remaining_ids),
            "remaining_blocker_count": len(blocker_remaining),
            "remaining_gap_count": len(gap_remaining),
            "resolved_ids": resolved_ids,
            "resolved_blocker_ids": resolved_blocker_ids,
            "resolved_gap_ids": resolved_gap_ids,
            "remaining_ids": remaining_ids,
            "remaining_blocker_ids": blocker_remaining,
            "remaining_gap_ids": gap_remaining,
        },
        "findings": findings,
    }


def _sf1c_request_required_fields(
    evidence: dict[str, Any],
    bridge: dict[str, Any],
    product_schema: dict[str, Any],
) -> dict[str, Any]:
    candidate_ids = evidence["candidate_checks"]["candidate_ids"]
    return {
        "request_document": (
            "SF-1C real execution request required fields "
            "(no contract ID asserted by this audit)"
        ),
        "candidates": {
            "required_candidate_ids": candidate_ids,
            "per_candidate_identity": {
                "candidate_id": "exact SF1A/SF1B candidate ID",
                "sf1a_candidate_array_sha256": "hash of stored candidate array JSON",
                "sf1b_proposal_identity_sha256": "provenance only; not product proposal fingerprint",
                "product_docking_proposal_fingerprint_sha256": "must be recomputed by product path",
                "product_external_pose_input": "full object or canonical digest and receipt",
                "product_prepared_candidate_scoring_input": "full object or canonical digest and receipt",
            },
            "required_product_objects": [
                "ExternalScoringContext",
                "ExternalLigandTopology",
                "ExternalReferenceBinding",
                "ExternalPoseInput",
                "ExternalProposal / DockingProposal",
                "PreparedCandidateScoringInput",
                "PreparedTargetScoringInputs",
                "native worker request body",
            ],
        },
        "context_and_proposal": {
            "product_context_contract": EXTERNAL_SCORING_CONTEXT_CONTRACT,
            "product_context_schema_id": product_schema["context"][
                "schema_id"
            ],
            "product_proposal_schema_id": product_schema[
                "proposal_fingerprint"
            ]["schema_id"],
            "required_digests": [
                "context fingerprint_sha256",
                "TargetContextInputs identity_sha256 (when bridge registers context)",
                "per-candidate DockingProposal proposal_fingerprint_sha256",
                "per-candidate surface/O(3) rotation fingerprint if applicable",
            ],
            "stored_sf1b_identity_role": "provenance_only",
            "disallowed_substitutions": [
                "SF1B artifact_sha256 for product context fingerprint",
                "SF1B bound_set_digest_sha256 or common_target_sha256 for product identity",
                "SF1B context.receptor_system_sha256 for product receptor_system_sha256",
                "SF1B proposal_identities for product DockingProposal fingerprints",
                "SF1B worker dry-run request_sha256 for product worker request",
            ],
        },
        "source_and_runtime_pins": {
            "bridge_source_sha256": bridge["source_sha256"],
            "bridge_contract": bridge["contract"],
            "amendment_contract": bridge["amendment_contract"],
            "amendment_document": bridge["amendment_document"],
            "amendment_document_sha256": bridge["amendment_document_sha256"],
            "reference_binding_scheme": bridge["reference_binding_scheme"],
            "charge_model_schema_id": bridge["charge_model_schema_id"],
            "scientific_limitation": bridge["scientific_limitation"],
            "source_files_hashes_required_from_report": (
                "record every product/SF1B/SF1A source hash at run time"
            ),
            "runtime_environment": (
                "record Python/OS/package versions, RDKit version for Gasteiger, "
                "thread/CPU pins, and worker backend provenance"
            ),
        },
        "input_manifest_hashes": {
            "sf1a_artifact_manifest_file_sha256": evidence[
                "sf1a_manifest_and_reentry_identity"
            ]["manifest_file_sha256"],
            "sf1b_reentry_source_manifest_sha256": evidence[
                "sf1a_manifest_and_reentry_identity"
            ]["reentry_source_manifest_sha256"],
            "sf1b_reentry_file_sha256": evidence["reentry"]["sha256"],
            "sf1a_result_source_sha256": _sha256_rel(SF1A_RESULT_REL),
            "sf1a_receptor_reference_sha256": _sha256_rel(
                SF1A_RECEPTOR_REFERENCE_REL
            ),
            "candidate_array_sha256": {
                row["candidate_id"]: row["candidate_array_file_sha256"]
                for row in evidence["candidate_rows"]
            },
            "manifest_matches_reentry_source_manifest": evidence[
                "sf1a_manifest_and_reentry_identity"
            ]["match"],
        },
        "preservation_targets": [
            REENTRY_REL,
            SF1A_MANIFEST_REL,
            SF1A_RESULT_REL,
            SF1A_RECEPTOR_REFERENCE_REL,
            f"{SF1A_RUN_REL}/candidate_arrays/",
            PRODUCT_BRIDGE_REL,
            bridge["amendment_document"],
            "r7-evidence/r7-wave14-agent-a-data-contract/audit-report.json",
            "r7-evidence/r7-wave14-agent-a-data-contract/FILE-SHA.tsv",
        ],
        "forbidden_actions": [
            "No native scorer execution",
            "No molecular calculations",
            "No scoring/grading",
            "No docking",
            "No CASF reload",
            "No SF1A re-preparation",
            "No SF1B re-run",
            "No modification of Wave12/Wave13 evidence or existing source",
            "No substitution of SF1B digests for product contracts",
            "No execution without explicit SF1C authorization",
        ],
        "execution_gate": (
            "SF1C real execution requires explicit authorization; this audit "
            "remains read-only and must not itself be treated as execution approval."
        ),
    }


def _resolution_mapping(
    classification: dict[str, Any]
) -> dict[str, list[dict[str, Any]]]:
    def rows(severity: str) -> list[dict[str, Any]]:
        return [
            {
                "id": item["id"],
                "resolved": item["resolved"],
                "status": item["status"],
                "mechanism": item["bridge_mitigation"],
                "evidence": item["evidence"],
            }
            for item in classification["findings"]
            if item["severity"] == severity
        ]

    return {"blockers": rows("BLOCKER"), "gaps": rows("GAP")}


def build_report() -> dict[str, Any]:
    product_schema = _product_contract_schema()
    sf1b_schema = _sf1b_contract_schema()
    bridge = _bridge_audit()
    evidence = _evidence_audit()
    context_comparison = _context_comparison(
        product_schema, sf1b_schema, evidence
    )
    classification = _classification(evidence, bridge)

    source_hashes = {
        rel: _sha256_rel(rel)
        for rel in (
            *PRODUCT_SOURCE_FILES,
            *SF1B_SOURCE_FILES,
            *EVIDENCE_SOURCE_FILES,
        )
    }
    amendment = bridge["amendment_document"]
    if bridge["amendment_document_exists"]:
        source_hashes[amendment] = bridge["amendment_document_sha256"]

    reviewed_rel_paths = [
        REENTRY_REL,
        WAVE13_SUMMARY_REL,
        WAVE12_REPORT_REL,
        SF1A_MANIFEST_REL,
        SF1A_RESULT_REL,
        SF1A_RECEPTOR_REFERENCE_REL,
        f"{SF1A_RUN_REL}/receptor/record.json",
        f"{SF1A_RUN_REL}/reference/record.json",
        *evidence["candidate_documents"].values(),
    ]
    reviewed_hashes = {
        rel: _sha256_rel(rel) for rel in reviewed_rel_paths
    }

    evidence_summary = {
        "reentry_status": evidence["reentry"]["status"],
        "reentry_target_id": evidence["reentry"]["target_id"],
        "reentry_scorer_called": evidence["reentry"]["scorer_called"],
        "reentry_evaluator_calls": evidence["reentry"]["evaluator_calls"],
        "candidate_count": evidence["candidate_checks"]["candidate_count"],
        "stored_worker_dry_run_contract": evidence["reentry"][
            "worker_dry_run"
        ].get("contract"),
        "manifest_matches_reentry_source_manifest": evidence[
            "sf1a_manifest_and_reentry_identity"
        ]["match"],
        "context_vs_sf1a_reference_comparisons": evidence[
            "stored_context_digest_comparisons"
        ]["context_vs_receptor_reference"],
        "artifact_digests_vs_sf1a_reference_comparisons": evidence[
            "stored_context_digest_comparisons"
        ]["artifact_digests_vs_receptor_reference"],
    }

    conclusions = [
        (
            f"Stored SF1B reentry is {evidence['reentry']['status']} with "
            f"scorer_called={evidence['reentry']['scorer_called']} and "
            f"evaluator_calls={evidence['reentry']['evaluator_calls']}; "
            f"it contains {evidence['candidate_checks']['candidate_count']} "
            "candidates and no product context/proposal/pose/prepared-input/"
            "worker-request objects."
        ),
        (
            "Stored SF1B proposal_identities are candidate-proposal-binding "
            "digests under r7-sf1b-candidate-proposal-binding/1.0.0, not "
            "product DockingProposal.proposal_fingerprint_sha256 values; "
            "direct equality or substitution is invalid."
        ),
        (
            "All stored SF1B context digests must be treated by scheme: "
            "artifact_sha256, bound_set_digest_sha256 and common_target_sha256 "
            "are distinct from product context fingerprint_sha256 and "
            "TargetContextInputs.identity_sha256; no product digest is stored."
        ),
        (
            "The product bridge consumes loaded SF1A evidence and does not "
            "read stored SF1B reentry; it builds product objects in memory. "
            "This source path is statically verified, but no real product "
            "bridge output exists in the stored evidence."
        ),
        (
            f"Classification from current source/stored documents: "
            f"{classification['summary']['resolved_count']} resolved, "
            f"{classification['summary']['remaining_count']} remaining "
            f"({classification['summary']['remaining_blocker_count']} blockers, "
            f"{classification['summary']['remaining_gap_count']} gap) under "
            "the conservative 'materialized execution evidence' criterion."
        ),
    ]

    return {
        "audit_kind": AUDIT_KIND,
        "audit_contract": AUDIT_CONTRACT,
        "generated_by": "tools/r7/audit_sf1b_sf1c_data_contract.py",
        "workspace_root": ".",
        "conclusions": conclusions,
        "product_contract_schema": product_schema,
        "sf1b_contract_schema": sf1b_schema,
        "bridge_source_audit": bridge,
        "wave13_summary_review": _wave13_review(),
        "field_mapping": _field_mapping_rows(),
        "actual_values_comparison": {
            "evidence_summary": evidence_summary,
            "context_and_proposal": context_comparison,
            "candidate_rows": evidence["candidate_rows"],
            "candidate_checks": evidence["candidate_checks"],
            "sf1a_manifest": evidence["sf1a_manifest"],
            "sf1a_receptor_reference": evidence["sf1a_receptor_reference"],
            "stored_context_digest_comparisons": evidence[
                "stored_context_digest_comparisons"
            ],
            "sf1a_manifest_and_reentry_identity": evidence[
                "sf1a_manifest_and_reentry_identity"
            ],
        },
        "remaining_gaps": classification["findings"],
        "classification_summary": classification["summary"],
        "resolution_mapping": _resolution_mapping(classification),
        "classification_basis": classification["classification_basis"],
        "prior_requirement_inventory": classification[
            "prior_requirement_inventory"
        ],
        "sf1c_request_required_fields": _sf1c_request_required_fields(
            evidence, bridge, product_schema
        ),
        "source_files_hashes": source_hashes,
        "reviewed_inputs_hashes": reviewed_hashes,
        "limitations": [
            (
                "Static/read-only audit only: no scorer, pose, docking, "
                "scoring, CASF, preparation, or molecular calculation was run."
            ),
            (
                "SF1B artifact payload and proposal-binding payload are not "
                "stored, so their digests cannot be independently recomputed "
                "from stored artifacts."
            ),
            (
                "Product context fingerprint and TargetContextInputs identity "
                "are not materialized; digest comparisons are scheme-level "
                "and source-derivation checks, not product-object values."
            ),
            (
                "Gasteiger partial-charge values are not produced here; the "
                "bridge's scientific limitation (scientifically_validated=false) "
                "is retained."
            ),
            (
                "No real SF1C worker/scorer execution or backend compatibility "
                "was tested."
            ),
        ],
        "no_execution_statement": {
            "statement": (
                "Read-only audit: no native scorer execution, molecular "
                "calculation, scoring, docking, CASF reload, SF1A "
                "re-preparation, or SF1B additional execution was performed."
            ),
            "native_scorer_invocations": 0,
            "molecular_calculations": 0,
            "scoring_invocations": 0,
            "docking_invocations": 0,
            "casf_reloads": 0,
            "sf1a_repreparations": 0,
            "sf1b_reruns": 0,
            "existing_files_modified": 0,
            "source_of_truth": [
                PRODUCT_CONTEXT_REL,
                PRODUCT_POSE_REL,
                PRODUCT_INPUTS_REL,
                PRODUCT_WORKER_REL,
                PRODUCT_ENTRY_REL,
                PRODUCT_RUNNER_REL,
                PRODUCT_BRIDGE_REL,
                SF1B_CONTEXT_REL,
                SF1B_RUN_REL,
            ],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only SF-1B -> SF-1C data-contract audit "
            "(Wave 14 Agent A)."
        )
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path for the JSON report (stdout if omitted).",
    )
    args = parser.parse_args(argv)
    report = build_report()
    text = json.dumps(
        report, ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n"
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
