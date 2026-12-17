#!/usr/bin/env python3
"""Independent read-only verification of Wave18 Agent A closure evidence.

This script does not import Agent A's audit tool.  It recomputes:
  * manifest hashes and baseline drift from current bytes,
  * Agent A source_hashes and report self-scan using the separate Wave16
    product/authority signature scanner,
  * classification counts from finding-status.tsv and provenance-matrix.tsv,
  * historical row preservation against the Wave17 provenance matrix,
  * topology, charge, context, worker and SF1A facts directly from pinned JSON,
  * request-blocker rows against the TSV and report.

No scorer, native extension, docking, CASF or molecular execution is used.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
A_DIR = ROOT / "r7-evidence/r7-wave18-agent-a-data-contract"
A_REPORT_PATH = A_DIR / "audit-report.json"
A_MANIFEST = A_DIR / "FILE-SHA.tsv"
BASELINE = ROOT / "r7-evidence/r7-wave18-baseline/FILE-SHA.tsv"
BASELINE_SHA = "8cda0e599099ec907c472508cae301c64d71a1cab640b5694776841cd7910600"
WAVE17_REPORT = ROOT / "r7-evidence/r7-wave17-agent-a-data-contract/audit-report.json"
WAVE17_MATRIX = ROOT / "r7-evidence/r7-wave17-agent-a-data-contract/provenance-matrix.tsv"
SF1A_RUN = ROOT / "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
SF1B_REENTRY = ROOT / "r7-evidence/r7-sf1b-1gpk-001/reentry.json"
OUT = Path(__file__).with_name("agent-a-closure-verification.json")

TOPOLOGY_SCHEMA = "betelgeuze.r7_sf_external_ligand_topology/1.0.0"
COORD_FP_SCHEMA = "betelgeuze.engine_v2_pose_coordinates/1.1.0"
MAPPING_SCHEMA = "betelgeuze.r7_sf_external_atom_mapping/1.0.0"
ELEMENTS = {
    1: "H", 5: "B", 6: "C", 7: "N", 8: "O", 9: "F", 14: "Si", 15: "P",
    16: "S", 17: "Cl", 35: "Br", 53: "I",
}


def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha_json(value: Any) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_manifest(path: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([0-9a-f]{64})\s+(.+?)\s*$", line)
        if match:
            rows.append((match.group(1), match.group(2)))
    return rows


def manifest_checks(root: Path, manifest: Path) -> dict[str, Any]:
    rows = parse_manifest(manifest)
    missing: list[str] = []
    mismatches: list[str] = []
    for recorded, rel in rows:
        path = root / rel
        if not path.is_file():
            missing.append(rel)
        elif sha_file(path) != recorded:
            mismatches.append(rel)
    return {
        "path": manifest.relative_to(root).as_posix(),
        "sha256": sha_file(manifest),
        "entry_count": len(rows),
        "missing": missing,
        "mismatched": mismatches,
        "all_current": not missing and not mismatches,
        "rows": rows,
    }


def walk_json(value: Any, path: tuple[str, ...] = ()):
    yield path, value
    if isinstance(value, dict):
        for key, child in value.items():
            yield from walk_json(child, (*path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk_json(child, (*path, str(index)))


def load_wave16_scanner():
    path = ROOT / "tools/r7/audit_sf1b_sf1c_data_contract_wave16.py"
    spec = importlib.util.spec_from_file_location("wave16_scanner_for_wave18_c", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load Wave16 scanner")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def scan_agent_a_objects() -> dict[str, Any]:
    module = load_wave16_scanner()
    signatures = module.PRODUCT_SIGNATURES + module.AUTHORITY_SIGNATURES
    hits: list[dict[str, Any]] = []
    scanned_nodes = 0
    files = 0
    for path in sorted(A_DIR.rglob("*.json")):
        document = read_json(path)
        files += 1
        for json_path, node in walk_json(document):
            if not isinstance(node, dict):
                continue
            scanned_nodes += 1
            keys = set(node)
            for signature in signatures:
                id_key = signature["id_key"]
                if id_key is not None and node.get(id_key) != signature["id"]:
                    continue
                if signature["name"] == "PocketDefinition" and node.get(
                    "scope"
                ) not in ("known_pocket_docking", "KNOWN_POCKET"):
                    continue
                if not signature["required_keys"] <= keys:
                    continue
                hits.append({
                    "file": path.relative_to(ROOT).as_posix(),
                    "json_path": "/".join(json_path),
                    "object_type": signature["name"],
                    "category": signature["category"],
                })
    return {"scanned_json_files": files, "scanned_nodes": scanned_nodes, "hits": hits}


def compute_topology_facts(entry: dict[str, Any]) -> dict[str, Any]:
    context = entry["context"]
    worker = entry["worker_dry_run"]
    candidate_ids = sorted(pair[0] for pair in context["ligand_system_sha256"])
    checks = []
    atom_counts = []
    bond_counts = []
    charge_models = set()
    charge_policies = set()
    partial_charge_fields: set[str] = set()
    source_charge_shas = set()
    for candidate_id in candidate_ids:
        record = read_json(SF1A_RUN / "ligands" / candidate_id / "record.json")
        topology = read_json(SF1A_RUN / "ligands" / candidate_id / "topology.json")
        candidate = read_json(SF1A_RUN / "candidate_arrays" / f"{candidate_id}.json")
        source_record = record["source_record"]
        atom_counts.append(len(topology["atoms"]))
        bond_counts.append(len(topology.get("bonds", [])))
        charge_models.add(str(source_record.get("charge_model")))
        charge_policies.add(str(source_record.get("charge_policy")))
        source_charge_shas.add(str(source_record.get("charge_sha256")))
        for _, node in walk_json(record):
            if isinstance(node, dict):
                for key in node:
                    if "partial_charge" in str(key).lower():
                        partial_charge_fields.add(str(key))
        elements = [ELEMENTS[int(atom["atomic_number"])] for atom in topology["atoms"]]
        bonds = sorted(
            (min(int(b["begin"]), int(b["end"])), max(int(b["begin"]), int(b["end"])))
            for b in topology.get("bonds", [])
        )
        formal_charges = [int(atom.get("formal_charge", 0)) for atom in topology["atoms"]]
        structure_sha = sha_json({
            "schema_id": TOPOLOGY_SCHEMA,
            "elements": elements,
            "bonds": [list(pair) for pair in bonds],
            "formal_charges": formal_charges,
        })
        mapping = list(range(len(elements)))
        mapping_sha = sha_json({
            "schema_id": MAPPING_SCHEMA, "atom_mapping": mapping,
        })
        coords = candidate["prepared_coordinates"]
        values = [float(x) for row in coords for x in row]
        coordinate_fp = sha_json({
            "schema_id": COORD_FP_SCHEMA,
            "coordinates": {
                "shape": [len(coords), 3],
                "values_hex": [value.hex() for value in values],
            },
        })
        checks.append({
            "candidate_id": candidate_id,
            "atom_count": len(elements),
            "bond_count": len(bonds),
            "structure_sha256": structure_sha,
            "mapping_sha256": mapping_sha,
            "coordinate_evidence_sha256": coordinate_fp,
        })
    receptor_record_doc = read_json(SF1A_RUN / "receptor/record.json")
    receptor_record = receptor_record_doc["source_record"]
    receptor_topology = read_json(SF1A_RUN / "receptor/topology.json")
    result_doc = read_json(SF1A_RUN / "result.json")
    result_body = result_doc.get("result", result_doc)
    product_context_field_names = {
        "schema_id", "ligand_topology", "reference", "charge_model",
        "scorer_id", "scorer_version", "scorer_config_sha256",
        "problem_fingerprint_sha256", "search_space_fingerprint_sha256",
        "fingerprint_sha256", "ligand_partial_charges_sha256",
    }
    source_scorer_fields = {
        "scorer_id", "scorer_version", "scorer_config", "scorer_config_sha256",
        "scorer_pin", "scorer_binding", "backend_receipt", "native_extension",
        "authority", "product_authority",
    }
    context_keys = sorted(context)
    worker_keys = sorted(worker)
    return {
        "candidate_count": len(candidate_ids),
        "candidate_ids": candidate_ids,
        "candidate_atom_counts": atom_counts,
        "candidate_bond_counts": bond_counts,
        "formal_charge_models": sorted(charge_models),
        "formal_charge_policies": sorted(charge_policies),
        "partial_charge_field_names_in_sf1a": sorted(partial_charge_fields),
        "source_record_charge_sha256_values": sorted(source_charge_shas),
        "topology_structure_checks": checks,
        "topology_common_structure_sha256": checks[0]["structure_sha256"] if checks else None,
        "topology_all_same_structure": len({c["structure_sha256"] for c in checks}) == 1,
        "receptor_atom_count": len(receptor_topology["atoms"]),
        "receptor_bond_count": len(receptor_topology.get("bonds", [])),
        "pocket_atom_count": len(receptor_record["pocket_atom_indices"]),
        "pocket_definition_sha256": receptor_record["pocket_definition_sha256"],
        "sf1b_context_key_count": len(context_keys),
        "sf1b_context_keys": context_keys,
        "sf1b_context_has_product_field_names": sorted(
            set(context_keys) & product_context_field_names
        ),
        "sf1b_context_has_scorer_field_names": sorted(
            set(context_keys) & source_scorer_fields
        ),
        "worker_dry_run_keys": worker_keys,
        "worker_dry_run_contract": worker.get("contract"),
        "worker_dry_run_has_request_body": any(
            key in worker for key in ("request", "context", "scorer_pin", "external_proposal")
        ),
        "sf1a_result_status": result_body.get("status"),
        "sf1a_result_candidate_count": result_body.get("candidate_count"),
        "sf1a_result_scorer_called": result_body.get("scorer_called"),
        "sf1a_result_evaluator_calls": result_body.get("evaluator_calls"),
    }


def main() -> int:
    report = read_json(A_REPORT_PATH)
    checks: dict[str, bool] = {}
    details: dict[str, Any] = {}

    # Manifest and directory checks.
    manifest = manifest_checks(ROOT, A_MANIFEST)
    details["manifest"] = {k: v for k, v in manifest.items() if k != "rows"}
    checks["agent_a_manifest_all_current"] = manifest["all_current"]
    checks["agent_a_manifest_entry_count_10"] = manifest["entry_count"] == 10
    dir_files = sorted(
        path.relative_to(ROOT).as_posix()
        for path in A_DIR.rglob("*") if path.is_file()
    )
    listed = {rel for _, rel in manifest["rows"]}
    unlisted = [p for p in dir_files if p not in listed and not p.endswith("FILE-SHA.tsv")]
    details["manifest"]["unlisted_non_manifest_files"] = unlisted
    checks["agent_a_directory_has_no_unlisted_non_manifest_files"] = not unlisted

    # Baseline drift.
    baseline = manifest_checks(ROOT, BASELINE)
    baseline_report = report["baseline"]
    baseline_drift = report["baseline_drift"]
    details["baseline"] = {
        "sha256": baseline["sha256"], "entry_count": baseline["entry_count"],
        "missing": baseline["missing"], "mismatched": baseline["mismatched"],
    }
    checks["wave18_baseline_sha_matches_expected"] = baseline["sha256"] == BASELINE_SHA
    checks["wave18_baseline_entry_count_503"] = baseline["entry_count"] == 503
    checks["agent_a_baseline_sha_matches"] = baseline_report["sha256"] == baseline["sha256"]
    checks["agent_a_baseline_entry_count_matches"] = baseline_report["entry_count"] == baseline["entry_count"]
    checks["agent_a_baseline_mismatch_paths_match_current"] = (
        sorted(baseline_report["current_byte_mismatch_paths"]) == sorted(baseline["mismatched"])
    )
    checks["agent_a_baseline_drift_paths_match_current"] = (
        sorted(baseline_drift["mismatch_paths"]) == sorted(baseline["mismatched"])
    )
    checks["agent_a_baseline_drift_count_matches_current"] = (
        baseline_drift["mismatch_count"] == len(baseline["mismatched"])
    )
    checks["agent_a_baseline_no_missing_files"] = not baseline["missing"]

    # Source hashes.
    source_hash_bad = []
    source_hash_missing = []
    for rel, entry in report["source_hashes"].items():
        path = ROOT / rel
        if not path.is_file():
            if entry.get("exists", True):
                source_hash_missing.append(rel)
            continue
        if entry.get("sha256") != sha_file(path):
            source_hash_bad.append(rel)
        elif entry.get("exists") is False:
            source_hash_bad.append(rel)
    details["source_hashes"] = {
        "entries": len(report["source_hashes"]),
        "bad": source_hash_bad, "missing": source_hash_missing,
    }
    checks["agent_a_source_hashes_match_current"] = not source_hash_bad and not source_hash_missing

    # Classification from TSV and report.
    rows = list(csv.DictReader(
        (A_DIR / "finding-status.tsv").read_text(encoding="utf-8").splitlines(),
        delimiter="\t",
    ))
    tsv = {row["finding_id"]: row for row in rows}
    classification = report["classification"]
    status = classification["finding_status"]
    open_ids = sorted(k for k, v in status.items() if "OPEN" in v)
    closed_ids = sorted(k for k, v in status.items() if "RESOLVED" in v)
    class_report = classification["finding_classes"]
    primary_counts: dict[str, int] = {
        "SOURCE_CONVERTER_VERIFIED": 0,
        "RUNTIME_REQUIRED": 0,
        "AUTHORITY_REQUIRED": 0,
        "SCIENTIFIC_REQUIRED": 0,
    }
    required_counts: dict[str, int] = {
        "RUNTIME_REQUIRED": 0,
        "AUTHORITY_REQUIRED": 0,
        "SCIENTIFIC_REQUIRED": 0,
    }
    for finding_id in open_ids:
        item = class_report[finding_id]
        primary_counts[item["primary_class"]] = primary_counts.get(item["primary_class"], 0) + 1
        for cls in item["required_classes"]:
            required_counts[cls] = required_counts.get(cls, 0) + 1
    details["classification"] = {
        "tsv_rows": len(rows), "report_findings": len(report["findings"]),
        "open_ids": open_ids, "closed_ids": closed_ids,
        "open_count": len(open_ids), "closed_count": len(closed_ids),
        "primary_class_counts": primary_counts,
        "required_class_counts": required_counts,
    }
    # The report distinguishes prior-wave resolved labels by wave
    # (RESOLVED_WAVE14_PRESERVED, ...); the TSV collapses those to
    # RESOLVED_PRIOR_WAVE_PRESERVED. Compare exact open labels and resolved
    # closure flags/labels for the rest.
    tsv_status_differences = {
        fid: {"report": status[fid], "tsv": tsv[fid]["wave18_status"]}
        for fid in sorted(set(status) & set(tsv))
        if status[fid] != tsv[fid]["wave18_status"]
    }
    checks["agent_a_finding_status_tsv_matches_report"] = (
        set(tsv) == set(status)
        and all(
            (tsv[fid]["wave18_status"] == status[fid])
            if "OPEN" in status[fid]
            else (
                "RESOLVED" in tsv[fid]["wave18_status"]
                and str(tsv[fid]["wave18_closed"]).lower() == "true"
                and status[fid].startswith("RESOLVED")
            )
            for fid in tsv
        )
        and all(
            diff["report"].startswith("RESOLVED_")
            and diff["tsv"] == "RESOLVED_PRIOR_WAVE_PRESERVED"
            for diff in tsv_status_differences.values()
        )
    )
    details["classification"]["tsv_status_label_differences"] = tsv_status_differences
    checks["agent_a_open_finding_ids_match_report"] = sorted(classification["open_finding_ids"]) == open_ids
    checks["agent_a_remaining_counts_consistent"] = (
        classification["remaining_before_wave18"]
        == classification["remaining_after_wave18"]
        == {"blockers": 8, "gaps": 1, "total": 9}
        and classification["closed_in_wave18"] == []
    )
    checks["agent_a_open_has_8_blockers_1_gap"] = (
        sum(1 for row in rows if row["severity"] == "BLOCKER" and "OPEN" in row["wave18_status"]) == 8
        and sum(1 for row in rows if row["severity"] == "GAP" and "OPEN" in row["wave18_status"]) == 1
    )
    checks["agent_a_primary_class_counts_match_open_findings"] = (
        primary_counts == classification["primary_class_counts"]
    )
    checks["agent_a_required_class_counts_match_open_findings"] = (
        required_counts == classification["required_class_counts"]
    )
    checks["agent_a_ligand_reference_closure_preserved"] = (
        status.get("LIGAND-REFERENCE-001") == "RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED"
    )
    checks["agent_a_no_new_closures"] = (
        classification["closed_in_wave18"] == []
        and classification["source_converter_closable_open_finding_ids"] == []
    )

    wave17 = read_json(WAVE17_REPORT)
    wave17_class = wave17["classification"]
    wave17_ref = report["wave17_reference"]
    details["wave17_reference"] = wave17_ref
    checks["agent_a_wave17_reference_report_hash_matches_file"] = (
        wave17_ref["report_sha256"] == sha_file(WAVE17_REPORT)
    )
    checks["agent_a_wave17_finding_status_copied"] = (
        wave17_ref["classification"]["finding_status"] == wave17_class["finding_status"]
    )
    checks["agent_a_wave17_remaining_counts_preserved"] = (
        wave17_ref["classification"]["remaining_after_wave17"]
        == classification["remaining_before_wave18"]
    )
    checks["agent_a_wave17_reference_closure_flag"] = bool(
        wave17_ref["reference_finding_closure_preserved"]
    )

    # Matrix counts and no re-pinning against Wave17 matrix.
    matrix_path = A_DIR / "provenance-matrix.tsv"
    matrix_rows = list(csv.DictReader(
        matrix_path.read_text(encoding="utf-8").splitlines(), delimiter="\t"
    ))
    class_counts: dict[str, int] = {}
    for row in matrix_rows:
        key = row["wave18_row_class"]
        class_counts[key] = class_counts.get(key, 0) + 1
    wave17_rows = {
        row["row_index"]: row for row in csv.DictReader(
            WAVE17_MATRIX.read_text(encoding="utf-8").splitlines(), delimiter="\t"
        )
    }
    common_columns = [
        "row_index", "finding_ids", "consumer_object", "required_field",
        "input_source", "identity_transformation", "missing_or_unverified",
        "closure_gate", "stored_value_present", "scientific_authority_required",
        "must_not_invent", "product_value_materialized", "scientifically_validated",
        "wave16_status", "wave17_category", "wave17_status", "wave17_treatment",
    ]
    re_pinned = []
    for row in matrix_rows:
        old = wave17_rows.get(row["row_index"])
        if old is None or any(row[c] != old.get(c) for c in common_columns):
            re_pinned.append(row["row_index"])
    details["matrix"] = {
        "rows": len(matrix_rows), "class_counts": class_counts,
        "unique_row_indices": len({r["row_index"] for r in matrix_rows}),
        "wave17_rows": len(wave17_rows), "re_pinned_rows": re_pinned,
        "product_value_materialized_true": sum(
            1 for r in matrix_rows if r["product_value_materialized"].lower() == "true"
        ),
        "scientifically_validated_true": sum(
            1 for r in matrix_rows if r["scientifically_validated"].lower() == "true"
        ),
        "wave18_row_finding_closure_true": sum(
            1 for r in matrix_rows if r["wave18_row_finding_closure"].lower() == "true"
        ),
    }
    checks["agent_a_matrix_row_count_116"] = len(matrix_rows) == 116
    checks["agent_a_matrix_row_indices_unique"] = (
        {r["row_index"] for r in matrix_rows} == {str(i) for i in range(1, 117)}
    )
    checks["agent_a_matrix_class_counts_match_report"] = (
        class_counts == classification["row_status_counts"]
        and classification["total_rows"] == 116
    )
    checks["agent_a_matrix_no_product_or_scientific_authority"] = (
        details["matrix"]["product_value_materialized_true"] == 0
        and details["matrix"]["scientifically_validated_true"] == 0
        and details["matrix"]["wave18_row_finding_closure_true"] == 0
    )
    checks["agent_a_matrix_historical_rows_not_repinned"] = not re_pinned and len(wave17_rows) == 116
    checks["agent_a_matrix_source_converter_verified_count_58"] = (
        sum(1 for r in matrix_rows if r["wave18_row_source_converter_verified"].lower() == "true")
        == 58
    )

    # Request blockers.
    request_rows = list(csv.DictReader(
        (A_DIR / "request-blocker-status.tsv").read_text(encoding="utf-8").splitlines(),
        delimiter="\t",
    ))
    report_requests = report["request_blockers"]
    request_lookup = {str(r["row_id"]): r for r in report_requests}
    request_mismatch = []
    for row in request_rows:
        item = request_lookup.get(row["row_id"])
        if item is None:
            request_mismatch.append(row["row_id"])
            continue
        for key in ("blocker_id", "status", "wave18_class", "wave18_status"):
            if str(item.get(key)) != row[key]:
                request_mismatch.append(f"{row['row_id']}:{key}")
    details["request_blockers"] = {
        "tsv_rows": len(request_rows), "report_rows": len(report_requests),
        "unresolved": sum(
            1 for r in request_rows if r["resolved"].lower() != "true"
        ),
        "mismatches": request_mismatch,
    }
    checks["agent_a_request_blockers_16_and_match_report"] = (
        len(request_rows) == 16 and len(report_requests) == 16 and not request_mismatch
    )
    checks["agent_a_request_blockers_all_unresolved"] = (
        details["request_blockers"]["unresolved"] == 16
    )

    # Independent source-converter facts.
    facts = compute_topology_facts(read_json(SF1B_REENTRY))
    copied = report["source_converter_verification"]
    fact_fields = [
        "candidate_count", "candidate_ids", "candidate_atom_counts",
        "candidate_bond_counts", "formal_charge_models", "formal_charge_policies",
        "partial_charge_field_names_in_sf1a", "source_record_charge_sha256_values",
        "topology_common_structure_sha256",
        "topology_all_same_structure", "receptor_atom_count", "receptor_bond_count",
        "pocket_atom_count", "pocket_definition_sha256", "sf1b_context_key_count",
        "sf1b_context_keys", "sf1b_context_has_product_field_names",
        "sf1b_context_has_scorer_field_names", "worker_dry_run_keys",
        "worker_dry_run_contract", "worker_dry_run_has_request_body",
        "sf1a_result_status", "sf1a_result_candidate_count",
        "sf1a_result_scorer_called", "sf1a_result_evaluator_calls",
    ]
    copied_checks = {field: copied.get(field) == facts[field] for field in fact_fields}
    # A's topology checks additionally carry the Wave17 "matches" booleans;
    # compare the independently recomputed fields on each candidate.
    topology_match = True
    copied_checks_by_id = {c["candidate_id"]: c for c in copied["topology_structure_checks"]}
    for item in facts["topology_structure_checks"]:
        old = copied_checks_by_id.get(item["candidate_id"], {})
        for key in ("atom_count", "bond_count", "structure_sha256", "mapping_sha256", "coordinate_evidence_sha256"):
            if old.get(key) != item[key]:
                topology_match = False
    copied_checks["topology_structure_checks_recomputed_fields"] = topology_match
    details["source_converter"] = {
        "computed": facts,
        "copied_fields_equal": copied_checks,
        "wave17_stored_structure_matches": copied.get("wave17_topology_structure_sha256")
        == facts["topology_common_structure_sha256"],
    }
    checks["agent_a_source_converter_facts_match_independent_reconstruction"] = all(
        copied_checks.values()
    )
    checks["agent_a_topology_matches_wave17_stored_structure"] = (
        copied.get("wave17_topology_structure_sha256")
        == facts["topology_common_structure_sha256"]
        and all(c.get("structure_matches_wave17") for c in copied["topology_structure_checks"])
        and all(c.get("mapping_matches_wave17") for c in copied["topology_structure_checks"])
        and all(c.get("coordinate_evidence_matches_wave17") for c in copied["topology_structure_checks"])
    )

    # Independent product/authority object scanner over Agent A JSON.
    scan = scan_agent_a_objects()
    details["scan"] = scan
    # Agent A computes its self-scan on the report before report_self_scan
    # itself is attached; reproduce that view on an independently read copy.
    report_without_self_scan = {
        key: value for key, value in report.items() if key != "report_self_scan"
    }
    report_nodes = sum(
        1
        for _, node in walk_json(report_without_self_scan)
        if isinstance(node, dict)
    )
    details["report_without_self_scan_scanned_nodes"] = report_nodes
    checks["agent_a_report_self_scan_matches_independent_scan"] = (
        report["report_self_scan"]["scanned_nodes"] == report_nodes
        and report["report_self_scan"]["product_authority_object_hits"] == [
            {k: hit[k] for k in ("json_path", "object_type", "category")}
            for hit in scan["hits"]
        ]
        and bool(report["report_self_scan"]["no_full_product_or_authority_object_shape"])
        == (not scan["hits"])
    )
    checks["agent_a_no_product_or_authority_object_shapes"] = not scan["hits"]

    if not checks["agent_a_source_converter_facts_match_independent_reconstruction"]:
        failures = [k for k, v in copied_checks.items() if not v]
        details["source_converter"]["mismatch_fields"] = failures

    output = {
        "schema": "r7.wave18.agent-c.agent-a-closure-verification/1.0.0",
        "agent_a_report_sha256": sha_file(A_REPORT_PATH),
        "agent_a_manifest_sha256": sha_file(A_MANIFEST),
        "workspace_root": str(ROOT),
        "checks": checks,
        "details": details,
        "no_real_execution": True,
    }
    OUT.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"checks": checks, "failed": [k for k, v in checks.items() if not v]}, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
