#!/usr/bin/env python3
"""Stage 2.5.2 W2: P0 control diagnostics/fresh panel and P1 unresolved-47 audit.

This module is evidence-only and non-sealing.  It reuses the frozen Stage 2.5
and Stage 2.5.1 engine functions/thresholds unchanged, verifies frozen hashes,
evaluates a pre-registered independent fresh control panel, reproduces the
P_02/P_03/N_10 diagnostics from actual coordinates, and audits the frozen 47
unresolved cases.  It never seals a vault, trains a model, docks, or emits a
central approval artifact.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH) not in sys.path:
    sys.path.insert(0, str(BENCH))

import step11_stage2_5_1_w2_followup as followup  # noqa: E402
import step11_stage2_5_w2_pocket_audit as old  # noqa: E402

EVIDENCE_DIR = BENCH / "evidence" / "step11_stage2_5_2" / "w2"
OLD_EVIDENCE_DIR = BENCH / "evidence" / "step11_stage2_5" / "w2"
FOLLOWUP_EVIDENCE_DIR = BENCH / "evidence" / "step11_stage2_5_1" / "w2"
PRE_REG_PATH = EVIDENCE_DIR / "pre_registration.json"
PRE_REG_SHA = "b9f900e50c9ded9759907ab344a1679689960975719b6ceea9fb4b11f4ec3460"
OLD_PRE_PATH = OLD_EVIDENCE_DIR / "pre_registration.json"
FOLLOWUP_PRE_PATH = FOLLOWUP_EVIDENCE_DIR / "pre_registration.json"
OLD_CONTROLS_PATH = OLD_EVIDENCE_DIR / "pocket_controls.tsv"
NEW_CONTROLS_PATH = FOLLOWUP_EVIDENCE_DIR / "new_control_results.tsv"
UPDATED_CASES_PATH = FOLLOWUP_EVIDENCE_DIR / "updated_case_results.tsv"
UPDATED_HITS_PATH = FOLLOWUP_EVIDENCE_DIR / "updated_hit_calls.tsv"
UPDATED_CLUSTERS_PATH = FOLLOWUP_EVIDENCE_DIR / "updated_cluster_results.tsv"
ALT_HITS_PATH = FOLLOWUP_EVIDENCE_DIR / "alternative_hit_results.tsv"
FOLLOWUP_DIAG_PATH = FOLLOWUP_EVIDENCE_DIR / "p02_p03_diagnostics.tsv"
PROTOCOL_PATH = ROOT / "docs" / "protocols" / "SEALED_R5_PROTOCOL_V2_2.md"
OLD_MODULE_PATH = BENCH / "step11_stage2_5_w2_pocket_audit.py"
FOLLOWUP_MODULE_PATH = BENCH / "step11_stage2_5_1_w2_followup.py"

WORK_ROOT_DEFAULT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w2"
)
FRESH_CIF_DIR_DEFAULT = WORK_ROOT_DEFAULT / "control_cif"
OLD_CIF_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w2/control_cif"
)
FOLLOWUP_CIF_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w2/control_cif"
)
ALT_CIF_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w2/prior_cif"
)

ALLOWED_CALLS = {
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "NONCONTACT_CANDIDATE_CHAIN",
    "NO_DOMAIN_HIT",
    "UNRESOLVED_DATA",
}
CASE_CALLS = {
    "SUPPORTED_OVERLAP",
    "INDETERMINATE_OVERLAP",
    "EVALUATED_NO_SUPPORTED_OVERLAP",
    "UNRESOLVED",
}
GROUP_EXPECTED = {
    "positive_homolog": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "nonhomolog_negative": "NO_DOMAIN_HIT",
    "domain_matched_pocket_discordant_negative": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
}
P1_CAUSE_CATEGORIES = (
    "NO_ALTERNATIVE_PDB",
    "STRICT_CHAIN_MAPPING_FAILED",
    "STRICT_LIGAND_UNAVAILABLE",
    "DOMAIN_WEAK_OR_STRUCTURAL",
    "POCKET_DISCORDANT",
    "MISSING_OR_AMBIGUOUS_COORDINATES",
    "OTHER_DOCUMENTED",
)
ALT_ROW_FIELDS_FOR_AUDIT = (
    "pdb_id",
    "frozen_row_index",
    "reference_hash",
    "alt_pdb_id",
    "strict_selection_ok",
    "strict_selection_reason",
    "strict_matching_chain_auth_ids",
    "strict_selected_chain",
    "strict_selected_ligand_ccd",
    "strict_call",
    "strict_primary_pocket_overlap",
    "tolerant_selection_ok",
    "tolerant_selection_reason",
    "tolerant_matching_chain_auth_ids",
    "tolerant_selected_chain",
    "tolerant_selected_ligand_ccd",
    "tolerant_call",
    "tolerant_primary_pocket_overlap",
)

CONTROL_REGISTRY_FIELDS = [
    "control_uid",
    "panel_id",
    "pair_id",
    "group",
    "query_pdb",
    "reference_pdb",
    "expected_primary_call",
    "observed_call",
    "expected_match",
    "gate_pass",
    "gate_rule",
    "query_selected_chain",
    "query_ligand_ccd",
    "query_ligand_role",
    "query_contact_residues",
    "reference_selected_chain",
    "reference_ligand_ccd",
    "reference_ligand_role",
    "reference_contact_residues",
    "n_resolved_ca_pairs",
    "alignment_fraction_resolved",
    "ca_rmsd_angstrom",
    "fraction_ca_within_5A",
    "domain_structurally_supported",
    "n_both_contact",
    "primary_pocket_overlap",
    "unresolved_reason",
    "source_commit",
    "source_evidence_path",
    "source_pre_registration_path",
    "source_pre_registration_sha256",
    "source_file_sha256",
    "source_row_sha256",
    "fixes",
]

NEW_CONTROL_FIELDS = [
    "control_uid",
    "panel_id",
    "pair_id",
    "group",
    "query_pdb",
    "reference_pdb",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "query_ligand_role",
    "reference_ligand_role",
    "expected_primary_call",
    "observed_call",
    "expected_match",
    "gate_pass",
    "gate_rule",
    "query_selected_chain",
    "query_ligand_ccd",
    "query_ligand_auth_chain",
    "query_ligand_label_asym_id",
    "query_ligand_seqid",
    "query_ligand_heavy_atoms",
    "query_contact_residues",
    "reference_selected_chain",
    "reference_ligand_ccd",
    "reference_ligand_auth_chain",
    "reference_ligand_label_asym_id",
    "reference_ligand_seqid",
    "reference_ligand_heavy_atoms",
    "reference_contact_residues",
    "mmseqs_original_fident",
    "mmseqs_original_alnlen",
    "mmseqs_qstart",
    "mmseqs_qend",
    "mmseqs_tstart",
    "mmseqs_tend",
    "mmseqs_evalue",
    "mmseqs_bits",
    "mmseqs_original_rows",
    "mmseqs_qualifying_rows",
    "n_aligned_residue_pairs",
    "n_resolved_ca_pairs",
    "alignment_fraction_resolved",
    "ca_rmsd_angstrom",
    "fraction_ca_within_5A",
    "domain_structurally_supported",
    "n_both_contact",
    "contact_pair_recall_query",
    "contact_pair_recall_reference",
    "contact_jaccard_aligned",
    "query_to_reference_pocket_fraction",
    "reference_to_query_pocket_fraction",
    "primary_pocket_overlap",
    "query_pocket_atom_count",
    "reference_pocket_atom_count",
    "unresolved_reason",
    "rationale",
    "query_cif_sha256",
    "reference_cif_sha256",
]


class AuditError(RuntimeError):
    """Fatal audit consistency error (fail closed)."""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def sha256_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_json(obj: Any) -> str:
    return sha256_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str))


def read_tsv(path: Path | str) -> list[dict[str, str]]:
    path = Path(path)
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def write_tsv(
    path: Path | str, rows: list[dict[str, Any]], fieldnames: list[str]
) -> None:
    old.write_tsv(path, rows, fieldnames)


def write_json(path: Path | str, payload: Any) -> None:
    old.write_json(path, payload)


def write_text(path: Path | str, text: str) -> None:
    old.write_text_atomic(Path(path), text)


def non_sealing_guard() -> dict[str, Any]:
    guard = old.non_sealing_guard()
    guard["stage252_w2_evidence_only"] = True
    guard["central_approval_artifact_issued"] = False
    return guard


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AuditError(message)


def control_uid(panel_id: str, pair_id: str) -> str:
    return f"{panel_id}::{pair_id}"


def fresh_control_gate(group: str, call: str) -> bool:
    expected = GROUP_EXPECTED.get(group)
    if expected is None:
        raise AuditError(f"unknown fresh control group: {group}")
    return call == expected


def control_gate_rule(group: str) -> str:
    expected = GROUP_EXPECTED.get(group)
    if expected is None:
        raise AuditError(f"unknown control group: {group}")
    if group == "nonhomolog_negative":
        return "observed_call == NO_DOMAIN_HIT (strict; weak/domain/pocket calls fail)"
    return f"observed_call == {expected}"


def fresh_pair_success(group: str, call: str) -> bool:
    return fresh_control_gate(group, call)


def verify_file_sha(path: Path | str, expected: str, label: str | None = None) -> dict[str, Any]:
    path = Path(path)
    _require(path.exists(), f"missing expected file: {label or path}")
    actual = old.sha256_file(path)
    _require(actual == expected, f"SHA256 mismatch for {label or path}: {actual} != {expected}")
    return {"path": str(path), "sha256": actual, "bytes": path.stat().st_size}


def _check_freeze_entry(entry: dict[str, Any], label: str, *, n_rows_expected: int | None = None) -> dict[str, Any]:
    rel_path = entry["path"]
    path = ROOT / rel_path
    info = verify_file_sha(path, entry["sha256"], label)
    if n_rows_expected is not None:
        n_rows = len(read_tsv(path))
        _require(n_rows == n_rows_expected, f"row count mismatch for {label}: {n_rows} != {n_rows_expected}")
        info["n_rows"] = n_rows
    return info


def verify_pre_registration() -> dict[str, Any]:
    pre = verify_file_sha(PRE_REG_PATH, PRE_REG_SHA, "stage252 pre_registration")
    with open(PRE_REG_PATH, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    required = {
        "schema_id",
        "baseline_freeze",
        "frozen_protocol_and_engine",
        "new_control_panel_rule",
        "diagnostic_plan",
        "p1_unresolved_followup_plan",
        "contract_for_w3",
        "outputs",
    }
    _require(required <= set(payload), "pre-registration missing required keys")
    _require(
        payload["schema_id"] == "betelgeuze.step11_stage2_5_2_w2_followup_preregistration/1.0.0",
        "unexpected pre-registration schema_id",
    )
    return {"file": pre, "payload": payload}


def verify_frozen_baseline() -> dict[str, Any]:
    pre = json.load(open(PRE_REG_PATH, "r", encoding="utf-8"))
    freeze = pre["baseline_freeze"]
    verified: dict[str, Any] = {}
    for key, label, nkey in (
        ("old_pre_registration", "old_pre_registration", None),
        ("old_controls_tsv", "old_controls_tsv", "n_rows"),
        ("old_summary_json", "old_summary_json", None),
        ("followup_pre_registration", "followup_pre_registration", None),
        ("followup_new_controls_tsv", "followup_new_controls_tsv", "n_rows"),
        ("followup_updated_cases_tsv", "followup_updated_cases_tsv", "n_rows"),
        ("followup_updated_hits_tsv", "followup_updated_hits_tsv", "n_rows"),
        ("followup_alternative_hits_tsv", "followup_alternative_hits_tsv", "n_rows"),
    ):
        verified[key] = _check_freeze_entry(
            freeze[key], label, n_rows_expected=freeze[key].get(nkey)
        )
    engine = pre["frozen_protocol_and_engine"]
    verified["protocol"] = verify_file_sha(PROTOCOL_PATH, engine["protocol_sha256"], "protocol")
    verified["old_module"] = verify_file_sha(
        OLD_MODULE_PATH, engine["old_audit_module_sha256"], "old audit module"
    )
    verified["followup_module"] = verify_file_sha(
        FOLLOWUP_MODULE_PATH, engine["followup_module_sha256"], "followup module"
    )

    old_rows = read_tsv(OLD_CONTROLS_PATH)
    new_rows = read_tsv(NEW_CONTROLS_PATH)
    cases = read_tsv(UPDATED_CASES_PATH)
    hits = read_tsv(UPDATED_HITS_PATH)
    alts = read_tsv(ALT_HITS_PATH)
    clusters = read_tsv(UPDATED_CLUSTERS_PATH)
    _require(len(old_rows) == 13, "old control row count mismatch")
    _require(len(new_rows) == 9, "new control row count mismatch")
    _require(len(cases) == 97, "updated case row count mismatch")
    _require(len(hits) == 431, "updated hit row count mismatch")
    _require(len(alts) == 7233, "alternative hit row count mismatch")
    _require(len(clusters) == 53, "cluster row count mismatch")
    old_pass = [r["pair_id"] for r in old_rows if r["gate_pass"] == "1"]
    new_pass = [r["pair_id"] for r in new_rows if r["gate_pass"] == "1"]
    old_fail = sorted(r["pair_id"] for r in old_rows if r["gate_pass"] != "1")
    new_fail = sorted(r["pair_id"] for r in new_rows if r["gate_pass"] != "1")
    counts = freeze["frozen_baseline_counts"]
    _require(len(old_pass) == counts["old13_panel_pass"] == 11, "old13 pass count mismatch")
    _require(len(new_pass) == counts["new9_panel_pass"] == 8, "new9 pass count mismatch")
    _require(old_fail == sorted(counts["old13_fail"]), "old13 fail IDs mismatch")
    _require(new_fail == sorted(counts["new9_fail"]), "new9 fail IDs mismatch")
    _require(len(old_pass) + len(new_pass) == counts["combined22_pass"] == 19, "combined22 pass mismatch")
    case_counts = Counter(r["updated_case_call"] for r in cases)
    _require(dict(case_counts) == counts["case_calls"], "case call counts mismatch")
    _require(case_counts["UNRESOLVED"] == counts["unresolved_cases"] == 47, "unresolved count mismatch")
    _require(sum(1 for r in cases if r["updated_case_call"] == "UNRESOLVED") == 47, "roster size mismatch")
    alt_pdbs = {r["alt_pdb_id"] for r in alts}
    ref_alt = {(r["reference_hash"], r["alt_pdb_id"]) for r in alts}
    _require(len(alt_pdbs) == counts["alternative_pdbs"] == 2179, "alt PDB count mismatch")
    _require(len(alts) == counts["alternative_pairs"] == 7233, "alt pair count mismatch")
    _require(len(ref_alt) == counts["reference_alt_pairs"] == 3529, "reference-alt pair count mismatch")
    _require(len(cases) == counts["cases"] == 97, "case count mismatch")
    _require(len(hits) == counts["hit_instances"] == 431, "hit count mismatch")
    _require(len(clusters) == counts["clusters"] == 53, "cluster count mismatch")
    return {
        "verified_files": verified,
        "old_rows": old_rows,
        "new_rows": new_rows,
        "updated_cases": cases,
        "updated_hits": hits,
        "alternative_hits": alts,
        "updated_clusters": clusters,
        "counts": counts,
    }


def fresh_control_hashes(pre: dict[str, Any]) -> dict[str, str]:
    provenance = pre["new_control_panel_rule"]["cif_provenance"]
    return {pdb_id: str(meta["sha256"]) for pdb_id, meta in provenance.items()}


def verify_fresh_panel_disjointness(pre: dict[str, Any]) -> dict[str, Any]:
    panel = pre["new_control_panel_rule"]
    pairs = panel["pairs"]
    _require(len(pairs) == 9, "fresh panel must contain 9 pairs")
    _require(len(panel["success_conditions"]) >= 6, "fresh panel conditions missing")
    fresh_ids: set[str] = set()
    for pair in pairs:
        fresh_ids.update([pair["query_pdb"], pair["reference_pdb"]])
        expected = GROUP_EXPECTED[pair["group"]]
        _require(pair["expected_primary_call"] == expected, f"pair expected call mismatch: {pair['pair_id']}")
    _require(len(fresh_ids) == 18, "fresh panel must contain 18 unique PDBs")
    old_rows = read_tsv(OLD_CONTROLS_PATH)
    new_rows = read_tsv(NEW_CONTROLS_PATH)
    cases = read_tsv(UPDATED_CASES_PATH)
    hit_rows = read_tsv(UPDATED_HITS_PATH)
    alt_rows = read_tsv(ALT_HITS_PATH)
    used: set[str] = set()
    for row in old_rows:
        used.update([row["query_pdb"], row["reference_pdb"]])
    for row in new_rows:
        used.update([row["query_pdb"], row["reference_pdb"]])
    used.update(row["pdb_id"] for row in cases)
    used.update(row["pdb_id"] for row in hit_rows)
    for row in alt_rows:
        used.add(row["alt_pdb_id"])
    overlap = sorted(fresh_ids & used)
    _require(not overlap, f"fresh control PDBs overlap frozen universe: {overlap}")
    hash_map = fresh_control_hashes(pre)
    _require(set(hash_map) == fresh_ids, "fresh CIF hash map/panel PDB mismatch")
    return {
        "fresh_pdbs": sorted(fresh_ids),
        "frozen_universe_size": len(used),
        "overlap": overlap,
        "all_disjoint": True,
        "control_cif_sha256": hash_map,
    }


def _fresh_control_row(context: dict[str, Any], pair: dict[str, Any]) -> dict[str, Any]:
    mm = context.get("control_mmseqs") or {}
    q_selection = context.get("q_selection") or {}
    r_selection = context.get("r_selection") or {}
    domain = context.get("domain_metrics") or {}
    contact = context.get("contact_metrics") or {}
    overlap = (context.get("overlap_by_radius") or {}).get(3.0) or {}
    q_chain = context.get("q_chain")
    r_chain = context.get("r_chain")
    q_lig = context.get("q_ligand")
    r_lig = context.get("r_ligand")
    if q_chain is None and q_selection.get("ok"):
        q_chain = q_selection.get("chain")
    if r_chain is None and r_selection.get("ok"):
        r_chain = r_selection.get("chain")
    if q_lig is None and q_selection.get("ok"):
        q_lig = q_selection.get("ligand")
    if r_lig is None and r_selection.get("ok"):
        r_lig = r_selection.get("ligand")
    q_contact = context.get("q_contact_indices")
    r_contact = context.get("r_contact_indices")
    if q_contact is None or len(q_contact) == 0:
        if q_selection.get("ok"):
            q_contact = q_selection.get("contact_indices")
    if r_contact is None or len(r_contact) == 0:
        if r_selection.get("ok"):
            r_contact = r_selection.get("contact_indices")
    original = context.get("original_row") or {}
    return {
        "pair_id": pair["pair_id"],
        "group": pair["group"],
        "query_pdb": pair["query_pdb"],
        "reference_pdb": pair["reference_pdb"],
        "query_target_ligand_ccd": pair["query_target_ligand_ccd"],
        "reference_target_ligand_ccd": pair["reference_target_ligand_ccd"],
        "query_ligand_role": pair["query_ligand_role"],
        "reference_ligand_role": pair["reference_ligand_role"],
        "expected_primary_call": pair["expected_primary_call"],
        "observed_call": context.get("call"),
        "expected_match": context.get("expected_match"),
        "gate_pass": context.get("gate_pass"),
        "gate_rule": (
            control_gate_rule(pair["group"])
            if pair["group"] in GROUP_EXPECTED
            else "diagnostic reproduction only (no control gate)"
        ),
        "query_selected_chain": q_chain.auth if q_chain else None,
        "query_ligand_ccd": q_lig.ccd if q_lig else None,
        "query_ligand_auth_chain": q_lig.auth if q_lig else None,
        "query_ligand_label_asym_id": q_lig.label if q_lig else None,
        "query_ligand_seqid": q_lig.seqid if q_lig else None,
        "query_ligand_heavy_atoms": q_lig.heavy_count if q_lig else None,
        "query_contact_residues": len(q_contact) if q_contact is not None else 0,
        "reference_selected_chain": r_chain.auth if r_chain else None,
        "reference_ligand_ccd": r_lig.ccd if r_lig else None,
        "reference_ligand_auth_chain": r_lig.auth if r_lig else None,
        "reference_ligand_label_asym_id": r_lig.label if r_lig else None,
        "reference_ligand_seqid": r_lig.seqid if r_lig else None,
        "reference_ligand_heavy_atoms": r_lig.heavy_count if r_lig else None,
        "reference_contact_residues": len(r_contact) if r_contact is not None else 0,
        "mmseqs_original_fident": old.safe_float(original.get("fident")),
        "mmseqs_original_alnlen": old.safe_float(original.get("alnlen")),
        "mmseqs_qstart": old.safe_float(original.get("qstart")),
        "mmseqs_qend": old.safe_float(original.get("qend")),
        "mmseqs_tstart": old.safe_float(original.get("tstart")),
        "mmseqs_tend": old.safe_float(original.get("tend")),
        "mmseqs_evalue": old.safe_float(original.get("evalue")),
        "mmseqs_bits": old.safe_float(original.get("bits")),
        "mmseqs_original_rows": mm.get("original_rows"),
        "mmseqs_qualifying_rows": mm.get("qualifying_rows"),
        "n_aligned_residue_pairs": domain.get("n_aligned_residue_pairs"),
        "n_resolved_ca_pairs": domain.get("n_resolved_ca_pairs"),
        "alignment_fraction_resolved": domain.get("alignment_fraction_resolved"),
        "ca_rmsd_angstrom": domain.get("ca_rmsd_angstrom"),
        "fraction_ca_within_5A": domain.get("fraction_of_resolved_ca_pairs_within_5A"),
        "domain_structurally_supported": domain.get("domain_structurally_supported"),
        "n_both_contact": contact.get("n_aligned_pair_both_contact"),
        "contact_pair_recall_query": contact.get("contact_pair_recall_query"),
        "contact_pair_recall_reference": contact.get("contact_pair_recall_reference"),
        "contact_jaccard_aligned": contact.get("contact_jaccard_aligned"),
        "query_to_reference_pocket_fraction": overlap.get("query_to_reference_atom_fraction"),
        "reference_to_query_pocket_fraction": overlap.get("reference_to_query_atom_fraction"),
        "primary_pocket_overlap": context.get("primary_pocket_overlap"),
        "query_pocket_atom_count": overlap.get("query_pocket_atom_count"),
        "reference_pocket_atom_count": overlap.get("reference_pocket_atom_count"),
        "unresolved_reason": context.get("unresolved_reason"),
        "rationale": pair["rationale"],
        "query_cif_sha256": pair.get("query_cif_sha256"),
        "reference_cif_sha256": pair.get("reference_cif_sha256"),
    }


def evaluate_fresh_controls(
    pre: dict[str, Any], work_dir: Path, cif_dir: Path
) -> dict[str, Any]:
    panel = pre["new_control_panel_rule"]
    pairs = panel["pairs"]
    hash_map = fresh_control_hashes(pre)
    structure_cache: dict[str, Any] = {}
    contexts: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    search_root = work_dir / "fresh_control_mmseqs"
    search_root.mkdir(parents=True, exist_ok=True)
    for pair in pairs:
        pair_id = pair["pair_id"]
        for pdb_id in (pair["query_pdb"], pair["reference_pdb"]):
            if pdb_id in structure_cache:
                continue
            cif = cif_dir / f"{pdb_id}.cif.gz"
            _require(cif.exists(), f"missing fresh control CIF: {cif}")
            _require(
                old.sha256_file(cif) == pair[f"{'query' if pdb_id == pair['query_pdb'] else 'reference'}_cif_sha256"],
                f"fresh control CIF hash mismatch: {pdb_id}",
            )
            _require(
                pair[f"{'query' if pdb_id == pair['query_pdb'] else 'reference'}_cif_sha256"] == hash_map[pdb_id],
                f"fresh control CIF hash not registered: {pdb_id}",
            )
            structure_cache[pdb_id] = old.parse_structure(
                cif, expected_sha=hash_map[pdb_id]
            )
        query_side = followup.select_control_side_target_ccd(
            structure_cache[pair["query_pdb"]], pair["query_target_ligand_ccd"], {}
        )
        reference_side = followup.select_control_side_target_ccd(
            structure_cache[pair["reference_pdb"]], pair["reference_target_ligand_ccd"], {}
        )
        base = {
            "is_control": True,
            "group": pair["group"],
            "pair_id": pair_id,
            "query_pdb": pair["query_pdb"],
            "reference_pdb": pair["reference_pdb"],
            "query_target_ligand_ccd": pair["query_target_ligand_ccd"],
            "reference_target_ligand_ccd": pair["reference_target_ligand_ccd"],
            "query_ligand_role": pair["query_ligand_role"],
            "reference_ligand_role": pair["reference_ligand_role"],
            "expected_primary_call": pair["expected_primary_call"],
            "rationale": pair["rationale"],
        }
        if not query_side.get("ok") or not reference_side.get("ok"):
            context = old.make_empty_context(base)
            context["q_selection"] = query_side
            context["r_selection"] = reference_side
            context["call"] = "UNRESOLVED_DATA"
            context["unresolved_reason"] = (
                f"fresh_control_selection_failed:q={query_side.get('reason')};"
                f"r={reference_side.get('reason')}"
            )
            context["expected_match"] = context["call"] == pair["expected_primary_call"]
            context["gate_pass"] = fresh_control_gate(pair["group"], context["call"])
            context["control_mmseqs"] = {
                "original_rows": 0,
                "qualifying_rows": 0,
                "extended_run": False,
            }
            contexts.append(context)
            rows.append(_fresh_control_row(context, pair))
            continue
        pair_dir = search_root / pair_id
        pair_dir.mkdir(parents=True, exist_ok=True)
        q_fasta = pair_dir / "query.fasta"
        t_fasta = pair_dir / "target.fasta"
        old.write_fasta_map(q_fasta, {f"fresh_query_{pair_id}": query_side["chain"].sequence})
        old.write_fasta_map(t_fasta, {f"fresh_target_{pair_id}": reference_side["chain"].sequence})
        original_result = old.run_mmseqs_easy_search(
            q_fasta,
            t_fasta,
            pair_dir / "original.tsv",
            pair_dir / "tmp_original",
            old.MMSEQS_ORIGINAL_FIELDS,
            log_path=pair_dir / "original.log",
        )
        qualifying = [
            row
            for row in original_result["rows"]
            if float(row["fident"]) >= 0.30 and int(float(row["alnlen"])) >= 50
        ]
        if not qualifying:
            context = old.make_empty_context(base)
            context.update(
                {
                    "q_selection": query_side,
                    "r_selection": reference_side,
                    "call": "NO_DOMAIN_HIT",
                }
            )
            context["expected_match"] = context["call"] == pair["expected_primary_call"]
            context["gate_pass"] = fresh_control_gate(pair["group"], context["call"])
            context["control_mmseqs"] = {
                "original_rows": len(original_result["rows"]),
                "qualifying_rows": 0,
                "extended_run": False,
                "original_output_sha256": original_result["output_sha256"],
            }
            contexts.append(context)
            rows.append(_fresh_control_row(context, pair))
            continue
        qualifying.sort(key=old.mmseqs_row_sort_key, reverse=True)
        chosen = qualifying[0]
        extended_result = old.run_mmseqs_easy_search(
            q_fasta,
            t_fasta,
            pair_dir / "extended.tsv",
            pair_dir / "tmp_extended",
            old.MMSEQS_EXTENDED_FIELDS,
            log_path=pair_dir / "extended.log",
        )
        matching_extended = []
        for row in extended_result["rows"]:
            ok, _reason = old.validate_rerun_against_frozen(chosen, row)
            if ok:
                matching_extended.append(row)
        matching_extended.sort(key=old.mmseqs_row_sort_key, reverse=True)
        extended_chosen = matching_extended[0] if matching_extended else None
        context = old.evaluate_selected_pair(
            base,
            query_side,
            reference_side,
            chosen,
            extended_chosen,
            reason_prefix_candidate="control_query",
            reason_prefix_reference="control_reference",
        )
        context["control_mmseqs"] = {
            "original_rows": len(original_result["rows"]),
            "qualifying_rows": len(qualifying),
            "selected_original": {
                "fident": float(chosen["fident"]),
                "alnlen": int(float(chosen["alnlen"])),
                "qstart": int(float(chosen["qstart"])),
                "qend": int(float(chosen["qend"])),
                "tstart": int(float(chosen["tstart"])),
                "tend": int(float(chosen["tend"])),
                "evalue": float(chosen["evalue"]),
                "bits": float(chosen["bits"]),
            },
            "extended_run": True,
            "extended_matching_rows": len(matching_extended),
            "original_output_sha256": original_result["output_sha256"],
            "extended_output_sha256": extended_result["output_sha256"],
        }
        context["expected_match"] = context["call"] == pair["expected_primary_call"]
        context["gate_pass"] = fresh_control_gate(pair["group"], context["call"])
        contexts.append(context)
        rows.append(_fresh_control_row(context, pair))

    observed_calls = [str(c.get("call")) for c in contexts]
    panel_gate_pass = all(bool(r["gate_pass"]) for r in rows)
    group_counts: dict[str, dict[str, int]] = {}
    for group in GROUP_EXPECTED:
        group_rows = [r for r in rows if r["group"] == group]
        group_counts[group] = {
            "total": len(group_rows),
            "pass": sum(1 for r in group_rows if r["gate_pass"]),
            "fail": sum(1 for r in group_rows if not r["gate_pass"]),
            "expected_call": GROUP_EXPECTED[group],
        }
    return {
        "contexts": contexts,
        "rows": rows,
        "summary": {
            "panel_id": "stage252_fresh9",
            "denominator_pairs": len(rows),
            "denominator_pdbs": 18,
            "expected_pairs": 9,
            "panel_gate_pass": panel_gate_pass,
            "panel_success": f"{sum(1 for r in rows if r['gate_pass'])}/{len(rows)} pairs pass strict gate",
            "group_counts": group_counts,
            "observed_call_counts": dict(sorted(Counter(observed_calls).items())),
            "failing_pair_ids": [r["pair_id"] for r in rows if not r["gate_pass"]],
            "failure_policy": panel["success_conditions"]["failure_policy"],
            "success_conditions": panel["success_conditions"],
            "panel_gate_rule": "all 9 pairs pass exact expected call + group-specific strict gate",
        },
    }


def _resolve_control_cif(pdb_id: str, hash_map: dict[str, str], dirs: list[Path]) -> Path:
    expected = hash_map[pdb_id]
    for directory in dirs:
        candidate = directory / f"{pdb_id}.cif.gz"
        if candidate.exists() and old.sha256_file(candidate) == expected:
            return candidate
    raise AuditError(f"no cached control CIF with expected hash for {pdb_id}")


def _diagnostic_pair(
    *,
    diagnostic_id: str,
    pair_id: str,
    pair_group: str,
    query_pdb: str,
    reference_pdb: str,
    query_ccd: str,
    reference_ccd: str,
    query_role: str,
    reference_role: str,
    query_sequence: str,
    reference_sequence: str,
    hash_map: dict[str, str],
    search_dir: Path,
    expected_call: str,
) -> dict[str, Any]:
    old_dirs = [OLD_CIF_DIR, FOLLOWUP_CIF_DIR, FRESH_CIF_DIR_DEFAULT]
    q_cif = _resolve_control_cif(query_pdb, hash_map, old_dirs)
    r_cif = _resolve_control_cif(reference_pdb, hash_map, old_dirs)
    q_structure = old.parse_structure(q_cif, expected_sha=hash_map[query_pdb])
    r_structure = old.parse_structure(r_cif, expected_sha=hash_map[reference_pdb])
    q_side = followup.select_control_side_target_ccd(q_structure, query_ccd, {})
    r_side = followup.select_control_side_target_ccd(r_structure, reference_ccd, {})
    base = {
        "is_control": True,
        "group": pair_group,
        "pair_id": pair_id,
        "query_pdb": query_pdb,
        "reference_pdb": reference_pdb,
        "query_cif_sha256": hash_map[query_pdb],
        "reference_cif_sha256": hash_map[reference_pdb],
        "query_cif_path": str(q_cif),
        "reference_cif_path": str(r_cif),
        "query_target_ligand_ccd": query_ccd,
        "reference_target_ligand_ccd": reference_ccd,
        "query_ligand_role": query_role,
        "reference_ligand_role": reference_role,
        "expected_primary_call": expected_call,
        "rationale": f"diagnostic {diagnostic_id}",
    }
    if not q_side.get("ok") or not r_side.get("ok"):
        return {
            "diagnostic_id": diagnostic_id,
            "pair_id": pair_id,
            "query_pdb": query_pdb,
            "reference_pdb": reference_pdb,
            "query_cif_sha256": hash_map[query_pdb],
            "reference_cif_sha256": hash_map[reference_pdb],
            "query_cif_path": str(q_cif),
            "reference_cif_path": str(r_cif),
            "query_ligand_ccd": query_ccd,
            "reference_ligand_ccd": reference_ccd,
            "query_ligand_role": query_role,
            "reference_ligand_role": reference_role,
            "observed_call": "UNRESOLVED_DATA",
            "unresolved_reason": (
                f"selection_failed:q={q_side.get('reason')};r={r_side.get('reason')}"
            ),
            "reproduction_ok": False,
        }
    pair_dir = search_dir / diagnostic_id
    pair_dir.mkdir(parents=True, exist_ok=True)
    q_fasta = pair_dir / "query.fasta"
    t_fasta = pair_dir / "target.fasta"
    old.write_fasta_map(q_fasta, {f"diag_query_{diagnostic_id}": query_sequence})
    old.write_fasta_map(t_fasta, {f"diag_target_{diagnostic_id}": reference_sequence})
    original_result = old.run_mmseqs_easy_search(
        q_fasta,
        t_fasta,
        pair_dir / "original.tsv",
        pair_dir / "tmp_original",
        old.MMSEQS_ORIGINAL_FIELDS,
        log_path=pair_dir / "original.log",
    )
    qualifying = [
        row
        for row in original_result["rows"]
        if float(row["fident"]) >= 0.30 and int(float(row["alnlen"])) >= 50
    ]
    context = old.make_empty_context(base)
    if not qualifying:
        context.update(
            {
                "q_selection": q_side,
                "r_selection": r_side,
                "call": "NO_DOMAIN_HIT",
            }
        )
    else:
        qualifying.sort(key=old.mmseqs_row_sort_key, reverse=True)
        chosen = qualifying[0]
        extended_result = old.run_mmseqs_easy_search(
            q_fasta,
            t_fasta,
            pair_dir / "extended.tsv",
            pair_dir / "tmp_extended",
            old.MMSEQS_EXTENDED_FIELDS,
            log_path=pair_dir / "extended.log",
        )
        matches = []
        for row in extended_result["rows"]:
            ok, _reason = old.validate_rerun_against_frozen(chosen, row)
            if ok:
                matches.append(row)
        matches.sort(key=old.mmseqs_row_sort_key, reverse=True)
        context = old.evaluate_selected_pair(
            base,
            q_side,
            r_side,
            chosen,
            matches[0] if matches else None,
            reason_prefix_candidate="diag_query",
            reason_prefix_reference="diag_reference",
        )
    # Enrich diagnostic context with actual selection fields even for no-hit cases.
    context["q_selection"] = q_side
    context["r_selection"] = r_side
    row = _fresh_control_row(context, base)
    row["diagnostic_id"] = diagnostic_id
    row["pair_id"] = pair_id
    row["observed_call"] = context.get("call")
    row["domain_structurally_supported"] = (
        (context.get("domain_metrics") or {}).get("domain_structurally_supported")
    )
    row["fraction_ca_within_5A"] = (
        (context.get("domain_metrics") or {}).get("fraction_of_resolved_ca_pairs_within_5A")
    )
    row["selected_reference_chain"] = r_side.get("chain").auth if r_side.get("ok") else None
    row["selected_reference_ligand_ccd"] = (
        r_side.get("ligand").ccd if r_side.get("ok") else None
    )
    row["selected_reference_ligand_seqid"] = (
        r_side.get("ligand").seqid if r_side.get("ok") else None
    )
    row["selected_reference_contact_count"] = (
        r_side.get("contact_count") if r_side.get("ok") else None
    )
    row["selected_query_chain"] = q_side.get("chain").auth if q_side.get("ok") else None
    row["selected_query_contact_count"] = (
        q_side.get("contact_count") if q_side.get("ok") else None
    )
    return row


def _metric_match(
    actual: Any, expected: Any, label: str, tolerance: float = 1e-5
) -> tuple[bool, dict[str, Any]]:
    actual_value = old.safe_float(actual)
    expected_value = old.safe_float(expected)
    if actual_value is None or expected_value is None:
        return False, {
            "label": label,
            "actual": actual,
            "expected": expected,
            "match": False,
            "reason": "missing_or_non_numeric",
        }
    match = abs(actual_value - expected_value) <= tolerance
    return match, {
        "label": label,
        "actual": actual_value,
        "expected": expected_value,
        "abs_diff": abs(actual_value - expected_value),
        "match": match,
    }


def evaluate_diagnostics(pre: dict[str, Any], work_dir: Path) -> dict[str, Any]:
    old_pre = json.load(open(OLD_PRE_PATH, "r", encoding="utf-8"))
    follow_pre = json.load(open(FOLLOWUP_PRE_PATH, "r", encoding="utf-8"))
    old_hash = old_pre["control_panel"]["control_cif_sha256"]
    follow_hash = follow_pre["control_panel_independent_v1"]["new_control_cif_sha256"]
    hash_map = {**old_hash, **follow_hash}
    old_rows = {r["pair_id"]: r for r in read_tsv(OLD_CONTROLS_PATH)}
    new_rows = {r["pair_id"]: r for r in read_tsv(NEW_CONTROLS_PATH)}
    follow_diag = read_tsv(FOLLOWUP_DIAG_PATH)
    fol_rows = [
        r
        for r in follow_diag
        if r["pair_id"] == "P_02" and r["reference_ligand_ccd"] == "FOL"
    ]
    _require(bool(fol_rows), "followup P_02 FOL diagnostic row missing")

    work_search = work_dir / "diagnostic_mmseqs"
    # P_02 uses W2 reference chain A NAP / FOL full polymer sequences from structures.
    q_structure = old.parse_structure(
        _resolve_control_cif("4DFR", hash_map, [OLD_CIF_DIR, FOLLOWUP_CIF_DIR]),
        expected_sha=hash_map["4DFR"],
    )
    r_struct = old.parse_structure(
        _resolve_control_cif("1RX2", hash_map, [OLD_CIF_DIR, FOLLOWUP_CIF_DIR]),
        expected_sha=hash_map["1RX2"],
    )
    qm_tx = followup.select_control_side_target_ccd(q_structure, "MTX", {})
    r_nap = followup.select_control_side_target_ccd(r_struct, "NAP", {})
    r_fol = followup.select_control_side_target_ccd(r_struct, "FOL", {})
    q_sequence = qm_tx["chain"].sequence
    r_sequence = r_nap["chain"].sequence
    rows: list[dict[str, Any]] = []
    for diag_id, ref_ccd, role, frozen_row in (
        ("P_02_MTX_NAP", "NAP", "cofactor_nucleotide_or_redox", old_rows["P_02"]),
        ("P_02_MTX_FOL", "FOL", "substrate_or_product", fol_rows[0]),
    ):
        row = _diagnostic_pair(
            diagnostic_id=diag_id,
            pair_id="P_02",
            pair_group="diagnostic_control_failure",
            query_pdb="4DFR",
            reference_pdb="1RX2",
            query_ccd="MTX",
            reference_ccd=ref_ccd,
            query_role="drug_or_inhibitor",
            reference_role=role,
            query_sequence=q_sequence,
            reference_sequence=r_sequence,
            hash_map=hash_map,
            search_dir=work_search,
            expected_call=str(frozen_row.get("observed_call", "")),
        )
        checks = []
        frozen_call_key = "observed_call" if "observed_call" in frozen_row else "call"
        call_ok = row["observed_call"] == frozen_row.get(frozen_call_key)
        checks.append({"label": "observed_call", "actual": row["observed_call"], "expected": frozen_row.get(frozen_call_key), "match": call_ok})
        if "call" in frozen_row and "observed_call" not in frozen_row:
            call_ok = row["observed_call"] == frozen_row.get("call")
            checks[-1]["expected"] = frozen_row.get("call")
            checks[-1]["match"] = call_ok
        metric_pairs = []
        if "q_observed_hit_call" in frozen_row:  # pragma: no cover - legacy schema guard
            metric_pairs.append(("observed_call", "q_observed_hit_call"))
        # Compare frozen fields shared by old controls/followup diagnostics.
        def pick(expected_key: str, actual_key: str | None = None) -> None:
            if expected_key in frozen_row and frozen_row.get(expected_key) not in ("", "NA", None):
                ok, check = _metric_match(row.get(actual_key or expected_key), frozen_row.get(expected_key), expected_key)
                checks.append(check)

        for key in (
            "n_resolved_ca_pairs",
            "alignment_fraction_resolved",
            "ca_rmsd_angstrom",
            "domain_structurally_supported",
            "n_both_contact",
            "primary_pocket_overlap",
            "contact_pair_recall_query",
            "contact_pair_recall_reference",
            "query_to_reference_pocket_fraction",
            "reference_to_query_pocket_fraction",
        ):
            pick(key)
        if "fraction_ca_within_5a" in frozen_row:
            pick("fraction_ca_within_5a", "fraction_ca_within_5A")
        elif "fraction_ca_within_5A" in frozen_row:
            pick("fraction_ca_within_5A", "fraction_ca_within_5A")
        if "n_query_contacts" in frozen_row:
            pick("n_query_contacts", "query_contact_residues")
        if "n_reference_contacts" in frozen_row:
            pick("n_reference_contacts", "reference_contact_residues")
        if "query_contact_residues" in frozen_row:
            pick("query_contact_residues")
        if "reference_contact_residues" in frozen_row:
            pick("reference_contact_residues")
        if "contact_recall_q" in frozen_row:
            pick("contact_recall_q", "contact_pair_recall_query")
        if "contact_recall_r" in frozen_row:
            pick("contact_recall_r", "contact_pair_recall_reference")
        if "q_to_r_overlap" in frozen_row:
            pick("q_to_r_overlap", "query_to_reference_pocket_fraction")
        if "r_to_q_overlap" in frozen_row:
            pick("r_to_q_overlap", "reference_to_query_pocket_fraction")
        row["checks"] = checks
        row["metrics_match_frozen"] = all(c.get("match") for c in checks)
        row["frozen_call"] = frozen_row.get(frozen_call_key) or frozen_row.get("call")
        if diag_id == "P_02_MTX_NAP":
            row["ligand_role_statement"] = (
                "4DFR bound MTX (drug_or_inhibitor) is compared against 1RX2 NAP "
                "(cofactor_nucleotide_or_redox); 1RX2 also contains FOL "
                "(substrate_or_product) in a different bound pose/ligand role."
            )
            row["expected_ligand_role_check"] = {
                "query_MTX": "drug_or_inhibitor",
                "reference_NAP": "cofactor_nucleotide_or_redox",
                "reference_FOL": "substrate_or_product",
                "selected_reference_ligand_by_old_rule": r_nap["ligand"].ccd,
                "selected_chain": r_nap["chain"].auth,
                "n_eligible_ligands_in_1RX2": r_nap.get("n_eligible_ligands"),
                "n_target_ccd_ligands_NAP": r_nap.get("n_target_ccd_ligands"),
                "n_target_ccd_ligands_FOL": r_fol.get("n_target_ccd_ligands"),
            }
        else:
            row["expected_ligand_role_check"] = {
                "query_MTX": "drug_or_inhibitor",
                "reference_FOL": "substrate_or_product",
                "selected_reference_ligand_by_old_rule": r_fol["ligand"].ccd,
                "selected_chain": r_fol["chain"].auth,
            }
        rows.append(row)

    p03 = old_rows["P_03"]
    p03_row_data = _diagnostic_pair(
        diagnostic_id="P_03_AQ4_AQ4",
        pair_id="P_03",
        pair_group="diagnostic_control_failure",
        query_pdb="1M17",
        reference_pdb="4HJO",
        query_ccd="AQ4",
        reference_ccd="AQ4",
        query_role="drug_or_inhibitor",
        reference_role="drug_or_inhibitor",
        query_sequence=_resolve_old_control_sequence("1M17", "AQ4", hash_map),
        reference_sequence=_resolve_old_control_sequence("4HJO", "AQ4", hash_map),
        hash_map=hash_map,
        search_dir=work_search,
        expected_call=p03["expected_primary_call"],
    )
    p03_checks = []
    p03_keys = (
        "n_resolved_ca_pairs",
        "alignment_fraction_resolved",
        "ca_rmsd_angstrom",
        "fraction_of_resolved_ca_pairs_within_5A",
        "domain_structurally_supported",
        "n_both_contact",
        "primary_pocket_overlap",
        "contact_pair_recall_query",
        "contact_pair_recall_reference",
        "query_to_reference_pocket_fraction",
        "reference_to_query_pocket_fraction",
    )
    for key in p03_keys:
        actual_key = "fraction_ca_within_5A" if key == "fraction_of_resolved_ca_pairs_within_5A" else key
        if p03.get(key) not in ("", "NA", None):
            ok, check = _metric_match(p03_row_data.get(actual_key), p03.get(key), key)
            p03_checks.append(check)
    p03_checks.append({"label": "observed_call", "actual": p03_row_data["observed_call"], "expected": p03["observed_call"], "match": p03_row_data["observed_call"] == p03["observed_call"]})
    p03_row_data["checks"] = p03_checks
    p03_row_data["metrics_match_frozen"] = all(c.get("match") for c in p03_checks)
    p03_row_data["frozen_call"] = p03["observed_call"]
    p03_row_data["ca_rmsd_threshold_gap_angstrom"] = 4.084668 - 4.0
    p03_row_data["overlap_threshold_comparison"] = {
        "primary_pocket_overlap": p03_row_data.get("primary_pocket_overlap"),
        "overlap_supported_threshold": 0.5,
        "overlap_supported": (p03_row_data.get("primary_pocket_overlap") or 0.0) >= 0.5,
        "max_ca_rmsd_threshold": 4.0,
        "ca_rmsd_threshold_gap": 4.084668 - 4.0,
        "domain_structurally_supported": p03_row_data.get("domain_structurally_supported"),
    }
    rows.append(p03_row_data)

    n10 = new_rows["N_10"]
    # 3CS9/1OPL chain sequences are read from parsed structures.
    q_nil_struct = old.parse_structure(
        _resolve_control_cif("3CS9", hash_map, [OLD_CIF_DIR, FOLLOWUP_CIF_DIR]),
        expected_sha=hash_map["3CS9"],
    )
    r_myr_struct = old.parse_structure(
        _resolve_control_cif("1OPL", hash_map, [OLD_CIF_DIR, FOLLOWUP_CIF_DIR]),
        expected_sha=hash_map["1OPL"],
    )
    q_nil = followup.select_control_side_target_ccd(q_nil_struct, "NIL", {})
    r_myr = followup.select_control_side_target_ccd(r_myr_struct, "MYR", {})
    n10_row_data = _diagnostic_pair(
        diagnostic_id="N_10_NIL_MYR",
        pair_id="N_10",
        pair_group="diagnostic_control_failure",
        query_pdb="3CS9",
        reference_pdb="1OPL",
        query_ccd="NIL",
        reference_ccd="MYR",
        query_role="drug_or_inhibitor",
        reference_role="lipid_or_acyl_or_retinoid",
        query_sequence=q_nil["chain"].sequence,
        reference_sequence=r_myr["chain"].sequence,
        hash_map=hash_map,
        search_dir=work_search,
        expected_call=n10["expected_primary_call"],
    )
    n10_checks = []
    n10_keys = (
        "n_resolved_ca_pairs",
        "alignment_fraction_resolved",
        "ca_rmsd_angstrom",
        "fraction_of_resolved_ca_pairs_within_5A",
        "domain_structurally_supported",
        "n_both_contact",
        "primary_pocket_overlap",
        "query_to_reference_pocket_fraction",
        "reference_to_query_pocket_fraction",
    )
    for key in n10_keys:
        actual_key = "fraction_ca_within_5A" if key == "fraction_of_resolved_ca_pairs_within_5A" else key
        if n10.get(key) not in ("", "NA", None):
            ok, check = _metric_match(n10_row_data.get(actual_key), n10.get(key), key)
            n10_checks.append(check)
    n10_checks.append({"label": "observed_call", "actual": n10_row_data["observed_call"], "expected": n10["observed_call"], "match": n10_row_data["observed_call"] == n10["observed_call"]})
    n10_row_data["checks"] = n10_checks
    n10_row_data["metrics_match_frozen"] = all(c.get("match") for c in n10_checks)
    n10_row_data["frozen_call"] = n10["observed_call"]
    n10_row_data["domain_vs_pocket_statement"] = {
        "domain_structurally_supported": n10_row_data.get("domain_structurally_supported"),
        "observed_call": n10_row_data.get("observed_call"),
        "expected_call": n10.get("expected_primary_call"),
        "call_mismatch_reason": (
            "domain_structurally_supported is false (CA RMSD 5.028837 A > 4.0 threshold); "
            "the observed call is WEAK_DOMAIN_NO_POCKET_SUPPORT rather than "
            "DOMAIN_ALIGNED_NO_POCKET_OVERLAP; pocket overlap is 0.0."
        ),
    }
    rows.append(n10_row_data)

    all_match = all(bool(r.get("metrics_match_frozen")) for r in rows)
    summary = {
        "schema_id": "stage11_stage2_5_2_w2_diagnostics_v1",
        "purpose": pre["diagnostic_plan"]["purpose"],
        "success_criteria": pre["diagnostic_plan"]["success_criteria"],
        "all_numeric_and_call_reproductions_match": all_match,
        "rows": rows,
        "cause_analysis": {
            "P_02": {
                "failure_domain": "control_expectation_and_ligand_role_selection",
                "findings": [
                    "The frozen old control expectation SUPPORTED_DOMAIN_POCKET_OVERLAP fails for both 1RX2 NAP and FOL under the old ligand ranking rule because 1RX2 has multiple ligands and the ranked reference ligand differs from the ligand intended by role.",
                    "MTX (drug_or_inhibitor) vs NAP (cofactor_nucleotide_or_redox) gives primary_pocket_overlap 0.265873 (PARTIAL), while MTX vs the 1RX2 FOL (substrate_or_product) gives overlap 0.872928 (SUPPORTED).",
                    "This is not a coordinate or alignment failure: CA RMSD 0.946281 A, 159 resolved CA pairs, alignment fraction 0.816+ and contact overlap are reproducible from actual coordinates.",
                    "Correct scientific handling is to keep the frozen failure and report ligand role/selection divergence; no threshold/ligand substitution is applied.",
                ],
            },
            "P_03": {
                "failure_domain": "decision_criterion_boundary",
                "findings": [
                    "CA RMSD 4.084668 A exceeds the frozen 4.0 A threshold by 0.084668 A; domain_structurally_supported is false.",
                    "Pocket overlap 0.885350 is above 0.5, so the call is forced to INDETERMINATE_WEAK_DOMAIN_POCKET rather than SUPPORTED_DOMAIN_POCKET_OVERLAP.",
                    "No threshold change is permitted; this is an honest boundary failure of the frozen criterion.",
                ],
            },
            "N_10": {
                "failure_domain": "decision_criterion_and_control_expectation_mismatch",
                "findings": [
                    "CA RMSD 5.028837 A > 4.0 A, so domain_structurally_supported is false; pocket overlap 0.0 falls below the supported/partial thresholds.",
                    "The expected call DOMAIN_ALIGNED_NO_POCKET_OVERLAP requires a structurally supported domain, so the frozen engine returns WEAK_DOMAIN_NO_POCKET_SUPPORT (precedence).",
                    "Both domain alignment and pocket discordance contribute; the frozen gate expectation and frozen engine precedence are documented without modification.",
                ],
            },
        },
    }
    return {"rows": rows, "summary": summary}


def _resolve_old_control_sequence(
    pdb_id: str, target_ccd: str, hash_map: dict[str, str]
) -> str:
    cif = _resolve_control_cif(pdb_id, hash_map, [OLD_CIF_DIR, FOLLOWUP_CIF_DIR])
    structure = old.parse_structure(cif, expected_sha=hash_map[pdb_id])
    selection = followup.select_control_side_target_ccd(structure, target_ccd, {})
    if not selection.get("ok"):
        raise AuditError(f"cannot select {pdb_id}/{target_ccd}: {selection.get('reason')}")
    return str(selection["chain"].sequence)


def classify_unresolved_cause(
    *,
    baseline_call: str,
    n_alternatives: int,
    strict_selection_success: int,
    strict_resolved_calls: int,
    strict_reasons: list[str],
    tolerant_resolved_calls: int,
) -> tuple[str, str]:
    """Deterministic P1 cause category from frozen row-level facts."""
    if n_alternatives == 0:
        if baseline_call == "UNRESOLVED_DATA":
            return "NO_ALTERNATIVE_PDB", "no mapped alternative PDB exists for this hit"
        if baseline_call == "WEAK_DOMAIN_NO_POCKET_SUPPORT":
            return "DOMAIN_WEAK_OR_STRUCTURAL", "baseline weak-domain call; no alternative PDB exists"
        if baseline_call == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP":
            return "POCKET_DISCORDANT", "baseline pocket-discordant call; no alternative PDB exists"
        return "OTHER_DOCUMENTED", f"baseline call {baseline_call} with no alternative PDB"
    if strict_selection_success == 0:
        if strict_reasons and all(r == "no_prior_chain_matches_reference_full_sequence" for r in strict_reasons):
            return "STRICT_CHAIN_MAPPING_FAILED", "strict exact chain mapping found no matching prior chain among alternatives"
        if any("ligand" in r or "contact" in r or "ccd" in r for r in strict_reasons):
            return "STRICT_LIGAND_UNAVAILABLE", "strict chain match existed but no eligible ligand/contact"
        return "OTHER_DOCUMENTED", "strict selection failed for mixed/other reasons"
    if strict_resolved_calls == 0:
        return "MISSING_OR_AMBIGUOUS_COORDINATES", "strict selection succeeded but no resolved alignment/CA coordinates"
    return "OTHER_DOCUMENTED", "strict alternative yielded a resolved call; inspect row"


def classify_hit_primary_cause(row: dict[str, Any], alt_rows: list[dict[str, str]]) -> tuple[str, str]:
    n_alt = int(float(row.get("n_alternatives") or 0))
    strict_ok = int(float(row.get("n_alt_strict_selection_success") or 0))
    strict_resolved = int(float(row.get("n_alt_strict_resolved_calls") or 0))
    tolerant_resolved = int(float(row.get("n_alt_tolerant_resolved_calls") or 0))
    reasons = sorted({r.get("strict_selection_reason", "") for r in alt_rows if r.get("strict_selection_ok") != "1"})
    return classify_unresolved_cause(
        baseline_call=str(row.get("baseline_call")),
        n_alternatives=n_alt,
        strict_selection_success=strict_ok,
        strict_resolved_calls=strict_resolved,
        strict_reasons=reasons,
        tolerant_resolved_calls=tolerant_resolved,
    )


def _safe_num(value: Any, default: float = 0.0) -> float:
    parsed = old.safe_float(value)
    return default if parsed is None else float(parsed)


def _parse_chain_list(value: str | None) -> list[str]:
    if not value or value in ("NA", "None", "[]", "-"):
        return []
    text = str(value).strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            return sorted(str(item) for item in parsed)
        except json.JSONDecodeError:
            pass
    return sorted(part for part in text.replace(";", ",").split(",") if part)


def _worker_map_alt(args: tuple[str, str, str, dict[str, str]]) -> dict[str, Any]:
    alt_pdb_id, cif_path, expected_sha, seq_map = args
    result: dict[str, Any] = {
        "alt_pdb_id": alt_pdb_id,
        "cif_path": cif_path,
        "expected_sha256": expected_sha,
        "sha_ok": False,
        "parse_error": None,
        "reference_sequences": {},
    }
    try:
        path = Path(cif_path)
        if not path.exists():
            result["parse_error"] = "missing_cif"
            return result
        actual_sha = old.sha256_file(path)
        result["actual_sha256"] = actual_sha
        if expected_sha != actual_sha:
            result["parse_error"] = "sha_mismatch"
            return result
        result["sha_ok"] = True
        structure = old.parse_structure(path, expected_sha=expected_sha)
    except Exception as error:  # pragma: no cover - defensive worker boundary
        result["parse_error"] = f"parse_failed:{type(error).__name__}:{error}"
        return result
    for ref_hash in sorted(seq_map):
        ref_seq = seq_map[ref_hash]
        strict_chains: list[str] = []
        tolerant_chains: list[str] = []
        for chain_index, chain in enumerate(structure.polymer_chains):
            if old.map_chain_to_full(chain, ref_seq, chain_index=chain_index) is not None:
                strict_chains.append(chain.auth)
            if followup.map_chain_to_full_tolerant(chain, ref_seq) is not None:
                tolerant_chains.append(chain.auth)
        result["reference_sequences"][ref_hash] = {
            "strict_matching_chain_auth_ids": sorted(set(strict_chains)),
            "tolerant_matching_chain_auth_ids": sorted(set(tolerant_chains)),
        }
    return result


def audit_alt_mappings(
    alt_rows: list[dict[str, str]],
    followup_pre: dict[str, Any],
    cache_path: Path,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Verify frozen strict/tolerant chain matches for all unique unresolved47 alt pairs."""
    scope = followup_pre["followup_scope"]["alternative_prior_pdbs"]
    expected_hashes = dict(scope["alt_cif_sha256"])
    # Reference sequences: recover via old fixture target sequences by reference hash.
    old_pre = json.load(open(OLD_PRE_PATH, "r", encoding="utf-8"))
    fixture = old.load_stage25_fixture(old_pre)
    ref_sequences = fixture["target_sequences"]
    unique_pdbs = sorted({r["alt_pdb_id"] for r in alt_rows})
    refs_by_pdb: dict[str, set[str]] = defaultdict(set)
    for row in alt_rows:
        refs_by_pdb[row["alt_pdb_id"]].add(row["reference_hash"])
    if cache_path.exists() and not force:
        cached = json.load(open(cache_path, "r", encoding="utf-8"))
        if cached.get("unique_pdbs") == unique_pdbs and cached.get("schema_id") == "stage252_alt_mapping_audit_v1":
            return cached
    tasks = []
    for alt_pdb in unique_pdbs:
        cif = ALT_CIF_DIR / f"{alt_pdb}.cif.gz"
        seq_map = {
            ref_hash: ref_sequences[ref_hash]
            for ref_hash in refs_by_pdb[alt_pdb]
            if ref_hash in ref_sequences
        }
        tasks.append((alt_pdb, str(cif), expected_hashes[alt_pdb], seq_map))
    results_by_pdb: dict[str, dict[str, Any]] = {}
    started = time.time()
    # Parallel process workers only if cache path is local; use 2 to respect CPU limits.
    with ProcessPoolExecutor(max_workers=2) as executor:
        for item in executor.map(_worker_map_alt, tasks):
            results_by_pdb[item["alt_pdb_id"]] = item
    parse_failures = [p for p, item in results_by_pdb.items() if item.get("parse_error")]
    payload = {
        "schema_id": "stage252_alt_mapping_audit_v1",
        "generated_at_utc": utc_now(),
        "unique_pdbs": unique_pdbs,
        "n_unique_pdbs": len(unique_pdbs),
        "n_reference_alt_pairs": sum(len(v) for v in refs_by_pdb.values()),
        "results_by_pdb": results_by_pdb,
        "parse_failures": parse_failures,
        "elapsed_seconds": round(time.time() - started, 3),
    }
    write_json(cache_path, payload)
    return payload


