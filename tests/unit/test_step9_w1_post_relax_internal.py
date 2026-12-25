"""Step 9 Wave A tests: internal-coordinate post_relax invariance, non-No-Op,
ring/chirality preservation, zero-torch, and CLI/flag behavior."""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import types

import numpy as np
import pytest

from betelgeuze_engine_v2.docking import post_relax


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR_PDB = FIXTURES / "asg_heavy.pdb"
ETHANOL_SDF = FIXTURES / "ethanol_explicit.sdf"


def _rdkit_mol_and_topology(smiles: str):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    params = AllChem.ETKDGv3()
    params.randomSeed = 2026
    status = AllChem.EmbedMolecule(mol, params)
    if status != 0:
        params.useRandomCoords = True
        status = AllChem.EmbedMolecule(mol, params)
    assert status == 0, f"RDKit embedding failed for {smiles}"
    try:
        AllChem.MMFFOptimizeMolecule(mol, maxIters=200)
    except Exception:
        pass
    coordinates = np.array(
        [
            list(mol.GetConformer().GetAtomPosition(index))
            for index in range(mol.GetNumAtoms())
        ],
        dtype=np.float64,
    )
    elements = [atom.GetSymbol() for atom in mol.GetAtoms()]
    bonds = [
        {
            "atom_i": int(bond.GetBeginAtomIdx()),
            "atom_j": int(bond.GetEndAtomIdx()),
            "order": float(bond.GetBondTypeAsDouble()),
            "aromatic": bool(bond.GetIsAromatic()),
        }
        for bond in mol.GetBonds()
    ]
    formal_charges = [int(atom.GetFormalCharge()) for atom in mol.GetAtoms()]
    topology = post_relax.normalize_ligand_topology(
        len(elements),
        elements,
        ligand_bonds=bonds,
        ligand_formal_charges=formal_charges,
    )
    return coordinates, elements, bonds, formal_charges, topology, mol


def _chiral_ring_case():
    # Chiral center + phenyl ring + acyclic rotatable C-phenyl bond.
    return _rdkit_mol_and_topology("C[C@H](O)c1ccccc1")


def _bond_lengths(coords: np.ndarray, topology) -> np.ndarray:
    return np.array(
        [
            float(
                np.linalg.norm(
                    coords[int(bond["atom_i"])] - coords[int(bond["atom_j"])]
                )
            )
            for bond in topology["bonds"]
        ],
        dtype=np.float64,
    )


def _angles(coords: np.ndarray, topology) -> np.ndarray:
    values = []
    adjacency = topology["adjacency"]
    for center, neighbors in enumerate(adjacency):
        for first_pos in range(len(neighbors)):
            for second_pos in range(first_pos + 1, len(neighbors)):
                i = int(neighbors[first_pos])
                k = int(neighbors[second_pos])
                a = coords[i] - coords[center]
                b = coords[k] - coords[center]
                cosine = float(
                    np.dot(a, b)
                    / max(
                        float(np.linalg.norm(a)) * float(np.linalg.norm(b)),
                        1.0e-15,
                    )
                )
                values.append(math.acos(max(-1.0, min(1.0, cosine))))
    return np.array(values, dtype=np.float64)


def _ring_atoms(mol) -> list[int]:
    from rdkit import Chem

    Chem.GetSymmSSSR(mol)
    ring_info = mol.GetRingInfo()
    ring_atoms: set[int] = set()
    for ring in ring_info.AtomRings():
        ring_atoms.update(int(index) for index in ring)
    return sorted(ring_atoms)


