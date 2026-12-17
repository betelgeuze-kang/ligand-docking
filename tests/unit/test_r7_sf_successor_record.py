"""Tests for the independent successor score carrier."""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import replace

import pytest

from betelgeuze_engine_v2.docking.external_pose_adapter import ORIGINAL_POSE
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    CALL_CAP_EXCEEDED,
    NOT_RUN,
    NOT_SCORED,
    PREP,
    SCORE_FAILED,
    SCORED,
)
from betelgeuze_engine_v2.docking.successor_score_record import (
    BYTE_DUPLICATE,
    UNVERIFIED,
    VERIFIED,
    VERIFICATION_REJECTED,
    SuccessorScoreFailure,
    SuccessorScoreProvenance,
    SuccessorScoreRecord,
    SuccessorScoreRecordError,
)

from tests.unit.r7_sf_fixtures import (
    SHA_A,
    SHA_B,
    SHA_E,
    SHA_F,
    scoring_context,
    score_failed_row,
    score_original_row,
    score_successor_row,
)


def _not_scored_record() -> SuccessorScoreRecord:
    return SuccessorScoreRecord.not_scored(
        target_id="1abc",
        candidate_id="successor-1",
        source_search_receipt_sha256=SHA_F,
        source_coordinate_evidence_sha256=SHA_A,
        context_fingerprint_sha256=SHA_B,
        proposal_fingerprint_sha256=SHA_E,
    )


def _scored_record() -> SuccessorScoreRecord:
    return SuccessorScoreRecord.from_scoring_row(
        score_successor_row(), target_id="1abc"
    )


def test_not_scored_is_explicit_and_never_inherits_a_score() -> None:
    record = _not_scored_record()
    assert record.score_status == NOT_SCORED
    assert record.score is None
    assert record.score_binary64_hex is None
    assert record.failure is None
    assert record.original_score_inherited is False
    payload = record.to_dict()
    assert payload["score_status"] == NOT_SCORED
    assert payload["score"] is None
    assert "original_score" not in payload
    assert payload["source_kind"] == "SUCCESSOR"
    assert payload["original_score_inherited"] is False
    assert len(payload["record_sha256"]) == 64
    assert record.provenance[0].source == "adapter"
    assert {entry.source for entry in record.provenance} == {
        "adapter",
        "search",
    }
    assert json.loads(json.dumps(record.to_dict())) == record.to_dict()


def test_scored_record_uses_its_own_row_receipts() -> None:
    row = score_successor_row()
    record = SuccessorScoreRecord.from_scoring_row(row, target_id="1abc")
    assert record.score_status == SCORED
    assert record.score == row.score
    assert record.proposal_fingerprint_sha256 == row.proposal_fingerprint_sha256
    assert record.scorer_receipt_sha256 == row.scorer_receipt_sha256
    assert record.source_search_receipt_sha256 == row.source_receipt_sha256
    assert record.source_coordinate_evidence_sha256 == (
        row.coordinate_evidence_sha256
    )
    assert record.context_fingerprint_sha256 == row.context_fingerprint_sha256
    assert record.score_binary64_hex == struct.pack(">d", row.score).hex()
    assert record.to_dict()["score_binary64_hex"] == record.score_binary64_hex
    assert record.failure is None
    assert {entry.source for entry in record.provenance} == {
        "adapter",
        "scorer",
        "search",
    }
    assert record.original_score_inherited is False
    assert "original_score" not in record.to_dict()


def test_failed_score_has_a_failure_and_no_score() -> None:
    row = score_failed_row()
    record = SuccessorScoreRecord.from_scoring_row(row, target_id="1abc")
    assert record.score_status == SCORE_FAILED
    assert record.score is None
    assert record.score_binary64_hex is None
    assert record.failure is not None
    assert record.failure.stage == "SCORE"
    assert record.failure.code == "SCORER_RAISED"
    assert record.failure.message.startswith("RuntimeError:")
    assert record.scorer_receipt_sha256 == row.scorer_receipt_sha256
    assert record.proposal_fingerprint_sha256 == row.proposal_fingerprint_sha256
    assert record.to_dict()["failure"]["code"] == "SCORER_RAISED"


