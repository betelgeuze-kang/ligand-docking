"""Tests for the R7-SF Wave 2 external-candidate ingestion bridge."""

from __future__ import annotations

from dataclasses import replace

import pytest

from betelgeuze_engine_v2.docking.external_candidate_ingestion import (
    BINDING_MISMATCH,
    COORDINATES_MISSING,
    DECODER_CONTRACT_VIOLATION,
    DECODER_RAISED,
    IDENTITY_MISSING,
    PAYLOAD_DIGEST_MISMATCH,
    POSE_INPUT_INVALID,
    RECEIPT_POLICY,
    REFERENCE_MISSING,
    SOURCE_MISMATCH,
    SOURCE_SUPPORT_INVALID,
    TOPOLOGY_MISSING,
    ExternalCandidateIngestionError,
    bridge_decoded_candidate,
    decode_external_candidate,
    ingest_external_candidate,
)
from betelgeuze_engine_v2.docking.external_pose_adapter import (
    INVALID_CANDIDATE,
    ORIGINAL_POSE,
    SUCCESSOR,
    ExternalPoseAdapterError,
    adapt_external_pose,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    PASS,
    SCORED,
    build_external_scoring_batch,
    score_external_batch,
)

from tests.unit.r7_sf_fixtures import (
    METHANOL_COORDINATES,
    METHANOL_ELEMENTS,
    SHA_A,
    SHA_F,
    mock_scorer,
    scoring_context,
)
from tests.unit.r7_sf_wave2_fixtures import (
    SOURCE_SHA,
    candidate_source,
    decoded_candidate,
)


def _original(context, source, **kwargs):
    decoded = decoded_candidate(source, context, **kwargs)
    return ingest_external_candidate(
        source,
        decoder=lambda _source: decoded,
        source_kind=ORIGINAL_POSE,
        context=context,
    )


def test_ingested_original_and_successor_reach_adapted_proposal() -> None:
    context = scoring_context()
    source = candidate_source()
    original_pose = _original(context, source, candidate_id="candidate-original")
    successor_decoded = decoded_candidate(
        source,
        context,
        candidate_id="candidate-successor",
        coordinates=tuple(
            (x + 0.01, y, z) for x, y, z in METHANOL_COORDINATES
        ),
    )
    successor_pose = ingest_external_candidate(
        source,
        decoder=lambda _source: successor_decoded,
        source_kind=SUCCESSOR,
        context=context,
        search_receipt_sha256=SHA_F,
    )
    assert original_pose.source_kind == ORIGINAL_POSE
    assert original_pose.source_receipt_sha256 is None
    assert successor_pose.source_kind == SUCCESSOR
    assert successor_pose.source_receipt_sha256 == SHA_F
    assert original_pose.elements == METHANOL_ELEMENTS

    original = adapt_external_pose(original_pose, context)
    successor = adapt_external_pose(successor_pose, context)
    assert original.proposal.problem_fingerprint_sha256 == (
        context.problem_fingerprint_sha256
    )
    assert original.proposal.search_space_fingerprint_sha256 == (
        context.search_space_fingerprint_sha256
    )
    assert tuple(original.proposal.coordinates.shape) == (6, 3)
    assert original.coordinate_evidence_sha256 != (
        successor.coordinate_evidence_sha256
    )
    assert original.proposal.fingerprint_sha256 != (
        successor.proposal.fingerprint_sha256
    )

    batch = build_external_scoring_batch(
        context, (original_pose, successor_pose)
    )
    result = score_external_batch(batch, scorer=mock_scorer(context))
    assert [row.row_status for row in result.rows] == [PASS, PASS]
    assert [row.score_status for row in result.rows] == [SCORED, SCORED]
    assert result.rows[0].source_kind == ORIGINAL_POSE
    assert result.rows[1].source_kind == SUCCESSOR
    assert result.rows[1].source_receipt_sha256 == SHA_F
    assert "original_score" not in result.to_dict()


