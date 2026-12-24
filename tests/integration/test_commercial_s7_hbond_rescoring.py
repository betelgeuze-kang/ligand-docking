"""Stage 7 H-bond/polar rescoring and protonation-output compatibility tests."""
from __future__ import annotations
from dataclasses import replace
import json, math, sys, types
from pathlib import Path
import pytest, torch
import betelgeuze_app.docking_pipeline as pipeline_module
from betelgeuze_app.docking_pipeline import _parse_pocket, run_docking_pipeline
from betelgeuze_app.docking_scoring import (
    CHARGE_METHOD_ID, DEFAULT_HBOND_DISTANCE_MAX_ANGSTROM, PROXY_CHARGE_METHOD_ID,
    assign_partial_charges, build_chemistry_objective, build_pocket_definition,
    build_scoring_session, prepare_scoring_systems, score_pose_coordinates,
)
from betelgeuze_app.docking_search import build_soft_core_chemistry_objective
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000
from betelgeuze_engine_v2.molecular import Atom, Bond

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR, LIGAND = FIXTURES / "asg_heavy.pdb", FIXTURES / "ethanol_explicit.sdf"
PDBBIND = Path("/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity")

def _sdf(atoms, bonds):
    lines = ["mol", "  test", "", f"{len(atoms):3d}{len(bonds):3d}  0  0  0  0  0  0  0  0999 V2000"]
    lines += [f"{x:10.4f}{y:10.4f}{z:10.4f} {e:<3} 0  0  0  0  0  0  0  0  0  0  0  0" for x, y, z, e in atoms]
    lines += [f"{a + 1:3d}{b + 1:3d}  1  0" for a, b in bonds]
    return "\n".join(lines + ["M  END", "$$$$", ""])

def _butane_sdf():
    return _sdf([(-1.5, 0.0, 0.0, "C"), (-0.5, 1.0, 0.0, "C"),
                 (0.5, -0.5, 0.2, "C"), (1.6, 0.4, -0.1, "C")], [(0, 1), (1, 2), (2, 3)])

def _synthetic_water_pair():
    receptor = parse_sdf_v2000(_sdf(
        [(0.0, 0.0, 0.0, "O"), (-0.96, 0.0, 0.0, "H"), (0.0, 0.96, 0.0, "H")],
        [(0, 1), (0, 2)]), source_id="synthetic_water_receptor")
    ligand = parse_sdf_v2000(_sdf(
        [(2.8, 0.0, 0.0, "O"), (1.8, 0.0, 0.0, "H"), (3.3, 0.9, 0.0, "H")],
        [(0, 1), (0, 2)]), source_id="synthetic_water_ligand")
    return receptor, ligand