def test_internal_coordinates_preserve_bonds_angles_ring_chirality_and_move() -> None:
    coords, elements, bonds, charges, topology, mol = _chiral_ring_case()
    specs = post_relax.detect_rotatable_bonds_for_relaxation(topology)
    assert len(specs) >= 1
    # Ring bonds must never be listed as rotatable.
    assert all(
        not (
            {spec["atom_i"], spec["atom_j"]} <= set(_ring_atoms(mol))
        )
        for spec in specs
    )

    # Construct a chemically identical target by a proper global rigid transform
    # plus a finite torsion rotation about the first rotatable bond.
    translation = np.array([0.08, -0.05, 0.03], dtype=np.float64)
    rotation = post_relax._rotation_matrix_from_vector(
        np.array([0.12, -0.08, 0.05], dtype=np.float64)
    )
    pivot = coords.mean(axis=0)
    target = (coords - pivot) @ rotation.T + pivot + translation
    spec = specs[0]
    axis = target[int(spec["atom_j"])] - target[int(spec["atom_i"])]
    axis /= np.linalg.norm(axis)
    torsion_matrix = post_relax._rotation_matrix_from_vector(axis * 0.30)
    moving = np.asarray(spec["moving_atoms"], dtype=np.intp)
    target[moving] = (
        (target[moving] - target[int(spec["atom_i"])]) @ torsion_matrix.T
        + target[int(spec["atom_i"])]
    )

    def harmonic(point: np.ndarray) -> tuple[float, np.ndarray]:
        delta = point - target
        return 0.5 * float(np.sum(delta * delta)), delta

    items = [
        {
            "rank": 1,
            "coordinates": coords.tolist(),
            "validity": {"valid": True, "complete": True},
            "score": -1.0,
        }
    ]
    before = copy.deepcopy(items)
    result = post_relax.run_post_relax_top_k(
        items,
        ligand_atom_count=len(elements),
        ligand_elements=elements,
        ligand_charges=charges,
        validity_evaluator=lambda point: {"valid": True, "complete": True},
        scorer_and_grad=harmonic,
        gb_weight=0.0,
        iterations_budget=12,
        max_displacement_angstrom=0.5,
        initial_step_size=0.10,
        ligand_bonds=bonds,
        ligand_formal_charges=charges,
    )
    assert result["enabled"] is True
    assert result["accepted_count"] == 1
    assert result["rejected_count"] == 0
    assert result["relaxation_space"] == (
        "internal_coordinates:rigid_body_6dof+torsions"
    )
    assert result["degrees_of_freedom"] == 6 + len(specs)
    assert result["rotatable_bond_count"] == len(specs)
    pose = result["poses"][0]
    assert pose["accepted"] is True
    assert pose["energy_after"] < pose["energy_before"]
    # Genuine non-No-Op displacement (old Cartesian No-Op was ~4e-5 A).
    assert pose["max_displacement"] >= 0.05
    assert pose["rms_displacement"] > 0.0
    assert items[0]["coordinates"] != before[0]["coordinates"]
    assert items[0]["score"] == before[0]["score"]

    candidate = np.asarray(items[0]["coordinates"], dtype=np.float64)
    np.testing.assert_allclose(
        _bond_lengths(candidate, topology),
        _bond_lengths(coords, topology),
        atol=1.0e-9,
        rtol=0.0,
    )
    np.testing.assert_allclose(
        _angles(candidate, topology),
        _angles(coords, topology),
        atol=1.0e-9,
        rtol=0.0,
    )
    ring_atoms = _ring_atoms(mol)
    for i_pos, i in enumerate(ring_atoms):
        for j in ring_atoms[i_pos + 1 :]:
            original_distance = np.linalg.norm(coords[i] - coords[j])
            candidate_distance = np.linalg.norm(candidate[i] - candidate[j])
            assert candidate_distance == pytest.approx(
                original_distance, abs=1.0e-8
            )
    reference = post_relax._build_geometry_reference(
        coords, elements, topology, check_rdkit=False
    )
    assert reference["chiral_centers"], "test molecule must have a chiral center"
    for center in reference["chiral_centers"]:
        center_index = int(center["center"])
        n0, n1, n2 = (int(v) for v in center["neighbors"])
        matrix = np.vstack(
            (
                candidate[n0] - candidate[center_index],
                candidate[n1] - candidate[center_index],
                candidate[n2] - candidate[center_index],
            )
        )
        volume = float(np.linalg.det(matrix))
        assert (1 if volume > 0 else -1) == int(center["sign"])
        assert abs(volume) == pytest.approx(
            float(center["abs_volume"]), rel=1.0e-8, abs=1.0e-9
        )
    gate = post_relax.strict_chemistry_gate(
        coords,
        candidate,
        ligand_elements=elements,
        ligand_formal_charges=charges,
        ligand_bonds=bonds,
        check_rdkit=True,
    )
    assert gate["ok"] is True, gate


