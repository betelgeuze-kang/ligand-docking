"""Tests for the R7-SF external pose -> DockingProposal adapter."""

from __future__ import annotations

from dataclasses import replace

import pytest
import torch

from betelgeuze_engine_v2.docking.external_pose_adapter import (
    ADAPTER_CONTRACT,
    IDENTITY_MISMATCH,
    INVALID_CANDIDATE,
    ORIGINAL_POSE,
    POCKET_CONTEXT_MISMATCH,
    SUCCESSOR,
    ExternalPoseAdapterError,
    ExternalPoseInput,
    adapt_external_pose,
)

from tests.unit.r7_sf_fixtures import (
    METHANOL_COORDINATES,
    METHANOL_ELEMENTS,
    SHA_A,
    SHA_B,
    SHA_F,
    ligand_topology,
    pose_input,
    scoring_context,
)


def _expect_adapt_error(code: str, candidate, context) -> None:
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        adapt_external_pose(candidate, context)
    assert excinfo.value.code == code


def test_adapter_returns_real_proposal_with_bound_identity() -> None:
    context = scoring_context()
    candidate = pose_input(context)
    binding = adapt_external_pose(candidate, context)

    proposal = binding.proposal
    assert binding.atom_count == 6
    assert tuple(proposal.coordinates.shape) == (6, 3)
    assert proposal.coordinates.dtype == torch.float64
    assert tuple(proposal.torsion_angles.shape) == (6,)
    assert torch.count_nonzero(proposal.torsion_angles).item() == 0
    assert torch.equal(proposal.rotation, torch.eye(3, dtype=torch.float64))
    assert torch.equal(proposal.translation, torch.zeros(3, dtype=torch.float64))
    assert proposal.problem_fingerprint_sha256 == (
        context.problem_fingerprint_sha256
    )
    assert proposal.search_space_fingerprint_sha256 == (
        context.search_space_fingerprint_sha256
    )
    assert binding.candidate_id == "candidate-1"
    assert binding.target_id == "1abc"
    assert binding.source_kind == ORIGINAL_POSE
    assert binding.contract == ADAPTER_CONTRACT
    assert binding.engine_candidate_id == proposal.candidate_id
    assert proposal.candidate_id.startswith("pose-00000-")
    assert binding.proposal_fingerprint_sha256 == proposal.fingerprint_sha256
    assert binding.atom_count == 6
    assert len(binding.coordinate_evidence_sha256) == 64
    assert binding.mapping_sha256 == candidate.mapping_sha256
    assert binding.topology_structure_sha256 == (
        context.ligand_topology.structure_sha256
    )
    assert binding.reference_fingerprint_sha256 == (
        context.reference.fingerprint_sha256
    )
    assert binding.assert_binding() is None
    proposal.assert_integrity()


def test_adapter_is_deterministic_and_does_not_depend_on_candidate_id() -> None:
    context = scoring_context()
    first = adapt_external_pose(pose_input(context, candidate_id="one"), context)
    second = adapt_external_pose(pose_input(context, candidate_id="two"), context)

    assert first.candidate_id != second.candidate_id
    assert first.engine_candidate_id == second.engine_candidate_id
    assert first.proposal_fingerprint_sha256 == second.proposal_fingerprint_sha256
    assert first.coordinate_evidence_sha256 == second.coordinate_evidence_sha256
    assert first.candidate_identity_sha256 != second.candidate_identity_sha256
    assert torch.equal(first.proposal.coordinates, second.proposal.coordinates)


def test_adapter_accepts_atom_mapping_and_reorders_coordinates() -> None:
    context = scoring_context()
    reverse = tuple(reversed(range(6)))
    candidate = pose_input(
        context,
        coordinates=tuple(reversed(METHANOL_COORDINATES)),
        elements=tuple(reversed(METHANOL_ELEMENTS)),
        atom_mapping=reverse,
    )
    binding = adapt_external_pose(candidate, context)

    expected = torch.tensor(METHANOL_COORDINATES, dtype=torch.float64)
    assert torch.equal(binding.proposal.coordinates, expected)
    assert tuple(binding.canonical_coordinates) == METHANOL_COORDINATES
    # The binding keeps the candidate-index -> topology-index map supplied by the
    # caller (here the reverse order); the proposal coordinates are canonical.
    assert binding.atom_mapping == reverse
    assert candidate.resolved_atom_mapping == reverse


def test_adapter_preserves_successor_source_receipt() -> None:
    context = scoring_context()
    candidate = pose_input(
        context,
        source_kind=SUCCESSOR,
        source_receipt_sha256=SHA_A,
    )
    binding = adapt_external_pose(candidate, context)
    assert binding.source_kind == SUCCESSOR
    assert binding.source_receipt_sha256 == SHA_A


def test_adapter_does_not_mutate_the_input() -> None:
    context = scoring_context()
    candidate = pose_input(context)
    original = replace(candidate)
    adapt_external_pose(candidate, context)
    assert candidate == original
    assert candidate.coordinates == METHANOL_COORDINATES
    assert candidate.elements == METHANOL_ELEMENTS


