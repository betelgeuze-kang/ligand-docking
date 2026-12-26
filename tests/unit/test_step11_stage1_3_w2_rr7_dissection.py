"""Step 11 Stage 1.3 W2 RR7 chain dissection tests (fast synthetic + evidence)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import step11_sequence_alignment_core as core  # noqa: E402
import step11_stage1_3_rr7_chain_dissection as dissection  # noqa: E402

EVIDENCE_JSON = (
    ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage1_3_w2_rr7_chain_dissection.json"
)
EVIDENCE_MD = EVIDENCE_JSON.with_suffix(".md")
CLAIM_KEYS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)


def test_module_imports_zero_torch_and_claim_flags_false() -> None:
    code = (
        "import importlib.util, sys\n"
        "sys.modules['torch'] = None\n"
        "sys.modules['rdkit'] = None\n"
        f"sys.path.insert(0, {str(BENCH_DIR)!r})\n"
        "import step11_stage1_3_rr7_chain_dissection as mod\n"
        "assert sys.modules.get('torch') is None\n"
        "assert sys.modules.get('rdkit') is None\n"
        "assert mod.SCHEMA_ID == "
        "'betelgeuze.step11_stage1_3_w2_rr7_chain_dissection/1.0.0'\n"
        "assert mod.STAGE == 'STEP11_STAGE1_3_RESEARCH_DISCOVERY'\n"
        "assert mod.BASE_COMMIT == "
        "'f4b84b921b06f3055a52f00f2e69fcf03e220ed2'\n"
        "assert mod.CLAIM_FLAGS == {'claim_safe': False, "
        "'calibrated': False, 'scientifically_validated': False, "
        "'scientific_validity_green': False, "
        "'product_qualified': False}\n"
        "assert callable(mod.build_complete_dissection)\n"
        "print('OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(ROOT),
        },
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "OK"
    assert all(value is False for value in dissection.CLAIM_FLAGS.values())
    assert set(dissection.CLAIM_FLAGS) == set(CLAIM_KEYS)


def _write_synthetic_complex_pdb(path: Path) -> None:
    lines = [
        "ATOM      1  N   ALA A   1       0.000   0.000   1.000  1.00 20.00           N",
        "ATOM      2  CA  ALA A   1       1.000   0.000   1.000  1.00 20.00           C",
        "ATOM      3  C   ALA A   1       2.000   0.000   1.000  1.00 20.00           C",
        "ATOM      4  O   ALA A   1       3.000   0.000   1.000  1.00 20.00           O",
        "ATOM      5  N   GLY B   1      30.000   0.000   0.000  1.00 20.00           N",
        "ATOM      6  CA  GLY B   1      31.000   0.000   0.000  1.00 20.00           C",
        "ATOM      7  C   GLY B   1      32.000   0.000   0.000  1.00 20.00           C",
        "ATOM      8  O   GLY B   1      33.000   0.000   0.000  1.00 20.00           O",
        "HETATM    9  C   LIG L   1       0.000   0.000   0.000  1.00 20.00           C",
        "END",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_synthetic_3d_structure_binding_vs_auxiliary_chains(
    tmp_path: Path,
) -> None:
    import gemmi

    pdb_path = tmp_path / "synthetic_complex.pdb"
    _write_synthetic_complex_pdb(pdb_path)
    structure = gemmi.read_structure(str(pdb_path))
    structure.setup_entities()
    model = structure[0]
    chains = {chain.name: chain for chain in model}
    ligand_coords = [(0.0, 0.0, 0.0)]
    binding_info = dissection.classify_structure_chain_contacts(
        chains["A"], ligand_coords
    )
    auxiliary_info = dissection.classify_structure_chain_contacts(
        chains["B"], ligand_coords
    )
    assert binding_info["ligand_contacting"] is True
    assert binding_info["contact_residue_count"] == 1
    assert binding_info["contact_positions"] == [0]
    assert binding_info["chain_sequence"] == "A"
    assert auxiliary_info["ligand_contacting"] is False
    assert auxiliary_info["contact_residue_count"] == 0
    assert auxiliary_info["contact_positions"] == []
    assert auxiliary_info["chain_sequence"] == "G"

    obs_binding = [
        {
            "ligand_contacting": binding_info["ligand_contacting"],
            "contact_positions": binding_info["contact_positions"],
        }
    ]
    obs_auxiliary = [
        {
            "ligand_contacting": auxiliary_info["ligand_contacting"],
            "contact_positions": auxiliary_info["contact_positions"],
        }
    ]
    assert (
        dissection.classify_role_from_local_observations(obs_binding)
        == dissection.ROLE_BINDING
    )
    assert (
        dissection.classify_role_from_local_observations(obs_auxiliary)
        == dissection.ROLE_AUX
    )
    assert (
        dissection.classify_role_from_local_observations([])
        == dissection.ROLE_UNKNOWN
    )


def test_synthetic_m8_binding_binding_vs_auxiliary_auxiliary_matrix(
    tmp_path: Path,
) -> None:
    # Legacy align-12 layout: query,target,fident,alnlen,qlen,tlen,
    # qstart,qend,tstart,tend,evalue,bits
    m8_path = tmp_path / "synthetic_rr7.m8"
    m8_path.write_text(
        "\n".join(
            [
                "seq_train_bind\tseq_eval_bind\t0.95\t100\t100\t100\t1\t100\t1\t100\t1e-50\t200",
                "seq_train_aux\tseq_eval_aux\t0.90\t100\t100\t100\t1\t100\t1\t100\t1e-50\t180",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    hits = core.parse_mmseqs_file(
        m8_path, columns=core.LEGACY_ALIGN_COLUMNS
    )
    assert len(hits) == 2
    assert all(core.is_full_chain_hit(hit) for hit in hits)
    observations = {
        "train_bind": [{"ligand_contacting": True}],
        "eval_bind": [{"ligand_contacting": True}],
        "train_aux": [{"ligand_contacting": False}],
        "eval_aux": [{"ligand_contacting": False}],
    }
    result = dissection.build_role_matrix_from_hits(hits, observations)
    matrix = result["matrix"]
    assert matrix[dissection.ROLE_BINDING][dissection.ROLE_BINDING] == 1
    assert matrix[dissection.ROLE_AUX][dissection.ROLE_AUX] == 1
    assert result["total"] == 2
    assert result["symmetric_totals"]["BINDING_BINDING"] == 1
    assert result["symmetric_totals"]["AUXILIARY_AUXILIARY"] == 1
    assert result["symmetric_totals"][
        "BINDING_UNKNOWN_OR_UNKNOWN_BINDING"
    ] == 0


def test_pair_matrix_sum_conservation_597_and_611() -> None:
    matrix = dissection.empty_role_matrix()
    matrix[dissection.ROLE_BINDING][dissection.ROLE_BINDING] = 16
    matrix[dissection.ROLE_BINDING][dissection.ROLE_UNKNOWN] = 3
    matrix[dissection.ROLE_UNKNOWN][dissection.ROLE_BINDING] = 188
    matrix[dissection.ROLE_UNKNOWN][dissection.ROLE_UNKNOWN] = 390
    assert dissection.validate_pair_matrix_sum(matrix, 597) is True
    sym = dissection.symmetric_role_totals(matrix)
    assert sum(sym.values()) == 597
    assert sym["BINDING_BINDING"] == 16
    assert sym["BINDING_UNKNOWN_OR_UNKNOWN_BINDING"] == 191
    assert sym["UNKNOWN_UNKNOWN"] == 390
    bad = dissection.empty_role_matrix()
    bad[dissection.ROLE_UNKNOWN][dissection.ROLE_UNKNOWN] = 596
    with pytest.raises(ValueError):
        dissection.validate_pair_matrix_sum(bad, 597)

    if not EVIDENCE_JSON.is_file():
        pytest.skip("evidence JSON absent before evidence commit")
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    assert dissection.validate_pair_matrix_sum(
        evidence["chain_role_matrix_597"]["matrix"], 597
    )
    assert dissection.validate_pair_matrix_sum(
        evidence["chain_role_matrix_611"]["matrix"], 611
    )
    assert evidence["chain_role_matrix_597"]["total"] == 597
    assert evidence["chain_role_matrix_611"]["total"] == 611


def test_binding_site_identity_and_ligand_metrics_pure() -> None:
    same = dissection.binding_site_contact_identity(
        "ACDEFGHIK", [0, 1, 2], "ACDEFGHIK", [0, 1, 2]
    )
    assert same["auditable"] is True
    assert same["union_contact_identity"] == 1.0
    swapped = dissection.binding_site_contact_identity(
        "ACDEFGHIK", [0, 1, 2], "ACXEFGHIK", [0, 1, 2]
    )
    assert swapped["union_contact_identity"] == pytest.approx(2 / 3)
    assert swapped["query_contact_identity"] == pytest.approx(2 / 3)

    desc_a = {
        "ccd": "AAA",
        "name": "LIGAND_A",
        "inchikey": "AAAAAAAAAAAAAA-AAAAAAAAAA-N",
        "canonical_smiles": "CCO",
        "morgan_ecfp4_hex": "ff",
    }
    desc_b = {
        "ccd": "AAA",
        "name": "LIGAND_A",
        "inchikey": "AAAAAAAAAAAAAA-AAAAAAAAAA-N",
        "canonical_smiles": "CCO",
        "morgan_ecfp4_hex": "f7",
    }
    metrics = dissection.ligand_pair_metrics([desc_a], [desc_b])
    assert metrics["exact_inchikey_match"] is True
    assert metrics["exact_canonical_smiles_match"] is True
    assert metrics["max_ecfp4_tanimoto"] == pytest.approx(7 / 8)
    assert metrics["ecfp4_ge_0_85"] is True
    desc_c = {
        "ccd": "BBB",
        "name": "LIGAND_B",
        "inchikey": "BBBBBBBBBBBBBB-BBBBBBBBBB-N",
        "canonical_smiles": "CCN",
        "morgan_ecfp4_hex": "0f",
    }
    none_metrics = dissection.ligand_pair_metrics([desc_c], [desc_b])
    assert none_metrics["exact_inchikey_match"] is False
    assert none_metrics["exact_canonical_smiles_match"] is False
    assert none_metrics["ecfp4_ge_0_85"] is False


def test_evidence_schema_sizes_claim_flags_and_matrix_conservation() -> None:
    if not EVIDENCE_JSON.is_file() or not EVIDENCE_MD.is_file():
        pytest.skip("evidence files absent before evidence commit")
    raw_bytes = EVIDENCE_JSON.read_bytes()
    md_bytes = EVIDENCE_MD.read_bytes()
    assert len(raw_bytes) < 2 * 1024 * 1024
    assert len(md_bytes) < 2 * 1024 * 1024
    evidence = json.loads(raw_bytes.decode("utf-8"))
    required_top = {
        "schema",
        "stage",
        "worker",
        "branch",
        "base_commit",
        "worker_commit_sha",
        "claim_flags",
        "raw_m8",
        "exact_counts",
        "cohort_mapping",
        "local_3d_chain_role_classification",
        "chain_role_matrix_597",
        "chain_role_matrix_611",
        "sequence_clusters",
        "unknowns_and_reproducibility",
        "day0_multimodal_audit",
        "legacy_audit_reconciliation",
        "RR7_ROOT_CAUSE_STATUS",
        "root_cause_status_detail",
        "limitations_and_unknowns",
        "input_paths_sha256",
        "zero_gpu_torch_docking_runs",
    }
    assert required_top <= set(evidence)
    assert evidence["schema"] == dissection.SCHEMA_ID
    assert evidence["stage"] == "STEP11_STAGE1_3_RESEARCH_DISCOVERY"
    assert evidence["base_commit"] == dissection.BASE_COMMIT
    assert evidence["worker_commit_sha"]
    assert evidence["claim_flags"] == dissection.CLAIM_FLAGS
    for key in CLAIM_KEYS:
        assert evidence[key] is False
    assert all(value is False for value in dissection.CLAIM_FLAGS.values())

    assert (
        evidence["raw_m8"]["sha256_actual"]
        == "dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd"
    )
    assert evidence["raw_m8"]["sha256_matches_expected"] is True
    assert evidence["raw_m8"]["unchanged_read_only_parse"] is True
    counts = evidence["exact_counts"]
    assert counts["total_hits"] == 73041
    assert counts["local_fident_ge_0_30"] == 54559
    assert counts["span_full_chain_ge_0_30_cov_0_80"] == 597
    assert counts["legacy_alnlen_full_chain_ge_0_30_cov_0_80"] == 611
    assert counts["identical_sequence_hash_hits"] == 31
    assert counts["gap_inflated_legacy_full"] == 63
    assert evidence["chain_role_matrix_597"]["matrix_sum_conserved"] is True
    assert evidence["chain_role_matrix_611"]["matrix_sum_conserved"] is True
    assert dissection.validate_pair_matrix_sum(
        evidence["chain_role_matrix_597"]["matrix"], 597
    )
    assert dissection.validate_pair_matrix_sum(
        evidence["chain_role_matrix_611"]["matrix"], 611
    )
    day0 = evidence["day0_multimodal_audit"]
    assert day0["denominators"]["span_pairs_total"] == 597
    assert day0["denominators"][
        "sequence_pairs_both_sides_local_binding_chain_3d_auditable"
    ] == 16
    assert day0["denominators"][
        "sequence_pairs_missing_or_unknown_for_audit"
    ] == 581
    assert day0["sequence_pair_level_counts"]["exact_inchikey"] == 7
    assert day0["sequence_pair_level_counts"][
        "binding_site_contact_identity_ge_0_40"
    ] == 14
    assert evidence["RR7_ROOT_CAUSE_STATUS"] in {
        "UNRESOLVED_MISSING_3D",
        "BINDING_BINDING_TRUE_LEAK_DOMINANT",
        "AUXILIARY_CHAIN_CONFOUND_DOMINANT",
        "MIXED",
    }
    support = evidence["root_cause_status_detail"][
        "exact_supporting_counts"
    ]
    assert support["span_pairs_total"] == 597
    assert support["binding_binding_pairs"] == 16
    assert support["unknown_unknown_pairs"] == 390
    assert support["pairs_with_any_unknown_3d_side"] == 581
    assert evidence["RR7_ROOT_CAUSE_STATUS"] == "UNRESOLVED_MISSING_3D"
    assert "chain_sequence" not in raw_bytes.decode("utf-8")
def test_legacy_reference_reconstruction_304_and_0299401_repro() -> None:
    from Bio.Align import PairwiseAligner

    required_local_paths = (
        dissection.PRIOR_METADATA_DIR,
        dissection.TRAIN_R3_MANIFEST,
        dissection.SEALED_R3_MANIFEST,
        dissection.HOLDOUT_REF_INDEX,
        dissection.PB120_MANIFEST,
        dissection.PB_UNSEEN_MANIFEST,
    )
    if (
        not dissection.PRIOR_METADATA_DIR.is_dir()
        or not any(dissection.PRIOR_METADATA_DIR.glob("*.json"))
        or any(
            not Path(path).is_file()
            for path in required_local_paths[1:]
        )
    ):
        pytest.skip(
            "local prior metadata cache or manifests not present"
        )
    prior_entries = dissection.load_chunk_entries(
        dissection.PRIOR_METADATA_DIR
    )
    recon = dissection.reconstruct_legacy_reference_sequences(prior_entries)
    assert recon["reconstructed_ref_sequence_count"] == 304
    assert recon["casf285_flattened_unique_sequence_count"] == 184
    assert recon["sealed_r3_new_sequence_added_count"] == 120
    assert recon["posebusters308_sequence_cache_key_count"] == 308
    assert recon["pb120_pbunseen_matching_sequence_cache_key_count"] == 0
    assert recon["pb_sequence_keys_match_bare_pdb_ids"] is False
    ref_sequences = recon["_raw_ref_sequences"]
    assert len(ref_sequences) == 304

    train_manifest = dissection.load_json(
        dissection.TRAIN_R3_MANIFEST, {}
    )
    cases = train_manifest.get("cases", [])
    case_5i5p = next(
        c for c in cases if str(c.get("pdb_id", "")).lower() == "5i5p"
    )
    assert case_5i5p["max_eval_seq_identity"] == 0.299401
    best = case_5i5p["best_eval_seq_match"]
    assert best["ref_index"] == 262
    assert best["ref_len"] == 167
    ref_seq = ref_sequences[best["ref_index"]]
    assert len(ref_seq) == best["ref_len"]
    entry = prior_entries["5i5p"]
    candidate_seq = None
    for pe in entry.get("polymer_entities", []):
        seq = dissection.normalize_sequence(pe.get("sequence") or "")
        if len(seq) == best["candidate_len"]:
            candidate_seq = seq
            break
    assert candidate_seq is not None
    aligner = PairwiseAligner()
    aligner.mode = "global"
    aligner.match_score = 2
    aligner.mismatch_score = -1
    aligner.open_gap_score = -10
    aligner.extend_gap_score = -0.5
    alignment = aligner.align(candidate_seq, ref_seq)[0]
    identity = alignment.counts().identities / min(
        len(candidate_seq), len(ref_seq)
    )
    assert round(identity, 6) == 0.299401

    # 3akm vs 1tow: global identity >0.30 but zero shared 4-mers.
    seq_3akm = dissection.normalize_sequence(
        prior_entries["3akm"]["polymer_entities"][0]["sequence"]
    )
    seq_1tow = dissection.normalize_sequence(
        prior_entries["1tow"]["polymer_entities"][0]["sequence"]
    )
    k1 = {seq_3akm[i : i + 4] for i in range(len(seq_3akm) - 3)}
    k2 = {seq_1tow[i : i + 4] for i in range(len(seq_1tow) - 3)}
    assert len(k1 & k2) == 0
    global_id = aligner.align(seq_3akm, seq_1tow)[0].counts().identities / min(
        len(seq_3akm), len(seq_1tow)
    )
    assert round(global_id, 6) == 0.328244


def test_role_matrix_scopes_shared_sequence_observations_to_train_and_eval_cohorts() -> None:
    """PR #654 Codex P2: shared sequence auxiliary in train + binding in eval must classify as AUX__BINDING, not BINDING__BINDING."""
    shared_hash = "h_shared_seq"
    hits = [
        {
            "query": f"seq_{shared_hash}",
            "target": f"seq_{shared_hash}",
            "fident": 1.0,
            "query_span_coverage": 1.0,
            "target_span_coverage": 1.0,
        }
    ]
    observations_by_sequence = {
        shared_hash: [
            {
                "structure_key": "train_src|1trn",
                "source": "train_src",
                "pdb_id": "1trn",
                "chain": "A",
                "status": "parsed",
                "ligand_contacting": False,
            },
            {
                "structure_key": "eval_src|2evl",
                "source": "eval_src",
                "pdb_id": "2evl",
                "chain": "B",
                "status": "parsed",
                "ligand_contacting": True,
            },
        ]
    }
    local_structures_v14 = {
        "train_src|1trn": {
            "pdb_in_train_cohort": True,
            "pdb_in_eval_cohort": False,
        },
        "eval_src|2evl": {
            "pdb_in_train_cohort": False,
            "pdb_in_eval_cohort": True,
        },
    }
    local_structures_v13 = {
        "train_src|1trn": {
            "pdb_in_train_cohort_pdb_set": True,
            "pdb_in_eval_cohort_pdb_set": False,
        },
        "eval_src|2evl": {
            "pdb_in_train_cohort_pdb_set": False,
            "pdb_in_eval_cohort_pdb_set": True,
        },
    }
    for local_structs in (local_structures_v14, local_structures_v13):
        bm = dissection.build_role_matrix_from_hits(
            hits,
            observations_by_sequence,
            local_structures=local_structs,
        )
        assert bm["matrix"][dissection.ROLE_AUX][dissection.ROLE_BINDING] == 1
        assert bm["matrix"][dissection.ROLE_BINDING][dissection.ROLE_BINDING] == 0
        assert bm["pair_rows"][0]["cell"] == (
            f"{dissection.ROLE_AUX}__{dissection.ROLE_BINDING}"
        )

        analyzed = dissection.analyze_pair_matrices_and_expansion(
            span_hits=hits,
            legacy_hits=hits,
            observations_by_sequence=observations_by_sequence,
            local_structures=local_structs,
            metadata_occurrences={
                "train": {shared_hash: [{"pdb_id": "1trn", "chain": "A"}]},
                "eval": {shared_hash: [{"pdb_id": "2evl", "chain": "B"}]},
            },
            clusters={
                "sequence_to_cluster": {shared_hash: "c0"},
                "cluster_members": {"c0": [shared_hash]},
            },
            expected_span_total=1,
            expected_legacy_total=1,
        )
        span_res = analyzed["span_597"]
        assert span_res["matrix"][dissection.ROLE_AUX][dissection.ROLE_BINDING] == 1
        assert span_res["matrix"][dissection.ROLE_BINDING][dissection.ROLE_BINDING] == 0
        row = span_res["pair_rows"][0]
        assert row["query_role"] == dissection.ROLE_AUX
        assert row["target_role"] == dissection.ROLE_BINDING
        assert row["cell"] == f"{dissection.ROLE_AUX}__{dissection.ROLE_BINDING}"
        cell_stats = span_res["cells"][row["cell"]]
        assert cell_stats["unique_local_3d_train_contacting_pdb_chains"] == 0
        assert cell_stats["unique_local_3d_eval_contacting_pdb_chains"] == 1
        assert cell_stats["expanded_local_3d_observation_pairs"] == 1
        assert cell_stats["expanded_local_binding_observation_pairs"] == 0
