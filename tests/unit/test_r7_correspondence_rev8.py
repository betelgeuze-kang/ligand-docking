"""R7-1B REV8 enumeration-accounting regression tests (synthetic only).

No CASF input, molecule serialisation or scorer is touched here; every
fixture is built in memory from constants in this file.
"""

from __future__ import annotations

import pytest

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract
from betelgeuze_engine_v2.docking import r7_selection_rules as rules


def _frame_evidence():
    return contract.make_frame_evidence(
        kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id="synthetic-rev8",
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
        "mapping_gap_angstrom": "0.4000",
        "docking_rmsd_to_reference": "0.3000",
        "best": "0.300000",
        "second": "0.700000",
        "gap": "0.400000",
        "visited": "1",
        "total": "1",
        "exhaustive": "true",
        **_frame_evidence(),
    }
    base.update(overrides)
    return base


def _counter_row(graph_valid, rejected, total, **overrides):
    """A complete-enumeration row: visited == total == valid + rejected."""
    visited = graph_valid + rejected
    assert visited == total
    fields = {
        "visited": str(graph_valid),
        "total": str(total),
        "exhaustive": "true",
        "enumeration_total": str(total),
        "enumeration_visited": str(visited),
        "graph_valid_count": str(graph_valid),
        "graph_rejected_count": str(rejected),
        "rmsd_evaluated_count": str(graph_valid),
    }
    fields.update(overrides)
    return _row(**fields)


# ---------------------------------------------------------------------------
# Counter unit invariants
# ---------------------------------------------------------------------------


def test_counter_contract_columns_are_explicit():
    assert contract.COUNTER_CONTRACT == "r7-1b8-enumeration-counters/1.0.0"
    assert contract.COUNTER_COLUMNS == (
        "enumeration_total",
        "enumeration_visited",
        "graph_valid_count",
        "graph_rejected_count",
        "rmsd_evaluated_count",
    )


def test_counters_accept_complete_enumeration():
    for graph_valid, rejected, total in ((4, 4, 8), (8, 24, 32), (2, 2, 4), (1, 0, 1)):
        counter = contract.EnumerationCounters(
            enumeration_total=total,
            enumeration_visited=graph_valid + rejected,
            graph_valid_count=graph_valid,
            graph_rejected_count=rejected,
            rmsd_evaluated_count=graph_valid,
            exhaustive=True,
        )
        assert counter.exhaustive is True
        assert counter.enumeration_visited == total
        assert counter.row_fields()["exhaustive"] == "true"


def test_counters_accept_truncated_enumeration():
    counter = contract.EnumerationCounters(
        enumeration_total=8,
        enumeration_visited=4,
        graph_valid_count=2,
        graph_rejected_count=2,
        rmsd_evaluated_count=2,
        exhaustive=False,
    )
    assert counter.exhaustive is False
    assert counter.row_fields() == {
        "enumeration_total": "8",
        "enumeration_visited": "4",
        "graph_valid_count": "2",
        "graph_rejected_count": "2",
        "rmsd_evaluated_count": "2",
        "exhaustive": "false",
    }


def test_counters_reject_visited_sum_mismatch():
    with pytest.raises(contract.CounterInvariantError) as excinfo:
        contract.EnumerationCounters(
            enumeration_total=8,
            enumeration_visited=8,
            graph_valid_count=4,
            graph_rejected_count=3,
            rmsd_evaluated_count=4,
            exhaustive=True,
        )
    assert excinfo.value.invariant == (
        "enumeration_visited == graph_valid_count + graph_rejected_count"
    )


def test_counters_reject_visited_above_total():
    with pytest.raises(contract.CounterInvariantError) as excinfo:
        contract.EnumerationCounters(
            enumeration_total=8,
            enumeration_visited=9,
            graph_valid_count=4,
            graph_rejected_count=5,
            rmsd_evaluated_count=4,
            exhaustive=False,
        )
    assert "visited exceeds total" in str(excinfo.value)


