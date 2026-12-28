#!/usr/bin/env python3
"""Tests for Stage 2.5.7 W1 task 5 G4 acquisition feasibility audit."""

from __future__ import annotations

import ast
import copy
import csv
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = (
    REPO_ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "step11_stage2_5_7_w1_g4_acquisition_feasibility_audit.py"
)
EVIDENCE_DIR = (
    REPO_ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage2_5_7"
    / "w1"
)
JSON_PATH = EVIDENCE_DIR / "step11_stage2_5_7_w1_g4_acquisition_feasibility_audit.json"
MD_PATH = EVIDENCE_DIR / "step11_stage2_5_7_w1_g4_acquisition_feasibility_audit.md"
CSV_PATHS = {
    "funnel": EVIDENCE_DIR / "g4_acquisition_chembl_funnel_reconciliation.csv",
    "group_ledger": EVIDENCE_DIR / "g4_acquisition_chembl_final15_group_ledger.csv",
    "condition_matrix": EVIDENCE_DIR / "g4_acquisition_chembl_final15_condition_matrix.csv",
    "conflict_groups": EVIDENCE_DIR / "g4_acquisition_chembl_conflict_groups.csv",
    "routes": EVIDENCE_DIR / "g4_acquisition_route_decision_table.csv",
    "scenarios": EVIDENCE_DIR / "g4_acquisition_scenario_table.csv",
}


