"""Stage 7 explicit-H protonation and polar partial-charge tests."""

from __future__ import annotations

import builtins
import math
from pathlib import Path

import pytest
import torch

from betelgeuze_app.docking_prep import rdkit_available
from betelgeuze_app.docking_protonation import (
    add_ligand_hydrogens,
    add_receptor_polar_hydrogens,
    assign_protonated_polar_charges,
    protonate_docking_systems,
)
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR_FIXTURE = FIXTURES / "asg_heavy.pdb"
LIGAND_FIXTURE = FIXTURES / "ethanol_explicit.sdf"
BENCHMARK_DIR = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/"
    "pdbbind_casf_pose_affinity"
)


def _sdf(atoms, bonds):
    lines = ["mol", "  test", "", f"{len(atoms):3d}{len(bonds):3d}  0  0  0  0  0  0  0  0999 V2000"]
    for x, y, z, element in atoms:
        lines.append(f"{x:10.4f}{y:10.4f}{z:10.4f} {element:<3} 0  0  0  0  0  0  0  0  0  0  0  0")
    for first, second, order in bonds:
        lines.append(f"{first + 1:3d}{second + 1:3d}{order:3d}  0")
    return "\n".join(lines + ["M  END", "$$$$", ""])


def _ok_charges(system):
    values = [atom.partial_charge_e for atom in system.atoms]
    assert all(value is not None and math.isfinite(value) for value in values)
    target = float(sum(atom.formal_charge for atom in system.atoms))
    assert math.isclose(math.fsum(values), target, rel_tol=0.0, abs_tol=1.0e-8)


def _heavy_ethanol():
    return parse_sdf_v2000(
        _sdf([(0, 0, 0, "C"), (1.5, 0, 0, "C"), (2.2, 1.2, 0, "O")], [(0, 1, 1), (1, 2, 1)]),
        source_id="heavy_ethanol",
    )


def _load_complex(path, ligand_name):
    lines = path.read_text(encoding="utf-8").splitlines()
    receptor_lines, ligand_lines, conect_lines, ligand_serials = [], [], [], set()
    for line in lines:
        record = line[:6].strip()
        if record == "ATOM" and line[16] == " ":
            receptor_lines.append(line)
        elif record == "HETATM" and line[17:20].strip() == ligand_name and line[16] == " ":
            ligand_lines.append(line)
            ligand_serials.add(int(line[6:11]))
    for line in lines:
        if line[:6].strip() != "CONECT":
            continue
        try:
            values = [int(v) for v in line[6:].split()]
        except ValueError:
            continue
        if values and values[0] in ligand_serials:
            targets = [v for v in values[1:] if v in ligand_serials]
            if targets:
                conect_lines.append(
                    "CONECT" + f"{values[0]:>5}" + "".join(f"{v:>5}" for v in targets)
                )
    receptor = parse_pdb("\n".join(receptor_lines + ["END"]) + "\n", source_id=f"{path.stem}_r")
    ligand = parse_pdb("\n".join(ligand_lines + conect_lines + ["END"]) + "\n", source_id=f"{path.stem}_l")
    return receptor, ligand


