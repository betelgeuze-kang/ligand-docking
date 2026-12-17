"""Wave 2 tests for context reuse plus backend/config score provenance fields."""

from __future__ import annotations


import pytest

from betelgeuze_engine_v2.docking.external_pose_adapter import (
    SUCCESSOR,
    ExternalPoseAdapterError,
    INVALID_CANDIDATE,
    adapt_external_pose,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    FAILED,
    NOT_SCORED,
    PREP,
    MockExternalScorer,
    SCORED,
    SCORE_FAILED,
    build_external_scoring_batch,
    score_external_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (
    ExternalScoringContextMixError,
    SharedExternalScoringContextRegistry,
    create_external_scoring_context,
)
from betelgeuze_engine_v2.docking.successor_score_record import (
    SCORE_FAILED as RECORD_SCORE_FAILED,
    SCORED as RECORD_SCORED,
    SuccessorScoreRecord,
    SuccessorScoreRecordError,
)

from tests.unit.r7_sf_fixtures import (
    SHA_A,
    SHA_B,
    SHA_F,
    pose_input,
    scoring_context,
    score_successor_row,
)


def test_context_factory_matches_direct_construction() -> None:
    context = scoring_context()
    created = create_external_scoring_context(
        target_id=context.target_id,
        receptor_system_sha256=context.receptor_system_sha256,
        receptor_atom_count=context.receptor_atom_count,
        ligand_topology=context.ligand_topology,
        ligand_partial_charges_sha256=context.ligand_partial_charges_sha256,
        charge_model=context.charge_model,
        reference=context.reference,
        pocket_definition_sha256=context.pocket_definition_sha256,
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        scorer_config_sha256=context.scorer_config_sha256,
        problem_fingerprint_sha256=context.problem_fingerprint_sha256,
        search_space_fingerprint_sha256=context.search_space_fingerprint_sha256,
    )
    assert created == context
    assert created.fingerprint_sha256 == context.fingerprint_sha256
    assert created.to_dict() == context.to_dict()


def test_context_registry_reuses_one_shared_context_per_target() -> None:
    registry = SharedExternalScoringContextRegistry()
    first = registry.acquire(scoring_context())
    second = registry.acquire(scoring_context())
    assert first == second
    assert second is first
    assert registry.created_count == 1
    assert registry.reused_count == 1
    assert registry.target_ids == ("1abc",)

    other_target = registry.acquire(scoring_context(target_id="2xyz"))
    assert other_target.target_id == "2xyz"
    assert other_target is not first
    assert registry.created_count == 2
    assert registry.target_ids == ("1abc", "2xyz")


def test_context_registry_rejects_mixing_a_different_context() -> None:
    registry = SharedExternalScoringContextRegistry()
    registry.acquire(scoring_context())
    different = scoring_context(receptor_system_sha256=SHA_B)
    with pytest.raises(ExternalScoringContextMixError) as exc:
        registry.acquire(different)
    assert exc.value.code == "CONTEXT_MIXING"
    assert registry.created_count == 1
    assert registry.reused_count == 0
    with pytest.raises(TypeError):
        registry.acquire(object())


def test_context_registry_is_thread_safe() -> None:
    from concurrent.futures import ThreadPoolExecutor

    registry = SharedExternalScoringContextRegistry()

    def acquire(_index):
        return registry.acquire(scoring_context())

    with ThreadPoolExecutor(max_workers=8) as pool:
        contexts = list(pool.map(acquire, range(32)))
    assert all(context is contexts[0] for context in contexts)
    assert registry.created_count == 1
    assert registry.reused_count == 31


def test_batch_rows_and_records_carry_backend_and_config_identity() -> None:
    context = scoring_context()
    scorer = MockExternalScorer(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        config_fingerprint_sha256=context.scorer_config_sha256,
        backend_id="mock-backend-z",
    )
    batch = build_external_scoring_batch(
        context,
        (
            pose_input(context, candidate_id="original-backend"),
            pose_input(
                context,
                candidate_id="successor-backend",
                source_kind=SUCCESSOR,
                source_receipt_sha256=SHA_F,
            ),
        ),
    )
    result = score_external_batch(batch, scorer=scorer)
    assert [row.backend_id for row in result.rows] == [
        "mock-backend-z",
        "mock-backend-z",
    ]
    assert [row.scorer_config_fingerprint_sha256 for row in result.rows] == [
        context.scorer_config_sha256,
        context.scorer_config_sha256,
    ]
    assert all(row.score_status == SCORED for row in result.rows)
    assert result.rows[0].to_dict()["backend_id"] == "mock-backend-z"

    record = SuccessorScoreRecord.from_scoring_row(result.rows[1], target_id=context.target_id)
    assert record.score_status == RECORD_SCORED
    assert record.backend_id == "mock-backend-z"
    assert record.scorer_config_fingerprint_sha256 == context.scorer_config_sha256
    assert record.to_dict()["backend_id"] == "mock-backend-z"
    assert record.original_score_inherited is False


def test_backend_id_defaults_to_scorer_id() -> None:
    context = scoring_context()
    row = score_successor_row(context, candidate_id="default-backend")
    assert row.backend_id == context.scorer_id
    assert row.scorer_config_fingerprint_sha256 == context.scorer_config_sha256


def test_scoring_rows_require_backend_and_config_provenance() -> None:
    context = scoring_context()
    row = score_successor_row(context)
    record = SuccessorScoreRecord.from_scoring_row(row, target_id=context.target_id)

    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreRecord.scored(
            target_id=context.target_id,
            candidate_id="no-backend",
            source_search_receipt_sha256=SHA_F,
            source_coordinate_evidence_sha256=record.source_coordinate_evidence_sha256,
            context_fingerprint_sha256=context.fingerprint_sha256,
            proposal_fingerprint_sha256=record.proposal_fingerprint_sha256,
            scorer_receipt_sha256=row.scorer_receipt_sha256,
            score=row.score,
            backend_id=None,
            scorer_config_fingerprint_sha256=context.scorer_config_sha256,
        )
    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreRecord.scored(
            target_id=context.target_id,
            candidate_id="no-config",
            source_search_receipt_sha256=SHA_F,
            source_coordinate_evidence_sha256=record.source_coordinate_evidence_sha256,
            context_fingerprint_sha256=context.fingerprint_sha256,
            proposal_fingerprint_sha256=record.proposal_fingerprint_sha256,
            scorer_receipt_sha256=row.scorer_receipt_sha256,
            score=row.score,
            backend_id="backend-q",
            scorer_config_fingerprint_sha256=None,
        )


def test_score_failed_record_carries_backend_and_failure() -> None:
    context = scoring_context()
    batch = build_external_scoring_batch(
        context,
        (
            pose_input(
                context,
                candidate_id="successor-score-failed",
                source_kind=SUCCESSOR,
                source_receipt_sha256=SHA_F,
            ),
        ),
    )
    result = score_external_batch(
        batch,
        scorer=MockExternalScorer(
            scorer_id=context.scorer_id,
            scorer_version=context.scorer_version,
            config_fingerprint_sha256=context.scorer_config_sha256,
            backend_id="mock-backend-z",
            fail_proposal_indices=frozenset({0}),
        ),
    )
    row = result.rows[0]
    assert row.score_status == SCORE_FAILED
    record = SuccessorScoreRecord.from_scoring_row(row, target_id=context.target_id)
    assert record.score_status == RECORD_SCORE_FAILED
    assert record.failure is not None
    assert record.backend_id == "mock-backend-z"
    assert record.scorer_config_fingerprint_sha256 == context.scorer_config_sha256
    assert record.to_dict()["failure_code"] == row.error_code
    assert record.original_score_inherited is False


def test_prep_failure_rows_are_not_scorer_attempts() -> None:
    context = scoring_context()
    broken = pose_input(
        context,
        candidate_id="broken-prep",
        coordinates=(
            (0.0, 0.0, 0.0),
            (5.0, 0.0, 0.0),
            (-0.36, 1.03, 0.0),
            (-0.36, -0.51, 0.89),
            (-0.36, -0.51, -0.89),
            (5.0, 2.0, 0.0),
        ),
    )
    result = score_external_batch(
        build_external_scoring_batch(context, (broken,)),
        scorer=MockExternalScorer(
            scorer_id=context.scorer_id,
            scorer_version=context.scorer_version,
            config_fingerprint_sha256=context.scorer_config_sha256,
            backend_id="mock-backend-z",
        ),
    )
    row = result.rows[0]
    assert row.row_status == FAILED
    assert row.error_code == INVALID_CANDIDATE
    assert row.stage == PREP
    assert row.score_status == NOT_SCORED
    assert row.call_attempted is False
    assert row.backend_id == "mock-backend-z"
    assert row.scorer_config_fingerprint_sha256 == context.scorer_config_sha256
    with pytest.raises(ExternalPoseAdapterError) as exc:
        adapt_external_pose(broken, context)
    assert exc.value.code == INVALID_CANDIDATE


def test_not_scored_record_is_explicit_and_has_no_score() -> None:
    context = scoring_context()
    record = SuccessorScoreRecord.not_scored(
        target_id=context.target_id,
        candidate_id="not-scored-yet",
        source_search_receipt_sha256=SHA_F,
        source_coordinate_evidence_sha256=SHA_A,
        context_fingerprint_sha256=context.fingerprint_sha256,
    )
    assert record.score_status == "NOT_SCORED"
    assert record.score is None
    assert record.original_score_inherited is False
    assert "score" in record.to_dict()
    assert record.to_dict()["score"] is None
