"""Tests for Step 11 Stage 2.0 W2 Sealed-R5 Protocol v2 contract engine."""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import step11_sealed_r5_protocol_v2_contract as protocol  # noqa: E402

EVIDENCE_JSON = (
    ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage2_sealed_r5_protocol_v2_contract.json"
)
FIXED_TIME = "2026-01-01T00:00:00Z"
CLAIM_KEYS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)
STRUCTURAL = "frozen_structural_and_ligand_invariants"
LEAKAGE = "frozen_zero_leakage_invariants"
COHORT = "cohort_diversity_contract"
SAP = "statistical_analysis_plan"


@pytest.fixture(scope="module")
def contract() -> dict:
    return protocol.build_protocol_v2_contract(generated_at_utc=FIXED_TIME)


def _set_path(obj: dict, path: tuple[str, ...], value: object) -> None:
    parent = obj
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value


def _delete_path(obj: dict, path: tuple[str, ...]) -> None:
    parent = obj
    for key in path[:-1]:
        parent = parent[key]
    del parent[path[-1]]


def _tamper(
    base: dict,
    path: tuple[str, ...],
    value: object,
    *,
    recompute_digest: bool = True,
) -> dict:
    mutated = copy.deepcopy(base)
    _set_path(mutated, path, value)
    if recompute_digest:
        mutated["protocol_sha256"] = protocol.compute_protocol_v2_digest(
            mutated
        )
    return mutated


def _delete(
    base: dict,
    path: tuple[str, ...],
    *,
    recompute_digest: bool = True,
) -> dict:
    mutated = copy.deepcopy(base)
    _delete_path(mutated, path)
    if recompute_digest:
        mutated["protocol_sha256"] = protocol.compute_protocol_v2_digest(
            mutated
        )
    return mutated


def _chain(
    auth: str,
    cluster: str,
    residues: int = 10,
    atoms: int = 30,
    distance: float = 3.5,
    seq: str | None = None,
) -> dict:
    return {
        "auth_asym_id": auth,
        "contact_residue_count": residues,
        "contact_atom_count": atoms,
        "min_heavy_atom_distance_angstrom": distance,
        "seq_sha256": seq if seq is not None else ("a" * 64),
        "cluster_id": cluster,
    }


def _has_error_token(result: dict, token: str) -> bool:
    return any(token in error for error in result["errors"])


# ---------------------------------------------------------------------------
# Import hygiene and constants
# ---------------------------------------------------------------------------


