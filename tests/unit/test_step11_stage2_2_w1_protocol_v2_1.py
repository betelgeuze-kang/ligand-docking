"""Tests for Step 11 Stage 2.2 W1 Sealed-R5 Protocol v2.1 amendment & freeze."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import step11_sealed_r5_protocol_v2_contract as parent  # noqa: E402
import step11_sealed_r5_protocol_v2_1_amendment as protocol  # noqa: E402

EVIDENCE_DIR = BENCH_DIR / "evidence"
CONTRACT_JSON = EVIDENCE_DIR / "step11_stage2_2_w1_protocol_v2_1_contract.json"
POPULATION_JSON = EVIDENCE_DIR / "step11_stage2_2_w1_population_freeze.json"
PARENT_CONTRACT_JSON = (
    EVIDENCE_DIR / "step11_stage2_sealed_r5_protocol_v2_contract.json"
)
OPTION_A_JSON = EVIDENCE_DIR / "step11_stage2_1_option_a.json"
V1_DOC = ROOT / "docs" / "protocols" / "SEALED_R5_PREREGISTRATION.md"
V2_DOC = ROOT / "docs" / "protocols" / "SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md"
V2_1_DOC = (
    ROOT / "docs" / "protocols" / "SEALED_R5_PROTOCOL_V2_1_AMENDMENT.md"
)
MANIFEST_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/"
    "frozen_population_1801_manifest.json"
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
MANDATE = "stage2_2_evaluation_mandate"
OPTION_BINDING = "option_a_evidence_binding"


@pytest.fixture(scope="module")
def contract() -> dict:
    return protocol.build_protocol_v2_1_amendment(
        generated_at_utc=FIXED_TIME
    )


@pytest.fixture(scope="module")
def committed_contract() -> dict:
    return json.loads(CONTRACT_JSON.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def committed_population() -> dict:
    return json.loads(POPULATION_JSON.read_text(encoding="utf-8"))


def _set_path(obj: dict, path: tuple[str, ...], value: object) -> None:
    parent_obj = obj
    for key in path[:-1]:
        parent_obj = parent_obj[key]
    parent_obj[path[-1]] = value


def _delete_path(obj: dict, path: tuple[str, ...]) -> None:
    parent_obj = obj
    for key in path[:-1]:
        parent_obj = parent_obj[key]
    del parent_obj[path[-1]]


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
        mutated["protocol_v2_1_sha256"] = (
            protocol.compute_protocol_v2_1_digest(mutated)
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
        mutated["protocol_v2_1_sha256"] = (
            protocol.compute_protocol_v2_1_digest(mutated)
        )
    return mutated


def _all_keys(obj: object) -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            keys.add(str(key))
            keys |= _all_keys(value)
    elif isinstance(obj, list):
        for item in obj:
            keys |= _all_keys(item)
    return keys


# ---------------------------------------------------------------------------
# Zero-Torch import hygiene and identity constants
# ---------------------------------------------------------------------------


def test_zero_torch_import_and_constants() -> None:
    code = (
        "import sys\n"
        "sys.modules['torch'] = None\n"
        "sys.modules['rdkit'] = None\n"
        "sys.modules['numpy'] = None\n"
        f"sys.path.insert(0, {str(BENCH_DIR)!r})\n"
        "import step11_sealed_r5_protocol_v2_1_amendment as mod\n"
        "assert sys.modules.get('torch') is None\n"
        "assert mod.SCHEMA_ID == "
        "'betelgeuze.sealed_r5_protocol_v2_1_amendment/1.0.0'\n"
        "assert mod.PROTOCOL_VERSION == '2.1.0-draft-amendment'\n"
        "assert mod.DEFAULT_WINDOW_START_UTC_V2_1 == "
        "'2015-01-01T00:00:00Z'\n"
        "assert mod.WINDOW_END_UTC_V2_1 == '2026-12-23T00:00:00Z'\n"
        "assert mod.ALLOWED_CANDIDATE_WINDOWS_V2_1 == [\n"
        "    '2025-01-01', '2024-01-01', '2023-01-01', '2022-01-01',\n"
        "    '2021-01-01', '2020-01-01', '2019-01-01', '2018-01-01',\n"
        "    '2017-01-01', '2016-01-01', '2015-01-01']\n"
        "assert mod.PARENT_PROTOCOL_V2_SHA256 == "
        "'fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1'\n"
        "assert mod.G4_STATUS == 'BLOCKED'\n"
        "assert mod.G6_STATUS == 'BLOCKED'\n"
        "assert mod.STAGE2_TRAINING_AUTHORIZED is False\n"
        "assert mod.CLAIM_FLAGS == {\n"
        "    'claim_safe': False, 'calibrated': False,\n"
        "    'scientifically_validated': False,\n"
        "    'scientific_validity_green': False,\n"
        "    'product_qualified': False}\n"
        "for name in ('build_protocol_v2_1_amendment',\n"
        "             'validate_protocol_v2_1_amendment',\n"
        "             'assert_valid_protocol_v2_1_amendment',\n"
        "             'classify_lock1_cluster_count_status_v2_1',\n"
        "             'build_population_freeze_summary',\n"
        "             'compute_protocol_v2_1_digest', 'main'):\n"
        "    assert callable(getattr(mod, name)), name\n"
        "c = mod.build_protocol_v2_1_amendment(\n"
        "    generated_at_utc='2026-01-01T00:00:00Z')\n"
        "assert c['protocol_v2_1_sha256'] == "
        "mod.CANONICAL_PROTOCOL_V2_1_SHA256\n"
        "assert mod.validate_protocol_v2_1_amendment(c)['valid'] is True\n"
        "assert sys.modules.get('torch') is None\n"
        "print('OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(ROOT),
        },
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "OK"
    assert protocol.CLAIM_FLAGS == {key: False for key in CLAIM_KEYS}
    assert protocol.G4_STATUS == protocol.G6_STATUS == "BLOCKED"
    assert protocol.STAGE2_TRAINING_AUTHORIZED is False


def test_constants_and_window_policy() -> None:
    assert protocol.SCHEMA_ID == (
        "betelgeuze.sealed_r5_protocol_v2_1_amendment/1.0.0"
    )
    assert protocol.PROTOCOL_VERSION == "2.1.0-draft-amendment"
    assert protocol.DEFAULT_WINDOW_START_UTC_V2_1 == (
        "2015-01-01T00:00:00Z"
    )
    assert protocol.WINDOW_END_UTC_V2_1 == "2026-12-23T00:00:00Z"
    assert protocol.ALLOWED_CANDIDATE_WINDOWS_V2_1 == [
        "2025-01-01",
        "2024-01-01",
        "2023-01-01",
        "2022-01-01",
        "2021-01-01",
        "2020-01-01",
        "2019-01-01",
        "2018-01-01",
        "2017-01-01",
        "2016-01-01",
        "2015-01-01",
    ]


# ---------------------------------------------------------------------------
# Contract content, digest determinism, round-trip validation
# ---------------------------------------------------------------------------


def test_contract_governance_and_amendment_identity(contract: dict) -> None:
    assert contract["schema_id"] == protocol.SCHEMA_ID
    assert contract["protocol_version"] == protocol.PROTOCOL_VERSION
    assert contract["stage"] == "STEP11_STAGE2_2_W1_PROTOCOL_V2_1_AMENDMENT"
    assert contract["status"] == (
        "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
    )
    assert contract["generated_at_utc"] == FIXED_TIME
    assert contract["parent_protocol_v2_sha256"] == (
        "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1"
    )
    assert contract["amendment_scope"] == (
        "TEMPORAL_LOWER_BOUND_EXTENSION_ONLY_2015_01_01"
    )
    assert contract["non_temporal_invariants_unchanged"] is True
    assert contract["v1_reference_doc"] == (
        "docs/protocols/SEALED_R5_PREREGISTRATION.md"
    )
    assert contract["v2_spec_doc"] == (
        "docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md"
    )
    assert contract["v2_1_spec_doc"] == (
        "docs/protocols/SEALED_R5_PROTOCOL_V2_1_AMENDMENT.md"
    )
    assert contract["v1_historical_record_preserved"] is True
    assert contract["v2_historical_record_preserved"] is True
    assert contract["locked_v1_exists"] is False
    assert contract["vault_sealed"] is False
    assert contract["stage2_training_authorized"] is False
    assert contract["STAGE2_TRAINING_AUTHORIZED"] is False
    assert contract["G4_STATUS"] == "BLOCKED"
    assert contract["G6_STATUS"] == "BLOCKED"
    assert contract["claim_flags"] == {
        key: False for key in CLAIM_KEYS
    }
    assert contract["require_lock1_freeze_before_r41_training"] is True
    assert contract["single_shot_lock2_auto_demotion"] is True
    assert contract["single_shot_lock2_auto_demotion_target"] == (
        "historical_holdout_reassessment"
    )


def test_contract_temporal_policy_only_change(contract: dict) -> None:
    policy = contract["temporal_window_policy"]
    assert policy["window_start_utc"] == "2015-01-01T00:00:00Z"
    assert policy["window_end_utc"] == "2026-12-23T00:00:00Z"
    assert policy["window_boundary_mode"] == "snapshot_inclusive"
    assert policy["snapshot_max_initial_release_date"] == (
        "2026-12-23T00:00:00Z"
    )
    assert policy["allowed_candidate_windows"] == (
        protocol.ALLOWED_CANDIDATE_WINDOWS_V2_1
    )
    assert policy["provisional_default_window_start_utc"] == (
        "2015-01-01T00:00:00Z"
    )
    assert policy["parent_protocol_v2_default_window_start_utc"] == (
        "2021-01-01T00:00:00Z"
    )
    assert policy["parent_protocol_v2_allowed_candidate_windows"] == [
        "2025-01-01",
        "2024-01-01",
        "2023-01-01",
        "2022-01-01",
        "2021-01-01",
    ]
    assert policy["amendment_scope"] == (
        "TEMPORAL_LOWER_BOUND_EXTENSION_ONLY_2015_01_01"
    )
    assert policy["rcsb_release_date_field"] == (
        "rcsb_accession_info.initial_release_date"
    )
    change = policy["temporal_change_from_parent_v2"]
    assert change["from_window_start_utc"] == "2021-01-01T00:00:00Z"
    assert change["to_window_start_utc"] == "2015-01-01T00:00:00Z"
    assert change["window_end_utc_unchanged"] == (
        "2026-12-23T00:00:00Z"
    )
    assert change["non_temporal_filters_weakened"] is False
    assert policy["provisional_pending_w1_feasibility_sync"] is False
    assert policy["provisional_pending_w1_s201_sync"] is False


def test_contract_structural_ligand_invariants(contract: dict) -> None:
    inv = contract[STRUCTURAL]
    assert inv["v1_alignment"] == "IDENTICAL_OR_TIGHTER_THAN_PROTOCOL_V1"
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


def test_contract_zero_leakage_invariants(contract: dict) -> None:
    inv = contract[LEAKAGE]
    assert inv["mmseqs2_version"] == "15-6f452"
    assert inv["mmseqs2_binary_sha256"] == (
        "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
    )
    assert inv["full_chain_seq_identity_max"] == 0.30
    assert inv["full_chain_canonical_span_rule"] == (
        "min(qcov,tcov)>=0.80"
    )
    assert "Span B" in inv["full_chain_primary_span_rule"]
    assert inv["binding_site_contact_cutoff_angstrom"] == 5.0
    assert inv["binding_site_seq_identity_max"] == 0.40
    assert inv["binding_site_alignment_mode"] == (
        "gapped_qaln_taln_residue_level"
    )
    assert inv["ligand_ecfp4_tanimoto_max"] == 0.85
    assert inv["ligand_ecfp4_morgan_radius"] == 2
    assert inv["ligand_ecfp4_nbits"] == 2048
    assert inv["exact_inchikey_overlap_allowed"] == 0
    assert inv["exact_smiles_overlap_allowed"] == 0
    assert inv["exact_pdb_overlap_allowed"] == 0
    assert inv["g4_exclusion_scope_governing"] == "strict_current_g4_scope"
    assert inv["g4_exclusion_scope_sensitivity"] == "verified_g4_scope"
    assert inv["lit_pcba_library_rows"] == 1565523
    assert inv["lit_pcba_target_count"] == 10
    assert inv["strict_scope_reference_pdb_ids"] == 21548
    assert inv["require_p4_train_cross_leakage_gate_before_lock1"] is True
    assert "G4-BindingDB-pool" in inv["prior_cohorts_excluded"]


def test_contract_cohort_diversity_and_sap(contract: dict) -> None:
    cohort = contract[COHORT]
    assert cohort["hard_min_independent_clusters"] == 100
    assert cohort["target_independent_clusters"] == 150
    assert cohort["max_complexes_per_independent_cluster"] == 1
    assert cohort["cluster_attribution_policy"] == (
        "binding_chain_anchored_5A_heavy_atom"
    )
    assert cohort["multi_cluster_interface_leakage_rule"] == (
        "union_fail_closed_all_contacting_clusters"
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
    assert sap["secondary_endpoint_count"] == 5
    assert sap["multiple_testing_correction"] == "holm_bonferroni"
    assert sap["family_wise_alpha"] == 0.05
    assert sap["mde_target_power"] == 0.80
    assert sorted(sap["power_and_mde_grid"]) == ["100", "150", "180"]
    assert sorted(sap["unconditional_power_and_mde_grid"]) == [
        "100",
        "150",
        "180",
    ]
    assert sap["effect_size_power_reality_disclosure"]["rows"]
    machine = contract["lock1_approval_state_machine"]
    assert machine["hard_min"] == 100
    assert machine["target"] == 150
    assert machine["state_order"] == [
        "BLOCKED_HARD_MIN_NOT_MET",
        "HARD_MIN_MET_TARGET_NOT_MET",
        "TARGET_MET_PENDING_OTHER_GATES",
    ]
    assert machine["states"]["HARD_MIN_MET_TARGET_NOT_MET"][
        "requires_protocol_amendment_with_new_digest"
    ] is True
    assert all(
        state["lock1_sealing_allowed"] is False
        for state in machine["states"].values()
    )


def test_contract_carries_parent_v2_invariants_verbatim(
    contract: dict,
) -> None:
    parent_contract = json.loads(
        PARENT_CONTRACT_JSON.read_text(encoding="utf-8")
    )
    assert contract["parent_protocol_v2_sha256"] == (
        parent_contract["protocol_sha256"]
    ) == "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1"
    for section in (
        STRUCTURAL,
        COHORT,
        SAP,
        "stage1_5_findings_resolution",
        "lock1_approval_state_machine",
    ):
        assert contract[section] == parent_contract[section], section
    parent_leakage = parent_contract[LEAKAGE]
    for key, value in parent_leakage.items():
        assert contract[LEAKAGE][key] == value, key
    assert contract[LEAKAGE]["lit_pcba_library_rows"] == 1565523


def test_contract_option_a_evidence_binding(contract: dict) -> None:
    binding = contract[OPTION_BINDING]
    option_a_bytes = OPTION_A_JSON.read_bytes()
    assert hashlib.sha256(option_a_bytes).hexdigest() == (
        protocol.OPTION_A_EVIDENCE_SHA256
    ) == binding["evidence_sha256"]
    assert len(option_a_bytes) == 111824 == binding["evidence_bytes"]
    option_a = json.loads(option_a_bytes)
    window = option_a["windows"]["2015_2026_snapshot"]
    assert binding["preliminary_clusters"] == 479 == window["clusters"]
    assert binding["candidates"] == 1801 == window["entries"]
    assert binding["component_sha256"] == window["component_sha256"]
    assert binding["cluster_policy_counts"] == {
        "span_b": 479,
        "span_a": 379,
        "local_strict": 110,
    }
    assert binding["local_strict_sensitivity_clusters"] == 110
    assert binding["empirical_rho"] == pytest.approx(
        option_a["historical_selected_2800_intersection"][
            "pair_weighted_rho"
        ]
    )
    assert binding["empirical_rho_rounded"] == 0.3352
    median = binding["scenario_projections"]["empirical_median"]
    evidence_median = window["historical_rho_by_scenario"][
        "empirical_median"
    ]
    assert median["expected_k"] == pytest.approx(
        evidence_median["expected_k"]
    )
    assert median["expected_k_rounded"] == 160.1
    assert median["pi_95"] == [141, 179] == evidence_median["pi_95"]
    assert median["prob_ge_150"] == pytest.approx(
        evidence_median["prob_ge_150"]
    )
    assert median["prob_ge_150_pct_rounded"] == 86.15
    conservative = binding["scenario_projections"]["conservative"]
    assert conservative["prob_ge_150_pct_rounded"] == 17.60
    assert conservative["prob_ge_150"] == pytest.approx(
        window["historical_rho_by_scenario"]["conservative"][
            "prob_ge_150"
        ]
    )
    optimistic = binding["scenario_projections"]["optimistic"]
    assert optimistic["prob_ge_150_pct_rounded"] == 99.58
    assert optimistic["prob_ge_150"] == pytest.approx(
        window["historical_rho_by_scenario"]["optimistic"][
            "prob_ge_150"
        ]
    )


def test_contract_stage2_2_evaluation_mandate(contract: dict) -> None:
    mandate = contract[MANDATE]
    assert mandate["preserve_all_1801_original_candidates"] is True
    assert (
        mandate["forbid_single_representative_early_cluster_elimination"]
        is True
    )
    assert (
        mandate[
            "recompute_final_clusters_after_structural_pb_attribution_leakage"
        ]
        is True
    )
    assert mandate["frozen_population_manifest_sha256"] == (
        "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b"
    )
    assert mandate["frozen_population_manifest_bytes"] == 1670324
    assert mandate["n_original_candidates"] == 1801
    assert mandate["n_preliminary_clusters"] == 479
    assert mandate["reference_scope"] == "strict_current_g4_scope"
    assert mandate["rule"] == "span_b"
    assert mandate["owner_approval_required_before_lock1"] is True
    assert mandate["status"] == (
        "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
    )


def test_contract_digest_determinism_and_round_trip(contract: dict) -> None:
    again = protocol.build_protocol_v2_1_amendment(
        generated_at_utc=FIXED_TIME
    )
    assert again == contract
    digest = contract["protocol_v2_1_sha256"]
    assert len(digest) == 64
    assert digest == protocol.compute_protocol_v2_1_digest(contract)
    assert digest == protocol.CANONICAL_PROTOCOL_V2_1_SHA256
    later = protocol.build_protocol_v2_1_amendment(
        generated_at_utc="2030-12-31T23:59:59Z"
    )
    assert later["generated_at_utc"] != contract["generated_at_utc"]
    assert later["protocol_v2_1_sha256"] == digest
    without_fields = {
        key: value
        for key, value in contract.items()
        if key not in ("protocol_v2_1_sha256", "generated_at_utc")
    }
    assert protocol.compute_protocol_v2_1_digest(without_fields) == digest
    with_altered_digest = copy.deepcopy(contract)
    with_altered_digest["protocol_v2_1_sha256"] = "f" * 64
    assert protocol.compute_protocol_v2_1_digest(with_altered_digest) == (
        digest
    )
    round_tripped = json.loads(json.dumps(contract, sort_keys=True))
    assert round_tripped["protocol_v2_1_sha256"] == digest
    result = protocol.validate_protocol_v2_1_amendment(round_tripped)
    assert result == {
        "valid": True,
        "errors": [],
        "digest_verified": True,
    }
    assert protocol.assert_valid_protocol_v2_1_amendment(
        round_tripped
    ) is None


def test_contract_window_parameterization_and_rejections() -> None:
    for window in ("2021-01-01T00:00:00Z", "2020-01-01T00:00:00Z"):
        built = protocol.build_protocol_v2_1_amendment(
            window_start_utc=window,
            generated_at_utc=FIXED_TIME,
        )
        assert built["temporal_window_policy"]["window_start_utc"] == window
        assert built["temporal_window_policy"][
            "temporal_change_from_parent_v2"
        ]["to_window_start_utc"] == window
        assert protocol.validate_protocol_v2_1_amendment(built)["valid"]
    for bad_window in (
        "2014-01-01T00:00:00Z",
        "2023-01-01",
        "2023-01-01T12:00:00Z",
        "not-a-date",
        "",
        None,
        2021,
    ):
        with pytest.raises(ValueError):
            protocol.build_protocol_v2_1_amendment(
                window_start_utc=bad_window,
                generated_at_utc=FIXED_TIME,
            )
    with pytest.raises(ValueError):
        protocol.build_protocol_v2_1_amendment(generated_at_utc="")
    with pytest.raises(FileNotFoundError):
        protocol.build_protocol_v2_1_amendment(
            frozen_population_manifest_path="/nonexistent/manifest.json",
            generated_at_utc=FIXED_TIME,
        )


def test_committed_contract_round_trip(committed_contract: dict) -> None:
    result = protocol.validate_protocol_v2_1_amendment(
        committed_contract
    )
    assert result == {
        "valid": True,
        "errors": [],
        "digest_verified": True,
    }
    assert committed_contract["protocol_v2_1_sha256"] == (
        protocol.CANONICAL_PROTOCOL_V2_1_SHA256
    )
    rebuilt = protocol.build_protocol_v2_1_amendment(
        generated_at_utc=committed_contract["generated_at_utc"]
    )
    assert rebuilt == committed_contract
    assert CONTRACT_JSON.stat().st_size < 2 * 1024 * 1024


def test_digest_helper_rejects_bad_inputs() -> None:
    with pytest.raises(TypeError):
        protocol.compute_protocol_v2_1_digest(None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        protocol.compute_protocol_v2_1_digest({1: "x"})  # type: ignore[dict-item]
    with pytest.raises(ValueError):
        protocol.compute_protocol_v2_1_digest({"x": float("nan")})


# ---------------------------------------------------------------------------
# Fail-closed validator: weakening / tamper rejection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value", "expected_error"),
    [
        pytest.param(
            (STRUCTURAL, "resolution_max_angstrom"), 2.6,
            "resolution_max_angstrom", id="resolution_weakened",
        ),
        pytest.param(
            (STRUCTURAL, "r_free_max"), 0.29,
            "r_free_max", id="r_free_weakened",
        ),
        pytest.param(
            (STRUCTURAL, "posebusters_pass_rate_required"), 0.99,
            "posebusters_pass_rate_required", id="posebusters_below_1",
        ),
        pytest.param(
            (LEAKAGE, "full_chain_seq_identity_max"), 0.35,
            "full_chain_seq_identity_max", id="span_b_weakened",
        ),
        pytest.param(
            (LEAKAGE, "binding_site_seq_identity_max"), 0.45,
            "binding_site_seq_identity_max", id="site_identity_weakened",
        ),
        pytest.param(
            (LEAKAGE, "ligand_ecfp4_tanimoto_max"), 0.90,
            "ligand_ecfp4_tanimoto_max", id="ecfp4_weakened",
        ),
        pytest.param(
            (LEAKAGE, "g4_exclusion_scope_governing"),
            "verified_g4_scope",
            "g4_exclusion_scope_governing", id="g4_scope_weakened",
        ),
        pytest.param(
            (LEAKAGE, "lit_pcba_library_rows"), 1565522,
            "lit_pcba_library_rows", id="lit_pcba_rows_changed",
        ),
        pytest.param(
            (COHORT, "target_independent_clusters"), 149,
            "target_independent_clusters", id="target_below_150",
        ),
        pytest.param(
            (COHORT, "hard_min_independent_clusters"), 99,
            "hard_min_independent_clusters", id="hard_min_below_100",
        ),
        pytest.param(
            (COHORT, "max_complexes_per_independent_cluster"), 2,
            "max_complexes_per_independent_cluster",
            id="max_per_cluster_2",
        ),
        pytest.param(
            (COHORT, "cluster_attribution_policy"),
            "sha256_lexicographic_first",
            "cluster_attribution_policy", id="attribution_weakened",
        ),
        pytest.param(
            (
                MANDATE,
                "forbid_single_representative_early_cluster_elimination",
            ),
            False,
            "forbid_single_representative_early_cluster_elimination",
            id="forbid_early_elimination_false",
        ),
        pytest.param(
            (MANDATE, "preserve_all_1801_original_candidates"), False,
            "preserve_all_1801_original_candidates",
            id="preserve_all_1801_false",
        ),
        pytest.param(
            (
                MANDATE,
                "recompute_final_clusters_after_structural_pb_attribution_"
                "leakage",
            ),
            False,
            "recompute_final_clusters_after_structural_pb_attribution_"
            "leakage",
            id="recompute_final_clusters_false",
        ),
        pytest.param(
            (MANDATE, "frozen_population_manifest_sha256"), "0" * 64,
            "frozen_population_manifest_sha256",
            id="manifest_sha_tampered",
        ),
        pytest.param(
            (SAP, "mde_target_power"), 0.2,
            "mde_target_power", id="mde_target_power_0.2",
        ),
        pytest.param(
            (SAP, "primary_endpoint_count"), 2,
            "primary_endpoint_count", id="two_primary_endpoints",
        ),
        pytest.param(
            (SAP, "multiple_testing_correction"), "bonferroni",
            "multiple_testing_correction", id="holm_correction_changed",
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
        pytest.param(
            ("temporal_window_policy", "window_start_utc"),
            "2014-01-01T00:00:00Z",
            "window_start_utc", id="unallowed_window_2014",
        ),
        pytest.param(
            ("temporal_window_policy", "window_end_utc"),
            "2025-01-01T00:00:00Z",
            "window_end_utc", id="window_end_changed",
        ),
        pytest.param(
            ("temporal_window_policy", "amendment_scope"),
            "TEMPORAL_LOWER_BOUND_EXTENSION_AND_FILTER_RELAXATION",
            "amendment_scope", id="scope_changed",
        ),
        pytest.param(
            ("status",), "APPROVED", "status", id="status_approved",
        ),
        pytest.param(
            ("locked_v1_exists",), True, "locked_v1_exists",
            id="locked_v1_true",
        ),
        pytest.param(
            ("vault_sealed",), True, "vault_sealed",
            id="vault_sealed_true",
        ),
        pytest.param(
            ("stage2_training_authorized",), True,
            "stage2_training_authorized", id="stage2_true",
        ),
        pytest.param(
            ("STAGE2_TRAINING_AUTHORIZED",), True,
            "STAGE2_TRAINING_AUTHORIZED", id="stage2_upper_true",
        ),
        pytest.param(
            ("G4_STATUS",), "PASS", "G4_STATUS", id="g4_pass",
        ),
        pytest.param(
            ("G6_STATUS",), "SEALED", "G6_STATUS", id="g6_sealed",
        ),
        pytest.param(
            ("parent_protocol_v2_sha256",), "0" * 64,
            "parent_protocol_v2_sha256", id="parent_digest_changed",
        ),
        pytest.param(
            ("non_temporal_invariants_unchanged",), False,
            "non_temporal_invariants_unchanged",
            id="non_temporal_unchanged_false",
        ),
        pytest.param(
            ("require_lock1_freeze_before_r41_training",), False,
            "require_lock1_freeze_before_r41_training",
            id="lock1_before_r41_false",
        ),
        pytest.param(
            ("single_shot_lock2_auto_demotion",), False,
            "single_shot_lock2_auto_demotion",
            id="single_shot_demotion_false",
        ),
        pytest.param(
            (OPTION_BINDING, "preliminary_clusters"), 478,
            "preliminary_clusters", id="option_a_clusters_changed",
        ),
        pytest.param(
            (OPTION_BINDING, "candidates"), 1800,
            "candidates", id="option_a_candidates_changed",
        ),
        pytest.param(
            (OPTION_BINDING, "empirical_rho"), 0.5,
            "empirical_rho", id="option_a_rho_changed",
        ),
    ],
)
def test_validator_rejects_weakening_even_with_recomputed_digest(
    contract: dict,
    path: tuple[str, ...],
    value: object,
    expected_error: str,
) -> None:
    mutated = _tamper(contract, path, value)
    result = protocol.validate_protocol_v2_1_amendment(mutated)
    assert result["valid"] is False
    assert result["digest_verified"] is True
    assert any(
        expected_error in error for error in result["errors"]
    ), result["errors"]
    with pytest.raises(ValueError, match="validation failed"):
        protocol.assert_valid_protocol_v2_1_amendment(mutated)


def test_validator_rejects_extra_claim_flag(contract: dict) -> None:
    mutated = copy.deepcopy(contract)
    mutated["claim_flags"]["extra_claim"] = True
    mutated["protocol_v2_1_sha256"] = (
        protocol.compute_protocol_v2_1_digest(mutated)
    )
    result = protocol.validate_protocol_v2_1_amendment(mutated)
    assert result["valid"] is False
    assert result["digest_verified"] is True
    assert any(
        "claim_flags.extra_claim" in error for error in result["errors"]
    ), result["errors"]


def test_validator_rejects_missing_sections_and_deletions(
    contract: dict,
) -> None:
    for path, token in (
        (("frozen_zero_leakage_invariants",), LEAKAGE),
        ((LEAKAGE, "g4_exclusion_scope_governing"), "g4_exclusion"),
        ((COHORT, "target_independent_clusters"), "target_independent"),
        (
            (
                MANDATE,
                "forbid_single_representative_early_cluster_elimination",
            ),
            "forbid_single_representative",
        ),
        ((SAP, "power_and_mde_grid"), "power_and_mde_grid"),
        ((OPTION_BINDING, "evidence_sha256"), "evidence_sha256"),
    ):
        mutated = _delete(contract, path)
        result = protocol.validate_protocol_v2_1_amendment(mutated)
        assert result["valid"] is False
        assert result["digest_verified"] is True
        assert any(
            token in error for error in result["errors"]
        ), (path, result["errors"])
        with pytest.raises(ValueError):
            protocol.assert_valid_protocol_v2_1_amendment(mutated)


def test_validator_digest_mismatch_and_tamper_without_digest(
    contract: dict,
) -> None:
    digest_tampered = copy.deepcopy(contract)
    digest_tampered["protocol_v2_1_sha256"] = "0" * 64
    result = protocol.validate_protocol_v2_1_amendment(digest_tampered)
    assert result["valid"] is False
    assert result["digest_verified"] is False
    assert any(
        "protocol_v2_1_sha256" in error for error in result["errors"]
    )
    with pytest.raises(ValueError):
        protocol.assert_valid_protocol_v2_1_amendment(digest_tampered)

    missing_digest = copy.deepcopy(contract)
    del missing_digest["protocol_v2_1_sha256"]
    result = protocol.validate_protocol_v2_1_amendment(missing_digest)
    assert result["valid"] is False
    assert result["digest_verified"] is False

    field_changed = copy.deepcopy(contract)
    field_changed[STRUCTURAL]["resolution_max_angstrom"] = 3.0
    result = protocol.validate_protocol_v2_1_amendment(field_changed)
    assert result["valid"] is False
    assert result["digest_verified"] is False
    assert any(
        "resolution_max_angstrom" in error for error in result["errors"]
    )
    assert any(
        "protocol_v2_1_sha256" in error for error in result["errors"]
    )


def test_validator_rejects_non_mapping_and_bad_types(contract: dict) -> None:
    for bad in (None, [], "x", 3):
        result = protocol.validate_protocol_v2_1_amendment(bad)
        assert result["valid"] is False
        assert result["digest_verified"] is False
        assert result["errors"]
        with pytest.raises(ValueError):
            protocol.assert_valid_protocol_v2_1_amendment(bad)

    non_string_key = copy.deepcopy(contract)
    non_string_key[1] = "x"
    result = protocol.validate_protocol_v2_1_amendment(non_string_key)
    assert result["valid"] is False
    assert result["digest_verified"] is False

    bad_value = copy.deepcopy(contract)
    bad_value[STRUCTURAL]["resolution_max_angstrom"] = "2.5"
    bad_value["protocol_v2_1_sha256"] = (
        protocol.compute_protocol_v2_1_digest(bad_value)
    )
    result = protocol.validate_protocol_v2_1_amendment(bad_value)
    assert result["valid"] is False
    assert result["digest_verified"] is True


def test_validator_detects_tampered_power_grid_values(
    contract: dict,
) -> None:
    mutated = copy.deepcopy(contract)
    rows = mutated[SAP]["power_and_mde_grid"]["150"]["power_by_delta"]
    rows[2]["exact_power"] = 0.999999
    mutated["protocol_v2_1_sha256"] = (
        protocol.compute_protocol_v2_1_digest(mutated)
    )
    result = protocol.validate_protocol_v2_1_amendment(mutated)
    assert result["valid"] is False
    assert result["digest_verified"] is True
    assert any(
        "exact_power" in error for error in result["errors"]
    ), result["errors"]


# ---------------------------------------------------------------------------
# 3-state Lock-1 binding
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("n", "expected_status"),
    [
        (0, "BLOCKED_HARD_MIN_NOT_MET"),
        (99, "BLOCKED_HARD_MIN_NOT_MET"),
        (100, "HARD_MIN_MET_TARGET_NOT_MET"),
        (149, "HARD_MIN_MET_TARGET_NOT_MET"),
        (150, "TARGET_MET_PENDING_OTHER_GATES"),
        (180, "TARGET_MET_PENDING_OTHER_GATES"),
        (200, "TARGET_MET_PENDING_OTHER_GATES"),
    ],
)
def test_lock1_three_state_classification_bound_to_contract(
    contract: dict, n: int, expected_status: str
) -> None:
    result = protocol.classify_lock1_cluster_count_status_v2_1(
        n, contract=contract
    )
    assert result["status"] == expected_status
    assert result["n_independent_clusters"] == n
    assert result["hard_min"] == 100
    assert result["target"] == 150
    assert result["lock1_sealing_allowed"] is False
    assert result["protocol_v2_1_sha256"] == (
        contract["protocol_v2_1_sha256"]
    )
    if n >= 100:
        assert result["requires_protocol_amendment_with_new_digest"] is (
            100 <= n < 150
        )
    else:
        assert result["requires_protocol_amendment_with_new_digest"] is False
    if n >= 150:
        assert result["cluster_count_gate_passed"] is True
        assert result["pending_other_gates"] == list(
            parent.LOCK1_PENDING_OTHER_GATES
        )
    else:
        assert result["cluster_count_gate_passed"] is False
        assert result["pending_other_gates"] == []


def test_lock1_rejects_threshold_overrides_and_tampered_contract(
    contract: dict,
) -> None:
    confirmed = protocol.classify_lock1_cluster_count_status_v2_1(
        110, contract=contract, hard_min=100, target=150
    )
    assert confirmed["status"] == "HARD_MIN_MET_TARGET_NOT_MET"
    for changes in (
        {"target": 110},
        {"target": 149},
        {"hard_min": 90},
        {"hard_min": 99},
        {"target": 150.0},
        {"hard_min": True},
    ):
        with pytest.raises(ValueError, match="conflicts"):
            protocol.classify_lock1_cluster_count_status_v2_1(
                110, contract=contract, **changes
            )

    for field, value in (
        ("target_independent_clusters", 110),
        ("target_independent_clusters", 160),
        ("hard_min_independent_clusters", 90),
        ("hard_min_independent_clusters", 101),
    ):
        draft = copy.deepcopy(contract)
        draft[COHORT][field] = value
        draft["protocol_v2_1_sha256"] = (
            protocol.compute_protocol_v2_1_digest(draft)
        )
        with pytest.raises(ValueError, match="validation failed"):
            protocol.classify_lock1_cluster_count_status_v2_1(
                110, contract=draft
            )

    bad_digest = copy.deepcopy(contract)
    bad_digest["protocol_v2_1_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="validation failed"):
        protocol.classify_lock1_cluster_count_status_v2_1(
            150, contract=bad_digest
        )
    with pytest.raises(ValueError):
        protocol.classify_lock1_cluster_count_status_v2_1(
            150, contract=None
        )
    for bad_n in (-1, 10.0, True, "100", None):
        with pytest.raises(ValueError):
            protocol.classify_lock1_cluster_count_status_v2_1(
                bad_n, contract=contract
            )


def test_lock1_default_contract_keeps_sealing_false() -> None:
    result = protocol.classify_lock1_cluster_count_status_v2_1(150)
    assert result["status"] == "TARGET_MET_PENDING_OTHER_GATES"
    assert result["lock1_sealing_allowed"] is False
    assert result["protocol_v2_1_sha256"] == (
        protocol.CANONICAL_PROTOCOL_V2_1_SHA256
    )
    assert result["contract_status"] == (
        "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
    )


# ---------------------------------------------------------------------------
# Population freeze summary
# ---------------------------------------------------------------------------


def test_population_freeze_summary_counts_and_conservation(
    committed_population: dict,
) -> None:
    summary = committed_population
    assert summary["schema_id"] == (
        "betelgeuze.step11_stage2_2_w1_population_freeze/1.0.0"
    )
    assert summary["status"] == (
        "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
    )
    assert summary["n_entries"] == 1801
    assert summary["n_preliminary_clusters"] == 479
    assert summary["source_manifest"]["sha256"] == (
        "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b"
    )
    assert summary["source_manifest"]["bytes"] == 1670324
    assert summary["source_manifest"]["option_a_evidence_sha256"] == (
        "7e15a836a578f81274c5a5f3562974053c5a41d75aa7b732da30373ee954a2e3"
    )
    assert summary["source_manifest"]["reference_scope"] == (
        "strict_current_g4_scope"
    )
    assert summary["source_manifest"]["rule"] == "span_b"
    assert summary["source_manifest"]["window"] == "2015_2026_snapshot"

    year_counts = summary["year_counts"]
    assert year_counts == {
        "2015": 108,
        "2016": 94,
        "2017": 120,
        "2018": 83,
        "2019": 149,
        "2020": 168,
        "2021": 103,
        "2022": 103,
        "2023": 140,
        "2024": 192,
        "2025": 291,
        "2026": 250,
    }
    assert sum(year_counts.values()) == 1801
    pdb_ids_by_year = summary["pdb_ids_by_year"]
    assert sorted(pdb_ids_by_year) == [str(y) for y in range(2015, 2027)]
    all_ids: list[str] = []
    for year, ids in pdb_ids_by_year.items():
        assert len(ids) == year_counts[year]
        assert ids == sorted(ids)
        all_ids.extend(ids)
    assert len(all_ids) == 1801
    assert len(set(all_ids)) == 1801

    clusters = summary["preliminary_clusters"]
    histogram = clusters["size_histogram"]
    assert clusters["component_sha256"] == (
        "055f9cea98afb56adb2a814b8807c3f1f86e251e2a29a88b926b2837aadca270"
    )
    assert sum(histogram.values()) == 479
    assert sum(int(k) * v for k, v in histogram.items()) == 1801
    assert histogram == {
        "1": 268, "2": 61, "3": 39, "4": 28, "5": 15, "6": 7,
        "7": 8, "8": 6, "9": 3, "10": 3, "11": 7, "12": 4,
        "13": 3, "14": 1, "15": 4, "16": 2, "18": 1, "20": 2,
        "21": 1, "22": 1, "23": 2, "24": 1, "25": 1, "28": 2,
        "29": 1, "31": 2, "33": 1, "34": 1, "42": 1, "47": 1,
        "50": 1, "85": 1,
    }

    ccd_counts = summary["chosen_ligand_ccd_counts"]
    assert len(ccd_counts) == 1478
    assert sum(ccd_counts.values()) == 1801
    assert ccd_counts["PFB"] == 20
    assert summary["chosen_ligand_ccd_summary"] == {
        "n_distinct_ccd": 1478,
        "total_entries": 1801,
        "max_count": 20,
        "top_ccd": "PFB",
        "top_ccd_count": 20,
    }

    flags = summary["source_flags_breakdown"]
    assert flags["n_entries_total"] == 1801
    assert flags["n_entries_with_standard_overlap_flags"] == 541
    assert flags["n_entries_with_source_provenance_only"] == 1260
    assert flags["standard_overlap_flag_true_counts"] == {
        "is_selected_2800": 483,
        "is_prefilter_366": 58,
        "is_existing772": 147,
        "is_priority313": 63,
        "is_representative39": 24,
        "is_unaudited_327": 34,
    }
    assert flags["standard_overlap_flag_false_counts"] == {
        "is_selected_2800": 58,
        "is_prefilter_366": 483,
        "is_existing772": 394,
        "is_priority313": 478,
        "is_representative39": 517,
        "is_unaudited_327": 507,
    }
    assert flags["existing_local_cache_overlap_counts"] == {
        "is_selected_2800": 483,
        "is_prefilter_366": 58,
        "is_existing772": 147,
        "is_priority313": 63,
        "is_representative39": 24,
        "is_unaudited_327": 34,
        "any_standard_overlap_flag": 541,
    }
    assert sum(flags["source_provenance_counts"].values()) == 1260
    assert flags["source_provenance_counts"][
        "frozen_2024_sensitivity_cache"
    ] == 192
    combination_counts = [
        (tuple(row["flags"]), row["count"])
        for row in flags["flag_combinations"]
    ]
    assert sum(count for _, count in combination_counts) == 1801
    assert dict(combination_counts) == {
        ("source",): 1260,
        ("is_selected_2800",): 273,
        ("is_existing772", "is_selected_2800"): 147,
        ("is_priority313", "is_selected_2800"): 63,
        ("is_prefilter_366", "is_unaudited_327"): 34,
        ("is_prefilter_366", "is_representative39"): 24,
    }

    conservation = summary["denominator_conservation_contract"]
    assert conservation["conserved"] is True
    assert conservation["sum_year_counts"] == 1801
    assert conservation["sum_cluster_size_k_times_count_k"] == 1801
    assert conservation["sum_preliminary_cluster_member_counts"] == 1801
    assert conservation["sum_cluster_size_histogram_clusters"] == 479
    assert summary["raw_sequences_committed"] is False
    assert summary["raw_structures_committed"] is False


def test_population_freeze_summary_guards_and_no_raw_sequences(
    committed_population: dict,
) -> None:
    summary = committed_population
    assert summary["G4_STATUS"] == "BLOCKED"
    assert summary["G6_STATUS"] == "BLOCKED"
    assert summary["STAGE2_TRAINING_AUTHORIZED"] is False
    assert summary["stage2_training_authorized"] is False
    assert summary["locked_v1_exists"] is False
    assert summary["vault_sealed"] is False
    assert summary["claim_flags"] == {
        key: False for key in CLAIM_KEYS
    }
    guards = summary["mirror_absent_v1_v2_guards"]
    assert guards["G4_STATUS"] == guards["G6_STATUS"] == "BLOCKED"
    assert guards["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guards["locked_v1_exists"] is False
    assert guards["vault_sealed"] is False
    assert guards["mmcif_downloads"] == 0
    assert guards["docking_runs_executed"] == 0
    assert guards["model_inferences_executed"] == 0
    assert guards["rmsd_evaluations_executed"] == 0
    assert guards["gpu_jobs_executed"] == 0
    assert all(value is False for value in guards["claim_flags"].values())
    assert "sequences" not in _all_keys(summary)
    assert "smiles" not in _all_keys(summary)
    assert "inchikey" not in _all_keys(summary)
    assert POPULATION_JSON.stat().st_size < 2 * 1024 * 1024


def test_population_freeze_matches_option_a_evidence(
    committed_population: dict,
) -> None:
    option_a = json.loads(OPTION_A_JSON.read_text(encoding="utf-8"))
    window = option_a["windows"]["2015_2026_snapshot"]
    summary = committed_population
    assert summary["n_entries"] == window["entries"] == 1801
    assert summary["n_preliminary_clusters"] == window["clusters"] == 479
    assert summary["preliminary_clusters"]["component_sha256"] == (
        window["component_sha256"]
    )
    assert summary["preliminary_clusters"]["size_histogram"] == (
        window["size_histogram"]
    )
    assert summary["source_manifest"]["option_a_evidence_sha256"] == (
        hashlib.sha256(OPTION_A_JSON.read_bytes()).hexdigest()
    )


def test_population_freeze_validator(committed_population: dict) -> None:
    assert protocol.validate_population_freeze_summary(
        committed_population
    ) == {"valid": True, "errors": []}
    for path, value in (
        (("n_entries",), 1800),
        (("preliminary_clusters", "component_sha256"), "0" * 64),
        (("year_counts", "2015"), 107),
        (("G4_STATUS",), "PASS"),
        (("claim_flags", "claim_safe"), True),
        (("raw_sequences_committed",), True),
    ):
        mutated = copy.deepcopy(committed_population)
        _set_path(mutated, path, value)
        result = protocol.validate_population_freeze_summary(mutated)
        assert result["valid"] is False
        assert result["errors"]
    assert protocol.validate_population_freeze_summary(None)[
        "valid"
    ] is False


def test_population_freeze_builder_on_persistent_manifest(
    committed_population: dict,
) -> None:
    if not MANIFEST_PATH.is_file():
        pytest.skip("persistent frozen population manifest not mounted")
    raw = MANIFEST_PATH.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (
        protocol.FROZEN_POPULATION_MANIFEST_SHA256
    )
    assert len(raw) == protocol.FROZEN_POPULATION_MANIFEST_BYTES
    built = protocol.build_population_freeze_summary(
        MANIFEST_PATH,
        generated_at_utc=committed_population["generated_at_utc"],
    )
    assert built == committed_population
    manifest = json.loads(raw)
    histogram = Counter(
        cluster["size"] for cluster in manifest["preliminary_clusters"]
    )
    assert {
        str(size): int(count) for size, count in sorted(histogram.items())
    } == committed_population["preliminary_clusters"]["size_histogram"]
    ccd_counts = Counter(
        entry["chosen_ligand"]["ccd"] for entry in manifest["entries"]
    )
    assert dict(ccd_counts) == (
        committed_population["chosen_ligand_ccd_counts"]
    )
    assert Counter(entry["year"] for entry in manifest["entries"]) == {
        int(year): count
        for year, count in committed_population["year_counts"].items()
    }
    component_sha = hashlib.sha256(
        json.dumps(
            manifest["preliminary_clusters"],
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    assert component_sha == manifest["component_sha256"] == (
        committed_population["preliminary_clusters"]["component_sha256"]
    )


def test_population_freeze_builder_rejects_tampered_manifest(
    tmp_path: Path,
) -> None:
    if not MANIFEST_PATH.is_file():
        pytest.skip("persistent frozen population manifest not mounted")
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest["entries"] = manifest["entries"][:-1]
    manifest["n_entries"] = 1800
    bad_path = tmp_path / "tampered_manifest.json"
    bad_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        protocol.build_population_freeze_summary(bad_path)

    manifest2 = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest2["preliminary_clusters"][0]["members"] = list(
        reversed(manifest2["preliminary_clusters"][0]["members"])
    )
    bad_path2 = tmp_path / "tampered_component.json"
    bad_path2.write_text(json.dumps(manifest2), encoding="utf-8")
    with pytest.raises(ValueError):
        protocol.build_population_freeze_summary(bad_path2)


# ---------------------------------------------------------------------------
# Historical immutability, documentation binding, and CLI
# ---------------------------------------------------------------------------


def test_v1_and_v2_protocol_records_untouched() -> None:
    v1_bytes = V1_DOC.read_bytes()
    v2_bytes = V2_DOC.read_bytes()
    assert len(v1_bytes) == 8275
    assert hashlib.sha256(v1_bytes).hexdigest() == (
        "6743f3d296c278595f142af58793e60c5a512bbcb63d0c1ca84dfc7e2f95b195"
    )
    assert len(v2_bytes) == 58099
    assert hashlib.sha256(v2_bytes).hexdigest() == (
        "2654269a6fe06a42503c4c4d9993042898239c9c5483706500d1cf0af7740cba"
    )
    parent_contract_bytes = PARENT_CONTRACT_JSON.read_bytes()
    assert len(parent_contract_bytes) == 54230
    assert hashlib.sha256(parent_contract_bytes).hexdigest() == (
        "c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54"
    )
    parent_source = (
        BENCH_DIR / "step11_sealed_r5_protocol_v2_contract.py"
    ).read_bytes()
    assert hashlib.sha256(parent_source).hexdigest() == (
        protocol.PARENT_PROTOCOL_V2_SOURCE_SHA256
    )


def test_v2_1_amendment_document_binding() -> None:
    text = V2_1_DOC.read_text(encoding="utf-8")
    assert V2_1_DOC.stat().st_size < 2 * 1024 * 1024
    for token in (
        "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL",
        "0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8",
        "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1",
        "2015-01-01T00:00:00Z",
        "2021-01-01T00:00:00Z",
        "2026-12-23T00:00:00Z",
        "479",
        "1,801",
        "0.3352",
        "160.1",
        "86.15%",
        "17.60%",
        "99.58%",
        "110",
        "forbid_single_representative_early_cluster_elimination",
        "preserve_all_1801_original_candidates",
        "recompute_final_clusters_after_structural_pb_attribution_leakage",
        "BLOCKED_HARD_MIN_NOT_MET",
        "HARD_MIN_MET_TARGET_NOT_MET",
        "TARGET_MET_PENDING_OTHER_GATES",
        "1,565,523",
        "SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md",
        "SEALED_R5_PREREGISTRATION.md",
        "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b",
        "7e15a836a578f81274c5a5f3562974053c5a41d75aa7b732da30373ee954a2e3",
    ):
        assert token in text, token


def test_cli_deterministic_generation_matches_committed(
    committed_contract: dict,
    committed_population: dict,
    tmp_path: Path,
) -> None:
    if not MANIFEST_PATH.is_file():
        pytest.skip("persistent frozen population manifest not mounted")
    contract_out = tmp_path / "contract.json"
    population_out = tmp_path / "population.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(BENCH_DIR / "step11_sealed_r5_protocol_v2_1_amendment.py"),
            "--contract-output",
            str(contract_out),
            "--population-output",
            str(population_out),
            "--manifest-path",
            str(MANIFEST_PATH),
            "--generated-at-utc",
            committed_contract["generated_at_utc"],
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["contract_valid"] is True
    assert summary["population_valid"] is True
    assert summary["protocol_v2_1_sha256"] == (
        committed_contract["protocol_v2_1_sha256"]
    )
    assert summary["manifest_sha256"] == (
        "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b"
    )
    assert json.loads(contract_out.read_text(encoding="utf-8")) == (
        committed_contract
    )
    generated_population = json.loads(
        population_out.read_text(encoding="utf-8")
    )
    # CLI shares one generated_at_utc for both outputs; normalize timestamp
    # if the committed population used its own second.
    assert {
        key: value
        for key, value in generated_population.items()
        if key != "generated_at_utc"
    } == {
        key: value
        for key, value in committed_population.items()
        if key != "generated_at_utc"
    }
