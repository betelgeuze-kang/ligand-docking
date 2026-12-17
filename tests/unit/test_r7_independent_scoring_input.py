"""Independent adversarial QA for the R7-SF external scoring input contract.

Only synthetic geometry and placeholder digests are used.  No CASF input, real
receptor/ligand, NativeScorerV1 call, docking, scoring, or minimisation runs here.
Agent B's modules are imported read-only; if a module is not present yet the whole
module skips rather than failing.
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
    ExternalPoseAdapterError,
    adapt_external_pose,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (  # noqa: E402
    MAX_EXTERNAL_SCORE_CALLS_PER_TARGET,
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
    ExternalScoringContextError,
    ExternalScoringContextMismatch,
    require_same_context,
)
from betelgeuze_engine_v2.docking.successor_score_record import (  # noqa: E402
    SCORE_FAILED,
    SCORED,
    SUCCESSOR_SCORE_RECORD_CONTRACT,
    SuccessorScoreFailure,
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


def _candidate(context: ExternalScoringContext, **overrides):
    payload = {
        "context": context,
        "candidate_id": "qa-candidate-1",
        "coordinates": TOPOLOGY_COORDINATES,
        "elements": TOPOLOGY_ELEMENTS,
    }
    payload.update(overrides)
    return make_external_pose_input(**payload)


def _expect_adapter_error(code: str, candidate, context) -> None:
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        adapt_external_pose(candidate, context)
    assert excinfo.value.code == code


def _scorer(context: ExternalScoringContext, **kwargs) -> MockExternalScorer:
    return MockExternalScorer(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        config_fingerprint_sha256=context.scorer_config_sha256,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Scoring context integrity
# ---------------------------------------------------------------------------

CONTEXT_MUTATIONS = (
    ("receptor_system_sha256", {"receptor_system_sha256": SHA_1}),
    ("receptor_atom_count", {"receptor_atom_count": 101}),
    ("ligand_topology", {"ligand_topology": _topology(system_sha256=SHA_2)}),
    ("ligand_partial_charges_sha256", {"ligand_partial_charges_sha256": SHA_5}),
    ("charge_model", {"charge_model": "am1-bcc"}),
    ("reference", {"reference": _reference(coordinate_frame_id="other-frame")}),
    ("pocket_definition_sha256", {"pocket_definition_sha256": SHA_8}),
    ("scorer_id", {"scorer_id": "other-scorer"}),
    ("scorer_version", {"scorer_version": "2.0.0"}),
    ("scorer_config_sha256", {"scorer_config_sha256": SHA_1}),
    ("problem_fingerprint_sha256", {"problem_fingerprint_sha256": SHA_2}),
    ("search_space_fingerprint_sha256", {"search_space_fingerprint_sha256": SHA_3}),
)


@pytest.mark.parametrize("field,change", CONTEXT_MUTATIONS, ids=[m[0] for m in CONTEXT_MUTATIONS])
def test_context_fingerprint_binds_every_binding_field(field, change) -> None:
    base = _context()
    changed = _context(**change)
    assert changed.fingerprint_sha256 != base.fingerprint_sha256
    with pytest.raises(ExternalScoringContextMismatch):
        base.assert_same_context(changed)
    assert require_same_context(base, base) is base


def test_require_same_context_reports_the_mixed_field() -> None:
    first = _context()
    second = _context(reference=_reference(reference_ligand_sha256=SHA_1))
    with pytest.raises(ExternalScoringContextMismatch) as excinfo:
        require_same_context(first, second)
    assert "reference" in str(excinfo.value)
    with pytest.raises(ExternalScoringContextMismatch) as excinfo:
        first.assert_same_context(_context(receptor_system_sha256=SHA_2))
    assert "receptor_system_sha256" in str(excinfo.value)


def test_require_context_fingerprint_rejects_unknown_or_foreign_digest() -> None:
    context = _context()
    context.require_context_fingerprint(context.fingerprint_sha256)
    with pytest.raises(ExternalScoringContextMismatch):
        context.require_context_fingerprint(SHA_4)
    with pytest.raises(ExternalScoringContextError):
        context.require_context_fingerprint("not-a-sha")
    with pytest.raises(ExternalScoringContextError):
        _context(contract="r7-sf-external-scoring-context/0.0.0")


def test_scorer_identity_mismatch_is_detected() -> None:
    context = _context()
    assert context.assert_scorer_identity(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        config_fingerprint_sha256=context.scorer_config_sha256,
    ) is None
    with pytest.raises(ExternalScoringContextMismatch):
        context.assert_scorer_identity(
            scorer_id=context.scorer_id,
            scorer_version=context.scorer_version,
            config_fingerprint_sha256=SHA_4,
        )
    with pytest.raises(ExternalScoringContextMismatch):
        context.assert_scorer_identity(
            scorer_id="other",
            scorer_version=context.scorer_version,
            config_fingerprint_sha256=context.scorer_config_sha256,
        )


def test_context_rejects_malformed_identity_fields() -> None:
    with pytest.raises(ExternalScoringContextError):
        _context(target_id="NOTAPDB")
    with pytest.raises(ExternalScoringContextError):
        _context(receptor_atom_count=0)
    with pytest.raises(ExternalScoringContextError):
        _context(receptor_system_sha256="A" * 64)
    with pytest.raises(ExternalScoringContextError):
        _context(scorer_id="has space")
    with pytest.raises(ExternalScoringContextError):
        _topology(elements=("C", "O"), formal_charges=(0, 0, 0))
    with pytest.raises(ExternalScoringContextError):
        _topology(bonds=((0, 0),))
    with pytest.raises(ExternalScoringContextError):
        _reference(coordinate_frame_id="frame with space")


# ---------------------------------------------------------------------------
# External pose adapter integrity
# ---------------------------------------------------------------------------

def test_valid_pose_adapts_to_canonical_order() -> None:
    context = _context()
    candidate = _candidate(context)
    binding = adapt_external_pose(candidate, context)
    proposal = binding.proposal
    assert [tuple(row) for row in proposal.coordinates.tolist()] == list(TOPOLOGY_COORDINATES)
    assert binding.source_kind == ORIGINAL_POSE
    assert binding.proposal_fingerprint_sha256 == proposal.fingerprint_sha256


def test_atom_order_permutation_requires_consistent_mapping() -> None:
    context = _context()
    order = (2, 0, 1)  # candidate position -> topology index
    elements = tuple(TOPOLOGY_ELEMENTS[index] for index in order)
    coordinates = tuple(TOPOLOGY_COORDINATES[index] for index in order)
    permuted = _candidate(
        context,
        candidate_id="permuted",
        elements=elements,
        coordinates=coordinates,
        atom_mapping=order,
    )
    binding = adapt_external_pose(permuted, context)
    assert [tuple(row) for row in binding.proposal.coordinates.tolist()] == list(TOPOLOGY_COORDINATES)

    unmapped = _candidate(
        context,
        candidate_id="unmapped-permutation",
        elements=elements,
        coordinates=coordinates,
    )
    _expect_adapter_error(IDENTITY_MISMATCH, unmapped, context)


def test_element_composition_mismatch_is_rejected() -> None:
    context = _context()
    swapped = _candidate(context, elements=("O", "C", "H"))
    _expect_adapter_error(IDENTITY_MISMATCH, swapped, context)
    extra = _candidate(
        context,
        elements=("C", "O", "H", "H"),
        coordinates=TOPOLOGY_COORDINATES + ((0.0, 0.0, 2.0),),
    )
    _expect_adapter_error(INVALID_CANDIDATE, extra, context)
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        _candidate(context, atom_mapping=(0, 0, 1))
    assert excinfo.value.code == INVALID_CANDIDATE


def test_digest_and_reference_tampering_is_rejected() -> None:
    context = _context()
    candidate = _candidate(context)
    for field in (
        "topology_sha256",
        "partial_charges_sha256",
        "reference_sha256",
    ):
        tampered = replace(candidate, **{field: SHA_4})
        _expect_adapter_error(IDENTITY_MISMATCH, tampered, context)
    foreign_context = replace(candidate, context_fingerprint_sha256=SHA_4)
    _expect_adapter_error(POCKET_CONTEXT_MISMATCH, foreign_context, context)
    foreign_frame = replace(candidate, coordinate_frame_id="other-frame")
    _expect_adapter_error(IDENTITY_MISMATCH, foreign_frame, context)
    other_target = replace(candidate, target_id="2xyz")
    _expect_adapter_error(IDENTITY_MISMATCH, other_target, context)


def test_original_and_successor_source_kind_enforcement() -> None:
    context = _context()
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        _candidate(context, source_receipt_sha256=SHA_4)
    assert excinfo.value.code == INVALID_CANDIDATE
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        _candidate(context, source_kind=SUCCESSOR, source_receipt_sha256=None)
    assert excinfo.value.code == INVALID_CANDIDATE
    successor = _candidate(
        context,
        candidate_id="successor-1",
        source_kind=SUCCESSOR,
        source_receipt_sha256=SHA_4,
    )
    binding = adapt_external_pose(successor, context)
    assert binding.source_kind == SUCCESSOR
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        replace(successor, source_kind="PARENT")
    assert excinfo.value.code == INVALID_CANDIDATE


def test_geometry_and_units_fail_closed() -> None:
    context = _context()
    stretched = _candidate(
        context,
        coordinates=((0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (-0.36, 1.03, 0.0)),
    )
    _expect_adapter_error(INVALID_CANDIDATE, stretched, context)
    overlap = _candidate(
        context,
        coordinates=((0.0, 0.0, 0.0), (1.43, 0.0, 0.0), (0.1, 0.0, 0.0)),
    )
    _expect_adapter_error(INVALID_CANDIDATE, overlap, context)
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        _candidate(context, units="nanometer")
    assert excinfo.value.code == INVALID_CANDIDATE
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        _candidate(context, coordinates=((0.0, 0.0, float("nan")),) + TOPOLOGY_COORDINATES[1:])
    assert excinfo.value.code == INVALID_CANDIDATE


# ---------------------------------------------------------------------------
# Batch accounting and score records
# ---------------------------------------------------------------------------

def test_batch_keeps_failed_prep_candidates_in_the_denominator() -> None:
    context = _context()
    good = _candidate(context, candidate_id="good")
    bad = replace(
        _candidate(context, candidate_id="bad", proposal_index=1),
        topology_sha256=SHA_4,
    )
    batch = build_external_scoring_batch(context, (good, bad))
    result = score_external_batch(batch, scorer=_scorer(context))
    assert result.requested_count == 2
    assert result.pass_count == 1
    assert result.failed_count == 1
    assert result.prep_failed_count == 1
    assert result.rows[0].score_status == SCORED
    assert result.rows[1].score_status == "NOT_SCORED"
    assert result.rows[1].stage == "PREP"
    assert result.rows[1].call_attempted is False
    with pytest.raises(ValueError):
        ExternalScoringBatchInput(
            target_id=context.target_id,
            context=context,
            candidates=(good, good),
        )


def test_batch_rejects_mixed_contexts_and_duplicate_proposals() -> None:
    context = _context()
    other = _context(receptor_system_sha256=SHA_2)
    first = _candidate(context, candidate_id="one")
    foreign = _candidate(other, candidate_id="two")
    with pytest.raises(ExternalScoringBatchError):
        build_external_scoring_batch(context, (first, foreign))
    with pytest.raises(ExternalScoringBatchError):
        build_external_scoring_batch(
            context,
            (first, _candidate(context, candidate_id="one", proposal_index=1)),
        )
    with pytest.raises(ExternalScoringBatchError):
        ExternalScoringBatchInput(
            target_id=context.target_id,
            context=context,
            candidates=(
                first,
                _candidate(context, candidate_id="two", proposal_index=0),
            ),
        )


def test_batch_scorer_failure_and_call_cap_are_accounted() -> None:
    context = _context()
    candidate = _candidate(context, candidate_id="fails")
    failed = score_external_batch(
        build_external_scoring_batch(context, (candidate,)),
        scorer=_scorer(context, fail_proposal_indices=frozenset({0})),
    )
    row = failed.rows[0]
    assert row.row_status == "FAILED"
    assert row.score_status == SCORE_FAILED
    assert row.score is None
    assert row.call_attempted is True
    assert row.error_code == "SCORER_RAISED"

    total = MAX_EXTERNAL_SCORE_CALLS_PER_TARGET + 2
    candidates = tuple(
        _candidate(context, candidate_id=f"candidate-{index}", proposal_index=index)
        for index in range(total)
    )
    capped = score_external_batch(
        build_external_scoring_batch(context, candidates),
        scorer=_scorer(context),
    )
    assert capped.requested_count == total
    assert capped.not_run_count == 2
    assert capped.eligible_count == MAX_EXTERNAL_SCORE_CALLS_PER_TARGET
    assert capped.rows[-1].row_status == "NOT_RUN"
    assert capped.rows[-1].stage == "CAP"
    assert capped.rows[-1].call_attempted is False
    capped.assert_denominator()


def test_successor_score_record_never_inherits_an_original_score() -> None:
    context = _context()
    original_row = score_external_batch(
        build_external_scoring_batch(context, (_candidate(context, candidate_id="original-1"),)),
        scorer=_scorer(context),
    ).rows[0]
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        SuccessorScoreRecord.from_scoring_row(original_row, target_id=context.target_id)
    assert excinfo.value.code == "ORIGINAL_SCORE_INHERITANCE"

    successor_row = score_external_batch(
        build_external_scoring_batch(
            context,
            (
                _candidate(
                    context,
                    candidate_id="successor-1",
                    source_kind=SUCCESSOR,
                    source_receipt_sha256=SHA_2,
                ),
            ),
        ),
        scorer=_scorer(context),
    ).rows[0]
    record = SuccessorScoreRecord.from_scoring_row(successor_row, target_id=context.target_id)
    assert record.score_status == SCORED
    assert record.score == successor_row.score
    assert record.original_score_inherited is False
    assert record.contract == SUCCESSOR_SCORE_RECORD_CONTRACT
    assert record.record_sha256 == record.to_dict()["record_sha256"]
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(record, source_kind=ORIGINAL_POSE)
    assert excinfo.value.code == "ORIGINAL_SCORE_INHERITANCE"


def test_scorer_receipt_cannot_alias_search_receipt() -> None:
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        SuccessorScoreRecord.scored(
            target_id="1abc",
            candidate_id="successor-1",
            source_search_receipt_sha256=SHA_2,
            source_coordinate_evidence_sha256=SHA_3,
            context_fingerprint_sha256=SHA_5,
            proposal_fingerprint_sha256=SHA_4,
            scorer_receipt_sha256=SHA_2,
            score=-1.0,
            backend_id="qa-mock-backend",
            scorer_config_fingerprint_sha256=SHA_8,
        )
    assert excinfo.value.code == "SCORE_NOT_INDEPENDENT"


def test_successor_record_requires_own_proposal_score_and_failure_shape() -> None:
    base = {
        "target_id": "1abc",
        "candidate_id": "successor-1",
        "source_search_receipt_sha256": SHA_2,
        "source_coordinate_evidence_sha256": SHA_3,
        "context_fingerprint_sha256": SHA_5,
        "backend_id": "qa-mock-backend",
        "scorer_config_fingerprint_sha256": SHA_8,
    }
    record = SuccessorScoreRecord.scored(
        **base,
        proposal_fingerprint_sha256=SHA_4,
        scorer_receipt_sha256=SHA_6,
        score=-1.25,
    )
    assert record.score == -1.25
    assert record.score_binary64_hex
    with pytest.raises(SuccessorScoreRecordError):
        replace(record, score=None)
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(
            record,
            score_status=SCORE_FAILED,
            failure=SuccessorScoreFailure(stage="SCORE", code="X", message="x"),
        )
    assert excinfo.value.code == "SCORE_NOT_INDEPENDENT"
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(record, score_status="NOT_SCORED", score=-1.0)
    assert excinfo.value.code == "SCORE_NOT_INDEPENDENT"


def test_scored_successor_requires_backend_and_config_fingerprint() -> None:
    """A score must name the backend and config that produced it (Wave 2)."""
    common = {
        "target_id": "1abc",
        "candidate_id": "successor-1",
        "source_search_receipt_sha256": SHA_2,
        "source_coordinate_evidence_sha256": SHA_3,
        "context_fingerprint_sha256": SHA_5,
        "proposal_fingerprint_sha256": SHA_4,
        "scorer_receipt_sha256": SHA_6,
        "score": -1.0,
    }
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        SuccessorScoreRecord.scored(**common)
    assert excinfo.value.code == "INVALID_RECORD"
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        SuccessorScoreRecord.scored(
            **common, backend_id="qa-backend", scorer_config_fingerprint_sha256=None
        )
    assert excinfo.value.code == "INVALID_RECORD"
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        SuccessorScoreRecord.scored(
            **common, backend_id="qa backend", scorer_config_fingerprint_sha256=SHA_8
        )
    assert excinfo.value.code == "INVALID_RECORD"
    record = SuccessorScoreRecord.scored(
        **common, backend_id="qa-backend", scorer_config_fingerprint_sha256=SHA_8
    )
    assert record.to_dict()["backend_id"] == "qa-backend"
    assert record.to_dict()["scorer_config_fingerprint_sha256"] == SHA_8
    with pytest.raises(SuccessorScoreRecordError) as excinfo:
        replace(record, backend_id=None)
    assert excinfo.value.code == "INVALID_RECORD"
