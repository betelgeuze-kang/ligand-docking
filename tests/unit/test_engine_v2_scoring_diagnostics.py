"""Unit tests for the pose pair diagnostics (R6-P2)."""

from __future__ import annotations

import math

import pytest

from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import ENERGY_TERM_NAMES
from betelgeuze_engine_v2.docking.scoring_diagnostics import (
    PAIR_DIAGNOSTIC_CONTRACT,
    PairDiagnosticConfig,
    PairDiagnosticError,
    PosePairDiagnostics,
    decompose_pose_interactions,
    summarise_diagnostics,
)

C = 6
H = 1
N = 7
O = 8


def _water_like(position: tuple[float, float, float]) -> tuple[list[tuple[float, float, float]], list[int], list[tuple[int, int]]]:
    """One O-H donor with the hydrogen pointing along +x."""
    coordinates = [position, (position[0] + 0.96, position[1], position[2])]
    return coordinates, [O, H], [(0, 1)]


def test_hydrogen_bond_is_reported_with_its_angle() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _water_like((0.0, 0.0, 0.0))
    payload = decompose_pose_interactions(
        ligand_coordinates=ligand_coordinates,
        ligand_atomic_numbers=ligand_elements,
        ligand_bonds=ligand_bonds,
        receptor_coordinates=[(2.80, 0.0, 0.0)],
        receptor_atomic_numbers=[O],
    )

    bonds = payload.interactions_of("hydrogen_bond")
    assert len(bonds) == 1
    row = bonds[0]
    assert row.ligand_atom == 1 and row.receptor_atom == 0
    assert row.angle_degrees is not None and row.angle_degrees > 170.0
    assert 0.0 < row.directional_weight <= 1.0
    assert payload.counts["hydrogen_bond"] == 1
    assert payload.counts["vdw_clash"] == 0


def test_bent_donor_is_not_called_a_hydrogen_bond() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _water_like((0.0, 0.0, 0.0))
    # Acceptor sits beside the hydrogen, so D-H...A is ~60 degrees instead of ~180.
    payload = decompose_pose_interactions(
        ligand_coordinates=ligand_coordinates,
        ligand_atomic_numbers=ligand_elements,
        ligand_bonds=ligand_bonds,
        receptor_coordinates=[(0.96, 1.60, 0.0)],
        receptor_atomic_numbers=[O],
    )
    assert payload.counts["hydrogen_bond"] == 0
    assert payload.counts["vdw_contact"] + payload.counts["vdw_clash"] >= 1


def test_clash_overlap_is_reported_for_a_buried_pair() -> None:
    payload = decompose_pose_interactions(
        ligand_coordinates=[(0.0, 0.0, 0.0)],
        ligand_atomic_numbers=[C],
        ligand_bonds=[],
        receptor_coordinates=[(1.20, 0.0, 0.0)],
        receptor_atomic_numbers=[C],
    )
    clashes = payload.interactions_of("vdw_clash")
    assert len(clashes) == 1
    overlap = clashes[0].overlap_angstrom
    assert overlap is not None
    assert math.isclose(overlap, 1.70 + 1.70 - 1.20, rel_tol=1e-9)
    assert payload.counts["vdw_clash"] == 1


def test_far_pairs_are_not_reported() -> None:
    payload = decompose_pose_interactions(
        ligand_coordinates=[(0.0, 0.0, 0.0)],
        ligand_atomic_numbers=[C],
        ligand_bonds=[],
        receptor_coordinates=[(9.0, 0.0, 0.0)],
        receptor_atomic_numbers=[C],
    )
    assert payload.interactions == ()
    assert payload.counts == {"vdw_clash": 0, "vdw_contact": 0, "hydrogen_bond": 0}


def test_internal_strain_reports_stretched_bonds_and_h_h_contacts() -> None:
    payload = decompose_pose_interactions(
        ligand_coordinates=[(0.0, 0.0, 0.0), (1.30, 0.0, 0.0), (0.90, 0.40, 0.0)],
        ligand_atomic_numbers=[C, H, H],
        ligand_bonds=[(0, 1), (0, 2)],
        receptor_coordinates=[(8.0, 8.0, 8.0)],
        receptor_atomic_numbers=[C],
    )
    terms = payload.internal_strain_terms
    assert set(terms) == set(ENERGY_TERM_NAMES)
    assert terms["x_h_stretch"] > 0.0
    # H...H distance is ~0.46 A, far below the 1.6 A floor.
    assert terms["h_h_contact"] > 0.0
    assert payload.total_internal_strain_kj_mol == pytest.approx(sum(terms.values()))


