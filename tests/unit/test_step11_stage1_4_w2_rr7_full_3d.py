"""Step 11 Stage 1.4 W2 RR7 full 3D closure tests (fast synthetic + evidence)."""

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

import step11_stage1_4_rr7_full_3d_audit as audit  # noqa: E402

EVIDENCE_JSON = (
    ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage1_4_w2_rr7_full_3d_audit.json"
)
EVIDENCE_MD = EVIDENCE_JSON.with_suffix(".md")
CLAIM_KEYS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)


def test_module_imports_zero_torch_and_exports_claim_flags() -> None:
    code = (
        "import sys\n"
        "sys.modules['torch'] = None\n"
        "sys.modules['rdkit'] = None\n"
        f"sys.path.insert(0, {str(BENCH_DIR)!r})\n"
        "import step11_stage1_4_rr7_full_3d_audit as mod\n"
        "assert sys.modules.get('torch') is None\n"
        "assert sys.modules.get('rdkit') is None\n"
        "assert mod.SCHEMA_ID == "
        "'betelgeuze.step11_stage1_4_w2_rr7_full_3d_audit/1.0.0'\n"
        "assert mod.STAGE == 'STEP11_STAGE1_4_RESEARCH_DISCOVERY'\n"
        "assert mod.BASE_COMMIT == "
        "'98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20'\n"
        "assert mod.CLAIM_FLAGS == {'claim_safe': False, "
        "'calibrated': False, 'scientifically_validated': False, "
        "'scientific_validity_green': False, "
        "'product_qualified': False}\n"
        "assert callable(mod.build_complete_stage1_4)\n"
        "assert callable(mod.select_true_bound_ligand)\n"
        "assert callable(mod.gapped_alignment_contact_identity)\n"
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
    assert all(value is False for value in audit.CLAIM_FLAGS.values())
    assert set(audit.CLAIM_FLAGS) == set(CLAIM_KEYS)


def _write_synthetic_structure_pdb(path: Path) -> None:
    lines = [
        "ATOM      1  N   ALA A   1       0.000   0.000   1.000  1.00 20.00           N",
        "ATOM      2  CA  ALA A   1       1.000   0.000   1.000  1.00 20.00           C",
        "ATOM      3  C   ALA A   1       2.000   0.000   1.000  1.00 20.00           C",
        "ATOM      4  O   ALA A   1       3.000   0.000   1.000  1.00 20.00           O",
        "ATOM      5  N   GLY B   1      30.000   0.000   0.000  1.00 20.00           N",
        "ATOM      6  CA  GLY B   1      31.000   0.000   0.000  1.00 20.00           C",
        "ATOM      7  C   GLY B   1      32.000   0.000   0.000  1.00 20.00           C",
        "ATOM      8  O   GLY B   1      33.000   0.000   0.000  1.00 20.00           O",
        "HETATM    9  C1  DRG L   1       0.000   0.000   0.000  1.00 20.00           C",
        "HETATM   10  O1  DRG L   1       1.200   0.000   0.000  1.00 20.00           O",
        "HETATM   11  C1  EDO M   1      31.000   0.000   0.500  1.00 20.00           C",
        "HETATM   12  O1  EDO M   1      31.800   0.000   0.500  1.00 20.00           O",
        "END",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_synthetic_3d_true_ligand_binding_vs_buffer_only_contact(
    tmp_path: Path,
) -> None:
    import gemmi

    # Ligand selection strictly separates true organic ligand from buffers.
    present_ccds = {
        "DRG": {
            "heavy_atom_count": 15,
            "hetero_atom_count": 4,
            "elements": ["C", "N", "O"],
            "residue_count": 1,
        },
        "EDO": {
            "heavy_atom_count": 4,
            "hetero_atom_count": 2,
            "elements": ["C", "O"],
            "residue_count": 1,
        },
        "SO4": {
            "heavy_atom_count": 5,
            "hetero_atom_count": 5,
            "elements": ["O", "S"],
            "residue_count": 1,
        },
        "MG": {
            "heavy_atom_count": 1,
            "hetero_atom_count": 1,
            "elements": ["MG"],
            "residue_count": 1,
        },
    }
    metadata_nonpoly = {
        "DRG": {
            "comp_id": "DRG",
            "name": "SYNTHETIC DRUG",
            "smiles": "CC(=O)Oc1ccccc1C(=O)O",
            "formula": "C9H8O4",
            "inchikey": "BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
        }
    }
    known_info = {
        "known_ccds_union": ["EDO"],
        "known_ccds_by_source": {"train_r3_manifest": ["EDO"]},
        "casf_ligand_descriptor": None,
    }
    selected = audit.select_true_bound_ligand(
        pdb_id="synthetic",
        present_ccds=present_ccds,
        metadata_nonpoly=metadata_nonpoly,
        cif_chem_info={},
        known_info=known_info,
    )
    assert selected["selected_ligand_ccds"] == ["DRG"]
    assert selected["selection_method"] == "fallback_organic_largest_druglike"
    assert selected["known_ccds_rejected_as_buffer_solvent_metal"] == [
        "EDO"
    ]
    assert selected["selected_ligand_cofactor_class"] is False

    # A structure containing ONLY buffer/solvent/ion CCDs has no true ligand.
    buffer_only = audit.select_true_bound_ligand(
        pdb_id="synthetic_buffer_only",
        present_ccds={
            k: present_ccds[k] for k in ("EDO", "SO4", "MG")
        },
        metadata_nonpoly={},
        cif_chem_info={},
        known_info={},
    )
    assert buffer_only["selected_ligand_ccds"] == []
    assert buffer_only["status"] == "no_true_ligand_coordinates_or_ccd"

    # Synthetic 3D structure: chain A contacts true ligand DRG; chain B only
    # contacts EDO buffer and must NOT be classified BINDING.
    pdb_path = tmp_path / "synthetic_complex.pdb"
    _write_synthetic_structure_pdb(pdb_path)
    structure = gemmi.read_structure(str(pdb_path))
    structure.setup_entities()
    chains = {chain.name: chain for chain in structure[0]}
    true_ligand_coords = [(0.0, 0.0, 0.0), (1.2, 0.0, 0.0)]
    buffer_coords = [(31.0, 0.0, 0.5), (31.8, 0.0, 0.5)]
    info_a = audit.classify_chain_contacts_to_metadata(
        chains["A"], true_ligand_coords, None
    )
    info_b_true = audit.classify_chain_contacts_to_metadata(
        chains["B"], true_ligand_coords, None
    )
    info_b_buffer = audit.classify_chain_contacts_to_metadata(
        chains["B"], buffer_coords, None
    )
    assert info_a["ligand_contacting"] is True
    assert info_a["contact_residue_count"] >= 1
    assert info_b_true["ligand_contacting"] is False
    assert info_b_buffer["ligand_contacting"] is True
    role_a = audit._s13().classify_role_from_local_observations(
        [{"ligand_contacting": info_a["ligand_contacting"]}]
    )
    role_b = audit._s13().classify_role_from_local_observations(
        [{"ligand_contacting": info_b_true["ligand_contacting"]}]
    )
    assert role_a == audit.ROLE_BINDING
    assert role_b == audit.ROLE_AUX
    assert role_b != audit.ROLE_BINDING


def test_synthetic_gapped_qaln_taln_contact_identity_and_rejection() -> None:
    # qaln/taln length 8 == alnlen 8; target has one gap column.
    parts = [
        "seq_q",
        "seq_t",
        "0.75",
        "8",
        "8",
        "7",
        "1",
        "8",
        "1",
        "7",
        "1e-5",
        "50",
        "ACDEFGHI",
        "ACD-FGHI",
    ]
    hit = audit.parse_gapped_alignment_row(parts)
    assert len(hit["qaln"]) == len(hit["taln"]) == hit["alnlen"] == 8
    # Query contact positions 1..4: C,D match; E aligns to gap; F matches.
    assert audit.gapped_alignment_contact_identity(
        hit, [1, 2, 3, 4], side="query"
    ) == pytest.approx(0.75)
    # Target contact positions 1..4: C,D,F,G all match.
    assert audit.gapped_alignment_contact_identity(
        hit, [1, 2, 3, 4], side="target"
    ) == pytest.approx(1.0)

    # Unequal alignment lengths are rejected.
    bad_parts = list(parts)
    bad_parts[13] = "ACD-FGH"
    with pytest.raises(ValueError):
        audit.parse_gapped_alignment_row(bad_parts)
    bad_alnlen = list(parts)
    bad_alnlen[3] = "9"
    with pytest.raises(ValueError):
        audit.parse_gapped_alignment_row(bad_alnlen)
    # Legacy qseq/tseq-only hit without qaln/taln is rejected, never used.
    legacy_hit = {
        "query": "seq_q",
        "target": "seq_t",
        "fident": 0.75,
        "alnlen": 8,
        "qlen": 8,
        "tlen": 7,
        "qstart": 1,
        "qend": 8,
        "tstart": 1,
        "tend": 7,
        "qseq": "ACDEFGHI",
        "tseq": "ACD-FGHI",
    }
    with pytest.raises(ValueError):
        audit.gapped_alignment_contact_identity(legacy_hit, [1, 2, 3])
    with pytest.raises(ValueError):
        audit.validate_gapped_alignment_hit(legacy_hit)


def _synthetic_rr7_run(
    *,
    sequence_hash: str,
    local_structures: dict[str, dict],
    observations: list[dict],
    span_analysis: dict | None = None,
) -> dict:
    hit = audit.parse_gapped_alignment_row(
        [
            sequence_hash,
            sequence_hash,
            "1.0",
            "8",
            "8",
            "8",
            "1",
            "8",
            "1",
            "8",
            "1e-5",
            "50",
            "ACDEFGHI",
            "ACDEFGHI",
        ]
    )
    if span_analysis is None:
        span_analysis = {
            "total": 1,
            "pair_rows": [
                {
                    "query_seq_sha256": sequence_hash,
                    "target_seq_sha256": sequence_hash,
                    "query_role": audit.ROLE_BINDING,
                    "target_role": audit.ROLE_BINDING,
                    "cell": (
                        "LIGAND_BINDING_CHAIN__LIGAND_BINDING_CHAIN"
                    ),
                    "fident": 1.0,
                }
            ],
        }
    return audit.run_full_day0_gapped_ligand_audit(
        span_analysis=span_analysis,
        gapped_span_by_key={(sequence_hash, sequence_hash): hit},
        observations_by_sequence={sequence_hash: observations},
        local_structures=local_structures,
    )


def test_shared_sequence_hash_cohort_filtering_no_self_comparison() -> None:
    sequence_hash = "a" * 64
    train_key = "sealed_r3_local:1abc"
    eval_key = "sealed_r4_local:2xyz"
    ligand_a = {
        "ccd": "LGA",
        "name": "LIGAND_A",
        "inchikey": "AAAAAAAAAAAAAA-AAAAAAAAAA-N",
        "canonical_smiles": "CCO",
        "morgan_ecfp4_hex": "0f",
    }
    ligand_b = {
        "ccd": "LGB",
        "name": "LIGAND_B",
        "inchikey": "BBBBBBBBBBBBBB-BBBBBBBBBB-N",
        "canonical_smiles": "CCN",
        "morgan_ecfp4_hex": "f0",
    }
    local_structures = {
        train_key: {
            "structure_key": train_key,
            "pdb_id": "1abc",
            "source": "sealed_r3_local",
            "pdb_in_train_cohort": True,
            "pdb_in_eval_cohort": False,
            "ligand_ccd_ids": ["LGA"],
            "ligand_names": ["LIGAND_A"],
            "ligand_descriptors": [ligand_a],
            "selected_ligand_cofactor_class": False,
        },
        eval_key: {
            "structure_key": eval_key,
            "pdb_id": "2xyz",
            "source": "sealed_r4_local",
            "pdb_in_train_cohort": False,
            "pdb_in_eval_cohort": True,
            "ligand_ccd_ids": ["LGB"],
            "ligand_names": ["LIGAND_B"],
            "ligand_descriptors": [ligand_b],
            "selected_ligand_cofactor_class": False,
        },
    }
    observations = [
        {
            "structure_key": train_key,
            "source": "sealed_r3_local",
            "pdb_id": "1abc",
            "chain": "A",
            "sequence_sha256": sequence_hash,
            "ligand_contacting": True,
            "contact_positions": [0, 1, 2],
        },
        {
            "structure_key": eval_key,
            "source": "sealed_r4_local",
            "pdb_id": "2xyz",
            "chain": "B",
            "sequence_sha256": sequence_hash,
            "ligand_contacting": True,
            "contact_positions": [0, 1, 2],
        },
    ]
    result = _synthetic_rr7_run(
        sequence_hash=sequence_hash,
        local_structures=local_structures,
        observations=observations,
    )
    summary = result["summary"]
    assert summary["binding_binding_pairs_total"] == 1
    assert summary["binding_binding_pairs_ligand_same_or_similar"] == 0
    assert summary["binding_binding_pairs_exact_inchikey"] == 0
    assert summary["binding_binding_pairs_exact_canonical_smiles"] == 0
    assert summary["binding_binding_pairs_ecfp4_ge_0_85"] == 0
    assert summary["max_ecfp4_tanimoto"] == 0.0
    max_pair = summary["max_ecfp4_tanimoto_pair"]
    assert max_pair["query_pdb_id"] == "1abc"
    assert max_pair["target_pdb_id"] == "2xyz"
    assert max_pair["query_structure_key"] == train_key
    assert max_pair["target_structure_key"] == eval_key

    row = result["pair_rows"][0]
    assert row["query_binding_observation_count"] == 1
    assert row["target_binding_observation_count"] == 1
    assert row["local_binding_structure_pair_count"] == 1
    assert row["ligand_descriptor_pair_count"] == 1
    assert row["ligand_exact_inchikey"] is False
    assert row["ligand_exact_canonical_smiles"] is False
    assert row["ligand_max_ecfp4_tanimoto"] == 0.0
    assert row["query_best_pair"]["query_pdb_id"] == "1abc"
    assert row["target_best_pair"]["target_pdb_id"] == "2xyz"
    details = result["expanded_local_pair_details"]
    assert len(details) == 1
    assert details[0]["query_pdb_id"] == "1abc"
    assert details[0]["target_pdb_id"] == "2xyz"
    assert (
        details[0]["query_structure_key"]
        != details[0]["target_structure_key"]
    )
    # No train-train or eval-eval self-comparison can appear.
    for detail in details:
        assert detail["query_structure_key"] == train_key
        assert detail["target_structure_key"] == eval_key


def test_dual_cohort_structure_never_self_compares() -> None:
    sequence_hash = "b" * 64
    dual_key = "downloaded_mmcif:3dup"
    local_structures = {
        dual_key: {
            "structure_key": dual_key,
            "pdb_id": "3dup",
            "source": "downloaded_mmcif",
            "pdb_in_train_cohort": True,
            "pdb_in_eval_cohort": True,
            "ligand_ccd_ids": ["LGA"],
            "ligand_names": ["LIGAND_A"],
            "ligand_descriptors": [
                {
                    "ccd": "LGA",
                    "name": "LIGAND_A",
                    "inchikey": "AAAAAAAAAAAAAA-AAAAAAAAAA-N",
                    "canonical_smiles": "CCO",
                    "morgan_ecfp4_hex": "0f",
                }
            ],
            "selected_ligand_cofactor_class": False,
        }
    }
    observations = [
        {
            "structure_key": dual_key,
            "source": "downloaded_mmcif",
            "pdb_id": "3dup",
            "chain": "A",
            "sequence_sha256": sequence_hash,
            "ligand_contacting": True,
            "contact_positions": [0, 1, 2],
        }
    ]
    result = _synthetic_rr7_run(
        sequence_hash=sequence_hash,
        local_structures=local_structures,
        observations=observations,
    )
    summary = result["summary"]
    assert summary["binding_binding_pairs_ligand_descriptor_audited"] == 0
    assert summary["binding_binding_pairs_contact_identity_auditable"] == 0
    assert summary["max_ecfp4_tanimoto"] is None
    row = result["pair_rows"][0]
    assert row["local_binding_structure_pair_count"] == 0
    assert row["ligand_descriptor_pair_count"] == 0
    assert row["max_contact_identity"] is None
    assert result["expanded_local_pair_details"] == []


def test_role_summary_uses_cohort_scoped_observations() -> None:
    sequence_hash = "c" * 64
    train_key = "sealed_r3_local:1abc"
    eval_key = "sealed_r4_local:2xyz"
    local_structures = {
        train_key: {
            "structure_key": train_key,
            "pdb_in_train_cohort": True,
            "pdb_in_eval_cohort": False,
        },
        eval_key: {
            "structure_key": eval_key,
            "pdb_in_train_cohort": False,
            "pdb_in_eval_cohort": True,
        },
    }
    observations_by_sequence = {
        sequence_hash: [
            {
                "structure_key": train_key,
                "ligand_contacting": True,
            },
            {
                "structure_key": eval_key,
                "ligand_contacting": False,
            },
        ]
    }
    train_summary = audit._role_summary(
        observations_by_sequence,
        [sequence_hash],
        local_structures=local_structures,
        cohort="train",
    )
    eval_summary = audit._role_summary(
        observations_by_sequence,
        [sequence_hash],
        local_structures=local_structures,
        cohort="eval",
    )
    all_summary = audit._role_summary(
        observations_by_sequence, [sequence_hash]
    )
    assert train_summary["role_counts"] == {
        audit.ROLE_BINDING: 1,
    }
    assert eval_summary["role_counts"] == {
        audit.ROLE_AUX: 1,
    }
    assert train_summary["mixed_binding_and_auxiliary_sequence_count"] == 0
    assert eval_summary["mixed_binding_and_auxiliary_sequence_count"] == 0
    assert all_summary["mixed_binding_and_auxiliary_sequence_count"] == 1


def test_exact_span_597_conservation_and_legacy_611() -> None:
    assert audit.EXPECTED_SPAN_HITS == 597
    assert audit.EXPECTED_LEGACY_HITS == 611
    synthetic_matrix = {
        audit.ROLE_BINDING: {
            audit.ROLE_BINDING: 570,
            audit.ROLE_AUX: 8,
            audit.ROLE_UNKNOWN: 1,
        },
        audit.ROLE_AUX: {
            audit.ROLE_BINDING: 2,
            audit.ROLE_AUX: 2,
            audit.ROLE_UNKNOWN: 0,
        },
        audit.ROLE_UNKNOWN: {
            audit.ROLE_BINDING: 14,
            audit.ROLE_AUX: 0,
            audit.ROLE_UNKNOWN: 0,
        },
    }
    total = sum(sum(row.values()) for row in synthetic_matrix.values())
    assert total == 597
    if not EVIDENCE_JSON.is_file():
        pytest.skip("evidence JSON absent before evidence commit")
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    span_matrix = evidence["chain_role_matrix_597"]["matrix"]
    assert sum(
        sum(int(v) for v in row.values()) for row in span_matrix.values()
    ) == 597
    assert span_matrix == synthetic_matrix
    assert sum(
        evidence["chain_role_matrix_597"]["symmetric_totals"].values()
    ) == 597
    legacy_matrix = evidence[
        "chain_role_matrix_611_legacy_diagnostic"
    ]["matrix"]
    assert sum(
        sum(int(v) for v in row.values())
        for row in legacy_matrix.values()
    ) == 611


def test_evidence_schema_sizes_claim_flags_and_drafts() -> None:
    if not EVIDENCE_JSON.is_file() or not EVIDENCE_MD.is_file():
        pytest.skip("evidence files absent before evidence commit")
    raw_bytes = EVIDENCE_JSON.read_bytes()
    md_bytes = EVIDENCE_MD.read_bytes()
    assert len(raw_bytes) < 2 * 1024 * 1024
    assert len(md_bytes) < 2 * 1024 * 1024
    evidence = json.loads(raw_bytes.decode("utf-8"))
    required = {
        "schema",
        "stage",
        "worker",
        "branch",
        "base_commit",
        "worker_commit_sha",
        "claim_flags",
        "hard_boundaries_zero_runs",
        "raw_m8",
        "exact_counts",
        "cohort_mapping",
        "needed_pdbs_and_local_reuse",
        "download_manifest",
        "local_3d_chain_role_classification",
        "chain_role_matrix_597",
        "chain_role_matrix_611_legacy_diagnostic",
        "sequence_clusters",
        "unknowns_and_reproducibility",
        "day0_multimodal_audit_gapped_qaln_taln_and_true_ligands",
        "per_eval_cohort_leakage_breakdown",
        "root_cause_and_trust_boundary",
        "RR7_ROOT_CAUSE_STATUS",
        "R3_5_TRUST_BOUNDARY_VERDICT",
        "benchmark_card_correction_draft",
        "readme_correction_draft",
        "limitations_and_unknowns",
        "input_paths_sha256",
    }
    assert required <= set(evidence)
    assert evidence["schema"] == audit.SCHEMA_ID
    assert evidence["stage"] == "STEP11_STAGE1_4_RESEARCH_DISCOVERY"
    assert evidence["base_commit"] == audit.BASE_COMMIT
    assert evidence["worker_commit_sha"]
    assert evidence["claim_flags"] == audit.CLAIM_FLAGS
    for key in CLAIM_KEYS:
        assert evidence[key] is False
    assert evidence["hard_boundaries_zero_runs"]["locked_v1_exists"] is False
    assert evidence["hard_boundaries_zero_runs"]["gpu_jobs_executed"] == 0
    assert (
        evidence["raw_m8"]["sha256_actual"]
        == "dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd"
    )
    assert evidence["raw_m8"]["sha256_matches_expected"] is True
    dl = evidence["download_manifest"]
    assert dl["unique_pdbs_needed"] == 669
    assert dl["present_count"] == 669
    assert dl["failed_count"] == 0
    assert dl["failed_pdb_ids"] == []
    assert dl["budget_ok"] is True
    assert dl["http_max_concurrent_workers"] <= 2
    assert evidence["needed_pdbs_and_local_reuse"][
        "span_597_unique_total_pdbs"
    ] == 731
    assert evidence["needed_pdbs_and_local_reuse"][
        "legacy_611_unique_total_pdbs"
    ] == 740
    day0 = evidence[
        "day0_multimodal_audit_gapped_qaln_taln_and_true_ligands"
    ]
    assert day0["binding_binding_pairs_total"] == 570
    assert day0["binding_binding_pairs_max_contact_identity_ge_0_40"] == 517
    assert day0["binding_binding_pairs_exact_inchikey"] == 18
    assert day0["binding_binding_pairs_exact_canonical_smiles"] == 18
    assert day0["binding_binding_pairs_ecfp4_ge_0_85"] == 18
    assert day0["binding_binding_pairs_ligand_same_or_similar"] == 18
    assert (
        day0["binding_binding_pairs_ligand_same_or_similar_noncofactor"]
        == 17
    )
    assert day0["max_ecfp4_tanimoto"] == 1.0
    assert day0["max_contact_identity"] == 1.0
    max_pair = day0["max_ecfp4_tanimoto_pair"]
    assert max_pair["query_structure_key"] != max_pair["target_structure_key"]
    assert day0["gapped_search_verification"]["counts"][
        "gapped_total_hits"
    ] == 73041
    assert day0["gapped_search_verification"]["counts"][
        "gapped_span_full_chain_ge_0_30_cov_0_80"
    ] == 597
    assert day0["gapped_search_verification"]["counts"][
        "span_key_sets_equal"
    ] is True
    cohorts = evidence["per_eval_cohort_leakage_breakdown"]["cohorts"]
    assert set(cohorts) == {
        "CASF-2016",
        "CASF-85",
        "PB-120",
        "PB-Unseen-100",
        "Sealed-R3",
        "Sealed-R4-Drug",
        "LIT-PCBA",
    }
    assert cohorts["CASF-2016"]["denominators"]["unique_eval_pdbs"] == 285
    assert cohorts["CASF-85"]["denominators"]["unique_eval_pdbs"] == 85
    assert cohorts["PB-120"]["denominators"]["unique_eval_pdbs"] == 120
    assert cohorts["PB-Unseen-100"]["denominators"]["unique_eval_pdbs"] == 100
    assert cohorts["Sealed-R3"]["denominators"]["unique_eval_pdbs"] == 180
    assert cohorts["Sealed-R4-Drug"]["denominators"]["unique_eval_pdbs"] == 120
    assert cohorts["LIT-PCBA"]["denominators"]["unique_eval_pdbs"] == 10
    assert (
        evidence["per_eval_cohort_leakage_breakdown"][
            "deduplicated_union_of_requested_cohorts"
        ]["unique_eval_pdbs"]
        == 815
    )
    assert evidence["benchmark_card_correction_draft"]
    assert evidence["readme_correction_draft"]
    assert evidence["stage1_3_baseline_reference"][
        "stage1_3_unknown_missing_3d_pairs"
    ] == 581
    assert len(
        evidence["unknowns_and_reproducibility"]["span_pairs_any_unknown"]
    ) == 15
    assert len(
        evidence["unknowns_and_reproducibility"][
            "failed_or_unclassified_pdbs"
        ]
    ) == 17
    assert evidence["RR7_ROOT_CAUSE_STATUS"] in {
        "BINDING_BINDING_TRUE_LEAK_DOMINANT",
        "AUXILIARY_CHAIN_CONFOUND_DOMINANT",
        "MIXED",
        "UNRESOLVED_MISSING_3D",
    }
    assert evidence["RR7_ROOT_CAUSE_STATUS"] == (
        "BINDING_BINDING_TRUE_LEAK_DOMINANT"
    )
    assert b"chain_sequence" not in raw_bytes
    detail_info = evidence["unknowns_and_reproducibility"][
        "full_detail_cache"
    ]
    if detail_info.get("detail_written"):
        detail_path = Path(detail_info["detail_path"])
        if detail_path.is_file():
            import hashlib

            detail_doc = json.loads(
                detail_path.read_text(encoding="utf-8")
            )
            assert detail_doc["claim_flags"] == audit.CLAIM_FLAGS
            assert (
                hashlib.sha256(detail_path.read_bytes()).hexdigest()
                == detail_info["detail_sha256"]
            )
    dl_manifest_path = Path(dl["manifest_path"])
    if dl_manifest_path.is_file():
        dl_doc = json.loads(dl_manifest_path.read_text(encoding="utf-8"))
        assert dl_doc["claim_flags"] == audit.CLAIM_FLAGS
