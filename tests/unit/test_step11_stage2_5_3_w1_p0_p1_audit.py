import csv
import hashlib
import importlib.util
import json
import sys
from pathlib import Path, PurePosixPath

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "benchmarks/docking_search_v2/step11_stage2_5_3_w1_p0_p1_audit.py"
EVIDENCE_DIR = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1"
EVIDENCE_JSON = EVIDENCE_DIR / "step11_stage2_5_3_w1_p0_p1_audit.json"
LOCAL_FULL_RECORDS = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w1/audit/chembl_strict_3d_full_records.json"
)
EVIDENCE_RELATIVE_DIR = PurePosixPath(
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1"
)


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_relative_parts(value: str | Path) -> tuple[str, ...]:
    path = PurePosixPath(str(value).replace("\\", "/"))
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise AssertionError(f"unsafe or empty repository-relative path: {value!r}")
    return path.parts


def resolve_repo_artifact(
    recorded_path: str | Path,
    expected_relative: str | Path,
    expected_sha256: str | None = None,
    *,
    repo_root: Path = REPO,
) -> Path:
    """Resolve a historical source path against the current checkout.

    The recorded path is provenance only: it must end with the trusted full
    repository-relative path, never merely a basename. The trusted file is
    then read from the current repository root, confined to that root, and
    hashed. If the historical path still exists, its bytes must agree too.
    """
    expected_parts = _repo_relative_parts(expected_relative)
    recorded_posix = PurePosixPath(str(recorded_path).replace("\\", "/"))
    if ".." in recorded_posix.parts or not recorded_posix.parts:
        raise AssertionError(f"unsafe recorded provenance path: {recorded_path!r}")
    if (
        len(recorded_posix.parts) < len(expected_parts)
        or recorded_posix.parts[-len(expected_parts) :] != expected_parts
    ):
        raise AssertionError(
            "recorded provenance path does not point to the expected full "
            f"repository-relative artifact: {recorded_path!r} vs {expected_relative!r}"
        )
    base = repo_root.resolve()
    current = (base / Path(*expected_parts)).resolve()
    if current == base or base not in current.parents:
        raise AssertionError(
            f"resolved artifact escapes repository root: {current} not under {base}"
        )
    if not current.is_file():
        raise AssertionError(f"expected repository artifact is missing: {current}")
    actual_sha256 = sha256_path(current)
    if expected_sha256 is not None and actual_sha256 != expected_sha256:
        raise AssertionError(
            f"artifact SHA-256 mismatch for {current}: "
            f"{actual_sha256} != {expected_sha256}"
        )
    recorded = Path(str(recorded_path))
    if recorded.is_absolute() and recorded.exists():
        recorded_resolved = recorded.resolve()
        if not recorded_resolved.is_file():
            raise AssertionError(f"recorded provenance path is not a file: {recorded}")
        if sha256_path(recorded_resolved) != actual_sha256:
            raise AssertionError(
                f"recorded provenance file content differs: {recorded_resolved}"
            )
    return current


def resolve_evidence_output(
    recorded_path: str | Path, *, repo_root: Path = REPO
) -> Path:
    recorded_posix = PurePosixPath(str(recorded_path).replace("\\", "/"))
    if ".." in recorded_posix.parts or not recorded_posix.name:
        raise AssertionError(f"unsafe evidence output path: {recorded_path!r}")
    parent_parts = recorded_posix.parent.parts
    if (
        len(parent_parts) < len(EVIDENCE_RELATIVE_DIR.parts)
        or parent_parts[-len(EVIDENCE_RELATIVE_DIR.parts) :]
        != EVIDENCE_RELATIVE_DIR.parts
    ):
        raise AssertionError(
            "recorded evidence output does not point to the expected "
            f"repository-relative directory: {recorded_path!r}"
        )
    expected_relative = EVIDENCE_RELATIVE_DIR / recorded_posix.name
    return resolve_repo_artifact(
        recorded_path, expected_relative, repo_root=repo_root
    )


def load_module(name="step11_stage2_5_3_w1_audit_mod"):
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def module():
    return load_module()


@pytest.fixture(scope="module")
def audit():
    return json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))


