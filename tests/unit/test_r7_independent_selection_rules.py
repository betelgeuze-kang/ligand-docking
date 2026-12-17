"""Independent adversarial tests for the R7 selection rules (fail-closed).

The tests build rows by hand from the documented evidence contract and check
that every malformed, missing or contradictory piece of evidence is rejected.
They never import the product's own test helpers, so a regression in the
fixtures used by the implementation tests cannot hide a regression here.
"""

from __future__ import annotations

import copy

import pytest

from betelgeuze_engine_v2.docking import r7_correspondence_contract as correspondence
from betelgeuze_engine_v2.docking import r7_selection_rules as rules


# ---------------------------------------------------------------------------
# Row construction
# ---------------------------------------------------------------------------


def _synthetic_frame() -> dict[str, str]:
    return correspondence.make_frame_evidence(
        kind=correspondence.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=correspondence.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id="fixture-1",
    )


def _valid_row(**overrides: object) -> dict[str, str]:
    row: dict[str, str] = {
        "file": "ligand_a.sdf",
        "target": "1abc",
        "role": "numbered_candidate",
        "status": "PASS",
        "metric_contract": rules.CORRESPONDENCE_CONTRACT,
        "correspondence_status": correspondence.UNIQUE_MAPPING,
        "visited": "1",
        "total": "1",
        "exhaustive": "true",
        "best": "0.0",
        "second": "",
        "gap": "",
        "docking_rmsd_to_reference": "0.2",
        "mapping_sha256": "0" * 64,
        "ligand_status": "MATCHED_UNIQUE",
        "pocket_status": rules.POCKET_SUBSET_VERIFIED,
    }
    row.update(_synthetic_frame())
    for key, value in overrides.items():
        if value is None:
            row.pop(key, None)
        else:
            row[key] = value
    return row


def _decide(**overrides: object) -> rules.Eligibility:
    return rules.decide(_valid_row(**overrides))


# ---------------------------------------------------------------------------
# 1. Baseline: the fully evidenced row is the only route to PRIMARY
# ---------------------------------------------------------------------------


def test_fully_evidenced_numbered_row_is_primary():
    outcome = _decide()
    assert outcome.eligibility == rules.PRIMARY
    assert outcome.primary is True
    assert outcome.flags == ()


def test_primary_requires_all_three_independent_inputs():
    """Contract ID, exhaustive uniqueness and frame provenance are independent."""

    assert _decide(exhaustive="false").eligibility == rules.UNIQUENESS_UNVERIFIED
    assert (
        _decide(reference_frame_status=None, frame_evidence_sha256=None).eligibility
        == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    )
    assert (
        _decide(metric_contract="r7-1b5-correspondence/1.0.0").eligibility
        == rules.LEGACY_DIAGNOSTIC
    )


# ---------------------------------------------------------------------------
# 2. Contract field handling
# ---------------------------------------------------------------------------


def test_missing_contract_is_legacy_not_primary():
    outcome = _decide(metric_contract=None, correspondence_contract=None)
    assert outcome.eligibility == rules.LEGACY_DIAGNOSTIC


def test_unknown_contract_string_is_legacy_not_primary():
    outcome = _decide(metric_contract="r7-1b6-correspondence/9.9.9")
    assert outcome.eligibility == rules.LEGACY_DIAGNOSTIC


def test_blank_contract_is_legacy_not_primary():
    outcome = _decide(metric_contract="")
    assert outcome.eligibility == rules.LEGACY_DIAGNOSTIC


@pytest.mark.parametrize("legacy", sorted(rules.LEGACY_CORRESPONDENCE_CONTRACTS))
def test_every_legacy_contract_stays_diagnostic(legacy: str):
    outcome = _decide(metric_contract=legacy)
    assert outcome.eligibility == rules.LEGACY_DIAGNOSTIC
    assert outcome.primary is False


def test_correspondence_contract_fallback_is_honoured():
    """``correspondence_contract`` is an accepted alias for the contract column."""

    row = _valid_row(metric_contract=None)
    row["correspondence_contract"] = rules.CORRESPONDENCE_CONTRACT
    assert rules.decide(row).eligibility == rules.PRIMARY


