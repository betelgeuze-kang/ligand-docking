import csv
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO
    / "benchmarks/docking_search_v2/step11_stage2_5_4_w1_p1_source_verification_audit.py"
)
EVIDENCE_DIR = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1"
EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage2_5_4_w1_p1_source_verification_audit.json"
)
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage2_5_4_w1_p1_source_verification_audit.md"
ROW_CSV = EVIDENCE_DIR / "p1_row_stereochemistry_verdicts.csv"
COMPARISON_CSV = EVIDENCE_DIR / "p1_source_comparison.csv"
COUNTEREXAMPLE_CSV = EVIDENCE_DIR / "p1_counterexamples.csv"
ACCESS_CSV = EVIDENCE_DIR / "p0_p1_source_access_log.csv"
LOCAL_SOURCES = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources"
)
LOCAL_CCD = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w1/rcsb/components.cif.gz"
)
LOCAL_CIF_3I4A = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w1/rcsb/cif/3I4A.cif.gz"
)
LOCAL_CIF_2JAJ = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w1/rcsb/cif/2JAJ.cif.gz"
)


def load_module(name="step11_stage2_5_4_w1_audit_mod"):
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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def test_zero_torch_import():
    had_torch = "torch" in sys.modules
    saved = sys.modules.get("torch")
    sys.modules["torch"] = None
    try:
        module = load_module("step11_stage2_5_4_w1_zero_torch_mod")
        assert (
            module.SCHEMA_ID
            == "betelgeuze.stage11_stage2_5_4_w1_p1_source_verification/1.0.0"
        )
        assert "torch" not in sys.modules or sys.modules["torch"] is None
    finally:
        if had_torch:
            sys.modules["torch"] = saved
        else:
            sys.modules.pop("torch", None)


def test_frozen_invariants_and_scope(audit):
    assert audit["schema_id"] == (
        "betelgeuze.stage11_stage2_5_4_w1_p1_source_verification/1.0.0"
    )
    assert audit["audit_status"] == "READY_FOR_CENTRAL_REVIEW"
    assert audit["g4_status"] == "BLOCKED"
    assert audit["g6_status"] == "BLOCKED"
    assert audit["non_sealing_zero_torch_zero_network"] is True
    assert all(value is False for value in audit["claim_flags"].values())
    inv = audit["frozen_invariants"]
    assert inv["official_K"] == 101
    assert inv["existing_frozen_tier_a_strict_eval_counts"] == {"Ki": 2, "Kd": 0}
    assert inv["remaining_shortfall"] == {"Ki": 198, "Kd": 200}
    assert inv["new_formal_independent_eval_increment"] == 0
    assert inv["locked_v1_exists"] is False
    assert inv["baseline_clean18_pdbs_match"] is True
    assert inv["recovery_clean6_pdbs_match_expected"] is True
    assert inv["recovery_new2_pdbs_match_expected"] is True
    assert inv["new_rows_disposition"] == "DEV_ONLY_NOT_PROMOTED"
    assert (
        audit["executive_summary"][
            "new_eligible_verified_records_under_frozen_whitelist"
        ]
        == 0
    )


