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
SCRIPT = REPO / "benchmarks/docking_search_v2/step11_stage2_5_6_w1_g4_sample_acquisition_strategy.py"
EVIDENCE_DIR = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1"
EVIDENCE_JSON = EVIDENCE_DIR / "step11_stage2_5_6_w1_g4_sample_acquisition_strategy.json"
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage2_5_6_w1_g4_sample_acquisition_strategy.md"
CACHE_DIR = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_6/w1/sources")
LOCKED_V1 = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")


def load_module(name="step11_stage2_5_6_g4_strategy_mod"):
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
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _screening_row(row_id: int, category: str) -> dict[str, str]:
    base = {
        "activity_id": f"ACT{row_id}",
        "assay_chembl_id": f"CHEMBL_A{row_id % 10}",
        "molecule_chembl_id": f"CHEMBL_M{row_id % 50}",
        "ligand_inchikey": f"TESTKEY-{row_id % 50:04d}-N",
        "target_chembl_id": f"CHEMBL_T{row_id % 7}",
        "ph": "7.4",
        "temperature_c": "25",
        "standard_relation": "=",
        "standard_units": "nM",
        "standard_flag": "1",
        "passes_strict_filter": "false",
        "standard_type": "Kd",
    }
    if category == "accepted_strict_numeric_Kd":
        base["passes_strict_filter"] = "true"
    elif category == "excluded_ic50":
        base["standard_type"] = "IC50"
    elif category == "excluded_kinetic_rate":
        base["standard_type"] = "koff"
        base["standard_units"] = "s-1"
    elif category == "excluded_thermodynamic":
        base["standard_type"] = "deltaG"
        base["standard_units"] = "kJ/mol"
    elif category == "excluded_kd_non_strict_relation":
        base["standard_type"] = "Kd"
        base["standard_relation"] = "<"
    elif category == "excluded_uppercase_KD_missing_unit":
        base["standard_type"] = "KD"
        base["standard_units"] = ""
        base["standard_flag"] = "0"
    else:
        raise AssertionError(category)
    return base


def _synthetic_screening_rows() -> list[dict[str, str]]:
    counts = {
        "accepted_strict_numeric_Kd": 406,
        "excluded_ic50": 660,
        "excluded_kinetic_rate": 907,
        "excluded_thermodynamic": 84,
        "excluded_kd_non_strict_relation": 4,
        "excluded_uppercase_KD_missing_unit": 3,
    }
    rows = []
    row_id = 0
    for category, count in counts.items():
        for _ in range(count):
            rows.append(_screening_row(row_id, category))
            row_id += 1
    assert len(rows) == 2064
    return rows