def verify_frozen_alt_rows(
    alt_rows: list[dict[str, str]], mapping_audit: dict[str, Any]
) -> dict[str, Any]:
    mismatches: list[dict[str, Any]] = []
    checked = 0
    results = mapping_audit["results_by_pdb"]
    for row in alt_rows:
        alt_pdb = row["alt_pdb_id"]
        ref_hash = row["reference_hash"]
        item = results.get(alt_pdb, {})
        per_ref = item.get("reference_sequences", {}).get(ref_hash, {})
        strict_recomputed = per_ref.get("strict_matching_chain_auth_ids")
        tolerant_recomputed = per_ref.get("tolerant_matching_chain_auth_ids")
        if strict_recomputed is None or tolerant_recomputed is None:
            mismatches.append({"alt_pdb_id": alt_pdb, "reference_hash": ref_hash, "error": "missing_mapping_result"})
            continue
        strict_frozen = _parse_chain_list(row.get("strict_matching_chain_auth_ids"))
        tolerant_frozen = _parse_chain_list(row.get("tolerant_matching_chain_auth_ids"))
        checked += 1
        if strict_recomputed != strict_frozen or tolerant_recomputed != tolerant_frozen:
            mismatches.append(
                {
                    "alt_pdb_id": alt_pdb,
                    "reference_hash": ref_hash,
                    "row": row.get("frozen_row_index"),
                    "strict_recomputed": strict_recomputed,
                    "strict_frozen": strict_frozen,
                    "tolerant_recomputed": tolerant_recomputed,
                    "tolerant_frozen": tolerant_frozen,
                }
            )
    return {"checked_rows": checked, "mismatch_count": len(mismatches), "mismatches": mismatches[:50]}


