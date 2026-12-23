"""Step 4 Commit 1 regression tests: RDKit DG internal clash guard and p0 speed."""

from __future__ import annotations

import json
import math
import tempfile
import time
from pathlib import Path

import numpy as np
import pytest
import torch
from rdkit import Chem, RDLogger
from posebusters import PoseBusters

RDLogger.DisableLog("rdApp.*")

from betelgeuze_app.docking_pipeline import (
    _load_structure,
    _parse_pocket,
    _receptor_validity_roles,
    run_docking_pipeline,
)
from betelgeuze_app.docking_scoring import (
    MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
    crop_receptor_to_pocket,
    prepare_scoring_systems,
)
from betelgeuze_engine_v2.docking.p0_validity import diagnose_pose
from betelgeuze_engine_v2.docking.p0_validity.stereochemistry import (
    derive_stereochemistry_reference,
)
from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

HOLDOUT50 = Path("/tmp/betelgeuze_holdout50/manifest.json")
HOLDOUT100 = Path("/tmp/betelgeuze_holdout100/manifest.json")
REPRESENTATIVE = ("2xys", "3d4z", "3e92", "3b68", "3uex")


def _manifest_case(path: Path, pdb_id: str) -> dict:
    if not path.is_file():
        pytest.skip(f"manifest unavailable: {path}")
    manifest = json.loads(path.read_text())
    for case in manifest["cases"]:
        if case["pdb_id"] == pdb_id:
            return case
    pytest.skip(f"case {pdb_id} unavailable in {path}")


def _diagnose_components(case: dict) -> dict:
    receptor_original = _load_structure(Path(case["receptor_pdb"]), "receptor")
    ligand_original = _load_structure(Path(case["init_sdf"]), "ligand")
    orig_ligand = ligand_original.coordinates[0].to(torch.float64)
    orig_elements = [atom.element for atom in ligand_original.atoms]
    orig_bonds = tuple((bond.atom_i, bond.atom_j) for bond in ligand_original.bonds)
    pocket = _parse_pocket(case["pocket"], orig_ligand, orig_elements)
    receptor, _ligand, _meta = prepare_scoring_systems(
        receptor_original, ligand_original, pocket=pocket
    )
    receptor, _crop = crop_receptor_to_pocket(
        receptor,
        pocket,
        pair_cutoff_angstrom=MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
        margin_angstrom=4.0,
    )
    return {
        "ligand_original": ligand_original,
        "orig_ligand": orig_ligand,
        "orig_elements": orig_elements,
        "orig_bonds": orig_bonds,
        "receptor_coordinates": receptor.coordinates[0].to(torch.float64),
        "receptor_elements": [atom.element for atom in receptor.atoms],
        "receptor_roles": _receptor_validity_roles(receptor),
    }


def test_2wca_dg_internal_clash_pair_blocks_pose_with_explicit_reason() -> None:
    case = _manifest_case(HOLDOUT50, "2wca")
    comp = _diagnose_components(case)
    coords = comp["orig_ligand"].clone()
    # Reproduce the Stage 1 2wca N8-N12 heavy 1-4 clash (2.4857 A vs DG lb 3.6316 A).
    vector = coords[12] - coords[8]
    current = float(torch.linalg.vector_norm(vector).item())
    target = 2.4857
    coords[12] = coords[8] + vector * (target / current)
    ref_profile = derive_stereochemistry_reference(
        comp["ligand_original"], comp["orig_ligand"]
    )
    diagnostic = diagnose_pose(
        coords,
        comp["orig_elements"],
        comp["receptor_coordinates"],
        comp["receptor_elements"],
        receptor_roles=comp["receptor_roles"],
        bond_pairs=comp["orig_bonds"],
        algorithm="sparse",
        reference_ligand_system=comp["ligand_original"],
        reference_ligand_coordinates=comp["orig_ligand"],
        reference_stereochemistry_profile=ref_profile,
    )
    assert diagnostic.internal_dg_clash_checked is True
    assert diagnostic.internal_dg_clash_passed is False
    assert diagnostic.internal_dg_clash_pair_count >= 1
    assert diagnostic.internal_dg_min_bound_percent_error is not None
    assert diagnostic.internal_dg_min_bound_percent_error < -0.30
    assert diagnostic.internal_dg_min_bound_percent_error == pytest.approx(
        -0.3155, abs=1.0e-3
    )
    assert "internal_steric_clash" in diagnostic.blockers
    assert diagnostic.valid is False


