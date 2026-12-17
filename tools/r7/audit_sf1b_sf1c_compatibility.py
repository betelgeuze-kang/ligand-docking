#!/usr/bin/env python3
"""Static SF-1B -> SF-1C compatibility audit (read-only, zero scorer calls).

This tool parses the relevant source files with :mod:`ast` and reads stored
SF-1A JSON artifacts.  It deliberately does **not** import any
``betelgeuze_engine_v2`` module, never loads CASF input, never constructs or
calls ``NativeScorerV1`` (or any other scorer/native extension), and never
writes inside the SF-1A run directory.

The report classifies each compatibility area as ``PASS``, ``GAP`` or
``BLOCKER`` with ``path:line`` evidence and includes ``scorer_calls: 0``.

Exit codes:
    0 - audit completed (even if blocking findings were reported)
    1 - only with ``--fail-on-blocker`` and at least one BLOCKER finding
    2 - usage or I/O error
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT = "r7-sf1b-sf1c-compatibility-audit/1.0.0"
DEFAULT_SF1A_RUN = "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"

SOURCES: dict[str, str] = {
    "sf1b_context": "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py",
    "sf1b_run": "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py",
    "sf1b_cli": "tools/r7/run_sf1b_prepared_reentry.py",
    "preparation": "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "proposals": "betelgeuze_engine_v2/docking/proposals.py",
    "scoring_context": "betelgeuze_engine_v2/docking/external_scoring_context.py",
    "pose_adapter": "betelgeuze_engine_v2/docking/external_pose_adapter.py",
    "candidate_ingestion": "betelgeuze_engine_v2/docking/external_candidate_ingestion.py",
    "candidate_contract": "betelgeuze_engine_v2/docking/external_candidate_contract.py",
    "target_context": "betelgeuze_engine_v2/docking/external_target_context_contract.py",
    "scorer_inputs": "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py",
    "worker": "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "scorer_adapter": "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
    "serialization": "betelgeuze_engine_v2/molecular/serialization.py",
    "sf1b_context_contract_doc": "docs/r7/R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md",
    "sf1b_execution_request_doc": "docs/r7/R7-SF-1B-EXECUTION-REQUEST.md",
}

PRODUCT_SCORING_MODULES = (
    "scoring_context",
    "pose_adapter",
    "candidate_ingestion",
    "candidate_contract",
    "target_context",
    "scorer_inputs",
    "worker",
    "scorer_adapter",
)

PRODUCT_REFERENCE_FIELDS = (
    "reference_ligand_sha256",
    "reference_residue_sha256",
    "mapping_sha256",
    "coordinate_frame_id",
)

PRODUCT_TOPOLOGY_FIELDS = ("elements", "bonds", "formal_charges", "system_sha256")


class AuditError(ValueError):
    """Raised when the audit cannot be completed."""


# ---------------------------------------------------------------------------
# AST extraction helpers (source files are data; nothing is imported/executed)
# ---------------------------------------------------------------------------


def _parse(source: str) -> ast.Module:
    try:
        return ast.parse(source)
    except SyntaxError as exc:  # pragma: no cover - defensive only
        raise AuditError(f"cannot parse source: {exc}") from exc


def _function_node(
    node: ast.AST,
    function_name: str,
) -> ast.FunctionDef | ast.AsyncFunctionDef:
    for child in ast.walk(node):
        if child is node:
            continue
        if (
            isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            and child.name == function_name
        ):
            return child
    raise AuditError(f"function {function_name!r} not found")


def _class_node(tree: ast.Module, class_name: str) -> ast.ClassDef:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return node
    raise AuditError(f"class {class_name!r} not found")


def _method_node(
    tree: ast.Module,
    class_name: str,
    method_name: str,
) -> ast.FunctionDef | ast.AsyncFunctionDef:
    return _function_node(_class_node(tree, class_name), method_name)


def function_line(source: str, function_name: str) -> int:
    """Return the 1-based line of a top-level function."""

    node = _function_node(_parse(source), function_name)
    if node is not None and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return node.lineno
    raise AuditError(f"function {function_name!r} not found")


def method_line(source: str, class_name: str, method_name: str) -> int:
    """Return the 1-based line of a class method."""

    return _method_node(_parse(source), class_name, method_name).lineno


def class_line(source: str, class_name: str) -> int | None:
    """Return the 1-based line of a class, or ``None`` if absent."""

    try:
        return _class_node(_parse(source), class_name).lineno
    except AuditError:
        return None


def module_constants(source: str) -> dict[str, tuple[str, int]]:
    """Return module-level string constants as ``name -> (value, line)``."""

    tree = _parse(source)
    constants: dict[str, tuple[str, int]] = {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            targets = statement.targets
            value = statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            targets = [statement.target]
            value = statement.value
        else:
            continue
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                constants[target.id] = (value.value, statement.lineno)
    return constants


def class_fields(source: str, class_name: str) -> dict[str, int]:
    """Return annotated class fields as ``name -> line`` in declaration order."""

    tree = _parse(source)
    node = _class_node(tree, class_name)
    fields: dict[str, int] = {}
    for statement in node.body:
        if isinstance(statement, ast.AnnAssign) and isinstance(
            statement.target, ast.Name
        ):
            fields[statement.target.id] = statement.lineno
    return fields


def _dict_literal_keys(node: ast.Dict) -> dict[str, int]:
    keys: dict[str, int] = {}
    for key in node.keys:
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            keys.setdefault(key.value, key.lineno)
    return keys


def return_dict_keys(
    source: str,
    function_name: str,
    *,
    class_name: str | None = None,
) -> dict[str, int]:
    """Extract string keys of a dict literal returned by a function/method."""

    tree = _parse(source)
    node = (
        _method_node(tree, class_name, function_name)
        if class_name is not None
        else _function_node(tree, function_name)
    )
    keys: dict[str, int] = {}
    for child in ast.walk(node):
        if isinstance(child, ast.Return) and isinstance(child.value, ast.Dict):
            keys.update(_dict_literal_keys(child.value))
    if not keys:
        raise AuditError(f"no returned dict literal found for {function_name!r}")
    return keys


def return_nested_dict_keys(
    source: str,
    function_name: str,
    outer_key: str,
) -> dict[str, int]:
    """Extract keys of ``{outer_key: {...}}`` in a returned dict literal."""

    tree = _parse(source)
    node = _function_node(tree, function_name)
    for child in ast.walk(node):
        if not isinstance(child, ast.Return) or not isinstance(child.value, ast.Dict):
            continue
        for key, value in zip(child.value.keys, child.value.values):
            if (
                isinstance(key, ast.Constant)
                and key.value == outer_key
                and isinstance(value, ast.Dict)
            ):
                return _dict_literal_keys(value)
    raise AuditError(
        f"returned dict key {outer_key!r} not found in {function_name!r}"
    )


def call_dict_keys(
    source: str,
    function_name: str,
    callee_name: str,
) -> dict[str, int]:
    """Extract keys of a dict literal passed to ``callee_name(...)``."""

    tree = _parse(source)
    node = _function_node(tree, function_name)
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        callee = child.func
        name = (
            callee.id
            if isinstance(callee, ast.Name)
            else callee.attr
            if isinstance(callee, ast.Attribute)
            else None
        )
        if name != callee_name:
            continue
        for argument in child.args:
            if isinstance(argument, ast.Dict):
                return _dict_literal_keys(argument)
    raise AuditError(
        f"dict literal argument to {callee_name!r} not found in {function_name!r}"
    )


def assigned_dict_keys(
    source: str,
    function_name: str,
    variable_name: str,
) -> dict[str, int]:
    """Extract keys of a dict literal assigned to a local variable."""

    tree = _parse(source)
    node = _function_node(tree, function_name)
    for child in ast.walk(node):
        if isinstance(child, ast.Assign):
            targets = child.targets
            value = child.value
        elif isinstance(child, ast.AnnAssign) and child.value is not None:
            targets = [child.target]
            value = child.value
        else:
            continue
        if not isinstance(value, ast.Dict):
            continue
        if any(
            isinstance(target, ast.Name) and target.id == variable_name
            for target in targets
        ):
            return _dict_literal_keys(value)
    raise AuditError(
        f"assigned dict literal {variable_name!r} not found in {function_name!r}"
    )


def constructor_keywords(
    source: str,
    function_name: str,
    callee_name: str,
) -> dict[str, int]:
    """Extract keyword argument names passed to a constructor call."""

    tree = _parse(source)
    node = _function_node(tree, function_name)
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        callee = child.func
        name = (
            callee.id
            if isinstance(callee, ast.Name)
            else callee.attr
            if isinstance(callee, ast.Attribute)
            else None
        )
        if name != callee_name:
            continue
        keys: dict[str, int] = {}
        for keyword in child.keywords:
            if keyword.arg is not None:
                keys[keyword.arg] = keyword.value.lineno
        if keys:
            return keys
    raise AuditError(
        f"constructor call {callee_name!r} not found in {function_name!r}"
    )


def name_line(
    source: str,
    name: str,
    *,
    function_name: str | None = None,
) -> int:
    """Return the first line where a name is referenced."""

    tree = _parse(source)
    node: ast.AST = (
        _function_node(tree, function_name) if function_name is not None else tree
    )
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id == name:
            return child.lineno
    raise AuditError(f"name {name!r} not found")


def attribute_line(
    source: str,
    object_name: str,
    attribute_name: str,
    *,
    function_name: str | None = None,
) -> int:
    """Return the first line of ``<object_name>.<attribute_name>`` access."""

    tree = _parse(source)
    node: ast.AST = (
        _function_node(tree, function_name) if function_name is not None else tree
    )
    for child in ast.walk(node):
        if (
            isinstance(child, ast.Attribute)
            and child.attr == attribute_name
            and isinstance(child.value, ast.Name)
            and child.value.id == object_name
        ):
            return child.lineno
    raise AuditError(f"attribute {object_name}.{attribute_name} not found")


def string_line(source: str, substring: str) -> int:
    """Return the first line containing a literal substring (diagnostic aid)."""

    for number, line in enumerate(source.splitlines(), start=1):
        if substring in line:
            return number
    raise AuditError(f"literal substring {substring!r} not found")


# ---------------------------------------------------------------------------
# Stored SF-1A artifact reader (JSON only; read-only)
# ---------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise AuditError(f"cannot hash {path}: {exc}") from exc
    return digest.hexdigest()


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AuditError(f"cannot read JSON artifact {path}: {exc}") from exc


def _collect_keys(value: Any, found: set[str] | None = None) -> set[str]:
    if found is None:
        found = set()
    if isinstance(value, Mapping):
        found.update(str(key) for key in value)
        for child in value.values():
            _collect_keys(child, found)
    elif isinstance(value, list):
        for child in value:
            _collect_keys(child, found)
    return found


def _matching_keys(keys: set[str], needles: Sequence[str]) -> list[str]:
    lowered = {key.lower() for key in keys}
    matches: set[str] = set()
    for needle in needles:
        matches.update(key for key in keys if needle in key.lower() or needle in lowered)
    return sorted(matches)


def audit_sf1a_run(run_dir: Path) -> dict[str, Any]:
    """Summarize the stored SF-1A artifacts needed by SF-1C (read-only)."""

    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        raise AuditError(f"SF-1A run directory does not exist: {run_dir}")

    manifest_path = run_dir / "artifact_manifest.json"
    result_path = run_dir / "result.json"
    if not manifest_path.is_file():
        raise AuditError(f"SF-1A manifest is missing: {manifest_path}")
    if not result_path.is_file():
        raise AuditError(f"SF-1A result file is missing: {result_path}")

    manifest = _load_json(manifest_path)
    result = _load_json(result_path)
    if not isinstance(manifest, Mapping):
        raise AuditError("SF-1A artifact manifest is not a JSON object")
    if not isinstance(result, Mapping):
        raise AuditError("SF-1A result is not a JSON object")

    required_ids = manifest.get("required_candidate_ids")
    if not isinstance(required_ids, list) or not all(
        isinstance(item, str) for item in required_ids
    ):
        raise AuditError("SF-1A manifest has no valid required_candidate_ids")
    candidate_ids = list(required_ids)

    candidates: list[dict[str, Any]] = []
    topology_file_hashes: set[str] = set()
    topology_digests: set[str] = set()
    charge_digests: set[str] = set()
    candidate_files_complete = True

    for candidate_id in candidate_ids:
        record_path = run_dir / "ligands" / candidate_id / "record.json"
        topology_path = run_dir / "ligands" / candidate_id / "topology.json"
        record_present = record_path.is_file()
        topology_present = topology_path.is_file()
        if not record_present or not topology_present:
            candidate_files_complete = False
        record = _load_json(record_path) if record_present else {}
        topology = _load_json(topology_path) if topology_present else {}
        source_record = record.get("source_record") if isinstance(record, Mapping) else {}
        if not isinstance(source_record, Mapping):
            source_record = {}
        digests = record.get("digests") if isinstance(record, Mapping) else {}
        if not isinstance(digests, Mapping):
            digests = {}
        all_keys = _collect_keys(record) | _collect_keys(topology)
        partial_keys = sorted(
            key for key in all_keys if "partial" in key.lower()
        )
        atom_name_keys = sorted(
            key for key in all_keys if "atom_name" in key.lower()
        )
        topology_digest = digests.get("topology_sha256")
        charge_digest = digests.get("charge_sha256")
        if isinstance(topology_digest, str):
            topology_digests.add(topology_digest)
        if isinstance(charge_digest, str):
            charge_digests.add(charge_digest)
        if topology_present:
            topology_file_hashes.add(_sha256_file(topology_path))
        candidates.append(
            {
                "candidate_id": candidate_id,
                "record_present": record_present,
                "topology_present": topology_present,
                "record_contract": record.get("contract")
                if isinstance(record, Mapping)
                else None,
                "identity_sha256": digests.get("identity_sha256"),
                "coordinates_sha256": digests.get("coordinates_sha256"),
                "topology_sha256": topology_digest,
                "charge_sha256": charge_digest,
                "prepared_coordinate_sha256": source_record.get(
                    "prepared_coordinate_sha256"
                ),
                "charge_model": source_record.get("charge_model"),
                "atom_count": record.get("atom_count")
                if isinstance(record, Mapping)
                else None,
                "partial_charge_keys": partial_keys,
                "atom_name_keys": atom_name_keys,
                "elements_key_present": "elements" in all_keys,
                "has_formal_charges": "formal_charges" in all_keys,
            }
        )

    reference_record_path = run_dir / "reference" / "record.json"
    receptor_record_path = run_dir / "receptor" / "record.json"
    reference_present = reference_record_path.is_file()
    receptor_present = receptor_record_path.is_file()
    reference = _load_json(reference_record_path) if reference_present else {}
    receptor = _load_json(receptor_record_path) if receptor_present else {}
    reference_source = (
        reference.get("source_record") if isinstance(reference, Mapping) else {}
    )
    if not isinstance(reference_source, Mapping):
        reference_source = {}
    reference_binding = reference_source.get("record", {})
    if not isinstance(reference_binding, Mapping):
        reference_binding = {}
    reference_keys = _collect_keys(reference)
    reference_fields_present = {
        field: field in reference_keys for field in PRODUCT_REFERENCE_FIELDS
    }
    receptor_source = (
        receptor.get("source_record") if isinstance(receptor, Mapping) else {}
    )
    if not isinstance(receptor_source, Mapping):
        receptor_source = {}

    result_payload = result.get("result")
    if not isinstance(result_payload, Mapping):
        result_payload = {}
    counts = manifest.get("counts")
    if not isinstance(counts, Mapping):
        counts = {}

    complete_artifacts = bool(
        manifest.get("complete") is True
        and manifest.get("status") == "COMPLETED"
        and candidate_files_complete
        and reference_present
        and receptor_present
        and len(candidate_ids) == 4
    )

    return {
        "run_dir": str(run_dir),
        "manifest_sha256": _sha256_file(manifest_path),
        "manifest_contract": manifest.get("contract"),
        "store_contract": manifest.get("store_contract"),
        "manifest_status": manifest.get("status"),
        "manifest_complete": manifest.get("complete"),
        "required_candidate_ids": candidate_ids,
        "candidate_statuses": manifest.get("candidate_statuses"),
        "counts": {
            "completed_candidates": counts.get("completed_candidates"),
            "failed_candidates": counts.get("failed_candidates"),
            "required_candidates": counts.get("required_candidates"),
        },
        "candidate_files_complete": candidate_files_complete,
        "reference_present": reference_present,
        "receptor_present": receptor_present,
        "complete_artifacts": complete_artifacts,
        "candidates": candidates,
        "candidate_topology_artifact_unique_count": len(topology_file_hashes),
        "candidate_topology_digest_unique_count": len(topology_digests),
        "candidate_charge_digest_unique_count": len(charge_digests),
        "all_candidates_share_topology_artifact": len(topology_file_hashes) == 1,
        "all_candidates_share_topology_digest": len(topology_digests) == 1,
        "all_candidates_share_charge_digest": len(charge_digests) == 1,
        "reference": {
            "contract": reference.get("contract")
            if isinstance(reference, Mapping)
            else None,
            "product_reference_fields_present": reference_fields_present,
            "all_product_reference_fields_present": all(
                reference_fields_present.values()
            ),
            "coordinate_frame": reference_binding.get("coordinate_frame"),
            "mapping_sha256": reference_binding.get("mapping_sha256"),
            "partial_charge_keys": sorted(
                key for key in reference_keys if "partial" in key.lower()
            ),
            "atom_name_keys": sorted(
                key for key in reference_keys if "atom_name" in key.lower()
            ),
        },
        "receptor": {
            "contract": receptor.get("contract")
            if isinstance(receptor, Mapping)
            else None,
            "atom_count": receptor.get("atom_count")
            if isinstance(receptor, Mapping)
            else None,
            "receptor_system_sha256": receptor_source.get("receptor_system_sha256"),
            "receptor_coordinates_sha256": receptor_source.get(
                "receptor_coordinates_sha256"
            ),
            "pocket_definition_sha256": receptor_source.get(
                "pocket_definition_sha256"
            ),
        },
        "result": {
            "contract": result.get("contract"),
            "kind": result.get("kind"),
            "scorer_status": result.get("scorer_status"),
            "runner_scorer_called": result_payload.get("scorer_called"),
            "evaluator_calls_before": result_payload.get("evaluator_calls_before"),
            "evaluator_calls_after": result_payload.get("evaluator_calls_after"),
        },
        "artifact_policy": {
            "read_only": True,
            "json_only": True,
            "scorer_calls": 0,
        },
    }


# ---------------------------------------------------------------------------
# Report construction
# ---------------------------------------------------------------------------


def _source_texts(root: Path) -> dict[str, str]:
    texts: dict[str, str] = {}
    for key, relative in SOURCES.items():
        path = root / relative
        try:
            texts[key] = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise AuditError(f"cannot read source file {path}: {exc}") from exc
    return texts


def _loc(key: str, line: int | None) -> str:
    if line is None:
        return SOURCES[key]
    return f"{SOURCES[key]}:{line}"


def _text_loc(key: str, line: int) -> str:
    return f"{SOURCES[key]}:{line}"


def _diff(actual: set[str], required: set[str]) -> tuple[list[str], list[str]]:
    return sorted(required - actual), sorted(actual - required)


def _finding(
    finding_id: str,
    title: str,
    status: str,
    area: str,
    actual: str,
    required: str,
    difference: str,
    evidence: Sequence[str],
    fix: str,
    *,
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": finding_id,
        "title": title,
        "status": status,
        "area": area,
        "actual": actual,
        "required": required,
        "difference": difference,
        "evidence": list(evidence),
        "fix": fix,
    }
    if details:
        entry["details"] = dict(details)
    return entry


def _product_reference_locations(
    texts: Mapping[str, str],
    needles: Sequence[str] = ("r7_sf1b", "r7_sf1a", "AuthenticatedContext"),
) -> list[str]:
    locations: list[str] = []
    for key in PRODUCT_SCORING_MODULES:
        for number, line in enumerate(texts[key].splitlines(), start=1):
            if any(needle in line for needle in needles):
                locations.append(f"{SOURCES[key]}:{number}: {line.strip()}")
    return locations


def build_compatibility_report(
    repo_root: str | Path,
    sf1a_run: str | Path,
) -> dict[str, Any]:
    """Build the deterministic compatibility report without executing product code."""

    root = Path(repo_root).resolve()
    run_path = Path(sf1a_run)
    if not run_path.is_absolute():
        run_path = root / run_path
    run_path = run_path.resolve()

    texts = _source_texts(root)
    artifacts = audit_sf1a_run(run_path)

    sf1b_context_source = texts["sf1b_context"]
    sf1b_run_source = texts["sf1b_run"]
    prep_source = texts["preparation"]
    proposals_source = texts["proposals"]
    scoring_context_source = texts["scoring_context"]
    pose_source = texts["pose_adapter"]
    ingestion_source = texts["candidate_ingestion"]
    candidate_contract_source = texts["candidate_contract"]
    target_context_source = texts["target_context"]
    scorer_inputs_source = texts["scorer_inputs"]
    worker_source = texts["worker"]
    adapter_source = texts["scorer_adapter"]
    serialization_source = texts["serialization"]
    contract_doc_source = texts["sf1b_context_contract_doc"]
    execution_request_source = texts["sf1b_execution_request_doc"]

    sf1b_context_constants = module_constants(sf1b_context_source)
    sf1b_run_constants = module_constants(sf1b_run_source)
    prep_constants = module_constants(prep_source)
    product_context_constants = module_constants(scoring_context_source)
    worker_constants = module_constants(worker_source)

    sf1b_context_fields = class_fields(
        sf1b_context_source, "AuthenticatedContext"
    )
    sf1b_to_dict_keys = return_dict_keys(
        sf1b_context_source,
        "to_dict",
        class_name="AuthenticatedContext",
    )
    sf1b_identity_keys = call_dict_keys(
        sf1b_context_source, "candidate_proposal_identities", "_sha"
    )
    sf1b_identity_line = function_line(
        sf1b_context_source, "candidate_proposal_identities"
    )
    sf1b_order_check_line = string_line(
        sf1b_context_source, "candidate identity order mismatch"
    )
    contract_doc_version_line = string_line(
        contract_doc_source, "r7-sf1b-prepared-context/1.0.0"
    )
    contract_doc_fingerprint_claim_line = string_line(
        contract_doc_source, "DockingProposal fingerprint"
    )
    execution_request_sf1c_only_line = string_line(
        execution_request_source, "SF-1C는 이 결과와 SF-1A artifact만 소비한다"
    )
    execution_request_identity_line = string_line(
        execution_request_source, "identity를 재계산·변경하지 않는다"
    )
    execution_request_context_freeze_line = string_line(
        execution_request_source, "SF-1C는 이 context·proposal identity·artifact digest를 그대로"
    )
    execution_request_version_line = string_line(
        execution_request_source, "r7-sf1b-prepared-context/1.1.0"
    )
    sf1b_build_context_line = function_line(
        sf1b_context_source, "build_authenticated_context"
    )
    sf1b_context_class_line = class_line(
        sf1b_context_source, "AuthenticatedContext"
    )
    sf1b_context_contract_value, sf1b_context_contract_line = (
        sf1b_context_constants.get("CONTEXT_CONTRACT", ("", 0))
    )
    sf1b_proposal_binding_value, sf1b_proposal_binding_line = (
        sf1b_context_constants.get("PROPOSAL_BINDING_CONTRACT", ("", 0))
    )
    sf1b_worker_contract_value, sf1b_worker_contract_line = (
        sf1b_run_constants.get("NATIVE_WORKER_REQUEST_CONTRACT", ("", 0))
    )
    sf1b_worker_payload_keys = return_dict_keys(
        sf1b_run_source, "_native_worker_request_payload"
    )
    sf1b_worker_payload_line = function_line(
        sf1b_run_source, "_native_worker_request_payload"
    )
    prep_fingerprint_keys = call_dict_keys(
        prep_source, "docking_proposal_fingerprint", "_canonical_sha256"
    )
    prep_fingerprint_line = function_line(
        prep_source, "docking_proposal_fingerprint"
    )
    prep_fingerprint_contract_value, prep_fingerprint_contract_line = (
        prep_constants.get("DOCKING_PROPOSAL_FINGERPRINT_CONTRACT", ("", 0))
    )
    product_proposal_fingerprint_keys = assigned_dict_keys(
        proposals_source, "_proposal_fingerprint", "payload"
    )
    product_proposal_fingerprint_line = function_line(
        proposals_source, "_proposal_fingerprint"
    )

    product_context_fields = class_fields(
        scoring_context_source, "ExternalScoringContext"
    )
    product_topology_fields = class_fields(
        scoring_context_source, "ExternalLigandTopology"
    )
    product_reference_fields = class_fields(
        scoring_context_source, "ExternalReferenceBinding"
    )
    product_context_class_line = class_line(
        scoring_context_source, "ExternalScoringContext"
    )
    product_context_to_dict_keys = return_dict_keys(
        scoring_context_source,
        "to_dict",
        class_name="ExternalScoringContext",
    )
    product_context_contract_value, product_context_contract_line = (
        product_context_constants.get("EXTERNAL_SCORING_CONTEXT_CONTRACT", ("", 0))
    )
    product_context_schema_value, product_context_schema_line = (
        product_context_constants.get("_CONTEXT_SCHEMA", ("", 0))
    )

    worker_contract_value, worker_contract_line = worker_constants.get(
        "WORKER_REQUEST_CONTRACT", ("", 0)
    )
    worker_context_schema_value, worker_context_schema_line = (
        worker_constants.get("_CONTEXT_SCHEMA_ID", ("", 0))
    )
    worker_payload_keys = return_dict_keys(worker_source, "build_worker_payload")
    worker_payload_line = function_line(worker_source, "build_worker_payload")
    worker_target_keys = return_nested_dict_keys(
        worker_source, "build_worker_payload", "target"
    )
    worker_reconstruct_line = function_line(worker_source, "_reconstruct_context")
    worker_context_kwargs = constructor_keywords(
        worker_source, "_reconstruct_context", "ExternalScoringContext"
    )
    worker_schema_check_line = name_line(
        worker_source, "_CONTEXT_SCHEMA_ID", function_name="_reconstruct_context"
    )
    worker_roundtrip_line = string_line(
        worker_source, "does not round-trip exactly"
    )
    try:
        worker_bug_line: int | None = attribute_line(
            worker_source,
            "context",
            "ligand_system_sha256",
            function_name="_run_worker",
        )
    except AuditError:
        worker_bug_line = None
    worker_ligand_authority_line = attribute_line(
        worker_source,
        "authority",
        "ligand_system_sha256",
        function_name="_reconstruct_systems",
    )
    if worker_bug_line is None:
        worker_fix_line: int | None = string_line(
            worker_source, "context.ligand_topology.system_sha256"
        )
    else:
        worker_fix_line = None

    pose_fields = class_fields(pose_source, "ExternalPoseInput")
    pose_adapt_line = function_line(pose_source, "adapt_external_pose")
    ingestion_class_line = class_line(
        candidate_contract_source, "ExternalCandidateSource"
    )
    ingestion_func_line = function_line(
        ingestion_source, "ingest_external_candidate"
    )
    ingestion_bridge_line = function_line(
        ingestion_source, "bridge_decoded_candidate"
    )
    target_inputs_line = class_line(target_context_source, "TargetContextInputs")
    shared_context_line = class_line(
        scoring_context_source, "SharedExternalScoringContextRegistry"
    )
    scorer_inputs_line = class_line(
        scorer_inputs_source, "PreparedTargetScoringInputs"
    )
    prepare_target_line = function_line(
        scorer_inputs_source, "prepare_target_scoring_inputs"
    )
    scorer_adapter_authority_line = function_line(
        adapter_source, "verify_scorer_context_authority"
    )
    serialization_line = function_line(
        serialization_source, "canonical_system_sha256"
    )

    # ------------------------------------------------------------------
    # Field comparisons
    # ------------------------------------------------------------------
    product_context_doc_keys = set(product_context_to_dict_keys)
    sf1b_context_doc_keys = set(sf1b_to_dict_keys)
    context_missing, context_extra = _diff(
        sf1b_context_doc_keys, product_context_doc_keys
    )
    context_product_kwargs = set(worker_context_kwargs)
    context_kwargs_missing = sorted(context_product_kwargs - set(product_context_fields))
    context_kwargs_extra = sorted(set(product_context_fields) - context_product_kwargs)

    proposal_missing, proposal_extra = _diff(
        set(sf1b_identity_keys), set(product_proposal_fingerprint_keys)
    )
    proposal_intersection = sorted(
        set(sf1b_identity_keys) & set(product_proposal_fingerprint_keys)
    )

    worker_request_missing, worker_request_extra = _diff(
        set(sf1b_worker_payload_keys), set(worker_payload_keys)
    )
    product_context_required = sorted(
        set(product_context_fields) | {"schema_id"}
    )

    required_pose_fields = set(pose_fields)
    sf1b_candidate_fields = {
        "candidate_id",
        "proposal_identity_sha256",
        "topology_sha256",
        "charge_sha256",
        "prepared_ligand_sha256",
        "atom_count",
        "heavy_atom_count",
    }
    pose_missing, pose_extra = _diff(sf1b_candidate_fields, required_pose_fields)

    reference_missing = sorted(
        field
        for field in product_reference_fields
        if field not in sf1b_context_fields
    )
    topology_missing = sorted(
        field for field in PRODUCT_TOPOLOGY_FIELDS if field not in sf1b_context_fields
    )
    context_missing_scorer = sorted(
        field
        for field in (
            "scorer_id",
            "scorer_version",
            "scorer_config_sha256",
            "problem_fingerprint_sha256",
            "search_space_fingerprint_sha256",
        )
        if field not in sf1b_context_fields
    )

    product_reference_refs = _product_reference_locations(texts)

    # ------------------------------------------------------------------
    # Findings
    # ------------------------------------------------------------------
    findings: list[dict[str, Any]] = []

    findings.append(
        _finding(
            "SF1A-ARTIFACTS-001",
            "Stored SF-1A artifacts are complete and readable read-only inputs",
            "PASS" if artifacts["complete_artifacts"] else "GAP",
            "stored SF-1A artifacts",
            (
                f"manifest status={artifacts['manifest_status']!r}, "
                f"complete={artifacts['manifest_complete']!r}, "
                f"candidates={len(artifacts['required_candidate_ids'])}, "
                f"canonical+reference+receptor present={artifacts['complete_artifacts']}"
            ),
            "complete completed SF-1A run with the four pinned candidates and readable "
            "ligand/reference/receptor JSON artifacts",
            (
                "stored run and all required JSON artifacts are present"
                if artifacts["complete_artifacts"]
                else "stored SF-1A run is incomplete or a required artifact is missing"
            ),
            [
                f"{run_path}/artifact_manifest.json: status={artifacts['manifest_status']}",
                f"{run_path}/result.json: scorer_status={artifacts['result']['scorer_status']}",
                f"{run_path}/ligands/<candidate>/record.json (4 candidates)",
                f"{run_path}/reference/record.json",
                f"{run_path}/receptor/record.json",
            ],
            "No fix required for reading artifacts. SF-1C must not mutate this directory.",
            details={
                "required_candidate_ids": artifacts["required_candidate_ids"],
                "manifest_sha256": artifacts["manifest_sha256"],
                "candidate_counts": artifacts["counts"],
                "result_scorer_called": artifacts["result"]["runner_scorer_called"],
            },
        )
    )

    findings.append(
        _finding(
            "CANDIDATE-IDENTITY-GRANULARITY-001",
            "SF-1B emits one deterministic identity per candidate in pinned order",
            "PASS",
            "candidate proposal binding granularity",
            (
                "candidate_proposal_identities returns one sha256 per candidate "
                "keyed by candidate_id; the payload binds candidate_id, prepared "
                "ligand digest, topology/charge digest and atom counts; order is "
                "checked against context.candidate_bindings"
            ),
            "per-candidate identity suitable for SF-1C bookkeeping",
            "candidate coverage and pinned ordering are present; value semantics vs "
            "product DockingProposal.fingerprint_sha256 are NOT compatible (see "
            "PROPOSAL-IDENTITY-001)",
            [
                _loc("sf1b_context", sf1b_identity_line),
                _loc(
                    "sf1b_context",
                    min(sf1b_identity_keys.values()) if sf1b_identity_keys else None,
                ),
                _loc("sf1b_context", sf1b_order_check_line),
            ],
            "Keep these identities as SF-1B provenance only; do not treat them as "
            "DockingProposal fingerprints.",
            details={
                "candidate_count": len(artifacts["required_candidate_ids"]),
                "identity_keys": sorted(sf1b_identity_keys),
            },
        )
    )

    findings.append(
        _finding(
            "CTX-SCHEMA-001",
            "SF-1B AuthenticatedContext is not an ExternalScoringContext document",
            "BLOCKER",
            "authenticated common context schema",
            (
                f"contract={sf1b_context_contract_value!r}; context document keys="
                f"{sorted(sf1b_context_doc_keys)}; no product schema_id"
            ),
            (
                f"contract={product_context_contract_value!r}; schema_id="
                f"{product_context_schema_value!r}; keys={sorted(product_context_doc_keys)}; "
                "worker requires exact to_dict() round-trip"
            ),
            (
                f"missing keys={context_missing}; extra keys={context_extra}; "
                f"contract differs={sf1b_context_contract_value != product_context_contract_value}"
            ),
            [
                _loc("sf1b_context", sf1b_context_contract_line),
                _loc("sf1b_context", sf1b_context_class_line),
                _loc(
                    "sf1b_context",
                    min(sf1b_to_dict_keys.values()) if sf1b_to_dict_keys else None,
                ),
                _loc("scoring_context", product_context_contract_line),
                _loc("scoring_context", product_context_schema_line),
                _loc("scoring_context", product_context_class_line),
                _loc("worker", worker_context_schema_line),
                _loc("worker", worker_schema_check_line),
                _loc("worker", worker_reconstruct_line),
                _loc("worker", worker_roundtrip_line),
            ],
            "In a future approved wave, add an explicit adapter that emits the exact "
            "ExternalScoringContext schema (including schema_id) or revise the SF-1B "
            "contract. Passing AuthenticatedContext unchanged is rejected by "
            "external_real_scorer_worker._reconstruct_context (schema check and exact "
            "round-trip).",
            details={
                "sf1b_context_keys": sorted(sf1b_context_doc_keys),
                "product_context_keys": sorted(product_context_doc_keys),
                "missing_keys": context_missing,
                "extra_keys": context_extra,
                "worker_constructor_kwargs_equal_product_fields": not (
                    context_kwargs_missing or context_kwargs_extra
                ),
            },
        )
    )

    findings.append(
        _finding(
            "PROPOSAL-IDENTITY-001",
            "SF-1B proposal_identity_sha256 is not the product canonical "
            "DockingProposal fingerprint",
            "BLOCKER",
            "proposal identity",
            (
                "SF-1B identity = sha256({contract, candidate_id, "
                "docking_proposal_fingerprint_sha256, authenticated_context_sha256, "
                "topology_sha256, charge_sha256, prepared_ligand_sha256, atom_count, "
                "heavy_atom_count}); embedded docking_proposal_fingerprint is a "
                "preparation-level digest over bound-set/candidate metadata"
            ),
            (
                "DockingProposal.fingerprint_sha256 = sha256 of product "
                "_proposal_fingerprint payload containing schema_id, proposal_index, "
                "seed, problem/search/coordinate fingerprints, parent/refiner fields, "
                "torsion_angles, rotation and translation"
            ),
            (
                f"missing product fingerprint keys={proposal_missing}; extra SF-1B "
                f"identity keys={proposal_extra}; intersection={proposal_intersection}"
            ),
            [
                _loc("sf1b_context", sf1b_identity_line),
                _loc(
                    "sf1b_context",
                    min(sf1b_identity_keys.values()) if sf1b_identity_keys else None,
                ),
                _loc("preparation", prep_fingerprint_contract_line),
                _loc("preparation", prep_fingerprint_line),
                _loc(
                    "preparation",
                    min(prep_fingerprint_keys.values())
                    if prep_fingerprint_keys
                    else None,
                ),
                _loc("proposals", product_proposal_fingerprint_line),
                _loc(
                    "proposals",
                    min(product_proposal_fingerprint_keys.values())
                    if product_proposal_fingerprint_keys
                    else None,
                ),
            ],
            "Do not equate or recompute SF-1B proposal identities as product proposal "
            "fingerprints. In an approved SF-1C adapter, construct the product "
            "ExternalPoseInput and DockingProposal from actual pose coordinates and "
            "transforms (adapt_external_pose), then use the resulting "
            "DockingProposal.fingerprint_sha256; retain SF-1B identity separately as "
            "provenance.",
            details={
                "sf1b_identity_keys": sorted(sf1b_identity_keys),
                "product_fingerprint_keys": sorted(product_proposal_fingerprint_keys),
                "missing_product_keys": proposal_missing,
                "extra_sf1b_keys": proposal_extra,
                "embedded_proposal_fingerprint_contract": (
                    prep_fingerprint_contract_value
                ),
            },
        )
    )

    findings.append(
        _finding(
            "CONTRACT-CONFLICT-001",
            "SF-1C execution contract requires using the SF-1B context and proposal "
            "identities unchanged, which the product scoring path cannot accept",
            "BLOCKER",
            "SF-1C execution contract vs product requirements",
            (
                "SF-1C is told to use the SF-1B context, proposal identities and "
                "artifact digests unchanged; SF-1C may not create a context outside "
                "the SF-1B approval scope or recompute identities. The product "
                "scoring path requires ExternalScoringContext fields and a "
                "DockingProposal.fingerprint_sha256 that SF-1B does not emit"
            ),
            (
                "SF-1C contract must either (a) explicitly permit a newly approved "
                "adapter that constructs the product native context and proposal "
                "fingerprints from SF-1B/SF-1A artifacts, or (b) redefine SF-1B to "
                "emit those product artifacts. The present contract provides no "
                "compliant SF-1C path"
            ),
            (
                "SF-1B hand-off shape (AuthenticatedContext + binding identities) != "
                "product input shape (ExternalScoringContext + ExternalPoseInput + "
                "DockingProposal); the contract forbids the exact transformation "
                "that is required"
            ),
            [
                f"{SOURCES['sf1b_execution_request_doc']}:{execution_request_sf1c_only_line}",
                f"{SOURCES['sf1b_execution_request_doc']}:{execution_request_identity_line}",
                f"{SOURCES['sf1b_execution_request_doc']}:{execution_request_context_freeze_line}",
                _loc("scoring_context", product_context_class_line),
                _loc("pose_adapter", pose_adapt_line),
                _loc("proposals", product_proposal_fingerprint_line),
            ],
            "Before any SF-1C scoring, amend the SF-1C execution request in a future "
            "approved wave to authorize an explicit product-context/proposal adapter "
            "(and preserve SF-1B identities as provenance), or revise the SF-1B "
            "artifact contract to emit native product artifacts. Do not silently "
            "rebuild or rename fields under the current contract.",
            details={
                "execution_request_lines": {
                    "sf1c_only_consumes": execution_request_sf1c_only_line,
                    "do_not_recompute_identity": execution_request_identity_line,
                    "use_context_unchanged": execution_request_context_freeze_line,
                }
            },
        )
    )

    findings.append(
        _finding(
            "DOC-CONTRACT-001",
            "SF-1B contract document is stale on the context version and labels the "
            "preparation fingerprint as a DockingProposal fingerprint",
            "GAP",
            "SF-1B contract documentation",
            (
                "contract doc table lists CONTEXT_CONTRACT "
                "r7-sf1b-prepared-context/1.0.0, while the implementation and the "
                "execution request pin 1.1.0; the doc also calls "
                "prep.docking_proposal_fingerprint a DockingProposal fingerprint"
            ),
            (
                "contract documentation must match implementation constants "
                "(1.1.0) and must distinguish the preparation-binding fingerprint "
                "from the product canonical DockingProposal fingerprint"
            ),
            (
                "doc version 1.0.0 != code/execution-request version 1.1.0; "
                "'DockingProposal fingerprint' label is misleading because "
                "prep.docking_proposal_fingerprint covers prepared-record bindings, "
                "not product pose/transform fields"
            ),
            [
                f"{SOURCES['sf1b_context_contract_doc']}:{contract_doc_version_line}",
                f"{SOURCES['sf1b_context_contract_doc']}:{contract_doc_fingerprint_claim_line}",
                _loc("sf1b_context", sf1b_context_contract_line),
                f"{SOURCES['sf1b_execution_request_doc']}:{execution_request_version_line}",
                _loc("preparation", prep_fingerprint_line),
                _loc("proposals", product_proposal_fingerprint_line),
            ],
            "In a future documentation-only wave, update the contract doc version to "
            "1.1.0 and rename/clarify the SF-1B fingerprint as the preparation-level "
            "proposal binding fingerprint, explicitly not the product DockingProposal "
            "fingerprint.",
            details={
                "documented_context_contract": "r7-sf1b-prepared-context/1.0.0",
                "implemented_context_contract": sf1b_context_contract_value,
                "execution_request_context_contract": "r7-sf1b-prepared-context/1.1.0",
            },
        )
    )

    findings.append(
        _finding(
            "LIGAND-TOPOLOGY-001",
            "SF-1B does not emit the product ligand_topology structure or its digest "
            "domain",
            "BLOCKER",
            "ligand topology",
            (
                "SF-1B context has candidate_bindings (prep topology_sha256, "
                "charge_sha256) and ligand_system_sha256 (canonical_system_sha256 of "
                "each ligand system); it has no product ligand_topology object or "
                "elements/bonds/formal_charges payload and no product "
                "ligand_topology.system_sha256/structure_sha256"
            ),
            (
                "product context contains ligand_topology with fields "
                f"{sorted(product_topology_fields)} and worker reconstructs elements/"
                "bonds/formal_charges and verifies them against the ligand system; "
                "product topology system_sha256 and structure_sha256 are product "
                "schema digests"
            ),
            (
                "product ligand_topology field set is absent from SF-1B context; "
                "prep topology digest and canonical system digest are different "
                "domains from the product topology schema"
            ),
            [
                _loc("sf1b_context", sf1b_context_class_line),
                _loc("sf1b_context", sf1b_build_context_line),
                _loc("sf1b_context", sf1b_identity_line),
                _loc("scoring_context", product_context_class_line),
                _loc("scoring_context", product_context_class_line + 1),
                _loc("worker", worker_payload_line),
                _loc("serialization", serialization_line),
            ],
            "A future approved SF-1B→SF-1C adapter must re-read the SF-1A ligand "
            "topology (topology.json) and emit product ExternalLigandTopology "
            "(elements, bonds, formal_charges, system_sha256 = product schema digest) "
            "in a new context; SF-1B context alone is insufficient. If SF-1C is "
            "forbidden from creating a new context, the contract must be revised.",
            details={
                "missing_product_topology_fields_in_sf1b_context": topology_missing,
                "sf1b_context_has_ligand_topology": "ligand_topology"
                in sf1b_context_fields,
                "sf1b_context_has_ligand_system_sha256": "ligand_system_sha256"
                in sf1b_context_fields,
                "stored_candidates_share_topology_artifact": artifacts[
                    "all_candidates_share_topology_artifact"
                ],
                "stored_candidate_topology_digest_unique_count": artifacts[
                    "candidate_topology_digest_unique_count"
                ],
            },
        )
    )

    findings.append(
        _finding(
            "LIGAND-CHARGE-001",
            "Required ligand partial charges and charge model are absent",
            "BLOCKER",
            "ligand charge binding",
            (
                "SF-1B context exposes candidate charge_sha256 (prep formal-charge "
                "artifact digest) only; no ligand_partial_charges_sha256, no "
                "charge_model, and no partial-charge keys in stored SF-1A ligand "
                "records or topology files"
            ),
            (
                "product context requires charge_model and "
                "ligand_partial_charges_sha256; candidate pose adapter requires "
                "partial_charges_sha256 to equal context.ligand_partial_charges_sha256; "
                "prepared candidate input carries both topology_sha256 and "
                "topology_structure_sha256"
            ),
            (
                "partial charges and product charge-model binding are not emitted by "
                "SF-1B; SF-1A artifacts only carry formal_charges and "
                "charge_model='formal-charge/1.0.0' inside source_record.record"
            ),
            [
                _loc("sf1b_context", sf1b_context_class_line),
                _loc("sf1b_context", sf1b_identity_line),
                _loc("scoring_context", product_context_class_line),
                _loc("scoring_context", product_context_class_line + 8),
                _loc("pose_adapter", pose_adapt_line),
                _loc("scorer_inputs", prepare_target_line),
                f"{run_path}/ligands/1gpk_159/record.json (no partial-charge keys)",
                f"{run_path}/ligands/1gpk_159/topology.json (no partial-charge keys)",
            ],
            "Obtain an approved partial-charge model (or formally pin the existing "
            "charge model in the product contract), store/compute "
            "ligand_partial_charges_sha256, and emit SF-1B/SF-1C context fields with "
            "the approved product schema. This is not derivable from SF-1B outputs.",
            details={
                "sf1b_context_has_charge_model": "charge_model"
                in sf1b_context_fields,
                "sf1b_context_has_ligand_partial_charges_sha256": (
                    "ligand_partial_charges_sha256" in sf1b_context_fields
                ),
                "sf1a_candidate_charge_models": sorted(
                    {
                        str(candidate["charge_model"])
                        for candidate in artifacts["candidates"]
                        if candidate["charge_model"] is not None
                    }
                ),
                "sf1a_candidate_partial_charge_keys": [
                    candidate["partial_charge_keys"]
                    for candidate in artifacts["candidates"]
                ],
            },
        )
    )

    findings.append(
        _finding(
            "LIGAND-REFERENCE-001",
            "Product reference binding fields are absent from SF-1B context",
            "BLOCKER",
            "reference ligand binding",
            (
                "SF-1B context has reference_sha256, reference_coordinates_sha256 and "
                "reference_identity_sha256 only; product reference fields "
                f"{sorted(product_reference_fields)} are absent"
            ),
            (
                "product ExternalReferenceBinding requires exactly "
                f"{sorted(product_reference_fields)} and its fingerprint_sha256 is "
                "sha256(ExternalReferenceBinding.to_dict())"
            ),
            (
                f"missing from SF-1B context={reference_missing}; SF-1B stored "
                f"reference artifact product-field presence="
                f"{artifacts['reference']['product_reference_fields_present']}; "
                f"coordinate_frame={artifacts['reference']['coordinate_frame']!r} "
                "but no coordinate_frame_id"
            ),
            [
                _loc("sf1b_context", sf1b_context_class_line),
                _loc("sf1b_context", sf1b_build_context_line),
                _loc("scoring_context", product_context_class_line),
                _loc("scoring_context", product_context_class_line + 8),
                f"{run_path}/reference/record.json (mapping_sha256 present; no product "
                "reference_ligand_sha256/reference_residue_sha256/coordinate_frame_id)",
                _loc("pose_adapter", pose_adapt_line),
            ],
            "In a future approved adapter, construct ExternalReferenceBinding from "
            "SF-1A reference ligand/residue/mapping artifacts with the product "
            "reference digest scheme and coordinate_frame_id; SF-1B reference digests "
            "and the SF-1A 'coordinate_frame' string cannot be passed through as the "
            "product binding. If the mapping digest scheme is declared authoritative, "
            "pin its contract explicitly.",
            details={
                "product_reference_fields": sorted(product_reference_fields),
                "sf1b_context_has_reference": "reference" in sf1b_context_fields,
                "stored_reference_present_fields": artifacts["reference"][
                    "product_reference_fields_present"
                ],
                "stored_reference_mapping_sha256": artifacts["reference"][
                    "mapping_sha256"
                ],
            },
        )
    )

    findings.append(
        _finding(
            "CANDIDATE-POSE-001",
            "SF-1B candidate output cannot be passed to adapt_external_pose as "
            "ExternalPoseInput",
            "BLOCKER",
            "external candidate pose adapter",
            (
                "SF-1B emits per-candidate proposal identity plus digests "
                "(topology_sha256/charge_sha256/prepared_ligand_sha256) and atom "
                "counts; no ExternalPoseInput and no coordinates/elements/atom "
                "mapping/partial charges/reference/context fingerprint/frame id"
            ),
            (
                "adapt_external_pose requires ExternalPoseInput fields "
                f"{sorted(pose_fields)}; it checks target, context fingerprint, "
                "topology digest, partial-charge digest, reference fingerprint, "
                "coordinate_frame_id and element order before building DockingProposal"
            ),
            (
                f"missing ExternalPoseInput fields={pose_missing}; extra SF-1B "
                f"candidate keys relative to pose input={pose_extra}"
            ),
            [
                _loc("sf1b_context", sf1b_context_class_line),
                _loc("sf1b_context", sf1b_identity_line),
                _loc("pose_adapter", pose_adapt_line),
                _loc(
                    "pose_adapter",
                    min(pose_fields.values()) if pose_fields else None,
                ),
                _loc("candidate_ingestion", ingestion_bridge_line),
                _loc("scorer_inputs", prepare_target_line),
            ],
            "SF-1C needs an approved candidate converter that reads SF-1A prepared "
            "coordinates/topology (not just SF-1B digests), constructs a valid "
            "ExternalPoseInput bound to the product context, and only then calls "
            "adapt_external_pose. Do not pass SF-1B candidate bindings directly to "
            "the external adapter.",
            details={
                "external_pose_input_fields": sorted(pose_fields),
                "sf1b_candidate_identity_keys": sorted(sf1b_identity_keys),
                "missing_pose_fields": pose_missing,
            },
        )
    )

    findings.append(
        _finding(
            "CANDIDATE-INGESTION-001",
            "external_candidate_ingestion accepts only posed CASF pickle sources, "
            "not SF-1A prepared ligand JSON records",
            "BLOCKER",
            "external candidate ingestion",
            (
                "external_candidate_ingestion exposes decode_external_candidate / "
                "bridge_decoded_candidate / ingest_external_candidate over "
                "ExternalCandidateSource (posed pickle source) and requires "
                "context-bound decoded topology/partial-charge/reference mappings; "
                "it has no SF-1A prepared-ligand JSON ingestion path"
            ),
            (
                "an ingestion/adapter path that can consume SF-1A prepared ligand "
                "records, verify their topology/charge/reference/atom mapping "
                "bindings and produce ExternalPoseInput"
            ),
            (
                "SF-1A ligand artifacts are JSON record/topology/coordinates files "
                "with formal charges and no partial charges; ExternalCandidateSource "
                "is a pickle/posed-source contract, so neither SF-1A nor SF-1B "
                "records satisfy it"
            ),
            [
                _loc("candidate_contract", ingestion_class_line),
                _loc("candidate_ingestion", ingestion_func_line),
                _loc("candidate_ingestion", ingestion_bridge_line),
                _loc("pose_adapter", pose_adapt_line),
                f"{run_path}/ligands/1gpk_159/record.json",
                f"{run_path}/ligands/1gpk_159/topology.json",
            ],
            "The SF-1A prepared-ligand ingestion path does not exist in product code. "
            "A future approved wave must add an SF-1A→ExternalPoseInput adapter (with "
            "explicit topology/charge/reference/atom-mapping binding checks) or "
            "restrict SF-1C to a source kind whose contract is satisfied.",
            details={
                "external_candidate_source_class": "ExternalCandidateSource",
                "sf1a_record_contract": artifacts["candidates"][0]["record_contract"]
                if artifacts["candidates"]
                else None,
                "sf1a_has_partial_charges": any(
                    candidate["partial_charge_keys"]
                    for candidate in artifacts["candidates"]
                ),
            },
        )
    )

    findings.append(
        _finding(
            "RECEPTOR-DIGEST-001",
            "SF-1B receptor_system_sha256 uses a different digest domain than the "
            "product field of the same name",
            "GAP",
            "receptor context digest",
            (
                "SF-1B context has receptor_system_sha256 (preparation contract "
                "digest) and receptor_identity_sha256 = "
                "canonical_system_sha256(receptor_system) (computed in "
                "build_authenticated_context)"
            ),
            (
                "product ExternalScoringContext.receptor_system_sha256 must equal "
                "canonical_system_sha256(reconstructed receptor system), verified in "
                "external_real_scorer_worker._reconstruct_context / "
                "_reconstruct_systems"
            ),
            (
                "the value product needs is present in SF-1B as "
                "receptor_identity_sha256, not under the product field name; choosing "
                "SF-1B receptor_system_sha256 would fail the worker check"
            ),
            [
                _loc("sf1b_context", sf1b_context_class_line),
                _loc("sf1b_context", sf1b_build_context_line),
                _loc("scoring_context", product_context_class_line),
                _loc("worker", function_line(worker_source, "_run_worker")),
                _loc("worker", function_line(worker_source, "_reconstruct_systems")),
                _loc("serialization", serialization_line),
            ],
            "Map product receptor_system_sha256 from SF-1B receptor_identity_sha256 "
            "in the approved adapter, and document that SF-1B receptor_system_sha256 "
            "is preparation provenance only. Re-verify the digest against the "
            "reconstructed receptor before scoring.",
            details={
                "sf1b_receptor_identity_field": "receptor_identity_sha256",
                "product_required_field": "receptor_system_sha256",
                "sf1b_has_both_fields": {
                    "receptor_system_sha256": "receptor_system_sha256"
                    in sf1b_context_fields,
                    "receptor_identity_sha256": "receptor_identity_sha256"
                    in sf1b_context_fields,
                },
            },
        )
    )

    findings.append(
        _finding(
            "SCORER-IDENTITY-001",
            "SF-1B emits no scorer identity pin, scorer config digest or product "
            "problem/search-space fingerprints",
            "BLOCKER",
            "scorer identity / authority binding",
            (
                "SF-1B context has no scorer_id, scorer_version, "
                "scorer_config_sha256, problem_fingerprint_sha256 or "
                "search_space_fingerprint_sha256; no ScorerIdentityPin, no "
                "authority_input_receipt_sha256 and no context_build"
            ),
            (
                "product ExternalScoringContext requires scorer identity fields; "
                "PreparedTargetScoringInputs requires context, TargetContextBuildResult, "
                "ScorerIdentityPin, CandidateScorerBinding and context_inputs_sha256; "
                "external_real_scorer_adapter verifies scorer pin/config authority"
            ),
            (
                f"missing scorer fields from SF-1B context={context_missing_scorer}; "
                "product fingerprints cannot be invented by copying SF-1B context "
                "digests because they are computed from the product problem/search "
                "space"
            ),
            [
                _loc("sf1b_context", sf1b_context_class_line),
                _loc("scoring_context", product_context_class_line),
                _loc("scorer_inputs", scorer_inputs_line),
                _loc("scorer_inputs", prepare_target_line),
                _loc("scorer_adapter", scorer_adapter_authority_line),
                _loc("target_context", target_inputs_line),
            ],
            "A future approved wave must supply the scorer pin/config and construct "
            "the product TargetContextInputs (including scorer identity and "
            "problem/search-space fingerprints) from an approved target loader. These "
            "values are not present in SF-1B outputs and must not be fabricated.",
            details={
                "missing_scorer_fields": context_missing_scorer,
                "sf1b_context_has_scorer_fields": [
                    name
                    for name in context_missing_scorer
                    if name in sf1b_context_fields
                ],
            },
        )
    )

    findings.append(
        _finding(
            "WORKER-REQUEST-001",
            "SF-1B worker dry-run request contract and payload do not match "
            "external_real_scorer_worker's request contract",
            "BLOCKER",
            "native worker request",
            (
                f"SF-1B contract={sf1b_worker_contract_value!r}; payload keys="
                f"{sorted(sf1b_worker_payload_keys)}; context is SF-1B "
                "AuthenticatedContext.to_dict(); candidates are identity pairs; no "
                "external_proposal, target, scorer pin/config or backend fields"
            ),
            (
                f"worker contract={worker_contract_value!r}; build_worker_payload keys="
                f"{sorted(worker_payload_keys)}; target keys="
                f"{sorted(worker_target_keys)}; worker verifies contract and exact "
                "ExternalScoringContext round-trip before scoring"
            ),
            (
                f"missing worker request keys={worker_request_missing}; extra SF-1B "
                f"request keys={worker_request_extra}; SF-1B provides no target "
                "receptor/ligand/pocket/system/pocket-document fields, no "
                "proposal document and no authority/scorer documents"
            ),
            [
                _loc("sf1b_run", sf1b_worker_contract_line),
                _loc("sf1b_run", sf1b_worker_payload_line),
                _loc("sf1b_run", min(sf1b_worker_payload_keys.values())),
                _loc("worker", worker_contract_line),
                _loc("worker", worker_payload_line),
                _loc("worker", min(worker_payload_keys.values())),
            ],
            "Replace the SF-1B dry-run payload with the actual product request builder "
            "in a future approved integration wave: build external_proposal from "
            "adapt_external_pose, include the product context/scorer pin/config/"
            "backend receipt and a complete target object "
            "(receptor_system/ligand_system/pocket/model indices/margin). SF-1B's "
            "dry-run request cannot be submitted to the native worker.",
            details={
                "sf1b_worker_contract": sf1b_worker_contract_value,
                "product_worker_contract": worker_contract_value,
                "missing_worker_keys": worker_request_missing,
                "extra_sf1b_worker_keys": worker_request_extra,
                "product_worker_payload_keys": sorted(worker_payload_keys),
                "product_worker_target_keys": sorted(worker_target_keys),
                "sf1b_payload_keys": sorted(sf1b_worker_payload_keys),
            },
        )
    )

    candidate_scope_status = (
        "GAP"
        if artifacts["all_candidates_share_topology_artifact"]
        and artifacts["all_candidates_share_charge_digest"]
        else "BLOCKER"
    )
    findings.append(
        _finding(
            "CANDIDATE-SCOPE-001",
            "SF-1B context is a multi-candidate aggregate while the product context "
            "is one shared per-target ligand context",
            candidate_scope_status,
            "target/candidate context scope",
            (
                "SF-1B AuthenticatedContext binds candidate_bindings and "
                "ligand_system_sha256 for all candidates; product "
                "ExternalScoringContext has a single ligand_topology and single "
                "ligand_partial_charges_sha256, and "
                "SharedExternalScoringContextRegistry is keyed by target_id only"
            ),
            (
                "one product context per target whose single ligand topology/charge "
                "matches every candidate pose passed to adapt_external_pose; registry "
                "rejects a different context for an occupied target"
            ),
            (
                "SF-1B output is multi-candidate and has no single projected product "
                "ligand_topology; stored run candidates "
                f"share topology artifact={artifacts['all_candidates_share_topology_artifact']} "
                f"and charge digest={artifacts['all_candidates_share_charge_digest']}"
                " (so projection is conceptually possible only after rebuilding the "
                "missing product topology/charge fields)"
            ),
            [
                _loc("sf1b_context", sf1b_context_class_line),
                _loc("sf1b_context", sf1b_build_context_line),
                _loc("scoring_context", product_context_class_line),
                _loc("scoring_context", shared_context_line),
                f"{run_path}/artifact_manifest.json (4 candidates; shared topology/"
                "charge artifacts in stored run)",
            ],
            "In an approved adapter, explicitly project the common ligand "
            "topology/charge/reference binding to one product per-target context and "
            "verify all candidate pose inputs bind to that context. If candidates "
            "differ in topology/charges, a product registry keyed only by target_id "
            "cannot represent them and must be revised in a future approved wave.",
            details={
                "candidate_count": len(artifacts["required_candidate_ids"]),
                "candidate_topology_artifact_unique_count": artifacts[
                    "candidate_topology_artifact_unique_count"
                ],
                "candidate_topology_digest_unique_count": artifacts[
                    "candidate_topology_digest_unique_count"
                ],
                "candidate_charge_digest_unique_count": artifacts[
                    "candidate_charge_digest_unique_count"
                ],
            },
        )
    )

    findings.append(
        _finding(
            "PRODUCT-INTEGRATION-001",
            "No product scoring module references SF-1B context; a product target "
            "loader/adapter does not exist",
            "GAP",
            "product integration surface",
            (
                "no SF-1B references found in product scoring modules; "
                "prepare_target_scoring_inputs requires a TargetContextInputs loader "
                "and ScorerIdentityPin; there is no SF-1B→TargetContextInputs loader"
            ),
            (
                "a documented loader/adapter that turns SF-1B (and allowed SF-1A) "
                "artifacts into TargetContextInputs/ExternalScoringContext accepted by "
                "prepare_target_scoring_inputs"
            ),
            (
                f"product scoring references to SF-1B/SF-1A/AuthenticatedContext="
                f"{len(product_reference_refs)}; integration is not implemented "
                "(expected for this read-only review, but required before SF-1C "
                "scoring)"
            ),
            [
                _loc("target_context", target_inputs_line),
                _loc("scorer_inputs", prepare_target_line),
                _loc("scorer_adapter", scorer_adapter_authority_line),
                "product scoring modules scanned: "
                + ", ".join(SOURCES[key] for key in PRODUCT_SCORING_MODULES),
            ],
            "Add an approved loader/adapter in a future wave (not this read-only "
            "audit) that emits product TargetContextInputs/ExternalScoringContext "
            "from SF-1A/SF-1B artifacts with explicit digest and authority checks; "
            "update SF-1B/SF-1C contracts to allow the required context rebuilding.",
            details={
                "product_scoring_references_to_sf1b": product_reference_refs,
            },
        )
    )

    if worker_bug_line is not None:
        findings.append(
            _finding(
                "PRODUCT-WORKER-BUG-001",
                "Pre-existing worker bug: ExternalScoringContext has no "
                "ligand_system_sha256 attribute",
                "BLOCKER",
                "product native worker scoring path",
                (
                    "external_real_scorer_worker compares "
                    "canonical_system_sha256(ligand) with context.ligand_system_sha256, "
                    "but ExternalScoringContext defines only ligand_topology and "
                    "ligand_partial_charges_sha256; this raises AttributeError during any "
                    "worker scoring path"
                ),
                (
                    "compare ligand canonical identity against a field that exists on "
                    "ExternalScoringContext or the reconstructed authority (for example "
                    "authority.ligand_system_sha256 / a defined context field)"
                ),
                (
                    "line 1304 (current source) accesses an attribute absent from the "
                    "value invariants of ExternalScoringContext; this blocks SF-1C even "
                    "after an adapter is added"
                ),
                [
                    _loc("worker", worker_bug_line),
                    _loc("worker", worker_ligand_authority_line),
                    _loc("worker", function_line(worker_source, "_run_worker")),
                    _loc(
                        "scoring_context",
                        product_context_class_line,
                    ),
                    _loc("scoring_context", product_context_class_line + 4),
                ],
                "Correct the worker's ligand identity check in an approved product-code "
                "wave (use the intended existing authority/context field) and add a "
                "regression test. This audit did not execute the worker or any scorer.",
                details={
                    "worker_attribute_reference": "context.ligand_system_sha256",
                    "worker_bug_line": worker_bug_line,
                    "worker_authority_attribute_reference": "authority.ligand_system_sha256",
                    "worker_authority_line": worker_ligand_authority_line,
                    "context_fields": sorted(product_context_fields),
                },
            )
        )
    else:
        assert worker_fix_line is not None
        findings.append(
            _finding(
                "PRODUCT-WORKER-BUG-001",
                "Worker ligand identity check uses the defined product topology SHA",
                "PASS",
                "product native worker scoring path",
                (
                    "external_real_scorer_worker compares canonical_system_sha256(ligand) "
                    "with context.ligand_topology.system_sha256; the previous "
                    "context.ligand_system_sha256 access is absent"
                ),
                (
                    "the worker must compare ligand identity against a field defined on "
                    "ExternalScoringContext or the reconstructed authority"
                ),
                (
                    "resolved: the worker uses the product topology system_sha256 field "
                    "and still checks authority.ligand_system_sha256 in the target-lane "
                    "reconstruction"
                ),
                [
                    _loc("worker", worker_fix_line),
                    _loc("worker", worker_ligand_authority_line),
                    _loc(
                        "worker",
                        function_line(worker_source, "_validate_context_ligand_identity"),
                    ),
                    _loc("scoring_context", product_context_class_line),
                    _loc("scoring_context", product_context_class_line + 4),
                ],
                "No fix required; keep the regression test that exercises the ligand "
                "identity lane. This audit did not execute the worker or any scorer.",
                details={
                    "worker_fix_detected": True,
                    "worker_attribute_reference": "context.ligand_topology.system_sha256",
                    "worker_fix_line": worker_fix_line,
                    "worker_bug_line": None,
                    "worker_authority_attribute_reference": "authority.ligand_system_sha256",
                    "worker_authority_line": worker_ligand_authority_line,
                    "context_fields": sorted(product_context_fields),
                },
            )
        )

    counts = {
        status: sum(1 for item in findings if item["status"] == status)
        for status in ("PASS", "GAP", "BLOCKER")
    }
    verdict = (
        "BLOCKED"
        if counts["BLOCKER"]
        else "GAPS"
        if counts["GAP"]
        else "PASS"
    )
    required_fixes = [
        {
            "finding_id": item["id"],
            "status": item["status"],
            "fix": item["fix"],
            "evidence": item["evidence"],
        }
        for item in findings
        if item["status"] in {"BLOCKER", "GAP"}
    ]

    contracts = {
        "sf1b_context_contract": {
            "value": sf1b_context_contract_value,
            "location": _loc("sf1b_context", sf1b_context_contract_line),
        },
        "sf1b_proposal_binding_contract": {
            "value": sf1b_proposal_binding_value,
            "location": _loc("sf1b_context", sf1b_proposal_binding_line),
        },
        "preparation_proposal_fingerprint_contract": {
            "value": prep_fingerprint_contract_value,
            "location": _loc("preparation", prep_fingerprint_contract_line),
        },
        "sf1b_worker_request_contract": {
            "value": sf1b_worker_contract_value,
            "location": _loc("sf1b_run", sf1b_worker_contract_line),
        },
        "product_scoring_context_contract": {
            "value": product_context_contract_value,
            "location": _loc("scoring_context", product_context_contract_line),
        },
        "product_context_schema_id": {
            "value": product_context_schema_value,
            "location": _loc("scoring_context", product_context_schema_line),
        },
        "product_worker_request_contract": {
            "value": worker_contract_value,
            "location": _loc("worker", worker_contract_line),
        },
        "product_worker_context_schema_id": {
            "value": worker_context_schema_value,
            "location": _loc("worker", worker_context_schema_line),
        },
    }

    field_comparisons = {
        "context": {
            "sf1b_to_dict_keys": sorted(sf1b_context_doc_keys),
            "product_required_keys": product_context_required,
            "missing_from_sf1b": context_missing,
            "extra_in_sf1b": context_extra,
            "worker_constructor_kwargs": sorted(worker_context_kwargs),
            "worker_constructor_kwargs_missing": context_kwargs_missing,
            "worker_constructor_kwargs_extra": context_kwargs_extra,
            "product_context_fields": sorted(product_context_fields),
            "product_topology_fields": sorted(product_topology_fields),
            "product_reference_fields": sorted(product_reference_fields),
            "reference_fields_missing_from_sf1b": reference_missing,
            "topology_fields_missing_from_sf1b": topology_missing,
            "scorer_fields_missing_from_sf1b": context_missing_scorer,
        },
        "proposal_identity": {
            "sf1b_identity_keys": sorted(sf1b_identity_keys),
            "product_docking_proposal_fingerprint_keys": sorted(
                product_proposal_fingerprint_keys
            ),
            "missing_product_keys": proposal_missing,
            "extra_sf1b_keys": proposal_extra,
            "intersection": proposal_intersection,
        },
        "external_pose_input": {
            "required_fields": sorted(pose_fields),
            "sf1b_candidate_identity_keys": sorted(sf1b_candidate_fields),
            "missing_from_sf1b_candidate": pose_missing,
            "extra_in_sf1b_candidate": pose_extra,
        },
        "worker_request": {
            "sf1b_request_keys": sorted(sf1b_worker_payload_keys),
            "product_request_keys": sorted(worker_payload_keys),
            "missing_from_sf1b_request": worker_request_missing,
            "extra_in_sf1b_request": worker_request_extra,
            "product_target_keys": sorted(worker_target_keys),
            "worker_reconstruct_context_kwargs": sorted(worker_context_kwargs),
        },
    }

    return {
        "contract": CONTRACT,
        "scorer_calls": 0,
        "native_scorer_calls": 0,
        "audit_mode": "static-ast-and-stored-json",
        "product_modules_imported": [],
        "source_files": {
            key: {
                "path": SOURCES[key],
                "sha256": hashlib.sha256(texts[key].encode("utf-8")).hexdigest(),
            }
            for key in SOURCES
        },
        "sf1a_run": artifacts,
        "contracts": contracts,
        "field_comparisons": field_comparisons,
        "findings": findings,
        "required_fixes": required_fixes,
        "summary": {
            "PASS": counts["PASS"],
            "GAP": counts["GAP"],
            "BLOCKER": counts["BLOCKER"],
            "verdict": verdict,
            "sf1c_direct_use_ready": counts["BLOCKER"] == 0 and counts["GAP"] == 0,
        },
        "product_scoring_references_to_sf1b": product_reference_refs,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        default=str(REPO_ROOT),
        help="repository root (default: this checkout)",
    )
    parser.add_argument(
        "--sf1a-run",
        default=DEFAULT_SF1A_RUN,
        help=f"stored SF-1A run directory relative to repo root (default: {DEFAULT_SF1A_RUN})",
    )
    parser.add_argument("--json-out", default=None, help="optional JSON report path")
    parser.add_argument(
        "--fail-on-blocker",
        action="store_true",
        help="exit 1 when at least one BLOCKER finding is present",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    root = Path(args.repo_root).resolve()
    run_path = Path(args.sf1a_run)
    if not run_path.is_absolute():
        run_path = root / run_path
    run_path = run_path.resolve()

    try:
        report = build_compatibility_report(root, run_path)
    except AuditError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json_out:
        output_path = Path(args.json_out).resolve()
        try:
            output_path.relative_to(run_path)
        except ValueError:
            pass
        else:
            print(
                "error: refusing to write any report inside the SF-1A run directory",
                file=sys.stderr,
            )
            return 2
        try:
            output_path.write_text(
                json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"error: cannot write report {output_path}: {exc}", file=sys.stderr)
            return 2

    print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False))
    if args.fail_on_blocker and report["summary"]["BLOCKER"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
