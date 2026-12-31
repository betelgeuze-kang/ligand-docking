"""Portable tests for the Stage 2.5.1 W2 follow-up audit.

Synthetic tests exercise deterministic mapping, role, and statistics rules
without reading private molecular caches or running MMseqs2.  Committed
evidence invariants are checked directly; optional cache-backed provenance
checks skip when the private input caches are absent.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / "benchmarks/docking_search_v2"
sys.path.insert(0, str(B))
try:
    import step11_stage2_5_1_w2_followup as audit
finally:
    sys.path.pop(0)

E = audit.EVIDENCE_DIR
PRE = E / "pre_registration.json"
SUMMARY = E / "followup_summary.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def test_pre_registration_and_non_sealing_guard_are_locked(monkeypatch, tmp_path):
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        patch_hardcoded_locked_v1_path,
    )

    assert _sha256(PRE) == audit.PRE_REG_SHA
    pre = _json(PRE)
    scope = pre["followup_scope"]
    assert scope["input_old_unresolved_rows"] == 210
    assert scope["unique_reference_hashes_in_unresolved_rows"] == 140
    assert scope["unique_query_reference_hash_pairs_in_unresolved_rows"] == 155
    alternatives = scope["alternative_prior_pdbs"]
    assert alternatives["n_unique_alt_pdb_ids"] == 2179
    assert alternatives["n_unresolved_rows_with_at_least_one_alternative"] == 191
    assert alternatives["n_unresolved_rows_without_alternative"] == 19
    assert alternatives["n_hit_instance_x_alt_pdb_pairs"] == 7233
    assert alternatives["n_unique_reference_x_alt_pdb_pairs"] == 3529
    assert alternatives["missing_alt_cif_count"] == 0
    panel = pre["control_panel_independent_v1"]
    assert len(panel["positive_homolog_pairs"]) == 5
    assert len(panel["nonhomolog_negative_pairs"]) == 2
    assert (
        len(panel["domain_matched_pocket_discordant_negative_pairs"]) == 2
    )
    assert len(panel["new_control_cif_sha256"]) == 18
    assert pre["outputs"]["planned_committed_files"] == list(
        audit.PLANNED_OUTPUT_FILES
    )
    iso_vault = make_isolated_pre_sealing_vault(tmp_path)
    patch_hardcoded_locked_v1_path(monkeypatch, audit.old, iso_vault / "locked_v1")
    guard = audit.non_sealing_guard()
    assert guard["vault_sealed"] is False
    assert guard["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guard["G4_STATUS"] == "BLOCKED"
    assert guard["G6_STATUS"] == "BLOCKED"
    assert guard["locked_v1_exists"] is False
    assert all(not value for value in guard["claim_flags"].values())


def test_verify_pre_registration_when_local_inputs_present():
    if not audit.OLD_CACHE_ROOT.exists():
        pytest.skip("private Stage 2.5 input cache unavailable")
    pre = audit.verify_pre_registration()
    assert pre["schema_id"] == audit.PRE_REG_SCHEMA
    assert pre["followup_scope"]["input_old_unresolved_rows"] == 210


def test_tolerant_mapping_is_sensitivity_only_and_strict_mapping_is_unchanged():
    full = (
        "MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQAPILSRVGDGTQDNLSGAEKAVQVKV"
        "KALPDAQFEVVHSLAKWKRQTLGQHDFSAGEGLYTHMKALRPDEDRLSPLHSVYVDQWDW"
        "ERVMGDGERQFSTLKSTVEAIWAGIKATEAAVSEEFGLAPFLPDQIHFVHSQELLSRYP"
        "DLDAKGRERAIAKDLGAVFLVGIGGKLSDGHRHDVRAPDYDDWSTPSELGHAGLNGDIL"
        "VWNPVLEDAFELSSMGIRVDADTLKHQLALTGDEDRLELEWHQALLRGEMPQTIGGGIG"
    )[:120]
    observed = full[:60]
    chain = SimpleNamespace(sequence=observed)
    strict = audit.old.map_chain_to_full(chain, full)
    tolerant = audit.map_chain_to_full_tolerant(chain, full)
    assert strict is not None and tolerant is not None
    assert strict.mapped_count == 60
    assert tolerant.mapped_count == 60
    assert tolerant.identity_non_x == pytest.approx(1.0)

    mutated = list(observed)
    mutated[5] = "W" if mutated[5] != "W" else "A"
    mutated_chain = SimpleNamespace(sequence="".join(mutated))
    assert audit.old.map_chain_to_full(mutated_chain, full) is None
    tolerant_mutation = audit.map_chain_to_full_tolerant(mutated_chain, full)
    assert tolerant_mutation is not None
    assert tolerant_mutation.identity_non_x == pytest.approx(59 / 60)

    multiple = list(observed)
    for index in (2, 10, 20, 30):
        multiple[index] = "W" if multiple[index] != "W" else "A"
    assert (
        audit.map_chain_to_full_tolerant(
            SimpleNamespace(sequence="".join(multiple)), full
        )
        is None
    )
    assert (
        audit.map_chain_to_full_tolerant(
            SimpleNamespace(sequence=full[:49]), full
        )
        is None
    )
    with_x = list(observed)
    with_x[7] = "X"
    mapped_x = audit.map_chain_to_full_tolerant(
        SimpleNamespace(sequence="".join(with_x)), full
    )
    assert mapped_x is not None
    assert mapped_x.identity_non_x == pytest.approx(1.0)


def test_role_lexicon_and_ligand_role_are_deterministic():
    if not PRE.exists():
        pytest.skip("pre-registration is absent")
    pre = _json(PRE)
    audit.initialize_role_lexicon(pre)
    assert audit.ligand_role("MTX") == "drug_or_inhibitor"
    assert audit.ligand_role("NAP") == "cofactor_nucleotide_or_redox"
    assert (
        audit.ligand_role("MTX", eligible=False)
        == "excluded_additive_or_too_small"
    )
    assert audit.ligand_role("ZZZ") == "other_nonpolymer_eligible"


def test_count_distribution_and_format_helpers():
    dist = audit._count_distribution(
        ["SUPPORTED_DOMAIN_POCKET_OVERLAP", "UNRESOLVED_DATA"],
        list(audit.CALLS),
    )
    assert dist["total"] == 2
    assert dist["raw_counts"]["SUPPORTED_DOMAIN_POCKET_OVERLAP"] == 1
    assert dist["raw_counts"]["UNRESOLVED_DATA"] == 1
    assert dist["raw_counts"]["NO_DOMAIN_HIT"] == 0
    assert dist["intervals_95"]["NO_DOMAIN_HIT"] == (
        audit.old.clopper_pearson_interval(0, 2)
    )
    assert audit._format_call_counts(
        {"UNRESOLVED_DATA": 3, "NO_DOMAIN_HIT": 0, "CUSTOM": 2}
    ) == "UNRESOLVED_DATA=3, CUSTOM=2"
    rows = audit._tsv_safe_rows(
        [{"b": [1, 2], "a": {"x": 1}, "plain": "ok"}], ["a", "b", "plain"]
    )
    assert rows == [
        {
            "a": '{"x": 1}',
            "b": "[1, 2]",
            "plain": "ok",
        }
    ]


def test_scenario_contexts_override_only_present_fields():
    baseline = {
        "hit_contexts": [
            {
                "call": "UNRESOLVED_DATA",
                "primary_pocket_overlap": None,
                "domain_metrics": {"old": 1},
                "contact_metrics": {"old": 1},
                "overlap_by_radius": {"old": 1},
            }
        ]
    }
    alt = {
        "hit_scenarios": {
            scenario: {
                0: {
                    "compact": {
                        "call": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
                        "domain_metrics": {"new": 2},
                    }
                }
            }
            for scenario in audit.SCENARIOS
        }
    }
    contexts = audit._scenario_contexts(baseline, alt)
    for scenario in audit.SCENARIOS:
        updated = contexts[scenario][0]
        assert updated["call"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
        assert updated["domain_metrics"] == {"new": 2}
        assert updated["contact_metrics"] == {"old": 1}
        assert baseline["hit_contexts"][0]["call"] == "UNRESOLVED_DATA"


def test_committed_follow_up_evidence_is_consistent():
    if not SUMMARY.exists():
        pytest.skip("committed follow-up summary not yet generated")
    summary = _json(SUMMARY)
    assert summary["schema_id"] == audit.SCHEMA_ID
    assert summary["pre_registration"]["sha256"] == audit.PRE_REG_SHA
    assert _sha256(PRE) == audit.PRE_REG_SHA
    outputs = summary["output_hashes"]
    assert outputs["pre_registration.json"] == audit.PRE_REG_SHA
    for name in audit.PLANNED_OUTPUT_FILES:
        path = E / name
        assert path.exists(), f"missing planned output: {name}"
        if name != "followup_summary.json":
            assert outputs[name] == _sha256(path)
    base = summary["baseline_reproduction"]
    assert base["comparisons"]["pocket_hits_tsv_exact"] is True
    assert base["comparisons"]["pocket_cases_tsv_exact"] is True
    assert base["comparisons"]["pocket_clusters_tsv_exact"] is True
    assert base["comparisons"]["pocket_controls_tsv_exact"] is True
    assert base["old_control_n_gate_pass"] == 11
    assert base["old_control_pair_count"] == 13
    assert base["old_control_panel_gate_pass"] is False
    assert [f["pair_id"] for f in base["old_control_failures"]] == [
        "P_02",
        "P_03",
    ]
    assert [
        f["pair_id"]
        for f in summary["new_controls"]["old_panel_preserved"]["failures"]
    ] == ["P_02", "P_03"]
    assert len(_tsv(E / "alternative_hit_results.tsv")) == 7233
    assert len(_tsv(E / "alternative_reference_alt_results.tsv")) == 3529
    assert len(_tsv(E / "updated_hit_calls.tsv")) == 431
    assert len(_tsv(E / "updated_case_results.tsv")) == 97
    assert len(_tsv(E / "updated_cluster_results.tsv")) == 53
    assert len(_tsv(E / "new_control_results.tsv")) == 9
    assert len(_tsv(E / "p02_p03_diagnostics.tsv")) == 21
    assert (E / "REPORT.ko.md").read_text(encoding="utf-8").startswith(
        "# Stage 2.5.1 W2"
    )
    alias = E / "pocket_audit_summary.json"
    assert alias.exists()
    assert alias.read_bytes() == SUMMARY.read_bytes()
    assert summary["handoff_alias"]["filename"] == "pocket_audit_summary.json"
    assert summary["non_sealing_guard"]["vault_sealed"] is False
    assert summary["non_sealing_guard"]["STAGE2_TRAINING_AUTHORIZED"] is False
