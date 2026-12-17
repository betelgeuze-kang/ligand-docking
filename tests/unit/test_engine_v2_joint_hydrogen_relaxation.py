"""Unit tests for the joint hydrogen relaxation stage (R6-P1)."""

from __future__ import annotations

import math

import pytest
import torch

from betelgeuze_engine_v2.docking.hydrogen_geometry import (
    REFERENCE_H_BOND_LENGTH_ANGSTROM,
)
from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import (
    ENERGY_TERM_NAMES,
    JOINT_RELAXATION_CONTRACT,
    JointHydrogenRelaxation,
    JointRelaxationConfig,
    JointRelaxationError,
)

C = 6
H = 1
O = 8

#: A minimal tetrahedral carbon: C at the origin, H1 on +x, H2 pushed towards H1 so that
#: the initial pose carries both a stretched C-H bond and a short H...H contact.
CLASH_C = (0.0, 0.0, 0.0)
CLASH_H1 = (1.60, 0.0, 0.0)
CLASH_H2 = (0.30, 0.55, 0.0)


def _clash_pose() -> tuple[torch.Tensor, tuple[int, ...], tuple[tuple[int, int], ...]]:
    coordinates = torch.tensor([CLASH_C, CLASH_H1, CLASH_H2], dtype=torch.float64)
    elements = (C, H, H)
    bonds = ((0, 1), (0, 2))
    return coordinates, elements, bonds


def test_stretched_ch_bond_approaches_reference_length() -> None:
    coordinates, elements, bonds = _clash_pose()
    result = JointHydrogenRelaxation().relax(
        coordinates=coordinates, atomic_numbers=elements, bonds=bonds
    )

    reference = REFERENCE_H_BOND_LENGTH_ANGSTROM[C]
    # H1 starts stretched (1.60 Å) and H2 starts compressed (0.63 Å); each may move in
    # either direction, but both have to end near the reference length.
    for hydrogen in (1, 2):
        length = float(torch.linalg.norm(result.coordinates[hydrogen] - result.coordinates[0]))
        before = float(torch.linalg.norm(coordinates[hydrogen] - coordinates[0]))
        assert abs(length - reference) < abs(before - reference)
        assert abs(length - reference) < 0.02


def test_short_h_h_contact_is_relieved_above_the_floor() -> None:
    coordinates, elements, bonds = _clash_pose()
    config = JointRelaxationConfig(position_restraint_kj_mol_angstrom2=0.0)
    result = JointHydrogenRelaxation(config).relax(
        coordinates=coordinates, atomic_numbers=elements, bonds=bonds
    )

    assert result.minimum_h_h_contact_initial_angstrom is not None
    assert result.minimum_h_h_contact_initial_angstrom < config.h_h_contact_floor_angstrom
    assert result.minimum_h_h_contact_final_angstrom is not None
    assert result.minimum_h_h_contact_final_angstrom > result.minimum_h_h_contact_initial_angstrom
    assert result.final_energy_kj_mol < result.initial_energy_kj_mol


def test_h_x_h_angle_moves_towards_reference() -> None:
    coordinates, elements, bonds = _clash_pose()
    angle_before = _angle(coordinates[1], coordinates[0], coordinates[2])
    result = JointHydrogenRelaxation().relax(
        coordinates=coordinates, atomic_numbers=elements, bonds=bonds
    )
    angle_after = _angle(result.coordinates[1], result.coordinates[0], result.coordinates[2])
    reference = math.radians(109.47)
    assert abs(angle_after - reference) < abs(angle_before - reference)


def test_heavy_atoms_are_never_moved() -> None:
    coordinates, elements, bonds = _clash_pose()
    result = JointHydrogenRelaxation().relax(
        coordinates=coordinates, atomic_numbers=elements, bonds=bonds
    )

    assert result.fixed_atom_indices == (0,)
    assert result.mobile_atom_indices == (1, 2)
    assert torch.equal(result.coordinates[0], coordinates[0])
    assert result.heavy_atom_displacement_max_angstrom == 0.0