def test_counters_reject_exhaustive_disagreement():
    with pytest.raises(contract.CounterInvariantError) as excinfo:
        contract.EnumerationCounters(
            enumeration_total=8,
            enumeration_visited=8,
            graph_valid_count=4,
            graph_rejected_count=4,
            rmsd_evaluated_count=4,
            exhaustive=False,
        )
    assert excinfo.value.invariant == (
        "exhaustive == (enumeration_visited == enumeration_total)"
    )


def test_counters_reject_rmsd_above_graph_valid():
    with pytest.raises(contract.CounterInvariantError) as excinfo:
        contract.EnumerationCounters(
            enumeration_total=8,
            enumeration_visited=8,
            graph_valid_count=2,
            graph_rejected_count=6,
            rmsd_evaluated_count=3,
            exhaustive=True,
        )
    assert excinfo.value.invariant == "rmsd_evaluated_count <= graph_valid_count"


def test_counters_reject_empty_enumeration_claiming_exhaustive():
    with pytest.raises(contract.CounterInvariantError):
        contract.EnumerationCounters(
            enumeration_total=0,
            enumeration_visited=0,
            graph_valid_count=0,
            graph_rejected_count=0,
            rmsd_evaluated_count=0,
            exhaustive=True,
        )


def test_counters_reject_non_bool_exhaustive_and_bool_int():
    with pytest.raises(contract.CounterInvariantError):
        contract.EnumerationCounters(
            enumeration_total=1,
            enumeration_visited=1,
            graph_valid_count=1,
            graph_rejected_count=0,
            rmsd_evaluated_count=1,
            exhaustive="true",  # type: ignore[arg-type]
        )
    with pytest.raises(contract.CounterInvariantError):
        contract.EnumerationCounters(
            enumeration_total=True,  # type: ignore[arg-type]
            enumeration_visited=1,
            graph_valid_count=1,
            graph_rejected_count=0,
            rmsd_evaluated_count=1,
            exhaustive=True,
        )


# ---------------------------------------------------------------------------
# summarize_samples: stored REV7 pattern shapes with corrected accounting
#
# The stored REV7 rows showed ``visited`` (graph-valid) < ``total`` together
# with ``exhaustive=true`` (patterns 4/8, 8/32, 2/4). REV8 records the
# enumeration visits separately; the enumeration is complete when
# ``enumeration_visited == enumeration_total``.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "graph_valid, rejected, total, samples",
    (
        (4, 4, 8, [0.100000, 0.500000, 0.600000, 0.700000]),
        (8, 24, 32, [0.1, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1]),
        (2, 2, 4, [0.100000, 0.400000]),
    ),
)
def test_summarize_samples_complete_enumeration_is_exhaustive(
    graph_valid, rejected, total, samples
):
    summary = contract.summarize_samples(
        samples,
        visited=total,
        total=total,
        graph_valid_count=graph_valid,
        graph_rejected_count=rejected,
        rmsd_evaluated_count=len(samples),
    )
    assert summary["exhaustive"] is True
    assert summary["enumeration_total"] == total
    assert summary["enumeration_visited"] == total
    assert summary["graph_valid_count"] == graph_valid
    assert summary["graph_rejected_count"] == rejected
    assert summary["rmsd_evaluated_count"] == len(samples)
    assert summary["status"] == contract.UNIQUE_MAPPING


@pytest.mark.parametrize(
    "graph_valid, rejected, total, samples",
    (
        (4, 4, 8, [0.100000, 0.500000, 0.600000, 0.700000]),
        (8, 24, 32, [0.1, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1]),
        (2, 2, 4, [0.100000, 0.400000]),
    ),
)
def test_summarize_samples_truncated_enumeration_is_not_exhaustive(
    graph_valid, rejected, total, samples
):
    # Only the graph-valid visits happened (the REV7 reading of "visited"):
    # the enumeration is incomplete, so uniqueness is unverified.
    summary = contract.summarize_samples(
        samples,
        visited=graph_valid,
        total=total,
        graph_valid_count=graph_valid,
        graph_rejected_count=0,
        rmsd_evaluated_count=len(samples),
    )
    assert summary["exhaustive"] is False
    assert summary["enumeration_visited"] == graph_valid
    assert summary["enumeration_total"] == total
    assert summary["status"] == contract.UNIQUENESS_UNVERIFIED