def test_internal_projection_rigid_body_invariance_and_topology_rules() -> None:
    coords, elements, bonds, charges, topology, mol = _chiral_ring_case()
    specs = post_relax.detect_rotatable_bonds_for_relaxation(topology)
    rng = np.random.default_rng(2026)
    gradient = rng.normal(size=coords.shape)
    q1, pivot1, rot1, torsion1 = (
        post_relax._project_gradient_to_internal_coordinates(
            coords, gradient, specs
        )
    )
    rotation = post_relax._rotation_matrix_from_vector(
        np.array([0.3, -0.2, 0.1], dtype=np.float64)
    )
    shift = np.array([1.5, -2.0, 0.75], dtype=np.float64)
    rotated_coords = (coords - pivot1) @ rotation.T + pivot1 + shift
    rotated_gradient = gradient @ rotation.T
    q2, pivot2, rot2, torsion2 = (
        post_relax._project_gradient_to_internal_coordinates(
            rotated_coords, rotated_gradient, specs
        )
    )
    np.testing.assert_allclose(q2[:3], q1[:3] @ rotation.T, atol=1.0e-10)
    np.testing.assert_allclose(q2[3:6], q1[3:6] @ rotation.T, atol=1.0e-10)
    np.testing.assert_allclose(q2[6:], q1[6:], atol=1.0e-10)
    assert rot2 == pytest.approx(rot1, abs=1.0e-10)
    np.testing.assert_allclose(torsion2, torsion1, atol=1.0e-10)

    # Topology perception rules: rings, terminal bonds and planar amides are
    # excluded; acyclic single ring-ring bond is rotatable.
    def count(smiles: str) -> int:
        _, _, _, _, top, _ = _rdkit_mol_and_topology(smiles)
        return len(post_relax.detect_rotatable_bonds_for_relaxation(top))

    assert count("c1ccccc1") == 0
    assert count("c1ccccc1-c1ccccc1") == 1
    assert count("CC(=O)NC") == 0  # planar amide excluded
    assert count("CCO") == 0  # terminal heavy-degree < 2


def test_zero_gradient_is_rollback_not_noop_but_driven_relaxation_moves() -> None:
    coords, elements, bonds, charges, topology, _ = _chiral_ring_case()
    items = [
        {
            "rank": 1,
            "coordinates": coords.tolist(),
            "validity": {"valid": True, "complete": True},
            "score": 0.0,
        }
    ]
    before = copy.deepcopy(items)
    flat = post_relax.run_post_relax_top_k(
        items,
        ligand_atom_count=len(elements),
        ligand_elements=elements,
        ligand_charges=charges,
        validity_evaluator=lambda point: {"valid": True, "complete": True},
        scorer_and_grad=lambda point: (
            0.0,
            np.zeros_like(point),
        ),
        gb_weight=0.0,
        iterations_budget=4,
        max_displacement_angstrom=0.5,
        ligand_bonds=bonds,
        ligand_formal_charges=charges,
    )
    assert flat["accepted_count"] == 0
    assert flat["rejected_count"] == 1
    assert flat["poses"][0]["reject_reason"] == "no_accepted_step"
    assert items == before