def test_two_rows_have_corroborated_s_structure_but_fail_closed_conflict(audit):
    rows = {row["row_number"]: row for row in audit["primary_rows"]}
    assert set(rows) == {410527, 410529}
    expected = {
        410527: {
            "provided": "ZYIBCZWVLDODOL-UHFFFAOYSA-N",
            "s_key": "ZYIBCZWVLDODOL-LURJTMIESA-N",
            "opposite": "ZYIBCZWVLDODOL-ZCFIWIBFSA-N",
            "comp": "LN5",
            "pdb": "3I4A",
            "doi": "10.1021/bi9007098",
            "pmid": "19663506",
            "ki_nm": 145000.0,
        },
        410529: {
            "provided": "XMBSMMCPKFDGEO-UHFFFAOYSA-N",
            "s_key": "XMBSMMCPKFDGEO-ZETCQYMHSA-N",
            "opposite": "XMBSMMCPKFDGEO-SSDOTTSWSA-N",
            "comp": "D20",
            "pdb": "2JAJ",
            "doi": "10.1038/nm1543",
            "pmid": "17273169",
            "ki_nm": 13000.0,
        },
    }
    for row_number, exp in expected.items():
        row = rows[row_number]
        stereo = row["stereochemistry_layers"]
        layers = row["independent_structure_layers"]
        assert row["verdict"] == "CONFLICT"
        assert row["disposition"] == "DEV_ONLY_NOT_PROMOTED"
        assert row["formal_eval_increment"] == 0
        assert row["bindingdb_affinity_row"]["ki_nm_parsed"] == pytest.approx(
            exp["ki_nm"]
        )
        assert row["bindingdb_affinity_row"]["assay_type"] == "Ki"
        assert row["bindingdb_affinity_row"]["relative_relation"] == "="
        assert row["bindingdb_affinity_row"]["unit"] == "nM"
        assert row["bindingdb_affinity_row"]["not_ic50_substitution"] is True
        assert stereo["provided_inchikey"] == exp["provided"]
        assert stereo["rdkit_inchikey"] == exp["s_key"]
        assert stereo["opposite_enantiomer_inchikey"] == exp["opposite"]
        assert stereo["unspecified_stereo_inchikey"] == exp["provided"]
        assert stereo["connectivity_conflict"] is False
        assert stereo["stereo_conflict"] is True
        assert stereo["agreement_matrix"]["provided_vs_rdkit"] == "CONFLICT"
        assert stereo["agreement_matrix"]["rdkit_vs_ccd"] == "MATCH"
        assert stereo["agreement_matrix"]["rdkit_vs_coordinate"] == "MATCH"
        assert stereo["agreement_matrix"]["rdkit_vs_pubchem"] == "MATCH"
        assert "raw_cxsmiles_has_relative_stereo_flag__r__" in " ".join(
            row["verdict_reasons"]
        )
        assert "provided_key_differs_from_raw_smiles_rdkit_key" in row[
            "verdict_reasons"
        ]
        assert layers["ccd"]["comp_id"] == exp["comp"]
        assert layers["ccd"]["ideal_coordinate_inchikey"] == exp["s_key"]
        assert layers["pdb_3d"]["pdb_id"] == exp["pdb"]
        assert layers["pdb_3d"]["citation"]["doi"] == exp["doi"]
        assert layers["pdb_3d"]["citation"]["pmid"] == exp["pmid"]
        assert len(layers["pdb_3d"]["contact_residue_labels_5A_union"]) >= 30
        checks = row["pdb_citation_cross_checks"]
        assert checks["pdb_citation_doi_matches"] is True
        assert checks["pdb_citation_pmid_matches"] is True
        assert layers["pubchem"]["property_inchikey"] == exp["s_key"]
        assert layers["pubchem"]["aid_smiles_rdkit"]["inchikey"] == exp["s_key"]


def test_counterexamples_cover_fail_closed_classes(module, audit):
    assert audit["p0_p1_key_verification"]["counterexamples_all_pass"] is True
    cases = {case["case_id"]: case for case in audit["counterexamples"]}
    assert cases["synthetic_match_all_layers_s"]["actual_verdict"] == "MATCH"
    assert cases["opposite_enantiomer_conflict"]["actual_verdict"] == "CONFLICT"
    assert cases["relative_stereo_flag_conflict"]["actual_verdict"] == "CONFLICT"
    assert cases["connectivity_mismatch_conflict"]["actual_verdict"] == "CONFLICT"
    assert cases["missing_3d_evidence_unknown"]["actual_verdict"] == "UNKNOWN"
    assert (
        cases["label_unconfirmed_but_structure_match_unknown"]["actual_verdict"]
        == "UNKNOWN"
    )
    s_key = "ZYIBCZWVLDODOL-LURJTMIESA-N"
    independent = {
        "ccd": s_key,
        "cif": s_key,
        "pubchem": s_key,
    }
    assert (
        module.evaluate_row_verdict(
            provided_key="ZYIBCZWVLDODOL-JTQLQIEISA-N",
            rdkit_key=s_key,
            independent_keys=independent,
            raw_cx_flag=None,
            label_status="MATCH",
            missing_layers=[],
        )["verdict"]
        == "CONFLICT"
    )
    assert (
        module.evaluate_row_verdict(
            provided_key=s_key,
            rdkit_key=s_key,
            independent_keys={**independent, "cif": ""},
            raw_cx_flag=None,
            label_status="MATCH",
            missing_layers=[],
        )["verdict"]
        == "UNKNOWN"
    )
    assert (
        module.evaluate_row_verdict(
            provided_key=s_key,
            rdkit_key=s_key,
            independent_keys=independent,
            raw_cx_flag="|r|",
            label_status="MATCH",
            missing_layers=[],
        )["verdict"]
        == "CONFLICT"
    )