def test_zero_torch_import():
    had_torch = "torch" in sys.modules
    saved = sys.modules.get("torch")
    sys.modules["torch"] = None
    try:
        module = load_module("step11_stage2_5_3_w1_zero_torch_mod")
        assert module.SCHEMA_ID == "betelgeuze.stage11_stage2_5_3_w1_p0_p1_audit/1.0.0"
        assert "torch" not in sys.modules or sys.modules["torch"] is None
    finally:
        if had_torch:
            sys.modules["torch"] = saved
        else:
            sys.modules.pop("torch", None)


def test_p0_rows_preserve_provided_key_and_show_r_stereo_conflict(audit):
    p0 = audit["p0_audit"]
    rows = {row["row_number"]: row for row in p0["rows"]}
    assert set(rows) == {410527, 410529}
    expected = {
        410527: ("LURJTMIESA-N", "LN5", "C8 H17 N3 O2", 13),
        410529: ("ZETCQYMHSA-N", "D20", "C9 H20 N4 O3", 16),
    }
    for row_number, (expected_suffix, comp_id, formula, heavy) in expected.items():
        row = rows[row_number]
        assert row["raw_fields"]["ligand_smiles_raw"].endswith(" |r|")
        assert row["provided_inchikey"].endswith("UHFFFAOYSA-N")
        assert row["rdkit_2d"]["rdkit_key"].endswith(expected_suffix)
        assert row["rdkit_2d"]["rdkit_key_without_stereo"].endswith("UHFFFAOYSA-N")
        assert row["rdkit_2d"]["cxsmiles_data"] == "|r|"
        assert row["rdkit_2d"]["stereo_group_count"] == 0
        assert row["rdkit_2d"]["cip_codes"] == ["S"]
        assert row["pubchem_cache"]["inchikey"].endswith(expected_suffix)
    structures = {item["row_number"]: item for item in p0["structures"]}
    for row_number, (expected_suffix, comp_id, formula, heavy) in expected.items():
        structure = structures[row_number]
        assert structure["comp_id"] == comp_id
        assert structure["chain_ids"] == ["C", "D"]
        assert structure["heavy_atoms_per_chain"]["C"] == heavy
        assert structure["heavy_atoms_per_chain"]["D"] == heavy
        assert structure["ccd_descriptors"]["formula"] == formula
        assert structure["ccd_descriptors"]["inchikey"].endswith(expected_suffix)
        for chain in structure["chain_results"]:
            assert chain["rdkit_3d"]["inchikey"].endswith(expected_suffix)
            assert chain["rdkit_3d"]["cip_codes"] == ["S"]
        assert structure["pdb_title"]
        assert structure["pdb_citation"]["doi"]
        assert structure["pdb_citation"]["pmid"]