def test_duplicate_and_verification_provenance_are_bound() -> None:
    record = SuccessorScoreRecord.not_scored(
        target_id="1abc",
        candidate_id="successor-1",
        source_search_receipt_sha256=SHA_F,
        source_coordinate_evidence_sha256=SHA_A,
        context_fingerprint_sha256=SHA_B,
        proposal_fingerprint_sha256=SHA_E,
        duplicate_status=BYTE_DUPLICATE,
        duplicate_group_sha256=SHA_E,
        duplicate_of_candidate_id="peer",
        verification_status=VERIFIED,
        verification_receipt_sha256=SHA_A,
    )
    assert record.duplicate_status == BYTE_DUPLICATE
    assert record.duplicate_group_sha256 == SHA_E
    assert record.duplicate_of_candidate_id == "peer"
    assert record.verification_status == VERIFIED
    sources = {entry.source for entry in record.provenance}
    assert {"duplicate", "verification"} <= sources
    assert record.original_score_inherited is False


def test_rejected_verification_requires_a_receipt() -> None:
    record = SuccessorScoreRecord.not_scored(
        target_id="1abc",
        candidate_id="successor-1",
        source_search_receipt_sha256=SHA_F,
        source_coordinate_evidence_sha256=SHA_A,
        context_fingerprint_sha256=SHA_B,
        proposal_fingerprint_sha256=SHA_E,
        verification_status=VERIFICATION_REJECTED,
        verification_receipt_sha256=SHA_A,
    )
    assert record.verification_status == VERIFICATION_REJECTED
    assert any(entry.source == "verification" for entry in record.provenance)


def test_original_pose_cannot_be_a_successor_record() -> None:
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(_not_scored_record(), source_kind=ORIGINAL_POSE)
    assert excinfo.value.code == "ORIGINAL_SCORE_INHERITANCE"


def test_score_independence_is_structural() -> None:
    record = _not_scored_record()
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(record, score=1.0)
    assert excinfo.value.code == "SCORE_NOT_INDEPENDENT"

    scored = _scored_record()
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(scored, scorer_receipt_sha256=None)
    assert "scorer" in excinfo.value.message

    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(
            scored,
            scorer_receipt_sha256=scored.source_search_receipt_sha256,
        )
    assert excinfo.value.code == "SCORE_NOT_INDEPENDENT"

    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(scored, score=None)
    assert "score" in excinfo.value.message

    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(_not_scored_record(), score_status="SCORE_FAILED")
    assert "SCORE_FAILED" in str(excinfo.value)


def test_failure_status_validation() -> None:
    failure = SuccessorScoreFailure(stage=PREP, code="INVALID_CANDIDATE", message="bad")
    record = SuccessorScoreRecord.not_scored(
        target_id="1abc",
        candidate_id="successor-1",
        source_search_receipt_sha256=SHA_F,
        source_coordinate_evidence_sha256=SHA_A,
        context_fingerprint_sha256=SHA_B,
        proposal_fingerprint_sha256=SHA_E,
        failure=failure,
    )
    assert record.failure == failure
    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreFailure(stage="OTHER", code="X", message="x")
    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreFailure(stage=PREP, code="", message="x")
    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreFailure(stage=PREP, code="X", message="")
    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreFailure(stage=PREP, code="X", message="two\nlines")


def test_duplicate_and_verification_field_validation() -> None:
    base = _not_scored_record()
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(base, duplicate_status=BYTE_DUPLICATE)
    assert "duplicate group" in excinfo.value.message
    with pytest.raises(SuccessorScoreRecordError):
        replace(
            base,
            duplicate_status=BYTE_DUPLICATE,
            duplicate_group_sha256=SHA_E,
            duplicate_of_candidate_id=base.candidate_id,
        )
    with pytest.raises(SuccessorScoreRecordError):
        replace(base, duplicate_of_candidate_id="peer")
    with pytest.raises(SuccessorScoreRecordError):
        replace(base, verification_status=VERIFIED)
    with pytest.raises(SuccessorScoreRecordError):
        replace(base, verification_status=UNVERIFIED, verification_receipt_sha256=SHA_A)
    with pytest.raises(SuccessorScoreRecordError):
        replace(base, verification_status=VERIFICATION_REJECTED)