def test_ingestion_preserves_candidate_mapping_and_identity() -> None:
    context = scoring_context()
    source = candidate_source()
    mapping = (0, 1, 3, 2, 4, 5)
    pose = _original(
        context,
        source,
        candidate_id="mapped-candidate",
        atom_mapping=mapping,
    )
    assert pose.candidate_id == "mapped-candidate"
    assert pose.target_id == "1abc"
    assert pose.atom_mapping == mapping
    assert pose.topology_sha256 == context.ligand_topology.system_sha256
    assert pose.reference_sha256 == context.reference.fingerprint_sha256
    assert pose.context_fingerprint_sha256 == context.fingerprint_sha256
    adapted = adapt_external_pose(pose, context)
    assert adapted.mapping_sha256 == pose.mapping_sha256
    assert tuple(adapted.proposal.coordinates.shape) == (6, 3)


def test_decode_contract_and_digest_failures() -> None:
    context = scoring_context()
    source = candidate_source()
    decoded = decoded_candidate(source, context)
    assert decode_external_candidate(source, lambda _source: decoded) is decoded

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        decode_external_candidate(object(), lambda _source: decoded)
    assert exc.value.code == SOURCE_SUPPORT_INVALID

    def raising(_source):
        raise RuntimeError("decoder failed")

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        decode_external_candidate(source, raising)
    assert exc.value.code == DECODER_RAISED
    assert isinstance(exc.value.__cause__, RuntimeError)

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        decode_external_candidate(source, lambda _source: {"not": "decoded"})
    assert exc.value.code == DECODER_CONTRACT_VIOLATION

    wrong_digest = replace(decoded, source_sha256="8" * 64)
    with pytest.raises(ExternalCandidateIngestionError) as exc:
        decode_external_candidate(source, lambda _source: wrong_digest)
    assert exc.value.code == PAYLOAD_DIGEST_MISMATCH

    wrong_name = replace(decoded, source_file_name="1abc_2")
    with pytest.raises(ExternalCandidateIngestionError) as exc:
        decode_external_candidate(source, lambda _source: wrong_name)
    assert exc.value.code == SOURCE_MISMATCH

    with pytest.raises(TypeError):
        decode_external_candidate(source, None)


def test_bridge_requires_identity_topology_reference_and_coordinates() -> None:
    context = scoring_context()
    source = candidate_source()
    base = decoded_candidate(source, context)

    cases = (
        (replace(base, candidate_id=""), IDENTITY_MISSING),
        (replace(base, target_id="2xyz"), SOURCE_MISMATCH),
        (replace(base, topology_sha256=None), TOPOLOGY_MISSING),
        (replace(base, partial_charges_sha256=None), REFERENCE_MISSING),
        (replace(base, reference_sha256=None), REFERENCE_MISSING),
        (replace(base, context_fingerprint_sha256=None), REFERENCE_MISSING),
        (replace(base, coordinate_frame_id=None), REFERENCE_MISSING),
        (replace(base, coordinates=()), COORDINATES_MISSING),
        (replace(base, elements=()), COORDINATES_MISSING),
        (replace(base, elements=METHANOL_ELEMENTS[:5]), COORDINATES_MISSING),
        (replace(base, units="nanometer"), POSE_INPUT_INVALID),
    )
    for decoded, code in cases:
        with pytest.raises(ExternalCandidateIngestionError) as exc:
            bridge_decoded_candidate(
                source,
                decoded,
                source_kind=ORIGINAL_POSE,
                context=context,
            )
        assert exc.value.code == code


def test_bridge_rejects_context_binding_mismatch() -> None:
    context = scoring_context()
    source = candidate_source()
    base = decoded_candidate(source, context)

    for field_name in (
        "topology_sha256",
        "partial_charges_sha256",
        "reference_sha256",
        "context_fingerprint_sha256",
        "coordinate_frame_id",
    ):
        value = getattr(base, field_name)
        wrong = "pref-fixed-context" if field_name == "coordinate_frame_id" else "b" * 64
        assert wrong != value
        with pytest.raises(ExternalCandidateIngestionError) as exc:
            bridge_decoded_candidate(
                source,
                replace(base, **{field_name: wrong}),
                source_kind=ORIGINAL_POSE,
                context=context,
            )
        assert exc.value.code == BINDING_MISMATCH


