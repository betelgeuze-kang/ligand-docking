"""Step 11 Stage 2.0 W3 P4 corpus residual-leakage audit + Protocol v2 tests.

Synthetic unit tests run everywhere (including CI without local caches).
Local-cache integration tests call ``pytest.skip`` when frozen local inputs
are absent, as required for GitHub Actions CI portability.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import types

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = (
    ROOT / "benchmarks/docking_search_v2/step11_stage2_p4_corpus_audit.py"
)
EVIDENCE_JSON = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_w3_p4_corpus_audit.json"
)
EVIDENCE_MD = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_w3_p4_corpus_audit.md"
)
PROTOCOL_V1 = ROOT / "docs/protocols/SEALED_R5_PREREGISTRATION.md"
PROTOCOL_V2 = (
    ROOT / "docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md"
)
V1_SHA256 = (
    "6743f3d296c278595f142af58793e60c5a512bbcb63d0c1ca84dfc7e2f95b195"
)
V1_BYTES = 8275
MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
CLAIM_KEYS = {
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
}


def _load_module():
    pkg_dir = ROOT / "benchmarks/docking_search_v2"
    if str(pkg_dir) not in sys.path:
        sys.path.insert(0, str(pkg_dir))
    spec = importlib.util.spec_from_file_location(
        "step11_stage2_w3_p4_audit_test", MODULE_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _hex_bits(indices: list[int]) -> str:
    bits = np.zeros(2048, dtype=np.uint8)
    for idx in indices:
        bits[idx] = 1
    return bytes(np.packbits(bits)).hex()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Zero-Torch import and constants
# ---------------------------------------------------------------------------


def test_zero_torch_import_and_constants():
    before = sys.modules.get("torch", "__absent__")
    sys.modules["torch"] = None
    try:
        module = _load_module()
        assert module.SCHEMA_ID == (
            "betelgeuze.step11_stage2_w3_p4_corpus_audit/1.0.0"
        )
        assert module.STAGE == (
            "STEP11_STAGE2_P4_CORPUS_RESIDUAL_LEAKAGE_AUDIT"
        )
        assert module.BASE_COMMIT == (
            "c4e2d263c9d88db1d0509fb85e7424ba37f46f72"
        )
        assert module.BRANCH == (
            "feat/step11-s2-w3-p4-corpus-audit-and-doc"
        )
        assert module.VERSION == "v0.13.0-beta"
        assert module.MAX_MMSEQS_THREADS == 2
        assert module.STAGE2_TRAINING_AUTHORIZED is False
        assert module.G4_STATUS == "BLOCKED"
        assert module.G6_STATUS == "BLOCKED"
        assert module.CLAIM_FLAGS == {
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "scientific_validity_green": False,
            "product_qualified": False,
        }
        assert sys.modules.get("torch") is None
        status = module.torch_import_status()
        assert status["torch_imported"] is False
        assert status["zero_torch_runtime"] is True
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "import torch" not in source
        assert "torch." not in source
    finally:
        if before == "__absent__":
            sys.modules.pop("torch", None)
        else:
            sys.modules["torch"] = before


# ---------------------------------------------------------------------------
# RDKit ligand descriptor / ECFP4 / InChIKey / scaffold synthetic tests
# ---------------------------------------------------------------------------


def test_ligand_descriptor_encoding_and_unknown_handling():
    module = _load_module()
    phenol = module.canonical_ligand_record("c1ccccc1O")
    assert phenol["status"] == "OK"
    assert phenol["canonical_smiles"] == "Oc1ccccc1"
    assert phenol["inchikey"] == "ISWSIDIOOBJBQZ-UHFFFAOYSA-N"
    assert phenol["murcko_scaffold"] == "c1ccccc1"
    assert len(phenol["morgan_ecfp4_hex"]) == 512
    bits = module.fp_bits_from_hex(phenol["morgan_ecfp4_hex"])
    assert bits.shape == (2048,)
    assert int(bits.sum()) == phenol["morgan_ecfp4_bit_count"]

    # Compare our bit encoding Tanimoto against RDKit Bulk Tanimoto.
    from rdkit import Chem, DataStructs
    from rdkit.Chem import rdFingerprintGenerator

    gen = rdFingerprintGenerator.GetMorganGenerator(
        radius=2, fpSize=2048
    )
    mol_a = Chem.MolFromSmiles("c1ccccc1O")
    mol_b = Chem.MolFromSmiles("Nc1ccccc1")
    rdkit_tan = DataStructs.TanimotoSimilarity(
        gen.GetFingerprint(mol_a), gen.GetFingerprint(mol_b)
    )
    a_bits = module.fp_bits_from_hex(phenol["morgan_ecfp4_hex"])
    aniline = module.canonical_ligand_record("Nc1ccccc1")
    b_bits = module.fp_bits_from_hex(aniline["morgan_ecfp4_hex"])
    inter = float((a_bits * b_bits).sum())
    union = float(a_bits.sum() + b_bits.sum() - inter)
    assert abs(inter / union - rdkit_tan) < 1e-12

    # Acyclic Murcko scaffold is empty string, not None.
    ethanol = module.canonical_ligand_record("CCO")
    assert ethanol["status"] == "OK"
    assert ethanol["murcko_scaffold"] == ""
    assert aniline["murcko_scaffold"] == "c1ccccc1"

    # Unknown cases retained explicitly, never dropped or crashed.
    for bad in (None, "", "   ", "not_a_valid_smiles[[[", 42):
        rec = module.canonical_ligand_record(bad)
        assert rec["status"] == "UNKNOWN"
        assert rec["canonical_smiles"] is None
        assert rec["morgan_ecfp4_hex"] is None
        assert rec["error"]

    cov = module.ligand_coverage_stats(
        [phenol, ethanol, module.canonical_ligand_record(None)]
    )
    assert cov["complex_count"] == 3
    assert cov["status_ok"] == 2
    assert cov["unknown_count"] == 1
    assert cov["murcko_nonempty_scaffold_count"] == 1
    assert cov["murcko_empty_acyclic_scaffold_count"] == 1


def test_ligand_overlap_detection_ecfp4_inchikey_scaffold_synthetic():
    module = _load_module()
    phenol = module.canonical_ligand_record("c1ccccc1O")
    ethanol = module.canonical_ligand_record("CCO")
    propanol = module.canonical_ligand_record("CCCO")

    # Synthetic fingerprints with exact known Tanimoto ratios:
    # t_over85 vs e_over85: inter=17, union=20 => 0.85 boundary inclusive.
    syn_over85 = {
        "status": "OK",
        "canonical_smiles": "SYN_OVER85_T",
        "inchikey": "SYNOVER85T-UHFFFAOYSA-N",
        "murcko_scaffold": "scaf_syn_a",
        "morgan_ecfp4_hex": _hex_bits(list(range(1000, 1020))),
    }
    syn_eval85 = {
        "status": "OK",
        "canonical_smiles": "SYN_OVER85_E",
        "inchikey": "SYNOVER85E-UHFFFAOYSA-N",
        "murcko_scaffold": "scaf_syn_e",
        "morgan_ecfp4_hex": _hex_bits(list(range(1000, 1017))),
    }
    # t_over70 vs e_over70: inter=9, union=11 => 0.8181... in [0.70, 0.85).
    syn_over70 = {
        "status": "OK",
        "canonical_smiles": "SYN_OVER70_T",
        "inchikey": "SYNOVER70T-UHFFFAOYSA-N",
        "murcko_scaffold": "scaf_syn_b",
        "morgan_ecfp4_hex": _hex_bits(list(range(1100, 1110))),
    }
    syn_eval70 = {
        "status": "OK",
        "canonical_smiles": "SYN_OVER70_E",
        "inchikey": "SYNOVER70E-UHFFFAOYSA-N",
        "murcko_scaffold": "scaf_syn_f",
        "morgan_ecfp4_hex": _hex_bits(
            list(range(1100, 1109)) + [1120]
        ),
    }
    syn_scaffold_train = {
        "status": "OK",
        "canonical_smiles": "UNIQUE_SCAF_SMILES_T",
        "inchikey": "UNIQUESCAFT-UHFFFAOYSA-N",
        "murcko_scaffold": "c1ccccc1",
        "morgan_ecfp4_hex": _hex_bits([1200]),
    }
    syn_scaffold_eval = {
        "status": "OK",
        "canonical_smiles": "UNIQUE_SCAF_SMILES_E",
        "inchikey": "UNIQUESCAFE-UHFFFAOYSA-N",
        "murcko_scaffold": "c1ccccc1",
        "morgan_ecfp4_hex": _hex_bits([1201]),
    }
    syn_unknown = module.canonical_ligand_record(None)

    train = {
        "tp_exact": phenol,
        "tp_over85": syn_over85,
        "tp_over70": syn_over70,
        "tp_scaffold": syn_scaffold_train,
        "tp_acyclic": ethanol,
        "tp_unknown": syn_unknown,
    }
    eval_by_cohort = {
        "CA": {
            "e_exact": phenol,
            "e_scaffold": syn_scaffold_eval,
            "e_over85": syn_eval85,
        },
        "CB": {
            "e_over70": syn_eval70,
            "e_acyclic": propanol,
            "e_unknown": module.canonical_ligand_record(""),
        },
    }
    summary, sets = module.compute_ligand_overlap_sets(
        train, eval_by_cohort, ("CA", "CB")
    )
    pooled = sets["pooled"]
    assert pooled["exact_canonical_smiles"] == {"tp_exact"}
    assert pooled["exact_inchikey"] == {"tp_exact"}
    assert pooled["ecfp4_ge_0_85"] == {"tp_exact", "tp_over85"}
    assert pooled["ecfp4_ge_0_70"] == {
        "tp_exact",
        "tp_over85",
        "tp_over70",
    }
    # Scaffold match is non-empty only: tp_exact (phenol scaffold) and
    # tp_scaffold (synthetic benzene scaffold) match CA's benzene scaffold;
    # synthetic scaf_syn_* values differ so they do not match.
    assert pooled["exact_murcko_scaffold"] == {
        "tp_exact",
        "tp_scaffold",
    }
    # Acyclic empty scaffold never matches acyclic empty scaffold.
    assert "tp_acyclic" not in pooled["exact_murcko_scaffold"]
    # UNKNOWN record never matches anything.
    assert all("tp_unknown" not in s for s in pooled.values())
    # Per-cohort attribution.
    assert sets["per_cohort"]["CA"]["exact_canonical_smiles"] == {
        "tp_exact"
    }
    assert sets["per_cohort"]["CA"]["ecfp4_ge_0_85"] == {
        "tp_exact",
        "tp_over85",
    }
    assert sets["per_cohort"]["CB"]["ecfp4_ge_0_70"] == {
        "tp_over70",
    }
    assert sets["per_cohort"]["CB"]["exact_canonical_smiles"] == set()
    # Summary counts and UNKNOWN coverage.
    assert summary["train_complex_count"] == 6
    assert summary["train_ligand_coverage"]["unknown_count"] == 1
    assert summary["eval_ligand_coverage_by_cohort"]["CA"][
        "unknown_count"
    ] == 0
    assert summary["eval_ligand_coverage_by_cohort"]["CB"][
        "unknown_count"
    ] == 1
    assert summary["pooled"]["overlap"]["p5a_ligand_union_train_pdbs"] == 2
    assert summary["pooled"]["overlap"][
        "any_ligand_overlap_train_pdbs"
    ] == 4
    assert summary["pooled"]["max_ecfp4_tanimoto"] == 1.0


# ---------------------------------------------------------------------------
# Sequence similarity thresholds / per-cohort synthetic tests
# ---------------------------------------------------------------------------


def test_sequence_similarity_threshold_and_cohort_summary_synthetic():
    module = _load_module()
    train_seq_to_pdbs = {
        "tr_a": {"p_survivor_a", "p_survivor_shared"},
        "tr_b": {"p_survivor_b"},
        "tr_c": {"p_survivor_c"},
    }
    eval_seq_to_cohorts = {
        "ev_1": {"CA", "CB"},
        "ev_2": {"CA"},
        "ev_3": {"CB"},
    }
    eval_seq_to_pdbs = {
        "ev_1": {"e1"},
        "ev_2": {"e2"},
        "ev_3": {"e3"},
    }

    def _hit(q, t, fident, alnlen, qlen, tlen, qs, qe, ts, te):
        return {
            "query": q,
            "target": t,
            "fident": fident,
            "alnlen": alnlen,
            "qlen": qlen,
            "tlen": tlen,
            "qstart": qs,
            "qend": qe,
            "tstart": ts,
            "tend": te,
        }

    hits = [
        # full-length, all four metrics (COV=1.0)
        _hit("tr_a", "ev_1", 0.45, 60, 60, 60, 1, 60, 1, 60),
        # high identity domain (>=0.50, alnlen>=50), all four
        _hit("tr_b", "ev_2", 0.55, 55, 55, 55, 1, 55, 1, 55),
        # short high-identity hit: only any_local (and near-span due high cov)
        _hit("tr_c", "ev_3", 0.80, 30, 30, 30, 1, 30, 1, 30),
        # broad domain but low span coverage (<0.50): no near-span
        _hit("tr_b", "ev_3", 0.35, 60, 200, 200, 1, 60, 1, 60),
        # below 0.30: no metric
        _hit("tr_a", "ev_2", 0.29, 80, 80, 80, 1, 80, 1, 80),
    ]
    summary, sets = module.compute_sequence_similarity_summary(
        hits,
        train_seq_to_pdbs,
        eval_seq_to_cohorts,
        eval_seq_to_pdbs,
        ("CA", "CB"),
    )
    pooled = summary["pooled"]
    assert pooled["any_local_ge_0_30"]["train_pdbs_hit"] == 4
    assert pooled["domain_ge_0_30_aln_ge_50"]["train_pdbs_hit"] == 3
    assert pooled["high_domain_ge_0_50_aln_ge_50"]["train_pdbs_hit"] == 1
    assert pooled["near_span_ge_0_30_max_cov_ge_0_50"][
        "train_pdbs_hit"
    ] == 4
    # Exact sets for local/domain/high-domain/near-span.
    assert sets["pooled"]["any_local_ge_0_30"] == {
        "p_survivor_a",
        "p_survivor_shared",
        "p_survivor_b",
        "p_survivor_c",
    }
    assert sets["pooled"]["domain_ge_0_30_aln_ge_50"] == {
        "p_survivor_a",
        "p_survivor_shared",
        "p_survivor_b",
    }
    assert sets["pooled"]["high_domain_ge_0_50_aln_ge_50"] == {
        "p_survivor_b"
    }
    assert sets["pooled"]["near_span_ge_0_30_max_cov_ge_0_50"] == {
        "p_survivor_a",
        "p_survivor_shared",
        "p_survivor_b",
        "p_survivor_c",
    }
    # Shared target ev_1 is attributed to both cohorts in per-cohort view.
    assert summary["per_cohort"]["CA"]["any_local_ge_0_30"][
        "train_pdbs_hit"
    ] == 3
    assert summary["per_cohort"]["CB"]["any_local_ge_0_30"][
        "train_pdbs_hit"
    ] == 4
    assert sets["per_cohort"]["CA"]["domain_ge_0_30_aln_ge_50"] == {
        "p_survivor_a",
        "p_survivor_shared",
        "p_survivor_b",
    }
    assert sets["per_cohort"]["CB"]["domain_ge_0_30_aln_ge_50"] == {
        "p_survivor_a",
        "p_survivor_shared",
        "p_survivor_b"
    }
    assert sets["per_cohort"]["CA"]["high_domain_ge_0_50_aln_ge_50"] == {
        "p_survivor_b"
    }
    assert sets["per_cohort"]["CB"]["high_domain_ge_0_50_aln_ge_50"] == set()
    assert sets["per_cohort"]["CB"][
        "near_span_ge_0_30_max_cov_ge_0_50"
    ] == {"p_survivor_a", "p_survivor_shared", "p_survivor_c"}
    # ev_2 0.29 hit must not count anywhere.
    assert summary["per_cohort"]["CA"]["any_local_ge_0_30"][
        "hit_rows"
    ] == 2
    assert summary["unmapped_query_id_count"] == 0
    assert summary["unmapped_target_id_count"] == 0

    # Unmapped IDs fail closed.
    bad_hits = [
        _hit("tr_missing", "ev_1", 0.9, 100, 100, 100, 1, 100, 1, 100)
    ]
    with pytest.raises(RuntimeError):
        module.compute_sequence_similarity_summary(
            bad_hits,
            train_seq_to_pdbs,
            eval_seq_to_cohorts,
            eval_seq_to_pdbs,
            ("CA", "CB"),
        )


# ---------------------------------------------------------------------------
# Unknown-chain-role RR7 dissection synthetic tests
# ---------------------------------------------------------------------------


def test_unknown_role_dissection_accounting_and_p4_disposition():
    module = _load_module()
    failed_registry = {
        "f1": {
            "status": "no_true_ligand_ccd_selected",
            "ligand_selection_method": "none_no_true_ligand",
            "present_nonpoly_ccds": ["HOH", "PG4"],
            "rejected_candidate_reasons": [
                {"ccd": "HOH", "reason": "exclusion_set"},
                {"ccd": "PG4", "reason": "exclusion_set"},
            ],
        },
        "1a30": {
            "status": "no_true_ligand_ccd_selected",
            "ligand_selection_method": "none_no_true_ligand",
            "present_nonpoly_ccds": ["HOH"],
            "rejected_candidate_reasons": [
                {"ccd": "HOH", "reason": "exclusion_set"}
            ],
        },
    }
    rr7_detail = {
        "span_597_analysis_detail": {
            "pair_rows": [
                {
                    "query_seq_sha256": "h_known_q",
                    "target_seq_sha256": "h_known_t",
                    "query_role": "LIGAND_BINDING_CHAIN",
                    "target_role": "LIGAND_BINDING_CHAIN",
                    "cell": "LIGAND_BINDING_CHAIN__LIGAND_BINDING_CHAIN",
                    "fident": 0.5,
                },
                {
                    "query_seq_sha256": "h_failed_train",
                    "target_seq_sha256": "h_eval_pbg",
                    "query_role": "UNKNOWN_STRUCTURE_MISSING",
                    "target_role": "LIGAND_BINDING_CHAIN",
                    "cell": "UNKNOWN_STRUCTURE_MISSING__LIGAND_BINDING_CHAIN",
                    "fident": 0.891,
                },
                {
                    "query_seq_sha256": "h_train_1fmb",
                    "target_seq_sha256": "h_failed_eval",
                    "query_role": "LIGAND_BINDING_CHAIN",
                    "target_role": "UNKNOWN_STRUCTURE_MISSING",
                    "cell": "LIGAND_BINDING_CHAIN__UNKNOWN_STRUCTURE_MISSING",
                    "fident": 0.319,
                },
            ]
        },
        "needed_pdb_sets": {"span_train_pdbs": ["f1", "t1"]},
    }
    pair_records = [
        {
            "query_seq_sha256": "h_known_q",
            "target_seq_sha256": "h_known_t",
            "train_pdbs": ["t1"],
        },
        {
            "query_seq_sha256": "h_failed_train",
            "target_seq_sha256": "h_eval_pbg",
            "train_pdbs": ["f1"],
        },
        {
            "query_seq_sha256": "h_train_1fmb",
            "target_seq_sha256": "h_failed_eval",
            "train_pdbs": ["t1"],
        },
    ]
    train_hash_to_pdbs = {
        "h_failed_train": {"f1"},
        "h_train_1fmb": {"t1"},
    }
    eval_hash_to_cohorts_pdbs = {
        "h_eval_pbg": {("PoseBusters-120", "7nlv")},
        "h_failed_eval": {("CASF-85", "1a30")},
    }
    p4_removed = {"f1", "t1"}
    p4_survivors = {"survivor_clean"}
    result = module.compute_unknown_role_dissection(
        rr7_detail=rr7_detail,
        pair_records=pair_records,
        p4_removed=p4_removed,
        p4_survivors=p4_survivors,
        train_hash_to_pdbs=train_hash_to_pdbs,
        eval_hash_to_cohorts_pdbs=eval_hash_to_cohorts_pdbs,
        failed_registry=failed_registry,
        all_train_pdbs={"f1", "t1", "survivor_clean"},
    )
    assert result["rr7_total_span_pairs"] == 3
    assert result["unknown_chain_role_pair_count"] == 2
    assert result["known_role_pair_count"] == 1
    assert result["unmapped_train_seq_hash_count"] == 0
    assert result["mapped_span_train_pdb_count"] == 2
    assert result["chain_role_unknown_vs_train_mapping_separated"] is True
    assert result["unknown_pair_role_partition"] == {
        "LIGAND_BINDING_CHAIN__UNKNOWN_STRUCTURE_MISSING": 1,
        "UNKNOWN_STRUCTURE_MISSING__LIGAND_BINDING_CHAIN": 1,
    }
    assert result["failed_or_unclassified_structure_count"] == 2
    assert result["failed_failure_category_counts"] == {
        "missing_ligand_no_true_ligand_ccd_selected": 2
    }
    assert result["missing_true_ligand_count"] == 2
    assert result["missing_or_failed_mmcif_count"] == 0
    assert result["chain_resolution_error_count"] == 0
    assert result["failed_train_pdb_count"] == 1
    assert result["failed_eval_pdb_count"] == 1
    assert result["failed_eval_pdb_details"][0]["pdb_id"] == "1a30"
    assert result["failed_eval_pdb_details"][0][
        "eval_cohort_memberships"
    ] == ["CASF-85"]
    disposition = result["unknown_pair_involved_train_pdb_disposition"]
    assert disposition == {
        "total": 2,
        "removed_by_p4": 2,
        "surviving_p4": 0,
        "all_removed_by_p4": True,
        "zero_surviving_p4": True,
    }
    pairs = result["pairs"]
    assert len(pairs) == 2
    assert pairs[0]["unknown_side"] == "query"
    assert pairs[0]["query_train_pdbs"] == ["f1"]
    assert pairs[0]["target_eval_pdb_cohorts"] == [
        {"cohort": "PoseBusters-120", "pdb_id": "7nlv"}
    ]
    assert pairs[0]["unknown_side_pdb_details"][0]["pdb_id"] == "f1"
    assert pairs[0]["unknown_side_pdb_details"][0][
        "present_nonpoly_ccds"
    ] == ["HOH", "PG4"]
    assert pairs[0]["train_pdbs_surviving_p4"] == []
    assert pairs[1]["unknown_side"] == "target"
    assert pairs[1]["unknown_side_pdb_details"][0]["pdb_id"] == "1a30"
    assert pairs[1]["unknown_side_pdb_details"][0][
        "eval_cohort_memberships"
    ] == ["CASF-85"]

    # If a train PDB in an unknown pair survived P4, disposition must report it
    # honestly (no hardcoded zero).
    result_bad = module.compute_unknown_role_dissection(
        rr7_detail=rr7_detail,
        pair_records=pair_records,
        p4_removed={"t1"},
        p4_survivors={"f1", "survivor_clean"},
        train_hash_to_pdbs=train_hash_to_pdbs,
        eval_hash_to_cohorts_pdbs=eval_hash_to_cohorts_pdbs,
        failed_registry=failed_registry,
        all_train_pdbs={"f1", "t1", "survivor_clean"},
    )
    assert result_bad["unknown_pair_involved_train_pdb_disposition"][
        "surviving_p4"
    ] == 1
    assert result_bad["unknown_pair_involved_train_pdb_disposition"][
        "zero_surviving_p4"
    ] is False


# ---------------------------------------------------------------------------
# P5 monotonicity synthetic tests
# ---------------------------------------------------------------------------


class _FakeCore:
    def build_connected_components(self, nodes, edges):
        node_list = sorted(set(nodes))
        parent = {n: n for n in node_list}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a, b in edges:
            if a not in parent or b not in parent:
                raise ValueError(f"undeclared edge endpoint: {a}, {b}")
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
        groups = {}
        for node in node_list:
            groups.setdefault(find(node), []).append(node)
        return {"components": sorted(groups.values())}


def test_p5_policy_monotonicity_and_nesting_synthetic():
    module = _load_module()
    all_train = {f"t{i}" for i in range(1, 11)}
    p4_removed = {"t9", "t10"}
    p4_survivors = all_train - p4_removed
    pdb_hashes = {
        f"t{i}": {f"seq_{i}"} for i in range(1, 11)
    }
    pdb_hashes["t1"] = {"seq_shared_1_2"}
    pdb_hashes["t2"] = {"seq_shared_1_2"}
    ligand_records = {
        f"t{i}": {
            "status": "OK" if i != 8 else "UNKNOWN",
            "canonical_smiles": f"lig_{i}" if i != 8 else None,
            "inchikey": f"IK_{i}" if i != 8 else None,
            "murcko_scaffold": (
                "" if i == 7 else (f"scaf_{i}" if i != 8 else None)
            ),
            "morgan_ecfp4_hex": _hex_bits([i]) if i != 8 else None,
        }
        for i in range(1, 11)
    }
    result = module.evaluate_p5_policies(
        stage15=None,
        core=_FakeCore(),
        all_train_pdbs=all_train,
        p4_removed=p4_removed,
        p4_survivors=p4_survivors,
        ligand_overlap_train_pdbs={"t1", "t2"},
        high_domain_train_pdbs={"t3"},
        broad_domain_train_pdbs={"t3", "t4", "t5"},
        pdb_hashes=pdb_hashes,
        ligand_records=ligand_records,
        full_chain_edges=[
            ("seq_shared_1_2", "seq_1"),
            ("seq_3", "seq_4"),
        ],
    )
    policies = result["policies"]
    assert policies["P4"]["surviving_complex_count"] == 8
    assert policies["P5a"]["surviving_complex_count"] == 6
    assert policies["P5b"]["surviving_complex_count"] == 5
    assert policies["P5c"]["surviving_complex_count"] == 3
    assert [policies[k]["removed_from_p4_count"] for k in ("P4", "P5a", "P5b", "P5c")] == [
        0,
        2,
        3,
        5,
    ]
    assert policies["P4"]["unique_sequences"] == 7
    assert policies["P4"]["unique_murcko_scaffolds"] == 6  # non-empty t1..t6
    assert policies["P4"]["unique_murcko_scaffolds_including_empty_class"] == 7
    assert policies["P4"]["ligand_coverage"]["unknown_count"] == 1
    assert policies["P4"]["unique_ligands_canonical_smiles"] == 7
    mono = result["monotonicity"]
    assert mono["P4_ge_P5a_ge_P5b_ge_P5c"] is True
    assert mono["removed_from_p4_sets_nested"] is True
    assert mono["survivor_sets_nested"] is True
    assert mono["all_monotonicity_checks_pass"] is True
    assert mono["inequalities"] == [
        "P4(8) >= P5a(6) >= P5b(5) >= P5c(3)"
    ]
    # Non-monotone high/broad nesting must fail closed.
    with pytest.raises(RuntimeError):
        module.evaluate_p5_policies(
            stage15=None,
            core=_FakeCore(),
            all_train_pdbs=all_train,
            p4_removed=p4_removed,
            p4_survivors=p4_survivors,
            ligand_overlap_train_pdbs=set(),
            high_domain_train_pdbs={"t3", "t6"},
            broad_domain_train_pdbs={"t3"},
            pdb_hashes=pdb_hashes,
            ligand_records=ligand_records,
            full_chain_edges=[],
        )
    # Ligand removal set outside P4 survivors must fail closed.
    with pytest.raises(RuntimeError):
        module.evaluate_p5_policies(
            stage15=None,
            core=_FakeCore(),
            all_train_pdbs=all_train,
            p4_removed=p4_removed,
            p4_survivors=p4_survivors,
            ligand_overlap_train_pdbs={"t9"},
            high_domain_train_pdbs=set(),
            broad_domain_train_pdbs=set(),
            pdb_hashes=pdb_hashes,
            ligand_records=ligand_records,
            full_chain_edges=[],
        )


@pytest.fixture
def measured_empty_p5b():
    module = _load_module()

    def channels(metrics):
        return {
            "pooled": {k: set() for k in metrics},
            "per_cohort": {"A": {k: set() for k in metrics}},
        }

    return module.compute_p5b_residual_leakage_deep_audit, {
        "p4_survivors": {"t"},
        "p5b_survivors": {"t"},
        "ligand_sets": channels(module.LIGAND_METRIC_DEFINITIONS),
        "seq_sets": channels(module.SEQ_METRIC_DEFINITIONS),
        "cohort_order": ("A",),
        "eval_cohort_pdbs": {"A": {"e"}},
        "unknown_role_train_pdbs": set(),
        "total_train_count": 1,
    }


def test_p5b_complete_empty_channels(measured_empty_p5b):
    audit, inputs = measured_empty_p5b
    result = audit(**inputs)
    assert result["zero_leakage_channels_verified_all_scopes"] is True
    assert result["residual_channels_present_on_p5b_survivors"] is False
    assert result["P5B_ZERO_LEAKAGE_CERTIFIED"] is False
    assert result["STAGE2_TRAINING_AUTHORIZED"] is False


@pytest.mark.parametrize("kind", ["ligand_sets", "seq_sets"])
@pytest.mark.parametrize("scope", ["pooled", "cohort"])
def test_p5b_requires_every_channel(measured_empty_p5b, kind, scope):
    audit, inputs = measured_empty_p5b
    sets = inputs[kind]
    block = sets["pooled"] if scope == "pooled" else sets["per_cohort"]["A"]
    for key in list(block):
        del block[key]
        with pytest.raises(RuntimeError, match="incomplete P5b"):
            audit(**inputs)
        block[key] = set()


@pytest.mark.parametrize("bad", [None, [], "", {}, {1}, {""}, {" t"}, {"outside"}])
def test_p5b_invalid_channel(measured_empty_p5b, bad):
    audit, inputs = measured_empty_p5b
    inputs["ligand_sets"]["pooled"]["exact_inchikey"] = bad
    with pytest.raises(RuntimeError, match="PDB"):
        audit(**inputs)


@pytest.mark.parametrize("scope", ["pooled", "cohort"])
def test_p5b_union_mismatch(measured_empty_p5b, scope):
    audit, inputs = measured_empty_p5b
    sets = inputs["seq_sets"]
    block = sets["pooled"] if scope == "pooled" else sets["per_cohort"]["A"]
    block["any_local_ge_0_30"].add("t")
    with pytest.raises(RuntimeError, match="union mismatch"):
        audit(**inputs)


@pytest.mark.parametrize("key,bad", [
    ("cohort_order", ()), ("cohort_order", ("A", "A")),
    ("eval_cohort_pdbs", {}), ("eval_cohort_pdbs", {"A": set()}),
    ("eval_cohort_pdbs", {"A": {"e"}, "B": {"e2"}}),
    ("p4_survivors", set()), ("p5b_survivors", set()),
    ("p4_survivors", "t"), ("p5b_survivors", [1]),
    ("p4_survivors", {"T"}), ("p5b_survivors", {"T"}),
    ("eval_cohort_pdbs", {"A": {"T"}}),
    ("unknown_role_train_pdbs", {"T"}),
    ("unknown_role_train_pdbs", []),
    ("ligand_sets", {"per_cohort": {"A": {}}}),
    ("seq_sets", {"pooled": {}, "per_cohort": {}}),
])
def test_p5b_invalid_scope(measured_empty_p5b, key, bad):
    audit, inputs = measured_empty_p5b
    inputs[key] = bad
    with pytest.raises(RuntimeError, match="P5b"):
        audit(**inputs)


def test_p5b_incomplete_descriptor_coverage():
    module = _load_module()
    record = {
        "status": "OK", "canonical_smiles": "C", "inchikey": "key",
        "morgan_ecfp4_hex": "01", "murcko_scaffold": "",
    }
    coverage = module.ligand_coverage_stats([record])
    module._require_ligand_coverage(coverage, 1, "A")
    for field in ("unknown_count", "fingerprint_available", "inchikey_available"):
        with pytest.raises(RuntimeError, match="coverage"):
            module._require_ligand_coverage({**coverage, field: None}, 1, "A")
    with pytest.raises(RuntimeError, match="coverage"):
        module._require_ligand_coverage(coverage, 2, "A")


def test_p5b_residual_leakage_deep_audit_synthetic():
    module = _load_module()
    p4 = {f"t{i}" for i in range(1, 11)}
    # P5b removes ligand exact/ECFP4>=0.85 (t1 exact SMILES, t2 exact IK,
    # t9 ECFP4>=0.85) plus high-domain fident>=0.50 alnlen>=50 (t10).
    ligand_removed = {"t1", "t2", "t9"}
    high_domain_removed = {"t10"}
    p5b = p4 - (ligand_removed | high_domain_removed)
    assert p5b == {f"t{i}" for i in range(3, 9)}

    pooled_ligand = {
        "exact_canonical_smiles": {"t1"},
        "exact_inchikey": {"t1", "t2"},
        "ecfp4_ge_0_85": {"t1", "t9"},
        "ecfp4_ge_0_70": {"t1", "t9", "t3", "t4", "t8"},
        "exact_murcko_scaffold": {"t5", "t6"},
    }
    pooled_seq = {
        "any_local_ge_0_30": {
            "t3",
            "t4",
            "t5",
            "t6",
            "t7",
            "t8",
            "t10",
        },
        "domain_ge_0_30_aln_ge_50": {"t6", "t7", "t8", "t10"},
        "high_domain_ge_0_50_aln_ge_50": {"t10"},
        "near_span_ge_0_30_max_cov_ge_0_50": {"t3", "t7", "t10"},
    }
    per_cohort_ligand = {
        "CA": {
            "exact_canonical_smiles": {"t1"},
            "exact_inchikey": {"t1", "t2"},
            "ecfp4_ge_0_85": {"t9"},
            "ecfp4_ge_0_70": {"t9", "t3", "t4"},
            "exact_murcko_scaffold": {"t5"},
        },
        "CB": {
            "exact_canonical_smiles": {"t1"},
            "exact_inchikey": {"t2"},
            "ecfp4_ge_0_85": {"t1", "t9"},
            "ecfp4_ge_0_70": {"t1", "t9", "t8"},
            "exact_murcko_scaffold": {"t6"},
        },
    }
    per_cohort_seq = {
        "CA": {
            "any_local_ge_0_30": {"t3", "t6", "t10"},
            "domain_ge_0_30_aln_ge_50": {"t6", "t10"},
            "high_domain_ge_0_50_aln_ge_50": {"t10"},
            "near_span_ge_0_30_max_cov_ge_0_50": {"t3"},
        },
        "CB": {
            "any_local_ge_0_30": {"t4", "t5", "t7", "t8", "t10"},
            "domain_ge_0_30_aln_ge_50": {"t7", "t8", "t10"},
            "high_domain_ge_0_50_aln_ge_50": {"t10"},
            "near_span_ge_0_30_max_cov_ge_0_50": {"t7", "t10"},
        },
    }
    result = module.compute_p5b_residual_leakage_deep_audit(
        p4_survivors=p4,
        p5b_survivors=p5b,
        ligand_sets={
            "pooled": pooled_ligand,
            "per_cohort": per_cohort_ligand,
        },
        seq_sets={"pooled": pooled_seq, "per_cohort": per_cohort_seq},
        eval_cohort_pdbs={"CA": {"e_ca"}, "CB": {"e_cb"}},
        unknown_role_train_pdbs=high_domain_removed,
        cohort_order=("CA", "CB"),
        total_train_count=10,
    )
    assert result["P5B_ZERO_LEAKAGE_CERTIFIED"] is False
    assert result["STAGE2_TRAINING_AUTHORIZED"] is False
    assert result["p5b_survivor_count"] == 6
    assert result["p5b_removed_from_p4_count"] == 4
    assert result["p5b_survival_percent_of_total_train"] == 60.0
    assert result["pooled"]["zero_leakage_channels"] == {
        "exact_pdb_overlap": 0,
        "exact_canonical_smiles": 0,
        "exact_inchikey": 0,
        "ligand_ecfp4_ge_0_85": 0,
        "sequence_high_domain_ge_0_50_aln_ge_50": 0,
        "unknown_role_train_pdbs": 0,
        "all_zero_verified": True,
    }
    assert result["pooled"]["remaining_residual_channels"] == {
        "ligand_ecfp4_in_0_70_0_85": 3,
        "ligand_exact_nonempty_murcko_scaffold": 2,
        "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": 3,
        "sequence_near_span_ge_0_30_max_cov_ge_0_50": 2,
        "sequence_any_local_ge_0_30": 6,
    }
    assert result["per_cohort"]["CA"][
        "remaining_residual_channels"
    ] == {
        "ligand_ecfp4_in_0_70_0_85": 2,
        "ligand_exact_nonempty_murcko_scaffold": 1,
        "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": 1,
        "sequence_near_span_ge_0_30_max_cov_ge_0_50": 1,
        "sequence_any_local_ge_0_30": 2,
    }
    assert result["per_cohort"]["CB"][
        "remaining_residual_channels"
    ] == {
        "ligand_ecfp4_in_0_70_0_85": 1,
        "ligand_exact_nonempty_murcko_scaffold": 1,
        "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": 2,
        "sequence_near_span_ge_0_30_max_cov_ge_0_50": 1,
        "sequence_any_local_ge_0_30": 4,
    }
    for scope in ("CA", "CB"):
        zero = result["per_cohort"][scope]["zero_leakage_channels"]
        assert zero["exact_pdb_overlap"] == 0
        assert zero["exact_canonical_smiles"] == 0
        assert zero["exact_inchikey"] == 0
        assert zero["ligand_ecfp4_ge_0_85"] == 0
        assert zero["sequence_high_domain_ge_0_50_aln_ge_50"] == 0
        assert zero["unknown_role_train_pdbs"] == 0
        assert zero["all_zero_verified"] is True

    # Fail closed if a claimed P5b survivor still carries a removed channel.
    with pytest.raises(RuntimeError):
        module.compute_p5b_residual_leakage_deep_audit(
            p4_survivors=p4,
            p5b_survivors=p5b | {"t9"},
            ligand_sets={
                "pooled": pooled_ligand,
                "per_cohort": per_cohort_ligand,
            },
            seq_sets={"pooled": pooled_seq, "per_cohort": per_cohort_seq},
            eval_cohort_pdbs={"CA": {"e_ca"}, "CB": {"e_cb"}},
            unknown_role_train_pdbs=high_domain_removed,
            cohort_order=("CA", "CB"),
            total_train_count=10,
        )
    with pytest.raises(RuntimeError):
        module.compute_p5b_residual_leakage_deep_audit(
            p4_survivors=p4,
            p5b_survivors=p5b | {"t10"},
            ligand_sets={
                "pooled": pooled_ligand,
                "per_cohort": per_cohort_ligand,
            },
            seq_sets={"pooled": pooled_seq, "per_cohort": per_cohort_seq},
            eval_cohort_pdbs={"CA": {"e_ca"}, "CB": {"e_cb"}},
            unknown_role_train_pdbs=high_domain_removed,
            cohort_order=("CA", "CB"),
            total_train_count=10,
        )
    with pytest.raises(RuntimeError):
        module.compute_p5b_residual_leakage_deep_audit(
            p4_survivors=p4,
            p5b_survivors=p5b | {"not_in_p4"},
            ligand_sets={
                "pooled": pooled_ligand,
                "per_cohort": per_cohort_ligand,
            },
            seq_sets={"pooled": pooled_seq, "per_cohort": per_cohort_seq},
            eval_cohort_pdbs={"CA": {"e_ca"}, "CB": {"e_cb"}},
            unknown_role_train_pdbs=high_domain_removed,
            cohort_order=("CA", "CB"),
            total_train_count=10,
        )


# ---------------------------------------------------------------------------
# Provenance-bound MMseqs2 cache invalidation synthetic tests
# ---------------------------------------------------------------------------


def test_provenance_bound_cache_invalidation(tmp_path, monkeypatch):
    module = _load_module()
    fake_bin = tmp_path / "mmseqs-fake"
    fake_bin.write_bytes(b"fake-mmseqs-binary")
    fake_bin_sha = _sha256_file(fake_bin)
    monkeypatch.setattr(module, "MMSEQS_BINARY", fake_bin)
    monkeypatch.setattr(
        module, "MMSEQS_BINARY_SHA256_EXPECTED", fake_bin_sha
    )

    query_fasta = tmp_path / "query.fasta"
    target_fasta = tmp_path / "target.fasta"
    module.write_fasta(query_fasta, [("tr_a", "ACDEFGHIK")])
    module.write_fasta(target_fasta, [("ev_b", "ACDEFGHIL")])
    params = dict(module.LOCAL_SEARCH_PARAMS)
    binding = module.compute_provenance_binding(
        query_fasta, target_fasta, params
    )
    assert binding["schema"] == "v2_provenance_bound"
    assert binding["query_fasta_records"] == 1
    assert binding["target_fasta_records"] == 1
    assert len(binding["query_fasta_sha256"]) == 64
    assert binding["query_fasta_sha256"] != binding["target_fasta_sha256"]

    meta_path = tmp_path / "search.meta.json"
    out_tsv = tmp_path / "search.tsv"
    tmp_dir = tmp_path / "tmp"
    ok, reason = module.validate_provenance_cache(
        meta_path, out_tsv, binding
    )
    assert ok is False
    assert reason == "meta_missing"

    calls = []

    def runner(command, env):
        calls.append(list(command))
        Path(command[4]).write_text(
            "tr_a\tev_b\t0.5\t7\t9\t9\t1\t7\t1\t7\t1e-5\t100\n",
            encoding="utf-8",
        )
        return types.SimpleNamespace(returncode=0, stderr="")

    meta1 = module.ensure_provenance_bound_search(
        query_fasta,
        target_fasta,
        out_tsv,
        meta_path,
        tmp_dir,
        params,
        command_runner=runner,
    )
    assert meta1["schema"] == "v2_provenance_bound"
    assert meta1["cache_hit"] is False
    assert len(calls) == 1
    assert "--threads" in calls[0]
    assert calls[0][calls[0].index("--threads") + 1] == "2"
    assert calls[0][0] == str(fake_bin)
    assert "easy-search" in calls[0]
    assert out_tsv.is_file()
    assert meta_path.is_file()

    # Identical inputs + valid meta -> cache hit, runner not called.
    meta2 = module.ensure_provenance_bound_search(
        query_fasta,
        target_fasta,
        out_tsv,
        meta_path,
        tmp_dir,
        params,
        command_runner=runner,
    )
    assert meta2["cache_hit"] is True
    assert meta2["cache_reason"] == "cache_hit"
    assert len(calls) == 1

    # Tampered output invalidates cache.
    out_tsv.write_text("corrupted\n", encoding="utf-8")
    valid, reason = module.validate_provenance_cache(
        meta_path, out_tsv, binding
    )
    assert valid is False
    assert reason == "output_sha256_mismatch"

    # Legacy/other schema invalidates cache.
    meta_payload = json.loads(meta_path.read_text(encoding="utf-8"))
    meta_payload["schema"] = "v1_legacy_unbound"
    meta_path.write_text(json.dumps(meta_payload), encoding="utf-8")
    valid, reason = module.validate_provenance_cache(
        meta_path, out_tsv, binding
    )
    assert valid is False
    assert reason == "schema_mismatch"
    meta_payload["schema"] = "v2_provenance_bound"
    meta_path.write_text(json.dumps(meta_payload), encoding="utf-8")

    # Mutated target FASTA changes binding hash and forces rerun.
    target_fasta.write_text(">ev_b\nACDEFGHILM\n", encoding="utf-8")
    meta3 = module.ensure_provenance_bound_search(
        query_fasta,
        target_fasta,
        out_tsv,
        meta_path,
        tmp_dir,
        params,
        command_runner=runner,
    )
    assert meta3["cache_hit"] is False
    assert meta3["cache_reason"] == "binding_sha256_mismatch"
    assert len(calls) == 2
    assert meta3["provenance"]["target_fasta_sha256"] != (
        binding["target_fasta_sha256"]
    )

    # Empty FASTAs are rejected before any search.
    empty_fasta = tmp_path / "empty.fasta"
    empty_fasta.write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError):
        module.compute_provenance_binding(empty_fasta, target_fasta, params)
    with pytest.raises(RuntimeError):
        module.compute_provenance_binding(query_fasta, empty_fasta, params)
    with pytest.raises(ValueError):
        module.write_fasta(tmp_path / "bad.fasta", [])


# ---------------------------------------------------------------------------
# Protocol v2 structural validation + v1 immutability
# ---------------------------------------------------------------------------


def test_protocol_v1_immutability_exact_sha256():
    assert PROTOCOL_V1.is_file()
    raw = PROTOCOL_V1.read_bytes()
    assert len(raw) == V1_BYTES
    assert hashlib.sha256(raw).hexdigest() == V1_SHA256
    assert PROTOCOL_V2.is_file()
    assert PROTOCOL_V2 != PROTOCOL_V1


def test_protocol_v2_structural_validation():
    text = PROTOCOL_V2.read_text(encoding="utf-8")
    required_phrases = [
        "DRAFT_PROPOSAL_PENDING_OWNER_APPROVAL",
        "NOT sealed",
        "`locked_v1/` **does not exist**",
        "docs/protocols/SEALED_R5_PREREGISTRATION.md",
        "claim_safe = false",
        "calibrated = false",
        "scientifically_validated = false",
        "scientific_validity_green = false",
        "product_qualified = false",
        "G4_STATUS = BLOCKED",
        "G6_STATUS = BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED = false",
        "66",
        "68",
        "65",
        "131 < 150",
        "133 < 150",
        "true calendar release years",
        "2021–2025",
        "2021–2026",
        "frozen snapshot window",
        "snapshot_max_initial_release_date",
        "2026-12-23T00:00:00Z",
        "<!-- BEGIN SYNCED_S201_FROM_W1 -->",
        "<!-- END SYNCED_S201_FROM_W1 -->",
        "<!-- BEGIN SYNCED_S201_FROM_W2 -->",
        "<!-- END SYNCED_S201_FROM_W2 -->",
        "2021-01-01T00:00:00Z",
        json.loads(
            EVIDENCE_JSON.with_name(
                "step11_stage2_sealed_r5_protocol_v2_contract.json"
            ).read_text(encoding="utf-8")
        )["protocol_sha256"],
        "14.42%p",
        "11.78%p",
        "7,151",
        "1,465",
        "6,995",
        "1,701",
        "strict_current_g4_scope",
        "verified_g4_scope",
        "Span B",
        "Span A",
        "0.40",
        "0.85",
        "1,565,523",
        "<= 5.0 Å",
        "UNKNOWN",
        "PB-Valid",
        "RMSD <= 2.0",
        "smina --cpu 4",
        "McNemar",
        "Holm-Bonferroni",
        "alpha = 0.05",
        "historical_holdout_reassessment",
        "BLOCKED_HARD_MIN_NOT_MET",
        "HARD_MIN_MET_TARGET_NOT_MET",
        "TARGET_MET_PENDING_OTHER_GATES",
        "lock1_sealing_allowed",
        "explicit signed protocol amendment with a new `protocol_sha256`",
        "duplicate `auth_asym_id`",
        "the same `seq_sha256` mapped to multiple `cluster_id` values",
        "min_dist <= 5.0 Å",
        "contact_atom_count == 0",
        "NEVER silently ignored",
        "UNKNOWN_BINDING_CHAIN_CLUSTER",
        "### 7.4 Power Reality & Intended-Use Disclosure",
        "11.5–12%p",
        "2–3%p",
        "2,181",
        "4,907",
        "`~785`",
        "`~197`",
        "`~88`",
        "unbiased independent generalization estimation",
        "Protocol v2 Approval",
        "Sealed-R5 Lock-1 Build & Freeze",
        "Cross-Leakage Gate",
        "R4.1 Clean Training",
        "Single-Shot Lock-2 Eval",
        "P4_ZERO_LEAKAGE_CERTIFIED = false",
        "P5B_ZERO_LEAKAGE_CERTIFIED = false",
        "P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50",
        "3,744",
        "3,493",
        "3,413",
        "2,062",
        "87.7020",
        "81.8224",
        "79.9485",
        "48.3017",
        "1,509",
        "899",
        "1,375",
        "1,270",
        "| **Pooled 5 cohorts** | 229 | 942 | 1,351 | 188 | 3,405 |",
        "| PoseBusters-120 | 86 | 589 | 597 | 122 | 3,185 |",
        "| **Pooled 5 cohorts** | 0 | 0 | 0 | 0 | 0 | 0 |",
        "priority clean training candidate",
        "locked_v1_exists = false",
        "vault_sealed = false",
    ]
    for phrase in required_phrases:
        assert phrase in text, f"missing required Protocol v2 phrase: {phrase!r}"
    # Zero stale temporal-window contradictions and no legacy synced blocks.
    assert "2022–2025" not in text
    assert "2022-2025" not in text
    assert "<!-- BEGIN SYNCED_FROM_W1 -->" not in text
    assert "<!-- END SYNCED_FROM_W1 -->" not in text
    assert "<!-- BEGIN SYNCED_FROM_W2 -->" not in text
    assert "<!-- END SYNCED_FROM_W2 -->" not in text
    assert "TBD_SYNC_FROM_W1" not in text
    assert "TBD_SYNC_FROM_W2" not in text
    assert "TBD_SYNC_S201_FROM_W1" not in text
    assert "TBD_SYNC_S201_FROM_W2" not in text
    assert text.index("<!-- BEGIN SYNCED_S201_FROM_W1 -->") < text.index(
        "<!-- END SYNCED_S201_FROM_W1 -->"
    )
    assert text.index("<!-- BEGIN SYNCED_S201_FROM_W2 -->") < text.index(
        "<!-- END SYNCED_S201_FROM_W2 -->"
    )
    # Cross-file SHA-256 & digest consistency across W1 + W2 + Protocol v2 doc.
    w2_contract = json.loads(
        (
            ROOT
            / "benchmarks/docking_search_v2/evidence/"
            "step11_stage2_sealed_r5_protocol_v2_contract.json"
        ).read_text(encoding="utf-8")
    )
    assert w2_contract["protocol_sha256"] in text
    w1_json_path = (
        ROOT
        / "benchmarks/docking_search_v2/evidence/"
        "step11_stage2_w1_protocol_v2_feasibility.json"
    )
    w1_sha = hashlib.sha256(w1_json_path.read_bytes()).hexdigest()
    assert w1_sha in text
    assert (
        w2_contract["temporal_window_policy"]["w1_feasibility_sync"][
            "w1_evidence_json_sha256"
        ]
        == w1_sha
    )
    # No positive claim flag may appear in the draft.
    for key in CLAIM_KEYS:
        for truthy in ("true", "True", "1"):
            assert f"{key} = {truthy}" not in text
    # Required sections/headings present.
    for heading in (
        "## 1. Executive Summary",
        "## 2. Why Protocol v2 Is Required",
        "## 3. Frozen Non-Weakened Structural",
        "## 4. Multi-Year Temporal Window Policy",
        "## 5. Zero-Leakage Exclusion Universe",
        "## 6. Binding-Chain-Anchored Cluster Attribution Rule",
        "## 7. Pre-Registered Statistical Analysis Plan",
        "## 8. Strict Execution Order & P4/P5 Clean Training Corpus Boundary",
        "## 9. Lock-2 Single-Shot Unlock",
    ):
        assert heading in text
    # Cross-file consistency: the prior Stage 2.0 contract digest is retained
    # only as explicitly superseded pending Stage 2.0.1 W2 regeneration.
    w2_contract = json.loads(
        (
            ROOT
            / "benchmarks/docking_search_v2/evidence/"
            "step11_stage2_sealed_r5_protocol_v2_contract.json"
        ).read_text(encoding="utf-8")
    )
    assert w2_contract["protocol_sha256"] in text
    assert "superseded" in text
    assert (
        ROOT
        / "benchmarks/docking_search_v2/evidence/"
        "step11_stage2_w1_protocol_v2_feasibility.json"
    ).is_file()
    # 15 unknown-role pairs / P4/P5 table present in embedded boundary section.
    assert "15 unknown-chain-role RR7 pairs" in text
    assert "P5a_LIGAND_OVERLAP_VS_5_EVAL" in text
    assert "P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50" in text
    assert "P5c_LIGAND_OR_BROAD_DOMAIN_0_30_50" in text
    # P5b deep-audit table values are embedded and certification stays false.
    assert "P5B_ZERO_LEAKAGE_CERTIFIED = false" in text
    assert "ONLY after Sealed-R5 Lock-1 is built, frozen" in text


# ---------------------------------------------------------------------------
# Committed evidence JSON / Markdown invariants
# ---------------------------------------------------------------------------


def test_committed_evidence_json_and_markdown_invariants():
    assert EVIDENCE_JSON.is_file()
    assert EVIDENCE_MD.is_file()
    size = EVIDENCE_JSON.stat().st_size
    assert size < MAX_EVIDENCE_BYTES
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    assert evidence["schema_id"] == (
        "betelgeuze.step11_stage2_w3_p4_corpus_audit/1.0.0"
    )
    assert evidence["stage"] == (
        "STEP11_STAGE2_P4_CORPUS_RESIDUAL_LEAKAGE_AUDIT"
    )
    assert evidence["version"] == "v0.13.0-beta"
    assert evidence["claim_flags"] == {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    for key in (
        "G4_STATUS",
        "G6_STATUS",
        "STAGE2_TRAINING_AUTHORIZED",
        "locked_v1_exists",
        "vault_sealed",
    ):
        assert key in evidence
    assert evidence["G4_STATUS"] == "BLOCKED"
    assert evidence["G6_STATUS"] == "BLOCKED"
    assert evidence["STAGE2_TRAINING_AUTHORIZED"] is False
    assert evidence["locked_v1_exists"] is False
    assert evidence["vault_sealed"] is False

    guard = evidence["guard"]
    assert guard["locked_v1_exists"] is False
    assert guard["locked_v1_absent"] is True
    assert guard["vault_sealed"] is False
    assert guard["stage2_training_authorized"] is False
    assert guard["network_calls"] == 0
    assert guard["mmcif_downloads"] == 0
    assert guard["docking_runs_executed"] == 0
    assert guard["model_training_runs"] == 0
    assert guard["model_inferences_executed"] == 0
    assert guard["rmsd_evaluations_executed"] == 0
    assert guard["gpu_jobs"] == 0
    assert guard["max_mmseqs_threads"] == 2
    assert guard["torch"]["torch_imported"] is False
    assert guard["torch"]["zero_torch_runtime"] is True
    assert all(v == 0 for v in guard["runs"].values())

    provenance = evidence["input_provenance"]["primary_inputs"]
    for key in (
        "stage1_5_train_purge_script",
        "train_r3_manifest",
        "rr7_full_3d_audit_detail",
        "part_a_r35_purge_analysis",
        "canonical_r35_rr7_cases",
        "protected_reference_sequences",
        "mmseqs2_binary_15_6f452",
    ):
        assert key in provenance
        assert len(provenance[key]["sha256"]) == 64
    assert provenance["mmseqs2_binary_15_6f452"]["sha256"] == (
        "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
    )

    baseline = evidence["p4_baseline_verification"]
    assert baseline["total_train_complexes"] == 4269
    assert baseline["p4_removed_count"] == 525
    assert baseline["p4_surviving_count"] == 3744
    assert baseline["p4_survival_percent"] == 87.702
    assert baseline["p4_survival_percent_2dp"] == "87.70"
    assert baseline["exact_pdb_overlap_p4_survivors_vs_eval_pooled"] == 0
    assert all(
        v == 0
        for v in baseline[
            "exact_pdb_overlap_p4_survivors_per_eval_cohort"
        ].values()
    )
    assert baseline["exact_pdb_overlap_zero_verified"] is True
    assert baseline["stage1_5_report_crosscheck"][
        "matches_recomputed_counts"
    ] is True

    unknown = evidence["unknown_chain_role_pair_dissection"]
    assert unknown["unknown_chain_role_pair_count"] == 15
    assert unknown["unmapped_train_seq_hash_count"] == 0
    assert unknown["mapped_span_train_pdb_count"] == 525
    assert unknown["failed_or_unclassified_structure_count"] == 17
    assert unknown["failed_train_pdb_count"] == 16
    assert unknown["failed_eval_pdb_count"] == 1
    assert unknown["failed_failure_status_counts"] == {
        "no_true_ligand_ccd_selected": 17
    }
    assert unknown["missing_or_failed_mmcif_count"] == 0
    assert unknown["chain_resolution_error_count"] == 0
    disp = unknown["unknown_pair_involved_train_pdb_disposition"]
    assert disp["total"] == 16
    assert disp["removed_by_p4"] == 16
    assert disp["surviving_p4"] == 0
    assert disp["all_removed_by_p4"] is True
    assert disp["zero_surviving_p4"] is True
    assert len(unknown["pairs"]) == 15
    for pair in unknown["pairs"]:
        assert pair["train_pdbs_surviving_p4"] == []
        assert pair["all_involved_train_pdbs_removed_by_p4"] is True
        assert pair["no_train_pdb_survives_p4"] is True

    seq = evidence["residual_sequence_similarity_audit"]
    prov = seq["mmseqs_search_provenance"]
    assert prov["schema"] == "v2_provenance_bound"
    assert prov["provenance"]["query_fasta_sha256"]
    assert prov["provenance"]["target_fasta_sha256"]
    assert prov["provenance"]["params"]["threads"] == 2
    assert seq["unmapped_query_id_count"] == 0
    assert seq["unmapped_target_id_count"] == 0
    assert seq["pooled"]["any_local_ge_0_30"]["train_pdbs_hit"] == 3733
    assert seq["pooled"]["domain_ge_0_30_aln_ge_50"][
        "train_pdbs_hit"
    ] == 1551
    assert seq["pooled"]["high_domain_ge_0_50_aln_ge_50"][
        "train_pdbs_hit"
    ] == 87
    assert seq["pooled"]["near_span_ge_0_30_max_cov_ge_0_50"][
        "train_pdbs_hit"
    ] == 222
    for cohort in (
        "CASF-85",
        "PoseBusters-120",
        "PB-Unseen-100",
        "Sealed-R3-180",
        "Sealed-R4-Drug-120",
    ):
        assert cohort in seq["per_cohort"]
        assert seq["per_cohort"][cohort][
            "domain_ge_0_30_aln_ge_50"
        ]["train_pdbs_hit"] > 0

    ligand = evidence["residual_ligand_scaffold_overlap_audit"]
    assert ligand["train_complex_count"] == 3744
    assert ligand["train_ligand_coverage"]["status_ok"] == 3744
    assert ligand["train_ligand_coverage"]["unknown_count"] == 0
    pooled_lig = ligand["pooled"]["overlap"]
    assert pooled_lig["train_pdbs_overlapping"] == {
        "exact_canonical_smiles": 100,
        "exact_inchikey": 141,
        "ecfp4_ge_0_85": 251,
        "ecfp4_ge_0_70": 482,
        "exact_murcko_scaffold": 1136,
    }
    assert pooled_lig["any_ligand_overlap_train_pdbs"] == 1293
    assert pooled_lig["p5a_ligand_union_train_pdbs"] == 251
    for cohort in (
        "CASF-85",
        "PoseBusters-120",
        "PB-Unseen-100",
        "Sealed-R3-180",
        "Sealed-R4-Drug-120",
    ):
        assert ligand["eval_ligand_coverage_by_cohort"][cohort][
            "unknown_count"
        ] == 0
        assert cohort in ligand["per_cohort"]

    policies = evidence["p4_vs_p5_candidate_policy_comparison"]
    expected_survivors = {
        "P4": 3744,
        "P5a": 3493,
        "P5b": 3413,
        "P5c": 2062,
    }
    for name, count in expected_survivors.items():
        pol = policies["policies"][name]
        assert pol["surviving_complex_count"] == count
    assert policies["policies"]["P4"]["unique_sequences"] == 2615
    assert policies["policies"]["P4"]["mmseqs2_clusters"][
        "cluster_count"
    ] == 1509
    assert policies["policies"]["P4"]["unique_ligands_inchikey"] == 2356
    assert policies["policies"]["P4"]["unique_murcko_scaffolds"] == 1310
    assert policies["policies"]["P5c"]["unique_sequences"] == 1415
    assert policies["policies"]["P5c"]["mmseqs2_clusters"][
        "cluster_count"
    ] == 899
    mono = policies["monotonicity"]
    assert mono["P4_ge_P5a_ge_P5b_ge_P5c"] is True
    assert mono["all_monotonicity_checks_pass"] is True
    assert all(policies["p4_reproduction_checks"].values())

    p5b = evidence["p5b_residual_leakage_deep_audit"]
    assert p5b["P5B_ZERO_LEAKAGE_CERTIFIED"] is False
    assert p5b["STAGE2_TRAINING_AUTHORIZED"] is False
    assert p5b["policy"] == "P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50"
    assert p5b["p5b_survivor_count"] == 3413
    assert p5b["p5b_removed_from_p4_count"] == 331
    assert p5b["p5b_survival_percent_of_total_train"] == 79.9485
    assert p5b["total_train_complex_count"] == 4269
    assert p5b["p5b_survivor_pdb_ids_sha256"] == (
        policies["policies"]["P5b"]["surviving_pdb_ids_sha256"]
    )
    ctx = p5b["policy_context"]
    assert ctx["surviving_complex_count"] == 3413
    assert ctx["removed_from_p4_count"] == 331
    assert ctx["unique_sequences"] == 2350
    assert ctx["mmseqs2_cluster_count"] == 1375
    assert ctx["unique_ligands_canonical_smiles"] == 2266
    assert ctx["unique_ligands_inchikey"] == 2243
    assert ctx["unique_murcko_scaffolds"] == 1270
    zero_keys = (
        "exact_pdb_overlap",
        "exact_canonical_smiles",
        "exact_inchikey",
        "ligand_ecfp4_ge_0_85",
        "sequence_high_domain_ge_0_50_aln_ge_50",
        "unknown_role_train_pdbs",
    )
    zero_scopes = [
        ("pooled", p5b["pooled"]["zero_leakage_channels"]),
        *[
            (
                cohort,
                p5b["per_cohort"][cohort]["zero_leakage_channels"],
            )
            for cohort in (
                "CASF-85",
                "PoseBusters-120",
                "PB-Unseen-100",
                "Sealed-R3-180",
                "Sealed-R4-Drug-120",
            )
        ],
    ]
    for label, block in zero_scopes:
        for key in zero_keys:
            assert block[key] == 0, (label, key)
        assert block["all_zero_verified"] is True, label
    assert p5b["zero_leakage_channels_verified_all_scopes"] is True
    assert p5b["residual_channels_present_on_p5b_survivors"] is True
    assert p5b["pooled"]["remaining_residual_channels"] == {
        "ligand_ecfp4_in_0_70_0_85": 229,
        "ligand_exact_nonempty_murcko_scaffold": 942,
        "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": 1351,
        "sequence_near_span_ge_0_30_max_cov_ge_0_50": 188,
        "sequence_any_local_ge_0_30": 3405,
    }
    expected_p5b_residual_per_cohort = {
        "CASF-85": {
            "ligand_ecfp4_in_0_70_0_85": 0,
            "ligand_exact_nonempty_murcko_scaffold": 423,
            "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": 165,
            "sequence_near_span_ge_0_30_max_cov_ge_0_50": 48,
            "sequence_any_local_ge_0_30": 2171,
        },
        "PoseBusters-120": {
            "ligand_ecfp4_in_0_70_0_85": 86,
            "ligand_exact_nonempty_murcko_scaffold": 589,
            "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": 597,
            "sequence_near_span_ge_0_30_max_cov_ge_0_50": 122,
            "sequence_any_local_ge_0_30": 3185,
        },
        "PB-Unseen-100": {
            "ligand_ecfp4_in_0_70_0_85": 131,
            "ligand_exact_nonempty_murcko_scaffold": 650,
            "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": 566,
            "sequence_near_span_ge_0_30_max_cov_ge_0_50": 91,
            "sequence_any_local_ge_0_30": 3099,
        },
        "Sealed-R3-180": {
            "ligand_ecfp4_in_0_70_0_85": 65,
            "ligand_exact_nonempty_murcko_scaffold": 675,
            "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": 445,
            "sequence_near_span_ge_0_30_max_cov_ge_0_50": 39,
            "sequence_any_local_ge_0_30": 3126,
        },
        "Sealed-R4-Drug-120": {
            "ligand_ecfp4_in_0_70_0_85": 17,
            "ligand_exact_nonempty_murcko_scaffold": 246,
            "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": 379,
            "sequence_near_span_ge_0_30_max_cov_ge_0_50": 107,
            "sequence_any_local_ge_0_30": 2818,
        },
    }
    for cohort, expected in expected_p5b_residual_per_cohort.items():
        assert p5b["per_cohort"][cohort][
            "remaining_residual_channels"
        ] == expected, cohort
    assert len(p5b["certification_blockers"]) == 5
    assert "Lock-1" in p5b["priority_clean_training_candidate_status"]
    assert (
        "bidirectional"
        in p5b["priority_clean_training_candidate_status"]
    )
    assert (
        "cross-leakage audit"
        in p5b["priority_clean_training_candidate_status"]
    )

    verdict = evidence["verdict"]
    assert verdict["P4_ZERO_LEAKAGE_CERTIFIED"] is False
    assert verdict["P5B_ZERO_LEAKAGE_CERTIFIED"] is False
    assert verdict["p5b_priority_clean_training_candidate"] is True
    assert verdict[
        "p5b_pending_lock1_freeze_and_bidirectional_cross_leakage_audit"
    ] is True
    assert verdict["p5b_survivor_count"] == 3413
    assert verdict["STAGE2_TRAINING_AUTHORIZED"] is False
    assert verdict["G4_STATUS"] == "BLOCKED"
    assert verdict["G6_STATUS"] == "BLOCKED"
    assert verdict["locked_v1_exists"] is False
    assert verdict["vault_sealed"] is False
    assert verdict["residual_channel_counts_on_p4_survivors"][
        "ligand_any_audited_channel_union_train_pdbs"
    ] == 1293
    assert verdict["residual_channel_counts_on_p4_survivors"][
        "sequence_domain_ge_0_30_aln_ge_50_train_pdbs"
    ] == 1551
    assert (
        "Sealed-R5 Lock-1" in verdict["training_boundary_note"]
        and "cross-checked" in verdict["training_boundary_note"]
    )

    md = EVIDENCE_MD.read_text(encoding="utf-8")
    for phrase in (
        "P4_ZERO_LEAKAGE_CERTIFIED = `False`",
        "P5B_ZERO_LEAKAGE_CERTIFIED = `False`",
        "STAGE2_TRAINING_AUTHORIZED = `False`",
        "Unknown-chain-role span pairs: **15**",
        "surviving P4",
        "P4(3744) >= P5a(3493) >= P5b(3413) >= P5c(2062)",
        "`P5c_LIGAND_OR_BROAD_DOMAIN_0_30_50`",
        "## 6. P5b Residual-Leakage Deep Audit (3,413 Survivors)",
        "### 6.1 Zero-Leakage Channel Verification",
        "### 6.2 Remaining Residual Leakage Channels on P5b Survivors",
        "| **Pooled 5 cohorts** | 0 | 0 | 0 | 0 | 0 | 0 | True |",
        "| **Pooled 5 cohorts** | 229 | 942 | 1351 | 188 | 3405 |",
        "| CASF-85 | 0 | 423 | 165 | 48 | 2171 |",
        "| PoseBusters-120 | 86 | 589 | 597 | 122 | 3185 |",
        "| PB-Unseen-100 | 131 | 650 | 566 | 91 | 3099 |",
        "| Sealed-R3-180 | 65 | 675 | 445 | 39 | 3126 |",
        "| Sealed-R4-Drug-120 | 17 | 246 | 379 | 107 | 2818 |",
        "Priority clean training candidate status:",
        "no_true_ligand_ccd_selected",
        "docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md",
    ):
        assert phrase in md, f"missing Markdown phrase: {phrase!r}"


# ---------------------------------------------------------------------------
# Local-cache integration tests (skip cleanly on CI when caches absent)
# ---------------------------------------------------------------------------


def test_locked_v1_absent_guard(tmp_path, monkeypatch):
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        synthetic_readonly_post_sealing_vault,
    )

    isolated_vault = make_isolated_pre_sealing_vault(tmp_path)
    assert (isolated_vault / "locked_v1").exists() is False
    module = _load_module()
    monkeypatch.setattr(module, "VAULT_ROOT", isolated_vault)
    guard = module.verify_non_sealing_guard()
    assert guard["locked_v1_exists"] is False
    with synthetic_readonly_post_sealing_vault(tmp_path) as (post_vault, _):
        monkeypatch.setattr(module, "VAULT_ROOT", post_vault)
        with pytest.raises(RuntimeError, match="locked_v1"):
            module.verify_non_sealing_guard()


def test_local_frozen_inputs_provenance_matches_evidence():
    local_paths = {
        "stage1_5_train_purge_script": MODULE_PATH.parent
        / "step11_stage1_5_train_purge_and_g6_union.py",
        "train_r3_manifest": Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/"
            "train_r3_manifest.json"
        ),
        "rr7_full_3d_audit_detail": Path(
            "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/"
            "step11_stage1_4/w2_rr7_full_3d_audit_detail.json"
        ),
        "part_a_r35_purge_analysis": Path(
            "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis/"
            "part_a_r35_purge_analysis.json"
        ),
        "canonical_r35_rr7_cases": Path(
            "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/"
            "canonical_r35_rr7_cases.json"
        ),
        "protected_reference_sequences": Path(
            "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/"
            "g6_diversity/analysis/protected_reference_sequences.json"
        ),
        "mmseqs2_binary_15_6f452": Path(
            "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/"
            "mmseqs"
        ),
    }
    missing = [str(p) for p in local_paths.values() if not p.is_file()]
    if missing:
        pytest.skip(
            "local frozen Stage 1.4/1.5 caches absent (CI-safe skip): "
            f"{missing[:3]}"
        )
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    recorded = evidence["input_provenance"]["primary_inputs"]
    for key, path in local_paths.items():
        assert recorded[key]["sha256"] == _sha256_file(path), key
        assert recorded[key]["bytes"] == path.stat().st_size, key
    # Optional extra checks when the Stage 1.5 cached analysis is present.
    part_a = json.loads(
        local_paths["part_a_r35_purge_analysis"].read_text(encoding="utf-8")
    )
    p4 = part_a["policy_metrics"]["P4_FULL_POLYMER_597"]
    assert p4["removed_complex_count"] == 525
    assert p4["surviving_complex_count"] == 3744
    assert p4["percent_retained"] == 87.702


def test_local_eval_manifest_and_cache_provenance_optional():
    manifest_paths = [
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/"
            "stage2/casf85_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/"
            "stage2/posebusters_ext_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r2/"
            "round2/pb_unseen_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/"
            "sealed_r3_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "sealed_r4_drug_manifest.json"
        ),
    ]
    prior_cohorts = Path(
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/prior_cohorts.json"
    )
    prior_metadata = Path(
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/"
        "prior_rcsb_metadata.json"
    )
    missing = [
        str(p)
        for p in [*manifest_paths, prior_cohorts, prior_metadata]
        if not p.is_file()
    ]
    if missing:
        pytest.skip(f"local eval caches absent (CI-safe skip): {missing[:2]}")
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    extra = evidence["input_provenance"]["extra_inputs"]
    for key, path in (
        ("prior_cohorts_cache", prior_cohorts),
        ("prior_rcsb_metadata_cache", prior_metadata),
    ):
        assert extra[key]["sha256"] == _sha256_file(path)
    for cohort, path in zip(
        (
            "CASF-85",
            "PoseBusters-120",
            "PB-Unseen-100",
            "Sealed-R3-180",
            "Sealed-R4-Drug-120",
        ),
        manifest_paths,
    ):
        rec = extra[f"eval_manifest::{cohort}"]
        assert rec["sha256"] == _sha256_file(path), cohort


def test_local_audit_recompute_matches_committed_evidence(monkeypatch, tmp_path):
    from tests.unit._vault_test_fixtures import make_isolated_pre_sealing_vault

    required = [
        MODULE_PATH.parent / "step11_stage1_5_train_purge_and_g6_union.py",
        Path(
            "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/"
            "step11_stage1_4/w2_rr7_full_3d_audit_detail.json"
        ),
        Path(
            "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis/"
            "part_a_r35_purge_analysis.json"
        ),
        Path(
            "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/"
            "canonical_r35_rr7_cases.json"
        ),
        Path(
            "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/"
            "g6_diversity/analysis/protected_reference_sequences.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/"
            "train_r3_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/"
            "stage2/casf85_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/"
            "stage2/posebusters_ext_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r2/"
            "round2/pb_unseen_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/"
            "sealed_r3_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "sealed_r4_drug_manifest.json"
        ),
        Path(
            "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/"
            "prior_cohorts.json"
        ),
        Path(
            "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/"
            "prior_rcsb_metadata.json"
        ),
        Path(
            "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/"
            "mmseqs"
        ),
    ]
    missing = [str(p) for p in required if not p.is_file()]
    if missing:
        pytest.skip(
            f"local frozen audit caches absent (CI-safe skip): {missing[:3]}"
        )
    module = _load_module()
    # A cache miss in the normal builder can unlink outputs and run MMseqs2.
    # Replay requires byte-identical FASTAs and existing bound searches only.
    def verify_fasta(path, records):
        if not path.is_file():
            pytest.skip(f"local FASTA absent: {path}")
        expected = "".join(f">{i}\n{seq.strip().upper()}\n" for i, seq in records)
        digest = hashlib.sha256(expected.encode()).hexdigest()
        assert digest == module.sha256_file(path)
        return digest

    def cached_search(query, target, output, meta_path, tmp_dir, params, *, force):
        assert force is False
        if not output.is_file() or not meta_path.is_file():
            pytest.skip(f"local search cache absent: {output}")
        binding = module.compute_provenance_binding(query, target, params)
        valid, reason = module.validate_provenance_cache(meta_path, output, binding)
        assert valid, reason
        meta = module.read_json(meta_path)
        assert meta["output_path"] == str(output)
        assert meta["returncode"] == 0
        return {**meta, "cache_hit": True, "cache_reason": reason}

    monkeypatch.setattr(module, "VAULT_ROOT", make_isolated_pre_sealing_vault(tmp_path))
    monkeypatch.setattr(module, "write_fasta", verify_fasta)
    monkeypatch.setattr(module, "ensure_provenance_bound_search", cached_search)
    evidence = module.build_audit_evidence(force_search=False)
    committed = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    # Compare deterministic content (exclude generated_at_utc).
    for key in (
        "schema_id",
        "stage",
        "base_commit",
        "branch",
        "version",
        "claim_flags",
        "G4_STATUS",
        "G6_STATUS",
        "STAGE2_TRAINING_AUTHORIZED",
        "locked_v1_exists",
        "vault_sealed",
        "p4_baseline_verification",
        "unknown_chain_role_pair_dissection",
        "residual_ligand_scaffold_overlap_audit",
        "residual_sequence_similarity_audit",
        "p4_vs_p5_candidate_policy_comparison",
        "p5b_residual_leakage_deep_audit",
        "verdict",
    ):
        if key == "residual_sequence_similarity_audit":
            ev = {
                k: v
                for k, v in evidence[key].items()
                if k != "mmseqs_search_provenance"
            }
            cm = {
                k: v
                for k, v in committed[key].items()
                if k != "mmseqs_search_provenance"
            }
            assert ev == cm, key
        elif key == "p4_vs_p5_candidate_policy_comparison":
            ev = {
                k: v
                for k, v in evidence[key].items()
                if k != "p4_self_cluster_reproduction"
            }
            cm = {
                k: v
                for k, v in committed[key].items()
                if k != "p4_self_cluster_reproduction"
            }
            assert ev == cm, key
        else:
            assert evidence[key] == committed[key], key


def test_sequence_summary_restricts_eval_pdbs_hit_to_current_cohort() -> None:
    """PR #655 Codex P2: shared eval sequences must not inflate per-cohort eval_pdbs_hit."""
    audit = _load_module()
    hits = [
        {
            "query": "tr_1",
            "target": "ev_shared",
            "fident": 0.45,
            "alnlen": 60,
            "qlen": 120,
            "tlen": 120,
            "qstart": 1,
            "qend": 60,
            "tstart": 1,
            "tend": 60,
        }
    ]
    train_seq_to_pdbs = {"tr_1": {"t001"}}
    eval_seq_to_cohorts = {"ev_shared": {"CASF-85", "PoseBusters-120"}}
    eval_seq_to_pdbs = {"ev_shared": {"e_casf1", "e_pb1", "e_pb2"}}
    eval_seq_to_cohort_pdbs = {
        "ev_shared": {
            "CASF-85": {"e_casf1"},
            "PoseBusters-120": {"e_pb1", "e_pb2"},
        }
    }
    summary, _ = audit.compute_sequence_similarity_summary(
        hits,
        train_seq_to_pdbs,
        eval_seq_to_cohorts,
        eval_seq_to_pdbs,
        ("CASF-85", "PoseBusters-120"),
        eval_seq_to_cohort_pdbs=eval_seq_to_cohort_pdbs,
    )
    assert summary["pooled"]["any_local_ge_0_30"]["eval_pdbs_hit"] == 3
    assert summary["per_cohort"]["CASF-85"]["any_local_ge_0_30"]["eval_pdbs_hit"] == 1
    assert summary["per_cohort"]["PoseBusters-120"]["any_local_ge_0_30"]["eval_pdbs_hit"] == 2


def test_committed_w3_eval_pdbs_hit_never_exceeds_cohort_size() -> None:
    """Committed per-cohort sequence eval_pdbs_hit must never exceed cohort cardinality."""
    committed = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    cohort_sizes = {
        "CASF-85": 85,
        "PoseBusters-120": 120,
        "PB-Unseen-100": 100,
        "Sealed-R3-180": 180,
        "Sealed-R4-Drug-120": 120,
    }
    per_cohort = committed["residual_sequence_similarity_audit"]["per_cohort"]
    for cohort, max_size in cohort_sizes.items():
        for metric, stats in per_cohort[cohort].items():
            assert stats["eval_pdbs_hit"] <= max_size, (
                f"{cohort}/{metric} eval_pdbs_hit={stats['eval_pdbs_hit']} > {max_size}"
            )