def _synthetic_406_rows() -> tuple[list[dict[str, str]], dict, list[dict[str, str]]]:
    rows: list[dict[str, str]] = []
    for i in range(37):
        row = _screening_row(i, "accepted_strict_numeric_Kd")
        row["strict_3d_valid"] = "true"
        row["strict_3d_valid_pdb_ids"] = f"P{i % 18:02d}"
        row["strict_3d_reason_summary"] = "{}"
        row["ligand_inchikey"] = f"VALIDIK{i % 18:02d}-N"
        rows.append(row)
    # 246 rows: no PDB mapping only.
    for i in range(246):
        row = _screening_row(1000 + i, "accepted_strict_numeric_Kd")
        row["strict_3d_valid"] = "false"
        row["strict_3d_valid_pdb_ids"] = ""
        row["strict_3d_reason_summary"] = json.dumps({"no_ligand_pdb_mapping": 1})
        rows.append(row)
    # 114 rows: only no-target; occurrence distribution 902 total across 114 rows.
    for i in range(114):
        occurrence = 8 if i < 104 else 7
        row = _screening_row(2000 + i, "accepted_strict_numeric_Kd")
        row["strict_3d_valid"] = "false"
        row["strict_3d_valid_pdb_ids"] = ""
        row["strict_3d_reason_summary"] = json.dumps(
            {"no_target_sequence_match_in_cif": occurrence}
        )
        rows.append(row)
    # 5 rows: composition + no-target (10 composition occurrences, 5 target occurrences).
    for i in range(5):
        row = _screening_row(3000 + i, "accepted_strict_numeric_Kd")
        row["strict_3d_valid"] = "false"
        row["strict_3d_valid_pdb_ids"] = ""
        row["strict_3d_reason_summary"] = json.dumps(
            {"ligand_element_composition_mismatch": 2, "no_target_sequence_match_in_cif": 1}
        )
        rows.append(row)
    # 4 rows: no contacting chain sequence match.
    for i in range(4):
        row = _screening_row(4000 + i, "accepted_strict_numeric_Kd")
        row["strict_3d_valid"] = "false"
        row["strict_3d_valid_pdb_ids"] = ""
        row["strict_3d_reason_summary"] = json.dumps(
            {"no_ligand_contacting_chain_sequence_match": 1}
        )
        rows.append(row)
    assert len(rows) == 406
    chembl_json = {
        "dedup_and_conflicts": {
            "input_records": 37,
            "raw_groups": 18,
            "kept_groups": 15,
            "conflict_groups": 3,
        },
        "leakage_audit_for_chembl_groups": {"clean_group_count": 0},
    }
    dedup_rows = [{"status": "kept"} for _ in range(15)] + [
        {"status": "conflict_dropped"} for _ in range(3)
    ]
    return rows, chembl_json, dedup_rows


class TestStaticSafety:
    def test_zero_torch_import_clean(self):
        code = (
            "import importlib.util, sys\n"
            "sys.modules['torch'] = None\n"
            f"spec = importlib.util.spec_from_file_location('s256_zero_torch', {str(SCRIPT)!r})\n"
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
        assert proc.stdout.strip() == "betelgeuze.stage11_stage2_5_6_w1_g4_sample_acquisition_strategy/1.0.0"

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
            "ast",
            "collections",
            "csv",
            "datetime",
            "hashlib",
            "json",
            "pathlib",
            "re",
            "sys",
            "typing",
        }
        forbidden = {"torch", "requests", "urllib", "http", "socket", "httpx", "subprocess"}
        assert imported.isdisjoint(forbidden)


class TestScreeningAccounting:
    def test_synthetic_2064_partition_sums_and_counts(self, module):
        rows = _synthetic_screening_rows()
        output = module.build_screening_exclusion_rows(rows)
        assert len(output) == 6
        counts = {row["disposition_id"]: row["row_count"] for row in output}
        assert counts == {
            "accepted_strict_numeric_Kd": 406,
            "excluded_ic50": 660,
            "excluded_kinetic_rate": 907,
            "excluded_thermodynamic": 84,
            "excluded_kd_non_strict_relation": 4,
            "excluded_uppercase_KD_missing_unit": 3,
        }
        assert sum(counts.values()) == 2064
        assert sum(counts.values()) - counts["accepted_strict_numeric_Kd"] == 1658
        for row in output:
            assert row["strict_filter_pass"] == (
                "true" if row["disposition_id"] == "accepted_strict_numeric_Kd" else "false"
            )
            assert row["share_of_2064_pct"] == f"{100.0 * row['row_count'] / 2064:.4f}"

    def test_screening_classifier_and_fail_closed_on_tampered_counts(self, module):
        assert module.classify_screening_row(_screening_row(0, "accepted_strict_numeric_Kd")) == (
            "accepted_strict_numeric_Kd"
        )
        assert module.classify_screening_row(_screening_row(0, "excluded_ic50")) == "excluded_ic50"
        assert module.classify_screening_row(_screening_row(0, "excluded_kinetic_rate")) == (
            "excluded_kinetic_rate"
        )
        assert module.classify_screening_row(_screening_row(0, "excluded_thermodynamic")) == (
            "excluded_thermodynamic"
        )
        assert module.classify_screening_row(
            _screening_row(0, "excluded_kd_non_strict_relation")
        ) == "excluded_kd_non_strict_relation"
        assert module.classify_screening_row(
            _screening_row(0, "excluded_uppercase_KD_missing_unit")
        ) == "excluded_uppercase_KD_missing_unit"
        rows = _synthetic_screening_rows()
        # Change one accepted row into an IC50: partition counts must fail closed.
        rows[0]["passes_strict_filter"] = "false"
        rows[0]["standard_type"] = "IC50"
        with pytest.raises(ValueError, match="screening category counts changed"):
            module.build_screening_exclusion_rows(rows)
        # Unknown endpoint must fail closed rather than be silently dropped.
        rows = _synthetic_screening_rows()
        rows[0]["passes_strict_filter"] = "false"
        rows[0]["standard_type"] = "UNKNOWN_ENDPOINT"
        with pytest.raises(ValueError, match="unclassified screening row"):
            module.build_screening_exclusion_rows(rows)


