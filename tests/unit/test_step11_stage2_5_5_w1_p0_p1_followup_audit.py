import ast
import csv
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py"
EVIDENCE_DIR = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1"
EVIDENCE_JSON = EVIDENCE_DIR / "step11_stage2_5_5_w1_p0_p1_followup_audit.json"
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage2_5_5_w1_p0_p1_followup_audit.md"
TWO_ROW_CSV = EVIDENCE_DIR / "p1_two_row_evidence.csv"
ACCESS_CSV = EVIDENCE_DIR / "p1_additional_access_attempts.csv"
STRATEGY_CSV = EVIDENCE_DIR / "p1_source_strategy.csv"
LEDGER_CSV = EVIDENCE_DIR / "p1_denominator_ledger.csv"
PROPOSAL_MD = EVIDENCE_DIR / "step11_stage2_5_5_w1_contract_change_proposal.md"
STAGE253_TEST = REPO / "tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py"
LOCKED_V1 = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")


def load_module(name="step11_stage2_5_5_w1_audit_mod"):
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


@pytest.fixture(scope="module")
def frozen(module):
    return module.load_frozen_json_sources(REPO)


@pytest.fixture(scope="module")
def stage254_payload(frozen):
    return frozen["stage254"]["payload"]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, tuple)):
        return ";".join(str(item) for item in value)
    return str(value)


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames is not None
        return list(reader.fieldnames), list(reader)


def _json_rows_match_csv(fields: list[str], json_rows: list[dict], csv_rows: list[dict]) -> None:
    assert len(json_rows) == len(csv_rows)
    for json_row, csv_row in zip(json_rows, csv_rows):
        for field in fields:
            assert csv_row[field] == _cell(json_row[field]), field


