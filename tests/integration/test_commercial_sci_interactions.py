"""Stage 5: geometric pose-interaction diagnostics and viewer bridge display."""

from __future__ import annotations

import pytest
import torch
from fastapi.testclient import TestClient

from api.commercial_app import create_app
from betelgeuze_app.docking_interactions import analyze_pose_interactions
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000


def _pdb_line(serial, name, resname, chain, resseq, xyz, element, insertion=""):
    x, y, z = xyz
    name_field = f" {name:<3}" if len(name) < 4 else name[:4]
    return (
        f"ATOM  {serial:>5} {name_field} {resname:>3} {chain}{resseq:>4}{insertion:1}"
        f"   {x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{20.0:6.2f}          {element:>2}"
    )


def _receptor(records):
    text = "\n".join(_pdb_line(i, *record) for i, record in enumerate(records, 1))
    return parse_pdb(text + "\nEND\n", source_id="test_receptor.pdb")


def _sdf(atom_specs, bonds=()):
    lines = [
        "ligand",
        "  test",
        "",
        f"{len(atom_specs):>3}{len(bonds):>3}  0  0  0  0  0  0  0  0999 V2000",
    ]
    for x, y, z, element in atom_specs:
        lines.append(
            f"{x:10.4f}{y:10.4f}{z:10.4f} {element:<3}"
            " 0  0  0  0  0  0  0  0  0  0  0  0"
        )
    for atom_i, atom_j in bonds:
        lines.append(f"{atom_i:>3}{atom_j:>3}  1  0")
    lines.extend(["M  END", "$$$$"])
    return "\n".join(lines) + "\n"


def _ligand(atom_specs, bonds=()):
    return parse_sdf_v2000(_sdf(atom_specs, bonds), source_id="test_ligand.sdf")


def test_hbond_candidate_reports_residue_distance_and_claim_posture():
    receptor = _receptor([("N", "ASP", "A", 123, (0.0, 0.0, 0.0), "N")])
    ligand = _ligand([(2.8, 0.0, 0.0, "O")])
    result = analyze_pose_interactions(receptor, ligand, ligand.coordinates[0])

    assert result["claim_safe"] is False
    assert result["scientific_validity_green"] is False
    assert result["evidence_tier"] == "evidence_only"
    assert isinstance(result["claim_boundary"], str) and result["claim_boundary"]
    assert result["report_version"] and result["schema_id"]
    assert result["hbond_count"] == 1
    assert len(result["hbonds"]) == 1
    contact = result["hbonds"][0]
    assert contact["receptor_residue"] == "A:ASP123"
    assert contact["chain"] == "A"
    assert contact["residue_name"] == "ASP"
    assert contact["residue_number"] == 123
    assert contact["receptor_atom_name"] == "N"
    assert contact["receptor_atom_element"] == "N"
    assert contact["ligand_atom_name"] == "O1"
    assert contact["ligand_atom_index"] == 0
    assert contact["distance_angstrom"] == pytest.approx(2.8)
    assert contact["kind"] == "hbond_candidate"
    assert "A:ASP123" in result["key_residues"]
    assert result["key_residues"] == sorted(result["key_residues"])
    # Pairs already classified as H-bond candidates are not duplicated as generic polar contacts.
    assert result["polar_electrostatic_count"] == 0
    assert result["donor_count"] + result["acceptor_count"] >= 1
    assert result["mapped_site_count"] == 0
    assert result["backmap_status"] == "not_assessed"
    assert result["reason_code"]


def test_insertion_code_is_preserved_in_residue_label():
    receptor = _receptor(
        [("N", "ASP", "A", 123, (0.0, 0.0, 0.0), "N", "A")]
    )
    ligand = _ligand([(2.8, 0.0, 0.0, "O")])
    result = analyze_pose_interactions(receptor, ligand, ligand.coordinates[0])
    assert result["hbond_count"] == 1
    assert result["hbonds"][0]["receptor_residue"] == "A:ASP123A"
    assert result["key_residues"] == ["A:ASP123A"]


def test_hydrophobic_contact_carbon_carbon():
    receptor = _receptor([("C", "ASP", "A", 123, (0.0, 0.0, 0.0), "C")])
    ligand = _ligand([(3.5, 0.0, 0.0, "C")])
    result = analyze_pose_interactions(receptor, ligand, ligand.coordinates[0])

    assert result["hbond_count"] == 0
    assert result["hydrophobic_count"] == 1
    assert len(result["hydrophobic_contacts"]) == 1
    contact = result["hydrophobic_contacts"][0]
    assert contact["receptor_residue"] == "A:ASP123"
    assert contact["receptor_atom_element"] == "C"
    assert contact["ligand_atom_element"] == "C"
    assert contact["distance_angstrom"] == pytest.approx(3.5)
    assert contact["kind"] == "hydrophobic_contact"
    assert result["key_residues"] == ["A:ASP123"]
    assert result["clash_count"] == 0