def test_zero_torch_import_and_constants() -> None:
    code = (
        "import sys\n"
        "sys.modules['torch'] = None\n"
        "sys.modules['rdkit'] = None\n"
        "sys.modules['numpy'] = None\n"
        f"sys.path.insert(0, {str(BENCH_DIR)!r})\n"
        "import step11_sealed_r5_protocol_v2_contract as mod\n"
        "assert sys.modules.get('torch') is None\n"
        "assert mod.SCHEMA_ID == "
        "'betelgeuze.sealed_r5_protocol_v2_contract/1.0.0'\n"
        "assert mod.PROTOCOL_VERSION == '2.0.0-draft'\n"
        "assert mod.V1_REFERENCE_DOC == "
        "'docs/protocols/SEALED_R5_PREREGISTRATION.md'\n"
        "assert mod.V2_SPEC_DOC == "
        "'docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md'\n"
        "assert mod.G4_STATUS == 'BLOCKED'\n"
        "assert mod.G6_STATUS == 'BLOCKED'\n"
        "assert mod.STAGE2_TRAINING_AUTHORIZED is False\n"
        "assert mod.CLAIM_FLAGS == {'claim_safe': False, "
        "'calibrated': False, 'scientifically_validated': False, "
        "'scientific_validity_green': False, 'product_qualified': False}\n"
        "for name in ('build_protocol_v2_contract', "
        "'validate_protocol_v2_contract', "
        "'assert_valid_protocol_v2_contract', "
        "'assign_binding_chain_cluster', "
        "'assign_binding_chain_clusters_batch', "
        "'exact_mcnemar_two_sided_p', 'holm_bonferroni_adjust', "
        "'compute_mcnemar_power_and_mde', "
        "'evaluate_preregistered_sap_contract', "
        "'compute_protocol_v2_digest', 'main'):\n"
        "    assert callable(getattr(mod, name)), name\n"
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
    assert protocol.CLAIM_FLAGS == {key: False for key in CLAIM_KEYS}
    assert protocol.G4_STATUS == "BLOCKED"
    assert protocol.G6_STATUS == "BLOCKED"
    assert protocol.STAGE2_TRAINING_AUTHORIZED is False


# ---------------------------------------------------------------------------
# Contract content, deterministic digest, and round-trip validation
# ---------------------------------------------------------------------------


def test_contract_governance_and_status(contract: dict) -> None:
    assert contract["schema_id"] == protocol.SCHEMA_ID
    assert contract["protocol_version"] == "2.0.0-draft"
    assert contract["status"] == "DRAFT_AWAITING_OWNER_APPROVAL"
    assert contract["generated_at_utc"] == FIXED_TIME
    assert contract["v1_reference_doc"] == protocol.V1_REFERENCE_DOC
    assert contract["v2_spec_doc"] == protocol.V2_SPEC_DOC
    assert contract["supersedes_v1_only_upon_owner_approval"] is True
    assert contract["v1_historical_record_preserved"] is True
    assert contract["locked_v1_exists"] is False
    assert contract["vault_sealed"] is False
    assert contract["stage2_training_authorized"] is False
    assert contract["STAGE2_TRAINING_AUTHORIZED"] is False
    assert contract["G4_STATUS"] == "BLOCKED"
    assert contract["G6_STATUS"] == "BLOCKED"
    assert contract["claim_flags"] == {key: False for key in CLAIM_KEYS}
    assert contract["require_lock1_freeze_before_r41_training"] is True
    assert contract["single_shot_lock2_auto_demotion"] is True
    assert (
        contract["single_shot_lock2_auto_demotion_target"]
        == "historical_holdout_reassessment"
    )


def test_contract_temporal_window_policy(contract: dict) -> None:
    policy = contract["temporal_window_policy"]
    assert policy["window_start_utc"] == "2021-01-01T00:00:00Z"
    assert policy["window_end_utc"] == "2026-12-23T00:00:00Z"
    assert policy["provisional_pending_w1_feasibility_sync"] is False
    assert policy["allowed_candidate_windows"] == [
        "2025-01-01",
        "2024-01-01",
        "2023-01-01",
        "2022-01-01",
        "2021-01-01",
    ]
    w1_sync = policy["w1_feasibility_sync"]
    assert w1_sync["w1_evidence_json_sha256"] == protocol.W1_EVIDENCE_JSON_SHA256
    assert w1_sync["target_150_met_strict_scope_through_2021"] is False
    assert w1_sync["hard_min_100_guaranteed_under_correlation"] is False
    assert w1_sync["owner_decision_required_for_target_150"] is True
    rationale = policy["rationale"]
    assert "2025-01-01" in rationale
    assert "66 + 65 = 131 < 150" in rationale
    assert "N >= 150" in rationale
    bounds = policy["window_feasibility_bounds"]
    assert bounds["post_2025_max_independent_clusters"] == 66
    assert bounds["post_2024_max_novel_prefilter_passing_clusters"] == 65
    assert bounds["post_2025_plus_2024_upper_bound_clusters"] == 131
    assert bounds["target_independent_clusters"] == 150
    assert bounds["shortfall_vs_target"] == 19
    assert 66 + 65 == 131 < 150
    # Parameterization over allowed candidate windows and fail-closed rejects.
    c2025 = protocol.build_protocol_v2_contract(
        window_start_utc="2025-01-01T00:00:00Z",
        generated_at_utc=FIXED_TIME,
    )
    assert c2025["temporal_window_policy"]["window_start_utc"] == (
        "2025-01-01T00:00:00Z"
    )
    assert protocol.validate_protocol_v2_contract(c2025)["valid"] is True
    for bad_window in (
        "2020-01-01T00:00:00Z",
        "2023-01-01",
        "2023-01-01T12:00:00Z",
        "not-a-date",
    ):
        with pytest.raises(ValueError):
            protocol.build_protocol_v2_contract(
                window_start_utc=bad_window,
                generated_at_utc=FIXED_TIME,
            )


def test_contract_frozen_structural_and_ligand_invariants(
    contract: dict,
) -> None:
    inv = contract[STRUCTURAL]
    assert inv["exptl_method"] == "X-RAY DIFFRACTION"
    assert inv["resolution_max_angstrom"] == 2.5
    assert inv["r_free_max"] == 0.28
    assert inv["occupancy_exact"] == 1.0
    assert inv["allow_altloc"] is False
    assert inv["allow_covalent_struct_conn"] is False
    assert inv["single_binding_site_required"] is True
    assert inv["complete_ccd_heavy_atoms_required"] is True
    assert inv["posebusters_version"] == "0.3.1"
    assert inv["posebusters_configs"] == ["dock", "redock"]
    assert inv["posebusters_pass_rate_required"] == 1.0
    assert inv["heavy_atoms_min"] == 10
    assert inv["heavy_atoms_max"] == 60
    assert inv["mw_min_da"] == 150.0
    assert inv["mw_max_da"] == 750.0
    assert inv["rotatable_bonds_min"] == 0
    assert inv["rotatable_bonds_max"] == 15
    assert inv["require_fully_specified_stereo"] is True
    assert inv["require_single_fragment"] is True


def test_contract_frozen_zero_leakage_invariants(contract: dict) -> None:
    inv = contract[LEAKAGE]
    assert inv["mmseqs2_version"] == "15-6f452"
    assert inv["mmseqs2_binary_sha256"] == (
        "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
    )
    assert inv["full_chain_seq_identity_max"] == 0.30
    assert inv["full_chain_canonical_span_rule"] == "min(qcov,tcov)>=0.80"
    assert "Span B" in inv["full_chain_primary_span_rule"]
    sensitivities = inv["full_chain_mandatory_sensitivity_analyses"]
    assert any("Span A" in item for item in sensitivities)
    assert any("fident>=0.30" in item for item in sensitivities)
    assert inv["binding_site_contact_cutoff_angstrom"] == 5.0
    assert inv["binding_site_seq_identity_max"] == 0.40
    assert (
        inv["binding_site_alignment_mode"]
        == "gapped_qaln_taln_residue_level"
    )
    assert inv["ligand_ecfp4_tanimoto_max"] == 0.85
    assert inv["ligand_ecfp4_morgan_radius"] == 2
    assert inv["ligand_ecfp4_nbits"] == 2048
    assert inv["exact_inchikey_overlap_allowed"] == 0
    assert inv["exact_smiles_overlap_allowed"] == 0
    assert inv["exact_pdb_overlap_allowed"] == 0
    assert inv["g4_exclusion_scope_governing"] == "strict_current_g4_scope"
    assert inv["g4_exclusion_scope_sensitivity"] == "verified_g4_scope"
    assert inv["prior_cohorts_excluded"] == [
        "R3.5-train-4269",
        "Cluster-Val-534",
        "CASF-2016-285",
        "CASF-85",
        "PoseBusters-120",
        "PB-Unseen-100",
        "Sealed-R3-180",
        "Sealed-R4-Drug-120",
        "LIT-PCBA-10",
        "G4-BindingDB-pool",
    ]
    assert (
        inv["require_p4_train_cross_leakage_gate_before_lock1"] is True
    )


def test_contract_cohort_diversity_and_sap(contract: dict) -> None:
    cohort = contract[COHORT]
    assert cohort["hard_min_independent_clusters"] == 100
    assert cohort["target_independent_clusters"] == 150
    assert cohort["max_complexes_per_independent_cluster"] == 1
    assert (
        cohort["cluster_attribution_policy"]
        == "binding_chain_anchored_5A_heavy_atom"
    )
    assert (
        cohort["multi_cluster_interface_leakage_rule"]
        == "union_fail_closed_all_contacting_clusters"
    )
    sap = contract[SAP]
    assert sap["primary_endpoint"] == (
        "1_complex_per_independent_binding_chain_cluster_"
        "top1_pb_valid_rmsd_le_2A"
    )
    assert sap["primary_endpoint_count"] == 1
    assert sap["primary_endpoints"] == [sap["primary_endpoint"]]
    assert sap["primary_endpoint_test"] == "exact_two_sided_mcnemar"
    assert sap["primary_comparator_baseline"] == "smina --cpu 4"
    assert sap["primary_endpoint_alpha"] == 0.05
    assert sap["primary_multiple_testing_penalty"] == 0.0
    assert sap["secondary_endpoints_family"] == [
        "top3_pb_valid_rmsd_le_2A",
        "cluster_macro_top1_rate",
        "paired_cluster_bootstrap_95ci",
        "single_cluster_pocket_only_sensitivity",
        "ligand_flexibility_and_mw_strata",
    ]
    assert sap["secondary_endpoint_count"] == 5
    assert sap["multiple_testing_correction"] == "holm_bonferroni"
    assert sap["family_wise_alpha"] == 0.05
    assert sap["exploratory_only_claims_prohibited"] is True
    assert sap["post_hoc_subgroup_promotion_prohibited"] is True
    assert sap["affinity_kd_ki_pooling_prohibited"] is True
    grid = sap["power_and_mde_grid"]
    assert sorted(grid) == ["100", "150", "180"]
    for key in ("100", "150", "180"):
        cell = grid[key]
        assert cell["n_clusters"] == int(key)
        assert cell["discordance_rate"] == 0.25
        assert [row["delta_pp"] for row in cell["power_by_delta"]] == [
            5.0,
            8.0,
            10.0,
            12.0,
            15.0,
        ]
        assert cell["mde"]["exact_enumeration_delta_fraction"] is not None
    findings = contract["stage1_5_findings_resolution"]
    assert sorted(findings) == ["P1-02", "P1-04", "P2-01"]
    assert (
        findings["P2-01"]["cluster_attribution_policy"]
        == cohort["cluster_attribution_policy"]
    )
    assert (
        findings["P1-02"]["multiple_testing_correction"]
        == "holm_bonferroni"
    )
    assert findings["P1-04"]["implemented_by"] == (
        "compute_mcnemar_power_and_mde"
    )


def test_contract_digest_determinism_and_round_trip(contract: dict) -> None:
    again = protocol.build_protocol_v2_contract(generated_at_utc=FIXED_TIME)
    assert again == contract
    digest = contract["protocol_sha256"]
    assert len(digest) == 64
    assert digest == protocol.compute_protocol_v2_digest(contract)
    assert digest == protocol.compute_protocol_v2_digest(again)

    # generated_at_utc and protocol_sha256 are excluded from the digest.
    later = protocol.build_protocol_v2_contract(
        generated_at_utc="2030-12-31T23:59:59Z"
    )
    assert later["generated_at_utc"] != contract["generated_at_utc"]
    assert later["protocol_sha256"] == digest
    without_fields = {
        key: value
        for key, value in contract.items()
        if key not in ("protocol_sha256", "generated_at_utc")
    }
    assert protocol.compute_protocol_v2_digest(without_fields) == digest
    with_altered_digest = copy.deepcopy(contract)
    with_altered_digest["protocol_sha256"] = "f" * 64
    assert protocol.compute_protocol_v2_digest(with_altered_digest) == digest
    altered_threshold = _tamper(
        contract,
        (STRUCTURAL, "resolution_max_angstrom"),
        2.5,
        recompute_digest=False,
    )
    altered_threshold[STRUCTURAL]["resolution_max_angstrom"] = 2.4
    assert protocol.compute_protocol_v2_digest(altered_threshold) != digest

    # Canonical digest is stable across JSON serialization round-trips.
    round_tripped = json.loads(json.dumps(contract, sort_keys=True))
    assert round_tripped["protocol_sha256"] == digest
    result = protocol.validate_protocol_v2_contract(round_tripped)
    assert result == {
        "valid": True,
        "errors": [],
        "digest_verified": True,
    }
    assert protocol.assert_valid_protocol_v2_contract(round_tripped) is None


def test_contract_generation_is_json_canonical_and_small(
    contract: dict,
) -> None:
    encoded = json.dumps(contract, sort_keys=True, allow_nan=False)
    assert len(encoded.encode("utf-8")) < 2 * 1024 * 1024
    decoded = json.loads(encoded)
    assert decoded["protocol_sha256"] == contract["protocol_sha256"]


def test_digest_helper_rejects_non_mapping_and_bad_keys() -> None:
    with pytest.raises(TypeError):
        protocol.compute_protocol_v2_digest(None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        protocol.compute_protocol_v2_digest({1: "x"})  # type: ignore[dict-item]
    with pytest.raises(ValueError):
        protocol.compute_protocol_v2_digest({"x": float("nan")})


# ---------------------------------------------------------------------------
# Fail-closed validator negative / tamper tests
# ---------------------------------------------------------------------------


def test_validator_non_mapping_and_missing_sections() -> None:
    for bad in (None, [], "x", 3):
        result = protocol.validate_protocol_v2_contract(bad)
        assert result["valid"] is False
        assert result["digest_verified"] is False
        assert result["errors"]
        with pytest.raises(ValueError):
            protocol.assert_valid_protocol_v2_contract(bad)

    minimal = copy.deepcopy(
        protocol.build_protocol_v2_contract(generated_at_utc=FIXED_TIME)
    )
    _delete_path(minimal, (STRUCTURAL,))
    minimal["protocol_sha256"] = protocol.compute_protocol_v2_digest(minimal)
    result = protocol.validate_protocol_v2_contract(minimal)
    assert result["valid"] is False
    assert any(STRUCTURAL in error for error in result["errors"])


TAMPER_VECTORS = [
    pytest.param(
        (STRUCTURAL, "resolution_max_angstrom"), 2.6,
        "resolution_max_angstrom", id="resolution_2.6",
    ),
    pytest.param(
        (STRUCTURAL, "r_free_max"), 0.29,
        "r_free_max", id="r_free_0.29",
    ),
    pytest.param(
        (LEAKAGE, "full_chain_seq_identity_max"), 0.35,
        "full_chain_seq_identity_max", id="full_chain_0.35",
    ),
    pytest.param(
        (LEAKAGE, "binding_site_seq_identity_max"), 0.45,
        "binding_site_seq_identity_max", id="binding_site_0.45",
    ),
    pytest.param(
        (LEAKAGE, "ligand_ecfp4_tanimoto_max"), 0.90,
        "ligand_ecfp4_tanimoto_max", id="ecfp4_0.90",
    ),
    pytest.param(
        (STRUCTURAL, "posebusters_pass_rate_required"), 0.99,
        "posebusters_pass_rate_required", id="posebusters_below_1.0",
    ),
    pytest.param(
        (COHORT, "hard_min_independent_clusters"), 99,
        "hard_min_independent_clusters", id="hard_min_99",
    ),
    pytest.param(
        (COHORT, "target_independent_clusters"), 149,
        "target_independent_clusters", id="target_149",
    ),
    pytest.param(
        (COHORT, "max_complexes_per_independent_cluster"), 2,
        "max_complexes_per_independent_cluster", id="max_per_cluster_2",
    ),
    pytest.param(
        (LEAKAGE, "g4_exclusion_scope_governing"),
        "verified_g4_scope",
        "g4_exclusion_scope_governing",
        id="g4_governing_verified_scope",
    ),
    pytest.param(
        ("single_shot_lock2_auto_demotion",), False,
        "single_shot_lock2_auto_demotion", id="single_shot_false",
    ),
    pytest.param(
        ("require_lock1_freeze_before_r41_training",), False,
        "require_lock1_freeze_before_r41_training",
        id="lock1_before_r41_false",
    ),
    pytest.param(
        (SAP, "primary_endpoint_count"), 2,
        "primary_endpoint_count", id="primary_count_2",
    ),
    pytest.param(
        (SAP, "multiple_testing_correction"), "bonferroni",
        "multiple_testing_correction", id="secondary_mtc_bonferroni",
    ),
    pytest.param(
        ("claim_flags", "claim_safe"), True,
        "claim_flags.claim_safe", id="claim_safe_true",
    ),
    pytest.param(
        ("claim_flags", "calibrated"), True,
        "claim_flags.calibrated", id="calibrated_true",
    ),
    pytest.param(
        ("claim_flags", "scientifically_validated"), True,
        "claim_flags.scientifically_validated",
        id="scientifically_validated_true",
    ),
    pytest.param(
        ("claim_flags", "scientific_validity_green"), True,
        "claim_flags.scientific_validity_green",
        id="scientific_validity_green_true",
    ),
    pytest.param(
        ("claim_flags", "product_qualified"), True,
        "claim_flags.product_qualified", id="product_qualified_true",
    ),
]


@pytest.mark.parametrize(
    ("path", "value", "expected_error"), TAMPER_VECTORS
)
def test_validator_rejects_weakened_vectors_even_with_recomputed_digest(
    contract: dict,
    path: tuple[str, ...],
    value: object,
    expected_error: str,
) -> None:
    mutated = _tamper(contract, path, value)
    result = protocol.validate_protocol_v2_contract(mutated)
    assert result["valid"] is False
    assert result["digest_verified"] is True
    assert any(expected_error in error for error in result["errors"]), (
        result["errors"]
    )
    with pytest.raises(ValueError, match="validation failed"):
        protocol.assert_valid_protocol_v2_contract(mutated)


EXTRA_INVARIANT_TAMPERS = [
    pytest.param((STRUCTURAL, "exptl_method"), "NMR", id="method"),
    pytest.param((STRUCTURAL, "occupancy_exact"), 0.99, id="occupancy"),
    pytest.param((STRUCTURAL, "allow_altloc"), True, id="altloc"),
    pytest.param(
        (STRUCTURAL, "allow_covalent_struct_conn"), True, id="covalent"
    ),
    pytest.param(
        (STRUCTURAL, "single_binding_site_required"), False,
        id="single_site",
    ),
    pytest.param(
        (STRUCTURAL, "complete_ccd_heavy_atoms_required"), False,
        id="complete_ccd",
    ),
    pytest.param(
        (STRUCTURAL, "posebusters_version"), "0.3.0", id="pb_version"
    ),
    pytest.param(
        (STRUCTURAL, "posebusters_configs"), ["dock"], id="pb_configs"
    ),
    pytest.param((STRUCTURAL, "heavy_atoms_min"), 9, id="heavy_min"),
    pytest.param((STRUCTURAL, "heavy_atoms_max"), 61, id="heavy_max"),
    pytest.param((STRUCTURAL, "mw_min_da"), 149.0, id="mw_min"),
    pytest.param((STRUCTURAL, "mw_max_da"), 751.0, id="mw_max"),
    pytest.param(
        (STRUCTURAL, "rotatable_bonds_max"), 16, id="rotors_max"
    ),
    pytest.param(
        (STRUCTURAL, "require_fully_specified_stereo"), False,
        id="stereo",
    ),
    pytest.param(
        (STRUCTURAL, "require_single_fragment"), False,
        id="single_fragment",
    ),
    pytest.param(
        (LEAKAGE, "mmseqs2_version"), "15-wrong", id="mmseqs_version"
    ),
    pytest.param(
        (LEAKAGE, "mmseqs2_binary_sha256"), "0" * 64, id="mmseqs_sha"
    ),
    pytest.param(
        (LEAKAGE, "full_chain_canonical_span_rule"),
        "min(qcov,tcov)>=0.50",
        id="span_rule",
    ),
    pytest.param(
        (LEAKAGE, "full_chain_mandatory_sensitivity_analyses"),
        ["Span A (max-directional span coverage >=0.80)"],
        id="span_sensitivity_missing_local",
    ),
    pytest.param(
        (LEAKAGE, "binding_site_contact_cutoff_angstrom"), 6.0,
        id="site_cutoff",
    ),
    pytest.param(
        (LEAKAGE, "binding_site_alignment_mode"), "ungapped",
        id="site_alignment_mode",
    ),
    pytest.param(
        (LEAKAGE, "ligand_ecfp4_morgan_radius"), 3, id="morgan_radius"
    ),
    pytest.param(
        (LEAKAGE, "ligand_ecfp4_nbits"), 1024, id="morgan_nbits"
    ),
    pytest.param(
        (LEAKAGE, "exact_inchikey_overlap_allowed"), 1,
        id="inchikey_overlap",
    ),
    pytest.param(
        (LEAKAGE, "exact_smiles_overlap_allowed"), 1,
        id="smiles_overlap",
    ),
    pytest.param(
        (LEAKAGE, "exact_pdb_overlap_allowed"), 1, id="pdb_overlap"
    ),
    pytest.param(
        (LEAKAGE, "g4_exclusion_scope_sensitivity"),
        "strict_current_g4_scope",
        id="g4_sensitivity_wrong",
    ),
    pytest.param(
        (LEAKAGE, "prior_cohorts_excluded"),
        ["R3.5-train-4269"],
        id="prior_cohorts_missing",
    ),
    pytest.param(
        (
            LEAKAGE,
            "require_p4_train_cross_leakage_gate_before_lock1",
        ),
        False,
        id="p4_gate_false",
    ),
    pytest.param(
        (COHORT, "cluster_attribution_policy"),
        "sha256_lexicographic_first",
        id="cluster_attribution_policy",
    ),
    pytest.param(
        (COHORT, "multi_cluster_interface_leakage_rule"),
        "primary_cluster_only",
        id="multi_cluster_rule",
    ),
    pytest.param(
        ("status",), "APPROVED", id="status_not_draft"
    ),
    pytest.param(("locked_v1_exists",), True, id="locked_v1_true"),
    pytest.param(("vault_sealed",), True, id="vault_sealed_true"),
    pytest.param(
        ("stage2_training_authorized",), True,
        id="stage2_training_true",
    ),
    pytest.param(
        ("STAGE2_TRAINING_AUTHORIZED",), True,
        id="stage2_training_upper_true",
    ),
    pytest.param(("G4_STATUS",), "PASS", id="g4_status_pass"),
    pytest.param(("G6_STATUS",), "SEALED", id="g6_status_sealed"),
    pytest.param(
        ("supersedes_v1_only_upon_owner_approval",), False,
        id="supersedes_false",
    ),
    pytest.param(
        ("v1_historical_record_preserved",), False,
        id="v1_preservation_false",
    ),
    pytest.param(
        ("temporal_window_policy", "window_start_utc"),
        "2020-01-01T00:00:00Z",
        id="window_start_unallowed",
    ),
    pytest.param(
        ("temporal_window_policy", "window_end_utc"),
        "2025-01-01T00:00:00Z",
        id="window_end_not_null",
    ),
    pytest.param(
        (
            "temporal_window_policy",
            "provisional_pending_w1_feasibility_sync",
        ),
        True,
        id="window_provisional_true_unsynced",
    ),
    pytest.param(
        ("temporal_window_policy", "rationale"),
        "2025 only rationale",
        id="window_rationale_missing_facts",
    ),
    pytest.param(
        (
            "temporal_window_policy",
            "window_feasibility_bounds",
            "post_2025_plus_2024_upper_bound_clusters",
        ),
        150,
        id="window_bound_wrong",
    ),
    pytest.param(
        (SAP, "primary_endpoints"),
        ["endpoint_a", "endpoint_b"],
        id="two_primary_endpoints_list",
    ),
    pytest.param(
        (SAP, "primary_endpoint"), ["a", "b"], id="primary_endpoint_list"
    ),
    pytest.param(
        (SAP, "primary_endpoint_test"), "fisher_exact",
        id="primary_test_wrong",
    ),
    pytest.param(
        (SAP, "primary_comparator_baseline"), "vina",
        id="primary_comparator_wrong",
    ),
    pytest.param(
        (SAP, "primary_endpoint_alpha"), 0.10, id="primary_alpha_0.10"
    ),
    pytest.param(
        (SAP, "primary_multiple_testing_penalty"), 0.05,
        id="primary_penalty_nonzero",
    ),
    pytest.param(
        (SAP, "secondary_endpoints_family"),
        ["top3_pb_valid_rmsd_le_2A"],
        id="secondary_family_incomplete",
    ),
    pytest.param(
        (SAP, "family_wise_alpha"), 0.10, id="family_alpha_0.10"
    ),
    pytest.param(
        (SAP, "exploratory_only_claims_prohibited"), False,
        id="exploratory_prohibition_false",
    ),
    pytest.param(
        (SAP, "post_hoc_subgroup_promotion_prohibited"), False,
        id="posthoc_prohibition_false",
    ),
    pytest.param(
        (SAP, "affinity_kd_ki_pooling_prohibited"), False,
        id="kd_ki_pooling_false",
    ),
    pytest.param(
        (SAP, "power_and_mde_grid", "100", "discordant_pairs_m"),
        99,
        id="power_grid_tamper",
    ),
]


@pytest.mark.parametrize(("path", "value"), EXTRA_INVARIANT_TAMPERS)
def test_validator_rejects_additional_tampering(
    contract: dict, path: tuple[str, ...], value: object
) -> None:
    mutated = _tamper(contract, path, value)
    result = protocol.validate_protocol_v2_contract(mutated)
    assert result["valid"] is False
    assert result["errors"]
    assert result["digest_verified"] is True
    with pytest.raises(ValueError):
        protocol.assert_valid_protocol_v2_contract(mutated)


def test_validator_missing_holm_and_two_primary_endpoints_deletions(
    contract: dict,
) -> None:
    missing_holm = _delete(
        contract, (SAP, "multiple_testing_correction")
    )
    result = protocol.validate_protocol_v2_contract(missing_holm)
    assert result["valid"] is False
    assert any(
        "multiple_testing_correction" in error or "Holm" in error
        for error in result["errors"]
    ), result["errors"]

    missing_primary_count = _delete(
        contract, (SAP, "primary_endpoint_count")
    )
    result = protocol.validate_protocol_v2_contract(missing_primary_count)
    assert result["valid"] is False
    assert any(
        "primary_endpoint_count" in error for error in result["errors"]
    )

    missing_grid = _delete(contract, (SAP, "power_and_mde_grid"))
    result = protocol.validate_protocol_v2_contract(missing_grid)
    assert result["valid"] is False
    assert any(
        "power_and_mde_grid" in error for error in result["errors"]
    )

    missing_sensitivity = _delete(
        contract, (SAP, "mde_discordance_sensitivity_grid")
    )
    result = protocol.validate_protocol_v2_contract(missing_sensitivity)
    assert result["valid"] is False
    assert any(
        "mde_discordance_sensitivity_grid" in error
        for error in result["errors"]
    )


def test_validator_digest_mismatch_and_tamper_without_digest(
    contract: dict,
) -> None:
    digest_tampered = copy.deepcopy(contract)
    digest_tampered["protocol_sha256"] = "0" * 64
    result = protocol.validate_protocol_v2_contract(digest_tampered)
    assert result["valid"] is False
    assert result["digest_verified"] is False
    assert any(
        "protocol_sha256" in error for error in result["errors"]
    )
    with pytest.raises(ValueError):
        protocol.assert_valid_protocol_v2_contract(digest_tampered)

    missing_digest = copy.deepcopy(contract)
    del missing_digest["protocol_sha256"]
    result = protocol.validate_protocol_v2_contract(missing_digest)
    assert result["valid"] is False
    assert result["digest_verified"] is False

    field_changed_without_digest = copy.deepcopy(contract)
    field_changed_without_digest[STRUCTURAL][
        "resolution_max_angstrom"
    ] = 3.0
    result = protocol.validate_protocol_v2_contract(
        field_changed_without_digest
    )
    assert result["valid"] is False
    assert result["digest_verified"] is False
    errors = result["errors"]
    assert any("resolution_max_angstrom" in error for error in errors)
    assert any("protocol_sha256" in error for error in errors)


def test_validator_detects_tampered_power_values(contract: dict) -> None:
    mutated = copy.deepcopy(contract)
    rows = mutated[SAP]["power_and_mde_grid"]["150"]["power_by_delta"]
    rows[2]["exact_power"] = 0.999999
    mutated["protocol_sha256"] = protocol.compute_protocol_v2_digest(mutated)
    result = protocol.validate_protocol_v2_contract(mutated)
    assert result["valid"] is False
    assert any(
        "exact_power" in error for error in result["errors"]
    ), result["errors"]

    mutated2 = copy.deepcopy(contract)
    mutated2[SAP]["mde_discordance_sensitivity_grid"]["180"]["0.30"][
        "exact_enumeration_delta_fraction"
    ] = 0.5
    mutated2["protocol_sha256"] = protocol.compute_protocol_v2_digest(
        mutated2
    )
    result2 = protocol.validate_protocol_v2_contract(mutated2)
    assert result2["valid"] is False
    assert any(
        "mde_discordance_sensitivity_grid" in error
        for error in result2["errors"]
    )


def test_validator_rejects_extra_true_claim_flag(contract: dict) -> None:
    mutated = copy.deepcopy(contract)
    mutated["claim_flags"]["extra_claim"] = True
    mutated["protocol_sha256"] = protocol.compute_protocol_v2_digest(mutated)
    result = protocol.validate_protocol_v2_contract(mutated)
    assert result["valid"] is False
    assert any(
        "claim_flags.extra_claim" in error for error in result["errors"]
    )


# ---------------------------------------------------------------------------
# Binding-chain cluster attribution (P2-01)
# ---------------------------------------------------------------------------


def test_assign_single_chain_cluster() -> None:
    result = protocol.assign_binding_chain_cluster(
        "9ABC",
        [_chain("A", "cluster_1", 12, 44, 3.2)],
    )
    assert result["status"] == "ASSIGNED"
    assert result["attribution_mode"] == "SINGLE_BINDING_CLUSTER"
    assert result["assigned_cluster_id"] == "cluster_1"
    assert result["is_multi_cluster_interface"] is False
    assert result["is_usable_for_sealed_r5"] is True
    assert result["fail_closed_reason"] is None
    assert result["tie_break_reason"] is None
    assert result["all_contacting_cluster_ids"] == ["cluster_1"]
    assert result["leakage_audit_cluster_ids"] == ["cluster_1"]
    assert result["contacting_chain_count"] == 1
    agg = result["aggregated_clusters"]["cluster_1"]
    assert agg["total_contact_residue_count"] == 12
    assert agg["total_contact_atom_count"] == 44
    assert agg["min_heavy_atom_distance_angstrom"] == 3.2
    assert agg["chain_ids"] == ["A"]


def test_assign_homodimer_same_cluster_aggregates() -> None:
    chains = [
        _chain("A", "cluster_h", residues=5, atoms=20, distance=4.0, seq="b" * 64),
        _chain("B", "cluster_h", residues=7, atoms=30, distance=3.1, seq="c" * 64),
    ]
    result = protocol.assign_binding_chain_cluster("9HOMO", chains)
    assert result["status"] == "ASSIGNED"
    assert result["attribution_mode"] == "SINGLE_BINDING_CLUSTER"
    assert result["assigned_cluster_id"] == "cluster_h"
    assert result["is_multi_cluster_interface"] is False
    assert result["is_usable_for_sealed_r5"] is True
    assert result["leakage_audit_cluster_ids"] == ["cluster_h"]
    agg = result["aggregated_clusters"]["cluster_h"]
    assert agg["total_contact_residue_count"] == 12
    assert agg["total_contact_atom_count"] == 50
    assert agg["min_heavy_atom_distance_angstrom"] == 3.1
    assert agg["chain_ids"] == ["A", "B"]
    assert agg["seq_sha256s"] == ["b" * 64, "c" * 64]


def test_assign_multi_cluster_tie_break_by_residue_count() -> None:
    chains = [
        _chain(
            "A", "cluster_a", residues=11, atoms=100, distance=1.0,
            seq="1" * 64,
        ),
        _chain(
            "B", "cluster_b", residues=15, atoms=15, distance=3.5,
            seq="2" * 64,
        ),
    ]
    result = protocol.assign_binding_chain_cluster("9MULT", chains)
    assert result["status"] == "ASSIGNED"
    assert result["attribution_mode"] == (
        "MULTI_CLUSTER_INTERFACE_PRIMARY_CONTACT"
    )
    assert result["is_multi_cluster_interface"] is True
    assert result["assigned_cluster_id"] == "cluster_b"
    assert result["tie_break_reason"] == "total_contact_residue_count"
    assert result["all_contacting_cluster_ids"] == [
        "cluster_a",
        "cluster_b",
    ]
    assert result["leakage_audit_cluster_ids"] == [
        "cluster_a",
        "cluster_b",
    ]
    assert result["is_usable_for_sealed_r5"] is True
    # Order independence.
    reversed_result = protocol.assign_binding_chain_cluster(
        "9MULT", list(reversed(chains))
    )
    assert reversed_result == result


def test_assign_multi_cluster_tie_break_by_atom_count() -> None:
    chains = [
        _chain(
            "A", "cluster_a", residues=10, atoms=41, distance=4.0,
            seq="1" * 64,
        ),
        _chain(
            "B", "cluster_b", residues=10, atoms=25, distance=2.0,
            seq="2" * 64,
        ),
    ]
    result = protocol.assign_binding_chain_cluster("9ATOM", chains)
    assert result["assigned_cluster_id"] == "cluster_a"
    assert result["tie_break_reason"] == "total_contact_atom_count"
    assert result["is_multi_cluster_interface"] is True
    assert result["leakage_audit_cluster_ids"] == [
        "cluster_a",
        "cluster_b",
    ]


def test_assign_multi_cluster_tie_break_by_min_distance() -> None:
    chains = [
        _chain(
            "A", "cluster_a", residues=10, atoms=30, distance=4.0,
            seq="1" * 64,
        ),
        _chain(
            "B", "cluster_b", residues=10, atoms=30, distance=2.5,
            seq="2" * 64,
        ),
    ]
    result = protocol.assign_binding_chain_cluster("9DIST", chains)
    assert result["assigned_cluster_id"] == "cluster_b"
    assert result["tie_break_reason"] == (
        "min_heavy_atom_distance_angstrom"
    )
    assert result["leakage_audit_cluster_ids"] == [
        "cluster_a",
        "cluster_b",
    ]


def test_assign_multi_cluster_final_lexicographic_tie_break() -> None:
    chains = [
        _chain(
            "Z", "cluster_b", residues=10, atoms=30, distance=2.5,
            seq="f" * 64,
        ),
        _chain(
            "A", "cluster_a", residues=10, atoms=30, distance=2.5,
            seq="1" * 64,
        ),
    ]
    result = protocol.assign_binding_chain_cluster("9LEX", chains)
    assert result["assigned_cluster_id"] == "cluster_a"
    assert result["tie_break_reason"] == (
        "lexicographic_cluster_id_min_seq_sha256_min_auth_asym_id"
    )
    assert result["leakage_audit_cluster_ids"] == [
        "cluster_a",
        "cluster_b",
    ]
    # Reverse order still returns the same determination.
    assert protocol.assign_binding_chain_cluster(
        "9LEX", list(reversed(chains))
    ) == result


def test_assign_multi_cluster_union_of_all_contacting_clusters() -> None:
    chains = [
        _chain(
            "A", "cluster_3", residues=4, atoms=10, distance=4.5,
            seq="3" * 64,
        ),
        _chain(
            "B", "cluster_1", residues=20, atoms=90, distance=1.5,
            seq="1" * 64,
        ),
        _chain(
            "C", "cluster_2", residues=8, atoms=30, distance=3.0,
            seq="2" * 64,
        ),
        _chain(
            "D", "cluster_3", residues=6, atoms=20, distance=3.5,
            seq="3" * 64,
        ),
    ]
    result = protocol.assign_binding_chain_cluster("9UNION", chains)
    assert result["status"] == "ASSIGNED"
    assert result["assigned_cluster_id"] == "cluster_1"
    assert result["tie_break_reason"] == "total_contact_residue_count"
    assert result["all_contacting_cluster_ids"] == [
        "cluster_1",
        "cluster_2",
        "cluster_3",
    ]
    assert result["leakage_audit_cluster_ids"] == [
        "cluster_1",
        "cluster_2",
        "cluster_3",
    ]
    agg3 = result["aggregated_clusters"]["cluster_3"]
    assert agg3["total_contact_residue_count"] == 10
    assert agg3["total_contact_atom_count"] == 30
    assert agg3["min_heavy_atom_distance_angstrom"] == 3.5


def test_assign_contact_cutoff_boundary_and_filters() -> None:
    at_cutoff = _chain("A", "cluster_edge", distance=5.0)
    just_outside = _chain(
        "B", "cluster_out", residues=0, atoms=0, distance=5.0001,
        seq="b" * 64,
    )
    result = protocol.assign_binding_chain_cluster(
        "9EDGE", [at_cutoff, just_outside]
    )
    assert result["status"] == "ASSIGNED"
    assert result["assigned_cluster_id"] == "cluster_edge"
    assert result["all_contacting_cluster_ids"] == ["cluster_edge"]

    zero_residue = _chain(
        "C", "cluster_zero_res", residues=0, atoms=0, distance=5.5,
        seq="c" * 64,
    )
    zero_atoms = _chain(
        "D", "cluster_zero_atoms", residues=0, atoms=0, distance=6.0,
        seq="d" * 64,
    )
    result = protocol.assign_binding_chain_cluster(
        "9FILTER", [at_cutoff, zero_residue, zero_atoms]
    )
    assert result["status"] == "ASSIGNED"
    assert result["assigned_cluster_id"] == "cluster_edge"

    stricter = protocol.assign_binding_chain_cluster(
        "9CUT", [_chain("A", "cluster_x", distance=4.5)],
        contact_cutoff_angstrom=4.0,
    )
    assert stricter["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert stricter["is_usable_for_sealed_r5"] is False
    assert stricter["contact_cutoff_angstrom"] == 4.0


def test_assign_fail_closed_when_no_contacting_chain() -> None:
    empty = protocol.assign_binding_chain_cluster("9EMPTY", [])
    assert empty["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert empty["assigned_cluster_id"] is None
    assert empty["is_usable_for_sealed_r5"] is False
    assert empty["fail_closed_reason"]
    assert empty["leakage_audit_cluster_ids"] == []
    assert empty["attribution_mode"] is None

    no_contacts = protocol.assign_binding_chain_cluster(
        "9NOCONTACT",
        [
            _chain(
                "A", "cluster_a", residues=0, atoms=0, distance=6.0,
                seq="a" * 64,
            ),
            _chain(
                "B", "cluster_b", residues=0, atoms=0, distance=6.0,
                seq="b" * 64,
            ),
            _chain(
                "C", "cluster_c", residues=0, atoms=0, distance=6.0,
                seq="c" * 64,
            ),
        ],
    )
    assert no_contacts["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert no_contacts["assigned_cluster_id"] is None
    assert no_contacts["is_usable_for_sealed_r5"] is False
    assert no_contacts["fail_closed_reason"]
    assert no_contacts["validation_errors"] == []
    assert no_contacts["observed_raw_cluster_ids"] == [
        "cluster_a",
        "cluster_b",
        "cluster_c",
    ]
    assert no_contacts["leakage_audit_cluster_ids"] == []


def test_assign_fail_closed_when_contacting_chain_lacks_metadata() -> None:
    bad_cluster = _chain("B", "", distance=2.0)
    result = protocol.assign_binding_chain_cluster(
        "9MISS",
        [_chain("A", "cluster_valid", distance=3.0), bad_cluster],
    )
    assert result["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert result["assigned_cluster_id"] is None
    assert result["is_usable_for_sealed_r5"] is False
    assert "missing_cluster_id_for_contacting_chain:B" in (
        result["fail_closed_reason"]
    )
    assert result["leakage_audit_cluster_ids"] == ["cluster_valid"]
    assert result["unresolved_contacting_chain_ids"] == ["B"]

    bad_seq = _chain("C", "cluster_valid2", distance=2.0, seq="")
    result = protocol.assign_binding_chain_cluster(
        "9MISS2",
        [_chain("A", "cluster_valid", distance=3.0), bad_seq],
    )
    assert result["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert result["assigned_cluster_id"] is None
    assert result["is_usable_for_sealed_r5"] is False
    assert "missing_seq_sha256_for_contacting_chain:C" in (
        result["fail_closed_reason"]
    )
    assert result["leakage_audit_cluster_ids"] == [
        "cluster_valid",
        "cluster_valid2",
    ]
    assert result["unresolved_contacting_chain_ids"] == ["C"]

    missing_keys = {"auth_asym_id": "D", "contact_residue_count": 5}
    result = protocol.assign_binding_chain_cluster(
        "9MISS3", [missing_keys]
    )
    assert result["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert result["is_usable_for_sealed_r5"] is False


def test_assign_ignores_noncontacting_chain_missing_metadata() -> None:
    outsider_missing = _chain(
        "B", "", residues=0, atoms=0, distance=5.5,
        seq="b" * 64,
    )
    zero_residue_missing = _chain(
        "C", "", residues=0, atoms=0, distance=6.0,
        seq="c" * 64,
    )
    result = protocol.assign_binding_chain_cluster(
        "9IGNORE",
        [
            _chain("A", "cluster_valid", distance=3.0),
            outsider_missing,
            zero_residue_missing,
        ],
    )
    assert result["status"] == "ASSIGNED"
    assert result["assigned_cluster_id"] == "cluster_valid"
    assert result["is_usable_for_sealed_r5"] is True
    assert result["leakage_audit_cluster_ids"] == ["cluster_valid"]


def test_assign_malformed_entries_and_invalid_arguments() -> None:
    non_mapping_chain = protocol.assign_binding_chain_cluster(
        "9MAL", ["not-a-chain"]  # type: ignore[list-item]
    )
    assert non_mapping_chain["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert non_mapping_chain["is_usable_for_sealed_r5"] is False

    negative_contacts = _chain(
        "A", "cluster_a", residues=-1, distance=2.0
    )
    result = protocol.assign_binding_chain_cluster(
        "9NEG", [negative_contacts]
    )
    assert result["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert result["is_usable_for_sealed_r5"] is False

    with pytest.raises(ValueError):
        protocol.assign_binding_chain_cluster("", [])
    with pytest.raises(TypeError):
        protocol.assign_binding_chain_cluster(
            "9TYPE", "not-a-sequence"  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError):
        protocol.assign_binding_chain_cluster(
            "9CUTOFF", [], contact_cutoff_angstrom=0.0
        )
    with pytest.raises(ValueError):
        protocol.assign_binding_chain_cluster(
            "9CUTOFF", [], contact_cutoff_angstrom=float("nan")
        )


def test_batch_assign_summary_counts_and_inputs() -> None:
    assignments = {
        "9SINGLE": [
            _chain(
                "A", "cluster_single", distance=2.0, seq="1" * 64
            )
        ],
        "9HOMO": [
            _chain(
                "A", "cluster_homo", distance=2.0, seq="2" * 64
            ),
            _chain(
                "B", "cluster_homo", distance=3.0, seq="2" * 64
            ),
        ],
        "9MULTI": [
            _chain(
                "A", "cluster_m1", residues=20, distance=2.0,
                seq="3" * 64,
            ),
            _chain(
                "B", "cluster_m2", residues=5, distance=1.0,
                seq="4" * 64,
            ),
        ],
        "9UNKNOWN": [
            _chain(
                "A", "cluster_single", residues=0, atoms=0,
                distance=6.0, seq="1" * 64,
            )
        ],
    }
    summary = protocol.assign_binding_chain_clusters_batch(assignments)
    assert summary["total_pdbs"] == 4
    assert summary["assigned_count"] == 3
    assert summary["assigned_single_cluster_count"] == 2
    assert summary["assigned_multi_cluster_interface_count"] == 1
    assert summary["fail_closed_unknown_count"] == 1
    assert summary["unique_cluster_count"] == 3
    assert summary["unique_assigned_cluster_ids"] == [
        "cluster_homo",
        "cluster_m1",
        "cluster_single",
    ]
    assert summary["leakage_audit_unique_cluster_ids"] == [
        "cluster_homo",
        "cluster_m1",
        "cluster_m2",
        "cluster_single",
    ]
    assert [row["pdb_id"] for row in summary["results"]] == [
        "9HOMO",
        "9MULTI",
        "9SINGLE",
        "9UNKNOWN",
    ]

    sequence_input = [
        {
            "pdb_id": "9SINGLE",
            "contacting_chains": assignments["9SINGLE"],
        },
        {
            "pdb_id": "9MULTI",
            "chains": assignments["9MULTI"],
        },
    ]
    seq_summary = protocol.assign_binding_chain_clusters_batch(
        sequence_input
    )
    assert seq_summary["total_pdbs"] == 2
    assert seq_summary["assigned_single_cluster_count"] == 1
    assert seq_summary["assigned_multi_cluster_interface_count"] == 1
    assert seq_summary["fail_closed_unknown_count"] == 0

    with pytest.raises(ValueError):
        protocol.assign_binding_chain_clusters_batch(
            [
                {"pdb_id": "9DUP", "contacting_chains": []},
                {"pdb_id": "9DUP", "contacting_chains": []},
            ]
        )
    with pytest.raises(TypeError):
        protocol.assign_binding_chain_clusters_batch("bad")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        protocol.assign_binding_chain_clusters_batch(
            [{"pdb_id": "9MISSING"}]
        )


# ---------------------------------------------------------------------------
# Exact McNemar, Holm-Bonferroni, power, and MDE tests
# ---------------------------------------------------------------------------


def test_exact_mcnemar_known_values() -> None:
    # Stage 1.5 pooled BB_OVERLAP_NOT_DETECTED Drug-like 398: 39/31.
    p39_31 = protocol.exact_mcnemar_two_sided_p(39, 31)
    assert p39_31 == pytest.approx(0.40296307504607976, rel=1e-12)
    assert f"{p39_31:.4f}" == "0.4030"
    # 17 vs 7 -> 0.063914...
    p17_7 = protocol.exact_mcnemar_two_sided_p(17, 7)
    assert p17_7 == pytest.approx(0.06391465663909912, rel=1e-12)
    assert f"{p17_7:.4f}" == "0.0639"
    # Sealed-R4-Drug-style 14 vs 4 -> 0.0308837890625.
    p14_4 = protocol.exact_mcnemar_two_sided_p(14, 4)
    assert p14_4 == pytest.approx(0.0308837890625, rel=1e-12)
    assert f"{p14_4:.5f}" == "0.03088"
    # Stage 1.5 SITE 5-cohort raw discordant pairs.
    assert protocol.exact_mcnemar_two_sided_p(13, 3) == pytest.approx(
        0.021270751953125, rel=1e-12
    )
    assert protocol.exact_mcnemar_two_sided_p(7, 11) == pytest.approx(
        0.480682373046875, rel=1e-12
    )
    assert protocol.exact_mcnemar_two_sided_p(15, 8) == pytest.approx(
        0.21003961563110352, rel=1e-12
    )
    assert protocol.exact_mcnemar_two_sided_p(9, 8) == 1.0
    assert protocol.exact_mcnemar_two_sided_p(17, 9) == pytest.approx(
        0.16863754391670227, rel=1e-12
    )
    assert protocol.exact_mcnemar_two_sided_p(22, 7) == pytest.approx(
        0.008130058646202087, rel=1e-12
    )
    assert protocol.exact_mcnemar_two_sided_p(62, 38) == pytest.approx(
        0.020978735677851718, rel=1e-12
    )
    assert protocol.exact_mcnemar_two_sided_p(68, 43) == pytest.approx(
        0.02229795480194799, rel=1e-12
    )
    assert protocol.exact_mcnemar_two_sided_p(10, 12) == pytest.approx(
        0.8318119049072266, rel=1e-12
    )
    assert protocol.exact_mcnemar_two_sided_p(0, 0) == 1.0
    assert protocol.exact_mcnemar_two_sided_p(1, 0) == 1.0
    assert protocol.exact_mcnemar_two_sided_p(5, 0) == pytest.approx(0.0625)
    assert protocol.exact_mcnemar_two_sided_p(2, 0) == pytest.approx(0.5)
    # Symmetry.
    assert protocol.exact_mcnemar_two_sided_p(39, 31) == (
        protocol.exact_mcnemar_two_sided_p(31, 39)
    )


def test_exact_mcnemar_large_n_and_validation() -> None:
    # Large-N log-space branch remains finite and near 1 for near tie.
    p_large = protocol.exact_mcnemar_two_sided_p(1200, 1150)
    assert 0.0 < p_large <= 1.0
    assert p_large == pytest.approx(0.3121152367085312, rel=1e-9)
    # Extreme imbalance stays positive/finite at moderate-large N.
    p_small = protocol.exact_mcnemar_two_sided_p(1300, 1000)
    assert 0.0 <= p_small < 1e-6
    for bad in ((-1, 0), (0, -1), (True, 1), (1.0, 2), (None, 0)):
        with pytest.raises(ValueError):
            protocol.exact_mcnemar_two_sided_p(*bad)  # type: ignore[arg-type]


def test_holm_bonferroni_known_values_and_sequences() -> None:
    pvals = {"a": 0.01, "b": 0.04, "c": 0.035, "d": 0.005}
    holm = protocol.holm_bonferroni_adjust(pvals)
    assert holm["d"] == pytest.approx(0.02)
    assert holm["a"] == pytest.approx(0.03)
    assert holm["c"] == pytest.approx(0.07)
    assert holm["b"] == pytest.approx(0.07)
    assert all(holm[k] <= min(1.0, pvals[k] * 4) + 1e-12 for k in pvals)
    assert protocol.holm_bonferroni_adjust([0.01, 0.04, 0.035, 0.005]) == (
        pytest.approx([0.03, 0.07, 0.07, 0.02])
    )
    assert protocol.holm_bonferroni_adjust({}) == {}
    assert protocol.holm_bonferroni_adjust([]) == []
    assert protocol.holm_bonferroni_adjust({"only": 0.2}) == {
        "only": 0.2
    }
    assert protocol.holm_bonferroni_adjust([0.2]) == [0.2]
    capped = protocol.holm_bonferroni_adjust(
        {"a": 0.6, "b": 0.9, "c": 0.8}
    )
    assert all(0.0 <= v <= 1.0 for v in capped.values())
    assert capped["a"] == pytest.approx(1.0)

    # Stage 1.5 SITE_CLEAN_BIDIR 5-cohort family: Sealed-R4-Drug raw
    # p=0.021270751953 -> Holm=0.106353759766 (f"{:.5f}" == "0.10635").
    site_p = {
        "CASF-85": protocol.exact_mcnemar_two_sided_p(7, 11),
        "PB-120": protocol.exact_mcnemar_two_sided_p(15, 8),
        "PB-Unseen-100": protocol.exact_mcnemar_two_sided_p(9, 8),
        "Sealed-R3": protocol.exact_mcnemar_two_sided_p(17, 9),
        "Sealed-R4-Drug": protocol.exact_mcnemar_two_sided_p(13, 3),
    }
    adjusted = protocol.holm_bonferroni_adjust(site_p)
    assert adjusted["Sealed-R4-Drug"] == pytest.approx(
        0.106353759765625, abs=1e-12
    )
    assert f"{adjusted['Sealed-R4-Drug']:.5f}" == "0.10635"
    assert adjusted["CASF-85"] == pytest.approx(0.96136474609375, abs=1e-12)
    assert adjusted["PB-120"] == pytest.approx(0.6745501756668091, abs=1e-12)
    assert adjusted["Sealed-R3"] == pytest.approx(
        0.6745501756668091, abs=1e-12
    )
    assert adjusted["PB-Unseen-100"] == 1.0
    assert adjusted["Sealed-R4-Drug"] > 0.05

    for bad in (
        {"bad": 1.5},
        {"bad": -0.01},
        {"bad": float("nan")},
        {"bad": float("inf")},
        {"bad": True},
    ):
        with pytest.raises(ValueError):
            protocol.holm_bonferroni_adjust(bad)
    with pytest.raises(ValueError):
        protocol.holm_bonferroni_adjust([0.1, 1.1])
    with pytest.raises(TypeError):
        protocol.holm_bonferroni_adjust("0.05")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        protocol.holm_bonferroni_adjust(None)  # type: ignore[arg-type]


def test_mcnemar_power_and_mde_exact_enumeration_and_monotonicity() -> None:
    results = {}
    for n in (100, 150, 180):
        result = protocol.compute_mcnemar_power_and_mde(
            n, discordance_rate=0.25, alpha=0.05, target_power=0.80
        )
        results[n] = result
        assert result["n_clusters"] == n
        assert result["discordance_rate"] == 0.25
        assert result["discordant_pairs_m"] == round(n * 0.25)
        assert result["alpha"] == 0.05
        assert result["target_power"] == 0.8
        assert result["test"] == "exact_two_sided_mcnemar"
        rows = result["power_by_delta"]
        assert [row["delta_pp"] for row in rows] == [
            5.0,
            8.0,
            10.0,
            12.0,
            15.0,
        ]
        assert all(0.0 <= row["exact_power"] <= 1.0 for row in rows)
        assert all(
            0.0 <= row["normal_approximation_power"] <= 1.0
            for row in rows
        )
        powers = [row["exact_power"] for row in rows]
        assert powers == sorted(powers)
        mde = result["mde"]
        assert mde["target_power"] == 0.8
        assert mde["alpha"] == 0.05
        assert mde["discordant_pairs_m"] == result["discordant_pairs_m"]
        assert 0.0 < mde["exact_enumeration_delta_fraction"] < 0.25
        assert mde["exact_enumeration_delta_percent_points"] == pytest.approx(
            mde["exact_enumeration_delta_fraction"] * 100.0, abs=1e-5
        )
        assert mde["exact_enumeration_power_at_mde"] == pytest.approx(
            0.80, abs=0.01
        )
        assert 0.0 < mde["normal_approximation_delta_fraction"] < 0.25

    # Cluster-unit precision improves monotonically with N at d=0.25.
    mde_100 = results[100]["mde"]["exact_enumeration_delta_fraction"]
    mde_150 = results[150]["mde"]["exact_enumeration_delta_fraction"]
    mde_180 = results[180]["mde"]["exact_enumeration_delta_fraction"]
    assert mde_150 < mde_100
    assert mde_180 < mde_150
    assert results[180]["mde"]["exact_enumeration_delta_percent_points"] < (
        results[150]["mde"]["exact_enumeration_delta_percent_points"]
    )
    assert results[150]["mde"]["exact_enumeration_delta_percent_points"] < (
        results[100]["mde"]["exact_enumeration_delta_percent_points"]
    )

    # Across the full discordance-rate grid, MDE is strictly smaller for
    # larger N and increases as discordance rate increases at fixed N.
    for rate in (0.15, 0.20, 0.25, 0.30):
        values = [
            protocol.compute_mcnemar_power_and_mde(n, discordance_rate=rate)[
                "mde"
            ]["exact_enumeration_delta_fraction"]
            for n in (100, 150, 180)
        ]
        assert values[0] > values[1] > values[2]
    for n in (100, 150, 180):
        rates = [
            protocol.compute_mcnemar_power_and_mde(n, discordance_rate=rate)[
                "mde"
            ]["exact_enumeration_delta_fraction"]
            for rate in (0.15, 0.20, 0.25, 0.30)
        ]
        assert rates == sorted(rates)
        assert rates[0] < rates[-1]

    # Direct independent check of one exact power cell.
    m = 25
    p_b_only = 0.5 + 0.10 / (2.0 * 0.25)
    total = 0.0
    for k in range(m + 1):
        p_val = protocol.exact_mcnemar_two_sided_p(k, m - k)
        if p_val <= 0.05 + 1e-12:
            total += (
                math.comb(m, k)
                * (p_b_only**k)
                * ((1.0 - p_b_only) ** (m - k))
            )
    row_10 = next(
        row
        for row in results[100]["power_by_delta"]
        if row["delta_pp"] == 10.0
    )
    assert row_10["exact_power"] == pytest.approx(total, abs=1e-10)


def test_mcnemar_power_and_mde_validation_and_edge() -> None:
    for bad_n in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            protocol.compute_mcnemar_power_and_mde(bad_n)  # type: ignore[arg-type]
    for bad_d in (0.0, -0.1, 1.1, float("nan"), True):
        with pytest.raises(ValueError):
            protocol.compute_mcnemar_power_and_mde(
                100, discordance_rate=bad_d  # type: ignore[arg-type]
            )
    for bad_alpha in (0.0, 1.0, -0.1, float("inf")):
        with pytest.raises(ValueError):
            protocol.compute_mcnemar_power_and_mde(100, alpha=bad_alpha)
    for bad_target in (0.0, 1.0, 1.2, float("nan")):
        with pytest.raises(ValueError):
            protocol.compute_mcnemar_power_and_mde(
                100, target_power=bad_target
            )
    edge = protocol.compute_mcnemar_power_and_mde(1, discordance_rate=0.1)
    assert edge["discordant_pairs_m"] == 0
    assert all(row["exact_power"] == 0.0 for row in edge["power_by_delta"])
    assert edge["mde"]["exact_enumeration_delta_fraction"] is None


# ---------------------------------------------------------------------------
# Pre-registered SAP contract evaluator
# ---------------------------------------------------------------------------


def test_evaluate_sap_contract_accepts_contract_sap(contract: dict) -> None:
    result = protocol.evaluate_preregistered_sap_contract(contract[SAP])
    assert result["valid"] is True
    assert result["errors"] == []
    assert result["primary_endpoint"] == protocol.PRIMARY_ENDPOINT
    assert result["primary_endpoint_count"] == 1
    assert result["secondary_endpoint_count"] == 5
    assert result["multiple_testing_correction"] == "holm_bonferroni"
    assert result["family_wise_alpha"] == 0.05
    assert result["power_and_mde_grid_verified"] is True
    assert result["n_clusters_covered"] == [100, 150, 180]
    assert result["claim_flags"] == {key: False for key in CLAIM_KEYS}
    # Full contract mapping is also accepted by extracting the SAP section.
    full_result = protocol.evaluate_preregistered_sap_contract(contract)
    assert full_result["valid"] is True
    assert full_result["errors"] == []


SAP_TAMPERS = [
    pytest.param(
        ("primary_endpoint_count",), 2, "primary_endpoint_count",
        id="sap_two_primary",
    ),
    pytest.param(
        ("primary_endpoints",), ["a", "b"], "primary_endpoints",
        id="sap_two_primary_list",
    ),
    pytest.param(
        ("multiple_testing_correction",), "bonferroni",
        "multiple_testing_correction", id="sap_missing_holm",
    ),
    pytest.param(
        ("family_wise_alpha",), 0.10, "family_wise_alpha",
        id="sap_alpha_0.10",
    ),
    pytest.param(
        ("secondary_endpoints_family",), ["top3_pb_valid_rmsd_le_2A"],
        "secondary_endpoints_family", id="sap_secondary_incomplete",
    ),
    pytest.param(
        ("exploratory_only_claims_prohibited",), False,
        "exploratory_only_claims_prohibited", id="sap_exploratory",
    ),
    pytest.param(
        ("post_hoc_subgroup_promotion_prohibited",), False,
        "post_hoc_subgroup_promotion_prohibited", id="sap_posthoc",
    ),
    pytest.param(
        ("affinity_kd_ki_pooling_prohibited",), False,
        "affinity_kd_ki_pooling_prohibited", id="sap_pooling",
    ),
    pytest.param(
        ("primary_endpoint_alpha",), 0.10, "primary_endpoint_alpha",
        id="sap_primary_alpha",
    ),
    pytest.param(
        ("primary_multiple_testing_penalty",), 0.05,
        "primary_multiple_testing_penalty", id="sap_primary_penalty",
    ),
    pytest.param(
        ("primary_endpoint_test",), "fisher_exact",
        "primary_endpoint_test", id="sap_primary_test",
    ),
    pytest.param(
        ("primary_comparator_baseline",), "vina",
        "primary_comparator_baseline", id="sap_comparator",
    ),
]


@pytest.mark.parametrize(
    ("path", "value", "expected_error"), SAP_TAMPERS
)
def test_evaluate_sap_rejects_violations(
    contract: dict,
    path: tuple[str, ...],
    value: object,
    expected_error: str,
) -> None:
    sap = copy.deepcopy(contract[SAP])
    _set_path(sap, path, value)
    result = protocol.evaluate_preregistered_sap_contract(sap)
    assert result["valid"] is False
    assert any(expected_error in error for error in result["errors"]), (
        result["errors"]
    )


def test_evaluate_sap_rejects_missing_holm_and_bad_grid(
    contract: dict,
) -> None:
    sap_no_holm = copy.deepcopy(contract[SAP])
    del sap_no_holm["multiple_testing_correction"]
    result = protocol.evaluate_preregistered_sap_contract(sap_no_holm)
    assert result["valid"] is False
    assert any(
        "Holm" in error or "multiple_testing_correction" in error
        for error in result["errors"]
    )

    sap_bad_grid = copy.deepcopy(contract[SAP])
    sap_bad_grid["power_and_mde_grid"]["150"]["power_by_delta"][0][
        "exact_power"
    ] = 0.0
    result = protocol.evaluate_preregistered_sap_contract(sap_bad_grid)
    assert result["valid"] is False
    assert _has_error_token(result, "exact_power")

    sap_missing_grid = copy.deepcopy(contract[SAP])
    del sap_missing_grid["power_and_mde_grid"]
    result = protocol.evaluate_preregistered_sap_contract(sap_missing_grid)
    assert result["valid"] is False
    assert any(
        "power_and_mde_grid" in error for error in result["errors"]
    )

    result = protocol.evaluate_preregistered_sap_contract(None)  # type: ignore[arg-type]
    assert result["valid"] is False
    assert result["errors"]
# ---------------------------------------------------------------------------
# P1-02 strict fail-closed chain input consistency guard tests
# ---------------------------------------------------------------------------


def test_p1_02_duplicate_auth_and_conflicting_seq_bypass_fails_closed() -> None:
    chains = [
        _chain(
            "A", "cluster_1", residues=10, atoms=30, distance=3.0,
            seq="e" * 64,
        ),
        _chain(
            "A", "cluster_2", residues=10, atoms=30, distance=3.0,
            seq="e" * 64,
        ),
    ]
    result = protocol.assign_binding_chain_cluster("9DUP", chains)
    assert result["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert result["assigned_cluster_id"] is None
    assert result["is_usable_for_sealed_r5"] is False
    assert result["fail_closed_reason"]
    errors = result["validation_errors"]
    assert errors
    assert any("duplicate_auth_asym_id:A" in e for e in errors), errors
    assert any(
        "conflicting_cluster_id_for_seq_sha256" in e for e in errors
    ), errors
    assert result["observed_raw_cluster_ids"] == [
        "cluster_1",
        "cluster_2",
    ]
    assert result["leakage_audit_cluster_ids"] == [
        "cluster_1",
        "cluster_2",
    ]


def test_p1_02_zero_atom_contradictory_chain_never_silently_dropped() -> None:
    chains = [
        _chain(
            "A", "cluster_good", residues=10, atoms=30, distance=3.0,
            seq="a" * 64,
        ),
        _chain(
            "B", "cluster_bad", residues=4, atoms=0, distance=3.0,
            seq="b" * 64,
        ),
    ]
    result = protocol.assign_binding_chain_cluster("9ZERO", chains)
    assert result["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert result["assigned_cluster_id"] is None
    assert result["is_usable_for_sealed_r5"] is False
    assert result["fail_closed_reason"]
    assert result["validation_errors"]
    assert result["observed_raw_cluster_ids"] == [
        "cluster_bad",
        "cluster_good",
    ]
    assert result["leakage_audit_cluster_ids"] == [
        "cluster_bad",
        "cluster_good",
    ]
    assert any(
        "within_contact_cutoff_with_zero_contacts:B" in e
        or "contact_residue_count_positive_with_zero_contact_atom_count:B"
        in e
        for e in result["validation_errors"]
    ), result["validation_errors"]


@pytest.mark.parametrize(
    "bad_chain",
    [
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=4, atoms=3, distance=3.0,
                seq="b" * 64,
            ),
            id="atoms_lt_residues",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=4, atoms=10, distance=5.5,
                seq="b" * 64,
            ),
            id="positive_contacts_beyond_cutoff",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=0, atoms=0, distance=5.0,
                seq="b" * 64,
            ),
            id="within_cutoff_zero_contacts_at_boundary",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=0, atoms=10, distance=3.0,
                seq="b" * 64,
            ),
            id="atoms_without_residues",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=10, atoms=30, distance=0.0,
                seq="b" * 64,
            ),
            id="zero_distance",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=10, atoms=30,
                distance=float("nan"), seq="b" * 64,
            ),
            id="nan_distance",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=10, atoms=30,
                distance=float("inf"), seq="b" * 64,
            ),
            id="inf_distance",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=True, atoms=30, distance=3.0,
                seq="b" * 64,
            ),
            id="bool_residue_count",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=10, atoms=True, distance=3.0,
                seq="b" * 64,
            ),
            id="bool_atom_count",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=-1, atoms=30, distance=3.0,
                seq="b" * 64,
            ),
            id="negative_residue_count",
        ),
        pytest.param(
            _chain(
                "B", "cluster_bad", residues=10, atoms=-1, distance=3.0,
                seq="b" * 64,
            ),
            id="negative_atom_count",
        ),
        pytest.param(
            {
                "auth_asym_id": "B",
                "cluster_id": "cluster_bad",
                "seq_sha256": "b" * 64,
                "contact_residue_count": 10,
                "min_heavy_atom_distance_angstrom": 3.0,
            },
            id="missing_atom_count",
        ),
        pytest.param(
            {
                "auth_asym_id": "B",
                "cluster_id": "cluster_bad",
                "seq_sha256": "b" * 64,
                "contact_atom_count": 30,
                "min_heavy_atom_distance_angstrom": 3.0,
            },
            id="missing_residue_count",
        ),
        pytest.param(
            {
                "auth_asym_id": "B",
                "cluster_id": "cluster_bad",
                "seq_sha256": "b" * 64,
                "contact_residue_count": 10,
                "contact_atom_count": 30,
            },
            id="missing_distance",
        ),
    ],
)
def test_p1_02_logical_contradictions_fail_closed(bad_chain: dict) -> None:
    good = _chain(
        "A", "cluster_good", residues=10, atoms=30, distance=3.0,
        seq="a" * 64,
    )
    result = protocol.assign_binding_chain_cluster(
        "9CON", [good, bad_chain]
    )
    assert result["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert result["assigned_cluster_id"] is None
    assert result["is_usable_for_sealed_r5"] is False
    assert result["validation_errors"]
    assert "cluster_good" in result["observed_raw_cluster_ids"]
    assert "cluster_good" in result["leakage_audit_cluster_ids"]
    if bad_chain.get("cluster_id") == "cluster_bad":
        assert "cluster_bad" in result["observed_raw_cluster_ids"]
        assert "cluster_bad" in result["leakage_audit_cluster_ids"]


def test_p1_02_missing_auth_and_duplicate_auth_fail_closed() -> None:
    good = _chain(
        "A", "cluster_good", residues=10, atoms=30, distance=3.0,
        seq="a" * 64,
    )
    missing_auth = _chain(
        "", "cluster_bad", residues=10, atoms=30, distance=3.0,
        seq="b" * 64,
    )
    result = protocol.assign_binding_chain_cluster(
        "9AUTH", [good, missing_auth]
    )
    assert result["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert result["is_usable_for_sealed_r5"] is False
    assert any(
        "missing_auth_asym_id_for_contacting_chain" in e
        for e in result["validation_errors"]
    ), result["validation_errors"]
    assert result["observed_raw_cluster_ids"] == [
        "cluster_bad",
        "cluster_good",
    ]
    assert result["leakage_audit_cluster_ids"] == [
        "cluster_bad",
        "cluster_good",
    ]

    duplicate = protocol.assign_binding_chain_cluster(
        "9DUPID",
        [
            _chain(
                "A", "cluster_good", residues=4, atoms=10, distance=4.0,
                seq="a" * 64,
            ),
            _chain(
                "A", "cluster_good", residues=4, atoms=10, distance=4.0,
                seq="a" * 64,
            ),
        ],
    )
    assert duplicate["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert duplicate["is_usable_for_sealed_r5"] is False
    assert any(
        "duplicate_auth_asym_id:A" in e
        for e in duplicate["validation_errors"]
    )


def test_p1_02_same_seq_conflicting_cluster_in_pdb_and_consistent_allowed() -> None:
    conflict = protocol.assign_binding_chain_cluster(
        "9SEQ",
        [
            _chain(
                "A", "cluster_1", residues=10, atoms=30, distance=3.0,
                seq="e" * 64,
            ),
            _chain(
                "B", "cluster_2", residues=10, atoms=30, distance=3.0,
                seq="e" * 64,
            ),
        ],
    )
    assert conflict["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert conflict["is_usable_for_sealed_r5"] is False
    assert any(
        "conflicting_cluster_id_for_seq_sha256" in e
        for e in conflict["validation_errors"]
    )
    assert conflict["observed_raw_cluster_ids"] == [
        "cluster_1",
        "cluster_2",
    ]

    consistent = protocol.assign_binding_chain_cluster(
        "9SEQOK",
        [
            _chain(
                "A", "cluster_1", residues=10, atoms=30, distance=3.0,
                seq="e" * 64,
            ),
            _chain(
                "B", "cluster_1", residues=5, atoms=15, distance=4.0,
                seq="e" * 64,
            ),
        ],
    )
    assert consistent["status"] == "ASSIGNED"
    assert consistent["assigned_cluster_id"] == "cluster_1"
    assert consistent["is_usable_for_sealed_r5"] is True


def test_p1_02_batch_cross_pdb_seq_cluster_conflict_fails_closed() -> None:
    summary = protocol.assign_binding_chain_clusters_batch(
        {
            "9AAA": [
                _chain(
                    "A", "cluster_1", residues=10, atoms=30, distance=3.0,
                    seq="e" * 64,
                )
            ],
            "9BBB": [
                _chain(
                    "B", "cluster_2", residues=10, atoms=30, distance=3.0,
                    seq="e" * 64,
                )
            ],
            "9CCC": [
                _chain(
                    "C", "cluster_3", residues=10, atoms=30, distance=3.0,
                    seq="f" * 64,
                )
            ],
        }
    )
    by_pdb = {row["pdb_id"]: row for row in summary["results"]}
    assert by_pdb["9AAA"]["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert by_pdb["9BBB"]["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
    assert by_pdb["9AAA"]["assigned_cluster_id"] is None
    assert by_pdb["9BBB"]["assigned_cluster_id"] is None
    assert by_pdb["9AAA"]["is_usable_for_sealed_r5"] is False
    assert by_pdb["9BBB"]["is_usable_for_sealed_r5"] is False
    assert by_pdb["9CCC"]["status"] == "ASSIGNED"
    assert by_pdb["9CCC"]["is_usable_for_sealed_r5"] is True
    assert summary["assigned_count"] == 1
    assert summary["fail_closed_unknown_count"] == 2
    assert summary["validation_errors"]
    assert "e" * 64 in summary["cross_pdb_seq_cluster_conflicts"]
    assert summary["leakage_audit_unique_cluster_ids"] == [
        "cluster_1",
        "cluster_2",
        "cluster_3",
    ]
    for pdb_id in ("9AAA", "9BBB"):
        assert by_pdb[pdb_id]["validation_errors"]
        assert by_pdb[pdb_id]["observed_raw_cluster_ids"] == [
            "cluster_1",
            "cluster_2",
        ]
        assert by_pdb[pdb_id]["leakage_audit_cluster_ids"] == [
            "cluster_1",
            "cluster_2",
        ]

    consistent = protocol.assign_binding_chain_clusters_batch(
        {
            "9AAA": [
                _chain(
                    "A", "cluster_1", residues=10, atoms=30, distance=3.0,
                    seq="e" * 64,
                )
            ],
            "9BBB": [
                _chain(
                    "B", "cluster_1", residues=10, atoms=30, distance=3.0,
                    seq="e" * 64,
                )
            ],
        }
    )
    assert consistent["assigned_count"] == 2
    assert consistent["fail_closed_unknown_count"] == 0
    assert consistent["validation_errors"] == []


@pytest.mark.parametrize("second", ["1ABC", " 1abc ", " 1AbC "])
def test_p1_04_duplicate_pdb_ids_rejected_in_both_batch_forms(second: str) -> None:
    inputs = {
        "1abc": [_chain("A", "K1", seq="a" * 64)],
        second: [_chain("B", "K2", seq="A" * 64)],
    }
    rows = [{"pdb_id": key, "chains": value} for key, value in inputs.items()]
    for batch in (inputs, rows):
        with pytest.raises(ValueError, match="duplicate pdb_id") as exc:
            protocol.assign_binding_chain_clusters_batch(batch)
        assert repr("1abc") in str(exc.value)
        assert repr(second) in str(exc.value)


def test_p1_04_normalized_digest_conflicts_and_original_ids() -> None:
    digest = "a" * 64
    original = " " + digest.upper() + " "
    first = _chain("A", "K1", seq=digest)
    second = _chain("B", "K2", seq=original)
    single = protocol.assign_binding_chain_cluster("1abc", [first, second])
    assert single["is_usable_for_sealed_r5"] is False
    assert single["leakage_audit_cluster_ids"] == ["K1", "K2"]
    assert f"conflicting_cluster_id_for_seq_sha256:{digest}:K1|K2" in (
        single["validation_errors"]
    )
    batch = protocol.assign_binding_chain_clusters_batch(
        {"1abc": [first], " 2def ": [second]}
    )
    assert batch["assigned_count"] == 0
    assert batch["fail_closed_unknown_count"] == 2
    conflict = batch["cross_pdb_seq_cluster_conflicts"][digest]
    assert conflict["cluster_ids_by_pdb"] == {"1ABC": ["K1"], "2DEF": ["K2"]}
    for row in batch["results"]:
        assert row["leakage_audit_cluster_ids"] == ["K1", "K2"]
        assert row["is_usable_for_sealed_r5"] is False
    row = batch["results"][1]
    assert row["pdb_id"] == " 2def "
    assert row["canonical_pdb_id"] == "2DEF"
    assert row["original_sequence_ids"] == [
        {"auth_asym_id": "B", "seq_sha256": original}
    ]
    valid = protocol.assign_binding_chain_cluster(
        "1abc", [first, {**second, "cluster_id": "K1"}]
    )
    assert valid["status"] == "ASSIGNED"
    assert valid["aggregated_clusters"]["K1"]["seq_sha256s"] == [digest]
    assert second["seq_sha256"] == original


@pytest.mark.parametrize(
    "bad", ["a" * 63, "a" * 65, "g" * 64, "３" * 64, "a " * 32, 123]
)
def test_p1_04_invalid_digest_retains_leakage_awareness(bad: object) -> None:
    chain = {**_chain("B", "K2"), "seq_sha256": bad}
    batch = protocol.assign_binding_chain_clusters_batch(
        {"1abc": [_chain("A", "K1"), chain]}
    )
    assert batch["assigned_count"] == 0
    assert batch["leakage_audit_unique_cluster_ids"] == ["K1", "K2"]
    row = batch["results"][0]
    assert "invalid_seq_sha256:B" in row["validation_errors"]
    assert row["is_usable_for_sealed_r5"] is False
    assert row["assigned_cluster_id"] is None


# ---------------------------------------------------------------------------
# P1-03 three-state lock-1 approval machine & snapshot-bounded temporal policy
# ---------------------------------------------------------------------------


def test_p1_03_lock1_three_state_classification() -> None:
    for n in (0, 50, 99):
        result = protocol.classify_lock1_cluster_count_status(n)
        assert result["status"] == "BLOCKED_HARD_MIN_NOT_MET"
        assert result["lock1_sealing_allowed"] is False
        assert result["cluster_count_gate_passed"] is False
        assert (
            result["requires_protocol_amendment_with_new_digest"] is False
        )
    for n in (100, 130, 149):
        result = protocol.classify_lock1_cluster_count_status(n)
        assert result["status"] == "HARD_MIN_MET_TARGET_NOT_MET"
        assert result["lock1_sealing_allowed"] is False
        assert result["cluster_count_gate_passed"] is False
        assert (
            result["requires_protocol_amendment_with_new_digest"] is True
        )
    for n in (150, 180):
        result = protocol.classify_lock1_cluster_count_status(n)
        assert result["status"] == "TARGET_MET_PENDING_OTHER_GATES"
        assert result["lock1_sealing_allowed"] is False
        assert result["cluster_count_gate_passed"] is True
        assert (
            result["requires_protocol_amendment_with_new_digest"] is False
        )
        assert result["pending_other_gates"]
    for bad_n in (-1, True, 1.5, "130", None):
        with pytest.raises(ValueError):
            protocol.classify_lock1_cluster_count_status(bad_n)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        protocol.classify_lock1_cluster_count_status(100, hard_min=151)
    with pytest.raises(ValueError):
        protocol.classify_lock1_cluster_count_status(100, target=0)


def test_p1_03_state_machine_embedded_and_tamper_fail_closed(
    contract: dict,
) -> None:
    machine = contract["lock1_approval_state_machine"]
    assert machine["hard_min"] == 100
    assert machine["target"] == 150
    assert machine["state_order"] == [
        "BLOCKED_HARD_MIN_NOT_MET",
        "HARD_MIN_MET_TARGET_NOT_MET",
        "TARGET_MET_PENDING_OTHER_GATES",
    ]
    states = machine["states"]
    assert sorted(states) == sorted(machine["state_order"])
    for state in states.values():
        assert state["lock1_sealing_allowed"] is False
    assert (
        states["HARD_MIN_MET_TARGET_NOT_MET"]["lock1_sealing_allowed"]
        is False
    )
    assert (
        states["HARD_MIN_MET_TARGET_NOT_MET"][
            "requires_protocol_amendment_with_new_digest"
        ]
        is True
    )
    assert (
        states["TARGET_MET_PENDING_OTHER_GATES"][
            "cluster_count_gate_passed"
        ]
        is True
    )
    assert (
        machine["provisional_n_130_status"]
        == "HARD_MIN_MET_TARGET_NOT_MET"
    )
    assert contract[SAP]["lock1_approval_state_machine"] == machine

    vectors = [
        (("lock1_approval_state_machine", "hard_min"), 99),
        (("lock1_approval_state_machine", "target"), 149),
        (
            (
                "lock1_approval_state_machine",
                "states",
                "HARD_MIN_MET_TARGET_NOT_MET",
                "lock1_sealing_allowed",
            ),
            True,
        ),
        (
            (
                "lock1_approval_state_machine",
                "states",
                "BLOCKED_HARD_MIN_NOT_MET",
                "lock1_sealing_allowed",
            ),
            True,
        ),
        (
            (SAP, "lock1_approval_state_machine", "hard_min"),
            99,
        ),
        (
            (
                SAP,
                "lock1_approval_state_machine",
                "states",
                "TARGET_MET_PENDING_OTHER_GATES",
                "cluster_count_gate_passed",
            ),
            False,
        ),
    ]
    for path, value in vectors:
        mutated = _tamper(contract, path, value)
        result = protocol.validate_protocol_v2_contract(mutated)
        assert result["valid"] is False, path
        assert result["digest_verified"] is True


def test_p1_03_temporal_snapshot_bound_policy_and_tamper(
    contract: dict,
) -> None:
    policy = contract["temporal_window_policy"]
    assert policy["window_boundary_mode"] == "snapshot_inclusive"
    assert policy["window_boundary_mode"] in (
        protocol.ALLOWED_WINDOW_BOUNDARY_MODES
    )
    assert policy["allowed_window_boundary_modes"] == [
        "snapshot_inclusive",
        "calendar_bounded",
    ]
    assert policy["snapshot_freeze_utc"] == (
        protocol.PROVISIONAL_SNAPSHOT_FREEZE_UTC
    )
    assert isinstance(policy["snapshot_freeze_utc"], str)
    assert policy["snapshot_freeze_utc"] != ""
    assert policy["snapshot_max_initial_release_date"] == (
        protocol.PROVISIONAL_SNAPSHOT_MAX_INITIAL_RELEASE_DATE
    )
    assert policy["provisional_pending_w1_s201_sync"] is False
    sync = policy["w1_s201_sync"]
    assert sync["status"] == "SYNCED"
    assert sync["provisional_pending"] is False
    assert sync["pending_year_spans"] == []
    assert sync["synced_2021_2025_projected_realized_clusters"][
        "strict_span_b_novel_clusters"
    ] == 262
    assert sync["synced_2021_2026_projected_realized_clusters"][
        "strict_span_b_novel_clusters"
    ] == 311
    assert sync["snapshot_max_initial_release_date"] == (
        policy["snapshot_max_initial_release_date"]
    )
    assert protocol.validate_protocol_v2_contract(contract)["valid"] is True

    vectors = [
        (
            (
                "temporal_window_policy",
                "window_boundary_mode",
            ),
            "calendar_bounded",
        ),
        (
            ("temporal_window_policy", "snapshot_freeze_utc"),
            None,
        ),
        (
            ("temporal_window_policy", "snapshot_freeze_utc"),
            "2030-01-01T00:00:00Z",
        ),
        (
            (
                "temporal_window_policy",
                "snapshot_max_initial_release_date",
            ),
            "2030-01-01",
        ),
        (
            (
                "temporal_window_policy",
                "provisional_pending_w1_s201_sync",
            ),
            True,
        ),
        (
            (
                "temporal_window_policy",
                "w1_s201_sync",
                "status",
            ),
            "PENDING_COORDINATOR_SYNC",
        ),
    ]
    for path, value in vectors:
        mutated = _tamper(contract, path, value)
        result = protocol.validate_protocol_v2_contract(mutated)
        assert result["valid"] is False, path
        assert result["digest_verified"] is True
    for field in (
        "window_boundary_mode",
        "snapshot_freeze_utc",
        "snapshot_max_initial_release_date",
        "provisional_pending_w1_s201_sync",
        "w1_s201_sync",
    ):
        mutated = _delete(contract, ("temporal_window_policy", field))
        result = protocol.validate_protocol_v2_contract(mutated)
        assert result["valid"] is False, field


# ---------------------------------------------------------------------------
# P2-01 SAP semantic loopholes, unconditional exact power, effect disclosure
# ---------------------------------------------------------------------------


def test_p2_01_contract_sap_new_exact_fields(contract: dict) -> None:
    sap = contract[SAP]
    assert sap["power_analysis_unit"] == (
        "independent_binding_chain_cluster"
    )
    assert sap["mde_target_power"] == 0.80
    assert sap["mde_alpha"] == 0.05
    assert sap["mde_delta_grid_percent_points"] == [
        5.0,
        8.0,
        10.0,
        12.0,
        15.0,
    ]
    assert sap["mde_discordance_rate_grid"] == [0.15, 0.2, 0.25, 0.3]
    assert "unconditional_mde_discordance_sensitivity_grid" in sap
    assert "unconditional_power_and_mde_grid" in sap
    assert "effect_size_power_reality_disclosure" in sap


SAP_SEMANTIC_TAMPERS = [
    pytest.param(("mde_target_power",), 0.2, id="mde_target_power_0.2"),
    pytest.param(("mde_target_power",), 0.9, id="mde_target_power_0.9"),
    pytest.param(("mde_alpha",), 0.10, id="mde_alpha_0.10"),
    pytest.param(("power_analysis_unit",), "atom", id="unit_atom"),
    pytest.param(
        ("power_analysis_unit",),
        "one complex per independent binding-chain cluster",
        id="unit_old_string",
    ),
    pytest.param(
        ("mde_delta_grid_percent_points",),
        [5.0, 8.0, 10.0, 12.0],
        id="delta_grid_missing",
    ),
    pytest.param(
        ("mde_delta_grid_percent_points",),
        [1.0, 5.0, 8.0, 10.0, 12.0, 15.0],
        id="delta_grid_extra",
    ),
    pytest.param(
        ("mde_discordance_rate_grid",),
        [0.15, 0.25, 0.30],
        id="discordance_grid_missing",
    ),
    pytest.param(
        ("mde_n_clusters_grid",),
        [100, 150],
        id="n_grid_missing",
    ),
    pytest.param(
        ("primary_endpoint_description",),
        "weaker endpoint description",
        id="primary_description",
    ),
    pytest.param(
        ("primary_multiple_testing_adjustment",),
        "none",
        id="primary_adjustment",
    ),
    pytest.param(
        ("power_and_mde_grid", "100", "alpha"),
        0.10,
        id="grid_alpha",
    ),
    pytest.param(
        ("power_and_mde_grid", "150", "target_power"),
        0.90,
        id="grid_target_power",
    ),
    pytest.param(
        ("power_and_mde_grid", "150", "test"),
        "fisher_exact",
        id="grid_test",
    ),
    pytest.param(
        ("power_and_mde_grid", "150", "n_clusters"),
        149,
        id="grid_n_clusters",
    ),
    pytest.param(
        (
            "power_and_mde_grid",
            "150",
            "mde",
            "exact_enumeration_delta_percent_points",
        ),
        99.0,
        id="grid_mde_percent_points",
    ),
    pytest.param(
        (
            "power_and_mde_grid",
            "150",
            "mde",
            "exact_enumeration_delta_fraction",
        ),
        0.5,
        id="grid_mde_fraction",
    ),
    pytest.param(
        (
            "power_and_mde_grid",
            "100",
            "power_by_delta",
            0,
            "exact_power",
        ),
        0.999,
        id="grid_power_row",
    ),
    pytest.param(
        (
            "mde_discordance_sensitivity_grid",
            "150",
            "0.25",
            "target_power",
        ),
        0.2,
        id="sensitivity_target_power",
    ),
    pytest.param(
        (
            "mde_discordance_sensitivity_grid",
            "150",
            "0.25",
            "alpha",
        ),
        0.1,
        id="sensitivity_alpha",
    ),
    pytest.param(
        (
            "mde_discordance_sensitivity_grid",
            "180",
            "0.30",
            "exact_enumeration_delta_percent_points",
        ),
        99.0,
        id="sensitivity_mde",
    ),
    pytest.param(
        (
            "unconditional_mde_discordance_sensitivity_grid",
            "180",
            "0.30",
            "exact_unconditional_delta_percent_points",
        ),
        99.0,
        id="unconditional_sensitivity_mde",
    ),
    pytest.param(
        (
            "unconditional_power_and_mde_grid",
            "150",
            "mde",
            "exact_unconditional_delta_fraction",
        ),
        0.5,
        id="unconditional_grid_mde",
    ),
    pytest.param(
        (
            "effect_size_power_reality_disclosure",
            "rows",
            0,
            "required_n_clusters",
        ),
        10,
        id="effect_disclosure_required_n",
    ),
    pytest.param(
        (
            "effect_size_power_reality_disclosure",
            "alpha",
        ),
        0.10,
        id="effect_disclosure_alpha",
    ),
]


@pytest.mark.parametrize(("path", "value"), SAP_SEMANTIC_TAMPERS)
def test_p2_01_sap_semantic_tamper_rejected_even_with_recomputed_digest(
    contract: dict, path: tuple, value: object
) -> None:
    mutated = _tamper(contract, (SAP,) + path, value)
    result = protocol.validate_protocol_v2_contract(mutated)
    assert result["valid"] is False, path
    assert result["digest_verified"] is True
    sap_result = protocol.evaluate_preregistered_sap_contract(
        mutated[SAP]
    )
    assert sap_result["valid"] is False, path
    assert sap_result["errors"]


def test_p2_01_missing_or_unexpected_sap_keys_fail_closed(contract: dict) -> None:
    missing = _delete(contract, (SAP, "power_analysis_unit"))
    assert protocol.validate_protocol_v2_contract(missing)["valid"] is False
    missing_disclosure = _delete(
        contract, (SAP, "effect_size_power_reality_disclosure")
    )
    assert (
        protocol.validate_protocol_v2_contract(missing_disclosure)["valid"]
        is False
    )
    extra = _tamper(contract, (SAP, "unvalidated_semantic_knob"), 123)
    result = protocol.validate_protocol_v2_contract(extra)
    assert result["valid"] is False
    assert any(
        "unvalidated_semantic_knob" in error for error in result["errors"]
    )
    extra_top = _tamper(contract, ("unvalidated_top_level_knob",), True)
    assert protocol.validate_protocol_v2_contract(extra_top)["valid"] is False


def test_p2_01_unconditional_mcnemar_power_exact_and_monotone(
    contract: dict,
) -> None:
    # Exact M distribution probabilities sum to 1.
    n_check = 150
    d_check = 0.25
    total_prob = sum(
        math.comb(n_check, m)
        * (d_check**m)
        * ((1.0 - d_check) ** (n_check - m))
        for m in range(n_check + 1)
    )
    assert total_prob == pytest.approx(1.0, abs=1e-12)

    # Independent direct joint-enumeration check of one unconditional cell.
    n_direct = 100
    d_direct = 0.25
    delta_direct = 0.10
    alpha = 0.05
    p_b_given_m = 0.5 + delta_direct / (2.0 * d_direct)
    direct_power = 0.0
    for m in range(1, n_direct + 1):
        prob_m = (
            math.comb(n_direct, m)
            * (d_direct**m)
            * ((1.0 - d_direct) ** (n_direct - m))
        )
        reject_prob = 0.0
        for b in range(m + 1):
            if protocol.exact_mcnemar_two_sided_p(b, m - b) <= alpha + 1e-12:
                reject_prob += (
                    math.comb(m, b)
                    * (p_b_given_m**b)
                    * ((1.0 - p_b_given_m) ** (m - b))
                )
        direct_power += prob_m * reject_prob
    function_power = protocol.exact_unconditional_mcnemar_power(
        n_direct, d_direct, delta_direct, alpha
    )
    assert function_power == pytest.approx(direct_power, abs=1e-12)

    for n in (100, 150, 180):
        result = protocol.compute_unconditional_mcnemar_power_and_mde(
            n,
            discordance_rate=0.25,
            alpha=0.05,
            target_power=0.80,
        )
        assert result["n_clusters"] == n
        assert result["discordance_rate"] == 0.25
        assert result["alpha"] == 0.05
        assert result["target_power"] == 0.8
        assert result["test"] == "exact_two_sided_mcnemar"
        assert result["discordance_distribution_total_probability"] == (
            pytest.approx(1.0, abs=1e-12)
        )
        rows = result["power_by_delta"]
        assert [row["delta_pp"] for row in rows] == [
            5.0,
            8.0,
            10.0,
            12.0,
            15.0,
        ]
        powers = [row["exact_power"] for row in rows]
        assert powers == sorted(powers)
        assert all(0.0 <= power <= 1.0 for power in powers)
        for row in rows:
            assert row["exact_power"] == row["exact_unconditional_power"]
            assert 0.0 <= row["conditional_fixed_m_exact_power"] <= 1.0
            assert row["p_b_only"] == pytest.approx(0.5 + (
                row["delta_pp"] / 100.0
            ) / 0.5, abs=1e-9)
        mde = result["mde"]
        assert mde["target_power"] == 0.8
        assert mde["alpha"] == 0.05
        assert mde["n_clusters"] == n
        assert mde["discordance_rate"] == 0.25
        assert 0.0 < mde["exact_unconditional_delta_fraction"] < 0.25
        assert mde["exact_unconditional_delta_percent_points"] == (
            pytest.approx(
                mde["exact_unconditional_delta_fraction"] * 100.0,
                abs=1e-5,
            )
        )
        assert mde["exact_unconditional_power_at_mde"] == pytest.approx(
            0.80, abs=1e-6
        )
        # At the conditional fixed-m MDE, unconditional power is <= the
        # conditional fixed-m power (integrating over random M costs power).
        conditional = protocol.compute_mcnemar_power_and_mde(
            n, discordance_rate=0.25, alpha=0.05, target_power=0.80
        )
        cond_mde = conditional["mde"]["exact_enumeration_delta_fraction"]
        at_cond_mde = protocol.compute_unconditional_mcnemar_power_and_mde(
            n,
            discordance_rate=0.25,
            alpha=0.05,
            target_power=0.80,
            delta=cond_mde,
        )
        unconditional_at_cond = at_cond_mde["requested_delta"][
            "exact_unconditional_power"
        ]
        assert unconditional_at_cond <= (
            conditional["mde"]["exact_enumeration_power_at_mde"] + 1e-12
        )
        assert unconditional_at_cond <= 0.80 + 1e-9

    # Monotone MDE improvements with N and degradation with d.
    for rate in (0.15, 0.20, 0.25, 0.30):
        values = [
            protocol.compute_unconditional_mcnemar_power_and_mde(
                n, discordance_rate=rate
            )["mde"]["exact_unconditional_delta_fraction"]
            for n in (100, 150, 180)
        ]
        assert values[0] > values[1] > values[2]
    for n in (100, 150, 180):
        values = [
            protocol.compute_unconditional_mcnemar_power_and_mde(
                n, discordance_rate=rate
            )["mde"]["exact_unconditional_delta_fraction"]
            for rate in (0.15, 0.20, 0.25, 0.30)
        ]
        assert values == sorted(values)
        assert values[0] < values[-1]

    # Embedded contract unconditional sensitivity grid matches recomputation.
    sap = contract[SAP]
    for n in (100, 150, 180):
        for rate in (0.15, 0.20, 0.25, 0.30):
            cell = sap["unconditional_mde_discordance_sensitivity_grid"][
                str(n)
            ][f"{rate:.2f}"]
            expected = _unconditional_mde(protocol, n, rate)
            assert cell["exact_unconditional_delta_fraction"] == (
                pytest.approx(
                    expected["exact_unconditional_delta_fraction"],
                    abs=1e-9,
                )
            )
            assert cell["target_power"] == 0.8
            assert cell["alpha"] == 0.05

    for bad_n in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            protocol.compute_unconditional_mcnemar_power_and_mde(bad_n)  # type: ignore[arg-type]
    for bad_d in (0.0, -0.1, 1.1, float("nan")):
        with pytest.raises(ValueError):
            protocol.compute_unconditional_mcnemar_power_and_mde(
                100, discordance_rate=bad_d  # type: ignore[arg-type]
            )
    with pytest.raises(ValueError):
        protocol.compute_unconditional_mcnemar_power_and_mde(
            100, discordance_rate=0.25, delta=0.30
        )
    with pytest.raises(ValueError):
        protocol.compute_unconditional_mcnemar_power_and_mde(
            100, discordance_rate=0.25, delta=-0.01
        )


def _unconditional_mde(module: object, n: int, rate: float) -> dict:
    return module.compute_unconditional_mcnemar_power_and_mde(  # type: ignore[attr-defined]
        n, discordance_rate=rate, alpha=0.05, target_power=0.80
    )["mde"]


def test_p2_01_required_n_effect_size_disclosure(contract: dict) -> None:
    disclosure = protocol.compute_required_n_for_effect_grid()
    assert contract[SAP]["effect_size_power_reality_disclosure"] == disclosure
    rows = {row["delta_pp"]: row for row in disclosure["rows"]}
    assert sorted(rows) == [2.0, 3.0, 5.0, 10.0, 12.0, 15.0]
    assert rows[2.0]["required_n_clusters"] >= 4000
    assert rows[2.0]["required_n_clusters"] <= 5000
    assert rows[3.0]["required_n_clusters"] >= 2000
    assert rows[3.0]["required_n_clusters"] <= 2300
    assert 150 <= rows[10.0]["required_n_clusters"] <= 250
    assert rows[15.0]["required_n_clusters"] < rows[10.0][
        "required_n_clusters"
    ]
    ordered = [
        rows[delta]["required_n_clusters"]
        for delta in (2.0, 3.0, 5.0, 10.0, 12.0, 15.0)
    ]
    assert ordered == sorted(ordered, reverse=True)
    assert disclosure["required_n_clusters_by_delta_pp"] == {
        "2.0": rows[2.0]["required_n_clusters"],
        "3.0": rows[3.0]["required_n_clusters"],
        "5.0": rows[5.0]["required_n_clusters"],
        "10.0": rows[10.0]["required_n_clusters"],
        "12.0": rows[12.0]["required_n_clusters"],
        "15.0": rows[15.0]["required_n_clusters"],
    }
    assert disclosure["n_clusters_at_target"] == 150
    assert disclosure["exact_conditional_mde_at_target_percent_points"] == (
        pytest.approx(11.548372, abs=1e-6)
    )
    assert disclosure["exact_unconditional_mde_at_target_percent_points"] > (
        disclosure["exact_conditional_mde_at_target_percent_points"]
    )
    assert disclosure["power_analysis_unit"] == (
        "independent_binding_chain_cluster"
    )
    assert "2,180-4,900" in disclosure["interpretation"]
    assert "11.5-12" in disclosure["interpretation"]
    assert "exact" in disclosure["exact_note"].lower()
    assert all("normal approximation" in row["exact_note"] for row in disclosure["rows"])


# ---------------------------------------------------------------------------
# Committed evidence JSON and CLI
# ---------------------------------------------------------------------------


def test_committed_evidence_json_is_valid_and_small() -> None:
    assert EVIDENCE_JSON.is_file()
    raw = EVIDENCE_JSON.read_bytes()
    assert len(raw) < 2 * 1024 * 1024
    payload = json.loads(raw.decode("utf-8"))
    assert payload["schema_id"] == protocol.SCHEMA_ID
    assert payload["status"] == "DRAFT_AWAITING_OWNER_APPROVAL"
    result = protocol.validate_protocol_v2_contract(payload)
    assert result == {
        "valid": True,
        "errors": [],
        "digest_verified": True,
    }
    assert payload["protocol_sha256"] == (
        protocol.compute_protocol_v2_digest(payload)
    )
    assert payload["claim_flags"] == {key: False for key in CLAIM_KEYS}
    assert payload["locked_v1_exists"] is False
    assert payload["vault_sealed"] is False
    assert payload["G4_STATUS"] == "BLOCKED"
    assert payload["G6_STATUS"] == "BLOCKED"
    assert payload["STAGE2_TRAINING_AUTHORIZED"] is False
    assert payload["temporal_window_policy"]["window_start_utc"] == (
        "2021-01-01T00:00:00Z"
    )


def test_cli_main_writes_atomic_valid_json(tmp_path: Path) -> None:
    output = tmp_path / "contract.json"
    rc = protocol.main(
        [
            "--output",
            str(output),
            "--window-start-utc",
            "2021-01-01T00:00:00Z",
        ]
    )
    assert rc == 0
    assert output.is_file()
    payload = json.loads(output.read_text(encoding="utf-8"))
    protocol.assert_valid_protocol_v2_contract(payload)
    assert payload["temporal_window_policy"]["window_start_utc"] == (
        "2021-01-01T00:00:00Z"
    )
    # Atomic writer leaves no temporary file behind.
    leftovers = list(tmp_path.glob(".*tmp*"))
    assert leftovers == []


def test_large_cohort_exact_mcnemar_and_unconditional_power_overflow_safe() -> None:
    """PR #655 Codex P2: large N > 1024 must not raise OverflowError."""
    # exact_mcnemar_two_sided_p above 1,024 discordant pairs.
    assert protocol.exact_mcnemar_two_sided_p(550, 550) == pytest.approx(1.0)
    assert protocol.exact_mcnemar_two_sided_p(1000, 1000) == pytest.approx(1.0)
    p_asym = protocol.exact_mcnemar_two_sided_p(400, 700)
    assert 0.0 < p_asym < 1e-15

    # Log-space binomial PMF above 1,024 trials sums to 1.0 without overflow.
    pmf = protocol._binomial_distribution_probabilities(1100, 0.25)
    assert len(pmf) == 1101
    assert sum(pmf) == pytest.approx(1.0, abs=1e-9)

    # Exact unconditional power at N=1100 and N=2000 (default d=0.25).
    p_null = protocol.exact_unconditional_mcnemar_power(n_clusters=1100)
    assert 0.0 < p_null <= 0.055
    p_1100 = protocol.exact_unconditional_mcnemar_power(
        n_clusters=1100, discordance_rate=0.25, delta=0.05
    )
    assert 0.85 < p_1100 < 0.99
    p_2000 = protocol.exact_unconditional_mcnemar_power(
        n_clusters=2000, discordance_rate=0.25, delta=0.05
    )
    assert p_2000 > p_1100
    assert 0.98 < p_2000 <= 1.0