def _load_module():
    spec = importlib.util.spec_from_file_location("stage257_task5_audit", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def audit():
    return _load_module()


@pytest.fixture(scope="module")
def data(audit):
    return audit.load_verified_inputs()


@pytest.fixture(scope="module")
def report():
    return json.loads(JSON_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ledger(audit, data):
    return audit.build_group_ledgers(data)


@pytest.fixture
def isolated_home(audit, monkeypatch, tmp_path):
    """Prevent tests from depending on any host-local sealed vault/cache."""
    monkeypatch.setattr(audit.Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


class TestStaticSafety:
    def test_schema_and_evidence_locations(self, audit):
        assert audit.SCHEMA_ID == (
            "betelgeuze.stage11_stage2_5_7_w1_g4_acquisition_feasibility_audit/1.0.0"
        )
        assert audit.STAGE == "2.5.7"
        assert audit.JSON_PATH == JSON_PATH
        assert audit.MD_PATH == MD_PATH
        assert audit.MAX_JSON_BYTES == 2 * 1024 * 1024

    def test_module_imports_cleanly_when_torch_is_blocked(self):
        code = (
            "import importlib.util, sys\n"
            "sys.modules['torch'] = None\n"
            f"spec = importlib.util.spec_from_file_location('audit', {str(SCRIPT_PATH)!r})\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "assert sys.modules['torch'] is None\n"
            "print(mod.SCHEMA_ID)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            check=True,
            capture_output=True,
            text=True,
        )
        assert proc.stdout.strip() == (
            "betelgeuze.stage11_stage2_5_7_w1_g4_acquisition_feasibility_audit/1.0.0"
        )

    def test_imports_are_exact_stdlib_whitelist(self):
        tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"))
        roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                roots.add((node.module or "").split(".")[0])
        assert roots == {
            "__future__",
            "collections",
            "csv",
            "datetime",
            "hashlib",
            "json",
            "math",
            "pathlib",
            "typing",
        }

    def test_no_dynamic_import_or_network_modules(self):
        tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"))
        forbidden_calls = {"__import__", "eval", "exec"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in forbidden_calls
            if isinstance(node, ast.Import):
                assert not {"requests", "urllib", "socket", "http", "torch"} & {
                    a.name.split(".")[0] for a in node.names
                }


class TestInputVerification:
    def test_all_pinned_inputs_verify(self, audit):
        provenance = audit.verify_input_evidence()
        assert len(provenance) == 19
        assert all(item["verified"] is True for item in provenance.values())
        assert provenance["stage25_baseline_json"]["sha256"] == (
            "8e2923cee8e202514e5e1cbf03ce2b197b0ea76d201d6955932044f9c5c7f58e"
        )
        assert provenance["stage25_1_chembl_json"]["sha256"] == (
            "35fc008929bdca908f73ed8df47821de11e1ebe2c2d58c1f234ce6acfb85a91b"
        )
        assert provenance["stage11_g4_g6_contract_json"]["bytes"] == 5354

    def test_sha_tamper_fails_closed(self, audit):
        spec = copy.deepcopy(audit.INPUT_EVIDENCE)
        key = "stage25_baseline_json"
        spec[key]["sha256"] = "0" * 64
        with pytest.raises(audit.AuditError, match="SHA-256 mismatch"):
            audit.verify_input_evidence(spec)

    def test_byte_length_tamper_fails_closed(self, audit):
        spec = copy.deepcopy(audit.INPUT_EVIDENCE)
        key = "stage25_baseline_json"
        spec[key]["bytes"] = int(spec[key]["bytes"]) + 1
        with pytest.raises(audit.AuditError, match="byte mismatch"):
            audit.verify_input_evidence(spec)

    def test_missing_input_fails_closed(self, audit, tmp_path):
        with pytest.raises(audit.AuditError, match="missing frozen input"):
            audit.verify_input_evidence(repo_root=tmp_path)


class TestChEMBLFunnelReconciliation:
    def test_funnel_rows_and_identities(self, audit, data):
        rows, reconciliation = audit.reconcile_chembl_funnel(data)
        assert len(rows) == 16
        identities = reconciliation["identities"]
        assert identities["all_checks_passed"] is True
        assert identities["screening_2064_equals_406_plus_1658"] is True
        assert identities["accepted_406_equals_37_plus_369"] is True
        assert identities["excluded_1658_equals_660_plus_907_plus_84_plus_4_plus_3"] is True
        assert identities["groups_18_equal_kept_15_plus_conflict_3"] is True
        assert identities["kept_15_all_flagged_leakage_0_clean"] is True
        assert identities["license_eligible_0"] is True
        reasons = reconciliation["strict_3d_invalid_reason_occurrences"]
        assert reasons["no_ligand_pdb_mapping"] == 246
        assert reasons["no_target_sequence_match_in_cif"] == 907
        assert reasons["ligand_element_composition_mismatch"] == 10
        assert reasons["no_ligand_contacting_chain_sequence_match"] == 4
        lit = identities["chEMBL_lit_pcba_scan_resolution"]
        assert lit["completed"] is True
        assert lit["scanned_ligands"] == 1565523
        assert lit["exact_hits"] == 0
        assert lit["tanimoto_ge_0.85_hits"] == 0

    def test_funnel_tamper_fails_closed(self, audit, data):
        bad = copy.deepcopy(data)
        row = bad["csv"]["stage25_1_screening_2064_csv"][0]
        row["passes_strict_filter"] = (
            "false" if row["passes_strict_filter"] == "true" else "true"
        )
        with pytest.raises(audit.AuditError):
            audit.reconcile_chembl_funnel(bad)

    def test_missing_strict_valid_record_fails_closed(self, audit, data):
        bad = copy.deepcopy(data)
        bad["csv"]["stage25_1_strict_valid_records_csv"].pop()
        with pytest.raises(audit.AuditError):
            audit.reconcile_chembl_funnel(bad)


class TestGroupLedger:
    def test_group_and_conflict_ledgers(self, audit, ledger):
        groups = ledger["group_ledger"]
        conflicts = ledger["conflict_rows"]
        assert len(groups) == 15
        assert len(conflicts) == 3
        assert sum(int(g["n_records"]) for g in groups) == 31
        assert sum(int(c["n_records"]) for c in conflicts) == 6
        assert len(ledger["condition_rows"]) == 225
        assert all(int(g["condition_rows_count"]) == 15 for g in groups)
        assert all(g["assay_type"] == "Kd" for g in groups)
        assert all(g["license_eligible"] is False for g in groups)
        assert all(g["contract_tier_a_eligible"] is False for g in groups)
        assert all(g["leakage_clean_current"] is False for g in groups)
        assert all(g["actual_counted_gain_Kd"] == 0 for g in groups)
        assert all(g["actual_counted_gain_Ki"] == 0 for g in groups)
        for group in groups:
            blockers = group["current_contract_blockers"]
            assert any(b.startswith("license:") for b in blockers)
            assert "leakage:binding_site_sequence_identity_ge_0.40" in blockers
        assert all(c["conflict_reason"] == "log10_nM_std_gt_0.5" for c in conflicts)
        exposure = ledger["exposure_summary"]
        assert exposure["groups_total"] == 15
        assert exposure["groups_with_binding_site_flag"] == 15
        assert exposure["groups_with_ligand_overlap_flag"] == 1
        assert exposure["groups_with_pdb_exposure_overlap"] == 2
        assert exposure["groups_license_eligible"] == 0
        assert exposure["groups_leakage_clean"] == 0
        assert exposure["groups_contract_tier_a_eligible"] == 0
        assert all(
            s["hypothetical_unblocked_valid_record_count"] == 0
            and s["is_counted_in_official_gate"] is False
            for s in ledger["condition_sensitivity"]
            if s["sensitivity_id"] in {
                "SENS-00_current_contract",
                "SENS-01_license_change_only",
                "SENS-02_binding_site_change_only",
                "SENS-05_all_leakage_without_license",
            }
        )
        by_id = {s["sensitivity_id"]: s for s in ledger["condition_sensitivity"]}
        assert by_id["SENS-03_license_plus_binding_site_change"][
            "hypothetical_unblocked_valid_record_count"
        ] == 28
        assert by_id["SENS-04_all_listed_leakage_rules_plus_license"][
            "hypothetical_unblocked_group_count"
        ] == 15

    def test_synthetic_training_exposure_injection_is_detected(self, audit, data):
        json_groups = data["json"]["stage25_1_chembl_json"][
            "leakage_audit_for_chembl_groups"
        ]["groups"]
        exposed_group = next(
            g for g in json_groups if any(g["exposure_observations"].values())
        )
        bad = copy.deepcopy(data)
        target = next(
            g
            for g in bad["json"]["stage25_1_chembl_json"][
                "leakage_audit_for_chembl_groups"
            ]["groups"]
            if g["group_id"] == exposed_group["group_id"]
        )
        target["exposure_observations"]["training_overlap_pdbs"] = ["SYNTH-TRAIN"]
        mutated = audit.build_group_ledgers(bad)
        row = next(
            r
            for r in mutated["group_ledger"]
            if r["group_id"] == exposed_group["group_id"]
        )
        assert "exposure:pdb_training_overlap" in row["current_contract_blockers"]
        assert mutated["exposure_summary"]["groups_with_pdb_exposure_overlap"] == 2

    def test_synthetic_exposure_on_clean_group_fails_closed(self, audit, data):
        json_groups = data["json"]["stage25_1_chembl_json"][
            "leakage_audit_for_chembl_groups"
        ]["groups"]
        clean_exposure_group = next(
            g for g in json_groups if not any(g["exposure_observations"].values())
        )
        bad = copy.deepcopy(data)
        target = next(
            g
            for g in bad["json"]["stage25_1_chembl_json"][
                "leakage_audit_for_chembl_groups"
            ]["groups"]
            if g["group_id"] == clean_exposure_group["group_id"]
        )
        target["exposure_observations"]["training_overlap_pdbs"] = ["SYNTH-TRAIN"]
        with pytest.raises(audit.AuditError, match="unblocked count 12"):
            audit.build_group_ledgers(bad)

    def test_binding_site_flag_removal_fails_closed(self, audit, data):
        bad = copy.deepcopy(data)
        group = bad["json"]["stage25_1_chembl_json"][
            "leakage_audit_for_chembl_groups"
        ]["groups"][0]
        group["leakage_flags"].remove("binding_site_sequence_identity_ge_0.40")
        with pytest.raises(
            audit.AuditError, match="binding-site flag/hit-count inconsistency"
        ):
            audit.build_group_ledgers(bad)

    def test_duplicate_final15_ligand_fails_closed(self, audit, data):
        bad = copy.deepcopy(data)
        groups = bad["json"]["stage25_1_chembl_json"][
            "leakage_audit_for_chembl_groups"
        ]["groups"]
        groups[1]["ligand_inchikey"] = groups[0]["ligand_inchikey"]
        with pytest.raises(audit.AuditError, match="duplicate ligand InChIKey"):
            audit.build_group_ledgers(bad)


class TestRouteAndScenarioTables:
    def test_route_decisions_and_no_hidden_gain(self, audit, data):
        routes, summary = audit.build_route_decision_table(data)
        assert len(routes) == 21
        assert len({r["route_id"] for r in routes}) == 21
        assert summary["total_routes"] == 21
        assert summary["public_source_routes_from_stage25_6"] == 13
        assert summary["task5_current_contract_new_data_routes"] == 4
        assert summary["contract_change_required_routes_including_public_sources"] == 16
        assert summary["actual_verified_new_formal_Ki"] == 0
        assert summary["actual_verified_new_formal_Kd"] == 0
        assert summary["unexamined_existing_data_rows_remaining"] == 0
        assert summary["current_contract_route_ids_requiring_new_data_or_access"] == [
            "PUB-01",
            "CC-01",
            "CC-02",
            "CC-03",
        ]
        assert summary["contract_change_only_route_ids"] == [
            "PUB-03",
            "PUB-04",
            "PUB-05",
            "PUB-06",
            "PUB-07",
            "PUB-08",
            "PUB-09",
            "PUB-10",
            "PUB-11",
            "PUB-12",
            "PUB-13",
            "CR-01",
            "CR-02",
            "CR-03",
            "CR-04",
            "CR-05",
        ]
        assert all(r["actual_verified_new_formal_Ki"] == 0 for r in routes)
        assert all(r["actual_verified_new_formal_Kd"] == 0 for r in routes)
        assert all(
            r["requires_contract_or_protocol_change"] is True
            for r in routes
            if r["route_id"] in set(summary["contract_change_only_route_ids"])
        )
        assert all(
            "actual" not in (r.get("decision") or "").lower() or "0" in (r.get("decision") or "")
            for r in routes
        )

    def test_scenarios_keep_s0_only_counted(self, audit, data, ledger):
        scenarios = audit.build_scenarios(data, ledger)
        assert len(scenarios) == 10
        by_id = {s["scenario_id"]: s for s in scenarios}
        s0 = by_id["S0_actual_verified_2026_12_28"]
        assert s0["counted_in_official_gate"] == "true"
        assert s0["added_formal_Ki"] == 0
        assert s0["added_formal_Kd"] == 0
        assert s0["official_Ki_result_of_200"] == 2
        assert s0["official_Kd_result_of_200"] == 0
        for scenario in scenarios[1:]:
            assert scenario["counted_in_official_gate"] == "false"
            assert scenario["added_formal_Ki"] == 0
            assert scenario["added_formal_Kd"] == 0
        s1 = by_id["S1_hypothetical_promote_two_dev_only_rows"]
        assert s1["hypothetical_unblocked_group_count"] == 2
        assert "DEV_ONLY" in s1["not_counted_reason"]
        s3 = by_id["S3_hypothetical_reacquire_chembl_excluded_1658_under_contract_change"]
        assert s3["hypothetical_unblocked_group_count"] == "not_applicable"
        s4 = by_id[
            "S4_hypothetical_license_gtopdb_pdbbindplus_or_noncommercial_sources"
        ]
        assert s4["hypothetical_unblocked_group_count"] == "unknown_no_data_acquired"

    def test_route_table_tamper_fails_closed(self, audit, data):
        bad = copy.deepcopy(data)
        bad["csv"]["stage25_6_public_source_csv"].pop()
        with pytest.raises(audit.AuditError):
            audit.build_route_decision_table(bad)

    def test_hypothetical_s1_marked_counted_fails_closed(self, audit, data, ledger):
        bad = copy.deepcopy(data)
        s1 = next(
            row
            for row in bad["csv"]["stage25_6_scenarios_csv"]
            if row["scenario_id"].startswith("S1_")
        )
        s1["is_counted_in_official_gate"] = "TRUE"
        with pytest.raises(audit.AuditError, match="S1 marked counted"):
            audit.build_scenarios(bad, ledger)

    def test_license_whitelist_tamper_fails_closed(self, audit, data):
        bad = copy.deepcopy(data)
        contract = bad["json"]["stage11_g4_g6_contract_json"]
        contract["license_whitelist"]["allowed"]["ChEMBL"] = "CC BY-SA 3.0"
        with pytest.raises(audit.AuditError, match="contract license whitelist changed"):
            audit._validate_contract(bad)


class TestCommittedEvidence:
    def test_json_size_and_top_level_assertions(self, audit, report):
        assert JSON_PATH.stat().st_size < 2 * 1024 * 1024
        assert report["schema_id"] == audit.SCHEMA_ID
        assert report["audit_status"] == (
            "COMPLETE_RECONCILIATION_AND_DECISION_TABLE_NO_NEW_COLLECTION"
        )
        assert report["script_sha256"] == _sha256(SCRIPT_PATH)
        assert report["funnel_reconciliation"]["identities"]["all_checks_passed"] is True
        assert report["condition_matrix_row_count"] == 225
        assert len(report["final15_chembl_group_ledger"]) == 15
        assert len(report["chembl_conflict_groups_dropped"]) == 3
        assert len(report["route_decision_table"]) == 21
        assert len(report["scenario_table"]) == 10
        assert report["official_verdict_and_shortfall"]["official_measured_Ki_of_200"] == 2
        assert report["official_verdict_and_shortfall"]["official_measured_Kd_of_200"] == 0
        assert report["official_verdict_and_shortfall"]["shortfall_Ki_to_200"] == 198
        assert report["official_verdict_and_shortfall"]["shortfall_Kd_to_200"] == 200
        assert all(report["assertion_flags"].values())
        assert all(
            value is False
            for value in report["non_sealing_zero_torch_zero_network"]["claim_flags"].values()
        )
        assert report["non_sealing_zero_torch_zero_network"]["G4_STATUS"] == "BLOCKED"
        assert report["non_sealing_zero_torch_zero_network"]["G6_STATUS"] == "BLOCKED"
        assert report["non_sealing_zero_torch_zero_network"]["R4_1_STATUS"] == "BLOCKED"
        assert report["non_sealing_zero_torch_zero_network"]["locked_v1_present"] is False

    def test_committed_output_manifest_hashes(self, report):
        files = report["output_files_sha256"]["files"]
        expected = {
            "g4_acquisition_chembl_funnel_reconciliation.csv": CSV_PATHS["funnel"],
            "g4_acquisition_chembl_final15_group_ledger.csv": CSV_PATHS["group_ledger"],
            "g4_acquisition_chembl_final15_condition_matrix.csv": CSV_PATHS["condition_matrix"],
            "g4_acquisition_chembl_conflict_groups.csv": CSV_PATHS["conflict_groups"],
            "g4_acquisition_route_decision_table.csv": CSV_PATHS["routes"],
            "g4_acquisition_scenario_table.csv": CSV_PATHS["scenarios"],
            MD_PATH.name: MD_PATH,
        }
        assert set(files) == set(expected)
        for name, path in expected.items():
            assert path.is_file()
            assert files[name]["bytes"] == path.stat().st_size
            assert files[name]["sha256"] == _sha256(path)

    def test_committed_csv_headers_and_row_counts(self, audit, report):
        expected = [
            (CSV_PATHS["funnel"], audit.FUNNEL_COLUMNS, 16),
            (CSV_PATHS["group_ledger"], audit.GROUP_LEDGER_COLUMNS, 15),
            (CSV_PATHS["condition_matrix"], audit.CONDITION_COLUMNS, 225),
            (CSV_PATHS["conflict_groups"], audit.CONFLICT_COLUMNS, 3),
            (CSV_PATHS["routes"], audit.ROUTE_COLUMNS, 21),
            (CSV_PATHS["scenarios"], audit.SCENARIO_COLUMNS, 10),
        ]
        for path, columns, count in expected:
            with path.open(encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                rows = list(reader)
            assert reader.fieldnames == list(columns)
            assert len(rows) == count
        assert report["condition_matrix_row_count"] == 225

    def test_markdown_contains_core_decision_statements(self, audit, report):
        text = MD_PATH.read_text(encoding="utf-8")
        assert "Official measured totals: **Ki 2/200, Kd 0/200**" in text
        assert "2064" not in text or "2,064" in text
        assert "2,064 activities" in text
        assert "406 accepted direct numeric Kd" in text
        assert "37 strict-3D-valid records" in text
        assert "15 kept / 3 conflict-dropped" in text
        assert "Zero unexamined existing-data rows remain" in text
        assert "NOT COUNTED" in text
        assert report["route_decision_summary"]["unexamined_existing_data_rows_remaining"] == 0

    def test_build_outputs_matches_committed_evidence(
        self, audit, data, report, isolated_home
    ):
        outputs = audit.build_outputs(data)
        fresh = copy.deepcopy(outputs["report"])
        committed = copy.deepcopy(report)
        fresh.pop("generated_at_utc")
        committed.pop("generated_at_utc")
        fresh["output_files_sha256"].pop("files")
        committed["output_files_sha256"].pop("files")
        assert fresh == committed
        assert outputs["report"]["script_sha256"] == _sha256(SCRIPT_PATH)

    def test_build_markdown_matches_committed_markdown(
        self, audit, data, report, isolated_home
    ):
        outputs = audit.build_outputs(data)
        fresh_report = outputs["report"]
        md = audit.build_markdown(
            data,
            data["provenance"],
            outputs["funnel_rows"],
            fresh_report["funnel_reconciliation"],
            {
                "group_ledger": fresh_report["final15_chembl_group_ledger"],
                "condition_rows": outputs["condition_rows"],
                "conflict_rows": outputs["conflict_rows"],
                "condition_sensitivity": fresh_report["condition_sensitivity"],
                "exposure_summary": fresh_report["exposure_and_leakage_summary"],
                "cross_ledger_checks": fresh_report["cross_ledger_checks"],
                "multi_group_targets": fresh_report["multi_group_targets"],
                "conflict_union_bindingdb": fresh_report[
                    "bindingdb_conflict_union_supporting_S2"
                ],
            },
            outputs["routes"],
            fresh_report["route_decision_summary"],
            outputs["scenarios"],
            fresh_report["non_sealing_zero_torch_zero_network"]["claim_flags"],
            fresh_report["official_g4_gate_snapshot"],
        )
        assert md == MD_PATH.read_text(encoding="utf-8")

    def test_locked_v1_presence_fails_closed(self, audit, data, isolated_home):
        locked = isolated_home / ".betelgeuze" / "sealed_r5_vault" / "locked_v1"
        locked.mkdir(parents=True)
        with pytest.raises(
            audit.AuditError, match="locked_v1 unexpectedly exists"
        ):
            audit.build_outputs(data)