def verify_selected_alt_evidence(
    alt_rows: list[dict[str, str]], followup_pre: dict[str, Any]
) -> dict[str, Any]:
    """Independently re-select ligand/contacts for frozen strict/tolerant resolved rows."""
    scope = followup_pre["followup_scope"]["alternative_prior_pdbs"]
    expected_hashes = scope["alt_cif_sha256"]
    fixture = old.load_stage25_fixture(
        json.load(open(OLD_PRE_PATH, "r", encoding="utf-8"))
    )
    ref_sequences = fixture["target_sequences"]
    selected_rows = [
        r
        for r in alt_rows
        if r.get("strict_selection_ok") == "1" or r.get("tolerant_selection_ok") == "1"
    ]
    structure_cache: dict[str, Any] = {}
    results: list[dict[str, Any]] = []
    for row in selected_rows:
        alt_pdb = row["alt_pdb_id"]
        ref_hash = row["reference_hash"]
        if alt_pdb not in structure_cache:
            cif = ALT_CIF_DIR / f"{alt_pdb}.cif.gz"
            structure_cache[alt_pdb] = old.parse_structure(cif, expected_sha=expected_hashes[alt_pdb])
        structure = structure_cache[alt_pdb]
        ref_seq = ref_sequences[ref_hash]
        strict_sel = followup.select_prior_side_with_mapper(
            ref_hash,
            alt_pdb,
            structure,
            ref_seq,
            {},
            tolerant=False,
        )
        tolerant_sel = followup.select_prior_side_with_mapper(
            ref_hash,
            alt_pdb,
            structure,
            ref_seq,
            {},
            tolerant=True,
        )
        # Reuse cached contacts: select_prior_side_with_mapper builds its own cache; pass same empty cache per call.
        checks = {
            "pdb_id": row.get("pdb_id"),
            "frozen_row_index": row.get("frozen_row_index"),
            "alt_pdb_id": alt_pdb,
            "reference_hash": ref_hash,
            "frozen_strict_selection_ok": row.get("strict_selection_ok"),
            "frozen_strict_call": row.get("strict_call"),
            "frozen_tolerant_selection_ok": row.get("tolerant_selection_ok"),
            "frozen_tolerant_call": row.get("tolerant_call"),
            "strict_recomputed_ok": bool(strict_sel.get("ok")),
            "strict_recomputed_chain": strict_sel.get("chain").auth if strict_sel.get("ok") else None,
            "strict_recomputed_ligand_ccd": strict_sel.get("ligand").ccd if strict_sel.get("ok") else None,
            "strict_recomputed_contact_count": strict_sel.get("contact_count") if strict_sel.get("ok") else None,
            "tolerant_recomputed_ok": bool(tolerant_sel.get("ok")),
            "tolerant_recomputed_chain": tolerant_sel.get("chain").auth if tolerant_sel.get("ok") else None,
            "tolerant_recomputed_ligand_ccd": tolerant_sel.get("ligand").ccd if tolerant_sel.get("ok") else None,
            "tolerant_recomputed_contact_count": tolerant_sel.get("contact_count") if tolerant_sel.get("ok") else None,
            "actual_coordinates": True,
        }
        strict_ok_match = (str(row.get("strict_selection_ok")) == "1") == bool(strict_sel.get("ok"))
        tolerant_ok_match = (str(row.get("tolerant_selection_ok")) == "1") == bool(tolerant_sel.get("ok"))
        checks["selection_ok_match"] = strict_ok_match and tolerant_ok_match
        if strict_sel.get("ok"):
            checks["strict_selected_chain_match"] = strict_sel["chain"].auth == row.get("strict_selected_chain")
            checks["strict_ligand_ccd_match"] = strict_sel["ligand"].ccd == row.get("strict_selected_ligand_ccd")
            checks["strict_contact_count_match"] = int(strict_sel.get("contact_count") or 0) == int(float(row.get("strict_contact_count") or 0))
        if tolerant_sel.get("ok"):
            checks["tolerant_selected_chain_match"] = tolerant_sel["chain"].auth == row.get("tolerant_selected_chain")
            checks["tolerant_ligand_ccd_match"] = tolerant_sel["ligand"].ccd == row.get("tolerant_selected_ligand_ccd")
            checks["tolerant_contact_count_match"] = int(tolerant_sel.get("contact_count") or 0) == int(float(row.get("tolerant_contact_count") or 0))
        results.append(checks)
    return {
        "n_selected_rows_verified": len(results),
        "all_selection_ok_match": all(r.get("selection_ok_match") for r in results),
        "rows": results,
    }


