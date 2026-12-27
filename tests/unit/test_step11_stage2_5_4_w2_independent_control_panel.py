"""Unit/integration/evidence tests for Stage 2.5.4 W2 independent panel audit."""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks/docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import step11_stage2_5_4_w2_independent_control_panel as audit  # noqa: E402

EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2"


def test_zero_torch_import() -> None:
    code = (
        "import sys; sys.modules['torch'] = None; "
        f"sys.path.insert(0, {str(BENCH_DIR)!r}); "
        "import step11_stage2_5_4_w2_independent_control_panel as m; "
        "assert m.PANEL_ID == 'stage2_5_4_w2_independent_multiposition_v1'; "
        "assert m.CONTACT_CUTOFF_ANGSTROM == 5.0; "
        "assert m.POCKET_RADIUS_ANGSTROM == 3.0; "
        "assert m.DOMAIN_MIN_ALIGNED_RESIDUES == 50; "
        "assert m.DOMAIN_MIN_IDENTITY == 0.30"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_pre_registration_integrity_and_independence() -> None:
    pre_reg = audit.load_pre_registration()
    assert pre_reg["schema_id"].endswith("/1.0.0")
    assert pre_reg["preregistration_status"] == "FROZEN_BEFORE_EVALUATION"
    assert pre_reg["panel_id"] == audit.PANEL_ID
    assert audit.PRE_REGISTRATION_COMMIT == "596293125b88d5c46addaefa9190f5da27f7fdc7"
    roster = pre_reg["panel_roster"]
    assert len(roster) == 17
    assert len({r["pair_id"] for r in roster}) == 17
    pdbs = {r["query_pdb"] for r in roster} | {r["reference_pdb"] for r in roster}
    assert len(pdbs) == 20
    assert sum(r["query_site_count"] * r["reference_site_count"] for r in roster) == 96
    group_counts = {g: sum(1 for r in roster if r["group"] == g) for g in audit.EXPECTED_GROUP_COUNTS}
    assert group_counts == audit.EXPECTED_GROUP_COUNTS
    indep = pre_reg["independence_audit"]
    for key in (
        "old31_pdb_overlap",
        "domain_review_97_pdb_overlap",
        "strict277_pdb_overlap",
        "all573_pdb_overlap",
        "prior_alt_pdb_overlap",
        "prior_local_cif_pdb_overlap",
    ):
        assert indep[key] == [], key
    # No reuse of legacy observed failed-case structural pairs (P_02/P_03/N_10/N_15).
    new_struct = {
        (r["query_pdb"], r["reference_pdb"], r["query_target_ligand_ccd"], r["reference_target_ligand_ccd"])
        for r in roster
    }
    assert ("4DFR", "1RX2", "MTX", "NAP") not in new_struct
    assert ("4PHV", "4PHV", "VAC", "VAC") not in new_struct
    assert ("1HA2", "2BXM", "SWF", "IMN") not in new_struct
    assert ("3CS9", "3CS9", "NIL", "NIL") not in new_struct
    assert not ({r["query_pdb"] for r in roster} | {r["reference_pdb"] for r in roster}) & {
        "4DFR", "1RX2", "4PHV", "3CS9", "1HA2", "2BXM", "1HHO", "1B8Y", "1HSG", "2BXD", "2BXG",
    }
    seq = pre_reg["sequence_overlap_audit"]
    exact_prior = sorted(p for p, v in seq.items() if v["prior_reference_fasta_exact_matches"])
    assert exact_prior == ["1AXW", "1GSY", "1I0X"]
    assert seq["1HK4"]["old31_control_exact_match_count"] > 0
    assert pre_reg["ligand_overlap_audit"]["direct_target_ccd_overlap_with_old31"] == ["IMN"]


def test_frozen_inputs_manifest_and_legacy_baseline() -> None:
    pre_reg = audit.load_pre_registration()
    audit.verify_frozen_inputs(pre_reg["frozen_inputs"])
    baseline = audit.verify_old_baseline_preserved(pre_reg)
    assert baseline["legacy_panel_count"] == 31
    assert baseline["legacy_pass_count"] == 27
    assert baseline["legacy_failed_pair_ids"] == ["N_10", "N_15", "P_02", "P_03"]
    assert baseline["preserved"] is True


def test_observed_label_definition() -> None:
    assert audit.observed_primary_label("OK_UNIQUE_POSITION", "SUPPORTED_DOMAIN_POCKET_OVERLAP") == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert audit.observed_primary_label(
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION", "UNRESOLVED_DATA"
    ) == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    assert audit.observed_primary_label("OK_EVALUATED", "NO_DOMAIN_HIT") == "NO_DOMAIN_HIT"


def test_compute_pair_gate_exact_and_multiposition_rules() -> None:
    exact_pass = audit.compute_pair_gate(
        pair_id="S_01",
        expected_primary_call="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        success_rule_id="exact_expected_call",
        observed_primary_label_value="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        current_status="OK_UNIQUE_POSITION",
        current_call="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        selected_calls=["SUPPORTED_DOMAIN_POCKET_OVERLAP"],
        candidates=[{}],
        expected_site_combinations=1,
    )
    assert exact_pass["gate_pass"] is True
    exact_fail = audit.compute_pair_gate(
        pair_id="A_01",
        expected_primary_call="UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        success_rule_id="exact_expected_call",
        observed_primary_label_value="WEAK_DOMAIN_NO_POCKET_SUPPORT",
        current_status="OK_MULTI_POSITION_STABLE",
        current_call="WEAK_DOMAIN_NO_POCKET_SUPPORT",
        selected_calls=["WEAK_DOMAIN_NO_POCKET_SUPPORT"],
        candidates=[{}, {}, {}, {}],
        expected_site_combinations=4,
    )
    assert exact_fail["gate_pass"] is False
    homogeneous = audit.compute_pair_gate(
        pair_id="P_01",
        expected_primary_call="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        success_rule_id="multiposition_positive_support",
        observed_primary_label_value="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        current_status="OK_MULTI_POSITION_STABLE",
        current_call="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        selected_calls=["SUPPORTED_DOMAIN_POCKET_OVERLAP"] * 8,
        candidates=[{}] * 8,
        expected_site_combinations=8,
    )
    assert homogeneous["gate_pass"] is True
    ambiguous_supported = audit.compute_pair_gate(
        pair_id="P_05",
        expected_primary_call="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        success_rule_id="multiposition_positive_support",
        observed_primary_label_value="UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        current_status="UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        current_call="UNRESOLVED_DATA",
        selected_calls=["SUPPORTED_DOMAIN_POCKET_OVERLAP", "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"],
        candidates=[{}] * 4,
        expected_site_combinations=4,
    )
    assert ambiguous_supported["gate_pass"] is True
    ambiguous_unsupported = audit.compute_pair_gate(
        pair_id="P_05",
        expected_primary_call="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        success_rule_id="multiposition_positive_support",
        observed_primary_label_value="UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        current_status="UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        current_call="UNRESOLVED_DATA",
        selected_calls=["DOMAIN_ALIGNED_NO_POCKET_OVERLAP", "PARTIAL_DOMAIN_POCKET_OVERLAP"],
        candidates=[{}] * 4,
        expected_site_combinations=4,
    )
    assert ambiguous_unsupported["gate_pass"] is False
    missing_combo = audit.compute_pair_gate(
        pair_id="P_01",
        expected_primary_call="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        success_rule_id="multiposition_positive_support",
        observed_primary_label_value="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        current_status="OK_MULTI_POSITION_STABLE",
        current_call="SUPPORTED_DOMAIN_POCKET_OVERLAP",
        selected_calls=["SUPPORTED_DOMAIN_POCKET_OVERLAP"],
        candidates=[{}],
        expected_site_combinations=8,
    )
    assert missing_combo["gate_pass"] is False


def test_completeness_guards_fail_closed() -> None:
    pre_reg = audit.load_pre_registration()
    pair_rows = audit.read_tsv(EVIDENCE_DIR / "pair_results.tsv")
    position_rows = audit.read_tsv(EVIDENCE_DIR / "position_results.tsv")
    out = audit.verify_pair_and_position_completeness(pre_reg, pair_rows, position_rows)
    assert out["pair_count"] == 17
    assert out["position_count"] == 96
    with pytest.raises(audit.AuditError, match="missing pair"):
        audit.verify_pair_and_position_completeness(pre_reg, pair_rows[:-1], position_rows)
    with pytest.raises(audit.AuditError, match="duplicate pair"):
        audit.verify_pair_and_position_completeness(pre_reg, pair_rows + [pair_rows[0]], position_rows)
    with pytest.raises(audit.AuditError, match="position count mismatch|duplicate position"):
        audit.verify_pair_and_position_completeness(pre_reg, pair_rows, position_rows[:-1])
    with pytest.raises(audit.AuditError, match="duplicate position"):
        audit.verify_pair_and_position_completeness(pre_reg, pair_rows, position_rows + [position_rows[0]])
    bad_pair = dict(pair_rows[0])
    bad_pair["gate_pass"] = "not-bool"
    pre_row = next(r for r in pre_reg["panel_roster"] if r["pair_id"] == pair_rows[0]["pair_id"])
    bad_pair["query_site_count"] = str(int(pre_row["query_site_count"]) + 1)
    with pytest.raises(audit.AuditError, match="query_site_count mismatch"):
        audit.validate_pair_row(bad_pair, pre_row)


def test_preregistration_rejects_tampering_and_overlap() -> None:
    pre_reg = audit.load_pre_registration()
    bad = copy.deepcopy(pre_reg)
    bad["panel_roster"] = bad["panel_roster"][:-1]
    with pytest.raises(audit.AuditError):
        audit.verify_pre_registration(bad)
    bad = copy.deepcopy(pre_reg)
    bad["panel_roster"][1]["pair_id"] = bad["panel_roster"][0]["pair_id"]
    with pytest.raises(audit.AuditError, match="duplicate pair_id"):
        audit.verify_pre_registration(bad)
    bad = copy.deepcopy(pre_reg)
    bad["independence_audit"]["old31_pdb_overlap"] = ["1HK4"]
    with pytest.raises(audit.AuditError, match="overlap"):
        audit.verify_pre_registration(bad)
    bad = copy.deepcopy(pre_reg)
    bad["frozen_inputs"][0]["sha256"] = "0" * 64
    with pytest.raises(audit.AuditError, match="SHA mismatch|size mismatch"):
        audit.verify_pre_registration(bad)
    bad = copy.deepcopy(pre_reg)
    bad["panel_roster"][0]["success_rule_id"] = "invented_rule"
    with pytest.raises(audit.AuditError, match="success_rule_id"):
        audit.verify_pre_registration(bad)


def test_missing_candidate_cif_fails_closed(tmp_path: Path) -> None:
    pre_reg = audit.load_pre_registration()
    pre_row = copy.deepcopy(pre_reg["panel_roster"][0])
    pre_row["query_pdb"] = "ZZZZ"
    with pytest.raises(audit.AuditError, match="candidate CIF missing"):
        audit.evaluate_pre_registered_pair(pre_reg, pre_row, tmp_path)


def test_manifest_detects_tamper_and_extra_files(tmp_path: Path) -> None:
    copy_dir = tmp_path / "evidence"
    shutil.copytree(EVIDENCE_DIR, copy_dir)
    manifest = audit.read_json(copy_dir / "sha256_manifest.json")
    audit.verify_sha256_manifest(copy_dir)
    assert manifest["file_count"] == len(manifest["files"])
    report = copy_dir / "REPORT.ko.md"
    report.write_text(report.read_text(encoding="utf-8") + "\nTAMPER\n", encoding="utf-8")
    with pytest.raises(audit.AuditError, match="SHA mismatch"):
        audit.verify_sha256_manifest(copy_dir)
    report.write_text(
        (EVIDENCE_DIR / "REPORT.ko.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (copy_dir / "unlisted.txt").write_text("x", encoding="utf-8")
    with pytest.raises(audit.AuditError, match="unlisted"):
        audit.verify_sha256_manifest(copy_dir)


def test_committed_evidence_validation_ci_safe() -> None:
    if not (EVIDENCE_DIR / "sha256_manifest.json").exists():
        pytest.skip("committed Stage 2.5.4 evidence not present")
    result = audit.verify_only(EVIDENCE_DIR)
    assert result["verified"] is True
    assert result["completeness"]["pair_count"] == 17
    assert result["completeness"]["position_count"] == 96
    summary = result["summary"]
    assert summary["counts"]["pairs"] == 17
    assert summary["counts"]["unique_pdbs"] == 20
    assert summary["overall"]["denominator"] == 17
    assert summary["overall"]["pass_count"] == 13
    assert summary["overall"]["failed_pair_ids"] == ["S_03", "A_01", "A_02", "N_03"]
    assert summary["legacy_baseline"]["legacy_pass_count"] == 27
    assert summary["legacy_baseline"]["legacy_panel_count"] == 31
    assert summary["position_status_counts"] == {"OK_EVALUATED": 96}
    assert summary["sequence_overlaps"]["prior_reference_exact_pdbs"] == ["1AXW", "1GSY", "1I0X"]
    assert "IMN" in summary["ligand_overlap"]["panel_target_ccds"]
    contract = audit.read_json(EVIDENCE_DIR / "w3_column_contract.json")
    assert contract["panel_id"] == audit.PANEL_ID
    assert contract["composite_key"] == ["panel_id", "pair_id"]
    assert contract["position_columns_required_for_w3"] == audit.W3_POSITION_COLUMNS
    report_text = (EVIDENCE_DIR / "REPORT.ko.md").read_text(encoding="utf-8")
    assert "13/17" in report_text
    for pair_id in ("S_03", "A_01", "A_02", "N_03"):
        assert pair_id in report_text
    for p in EVIDENCE_DIR.glob("*.json"):
        assert p.stat().st_size < 2 * 1024 * 1024, p


def test_real_pair_evaluation_with_local_data_or_skip(tmp_path: Path) -> None:
    candidate_dir = audit.WORK_DIR / "candidate_cif"
    if not candidate_dir.exists() or not (candidate_dir / "1HK4.cif.gz").exists():
        pytest.skip("local Stage 2.5.4 candidate CIF cache not present in this environment")
    if not audit.old.MMSEQS_BIN.exists():
        pytest.skip("pinned MMseqs2 binary not present in this environment")
    pre_reg = audit.load_pre_registration()
    row = next(r for r in pre_reg["panel_roster"] if r["pair_id"] == "S_01")
    result = audit.evaluate_pre_registered_pair(
        pre_reg, row, tmp_path, candidate_dir=candidate_dir
    )
    pair_row = result["pair_row"]
    assert pair_row["pair_id"] == "S_01"
    assert pair_row["query_pdb"] == "1HK4" and pair_row["reference_pdb"] == "1HK5"
    assert pair_row["observed_primary_label"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert pair_row["gate_pass"] is True
    assert pair_row["site_combinations_evaluated"] == 1
    assert len(result["position_rows"]) == 1
    pos = result["position_rows"][0]
    assert pos["selected_for_primary"] is True
    assert pos["primary_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert float(pos["primary_pocket_overlap"]) >= 0.50
    assert float(pos["ca_rmsd_angstrom"]) <= 4.0
    assert int(pos["query_contact_count"]) > 0
    assert pos["query_contact_residues"]


def test_real_multi_position_evaluation_with_local_data_or_skip(tmp_path: Path) -> None:
    candidate_dir = audit.WORK_DIR / "candidate_cif"
    if not candidate_dir.exists() or not (candidate_dir / "1AQW.cif.gz").exists():
        pytest.skip("local Stage 2.5.4 candidate CIF cache not present in this environment")
    if not audit.old.MMSEQS_BIN.exists():
        pytest.skip("pinned MMseqs2 binary not present in this environment")
    pre_reg = audit.load_pre_registration()
    row = next(r for r in pre_reg["panel_roster"] if r["pair_id"] == "P_01")
    result = audit.evaluate_pre_registered_pair(
        pre_reg, row, tmp_path, candidate_dir=candidate_dir
    )
    pair_row = result["pair_row"]
    assert pair_row["query_site_count"] == 4
    assert pair_row["reference_site_count"] == 2
    assert pair_row["site_combinations_evaluated"] == 8
    assert pair_row["gate_pass"] is True
    assert pair_row["observed_primary_label"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert len(result["position_rows"]) == 8
    assert all(r["position_status"] == "OK_EVALUATED" for r in result["position_rows"])
    assert {r["pair_position_id"] for r in result["position_rows"]} == {
        f"P_01:Q{q}xR{r}" for q in range(1, 5) for r in range(1, 3)
    }
    assert len(result["position_rows"]) == 8
    assert pair_row["frozen_baseline_preserved"] is True
    assert "1AQW" in json.dumps(pre_reg["panel_roster"][0])
