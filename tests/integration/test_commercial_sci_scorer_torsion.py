"""Integration tests for chemistry scorer v1 wiring and ligand torsion detection."""

from __future__ import annotations

import json
import math
from pathlib import Path
import re

import pytest
import torch

from betelgeuze_app.docking_pipeline import run_docking_pipeline
from betelgeuze_app.docking_scoring import (
    CHARGE_METHOD_ID,
    SCORER_BACKEND_ID,
    SCORER_SCORE_UNITS,
    build_chemistry_objective,
    build_pocket_definition,
    build_scoring_session,
    prepare_scoring_systems,
    score_pose_coordinates,
)
from betelgeuze_app.docking_torsions import detect_ligand_rotors, ring_bond_pairs
from betelgeuze_engine_v2.docking.p0_refinement import P0RigidTorsionModel
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR = FIXTURES / "asg_heavy.pdb"
LIGAND = FIXTURES / "ethanol_explicit.sdf"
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
REQUIRED_TERM_KEYS = (
    *CORE_TERMS,
    "total_score",
    "vdw",
    "steric_vdw",
    "polar_electrostatic",
    "hbond",
    "hydrophobic",
    "internal_clash",
    "hbond_count",
    "hydrophobic_contact_count",
    "buried_polar_count",
)


def _butane_sdf() -> str:
    return "\n".join(
        [
            "butane",
            "  test",
            "",
            "  4  3  0  0  0  0  0  0  0  0999 V2000",
            "   -1.5000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "   -0.5000    1.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "    0.5000   -0.5000    0.2000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "    1.6000    0.4000   -0.1000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "  1  2  1  0",
            "  2  3  1  0",
            "  3  4  1  0",
            "M  END",
            "$$$$",
            "",
        ]
    )


def _cyclohexane_sdf() -> str:
    return "\n".join(
        [
            "cyclohexane",
            "  test",
            "",
            "  6  6  0  0  0  0  0  0  0  0999 V2000",
            "    1.4000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "    0.7000    1.2124    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "   -0.7000    1.2124    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "   -1.4000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "   -0.7000   -1.2124    0.2000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "    0.7000   -1.2124   -0.2000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "  1  2  1  0",
            "  2  3  1  0",
            "  3  4  1  0",
            "  4  5  1  0",
            "  5  6  1  0",
            "  6  1  1  0",
            "M  END",
            "$$$$",
            "",
        ]
    )


def test_rotor_detection_builds_valid_model_and_skips_ring_bonds() -> None:
    butane = parse_sdf_v2000(_butane_sdf(), source_id="butane")
    rotors = detect_ligand_rotors(butane)
    assert len(rotors) >= 1
    model = P0RigidTorsionModel(
        base_coordinates=butane.coordinates[0].to(torch.float64), rotors=rotors
    )
    assert model.rotor_count == len(rotors)
    moving_union: set[int] = set()
    axis_union: set[int] = set()
    for rotor in rotors:
        assert rotor.moving_atoms
        moving_set = set(rotor.moving_atoms)
        assert rotor.axis_atom_a not in moving_set
        assert rotor.axis_atom_b not in moving_set
        assert not (moving_set & moving_union)
        assert rotor.axis_atom_a not in moving_union
        assert rotor.axis_atom_b not in moving_union
        assert not (moving_set & axis_union)
        moving_union.update(moving_set)
        axis_union.update((rotor.axis_atom_a, rotor.axis_atom_b))

    cyclohexane = parse_sdf_v2000(_cyclohexane_sdf(), source_id="cyclohexane")
    ring_bonds = set(ring_bond_pairs(cyclohexane))
    assert len(ring_bonds) == 6
    ring_rotors = detect_ligand_rotors(cyclohexane)
    assert ring_rotors == ()
    for rotor in ring_rotors:
        pair = tuple(sorted((rotor.axis_atom_a, rotor.axis_atom_b)))
        assert pair not in ring_bonds