def _p1_audit(
    pre: dict[str, Any],
    baseline: dict[str, Any],
    followup_pre: dict[str, Any],
    work_dir: Path,
) -> dict[str, Any]:
    cases = baseline["updated_cases"]
    hits = baseline["updated_hits"]
    alts = baseline["alternative_hits"]
    clusters = baseline["updated_clusters"]
    unresolved_ids = [r["pdb_id"] for r in cases if r["updated_case_call"] == "UNRESOLVED"]
    _require(len(unresolved_ids) == 47, "unresolved roster must be 47")
    roster_set = set(unresolved_ids)
    case_by_pdb = {r["pdb_id"]: r for r in cases}
    hits_by_key: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in alts:
        hits_by_key[(row["pdb_id"], row["frozen_row_index"])].append(row)
    unresolved_hits = [h for h in hits if h["pdb_id"] in roster_set]
    _require(len(unresolved_hits) == 166, "unresolved hit roster must be 166")
    subset_alts = [r for r in alts if r["pdb_id"] in roster_set]
    # Roster output.
    roster_rows = []
    for case in cases:
        if case["pdb_id"] not in roster_set:
            continue
        case_hits = [h for h in hits if h["pdb_id"] == case["pdb_id"]]
        roster_rows.append(
            {
                "pdb_id": case["pdb_id"],
                "primary_representative": case["primary_representative"],
                "primary_cluster_loses_all_members": case["primary_cluster_loses_all_members"],
                "all_flags": case["all_flags"],
                "baseline_case_call": case["baseline_case_call"],
                "updated_case_call": case["updated_case_call"],
                "n_hit_instances": case["n_hit_instances"],
                "baseline_n_supported_hits": case["baseline_n_supported_hits"],
                "baseline_n_partial_hits": case["baseline_n_partial_hits"],
                "baseline_n_unresolved_hits": case["baseline_n_unresolved_hits"],
                "hit_frozen_row_indices": ",".join(sorted(h["frozen_row_index"] for h in case_hits)),
                "hit_baseline_calls": ",".join(sorted(set(h["baseline_call"] for h in case_hits))),
                "roster_status": "FROZEN_UNRESOLVED_47",
            }
        )
    # Mapping audit over all 1,944 unique ref-alt pairs.
    cache_path = work_dir / "cache" / "alt_mapping_audit.json"
    mapping_audit = audit_alt_mappings(subset_alts, followup_pre, cache_path)
    mapping_verify = verify_frozen_alt_rows(subset_alts, mapping_audit)
    selected_evidence = verify_selected_alt_evidence(subset_alts, followup_pre)
    # Cause audit per unresolved hit.
    cause_rows: list[dict[str, Any]] = []
    for hit in unresolved_hits:
        key = (hit["pdb_id"], hit["frozen_row_index"])
        alt_rows = hits_by_key.get(key, [])
        cause, detail = classify_hit_primary_cause(hit, alt_rows)
        tolerant_resolved_rows = [
            r
            for r in alt_rows
            if r.get("tolerant_selection_ok") == "1"
            and r.get("tolerant_call") not in ("UNRESOLVED_DATA", "")
        ]
        strict_reasons = sorted({r.get("strict_selection_reason", "") for r in alt_rows if r.get("strict_selection_ok") != "1"})
        tolerant_reasons = sorted({r.get("tolerant_selection_reason", "") for r in alt_rows if r.get("tolerant_selection_ok") != "1"})
        tolerant_examples = [
            {
                "alt_pdb_id": r["alt_pdb_id"],
                "call": r.get("tolerant_call"),
                "primary_pocket_overlap": r.get("tolerant_primary_pocket_overlap"),
                "ca_rmsd_angstrom": r.get("tolerant_ca_rmsd_angstrom"),
                "selected_chain": r.get("tolerant_selected_chain"),
                "selected_ligand_ccd": r.get("tolerant_selected_ligand_ccd"),
                "selected_ligand_role": r.get("tolerant_selected_ligand_role"),
            }
            for r in tolerant_resolved_rows
        ]
        cause_rows.append(
            {
                "pdb_id": hit["pdb_id"],
                "primary_representative": hit["primary_representative"],
                "primary_cluster_loses_all_members": hit["primary_cluster_loses_all_members"],
                "frozen_row_index": hit["frozen_row_index"],
                "query_hash": hit.get("query_hash"),
                "reference_hash": hit.get("reference_hash"),
                "old_primary_prior_pdb_id": hit.get("old_prior_pdb_id"),
                "baseline_call": hit.get("baseline_call"),
                "baseline_unresolved_reason": hit.get("baseline_unresolved_reason"),
                "n_alternatives": hit.get("n_alternatives"),
                "n_alt_rows_observed": len(alt_rows),
                "strict_selection_success": hit.get("n_alt_strict_selection_success"),
                "strict_resolved_calls": hit.get("n_alt_strict_resolved_calls"),
                "tolerant_resolved_calls": hit.get("n_alt_tolerant_resolved_calls"),
                "frozen_tolerant_best_alt_pdb_id": hit.get("tolerant_best_alt_pdb_id"),
                "frozen_tolerant_best_call": hit.get("tolerant_best_evidence"),
                "primary_cause_category": cause,
                "cause_detail": detail,
                "strict_failure_reasons": ";".join(strict_reasons),
                "tolerant_failure_reasons": ";".join(tolerant_reasons),
                "tolerant_resolved_examples_json": json.dumps(tolerant_examples, ensure_ascii=False, sort_keys=True),
                "new_confirmable_under_strict_rule": False,
                "strict_primary_role": "PRIMARY_UNCHANGED",
                "tolerant_role": "SENSITIVITY_ONLY_NEVER_PRIMARY",
                "actual_coordinate_mapping_verified": mapping_verify["mismatch_count"] == 0,
            }
        )
    cause_counts = dict(sorted(Counter(r["primary_cause_category"] for r in cause_rows).items()))
    # Verify category counts expected from frozen baseline.
    _require(len(cause_rows) == 166, "cause audit rows must be 166")
    _require(sum(cause_counts.values()) == 166, "cause category sum mismatch")
    # Sensitivity summary over frozen 7,233 alt rows and unresolved47 subset.
    alt_call_counts = dict(sorted(Counter(r["tolerant_call"] for r in alts if r["tolerant_call"]).items()))
    alt_strict_call_counts = dict(sorted(Counter(r["strict_call"] for r in alts if r["strict_call"]).items()))
    subset_alt_call_counts = dict(sorted(Counter(r["tolerant_call"] for r in subset_alts if r["tolerant_call"]).items()))
    strict_ok_rows_all = sum(1 for r in alts if r.get("strict_selection_ok") == "1")
    strict_resolved_all = sum(1 for r in alts if _safe_num(r.get("strict_n_resolved_ca_pairs")) > 0)
    strict_resolved_subset = sum(1 for r in subset_alts if _safe_num(r.get("strict_n_resolved_ca_pairs")) > 0)
    tolerant_non_unresolved = [
        r for r in alts if r.get("tolerant_selection_ok") == "1" and r.get("tolerant_call") not in ("UNRESOLVED_DATA", "")
    ]
    tolerant_non_unresolved_subset = [
        r for r in subset_alts if r.get("tolerant_selection_ok") == "1" and r.get("tolerant_call") not in ("UNRESOLVED_DATA", "")
    ]
    tolerant_case_ids = sorted(
        {
            r["pdb_id"]
            for r in tolerant_non_unresolved
            if r["pdb_id"] in roster_set
        }
    )
    tolerant_examples = [
        {
            "pdb_id": r["pdb_id"],
            "frozen_row_index": r["frozen_row_index"],
            "alt_pdb_id": r["alt_pdb_id"],
            "tolerant_call": r.get("tolerant_call"),
            "tolerant_primary_pocket_overlap": r.get("tolerant_primary_pocket_overlap"),
            "tolerant_ca_rmsd_angstrom": r.get("tolerant_ca_rmsd_angstrom"),
            "tolerant_selected_chain": r.get("tolerant_selected_chain"),
            "tolerant_selected_ligand_ccd": r.get("tolerant_selected_ligand_ccd"),
            "tolerant_selected_ligand_role": r.get("tolerant_selected_ligand_role"),
        }
        for r in tolerant_non_unresolved_subset
    ]
    selected_alt_rows = [
        {
            "pdb_id": r["pdb_id"],
            "frozen_row_index": r["frozen_row_index"],
            "alt_pdb_id": r["alt_pdb_id"],
            "reference_hash": r["reference_hash"],
            "strict_selection_ok": r.get("strict_selection_ok"),
            "strict_call": r.get("strict_call"),
            "strict_primary_pocket_overlap": r.get("strict_primary_pocket_overlap"),
            "tolerant_selection_ok": r.get("tolerant_selection_ok"),
            "tolerant_call": r.get("tolerant_call"),
            "tolerant_primary_pocket_overlap": r.get("tolerant_primary_pocket_overlap"),
        }
        for r in subset_alts
        if r.get("strict_selection_ok") == "1" or r.get("tolerant_selection_ok") == "1"
    ]
    sensitivity = {
        "schema_id": "stage11_stage2_5_2_w2_sensitivity_v1",
        "principal_rule": pre["p1_unresolved_followup_plan"]["principal_rule"],
        "scope_note": "Sensitivity uses frozen Stage 2.5.1 alternative-hit results as analysis inputs; strict primary outcomes are unchanged. No tolerant mapping is substituted into primary calls.",
        "denominators": {
            "alternative_pdbs": 2179,
            "alternative_hit_rows": 7233,
            "reference_alt_pairs": 3529,
            "unresolved47_hit_rows_with_alternatives": len({(r["pdb_id"], r["frozen_row_index"]) for r in subset_alts}),
            "unresolved47_alt_rows": len(subset_alts),
            "unresolved47_alt_pdbs": len({r["alt_pdb_id"] for r in subset_alts}),
            "unresolved47_reference_alt_pairs": len({(r["reference_hash"], r["alt_pdb_id"]) for r in subset_alts}),
        },
        "strict": {
            "selection_success_rows_all": strict_ok_rows_all,
            "resolved_rows_all": strict_resolved_all,
            "selection_success_rows_unresolved47": sum(1 for r in subset_alts if r.get("strict_selection_ok") == "1"),
            "resolved_rows_unresolved47": strict_resolved_subset,
            "strict_call_counts_all": alt_strict_call_counts,
            "primary_case_call_changes": 0,
            "primary_hit_call_changes": 0,
            "new_confirmable_cases": 0,
        },
        "tolerant": {
            "selection_success_rows_all": sum(1 for r in alts if r.get("tolerant_selection_ok") == "1"),
            "resolved_non_unresolved_rows_all": len(tolerant_non_unresolved),
            "tolerant_call_counts_all": alt_call_counts,
            "unresolved47_non_unresolved_rows": len(tolerant_non_unresolved_subset),
            "unresolved47_tolerant_call_counts": subset_alt_call_counts,
            "unresolved47_cases_with_non_unresolved_tolerant_alt": tolerant_case_ids,
            "unresolved47_cases_count": len(tolerant_case_ids),
            "examples": tolerant_examples,
            "not_primary": True,
        },
        "selected_alt_rows_named": selected_alt_rows,
        "mapping_verification": {
            "unique_pdbs_verified": mapping_audit["n_unique_pdbs"],
            "unique_reference_alt_pairs": mapping_audit["n_reference_alt_pairs"],
            "parse_failures": mapping_audit["parse_failures"],
            "rows_checked": mapping_verify["checked_rows"],
            "mismatch_count": mapping_verify["mismatch_count"],
            "mismatches": mapping_verify["mismatches"],
            "selected_evidence_rows_verified": selected_evidence["n_selected_rows_verified"],
            "all_selected_evidence_match": selected_evidence["all_selection_ok_match"],
            "selected_evidence": selected_evidence["rows"],
        },
        "finding": (
            "No new strict primary confirmation exists: strict selection succeeds for only 1/4,848 unresolved47 alt rows and yields 0 resolved CA pairs. "
            "Tolerant evidence yields non-UNRESOLVED calls for 4 named cases as sensitivity only; it is not substituted into primary outcomes. "
            "Primary transition matrix remains diagonal 7/10/47/33."
        ),
    }
    # Case transitions (97 rows) and matrices.
    # Stage 2.5.2 makes no primary-call changes, so Stage 2.5.1 -> Stage 2.5.2 is
    # the identity transition over the frozen 7/10/47/33 representative calls.
    transition_rows = []
    matrix_base_to_251: dict[str, dict[str, int]] = {}
    stage251_counts = {call: 0 for call in sorted(CASE_CALLS)}
    stage252_counts = {call: 0 for call in sorted(CASE_CALLS)}
    for case in cases:
        baseline_call = case["baseline_case_call"]
        updated_call = case["updated_case_call"]
        stage252_call = updated_call
        stage251_counts[updated_call] += 1
        stage252_counts[stage252_call] += 1
        transition_rows.append(
            {
                "pdb_id": case["pdb_id"],
                "primary_representative": case["primary_representative"],
                "primary_cluster_loses_all_members": case["primary_cluster_loses_all_members"],
                "all_flags": case["all_flags"],
                "baseline_case_call": baseline_call,
                "updated_case_call": updated_call,
                "stage252_case_call": stage252_call,
                "stage252_changed_from_updated": stage252_call != updated_call,
                "transition_baseline_to_updated": f"{baseline_call}->{updated_call}",
                "transition_updated_to_stage252": f"{updated_call}->{stage252_call}",
                "transition_baseline_to_stage252": f"{baseline_call}->{stage252_call}",
                "is_in_frozen_unresolved47": case["pdb_id"] in roster_set,
                "stage252_change_reason": (
                    "none; no new strict evidence in Stage 2.5.2"
                    if stage252_call == updated_call
                    else "primary call changed in Stage 2.5.2; inspect evidence"
                ),
            }
        )
    matrix_base_to_251 = {
        row_call: {
            col_call: sum(
                1
                for c in cases
                if c["baseline_case_call"] == row_call and c["updated_case_call"] == col_call
            )
            for col_call in sorted(CASE_CALLS)
        }
        for row_call in sorted(CASE_CALLS)
    }
    matrix_251_to_252 = {
        row_call: {
            col_call: (stage251_counts[row_call] if row_call == col_call else 0)
            for col_call in sorted(CASE_CALLS)
        }
        for row_call in sorted(CASE_CALLS)
    }
    matrix_base_to_252 = {
        row_call: {
            col_call: sum(
                1
                for c in cases
                if c["baseline_case_call"] == row_call
                and c["updated_case_call"] == col_call
            )
            for col_call in sorted(CASE_CALLS)
        }
        for row_call in sorted(CASE_CALLS)
    }
    # Cluster impact (53 rows) recomputed from updated cases + frozen member lists.
    cluster_rows_out = []
    for cluster in clusters:
        member_ids = [m.strip() for m in cluster["review_member_pdb_ids"].split(",") if m.strip()]
        member_cases = [case_by_pdb[m] for m in member_ids if m in case_by_pdb]
        member_calls = Counter(c["updated_case_call"] for c in member_cases)
        row = dict(cluster)
        frozen_rep_counts = (
            int(cluster.get("representative_n_supported_cases", 0)),
            int(cluster.get("representative_n_indeterminate_cases", 0)),
            int(cluster.get("representative_n_unresolved_cases", 0)),
            int(cluster.get("representative_n_evaluated_no_supported_cases", 0)),
        )
        stage252_counts_tuple = (
            member_calls.get("SUPPORTED_OVERLAP", 0),
            member_calls.get("INDETERMINATE_OVERLAP", 0),
            member_calls.get("UNRESOLVED", 0),
            member_calls.get("EVALUATED_NO_SUPPORTED_OVERLAP", 0),
        )
        cluster_changed = frozen_rep_counts != stage252_counts_tuple
        row.update(
            {
                "stage252_n_supported_cases": member_calls.get("SUPPORTED_OVERLAP", 0),
                "stage252_n_indeterminate_cases": member_calls.get("INDETERMINATE_OVERLAP", 0),
                "stage252_n_unresolved_cases": member_calls.get("UNRESOLVED", 0),
                "stage252_n_evaluated_no_supported_cases": member_calls.get("EVALUATED_NO_SUPPORTED_OVERLAP", 0),
                "stage252_any_supported_case": member_calls.get("SUPPORTED_OVERLAP", 0) > 0,
                "stage252_any_indeterminate_case": member_calls.get("INDETERMINATE_OVERLAP", 0) > 0,
                "stage252_any_unresolved_case": member_calls.get("UNRESOLVED", 0) > 0,
                "stage252_all_cases_resolved_no_supported": (
                    len(member_cases) > 0
                    and member_calls.get("SUPPORTED_OVERLAP", 0) == 0
                    and member_calls.get("INDETERMINATE_OVERLAP", 0) == 0
                    and member_calls.get("UNRESOLVED", 0) == 0
                ),
                "stage252_changed_from_representative": cluster_changed,
                "stage252_impact_note": (
                    "CHANGED vs frozen Stage 2.5.1 representative cluster counts"
                    if cluster_changed
                    else "unchanged; matches frozen Stage 2.5.1 representative cluster counts"
                ),
            }
        )
        cluster_rows_out.append(row)
    _require(len(cluster_rows_out) == 53, "cluster impact must have 53 rows")
    return {
        "roster_rows": roster_rows,
        "cause_rows": cause_rows,
        "cause_counts": cause_counts,
        "transition_rows": transition_rows,
        "transition_matrix": matrix_251_to_252,
        "transition_matrix_stage251_to_stage252": matrix_251_to_252,
        "transition_matrix_baseline_to_stage251": matrix_base_to_251,
        "transition_matrix_baseline_to_stage252": matrix_base_to_252,
        "stage251_case_call_counts": stage251_counts,
        "stage252_case_call_counts": stage252_counts,
        "cluster_rows": cluster_rows_out,
        "clusters_changed": sum(1 for r in cluster_rows_out if r["stage252_changed_from_representative"]),
        "sensitivity": sensitivity,
        "mapping_audit": mapping_audit,
        "mapping_verify": mapping_verify,
        "selected_evidence": selected_evidence,
    }


