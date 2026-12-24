"""Step8 P1 adversarial tests: chemistry-preserving post_relax + strict gate."""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import numpy as np
import pytest

from betelgeuze_engine_v2.docking import post_relax


ROOT = Path(__file__).resolve().parents[2]


def _tetrahedral_topology():
    elements = ["C", "H", "H", "H", "H"]
    center = np.array([0.0, 0.0, 0.0])
    raw = np.array(
        [
            [1.0, 1.0, 1.0],
            [1.0, -1.0, -1.0],
            [-1.0, 1.0, -1.0],
            [-1.0, -1.0, 1.0],
        ],
        dtype=np.float64,
    )
    neighbors = raw * (1.5 / math.sqrt(3.0))
    coordinates = np.vstack([center[None, :], neighbors])
    bonds = [
        {"atom_i": 0, "atom_j": idx, "order": 1.0, "aromatic": False}
        for idx in range(1, 5)
    ]
    return coordinates, elements, bonds


def test_strict_gate_pure_bond_angle_chirality_clash_rejections() -> None:
    coords, elements, bonds = _tetrahedral_topology()
    valid = post_relax.strict_chemistry_gate(
        coords,
        coords + np.array([0.3, -0.2, 0.1]),
        ligand_elements=elements,
        ligand_bonds=bonds,
        check_rdkit=False,
    )
    assert valid["ok"] is True, valid
    assert valid["topology_available"] is True

    # Bond length stretch beyond tolerance.
    stretched = coords.copy()
    direction = stretched[1] / np.linalg.norm(stretched[1])
    stretched[1] = stretched[1] + 0.10 * direction
    bond_gate = post_relax.strict_chemistry_gate(
        coords,
        stretched,
        ligand_elements=elements,
        ligand_bonds=bonds,
        check_rdkit=False,
    )
    assert bond_gate["ok"] is False
    assert bond_gate["reason"] == "bond_length_violation"

    # Angle distortion with preserved bond lengths.
    angled = coords.copy()
    angle = math.radians(15.0)
    axis = np.array([0.0, 0.0, 1.0])
    vec = angled[1]
    rotated = (
        vec * math.cos(angle)
        + np.cross(axis, vec) * math.sin(angle)
        + axis * np.dot(axis, vec) * (1.0 - math.cos(angle))
    )
    angled[1] = rotated
    angle_gate = post_relax.strict_chemistry_gate(
        coords,
        angled,
        ligand_elements=elements,
        ligand_bonds=bonds,
        check_rdkit=False,
    )
    assert angle_gate["ok"] is False
    assert angle_gate["reason"] in {
        "bond_angle_violation",
        "chirality_violation",
    }

    # Chirality inversion by swapping two substituent coordinates: all bonds
    # and angles are preserved, only the handedness flips.
    swapped = coords.copy()
    swapped[[1, 4]] = swapped[[4, 1]]
    chirality_gate = post_relax.strict_chemistry_gate(
        coords,
        swapped,
        ligand_elements=elements,
        ligand_bonds=bonds,
        check_rdkit=False,
    )
    assert chirality_gate["ok"] is False
    assert chirality_gate["reason"] == "chirality_violation"

    # Steric clash: rigidly move a disconnected fragment into another.
    clash_coords = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.5, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [11.5, 0.0, 0.0],
        ],
        dtype=np.float64,
    )
    clash_elements = ["C", "C", "C", "C"]
    clash_bonds = [
        {"atom_i": 0, "atom_j": 1, "order": 1.0, "aromatic": False},
        {"atom_i": 2, "atom_j": 3, "order": 1.0, "aromatic": False},
    ]
    moved = clash_coords.copy()
    moved[[2, 3]] -= np.array([9.2, 0.0, 0.0])
    clash_gate = post_relax.strict_chemistry_gate(
        clash_coords,
        moved,
        ligand_elements=clash_elements,
        ligand_bonds=clash_bonds,
        check_rdkit=False,
    )
    assert clash_gate["ok"] is False
    assert clash_gate["reason"] == "steric_clash_violation"

    # Planarity deviation of a trigonal center.
    planar = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.5, 0.0, 0.0],
            [-0.75, 1.3, 0.0],
            [-0.75, -1.3, 0.0],
        ],
        dtype=np.float64,
    )
    planar_elements = ["C", "C", "C", "C"]
    planar_bonds = [
        {"atom_i": 0, "atom_j": idx, "order": 1.0, "aromatic": False}
        for idx in (1, 2, 3)
    ]
    # Small out-of-plane bend breaks planarity/angles and must be rejected.
    bent = planar.copy()
    bent[1, 2] = 0.4
    planar_gate = post_relax.strict_chemistry_gate(
        planar,
        bent,
        ligand_elements=planar_elements,
        ligand_bonds=planar_bonds,
        check_rdkit=False,
    )
    assert planar_gate["ok"] is False

    # Shape/topology errors fail closed.
    assert post_relax.strict_chemistry_gate(
        coords, coords[:3], ligand_elements=elements, ligand_bonds=bonds
    )["ok"] is False
    with pytest.raises(post_relax.PostRelaxError):
        post_relax.strict_chemistry_gate(
            coords,
            coords,
            ligand_elements=elements,
            ligand_bonds=[{"atom_i": 0, "atom_j": 0}],
        )