def test_proxy_charges_and_scorer_v1_terms_decomposition() -> None:
    receptor = parse_pdb(RECEPTOR.read_text(encoding="utf-8"), source_id=str(RECEPTOR))
    ligand = parse_sdf_v2000(LIGAND.read_text(encoding="utf-8"), source_id=str(LIGAND))
    assert all(atom.partial_charge_e is None for atom in receptor.atoms)
    assert all(atom.partial_charge_e is None for atom in ligand.atoms)
    charged_receptor, charged_ligand, charge_metadata = prepare_scoring_systems(
        receptor, ligand
    )
    assert all(atom.partial_charge_e is None for atom in receptor.atoms)
    assert all(atom.partial_charge_e is None for atom in ligand.atoms)
    assert charge_metadata["method_id"] == CHARGE_METHOD_ID
    assert charge_metadata["scientifically_validated"] is False
    assert charge_metadata["claim_safe"] is False
    for system, expected_sum in (
        (charged_receptor, sum(a.formal_charge for a in charged_receptor.atoms)),
        (charged_ligand, sum(a.formal_charge for a in charged_ligand.atoms)),
    ):
        charges = [atom.partial_charge_e for atom in system.atoms]
        assert all(value is not None and math.isfinite(value) for value in charges)
        assert math.isclose(
            math.fsum(charges), float(expected_sum), rel_tol=0.0, abs_tol=1.0e-8
        )

    pocket = build_pocket_definition(
        {"center": [-4.0, 2.0, 0.0], "size": [10.0, 8.0, 8.0]}
    )
    session = build_scoring_session(
        charged_receptor,
        charged_ligand,
        pocket,
        charge_metadata=charge_metadata,
    )
    assert session.scorer.validated_for_docking_ranking is False
    assert session.scorer.qualification_document()["claim_safe"] is False
    assert SCORER_BACKEND_ID == "betelgeuze_engine_v2.docking.scorer_v1"
    assert SCORER_SCORE_UNITS == "betelgeuze.engine_v2_chemistry_pose_scorer/1.0.0"

    terms = score_pose_coordinates(
        session,
        charged_ligand.coordinates[0],
        proposal_index=0,
        seed=7,
    )
    for key in REQUIRED_TERM_KEYS:
        assert key in terms
    with_float = [key for key in REQUIRED_TERM_KEYS if not key.endswith("_count")]
    assert all(math.isfinite(terms[key]) for key in with_float)
    for key in ("hbond_count", "hydrophobic_contact_count", "buried_polar_count"):
        assert type(terms[key]) is int and terms[key] >= 0
    core_sum = math.fsum(float(terms[key]) for key in CORE_TERMS)
    assert math.isclose(
        float(terms["total_score"]), core_sum, rel_tol=0.0, abs_tol=1.0e-8
    )
    assert terms["vdw"] == terms["typed_vdw"]
    assert terms["steric_vdw"] == terms["typed_vdw"]
    assert terms["polar_electrostatic"] == terms["electrostatics"]
    assert terms["hbond"] == terms["directional_hbond"]
    assert terms["hydrophobic"] == terms["hydrophobic_contact"]
    assert terms["internal_clash"] == terms["ligand_strain"]

    objective = build_chemistry_objective(session)
    sample = objective(charged_ligand.coordinates[0].clone())
    assert math.isfinite(sample.value)
    assert tuple(sample.gradient.shape) == (charged_ligand.atom_count, 3)
    assert bool(torch.isfinite(sample.gradient).all().item())


def test_pipeline_with_rotatable_ligand_uses_scorer_v1_and_refinement(
    tmp_path: Path,
) -> None:
    ligand_path = tmp_path / "butane.sdf"
    ligand_path.write_text(_butane_sdf(), encoding="utf-8")
    out_dir = tmp_path / "run"
    result = run_docking_pipeline(RECEPTOR, ligand_path, out_dir, top_k=2, refine=True)
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["status"] == "ok"
    assert summary["claim_safe"] is False
    assert "uncalibrated" in summary["claim_safe_reason"].lower()
    assert "proxy" in summary["claim_safe_reason"].lower()
    assert "affinity" in summary["claim_safe_reason"].lower()
    assert summary["backend"]["scoring"] == SCORER_BACKEND_ID
    assert summary["score_units"] == SCORER_SCORE_UNITS
    assert summary["rotor_count"] >= 1
    assert len(summary["rotors_detected"]) >= 1

    ranking = summary["ranking"]
    assert len(ranking) == 2
    scores = [pose["score"] for pose in ranking]
    assert scores == sorted(scores)
    assert [pose["rank"] for pose in ranking] == [1, 2]
    for pose in ranking:
        assert pose["rotor_count"] >= 1
        assert pose["score_units"] == SCORER_SCORE_UNITS
        for key in REQUIRED_TERM_KEYS:
            assert key in pose["score_terms"]
        core_sum = math.fsum(float(pose["score_terms"][key]) for key in CORE_TERMS)
        assert pose["score_terms"]["total_score"] == pytest.approx(core_sum)
        assert pose["score"] == pytest.approx(pose["score_terms"]["total_score"])
        refinement = pose["refinement"]
        assert refinement is not None
        for key in (
            "status",
            "termination_reason",
            "converged",
            "initial_objective",
            "final_objective",
            "accepted_iterations",
            "objective_evaluation_count",
            "rollback_applied",
            "scientific_blockers",
        ):
            assert key in refinement
        assert refinement["status"] != "failed"
        assert refinement["accepted_iterations"] >= 1
        assert refinement["objective_evaluation_count"] >= 1
        assert pose["validity"]["complete"] is True

    poses = json.loads((out_dir / "top_poses.json").read_text(encoding="utf-8"))
    assert poses["pose_count"] == 2
    assert poses["poses"][0]["candidate_id"] == ranking[0]["candidate_id"]
    assert poses["poses"][0]["score"] == pytest.approx(ranking[0]["score"])
    for pose in poses["poses"]:
        assert len(pose["coordinates"]) == 4
        assert pose["rotor_count"] >= 1

    pdb_lines = (out_dir / "top_poses.pdb").read_text(encoding="utf-8").splitlines()
    assert sum(1 for line in pdb_lines if line.startswith("MODEL")) == 2
    assert sum(1 for line in pdb_lines if line == "ENDMDL") == 2
    assert sum(1 for line in pdb_lines if line.startswith("HETATM")) == 2 * 4
    for position, line in enumerate(pdb_lines):
        if not line.startswith("MODEL"):
            continue
        assert re.fullmatch(r"MODEL     \s*\d+", line), line
        assert "RANK" not in line and "SCORE" not in line
        following = pdb_lines[position + 1]
        assert following.startswith("REMARK")
        assert "RANK" in following and "SCORE" in following