def test_polar_electrostatic_proximity_outside_hbond_cutoff():
    receptor = _receptor([("N", "ASP", "A", 123, (0.0, 0.0, 0.0), "N")])
    ligand = _ligand([(4.0, 0.0, 0.0, "O")])
    result = analyze_pose_interactions(receptor, ligand, ligand.coordinates[0])
    assert result["hbond_count"] == 0
    assert result["polar_electrostatic_count"] == 1
    contact = result["polar_electrostatic_contacts"][0]
    assert contact["kind"] == "polar_electrostatic_proximity"
    assert contact["distance_angstrom"] == pytest.approx(4.0)
    assert contact["receptor_residue"] == "A:ASP123"
    assert contact["ligand_atom_name"] == "O1"


def test_overlapping_atoms_produce_steric_clash():
    receptor = _receptor([("O", "ASP", "A", 123, (0.0, 0.0, 0.0), "O")])
    ligand = _ligand([(0.2, 0.0, 0.0, "C")])
    result = analyze_pose_interactions(receptor, ligand, ligand.coordinates[0])

    assert result["clash_count"] >= 1
    assert result["steric_clash_count"] == result["clash_count"]
    assert len(result["steric_clashes"]) == result["clash_count"]
    clash = result["steric_clashes"][0]
    assert clash["kind"] == "steric_clash"
    assert clash["distance_angstrom"] == pytest.approx(0.2)
    assert clash["overlap_angstrom"] > 0.0
    assert clash["receptor_residue"] == "A:ASP123"


def test_far_separation_returns_zero_interactions():
    receptor = _receptor([("N", "ASP", "A", 123, (0.0, 0.0, 0.0), "N")])
    ligand = _ligand([(50.0, 0.0, 0.0, "O")])
    result = analyze_pose_interactions(receptor, ligand, ligand.coordinates[0])

    assert result["hbond_count"] == 0
    assert result["hydrophobic_count"] == 0
    assert result["polar_electrostatic_count"] == 0
    assert result["clash_count"] == 0
    assert result["steric_clash_count"] == 0
    assert result["hbonds"] == []
    assert result["hydrophobic_contacts"] == []
    assert result["polar_electrostatic_contacts"] == []
    assert result["steric_clashes"] == []
    assert result["key_residues"] == []
    assert result["claim_safe"] is False


def test_coordinate_validation_and_input_immutability():
    receptor = _receptor([("N", "ASP", "A", 123, (0.0, 0.0, 0.0), "N")])
    ligand = _ligand([(2.8, 0.0, 0.0, "O")])
    coordinates = ligand.coordinates[0].to(torch.float32).clone()
    coordinates_before = coordinates.clone()
    receptor_before = receptor.coordinates[0].clone()

    result = analyze_pose_interactions(receptor, ligand, coordinates)
    assert result["hbond_count"] == 1
    assert coordinates.dtype == torch.float32
    assert torch.equal(coordinates, coordinates_before)
    assert torch.equal(receptor.coordinates[0], receptor_before)

    nan_coords = torch.full((1, 3), float("nan"), dtype=torch.float64)
    with pytest.raises(ValueError):
        analyze_pose_interactions(receptor, ligand, nan_coords)
    with pytest.raises(ValueError):
        analyze_pose_interactions(receptor, ligand, torch.zeros((2, 3), dtype=torch.float64))
    with pytest.raises(TypeError):
        analyze_pose_interactions(receptor, ligand, [[2.8, 0.0, 0.0]])


def test_viewer_bridge_serves_score_term_and_interaction_rendering(tmp_path):
    with TestClient(create_app(work_dir=tmp_path)) as client:
        index = client.get("/")
        assert index.status_code == 200
        assert 'id="dockingSummary"' in index.text
        assert "commercial_bridge.js" in index.text
        bridge = client.get("/commercial_bridge.js")
        assert bridge.status_code == 200
        text = bridge.text
        for token in (
            "score_terms",
            "interactions",
            "top pose interactions",
            "H-bond residues",
            "appendTopPoseDetails",
            "textContent",
        ):
            assert token in text, token
        assert "innerHTML" not in text