def test_strict_gate_rdkit_check_and_topology_normalization_compatibility() -> None:
    coords, elements, bonds = _tetrahedral_topology()
    with_rdkit = post_relax.strict_chemistry_gate(
        coords,
        coords,
        ligand_elements=elements,
        ligand_bonds=bonds,
        check_rdkit=True,
    )
    assert with_rdkit["ok"] is True, with_rdkit
    assert with_rdkit["rdkit_checked"] is True
    # Tuple-form bond order/aromatic compatibility.
    tuple_bonds = [(0, 1, 1.0, False), (0, 2), (0, 3, 1.0, False), (0, 4)]
    tuple_gate = post_relax.strict_chemistry_gate(
        coords,
        coords,
        ligand_elements=elements,
        ligand_bond_pairs=tuple_bonds,
        check_rdkit=False,
    )
    assert tuple_gate["ok"] is True
    # ligand_topology mapping compatibility.
    topology_gate = post_relax.strict_chemistry_gate(
        coords,
        coords,
        ligand_elements=elements,
        ligand_topology={
            "bonds": bonds,
            "formal_charges": [0, 0, 0, 0, 0],
        },
        check_rdkit=False,
    )
    assert topology_gate["ok"] is True
    # No topology is backward compatible (no crash, marked unavailable).
    no_topology = post_relax.strict_chemistry_gate(
        coords, coords, ligand_elements=elements, check_rdkit=True
    )
    assert no_topology["ok"] is True
    assert no_topology["reason"] == "no_topology_provided"
    normalized = post_relax.normalize_ligand_topology(
        len(elements),
        elements,
        ligand_bonds=bonds,
        ligand_formal_charges=[0] * len(elements),
    )
    assert normalized is not None
    assert len(normalized["bonds"]) == 4
    # Bond-like objects (e.g. AllAtomSystem Bond dataclasses) and alias kwargs.
    class _BondObject:
        def __init__(self, atom_i, atom_j):
            self.atom_i = atom_i
            self.atom_j = atom_j
            self.order = 1.0
            self.aromatic = False

    object_gate = post_relax.strict_chemistry_gate(
        coords,
        coords,
        ligand_elements=elements,
        bonds=[_BondObject(0, idx) for idx in range(1, 5)],
        check_rdkit=False,
    )
    assert object_gate["ok"] is True
    with pytest.raises(post_relax.PostRelaxError):
        post_relax.normalize_ligand_topology(
            len(elements),
            elements,
            ligand_bonds=[{"atom_i": 0, "atom_j": 0}],
        )
    with pytest.raises(post_relax.PostRelaxError):
        post_relax.normalize_ligand_topology(
            len(elements),
            elements,
            ligand_bonds=[{"atom_i": 0, "atom_j": 99}],
        )


