"""Stage 8 ligand bond-order perception and over-protonation regression tests."""

from __future__ import annotations

import builtins
from pathlib import Path

import pytest
import torch

from betelgeuze_app.docking_prep import perceive_ligand_bond_orders as prep_perceive
from betelgeuze_app.docking_protonation import (
    add_ligand_hydrogens,
    perceive_ligand_bond_orders,
    protonate_docking_systems,
)
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR_FIXTURE = FIXTURES / "asg_heavy.pdb"
ETHANOL_FIXTURE = FIXTURES / "ethanol_explicit.sdf"
BENCHMARK_DIR = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity"
)


def _sdf(atoms, bonds):
    lines = ["mol", "  test", "", f"{len(atoms):3d}{len(bonds):3d}  0  0  0  0  0  0  0  0999 V2000"]
    for x, y, z, element in atoms:
        lines.append(f"{x:10.4f}{y:10.4f}{z:10.4f} {element:<3} 0  0  0  0  0  0  0  0  0  0  0  0")
    for first, second, order in bonds:
        lines.append(f"{first + 1:3d}{second + 1:3d}{order:3d}  0")
    return "\n".join(lines + ["M  END", "$$$$", ""])


def _parse_conect_line(line):
    body = line[6:].rstrip("\r\n")
    values = []
    for position in range(0, len(body), 5):
        chunk = body[position : position + 5].strip()
        if chunk:
            try:
                values.append(int(chunk))
            except ValueError:
                return [int(value) for value in body.split()]
    return values or [int(value) for value in body.split()]


def _load_ligand(path, ligand_name):
    """Load the first copy of a benchmark HETATM ligand with fixed-width CONECT."""

    lines = path.read_text(encoding="utf-8").splitlines()
    ligand_lines, conect_lines, serials = [], [], set()
    residue_key = None
    for line in lines:
        if line[:6].strip() != "HETATM" or line[16] != " ":
            continue
        if line[17:20].strip() != ligand_name:
            continue
        key = (line[21:22], line[22:26], line[26:27], line[17:20])
        if residue_key is None:
            residue_key = key
        if key != residue_key:
            continue
        ligand_lines.append(line)
        serials.add(int(line[6:11]))
    for line in lines:
        if line[:6].strip() != "CONECT":
            continue
        values = _parse_conect_line(line)
        if not values or values[0] not in serials:
            continue
        targets = [value for value in values[1:] if value in serials]
        if targets:
            conect_lines.append(
                "CONECT " + " ".join(f"{value:>5}" for value in [values[0], *targets])
            )
    return parse_pdb(
        "\n".join(ligand_lines + conect_lines + ["END"]) + "\n",
        source_id=f"{path.stem}_{ligand_name}",
    )


def _synthetic_benzaldehyde():
    # Trigonal heavy-atom geometry: aromatic ring + aldehyde C=O (1.23 A).
    radius = 1.4
    height = radius * (3.0 ** 0.5) * 0.5
    atoms = [
        (radius, 0.0, 0.0, "C"),
        (radius / 2.0, height, 0.0, "C"),
        (-radius / 2.0, height, 0.0, "C"),
        (-radius, 0.0, 0.0, "C"),
        (-radius / 2.0, -height, 0.0, "C"),
        (radius / 2.0, -height, 0.0, "C"),
        (radius + 1.47, 0.0, 0.2, "C"),
        (radius + 1.47 + 1.23 * 0.5, 1.23 * (3.0 ** 0.5) * 0.5, 0.3, "O"),
    ]
    bonds = [(i, (i + 1) % 6, 1) for i in range(6)] + [(0, 6, 1), (6, 7, 1)]
    return parse_sdf_v2000(_sdf(atoms, bonds), source_id="synthetic_benzaldehyde")


def _assert_heavy_preserved(original, protonated, info):
    count = info["orig_atom_count"]
    assert count == original.atom_count
    assert [atom.index for atom in protonated.atoms[:count]] == list(range(count))
    assert [
        (atom.name, atom.element, atom.atomic_number, atom.residue_index)
        for atom in protonated.atoms[:count]
    ] == [
        (atom.name, atom.element, atom.atomic_number, atom.residue_index)
        for atom in original.atoms
    ]
    assert torch.equal(protonated.coordinates[0, :count], original.coordinates[0])
    assert all(atom.element == "H" for atom in protonated.atoms[count:])
    assert all(
        bond.atom_i < count <= bond.atom_j and bond.order == 1.0
        for bond in protonated.bonds[len(original.bonds) :]
    )