def test_source_comparison_strategy_and_claim_locator_ledger(audit):
    rows = audit["alternative_source_comparison"]
    assert len(rows) == 12
    by_id = {row["source_id"]: row for row in rows}
    assert "LIT-PCBA" in by_id
    assert "LIT_PCBA" not in by_id
    required = {
        "license_or_terms",
        "contract_whitelist_status",
        "decision",
        "official_url",
        "url_access_status",
        "version_or_release",
        "observed_denominator",
        "observed_funnel",
        "expected_evidence_yield",
        "commercial_use",
        "cost_effort",
        "risk",
        "recommendation",
        "stage254_probe",
        "stage254_verdict",
        "failure_or_limit",
    }
    for row in rows:
        assert required <= set(row)
        for key in required:
            assert str(row[key]).strip() not in {"", "None", "nan"}
    assert "CC BY-SA 3.0" in by_id["ChEMBL_37"]["failure_or_limit"] or (
        "CC BY-SA 3.0" in by_id["ChEMBL_37"]["license_or_terms"]
    )
    assert "outside frozen whitelist" in by_id["ChEMBL_37"]["stage254_verdict"]
    assert by_id["BindingDB_direct"]["contract_whitelist_status"].startswith("ALLOWED")
    assert by_id["RCSB_PDB"]["contract_whitelist_status"].startswith("ALLOWED")
    lit = audit["lit_pcba_stage254_recheck"]
    assert lit["clean6_ligand_keys_with_lit_hits"] == []
    chembl_lit = lit["lit_pcba_chembl_ligands_scan.json"]
    assert chembl_lit["candidate_unique_ligand_count"] == 15
    assert chembl_lit["exact_canonical_smiles_hit_count"] == 0
    assert chembl_lit["tanimoto_ge_0.85_hit_count"] == 0
    assert chembl_lit["lit_ligands_scanned"] == 1_565_523
    recovered_lit = lit["lit_pcba_recovered_ligands_scan.json"]
    assert recovered_lit["lit_ligands_scanned"] == 1_565_523
    claims = audit["claim_basis_ledger"]
    assert len(claims) == 8
    for claim in claims:
        assert claim["compound_number"]
        assert claim["stereochemistry_basis"]
        assert claim["measured_value_basis"]
        assert claim["locator"]
        assert claim["artifacts"]
        for artifact in claim["artifacts"]:
            assert artifact["url"]
            assert artifact["checked_at_utc"]
            assert artifact["sha256"]


def test_public_access_search_and_limitations(audit):
    routes = audit["public_access_and_repository_search"]
    assert len(routes) == 6
    assert all(route["route"] and route["result"] for route in routes)
    assert any("403" in route["result"] for route in routes)
    assert audit["missing_or_failed_access_artifacts"] == {}
    assert audit["source_hash_checks"]["bindingdb_archive_sha256_matches"] is True
    assert audit["source_hash_checks"]["ccd_archive_sha256_matches"] is True
    assert all(value is True for value in audit["source_hash_checks"].values())
    assert audit["lit_pcba_stage254_recheck"]["clean6_ligand_keys_checked"]
    joined = " ".join(audit["limitations"])
    assert "403" in joined
    assert "DEV-only" in joined or "DEV" in joined
    assert all(flag is False for flag in audit["claim_flags"].values())