class TestDownstreamAndScenarios:
    def test_synthetic_406_downstream_accounting_and_reason_denominators(self, module):
        rows, chembl_json, dedup_rows = _synthetic_406_rows()
        downstream, summary = module.build_downstream_rows(rows, chembl_json, dedup_rows)
        assert summary["accepted_rows"] == 406
        assert summary["valid_records"] == 37
        assert summary["invalid_records"] == 369
        assert summary["valid_pdbs"] == 18
        assert summary["valid_ligand_inchikeys"] == 18
        assert summary["reason_occurrences"] == {
            "ligand_element_composition_mismatch": 10,
            "no_ligand_contacting_chain_sequence_match": 4,
            "no_ligand_pdb_mapping": 246,
            "no_target_sequence_match_in_cif": 907,
        }
        assert summary["reason_affected_records"] == {
            "ligand_element_composition_mismatch": 5,
            "no_ligand_contacting_chain_sequence_match": 4,
            "no_ligand_pdb_mapping": 246,
            "no_target_sequence_match_in_cif": 119,
        }
        assert summary["clean_groups"] == 0
        assert summary["raw_groups"] == 18
        assert summary["kept_groups"] == 15
        assert summary["conflict_groups"] == 3
        by_disposition = {row["disposition"]: row["count"] for row in downstream}
        assert by_disposition["strict_3d_valid_records"] == 37
        assert by_disposition["strict_3d_invalid_records"] == 369
        assert by_disposition["valid_dedup_groups"] == 18
        assert by_disposition["conflict_groups_dropped"] == 3
        assert by_disposition["leakage_clean_groups"] == 0

    def test_downstream_fail_closed_on_reason_or_clean_tamper(self, module):
        rows, chembl_json, dedup_rows = _synthetic_406_rows()
        rows[37]["strict_3d_reason_summary"] = json.dumps({"no_ligand_pdb_mapping": 2})
        with pytest.raises(ValueError, match="strict 3D reason occurrences mismatch"):
            module.build_downstream_rows(rows, chembl_json, dedup_rows)
        rows, chembl_json, dedup_rows = _synthetic_406_rows()
        rows[37]["strict_3d_reason_summary"] = json.dumps({"bogus_reason": 1})
        with pytest.raises(ValueError, match="unknown strict 3D reason token"):
            module.build_downstream_rows(rows, chembl_json, dedup_rows)
        rows, chembl_json, dedup_rows = _synthetic_406_rows()
        chembl_json["leakage_audit_for_chembl_groups"]["clean_group_count"] = 1
        with pytest.raises(ValueError, match="ChEMBL leakage clean_group_count is not 0"):
            module.build_downstream_rows(rows, chembl_json, dedup_rows)

    def test_scenarios_separate_measured_and_hypothetical(self, module):
        baseline_conflicts = [
            {
                "target_sequence_sha256": f"T{i}",
                "ligand_inchikey": f"IK{i}",
                "assay_type": "Ki",
            }
            for i in range(16)
        ]
        shared = baseline_conflicts[:11]
        recovery_conflicts = [
            *shared,
            {"target_sequence_sha256": "T20", "ligand_inchikey": "IK20", "assay_type": "Ki"},
            {"target_sequence_sha256": "T21", "ligand_inchikey": "IK21", "assay_type": "Ki"},
            {"target_sequence_sha256": "T22", "ligand_inchikey": "IK22", "assay_type": "Kd"},
        ]
        scenarios = module.build_scenario_rows(
            {"conflict_groups": baseline_conflicts},
            {"recovered_conflicts": recovery_conflicts},
        )
        by_id = {row["scenario_id"]: row for row in scenarios}
        assert len(by_id) == 5
        assert by_id["S0_actual_verified_2026_12_28"]["is_counted_in_official_gate"] == "TRUE"
        assert by_id["S0_actual_verified_2026_12_28"]["confirmed_new_formal_Ki"] == 0
        assert by_id["S0_actual_verified_2026_12_28"]["confirmed_new_formal_Kd"] == 0
        for scenario_id, row in by_id.items():
            if scenario_id == "S0_actual_verified_2026_12_28":
                continue
            assert row["scenario_type"] == "HYPOTHETICAL_NOT_COUNTED"
            assert row["is_counted_in_official_gate"] == "FALSE"
            assert row["confirmed_new_formal_Ki"] == 0
            assert row["confirmed_new_formal_Kd"] == 0
        s2 = by_id["S2_hypothetical_resolve_all_known_conflicts_and_dev_rows"]
        assert s2["hypothetical_added_Ki"] == 20
        assert s2["hypothetical_added_Kd"] == 4
        assert s2["resulting_Ki_of_200"] == 22
        assert s2["resulting_Kd_of_200"] == 4
        assert s2["shortfall_Ki_to_200"] == 178
        assert s2["shortfall_Kd_to_200"] == 196

    def test_scenarios_fail_closed_on_conflict_tamper(self, module):
        baseline_conflicts = [
            {
                "target_sequence_sha256": f"T{i}",
                "ligand_inchikey": f"IK{i}",
                "assay_type": "Ki",
            }
            for i in range(16)
        ]
        recovery_conflicts = baseline_conflicts[:13] + [
            {"target_sequence_sha256": "T22", "ligand_inchikey": "IK22", "assay_type": "Kd"}
        ]
        # 13+1 = 14 recovery conflicts, but baseline union is 16 Ki + 1 Kd = 17 Ki/Kd mix.
        with pytest.raises(ValueError, match="unexpected conflict union"):
            module.build_scenario_rows(
                {"conflict_groups": baseline_conflicts},
                {"recovered_conflicts": recovery_conflicts},
            )