def _multiple_bonded_hetero_atoms(system):
    result = set()
    for bond in system.bonds:
        if bond.order >= 1.9:
            for index in (bond.atom_i, bond.atom_j):
                if system.atoms[index].element in {"O", "N"}:
                    result.add(index)
    return result


def _assert_no_h_on_multiple_bonded_hetero(protonated, info, original_count):
    parents = {
        bond.atom_i if bond.atom_j >= original_count else bond.atom_j
        for bond in protonated.bonds
        if bond.atom_i >= original_count or bond.atom_j >= original_count
    }
    forbidden = _multiple_bonded_hetero_atoms(protonated)
    assert not (parents & forbidden)


def test_synthetic_benzaldehyde_perception_and_carbonyl_no_hydrogen():
    ligand = _synthetic_benzaldehyde()
    original_atoms, original_bonds = ligand.atoms, ligand.bonds
    original_coords = ligand.coordinates.clone()
    perceived, pinfo = perceive_ligand_bond_orders(ligand)
    assert ligand.atoms == original_atoms and ligand.bonds == original_bonds
    assert torch.equal(ligand.coordinates, original_coords)
    assert pinfo["bond_order_method"] == "geometry_heuristic"
    assert pinfo["fallback_reason"]
    assert torch.equal(perceived.coordinates, original_coords)
    assert [atom.index for atom in perceived.atoms] == list(range(ligand.atom_count))
    assert any(atom.aromatic for atom in perceived.atoms)
    assert any(bond.order == 1.5 and bond.aromatic for bond in perceived.bonds)
    carbonyl = [
        bond for bond in perceived.bonds
        if {perceived.atoms[bond.atom_i].element, perceived.atoms[bond.atom_j].element}
        == {"C", "O"}
    ]
    assert len(carbonyl) == 1 and carbonyl[0].order == 2.0
    assert prep_perceive is perceive_ligand_bond_orders
    protonated, info = add_ligand_hydrogens(ligand)
    assert info["ligand_added_h"] == 6 and info["ligand_donors"] == 0
    assert info["bond_order_method"] == info["ligand_bond_order_method"] == "geometry_heuristic"
    assert info["bond_order_rdkit_sanitized"] is True
    _assert_heavy_preserved(ligand, protonated, info)
    _assert_no_h_on_multiple_bonded_hetero(protonated, info, ligand.atom_count)


def test_existing_explicit_h_ligand_is_preserved_unchanged():
    ligand = parse_sdf_v2000(ETHANOL_FIXTURE.read_text(encoding="utf-8"), source_id="ethanol")
    original_atoms, original_bonds = ligand.atoms, ligand.bonds
    original_coords = ligand.coordinates.clone()
    perceived, pinfo = perceive_ligand_bond_orders(ligand)
    assert pinfo["bond_order_method"] == "preserved_input"
    assert pinfo["rdkit_used"] is False
    assert perceived.atoms == original_atoms and perceived.bonds == original_bonds
    assert torch.equal(perceived.coordinates, original_coords)
    protonated, info = add_ligand_hydrogens(ligand)
    assert info["method_id"] == "existing_explicit_h_preserved"
    assert info["ligand_added_h"] == 0
    assert info["bond_order_method"] == "preserved_input"
    assert protonated.atoms == original_atoms and protonated.bonds == original_bonds
    assert torch.equal(protonated.coordinates, original_coords)


