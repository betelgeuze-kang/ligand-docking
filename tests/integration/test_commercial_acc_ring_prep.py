"""Stage 6 ring-preparation and large-ring rigid-core fallback tests."""

from __future__ import annotations

import builtins
import math
from pathlib import Path

import pytest
import torch

from betelgeuze_app.docking_prep import (
    infer_ligand_bonds,
    prepare_ligand_chemistry,
    rdkit_available,
)
from betelgeuze_app.docking_scoring import (
    CHARGE_METHOD_ID,
    build_docking_proposal,
    build_pocket_definition,
    build_scoring_session,
    prepare_scoring_systems,
    score_pose_coordinates,
)
from betelgeuze_app.docking_torsions import (
    analyze_ligand_ring_topology,
    detect_ligand_rotors,
    ring_bond_pairs,
)
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR_FIXTURE = FIXTURES / "asg_heavy.pdb"
LIGAND_FIXTURE = FIXTURES / "ethanol_explicit.sdf"
PK1 = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/"
    "pdbbind_casf_pose_affinity/1gpk/1gpk_complex.pdb"
)


def _sdf(atoms, bonds) -> str:
    lines = ["mol", "  test", "", f"{len(atoms):3d}{len(bonds):3d}  0  0  0  0  0  0  0  0999 V2000"]
    for x, y, z, element in atoms:
        lines.append(f"{x:10.4f}{y:10.4f}{z:10.4f} {element:<3} 0  0  0  0  0  0  0  0  0  0  0  0")
    for first, second, order in bonds:
        lines.append(f"{first + 1:3d}{second + 1:3d}{order:3d}  0")
    lines.extend(["M  END", "$$$$", ""])
    return "\n".join(lines)


def _ok_charges(system) -> None:
    values = [atom.partial_charge_e for atom in system.atoms]
    assert all(value is not None and math.isfinite(value) for value in values)
    target = float(sum(atom.formal_charge for atom in system.atoms))
    assert math.isclose(math.fsum(values), target, rel_tol=0.0, abs_tol=1.0e-8)


def _ring_ligand(atom_count: int):
    radius = 1.5 / (2.0 * math.sin(math.pi / atom_count))
    atoms = [
        (radius * math.cos(2 * math.pi * i / atom_count),
         radius * math.sin(2 * math.pi * i / atom_count), 0.0, "C")
        for i in range(atom_count)
    ]
    bonds = [(i, (i + 1) % atom_count, 1) for i in range(atom_count)]
    return parse_sdf_v2000(_sdf(atoms, bonds), source_id=f"ring_{atom_count}")


def _ring_receptor():
    atoms = [(-5.0, 0.0, 3.5, "C"), (5.0, 0.0, 3.5, "C"),
             (0.0, -5.0, 3.5, "C"), (0.0, 5.0, 3.5, "C")]
    return parse_sdf_v2000(_sdf(atoms, []), source_id="synthetic_receptor")


def _load_1gpk(path: Path):
    lines = path.read_text(encoding="utf-8").splitlines()
    receptor_lines, ligand_lines, conect_lines = [], [], []
    ligand_serials = set()
    for line in lines:
        record = line[:6].strip()
        if record == "ATOM" and line[16] == " ":
            receptor_lines.append(line)
        elif record == "HETATM" and line[17:20].strip() == "HUP" and line[16] == " ":
            ligand_lines.append(line)
            ligand_serials.add(int(line[6:11]))
    for line in lines:
        if line[:6].strip() != "CONECT":
            continue
        try:
            values = [int(value) for value in line[6:].split()]
        except ValueError:
            continue
        if values and values[0] in ligand_serials:
            targets = [value for value in values[1:] if value in ligand_serials]
            if targets:
                conect_lines.append(
                    "CONECT" + f"{values[0]:>5}" + "".join(f"{value:>5}" for value in targets)
                )
    receptor = parse_pdb("\n".join(receptor_lines + ["END"]) + "\n", source_id="1gpk_receptor")
    ligand = parse_pdb("\n".join(ligand_lines + conect_lines + ["END"]) + "\n", source_id="1gpk_hup")
    return receptor, ligand


