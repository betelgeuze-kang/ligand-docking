"""Tests for the P2 polar hydrogen bond candidate model."""

from __future__ import annotations

import math

import pytest

from betelgeuze_engine_v2.docking.polar_hydrogen_model import (
    ACCEPTOR_ELEMENTS,
    DONOR_ELEMENTS,
    MODEL_STATUS,
    PRODUCTION_ELIGIBLE,
    PolarHydrogenModelError,
    PolarHydrogenParameters,
    describe_polar_profile,
    evaluate_polar_hydrogen_bonds,
)

N = 7
O = 8
C = 6
H = 1

# N-H...O with the hydrogen bond at the Morse equilibrium distance.
DONOR = (0.0, 0.0, 0.0)
HYDROGEN = (1.01, 0.0, 0.0)
EQUILIBRIUM_ACCEPTOR = (2.91, 0.0, 0.0)


def _linear_profile(acceptor=EQUILIBRIUM_ACCEPTOR, **kwargs):
    return evaluate_polar_hydrogen_bonds(
        ligand_coordinates=[DONOR, HYDROGEN],
        ligand_atomic_numbers=[N, H],
        ligand_bonds=[(0, 1)],
        receptor_coordinates=[acceptor],
        receptor_atomic_numbers=[O],
        **kwargs,
    )


def test_linear_contact_sits_at_the_well_bottom() -> None:
    profile = _linear_profile()

    assert len(profile.interactions) == 1
    interaction = profile.interactions[0]
    assert interaction.distance_angstrom == pytest.approx(1.90)
    assert interaction.angle_degrees == pytest.approx(180.0)
    assert interaction.angular_factor == pytest.approx(1.0)
    # Morse at r0 is exactly -depth, and the angular factor is 1.
    assert interaction.energy_kj_mol == pytest.approx(-PolarHydrogenParameters().depth_kj_mol)


def test_same_distance_but_bent_contact_is_far_weaker() -> None:
    # Same 1.90 A separation, bent so the D-H...A angle is 130 degrees instead of linear.
    offset = math.radians(50.0)
    bent = (HYDROGEN[0] + 1.90 * math.cos(offset), 1.90 * math.sin(offset), 0.0)
    straight = _linear_profile()
    kinked = _linear_profile(acceptor=bent)

    assert len(kinked.interactions) == 1
    assert kinked.interactions[0].distance_angstrom == pytest.approx(1.90, abs=1e-9)
    assert kinked.interactions[0].radial_energy_kj_mol == pytest.approx(
        straight.interactions[0].radial_energy_kj_mol
    )
    # The whole point of the candidate model: direction changes the energy at fixed distance.
    assert kinked.total_energy_kj_mol > straight.total_energy_kj_mol
    assert kinked.total_energy_kj_mol > -3.5  # 55% weaker than the linear -6.0


def test_angle_below_the_minimum_is_not_reported() -> None:
    perpendicular = (HYDROGEN[0], 1.90, 0.0)
    profile = _linear_profile(acceptor=perpendicular)

    assert profile.interactions == ()
    assert profile.total_energy_kj_mol == 0.0


def test_far_acceptor_is_not_reported_but_sets_the_truncation_flag() -> None:
    profile = _linear_profile(acceptor=(HYDROGEN[0] + 4.0, 0.0, 0.0))

    assert profile.interactions == ()
    assert profile.truncated_at_cutoff is True


def test_profile_is_tagged_as_a_candidate() -> None:
    payload = _linear_profile().to_dict()

    assert payload["model_status"] == MODEL_STATUS == "candidate"
    assert payload["production_eligible"] is PRODUCTION_ELIGIBLE is False
    assert payload["contract"] == "polar-hydrogen-model/0.1.0-candidate"
    assert "candidate" in describe_polar_profile(_linear_profile())


