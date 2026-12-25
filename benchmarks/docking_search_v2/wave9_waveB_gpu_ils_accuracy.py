#!/usr/bin/env python3
"""Step 9 Wave B GPU-resident ILS accuracy / PoseBusters non-regression probe.

Compares the ROCm gfx1030 GPU ILS provider (cold grid, f32 grid + CPU exact
f64 polish) against the Wave A Optimized-AVX2 x86-64-v3 native CPU control on
the deterministic first 30 CASF-85 cases (case_id ascending, identical cohort
rule to step8/Wave A).  Top-1 symmetry-corrected heavy-atom RMSD <= 2.0 A
success and external PoseBusters 0.3.1 (config='redock') Chem-Valid are
computed for both arms.  All claim flags remain False.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
import traceback

import numpy as np

MANIFEST = Path("/tmp/betelgeuze_casf85/manifest.json")
SCHEMA_ID = "betelgeuze.step9_waveB_gpu_ils_accuracy/1.0.0"
PROTOCOL_ID = "step9-waveB-gpu-ils-casf85-30-flagship-e16-p32/1.0.0"
FLAGSHIP = {
    "master_seed": 7,
    "exhaustiveness": 16,
    "mc_steps": 0,
    "grid_spacing": 0.30,
    "grid_margin": 3.0,
    "n_polish": 32,
    "cluster_rmsd": 1.0,
    "thread_count": 4,
    "mc_bfgs_iters": 30,
    "polish_bfgs_iters": 120,
    "grid_precision": "f32",
}
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cohort_cases(count: int = 30) -> list[dict]:
    document = json.loads(MANIFEST.read_text(encoding="utf-8"))
    normalized = []
    for case in document.get("cases", []):
        cid = str(case.get("case_id") or case.get("pdb_id"))
        pocket = case.get("pocket")
        if not isinstance(pocket, dict):
            pocket = json.loads(Path(case["pocket_json"]).read_text(encoding="utf-8"))
        normalized.append({
            "case_id": cid,
            "pdb_id": str(case.get("pdb_id")),
            "receptor_pdb": str(case["receptor_pdb"]),
            "init_sdf": str(case["init_sdf"]),
            "crystal_sdf": str(case["crystal_sdf"]),
            "pocket": {
                "center": [float(v) for v in pocket["center"]],
                "size": [float(v) for v in pocket["size"]],
            },
        })
    normalized.sort(key=lambda c: c["case_id"])
    return normalized[:count]


def _load_case(case: dict):
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_app.docking_scoring import prepare_scoring_systems
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
    from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

    lig = dp._load_structure(Path(case["init_sdf"]), "ligand", backend="numpy")
    rec = dp._load_structure(
        Path(case["receptor_pdb"]), "receptor", backend="numpy",
        altloc_policy="reject", connectivity_policy="reject_unrepresented",
    )
    pocket = case["pocket"]
    prec, plig, _meta = prepare_scoring_systems(rec, lig, pocket=pocket)
    topo = detect_nested_rotatable_bonds(plig)
    sess = ScorerV2Session(
        prec, plig, pocket["center"], pocket["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    coords = np.ascontiguousarray(plig.coordinates_np[0], dtype=np.float64)
    return {
        "case_id": case["case_id"],
        "case": case,
        "sess": sess,
        "ref_coords": coords,
        "heavy_mask": list(topo.heavy_mask),
        "bonds": list(topo.bonds),
        "rotatable_bonds": list(topo.rotatable_bonds),
        "n_atoms": int(plig.atom_count),
        "n_rot": int(topo.n_rot),
    }


def _symmetry_rmsd(pred_coordinates, init_sdf: str, crystal_sdf: str):
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdMolAlign

    RDLogger.DisableLog("rdApp.*")
    try:
        template = Chem.SDMolSupplier(init_sdf, removeHs=False, sanitize=True)[0]
        crystal = Chem.SDMolSupplier(crystal_sdf, removeHs=False, sanitize=True)[0]
        if template is None or crystal is None:
            return None
        template_noh = Chem.RemoveHs(Chem.Mol(template))
        heavy_idx = [a.GetIdx() for a in template.GetAtoms() if a.GetAtomicNum() > 1]
        crystal_noh = Chem.RemoveHs(Chem.Mol(crystal))
        mol = Chem.Mol(template_noh)
        conf = mol.GetConformer()
        for target_index, source_index in enumerate(heavy_idx):
            xyz = pred_coordinates[source_index]
            conf.SetAtomPosition(target_index, (float(xyz[0]), float(xyz[1]), float(xyz[2])))
        try:
            return float(rdMolAlign.CalcRMS(mol, crystal_noh, maxMatches=1000))
        except Exception:
            return float(rdMolAlign.GetBestRMS(Chem.Mol(mol), Chem.Mol(crystal_noh), maxMatches=1000))
    except Exception:
        return None


def _write_sdf_from_coords(init_sdf: str, coords, out_path: Path) -> bool:
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")
    try:
        mol = Chem.SDMolSupplier(init_sdf, removeHs=False, sanitize=False)[0]
        if mol is None or mol.GetNumAtoms() != len(coords):
            return False
        conf = mol.GetConformer()
        for i, xyz in enumerate(coords):
            conf.SetAtomPosition(i, (float(xyz[0]), float(xyz[1]), float(xyz[2])))
        writer = Chem.SDWriter(str(out_path))
        writer.SetForceV3000(False)
        writer.write(mol)
        writer.close()
        return out_path.is_file()
    except Exception:
        return False


def _pb_audit(init_sdf: str, crystal_sdf: str, receptor_pdb: str, coords, tmpdir: Path):
    from posebusters import PoseBusters

    top1_sdf = tmpdir / "top1_for_pb.sdf"
    if not _write_sdf_from_coords(init_sdf, coords, top1_sdf):
        return {"pb_eval_ok": False, "pb_chem_valid": False, "pb_fails": ["top1_sdf_write_failed"],
                "pb_error": "unable to write top1 SDF"}
    try:
        frame = PoseBusters(config="redock").bust([str(top1_sdf)], crystal_sdf, receptor_pdb)
        row = frame.iloc[0]
        fails = [
            str(col) for col in frame.columns
            if col not in {"rmsd_≤_2å", "rmsd_<=_2å"} and not bool(row[col])
        ]
        return {"pb_eval_ok": True, "pb_chem_valid": len(fails) == 0,
                "pb_fails": fails, "pb_error": None}
    except Exception as exc:
        return {"pb_eval_ok": False, "pb_chem_valid": False,
                "pb_fails": [f"pb_error:{type(exc).__name__}"],
                "pb_error": f"{type(exc).__name__}: {exc}"}


def _cpu_arm(loaded_ctx):
    import betelgeuze_engine_v2_native as native
    t0 = time.perf_counter()
    res = native.run_rust_ils_docking(
        loaded_ctx["sess"]._native,
        loaded_ctx["ref_coords"],
        loaded_ctx["heavy_mask"],
        loaded_ctx["bonds"],
        loaded_ctx["rotatable_bonds"],
        **FLAGSHIP,
    )
    wall_ms = (time.perf_counter() - t0) * 1000.0
    top = res["poses"][0] if res["poses"] else None
    return res, top, wall_ms


def _gpu_arm(loaded_ctx):
    from betelgeuze_engine_v2.docking import hip_ils_provider as provider
    t0 = time.perf_counter()
    res = provider.run_hip_ils_docking(
        loaded_ctx["sess"]._native,
        loaded_ctx["ref_coords"],
        loaded_ctx["heavy_mask"],
        loaded_ctx["bonds"],
        loaded_ctx["rotatable_bonds"],
        scorer_v2_session=loaded_ctx["sess"],
        **FLAGSHIP,
    )
    wall_ms = (time.perf_counter() - t0) * 1000.0
    top = res["poses"][0] if res["poses"] else None
    return res, top, wall_ms


def _worker(case: dict) -> dict:
    try:
        t_load0 = time.perf_counter()
        loaded = _load_case(case)
        prep_ms = (time.perf_counter() - t_load0) * 1000.0
        out = {
            "case_id": case["case_id"],
            "pdb_id": case["pdb_id"],
            "n_atoms": loaded["n_atoms"],
            "n_rot": loaded["n_rot"],
            "prep_ms": prep_ms,
        }
        with tempfile.TemporaryDirectory(prefix="waveB_acc_") as td:
            tmp = Path(td)
            cpu_res, cpu_top, cpu_wall = _cpu_arm(loaded)
            cpu_coords = np.asarray(cpu_top["coordinates"], dtype=np.float64)
            cpu_rmsd = _symmetry_rmsd(cpu_coords, case["init_sdf"], case["crystal_sdf"])
            cpu_pb = _pb_audit(case["init_sdf"], case["crystal_sdf"], case["receptor_pdb"], cpu_coords, tmp)
            out["cpu"] = {
                "wall_ms": cpu_wall,
                "top_score": float(cpu_top["total_score"]),
                "grid_energy": float(cpu_top["grid_energy"]),
                "top_score_terms": {k: float(v) if isinstance(v, (int, float)) else v
                                    for k, v in cpu_top["score_terms"].items()},
                "rmsd": cpu_rmsd,
                "success": bool(cpu_rmsd is not None and cpu_rmsd <= 2.0),
                **cpu_pb,
                "grid_build_ms": float(cpu_res.get("grid_build_ms", 0.0)),
                "ils_ms": float(cpu_res.get("ils_mc_bfgs_ms", 0.0)),
                "polish_ms": float(cpu_res.get("exact_polish_ms", 0.0)),
                "total_mc_evals": int(cpu_res.get("total_mc_evals", 0)),
                "n_poses": len(cpu_res["poses"]),
            }
            # clear GPU cache? single ligand distinct receptor; cold grid per case
            gpu_res, gpu_top, gpu_wall = _gpu_arm(loaded)
            gpu_coords = np.asarray(gpu_top["coordinates"], dtype=np.float64)
            gpu_rmsd = _symmetry_rmsd(gpu_coords, case["init_sdf"], case["crystal_sdf"])
            gpu_pb = _pb_audit(case["init_sdf"], case["crystal_sdf"], case["receptor_pdb"], gpu_coords, tmp)
            out["gpu"] = {
                "wall_ms": gpu_wall,
                "top_score": float(gpu_top["total_score"]),
                "grid_energy": float(gpu_top["grid_energy"]),
                "top_score_terms": {k: float(v) if isinstance(v, (int, float)) else v
                                    for k, v in gpu_top["score_terms"].items()},
                "rmsd": gpu_rmsd,
                "success": bool(gpu_rmsd is not None and gpu_rmsd <= 2.0),
                **gpu_pb,
                "n_poses": len(gpu_res["poses"]),
                "grid_build_ms": float(gpu_res["grid_build_ms"]),
                "ils_mc_bfgs_ms": float(gpu_res["ils_mc_bfgs_ms"]),
                "exact_polish_ms": float(gpu_res["exact_polish_ms"]),
                "total_mc_evals": int(gpu_res.get("total_mc_evals") or 0),
                "backend": gpu_res.get("backend"),
                "gpu_timings_ms": gpu_res.get("gpu_timings_ms"),
            }
        return out
    except Exception as exc:
        return {
            "case_id": case["case_id"],
            "pdb_id": case["pdb_id"],
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
        }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--case-count", type=int, default=30)
    ap.add_argument("--out", type=str, default="/tmp/step9_waveB_accuracy.json")
    ap.add_argument("--case-filter", type=str, default="")
    args = ap.parse_args()
    from betelgeuze_engine_v2.docking import hip_ils_provider as provider
    import betelgeuze_engine_v2_native as native

    probe = provider.probe()
    if not probe.get("available", False):
        print(json.dumps({"verdict": "fail_closed_unavailable", "probe": probe}, indent=2))
        return 2
    build_info = {}
    try:
        bi = native.build_info()
        build_info = {k: bi.get(k) for k in ("arch_profile", "target_features", "backend_version", "build_id")}
    except Exception as exc:
        build_info = {"error": str(exc)}
    cases = _cohort_cases(args.case_count)
    if args.case_filter:
        wanted = {x.strip() for x in args.case_filter.split(",") if x.strip()}
        cases = [c for c in cases if c["case_id"] in wanted]
    t0 = time.perf_counter()
    rows = []
    if args.workers <= 1:
        for case in cases:
            rows.append(_worker(case))
    else:
        import multiprocessing as mp
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(max_workers=args.workers, mp_context=ctx) as ex:
            futures = [ex.submit(_worker, case) for case in cases]
            for fut in futures:
                rows.append(fut.result())
    rows.sort(key=lambda r: r["case_id"])
    failures = [r for r in rows if "error" in r]
    ok_rows = [r for r in rows if "error" not in r]

    def _arm_summary(arm: str) -> dict:
        vals = [r[arm] for r in ok_rows]
        rmsds = [v["rmsd"] for v in vals if v["rmsd"] is not None]
        successes = [bool(v["success"]) for v in vals]
        pbs = [bool(v["pb_chem_valid"]) for v in vals]
        walls = [float(v["wall_ms"]) for v in vals]
        scores = [float(v["top_score"]) for v in vals]
        return {
            "n": len(vals),
            "n_rmsd": len(rmsds),
            "success_count": int(sum(successes)),
            "success_rate": (float(sum(successes)) / len(vals)) if vals else None,
            "rmsd_median": float(statistics.median(rmsds)) if rmsds else None,
            "rmsd_mean": float(statistics.fmean(rmsds)) if rmsds else None,
            "rmsd_max": float(max(rmsds)) if rmsds else None,
            "pb_chem_valid_count": int(sum(pbs)),
            "pb_chem_valid_rate": (float(sum(pbs)) / len(vals)) if vals else None,
            "wall_ms_median": float(statistics.median(walls)) if walls else None,
            "wall_ms_mean": float(statistics.fmean(walls)) if walls else None,
            "top_score_median": float(statistics.median(scores)) if scores else None,
            "success_cases": [r["case_id"] for r in ok_rows if r[arm]["success"]],
            "pb_invalid_cases": [
                {"case_id": r["case_id"], "fails": r[arm].get("pb_fails", [])}
                for r in ok_rows if not r[arm]["pb_chem_valid"]
            ],
        }

    cpu_summary = _arm_summary("cpu")
    gpu_summary = _arm_summary("gpu")
    regressions_rmsd = []
    regressions_pb = []
    for r in ok_rows:
        c, g = r["cpu"], r["gpu"]
        if c["success"] and not g["success"]:
            regressions_rmsd.append(r["case_id"])
        if c["pb_chem_valid"] and not g["pb_chem_valid"]:
            regressions_pb.append(r["case_id"])
    gates = {
        "top1_success_non_regression": bool(
            gpu_summary["success_rate"] is not None and cpu_summary["success_rate"] is not None
            and gpu_summary["success_rate"] >= cpu_summary["success_rate"] - 1e-12
        ),
        "median_rmsd_non_regression": bool(
            gpu_summary["rmsd_median"] is not None and cpu_summary["rmsd_median"] is not None
            and gpu_summary["rmsd_median"] <= cpu_summary["rmsd_median"] + 1e-12
        ),
        "posebusters_chem_valid_30_of_30": bool(gpu_summary["pb_chem_valid_count"] == len(cases)),
        "posebusters_zero_regressions": bool(len(regressions_pb) == 0),
        "no_case_failures": bool(len(failures) == 0 and len(ok_rows) == len(cases)),
    }
    report = {
        "schema_id": SCHEMA_ID,
        "protocol_id": PROTOCOL_ID,
        "generated_at_unix": time.time(),
        "elapsed_sec": time.perf_counter() - t0,
        "cohort": {
            "manifest": str(MANIFEST),
            "manifest_sha256": sha256_file(MANIFEST),
            "sample_rule": "first 30 cases sorted by case_id ascending (Wave A post_relax cohort rule)",
            "case_ids": [c["case_id"] for c in cases],
        },
        "flagship_protocol": FLAGSHIP,
        "cpu_control": {"module": getattr(native, "__file__", None), "build_info": build_info},
        "gpu_provider": probe,
        "summary": {"cpu": cpu_summary, "gpu": gpu_summary},
        "regressions": {"rmsd_success": regressions_rmsd, "pb_chem_valid": regressions_pb},
        "gates": gates,
        "failures": failures,
        "cases": rows,
        **CLAIM_FLAGS,
    }
    Path(args.out).write_text(json.dumps(report, indent=2, allow_nan=False))
    print(json.dumps({
        "out": args.out,
        "elapsed_sec": report["elapsed_sec"],
        "gates": gates,
        "cpu": cpu_summary,
        "gpu": gpu_summary,
        "failures": len(failures),
    }, indent=2))
    return 0 if all(gates.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
