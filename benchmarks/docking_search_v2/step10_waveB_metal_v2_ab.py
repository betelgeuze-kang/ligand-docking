#!/usr/bin/env python3
"""Step 10 Wave 10B — metal_coordination v2 N=31 paired A/B (early w3 AVX2 wheel).

Runs the exact Wave 10A metal cohort (32 selected, 31 paired; reconstructed from
persistent `.betelgeuze/benchmarks/metal30_cases`) under w3's early AVX2 metal
v2 wheel/site:
  metal_off     : metal_coordination=False (default-off baseline)
  metal_on_v2   : metal_coordination=True  (w3 v2 capped+directional physics)

Budget is identical to Wave 10A (e4/p8/refine=False/top_k=5/thread=4,
R2/R3 disabled/documented; external PoseBusters 0.3.1 redock audit).
Strict gate: 0 PoseBusters Chem-Valid top-1 regressions.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import math
import multiprocessing as mp
from pathlib import Path
import shutil
import sys
import time
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from step10_waveA_common import (  # noqa: E402
    CLAIM_FLAGS,
    audit_poses_with_pb,
    load_rdkit,
    mcnemar_exact_test,
    rate_block,
    sha256_file,
    stats_block,
    symmetry_rmsd,
    write_json_md,
)
from step10_waveA_metal_proximal_30 import (  # noqa: E402
    PIPELINE_EVAL_CONFIG,
    _metal_metrics,
    _worker_init,
    _write_pose_sdf,
)

SCHEMA_ID = "betelgeuze.step10_waveB_metal_v2_ab/1.0.0"
DEFAULT_JSON = "benchmarks/docking_search_v2/evidence/step10_waveB_metal_v2_ab.json"
DEFAULT_MD = "benchmarks/docking_search_v2/evidence/step10_waveB_metal_v2_ab.md"
PERSIST_CASES = Path("/home/betelgeuze/.betelgeuze/benchmarks/metal30_cases")
WORK_ROOT = Path("/tmp/step10_waveB/metal_v2")
W3_ARTIFACTS = Path("/tmp/step10_wave10B/w3_artifacts.json")
EARLY_SITE = Path("/tmp/step10_wave10B/w3_early_site")
EXPECTED_EARLY_SO_SHA = "b7d8ef30afc3ad77f45551842393922aa107e618f85f2e5a6521665de95eea3f"
SUCCESS_RMSD = 2.0


def _native_module_info() -> dict[str, Any]:
    import betelgeuze_engine_v2_native as native

    path = Path(native.__file__).resolve()
    so_candidates = [path] if path.suffix == ".so" else list(path.parent.glob("*.so"))
    sha = sha256_file(so_candidates[0]) if so_candidates else None
    return {
        "module_file": str(path),
        "module_so": str(so_candidates[0]) if so_candidates else None,
        "module_so_sha256": sha,
        "expected_early_so_sha256": EXPECTED_EARLY_SO_SHA,
        "is_early_metal_v2_site": bool(
            str(path).startswith(str(EARLY_SITE))
            or sha == EXPECTED_EARLY_SO_SHA
        ),
    }


def _reconstruct_cases() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    manifest_path = PERSIST_CASES / "manifest.json"
    old = json.loads(manifest_path.read_text(encoding="utf-8"))
    cases = []
    missing = []
    sha_mismatch = []
    for case in old["cases"]:
        cid = str(case["case_id"])
        src_dir = PERSIST_CASES / cid
        out_dir = WORK_ROOT / "cases" / cid
        out_dir.mkdir(parents=True, exist_ok=True)
        new_case = dict(case)
        for key, filename in (
            ("receptor_pdb", "receptor.pdb"),
            ("crystal_sdf", "crystal_ligand.sdf"),
            ("input_sdf", "input_ligand.sdf"),
            ("pocket_json", "pocket.json"),
        ):
            src = Path(case[key])
            if not src.is_file():
                src = src_dir / filename
            dst = out_dir / filename
            if not src.is_file():
                missing.append({"case_id": cid, "file": key, "path": str(src)})
                continue
            if not dst.is_file():
                shutil.copy2(src, dst)
            new_case[key] = str(dst)
            sha_key = f"{key}_sha256"
            if key == "pocket_json":
                sha_key = None
            if sha_key and case.get(sha_key) and sha256_file(dst) != case[sha_key]:
                sha_mismatch.append({"case_id": cid, "file": key})
        cases.append(new_case)
    return cases, {
        "source_manifest": str(manifest_path),
        "source_manifest_sha256": sha256_file(manifest_path),
        "n_cases": len(cases),
        "missing": missing,
        "sha_mismatch": sha_mismatch,
        "work_root": str(WORK_ROOT),
        "original_population_stats": {
            "selected_cases": old.get("cohort", {}).get("selected_count"),
            "source_case_ids": [c.get("source_case_id") for c in old["cases"]],
        },
    }


def _worker_timeout_guard() -> None:
    pass


def process_case_v2(task: Mapping[str, Any]) -> dict[str, Any]:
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
        "ligand_metal_min_distance_angstrom": case["ligand_metal_min_distance_angstrom"],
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
        crystal_noh = Chem.RemoveHs(Chem.Mol(template_mol)) if template_mol is not None else None
        heavy_indices = case["ligand_heavy_indices"]
        for arm_name, metal_flag in (("metal_off", False), ("metal_on_v2", True)):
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
            ).get("poses", [])[:5]
            coords_list = [
                [[float(v) for v in row_xyz] for row_xyz in pose["coordinates"]]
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
                    symmetry_rmsd(crystal_noh, crystal_noh, coords_list[index], heavy_indices)
                    if crystal_noh is not None
                    else None
                )
                pb_valid, pb_fails = audited.get(index, (False, ["not_audited"]))
                score_terms = pose.get("score_terms", {}) or {}
                poses_eval.append(
                    {
                        "rank": index + 1,
                        "candidate_id": str(pose.get("candidate_id", "")),
                        "score": float(pose.get("score", 0.0)),
                        "rmsd": rmsd,
                        "pb_chem_valid": bool(pb_valid),
                        "pb_fails": list(pb_fails),
                        "success": bool(pb_valid and rmsd is not None and float(rmsd) <= SUCCESS_RMSD),
                        "metal_coordination_term": float(
                            score_terms.get("metal_coordination", 0.0) or 0.0
                        ),
                        "metal_terms_present": "metal_coordination" in score_terms,
                        "metal_metrics": _metal_metrics(case, coords_list[index]),
                        "score_terms": {
                            str(k): float(v)
                            for k, v in score_terms.items()
                            if isinstance(v, (int, float)) and not isinstance(v, bool)
                        },
                    }
                )
            top1 = poses_eval[0] if poses_eval else None
            row["arms"][arm_name] = {
                "status": "ok",
                "config": {
                    "metal_coordination": bool(metal_flag),
                    "keep_binding_waters": False,
                    "scorer_native_module": _native_module_info(),
                },
                "wall_sec": float(wall),
                "pb_eval_sec": float(pb_sec),
                "poses": poses_eval,
                "top1_success": bool(top1 and top1["success"]),
                "top3_success": any(p["success"] for p in poses_eval[:3]),
                "top5_success": any(p["success"] for p in poses_eval[:5]),
                "top1_rmsd": None if top1 is None else top1["rmsd"],
                "top1_pb_chem_valid": bool(top1 and top1["pb_chem_valid"]),
                "pb_chem_valid_pose_count": sum(1 for p in poses_eval if p["pb_chem_valid"]),
                "pb_chem_valid_pose_total": len(poses_eval),
                "metal_coordination_term_sum_top1": (
                    0.0 if top1 is None else float(top1["metal_coordination_term"])
                ),
                "metal_terms_present": bool(top1 and top1["metal_terms_present"]),
                "new_term_keys_present": bool(any(p["metal_terms_present"] for p in poses_eval)),
                "torch_imported": bool("torch" in sys.modules),
            }
        row["torch_imported"] = bool("torch" in sys.modules)
        return row
    except Exception as exc:
        row["status"] = "failed"
        row["error"] = f"worker_exception: {type(exc).__name__}: {exc}"
        return row


def _summarize_arm(rows: Sequence[Mapping[str, Any]], arm_name: str) -> dict[str, Any]:
    arms = [
        row["arms"][arm_name]
        for row in rows
        if row.get("status") == "ok"
        and row.get("arms", {}).get(arm_name, {}).get("status") == "ok"
    ]
    top1 = sum(1 for a in arms if a.get("top1_success"))
    top3 = sum(1 for a in arms if a.get("top3_success"))
    top5 = sum(1 for a in arms if a.get("top5_success"))
    pb1 = sum(1 for a in arms if a.get("top1_pb_chem_valid"))
    pb_pose_valid = sum(int(a.get("pb_chem_valid_pose_count", 0)) for a in arms)
    pb_pose_total = sum(int(a.get("pb_chem_valid_pose_total", 0)) for a in arms)
    rmsds = [
        float(a["top1_rmsd"])
        for a in arms
        if isinstance(a.get("top1_rmsd"), (int, float)) and math.isfinite(float(a["top1_rmsd"]))
    ]
    walls = [float(a.get("wall_sec", 0.0)) for a in arms]
    metal_dists, metal_polar, terms, floor_terms = [], [], [], []
    for arm in arms:
        poses = arm.get("poses") or []
        if not poses:
            continue
        mm = poses[0].get("metal_metrics", {}) or {}
        if isinstance(mm.get("min_distance_angstrom"), (int, float)):
            metal_dists.append(float(mm["min_distance_angstrom"]))
        if isinstance(mm.get("min_polar_ligand_metal_distance_angstrom"), (int, float)):
            metal_polar.append(float(mm["min_polar_ligand_metal_distance_angstrom"]))
        terms.append(float(poses[0].get("metal_coordination_term", 0.0)))
        st = poses[0].get("score_terms", {}) or {}
        if "metal_coordination_wall" in st:
            floor_terms.append(float(st["metal_coordination_wall"]))
        elif "metal_coordination_saturation" in st:
            floor_terms.append(float(st["metal_coordination_saturation"]))
    return {
        "n_ok": len(arms),
        "top1_success": rate_block(top1, len(arms)),
        "top3_success": rate_block(top3, len(arms)),
        "top5_success": rate_block(top5, len(arms)),
        "top1_pb_chem_valid": rate_block(pb1, len(arms)),
        "all_poses_pb_chem_valid": rate_block(pb_pose_valid, pb_pose_total),
        "top1_rmsd": stats_block(rmsds),
        "wall_sec": stats_block(walls),
        "metal_distance_top1": {
            **stats_block(metal_dists),
            "in_1.8_2.6_count": sum(1 for d in metal_dists if 1.8 <= d <= 2.6),
            "in_1.8_2.6_fraction": (
                float(sum(1 for d in metal_dists if 1.8 <= d <= 2.6)) / len(metal_dists)
                if metal_dists
                else None
            ),
        },
        "metal_polar_distance_top1": stats_block(metal_polar),
        "metal_coordination_term_top1_sum": float(sum(terms)),
        "metal_coordination_term_top1_stats": stats_block(terms),
        "metal_term_nonzero_cases": sum(1 for t in terms if abs(t) > 1.0e-12),
        "new_term_keys_present_cases": sum(1 for a in arms if a.get("new_term_keys_present")),
        "torch_imported_cases": sum(1 for a in arms if a.get("torch_imported")),
        "bounded_metal_coord_term_cap_per_pose_observed": {
            "min": min((float(st.get("metal_coordination", 0.0)) for a in arms for p in a.get("poses", []) for st in [p.get("score_terms", {}) or {}]), default=None),
            "max": max((float(st.get("metal_coordination", 0.0)) for a in arms for p in a.get("poses", []) for st in [p.get("score_terms", {}) or {}]), default=None),
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 10B metal_coordination v2 A/B")
    parser.add_argument("--work-root", default=str(WORK_ROOT))
    parser.add_argument("--report-json", default=DEFAULT_JSON)
    parser.add_argument("--report-md", default=DEFAULT_MD)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--threads-per-worker", type=int, default=4)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)
    work_root = Path(args.work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    native_info = _native_module_info()
    if not native_info["is_early_metal_v2_site"]:
        raise SystemExit(
            "metal_v2_ab must be launched with w3 early AVX2 site first on PYTHONPATH: "
            f"got {native_info['module_file']} sha={native_info['module_so_sha256']}"
        )
    cases, recon = _reconstruct_cases()
    if args.limit > 0:
        cases = cases[: int(args.limit)]
    outcomes_path = work_root / "outcomes.jsonl"
    rows_by_id: dict[str, dict[str, Any]] = {}
    if args.resume and outcomes_path.is_file():
        for line in outcomes_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                parsed = json.loads(line)
                rows_by_id[str(parsed["case_id"])] = parsed
    elif not args.resume:
        outcomes_path.write_text("", encoding="utf-8")
    pending = [
        c
        for c in cases
        if c["case_id"] not in rows_by_id or rows_by_id[c["case_id"]].get("status") != "ok"
    ]
    print(
        f"metal_v2_ab: cases={len(cases)} pending={len(pending)} native={native_info['module_file']} sha={native_info['module_so_sha256']}",
        flush=True,
    )
    if pending:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(
            max_workers=int(args.workers),
            mp_context=ctx,
            initializer=_worker_init,
            initargs=(int(args.threads_per_worker),),
        ) as executor:
            fmap = {
                executor.submit(
                    process_case_v2,
                    {"case": case, "work_root": str(work_root)},
                ): case["case_id"]
                for case in pending
            }
            for future in as_completed(fmap):
                cid = fmap[future]
                try:
                    row = future.result()
                except Exception as exc:
                    row = {"case_id": cid, "status": "failed", "error": f"worker_exc: {type(exc).__name__}: {exc}", "arms": {}}
                rows_by_id[cid] = row
                with outcomes_path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n")
                print(
                    f"metal_v2_ab: done {len(rows_by_id)}/{len(cases)} case={cid} status={row.get('status')} err={str(row.get('error'))[:120]}",
                    flush=True,
                )
    ordered = [rows_by_id[c["case_id"]] for c in cases if c["case_id"] in rows_by_id]
    ok_rows = [r for r in ordered if r.get("status") == "ok"]
    off_arms = {r["case_id"]: r["arms"].get("metal_off") for r in ok_rows if r.get("arms", {}).get("metal_off", {}).get("status") == "ok"}
    on_arms = {r["case_id"]: r["arms"].get("metal_on_v2") for r in ok_rows if r.get("arms", {}).get("metal_on_v2", {}).get("status") == "ok"}
    paired_ids = sorted(set(off_arms) & set(on_arms))
    off_top1 = [bool(off_arms[c].get("top1_success")) for c in paired_ids]
    on_top1 = [bool(on_arms[c].get("top1_success")) for c in paired_ids]
    regressions = [
        c
        for c in paired_ids
        if bool(off_arms[c].get("top1_pb_chem_valid")) and not bool(on_arms[c].get("top1_pb_chem_valid"))
    ]
    arm_failures = []
    pb_fail_reason_counts: dict[str, dict[str, int]] = {"metal_off": {}, "metal_on_v2": {}}
    for row in ordered:
        for arm_name in ("metal_off", "metal_on_v2"):
            arm_data = row.get("arms", {}).get(arm_name, {})
            if arm_data.get("status") != "ok":
                arm_failures.append({"case_id": row.get("case_id"), "arm": arm_name, "error": arm_data.get("error")})
                continue
            for pose in arm_data.get("poses") or []:
                if not pose.get("pb_chem_valid"):
                    for fail in pose.get("pb_fails") or []:
                        pb_fail_reason_counts[arm_name][str(fail)] = pb_fail_reason_counts[arm_name].get(str(fail), 0) + 1
    off_total, on_total = sum(off_top1), sum(on_top1)
    w3_artifacts = json.loads(W3_ARTIFACTS.read_text(encoding="utf-8")) if W3_ARTIFACTS.is_file() else {}
    report = {
        "schema_id": SCHEMA_ID,
        **CLAIM_FLAGS,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cohort": recon,
        "w3_artifacts": {
            "path": str(W3_ARTIFACTS),
            "sha256": sha256_file(W3_ARTIFACTS) if W3_ARTIFACTS.is_file() else None,
            "base_commit": w3_artifacts.get("base_commit"),
            "early_native_wheel": w3_artifacts.get("native_wheel"),
            "metal_coordination_v2": w3_artifacts.get("metal_coordination_v2"),
            "hip_ils_provider_library": w3_artifacts.get("hip_ils_provider_library"),
        },
        "native_module_used": native_info,
        "protocol": {
            "pipeline_config": dict(PIPELINE_EVAL_CONFIG),
            "scorer_arms": {
                "metal_off": {"metal_coordination": False},
                "metal_on_v2": {"metal_coordination": True},
            },
            "success_definition": "PB Chem-Valid (PoseBusters 0.3.1 redock) AND symmetry-corrected heavy-atom RMSD <=2.0 A",
            "budget_note": "same as Wave 10A N=31 metal A/B: e4/p8/refine=False/top_k=5/thread=4, R2/R3 disabled (B0 scorer_v2 backbone); not sealed-comparable",
            "gpu_used": False,
            "gpu_note": "CPU-only A/B using w3 early AVX2 wheel; no GPU/ROCm command executed by w1 (slot1 marker not required for this CPU test and was absent at run start)",
            "parallel_execution": {"workers": int(args.workers), "threads_per_worker": int(args.threads_per_worker)},
        },
        "coverage": {
            "selected_cases": len(cases),
            "completed_cases": len(ok_rows),
            "failed_cases": len(ordered) - len(ok_rows),
            "paired_cases": len(paired_ids),
            "unpaired_case_ids": sorted(set(c["case_id"] for c in cases) - set(paired_ids)),
            "arm_failures": arm_failures,
            "pb_fail_reason_counts_by_arm": pb_fail_reason_counts,
            "failures": [
                {"case_id": r.get("case_id"), "error": r.get("error")}
                for r in ordered
                if r.get("status") != "ok"
            ],
        },
        "arms": {
            "metal_off": _summarize_arm(ordered, "metal_off"),
            "metal_on_v2": _summarize_arm(ordered, "metal_on_v2"),
        },
        "paired": {
            "n_paired": len(paired_ids),
            "metal_off_top1_success": rate_block(off_total, len(paired_ids)),
            "metal_on_v2_top1_success": rate_block(on_total, len(paired_ids)),
            "top1_success_delta_count": int(on_total - off_total),
            "top1_success_delta_pp": (100.0 * (on_total - off_total) / len(paired_ids)) if paired_ids else None,
            "top1_success_improvements": sum(1 for a, b in zip(off_top1, on_top1) if b and not a),
            "top1_success_regressions": sum(1 for a, b in zip(off_top1, on_top1) if a and not b),
            "mcnemar": mcnemar_exact_test(on_top1, off_top1),
            "pb_chem_valid_top1_regressions": len(regressions),
            "pb_chem_valid_top1_regression_case_ids": regressions,
            "pb_chem_valid_top1_zero_regressions_gate": len(regressions) == 0,
        },
        "recommendation": (
            "KEEP OPT-IN (default-off) pending external validation"
            if len(regressions) == 0
            else "KEEP OPT-IN (default-off); do NOT promote to default because PB Chem-Valid top-1 regression gate FAILED"
        ),
        "case_summaries": [
            {
                "case_id": row["case_id"],
                "source": row.get("source"),
                "pdb_id": row.get("pdb_id"),
                "ligand_metal_min_distance_angstrom": row.get("ligand_metal_min_distance_angstrom"),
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
                    for arm in ("metal_off", "metal_on_v2")
                },
                "top1_metal_metrics": {
                    arm: (
                        (row.get("arms", {}).get(arm, {}).get("poses") or [{}])[0].get("metal_metrics")
                        if row.get("arms", {}).get(arm, {}).get("poses")
                        else None
                    )
                    for arm in ("metal_off", "metal_on_v2")
                },
            }
            for row in ordered
        ],
    }
    md = [
        "# Step 10 Wave 10B — metal_coordination v2 N=31 paired A/B (w3 early AVX2 wheel)",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False` (plus green/product flags False in JSON)",
        f"- **native module**: `{native_info['module_file']}` sha256 `{native_info['module_so_sha256']}` (expected early metal-v2 sha `{EXPECTED_EARLY_SO_SHA}`)",
        f"- **w3 artifacts**: `{W3_ARTIFACTS}` sha256 `{report['w3_artifacts']['sha256']}`; early wheel `{w3_artifacts.get('native_wheel', {}).get('path')}` sha `{w3_artifacts.get('native_wheel', {}).get('sha256')}`",
        f"- **cohort**: selected `{len(cases)}`, completed `{len(ok_rows)}`, paired `{len(paired_ids)}`; unpaired `{report['coverage']['unpaired_case_ids']}`; arm failures `{len(arm_failures)}` (2FOY CU ligand expected)",
        f"- **budget**: `{json.dumps(PIPELINE_EVAL_CONFIG, sort_keys=True)}` (same as Wave 10A; CPU-only; R2/R3 disabled; no GPU used)",
        "",
        "| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Wall mean/med (s) | metal dist median | 1.8-2.6 frac | metal term sum | nonzero cases |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm in ("metal_off", "metal_on_v2"):
        a = report["arms"][arm]
        md.append(
            f"| `{arm}` | {a['top1_success']['success']}/{a['top1_success']['n']} ({a['top1_success']['pct']:.1f}%) | {a['top3_success']['success']}/{a['top3_success']['n']} | {a['top5_success']['success']}/{a['top5_success']['n']} | "
            f"{a['top1_pb_chem_valid']['success']}/{a['top1_pb_chem_valid']['n']} | {a['all_poses_pb_chem_valid']['success']}/{a['all_poses_pb_chem_valid']['n']} | "
            f"{a['top1_rmsd']['median']:.3f} / {a['top1_rmsd']['mean']:.3f} | {a['wall_sec']['mean']:.3f} / {a['wall_sec']['median']:.3f} | "
            f"{a['metal_distance_top1']['median']:.3f} | {a['metal_distance_top1']['in_1.8_2.6_fraction']:.3f} | {a['metal_coordination_term_top1_sum']:.3f} | {a['metal_term_nonzero_cases']}/{a['n_ok']} |"
        )
    p = report["paired"]
    md.extend(
        [
            "",
            f"- Paired Top-1 delta: `{p['top1_success_delta_count']:+d}` (`{p['top1_success_delta_pp']:+.1f}` pp); improvements `{p['top1_success_improvements']}`, regressions `{p['top1_success_regressions']}`, exact McNemar p=`{p['mcnemar']['p_value']:.6g}`.",
            f"- PB Chem-Valid top-1 regressions: `{p['pb_chem_valid_top1_regressions']}` `{p['pb_chem_valid_top1_regression_case_ids']}`; **zero-regressions gate = `{p['pb_chem_valid_top1_zero_regressions_gate']}`**.",
            f"- PoseBusters failure reasons by arm: `{json.dumps(pb_fail_reason_counts, sort_keys=True)}`.",
            f"- Recommendation: {report['recommendation']}.",
            "- No GPU/ROCm command executed; all claim flags False.",
        ]
    )
    write_json_md(report, "\n".join(md) + "\n", Path(args.report_json), Path(args.report_md))
    print(
        f"metal_v2_ab: wrote {args.report_json} and {args.report_md} paired={len(paired_ids)} gate={report['paired']['pb_chem_valid_top1_zero_regressions_gate']}",
        flush=True,
    )
    return 0 if len(ok_rows) >= 30 and len(paired_ids) >= 30 else 1


if __name__ == "__main__":
    raise SystemExit(main())
