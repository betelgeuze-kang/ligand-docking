"""R6-3 residual contract tests: exact accounting, all-fail receipts, contrasts, versions."""

from __future__ import annotations

import pytest
import torch

from betelgeuze_engine_v2.docking.joint_hydrogen_refined_search import (
    JOINT_HYDROGEN_REFINED_SEARCH_CONTRACT,
    LEGACY_JOINT_HYDROGEN_REFINED_SEARCH_CONTRACTS,
    SUPPORTED_JOINT_HYDROGEN_REFINED_SEARCH_CONTRACTS,
)
from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import (
    JOINT_RELAXATION_CONTRACT,
    LEGACY_JOINT_RELAXATION_CONTRACTS,
    JointHydrogenRelaxation,
    JointRelaxationConfig,
    JointRelaxationError,
    SUPPORTED_JOINT_RELAXATION_CONTRACTS,
    is_supported_contract,
)
from betelgeuze_engine_v2.docking.joint_relaxation_stage import (
    JOINT_RELAXATION_STAGE_CONTRACT,
    LEGACY_JOINT_RELAXATION_STAGE_CONTRACTS,
    JointRelaxationStageError,
    JointRelaxationStageReceipt,
    StagePose,
    run_joint_relaxation_stage,
)

# Ligand: C0--H1 stretched to 1.40 A (bond target 1.09).  Receptor: C0--H1 at its bond
# length, parked 0.91 A from the ligand hydrogen so the proton contact term has work to do.
LIGAND_COORDINATES = ((0.0, 0.0, 0.0), (1.40, 0.0, 0.0))
LIGAND_ATOMIC_NUMBERS = (6, 1)
LIGAND_BONDS = ((0, 1),)
RECEPTOR_COORDINATES = ((2.60, 0.90, 0.0), (1.51, 0.90, 0.0))
RECEPTOR_ATOMIC_NUMBERS = (6, 1)
RECEPTOR_BONDS = ((0, 1),)
RECEPTOR_CONTACT_INDICES = (0, 1)


def _relax(receptor_mobile=(1,), h_h_contact=50.0):
    return JointHydrogenRelaxation(
        JointRelaxationConfig(
            max_steps=200,
            h_h_contact_kj_mol_angstrom2=h_h_contact,
            maximum_displacement_angstrom=1.25,
            receptor_h_maximum_displacement_angstrom=0.5,
        )
    ).relax(
        coordinates=torch.tensor(LIGAND_COORDINATES, dtype=torch.float64),
        atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        bonds=LIGAND_BONDS,
        receptor_coordinates=torch.tensor(RECEPTOR_COORDINATES, dtype=torch.float64),
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_contact_atom_indices=RECEPTOR_CONTACT_INDICES,
        receptor_bonds=RECEPTOR_BONDS,
        receptor_mobile_hydrogen_indices=receptor_mobile,
    )


def test_ligand_hydrogen_endpoint_depends_on_whether_pocket_hydrogen_is_mobile() -> None:
    # ``None`` means "no mobile pocket hydrogen": the receptor hydrogen is still part of
    # the contact set, it is simply not an optimisation variable.
    ligand_fixed = _relax(receptor_mobile=None)
    joint = _relax(receptor_mobile=(1,))

    # Same starting coordinates, same ligand; the only difference is that the receptor
    # hydrogen may move.  If the joint contact term were absent, the ligand endpoint
    # would be identical in both runs.
    ligand_shift = (joint.coordinates[1] - ligand_fixed.coordinates[1]).abs().max()
    assert ligand_shift > 0.005, ligand_shift
    # And the pocket hydrogen really did move, within its own cap.
    assert joint.receptor_maximum_hydrogen_displacement_angstrom > 0.02
    assert joint.receptor_maximum_hydrogen_displacement_angstrom <= 0.5 + 1e-12
    assert ligand_fixed.receptor_final_coordinates is not None
    assert torch.equal(
        ligand_fixed.receptor_final_coordinates, torch.tensor(RECEPTOR_COORDINATES, dtype=torch.float64)
    )


def test_disabling_the_proton_contact_term_changes_the_pocket_hydrogen() -> None:
    with_contact = _relax()
    without_contact = _relax(h_h_contact=0.0)

    displacement_with = with_contact.receptor_maximum_hydrogen_displacement_angstrom
    displacement_without = without_contact.receptor_maximum_hydrogen_displacement_angstrom
    # The proton contact term is the only force pushing the two hydrogens apart: with it
    # off, the pocket hydrogen is at its bond length already and has no reason to move.
    assert displacement_without < 1e-6
    assert displacement_with > 0.1
    # And switching it off must also change the ligand endpoint, not just the receptor's.
    ligand_shift = (with_contact.coordinates[1] - without_contact.coordinates[1]).abs().max()
    assert ligand_shift > 0.005