def test_not_eligible_requires_an_eligibility_failure() -> None:
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(_not_scored_record(), score_status="NOT_ELIGIBLE")
    assert "NOT_ELIGIBLE" in excinfo.value.message


def test_from_scoring_row_rejects_original_prep_and_cap_rows() -> None:
    original = score_original_row()
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        SuccessorScoreRecord.from_scoring_row(original, target_id="1abc")
    assert excinfo.value.code == "ORIGINAL_SCORE_INHERITANCE"

    context = scoring_context()
    from betelgeuze_engine_v2.docking.external_scoring_batch import (
        build_external_scoring_batch,
        score_external_batch,
    )
    from tests.unit.r7_sf_fixtures import mock_scorer, pose_input

    broken = pose_input(
        context,
        candidate_id="prep-failure",
        coordinates=(
            (0.0, 0.0, 0.0),
            (5.0, 0.0, 0.0),
            (-0.36, 1.03, 0.0),
            (-0.36, -0.51, 0.89),
            (-0.36, -0.51, -0.89),
            (5.0, 2.0, 0.0),
        ),
    )
    prep_result = score_external_batch(
        build_external_scoring_batch(context, (broken,)),
        scorer=mock_scorer(context),
    )
    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreRecord.from_scoring_row(prep_result.rows[0], target_id="1abc")

    cap_row = _cap_row(context)
    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreRecord.from_scoring_row(cap_row, target_id="1abc")


def _cap_row(context) -> "object":
    from betelgeuze_engine_v2.docking.external_scoring_batch import ExternalScoringRow

    return ExternalScoringRow(
        candidate_id="cap-candidate",
        source_kind="SUCCESSOR",
        source_receipt_sha256=SHA_F,
        proposal_index=64,
        row_status=NOT_RUN,
        score_status=NOT_SCORED,
        stage="CAP",
        error_code=CALL_CAP_EXCEEDED,
        error_message="beyond cap",
        call_attempted=False,
        context_fingerprint_sha256=context.fingerprint_sha256,
        candidate_identity_sha256=SHA_A,
    )


def test_provenance_validation_and_aliasing() -> None:
    base = _not_scored_record()
    with pytest.raises(SuccessorScoreRecordError):
        replace(base, provenance=())
    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreProvenance(source="unknown", receipt_sha256=SHA_A)
    with pytest.raises(SuccessorScoreRecordError):
        SuccessorScoreProvenance(source="search", receipt_sha256="not-a-digest")
    with pytest.raises(SuccessorScoreRecordError):
        replace(
            base,
            provenance=(
                SuccessorScoreProvenance(
                    source="search", receipt_sha256=SHA_B
                ),
            ),
        )


def test_record_hash_is_stable_and_score_sensitive() -> None:
    first = _scored_record()
    second = SuccessorScoreRecord.from_scoring_row(
        score_successor_row(), target_id="1abc"
    )
    assert first.record_sha256 == second.record_sha256
    payload = first.to_dict()
    payload.pop("record_sha256")
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    assert first.record_sha256 == hashlib.sha256(encoded).hexdigest()
    other = replace(first, score=first.score - 1.0)
    assert other.record_sha256 != first.record_sha256


def test_record_rejects_invalid_target_and_contract() -> None:
    base = _not_scored_record()
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(base, target_id="abcd")
    assert excinfo.value.code == "INVALID_RECORD"
    with pytest.raises(SuccessorScoreRecordError):
        replace(base, contract="unknown")
    with pytest.raises(SuccessorScoreRecordError):
        replace(base, score_status="UNKNOWN")
    with pytest.raises(SuccessorScoreRecordError):
        replace(base, duplicate_status="UNKNOWN")
    with pytest.raises(SuccessorScoreRecordError):
        replace(base, verification_status="UNKNOWN")