def test_summarize_samples_visited_above_total_fails_closed():
    with pytest.raises(contract.CounterInvariantError, match="visited exceeds total"):
        contract.summarize_samples(
            [0.1],
            visited=9,
            total=8,
            graph_valid_count=4,
            graph_rejected_count=5,
            rmsd_evaluated_count=1,
        )


def test_summarize_samples_sample_count_must_match_rmsd_evaluated():
    with pytest.raises(contract.CounterInvariantError):
        contract.summarize_samples(
            [0.1, 0.5],
            visited=8,
            total=8,
            graph_valid_count=4,
            graph_rejected_count=4,
            rmsd_evaluated_count=4,
        )


def test_summarize_samples_legacy_defaults_reproduce_partial_reading():
    summary = contract.summarize_samples([0.1, 0.2], visited=2, total=4)
    assert summary["exhaustive"] is False
    assert summary["graph_valid_count"] == 2
    assert summary["graph_rejected_count"] == 0
    assert summary["status"] == contract.UNIQUENESS_UNVERIFIED


# ---------------------------------------------------------------------------
# CorrespondenceResult / evaluate_correspondence accounting
# ---------------------------------------------------------------------------


def test_result_aliases_are_graph_valid_count_and_total():
    result = contract.CorrespondenceResult(
        status=contract.UNIQUE_MAPPING,
        atoms=3,
        best_aligned_rmsd=0.1,
        second_aligned_rmsd=0.5,
        gap_angstrom=0.4,
        mapping=(0, 1, 2),
        enumeration_total=8,
        enumeration_visited=8,
        graph_valid_count=4,
        graph_rejected_count=4,
        rmsd_evaluated_count=4,
        exhaustive=True,
        graph_scope="ELEMENT_CONNECTIVITY_PRESERVING",
    )
    assert result.candidates_examined == result.graph_valid_count == 4
    assert result.candidates_total == result.enumeration_total == 8
    row = result.row_status()
    assert row["visited"] == "4"
    assert row["total"] == "8"
    assert row["enumeration_total"] == "8"
    assert row["enumeration_visited"] == "8"
    assert row["graph_valid_count"] == "4"
    assert row["graph_rejected_count"] == "4"
    assert row["rmsd_evaluated_count"] == "4"
    assert row["exhaustive"] == "true"
    assert contract.EnumerationCounters.from_row(row).exhaustive is True


def test_result_rejects_inconsistent_counters():
    with pytest.raises(contract.CounterInvariantError):
        contract.CorrespondenceResult(
            status=contract.UNIQUE_MAPPING,
            atoms=3,
            mapping=(0, 1, 2),
            enumeration_total=8,
            enumeration_visited=8,
            graph_valid_count=4,
            graph_rejected_count=3,
            rmsd_evaluated_count=4,
            exhaustive=True,
        )


def test_from_row_absent_returns_none_and_partial_raises():
    assert contract.EnumerationCounters.from_row({"visited": "1"}) is None
    with pytest.raises(contract.CounterInvariantError):
        contract.EnumerationCounters.from_row(
            {
                "enumeration_total": "8",
                "enumeration_visited": "8",
                "graph_valid_count": "4",
                "graph_rejected_count": "",
                "rmsd_evaluated_count": "4",
                "exhaustive": "true",
            }
        )


def _hexagon_coords():
    # An irregular ring: the graph is a 6-cycle (all carbons are in one WL
    # class) but the coordinates break the ring symmetry so one mapping is
    # clearly best.
    return [
        (0.0, 0.0, 0.0),
        (1.30, 0.20, 0.10),
        (2.00, 1.35, -0.20),
        (1.20, 2.55, 0.30),
        (-0.15, 2.40, -0.10),
        (-0.70, 1.05, 0.25),
    ]