class TestPriorUrlAndCacheGuards:
    def test_status_failure_classifier_and_no_prior_failed_repeat(self, module):
        assert module.status_indicates_failure("HTTP 403 Cloudflare")
        assert module.status_indicates_failure("404 Not Found")
        assert module.status_indicates_failure("not_found")
        assert module.status_indicates_failure("unexpected_content")
        assert module.status_indicates_failure("Too Many Requests")
        assert module.status_indicates_failure("challenge_or_blocked")
        # Large cached byte-count strings must not be misclassified as HTTP 5xx.
        assert not module.status_indicates_failure(
            "cached earlier; SHA-256 verified locally | 594,896,669-byte ZIP, BindingDB_All_202612.tsv"
        )
        assert not module.status_indicates_failure("200 cached")
        assert not module.status_indicates_failure("200 metadata + abstract cached")
        module.validate_new_urls_against_prior_failed(
            ["https://new.example/a"], ["https://old.example/blocked"]
        )
        with pytest.raises(RuntimeError, match="repeats prior failed URL"):
            module.validate_new_urls_against_prior_failed(
                ["https://new.example/a", "https://old.example/blocked"],
                ["https://old.example/blocked"],
            )
        assert not LOCKED_V1.exists()

    def test_local_cache_verification_skips_when_cache_absent(self, module):
        if not CACHE_DIR.is_dir():
            pytest.skip("local Stage 2.5.6 source cache not present in this environment")
        if not all((CACHE_DIR / artifact["filename"]).is_file() for artifact in module.GET_ARTIFACTS):
            pytest.skip("local Stage 2.5.6 source cache incomplete in this environment")
        checks = module.verify_cache_and_prior_caches()
        for artifact in module.GET_ARTIFACTS:
            path = CACHE_DIR / artifact["filename"]
            assert path.stat().st_size == artifact["bytes"]
            assert _sha256(path) == artifact["sha256"]
        text_checks = module.run_text_checks()
        assert text_checks
        assert all(item["matched"] for item in text_checks)
        assert isinstance(checks, dict)


