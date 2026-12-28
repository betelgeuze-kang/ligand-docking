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

import step11_stage2_5_5_w2_independent_panel_and_ambiguity as audit  # noqa: E402


@pytest.fixture(scope="module")
def pre_reg() -> dict:
    return audit.load_pre_registration()


def test_zero_torch_import() -> None:
    code = (
        "import sys; sys.modules['torch'] = None; "
        "sys.path.insert(0, 'benchmarks/docking_search_v2'); "
        "import step11_stage2_5_5_w2_independent_panel_and_ambiguity as a; "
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
    assert len(pre_reg["panel_roster"]) == 17
    selected_pdbs = {
        p
        for row in pre_reg["panel_roster"]
        for p in (row["query_pdb"], row["reference_pdb"])
    }
    assert len(selected_pdbs) == 21
    combos = sum(
        int(r["query_site_count"]) * int(r["reference_site_count"])
        for r in pre_reg["panel_roster"]
    )
    assert combos == 134
    indep = pre_reg["independence_audit"]
    for key in (
        "old31_pdb_overlap",
        "prior17_panel_pdb_overlap",
        "domain_review_97_pdb_overlap",
        "strict277_pdb_overlap",
        "all573_pdb_overlap",
        "prior_alt_pdb_overlap",
        "prior_local_cif_pdb_overlap",
    ):
        assert indep[key] == []
    for pdb in selected_pdbs:
        row = pre_reg["sequence_overlap_audit"][pdb]
        assert row["prior_reference_fasta_exact_matches"] is False
        assert row["old31_control_exact_match_count"] == 0
        assert row["old31_control_exact_matches"] == []
        assert row["prior_alt_query_hash_exact_match"] is False
        assert row["prior_alt_reference_hash_exact_match"] is False

    tampered = copy.deepcopy(pre_reg)
    tampered["sequence_overlap_audit"][sorted(selected_pdbs)[0]][
        "old31_control_exact_match_count"
    ] = 1
    with pytest.raises(audit.AuditError, match="old31 control sequence"):
        audit.verify_pre_registration(tampered)

    tampered = copy.deepcopy(pre_reg)
    tampered["panel_roster"][0]["expected_primary_call"] = "MADE_UP"
    with pytest.raises(audit.AuditError, match="invalid expected_primary_call"):
        audit.verify_pre_registration(tampered)


def test_old_baseline_preserved() -> None:
    result = audit.verify_old_baseline_preserved()
    assert result["preserved"] is True
    assert result["old31"]["legacy_pass_count"] == 27
    assert result["old31"]["legacy_fail_count"] == 4
    assert result["prior17"]["pass_count"] == 13
    assert result["prior17"]["failed_pair_ids"] == sorted(
        audit.EXPECTED_PRIOR17_FAILED
    )


def test_selection_derivation_matches_frozen_site_rule(pre_reg: dict) -> None:
    by_id = {row["pair_id"]: row for row in pre_reg["panel_roster"]}
    # Multiple sites with exactly one annotated site each: only annotated sites.
    u01 = by_id["M55_U01"]
    selected, counts = audit._derive_selected_sites(pre_reg, u01)
    assert counts == {"query": 1, "reference": 1}
    assert len(selected) == 1
    qkey, rkey = next(iter(selected))
    assert qkey == "4LUF|0|A|K|SIN|610||blank"
    assert rkey == "4LUH|0|A|D|SIN|603||blank"

    # Zero/multiple annotations: all physical sites are primary-selected.
    n03 = by_id["M55_N03"]
    selected, counts = audit._derive_selected_sites(pre_reg, n03)
    assert counts == {"query": 2, "reference": 4}
    assert len(selected) == 8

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


def test_ambiguity_failure_analysis_is_reproducible() -> None:
    measured = audit.build_ambiguity_failure_analysis()
    committed = json.loads(
        (audit.EVIDENCE_DIR / "ambiguity_failure_analysis.json").read_text(
            encoding="utf-8"
        )
    )
    assert measured == committed
    assert measured["schema_id"] == audit.AMBIGUITY_SCHEMA_ID
    assert set(measured["pairs"]) == {"A_01", "A_02"}
    for row in measured["pairs"].values():
        assert row["observed_primary_label"] == "WEAK_DOMAIN_NO_POCKET_SUPPORT"
        assert row["observed_status"] == "OK_MULTI_POSITION_STABLE"
        assert row["expected_primary_call"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"


def test_completeness_guard_rejects_missing_or_extra_positions(pre_reg: dict) -> None:
    pair_rows = audit.s4.read_tsv_strict(
        audit.EVIDENCE_DIR / "pair_results.tsv", audit.PAIR_RESULT_COLUMNS
    )
    pos_rows = audit.s4.read_tsv_strict(
        audit.EVIDENCE_DIR / "position_results.tsv", audit.POSITION_RESULT_COLUMNS
    )
    audit.verify_pair_and_position_completeness(pre_reg, pair_rows, pos_rows)
    with pytest.raises(audit.AuditError, match="position site-pair set mismatch"):
        audit.verify_pair_and_position_completeness(pre_reg, pair_rows, pos_rows[:-1])
    tampered = [dict(r) for r in pair_rows]
    tampered[0]["site_combinations_evaluated"] = "1"
    with pytest.raises(audit.AuditError, match="site_combinations_evaluated mismatch"):
        audit.verify_pair_and_position_completeness(pre_reg, tampered, pos_rows)


def test_manifest_tamper_and_extra_file_detection(tmp_path: Path) -> None:
    copied = tmp_path / "evidence"
    shutil.copytree(audit.EVIDENCE_DIR, copied)
    verify = audit.verify_sha256_manifest(copied)
    assert verify["verified"] is True

    # Tampering any listed file must be rejected.
    target = copied / "pair_results.tsv"
    target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(audit.AuditError, match="manifest SHA mismatch"):
        audit.verify_sha256_manifest(copied)

    # Rebuilding the manifest catches the content change in a fresh copy.
    shutil.rmtree(copied)
    shutil.copytree(audit.EVIDENCE_DIR, copied)
    (copied / "unexpected_extra.txt").write_text("extra", encoding="utf-8")
    with pytest.raises(audit.AuditError, match="unlisted evidence files present"):
        audit.verify_sha256_manifest(copied)


@pytest.mark.skipif(
    not (audit.EVIDENCE_DIR / "sha256_manifest.json").exists(),
    reason="Stage 2.5.5 evidence not generated in this checkout",
)
def test_committed_evidence_manifest_and_schema() -> None:
    audit.verify_sha256_manifest(audit.EVIDENCE_DIR)
    summary = json.loads(
        (audit.EVIDENCE_DIR / "panel_summary.json").read_text(encoding="utf-8")
    )
    assert summary["schema_id"] == audit.SCHEMA_ID
    assert summary["panel_id"] == audit.PANEL_ID
    assert summary["overall"]["denominator"] == 17
    assert summary["overall"]["pass_count"] == 15
    assert summary["overall"]["failed_pair_ids"] == ["M55_U01", "M55_N03"]
    assert summary["legacy_baseline"]["preserved"] is True
    for name in (
        "pre_registration.json",
        "SELECTION_PROTOCOL.ko.md",
        "independence_audit.tsv",
        "candidate_position_ledger.tsv",
        "pair_results.tsv",
        "position_results.tsv",
        "ambiguity_failure_analysis.json",
        "w3_column_contract.json",
        "w3_column_contract.md",
        "REPORT.ko.md",
        "sha256_manifest.json",
    ):
        assert (audit.EVIDENCE_DIR / name).is_file(), name


@pytest.mark.skipif(
    not (audit.EVIDENCE_DIR / "sha256_manifest.json").exists()
    or not audit.s4.old.MMSEQS_BIN.exists(),
    reason="local Stage 2.5.5 evidence/cache or pinned MMseqs2 binary absent",
)
def test_verify_only_semantic_recomputation() -> None:
    result = audit.verify_only(audit.EVIDENCE_DIR)
    assert result["verified"] is True
    assert result["provenance"]["git_verified"] is True
    assert result["completeness"]["all_pairs_present"] is True
    assert result["completeness"]["all_positions_present"] is True


@pytest.mark.skipif(
    not (audit.EVIDENCE_DIR / "sha256_manifest.json").exists()
    or not audit.s4.old.MMSEQS_BIN.exists(),
    reason="local Stage 2.5.5 evidence/cache or pinned MMseqs2 binary absent",
)
def test_verify_only_detects_rehashed_summary_tamper(tmp_path: Path) -> None:
    copied = tmp_path / "evidence"
    shutil.copytree(audit.EVIDENCE_DIR, copied)
    summary_path = copied / "panel_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["overall"]["pass_count"] = 16
    summary_path.write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    audit.build_sha256_manifest(copied)
    with pytest.raises(audit.AuditError):
        audit.verify_only(copied, check_provenance=False)