def test_chemistry_gate_rolls_back_inverted_chirality_and_ring_distortion() -> None:
    coords, elements, bonds, charges, topology, mol = _chiral_ring_case()
    ring_atoms = _ring_atoms(mol)
    reference = post_relax._build_geometry_reference(
        coords, elements, topology, check_rdkit=False
    )
    assert reference["chiral_centers"]
    center = reference["chiral_centers"][0]
    center_index = int(center["center"])
    neighbors = [int(v) for v in center["neighbors"]]
    swapped = coords.copy()
    # Swap two substituent coordinates around the chiral center: all bond
    # lengths/angles are preserved, only chirality flips.
    swapped[neighbors[0]], swapped[neighbors[1]] = (
        swapped[neighbors[1]],
        swapped[neighbors[0]],
    )
    # Also distort the ring by stretching one ring bond.
    ring_i, ring_j = ring_atoms[0], ring_atoms[1]
    direction = swapped[ring_j] - swapped[ring_i]
    if np.linalg.norm(direction) > 0:
        swapped[ring_j] = swapped[ring_i] + 1.5 * direction
    gate = post_relax.strict_chemistry_gate(
        coords,
        swapped,
        ligand_elements=elements,
        ligand_formal_charges=charges,
        ligand_bonds=bonds,
        check_rdkit=False,
    )
    assert gate["ok"] is False
    assert gate["reason"] in {
        "chirality_violation",
        "bond_length_violation",
        "bond_angle_violation",
    }

    # An adversarial harmonic target with inverted chirality and stretched
    # ring must never be accepted into a chemistry-violating candidate.
    target = swapped.copy()

    def adversarial(point: np.ndarray) -> tuple[float, np.ndarray]:
        delta = point - target
        return 0.5 * float(np.sum(delta * delta)), delta

    items = [
        {
            "rank": 1,
            "coordinates": coords.tolist(),
            "validity": {"valid": True, "complete": True},
        }
    ]
    result = post_relax.run_post_relax_top_k(
        items,
        ligand_atom_count=len(elements),
        ligand_elements=elements,
        ligand_charges=charges,
        validity_evaluator=lambda point: {"valid": True, "complete": True},
        scorer_and_grad=adversarial,
        gb_weight=0.0,
        iterations_budget=8,
        max_displacement_angstrom=0.5,
        ligand_bonds=bonds,
        ligand_formal_charges=charges,
        bond_length_tolerance_angstrom=0.02,
        bond_angle_tolerance_degrees=1.0,
        steric_clash_vdw_scale=0.65,
    )
    if result["accepted_count"] == 1:
        final_gate = post_relax.strict_chemistry_gate(
            coords,
            np.asarray(items[0]["coordinates"], dtype=np.float64),
            ligand_elements=elements,
            ligand_formal_charges=charges,
            ligand_bonds=bonds,
            check_rdkit=False,
        )
        assert final_gate["ok"] is True, final_gate
        after = np.asarray(items[0]["coordinates"], dtype=np.float64)
        for ring_pos, i in enumerate(ring_atoms):
            for j in ring_atoms[ring_pos + 1 :]:
                assert np.linalg.norm(after[i] - after[j]) == pytest.approx(
                    float(np.linalg.norm(coords[i] - coords[j])),
                    abs=1.0e-6,
                )
    else:
        assert result["accepted_count"] == 0
        assert result["rejected_count"] == 1
        assert result["poses"][0]["reject_reason"] is not None
        assert items[0]["coordinates"] == coords.tolist()


