"""REV2 contract: the pocket hydrogens are real optimiser variables, not decorations.

REV1 claimed ``successor_scope = ligand_and_pocket_hydrogens`` while only the ligand
hydrogens ever moved.  These tests pin the corrected behaviour: pocket hydrogens join
the optimiser only when named, both heavy-atom sets stay fixed, receptor coordinates
carry their own digest, rollback restores both sides, and the stage keeps an exact
accepted/rejected/failed denominator.
"""

from __future__ import annotations

from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import (
    JointHydrogenRelaxation,
    JointRelaxationConfig,
    JointRelaxationError,
)
from betelgeuze_engine_v2.docking.joint_relaxation_stage import (
    StagePose,
    run_joint_relaxation_stage,
)

import pytest
import torch

CARBON = 6
HYDROGEN = 1
C_H_LENGTH = 1.09


def _ligand(c_h_length: float = C_H_LENGTH):
    coordinates = [[0.0, 0.0, 0.0], [c_h_length, 0.0, 0.0]]
    return coordinates, [CARBON, HYDROGEN], [(0, 1)]


def _receptor(heavy_x: float, hydrogen_x: float):
    """One receptor carbon with one hydrogen; indices 0 (C) and 1 (H)."""

    coordinates = [[heavy_x, 0.0, 0.0], [hydrogen_x, 0.0, 0.0]]
    return coordinates, [CARBON, HYDROGEN], [(0, 1)]


def _relax(coordinates, atomic_numbers, bonds, **kwargs):
    if "receptor_coordinates" in kwargs and kwargs["receptor_coordinates"] is not None:
        kwargs["receptor_coordinates"] = torch.tensor(
            kwargs["receptor_coordinates"], dtype=torch.float64
        )
    return JointHydrogenRelaxation(JointRelaxationConfig()).relax(
        coordinates=torch.tensor(coordinates, dtype=torch.float64),
        atomic_numbers=atomic_numbers,
        bonds=bonds,
        **kwargs,
    )


def test_pocket_hydrogen_is_optimised_alongside_the_ligand() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _ligand(1.4)
    receptor_coordinates, receptor_elements, receptor_bonds = _receptor(6.0, 4.6)

    result = _relax(
        ligand_coordinates,
        ligand_elements,
        ligand_bonds,
        receptor_coordinates=receptor_coordinates,
        receptor_atomic_numbers=receptor_elements,
        receptor_bonds=receptor_bonds,
        receptor_mobile_hydrogen_indices=[1],
    )

    assert result.successor_scope == "ligand_and_pocket_hydrogens"
    assert result.receptor_mobile_hydrogen_indices == (1,)
    assert result.maximum_hydrogen_displacement_angstrom > 1e-3
    assert result.receptor_maximum_hydrogen_displacement_angstrom > 1e-3
    assert result.receptor_final_coordinates is not None
    assert result.receptor_initial_coordinates is not None
    # Both heavy atoms are frozen exactly: the ligand carbon and the receptor carbon.
    assert bool((result.coordinates[0] == result.initial_coordinates[0]).all())
    assert bool(
        (
            result.receptor_final_coordinates[0]
            == result.receptor_initial_coordinates[0]
        ).all()
    )
    assert result.receptor_heavy_atom_displacement_max_angstrom == 0.0
    assert (result.receptor_initial_coordinates_sha256 or "").startswith("sha256:")
    assert (result.receptor_final_coordinates_sha256 or "").startswith("sha256:")
    payload = result.to_dict()
    assert payload["successor_scope"] == "ligand_and_pocket_hydrogens"
    assert payload["receptor_mobile_hydrogen_count"] == 1


def test_pocket_hydrogen_does_not_move_unless_named() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _ligand(1.4)
    receptor_coordinates, receptor_elements, receptor_bonds = _receptor(6.0, 4.6)

    result = _relax(
        ligand_coordinates,
        ligand_elements,
        ligand_bonds,
        receptor_coordinates=receptor_coordinates,
        receptor_atomic_numbers=receptor_elements,
        receptor_contact_atom_indices=[1],
    )

    assert result.successor_scope == "ligand_hydrogens_with_pocket_contact"
    assert result.receptor_maximum_hydrogen_displacement_angstrom == 0.0
    assert result.maximum_hydrogen_displacement_angstrom > 1e-3


def test_ligand_only_payload_stays_byte_compatible() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _ligand(1.4)

    result = _relax(ligand_coordinates, ligand_elements, ligand_bonds)

    payload = result.to_dict()
    assert result.successor_scope == "ligand_hydrogens_only"
    for key in (
        "successor_scope",
        "receptor_mobile_hydrogen_indices",
        "receptor_final_coordinates_sha256",
    ):
        assert key not in payload