def test_2wca_pipeline_rerun_promotes_top1_to_pb_chem_valid() -> None:
    case = _manifest_case(HOLDOUT50, "2wca")
    with tempfile.TemporaryDirectory(prefix="step4_2wca_") as td:
        td_path = Path(td)
        result = run_docking_pipeline(
            case["receptor_pdb"],
            case["init_sdf"],
            td_path,
            pocket=case["pocket"],
            top_k=5,
            refine=True,
            scorer_version="v2",
            scorer_v2_config=ScorerV2Config(),
            search_engine="ils",
            ils_exhaustiveness=16,
            ils_mc_steps=0,
            ils_n_polish=32,
            ils_thread_count=4,
            ils_grid_spacing=0.30,
        )
        assert result.get("status") == "ok"
        payload = json.loads(Path(result["top_poses_json_path"]).read_text())
        top1 = payload["poses"][0]
        assert top1["validity"]["valid"] is True
        assert top1["validity"]["internal_dg_clash_checked"] is True
        assert top1["validity"]["internal_dg_clash_passed"] is True
        assert "internal_steric_clash" not in top1["validity"]["blockers"]
        template = Chem.SDMolSupplier(
            str(case["init_sdf"]), removeHs=False, sanitize=False
        )[0]
        mol = Chem.Mol(template)
        conformer = mol.GetConformer()
        for index, xyz in enumerate(top1["coordinates"]):
            conformer.SetAtomPosition(
                index, (float(xyz[0]), float(xyz[1]), float(xyz[2]))
            )
        top1_sdf = td_path / "top1.sdf"
        writer = Chem.SDWriter(str(top1_sdf))
        writer.SetForceV3000(False)
        writer.write(mol)
        writer.close()
        busters = PoseBusters(config="redock")
        df = busters.bust(
            [str(top1_sdf)], case["crystal_sdf"], case["receptor_pdb"]
        )
        row = df.iloc[0]
        failures = [
            str(column)
            for column in df.columns
            if column != "rmsd_≤_2å" and not bool(row[column])
        ]
        assert failures == []


def test_representative_p0_validity_median_under_200ms() -> None:
    timings_ms: list[float] = []
    for pdb_id in REPRESENTATIVE:
        case = _manifest_case(HOLDOUT100, pdb_id)
        comp = _diagnose_components(case)
        ref_profile = derive_stereochemistry_reference(
            comp["ligand_original"], comp["orig_ligand"]
        )
        with tempfile.TemporaryDirectory(prefix=f"step4_speed_{pdb_id}_") as td:
            result = run_docking_pipeline(
                case["receptor_pdb"],
                case["init_sdf"],
                Path(td),
                pocket=case["pocket"],
                top_k=5,
                refine=True,
                scorer_version="v2",
                scorer_v2_config=ScorerV2Config(),
                search_engine="ils",
                ils_exhaustiveness=16,
                ils_mc_steps=0,
                ils_n_polish=32,
                ils_thread_count=4,
                ils_grid_spacing=0.30,
            )
            assert result.get("status") == "ok"
            payload = json.loads(
                Path(result["top_poses_json_path"]).read_text()
            )
            poses = payload.get("all_polished_poses", payload["poses"])
        n_atoms = int(comp["ligand_original"].atom_count)
        t0 = time.perf_counter()
        for pose in poses:
            coords = (
                torch.as_tensor(
                    pose["coordinates"], dtype=torch.float64, device="cpu"
                )[:n_atoms]
                .clone()
                .contiguous()
            )
            diagnostic = diagnose_pose(
                coords,
                comp["orig_elements"],
                comp["receptor_coordinates"],
                comp["receptor_elements"],
                receptor_roles=comp["receptor_roles"],
                bond_pairs=comp["orig_bonds"],
                algorithm="sparse",
                reference_ligand_system=comp["ligand_original"],
                reference_ligand_coordinates=comp["orig_ligand"],
                reference_stereochemistry_profile=ref_profile,
            )
            assert diagnostic.internal_dg_clash_checked is True
        timings_ms.append((time.perf_counter() - t0) * 1000.0)
    assert float(np.median(timings_ms)) <= 200.0, timings_ms
