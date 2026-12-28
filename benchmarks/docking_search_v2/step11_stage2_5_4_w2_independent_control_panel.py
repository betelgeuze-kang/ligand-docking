#!/usr/bin/env python3
"""Stage 2.5.4 W2 P0-02 independent multi-position control panel audit.

This module evaluates the frozen pre-registered 17-pair Stage 2.5.4 panel using
the frozen Stage 2.5.3 parser/site logic and Stage 2.5 legacy evaluation
functions.  It never changes thresholds, site-selection rules, legacy evidence,
or failed-control outcomes.  Pre-registration must be committed before any
outcome evaluation; the committed pre-registration and protocol hashes are
verified on every load.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "benchmarks/docking_search_v2") not in sys.path:
    sys.path.insert(0, str(ROOT / "benchmarks/docking_search_v2"))

import step11_stage2_5_3_w2_multisite_cache_audit as s3  # noqa: E402
import step11_stage2_5_w2_pocket_audit as old  # noqa: E402

PANEL_ID = "stage2_5_4_w2_independent_multiposition_v1"
SCHEMA_ID = "betelgeuze.step11_stage2_5_4_w2_independent_panel_audit/1.0.0"
EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2"
WORK_DIR = Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5_4/w2"))
PRE_REGISTRATION_PATH = EVIDENCE_DIR / "pre_registration.json"
PROTOCOL_PATH = EVIDENCE_DIR / "SELECTION_PROTOCOL.ko.md"
PRE_REGISTRATION_SHA256 = "ca1eb9d9f43adf6c1a50a8971eb9d56ac8903fe3f9ee3de7de10bc3c09c3edf2"
PROTOCOL_SHA256 = "8a5cb22afe6d27ff75095520155796e808cdb2ad05c70a9f72166cf54fc8c102"
PRE_REGISTRATION_COMMIT = "596293125b88d5c46addaefa9190f5da27f7fdc7"
START_HEAD = "96429536e5e8872785c7482566414d287478a433"
SUBMISSION_COMMIT = "efa60c2cb9629246a4b1e3166315144e0d83d77e"
SUBMISSION_MANIFEST_SHA256 = (
    "11f42ea70d698d8a1620cdae70c0c39699707cecb1be408af271f1bd074f7826"
)

EXPECTED_PAIR_COUNT = 17
EXPECTED_UNIQUE_PDB_COUNT = 20
EXPECTED_SITE_COMBINATION_COUNT = 96
EXPECTED_GROUP_COUNTS = {
    "multi_position_positive_site_matched": 6,
    "annotation_selected_unique_site_positive": 1,
    "single_position_positive": 3,
    "ambiguous_multi_position": 2,
    "domain_matched_pocket_discordant_negative": 3,
    "nonhomolog_negative": 2,
}
EXPECTED_OLD31_PASS = 27
EXPECTED_OLD31_FAILED = {"P_02", "P_03", "N_10", "N_15"}
EXPECTED_PASS_COUNT = 13
EXPECTED_FAILED_PAIR_IDS = ["S_03", "A_01", "A_02", "N_03"]
EXPECTED_EXACT_LABEL_MATCH_COUNT = 12

CONTACT_CUTOFF_ANGSTROM = 5.0
POCKET_RADIUS_ANGSTROM = 3.0
DOMAIN_MIN_ALIGNED_RESIDUES = 50
DOMAIN_MIN_IDENTITY = 0.30

W3_POSITION_COLUMNS = [
    "panel_id",
    "pair_id",
    "pair_position_id",
    "query_site_key",
    "reference_site_key",
    "query_pdb",
    "reference_pdb",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "position_status",
    "position_primary_call",
    "position_observed_call",
    "position_reason",
    "pair_observed_call",
    "gate_pass",
    "frozen_baseline_preserved",
]
PAIR_RESULT_COLUMNS = [
    "panel_id",
    "pair_id",
    "group",
    "pair_type",
    "query_pdb",
    "reference_pdb",
    "query_chain",
    "reference_chain",
    "query_sequence_id",
    "reference_sequence_id",
    "query_sequence_length",
    "reference_sequence_length",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "query_site_count",
    "reference_site_count",
    "site_combinations_total",
    "site_combinations_evaluated",
    "selected_site_combination_count",
    "selected_site_calls",
    "expected_primary_call",
    "success_rule_id",
    "observed_primary_label",
    "observed_call",
    "observed_status",
    "gate_pass",
    "domain_hit",
    "alignment_fident",
    "alignment_alnlen",
    "alignment_qstart",
    "alignment_qend",
    "alignment_tstart",
    "alignment_tend",
    "alignment_evalue",
    "alignment_bits",
    "alignment_original_rows",
    "alignment_qualifying_rows",
    "alignment_extended_rows",
    "alignment_extended_matching_rows",
    "selected_max_query_contacts",
    "selected_max_reference_contacts",
    "selected_query_contact_residues",
    "selected_reference_contact_residues",
    "selected_pocket_overlaps",
    "selected_ca_rmsd_min",
    "unresolved_reason",
    "frozen_baseline_preserved",
]
POSITION_RESULT_COLUMNS = [
    "panel_id",
    "pair_id",
    "pair_position_id",
    "query_site_key",
    "reference_site_key",
    "query_pdb",
    "reference_pdb",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "position_status",
    "position_primary_call",
    "position_observed_call",
    "position_reason",
    "pair_observed_call",
    "gate_pass",
    "frozen_baseline_preserved",
    "site_scope",
    "selected_for_primary",
    "query_chain",
    "reference_chain",
    "query_site_annotations",
    "reference_site_annotations",
    "query_site_instance_id",
    "reference_site_instance_id",
    "query_site_altloc",
    "reference_site_altloc",
    "query_contact_count",
    "reference_contact_count",
    "query_contact_residues",
    "reference_contact_residues",
    "query_ligand_heavy_atoms",
    "reference_ligand_heavy_atoms",
    "primary_call",
    "primary_pocket_overlap",
    "legacy_call",
    "legacy_pocket_overlap",
    "n_resolved_ca_pairs",
    "ca_rmsd_angstrom",
    "domain_structurally_supported",
    "alignment_fraction_resolved",
    "fraction_ca_within_5A",
    "n_both_contact",
    "chain_pairing_ambiguous",
    "unresolved_reason",
]

GATE_RULES = {
    "multiposition_positive_support": (
        "PASS iff all physical site combinations are evaluated, at least one "
        "selected site-pair call is SUPPORTED_DOMAIN_POCKET_OVERLAP, and either "
        "all selected site-pair calls are identical SUPPORTED_DOMAIN_POCKET_OVERLAP "
        "or the pair-level status is UNKNOWN_AMBIGUOUS_LIGAND_POSITION."
    ),
    "exact_expected_call": (
        "PASS iff observed_primary_label equals expected_primary_call exactly."
    ),
}


class AuditError(RuntimeError):
    """Raised when pre-registration, inputs, completeness or manifest fail."""


# ---------------------------------------------------------------------------
# Basic JSON/TSV/hash helpers
# ---------------------------------------------------------------------------
def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def read_json(path: Path | str) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path | str, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1, sort_keys=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, p)


def write_tsv(path: Path | str, rows: Sequence[Mapping[str, Any]], fieldnames: Sequence[str]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fieldnames), delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            out: dict[str, Any] = {}
            for key in fieldnames:
                value = row.get(key, "")
                if value is None:
                    out[key] = ""
                elif isinstance(value, bool):
                    out[key] = "True" if value else "False"
                elif isinstance(value, (list, tuple, dict)):
                    out[key] = json.dumps(value, ensure_ascii=False, sort_keys=True)
                else:
                    out[key] = str(value)
            writer.writerow(out)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, p)


def read_tsv(path: Path | str) -> list[dict[str, str]]:
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def read_tsv_strict(path: Path | str, expected_columns: Sequence[str]) -> list[dict[str, str]]:
    """Read a TSV with an exact schema; reject header, column-count, and encoding errors."""
    with open(path, "r", encoding="utf-8", newline="") as handle:
        raw_rows = list(csv.reader(handle, delimiter="\t"))
    if not raw_rows:
        raise AuditError(f"empty TSV: {Path(path).name}")
    header = raw_rows[0]
    if header != list(expected_columns):
        raise AuditError(
            f"TSV schema mismatch in {Path(path).name}: header does not match required columns"
        )
    rows: list[dict[str, str]] = []
    for line_no, values in enumerate(raw_rows[1:], start=2):
        if len(values) != len(header):
            raise AuditError(
                f"TSV column-count mismatch in {Path(path).name}:{line_no}: "
                f"{len(values)} != {len(header)}"
            )
        rows.append(dict(zip(header, values)))
    return rows


def site_key_from_tuple(site_id: Any) -> str:
    if isinstance(site_id, str):
        return site_id
    if isinstance(site_id, (list, tuple)):
        return "|".join("" if x is None else str(x) for x in site_id)
    return str(site_id)


def path_label(path: Path | str) -> str:
    p = Path(path)
    try:
        return p.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return p.resolve().as_posix()


# ---------------------------------------------------------------------------
# Frozen pre-registration and baseline validation
# ---------------------------------------------------------------------------
def load_pre_registration(path: Path | str = PRE_REGISTRATION_PATH) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise AuditError(f"missing pre-registration: {p}")
    actual_sha = sha256_file(p)
    if path.resolve() == PRE_REGISTRATION_PATH.resolve() and actual_sha != PRE_REGISTRATION_SHA256:
        raise AuditError(
            f"pre-registration SHA mismatch: {actual_sha} != {PRE_REGISTRATION_SHA256}"
        )
    data = read_json(p)
    if data.get("schema_id") != "betelgeuze.step11_stage2_5_4_w2_independent_panel_preregistration/1.0.0":
        raise AuditError(f"unexpected pre-registration schema: {data.get('schema_id')}")
    if data.get("preregistration_status") != "FROZEN_BEFORE_EVALUATION":
        raise AuditError("pre-registration status is not FROZEN_BEFORE_EVALUATION")
    if data.get("panel_id") != PANEL_ID:
        raise AuditError(f"unexpected panel_id: {data.get('panel_id')}")
    verify_pre_registration(data)
    return data


def verify_pre_registration(data: Mapping[str, Any]) -> None:
    roster = data.get("panel_roster")
    if not isinstance(roster, list) or len(roster) != EXPECTED_PAIR_COUNT:
        raise AuditError(f"pre-registration must have {EXPECTED_PAIR_COUNT} pairs")
    pair_ids = [r.get("pair_id") for r in roster]
    if len(set(pair_ids)) != len(pair_ids):
        raise AuditError("duplicate pair_id in pre-registration")
    if len(roster) != len({(r["query_pdb"], r["reference_pdb"], r["query_target_ligand_ccd"], r["reference_target_ligand_ccd"]) for r in roster}):
        raise AuditError("duplicate query/reference/CCD pair in pre-registration")
    pdbs = {r["query_pdb"] for r in roster} | {r["reference_pdb"] for r in roster}
    if len(pdbs) != EXPECTED_UNIQUE_PDB_COUNT:
        raise AuditError(f"expected {EXPECTED_UNIQUE_PDB_COUNT} unique PDBs, got {len(pdbs)}")
    groups: dict[str, int] = defaultdict(int)
    combos = 0
    for r in roster:
        groups[r["group"]] += 1
        combos += int(r["query_site_count"]) * int(r["reference_site_count"])
        if r["expected_primary_call"] not in {
            "SUPPORTED_DOMAIN_POCKET_OVERLAP",
            "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
            "NO_DOMAIN_HIT",
            "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        }:
            raise AuditError(f"invalid expected_primary_call for {r['pair_id']}")
        if r["success_rule_id"] not in GATE_RULES:
            raise AuditError(f"unknown success_rule_id for {r['pair_id']}")
    if dict(groups) != EXPECTED_GROUP_COUNTS:
        raise AuditError(f"group counts mismatch: {dict(groups)}")
    if combos != EXPECTED_SITE_COMBINATION_COUNT:
        raise AuditError(f"expected {EXPECTED_SITE_COMBINATION_COUNT} site combinations, got {combos}")
    counts = data.get("counts", {})
    if counts.get("pairs") != EXPECTED_PAIR_COUNT or counts.get("unique_pdbs") != EXPECTED_UNIQUE_PDB_COUNT:
        raise AuditError("pre-registration counts block mismatch")
    indep = data.get("independence_audit", {})
    for key in (
        "old31_pdb_overlap",
        "domain_review_97_pdb_overlap",
        "strict277_pdb_overlap",
        "all573_pdb_overlap",
        "prior_alt_pdb_overlap",
        "prior_local_cif_pdb_overlap",
    ):
        if indep.get(key) != []:
            raise AuditError(f"pre-registration PDB overlap is not empty: {key}={indep.get(key)}")
    if indep.get("old31_pair_count") != 31:
        raise AuditError("pre-registration old31 pair denominator is not 31")
    # Residual anchor check for standalone test construction without full audit.
    if "frozen_inputs" in data:
        verify_frozen_inputs(data["frozen_inputs"])


def verify_frozen_inputs(entries: Iterable[Mapping[str, Any]]) -> None:
    for entry in entries:
        raw_path = str(entry["path"])
        p = Path(raw_path)
        if not p.is_absolute():
            p = ROOT / p
        if not p.exists():
            raise AuditError(f"frozen input missing: {raw_path}")
        actual = sha256_file(p)
        if actual != entry["sha256"]:
            raise AuditError(f"frozen input SHA mismatch: {raw_path}")
        if "bytes" in entry and p.stat().st_size != int(entry["bytes"]):
            raise AuditError(f"frozen input size mismatch: {raw_path}")


def verify_old_baseline_preserved(data: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Verify legacy 31-pair decisions and denominators remain 27/31 with known failures."""
    old13 = read_tsv(ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv")
    new9 = read_tsv(ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv")
    fresh9 = read_tsv(ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv")
    rows = [(r, "old13") for r in old13] + [(r, "new9") for r in new9] + [(r, "fresh9") for r in fresh9]
    if len(rows) != 31:
        raise AuditError(f"legacy control denominator changed: {len(rows)} != 31")
    failed = set()
    passed = 0
    for row, panel in rows:
        value = str(row.get("gate_pass", "")).strip().lower()
        ok = value in {"true", "1", "yes"}
        pair_id = row.get("pair_id", "")
        if ok:
            passed += 1
        else:
            failed.add(pair_id)
    if passed != EXPECTED_OLD31_PASS or failed != EXPECTED_OLD31_FAILED:
        raise AuditError(
            f"legacy control decisions changed: pass={passed}, failed={sorted(failed)}"
        )
    out = {
        "legacy_panel_count": 31,
        "legacy_pass_count": passed,
        "legacy_fail_count": len(failed),
        "legacy_failed_pair_ids": sorted(failed),
        "old13_count": len(old13),
        "new9_count": len(new9),
        "fresh9_count": len(fresh9),
        "preserved": True,
    }
    if data is not None:
        for entry in data.get("frozen_inputs", []):
            if entry.get("role", "").startswith("frozen_old") or "controls" in entry.get("role", ""):
                verify_frozen_inputs([entry])
    return out


# ---------------------------------------------------------------------------
# Pair alignment and evaluation
# ---------------------------------------------------------------------------
def verify_pinned_mmseqs() -> dict[str, Any]:
    binary = old.MMSEQS_BIN
    if not binary.exists():
        raise AuditError(f"pinned MMseqs2 binary missing: {binary}")
    actual = sha256_file(binary)
    if actual != old.MMSEQS_SHA:
        raise AuditError(f"pinned MMseqs2 SHA mismatch: {actual} != {old.MMSEQS_SHA}")
    return {"path": str(binary), "sha256": actual, "threads": old.MMSEQS_THREADS}


def run_pair_alignment(
    query_sequence: str,
    reference_sequence: str,
    pair_id: str,
    work_dir: Path | str,
    *,
    query_header: str | None = None,
    reference_header: str | None = None,
) -> dict[str, Any]:
    """Run frozen MMseqs2 original+extended alignment generation for one pair."""
    mmseqs = verify_pinned_mmseqs()
    pair_dir = Path(work_dir) / "alignments" / pair_id
    pair_dir.mkdir(parents=True, exist_ok=True)
    q_header = query_header or f"stage254_query_{pair_id}"
    r_header = reference_header or f"stage254_target_{pair_id}"
    q_fasta = pair_dir / "query.fasta"
    r_fasta = pair_dir / "reference.fasta"
    old.write_fasta_map(q_fasta, {q_header: query_sequence})
    old.write_fasta_map(r_fasta, {r_header: reference_sequence})
    original_result = old.run_mmseqs_easy_search(
        q_fasta,
        r_fasta,
        pair_dir / "original.tsv",
        pair_dir / "tmp_original",
        old.MMSEQS_ORIGINAL_FIELDS,
        log_path=pair_dir / "original.log",
    )
    original_rows = original_result["rows"]
    qualifying = [
        row
        for row in original_rows
        if float(row["fident"]) >= DOMAIN_MIN_IDENTITY
        and int(float(row["alnlen"])) >= DOMAIN_MIN_ALIGNED_RESIDUES
    ]
    qualifying.sort(key=old.mmseqs_row_sort_key, reverse=True)
    chosen = qualifying[0] if qualifying else None
    extended_chosen = None
    extended_rows: list[dict[str, Any]] = []
    matching_extended: list[dict[str, Any]] = []
    if chosen is not None:
        extended_result = old.run_mmseqs_easy_search(
            q_fasta,
            r_fasta,
            pair_dir / "extended.tsv",
            pair_dir / "tmp_extended",
            old.MMSEQS_EXTENDED_FIELDS,
            log_path=pair_dir / "extended.log",
        )
        extended_rows = extended_result["rows"]
        for row in extended_rows:
            ok, _ = old.validate_rerun_against_frozen(chosen, row)
            if ok:
                matching_extended.append(row)
        matching_extended.sort(key=old.mmseqs_row_sort_key, reverse=True)
        extended_chosen = matching_extended[0] if matching_extended else None
    alignment = {
        "chosen_original": chosen,
        "chosen_extended": extended_chosen,
        "has_domain_hit": chosen is not None,
    }
    return {
        "alignment": alignment,
        "pair_dir": str(pair_dir),
        "mmseqs": mmseqs,
        "original_rows": len(original_rows),
        "qualifying_rows": len(qualifying),
        "extended_rows": len(extended_rows),
        "extended_matching_rows": len(matching_extended),
        "original_tsv_sha256": sha256_file(pair_dir / "original.tsv"),
        "extended_tsv_sha256": (
            sha256_file(pair_dir / "extended.tsv") if (pair_dir / "extended.tsv").exists() else None
        ),
    }


def observed_primary_label(current_status: str, current_call: str) -> str:
    """Pair-level primary label used by the frozen pre-registration.

    UNKNOWN site/selection statuses are preserved verbatim; otherwise the frozen
    domain call is the observed label.  Both raw fields are also retained in
    every result row.
    """
    if current_status.startswith("UNKNOWN"):
        return current_status
    return current_call


def compute_pair_gate(
    *,
    pair_id: str,
    expected_primary_call: str,
    success_rule_id: str,
    observed_primary_label_value: str,
    current_status: str,
    current_call: str,
    selected_calls: Sequence[str],
    candidates: Sequence[Mapping[str, Any]],
    expected_site_combinations: int,
) -> dict[str, Any]:
    """Pure pair-level success-rule computation (no thresholds/site reselection)."""
    unique_calls = sorted({str(c) for c in selected_calls})
    if success_rule_id == "exact_expected_call":
        gate_pass = observed_primary_label_value == expected_primary_call
        return {
            "gate_pass": bool(gate_pass),
            "gate_rule": GATE_RULES[success_rule_id],
            "selected_calls_distinct": unique_calls,
            "selected_calls_uniform": len(unique_calls) == 1 and bool(selected_calls),
            "all_expected_site_combinations_present": len(candidates) == expected_site_combinations,
        }
    if success_rule_id != "multiposition_positive_support":
        raise AuditError(f"unknown success_rule_id for {pair_id}: {success_rule_id}")
    all_present = len(candidates) == expected_site_combinations
    has_supported = "SUPPORTED_DOMAIN_POCKET_OVERLAP" in set(selected_calls)
    uniform = len(unique_calls) == 1 and bool(selected_calls)
    if not all_present or not selected_calls:
        gate_pass = False
    elif uniform:
        gate_pass = unique_calls == ["SUPPORTED_DOMAIN_POCKET_OVERLAP"]
    else:
        gate_pass = (
            current_status == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
            and has_supported
        )
    return {
        "gate_pass": bool(gate_pass),
        "gate_rule": GATE_RULES[success_rule_id],
        "selected_calls_distinct": unique_calls,
        "selected_calls_uniform": uniform,
        "all_expected_site_combinations_present": all_present,
    }


def validate_pair_row(row: Mapping[str, Any], pre_row: Mapping[str, Any]) -> None:
    for key in ("pair_id", "panel_id", "query_pdb", "reference_pdb"):
        if row.get(key) != pre_row.get(key):
            raise AuditError(f"pair row mismatch for {key}: {row.get(key)} != {pre_row.get(key)}")
    if int(row.get("query_site_count", 0)) != int(pre_row["query_site_count"]):
        raise AuditError(f"query_site_count mismatch for {row.get('pair_id')}")
    if int(row.get("reference_site_count", 0)) != int(pre_row["reference_site_count"]):
        raise AuditError(f"reference_site_count mismatch for {row.get('pair_id')}")
    if row.get("expected_primary_call") != pre_row.get("expected_primary_call"):
        raise AuditError(f"expected call mismatch for {row.get('pair_id')}")


def evaluate_pre_registered_pair(
    pre_reg: Mapping[str, Any],
    pre_row: Mapping[str, Any],
    work_dir: Path | str = WORK_DIR,
    *,
    mmseqs_alignment: Mapping[str, Any] | None = None,
    candidate_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Evaluate one pre-registered pair, returning pair row and all position rows."""
    pair_id = pre_row["pair_id"]
    qpdb = pre_row["query_pdb"]
    rpdb = pre_row["reference_pdb"]
    qccd = pre_row["query_target_ligand_ccd"]
    rccd = pre_row["reference_target_ligand_ccd"]
    cif_dir = Path(candidate_dir) if candidate_dir is not None else Path(work_dir) / "candidate_cif"
    q_path = cif_dir / f"{qpdb}.cif.gz"
    r_path = cif_dir / f"{rpdb}.cif.gz"
    cif_info = pre_reg.get("candidate_cif_files", {})
    for pdb, p in ((qpdb, q_path), (rpdb, r_path)):
        if not p.exists():
            raise AuditError(f"candidate CIF missing: {p}")
        expected_sha = cif_info.get(pdb, {}).get("sha256")
        if expected_sha and sha256_file(p) != expected_sha:
            raise AuditError(f"candidate CIF SHA mismatch for {pdb}: {p}")
    qseq = pre_reg["panel_sequences"][qpdb]["sequence"]
    rseq = pre_reg["panel_sequences"][rpdb]["sequence"]
    if mmseqs_alignment is None:
        alignment_bundle = run_pair_alignment(
            qseq,
            rseq,
            pair_id,
            work_dir,
            query_header=pre_row["query_sequence_id"],
            reference_header=pre_row["reference_sequence_id"],
        )
    else:
        alignment_bundle = dict(mmseqs_alignment)
    alignment = alignment_bundle["alignment"]
    pair_input = {
        "pair_id": pair_id,
        "panel_id": pre_reg["panel_id"],
        "group": pre_row["group"],
        "query_pdb": qpdb,
        "reference_pdb": rpdb,
        "expected_call": pre_row["expected_primary_call"],
        "observed_call": "PENDING_PRE_EVALUATION",
        "query_target_ccd": qccd,
        "reference_target_ccd": rccd,
    }
    q_structure = old.parse_structure(q_path)
    r_structure = old.parse_structure(r_path)
    q_instances, _ = s3.parse_raw_cif_instances(q_path, qpdb, target_ccds={qccd})
    r_instances, _ = s3.parse_raw_cif_instances(r_path, rpdb, target_ccds={rccd})
    s3.annotate_duplicates(q_instances)
    s3.annotate_duplicates(r_instances)
    raw_result = s3._alignment_pair_evaluation(
        old,
        pair=pair_input,
        q_structure=q_structure,
        r_structure=r_structure,
        q_instances=q_instances,
        r_instances=r_instances,
        alignment=alignment,
    )
    candidates = raw_result.get("candidates", [])
    expected_combos = int(pre_row["query_site_count"]) * int(pre_row["reference_site_count"])
    selected = [c for c in candidates if c.get("selected_for_primary")]
    selected_calls = [str(c.get("primary_call")) for c in selected]
    current_status = str(raw_result.get("current_status"))
    current_call = str(raw_result.get("current_call"))
    observed_label = observed_primary_label(current_status, current_call)
    gate = compute_pair_gate(
        pair_id=pair_id,
        expected_primary_call=pre_row["expected_primary_call"],
        success_rule_id=pre_row["success_rule_id"],
        observed_primary_label_value=observed_label,
        current_status=current_status,
        current_call=current_call,
        selected_calls=selected_calls,
        candidates=candidates,
        expected_site_combinations=expected_combos,
    )
    # Alignment details: original chosen row summary (no row means no domain hit).
    chosen_original = alignment.get("chosen_original") or {}
    original_summ = {
        "fident": chosen_original.get("fident"),
        "alnlen": chosen_original.get("alnlen"),
        "qstart": chosen_original.get("qstart"),
        "qend": chosen_original.get("qend"),
        "tstart": chosen_original.get("tstart"),
        "tend": chosen_original.get("tend"),
        "evalue": chosen_original.get("evalue"),
        "bits": chosen_original.get("bits"),
    }
    # Selected-combo reporting summaries (all selected combos, not a post-hoc choice).
    selected_contact_q = sorted(
        {str(c.get("query_contact_residues") or "") for c in selected if c.get("query_contact_residues")}
    )
    selected_contact_r = sorted(
        {str(c.get("reference_contact_residues") or "") for c in selected if c.get("reference_contact_residues")}
    )
    selected_overlaps = [
        c.get("primary_pocket_overlap")
        for c in selected
        if c.get("primary_pocket_overlap") is not None
    ]
    selected_rmsds = [
        float(c["ca_rmsd_angstrom"])
        for c in selected
        if c.get("ca_rmsd_angstrom") is not None
    ]
    pair_row: dict[str, Any] = {
        "panel_id": pre_reg["panel_id"],
        "pair_id": pair_id,
        "group": pre_row["group"],
        "pair_type": pre_row["pair_type"],
        "query_pdb": qpdb,
        "reference_pdb": rpdb,
        "query_chain": pre_row["query_chain"],
        "reference_chain": pre_row["reference_chain"],
        "query_sequence_id": pre_row["query_sequence_id"],
        "reference_sequence_id": pre_row["reference_sequence_id"],
        "query_sequence_length": pre_row["query_sequence_length"],
        "reference_sequence_length": pre_row["reference_sequence_length"],
        "query_target_ligand_ccd": qccd,
        "reference_target_ligand_ccd": rccd,
        "query_site_count": pre_row["query_site_count"],
        "reference_site_count": pre_row["reference_site_count"],
        "site_combinations_total": expected_combos,
        "site_combinations_evaluated": len(candidates),
        "selected_site_combination_count": len(selected),
        "selected_site_calls": selected_calls,
        "expected_primary_call": pre_row["expected_primary_call"],
        "success_rule_id": pre_row["success_rule_id"],
        "observed_primary_label": observed_label,
        "observed_call": current_call,
        "observed_status": current_status,
        "gate_pass": gate["gate_pass"],
        "domain_hit": bool(alignment.get("has_domain_hit")),
        "alignment_fident": original_summ["fident"],
        "alignment_alnlen": original_summ["alnlen"],
        "alignment_qstart": original_summ["qstart"],
        "alignment_qend": original_summ["qend"],
        "alignment_tstart": original_summ["tstart"],
        "alignment_tend": original_summ["tend"],
        "alignment_evalue": original_summ["evalue"],
        "alignment_bits": original_summ["bits"],
        "alignment_original_rows": alignment_bundle.get("original_rows", 0),
        "alignment_qualifying_rows": alignment_bundle.get("qualifying_rows", 0),
        "alignment_extended_rows": alignment_bundle.get("extended_rows", 0),
        "alignment_extended_matching_rows": alignment_bundle.get("extended_matching_rows", 0),
        "selected_max_query_contacts": max(
            (int(c.get("query_contact_count") or 0) for c in selected), default=0
        ),
        "selected_max_reference_contacts": max(
            (int(c.get("reference_contact_count") or 0) for c in selected), default=0
        ),
        "selected_query_contact_residues": " || ".join(selected_contact_q),
        "selected_reference_contact_residues": " || ".join(selected_contact_r),
        "selected_pocket_overlaps": selected_overlaps,
        "selected_ca_rmsd_min": min(selected_rmsds) if selected_rmsds else None,
        "unresolved_reason": raw_result.get("unresolved_reason"),
        "frozen_baseline_preserved": True,
        "site_scope": raw_result.get("site_scope"),
    }
    validate_pair_row(pair_row, pre_row)
    # Position rows, including explicit placeholders if a side had a fatal status.
    q_site_keys = list(pre_row.get("query_site_keys", []))
    r_site_keys = list(pre_row.get("reference_site_keys", []))
    q_index = {k: i + 1 for i, k in enumerate(q_site_keys)}
    r_index = {k: i + 1 for i, k in enumerate(r_site_keys)}
    candidate_by_key: dict[tuple[str, str], Mapping[str, Any]] = {}
    for cand in candidates:
        qk = site_key_from_tuple(cand.get("query_site_id"))
        rk = site_key_from_tuple(cand.get("reference_site_id"))
        key = (qk, rk)
        if key in candidate_by_key:
            raise AuditError(f"duplicate position candidate for {pair_id}: {key}")
        candidate_by_key[key] = cand
    position_rows: list[dict[str, Any]] = []
    for qk in q_site_keys:
        for rk in r_site_keys:
            cand = candidate_by_key.get((qk, rk))
            q_idx = q_index.get(qk, 0)
            r_idx = r_index.get(rk, 0)
            pos_id = f"{pair_id}:Q{q_idx}xR{r_idx}"
            if cand is None:
                cr = {
                    "primary_call": current_call,
                    "unresolved_reason": raw_result.get("unresolved_reason") or current_status,
                    "selected_for_primary": False,
                    "site_scope": "missing_combination_placeholder",
                }
                pos_status = current_status if current_status.startswith("UNKNOWN") else "UNRESOLVED_DATA"
                pos_reason = raw_result.get("unresolved_reason") or current_status
            else:
                cr = cand
                pcall = str(cand.get("primary_call"))
                if pcall.startswith("UNKNOWN"):
                    pos_status = pcall
                    pos_reason = str(cand.get("unresolved_reason") or pcall)
                elif pcall == "UNRESOLVED_DATA":
                    pos_status = (
                        current_status if current_status.startswith("UNKNOWN") else "UNRESOLVED_DATA"
                    )
                    pos_reason = str(cand.get("unresolved_reason") or current_status)
                else:
                    pos_status = "OK_EVALUATED"
                    pos_reason = str(cand.get("unresolved_reason") or "evaluated")
            row: dict[str, Any] = {
                "panel_id": pre_reg["panel_id"],
                "pair_id": pair_id,
                "pair_position_id": pos_id,
                "query_site_key": qk,
                "reference_site_key": rk,
                "query_pdb": qpdb,
                "reference_pdb": rpdb,
                "query_target_ligand_ccd": qccd,
                "reference_target_ligand_ccd": rccd,
                "position_status": pos_status,
                "position_primary_call": cr.get("primary_call"),
                "position_observed_call": cr.get("primary_call"),
                "position_reason": pos_reason,
                "pair_observed_call": current_call,
                "gate_pass": gate["gate_pass"],
                "frozen_baseline_preserved": True,
                "site_scope": cr.get("site_scope"),
                "selected_for_primary": bool(cr.get("selected_for_primary")),
                "query_chain": cr.get("query_chain"),
                "reference_chain": cr.get("reference_chain"),
                "query_site_annotations": cr.get("query_site_annotations", ""),
                "reference_site_annotations": cr.get("reference_site_annotations", ""),
                "query_site_instance_id": cr.get("query_site_instance_id"),
                "reference_site_instance_id": cr.get("reference_site_instance_id"),
                "query_site_altloc": cr.get("query_site_altloc"),
                "reference_site_altloc": cr.get("reference_site_altloc"),
                "query_contact_count": cr.get("query_contact_count"),
                "reference_contact_count": cr.get("reference_contact_count"),
                "query_contact_residues": cr.get("query_contact_residues"),
                "reference_contact_residues": cr.get("reference_contact_residues"),
                "query_ligand_heavy_atoms": cr.get("query_ligand_heavy_atoms"),
                "reference_ligand_heavy_atoms": cr.get("reference_ligand_heavy_atoms"),
                "primary_call": cr.get("primary_call"),
                "primary_pocket_overlap": cr.get("primary_pocket_overlap"),
                "legacy_call": cr.get("legacy_call"),
                "legacy_pocket_overlap": cr.get("legacy_pocket_overlap"),
                "n_resolved_ca_pairs": cr.get("n_resolved_ca_pairs"),
                "ca_rmsd_angstrom": cr.get("ca_rmsd_angstrom"),
                "domain_structurally_supported": cr.get("domain_structurally_supported"),
                "alignment_fraction_resolved": cr.get("alignment_fraction_resolved"),
                "fraction_ca_within_5A": cr.get("fraction_ca_within_5A"),
                "n_both_contact": cr.get("n_both_contact"),
                "chain_pairing_ambiguous": cr.get("chain_pairing_ambiguous"),
                "unresolved_reason": cr.get("unresolved_reason"),
            }
            position_rows.append(row)
    if len(position_rows) != expected_combos:
        raise AuditError(
            f"position completeness failure for {pair_id}: {len(position_rows)} != {expected_combos}"
        )
    return {
        "pair_row": pair_row,
        "position_rows": position_rows,
        "gate": gate,
        "alignment_bundle": alignment_bundle,
        "raw_status": current_status,
        "raw_call": current_call,
        "raw_result_counts": {
            "candidates": len(candidates),
            "selected": len(selected),
            "distinct_selected_calls": sorted(set(selected_calls)),
        },
    }


# ---------------------------------------------------------------------------
# Completeness, independence table, manifest
# ---------------------------------------------------------------------------
def verify_pair_and_position_completeness(
    pre_reg: Mapping[str, Any],
    pair_rows: Sequence[Mapping[str, Any]],
    position_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    pre_by_pair = {r["pair_id"]: r for r in pre_reg["panel_roster"]}
    pair_by_id: dict[str, Mapping[str, Any]] = {}
    for row in pair_rows:
        pid = row.get("pair_id")
        if pid in pair_by_id:
            raise AuditError(f"duplicate pair result: {pid}")
        if pid not in pre_by_pair:
            raise AuditError(f"unexpected pair result: {pid}")
        pair_by_id[pid] = row
    missing_pairs = sorted(set(pre_by_pair) - set(pair_by_id))
    if missing_pairs:
        raise AuditError(f"missing pair results: {missing_pairs}")
    pos_keys: set[tuple[str, str, str]] = set()
    pos_by_pair: dict[str, int] = defaultdict(int)
    for row in position_rows:
        key = (row["panel_id"], row["pair_id"], row["pair_position_id"])
        if key in pos_keys:
            raise AuditError(f"duplicate position row: {key}")
        pos_keys.add(key)
        if row["pair_id"] not in pre_by_pair:
            raise AuditError(f"position row for unknown pair: {row['pair_id']}")
        qk = row.get("query_site_key")
        rk = row.get("reference_site_key")
        if not qk or not rk:
            raise AuditError(f"position row missing site key: {key}")
        pos_by_pair[row["pair_id"]] += 1
    for pid, pre_row in pre_by_pair.items():
        expected = int(pre_row["query_site_count"]) * int(pre_row["reference_site_count"])
        got = pos_by_pair.get(pid, 0)
        if got != expected:
            raise AuditError(f"position count mismatch for {pid}: {got} != {expected}")
        if int(pair_by_id[pid].get("site_combinations_evaluated", -1)) != expected:
            raise AuditError(f"pair site_combinations_evaluated mismatch for {pid}")
    return {
        "pair_count": len(pair_rows),
        "position_count": len(position_rows),
        "expected_pair_count": EXPECTED_PAIR_COUNT,
        "expected_position_count": EXPECTED_SITE_COMBINATION_COUNT,
        "all_pairs_present": True,
        "all_positions_present": True,
    }


def build_independence_rows(pre_reg: Mapping[str, Any]) -> list[dict[str, Any]]:
    indep = pre_reg["independence_audit"]
    seq_overlap = pre_reg["sequence_overlap_audit"]
    lit = pre_reg["literature_overlap_audit"]
    roster = pre_reg["panel_roster"]
    roles: dict[str, set[str]] = defaultdict(set)
    pairs_by_pdb: dict[str, set[str]] = defaultdict(set)
    for row in roster:
        roles[row["query_pdb"]].add("query")
        roles[row["reference_pdb"]].add("reference")
        pairs_by_pdb[row["query_pdb"]].add(row["pair_id"])
        pairs_by_pdb[row["reference_pdb"]].add(row["pair_id"])
    rows: list[dict[str, Any]] = []
    for pdb in sorted(roles):
        so = seq_overlap[pdb]
        md = lit[pdb]
        rows.append(
            {
                "panel_id": pre_reg["panel_id"],
                "pdb_id": pdb,
                "roles": sorted(roles[pdb]),
                "pair_ids": sorted(pairs_by_pdb[pdb]),
                "cif_path": pre_reg["candidate_cif_files"][pdb]["path"],
                "cif_sha256": pre_reg["candidate_cif_files"][pdb]["sha256"],
                "cif_bytes": pre_reg["candidate_cif_files"][pdb]["bytes"],
                "sequence_id": so["chain_id"],
                "sequence_length": so["length"],
                "sequence_sha256": so["sha256_text"],
                "prior_reference_fasta_exact_match": bool(so["prior_reference_fasta_exact_matches"]),
                "prior_alt_query_hash_exact_match": bool(so["prior_alt_query_hash_exact_match"]),
                "prior_alt_reference_hash_exact_match": bool(so["prior_alt_reference_hash_exact_match"]),
                "old31_control_exact_match_count": int(so["old31_control_exact_match_count"]),
                "old31_control_exact_matches": [
                    f"{p}:{c}:{n}" for p, c, n in so["old31_control_exact_matches"]
                ],
                "old31_pdb_overlap": pdb in set(indep["old31_pdb_overlap"]),
                "domain_review_97_pdb_overlap": pdb in set(indep["domain_review_97_pdb_overlap"]),
                "strict277_pdb_overlap": pdb in set(indep["strict277_pdb_overlap"]),
                "all573_pdb_overlap": pdb in set(indep["all573_pdb_overlap"]),
                "prior_alt_pdb_overlap": pdb in set(indep["prior_alt_pdb_overlap"]),
                "prior_local_cif_pdb_overlap": pdb in set(indep["prior_local_cif_pdb_overlap"]),
                "pubmed_id": md.get("pubmed_id"),
                "citation_year": md.get("citation_year"),
                "title": md.get("title"),
                "citation_title": md.get("citation_title"),
            }
        )
    return rows


def build_ledger_rows(pre_reg: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Flatten the frozen per-PDB/CCD physical site inventory into ledger rows."""
    inventory = pre_reg.get("site_inventory", {})
    roster = pre_reg["panel_roster"]
    pdb_roles: dict[str, set[str]] = defaultdict(set)
    pdb_pairs: dict[str, set[str]] = defaultdict(set)
    pdb_target_ccds: dict[str, set[str]] = defaultdict(set)
    for row in roster:
        qpdb = row["query_pdb"]
        rpdb = row["reference_pdb"]
        pdb_roles[qpdb].add("query")
        pdb_roles[rpdb].add("reference")
        pdb_pairs[qpdb].add(row["pair_id"])
        pdb_pairs[rpdb].add(row["pair_id"])
        pdb_target_ccds[qpdb].add(row["query_target_ligand_ccd"])
        pdb_target_ccds[rpdb].add(row["reference_target_ligand_ccd"])
    rows: list[dict[str, Any]] = []
    for pdb in sorted(inventory):
        for ccd in sorted(inventory[pdb]):
            for site in inventory[pdb][ccd]:
                rows.append(
                    {
                        "panel_id": pre_reg["panel_id"],
                        "pdb_id": pdb,
                        "target_ccd": ccd,
                        "site_key": site["site_key"],
                        "site_id_tuple": site["site_id_tuple"],
                        "model_index": site["model_index"],
                        "auth_asym_id": site["auth_asym_id"],
                        "label_asym_id": site["label_asym_id"],
                        "ccd": site["ccd"],
                        "auth_seq_id": site["auth_seq_id"],
                        "ins_code": site["ins_code"],
                        "altloc_set": site["altloc_set"],
                        "primary_altloc": site["primary_altloc"],
                        "occupancy_min": site["occupancy_min"],
                        "occupancy_max": site["occupancy_max"],
                        "heavy_atom_count": site["heavy_atom_count"],
                        "primary_heavy_atom_count": site["primary_heavy_atom_count"],
                        "has_carbon": site["has_carbon"],
                        "structural_annotation_site_ids": site["annotation_site_ids"],
                        "structural_annotation_details": site["annotation_details"],
                        "duplicate_flags": site["duplicate_flags"],
                        "physical_site_flags": site["physical_site_flags"],
                        "member_keys": site["member_keys"],
                        "pdb_roles": sorted(pdb_roles.get(pdb, set())),
                        "panel_pair_ids": sorted(pdb_pairs.get(pdb, set())),
                        "panel_target_ccd_for_pdb": ccd in pdb_target_ccds.get(pdb, set()),
                    }
                )
    return rows


def build_sha256_manifest(evidence_dir: Path | str) -> dict[str, Any]:
    ev = Path(evidence_dir)
    entries = []
    for p in sorted(ev.iterdir()):
        if not p.is_file() or p.name == "sha256_manifest.json" or p.name.endswith(".tmp"):
            continue
        entries.append(
            {
                "path": p.name,
                "sha256": sha256_file(p),
                "bytes": p.stat().st_size,
            }
        )
    return {
        "schema_id": "betelgeuze.step11_stage2_5_4_w2_sha256_manifest/1.0.0",
        "panel_id": PANEL_ID,
        "generated_at_utc": utc_now(),
        "files": entries,
        "file_count": len(entries),
        "total_bytes": sum(int(e["bytes"]) for e in entries),
    }


def verify_sha256_manifest(evidence_dir: Path | str) -> dict[str, Any]:
    ev = Path(evidence_dir)
    manifest_path = ev / "sha256_manifest.json"
    if not manifest_path.exists():
        raise AuditError(f"missing manifest: {manifest_path}")
    manifest = read_json(manifest_path)
    listed = {e["path"]: e for e in manifest.get("files", [])}
    actual_files = {
        p.name
        for p in ev.iterdir()
        if p.is_file() and p.name != "sha256_manifest.json" and not p.name.endswith(".tmp")
    }
    missing = sorted(set(listed) - actual_files)
    extra = sorted(actual_files - set(listed))
    if missing:
        raise AuditError(f"manifest missing files on disk: {missing}")
    if extra:
        raise AuditError(f"unlisted evidence files present: {extra}")
    for name, entry in sorted(listed.items()):
        p = ev / name
        actual_sha = sha256_file(p)
        if actual_sha != entry["sha256"]:
            raise AuditError(f"manifest SHA mismatch for {name}")
        if p.stat().st_size != int(entry["bytes"]):
            raise AuditError(f"manifest size mismatch for {name}")
    return {"verified": True, "file_count": len(listed), "extra": extra, "missing": missing}


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------
def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def build_report(
    pre_reg: Mapping[str, Any],
    pair_rows: Sequence[Mapping[str, Any]],
    position_rows: Sequence[Mapping[str, Any]],
    summary: Mapping[str, Any],
    evidence_dir: Path | str,
) -> str:
    ev = Path(evidence_dir)
    lines: list[str] = []
    lines.append("# Stage 2.5.4 W2 P0-02 · 독립 다중 위치 대조군 검증 보고서\n")
    lines.append(f"- 패널 ID: `{PANEL_ID}`")
    lines.append("- 브랜치: `codex/step11-s25-w2-pockets-followup`")
    lines.append(f"- 시작 HEAD: `{START_HEAD}`")
    lines.append(f"- 사전등록 커밋: `{PRE_REGISTRATION_COMMIT}`")
    lines.append(
        f"- 사전등록 SHA-256: `{PRE_REGISTRATION_SHA256}` (`pre_registration.json`), "
        f"프로토콜 `{PROTOCOL_SHA256}` (`SELECTION_PROTOCOL.ko.md`)"
    )
    lines.append(f"- 생성 시각(UTC): `{summary.get('generated_at_utc')}`")
    lines.append(
        "- 상태: `READY_FOR_CENTRAL_REVIEW` (워커 제출; 중앙 수용은 별도). "
        "동결 Protocol v2.2, 기존 31쌍/97경계/대체 구조·캐시·실패 분모 보존.\n"
    )
    lines.append("## 1. 패널과 독립성\n")
    c = summary["counts"]
    lines.append(
        f"- 사전등록 패널: **{c['pairs']}쌍 / {c['unique_pdbs']}개 고유 PDB**; "
        f"site-pair 조합 **{c['multi_position_site_combinations_total']}개** "
        f"(query physical site {c['query_site_instances_total']}, reference physical site {c['reference_site_instances_total']})."
    )
    lines.append("- 그룹별 쌍 수: " + ", ".join(f"`{k}` {v}" for k, v in sorted(EXPECTED_GROUP_COUNTS.items())))
    indep = summary["independence"]
    lines.append(
        "- PDB ID 겹침 감사: old31 `{}`, 97경계 `{}`, 277 `{}`, 573 `{}`, 이전 대체 결과 `{}`, 이전 대체/대조 CIF 인벤토리 `{}` — 모두 0. "
        "기존 31쌍(분모 31)과도 쌍 단위 겹침 0.".format(
            indep["old31_pdb_overlap"],
            indep["domain_review_97_pdb_overlap"],
            indep["strict277_pdb_overlap"],
            indep["all573_pdb_overlap"],
            indep["prior_alt_pdb_overlap"],
            indep["prior_local_cif_pdb_overlap"],
        )
    )
    lines.append(
        f"- PDB ID 외 중복 정직 보고: 이전 참조 FASTA 서열과 정확히 일치하는 후보 사슬 "
        f"{summary['sequence_overlaps']['prior_reference_exact_pdbs']}; "
        f"이전 대체 결과 query_hash 일치 {summary['sequence_overlaps']['prior_alt_query_exact_pdbs']}, "
        f"reference_hash 일치 {summary['sequence_overlaps']['prior_alt_reference_exact_pdbs']}. "
        f"old31 대조군 사슬과 정확히 일치하는 후보 사슬: "
        f"{summary['sequence_overlaps']['old31_exact_pdbs']}."
    )
    lines.append(
        f"- 리간드 중복: 본 패널 target CCD {summary['ligand_overlap']['panel_target_ccds']}; "
        f"old31과의 직접 CCD 겹침 {summary['ligand_overlap']['target_ccd_overlap_with_old31']}. "
        "`IMN`은 기존 관측 N_15(2BXM 참조)에 존재하나 신규 PDB(2BXQ/2BXK)를 사용하며 리간드 신규성은 주장하지 않는다. "
        "P_02·P_03·N_15·P_09·P_15의 기존 관측 사례 재사용은 없다. "
        "신규 P_02/P_03은 명칭만 이전 패널과 같고 PDB·사슬·CCD·분모가 다른 별도 사례이며, "
        "복합 키 `(panel_id, pair_id)`로 구분한다."
    )
    lines.append(
        "- 문헌 중복은 `independence_audit.tsv/json`에 PDB별 PubMed ID·연도·제목으로 기록. "
        "일부 신규 구조는 기존 계열 문헌과 같은 단백질 계열이라는 한계를 그대로 둔다.\n"
    )
    lines.append("### 패널 명단과 사전등록 기대 판정\n")
    lines.append("| pair_id | group | query PDB | query CCD(부위 수) | ref PDB | ref CCD(부위 수) | expected | observed label | gate |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for row in pair_rows:
        lines.append(
            f"| {row['pair_id']} | {row['group']} | {row['query_pdb']} | {row['query_target_ligand_ccd']}({row['query_site_count']}) | "
            f"{row['reference_pdb']} | {row['reference_target_ligand_ccd']}({row['reference_site_count']}) | "
            f"{row['expected_primary_call']} | {row['observed_primary_label']} | {_fmt(row['gate_pass'])} |"
        )
    lines.append("\n## 2. 정량 결과와 분모\n")
    ov = summary["overall"]
    lines.append(
        f"- **전체 게이트**: {ov['pass_count']}/{ov['denominator']} 통과; 실패 {ov['failed_pair_ids']}. "
        f"전체 17쌍이 모두 시도·보고됨."
    )
    lines.append("- 그룹별 통과/분모:")
    for group, stats in sorted(summary["by_group"].items()):
        lines.append(
            f"  - `{group}`: {stats['pass_count']}/{stats['denominator']} 통과 "
            f"(failed: {stats['failed_pair_ids']})"
        )
    lines.append(
        f"- 위치 수준: 사전등록된 site-pair 조합 {summary['completeness']['position_count']}/"
        f"{summary['completeness']['expected_position_count']} 평가·기록; 누락/중복 0. "
        f"판정 가능(`OK_EVALUATED`) {summary['position_status_counts'].get('OK_EVALUATED', 0)}, "
        f"기타 상태 {json.dumps({k: v for k, v in sorted(summary['position_status_counts'].items()) if k != 'OK_EVALUATED'}, ensure_ascii=False)}. "
        "실패·UNKNOWN·비접촉도 분모와 원장에 보존."
    )
    lines.append(
        f"- 기존 31쌍 회귀: 27/31 통과 유지, 실패 {sorted(EXPECTED_OLD31_FAILED)} 보존; "
        f"기존 사전등록/증적 파일 해시 변조 0. 동결 모듈 SHA 및 96429536e 산출물 보존."
    )
    lines.append(
        f"- 사용 엔진: pinned MMseqs2 `{summary['mmseqs']['path']}` "
        f"(SHA `{summary['mmseqs']['sha256']}`, threads {summary['mmseqs']['threads']}); "
        f"frozen Stage2.5.3 parser/site rules + stage2.5 legacy evaluator; thresholds 변경 없음 "
        "(contact 5.0 Å, pocket 3.0 Å, overlap ≥0.50/≥0.20, domain ≥50 aa/identity ≥0.30, CA RMSD ≤4.0 Å, within-5Å ≥0.60).\n"
    )
    lines.append("### 쌍별 관측 요약\n")
    lines.append("| pair_id | expected | observed_call | observed_status | observed label | gate | combos(eval/total) | selected calls |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for row in pair_rows:
        lines.append(
            f"| {row['pair_id']} | {row['expected_primary_call']} | {row['observed_call']} | {row['observed_status']} | "
            f"{row['observed_primary_label']} | {_fmt(row['gate_pass'])} | {row['site_combinations_evaluated']}/{row['site_combinations_total']} | "
            f"{'; '.join(row['selected_site_calls'])} |"
        )
    lines.append("\n### 사전등록 성공 조건 해석\n")
    lines.append(
        "- `exact_expected_call`: 관측 primary label이 사전등록 기대 판정과 정확히 일치할 때만 통과. "
        "사전등록에서 UNKNOWN 판정을 기대한 모호성 쌍은 위치별 site-pair 판정이 서로 달라 pair-level status가 "
        "`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`으로 보존될 때 해당 기대 라벨과 일치한다(단, 원 `observed_call`은 "
        "`RESOLVED/UNRESOLVED_DATA`를 그대로 병기)."
    )
    lines.append(
        "- `multiposition_positive_support`: 모든 물리적 site-pair 조합 평가, 하나 이상의 선택 조합 "
        "`SUPPORTED_DOMAIN_POCKET_OVERLAP`, 그리고 선택 조합 판정이 모두 같으면 전부 지원이거나, 서로 다르면 "
        "pair-level status가 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`이어야 통과. 사후 위치 선택/임계값 조정 없음.\n"
    )
    lines.append("### 주요 위치별 상세(다중 위치·모호성·양성 사례)\n")
    lines.append("| pair_id | position_id | query_site | ref_site | selected | contact(q/r) | residue(q/r) | RMSD(Å) | overlap | call | status/reason |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in position_rows:
        if row["pair_id"].startswith(("P_", "S_", "A_")):
            lines.append(
                f"| {row['pair_id']} | {row['pair_position_id']} | {row['query_site_key']} | {row['reference_site_key']} | "
                f"{_fmt(row['selected_for_primary'])} | {row['query_contact_count']}/{row['reference_contact_count']} | "
                f"{_fmt(row['query_contact_residues'])} / {_fmt(row['reference_contact_residues'])} | "
                f"{_fmt(row['ca_rmsd_angstrom'])} | {_fmt(row['primary_pocket_overlap'])} | {row['primary_call']} | "
                f"{row['position_status']}: {row['position_reason']} |"
            )
    lines.append(
        "\n전체 96개 위치별 접촉 잔기·정렬·RMSD·중첩률·상태는 "
        f"`{path_label(ev / 'position_results.tsv')}`에, 17쌍 요약은 "
        f"`{path_label(ev / 'pair_results.tsv')}`에, 20개 PDB의 후보 위치 원장은 "
        f"`{path_label(ev / 'candidate_position_ledger.tsv')}`에 있다.\n"
    )
    lines.append("## 3. 실패·UNKNOWN 및 보존 사항\n")
    lines.append(f"- 신규 패널 실패 쌍: {summary['overall']['failed_pair_ids'] if summary['overall']['failed_pair_ids'] else '없음'}")
    unknowns = summary.get("unknown_or_failed_details", [])
    if unknowns:
        for item in unknowns:
            metrics = ""
            if item.get("selected_ca_rmsd_min") is not None:
                metrics = (
                    f", CA RMSD 최소 {float(item['selected_ca_rmsd_min']):.3f} Å"
                    f", fident {item.get('alignment_fident')}, alnlen {item.get('alignment_alnlen')}"
                )
            lines.append(
                f"- `{item['pair_id']}` ({item.get('query_pdb')}→{item.get('reference_pdb')}) "
                f"[{'통과·모호성 보존' if item.get('gate_pass') else '실패'}]: "
                f"expected={item['expected_primary_call']}, "
                f"observed={item['observed_primary_label']} "
                f"(call={item['observed_call']}, status={item['observed_status']}, "
                f"selected={'; '.join(item.get('selected_site_calls', []))}{metrics}; "
                f"reason={item.get('unresolved_reason') or 'evaluated'})"
            )
        lines.append(
            "- 위 실패는 사전등록 기대 판정과 동결 평가 결과의 불일치이며, "
            "사후 임계값/기대값 변경 없이 실패로 보존한다. "
            "특히 WEAK_DOMAIN_NO_POCKET_SUPPORT는 도메인 구조 기준(CA RMSD ≤4.0 Å 등)이 "
            "충족되지 않은 결과이며, A_01/A_02는 선택 위치별 호출이 서로 달라 모호성이 관찰될 것이라는 "
            "사전등록 기대가 실제로는 균일 호출로 나타난 사례다."
        )
    else:
        lines.append("- 신규 패널에서 UNKNOWN/실패로 남은 쌍은 없으며, 모든 관측을 기대 판정과 동일하게 보존했다.")
    lines.append(
        "- 기존 실패 `P_02`, `P_03`, `N_10`, `N_15`와 기존 27/31 판정은 변경하지 않았다. "
        "기존 P_02 역할 차이(NAP primary/FOL role-alternative)와 기존 N_15 2001/2002 중첩(0.514706/0)은 "
        "동결 Stage2.5.3 원장/요약에 그대로 보존되어 있다."
    )
    lines.append(
        "- 실패·결측·UNKNOWN은 삭제하거나 교체하지 않았다. 모든 위치 조합을 평가했고, "
        "평가 불가 사유가 있으면 `position_results.tsv`의 `position_status`/`position_reason`에 보존한다.\n"
    )
    lines.append("## 4. 한계·표본\n")
    for limit in pre_reg["selection_protocol"]["sample_size_limits"]:
        lines.append(f"- {limit}")
    lines.append(
        "- 본 산출물은 W2의 사전등록 독립 패널 감사이며 중앙 수용/외부 독립 재현을 주장하지 않는다. "
        "기존 31쌍(27/31) 및 Stage2.5.3 결과를 대체하지 않고 별도 패널 버전으로 분리한다.\n"
    )
    lines.append("## 5. W3 인터페이스 계약\n")
    lines.append("- 복합 쌍 키: `(panel_id, pair_id)`; 위치 키: `query_site_key`/`reference_site_key` (frozen site_key 형식 `pdb|model|auth_asym|label_asym|ccd|seqid|ins|altloc`).")
    lines.append(
        "- 필수 열: `panel_id, pair_id, pair_position_id, query_site_key, reference_site_key, query_pdb, reference_pdb, "
        "position_status, position_primary_call, position_observed_call, position_reason, pair_observed_call, gate_pass, frozen_baseline_preserved`."
    )
    lines.append(
        "- W3는 새 패널을 별도 버전으로 소비하고 기존 31쌍/22행/97경계·277/573/대체 증적을 재작성하지 않는다. "
        "상세 정의는 `w3_column_contract.json` 및 `.md` 참조.\n"
    )
    lines.append("## 6. 재현 명령과 증적 파일\n")
    lines.append("```bash")
    lines.append("python3 benchmarks/docking_search_v2/step11_stage2_5_4_w2_independent_control_panel.py")
    lines.append("python3 benchmarks/docking_search_v2/step11_stage2_5_4_w2_independent_control_panel.py --verify-only")
    lines.append("python3 -m pytest -q tests/unit/test_step11_stage2_5_4_w2_independent_control_panel.py")
    lines.append("python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_4_w2_independent_control_panel.py tests/unit/test_step11_stage2_5_4_w2_independent_control_panel.py")
    lines.append("```")
    lines.append(
        "- 증적 디렉터리: `benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/`; "
        "대형 정렬 캐시: `~/.betelgeuze/benchmarks/step11_stage2_5_4/w2/alignments/` (재현 가능; CI는 부재 시 skip)."
    )
    lines.append(
        "- 주요 파일: `pre_registration.json`, `SELECTION_PROTOCOL.ko.md`, `independence_audit.tsv/json`, "
        "`candidate_position_ledger.tsv`, `position_results.tsv`, `pair_results.tsv`, `panel_summary.json`, "
        "`w3_column_contract.json`, `w3_column_contract.md`, `REPORT.ko.md`, `sha256_manifest.json`."
    )
    lines.append("- 사전등록 커밋 해시와 최종 증적 커밋 해시는 최종 제출 보고에 기록한다.\n")
    lines.append("## 7. 미해결 사항\n")
    lines.append("- 없음 (신규 패널 전 항목 평가 완료; 기존 27/31 및 실패 4건은 의도적으로 보존). "
                 "다만 소규모 큐레이션 패널이라는 일반화 한계와 일부 서열/리간드/문헌 중복은 위에 명시했다.")
    return "\n".join(lines) + "\n"


def build_w3_contract(summary: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_id": "betelgeuze.step11_stage2_5_4_w2_w3_column_contract/1.0.0",
        "panel_id": PANEL_ID,
        "pre_registration_commit": PRE_REGISTRATION_COMMIT,
        "pre_registration_sha256": PRE_REGISTRATION_SHA256,
        "protocol_sha256": PROTOCOL_SHA256,
        "new_panel_files": {
            "pair_results": "pair_results.tsv",
            "position_results": "position_results.tsv",
            "candidate_position_ledger": "candidate_position_ledger.tsv",
            "independence_audit": "independence_audit.tsv",
            "summary": "panel_summary.json",
        },
        "composite_key": ["panel_id", "pair_id"],
        "position_key_columns": ["query_site_key", "reference_site_key"],
        "position_id_column": "pair_position_id",
        "site_key_format": "pdb_id|model_index|auth_asym_id|label_asym_id|ccd|auth_seq_id|ins_code|altloc_set",
        "position_columns_required_for_w3": W3_POSITION_COLUMNS,
        "position_columns_all": POSITION_RESULT_COLUMNS,
        "pair_columns_all": PAIR_RESULT_COLUMNS,
        "position_status_values": {
            "OK_EVALUATED": "position evaluated by frozen classification (domain/pocket call present).",
            "UNKNOWN_AMBIGUOUS_LIGAND_POSITION": "pair-level/site ambiguity status when selected site-pair calls differ; preserved from Stage2.5.3 rules.",
            "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS": "tied-best chain pairings yield differing calls.",
            "UNKNOWN_MISSING_COORDINATES": "CIF/coordinates missing.",
            "UNKNOWN_PARSE_FAILURE": "CIF parse failure.",
            "UNKNOWN_NO_POLYMER_CHAIN_SELF_MAP": "no chain self-mapped to full sequence.",
            "UNKNOWN_NO_TARGET_LIGAND_POSITION": "no viable target-CCD physical site.",
            "UNKNOWN_ALL_ZERO_OCCUPANCY": "all target ligand heavy atoms occupancy <=0.",
            "UNRESOLVED_DATA": "evaluation unresolved/insufficient data; reason preserved.",
        },
        "observed_primary_label_definition": (
            "Pair observed_primary_label equals observed_status when status starts with UNKNOWN "
            "(preserving UNKNOWN_AMBIGUOUS_LIGAND_POSITION etc.), otherwise observed_call. "
            "Both raw observed_call and observed_status are provided."
        ),
        "gate_rules": GATE_RULES,
        "legacy_compatibility": {
            "preserve_existing_outputs": True,
            "legacy_control_count": 31,
            "legacy_pass_count": 27,
            "legacy_failed_pair_ids": sorted(EXPECTED_OLD31_FAILED),
            "legacy_evidence_untouched": True,
            "new_panel_must_be_consumed_separately": True,
            "old_frozen_pre_registration_commit": "96429536e5e8872785c7482566414d287478a433",
        },
        "summary_reference": {
            "pre_registered_pairs": summary["counts"]["pairs"],
            "position_rows": summary["completeness"]["position_count"],
            "unique_pdbs": summary["counts"]["unique_pdbs"],
            "panel_groups": EXPECTED_GROUP_COUNTS,
        },
        "notes": [
            "W3 must group by (panel_id, pair_id) and join position rows on query_site_key/reference_site_key; "
            "an empty join must fail closed and must not fabricate legacy rows.",
            "UNKNOWN/UNRESOLVED rows are part of the denominator and must not be dropped or overwritten.",
            "This contract does not authorize central acceptance or reuse of existing failed pairs.",
        ],
    }


def build_w3_contract_md(contract: Mapping[str, Any]) -> str:
    lines = [
        "# Stage 2.5.4 W2 · W3 패널 열/키 계약\n",
        f"- 패널 ID: `{contract['panel_id']}`",
        f"- 사전등록 커밋: `{contract['pre_registration_commit']}`",
        f"- 사전등록 SHA-256: `{contract['pre_registration_sha256']}`",
        f"- 복합 쌍 키: `{contract['composite_key']}`",
        f"- 위치 키: `{contract['position_key_columns']}`; 위치 ID: `{contract['position_id_column']}`",
        f"- `site_key` 형식: `{contract['site_key_format']}`\n",
        "## W3 필수 열\n",
        "```text",
        "\t".join(contract["position_columns_required_for_w3"]),
        "```\n",
        "## 전체 위치 열\n",
        "```text",
        "\t".join(contract["position_columns_all"]),
        "```\n",
        "## 전체 쌍 열\n",
        "```text",
        "\t".join(contract["pair_columns_all"]),
        "```\n",
        "## 상태·판정 규칙\n",
        "- `observed_primary_label` 정의: " + contract["observed_primary_label_definition"],
        "- `success_rule_id=exact_expected_call`: " + GATE_RULES["exact_expected_call"],
        "- `success_rule_id=multiposition_positive_support`: " + GATE_RULES["multiposition_positive_support"],
        "- 위치 `position_status` 값:",
    ]
    for key, val in contract["position_status_values"].items():
        lines.append(f"  - `{key}`: {val}")
    lines.append("\n## 기존 증적 호환성\n")
    lines.append(
        "- 기존 31쌍(27/31 통과; 실패 P_02/P_03/N_10/N_15)과 96429536e 산출물은 수정하지 않는다. "
        "새 패널은 `panel_id`로 분리해 소비한다."
    )
    lines.append("- 모든 UNKNOWN/UNRESOLVED/실패는 분모에 포함하며 누락·삭제하지 않는다.")
    lines.append("- W3 소비 시 join 누락은 fail-closed(비정상 종료)로 처리하고, 기존 실패·판정을 승인으로 재사용하지 않는다.")
    lines.append("- 이 계약은 중앙 수용이나 외부 재현을 승인하지 않는다.")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Audit driver
# ---------------------------------------------------------------------------
def run_audit(
    *,
    pre_registration_path: Path | str = PRE_REGISTRATION_PATH,
    work_dir: Path | str = WORK_DIR,
    evidence_dir: Path | str = EVIDENCE_DIR,
    pair_filter: Sequence[str] | None = None,
) -> dict[str, Any]:
    pre_path = Path(pre_registration_path)
    work = Path(work_dir)
    ev = Path(evidence_dir)
    ev.mkdir(parents=True, exist_ok=True)
    pre_reg = load_pre_registration(pre_path)
    # Verify protocol hash if protocol sits next to pre-registration.
    protocol = pre_path.parent / "SELECTION_PROTOCOL.ko.md"
    if protocol.exists() and protocol.resolve() == PROTOCOL_PATH.resolve():
        if sha256_file(protocol) != PROTOCOL_SHA256:
            raise AuditError("SELECTION_PROTOCOL.ko.md SHA mismatch")
    baseline = verify_old_baseline_preserved(pre_reg)
    mmseqs_info = verify_pinned_mmseqs()
    roster = pre_reg["panel_roster"]
    if pair_filter:
        wanted = set(pair_filter)
        unknown = wanted - {r["pair_id"] for r in roster}
        if unknown:
            raise AuditError(f"unknown pair filter: {sorted(unknown)}")
        roster = [r for r in roster if r["pair_id"] in wanted]
    pair_rows: list[dict[str, Any]] = []
    position_rows: list[dict[str, Any]] = []
    alignment_meta: dict[str, Any] = {}
    for pre_row in roster:
        result = evaluate_pre_registered_pair(pre_reg, pre_row, work)
        pair_rows.append(result["pair_row"])
        position_rows.extend(result["position_rows"])
        alignment_meta[pre_row["pair_id"]] = {
            "original_rows": result["alignment_bundle"].get("original_rows", 0),
            "qualifying_rows": result["alignment_bundle"].get("qualifying_rows", 0),
            "extended_rows": result["alignment_bundle"].get("extended_rows", 0),
            "matching_extended_rows": result["alignment_bundle"].get("extended_matching_rows", 0),
            "original_tsv_sha256": result["alignment_bundle"].get("original_tsv_sha256"),
            "extended_tsv_sha256": result["alignment_bundle"].get("extended_tsv_sha256"),
        }
    pair_rows.sort(key=lambda r: [p["pair_id"] for p in roster].index(r["pair_id"]))
    position_rows.sort(key=lambda r: (r["pair_id"], r["pair_position_id"]))
    completeness = verify_pair_and_position_completeness(pre_reg, pair_rows, position_rows)
    if pair_filter:
        # Partial runs are for tests/local probes only; do not overwrite final evidence.
        raise AuditError("pair_filter runs are probe-only; use full roster for evidence output")
    independence_rows = build_independence_rows(pre_reg)
    ledger_rows = build_ledger_rows(pre_reg)
    by_group: dict[str, dict[str, Any]] = {}
    for group in sorted(EXPECTED_GROUP_COUNTS):
        rows = [r for r in pair_rows if r["group"] == group]
        passed = [r for r in rows if r["gate_pass"]]
        failed = [r["pair_id"] for r in rows if not r["gate_pass"]]
        by_group[group] = {
            "denominator": len(rows),
            "pass_count": len(passed),
            "failed_pair_ids": failed,
            "expected_count": EXPECTED_GROUP_COUNTS[group],
        }
    overall = {
        "denominator": len(pair_rows),
        "pass_count": sum(1 for r in pair_rows if r["gate_pass"]),
        "failed_pair_ids": [r["pair_id"] for r in pair_rows if not r["gate_pass"]],
        "expected_denominator": EXPECTED_PAIR_COUNT,
    }
    pos_status_counts: dict[str, int] = defaultdict(int)
    selected_status_counts: dict[str, int] = defaultdict(int)
    for r in position_rows:
        pos_status_counts[r["position_status"]] += 1
        if r.get("selected_for_primary"):
            selected_status_counts[r["position_status"]] += 1
    unknown_details = [
        {
            "pair_id": r["pair_id"],
            "query_pdb": r["query_pdb"],
            "reference_pdb": r["reference_pdb"],
            "expected_primary_call": r["expected_primary_call"],
            "observed_primary_label": r["observed_primary_label"],
            "observed_status": r["observed_status"],
            "observed_call": r["observed_call"],
            "gate_pass": r["gate_pass"],
            "selected_site_calls": r["selected_site_calls"],
            "selected_ca_rmsd_min": r["selected_ca_rmsd_min"],
            "alignment_fident": r["alignment_fident"],
            "alignment_alnlen": r["alignment_alnlen"],
            "unresolved_reason": r["unresolved_reason"],
        }
        for r in pair_rows
        if (not r["gate_pass"]) or str(r["observed_primary_label"]).startswith("UNKNOWN")
    ]
    prior_ref_pdbs = sorted(
        p for p, v in pre_reg["sequence_overlap_audit"].items() if v["prior_reference_fasta_exact_matches"]
    )
    prior_alt_q_pdbs = sorted(
        p for p, v in pre_reg["sequence_overlap_audit"].items() if v["prior_alt_query_hash_exact_match"]
    )
    prior_alt_r_pdbs = sorted(
        p for p, v in pre_reg["sequence_overlap_audit"].items() if v["prior_alt_reference_hash_exact_match"]
    )
    old31_exact = {
        p: v["old31_control_exact_matches"]
        for p, v in pre_reg["sequence_overlap_audit"].items()
        if v["old31_control_exact_matches"]
    }
    seq_overlaps = {
        "prior_reference_exact_pdbs": prior_ref_pdbs,
        "prior_alt_query_exact_pdbs": prior_alt_q_pdbs,
        "prior_alt_reference_exact_pdbs": prior_alt_r_pdbs,
        "old31_exact_pdbs": old31_exact,
    }
    ligand_overlap = dict(pre_reg["ligand_overlap_audit"])
    ligand_overlap["target_ccd_overlap_with_old31"] = ligand_overlap.get("direct_target_ccd_overlap_with_old31", [])
    generated = utc_now()
    summary: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "panel_id": PANEL_ID,
        "generated_at_utc": generated,
        "branch": pre_reg["branch"],
        "start_head": START_HEAD,
        "pre_registration_commit": PRE_REGISTRATION_COMMIT,
        "pre_registration_sha256": PRE_REGISTRATION_SHA256,
        "protocol_sha256": PROTOCOL_SHA256,
        "overall": overall,
        "by_group": by_group,
        "counts": pre_reg["counts"],
        "completeness": completeness,
        "position_status_counts": dict(pos_status_counts),
        "selected_position_status_counts": dict(selected_status_counts),
        "unknown_or_failed_details": unknown_details,
        "legacy_baseline": baseline,
        "frozen_inputs_verified": len(pre_reg["frozen_inputs"]),
        "independence": {
            k: pre_reg["independence_audit"][k]
            for k in (
                "old31_unique_pdbs",
                "old31_pdb_overlap",
                "domain_review_97_pdb_overlap",
                "strict277_pdb_overlap",
                "all573_pdb_overlap",
                "prior_alt_pdb_overlap",
                "prior_local_cif_files_scanned",
                "prior_local_cif_pdb_overlap",
                "prior_reference_fasta_sequences",
                "old31_pair_count",
                "candidate_PDB_pair_overlap_with_old31_pairs",
            )
        },
        "sequence_overlaps": seq_overlaps,
        "ligand_overlap": ligand_overlap,
        "literature_overlaps": pre_reg["literature_overlap_audit"],
        "mmseqs": mmseqs_info,
        "alignment_cache": alignment_meta,
        "frozen_inputs_count": len(pre_reg["frozen_inputs"]),
        "legacy_control_denominator_preserved": 31,
        "legacy_pass_count_preserved": EXPECTED_OLD31_PASS,
        "legacy_failed_pair_ids_preserved": sorted(EXPECTED_OLD31_FAILED),
        "w3_contract_file": "w3_column_contract.json",
        "pre_registration_file": "pre_registration.json",
        "protocol_file": "SELECTION_PROTOCOL.ko.md",
        "report_file": "REPORT.ko.md",
    }
    # Write evidence outputs
    indep_cols = [
        "panel_id", "pdb_id", "roles", "pair_ids", "cif_path", "cif_sha256", "cif_bytes",
        "sequence_id", "sequence_length", "sequence_sha256", "prior_reference_fasta_exact_match",
        "prior_alt_query_hash_exact_match", "prior_alt_reference_hash_exact_match",
        "old31_control_exact_match_count", "old31_control_exact_matches", "old31_pdb_overlap",
        "domain_review_97_pdb_overlap", "strict277_pdb_overlap", "all573_pdb_overlap",
        "prior_alt_pdb_overlap", "prior_local_cif_pdb_overlap", "pubmed_id", "citation_year",
        "title", "citation_title",
    ]
    write_tsv(ev / "independence_audit.tsv", independence_rows, indep_cols)
    write_json(
        ev / "independence_audit.json",
        {
            "panel_id": PANEL_ID,
            "frozen_independence_audit": pre_reg["independence_audit"],
            "sequence_overlap_audit": pre_reg["sequence_overlap_audit"],
            "ligand_overlap_audit": pre_reg["ligand_overlap_audit"],
            "literature_overlap_audit": pre_reg["literature_overlap_audit"],
            "rows": independence_rows,
        },
    )
    ledger_cols = [
        "panel_id", "pdb_id", "target_ccd", "site_key", "site_id_tuple", "model_index",
        "auth_asym_id", "label_asym_id", "ccd", "auth_seq_id", "ins_code", "altloc_set",
        "primary_altloc", "occupancy_min", "occupancy_max", "heavy_atom_count",
        "primary_heavy_atom_count", "has_carbon", "structural_annotation_site_ids",
        "structural_annotation_details", "duplicate_flags", "physical_site_flags",
        "member_keys", "pdb_roles", "panel_pair_ids", "panel_target_ccd_for_pdb",
    ]
    write_tsv(ev / "candidate_position_ledger.tsv", ledger_rows, ledger_cols)
    write_tsv(ev / "pair_results.tsv", pair_rows, PAIR_RESULT_COLUMNS)
    write_tsv(ev / "position_results.tsv", position_rows, POSITION_RESULT_COLUMNS)
    write_json(ev / "panel_summary.json", summary)
    contract = build_w3_contract(summary)
    write_json(ev / "w3_column_contract.json", contract)
    (ev / "w3_column_contract.md").write_text(build_w3_contract_md(contract), encoding="utf-8")
    report = build_report(pre_reg, pair_rows, position_rows, summary, ev)
    (ev / "REPORT.ko.md").write_text(report, encoding="utf-8")
    manifest = build_sha256_manifest(ev)
    write_json(ev / "sha256_manifest.json", manifest)
    verify_sha256_manifest(ev)
    return {
        "summary": summary,
        "pair_rows": pair_rows,
        "position_rows": position_rows,
        "manifest": manifest,
        "pre_registration": pre_reg,
    }


def _parse_bool_strict(raw: str, field: str) -> bool:
    if raw == "True":
        return True
    if raw == "False":
        return False
    raise AuditError(f"type error: {field} must be True/False, got {raw!r}")


def _parse_int_strict(raw: str, field: str, *, allow_empty: bool = False) -> int | None:
    if raw == "":
        if allow_empty:
            return None
        raise AuditError(f"type error: {field} is empty")
    if not re.fullmatch(r"-?[0-9]+", raw):
        raise AuditError(f"type error: {field} is not an integer: {raw!r}")
    return int(raw)


def _parse_float_strict(raw: str, field: str, *, allow_empty: bool = False) -> float | None:
    if raw == "":
        if allow_empty:
            return None
        raise AuditError(f"type error: {field} is empty")
    try:
        value = float(raw)
    except ValueError as exc:
        raise AuditError(f"type error: {field} is not a float: {raw!r}") from exc
    if not math.isfinite(value):
        raise AuditError(f"type error: {field} is not finite: {raw!r}")
    return value


def _parse_json_list(raw: str, field: str) -> list[Any]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AuditError(f"type error: {field} is not valid JSON list") from exc
    if not isinstance(value, list):
        raise AuditError(f"type error: {field} must be a JSON list")
    return value


VALID_POSITION_CALLS = {
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "PARTIAL_DOMAIN_POCKET_OVERLAP",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
    "NO_DOMAIN_HIT",
    "NONCONTACT_CANDIDATE_CHAIN",
    "UNRESOLVED_DATA",
}
DOMAIN_CLASSIFICATION_CALLS = {
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "PARTIAL_DOMAIN_POCKET_OVERLAP",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
}


def _classify_position_call(
    query_contact_count: int,
    domain_supported: bool,
    primary_pocket_overlap: float,
) -> str:
    """Frozen threshold classification (no threshold or site reselection)."""
    if query_contact_count == 0:
        return "NONCONTACT_CANDIDATE_CHAIN"
    if domain_supported:
        if primary_pocket_overlap >= 0.50:
            return "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        if primary_pocket_overlap >= 0.20:
            return "PARTIAL_DOMAIN_POCKET_OVERLAP"
        return "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    if primary_pocket_overlap >= 0.50:
        return "INDETERMINATE_WEAK_DOMAIN_POCKET"
    return "WEAK_DOMAIN_NO_POCKET_SUPPORT"


def _derive_selected_sites(
    pre_reg: Mapping[str, Any], pre_row: Mapping[str, Any]
) -> tuple[set[tuple[str, str]], dict[str, int], bool, bool]:
    """Derive primary-selected site combinations from frozen pre-registration annotations."""
    inventory = pre_reg.get("site_inventory", {})
    pair_id = pre_row["pair_id"]
    site_metadata: dict[tuple[str, str], Mapping[str, Any]] = {}
    for side, pdb_key, ccd_key, keys_key in (
        ("query", "query_pdb", "query_target_ligand_ccd", "query_site_keys"),
        ("reference", "reference_pdb", "reference_target_ligand_ccd", "reference_site_keys"),
    ):
        pdb = pre_row[pdb_key]
        ccd = pre_row[ccd_key]
        try:
            sites = inventory[pdb][ccd]
        except KeyError as exc:
            raise AuditError(
                f"pre-registration site_inventory missing {side} target for {pair_id}: {pdb}/{ccd}"
            ) from exc
        by_key = {str(s["site_key"]): s for s in sites}
        keys = list(pre_row[keys_key])
        if len(keys) != len(set(keys)):
            raise AuditError(f"duplicate {side} site key in pre-registration for {pair_id}")
        for key in keys:
            if key not in by_key:
                raise AuditError(
                    f"pre-registration site key absent from site_inventory for {pair_id}: {key}"
                )
            site_metadata[(side, key)] = by_key[key]
    qkeys = list(pre_row["query_site_keys"])
    rkeys = list(pre_row["reference_site_keys"])
    qann = {k: bool(site_metadata[("query", k)].get("annotation_site_ids")) for k in qkeys}
    rann = {k: bool(site_metadata[("reference", k)].get("annotation_site_ids")) for k in rkeys}
    q_selected_keys = [k for k in qkeys if (not any(qann.values()) or qann[k])]
    r_selected_keys = [k for k in rkeys if (not any(rann.values()) or rann[k])]
    selected = {(qk, rk) for qk in q_selected_keys for rk in r_selected_keys}
    return (
        selected,
        {"query": len(q_selected_keys), "reference": len(r_selected_keys)},
        any(qann.values()),
        any(rann.values()),
    )


def _verify_position_row_types(
    pre_row: Mapping[str, Any],
    row: Mapping[str, str],
    qk: str,
    rk: str,
    expected_position_id: str,
    selected_keys: set[tuple[str, str]],
) -> dict[str, Any]:
    pair_id = pre_row["pair_id"]
    if row["panel_id"] != PANEL_ID:
        raise AuditError(f"position panel_id mismatch for {pair_id}")
    if row["pair_id"] != pair_id or row["query_site_key"] != qk or row["reference_site_key"] != rk:
        raise AuditError(f"position key mismatch for {pair_id}: {qk}/{rk}")
    if row["pair_position_id"] != expected_position_id:
        raise AuditError(
            f"position_id mismatch for {pair_id}: {row['pair_position_id']} != {expected_position_id}"
        )
    for field in (
        "query_pdb",
        "reference_pdb",
        "query_target_ligand_ccd",
        "reference_target_ligand_ccd",
    ):
        if row[field] != str(pre_row[field]):
            raise AuditError(f"position {field} mismatch for {pair_id}")
    for field in (
        "query_chain",
        "reference_chain",
        "query_contact_residues",
        "reference_contact_residues",
        "query_site_altloc",
        "reference_site_altloc",
        "position_reason",
    ):
        if row[field] == "":
            raise AuditError(f"position {field} is unexpectedly empty for {pair_id}")
    for field in ("query_site_instance_id", "reference_site_instance_id"):
        if row[field]:
            inst = _parse_json_list(row[field], f"{pair_id} {field}")
            if len(inst) != 8:
                raise AuditError(f"position {field} must contain 8 tuple fields for {pair_id}")
    selected_for_primary = _parse_bool_strict(
        row["selected_for_primary"], f"{pair_id} selected_for_primary"
    )
    expected_selected = (qk, rk) in selected_keys
    if selected_for_primary != expected_selected:
        raise AuditError(
            f"selected_for_primary mismatch for {pair_id} {qk}/{rk}: "
            f"{selected_for_primary} != {expected_selected}"
        )
    expected_scope = "primary_selection" if expected_selected else "candidate_sensitivity"
    if row["site_scope"] != expected_scope:
        raise AuditError(
            f"site_scope mismatch for {pair_id} {qk}/{rk}: "
            f"{row['site_scope']} != {expected_scope}"
        )
    gate_pass = _parse_bool_strict(row["gate_pass"], f"{pair_id} position gate_pass")
    if _parse_bool_strict(
        row["frozen_baseline_preserved"], f"{pair_id} frozen_baseline_preserved"
    ) is not True:
        raise AuditError(f"frozen_baseline_preserved is not True for position {pair_id}")
    chain_ambiguous = _parse_bool_strict(
        row["chain_pairing_ambiguous"], f"{pair_id} chain_pairing_ambiguous"
    )
    primary_call = row["primary_call"]
    position_primary_call = row["position_primary_call"]
    position_observed_call = row["position_observed_call"]
    if not primary_call:
        raise AuditError(f"empty primary_call in position {pair_id}")
    if primary_call not in VALID_POSITION_CALLS and not primary_call.startswith("UNKNOWN_"):
        raise AuditError(f"invalid primary_call in position {pair_id}: {primary_call}")
    if position_primary_call != primary_call or position_observed_call != primary_call:
        raise AuditError(f"position call fields disagree for {pair_id} {qk}/{rk}")
    position_status = row["position_status"]
    if primary_call.startswith("UNKNOWN_"):
        if position_status != primary_call:
            raise AuditError(f"position_status mismatch for {pair_id} {qk}/{rk}")
    elif primary_call == "UNRESOLVED_DATA":
        if position_status != "UNRESOLVED_DATA" and not position_status.startswith("UNKNOWN_"):
            raise AuditError(f"position_status mismatch for {pair_id} {qk}/{rk}")
    elif position_status != "OK_EVALUATED":
        raise AuditError(f"position_status must be OK_EVALUATED for {pair_id} {qk}/{rk}")
    q_contacts = _parse_int_strict(row["query_contact_count"], f"{pair_id} query_contact_count")
    r_contacts = _parse_int_strict(
        row["reference_contact_count"], f"{pair_id} reference_contact_count"
    )
    q_heavy = _parse_int_strict(
        row["query_ligand_heavy_atoms"], f"{pair_id} query_ligand_heavy_atoms"
    )
    r_heavy = _parse_int_strict(
        row["reference_ligand_heavy_atoms"], f"{pair_id} reference_ligand_heavy_atoms"
    )
    if q_contacts is None or q_contacts < 0 or r_contacts is None or r_contacts < 0:
        raise AuditError(f"negative contact count for {pair_id}")
    if q_heavy is None or q_heavy <= 0 or r_heavy is None or r_heavy <= 0:
        raise AuditError(f"invalid ligand heavy atom count for {pair_id}")
    overlap_raw = row["primary_pocket_overlap"]
    domain_raw = row["domain_structurally_supported"]
    overlap_value: float | None = None
    domain_value: bool | None = None
    if primary_call == "NO_DOMAIN_HIT":
        if overlap_raw != "" or domain_raw != "":
            raise AuditError(f"NO_DOMAIN_HIT must have empty overlap/domain fields for {pair_id}")
    elif primary_call in DOMAIN_CLASSIFICATION_CALLS:
        if overlap_raw == "" or domain_raw == "":
            raise AuditError(f"missing overlap/domain fields for {pair_id}")
        overlap_value = _parse_float_strict(
            overlap_raw, f"{pair_id} primary_pocket_overlap"
        )
        if overlap_value is None or overlap_value < 0.0 or overlap_value > 1.0000001:
            raise AuditError(f"overlap out of range for {pair_id}: {overlap_raw}")
        domain_value = _parse_bool_strict(
            domain_raw, f"{pair_id} domain_structurally_supported"
        )
        recomputed_call = _classify_position_call(
            int(q_contacts), bool(domain_value), float(overlap_value)
        )
        if recomputed_call != primary_call:
            raise AuditError(
                f"position call recomputation mismatch for {pair_id} {qk}/{rk}: "
                f"{primary_call} != {recomputed_call}"
            )
    elif primary_call == "NONCONTACT_CANDIDATE_CHAIN":
        if q_contacts != 0:
            raise AuditError(f"NONCONTACT_CANDIDATE_CHAIN requires zero query contacts for {pair_id}")
    else:
        raise AuditError(f"unsupported primary call in frozen evidence: {primary_call}")
    legacy_call = row["legacy_call"]
    if legacy_call and legacy_call not in VALID_POSITION_CALLS:
        raise AuditError(f"invalid legacy_call for {pair_id}: {legacy_call}")
    _parse_float_strict(
        row["legacy_pocket_overlap"], f"{pair_id} legacy_pocket_overlap", allow_empty=True
    )
    _parse_int_strict(
        row["n_resolved_ca_pairs"], f"{pair_id} n_resolved_ca_pairs", allow_empty=True
    )
    _parse_float_strict(
        row["ca_rmsd_angstrom"], f"{pair_id} ca_rmsd_angstrom", allow_empty=True
    )
    _parse_float_strict(
        row["alignment_fraction_resolved"],
        f"{pair_id} alignment_fraction_resolved",
        allow_empty=True,
    )
    _parse_float_strict(
        row["fraction_ca_within_5A"], f"{pair_id} fraction_ca_within_5A", allow_empty=True
    )
    _parse_int_strict(row["n_both_contact"], f"{pair_id} n_both_contact", allow_empty=True)
    if primary_call.startswith("UNKNOWN") or primary_call == "UNRESOLVED_DATA":
        if not row["position_reason"]:
            raise AuditError(f"unknown position lacks reason for {pair_id}")
    if chain_ambiguous and primary_call != "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS":
        raise AuditError(f"chain_pairing_ambiguous without matching call for {pair_id}")
    return {
        "query_site_key": qk,
        "reference_site_key": rk,
        "selected_for_primary": selected_for_primary,
        "site_scope": row["site_scope"],
        "gate_pass": gate_pass,
        "primary_call": primary_call,
        "position_status": position_status,
        "query_contact_count": int(q_contacts),
        "reference_contact_count": int(r_contacts),
        "query_contact_residues": row["query_contact_residues"],
        "reference_contact_residues": row["reference_contact_residues"],
        "primary_pocket_overlap": overlap_value,
        "domain_structurally_supported": domain_value,
        "ca_rmsd_angstrom": _parse_float_strict(
            row["ca_rmsd_angstrom"], f"{pair_id} ca_rmsd_angstrom", allow_empty=True
        ),
        "reported_gate_pass": gate_pass,
        "site_scope_check": expected_scope,
    }


def _pair_status_from_selected(
    pre_row: Mapping[str, Any],
    selected_calls: Sequence[str],
    selected_counts: Mapping[str, int],
) -> tuple[str, str, str]:
    """Recompute pair status/call/label from selected position calls and frozen counts."""
    q_sites = len(pre_row["query_site_keys"])
    r_sites = len(pre_row["reference_site_keys"])
    q_status = (
        "OK_UNIQUE_POSITION"
        if q_sites == 1
        else (
            "OK_ANNOTATED_UNIQUE"
            if selected_counts["query"] == 1
            and int(pre_row.get("query_annotation_count", 0)) > 0
            else "MULTI_POSITION_PENDING"
        )
    )
    r_status = (
        "OK_UNIQUE_POSITION"
        if r_sites == 1
        else (
            "OK_ANNOTATED_UNIQUE"
            if selected_counts["reference"] == 1
            and int(pre_row.get("reference_annotation_count", 0)) > 0
            else "MULTI_POSITION_PENDING"
        )
    )
    uniform = len(set(selected_calls)) == 1 and bool(selected_calls)
    q_out = (
        ("OK_MULTI_POSITION_STABLE" if uniform else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION")
        if q_status == "MULTI_POSITION_PENDING"
        else q_status
    )
    r_out = (
        ("OK_MULTI_POSITION_STABLE" if uniform else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION")
        if r_status == "MULTI_POSITION_PENDING"
        else r_status
    )
    pending = "MULTI_POSITION_PENDING" in {q_status, r_status}
    if q_out.startswith("UNKNOWN"):
        status = q_out
    elif r_out.startswith("UNKNOWN"):
        status = r_out
    elif pending:
        status = "OK_MULTI_POSITION_STABLE" if uniform else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    else:
        status = q_out
    distinct = {c for c in selected_calls if c}
    domain_hit = any(
        c not in {"NO_DOMAIN_HIT", "NONCONTACT_CANDIDATE_CHAIN"} for c in selected_calls
    )
    if status.startswith("UNKNOWN"):
        call = "UNRESOLVED_DATA" if domain_hit else "NO_DOMAIN_HIT"
    elif len(distinct) == 1:
        call = next(iter(distinct))
    elif not selected_calls:
        call = "UNRESOLVED_DATA" if domain_hit else "NO_DOMAIN_HIT"
    else:
        call = "UNRESOLVED_DATA"
    return status, call, observed_primary_label(status, call)


def _recompute_from_ledgers(
    pre_reg: Mapping[str, Any],
    pair_rows: Sequence[Mapping[str, str]],
    position_rows: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    """Independently recompute positions, pair calls/gates, and summary from the TSV ledgers."""
    roster = pre_reg["panel_roster"]
    pre_by_pair = {r["pair_id"]: r for r in roster}
    if len(pair_rows) != EXPECTED_PAIR_COUNT:
        raise AuditError(f"pair row count mismatch: {len(pair_rows)}")
    if len(position_rows) != EXPECTED_SITE_COMBINATION_COUNT:
        raise AuditError(f"position row count mismatch: {len(position_rows)}")
    pair_by_id: dict[str, Mapping[str, str]] = {}
    for row in pair_rows:
        pid = row.get("pair_id", "")
        if not pid or pid not in pre_by_pair:
            raise AuditError(f"unknown pair_id in pair_results.tsv: {pid!r}")
        if pid in pair_by_id:
            raise AuditError(f"duplicate pair row: {pid}")
        pair_by_id[pid] = row
    if set(pair_by_id) != set(pre_by_pair):
        raise AuditError("pair_results.tsv pair set differs from frozen pre-registration")
    pos_by_pair_key: dict[tuple[str, str, str], Mapping[str, str]] = {}
    for row in position_rows:
        key = (row.get("pair_id", ""), row.get("query_site_key", ""), row.get("reference_site_key", ""))
        if key[0] not in pre_by_pair:
            raise AuditError(f"position row for unknown pair: {key[0]!r}")
        if key in pos_by_pair_key:
            raise AuditError(f"duplicate position row key: {key}")
        pos_by_pair_key[key] = row
    derived_positions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    derived_pairs: dict[str, dict[str, Any]] = {}
    for pre_row in roster:
        pid = pre_row["pair_id"]
        qkeys = list(pre_row["query_site_keys"])
        rkeys = list(pre_row["reference_site_keys"])
        selected_keys, selected_counts, _, _ = _derive_selected_sites(pre_reg, pre_row)
        for qi, qk in enumerate(qkeys, start=1):
            for ri, rk in enumerate(rkeys, start=1):
                pos_key = (pid, qk, rk)
                if pos_key not in pos_by_pair_key:
                    raise AuditError(f"missing position row: {pid} {qk}/{rk}")
                derived = _verify_position_row_types(
                    pre_row,
                    pos_by_pair_key[pos_key],
                    qk,
                    rk,
                    f"{pid}:Q{qi}xR{ri}",
                    selected_keys,
                )
                derived_positions[pid].append(derived)
        selected_positions = [p for p in derived_positions[pid] if p["selected_for_primary"]]
        selected_calls = [p["primary_call"] for p in selected_positions]
        status, call, label = _pair_status_from_selected(
            pre_row, selected_calls, selected_counts
        )
        raw_pair = pair_by_id[pid]
        if raw_pair["panel_id"] != PANEL_ID:
            raise AuditError(f"pair panel_id mismatch for {pid}")
        for field in (
            "group",
            "pair_type",
            "query_pdb",
            "reference_pdb",
            "query_chain",
            "reference_chain",
            "query_target_ligand_ccd",
            "reference_target_ligand_ccd",
            "expected_primary_call",
            "success_rule_id",
        ):
            if raw_pair[field] != str(pre_row[field]):
                raise AuditError(f"pair {field} mismatch for {pid}")
        for field in ("query_sequence_length", "reference_sequence_length"):
            value = _parse_int_strict(raw_pair[field], f"{pid} {field}")
            if value != int(pre_row[field]):
                raise AuditError(f"pair {field} mismatch for {pid}")
        total_combos = int(pre_row["query_site_count"]) * int(pre_row["reference_site_count"])
        for field in (
            "query_site_count",
            "reference_site_count",
            "site_combinations_total",
            "site_combinations_evaluated",
        ):
            value = _parse_int_strict(raw_pair[field], f"{pid} {field}")
            expected_value = int(pre_row[field]) if field in {"query_site_count", "reference_site_count"} else total_combos
            if value != expected_value:
                raise AuditError(f"pair {field} mismatch for {pid}")
        selected_count = _parse_int_strict(
            raw_pair["selected_site_combination_count"],
            f"{pid} selected_site_combination_count",
        )
        if selected_count != len(selected_positions):
            raise AuditError(f"pair selected_site_combination_count mismatch for {pid}")
        reported_calls = _parse_json_list(raw_pair["selected_site_calls"], f"{pid} selected_site_calls")
        if reported_calls != selected_calls or any(not isinstance(c, str) for c in reported_calls):
            raise AuditError(f"pair selected_site_calls mismatch for {pid}")
        if raw_pair["observed_status"] != status:
            raise AuditError(
                f"pair observed_status recomputation mismatch for {pid}: "
                f"{raw_pair['observed_status']} != {status}"
            )
        if raw_pair["observed_call"] != call:
            raise AuditError(
                f"pair observed_call recomputation mismatch for {pid}: "
                f"{raw_pair['observed_call']} != {call}"
            )
        if raw_pair["observed_primary_label"] != label:
            raise AuditError(
                f"pair observed_primary_label recomputation mismatch for {pid}: "
                f"{raw_pair['observed_primary_label']} != {label}"
            )
        if raw_pair["frozen_baseline_preserved"] != "True":
            raise AuditError(f"pair frozen_baseline_preserved is not True for {pid}")
        gate_bool = _parse_bool_strict(raw_pair["gate_pass"], f"{pid} gate_pass")
        gate = compute_pair_gate(
            pair_id=pid,
            expected_primary_call=pre_row["expected_primary_call"],
            success_rule_id=pre_row["success_rule_id"],
            observed_primary_label_value=label,
            current_status=status,
            current_call=call,
            selected_calls=selected_calls,
            candidates=derived_positions[pid],
            expected_site_combinations=total_combos,
        )
        if gate_bool != bool(gate["gate_pass"]):
            raise AuditError(
                f"pair gate recomputation mismatch for {pid}: {gate_bool} != {gate['gate_pass']}"
            )
        for pos in derived_positions[pid]:
            if pos["reported_gate_pass"] != gate_bool:
                raise AuditError(f"position gate_pass disagrees with recomputed pair gate for {pid}")
        max_q = max((p["query_contact_count"] for p in selected_positions), default=0)
        max_r = max((p["reference_contact_count"] for p in selected_positions), default=0)
        if _parse_int_strict(raw_pair["selected_max_query_contacts"], f"{pid} selected_max_query_contacts") != max_q:
            raise AuditError(f"selected_max_query_contacts mismatch for {pid}")
        if _parse_int_strict(raw_pair["selected_max_reference_contacts"], f"{pid} selected_max_reference_contacts") != max_r:
            raise AuditError(f"selected_max_reference_contacts mismatch for {pid}")
        q_residues = " || ".join(
            sorted({p["query_contact_residues"] for p in selected_positions if p["query_contact_residues"]})
        )
        r_residues = " || ".join(
            sorted({p["reference_contact_residues"] for p in selected_positions if p["reference_contact_residues"]})
        )
        if raw_pair["selected_query_contact_residues"] != q_residues:
            raise AuditError(f"selected_query_contact_residues mismatch for {pid}")
        if raw_pair["selected_reference_contact_residues"] != r_residues:
            raise AuditError(f"selected_reference_contact_residues mismatch for {pid}")
        overlaps = [
            float(p["primary_pocket_overlap"])
            for p in selected_positions
            if p["primary_pocket_overlap"] is not None
        ]
        reported_overlaps = _parse_json_list(raw_pair["selected_pocket_overlaps"], f"{pid} selected_pocket_overlaps")
        if len(reported_overlaps) != len(overlaps) or any(
            abs(float(a) - b) > 1e-12 for a, b in zip(reported_overlaps, overlaps)
        ):
            raise AuditError(f"selected_pocket_overlaps mismatch for {pid}")
        rmsds = [
            float(p["ca_rmsd_angstrom"])
            for p in selected_positions
            if p["ca_rmsd_angstrom"] is not None
        ]
        reported_min_rmsd = _parse_float_strict(
            raw_pair["selected_ca_rmsd_min"], f"{pid} selected_ca_rmsd_min", allow_empty=True
        )
        expected_min_rmsd = min(rmsds) if rmsds else None
        if (expected_min_rmsd is None) != (reported_min_rmsd is None) or (
            expected_min_rmsd is not None
            and abs(float(reported_min_rmsd) - expected_min_rmsd) > 1e-12
        ):
            raise AuditError(f"selected_ca_rmsd_min mismatch for {pid}")
        domain_hit = any(
            c not in {"NO_DOMAIN_HIT", "NONCONTACT_CANDIDATE_CHAIN"} for c in selected_calls
        )
        if _parse_bool_strict(raw_pair["domain_hit"], f"{pid} domain_hit") != domain_hit:
            raise AuditError(f"domain_hit mismatch for {pid}")
        for field in ("alignment_fident", "alignment_evalue", "alignment_bits"):
            _parse_float_strict(raw_pair[field], f"{pid} {field}", allow_empty=True)
        for field in (
            "alignment_alnlen",
            "alignment_qstart",
            "alignment_qend",
            "alignment_tstart",
            "alignment_tend",
            "alignment_original_rows",
            "alignment_qualifying_rows",
            "alignment_extended_rows",
            "alignment_extended_matching_rows",
        ):
            _parse_int_strict(raw_pair[field], f"{pid} {field}", allow_empty=True)
        if raw_pair["alignment_fident"] == "":
            for field in (
                "alignment_alnlen",
                "alignment_qstart",
                "alignment_qend",
                "alignment_tstart",
                "alignment_tend",
                "alignment_evalue",
                "alignment_bits",
            ):
                if raw_pair[field] != "":
                    raise AuditError(f"partial alignment metrics for {pid}: {field}")
        original_rows = int(raw_pair["alignment_original_rows"] or 0)
        qualifying_rows = int(raw_pair["alignment_qualifying_rows"] or 0)
        extended_rows = int(raw_pair["alignment_extended_rows"] or 0)
        matching_rows = int(raw_pair["alignment_extended_matching_rows"] or 0)
        if qualifying_rows > original_rows or matching_rows > extended_rows:
            raise AuditError(f"inconsistent alignment row counts for {pid}")
        derived_pairs[pid] = {
            "pair_id": pid,
            "query_pdb": pre_row["query_pdb"],
            "reference_pdb": pre_row["reference_pdb"],
            "group": pre_row["group"],
            "expected_primary_call": pre_row["expected_primary_call"],
            "observed_primary_label": label,
            "observed_status": status,
            "observed_call": call,
            "gate_pass": gate_bool,
            "selected_site_calls": selected_calls,
            "selected_ca_rmsd_min": expected_min_rmsd,
            "alignment_fident": raw_pair["alignment_fident"] or None,
            "alignment_alnlen": raw_pair["alignment_alnlen"] or None,
            "unresolved_reason": raw_pair["unresolved_reason"] or None,
        }
    pair_order = [r["pair_id"] for r in roster]
    overall = {
        "denominator": len(derived_pairs),
        "pass_count": sum(1 for d in derived_pairs.values() if d["gate_pass"]),
        "failed_pair_ids": [pid for pid in pair_order if not derived_pairs[pid]["gate_pass"]],
        "expected_denominator": EXPECTED_PAIR_COUNT,
    }
    by_group: dict[str, dict[str, Any]] = {}
    for group in sorted(EXPECTED_GROUP_COUNTS):
        group_pair_ids = [pid for pid in pair_order if derived_pairs[pid]["group"] == group]
        failed = [pid for pid in group_pair_ids if not derived_pairs[pid]["gate_pass"]]
        by_group[group] = {
            "denominator": len(group_pair_ids),
            "pass_count": len(group_pair_ids) - len(failed),
            "failed_pair_ids": failed,
            "expected_count": EXPECTED_GROUP_COUNTS[group],
        }
    pos_status_counts: dict[str, int] = defaultdict(int)
    selected_status_counts: dict[str, int] = defaultdict(int)
    for pid in pair_order:
        for pos in derived_positions[pid]:
            pos_status_counts[pos["position_status"]] += 1
            if pos["selected_for_primary"]:
                selected_status_counts[pos["position_status"]] += 1
    unknown_details = [
        {
            "pair_id": derived_pairs[pid]["pair_id"],
            "query_pdb": derived_pairs[pid]["query_pdb"],
            "reference_pdb": derived_pairs[pid]["reference_pdb"],
            "expected_primary_call": derived_pairs[pid]["expected_primary_call"],
            "observed_primary_label": derived_pairs[pid]["observed_primary_label"],
            "observed_status": derived_pairs[pid]["observed_status"],
            "observed_call": derived_pairs[pid]["observed_call"],
            "gate_pass": derived_pairs[pid]["gate_pass"],
            "selected_site_calls": derived_pairs[pid]["selected_site_calls"],
            "selected_ca_rmsd_min": derived_pairs[pid]["selected_ca_rmsd_min"],
            "alignment_fident": derived_pairs[pid]["alignment_fident"],
            "alignment_alnlen": derived_pairs[pid]["alignment_alnlen"],
            "unresolved_reason": derived_pairs[pid]["unresolved_reason"],
        }
        for pid in pair_order
        if (
            not derived_pairs[pid]["gate_pass"]
            or str(derived_pairs[pid]["observed_primary_label"]).startswith("UNKNOWN")
        )
    ]
    if overall["pass_count"] != EXPECTED_PASS_COUNT:
        raise AuditError(f"recomputed overall pass count mismatch: {overall['pass_count']} != {EXPECTED_PASS_COUNT}")
    if overall["failed_pair_ids"] != EXPECTED_FAILED_PAIR_IDS:
        raise AuditError(f"recomputed failed_pair_ids mismatch: {overall['failed_pair_ids']}")
    exact_label_matches = sum(
        1 for pid in pair_order
        if derived_pairs[pid]["observed_primary_label"] == derived_pairs[pid]["expected_primary_call"]
    )
    if exact_label_matches != EXPECTED_EXACT_LABEL_MATCH_COUNT:
        raise AuditError(f"recomputed exact label match count mismatch: {exact_label_matches}")
    return {
        "derived_pairs": derived_pairs,
        "derived_positions": derived_positions,
        "overall": overall,
        "by_group": by_group,
        "position_status_counts": dict(pos_status_counts),
        "selected_position_status_counts": dict(selected_status_counts),
        "unknown_or_failed_details": unknown_details,
        "exact_label_matches": exact_label_matches,
    }


def verify_committed_provenance(evidence_dir: Path | str = EVIDENCE_DIR) -> dict[str, Any]:
    """Bind evidence bytes to the committed Stage 2.5.4 submission commit/tree."""
    ev = Path(evidence_dir)
    git_dir = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "--git-dir"],
        capture_output=True,
        text=True,
        check=False,
    )
    if git_dir.returncode != 0:
        manifest = ev / "sha256_manifest.json"
        if not manifest.exists() or sha256_file(manifest) != SUBMISSION_MANIFEST_SHA256:
            raise AuditError("cannot verify committed evidence provenance and manifest hash differs")
        return {
            "git_verified": False,
            "manifest_sha256": SUBMISSION_MANIFEST_SHA256,
            "files_verified": 0,
        }
    for commit in (PRE_REGISTRATION_COMMIT, SUBMISSION_COMMIT):
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--verify", f"{commit}^{{commit}}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0 or proc.stdout.strip() != commit:
            raise AuditError(f"required frozen commit unavailable or altered: {commit}")
    anc = subprocess.run(
        [
            "git",
            "-C",
            str(ROOT),
            "merge-base",
            "--is-ancestor",
            PRE_REGISTRATION_COMMIT,
            SUBMISSION_COMMIT,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if anc.returncode != 0:
        raise AuditError("pre-registration commit is not an ancestor of submission commit")
    rel_dir = EVIDENCE_DIR.resolve().relative_to(ROOT.resolve()).as_posix()
    tree_proc = subprocess.run(
        ["git", "-C", str(ROOT), "ls-tree", "-r", "-z", SUBMISSION_COMMIT, "--", rel_dir],
        capture_output=True,
        check=False,
    )
    if tree_proc.returncode != 0:
        raise AuditError("cannot list committed Stage 2.5.4 evidence tree")
    committed: dict[str, str] = {}
    for record in tree_proc.stdout.split(b"\0"):
        if not record:
            continue
        meta, raw_path = record.split(b"\t", 1)
        mode, obj_type, blob_sha = meta.decode("ascii").split()
        if obj_type != "blob":
            raise AuditError(f"non-blob committed evidence entry: {raw_path!r}")
        path_str = raw_path.decode("utf-8")
        prefix = rel_dir + "/"
        if not path_str.startswith(prefix):
            raise AuditError(f"unexpected committed evidence path: {path_str}")
        name = path_str[len(prefix):]
        if "/" in name:
            raise AuditError(f"unexpected nested committed evidence path: {name}")
        if name in committed:
            raise AuditError(f"duplicate committed evidence entry: {name}")
        committed[name] = blob_sha
    actual_files = {p.name for p in ev.iterdir() if p.is_file() and not p.name.endswith(".tmp")}
    if actual_files != set(committed):
        raise AuditError(
            f"evidence file set mismatch vs commit: "
            f"missing={sorted(set(committed) - actual_files)}, "
            f"extra={sorted(actual_files - set(committed))}"
        )
    for name, blob_sha in sorted(committed.items()):
        blob_proc = subprocess.run(
            ["git", "-C", str(ROOT), "cat-file", "blob", blob_sha],
            capture_output=True,
            check=False,
        )
        if blob_proc.returncode != 0:
            raise AuditError(f"cannot read committed blob for {name}")
        actual = (ev / name).read_bytes()
        if actual != blob_proc.stdout:
            raise AuditError(f"committed provenance mismatch for evidence file: {name}")
    return {
        "git_verified": True,
        "pre_registration_commit": PRE_REGISTRATION_COMMIT,
        "submission_commit": SUBMISSION_COMMIT,
        "files_verified": len(committed),
    }


def verify_only(evidence_dir: Path | str = EVIDENCE_DIR) -> dict[str, Any]:
    """Independently verify hashes/provenance, 96 positions, 17 pair verdicts, and summary."""
    ev = Path(evidence_dir)
    manifest_ok = verify_sha256_manifest(ev)
    provenance = verify_committed_provenance(ev)
    pre_path = ev / "pre_registration.json"
    if sha256_file(pre_path) != PRE_REGISTRATION_SHA256:
        raise AuditError("pre-registration SHA mismatch in evidence directory")
    pre_reg = load_pre_registration(pre_path)
    protocol_sha = sha256_file(ev / "SELECTION_PROTOCOL.ko.md")
    if protocol_sha != PROTOCOL_SHA256:
        raise AuditError("protocol SHA mismatch in evidence directory")
    pair_rows = read_tsv_strict(ev / "pair_results.tsv", PAIR_RESULT_COLUMNS)
    position_rows = read_tsv_strict(ev / "position_results.tsv", POSITION_RESULT_COLUMNS)
    completeness = verify_pair_and_position_completeness(pre_reg, pair_rows, position_rows)
    recomputed = _recompute_from_ledgers(pre_reg, pair_rows, position_rows)
    summary = read_json(ev / "panel_summary.json")
    baseline = verify_old_baseline_preserved(pre_reg)
    if not baseline["preserved"]:
        raise AuditError("legacy baseline not preserved")
    if summary.get("schema_id") != SCHEMA_ID or summary.get("panel_id") != PANEL_ID:
        raise AuditError("summary schema/panel id mismatch")
    try:
        generated = datetime.fromisoformat(str(summary.get("generated_at_utc", "")).replace("Z", "+00:00"))
    except ValueError as exc:
        raise AuditError("summary generated_at_utc is not ISO-8601") from exc
    if generated.tzinfo is None:
        raise AuditError("summary generated_at_utc lacks timezone")
    prior_ref_pdbs = sorted(
        p for p, v in pre_reg["sequence_overlap_audit"].items()
        if v["prior_reference_fasta_exact_matches"]
    )
    prior_alt_q_pdbs = sorted(
        p for p, v in pre_reg["sequence_overlap_audit"].items()
        if v["prior_alt_query_hash_exact_match"]
    )
    prior_alt_r_pdbs = sorted(
        p for p, v in pre_reg["sequence_overlap_audit"].items()
        if v["prior_alt_reference_hash_exact_match"]
    )
    old31_exact = {
        p: v["old31_control_exact_matches"]
        for p, v in pre_reg["sequence_overlap_audit"].items()
        if v["old31_control_exact_matches"]
    }
    expected_independence = {
        k: pre_reg["independence_audit"][k]
        for k in (
            "old31_unique_pdbs",
            "old31_pdb_overlap",
            "domain_review_97_pdb_overlap",
            "strict277_pdb_overlap",
            "all573_pdb_overlap",
            "prior_alt_pdb_overlap",
            "prior_local_cif_files_scanned",
            "prior_local_cif_pdb_overlap",
            "prior_reference_fasta_sequences",
            "old31_pair_count",
            "candidate_PDB_pair_overlap_with_old31_pairs",
        )
    }
    ligand_overlap = dict(pre_reg["ligand_overlap_audit"])
    ligand_overlap["target_ccd_overlap_with_old31"] = ligand_overlap.get(
        "direct_target_ccd_overlap_with_old31", []
    )
    expected_mmseqs = {
        "path": str(old.MMSEQS_BIN),
        "sha256": old.MMSEQS_SHA,
        "threads": old.MMSEQS_THREADS,
    }
    expected_summary = {
        "schema_id": SCHEMA_ID,
        "panel_id": PANEL_ID,
        "branch": pre_reg["branch"],
        "start_head": START_HEAD,
        "pre_registration_commit": PRE_REGISTRATION_COMMIT,
        "pre_registration_sha256": PRE_REGISTRATION_SHA256,
        "protocol_sha256": PROTOCOL_SHA256,
        "overall": recomputed["overall"],
        "by_group": recomputed["by_group"],
        "counts": pre_reg["counts"],
        "completeness": completeness,
        "position_status_counts": recomputed["position_status_counts"],
        "selected_position_status_counts": recomputed["selected_position_status_counts"],
        "unknown_or_failed_details": recomputed["unknown_or_failed_details"],
        "legacy_baseline": baseline,
        "frozen_inputs_verified": len(pre_reg["frozen_inputs"]),
        "independence": expected_independence,
        "sequence_overlaps": {
            "prior_reference_exact_pdbs": prior_ref_pdbs,
            "prior_alt_query_exact_pdbs": prior_alt_q_pdbs,
            "prior_alt_reference_exact_pdbs": prior_alt_r_pdbs,
            "old31_exact_pdbs": old31_exact,
        },
        "ligand_overlap": ligand_overlap,
        "literature_overlaps": pre_reg["literature_overlap_audit"],
        "mmseqs": expected_mmseqs,
        "frozen_inputs_count": len(pre_reg["frozen_inputs"]),
        "legacy_control_denominator_preserved": 31,
        "legacy_pass_count_preserved": EXPECTED_OLD31_PASS,
        "legacy_failed_pair_ids_preserved": sorted(EXPECTED_OLD31_FAILED),
        "w3_contract_file": "w3_column_contract.json",
        "pre_registration_file": "pre_registration.json",
        "protocol_file": "SELECTION_PROTOCOL.ko.md",
        "report_file": "REPORT.ko.md",
    }
    for key, expected_value in expected_summary.items():
        if summary.get(key) != expected_value:
            raise AuditError(f"summary field mismatch after independent recomputation: {key}")
    alignment_cache = summary.get("alignment_cache")
    if not isinstance(alignment_cache, dict) or set(alignment_cache) != {
        r["pair_id"] for r in pre_reg["panel_roster"]
    }:
        raise AuditError("summary alignment_cache pair set mismatch")
    pair_row_by_id = {r["pair_id"]: r for r in pair_rows}
    for pid, cache_row in sorted(alignment_cache.items()):
        if not isinstance(cache_row, dict):
            raise AuditError(f"alignment_cache entry is not an object for {pid}")
        expected_keys = {
            "original_rows",
            "qualifying_rows",
            "extended_rows",
            "matching_extended_rows",
            "original_tsv_sha256",
            "extended_tsv_sha256",
        }
        if set(cache_row) != expected_keys:
            raise AuditError(f"alignment_cache schema mismatch for {pid}")
        for cache_field, pair_field in (
            ("original_rows", "alignment_original_rows"),
            ("qualifying_rows", "alignment_qualifying_rows"),
            ("extended_rows", "alignment_extended_rows"),
            ("matching_extended_rows", "alignment_extended_matching_rows"),
        ):
            if int(cache_row[cache_field]) != int(pair_row_by_id[pid][pair_field]):
                raise AuditError(f"alignment_cache count mismatch for {pid}/{cache_field}")
        for digest_field in ("original_tsv_sha256", "extended_tsv_sha256"):
            digest = cache_row[digest_field]
            if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", str(digest)):
                raise AuditError(f"alignment_cache invalid SHA-256 for {pid}/{digest_field}")
    # Check canonical W3 columns are present in the TSV header.
    header = list(position_rows[0].keys()) if position_rows else []
    missing_cols = [c for c in W3_POSITION_COLUMNS if c not in header]
    if missing_cols:
        raise AuditError(f"W3 required columns missing: {missing_cols}")
    contract = read_json(ev / "w3_column_contract.json")
    if contract.get("panel_id") != PANEL_ID or contract.get("position_columns_required_for_w3") != W3_POSITION_COLUMNS:
        raise AuditError("W3 column contract mismatch")
    if contract != build_w3_contract(summary):
        raise AuditError("W3 column contract does not match recomputed summary")
    if (ev / "w3_column_contract.md").read_text(encoding="utf-8") != build_w3_contract_md(contract):
        raise AuditError("W3 column markdown contract mismatch")
    # Evidence size guard (< 2 MiB for committed JSON artifacts by design).
    for p in ev.glob("*.json"):
        if p.stat().st_size >= 2 * 1024 * 1024:
            raise AuditError(f"evidence JSON too large (>=2 MiB): {p.name}")
    return {
        "verified": True,
        "manifest": manifest_ok,
        "provenance": provenance,
        "completeness": completeness,
        "recomputed": {
            "pair_count": len(recomputed["derived_pairs"]),
            "position_count": sum(len(v) for v in recomputed["derived_positions"].values()),
            "pass_count": recomputed["overall"]["pass_count"],
            "failed_pair_ids": recomputed["overall"]["failed_pair_ids"],
            "exact_label_matches": recomputed["exact_label_matches"],
        },
        "summary": summary,
        "legacy_baseline": baseline,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", default=str(WORK_DIR))
    parser.add_argument("--evidence-dir", default=str(EVIDENCE_DIR))
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args(argv)
    if args.verify_only:
        result = verify_only(args.evidence_dir)
        print(json.dumps({
            "verified": result["verified"],
            "pair_count": result["completeness"]["pair_count"],
            "position_count": result["completeness"]["position_count"],
            "gate_pass": result["summary"]["overall"]["pass_count"],
            "gate_denominator": result["summary"]["overall"]["denominator"],
            "legacy_pass": result["legacy_baseline"]["legacy_pass_count"],
            "legacy_denominator": result["legacy_baseline"]["legacy_panel_count"],
            "manifest_files": result["manifest"]["file_count"],
        }, ensure_ascii=False, indent=1))
        return 0
    result = run_audit(work_dir=args.work_dir, evidence_dir=args.evidence_dir)
    summary = result["summary"]
    print(json.dumps({
        "panel_id": summary["panel_id"],
        "overall": summary["overall"],
        "by_group": summary["by_group"],
        "position_status_counts": summary["position_status_counts"],
        "manifest_files": result["manifest"]["file_count"],
        "evidence_dir": path_label(args.evidence_dir),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