def test_covalent_restraint_gradient_matches_finite_difference() -> None:
    coords, elements, bonds = _tetrahedral_topology()
    # Break symmetry slightly so all bond/angle derivatives are non-zero.
    coords = coords + np.array(
        [[0.0, 0.0, 0.0], [0.02, 0.0, 0.0], [0.0, -0.01, 0.0], [0.0, 0.0, 0.03], [0.01, 0.01, 0.0]]
    )
    topology = post_relax.normalize_ligand_topology(
        len(elements), elements, ligand_bonds=bonds
    )
    reference = post_relax._build_geometry_reference(
        coords, elements, topology, check_rdkit=False
    )
    candidate = coords + np.array(
        [[0.01, 0.0, 0.0], [-0.01, 0.02, 0.0], [0.0, 0.01, -0.02], [0.02, 0.0, 0.0], [0.0, 0.0, 0.01]]
    )
    energy, gradient = post_relax._covalent_restraint_energy_gradient(
        candidate, reference
    )
    assert math.isfinite(energy)
    eps = 1.0e-6
    for atom in range(candidate.shape[0]):
        for axis in range(3):
            plus = candidate.copy()
            minus = candidate.copy()
            plus[atom, axis] += eps
            minus[atom, axis] -= eps
            e_plus, _ = post_relax._covalent_restraint_energy_gradient(
                plus, reference
            )
            e_minus, _ = post_relax._covalent_restraint_energy_gradient(
                minus, reference
            )
            assert gradient[atom, axis] == pytest.approx(
                (e_plus - e_minus) / (2.0 * eps), abs=1e-5
            )


def test_post_relax_chemistry_gate_accepts_preserved_and_rolls_back_distortion() -> None:
    # Two bonded carbons; score gradient tries to move the molecule rigidly
    # (translation), which must be accepted without changing bond length.
    coordinates = np.array([[0.0, 0.0, 0.0], [1.5, 0.0, 0.0]])
    elements = ["C", "C"]
    bonds = [{"atom_i": 0, "atom_j": 1, "order": 1.0, "aromatic": False}]
    target = np.array([[0.05, 0.02, 0.0], [1.55, 0.02, 0.0]])

    def harmonic(coords):
        delta = coords - target
        return 0.5 * float(np.sum(delta * delta)), delta

    def valid_true(coords):
        return {"valid": True, "complete": True}

    items = [
        {
            "rank": 1,
            "coordinates": coordinates.tolist(),
            "validity": {"valid": True, "complete": True},
            "score": -2.0,
            "score_terms": {"total_score": -2.0},
        }
    ]
    before = copy.deepcopy(items)
    result = post_relax.run_post_relax_top_k(
        items,
        ligand_atom_count=2,
        ligand_elements=elements,
        ligand_charges=[0.0, 0.0],
        validity_evaluator=valid_true,
        scorer_and_grad=harmonic,
        gb_weight=0.0,
        iterations_budget=4,
        max_displacement_angstrom=0.5,
        initial_step_size=0.02,
        ligand_bonds=bonds,
    )
    assert result["chemistry_gate_enabled"] is True
    assert result["accepted_count"] == 1
    assert result["rejected_count"] == 0
    pose = result["poses"][0]
    assert pose["accepted"] is True
    assert pose["reject_reason"] is None
    assert pose["energy_after"] <= pose["energy_before"]
    assert items[0]["score"] == before[0]["score"]
    assert items[0]["score_terms"] == before[0]["score_terms"]
    final_bond = float(
        np.linalg.norm(
            np.asarray(items[0]["coordinates"][0], dtype=np.float64)
            - np.asarray(items[0]["coordinates"][1], dtype=np.float64)
        )
    )
    assert final_bond == pytest.approx(1.5, abs=0.02)

    # Distorting/huge force must never yield a pose outside the strict gate:
    # either a tiny geometry-preserving step is accepted, or it rolls back
    # atomically with coordinates/validity/score unchanged.
    items2 = [copy.deepcopy(before[0])]
    before2 = copy.deepcopy(items2)

    def bond_stretch_gradient(coords):
        # Try to push atom 0 left and atom 1 right (bond stretch).
        energy = -((coords[1, 0] - coords[0, 0]) * 1000.0)
        gradient = np.array([[1000.0, 0.0, 0.0], [-1000.0, 0.0, 0.0]])
        return energy, gradient

    stretch = post_relax.run_post_relax_top_k(
        items2,
        ligand_atom_count=2,
        ligand_elements=elements,
        ligand_charges=[0.0, 0.0],
        validity_evaluator=valid_true,
        scorer_and_grad=bond_stretch_gradient,
        gb_weight=0.0,
        iterations_budget=1,
        max_displacement_angstrom=0.5,
        initial_step_size=0.05,
        ligand_bonds=bonds,
        bond_length_tolerance_angstrom=0.001,
        chemistry_gate_enabled=True,
    )
    pose2 = stretch["poses"][0]
    stretch_bond = float(
        np.linalg.norm(
            np.asarray(items2[0]["coordinates"][0], dtype=np.float64)
            - np.asarray(items2[0]["coordinates"][1], dtype=np.float64)
        )
    )
    assert stretch_bond == pytest.approx(1.5, abs=0.02)
    if not pose2["accepted"]:
        assert items2 == before2
        assert pose2["reject_reason"] is not None

    # Validity regression also rolls back atomically with topology enabled.
    items3 = [copy.deepcopy(before[0])]
    rejected = post_relax.run_post_relax_top_k(
        items3,
        ligand_atom_count=2,
        ligand_elements=elements,
        ligand_charges=[0.0, 0.0],
        validity_evaluator=lambda coords: {
            "valid": False,
            "complete": True,
        },
        scorer_and_grad=harmonic,
        gb_weight=0.0,
        iterations_budget=2,
        max_displacement_angstrom=0.5,
        initial_step_size=0.02,
        ligand_bonds=bonds,
    )
    assert rejected["accepted_count"] == 0
    assert items3 == before


