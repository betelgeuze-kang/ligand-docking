"""Tests for the R7-1B REV6 fail-closed selection-rules contract."""

import csv
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract
from betelgeuze_engine_v2.docking import r7_selection_rules as rules

ROWS = Path("r7-evidence/r7-1a3b/run/run-r7-1a3b-frame-001.rows.tsv")


def _frame_evidence():
    return contract.make_frame_evidence(
        kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id="synthetic-carboxylate-16-asymmetric",
    )


def _row(**overrides):
    base = {
        "target": "1gpk",
        "file": "1gpk",
        "role": "numbered_candidate",
        "status": "PASS",
        "ligand_status": "MATCHED_UNIQUE",
        "frame_status": "FRAME_CONSISTENT",
        "pocket_status": "SUBSET_VERIFIED",
        "unit_status": "PLAUSIBLE_ANGSTROM",
        "mapping_sha256": "a" * 64,
        "metric_contract": rules.CORRESPONDENCE_CONTRACT,
        "correspondence_status": "UNIQUE_MAPPING",
        "mapping_gap_angstrom": "0.0500",
        "docking_rmsd_to_reference": "0.3000",
        "best": "0.100000",
        "second": "",
        "gap": "",
        "visited": "1",
        "total": "1",
        "exhaustive": "true",
        **_frame_evidence(),
    }
    base.update(overrides)
    return base


def test_contract_ids():
    assert rules.CONTRACT_ID == "r7-1b7-selection-rules/1.0.0"
    assert rules.CORRESPONDENCE_CONTRACT == "r7-1b7-correspondence/1.0.0"
    assert rules.SHARED_REFERENCE_FRAME == contract.SHARED_COMPLEX_FRAME


def test_new_contract_numbered_row_is_primary():
    outcome = rules.decide(_row())
    assert outcome.eligibility == rules.PRIMARY
    assert outcome.primary and outcome.sensitivity
    assert outcome.flags == ()


def test_large_docking_offset_does_not_exclude_a_pose():
    outcome = rules.decide(_row(docking_rmsd_to_reference="8.5000"))
    assert outcome.eligibility == rules.PRIMARY
    assert rules.FLAG_FRAME_OFFSET in outcome.flags


def test_legacy_rows_cannot_be_primary():
    for legacy_contract in (
        "r7-1a3b-correspondence/1.0.0",
        "r7-1b2-correspondence/1.0.0",
        "",
    ):
        outcome = rules.decide(_row(metric_contract=legacy_contract))
        assert outcome.eligibility == rules.LEGACY_DIAGNOSTIC
        assert not outcome.primary


def test_ambiguous_mapping_is_sensitivity_only():
    outcome = rules.decide(_row(correspondence_status="AMBIGUOUS_MAPPING"))
    assert outcome.eligibility == rules.SENSITIVITY_MAPPING_AMBIGUOUS
    assert outcome.primary is False
    assert rules.FLAG_MARGINAL_MAPPING in outcome.flags


def test_unverified_uniqueness_is_not_primary():
    outcome = rules.decide(_row(correspondence_status="UNIQUENESS_UNVERIFIED"))
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert outcome.primary is False


def test_invalid_mapping_is_excluded():
    outcome = rules.decide(_row(correspondence_status="INVALID_MAPPING"))
    assert outcome.eligibility == rules.EXCLUDED_INVALID_MAPPING


def test_missing_status_on_rev3_contract_is_rejected():
    outcome = rules.decide(_row(correspondence_status=""))
    assert outcome.eligibility == rules.EXCLUDED_MISSING_CORRESPONDENCE_STATUS


def test_unknown_status_string_is_rejected():
    outcome = rules.decide(_row(correspondence_status="AMBIGUOUS"))
    assert outcome.eligibility == rules.EXCLUDED_MISSING_CORRESPONDENCE_STATUS


def test_copy_ambiguous_is_excluded():
    outcome = rules.decide(_row(copy_status="AMBIGUOUS"))
    assert outcome.eligibility == rules.EXCLUDED_COPY_AMBIGUOUS


def test_copy_equivalence_never_promotes_a_candidate():
    for copy_status in ("COPY_EQUIVALENCE_UNVERIFIED", "EQUIVALENT"):
        outcome = rules.decide(_row(copy_status=copy_status))
        assert outcome.eligibility == rules.COPY_EQUIVALENCE_UNVERIFIED
        assert outcome.primary is False


def test_alias_rows_are_reference_only():
    outcome = rules.decide(_row(role="ligand_alias"))
    assert outcome.eligibility == rules.EXCLUDED_REFERENCE_ALIAS


def test_ligand_identity_ambiguity_is_copied_but_never_primary():
    outcome = rules.decide(_row(status="AMBIGUOUS", ligand_status="AMBIGUOUS"))
    assert outcome.eligibility == rules.COPY_EQUIVALENCE_UNVERIFIED
    assert outcome.primary is False


def test_format_and_not_run_are_excluded():
    assert (
        rules.decide(_row(status="FORMAT_MISMATCH")).eligibility
        == rules.EXCLUDED_FORMAT_MISMATCH
    )
    assert rules.decide(_row(status="NOT_RUN")).eligibility == rules.EXCLUDED_NOT_RUN


def test_passing_rev3_row_without_numbered_role_is_rejected():
    outcome = rules.decide(_row(role="reference"))
    assert outcome.eligibility == rules.EXCLUDED_NO_EVIDENCE


def test_evaluate_rows_is_deterministic_and_sorted():
    rows = [_row(file="b"), _row(file="a"), _row(file="c", role="ligand_alias")]
    first, summary = rules.evaluate_rows(rows)
    second, _ = rules.evaluate_rows(list(reversed(rows)))
    assert [o.file for o in first] == ["a", "b", "c"]
    assert [o.as_dict() for o in first] == [o.as_dict() for o in second]
    assert summary.primary == 2


def test_real_rows_are_legacy_diagnostics_only():
    if not ROWS.exists():
        pytest.skip("R7-1A-3B evidence is not present")
    with ROWS.open(newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    outcomes, summary = rules.evaluate_rows(rows)
    assert summary.total_rows == 370
    assert summary.primary == 0
    assert summary.sensitivity_mapping_ambiguous == 0
    assert summary.uniqueness_unverified == 0
    assert summary.copy_equivalence_unverified == 71
    assert summary.legacy_diagnostic == 289
    assert summary.copy_equivalence_unverified == 71
    assert summary.exclusions == {rules.EXCLUDED_REFERENCE_ALIAS: 10}


def test_legacy_audit_matches_reviewer_findings():
    if not ROWS.exists():
        pytest.skip("R7-1A-3B evidence is not present")
    with ROWS.open(newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    audit = rules.audit_legacy_rows(rows)
    assert audit["legacy_primary_rows"] == 243
    assert audit["legacy_primary_unique_mapping_sha"] == 232
    assert audit["legacy_primary_duplicate_rows"] == 11
    assert audit["legacy_primary_partial_subset"] == 59
    assert audit["known_duplicate_pair_in_legacy_primary"] == ["3uo4_822", "3uo4_950"]
    assert audit["4ivc_numbered_rows"] == 71
    assert audit["alias_rows"] == 10
    assert audit["4ivc_alias_rows"] == 2


def test_element_only_mapping_is_a_sensitivity_row():
    row = _row(correspondence_status="ELEMENT_ONLY_MAPPING")
    outcome = rules.decide(row)
    assert outcome.eligibility == rules.SENSITIVITY_ELEMENT_ONLY
    assert outcome.primary is False
