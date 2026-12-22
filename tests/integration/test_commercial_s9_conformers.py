"""Stage 9 ligand conformer generation and multi-conformer coarse search tests."""

from __future__ import annotations

import builtins
import math
from pathlib import Path

import pytest
import torch

from betelgeuze_app.docking_conformers import generate_ligand_conformers
from betelgeuze_app.docking_pipeline import _parse_pocket
from betelgeuze_app.docking_prep import infer_ligand_bonds
from betelgeuze_app.docking_protonation import add_ligand_hydrogens
from betelgeuze_app.docking_scoring import prepare_scoring_systems
from betelgeuze_app.docking_search import (
    COARSE_CANDIDATE_COUNT,
    DIVERSITY_RMSD_ANGSTROM,
    generate_coarse_candidates,
    generate_coarse_to_fine_candidates,
)
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR = FIXTURES / "asg_heavy.pdb"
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


def _butane_sdf():
    return _sdf(
        [(-1.5, 0.0, 0.0, "C"), (-0.5, 1.0, 0.0, "C"),
         (0.5, -0.5, 0.2, "C"), (1.6, 0.4, -0.1, "C")],
        [(0, 1, 1), (1, 2, 1), (2, 3, 1)],
    )


def _load_benchmark_ligand(case_id: str, ligand_name: str, *, protonate: bool = True):
    path = BENCHMARK_DIR / case_id / f"{case_id}_complex.pdb"
    if not path.exists():
        pytest.skip(f"benchmark complex unavailable: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    ligand_lines, conect_lines, serials = [], [], set()
    for line in lines:
        if line[:6].strip() != "HETATM" or line[16] != " ":
            continue
        if line[17:20].strip() != ligand_name:
            continue
        ligand_lines.append(line)
        serials.add(int(line[6:11]))
    for line in lines:
        if line[:6].strip() != "CONECT":
            continue
        try:
            values = [int(value) for value in line[6:].split()]
        except ValueError:
            continue
        if values and values[0] in serials:
            targets = [value for value in values[1:] if value in serials]
            if targets:
                conect_lines.append(
                    "CONECT" + f"{values[0]:>5}" + "".join(f"{value:>5}" for value in targets)
                )
    ligand = parse_pdb(
        "\n".join(ligand_lines + conect_lines + ["END"]) + "\n",
        source_id=f"{case_id}_{ligand_name}",
    )
    ligand, _ = infer_ligand_bonds(ligand)
    if protonate:
        ligand, _ = add_ligand_hydrogens(ligand)
    return ligand


def _heavy_indices(system):
    return [
        index
        for index, atom in enumerate(system.atoms)
        if atom.element.strip().upper() not in {"H", "D"}
    ]


def _kabsch_rmsd(first, second, heavy):
    a = first[heavy].to(torch.float64)
    b = second[heavy].to(torch.float64)
    ac = a - a.mean(dim=0, keepdim=True)
    bc = b - b.mean(dim=0, keepdim=True)
    u, _, vh = torch.linalg.svd(ac.transpose(0, 1) @ bc)
    sign = -1.0 if float(torch.det(u @ vh).item()) < 0.0 else 1.0
    rotation = u @ torch.diag(torch.tensor([1.0, 1.0, sign], dtype=torch.float64)) @ vh
    aligned = ac @ rotation
    return float(torch.sqrt(((aligned - bc) ** 2).sum(dim=-1).mean()).item())


def _inplace_rmsd(first, second, heavy):
    delta = first[heavy] - second[heavy]
    return float(torch.sqrt((delta * delta).sum(dim=-1).mean()).item())


def _assert_pairwise_kabsch(conformers, heavy, threshold):
    for first in range(len(conformers)):
        for second in range(first + 1, len(conformers)):
            assert _kabsch_rmsd(conformers[first], conformers[second], heavy) >= threshold - 1.0e-9


@pytest.mark.parametrize(("case_id", "ligand_name"), [("3uo4", "0C0"), ("3g0w", "LGB")])
def test_real_ligand_conformers_preserve_input_order_and_diversity(case_id, ligand_name):
    ligand = _load_benchmark_ligand(case_id, ligand_name)
    input_coords = ligand.coordinates[0].detach().to(torch.float64).clone()
    original_atoms, original_bonds = ligand.atoms, ligand.bonds
    original_coords = ligand.coordinates.clone()
    heavy = _heavy_indices(ligand)

    conformers, meta = generate_ligand_conformers(
        ligand, max_conformers=8, seed=7, rmsd_threshold=0.5
    )

    assert ligand.atoms == original_atoms and ligand.bonds == original_bonds
    assert torch.equal(ligand.coordinates, original_coords)
    assert len(conformers) >= 4 and len(conformers) <= 8
    assert torch.equal(conformers[0], input_coords)
    assert meta["method"] == "rdkit_etkdgv3_mmff_or_uff"
    assert meta["rdkit_used"] is True and meta["fallback_reason"] == ""
    assert meta["optimizer"] in {"mmff", "uff"}
    assert meta["requested"] == 8 and meta["selected"] == len(conformers)
    assert meta["generated"] >= len(conformers)
    assert meta["atom_count"] == ligand.atom_count
    assert meta["heavy_atom_count"] == len(heavy)
    assert meta["seed"] == 7 and meta["rmsd_threshold"] == 0.5
    assert meta["scientifically_validated"] is False and meta["claim_safe"] is False
    assert meta["source"] == "input_ligand_connectivity_only"
    assert len(meta["energies"]) == len(conformers)
    assert all(math.isfinite(value) for value in meta["energies"])
    for conformer in conformers:
        assert conformer.dtype == torch.float64 and conformer.device.type == "cpu"
        assert tuple(conformer.shape) == (ligand.atom_count, 3)
        assert bool(torch.isfinite(conformer).all().item())
    _assert_pairwise_kabsch(conformers, heavy, 0.5)
    best_generated = min(
        _kabsch_rmsd(conformer, input_coords, heavy) for conformer in conformers[1:]
    )
    assert math.isfinite(best_generated) and best_generated < 4.0


def test_heavy_only_ligand_and_input_validation_are_graceful():
    ligand = _load_benchmark_ligand("3g0w", "LGB", protonate=False)
    input_coords = ligand.coordinates[0].detach().to(torch.float64).clone()
    conformers, meta = generate_ligand_conformers(
        ligand, max_conformers=4, seed=7, rmsd_threshold=0.5
    )
    assert len(conformers) >= 4
    assert torch.equal(conformers[0], input_coords)
    assert all(tuple(conf.shape) == (ligand.atom_count, 3) for conf in conformers)
    assert meta["atom_count"] == ligand.atom_count
    _assert_pairwise_kabsch(conformers, _heavy_indices(ligand), 0.5)

    single = parse_sdf_v2000(
        _sdf([(0.0, 0.0, 0.0, "C")], []), source_id="single_atom"
    )
    single_conformers, single_meta = generate_ligand_conformers(single)
    assert len(single_conformers) == 1
    assert torch.equal(single_conformers[0], single.coordinates[0].to(torch.float64))
    assert single_meta["selected"] == 1
    for kwargs in (
        {"max_conformers": 0},
        {"max_conformers": True},
        {"seed": 1.5},
        {"rmsd_threshold": 0.0},
    ):
        with pytest.raises(ValueError):
            generate_ligand_conformers(single, **kwargs)


def test_fallback_torsion_sweep_when_rdkit_import_fails(monkeypatch):
    ligand = _load_benchmark_ligand("3g0w", "LGB")
    input_coords = ligand.coordinates[0].detach().to(torch.float64).clone()
    real_import = builtins.__import__

    def blocked_import(name, *args, **kwargs):
        if name == "rdkit" or name.startswith("rdkit."):
            raise ImportError("blocked rdkit for fallback test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked_import)
    first, meta = generate_ligand_conformers(
        ligand, max_conformers=6, seed=11, rmsd_threshold=0.5
    )
    second, meta_again = generate_ligand_conformers(
        ligand, max_conformers=6, seed=11, rmsd_threshold=0.5
    )

    assert meta["method"] == "torsion_sweep_python_fallback"
    assert meta["rdkit_used"] is False and meta["optimizer"] == "none"
    assert "ImportError" in meta["fallback_reason"]
    assert meta["selected"] == len(first) and len(first) >= 2
    assert torch.equal(first[0], input_coords)
    assert len(first) == len(second)
    assert all(torch.equal(a, b) for a, b in zip(first, second))
    assert meta["scientifically_validated"] is False and meta["claim_safe"] is False
    assert meta["source"] == "input_ligand_connectivity_only"
    assert meta_again["selected"] == meta["selected"]
    _assert_pairwise_kabsch(first, _heavy_indices(ligand), 0.5)


def test_multi_conformer_coarse_search_budget_diversity_and_compatibility():
    receptor = parse_pdb(RECEPTOR.read_text(encoding="utf-8"), source_id="r")
    ligand = parse_sdf_v2000(_butane_sdf(), source_id="butane")
    receptor, ligand, _ = prepare_scoring_systems(receptor, ligand)
    receptor_coords = receptor.coordinates[0].to(torch.float64)
    receptor_elements = [atom.element for atom in receptor.atoms]
    ligand_coords = ligand.coordinates[0].to(torch.float64)
    ligand_elements = [atom.element for atom in ligand.atoms]
    pocket = _parse_pocket(None, ligand_coords, ligand_elements)
    conformers, _ = generate_ligand_conformers(
        ligand, max_conformers=3, seed=7, rmsd_threshold=0.5
    )
    assert len(conformers) >= 2
    kwargs = dict(
        receptor_coordinates=receptor_coords,
        receptor_elements=receptor_elements,
        ligand_coordinates=ligand_coords,
        ligand_elements=ligand_elements,
        pocket=pocket,
        seed=7,
    )

    result = generate_coarse_to_fine_candidates(
        conformer_coordinates=conformers, **kwargs
    )
    repeat = generate_coarse_to_fine_candidates(
        conformer_coordinates=conformers, **kwargs
    )
    assert 2048 <= result.coarse_candidate_count <= 3072
    assert result.coarse_budget == result.coarse_candidate_count
    assert result.coarse_scored_count == result.coarse_candidate_count
    assert result.coarse_failure_count == 0
    assert 96 <= result.fine_candidate_count <= 128
    assert result.diverse_candidate_count == result.fine_candidate_count
    assert len(result.candidates) == result.fine_candidate_count
    assert result.conformer_count == len(conformers)
    assert result.conformer_indices == tuple(range(len(conformers)))
    assert result.conformers_used == len(conformers)
    assert result.diversity_fallback_used is False
    assert result.diversity_threshold_applied == DIVERSITY_RMSD_ANGSTROM
    assert result.scene_fingerprint_sha256 == repeat.scene_fingerprint_sha256
    assert result.coarse_elapsed_sec < 10.0
    assert result.timings_sec["coarse_scoring"] < 5.0
    assert result.to_dict()["conformer_count"] == len(conformers)
    assert result.to_dict()["conformer_indices"] == list(range(len(conformers)))
    assert len({item.candidate_id for item in result.candidates}) == len(result.candidates)
    assert len({item.conformer_index for item in result.candidates}) >= 2
    heavy = [i for i, element in enumerate(ligand_elements) if element.upper() not in {"H", "D"}]
    for index, (candidate, repeated) in enumerate(
        zip(result.candidates, repeat.candidates, strict=True)
    ):
        assert torch.equal(candidate.coordinates, repeated.coordinates)
        assert candidate.candidate_id == repeated.candidate_id
        assert candidate.coarse_score == pytest.approx(repeated.coarse_score)
        assert candidate.conformer_index in range(len(conformers))
        assert tuple(candidate.coordinates.shape) == (ligand.atom_count, 3)
        for other in range(index + 1, len(result.candidates)):
            rmsd = _inplace_rmsd(
                candidate.coordinates,
                result.candidates[other].coordinates,
                heavy,
            )
            assert rmsd >= DIVERSITY_RMSD_ANGSTROM - 1.0e-9

    single = generate_coarse_to_fine_candidates(**kwargs)
    assert single.coarse_candidate_count == COARSE_CANDIDATE_COUNT
    assert single.fine_candidate_count == 64 and len(single.candidates) == 64
    assert single.conformer_count == 1
    single_one = generate_coarse_to_fine_candidates(
        conformer_coordinates=[conformers[0]], **kwargs
    )
    assert single_one.fine_candidate_count == 64
    assert single_one.conformer_count == 1
    explicit = generate_coarse_candidates(
        conformer_coordinates=conformers, fine_candidate_count=128, **kwargs
    )
    assert explicit.fine_candidate_count == 128