def test_receptor_polar_hydrogens_heavy_fixture_and_existing_h_preserved():
    receptor = parse_pdb(RECEPTOR_FIXTURE.read_text(encoding="utf-8"), source_id="asg_heavy")
    original_coords = receptor.coordinates.clone()
    original_atoms = receptor.atoms
    protonated, info = add_receptor_polar_hydrogens(receptor)
    assert receptor.atom_count == 16 and receptor.bonds == ()
    assert info["receptor_added_h"] == 3
    assert info["receptor_orig_atom_count"] == 16
    assert info["receptor_total_h"] == 3
    assert info["receptor_donors"] == len(info["receptor_donor_h_pairs"]) == 3
    assert info["pocket_restricted"] is False
    assert info["chemically_validated"] is False
    assert info["scientifically_validated"] is False
    assert info["claim_safe"] is False
    assert protonated.atom_count == 19
    assert protonated.coordinates.dtype == torch.float64
    assert protonated.coordinates.device.type == "cpu"
    assert tuple(protonated.coordinates.shape) == (1, 19, 3)
    assert protonated.atoms[:16] == original_atoms
    assert receptor.atoms == original_atoms
    assert torch.equal(receptor.coordinates, original_coords)
    assert torch.equal(protonated.coordinates[0, :16], original_coords[0])
    assert [atom.index for atom in protonated.atoms] == list(range(19))
    assert all(atom.element == "H" and atom.atomic_number == 1 for atom in protonated.atoms[16:])
    donor_names = set()
    for donor, hydrogen in info["receptor_donor_h_pairs"]:
        assert 0 <= donor < 16 and 16 <= hydrogen < 19
        assert protonated.atoms[donor].element in {"N", "O", "S"}
        assert protonated.atoms[hydrogen].element == "H"
        length = float(torch.linalg.norm(protonated.coordinates[0, donor] - protonated.coordinates[0, hydrogen]))
        assert 0.9 <= length <= 1.1
        donor_names.add((protonated.atoms[donor].residue_index, protonated.atoms[donor].name))
        assert (donor, hydrogen) in {(b.atom_i, b.atom_j) for b in protonated.bonds}
    assert donor_names == {(1, "OG"), (1, "N"), (2, "N")}
    again, info_again = add_receptor_polar_hydrogens(protonated)
    assert again is not protonated
    assert info_again["method_id"] == "existing_explicit_h_preserved"
    assert info_again["receptor_added_h"] == 0
    assert info_again["receptor_total_h"] == 3 and info_again["receptor_donors"] == 3
    assert again.atoms == protonated.atoms and again.bonds == protonated.bonds
    assert torch.equal(again.coordinates, protonated.coordinates)


def test_receptor_proline_skip_and_pocket_restriction():
    receptor = parse_pdb(RECEPTOR_FIXTURE.read_text(encoding="utf-8"), source_id="asg_heavy")
    pro_text = RECEPTOR_FIXTURE.read_text(encoding="utf-8").replace("SER A   2", "PRO A   2")
    proline, pro_info = add_receptor_polar_hydrogens(parse_pdb(pro_text, source_id="asg_pro"))
    assert pro_info["receptor_added_h"] == 1
    pro_n = next(a.index for a in proline.atoms[:16] if a.residue_index == 1 and a.name == "N")
    assert not any(pro_n in (b.atom_i, b.atom_j) for b in proline.bonds if b.atom_j >= 16)
    center = receptor.coordinates[0, 10]
    restricted, rinfo = add_receptor_polar_hydrogens(receptor, pocket_center=center, pocket_radius_angstrom=2.5)
    assert rinfo["pocket_restricted"] is True
    assert rinfo["pocket_center"] == [float(v) for v in center.tolist()]
    assert rinfo["pocket_radius_angstrom"] == 2.5
    assert 0 < rinfo["receptor_added_h"] < 3