def test_p0_row_verdicts_and_cross_identification(audit):
    p0 = audit["p0_audit"]
    rows = {row["row_number"]: row for row in p0["rows"]}
    expected = {
        410527: {
            "verdict": "UNKNOWN",
            "pdb": "3I4A",
            "comp": "LN5",
            "ki": 145000.0,
            "cid": 44593548,
            "sid": "252826949",
            "monomer": 152699,
            "citation": ("10.1021/bi9007098", "19663506"),
            "paper_status": "NOT_IN_ABSTRACT_AND_FULLTEXT_BLOCKED",
            "opposite": "ZYIBCZWVLDODOL-ZCFIWIBFSA-N",
            "rdkit": "ZYIBCZWVLDODOL-LURJTMIESA-N",
        },
        410529: {
            "verdict": "UNKNOWN",
            "pdb": "2JAJ",
            "comp": "D20",
            "ki": 13000.0,
            "cid": 11413609,
            "sid": "251911201",
            "monomer": 141899,
            "citation": ("10.1038/nm1543", "17273169"),
            "paper_status": "ABSTRACT_PARTIAL",
            "opposite": "XMBSMMCPKFDGEO-SSDOTTSWSA-N",
            "rdkit": "XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        },
    }
    cross = {row["row_number"]: row for row in p0["cross_identification_table"]}
    assert set(cross) == set(expected)
    for row_id, info in expected.items():
        row = rows[row_id]
        assert row["verdict"] == info["verdict"]
        assert row["verdict_reason"]
        assert row["verdict_components"]["connectivity"] == "MATCH"
        assert row["verdict_components"]["provided_key_vs_rdkit_3d_pubchem"] == "FIELD_MISMATCH_UNSPECIFIED_VS_S"
        assert row["verdict_components"]["opposite_R_observed"] is False
        assert row["verdict_components"]["primary_source_absolute_stereo_label"] == "UNKNOWN_ACCESS_BLOCKED"
        assert len(row["explicit_mismatch_fields"]) == 3
        assert len(row["access_unavailable_fields"]) >= 2
        assert row["paper_label_support"]["status"] == info["paper_status"]
        layers = row["stereochemistry_layers"]
        assert layers["provided_stereo_status"] == "unspecified"
        assert layers["raw_cxsmiles_has_r_marker"] is True
        assert layers["raw_smiles_has_at_marker"] is True
        assert layers["rdkit_stereo_group_count"] == 0
        assert layers["rdkit_cxsmiles_data"] == "|r|"
        assert layers["rdkit_cip_codes"] == ["S"]
        assert layers["ccd_inchikey"] == info["rdkit"]
        assert layers["pubchem_inchikey"] == info["rdkit"]
        assert layers["pdb_citation"]["doi"] == info["citation"][0]
        assert layers["pdb_citation"]["pmid"] == info["citation"][1]
        assert layers["pdb_citation"]["journal"]
        assert layers["pdb_citation"]["year"]
        assert layers["pdb_title"]
        c = cross[row_id]
        assert c["doi"] == "10.3109/14756366.2011.573480"
        assert c["pmid"] == "21740101"
        assert c["uniprot_primary_id"] == "O94760"
        assert "DIMETHYLARGININE DIMETHYLAMINOHYDROLASE 1" in c["target_name"].upper()
        assert c["target_sequence_sha256"] == "2c53eba58f34bb04d399fdc340dffd55300d6c0334af7b7286539dbd62bb7323"
        assert c["ki_nM_normalized"] == info["ki"]
        assert c["pdb_id"] == info["pdb"]
        assert c["comp_id"] == info["comp"]
        assert c["pdb_citation_doi"] == info["citation"][0]
        assert c["pdb_citation_pmid"] == info["citation"][1]
        assert c["pubchem_cid"] == info["cid"]
        assert c["pubchem_sid"] == info["sid"]
        assert int(c["bindingdb_monomer_id"]) == info["monomer"]
        assert c["bindingdb_entry_doi"] == "10.7270/Q24B3064"
        assert "DDAH" in c["pdb_title"].upper()
        assert c["row_verdict"] == "UNKNOWN"


def test_p0_stereochemistry_counterexamples_and_rdkit_diagnostics(audit):
    p0 = audit["p0_audit"]
    examples = p0["stereochemistry_counterexamples"]
    assert len(examples) == 8
    assert {e["category"] for e in examples} == {
        "unspecified_stereo_key",
        "relative_stereo_marker",
        "opposite_stereo_epimer_synthetic",
        "same_connectivity_three_stereo_forms",
    }
    by_row = {}
    for ex in examples:
        assert ex["connectivity_same_all_forms"] is True
        assert ex["opposite_r_observed_in_source_or_3d_or_pubchem"] is False
        assert ex["synthetic_opposite_r_key"]
        assert ex["synthetic_opposite_r_cip"] == ["R"]
        assert len(set(ex["connectivity_blocks"].values())) == 1
        by_row.setdefault(ex["row_number"], set()).add(ex["category"])
        if ex["category"] == "relative_stereo_marker":
            assert ex["raw_has_cxsmiles_r_marker"] is True
            assert ex["raw_has_at_marker"] is True
            assert ex["rdkit_cxsmiles_data"] == "|r|"
            assert ex["rdkit_stereo_group_count"] == 0
        if ex["category"] == "opposite_stereo_epimer_synthetic":
            assert ex["synthetic_opposite_r_smiles"]
    assert by_row == {
        410527: {
            "unspecified_stereo_key",
            "relative_stereo_marker",
            "opposite_stereo_epimer_synthetic",
            "same_connectivity_three_stereo_forms",
        },
        410529: {
            "unspecified_stereo_key",
            "relative_stereo_marker",
            "opposite_stereo_epimer_synthetic",
            "same_connectivity_three_stereo_forms",
        },
    }
    opposite = {
        e["row_number"]: e["synthetic_opposite_r_key"]
        for e in examples
        if e["category"] == "opposite_stereo_epimer_synthetic"
    }
    assert opposite == {
        410527: "ZYIBCZWVLDODOL-ZCFIWIBFSA-N",
        410529: "XMBSMMCPKFDGEO-SSDOTTSWSA-N",
    }
    for row in p0["rows"]:
        rd = row["rdkit_2d"]
        assert rd["rdkit_version"] == "2022.09.5"
        assert "MolFromSmiles" in rd["parse_options"]
        assert rd["normalization_pre"]["inchikey"] == rd["rdkit_key"]
        assert rd["normalization_post"]["inchikey"] == rd["rdkit_key"]
        assert rd["raw_input_before_normalization"] == row["raw_fields"]["ligand_smiles_raw"]
    assert p0["regression_preservation"]["pass"] is True
    assert all(p0["regression_preservation"]["checks"].values())


def test_p0_population_and_counterexamples(audit):
    p0 = audit["p0_audit"]
    pop = p0["population_and_counterexample_audit"]
    assert pop["total_direct_rows"] == 93088
    assert pop["with_r_marker_rows"] == 13796
    assert pop["with_r_provided_unspecified_rows"] == 13014
    assert pop["with_r_provided_stereo_specified_rows"] == 782
    assert pop["with_r_rdkit_key_evaluated_rows"] == 13796
    assert pop["with_r_rdkit_key_mismatch_rows"] == 13796
    assert pop["with_r_rdkit_key_match_rows"] == 0
    counterexamples = p0["counterexamples"]
    assert len(counterexamples) == 17
    categories = sorted({item["category"] for item in counterexamples})
    assert categories == [
        "no_r_control_provided_key_unspecified",
        "no_r_control_provided_stereo_specified_matches_rdkit",
        "r_group_provided_key_unspecified_but_stereo_smiles",
        "r_group_provided_key_vs_rdkit_key_mismatch",
        "r_group_without_r_rdkit_generates_stereo_key",
    ]
    rows = {item["row_number"] for item in counterexamples}
    assert {410527, 410529} <= rows
    assert p0["p0_fail_closed_pass"] is True
    assert p0["p0_failures"] == []


def test_p1_no_target_counts_keep_activity_and_comparison_denominators_separate(audit):
    ledger = audit["p1_audit"]["p1_activity_reason_ledger"]
    totals = ledger["totals"]
    assert totals["activities_total"] == 406
    assert totals["activities_valid"] == 37
    assert totals["activities_invalid"] == 369
    assert totals["comparison_hits_total"] == 969
    assert totals["valid_hits"] == 37
    assert totals["nonvalid_hits"] == 932
    assert totals["nonvalid_hit_breakdown"] == {
        "no_target_sequence_match_in_cif": 918,
        "ligand_element_composition_mismatch": 10,
        "no_ligand_contacting_chain_sequence_match": 4,
    }
    rows = {row["reason"]: row for row in ledger["reason_ledger"]}
    no_target = rows["no_target_sequence_match_in_cif"]
    summary = no_target["summary_only"]
    hits = no_target["comparison_hit_ledger"]
    assert summary["occurrences_invalid_only_activities"] == 907
    assert summary["unique_activities_invalid_only"] == 119
    assert summary["occurrences_all_activities"] == 918
    assert summary["unique_activities_all"] == 129
    assert summary["occurrences_secondary_in_valid_activities"] == 11
    assert summary["unique_valid_activities_with_secondary_reason"] == 10
    assert summary["denominator_all_activities"] == 406
    assert summary["denominator_invalid_only_activities"] == 369
    assert hits["hit_occurrences"] == 918
    assert hits["unique_activities"] == 129
    assert hits["hit_occurrences_from_valid_activities"] == 11
    assert hits["hit_occurrences_from_invalid_activities"] == 907
    assert hits["denominator_all_comparisons"] == 969
    assert no_target["stored_record_reason_counts"] == 907
    assert no_target["stored_all_hit_reason_counts"] == 918
    assert totals["reason_summary_occurrences_invalid_only"] == 1167
    assert totals["reason_summary_occurrences_all_activities"] == 1178
    assert totals["reason_summary_occurrences_secondary_in_valid"] == 11
    assert totals["reason_summary_stored_record_counts_sum"] == 1204
    assert totals["records_with_any_reason_summary"] == 379
    assert totals["records_with_zero_reason_summary"] == 27
    # 907/129 was the P1 error: the 907 numerator belongs to the 119 invalid-activity
    # summary population, while 129 is the all-activity / comparison-hit population.
    reconciliation = ledger["p1_error_reconciliation"]
    assert reconciliation["reported_in_stage251_compact_summary"] == {
        "no_target_occurrences": 907,
        "unique_activities": 129,
    }
    assert reconciliation["correct_separated_figures"]["no_target_summary_unique_activities_invalid_only"] == 119
    assert all(ledger["checks"].values())
    assert ledger["failures"] == []


def test_p1_multi_reason_activities_and_combination_distribution(audit):
    ledger = audit["p1_audit"]["p1_activity_reason_ledger"]
    multi = ledger["multi_reason_activities"]
    assert [row["activity_id"] for row in multi] == [
        "16914316",
        "16914358",
        "16914419",
        "16914604",
        "16915302",
    ]
    assert [row["summary_occurrences"] for row in multi] == [5, 5, 5, 11, 5]
    assert [row["comparison_hit_count"] for row in multi] == [5, 5, 5, 11, 5]
    for row in multi:
        assert row["strict_3d_valid"] is False
        assert row["reasons"] == {
            "ligand_element_composition_mismatch": 2,
            "no_target_sequence_match_in_cif": 3 if row["activity_id"] != "16914604" else 9,
        }
    combos = ledger["reason_combination_distribution"]
    assert len(combos) == 6
    assert sum(row["activity_count"] for row in combos) == 406
    by_key = {
        (row["validity"], row["reason_combination"]): row["activity_count"] for row in combos
    }
    assert by_key[("invalid", "ligand_element_composition_mismatch + no_target_sequence_match_in_cif")] == 5
    assert by_key[("valid", "(no reason summary)")] == 27
    assert by_key[("invalid", "no_ligand_pdb_mapping")] == 246
    assert by_key[("invalid", "no_target_sequence_match_in_cif")] == 114
    assert by_key[("invalid", "no_ligand_contacting_chain_sequence_match")] == 4
    assert by_key[("valid", "no_target_sequence_match_in_cif")] == 10


def test_p1_reason_ledger_recomputes_on_synthetic_records_and_fails_closed(module, monkeypatch, tmp_path):
    valid_hit = {"valid": True, "reason": "valid_strict_3d_ligand_target_contact"}
    nonvalid_hit = {"valid": False, "reason": "no_target_sequence_match_in_cif"}
    payload = {
        "strict_3d_audit": {
            "record_reason_counts": {
                "no_target_sequence_match_in_cif": 2,
                "ligand_element_composition_mismatch": 1,
                "valid": 2,
            },
            "all_hit_reason_counts": {
                "valid_strict_3d_ligand_target_contact": 2,
                "no_target_sequence_match_in_cif": 3,
                "ligand_element_composition_mismatch": 1,
            },
            "records": [
                {
                    "activity_id": "A1",
                    "record_id": "R1",
                    "strict_3d_valid": True,
                    "strict_3d_reason_summary": {},
                    "strict_3d_valid_hits": [valid_hit],
                    "strict_3d_nonvalid_hits": [],
                },
                {
                    "activity_id": "A2",
                    "record_id": "R2",
                    "strict_3d_valid": True,
                    "strict_3d_reason_summary": {"no_target_sequence_match_in_cif": 1},
                    "strict_3d_valid_hits": [valid_hit],
                    "strict_3d_nonvalid_hits": [nonvalid_hit],
                },
                {
                    "activity_id": "A3",
                    "record_id": "R3",
                    "strict_3d_valid": False,
                    "strict_3d_reason_summary": {
                        "no_target_sequence_match_in_cif": 2,
                        "ligand_element_composition_mismatch": 1,
                    },
                    "strict_3d_valid_hits": [],
                    "strict_3d_nonvalid_hits": [
                        nonvalid_hit,
                        nonvalid_hit,
                        {"valid": False, "reason": "ligand_element_composition_mismatch"},
                    ],
                },
            ],
        }
    }
    path = tmp_path / "synthetic_full_records.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(module, "CHEMBL_FULL_RECORDS", path)
    ledger = module.build_p1_activity_reason_ledger()
    assert ledger["source_present"] is True
    assert ledger["totals"]["activities_total"] == 3
    assert ledger["totals"]["comparison_hits_total"] == 6
    rows = {row["reason"]: row for row in ledger["reason_ledger"]}
    no_target = rows["no_target_sequence_match_in_cif"]
    assert no_target["summary_only"]["occurrences_invalid_only_activities"] == 2
    assert no_target["summary_only"]["unique_activities_invalid_only"] == 1
    assert no_target["summary_only"]["occurrences_secondary_in_valid_activities"] == 1
    assert no_target["summary_only"]["occurrences_all_activities"] == 3
    assert no_target["comparison_hit_ledger"]["hit_occurrences"] == 3
    assert no_target["comparison_hit_ledger"]["hit_occurrences_from_valid_activities"] == 1
    assert no_target["comparison_hit_ledger"]["hit_occurrences_from_invalid_activities"] == 2
    assert len(ledger["multi_reason_activities"]) == 1
    assert ledger["multi_reason_activities"][0]["activity_id"] == "A3"
    # Synthetic counts must fail closed against the frozen 406/969 population checks.
    assert ledger["checks"]["activity_reason_ledger_records_406"] is False
    assert ledger["checks"]["activity_reason_ledger_comparisons_969"] is False
    assert ledger["failures"]


@pytest.mark.skipif(not LOCAL_FULL_RECORDS.exists(), reason="local Stage 2.5.1 audit cache absent")
def test_p1_reason_ledger_matches_local_full_records(module, audit):
    fresh = module.build_p1_activity_reason_ledger()
    assert fresh["source_present"] is True
    assert fresh["failures"] == []
    assert all(fresh["checks"].values())
    committed = audit["p1_audit"]["p1_activity_reason_ledger"]
    assert fresh["totals"] == committed["totals"]
    assert fresh["source_sha256"] == committed["source_sha256"]
    assert fresh["reason_ledger"] == committed["reason_ledger"]


def test_p1_baseline_recovery_chembl_and_scenarios(audit):
    p1 = audit["p1_audit"]
    assert p1["baseline_tier_a"]["eval_records"] == {"Ki": 2, "Kd": 0}
    assert p1["baseline_tier_a"]["tier_a_group_count"] == 3
    assert p1["recovered_bindingdb"]["clean_group_count"] == 6
    assert p1["recovered_bindingdb"]["new_formal_eval_increment"] == 0
    assert len(p1["recovered_bindingdb"]["new_recovered_split"]) == 2
    assert all(
        item["combined_recomputed_split"] == "dev"
        for item in p1["recovered_bindingdb"]["new_recovered_split"]
    )
    ch = p1["chembl_funnel"]
    assert ch["license_eligible_under_frozen_contract"] is False
    assert ch["accepted_strict_records"] == 406
    assert ch["accepted_type_counts"] == {"Kd": 406}
    assert ch["ic50_excluded_count"] == 660
    assert ch["kept_groups"] == 15 and ch["conflict_groups"] == 3
    assert ch["clean_groups"] == 0
    assert ch["leakage_flag_counts"]["binding_site_sequence_identity_ge_0.40"] == 15
    scenarios = {item["scenario_id"]: item for item in p1["scenarios"]}
    assert scenarios["S0_frozen_contract_baseline"]["shortfall_Ki_to_200"] == 198
    assert scenarios["S0_frozen_contract_baseline"]["shortfall_Kd_to_200"] == 200
    assert scenarios["S1_recovered_new2_counted_total_not_formal_eval"]["formal_eval_Ki_after"] == 2
    assert scenarios["S2_upper_bound_new2_all_moved_to_independent_eval"]["formal_eval_Ki_after"] == 4
    assert scenarios["S2_upper_bound_new2_all_moved_to_independent_eval"]["shortfall_Ki_to_200"] == 196
    assert all(item["g4_status"] == "BLOCKED" for item in p1["scenarios"])
    assert p1["p1_fail_closed_pass"] is True
    assert p1["p1_failures"] == []


def test_committed_evidence_contract_and_csv_consistency(audit):
    assert audit["audit_status"] == "READY_FOR_CENTRAL_REVIEW"
    assert audit["g4_gate_result"] == "BLOCKED"
    assert audit["p0_audit"]["p0_fail_closed_pass"] is True
    assert audit["p0_audit"]["regression_preservation"]["pass"] is True
    assert audit["p1_audit"]["p1_fail_closed_pass"] is True
    assert all(value is False for value in audit["claim_flags"].values())
    assert audit["non_sealing_zero_torch_zero_network"]["vault_sealed"] is False
    assert audit["non_sealing_zero_torch_zero_network"]["locked_v1_exists"] is False
    assert audit["frozen_invariants"]["official_K"] == 101
    assert audit["frozen_invariants"]["G4_STATUS"] == "BLOCKED"
    assert EVIDENCE_JSON.stat().st_size < 2 * 1024 * 1024
    for key, path_str in audit["evidence_outputs"].items():
        if key == "md":
            continue
        path = resolve_evidence_output(path_str)
        assert path.exists(), key
        assert path.stat().st_size < 2 * 1024 * 1024, key
    # Verify source digests recorded for repo evidence.
    for key, expected_path in (
        ("baseline_json", "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.json"),
        ("recovery_json", "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/step11_stage2_5_2_w1_g4_recovery_audit.json"),
        ("chembl_json", "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_g4_audit.json"),
    ):
        source = audit["p1_audit"]["source_hash_and_frozen_inputs"][key]
        assert source["sha256"]
        resolved = resolve_repo_artifact(
            source["path"], expected_path, source["sha256"]
        )
        assert resolved == (REPO / expected_path).resolve()
        assert resolved.is_file()
    # CSV ledger must agree with JSON ledger.
    ledger = audit["p1_audit"]["p1_activity_reason_ledger"]
    with (EVIDENCE_DIR / "p1_activity_reason_ledger.csv").open(encoding="utf-8") as handle:
        csv_rows = {row["reason"]: row for row in csv.DictReader(handle)}
    for row in ledger["reason_ledger"]:
        csv_row = csv_rows[row["reason"]]
        assert int(csv_row["summary_occurrences_invalid_only_activities"]) == row["summary_only"]["occurrences_invalid_only_activities"]
        assert int(csv_row["summary_unique_activities_invalid_only"]) == row["summary_only"]["unique_activities_invalid_only"]
        assert int(csv_row["summary_occurrences_all_activities"]) == row["summary_only"]["occurrences_all_activities"]
        assert int(csv_row["summary_unique_activities_all"]) == row["summary_only"]["unique_activities_all"]
        assert int(csv_row["comparison_hit_occurrences"]) == row["comparison_hit_ledger"]["hit_occurrences"]
        assert int(csv_row["activity_denominator_all"]) == 406
        assert int(csv_row["comparison_denominator_all"]) == 969
    with (EVIDENCE_DIR / "p1_activity_multi_reason_ledger.csv").open(encoding="utf-8") as handle:
        multi_csv = list(csv.DictReader(handle))
    assert len(multi_csv) == 5
    assert [row["activity_id"] for row in multi_csv] == ["16914316", "16914358", "16914419", "16914604", "16915302"]
    with (EVIDENCE_DIR / "p0_row_stereochemistry_comparison.csv").open(encoding="utf-8") as handle:
        p0_rows = {int(row["row_number"]): row for row in csv.DictReader(handle)}
    assert set(p0_rows) == {410527, 410529}
    for row_id, row in p0_rows.items():
        assert row["verdict"] == "UNKNOWN"
        assert row["raw_has_r_marker"] == "True"
        assert row["rdkit_version"] == "2022.09.5"
        assert row["provided_stereo_status"] == "unspecified"
        assert row["rdkit_pre_normalization_key"].endswith(
            "LURJTMIESA-N" if row_id == 410527 else "ZETCQYMHSA-N"
        )
        assert json.loads(row["verdict_components_json"])["connectivity"] == "MATCH"
    with (EVIDENCE_DIR / "p0_stereochemistry_counterexamples.csv").open(encoding="utf-8") as handle:
        stereo_csv = list(csv.DictReader(handle))
    assert len(stereo_csv) == 8
    assert {row["category"] for row in stereo_csv} == {
        "unspecified_stereo_key",
        "relative_stereo_marker",
        "opposite_stereo_epimer_synthetic",
        "same_connectivity_three_stereo_forms",
    }


@pytest.mark.skipif(not LOCAL_FULL_RECORDS.exists(), reason="local Stage 2.5.1 audit cache absent")
def test_p1_activity_reason_ledger_csv_denominators(audit):
    ledger = audit["p1_audit"]["p1_activity_reason_ledger"]
    reconciliation = ledger["p1_error_reconciliation"]
    figures = reconciliation["correct_separated_figures"]
    assert figures["no_target_summary_occurrences_invalid_only"] == 907
    assert figures["no_target_summary_unique_activities_invalid_only"] == 119
    assert figures["no_target_summary_occurrences_all_activities"] == 918
    assert figures["no_target_summary_unique_activities_all"] == 129
    assert figures["no_target_secondary_occurrences_in_valid_activities"] == 11
    assert figures["no_target_secondary_unique_valid_activities"] == 10
    assert figures["total_activity_denominator"] == 406
    assert figures["invalid_activity_denominator"] == 369
    assert figures["total_comparison_hit_denominator"] == 969
    nonvalid = ledger["nonvalid_hit_count_distribution"]
    assert sum(nonvalid["valid_activities"].values()) == 37
    assert sum(nonvalid["invalid_activities"].values()) == 369
    assert nonvalid["valid_activities"] == {"0": 27, "1": 9, "2": 1}
    assert sum(ledger["valid_hit_count_distribution"].values()) == 37
    assert ledger["valid_hit_count_distribution"] == {"1": 37}


def _write_artifact(root: Path, relative: str, content: bytes = b"trusted\n") -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_path_resolver_passes_for_relocated_checkout_with_provenance(tmp_path):
    relative = "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/source.json"
    current_root = tmp_path / "relocated" / "repo"
    artifact = _write_artifact(current_root, relative)
    expected_sha = sha256_path(artifact)
    historical_root = tmp_path / "historical" / "root"
    _write_artifact(historical_root, relative)
    recorded = historical_root / relative

    resolved = resolve_repo_artifact(
        recorded, relative, expected_sha, repo_root=current_root
    )

    assert resolved == artifact.resolve()
    assert resolved.is_file()


def test_path_resolver_rejects_same_filename_in_other_directory(tmp_path):
    relative = "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/source.json"
    current_root = tmp_path / "repo"
    artifact = _write_artifact(current_root, relative)
    wrong_directory = (
        "/legacy/root/benchmarks/docking_search_v2/evidence/other_dir/source.json"
    )
    with pytest.raises(AssertionError, match="full repository-relative"):
        resolve_repo_artifact(
            wrong_directory, relative, sha256_path(artifact), repo_root=current_root
        )
    with pytest.raises(AssertionError, match="expected repository-relative directory"):
        resolve_evidence_output(wrong_directory, repo_root=current_root)


def test_path_resolver_rejects_changed_current_or_historical_content(tmp_path):
    relative = "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/source.json"
    current_root = tmp_path / "repo"
    artifact = _write_artifact(current_root, relative, b"expected\n")
    expected_sha = sha256_path(artifact)

    artifact.write_bytes(b"modified\n")
    with pytest.raises(AssertionError, match="SHA-256 mismatch"):
        resolve_repo_artifact(
            f"/legacy/root/{relative}", relative, expected_sha, repo_root=current_root
        )

    artifact.write_bytes(b"expected\n")
    historical_root = tmp_path / "historical" / "root"
    _write_artifact(historical_root, relative, b"different historical bytes\n")
    with pytest.raises(AssertionError, match="provenance file content differs"):
        resolve_repo_artifact(
            historical_root / relative,
            relative,
            expected_sha,
            repo_root=current_root,
        )


def test_path_resolver_rejects_missing_artifact(tmp_path):
    relative = "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/missing.json"
    current_root = tmp_path / "repo"
    (current_root / relative).parent.mkdir(parents=True, exist_ok=True)
    with pytest.raises(AssertionError, match="missing"):
        resolve_repo_artifact(
            f"/legacy/root/{relative}", relative, "0" * 64, repo_root=current_root
        )
    with pytest.raises(AssertionError, match="missing"):
        resolve_evidence_output(f"/legacy/root/{relative}", repo_root=current_root)


def test_path_resolver_rejects_escape_and_symlink_outside_repo(tmp_path):
    current_root = tmp_path / "repo"
    relative = "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/source.json"
    artifact = _write_artifact(current_root, relative)
    with pytest.raises(AssertionError, match="unsafe or empty"):
        resolve_repo_artifact(
            f"/legacy/root/{relative}",
            "benchmarks/../../outside.json",
            repo_root=current_root,
        )
    with pytest.raises(AssertionError, match="unsafe recorded provenance"):
        resolve_repo_artifact(
            "/legacy/root/benchmarks/../outside.json",
            relative,
            sha256_path(artifact),
            repo_root=current_root,
        )
    outside = tmp_path / "outside.json"
    outside.write_bytes(artifact.read_bytes())
    artifact.unlink()
    artifact.symlink_to(outside)
    with pytest.raises(AssertionError, match="escapes repository root"):
        resolve_repo_artifact(
            f"/legacy/root/{relative}",
            relative,
            sha256_path(outside),
            repo_root=current_root,
        )