def fresh_failure_analysis(fresh_rows: list[dict[str, Any]]) -> dict[str, Any]:
    def _truthy(value: Any) -> bool:
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes"}
        return bool(value)

    failures: list[dict[str, Any]] = []
    for row in fresh_rows:
        if _truthy(row.get("gate_pass")):
            continue
        overlap = old.safe_float(row.get("primary_pocket_overlap"))
        rmsd = old.safe_float(row.get("ca_rmsd_angstrom"))
        item: dict[str, Any] = {
            "pair_id": row.get("pair_id"),
            "group": row.get("group"),
            "query_pdb": row.get("query_pdb"),
            "reference_pdb": row.get("reference_pdb"),
            "query_ligand_ccd": row.get("query_ligand_ccd"),
            "reference_ligand_ccd": row.get("reference_ligand_ccd"),
            "expected_primary_call": row.get("expected_primary_call"),
            "observed_call": row.get("observed_call"),
            "expected_match": _truthy(row.get("expected_match")),
            "gate_pass": False,
            "n_resolved_ca_pairs": row.get("n_resolved_ca_pairs"),
            "n_both_contact": row.get("n_both_contact"),
            "query_contact_residues": row.get("query_contact_residues"),
            "reference_contact_residues": row.get("reference_contact_residues"),
            "ca_rmsd_angstrom": rmsd,
            "primary_pocket_overlap": overlap,
            "supported_overlap_threshold": old.OVERLAP_SUPPORTED,
            "failure_interpretation": (
                f"Observed {row.get('observed_call')} disagrees with pre-registered "
                f"expected {row.get('expected_primary_call')}; actual coordinate metrics "
                "are retained and no threshold, ligand, or panel change was made."
            ),
            "rationale": row.get("rationale"),
        }
        if overlap is not None:
            item["overlap_above_supported_threshold"] = overlap >= old.OVERLAP_SUPPORTED
            item["overlap_margin_above_supported_threshold"] = overlap - old.OVERLAP_SUPPORTED
        failures.append(item)
    return {
        "schema_id": "stage11_stage2_5_2_w2_fresh_failure_analysis_v1",
        "n_failed": len(failures),
        "failed_pair_ids": [f["pair_id"] for f in failures],
        "failures": failures,
        "failure_policy": (
            "Retain failures in the pre-registered denominator; report the exact observed "
            "coordinates and calls; do not tune thresholds, replace controls, or rerun with "
            "altered expectations."
        ),
    }


