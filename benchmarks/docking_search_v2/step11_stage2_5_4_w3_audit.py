#!/usr/bin/env python3
"""Stage 2.5.4 W3: stored-evidence hardening and W2 multi-position linkage audit.

This verifier never trusts submitted hashes alone.  It reloads the pinned W2
commits from git objects, recomputes the 31-pair control ledger and the 181
inventory / 75 candidate-call position tables, and fails closed on any
mutation, omission, replacement or ambiguity deletion.  It is a non-sealing
pre-review artifact: official K=101 and all G4/G6/training guards stay blocked.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

MODULE_DIR = Path(__file__).resolve().parent
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import step11_stage2_5_3_w3_audit as base  # noqa: E402

REPO_ROOT = MODULE_DIR.parents[1]
DEFAULT_W2_REPO = base.DEFAULT_W2_REPO
OLD_SCRIPT = MODULE_DIR / "step11_stage2_5_3_w3_audit.py"
OLD_EVIDENCE_DIR = MODULE_DIR / "evidence" / "step11_stage2_5_3" / "w3"
DEFAULT_EVIDENCE_DIR = MODULE_DIR / "evidence" / "step11_stage2_5_4" / "w3"
NEW_SCRIPT = Path(__file__).resolve()

W2_POSITION_COMMIT = "96429536e5e8872785c7482566414d287478a433"
W2_POSITION_PREREG_COMMIT = "03d9013ba6d399c42338f5918940ea13bd3e63bc"
W2_POSITION_PREFIX = "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w2/"

POSITION_FILE_HASHES = {
    "control_link_table.tsv": "29b7fee3e1797c0f469b8ff93eb14884042abedaaee52f703cf0b6b5f553dd67",
    "ligand_position_inventory.tsv": "c1725a817eba275ecad1f69ce5fec7eafc675546bb58516b7eb8e1650f504a38",
    "position_candidate_calls.tsv": "6258a16decd162c51888e864029ba4a42507486a7e6cbe482be7485cec1d1a1a",
    "ligand_position_decision_changes.tsv": "10bf7308b9d46b9fe0cefac5517046b9b4761f5432626fb85a14c677447dc6fa",
    "pocket_audit_summary.json": "b4f15b58d1ee43c7433b6a71f7d8821328c8eda6c8ce01c304f0b7e169043056",
    "sha256_manifest.json": "b71ec0eb6dc648433663193c034d75706221b4e46f8c98bcbc10e52b0618bcf9",
    "REPORT.ko.md": "49061df4ebef9baae138e16c7e4b38933c925095a0bb4266a3412c2c79d9c70f",
    "alt_mapping_cache_audit.json": "44458daf86f4a69e68dbdc819f13747028871dff13de377efcf1b8ead0cc424d",
    "cache_integrity_tests.json": "ac72f1c3241b59b2b63c8e462e8634830fe0462519c5c2b5995486f008e24df1",
    "duplicate_position_report.json": "e0a78923848ee053afa0a97cf5856ceb0821e5d9a4840c77d9a0700c6b229d0f",
    "path_regression_log.json": "9756f220382b436d787f9d1bcaa1c390f4fabde1add4f2a69a6d54acbce13f89",
    "pre_registration.json": "73abae3d1420ef6c11fdb146bb7b5b008c6f82c3179da428800c76b0b87d91aa",
    "SITE_SELECTION_PROTOCOL.ko.md": "7999e194d486eaa41e70475833eddc8ccdbf50a8f293684d1e37467fa19704ed",
}
PREREG_ONLY_FILES = {"pre_registration.json", "SITE_SELECTION_PROTOCOL.ko.md"}

LINK_COLUMNS = [
    "pair_id", "panel_id", "group", "expected_call", "observed_call",
    "expected_match", "gate_pass", "source_commit", "source_file",
    "source_file_sha256", "source_row_sha256", "source_pre_registration",
    "source_pre_registration_sha256", "current_site_rule_status",
    "current_site_rule_call", "decision_change", "candidate_count",
    "candidate_calls", "candidate_overlaps",
]
INVENTORY_COLUMNS = [
    "pdb_id", "model_index", "auth_asym_id", "label_asym_id", "ccd",
    "auth_seq_id", "ins_code", "label_seq_id", "altloc_set", "altloc_labels",
    "occupancy_min", "occupancy_max", "all_atom_count", "heavy_atom_count",
    "legacy_heavy_atom_count", "has_carbon", "legacy_eligible",
    "primary_altloc", "primary_heavy_atom_count", "primary_carbon_present",
    "occupancy_all_zero", "coordinate_status", "viability",
    "canonical_group_id", "annotation_site_ids", "annotation_details",
    "pair_ids", "pair_roles", "target_pair_roles", "duplicate_flags",
    "linear_duplicate_group", "linear_duplicate_count",
    "spatial_duplicate_group", "cross_chain_duplicate", "pair_reuse_duplicate",
    "is_target_ligand_for_any_pair",
]
CALL_COLUMNS = [
    "pair_id", "panel_id", "group", "query_pdb", "reference_pdb",
    "expected_primary_call", "observed_call", "query_target_ligand_ccd",
    "reference_target_ligand_ccd", "site_scope", "selected_for_primary",
    "selection_reason", "query_site_id", "query_site_annotations",
    "query_site_instance_id", "query_site_auth_seq_id", "query_site_ins_code",
    "query_site_altloc", "reference_site_id", "reference_site_annotations",
    "reference_site_instance_id", "reference_site_auth_seq_id",
    "reference_site_ins_code", "reference_site_altloc", "query_conformer",
    "reference_conformer", "query_chain", "query_chain_label",
    "reference_chain", "reference_chain_label", "query_contact_count",
    "reference_contact_count", "query_contact_residues",
    "reference_contact_residues", "query_ligand_heavy_atoms",
    "reference_ligand_heavy_atoms", "primary_call",
    "primary_pocket_overlap", "legacy_call", "legacy_pocket_overlap",
    "chain_pairing_ambiguous", "unresolved_reason", "n_resolved_ca_pairs",
    "ca_rmsd_angstrom", "domain_structurally_supported",
    "alignment_fraction_resolved", "fraction_ca_within_5A",
    "n_both_contact", "chain_pairing_candidates_json",
]
CHANGE_COLUMNS = [
    "pair_id", "panel_id", "group", "query_pdb", "reference_pdb",
    "expected_primary_call", "observed_call", "expected_match", "gate_pass",
    "query_target_ligand_ccd", "reference_target_ligand_ccd",
    "query_site_status", "reference_site_status", "current_site_rule_status",
    "current_site_rule_call", "selection_reason", "n_query_physical_sites",
    "n_reference_physical_sites", "selected_query_site_ids",
    "selected_reference_site_ids", "selected_site_combination_count",
    "frozen_primary_pocket_overlap", "current_primary_pocket_overlap",
    "current_overlap_band", "frozen_overlap_band", "selected_primary_call",
    "selected_legacy_coords_call", "selected_query_chain",
    "selected_reference_chain", "selected_query_contact_count",
    "selected_reference_contact_count", "candidate_count", "candidate_calls",
    "candidate_overlaps", "candidate_overlap_bands",
    "p02_role_alternative_calls", "p02_role_alternative_overlaps",
    "decision_change", "decision_change_reasons", "unresolved_reason",
]

OUTPUT_LINK_COLUMNS = [
    "pair_id", "panel_id", "group", "source_commit", "source_file",
    "source_file_sha256", "source_row_sha256", "source_pre_registration",
    "source_pre_registration_sha256", "expected_call", "observed_call",
    "expected_match", "gate_pass", "current_site_rule_status",
    "current_site_rule_call", "decision_change", "candidate_count",
    "candidate_calls", "candidate_overlaps", "role_alternative_present",
    "role_alternative_call", "role_alternative_overlap",
    "n15_alt_position_note",
]
COUNTEREXAMPLE_COLUMNS = [
    "case_id", "target_scope", "verification_layer", "mutation",
    "expected_outcome", "observed_outcome", "blocked", "error_excerpt",
    "cli_exit_code",
]

STATUS_VALUES = {
    "NO_TARGET_LIGAND_NA",
    "OK_UNIQUE_POSITION",
    "OK_MULTI_POSITION_STABLE",
    "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
}
CALL_VALUES = {
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "NO_DOMAIN_HIT",
    "PARTIAL_DOMAIN_POCKET_OVERLAP",
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "UNRESOLVED_DATA",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
}
EXPECTED_PANEL_FAILURES = {
    "stage2_5_old13": ["P_02", "P_03"],
    "stage2_5_1_new9": ["N_10"],
    "stage2_5_2_fresh9": ["N_15"],
}
EXPECTED_STABLE_MULTI = ["N_07", "N_10", "N_12", "N_16", "P_01", "P_02", "P_13"]
EXPECTED_AMBIGUOUS = ["N_15", "P_09", "P_15"]
EXPECTED_DECISION_CHANGE = ["N_15", "P_02", "P_09", "P_15"]
EXPECTED_FAILURES_ALL = ["N_10", "N_15", "P_02", "P_03"]


def _require(cond: bool, msg: str) -> None:
    base._require(cond, msg)


def _sha(data: bytes) -> str:
    return base.sha256_bytes(data)


def _sha_file(path: Path) -> str:
    return base.sha256_file(path)


def _parse_bool(value: Any, name: str) -> bool:
    if not isinstance(value, str) or value not in ("true", "false"):
        raise base.AuditError(f"{name}: expected true/false string, got {value!r}")
    return value == "true"


def _parse_overlap(value: str, name: str) -> float | None:
    if value == "NA":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise base.AuditError(f"{name}: non-numeric overlap {value!r}") from exc
    _require(math.isfinite(parsed) and 0.0 <= parsed <= 1.0,
             f"{name}: overlap out of bounds {value!r}")
    return parsed


def _write_tsv(path: Path, columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    base._write_tsv(path, columns, rows)


def _tsv_bytes(columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), delimiter="\t", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k) for k in columns})
    return buf.getvalue().encode("utf-8")


def _json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def load_position_snapshot(repo: str | Path = DEFAULT_W2_REPO) -> dict[str, Any]:
    """Load pinned W2 position evidence from git objects and verify all hashes."""
    repo_s = str(repo)
    base._require_full_commit(repo_s, W2_POSITION_COMMIT)
    base._require_full_commit(repo_s, W2_POSITION_PREREG_COMMIT)
    files: dict[str, bytes] = {}
    for name, expected_sha in POSITION_FILE_HASHES.items():
        commit = W2_POSITION_PREREG_COMMIT if name in PREREG_ONLY_FILES else W2_POSITION_COMMIT
        data = base.git_blob(repo_s, commit, W2_POSITION_PREFIX + name)
        _require(_sha(data) == expected_sha,
                 f"pinned W2 position input SHA mismatch: {name}")
        files[name] = data
    manifest = base.parse_json_bytes(files["sha256_manifest.json"], "W2 position sha256_manifest.json")
    _require(isinstance(manifest, dict), "W2 position manifest must be an object")
    _require(manifest.get("manifest_self_excluded") is True,
             "W2 position manifest must exclude itself")
    entries = manifest.get("files")
    _require(isinstance(entries, list) and len(entries) == 12,
             "W2 position manifest must list exactly 12 files")
    seen: set[str] = set()
    checked = 0
    for entry in entries:
        _require(isinstance(entry, dict), "W2 position manifest entry must be object")
        rel = entry.get("path")
        _require(isinstance(rel, str) and rel.startswith(W2_POSITION_PREFIX),
                 f"W2 position manifest scope rejected: {rel!r}")
        name = rel[len(W2_POSITION_PREFIX):]
        _require(name not in seen, f"W2 position manifest duplicate file: {name}")
        seen.add(name)
        _require(name in files, f"W2 position manifest lists unknown file: {name}")
        _require(entry.get("sha256") == POSITION_FILE_HASHES[name]
                 and entry.get("bytes") == len(files[name]),
                 f"W2 position manifest hash/size mismatch: {name}")
        checked += 1
    _require(checked == 12
             and seen == set(POSITION_FILE_HASHES) - {"sha256_manifest.json"},
             "W2 position manifest does not cover every pinned file")
    _require(manifest.get("pre_registration_sha256") == POSITION_FILE_HASHES["pre_registration.json"],
             "W2 position manifest pre-registration SHA mismatch")
    _require(manifest.get("protocol_sha256") == POSITION_FILE_HASHES["SITE_SELECTION_PROTOCOL.ko.md"],
             "W2 position manifest protocol SHA mismatch")
    pre = base.parse_json_bytes(files["pre_registration.json"], "W2 position pre_registration.json")
    _require(isinstance(pre, dict), "W2 position pre-registration must be object")
    protocol_text = files["SITE_SELECTION_PROTOCOL.ko.md"].decode("utf-8")
    return {
        "repo": repo_s,
        "commit": W2_POSITION_COMMIT,
        "prereg_commit": W2_POSITION_PREREG_COMMIT,
        "files": files,
        "manifest": manifest,
        "pre_registration": pre,
        "protocol_text": protocol_text,
        "manifest_verification": {
            "manifest_sha256": POSITION_FILE_HASHES["sha256_manifest.json"],
            "files_checked": checked,
            "mismatches": 0,
            "manifest_self_excluded": True,
            "repo_scoped_only": True,
        },
    }


def _position_source_meta(pos: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "w2_position_commit": pos["commit"],
        "w2_position_prereg_commit": pos["prereg_commit"],
        "w2_position_evidence_dir": W2_POSITION_PREFIX.rstrip("/"),
        "file_hashes": dict(sorted(POSITION_FILE_HASHES.items())),
        "manifest_verification": dict(pos["manifest_verification"]),
    }


def _ledger_key(row: Mapping[str, Any]) -> tuple[str, str]:
    panel_id = row.get("panel_id")
    pair_id = row.get("pair_id")
    _require(isinstance(panel_id, str) and panel_id, "ledger row missing panel_id")
    _require(isinstance(pair_id, str) and pair_id, "ledger row missing pair_id")
    return panel_id, pair_id


def verify_position_tables(
    pos: Mapping[str, Any],
    panel_audit: Mapping[str, Any],
) -> dict[str, Any]:
    """Recompute and validate all W2 position tables against pinned rules/ledger."""
    _require(POSITION_FILE_HASHES["pre_registration.json"]
             == _sha(pos["files"]["pre_registration.json"]),
             "W2 position pre-registration SHA mismatch")
    _require(POSITION_FILE_HASHES["SITE_SELECTION_PROTOCOL.ko.md"]
             == _sha(pos["files"]["SITE_SELECTION_PROTOCOL.ko.md"]),
             "W2 position protocol SHA mismatch")
    pre = pos["pre_registration"]
    _require(pre.get("schema_id")
             == "betelgeuze.step11_stage2_5_3_w2_site_cache_preregistration/1.0.0",
             "W2 position pre-registration schema_id mismatch")
    frozen = pre.get("frozen_control_panel")
    _require(isinstance(frozen, dict), "W2 position pre-registration missing frozen_control_panel")
    _require(frozen.get("total_pairs") == 31 and frozen.get("total_pass") == 27
             and frozen.get("total_fail") == 4
             and frozen.get("old13", {}).get("n_pairs") == 13
             and frozen.get("old13", {}).get("pass") == 11
             and frozen.get("old13", {}).get("fail") == ["P_02", "P_03"]
             and frozen.get("new9", {}).get("n_pairs") == 9
             and frozen.get("new9", {}).get("pass") == 8
             and frozen.get("new9", {}).get("fail") == ["N_10"]
             and frozen.get("fresh9", {}).get("n_pairs") == 9
             and frozen.get("fresh9", {}).get("pass") == 8
             and frozen.get("fresh9", {}).get("fail") == ["N_15"]
             and frozen.get("registered_pairs_are_frozen_and_must_not_change") is True,
             "W2 position pre-registration frozen panel altered")
    rules = pre.get("p0_site_selection_rules")
    _require(isinstance(rules, dict)
             and rules.get("status") == "PRE-REGISTERED_BEFORE_ANALYSIS"
             and rules.get("scope_pairs") == "all 31 frozen control pairs",
             "W2 position pre-registration site rule scope/status altered")
    contact = rules.get("contact_pocket_rule")
    _require(isinstance(contact, dict)
             and contact.get("contact_cutoff_angstrom") == 5.0
             and contact.get("pocket_radius_angstrom") == 3.0
             and contact.get("overlap_supported") == 0.5
             and contact.get("overlap_partial") == 0.2
             and contact.get("min_resolved_ca_pairs") == 40
             and contact.get("min_alignment_fraction") == 0.5
             and contact.get("max_ca_rmsd_angstrom") == 4.0
             and contact.get("fraction_ca_within_5A") == 0.6,
             "W2 position pre-registration contact/pocket thresholds altered")
    site_rule_text = json.dumps(rules.get("site_selection_rule"), ensure_ascii=False)
    _require("UNKNOWN_AMBIGUOUS_LIGAND_POSITION" in site_rule_text
             and "tie-break" in site_rule_text.lower().replace("tie-break", "tie-break"),
             "W2 position pre-registration site selection rule missing ambiguity/no-tie-break rule")
    _require(pre.get("control_link_table_fields") == LINK_COLUMNS,
             "W2 position pre-registration control_link_table_fields altered")
    n15_note = str(frozen.get("n15_transcript_note", ""))
    _require("16 query contacts" in n15_note and "15 reference contacts" in n15_note,
             "W2 position pre-registration N_15 contact note altered")
    proto = str(pos.get("protocol_text", ""))
    _require("UNKNOWN_AMBIGUOUS_LIGAND_POSITION" in proto
             and "31" in proto and "독립 검증" in proto,
             "W2 position protocol missing ambiguity/no-tie-break rule")
    # Also verify the W2 manifest's own committed link/inventory/calls hashes.
    manifest_entries = {
        entry["path"][len(W2_POSITION_PREFIX):]: entry["sha256"]
        for entry in pos["manifest"]["files"]
    }
    for name in (
        "control_link_table.tsv", "ligand_position_inventory.tsv",
        "position_candidate_calls.tsv", "ligand_position_decision_changes.tsv",
    ):
        _require(manifest_entries.get(name) == POSITION_FILE_HASHES[name],
                 f"W2 position manifest table hash mismatch: {name}")
    link_cols, link_rows = base.parse_tsv(
        pos["files"]["control_link_table.tsv"], "W2 control_link_table.tsv"
    )
    inv_cols, inv_rows = base.parse_tsv(
        pos["files"]["ligand_position_inventory.tsv"], "W2 ligand_position_inventory.tsv"
    )
    call_cols, call_rows = base.parse_tsv(
        pos["files"]["position_candidate_calls.tsv"], "W2 position_candidate_calls.tsv"
    )
    chg_cols, chg_rows = base.parse_tsv(
        pos["files"]["ligand_position_decision_changes.tsv"],
        "W2 ligand_position_decision_changes.tsv",
    )
    _require(link_cols == LINK_COLUMNS, "W2 control_link_table columns altered")
    _require(inv_cols == INVENTORY_COLUMNS, "W2 ligand_position_inventory columns altered")
    _require(call_cols == CALL_COLUMNS, "W2 position_candidate_calls columns altered")
    _require(chg_cols == CHANGE_COLUMNS, "W2 ligand_position_decision_changes columns altered")
    _require(len(link_rows) == 31 and len(chg_rows) == 31,
             "W2 position link/decision-change tables must contain 31 rows")
    _require(len(inv_rows) == 181, "W2 ligand_position_inventory must contain 181 rows")
    _require(len(call_rows) == 75, "W2 position_candidate_calls must contain 75 rows")

    expected_ledger: dict[tuple[str, str], Mapping[str, Any]] = {}
    ledger_by_pair: dict[str, Mapping[str, Any]] = {}
    for row in panel_audit["ledger_export"]:
        key = _ledger_key(row)
        _require(key not in expected_ledger, f"W3 ledger duplicate composite key {key}")
        expected_ledger[key] = row
        pair_id = str(row["pair_id"])
        _require(pair_id not in ledger_by_pair, f"W3 ledger duplicate pair_id {pair_id}")
        ledger_by_pair[pair_id] = row
    _require(len(expected_ledger) == 31, "recomputed W3 ledger does not have 31 rows")

    link_map: dict[str, dict[str, str]] = {}
    link_by_key: dict[tuple[str, str], dict[str, str]] = {}
    for row in link_rows:
        pair_id = row.get("pair_id")
        _require(isinstance(pair_id, str) and pair_id and pair_id not in link_map,
                 f"W2 control_link_table duplicate/empty pair_id {pair_id!r}")
        key = _ledger_key(row)
        _require(key not in link_by_key,
                 f"W2 control_link_table duplicate composite key {key}")
        _require(key in expected_ledger,
                 f"W2 control_link_table unexpected composite key {key}")
        link_map[pair_id] = row
        link_by_key[key] = row
        exp = expected_ledger[key]
        source_file_expected = {
            "stage2_5_old13": f"{base.EV_OLD}/pocket_controls.tsv",
            "stage2_5_1_new9": f"{base.EV_FOLLOW}/new_control_results.tsv",
            "stage2_5_2_fresh9": f"{base.EV_FRESH}/new_control_results.tsv",
        }[row["panel_id"]]
        source_pre_expected = {
            "stage2_5_old13": f"{base.EV_OLD}/pre_registration.json",
            "stage2_5_1_new9": f"{base.EV_FOLLOW}/pre_registration.json",
            "stage2_5_2_fresh9": f"{base.EV_FRESH}/pre_registration.json",
        }[row["panel_id"]]
        checks = {
            "group": exp["group"],
            "expected_call": exp["expected_primary_call"],
            "observed_call": exp["observed_call_recomputed"],
            "expected_match": str(exp["expected_match_recomputed"]).lower(),
            "gate_pass": str(exp["gate_pass_recomputed"]).lower(),
            "source_commit": exp["source_commit"],
            "source_file": source_file_expected,
            "source_file_sha256": exp["source_results_sha256"],
            "source_row_sha256": exp["source_row_sha256"],
            "source_pre_registration": source_pre_expected,
            "source_pre_registration_sha256": exp["source_pre_registration_sha256"],
        }
        for field, expected in checks.items():
            _require(row.get(field) == expected,
                     f"W2 control_link_table {pair_id}.{field} mismatch with recomputed ledger")
    _require(set(link_by_key) == set(expected_ledger),
             "W2 control_link_table composite keys do not cover the 31-pair ledger")
    panel_counts: dict[str, list[bool]] = {pid: [] for pid in EXPECTED_PANEL_FAILURES}
    for row in link_rows:
        _parse_bool(row["expected_match"], f"W2 link {row['pair_id']}.expected_match")
        gate = _parse_bool(row["gate_pass"], f"W2 link {row['pair_id']}.gate_pass")
        _parse_bool(row["decision_change"], f"W2 link {row['pair_id']}.decision_change")
        _require(int(row["candidate_count"]) >= 0,
                 f"W2 link {row['pair_id']}.candidate_count invalid")
        panel_counts[row["panel_id"]].append(gate)
    _require({pid: sum(v) for pid, v in panel_counts.items()}
             == {"stage2_5_old13": 11, "stage2_5_1_new9": 8, "stage2_5_2_fresh9": 8},
             "W2 panel pass counts do not match 11/13, 8/9, 8/9")
    link_failures = sorted(row["pair_id"] for row in link_rows if row["gate_pass"] == "false")
    _require(link_failures == EXPECTED_FAILURES_ALL,
             f"W2 link failures altered: {link_failures}")

    chg_map: dict[str, dict[str, str]] = {}
    for row in chg_rows:
        pair_id = row.get("pair_id")
        _require(isinstance(pair_id, str) and pair_id and pair_id not in chg_map,
                 f"W2 decision_changes duplicate/empty pair_id {pair_id!r}")
        _require(pair_id in link_map,
                 f"W2 decision_changes unknown pair_id {pair_id}")
        chg_map[pair_id] = row
        link = link_map[pair_id]
        shared = (
            "pair_id", "panel_id", "group", "expected_primary_call", "observed_call",
            "expected_match", "gate_pass", "current_site_rule_status",
            "current_site_rule_call", "candidate_count", "candidate_calls",
            "candidate_overlaps", "decision_change",
        )
        for field in shared:
            link_field = {
                "expected_primary_call": "expected_call",
                "observed_call": "observed_call",
            }.get(field, field)
            _require(row.get(field) == link.get(link_field),
                     f"W2 decision_changes {pair_id}.{field} differs from link table")
        _parse_bool(row["expected_match"], f"W2 change {pair_id}.expected_match")
        _parse_bool(row["gate_pass"], f"W2 change {pair_id}.gate_pass")
        _parse_bool(row["decision_change"], f"W2 change {pair_id}.decision_change")
        _require(row["current_site_rule_status"] in STATUS_VALUES,
                 f"W2 decision_changes {pair_id} unknown site status")
        _require(row["current_site_rule_call"] in CALL_VALUES,
                 f"W2 decision_changes {pair_id} unknown rule call")
    _require(set(chg_map) == set(link_map) == set(ledger_by_pair),
             "W2 position link/change/ledger pair sets differ")

    inv_ids: set[str] = set()
    inv_by_pair: dict[str, list[dict[str, str]]] = {pid: [] for pid in link_map}
    for row in inv_rows:
        identity = (
            row["pdb_id"], row["model_index"], row["auth_asym_id"], row["label_asym_id"],
            row["ccd"], row["auth_seq_id"], row["ins_code"], row["altloc_set"],
        )
        _require(all(isinstance(x, str) for x in identity) and identity[0],
                 "W2 inventory missing identity field")
        _require(row["canonical_group_id"] not in inv_ids,
                 f"W2 inventory duplicate ligand instance {row['canonical_group_id']!r}")
        inv_ids.add(row["canonical_group_id"])
        _require(row["canonical_group_id"] == ",".join(identity),
                 "W2 inventory canonical_group_id does not match identity fields")
        _require(row["is_target_ligand_for_any_pair"] in ("0", "1"),
                 f"W2 inventory invalid target flag for {row['canonical_group_id']}")
        pair_ids = [p for p in row["pair_ids"].split(";") if p]
        _require(pair_ids, f"W2 inventory instance has no pair_ids: {row['canonical_group_id']}")
        _require(len(pair_ids) == len(set(pair_ids)),
                 f"W2 inventory duplicate pair_id inside instance {row['canonical_group_id']}")
        for pair_id in pair_ids:
            _require(pair_id in link_map,
                     f"W2 inventory unknown pair_id {pair_id} in {row['canonical_group_id']}")
            inv_by_pair[pair_id].append(row)
        roles = [r for r in row["pair_roles"].split(";") if r]
        _require(roles and all(r in ("query", "reference") for r in roles),
                 f"W2 inventory invalid pair_roles for {row['canonical_group_id']}")
        _require(row["coordinate_status"] in ("ELIGIBLE_PRIMARY", "NONVIABLE_ALL_ZERO_OCCUPANCY"),
                 f"W2 inventory invalid coordinate_status for {row['canonical_group_id']}")
    _require(all(inv_by_pair[p] for p in link_map),
             "W2 inventory does not cover every control pair")
    _require(len(inv_ids) == 181, "W2 inventory unique ligand instance count altered")

    calls_by_pair: dict[str, list[dict[str, str]]] = {pid: [] for pid in link_map}
    seen_call_keys: set[tuple[str, ...]] = set()
    for row in call_rows:
        _require(row["pair_id"] in link_map,
                 f"W2 candidate call unknown pair_id {row['pair_id']}")
        _require(row["site_scope"] in ("primary_selection", "role_alternative"),
                 f"W2 candidate call invalid site_scope {row['site_scope']!r}")
        _require(row["selected_for_primary"] in ("0", "1"),
                 f"W2 candidate call invalid selected_for_primary {row['selected_for_primary']!r}")
        if row["site_scope"] == "primary_selection":
            _require(row["selected_for_primary"] == "1"
                     and row["selection_reason"] == "selected_by_pre_registered_primary_site_rule",
                     f"W2 candidate call primary selection metadata invalid for {row['pair_id']}")
        else:
            _require(row["selected_for_primary"] == "0"
                     and row["selection_reason"] == "role_alternative_sensitivity_only"
                     and row["pair_id"] == "P_02",
                     f"W2 candidate call role_alternative metadata invalid for {row['pair_id']}")
        key = (
            row["pair_id"], row["site_scope"], row["query_site_instance_id"],
            row["reference_site_instance_id"], row["selected_for_primary"],
        )
        _require(key not in seen_call_keys,
                 f"W2 candidate call duplicate candidate key {key}")
        seen_call_keys.add(key)
        _require(row["primary_call"] in CALL_VALUES,
                 f"W2 candidate call unknown primary_call {row['primary_call']!r}")
        _require(row["query_site_instance_id"] in inv_ids
                 and row["reference_site_instance_id"] in inv_ids,
                 f"W2 candidate call references missing inventory position for {row['pair_id']}")
        _require(row["pair_id"] in
                 next(r for r in inv_rows if r["canonical_group_id"] == row["query_site_instance_id"])["pair_ids"].split(";"),
                 f"W2 query site not linked to pair {row['pair_id']}")
        _require(row["pair_id"] in
                 next(r for r in inv_rows if r["canonical_group_id"] == row["reference_site_instance_id"])["pair_ids"].split(";"),
                 f"W2 reference site not linked to pair {row['pair_id']}")
        link = link_map[row["pair_id"]]
        exp_ledger = ledger_by_pair[row["pair_id"]]
        for field in ("panel_id", "group", "expected_primary_call", "observed_call"):
            expected = (
                link["expected_call"] if field == "expected_primary_call" else link[field]
            )
            _require(row.get(field) == expected,
                     f"W2 candidate call {row['pair_id']}.{field} differs from link table")
        for field in ("query_pdb", "reference_pdb"):
            _require(row.get(field) == str(exp_ledger[field]),
                     f"W2 candidate call {row['pair_id']}.{field} differs from recomputed ledger")
        overlap = _parse_overlap(row["primary_pocket_overlap"],
                                 f"W2 candidate call {row['pair_id']}.primary_pocket_overlap")
        try:
            cands = json.loads(row["chain_pairing_candidates_json"])
        except Exception as exc:  # noqa: BLE001
            raise base.AuditError(f"W2 candidate call malformed chain_pairing_candidates_json: {exc}") from exc
        _require(isinstance(cands, list),
                 f"W2 candidate call chain_pairing_candidates_json must be list for {row['pair_id']}")
        if overlap is not None:
            _require(cands, f"W2 candidate call missing raw candidates for {row['pair_id']}")
            matches = [
                c.get("primary_overlap") for c in cands
                if isinstance(c, dict) and c.get("primary_call") == row["primary_call"]
                and isinstance(c.get("primary_overlap"), (int, float))
            ]
            _require(matches, f"W2 candidate call JSON missing matching call for {row['pair_id']}")
            _require(any(abs(float(m) - overlap) <= 5.1e-7 for m in matches),
                     f"W2 candidate call rounded overlap does not match raw candidate JSON for {row['pair_id']}")
        else:
            _require(not cands, f"W2 candidate call has candidates but overlap NA for {row['pair_id']}")
        calls_by_pair[row["pair_id"]].append(row)
    _require(sum(1 for r in call_rows if r["site_scope"] == "primary_selection") == 73
             and sum(1 for r in call_rows if r["site_scope"] == "role_alternative") == 2,
             "W2 candidate call scope counts must be 73 primary + 2 role_alternative")

    status_counts: dict[str, int] = {}
    call_counts: dict[str, int] = {}
    multi_pairs: list[str] = []
    for pair_id, link in sorted(link_map.items()):
        pair_calls = calls_by_pair[pair_id]
        primary_calls = [c for c in pair_calls if c["site_scope"] == "primary_selection"]
        role_calls = [c for c in pair_calls if c["site_scope"] == "role_alternative"]
        _require(int(link["candidate_count"]) == len(pair_calls),
                 f"W2 candidate_count {pair_id} does not equal {len(pair_calls)} call rows")
        _require(len(primary_calls) > 0 or len(role_calls) == 0,
                 f"W2 role alternative without primary rows for {pair_id}")
        if not primary_calls:
            expected_status = "NO_TARGET_LIGAND_NA"
            expected_rule_call = "NO_DOMAIN_HIT"
        elif len(primary_calls) == 1:
            expected_status = "OK_UNIQUE_POSITION"
            expected_rule_call = primary_calls[0]["primary_call"]
        elif len({c["primary_call"] for c in primary_calls}) == 1:
            expected_status = "OK_MULTI_POSITION_STABLE"
            expected_rule_call = primary_calls[0]["primary_call"]
            multi_pairs.append(pair_id)
        else:
            expected_status = "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
            expected_rule_call = "UNRESOLVED_DATA"
            multi_pairs.append(pair_id)
        _require(link["current_site_rule_status"] == expected_status
                 and chg_map[pair_id]["current_site_rule_status"] == expected_status,
                 f"W2 site rule status mismatch for {pair_id}: expected {expected_status}")
        _require(link["current_site_rule_call"] == expected_rule_call
                 and chg_map[pair_id]["current_site_rule_call"] == expected_rule_call,
                 f"W2 site rule call mismatch for {pair_id}: expected {expected_rule_call}")
        status_counts[expected_status] = status_counts.get(expected_status, 0) + 1
        call_counts[expected_rule_call] = call_counts.get(expected_rule_call, 0) + 1
        expected_calls_str = ";".join(sorted({c["primary_call"] for c in pair_calls}))
        _require(link["candidate_calls"] == expected_calls_str
                 and chg_map[pair_id]["candidate_calls"] == expected_calls_str,
                 f"W2 candidate_calls summary mismatch for {pair_id}")
        # Recompute the sorted unique raw overlap transcript from the call rows.
        raw_values: list[float] = []
        for call in pair_calls:
            overlap = _parse_overlap(call["primary_pocket_overlap"],
                                     f"W2 call {pair_id}.primary_pocket_overlap")
            if overlap is None:
                continue
            cands = json.loads(call["chain_pairing_candidates_json"])
            raw = [
                float(c["primary_overlap"]) for c in cands
                if isinstance(c, dict) and c.get("primary_call") == call["primary_call"]
                and isinstance(c.get("primary_overlap"), (int, float))
            ]
            chosen = min(raw, key=lambda x: abs(x - overlap))
            raw_values.append(chosen)
        raw_values = sorted(set(round(v, 15) for v in raw_values))
        stored_overlap_values = []
        if link["candidate_overlaps"]:
            stored_overlap_values = [float(x) for x in link["candidate_overlaps"].split(";")]
        _require(len(raw_values) == len(stored_overlap_values)
                 and all(abs(a - b) <= 1e-6 for a, b in zip(raw_values, stored_overlap_values)),
                 f"W2 candidate_overlaps mismatch for {pair_id}")
        _require(link["candidate_overlaps"] == chg_map[pair_id]["candidate_overlaps"],
                 f"W2 link/change candidate_overlaps mismatch for {pair_id}")
        decision_change = _parse_bool(link["decision_change"],
                                      f"W2 link {pair_id}.decision_change")
        ch = chg_map[pair_id]
        if decision_change:
            _require(ch["decision_change_reasons"].strip() != "",
                     f"W2 decision_change true missing reasons for {pair_id}")
        else:
            _require(ch["decision_change_reasons"] == "",
                     f"W2 decision_change false has reasons for {pair_id}")

    _require(status_counts == {
        "NO_TARGET_LIGAND_NA": 6,
        "OK_UNIQUE_POSITION": 15,
        "OK_MULTI_POSITION_STABLE": 7,
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION": 3,
    }, f"W2 site rule status counts altered: {status_counts}")
    stable_multi = sorted(
        pair_id for pair_id in link_map
        if chg_map[pair_id]["current_site_rule_status"] == "OK_MULTI_POSITION_STABLE"
    )
    ambiguous = sorted(
        pair_id for pair_id in link_map
        if chg_map[pair_id]["current_site_rule_status"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    )
    decision_change_ids = sorted(
        link_map[pair_id]["pair_id"]
        for pair_id in link_map
        if link_map[pair_id]["decision_change"] == "true"
    )
    _require(stable_multi == EXPECTED_STABLE_MULTI,
             f"W2 multi-position stable pair set altered: {stable_multi}")
    _require(ambiguous == EXPECTED_AMBIGUOUS,
             f"W2 ambiguous pair set altered: {ambiguous}")
    _require(decision_change_ids == EXPECTED_DECISION_CHANGE,
             f"W2 decision_change true set altered: {decision_change_ids}")
    _require(sorted(multi_pairs) == sorted(EXPECTED_STABLE_MULTI + EXPECTED_AMBIGUOUS),
             f"W2 multi-position pair count/set altered: {sorted(multi_pairs)}")

    # N_15 independent verification: two physical reference sites 2001/2002.
    n15_link = link_map["N_15"]
    n15_chg = chg_map["N_15"]
    n15_calls = [c for c in calls_by_pair["N_15"] if c["site_scope"] == "primary_selection"]
    _require(len(n15_calls) == 2, "N_15 must preserve both 2001 and 2002 candidate calls")
    by_site: dict[str, dict[str, str]] = {}
    for row in n15_calls:
        site = row["reference_site_auth_seq_id"]
        _require(site in ("2001", "2002") and site not in by_site,
                 f"N_15 reference site altered: {site!r}")
        by_site[site] = row
    _require(set(by_site) == {"2001", "2002"}, "N_15 reference sites must be exactly 2001 and 2002")
    n15_2001, n15_2002 = by_site["2001"], by_site["2002"]
    _require(n15_2001["primary_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
             and n15_2002["primary_call"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
             "N_15 primary calls altered")
    _require(n15_2001["primary_pocket_overlap"] == "0.514706"
             and n15_2002["primary_pocket_overlap"] == "0.000000",
             "N_15 overlap 0.514706/0 altered")
    raw_2001 = [
        float(c["primary_overlap"]) for c in json.loads(n15_2001["chain_pairing_candidates_json"])
        if isinstance(c, dict) and c.get("primary_call") == n15_2001["primary_call"]
    ]
    raw_2002 = [
        float(c["primary_overlap"]) for c in json.loads(n15_2002["chain_pairing_candidates_json"])
        if isinstance(c, dict) and c.get("primary_call") == n15_2002["primary_call"]
    ]
    _require(len(raw_2001) == 1 and abs(raw_2001[0] - 0.5147058823529411) < 1e-15,
             "N_15 2001 raw overlap altered")
    _require(len(raw_2002) == 1 and raw_2002[0] == 0.0,
             "N_15 2002 raw overlap altered")
    _require(n15_2001["query_contact_count"] == "16"
             and n15_2001["reference_contact_count"] == "15"
             and n15_2002["query_contact_count"] == "16"
             and n15_2002["reference_contact_count"] == "15",
             "N_15 contact counts 16/15 altered")
    _require(n15_2001["ca_rmsd_angstrom"] == "0.289000"
             and n15_2002["ca_rmsd_angstrom"] == "0.289000"
             and n15_2001["n_resolved_ca_pairs"] == "582"
             and n15_2002["n_resolved_ca_pairs"] == "582",
             "N_15 RMSD/resolved-CA changed")
    _require(n15_link["observed_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
             and n15_link["expected_call"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
             and n15_link["expected_match"] == "false" and n15_link["gate_pass"] == "false"
             and n15_chg["current_primary_pocket_overlap"] == "MULTIPLE:0.000000;0.514706",
             "N_15 registered failure or multiple-overlap transcript altered")

    # P_02 role separation: FOL is role alternative only; NAP stays primary.
    p02_calls = calls_by_pair["P_02"]
    p02_primary = [c for c in p02_calls if c["site_scope"] == "primary_selection"]
    p02_role = [c for c in p02_calls if c["site_scope"] == "role_alternative"]
    _require(len(p02_primary) == 2 and len(p02_role) == 2,
             "P_02 must preserve 2 primary NAP and 2 role-alternative FOL calls")
    _require(all(c["primary_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
                 and c["primary_pocket_overlap"] == "0.265873"
                 and c["reference_target_ligand_ccd"] == "NAP"
                 for c in p02_primary),
             "P_02 primary NAP call/overlap altered")
    _require(all(c["primary_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
                 and c["primary_pocket_overlap"] == "0.872928"
                 and c["reference_target_ligand_ccd"] == "FOL"
                 and c["reference_site_auth_seq_id"] == "161"
                 for c in p02_role),
             "P_02 role-alternative FOL call/overlap altered")
    _require(link_map["P_02"]["observed_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
             and link_map["P_02"]["current_site_rule_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
             and link_map["P_02"]["gate_pass"] == "false"
             and chg_map["P_02"]["p02_role_alternative_calls"]
             == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
             and chg_map["P_02"]["p02_role_alternative_overlaps"] == "0.872928",
             "P_02 role alternatives overwrote frozen primary decision")
    p02_inv = inv_by_pair["P_02"]
    fol_rows = [r for r in p02_inv if r["ccd"] == "FOL"]
    nap_rows = [r for r in p02_inv if r["ccd"] == "NAP"]
    _require(len(fol_rows) == 1 and fol_rows[0]["auth_seq_id"] == "161"
             and fol_rows[0]["is_target_ligand_for_any_pair"] == "0"
             and "reference" in fol_rows[0]["pair_roles"].split(";"),
             "P_02 FOL role-alternative ligand target flag altered")
    _require(len(nap_rows) == 1 and nap_rows[0]["auth_seq_id"] == "164"
             and nap_rows[0]["is_target_ligand_for_any_pair"] == "1",
             "P_02 NAP primary ligand target flag altered")
    for pair_id in link_map:
        ch = chg_map[pair_id]
        if pair_id != "P_02":
            _require(ch["p02_role_alternative_calls"] == ""
                     and ch["p02_role_alternative_overlaps"] == "",
                     f"unexpected P_02 role alternative fields on {pair_id}")

    # Build output link rows in deterministic order, preserving P02 role columns.
    out_rows: list[dict[str, str]] = []
    for key in sorted(link_by_key):
        link = link_by_key[key]
        pair_id = link["pair_id"]
        ch = chg_map[pair_id]
        role_present = ch["p02_role_alternative_calls"] != ""
        if pair_id == "N_15":
            n15_row_note = (
                "2001=0.514706:SUPPORTED_DOMAIN_POCKET_OVERLAP;"
                "2002=0.000000:DOMAIN_ALIGNED_NO_POCKET_OVERLAP;"
                "contacts=16/15;rmsd=0.289000"
            )
        else:
            n15_row_note = ""
        out_rows.append({
            "pair_id": pair_id,
            "panel_id": link["panel_id"],
            "group": link["group"],
            "source_commit": link["source_commit"],
            "source_file": link["source_file"],
            "source_file_sha256": link["source_file_sha256"],
            "source_row_sha256": link["source_row_sha256"],
            "source_pre_registration": link["source_pre_registration"],
            "source_pre_registration_sha256": link["source_pre_registration_sha256"],
            "expected_call": link["expected_call"],
            "observed_call": link["observed_call"],
            "expected_match": link["expected_match"],
            "gate_pass": link["gate_pass"],
            "current_site_rule_status": link["current_site_rule_status"],
            "current_site_rule_call": link["current_site_rule_call"],
            "decision_change": link["decision_change"],
            "candidate_count": link["candidate_count"],
            "candidate_calls": link["candidate_calls"],
            "candidate_overlaps": link["candidate_overlaps"],
            "role_alternative_present": "true" if role_present else "false",
            "role_alternative_call": ch["p02_role_alternative_calls"],
            "role_alternative_overlap": ch["p02_role_alternative_overlaps"],
            "n15_alt_position_note": n15_row_note,
        })
    _require(len(out_rows) == 31, "derived position link table must have 31 rows")

    inv_status_counts: dict[str, int] = {}
    for row in inv_rows:
        inv_status_counts[row["coordinate_status"]] = inv_status_counts.get(row["coordinate_status"], 0) + 1
    return {
        "counts": {
            "control_pairs": 31,
            "inventory_rows": 181,
            "candidate_call_rows": 75,
            "primary_selection_rows": 73,
            "role_alternative_rows": 2,
            "multi_position_pairs": 10,
            "multi_position_stable_pairs": 7,
            "ambiguous_pairs": 3,
            "decision_change_true_pairs": 4,
            "preserved_failures": 4,
        },
        "site_rule_status_counts": dict(sorted(status_counts.items())),
        "site_rule_call_counts": dict(sorted(call_counts.items())),
        "multi_position_pair_ids": sorted(EXPECTED_STABLE_MULTI + EXPECTED_AMBIGUOUS),
        "multi_position_stable_pair_ids": stable_multi,
        "ambiguous_pair_ids": ambiguous,
        "decision_change_true_pair_ids": decision_change_ids,
        "preserved_failure_pair_ids": EXPECTED_FAILURES_ALL,
        "panel_failure_ids": {
            "stage2_5_old13": ["P_02", "P_03"],
            "stage2_5_1_new9": ["N_10"],
            "stage2_5_2_fresh9": ["N_15"],
        },
        "n15_alternate_position": {
            "pair_id": "N_15",
            "reference_site_2001": {
                "auth_seq_id": "2001",
                "primary_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
                "overlap": "0.514706",
                "raw_overlap": 0.5147058823529411,
                "query_contacts": 16,
                "reference_contacts": 15,
                "ca_rmsd_angstrom": "0.289000",
                "n_resolved_ca_pairs": 582,
            },
            "reference_site_2002": {
                "auth_seq_id": "2002",
                "primary_call": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
                "overlap": "0.000000",
                "raw_overlap": 0.0,
                "query_contacts": 16,
                "reference_contacts": 15,
                "ca_rmsd_angstrom": "0.289000",
                "n_resolved_ca_pairs": 582,
            },
            "frozen_observed_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
            "frozen_expected_call": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
            "frozen_gate_pass": False,
            "multiple_overlap_transcript": "MULTIPLE:0.000000;0.514706",
            "alternate_zero_does_not_override_failure": True,
        },
        "p02_role_separation": {
            "pair_id": "P_02",
            "primary_ligand_ccd": "NAP",
            "primary_reference_site_auth_seq_id": "164",
            "primary_call": "PARTIAL_DOMAIN_POCKET_OVERLAP",
            "primary_overlap": "0.265873",
            "role_alternative_ligand_ccd": "FOL",
            "role_alternative_reference_site_auth_seq_id": "161",
            "role_alternative_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
            "role_alternative_overlap": "0.872928",
            "role_alternative_is_target_ligand": False,
            "official_gate_pass": False,
            "official_observed_call_preserved": "PARTIAL_DOMAIN_POCKET_OVERLAP",
            "decision_change": True,
        },
        "inventory_summary": {
            "unique_instances": 181,
            "coordinate_status_counts": dict(sorted(inv_status_counts.items())),
            "pairs_covered": 31,
            "duplicate_instances": 0,
        },
        "pre_registration_rules": {
            "status": "PRE-REGISTERED_BEFORE_ANALYSIS",
            "scope_pairs": "all 31 frozen control pairs",
            "thresholds": {
                "contact_cutoff_angstrom": 5.0,
                "pocket_radius_angstrom": 3.0,
                "overlap_supported": 0.5,
                "overlap_partial": 0.2,
                "min_resolved_ca_pairs": 40,
                "min_alignment_fraction": 0.5,
                "max_ca_rmsd_angstrom": 4.0,
                "fraction_ca_within_5A": 0.6,
            },
            "ambiguity_policy": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION; no geometry/contact/outcome tie-break",
            "n15_transcript_note": n15_note,
            "role_separation_policy": "P_02 NAP is primary residue 164; FOL 161 role_alternative sensitivity only",
        },
        "rule_checks": {
            "position_link_matches_recomputed_31_pair_ledger": True,
            "source_commit_file_row_prereg_hashes_verified": True,
            "inventory_181_unique_and_covers_31_pairs": True,
            "candidate_calls_75_unique_and_recomputed": True,
            "multi_position_10_stable_7_ambiguous_3_separated": True,
            "n15_2001_2002_overlap_recomputed": True,
            "p02_role_alternative_kept_separate": True,
            "preserved_failures_p02_p03_n10_n15": True,
            "new_w2_panel_not_introduced_or_merged": True,
            "position_omission_tamper_replacement_ambiguity_deletion_blocked": True,
        },
        "position_link_rows": out_rows,
        "verified_w3_failures": link_failures,
    }


def _render_markdown(evidence: Mapping[str, Any]) -> str:
    pa = evidence["position_audit"]
    lines = [
        "# Stage 2.5.4 W3 — Stored-Evidence Hardening and Position Uncertainty Linkage",
        "",
        f"- status: `{evidence['status']}`",
        f"- central acceptance: `{evidence['central_acceptance']}`",
        f"- official K preserved: `{evidence['non_sealing_guards']['official_K_preserved']}`",
        "- G4_STATUS: `BLOCKED`; G6_STATUS: `BLOCKED`; STAGE2_TRAINING_AUTHORIZED: `False`",
        "- real approval issued: `False`; central acceptance is separate and not assumed",
        "",
        "## P0-01 — stored evidence recomputation",
        "",
        "The Stage 2.5.3 `--verify-only` path now reloads the pinned W2 commits from git, "
        "recomputes all 31 control rows and compares every JSON/TSV/panel hash/approval "
        "field exactly; tampering fails closed with exit code 1 and an explicit `AuditError`.",
        "",
        "## P1-02 — W2 multi-position linkage",
        "",
        f"- pinned W2 commit: `{evidence['pinned_inputs']['w2_position_commit']}`",
        f"- pinned preregistration commit: `{evidence['pinned_inputs']['w2_position_prereg_commit']}`",
        f"- 31 pairs / 181 inventory positions / 75 candidate calls "
        f"({pa['counts']['primary_selection_rows']} primary + {pa['counts']['role_alternative_rows']} role alternative)",
        f"- site rule status counts: `{pa['site_rule_status_counts']}`",
        f"- multi-position 10 pairs: stable 7 = `{', '.join(pa['multi_position_stable_pair_ids'])}`; "
        f"ambiguous 3 = `{', '.join(pa['ambiguous_pair_ids'])}`",
        f"- decision_change true 4: `{', '.join(pa['decision_change_true_pair_ids'])}`",
        "- preserved failures: `P_02, P_03, N_10, N_15`; 27/31 is technical reporting only.",
        "",
        "### N_15 alternate-position check",
        "",
        "- 2BXM IMN residue 2001: overlap `0.514706` (raw `0.5147058823529411`), call "
        "`SUPPORTED_DOMAIN_POCKET_OVERLAP`; residue 2002: overlap `0.000000` (raw `0.0`), "
        "call `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`; both contacts `16/15`, CA RMSD `0.289000`, "
        "582 resolved CA pairs.",
        "- The frozen failure (`gate_pass=false`) is preserved; the alternate 0 overlap is "
        "diagnostic only and does not replace the registered primary judgment.",
        "",
        "### P_02 role separation",
        "",
        "- Primary NAP residue 164: `PARTIAL_DOMAIN_POCKET_OVERLAP`, overlap `0.265873`, "
        "frozen gate `false`.",
        "- Role-alternative FOL residue 161: `SUPPORTED_DOMAIN_POCKET_OVERLAP`, overlap "
        "`0.872928`, marked `role_alternative_sensitivity_only` and never a target ligand; "
        "it does not overwrite the official NAP decision.",
        "",
        "## Counterexample ledger",
        "",
        f"- `{evidence['counterexample_ledger']['rows']}` mutation cases were blocked "
        "(`blocked=true`); details are in `counterexample_ledger.tsv`.",
        "- CLI `--verify-only` exit codes: clean evidence `0`; tampered evidence `1` "
        "with `AuditError` on stderr (covered by tests).",
        "",
        "## Evidence files",
        "",
        "- `position_uncertainty_audit.json`",
        "- `position_uncertainty_audit.md`",
        "- `position_link_table.tsv` (31 rows)",
        "- `counterexample_ledger.tsv`",
        "- `sha256_manifest.json`",
        "",
        "## Reproduction commands",
        "",
    ]
    for command in evidence["reproduction_commands"]:
        lines.append(f"- `{command}`")
    lines += [
        "",
        "This is a pre-review, non-sealing, post-hoc exploratory audit of frozen controls; "
        "it is not independent experimental validation or central approval.",
        "",
    ]
    return "\n".join(lines)


def _mutate_copy_old(case_id: str, dst: Path) -> None:
    json_path = dst / "three_panel_control_audit.json"
    tsv_path = dst / "control_recompute_ledger_31.tsv"
    md_path = dst / "three_panel_control_audit.md"
    evidence = json.loads(json_path.read_text(encoding="utf-8"))
    if case_id == "p0_summary_fresh9_8_of_9_to_9_of_9":
        evidence["panel_summary"]["panels"]["stage2_5_2_fresh9"].update(
            pass_pairs=9, fail_pairs=0, failure_ids=[]
        )
        json_path.write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    elif case_id == "p0_ledger_n15_gate_pass_true":
        row = next(r for r in evidence["control_ledger"]["rows"] if r["pair_id"] == "N_15")
        row["gate_pass_recomputed"] = True
        json_path.write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    elif case_id == "p0_tsv_n15_to_n99":
        tsv_path.write_bytes(tsv_path.read_bytes().replace(b"N_15", b"N_99"))
    elif case_id == "p0_consistent_tamper_and_hash_refresh":
        evidence["panel_summary"]["panels"]["stage2_5_2_fresh9"].update(
            pass_pairs=9, fail_pairs=0, failure_ids=[]
        )
        row = next(r for r in evidence["control_ledger"]["rows"] if r["pair_id"] == "N_15")
        row["gate_pass_recomputed"] = True
        # Refresh TSV and MD/self hashes to simulate a sophisticated attacker.
        cols = evidence["control_ledger"]["columns"]
        tsv_bytes = base._render_expected_tsv_bytes(cols, evidence["control_ledger"]["rows"])
        tsv_path.write_bytes(tsv_bytes)
        evidence["control_ledger"]["ledger_tsv_sha256"] = base.sha256_bytes(tsv_bytes)
        evidence["outputs"]["ledger_tsv_sha256"] = base.sha256_bytes(tsv_bytes)
        md_bytes = base._render_markdown(evidence).encode("utf-8")
        md_path.write_bytes(md_bytes)
        evidence["outputs"]["evidence_md_sha256"] = base.sha256_bytes(md_bytes)
        json_path.write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    elif case_id == "p0_panel_deleted_from_summary":
        del evidence["panel_summary"]["panels"]["stage2_5_2_fresh9"]
        json_path.write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    elif case_id == "p0_duplicate_ledger_row":
        evidence["control_ledger"]["rows"].append(dict(evidence["control_ledger"]["rows"][0]))
        json_path.write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    elif case_id == "p0_malformed_panel_value":
        evidence["panel_summary"]["panels"]["stage2_5_old13"]["pass_pairs"] = "eleven"
        json_path.write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    else:
        raise RuntimeError(case_id)


OLD_CLI_CASES = [
    ("p0_summary_fresh9_8_of_9_to_9_of_9",
     "three_panel_control_audit.json",
     "fresh9 summary pass_pairs 8->9, fail_pairs 1->0, failure_ids []",
     "panel summary"),
    ("p0_ledger_n15_gate_pass_true",
     "three_panel_control_audit.json",
     "N_15 ledger gate_pass_recomputed false->true",
     "control ledger"),
    ("p0_tsv_n15_to_n99",
     "control_recompute_ledger_31.tsv",
     "TSV N_15 pair_id replaced with N_99",
     "TSV"),
    ("p0_consistent_tamper_and_hash_refresh",
     "three_panel_control_audit.json+TSV+MD",
     "N_15 true and fresh9 9/9 with TSV/MD/self hashes refreshed",
     "independently recomputed"),
    ("p0_panel_deleted_from_summary",
     "three_panel_control_audit.json",
     "delete fresh9 panel summary object",
     "panel summary"),
    ("p0_duplicate_ledger_row",
     "three_panel_control_audit.json",
     "append duplicate control ledger row",
     "control ledger"),
    ("p0_malformed_panel_value",
     "three_panel_control_audit.json",
     "replace old13 pass_pairs integer 11 with string 'eleven'",
     "panel summary"),
]


def _run_cli(script: Path, output_dir: Path, w2_repo: str | Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable, "-B", str(script), "--verify-only",
            "--output-dir", str(output_dir), "--w2-repo", str(w2_repo),
        ],
        capture_output=True, text=True, timeout=180,
    )
    err = (proc.stderr.strip().splitlines() or [""])[-1]
    return proc.returncode, err


def _mutate_table_case(case_id: str, pos: Mapping[str, Any]) -> None:
    # Mutate the deep copy loaded by caller through this helper's side-effect on
    # a freshly parsed snapshot is not used; mutations live in run_table_counterexamples.
    raise RuntimeError(case_id)


def _table_mutations(pos: Mapping[str, Any]) -> list[tuple[str, str, str, Any]]:
    """Return (case_id, mutation, expected_error_substring, mutated_pos)."""
    out: list[tuple[str, str, str, Any]] = []
    def fresh() -> dict[str, Any]:
        return {
            "files": dict(pos["files"]),
            "manifest": base.parse_json_bytes(pos["files"]["sha256_manifest.json"], "m"),
            "pre_registration": base.parse_json_bytes(pos["files"]["pre_registration.json"], "p"),
            "protocol_text": pos["protocol_text"],
            "commit": pos["commit"],
            "prereg_commit": pos["prereg_commit"],
            "repo": pos["repo"],
            "manifest_verification": dict(pos["manifest_verification"]),
        }
    # Work on row copies and rebuild TSV bytes in a fresh snapshot each time.
    def parse(name: str) -> list[dict[str, str]]:
        return [dict(r) for r in base.parse_tsv(pos["files"][name], name)[1]]

    def rebuild(snapshot: dict[str, Any], name: str, cols: Sequence[str],
                rows: Sequence[Mapping[str, Any]]) -> None:
        snapshot["files"][name] = _tsv_bytes(cols, rows)

    # 1. delete one N_15 candidate call row
    snap = fresh()
    calls = parse("position_candidate_calls.tsv")
    calls = [r for r in calls if not (r["pair_id"] == "N_15" and r["reference_site_auth_seq_id"] == "2002")]
    rebuild(snap, "position_candidate_calls.tsv", CALL_COLUMNS, calls)
    out.append(("p1_position_call_deleted_N15", "delete N_15 IMN 2002 candidate call row",
                "75 rows", snap))
    # 2. tamper N_15 2002 overlap 0 -> 0.514706
    snap = fresh()
    calls = parse("position_candidate_calls.tsv")
    for r in calls:
        if r["pair_id"] == "N_15" and r["reference_site_auth_seq_id"] == "2002":
            r["primary_pocket_overlap"] = "0.514706"
    rebuild(snap, "position_candidate_calls.tsv", CALL_COLUMNS, calls)
    out.append(("p1_n15_overlap_tampered", "N_15 residue 2002 overlap 0.000000->0.514706",
                "N_15", snap))
    # 3. delete ambiguity: make N_15 link/change stable SUPPORTED, gate true
    snap = fresh()
    links = parse("control_link_table.tsv")
    chgs = parse("ligand_position_decision_changes.tsv")
    for rows in (links, chgs):
        for r in rows:
            if r["pair_id"] == "N_15":
                r["current_site_rule_status"] = "OK_MULTI_POSITION_STABLE"
                r["current_site_rule_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    for r in links:
        if r["pair_id"] == "N_15":
            r["gate_pass"] = "true"
    rebuild(snap, "control_link_table.tsv", LINK_COLUMNS, links)
    rebuild(snap, "ligand_position_decision_changes.tsv", CHANGE_COLUMNS, chgs)
    out.append(("p1_n15_ambiguity_deleted", "replace N_15 ambiguous status with stable SUPPORTED/gate true",
                "N_15", snap))
    # 4. override P_02 primary call to SUPPORTED
    snap = fresh()
    calls = parse("position_candidate_calls.tsv")
    for r in calls:
        if r["pair_id"] == "P_02" and r["site_scope"] == "primary_selection":
            r["primary_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    rebuild(snap, "position_candidate_calls.tsv", CALL_COLUMNS, calls)
    out.append(("p1_p02_role_override", "change P_02 primary NAP call to SUPPORTED",
                "P_02", snap))
    # 5. delete P_02 role-alternative rows
    snap = fresh()
    calls = parse("position_candidate_calls.tsv")
    calls = [r for r in calls if not (r["pair_id"] == "P_02" and r["site_scope"] == "role_alternative")]
    rebuild(snap, "position_candidate_calls.tsv", CALL_COLUMNS, calls)
    out.append(("p1_p02_role_alt_deleted", "delete both P_02 role_alternative FOL rows",
                "75 rows", snap))
    # 6. delete inventory row for P_02 FOL 161
    snap = fresh()
    invs = parse("ligand_position_inventory.tsv")
    invs = [r for r in invs if not (r["pdb_id"] == "1RX2" and r["ccd"] == "FOL")]
    rebuild(snap, "ligand_position_inventory.tsv", INVENTORY_COLUMNS, invs)
    out.append(("p1_inventory_position_deleted", "delete 1RX2 FOL 161 inventory row",
                "181 rows", snap))
    # 7. duplicate inventory row
    snap = fresh()
    invs = parse("ligand_position_inventory.tsv")
    invs.append(dict(invs[0]))
    rebuild(snap, "ligand_position_inventory.tsv", INVENTORY_COLUMNS, invs)
    out.append(("p1_inventory_duplicate", "duplicate first inventory row",
                "181 rows", snap))
    # 8. tamper link gate_pass N_15 false->true only
    snap = fresh()
    links = parse("control_link_table.tsv")
    for r in links:
        if r["pair_id"] == "N_15":
            r["gate_pass"] = "true"
    rebuild(snap, "control_link_table.tsv", LINK_COLUMNS, links)
    out.append(("p1_link_gate_n15_true", "N_15 link gate_pass false->true",
                "gate_pass", snap))
    # 9. tamper source row hash
    snap = fresh()
    links = parse("control_link_table.tsv")
    links[0]["source_row_sha256"] = "0" * 64
    rebuild(snap, "control_link_table.tsv", LINK_COLUMNS, links)
    out.append(("p1_source_row_hash_tampered", "replace a link source_row_sha256 with zeros",
                "source_row_sha256", snap))
    # 10. delete P_09 ambiguity (preserve second ambiguous counterexample)
    snap = fresh()
    links = parse("control_link_table.tsv")
    chgs = parse("ligand_position_decision_changes.tsv")
    for rows in (links, chgs):
        for r in rows:
            if r["pair_id"] == "P_09":
                r["current_site_rule_status"] = "OK_MULTI_POSITION_STABLE"
                r["current_site_rule_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    rebuild(snap, "control_link_table.tsv", LINK_COLUMNS, links)
    rebuild(snap, "ligand_position_decision_changes.tsv", CHANGE_COLUMNS, chgs)
    out.append(("p1_p09_ambiguity_deleted", "replace P_09 ambiguous status with stable SUPPORTED",
                "P_09", snap))
    return out


EXPECTED_COUNTEREXAMPLE_CASES = {
    case_id: (target, mutation, expected_error_prefix)
    for case_id, target, mutation, expected_error_prefix in OLD_CLI_CASES
}
EXPECTED_COUNTEREXAMPLE_CASES.update({
    "p1_position_call_deleted_N15": ("position_candidate_calls.tsv", "delete N_15 IMN 2002 candidate call row", "75 rows"),
    "p1_n15_overlap_tampered": ("position_candidate_calls.tsv", "N_15 residue 2002 overlap 0.000000->0.514706", "N_15"),
    "p1_n15_ambiguity_deleted": ("control_link_table.tsv+ligand_position_decision_changes.tsv", "replace N_15 ambiguous status with stable SUPPORTED/gate true", "N_15"),
    "p1_p02_role_override": ("position_candidate_calls.tsv", "change P_02 primary NAP call to SUPPORTED", "P_02"),
    "p1_p02_role_alt_deleted": ("position_candidate_calls.tsv", "delete both P_02 role_alternative FOL rows", "75 rows"),
    "p1_inventory_position_deleted": ("ligand_position_inventory.tsv", "delete 1RX2 FOL 161 inventory row", "181 rows"),
    "p1_inventory_duplicate": ("ligand_position_inventory.tsv", "duplicate first inventory row", "181 rows"),
    "p1_link_gate_n15_true": ("control_link_table.tsv", "N_15 link gate_pass false->true", "gate_pass"),
    "p1_source_row_hash_tampered": ("control_link_table.tsv", "replace a link source_row_sha256 with zeros", "source_row_sha256"),
    "p1_p09_ambiguity_deleted": ("control_link_table.tsv+ligand_position_decision_changes.tsv", "replace P_09 ambiguous status with stable SUPPORTED", "P_09"),
    "new_cli_position_link_tamper": ("position_link_table.tsv", "replace N_15 row gate_pass false->true in submitted TSV", "position_link_table.tsv"),
    "new_cli_ambiguous_deleted": ("position_uncertainty_audit.json", "remove N_15 from submitted ambiguous_pair_ids", "position_audit"),
})


def build_counterexample_ledger(
    w2_repo: str | Path = DEFAULT_W2_REPO,
    old_evidence_dir: str | Path = OLD_EVIDENCE_DIR,
    output_dir: Path | None = None,
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    # P0: mutate copies of committed 2.5.3 evidence and invoke its real CLI.
    with tempfile.TemporaryDirectory(prefix="s254-w3-p0-") as td:
        for case_id, target, mutation, _ in OLD_CLI_CASES:
            dst = Path(td) / case_id
            shutil.copytree(old_evidence_dir, dst)
            _mutate_copy_old(case_id, dst)
            rc, err = _run_cli(OLD_SCRIPT, dst, w2_repo)
            _require(rc != 0, f"P0 counterexample {case_id} was not blocked")
            rows.append({
                "case_id": case_id, "target_scope": target,
                "verification_layer": "stage2_5_3_verify_committed_evidence_cli",
                "mutation": mutation, "expected_outcome": "FAIL_CLOSED",
                "observed_outcome": "FAIL_CLOSED", "blocked": "true",
                "error_excerpt": err[:300], "cli_exit_code": str(rc),
            })
    # P1: mutate position table rows and run the independent table verifier.
    pos = load_position_snapshot(w2_repo)
    snapshot = base.load_panel_snapshot(w2_repo)
    pa = base.verify_panels(snapshot)
    for case_id, mutation, expected_err, mutated_pos in _table_mutations(pos):
        try:
            verify_position_tables(mutated_pos, pa)
        except base.AuditError as exc:
            msg = str(exc)
            _require(expected_err in msg,
                     f"P1 counterexample {case_id} failed for unexpected reason: {msg}")
            rows.append({
                "case_id": case_id, "target_scope": EXPECTED_COUNTEREXAMPLE_CASES[case_id][0],
                "verification_layer": "position_table_recompute_in_process",
                "mutation": mutation, "expected_outcome": "FAIL_CLOSED",
                "observed_outcome": "FAIL_CLOSED", "blocked": "true",
                "error_excerpt": msg[:300], "cli_exit_code": "n/a_in_process",
            })
        else:
            raise base.AuditError(f"P1 counterexample {case_id} was not blocked")
    # New evidence CLI mutation cases are run by build_position_evidence after
    # provisional files exist; placeholder rows are added there.
    return rows


def _validate_counterexample_rows(rows: list[dict[str, str]]) -> None:
    _require(len(rows) == len(EXPECTED_COUNTEREXAMPLE_CASES),
             f"counterexample ledger must contain exactly {len(EXPECTED_COUNTEREXAMPLE_CASES)} cases")
    seen: set[str] = set()
    for row in rows:
        case_id = row.get("case_id")
        _require(case_id in EXPECTED_COUNTEREXAMPLE_CASES and case_id not in seen,
                 f"counterexample ledger unknown/duplicate case_id: {case_id!r}")
        seen.add(case_id)
        target, mutation, expected_prefix = EXPECTED_COUNTEREXAMPLE_CASES[case_id]
        _require(row.get("target_scope") == target,
                 f"counterexample ledger {case_id} target_scope altered")
        _require(row.get("mutation") == mutation,
                 f"counterexample ledger {case_id} mutation altered")
        _require(row.get("expected_outcome") == "FAIL_CLOSED"
                 and row.get("observed_outcome") == "FAIL_CLOSED"
                 and row.get("blocked") == "true",
                 f"counterexample ledger {case_id} not marked blocked")
        _require(expected_prefix in str(row.get("error_excerpt", "")),
                 f"counterexample ledger {case_id} error excerpt lacks expected cause {expected_prefix!r}")
        exit_code = row.get("cli_exit_code")
        if case_id.startswith("p1_"):
            _require(row.get("verification_layer") == "position_table_recompute_in_process"
                     and exit_code == "n/a_in_process",
                     f"counterexample ledger {case_id} layer/exit_code altered")
        elif case_id.startswith("new_cli_"):
            _require(row.get("verification_layer")
                     == "stage2_5_4_verify_committed_evidence_cli"
                     and exit_code == "1",
                     f"counterexample ledger {case_id} CLI exit code altered")
        else:
            _require(row.get("verification_layer") == "stage2_5_3_verify_committed_evidence_cli"
                     and exit_code == "1",
                     f"counterexample ledger {case_id} CLI exit code altered")
    _require(seen == set(EXPECTED_COUNTEREXAMPLE_CASES),
             "counterexample ledger case set does not match expected counterexamples")


def _assemble_evidence(
    pos: Mapping[str, Any],
    panel_audit: Mapping[str, Any],
    old_evidence: Mapping[str, Any],
    applied_audit: Mapping[str, Any],
    link_rows: list[dict[str, str]],
    counterexample_rows: list[dict[str, str]],
    *,
    link_sha: str,
    ledger_sha: str,
) -> dict[str, Any]:
    old_files = {
        name: _sha_file(OLD_EVIDENCE_DIR / name)
        for name in (
            "three_panel_control_audit.json", "three_panel_control_audit.md",
            "control_recompute_ledger_31.tsv", "panel_hashes.json",
        )
    }
    real_gate = old_evidence["approval_verification"]["real_data_gate"]
    synthetic = old_evidence["approval_verification"]["synthetic_positive_fixture"]
    return {
        "schema_id": "betelgeuze.step11_stage2_5_4.w3.position_uncertainty_audit/1.0.0",
        "stage": "step11_stage2_5_4_w3",
        "label": "Stage 2.5.4 W3 stored-evidence hardening and W2 position uncertainty linkage",
        "status": "READY_FOR_CENTRAL_REVIEW",
        "central_acceptance": "SEPARATE_NOT_ASSUMED",
        "starting_head": "f848a3ef7a2e614e6faa8c32125a94d926156c8c",
        "protocol_reference": {
            "protocol": "SEALED_R5_PROTOCOL_V2_2.md",
            "protocol_sha256": base.PROTOCOL_SHA256,
            "official_K_preserved": 101,
            "official_K_changed": False,
            "new_criterion_applied": False,
            "new_criterion_application_authorized": False,
        },
        "non_sealing_guards": {
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "STAGE2_TRAINING_AUTHORIZED": False,
            "vault_sealed": False,
            "locked_v1_exists": (REPO_ROOT / "locked_v1").exists(),
            "official_K_preserved": 101,
            "new_criterion_applied": False,
            "new_criterion_application_authorized": False,
            "sealing_allowed": False,
            "training_allowed": False,
            "inference_allowed": False,
            "docking_allowed": False,
            "official_K_change_allowed": False,
            "real_approval_issued": False,
            "claim_flags": {
                "sealing_allowed": False,
                "training_allowed": False,
                "inference_allowed": False,
                "docking_allowed": False,
                "official_K_change_allowed": False,
            },
        },
        "pinned_inputs": {
            **_position_source_meta(pos),
            "source_commits": panel_audit["source_commits"],
            "w3_stage2_5_3_evidence_dir": "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w3",
            "w3_stage2_5_3_evidence_sha256": old_files,
        },
        "position_audit": applied_audit,
        "position_link_table": {
            "path": "position_link_table.tsv",
            "columns": OUTPUT_LINK_COLUMNS,
            "rows": 31,
            "sha256": link_sha,
            "rows_data": link_rows,
        },
        "counterexample_ledger": {
            "path": "counterexample_ledger.tsv",
            "columns": COUNTEREXAMPLE_COLUMNS,
            "rows": len(counterexample_rows),
            "sha256": ledger_sha,
            "rows_data": counterexample_rows,
        },
        "cli_exit_codes": {
            "clean_verify_only": 0,
            "tampered_verify_only": 1,
            "tampered_behavior": "AuditError on stderr; no partial success",
            "verified_by": "tests/unit/test_step11_stage2_5_4_w3_audit.py",
        },
        "approval_verification": {
            "real_data_gate_status": real_gate["status"],
            "real_data_gate_approved": False,
            "real_data_gate_new_criterion_application_authorized": False,
            "actual_control_failures": ["P_02", "P_03", "N_10", "N_15"],
            "missing_central_approval": True,
            "real_approval_issued": False,
            "official_approval_file_written": False,
            "production_policy_allows_synthetic": False,
            "synthetic_positive_fixture_status": synthetic["positive_status"],
            "synthetic_positive_fixture_approved": synthetic["positive_approved"],
            "synthetic_isolated_from_real_evidence": True,
            "existing_w3_entrypoints_consistent_blocked": old_evidence["invariants"][
                "two_existing_w3_entrypoints_same_approval_state"
            ],
        },
        "blockers": [
            "ACTUAL_CONTROL_FAILURES_P_02_P_03_N_10_N_15_PRESERVED",
            "CENTRAL_APPROVAL_ABSENT_AND_NOT_ISSUED_BY_W3",
            "OFFICIAL_K_101_PRESERVED_NEW_CRITERION_NOT_APPLIED",
            "R4_1_TRAINING_AND_INDEPENDENT_EVALUATION_HELD_G4_G6_BLOCKED",
        ],
        "limitations": [
            "Stage 2.5.3/2.5.4 W3 is a pre-review verification artifact, not central admission.",
            "W2 position analysis is a post-hoc exploratory sensitivity audit of frozen controls, not independent experimental validation.",
            "The new multi-position panel is kept as a separate W2 version and is not merged into the 31-pair frozen panel.",
            "P_02 FOL is role-alternative sensitivity only; N_15 alternate overlap 0 is diagnostic only; neither overwrites official failures.",
        ],
        "reproduction_commands": [
            "python3 -B benchmarks/docking_search_v2/step11_stage2_5_4_w3_audit.py --build",
            "python3 -B benchmarks/docking_search_v2/step11_stage2_5_4_w3_audit.py --verify-only --output-dir benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w3",
            "python3 -B benchmarks/docking_search_v2/step11_stage2_5_3_w3_audit.py --verify-only --output-dir benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w3",
            "python3 -m pytest -q tests/unit/test_step11_stage2_5_4_w3_audit.py tests/unit/test_step11_stage2_5_3_w3_audit.py",
            "git -C /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2 show 96429536e5e8872785c7482566414d287478a433:benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w2/control_link_table.tsv | sha256sum",
        ],
        "outputs": {
            "position_link_table_sha256": link_sha,
            "counterexample_ledger_sha256": ledger_sha,
            "position_audit_md_sha256": "",
        },
    }


def _manifest_payload(files: Mapping[str, bytes]) -> dict[str, Any]:
    return {
        "schema_id": "betelgeuze.step11_stage2_5_4.w3.sha256_manifest/1.0.0",
        "self_excluded": True,
        "files": [
            {"name": name, "sha256": _sha(data), "bytes": len(data)}
            for name, data in sorted(files.items())
        ],
    }


def build_position_evidence(
    w2_repo: str | Path = DEFAULT_W2_REPO,
    output_dir: str | Path = DEFAULT_EVIDENCE_DIR,
    old_evidence_dir: str | Path = OLD_EVIDENCE_DIR,
) -> dict[str, Any]:
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    old_evidence = base.verify_committed_evidence(old_evidence_dir, w2_repo=w2_repo)
    snapshot = base.load_panel_snapshot(w2_repo)
    panel_audit = base.verify_panels(snapshot)
    pos = load_position_snapshot(w2_repo)
    applied = verify_position_tables(pos, panel_audit)
    link_rows = applied["position_link_rows"]
    link_bytes = _tsv_bytes(OUTPUT_LINK_COLUMNS, link_rows)
    link_sha = _sha(link_bytes)
    table_rows = build_counterexample_ledger(w2_repo, old_evidence_dir)
    _require(len(table_rows) == len(EXPECTED_COUNTEREXAMPLE_CASES) - 2,
             "unexpected number of P0/P1 counterexample rows")
    # Provisional write to generate the two new-evidence CLI mutation cases.
    provisional_ledger_bytes = _tsv_bytes(COUNTEREXAMPLE_COLUMNS, table_rows)
    provisional = _assemble_evidence(
        pos, panel_audit, old_evidence, applied, link_rows, table_rows,
        link_sha=link_sha, ledger_sha=_sha(provisional_ledger_bytes),
    )
    provisional["outputs"]["position_audit_md_sha256"] = ""
    provisional_json = _json_bytes(provisional)
    provisional_md = _render_markdown(provisional).encode("utf-8")
    provisional_manifest = _manifest_payload({
        "position_uncertainty_audit.json": provisional_json,
        "position_uncertainty_audit.md": provisional_md,
        "position_link_table.tsv": link_bytes,
        "counterexample_ledger.tsv": provisional_ledger_bytes,
    })
    (out_dir / "position_link_table.tsv").write_bytes(link_bytes)
    (out_dir / "counterexample_ledger.tsv").write_bytes(provisional_ledger_bytes)
    (out_dir / "position_uncertainty_audit.json").write_bytes(provisional_json)
    (out_dir / "position_uncertainty_audit.md").write_bytes(provisional_md)
    (out_dir / "sha256_manifest.json").write_bytes(_json_bytes(provisional_manifest))
    new_cli_rows: list[dict[str, str]] = []
    with tempfile.TemporaryDirectory(prefix="s254-w3-newcli-") as td:
        for case_id, mutation, target in (
            ("new_cli_position_link_tamper",
             "replace N_15 row gate_pass false->true in submitted TSV",
             "position_link_table.tsv"),
            ("new_cli_ambiguous_deleted",
             "remove N_15 from submitted ambiguous_pair_ids",
             "position_uncertainty_audit.json"),
        ):
            dst = Path(td) / case_id
            shutil.copytree(out_dir, dst)
            if case_id == "new_cli_position_link_tamper":
                p = dst / "position_link_table.tsv"
                lines = p.read_text(encoding="utf-8").splitlines()
                header = lines[0].split("\t")
                idx = header.index("pair_id")
                gi = header.index("gate_pass")
                for lineno in range(1, len(lines)):
                    parts = lines[lineno].split("\t")
                    if parts[idx] == "N_15":
                        parts[gi] = "true"
                        lines[lineno] = "\t".join(parts)
                p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            else:
                p = dst / "position_uncertainty_audit.json"
                j = json.loads(p.read_text(encoding="utf-8"))
                j["position_audit"]["ambiguous_pair_ids"] = ["P_09", "P_15"]
                p.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
            rc, err = _run_cli(NEW_SCRIPT, dst, w2_repo)
            _require(rc != 0, f"new-evidence CLI counterexample {case_id} was not blocked")
            new_cli_rows.append({
                "case_id": case_id, "target_scope": target,
                "verification_layer": "stage2_5_4_verify_committed_evidence_cli",
                "mutation": mutation, "expected_outcome": "FAIL_CLOSED",
                "observed_outcome": "FAIL_CLOSED", "blocked": "true",
                "error_excerpt": err[:300], "cli_exit_code": str(rc),
            })
    all_rows = table_rows + new_cli_rows
    _validate_counterexample_rows(all_rows)
    final_ledger_bytes = _tsv_bytes(COUNTEREXAMPLE_COLUMNS, all_rows)
    final = _assemble_evidence(
        pos, panel_audit, old_evidence, applied, link_rows, all_rows,
        link_sha=link_sha, ledger_sha=_sha(final_ledger_bytes),
    )
    json_bytes = _json_bytes(final)
    md_bytes = _render_markdown(final).encode("utf-8")
    final["outputs"]["position_audit_json_sha256"] = _sha(json_bytes)
    final["outputs"]["position_audit_md_sha256"] = _sha(md_bytes)
    # Rewriting final JSON after setting its own output hash would create a
    # self-referential field; the JSON hash is therefore excluded from the
    # manifest and carried in the manifest's separate receipt below.
    final["outputs"].pop("position_audit_json_sha256")
    json_bytes = _json_bytes(final)
    md_bytes = _render_markdown(final).encode("utf-8")
    final["outputs"]["position_audit_md_sha256"] = _sha(md_bytes)
    # Re-encode once more only because md hash changed after value injection;
    # md rendering does not depend on the md hash, so this is stable.
    json_bytes = _json_bytes(final)
    md_bytes = _render_markdown(final).encode("utf-8")
    _require(final["outputs"]["position_audit_md_sha256"] == _sha(md_bytes),
             "position audit markdown self-hash did not converge")
    (out_dir / "position_link_table.tsv").write_bytes(link_bytes)
    (out_dir / "counterexample_ledger.tsv").write_bytes(final_ledger_bytes)
    (out_dir / "position_uncertainty_audit.json").write_bytes(json_bytes)
    (out_dir / "position_uncertainty_audit.md").write_bytes(md_bytes)
    manifest = _manifest_payload({
        "position_uncertainty_audit.json": json_bytes,
        "position_uncertainty_audit.md": md_bytes,
        "position_link_table.tsv": link_bytes,
        "counterexample_ledger.tsv": final_ledger_bytes,
    })
    manifest_bytes = _json_bytes(manifest)
    (out_dir / "sha256_manifest.json").write_bytes(manifest_bytes)
    return final


def verify_committed_evidence(
    output_dir: str | Path = DEFAULT_EVIDENCE_DIR,
    *,
    w2_repo: str | Path = DEFAULT_W2_REPO,
    old_evidence_dir: str | Path = OLD_EVIDENCE_DIR,
) -> dict[str, Any]:
    """Recompute all Stage 2.5.4 evidence from pinned git objects; fail closed."""
    out_dir = Path(output_dir)
    names = [
        "position_uncertainty_audit.json", "position_uncertainty_audit.md",
        "position_link_table.tsv", "counterexample_ledger.tsv",
        "sha256_manifest.json",
    ]
    for name in names:
        path = out_dir / name
        _require(path.is_file(), f"committed Stage 2.5.4 evidence missing: {name}")
    evidence_bytes = (out_dir / "position_uncertainty_audit.json").read_bytes()
    _require(len(evidence_bytes) < 2 * 1024 * 1024,
             "committed Stage 2.5.4 evidence JSON exceeds 2 MiB")
    evidence = base.parse_json_bytes(evidence_bytes, "position_uncertainty_audit.json")
    _require(isinstance(evidence, dict), "Stage 2.5.4 evidence JSON must be object")
    _require(evidence.get("schema_id")
             == "betelgeuze.step11_stage2_5_4.w3.position_uncertainty_audit/1.0.0"
             and evidence.get("stage") == "step11_stage2_5_4_w3"
             and evidence.get("label")
             == "Stage 2.5.4 W3 stored-evidence hardening and W2 position uncertainty linkage"
             and evidence.get("status") == "READY_FOR_CENTRAL_REVIEW"
             and evidence.get("central_acceptance") == "SEPARATE_NOT_ASSUMED"
             and evidence.get("starting_head")
             == "f848a3ef7a2e614e6faa8c32125a94d926156c8c",
             "Stage 2.5.4 evidence header/status altered")
    required = {
        "protocol_reference", "non_sealing_guards", "pinned_inputs",
        "position_audit", "position_link_table", "counterexample_ledger",
        "cli_exit_codes", "approval_verification", "blockers", "limitations",
        "reproduction_commands", "outputs",
    }
    _require(required <= set(evidence),
             f"Stage 2.5.4 evidence missing keys: {sorted(required - set(evidence))}")
    # Recompute from raw pinned W2 git objects.
    old_evidence = base.verify_committed_evidence(old_evidence_dir, w2_repo=w2_repo)
    snapshot = base.load_panel_snapshot(w2_repo)
    panel_audit = base.verify_panels(snapshot)
    pos = load_position_snapshot(w2_repo)
    applied = verify_position_tables(pos, panel_audit)
    expected_link_bytes = _tsv_bytes(OUTPUT_LINK_COLUMNS, applied["position_link_rows"])
    expected_link_sha = _sha(expected_link_bytes)
    _require((out_dir / "position_link_table.tsv").read_bytes() == expected_link_bytes,
             "committed position_link_table.tsv altered: bytes differ from recomputed 31-row table")
    _require(evidence["position_link_table"].get("path") == "position_link_table.tsv"
             and evidence["position_link_table"].get("columns") == OUTPUT_LINK_COLUMNS
             and evidence["position_link_table"].get("rows") == 31
             and evidence["position_link_table"].get("sha256") == expected_link_sha
             and evidence["position_link_table"].get("rows_data") == applied["position_link_rows"],
             "committed position_link_table metadata/rows altered")
    _require(evidence["position_audit"] == applied,
             "committed position_audit altered: does not match recomputed W2 position audit")

    # Counterexample ledger is independently parsed and checked against the
    # required failure-closed case set and expected causes.
    ledger_cols, ledger_rows = base.parse_tsv(
        (out_dir / "counterexample_ledger.tsv").read_bytes(),
        "counterexample_ledger.tsv",
    )
    _require(ledger_cols == COUNTEREXAMPLE_COLUMNS,
             "committed counterexample_ledger columns altered")
    _validate_counterexample_rows(ledger_rows)
    clipboard_rows = [
        {c: row.get(c, "") for c in COUNTEREXAMPLE_COLUMNS}
        for row in evidence["counterexample_ledger"].get("rows_data", [])
    ]
    _require(ledger_rows == clipboard_rows,
             "committed counterexample_ledger JSON rows differ from TSV")
    _require(evidence["counterexample_ledger"].get("path") == "counterexample_ledger.tsv"
             and evidence["counterexample_ledger"].get("columns") == COUNTEREXAMPLE_COLUMNS
             and evidence["counterexample_ledger"].get("rows") == len(EXPECTED_COUNTEREXAMPLE_CASES)
             and evidence["counterexample_ledger"].get("sha256")
             == _sha((out_dir / "counterexample_ledger.tsv").read_bytes()),
             "committed counterexample_ledger metadata altered")
    _require(evidence["cli_exit_codes"] == {
        "clean_verify_only": 0,
        "tampered_verify_only": 1,
        "tampered_behavior": "AuditError on stderr; no partial success",
        "verified_by": "tests/unit/test_step11_stage2_5_4_w3_audit.py",
    }, "committed CLI exit-code declaration altered")

    expected_guards = {
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "vault_sealed": False,
        "locked_v1_exists": (REPO_ROOT / "locked_v1").exists(),
        "official_K_preserved": 101,
        "new_criterion_applied": False,
        "new_criterion_application_authorized": False,
        "sealing_allowed": False,
        "training_allowed": False,
        "inference_allowed": False,
        "docking_allowed": False,
        "official_K_change_allowed": False,
        "real_approval_issued": False,
        "claim_flags": {
            "sealing_allowed": False,
            "training_allowed": False,
            "inference_allowed": False,
            "docking_allowed": False,
            "official_K_change_allowed": False,
        },
    }
    _require(not (REPO_ROOT / "locked_v1").exists(), "locked_v1 must remain absent")
    _require(evidence["non_sealing_guards"] == expected_guards,
             "committed non-sealing guards altered: mismatch with expected non-sealing invariants")
    _require(evidence["protocol_reference"] == {
        "protocol": "SEALED_R5_PROTOCOL_V2_2.md",
        "protocol_sha256": base.PROTOCOL_SHA256,
        "official_K_preserved": 101,
        "official_K_changed": False,
        "new_criterion_applied": False,
        "new_criterion_application_authorized": False,
    }, "committed protocol reference altered")
    old_files = {
        name: _sha_file(Path(old_evidence_dir) / name)
        for name in (
            "three_panel_control_audit.json", "three_panel_control_audit.md",
            "control_recompute_ledger_31.tsv", "panel_hashes.json",
        )
    }
    _require(evidence["pinned_inputs"] == {
        **_position_source_meta(pos),
        "source_commits": panel_audit["source_commits"],
        "w3_stage2_5_3_evidence_dir": "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w3",
        "w3_stage2_5_3_evidence_sha256": old_files,
    }, "committed pinned inputs altered")
    real_gate = old_evidence["approval_verification"]["real_data_gate"]
    synthetic = old_evidence["approval_verification"]["synthetic_positive_fixture"]
    expected_approval = {
        "real_data_gate_status": real_gate["status"],
        "real_data_gate_approved": False,
        "real_data_gate_new_criterion_application_authorized": False,
        "actual_control_failures": ["P_02", "P_03", "N_10", "N_15"],
        "missing_central_approval": True,
        "real_approval_issued": False,
        "official_approval_file_written": False,
        "production_policy_allows_synthetic": False,
        "synthetic_positive_fixture_status": synthetic["positive_status"],
        "synthetic_positive_fixture_approved": synthetic["positive_approved"],
        "synthetic_isolated_from_real_evidence": True,
        "existing_w3_entrypoints_consistent_blocked": old_evidence["invariants"][
            "two_existing_w3_entrypoints_same_approval_state"
        ],
    }
    _require(evidence["approval_verification"] == expected_approval,
             "committed approval verification altered")
    _require(evidence["blockers"] == [
        "ACTUAL_CONTROL_FAILURES_P_02_P_03_N_10_N_15_PRESERVED",
        "CENTRAL_APPROVAL_ABSENT_AND_NOT_ISSUED_BY_W3",
        "OFFICIAL_K_101_PRESERVED_NEW_CRITERION_NOT_APPLIED",
        "R4_1_TRAINING_AND_INDEPENDENT_EVALUATION_HELD_G4_G6_BLOCKED",
    ], "committed blockers altered")
    _require(evidence["limitations"] == [
        "Stage 2.5.3/2.5.4 W3 is a pre-review verification artifact, not central admission.",
        "W2 position analysis is a post-hoc exploratory sensitivity audit of frozen controls, not independent experimental validation.",
        "The new multi-position panel is kept as a separate W2 version and is not merged into the 31-pair frozen panel.",
        "P_02 FOL is role-alternative sensitivity only; N_15 alternate overlap 0 is diagnostic only; neither overwrites official failures.",
    ], "committed limitations altered")
    _require(evidence["reproduction_commands"] == [
        "python3 -B benchmarks/docking_search_v2/step11_stage2_5_4_w3_audit.py --build",
        "python3 -B benchmarks/docking_search_v2/step11_stage2_5_4_w3_audit.py --verify-only --output-dir benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w3",
        "python3 -B benchmarks/docking_search_v2/step11_stage2_5_3_w3_audit.py --verify-only --output-dir benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w3",
        "python3 -m pytest -q tests/unit/test_step11_stage2_5_4_w3_audit.py tests/unit/test_step11_stage2_5_3_w3_audit.py",
        "git -C /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2 show 96429536e5e8872785c7482566414d287478a433:benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w2/control_link_table.tsv | sha256sum",
    ], "committed reproduction commands altered")
    md_path = out_dir / "position_uncertainty_audit.md"
    expected_md = _render_markdown(evidence).encode("utf-8")
    _require(md_path.read_bytes() == expected_md,
             "committed position audit markdown altered")
    outputs = evidence["outputs"]
    _require(outputs == {
        "position_link_table_sha256": expected_link_sha,
        "counterexample_ledger_sha256": _sha((out_dir / "counterexample_ledger.tsv").read_bytes()),
        "position_audit_md_sha256": _sha(expected_md),
    }, "committed outputs hashes altered")
    expected_manifest = _manifest_payload({
        "position_uncertainty_audit.json": evidence_bytes,
        "position_uncertainty_audit.md": expected_md,
        "position_link_table.tsv": expected_link_bytes,
        "counterexample_ledger.tsv": (out_dir / "counterexample_ledger.tsv").read_bytes(),
    })
    manifest_path = out_dir / "sha256_manifest.json"
    _require(manifest_path.read_bytes() == _json_bytes(expected_manifest),
             "committed sha256_manifest.json altered: file hashes do not match recomputed outputs")
    manifest = base.parse_json_bytes(manifest_path.read_bytes(), "sha256_manifest.json")
    _require(manifest.get("self_excluded") is True
             and len(manifest.get("files", [])) == 4
             and all(e.get("name") != "sha256_manifest.json"
                     for e in manifest.get("files", [])),
             "committed sha256_manifest.json self-exclusion altered")
    _require(not list(out_dir.glob("central_approval*.json")),
             "an official central approval file must not be emitted")
    return evidence


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--output-dir", default=str(DEFAULT_EVIDENCE_DIR))
    parser.add_argument("--w2-repo", default=str(DEFAULT_W2_REPO))
    parser.add_argument("--old-evidence-dir", default=str(OLD_EVIDENCE_DIR))
    args = parser.parse_args(argv)
    if args.verify_only:
        try:
            evidence = verify_committed_evidence(
                args.output_dir, w2_repo=args.w2_repo,
                old_evidence_dir=args.old_evidence_dir,
            )
        except base.AuditError as exc:
            print(f"AuditError: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({
            "status": evidence["status"],
            "schema_id": evidence["schema_id"],
            "position_counts": evidence["position_audit"]["counts"],
            "site_rule_status_counts": evidence["position_audit"]["site_rule_status_counts"],
            "ambiguous_pair_ids": evidence["position_audit"]["ambiguous_pair_ids"],
            "preserved_failure_pair_ids": evidence["position_audit"]["preserved_failure_pair_ids"],
            "real_data_gate_approved": evidence["approval_verification"]["real_data_gate_approved"],
            "counterexample_cases": evidence["counterexample_ledger"]["rows"],
            "evidence_json_sha256": _sha_file(Path(args.output_dir) / "position_uncertainty_audit.json"),
        }, indent=2, ensure_ascii=False))
        return 0
    evidence = build_position_evidence(
        w2_repo=args.w2_repo, output_dir=args.output_dir,
        old_evidence_dir=args.old_evidence_dir,
    )
    manifest_path = Path(args.output_dir) / "sha256_manifest.json"
    print(json.dumps({
        "status": evidence["status"],
        "schema_id": evidence["schema_id"],
        "position_counts": evidence["position_audit"]["counts"],
        "site_rule_status_counts": evidence["position_audit"]["site_rule_status_counts"],
        "multi_position_stable_pair_ids": evidence["position_audit"]["multi_position_stable_pair_ids"],
        "ambiguous_pair_ids": evidence["position_audit"]["ambiguous_pair_ids"],
        "preserved_failure_pair_ids": evidence["position_audit"]["preserved_failure_pair_ids"],
        "counterexample_cases": evidence["counterexample_ledger"]["rows"],
        "sha256_manifest_sha256": _sha_file(manifest_path),
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