def test_receptor_heavy_contact_pushes_the_hydrogen_back() -> None:
    coordinates = torch.tensor([CLASH_C, (1.05, 0.0, 0.0)], dtype=torch.float64)
    elements = (C, H)
    bonds = ((0, 1),)
    # The receptor carbon sits perpendicular to the C-H axis, 0.75 Å above the hydrogen,
    # so the only way to relieve the clash is to rotate the hydrogen around its parent.
    # A collinear clash would instead have the C-H bond win the tug-of-war and push the
    # hydrogen *through* the receptor atom, which is exactly the failure G2-3B named.
    receptor = torch.tensor([(1.09, 0.75, 0.0)], dtype=torch.float64)

    result = JointHydrogenRelaxation(JointRelaxationConfig(position_restraint_kj_mol_angstrom2=0.0)).relax(
        coordinates=coordinates,
        atomic_numbers=elements,
        bonds=bonds,
        receptor_coordinates=receptor,
        receptor_atomic_numbers=(C,),
        receptor_contact_atom_indices=(0,),
    )

    assert result.receptor_present
    assert result.minimum_receptor_contact_initial_angstrom is not None
    assert result.minimum_receptor_contact_initial_angstrom < 1.9
    assert result.minimum_receptor_contact_final_angstrom is not None
    assert result.minimum_receptor_contact_final_angstrom > result.minimum_receptor_contact_initial_angstrom
    assert result.minimum_receptor_contact_final_angstrom > 1.5
    assert result.final_energy_kj_mol < result.initial_energy_kj_mol
    # The X-H bond has to survive the rotation, not be traded away for the contact.
    bond = float(torch.linalg.norm(result.coordinates[1] - result.coordinates[0]))
    assert abs(bond - REFERENCE_H_BOND_LENGTH_ANGSTROM[C]) < 0.05


def test_receptor_hydrogen_contact_term_is_applied() -> None:
    coordinates = torch.tensor([CLASH_C, (1.09, 0.0, 0.0)], dtype=torch.float64)
    receptor = torch.tensor([(1.09, 0.70, 0.0)], dtype=torch.float64)
    result = JointHydrogenRelaxation(JointRelaxationConfig(position_restraint_kj_mol_angstrom2=0.0)).relax(
        coordinates=coordinates,
        atomic_numbers=(C, H),
        bonds=((0, 1),),
        receptor_coordinates=receptor,
        receptor_atomic_numbers=(H,),
        receptor_contact_atom_indices=(0,),
    )

    assert result.initial_energy_terms["receptor_h_contact"] > 0.0
    assert result.final_energy_terms["receptor_h_contact"] < result.initial_energy_terms["receptor_h_contact"]
    assert result.initial_energy_terms["receptor_heavy_contact"] == 0.0


def test_position_restraint_caps_travel() -> None:
    coordinates, elements, bonds = _clash_pose()
    config = JointRelaxationConfig(
        position_restraint_kj_mol_angstrom2=5000.0,
        maximum_displacement_angstrom=0.10,
    )
    result = JointHydrogenRelaxation(config).relax(
        coordinates=coordinates, atomic_numbers=elements, bonds=bonds
    )
    assert result.maximum_hydrogen_displacement_angstrom <= config.maximum_displacement_angstrom + 1e-12
    assert result.final_energy_terms["position_restraint"] > 0.0


def test_energy_bookkeeping_is_consistent() -> None:
    coordinates, elements, bonds = _clash_pose()
    result = JointHydrogenRelaxation().relax(
        coordinates=coordinates, atomic_numbers=elements, bonds=bonds
    )
    assert set(result.initial_energy_terms) == set(ENERGY_TERM_NAMES)
    assert math.isclose(
        sum(result.final_energy_terms.values()), result.final_energy_kj_mol, rel_tol=1e-9, abs_tol=1e-9
    )
    assert math.isclose(
        result.energy_change_kj_mol,
        sum(result.component_change(name) for name in ENERGY_TERM_NAMES),
        rel_tol=1e-9,
        abs_tol=1e-9,
    )
    assert result.contract == JOINT_RELAXATION_CONTRACT


