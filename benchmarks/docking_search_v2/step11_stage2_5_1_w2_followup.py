#!/usr/bin/env python3
"""Stage 2.5.1 W2 follow-up audit.

Independent alternative-prior evaluation, new pre-registered control panel,
and P_02/P_03 failure diagnostics for the frozen Stage 2.5 W2 boundary set.

This module preserves the Stage 2.5 W2 evidence byte-for-byte (read-only),
verifies its own pre-registration hash before doing any work, and never
performs training, sealing, inference, docking, or network access.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_DIR = ROOT / "benchmarks/docking_search_v2"
if str(BENCHMARK_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARK_DIR))

import step11_stage2_5_w2_pocket_audit as old  # noqa: E402

OLD_EVIDENCE_DIR = (
    ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2"
)
EVIDENCE_DIR = (
    ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2"
)
PRE_REG_PATH = EVIDENCE_DIR / "pre_registration.json"
PRE_REG_SHA = "e64afc52ad014388fc36f6aec3d406e924c11466ddb31c4cdf4d2e8ee4ac98d1"
PRE_REG_SCHEMA = (
    "betelgeuze.step11_stage2_5_1_w2_followup_pre_registration/1.0.0"
)
STAGE = (
    "STEP11_STAGE2_5_1_W2_FOLLOWUP_ALTERNATIVE_PRIOR_AND_CONTROL_REMEDIATION_AUDIT"
)
SCHEMA_ID = "betelgeuze.step11_stage2_5_1_w2_followup_summary/1.0.0"
PROTOCOL_PATH = ROOT / "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md"
PROTOCOL_SHA = "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"

CACHE_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w2"
)
ALT_CIF_DIR = CACHE_ROOT / "prior_cif"
CONTROL_CIF_DIR = CACHE_ROOT / "control_cif"
OLD_CACHE_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w2"
)

EXPECTED_CASE_INSTANCES = 431
EXPECTED_CASES = 97
EXPECTED_OLD_UNRESOLVED = 210
EXPECTED_ALT_PDBS = 2179
EXPECTED_HIT_ALT_PAIRS = 7233
EXPECTED_REF_ALT_PAIRS = 3529
EXPECTED_OLD_CONTROL_PAIRS = 13
EXPECTED_NEW_CONTROL_PAIRS = 9
EXPECTED_NEW_CONTROL_PDBS = 18

CALLS = tuple(old.CALLS)
RESOLVED_CALL_ORDER = (
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "PARTIAL_DOMAIN_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "NONCONTACT_CANDIDATE_CHAIN",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
)
CALL_RANK = {call: index for index, call in enumerate(RESOLVED_CALL_ORDER)}

CASE_CALLS = (
    "SUPPORTED_OVERLAP",
    "INDETERMINATE_OVERLAP",
    "UNRESOLVED",
    "NONCONTACT_CHAIN_ONLY",
    "EVALUATED_NO_SUPPORTED_OVERLAP",
)

SCENARIOS = (
    "representative",
    "best_evidence",
    "worst_evidence",
    "tolerant_best_evidence",
)

OUTPUT_TSV_FILES = (
    "alternative_hit_results.tsv",
    "alternative_reference_alt_results.tsv",
    "updated_hit_calls.tsv",
    "updated_case_results.tsv",
    "updated_cluster_results.tsv",
    "new_control_results.tsv",
    "control_ligand_positions.tsv",
    "p02_p03_diagnostics.tsv",
)

PLANNED_OUTPUT_FILES = (
    "pre_registration.json",
    "followup_summary.json",
    "alternative_hit_results.tsv",
    "alternative_reference_alt_results.tsv",
    "updated_hit_calls.tsv",
    "updated_case_results.tsv",
    "updated_cluster_results.tsv",
    "new_control_results.tsv",
    "control_ligand_positions.tsv",
    "p02_p03_diagnostics.tsv",
    "p02_p03_diagnostics.json",
    "REPORT.ko.md",
)

ALT_PAIR_FIELDS = [
    "pdb_id",
    "primary_representative",
    "query_hash",
    "reference_hash",
    "old_primary_prior_pdb_id",
    "alt_pdb_id",
    "alt_cif_sha256",
    "frozen_row_index",
    "strict_selection_ok",
    "strict_selection_reason",
    "strict_selected_chain",
    "strict_matching_chain_auth_ids",
    "strict_selected_ligand_ccd",
    "strict_selected_ligand_role",
    "strict_selected_ligand_auth_chain",
    "strict_selected_ligand_label_asym_id",
    "strict_selected_ligand_seqid",
    "strict_selected_ligand_heavy_atoms",
    "strict_contact_count",
    "strict_n_eligible_ligands",
    "strict_ranked_ligand_count",
    "strict_call",
    "strict_unresolved_reason",
    "strict_domain_structurally_supported",
    "strict_n_resolved_ca_pairs",
    "strict_alignment_fraction_resolved",
    "strict_ca_rmsd_angstrom",
    "strict_fraction_ca_within_5A",
    "strict_primary_pocket_overlap",
    "strict_overlap_3A_q_to_r",
    "strict_overlap_3A_r_to_q",
    "strict_n_both_contact",
    "strict_contact_recall_q",
    "strict_contact_recall_r",
    "strict_contact_jaccard",
    "secondary_ligand_ccd",
    "secondary_ligand_role",
    "secondary_ligand_seqid",
    "secondary_contact_count",
    "secondary_call",
    "secondary_call_differs",
    "tolerant_selection_ok",
    "tolerant_selection_reason",
    "tolerant_selected_chain",
    "tolerant_matching_chain_auth_ids",
    "tolerant_selected_ligand_ccd",
    "tolerant_selected_ligand_role",
    "tolerant_selected_ligand_auth_chain",
    "tolerant_selected_ligand_label_asym_id",
    "tolerant_selected_ligand_seqid",
    "tolerant_selected_ligand_heavy_atoms",
    "tolerant_contact_count",
    "tolerant_ranked_ligand_count",
    "tolerant_call",
    "tolerant_unresolved_reason",
    "tolerant_domain_structurally_supported",
    "tolerant_n_resolved_ca_pairs",
    "tolerant_alignment_fraction_resolved",
    "tolerant_ca_rmsd_angstrom",
    "tolerant_fraction_ca_within_5A",
    "tolerant_primary_pocket_overlap",
    "tolerant_overlap_3A_q_to_r",
    "tolerant_overlap_3A_r_to_q",
    "tolerant_n_both_contact",
    "tolerant_contact_recall_q",
    "tolerant_contact_recall_r",
    "tolerant_contact_jaccard",
]

REF_ALT_FIELDS = [
    "reference_hash",
    "alt_pdb_id",
    "alt_cif_sha256",
    "alt_cif_parse_ok",
    "strict_selection_ok",
    "strict_selection_reason",
    "strict_matching_chain_count",
    "strict_matching_chain_auth_ids",
    "strict_selected_chain",
    "strict_selected_ligand_ccd",
    "strict_selected_ligand_role",
    "strict_selected_ligand_seqid",
    "strict_selected_contact_count",
    "n_eligible_ligands",
    "n_contacting_eligible_ligands",
    "strict_ranked_ligands",
    "strict_all_eligible_ligands",
    "tolerant_selection_ok",
    "tolerant_selection_reason",
    "tolerant_matching_chain_count",
    "tolerant_matching_chain_auth_ids",
    "tolerant_selected_chain",
    "tolerant_selected_ligand_ccd",
    "tolerant_selected_ligand_role",
    "tolerant_selected_ligand_seqid",
    "tolerant_selected_contact_count",
    "tolerant_ranked_ligands",
    "tolerant_only_mapping",
]

CONTROL_ROW_FIELDS = [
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
    "q_selected_chain",
    "q_chain_label",
    "q_ligand_ccd",
    "q_ligand_role",
    "q_ligand_auth_chain",
    "q_ligand_label_asym_id",
    "q_ligand_seqid",
    "q_ligand_heavy_atom_count",
    "q_contact_count",
    "q_n_eligible_ligands",
    "q_n_target_ccd_ligands",
    "r_selected_chain",
    "r_chain_label",
    "r_ligand_ccd",
    "r_ligand_role",
    "r_ligand_auth_chain",
    "r_ligand_label_asym_id",
    "r_ligand_seqid",
    "r_ligand_heavy_atom_count",
    "r_contact_count",
    "r_n_eligible_ligands",
    "r_n_target_ccd_ligands",
    "mmseqs_fident",
    "mmseqs_alnlen",
    "mmseqs_qstart",
    "mmseqs_qend",
    "mmseqs_tstart",
    "mmseqs_tend",
    "mmseqs_qualifying_rows",
    "n_resolved_ca_pairs",
    "alignment_fraction_resolved",
    "ca_rmsd_angstrom",
    "fraction_of_resolved_ca_pairs_within_5A",
    "domain_structurally_supported",
    "n_query_contacts",
    "n_reference_contacts",
    "n_aligned_pair_both_contact",
    "contact_pair_recall_query",
    "contact_pair_recall_reference",
    "contact_jaccard_aligned",
    "primary_pocket_overlap",
    "overlap_3A_q_to_r",
    "overlap_3A_r_to_q",
    "unresolved_reason",
    "rationale",
]

LIGAND_POSITION_FIELDS = [
    "pair_id",
    "group",
    "side",
    "pdb_id",
    "selected_chain_auth",
    "selected_chain_label",
    "target_ligand_ccd",
    "ligand_ccd",
    "ligand_role",
    "ligand_auth_chain",
    "ligand_label_asym_id",
    "ligand_seqid",
    "ligand_heavy_atom_count",
    "eligible",
    "contact_count_selected_chain",
    "contacting_selected_chain",
    "selected_primary_ligand",
    "is_target_ccd",
]

DIAGNOSTIC_FIELDS = [
    "diagnostic_id",
    "diagnostic_type",
    "pair_id",
    "query_pdb",
    "reference_pdb",
    "query_ligand_ccd",
    "query_ligand_role",
    "query_ligand_auth_chain",
    "query_ligand_seqid",
    "query_contact_count",
    "reference_ligand_ccd",
    "reference_ligand_role",
    "reference_ligand_auth_chain",
    "reference_ligand_seqid",
    "reference_contact_count",
    "is_old_primary_selection",
    "n_resolved_ca_pairs",
    "alignment_fraction_resolved",
    "ca_rmsd_angstrom",
    "fraction_ca_within_5A",
    "domain_structural_supported",
    "max_ca_rmsd_threshold",
    "min_ca_fraction_threshold",
    "min_resolved_pairs_threshold",
    "primary_pocket_overlap",
    "q_to_r_overlap",
    "r_to_q_overlap",
    "n_both_contact",
    "contact_recall_q",
    "contact_recall_r",
    "call",
    "unresolved_reason",
]


class FollowUpAuditError(RuntimeError):
    """Raised when a fail-closed audit invariant is violated."""


def _ensure(condition: bool, message: str) -> None:
    if not condition:
        raise FollowUpAuditError(message)


def verify_pre_registration() -> dict[str, Any]:
    """Verify all immutable pre-registered inputs before any evaluation."""
    _ensure(PRE_REG_PATH.exists(), f"missing pre-registration: {PRE_REG_PATH}")
    actual = old.sha256_file(PRE_REG_PATH)
    _ensure(
        actual == PRE_REG_SHA,
        f"pre-registration hash mismatch: {actual} != {PRE_REG_SHA}",
    )
    pre = old.read_json(PRE_REG_PATH)
    _ensure(pre.get("schema_id") == PRE_REG_SCHEMA, "unexpected pre-reg schema")
    _ensure(
        bool(pre.get("preregistered_before_new_alternative_prior_or_remediation_pocket_metrics")),
        "pre-registration ordering attestation missing",
    )
    _ensure(PROTOCOL_PATH.exists(), "protocol file missing")
    _ensure(
        old.sha256_file(PROTOCOL_PATH) == PROTOCOL_SHA,
        "protocol hash mismatch",
    )
    baseline = pre["baseline_preservation"]
    for filename, expected in baseline["old_evidence_files_sha256"].items():
        path = OLD_EVIDENCE_DIR / filename
        _ensure(path.exists(), f"old evidence file missing: {path}")
        _ensure(
            old.sha256_file(path) == expected,
            f"old evidence hash mismatch: {filename}",
        )
    old_plan_path = OLD_CACHE_ROOT / "prior_selection_plan.json"
    _ensure(old_plan_path.exists(), f"old prior plan missing: {old_plan_path}")
    _ensure(
        old.sha256_file(old_plan_path) == baseline["old_prior_selection_plan_sha256"],
        "old prior selection plan hash mismatch",
    )
    # Old pre-registration, amendment, protocol, and input provenance hashes.
    old.verify_pre_registration()
    # Planned output names must match the published pre-registration.
    planned = pre["outputs"]["planned_committed_files"]
    _ensure(
        planned == list(PLANNED_OUTPUT_FILES),
        "planned output file list does not match pre-registration",
    )
    return pre


def non_sealing_guard() -> dict[str, Any]:
    return old.non_sealing_guard()


def role_lexicon(pre: dict[str, Any]) -> dict[str, str]:
    lexicon = pre["alternative_evaluation_rules"][
        "ligand_eligibility_and_ranking"
    ]["ligand_role_lexicon"]
    mapping: dict[str, str] = {}
    for role, ccds in lexicon.items():
        for ccd in ccds:
            mapping[str(ccd)] = str(role)
    return mapping


def ligand_role(ccd: str, *, eligible: bool = True, lexicon: dict[str, str] | None = None) -> str:
    if not eligible:
        return "excluded_additive_or_too_small"
    if lexicon is None:
        lexicon = ROLE_LEXICON
    return lexicon.get(str(ccd), "other_nonpolymer_eligible")


ROLE_LEXICON: dict[str, str] = {}


def map_chain_to_full_tolerant(
    chain: old.PolymerChain,
    full_sequence: str,
    *,
    chain_index: int = 0,
) -> old.ChainMapping | None:
    """Tolerant chain mapping sensitivity check (never used for primary)."""
    observed = chain.sequence
    full_sequence = full_sequence.upper()
    if not observed or not full_sequence:
        return None
    aligner = old.get_global_aligner()
    try:
        alignment = aligner.align(observed, full_sequence)[0]
    except Exception:
        return None
    aligned_obs = 0
    aligned_non_x = 0
    mismatches = 0
    mapping: dict[int, int] = {}
    blocks = alignment.aligned
    obs_blocks = blocks[0]
    full_blocks = blocks[1]
    if len(obs_blocks) != len(full_blocks):
        return None
    for (obs_start, obs_end), (full_start, full_end) in zip(
        obs_blocks, full_blocks
    ):
        obs_start_i, obs_end_i = int(obs_start), int(obs_end)
        full_start_i, full_end_i = int(full_start), int(full_end)
        if (obs_end_i - obs_start_i) != (full_end_i - full_start_i):
            continue
        for offset in range(obs_end_i - obs_start_i):
            obs_idx = obs_start_i + offset
            full_idx = full_start_i + offset
            obs_char = observed[obs_idx]
            full_char = full_sequence[full_idx]
            aligned_obs += 1
            mapping[full_idx] = obs_idx
            if obs_char != "X":
                aligned_non_x += 1
                if full_char != "X" and obs_char != full_char:
                    mismatches += 1
    coverage = aligned_obs / max(len(full_sequence), 1)
    identity_non_x = (
        (aligned_non_x - mismatches) / aligned_non_x if aligned_non_x else 0.0
    )
    if (
        coverage < 0.50
        or aligned_non_x < 1
        or identity_non_x < 0.95
    ):
        return None
    return old.ChainMapping(
        chain_index=int(chain_index),
        mapping=mapping,
        mapped_count=len(mapping),
        coverage=float(coverage),
        identity_non_x=float(identity_non_x),
    )


def initialize_role_lexicon(pre: dict[str, Any]) -> dict[str, str]:
    lexicon = pre["alternative_evaluation_rules"][
        "ligand_eligibility_and_ranking"
    ]["ligand_role_lexicon"]
    mapping: dict[str, str] = {}
    for role, ccds in lexicon.items():
        for ccd in ccds:
            mapping[str(ccd).upper()] = str(role)
    ROLE_LEXICON.clear()
    ROLE_LEXICON.update(mapping)
    return mapping


def select_prior_side_with_mapper(
    reference_hash: str,
    prior_pdb_id: str,
    structure: old.StructureData,
    reference_sequence: str,
    contact_cache: dict[tuple[int, int, int], np.ndarray],
    *,
    tolerant: bool = False,
) -> dict[str, Any]:
    """Alternative prior chain/ligand selection using strict or tolerant mapping."""
    if old.sha256_text(reference_sequence) != reference_hash:
        return {
            "ok": False,
            "reason": "reference_sequence_hash_mismatch",
            "prior_pdb_id": prior_pdb_id,
        }
    mapper = map_chain_to_full_tolerant if tolerant else old.map_chain_to_full
    matching: list[dict[str, Any]] = []
    for chain_index, chain in enumerate(structure.polymer_chains):
        mapping = mapper(chain, reference_sequence, chain_index=chain_index)
        if mapping is not None:
            matching.append({"chain": chain, "mapping": mapping})
    if not matching:
        return {
            "ok": False,
            "reason": "no_prior_chain_matches_reference_full_sequence",
            "prior_pdb_id": prior_pdb_id,
            "matching_chain_auth_asym_ids": [],
        }
    eligible_ligands = [ligand for ligand in structure.ligands if ligand.eligible]
    if not eligible_ligands:
        return {
            "ok": False,
            "reason": "no_eligible_prior_ligand_in_structure",
            "prior_pdb_id": prior_pdb_id,
            "matching_chain_auth_asym_ids": [
                item["chain"].auth for item in matching
            ],
        }
    pairs: list[dict[str, Any]] = []
    for entry in matching:
        chain = entry["chain"]
        for ligand in eligible_ligands:
            distances = old.residue_contact_distances(chain, ligand, contact_cache)
            contacts = old.contact_indices(distances, old.CONTACT_CUTOFF)
            if len(contacts) == 0:
                continue
            pairs.append(
                {
                    "chain": chain,
                    "mapping": entry["mapping"],
                    "ligand": ligand,
                    "distances": distances,
                    "contact_indices": contacts,
                    "contact_count": int(len(contacts)),
                    "pocket_coords": old.pocket_coords_for_indices(chain, contacts),
                }
            )
    if not pairs:
        return {
            "ok": False,
            "reason": "no_matching_prior_chain_eligible_ligand_with_contact",
            "prior_pdb_id": prior_pdb_id,
            "matching_chain_auth_asym_ids": [
                item["chain"].auth for item in matching
            ],
        }
    pairs.sort(
        key=lambda item: (
            -item["contact_count"],
            -item["ligand"].heavy_count,
            item["chain"].auth,
            item["ligand"].ccd,
            item["ligand"].seqid,
        )
    )
    selected = pairs[0]
    ranked = old.rank_chain_ligands(
        selected["chain"], eligible_ligands, contact_cache
    )
    selected.update(
        {
            "ok": True,
            "prior_pdb_id": prior_pdb_id,
            "reference_hash": reference_hash,
            "matching_chain_auth_asym_ids": [
                item["chain"].auth for item in matching
            ],
            "ranked_ligands": ranked,
            "n_eligible_ligands": len(eligible_ligands),
        }
    )
    return selected


def select_control_side_target_ccd(
    structure: old.StructureData,
    target_ccd: str,
    contact_cache: dict[tuple[int, int, int], np.ndarray],
) -> dict[str, Any]:
    """Old control selection restricted to pre-registered target ligand CCD."""
    target_ccd = str(target_ccd).upper()
    eligible_ligands = [ligand for ligand in structure.ligands if ligand.eligible]
    target_ligands = [
        ligand for ligand in eligible_ligands if ligand.ccd.upper() == target_ccd
    ]
    if not eligible_ligands:
        return {"ok": False, "reason": "no_eligible_control_ligand"}
    if not target_ligands:
        return {
            "ok": False,
            "reason": f"no_eligible_target_ccd_ligand:{target_ccd}",
            "n_eligible_ligands": len(eligible_ligands),
            "n_target_ccd_ligands": 0,
        }
    for chain_index, chain in enumerate(structure.polymer_chains):
        if old.map_chain_to_full(chain, chain.sequence, chain_index=chain_index) is None:
            return {
                "ok": False,
                "reason": "control_observed_chain_identity_mapping_failed",
            }
    pairs: list[dict[str, Any]] = []
    for chain_index, chain in enumerate(structure.polymer_chains):
        mapping = old.map_chain_to_full(
            chain, chain.sequence, chain_index=chain_index
        )
        assert mapping is not None
        for ligand in target_ligands:
            distances = old.residue_contact_distances(chain, ligand, contact_cache)
            contacts = old.contact_indices(distances, old.CONTACT_CUTOFF)
            if len(contacts) == 0:
                continue
            pairs.append(
                {
                    "chain": chain,
                    "mapping": mapping,
                    "ligand": ligand,
                    "distances": distances,
                    "contact_indices": contacts,
                    "contact_count": int(len(contacts)),
                    "pocket_coords": old.pocket_coords_for_indices(chain, contacts),
                }
            )
    if not pairs:
        return {
            "ok": False,
            "reason": f"no_target_ccd_control_ligand_with_contact:{target_ccd}",
            "n_eligible_ligands": len(eligible_ligands),
            "n_target_ccd_ligands": len(target_ligands),
        }
    pairs.sort(
        key=lambda item: (
            -item["contact_count"],
            -item["ligand"].heavy_count,
            item["chain"].auth,
            item["ligand"].ccd,
            item["ligand"].seqid,
        )
    )
    selected = pairs[0]
    ranked = old.rank_chain_ligands(
        selected["chain"], eligible_ligands, contact_cache
    )
    selected.update(
        {
            "ok": True,
            "target_ligand_ccd": target_ccd,
            "ranked_ligands": ranked,
            "n_eligible_ligands": len(eligible_ligands),
            "n_target_ccd_ligands": len(target_ligands),
            "full_sequence": selected["chain"].sequence,
        }
    )
    return selected


def replay_baseline(
    old_pre: dict[str, Any], runtime_dir: Path
) -> dict[str, Any]:
    """Recompute old Stage 2.5 W2 hit/evaluation contexts without writing old files."""
    runtime_dir.mkdir(parents=True, exist_ok=True)
    fixture = old.load_stage25_fixture(old_pre)
    frozen_hits = old.load_frozen_hits(old_pre, fixture)
    prior_mapping = old.recompute_prior_mapping(old_pre, frozen_hits, fixture)
    rerun = old.run_hit_mmseqs_reruns(
        old_pre, fixture, frozen_hits, runtime_dir / "baseline_hit_mmseqs"
    )
    hit_eval = old.evaluate_hit_instances(
        old_pre,
        fixture,
        frozen_hits,
        prior_mapping,
        rerun,
        runtime_dir / "baseline_hit_eval",
        {},
    )
    hit_contexts = hit_eval["contexts"]
    controls = old.evaluate_controls(
        old_pre, {}, runtime_dir / "baseline_control_mmseqs"
    )
    return {
        "fixture": fixture,
        "frozen_hits": frozen_hits,
        "prior_mapping": prior_mapping,
        "rerun": rerun,
        "hit_contexts": hit_contexts,
        "controls": controls,
    }


def _row_from_tsv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def _canonical_tsv_row(row: dict[str, Any], fields: list[str]) -> tuple[str, ...]:
    return tuple(old.tsv_value(row.get(field)) for field in fields)


def verify_baseline_reproduction(
    pre: dict[str, Any],
    baseline: dict[str, Any],
) -> dict[str, Any]:
    """Compare replayed baseline against sealed old evidence and pre-registered counts."""
    old.verify_pre_registration()
    expected = pre["baseline_preservation"]["old_summary_expected"]
    contexts = baseline["hit_contexts"]
    _ensure(len(contexts) == EXPECTED_CASE_INSTANCES, "baseline hit count mismatch")
    hit_counts = dict(Counter(context["call"] for context in contexts))
    hit_counts_full = {
        key: int(hit_counts.get(key, 0))
        for key in set(expected["hit_calls"]) | set(hit_counts)
    }
    _ensure(
        hit_counts_full == {k: int(v) for k, v in expected["hit_calls"].items()},
        f"baseline hit call counts mismatch: {hit_counts}",
    )
    hit_rows = [old.hit_context_to_row(context) for context in contexts]
    case_rows = old.aggregate_case_rows(baseline["fixture"], contexts)
    _ensure(len(case_rows) == EXPECTED_CASES, "baseline case row count mismatch")
    case_counts = dict(Counter(row["case_call"] for row in case_rows))
    case_counts_full = {
        key: int(case_counts.get(key, 0))
        for key in set(expected["case_calls"]) | set(case_counts)
    }
    _ensure(
        case_counts_full == {k: int(v) for k, v in expected["case_calls"].items()},
        f"baseline case counts mismatch: {case_counts}",
    )
    cluster_rows = old.build_cluster_rows(baseline["fixture"], case_rows)
    _ensure(
        len(cluster_rows) == expected["affected_primary_clusters"],
        "baseline cluster count mismatch",
    )
    losing = sum(int(row["primary_cluster_loses_all_members"]) for row in cluster_rows)
    _ensure(
        losing == expected["losing_all_members_primary_clusters"],
        "baseline losing-cluster count mismatch",
    )
    unresolved_reasons = dict(
        Counter(
            context["unresolved_reason"]
            for context in contexts
            if context["call"] == "UNRESOLVED_DATA"
        )
    )
    unresolved_reasons_full = {
        key: int(unresolved_reasons.get(key, 0))
        for key in set(expected["unresolved_reason_counts"])
        | set(unresolved_reasons)
    }
    _ensure(
        unresolved_reasons_full
        == {k: int(v) for k, v in expected["unresolved_reason_counts"].items()},
        f"baseline unresolved reasons mismatch: {unresolved_reasons}",
    )
    controls = baseline["controls"]
    _ensure(
        controls["control_pair_count"] == EXPECTED_OLD_CONTROL_PAIRS,
        "old control pair count mismatch",
    )
    _ensure(controls["panel_gate_pass"] is False, "old control panel unexpectedly passes")
    _ensure(
        controls["n_gate_pass"] == 11,
        f"old control gate pass count changed: {controls['n_gate_pass']}",
    )
    # Compare full canonical TSV rows for old evidence (schema-locked reproduction).
    stored_hits = _row_from_tsv(OLD_EVIDENCE_DIR / "pocket_hits.tsv")
    stored_cases = _row_from_tsv(OLD_EVIDENCE_DIR / "pocket_cases.tsv")
    stored_controls = _row_from_tsv(OLD_EVIDENCE_DIR / "pocket_controls.tsv")
    stored_clusters = _row_from_tsv(OLD_EVIDENCE_DIR / "pocket_clusters.tsv")
    repro_hits = [
        _canonical_tsv_row(row, list(old.HIT_ROW_FIELDS)) for row in hit_rows
    ]
    stored_hit_canon = [
        tuple(row[field] for field in old.HIT_ROW_FIELDS) for row in stored_hits
    ]
    case_fields = list(case_rows[0].keys())
    repro_cases = [
        _canonical_tsv_row(row, case_fields) for row in case_rows
    ]
    stored_case_canon = [tuple(row[field] for field in case_fields) for row in stored_cases]
    cluster_fields = list(cluster_rows[0].keys())
    repro_clusters = [
        _canonical_tsv_row(row, cluster_fields) for row in cluster_rows
    ]
    stored_cluster_canon = [
        tuple(row[field] for field in cluster_fields) for row in stored_clusters
    ]
    control_fields = list(controls["rows"][0].keys())
    repro_controls = [
        _canonical_tsv_row(row, control_fields) for row in controls["rows"]
    ]
    stored_control_canon = [
        tuple(row[field] for field in control_fields) for row in stored_controls
    ]
    comparisons = {
        "pocket_hits_tsv_exact": repro_hits == stored_hit_canon,
        "pocket_cases_tsv_exact": repro_cases == stored_case_canon,
        "pocket_clusters_tsv_exact": repro_clusters == stored_cluster_canon,
        "pocket_controls_tsv_exact": repro_controls == stored_control_canon,
        "old_summary_sha256": old.sha256_file(
            OLD_EVIDENCE_DIR / "pocket_audit_summary.json"
        ),
        "old_pre_registration_sha256": old.EXPECTED_PRE_REG_SHA,
        "old_prior_selection_plan_sha256": baseline["prior_mapping"]["plan_sha256"],
    }
    _ensure(
        all(
            comparisons[key]
            for key in (
                "pocket_hits_tsv_exact",
                "pocket_cases_tsv_exact",
                "pocket_clusters_tsv_exact",
                "pocket_controls_tsv_exact",
            )
        ),
        "baseline replay did not reproduce old evidence TSVs exactly",
    )
    return {
        "baseline_replay_exact": True,
        "comparisons": comparisons,
        "hit_call_counts": hit_counts,
        "case_call_counts": case_counts,
        "unresolved_reason_counts": unresolved_reasons,
        "affected_primary_clusters": len(cluster_rows),
        "losing_all_members_primary_clusters": losing,
        "old_control_panel_gate_pass": controls["panel_gate_pass"],
        "old_control_n_gate_pass": controls["n_gate_pass"],
        "old_control_pair_count": controls["control_pair_count"],
        "old_control_failures": [
            {
                "pair_id": row["pair_id"],
                "group": row["group"],
                "expected_primary_call": row["expected_primary_call"],
                "observed_call": row["observed_call"],
            }
            for row in controls["rows"]
            if not bool(row.get("gate_pass"))
        ],
    }


def _compact_context(ctx: dict[str, Any]) -> dict[str, Any]:
    dm = ctx.get("domain_metrics") or {}
    cm = ctx.get("contact_metrics") or {}
    overlap = (ctx.get("overlap_by_radius") or {}).get(3.0) or {}
    return {
        "pdb_id": ctx.get("pdb_id"),
        "query_hash": ctx.get("query_hash"),
        "reference_hash": ctx.get("reference_hash"),
        "prior_pdb_id": ctx.get("prior_pdb_id"),
        "call": ctx.get("call"),
        "primary_pocket_overlap": ctx.get("primary_pocket_overlap"),
        "domain_metrics": {
            "n_resolved_ca_pairs": dm.get("n_resolved_ca_pairs"),
            "alignment_fraction_resolved": dm.get("alignment_fraction_resolved"),
            "ca_rmsd_angstrom": dm.get("ca_rmsd_angstrom"),
            "fraction_of_resolved_ca_pairs_within_5A": dm.get(
                "fraction_of_resolved_ca_pairs_within_5A"
            ),
            "domain_structurally_supported": dm.get(
                "domain_structurally_supported"
            ),
        },
        "contact_metrics": {
            "n_query_contacts": cm.get("n_query_contacts"),
            "n_reference_contacts": cm.get("n_reference_contacts"),
            "n_aligned_pair_both_contact": cm.get("n_aligned_pair_both_contact"),
            "contact_pair_recall_query": cm.get("contact_pair_recall_query"),
            "contact_pair_recall_reference": cm.get("contact_pair_recall_reference"),
            "contact_jaccard_aligned": cm.get("contact_jaccard_aligned"),
        },
        "overlap_by_radius": {
            3.0: {
                "query_to_reference_atom_fraction": overlap.get(
                    "query_to_reference_atom_fraction"
                ),
                "reference_to_query_atom_fraction": overlap.get(
                    "reference_to_query_atom_fraction"
                ),
            }
        },
    }


def _ligand_compact(ligand: old.Ligand | None) -> dict[str, Any] | None:
    if ligand is None:
        return None
    return {
        "ccd": ligand.ccd,
        "auth_chain": ligand.auth,
        "label_asym_id": ligand.label,
        "seqid": ligand.seqid,
        "heavy_atom_count": ligand.heavy_count,
        "role": ligand_role(ligand.ccd, lexicon=ROLE_LEXICON),
    }


def _ranked_ligands_compact(selection: dict[str, Any]) -> list[dict[str, Any]]:
    output = []
    for item in selection.get("ranked_ligands", []):
        ligand = item["ligand"]
        output.append(
            {
                "ccd": ligand.ccd,
                "role": ligand_role(ligand.ccd, lexicon=ROLE_LEXICON),
                "auth_chain": ligand.auth,
                "label_asym_id": ligand.label,
                "seqid": ligand.seqid,
                "heavy_atom_count": ligand.heavy_count,
                "contact_count": int(item.get("contact_count", 0)),
            }
        )
    return output


def _all_eligible_ligands_compact(
    structure: old.StructureData, selected_chain: old.PolymerChain | None
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    cache: dict[tuple[int, int, int], np.ndarray] = {}
    for ligand in structure.ligands:
        if not ligand.eligible:
            continue
        contacts = 0
        if selected_chain is not None:
            distances = old.residue_contact_distances(
                selected_chain, ligand, cache
            )
            contacts = int(len(old.contact_indices(distances, old.CONTACT_CUTOFF)))
        output.append(
            {
                "ccd": ligand.ccd,
                "role": ligand_role(ligand.ccd, lexicon=ROLE_LEXICON),
                "auth_chain": ligand.auth,
                "label_asym_id": ligand.label,
                "seqid": ligand.seqid,
                "heavy_atom_count": ligand.heavy_count,
                "eligible": True,
                "contact_count_selected_chain": contacts,
            }
        )
    return output


def _sorted_rank_policy_call(call: str) -> int:
    return CALL_RANK.get(call, 999)


def evaluate_alternatives(
    pre: dict[str, Any],
    baseline: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate all mapped alternative prior PDBs for old unresolved hits."""
    old.verify_pre_registration()
    fixture = baseline["fixture"]
    plan_path = OLD_CACHE_ROOT / "prior_selection_plan.json"
    plan = old.read_json(plan_path)
    ref_to_ids = plan["ref_to_prior_ids"]
    expected_alt_hashes = pre["followup_scope"]["alternative_prior_pdbs"][
        "alt_cif_sha256"
    ]
    _ensure(
        len(expected_alt_hashes) == EXPECTED_ALT_PDBS,
        "unexpected alt PDB hash map size",
    )

    unresolved = [
        (idx, context)
        for idx, context in enumerate(baseline["hit_contexts"])
        if context["call"] == "UNRESOLVED_DATA"
    ]
    _ensure(
        len(unresolved) == EXPECTED_OLD_UNRESOLVED,
        f"unexpected unresolved baseline count: {len(unresolved)}",
    )
    alt_ids_for_hit: dict[int, list[str]] = {}
    requests_by_alt: dict[str, list[tuple[int, str]]] = defaultdict(list)
    ref_alt_seen: set[tuple[str, str]] = set()
    pair_count = 0
    rows_with_alt = 0
    unresolved_chains = 0
    unresolved_ligands = 0
    for idx, context in unresolved:
        ref_hash = context["reference_hash"]
        old_prior_id = context["prior_pdb_id"]
        alt_ids = sorted(
            set(str(item) for item in ref_to_ids.get(ref_hash, []))
            - {str(old_prior_id)}
        )
        alt_ids_for_hit[idx] = alt_ids
        if alt_ids:
            rows_with_alt += 1
        if "no_prior_chain_matches_reference_full_sequence" in str(
            context.get("unresolved_reason")
        ):
            unresolved_chains += 1
        elif "no_eligible_prior_ligand_in_structure" in str(
            context.get("unresolved_reason")
        ):
            unresolved_ligands += 1
        pair_count += len(alt_ids)
        for alt_id in alt_ids:
            requests_by_alt[alt_id].append((idx, ref_hash))
            ref_alt_seen.add((ref_hash, alt_id))
    _ensure(pair_count == EXPECTED_HIT_ALT_PAIRS, f"unexpected hit-alt pair count: {pair_count}")
    _ensure(
        len(ref_alt_seen) == EXPECTED_REF_ALT_PAIRS,
        f"unexpected ref-alt pair count: {len(ref_alt_seen)}",
    )
    _ensure(
        set(requests_by_alt) == set(expected_alt_hashes),
        "alt worklist differs from pre-registered alt hash map",
    )
    _ensure(
        unresolved_chains == 198 and unresolved_ligands == 12,
        "unexpected unresolved reason composition",
    )

    alt_pair_rows: list[dict[str, Any]] = []
    ref_alt_rows: list[dict[str, Any]] = []
    per_hit_entries: dict[int, list[dict[str, Any]]] = defaultdict(list)
    parse_failures: list[dict[str, Any]] = []
    structure_parse_ok: Counter[str] = Counter()
    alt_hashes_verified = 0
    start = time.time()
    for alt_index, alt_id in enumerate(sorted(requests_by_alt), start=1):
        expected_sha = expected_alt_hashes[alt_id]
        path = ALT_CIF_DIR / f"{alt_id}.cif.gz"
        structure: old.StructureData | None = None
        parse_error: str | None = None
        try:
            if not path.exists():
                raise FollowUpAuditError(f"missing alt CIF: {path}")
            actual_sha = old.sha256_file(path)
            _ensure(
                actual_sha == expected_sha,
                f"alt CIF hash mismatch for {alt_id}: {actual_sha}",
            )
            alt_hashes_verified += 1
            structure = old.parse_structure(path, expected_sha=expected_sha)
            structure_parse_ok[alt_id] = 1
        except Exception as error:  # noqa: BLE001 - fail-closed report path
            parse_error = f"alt_structure_load_failed:{error}"
            parse_failures.append({"alt_pdb_id": alt_id, "error": str(error)})
            structure_parse_ok[alt_id] = 0
        requests = requests_by_alt[alt_id]
        by_ref: dict[str, list[int]] = defaultdict(list)
        for idx, ref_hash in requests:
            by_ref[ref_hash].append(idx)
        ref_results: dict[str, dict[str, Any]] = {}
        for ref_hash in sorted(by_ref):
            ref_seq = fixture["target_sequences"][ref_hash]
            if structure is None:
                strict_side = {
                    "ok": False,
                    "reason": parse_error or "alt_structure_unavailable",
                    "prior_pdb_id": alt_id,
                }
                tolerant_side = dict(strict_side)
            else:
                contact_cache: dict[tuple[int, int, int], np.ndarray] = {}
                strict_side = select_prior_side_with_mapper(
                    ref_hash,
                    alt_id,
                    structure,
                    ref_seq,
                    contact_cache,
                    tolerant=False,
                )
                tolerant_side = select_prior_side_with_mapper(
                    ref_hash,
                    alt_id,
                    structure,
                    ref_seq,
                    contact_cache,
                    tolerant=True,
                )
            ref_results[ref_hash] = {
                "strict": strict_side,
                "tolerant": tolerant_side,
            }
            strict_ranked = _ranked_ligands_compact(strict_side) if strict_side.get("ok") else []
            tolerant_ranked = _ranked_ligands_compact(tolerant_side) if tolerant_side.get("ok") else []
            selected_strict_chain = strict_side.get("chain") if strict_side.get("ok") else None
            all_eligible = (
                _all_eligible_ligands_compact(structure, selected_strict_chain)
                if structure is not None
                else []
            )
            ref_alt_rows.append(
                {
                    "reference_hash": ref_hash,
                    "alt_pdb_id": alt_id,
                    "alt_cif_sha256": expected_sha,
                    "alt_cif_parse_ok": structure is not None,
                    "strict_selection_ok": bool(strict_side.get("ok")),
                    "strict_selection_reason": strict_side.get("reason"),
                    "strict_matching_chain_count": len(
                        strict_side.get("matching_chain_auth_asym_ids", [])
                    ),
                    "strict_matching_chain_auth_ids": strict_side.get(
                        "matching_chain_auth_asym_ids", []
                    ),
                    "strict_selected_chain": (
                        strict_side.get("chain").auth
                        if strict_side.get("ok")
                        else None
                    ),
                    "strict_selected_ligand_ccd": (
                        strict_side.get("ligand").ccd
                        if strict_side.get("ok")
                        else None
                    ),
                    "strict_selected_ligand_role": (
                        ligand_role(strict_side["ligand"].ccd, lexicon=ROLE_LEXICON)
                        if strict_side.get("ok")
                        else None
                    ),
                    "strict_selected_ligand_seqid": (
                        strict_side.get("ligand").seqid
                        if strict_side.get("ok")
                        else None
                    ),
                    "strict_selected_contact_count": (
                        strict_side.get("contact_count")
                        if strict_side.get("ok")
                        else None
                    ),
                    "n_eligible_ligands": (
                        strict_side.get("n_eligible_ligands")
                        if strict_side.get("ok")
                        else (
                            sum(1 for ligand in structure.ligands if ligand.eligible)
                            if structure is not None
                            else 0
                        )
                    ),
                    "n_contacting_eligible_ligands": len(strict_ranked),
                    "strict_ranked_ligands": json.dumps(
                        strict_ranked, ensure_ascii=False, sort_keys=True
                    ),
                    "strict_all_eligible_ligands": json.dumps(
                        all_eligible, ensure_ascii=False, sort_keys=True
                    ),
                    "tolerant_selection_ok": bool(tolerant_side.get("ok")),
                    "tolerant_selection_reason": tolerant_side.get("reason"),
                    "tolerant_matching_chain_count": len(
                        tolerant_side.get("matching_chain_auth_asym_ids", [])
                    ),
                    "tolerant_matching_chain_auth_ids": tolerant_side.get(
                        "matching_chain_auth_asym_ids", []
                    ),
                    "tolerant_selected_chain": (
                        tolerant_side.get("chain").auth
                        if tolerant_side.get("ok")
                        else None
                    ),
                    "tolerant_selected_ligand_ccd": (
                        tolerant_side.get("ligand").ccd
                        if tolerant_side.get("ok")
                        else None
                    ),
                    "tolerant_selected_ligand_role": (
                        ligand_role(tolerant_side["ligand"].ccd, lexicon=ROLE_LEXICON)
                        if tolerant_side.get("ok")
                        else None
                    ),
                    "tolerant_selected_ligand_seqid": (
                        tolerant_side.get("ligand").seqid
                        if tolerant_side.get("ok")
                        else None
                    ),
                    "tolerant_selected_contact_count": (
                        tolerant_side.get("contact_count")
                        if tolerant_side.get("ok")
                        else None
                    ),
                    "tolerant_ranked_ligands": json.dumps(
                        tolerant_ranked, ensure_ascii=False, sort_keys=True
                    ),
                    "tolerant_only_mapping": bool(
                        tolerant_side.get("ok") and not strict_side.get("ok")
                    ),
                }
            )

        for ref_hash, idxs in sorted(by_ref.items()):
            strict_side = ref_results[ref_hash]["strict"]
            tolerant_side = ref_results[ref_hash]["tolerant"]
            realized_case_sha = (
                structure.sha256 if structure is not None else expected_sha
            )
            for idx in sorted(idxs):
                context = baseline["hit_contexts"][idx]
                q_side = context["q_selection"]
                original_row = context["original_row"]
                extended_row = context["extended_row"]
                base_fields = {
                    key: context.get(key)
                    for key in (
                        "pdb_id",
                        "primary_representative",
                        "primary_cluster_loses_all_members",
                        "all_flags",
                        "query_hash",
                        "query_sequence_length",
                        "reference_hash",
                        "reference_sequence_length",
                        "frozen_row_index",
                        "candidate_cif_sha256",
                    )
                }
                base = {
                    **base_fields,
                    "is_control": False,
                    "group": "review_case",
                    "prior_pdb_id": alt_id,
                    "prior_cif_sha256": realized_case_sha,
                }
                strict_ctx = old.evaluate_selected_pair(
                    base,
                    q_side,
                    strict_side,
                    original_row,
                    extended_row,
                    reason_prefix_candidate="candidate",
                    reason_prefix_reference="alternative_reference",
                )
                tolerant_ctx = old.evaluate_selected_pair(
                    {**base, "prior_pdb_id": alt_id},
                    q_side,
                    tolerant_side,
                    original_row,
                    extended_row,
                    reason_prefix_candidate="candidate",
                    reason_prefix_reference="tolerant_alternative_reference",
                )
                secondary_ctx = None
                if strict_side.get("ok") and len(strict_side.get("ranked_ligands", [])) >= 2:
                    ranked = strict_side["ranked_ligands"]
                    second = ranked[1]
                    secondary_side = {
                        **strict_side,
                        "ligand": second["ligand"],
                        "distances": second["distances"],
                        "contact_indices": second["contact_indices"],
                        "contact_count": second["contact_count"],
                        "pocket_coords": second["pocket_coords"],
                    }
                    secondary_ctx = old.evaluate_selected_pair(
                        base,
                        q_side,
                        secondary_side,
                        original_row,
                        extended_row,
                        reason_prefix_candidate="candidate",
                        reason_prefix_reference="secondary_alternative_reference",
                    )
                q_overlap = (
                    (strict_ctx.get("overlap_by_radius") or {})
                    .get(3.0, {})
                    .get("query_to_reference_atom_fraction")
                )
                r_overlap = (
                    (strict_ctx.get("overlap_by_radius") or {})
                    .get(3.0, {})
                    .get("reference_to_query_atom_fraction")
                )
                t_q_overlap = (
                    (tolerant_ctx.get("overlap_by_radius") or {})
                    .get(3.0, {})
                    .get("query_to_reference_atom_fraction")
                )
                t_r_overlap = (
                    (tolerant_ctx.get("overlap_by_radius") or {})
                    .get(3.0, {})
                    .get("reference_to_query_atom_fraction")
                )
                strict_dm = strict_ctx.get("domain_metrics") or {}
                strict_cm = strict_ctx.get("contact_metrics") or {}
                tolerant_dm = tolerant_ctx.get("domain_metrics") or {}
                tolerant_cm = tolerant_ctx.get("contact_metrics") or {}
                strict_lig = (
                    strict_side.get("ligand") if strict_side.get("ok") else None
                )
                tolerant_lig = (
                    tolerant_side.get("ligand") if tolerant_side.get("ok") else None
                )
                second_lig = (
                    secondary_ctx.get("r_ligand") if secondary_ctx is not None else None
                )
                pair_row = {
                    "pdb_id": context["pdb_id"],
                    "primary_representative": context["primary_representative"],
                    "query_hash": context["query_hash"],
                    "reference_hash": context["reference_hash"],
                    "old_primary_prior_pdb_id": context["prior_pdb_id"],
                    "alt_pdb_id": alt_id,
                    "alt_cif_sha256": expected_sha,
                    "frozen_row_index": context["frozen_row_index"],
                    "strict_selection_ok": bool(strict_side.get("ok")),
                    "strict_selection_reason": strict_side.get("reason"),
                    "strict_selected_chain": (
                        strict_side.get("chain").auth
                        if strict_side.get("ok")
                        else None
                    ),
                    "strict_matching_chain_auth_ids": strict_side.get(
                        "matching_chain_auth_asym_ids", []
                    ),
                    "strict_selected_ligand_ccd": (
                        strict_lig.ccd if strict_lig is not None else None
                    ),
                    "strict_selected_ligand_role": (
                        ligand_role(strict_lig.ccd, lexicon=ROLE_LEXICON)
                        if strict_lig is not None
                        else None
                    ),
                    "strict_selected_ligand_auth_chain": (
                        strict_lig.auth if strict_lig is not None else None
                    ),
                    "strict_selected_ligand_label_asym_id": (
                        strict_lig.label if strict_lig is not None else None
                    ),
                    "strict_selected_ligand_seqid": (
                        strict_lig.seqid if strict_lig is not None else None
                    ),
                    "strict_selected_ligand_heavy_atoms": (
                        strict_lig.heavy_count if strict_lig is not None else None
                    ),
                    "strict_contact_count": (
                        strict_side.get("contact_count")
                        if strict_side.get("ok")
                        else None
                    ),
                    "strict_n_eligible_ligands": (
                        strict_side.get("n_eligible_ligands")
                        if strict_side.get("ok")
                        else None
                    ),
                    "strict_ranked_ligand_count": (
                        len(strict_side.get("ranked_ligands", []))
                        if strict_side.get("ok")
                        else None
                    ),
                    "strict_call": strict_ctx["call"],
                    "strict_unresolved_reason": strict_ctx.get("unresolved_reason"),
                    "strict_domain_structurally_supported": strict_dm.get(
                        "domain_structurally_supported"
                    ),
                    "strict_n_resolved_ca_pairs": strict_dm.get("n_resolved_ca_pairs"),
                    "strict_alignment_fraction_resolved": strict_dm.get(
                        "alignment_fraction_resolved"
                    ),
                    "strict_ca_rmsd_angstrom": strict_dm.get("ca_rmsd_angstrom"),
                    "strict_fraction_ca_within_5A": strict_dm.get(
                        "fraction_of_resolved_ca_pairs_within_5A"
                    ),
                    "strict_primary_pocket_overlap": strict_ctx.get(
                        "primary_pocket_overlap"
                    ),
                    "strict_overlap_3A_q_to_r": q_overlap,
                    "strict_overlap_3A_r_to_q": r_overlap,
                    "strict_n_both_contact": strict_cm.get(
                        "n_aligned_pair_both_contact"
                    ),
                    "strict_contact_recall_q": strict_cm.get(
                        "contact_pair_recall_query"
                    ),
                    "strict_contact_recall_r": strict_cm.get(
                        "contact_pair_recall_reference"
                    ),
                    "strict_contact_jaccard": strict_cm.get(
                        "contact_jaccard_aligned"
                    ),
                    "secondary_ligand_ccd": (
                        second_lig.ccd if second_lig is not None else None
                    ),
                    "secondary_ligand_role": (
                        ligand_role(second_lig.ccd, lexicon=ROLE_LEXICON)
                        if second_lig is not None
                        else None
                    ),
                    "secondary_ligand_seqid": (
                        second_lig.seqid if second_lig is not None else None
                    ),
                    "secondary_contact_count": (
                        secondary_ctx.get("r_selection", {}).get("contact_count")
                        if secondary_ctx is not None
                        else None
                    ),
                    "secondary_call": (
                        secondary_ctx["call"] if secondary_ctx is not None else None
                    ),
                    "secondary_call_differs": (
                        secondary_ctx is not None
                        and secondary_ctx["call"] != strict_ctx["call"]
                    ),
                    "tolerant_selection_ok": bool(tolerant_side.get("ok")),
                    "tolerant_selection_reason": tolerant_side.get("reason"),
                    "tolerant_selected_chain": (
                        tolerant_side.get("chain").auth
                        if tolerant_side.get("ok")
                        else None
                    ),
                    "tolerant_matching_chain_auth_ids": tolerant_side.get(
                        "matching_chain_auth_asym_ids", []
                    ),
                    "tolerant_selected_ligand_ccd": (
                        tolerant_lig.ccd if tolerant_lig is not None else None
                    ),
                    "tolerant_selected_ligand_role": (
                        ligand_role(tolerant_lig.ccd, lexicon=ROLE_LEXICON)
                        if tolerant_lig is not None
                        else None
                    ),
                    "tolerant_selected_ligand_auth_chain": (
                        tolerant_lig.auth if tolerant_lig is not None else None
                    ),
                    "tolerant_selected_ligand_label_asym_id": (
                        tolerant_lig.label if tolerant_lig is not None else None
                    ),
                    "tolerant_selected_ligand_seqid": (
                        tolerant_lig.seqid if tolerant_lig is not None else None
                    ),
                    "tolerant_selected_ligand_heavy_atoms": (
                        tolerant_lig.heavy_count if tolerant_lig is not None else None
                    ),
                    "tolerant_contact_count": (
                        tolerant_side.get("contact_count")
                        if tolerant_side.get("ok")
                        else None
                    ),
                    "tolerant_ranked_ligand_count": (
                        len(tolerant_side.get("ranked_ligands", []))
                        if tolerant_side.get("ok")
                        else None
                    ),
                    "tolerant_call": tolerant_ctx["call"],
                    "tolerant_unresolved_reason": tolerant_ctx.get(
                        "unresolved_reason"
                    ),
                    "tolerant_domain_structurally_supported": tolerant_dm.get(
                        "domain_structurally_supported"
                    ),
                    "tolerant_n_resolved_ca_pairs": tolerant_dm.get(
                        "n_resolved_ca_pairs"
                    ),
                    "tolerant_alignment_fraction_resolved": tolerant_dm.get(
                        "alignment_fraction_resolved"
                    ),
                    "tolerant_ca_rmsd_angstrom": tolerant_dm.get(
                        "ca_rmsd_angstrom"
                    ),
                    "tolerant_fraction_ca_within_5A": tolerant_dm.get(
                        "fraction_of_resolved_ca_pairs_within_5A"
                    ),
                    "tolerant_primary_pocket_overlap": tolerant_ctx.get(
                        "primary_pocket_overlap"
                    ),
                    "tolerant_overlap_3A_q_to_r": t_q_overlap,
                    "tolerant_overlap_3A_r_to_q": t_r_overlap,
                    "tolerant_n_both_contact": tolerant_cm.get(
                        "n_aligned_pair_both_contact"
                    ),
                    "tolerant_contact_recall_q": tolerant_cm.get(
                        "contact_pair_recall_query"
                    ),
                    "tolerant_contact_recall_r": tolerant_cm.get(
                        "contact_pair_recall_reference"
                    ),
                    "tolerant_contact_jaccard": tolerant_cm.get(
                        "contact_jaccard_aligned"
                    ),
                }
                alt_pair_rows.append(pair_row)
                per_hit_entries[idx].append(
                    {
                        "alt_pdb_id": alt_id,
                        "strict_call": strict_ctx["call"],
                        "strict_selection_ok": bool(strict_side.get("ok")),
                        "strict_reason": strict_ctx.get("unresolved_reason"),
                        "strict_compact": _compact_context(strict_ctx),
                        "tolerant_call": tolerant_ctx["call"],
                        "tolerant_selection_ok": bool(tolerant_side.get("ok")),
                        "tolerant_reason": tolerant_ctx.get("unresolved_reason"),
                        "tolerant_compact": _compact_context(tolerant_ctx),
                    }
                )
        if alt_index % 100 == 0 or alt_index == len(requests_by_alt):
            print(
                f"[alternatives] {alt_index}/{len(requests_by_alt)} alt PDBs, "
                f"{len(alt_pair_rows)} pair rows, {time.time() - start:.1f}s",
                file=sys.stderr,
                flush=True,
            )

    _ensure(
        len(alt_pair_rows) == EXPECTED_HIT_ALT_PAIRS,
        f"unexpected evaluated alt pair rows: {len(alt_pair_rows)}",
    )
    _ensure(
        len(ref_alt_rows) == EXPECTED_REF_ALT_PAIRS,
        f"unexpected ref-alt rows: {len(ref_alt_rows)}",
    )
    _ensure(not parse_failures, f"alt CIF parse/hash failures: {parse_failures[:3]}")
    _ensure(
        alt_hashes_verified == EXPECTED_ALT_PDBS,
        "alt hash verification count mismatch",
    )

    # Scenario summaries for each old unresolved hit.
    hit_scenarios: dict[str, dict[int, dict[str, Any]]] = {
        scenario: {} for scenario in SCENARIOS
    }
    hit_followup_rows: dict[int, dict[str, Any]] = {}
    for idx, context in unresolved:
        entries = per_hit_entries.get(idx, [])
        alt_ids = alt_ids_for_hit[idx]
        _ensure(
            len(entries) == len(alt_ids),
            f"entry count mismatch for hit index {idx}",
        )
        if entries:
            selection_ok = [e for e in entries if e["strict_selection_ok"]]
            if selection_ok:
                rep_entry = min(selection_ok, key=lambda e: e["alt_pdb_id"])
            else:
                rep_entry = min(entries, key=lambda e: e["alt_pdb_id"])
            representative = {
                "alt_pdb_id": rep_entry["alt_pdb_id"],
                "call": rep_entry["strict_call"],
                "compact": rep_entry["strict_compact"],
                "strict_selection_success": representative_selection_flag(rep_entry),
            }
            resolved_strict = [
                e for e in entries if e["strict_call"] != "UNRESOLVED_DATA"
            ]
            if resolved_strict:
                best_entry = min(
                    resolved_strict,
                    key=lambda e: (
                        _sorted_rank_policy_call(e["strict_call"]),
                        e["alt_pdb_id"],
                    ),
                )
                best = {
                    "alt_pdb_id": best_entry["alt_pdb_id"],
                    "call": best_entry["strict_call"],
                    "compact": best_entry["strict_compact"],
                }
            else:
                best = {
                    "alt_pdb_id": None,
                    "call": "UNRESOLVED_DATA",
                    "compact": context,
                }
            unresolved_entries = [
                e for e in entries if e["strict_call"] == "UNRESOLVED_DATA"
            ]
            if unresolved_entries:
                worst_entry = min(
                    unresolved_entries, key=lambda e: e["alt_pdb_id"]
                )
                worst = {
                    "alt_pdb_id": worst_entry["alt_pdb_id"],
                    "call": "UNRESOLVED_DATA",
                    "compact": worst_entry["strict_compact"],
                }
            elif resolved_strict:
                worst_entry = min(
                    resolved_strict,
                    key=lambda e: (
                        -_sorted_rank_policy_call(e["strict_call"]),
                        e["alt_pdb_id"],
                    ),
                )
                worst = {
                    "alt_pdb_id": worst_entry["alt_pdb_id"],
                    "call": worst_entry["strict_call"],
                    "compact": worst_entry["strict_compact"],
                }
            else:
                worst = {
                    "alt_pdb_id": None,
                    "call": "UNRESOLVED_DATA",
                    "compact": context,
                }
            resolved_tolerant = [
                e for e in entries if e["tolerant_call"] != "UNRESOLVED_DATA"
            ]
            if resolved_tolerant:
                tol_entry = min(
                    resolved_tolerant,
                    key=lambda e: (
                        _sorted_rank_policy_call(e["tolerant_call"]),
                        e["alt_pdb_id"],
                    ),
                )
                tolerant_best = {
                    "alt_pdb_id": tol_entry["alt_pdb_id"],
                    "call": tol_entry["tolerant_call"],
                    "compact": tol_entry["tolerant_compact"],
                }
            else:
                tolerant_best = {
                    "alt_pdb_id": None,
                    "call": "UNRESOLVED_DATA",
                    "compact": context,
                }
        else:
            representative = {
                "alt_pdb_id": None,
                "call": "UNRESOLVED_DATA",
                "compact": context,
                "strict_selection_success": False,
            }
            best = {
                "alt_pdb_id": None,
                "call": "UNRESOLVED_DATA",
                "compact": context,
            }
            worst = dict(best)
            tolerant_best = dict(best)
        for scenario, payload in (
            ("representative", representative),
            ("best_evidence", best),
            ("worst_evidence", worst),
            ("tolerant_best_evidence", tolerant_best),
        ):
            hit_scenarios[scenario][idx] = payload
        strict_calls = Counter(e["strict_call"] for e in entries)
        hit_followup_rows[idx] = {
            "followup_applicable": True,
            "n_alternatives": len(alt_ids),
            "n_alt_strict_selection_success": sum(
                1 for e in entries if e["strict_selection_ok"]
            ),
            "n_alt_strict_resolved_calls": sum(
                1 for e in entries if e["strict_call"] != "UNRESOLVED_DATA"
            ),
            "n_alt_tolerant_resolved_calls": sum(
                1 for e in entries if e["tolerant_call"] != "UNRESOLVED_DATA"
            ),
            "representative_alt_pdb": representative["alt_pdb_id"],
            "representative_call": representative["call"],
            "best_evidence_call": best["call"],
            "best_evidence_alt_pdb": best["alt_pdb_id"],
            "worst_evidence_call": worst["call"],
            "worst_evidence_alt_pdb": worst["alt_pdb_id"],
            "tolerant_best_evidence_call": tolerant_best["call"],
            "tolerant_best_alt_pdb": tolerant_best["alt_pdb_id"],
            "strict_alt_call_counts": json.dumps(
                dict(strict_calls), ensure_ascii=False, sort_keys=True
            ),
        }
    return {
        "alt_pair_rows": alt_pair_rows,
        "ref_alt_rows": ref_alt_rows,
        "per_hit_entries": per_hit_entries,
        "hit_scenarios": hit_scenarios,
        "hit_followup_rows": hit_followup_rows,
        "alt_ids_for_hit": alt_ids_for_hit,
        "unresolved_indices": [idx for idx, _ in unresolved],
        "unresolved_chains": unresolved_chains,
        "unresolved_ligands": unresolved_ligands,
        "rows_with_alt": rows_with_alt,
        "rows_without_alt": len(unresolved) - rows_with_alt,
        "alt_hashes_verified": alt_hashes_verified,
        "parse_failures": parse_failures,
        "pair_call_counts": dict(Counter(row["strict_call"] for row in alt_pair_rows)),
        "tolerant_pair_call_counts": dict(
            Counter(row["tolerant_call"] for row in alt_pair_rows)
        ),
        "strict_selection_success_pairs": sum(
            1 for row in alt_pair_rows if row["strict_selection_ok"]
        ),
        "tolerant_selection_success_pairs": sum(
            1 for row in alt_pair_rows if row["tolerant_selection_ok"]
        ),
        "tolerant_only_ref_alt_pairs": sum(
            1 for row in ref_alt_rows if row["tolerant_only_mapping"]
        ),
        "secondary_pairs_evaluated": sum(
            1 for row in alt_pair_rows if row["secondary_call"] is not None
        ),
        "secondary_call_changes": sum(
            1 for row in alt_pair_rows if row["secondary_call_differs"]
        ),
    }