def test_mobile_pocket_hydrogen_requires_bonds() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _ligand()
    receptor_coordinates, receptor_elements, _ = _receptor(6.0, 4.6)

    with pytest.raises(JointRelaxationError, match="require receptor_bonds"):
        _relax(
            ligand_coordinates,
            ligand_elements,
            ligand_bonds,
            receptor_coordinates=receptor_coordinates,
            receptor_atomic_numbers=receptor_elements,
            receptor_mobile_hydrogen_indices=[1],
        )


def test_mobile_pocket_atom_must_be_hydrogen() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _ligand()
    receptor_coordinates, receptor_elements, receptor_bonds = _receptor(6.0, 4.6)

    with pytest.raises(JointRelaxationError, match="not hydrogen"):
        _relax(
            ligand_coordinates,
            ligand_elements,
            ligand_bonds,
            receptor_coordinates=receptor_coordinates,
            receptor_atomic_numbers=receptor_elements,
            receptor_bonds=receptor_bonds,
            receptor_mobile_hydrogen_indices=[0],
        )


def test_rollback_restores_both_coordinate_sets() -> None:
    # Compressed ligand X-H plus a nearby pocket hydrogen: relaxing the bond closes the
    # gap to the pocket, so the guard must roll the whole pose back.
    ligand_coordinates, ligand_elements, ligand_bonds = _ligand(0.8)
    receptor_coordinates, receptor_elements, receptor_bonds = _receptor(3.09, 2.6)

    result = _relax(
        ligand_coordinates,
        ligand_elements,
        ligand_bonds,
        receptor_coordinates=receptor_coordinates,
        receptor_atomic_numbers=receptor_elements,
        receptor_bonds=receptor_bonds,
        receptor_mobile_hydrogen_indices=[1],
    )

    assert result.termination_status == "rejected-contact-worsening"
    assert bool((result.coordinates == result.initial_coordinates).all())
    assert result.maximum_hydrogen_displacement_angstrom == 0.0
    assert result.receptor_final_coordinates is not None
    assert result.receptor_initial_coordinates is not None
    assert bool(
        (
            result.receptor_final_coordinates == result.receptor_initial_coordinates
        ).all()
    )
    assert result.receptor_maximum_hydrogen_displacement_angstrom == 0.0


def test_stage_keeps_failed_rows_in_the_denominator() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _ligand(1.4)
    good = StagePose(
        pose_id="good",
        coordinates=ligand_coordinates,
        atomic_numbers=ligand_elements,
        bonds=ligand_bonds,
    )
    bad = StagePose(
        pose_id="bad",
        coordinates=[[0.0, 0.0, 0.0], [2.0, 0.0, 0.0]],
        atomic_numbers=[CARBON, CARBON],
        bonds=[(0, 1)],
    )

    receipt = run_joint_relaxation_stage([good, bad], fail_on_pose_error=False)

    assert receipt.input_pose_count == 2
    assert receipt.accepted_pose_ids == ("good",)
    assert receipt.rejected_pose_ids == ()
    assert receipt.failed_pose_ids == ("bad",)
    assert set(receipt.failure_reasons) == {"bad"}
    assert "hydrogen" in receipt.failure_reasons["bad"]
    assert (
        len(receipt.accepted_pose_ids)
        + len(receipt.rejected_pose_ids)
        + len(receipt.failed_pose_ids)
        == receipt.input_pose_count
    )
    assert receipt.to_dict()["input_pose_count"] == 2
    assert receipt.to_dict()["failed_pose_ids"] == ["bad"]


def test_stage_rejects_pocket_arguments_without_receptor() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _ligand()

    with pytest.raises(Exception, match="requires receptor_coordinates"):
        run_joint_relaxation_stage(
            [
                StagePose(
                    pose_id="only",
                    coordinates=ligand_coordinates,
                    atomic_numbers=ligand_elements,
                    bonds=ligand_bonds,
                )
            ],
            receptor_mobile_hydrogen_indices=[0],
        )


def test_stage_receipt_carries_receptor_digest_per_pose() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _ligand(1.4)
    receptor_coordinates, receptor_elements, receptor_bonds = _receptor(6.0, 4.6)

    receipt = run_joint_relaxation_stage(
        [
            StagePose(
                pose_id="pose-1",
                coordinates=ligand_coordinates,
                atomic_numbers=ligand_elements,
                bonds=ligand_bonds,
            )
        ],
        receptor_coordinates=receptor_coordinates,
        receptor_atomic_numbers=receptor_elements,
        receptor_bonds=receptor_bonds,
        receptor_mobile_hydrogen_indices=[1],
    )

    assert receipt.successor_scope == "ligand_and_pocket_hydrogens"
    pose_payload = receipt.to_dict()["poses"][0]
    assert isinstance(pose_payload, dict)
    result_payload = pose_payload["result"]
    assert isinstance(result_payload, dict)
    assert str(result_payload["receptor_final_coordinates_sha256"]).startswith("sha256:")
    assert result_payload["receptor_mobile_hydrogen_count"] == 1