def build_control_registry(
    baseline: dict[str, Any], pre: dict[str, Any]
) -> dict[str, Any]:
    follow_pre = json.load(open(FOLLOWUP_PRE_PATH, "r", encoding="utf-8"))
    old_lexicon = followup.role_lexicon(follow_pre) or {}
    old_rows = baseline["old_rows"]
    new_rows = baseline["new_rows"]
    old_file_sha = old.sha256_file(OLD_CONTROLS_PATH)
    new_file_sha = old.sha256_file(NEW_CONTROLS_PATH)
    old_pre_sha = old.sha256_file(OLD_PRE_PATH)
    follow_pre_sha = old.sha256_file(FOLLOWUP_PRE_PATH)
    registry_rows: list[dict[str, Any]] = []
    for r in old_rows:
        pair_id = r["pair_id"]
        row = {
            "control_uid": control_uid("stage2_5_old13", pair_id),
            "panel_id": "stage2_5_old13",
            "pair_id": pair_id,
            "group": r["group"],
            "query_pdb": r["query_pdb"],
            "reference_pdb": r["reference_pdb"],
            "expected_primary_call": r["expected_primary_call"],
            "observed_call": r["observed_call"],
            "expected_match": r["expected_match"],
            "gate_pass": r["gate_pass"],
            "gate_rule": "frozen old gate (original Stage 2.5 semantics; unchanged)",
            "query_selected_chain": r.get("query_selected_chain"),
            "query_ligand_ccd": r.get("query_ligand_ccd"),
            "query_ligand_role": old_lexicon.get(r.get("query_ligand_ccd", ""), "unspecified_old_control"),
            "query_contact_residues": r.get("query_contact_residues"),
            "reference_selected_chain": r.get("reference_selected_chain"),
            "reference_ligand_ccd": r.get("reference_ligand_ccd"),
            "reference_ligand_role": old_lexicon.get(r.get("reference_ligand_ccd", ""), "unspecified_old_control"),
            "reference_contact_residues": r.get("reference_contact_residues"),
            "n_resolved_ca_pairs": r.get("n_resolved_ca_pairs"),
            "alignment_fraction_resolved": r.get("alignment_fraction_resolved"),
            "ca_rmsd_angstrom": r.get("ca_rmsd_angstrom"),
            "fraction_ca_within_5A": r.get("fraction_ca_within_5a"),
            "domain_structurally_supported": r.get("domain_structurally_supported"),
            "n_both_contact": r.get("n_both_contact"),
            "primary_pocket_overlap": r.get("primary_pocket_overlap"),
            "unresolved_reason": r.get("unresolved_reason"),
            "source_commit": pre["baseline_freeze"]["old_commit"],
            "source_evidence_path": "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv",
            "source_pre_registration_path": "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pre_registration.json",
            "source_pre_registration_sha256": old_pre_sha,
            "source_file_sha256": old_file_sha,
            "source_row_sha256": sha256_json(r),
            "fixes": "frozen historical control row; unchanged; see P0 diagnostics",
        }
        if pair_id == "P_02":
            row["fixes"] = "P0 diagnostic: 1RX2 ligand role/selection divergence (MTX-NAP vs MTX-FOL); frozen failure preserved"
        elif pair_id == "P_03":
            row["fixes"] = "P0 diagnostic: CA RMSD 4.084668 A > 4.0 boundary; frozen failure preserved"
        registry_rows.append(row)
    for r in new_rows:
        pair_id = r["pair_id"]
        row = {
            "control_uid": control_uid("stage2_5_1_new9", pair_id),
            "panel_id": "stage2_5_1_new9",
            "pair_id": pair_id,
            "group": r["group"],
            "query_pdb": r["query_pdb"],
            "reference_pdb": r["reference_pdb"],
            "expected_primary_call": r["expected_primary_call"],
            "observed_call": r["observed_call"],
            "expected_match": r["expected_match"],
            "gate_pass": r["gate_pass"],
            "gate_rule": "frozen Stage 2.5.1 new-control gate (unchanged)",
            "query_selected_chain": r.get("q_selected_chain"),
            "query_ligand_ccd": r.get("q_ligand_ccd"),
            "query_ligand_role": r.get("q_ligand_role"),
            "query_contact_residues": r.get("q_contact_count"),
            "reference_selected_chain": r.get("r_selected_chain"),
            "reference_ligand_ccd": r.get("r_ligand_ccd"),
            "reference_ligand_role": r.get("r_ligand_role"),
            "reference_contact_residues": r.get("r_contact_count"),
            "n_resolved_ca_pairs": r.get("n_resolved_ca_pairs"),
            "alignment_fraction_resolved": r.get("alignment_fraction_resolved"),
            "ca_rmsd_angstrom": r.get("ca_rmsd_angstrom"),
            "fraction_ca_within_5A": r.get("fraction_of_resolved_ca_pairs_within_5A"),
            "domain_structurally_supported": r.get("domain_structurally_supported"),
            "n_both_contact": r.get("n_aligned_pair_both_contact"),
            "primary_pocket_overlap": r.get("primary_pocket_overlap"),
            "unresolved_reason": r.get("unresolved_reason"),
            "source_commit": pre["baseline_freeze"]["followup_commit"],
            "source_evidence_path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv",
            "source_pre_registration_path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/pre_registration.json",
            "source_pre_registration_sha256": follow_pre_sha,
            "source_file_sha256": new_file_sha,
            "source_row_sha256": sha256_json(r),
            "fixes": "frozen historical control row; unchanged; see P0 diagnostics",
        }
        if pair_id == "N_10":
            row["fixes"] = "P0 diagnostic: CA RMSD 5.028837 A and 0.0 overlap; WEAK_DOMAIN_NO_POCKET_SUPPORT vs expected DOMAIN_ALIGNED_NO_POCKET_OVERLAP; frozen failure preserved"
        registry_rows.append(row)
    _require(len(registry_rows) == 22, "registry must have 22 old13+new9 rows")
    # Panel denominators with explicit IDs and separate fresh panel reporting.
    fresh_rows = baseline.get("fresh_rows", [])
    if fresh_rows:
        fresh_pass = sum(1 for r in fresh_rows if r["gate_pass"])
        fresh_ids = [r["pair_id"] for r in fresh_rows]
        fresh_fail = [r["pair_id"] for r in fresh_rows if not r["gate_pass"]]
    else:
        fresh_pass = 0
        fresh_fail = []
        fresh_ids = []
    def _panel_block(rows: list[dict[str, str]], panel_id: str, file_path: Path) -> dict[str, Any]:
        group_counts = Counter(r["group"] for r in rows)
        group_pass = Counter(r["group"] for r in rows if r["gate_pass"] == "1")
        return {
            "panel_id": panel_id,
            "total_pairs": len(rows),
            "pass_pairs": sum(1 for r in rows if r["gate_pass"] == "1"),
            "fail_pairs": sum(1 for r in rows if r["gate_pass"] != "1"),
            "pass_pair_ids": [r["pair_id"] for r in rows if r["gate_pass"] == "1"],
            "fail_pair_ids": [r["pair_id"] for r in rows if r["gate_pass"] != "1"],
            "counts_by_group": {
                g: {
                    "total": group_counts.get(g, 0),
                    "pass": group_pass.get(g, 0),
                    "fail": group_counts.get(g, 0) - group_pass.get(g, 0),
                }
                for g in sorted(group_counts)
            },
            "source_file": str(file_path.relative_to(ROOT)),
            "source_file_sha256": old.sha256_file(file_path),
        }
    denominators = {
        "schema_id": "stage11_stage2_5_2_w2_control_denominators_v1",
        "fixed_denominators": {
            "old13_total_pairs": 13,
            "old13_total_pdbs": 24,
            "new9_total_pairs": 9,
            "new9_total_pdbs": 18,
            "combined_old13_new9_total_pairs": 22,
            "fresh_stage252_total_pairs": 9,
            "fresh_stage252_total_pdbs": 18,
            "all_panels_combined_total_pairs": 31,
            "all_panels_combined_total_pdbs": 60,
        },
        "panels": {
            "stage2_5_old13": _panel_block(old_rows, "stage2_5_old13", OLD_CONTROLS_PATH),
            "stage2_5_1_new9": _panel_block(new_rows, "stage2_5_1_new9", NEW_CONTROLS_PATH),
            "stage2_5_2_fresh9": {
                "panel_id": "stage2_5_2_fresh9",
                "total_pairs": 9,
                "total_pdbs": 18,
                "pass_pairs": fresh_pass,
                "fail_pairs": 9 - fresh_pass,
                "pass_pair_ids": [r["pair_id"] for r in fresh_rows if r["gate_pass"]],
                "fail_pair_ids": fresh_fail,
                "pair_ids": fresh_ids,
                "source_file": "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv",
                "gate_rule": "strict pre-registered exact per-group call; nonhomolog negative requires NO_DOMAIN_HIT",
            },
        },
        "combinations": {
            "old13_plus_new9": {
                "total_pairs": 22,
                "pass_pairs": 19,
                "fail_pairs": 3,
                "note": "frozen combined22 denominator unchanged; fresh9 reported separately",
            },
            "old13_plus_new9_plus_fresh9": {
                "total_pairs": 31,
                "pass_pairs": 19 + fresh_pass,
                "fail_pairs": 3 + (9 - fresh_pass),
                "note": "all 31 pairs retained; never drop failing pair; combine only with explicit panel labels",
            },
        },
        "explicit_control_ids": {
            "stage2_5_old13": [r["pair_id"] for r in old_rows],
            "stage2_5_1_new9": [r["pair_id"] for r in new_rows],
            "stage2_5_2_fresh9": fresh_ids,
        },
    }
    return {"registry_rows": registry_rows, "denominators": denominators}


def build_manifest(
    evidence_dir: Path,
    pre: dict[str, Any],
    fresh_hash_map: dict[str, str],
) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    # Committed output files except manifest itself.
    for path in sorted(evidence_dir.iterdir()):
        if not path.is_file() or path.name == "sha256_manifest.json":
            continue
        files.append(
            {
                "role": "committed_evidence",
                "path": str(path.relative_to(ROOT)),
                "sha256": old.sha256_file(path),
                "bytes": path.stat().st_size,
            }
        )
    # Frozen repo inputs.
    for rel_path in (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/pre_registration.json",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pre_registration.json",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_audit_summary.json",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/pre_registration.json",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/updated_case_results.tsv",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/updated_hit_calls.tsv",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/updated_cluster_results.tsv",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/alternative_hit_results.tsv",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/p02_p03_diagnostics.tsv",
        "benchmarks/docking_search_v2/step11_stage2_5_w2_pocket_audit.py",
        "benchmarks/docking_search_v2/step11_stage2_5_1_w2_followup.py",
        "benchmarks/docking_search_v2/step11_stage2_5_2_w2_pocket_audit.py",
        "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md",
    ):
        path = ROOT / rel_path
        _require(path.exists(), f"manifest repo input missing: {rel_path}")
        files.append(
            {
                "role": "frozen_repo_input",
                "path": rel_path,
                "sha256": old.sha256_file(path),
                "bytes": path.stat().st_size,
            }
        )
    # Frozen fresh-control CIFs (committed? local cache; include with hash verification).
    for pdb_id in sorted(fresh_hash_map):
        cif = FRESH_CIF_DIR_DEFAULT / f"{pdb_id}.cif.gz"
        if cif.exists():
            files.append(
                {
                    "role": "fresh_control_cif",
                    "path": str(cif),
                    "sha256": old.sha256_file(cif),
                    "bytes": cif.stat().st_size,
                    "pdb_id": pdb_id,
                }
            )
        else:
            files.append(
                {
                    "role": "fresh_control_cif",
                    "path": str(cif),
                    "sha256": fresh_hash_map[pdb_id],
                    "bytes": None,
                    "pdb_id": pdb_id,
                    "sha_source": "pre_registration.json",
                    "local_cache_present": False,
                }
            )
    follow_pre = json.load(open(FOLLOWUP_PRE_PATH, "r", encoding="utf-8"))
    alt_hashes = follow_pre["followup_scope"]["alternative_prior_pdbs"]["alt_cif_sha256"]
    cache_entries = []
    for alt_pdb in sorted(alt_hashes):
        cif = ALT_CIF_DIR / f"{alt_pdb}.cif.gz"
        cache_entries.append(
            {
                "alt_pdb_id": alt_pdb,
                "path": str(cif),
                "sha256": alt_hashes[alt_pdb],
                "bytes": cif.stat().st_size if cif.exists() else None,
                "local_cache_present": cif.exists(),
                "sha_source": "stage11_stage2_5_1/w2/pre_registration.json",
            }
        )
    return {
        "schema_id": "stage11_stage2_5_2_w2_sha256_manifest_v1",
        "generated_at_utc": utc_now(),
        "self_excluded": "sha256_manifest.json",
        "files": files,
        "frozen_alternative_cif_inputs": cache_entries,
        "notes": [
            "All committed evidence files are listed with measured SHA-256 and byte size; this manifest excludes itself.",
            "Frozen repo inputs are measured from the working tree; local cache CIFs are verified against pre-registered hashes when present.",
            "No central approval artifact is issued.",
        ],
    }