def test_post_relax_gate_zero_torch_and_without_topology_backward_compatible() -> None:
    probe = textwrap.dedent(
        """
        import sys, numpy as np
        sys.modules["torch"] = None
        from betelgeuze_engine_v2.docking import post_relax as pr
        coords = np.array([[0.0,0.0,0.0],[1.5,0.0,0.0]])
        bonds = [{"atom_i":0,"atom_j":1,"order":1.0,"aromatic":False}]
        gate = pr.strict_chemistry_gate(
            coords, coords + np.array([0.01,0.0,0.0]),
            ligand_elements=["C","C"], ligand_bonds=bonds,
            ligand_formal_charges=[0,0], check_rdkit=True,
        )
        assert gate["ok"] is True, gate
        assert sys.modules.get("torch") is None
        print("ok")
        """
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "ok"

    # Legacy call without topology remains valid (gate disabled, old path).
    coordinates = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    target = np.array([[0.0, 0.0, 0.0], [1.15, 0.05, 0.0]])

    def harmonic(coords):
        delta = coords - target
        return 0.5 * float(np.sum(delta * delta)), delta

    items = [
        {
            "coordinates": coordinates.tolist(),
            "validity": {"valid": True, "complete": True},
            "score": -1.0,
        }
    ]
    legacy = post_relax.run_post_relax_top_k(
        items,
        ligand_atom_count=2,
        ligand_elements=["C", "C"],
        ligand_charges=[0.0, 0.0],
        validity_evaluator=lambda coords: {"valid": True, "complete": True},
        scorer_and_grad=harmonic,
        gb_weight=0.0,
        iterations_budget=2,
        max_displacement_angstrom=0.5,
        initial_step_size=0.02,
    )
    assert legacy["chemistry_gate_enabled"] is False
    assert legacy["accepted_count"] == 1
    assert legacy["poses"][0]["chemistry_gate_enabled"] is False
    assert items[0]["score"] == -1.0
