#!/usr/bin/env python3
"""Step 10 Wave 10A — CASF-2016 local baseline: scoring, ranking, docking power."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import difflib
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any, Mapping, Sequence

from step10_waveA_common import (
    CASF_ROOT,
    CLAIM_FLAGS,
    SMINA_BIN,
    audit_poses_with_pb,
    deterministic_rigid_transform,
    kendall_tau_b,
    linear_calibration_metrics,
    load_rdkit,
    parse_pdb_receptor_clean,
    pearson_r,
    pocket_from_heavy_coords,
    rate_block,
    read_pickle_mol,
    mol_heavy_coords,
    sha256_file,
    smina_score_only,
    stats_block,
    symmetry_rmsd,
    symmetry_rmsd_mols,
    write_all_atom_pdb,
    write_json_md,
    write_sdf_coords,
    write_sdf_mol,
)
from step10_waveA_common import parse_smina_output_sdf

SCHEMA_ID = "betelgeuze.step10_waveA_casf2016_baseline/1.0.0"
DEFAULT_WORK_ROOT = Path("/tmp/step10_waveA/w1/casf2016")
DEFAULT_JSON = "benchmarks/docking_search_v2/evidence/step10_waveA_vs_casf2016_baseline.json"
DEFAULT_MD = "benchmarks/docking_search_v2/evidence/step10_waveA_vs_casf2016_baseline.md"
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
    "rescorer_r2_enabled": True,
    "rescorer_r2_model": "default",
    "rescorer_r3_model": "r35",
}
B0_PIPELINE_CONFIG = {
    **PIPELINE_EVAL_CONFIG,
    "rescorer_r2_enabled": False,
    "rescorer_r3_model": None,
}
SMINA_DOCK_CONFIG = {
    "scoring": "vina",
    "exhaustiveness": 4,
    "num_modes": 5,
    "seed": 7,
    "cpu": 4,
}
SUCCESS_RMSD = 2.0
SEQUENCE_GROUP_IDENTITY = 0.85
POCKET_PADDING = 8.0
POCKET_MIN_SIZE = 18.0


def _load_affinity_labels() -> tuple[dict[str, float], dict[str, Any]]:
    path = CASF_ROOT / "pdb_to_affinity.txt.original"
    labels: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        labels[str(parts[0]).strip().lower()] = float(parts[1])
    return labels, {
        "path": str(path),
        "sha256": sha256_file(path),
        "n_targets": len(labels),
        "units": "pKd/pKi (negative log10 molar affinity as provided by PDBbind/CASF-2016 source file; source does not separate Kd vs Ki)",
    }


def _dataset_inventory() -> dict[str, Any]:
    affinity, affinity_meta = _load_affinity_labels()
    ligand_list_path = CASF_ROOT / "data_5_sdf.list"
    ligand_list = [
        line.strip()
        for line in ligand_list_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    unique_pdbs = sorted(
        {
            name.split("_", 1)[0]
            for name in ligand_list
            if name != "pdb_to_affinity.txt"
        }
    )
    ligand_reference_count = 0
    for pdb in unique_pdbs:
        if (CASF_ROOT / "data_5_sdf" / f"{pdb}_ligand").is_file() or (
            CASF_ROOT / "data_5_sdf" / pdb
        ).is_file():
            ligand_reference_count += 1
    complete_dirs = []
    for dir_path in sorted(
        d
        for d in CASF_ROOT.iterdir()
        if d.is_dir() and d.name != "data_5_sdf"
    ):
        pdb_id = dir_path.name
        try:
            mol = read_pickle_mol(
                CASF_ROOT / "data_5_sdf" / f"{pdb_id}_ligand"
                if (CASF_ROOT / "data_5_sdf" / f"{pdb_id}_ligand").is_file()
                else CASF_ROOT / "data_5_sdf" / pdb_id
            )
        except Exception:
            mol = None
        pdb_files = sorted(dir_path.glob("*.pdb"))
        if mol is not None and pdb_files and pdb_id.lower() in affinity:
            complete_dirs.append(pdb_id)
    return {
        "dataset_root": str(CASF_ROOT.resolve()),
        "affinity_metadata": affinity_meta,
        "affinity_values_count": len(affinity),
        "data_5_sdf_list_metadata": {
            "path": str(ligand_list_path),
            "sha256": sha256_file(ligand_list_path),
            "n_entries": len(ligand_list),
        },
        "reference_ligand_pickle_count": ligand_reference_count,
        "unique_core_pdb_ids_available_for_ligands_affinity": len(unique_pdbs),
        "receptor_complex_pdb_count_available_locally": len(complete_dirs),
        "missing_receptor_pdb_count": max(0, len(unique_pdbs) - len(complete_dirs)),
        "complete_cases": complete_dirs,
        "coverage_note": (
            "Local permanent archive provides 285 CASF-2016 affinity labels and "
            "285 ligand reference pickles + 22,777 docking decoy pickles, but "
            "only 25 per-PDB receptor/complex PDB structures are locally "
            "present (in data/public_benchmarks/pdbbind_casf_pose_affinity). "
            "All structure-dependent baselines below are therefore reported on "
            "the exact locally obtainable N=25 subset; the 260 missing receptor "
            "coordinates are an explicit coverage gap, not imputed."
        ),
        "archives": [
            {
                "path": str(path),
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            for path in [
                CASF_ROOT / "CASF-2016_docking.tar.xz",
                CASF_ROOT / "CASF-2016_scoring.tar.xz",
            ]
        ],
    }


def _case_paths(work_root: Path, pdb_id: str) -> dict[str, Any]:
    data_pdb = pdb_id.lower()
    pdb_dir = CASF_ROOT / pdb_id
    pdb_files = sorted(pdb_dir.glob("*.pdb"))
    if not pdb_files:
        raise FileNotFoundError(f"no receptor/complex PDB for {pdb_id}")
    raw_pdb = next(
        (p for p in pdb_files if "receptor" in p.name),
        pdb_files[0],
    )
    pickle_path = CASF_ROOT / "data_5_sdf" / f"{data_pdb}_ligand"
    if not pickle_path.is_file():
        pickle_path = CASF_ROOT / "data_5_sdf" / data_pdb
    case_dir = work_root / "cases" / pdb_id
    case_dir.mkdir(parents=True, exist_ok=True)
    receptor_pdb = case_dir / f"{pdb_id}_receptor_clean.pdb"
    crystal_sdf = case_dir / f"{pdb_id}_crystal.sdf"
    input_sdf = case_dir / f"{pdb_id}_input.sdf"
    pocket_json = case_dir / "pocket.json"
    parsed, _cleaned = parse_pdb_receptor_clean(
        raw_pdb.read_text(errors="ignore"), keep_metals=True
    )
    write_all_atom_pdb(parsed, receptor_pdb)
    mol = read_pickle_mol(pickle_path)
    write_sdf_mol(mol, crystal_sdf, name=f"{pdb_id}_crystal")
    heavy_coords = mol_heavy_coords(mol)
    pocket = pocket_from_heavy_coords(
        heavy_coords, padding=POCKET_PADDING, min_size=POCKET_MIN_SIZE
    )
    pocket_json.write_text(
        json.dumps(pocket, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    moved, transform = deterministic_rigid_transform(
        mol, f"casf2016:{pdb_id}", max_translation=1.5
    )
    write_sdf_coords(mol, moved, input_sdf, name=f"{pdb_id}_input")
    return {
        "pdb_id": pdb_id,
        "raw_pdb_path": str(raw_pdb),
        "raw_pdb_sha256": sha256_file(raw_pdb),
        "raw_ligand_pickle_path": str(pickle_path),
        "raw_ligand_pickle_sha256": sha256_file(pickle_path),
        "receptor_pdb": str(receptor_pdb),
        "receptor_pdb_sha256": sha256_file(receptor_pdb),
        "crystal_sdf": str(crystal_sdf),
        "crystal_sdf_sha256": sha256_file(crystal_sdf),
        "input_sdf": str(input_sdf),
        "input_sdf_sha256": sha256_file(input_sdf),
        "pocket_json": str(pocket_json),
        "pocket": pocket,
        "input_transform": transform,
        "heavy_atoms": int(len(mol_heavy_coords(mol))),
        "input_rmsd_angstrom": symmetry_rmsd(
            load_rdkit()[0].RemoveHs(mol),
            load_rdkit()[0].RemoveHs(mol),
            moved,
            [
                atom.GetIdx()
                for atom in mol.GetAtoms()
                if atom.GetAtomicNum() > 1
            ],
        ),
    }


def _receptor_sequence(pdb_path: Path) -> str:
    aa = {
        "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
        "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
        "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
        "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
        "MSE": "M",
    }
    chains: dict[str, dict[str, str]] = {}
    for line in pdb_path.read_text(errors="ignore").splitlines():
        if not line.startswith("ATOM  "):
            continue
        resname = line[17:20].strip().upper()
        atom_name = line[12:16].strip()
        if resname in aa and atom_name == "CA":
            chains.setdefault(line[21], {})[line[22:27].strip()] = aa[resname]
    if not chains:
        return ""
    seqs = []
    for chain_id in sorted(chains):
        try:
            seqs.append(
                "".join(
                    v
                    for _, v in sorted(
                        chains[chain_id].items(),
                        key=lambda kv: int(kv[0]),
                    )
                )
            )
        except ValueError:
            seqs.append("".join(v for _, v in sorted(chains[chain_id].items())))
    return max(seqs, key=len) if seqs else ""


def _sequence_groups(cases: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    seqs = {case["pdb_id"]: _receptor_sequence(Path(case["raw_pdb_path"])) for case in cases}
    ids = sorted(seqs)
    parent = {cid: cid for cid in ids}

    def find(a: str) -> str:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            sa, sb = seqs[a], seqs[b]
            if not sa or not sb:
                continue
            sm = difflib.SequenceMatcher(None, sa, sb, autojunk=False)
            matches = sum(block.size for block in sm.get_matching_blocks())
            ident = matches / min(len(sa), len(sb))
            if ident >= SEQUENCE_GROUP_IDENTITY:
                union(a, b)
    grouped: dict[str, list[str]] = {}
    for cid in ids:
        grouped.setdefault(find(cid), []).append(cid)
    groups = []
    for members in sorted(
        (sorted(v) for v in grouped.values()),
        key=lambda m: (-len(m), m[0]),
    ):
        groups.append(
            {
                "members": members,
                "size": len(members),
                "sequence_lengths": {cid: len(seqs[cid]) for cid in members},
            }
        )
    return groups


def _write_pose_sdf(
    template_sdf: Path,
    coordinates_list: Sequence[Sequence[Sequence[float]]],
    out_path: Path,
    names: Sequence[str],
) -> None:
    Chem, _, _ = load_rdkit()
    template = Chem.SDMolSupplier(
        str(template_sdf), removeHs=False, sanitize=True
    )[0]
    if template is None:
        raise ValueError(f"template SDF unreadable: {template_sdf}")
    writer = Chem.SDWriter(str(out_path))
    writer.SetForceV3000(False)
    for coords, name in zip(coordinates_list, names):
        mol = Chem.Mol(template)
        mol.SetProp("_Name", str(name))
        conf = mol.GetConformer()
        for atom_index, xyz in enumerate(coords):
            conf.SetAtomPosition(
                int(atom_index),
                (float(xyz[0]), float(xyz[1]), float(xyz[2])),
            )
        writer.write(mol)
    writer.close()


def _smina_dock(
    receptor_pdb: Path,
    ligand_sdf: Path,
    out_sdf: Path,
    pocket: Mapping[str, Any],
) -> tuple[bool, str, float]:
    center = pocket["center"]
    size = pocket["size"]
    command = [
        str(SMINA_BIN),
        "-r", str(receptor_pdb),
        "-l", str(ligand_sdf),
        "--scoring", str(SMINA_DOCK_CONFIG["scoring"]),
        "--exhaustiveness", str(SMINA_DOCK_CONFIG["exhaustiveness"]),
        "--num_modes", str(SMINA_DOCK_CONFIG["num_modes"]),
        "--seed", str(SMINA_DOCK_CONFIG["seed"]),
        "--cpu", str(SMINA_DOCK_CONFIG["cpu"]),
        "--center_x", f"{float(center[0]):.4f}",
        "--center_y", f"{float(center[1]):.4f}",
        "--center_z", f"{float(center[2]):.4f}",
        "--size_x", f"{float(size[0]):.4f}",
        "--size_y", f"{float(size[1]):.4f}",
        "--size_z", f"{float(size[2]):.4f}",
        "-o", str(out_sdf),
    ]
    started = time.perf_counter()
    proc = subprocess.run(
        command, capture_output=True, text=True, timeout=300
    )
    wall = time.perf_counter() - started
    if proc.returncode != 0 or not out_sdf.is_file():
        return False, (proc.stderr or proc.stdout)[-1000:], wall
    return True, "", wall


def _evaluate_smina_output(
    crystal_sdf: Path,
    receptor_pdb: Path,
    smina_out: Path,
    crystal_mol: Any,
    smina_wall: float,
) -> dict[str, Any]:
    parsed = parse_smina_output_sdf(smina_out)[:5]
    audited, pb_sec = audit_poses_with_pb(
        smina_out, crystal_sdf, receptor_pdb
    )
    poses_eval = []
    for index, pose in enumerate(parsed):
        rmsd = symmetry_rmsd_mols(pose["mol"], crystal_mol)
        pb_valid, pb_fails = audited.get(index, (False, ["not_audited"]))
        poses_eval.append(
            {
                "rank": index + 1,
                "score": pose["score"],
                "rmsd": rmsd,
                "pb_chem_valid": bool(pb_valid),
                "pb_fails": list(pb_fails),
                "success": bool(
                    pb_valid
                    and rmsd is not None
                    and float(rmsd) <= SUCCESS_RMSD
                ),
            }
        )
    top1 = poses_eval[0] if poses_eval else None
    return {
        "status": "ok",
        "wall_sec": float(smina_wall),
        "pb_eval_sec": float(pb_sec),
        "top1_success": bool(top1 and top1["success"]),
        "top3_success": any(p["success"] for p in poses_eval[:3]),
        "top5_success": any(p["success"] for p in poses_eval[:5]),
        "top1_rmsd": None if top1 is None else top1["rmsd"],
        "top1_pb_chem_valid": bool(top1 and top1["pb_chem_valid"]),
        "pb_chem_valid_pose_count": sum(
            1 for p in poses_eval if p["pb_chem_valid"]
        ),
        "pb_chem_valid_pose_total": len(poses_eval),
        "top1_score": None if top1 is None else top1["score"],
        "poses": poses_eval,
        "torch_imported": bool("torch" in sys.modules),
    }


def process_docking_case(task: Mapping[str, Any]) -> dict[str, Any]:
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    case = dict(task["case"])
    work_root = Path(task["work_root"])
    case_id = case["pdb_id"]
    run_dir = work_root / "docking" / case_id
    if run_dir.exists():
        shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.mkdir(parents=True, exist_ok=True)
    row: dict[str, Any] = {"pdb_id": case_id, "status": "ok", "error": None, "arms": {}}
    try:
        Chem, _, _ = load_rdkit()
        crystal_mol = Chem.SDMolSupplier(
            str(case["crystal_sdf"]), removeHs=False, sanitize=True
        )[0]
        if crystal_mol is None:
            raise ValueError("crystal_sdf_parse_failed")
        crystal_noh = Chem.RemoveHs(Chem.Mol(crystal_mol))
        heavy_indices = [
            atom.GetIdx()
            for atom in crystal_mol.GetAtoms()
            if atom.GetAtomicNum() > 1
        ]
        for arm_name, arm_cfg in (
            ("B0", B0_PIPELINE_CONFIG),
            ("R3.5-MC-B0", PIPELINE_EVAL_CONFIG),
        ):
            out_dir = run_dir / arm_name.replace("/", "_")
            started = time.perf_counter()
            result = run_docking_pipeline(
                case["receptor_pdb"],
                case["input_sdf"],
                out_dir,
                pocket=case["pocket"],
                scorer_v2_config=ScorerV2Config(),
                receptor_cleaning="rcsb_opt_in",
                post_relax=False,
                **arm_cfg,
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
            ).get("poses", [])[:5]
            coords_list = [
                [
                    [float(v) for v in xyz]
                    for xyz in pose["coordinates"]
                ]
                for pose in top_poses
            ]
            if arm_name == "R3.5-MC-B0":
                order = sorted(
                    range(len(top_poses)),
                    key=lambda i: float(
                        top_poses[i].get(
                            "rescorer_r3_score",
                            top_poses[i].get("score", 0.0),
                        )
                    ),
                )
            else:
                order = sorted(
                    range(len(top_poses)),
                    key=lambda i: float(top_poses[i].get("score", 0.0)),
                )
            top_poses = [top_poses[i] for i in order]
            coords_list = [coords_list[i] for i in order]
            out_sdf = run_dir / f"{arm_name.replace('/', '_')}_top5.sdf"
            _write_pose_sdf(
                Path(case["crystal_sdf"]),
                coords_list,
                out_sdf,
                [f"{case_id}_{arm_name}_rank{i + 1}" for i in range(len(coords_list))],
            )
            audited, pb_sec = audit_poses_with_pb(
                out_sdf,
                Path(case["crystal_sdf"]),
                Path(case["receptor_pdb"]),
            )
            poses_eval = []
            for index, pose in enumerate(top_poses):
                rmsd = symmetry_rmsd(
                    crystal_noh, crystal_noh, coords_list[index], heavy_indices
                )
                pb_valid, pb_fails = audited.get(
                    index, (False, ["not_audited"])
                )
                poses_eval.append(
                    {
                        "rank": index + 1,
                        "candidate_id": str(pose.get("candidate_id", "")),
                        "score": float(pose.get("score", 0.0)),
                        "rescorer_r3_score": (
                            None
                            if pose.get("rescorer_r3_score") is None
                            else float(pose["rescorer_r3_score"])
                        ),
                        "rmsd": rmsd,
                        "pb_chem_valid": bool(pb_valid),
                        "pb_fails": list(pb_fails),
                        "success": bool(
                            pb_valid
                            and rmsd is not None
                            and float(rmsd) <= SUCCESS_RMSD
                        ),
                    }
                )
            top1 = poses_eval[0] if poses_eval else None
            row["arms"][arm_name] = {
                "status": "ok",
                "wall_sec": float(wall),
                "pb_eval_sec": float(pb_sec),
                "top1_success": bool(top1 and top1["success"]),
                "top3_success": any(p["success"] for p in poses_eval[:3]),
                "top5_success": any(p["success"] for p in poses_eval[:5]),
                "top1_rmsd": None if top1 is None else top1["rmsd"],
                "top1_pb_chem_valid": bool(top1 and top1["pb_chem_valid"]),
                "pb_chem_valid_pose_count": sum(
                    1 for p in poses_eval if p["pb_chem_valid"]
                ),
                "pb_chem_valid_pose_total": len(poses_eval),
                "top1_score": None if top1 is None else top1["score"],
                "top1_rescorer_r3_score": (
                    None if top1 is None else top1["rescorer_r3_score"]
                ),
                "poses": poses_eval,
                "torch_imported": bool("torch" in sys.modules),
            }
        # smina docking
        smina_out = run_dir / "smina_out.sdf"
        ok, err, smina_wall = _smina_dock(
            Path(case["receptor_pdb"]),
            Path(case["input_sdf"]),
            smina_out,
            case["pocket"],
        )
        if not ok:
            row["arms"]["smina"] = {
                "status": "failed",
                "error": err,
                "wall_sec": float(smina_wall),
            }
        else:
            row["arms"]["smina"] = _evaluate_smina_output(
                Path(case["crystal_sdf"]),
                Path(case["receptor_pdb"]),
                smina_out,
                crystal_mol,
                float(smina_wall),
            )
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


def _score_all_cases(cases: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    from step10_waveA_common import scoring_b0_r35

    affinity, _meta = _load_affinity_labels()
    results = {}
    for case in cases:
        pdb_id = case["pdb_id"]
        scores = scoring_b0_r35(
            Path(case["receptor_pdb"]), Path(case["crystal_sdf"]), case["pocket"]
        )
        smina_score, smina_err = smina_score_only(
            Path(case["receptor_pdb"]), Path(case["crystal_sdf"])
        )
        results[pdb_id] = {
            "affinity": float(affinity[pdb_id.lower()]),
            "B0": float(scores["B0"]),
            "R3.5-MC-B0": float(scores["R3_5_MC_B0"]),
            "smina": float(smina_score) if smina_score is not None else None,
            "smina_error": smina_err or None,
            "R3_5_delta": float(scores["R35_delta"]),
            "R2_delta": float(scores["R2_delta"]),
        }
    return results


def _ranking_power(
    score_rows: Mapping[str, Mapping[str, Any]],
    groups: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    method_results: dict[str, Any] = {}
    for method in ("B0", "R3.5-MC-B0", "smina"):
        group_results = []
        for group in groups:
            members = [
                cid for cid in group["members"] if cid in score_rows
            ]
            if len(members) < 2:
                continue
            aff = [float(score_rows[cid]["affinity"]) for cid in members]
            pred = [float(score_rows[cid][method]) for cid in members]
            binding_strength = [-v for v in pred]
            from step10_waveA_common import spearman_r

            group_results.append(
                {
                    "members": members,
                    "n": len(members),
                    "spearman_rho": spearman_r(binding_strength, aff),
                    "kendall_tau_b": kendall_tau_b(binding_strength, aff),
                }
            )
        method_results[method] = {
            "groups": group_results,
            "n_groups": len(group_results),
            "n_cases": sum(g["n"] for g in group_results),
            "eligible_groups_ge2": len(group_results),
            "eligible_groups_ge3": sum(1 for g in group_results if g["n"] >= 3),
        }
    return {"methods": method_results}


def _scoring_power(
    score_rows: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    ids = sorted(score_rows)
    affinity = [float(score_rows[cid]["affinity"]) for cid in ids]
    out: dict[str, Any] = {
        "n": len(ids),
        "affinity_units": "pKd/pKi",
        "affinity_label_stats": stats_block(affinity),
        "methods": {},
    }
    for method in ("B0", "R3.5-MC-B0", "smina"):
        values = [score_rows[cid][method] for cid in ids]
        valid = [(cid, float(v)) for cid, v in zip(ids, values) if v is not None]
        if len(valid) < 2:
            out["methods"][method] = {"n": len(valid)}
            continue
        valid_ids = [cid for cid, _ in valid]
        raw_scores = [v for _, v in valid]
        aff = [float(score_rows[cid]["affinity"]) for cid in valid_ids]
        binding = [-v for v in raw_scores]
        calib = linear_calibration_metrics(binding, aff)
        out["methods"][method] = {
            "n": len(valid),
            "score_units": "kcal/mol (smina Vina affinity)" if method == "smina" else "scorer_v2/R3.5 kcal/mol-like arbitrary units",
            "pearson_r_score_vs_affinity": pearson_r(raw_scores, aff),
            "pearson_r_binding_strength_vs_affinity": calib["pearson_r"],
            "spearman_rho_binding_strength_vs_affinity": calib["spearman_rho"],
            "kendall_tau_b_binding_strength_vs_affinity": calib["kendall_tau_b"],
            "rmse": calib["rmse"],
            "sd": calib["sd"],
            "target_sd": calib["target_sd"],
            "ols_affinity_on_binding_strength": {
                "slope": calib["slope"],
                "intercept": calib["intercept"],
                "residual_rmse_affinity_units": calib["rmse"],
                "residual_sd_affinity_units": calib["sd"],
            },
            "prediction_stats": stats_block(raw_scores),
        }
    return out


def _docking_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    out = {}
    for arm in ("B0", "R3.5-MC-B0", "smina"):
        arms = [
            row["arms"][arm]
            for row in rows
            if row.get("arms", {}).get(arm, {}).get("status") == "ok"
        ]
        top1 = sum(1 for a in arms if a.get("top1_success"))
        top3 = sum(1 for a in arms if a.get("top3_success"))
        top5 = sum(1 for a in arms if a.get("top5_success"))
        pb1 = sum(1 for a in arms if a.get("top1_pb_chem_valid"))
        pb_valid = sum(int(a.get("pb_chem_valid_pose_count", 0)) for a in arms)
        pb_total = sum(int(a.get("pb_chem_valid_pose_total", 0)) for a in arms)
        rmsds = [
            float(a["top1_rmsd"])
            for a in arms
            if isinstance(a.get("top1_rmsd"), (int, float))
            and math.isfinite(float(a["top1_rmsd"]))
        ]
        walls = [float(a.get("wall_sec", 0.0)) for a in arms]
        out[arm] = {
            "n_ok": len(arms),
            "top1_success": rate_block(top1, len(arms)),
            "top3_success": rate_block(top3, len(arms)),
            "top5_success": rate_block(top5, len(arms)),
            "top1_pb_chem_valid": rate_block(pb1, len(arms)),
            "all_poses_pb_chem_valid": rate_block(pb_valid, pb_total),
            "top1_rmsd": stats_block(rmsds),
            "wall_sec": stats_block(walls),
        }
    return out


def render_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Step 10 Wave 10A — CASF-2016 Local Baseline (scoring / ranking / docking power)",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False`",
        f"- **dataset coverage**: `{report['dataset']['receptor_complex_pdb_count_available_locally']}` / `{report['dataset']['unique_core_pdb_ids_available_for_ligands_affinity']}` CASF-2016 core complexes have local receptor/complex PDB coordinates (missing `{report['dataset']['missing_receptor_pdb_count']}` receptor PDBs); ligand reference pickles `{report['dataset']['reference_ligand_pickle_count']}`; affinity labels `{report['dataset']['affinity_values_count']}`.",
        f"- **affinity units**: {report['dataset']['affinity_metadata']['units']}; affinity file SHA-256 `{report['dataset']['affinity_metadata']['sha256']}`.",
        f"- **local structure set**: N=`{report['scoring_power']['n']}`; every number below is for this local subset only, NOT sealed-CASF-85 comparable.",
        "- **docking budget**: reduced fast screening `e=4, n_polish=8, refine=False, top_k=5, thread=4, spacing=0.30` (pipeline B0 and pipeline R3.5-MC-B0) and smina `--scoring vina --exhaustiveness 4 --num_modes 5 --seed 7 --cpu 4`; clearly reduced vs sealed e16/p32, not sealed-comparable.",
        "",
        "## Dataset provenance / gaps",
        "",
        f"- Dataset root: `{report['dataset']['dataset_root']}`; receptor gap: {report['dataset']['coverage_note']}",
        f"- Affinity source: `{report['dataset']['affinity_metadata']['path']}` (sha256 `{report['dataset']['affinity_metadata']['sha256']}`); ligand list `{report['dataset']['data_5_sdf_list_metadata']['path']}` (sha256 `{report['dataset']['data_5_sdf_list_metadata']['sha256']}`).",
        "",
        "## Scoring Power (crystal poses vs experimental affinity)",
        "",
        "| Method | N | Pearson r (binding strength=-score vs affinity) | Pearson r (raw score vs affinity) | RMSE (pKd/pKi, OLS) | SD (pKd/pKi, OLS) | target SD | OLS slope / intercept |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for method, m in report["scoring_power"]["methods"].items():
        if m.get("n", 0) < 2:
            lines.append(f"| `{method}` | {m.get('n')} | n/a | n/a | n/a | n/a | n/a | n/a |")
            continue
        lines.append(
            f"| `{method}` | {m['n']} | {m['pearson_r_binding_strength_vs_affinity']:.4f} | {m['pearson_r_score_vs_affinity']:.4f} | "
            f"{m['rmse']:.4f} | {m['sd']:.4f} | {m['target_sd']:.4f} | {m['ols_affinity_on_binding_strength']['slope']:.4f} / {m['ols_affinity_on_binding_strength']['intercept']:.4f} |"
        )
    lines.extend(
        [
            "",
            "## Ranking Power (natural local receptor sequence-identity groups >=0.85)",
            "",
            f"- Sequence identity grouping threshold `{SEQUENCE_GROUP_IDENTITY}`; local N=25 yields {len(report['ranking_power']['groups'])} groups; eligible >=2-ligand groups `{report['ranking_power']['n_groups_ge2']}`, >=3-ligand groups `{report['ranking_power']['n_groups_ge3']}` (not full 5-ligand CASF target groups because only 25/285 receptor structures are local).",
            "",
            "| Group | Members | B0 Spearman/Kendall | R3.5 Spearman/Kendall | smina Spearman/Kendall |",
            "|---|---|---:|---:|---:|",
        ]
    )
    groups = report["ranking_power"]["groups"]
    methods = report["ranking_power"]["methods"]
    for index, group in enumerate(groups):
        if group["size"] < 2:
            continue
        cells = []
        for method in ("B0", "R3.5-MC-B0", "smina"):
            gm = next(
                (
                    x
                    for x in methods[method]["groups"]
                    if x["members"] == group["members"]
                ),
                None,
            )
            if gm is None:
                cells.append("n/a")
            else:
                cells.append(
                    f"{gm['spearman_rho']:.3f} / {gm['kendall_tau_b']:.3f}"
                )
        lines.append(
            f"| G{index + 1} | {', '.join(group['members'])} | " + " | ".join(cells) + " |"
        )
    lines.extend(
        [
            "",
            "## Docking Power (Top-1/3/5 PB Chem-Valid & symmetry-corrected RMSD <=2.0 A)",
            "",
            "| Method | N | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Wall mean/med (s) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for method, m in report["docking_power"].items():
        lines.append(
            f"| `{method}` | {m['n_ok']} | {m['top1_success']['success']}/{m['top1_success']['n']} ({m['top1_success']['pct']:.1f}%) | "
            f"{m['top3_success']['success']}/{m['top3_success']['n']} | {m['top5_success']['success']}/{m['top5_success']['n']} | "
            f"{m['top1_pb_chem_valid']['success']}/{m['top1_pb_chem_valid']['n']} | {m['all_poses_pb_chem_valid']['success']}/{m['all_poses_pb_chem_valid']['n']} | "
            f"{m['top1_rmsd']['median']:.3f} / {m['top1_rmsd']['mean']:.3f} | {m['wall_sec']['mean']:.3f} / {m['wall_sec']['median']:.3f} |"
        )
    lines.extend(
        [
            "",
            "## Sealed reference numbers (existing sealed evidence, cited not recomputed, not conflated with local N=25)",
            "",
            f"- `step9_waveA_guided_e16_report.json` sha256 `{report['sealed_reference']['source_sha256']}` CASF-85 A0 (flagship e16/p32): Top-1 {report['sealed_reference']['casf85_A0']['top1_success']} ({report['sealed_reference']['casf85_A0']['top1_pct']:.1f}%), Top-3 {report['sealed_reference']['casf85_A0']['top3_success']}, Top-5 {report['sealed_reference']['casf85_A0']['top5_success']}, Top-1 RMSD mean/median {report['sealed_reference']['casf85_A0']['rmsd_mean']:.3f}/{report['sealed_reference']['casf85_A0']['rmsd_median']:.3f} A, PB Chem-Valid top1 85/85.",
            "- Those sealed numbers belong to a different cohort (CASF-85, flagship e16/p32, prior environment) and must not be compared numerically to this local N=25 reduced-budget diagnostic.",
            "",
            "## Honest gaps and limitations",
            "",
            "- Only 25 of 285 CASF-2016 receptor/complex PDB structures are locally present; scoring/ranking/docking numbers cover N=25 and the 260 missing receptor structures are reported, not fabricated or downloaded.",
            "- Budget is reduced (e4/p8/refine=False, smina exhaustiveness 4) and not sealed-comparable; R3.5-MC-B0 crystal-pose scoring uses single-pose R2 feature normalization and `B0 + R3.5_delta`.",
            "- Ranking groups are derived by local receptor sequence identity >=0.85 because the original 57-target CASF grouping metadata is not present locally; only 4 multi-ligand groups (sizes 4,3,3,2) and 13 singletons are available.",
            "- All claim flags are False; uncalibrated research diagnostic only.",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 10A CASF-2016 local baseline")
    parser.add_argument("--work-root", default=str(DEFAULT_WORK_ROOT))
    parser.add_argument("--report-json", default=DEFAULT_JSON)
    parser.add_argument("--report-md", default=DEFAULT_MD)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--threads-per-worker", type=int, default=4)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--reaudit-smina", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)
    work_root = Path(args.work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    dataset = _dataset_inventory()
    complete = list(dataset["complete_cases"])
    if args.limit > 0:
        complete = complete[: int(args.limit)]
    cases = []
    for pdb_id in complete:
        cases.append(_case_paths(work_root, pdb_id))
    manifest = {
        "schema_id": SCHEMA_ID,
        "dataset": dataset,
        "n_cases_prepared": len(cases),
        "cases": cases,
    }
    (work_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"casf2016: complete_local={len(dataset['complete_cases'])} prepared={len(cases)}",
        flush=True,
    )
    score_rows_path = work_root / "scoring_rows.json"
    if args.resume and score_rows_path.is_file():
        score_rows = json.loads(score_rows_path.read_text(encoding="utf-8"))
    else:
        score_rows = _score_all_cases(cases)
        score_rows_path.write_text(
            json.dumps(score_rows, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    # preserve numeric types when reloading
    score_rows = {str(k): dict(v) for k, v in score_rows.items()}
    groups = _sequence_groups(cases)
    scoring_power = _scoring_power(score_rows)
    ranking = _ranking_power(score_rows, groups)
    ranking["groups"] = groups
    ranking["n_groups_ge2"] = sum(1 for g in groups if g["size"] >= 2)
    ranking["n_groups_ge3"] = sum(1 for g in groups if g["size"] >= 3)
    ranking["eligibility"] = (
        "connected components under pairwise longest-chain receptor sequence "
        f"difflib matching-block identity >= {SEQUENCE_GROUP_IDENTITY}; "
        "Spearman/Kendall computed within each group with >=2 cases (binding "
        "strength = -score)"
    )
    outcomes_path = work_root / "docking_outcomes.jsonl"
    rows_by_id: dict[str, dict[str, Any]] = {}
    if args.resume and outcomes_path.is_file():
        for line in outcomes_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                parsed = json.loads(line)
                rows_by_id[str(parsed["pdb_id"])] = parsed
    else:
        outcomes_path.write_text("", encoding="utf-8")
    if args.reaudit_smina and rows_by_id:
        Chem, _, _ = load_rdkit()
        reaudited = 0
        for case in cases:
            cid = case["pdb_id"]
            row = rows_by_id.get(cid)
            if row is None:
                continue
            smina_out = work_root / "docking" / cid / "smina_out.sdf"
            if not smina_out.is_file():
                continue
            arm = row.get("arms", {}).get("smina", {})
            if arm.get("status") != "ok":
                continue
            try:
                crystal_mol = Chem.SDMolSupplier(
                    str(case["crystal_sdf"]), removeHs=False, sanitize=True
                )[0]
                wall = float(arm.get("wall_sec", 0.0))
                row["arms"]["smina"] = _evaluate_smina_output(
                    Path(case["crystal_sdf"]),
                    Path(case["receptor_pdb"]),
                    smina_out,
                    crystal_mol,
                    wall,
                )
                reaudited += 1
            except Exception as exc:
                print(f"casf2016: reaudit-smina failed {cid}: {exc}", flush=True)
        outcomes_path.write_text(
            "\n".join(
                json.dumps(
                    rows_by_id[cid], allow_nan=False, sort_keys=True, separators=(",", ":")
                )
                for cid in sorted(rows_by_id)
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"casf2016: reaudited smina cases={reaudited}", flush=True)
    pending = [
        case
        for case in cases
        if case["pdb_id"] not in rows_by_id
        or rows_by_id[case["pdb_id"]].get("status") != "ok"
    ]
    if pending:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(
            max_workers=int(args.workers),
            mp_context=ctx,
            initializer=_worker_init,
            initargs=(int(args.threads_per_worker),),
        ) as executor:
            futures = {
                executor.submit(
                    process_docking_case,
                    {"case": case, "work_root": str(work_root)},
                ): case["pdb_id"]
                for case in pending
            }
            for future in as_completed(futures):
                cid = futures[future]
                try:
                    row = future.result()
                except Exception as exc:
                    row = {
                        "pdb_id": cid,
                        "status": "failed",
                        "error": f"worker_exc: {type(exc).__name__}: {exc}",
                        "arms": {},
                    }
                rows_by_id[cid] = row
                with outcomes_path.open("a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(
                            row, allow_nan=False, sort_keys=True, separators=(",", ":")
                        )
                        + "\n"
                    )
                print(
                    f"casf2016: docking done {len(rows_by_id)}/{len(cases)} "
                    f"case={cid} status={row.get('status')} err={str(row.get('error'))[:120]}",
                    flush=True,
                )
    rows = [rows_by_id[c["pdb_id"]] for c in cases if c["pdb_id"] in rows_by_id]
    docking_power = _docking_summary(rows)
    seal_path = Path(
        "benchmarks/docking_search_v2/evidence/step9_waveA_guided_e16_report.json"
    )
    sealed = {}
    if seal_path.is_file():
        seal_payload = json.loads(seal_path.read_text(encoding="utf-8"))
        casf_a0 = (
            seal_payload.get("cohorts", {})
            .get("CASF-85", {})
            .get("configs", {})
            .get("A0", {})
        )
        sealed = {
            "source_path": str(seal_path.resolve()),
            "source_sha256": sha256_file(seal_path),
            "casf85_A0": {
                "top1_success": casf_a0.get("success_top1", {}).get("success"),
                "top1_pct": casf_a0.get("success_top1", {}).get("pct"),
                "top3_success": casf_a0.get("success_top3", {}).get("success"),
                "top5_success": casf_a0.get("success_top5", {}).get("success"),
                "rmsd_mean": casf_a0.get("top1_rmsd", {}).get("mean"),
                "rmsd_median": casf_a0.get("top1_rmsd", {}).get("median"),
            },
        }
    report = {
        "schema_id": SCHEMA_ID,
        **CLAIM_FLAGS,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset": dataset,
        "protocol": {
            "pipeline_budget": {
                "B0": B0_PIPELINE_CONFIG,
                "R3.5-MC-B0": PIPELINE_EVAL_CONFIG,
            },
            "smina_dock": SMINA_DOCK_CONFIG,
            "budget_label": "reduced_fast_screening_not_sealed_comparable",
            "parallel_execution": {
                "workers": int(args.workers),
                "threads_per_worker": int(args.threads_per_worker),
            },
            "scoring_definition": {
                "B0": "scorer_v2 total_score on crystal pose",
                "R3.5-MC-B0": "B0 + R3.5 Multichannel Pair/Pose residual delta (single-pose R2 feature normalization)",
                "smina": "smina.static --scoring vina --score_only on crystal pose",
                "calibration": "binding_strength=-score; affinity = intercept + slope * binding_strength OLS; RMSE/SD in pKd/pKi units",
            },
            "docking_definition": "pipeline B0 arm has R2/R3 disabled; pipeline R3.5 arm has R2/R3 enabled; smina --cpu 4; Top-1/Top-3/Top-5 success = PB Chem-Valid & symmetry-corrected heavy-atom RMSD <=2.0 A",
            "input_perturbation": "deterministic rigid quaternion+translation perturbation around crystal ligand centroid (seed from case_id; max translation 1.5 A); same input SDF used for all arms",
        },
        "manifest_path": str(work_root / "manifest.json"),
        "manifest_sha256": sha256_file(work_root / "manifest.json"),
        "scoring_rows": score_rows,
        "scoring_power": scoring_power,
        "ranking_power": ranking,
        "docking_outcomes": rows,
        "docking_power": docking_power,
        "docking_coverage": {
            "n_attempted": len(cases),
            "n_ok": sum(1 for r in rows if r.get("status") == "ok"),
            "failures": [
                {"pdb_id": r.get("pdb_id"), "error": r.get("error")}
                for r in rows
                if r.get("status") != "ok"
            ],
        },
        "sealed_reference": sealed,
        "limitations": [
            "Only 25/285 CASF-2016 receptor/complex PDB structures are locally available; 260 missing receptor structures are an explicit gap.",
            "Reduced fast budget (e4/p8/refine=False; smina exhaustiveness 4) is not sealed-e16/p32 comparable.",
            "Ranking groups derived by local receptor sequence identity >=0.85 (4 multi-ligand groups, 13 singletons); original CASF target grouping metadata absent locally.",
            "R3.5-MC-B0 crystal-pose score uses single-pose R2 feature normalization; local crystal-ligand/extraction reconstruction may differ slightly from sealed manifests.",
            "All claim flags False; diagnostic only, no claim promotion.",
        ],
    }
    write_json_md(report, render_markdown(report), Path(args.report_json), Path(args.report_md))
    print(
        f"casf2016: wrote {args.report_json} and {args.report_md} "
        f"docking_ok={report['docking_coverage']['n_ok']}/{len(cases)}",
        flush=True,
    )
    return 0 if report["docking_coverage"]["n_ok"] == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