@pytest.mark.parametrize(
    ("changes", "expected_code"),
    [
        ({"target_id": "9xyz"}, IDENTITY_MISMATCH),
        ({"context_fingerprint_sha256": SHA_B}, POCKET_CONTEXT_MISMATCH),
        ({"topology_sha256": SHA_B}, IDENTITY_MISMATCH),
        ({"partial_charges_sha256": SHA_B}, IDENTITY_MISMATCH),
        ({"reference_sha256": SHA_B}, IDENTITY_MISMATCH),
        ({"coordinate_frame_id": "other-frame"}, IDENTITY_MISMATCH),
    ],
)
def test_adapter_rejects_identity_mismatch(changes, expected_code) -> None:
    context = scoring_context()
    candidate = replace(pose_input(context), **changes)
    _expect_adapt_error(expected_code, candidate, context)


def test_adapter_rejects_foreign_context() -> None:
    first = scoring_context(pocket_definition_sha256=SHA_A)
    second = scoring_context(pocket_definition_sha256=SHA_B)
    candidate = pose_input(first)
    _expect_adapt_error(POCKET_CONTEXT_MISMATCH, candidate, second)


def test_adapter_rejects_wrong_atom_count() -> None:
    context = scoring_context()
    candidate = pose_input(
        context,
        coordinates=METHANOL_COORDINATES[:5],
        elements=METHANOL_ELEMENTS[:5],
    )
    _expect_adapt_error(INVALID_CANDIDATE, candidate, context)


def test_adapter_rejects_element_order_mismatch() -> None:
    context = scoring_context()
    candidate = pose_input(
        context,
        elements=("C", "O", "H", "H", "H", "C"),
    )
    _expect_adapt_error(IDENTITY_MISMATCH, candidate, context)


def test_adapter_rejects_nonphysical_bond_length() -> None:
    context = scoring_context()
    candidate = pose_input(
        context,
        coordinates=(
            (0.0, 0.0, 0.0),
            (5.0, 0.0, 0.0),
            (-0.36, 1.03, 0.0),
            (-0.36, -0.51, 0.89),
            (-0.36, -0.51, -0.89),
            (5.0, 2.0, 0.0),
        ),
    )
    _expect_adapt_error(INVALID_CANDIDATE, candidate, context)


def test_adapter_rejects_nonbonded_overlap() -> None:
    context = scoring_context()
    candidate = pose_input(
        context,
        coordinates=(
            (0.0, 0.0, 0.0),
            (1.43, 0.0, 0.0),
            (-0.36, 1.03, 0.0),
            (-0.36, -0.51, 0.89),
            (-0.36, -0.51, -0.89),
            (-0.36, 1.03, 0.0),
        ),
    )
    _expect_adapt_error(INVALID_CANDIDATE, candidate, context)


def test_adapter_rejects_topology_without_bonds() -> None:
    topology = ligand_topology(
        elements=("C", "O"),
        bonds=(),
        formal_charges=(0, 0),
        system_sha256=SHA_A,
    )
    context = scoring_context(
        topology=topology,
        ligand_partial_charges_sha256=SHA_F,
    )
    candidate = pose_input(
        context,
        coordinates=((0.0, 0.0, 0.0), (1.43, 0.0, 0.0)),
        elements=("C", "O"),
    )
    _expect_adapt_error(INVALID_CANDIDATE, candidate, context)


def test_pose_construction_rejects_nonfinite_coordinates() -> None:
    context = scoring_context()
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        pose_input(
            context,
            coordinates=((float("nan"), 0.0, 0.0),) + METHANOL_COORDINATES[1:],
        )
    assert excinfo.value.code == INVALID_CANDIDATE


def test_pose_construction_rejects_wrong_units() -> None:
    context = scoring_context()
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        pose_input(context, units="nanometer")
    assert excinfo.value.code == INVALID_CANDIDATE


@pytest.mark.parametrize(
    "mapping",
    [
        (0, 0, 2, 3, 4, 5),
        (0, 1, 2, 3, 4, 6),
        (0, 1, 2, 3, 4),
        (-1, 1, 2, 3, 4, 5),
    ],
)
def test_pose_construction_rejects_non_bijective_mapping(mapping) -> None:
    context = scoring_context()
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        pose_input(context, atom_mapping=mapping)
    assert excinfo.value.code == INVALID_CANDIDATE


def test_pose_construction_receipt_rules() -> None:
    context = scoring_context()
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        ExternalPoseInput(
            candidate_id="original-with-receipt",
            target_id=context.target_id,
            source_kind=ORIGINAL_POSE,
            coordinates=METHANOL_COORDINATES,
            elements=METHANOL_ELEMENTS,
            topology_sha256=context.ligand_topology.system_sha256,
            partial_charges_sha256=context.ligand_partial_charges_sha256,
            reference_sha256=context.reference.fingerprint_sha256,
            context_fingerprint_sha256=context.fingerprint_sha256,
            coordinate_frame_id=context.reference.coordinate_frame_id,
            source_receipt_sha256=SHA_A,
        )
    assert excinfo.value.code == INVALID_CANDIDATE
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        replace(
            pose_input(context),
            source_kind=SUCCESSOR,
            source_receipt_sha256=None,
        )
    assert excinfo.value.code == INVALID_CANDIDATE


def test_adapter_rejects_wrong_types() -> None:
    context = scoring_context()
    with pytest.raises(TypeError):
        adapt_external_pose(object(), context)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        adapt_external_pose(pose_input(context), object())  # type: ignore[arg-type]