def test_ligand_existing_h_preserved_and_rdkit_addhs_order():
    ligand = parse_sdf_v2000(LIGAND_FIXTURE.read_text(encoding="utf-8"), source_id="ethanol")
    original_atoms, original_bonds = ligand.atoms, ligand.bonds
    original_coords = ligand.coordinates.clone()
    preserved, pinfo = add_ligand_hydrogens(ligand)
    assert preserved is not ligand
    assert pinfo["method_id"] == "existing_explicit_h_preserved"
    assert (pinfo["ligand_added_h"], pinfo["orig_atom_count"], pinfo["ligand_total_atoms"]) == (0, 9, 9)
    assert (pinfo["ligand_total_h"], pinfo["ligand_donors"]) == (6, 1)
    assert pinfo["chemically_validated"] is False and pinfo["scientifically_validated"] is False
    assert pinfo["claim_safe"] is False
    assert preserved.atoms == original_atoms and preserved.bonds == original_bonds
    assert torch.equal(preserved.coordinates, original_coords)
    assert ligand.atoms == original_atoms and ligand.bonds == original_bonds
    if not rdkit_available():
        pytest.skip("rdkit not installed in this environment")
    benzene = parse_sdf_v2000(
        _sdf(
            [(1.4, 0, 0, "C"), (0.7, 1.2124, 0, "C"), (-0.7, 1.2124, 0, "C"),
             (-1.4, 0, 0, "C"), (-0.7, -1.2124, 0, "C"), (0.7, -1.2124, 0, "C")],
            [(0, 1, 2), (1, 2, 1), (2, 3, 2), (3, 4, 1), (4, 5, 2), (5, 0, 1)],
        ),
        source_id="benzene",
    )
    cases = [(_heavy_ethanol(), 3, 6, 1), (parse_sdf_v2000(_sdf([(0, 0, 0, "C"), (1.5, 0, 0, "C")], [(0, 1, 1)]), source_id="ethane"), 2, 6, 0), (benzene, 6, 6, 0)]
    for heavy, orig_count, expected_added, expected_donors in cases:
        before_atoms, before_bonds = heavy.atoms, heavy.bonds
        before_coords = heavy.coordinates.clone()
        protonated, info = add_ligand_hydrogens(heavy)
        assert info["used_rdkit"] is True
        assert info["method_id"].startswith("rdkit_addhs_explicit_h/")
        assert info["rdkit_version"]
        assert info["orig_atom_count"] == orig_count
        assert info["ligand_added_h"] == expected_added
        assert info["ligand_total_atoms"] == orig_count + expected_added
        assert info["ligand_total_h"] == expected_added
        assert info["ligand_donors"] == expected_donors
        assert info["chemically_validated"] is False and info["claim_safe"] is False
        assert torch.equal(protonated.coordinates[0, :orig_count], before_coords[0])
        assert protonated.atoms[:orig_count] == before_atoms
        assert protonated.bonds[: len(before_bonds)] == before_bonds
        assert all(atom.element == "H" for atom in protonated.atoms[orig_count:])
        for bond in protonated.bonds[len(before_bonds) :]:
            assert bond.order == 1.0 and bond.atom_i < orig_count <= bond.atom_j
        assert heavy.atoms == before_atoms and heavy.bonds == before_bonds
        assert torch.equal(heavy.coordinates, before_coords)


def test_ligand_fallback_and_charge_fallback_when_rdkit_blocked(monkeypatch: pytest.MonkeyPatch):
    heavy = _heavy_ethanol()
    real_import = builtins.__import__

    def blocked_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "rdkit" or name.startswith("rdkit."):
            raise ImportError("rdkit import blocked by test")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", blocked_import)
    protonated, info = add_ligand_hydrogens(heavy)
    assert info["used_rdkit"] is False
    assert info["method_id"] == "polar_valence_fallback_h/1.0.0"
    assert "rdkit" in info["fallback_reason"].lower()
    assert info["ligand_added_h"] == 1 and info["ligand_donors"] == 1
    assert (info["orig_atom_count"], info["ligand_total_atoms"]) == (3, 4)
    assert [(b.atom_i, b.atom_j) for b in protonated.bonds][-1] == (2, 3)
    assert protonated.atoms[3].element == "H"
    length = float(torch.linalg.norm(protonated.coordinates[0, 2] - protonated.coordinates[0, 3]))
    assert 0.9 <= length <= 1.1
    assert all(atom.partial_charge_e is None for atom in heavy.atoms)
    charged, cinfo = assign_protonated_polar_charges(protonated, role="ligand", protonation_info=info)
    assert cinfo["used_rdkit"] is False
    assert cinfo["method_id"] == "unvalidated_polar_proxy_charges/1.0.0"
    assert "rdkit" in cinfo["fallback_reason"].lower()
    assert cinfo["scientifically_validated"] is False and cinfo["claim_safe"] is False
    _ok_charges(charged)
    assert charged.atoms[2].partial_charge_e < 0.0
    assert 0.25 <= charged.atoms[3].partial_charge_e <= 0.35
    assert all(atom.partial_charge_e is None for atom in protonated.atoms)