class TestCommittedEvidence:
    def test_json_size_schema_and_all_output_hashes(self, audit, module):
        assert EVIDENCE_JSON.stat().st_size < 2 * 1024 * 1024
        assert audit["schema_id"] == module.SCHEMA_ID
        assert audit["stage"] == "2.5.6"
        assert audit["branch"] == "codex/step11-s25-w1-g4"
        assert audit["script_path"] == (
            "benchmarks/docking_search_v2/step11_stage2_5_6_w1_g4_sample_acquisition_strategy.py"
        )
        assert audit["script_sha256"] == _sha256(SCRIPT)
        assert audit["output_files_sha256"]["evidence_dir"] == (
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1"
        )
        outputs = audit["output_files_sha256"]["files"]
        assert len(outputs) == 7
        for filename, info in outputs.items():
            path = EVIDENCE_DIR / filename
            assert path.is_file(), filename
            assert path.stat().st_size == info["bytes"], filename
            assert _sha256(path) == info["sha256"], filename
        assert EVIDENCE_MD.is_file()
        assert "0/200" in EVIDENCE_MD.read_text(encoding="utf-8")

    def test_frozen_input_hashes_match_committed_evidence(self, audit, module):
        assert audit["frozen_inputs_verification"]["all_frozen_input_hashes_match"] is True
        assert len(audit["frozen_inputs_sha256"]) == len(module.FROZEN_INPUTS)
        for key, (relpath, expected_sha, expected_size) in module.FROZEN_INPUTS.items():
            path = REPO / relpath
            assert path.is_file(), key
            assert path.stat().st_size == expected_size, key
            assert _sha256(path) == expected_sha, key
            recorded = audit["frozen_inputs_sha256"][key]
            assert recorded["path"] == relpath
            assert recorded["sha256"] == expected_sha
            assert recorded["bytes"] == expected_size
            assert recorded["verified"] is True
        assert module.verify_frozen_inputs() == audit["frozen_inputs_sha256"]

    def test_committed_chembl_and_downstream_accounting_invariants(self, audit):
        exclusion = audit["chembl_2064_exclusion_and_disposition"]
        counts = {row["disposition_id"]: row["row_count"] for row in exclusion["categories"]}
        assert sum(counts.values()) == 2064
        assert counts == {
            "accepted_strict_numeric_Kd": 406,
            "excluded_ic50": 660,
            "excluded_kinetic_rate": 907,
            "excluded_thermodynamic": 84,
            "excluded_kd_non_strict_relation": 4,
            "excluded_uppercase_KD_missing_unit": 3,
        }
        assert exclusion["excluded_rows"] == 1658
        downstream = audit["accepted_406_downstream_audit"]["summary"]
        assert downstream["accepted_rows"] == 406
        assert downstream["valid_records"] == 37
        assert downstream["invalid_records"] == 369
        assert downstream["valid_pdbs"] == 18
        assert downstream["valid_ligand_inchikeys"] == 18
        assert downstream["clean_groups"] == 0
        assert downstream["reason_occurrences"] == {
            "ligand_element_composition_mismatch": 10,
            "no_ligand_contacting_chain_sequence_match": 4,
            "no_ligand_pdb_mapping": 246,
            "no_target_sequence_match_in_cif": 907,
        }
        assert downstream["reason_affected_records"] == {
            "ligand_element_composition_mismatch": 5,
            "no_ligand_contacting_chain_sequence_match": 4,
            "no_ligand_pdb_mapping": 246,
            "no_target_sequence_match_in_cif": 119,
        }
        rows = _csv_rows(EVIDENCE_DIR / "chembl_2064_exclusion_and_disposition.csv")
        assert len(rows) == 6
        assert sum(int(row["row_count"]) for row in rows) == 2064
        downstream_rows = _csv_rows(EVIDENCE_DIR / "accepted_406_downstream_disposition.csv")
        assert len(downstream_rows) == 8

    def test_committed_source_strategy_and_access_proof(self, audit):
        gate = audit["official_g4_gate_snapshot"]
        assert gate["G4_STATUS"] == "BLOCKED"
        assert gate["G6_STATUS"] == "BLOCKED"
        assert gate["R4_1_STATUS"] == "BLOCKED"
        assert gate["locked_v1_present"] is False
        assert gate["sealing_authorized"] is False
        assert gate["training_authorized"] is False
        assert gate["promotion_authorized"] is False
        assert gate["official_stage1_4_baseline_tier_a_eval_counts"] == {"Ki": 2, "Kd": 0}
        assert gate["per_assay_deficit_to_200"] == {"Ki": 198, "Kd": 200}
        assert gate["actual_verified_new_formal_Ki"] == 0
        assert gate["actual_verified_new_formal_Kd"] == 0
        assert gate["actual_verified_new_eligible_samples_total"] == 0
        assert audit["claim_flags"] == {
            "calibrated": False,
            "claim_safe": False,
            "product_qualified": False,
            "scientific_validity_green": False,
            "scientifically_validated": False,
        }
        non_sealing = audit["non_sealing_zero_torch_scope"]
        assert non_sealing["script_uses_network"] is False
        assert non_sealing["script_imports_torch"] is False
        assert non_sealing["login_or_registration_performed"] is False
        assert non_sealing["payment_performed"] is False
        assert non_sealing["captcha_or_cloudflare_bypass_attempted"] is False
        assert non_sealing["docking_executed"] is False
        assert non_sealing["model_inference_executed"] is False
        assert non_sealing["training_executed"] is False
        assert non_sealing["gpu_used"] is False
        assert non_sealing["locked_v1_present"] is False
        assert non_sealing["sealed_r5_vault_locked_v1_observed_present_at_generation"] is False

        public = audit["public_source_verification"]
        assert public["source_count"] == 13
        assert len(public["sources"]) == 13
        assert len(public["prior_12_source_strategy_ids_input"]) == 12
        assert public["all_prior_12_source_ids_covered"] is True
        assert {row["prior_source_strategy_id"] for row in public["sources"]} == set(
            public["prior_12_source_strategy_ids_input"]
        )
        for row in public["sources"]:
            assert row["acquired_activity_rows_this_run"] == 0
            assert row["confirmed_new_formal_Ki"] == 0
            assert row["confirmed_new_formal_Kd"] == 0
            assert row["confirmed_new_eligible_samples_total"] == 0
            assert row["original_source_identifiers"]
            assert row["affinity_types_and_units"]
            assert row["original_to_3d_correspondence"]
            assert row["dedup_exposure_independent_split_requirements"]
            assert row["license_or_terms"]
            assert row["estimated_cost_effort"]
            assert row["stop_criterion"]
        assert public["all_source_text_checks_matched"] is True
        assert len(public["source_text_checks"]) == 26
        assert public["prior_url_index_summary"]["decision"] == "PASS_NO_REPEAT_OF_PRIOR_FAILED_URL"
        assert public["prior_url_index_summary"]["new_urls_overlapping_prior_failed"] == []
        assert public["prior_url_index_summary"]["repeated_previous_failed_url_count"] == 0
        assert len(audit["access_log"]) == 13
        urls = [row["url"] for row in audit["access_log"]]
        assert len(set(urls)) == 13
        assert all(row["repeated_previous_failed_url"] is False for row in audit["access_log"])
        assert sum(1 for row in audit["access_log"] if row["local_cache_exists_at_generation"]) == 11
        access_rows = _csv_rows(EVIDENCE_DIR / "source_access_verification_log_20261228.csv")
        assert len(access_rows) == 13
        source_rows = _csv_rows(EVIDENCE_DIR / "public_source_verification_and_reacquisition.csv")
        assert len(source_rows) == 13

    def test_committed_candidate_ledger_and_hypothetical_separation(self, audit):
        ledger = {row["layer_id"]: row for row in audit["candidate_ledger_reacquisition_summary"]}
        assert set(ledger) == {
            "L1_stage25_baseline",
            "L2_stage25_2_recovery",
            "L3_chembl_37_2064",
            "L4_official_g4_gate",
        }
        assert "328 baseline groups + 16 conflicts" in ledger["L1_stage25_baseline"]["dedup_and_conflicts"]
        assert ledger["L3_chembl_37_2064"]["clean_groups"].startswith("0 ")
        assert ledger["L3_chembl_37_2064"]["new_formal_increment"] == "0"
        assert "Ki=2/200, Kd=0/200" in ledger["L4_official_g4_gate"]["tier_a_eval_counts"]
        scenarios = audit["increment_scenarios_and_stop_criteria"]
        assert len(scenarios) == 5
        by_id = {row["scenario_id"]: row for row in scenarios}
        s0 = by_id["S0_actual_verified_2026_12_28"]
        assert s0["is_counted_in_official_gate"] == "TRUE"
        assert s0["confirmed_new_formal_Ki"] == 0
        assert s0["confirmed_new_formal_Kd"] == 0
        assert s0["resulting_Ki_of_200"] == 2
        assert s0["resulting_Kd_of_200"] == 0
        assert s0["shortfall_Ki_to_200"] == 198
        assert s0["shortfall_Kd_to_200"] == 200
        for scenario_id, row in by_id.items():
            if scenario_id == "S0_actual_verified_2026_12_28":
                continue
            assert row["scenario_type"] == "HYPOTHETICAL_NOT_COUNTED"
            assert row["is_counted_in_official_gate"] == "FALSE"
            assert row["confirmed_new_formal_Ki"] == 0
            assert row["confirmed_new_formal_Kd"] == 0
        s2 = by_id["S2_hypothetical_resolve_all_known_conflicts_and_dev_rows"]
        assert s2["hypothetical_added_Ki"] == 20
        assert s2["hypothetical_added_Kd"] == 4
        assert s2["resulting_Ki_of_200"] == 22
        assert s2["resulting_Kd_of_200"] == 4
        assert audit["assertion_flags"]["no_new_formal_eligible_samples"] is True
        assert audit["assertion_flags"]["no_ic50_substitution"] is True
        assert audit["assertion_flags"]["no_dev_row_promotion"] is True
        assert audit["assertion_flags"]["no_contract_change_applied"] is True
        assert audit["policy_decision_required"]["not_decided_here"] is True
        assert audit["policy_decision_required"]["contract_whitelist_unchanged"] is True
        scenario_rows = _csv_rows(EVIDENCE_DIR / "increment_scenarios_and_stop_criteria.csv")
        assert len(scenario_rows) == 5