# ---------------------------------------------------------------------------
# 3. Status vocabulary and missing status
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status",
    ["", "UNKNOWN", "unique_mapping", "UNIQUE", "UNIQUE_MAPPING ", "PASS", None],
)
def test_unknown_correspondence_status_is_excluded(status):
    outcome = _decide(correspondence_status=status)
    assert outcome.eligibility == rules.EXCLUDED_MISSING_CORRESPONDENCE_STATUS


def test_mapping_uniqueness_status_alias_is_accepted_but_still_requires_evidence():
    row = _valid_row(correspondence_status=None)
    row["mapping_uniqueness_status"] = correspondence.UNIQUE_MAPPING
    assert rules.decide(row).eligibility == rules.PRIMARY


# ---------------------------------------------------------------------------
# 4. Exhaustive / visited / total strictness
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value", ["", "false", "False", "TRUE", "True", "yes", "1", "true ", " true", None]
)
def test_exhaustive_must_be_the_exact_lowercase_literal(value):
    outcome = _decide(exhaustive=value)
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in outcome.flags


@pytest.mark.parametrize("value", ["", "1.0", "-1", " 1", "1 ", "1e3", "0x1", None])
def test_malformed_visited_or_total_is_unverified(value):
    assert _decide(visited=value).eligibility == rules.UNIQUENESS_UNVERIFIED
    assert _decide(total=value).eligibility == rules.UNIQUENESS_UNVERIFIED


def test_visited_total_inconsistency_is_unverified():
    outcome = _decide(visited="2", total="3")
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert "visited (2) != total (3)" in outcome.reason


def test_zero_candidates_are_unverified():
    outcome = _decide(visited="0", total="0")
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert "zero" in outcome.reason


def test_malformed_best_second_or_gap_is_unverified():
    for key, value in (
        ("best", ""),
        ("best", "nan"),
        ("best", "-0.1"),
        ("second", "inf"),
        ("gap", "nan"),
    ):
        outcome = _decide(**{key: value})
        assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED, key


def test_second_smaller_than_best_is_unverified():
    outcome = _decide(best="0.5", second="0.4")
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert "second" in outcome.reason


# ---------------------------------------------------------------------------
# 5. Reference-frame evidence (REV6)
# ---------------------------------------------------------------------------


def test_frame_evidence_missing_is_excluded_with_flag():
    outcome = _decide(
        reference_frame_status=None,
        frame_source=None,
        frame_evidence_contract=None,
        frame_evidence_kind=None,
        frame_coordinate_frame=None,
        frame_complex_sha256=None,
        frame_freeze_sha256=None,
        frame_fixture_id=None,
        frame_evidence_sha256=None,
    )
    assert outcome.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in outcome.flags
    assert "FRAME_EVIDENCE_MISSING" in outcome.reason


def test_partial_frame_evidence_is_excluded():
    outcome = _decide(frame_evidence_sha256=None)
    assert outcome.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE


def test_contradictory_frame_digest_is_excluded():
    outcome = _decide(frame_evidence_sha256="f" * 64)
    assert outcome.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert "FRAME_EVIDENCE_CONTRADICTORY" in outcome.reason


def test_wrong_frame_evidence_contract_is_excluded():
    outcome = _decide(frame_evidence_contract="r7-1b5-frame-evidence/1.0.0")
    assert outcome.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert "FRAME_EVIDENCE_INVALID" in outcome.reason


def test_legacy_frame_status_is_excluded():
    outcome = _decide(reference_frame_status="FRAME_CONSISTENT")
    assert outcome.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE


def test_frozen_frame_kind_requires_complex_and_freeze_digests():
    frame = correspondence.make_frame_evidence(
        kind=correspondence.FRAME_KIND_FROZEN_COMPLEX,
        source=correspondence.FRAME_SOURCE_FROZEN_COMPLEX,
        complex_sha256="a" * 64,
        freeze_sha256="b" * 64,
    )
    assert rules.decide(_valid_row(**frame)).eligibility == rules.PRIMARY
    assert (
        _decide(
            frame_evidence_kind=correspondence.FRAME_KIND_FROZEN_COMPLEX,
            frame_source=correspondence.FRAME_SOURCE_FROZEN_COMPLEX,
            frame_complex_sha256=None,
            frame_freeze_sha256=None,
        ).eligibility
        == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    )