def _sha_entry(path: Path) -> dict[str, Any]:
    return {"path": str(path.relative_to(ROOT)), "sha256": old.sha256_file(path), "bytes": path.stat().st_size}


def _md_table(rows: list[dict[str, Any]], columns: tuple[str, ...]) -> str:
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for row in rows:
        lines.append("| " + " | ".join(str(row.get(col, "")) for col in columns) + " |")
    return "\n".join(lines)


def build_control_spec_ko(pre: dict[str, Any]) -> str:
    return """# Stage 2.5.2 W2 대조군 테이블 규격 (W3 소비용)

## 1. 목적과 경계
- 이 문서는 `control_registry.tsv`, `control_panel_denominators.json`, `new_control_results.tsv`, `sha256_manifest.json`을 W3가 기계적으로 결합하기 위한 규격이다.
- Stage 2.5.2는 증적 전용이며 중앙 승인 산출물(중앙 수령 확인서 등)을 발급하지 않는다.
- 동결된 Protocol v2.2, 기존 임계값, 기존 대조군/사례 분모는 변경하지 않는다. 공식 K=101을 유지한다.

## 2. 파일과 조인 키
1. `control_registry.tsv`: 동결된 기존 13쌍(`panel_id=stage2_5_old13`)과 Stage 2.5.1 신규 9쌍(`panel_id=stage2_5_1_new9`)의 **22행** 마스터 테이블이다. 조인 키는 `(panel_id, pair_id)`이며 유일 식별자는 `control_uid = panel_id + '::' + pair_id`다.
2. `new_control_results.tsv`: Stage 2.5.2에서 결과를 보기 전에 독립적으로 사전등록한 **fresh 9쌍**(`panel_id=stage2_5_2_fresh9`)의 9행 결과다. 조인 키는 마찬가지로 `(panel_id, pair_id)`이며 `control_uid = stage2_5_2_fresh9::<pair_id>`다.
3. `control_panel_denominators.json`: 세 패널(old13 13쌍, Stage 2.5.1 new9 9쌍, fresh9 9쌍), 고정 분모 13/9/22/fresh9/31, 그룹별 pass/fail, 명시적 ID와 원본 파일 SHA-256을 담는다. 어떤 실패 쌍도 분모에서 제거하지 않는다.
4. `sha256_manifest.json`: 커밋된 모든 증적 파일과 동결 입력의 SHA-256/바이트 크기 목록. 자기 파일(`sha256_manifest.json`)은 명시적으로 제외한다.

### 동결 원본과 커밋·분모 연결

| 패널 | `panel_id` | 원본 커밋 | 기준 산출물 | 고정 분모 | 대조군 ID |
|---|---|---|---|---|---|
| Stage 2.5 기존 13쌍 | `stage2_5_old13` | `81cc49164` | `benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv` (원 사전등록 `.../step11_stage2_5/w2/pre_registration.json`) | 13쌍 / 24 PDB, 통과 11, 실패 2 (`P_02`, `P_03`) | `P_01`–`P_06`, `N_01`–`N_07` |
| Stage 2.5.1 신규 9쌍 | `stage2_5_1_new9` | `7d2fb5d5c` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv` (원 사전등록 `.../step11_stage2_5_1/w2/pre_registration.json`) | 9쌍 / 18 PDB, 통과 8, 실패 1 (`N_10`) | `P_07`–`P_11`, `N_08`–`N_11` |
| Stage 2.5.2 신규 9쌍 | `stage2_5_2_fresh9` | `c955b38a1` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv` (사전등록 `.../step11_stage2_5_2/w2/pre_registration.json`) | 9쌍 / 18 PDB, 통과 8, 실패 1 (`N_15`) | `P_12`–`P_15`, `N_12`–`N_16` |

`control_registry.tsv`의 각 행은 `source_commit`, `source_evidence_path`, `source_pre_registration_path`, `source_pre_registration_sha256`, `source_file_sha256`, `source_row_sha256`으로 원본과 연결된다. 후속 검증(Stage 2.5.1) 표는 `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/updated_case_results.tsv`, `updated_hit_calls.tsv`, `alternative_hit_results.tsv`, `updated_cluster_results.tsv`이며, 이번 Stage 2.5.2 결과는 `p1_case_transitions.tsv`, `p1_cause_audit.tsv`, `p1_cluster_impact.tsv`, `p1_sensitivity_summary.json`으로 별도 구분된다.

## 3. 컬럼 의미와 게이트 해석
- `expected_primary_call`은 사전등록 기대값, `observed_call`은 실제 호출, `expected_match`는 두 문자열의 정확 일치 여부다.
- `gate_pass`는 패널별 사전등록 게이트 결과다. 기존 13쌍/Stage 2.5.1 9쌍은 당시 동결된 게이트 의미를 보존한다. fresh9는 사전등록 성공조건을 따른다:
  - `positive_homolog`: `observed_call == SUPPORTED_DOMAIN_POCKET_OVERLAP`
  - `nonhomolog_negative`: `observed_call == NO_DOMAIN_HIT` (약한 도메인/포켓/비접촉 호출은 실패)
  - `domain_matched_pocket_discordant_negative`: `observed_call == DOMAIN_ALIGNED_NO_POCKET_OVERLAP`
  - `pair_success = expected_match AND group-specific gate`
- `gate_rule` 컬럼에 각 행의 판정 규칙을 명시했다. `fixes` 컬럼은 기존 실패의 P0 진단/고정 상태를 설명하는 감사 메모이며, 사후 점수 보정이나 기대값 변경이 아니다.
- `expected_match=0`이면서 `gate_pass=0`인 행은 실패로 그대로 보고한다. 임계값 변경, 대조군 교체, 사후 재선정은 금지된다.

## 4. W3 결합 규칙과 분모 보존
- 기존 22쌍 전체 분모: 13+9=22, 통과 19/22(실패 P_02, P_03, N_10은 동결 상태 그대로).
- Stage 2.5.2 fresh9는 별도 패널 분모 9쌍/18 PDB로 먼저 보고한다. 전체를 합산할 때만 `old13 + new9 + fresh9 = 31쌍`으로 명시하고, 어느 패널도 하위 선택하지 않는다.
- 사례/대체 구조 분모(97건, 431 hit, 2,179 alt PDB, 7,233 hit-alt, 3,529 reference-alt)는 Stage 2.5/2.5.1 동결 값과 동일하게 유지한다.
- strict 대표 판정은 `7 SUPPORTED / 10 INDETERMINATE / 47 UNRESOLVED / 33 EVALUATED_NO_SUPPORTED` 대각 전이를 유지한다. tolerant는 별도 민감도이며 대표 판정으로 절대 대입하지 않는다.

## 5. 해시 검증과 승인 금지
- 각 원본 행의 `source_row_sha256`은 TSV 원본 행을 정렬 JSON으로 직렬화한 SHA-256이고, `source_file_sha256`/`source_pre_registration_sha256`은 원본 파일 해시다.
- W3는 `sha256_manifest.json`으로 커밋 증적과 동결 입력을 검증한 뒤, `panel_id`/`pair_id`로 조인해야 한다.
- 이 산출물은 증적이며 중앙 승인/수용을 뜻하지 않는다.
"""


def build_report_ko(
    *,
    pre: dict[str, Any],
    baseline: dict[str, Any],
    fresh: dict[str, Any],
    diagnostics: dict[str, Any],
    p1: dict[str, Any],
    controls: dict[str, Any],
    guard: dict[str, Any],
    timings: dict[str, float],
) -> str:
    fresh_summary = fresh["summary"]
    diag_summary = diagnostics["summary"]
    fresh_rows = fresh["rows"]
    table_rows = [
        {
            "pair": r["pair_id"],
            "group": r["group"],
            "expected": r["expected_primary_call"],
            "observed": r["observed_call"],
            "expected_match": r["expected_match"],
            "gate": r["gate_pass"],
            "overlap": r.get("primary_pocket_overlap"),
            "rmsd": r.get("ca_rmsd_angstrom"),
            "ligand": f"{r.get('query_ligand_ccd')}/{r.get('reference_ligand_ccd')}",
        }
        for r in fresh_rows
    ]
    diag_table_rows = [
        {
            "id": r["diagnostic_id"],
            "pair": r["pair_id"],
            "call": r["observed_call"],
            "frozen": r.get("frozen_call"),
            "match": r.get("metrics_match_frozen"),
            "rmsd": r.get("ca_rmsd_angstrom"),
            "overlap": r.get("primary_pocket_overlap"),
            "resolved": r.get("n_resolved_ca_pairs"),
        }
        for r in diagnostics["rows"]
    ]
    cause_lines = "\n".join(
        f"- `{cause}`: {count}건" for cause, count in p1["cause_counts"].items()
    )
    failed_fresh = fresh_summary["failing_pair_ids"]
    failure_analysis = fresh_failure_analysis(fresh_rows)
    failure_lines = []
    for failure in failure_analysis["failures"]:
        overlap_text = (
            f"{failure['primary_pocket_overlap']:.6f}"
            if failure.get("primary_pocket_overlap") is not None
            else "NA"
        )
        rmsd_text = (
            f"{failure['ca_rmsd_angstrom']:.6f}"
            if failure.get("ca_rmsd_angstrom") is not None
            else "NA"
        )
        line = (
            f"- `{failure['pair_id']}` ({failure.get('query_pdb')}/"
            f"{failure.get('reference_pdb')}, {failure.get('group')}): "
            f"기대 `{failure.get('expected_primary_call')}`, 실제 `{failure.get('observed_call')}`, "
            f"primary pocket overlap `{overlap_text}`, CA RMSD `{rmsd_text}` Å, "
            f"contacts `{failure.get('n_both_contact')}`. "
            "동결 엔진의 실제 좌표 결과가 사전등록 기대와 달라 **fresh 대조군 실패**로 보존한다. "
            "임계값/리간드/대조군/기대값을 사후 조정하지 않았다."
        )
        failure_lines.append(line)
    failure_section = "\n".join(failure_lines) if failure_lines else "- 실패한 fresh 대조군 없음."
    status = "READY_FOR_CENTRAL_REVIEW"
    # The fresh-panel gate result is reported explicitly; central acceptance is separate.
    return f"""# Stage 2.5.2 W2 작업 보고서 (한국어)

> 상태: **{status}** (중앙 수용은 별도 검토 사항이며, 이 문서는 중앙 승인 증적이 아닙니다.)

## 0. 작업 경계와 동결 검증
- 브랜치: `codex/step11-s25-w2-pockets-followup`; 작업 트리: `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2`.
- 사전등록: `benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/pre_registration.json` (SHA-256 `{pre["sha256"] if "sha256" in pre else PRE_REG_SHA}`, 커밋 `c955b38a1`), 새 대조군/전이 결과를 보기 전에 단독 커밋됨.
- 동결 입력 해시 검증: 사전등록에 명시된 old13 `pocket_controls.tsv`, old pre, Stage 2.5.1 new9/updated 97/431/7,233 파일 SHA-256이 모두 일치하며, 53군집 원본 `updated_cluster_results.tsv` 해시도 `sha256_manifest.json`에 포함된다.
- 비봉인/무토치: `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`, 5개 `claim_flags=False`, `locked_v1_exists=False`; 중앙 승인 산출물 미발급. CPU 최대 2 프로세스, MMseqs2 스레드 2.

## 1. P0 기존 대조군 동결 및 실패 3건 실제 좌표 분리 재현
- 동결 기존 13쌍: **11/13 통과**, 실패 `P_02`, `P_03`.
- 동결 Stage 2.5.1 신규 9쌍: **8/9 통과**, 실패 `N_10`; 합계 19/22.
- 실제 좌표 재현 결과(수치 허용오차 1e-5 및 call 정확 일치): `{diag_summary["all_numeric_and_call_reproductions_match"]}`.

{_md_table(diag_table_rows, ("id", "pair", "call", "frozen", "match", "rmsd", "overlap", "resolved"))}

### P_02 (4DFR MTX vs 1RX2 NAP/FOL)
- 실제 좌표에서 정렬/도메인은 정상(CA RMSD 0.946281 Å, 159쌍)이나, 리간드 역할/선택 기대값이 어긋난다.
- 1RX2에는 NAP(cofactor_nucleotide_or_redox)와 FOL(substrate_or_product)이 모두 존재하며, NAP 기준 primary pocket overlap **0.265873**(PARTIAL), FOL 기준 **0.872928**(SUPPORTED)이다.
- 고정된 old 규칙의 실패 원인은 **구조/정렬 문제가 아니라 대조군 기대값과 리간드 역할 선택의 불일치**다. 기존 리간드 선택/임계값을 사후 변경하지 않는다.

### P_03 (1M17/4HJO AQ4)
- CA RMSD **4.084668 Å**로 동결 4.0 Å 기준을 **0.084668 Å** 초과하여 `domain_structurally_supported=False`.
- overlap 0.885350은 0.5 이상이지만 도메인 기준 미달 때문에 `INDETERMINATE_WEAK_DOMAIN_POCKET`로 판정된다. 이는 **판정 기준 경계 실패**이며 임계값을 바꾸지 않는다.

### N_10 (3CS9 NIL vs 1OPL MYR)
- CA RMSD **5.028837 Å** > 4.0, overlap **0.0**로 `WEAK_DOMAIN_NO_POCKET_SUPPORT`가 나온다.
- 기대값 `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`은 도메인 구조 지지가 참이어야 성립하므로, **도메인 정렬 실패와 포켓 불일치의 복합 원인 + 동결 판정 우선순위/기대값 불일치**다.

## 2. P0 신규 독립 대조군 (fresh 9쌍)
- 사전등록으로 고정한 9쌍/18 PDB: **{fresh_summary["panel_success"]}**, `panel_gate_pass={fresh_summary["panel_gate_pass"]}`, 실패 쌍 `{failed_fresh}`.
- 기존 13/9/22 및 97사례, 431 hit, 2,179 대체 구조와의 PDB 겹침 **0건**; 어떤 쌍도 분모에서 제외하지 않았다.
- global nonhomolog negative는 fresh 사전등록에서 `observed_call == NO_DOMAIN_HIT`만 통과로 엄격 적용했다.
- **fresh 대조군 실패 정직 보고**: `panel_gate_pass=False`, 통과 `{fresh_summary.get("panel_success", "")}`, 실패 `{failed_fresh}`. 실패 쌍은 분모에서 제외하지 않았다.

{failure_section}

{_md_table(table_rows, ("pair", "group", "expected", "observed", "expected_match", "gate", "overlap", "rmsd", "ligand"))}

## 3. P1 미해결 47건 감사
- 동결 명단: `unresolved47_roster.tsv` 47행(166 hit). 대표 판정 7/10/47/33 및 53군집은 전치 없이 유지.
- 원인 분류(166 hit):
{cause_lines}
- strict 대체 구조 매핑 검증: 1,944개 reference-alt 쌍 / 1,588개 대체 PDB에서 strict+tolerant 체인 매칭을 실제 CIF에서 재계산했으며, 원본 행과 불일치 **{p1["mapping_verify"]["mismatch_count"]}건** (`checked_rows={p1["mapping_verify"]["checked_rows"]}`). strict/tolerant 선택 성공 행의 실제 좌표 리간드·접촉 선택도 재검증했다.
- strict primary: 4,848 unresolved47 대체 행 중 strict 선택 성공 1행(5J47/2N27→8GFA), resolved CA 0 → **새 확정 사례 0건**. 1,944쌍 중 strict 선택 성공은 1행뿐이며 그마저 정렬/좌표 미확보(`no_resolved_ca_pairs_for_pocket_transform`).
- tolerant는 민감도 전용이며 절대 대표 판정에 대입하지 않음: 4개 사례에서 비-UNRESOLVED 호출이 있으나 strict 근거 없음(examples는 `p1_sensitivity_summary.json`에 명시). 2,179 alt PDB/7,233 hit-alt 분모 보존.
- Stage 2.5.1 → Stage 2.5.2 전이 행렬(대표, 97건): `{p1["transition_matrix"]}` — 7 SUPPORTED / 10 INDETERMINATE / 47 UNRESOLVED / 33 EVALUATED_NO_SUPPORTED_OVERLAP 대각 유지, 신규 전이 0건.
- 참고 동결 이력(Stage 2.5.0 baseline → Stage 2.5.1 updated): `{p1["transition_matrix_baseline_to_stage251"]}`.
- 53군집 영향표(`p1_cluster_impact.tsv`) 53행: 이전 Stage 2.5.1 대표 군집 수치와 불일치 **{p1["clusters_changed"]}건**.

## 4. W3 기계 판독 산출물과 해시
- `control_registry.tsv`: 기존 22쌍(13 old + 9 new) 기준 W3 조인용 마스터 테이블(컬럼·의미는 `CONTROL_TABLE_SPEC.ko.md`).
- `new_control_results.tsv`: Stage 2.5.2 fresh 9쌍 결과(별도 panel_id).
- `control_panel_denominators.json`: 13/9/22/fresh9/31 및 그룹별 pass/fail, 명시적 control ID, 원본 파일 SHA.
- `sha256_manifest.json`: 커밋된 모든 증적 파일 및 동결 입력/대체 CIF 해시 목록.
- `pre_registration.json`은 동결 원본이며 변경하지 않았다.

## 5. 규제/검증 명령과 한계
- 재현 명령:
  - `python3 benchmarks/docking_search_v2/step11_stage2_5_2_w2_pocket_audit.py`
  - `python3 -m pytest -q tests/unit/test_step11_stage2_5_w2_pocket_audit.py tests/unit/test_step11_stage2_5_1_w2_followup.py tests/unit/test_step11_stage2_5_2_w2_pocket_audit.py` → 28 passed (Stage 2.5.2 신규 11개 포함)
  - `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_2_w2_pocket_audit.py tests/unit/test_step11_stage2_5_2_w2_pocket_audit.py` → All checks passed
- 한계: P0 기존 대조군 실패 3건은 고정된 기준/기대값의 실패이며, 사후 임계값 조정 없이 그대로 보고한다. P1은 strict 규칙상 신규 확정 사례가 없으므로 47건의 UNRESOLVED를 보존하며, tolerant 결과는 민감도로만 제공한다.
- 비봉인 가드 요약: `{guard}`.
- 소요 시간(초): `{timings}`.
"""