def test_to_dict_is_receipt_ready() -> None:
    payload = decompose_pose_interactions(
        ligand_coordinates=[(0.0, 0.0, 0.0)],
        ligand_atomic_numbers=[C],
        ligand_bonds=[],
        receptor_coordinates=[(3.0, 0.0, 0.0)],
        receptor_atomic_numbers=[C],
    )
    document = payload.to_dict()
    assert document["contract"] == PAIR_DIAGNOSTIC_CONTRACT
    assert document["counts"]["vdw_contact"] >= 1
    assert isinstance(document["interactions"], list)
    assert set(document["config"]) == set(PairDiagnosticConfig().to_dict())


def test_summary_mentions_every_class_and_the_strain() -> None:
    payload = decompose_pose_interactions(
        ligand_coordinates=[(0.0, 0.0, 0.0)],
        ligand_atomic_numbers=[C],
        ligand_bonds=[],
        receptor_coordinates=[(1.2, 0.0, 0.0)],
        receptor_atomic_numbers=[C],
    )
    summary = summarise_diagnostics(payload)
    assert "clash=1" in summary
    assert "h_bond=0" in summary
    assert "internal_strain=" in summary


def test_unknown_element_is_refused_rather_than_guessed() -> None:
    with pytest.raises(PairDiagnosticError, match="no tabulated van der Waals radius"):
        decompose_pose_interactions(
            ligand_coordinates=[(0.0, 0.0, 0.0)],
            ligand_atomic_numbers=[34],
            ligand_bonds=[],
            receptor_coordinates=[(1.0, 0.0, 0.0)],
            receptor_atomic_numbers=[C],
        )


def test_coordinate_count_mismatch_is_refused() -> None:
    with pytest.raises(PairDiagnosticError, match="rows for"):
        decompose_pose_interactions(
            ligand_coordinates=[(0.0, 0.0, 0.0)],
            ligand_atomic_numbers=[C, C],
            ligand_bonds=[],
            receptor_coordinates=[(1.0, 0.0, 0.0)],
            receptor_atomic_numbers=[C],
        )


def test_non_finite_coordinate_is_refused() -> None:
    with pytest.raises(PairDiagnosticError, match="must be finite"):
        decompose_pose_interactions(
            ligand_coordinates=[(float("nan"), 0.0, 0.0)],
            ligand_atomic_numbers=[C],
            ligand_bonds=[],
            receptor_coordinates=[(1.0, 0.0, 0.0)],
            receptor_atomic_numbers=[C],
        )


def test_hydrogen_bonded_to_two_heavy_atoms_is_refused() -> None:
    with pytest.raises(PairDiagnosticError, match="bonded to two heavy atoms"):
        decompose_pose_interactions(
            ligand_coordinates=[(0.0, 0.0, 0.0), (0.96, 0.0, 0.0), (-0.96, 0.0, 0.0)],
            ligand_atomic_numbers=[O, H, O],
            ligand_bonds=[(0, 1), (1, 2)],
            receptor_coordinates=[(8.0, 8.0, 8.0)],
            receptor_atomic_numbers=[C],
        )


def test_config_rejects_a_negative_weight() -> None:
    with pytest.raises(PairDiagnosticError, match="must not be negative"):
        PairDiagnosticConfig(hydrogen_bond_weight=-1.0)


def test_result_requires_every_pair_class_in_counts() -> None:
    payload = PosePairDiagnostics(
        interactions=(),
        counts={"vdw_clash": 0, "vdw_contact": 0, "hydrogen_bond": 0},
        internal_strain_terms={name: 0.0 for name in ENERGY_TERM_NAMES},
        ligand_atom_count=1,
        receptor_atom_count=1,
        config=PairDiagnosticConfig(),
    )
    assert payload.counts["hydrogen_bond"] == 0


def test_tight_h_bond_cutoff_suppresses_long_bonds() -> None:
    ligand_coordinates, ligand_elements, ligand_bonds = _water_like((0.0, 0.0, 0.0))
    payload = decompose_pose_interactions(
        ligand_coordinates=ligand_coordinates,
        ligand_atomic_numbers=ligand_elements,
        ligand_bonds=ligand_bonds,
        # H...A is 2.20 A: inside the default 2.5 A gate, outside a tightened 2.0 A gate.
        receptor_coordinates=[(3.16, 0.0, 0.0)],
        receptor_atomic_numbers=[O],
        config=PairDiagnosticConfig(hydrogen_bond_max_distance_angstrom=2.0),
    )
    assert payload.counts["hydrogen_bond"] == 0
