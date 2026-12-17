"""Wave 7 MAIN tests: R7-1C search generation -> scoring handoff (synthetic only)."""

from __future__ import annotations

import hashlib

import pytest

from betelgeuze_engine_v2.docking import r7_docking_search_stage as stage
from betelgeuze_engine_v2.docking import r7_search_scoring_handoff as handoff
from betelgeuze_engine_v2.docking.external_pose_adapter import (
    ORIGINAL_POSE,
    SUCCESSOR,
    ExternalPoseInput,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import ExternalScoringBatchInput
from tests.unit.r7_sf_fixtures import (
    METHANOL_COORDINATES,
    METHANOL_ELEMENTS,
    SHA_A,
    SHA_B,
    SHA_C,
    scoring_context,
)

REQUEST = "1" * 64
ENGINE = "2" * 64
RECEIPT = "3" * 64
COORD_FRAME = "r7-fixture-frame"


def _record(
    candidate_id: str,
    *,
    generation: str = "baseline",
    seed: int = 0,
    rank: int = 0,
    search_status: str = "success",
    refinement_status: str = "applied",
    score: float = -8.0,
    score_status: str | None = None,
    pre: str | None = None,
    post: str | None = None,
) -> stage.SearchPoseRecord:
    if score_status is None:
        score_status = "scored" if refinement_status == "applied" else "not_scored"
    pre_sha = pre or hashlib.sha256(
        f"{candidate_id}:pre:{generation}:{seed}:{rank}".encode()
    ).hexdigest()
    post_sha = None
    if refinement_status == "applied":
        post_sha = post or hashlib.sha256(
            f"{candidate_id}:post:{generation}:{seed}:{rank}".encode()
        ).hexdigest()
    failed = search_status == "search_failed"
    return stage.SearchPoseRecord(
        candidate_id=candidate_id,
        seed=seed,
        rank=rank,
        generation=generation,
        search_status=search_status,
        refinement_status=refinement_status,
        score=0.0 if failed else score,
        score_status="not_scored" if failed else score_status,
        pre_coordinates_sha256=None if failed else pre_sha,
        post_coordinates_sha256=None if failed else post_sha,
    )


def _generation(generation: str, records) -> stage.SearchGeneration:
    return stage.SearchGeneration(
        generation=generation,
        request_sha256=REQUEST,
        engine_identity_sha256=ENGINE,
        rows=tuple(records),
    )


def _evidence(
    row,
    *,
    target_id: str = "1abc",
    receipt: str | None = None,
    mapping: tuple[int, ...] | None = None,
) -> handoff.SearchPoseCoordinateEvidence:
    return handoff.SearchPoseCoordinateEvidence(
        target_id=target_id,
        coordinates=METHANOL_COORDINATES,
        elements=METHANOL_ELEMENTS,
        topology_sha256=SHA_A,
        partial_charges_sha256=SHA_B,
        reference_sha256=SHA_C,
        coordinate_frame_id=COORD_FRAME,
        atom_mapping=mapping,
        source_receipt_sha256=receipt,
    )


def _build(generation, *, resolver=None, context=None):
    context = scoring_context() if context is None else context
    resolver = (lambda row: _evidence(row)) if resolver is None else resolver
    return handoff.build_search_scoring_handoff(
        generation,
        context=context,
        evidence_resolver=resolver,
        request_sha256=REQUEST,
        engine_identity_sha256=ENGINE,
    )


def test_baseline_generation_maps_to_original_pose_without_scores() -> None:
    generation = _generation(
        "baseline", [_record("candidate-b", rank=1), _record("candidate-a", rank=0)]
    )
    result = _build(generation)
    assert result.source_kind == ORIGINAL_POSE
    assert [c.candidate_id for c in result.candidates] == ["candidate-a", "candidate-b"]
    assert [c.proposal_index for c in result.candidates] == [0, 1]
    assert all(c.source_receipt_sha256 is None for c in result.candidates)
    accounting = result.accounting()
    assert accounting["total_rows"] == 2
    assert accounting["eligible_rows"] == 2
    assert accounting["excluded_rows"] == 0
    for candidate in result.candidates:
        assert isinstance(candidate, ExternalPoseInput)
        payload = candidate.identity_payload()
        assert not any("score" in key for key in payload)
    batch = result.to_batch()
    assert isinstance(batch, ExternalScoringBatchInput)
    assert batch.candidates == result.candidates
    assert result.contract == handoff.HANDOFF_CONTRACT


def test_relaxed_generation_requires_successor_receipt() -> None:
    generation = _generation("relaxed", [_record("candidate-a", generation="relaxed")])
    with pytest.raises(handoff.SearchScoringHandoffError) as error:
        _build(generation)
    assert error.value.code == handoff.SUCCESSOR_RECEIPT_REQUIRED

    ok = _build(generation, resolver=lambda row: _evidence(row, receipt=RECEIPT))
    assert ok.source_kind == SUCCESSOR
    assert ok.candidates[0].source_receipt_sha256 == RECEIPT


def test_original_pose_must_not_carry_receipt() -> None:
    generation = _generation("baseline", [_record("candidate-a")])
    with pytest.raises(handoff.SearchScoringHandoffError) as error:
        _build(generation, resolver=lambda row: _evidence(row, receipt=RECEIPT))
    assert error.value.code == handoff.ORIGINAL_RECEIPT_FORBIDDEN


def test_failed_rows_are_counted_in_denominator_and_batch_skips_them() -> None:
    failed = _record(
        "candidate-fail",
        search_status="search_failed",
        refinement_status="not_applied",
    )
    generation = _generation(
        "baseline",
        [_record("candidate-a", rank=0), failed, _record("candidate-c", rank=2)],
    )
    result = _build(generation)
    assert [c.candidate_id for c in result.candidates] == [
        "candidate-a",
        "candidate-c",
    ]
    accounting = result.accounting()
    assert accounting["total_rows"] == 3
    assert accounting["eligible_rows"] == 2
    assert accounting["excluded_rows"] == 1
    assert accounting["excluded_by_reason"] == {"SEARCH_FAILED": 1}
    assert accounting["excluded"][0]["candidate_id"] == "candidate-fail"
    assert not any("score" == key for key in accounting["excluded"][0])


def test_all_failed_generation_preserves_accounting_and_rejects_batch() -> None:
    failed = _record(
        "candidate-fail",
        search_status="search_failed",
        refinement_status="not_applied",
    )
    generation = _generation("baseline", [failed])
    result = _build(generation)
    assert result.eligible_rows == 0
    assert result.accounting()["total_rows"] == 1
    assert result.accounting()["excluded_rows"] == 1
    with pytest.raises(handoff.SearchScoringHandoffError) as error:
        result.to_batch()
    assert error.value.code == handoff.NO_ELIGIBLE_CANDIDATES


def test_cross_target_evidence_is_rejected() -> None:
    generation = _generation("baseline", [_record("candidate-a")])
    with pytest.raises(handoff.SearchScoringHandoffError) as error:
        _build(generation, resolver=lambda row: _evidence(row, target_id="2xyz"))
    assert error.value.code == handoff.TARGET_MISMATCH


def test_request_and_engine_identity_mismatch_is_rejected() -> None:
    generation = _generation("baseline", [_record("candidate-a")])
    with pytest.raises(handoff.SearchScoringHandoffError) as error:
        handoff.build_search_scoring_handoff(
            generation,
            context=scoring_context(),
            evidence_resolver=lambda row: _evidence(row),
            request_sha256="0" * 64,
            engine_identity_sha256=ENGINE,
        )
    assert error.value.code == handoff.REQUEST_MISMATCH
    with pytest.raises(handoff.SearchScoringHandoffError) as error:
        handoff.build_search_scoring_handoff(
            generation,
            context=scoring_context(),
            evidence_resolver=lambda row: _evidence(row),
            request_sha256=REQUEST,
            engine_identity_sha256="0" * 64,
        )
    assert error.value.code == handoff.ENGINE_MISMATCH


def test_multiple_seeds_select_lowest_rank_and_keep_other_rows() -> None:
    generation = _generation(
        "baseline",
        [
            _record("candidate-a", seed=0, rank=1),
            _record("candidate-a", seed=1, rank=0),
        ],
    )
    result = _build(generation)
    assert len(result.candidates) == 1
    assert result.candidates[0].candidate_id == "candidate-a"
    assert result.accounting()["excluded_by_reason"] == {"NOT_PRIMARY_POSE": 1}
    assert result.accounting()["total_rows"] == 2


def test_tied_best_rank_across_seeds_fails_closed() -> None:
    generation = _generation(
        "baseline",
        [
            _record("candidate-a", seed=0, rank=0),
            _record("candidate-a", seed=1, rank=0),
        ],
    )
    with pytest.raises(handoff.SearchScoringHandoffError) as error:
        _build(generation)
    assert error.value.code == handoff.DUPLICATE_RANK_TIE


def test_resolver_not_called_for_excluded_rows() -> None:
    failed = _record(
        "candidate-fail",
        search_status="search_failed",
        refinement_status="not_applied",
    )
    generation = _generation(
        "baseline",
        [
            _record("candidate-a", rank=0),
            _record("candidate-a", seed=1, rank=1),
            failed,
        ],
    )
    seen: list[str] = []

    def resolver(row):
        seen.append(row.candidate_id)
        return _evidence(row)

    result = _build(generation, resolver=resolver)
    assert seen == ["candidate-a"]
    assert result.eligible_rows == 1


def test_search_scores_do_not_change_candidate_identity() -> None:
    low = _build(_generation("baseline", [_record("candidate-a", score=-9.0)]))
    high = _build(_generation("baseline", [_record("candidate-a", score=-1.0)]))
    assert (
        low.candidates[0].candidate_identity_sha256
        == high.candidates[0].candidate_identity_sha256
    )
    assert low.accounting() == high.accounting()


def test_invalid_coordinate_evidence_is_rejected() -> None:
    generation = _generation("baseline", [_record("candidate-a")])

    def resolver(row):
        return handoff.SearchPoseCoordinateEvidence(
            target_id="1abc",
            coordinates=METHANOL_COORDINATES[:-1],
            elements=METHANOL_ELEMENTS,
            topology_sha256=SHA_A,
            partial_charges_sha256=SHA_B,
            reference_sha256=SHA_C,
            coordinate_frame_id=COORD_FRAME,
        )

    with pytest.raises(handoff.SearchScoringHandoffError) as error:
        _build(generation, resolver=resolver)
    assert error.value.code == handoff.EVIDENCE_INVALID


def test_atom_mapping_is_forwarded_and_batch_is_bound_to_context() -> None:
    generation = _generation("baseline", [_record("candidate-a")])
    mapping = (1, 0, 2, 3, 4, 5)
    result = _build(generation, resolver=lambda row: _evidence(row, mapping=mapping))
    candidate = result.candidates[0]
    assert candidate.atom_mapping == mapping
    batch = result.to_batch()
    assert batch.context.fingerprint_sha256 == result.context.fingerprint_sha256
    assert batch.context.target_id == result.target_id


def test_contract_payload_and_accounting_are_deterministic() -> None:
    generation = _generation("baseline", [_record("candidate-a")])
    first = _build(generation)
    second = _build(generation)
    assert first.accounting() == second.accounting()
    assert first.candidates == second.candidates
    assert first.source_kind == ORIGINAL_POSE
    assert first.generation == "baseline"
