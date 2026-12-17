#!/usr/bin/env python3
"""Read-only Wave 19 SF1C closure-criteria auditor.

Validates the Wave 19 Agent A closure-criteria artifact against the frozen
Wave 18 audit report, finding-status table, evidence manifests, Wave 19
baseline, and cited historical gate snapshots. This tool performs static
validation only; it executes no scorer, native, molecular, docking, CASF, or
evaluator operation and never writes to source or evidence inputs.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = ROOT / "r7-evidence/r7-wave19-agent-a-closure-criteria"
DEFAULT_JSON = EVIDENCE_DIR / "closure-criteria.json"
DEFAULT_TSV = EVIDENCE_DIR / "closure-criteria.tsv"
VALIDATION_SCHEMA = "r7-wave19-sf1c-closure-criteria-validation/1.0.0"
CRITERIA_SCHEMA = "r7-wave19-sf1c-closure-criteria/1.0.0"
EXPECTED_CLASSES = {
    "SOURCE_CONVERTER_VERIFIED",
    "RUNTIME_REQUIRED",
    "AUTHORITY_REQUIRED",
    "SCIENTIFIC_REQUIRED",
}
EXPECTED_ROLES = {
    "authority_approver",
    "runtime_evidence_producer",
    "scientific_validator",
    "scorer_identity_issuer",
    "contract_auditor",
}
W18_REPORT = ROOT / "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json"
W18_TSV = ROOT / "r7-evidence/r7-wave18-agent-a-data-contract/finding-status.tsv"
W18_MANIFEST = ROOT / "r7-evidence/r7-wave18-agent-a-data-contract/FILE-SHA.tsv"
W19_BASELINE = ROOT / "r7-evidence/r7-wave19-baseline/FILE-SHA.tsv"
REVAL = ROOT / "r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json"
INTEG = ROOT / "r7-evidence/r7-wave15-main-integration/integration-summary.json"
NO_EXECUTION_STATEMENT = (
    "Wave19 Agent A performed no real scorer, native, CASF, docking, RDKit, "
    "molecular, or evaluator execution; the cumulative evaluator call count "
    "remains 104. This validation reads static JSON/TSV files only and makes "
    "no authority or runtime claim."
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _reject_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def load_json_checked(path: Path):
    return json.loads(
        path.read_text(), object_pairs_hook=_reject_duplicate_keys
    )


def _selected_gate(obj: dict) -> dict:
    out = {}
    for key in ("authorization", "executable"):
        if key in obj:
            out[key] = obj[key]
    if isinstance(obj.get("gates"), dict):
        keep = {}
        for key in (
            "authorization",
            "authorized",
            "cumulative_evaluator_calls",
            "evaluator_calls_this_wave",
            "explicit_user_approval",
            "granted",
            "production",
            "sf1c_attempts",
            "sf1c_execution_authorized",
            "sf1c_execution_controls",
            "sf1c_execution_request",
            "sf1c_real_scoring",
            "native_scoring_performed",
            "docking_performed",
            "casf_load_performed",
        ):
            if key in obj["gates"]:
                keep[key] = obj["gates"][key]
        out["gates"] = keep
    return out


def _parse_manifest(path: Path):
    rows = []
    raw_lines = path.read_text().splitlines()
    for raw in raw_lines:
        if not raw.strip():
            continue
        fields = [part.strip() for part in raw.split("\t")]
        if fields[0].lower() in {"sha256", "sha-256"}:
            continue
        if len(fields) == 2:
            digest, rel = fields
        elif len(fields) == 3:
            digest, _size, rel = fields
        else:
            raise ValueError(f"unexpected manifest row format in {path}: {raw!r}")
        rows.append((digest, rel))
    return rows


def _resolve_repo_path(raw: str) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    # Wave14 manifest paths are relative to its own evidence directory.
    if raw in {"README.md", "audit-report.json", "provenance-matrix.tsv", "FILE-SHA.tsv", "test-log.txt"}:
        return ROOT / "r7-evidence/r7-wave14-agent-a-data-contract" / raw
    return ROOT / raw


def _check_old_evidence(report: dict, criteria: dict):
    checks = []
    details = {}
    for wave in ("wave14", "wave15", "wave16", "wave17"):
        info = report.get("evidence_manifests", {}).get(wave, {})
        manifest_path = ROOT / info.get("manifest", "")
        recorded_manifest_sha = info.get("manifest_sha256")
        actual_manifest_sha = sha256_file(manifest_path) if manifest_path.exists() else None
        checks.append(
            (
                f"frozen_{wave}_manifest_unchanged",
                actual_manifest_sha == recorded_manifest_sha,
                f"{info.get('manifest')} recorded={recorded_manifest_sha} actual={actual_manifest_sha}",
            )
        )
        evidence_entries = []
        mismatches = []
        skipped = []
        if manifest_path.exists():
            for expected_sha, raw in _parse_manifest(manifest_path):
                target = _resolve_repo_path(raw)
                is_evidence = str(target).startswith(str(ROOT / "r7-evidence"))
                if not is_evidence:
                    skipped.append(raw)
                    continue
                actual = sha256_file(target) if target.exists() else None
                entry = {
                    "path": raw,
                    "expected_sha256": expected_sha,
                    "actual_sha256": actual,
                    "matches": actual == expected_sha,
                }
                evidence_entries.append(entry)
                if actual != expected_sha:
                    mismatches.append(entry)
        checks.append(
            (
                f"frozen_{wave}_evidence_files_unchanged",
                not mismatches and bool(evidence_entries),
                f"checked={len(evidence_entries)} mismatches={len(mismatches)}",
            )
        )
        details[wave] = {
            "manifest": info.get("manifest"),
            "manifest_sha256": recorded_manifest_sha,
            "evidence_entry_count": len(evidence_entries),
            "evidence_mismatches": mismatches,
            "non_evidence_entries_skipped": skipped,
        }

    # The Wave18 manifest is wholly frozen (all 10 entries: source + evidence).
    info = report.get("evidence_manifests", {}).get("wave18")
    if info is None:
        w18_entries = _parse_manifest(W18_MANIFEST)
        w18_mismatches = []
        for expected_sha, raw in w18_entries:
            target = ROOT / raw
            actual = sha256_file(target) if target.exists() else None
            if actual != expected_sha:
                w18_mismatches.append({"path": raw, "expected": expected_sha, "actual": actual})
        checks.append(
            (
                "frozen_wave18_manifest_unchanged",
                sha256_file(W18_MANIFEST)
                == criteria.get("wave18_reference", {}).get("evidence_manifest_sha256", ""),
                f"manifest_sha={sha256_file(W18_MANIFEST)}",
            )
        )
        checks.append(
            (
                "frozen_wave18_all_entries_unchanged",
                not w18_mismatches,
                f"checked={len(w18_entries)} mismatches={len(w18_mismatches)}",
            )
        )
        details["wave18"] = {
            "manifest": "r7-evidence/r7-wave18-agent-a-data-contract/FILE-SHA.tsv",
            "entry_count": len(w18_entries),
            "mismatches": w18_mismatches,
        }
    return checks, details


def _check_baseline(criteria: dict, report: dict):
    checks = []
    ref = criteria.get("wave18_reference", {})
    actual_sha = sha256_file(W19_BASELINE)
    checks.append(
        (
            "wave19_baseline_sha_matches",
            ref.get("wave19_baseline_manifest_sha256") == actual_sha,
            f"recorded={ref.get('wave19_baseline_manifest_sha256')} actual={actual_sha}",
        )
    )
    baseline = {}
    try:
        for expected_sha, rel in _parse_manifest(W19_BASELINE):
            baseline[rel] = expected_sha
    except Exception as exc:  # pragma: no cover - defensive
        checks.append(("wave19_baseline_parse", False, str(exc)))
        return checks, {"entry_count": 0, "error": str(exc)}
    checks.append(
        (
            "wave19_baseline_nonempty",
            len(baseline) > 0,
            f"entries={len(baseline)}",
        )
    )
    frozen_paths = [
        ref.get("wave18_tool_path"),
        ref.get("wave18_test_path"),
        ref.get("wave18_doc_path"),
    ]
    for rel in frozen_paths:
        if not rel:
            continue
        recorded = baseline.get(rel)
        actual = sha256_file(ROOT / rel) if (ROOT / rel).exists() else None
        checks.append(
            (
                f"wave18_source_in_baseline:{rel}",
                recorded is not None and recorded == actual,
                f"baseline={recorded} actual={actual}",
            )
        )
    # Verify every path present in the Wave18 manifest that is not evidence is
    # also in the Wave19 baseline at the same hash, when available.
    checked = 0
    mismatched = []
    for expected_sha, raw in _parse_manifest(W18_MANIFEST):
        if raw.startswith("r7-evidence/"):
            continue
        checked += 1
        if baseline.get(raw) != expected_sha:
            mismatched.append(raw)
    checks.append(
        (
            "wave18_source_hashes_match_wave19_baseline",
            not mismatched,
            f"checked={checked} mismatched={mismatched}",
        )
    )
    return checks, {
        "manifest": "r7-evidence/r7-wave19-baseline/FILE-SHA.tsv",
        "sha256": actual_sha,
        "entry_count": len(baseline),
        "selected_wave18_source_entries_verified": checked,
    }


def _check_wave18_refs(criteria: dict):
    ref = criteria.get("wave18_reference", {})
    expected = {
        "report_path": "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json",
        "report_sha256": sha256_file(W18_REPORT),
        "finding_status_tsv_path": "r7-evidence/r7-wave18-agent-a-data-contract/finding-status.tsv",
        "finding_status_tsv_sha256": sha256_file(W18_TSV),
        "evidence_manifest_path": "r7-evidence/r7-wave18-agent-a-data-contract/FILE-SHA.tsv",
        "evidence_manifest_sha256": sha256_file(W18_MANIFEST),
        "wave18_tool_path": "tools/r7/audit_sf1b_sf1c_data_contract_wave18.py",
        "wave18_tool_sha256": sha256_file(ROOT / "tools/r7/audit_sf1b_sf1c_data_contract_wave18.py"),
        "wave18_test_path": "tests/unit/test_r7_wave18_data_contract.py",
        "wave18_test_sha256": sha256_file(ROOT / "tests/unit/test_r7_wave18_data_contract.py"),
        "wave18_doc_path": "docs/r7/R7-SF1C-DATA-CONTRACT-WAVE18.md",
        "wave18_doc_sha256": sha256_file(ROOT / "docs/r7/R7-SF1C-DATA-CONTRACT-WAVE18.md"),
        "wave18_no_execution_statement_path": "r7-evidence/r7-wave18-agent-a-data-contract/no-execution-statement.md",
        "wave18_no_execution_statement_sha256": sha256_file(
            ROOT / "r7-evidence/r7-wave18-agent-a-data-contract/no-execution-statement.md"
        ),
        "wave19_baseline_manifest_path": "r7-evidence/r7-wave19-baseline/FILE-SHA.tsv",
        "wave19_baseline_manifest_sha256": sha256_file(W19_BASELINE),
    }
    mismatches = []
    for key, value in expected.items():
        if ref.get(key) != value:
            mismatches.append({"field": key, "expected": value, "actual": ref.get(key)})
    return (
        [
            (
                "wave18_reference_paths_and_hashes",
                not mismatches,
                f"fields={len(expected)} mismatches={mismatches}",
            )
        ],
        mismatches,
    )


def _check_historical_snapshot(criteria: dict):
    snapshot = criteria.get("historical_gate_snapshot", {})
    reval = json.loads(REVAL.read_text())
    integ = json.loads(INTEG.read_text())
    exp_reval = {
        "path": "r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json",
        "sha256": sha256_file(REVAL),
        **_selected_gate(reval),
    }
    exp_integ = {
        "path": "r7-evidence/r7-wave15-main-integration/integration-summary.json",
        "sha256": sha256_file(INTEG),
        **_selected_gate(integ),
    }
    errs = []
    if snapshot.get("wave15_revalidation_report") != exp_reval:
        errs.append("wave15_revalidation_report snapshot mismatch")
    if snapshot.get("wave15_main_integration_summary") != exp_integ:
        errs.append("wave15_main_integration_summary snapshot mismatch")
    return (
        [
            (
                "historical_gate_snapshot_matches_sources",
                not errs,
                "; ".join(errs) if errs else "selected fields match frozen Wave15 sources",
            )
        ],
        errs,
    )


def validate_document(criteria: dict, tsv_text: str, check_files: bool = True):
    """Validate one closure-criteria document. Returns (report, errors)."""
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "passed": bool(ok), "detail": str(detail)})

    errors = []
    if not isinstance(criteria, dict):
        return {
            "schema": VALIDATION_SCHEMA,
            "evidence_scope": "STATIC_ANALYSIS_ONLY",
            "no_execution_statement": NO_EXECUTION_STATEMENT,
            "passed": False,
            "checks": [{"name": "criteria_is_object", "passed": False, "detail": "not an object"}],
            "errors": ["criteria JSON must be an object"],
        }, ["criteria JSON must be an object"]

    report = json.loads(W18_REPORT.read_text())
    tsv_rows = list(csv.DictReader(W18_TSV.read_text().splitlines(), delimiter="\t"))
    tsv_by_id = {r["finding_id"]: r for r in tsv_rows}
    open_ids = list(report["classification"]["open_finding_ids"])
    open_tsv_ids = [r["finding_id"] for r in tsv_rows if r["wave18_status"].startswith("OPEN_")]
    resolved_rows = [r for r in tsv_rows if not r["wave18_status"].startswith("OPEN_")]

    # --- top-level contract ---
    add("schema", criteria.get("schema") == CRITERIA_SCHEMA, criteria.get("schema"))
    add(
        "evidence_scope",
        criteria.get("evidence_scope") == "STATIC_ANALYSIS_ONLY",
        criteria.get("evidence_scope"),
    )
    add("no_execution_statement", bool(
        isinstance(criteria.get("no_execution_statement"), str)
        and "no real scorer" in criteria["no_execution_statement"]
        and "104" in criteria["no_execution_statement"]
    ), "must state no real execution and cumulative evaluator 104")
    items = criteria.get("items")
    add("items_is_list", isinstance(items, list), type(items).__name__)
    if not isinstance(items, list):
        items = []
    add("item_count", criteria.get("item_count") == len(items) == 9, f"field={criteria.get('item_count')} actual={len(items)}")
    kinds = [x.get("kind") for x in items if isinstance(x, dict)]
    add("blocker_count", criteria.get("blocker_count") == kinds.count("BLOCKER") == 8, f"field={criteria.get('blocker_count')} actual={kinds.count('BLOCKER')}")
    add("gap_count", criteria.get("gap_count") == kinds.count("GAP") == 1, f"field={criteria.get('gap_count')} actual={kinds.count('GAP')}")
    add("all_items_open", criteria.get("all_items_open") is True and all(
        isinstance(x, dict) and x.get("status") == "OPEN" for x in items
    ), f"field={criteria.get('all_items_open')}")

    # --- IDs, kinds, classes against Wave18 report + finding-status.tsv ---
    item_ids = [x.get("finding_id") for x in items if isinstance(x, dict)]
    add("finding_ids_match_wave18_report", item_ids == open_ids, f"items={item_ids} expected={open_ids}")
    add(
        "finding_ids_match_wave18_tsv_open_rows",
        set(item_ids) == set(open_tsv_ids) and item_ids == open_tsv_ids,
        f"tsv_open={open_tsv_ids}",
    )
    add("no_duplicate_item_ids", len(item_ids) == len(set(item_ids)), item_ids)

    roles = criteria.get("role_glossary")
    role_keys_ok = isinstance(roles, dict) and set(roles) == EXPECTED_ROLES
    add("role_glossary_roles", role_keys_ok, sorted(roles) if isinstance(roles, dict) else type(roles).__name__)
    if isinstance(roles, dict):
        role_meta_ok = all(
            isinstance(v, dict)
            and isinstance(v.get("role"), str) and len(v["role"]) > 20
            and isinstance(v.get("identity_policy"), str)
            and "Role-level only" in v["identity_policy"]
            for v in roles.values()
        )
        add("role_glossary_role_level_only", role_meta_ok, "roles must be role-level and unnamed")
    else:
        add("role_glossary_role_level_only", False, "no role glossary")

    expected_report_fields = [
        "wave18_status",
        "wave18_primary_class",
        "wave18_required_classes",
        "wave18_closed",
        "wave18_source_converter_closable",
        "wave18_row_status_counts",
        "wave18_source_converted_field_names",
        "wave18_unresolved_row_indices",
        "wave18_dependency_findings",
        "wave18_closure_scope",
        "wave18_classification_rationale",
    ]
    per_item_problems = []
    for idx, it in enumerate(items):
        if not isinstance(it, dict):
            per_item_problems.append(f"item[{idx}] not object")
            continue
        fid = it.get("finding_id")
        f = report["findings"].get(fid)
        trow = tsv_by_id.get(fid)
        if f is None or trow is None:
            per_item_problems.append(f"{fid}: missing from Wave18 sources")
            continue
        expect = {
            "kind": f["severity"],
            "status": "OPEN",
            "primary_class": f["wave18_primary_class"],
            "required_classes": list(f["wave18_required_classes"]),
            "software_converter_closable": False,
            "can_close_without_external_evidence": False,
            "can_close_synthetic_only": False,
            "synthetic_or_static_insufficient": True,
        }
        for k, v in expect.items():
            if it.get(k) != v:
                per_item_problems.append(f"{fid}: {k}={it.get(k)!r} != {v!r}")
        if trow["severity"] != it.get("kind"):
            per_item_problems.append(f"{fid}: kind != wave18 finding-status severity")
        if trow["wave18_primary_class"] != it.get("primary_class"):
            per_item_problems.append(f"{fid}: primary_class != wave18 finding-status")
        if trow["wave18_required_classes"] and "|".join(it.get("required_classes", [])) != trow["wave18_required_classes"]:
            per_item_problems.append(f"{fid}: required_classes != wave18 finding-status")
        # Lists and role consistency.
        for field, minimum in (
            ("required_evidence", 3),
            ("required_approval_scope", 2),
            ("validation_owner_roles", 2),
            ("closure_criteria", 3),
            ("approval_boundaries", 1),
        ):
            val = it.get(field)
            if not (isinstance(val, list) and len(val) >= minimum
                    and all(isinstance(x, str) and x.strip() for x in val)):
                per_item_problems.append(f"{fid}: {field} must have >= {minimum} non-empty strings")
        if not (isinstance(it.get("remaining_gap"), str) and it["remaining_gap"].strip()):
            per_item_problems.append(f"{fid}: missing remaining_gap")
        if not (isinstance(it.get("next_step"), str) and it["next_step"].strip()):
            per_item_problems.append(f"{fid}: missing next_step")
        item_roles = it.get("validation_owner_roles")
        if isinstance(item_roles, list):
            if len(item_roles) != len(set(item_roles)):
                per_item_problems.append(f"{fid}: duplicate validation_owner_roles")
            if not set(item_roles) <= EXPECTED_ROLES:
                per_item_problems.append(f"{fid}: unknown validation role {set(item_roles) - EXPECTED_ROLES}")
        resp = it.get("responsibilities")
        if not isinstance(resp, dict):
            per_item_problems.append(f"{fid}: responsibilities must be object")
        else:
            if set(resp) != set(item_roles or []):
                per_item_problems.append(f"{fid}: responsibilities keys != validation_owner_roles")
            if not all(isinstance(v, str) and v.strip() for v in resp.values()):
                per_item_problems.append(f"{fid}: responsibilities must be non-empty strings")
        st = it.get("wave18_state")
        if not isinstance(st, dict):
            per_item_problems.append(f"{fid}: missing wave18_state")
            continue
        expected_state = {
            "wave18_status": f["wave18_status"],
            "wave18_primary_class": f["wave18_primary_class"],
            "wave18_required_classes": list(f["wave18_required_classes"]),
            "wave18_closed": f["wave18_closed"],
            "wave18_source_converter_closable": f["wave18_source_converter_closable"],
            "wave18_row_status_counts": f["wave18_row_status_counts"],
            "wave18_source_converted_field_names": list(f["wave18_source_converted_field_names"]),
            "wave18_unresolved_row_indices": list(f["wave18_unresolved_row_indices"]),
            "wave18_unresolved_field_count": len(f["wave18_unresolved_field_names"]),
            "wave18_dependency_findings": list(f["wave18_dependency_findings"]),
            "wave18_closure_scope": f["wave18_closure_scope"],
            "wave18_classification_rationale": f["wave18_classification_rationale"],
            "wave18_closure_gate": f.get("closure_gate", ""),
            "wave18_status_tsv_primary_class": trow["wave18_primary_class"],
            "wave18_status_tsv_severity": trow["severity"],
        }
        for k, v in expected_state.items():
            if st.get(k) != v:
                per_item_problems.append(f"{fid}: wave18_state.{k} mismatch")
    add("items_interface_and_wave18_state", not per_item_problems, "; ".join(per_item_problems[:12]))

    # no closures / no synthesized closure conditions
    closure_flags = [
        (it.get("finding_id"), it.get("software_converter_closable"),
         it.get("can_close_without_external_evidence"), it.get("can_close_synthetic_only"),
         it.get("status"), isinstance(it.get("wave18_state"), dict) and it["wave18_state"].get("wave18_closed"))
        for it in items if isinstance(it, dict)
    ]
    bad_flags = [x for x in closure_flags if x[1] is not False or x[2] is not False or x[3] is not False or x[4] != "OPEN" or x[5] is not False]
    add("no_wave19_closures", not bad_flags, f"bad={bad_flags}")

    # --- top-level summary consistency ---
    summary = criteria.get("classification_summary", {})
    summary_problems = []
    if summary.get("open_finding_ids") != open_ids:
        summary_problems.append("open_finding_ids")
    if summary.get("open_count") != 9 or summary.get("open_blocker_count") != 8 or summary.get("open_gap_count") != 1:
        summary_problems.append("open counts")
    if summary.get("closed_or_reclassified_in_wave19") != []:
        summary_problems.append("closed_or_reclassified_in_wave19 must be []")
    for key in ("software_converter_closable_open_ids", "can_close_without_external_evidence_ids", "can_close_synthetic_only_ids"):
        if summary.get(key) != []:
            summary_problems.append(f"{key} must be []")
    if summary.get("finding_status") != {x: "OPEN" for x in open_ids}:
        summary_problems.append("finding_status")
    if summary.get("wave18_total_provenance_rows") != 116:
        summary_problems.append("wave18_total_provenance_rows")
    if summary.get("wave18_row_status_counts") != report["classification"]["row_status_counts"]:
        summary_problems.append("wave18_row_status_counts")
    if summary.get("resolved_findings_preserved_count") != len(resolved_rows):
        summary_problems.append("resolved_findings_preserved_count")
    expected_resolved = [
        {"finding_id": r["finding_id"], "severity": r["severity"], "wave18_status": r["wave18_status"]}
        for r in resolved_rows
    ]
    if summary.get("resolved_findings_preserved") != expected_resolved:
        summary_problems.append("resolved_findings_preserved")
    summary_top = criteria.get("summary", {})
    if summary_top.get("total_open_items") != 9 or summary_top.get("blockers") != 8 or summary_top.get("gaps") != 1:
        summary_problems.append("summary counts")
    if summary_top.get("statuses") != {x: "OPEN" for x in open_ids}:
        summary_problems.append("summary statuses")
    if summary_top.get("no_items_closed_or_reclassified") is not True:
        summary_problems.append("no_items_closed_or_reclassified")
    if summary_top.get("evidence_is_static_criteria_only") is not True:
        summary_problems.append("evidence_is_static_criteria_only")
    if summary_top.get("all_items_require_future_real_evidence_before_closure") is not True:
        summary_problems.append("all_items_require_future_real_evidence_before_closure")
    add("summary_consistency", not summary_problems, "; ".join(summary_problems))

    # Counts classes match Wave18 classification.
    primary_counts = {}
    required_counts = {}
    for it in items:
        if isinstance(it, dict):
            pc = it.get("primary_class")
            primary_counts[pc] = primary_counts.get(pc, 0) + 1
            for c in it.get("required_classes", []):
                required_counts[c] = required_counts.get(c, 0) + 1
    add("primary_class_counts_match", summary.get("primary_class_counts") == primary_counts, f"{summary.get('primary_class_counts')} vs {primary_counts}")
    add("required_class_counts_match", summary.get("required_class_counts") == required_counts, f"{summary.get('required_class_counts')} vs {required_counts}")
    add("classes_are_allowed", all(
        it.get("primary_class") in EXPECTED_CLASSES and set(it.get("required_classes", [])) <= EXPECTED_CLASSES
        for it in items if isinstance(it, dict)
    ), "class enum")

    approval_policy = criteria.get("approval_boundary_policy")
    add("approval_boundary_policy", isinstance(approval_policy, list) and len(approval_policy) >= 3 and all(
        isinstance(x, str) and x.strip() for x in approval_policy
    ), "non-empty policy list")

    # --- TSV mirror validation ---
    tsv_problems = []
    try:
        rows = list(csv.DictReader(tsv_text.splitlines(), delimiter="\t"))
    except Exception as exc:
        rows = []
        tsv_problems.append(f"tsv parse: {exc}")
    expected_cols = {
        "finding_id", "kind", "status", "primary_class", "required_classes",
        "software_converter_closable", "can_close_without_external_evidence",
        "can_close_synthetic_only", "wave18_unresolved_field_count",
        "wave18_unresolved_row_indices", "wave18_row_status_counts",
        "wave18_dependency_findings", "required_evidence_summary",
        "required_approval_scope_summary", "validation_owner_roles",
        "closure_criteria_summary", "remaining_gap_next_step",
        "synthetic_or_static_insufficient",
    }
    if rows:
        if not expected_cols <= set(rows[0].keys()):
            tsv_problems.append(f"missing columns {expected_cols - set(rows[0].keys())}")
        if [r.get("finding_id") for r in rows] != open_ids:
            tsv_problems.append("tsv finding order/ids")
    else:
        tsv_problems.append("no tsv rows")
    if len(rows) == len(items):
        for row, it in zip(rows, items):
            if not isinstance(it, dict):
                continue
            if row.get("kind") != it.get("kind"):
                tsv_problems.append(f"{it.get('finding_id')}: kind")
            if row.get("status") != "OPEN":
                tsv_problems.append(f"{it.get('finding_id')}: status")
            if row.get("primary_class") != it.get("primary_class"):
                tsv_problems.append(f"{it.get('finding_id')}: primary_class")
            if row.get("required_classes") != "|".join(it.get("required_classes", [])):
                tsv_problems.append(f"{it.get('finding_id')}: required_classes")
            for field in ("software_converter_closable", "can_close_without_external_evidence", "can_close_synthetic_only"):
                if row.get(field) != "false":
                    tsv_problems.append(f"{it.get('finding_id')}: {field}")
            if row.get("synthetic_or_static_insufficient") != "true":
                tsv_problems.append(f"{it.get('finding_id')}: synthetic_or_static_insufficient")
            if row.get("wave18_unresolved_field_count") != str(it["wave18_state"]["wave18_unresolved_field_count"]):
                tsv_problems.append(f"{it.get('finding_id')}: unresolved field count")
            if row.get("wave18_unresolved_row_indices") != ",".join(str(x) for x in it["wave18_state"]["wave18_unresolved_row_indices"]):
                tsv_problems.append(f"{it.get('finding_id')}: unresolved row indices")
            counts = json.loads(row.get("wave18_row_status_counts", "{}"))
            if counts != it["wave18_state"]["wave18_row_status_counts"]:
                tsv_problems.append(f"{it.get('finding_id')}: row status counts")
            if row.get("wave18_dependency_findings") != "|".join(it["wave18_state"]["wave18_dependency_findings"]):
                tsv_problems.append(f"{it.get('finding_id')}: dependency findings")
            if row.get("validation_owner_roles") != "|".join(it.get("validation_owner_roles", [])):
                tsv_problems.append(f"{it.get('finding_id')}: validation roles")
            if row.get("required_evidence_summary") != " || ".join(it.get("required_evidence", [])):
                tsv_problems.append(f"{it.get('finding_id')}: required_evidence_summary")
            if row.get("required_approval_scope_summary") != " || ".join(it.get("required_approval_scope", [])):
                tsv_problems.append(f"{it.get('finding_id')}: required_approval_scope_summary")
            if row.get("closure_criteria_summary") != " || ".join(it.get("closure_criteria", [])):
                tsv_problems.append(f"{it.get('finding_id')}: closure_criteria_summary")
            if row.get("remaining_gap_next_step") != it.get("remaining_gap", "") + " NEXT: " + it.get("next_step", ""):
                tsv_problems.append(f"{it.get('finding_id')}: remaining_gap_next_step")
    else:
        tsv_problems.append(f"tsv rows {len(rows)} != items {len(items)}")
    add("tsv_mirrors_json", not tsv_problems, "; ".join(tsv_problems[:12]))

    # --- files, manifests, baseline, snapshots ---
    file_details = {}
    if check_files:
        ref_checks, ref_mismatches = _check_wave18_refs(criteria)
        for c in ref_checks:
            add(*c)
        hist_checks, hist_errs = _check_historical_snapshot(criteria)
        for c in hist_checks:
            add(*c)
        old_checks, old_details = _check_old_evidence(report, criteria)
        for c in old_checks:
            add(*c)
        base_checks, base_details = _check_baseline(criteria, report)
        for c in base_checks:
            add(*c)
        file_details = {
            "wave18_reference_mismatches": ref_mismatches,
            "historical_snapshot_errors": hist_errs,
            "frozen_evidence": old_details,
            "wave19_baseline": base_details,
        }

    passed = all(c["passed"] for c in checks)
    for c in checks:
        if not c["passed"]:
            errors.append(f"{c['name']}: {c['detail']}")
    out = {
        "schema": VALIDATION_SCHEMA,
        "evidence_scope": "STATIC_ANALYSIS_ONLY",
        "no_execution_statement": NO_EXECUTION_STATEMENT,
        "passed": passed,
        "check_count": len(checks),
        "failed_check_count": sum(1 for c in checks if not c["passed"]),
        "checks": checks,
        "errors": errors,
        "counts": {
            "items": len(items),
            "blockers": kinds.count("BLOCKER"),
            "gaps": kinds.count("GAP"),
            "open": sum(1 for it in items if isinstance(it, dict) and it.get("status") == "OPEN"),
            "primary_classes": primary_counts,
            "required_classes": required_counts,
            "resolved_preserved": len(resolved_rows),
            "wave18_provenance_rows": 116,
        },
        "files": file_details,
        "criteria_references": {
            "wave18_report_sha256": sha256_file(W18_REPORT),
            "wave18_tsv_sha256": sha256_file(W18_TSV),
            "wave18_manifest_sha256": sha256_file(W18_MANIFEST),
            "wave19_baseline_sha256": sha256_file(W19_BASELINE),
        },
    }
    return out, errors


def build_validation_report(
    criteria_path: Path = DEFAULT_JSON,
    tsv_path: Path = DEFAULT_TSV,
    check_files: bool = True,
):
    criteria_text = criteria_path.read_text()
    criteria = load_json_checked(criteria_path)
    tsv_text = tsv_path.read_text()
    result, errors = validate_document(criteria, tsv_text, check_files=check_files)
    result["criteria_json"] = {
        "path": str(criteria_path.relative_to(ROOT)) if criteria_path.is_relative_to(ROOT) else str(criteria_path),
        "sha256": sha256_bytes(criteria_text.encode()),
    }
    result["criteria_tsv"] = {
        "path": str(tsv_path.relative_to(ROOT)) if tsv_path.is_relative_to(ROOT) else str(tsv_path),
        "sha256": sha256_bytes(tsv_text.encode()),
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--criteria", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--tsv", type=Path, default=DEFAULT_TSV)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--skip-file-checks", action="store_true")
    args = parser.parse_args()
    result = build_validation_report(args.criteria, args.tsv, check_files=not args.skip_file_checks)
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.out is not None:
        args.out.write_text(text)
    else:
        print(text, end="")
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