def test_relaxation_is_deterministic() -> None:
    coordinates, elements, bonds = _clash_pose()
    engine = JointHydrogenRelaxation()
    first = engine.relax(coordinates=coordinates, atomic_numbers=elements, bonds=bonds)
    second = engine.relax(coordinates=coordinates, atomic_numbers=elements, bonds=bonds)
    assert first.final_coordinates_sha256 == second.final_coordinates_sha256
    assert first.initial_coordinates_sha256 == second.initial_coordinates_sha256
    assert first.steps_executed == second.steps_executed


def test_step_limit_is_reported_verbatim() -> None:
    coordinates, elements, bonds = _clash_pose()
    result = JointHydrogenRelaxation(JointRelaxationConfig(max_steps=1)).relax(
        coordinates=coordinates, atomic_numbers=elements, bonds=bonds
    )
    assert result.steps_executed == 1
    assert result.termination_status == "step-limit"


def test_clean_pose_converges_on_the_first_step() -> None:
    reference = REFERENCE_H_BOND_LENGTH_ANGSTROM[C]
    half = math.radians(109.47) / 2.0
    coordinates = torch.tensor(
        [
            CLASH_C,
            (reference * math.cos(half), reference * math.sin(half), 0.0),
            (reference * math.cos(half), -reference * math.sin(half), 0.0),
        ],
        dtype=torch.float64,
    )
    result = JointHydrogenRelaxation().relax(
        coordinates=coordinates, atomic_numbers=(C, H, H), bonds=((0, 1), (0, 2))
    )
    assert result.termination_status in {"converged", "step-limit"}
    assert abs(result.energy_change_kj_mol) < 1e-2
    assert result.maximum_hydrogen_displacement_angstrom < 1e-2


def test_no_hydrogens_is_refused() -> None:
    coordinates = torch.tensor([(0.0, 0.0, 0.0), (1.5, 0.0, 0.0)], dtype=torch.float64)
    with pytest.raises(JointRelaxationError, match="at least one hydrogen"):
        JointHydrogenRelaxation().relax(coordinates=coordinates, atomic_numbers=(C, C), bonds=((0, 1),))


def test_non_finite_coordinates_are_refused() -> None:
    coordinates = torch.tensor([(0.0, 0.0, 0.0), (float("nan"), 0.0, 0.0)], dtype=torch.float64)
    with pytest.raises(JointRelaxationError, match="non-finite"):
        JointHydrogenRelaxation().relax(coordinates=coordinates, atomic_numbers=(C, H), bonds=((0, 1),))


def test_hydrogen_without_bond_is_refused() -> None:
    coordinates = torch.tensor([(0.0, 0.0, 0.0), (1.09, 0.0, 0.0)], dtype=torch.float64)
    with pytest.raises(JointRelaxationError, match="no X-H bond"):
        JointHydrogenRelaxation().relax(coordinates=coordinates, atomic_numbers=(C, H), bonds=())


def test_unknown_heavy_element_is_refused_with_the_element() -> None:
    coordinates = torch.tensor([(0.0, 0.0, 0.0), (1.09, 0.0, 0.0)], dtype=torch.float64)
    with pytest.raises(JointRelaxationError, match="element 34"):
        JointHydrogenRelaxation().relax(coordinates=coordinates, atomic_numbers=(34, H), bonds=((0, 1),))


def test_config_rejects_contact_floors_in_the_wrong_order() -> None:
    with pytest.raises(JointRelaxationError, match="must be smaller than"):
        JointRelaxationConfig(h_h_contact_floor_angstrom=2.0, receptor_contact_floor_angstrom=1.9)


def test_config_rejects_negative_restraint() -> None:
    with pytest.raises(JointRelaxationError, match="must not be negative"):
        JointRelaxationConfig(position_restraint_kj_mol_angstrom2=-1.0)


def test_contact_indices_require_atomic_numbers() -> None:
    coordinates = torch.tensor([(0.0, 0.0, 0.0), (1.09, 0.0, 0.0)], dtype=torch.float64)
    with pytest.raises(JointRelaxationError, match="requires receptor_atomic_numbers"):
        JointHydrogenRelaxation().relax(
            coordinates=coordinates,
            atomic_numbers=(C, H),
            bonds=((0, 1),),
            receptor_coordinates=torch.zeros((1, 3), dtype=torch.float64),
            receptor_contact_atom_indices=(0,),
        )


