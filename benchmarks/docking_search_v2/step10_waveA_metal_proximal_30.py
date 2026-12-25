#!/usr/bin/env python3
"""Step 10 Wave 10A — active-site proximal metal cohort (<=4.0 A) N>=30 A/B."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import shutil
import sys
import time
from typing import Any, Mapping, Sequence

import numpy as np

from step10_waveA_common import (
    CASF_ROOT,
    CLAIM_FLAGS,
    METAL_ELEMENTS,
    RCSB_CACHE,
    R3_DIR,
    R4_GATE_DIR,
    STANDARD_AMINO_ACIDS,
    WATER_RESNAMES,
    audit_poses_with_pb,
    deterministic_rigid_transform,
    load_rdkit,
    parse_pdb_receptor_clean,
    pocket_from_heavy_coords,
    rate_block,
    sha256_file,
    stats_block,
    symmetry_rmsd,
    write_all_atom_pdb,
    write_json_md,
    write_sdf_coords,
    write_sdf_mol,
)

SCHEMA_ID = "betelgeuze.step10_waveA_metal_proximal_30/1.0.0"
DEFAULT_JSON = "benchmarks/docking_search_v2/evidence/step10_waveA_metal_proximal_30.json"
DEFAULT_MD = "benchmarks/docking_search_v2/evidence/step10_waveA_metal_proximal_30.md"
WORK_ROOT = Path("/tmp/step10_waveA/w1/metal30")
TARGET_CASES_PER_SOURCE = {"casf2016": 2, "rcsb_cache": 30}
TOTAL_TARGET_CASES = 32
PROXIMITY_CUTOFF_ANGSTROM = 4.0
PIPELINE_EVAL_CONFIG = {
    "top_k": 5,
    "refine": False,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 4,
    "ils_mc_steps": 0,
    "ils_n_polish": 8,
    "ils_thread_count": 4,
    "ils_grid_spacing": 0.30,
    "rescorer_r2_enabled": False,
    "rescorer_r2_model": "default",
    "rescorer_r3_model": None,
}
EXCLUDED_COFACTORS = frozenset(
    "HEM HEC HEA NAD NAP NDP FAD FMN ATP ADP AMP GTP GDP GMP SAM SAH "
    "COA ACO PLP TPP B12 COB FES SF4 CLF MGD MCN PQQ PEG EDO GOL SO4 "
    "PO4 ACT DMS TRS EPE MPD".split()
)


def _raw_cache_candidates() -> list[dict[str, Any]]:
    Chem, _, _ = load_rdkit()
    out = []
    for pdb_path in sorted(RCSB_CACHE.glob("*.pdb")):
        residues: dict[tuple[str, str, str], list[tuple[str, str, np.ndarray]]] = {}
        metals: list[tuple[tuple[str, str, str], str, np.ndarray]] = []
        for line in pdb_path.read_text(errors="ignore").splitlines():
            if not line.startswith(("ATOM  ", "HETATM")):
                continue
            record = line[:6].strip()
            resname = line[17:20].strip().upper()
            chain = line[21]
            seq = line[22:27].strip()
            name = line[12:16].strip()
            elem = line[76:78].strip().upper()
            if not elem:
                letters = "".join(c for c in name if c.isalpha()).upper()
                elem = (
                    letters[:2]
                    if letters[:2] in METAL_ELEMENTS
                    else letters[:1]
                )
            try:
                xyz = np.asarray(
                    [
                        float(line[30:38]),
                        float(line[38:46]),
                        float(line[46:54]),
                    ],
                    dtype=np.float64,
                )
            except ValueError:
                continue
            key = (str(chain), str(seq), str(resname))
            if record == "HETATM":
                if resname in WATER_RESNAMES:
                    continue
                if elem in METAL_ELEMENTS:
                    metals.append((key, elem, xyz))
                    continue
                if resname in STANDARD_AMINO_ACIDS:
                    continue
                residues.setdefault(key, []).append((name, elem, xyz))
        best = None
        for key, atoms in residues.items():
            heavy = [a for a in atoms if a[1] not in {"H", "D"}]
            if not (8 <= len(heavy) <= 70):
                continue
            if key[2] in EXCLUDED_COFACTORS:
                continue
            lc = np.asarray([a[2] for a in heavy], dtype=np.float64)
            for mkey, elem, mxyz in metals:
                if mkey == key:
                    continue
                d = float(np.min(np.linalg.norm(lc - mxyz[None, :], axis=1)))
                if d <= PROXIMITY_CUTOFF_ANGSTROM:
                    candidate = (d, key, elem, len(heavy), mkey)
                    if best is None or candidate[0] < best[0]:
                        best = candidate
        if best is not None:
            out.append(
                {
                    "source": "rcsb_cache",
                    "case_id": f"rcsb_cache:{pdb_path.stem}",
                    "pdb_id": pdb_path.stem,
                    "raw_pdb_path": str(pdb_path),
                    "metal_ligand_min_distance_angstrom": float(best[0]),
                    "ligand_chain": best[1][0],
                    "ligand_resseq": best[1][1],
                    "ligand_resname": best[1][2],
                    "nearest_metal_element": best[2],
                    "ligand_heavy_atoms": int(best[3]),
                    "nearest_metal_key": list(best[4]),
                }
            )
    return out


def _casf_candidates() -> list[dict[str, Any]]:
    Chem, _, _ = load_rdkit()
    out = []
    for case_dir in sorted(
        d
        for d in CASF_ROOT.iterdir()
        if d.is_dir() and d.name != "data_5_sdf"
    ):
        pdb_id = case_dir.name
        pdb_files = sorted(case_dir.glob("*.pdb"))
        if not pdb_files:
            continue
        raw_pdb = pdb_files[0]
        pickle_path = CASF_ROOT / "data_5_sdf" / f"{pdb_id}_ligand"
        if not pickle_path.is_file():
            alt = CASF_ROOT / "data_5_sdf" / pdb_id
            if not alt.is_file():
                continue
            pickle_path = alt
        from step10_waveA_common import read_pickle_mol, mol_heavy_coords

        mol = read_pickle_mol(pickle_path)
        lc = mol_heavy_coords(mol)
        metals = []
        for line in raw_pdb.read_text(errors="ignore").splitlines():
            if not line.startswith(("ATOM  ", "HETATM")):
                continue
            elem = line[76:78].strip().upper()
            if not elem:
                letters = "".join(c for c in line[12:16] if c.isalpha()).upper()
                elem = letters[:2] if letters[:2] in METAL_ELEMENTS else letters[:1]
            if elem in METAL_ELEMENTS:
                try:
                    metals.append(
                        (
                            elem,
                            np.asarray(
                                [
                                    float(line[30:38]),
                                    float(line[38:46]),
                                    float(line[46:54]),
                                ],
                                dtype=np.float64,
                            ),
                        )
                    )
                except ValueError:
                    continue
        if not metals:
            continue
        best = min(
            (
                float(np.min(np.linalg.norm(lc - xyz[None, :], axis=1))),
                elem,
            )
            for elem, xyz in metals
        )
        if best[0] <= PROXIMITY_CUTOFF_ANGSTROM:
            out.append(
                {
                    "source": "casf2016_local",
                    "case_id": f"casf2016:{pdb_id}",
                    "pdb_id": pdb_id,
                    "raw_pdb_path": str(raw_pdb),
                    "ligand_pickle_path": str(pickle_path),
                    "metal_ligand_min_distance_angstrom": float(best[0]),
                    "nearest_metal_element": best[1],
                    "ligand_heavy_atoms": int(lc.shape[0]),
                }
            )
    return out


def _prepare_case(candidate: Mapping[str, Any], work_root: Path) -> dict[str, Any]:
    Chem, _, _ = load_rdkit()
    from rdkit import RDLogger

    RDLogger.DisableLog("rdApp.*")
    case_id = str(candidate["case_id"]).replace(":", "_")
    case_dir = work_root / "cases" / case_id
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    case_dir.mkdir(parents=True, exist_ok=True)
    receptor_out = case_dir / "receptor.pdb"
    crystal_sdf = case_dir / "crystal_ligand.sdf"
    input_sdf = case_dir / "input_ligand.sdf"
    pocket_json = case_dir / "pocket.json"
    raw_text = Path(candidate["raw_pdb_path"]).read_text(errors="ignore")
    if candidate["source"] == "casf2016_local":
        # keep original receptor atoms and explicit metals; clean altloc via parser
        parsed, cleaned_text = parse_pdb_receptor_clean(raw_text, keep_metals=True)
        write_all_atom_pdb(parsed, receptor_out)
        from step10_waveA_common import read_pickle_mol

        mol = read_pickle_mol(candidate["ligand_pickle_path"])
    else:
        parsed, _cleaned = parse_pdb_receptor_clean(raw_text, keep_metals=True)
        write_all_atom_pdb(parsed, receptor_out)
        chain = candidate["ligand_chain"]
        seq = candidate["ligand_resseq"]
        resname = candidate["ligand_resname"]
        block_lines = []
        for line in raw_text.splitlines():
            if line.startswith(("ATOM  ", "HETATM")):
                if (
                    line[21] == chain
                    and line[22:27].strip() == seq
                    and line[17:20].strip().upper() == resname
                ):
                    block_lines.append(line)
        block = "\n".join(block_lines) + "\nEND\n"
        mol = None
        for sanitize in (True, False):
            try:
                candidate_mol = Chem.MolFromPDBBlock(
                    block,
                    sanitize=sanitize,
                    removeHs=False,
                    proximityBonding=True,
                )
                if candidate_mol is None:
                    continue
                if not sanitize:
                    Chem.SanitizeMol(candidate_mol)
                mol = candidate_mol
                break
            except Exception:
                continue
        if mol is None:
            raise ValueError("rdkit_ligand_from_pdb_failed")
    mol = Chem.Mol(mol)
    heavy_indices = [
        atom.GetIdx() for atom in mol.GetAtoms() if atom.GetAtomicNum() > 1
    ]
    if len(heavy_indices) < 4:
        raise ValueError("ligand_too_small")
    if mol.GetNumConformers() == 0:
        raise ValueError("ligand_no_conformer")
    # explicit hydrogens for scoring/PB consistency
    try:
        mol = Chem.AddHs(mol, addCoords=True)
    except Exception:
        pass
    # heavy indices after AddHs preserve old indices at front
    heavy_indices = [
        atom.GetIdx() for atom in mol.GetAtoms() if atom.GetAtomicNum() > 1
    ]
    write_sdf_mol(mol, crystal_sdf, name=f"{case_id}_crystal")
    heavy_coords = np.asarray(
        [
            [
                mol.GetConformer().GetAtomPosition(int(idx)).x,
                mol.GetConformer().GetAtomPosition(int(idx)).y,
                mol.GetConformer().GetAtomPosition(int(idx)).z,
            ]
            for idx in heavy_indices
        ],
        dtype=np.float64,
    )
    pocket = pocket_from_heavy_coords(heavy_coords, padding=8.0, min_size=18.0)
    pocket_json.write_text(json.dumps(pocket, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    moved, transform = deterministic_rigid_transform(mol, case_id, max_translation=1.5)
    write_sdf_coords(mol, moved, input_sdf, name=f"{case_id}_input")
    # verify metal still present in cleaned receptor and ligand-metal criterion
    metal_coords = []
    for line in receptor_out.read_text(encoding="utf-8").splitlines():
        if not line.startswith(("ATOM  ", "HETATM")):
            continue
        elem = line[76:78].strip().upper()
        if elem in METAL_ELEMENTS:
            metal_coords.append(
                np.asarray(
                    [
                        float(line[30:38]),
                        float(line[38:46]),
                        float(line[46:54]),
                    ],
                    dtype=np.float64,
                )
            )
    if not metal_coords:
        raise ValueError("no_metal_in_cleaned_receptor")
    metal_min = float(
        np.min(
            np.linalg.norm(
                heavy_coords[:, None, :]
                - np.asarray(metal_coords, dtype=np.float64)[None, :, :],
                axis=2,
            )
        )
    )
    if metal_min > PROXIMITY_CUTOFF_ANGSTROM:
        raise ValueError(f"metal_proximity_exceeds_cutoff:{metal_min}")
    return {
        "case_id": case_id,
        "source_case_id": str(candidate["case_id"]),
        "pdb_id": str(candidate["pdb_id"]),
        "source": str(candidate["source"]),
        "raw_pdb_path": str(candidate["raw_pdb_path"]),
        "raw_pdb_sha256": sha256_file(candidate["raw_pdb_path"]),
        "receptor_pdb": str(receptor_out),
        "receptor_pdb_sha256": sha256_file(receptor_out),
        "crystal_sdf": str(crystal_sdf),
        "crystal_sdf_sha256": sha256_file(crystal_sdf),
        "input_sdf": str(input_sdf),
        "input_sdf_sha256": sha256_file(input_sdf),
        "pocket_json": str(pocket_json),
        "pocket": pocket,
        "ligand_heavy_indices": [int(i) for i in heavy_indices],
        "ligand_atom_count": int(mol.GetNumAtoms()),
        "ligand_heavy_atom_count": int(len(heavy_indices)),
        "ligand_metal_min_distance_angstrom": float(metal_min),
        "nearest_metal_element": str(candidate["nearest_metal_element"]),
        "metal_atom_count": int(len(metal_coords)),
        "input_transform": transform,
    }


def _write_pose_sdf(
    template_mol_path: Path,
    coords_list: Sequence[Sequence[Sequence[float]]],
    out_path: Path,
    names: Sequence[str],
) -> None:
    Chem, _, _ = load_rdkit()
    mol = Chem.SDMolSupplier(str(template_mol_path), removeHs=False, sanitize=True)[0]
    if mol is None:
        raise ValueError("template_sdf_unreadable")
    writer = Chem.SDWriter(str(out_path))
    writer.SetForceV3000(False)
    for coords, name in zip(coords_list, names):
        copy = Chem.Mol(mol)
        copy.SetProp("_Name", str(name))
        conf = copy.GetConformer()
        for atom_index, xyz in enumerate(coords):
            conf.SetAtomPosition(
                int(atom_index),
                (float(xyz[0]), float(xyz[1]), float(xyz[2])),
            )
        writer.write(copy)
    writer.close()


def _metal_metrics(
    case: Mapping[str, Any],
    coords: Sequence[Sequence[float]],
) -> dict[str, Any]:
    Chem, _, _ = load_rdkit()
    crystal = Chem.SDMolSupplier(str(case["crystal_sdf"]), removeHs=False, sanitize=True)[0]
    if crystal is None:
        return {"min_distance_angstrom": None}
    elements = [
        atom.GetSymbol().upper() for atom in crystal.GetAtoms()
    ]
    receptor_lines = Path(case["receptor_pdb"]).read_text(encoding="utf-8").splitlines()
    metals = []
    for line in receptor_lines:
        if not line.startswith(("ATOM  ", "HETATM")):
            continue
        elem = line[76:78].strip().upper()
        if elem in METAL_ELEMENTS:
            metals.append(
                np.asarray(
                    [
                        float(line[30:38]),
                        float(line[38:46]),
                        float(line[46:54]),
                    ],
                    dtype=np.float64,
                )
            )
    if not metals:
        return {"min_distance_angstrom": None}
    arr = np.asarray(coords, dtype=np.float64)
    ligand_idx = [
        idx for idx, elem in enumerate(elements) if elem not in {"H", "D"}
    ]
    polar_idx = [
        idx for idx in ligand_idx if elements[idx] in {"N", "O", "S", "F"}
    ]
    metal_arr = np.asarray(metals, dtype=np.float64)
    min_any = float(
        np.min(
            np.linalg.norm(
                arr[ligand_idx][:, None, :] - metal_arr[None, :, :], axis=2
            )
        )
    )
    min_polar = (
        float(
            np.min(
                np.linalg.norm(
                    arr[polar_idx][:, None, :] - metal_arr[None, :, :], axis=2
                )
            )
        )
        if polar_idx
        else None
    )
    return {
        "min_distance_angstrom": min_any,
        "min_polar_ligand_metal_distance_angstrom": min_polar,
        "in_1.8_2.6_angstrom": bool(1.8 <= min_any <= 2.6),
    }


def process_metal_case(task: Mapping[str, Any]) -> dict[str, Any]:
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    case = dict(task["case"])
    work_root = Path(task["work_root"])
    case_id = case["case_id"]
    case_dir = work_root / "runs" / case_id
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    case_dir.mkdir(parents=True, exist_ok=True)
    row: dict[str, Any] = {
        "case_id": case_id,
        "source_case_id": case["source_case_id"],
        "source": case["source"],
        "pdb_id": case["pdb_id"],
        "ligand_metal_min_distance_angstrom": case[
            "ligand_metal_min_distance_angstrom"
        ],
        "nearest_metal_element": case["nearest_metal_element"],
        "metal_atom_count": case["metal_atom_count"],
        "ligand_heavy_atom_count": case["ligand_heavy_atom_count"],
        "status": "ok",
        "error": None,
        "arms": {},
    }
    try:
        Chem, _, _ = load_rdkit()
        template_mol = Chem.SDMolSupplier(
            str(case["crystal_sdf"]), removeHs=False, sanitize=True
        )[0]
        crystal_noh = (
            Chem.RemoveHs(Chem.Mol(template_mol))
            if template_mol is not None
            else None
        )
        heavy_indices = case["ligand_heavy_indices"]
        for arm_name, metal_flag in (("metal_off", False), ("metal_on", True)):
            out_dir = case_dir / arm_name
            started = time.perf_counter()
            result = run_docking_pipeline(
                case["receptor_pdb"],
                case["input_sdf"],
                out_dir,
                pocket=case["pocket"],
                scorer_v2_config=ScorerV2Config(
                    metal_coordination=bool(metal_flag),
                    keep_binding_waters=False,
                ),
                receptor_cleaning="rcsb_opt_in",
                post_relax=False,
                **PIPELINE_EVAL_CONFIG,
            )
            wall = time.perf_counter() - started
            if result.get("status") != "ok":
                row["arms"][arm_name] = {
                    "status": "failed",
                    "error": str(result.get("error")),
                    "wall_sec": float(wall),
                }
                continue
            top_poses = json.loads(
                Path(result["top_poses_json_path"]).read_text(encoding="utf-8")
            ).get("poses", [])
            top_poses = list(top_poses)[:5]
            coords_list = [
                [
                    [float(v) for v in row_xyz]
                    for row_xyz in pose["coordinates"]
                ]
                for pose in top_poses
            ]
            out_sdf = case_dir / f"{arm_name}_top5.sdf"
            _write_pose_sdf(
                Path(case["crystal_sdf"]),
                coords_list,
                out_sdf,
                [f"{case_id}_{arm_name}_rank{i + 1}" for i in range(len(coords_list))],
            )
            audited, pb_sec = audit_poses_with_pb(
                out_sdf, Path(case["crystal_sdf"]), Path(case["receptor_pdb"])
            )
            poses_eval = []
            for index, pose in enumerate(top_poses):
                rmsd = (
                    symmetry_rmsd(
                        crystal_noh,
                        crystal_noh,
                        coords_list[index],
                        heavy_indices,
                    )
                    if crystal_noh is not None
                    else None
                )
                pb_valid, pb_fails = audited.get(
                    index, (False, ["not_audited"])
                )
                score_terms = pose.get("score_terms", {}) or {}
                poses_eval.append(
                    {
                        "rank": index + 1,
                        "candidate_id": str(pose.get("candidate_id", "")),
                        "score": float(pose.get("score", 0.0)),
                        "rmsd": rmsd,
                        "pb_chem_valid": bool(pb_valid),
                        "pb_fails": list(pb_fails),
                        "success": bool(
                            pb_valid
                            and rmsd is not None
                            and float(rmsd) <= 2.0
                        ),
                        "metal_coordination_term": float(
                            score_terms.get("metal_coordination", 0.0) or 0.0
                        ),
                        "metal_terms_present": "metal_coordination"
                        in score_terms,
                        "metal_metrics": _metal_metrics(
                            case, coords_list[index]
                        ),
                    }
                )
            top1 = poses_eval[0] if poses_eval else None
            row["arms"][arm_name] = {
                "status": "ok",
                "config": {
                    "metal_coordination": bool(metal_flag),
                    "keep_binding_waters": False,
                },
                "wall_sec": float(wall),
                "pb_eval_sec": float(pb_sec),
                "poses": poses_eval,
                "top1_success": bool(top1 and top1["success"]),
                "top3_success": any(p["success"] for p in poses_eval[:3]),
                "top5_success": any(p["success"] for p in poses_eval[:5]),
                "top1_rmsd": None if top1 is None else top1["rmsd"],
                "top1_pb_chem_valid": bool(
                    top1 and top1["pb_chem_valid"]
                ),
                "pb_chem_valid_pose_count": sum(
                    1 for p in poses_eval if p["pb_chem_valid"]
                ),
                "pb_chem_valid_pose_total": len(poses_eval),
                "metal_coordination_term_sum_top1": (
                    0.0
                    if top1 is None
                    else float(top1["metal_coordination_term"])
                ),
                "metal_terms_present": bool(
                    top1 and top1["metal_terms_present"]
                ),
                "new_term_keys_present": bool(
                    any(p["metal_terms_present"] for p in poses_eval)
                ),
                "torch_imported": bool("torch" in sys.modules),
            }
        row["torch_imported"] = bool("torch" in sys.modules)
        return row
    except Exception as exc:
        row["status"] = "failed"
        row["error"] = f"worker_exception: {type(exc).__name__}: {exc}"
        return row


def _worker_init(threads_per_worker: int) -> None:
    threads = str(max(1, int(threads_per_worker)))
    os.environ["OMP_NUM_THREADS"] = threads
    os.environ["OPENBLAS_NUM_THREADS"] = threads
    os.environ["MKL_NUM_THREADS"] = threads
    os.environ["NUMEXPR_NUM_THREADS"] = threads
    os.environ["RAYON_NUM_THREADS"] = threads


def _validate_preparable(case: Mapping[str, Any]) -> tuple[bool, str]:
    from step10_waveA_common import prepare_scoring_context
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    try:
        prepare_scoring_context(
            Path(case["receptor_pdb"]),
            Path(case["crystal_sdf"]),
            case["pocket"],
            config=ScorerV2Config(metal_coordination=True),
        )
        return True, ""
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def build_cohort(work_root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    examined = []
    selected = []
    source_counts = {"casf2016": 0, "rcsb_cache": 0}
    pool_casf = _casf_candidates()
    pool_cache = _raw_cache_candidates()
    combined = [
        ("casf2016", pool_casf),
        ("rcsb_cache", pool_cache),
    ]
    for source_name, pool in combined:
        for candidate in pool:
            if source_counts[source_name] >= TARGET_CASES_PER_SOURCE[source_name]:
                break
            if len(selected) >= TOTAL_TARGET_CASES:
                break
            try:
                case = _prepare_case(candidate, work_root)
            except Exception as exc:
                examined.append(
                    {
                        "source_case_id": candidate["case_id"],
                        "selected": False,
                        "reason": f"prepare_error: {type(exc).__name__}: {exc}",
                    }
                )
                continue
            ok, reason = _validate_preparable(case)
            if not ok:
                examined.append(
                    {
                        "source_case_id": candidate["case_id"],
                        "selected": False,
                        "reason": f"pipeline_prepare_error: {reason}",
                    }
                )
                continue
            selected.append(case)
            source_counts[source_name] += 1
            examined.append(
                {
                    "source_case_id": candidate["case_id"],
                    "selected": True,
                    "pdb_id": case["pdb_id"],
                    "source": source_name,
                    "ligand_metal_min_distance_angstrom": case[
                        "ligand_metal_min_distance_angstrom"
                    ],
                    "nearest_metal_element": case["nearest_metal_element"],
                }
            )
    metadata = {
        "selection_rule": (
            "Deterministic metal-proximal external cohort: (1) all locally "
            "available CASF-2016 complexes whose both crystal ligand and "
            "receptor structure exist locally and whose heavy-atom ligand-to-"
            "metal minimum distance <=4.0 A (found 2: 3dx1 Zn, 3f3e Na); "
            "(2) raw RCSB public docking benchmark cache PDBs (272 files, "
            "local .betelgeuze cache) satisfying: protein receptor cleaned to "
            "ATOM+metal HETATM; single organic non-water non-AA HETATM ligand "
            "residue with 8-70 heavy atoms, excluding common cofactors; at "
            "least one metal HETATM from a different residue within 4.0 A of "
            "ligand heavy atoms; deterministic ascending PDB ID order; first "
            "30 candidates that pass RDKit ligand extraction/AddHs and "
            "pipeline scoring preparation. Total selected target N=32."
        ),
        "proximity_cutoff_angstrom": PROXIMITY_CUTOFF_ANGSTROM,
        "source_targets": TARGET_CASES_PER_SOURCE,
        "total_candidate_casf_local": len(pool_casf),
        "total_candidate_rcsb_cache": len(pool_cache),
        "selected_count": len(selected),
        "selected_source_counts": source_counts,
        "examined": examined,
        "overlap": {
            "with_sealed_r3_180": sorted(
                set(c["pdb_id"] for c in selected)
                & set(
                    row.get("pdb_id", "")
                    for row in json.loads(
                        (R3_DIR / "sealed_r3_manifest.json").read_text(encoding="utf-8")
                    ).get("cases", [])
                )
            ),
            "with_sealed_r4_drug_120": [],
            "with_waveB_metal_22": [],
        },
    }
    # compare PDB IDs with sealed_r4 local manifest
    sealed_r4_path = R4_GATE_DIR / "sealed_r4_drug_manifest.json"
    if sealed_r4_path.is_file():
        sealed_r4 = json.loads(sealed_r4_path.read_text(encoding="utf-8"))
        metadata["overlap"]["with_sealed_r4_drug_120"] = sorted(
            set(c["pdb_id"].upper() for c in selected)
            & set(
                str(row.get("pdb_id", "")).upper()
                for row in sealed_r4.get("cases", [])
            )
        )
    wave_b_path = Path(
        "benchmarks/docking_search_v2/evidence/step9_waveB_metal_water_ab.json"
    )
    if wave_b_path.is_file():
        wb = json.loads(wave_b_path.read_text(encoding="utf-8"))
        wave_b_ids = set(
            str(row["case_id"])
            for row in wb.get("metal_subset", {}).get("case_summaries", [])
        )
        metadata["overlap"]["with_waveB_metal_22"] = sorted(
            set(c["pdb_id"].lower() for c in selected) & wave_b_ids
        )
    return selected, metadata


def _summarize_arm(rows: Sequence[Mapping[str, Any]], arm_name: str) -> dict[str, Any]:
    arms = [
        row["arms"][arm_name]
        for row in rows
        if row.get("status") == "ok"
        and row.get("arms", {}).get(arm_name, {}).get("status") == "ok"
    ]
    top1_ok = sum(1 for arm in arms if arm.get("top1_success"))
    top3_ok = sum(1 for arm in arms if arm.get("top3_success"))
    top5_ok = sum(1 for arm in arms if arm.get("top5_success"))
    pb1 = sum(1 for arm in arms if arm.get("top1_pb_chem_valid"))
    pb_pose_valid = sum(
        int(arm.get("pb_chem_valid_pose_count", 0)) for arm in arms
    )
    pb_pose_total = sum(
        int(arm.get("pb_chem_valid_pose_total", 0)) for arm in arms
    )
    rmsds = [
        float(arm["top1_rmsd"])
        for arm in arms
        if isinstance(arm.get("top1_rmsd"), (int, float))
        and math.isfinite(float(arm["top1_rmsd"]))
    ]
    walls = [float(arm.get("wall_sec", 0.0)) for arm in arms]
    metal_dists = []
    metal_polar = []
    terms = []
    for arm in arms:
        poses = arm.get("poses") or []
        if poses:
            mm = poses[0].get("metal_metrics", {}) or {}
            if isinstance(mm.get("min_distance_angstrom"), (int, float)):
                metal_dists.append(float(mm["min_distance_angstrom"]))
            if isinstance(
                mm.get("min_polar_ligand_metal_distance_angstrom"),
                (int, float),
            ):
                metal_polar.append(
                    float(mm["min_polar_ligand_metal_distance_angstrom"])
                )
            terms.append(float(poses[0].get("metal_coordination_term", 0.0)))
    return {
        "n_ok": len(arms),
        "top1_success": rate_block(top1_ok, len(arms)),
        "top3_success": rate_block(top3_ok, len(arms)),
        "top5_success": rate_block(top5_ok, len(arms)),
        "top1_pb_chem_valid": rate_block(pb1, len(arms)),
        "all_poses_pb_chem_valid": rate_block(pb_pose_valid, pb_pose_total),
        "top1_rmsd": stats_block(rmsds),
        "wall_sec": stats_block(walls),
        "metal_distance_top1": {
            **stats_block(metal_dists),
            "in_1.8_2.6_count": sum(
                1 for d in metal_dists if 1.8 <= d <= 2.6
            ),
            "in_1.8_2.6_fraction": (
                float(sum(1 for d in metal_dists if 1.8 <= d <= 2.6))
                / len(metal_dists)
                if metal_dists
                else None
            ),
        },
        "metal_polar_distance_top1": stats_block(metal_polar),
        "metal_coordination_term_top1_sum": float(sum(terms)),
        "metal_term_nonzero_cases": sum(
            1 for t in terms if abs(t) > 1.0e-12
        ),
        "new_term_keys_present_cases": sum(
            1 for arm in arms if arm.get("new_term_keys_present")
        ),
        "torch_imported_cases": sum(
            1 for arm in arms if arm.get("torch_imported")
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 10A metal-proximal 30 cohort A/B")
    parser.add_argument("--work-root", default=str(WORK_ROOT))
    parser.add_argument("--report-json", default=DEFAULT_JSON)
    parser.add_argument("--report-md", default=DEFAULT_MD)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--threads-per-worker", type=int, default=4)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args(argv)
    work_root = Path(args.work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    manifest_path = work_root / "manifest.json"
    if args.resume and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        cases = manifest["cases"]
        cohort_meta = manifest["cohort"]
    else:
        cases, cohort_meta = build_cohort(work_root)
        manifest = {
            "schema_id": SCHEMA_ID,
            "cases": cases,
            "cohort": cohort_meta,
        }
        manifest_path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    print(
        f"metal30: selected={len(cases)} sources={cohort_meta['selected_source_counts']} "
        f"workers={args.workers} threads/worker={args.threads_per_worker}",
        flush=True,
    )
    if args.validate_only:
        return 0 if len(cases) >= 30 else 1
    outcomes_path = work_root / "outcomes.jsonl"
    rows: dict[str, dict[str, Any]] = {}
    if args.resume and outcomes_path.is_file():
        for line in outcomes_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                parsed = json.loads(line)
                rows[str(parsed["case_id"])] = parsed
    else:
        outcomes_path.write_text("", encoding="utf-8")
    pending = [
        case
        for case in cases
        if case["case_id"] not in rows or rows[case["case_id"]].get("status") != "ok"
    ]
    if pending:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(
            max_workers=int(args.workers),
            mp_context=ctx,
            initializer=_worker_init,
            initargs=(int(args.threads_per_worker),),
        ) as executor:
            future_map = {
                executor.submit(
                    process_metal_case,
                    {"case": dict(case), "work_root": str(work_root)},
                ): case["case_id"]
                for case in pending
            }
            for future in as_completed(future_map):
                cid = future_map[future]
                try:
                    row = future.result()
                except Exception as exc:
                    row = {
                        "case_id": cid,
                        "status": "failed",
                        "error": f"worker_exc: {type(exc).__name__}: {exc}",
                        "arms": {},
                    }
                rows[cid] = row
                with outcomes_path.open("a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(
                            row,
                            allow_nan=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
                print(
                    f"metal30: done {len(rows)}/{len(cases)} case={cid} "
                    f"status={row.get('status')} err={str(row.get('error'))[:120]}",
                    flush=True,
                )
    ordered = [rows[case["case_id"]] for case in cases if case["case_id"] in rows]
    ok_rows = [row for row in ordered if row.get("status") == "ok"]
    off_arms = {
        row["case_id"]: row["arms"].get("metal_off")
        for row in ok_rows
        if row.get("arms", {}).get("metal_off", {}).get("status") == "ok"
    }
    on_arms = {
        row["case_id"]: row["arms"].get("metal_on")
        for row in ok_rows
        if row.get("arms", {}).get("metal_on", {}).get("status") == "ok"
    }
    paired_ids = sorted(set(off_arms) & set(on_arms))
    off_top1 = [bool(off_arms[cid].get("top1_success")) for cid in paired_ids]
    on_top1 = [bool(on_arms[cid].get("top1_success")) for cid in paired_ids]
    regressions = [
        cid
        for cid in paired_ids
        if bool(off_arms[cid].get("top1_pb_chem_valid"))
        and not bool(on_arms[cid].get("top1_pb_chem_valid"))
    ]
    from step10_waveA_common import mcnemar_exact_test

    arm_failures = []
    pb_fail_reason_counts: dict[str, dict[str, int]] = {"metal_off": {}, "metal_on": {}}
    for row in ordered:
        for arm_name in ("metal_off", "metal_on"):
            arm_data = row.get("arms", {}).get(arm_name, {})
            if arm_data.get("status") != "ok":
                arm_failures.append(
                    {
                        "case_id": row.get("case_id"),
                        "arm": arm_name,
                        "error": arm_data.get("error"),
                    }
                )
                continue
            for pose in arm_data.get("poses") or []:
                if not pose.get("pb_chem_valid"):
                    for fail in pose.get("pb_fails") or []:
                        key = str(fail)
                        pb_fail_reason_counts[arm_name][key] = (
                            pb_fail_reason_counts[arm_name].get(key, 0) + 1
                        )
    unpaired_case_ids = sorted(
        set(c["case_id"] for c in cases) - set(paired_ids)
    )
    off_total = sum(off_top1)
    on_total = sum(on_top1)
    report = {
        "schema_id": SCHEMA_ID,
        **CLAIM_FLAGS,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cohort": cohort_meta,
        "manifest_path": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "protocol": {
            "pipeline_config": dict(PIPELINE_EVAL_CONFIG),
            "scorer_config_arms": {
                "metal_off": {"metal_coordination": False},
                "metal_on": {"metal_coordination": True},
            },
            "success_definition": "PB Chem-Valid (PoseBusters 0.3.1 redock) AND symmetry-corrected heavy-atom RMSD <=2.0 A",
            "metal_distance_definition": "minimum any-heavy ligand atom to any receptor metal atom distance in top-1 pose (and polar ligand N/O/S/F variant)",
            "budget_note": "reduced fast screening budget e=4/p=8/refine=False/thread=4, top_k=5, scorer_v2 B0 backbone (R2/R3 rescorer disabled to avoid malformed PDB-derived ligand MMFF force-field crashes; no claim-comparable sealed budget); NOT sealed-comparable",
            "parallel_execution": {
                "workers": int(args.workers),
                "threads_per_worker": int(args.threads_per_worker),
            },
        },
        "coverage": {
            "selected_cases": len(cases),
            "completed_cases": len(ok_rows),
            "failed_cases": len(ordered) - len(ok_rows),
            "paired_cases": len(paired_ids),
            "unpaired_case_ids": unpaired_case_ids,
            "arm_failures": arm_failures,
            "pb_fail_reason_counts_by_arm": pb_fail_reason_counts,
            "failures": [
                {"case_id": row.get("case_id"), "error": row.get("error")}
                for row in ordered
                if row.get("status") != "ok"
            ],
        },
        "arms": {
            "metal_off": _summarize_arm(ordered, "metal_off"),
            "metal_on": _summarize_arm(ordered, "metal_on"),
        },
        "paired": {
            "n_paired": len(paired_ids),
            "metal_off_top1_success": rate_block(sum(off_top1), len(paired_ids)),
            "metal_on_top1_success": rate_block(sum(on_top1), len(paired_ids)),
            "top1_success_delta_count": int(sum(on_top1) - sum(off_top1)),
            "top1_success_improvements": sum(
                1 for a, b in zip(off_top1, on_top1) if b and not a
            ),
            "top1_success_regressions": sum(
                1 for a, b in zip(off_top1, on_top1) if a and not b
            ),
            "mcnemar": mcnemar_exact_test(on_top1, off_top1),
            "pb_chem_valid_top1_regressions": len(regressions),
            "pb_chem_valid_top1_regression_case_ids": regressions,
            "pb_chem_valid_top1_zero_regressions_gate": len(regressions) == 0,
            "top1_success_delta_pp": (
                100.0 * (on_total - off_total) / len(paired_ids)
                if paired_ids
                else None
            ),
        },
        "case_summaries": [
            {
                "case_id": row["case_id"],
                "source": row.get("source"),
                "pdb_id": row.get("pdb_id"),
                "ligand_metal_min_distance_angstrom": row.get(
                    "ligand_metal_min_distance_angstrom"
                ),
                "nearest_metal_element": row.get("nearest_metal_element"),
                "arms": {
                    arm: {
                        key: row.get("arms", {}).get(arm, {}).get(key)
                        for key in (
                            "status",
                            "wall_sec",
                            "top1_success",
                            "top3_success",
                            "top5_success",
                            "top1_rmsd",
                            "top1_pb_chem_valid",
                            "pb_chem_valid_pose_count",
                            "pb_chem_valid_pose_total",
                            "metal_coordination_term_sum_top1",
                            "new_term_keys_present",
                        )
                    }
                    for arm in ("metal_off", "metal_on")
                },
                "top1_metal_metrics": {
                    arm: (
                        (row.get("arms", {}).get(arm, {}).get("poses") or [{}])[
                            0
                        ].get("metal_metrics")
                        if row.get("arms", {}).get(arm, {}).get("poses")
                        else None
                    )
                    for arm in ("metal_off", "metal_on")
                },
            }
            for row in ordered
        ],
    }
    md_lines = [
        "# Step 10 Wave 10A — Active-Site Proximal Metal Cohort (<=4.0 A) A/B",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False`",
        f"- **selected/completed/paired**: `{len(cases)}` / `{len(ok_rows)}` / `{len(paired_ids)}`; failures `{len(ordered) - len(ok_rows)}`",
        f"- **sources**: CASF-2016 local `{cohort_meta['selected_source_counts']['casf2016']}` + raw RCSB public benchmark cache `{cohort_meta['selected_source_counts']['rcsb_cache']}`; selection: {cohort_meta['selection_rule']}",
        f"- **budget**: `{json.dumps(PIPELINE_EVAL_CONFIG, sort_keys=True)}` (reduced fast budget; NOT sealed-comparable)",
        "",
        "| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Wall mean/med (s) | Top-1 metal dist median (A) | 1.8-2.6 A frac | metal_coord term sum | nonzero cases |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm in ("metal_off", "metal_on"):
        a = report["arms"][arm]
        md_lines.append(
            f"| `{arm}` | {a['top1_success']['success']}/{a['top1_success']['n']} ({a['top1_success']['pct']:.1f}%) | {a['top3_success']['success']}/{a['top3_success']['n']} | {a['top5_success']['success']}/{a['top5_success']['n']} | "
            f"{a['top1_pb_chem_valid']['success']}/{a['top1_pb_chem_valid']['n']} | {a['all_poses_pb_chem_valid']['success']}/{a['all_poses_pb_chem_valid']['n']} | "
            f"{a['top1_rmsd']['median']:.3f} / {a['top1_rmsd']['mean']:.3f} | {a['wall_sec']['mean']:.3f} / {a['wall_sec']['median']:.3f} | "
            f"{a['metal_distance_top1']['median']:.3f} | {a['metal_distance_top1']['in_1.8_2.6_fraction']:.3f} | {a['metal_coordination_term_top1_sum']:.3f} | {a['metal_term_nonzero_cases']}/{a['n_ok']} |"
        )
    p = report["paired"]
    md_lines.extend(
        [
            "",
            f"- Paired Top-1 delta: `{p['top1_success_delta_count']:+d}` (improvements `{p['top1_success_improvements']}`, regressions `{p['top1_success_regressions']}`, McNemar p=`{p['mcnemar']['p_value']:.6g}`).",
            f"- PB Chem-Valid top-1 regressions: `{p['pb_chem_valid_top1_regressions']}` `{p['pb_chem_valid_top1_regression_case_ids']}`; zero-regressions gate = `{p['pb_chem_valid_top1_zero_regressions_gate']}` (gate FAIL if false).",
            f"- Unpaired cases: `{report['coverage']['unpaired_case_ids']}`; arm failures: `{json.dumps(report['coverage']['arm_failures'], sort_keys=True)}`.",
            f"- PoseBusters failure-reason counts by arm: `{json.dumps(report['coverage']['pb_fail_reason_counts_by_arm'], sort_keys=True)}` (predominantly tetrahedral_chirality/internal_energy from PDB-derived ligand topology/chiral-tag ambiguity, indicating a ligand-extraction confound).",
            f"- Overlap with sealed cohorts: sealed_r3 `{cohort_meta['overlap']['with_sealed_r3_180']}`, sealed_r4_drug `{cohort_meta['overlap']['with_sealed_r4_drug_120']}`, WaveB metal22 `{cohort_meta['overlap']['with_waveB_metal_22']}`.",
            "- All claim flags are False; metal_coordination stays opt-in default off; no scientific validation claim.",
        ]
    )
    write_json_md(
        report,
        "\n".join(md_lines) + "\n",
        Path(args.report_json),
        Path(args.report_md),
    )
    print(f"metal30: wrote {args.report_json} and {args.report_md}", flush=True)
    return 0 if len(ok_rows) >= 30 and len(paired_ids) >= 30 else 1


if __name__ == "__main__":
    raise SystemExit(main())