def test_committed_csv_and_markdown_consistency(audit):
    assert EVIDENCE_JSON.exists()
    assert EVIDENCE_MD.exists()
    row_rows = list(csv.DictReader(ROW_CSV.open(encoding="utf-8")))
    assert len(row_rows) == 2
    assert {row["row_number"] for row in row_rows} == {"410527", "410529"}
    row_by_id = {row["row_number"]: row for row in row_rows}
    for row in audit["primary_rows"]:
        csv_row = row_by_id[str(row["row_number"])]
        assert csv_row["verdict"] == row["verdict"]
        assert csv_row["provided_inchikey"] == row["stereochemistry_layers"][
            "provided_inchikey"
        ]
        assert csv_row["rdkit_inchikey"] == row["stereochemistry_layers"][
            "rdkit_inchikey"
        ]
        assert csv_row["raw_has_relative_stereo_flag__r__"].lower() == "true"
        assert float(csv_row["ki_nm"]) == pytest.approx(
            row["bindingdb_affinity_row"]["ki_nm_parsed"]
        )
        assert csv_row["pdb_citation_doi"] == row["pdb_citation_cross_checks"][
            "expected_doi"
        ]
        assert int(csv_row["mapped_active_site_residue_count_5A"]) == len(
            row["independent_structure_layers"]["pdb_3d"][
                "contact_residue_labels_5A_union"
            ]
        )
        assert "raw_cxsmiles_has_relative_stereo_flag__r__" in csv_row[
            "verdict_reasons"
        ]
    comp_rows = list(csv.DictReader(COMPARISON_CSV.open(encoding="utf-8")))
    assert len(comp_rows) == 12
    assert "LIT-PCBA" in {row["source_id"] for row in comp_rows}
    for field in [
        "license_or_terms",
        "url_access_status",
        "observed_funnel",
        "expected_evidence_yield",
        "recommendation",
    ]:
        assert field in comp_rows[0]
        assert all(row[field] for row in comp_rows)
    counter_rows = list(csv.DictReader(COUNTEREXAMPLE_CSV.open(encoding="utf-8")))
    assert len(counter_rows) == len(audit["counterexamples"])
    assert all(row["passes"] == "True" for row in counter_rows)
    access_rows = list(csv.DictReader(ACCESS_CSV.open(encoding="utf-8")))
    assert len(access_rows) == len(audit["source_access_log"]) == 38
    md = EVIDENCE_MD.read_text(encoding="utf-8")
    for needle in [
        "두 행 대조표",
        "주장별 근거 위치",
        "공개 전문·저장소·보충자료 접근 조사",
        "대체 자료 출처 비교",
        "PDB active-site contacts (≤5 Å union): 39 residues",
        "10.1021/bi9007098",
        "10.1038/nm1543",
        "Ki 2/200",
        "Kd 0/200",
        "CONFLICT",
    ]:
        assert needle in md
    total_bytes = sum(
        path.stat().st_size
        for path in [
            EVIDENCE_JSON,
            EVIDENCE_MD,
            ROW_CSV,
            COMPARISON_CSV,
            COUNTEREXAMPLE_CSV,
            ACCESS_CSV,
        ]
    )
    assert total_bytes < 2 * 1024 * 1024
    for relative, item in audit["output_files"].items():
        path = EVIDENCE_DIR / relative
        if path.exists():
            assert path.stat().st_size == item["bytes"]
            assert _sha256(path) == item["sha256"]


def test_local_source_artifacts_match_committed_hashes(audit):
    source_log = audit["source_access_log"]
    local_paths = [Path(entry["local_path"]) for entry in source_log]
    if not all(path.exists() for path in local_paths):
        pytest.skip("local Stage 2.5.4 source cache is absent in this environment")
    for entry in source_log:
        path = Path(entry["local_path"])
        assert entry["local_exists"] is True
        assert path.stat().st_size == entry["bytes"]
        assert _sha256(path) == entry["sha256"]


def test_ccd_ideal_coordinate_and_cif_citation_parsers(module):
    if not (LOCAL_CCD.exists() and LOCAL_CIF_3I4A.exists() and LOCAL_CIF_2JAJ.exists()):
        pytest.skip("local CCD/CIF cache is absent in this environment")
    gemmi = pytest.importorskip("gemmi")
    ccd_doc = gemmi.cif.read(str(LOCAL_CCD))
    ln5 = module.parse_ccd_component(ccd_doc.find_block("LN5"), "LN5")
    d20 = module.parse_ccd_component(ccd_doc.find_block("D20"), "D20")
    assert ln5["ideal_coordinate_inchikey"] == "ZYIBCZWVLDODOL-LURJTMIESA-N"
    assert d20["ideal_coordinate_inchikey"] == "XMBSMMCPKFDGEO-ZETCQYMHSA-N"
    assert ln5["ideal_coordinate_stereo_ok"] is True
    assert d20["ideal_coordinate_stereo_ok"] is True
    cit_3i4a = module.cif_citation(gemmi.cif.read(str(LOCAL_CIF_3I4A)).sole_block())
    cit_2jaj = module.cif_citation(gemmi.cif.read(str(LOCAL_CIF_2JAJ)).sole_block())
    assert cit_3i4a["doi"] == "10.1021/bi9007098"
    assert cit_3i4a["pmid"] == "19663506"
    assert cit_2jaj["doi"] == "10.1038/nm1543"
    assert cit_2jaj["pmid"] == "17273169"


def test_source_comparison_rejects_whitelist_expansion(audit):
    assert audit["executive_summary"]["no_whitelist_change_applied"] is True
    assert audit["executive_summary"]["no_ic50_substitution"] is True
    g4 = {item["condition_id"]: item for item in audit["g4_entry_conditions"]}
    assert g4["G4-C1"]["status"] == "FAIL"
    assert g4["G4-C3"]["status"] == "BLOCKED_HARD_MIN_NOT_MET"
    assert g4["G4-C4"]["status"] == "FAIL"
    assert g4["G4-C7"]["status"] == "PASS"
    assert "shortfall 198" in g4["G4-C3"]["evidence"]
    assert "shortfall 200" in g4["G4-C3"]["evidence"]