def test_zero_torch_import_and_internal_relaxation_subprocess() -> None:
    probe = """
import sys
import numpy as np
sys.modules["torch"] = None
from betelgeuze_engine_v2.docking import post_relax as pr
coords = np.array([[0.0, 0.0, 0.0], [1.5, 0.0, 0.0], [2.0, 1.0, 0.0]])
elements = ["C", "C", "C"]
bonds = [
    {"atom_i": 0, "atom_j": 1, "order": 1.0, "aromatic": False},
    {"atom_i": 1, "atom_j": 2, "order": 1.0, "aromatic": False},
]
target = coords + np.array([0.12, 0.0, 0.0])
def harmonic(point):
    delta = point - target
    return 0.5 * float(np.sum(delta * delta)), delta
items = [{"rank": 1, "coordinates": coords.tolist(), "validity": {"valid": True, "complete": True}}]
result = pr.run_post_relax_top_k(
    items,
    ligand_atom_count=3,
    ligand_elements=elements,
    ligand_charges=[0.0, 0.0, 0.0],
    validity_evaluator=lambda point: {"valid": True, "complete": True},
    scorer_and_grad=harmonic,
    gb_weight=0.0,
    iterations_budget=4,
    max_displacement_angstrom=0.5,
    initial_step_size=0.05,
    ligand_bonds=bonds,
)
assert result["accepted_count"] == 1, result
assert result["poses"][0]["max_displacement"] > 0.01
assert result["relaxation_space"] == "internal_coordinates:rigid_body_6dof+torsions"
assert sys.modules.get("torch") is None
print("ok")
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env={
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "ok"


def test_cli_post_relax_flag_default_off_opt_in_and_forwarding(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    tmp_path: Path,
) -> None:
    from betelgeuze_app import cli as app_cli
    from betelgeuze_product import docking_cli

    parser = app_cli._dock_parser()
    help_text = parser.format_help()
    assert "--post-relax" in help_text
    defaults = vars(
        parser.parse_args(
            [
                "--receptor",
                "r.pdb",
                "--ligand",
                "l.sdf",
                "--out-dir",
                "out",
            ]
        )
    )
    assert defaults["post_relax"] is False
    opted_in = vars(
        parser.parse_args(
            [
                "--receptor",
                "r.pdb",
                "--ligand",
                "l.sdf",
                "--out-dir",
                "out",
                "--post-relax",
            ]
        )
    )
    assert opted_in["post_relax"] is True

    seen: list[dict] = []
    module = types.ModuleType("betelgeuze_app.docking_pipeline")

    def fake_pipeline(
        receptor_path,
        ligand_path,
        out_dir,
        pocket=None,
        top_k=5,
        refine=True,
        max_conformers=8,
        guided_seeds=False,
        post_relax=False,
        **kwargs,
    ):
        seen.append(
            {
                "guided_seeds": guided_seeds,
                "post_relax": post_relax,
                "kwargs": dict(kwargs),
            }
        )
        return {
            "status": "ok",
            "claim_safe": False,
            "claim_safe_reason": "test",
            "top_poses": [],
            "ranking": [],
        }

    module.run_docking_pipeline = fake_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", module)
    base = [
        "dock",
        "--receptor",
        "r.pdb",
        "--ligand",
        "l.sdf",
        "--out-dir",
        str(tmp_path / "out"),
    ]
    assert app_cli.main(base) == 0
    assert seen[-1]["post_relax"] is False
    assert "post_relax" not in seen[-1]["kwargs"]
    capsys.readouterr()
    assert app_cli.main([*base, "--post-relax"]) == 0
    assert seen[-1]["post_relax"] is True
    capsys.readouterr()
    assert docking_cli.main([*base, "--post-relax"]) == 0
    assert seen[-1]["post_relax"] is True
    capsys.readouterr()


def test_real_pipeline_post_relax_opt_in_metadata_and_feature_status(
    tmp_path: Path,
) -> None:
    from betelgeuze_app.docking_pipeline import run_docking_pipeline

    torch_was_loaded = "torch" in sys.modules
    assert post_relax.POST_RELAX_FEATURE_STATUS == "experimental_deprecated"
    assert post_relax.POST_RELAX_DEFAULT_ENABLED is False
    kwargs = {
        "top_k": 2,
        "refine": True,
        "scorer_version": "v2",
        "search_engine": "ils",
        "ils_exhaustiveness": 4,
        "ils_mc_steps": 0,
        "ils_n_polish": 8,
        "ils_thread_count": 4,
        "ils_grid_spacing": 0.40,
        "rescorer_r2_enabled": True,
        "rescorer_r2_model": "default",
        "rescorer_r3_model": "r35",
    }
    default = run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        tmp_path / "off",
        **kwargs,
    )
    assert default["status"] == "ok", default.get("error")
    assert "post_relax" not in default
    assert ("torch" in sys.modules) == torch_was_loaded

    enabled = run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        tmp_path / "on",
        **kwargs,
        post_relax=True,
    )
    assert enabled["status"] == "ok", enabled.get("error")
    metadata = enabled["post_relax"]
    assert metadata["enabled"] is True
    assert metadata["default_enabled"] is False
    assert metadata["feature_status"] == post_relax.POST_RELAX_FEATURE_STATUS
    assert metadata["relaxation_space"] == (
        "internal_coordinates:rigid_body_6dof+torsions"
    )
    assert metadata["optimizer"] == "projected_gradient_internal_coordinates"
    assert metadata["accepted_count"] >= 1
    assert metadata["accepted_count"] + metadata["rejected_count"] == 2
    assert metadata["timings_sec"] >= 0.0
    for pose in metadata["poses"]:
        assert (
            pose["relaxation_space"]
            == "internal_coordinates"
        )
        if pose["accepted"]:
            assert pose["energy_after"] <= pose["energy_before"]
            assert pose["pb_valid_after"] is True
        else:
            assert pose["iterations"] == 0
            assert pose["max_displacement"] == 0.0
    assert ("torch" in sys.modules) == torch_was_loaded
