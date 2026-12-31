"""Portable tests for the Stage 2.5.2 W2 control/P1 follow-up audit.

Committed evidence invariants and deterministic helper rules are checked
without private molecular caches.  Cache-backed coordinate provenance checks
skip when the local caches are absent.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / "benchmarks" / "docking_search_v2"
sys.path.insert(0, str(B))
try:
    import step11_stage2_5_2_w2_pocket_audit as audit
finally:
    sys.path.pop(0)

E = audit.EVIDENCE_DIR
PRE = E / "pre_registration.json"
SUMMARY = E / "pocket_audit_summary.json"
MANIFEST = E / "sha256_manifest.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def test_pre_registration_locked_and_non_sealing_guard(monkeypatch, tmp_path):
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        patch_hardcoded_locked_v1_path,
    )

    assert _sha256(PRE) == audit.PRE_REG_SHA
    info = audit.verify_pre_registration()
    pre = info["payload"]
    assert info["file"]["sha256"] == audit.PRE_REG_SHA
    assert pre["schema_id"] == "betelgeuze.step11_stage2_5_2_w2_followup_preregistration/1.0.0"
    assert pre["new_control_panel_rule"]["evaluation_denominator"] == {
        "pairs": 9,
        "unique_control_pdbs": 18,
        "success_denominator": 9,
        "by_group": {
            "positive_homolog": 4,
            "nonhomolog_negative": 3,
            "domain_matched_pocket_discordant_negative": 2,
        },
    }
    iso_vault = make_isolated_pre_sealing_vault(tmp_path)
    patch_hardcoded_locked_v1_path(monkeypatch, audit.old, iso_vault / "locked_v1")
    guard = audit.non_sealing_guard()
    assert guard["vault_sealed"] is False
    assert guard["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guard["G4_STATUS"] == "BLOCKED"
    assert guard["G6_STATUS"] == "BLOCKED"
    assert guard["locked_v1_exists"] is False
    assert all(not value for value in guard["claim_flags"].values())
    assert guard["central_approval_artifact_issued"] is False
    assert guard["stage252_w2_evidence_only"] is True


def test_frozen_baseline_hashes_and_fresh_panel_disjointness():
    pre = _json(PRE)
    baseline = audit.verify_frozen_baseline()
    assert baseline["counts"] == pre["baseline_freeze"]["frozen_baseline_counts"]
    assert baseline["counts"]["old13_panel_pass"] == 11
    assert baseline["counts"]["new9_panel_pass"] == 8
    assert baseline["counts"]["combined22_pass"] == 19
    assert baseline["counts"]["unresolved_cases"] == 47
    assert baseline["counts"]["clusters"] == 53
    assert len(baseline["old_rows"]) == 13
    assert len(baseline["new_rows"]) == 9
    assert len(baseline["updated_cases"]) == 97
    assert len(baseline["updated_hits"]) == 431
    assert len(baseline["alternative_hits"]) == 7233
    assert len(baseline["updated_clusters"]) == 53

    disjoint = audit.verify_fresh_panel_disjointness(pre)
    assert disjoint["all_disjoint"] is True
    assert disjoint["overlap"] == []
    assert len(disjoint["fresh_pdbs"]) == 18
    assert set(disjoint["control_cif_sha256"]) == set(disjoint["fresh_pdbs"])
    assert {"1CIM", "2WEJ", "1HA2", "2BXM"}.issubset(disjoint["control_cif_sha256"])


def test_fresh_panel_manifest_hashes_and_planned_outputs():
    pre = _json(PRE)
    manifest = _json(MANIFEST)
    assert manifest["schema_id"] == "stage11_stage2_5_2_w2_sha256_manifest_v1"
    assert manifest["self_excluded"] == "sha256_manifest.json"
    planned = set(pre["outputs"])
    present = {p.name for p in E.iterdir() if p.is_file()}
    assert planned == present
    assert len(present) == 16
    assert sum(p.stat().st_size for p in E.iterdir() if p.is_file()) < 2 * 1024 * 1024

    files = manifest["files"]
    committed = [f for f in files if f["role"] == "committed_evidence"]
    assert len(committed) == 15
    for entry in files:
        if entry["role"] in ("committed_evidence", "frozen_repo_input"):
            path = ROOT / entry["path"]
            assert path.exists(), entry["path"]
            assert _sha256(path) == entry["sha256"], entry["path"]
            assert path.stat().st_size == entry["bytes"], entry["path"]
        elif entry["role"] == "fresh_control_cif" and Path(entry["path"]).exists():
            assert _sha256(Path(entry["path"])) == entry["sha256"]
    alt_entries = manifest["frozen_alternative_cif_inputs"]
    assert len(alt_entries) == 2179
    assert manifest["notes"]
    if Path(alt_entries[0]["path"]).exists():
        first = alt_entries[0]
        assert _sha256(Path(first["path"])) == first["sha256"]

    spec = (E / "CONTROL_TABLE_SPEC.ko.md").read_text(encoding="utf-8")
    for token in ("81cc49164", "7d2fb5d5c", "c955b38a1", "stage2_5_old13",
                  "stage2_5_1_new9", "stage2_5_2_fresh9", "source_commit"):
        assert token in spec
    report = (E / "REPORT.ko.md").read_text(encoding="utf-8")
    assert "28 passed" in report
    assert "All checks passed" in report


def test_control_registry_and_denominators_preserve_panel_boundaries():
    rows = _tsv(E / "control_registry.tsv")
    assert len(rows) == 22
    panels = Counter(r["panel_id"] for r in rows)
    assert panels == {"stage2_5_old13": 13, "stage2_5_1_new9": 9}
    assert len({r["control_uid"] for r in rows}) == 22
    assert all(r["control_uid"] == f"{r['panel_id']}::{r['pair_id']}" for r in rows)
    failed = sorted(r["pair_id"] for r in rows if r["gate_pass"] == "0")
    assert failed == ["N_10", "P_02", "P_03"]
    assert sum(1 for r in rows if r["gate_pass"] == "1") == 19
    assert all(r["source_commit"] in {"81cc49164", "7d2fb5d5c"} for r in rows)

    new_rows = _tsv(E / "new_control_results.tsv")
    assert [r["pair_id"] for r in new_rows] == [
        "P_12", "P_13", "P_14", "P_15", "N_12", "N_13", "N_14", "N_15", "N_16"
    ]
    failed_new = [r for r in new_rows if r["gate_pass"] == "0"]
    assert [r["pair_id"] for r in failed_new] == ["N_15"]
    assert failed_new[0]["observed_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert failed_new[0]["expected_match"] == "0"
    assert all(r["panel_id"] == "stage2_5_2_fresh9" for r in new_rows)

    denoms = _json(E / "control_panel_denominators.json")
    assert denoms["fixed_denominators"]["old13_total_pairs"] == 13
    assert denoms["fixed_denominators"]["new9_total_pairs"] == 9
    assert denoms["fixed_denominators"]["fresh_stage252_total_pairs"] == 9
    assert denoms["fixed_denominators"]["all_panels_combined_total_pairs"] == 31
    assert denoms["combinations"]["old13_plus_new9_plus_fresh9"] == {
        "fail_pairs": 4,
        "note": "all 31 pairs retained; never drop failing pair; combine only with explicit panel labels",
        "pass_pairs": 27,
        "total_pairs": 31,
    }
    assert denoms["panels"]["stage2_5_2_fresh9"]["fail_pair_ids"] == ["N_15"]


def test_gate_rules_and_fresh_failure_analysis_are_strict():
    assert audit.fresh_control_gate("positive_homolog", "SUPPORTED_DOMAIN_POCKET_OVERLAP")
    assert not audit.fresh_control_gate("positive_homolog", "PARTIAL_DOMAIN_POCKET_OVERLAP")
    assert audit.fresh_control_gate("nonhomolog_negative", "NO_DOMAIN_HIT")
    assert not audit.fresh_control_gate(
        "nonhomolog_negative", "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    )
    assert audit.fresh_control_gate(
        "domain_matched_pocket_discordant_negative",
        "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    )
    assert not audit.fresh_pair_success(
        "domain_matched_pocket_discordant_negative",
        "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    )
    assert "strict" in audit.control_gate_rule("nonhomolog_negative")
    with pytest.raises(audit.AuditError):
        audit.fresh_control_gate("unknown_group", "NO_DOMAIN_HIT")

    # Committed TSV rows carry string booleans; failure analysis must handle them.
    rows = _tsv(E / "new_control_results.tsv")
    analysis = audit.fresh_failure_analysis(rows)
    assert analysis["n_failed"] == 1
    assert analysis["failed_pair_ids"] == ["N_15"]
    item = analysis["failures"][0]
    assert item["pair_id"] == "N_15"
    assert item["group"] == "domain_matched_pocket_discordant_negative"
    assert item["expected_primary_call"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    assert item["observed_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert item["expected_match"] is False
    assert item["gate_pass"] is False
    assert item["primary_pocket_overlap"] == pytest.approx(0.5147058823529411)
    assert item["overlap_above_supported_threshold"] is True
    assert item["overlap_margin_above_supported_threshold"] == pytest.approx(
        0.014706, abs=2e-5
    )
    assert item["ca_rmsd_angstrom"] == pytest.approx(0.28900009550891337)
    assert int(item["n_both_contact"]) == 7
    assert "do not tune thresholds" in analysis["failure_policy"]

    summary = _json(SUMMARY)["fresh_control_summary"]
    assert summary["panel_gate_pass"] is False
    assert summary["pass_pairs"] == 8
    assert summary["total_pairs"] == 9
    assert summary["failing_pair_ids"] == ["N_15"]
    assert summary["failure_analysis"]["n_failed"] == 1
    exact_failure = summary["failure_analysis"]["failures"][0]
    assert exact_failure["overlap_margin_above_supported_threshold"] == pytest.approx(
        0.014705882352941124
    )


def test_diagnostics_reproduce_frozen_failures_from_actual_coordinates():
    diag = _json(E / "p02_p03_diagnostics.json")
    assert diag["all_numeric_and_call_reproductions_match"] is True
    assert diag["schema_id"] == "stage11_stage2_5_2_w2_diagnostics_v1"
    rows = {r["diagnostic_id"]: r for r in diag["rows"]}
    assert set(rows) == {"P_02_MTX_NAP", "P_02_MTX_FOL", "P_03_AQ4_AQ4", "N_10_NIL_MYR"}
    assert all(r["metrics_match_frozen"] is True for r in rows.values())
    for row in rows.values():
        assert len(row["query_cif_sha256"]) == 64
        assert len(row["reference_cif_sha256"]) == 64
    assert rows["P_02_MTX_NAP"]["query_cif_sha256"] == rows["P_02_MTX_FOL"]["query_cif_sha256"]
    assert rows["P_02_MTX_NAP"]["reference_cif_sha256"] == rows["P_02_MTX_FOL"]["reference_cif_sha256"]

    nap = rows["P_02_MTX_NAP"]
    fol = rows["P_02_MTX_FOL"]
    assert nap["observed_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert fol["observed_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert float(nap["primary_pocket_overlap"]) == pytest.approx(0.265873, abs=1e-5)
    assert float(fol["primary_pocket_overlap"]) == pytest.approx(0.872928, abs=1e-5)
    assert float(nap["ca_rmsd_angstrom"]) == pytest.approx(0.946281, abs=1e-5)
    assert nap["n_resolved_ca_pairs"] == 159
    assert nap["selected_reference_ligand_ccd"] == "NAP"
    assert fol["selected_reference_ligand_ccd"] == "FOL"

    p03 = rows["P_03_AQ4_AQ4"]
    assert p03["observed_call"] == "INDETERMINATE_WEAK_DOMAIN_POCKET"
    assert float(p03["ca_rmsd_angstrom"]) == pytest.approx(4.084668, abs=1e-5)
    assert float(p03["ca_rmsd_angstrom"]) > 4.0
    assert float(p03["primary_pocket_overlap"]) == pytest.approx(0.885350, abs=1e-5)
    assert p03["domain_structurally_supported"] is False

    n10 = rows["N_10_NIL_MYR"]
    assert n10["observed_call"] == "WEAK_DOMAIN_NO_POCKET_SUPPORT"
    assert float(n10["ca_rmsd_angstrom"]) == pytest.approx(5.028837, abs=1e-5)
    assert float(n10["primary_pocket_overlap"]) == 0.0
    assert "decision_criterion" in diag["cause_analysis"]["N_10"]["failure_domain"]
    assert "control_expectation" in diag["cause_analysis"]["P_02"]["failure_domain"]
    assert "boundary" in diag["cause_analysis"]["P_03"]["failure_domain"]


def test_classify_unresolved_cause_is_deterministic_and_fail_closed():
    def classify(**kw):
        return audit.classify_unresolved_cause(
            baseline_call=kw.get("baseline_call", "UNRESOLVED_DATA"),
            n_alternatives=kw.get("n_alternatives", 0),
            strict_selection_success=kw.get("strict_selection_success", 0),
            strict_resolved_calls=kw.get("strict_resolved_calls", 0),
            strict_reasons=kw.get("strict_reasons", []),
            tolerant_resolved_calls=kw.get("tolerant_resolved_calls", 0),
        )[0]

    assert classify(n_alternatives=0) == "NO_ALTERNATIVE_PDB"
    assert (
        classify(
            baseline_call="WEAK_DOMAIN_NO_POCKET_SUPPORT", n_alternatives=0
        )
        == "DOMAIN_WEAK_OR_STRUCTURAL"
    )
    assert (
        classify(
            baseline_call="DOMAIN_ALIGNED_NO_POCKET_OVERLAP", n_alternatives=0
        )
        == "POCKET_DISCORDANT"
    )
    assert (
        classify(baseline_call="NONCONTACT_CANDIDATE_CHAIN", n_alternatives=0)
        == "OTHER_DOCUMENTED"
    )
    assert (
        classify(
            n_alternatives=3,
            strict_selection_success=0,
            strict_reasons=["no_prior_chain_matches_reference_full_sequence"],
        )
        == "STRICT_CHAIN_MAPPING_FAILED"
    )
    assert (
        classify(
            n_alternatives=3,
            strict_selection_success=0,
            strict_reasons=["no_target_candidate_ligand_found"],
        )
        == "STRICT_LIGAND_UNAVAILABLE"
    )
    assert (
        classify(
            n_alternatives=3,
            strict_selection_success=1,
            strict_resolved_calls=0,
        )
        == "MISSING_OR_AMBIGUOUS_COORDINATES"
    )
    assert (
        classify(
            n_alternatives=3,
            strict_selection_success=1,
            strict_resolved_calls=1,
            tolerant_resolved_calls=2,
        )
        == "OTHER_DOCUMENTED"
    )


def test_p1_roster_causes_transitions_clusters_and_sensitivity():
    summary = _json(SUMMARY)
    assert summary["status"] == "READY_FOR_CENTRAL_REVIEW"
    assert summary["central_acceptance_separate"] is True
    assert summary["central_approval_artifact_issued"] is False
    p1 = summary["p1_unresolved47"]
    assert p1["roster_count"] == 47
    assert p1["hit_count"] == 166
    assert p1["cluster_rows"] == 53
    assert p1["clusters_changed"] == 0
    assert p1["representative_calls_after"] == {
        "EVALUATED_NO_SUPPORTED_OVERLAP": 33,
        "INDETERMINATE_OVERLAP": 10,
        "SUPPORTED_OVERLAP": 7,
        "UNRESOLVED": 47,
    }
    expected_causes = {
        "DOMAIN_WEAK_OR_STRUCTURAL": 78,
        "MISSING_OR_AMBIGUOUS_COORDINATES": 1,
        "NO_ALTERNATIVE_PDB": 12,
        "OTHER_DOCUMENTED": 1,
        "POCKET_DISCORDANT": 14,
        "STRICT_CHAIN_MAPPING_FAILED": 60,
    }
    assert p1["cause_counts"] == expected_causes

    roster = _tsv(E / "unresolved47_roster.tsv")
    assert len(roster) == 47
    assert len({r["pdb_id"] for r in roster}) == 47
    assert all(r["updated_case_call"] == "UNRESOLVED" for r in roster)
    assert all(r["baseline_case_call"] == "UNRESOLVED" for r in roster)

    causes = _tsv(E / "p1_cause_audit.tsv")
    assert len(causes) == 166
    assert Counter(r["primary_cause_category"] for r in causes) == Counter(expected_causes)
    assert all(r["new_confirmable_under_strict_rule"] == "0" for r in causes)
    assert all(r["tolerant_role"] == "SENSITIVITY_ONLY_NEVER_PRIMARY" for r in causes)
    assert all(r["strict_primary_role"] == "PRIMARY_UNCHANGED" for r in causes)

    transitions = _tsv(E / "p1_case_transitions.tsv")
    assert len(transitions) == 97
    assert all(r["stage252_changed_from_updated"] == "0" for r in transitions)
    stage252 = Counter(r["stage252_case_call"] for r in transitions)
    assert stage252 == Counter(
        {
            "EVALUATED_NO_SUPPORTED_OVERLAP": 33,
            "INDETERMINATE_OVERLAP": 10,
            "SUPPORTED_OVERLAP": 7,
            "UNRESOLVED": 47,
        }
    )
    assert all(
        r["transition_updated_to_stage252"] == f"{r['updated_case_call']}->{r['stage252_case_call']}"
        for r in transitions
    )
    matrix = p1["transition_matrix"]
    assert set(matrix) == set(audit.CASE_CALLS)
    assert sum(sum(row.values()) for row in matrix.values()) == 97
    for call, count in stage252.items():
        assert matrix[call][call] == count
        assert sum(matrix[call].values()) == count
    assert p1["transition_matrix_stage251_to_stage252"] == matrix
    assert p1["stage251_case_call_counts"] == dict(stage252)
    assert p1["stage252_case_call_counts"] == dict(stage252)
    historical = p1["transition_matrix_baseline_to_stage251"]
    assert sum(sum(row.values()) for row in historical.values()) == 97
    assert Counter(
        {call: sum(row[call] for row in historical.values()) for call in audit.CASE_CALLS}
    ) == Counter(
        {
            "EVALUATED_NO_SUPPORTED_OVERLAP": 33,
            "INDETERMINATE_OVERLAP": 10,
            "SUPPORTED_OVERLAP": 7,
            "UNRESOLVED": 47,
        }
    )
    assert p1["transition_matrix_baseline_to_stage252"] == historical

    clusters = _tsv(E / "p1_cluster_impact.tsv")
    assert len(clusters) == 53
    assert all(r["stage252_changed_from_representative"] == "0" for r in clusters)
    for row in clusters:
        for call in (
            "supported",
            "indeterminate",
            "unresolved",
            "evaluated_no_supported",
        ):
            assert row[f"stage252_n_{call}_cases"] == row[f"representative_n_{call}_cases"]

    sens = _json(E / "p1_sensitivity_summary.json")
    assert p1["sensitivity"]["not_primary"] is True
    assert "No tolerant mapping is substituted" in sens["scope_note"]
    assert sens["strict"]["selection_success_rows_unresolved47"] == 1
    assert sens["strict"]["resolved_rows_unresolved47"] == 0
    assert sens["strict"]["new_confirmable_cases"] == 0
    assert sens["strict"]["selection_success_rows_all"] == 64
    assert sens["strict"]["resolved_rows_all"] == 63
    assert sens["denominators"]["unresolved47_alt_rows"] == 4848
    assert sens["denominators"]["unresolved47_alt_pdbs"] == 1588
    assert {x["pdb_id"] for x in sens["tolerant"]["examples"]} == {
        "6MYO", "6HLP", "9H04", "9H06"
    }
    assert len(sens["selected_alt_rows_named"]) == 10
    mapping = sens["mapping_verification"]
    assert mapping["mismatch_count"] == 0
    assert mapping["parse_failures"] == []
    assert mapping["rows_checked"] == 4848
    assert mapping["unique_pdbs_verified"] == 1588
    assert mapping["unique_reference_alt_pairs"] == 1944


def test_optional_cache_backed_alt_mapping_provenance():
    cache = audit.WORK_ROOT_DEFAULT / "cache" / "alt_mapping_audit.json"
    if not cache.exists():
        pytest.skip("private Stage 2.5.1 alternative CIF cache unavailable")
    audit_cache = _json(cache)
    assert audit_cache["schema_id"] == "stage252_alt_mapping_audit_v1"
    assert audit_cache["n_unique_pdbs"] == 1588
    assert audit_cache["n_reference_alt_pairs"] == 1944
    assert audit_cache["parse_failures"] == []
    assert all(item.get("sha_ok") for item in audit_cache["results_by_pdb"].values())
    summary_mapping = _json(SUMMARY)["p1_unresolved47"]["mapping_verification"]
    assert summary_mapping["mismatch_count"] == 0
    assert summary_mapping["all_selected_evidence_match"] is True


def test_report_documents_honest_failures_and_boundaries():
    report = (E / "REPORT.ko.md").read_text(encoding="utf-8")
    assert "READY_FOR_CENTRAL_REVIEW" in report
    assert "중앙 승인 증적이 아닙니다" in report
    assert "11/13" in report and "8/9" in report and "19/22" in report
    assert "panel_gate_pass=False" in report
    assert "N_15" in report and "0.514706" in report and "0.289000" in report
    assert "4.084668" in report and "0.084668" in report
    assert "5.028837" in report
    assert "7 SUPPORTED / 10 INDETERMINATE / 47 UNRESOLVED / 33 EVALUATED" in report
    assert "임계값/리간드/대조군/기대값을 사후 조정하지 않았다" in report
    assert "중앙 승인 산출물 미발급" in report
    spec = (E / "CONTROL_TABLE_SPEC.ko.md").read_text(encoding="utf-8")
    assert "control_registry.tsv" in spec
    assert "gate_pass" in spec and "expected_match" in spec
    assert "denominator" in spec.lower() or "분모" in spec


def test_zero_torch_import_without_loading_models(tmp_path):
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        subprocess_locked_v1_redirect_snippet,
    )

    iso_vault = make_isolated_pre_sealing_vault(tmp_path)
    redirect = subprocess_locked_v1_redirect_snippet("a.old", iso_vault / "locked_v1")
    code = (
        "import sys; "
        "sys.modules['torch'] = None; "
        f"sys.path.insert(0, {str(B)!r}); "
        "import step11_stage2_5_2_w2_pocket_audit as a; "
        f"{redirect}"
        "assert a.non_sealing_guard()['vault_sealed'] is False; "
        "print('ZERO_TORCH_IMPORT_OK')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "ZERO_TORCH_IMPORT_OK" in proc.stdout