def test_infer_repairs_empty_and_disconnected_pdb_ligands() -> None:
    pdb_text = "\n".join([
        "HETATM    1  C1  LIG A   1       0.000   0.000   0.000  1.00  0.00           C  ",
        "HETATM    2  C2  LIG A   1       1.500   0.000   0.000  1.00  0.00           C  ",
        "HETATM    3  O1  LIG A   1      -0.700   1.200   0.000  1.00  0.00           O  ",
        "END", "",
    ])
    parsed = parse_pdb(pdb_text, source_id="pdb_without_conect")
    assert parsed.bonds == ()
    inferred, info = infer_ligand_bonds(parsed)
    assert parsed.bonds == ()
    assert (info["bond_source"], info["inferred_bond_count"], info["bond_count"]) == ("inferred", 2, 2)
    assert (info["disconnected_components_before"], info["disconnected_components_after"]) == (3, 1)
    assert info["chemically_validated"] is False and info["claim_safe"] is False
    assert info["scientifically_validated"] is False
    assert {(b.atom_i, b.atom_j) for b in inferred.bonds} == {(0, 1), (0, 2)}
    assert all(b.source == "inferred_distance" for b in inferred.bonds)
    assert [b.index for b in inferred.bonds] == [0, 1]

    two = parse_sdf_v2000(_sdf(
        [(0.0, 0.0, 0.0, "C"), (1.5, 0.0, 0.0, "C"),
         (3.5, 0.0, 0.0, "C"), (5.0, 0.0, 0.0, "C")],
        [(0, 1, 1), (2, 3, 1)],
    ), source_id="two_fragments")
    bridged, bridge_info = infer_ligand_bonds(two)
    assert (bridge_info["bond_source"], bridge_info["inferred_bond_count"]) == ("existing_plus_inferred", 1)
    assert (bridge_info["disconnected_components_before"], bridge_info["disconnected_components_after"]) == (2, 1)
    assert (1, 2) in {(b.atom_i, b.atom_j) for b in bridged.bonds}
    with pytest.raises(ValueError, match="connected"):
        infer_ligand_bonds(parse_sdf_v2000(
            _sdf([(0.0, 0.0, 0.0, "C"), (20.0, 0.0, 0.0, "C")], []),
            source_id="far_apart",
        ))


def test_existing_connected_bonds_preserved_and_input_immutable() -> None:
    ligand = parse_sdf_v2000(LIGAND_FIXTURE.read_text(encoding="utf-8"), source_id="ethanol")
    original_bonds, original_atoms = tuple(ligand.bonds), tuple(ligand.atoms)
    original_coordinates = ligand.coordinates.clone()
    repaired, info = infer_ligand_bonds(ligand)
    assert (info["bond_source"], info["inferred_bond_count"]) == ("existing", 0)
    assert repaired is not ligand and len(repaired.bonds) == len(original_bonds)
    for before, after in zip(original_bonds, repaired.bonds, strict=True):
        assert (before.atom_i, before.atom_j, before.order, before.aromatic, before.stereo) == (
            after.atom_i, after.atom_j, after.order, after.aromatic, after.stereo)
    assert ligand.bonds == original_bonds and ligand.atoms == original_atoms
    assert torch.equal(ligand.coordinates, original_coordinates)
    charged, charge_info = prepare_ligand_chemistry(repaired, bond_info=info)
    assert charged is not repaired and [a.partial_charge_e for a in ligand.atoms] == [None] * ligand.atom_count
    _ok_charges(charged)
    assert charge_info["chemically_validated"] is False
    assert charge_info["scientifically_validated"] is False and charge_info["claim_safe"] is False


def test_rdkit_optional_charge_path_and_aromatic_enrichment() -> None:
    if not rdkit_available():
        pytest.skip("rdkit not installed in this environment")
    benzene = parse_sdf_v2000(_sdf(
        [(1.4, 0.0, 0.0, "C"), (0.7, 1.2124, 0.0, "C"), (-0.7, 1.2124, 0.0, "C"),
         (-1.4, 0.0, 0.0, "C"), (-0.7, -1.2124, 0.0, "C"), (0.7, -1.2124, 0.0, "C")],
        [(0, 1, 2), (1, 2, 1), (2, 3, 2), (3, 4, 1), (4, 5, 2), (5, 0, 1)],
    ), source_id="kekule_benzene")
    assert all(not atom.aromatic for atom in benzene.atoms)
    charged, info = prepare_ligand_chemistry(benzene)
    assert info["used_rdkit"] is True and info["rdkit_sanitized"] is True and info["rdkit_version"]
    assert info["method_id"].startswith("rdkit_gasteiger")
    assert (info["bond_order_source"], info["aromaticity_source"]) == ("rdkit_sanitize", "rdkit_sanitize")
    assert info["fallback_reason"] == "" and info["claim_safe"] is False
    assert info["scientifically_validated"] is False
    assert all(atom.aromatic for atom in charged.atoms) and all(bond.aromatic for bond in charged.bonds)
    assert all(atom.partial_charge_e is not None for atom in charged.atoms)
    assert all(not atom.aromatic for atom in benzene.atoms)
    _ok_charges(charged)