def test_synthetic_hbond_objective_and_scorer_terms_are_active():
    receptor, ligand = _synthetic_water_pair()
    charged_receptor, rec_info = assign_partial_charges(receptor, role="receptor")
    charged_ligand, lig_info = assign_partial_charges(ligand, role="ligand")
    pocket = build_pocket_definition({"center": [1.4, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}, source="synthetic")
    session = build_scoring_session(charged_receptor, charged_ligand, pocket,
                                    charge_metadata={"receptor": rec_info, "ligand": lig_info})
    assert session.scorer.config.hbond_distance_max_angstrom == pytest.approx(DEFAULT_HBOND_DISTANCE_MAX_ANGSTROM)
    assert session.context.receptor_donors and session.context.ligand_donors
    assert session.context.receptor_acceptors and session.context.ligand_acceptors
    terms = score_pose_coordinates(session, charged_ligand.coordinates[0])
    assert terms["directional_hbond"] < 0.0 and abs(terms["electrostatics"]) > 1.0e-12
    assert terms["hbond_count"] >= 1 and math.isfinite(terms["total_score"])
    objective = build_chemistry_objective(session)
    sample = objective(charged_ligand.coordinates[0].clone())
    assert math.isfinite(sample.value) and tuple(sample.gradient.shape) == (charged_ligand.atom_count, 3)
    assert bool(torch.isfinite(sample.gradient).all().item())
    clashing = charged_ligand.coordinates[0].clone()
    clashing[0] = charged_receptor.coordinates[0, 0] + torch.tensor([0.2, 0.0, 0.0], dtype=torch.float64)
    for build in (build_chemistry_objective, build_soft_core_chemistry_objective):
        clash_sample = build(session)(clashing.clone())
        assert math.isfinite(clash_sample.value) and bool(torch.isfinite(clash_sample.gradient).all().item())

def _add_butane_hydrogens(ligand):
    atoms, bonds = list(ligand.atoms), list(ligand.bonds)
    coordinates = ligand.coordinates.clone()
    new_rows = []
    for parent_index in range(min(4, ligand.atom_count)):
        parent, origin = atoms[parent_index], coordinates[0, parent_index]
        count = [3, 2, 2, 3][parent_index]
        for k in range(count):
            angle = 2.0 * math.pi * k / count + 0.3 * parent_index
            direction = torch.tensor([math.cos(angle), math.sin(angle), 0.6 if k % 2 else -0.6], dtype=coordinates.dtype)
            direction = direction / torch.linalg.vector_norm(direction)
            new_rows.append(origin + 1.09 * direction)
            new_index = len(atoms)
            atoms.append(Atom(index=new_index, name=f"H{new_index}", element="H", atomic_number=1,
                              residue_index=parent.residue_index))
            bonds.append(Bond(index=len(bonds), atom_i=parent_index, atom_j=new_index, order=1.0, source="stub_protonation"))
    extra = torch.stack(new_rows, dim=0).unsqueeze(0).to(coordinates.dtype)
    residues = []
    for residue in ligand.residues:
        members = {index for index in residue.atom_indices}
        members.update(atom.index for atom in atoms if atom.residue_index == residue.index)
        residues.append(replace(residue, atom_indices=tuple(sorted(members))))
    updated = replace(ligand, atoms=tuple(atoms), bonds=tuple(bonds), residues=tuple(residues),
                      coordinates=torch.cat([coordinates, extra], dim=1))
    info = {"ligand_added_h": len(new_rows), "orig_atom_count": ligand.atom_count,
            "ligand_total_atoms": len(atoms), "ligand_donors": 0, "used_rdkit": False,
            "method_id": "stub_ligand_protonation", "fallback_reason": "rdkit_unavailable: stub"}
    return updated, info

def _install_stub_protonation(monkeypatch, captured):
    module = types.ModuleType("betelgeuze_app.docking_protonation")
    def add_receptor_polar_hydrogens(receptor, *, pocket_center=None, pocket_radius_angstrom=15.0):
        captured.append((pocket_center, pocket_radius_angstrom))
        total_h = sum(1 for atom in receptor.atoms if atom.element == "H")
        return receptor, {"receptor_added_h": 0, "receptor_total_h": total_h, "receptor_donors": 0,
                          "receptor_orig_atom_count": receptor.atom_count, "method_id": "stub_receptor_protonation"}
    def add_ligand_hydrogens(ligand):
        if ligand.atom_count == 4 and all(atom.element == "C" for atom in ligand.atoms):
            return _add_butane_hydrogens(ligand)
        return ligand, {"ligand_added_h": 0, "orig_atom_count": ligand.atom_count,
                        "ligand_total_atoms": ligand.atom_count, "ligand_donors": 0, "used_rdkit": False,
                        "method_id": "stub_ligand_protonation", "fallback_reason": "rdkit_unavailable: stub"}
    def assign_protonated_polar_charges(system, *, role="receptor", protonation_info=None):
        charged, info = assign_partial_charges(system, role=role)
        return charged, {**info, "method_id": "stub_polar_charge"}
    module.add_receptor_polar_hydrogens = add_receptor_polar_hydrogens
    module.add_ligand_hydrogens = add_ligand_hydrogens
    module.assign_protonated_polar_charges = assign_protonated_polar_charges
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_protonation", module)

def test_protonation_wiring_and_pipeline_original_ligand_output(monkeypatch, tmp_path):
    captured = []
    _install_stub_protonation(monkeypatch, captured)
    ligand_path = tmp_path / "butane.sdf"
    ligand_path.write_text(_butane_sdf(), encoding="utf-8")
    out_dir = tmp_path / "run"
    result = run_docking_pipeline(RECEPTOR, ligand_path, out_dir, top_k=2, refine=False)
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    original_ligand = parse_sdf_v2000(ligand_path.read_text(encoding="utf-8"), source_id="butane")
    expected_pocket = _parse_pocket(None, original_ligand.coordinates[0].to(torch.float64),
                                    [atom.element for atom in original_ligand.atoms])
    assert len(captured) >= 1 and captured[0][0] == pytest.approx(expected_pocket["center"])
    assert captured[0][1] > 0.0
    assert summary["orig_ligand_atom_count"] == 4 and summary["counts"]["ligand_atoms"] == 4
    assert summary["counts"]["protonated_ligand_atoms"] == 14 and summary["counts"]["ligand_bonds"] == 3
    assert summary["protonation"]["ligand_added_h"] == 10 and summary["protonation"]["receptor_added_h"] == 0
    assert summary["protonation"]["used_rdkit"] is False
    assert summary["protonation"]["method_id"] == "stub_ligand_protonation"
    moving = {index for rotor in summary["rotors_detected"] for index in rotor["moving_atoms"]}
    assert summary["rotor_count"] >= 1 and any(index >= 4 for index in moving)
    poses = json.loads((out_dir / "top_poses.json").read_text(encoding="utf-8"))
    assert len(poses["ligand_atoms"]) == 4 and all(len(p["coordinates"]) == 4 for p in poses["poses"])
    assert (out_dir / "top_poses.pdb").read_text(encoding="utf-8").count("HETATM") == 2 * 4

    receptor = parse_pdb(RECEPTOR.read_text(encoding="utf-8"), source_id="r")
    ligand = parse_sdf_v2000(LIGAND.read_text(encoding="utf-8"), source_id="l")
    charged_r, charged_l, metadata = prepare_scoring_systems(receptor, ligand, pocket=expected_pocket)
    assert metadata["method_id"] == CHARGE_METHOD_ID and metadata["rdkit_used"] is False
    assert "rdkit" in metadata["fallback_reason"].lower()
    assert metadata["ligand_method_id"] == metadata["receptor_method_id"] == PROXY_CHARGE_METHOD_ID
    assert metadata["ligand"]["method_id"] == PROXY_CHARGE_METHOD_ID and metadata["ligand"]["used_rdkit"] is False
    assert metadata["bond_inference"]["bond_source"] == "existing"
    assert metadata["polar_charge_method_id"] == "stub_polar_charge"
    assert metadata["protonation"]["pocket_restricted"] is True
    assert metadata["protonation"]["ligand_added_h"] == 0
    assert all(atom.partial_charge_e is None for atom in ligand.atoms)
    for system in (charged_r, charged_l):
        values = [atom.partial_charge_e for atom in system.atoms]
        assert all(value is not None and math.isfinite(value) for value in values)
        target = float(sum(atom.formal_charge for atom in system.atoms))
        assert math.isclose(math.fsum(values), target, rel_tol=0.0, abs_tol=1.0e-8)

def test_refinement_selection_expansion_and_pipeline_fixture(tmp_path):
    assert pipeline_module.REFINEMENT_SET_MAX == 16 and pipeline_module.REFINEMENT_SET_MIN == 12
    assert min(16, max(2 * 3, 12)) == 12
    out_dir = tmp_path / "refine"
    result = run_docking_pipeline(RECEPTOR, LIGAND, out_dir, top_k=2, refine=True)
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["counts"]["refinement_selection_count"] == 12
    assert summary["counts"]["ligand_atoms"] == 9 and summary["orig_ligand_atom_count"] == 9
    assert {"receptor_added_h", "ligand_added_h", "receptor_donors", "ligand_donors"} <= set(summary["protonation"])
    for pose in summary["ranking"]:
        assert pose["refined"] is True and pose["score"] <= pose["search_score"] + 1.0e-12
        assert isinstance(pose["refinement"]["rejected_by_greedy_guard"], bool)
    poses = json.loads((out_dir / "top_poses.json").read_text(encoding="utf-8"))
    assert len(poses["ligand_atoms"]) == 9 and all(len(p["coordinates"]) == 9 for p in poses["poses"])
    assert (out_dir / "top_poses.pdb").read_text(encoding="utf-8").count("HETATM") == 2 * 9

def test_real_h1_protonated_heavy_only_ligand_output(tmp_path):
    pytest.importorskip("betelgeuze_app.docking_protonation")
    ligand_path = tmp_path / "butane.sdf"
    ligand_path.write_text(_butane_sdf(), encoding="utf-8")
    out_dir = tmp_path / "h1_butane"
    result = run_docking_pipeline(RECEPTOR, ligand_path, out_dir, top_k=1, refine=False)
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["protonation"]["ligand_added_h"] > 0
    assert summary["counts"]["ligand_atoms"] == 4 and summary["counts"]["protonated_ligand_atoms"] > 4
    assert summary["orig_ligand_atom_count"] == 4
    moving = {index for rotor in summary["rotors_detected"] for index in rotor["moving_atoms"]}
    assert any(index >= 4 for index in moving)
    poses = json.loads((out_dir / "top_poses.json").read_text(encoding="utf-8"))
    assert len(poses["ligand_atoms"]) == 4 and len(poses["poses"][0]["coordinates"]) == 4
    assert (out_dir / "top_poses.pdb").read_text(encoding="utf-8").count("HETATM") == 4

def _extract_case(complex_path, out_dir):
    from betelgeuze_app import redocking_benchmark as benchmark
    atom_atoms, het_atoms, conect_lines = benchmark._parse_complex_pdb(complex_path)
    ligand = benchmark._select_ligand(het_atoms, conect_lines)
    receptor_path, ligand_path = out_dir / "receptor.pdb", out_dir / "input_ligand.pdb"
    benchmark._write_receptor(receptor_path, atom_atoms)
    benchmark._write_ligand_pdb(ligand_path, ligand, [(a.x, a.y, a.z) for a in ligand.atoms])
    return receptor_path, ligand_path, benchmark._pocket_from_ligand(ligand)

@pytest.mark.parametrize("case_id", ["1gpk", "3bgz", "3g0w"])
def test_real_pdb_structures_hbond_and_electrostatics(case_id, tmp_path):
    pytest.importorskip("betelgeuze_app.docking_protonation")
    complex_path = PDBBIND / case_id / f"{case_id}_complex.pdb"
    if not complex_path.is_file():
        pytest.skip(f"{case_id} public benchmark structure missing")
    case_dir = tmp_path / case_id
    case_dir.mkdir()
    receptor_path, ligand_path, pocket = _extract_case(complex_path, case_dir)
    out_dir = case_dir / "run"
    result = run_docking_pipeline(receptor_path, ligand_path, out_dir, pocket=pocket, top_k=1, refine=False)
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    score_terms = summary["ranking"][0]["score_terms"]
    assert abs(score_terms["electrostatics"]) > 1.0e-12
    # Stage 8 bond-order perception changes deterministic top-1 ranking, so
    # verify protonation-driven H-bond/electrostatic activation directly on
    # the crystallographic reference pose with the same prepared session.
    receptor = parse_pdb(receptor_path.read_text(encoding="utf-8"), source_id="receptor")
    ligand = parse_pdb(ligand_path.read_text(encoding="utf-8"), source_id="ligand")
    pocket_definition = build_pocket_definition(pocket, source="test_reference_pose")
    prepared_receptor, prepared_ligand, metadata = prepare_scoring_systems(
        receptor, ligand, pocket=pocket_definition
    )
    session = build_scoring_session(
        prepared_receptor, prepared_ligand, pocket_definition, charge_metadata=metadata
    )
    reference_terms = score_pose_coordinates(
        session, prepared_ligand.coordinates[0]
    )
    assert reference_terms["directional_hbond"] < 0.0
    assert abs(reference_terms["electrostatics"]) > 1.0e-12
