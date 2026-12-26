#!/usr/bin/env python3
"""Step 10 Wave 10B — controlled N=25 CASF-2016 local gap diagnosis.

Same 25 locally available CASF-2016 receptor complexes as Wave 10A; compare
pipeline e=4/p=8 vs flagship e=16/p=32 (same R2/R3 scoring chain, top_k=5,
thread=1 per worker across 8 workers) and smina (--cpu 4, exhaustiveness 4,
num_modes 5, seed 7) on identical prepared inputs/pockets/PB audit.
All claims false; diagnostic only.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import multiprocessing as mp
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any, Mapping, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from step10_waveA_common import (  # noqa: E402
    CASF_ROOT,
    CLAIM_FLAGS,
    SMINA_BIN,
    audit_poses_with_pb,
    deterministic_rigid_transform,
    load_rdkit,
    mol_heavy_coords,
    parse_pdb_receptor_clean,
    pocket_from_heavy_coords,
    read_pickle_mol,
    sha256_file,
    symmetry_rmsd_mols,
    write_all_atom_pdb,
    write_sdf_coords,
    write_sdf_mol,
)
from step10_waveA_casf2016_baseline import (  # noqa: E402
    _evaluate_smina_output,
    _write_pose_sdf,
)

WORK_ROOT = Path("/tmp/step10_waveB/n25_diag")
OUT_JSON = WORK_ROOT / "n25_diagnosis.json"
OUT_MD = WORK_ROOT / "n25_diagnosis.md"
BUDGETS = {
    "e4_p8": {"ils_exhaustiveness": 4, "ils_n_polish": 8},
    "e16_p32": {"ils_exhaustiveness": 16, "ils_n_polish": 32},
}
COMMON_PIPELINE = {
    "top_k": 5,
    "refine": False,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_mc_steps": 0,
    "ils_thread_count": 1,
    "ils_grid_spacing": 0.30,
    "rescorer_r2_enabled": True,
    "rescorer_r2_model": "default",
    "rescorer_r3_model": "r35",
}
SMINA_CONFIG = {"exhaustiveness": 4, "num_modes": 5, "seed": 7, "cpu": 4}


def _set_threads(n: int = 1) -> None:
    for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "RAYON_NUM_THREADS"):
        os.environ[k] = str(max(1, int(n)))


def _prepare_cases() -> list[dict[str, Any]]:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    cases_dir = WORK_ROOT / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)
    cases = []
    for d in sorted(CASF_ROOT.iterdir()):
        if not d.is_dir() or d.name == "data_5_sdf":
            continue
        pid = d.name
        pdb_files = sorted(d.glob("*.pdb"))
        if not pdb_files:
            continue
        raw_pdb = next((p for p in pdb_files if "receptor" in p.name), pdb_files[0])
        pickle_path = CASF_ROOT / "data_5_sdf" / f"{pid}_ligand"
        if not pickle_path.is_file():
            pickle_path = CASF_ROOT / "data_5_sdf" / pid
        if not pickle_path.is_file():
            continue
        cdir = cases_dir / pid
        cdir.mkdir(exist_ok=True)
        receptor = cdir / "receptor.pdb"
        crystal = cdir / "crystal.sdf"
        inp = cdir / "input.sdf"
        pocket_json = cdir / "pocket.json"
        parsed, _ = parse_pdb_receptor_clean(raw_pdb.read_text(errors="ignore"), keep_metals=True)
        write_all_atom_pdb(parsed, receptor)
        mol = read_pickle_mol(pickle_path)
        write_sdf_mol(mol, crystal, name=f"{pid}_crystal")
        pocket = pocket_from_heavy_coords(mol_heavy_coords(mol), padding=8.0, min_size=18.0)
        pocket_json.write_text(json.dumps(pocket, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        moved, _tr = deterministic_rigid_transform(mol, f"casf2016:{pid}", max_translation=1.5)
        write_sdf_coords(mol, moved, inp, name=f"{pid}_input")
        cases.append({
            "pdb_id": pid,
            "receptor_pdb": str(receptor),
            "receptor_pdb_sha256": sha256_file(receptor),
            "crystal_sdf": str(crystal),
            "crystal_sdf_sha256": sha256_file(crystal),
            "input_sdf": str(inp),
            "input_sdf_sha256": sha256_file(inp),
            "pocket": pocket,
            "pocket_json": str(pocket_json),
            "heavy_atoms": int(len(mol_heavy_coords(mol))),
        })
    (WORK_ROOT / "cases_manifest.json").write_text(
        json.dumps({"n_cases": len(cases), "cases": cases}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return cases


def _pipeline_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    _set_threads(1)
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    case = dict(task["case"])
    budget_name = str(task["budget"])
    pid = case["pdb_id"]
    out_dir = WORK_ROOT / "runs" / budget_name / pid
    if out_dir.exists():
        shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    try:
        cfg = {**COMMON_PIPELINE, **BUDGETS[budget_name]}
        result = run_docking_pipeline(
            case["receptor_pdb"],
            case["input_sdf"],
            out_dir,
            pocket=case["pocket"],
            scorer_v2_config=ScorerV2Config(),
            receptor_cleaning="rcsb_opt_in",
            post_relax=False,
            **cfg,
        )
        wall = time.perf_counter() - started
        if result.get("status") != "ok":
            return {"pdb_id": pid, "budget": budget_name, "status": "failed", "error": str(result.get("error")), "wall_sec": wall}
        top_poses = json.loads(Path(result["top_poses_json_path"]).read_text(encoding="utf-8")).get("poses", [])[:5]
        Chem, _, _ = load_rdkit()
        crystal_mol = Chem.SDMolSupplier(str(case["crystal_sdf"]), removeHs=False, sanitize=True)[0]
        coords_list = [[[float(v) for v in xyz] for xyz in p["coordinates"]] for p in top_poses]
        if not coords_list:
            return {"pdb_id": pid, "budget": budget_name, "status": "failed", "error": "no_top_poses", "wall_sec": wall}
        out_sdf = out_dir / "top5.sdf"
        _write_pose_sdf(Path(case["input_sdf"]), coords_list, out_sdf, [f"{pid}_{budget_name}_rank{i+1}" for i in range(len(coords_list))])
        audited, pb_sec = audit_poses_with_pb(out_sdf, Path(case["crystal_sdf"]), Path(case["receptor_pdb"]))
        poses_eval = []
        for i, pose in enumerate(top_poses):
            pose_mol = Chem.SDMolSupplier(str(out_sdf), removeHs=False, sanitize=True)[i]
            rmsd = symmetry_rmsd_mols(pose_mol, crystal_mol)
            pb_valid, pb_fails = audited.get(i, (False, ["not_audited"]))
            poses_eval.append({
                "rank": i + 1,
                "candidate_id": str(pose.get("candidate_id", "")),
                "score": float(pose.get("score", 0.0)),
                "rescorer_r3_score": float(pose.get("rescorer_r3_score", pose.get("rescore_score", pose.get("score", 0.0)))),
                "rmsd": rmsd,
                "pb_chem_valid": bool(pb_valid),
                "pb_fails": list(pb_fails),
                "success": bool(pb_valid and rmsd is not None and float(rmsd) <= 2.0),
            })
        def best_idx(key: str) -> int:
            return int(np.argmin([p[key] for p in poses_eval]))
        ib0, ir35 = best_idx("score"), best_idx("rescorer_r3_score")
        b0_p = poses_eval[ib0]
        r35_p = poses_eval[ir35]
        return {
            "pdb_id": pid,
            "budget": budget_name,
            "status": "ok",
            "error": None,
            "wall_sec": wall,
            "pb_eval_sec": pb_sec,
            "n_candidates": len(poses_eval),
            "n_polished": int(result.get("n_polished", len(poses_eval)) or len(poses_eval)),
            "arms": {
                "B0": {
                    "candidate_index": ib0,
                    "top1_success": bool(b0_p["success"]),
                    "top3_success": any(p["success"] for p in sorted(poses_eval, key=lambda p: p["score"])[:3]),
                    "top5_success": any(p["success"] for p in sorted(poses_eval, key=lambda p: p["score"])[:5]),
                    "top1_rmsd": b0_p["rmsd"],
                    "top1_pb_chem_valid": b0_p["pb_chem_valid"],
                    "top1_pb_fails": b0_p["pb_fails"],
                },
                "R3.5-MC-B0": {
                    "candidate_index": ir35,
                    "top1_success": bool(r35_p["success"]),
                    "top3_success": any(p["success"] for p in sorted(poses_eval, key=lambda p: p["rescorer_r3_score"])[:3]),
                    "top5_success": any(p["success"] for p in sorted(poses_eval, key=lambda p: p["rescorer_r3_score"])[:5]),
                    "top1_rmsd": r35_p["rmsd"],
                    "top1_pb_chem_valid": r35_p["pb_chem_valid"],
                    "top1_pb_fails": r35_p["pb_fails"],
                },
            },
            "poses": poses_eval,
        }
    except Exception as exc:
        return {"pdb_id": pid, "budget": budget_name, "status": "failed", "error": f"{type(exc).__name__}: {exc}", "wall_sec": time.perf_counter() - started}


def _smina_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    case = dict(task["case"])
    pid = case["pdb_id"]
    out_dir = WORK_ROOT / "runs" / "smina" / pid
    if out_dir.exists():
        shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_sdf = out_dir / "smina_out.sdf"
    center = case["pocket"]["center"]
    size = case["pocket"]["size"]
    cmd = [
        str(SMINA_BIN), "-r", str(case["receptor_pdb"]), "-l", str(case["input_sdf"]),
        "--scoring", "vina", "--exhaustiveness", str(SMINA_CONFIG["exhaustiveness"]),
        "--num_modes", str(SMINA_CONFIG["num_modes"]), "--seed", str(SMINA_CONFIG["seed"]),
        "--cpu", str(SMINA_CONFIG["cpu"]),
        "--center_x", f"{float(center[0]):.4f}", "--center_y", f"{float(center[1]):.4f}", "--center_z", f"{float(center[2]):.4f}",
        "--size_x", f"{float(size[0]):.4f}", "--size_y", f"{float(size[1]):.4f}", "--size_z", f"{float(size[2]):.4f}",
        "-o", str(out_sdf),
    ]
    started = time.perf_counter()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        wall = time.perf_counter() - started
        if proc.returncode != 0 or not out_sdf.is_file():
            return {"pdb_id": pid, "status": "failed", "error": (proc.stderr or proc.stdout)[-500:], "wall_sec": wall}
        Chem, _, _ = load_rdkit()
        crystal_mol = Chem.SDMolSupplier(str(case["crystal_sdf"]), removeHs=False, sanitize=True)[0]
        arm = _evaluate_smina_output(Path(case["crystal_sdf"]), Path(case["receptor_pdb"]), out_sdf, crystal_mol, wall)
        return {"pdb_id": pid, "status": "ok", "error": None, "wall_sec": wall, "arm": arm}
    except Exception as exc:
        return {"pdb_id": pid, "status": "failed", "error": f"{type(exc).__name__}: {exc}", "wall_sec": time.perf_counter() - started}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="N25 controlled CASF gap diagnosis")
    parser.add_argument("--skip-pipeline", action="store_true")
    parser.add_argument("--skip-smina", action="store_true")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--smina-workers", type=int, default=2)
    args = parser.parse_args(argv)
    cases = _prepare_cases()
    print(f"n25_diag: cases={len(cases)}", flush=True)
    pipe_path = WORK_ROOT / "pipeline_rows.jsonl"
    if not args.skip_pipeline:
        existing = {}
        if pipe_path.is_file():
            for line in pipe_path.read_text().splitlines():
                if line.strip():
                    r = json.loads(line)
                    existing[(r["budget"], r["pdb_id"])] = r
        tasks = [{"case": c, "budget": b} for c in cases for b in BUDGETS if (b, c["pdb_id"]) not in existing or existing[(b, c["pdb_id"])].get("status") != "ok"]
        if tasks:
            ctx = mp.get_context("spawn")
            with ProcessPoolExecutor(max_workers=args.workers, mp_context=ctx) as ex:
                fmap = {ex.submit(_pipeline_worker, t): (t["budget"], t["case"]["pdb_id"]) for t in tasks}
                done = 0
                for fut in as_completed(fmap):
                    key = fmap[fut]
                    try:
                        row = fut.result()
                    except Exception as exc:
                        row = {"pdb_id": key[1], "budget": key[0], "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
                    existing[key] = row
                    with pipe_path.open("a", encoding="utf-8") as h:
                        h.write(json.dumps(row, allow_nan=False, sort_keys=True) + "\n")
                    done += 1
                    if done % 10 == 0 or done == len(tasks):
                        print(f"n25_diag pipeline: {done}/{len(tasks)} ok={sum(1 for r in existing.values() if r.get('status')=='ok')}", flush=True)
        pipe_rows = list(existing.values())
    else:
        pipe_rows = [json.loads(line) for line in pipe_path.read_text().splitlines() if line.strip()] if pipe_path.is_file() else []
    smina_path = WORK_ROOT / "smina_rows.jsonl"
    smina_rows = {}
    if not args.skip_smina:
        if smina_path.is_file():
            for line in smina_path.read_text().splitlines():
                if line.strip():
                    r = json.loads(line)
                    smina_rows[r["pdb_id"]] = r
        pending = [c for c in cases if c["pdb_id"] not in smina_rows or smina_rows[c["pdb_id"]].get("status") != "ok"]
        if pending:
            ctx = mp.get_context("spawn")
            with ProcessPoolExecutor(max_workers=args.smina_workers, mp_context=ctx) as ex:
                fmap = {ex.submit(_smina_worker, {"case": c}): c["pdb_id"] for c in pending}
                done = 0
                for fut in as_completed(fmap):
                    pid = fmap[fut]
                    try:
                        row = fut.result()
                    except Exception as exc:
                        row = {"pdb_id": pid, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
                    smina_rows[pid] = row
                    with smina_path.open("a", encoding="utf-8") as h:
                        h.write(json.dumps(row, allow_nan=False, sort_keys=True) + "\n")
                    done += 1
                    if done % 5 == 0 or done == len(pending):
                        print(f"n25_diag smina: {done}/{len(pending)}", flush=True)
    else:
        if smina_path.is_file():
            smina_rows = {
                json.loads(line)["pdb_id"]: json.loads(line)
                for line in smina_path.read_text().splitlines()
                if line.strip()
            }
    # analyze
    rows_by_budget: dict[str, dict[str, dict[str, Any]]] = {}
    for r in pipe_rows:
        rows_by_budget.setdefault(str(r["budget"]), {})[str(r["pdb_id"])] = r
    smina_ok = {pid: r for pid, r in smina_rows.items() if r.get("status") == "ok"}
    summary: dict[str, Any] = {"n_cases": len(cases), "budgets": {}, "smina": {}, "per_case": [], "diagnosis": {}}
    for budget in BUDGETS:
        br = rows_by_budget.get(budget, {})
        if not br:
            continue
        bsum = {"n_ok": sum(1 for r in br.values() if r.get("status") == "ok"), "arms": {}}
        for arm in ("B0", "R3.5-MC-B0"):
            vals = [r["arms"][arm] for r in br.values() if r.get("status") == "ok" and arm in r.get("arms", {})]
            rmsds = [float(v["top1_rmsd"]) for v in vals if isinstance(v.get("top1_rmsd"), (int, float))]
            bsum["arms"][arm] = {
                "n": len(vals),
                "top1_success": sum(1 for v in vals if v["top1_success"]),
                "top3_success": sum(1 for v in vals if v["top3_success"]),
                "top5_success": sum(1 for v in vals if v["top5_success"]),
                "pb_top1": sum(1 for v in vals if v["top1_pb_chem_valid"]),
                "median_rmsd": float(np.median(rmsds)) if rmsds else None,
                "mean_rmsd": float(np.mean(rmsds)) if rmsds else None,
            }
        walls = [float(r.get("wall_sec", 0.0)) for r in br.values() if r.get("status") == "ok"]
        bsum["wall_mean_sec"] = float(np.mean(walls)) if walls else None
        summary["budgets"][budget] = bsum
    if smina_ok:
        vals = [r["arm"] for r in smina_ok.values()]
        rmsds = [float(v["top1_rmsd"]) for v in vals if isinstance(v.get("top1_rmsd"), (int, float))]
        summary["smina"] = {
            "n": len(vals),
            "top1_success": sum(1 for v in vals if v["top1_success"]),
            "top3_success": sum(1 for v in vals if v["top3_success"]),
            "top5_success": sum(1 for v in vals if v["top5_success"]),
            "pb_top1": sum(1 for v in vals if v["top1_pb_chem_valid"]),
            "median_rmsd": float(np.median(rmsds)) if rmsds else None,
            "mean_rmsd": float(np.mean(rmsds)) if rmsds else None,
            "wall_mean_sec": float(np.mean([float(r.get("wall_sec", 0.0)) for r in smina_ok.values()])),
        }
    for c in cases:
        pid = c["pdb_id"]
        rec = {"pdb_id": pid, "budgets": {}, "smina": None}
        for budget in BUDGETS:
            r = rows_by_budget.get(budget, {}).get(pid)
            if r and r.get("status") == "ok":
                rec["budgets"][budget] = {
                    "n_candidates": r.get("n_candidates"),
                    "B0": {k: r["arms"]["B0"][k] for k in ("top1_success", "top5_success", "top1_rmsd", "top1_pb_chem_valid")},
                    "R3.5-MC-B0": {k: r["arms"]["R3.5-MC-B0"][k] for k in ("top1_success", "top5_success", "top1_rmsd", "top1_pb_chem_valid")},
                }
        if pid in smina_ok:
            a = smina_ok[pid]["arm"]
            rec["smina"] = {k: a[k] for k in ("top1_success", "top3_success", "top5_success", "top1_rmsd", "top1_pb_chem_valid")}
        summary["per_case"].append(rec)
    # failure decomposition for R3.5 at each budget vs smina
    diag = {}
    for budget in BUDGETS:
        br = rows_by_budget.get(budget, {})
        r35_fail = []
        pool_fail = 0
        ranking_fail = 0
        pb_invalid_fail = 0
        for pid, r in br.items():
            if r.get("status") != "ok":
                continue
            a = r["arms"]["R3.5-MC-B0"]
            if not a["top1_success"]:
                r35_fail.append(pid)
                if not a["top5_success"]:
                    pool_fail += 1
                else:
                    ranking_fail += 1
                if not a["top1_pb_chem_valid"]:
                    pb_invalid_fail += 1
        sm_fail = [pid for pid, r in smina_ok.items() if not r["arm"]["top1_success"]]
        diag[budget] = {
            "r35_top1_fail_count": len(r35_fail),
            "r35_fail_case_ids": sorted(r35_fail),
            "r35_fail_search_pool_no_top5_success": pool_fail,
            "r35_fail_ranking_top5_has_success": ranking_fail,
            "r35_fail_top1_pb_invalid": pb_invalid_fail,
            "smina_fail_count": len(sm_fail),
            "smina_fail_case_ids": sorted(sm_fail),
        }
    summary["diagnosis"] = diag
    summary["protocol"] = {
        "budgets": BUDGETS,
        "common_pipeline": COMMON_PIPELINE,
        "smina": SMINA_CONFIG,
        "workers": args.workers,
        "smina_workers": args.smina_workers,
        "claim_safe": False,
        **CLAIM_FLAGS,
    }
    OUT_JSON.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("n25_diag: wrote", OUT_JSON, flush=True)
    print(json.dumps({"budgets": summary["budgets"], "smina": summary["smina"], "diagnosis": summary["diagnosis"]}, indent=1), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