def test_receptor_contact_indices_out_of_range_are_refused() -> None:
    coordinates = torch.tensor([(0.0, 0.0, 0.0), (1.09, 0.0, 0.0)], dtype=torch.float64)
    with pytest.raises(JointRelaxationError, match="out of range"):
        JointHydrogenRelaxation().relax(
            coordinates=coordinates,
            atomic_numbers=(C, H),
            bonds=((0, 1),),
            receptor_coordinates=torch.zeros((1, 3), dtype=torch.float64),
            receptor_atomic_numbers=(C,),
            receptor_contact_atom_indices=(3,),
        )


def test_result_to_dict_is_receipt_ready() -> None:
    coordinates, elements, bonds = _clash_pose()
    result = JointHydrogenRelaxation().relax(
        coordinates=coordinates, atomic_numbers=elements, bonds=bonds
    )
    payload = result.to_dict()
    assert payload["contract"] == JOINT_RELAXATION_CONTRACT
    assert payload["fixed_atom_count"] == 1
    assert payload["mobile_atom_indices"] == [1, 2]
    assert payload["heavy_atom_displacement_max_angstrom"] == 0.0
    assert payload["termination_status"] in {"converged", "step-limit", "step-rejected"}
    assert set(payload["config"]) == set(result.config.to_dict())


def _angle(first: torch.Tensor, vertex: torch.Tensor, second: torch.Tensor) -> float:
    a = first - vertex
    b = second - vertex
    cosine = torch.dot(a, b) / (torch.linalg.norm(a) * torch.linalg.norm(b))
    return float(torch.acos(torch.clamp(cosine, -1.0, 1.0)))


def _collinear_clash_result(config: JointRelaxationConfig) -> object:
    # A stretched C-H bond and a receptor atom on the *same axis* give the two terms a
    # shared direction: lengthening the bond towards its reference also shortens the
    # receptor contact.  Total energy falls while the geometry gets worse.
    coordinates = torch.tensor([(0.0, 0.0, 0.0), (1.05, 0.0, 0.0)], dtype=torch.float64)
    receptor = torch.tensor([(2.00, 0.0, 0.0)], dtype=torch.float64)
    return JointHydrogenRelaxation(config).relax(
        coordinates=coordinates,
        atomic_numbers=(C, H),
        bonds=((0, 1),),
        receptor_coordinates=receptor,
        receptor_atomic_numbers=(C,),
        receptor_contact_atom_indices=(0,),
    )


def test_collinear_clash_is_visible_when_the_guard_is_off() -> None:
    result = _collinear_clash_result(
        JointRelaxationConfig(position_restraint_kj_mol_angstrom2=0.0, reject_on_receptor_contact_worsening=False)
    )

    assert result.minimum_receptor_contact_final_angstrom < result.minimum_receptor_contact_initial_angstrom
    # The energy model did what it was asked to do: it lowered the total by trading a
    # receptor clash for a shorter X-H bond.
    assert result.final_energy_kj_mol < result.initial_energy_kj_mol
    assert result.termination_status in {"converged", "step-limit", "step-rejected"}


def test_collinear_clash_is_rolled_back_by_default() -> None:
    result = _collinear_clash_result(JointRelaxationConfig(position_restraint_kj_mol_angstrom2=0.0))

    assert result.termination_status == "rejected-contact-worsening"
    # The pose comes back exactly as it went in -- no silent partial move.
    assert torch.equal(result.coordinates, result.initial_coordinates)
    assert result.maximum_hydrogen_displacement_angstrom == 0.0
    assert result.final_energy_kj_mol == pytest.approx(result.initial_energy_kj_mol)
    assert result.minimum_receptor_contact_final_angstrom == pytest.approx(
        result.minimum_receptor_contact_initial_angstrom
    )
    assert result.to_dict()["termination_status"] == "rejected-contact-worsening"