def test_bridge_enforces_receipt_policy() -> None:
    context = scoring_context()
    source = candidate_source()
    decoded = decoded_candidate(source, context)

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        bridge_decoded_candidate(
            source,
            decoded,
            source_kind=ORIGINAL_POSE,
            context=context,
            search_receipt_sha256=SHA_F,
        )
    assert exc.value.code == RECEIPT_POLICY

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        bridge_decoded_candidate(
            source,
            decoded,
            source_kind=SUCCESSOR,
            context=context,
        )
    assert exc.value.code == RECEIPT_POLICY

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        bridge_decoded_candidate(
            source,
            decoded,
            source_kind=SUCCESSOR,
            context=context,
            search_receipt_sha256="0" * 64,
        )
    assert exc.value.code == RECEIPT_POLICY

    pose = bridge_decoded_candidate(
        source,
        decoded,
        source_kind=SUCCESSOR,
        context=context,
        search_receipt_sha256=SHA_F,
    )
    assert pose.source_receipt_sha256 == SHA_F


def test_bridge_rejects_geometry_and_source_identity_failures() -> None:
    context = scoring_context()
    source = candidate_source()
    decoded = decoded_candidate(source, context)

    bad_geometry = replace(
        decoded,
        coordinates=(
            (0.0, 0.0, 0.0),
            (5.0, 0.0, 0.0),
            (-0.36, 1.03, 0.0),
            (-0.36, -0.51, 0.89),
            (-0.36, -0.51, -0.89),
            (5.0, 2.0, 0.0),
        ),
    )
    pose = bridge_decoded_candidate(
        source,
        bad_geometry,
        source_kind=ORIGINAL_POSE,
        context=context,
    )
    with pytest.raises(ExternalPoseAdapterError) as exc:
        adapt_external_pose(pose, context)
    assert exc.value.code == INVALID_CANDIDATE

    bad_mapping = replace(decoded, atom_mapping=(0, 0, 2, 3, 4, 5))
    with pytest.raises(ExternalCandidateIngestionError) as exc:
        bridge_decoded_candidate(
            source,
            bad_mapping,
            source_kind=ORIGINAL_POSE,
            context=context,
        )
    assert exc.value.code == POSE_INPUT_INVALID

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        bridge_decoded_candidate(
            source,
            replace(decoded, source_sha256="8" * 64),
            source_kind=ORIGINAL_POSE,
            context=context,
        )
    assert exc.value.code == PAYLOAD_DIGEST_MISMATCH

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        bridge_decoded_candidate(
            source,
            replace(decoded, source_file_name="1abc_2"),
            source_kind=ORIGINAL_POSE,
            context=context,
        )
    assert exc.value.code == SOURCE_MISMATCH

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        bridge_decoded_candidate(
            source,
            decoded,
            source_kind="external_pose",
            context=context,
        )
    assert exc.value.code == POSE_INPUT_INVALID

    other_target = scoring_context(target_id="2xyz")
    with pytest.raises(ExternalCandidateIngestionError) as exc:
        bridge_decoded_candidate(
            source,
            decoded,
            source_kind=ORIGINAL_POSE,
            context=other_target,
        )
    assert exc.value.code == BINDING_MISMATCH


def test_ingest_decoder_failure_is_wrapped_without_scoring() -> None:
    context = scoring_context()
    source = candidate_source()

    def raising(_source):
        raise ValueError("bad payload")

    with pytest.raises(ExternalCandidateIngestionError) as exc:
        ingest_external_candidate(
            source,
            decoder=raising,
            source_kind=ORIGINAL_POSE,
            context=context,
        )
    assert exc.value.code == DECODER_RAISED
    assert SOURCE_SHA == source.sha256


def test_source_sha_is_distinct_from_candidate_identity() -> None:
    context = scoring_context()
    source = candidate_source(sha256=SOURCE_SHA)
    decoded = decoded_candidate(source, context)
    assert decoded.source_sha256 == source.sha256 == SOURCE_SHA
    assert SOURCE_SHA != SHA_A
    pose = bridge_decoded_candidate(
        source,
        decoded,
        source_kind=ORIGINAL_POSE,
        context=context,
    )
    assert pose.candidate_identity_sha256 != SOURCE_SHA
