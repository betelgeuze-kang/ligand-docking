#!/usr/bin/env python3
"""Stage 2.5.5 W2 P1-01 independent multi-position panel + ambiguity analysis.

Evaluates the frozen pre-registered Stage 2.5.5 panel using the frozen
Stage 2.5.3 site/parser logic and Stage 2.5 legacy evaluator.  It preserves
the old 31-control and Stage 2.5.4 17-pair denominators and failures, reports
A_01/A_02 ambiguity-failure root causes without changing thresholds, and
verifies manifest/provenance/semantic consistency independently.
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

import step11_w2_archive as archive  # noqa: E402
import step11_stage2_5_4_w2_independent_control_panel as s4  # noqa: E402

PANEL_ID = "stage2_5_5_w2_independent_multiposition_v1"
SCHEMA_ID = "betelgeuze.step11_stage2_5_5_w2_independent_panel_audit/1.0.0"
PRE_REG_SCHEMA_ID = "betelgeuze.step11_stage2_5_5_w2_independent_panel_preregistration/1.0.0"
AMBIGUITY_SCHEMA_ID = "betelgeuze.step11_stage2_5_5_w2_ambiguity_failure_analysis/1.0.0"
W3_SCHEMA_ID = "betelgeuze.step11_stage2_5_5_w2_w3_column_contract/1.0.0"
EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2"
WORK_DIR = Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5_5/w2"))
OLD_EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2"
OLD_ENGINE_EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w2"
PRE_REGISTRATION_PATH = EVIDENCE_DIR / "pre_registration.json"
PROTOCOL_PATH = EVIDENCE_DIR / "SELECTION_PROTOCOL.ko.md"
PRE_REGISTRATION_SHA256 = "0e5daf5238b325b59cf54f610d47606be7395f7ea1591aace096a5614880726a"
PROTOCOL_SHA256 = "038fb6e11eb9d308bd422fb2bcbe098a687c3b93c55f2e331057546a6b43b33f"
PRE_REGISTRATION_COMMIT = "0f0bd68e70b773014c40ff54db65a6381bfcd534"
P0_HARDENING_COMMIT = "0d35be86ec07d0b33ed81b65d877130661ed29fe"
START_HEAD = "efa60c2cb9629246a4b1e3166315144e0d83d77e"
OLD_S254_PRE_REGISTRATION_COMMIT = "596293125b88d5c46addaefa9190f5da27f7fdc7"
OLD_S254_SUBMISSION_COMMIT = "efa60c2cb9629246a4b1e3166315144e0d83d77e"

EXPECTED_PAIR_COUNT = 17
EXPECTED_UNIQUE_PDB_COUNT = 21
EXPECTED_SITE_COMBINATION_COUNT = 134
EXPECTED_GROUP_COUNTS = {
    "multiposition_positive_site_matched": 5,
    "multiposition_positive_annotation_selected": 1,
    "multiposition_positive_cross_ligand": 2,
    "annotation_selected_unique_site_positive": 1,
    "single_position_positive": 1,
    "ambiguous_multi_position": 2,
    "domain_matched_pocket_discordant_negative": 3,
    "nonhomolog_negative": 2,
}
EXPECTED_OLD31_PASS = 27
EXPECTED_OLD31_FAILED = {"P_02", "P_03", "N_10", "N_15"}
EXPECTED_PRIOR17_PASS = 13
EXPECTED_PRIOR17_FAILED = ["S_03", "A_01", "A_02", "N_03"]
EXPECTED_PRIOR17_EXACT_LABEL_MATCHES = 12

CONTACT_CUTOFF_ANGSTROM = 5.0
POCKET_RADIUS_ANGSTROM = 3.0
DOMAIN_MIN_ALIGNED_RESIDUES = 50
DOMAIN_MIN_IDENTITY = 0.30
MAX_CA_RMSD = 4.0
MIN_CA_WITHIN5_FRACTION = 0.60
MIN_ALIGNED_FRACTION = 0.50
OVERLAP_SUPPORTED = 0.50
OVERLAP_PARTIAL = 0.20

PAIR_RESULT_COLUMNS = s4.PAIR_RESULT_COLUMNS
POSITION_RESULT_COLUMNS = s4.POSITION_RESULT_COLUMNS
W3_POSITION_COLUMNS = s4.W3_POSITION_COLUMNS
VALID_POSITION_CALLS = s4.VALID_POSITION_CALLS
DOMAIN_CLASSIFICATION_CALLS = s4.DOMAIN_CLASSIFICATION_CALLS


class AuditError(RuntimeError):
    """Raised when Stage 2.5.5 audit invariants fail."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path | str) -> str:
    p = Path(path)
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path | str) -> Any:
    with Path(path).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path | str, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)