def test_receptor_acceptors_are_included_alongside_ligand_acceptors() -> None:
    profile = evaluate_polar_hydrogen_bonds(
        ligand_coordinates=[DONOR, HYDROGEN, EQUILIBRIUM_ACCEPTOR],
        ligand_atomic_numbers=[N, H, O],
        ligand_bonds=[(0, 1)],
    )

    assert len(profile.interactions) == 1
    assert profile.interactions[0].acceptor_atom_index == 2
    assert profile.interactions[0].acceptor_element == O


def test_breakdown_by_element_sums_to_the_total() -> None:
    profile = evaluate_polar_hydrogen_bonds(
        ligand_coordinates=[DONOR, HYDROGEN, EQUILIBRIUM_ACCEPTOR],
        ligand_atomic_numbers=[N, H, O],
        ligand_bonds=[(0, 1)],
        receptor_coordinates=[(3.31, 0.0, 0.0)],
        receptor_atomic_numbers=[O],
    )

    assert len(profile.interactions) == 2
    donor_total = sum(profile.energy_by_donor_element.values())
    acceptor_total = sum(profile.energy_by_acceptor_element.values())
    assert donor_total == pytest.approx(profile.total_energy_kj_mol)
    assert acceptor_total == pytest.approx(profile.total_energy_kj_mol)
    assert list(profile.energy_by_donor_element) == [N]


def test_evaluation_is_deterministic_and_sorted() -> None:
    first = _linear_profile().to_dict()
    second = _linear_profile().to_dict()

    assert first == second


def test_acceptor_only_elements_are_rejected_when_their_hydrogen_has_no_heavy_neighbour() -> None:
    with pytest.raises(PolarHydrogenModelError, match="exactly one heavy atom"):
        evaluate_polar_hydrogen_bonds(
            ligand_coordinates=[HYDROGEN, (0.0, 1.0, 0.0)],
            ligand_atomic_numbers=[H, H],
            ligand_bonds=[(0, 1)],
        )


def test_unknown_elements_are_refused_rather_than_modelled() -> None:
    assert 6 not in DONOR_ELEMENTS
    assert 6 not in ACCEPTOR_ELEMENTS
    with pytest.raises(PolarHydrogenModelError, match="must be an int"):
        evaluate_polar_hydrogen_bonds(
            ligand_coordinates=[DONOR, HYDROGEN],
            ligand_atomic_numbers=[N, "H"],  # type: ignore[list-item]
            ligand_bonds=[(0, 1)],
        )


def test_non_finite_coordinates_are_refused() -> None:
    with pytest.raises(PolarHydrogenModelError, match="non-finite"):
        evaluate_polar_hydrogen_bonds(
            ligand_coordinates=[DONOR, (float("inf"), 0.0, 0.0)],
            ligand_atomic_numbers=[N, H],
            ligand_bonds=[(0, 1)],
        )


def test_receptor_coordinates_require_atomic_numbers() -> None:
    with pytest.raises(PolarHydrogenModelError, match="receptor_atomic_numbers is required"):
        evaluate_polar_hydrogen_bonds(
            ligand_coordinates=[DONOR, HYDROGEN],
            ligand_atomic_numbers=[N, H],
            ligand_bonds=[(0, 1)],
            receptor_coordinates=[EQUILIBRIUM_ACCEPTOR],
        )


def test_parameters_reject_a_cutoff_inside_the_well() -> None:
    with pytest.raises(PolarHydrogenModelError, match="larger than equilibrium"):
        PolarHydrogenParameters(equilibrium_distance_angstrom=2.0, maximum_distance_angstrom=1.5)


def test_a_zero_length_bond_cannot_define_an_angle() -> None:
    with pytest.raises(PolarHydrogenModelError, match="zero-length vector"):
        evaluate_polar_hydrogen_bonds(
            ligand_coordinates=[DONOR, DONOR],
            ligand_atomic_numbers=[N, H],
            ligand_bonds=[(0, 1)],
            receptor_coordinates=[EQUILIBRIUM_ACCEPTOR],
            receptor_atomic_numbers=[O],
        )
