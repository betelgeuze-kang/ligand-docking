"""Independent adversarial QA for R7-SF external-candidate ingestion seam.

Only synthetic decoder records and placeholder digests are used.  No CASF file is
opened or deserialized, no real scorer is constructed or called, and no docking,
scoring, or minimisation runs here.  Agent B's modules are imported read-only;
the module skips cleanly when the ingestion seam is not present yet.
"""

from __future__ import annotations


import pytest

pytest.importorskip("betelgeuze_engine_v2.docking.external_candidate_ingestion")

from betelgeuze_engine_v2.docking.external_candidate_contract import (  # noqa: E402
    EXTERNAL_CANDIDATE_CONTRACT,
    ExternalCandidateSource,
)
from betelgeuze_engine_v2.docking.external_candidate_ingestion import (  # noqa: E402
    BINDING_MISMATCH,
    COORDINATES_MISSING,
    DECODER_CONTRACT_VIOLATION,
    DECODER_RAISED,
    IDENTITY_MISSING,
    INGESTION_CONTRACT,
    PAYLOAD_DIGEST_MISMATCH,
    POSE_INPUT_INVALID,
    RECEIPT_POLICY,
    REFERENCE_MISSING,
    SOURCE_MISMATCH,
    SOURCE_SUPPORT_INVALID,
    TOPOLOGY_MISSING,
    DecodedExternalCandidate,
    ExternalCandidateIngestionError,
    bridge_decoded_candidate,
    decode_external_candidate,
    ingest_external_candidate,
)
from betelgeuze_engine_v2.docking.external_pose_adapter import (  # noqa: E402
    ORIGINAL_POSE,
    SUCCESSOR,
    ExternalPoseInput,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (  # noqa: E402
    ExternalLigandTopology,
    ExternalReferenceBinding,
    ExternalScoringContext,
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
SOURCE_SHA = "a" * 64
RECEIPT_SHA = "b" * 64
OTHER_SHA = "c" * 64
TOPOLOGY_COORDINATES = (
    (0.0, 0.0, 0.0),
    (1.43, 0.0, 0.0),
    (-0.36, 1.03, 0.0),
)
TOPOLOGY_ELEMENTS = ("C", "O", "H")
TOPOLOGY_BONDS = ((0, 1), (0, 2))


def _context(**overrides) -> ExternalScoringContext:
    payload = {
        "target_id": "1abc",
        "receptor_system_sha256": SHA_5,
        "receptor_atom_count": 100,
        "ligand_topology": ExternalLigandTopology(
            elements=TOPOLOGY_ELEMENTS,
            bonds=TOPOLOGY_BONDS,
            formal_charges=(0, 0, 0),
            system_sha256=SHA_1,
        ),
        "ligand_partial_charges_sha256": SHA_6,
        "charge_model": "gasteiger",
        "reference": ExternalReferenceBinding(
            reference_ligand_sha256=SHA_2,
            reference_residue_sha256=SHA_3,
            mapping_sha256=SHA_4,
            coordinate_frame_id="qa-frame",
        ),
        "pocket_definition_sha256": SHA_7,
        "scorer_id": "qa-mock-scorer",
        "scorer_version": "1.0.0",
        "scorer_config_sha256": SHA_8,
        "problem_fingerprint_sha256": SHA_9,
        "search_space_fingerprint_sha256": SHA_2,
    }
    payload.update(overrides)
    return ExternalScoringContext(**payload)


def _source(**overrides) -> ExternalCandidateSource:
    payload = {
        "target_id": "1abc",
        "file_name": "1abc_1",
        "sha256": SOURCE_SHA,
        "size_bytes": 1024,
        "header8_hex": "8004950000000000",
    }
    payload.update(overrides)
    return ExternalCandidateSource(**payload)


def _decoded(
    context: ExternalScoringContext, source: ExternalCandidateSource, **overrides
) -> DecodedExternalCandidate:
    payload = {
        "candidate_id": "candidate-1",
        "target_id": context.target_id,
        "coordinates": TOPOLOGY_COORDINATES,
        "elements": TOPOLOGY_ELEMENTS,
        "source_sha256": source.sha256,
        "topology_sha256": context.ligand_topology.system_sha256,
        "partial_charges_sha256": context.ligand_partial_charges_sha256,
        "reference_sha256": context.reference.fingerprint_sha256,
        "context_fingerprint_sha256": context.fingerprint_sha256,
        "coordinate_frame_id": context.reference.coordinate_frame_id,
    }
    payload.update(overrides)
    return DecodedExternalCandidate(**payload)


def _decoder(decoded: DecodedExternalCandidate):
    return lambda source: decoded


def _bridge(
    source: ExternalCandidateSource,
    context: ExternalScoringContext,
    decoded: DecodedExternalCandidate,
    **kwargs,
) -> ExternalPoseInput:
    kwargs.setdefault("source_kind", ORIGINAL_POSE)
    return bridge_decoded_candidate(source, decoded, context=context, **kwargs)


def test_ingestion_contract_and_error_codes_are_identity_bound() -> None:
    assert INGESTION_CONTRACT == "r7-sf-external-candidate-ingestion/1.0.0"
    assert EXTERNAL_CANDIDATE_CONTRACT == "external-casf-posed-candidate/1.0.0"
    assert {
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
    } == {
        "BINDING_MISMATCH",
        "COORDINATES_MISSING",
        "DECODER_CONTRACT_VIOLATION",
        "DECODER_RAISED",
        "IDENTITY_MISSING",
        "PAYLOAD_DIGEST_MISMATCH",
        "POSE_INPUT_INVALID",
        "RECEIPT_POLICY",
        "REFERENCE_MISSING",
        "SOURCE_MISMATCH",
        "SOURCE_SUPPORT_INVALID",
        "TOPOLOGY_MISSING",
    }


def test_original_and_successor_ingestion_are_independent_records() -> None:
    context = _context()
    source = _source()
    decoded = _decoded(context, source)
    original = ingest_external_candidate(
        source,
        decoder=_decoder(decoded),
        source_kind=ORIGINAL_POSE,
        context=context,
    )
    assert isinstance(original, ExternalPoseInput)
    assert original.source_kind == ORIGINAL_POSE
    assert original.source_receipt_sha256 is None
    assert original.topology_sha256 == context.ligand_topology.system_sha256
    assert original.partial_charges_sha256 == context.ligand_partial_charges_sha256
    assert original.reference_sha256 == context.reference.fingerprint_sha256
    assert original.context_fingerprint_sha256 == context.fingerprint_sha256
    assert original.coordinate_frame_id == context.reference.coordinate_frame_id

    successor = ingest_external_candidate(
        source,
        decoder=_decoder(decoded),
        source_kind=SUCCESSOR,
        context=context,
        search_receipt_sha256=RECEIPT_SHA,
        proposal_index=3,
    )
    assert successor.source_kind == SUCCESSOR
    assert successor.source_receipt_sha256 == RECEIPT_SHA
    assert successor.proposal_index == 3
    assert successor.candidate_identity_sha256 != original.candidate_identity_sha256


def test_receipt_policy_rejects_original_receipt_and_receiptless_successor() -> None:
    context = _context()
    source = _source()
    decoded = _decoded(context, source)
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(source, context, decoded, source_kind=ORIGINAL_POSE, search_receipt_sha256=RECEIPT_SHA)
    assert excinfo.value.code == RECEIPT_POLICY
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(source, context, decoded, source_kind=SUCCESSOR)
    assert excinfo.value.code == RECEIPT_POLICY
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(
            source,
            context,
            decoded,
            source_kind=SUCCESSOR,
            search_receipt_sha256="not-a-digest",
        )
    assert excinfo.value.code == RECEIPT_POLICY


def test_source_and_payload_digest_disagreement_fails_closed() -> None:
    context = _context()
    source = _source()
    decoded = _decoded(context, source, source_sha256=OTHER_SHA)
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        decode_external_candidate(source, _decoder(decoded))
    assert excinfo.value.code == PAYLOAD_DIGEST_MISMATCH
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(source, context, decoded)
    assert excinfo.value.code == PAYLOAD_DIGEST_MISMATCH

    renamed = _decoded(context, source, source_file_name="another-file.pkl")
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        decode_external_candidate(source, _decoder(renamed))
    assert excinfo.value.code == SOURCE_MISMATCH


@pytest.mark.parametrize(
    "change,expected",
    [
        ({"topology_sha256": OTHER_SHA}, BINDING_MISMATCH),
        ({"partial_charges_sha256": OTHER_SHA}, BINDING_MISMATCH),
        ({"reference_sha256": OTHER_SHA}, BINDING_MISMATCH),
        ({"context_fingerprint_sha256": OTHER_SHA}, BINDING_MISMATCH),
        ({"coordinate_frame_id": "other-frame"}, BINDING_MISMATCH),
    ],
)
def test_payload_that_does_not_bind_to_shared_context_is_rejected(
    change: dict, expected: str
) -> None:
    context = _context()
    source = _source()
    decoded = _decoded(context, source, **change)
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(source, context, decoded)
    assert excinfo.value.code == expected


def test_payload_for_other_target_or_context_is_rejected() -> None:
    context = _context()
    source = _source()
    other_context = _context(target_id="2abc")
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(source, context, _decoded(context, source, target_id="2abc"))
    assert excinfo.value.code == SOURCE_MISMATCH
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(source, other_context, _decoded(context, source))
    assert excinfo.value.code == BINDING_MISMATCH


@pytest.mark.parametrize(
    "change,expected",
    [
        ({"topology_sha256": None}, TOPOLOGY_MISSING),
        ({"partial_charges_sha256": None}, REFERENCE_MISSING),
        ({"reference_sha256": None}, REFERENCE_MISSING),
        ({"context_fingerprint_sha256": None}, REFERENCE_MISSING),
        ({"coordinate_frame_id": None}, REFERENCE_MISSING),
        ({"coordinates": None}, COORDINATES_MISSING),
        ({"elements": None}, COORDINATES_MISSING),
        ({"elements": ("C", "O")}, COORDINATES_MISSING),
        ({"coordinates": ()}, COORDINATES_MISSING),
    ],
)
def test_missing_payload_identity_fails_closed(change: dict, expected: str) -> None:
    context = _context()
    source = _source()
    decoded = _decoded(context, source, **change)
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(source, context, decoded)
    assert excinfo.value.code == expected


def test_unknown_or_placeholder_digest_fails_closed() -> None:
    context = _context()
    source = _source()
    for change in (
        {"topology_sha256": "0" * 64},
        {"topology_sha256": "A" * 64},
        {"reference_sha256": "short"},
    ):
        decoded = _decoded(context, source, **change)
        with pytest.raises(ExternalCandidateIngestionError) as excinfo:
            _bridge(source, context, decoded)
        assert excinfo.value.code in (TOPOLOGY_MISSING, REFERENCE_MISSING)


def test_decoder_failures_are_wrapped_without_partial_output() -> None:
    source = _source()

    def raising_decoder(_source: ExternalCandidateSource) -> DecodedExternalCandidate:
        raise RuntimeError("boom")

    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        decode_external_candidate(source, raising_decoder)
    assert excinfo.value.code == DECODER_RAISED

    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        decode_external_candidate(source, lambda _source: {"candidate_id": "x"})
    assert excinfo.value.code == DECODER_CONTRACT_VIOLATION

    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        decode_external_candidate(object(), lambda _source: None)  # type: ignore[arg-type]
    assert excinfo.value.code == SOURCE_SUPPORT_INVALID


def test_invalid_mapping_or_units_fails_closed() -> None:
    context = _context()
    source = _source()
    decoded = _decoded(context, source, atom_mapping=(0, 0, 2))
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(source, context, decoded)
    assert excinfo.value.code == POSE_INPUT_INVALID

    decoded = _decoded(context, source, units="nanometer")
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        _bridge(source, context, decoded)
    assert excinfo.value.code == POSE_INPUT_INVALID


def test_bridge_requires_typed_source_and_decoded_records() -> None:
    context = _context()
    source = _source()
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        bridge_decoded_candidate(  # type: ignore[arg-type]
            object(),
            _decoded(context, source),
            source_kind=ORIGINAL_POSE,
            context=context,
        )
    assert excinfo.value.code == SOURCE_SUPPORT_INVALID
    with pytest.raises(ExternalCandidateIngestionError) as excinfo:
        bridge_decoded_candidate(
            source,
            object(),  # type: ignore[arg-type]
            source_kind=ORIGINAL_POSE,
            context=context,
        )
    assert excinfo.value.code == DECODER_CONTRACT_VIOLATION
    with pytest.raises(TypeError):
        bridge_decoded_candidate(
            source,
            _decoded(context, source),
            source_kind=ORIGINAL_POSE,
            context=object(),  # type: ignore[arg-type]
        )
