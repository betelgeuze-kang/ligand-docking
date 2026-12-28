from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks/docking_search_v2"))

import step11_stage2_5_6_w2_independent_ambiguity_panel as audit  # noqa: E402


@pytest.fixture(scope="module")
def pre_reg() -> dict:
    return audit.load_pre_registration()


def _git_has_commit(commit: str) -> bool:
    proc = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0


def test_zero_torch_import() -> None:
    code = (
        "import sys; sys.modules['torch'] = None; "
        "sys.path.insert(0, 'benchmarks/docking_search_v2'); "
        "import step11_stage2_5_6_w2_independent_ambiguity_panel as a; "
        "print(a.PANEL_ID)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert proc.stdout.strip() == audit.PANEL_ID


def test_pre_registration_integrity_and_independence(pre_reg: dict) -> None:
    assert pre_reg["panel_id"] == audit.PANEL_ID
    assert pre_reg["preregistration_status"] == "FROZEN_BEFORE_EVALUATION"
    assert pre_reg["start_head"] == audit.START_HEAD
    roster = pre_reg["panel_roster"]
    assert len(roster) == 8
    assert len({r["pair_id"] for r in roster}) == 8
    structural_pairs = {
        tuple(sorted((r["query_pdb"], r["reference_pdb"]))) for r in roster
    }
    assert len(structural_pairs) == 8
    assert len({r["target_group_id"] for r in roster}) == 8
    selected_pdbs = {
        p for row in roster for p in (row["query_pdb"], row["reference_pdb"])
    }
    assert len(selected_pdbs) == 16
    assert sum(r["query_site_count"] * r["reference_site_count"] for r in roster) == 88
    assert pre_reg["counts"]["structural_pairs"] == 8
    assert pre_reg["counts"]["target_groups"] == 8

    amb = [r for r in roster if r["group"] == "ambiguous_multi_position"]
    assert len(amb) == 3
    amb_pairs = {
        tuple(sorted((r["query_pdb"], r["reference_pdb"]))) for r in amb
    }
    assert len(amb_pairs) == 3
    assert len({r["target_group_id"] for r in amb}) == 3
    for row in amb:
        assert row["expected_primary_call"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
        assert row["success_rule_id"] == "exact_expected_call"

    indep = pre_reg["independence_audit"]
    for key in (
        "old31_pdb_overlap",
        "prior17_panel_pdb_overlap",
        "m55_panel_pdb_overlap",
        "domain_review_97_pdb_overlap",
        "strict277_pdb_overlap",
        "all573_pdb_overlap",
        "prior_alt_pdb_overlap",
        "prior_local_cif_pdb_overlap",
        "candidate_pool_prior_alt_pdb_overlap",
    ):
        assert indep[key] == []
    assert indep["candidate_pool_prior_local_cif_overlap"] == [
        "31XQ",
        "32CS",
        "7LML",
        "7LMW",
    ]
    assert indep["old31_pair_overlap"] == []
    assert indep["prior17_panel_pair_overlap"] == []
    assert indep["m55_panel_pair_overlap"] == []
    assert pre_reg["target_group_audit"]["selected_target_accession_overlap_with_prior"] == []
    assert (
        pre_reg["target_group_audit"][
            "pairwise_target_accession_overlap_between_selected_groups"
        ]
        == {}
    )
    assert pre_reg["ligand_overlap_audit"]["direct_target_ccd_overlap_with_prior_corpus"] == []
    assert pre_reg["literature_overlap_audit"]["selected_overlap_keys_with_prior_corpus"] == []
    for pdb in selected_pdbs:
        seq = pre_reg["sequence_overlap_audit"][pdb]
        assert seq["prior_reference_fasta_exact_matches"] is False
        assert seq["old31_control_exact_match_count"] == 0
        assert seq["prior17_panel_exact_match_count"] == 0
        assert seq["m55_panel_exact_match_count"] == 0
        assert seq["prior_alt_query_hash_exact_match"] is False
        assert seq["prior_alt_reference_hash_exact_match"] is False

    pool = pre_reg["candidate_pool_audit"]
    assert sum(pool["classification_counts"].values()) == 82
    assert pool["classification_counts"]["selected_panel"] == 16
    assert sum(
        count
        for key, count in pool["classification_counts"].items()
        if key != "selected_panel"
    ) == 66
    rows = audit.read_tsv_strict(
        audit.CANDIDATE_LEDGER_PATH, audit.CANDIDATE_POOL_COLUMNS
    )
    assert len(rows) == 82
    by_pdb = {row["pdb_id"]: row for row in rows}
    assert by_pdb["36EO"]["classification"] == "selected_panel"
    assert json.loads(by_pdb["36EO"]["prior_target_ligand_ccd_overlap"]) == ["MLI"]
    assert by_pdb["7M95"]["classification"] == "selected_panel"
    assert json.loads(by_pdb["7M95"]["prior_alt_ligand_ccd_overlap"]) == ["CLR"]


def test_pre_registration_semantic_tamper_is_rejected(pre_reg: dict) -> None:
    tampered = copy.deepcopy(pre_reg)
    tampered["panel_roster"][0]["expected_primary_call"] = "MADE_UP"
    with pytest.raises(audit.AuditError):
        audit.verify_pre_registration(tampered)

    tampered = copy.deepcopy(pre_reg)
    tampered["expected_group_counts"]["ambiguous_multi_position"] = 2
    with pytest.raises(audit.AuditError):
        audit.verify_pre_registration(tampered)

    tampered = copy.deepcopy(pre_reg)
    pdb = sorted(tampered["sequence_overlap_audit"])[0]
    tampered["sequence_overlap_audit"][pdb]["old31_control_exact_match_count"] = 1
    with pytest.raises(audit.AuditError):
        audit.verify_pre_registration(tampered)

    tampered = copy.deepcopy(pre_reg)
    pdb = sorted(tampered["panel_sequences"])[0]
    tampered["panel_sequences"][pdb]["length"] = 1
    with pytest.raises(audit.AuditError):
        audit.verify_pre_registration(tampered)


@pytest.mark.skipif(
    not _git_has_commit(audit.PRE_REGISTRATION_COMMIT),
    reason="git history containing the pre-registration commit is unavailable",
)
def test_pre_registration_commit_lineage_and_pin() -> None:
    info = audit.verify_pre_registration_commit()
    assert info["verified"] is True
    assert info["pre_registration_commit"] == audit.PRE_REGISTRATION_COMMIT
    assert info["parent_commit"] == audit.START_HEAD
    assert info["files_committed"] == [
        "SELECTION_PROTOCOL.ko.md",
        "candidate_pool_ledger.tsv",
        "pre_registration.json",
    ]
    assert info["sha256"]["pre_registration.json"] == audit.PRE_REGISTRATION_SHA256
    with pytest.raises(audit.AuditError):
        audit.verify_pre_registration_commit(expected_pre_sha="0" * 64)


def test_old_baselines_preserved() -> None:
    result = audit.verify_prior_baselines()
    assert result["preserved"] is True
    assert result["legacy_panel_count"] == 31
    assert result["legacy_pass_count"] == 27
    assert result["legacy_fail_count"] == 4
    assert sorted(result["legacy_failed_pair_ids"]) == sorted(audit.EXPECTED_OLD31_FAILED)
    assert result["prior17"]["pass_count"] == 13
    assert sorted(result["prior17"]["failed_pair_ids"]) == sorted(
        audit.EXPECTED_PRIOR17_FAILED
    )
    assert result["m55"]["pass_count"] == 15
    assert sorted(result["m55"]["failed_pair_ids"]) == sorted(audit.EXPECTED_M55_FAILED)
    assert result["m55"]["ambiguity_structural_pair_count"] == 1
    assert result["m55"]["ambiguity_ligand_pair_count"] == 2


def test_classifier_and_selected_site_rule_match_frozen_evaluation(pre_reg: dict) -> None:
    assert (
        audit._classify_position_call(0, True, 0.0) == "NONCONTACT_CANDIDATE_CHAIN"
    )
    assert (
        audit._classify_position_call(1, True, 0.50)
        == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    )
    assert (
        audit._classify_position_call(1, True, 0.20)
        == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    )
    assert (
        audit._classify_position_call(1, True, 0.199999)
        == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    )
    assert (
        audit._classify_position_call(1, False, 0.50)
        == "INDETERMINATE_WEAK_DOMAIN_POCKET"
    )
    assert (
        audit._classify_position_call(1, False, 0.0)
        == "WEAK_DOMAIN_NO_POCKET_SUPPORT"
    )
    for row in pre_reg["panel_roster"]:
        selected, counts = audit._derive_selected_sites(pre_reg, row)
        expected, expected_counts, _, _ = audit.s4._derive_selected_sites(pre_reg, row)
        assert selected == expected
        assert counts == expected_counts
        assert len(selected) == row["query_site_count"] * row["reference_site_count"]


def test_committed_evidence_verifies_by_independent_recomputation() -> None:
    result = audit.verify_only(check_provenance=False)
    assert result["verified"] is True
    assert result["panel_id"] == audit.PANEL_ID
    assert result["pair_count"] == 8
    assert result["position_count"] == 88
    assert result["overall"]["denominator"] == 8
    assert result["overall"]["gate_pass_count"] == 6
    assert result["overall"]["exact_label_matches"] == 4
    assert result["overall"]["abstention_count"] == 4
    assert result["overall"]["failed_pair_ids"] == ["M56_A02", "M56_N01"]
    ambiguity = result["ambiguity_summary"]
    assert ambiguity["registered_ambiguity_pair_count"] == 3
    assert ambiguity["independent_structural_pair_count"] == 3
    assert ambiguity["independent_target_group_count"] == 3
    assert ambiguity["observed_ambiguity_pair_count"] == 4

    for p in audit.EVIDENCE_DIR.iterdir():
        if p.is_file() and p.suffix == ".json":
            assert p.stat().st_size < 2 * 1024 * 1024
    for name in audit.REQUIRED_EVIDENCE_FILES:
        assert (audit.EVIDENCE_DIR / name).is_file()
    contract = json.loads(
        (audit.EVIDENCE_DIR / "w3_column_contract.json").read_text(encoding="utf-8")
    )
    assert contract["panel_id"] == audit.PANEL_ID
    assert contract["pre_registration_commit"] == audit.PRE_REGISTRATION_COMMIT
    assert contract["new_panel_dimensions"]["pairs"] == 8
    assert contract["new_panel_dimensions"]["ambiguity_independent_structural_pairs"] == 3


def test_ambiguity_analysis_preserves_independence_and_failures() -> None:
    analysis = json.loads(
        (audit.EVIDENCE_DIR / "ambiguity_failure_analysis.json").read_text(
            encoding="utf-8"
        )
    )
    assert analysis["panel_id"] == audit.PANEL_ID
    assert analysis["registered_ambiguity_pair_count"] == 3
    assert analysis["independent_structural_pair_count"] == 3
    assert analysis["independent_target_group_count"] == 3
    assert analysis["ambiguity_pairs_share_structural_pair"] is False
    assert analysis["ambiguity_pairs_share_target_group"] is False
    assert analysis["observed_ambiguity_pair_count"] == 4
    assert analysis["selected_ambiguous_combo_count"] == 68
    assert analysis["prior_m55_ambiguity_preserved"]["structural_pair_count"] == 1
    assert analysis["prior_m55_ambiguity_preserved"]["shared_structural_pair"] == "4LUF--4LUH"
    assert analysis["prior_m55_ambiguity_preserved"]["pair_ids"] == [
        "M55_A01",
        "M55_A02",
    ]
    outcomes = {r["pair_id"]: r for r in analysis["pair_analyses"]}
    assert outcomes["M56_A01"]["outcome_class"] == "pre_registered_ambiguity_retained"
    assert (
        outcomes["M56_A02"]["outcome_class"]
        == "pre_registered_ambiguity_collapsed_stable"
    )
    assert outcomes["M56_A03"]["outcome_class"] == "pre_registered_ambiguity_retained"
    assert outcomes["M56_P01"]["outcome_class"] == "pre_registered_label_mismatch"
    assert outcomes["M56_P02"]["outcome_class"] == "pre_registered_label_mismatch"
    assert outcomes["M56_N01"]["outcome_class"] == "pre_registered_label_mismatch"


def test_completeness_guard_rejects_missing_duplicate_and_count_tamper() -> None:
    pre_reg = audit.load_pre_registration()
    pair_rows = audit.read_tsv_strict(
        audit.PAIR_RESULTS_PATH, audit.PAIR_RESULT_COLUMNS
    )
    pos_rows = audit.read_tsv_strict(
        audit.POSITION_RESULTS_PATH, audit.POSITION_RESULT_COLUMNS
    )
    ok = audit.verify_pair_and_position_completeness(pre_reg, pair_rows, pos_rows)
    assert ok["pair_count"] == 8
    assert ok["position_count"] == 88
    with pytest.raises(audit.AuditError):
        audit.verify_pair_and_position_completeness(pre_reg, pair_rows, pos_rows[:-1])
    with pytest.raises(audit.AuditError):
        audit.verify_pair_and_position_completeness(
            pre_reg, pair_rows, [*pos_rows, pos_rows[0]]
        )
    tampered = [dict(r) for r in pair_rows]
    tampered[0]["site_combinations_evaluated"] = "1"
    with pytest.raises(audit.AuditError):
        audit.verify_pair_and_position_completeness(pre_reg, tampered, pos_rows)


def test_manifest_tamper_and_extra_file_detection(tmp_path: Path) -> None:
    copied = tmp_path / "evidence"
    shutil.copytree(audit.EVIDENCE_DIR, copied)
    assert audit.verify_manifest(copied)["verified"] is True

    target = copied / "pair_results.tsv"
    target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(audit.AuditError):
        audit.verify_manifest(copied)

    shutil.rmtree(copied)
    shutil.copytree(audit.EVIDENCE_DIR, copied)
    (copied / "unexpected_extra.txt").write_text("extra", encoding="utf-8")
    with pytest.raises(audit.AuditError):
        audit.verify_manifest(copied)


def test_recomputation_rejects_remanifested_result_tamper(tmp_path: Path) -> None:
    copied = tmp_path / "evidence"
    shutil.copytree(audit.EVIDENCE_DIR, copied)
    pair_rows = audit.read_tsv_strict(
        copied / "pair_results.tsv", audit.PAIR_RESULT_COLUMNS
    )
    target = next(r for r in pair_rows if r["pair_id"] == "M56_N01")
    target["gate_pass"] = "True"
    audit.write_tsv(
        copied / "pair_results.tsv", pair_rows, audit.PAIR_RESULT_COLUMNS
    )
    audit.write_manifest(copied)
    with pytest.raises(audit.AuditError):
        audit.verify_only(copied, check_provenance=False)


def test_cli_verify_pre_registration_and_relocated_evidence(tmp_path: Path) -> None:
    module = (
        ROOT
        / "benchmarks/docking_search_v2/"
        "step11_stage2_5_6_w2_independent_ambiguity_panel.py"
    )
    pre_proc = subprocess.run(
        [sys.executable, "-B", str(module), "verify-pre-registration"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert pre_proc.returncode == 0, pre_proc.stderr
    pre_payload = json.loads(pre_proc.stdout)
    assert pre_payload["verified"] is True
    assert pre_payload["pre_registration_commit"] == audit.PRE_REGISTRATION_COMMIT

    copied = tmp_path / "evidence"
    shutil.copytree(audit.EVIDENCE_DIR, copied)
    verify_proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(module),
            "verify-only",
            "--no-provenance",
            "--evidence-dir",
            str(copied),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert verify_proc.returncode == 0, verify_proc.stderr
    payload = json.loads(verify_proc.stdout)
    assert payload["verified"] is True
    assert payload["overall"]["gate_pass_count"] == 6


@pytest.mark.skipif(
    not (audit.CANDIDATE_CIF_DIR.is_dir() and audit.CANDIDATE_CIF_OLD_DIR.is_dir()),
    reason="local candidate CIF cache is absent",
)
def test_candidate_cif_verification_and_relocated_cache(tmp_path: Path) -> None:
    pre_reg = audit.load_pre_registration()
    selected = audit.verify_candidate_cifs(pre_reg, verify_all_pool=False)
    assert selected == {
        "verified": True,
        "cif_count": 16,
        "scope": "selected_panel_only",
    }
    assert audit.verify_candidate_cifs(pre_reg)["cif_count"] == 82

    relocated_cif = tmp_path / "candidate_cif"
    relocated_old = tmp_path / "candidate_cif_old"
    relocated_cif.mkdir()
    relocated_old.mkdir()
    for src_dir, dst_dir in (
        (audit.CANDIDATE_CIF_DIR, relocated_cif),
        (audit.CANDIDATE_CIF_OLD_DIR, relocated_old),
    ):
        for src in src_dir.glob("*.cif.gz"):
            (dst_dir / src.name).symlink_to(src)
    relocated = audit.verify_candidate_cifs(pre_reg, candidate_dir=relocated_cif)
    assert relocated["cif_count"] == 82