def test_polar_charges_metadata_signs_immutability_and_composition():
    receptor = parse_pdb(RECEPTOR_FIXTURE.read_text(encoding="utf-8"), source_id="asg_heavy")
    protonated, pinfo = add_receptor_polar_hydrogens(receptor)
    before_atoms, before_coords = protonated.atoms, protonated.coordinates.clone()
    charged, info = assign_protonated_polar_charges(protonated, role="receptor", protonation_info=pinfo)
    assert charged is not protonated
    assert info["method_id"] == "unvalidated_amino_acid_polar_table/1.0.0"
    assert (info["role"], info["atom_count"], info["formal_charge_total"]) == ("receptor", 19, 0)
    assert info["scientifically_validated"] is False and info["claim_safe"] is False
    assert info["chemically_validated"] is False
    assert charged.atoms[3].partial_charge_e < 0.0 and charged.atoms[8].partial_charge_e < 0.0
    for donor, hydrogen in pinfo["receptor_donor_h_pairs"]:
        assert charged.atoms[donor].partial_charge_e < 0.0
        assert 0.25 <= charged.atoms[hydrogen].partial_charge_e <= 0.35
    assert all(atom.partial_charge_e is None for atom in protonated.atoms)
    assert protonated.atoms == before_atoms and torch.equal(protonated.coordinates, before_coords)
    assert charged.provenance.chemistry_validated is False
    assert charged.provenance.scientifically_validated is False
    assert charged.provenance.product_qualified is False
    _ok_charges(charged)
    ligand = parse_sdf_v2000(LIGAND_FIXTURE.read_text(encoding="utf-8"), source_id="ethanol")
    l_h, l_info = add_ligand_hydrogens(ligand)
    l_charged, l_cinfo = assign_protonated_polar_charges(l_h, role="ligand", protonation_info=l_info)
    assert (l_cinfo["role"], l_cinfo["atom_count"]) == ("ligand", 9)
    _ok_charges(l_charged)
    assert l_charged.atoms[2].partial_charge_e < 0.0
    assert l_charged.atoms[8].partial_charge_e > 0.0
    assert all(atom.partial_charge_e is None for atom in ligand.atoms)
    rec_out, lig_out, composed = protonate_docking_systems(receptor, _heavy_ethanol())
    assert composed["receptor_added_h"] == 3 and composed["ligand_added_h"] > 0
    assert composed["chemically_validated"] is False
    assert composed["scientifically_validated"] is False and composed["claim_safe"] is False
    _ok_charges(rec_out)
    _ok_charges(lig_out)


def test_real_benchmark_pocket_receptor_and_ligand_protonation():
    checked = 0
    for pdb_name, ligand_name in [("1gpk", "HUP"), ("3bgz", "VX3"), ("3g0w", "LGB")]:
        path = BENCHMARK_DIR / pdb_name / f"{pdb_name}_complex.pdb"
        if not path.exists():
            continue
        checked += 1
        receptor, ligand = _load_complex(path, ligand_name)
        receptor_count, ligand_count = receptor.atom_count, ligand.atom_count
        ligand_coords = ligand.coordinates.clone()
        center = ligand.coordinates[0].mean(dim=0).tolist()
        receptor_h, rinfo = add_receptor_polar_hydrogens(receptor, pocket_center=center, pocket_radius_angstrom=15.0)
        assert rinfo["pocket_restricted"] is True and rinfo["receptor_added_h"] > 0
        assert receptor_h.atom_count == receptor_count + rinfo["receptor_added_h"]
        assert torch.equal(receptor_h.coordinates[0, :receptor_count], receptor.coordinates[0])
        assert receptor_h.atoms[:receptor_count] == receptor.atoms
        ligand_h, linfo = add_ligand_hydrogens(ligand)
        assert linfo["orig_atom_count"] == ligand_count
        assert linfo["ligand_added_h"] > 0 and linfo["ligand_donors"] > 0
        assert ligand_h.atom_count == linfo["ligand_total_atoms"]
        assert torch.equal(ligand_h.coordinates[0, :ligand_count], ligand_coords[0])
        identity = lambda atoms: [
            (a.index, a.name, a.element, a.atomic_number, a.residue_index, a.serial)
            for a in atoms
        ]
        assert identity(ligand_h.atoms[:ligand_count]) == identity(ligand.atoms)
        assert linfo["chemically_validated"] is False and linfo["claim_safe"] is False
        receptor_charged, rcinfo = assign_protonated_polar_charges(receptor_h, role="receptor", protonation_info=rinfo)
        ligand_charged, lcinfo = assign_protonated_polar_charges(ligand_h, role="ligand", protonation_info=linfo)
        assert rcinfo["role"] == "receptor" and lcinfo["role"] == "ligand"
        _ok_charges(receptor_charged)
        _ok_charges(ligand_charged)
    assert checked > 0
