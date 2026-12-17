"""Tests for the R7-SF batch accounting, scorer seam, and cost proxy."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from betelgeuze_engine_v2.docking.external_pose_adapter import (
    IDENTITY_MISMATCH,
    INVALID_CANDIDATE,
    ORIGINAL_POSE,
    POCKET_CONTEXT_MISMATCH,
    SUCCESSOR,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    CALL_CAP_EXCEEDED,
    COST_MODEL_ID,
    EXTERNAL_SCORER_SEAM,
    FAILED,
    MAX_EXTERNAL_SCORE_CALLS_PER_TARGET,
    NON_FINITE_SCORE,
    NOT_RUN,
    PASS,
    SCORE_CONTRACT_VIOLATION,
    SCORED,
    SCORE_FAILED,
    SCORER_CONTRACT_VIOLATION,
    SCORER_RAISED,
    ExternalScoringBatchError,
    ExternalScoringBatchInput,
    ExternalScoringRow,
    ExternalScorerSeamError,
    build_external_scoring_batch,
    estimate_external_scoring_cost,
    make_external_pose_input,
    score_external_batch,
    validate_external_scorer,
)

from tests.unit.r7_sf_fixtures import (
    METHANOL_COORDINATES,
    SHA_A,
    SHA_F,
    mock_scorer,
    pose_input,
    scoring_context,
    score_original_row,
)


def _batch(context, candidates):
    return build_external_scoring_batch(context, tuple(candidates))


def test_original_and_successor_inputs_are_independent() -> None:
    context = scoring_context()
    original = pose_input(context, candidate_id="original-pose")
    successor = pose_input(
        context,
        candidate_id="successor-pose",
        source_kind=SUCCESSOR,
        source_receipt_sha256=SHA_F,
    )
    assert original.source_kind == ORIGINAL_POSE
    assert successor.source_kind == SUCCESSOR
    assert original.source_receipt_sha256 is None
    assert successor.source_receipt_sha256 == SHA_F
    assert not hasattr(original, "score")
    assert not hasattr(successor, "score")

    batch = _batch(context, (original, successor))
    assert not hasattr(batch, "score")
    result = score_external_batch(batch, scorer=mock_scorer(context))
    first, second = result.rows
    assert first.source_kind == ORIGINAL_POSE
    assert second.source_kind == SUCCESSOR
    assert first.source_receipt_sha256 is None
    assert second.source_receipt_sha256 == SHA_F
    assert first.row_status == second.row_status == PASS
    assert first.score_status == second.score_status == SCORED
    assert "original_score" not in result.to_dict()
    assert "original_score" not in first.to_dict()
    assert first.score is not None and second.score is not None
    assert first.proposal_fingerprint_sha256 != second.proposal_fingerprint_sha256
    assert first.to_dict()["call_attempted"] is True


def test_batch_propagates_candidate_identity_and_context() -> None:
    context = scoring_context()
    candidate = pose_input(context, candidate_id="candidate-x")
    row = score_original_row(context, candidate_id="candidate-x")
    assert row.candidate_id == "candidate-x"
    assert row.context_fingerprint_sha256 == context.fingerprint_sha256
    assert row.candidate_identity_sha256 == candidate.candidate_identity_sha256
    assert row.mapping_sha256 == candidate.mapping_sha256
    assert row.topology_structure_sha256 == (
        context.ligand_topology.structure_sha256
    )
    assert row.reference_fingerprint_sha256 == (
        context.reference.fingerprint_sha256
    )
    assert len(row.proposal_fingerprint_sha256 or "") == 64
    assert len(row.coordinate_evidence_sha256 or "") == 64


def test_batch_accounts_for_prep_failures_without_calling_scorer() -> None:
    context = scoring_context()
    valid = pose_input(context, candidate_id="valid")
    broken = pose_input(
        context,
        candidate_id="broken-geometry",
        coordinates=(
            (0.0, 0.0, 0.0),
            (5.0, 0.0, 0.0),
            (-0.36, 1.03, 0.0),
            (-0.36, -0.51, 0.89),
            (-0.36, -0.51, -0.89),
            (5.0, 2.0, 0.0),
        ),
    )
    scorer = mock_scorer(context)
    result = score_external_batch(
        _batch(context, (valid, broken)),
        scorer=scorer,
    )
    assert result.requested_count == 2
    assert result.pass_count == 1
    assert result.failed_count == 1
    assert result.prep_failed_count == 1
    assert result.score_failed_count == 0
    assert result.call_attempted_count == 1
    assert scorer.call_count == 1
    failed = result.rows[1]
    assert failed.row_status == FAILED
    assert failed.stage == "PREP"
    assert failed.error_code == INVALID_CANDIDATE
    assert failed.score is None
    assert failed.call_attempted is False
    assert result.summary()["failure_reasons"] == {
        f"FAILED:{INVALID_CANDIDATE}": 1
    }
    result.assert_denominator()


@pytest.mark.parametrize(
    ("scorer_kwargs", "error_code"),
    [
        ({"fail_proposal_indices": frozenset({0})}, SCORER_RAISED),
        (
            {"nonfinite_proposal_indices": frozenset({0})},
            NON_FINITE_SCORE,
        ),
        (
            {"violation_proposal_indices": frozenset({0})},
            SCORER_CONTRACT_VIOLATION,
        ),
    ],
)
def test_batch_accounts_for_each_scoring_failure(scorer_kwargs, error_code) -> None:
    context = scoring_context()
    batch = _batch(
        context,
        (
            pose_input(
                context,
                candidate_id="successor-failure",
                source_kind=SUCCESSOR,
                source_receipt_sha256=SHA_F,
            ),
        ),
    )
    result = score_external_batch(
        batch, scorer=mock_scorer(context, **scorer_kwargs)
    )
    row = result.rows[0]
    assert row.row_status == FAILED
    assert row.score_status == SCORE_FAILED
    assert row.stage == "SCORE"
    assert row.error_code == error_code
    assert row.error_message
    assert row.score is None
    assert row.scorer_receipt_sha256 is not None
    assert row.call_attempted is True
    assert result.summary()["failure_reasons"] == {f"FAILED:{error_code}": 1}
    result.assert_denominator()


def test_batch_survives_float_conversion_failure() -> None:
    class OverflowScorer:
        external_scorer_seam = EXTERNAL_SCORER_SEAM
        scorer_id = "mock-external-scorer"
        scorer_version = "1.0.0"
        config_fingerprint_sha256 = "b" * 64
        receipt_sha256 = SHA_A

        def score(self, proposal, *, context):
            # A real number whose float conversion overflows.
            return 10**400

    context = scoring_context()
    result = score_external_batch(
        _batch(context, (pose_input(context),)), scorer=OverflowScorer()
    )
    row = result.rows[0]
    assert row.row_status == FAILED
    assert row.error_code == SCORE_CONTRACT_VIOLATION
    assert row.score is None
    assert row.call_attempted is True


def test_batch_rejects_non_real_complex_score() -> None:
    class ComplexScorer:
        external_scorer_seam = EXTERNAL_SCORER_SEAM
        scorer_id = "mock-external-scorer"
        scorer_version = "1.0.0"
        config_fingerprint_sha256 = "b" * 64
        receipt_sha256 = SHA_A

        def score(self, proposal, *, context):
            return 1 + 2j

    context = scoring_context()
    result = score_external_batch(
        _batch(context, (pose_input(context),)), scorer=ComplexScorer()
    )
    row = result.rows[0]
    assert row.row_status == FAILED
    assert row.error_code == SCORER_CONTRACT_VIOLATION
    assert row.score is None
    assert row.call_attempted is True


def test_cap_is_enforced_and_not_run_rows_are_counted() -> None:
    context = scoring_context()
    candidates = tuple(
        pose_input(context, candidate_id=f"candidate-{index:03d}")
        for index in range(MAX_EXTERNAL_SCORE_CALLS_PER_TARGET + 1)
    )
    scorer = mock_scorer(context)
    result = score_external_batch(
        build_external_scoring_batch(context, candidates),
        scorer=scorer,
    )
    assert scorer.call_count == MAX_EXTERNAL_SCORE_CALLS_PER_TARGET
    assert result.requested_count == MAX_EXTERNAL_SCORE_CALLS_PER_TARGET + 1
    assert result.pass_count == MAX_EXTERNAL_SCORE_CALLS_PER_TARGET
    assert result.not_run_count == 1
    assert result.call_attempted_count == MAX_EXTERNAL_SCORE_CALLS_PER_TARGET
    cap_row = result.rows[-1]
    assert cap_row.row_status == NOT_RUN
    assert cap_row.stage == "CAP"
    assert cap_row.score_status == "NOT_SCORED"
    assert cap_row.error_code == CALL_CAP_EXCEEDED
    assert cap_row.call_attempted is False
    assert cap_row.score is None
    result.assert_denominator()
    summary = result.summary()
    assert summary["denominator_preserved"] is True
    assert summary["failure_reasons"] == {f"NOT_RUN:{CALL_CAP_EXCEEDED}": 1}


def test_batch_is_deterministic_and_frozen() -> None:
    context = scoring_context()
    batch = _batch(
        context,
        (
            pose_input(context, candidate_id="a"),
            pose_input(context, candidate_id="b", coordinates=METHANOL_COORDINATES),
        ),
    )
    first = score_external_batch(batch, scorer=mock_scorer(context))
    second = score_external_batch(batch, scorer=mock_scorer(context))
    assert first.result_sha256 == second.result_sha256
    assert first.rows == second.rows
    assert first.to_dict() == second.to_dict()
    with pytest.raises(FrozenInstanceError):
        first.rows = ()  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        batch.candidates = ()  # type: ignore[misc]


def test_cost_estimate_is_deterministic_and_documented() -> None:
    context = scoring_context()
    estimate = estimate_external_scoring_cost(context, candidate_count=2)
    assert estimate.model_id == COST_MODEL_ID
    assert estimate.ligand_atom_count == 6
    assert estimate.ligand_bond_count == 5
    assert estimate.ligand_pair_count == 10  # 15 pairs - 5 bonds
    assert estimate.coordinate_values_per_candidate == 18
    assert estimate.per_candidate_units == 35  # 1 call + 6 identity + 18 coords + 10 pairs
    assert estimate.target_context_units == 100
    assert estimate.eligible_score_call_count == 2
    assert estimate.proposed_cost_units == 100 + 2 * 35
    assert estimate.coordinate_values_total == 36
    assert estimate.to_dict()["timing_claim"] is False
    assert estimate == estimate_external_scoring_cost(context, candidate_count=2)
    capped = estimate_external_scoring_cost(context, candidate_count=100)
    assert capped.eligible_score_call_count == MAX_EXTERNAL_SCORE_CALLS_PER_TARGET
    assert capped.proposed_cost_units == 100 + 64 * 35
    with pytest.raises(ValueError):
        estimate_external_scoring_cost(context, candidate_count=-1)
    with pytest.raises(TypeError):
        estimate_external_scoring_cost(object(), candidate_count=1)  # type: ignore[arg-type]


def test_batch_input_rejects_cross_context_and_duplicate_candidates() -> None:
    first = scoring_context()
    second = scoring_context(pocket_definition_sha256="b" * 64)
    foreign = pose_input(second, candidate_id="foreign")
    with pytest.raises(ExternalScoringBatchError) as excinfo:
        build_external_scoring_batch(first, (foreign,))
    assert excinfo.value.code == POCKET_CONTEXT_MISMATCH

    duplicate_id = (
        pose_input(first, candidate_id="same"),
        pose_input(first, candidate_id="same"),
    )
    with pytest.raises(ExternalScoringBatchError) as excinfo:
        build_external_scoring_batch(first, duplicate_id)
    assert excinfo.value.code == INVALID_CANDIDATE

    duplicate_index = (
        pose_input(first, candidate_id="one", proposal_index=7),
        pose_input(first, candidate_id="two", proposal_index=7),
    )
    with pytest.raises(ExternalScoringBatchError) as excinfo:
        ExternalScoringBatchInput(
            target_id=first.target_id,
            context=first,
            candidates=duplicate_index,
        )
    assert excinfo.value.code == INVALID_CANDIDATE

    with pytest.raises(ExternalScoringBatchError) as excinfo:
        build_external_scoring_batch(first, ())
    assert excinfo.value.code == INVALID_CANDIDATE


def test_batch_rejects_target_mismatch() -> None:
    first = scoring_context()
    second = scoring_context(target_id="2abc")
    candidate = pose_input(second, candidate_id="other-target")
    with pytest.raises(ExternalScoringBatchError) as excinfo:
        build_external_scoring_batch(first, (candidate,))
    assert excinfo.value.code == IDENTITY_MISMATCH


def test_batch_requires_the_exact_input_type() -> None:
    context = scoring_context()
    with pytest.raises(TypeError):
        score_external_batch(object(), scorer=mock_scorer(context))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        build_external_scoring_batch(object(), ())  # type: ignore[arg-type]


def test_seam_validates_identity_signature_and_marker() -> None:
    context = scoring_context()
    receipt = validate_external_scorer(mock_scorer(context), context)
    assert receipt.scorer_id == context.scorer_id
    assert receipt.scorer_version == context.scorer_version
    assert receipt.config_fingerprint_sha256 == context.scorer_config_sha256
    assert len(receipt.receipt_sha256) == 64
    assert receipt.to_dict()["seam_contract"] == EXTERNAL_SCORER_SEAM

    with pytest.raises(ExternalScorerSeamError) as excinfo:
        validate_external_scorer(object(), context)
    assert excinfo.value.code == SCORER_CONTRACT_VIOLATION

    class MissingContext:
        external_scorer_seam = EXTERNAL_SCORER_SEAM
        scorer_id = context.scorer_id
        scorer_version = context.scorer_version
        config_fingerprint_sha256 = context.scorer_config_sha256
        receipt_sha256 = SHA_A

        def score(self, proposal):
            return 1.0

    with pytest.raises(ExternalScorerSeamError):
        validate_external_scorer(MissingContext(), context)

    class WrongIdentity(MissingContext):
        scorer_id = "not-the-context"

        def score(self, proposal, *, context):
            return 1.0

    with pytest.raises(ExternalScorerSeamError):
        validate_external_scorer(WrongIdentity(), context)

    class NotCallable:
        external_scorer_seam = EXTERNAL_SCORER_SEAM
        scorer_id = context.scorer_id
        scorer_version = context.scorer_version
        config_fingerprint_sha256 = context.scorer_config_sha256
        receipt_sha256 = SHA_A
        score = 3

    with pytest.raises(ExternalScorerSeamError):
        validate_external_scorer(NotCallable(), context)


def test_seam_failure_is_configuration_error_not_candidate_row() -> None:
    context = scoring_context()
    class WrongConfig:
        external_scorer_seam = EXTERNAL_SCORER_SEAM
        scorer_id = context.scorer_id
        scorer_version = context.scorer_version
        config_fingerprint_sha256 = SHA_A
        receipt_sha256 = SHA_F

        def score(self, proposal, *, context):
            raise AssertionError("must never be called")

    with pytest.raises(ExternalScorerSeamError):
        score_external_batch(
            _batch(context, (pose_input(context),)), scorer=WrongConfig()
        )


def test_make_external_pose_input_rejects_frame_and_units() -> None:
    context = scoring_context()
    with pytest.raises(Exception) as excinfo:
        make_external_pose_input(
            context=context,
            candidate_id="bad-frame",
            coordinates=METHANOL_COORDINATES,
            elements=("C", "O", "H", "H", "H", "H"),
            coordinate_frame_id="another-frame",
        )
    assert getattr(excinfo.value, "code", None) == IDENTITY_MISMATCH
    with pytest.raises(Exception) as excinfo:
        make_external_pose_input(
            context=context,
            candidate_id="bad-units",
            coordinates=METHANOL_COORDINATES,
            elements=("C", "O", "H", "H", "H", "H"),
            units="nanometer",
        )
    assert getattr(excinfo.value, "code", None) == INVALID_CANDIDATE


def test_original_row_rejects_search_receipt_at_row_construction() -> None:
    context = scoring_context()
    with pytest.raises(ValueError):
        ExternalScoringRow(
            candidate_id="bad-original",
            source_kind=ORIGINAL_POSE,
            source_receipt_sha256=SHA_F,
            proposal_index=0,
            row_status=PASS,
            score_status=SCORED,
            stage="SCORE",
            error_code=None,
            error_message=None,
            call_attempted=True,
            context_fingerprint_sha256=context.fingerprint_sha256,
            candidate_identity_sha256=SHA_A,
        )