def test_frame_offset_is_diagnostic_only_never_excluding():
    outcome = _decide(docking_rmsd_to_reference="99.0")
    assert outcome.eligibility == rules.PRIMARY
    assert rules.FLAG_FRAME_OFFSET in outcome.flags


# ---------------------------------------------------------------------------
# 5b. Receptor-pocket evidence is part of the PRIMARY conjunction
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pocket_status",
    [None, "", "PARTIAL_SUBSET", "NOT_SUBSET", "UNKNOWN", "subset_verified"],
)
def test_primary_requires_verified_pocket_evidence(pocket_status):
    outcome = _decide(pocket_status=pocket_status)
    assert outcome.eligibility == rules.EXCLUDED_POCKET_EVIDENCE
    assert outcome.primary is False
    assert rules.FLAG_POCKET_EVIDENCE_INVALID in outcome.flags
    assert "pocket status" in outcome.reason


def test_partial_pocket_is_excluded_even_with_valid_mapping_and_frame():
    row = _valid_row(pocket_status="PARTIAL_SUBSET")
    assert correspondence.validate_frame_evidence(row).ok is True
    outcome = rules.decide(row)
    assert outcome.eligibility == rules.EXCLUDED_POCKET_EVIDENCE


def test_pocket_gate_applies_before_the_primary_branch():
    # Unverified pocket evidence is excluded for a PASS row and for a row whose
    # status fell through to the final evidence branch; explicit early status
    # exclusions keep their own, more specific reason.
    for status in ("FAILED", "PASS"):
        outcome = _decide(status=status, pocket_status="PARTIAL_SUBSET")
        assert outcome.eligibility == rules.EXCLUDED_POCKET_EVIDENCE
    assert (
        _decide(status="FORMAT_MISMATCH", pocket_status="PARTIAL_SUBSET").eligibility
        == rules.EXCLUDED_FORMAT_MISMATCH
    )
    assert (
        _decide(status="NOT_RUN", pocket_status="PARTIAL_SUBSET").eligibility
        == rules.EXCLUDED_NOT_RUN
    )


# ---------------------------------------------------------------------------
# 6. Copy / alias / role handling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("copy", [rules.COPY_EQUIVALENCE_UNVERIFIED, "EQUIVALENT"])
def test_copy_equivalence_is_never_promoted(copy: str):
    outcome = _decide(copy_status=copy)
    assert outcome.eligibility == rules.COPY_EQUIVALENCE_UNVERIFIED
    assert outcome.primary is False


def test_ambiguous_copies_are_excluded():
    outcome = _decide(copy_status="AMBIGUOUS")
    assert outcome.eligibility == rules.EXCLUDED_COPY_AMBIGUOUS


def test_alias_row_is_excluded_even_with_valid_mapping_evidence():
    outcome = _decide(role="ligand_alias")
    assert outcome.eligibility == rules.EXCLUDED_REFERENCE_ALIAS


def test_ambiguous_ligand_identity_is_copy_unverified():
    outcome = _decide(ligand_status="AMBIGUOUS")
    assert outcome.eligibility == rules.COPY_EQUIVALENCE_UNVERIFIED


@pytest.mark.parametrize("role", ["receptor", "cofactor", "", "NUMBERED_CANDIDATE"])
def test_non_numbered_role_never_primary(role):
    outcome = _decide(role=role)
    assert outcome.eligibility == rules.EXCLUDED_NO_EVIDENCE


@pytest.mark.parametrize("status", ["FAILED", "", "AMBIGUOUS"])
def test_non_pass_status_never_primary(status):
    outcome = _decide(status=status)
    assert outcome.eligibility != rules.PRIMARY


# ---------------------------------------------------------------------------
# 7. Mapping-status pass-through
# ---------------------------------------------------------------------------


def test_ambiguous_mapping_is_sensitivity_and_keeps_explicit_frame_flag():
    outcome = _decide(
        correspondence_status=correspondence.AMBIGUOUS_MAPPING,
        gap="0.1",
        reference_frame_status="FRAME_CONSISTENT",
    )
    assert outcome.eligibility == rules.SENSITIVITY_MAPPING_AMBIGUOUS
    assert rules.FLAG_MARGINAL_MAPPING in outcome.flags
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in outcome.flags