def run_audit(
    evidence_dir: Path = EVIDENCE_DIR,
    work_dir: Path = WORK_ROOT_DEFAULT,
) -> dict[str, Any]:
    start = time.time()
    timings: dict[str, float] = {}
    evidence_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    pre_info = verify_pre_registration()
    pre = pre_info["payload"]
    baseline = verify_frozen_baseline()
    disjoint = verify_fresh_panel_disjointness(pre)
    guard = non_sealing_guard()
    timings["setup_hash_verification"] = round(time.time() - start, 3)

    # P0 fresh controls.
    t = time.time()
    fresh = evaluate_fresh_controls(pre, work_dir, FRESH_CIF_DIR_DEFAULT)
    timings["fresh_control_eval"] = round(time.time() - t, 3)
    # P0 diagnostics.
    t = time.time()
    diagnostics = evaluate_diagnostics(pre, work_dir)
    timings["diagnostics_eval"] = round(time.time() - t, 3)
    fresh_failures = fresh_failure_analysis(fresh["rows"])
    # P1 audit.
    t = time.time()
    follow_pre = json.load(open(FOLLOWUP_PRE_PATH, "r", encoding="utf-8"))
    p1 = _p1_audit(pre, baseline, follow_pre, work_dir)
    timings["p1_audit"] = round(time.time() - t, 3)

    baseline_with_fresh = dict(baseline)
    baseline_with_fresh["fresh_rows"] = fresh["rows"]
    controls = build_control_registry(baseline_with_fresh, pre)

    # Write outputs (pre-registration stays untouched).
    fresh_rows_out = []
    for row in fresh["rows"]:
        row2 = dict(row)
        row2["control_uid"] = control_uid("stage2_5_2_fresh9", row["pair_id"])
        row2["panel_id"] = "stage2_5_2_fresh9"
        row2["gate_rule"] = control_gate_rule(row["group"])
        fresh_rows_out.append(row2)
    write_tsv(
        evidence_dir / "control_registry.tsv",
        controls["registry_rows"],
        CONTROL_REGISTRY_FIELDS,
    )
    write_json(evidence_dir / "control_panel_denominators.json", controls["denominators"])
    write_tsv(
        evidence_dir / "new_control_results.tsv", fresh_rows_out, NEW_CONTROL_FIELDS
    )
    new_control_summary = dict(fresh["summary"])
    new_control_summary.update(
        {
            "schema_id": "stage11_stage2_5_2_w2_new_control_summary_v1",
            "panel_id": "stage2_5_2_fresh9",
            "disjointness_audit": {
                "fresh_pdbs": disjoint["fresh_pdbs"],
                "frozen_universe_size": disjoint["frozen_universe_size"],
                "overlap": disjoint["overlap"],
                "all_disjoint": disjoint["all_disjoint"],
            },
            "evaluated_at_utc": utc_now(),
            "pre_registration_sha256": PRE_REG_SHA,
            "failure_analysis": fresh_failures,
            "pass_pairs": sum(1 for r in fresh_rows_out if r["gate_pass"]),
            "total_pairs": len(fresh_rows_out),
            "rows": fresh_rows_out,
        }
    )
    write_json(evidence_dir / "new_control_summary.json", new_control_summary)
    write_json(evidence_dir / "p02_p03_diagnostics.json", diagnostics["summary"])
    diag_fields = [
        "diagnostic_id",
        "pair_id",
        "query_pdb",
        "reference_pdb",
        "query_ligand_ccd",
        "reference_ligand_ccd",
        "query_ligand_role",
        "reference_ligand_role",
        "observed_call",
        "frozen_call",
        "expected_primary_call",
        "metrics_match_frozen",
        "n_resolved_ca_pairs",
        "alignment_fraction_resolved",
        "ca_rmsd_angstrom",
        "fraction_ca_within_5A",
        "domain_structurally_supported",
        "n_both_contact",
        "contact_pair_recall_query",
        "contact_pair_recall_reference",
        "query_to_reference_pocket_fraction",
        "reference_to_query_pocket_fraction",
        "primary_pocket_overlap",
        "query_contact_residues",
        "reference_contact_residues",
        "selected_query_chain",
        "selected_reference_chain",
        "selected_reference_ligand_ccd",
        "selected_reference_ligand_seqid",
        "selected_reference_contact_count",
        "unresolved_reason",
        "checks",
    ]
    write_tsv(
        evidence_dir / "p02_p03_diagnostics.tsv",
        [
            {
                **r,
                "checks": json.dumps(r.get("checks", []), ensure_ascii=False, sort_keys=True),
            }
            for r in diagnostics["rows"]
        ],
        diag_fields,
    )
    roster_fields = [
        "pdb_id",
        "primary_representative",
        "primary_cluster_loses_all_members",
        "all_flags",
        "baseline_case_call",
        "updated_case_call",
        "n_hit_instances",
        "baseline_n_supported_hits",
        "baseline_n_partial_hits",
        "baseline_n_unresolved_hits",
        "hit_frozen_row_indices",
        "hit_baseline_calls",
        "roster_status",
    ]
    write_tsv(evidence_dir / "unresolved47_roster.tsv", p1["roster_rows"], roster_fields)
    cause_fields = [
        "pdb_id",
        "primary_representative",
        "primary_cluster_loses_all_members",
        "frozen_row_index",
        "query_hash",
        "reference_hash",
        "old_primary_prior_pdb_id",
        "baseline_call",
        "baseline_unresolved_reason",
        "n_alternatives",
        "n_alt_rows_observed",
        "strict_selection_success",
        "strict_resolved_calls",
        "tolerant_resolved_calls",
        "frozen_tolerant_best_alt_pdb_id",
        "frozen_tolerant_best_call",
        "primary_cause_category",
        "cause_detail",
        "strict_failure_reasons",
        "tolerant_failure_reasons",
        "tolerant_resolved_examples_json",
        "new_confirmable_under_strict_rule",
        "strict_primary_role",
        "tolerant_role",
        "actual_coordinate_mapping_verified",
    ]
    write_tsv(evidence_dir / "p1_cause_audit.tsv", p1["cause_rows"], cause_fields)
    transition_fields = [
        "pdb_id",
        "primary_representative",
        "primary_cluster_loses_all_members",
        "all_flags",
        "baseline_case_call",
        "updated_case_call",
        "stage252_case_call",
        "stage252_changed_from_updated",
        "transition_baseline_to_updated",
        "transition_updated_to_stage252",
        "transition_baseline_to_stage252",
        "is_in_frozen_unresolved47",
        "stage252_change_reason",
    ]
    write_tsv(
        evidence_dir / "p1_case_transitions.tsv",
        p1["transition_rows"],
        transition_fields,
    )
    cluster_fields = list(baseline["updated_clusters"][0].keys()) + [
        "stage252_n_supported_cases",
        "stage252_n_indeterminate_cases",
        "stage252_n_unresolved_cases",
        "stage252_n_evaluated_no_supported_cases",
        "stage252_any_supported_case",
        "stage252_any_indeterminate_case",
        "stage252_any_unresolved_case",
        "stage252_all_cases_resolved_no_supported",
        "stage252_changed_from_representative",
        "stage252_impact_note",
    ]
    write_tsv(
        evidence_dir / "p1_cluster_impact.tsv",
        p1["cluster_rows"],
        cluster_fields,
    )
    write_json(evidence_dir / "p1_sensitivity_summary.json", p1["sensitivity"])
    write_text(evidence_dir / "CONTROL_TABLE_SPEC.ko.md", build_control_spec_ko(pre))

    # Main summary JSON.
    summary = {
        "schema_id": "stage11_stage2_5_2_w2_summary_v1",
        "generated_at_utc": utc_now(),
        "stage": "step11_stage2_5_2_w2",
        "status": "READY_FOR_CENTRAL_REVIEW",
        "pre_registration": pre_info["file"],
        "pre_registration_commit": "c955b38a12526c3ca400ec33a6bc7ce00110d3c2",
        "pre_registration_sha256": PRE_REG_SHA,
        "non_sealing_guard": guard,
        "frozen_baseline": {
            "hashes_verified": baseline["verified_files"],
            "counts": baseline["counts"],
        },
        "fresh_disjointness_audit": disjoint,
        "fresh_control_summary": {
            "panel_gate_pass": fresh["summary"]["panel_gate_pass"],
            "pass_pairs": sum(1 for r in fresh_rows_out if r["gate_pass"]),
            "total_pairs": len(fresh_rows_out),
            "failing_pair_ids": fresh["summary"]["failing_pair_ids"],
            "failure_analysis": fresh_failures,
            "group_counts": fresh["summary"]["group_counts"],
            "observed_call_counts": fresh["summary"]["observed_call_counts"],
        },
        "status_notes": [
            "Fresh 9-pair pre-registered control gate failed for N_15 (1/9 fail); retained honestly with exact metrics.",
            "No threshold, ligand, control-panel, or expectation changes were made.",
            "Stage 2.5.2 P1 strict primary outcomes are unchanged: 7 SUPPORTED / 10 INDETERMINATE / 47 UNRESOLVED / 33 EVALUATED_NO_SUPPORTED_OVERLAP.",
            "Central acceptance is separate; no central approval artifact is issued.",
        ],
        "control_denominators": controls["denominators"]["fixed_denominators"],
        "control_panels": controls["denominators"]["combinations"],
        "diagnostics": {
            "all_numeric_and_call_reproductions_match": diagnostics["summary"]["all_numeric_and_call_reproductions_match"],
            "cause_analysis": diagnostics["summary"]["cause_analysis"],
            "rows": [
                {
                    k: r.get(k)
                    for k in (
                        "diagnostic_id",
                        "pair_id",
                        "observed_call",
                        "frozen_call",
                        "metrics_match_frozen",
                        "n_resolved_ca_pairs",
                        "alignment_fraction_resolved",
                        "ca_rmsd_angstrom",
                        "fraction_ca_within_5A",
                        "domain_structurally_supported",
                        "n_both_contact",
                        "primary_pocket_overlap",
                        "query_to_reference_pocket_fraction",
                        "reference_to_query_pocket_fraction",
                        "query_ligand_role",
                        "reference_ligand_role",
                        "selected_reference_ligand_ccd",
                        "selected_reference_chain",
                        "unresolved_reason",
                        "expected_ligand_role_check",
                        "ca_rmsd_threshold_gap_angstrom",
                        "overlap_threshold_comparison",
                        "domain_vs_pocket_statement",
                    )
                }
                for r in diagnostics["rows"]
            ],
        },
        "p1_unresolved47": {
            "roster_count": len(p1["roster_rows"]),
            "hit_count": len(p1["cause_rows"]),
            "cause_counts": p1["cause_counts"],
            "strict_new_confirmable_cases": 0,
            "transition_matrix": p1["transition_matrix"],
            "transition_matrix_stage251_to_stage252": p1["transition_matrix_stage251_to_stage252"],
            "transition_matrix_baseline_to_stage251": p1["transition_matrix_baseline_to_stage251"],
            "transition_matrix_baseline_to_stage252": p1["transition_matrix_baseline_to_stage252"],
            "stage251_case_call_counts": p1["stage251_case_call_counts"],
            "stage252_case_call_counts": p1["stage252_case_call_counts"],
            "representative_calls_after": p1["stage252_case_call_counts"],
            "cluster_rows": len(p1["cluster_rows"]),
            "clusters_changed": p1["clusters_changed"],
            "mapping_verification": {
                "unique_pdbs_verified": p1["mapping_audit"]["n_unique_pdbs"],
                "unique_reference_alt_pairs": p1["mapping_audit"]["n_reference_alt_pairs"],
                "parse_failures": p1["mapping_audit"]["parse_failures"],
                "rows_checked": p1["mapping_verify"]["checked_rows"],
                "mismatch_count": p1["mapping_verify"]["mismatch_count"],
                "selected_evidence_rows_verified": p1["selected_evidence"]["n_selected_rows_verified"],
                "all_selected_evidence_match": p1["selected_evidence"]["all_selection_ok_match"],
            },
            "sensitivity": {
                "denominators": p1["sensitivity"]["denominators"],
                "strict": p1["sensitivity"]["strict"],
                "tolerant_summary": {
                    k: v
                    for k, v in p1["sensitivity"]["tolerant"].items()
                    if k != "examples"
                },
                "tolerant_examples": p1["sensitivity"]["tolerant"]["examples"],
                "not_primary": True,
            },
            "finding": p1["sensitivity"]["finding"],
        },
        "w3_contract": pre["contract_for_w3"],
        "outputs": pre["outputs"],
        "timings_seconds": timings,
        "ready_for_central_review": True,
        "central_acceptance_separate": True,
        "central_approval_artifact_issued": False,
    }
    write_json(evidence_dir / "pocket_audit_summary.json", summary)
    report = build_report_ko(
        pre=pre_info["file"],
        baseline={**baseline, "denominators": controls["denominators"]},
        fresh=fresh,
        diagnostics=diagnostics,
        p1=p1,
        controls=controls,
        guard=guard,
        timings=timings,
    )
    write_text(evidence_dir / "REPORT.ko.md", report)
    # Manifest last, excluding itself.
    manifest = build_manifest(
        evidence_dir,
        pre,
        fresh_control_hashes(pre),
    )
    write_json(evidence_dir / "sha256_manifest.json", manifest)
    timings["total"] = round(time.time() - start, 3)
    summary["timings_seconds"] = timings
    write_json(evidence_dir / "pocket_audit_summary.json", summary)
    # Rewrite manifest after final summary update so its hash matches the final file.
    manifest = build_manifest(
        evidence_dir,
        pre,
        fresh_control_hashes(pre),
    )
    write_json(evidence_dir / "sha256_manifest.json", manifest)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 2.5.2 W2 pocket/control audit")
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE_DIR)
    parser.add_argument("--work-dir", type=Path, default=WORK_ROOT_DEFAULT)
    parser.add_argument(
        "--force-mapping-audit",
        action="store_true",
        help="Recompute cached alt mapping verification from CIFs.",
    )
    args = parser.parse_args(argv)
    if args.force_mapping_audit:
        cache = args.work_dir / "cache" / "alt_mapping_audit.json"
        if cache.exists():
            cache.unlink()
    summary = run_audit(args.evidence_dir, args.work_dir)
    print(
        json.dumps(
            {
                "status": summary["status"],
                "fresh_control_summary": summary["fresh_control_summary"],
                "diagnostics_ok": summary["diagnostics"]["all_numeric_and_call_reproductions_match"],
                "p1_causes": summary["p1_unresolved47"]["cause_counts"],
                "transition_matrix": summary["p1_unresolved47"]["transition_matrix"],
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