def test_unselected_pocket_hydrogens_are_not_moved() -> None:
    # One mobile pocket hydrogen on C0 and a second, unrelated {C2, H3} pair far away.
    coordinates = (
        (2.60, 0.90, 0.0),
        (1.51, 0.90, 0.0),
        (8.00, 8.00, 8.00),
        (9.09, 8.00, 8.00),
    )
    bonds = ((0, 1), (2, 3))
    result = JointHydrogenRelaxation(JointRelaxationConfig(max_steps=50)).relax(
        coordinates=torch.tensor(LIGAND_COORDINATES, dtype=torch.float64),
        atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        bonds=LIGAND_BONDS,
        receptor_coordinates=torch.tensor(coordinates, dtype=torch.float64),
        receptor_atomic_numbers=(6, 1, 6, 1),
        receptor_contact_atom_indices=(0, 1, 2, 3),
        receptor_bonds=bonds,
        receptor_mobile_hydrogen_indices=(1,),
    )
    assert result.receptor_final_coordinates is not None
    assert torch.allclose(
        result.receptor_final_coordinates[3],
        torch.tensor(coordinates[3], dtype=torch.float64),
    )


def test_stage_requires_exact_accounting() -> None:
    pose = StagePose(
        pose_id="pose-1",
        coordinates=LIGAND_COORDINATES,
        atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        bonds=LIGAND_BONDS,
    )
    receipt = run_joint_relaxation_stage((pose,), fail_on_pose_error=False)
    assert receipt.input_pose_count == 1

    with pytest.raises(JointRelaxationStageError, match="exactly"):
        JointRelaxationStageReceipt(
            poses=receipt.poses,
            config=receipt.config,
            receptor_pose_count=0,
            total_energy_kj_mol=0.0,
            input_pose_count=10,  # claims ten inputs, accounts for one
        )
    with pytest.raises(JointRelaxationStageError, match="at most once"):
        JointRelaxationStageReceipt(
            poses=receipt.poses,
            config=receipt.config,
            receptor_pose_count=0,
            total_energy_kj_mol=0.0,
            input_pose_count=2,
            failed_pose_ids=("pose-1",),
            failure_reasons={"pose-1": "x"},
        )


def test_stage_all_failed_input_keeps_ids_and_reasons() -> None:
    bad = StagePose(
        pose_id="bad-pose",
        coordinates=LIGAND_COORDINATES,
        atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        bonds=((0, 9),),  # bond to an atom that does not exist
    )
    with pytest.raises(JointRelaxationStageError):
        run_joint_relaxation_stage((bad,))

    receipt = run_joint_relaxation_stage((bad,), fail_on_pose_error=False)
    assert receipt.poses == ()
    assert receipt.failed_pose_ids == ("bad-pose",)
    assert "bad-pose" in receipt.failure_reasons
    assert receipt.input_pose_count == 1
    assert receipt.successor_scope == "none"
    payload = receipt.to_dict()
    assert payload["failed_pose_ids"] == ["bad-pose"]


def test_contract_versions_are_explicit_and_legacy_is_readable() -> None:
    assert JOINT_RELAXATION_CONTRACT == "joint-hydrogen-relaxation/1.1.0"
    assert JOINT_RELAXATION_STAGE_CONTRACT == "joint-hydrogen-relaxation-stage/1.1.0"
    assert JOINT_HYDROGEN_REFINED_SEARCH_CONTRACT == "joint-hydrogen-refined-search/1.1.0"
    assert "joint-hydrogen-relaxation/1.0.0" in LEGACY_JOINT_RELAXATION_CONTRACTS
    assert "joint-hydrogen-relaxation-stage/1.0.0" in LEGACY_JOINT_RELAXATION_STAGE_CONTRACTS
    assert "joint-hydrogen-refined-search/1.0.0" in LEGACY_JOINT_HYDROGEN_REFINED_SEARCH_CONTRACTS
    assert is_supported_contract("joint-hydrogen-relaxation/1.0.0")
    assert is_supported_contract(JOINT_RELAXATION_CONTRACT)
    assert not is_supported_contract("joint-hydrogen-relaxation/2.0.0")
    assert SUPPORTED_JOINT_RELAXATION_CONTRACTS == {
        "joint-hydrogen-relaxation/1.0.0",
        "joint-hydrogen-relaxation/1.1.0",
    }
    assert SUPPORTED_JOINT_HYDROGEN_REFINED_SEARCH_CONTRACTS == {
        "joint-hydrogen-refined-search/1.0.0",
        "joint-hydrogen-refined-search/1.1.0",
    }


def test_negative_proton_contact_constant_is_rejected() -> None:
    with pytest.raises(JointRelaxationError, match="must not be negative"):
        JointRelaxationConfig(h_h_contact_kj_mol_angstrom2=-1.0)
    # Zero is the documented "term off" control, not an error.
    assert JointRelaxationConfig(h_h_contact_kj_mol_angstrom2=0.0).h_h_contact_kj_mol_angstrom2 == 0.0