def test_ambiguous_mapping_with_wide_gap_has_no_marginal_flag():
    outcome = _decide(correspondence_status=correspondence.AMBIGUOUS_MAPPING, gap="0.9")
    assert outcome.eligibility == rules.SENSITIVITY_MAPPING_AMBIGUOUS
    assert rules.FLAG_MARGINAL_MAPPING not in outcome.flags


def test_unverified_uniqueness_status_is_preserved():
    outcome = _decide(correspondence_status=correspondence.UNIQUENESS_UNVERIFIED)
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert outcome.primary is False


def test_invalid_mapping_is_excluded():
    outcome = _decide(correspondence_status=correspondence.INVALID_MAPPING)
    assert outcome.eligibility == rules.EXCLUDED_INVALID_MAPPING


def test_element_only_mapping_is_sensitivity():
    outcome = _decide(correspondence_status=correspondence.ELEMENT_ONLY_MAPPING)
    assert outcome.eligibility == rules.SENSITIVITY_ELEMENT_ONLY
    assert outcome.primary is False


# ---------------------------------------------------------------------------
# 8. Denominators and determinism
# ---------------------------------------------------------------------------


def test_evaluate_rows_preserves_the_denominator():
    rows = [
        _valid_row(file="a"),
        _valid_row(file="b", metric_contract="r7-1b5-correspondence/1.0.0"),
        _valid_row(file="c", role="ligand_alias"),
        _valid_row(file="d", status="FORMAT_MISMATCH"),
        _valid_row(file="e", status="NOT_RUN"),
        _valid_row(file="f", correspondence_status=correspondence.AMBIGUOUS_MAPPING),
        _valid_row(file="g", correspondence_status=correspondence.UNIQUENESS_UNVERIFIED),
        _valid_row(file="h", correspondence_status=correspondence.INVALID_MAPPING),
        _valid_row(file="i", reference_frame_status=None),
    ]
    outcomes, summary = rules.evaluate_rows(rows)
    assert len(outcomes) == len(rows) == summary.total_rows
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome.eligibility] = counts.get(outcome.eligibility, 0) + 1
    assert summary.primary == counts.get(rules.PRIMARY) == 1
    assert summary.legacy_diagnostic == 1
    assert summary.sensitivity_mapping_ambiguous == 1
    assert summary.uniqueness_unverified == 1
    assert summary.exclusions.get(rules.EXCLUDED_REFERENCE_ALIAS) == 1
    assert summary.exclusions.get(rules.EXCLUDED_FORMAT_MISMATCH) == 1
    assert summary.exclusions.get(rules.EXCLUDED_NOT_RUN) == 1
    assert summary.exclusions.get(rules.EXCLUDED_INVALID_MAPPING) == 1
    assert summary.exclusions.get(rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE) == 1
    assert sum(summary.exclusions.values()) == 5
    assert sum(
        [
            summary.primary,
            summary.sensitivity_mapping_ambiguous,
            summary.sensitivity_element_only,
            summary.uniqueness_unverified,
            summary.copy_equivalence_unverified,
            summary.legacy_diagnostic,
        ]
    ) + sum(summary.exclusions.values()) == summary.total_rows


def test_evaluate_rows_is_sorted_and_deterministic():
    rows = [_valid_row(file="z"), _valid_row(file="a"), _valid_row(file="m")]
    first, summary = rules.evaluate_rows(rows)
    second, again = rules.evaluate_rows(rows)
    assert [outcome.file for outcome in first] == ["a", "m", "z"]
    assert [outcome.as_dict() for outcome in first] == [
        outcome.as_dict() for outcome in second
    ]
    assert summary == again
    assert summary.contract == rules.CONTRACT_ID
    assert summary.correspondence_contract == rules.CORRESPONDENCE_CONTRACT


def test_as_dict_is_complete_and_stable():
    outcome = _decide()
    payload = outcome.as_dict()
    assert set(payload) == {
        "file",
        "target",
        "role",
        "eligibility",
        "metric_contract",
        "correspondence_status",
        "frame_offset_angstrom",
        "mapping_gap_angstrom",
        "mapping_sha256",
        "copy_status",
        "reason",
        "flags",
    }
    assert payload["flags"] == []
    assert copy.deepcopy(payload) == payload