def representative_selection_flag(entry: dict[str, Any]) -> bool:
    return bool(entry.get("strict_selection_ok"))


# ---------------------------------------------------------------------------
# New independent control panel
# ---------------------------------------------------------------------------


def _new_control_pairs(pre: dict[str, Any]) -> list[dict[str, Any]]:
    panel = pre["control_panel_independent_v1"]
    pairs: list[dict[str, Any]] = []
    for item in panel["positive_homolog_pairs"]:
        pairs.append({**item, "group": "positive_homolog"})
    for item in panel["nonhomolog_negative_pairs"]:
        pairs.append({**item, "group": "nonhomolog_negative"})
    for item in panel["domain_matched_pocket_discordant_negative_pairs"]:
        pairs.append(
            {
                **item,
                "group": "domain_matched_pocket_discordant_negative",
            }
        )
    return pairs


def new_control_row_from_context(context: dict[str, Any]) -> dict[str, Any]:
    dm = context.get("domain_metrics") or {}
    cm = context.get("contact_metrics") or {}
    overlap = (context.get("overlap_by_radius") or {}).get(3.0) or {}
    original = context.get("original_row") or {}
    return {
        "pair_id": context.get("pair_id"),
        "group": context.get("group"),
        "query_pdb": context.get("query_pdb"),
        "reference_pdb": context.get("reference_pdb"),
        "query_target_ligand_ccd": context.get("query_target_ligand_ccd"),
        "reference_target_ligand_ccd": context.get("reference_target_ligand_ccd"),
        "query_ligand_role": context.get("query_ligand_role"),
        "reference_ligand_role": context.get("reference_ligand_role"),
        "expected_primary_call": context.get("expected_primary_call"),
        "observed_call": context.get("call"),
        "expected_match": bool(context.get("expected_match")),
        "gate_pass": bool(context.get("gate_pass")),
        "q_selected_chain": (
            context["q_chain"].auth if context.get("q_chain") else None
        ),
        "q_chain_label": (
            context["q_chain"].label if context.get("q_chain") else None
        ),
        "q_ligand_ccd": (
            context["q_ligand"].ccd if context.get("q_ligand") else None
        ),
        "q_ligand_role": (
            ligand_role(context["q_ligand"].ccd, lexicon=ROLE_LEXICON)
            if context.get("q_ligand")
            else None
        ),
        "q_ligand_auth_chain": (
            context["q_ligand"].auth if context.get("q_ligand") else None
        ),
        "q_ligand_label_asym_id": (
            context["q_ligand"].label if context.get("q_ligand") else None
        ),
        "q_ligand_seqid": (
            context["q_ligand"].seqid if context.get("q_ligand") else None
        ),
        "q_ligand_heavy_atom_count": (
            context["q_ligand"].heavy_count if context.get("q_ligand") else None
        ),
        "q_contact_count": cm.get("n_query_contacts"),
        "q_n_eligible_ligands": (
            context.get("q_selection") or {}
        ).get("n_eligible_ligands"),
        "q_n_target_ccd_ligands": (
            context.get("q_selection") or {}
        ).get("n_target_ccd_ligands"),
        "r_selected_chain": (
            context["r_chain"].auth if context.get("r_chain") else None
        ),
        "r_chain_label": (
            context["r_chain"].label if context.get("r_chain") else None
        ),
        "r_ligand_ccd": (
            context["r_ligand"].ccd if context.get("r_ligand") else None
        ),
        "r_ligand_role": (
            ligand_role(context["r_ligand"].ccd, lexicon=ROLE_LEXICON)
            if context.get("r_ligand")
            else None
        ),
        "r_ligand_auth_chain": (
            context["r_ligand"].auth if context.get("r_ligand") else None
        ),
        "r_ligand_label_asym_id": (
            context["r_ligand"].label if context.get("r_ligand") else None
        ),
        "r_ligand_seqid": (
            context["r_ligand"].seqid if context.get("r_ligand") else None
        ),
        "r_ligand_heavy_atom_count": (
            context["r_ligand"].heavy_count if context.get("r_ligand") else None
        ),
        "r_contact_count": cm.get("n_reference_contacts"),
        "r_n_eligible_ligands": (
            context.get("r_selection") or {}
        ).get("n_eligible_ligands"),
        "r_n_target_ccd_ligands": (
            context.get("r_selection") or {}
        ).get("n_target_ccd_ligands"),
        "mmseqs_fident": old.safe_float(original.get("fident")),
        "mmseqs_alnlen": old.safe_float(original.get("alnlen")),
        "mmseqs_qstart": old.safe_float(original.get("qstart")),
        "mmseqs_qend": old.safe_float(original.get("qend")),
        "mmseqs_tstart": old.safe_float(original.get("tstart")),
        "mmseqs_tend": old.safe_float(original.get("tend")),
        "mmseqs_qualifying_rows": (
            context.get("control_mmseqs") or {}
        ).get("qualifying_rows"),
        "n_resolved_ca_pairs": dm.get("n_resolved_ca_pairs"),
        "alignment_fraction_resolved": dm.get("alignment_fraction_resolved"),
        "ca_rmsd_angstrom": dm.get("ca_rmsd_angstrom"),
        "fraction_of_resolved_ca_pairs_within_5A": dm.get(
            "fraction_of_resolved_ca_pairs_within_5A"
        ),
        "domain_structurally_supported": dm.get(
            "domain_structurally_supported"
        ),
        "n_query_contacts": cm.get("n_query_contacts"),
        "n_reference_contacts": cm.get("n_reference_contacts"),
        "n_aligned_pair_both_contact": cm.get("n_aligned_pair_both_contact"),
        "contact_pair_recall_query": cm.get("contact_pair_recall_query"),
        "contact_pair_recall_reference": cm.get("contact_pair_recall_reference"),
        "contact_jaccard_aligned": cm.get("contact_jaccard_aligned"),
        "primary_pocket_overlap": context.get("primary_pocket_overlap"),
        "overlap_3A_q_to_r": overlap.get("query_to_reference_atom_fraction"),
        "overlap_3A_r_to_q": overlap.get("reference_to_atom_fraction")
        if False
        else overlap.get("reference_to_query_atom_fraction"),
        "unresolved_reason": context.get("unresolved_reason"),
        "rationale": context.get("rationale"),
    }