class TestStaticSafety:
    def test_zero_torch_import_clean(self, audit):
        code = (
            "import importlib.util, sys\n"
            "sys.modules['torch'] = None\n"
            f"spec = importlib.util.spec_from_file_location('stage255_zero_torch', {str(SCRIPT)!r})\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "assert sys.modules['torch'] is None\n"
            "print(mod.SCHEMA_ID)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(REPO),
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == audit["schema_id"]

    def test_script_ast_only_stdlib_no_network_or_ml_imports(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert imported == {
            "__future__",
            "csv",
            "datetime",
            "hashlib",
            "json",
            "pathlib",
            "re",
            "sys",
            "typing",
        }
        forbidden = {
            "torch",
            "tensorflow",
            "numpy",
            "rdkit",
            "requests",
            "urllib",
            "urllib3",
            "http",
            "socket",
            "subprocess",
        }
        assert imported.isdisjoint(forbidden)


class TestEvidenceStructure:
    def test_committed_evidence_contract_and_non_sealing(self, audit):
        raw = EVIDENCE_JSON.read_bytes()
        assert len(raw) < 2 * 1024 * 1024
        assert audit["schema_id"] == "betelgeuze.stage11_stage2_5_5_w1_p0_p1_followup_audit/1.0.0"
        assert audit["kind"] == "stage11_stage2_5_5_w1_p0_p1_followup_audit"
        assert audit["stage"] == "2.5.5"
        assert audit["worker"] == "W1"
        assert audit["audit_status"] == "COMPLETED_NON_SEALING_NO_NEW_ELIGIBLE_SAMPLES"
        assert audit["g4_status"] == "BLOCKED"
        assert audit["g6_status"] == "BLOCKED"
        assert audit["r41_status"] == "BLOCKED"
        assert audit["non_sealing_zero_torch_zero_network"] == {
            "non_sealing": True,
            "zero_torch": True,
            "zero_network": True,
            "stdlib_only": True,
            "locked_v1_exists": False,
        }
        assert audit["claim_flags"] == {
            "new_formal_eval_sample_added": False,
            "contract_whitelist_changed": False,
            "g4_gate_passed": False,
            "g6_gate_passed": False,
            "r41_gate_passed": False,
            "sealed_r5_unlocked": False,
            "dev_rows_promoted": False,
            "existing_selection_recounted_as_new": False,
        }
        assert audit["frozen_invariants"]["locked_v1_exists"] is False

    def test_frozen_invariants_exact(self, audit):
        inv = audit["frozen_invariants"]
        assert inv["official_K"] == 101
        assert inv["official_eval_Ki_numerator"] == 2
        assert inv["official_eval_Ki_denominator"] == 200
        assert inv["official_eval_Ki_shortfall"] == 198
        assert inv["official_eval_Kd_numerator"] == 0
        assert inv["official_eval_Kd_denominator"] == 200
        assert inv["official_eval_Kd_shortfall"] == 200
        assert inv["G4_STATUS"] == "BLOCKED"
        assert inv["G6_STATUS"] == "BLOCKED"
        assert inv["R4_1_STATUS"] == "BLOCKED"
        assert inv["locked_v1_exists"] is False
        assert inv["vault_sealed"] is False
        assert inv["STAGE2_TRAINING_AUTHORIZED"] is False
        assert inv["frozen_contract_whitelist"] == ["BindingDB_direct", "RCSB_PDB"]

    def test_frozen_source_hashes_match_current_repo_and_code(self, module, audit, frozen):
        assert set(frozen) == {"baseline", "chembl", "recovery", "stage253", "stage254"}
        embedded = audit["source_hash_checks"]["frozen_json_sources"]
        assert set(embedded) == set(module.FROZEN_JSON)
        for name, (relative_path, expected_sha) in module.FROZEN_JSON.items():
            path = REPO / relative_path
            assert embedded[name] == {
                "path": relative_path,
                "sha256": expected_sha,
                "bytes": path.stat().st_size,
            }
            assert frozen[name]["sha256"] == _sha256(path) == expected_sha
        checked = module.verify_frozen_file_hashes(REPO)
        assert checked == audit["source_hash_checks"]["frozen_file_hashes"]
        for relative_path, expected_sha in checked.items():
            assert _sha256(REPO / relative_path) == expected_sha
        assert audit["script_sha256"] == _sha256(SCRIPT)
        assert audit["source_hash_checks"]["script_sha256"] == audit["script_sha256"]

    def test_output_files_and_contract_proposal_hashes(self, module, audit):
        outputs = audit["output_files"]
        assert set(outputs) == set(module.OUTPUT_BASENAMES)
        evidence_rel = EVIDENCE_DIR.relative_to(REPO).as_posix()
        for key, meta in outputs.items():
            assert set(meta) == {"path", "sha256"}
            assert meta["path"] == f"{evidence_rel}/{module.OUTPUT_BASENAMES[key]}"
            path = REPO / meta["path"]
            assert path.is_file()
            assert path.stat().st_size < 2 * 1024 * 1024
            if key == "json":
                assert meta["sha256"] is None
            else:
                assert meta["sha256"] == _sha256(path)
        proposal = audit["p1_contract_change_proposal"]
        assert proposal["status"] == "PROPOSAL_ONLY_NOT_APPROVED"
        assert proposal["contract_change_applied"] is False
        assert proposal["whitelist_changed"] is False
        assert proposal["path"] == str(PROPOSAL_MD.relative_to(REPO))
        assert proposal["sha256"] == _sha256(PROPOSAL_MD)
        assert proposal["sha256"] == outputs["contract_proposal_md"]["sha256"]
        assert "PROPOSAL" in PROPOSAL_MD.read_text(encoding="utf-8").upper()

    def test_evidence_and_markdown_state_no_new_samples(self, audit):
        text = EVIDENCE_MD.read_text(encoding="utf-8")
        for token in (
            "G4_STATUS = BLOCKED",
            "K=101",
            "2/200",
            "0/200",
            "410527",
            "410529",
            "DEV_ONLY_NOT_PROMOTED",
            "UNKNOWN",
            "Actual new eligible samples = 0",
        ):
            assert token in text
        assert audit["p1_actual_increment_and_unconfirmed"]["new_eligible_groups_under_frozen_whitelist"] == 0

    def test_access_metadata_consistency_in_json(self, audit):
        access = audit["p1_additional_access"]
        manifest_path = Path(access["attempt_manifest_path"])
        assert manifest_path.is_absolute()
        assert manifest_path.as_posix().endswith(
            "/.betelgeuze/benchmarks/step11_stage2_5_5/w1/sources/access_attempts.tsv"
        )
        checks = audit["source_hash_checks"]
        assert checks["new_access_attempt_manifest"] == {
            "path": access["attempt_manifest_path"],
            "sha256": access["attempt_manifest_sha256"],
        }
        assert checks["new_access_attempt_bodies"] == [
            {
                "artifact_id": row["artifact_id"],
                "path": row["local_cache_path"],
                "sha256": row["body_sha256"],
                "bytes": row["body_bytes"],
            }
            for row in access["attempts"]
        ]


class TestTwoRowEvidence:
    def test_two_row_validation_and_key_relation(self, module, audit):
        rows = audit["p1_two_row_evidence"]["rows"]
        module.validate_two_row_evidence(rows)
        assert {row["row_number"] for row in rows} == {410527, 410529}
        assert module.classify_key_relation(
            "ZYIBCZWVLDODOL-UHFFFAOYSA-N", "ZYIBCZWVLDODOL-LURJTMIESA-N"
        ) == "CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO"
        assert module.classify_key_relation(
            "ZYIBCZWVLDODOL-LURJTMIESA-N", "ZYIBCZWVLDODOL-LURJTMIESA-N"
        ) == "MATCH"
        assert module.classify_key_relation(
            "ZYIBCZWVLDODOL-LURJTMIESA-N", "ZYIBCZWVLDODOL-ZCFIWIBFSA-N"
        ) == "CONFLICT_DISTINCT_STEREO_KEYS"
        with pytest.raises(ValueError):
            module.classify_key_relation("", "ZYIBCZWVLDODOL-LURJTMIESA-N")
        bad = [dict(rows[0]), dict(rows[1])]
        bad[0]["disposition"] = "PROMOTED"
        with pytest.raises(ValueError):
            module.validate_two_row_evidence(bad)

    def test_two_row_identifiers_stereo_and_disposition(self, audit):
        rows = {row["row_number"]: row for row in audit["p1_two_row_evidence"]["rows"]}
        expected = {
            410527: {
                "ki_nm": 145000.0,
                "pdb_id": "3I4A",
                "comp_id": "LN5",
                "pdb_doi": "10.1021/bi9007098",
                "pdb_pmid": "19663506",
                "provided": "ZYIBCZWVLDODOL-UHFFFAOYSA-N",
                "structure": "ZYIBCZWVLDODOL-LURJTMIESA-N",
                "opposite": "ZYIBCZWVLDODOL-ZCFIWIBFSA-N",
                "labels": ["1d", "(8)"],
                "label_status": "UNKNOWN",
                "label_abstract_patent": False,
                "contacts": 39,
            },
            410529: {
                "ki_nm": 13000.0,
                "pdb_id": "2JAJ",
                "comp_id": "D20",
                "pdb_doi": "10.1038/nm1543",
                "pdb_pmid": "17273169",
                "provided": "XMBSMMCPKFDGEO-UHFFFAOYSA-N",
                "structure": "XMBSMMCPKFDGEO-ZETCQYMHSA-N",
                "opposite": "XMBSMMCPKFDGEO-SSDOTTSWSA-N",
                "labels": ["2a", "L-257"],
                "label_status": "MATCH",
                "label_abstract_patent": True,
                "contacts": 40,
            },
        }
        for row_number, exp in expected.items():
            row = rows[row_number]
            assert row["doi"] == "10.3109/14756366.2011.573480"
            assert row["pmid"] == "21740101"
            assert row["assay_type"] == "Ki"
            assert row["unit"] == "nM"
            assert row["relative_relation"] == "="
            assert row["ic50_substitution"] is False
            assert row["ki_nm"] == exp["ki_nm"]
            assert row["ph"] == "7.4000"
            assert row["temperature_c_raw"] == "37.00 C"
            assert row["pdb_id"] == exp["pdb_id"]
            assert row["comp_id"] == exp["comp_id"]
            assert row["pdb_citation_doi"] == exp["pdb_doi"]
            assert row["pdb_citation_pmid"] == exp["pdb_pmid"]
            assert row["provided_inchikey"] == exp["provided"]
            assert row["provided_stereo_status"] == "UNSPECIFIED"
            assert row["raw_cxsmiles_relative_flag"] == "|r|"
            assert row["structure_inchikey"] == exp["structure"]
            assert row["structure_stereo"] == "S"
            assert row["opposite_enantiomer_inchikey"] == exp["opposite"]
            assert row["opposite_enantiomer_experimentally_proven"] is False
            assert row["provided_vs_structure_key_mismatch"] == "CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO"
            assert row["reported_labels"] == exp["labels"]
            assert row["compound_number_label_status"] == exp["label_status"]
            assert row["compound_number_abstract_or_patent_support"] is exp["label_abstract_patent"]
            assert row["compound_number_primary_fulltext_confirmed"] is False
            assert row["experimental_stereochemistry_confirmation"] == "UNCONFIRMED"
            assert row["structure_mapping_source_count"] == 4
            assert set(row["structure_mapping_sources_agreeing"]) == {
                "rdkit_cxsmiles",
                "ccd_ideal",
                "pdb_3d_coordinates",
                "pubchem_cid",
            }
            assert row["pdb_3d_ligand_copy_count"] == 2
            assert row["mapped_contact_residues_5a"] == exp["contacts"]
            assert row["mapping_status"] == "MATCH_S_STRUCTURE_BUT_SOURCE_INVARIANT_CONFLICT"
            assert row["disposition"] == "DEV_ONLY_NOT_PROMOTED"
            assert row["g4_eligible"] is False
            assert row["formal_eval_increment_ki"] == 0
            assert row["formal_eval_increment_kd"] == 0

    def test_two_row_provenance_and_summary_counts(self, audit):
        evidence = audit["p1_two_row_evidence"]
        rows = {row["row_number"]: row for row in evidence["rows"]}
        assert rows[410527]["raw_tsv_line_number"] == 410528
        assert rows[410527]["raw_tsv_row_sha256"] == (
            "669b1ec63b22832ebb4744dc40205dd100ce969ddd7cc9161b40dffb3418dc23"
        )
        assert rows[410529]["raw_tsv_line_number"] == 410530
        assert rows[410529]["raw_tsv_row_sha256"] == (
            "a46d15a535abdebd757d0ea7d1ea43270e7ce1e12839a71b1bffd05766b79e2b"
        )
        assert rows[410527]["compound_number_evidence"].count("2009") == 1
        assert rows[410527]["compound_number_evidence"].count("2012") == 2
        assert "2009" not in rows[410529]["compound_number_evidence"]
        summary = evidence["summary"]
        assert summary["total_rows"] == 2
        assert summary["ki_rows"] == 2
        assert summary["kd_rows"] == 0
        assert summary["ic50_rows"] == 0
        assert summary["provided_vs_structure_key_conflict_rows"] == 2
        assert summary["experimental_stereochemistry_confirmed_rows"] == 0
        assert summary["experimental_stereochemistry_unconfirmed_rows"] == 2
        assert summary["opposite_enantiomer_experimentally_proven_rows"] == 0
        assert summary["compound_number_label_match_rows"] == 1
        assert summary["compound_number_label_unknown_rows"] == 1
        assert summary["compound_number_primary_fulltext_confirmed_rows"] == 0
        assert summary["dev_only_rows"] == 2
        assert summary["g4_eligible_rows"] == 0
        assert summary["formal_eval_increment_ki"] == 0
        assert summary["formal_eval_increment_kd"] == 0
        assert summary["unconfirmed_quantity_summary"] == {
            "label_unknown_rows": 1,
            "experimental_stereochemistry_unconfirmed_rows": 2,
            "primary_2012_fulltext_unavailable_rows": 2,
            "opposite_enantiomer_is_not_proven": True,
            "new_formal_eval_samples_confirmed": 0,
        }
        assert "not evidence for the opposite R enantiomer" in evidence["key_rule_note"]

    def test_two_row_csv_matches_json(self, module, audit):
        fields, csv_rows = _read_csv(TWO_ROW_CSV)
        assert fields == module._two_row_csv_fields()
        json_rows = sorted(audit["p1_two_row_evidence"]["rows"], key=lambda row: row["row_number"])
        _json_rows_match_csv(fields, json_rows, csv_rows)


class TestSourceStrategyAndDenominators:
    def test_source_strategy_rebuilds_exact_and_denominators(self, module, audit, stage254_payload):
        rebuilt = module.build_source_strategy(stage254_payload["alternative_source_comparison"])
        assert rebuilt == audit["p1_source_strategy"]
        strategy = audit["p1_source_strategy"]
        summary = strategy["summary"]
        sources = strategy["sources"]
        assert len(sources) == 12
        assert [source["priority_rank"] for source in sources] == list(range(1, 13))
        assert {source["source_id"] for source in sources} == set(module.EXPECTED_SOURCE_IDS)
        assert summary["ranked_order_for_actual_new_samples"] == [
            source["source_id"] for source in sources
        ]
        assert summary["total_sources_compared"] == 12
        assert summary["frozen_whitelist_allowed_sources"] == ["BindingDB_direct", "RCSB_PDB"]
        assert summary["sources_with_confirmed_new_formal_eval_samples"] == []
        assert summary["sources_with_confirmed_dev_only_candidates"] == ["BindingDB_direct"]
        assert summary["total_confirmed_new_formal_Ki"] == 0
        assert summary["total_confirmed_new_formal_Kd"] == 0
        assert summary["total_confirmed_dev_only_Ki"] == 2
        assert summary["total_confirmed_dev_only_Kd"] == 0
        assert summary["confirmed_new_eligible_samples_total"] == 0
        assert summary["existing_selection_recounted_as_new"] is False
        for source in sources:
            assert source["confirmed_new_formal_Ki"] == 0
            assert source["confirmed_new_formal_Kd"] == 0
            assert source["confirmed_new_eligible_samples_total"] == 0
            assert source["new_eligible_samples_total_is_zero"] is True
            assert source["existing_selection_recounted_as_new"] is False
            for key in (
                "route_class",
                "license_or_terms",
                "cost_effort",
                "commercial_use",
                "contract_whitelist_status_stage254",
                "affinity_evidence_status_stage254",
                "observed_denominator_stage254",
                "quantitative_kd_ki_route",
                "original_to_3d_correspondence",
                "dedup_exposure_independent_split_requirement",
                "route_basis",
                "decision",
                "next_action",
            ):
                assert source[key], (source["source_id"], key)
        by_id = {source["source_id"]: source for source in sources}
        assert by_id["BindingDB_direct"]["confirmed_dev_only_Ki"] == 2
        assert by_id["BindingDB_direct"]["decision"].startswith("KEEP_FROZEN_SNAPSHOT")
        assert by_id["ChEMBL_37"]["decision"] == "DO_NOT_ADOPT_UNDER_FROZEN_CONTRACT"
        assert "CC BY-SA" in by_id["ChEMBL_37"]["license_or_terms"]
        assert by_id["RCSB_PDB"]["decision"] == "KEEP_AS_3D_EVIDENCE_ONLY"
        assert by_id["LIT-PCBA"]["decision"] == "KEEP_AS_LEAKAGE_REFERENCE_ONLY"
        for source_id in (
            "Guide_to_Pharmacology_GtoPdb",
            "PDBbind",
            "HiQBind",
            "DrugBank",
            "BioLiP",
        ):
            assert "OWNER_DECISION_ONLY" in by_id[source_id]["decision"] or (
                "OWNER_DECISION_REQUIRED" in by_id[source_id]["decision"]
            )
            assert by_id[source_id]["confirmed_new_eligible_samples_total"] == 0
        assert by_id["PubChem"]["decision"] == "AUXILIARY_METADATA_ONLY_NO_WHITELIST_CHANGE"
        assert by_id["PDSP"]["decision"] == "REJECT_OR_KEEP_UNVERIFIED_NO_RETRY"
        assert by_id["Binding_MOAD"]["decision"] == "REJECT_OR_KEEP_UNVERIFIED_NO_RETRY"

    def test_source_strategy_csv_matches_json(self, audit):
        fields, csv_rows = _read_csv(STRATEGY_CSV)
        assert len(csv_rows) == 12
        assert len(fields) == 22
        _json_rows_match_csv(fields, audit["p1_source_strategy"]["sources"], csv_rows)

    def test_denominator_ledger_csv_matches_json_and_unique(self, audit):
        fields, csv_rows = _read_csv(LEDGER_CSV)
        assert fields == ["section", "metric", "numerator", "denominator", "value", "drop_reason", "notes"]
        ledger = audit["p1_denominator_ledger"]
        assert len(ledger) == 52
        _json_rows_match_csv(fields, ledger, csv_rows)
        keys = {(row["section"], row["metric"]) for row in ledger}
        assert len(keys) == len(ledger)

    def test_denominator_ledger_rebuilds_exact(self, module, audit, frozen):
        rebuilt = module.build_denominator_ledger(
            frozen=frozen,
            access=audit["p1_additional_access"],
            two_row_summary=audit["p1_two_row_evidence"]["summary"],
        )
        assert rebuilt == audit["p1_denominator_ledger"]

    def test_official_eval_denominators_and_actual_increment(self, module, audit):
        ledger = {(row["section"], row["metric"]): row for row in audit["p1_denominator_ledger"]}
        expected_official = {
            "baseline_official_Ki": (2, 200, 2, "shortfall_198_of_200"),
            "baseline_official_Kd": (0, 200, 0, "shortfall_200_of_200"),
            "new_formal_eval_increment_Ki": (0, "", 0, "none_eligible"),
            "new_formal_eval_increment_Kd": (0, "", 0, "none_eligible"),
            "total_formal_eval_Ki_after_audit": (2, 200, 2, "shortfall_198_of_200"),
            "total_formal_eval_Kd_after_audit": (0, 200, 0, "shortfall_200_of_200"),
        }
        for metric, (num, den, value, drop) in expected_official.items():
            row = ledger[("official_eval", metric)]
            assert (row["numerator"], row["denominator"], row["value"], row["drop_reason"]) == (
                num,
                den,
                value,
                drop,
            )
        increment = audit["p1_actual_increment_and_unconfirmed"]
        assert increment["official_eval_baseline"] == {
            "Ki": {"numerator": 2, "denominator": 200, "shortfall": 198},
            "Kd": {"numerator": 0, "denominator": 200, "shortfall": 200},
        }
        assert increment["formal_eval_increment_this_run"] == {"Ki": 0, "Kd": 0}
        assert increment["formal_eval_total_after_this_run"] == increment["official_eval_baseline"]
        assert increment["new_eligible_groups_under_frozen_whitelist"] == 0
        assert increment["new_eligible_samples_from_source_strategy"] == 0
        assert increment["existing_selection_recounted_as_new"] is False
        assert increment["hypothetical_best_case_not_claimed"]["if_both_dev_rows_later_promoted"] == {
            "additional_Ki": 2,
            "Ki_numerator": 4,
            "Ki_shortfall_remaining": 196,
            "Kd_shortfall_remaining": 200,
        }
        assert increment["unconfirmed_quantities"] == {
            "row_label_unknown_count": 1,
            "experimental_stereochemistry_unconfirmed_rows": 2,
            "primary_2012_fulltext_confirmed_rows": 0,
            "primary_2012_fulltext_unavailable_rows": 2,
            "opposite_enantiomer_experimentally_proven": False,
            "new_out_of_whitelist_samples_acquired": 0,
            "outside_source_possible_counts": "UNKNOWN_NOT_ACQUIRED",
            "additional_access_full_text_obtained_count": 0,
            "repeated_previous_failed_urls": False,
        }
        expected_increment = module.build_actual_increment_and_unconfirmed(
            two_row_summary=audit["p1_two_row_evidence"]["summary"],
            source_summary=audit["p1_source_strategy"]["summary"],
            access_summary=audit["p1_additional_access"]["summary"],
        )
        assert expected_increment == increment

    def test_denominator_ledger_cross_checks_frozen_sources(self, audit, frozen):
        ledger = {(row["section"], row["metric"]): row for row in audit["p1_denominator_ledger"]}
        base = frozen["baseline"]["payload"]
        chembl = frozen["chembl"]["payload"]
        recovery = frozen["recovery"]["payload"]
        bdb = recovery["bindingdb_recovered_audit"]
        chembl_funnel = recovery["chembl_funnel"]
        strict_1 = chembl["strict_3d_ligand_target_audit"]

        assert ledger[("bindingdb_recovery_funnel", "direct_rows_input")]["value"] == (
            base["raw_archive_independent_rescan"]["direct_counts"]["direct_rows"]
        )
        mapping = {
            "tier_a_numeric_rdkit_valid_rows": bdb["tier_a_numeric_rdkit_valid_rows"],
            "strict_synth_records": bdb["strict_synth_records"],
            "strict_valid_records": bdb["strict_valid_records"],
            "strict_valid_rows": bdb["strict_valid_rows"],
            "dedup_kept_groups": bdb["dedup_kept_groups"],
            "clean_groups": bdb["clean_group_count"],
            "new_clean_groups_new_rows": len(bdb["clean_groups_new"]),
        }
        for metric, value in mapping.items():
            assert ledger[("bindingdb_recovery_funnel", metric)]["value"] == value
        assert ledger[("bindingdb_recovery_funnel", "new_formal_eval_eligible_groups")]["value"] == 0
        assert (
            ledger[("bindingdb_recovery_funnel", "existing_clean_groups_recounted_as_new")]["value"]
            == 0
        )
        assert len(bdb["clean_groups_in_baseline"]) == 4
        assert bdb["clean_group_count"] == 6
        for reason, count in bdb["strict_invalid_reason_occurrences"].items():
            assert ledger[("strict_invalid_reasons", reason)]["value"] == count
        assert sum(bdb["strict_invalid_reason_occurrences"].values()) == 109
        for flag, count in bdb["leakage_flag_counts"].items():
            assert ledger[("leakage_flags_nonexclusive", flag)]["value"] == count

        for metric, value in {
            "raw_activities": chembl_funnel["raw_activities"],
            "raw_assays": chembl_funnel["raw_assays"],
            "strict_kd_numeric_records": chembl_funnel["accepted_strict_kd_nm_equality"],
            "strict_3d_valid_records": chembl_funnel["strict_3d_valid_records"],
            "dedup_kept_groups": chembl_funnel["dedup_kept_groups"],
            "leakage_clean_groups": chembl_funnel["leakage_clean_group_count"],
            "license_eligible_new_groups": chembl_funnel["license_eligible_new_groups"],
        }.items():
            assert ledger[("chembl_rejected_diagnostic", metric)]["value"] == value
        assert chembl_funnel["raw_activities"] == 2064
        assert chembl_funnel["raw_assays"] == 48
        assert chembl_funnel["accepted_strict_kd_nm_equality"] == 406
        assert chembl_funnel["strict_3d_valid_records"] == 37
        assert chembl_funnel["dedup_kept_groups"] == 15
        assert chembl_funnel["leakage_clean_group_count"] == 0
        assert chembl_funnel["license_eligible_new_groups"] == 0
        assert (
            ledger[("chembl_strict_funnel_diagnostic", "all_activity_reason_occurrences_no_target_sequence_match")][
                "value"
            ]
            == strict_1["all_hit_reason_counts"]["no_target_sequence_match_in_cif"]
            == 918
        )
        assert (
            ledger[("chembl_strict_funnel_diagnostic", "valid_record_reason_occurrences_no_target_sequence_match")][
                "value"
            ]
            == strict_1["record_reason_counts"]["no_target_sequence_match_in_cif"]
            == 907
        )
        assert ledger[("p1_two_row_evidence", "total_rows")]["value"] == 2
        assert ledger[("p1_two_row_evidence", "g4_eligible_rows")]["value"] == 0
        assert ledger[("p1_two_row_evidence", "provided_key_unspecified_rows")]["value"] == 2
        assert ledger[("p1_two_row_evidence", "structure_s_confirmed_rows")]["value"] == 2
        assert ledger[("p1_two_row_evidence", "label_match_rows")]["value"] == 1
        assert ledger[("p1_two_row_evidence", "label_unknown_rows")]["value"] == 1
        assert ledger[("p1_two_row_evidence", "experimental_stereochemistry_unconfirmed_rows")]["value"] == 2
        assert ledger[("p1_two_row_evidence", "dev_only_not_promoted_rows")]["value"] == 2
        assert ledger[("additional_access", "stage254_existing_access_log_entries")]["value"] == 38
        assert ledger[("additional_access", "new_access_attempts")]["value"] == 3
        assert ledger[("additional_access", "new_access_full_text_obtained")]["value"] == 0
        assert ledger[("additional_access", "new_access_full_text_obtained")]["denominator"] == 3
        assert ledger[("additional_access", "repeated_previously_failed_urls")]["value"] == 0
        assert ledger[("p0_path_regression", "frozen_stage253_absolute_paths_preserved")]["value"] == 1


class TestAdditionalAccessAndP0Provenance:
    def test_additional_access_evidence_and_csv(self, module, audit):
        access = audit["p1_additional_access"]
        attempts = access["attempts"]
        assert len(attempts) == 3
        assert {row["artifact_id"] for row in attempts} == module.EXPECTED_NEW_ACCESS_NAMES
        assert access["stage254_access_log_existing_entries"] == 38
        assert access["existing_failed_urls_retried"] is False
        assert access["repeated_urls"] == []
        for row in attempts:
            assert row["http_status"] == 403
            assert row["full_text_obtained"] is False
            assert row["repeated_previous_failed_url"] is False
            assert "Cloudflare" in row["observed_content"]
            assert row["url"].startswith("https://www.tandfonline.com/doi/")
            assert "10.3109/14756366.2011.573480" in row["url"]
            assert row["body_bytes"] > 0
            assert len(row["body_sha256"]) == 64
            assert row["checked_at_utc_date"] == "2026-12-28"
        assert access["summary"] == {
            "attempted_count": 3,
            "http_status_counts": {"403": 3},
            "full_text_obtained_count": 0,
            "full_text_obtained_artifact_ids": [],
            "supplement_obtained": False,
            "author_manuscript_obtained": False,
            "new_urls_overlap_stage254_log": [],
            "new_routes_not_exact_prior_failures": True,
            "label_unknown_preserved_for_410527": True,
            "additional_label_evidence_for_410527": None,
            "conclusion": (
                "Three new publisher routes attempted once each; all HTTP 403 Cloudflare challenge "
                "HTML. No full text, supplement, or author manuscript obtained. Existing failed URLs "
                "were not retried. 410527 label 1d/(8) remains UNKNOWN."
            ),
        }
        fields, csv_rows = _read_csv(ACCESS_CSV)
        assert fields == list(attempts[0].keys())
        _json_rows_match_csv(fields, attempts, csv_rows)

    def test_local_cache_access_attempts_match_evidence_or_skip(self, module, audit, stage254_payload):
        sources_dir = Path(audit["p1_additional_access"]["attempt_manifest_path"]).parent
        if not sources_dir.is_dir():
            pytest.skip("local Stage 2.5.5 source cache is unavailable in this environment")
        manifest = Path(audit["p1_additional_access"]["attempt_manifest_path"])
        assert manifest.is_file()
        assert _sha256(manifest) == audit["p1_additional_access"]["attempt_manifest_sha256"]
        manifest_rows = [line.split("\t") for line in manifest.read_text(encoding="utf-8").splitlines() if line]
        assert len(manifest_rows) == 3
        for name, status, _url, size in manifest_rows:
            expected = next(
                row for row in audit["p1_additional_access"]["attempts"] if row["artifact_id"] == name
            )
            assert int(status) == expected["http_status"]
            body = sources_dir / f"{name}.body"
            assert body.is_file()
            assert body.stat().st_size == int(size) == expected["body_bytes"]
            assert _sha256(body) == expected["body_sha256"]
            err = sources_dir / f"{name}.curl_err"
            if err.is_file():
                assert _sha256(err) == expected["curl_err_sha256"]
        rebuilt = module.load_additional_access_attempts(
            sources_dir=sources_dir,
            stage254_access_log=stage254_payload["source_access_log"],
        )
        assert rebuilt["attempt_manifest_path"] == audit["p1_additional_access"]["attempt_manifest_path"]
        assert rebuilt["attempt_manifest_sha256"] == audit["p1_additional_access"]["attempt_manifest_sha256"]
        assert rebuilt["stage254_access_log_existing_entries"] == 38
        assert rebuilt["existing_failed_urls_retried"] is False
        assert rebuilt["summary"] == audit["p1_additional_access"]["summary"]
        for got, expected in zip(rebuilt["attempts"], audit["p1_additional_access"]["attempts"]):
            for key, value in got.items():
                if key == "checked_at_utc_date":
                    continue
                assert value == expected[key], key

    def test_p0_path_portability_evidence_matches_repo(self, module, audit, frozen):
        p0 = audit["p0_path_portability_regression"]
        assert p0["p0_commit"] == "ee449428fbcf4f75d89bf061da1951b8974c50d2"
        assert p0["task_start_head"] == "0b0e940c7c09f5017cce0f776f2afa90296a1995"
        assert p0["branch"] == "codex/step11-s25-w1-g4"
        assert p0["modified_file"] == "tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py"
        assert _sha256(STAGE253_TEST) == p0["modified_file_sha256"]
        assert p0["modified_file_sha256"] == module.FROZEN_FILE_HASHES[p0["modified_file"]]
        assert p0["frozen_stage253_evidence_sha256"] == module.FROZEN_JSON["stage253"][1]
        assert frozen["stage253"]["sha256"] == p0["frozen_stage253_evidence_sha256"]
        assert p0["frozen_historical_absolute_path_count"] == 55
        assert p0["frozen_historical_absolute_paths_preserved"] is True
        assert p0["original_checkout_after_fix"]["result"] == "17 passed"
        assert p0["relocated_checkout_after_fix"]["result"] == "17 passed"
        source = STAGE253_TEST.read_text(encoding="utf-8")
        tree = ast.parse(source)
        test_names = [
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
        ]
        assert p0["test_function_count"] == 17
        assert len(p0["test_function_names"]) == 17
        assert set(p0["test_function_names"]) == set(test_names)
        for name in p0["helper_functions_added"]:
            assert f"def {name}(" in source
        for name in p0["regression_tests_added"]:
            assert name in test_names
