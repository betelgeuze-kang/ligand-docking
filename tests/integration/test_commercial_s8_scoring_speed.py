"""Stage 8: pocket-cropped scoring equivalence, physical weights, and speed."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
import torch

from betelgeuze_app import redocking_benchmark as benchmark
from betelgeuze_app.docking_pipeline import run_docking_pipeline
from betelgeuze_app.docking_scoring import (
    DEFAULT_DIRECTIONAL_HBOND_WEIGHT,
    DEFAULT_ELECTROSTATICS_WEIGHT,
    build_chemistry_objective,
    build_pocket_definition,
    build_scoring_session,
    crop_receptor_to_pocket,
    prepare_scoring_systems,
    score_pose_coordinates,
)
from betelgeuze_engine_v2.io import parse_pdb

ROOT = Path(__file__).resolve().parents[2]
PDBBIND = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/"
    "pdbbind_casf_pose_affinity"
)
CASE = PDBBIND / "1gpk" / "1gpk_complex.pdb"
CORE_TERMS = (
    "typed_vdw",
    "electrostatics",
    "directional_hbond",
    "hydrophobic_contact",
    "desolvation_proxy",
    "torsion_energy",
    "ligand_strain",
    "weak_pocket_prior",
)


@pytest.fixture(scope="module")
def real_1gpk(tmp_path_factory):
    if not CASE.is_file():
        pytest.skip("1gpk public benchmark structure missing")
    root = tmp_path_factory.mktemp("s8_1gpk")
    atom_atoms, het_atoms, conect_lines = benchmark._parse_complex_pdb(CASE)
    ligand_model = benchmark._select_ligand(het_atoms, conect_lines)
    receptor_path = root / "receptor.pdb"
    ligand_path = root / "input_ligand.pdb"
    benchmark._write_receptor(receptor_path, atom_atoms)
    benchmark._write_ligand_pdb(
        ligand_path,
        ligand_model,
        [(a.x, a.y, a.z) for a in ligand_model.atoms],
    )
    pocket = benchmark._pocket_from_ligand(ligand_model)
    receptor_original = parse_pdb(
        receptor_path.read_text(encoding="utf-8"), source_id="1gpk_receptor"
    )
    ligand_original = parse_pdb(
        ligand_path.read_text(encoding="utf-8"), source_id="1gpk_hup"
    )
    charged_receptor, charged_ligand, charge_metadata = prepare_scoring_systems(
        receptor_original, ligand_original, pocket=pocket
    )
    pocket_definition = build_pocket_definition(
        pocket, source="1gpk_hup_bbox"
    )
    return {
        "root": root,
        "receptor_path": receptor_path,
        "ligand_path": ligand_path,
        "pocket": pocket,
        "pocket_definition": pocket_definition,
        "receptor_original": receptor_original,
        "ligand_original": ligand_original,
        "charged_receptor": charged_receptor,
        "charged_ligand": charged_ligand,
        "charge_metadata": charge_metadata,
    }


def test_crop_helper_complete_residues_fields_immutability_and_idempotence(
    real_1gpk,
) -> None:
    full = real_1gpk["charged_receptor"]
    pdef = real_1gpk["pocket_definition"]
    atoms_before = full.atoms
    residues_before = full.residues
    coords_before = full.coordinates.clone()
    meta_before = dict(full.metadata)
    cropped, info = crop_receptor_to_pocket(full, pdef)

    required = {
        "original_atom_count",
        "cropped_atom_count",
        "original_residue_count",
        "cropped_residue_count",
        "crop_radius_angstrom",
        "pair_cutoff_angstrom",
        "margin_angstrom",
        "residue_criterion",
        "chemically_validated",
        "claim_safe",
    }
    assert required <= set(info)
    assert info["original_atom_count"] == full.atom_count
    assert info["cropped_atom_count"] == cropped.atom_count < full.atom_count
    assert info["original_residue_count"] == len(full.residues)
    assert info["cropped_residue_count"] == len(cropped.residues) < len(full.residues)
    half_diagonal = 0.5 * math.sqrt(
        sum(value * value for value in real_1gpk["pocket"]["size"])
    )
    assert info["crop_radius_angstrom"] == pytest.approx(half_diagonal + 8.0 + 4.0)
    assert info["pair_cutoff_angstrom"] == 8.0
    assert info["margin_angstrom"] == 4.0
    assert info["residue_criterion"] == (
        "complete_residues_any_atom_within_crop_radius"
    )
    assert info["chemically_validated"] is False and info["claim_safe"] is False

    # Input is immutable and all cropped atoms keep their source fields.
    assert full.atoms == atoms_before and full.residues == residues_before
    assert torch.equal(full.coordinates, coords_before)
    assert dict(full.metadata) == meta_before
    source_by_coord = {}
    for index, atom in enumerate(full.atoms):
        key = (
            atom.name,
            atom.element,
            tuple(round(float(v), 6) for v in full.coordinates[0, index].tolist()),
        )
        source_by_coord[key] = atom
    for index, atom in enumerate(cropped.atoms):
        key = (
            atom.name,
            atom.element,
            tuple(round(float(v), 6) for v in cropped.coordinates[0, index].tolist()),
        )
        source = source_by_coord[key]
        assert atom.partial_charge_e == source.partial_charge_e
        assert atom.formal_charge == source.formal_charge
        assert atom.aromatic == source.aromatic
        assert atom.metadata == source.metadata
    assert len(cropped.residues) <= len(full.residues)
    assert all(residue.atom_indices for residue in cropped.residues)
    seen = set()
    for residue in cropped.residues:
        assert residue.index == len(seen)
        seen.add(residue.index)
        for atom_index in residue.atom_indices:
            assert cropped.atoms[atom_index].residue_index == residue.index
    for bond in cropped.bonds:
        assert 0 <= bond.atom_i < bond.atom_j < cropped.atom_count
    assert [bond.index for bond in cropped.bonds] == list(range(len(cropped.bonds)))

    # Mapping forms (center+size and box_low/box_high) agree, and repeated
    # cropping is an idempotent no-op.
    center = real_1gpk["pocket"]["center"]
    size = real_1gpk["pocket"]["size"]
    box = {
        "center": center,
        "size": size,
        "box_low": [center[i] - 0.5 * size[i] for i in range(3)],
        "box_high": [center[i] + 0.5 * size[i] for i in range(3)],
    }
    cropped_map, info_map = crop_receptor_to_pocket(full, box)
    high_only = {"box_low": box["box_low"], "box_high": box["box_high"]}
    cropped_high, info_high = crop_receptor_to_pocket(full, high_only)
    assert cropped_map.atom_count == cropped_high.atom_count == cropped.atom_count
    assert info_map["crop_radius_angstrom"] == pytest.approx(
        info_high["crop_radius_angstrom"]
    )
    again, again_info = crop_receptor_to_pocket(cropped, pdef)
    assert again.atom_count == cropped.atom_count
    assert again_info["original_atom_count"] == cropped.atom_count
    assert torch.equal(again.coordinates, cropped.coordinates)
    assert [a.partial_charge_e for a in again.atoms] == [
        a.partial_charge_e for a in cropped.atoms
    ]


def test_cropped_session_terms_match_full_session_and_config(real_1gpk) -> None:
    full = real_1gpk["charged_receptor"]
    ligand = real_1gpk["charged_ligand"]
    pdef = real_1gpk["pocket_definition"]
    metadata = real_1gpk["charge_metadata"]
    full_session = build_scoring_session(
        full,
        ligand,
        pdef,
        charge_metadata=metadata,
        crop_receptor=False,
    )
    cropped, info = crop_receptor_to_pocket(full, pdef)
    cropped_session = build_scoring_session(
        cropped, ligand, pdef, charge_metadata=metadata
    )
    internal_session = build_scoring_session(
        full, ligand, pdef, charge_metadata=metadata
    )
    assert full_session.receptor_system.atom_count == full.atom_count
    assert cropped_session.receptor_system.atom_count == info["cropped_atom_count"]
    assert internal_session.receptor_system.atom_count == info["cropped_atom_count"]
    assert cropped_session.receptor_crop == info

    coordinates = ligand.coordinates[0]
    full_terms = score_pose_coordinates(full_session, coordinates)
    cropped_terms = score_pose_coordinates(cropped_session, coordinates)
    internal_terms = score_pose_coordinates(internal_session, coordinates)
    for name in (*CORE_TERMS, "total_score"):
        assert abs(float(full_terms[name]) - float(cropped_terms[name])) < 1.0e-6
        assert abs(float(full_terms[name]) - float(internal_terms[name])) < 1.0e-6
    for name in (
        "hbond_count",
        "hydrophobic_contact_count",
        "buried_polar_count",
        "receptor_candidate_pair_count",
        "ligand_pair_count",
    ):
        assert full_terms[name] == cropped_terms[name] == internal_terms[name]

    config = cropped_session.scorer.config
    assert config.electrostatics_weight == pytest.approx(
        DEFAULT_ELECTROSTATICS_WEIGHT
    )
    assert config.directional_hbond_weight == pytest.approx(
        DEFAULT_DIRECTIONAL_HBOND_WEIGHT
    )
    assert 20.0 <= config.electrostatics_weight <= 100.0
    assert config.directional_hbond_weight >= 2.0
    assert config.hbond_distance_max_angstrom == pytest.approx(3.5)
    assert cropped_session.charge_metadata["scorer_config"][
        "electrostatics_weight"
    ] == pytest.approx(config.electrostatics_weight)
    assert abs(float(cropped_terms["electrostatics"])) >= 0.05
    assert float(cropped_terms["directional_hbond"]) < 0.0
    assert cropped_session.scorer.qualification_document()["claim_safe"] is False

    objective = build_chemistry_objective(cropped_session)
    sample = objective(coordinates.clone())
    assert math.isfinite(sample.value)
    assert tuple(sample.gradient.shape) == (ligand.atom_count, 3)
    assert bool(torch.isfinite(sample.gradient).all().item())
    assert float(torch.linalg.vector_norm(sample.gradient)) > 0.0


def test_pipeline_uses_crop_preserves_full_receptor_output_and_speed(
    real_1gpk, tmp_path
) -> None:
    out_dir = tmp_path / "run"
    result = run_docking_pipeline(
        real_1gpk["receptor_path"],
        real_1gpk["ligand_path"],
        out_dir,
        pocket=real_1gpk["pocket"],
        top_k=1,
        refine=False,
    )
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    crop = summary["receptor_crop"]
    assert crop["cropped_atom_count"] < crop["original_atom_count"]
    assert summary["counts"]["receptor_atoms"] == real_1gpk["receptor_original"].atom_count
    assert summary["counts"]["protonated_receptor_atoms"] == crop["original_atom_count"]
    assert summary["counts"]["scoring_receptor_atoms"] == crop["cropped_atom_count"]
    assert summary["scoring"]["receptor_crop"] == crop
    scoring_config = summary["scoring"]["config"]
    assert scoring_config["electrostatics_weight"] == pytest.approx(
        DEFAULT_ELECTROSTATICS_WEIGHT
    )
    assert scoring_config["electrostatics_weight"] >= 20.0
    assert scoring_config["directional_hbond_weight"] == pytest.approx(
        DEFAULT_DIRECTIONAL_HBOND_WEIGHT
    )
    assert scoring_config["claim_safe"] is False
    assert summary["claim_safe"] is False
    top = summary["ranking"][0]
    terms = top["score_terms"]
    assert abs(float(terms["electrostatics"])) >= 0.05
    assert math.isfinite(float(terms["total_score"]))
    assert terms["total_score"] == pytest.approx(top["score"])
    assert summary["timings_sec"]["receptor_crop"] >= 0.0
    # Generous public-structure speed bound; Stage 7 real case was 18-47s.
    assert float(result["elapsed_sec"]) < 20.0

    poses = json.loads((out_dir / "top_poses.json").read_text(encoding="utf-8"))
    assert len(poses["ligand_atoms"]) == real_1gpk["ligand_original"].atom_count
    assert len(poses["poses"][0]["coordinates"]) == real_1gpk["ligand_original"].atom_count
    pdb_text = (out_dir / "top_poses.pdb").read_text(encoding="utf-8")
    assert pdb_text.count("MODEL") == 1 and pdb_text.count("HETATM") == real_1gpk[
        "ligand_original"
    ].atom_count
    assert sum(1 for line in pdb_text.splitlines() if line.startswith("ATOM")) == (
        real_1gpk["receptor_original"].atom_count
    )