def evaluate_new_controls(
    pre: dict[str, Any], runtime_dir: Path
) -> dict[str, Any]:
    panel = pre["control_panel_independent_v1"]
    expected_hashes = panel["new_control_cif_sha256"]
    pairs = _new_control_pairs(pre)
    _ensure(len(pairs) == EXPECTED_NEW_CONTROL_PAIRS, "new control pair count mismatch")
    _ensure(
        len(expected_hashes) == EXPECTED_NEW_CONTROL_PDBS,
        "new control PDB count mismatch",
    )
    structure_cache: dict[str, old.StructureData] = {}
    contexts: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    ligand_positions: list[dict[str, Any]] = []
    search_root = runtime_dir / "new_control_mmseqs"
    search_root.mkdir(parents=True, exist_ok=True)
    for item in pairs:
        pair_id = item["pair_id"]
        group = item["group"]
        query_pdb = item["query_pdb"]
        reference_pdb = item["reference_pdb"]
        for pdb_id in (query_pdb, reference_pdb):
            if pdb_id not in structure_cache:
                path = CONTROL_CIF_DIR / f"{pdb_id}.cif.gz"
                _ensure(path.exists(), f"missing new control CIF: {path}")
                _ensure(
                    old.sha256_file(path) == expected_hashes[pdb_id],
                    f"new control CIF hash mismatch: {pdb_id}",
                )
                structure_cache[pdb_id] = old.parse_structure(
                    path, expected_sha=expected_hashes[pdb_id]
                )
        query_structure = structure_cache[query_pdb]
        reference_structure = structure_cache[reference_pdb]
        query_side = select_control_side_target_ccd(
            query_structure, item["query_ligand_ccd"], {}
        )
        reference_side = select_control_side_target_ccd(
            reference_structure, item["reference_ligand_ccd"], {}
        )
        base = {
            "is_control": True,
            "group": group,
            "pair_id": pair_id,
            "query_pdb": query_pdb,
            "reference_pdb": reference_pdb,
            "query_target_ligand_ccd": item["query_ligand_ccd"],
            "reference_target_ligand_ccd": item["reference_ligand_ccd"],
            "query_ligand_role": item["query_role"],
            "reference_ligand_role": item["reference_role"],
            "expected_primary_call": item["expected_primary_call"],
            "rationale": item["rationale"],
        }
        if not query_side.get("ok") or not reference_side.get("ok"):
            context = old.make_empty_context(base)
            context["q_selection"] = query_side
            context["r_selection"] = reference_side
            context["unresolved_reason"] = (
                f"control_selection_failed:q={query_side.get('reason')};"
                f"r={reference_side.get('reason')}"
            )
            context["call"] = "UNRESOLVED_DATA"
            context["expected_match"] = False
            context["gate_pass"] = False
            contexts.append(context)
            rows.append(new_control_row_from_context(context))
            continue
        pair_dir = search_root / pair_id
        pair_dir.mkdir(parents=True, exist_ok=True)
        query_seq = query_side["chain"].sequence
        reference_seq = reference_side["chain"].sequence
        q_fasta = pair_dir / "query.fasta"
        t_fasta = pair_dir / "target.fasta"
        old.write_fasta_map(q_fasta, {f"control_query_{pair_id}": query_seq})
        old.write_fasta_map(t_fasta, {f"control_target_{pair_id}": reference_seq})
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
            if float(row["fident"]) >= 0.30
            and int(float(row["alnlen"])) >= 50
        ]
        if not qualifying:
            context = old.make_empty_context(base)
            context.update(
                {
                    "q_selection": query_side,
                    "r_selection": reference_side,
                    "call": "NO_DOMAIN_HIT",
                    "sensitivity_available": False,
                }
            )
            if group == "positive_homolog":
                context["gate_pass"] = False
            elif group == "nonhomolog_negative":
                context["gate_pass"] = True
            else:
                context["gate_pass"] = False
            context["expected_match"] = (
                context["call"] == item["expected_primary_call"]
            )
            context["control_mmseqs"] = {
                "original_rows": len(original_result["rows"]),
                "qualifying_rows": 0,
                "selected_original": None,
                "extended_run": False,
                "original_output_sha256": original_result["output_sha256"],
            }
            contexts.append(context)
            rows.append(new_control_row_from_context(context))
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
        context["expected_match"] = (
            context["call"] == item["expected_primary_call"]
        )
        if group == "positive_homolog":
            context["gate_pass"] = (
                context["call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            )
        elif group == "nonhomolog_negative":
            context["gate_pass"] = context["call"] in {
                "NO_DOMAIN_HIT",
                "WEAK_DOMAIN_NO_POCKET_SUPPORT",
                "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
                "NONCONTACT_CANDIDATE_CHAIN",
            }
        else:
            context["gate_pass"] = (
                context["call"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
            )
        context["sensitivity_available"] = (
            context["call"] != "UNRESOLVED_DATA"
            and context.get("q_chain") is not None
            and context.get("r_chain") is not None
        )
        contexts.append(context)
        rows.append(new_control_row_from_context(context))

    # Selected-chain ligand position diagnostics for all controls.
    for item in pairs:
        pair_id = item["pair_id"]
        group = item["group"]
        for side, pdb_id, target_ccd in (
            ("query", item["query_pdb"], item["query_ligand_ccd"]),
            ("reference", item["reference_pdb"], item["reference_ligand_ccd"]),
        ):
            structure = structure_cache[pdb_id]
            context = next(row_ctx for row_ctx in contexts if row_ctx["pair_id"] == pair_id)
            selected_chain = (
                context["q_chain"] if side == "query" else context["r_chain"]
            )
            selected_ligand = (
                context["q_ligand"] if side == "query" else context["r_ligand"]
            )
            if selected_chain is None:
                continue
            all_eligible = [
                ligand for ligand in structure.ligands if ligand.eligible
            ]
            cache: dict[tuple[int, int, int], np.ndarray] = {}
            for ligand in all_eligible:
                distances = old.residue_contact_distances(
                    selected_chain, ligand, cache
                )
                contacts = len(
                    old.contact_indices(distances, old.CONTACT_CUTOFF)
                )
                ligand_positions.append(
                    {
                        "pair_id": pair_id,
                        "group": group,
                        "side": side,
                        "pdb_id": pdb_id,
                        "selected_chain_auth": selected_chain.auth,
                        "selected_chain_label": selected_chain.label,
                        "target_ligand_ccd": str(target_ccd),
                        "ligand_ccd": ligand.ccd,
                        "ligand_role": ligand_role(
                            ligand.ccd, lexicon=ROLE_LEXICON
                        ),
                        "ligand_auth_chain": ligand.auth,
                        "ligand_label_asym_id": ligand.label,
                        "ligand_seqid": ligand.seqid,
                        "ligand_heavy_atom_count": ligand.heavy_count,
                        "eligible": True,
                        "contact_count_selected_chain": contacts,
                        "contacting_selected_chain": bool(contacts > 0),
                        "selected_primary_ligand": bool(
                            selected_ligand is not None
                            and ligand.ccd == selected_ligand.ccd
                            and ligand.auth == selected_ligand.auth
                            and ligand.label == selected_ligand.label
                            and ligand.seqid == selected_ligand.seqid
                        ),
                        "is_target_ccd": bool(
                            ligand.ccd.upper() == str(target_ccd).upper()
                        ),
                    }
                )
    n_pairs = len(pairs)
    n_pass = sum(1 for context in contexts if context.get("gate_pass"))
    panel_pass = bool(n_pairs and n_pass == n_pairs)
    by_group: dict[str, dict[str, Any]] = {}
    for group in (
        "positive_homolog",
        "nonhomolog_negative",
        "domain_matched_pocket_discordant_negative",
    ):
        group_contexts = [c for c in contexts if c["group"] == group]
        successes = sum(1 for c in group_contexts if c.get("gate_pass"))
        by_group[group] = {
            "n": len(group_contexts),
            "successes": successes,
            "gate_pass_interval": old.clopper_pearson_interval(
                successes, len(group_contexts)
            ),
            "expected_matches": sum(
                1 for c in group_contexts if c.get("expected_match")
            ),
            "call_counts": dict(Counter(c["call"] for c in group_contexts)),
        }
    failures = [
        {
            "pair_id": context["pair_id"],
            "group": context["group"],
            "observed_call": context["call"],
            "expected_primary_call": context["expected_primary_call"],
            "unresolved_reason": context.get("unresolved_reason"),
        }
        for context in contexts
        if not context.get("gate_pass")
    ]
    return {
        "pre_registered_control_pdbs_disjointness": panel["disjointness"],
        "control_pair_count": n_pairs,
        "control_pdb_count": len(structure_cache),
        "n_gate_pass": n_pass,
        "panel_gate_pass": panel_pass,
        "validation_gate": panel["validation_gate"],
        "by_group": by_group,
        "failures": failures,
        "contexts": contexts,
        "rows": rows,
        "ligand_positions": ligand_positions,
    }


# ---------------------------------------------------------------------------
# P_02/P_03 failure diagnostics
# ---------------------------------------------------------------------------


def _diag_base_from_control(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "is_control": True,
        "group": context.get("group"),
        "pair_id": context.get("pair_id"),
        "query_pdb": context.get("query_pdb"),
        "reference_pdb": context.get("reference_pdb"),
        "expected_primary_call": context.get("expected_primary_call"),
        "rationale": context.get("rationale"),
    }


def _pair_side_with_ligand(
    base_side: dict[str, Any],
    chain: old.PolymerChain,
    ligand: old.Ligand,
    contact_cache: dict[tuple[int, int, int], np.ndarray],
) -> dict[str, Any]:
    distances = old.residue_contact_distances(chain, ligand, contact_cache)
    contacts = old.contact_indices(distances, old.CONTACT_CUTOFF)
    return {
        **base_side,
        "ok": True,
        "ligand": ligand,
        "distances": distances,
        "contact_indices": contacts,
        "contact_count": int(len(contacts)),
        "pocket_coords": old.pocket_coords_for_indices(chain, contacts),
    }


def _diag_row(
    diagnostic_id: str,
    diagnostic_type: str,
    context: dict[str, Any],
    *,
    query_ligand: old.Ligand | None,
    reference_ligand: old.Ligand | None,
    is_old_primary: bool,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    thresholds = thresholds or {}
    dm = context.get("domain_metrics") or {}
    cm = context.get("contact_metrics") or {}
    overlap = (context.get("overlap_by_radius") or {}).get(3.0) or {}
    return {
        "diagnostic_id": diagnostic_id,
        "diagnostic_type": diagnostic_type,
        "pair_id": context.get("pair_id"),
        "query_pdb": context.get("query_pdb"),
        "reference_pdb": context.get("reference_pdb"),
        "query_ligand_ccd": query_ligand.ccd if query_ligand else None,
        "query_ligand_role": (
            ligand_role(query_ligand.ccd, lexicon=ROLE_LEXICON)
            if query_ligand
            else None
        ),
        "query_ligand_auth_chain": query_ligand.auth if query_ligand else None,
        "query_ligand_seqid": query_ligand.seqid if query_ligand else None,
        "query_contact_count": cm.get("n_query_contacts"),
        "reference_ligand_ccd": reference_ligand.ccd if reference_ligand else None,
        "reference_ligand_role": (
            ligand_role(reference_ligand.ccd, lexicon=ROLE_LEXICON)
            if reference_ligand
            else None
        ),
        "reference_ligand_auth_chain": (
            reference_ligand.auth if reference_ligand else None
        ),
        "reference_ligand_seqid": (
            reference_ligand.seqid if reference_ligand else None
        ),
        "reference_contact_count": cm.get("n_reference_contacts"),
        "is_old_primary_selection": bool(is_old_primary),
        "n_resolved_ca_pairs": dm.get("n_resolved_ca_pairs"),
        "alignment_fraction_resolved": dm.get("alignment_fraction_resolved"),
        "ca_rmsd_angstrom": dm.get("ca_rmsd_angstrom"),
        "fraction_ca_within_5A": dm.get(
            "fraction_of_resolved_ca_pairs_within_5A"
        ),
        "domain_structural_supported": dm.get("domain_structurally_supported"),
        "max_ca_rmsd_threshold": thresholds.get("max_ca_rmsd"),
        "min_ca_fraction_threshold": thresholds.get("min_ca_fraction"),
        "min_resolved_pairs_threshold": thresholds.get("min_resolved_pairs"),
        "primary_pocket_overlap": context.get("primary_pocket_overlap"),
        "q_to_r_overlap": overlap.get("query_to_reference_atom_fraction"),
        "r_to_q_overlap": overlap.get("reference_to_query_atom_fraction"),
        "n_both_contact": cm.get("n_aligned_pair_both_contact"),
        "contact_recall_q": cm.get("contact_pair_recall_query"),
        "contact_recall_r": cm.get("contact_pair_recall_reference"),
        "call": context.get("call"),
        "unresolved_reason": context.get("unresolved_reason"),
    }


def evaluate_p02_p03_diagnostics(
    pre: dict[str, Any],
    baseline_controls: dict[str, Any],
) -> dict[str, Any]:
    old_pre = old.verify_pre_registration()
    old_hashes = old_pre["control_panel"]["control_cif_sha256"]
    contexts_by_pair = {
        context["pair_id"]: context
        for context in baseline_controls["contexts"]
    }
    diag_rows: list[dict[str, Any]] = []
    diagnostics: dict[str, Any] = {
        "reporting_rule": pre["p02_p03_diagnostics"]["reporting_rule"],
        "baseline_reproduction": {},
        "P_02": {},
        "P_03": {},
    }
    for pair_id in ("P_02", "P_03"):
        context = contexts_by_pair[pair_id]
        spec = pre["p02_p03_diagnostics"][pair_id]
        query_pdb = context["query_pdb"]
        reference_pdb = context["reference_pdb"]
        query_structure = old.parse_structure(
            OLD_CACHE_ROOT / "control_cif" / f"{query_pdb}.cif.gz",
            expected_sha=old_hashes[query_pdb],
        )
        reference_structure = old.parse_structure(
            OLD_CACHE_ROOT / "control_cif" / f"{reference_pdb}.cif.gz",
            expected_sha=old_hashes[reference_pdb],
        )
        q_chain = context["q_chain"]
        r_chain = context["r_chain"]
        q_base_side = context["q_selection"]
        r_base_side = context["r_selection"]
        old_q_lig = context["q_ligand"]
        old_r_lig = context["r_ligand"]
        q_eligible = [
            ligand for ligand in query_structure.ligands if ligand.eligible
        ]
        r_eligible = [
            ligand for ligand in reference_structure.ligands if ligand.eligible
        ]
        cache: dict[tuple[int, int, int], np.ndarray] = {}
        q_instances = []
        for ligand in q_eligible:
            side = _pair_side_with_ligand(q_base_side, q_chain, ligand, cache)
            q_instances.append((ligand, side))
        r_instances = []
        for ligand in r_eligible:
            side = _pair_side_with_ligand(r_base_side, r_chain, ligand, cache)
            r_instances.append((ligand, side))
        # Diagnostic pairs are all eligible instances with >=1 contact on the
        # old-selected chain (zero-contact eligible instances are reported as
        # excluded diagnostics, not silently substituted).
        q_contacting = [
            (ligand, side) for ligand, side in q_instances if side["contact_count"] > 0
        ]
        r_contacting = [
            (ligand, side) for ligand, side in r_instances if side["contact_count"] > 0
        ]
        pair_results = []
        q_identity = (old_q_lig.ccd, old_q_lig.auth, old_q_lig.label, old_q_lig.seqid)
        r_identity = (old_r_lig.ccd, old_r_lig.auth, old_r_lig.label, old_r_lig.seqid)
        for q_lig, q_side in q_contacting:
            for r_lig, r_side in r_contacting:
                diag_ctx = old.evaluate_selected_pair(
                    _diag_base_from_control(context),
                    q_side,
                    r_side,
                    context["original_row"],
                    context["extended_row"],
                    reason_prefix_candidate="control_query",
                    reason_prefix_reference="control_reference",
                )
                is_old_primary = (
                    (q_lig.ccd, q_lig.auth, q_lig.label, q_lig.seqid) == q_identity
                    and (r_lig.ccd, r_lig.auth, r_lig.label, r_lig.seqid)
                    == r_identity
                )
                row = _diag_row(
                    f"{pair_id}:pair:{q_lig.ccd}:{q_lig.seqid}:{r_lig.ccd}:{r_lig.seqid}",
                    "ligand_pair",
                    diag_ctx,
                    query_ligand=q_lig,
                    reference_ligand=r_lig,
                    is_old_primary=is_old_primary,
                )
                diag_rows.append(row)
                pair_results.append(row)
        baseline_diag = next(
            row for row in pair_results if row["is_old_primary_selection"]
        )
        expected = spec["reference_evidence_to_reproduce"]
        checks: dict[str, Any] = {"pair_id": pair_id, "metrics_match": True}
        if pair_id == "P_02":
            expected_pairs = {
                "primary_pocket_overlap": expected["old_primary_overlap"],
                "q_to_r_overlap": expected["old_q_to_r"],
                "r_to_q_overlap": expected["old_r_to_q"],
                "ca_rmsd_angstrom": expected["old_ca_rmsd_angstrom"],
                "contact_recall_q": expected["old_contact_recall_q"],
                "contact_recall_r": expected["old_contact_recall_r"],
                "n_both_contact": expected["old_n_both_contact"],
            }
            for key, expected_value in expected_pairs.items():
                actual_value = baseline_diag[key]
                if actual_value is None or abs(float(actual_value) - float(expected_value)) > 5e-5:
                    checks["metrics_match"] = False
                    checks.setdefault("mismatches", []).append(
                        {"metric": key, "expected": expected_value, "actual": actual_value}
                    )
            checks["old_observed_call_matches"] = (
                baseline_diag["call"] == spec["old_observed_call"]
            )
            checks["old_expected_call_matches"] = (
                spec["old_expected_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            )
            fol_pair = next(
                (
                    row
                    for row in pair_results
                    if row["query_ligand_ccd"] == "MTX"
                    and row["reference_ligand_ccd"] == "FOL"
                ),
                None,
            )
            diagnostics["P_02"] = {
                "query_pdb": spec["query_pdb"],
                "reference_pdb": spec["reference_pdb"],
                "old_expected_call": spec["old_expected_call"],
                "old_observed_call": spec["old_observed_call"],
                "baseline_reproduction": checks,
                "old_primary_ligands": {
                    "query": baseline_diag["query_ligand_ccd"],
                    "reference": baseline_diag["reference_ligand_ccd"],
                },
                "eligible_instances_all": [
                    {
                        "ligand": _ligand_compact(ligand),
                        "contact_count_selected_chain": side["contact_count"],
                        "evaluated_in_pair_grid": side["contact_count"] > 0,
                    }
                    for ligand, side in q_instances
                ],
                "reference_eligible_instances_all": [
                    {
                        "ligand": _ligand_compact(ligand),
                        "contact_count_selected_chain": side["contact_count"],
                        "evaluated_in_pair_grid": side["contact_count"] > 0,
                    }
                    for ligand, side in r_instances
                ],
                "pair_results": pair_results,
                "alternative_fol_pair": fol_pair,
                "n_boundary_grid": 0,
                "n_grid_calls_supported": 0,
                "diagnostic_conclusion": (
                    "The old primary pair MTX vs NAP reproduces the observed "
                    "PARTIAL_DOMAIN_POCKET_OVERLAP; FOL is an alternative "
                    "eligible ligand in the same old-selected reference chain "
                    "and its diagnostic overlap is reported separately. No "
                    "primary call is changed and no ligand substitution is made."
                ),
            }
        else:
            expected_pairs = {
                "n_resolved_ca_pairs": expected["old_n_resolved_ca_pairs"],
                "alignment_fraction_resolved": expected["old_alignment_fraction_resolved"],
                "ca_rmsd_angstrom": expected["old_ca_rmsd_angstrom"],
                "fraction_ca_within_5A": expected["old_fraction_ca_within_5a"],
                "primary_pocket_overlap": expected["old_primary_overlap"],
                "q_to_r_overlap": expected["old_q_to_r"],
                "r_to_q_overlap": expected["old_r_to_q"],
                "n_both_contact": expected["old_n_both_contact"],
                "contact_recall_q": expected["old_contact_recall_q"],
                "contact_recall_r": expected["old_contact_recall_r"],
            }
            for key, expected_value in expected_pairs.items():
                actual_value = baseline_diag[key]
                if actual_value is None or abs(float(actual_value) - float(expected_value)) > 5e-5:
                    checks["metrics_match"] = False
                    checks.setdefault("mismatches", []).append(
                        {"metric": key, "expected": expected_value, "actual": actual_value}
                    )
            checks["old_observed_call_matches"] = (
                baseline_diag["call"] == spec["old_observed_call"]
            )
            checks["old_domain_support_matches"] = (
                baseline_diag["domain_structural_supported"]
                == expected["old_domain_structurally_supported"]
            )
            baseline_ctx = old.evaluate_selected_pair(
                _diag_base_from_control(context),
                q_contacting[0][1],
                r_contacting[0][1],
                context["original_row"],
                context["extended_row"],
                reason_prefix_candidate="control_query",
                reason_prefix_reference="control_reference",
            )
            grid_rows = []
            for max_rmsd in (3.0, 4.0, 5.0):
                for min_frac in (0.50, 0.70):
                    for min_pairs in (30, 40, 50):
                        dm = old.evaluate_domain_metrics(
                            baseline_ctx["aligned_residue_pairs"],
                            baseline_ctx["q_chain"],
                            baseline_ctx["r_chain"],
                            int(float(context["original_row"]["alnlen"])),
                            max_ca_rmsd=max_rmsd,
                            min_ca_fraction=min_frac,
                            min_resolved_pairs=min_pairs,
                            min_within5_fraction=old.MIN_CA_WITHIN5_FRACTION,
                        )
                        dm_ctx = dict(baseline_ctx)
                        dm_ctx["domain_metrics"] = dm
                        dm_ctx["call"] = old.classify_hit(
                            bool(dm["domain_structurally_supported"]),
                            baseline_ctx.get("primary_pocket_overlap"),
                            query_contacts=len(
                                baseline_ctx.get("q_contact_indices", set())
                            ),
                        )
                        row = _diag_row(
                            f"P_03:grid:rmsd{max_rmsd:.1f}:frac{min_frac:.2f}:pairs{min_pairs}",
                            "boundary_grid",
                            dm_ctx,
                            query_ligand=q_contacting[0][0],
                            reference_ligand=r_contacting[0][0],
                            is_old_primary=False,
                            thresholds={
                                "max_ca_rmsd": max_rmsd,
                                "min_ca_fraction": min_frac,
                                "min_resolved_pairs": min_pairs,
                            },
                        )
                        grid_rows.append(row)
                        diag_rows.append(row)
            diagnostics["P_03"] = {
                "query_pdb": spec["query_pdb"],
                "reference_pdb": spec["reference_pdb"],
                "old_expected_call": spec["old_expected_call"],
                "old_observed_call": spec["old_observed_call"],
                "baseline_reproduction": checks,
                "baseline_metrics": baseline_diag,
                "eligible_instances_all": [
                    {
                        "ligand": _ligand_compact(ligand),
                        "contact_count_selected_chain": side["contact_count"],
                        "evaluated_in_pair_grid": side["contact_count"] > 0,
                    }
                    for ligand, side in q_instances
                ],
                "reference_eligible_instances_all": [
                    {
                        "ligand": _ligand_compact(ligand),
                        "contact_count_selected_chain": side["contact_count"],
                        "evaluated_in_pair_grid": side["contact_count"] > 0,
                    }
                    for ligand, side in r_instances
                ],
                "pair_results": pair_results,
                "boundary_grid": grid_rows,
                "boundary_grid_n": len(grid_rows),
                "n_boundary_grid": len(grid_rows),
                "n_grid_calls_supported": sum(
                    1
                    for row in grid_rows
                    if row["domain_structural_supported"]
                ),
                "diagnostic_conclusion": (
                    "The old primary pair AQ4 vs AQ4 reproduces the observed "
                    "INDETERMINATE_WEAK_DOMAIN_POCKET because CA RMSD exceeds "
                    "the 4.0 A primary threshold while pocket overlap is high. "
                    "The pre-registered boundary grid is diagnostic only; no "
                    "threshold is changed and no primary reclassification is made."
                ),
            }
    _ensure(
        diagnostics["P_02"]["baseline_reproduction"]["metrics_match"],
        "P_02 baseline metrics failed to reproduce",
    )
    _ensure(
        diagnostics["P_03"]["baseline_reproduction"]["metrics_match"],
        "P_03 baseline metrics failed to reproduce",
    )
    _ensure(
        diagnostics["P_02"]["baseline_reproduction"]["old_observed_call_matches"],
        "P_02 observed call reproduction failed",
    )
    _ensure(
        diagnostics["P_03"]["baseline_reproduction"]["old_observed_call_matches"],
        "P_03 observed call reproduction failed",
    )
    return {
        "rows": diag_rows,
        "diagnostics": diagnostics,
    }


# ---------------------------------------------------------------------------
# Updated hit/case/cluster aggregation and compact summaries
# ---------------------------------------------------------------------------


def _count_distribution(
    labels: list[str], categories: list[str]
) -> dict[str, Any]:
    counts = Counter(labels)
    total = len(labels)
    raw = {category: int(counts.get(category, 0)) for category in categories}
    extra = sorted(set(counts) - set(categories))
    for category in extra:
        raw[category] = int(counts.get(category, 0))
    return {
        "total": total,
        "raw_counts": raw,
        "intervals_95": {
            category: old.clopper_pearson_interval(value, total)
            for category, value in raw.items()
        },
    }


def _scenario_contexts(
    baseline: dict[str, Any], alt_result: dict[str, Any]
) -> dict[str, list[dict[str, Any]]]:
    hit_scenarios = alt_result["hit_scenarios"]
    contexts_by_scenario: dict[str, list[dict[str, Any]]] = {}
    for scenario in SCENARIOS:
        scenario_contexts: list[dict[str, Any]] = []
        payloads = hit_scenarios[scenario]
        for idx, context in enumerate(baseline["hit_contexts"]):
            payload = payloads.get(idx)
            if payload is None:
                scenario_contexts.append(context)
                continue
            compact = payload.get("compact") or {}
            updated = dict(context)
            for key in (
                "call",
                "primary_pocket_overlap",
                "domain_metrics",
                "contact_metrics",
                "overlap_by_radius",
            ):
                if key in compact:
                    updated[key] = compact[key]
            scenario_contexts.append(updated)
        contexts_by_scenario[scenario] = scenario_contexts
    return contexts_by_scenario


def _build_updated_hit_rows(
    baseline: dict[str, Any], alt_result: dict[str, Any]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    scenarios = alt_result["hit_scenarios"]
    followup = alt_result["hit_followup_rows"]
    for idx, context in enumerate(baseline["hit_contexts"]):
        base_call = str(context["call"])
        is_unresolved = base_call == "UNRESOLVED_DATA"
        follow = followup.get(idx) if is_unresolved else None
        row: dict[str, Any] = {
            "pdb_id": context.get("pdb_id"),
            "primary_representative": context.get("primary_representative"),
            "primary_cluster_loses_all_members": context.get(
                "primary_cluster_loses_all_members"
            ),
            "all_flags": context.get("all_flags"),
            "query_hash": context.get("query_hash"),
            "reference_hash": context.get("reference_hash"),
            "frozen_row_index": context.get("frozen_row_index"),
            "old_prior_pdb_id": context.get("prior_pdb_id"),
            "baseline_call": base_call,
            "baseline_unresolved_reason": context.get("unresolved_reason"),
            "followup_applicable": bool(is_unresolved),
            "n_alternatives": (
                int(follow.get("n_alternatives", 0)) if follow else 0
            ),
        }
        for scenario in SCENARIOS:
            payload = scenarios[scenario].get(idx)
            alt_pdb = payload.get("alt_pdb_id") if payload else None
            call = str(payload.get("call")) if payload else base_call
            row[f"{scenario}_alt_pdb_id"] = alt_pdb
            row[f"{scenario}_call"] = call
        if follow:
            row["representative_alt_pdb_id"] = follow.get(
                "representative_alt_pdb"
            )
            row["representative_call"] = follow.get("representative_call")
            row["best_evidence_alt_pdb_id"] = follow.get(
                "best_evidence_alt_pdb"
            )
            row["best_evidence_call"] = follow.get("best_evidence_call")
            row["worst_evidence_alt_pdb_id"] = follow.get(
                "worst_evidence_alt_pdb"
            )
            row["worst_evidence_call"] = follow.get("worst_evidence_call")
            row["tolerant_best_alt_pdb_id"] = follow.get(
                "tolerant_best_alt_pdb"
            )
            row["tolerant_best_evidence_call"] = follow.get(
                "tolerant_best_evidence_call"
            )
            row["n_alt_strict_selection_success"] = follow.get(
                "n_alt_strict_selection_success"
            )
            row["n_alt_strict_resolved_calls"] = follow.get(
                "n_alt_strict_resolved_calls"
            )
            row["n_alt_tolerant_resolved_calls"] = follow.get(
                "n_alt_tolerant_resolved_calls"
            )
        else:
            for key in (
                "representative_alt_pdb_id",
                "best_evidence_alt_pdb_id",
                "worst_evidence_alt_pdb_id",
                "tolerant_best_alt_pdb_id",
            ):
                row[key] = None
            row["representative_call"] = base_call
            row["best_evidence_call"] = base_call
            row["worst_evidence_call"] = base_call
            row["tolerant_best_evidence_call"] = base_call
            row["n_alt_strict_selection_success"] = 0
            row["n_alt_strict_resolved_calls"] = 0
            row["n_alt_tolerant_resolved_calls"] = 0
        row["updated_call"] = row["representative_call"]
        row["updated_alt_pdb_id"] = row["representative_alt_pdb_id"]
        row["updated_call_changed"] = bool(row["updated_call"] != base_call)
        row["updated_resolved"] = bool(row["updated_call"] != "UNRESOLVED_DATA")
        rows.append(row)
    _ensure(len(rows) == EXPECTED_CASE_INSTANCES, "updated hit row count mismatch")
    return rows


def _updated_case_rows(
    fixture: dict[str, Any],
    baseline_cases: list[dict[str, Any]],
    scenario_cases: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    base_by_pdb = {row["pdb_id"]: row for row in baseline_cases}
    by_scenario = {
        scenario: {row["pdb_id"]: row for row in rows}
        for scenario, rows in scenario_cases.items()
    }
    output: list[dict[str, Any]] = []
    for pdb_id in sorted(fixture["review_ids"]):
        base = base_by_pdb[pdb_id]
        row: dict[str, Any] = {
            "pdb_id": pdb_id,
            "primary_representative": base["primary_representative"],
            "primary_cluster_loses_all_members": base[
                "primary_cluster_loses_all_members"
            ],
            "all_flags": base["all_flags"],
            "n_hit_instances": base["n_hit_instances"],
            "baseline_case_call": base["case_call"],
            "baseline_n_supported_hits": base["n_supported_hits"],
            "baseline_n_partial_hits": base["n_partial_hits"],
            "baseline_n_unresolved_hits": base["n_unresolved_hits"],
            "baseline_best_primary_pocket_overlap": base[
                "best_primary_pocket_overlap"
            ],
            "baseline_worst_primary_pocket_overlap": base[
                "worst_primary_pocket_overlap"
            ],
            "baseline_best_ca_rmsd_angstrom": base["best_ca_rmsd_angstrom"],
        }
        for scenario in SCENARIOS:
            case = by_scenario[scenario][pdb_id]
            row[f"{scenario}_case_call"] = case["case_call"]
            row[f"{scenario}_n_supported_hits"] = case["n_supported_hits"]
            row[f"{scenario}_n_partial_hits"] = case["n_partial_hits"]
            row[f"{scenario}_n_unresolved_hits"] = case["n_unresolved_hits"]
            row[f"{scenario}_best_primary_pocket_overlap"] = case[
                "best_primary_pocket_overlap"
            ]
        row["updated_case_call"] = row["representative_case_call"]
        row["updated_case_changed_from_baseline"] = bool(
            row["updated_case_call"] != base["case_call"]
        )
        output.append(row)
    _ensure(len(output) == EXPECTED_CASES, "updated case row count mismatch")
    return output


def _updated_cluster_rows(
    fixture: dict[str, Any],
    baseline_clusters: list[dict[str, Any]],
    scenario_clusters: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    base_by_rep = {row["primary_representative"]: row for row in baseline_clusters}
    by_scenario = {
        scenario: {row["primary_representative"]: row for row in rows}
        for scenario, rows in scenario_clusters.items()
    }
    output: list[dict[str, Any]] = []
    for rep in sorted(fixture["affected_reps"]):
        base = base_by_rep[rep]
        row: dict[str, Any] = {
            "primary_representative": rep,
            "n_primary_cluster_members": base["n_primary_cluster_members"],
            "n_review_members": base["n_review_members"],
            "primary_cluster_loses_all_members": base[
                "primary_cluster_loses_all_members"
            ],
            "review_member_pdb_ids": base["review_member_pdb_ids"],
            "baseline_n_supported_cases": base["n_supported_cases"],
            "baseline_n_indeterminate_cases": base["n_indeterminate_cases"],
            "baseline_n_unresolved_cases": base["n_unresolved_cases"],
            "baseline_n_evaluated_no_supported_cases": base[
                "n_evaluated_no_supported_cases"
            ],
            "baseline_any_supported_case": base["any_supported_case"],
            "baseline_any_indeterminate_case": base["any_indeterminate_case"],
            "baseline_any_unresolved_case": base["any_unresolved_case"],
            "baseline_all_cases_resolved_no_supported": base[
                "all_cases_resolved_no_supported"
            ],
        }
        for scenario in SCENARIOS:
            cluster = by_scenario[scenario][rep]
            row[f"{scenario}_n_supported_cases"] = cluster[
                "n_supported_cases"
            ]
            row[f"{scenario}_n_indeterminate_cases"] = cluster[
                "n_indeterminate_cases"
            ]
            row[f"{scenario}_n_unresolved_cases"] = cluster[
                "n_unresolved_cases"
            ]
            row[f"{scenario}_n_evaluated_no_supported_cases"] = cluster[
                "n_evaluated_no_supported_cases"
            ]
            row[f"{scenario}_any_supported_case"] = cluster["any_supported_case"]
            row[f"{scenario}_any_indeterminate_case"] = cluster[
                "any_indeterminate_case"
            ]
            row[f"{scenario}_any_unresolved_case"] = cluster[
                "any_unresolved_case"
            ]
            row[f"{scenario}_all_cases_resolved_no_supported"] = cluster[
                "all_cases_resolved_no_supported"
            ]
        output.append(row)
    return output


def aggregate_followup(
    pre: dict[str, Any],
    baseline: dict[str, Any],
    alt_result: dict[str, Any],
    controls_result: dict[str, Any],
    diagnostics_result: dict[str, Any],
    baseline_verification: dict[str, Any],
) -> dict[str, Any]:
    fixture = baseline["fixture"]
    baseline_cases = old.aggregate_case_rows(fixture, baseline["hit_contexts"])
    baseline_clusters = old.build_cluster_rows(fixture, baseline_cases)
    contexts_by_scenario = _scenario_contexts(baseline, alt_result)
    scenario_cases = {
        scenario: old.aggregate_case_rows(fixture, contexts)
        for scenario, contexts in contexts_by_scenario.items()
    }
    scenario_clusters = {
        scenario: old.build_cluster_rows(fixture, cases)
        for scenario, cases in scenario_cases.items()
    }
    updated_hit_rows = _build_updated_hit_rows(baseline, alt_result)
    updated_case_rows = _updated_case_rows(
        fixture, baseline_cases, scenario_cases
    )
    updated_cluster_rows = _updated_cluster_rows(
        fixture, baseline_clusters, scenario_clusters
    )

    baseline_hit_calls = [
        str(context["call"]) for context in baseline["hit_contexts"]
    ]
    baseline_case_calls = [str(row["case_call"]) for row in baseline_cases]
    baseline_cluster_supported = sum(
        1 for row in baseline_clusters if row["any_supported_case"]
    )
    baseline_cluster_resolved_no_supported = sum(
        1 for row in baseline_clusters if row["all_cases_resolved_no_supported"]
    )
    baseline_cluster_unresolved = sum(
        1 for row in baseline_clusters if row["any_unresolved_case"]
    )
    scenario_summary: dict[str, Any] = {}
    for scenario in SCENARIOS:
        contexts = contexts_by_scenario[scenario]
        cases = scenario_cases[scenario]
        clusters = scenario_clusters[scenario]
        hit_calls = [str(context["call"]) for context in contexts]
        case_calls = [str(row["case_call"]) for row in cases]
        changed_hits = [
            {
                "index": idx,
                "pdb_id": baseline["hit_contexts"][idx]["pdb_id"],
                "baseline_call": baseline_hit_calls[idx],
                "updated_call": hit_calls[idx],
            }
            for idx in range(len(hit_calls))
            if hit_calls[idx] != baseline_hit_calls[idx]
        ]
        changed_cases = [
            {
                "pdb_id": cases[idx]["pdb_id"],
                "baseline_case_call": baseline_case_calls[idx],
                "updated_case_call": case_calls[idx],
            }
            for idx in range(len(case_calls))
            if case_calls[idx] != baseline_case_calls[idx]
        ]
        baseline_unresolved_resolved_hits = sum(
            1
            for idx, base_call in enumerate(baseline_hit_calls)
            if base_call == "UNRESOLVED_DATA"
            and hit_calls[idx] != "UNRESOLVED_DATA"
        )
        baseline_unresolved_cases_resolved = sum(
            1
            for idx, base_call in enumerate(baseline_case_calls)
            if base_call == "UNRESOLVED" and case_calls[idx] != "UNRESOLVED"
        )
        scenario_summary[scenario] = {
            "hit_call_distribution": _count_distribution(
                hit_calls, list(CALLS)
            ),
            "case_call_distribution": _count_distribution(
                case_calls, list(CASE_CALLS)
            ),
            "n_baseline_unresolved_hits_now_resolved": baseline_unresolved_resolved_hits,
            "n_baseline_unresolved_cases_now_resolved": baseline_unresolved_cases_resolved,
            "n_hits_changed_from_baseline": len(changed_hits),
            "n_cases_changed_from_baseline": len(changed_cases),
            "changed_cases": changed_cases,
            "cluster_statistics": {
                "n_affected_primary_clusters": len(clusters),
                "n_clusters_any_supported": sum(
                    1 for row in clusters if row["any_supported_case"]
                ),
                "n_clusters_any_indeterminate": sum(
                    1
                    for row in clusters
                    if row["any_indeterminate_case"]
                ),
                "n_clusters_any_unresolved": sum(
                    1 for row in clusters if row["any_unresolved_case"]
                ),
                "n_clusters_all_cases_resolved_no_supported": sum(
                    1
                    for row in clusters
                    if row["all_cases_resolved_no_supported"]
                ),
                "delta_clusters_any_supported_vs_baseline": (
                    sum(1 for row in clusters if row["any_supported_case"])
                    - baseline_cluster_supported
                ),
                "delta_clusters_all_resolved_no_supported_vs_baseline": (
                    sum(
                        1
                        for row in clusters
                        if row["all_cases_resolved_no_supported"]
                    )
                    - baseline_cluster_resolved_no_supported
                ),
            },
        }

    alt_pair_rows = alt_result["alt_pair_rows"]
    ref_alt_rows = alt_result["ref_alt_rows"]
    strict_pair_calls = [str(row["strict_call"]) for row in alt_pair_rows]
    tolerant_pair_calls = [
        str(row["tolerant_call"]) for row in alt_pair_rows
    ]
    role_counts: dict[str, dict[str, Any]] = {}
    role_labels = sorted(
        {
            str(row.get("strict_selected_ligand_role"))
            for row in alt_pair_rows
            if row.get("strict_selected_ligand_role") is not None
        }
    )
    for role in role_labels:
        matching = [
            str(row["strict_call"])
            for row in alt_pair_rows
            if str(row.get("strict_selected_ligand_role")) == role
        ]
        role_counts[role] = _count_distribution(
            matching, list(CALLS)
        )
    global_followup = {
        "n_old_unresolved_hits": EXPECTED_OLD_UNRESOLVED,
        "n_old_unresolved_rows_with_alternatives": alt_result[
            "rows_with_alt"
        ],
        "n_old_unresolved_rows_without_alternatives": alt_result[
            "rows_without_alt"
        ],
        "n_alt_pdbs": len(
            {str(row["alt_pdb_id"]) for row in alt_result["alt_pair_rows"]}
        ),
        "n_alt_pdbs_hashed": alt_result["alt_hashes_verified"],
        "n_ref_alt_pairs": len(ref_alt_rows),
        "n_hit_alt_pairs": len(alt_pair_rows),
        "n_parse_failures": len(alt_result["parse_failures"]),
        "strict_selection_success_pairs": alt_result[
            "strict_selection_success_pairs"
        ],
        "tolerant_selection_success_pairs": alt_result[
            "tolerant_selection_success_pairs"
        ],
        "tolerant_only_ref_alt_pairs": alt_result[
            "tolerant_only_ref_alt_pairs"
        ],
        "secondary_pairs_evaluated": alt_result[
            "secondary_pairs_evaluated"
        ],
        "secondary_call_changes": alt_result["secondary_call_changes"],
        "strict_pair_call_distribution": _count_distribution(
            strict_pair_calls, list(CALLS)
        ),
        "tolerant_pair_call_distribution": _count_distribution(
            tolerant_pair_calls, list(CALLS)
        ),
        "strict_pair_call_distribution_by_selected_ligand_role": role_counts,
        "n_alt_ref_pairs_strict_selection_ok": sum(
            1 for row in ref_alt_rows if row["strict_selection_ok"]
        ),
        "n_alt_ref_pairs_tolerant_selection_ok": sum(
            1 for row in ref_alt_rows if row["tolerant_selection_ok"]
        ),
        "n_alt_ref_pairs_tolerant_only_mapping": sum(
            1 for row in ref_alt_rows if row["tolerant_only_mapping"]
        ),
        "n_alt_pdbs_with_strict_selection_success": len(
            {
                row["alt_pdb_id"]
                for row in alt_pair_rows
                if row["strict_selection_ok"]
            }
        ),
        "n_alt_pdbs_with_tolerant_selection_success": len(
            {
                row["alt_pdb_id"]
                for row in alt_pair_rows
                if row["tolerant_selection_ok"]
            }
        ),
    }

    baseline_controls = baseline_verification
    old_control_pair_count = int(
        baseline_controls["old_control_pair_count"]
    )
    old_control_n_gate_pass = int(
        baseline_controls["old_control_n_gate_pass"]
    )
    new_n_pass = int(controls_result["n_gate_pass"])
    new_pair_count = int(controls_result["control_pair_count"])
    combined_successes = old_control_n_gate_pass + new_n_pass
    combined_trials = old_control_pair_count + new_pair_count
    controls_summary = {
        "new_panel": {
            "pre_registered_gate_pass": bool(
                controls_result["panel_gate_pass"]
            ),
            "n_gate_pass": new_n_pass,
            "n_pairs": new_pair_count,
            "by_group": controls_result["by_group"],
            "failures": controls_result["failures"],
            "overall_interval_95": old.clopper_pearson_interval(
                new_n_pass, new_pair_count
            ),
            "disjointness": controls_result[
                "pre_registered_control_pdbs_disjointness"
            ],
        },
        "old_panel_preserved": {
            "gate_pass": bool(baseline_controls["old_control_panel_gate_pass"]),
            "n_gate_pass": old_control_n_gate_pass,
            "n_pairs": old_control_pair_count,
            "overall_interval_95": old.clopper_pearson_interval(
                old_control_n_gate_pass, old_control_pair_count
            ),
            "failures": baseline_verification.get(
                "old_control_failures", []
            ),
        },
        "combined_descriptive_only": {
            "n_gate_pass": combined_successes,
            "n_pairs": combined_trials,
            "overall_interval_95": old.clopper_pearson_interval(
                combined_successes, combined_trials
            ),
            "note": "descriptive only; the pre-registered follow-up gate is the new 9-pair panel alone, and old 13-pair panel remains failed",
        },
    }

    diagnostics = diagnostics_result["diagnostics"]
    diagnostics_summary = {}
    for pair_id in ("P_02", "P_03"):
        entry = diagnostics[pair_id]
        diagnostics_summary[pair_id] = {
            "query_pdb": entry.get("query_pdb"),
            "reference_pdb": entry.get("reference_pdb"),
            "baseline_reproduction": entry.get("baseline_reproduction"),
            "old_expected_call": entry.get("old_expected_call"),
            "old_observed_call": entry.get("old_observed_call"),
            "diagnostic_conclusion": entry.get("diagnostic_conclusion"),
            "n_pair_results": len(entry.get("pair_results", [])),
            "n_boundary_grid": entry.get("n_boundary_grid"),
            "n_grid_calls_supported": entry.get(
                "n_grid_calls_supported"
            ),
        }

    baseline_summary = {
        "hit_call_distribution": _count_distribution(
            baseline_hit_calls, list(CALLS)
        ),
        "case_call_distribution": _count_distribution(
            baseline_case_calls, list(CASE_CALLS)
        ),
        "n_affected_primary_clusters": len(baseline_clusters),
        "n_clusters_any_supported": baseline_cluster_supported,
        "n_clusters_any_unresolved": baseline_cluster_unresolved,
        "n_clusters_all_cases_resolved_no_supported": baseline_cluster_resolved_no_supported,
        "n_clusters_losing_all_members": int(
            sum(
                1
                for row in baseline_clusters
                if int(row["primary_cluster_loses_all_members"])
            )
        ),
    }
    return {
        "baseline_cases": baseline_cases,
        "baseline_clusters": baseline_clusters,
        "scenario_contexts": contexts_by_scenario,
        "scenario_cases": scenario_cases,
        "scenario_clusters": scenario_clusters,
        "updated_hit_rows": updated_hit_rows,
        "updated_case_rows": updated_case_rows,
        "updated_cluster_rows": updated_cluster_rows,
        "baseline_summary": baseline_summary,
        "scenario_summary": scenario_summary,
        "global_followup": global_followup,
        "controls_summary": controls_summary,
        "diagnostics_summary": diagnostics_summary,
        "scenario_cluster_summary": {
            scenario: _count_distribution(
                [
                    "supported"
                    if row["any_supported_case"]
                    else (
                        "unresolved"
                        if row["any_unresolved_case"]
                        else (
                            "indeterminate"
                            if row["any_indeterminate_case"]
                            else "resolved_no_supported"
                        )
                    )
                    for row in scenario_clusters[scenario]
                ],
                [
                    "supported",
                    "indeterminate",
                    "unresolved",
                    "resolved_no_supported",
                ],
            )
            for scenario in SCENARIOS
        },
        "new_control_rows": controls_result["rows"],
        "ligand_position_rows": controls_result["ligand_positions"],
        "diagnostic_rows": diagnostics_result["rows"],
        "diagnostic_payload": diagnostics_result["diagnostics"],
    }


# ---------------------------------------------------------------------------
# Evidence writing and report
# ---------------------------------------------------------------------------


def _ensure_fields(
    label: str, fields: list[str], rows: list[dict[str, Any]]
) -> None:
    required = set(fields)
    for row in rows:
        missing = required - set(row)
        _ensure(
            not missing,
            f"{label} missing fields: {sorted(missing)[:10]}",
        )


def _tsv_safe_rows(
    rows: list[dict[str, Any]], fields: list[str]
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for row in rows:
        clean: dict[str, Any] = {}
        for field in fields:
            value = row.get(field)
            if isinstance(value, (dict, list, tuple)):
                value = json.dumps(value, ensure_ascii=False, sort_keys=True)
            clean[field] = value
        output.append(clean)
    return output


def _write_tsv(
    filename: str, rows: list[dict[str, Any]], fields: list[str]
) -> Path:
    _ensure_fields(filename, fields, rows)
    path = EVIDENCE_DIR / filename
    old.write_tsv(path, _tsv_safe_rows(rows, fields), fields)
    return path


def _pct(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "NA"
    return f"{100.0 * numerator / denominator:.1f}%"


def _format_call_counts(raw_counts: dict[str, Any]) -> str:
    parts = []
    for call in CALLS:
        value = int(raw_counts.get(call, 0))
        if value:
            parts.append(f"{call}={value}")
    for call, value in raw_counts.items():
        if call not in CALLS and int(value):
            parts.append(f"{call}={int(value)}")
    return ", ".join(parts) if parts else "없음"


def build_report(evidence: dict[str, Any], pre: dict[str, Any]) -> str:
    base = evidence["baseline_reproduction"]
    alt = evidence["alternative_evaluation"]
    controls = evidence["new_controls"]
    diag = evidence["p02_p03_diagnostics"]
    updated = evidence["updated_results"]
    fs = pre["followup_scope"]
    g = alt["global"]
    new = controls["new_panel"]
    old = controls["old_panel_preserved"]
    combined = controls["combined_descriptive_only"]
    rep = updated["scenarios"]["representative"]
    base_case_counts = updated["baseline"]["case_call_distribution"][
        "raw_counts"
    ]
    rep_case_counts = rep["case_call_distribution"]["raw_counts"]
    base_hit_counts = updated["baseline"]["hit_call_distribution"]["raw_counts"]

    lines: list[str] = []
    lines.append(
        "# Stage 2.5.1 W2 후속 감사 보고서 — 대체 prior 전체 평가, "
        "신규 대조군, P_02/P_03 진단"
    )
    lines.append("")
    lines.append(
        "상태: 사전등록 `pre_registration.json`의 SHA-256 "
        f"`{PRE_REG_SHA}`를 검증한 뒤 실행하였다. 기존 Stage 2.5 W2 "
        "97건/431인스턴스 및 기존 13쌍 대조군 결과는 **변경하지 않았고** "
        "원본 바이트 SHA-256도 재현·검증하였다."
    )
    lines.append("")
    lines.append("## 1. 한 줄 결론")
    lines.append(
        f"- 기존 미해결 210개 hit 인스턴스 중 191개에 대체 prior PDB가 "
        f"있었고(대체 PDB {g['n_alt_pdbs']}개, ref×alt {g['n_ref_alt_pairs']}쌍, "
        f"hit×alt {g['n_hit_alt_pairs']}쌍), 전수를 엄격 규칙으로 평가하되 "
        f"표현형 대표 시나리오에서 {rep['n_baseline_unresolved_hits_now_resolved']}"
        f"/{fs['input_old_unresolved_rows']} hit가 UNRESOLVED를 벗어났다."
    )
    lines.append(
        f"- 대표 시나리오 기준 case 호출: "
        f"SUPPORTED_OVERLAP={rep_case_counts.get('SUPPORTED_OVERLAP', 0)}, "
        f"INDETERMINATE_OVERLAP={rep_case_counts.get('INDETERMINATE_OVERLAP', 0)}, "
        f"UNRESOLVED={rep_case_counts.get('UNRESOLVED', 0)}, "
        f"EVALUATED_NO_SUPPORTED_OVERLAP="
        f"{rep_case_counts.get('EVALUATED_NO_SUPPORTED_OVERLAP', 0)}, "
        f"NONCONTACT_CHAIN_ONLY={rep_case_counts.get('NONCONTACT_CHAIN_ONLY', 0)} "
        f"(baseline: SUPPORTED={base_case_counts.get('SUPPORTED_OVERLAP', 0)}, "
        f"INDETERMINATE={base_case_counts.get('INDETERMINATE_OVERLAP', 0)}, "
        f"UNRESOLVED={base_case_counts.get('UNRESOLVED', 0)}, "
        f"EVALUATED_NO_SUPPORTED={base_case_counts.get('EVALUATED_NO_SUPPORTED_OVERLAP', 0)})."
    )
    lines.append(
        f"- 사전등록 신규 대조군 게이트: **{'PASS' if new['pre_registered_gate_pass'] else 'FAIL'}** "
        f"({new['n_gate_pass']}/{new['n_pairs']}쌍 통과; 95% CP "
        f"[{new['overall_interval_95']['lower_95']:.4f}, "
        f"{new['overall_interval_95']['upper_95']:.4f}]). "
        f"기존 13쌍은 {old['n_gate_pass']}/{old['n_pairs']}로 종전과 동일하게 "
        f"{'PASS' if old['gate_pass'] else 'FAIL'} 상태를 보존했다. "
        f"합산 {combined['n_gate_pass']}/{combined['n_pairs']}는 설명용이며 "
        "사전등록 게이트를 대체하지 않는다."
    )
    for failure in new["failures"]:
        lines.append(
            f"- 신규 대조군 실패: `{failure['pair_id']}` "
            f"({failure['group']}): 관측 `{failure['observed_call']}`, "
            f"기대 `{failure['expected_primary_call']}`."
        )
    lines.append(
        "- P_02/P_03는 기존 수치를 정확히 재현했으며, 두 경우 모두 "
        "리간드 선택/역할 차이 또는 경계 조건에 대한 진단만 수행하고 "
        "기존 호출을 재분류하지 않았다."
    )
    lines.append("")
    lines.append("## 2. 기준선 보존 및 재현")
    lines.append(
        "- 기존 `pocket_hits.tsv`, `pocket_cases.tsv`, `pocket_clusters.tsv`, "
        "`pocket_controls.tsv` 전체 행이 정확히 재현되었다: "
        f"`{base['comparisons']['pocket_hits_tsv_exact']}`, "
        f"`{base['comparisons']['pocket_cases_tsv_exact']}`, "
        f"`{base['comparisons']['pocket_clusters_tsv_exact']}`, "
        f"`{base['comparisons']['pocket_controls_tsv_exact']}`."
    )
    lines.append(
        f"- 기준선 hit 인스턴스 {EXPECTED_CASE_INSTANCES}개, case "
        f"{EXPECTED_CASES}개, 영향 primary cluster "
        f"{base['affected_primary_clusters']}개(전체 소실 "
        f"{base['losing_all_members_primary_clusters']}개), 기존 대조군 "
        f"{base['old_control_n_gate_pass']}/{base['old_control_pair_count']} 통과."
    )
    lines.append(
        f"- 기준선 hit 호출 분포: {_format_call_counts(base_hit_counts)}; "
        f"case 호출 분포: {_format_call_counts(base_case_counts)}."
    )
    lines.append("")
    lines.append("## 3. 대체 prior 전체 평가 (엄격 규칙)")
    lines.append(
        f"- 범위: old unresolved {fs['input_old_unresolved_rows']}hit "
        f"(chain 사유 {fs['unresolved_reasons'].get('prior_selection_failed:no_prior_chain_matches_reference_full_sequence', 0)}, "
        f"ligand 사유 {fs['unresolved_reasons'].get('prior_selection_failed:no_eligible_prior_ligand_in_structure', 0)}); "
        f"대체 PDB가 있는 row {g['n_old_unresolved_rows_with_alternatives']}, "
        f"없는 row {g['n_old_unresolved_rows_without_alternatives']}; "
        f"대체 PDB {g['n_alt_pdbs']}개, ref-alt {g['n_ref_alt_pairs']}쌍, "
        f"hit-alt {g['n_hit_alt_pairs']}쌍. 구조 파싱/해시 실패는 "
        f"{g['n_parse_failures']}건이다."
    )
    lines.append(
        f"- 엄격 체인 매핑+리간드 선택 성공 쌍 "
        f"{g['strict_selection_success_pairs']}/{g['n_hit_alt_pairs']}; "
        f"tolerant 매핑 선택 성공 {g['tolerant_selection_success_pairs']}; "
        f"tolerant-only ref-alt 쌍 {g['tolerant_only_ref_alt_pairs']}."
    )
    lines.append(
        f"- 대체 쌍의 엄격 호출 분포: "
        f"{_format_call_counts(g['strict_pair_call_distribution']['raw_counts'])}."
    )
    lines.append(
        f"- 대체 쌍의 tolerant 호출 분포(민감도 전용): "
        f"{_format_call_counts(g['tolerant_pair_call_distribution']['raw_counts'])}."
    )
    lines.append(
        f"- 보조 리간드 민감도: {g['secondary_pairs_evaluated']}쌍 평가, "
        f"호출 변경 {g['secondary_call_changes']}건."
    )
    for scenario, title in (
        ("representative", "대표(selection-success lexicographic first)"),
        ("best_evidence", "최선 증거(민감도)"),
        ("worst_evidence", "최악 증거(민감도)"),
        ("tolerant_best_evidence", "tolerant 최선 증거(민감도)"),
    ):
        entry = updated["scenarios"][scenario]
        raw = entry["hit_call_distribution"]["raw_counts"]
        case_raw = entry["case_call_distribution"]["raw_counts"]
        lines.append(
            f"- {title}: 기존 UNRESOLVED 중 해소 hit "
            f"{entry['n_baseline_unresolved_hits_now_resolved']}/"
            f"{fs['input_old_unresolved_rows']}, 해소 case "
            f"{entry['n_baseline_unresolved_cases_now_resolved']}/"
            f"{base_case_counts.get('UNRESOLVED', 0)}; hit 분포 "
            f"{_format_call_counts(raw)}; case 분포 "
            f"{_format_call_counts(case_raw)}."
        )
    lines.append(
        "- 기준선 대비 case 호출 변화(대표 시나리오): "
        f"{rep['n_cases_changed_from_baseline']}건 "
        f"({', '.join(item['pdb_id'] for item in rep['changed_cases']) or '없음'})."
    )
    lines.append(
        "- 클러스터 영향(대표 시나리오): 영향 primary cluster "
        f"{rep['cluster_statistics']['n_affected_primary_clusters']}개 중 "
        f"SUPPORTED 포함 {rep['cluster_statistics']['n_clusters_any_supported']}개, "
        f"UNRESOLVED 포함 {rep['cluster_statistics']['n_clusters_any_unresolved']}개, "
        f"resolved-no-supported {rep['cluster_statistics']['n_clusters_all_cases_resolved_no_supported']}개 "
        f"(기준선 SUPPORTED 포함 {updated['baseline']['n_clusters_any_supported']}개)."
    )
    lines.append(
        "- 리간드 역할별 엄격 호출 분포는 `followup_summary.json`의 "
        "`strict_pair_call_distribution_by_selected_ligand_role`에 기록했다."
    )
    lines.append("")
    lines.append("## 4. 신규 독립 대조군 (사전등록)")
    lines.append(
        f"- 신규 {new['n_pairs']}쌍(양성 5, 비상동 음성 2, 도메인 일치 "
        f"포켓 불일치 음성 2), 통과 {new['n_gate_pass']}/{new['n_pairs']}."
    )
    for group, info in new["by_group"].items():
        ci = info["gate_pass_interval"]
        lines.append(
            f"  - {group}: {info['successes']}/{info['n']} "
            f"(95% CP [{ci['lower_95']:.4f}, {ci['upper_95']:.4f}], "
            f"호출 {_format_call_counts(info['call_counts'])})."
        )
    lines.append(
        f"- 기존 13쌍 보존: {old['n_gate_pass']}/{old['n_pairs']} "
        f"({old['overall_interval_95']['lower_95']:.4f}–"
        f"{old['overall_interval_95']['upper_95']:.4f}); "
        f"합산 설명용 {combined['n_gate_pass']}/{combined['n_pairs']}."
    )
    for failure in old.get("failures", []):
        lines.append(
            f"- 기존 대조군 실패 보존: `{failure['pair_id']}` "
            f"({failure['group']}): 관측 `{failure['observed_call']}`, "
            f"기대 `{failure['expected_primary_call']}`."
        )
    lines.append(
        "- 모든 대조군 리간드 위치/역할은 `control_ligand_positions.tsv`에 "
        "기록했고, 결합·비결합 행은 `new_control_results.tsv`에 있다."
    )
    lines.append("")
    lines.append("## 5. P_02 / P_03 진단")
    for pair_id in ("P_02", "P_03"):
        entry = diag[pair_id]
        lines.append(
            f"- {pair_id} ({entry['query_pdb']} vs {entry['reference_pdb']}): "
            f"기존 지표 재현 `{entry['baseline_reproduction']['metrics_match']}`, "
            f"기존 관측 호출 `{entry['old_observed_call']}`. "
            f"전체 리간드 조합 {entry['n_pair_results']}건과 경계 격자 "
            f"{entry['n_boundary_grid']}건(구조적 지지 {entry['n_grid_calls_supported']}건)을 "
            "`p02_p03_diagnostics.tsv`/`.json`에 기록했다."
        )
    lines.append(
        "- 두 진단은 **재분류가 아니라 원인 설명**이며, 기존 대조군 호출과 "
        "97건 결과는 바꾸지 않는다."
    )
    lines.append("")
    lines.append("## 6. 한계와 주장 경계")
    lines.append(
        "- 대체 prior 평가는 사전등록된 매핑 계획의 2,179개 대체 PDB ID에 "
        "대한 전수 평가이지, 전체 prior 단백질 우주나 모든 대체 결합 방식에 "
        "대한 증명이 아니다."
    )
    lines.append(
        "- 리간드가 없는 구조, 체인·리간드 매핑 실패, 좌표 부재는 "
        "UNRESOLVED/UNKNOWN으로 남기며 서열 대체나 추정 좌표로 채우지 않는다."
    )
    lines.append(
        "- 신규 대조군은 9쌍의 작은 사전등록 패널이며 95% Clopper–Pearson "
        "구간만 제시한다. 게이트 실패는 재조정 없이 그대로 보고한다."
    )
    lines.append(
        "- 이 후속 감사는 non-sealing 상태를 변경하지 않는다: "
        "`locked_v1/` 부재, `vault_sealed=false`, "
        "`STAGE2_TRAINING_AUTHORIZED=false`, `G4/G6=BLOCKED`, "
        "모든 claim flag false."
    )
    lines.append("")
    lines.append("## 7. 재현 명령 및 산출물")
    lines.append(
        "- 실행: `python3 benchmarks/docking_search_v2/"
        "step11_stage2_5_1_w2_followup.py`"
    )
    lines.append(
        "- 사전등록: `benchmarks/docking_search_v2/evidence/"
        "step11_stage2_5_1/w2/pre_registration.json` "
        f"(SHA-256 `{PRE_REG_SHA}`)"
    )
    lines.append(
        "- 산출물: `followup_summary.json`, `alternative_hit_results.tsv`, "
        "`alternative_reference_alt_results.tsv`, `updated_hit_calls.tsv`, "
        "`updated_case_results.tsv`, `updated_cluster_results.tsv`, "
        "`new_control_results.tsv`, `control_ligand_positions.tsv`, "
        "`p02_p03_diagnostics.tsv`, `p02_p03_diagnostics.json`, `REPORT.ko.md`."
    )
    lines.append(
        "- 중앙 인계 호환을 위해 사전등록 산출물 `followup_summary.json`과 "
        "바이트가 동일한 보충 별칭 `pocket_audit_summary.json`을 추가로 "
        "저장했다(사전등록 규칙 변경 없음)."
    )
    lines.append("")
    return "\n".join(lines)


def write_all_outputs(
    pre: dict[str, Any],
    baseline: dict[str, Any],
    baseline_verification: dict[str, Any],
    alt_result: dict[str, Any],
    controls_result: dict[str, Any],
    diagnostics_result: dict[str, Any],
    agg: dict[str, Any],
) -> dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    _ensure(
        old.sha256_file(PRE_REG_PATH) == PRE_REG_SHA,
        "pre-registration hash changed before writing outputs",
    )

    _ensure_fields(
        "alternative_hit_results.tsv",
        ALT_PAIR_FIELDS,
        alt_result["alt_pair_rows"],
    )
    _ensure_fields(
        "alternative_reference_alt_results.tsv",
        REF_ALT_FIELDS,
        alt_result["ref_alt_rows"],
    )
    _ensure_fields(
        "new_control_results.tsv",
        CONTROL_ROW_FIELDS,
        controls_result["rows"],
    )
    _ensure_fields(
        "control_ligand_positions.tsv",
        LIGAND_POSITION_FIELDS,
        controls_result["ligand_positions"],
    )
    _ensure_fields(
        "p02_p03_diagnostics.tsv",
        DIAGNOSTIC_FIELDS,
        diagnostics_result["rows"],
    )

    updated_hit_fields = list(agg["updated_hit_rows"][0].keys())
    updated_case_fields = list(agg["updated_case_rows"][0].keys())
    updated_cluster_fields = list(agg["updated_cluster_rows"][0].keys())
    written = [
        _write_tsv(
            "alternative_hit_results.tsv",
            alt_result["alt_pair_rows"],
            ALT_PAIR_FIELDS,
        ),
        _write_tsv(
            "alternative_reference_alt_results.tsv",
            alt_result["ref_alt_rows"],
            REF_ALT_FIELDS,
        ),
        _write_tsv(
            "updated_hit_calls.tsv",
            agg["updated_hit_rows"],
            updated_hit_fields,
        ),
        _write_tsv(
            "updated_case_results.tsv",
            agg["updated_case_rows"],
            updated_case_fields,
        ),
        _write_tsv(
            "updated_cluster_results.tsv",
            agg["updated_cluster_rows"],
            updated_cluster_fields,
        ),
        _write_tsv(
            "new_control_results.tsv",
            controls_result["rows"],
            CONTROL_ROW_FIELDS,
        ),
        _write_tsv(
            "control_ligand_positions.tsv",
            controls_result["ligand_positions"],
            LIGAND_POSITION_FIELDS,
        ),
        _write_tsv(
            "p02_p03_diagnostics.tsv",
            diagnostics_result["rows"],
            DIAGNOSTIC_FIELDS,
        ),
    ]
    diagnostics_path = EVIDENCE_DIR / "p02_p03_diagnostics.json"
    old.write_json(
        diagnostics_path,
        {
            "schema_id": "betelgeuze.step11_stage2_5_1_w2_p02_p03_diagnostics/1.0.0",
            "pre_registration_sha256": PRE_REG_SHA,
            "diagnostics": agg["diagnostic_payload"],
        },
    )
    written.append(diagnostics_path)

    summary_payload: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "pre_registration": {
            "path": str(PRE_REG_PATH.relative_to(ROOT)),
            "sha256": PRE_REG_SHA,
        },
        "non_sealing_guard": non_sealing_guard(),
        "baseline_reproduction": baseline_verification,
        "alternative_evaluation": {
            "followup_scope": {
                "input_old_unresolved_rows": pre["followup_scope"][
                    "input_old_unresolved_rows"
                ],
                "unresolved_reasons": pre["followup_scope"][
                    "unresolved_reasons"
                ],
                "unique_reference_hashes_in_unresolved_rows": pre[
                    "followup_scope"
                ]["unique_reference_hashes_in_unresolved_rows"],
                "unique_query_reference_hash_pairs_in_unresolved_rows": pre[
                    "followup_scope"
                ]["unique_query_reference_hash_pairs_in_unresolved_rows"],
                "n_resolved_rows_with_alternatives": agg[
                    "global_followup"
                ]["n_old_unresolved_rows_with_alternatives"],
                "n_resolved_rows_without_alternatives": agg[
                    "global_followup"
                ]["n_old_unresolved_rows_without_alternatives"],
                "n_alt_pdbs": agg["global_followup"]["n_alt_pdbs"],
                "n_ref_alt_pairs": agg["global_followup"][
                    "n_ref_alt_pairs"
                ],
                "n_hit_alt_pairs": agg["global_followup"]["n_hit_alt_pairs"],
            },
            "global": agg["global_followup"],
        },
        "updated_results": {
            "baseline": agg["baseline_summary"],
            "scenarios": agg["scenario_summary"],
            "scenario_cluster_summary": agg["scenario_cluster_summary"],
        },
        "new_controls": agg["controls_summary"],
        "p02_p03_diagnostics": agg["diagnostics_summary"],
        "claim_labels": {
            "baseline_preservation": "exact_reproduction_verified",
            "alternative_prior_evaluation": (
                "exhaustive_over_2179_mapped_alternatives_only"
            ),
            "new_control_gate": (
                "passed"
                if controls_result["panel_gate_pass"]
                else "failed_reported"
            ),
            "old_control_gate": "failed_preserved_unchanged",
            "p02_p03": "diagnostic_only_no_reclassification",
            "sealing_training_inference_docking": "forbidden_unchanged",
        },
        "limitations": [
            "Alternative evaluation covers exactly the 2179 pre-registered mapped alternative PDB IDs (3529 ref-alt and 7233 hit-alt pairs); it is not a general prior-universe or alternate-binding-mode proof.",
            "Missing/unparseable structures, chain/ligand mapping failures, and absent coordinates remain UNRESOLVED/UNKNOWN; no sequence or coordinate substitution was performed.",
            "The new control panel is small (9 pairs); reported intervals are two-sided 95% Clopper-Pearson exact intervals, not population FDR control.",
            "Tolerant chain mapping and best/worst-evidence summaries are sensitivity-only and never replace the pre-registered strict representative evaluation.",
            "This follow-up preserves the non-sealing guard and does not authorize training, inference, docking, vault access, or claim updates.",
        ],
        "reproducibility": {
            "command": (
                "python3 benchmarks/docking_search_v2/"
                "step11_stage2_5_1_w2_followup.py"
            ),
            "protocol_sha256": PROTOCOL_SHA,
            "pre_registration_sha256": PRE_REG_SHA,
            "large_cache": str(CACHE_ROOT),
            "source_caches": {
                "alt_cif_dir": str(ALT_CIF_DIR),
                "control_cif_dir": str(CONTROL_CIF_DIR),
                "old_cache_root": str(OLD_CACHE_ROOT),
            },
        },
        "handoff_alias": {
            "filename": "pocket_audit_summary.json",
            "note": (
                "Supplementary identical copy of followup_summary.json for "
                "central handoff; the pre-registered planned file remains "
                "followup_summary.json and no pre-registered rule changed."
            ),
        },
    }
    report_text = build_report(summary_payload, pre)
    report_path = EVIDENCE_DIR / "REPORT.ko.md"
    report_path.write_text(report_text, encoding="utf-8")
    written.append(report_path)

    output_hashes = {
        "pre_registration.json": old.sha256_file(PRE_REG_PATH),
    }
    for path in written:
        output_hashes[path.name] = old.sha256_file(path)
    summary_payload["output_hashes"] = output_hashes
    summary_payload["output_files"] = list(PLANNED_OUTPUT_FILES)
    summary_path = EVIDENCE_DIR / "followup_summary.json"
    old.write_json(summary_path, summary_payload)
    old.write_json(EVIDENCE_DIR / "pocket_audit_summary.json", summary_payload)
    return summary_payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Stage 2.5.1 W2 follow-up: exhaustive alternative prior "
            "evaluation, new controls, and P_02/P_03 diagnostics."
        )
    )
    parser.parse_args(argv)
    non_sealing_guard()
    pre = verify_pre_registration()
    initialize_role_lexicon(pre)
    old_pre = old.verify_pre_registration()
    start = time.time()
    print("[followup] baseline replay", file=sys.stderr, flush=True)
    baseline = replay_baseline(old_pre, CACHE_ROOT / "runtime")
    baseline_verification = verify_baseline_reproduction(pre, baseline)
    print(
        f"[followup] baseline verified ({time.time() - start:.1f}s)",
        file=sys.stderr,
        flush=True,
    )
    alt_result = evaluate_alternatives(pre, baseline)
    print(
        f"[followup] alternatives done ({time.time() - start:.1f}s)",
        file=sys.stderr,
        flush=True,
    )
    controls_result = evaluate_new_controls(pre, CACHE_ROOT / "runtime")
    print(
        f"[followup] new controls done ({time.time() - start:.1f}s)",
        file=sys.stderr,
        flush=True,
    )
    diagnostics_result = evaluate_p02_p03_diagnostics(
        pre, baseline["controls"]
    )
    agg = aggregate_followup(
        pre,
        baseline,
        alt_result,
        controls_result,
        diagnostics_result,
        baseline_verification,
    )
    summary_payload = write_all_outputs(
        pre,
        baseline,
        baseline_verification,
        alt_result,
        controls_result,
        diagnostics_result,
        agg,
    )
    print(
        f"[followup] wrote outputs ({time.time() - start:.1f}s); "
        f"new controls {controls_result['n_gate_pass']}/"
        f"{controls_result['control_pair_count']}, "
        f"representative resolved hits="
        f"{agg['scenario_summary']['representative']['n_baseline_unresolved_hits_now_resolved']}, "
        f"summary keys={len(summary_payload)}",
        file=sys.stderr,
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