def test_rdkit_blocked_falls_back_to_proxy_charges(monkeypatch: pytest.MonkeyPatch) -> None:
    receptor = parse_pdb(RECEPTOR_FIXTURE.read_text(encoding="utf-8"), source_id="receptor")
    ligand = parse_sdf_v2000(LIGAND_FIXTURE.read_text(encoding="utf-8"), source_id="ligand")
    real_import = builtins.__import__

    def blocked_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "rdkit" or name.startswith("rdkit."):
            raise ImportError("rdkit import blocked by test")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", blocked_import)
    assert rdkit_available() is False
    charged_receptor, charged_ligand, metadata = prepare_scoring_systems(receptor, ligand)
    assert metadata["method_id"] == CHARGE_METHOD_ID
    assert metadata["scientifically_validated"] is False and metadata["claim_safe"] is False
    assert metadata["rdkit_used"] is False and metadata["ligand"]["used_rdkit"] is False
    assert "rdkit" in metadata["fallback_reason"].lower()
    assert metadata["ligand_method_id"] == "unvalidated_element_residue_proxy"
    assert metadata["receptor_method_id"] == "unvalidated_element_residue_proxy"
    assert metadata["ligand"]["method_id"] == "unvalidated_element_residue_proxy"
    assert metadata["bond_inference"]["bond_source"] == "existing"
    _ok_charges(charged_receptor)
    _ok_charges(charged_ligand)
    assert all(atom.partial_charge_e is None for atom in ligand.atoms)


def test_synthetic_large_ring_uses_rigid_core_fallback() -> None:
    ligand = _ring_ligand(12)
    topology = analyze_ligand_ring_topology(ligand)
    assert topology.maximum_ring_system_atom_count == 12 and topology.is_large_ring_system is True
    assert len(topology.ring_bond_pairs) == 12 and detect_ligand_rotors(ligand) == ()
    receptor = _ring_receptor()
    pocket = build_pocket_definition({"center": [0.0, 0.0, 0.0], "size": [16.0, 16.0, 16.0]}, source="macro")
    charged_receptor, charged_ligand, charge_metadata = prepare_scoring_systems(receptor, ligand)
    session = build_scoring_session(
        charged_receptor, charged_ligand, pocket, charge_metadata=charge_metadata)
    assert session.large_ring_rigid_fallback is True and session.fallback_reason
    assert session.charge_metadata["large_ring_rigid_fallback"] is True
    assert session.charge_metadata["fallback_reason"] == session.fallback_reason
    assert not bool(session.authority.search_space.rotatable_mask.any().item())
    assert session.authority.search_space_receipt.rotatable_child_atom_indices == ()
    assert session.authority.problem.metadata["large_ring_rigid_fallback"] is True
    assert session.authority.problem.metadata["actual_maximum_ring_system_atom_count"] == 12
    terms = session.scorer.score_terms(build_docking_proposal(session, charged_ligand.coordinates[0]))
    values = (terms.typed_vdw, terms.electrostatics, terms.directional_hbond,
              terms.hydrophobic_contact, terms.desolvation_proxy, terms.torsion_energy,
              terms.ligand_strain, terms.weak_pocket_prior, terms.total_score)
    assert all(math.isfinite(float(value)) for value in values)
    score = score_pose_coordinates(session, charged_ligand.coordinates[0])
    assert math.isfinite(score["total_score"])
    assert session.scorer.qualification_document()["claim_safe"] is False


@pytest.mark.skipif(not PK1.is_file(), reason="1gpk public benchmark structure missing")
def test_real_1gpk_hup_macrocycle_fallback_scores_finite() -> None:
    receptor, ligand = _load_1gpk(PK1)
    assert ligand.atom_count == 18 and len(ligand.bonds) == 20
    topology = analyze_ligand_ring_topology(ligand)
    assert topology.is_large_ring_system is True and topology.maximum_ring_system_atom_count >= 12
    ring_bonds = set(ring_bond_pairs(ligand))
    coords = ligand.coordinates[0]
    low, high = coords.min(dim=0).values, coords.max(dim=0).values
    pocket = build_pocket_definition(
        {"center": ((low + high) / 2.0).tolist(), "size": ((high - low) + 8.0).tolist()},
        source="1gpk_hup_bbox",
    )
    charged_receptor, charged_ligand, charge_metadata = prepare_scoring_systems(receptor, ligand)
    _ok_charges(charged_receptor)
    _ok_charges(charged_ligand)
    session = build_scoring_session(
        charged_receptor, charged_ligand, pocket, charge_metadata=charge_metadata)
    assert session.large_ring_rigid_fallback is True and session.fallback_reason
    assert session.charge_metadata["large_ring_rigid_fallback"] is True
    assert not bool(session.authority.search_space.rotatable_mask.any().item())
    for rotor in detect_ligand_rotors(charged_ligand):
        assert tuple(sorted((int(rotor.axis_atom_a), int(rotor.axis_atom_b)))) not in ring_bonds
    score = score_pose_coordinates(session, charged_ligand.coordinates[0], proposal_index=0, seed=7)
    assert math.isfinite(score["total_score"]) and score["torsion_energy"] == 0.0
    assert session.scorer.qualification_document()["claim_safe"] is False
