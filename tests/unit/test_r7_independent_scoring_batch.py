"""Independent adversarial QA for the R7-SF external scoring batch seam.

Only synthetic geometry, placeholder digests and the deterministic mock scorer
are used.  No CASF input, real receptor/ligand, NativeScorerV1 call, docking,
scoring or minimisation runs here.  Agent B's modules are imported read-only; if
a module is not present yet the whole module skips rather than failing.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

pytest.importorskip("betelgeuze_engine_v2.docking.external_scoring_context")
pytest.importorskip("betelgeuze_engine_v2.docking.external_pose_adapter")
pytest.importorskip("betelgeuze_engine_v2.docking.external_scoring_batch")
pytest.importorskip("betelgeuze_engine_v2.docking.successor_score_record")

from betelgeuze_engine_v2.docking.external_pose_adapter import (  # noqa: E402
    IDENTITY_MISMATCH,
    INVALID_CANDIDATE,
    ORIGINAL_POSE,
    POCKET_CONTEXT_MISMATCH,
    SUCCESSOR,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (  # noqa: E402
    NON_FINITE_SCORE,
    SCORE_FAILED,
    SCORER_RAISED,
    ExternalScoringBatchError,
    ExternalScoringBatchInput,
    MockExternalScorer,
    build_external_scoring_batch,
    make_external_pose_input,
    score_external_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (  # noqa: E402
    ExternalLigandTopology,
    ExternalReferenceBinding,
    ExternalScoringContext,
)
from betelgeuze_engine_v2.docking.successor_score_record import (  # noqa: E402
    SCORED as RECORD_SCORED,
    SCORE_FAILED as RECORD_SCORE_FAILED,
    SuccessorScoreRecord,
    SuccessorScoreRecordError,
)

SHA_1 = "1" * 64
SHA_2 = "2" * 64
SHA_3 = "3" * 64
SHA_4 = "4" * 64
SHA_5 = "5" * 64
SHA_6 = "6" * 64
SHA_7 = "7" * 64
SHA_8 = "8" * 64
SHA_9 = "9" * 64

TOPOLOGY_ELEMENTS = ("C", "O", "H")
TOPOLOGY_BONDS = ((0, 1), (0, 2))
TOPOLOGY_COORDINATES = (
    (0.0, 0.0, 0.0),
    (1.43, 0.0, 0.0),
    (-0.36, 1.03, 0.0),
)


def _topology(**overrides) -> ExternalLigandTopology:
    payload = {
        "elements": TOPOLOGY_ELEMENTS,
        "bonds": TOPOLOGY_BONDS,
        "formal_charges": (0, 0, 0),
        "system_sha256": SHA_1,
    }
    payload.update(overrides)
    return ExternalLigandTopology(**payload)


def _reference(**overrides) -> ExternalReferenceBinding:
    payload = {
        "reference_ligand_sha256": SHA_2,
        "reference_residue_sha256": SHA_3,
        "mapping_sha256": SHA_4,
        "coordinate_frame_id": "qa-frame",
    }
    payload.update(overrides)
    return ExternalReferenceBinding(**payload)


def _context(**overrides) -> ExternalScoringContext:
    payload = {
        "target_id": "1abc",
        "receptor_system_sha256": SHA_5,
        "receptor_atom_count": 100,
        "ligand_topology": _topology(),
        "ligand_partial_charges_sha256": SHA_6,
        "charge_model": "gasteiger",
        "reference": _reference(),
        "pocket_definition_sha256": SHA_7,
        "scorer_id": "qa-mock-scorer",
        "scorer_version": "1.0.0",
        "scorer_config_sha256": SHA_8,
        "problem_fingerprint_sha256": SHA_9,
        "search_space_fingerprint_sha256": SHA_1,
    }
    payload.update(overrides)
    return ExternalScoringContext(**payload)


def _candidate(
    context: ExternalScoringContext,
    *,
    candidate_id: str = "qa-candidate-1",
    source_kind: str = ORIGINAL_POSE,
    source_receipt_sha256: str | None = None,
    **overrides,
):
    payload = {
        "context": context,
        "candidate_id": candidate_id,
        "source_kind": source_kind,
        "source_receipt_sha256": source_receipt_sha256,
        "coordinates": TOPOLOGY_COORDINATES,
        "elements": TOPOLOGY_ELEMENTS,
    }
    payload.update(overrides)
    return make_external_pose_input(**payload)


def _successor(
    context: ExternalScoringContext,
    candidate_id: str,
    source_receipt_sha256: str,
    **overrides,
):
    payload = {
        "candidate_id": candidate_id,
        "source_kind": SUCCESSOR,
        "source_receipt_sha256": source_receipt_sha256,
    }
    payload.update(overrides)
    return _candidate(context, **payload)


def _scorer(context: ExternalScoringContext, **kwargs) -> MockExternalScorer:
    return MockExternalScorer(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        config_fingerprint_sha256=context.scorer_config_sha256,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Cross-candidate receptor mixing
# ---------------------------------------------------------------------------


CROSS_CANDIDATE_CONTEXT_MUTATIONS = (
    ("receptor_system_sha256", {"receptor_system_sha256": SHA_2}),
    ("receptor_atom_count", {"receptor_atom_count": 101}),
    ("ligand_topology", {"ligand_topology": _topology(system_sha256=SHA_2)}),
    ("ligand_partial_charges_sha256", {"ligand_partial_charges_sha256": SHA_2}),
    ("reference", {"reference": _reference(coordinate_frame_id="other-frame")}),
    ("pocket_definition_sha256", {"pocket_definition_sha256": SHA_2}),
)


@pytest.mark.parametrize(
    "field,change",
    CROSS_CANDIDATE_CONTEXT_MUTATIONS,
    ids=[mutation[0] for mutation in CROSS_CANDIDATE_CONTEXT_MUTATIONS],
)
def test_cross_candidate_context_mixing_is_rejected_before_scoring(
    field: str, change: dict
) -> None:
    context = _context()
    mixed = _context(**change)
    assert mixed.fingerprint_sha256 != context.fingerprint_sha256
    first = _candidate(context, candidate_id="candidate-a")
    foreign = _candidate(mixed, candidate_id="candidate-b")
    scorer = _scorer(context)

    with pytest.raises(ExternalScoringBatchError) as excinfo:
        build_external_scoring_batch(context, (first, foreign))
    assert excinfo.value.code == POCKET_CONTEXT_MISMATCH
    assert scorer.call_count == 0

    with pytest.raises(ExternalScoringBatchError) as excinfo:
        ExternalScoringBatchInput(
            target_id=context.target_id,
            context=context,
            candidates=(first, foreign),
        )
    assert excinfo.value.code == POCKET_CONTEXT_MISMATCH
    assert scorer.call_count == 0


def test_cross_target_candidate_mixing_is_rejected_before_scoring() -> None:
    context = _context()
    other_target = _context(target_id="2xyz")
    first = _candidate(context, candidate_id="candidate-a")
    foreign = _candidate(other_target, candidate_id="candidate-foreign")
    scorer = _scorer(context)

    with pytest.raises(ExternalScoringBatchError) as excinfo:
        build_external_scoring_batch(context, (first, foreign))
    assert excinfo.value.code == IDENTITY_MISMATCH
    assert scorer.call_count == 0


# ---------------------------------------------------------------------------
# Duplicate execution / duplicate identity
# ---------------------------------------------------------------------------


def test_duplicate_candidate_ids_and_proposal_indices_fail_closed() -> None:
    context = _context()
    scorer = _scorer(context)

    with pytest.raises(ExternalScoringBatchError) as excinfo:
        build_external_scoring_batch(
            context,
            (
                _candidate(context, candidate_id="same-id"),
                _candidate(context, candidate_id="same-id"),
            ),
        )
    assert excinfo.value.code == INVALID_CANDIDATE
    assert scorer.call_count == 0

    with pytest.raises(ExternalScoringBatchError) as excinfo:
        ExternalScoringBatchInput(
            target_id=context.target_id,
            context=context,
            candidates=(
                _candidate(context, candidate_id="first", proposal_index=0),
                _candidate(context, candidate_id="second", proposal_index=0),
            ),
        )
    assert excinfo.value.code == INVALID_CANDIDATE
    assert scorer.call_count == 0


def test_identical_successor_geometry_is_each_accounted_never_deduplicated() -> None:
    context = _context()
    first = _successor(context, "copy-1", SHA_2)
    second = _successor(context, "copy-2", SHA_2)
    scorer = _scorer(context)
    result = score_external_batch(
        build_external_scoring_batch(context, (first, second)),
        scorer=scorer,
    )

    assert result.requested_count == 2
    assert [row.candidate_id for row in result.rows] == ["copy-1", "copy-2"]
    assert [row.proposal_index for row in result.rows] == [0, 1]
    assert all(row.call_attempted for row in result.rows)
    assert result.pass_count == 2
    assert (
        result.rows[0].coordinate_evidence_sha256
        == result.rows[1].coordinate_evidence_sha256
    )
    assert (
        result.rows[0].candidate_identity_sha256
        != result.rows[1].candidate_identity_sha256
    )
    assert scorer.call_count == 2


# ---------------------------------------------------------------------------
# Successor-score independence and inheritance prohibition
# ---------------------------------------------------------------------------


def test_original_pose_row_cannot_become_a_successor_score_record() -> None:
    context = _context()
    original = _candidate(context, candidate_id="original")
    result = score_external_batch(
        build_external_scoring_batch(context, (original,)),
        scorer=_scorer(context),
    )
    row = result.rows[0]
    assert row.source_kind == ORIGINAL_POSE
    assert row.source_receipt_sha256 is None

    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        SuccessorScoreRecord.from_scoring_row(row, target_id=context.target_id)
    assert excinfo.value.code == "ORIGINAL_SCORE_INHERITANCE"


def test_successor_row_becomes_a_record_bound_to_independent_receipts() -> None:
    context = _context()
    candidate = _successor(context, "successor-1", SHA_2)
    result = score_external_batch(
        build_external_scoring_batch(context, (candidate,)),
        scorer=_scorer(context),
    )
    row = result.rows[0]
    record = SuccessorScoreRecord.from_scoring_row(
        row, target_id=context.target_id
    )

    assert row.source_kind == SUCCESSOR
    assert row.score_status == "SCORED"
    assert record.score_status == RECORD_SCORED
    assert record.score == row.score
    assert record.source_kind == SUCCESSOR
    assert record.source_search_receipt_sha256 == SHA_2
    assert record.scorer_receipt_sha256 == result.scorer_receipt.receipt_sha256
    assert record.scorer_receipt_sha256 != record.source_search_receipt_sha256
    assert record.proposal_fingerprint_sha256 == row.proposal_fingerprint_sha256
    assert record.context_fingerprint_sha256 == context.fingerprint_sha256
    assert record.original_score_inherited is False


def test_scorer_receipt_aliasing_search_receipt_is_rejected() -> None:
    context = _context()
    scorer = _scorer(context)
    candidate = _successor(
        context,
        "aliased-successor",
        scorer.receipt_sha256,
    )
    result = score_external_batch(
        build_external_scoring_batch(context, (candidate,)),
        scorer=scorer,
    )
    row = result.rows[0]
    assert row.scorer_receipt_sha256 == row.source_receipt_sha256

    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        SuccessorScoreRecord.from_scoring_row(row, target_id=context.target_id)
    assert excinfo.value.code == "SCORE_NOT_INDEPENDENT"


def test_failed_successor_row_maps_to_its_own_failure_without_a_score() -> None:
    context = _context()
    candidate = _successor(context, "failing-successor", SHA_2)
    result = score_external_batch(
        build_external_scoring_batch(context, (candidate,)),
        scorer=_scorer(context, fail_proposal_indices=frozenset({0})),
    )
    row = result.rows[0]
    assert row.row_status == "FAILED"
    assert row.score_status == SCORE_FAILED
    assert row.score is None

    record = SuccessorScoreRecord.from_scoring_row(
        row, target_id=context.target_id
    )
    assert record.score_status == RECORD_SCORE_FAILED
    assert record.score is None
    assert record.failure is not None
    assert record.failure.stage == "SCORE"
    assert record.failure.code == SCORER_RAISED
    assert record.scorer_receipt_sha256 == result.scorer_receipt.receipt_sha256
    assert record.original_score_inherited is False


# ---------------------------------------------------------------------------
# Denominator preservation across mixed outcomes
# ---------------------------------------------------------------------------


def test_mixed_batch_outcomes_preserve_the_denominator() -> None:
    context = _context()
    candidates = (
        _successor(context, "good-0", SHA_2),
        replace(
            _successor(context, "prep-fail", SHA_3),
            topology_sha256=SHA_4,
        ),
        _successor(context, "score-fail", SHA_4),
        _successor(context, "nonfinite", SHA_5),
        _successor(context, "good-4", SHA_6),
    )
    scorer = _scorer(
        context,
        fail_proposal_indices=frozenset({2}),
        nonfinite_proposal_indices=frozenset({3}),
    )
    result = score_external_batch(
        build_external_scoring_batch(context, candidates),
        scorer=scorer,
    )

    assert [row.candidate_id for row in result.rows] == [
        "good-0",
        "prep-fail",
        "score-fail",
        "nonfinite",
        "good-4",
    ]
    assert [row.proposal_index for row in result.rows] == [0, 1, 2, 3, 4]
    assert result.requested_count == 5
    assert result.pass_count == 2
    assert result.failed_count == 3
    assert result.prep_failed_count == 1
    assert result.score_failed_count == 2
    assert result.not_run_count == 0
    assert result.call_attempted_count == 4
    assert result.rows[0].call_attempted is True
    assert result.rows[1].stage == "PREP"
    assert result.rows[1].call_attempted is False
    assert result.rows[1].score is None
    assert result.rows[2].score_status == SCORE_FAILED
    assert result.rows[2].error_code == SCORER_RAISED
    assert result.rows[3].score_status == SCORE_FAILED
    assert result.rows[3].error_code == NON_FINITE_SCORE
    assert scorer.call_count == 4

    summary = result.summary()
    assert summary["requested_count"] == 5
    assert summary["denominator_preserved"] is True
    assert (
        summary["pass_count"] + summary["failed_count"] + summary["not_run_count"]
        == summary["requested_count"]
    )
    result.assert_denominator()

    # Every scored or score-failed successor row can become its own record; a
    # prep failure has no scorer-valid coordinate evidence and must stay in the
    # batch accounting rather than being turned into a fabricated record.
    assert SuccessorScoreRecord.from_scoring_row(
        result.rows[0], target_id=context.target_id
    ).score == result.rows[0].score
    assert SuccessorScoreRecord.from_scoring_row(
        result.rows[2], target_id=context.target_id
    ).failure is not None
    assert SuccessorScoreRecord.from_scoring_row(
        result.rows[3], target_id=context.target_id
    ).failure is not None
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        SuccessorScoreRecord.from_scoring_row(
            result.rows[1], target_id=context.target_id
        )
    assert excinfo.value.code == "INVALID_RECORD"
