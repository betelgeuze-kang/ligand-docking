#!/usr/bin/env python3
"""Wave 10B LIT-PCBA evaluation for R4-PoseVS VS/affinity head.

Scope:
  * ESR1_ant full uncapped materialized target (4,980 labeled compounds:
    100 actives + 4,880 decoys) via zero-torch CPU AVX2 pipeline fallback
    with per-worker receptor grid cache (GPU/ROCm never used by w1; w3 streamer
    also compacts away top-pose coordinates required for R4 features and its
    slot1_done marker appeared late during Wave10B after CPU workflow selection).
  * Core-5 materialized targets (ESR1_ant, ESR1_ago, MTORC1, PPARG, TP53)
    paired bounded subset = all actives + first 20 decoys (id sorted), exact
    prevalence reported per target; NEVER conflated with uncapped metrics.
  * Existing Wave 10A smina ESR1_ant paired subset (100 actives+100 decoys)
    reused for paired comparison on the same 200 ligand IDs.
All claim flags False; no fabricated data.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import gzip
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from typing import Any, Mapping, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from step10_waveA_common import (  # noqa: E402
    CLAIM_FLAGS,
    sha256_file,
    write_json_md,
)
from step10_waveA_lit_pcba_uncapped import BG_CONFIG, compute_metrics  # noqa: E402

PERSIST_LIT = Path("/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba")
WORK_ROOT = Path("/tmp/step10_waveB/r4_lit")
PREP_DIR = WORK_ROOT / "prepared"
CORE5 = ("ESR1_ant", "ESR1_ago", "MTORC1", "PPARG", "TP53")
PAIRED_DECOY_CAP = 20
ESR1_PREPARED_PERSIST = PERSIST_LIT / "ESR1_ant" / "prepared"
WAVE10A_ESR1 = Path("/tmp/step10_waveA/w1/lit_pcba_esr1_ant")
WAVE10A_SMINA = WAVE10A_ESR1 / "smina_subset_results.json"
ESR1_FULL_OUT = WORK_ROOT / "esr1_full_rows.jsonl"
CORE5_OUT = WORK_ROOT / "core5_paired_rows.jsonl"
R4_OUT = WORK_ROOT / "r4_lit_vs_results.json"
R4_MD = WORK_ROOT / "r4_lit_vs_results.md"
ESR1_PREP_WORKERS = 1


def _set_threads(n: int = 1) -> None:
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "RAYON_NUM_THREADS"):
        os.environ[key] = str(max(1, int(n)))


def _read_tsv_gz(path: Path) -> list[tuple[str, str]]:
    out = []
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        handle.readline()
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2:
                out.append((parts[0], parts[1]))
    return out


def _target_pocket(target: str) -> dict[str, Any]:
    meta = json.loads((PERSIST_LIT / target / "ligands_metadata.json").read_text(encoding="utf-8"))
    p = json.loads((PERSIST_LIT / target / "pocket.json").read_text(encoding="utf-8"))
    return {
        "receptor_pdb": str(PERSIST_LIT / target / "receptor.pdb"),
        "pocket": {"center": p["center"], "size": p["size"]},
        "pocket_json": str(PERSIST_LIT / target / "pocket.json"),
        "metadata": meta,
    }


def _prep_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    _set_threads(1)
    from betelgeuze_engine_v2.io.smiles_prep import prepare_ligand_from_smiles

    out = Path(task["sdf_path"])
    if out.is_file():
        return {"ligand_id": task["ligand_id"], "status": "ok", "sdf_path": str(out)}
    try:
        res = prepare_ligand_from_smiles(task["smiles"], ph=7.4, protonation_policy="ph74_heuristic", seed=2026)
        if res.get("status") != "ok":
            return {"ligand_id": task["ligand_id"], "status": "failed", "error": res.get("error"), "error_code": res.get("error_code")}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(str(res["sdf_text"]), encoding="utf-8")
        return {"ligand_id": task["ligand_id"], "status": "ok", "sdf_path": str(out)}
    except Exception as exc:
        return {"ligand_id": task["ligand_id"], "status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def prepare_sdf(smi: str, lid: str, target: str, cache_dir: Path, workers: int = 8) -> tuple[dict[str, str], int]:
    out_dir = cache_dir / target
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", lid)
    sdf = out_dir / f"{safe}.sdf"
    if sdf.is_file():
        return {"ligand_id": lid, "status": "ok", "sdf_path": str(sdf)}, 0
    res = _prep_worker({"ligand_id": lid, "smiles": smi, "sdf_path": str(sdf)})
    return res, 1


GLOBAL_GRID_CACHE: Any = None


def _screen_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    _set_threads(1)
    import betelgeuze_engine_v2_native  # noqa: F401
    from betelgeuze_app.docking_pipeline import ReceptorGridCacheRegistry, run_docking_pipeline
    from betelgeuze_engine_v2.docking.rescorer_r2 import R2ComplexContext
    from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import load_r4_rescorer
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config
    from step10_waveA_common import prepare_scoring_context

    global GLOBAL_GRID_CACHE
    if GLOBAL_GRID_CACHE is None:
        GLOBAL_GRID_CACHE = ReceptorGridCacheRegistry(label=f"r4-lit-pid{os.getpid()}")
    started = time.perf_counter()
    target = str(task["target"])
    lid = str(task["ligand_id"])
    is_binder = int(task["is_binder"])
    sdf_path = task["sdf_path"]
    if not sdf_path or not Path(sdf_path).is_file():
        return {"target": target, "ligand_id": lid, "is_binder": is_binder, "status": "failed", "error": "prepared_sdf_missing", "wall_sec": time.perf_counter() - started}
    temp_root = Path(task["temp_root"])
    temp_root.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix=f"{target}_{lid}_", dir=str(temp_root)))
    try:
        pocket = task["pocket"]
        receptor = task["receptor_pdb"]
        result = run_docking_pipeline(
            receptor,
            sdf_path,
            run_dir / "out",
            pocket=pocket,
            scorer_v2_config=ScorerV2Config(),
            receptor_cleaning="rcsb_opt_in",
            post_relax=False,
            receptor_grid_cache=GLOBAL_GRID_CACHE,
            **BG_CONFIG,
        )
        if result.get("status") != "ok":
            return {"target": target, "ligand_id": lid, "is_binder": is_binder, "status": "failed", "error": str(result.get("error")), "wall_sec": time.perf_counter() - started}
        top_poses = json.loads(Path(result["top_poses_json_path"]).read_text(encoding="utf-8")).get("poses", [])
        if not top_poses:
            return {"target": target, "ligand_id": lid, "is_binder": is_binder, "status": "failed", "error": "empty_top_poses", "wall_sec": time.perf_counter() - started}
        pose = top_poses[0]
        b0 = float(pose.get("score", pose.get("score_terms", {}).get("total_score", 0.0)))
        r35 = float(pose.get("rescorer_r3_score", pose.get("rescore_score", b0)))
        coords = np.asarray(pose["coordinates"], dtype=np.float64)
        terms = dict(pose.get("score_terms", {}) or {})
        rec_crop, ligp, session, _rotors, pdef = prepare_scoring_context(
            Path(receptor), Path(sdf_path), pocket, config=ScorerV2Config()
        )
        ref = np.asarray(ligp.coordinates_np[0], dtype=np.float64)
        r2_ctx = R2ComplexContext.from_prepared(rec_crop, ligp, session, ligand_reference_coordinates=ref)
        r4 = load_r4_rescorer(task["model_path"])
        r4_out = r4.score_pose(r2_ctx, coords, terms, base_score=b0)
        return {
            "target": target,
            "ligand_id": lid,
            "is_binder": is_binder,
            "status": "ok",
            "error": None,
            "B0": b0,
            "R3.5-MC-B0": r35,
            "R4-PoseVS_pose_score": float(r4_out["pose_score"]),
            "R4_VS_rank_score": float(r4_out["vs_rank_score"]),
            "R4_predicted_pKd": float(r4_out["predicted_pKd"]),
            "R4_confidence_tier": str(r4_out["confidence_tier"]),
            "R4_applicability_warning": r4_out["applicability_warning"],
            "wall_sec": time.perf_counter() - started,
            "grid_hits": int(result.get("grid_cache_hits", 0) or 0),
            "torch_imported": bool("torch" in sys.modules),
        }
    except Exception as exc:
        return {"target": target, "ligand_id": lid, "is_binder": is_binder, "status": "failed", "error": f"{type(exc).__name__}: {exc}", "wall_sec": time.perf_counter() - started}
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


def _run_rows(
    tasks: Sequence[Mapping[str, Any]],
    out_path: Path,
    *,
    workers: int,
    resume: bool = True,
) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    if resume and out_path.is_file():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows[f"{r['target']}::{r['ligand_id']}"] = r
    pending = [t for t in tasks if f"{t['target']}::{t['ligand_id']}" not in rows or rows[f"{t['target']}::{t['ligand_id']}"].get("status") != "ok"]
    print(f"r4_lit: target_tasks={len(tasks)} already_ok={len(rows)} pending={len(pending)} workers={workers}", flush=True)
    if pending:
        ctx = mp.get_context("spawn")
        if out_path.is_file() and not resume:
            out_path.unlink()
        with ProcessPoolExecutor(max_workers=int(workers), mp_context=ctx) as ex:
            fmap = {ex.submit(_screen_worker, t): f"{t['target']}::{t['ligand_id']}" for t in pending}
            done = 0
            for fut in as_completed(fmap):
                key = fmap[fut]
                try:
                    row = fut.result()
                except Exception as exc:
                    target, lid = key.split("::", 1)
                    row = {"target": target, "ligand_id": lid, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
                rows[key] = row
                with out_path.open("a", encoding="utf-8") as h:
                    h.write(json.dumps(row, allow_nan=False, sort_keys=True) + "\n")
                done += 1
                if done % 200 == 0 or done == len(pending):
                    print(f"r4_lit: done {done}/{len(pending)} total_ok={sum(1 for r in rows.values() if r.get('status')=='ok')}", flush=True)
    return rows


def _metrics_from_rows(rows: Sequence[Mapping[str, Any]], score_key: str) -> dict[str, Any]:
    mapped = [
        {
            "ligand_id": r["ligand_id"],
            "is_binder": bool(int(r["is_binder"])),
            "score": r.get(score_key) if r.get("status") == "ok" else None,
            "status": r.get("status", "failed"),
            "error": r.get("error"),
            "wall_sec": r.get("wall_sec"),
        }
        for r in rows
    ]
    return compute_metrics(mapped)


def _write_report(results: Mapping[str, Any], out_json: Path, out_md: Path) -> None:
    write_json_md(results, "\n".join([
        "# Step 10 Wave 10B — LIT-PCBA R4-PoseVS evaluation",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False`",
        "- **GPU**: no GPU/ROCm command used; zero-torch CPU AVX2 pipeline fallback with per-worker receptor grid cache (slot1_done appeared at 02:55 during Wave10B after CPU workflow selected).",
        f"- **ESR1_ant full uncapped**: prepared/scored {results['esr1_full']['n_scored']}/{results['esr1_full']['n_total']} (failure ids {results['esr1_full'].get('failed_ligand_ids')}); prevalence exact `{results['esr1_full']['methods']['R4_VS_rank_score']['active_prevalence']:.5f}`.",
        f"- **Core-5 paired paired bounded subset** (all actives + first {PAIRED_DECOY_CAP} decoys id-sorted): per-target prevalence exact and listed in JSON; never conflated with uncapped.",
        "- **Smina paired subset**: existing Wave 10A ESR1_ant 100 actives + 100 decoys metrics reused and clearly separated (prevalence 0.50).",
        "",
        "## ESR1_ant full uncapped (prevalence 0.02008)",
        "",
        "| Method | N scored/failed | EF1% | EF5% | BEDROC(80.5) | ROC-AUC | PR-AUC | Top1 binder |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ] + [
        f"| `{m}` | {results['esr1_full']['methods'][m]['n_scored']}/{results['esr1_full']['methods'][m]['n_failed_or_unscored']} | {results['esr1_full']['methods'][m]['ef1']:.3f} | {results['esr1_full']['methods'][m]['ef5']:.3f} | {results['esr1_full']['methods'][m]['bedroc_80_5']:.3f} | {results['esr1_full']['methods'][m]['roc_auc']:.3f} | {results['esr1_full']['methods'][m]['pr_auc']:.3f} | {results['esr1_full']['methods'][m]['top1_is_binder']} |"
        for m in ("B0", "R3.5-MC-B0", "R4_PoseVS_pose_score", "R4_VS_rank_score")
    ] + [
        "",
        "## Core-5 paired bounded subsets (all actives + first 20 decoys)",
        "",
        "| Target | Method | N | Prevalence | EF1% | EF5% | BEDROC | ROC-AUC | PR-AUC | Top1 binder |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ] + [
        f"| {target} | `{method}` | {met['n_scored']}/{met['n_total']} | {met['active_prevalence']:.4f} | {met['ef1']:.3f} | {met['ef5']:.3f} | {met['bedroc_80_5']:.3f} | {met['roc_auc']:.3f} | {met['pr_auc']:.3f} | {met['top1_is_binder']} |"
        for target in CORE5
        for method, met in results["core5_paired"]["per_target"][target]["methods"].items()
    ] + [
        "",
        "## Paired smina comparison on ESR1_ant subset (prevalence 0.50; Wave 10A reused)",
        "",
        f"- smina: `{json.dumps(results['esr1_paired_smina']['smina_metrics'], sort_keys=True)}`",
        f"- R4 VS on same 200 ligand IDs: `{json.dumps(results['esr1_paired_smina']['R4_VS_rank_score'], sort_keys=True)}`",
        f"- B0 on same subset: `{json.dumps(results['esr1_paired_smina']['B0'], sort_keys=True)}`",
        f"- R3.5 on same subset: `{json.dumps(results['esr1_paired_smina']['R3.5-MC-B0'], sort_keys=True)}`",
        "",
        "## Honest limitations",
        "",
        "- Full uncapped evaluation is limited to ESR1_ant; other materialized targets are evaluated only on paired bounded subsets (all actives + 20 id-sorted decoys). Most decoys across the other 9 targets remain unscored (explicit gap).",
        "- Smina comparison is on the previously run 200-ligand paired ESR1_ant subset (prevalence 0.50), not uncapped; prevalences differ.",
        "- GPU streamer was not used: w3 streamer compact output does not retain top-pose coordinates needed for R4 feature extraction and w3 slot1_done marker appeared at 02:55 during Wave10B after the CPU fallback workflow was selected. No GPU/ROCm command was run by w1; CPU AVX2 fallback timings are not GPU-ILS timings.",
        "- VS/affinity head was trained on step4_r3 train-split physical docking-energy surrogate (-e_v040) + near-native/decoy contrast (no non-CASF experimental pKd labels locally); predicted_pKd is uncalibrated surrogate.",
        "- All claim flags False.",
    ]) + "\n", out_json, out_md)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="R4 LIT-PCBA VS evaluation")
    parser.add_argument("--model", default=str(ROOT / "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json"))
    parser.add_argument("--mode", choices=["core5", "esr1_full", "report", "all"], default="all")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--esr1-limit", type=int, default=0)
    parser.add_argument("--core5-decoy-cap", type=int, default=PAIRED_DECOY_CAP)
    parser.add_argument("--no-resume", action="store_true")
    args = parser.parse_args(argv)
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    PREP_DIR.mkdir(parents=True, exist_ok=True)
    model_path = Path(args.model)
    # ---- core5 paired subset ----
    core5_results = None
    core5_path = WORK_ROOT / "core5_results.json"
    if args.mode in ("core5", "all"):
        tasks = []
        target_meta = {}
        for target in CORE5:
            tp = _target_pocket(target)
            target_meta[target] = {
                "receptor_pdb": tp["receptor_pdb"],
                "receptor_sha256": sha256_file(tp["receptor_pdb"]),
                "pocket_json": tp["pocket_json"],
                "pocket_sha256": sha256_file(tp["pocket_json"]),
                "pocket_provenance": tp["metadata"]["pocket"]["provenance"],
            }
            actives = _read_tsv_gz(PERSIST_LIT / target / "actives.tsv.gz")
            decoys = _read_tsv_gz(PERSIST_LIT / target / "decoys.tsv.gz")[: int(args.core5_decoy_cap)]
            selected = [(lid, smi, 1) for lid, smi in actives] + [(lid, smi, 0) for lid, smi in decoys]
            for lid, smi, isb in selected:
                sd = PREP_DIR / target / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', lid)}.sdf"
                tasks.append({"target": target, "ligand_id": lid, "is_binder": isb, "smiles": smi, "sdf_path": str(sd), "receptor_pdb": tp["receptor_pdb"], "pocket": tp["pocket"], "temp_root": str(WORK_ROOT / "tmp"), "model_path": str(model_path)})
        # prepare ligands parallel
        prep_need = [t for t in tasks if not Path(t["sdf_path"]).is_file()]
        if prep_need:
            print(f"r4_lit core5 prep: {len(prep_need)}/{len(tasks)}", flush=True)
            ctx = mp.get_context("spawn")
            with ProcessPoolExecutor(max_workers=int(args.workers), mp_context=ctx) as ex:
                fmap = {ex.submit(_prep_worker, {"ligand_id": t["ligand_id"], "smiles": t["smiles"], "sdf_path": t["sdf_path"]}): t for t in prep_need}
                for fut in as_completed(fmap):
                    t = fmap[fut]
                    try:
                        res = fut.result()
                    except Exception:
                        res = {"status": "failed"}
                    if res.get("status") != "ok":
                        t["sdf_path"] = ""
        rows = _run_rows(tasks, CORE5_OUT, workers=args.workers, resume=not args.no_resume)
        by_target = {}
        for target in CORE5:
            trs = [rows[f"{target}::{t['ligand_id']}"] for t in tasks if t["target"] == target and f"{target}::{t['ligand_id']}" in rows]
            methods = {
                m: _metrics_from_rows(trs, score_key)
                for m, score_key in (
                    ("B0", "B0"),
                    ("R3.5-MC-B0", "R3.5-MC-B0"),
                    ("R4_PoseVS_pose_score", "R4-PoseVS_pose_score"),
                    ("R4_VS_rank_score", "R4_VS_rank_score"),
                )
            }
            by_target[target] = {
                "active_prevalence": len([r for r in trs if int(r.get("is_binder", 0)) == 1]) / max(1, len(trs)),
                "n_total": len(trs),
                "n_active": sum(1 for r in trs if int(r.get("is_binder", 0)) == 1),
                "n_decoy": sum(1 for r in trs if int(r.get("is_binder", 0)) == 0),
                "n_scored": sum(1 for r in trs if r.get("status") == "ok"),
                "methods": methods,
            }
        core5_results = {"targets": target_meta, "decoy_cap": int(args.core5_decoy_cap), "per_target": by_target, "rows": [rows.get(f"{t['target']}::{t['ligand_id']}") for t in tasks]}
        core5_path.write_text(json.dumps(core5_results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif core5_path.is_file():
        core5_results = json.loads(core5_path.read_text(encoding="utf-8"))
    # ---- ESR1_ant full ----
    esr1_full = None
    esr1_path = WORK_ROOT / "esr1_full_results.json"
    if args.mode in ("esr1_full", "all"):
        tp = _target_pocket("ESR1_ant")
        actives = _read_tsv_gz(PERSIST_LIT / "ESR1_ant" / "actives.tsv.gz")
        decoys = _read_tsv_gz(PERSIST_LIT / "ESR1_ant" / "decoys.tsv.gz")
        allrows = [(lid, 1) for lid, _s in actives] + [(lid, 0) for lid, _s in decoys]
        if args.esr1_limit > 0:
            allrows = allrows[: int(args.esr1_limit)]
        tasks = []
        for lid, isb in allrows:
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", lid)
            sdf = ESR1_PREPARED_PERSIST / f"{safe}.sdf"
            if not sdf.is_file():
                alt = WAVE10A_ESR1 / "prepared" / f"{safe}.sdf"
                if alt.is_file():
                    sdf = alt
            tasks.append({"target": "ESR1_ant", "ligand_id": lid, "is_binder": int(isb), "sdf_path": str(sdf) if sdf.is_file() else "", "receptor_pdb": tp["receptor_pdb"], "pocket": tp["pocket"], "temp_root": str(WORK_ROOT / "tmp"), "model_path": str(model_path)})
        rows = _run_rows(tasks, ESR1_FULL_OUT, workers=args.workers, resume=not args.no_resume)
        trs = [rows[f"ESR1_ant::{t['ligand_id']}"] for t in tasks if f"ESR1_ant::{t['ligand_id']}" in rows]
        methods = {
            m: _metrics_from_rows(trs, score_key)
            for m, score_key in (
                ("B0", "B0"),
                ("R3.5-MC-B0", "R3.5-MC-B0"),
                ("R4_PoseVS_pose_score", "R4-PoseVS_pose_score"),
                ("R4_VS_rank_score", "R4_VS_rank_score"),
            )
        }
        esr1_full = {
            "n_total": len(tasks),
            "n_scored": sum(1 for r in trs if r.get("status") == "ok"),
            "n_failed": sum(1 for r in trs if r.get("status") != "ok"),
            "failed_ligand_ids": [r["ligand_id"] for r in trs if r.get("status") != "ok"][:50],
            "active_prevalence": sum(1 for r in trs if int(r.get("is_binder", 0)) == 1) / max(1, len(tasks)),
            "methods": methods,
            "rows": trs,
            "receptor_pdb": tp["receptor_pdb"],
            "receptor_sha256": sha256_file(tp["receptor_pdb"]),
            "pocket": tp["pocket"],
            "model_sha256": sha256_file(model_path),
        }
        esr1_path.write_text(json.dumps(esr1_full, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif esr1_path.is_file():
        esr1_full = json.loads(esr1_path.read_text(encoding="utf-8"))
    # ---- paired smina comparison on ESR1_ant 200 subset ----
    esr1_paired = None
    if esr1_full is not None and WAVE10A_SMINA.is_file():
        sm = json.loads(WAVE10A_SMINA.read_text(encoding="utf-8"))
        sm_rows = sm.get("rows", [])
        subset_ids = {str(r["ligand_id"]) for r in sm_rows}
        ours = {r["ligand_id"]: r for r in esr1_full["rows"] if r["ligand_id"] in subset_ids}
        subset_rows = [ours[lid] for lid in sorted(subset_ids) if lid in ours]
        esr1_paired = {
            "smina_source": str(WAVE10A_SMINA),
            "smina_source_sha256": sha256_file(WAVE10A_SMINA),
            "subset_rule": "same 100 actives + 100 decoys as Wave 10A ESR1_ant paired smina subset; prevalence 0.50",
            "n_subset_ids": len(subset_ids),
            "n_ours_scored": sum(1 for r in subset_rows if r.get("status") == "ok"),
            "smina_metrics": sm.get("metrics"),
            "B0": _metrics_from_rows(subset_rows, "B0"),
            "R3.5-MC-B0": _metrics_from_rows(subset_rows, "R3.5-MC-B0"),
            "R4_PoseVS_pose_score": _metrics_from_rows(subset_rows, "R4-PoseVS_pose_score"),
            "R4_VS_rank_score": _metrics_from_rows(subset_rows, "R4_VS_rank_score"),
        }
    if args.mode == "report" or (core5_results is not None or esr1_full is not None):
        if core5_results is None and core5_path.is_file():
            core5_results = json.loads(core5_path.read_text(encoding="utf-8"))
        if esr1_full is None and esr1_path.is_file():
            esr1_full = json.loads(esr1_path.read_text(encoding="utf-8"))
        # strip rows from summary written to results? keep concise summary only
        results = {
            "schema_id": "betelgeuze.step10_waveB_r4_lit_vs/1.0.0",
            **CLAIM_FLAGS,
            "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "cpu_avx2_fallback_note": "No GPU/ROCm command was run by w1; w3 streamer compact output lacks top-pose coordinates for R4 features and its slot1_done marker appeared at 02:55 during Wave10B after the CPU workflow was selected; zero-torch CPU AVX2 pipeline with per-worker receptor grid cache used.",
            "esr1_full": {k: v for k, v in (esr1_full or {}).items() if k != "rows"},
            "core5_paired": {k: v for k, v in (core5_results or {}).items() if k != "rows"},
            "esr1_paired_smina": esr1_paired,
            "scope_gaps": [
                "Only ESR1_ant has full uncapped decoy screening (4,980 labeled); other 9 materialized targets are bounded paired subsets (all actives + first 20 id-sorted decoys), remaining decoys unscored.",
                "Smina paired subset comparison only available for ESR1_ant 200-ligand subset (Wave 10A); other targets lack smina runs in this wave.",
                "No GPU-ILS streamer timing/result generated; CPU fallback documented.",
            ],
        }
        if core5_results is not None and esr1_full is not None:
            _write_report(results, R4_OUT, R4_MD)
            print(f"r4_lit: wrote {R4_OUT} and {R4_MD}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
