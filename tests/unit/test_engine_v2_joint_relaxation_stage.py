"""Tests for the joint hydrogen relaxation stage wrapper."""

from __future__ import annotations

import pytest

from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import JointRelaxationConfig
from betelgeuze_engine_v2.docking.joint_relaxation_stage import (
    JOINT_RELAXATION_STAGE_CONTRACT,
    JointRelaxationStageError,
    StagePose,
    run_joint_relaxation_stage,
)

C = 6
H = 1


def _clean_pose(pose_id: str = "clean") -> StagePose:
    # A C-H bond at the reference geometry with nothing else nearby.
    return StagePose(
        pose_id=pose_id,
        coordinates=[(0.0, 0.0, 0.0), (1.09, 0.0, 0.0)],
        atomic_numbers=[C, H],
        bonds=[(0, 1)],
    )


def _stretched_pose(pose_id: str = "stretched") -> StagePose:
    return StagePose(
        pose_id=pose_id,
        coordinates=[(0.0, 0.0, 0.0), (1.05, 0.0, 0.0)],
        atomic_numbers=[C, H],
        bonds=[(0, 1)],
    )


def test_stage_relaxes_every_pose_and_reports_them() -> None:
    receipt = run_joint_relaxation_stage([_clean_pose(), _stretched_pose()])

    assert receipt.accepted_pose_ids == ("clean", "stretched")
    assert receipt.rejected_pose_ids == ()
    payload = receipt.to_dict()
    assert payload["pose_count"] == 2
    assert payload["receptor_pose_count"] == 0
    assert payload["contract"] == JOINT_RELAXATION_STAGE_CONTRACT


def test_receipt_sha_is_deterministic_for_identical_input() -> None:
    first = run_joint_relaxation_stage([_clean_pose(), _stretched_pose()])
    second = run_joint_relaxation_stage([_clean_pose(), _stretched_pose()])

    assert first.payload_sha256() == second.payload_sha256()
    assert len(first.payload_sha256()) == 64


def test_rolled_back_pose_is_reported_as_rejected_with_original_coordinates() -> None:
    pose = StagePose(
        pose_id="collinear-clash",
        coordinates=[(0.0, 0.0, 0.0), (1.05, 0.0, 0.0)],
        atomic_numbers=[C, H],
        bonds=[(0, 1)],
    )
    receipt = run_joint_relaxation_stage(
        [pose],
        config=JointRelaxationConfig(position_restraint_kj_mol_angstrom2=0.0),
        receptor_coordinates=[(2.00, 0.0, 0.0)],
        receptor_atomic_numbers=[C],
        receptor_contact_atom_indices=[0],
    )

    assert receipt.rejected_pose_ids == ("collinear-clash",)
    assert receipt.receptor_pose_count == 1
    result = receipt.poses[0].result
    # The stage hands back the pose it was given, not a partially moved one.
    assert list(result.coordinates[1]) == pytest.approx([1.05, 0.0, 0.0])


def test_empty_pose_set_is_refused() -> None:
    with pytest.raises(JointRelaxationStageError, match="at least one pose"):
        run_joint_relaxation_stage([])


def test_duplicate_pose_ids_are_refused() -> None:
    with pytest.raises(JointRelaxationStageError, match="duplicate pose_id"):
        run_joint_relaxation_stage([_clean_pose("same"), _stretched_pose("same")])


def test_receptor_coordinates_without_elements_are_refused() -> None:
    with pytest.raises(JointRelaxationStageError, match="must be supplied together"):
        run_joint_relaxation_stage([_clean_pose()], receptor_coordinates=[(2.0, 0.0, 0.0)])


def test_broken_pose_is_propagated_by_default() -> None:
    broken = StagePose(
        pose_id="no-hydrogens",
        coordinates=[(0.0, 0.0, 0.0), (1.5, 0.0, 0.0)],
        atomic_numbers=[C, C],
        bonds=[(0, 1)],
    )
    with pytest.raises(JointRelaxationStageError, match="no-hydrogens"):
        run_joint_relaxation_stage([_clean_pose(), broken])


def test_broken_pose_can_be_skipped_explicitly() -> None:
    broken = StagePose(
        pose_id="no-hydrogens",
        coordinates=[(0.0, 0.0, 0.0), (1.5, 0.0, 0.0)],
        atomic_numbers=[C, C],
        bonds=[(0, 1)],
    )
    receipt = run_joint_relaxation_stage([_clean_pose(), broken], fail_on_pose_error=False)

    # Skipping is visible in the receipt: the id is simply absent, never reported as clean.
    assert receipt.accepted_pose_ids == ("clean",)
    assert "no-hydrogens" not in receipt.accepted_pose_ids + receipt.rejected_pose_ids


def test_total_energy_is_the_sum_of_the_final_energies() -> None:
    receipt = run_joint_relaxation_stage([_clean_pose(), _stretched_pose()])

    expected = sum(pose.result.final_energy_kj_mol for pose in receipt.poses)
    assert receipt.total_energy_kj_mol == pytest.approx(expected)