def test_evaluate_correspondence_counts_graph_rejections():
    elements = ["C"] * 6
    bonds = [(index, (index + 1) % 6) for index in range(6)]
    coords = _hexagon_coords()
    result = contract.evaluate_correspondence(
        elements,
        coords,
        elements,
        list(reversed(coords)),
        pose_bonds=bonds,
        ref_bonds=bonds,
    )
    assert result.graph_scope == "ELEMENT_CONNECTIVITY_PRESERVING"
    assert result.enumeration_total == 720
    assert result.enumeration_visited == 720
    assert result.graph_valid_count == 12
    assert result.graph_rejected_count == 708
    assert result.rmsd_evaluated_count == 12
    assert result.exhaustive is True
    assert (
        result.enumeration_visited
        == result.graph_valid_count + result.graph_rejected_count
    )
    assert result.candidates_examined == result.graph_valid_count == 12
    assert result.candidates_total == 720
    assert result.status in (contract.UNIQUE_MAPPING, contract.AMBIGUOUS_MAPPING)
    row = result.row_status()
    assert contract.EnumerationCounters.from_row(row).graph_rejected_count == 708
    assert row["visited"] == "12"
    assert row["total"] == "720"


def test_evaluate_correspondence_truncated_budget_is_unverified():
    elements = ["C"] * 6
    bonds = [(index, (index + 1) % 6) for index in range(6)]
    coords = _hexagon_coords()
    result = contract.evaluate_correspondence(
        elements,
        coords,
        elements,
        list(reversed(coords)),
        pose_bonds=bonds,
        ref_bonds=bonds,
        max_candidates=5,
    )
    assert result.enumeration_total == 720
    assert result.enumeration_visited == 5
    assert result.graph_valid_count + result.graph_rejected_count == 5
    assert result.exhaustive is False
    assert result.status == contract.UNIQUENESS_UNVERIFIED
    assert result.candidates_examined == result.graph_valid_count


# ---------------------------------------------------------------------------
# Selection rules consume the corrected counters
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "graph_valid, rejected, total",
    ((4, 4, 8), (8, 24, 32), (2, 2, 4), (1, 0, 1)),
)
def test_complete_enumeration_row_is_primary(graph_valid, rejected, total):
    outcome = rules.decide(_counter_row(graph_valid, rejected, total))
    assert outcome.eligibility == rules.PRIMARY
    assert outcome.primary is True
    assert outcome.flags == ()


def test_legacy_row_shape_keeps_stored_rev7_reading():
    # The stored REV7 rows carry no counters: visited is the graph-valid
    # count, so the legacy path must keep reporting UNIQUENESS_UNVERIFIED.
    row = _row(visited="4", total="8", exhaustive="true")
    outcome = rules.decide(row)
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in outcome.flags


def test_truncated_enumeration_row_stays_unverified():
    row = _row(
        visited="2",
        total="8",
        exhaustive="false",
        enumeration_total="8",
        enumeration_visited="4",
        graph_valid_count="2",
        graph_rejected_count="2",
        rmsd_evaluated_count="2",
    )
    outcome = rules.decide(row)
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in outcome.flags
    assert "exhaustive is false" in outcome.reason


def test_counter_invariant_violation_stays_unverified():
    # graph_valid + graph_rejected != enumeration_visited
    row = _counter_row(4, 4, 8, graph_rejected_count="3")
    outcome = rules.decide(row)
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in outcome.flags


@pytest.mark.parametrize(
    "overrides",
    (
        {"visited": "5"},  # legacy visited must equal graph_valid_count
        {"total": "9"},  # legacy total must equal enumeration_total
        {"exhaustive": "false"},  # row counter disagrees with columns
        {"enumeration_visited": "9", "graph_rejected_count": "5"},  # sum mismatch
        {"rmsd_evaluated_count": "5"},  # RMSDs above graph-valid count
    ),
)
def test_row_counter_mismatches_are_unverified(overrides):
    row = _counter_row(4, 4, 8)
    row.update(overrides)
    outcome = rules.decide(row)
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in outcome.flags


def test_stored_status_is_not_promoted_by_complete_counters():
    # A row whose producer recorded UNIQUENESS_UNVERIFIED is not promoted to
    # PRIMARY just because the corrected counters now show a complete
    # enumeration: the status is consumed verbatim (fail-closed).
    row = _counter_row(4, 4, 8, correspondence_status="UNIQUENESS_UNVERIFIED")
    outcome = rules.decide(row)
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert outcome.primary is False