def test_geometry_fallback_when_rdDetermineBonds_import_fails(monkeypatch):
    ligand = _synthetic_benzaldehyde()
    real_import = builtins.__import__

    def blocked_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "rdkit.Chem" and fromlist and "rdDetermineBonds" in fromlist:
            raise ImportError("rdDetermineBonds import blocked by test")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", blocked_import)
    perceived, pinfo = perceive_ligand_bond_orders(ligand)
    assert pinfo["bond_order_method"] == "geometry_heuristic"
    assert pinfo["rdkit_used"] is False
    assert "determine" in pinfo["fallback_reason"].lower()
    assert any(bond.order == 2.0 for bond in perceived.bonds)
    protonated, info = add_ligand_hydrogens(ligand)
    assert info["bond_order_method"] == "geometry_heuristic"
    assert info["ligand_added_h"] == 6
    assert info["fallback_reason"]
    _assert_heavy_preserved(ligand, protonated, info)
    _assert_no_h_on_multiple_bonded_hetero(protonated, info, ligand.atom_count)


def test_real_1gpk_hup_reduces_overprotonation_and_carbonyl():
    path = BENCHMARK_DIR / "1gpk" / "1gpk_complex.pdb"
    if not path.exists():
        pytest.skip("1gpk public benchmark structure missing")
    ligand = _load_ligand(path, "HUP")
    assert ligand.atom_count == 18
    original_coords = ligand.coordinates.clone()
    protonated, info = add_ligand_hydrogens(ligand)
    assert 16 <= info["ligand_added_h"] <= 20
    assert info["bond_order_method"] in {"geometry_heuristic", "rdkit_determine_bond_orders"}
    assert info["ligand_bond_order_method"] == info["bond_order_method"]
    if info["bond_order_method"] == "geometry_heuristic":
        assert info["fallback_reason"]
    assert info["chemically_validated"] is False and info["claim_safe"] is False
    assert info["orig_atom_count"] == 18 and info["ligand_total_atoms"] == protonated.atom_count
    assert torch.equal(protonated.coordinates[0, :18], original_coords[0])
    _assert_heavy_preserved(ligand, protonated, info)
    _assert_no_h_on_multiple_bonded_hetero(protonated, info, ligand.atom_count)
    assert any(bond.order >= 1.5 for bond in protonated.bonds[: len(ligand.bonds)])


@pytest.mark.parametrize(
    "case_id,ligand_name,expected_h",
    [("3g0w", "LGB", 13), ("3n86", "RJP", 17), ("3bgz", "VX3", 15)],
)
def test_real_benchmark_ligand_bond_orders_and_counts(case_id, ligand_name, expected_h):
    path = BENCHMARK_DIR / case_id / f"{case_id}_complex.pdb"
    if not path.exists():
        pytest.skip(f"{case_id} public benchmark structure missing")
    ligand = _load_ligand(path, ligand_name)
    original_coords = ligand.coordinates.clone()
    perceived, pinfo = perceive_ligand_bond_orders(ligand)
    assert pinfo["bond_order_method"] in {"geometry_heuristic", "rdkit_determine_bond_orders"}
    if pinfo["bond_order_method"] == "geometry_heuristic":
        assert pinfo["fallback_reason"]
    assert torch.equal(perceived.coordinates, original_coords)
    assert [atom.index for atom in perceived.atoms] == list(range(ligand.atom_count))
    assert any(atom.aromatic for atom in perceived.atoms)
    assert any(bond.aromatic or bond.order >= 1.5 for bond in perceived.bonds)
    protonated, info = add_ligand_hydrogens(ligand)
    assert info["ligand_added_h"] == expected_h
    assert info["bond_order_method"] == pinfo["bond_order_method"]
    assert info["ligand_bond_order_method"] == info["bond_order_method"]
    _assert_heavy_preserved(ligand, protonated, info)
    _assert_no_h_on_multiple_bonded_hetero(protonated, info, ligand.atom_count)


def test_protonate_docking_systems_propagates_bond_order_method():
    if not RECEPTOR_FIXTURE.exists():
        pytest.skip("receptor fixture missing")
    receptor = parse_pdb(RECEPTOR_FIXTURE.read_text(encoding="utf-8"), source_id="asg_heavy")
    _, _, composed = protonate_docking_systems(receptor, _synthetic_benzaldehyde())
    method = composed["ligand_protonation"]["bond_order_method"]
    assert method == "geometry_heuristic"
    assert composed["bond_order_method"] == method
    assert composed["ligand_bond_order_method"] == method
    assert composed["chemically_validated"] is False and composed["claim_safe"] is False