def write_tsv(path: Path | str, rows: Sequence[Mapping[str, Any]], fieldnames: Sequence[str]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(fieldnames), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            out = {}
            for key in fieldnames:
                value = row.get(key)
                if isinstance(value, (list, tuple, dict)):
                    out[key] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                elif isinstance(value, bool):
                    out[key] = "True" if value else "False"
                elif value is None:
                    out[key] = ""
                else:
                    out[key] = value
            writer.writerow(out)
    tmp.replace(p)


def read_tsv_strict(path: Path | str, expected_columns: Sequence[str]) -> list[dict[str, str]]:
    p = Path(path)
    if not p.exists():
        raise AuditError(f"missing TSV: {p}")
    with p.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if list(reader.fieldnames or []) != list(expected_columns):
            raise AuditError(f"TSV columns mismatch for {p}")
        return list(reader)


def serialize_row_for_tsv(row: Mapping[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in row.items():
        if isinstance(value, (list, tuple, dict)):
            out[key] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        elif isinstance(value, bool):
            out[key] = "True" if value else "False"
        elif value is None:
            out[key] = ""
        else:
            out[key] = str(value)
    return out


def path_label(path: Path | str) -> str:
    p = Path(path)
    try:
        return p.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def verify_frozen_inputs(entries: Iterable[Mapping[str, Any]]) -> None:
    s4.verify_frozen_inputs(
        {**item, "path": str(archive.transcript(ROOT))}
        if item["path"] == (archive.M55 / archive.TRANSCRIPT).as_posix() else item
        for item in entries
    )


def _check_prior_sequence_overlap(pre_reg: Mapping[str, Any]) -> None:
    roster = pre_reg.get("panel_roster")
    if not isinstance(roster, list):
        raise AuditError("pre-registration panel_roster missing")
    selected_pdbs = {r["query_pdb"] for r in roster} | {r["reference_pdb"] for r in roster}
    seq_audit = pre_reg.get("sequence_overlap_audit", {})
    for pdb in sorted(selected_pdbs):
        if pdb not in seq_audit:
            raise AuditError(f"sequence_overlap_audit missing selected PDB: {pdb}")
        row = seq_audit[pdb]
        if row.get("prior_reference_fasta_exact_matches"):
            raise AuditError(f"selected PDB matches prior reference FASTA: {pdb}")
        if row.get("prior_alt_query_hash_exact_match"):
            raise AuditError(f"selected PDB matches prior alt query hash: {pdb}")
        if row.get("prior_alt_reference_hash_exact_match"):
            raise AuditError(f"selected PDB matches prior alt reference hash: {pdb}")
        if row.get("old31_control_exact_match_count") != 0 or row.get("old31_control_exact_matches"):
            raise AuditError(f"selected PDB matches old31 control sequence: {pdb}")
    pool = pre_reg.get("candidate_pool_audit", {})
    if pool.get("selected_pdbs_all_sequence_nonmatching_prior_reference_alt_old31_prior17") is not True:
        raise AuditError("candidate pool sequence independence flag is not true")


def verify_pre_registration(data: Mapping[str, Any]) -> None:
    roster = data.get("panel_roster")
    if not isinstance(roster, list) or len(roster) != EXPECTED_PAIR_COUNT:
        raise AuditError(f"pre-registration must have {EXPECTED_PAIR_COUNT} pairs")
    pair_ids = [r.get("pair_id") for r in roster]
    if len(set(pair_ids)) != len(pair_ids):
        raise AuditError("duplicate pair_id in pre-registration")
    if any(not str(pid).startswith("M55_") for pid in pair_ids):
        raise AuditError("unexpected pair_id namespace in Stage 2.5.5 pre-registration")
    quadruples = [
        (r["query_pdb"], r["reference_pdb"], r["query_target_ligand_ccd"], r["reference_target_ligand_ccd"])
        for r in roster
    ]
    if len(set(quadruples)) != len(quadruples):
        raise AuditError("duplicate query/reference/CCD quadruple in pre-registration")
    pdbs = {r["query_pdb"] for r in roster} | {r["reference_pdb"] for r in roster}
    if len(pdbs) != EXPECTED_UNIQUE_PDB_COUNT:
        raise AuditError(f"expected {EXPECTED_UNIQUE_PDB_COUNT} unique PDBs, got {len(pdbs)}")
    groups: dict[str, int] = defaultdict(int)
    combos = 0
    q_sites = 0
    r_sites = 0
    for r in roster:
        groups[r["group"]] += 1
        combos += int(r["query_site_count"]) * int(r["reference_site_count"])
        q_sites += int(r["query_site_count"])
        r_sites += int(r["reference_site_count"])
        if len(r["query_site_keys"]) != int(r["query_site_count"]):
            raise AuditError(f"query_site_keys count mismatch for {r['pair_id']}")
        if len(r["reference_site_keys"]) != int(r["reference_site_count"]):
            raise AuditError(f"reference_site_keys count mismatch for {r['pair_id']}")
        if r["expected_primary_call"] not in {
            "SUPPORTED_DOMAIN_POCKET_OVERLAP",
            "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
            "NO_DOMAIN_HIT",
            "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        }:
            raise AuditError(f"invalid expected_primary_call for {r['pair_id']}")
        if r["success_rule_id"] not in s4.GATE_RULES:
            raise AuditError(f"unknown success_rule_id for {r['pair_id']}")
        if r.get("full_sequence_exact_match_to_prior_pools") is not False:
            raise AuditError(f"selected pair not marked sequence independent: {r['pair_id']}")
        if r.get("prior_pair_or_pdb_overlap") is not False:
            raise AuditError(f"selected pair not marked PDB/prior-pair independent: {r['pair_id']}")
    if dict(groups) != EXPECTED_GROUP_COUNTS:
        raise AuditError(f"group counts mismatch: {dict(groups)}")
    if combos != EXPECTED_SITE_COMBINATION_COUNT:
        raise AuditError(f"expected {EXPECTED_SITE_COMBINATION_COUNT} site combinations, got {combos}")
    if q_sites != 51 or r_sites != 45:
        raise AuditError(f"site inventory counts changed: q={q_sites}, r={r_sites}")
    counts = data.get("counts", {})
    if counts.get("pairs") != EXPECTED_PAIR_COUNT or counts.get("unique_pdbs") != EXPECTED_UNIQUE_PDB_COUNT:
        raise AuditError("pre-registration counts block mismatch")
    if counts.get("multi_position_site_combinations_total") != EXPECTED_SITE_COMBINATION_COUNT:
        raise AuditError("pre-registration combination count mismatch")
    indep = data.get("independence_audit", {})
    for key in (
        "old31_pdb_overlap",
        "prior17_panel_pdb_overlap",
        "domain_review_97_pdb_overlap",
        "strict277_pdb_overlap",
        "all573_pdb_overlap",
        "prior_alt_pdb_overlap",
        "prior_local_cif_pdb_overlap",
    ):
        if indep.get(key) != []:
            raise AuditError(f"pre-registration PDB overlap is not empty: {key}={indep.get(key)}")
    if indep.get("old31_pair_count") != 31 or indep.get("prior17_pair_count") != 17:
        raise AuditError("pre-registration prior denominators changed")
    if indep.get("candidate_PDB_pair_overlap_with_old31_or_prior17_pairs") != 0:
        raise AuditError("candidate pair overlap with old31/prior17 is nonzero")
    if indep.get("prior_reference_fasta_sequences") != 4775:
        raise AuditError("prior reference FASTA denominator changed")
    _check_prior_sequence_overlap(data)
    if "frozen_inputs" in data:
        verify_frozen_inputs(data["frozen_inputs"])


def load_pre_registration(path: Path | str = PRE_REGISTRATION_PATH) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise AuditError(f"missing pre-registration: {p}")
    actual_sha = sha256_file(p)
    if p.resolve() == PRE_REGISTRATION_PATH.resolve() and actual_sha != PRE_REGISTRATION_SHA256:
        raise AuditError(f"pre-registration SHA mismatch: {actual_sha} != {PRE_REGISTRATION_SHA256}")
    data = read_json(p)
    if data.get("schema_id") != PRE_REG_SCHEMA_ID:
        raise AuditError(f"unexpected pre-registration schema: {data.get('schema_id')}")
    if data.get("preregistration_status") != "FROZEN_BEFORE_EVALUATION":
        raise AuditError("pre-registration status is not FROZEN_BEFORE_EVALUATION")
    if data.get("panel_id") != PANEL_ID:
        raise AuditError(f"unexpected panel_id: {data.get('panel_id')}")
    verify_pre_registration(data)
    return data


def verify_old_baseline_preserved(data: Mapping[str, Any] | None = None) -> dict[str, Any]:
    old31 = s4.verify_old_baseline_preserved(data)
    old_summary = read_json(OLD_EVIDENCE_DIR / "panel_summary.json")
    overall = old_summary.get("overall", {})
    if (
        overall.get("denominator") != 17
        or overall.get("pass_count") != EXPECTED_PRIOR17_PASS
        or sorted(overall.get("failed_pair_ids", [])) != sorted(EXPECTED_PRIOR17_FAILED)
    ):
        raise AuditError("prior Stage2.5.4 17-pair decisions changed")
    old_s254 = old_summary.get("exact_label_matches")
    if old_s254 is not None and old_s254 != EXPECTED_PRIOR17_EXACT_LABEL_MATCHES:
        raise AuditError("prior Stage2.5.4 exact-label match count changed")
    pair_rows = read_tsv_strict(OLD_EVIDENCE_DIR / "pair_results.tsv", PAIR_RESULT_COLUMNS)
    exact_matches = sum(1 for r in pair_rows if r["observed_primary_label"] == r["expected_primary_call"])
    if exact_matches != EXPECTED_PRIOR17_EXACT_LABEL_MATCHES:
        raise AuditError(f"prior Stage2.5.4 pair_results label matches changed: {exact_matches}")
    return {
        "old31": old31,
        "prior17": {
            "denominator": 17,
            "pass_count": EXPECTED_PRIOR17_PASS,
            "failed_pair_ids": sorted(EXPECTED_PRIOR17_FAILED),
            "exact_label_matches": exact_matches,
            "preserved": True,
        },
        "legacy_panel_count": old31["legacy_panel_count"],
        "legacy_pass_count": old31["legacy_pass_count"],
        "legacy_fail_count": old31["legacy_fail_count"],
        "legacy_failed_pair_ids": old31["legacy_failed_pair_ids"],
        "old13_count": old31["old13_count"],
        "new9_count": old31["new9_count"],
        "fresh9_count": old31["fresh9_count"],
        "preserved": True,
    }


def verify_pinned_mmseqs() -> dict[str, Any]:
    return s4.verify_pinned_mmseqs()


def build_independence_rows(pre_reg: Mapping[str, Any]) -> list[dict[str, Any]]:
    indep = pre_reg["independence_audit"]
    seq_overlap = pre_reg["sequence_overlap_audit"]
    lit = pre_reg["literature_overlap_audit"]
    citations = lit.get("selected_panel_citations", lit)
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
        md = citations.get(pdb, {})
        old_matches = so.get("old31_control_exact_matches", [])
        formatted_matches = [
            m if isinstance(m, str) else json.dumps(m, sort_keys=True)
            for m in old_matches
        ]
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
                "old31_control_exact_matches": formatted_matches,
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
    return s4.build_ledger_rows(pre_reg)


def evaluate_pre_registered_pair(
    pre_reg: Mapping[str, Any], pre_row: Mapping[str, Any], work_dir: Path | str = WORK_DIR
) -> dict[str, Any]:
    return s4.evaluate_pre_registered_pair(pre_reg, pre_row, work_dir)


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
        if row.get("panel_id") != PANEL_ID:
            raise AuditError(f"pair row panel_id mismatch for {pid}")
        pair_by_id[pid] = row
    missing_pairs = sorted(set(pre_by_pair) - set(pair_by_id))
    if missing_pairs:
        raise AuditError(f"missing pair results: {missing_pairs}")
    expected_pos: set[tuple[str, str, str]] = set()
    for pid, pre_row in pre_by_pair.items():
        for qi, qk in enumerate(pre_row["query_site_keys"], start=1):
            for ri, rk in enumerate(pre_row["reference_site_keys"], start=1):
                expected_pos.add((pid, qk, rk))
    observed: set[tuple[str, str, str]] = set()
    pos_by_pair: dict[str, int] = defaultdict(int)
    for row in position_rows:
        if row.get("panel_id") != PANEL_ID:
            raise AuditError("position row panel_id mismatch")
        key = (row["pair_id"], row["query_site_key"], row["reference_site_key"])
        if key in observed:
            raise AuditError(f"duplicate position row: {key}")
        observed.add(key)
        if row["pair_id"] not in pre_by_pair:
            raise AuditError(f"position row for unknown pair: {row['pair_id']}")
        pos_by_pair[row["pair_id"]] += 1
    if observed != expected_pos:
        missing = sorted(expected_pos - observed)[:3]
        extra = sorted(observed - expected_pos)[:3]
        raise AuditError(f"position site-pair set mismatch: missing={missing} extra={extra}")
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


def _derive_selected_sites(
    pre_reg: Mapping[str, Any], pre_row: Mapping[str, Any]
) -> tuple[set[tuple[str, str]], dict[str, int]]:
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
                raise AuditError(f"pre-registration site key absent for {pair_id}: {key}")
            site_metadata[(side, key)] = by_key[key]
    qkeys = list(pre_row["query_site_keys"])
    rkeys = list(pre_row["reference_site_keys"])
    qann = {k: bool(site_metadata[("query", k)].get("annotation_site_ids")) for k in qkeys}
    rann = {k: bool(site_metadata[("reference", k)].get("annotation_site_ids")) for k in rkeys}
    q_ann_sites = [k for k in qkeys if qann[k]]
    r_ann_sites = [k for k in rkeys if rann[k]]
    # Frozen Stage 2.5.3 rule: a single annotated site selects that site;
    # multiple sites with 0 or >=2 annotations remain MULTI_POSITION_PENDING
    # and all physical sites are primary-selected.
    q_sel = q_ann_sites if len(qkeys) > 1 and len(q_ann_sites) == 1 else list(qkeys)
    r_sel = r_ann_sites if len(rkeys) > 1 and len(r_ann_sites) == 1 else list(rkeys)
    return {(qk, rk) for qk in q_sel for rk in r_sel}, {"query": len(q_sel), "reference": len(r_sel)}


def _classify_position_call(q_count: int, domain_supported: bool, overlap: float) -> str:
    if q_count == 0:
        return "NONCONTACT_CANDIDATE_CHAIN"
    if domain_supported:
        if overlap >= OVERLAP_SUPPORTED:
            return "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        if overlap >= OVERLAP_PARTIAL:
            return "PARTIAL_DOMAIN_POCKET_OVERLAP"
        return "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    if overlap >= OVERLAP_SUPPORTED:
        return "INDETERMINATE_WEAK_DOMAIN_POCKET"
    return "WEAK_DOMAIN_NO_POCKET_SUPPORT"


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
        raise AuditError(f"type error: {field} is not a JSON list")
    return value


def _verify_position_row(
    pre_row: Mapping[str, Any],
    row: Mapping[str, str],
    qk: str,
    rk: str,
    expected_position_id: str,
    selected_keys: set[tuple[str, str]],
) -> dict[str, Any]:
    pid = pre_row["pair_id"]
    if row["panel_id"] != PANEL_ID:
        raise AuditError(f"position panel_id mismatch for {pid}")
    if row["pair_id"] != pid or row["query_site_key"] != qk or row["reference_site_key"] != rk:
        raise AuditError(f"position key mismatch for {pid}: {qk}/{rk}")
    if row["pair_position_id"] != expected_position_id:
        raise AuditError(f"position_id mismatch for {pid}: {row['pair_position_id']}")
    for field in (
        "query_pdb",
        "reference_pdb",
        "query_target_ligand_ccd",
        "reference_target_ligand_ccd",
    ):
        if row[field] != str(pre_row[field]):
            raise AuditError(f"position {field} mismatch for {pid}")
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
            raise AuditError(f"position {field} is unexpectedly empty for {pid}")
    for field in ("query_site_instance_id", "reference_site_instance_id"):
        if row[field]:
            inst = _parse_json_list(row[field], f"{pid} {field}")
            if len(inst) != 8:
                raise AuditError(f"position {field} must contain 8 tuple fields for {pid}")
    selected_for_primary = _parse_bool_strict(row["selected_for_primary"], f"{pid} selected_for_primary")
    expected_selected = (qk, rk) in selected_keys
    if selected_for_primary != expected_selected:
        raise AuditError(f"selected_for_primary mismatch for {pid} {qk}/{rk}")
    expected_scope = "primary_selection" if expected_selected else "candidate_sensitivity"
    if row["site_scope"] != expected_scope:
        raise AuditError(f"site_scope mismatch for {pid} {qk}/{rk}")
    gate_pass = _parse_bool_strict(row["gate_pass"], f"{pid} gate_pass")
    if _parse_bool_strict(row["frozen_baseline_preserved"], f"{pid} frozen_baseline_preserved") is not True:
        raise AuditError(f"frozen_baseline_preserved is not True for {pid}")
    chain_ambiguous = _parse_bool_strict(row["chain_pairing_ambiguous"], f"{pid} chain_pairing_ambiguous")
    primary_call = row["primary_call"]
    if not primary_call or (primary_call not in VALID_POSITION_CALLS and not primary_call.startswith("UNKNOWN_")):
        raise AuditError(f"invalid primary_call in position {pid}: {primary_call}")
    if row["position_primary_call"] != primary_call or row["position_observed_call"] != primary_call:
        raise AuditError(f"position call fields disagree for {pid} {qk}/{rk}")
    position_status = row["position_status"]
    if primary_call.startswith("UNKNOWN_"):
        if position_status != primary_call:
            raise AuditError(f"position_status mismatch for {pid} {qk}/{rk}")
    elif primary_call == "UNRESOLVED_DATA":
        if position_status != "UNRESOLVED_DATA" and not position_status.startswith("UNKNOWN_"):
            raise AuditError(f"position_status mismatch for {pid} {qk}/{rk}")
    elif position_status != "OK_EVALUATED":
        raise AuditError(f"position_status must be OK_EVALUATED for {pid} {qk}/{rk}")
    q_contacts = _parse_int_strict(row["query_contact_count"], f"{pid} query_contact_count")
    r_contacts = _parse_int_strict(row["reference_contact_count"], f"{pid} reference_contact_count")
    q_heavy = _parse_int_strict(row["query_ligand_heavy_atoms"], f"{pid} query_ligand_heavy_atoms")
    r_heavy = _parse_int_strict(row["reference_ligand_heavy_atoms"], f"{pid} reference_ligand_heavy_atoms")
    if q_contacts is None or q_contacts < 0 or r_contacts is None or r_contacts < 0:
        raise AuditError(f"negative contact count for {pid}")
    if q_heavy is None or q_heavy <= 0 or r_heavy is None or r_heavy <= 0:
        raise AuditError(f"invalid ligand heavy atom count for {pid}")
    overlap_raw = row["primary_pocket_overlap"]
    domain_raw = row["domain_structurally_supported"]
    overlap_value: float | None = None
    domain_value: bool | None = None
    if primary_call == "NO_DOMAIN_HIT":
        if overlap_raw != "" or domain_raw != "":
            raise AuditError(f"NO_DOMAIN_HIT must have empty overlap/domain fields for {pid}")
    elif primary_call in DOMAIN_CLASSIFICATION_CALLS:
        if overlap_raw == "" or domain_raw == "":
            raise AuditError(f"missing overlap/domain fields for {pid}")
        overlap_value = _parse_float_strict(overlap_raw, f"{pid} primary_pocket_overlap")
        if overlap_value is None or overlap_value < 0.0 or overlap_value > 1.0000001:
            raise AuditError(f"overlap out of range for {pid}: {overlap_raw}")
        domain_value = _parse_bool_strict(domain_raw, f"{pid} domain_structurally_supported")
        recomputed = _classify_position_call(int(q_contacts), bool(domain_value), float(overlap_value))
        if recomputed != primary_call:
            raise AuditError(f"position call recomputation mismatch for {pid} {qk}/{rk}: {primary_call} != {recomputed}")
    elif primary_call == "NONCONTACT_CANDIDATE_CHAIN":
        if q_contacts != 0:
            raise AuditError(f"NONCONTACT_CANDIDATE_CHAIN requires zero query contacts for {pid}")
    else:
        raise AuditError(f"unsupported primary call in frozen evidence: {primary_call}")
    legacy_call = row["legacy_call"]
    if legacy_call and legacy_call not in VALID_POSITION_CALLS:
        raise AuditError(f"invalid legacy_call for {pid}: {legacy_call}")
    _parse_float_strict(row["legacy_pocket_overlap"], f"{pid} legacy_pocket_overlap", allow_empty=True)
    _parse_int_strict(row["n_resolved_ca_pairs"], f"{pid} n_resolved_ca_pairs", allow_empty=True)
    _parse_float_strict(row["ca_rmsd_angstrom"], f"{pid} ca_rmsd_angstrom", allow_empty=True)
    _parse_float_strict(row["alignment_fraction_resolved"], f"{pid} alignment_fraction_resolved", allow_empty=True)
    _parse_float_strict(row["fraction_ca_within_5A"], f"{pid} fraction_ca_within_5A", allow_empty=True)
    _parse_int_strict(row["n_both_contact"], f"{pid} n_both_contact", allow_empty=True)
    if (primary_call.startswith("UNKNOWN") or primary_call == "UNRESOLVED_DATA") and not row["position_reason"]:
        raise AuditError(f"unknown position lacks reason for {pid}")
    if chain_ambiguous and primary_call != "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS":
        raise AuditError(f"chain_pairing_ambiguous without matching call for {pid}")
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
        "ca_rmsd_angstrom": _parse_float_strict(row["ca_rmsd_angstrom"], f"{pid} ca_rmsd_angstrom", allow_empty=True),
        "reported_gate_pass": gate_pass,
    }


def _pair_status_from_selected(
    pre_row: Mapping[str, Any], selected_calls: Sequence[str], selected_counts: Mapping[str, int]
) -> tuple[str, str, str]:
    q_sites = len(pre_row["query_site_keys"])
    r_sites = len(pre_row["reference_site_keys"])
    q_status = (
        "OK_UNIQUE_POSITION"
        if q_sites == 1
        else (
            "OK_ANNOTATED_UNIQUE"
            if selected_counts["query"] == 1 and int(pre_row.get("query_annotation_count", 0)) > 0
            else "MULTI_POSITION_PENDING"
        )
    )
    r_status = (
        "OK_UNIQUE_POSITION"
        if r_sites == 1
        else (
            "OK_ANNOTATED_UNIQUE"
            if selected_counts["reference"] == 1 and int(pre_row.get("reference_annotation_count", 0)) > 0
            else "MULTI_POSITION_PENDING"
        )
    )
    uniform = len(set(selected_calls)) == 1 and bool(selected_calls)
    q_out = ("OK_MULTI_POSITION_STABLE" if uniform else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION") if q_status == "MULTI_POSITION_PENDING" else q_status
    r_out = ("OK_MULTI_POSITION_STABLE" if uniform else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION") if r_status == "MULTI_POSITION_PENDING" else r_status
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
    domain_hit = any(c not in {"NO_DOMAIN_HIT", "NONCONTACT_CANDIDATE_CHAIN"} for c in selected_calls)
    if status.startswith("UNKNOWN"):
        call = "UNRESOLVED_DATA" if domain_hit else "NO_DOMAIN_HIT"
    elif len(distinct) == 1:
        call = next(iter(distinct))
    elif not selected_calls:
        call = "UNRESOLVED_DATA" if domain_hit else "NO_DOMAIN_HIT"
    else:
        call = "UNRESOLVED_DATA"
    return status, call, s4.observed_primary_label(status, call)


def recompute_from_ledgers(
    pre_reg: Mapping[str, Any],
    pair_rows: Sequence[Mapping[str, str]],
    position_rows: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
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
        if row.get("panel_id") != PANEL_ID:
            raise AuditError(f"pair panel_id mismatch for {pid}")
        pair_by_id[pid] = row
    if set(pair_by_id) != set(pre_by_pair):
        raise AuditError("pair_results.tsv pair set differs from pre-registration")
    pos_by_key: dict[tuple[str, str, str], Mapping[str, str]] = {}
    for row in position_rows:
        key = (row.get("pair_id", ""), row.get("query_site_key", ""), row.get("reference_site_key", ""))
        if key[0] not in pre_by_pair:
            raise AuditError(f"position row for unknown pair: {key[0]!r}")
        if key in pos_by_key:
            raise AuditError(f"duplicate position row key: {key}")
        pos_by_key[key] = row
    derived_positions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    derived_pairs: dict[str, dict[str, Any]] = {}
    for pre_row in roster:
        pid = pre_row["pair_id"]
        qkeys = list(pre_row["query_site_keys"])
        rkeys = list(pre_row["reference_site_keys"])
        selected_keys, selected_counts = _derive_selected_sites(pre_reg, pre_row)
        for qi, qk in enumerate(qkeys, start=1):
            for ri, rk in enumerate(rkeys, start=1):
                pos_key = (pid, qk, rk)
                if pos_key not in pos_by_key:
                    raise AuditError(f"missing position row: {pid} {qk}/{rk}")
                derived_positions[pid].append(
                    _verify_position_row(
                        pre_row, pos_by_key[pos_key], qk, rk, f"{pid}:Q{qi}xR{ri}", selected_keys
                    )
                )
        selected_positions = [p for p in derived_positions[pid] if p["selected_for_primary"]]
        selected_calls = [p["primary_call"] for p in selected_positions]
        status, call, label = _pair_status_from_selected(pre_row, selected_calls, selected_counts)
        raw_pair = pair_by_id[pid]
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
        for field in ("query_sequence_length", "reference_sequence_length", "query_site_count", "reference_site_count"):
            if _parse_int_strict(raw_pair[field], f"{pid} {field}") != int(pre_row[field]):
                raise AuditError(f"pair {field} mismatch for {pid}")
        total_combos = int(pre_row["query_site_count"]) * int(pre_row["reference_site_count"])
        for field in ("site_combinations_total", "site_combinations_evaluated"):
            if _parse_int_strict(raw_pair[field], f"{pid} {field}") != total_combos:
                raise AuditError(f"pair {field} mismatch for {pid}")
        if _parse_int_strict(raw_pair["selected_site_combination_count"], f"{pid} selected_count") != len(selected_positions):
            raise AuditError(f"pair selected_site_combination_count mismatch for {pid}")
        reported_calls = _parse_json_list(raw_pair["selected_site_calls"], f"{pid} selected_site_calls")
        if reported_calls != selected_calls or any(not isinstance(c, str) for c in reported_calls):
            raise AuditError(f"pair selected_site_calls mismatch for {pid}")
        if raw_pair["observed_status"] != status:
            raise AuditError(f"pair observed_status recomputation mismatch for {pid}")
        if raw_pair["observed_call"] != call:
            raise AuditError(f"pair observed_call recomputation mismatch for {pid}")
        if raw_pair["observed_primary_label"] != label:
            raise AuditError(f"pair observed_primary_label recomputation mismatch for {pid}")
        if raw_pair["frozen_baseline_preserved"] != "True":
            raise AuditError(f"pair frozen_baseline_preserved is not True for {pid}")
        gate_bool = _parse_bool_strict(raw_pair["gate_pass"], f"{pid} gate_pass")
        gate = s4.compute_pair_gate(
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
            raise AuditError(f"pair gate recomputation mismatch for {pid}")
        for pos in derived_positions[pid]:
            if pos["reported_gate_pass"] != gate_bool:
                raise AuditError(f"position gate_pass disagrees with pair gate for {pid}")
        max_q = max((p["query_contact_count"] for p in selected_positions), default=0)
        max_r = max((p["reference_contact_count"] for p in selected_positions), default=0)
        if _parse_int_strict(raw_pair["selected_max_query_contacts"], f"{pid} maxq") != max_q:
            raise AuditError(f"selected_max_query_contacts mismatch for {pid}")
        if _parse_int_strict(raw_pair["selected_max_reference_contacts"], f"{pid} maxr") != max_r:
            raise AuditError(f"selected_max_reference_contacts mismatch for {pid}")
        q_res = " || ".join(sorted({p["query_contact_residues"] for p in selected_positions if p["query_contact_residues"]}))
        r_res = " || ".join(sorted({p["reference_contact_residues"] for p in selected_positions if p["reference_contact_residues"]}))
        if raw_pair["selected_query_contact_residues"] != q_res or raw_pair["selected_reference_contact_residues"] != r_res:
            raise AuditError(f"selected contact residues mismatch for {pid}")
        overlaps = [float(p["primary_pocket_overlap"]) for p in selected_positions if p["primary_pocket_overlap"] is not None]
        reported_overlaps = _parse_json_list(raw_pair["selected_pocket_overlaps"], f"{pid} selected_pocket_overlaps")
        if len(reported_overlaps) != len(overlaps) or any(abs(float(a) - b) > 1e-12 for a, b in zip(reported_overlaps, overlaps)):
            raise AuditError(f"selected_pocket_overlaps mismatch for {pid}")
        rmsds = [float(p["ca_rmsd_angstrom"]) for p in selected_positions if p["ca_rmsd_angstrom"] is not None]
        reported_min = _parse_float_strict(raw_pair["selected_ca_rmsd_min"], f"{pid} selected_ca_rmsd_min", allow_empty=True)
        expected_min = min(rmsds) if rmsds else None
        if (expected_min is None) != (reported_min is None) or (
            expected_min is not None and abs(float(reported_min) - expected_min) > 1e-12
        ):
            raise AuditError(f"selected_ca_rmsd_min mismatch for {pid}")
        domain_hit = any(c not in {"NO_DOMAIN_HIT", "NONCONTACT_CANDIDATE_CHAIN"} for c in selected_calls)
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
            for field in ("alignment_alnlen", "alignment_qstart", "alignment_qend", "alignment_tstart", "alignment_tend", "alignment_evalue", "alignment_bits"):
                if raw_pair[field] != "":
                    raise AuditError(f"partial alignment metrics for {pid}: {field}")
        if int(raw_pair["alignment_qualifying_rows"] or 0) > int(raw_pair["alignment_original_rows"] or 0):
            raise AuditError(f"qualifying rows exceed original rows for {pid}")
        if int(raw_pair["alignment_extended_matching_rows"] or 0) > int(raw_pair["alignment_extended_rows"] or 0):
            raise AuditError(f"matching rows exceed extended rows for {pid}")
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
            "selected_ca_rmsd_min": expected_min,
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
        group_ids = [pid for pid in pair_order if derived_pairs[pid]["group"] == group]
        failed = [pid for pid in group_ids if not derived_pairs[pid]["gate_pass"]]
        by_group[group] = {
            "denominator": len(group_ids),
            "pass_count": len(group_ids) - len(failed),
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
        if not derived_pairs[pid]["gate_pass"]
        or str(derived_pairs[pid]["observed_primary_label"]).startswith("UNKNOWN")
    ]
    exact_label_matches = sum(
        1 for pid in pair_order if derived_pairs[pid]["observed_primary_label"] == derived_pairs[pid]["expected_primary_call"]
    )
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


def build_ambiguity_failure_analysis() -> dict[str, Any]:
    """Decompose old Stage2.5.4 A_01/A_02 ambiguity expectation failures."""
    pair_rows = read_tsv_strict(OLD_EVIDENCE_DIR / "pair_results.tsv", PAIR_RESULT_COLUMNS)
    position_rows = read_tsv_strict(OLD_EVIDENCE_DIR / "position_results.tsv", POSITION_RESULT_COLUMNS)
    pairs_by_id = {r["pair_id"]: r for r in pair_rows}
    pos_by_pair: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in position_rows:
        pos_by_pair[r["pair_id"]].append(r)
    result: dict[str, Any] = {
        "schema_id": AMBIGUITY_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "source_evidence_dir": path_label(OLD_EVIDENCE_DIR),
        "source_pre_registration_commit": OLD_S254_PRE_REGISTRATION_COMMIT,
        "source_submission_commit": OLD_S254_SUBMISSION_COMMIT,
        "source_file_hashes": {
            name: sha256_file(OLD_EVIDENCE_DIR / name)
            for name in ("pre_registration.json", "pair_results.tsv", "position_results.tsv", "panel_summary.json")
        },
        "frozen_thresholds": {
            "contact_cutoff_angstrom": CONTACT_CUTOFF_ANGSTROM,
            "pocket_radius_angstrom": POCKET_RADIUS_ANGSTROM,
            "domain_min_aligned_residues": DOMAIN_MIN_ALIGNED_RESIDUES,
            "domain_min_identity": DOMAIN_MIN_IDENTITY,
            "max_ca_rmsd_angstrom": MAX_CA_RMSD,
            "min_ca_within_5A_fraction": MIN_CA_WITHIN5_FRACTION,
            "min_aligned_fraction": MIN_ALIGNED_FRACTION,
            "overlap_supported": OVERLAP_SUPPORTED,
            "overlap_partial": OVERLAP_PARTIAL,
        },
        "thresholds_changed": False,
        "legacy_results_preserved": True,
        "pairs": {},
    }
    for pid in ("A_01", "A_02"):
        if pid not in pairs_by_id:
            raise AuditError(f"missing prior pair row: {pid}")
        pr = pairs_by_id[pid]
        positions = sorted(pos_by_pair[pid], key=lambda r: r["pair_position_id"])
        selected = [r for r in positions if r["selected_for_primary"] == "True"]
        selected_calls = [r["primary_call"] for r in selected]
        all_calls = sorted({r["primary_call"] for r in positions})
        selected_unique = sorted(set(selected_calls))
        selected_overlaps = [float(r["primary_pocket_overlap"]) for r in selected if r["primary_pocket_overlap"] != ""]
        rmsds = [float(r["ca_rmsd_angstrom"]) for r in positions if r["ca_rmsd_angstrom"] != ""]
        domain_supported = [r["domain_structurally_supported"] == "True" for r in positions if r["domain_structurally_supported"] != ""]
        candidate_details = [
            {
                "pair_position_id": r["pair_position_id"],
                "query_site_key": r["query_site_key"],
                "reference_site_key": r["reference_site_key"],
                "selected_for_primary": r["selected_for_primary"] == "True",
                "position_status": r["position_status"],
                "position_primary_call": r["position_primary_call"],
                "primary_pocket_overlap": float(r["primary_pocket_overlap"]) if r["primary_pocket_overlap"] != "" else None,
                "ca_rmsd_angstrom": float(r["ca_rmsd_angstrom"]) if r["ca_rmsd_angstrom"] != "" else None,
                "n_resolved_ca_pairs": int(r["n_resolved_ca_pairs"]) if r["n_resolved_ca_pairs"] != "" else None,
                "alignment_fraction_resolved": float(r["alignment_fraction_resolved"]) if r["alignment_fraction_resolved"] != "" else None,
                "fraction_ca_within_5A": float(r["fraction_ca_within_5A"]) if r["fraction_ca_within_5A"] != "" else None,
                "domain_structurally_supported": r["domain_structurally_supported"] == "True" if r["domain_structurally_supported"] != "" else None,
                "query_contact_count": int(r["query_contact_count"]),
                "reference_contact_count": int(r["reference_contact_count"]),
                "query_contact_residues": r["query_contact_residues"],
                "reference_contact_residues": r["reference_contact_residues"],
                "n_both_contact": int(r["n_both_contact"]) if r["n_both_contact"] != "" else None,
                "unresolved_reason": r["unresolved_reason"] or None,
            }
            for r in positions
        ]
        has_supported = "SUPPORTED_DOMAIN_POCKET_OVERLAP" in selected_calls
        condition = {
            "all_expected_site_combinations_present": len(positions) == int(pr["site_combinations_total"]),
            "selected_calls_uniform": len(set(selected_calls)) == 1 and bool(selected_calls),
            "selected_calls_distinct": selected_unique,
            "has_supported_selected_call": has_supported,
            "observed_status_is_UNKNOWN_AMBIGUOUS": pr["observed_status"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
            "observed_status": pr["observed_status"],
            "observed_primary_label": pr["observed_primary_label"],
            "expected_primary_call": pr["expected_primary_call"],
            "success_rule_id": pr["success_rule_id"],
        }
        # Independently recompute old gate from old rate/rule only.
        recomputed_gate = s4.compute_pair_gate(
            pair_id=pid,
            expected_primary_call=pr["expected_primary_call"],
            success_rule_id=pr["success_rule_id"],
            observed_primary_label_value=pr["observed_primary_label"],
            current_status=pr["observed_status"],
            current_call=pr["observed_call"],
            selected_calls=selected_calls,
            candidates=[{"call": r["primary_call"]} for r in positions],
            expected_site_combinations=int(pr["site_combinations_total"]),
        )
        if bool(pr["gate_pass"] == "True") != bool(recomputed_gate["gate_pass"]):
            raise AuditError(f"old ambiguity gate recomputation mismatch for {pid}")
        why: list[str] = []
        why.append(
            f"{len(positions)} position combinations evaluated ({len(selected)} selected); "
            f"selected calls={selected_calls}."
        )
        if not has_supported:
            why.append(
                "No selected SUPPORTED_DOMAIN_POCKET_OVERLAP call; multiposition_positive_support "
                "cannot pass (it requires all-selected SUPPORTED or an UNKNOWN ambiguity status with a supported call)."
            )
        if len(set(selected_calls)) == 1:
            why.append(
                f"All selected calls are identical ({selected_unique[0]}), so site-level ambiguity was not observed; "
                f"observed_status={pr['observed_status']} instead of expected UNKNOWN_AMBIGUOUS_LIGAND_POSITION."
            )
        if rmsds:
            why.append(
                f"CA RMSD min/max across positions={min(rmsds):.6f}/{max(rmsds):.6f} Å; "
                f"> {MAX_CA_RMSD:.1f} Å domain-structure threshold, so domain_structurally_supported=False "
                f"for {sum(1 for x in domain_supported if not x)}/{len(domain_supported)} positions."
            )
        if selected_overlaps:
            why.append(
                f"Selected primary pocket overlaps max={max(selected_overlaps):.6f}; "
                f"below partial ({OVERLAP_PARTIAL:.2f})/supported ({OVERLAP_SUPPORTED:.2f}) support thresholds "
                "and domain structural support is false; classifier returns WEAK_DOMAIN_NO_POCKET_SUPPORT."
            )
        result["pairs"][pid] = {
            "query_pdb": pr["query_pdb"],
            "reference_pdb": pr["reference_pdb"],
            "query_target_ligand_ccd": pr["query_target_ligand_ccd"],
            "reference_target_ligand_ccd": pr["reference_target_ligand_ccd"],
            "expected_primary_call": pr["expected_primary_call"],
            "expected_call_basis": pr.get("expected_call_basis", ""),
            "observed_primary_label": pr["observed_primary_label"],
            "observed_call": pr["observed_call"],
            "observed_status": pr["observed_status"],
            "gate_pass": pr["gate_pass"] == "True",
            "site_combinations_total": int(pr["site_combinations_total"]),
            "site_combinations_evaluated": int(pr["site_combinations_evaluated"]),
            "selected_site_combination_count": int(pr["selected_site_combination_count"]),
            "selected_site_calls": selected_calls,
            "all_position_call_counts": {c: sum(1 for r in positions if r["primary_call"] == c) for c in all_calls},
            "candidate_position_details": candidate_details,
            "frozen_metrics_summary": {
                "selected_call_counts": {c: selected_calls.count(c) for c in selected_unique},
                "min_ca_rmsd_angstrom": min(rmsds) if rmsds else None,
                "max_ca_rmsd_angstrom": max(rmsds) if rmsds else None,
                "selected_max_primary_pocket_overlap": max(selected_overlaps) if selected_overlaps else None,
                "selected_min_primary_pocket_overlap": min(selected_overlaps) if selected_overlaps else None,
                "any_position_domain_structurally_supported": any(domain_supported),
                "n_resolved_ca_pairs_unique": sorted({d["n_resolved_ca_pairs"] for d in candidate_details if d["n_resolved_ca_pairs"] is not None}),
                "alignment_fraction_resolved_unique": sorted({d["alignment_fraction_resolved"] for d in candidate_details if d["alignment_fraction_resolved"] is not None}),
            },
            "rule_condition_evaluation": condition,
            "recomputed_gate_pass": bool(recomputed_gate["gate_pass"]),
            "failure_mechanisms": why,
            "root_cause_split": {
                "expectation_basis_issue": (
                    "Pre-registered ambiguity expectation assumed site-level disagreement without sufficient "
                    "domain/pocket support; observed structural metrics are uniform and below domain structural "
                    "thresholds, so the expected UNKNOWN_AMBIGUOUS_LIGAND_POSITION label is not supported."
                ),
                "classifier_or_engine_issue_identified": False,
                "threshold_or_rewrite_change_made": False,
                "existing_result_preserved": True,
            },
            "unresolved_reason": pr["unresolved_reason"] or None,
        }
    return result


def build_sha256_manifest(evidence_dir: Path | str) -> dict[str, Any]:
    ev = Path(evidence_dir)
    entries = []
    for p in sorted(ev.iterdir()):
        if not p.is_file() or p.name == "sha256_manifest.json" or p.name.endswith(".tmp"):
            continue
        entries.append({"path": p.name, "sha256": sha256_file(p), "bytes": p.stat().st_size})
    return {
        "schema_id": "betelgeuze.step11_stage2_5_5_w2_sha256_manifest/1.0.0",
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
    if manifest.get("panel_id") != PANEL_ID:
        raise AuditError("manifest panel_id mismatch")
    listed = {e["path"]: e for e in manifest.get("files", [])}
    actual_files = {
        p.name for p in ev.iterdir()
        if p.is_file() and p.name != "sha256_manifest.json" and not p.name.endswith(".tmp")
    }
    if archive.TRANSCRIPT in listed and archive.TRANSCRIPT not in actual_files:
        actual_files.add(archive.TRANSCRIPT)
    missing = sorted(set(listed) - actual_files)
    extra = sorted(actual_files - set(listed))
    if missing:
        raise AuditError(f"manifest missing files on disk: {missing}")
    if extra:
        raise AuditError(f"unlisted evidence files present: {extra}")
    for name, entry in sorted(listed.items()):
        p = ev / name
        if name == archive.TRANSCRIPT and not p.exists():
            p = archive.transcript(ROOT)
        if sha256_file(p) != entry["sha256"]:
            raise AuditError(f"manifest SHA mismatch for {name}")
        if p.stat().st_size != int(entry["bytes"]):
            raise AuditError(f"manifest size mismatch for {name}")
    return {"verified": True, "file_count": len(listed), "extra": extra, "missing": missing}


def build_w3_contract(summary: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_id": W3_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "pre_registration_commit": PRE_REGISTRATION_COMMIT,
        "pre_registration_sha256": PRE_REGISTRATION_SHA256,
        "protocol_sha256": PROTOCOL_SHA256,
        "new_panel_files": {
            "pair_results": "pair_results.tsv",
            "position_results": "position_results.tsv",
            "candidate_position_ledger": "candidate_position_ledger.tsv",
            "independence_audit": "independence_audit.tsv",
            "ambiguity_failure_analysis": "ambiguity_failure_analysis.json",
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
        "gate_rules": s4.GATE_RULES,
        "legacy_compatibility": {
            "preserve_existing_outputs": True,
            "legacy_control_count": 31,
            "legacy_pass_count": 27,
            "legacy_failed_pair_ids": sorted(EXPECTED_OLD31_FAILED),
            "prior_stage254_panel_count": 17,
            "prior_stage254_pass_count": EXPECTED_PRIOR17_PASS,
            "prior_stage254_failed_pair_ids": EXPECTED_PRIOR17_FAILED,
            "legacy_evidence_untouched": True,
            "new_panel_must_be_consumed_separately": True,
            "old_frozen_pre_registration_commit": OLD_S254_PRE_REGISTRATION_COMMIT,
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
            "Stage 2.5.5 is a new panel and must not be merged into the old 31-pair or prior 17-pair denominators.",
        ],
    }


def build_w3_contract_md(contract: Mapping[str, Any]) -> str:
    lines = [
        "# Stage 2.5.5 W2 · W3 패널 열/키 계약\n",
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
        "- `success_rule_id=exact_expected_call`: " + s4.GATE_RULES["exact_expected_call"],
        "- `success_rule_id=multiposition_positive_support`: " + s4.GATE_RULES["multiposition_positive_support"],
        "- 위치 `position_status` 값:",
    ]
    for key, val in contract["position_status_values"].items():
        lines.append(f"  - `{key}`: {val}")
    lines.append("\n## 기존 증적 호환성\n")
    lines.append(
        "- 기존 31쌍(27/31 통과; 실패 P_02/P_03/N_10/N_15)과 기존 17쌍(13/17 통과; 실패 S_03/A_01/A_02/N_03) 및 "
        "96429536e·efa60c2cb 산출물은 수정하지 않는다. 새 패널은 `panel_id`로 분리해 소비한다."
    )
    lines.append("- 모든 UNKNOWN/UNRESOLVED/실패는 분모에 포함하며 누락·삭제하지 않는다.")
    lines.append("- W3 소비 시 join 누락은 fail-closed(비정상 종료)로 처리하고, 기존 실패·판정을 승인으로 재사용하지 않는다.")
    lines.append("- 이 계약은 중앙 수용이나 외부 재현을 승인하지 않는다.")
    return "\n".join(lines) + "\n"


def build_report(
    pre_reg: Mapping[str, Any],
    pair_rows: Sequence[Mapping[str, Any]],
    position_rows: Sequence[Mapping[str, Any]],
    summary: Mapping[str, Any],
    ambiguity: Mapping[str, Any],
    evidence_dir: Path | str,
) -> str:
    ev = Path(evidence_dir)
    lines: list[str] = []
    lines.append("# Stage 2.5.5 W2 P1-01 · 독립 다중 위치 대조군 검증 및 모호성 실패 분석 보고서\n")
    lines.append(f"- 패널 ID: `{PANEL_ID}`")
    lines.append("- 브랜치: `codex/step11-s25-w2-pockets-followup`")
    lines.append(f"- 시작 HEAD: `{START_HEAD}`")
    lines.append(f"- 사전등록 커밋: `{PRE_REGISTRATION_COMMIT}`")
    lines.append(f"- 사전등록 SHA-256: `{PRE_REGISTRATION_SHA256}` (`pre_registration.json`), 프로토콜 `{PROTOCOL_SHA256}` (`SELECTION_PROTOCOL.ko.md`)")
    lines.append(f"- 생성 시각(UTC): `{summary.get('generated_at_utc')}`")
    lines.append(
        "- 상태: `READY_FOR_CENTRAL_REVIEW` (워커 제출; 중앙 수용은 별도). "
        "동결 Protocol v2.2, 기존 31쌍/기존 17쌍/97경계/참조·대체 구조·캐시·실패 분모 보존.\n"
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
        "- PDB ID 겹침 감사: old31 `{}`, prior17 `{}`, 97경계 `{}`, 277 `{}`, 573 `{}`, 이전 대체 결과 `{}`, 이전 대체/대조 CIF 인벤토리 `{}` — 모두 0. "
        "기존 31쌍·기존 17쌍과의 pair 단위 겹침도 0.".format(
            indep["old31_pdb_overlap"],
            pre_reg["independence_audit"]["prior17_panel_pdb_overlap"],
            indep["domain_review_97_pdb_overlap"],
            indep["strict277_pdb_overlap"],
            indep["all573_pdb_overlap"],
            indep["prior_alt_pdb_overlap"],
            indep["prior_local_cif_pdb_overlap"],
        )
    )
    pool = pre_reg["candidate_pool_audit"]
    lines.append(
        f"- 후보 풀 {pool['prior_stage254_candidate_pdbs_total']}개 PDB에서 4,775개 이전 참조 FASTA 또는 이전 "
        f"참조/대체/대조 서열과 전체 사슬이 완전 일치하는 사례를 엄격 패널에서 제외했다. "
        f"이전 패널 17쌍에 이미 쓰인 20개 고유 PDB도 제외했으며, 비법적 잔여 clean-unused 후보는 "
        f"{pool['clean_unused_candidate_pdbs_total']}개다. 선택된 21개 PDB는 모두 이전 참조/대체/대조/2.5.4 패널 "
        f"전체 사슬 서열과 정확 일치하지 않음을 독립성 원장에서 확인했다. 정확 서열 일치로 엄격 패널에서 제외된 "
        f"후보는 {', '.join(pool.get('excluded_from_clean_unused_pool_due_to_exact_prior_sequence_match', []))}이며, "
        f"clean-unused 중 미선택 4개의 사유는 '{pool.get('clean_unused_not_selected_reason', '')}'이다. "
        f"리간드·문헌 재사용은 별도 공개하므로 리간드 신규성은 주장하지 않는다."
    )
    lines.append(
        f"- 선택된 PDB의 이전 참조 FASTA 정확 일치 {summary['sequence_overlaps']['prior_reference_exact_pdbs']}; "
        f"이전 대체 query_hash 일치 {summary['sequence_overlaps']['prior_alt_query_exact_pdbs']}, "
        f"reference_hash 일치 {summary['sequence_overlaps']['prior_alt_reference_exact_pdbs']}; "
        f"old31 대조군 사슬 정확 일치 {summary['sequence_overlaps']['old31_exact_pdbs']}."
    )
    ligand = summary["ligand_overlap"]
    lines.append(
        f"- 리간드 재사용 정직 공개: 본 패널 target CCD {ligand['panel_target_ccds']}; "
        f"old31 직접 CCD 겹침 {ligand.get('target_ccd_overlap_with_old31', [])}, "
        f"prior17 겹침 {ligand.get('direct_target_ccd_overlap_with_prior17', [])}. "
        "리간드 재사용은 서열 독립성을 의미하지 않으며 별도로 기록한다."
    )
    lit = summary["literature_overlaps"]
    lines.append(
        f"- 문헌 재사용: old31 PubMed 겹침 {lit.get('selected_pubmed_id_overlap_with_old31', [])}, "
        f"prior17 PubMed 겹침 {lit.get('selected_pubmed_id_overlap_with_prior17', [])}; "
        "전체 PDB별 PubMed/연도/제목은 `independence_audit.tsv/json`에 기록."
    )
    lines.append(
        "- 기존 관측 사례 재사용 없음: old31 실패 P_02/P_03/N_10/N_15, prior17 관측 A_01/A_02/P_05/P_09/P_15 등과 "
        "PDB·쌍·서열이 겹치지 않는다. Stage 2.5.5는 별도 `panel_id` 분모이며 기존 17쌍/31쌍에 합산하지 않는다.\n"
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
        f"사전등록 17쌍 전부 시도·보고."
    )
    lines.append("- 그룹별 통과/분모:")
    for group, stats in sorted(summary["by_group"].items()):
        lines.append(f"  - `{group}`: {stats['pass_count']}/{stats['denominator']} 통과 (failed: {stats['failed_pair_ids']})")
    lines.append(
        f"- 위치 수준: 사전등록 site-pair 조합 {summary['completeness']['position_count']}/"
        f"{summary['completeness']['expected_position_count']} 평가·기록; 누락/중복 0. "
        f"판정 가능(`OK_EVALUATED`) {summary['position_status_counts'].get('OK_EVALUATED', 0)}, "
        f"기타 상태 {json.dumps({k: v for k, v in sorted(summary['position_status_counts'].items()) if k != 'OK_EVALUATED'}, ensure_ascii=False)}. "
        "실패·UNKNOWN·비접촉도 분모와 원장에 보존."
    )
    lines.append(
        f"- 기존 회귀 보존: old31 27/31 (실패 {sorted(EXPECTED_OLD31_FAILED)}), prior17 13/17 "
        f"(실패 {EXPECTED_PRIOR17_FAILED}, exact-label match {EXPECTED_PRIOR17_EXACT_LABEL_MATCHES}/17). "
        "기존 동결 입력 해시 및 Stage 2.5.3/2.5.4 증적 변조 0."
    )
    lines.append(
        f"- 사용 엔진: pinned MMseqs2 `{summary['mmseqs']['path']}` "
        f"(SHA `{summary['mmseqs']['sha256']}`, threads {summary['mmseqs']['threads']}); "
        "frozen Stage2.5.3 parser/site rules + Stage 2.5 legacy evaluator; thresholds 변경 없음 "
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
        "- `exact_expected_call`: 관측 `observed_primary_label`이 사전등록 기대 판정과 정확히 일치할 때만 통과.\n"
        "- `multiposition_positive_support`: 모든 물리적 site-pair 조합 평가, 하나 이상의 선택 조합 "
        "`SUPPORTED_DOMAIN_POCKET_OVERLAP`, 그리고 선택 조합 판정이 모두 같으면 전부 지원이거나, 서로 다르면 "
        "pair-level status가 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`이어야 통과. 사후 위치 선택/임계값 조정 없음.\n"
    )
    lines.append("### 주요 위치별 상세\n")
    lines.append("| pair_id | position_id | query_site | ref_site | selected | contact(q/r) | RMSD(Å) | overlap | call | status |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for row in position_rows:
        if row["selected_for_primary"] or row["pair_id"].startswith(("M55_M", "M55_U", "M55_A")):
            lines.append(
                f"| {row['pair_id']} | {row['pair_position_id']} | {row['query_site_key']} | {row['reference_site_key']} | "
                f"{_fmt(row['selected_for_primary'])} | {row['query_contact_count']}/{row['reference_contact_count']} | "
                f"{_fmt(row['ca_rmsd_angstrom'])} | {_fmt(row['primary_pocket_overlap'])} | {row['primary_call']} | {row['position_status']} |"
            )
    lines.append(
        f"\n전체 {len(position_rows)}개 위치별 접촉 잔기·정렬·RMSD·중첩률·상태는 `{path_label(ev / 'position_results.tsv')}`에, "
        f"17쌍 요약은 `{path_label(ev / 'pair_results.tsv')}`, 후보 위치 원장은 `{path_label(ev / 'candidate_position_ledger.tsv')}`에 있다.\n"
    )
    lines.append("## 3. P1-01 A_01/A_02 모호성 실패 원인 분석\n")
    lines.append(
        "- 대상은 기존 Stage 2.5.4 사전등록 쌍 `A_01`(1HK1 T44 → 1HK0/1HK4 T44? 실제 PDB는 아래 표 참조)과 "
        "`A_02`이며, 기존 결과와 파일은 변경하지 않았다. 상세 후보별 지표는 `ambiguity_failure_analysis.json`에 있다.\n"
    )
    lines.append("| pair_id | query→ref | expected | observed label | status | positions(total/selected) | RMSD min-max(Å) | max overlap |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for pid in ("A_01", "A_02"):
        item = ambiguity["pairs"][pid]
        m = item["frozen_metrics_summary"]
        lines.append(
            f"| {pid} | {item['query_pdb']} {item['query_target_ligand_ccd']} → {item['reference_pdb']} {item['reference_target_ligand_ccd']} | "
            f"{item['expected_primary_call']} | {item['observed_primary_label']} | {item['observed_status']} | "
            f"{item['site_combinations_evaluated']}/{item['selected_site_combination_count']} combos | "
            f"{_fmt(m['min_ca_rmsd_angstrom'])}-{_fmt(m['max_ca_rmsd_angstrom'])} | {_fmt(m['selected_max_primary_pocket_overlap'])} |"
        )
    lines.append(
        "- 원인 분리: 두 사례 모두 선택 조합 호출이 균일하게 `WEAK_DOMAIN_NO_POCKET_SUPPORT`이며 "
        "다중 위치 기권 조건(선택 호출 불일치 + 지원 조합 존재)을 충족하지 못한다. "
        "CA RMSD가 4.0 Å를 초과하고 overlap이 SUPPORTED/PARTIAL 기준에 크게 못 미쳐 domain_structurally_supported=False로 "
        "분류된 것이 직접 원인이다. 이는 판정기·임계값 문제가 아니라 사전등록 기대 근거(모호성 예상)가 실제 구조 지표로 "
        "뒷받침되지 않은 expectation-basis 문제로 분리되며, 엔진/분류기 결함은 발견되지 않았다. "
        "임계값·위치선택·기존 실패 결과는 변경하지 않는다.\n"
    )
    lines.append("## 4. 실패·UNKNOWN 및 보존 사항\n")
    lines.append(f"- 신규 패널 실패 쌍: {summary['overall']['failed_pair_ids'] if summary['overall']['failed_pair_ids'] else '없음'}")
    unknowns = summary.get("unknown_or_failed_details", [])
    if unknowns:
        for item in unknowns:
            metrics = ""
            if item.get("selected_ca_rmsd_min") is not None:
                metrics = f", CA RMSD 최소 {float(item['selected_ca_rmsd_min']):.3f} Å, fident {item.get('alignment_fident')}, alnlen {item.get('alignment_alnlen')}"
            lines.append(
                f"- `{item['pair_id']}` ({item.get('query_pdb')}→{item.get('reference_pdb')}) "
                f"[{'통과·모호성 보존' if item.get('gate_pass') else '실패'}]: "
                f"expected={item['expected_primary_call']}, observed={item['observed_primary_label']} "
                f"(call={item['observed_call']}, status={item['observed_status']}, selected={'; '.join(item.get('selected_site_calls', []))}{metrics}; "
                f"reason={item.get('unresolved_reason') or 'evaluated'})"
            )
        lines.append(
            "- 위 실패는 사전등록 기대 판정과 동결 평가 결과의 불일치이며, 사후 임계값/기대값 변경 없이 실패로 보존한다.\n"
        )
    else:
        lines.append("- 신규 패널에서 UNKNOWN/실패로 남은 쌍은 없으며, 모든 관측을 사전등록 규칙대로 보존했다.\n")
    lines.append(
        "- 기존 실패 `P_02`, `P_03`, `N_10`, `N_15`(old31)와 `S_03`, `A_01`, `A_02`, `N_03`(prior17)을 그대로 보존하고 "
        "기존 31쌍 27/31, prior17 13/17, exact-label 12/17을 변경하지 않았다. 실패·결측·UNKNOWN은 삭제/교체하지 않았다.\n"
    )
    lines.append("## 5. 한계·표본\n")
    for limit in pre_reg["selection_protocol"].get("sample_size_limits", []):
        lines.append(f"- {limit}")
    lines.append(
        "- 본 패널은 17쌍/21개 PDB의 소규모 큐레이션 패널이며, 이전 참조·대체·대조·2.5.4 패널 서열과 "
        "전체 서열이 일치하는 후보는 엄격 독립 패널에서 제외했다. 선택된 21개 PDB는 해당 서열과 정확 일치가 "
        "없지만, 리간드 6종과 일부 문헌은 이전 패널과 겹친다. 새 패널이 보편적 독립성/일반화 성능을 보장하지 "
        "않는다. 위 결과는 탐색적 감사이며 중앙 수용/외부 독립 검증이 아니다.\n"
    )
    lines.append("## 6. W3 인터페이스 계약\n")
    lines.append("- 복합 쌍 키: `(panel_id, pair_id)`; 위치 키: `query_site_key`/`reference_site_key` (frozen site_key 형식).")
    lines.append(
        "- 필수 열: `panel_id, pair_id, pair_position_id, query_site_key, reference_site_key, query_pdb, reference_pdb, "
        "position_status, position_primary_call, position_observed_call, position_reason, pair_observed_call, gate_pass, frozen_baseline_preserved`."
    )
    lines.append("- W3는 새 패널을 별도 버전으로 소비하고 기존 31쌍/prior17/97경계·277/573/대체 증적을 재작성하지 않는다. 상세는 `w3_column_contract.json`/`.md` 참조.\n")
    lines.append("## 7. 재현 명령과 증적 파일\n")
    lines.append("```bash")
    lines.append("python3 benchmarks/docking_search_v2/step11_stage2_5_5_w2_independent_panel_and_ambiguity.py")
    lines.append("python3 benchmarks/docking_search_v2/step11_stage2_5_5_w2_independent_panel_and_ambiguity.py --verify-only")
    lines.append("python3 -m pytest -q tests/unit/test_step11_stage2_5_5_w2_independent_panel_and_ambiguity.py")
    lines.append("python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_5_w2_independent_panel_and_ambiguity.py tests/unit/test_step11_stage2_5_5_w2_independent_panel_and_ambiguity.py")
    lines.append("```")
    lines.append(
        "- 증적 디렉터리: `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/`; "
        "대형 정렬 캐시: `~/.betelgeuze/benchmarks/step11_stage2_5_5/w2/alignments/` (CI는 부재 시 skip)."
    )
    lines.append(
        "- 주요 파일: `pre_registration.json`, `SELECTION_PROTOCOL.ko.md`, `independence_audit.tsv/json`, "
        "`candidate_position_ledger.tsv`, `position_results.tsv`, `pair_results.tsv`, `panel_summary.json`, "
        "`ambiguity_failure_analysis.json`, `w3_column_contract.json`, `w3_column_contract.md`, `REPORT.ko.md`, `sha256_manifest.json`."
    )
    lines.append("- P0-01 검증 하드닝 커밋: `0d35be86ec07d0b33ed81b65d877130661ed29fe` (기존 Stage 2.5.4 검증기 반례 차단, 기존 31쌍/17쌍 결과 보존).\n")
    lines.append("## 8. 미해결 사항\n")
    lines.append(
        "- P1-01 범위 내 신규 패널 필수 항목은 모두 평가·기록 완료. 남은 제한은 소규모 표본, 정확 서열 일치 후보 제외, "
        "리간드/문헌 일부 재사용이며, 이는 결과에 명시했다. 기존 실패는 의도적으로 보존했고 중앙 수용은 별도다."
    )
    return "\n".join(lines) + "\n"


def _expected_summary_fields(
    pre_reg: Mapping[str, Any],
    pair_rows: Sequence[Mapping[str, Any]],
    position_rows: Sequence[Mapping[str, Any]],
    recomputed: Mapping[str, Any],
    baseline: Mapping[str, Any],
    mmseqs_info: Mapping[str, Any],
    compatibility: Mapping[str, Any],
    completeness: Mapping[str, Any],
) -> dict[str, Any]:
    prior_ref_pdbs = sorted(
        p for p, v in pre_reg["sequence_overlap_audit"].items() if v["prior_reference_fasta_exact_matches"]
    )
    prior_alt_q = sorted(
        p for p, v in pre_reg["sequence_overlap_audit"].items() if v["prior_alt_query_hash_exact_match"]
    )
    prior_alt_r = sorted(
        p for p, v in pre_reg["sequence_overlap_audit"].items() if v["prior_alt_reference_hash_exact_match"]
    )
    old31_exact = {
        p: v["old31_control_exact_matches"]
        for p, v in pre_reg["sequence_overlap_audit"].items()
        if v["old31_control_exact_matches"]
    }
    ligand_overlap = dict(pre_reg["ligand_overlap_audit"])
    ligand_overlap["target_ccd_overlap_with_old31"] = ligand_overlap.get("direct_target_ccd_overlap_with_old31", [])
    return {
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
        "independence": {
            k: pre_reg["independence_audit"][k]
            for k in (
                "old31_unique_pdbs",
                "old31_pdb_overlap",
                "prior17_panel_pdbs",
                "prior17_panel_pdb_overlap",
                "domain_review_97_pdb_overlap",
                "strict277_pdb_overlap",
                "all573_pdb_overlap",
                "prior_alt_pdb_overlap",
                "prior_local_cif_files_scanned",
                "prior_local_cif_pdb_overlap",
                "prior_reference_fasta_sequences",
                "old31_pair_count",
                "prior17_pair_count",
                "candidate_PDB_pair_overlap_with_old31_or_prior17_pairs",
            )
        },
        "sequence_overlaps": {
            "prior_reference_exact_pdbs": prior_ref_pdbs,
            "prior_alt_query_exact_pdbs": prior_alt_q,
            "prior_alt_reference_exact_pdbs": prior_alt_r,
            "old31_exact_pdbs": old31_exact,
        },
        "candidate_pool_audit": pre_reg["candidate_pool_audit"],
        "ligand_overlap": ligand_overlap,
        "literature_overlaps": pre_reg["literature_overlap_audit"],
        "mmseqs": mmseqs_info,
        "compatibility_evidence": compatibility,
        "frozen_inputs_count": len(pre_reg["frozen_inputs"]),
        "legacy_control_denominator_preserved": 31,
        "legacy_pass_count_preserved": EXPECTED_OLD31_PASS,
        "legacy_failed_pair_ids_preserved": sorted(EXPECTED_OLD31_FAILED),
        "prior17_denominator_preserved": 17,
        "prior17_pass_count_preserved": EXPECTED_PRIOR17_PASS,
        "prior17_failed_pair_ids_preserved": EXPECTED_PRIOR17_FAILED,
        "pre_registration_file": "pre_registration.json",
        "protocol_file": "SELECTION_PROTOCOL.ko.md",
        "report_file": "REPORT.ko.md",
        "ambiguity_analysis_file": "ambiguity_failure_analysis.json",
        "w3_contract_file": "w3_column_contract.json",
    }


def run_audit(
    *,
    pre_registration_path: Path | str = PRE_REGISTRATION_PATH,
    work_dir: Path | str = WORK_DIR,
    evidence_dir: Path | str = EVIDENCE_DIR,
) -> dict[str, Any]:
    pre_path = Path(pre_registration_path)
    work = Path(work_dir)
    ev = Path(evidence_dir)
    ev.mkdir(parents=True, exist_ok=True)
    pre_reg = load_pre_registration(pre_path)
    protocol = pre_path.parent / "SELECTION_PROTOCOL.ko.md"
    if protocol.exists() and protocol.resolve() == PROTOCOL_PATH.resolve():
        if sha256_file(protocol) != PROTOCOL_SHA256:
            raise AuditError("SELECTION_PROTOCOL.ko.md SHA mismatch")
    baseline = verify_old_baseline_preserved(pre_reg)
    mmseqs_info = verify_pinned_mmseqs()
    roster = pre_reg["panel_roster"]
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
    order = [p["pair_id"] for p in roster]
    pair_rows.sort(key=lambda r: order.index(r["pair_id"]))
    position_rows.sort(key=lambda r: (r["pair_id"], r["pair_position_id"]))
    completeness = verify_pair_and_position_completeness(pre_reg, pair_rows, position_rows)
    # Cross-validate in-memory rows via the ledger recomputation path before writing.
    recomputed = recompute_from_ledgers(
        pre_reg,
        [serialize_row_for_tsv(row) for row in pair_rows],
        [serialize_row_for_tsv(row) for row in position_rows],
    )
    independence_rows = build_independence_rows(pre_reg)
    ledger_rows = build_ledger_rows(pre_reg)
    ambiguity = build_ambiguity_failure_analysis()
    compatibility = {
        "old31_pair_count": 31,
        "old31_pass_count": EXPECTED_OLD31_PASS,
        "old31_failed_pair_ids": sorted(EXPECTED_OLD31_FAILED),
        "prior17_pair_count": 17,
        "prior17_pass_count": EXPECTED_PRIOR17_PASS,
        "prior17_failed_pair_ids": EXPECTED_PRIOR17_FAILED,
        "prior17_exact_label_matches": EXPECTED_PRIOR17_EXACT_LABEL_MATCHES,
        "old_evidence_files_untouched": True,
        "old_s254_pair_results_sha256": sha256_file(OLD_EVIDENCE_DIR / "pair_results.tsv"),
        "old_s254_position_results_sha256": sha256_file(OLD_EVIDENCE_DIR / "position_results.tsv"),
    }
    expected_fields = _expected_summary_fields(
        pre_reg, pair_rows, position_rows, recomputed, baseline, mmseqs_info, compatibility, completeness
    )
    generated = utc_now()
    summary = dict(expected_fields)
    summary["generated_at_utc"] = generated
    summary["alignment_cache"] = alignment_meta
    # Write evidence outputs.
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
            "schema_id": "betelgeuze.step11_stage2_5_5_w2_independence_audit/1.0.0",
            "panel_id": PANEL_ID,
            "frozen_independence_audit": pre_reg["independence_audit"],
            "sequence_overlap_audit": pre_reg["sequence_overlap_audit"],
            "candidate_pool_audit": pre_reg["candidate_pool_audit"],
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
    write_json(ev / "ambiguity_failure_analysis.json", ambiguity)
    write_json(ev / "panel_summary.json", summary)
    contract = build_w3_contract(summary)
    write_json(ev / "w3_column_contract.json", contract)
    (ev / "w3_column_contract.md").write_text(build_w3_contract_md(contract), encoding="utf-8")
    report = build_report(pre_reg, pair_rows, position_rows, summary, ambiguity, ev)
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


def verify_committed_provenance(evidence_dir: Path | str = EVIDENCE_DIR) -> dict[str, Any]:
    """Verify evidence files are exactly the committed blobs at current HEAD."""
    ev = Path(evidence_dir)
    git_dir = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "--git-dir"],
        capture_output=True, text=True, check=False,
    )
    if git_dir.returncode != 0:
        raise AuditError("git repository unavailable for provenance verification")
    for commit in (P0_HARDENING_COMMIT, PRE_REGISTRATION_COMMIT):
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "cat-file", "-e", f"{commit}^{{commit}}"],
            capture_output=True, text=True, check=False,
        )
        if proc.returncode != 0:
            raise AuditError(f"frozen commit unavailable: {commit}")
    try:
        archive.source_tip(ROOT, EVIDENCE_DIR, PRE_REGISTRATION_COMMIT)
        fixture = archive.transcript(ROOT)
        if fixture.read_bytes() != subprocess.check_output(
            ["git", "-C", str(ROOT), "show", f"HEAD:{archive.FIXTURE.as_posix()}"]
        ):
            raise AuditError("M55 fixture differs from HEAD")
    except (ValueError, subprocess.CalledProcessError) as exc:
        raise AuditError(str(exc)) from exc
    rel_dir = EVIDENCE_DIR.resolve().relative_to(ROOT.resolve()).as_posix()
    tree_proc = subprocess.run(
        ["git", "-C", str(ROOT), "ls-tree", "-r", "-z", "HEAD", "--", rel_dir],
        capture_output=True, check=False,
    )
    if tree_proc.returncode != 0:
        raise AuditError("cannot list committed Stage 2.5.5 evidence tree")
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
            raise AuditError(f"nested committed evidence path: {name}")
        if name in committed:
            raise AuditError(f"duplicate committed evidence entry: {name}")
        committed[name] = blob_sha
    actual_files = {p.name for p in ev.iterdir() if p.is_file() and not p.name.endswith(".tmp")}
    if actual_files != set(committed):
        raise AuditError(
            f"evidence file set mismatch vs HEAD: missing={sorted(set(committed) - actual_files)}, extra={sorted(actual_files - set(committed))}"
        )
    for name, blob_sha in sorted(committed.items()):
        blob_proc = subprocess.run(
            ["git", "-C", str(ROOT), "cat-file", "blob", blob_sha],
            capture_output=True, check=False,
        )
        if blob_proc.returncode != 0:
            raise AuditError(f"cannot read committed blob for {name}")
        if (ev / name).read_bytes() != blob_proc.stdout:
            raise AuditError(f"committed provenance mismatch for evidence file: {name}")
    head = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=False,
    )
    if head.returncode != 0:
        raise AuditError("cannot resolve HEAD")
    return {
        "git_verified": True,
        "head_commit": head.stdout.strip(),
        "pre_registration_commit": PRE_REGISTRATION_COMMIT,
        "p0_hardening_commit": P0_HARDENING_COMMIT,
        "files_verified": len(committed),
    }


def verify_only(
    evidence_dir: Path | str = EVIDENCE_DIR, *, check_provenance: bool = True
) -> dict[str, Any]:
    ev = Path(evidence_dir)
    manifest_ok = verify_sha256_manifest(ev)
    provenance = verify_committed_provenance(ev) if check_provenance else {"git_verified": False}
    pre_path = ev / "pre_registration.json"
    if sha256_file(pre_path) != PRE_REGISTRATION_SHA256:
        raise AuditError("pre-registration SHA mismatch in evidence directory")
    if sha256_file(ev / "SELECTION_PROTOCOL.ko.md") != PROTOCOL_SHA256:
        raise AuditError("protocol SHA mismatch in evidence directory")
    pre_reg = load_pre_registration(pre_path)
    pair_rows = read_tsv_strict(ev / "pair_results.tsv", PAIR_RESULT_COLUMNS)
    position_rows = read_tsv_strict(ev / "position_results.tsv", POSITION_RESULT_COLUMNS)
    completeness = verify_pair_and_position_completeness(pre_reg, pair_rows, position_rows)
    recomputed = recompute_from_ledgers(pre_reg, pair_rows, position_rows)
    baseline = verify_old_baseline_preserved(pre_reg)
    summary = read_json(ev / "panel_summary.json")
    if summary.get("panel_id") != PANEL_ID or summary.get("schema_id") != SCHEMA_ID:
        raise AuditError("summary panel/schema mismatch")
    try:
        generated = datetime.fromisoformat(str(summary.get("generated_at_utc", "")).replace("Z", "+00:00"))
    except ValueError as exc:
        raise AuditError("summary generated_at_utc is not ISO-8601") from exc
    if generated.tzinfo is None:
        raise AuditError("summary generated_at_utc lacks timezone")
    mmseqs_info = verify_pinned_mmseqs()
    compatibility = {
        "old31_pair_count": 31,
        "old31_pass_count": EXPECTED_OLD31_PASS,
        "old31_failed_pair_ids": sorted(EXPECTED_OLD31_FAILED),
        "prior17_pair_count": 17,
        "prior17_pass_count": EXPECTED_PRIOR17_PASS,
        "prior17_failed_pair_ids": EXPECTED_PRIOR17_FAILED,
        "prior17_exact_label_matches": EXPECTED_PRIOR17_EXACT_LABEL_MATCHES,
        "old_evidence_files_untouched": True,
        "old_s254_pair_results_sha256": sha256_file(OLD_EVIDENCE_DIR / "pair_results.tsv"),
        "old_s254_position_results_sha256": sha256_file(OLD_EVIDENCE_DIR / "position_results.tsv"),
    }
    expected = _expected_summary_fields(
        pre_reg, pair_rows, position_rows, recomputed, baseline, mmseqs_info, compatibility, completeness
    )
    for key, expected_value in expected.items():
        if summary.get(key) != expected_value:
            raise AuditError(f"summary field mismatch after independent recomputation: {key}")
    alignment_cache = summary.get("alignment_cache")
    if not isinstance(alignment_cache, dict) or set(alignment_cache) != {r["pair_id"] for r in pre_reg["panel_roster"]}:
        raise AuditError("summary alignment_cache pair set mismatch")
    pair_by_id = {r["pair_id"]: r for r in pair_rows}
    for pid, cache_row in sorted(alignment_cache.items()):
        if not isinstance(cache_row, dict):
            raise AuditError(f"alignment_cache entry is not an object for {pid}")
        expected_keys = {
            "original_rows", "qualifying_rows", "extended_rows", "matching_extended_rows",
            "original_tsv_sha256", "extended_tsv_sha256",
        }
        if set(cache_row) != expected_keys:
            raise AuditError(f"alignment_cache schema mismatch for {pid}")
        for cache_field, pair_field in (
            ("original_rows", "alignment_original_rows"),
            ("qualifying_rows", "alignment_qualifying_rows"),
            ("extended_rows", "alignment_extended_rows"),
            ("matching_extended_rows", "alignment_extended_matching_rows"),
        ):
            if int(cache_row[cache_field]) != int(pair_by_id[pid][pair_field]):
                raise AuditError(f"alignment_cache count mismatch for {pid}/{cache_field}")
        for digest_field in ("original_tsv_sha256", "extended_tsv_sha256"):
            digest = cache_row[digest_field]
            if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", str(digest)):
                raise AuditError(f"alignment_cache invalid SHA-256 for {pid}/{digest_field}")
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
    ambiguity = read_json(ev / "ambiguity_failure_analysis.json")
    if ambiguity != build_ambiguity_failure_analysis():
        raise AuditError("ambiguity_failure_analysis.json does not match recomputed analysis")
    if ambiguity.get("schema_id") != AMBIGUITY_SCHEMA_ID:
        raise AuditError("ambiguity analysis schema mismatch")
    # Check independence/ledger TSV header + row counts against pre-registration.
    header_indep = list(read_tsv_strict(ev / "independence_audit.tsv", [
        "panel_id", "pdb_id", "roles", "pair_ids", "cif_path", "cif_sha256", "cif_bytes",
        "sequence_id", "sequence_length", "sequence_sha256", "prior_reference_fasta_exact_match",
        "prior_alt_query_hash_exact_match", "prior_alt_reference_hash_exact_match",
        "old31_control_exact_match_count", "old31_control_exact_matches", "old31_pdb_overlap",
        "domain_review_97_pdb_overlap", "strict277_pdb_overlap", "all573_pdb_overlap",
        "prior_alt_pdb_overlap", "prior_local_cif_pdb_overlap", "pubmed_id", "citation_year",
        "title", "citation_title",
    ])[0].keys())
    if "pdb_id" not in header_indep:
        raise AuditError("independence TSV header invalid")
    ledger_rows = read_tsv_strict(ev / "candidate_position_ledger.tsv", [
        "panel_id", "pdb_id", "target_ccd", "site_key", "site_id_tuple", "model_index",
        "auth_asym_id", "label_asym_id", "ccd", "auth_seq_id", "ins_code", "altloc_set",
        "primary_altloc", "occupancy_min", "occupancy_max", "heavy_atom_count",
        "primary_heavy_atom_count", "has_carbon", "structural_annotation_site_ids",
        "structural_annotation_details", "duplicate_flags", "physical_site_flags",
        "member_keys", "pdb_roles", "panel_pair_ids", "panel_target_ccd_for_pdb",
    ])
    if len(ledger_rows) == 0:
        raise AuditError("candidate_position_ledger.tsv is empty")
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
        "ambiguity_pairs": sorted(ambiguity.get("pairs", {})),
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
            "failed_pair_ids": result["summary"]["overall"]["failed_pair_ids"],
            "legacy31_pass": result["legacy_baseline"]["legacy_pass_count"],
            "legacy31_denominator": result["legacy_baseline"]["legacy_panel_count"],
            "prior17_pass": result["legacy_baseline"]["prior17"]["pass_count"],
            "prior17_denominator": result["legacy_baseline"]["prior17"]["denominator"],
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
