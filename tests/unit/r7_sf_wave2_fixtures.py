"""Synthetic fixtures for the R7-SF Wave 2 ingestion/connector tests.

No CASF file is opened, no real receptor/ligand is loaded, and no real scorer is
constructed or invoked.  The real scorer is only lazily introspected for interface
facts in the connector tests.
"""

from __future__ import annotations

from dataclasses import replace

from betelgeuze_engine_v2.docking.external_candidate_contract import (
    ExternalCandidateSource,
)
from betelgeuze_engine_v2.docking.external_candidate_ingestion import (
    DecodedExternalCandidate,
)
from betelgeuze_engine_v2.docking.external_pose_adapter import (
    ExternalPoseInput,
    adapt_external_pose,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (
    CandidateScorerBinding,
    ChemistryPoseScorerV1InterfaceFacts,
    create_candidate_scorer_binding,
    introspect_chemistry_pose_scorer_v1,
)

from tests.unit.r7_sf_fixtures import (
    METHANOL_COORDINATES,
    METHANOL_ELEMENTS,
    SHA_A,
    SHA_B,
    SHA_C,
    SHA_D,
    SHA_E,
    SHA_F,
    pose_input,
    scoring_context,
)

SOURCE_SHA = "9" * 64


def candidate_source(
    *,
    target_id: str = "1abc",
    file_name: str | None = None,
    sha256: str = SOURCE_SHA,
) -> ExternalCandidateSource:
    return ExternalCandidateSource(
        target_id=target_id,
        file_name=f"{target_id}_1" if file_name is None else file_name,
        sha256=sha256,
        size_bytes=128,
        header8_hex="8004000000000000",
    )


def decoded_candidate(
    source: ExternalCandidateSource,
    context,
    *,
    candidate_id: str = "candidate-1",
    coordinates=METHANOL_COORDINATES,
    elements=METHANOL_ELEMENTS,
    topology_sha256: str | None = None,
    partial_charges_sha256: str | None = None,
    reference_sha256: str | None = None,
    context_fingerprint_sha256: str | None = None,
    coordinate_frame_id: str | None = None,
    atom_mapping: tuple[int, ...] | None = None,
    source_sha256: str | None = None,
    source_file_name: str | None = None,
) -> DecodedExternalCandidate:
    if topology_sha256 is None:
        topology_sha256 = context.ligand_topology.system_sha256
    if partial_charges_sha256 is None:
        partial_charges_sha256 = context.ligand_partial_charges_sha256
    if reference_sha256 is None:
        reference_sha256 = context.reference.fingerprint_sha256
    if context_fingerprint_sha256 is None:
        context_fingerprint_sha256 = context.fingerprint_sha256
    if coordinate_frame_id is None:
        coordinate_frame_id = context.reference.coordinate_frame_id
    return DecodedExternalCandidate(
        candidate_id=candidate_id,
        target_id=source.target_id,
        coordinates=coordinates,
        elements=elements,
        source_sha256=source.sha256 if source_sha256 is None else source_sha256,
        topology_sha256=topology_sha256,
        partial_charges_sha256=partial_charges_sha256,
        reference_sha256=reference_sha256,
        context_fingerprint_sha256=context_fingerprint_sha256,
        coordinate_frame_id=coordinate_frame_id,
        atom_mapping=atom_mapping,
        source_file_name=source_file_name,
    )


def real_scorer_facts() -> ChemistryPoseScorerV1InterfaceFacts:
    return introspect_chemistry_pose_scorer_v1()


def real_scorer_context(**changes):
    facts = real_scorer_facts()
    defaults = {
        "scorer_id": facts.scorer_id,
        "scorer_version": facts.scorer_version,
    }
    defaults.update(changes)
    return scoring_context(**defaults)


def perturbed_facts(
    facts: ChemistryPoseScorerV1InterfaceFacts, **changes
) -> ChemistryPoseScorerV1InterfaceFacts:
    return replace(facts, **changes)


def connector_binding(
    context,
    *,
    backend_id: str = "mock-backend-r7",
    implementation_source_sha256: str = SHA_A,
    backend: str = "python_reference",
    backend_version: str = "1.0.0",
    backend_options_fingerprint_sha256: str = SHA_D,
    backend_receipt_sha256: str = SHA_E,
    scorer_context_fingerprint_sha256: str = SHA_F,
) -> CandidateScorerBinding:
    return create_candidate_scorer_binding(
        context=context,
        backend_id=backend_id,
        implementation_source_sha256=implementation_source_sha256,
        backend=backend,
        backend_version=backend_version,
        backend_options_fingerprint_sha256=backend_options_fingerprint_sha256,
        backend_receipt_sha256=backend_receipt_sha256,
        scorer_context_fingerprint_sha256=scorer_context_fingerprint_sha256,
    )


def connector_candidate(context, **kwargs) -> ExternalPoseInput:
    return pose_input(context, **kwargs)


def adapted_proposal(context, **kwargs):
    candidate = pose_input(context, **kwargs)
    return adapt_external_pose(candidate, context).proposal


def provenance_row(context, **kwargs):
    from tests.unit.r7_sf_fixtures import score_successor_row

    return score_successor_row(context, **kwargs)
