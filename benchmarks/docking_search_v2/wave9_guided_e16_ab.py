#!/usr/bin/env python3
"""Step 9 Wave A — Flagship e=16/p=32 guided_seeds A/B benchmark.

Standalone benchmark runner: never imports ``tools/`` or ``torch``.
Runs the exact frozen flagship ``v2+ils+r35`` docking pipeline
(e=16, n_polish=32, 4 threads, grid_spacing=0.30, top_k=5, refine=True,
R2=default, R3=r35, fixed SEARCH_SEED) on FULL CASF-85 (N=85) and FULL
PB-Unseen-100 (N=100) comparing:

    A0: default flagship (guided_seeds=False)
    A1: guided_seeds=True

Evaluates Top-1 / Top-3 / Top-5 PB-Valid & RMSD <= 2.0 A, RMSD <= 2.0 A,
external PoseBusters 0.3.1 redock Chem-Valid, exact two-sided McNemar tests
(A1 vs A0, A1 vs smina, A0 vs smina), and wall-time / overhead statistics.
All claim flags remain False.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import time
from typing import Any, Mapping, Sequence


SCHEMA_ID = "betelgeuze.step9_waveA_guided_e16_ab_report/1.0.0"
PROTOCOL_ID = "step9-waveA-guided-seeds-flagship-e16-p32-ab/1.0.0"
CONFIG_NAMES = ("A0", "A1")
CONFIG_DESCRIPTIONS = {
    "A0": "default flagship v2+ils+r35 (guided_seeds=False)",
    "A1": "flagship v2+ils+r35 + guided_seeds=True",
}
CONFIG_OVERRIDES = {
    "A0": {"guided_seeds": False},
    "A1": {"guided_seeds": True},
}
EVAL_CONFIG = {
    "top_k": 5,
    "refine": True,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 16,
    "ils_mc_steps": 0,
    "ils_n_polish": 32,
    "ils_thread_count": 4,
    "ils_grid_spacing": 0.30,
    "rescorer_r2_enabled": True,
    "rescorer_r2_model": "default",
    "rescorer_r3_model": "r35",
}
COHORT_ORDER = ("casf85", "pb_unseen")
COHORT_LABELS = {
    "casf85": "CASF-85",
    "pb_unseen": "PB-Unseen-100",
    "pooled_185": "Pooled-185",
}
DEFAULT_MANIFEST_PATHS = {
    "casf85": "/tmp/betelgeuze_casf85/manifest.json",
    "pb_unseen": "/tmp/betelgeuze_pb_unseen/manifest.json",
}
DEFAULT_SMINA_CACHE_DIR = (
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3"
)
DEFAULT_REPORT_PATH = (
    "benchmarks/docking_search_v2/evidence/step9_waveA_guided_e16_report.json"
)
DEFAULT_MARKDOWN_PATH = (
    "benchmarks/docking_search_v2/evidence/step9_waveA_guided_e16_report.md"
)
PB_RMSD_SUCCESS_ANGSTROM = 2.0
REPO_ROOT = Path(__file__).resolve().parents[2]
TIMING_ORDER = (
    "load",
    "pocket",
    "receptor_crop",
    "prepare",
    "scoring_setup",
    "conformers",
    "guided_seeds",
    "search",
    "grid_build",
    "ils_mc_bfgs",
    "exact_polish",
    "batch_scoring",
    "p0_validity",
    "evaluate",
    "rescorer_r2",
    "rescorer_r3_context",
    "rescorer_r3_extract",
    "rescorer_r3_infer",
    "rescorer_r3_pair_nn",
    "rescorer_total",
    "post_relax",
    "write",
)
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_json(value: Any) -> str:
    payload = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def _git_head() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(Path(__file__).resolve().parents[2]),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _as_bool(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, float) and math.isnan(value):
        return False
    return bool(value)


def _is_within(path: str | Path, root: str | Path) -> bool:
    try:
        resolved = Path(path).resolve()
        root_resolved = Path(root).resolve()
    except Exception:
        return False
    return resolved == root_resolved or root_resolved in resolved.parents


def _module_import_paths() -> dict[str, str]:
    import betelgeuze_app.docking_pipeline as pipeline_module
    import betelgeuze_engine_v2 as engine_module
    from betelgeuze_engine_v2.docking import post_relax as post_relax_module

    return {
        "betelgeuze_engine_v2": str(Path(engine_module.__file__).resolve()),
        "betelgeuze_engine_v2.docking.post_relax": str(
            Path(post_relax_module.__file__).resolve()
        ),
        "betelgeuze_app.docking_pipeline": str(
            Path(pipeline_module.__file__).resolve()
        ),
    }


def _verify_worktree_imports() -> dict[str, str]:
    paths = _module_import_paths()
    outside = {
        name: path
        for name, path in paths.items()
        if not _is_within(path, REPO_ROOT)
    }
    if outside:
        raise RuntimeError(
            "benchmark refuses to run against code outside this worktree "
            f"({REPO_ROOT}): {outside}"
        )
    return paths


def _environment_info() -> dict[str, Any]:
    paths = _verify_worktree_imports()
    try:
        affinity = sorted(os.sched_getaffinity(0))
    except Exception:
        affinity = []
    return {
        "repo_root": str(REPO_ROOT),
        "module_files": paths,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "cpu_affinity_count": len(affinity),
        "cpu_count": int(os.cpu_count() or 0),
        "torch_imported_at_startup": bool("torch" in sys.modules),
        "script_path": str(Path(__file__).resolve()),
        "script_sha256": sha256_file(Path(__file__).resolve()),
    }


def _sanitize_timings(raw: Any) -> dict[str, float]:
    if not isinstance(raw, Mapping):
        return {}
    timings: dict[str, float] = {}
    for key, value in raw.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            number = float(value)
            if math.isfinite(number):
                timings[str(key)] = number
    return timings


def categorize_pb_failure(name: str) -> str:
    lowered = str(name).lower()
    if "chirality" in lowered or "stereo" in lowered:
        return "stereochemistry"
    if "bond_length" in lowered:
        return "bond_lengths"
    if "bond_angle" in lowered:
        return "bond_angles"
    if "steric" in lowered or "clash" in lowered:
        return "steric_clash"
    if "flat" in lowered:
        return "flatness"
    if "energy" in lowered:
        return "internal_energy"
    if "volume_overlap" in lowered:
        return "volume_overlap"
    if "distance" in lowered:
        return "distance"
    if (
        "loaded" in lowered
        or "sanit" in lowered
        or "inchi" in lowered
        or "connected" in lowered
        or "formula" in lowered
        or "bonds" in lowered
    ):
        return "chemical_sanity"
    if "cofactor" in lowered or "waters" in lowered:
        return "cofactor_water"
    return "other"


def mcnemar_exact_test(
    first: Sequence[bool],
    second: Sequence[bool],
) -> dict[str, Any]:
    first_list = [bool(v) for v in first]
    second_list = [bool(v) for v in second]
    if len(first_list) != len(second_list):
        raise ValueError("paired success sequences must have equal length")
    b = sum(1 for a, c in zip(first_list, second_list) if a and not c)
    c = sum(1 for a, d in zip(first_list, second_list) if d and not a)
    n = b + c
    if n == 0:
        p_value = 1.0
    else:
        tail = sum(math.comb(n, k) for k in range(0, min(b, c) + 1))
        p_value = min(1.0, 2.0 * tail / float(2**n))
    return {
        "n_paired": len(first_list),
        "discordant_first_only": int(b),
        "discordant_second_only": int(c),
        "p_value": float(p_value),
        "method": "exact two-sided McNemar binomial test",
    }


def _rate_block(success_count: int, n: int) -> dict[str, Any]:
    rate = float(success_count) / float(n) if n > 0 else None
    return {
        "success": int(success_count),
        "n": int(n),
        "rate": rate,
        "pct": None if rate is None else 100.0 * rate,
    }


def _summary_stats(values: Sequence[float]) -> dict[str, Any]:
    numbers = [
        float(v)
        for v in values
        if isinstance(v, (int, float)) and math.isfinite(float(v))
    ]
    if not numbers:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "p95": None,
            "min": None,
            "max": None,
            "sum": 0.0,
        }
    ordered = sorted(numbers)
    p95_index = min(len(ordered) - 1, int(math.ceil(0.95 * len(ordered))) - 1)
    return {
        "n": len(numbers),
        "mean": float(statistics.fmean(numbers)),
        "median": float(statistics.median(numbers)),
        "p95": float(ordered[p95_index]),
        "min": float(min(numbers)),
        "max": float(max(numbers)),
        "sum": float(sum(numbers)),
    }


def load_cases(
    manifest_paths: Mapping[str, str | Path],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cases: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cohort in COHORT_ORDER:
        path = Path(manifest_paths[cohort])
        if not path.is_file():
            raise FileNotFoundError(f"manifest not found for {cohort}: {path}")
        document = json.loads(path.read_text(encoding="utf-8"))
        raw_cases = list(document.get("cases", []))
        provenance.append(
            {
                "cohort": cohort,
                "name": document.get("name"),
                "path": str(path),
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
                "total": len(raw_cases),
            }
        )
        for case in raw_cases:
            case_id = str(case.get("case_id") or case.get("pdb_id"))
            if not case_id:
                raise ValueError(f"case without case_id/pdb_id in {path}")
            if case_id in seen:
                raise ValueError(f"duplicate case_id: {case_id}")
            seen.add(case_id)
            for key in ("receptor_pdb", "init_sdf", "crystal_sdf", "pocket_json"):
                val = case.get(key)
                if not isinstance(val, str) or not Path(val).is_file():
                    raise FileNotFoundError(
                        f"missing input {key} for {case_id}: {val}"
                    )
            pocket = case.get("pocket")
            if not isinstance(pocket, Mapping):
                pocket = json.loads(
                    Path(case["pocket_json"]).read_text(encoding="utf-8")
                )
            cases.append(
                {
                    "case_id": case_id,
                    "pdb_id": str(case.get("pdb_id") or case_id),
                    "cohort": cohort,
                    "receptor_pdb": str(case["receptor_pdb"]),
                    "init_sdf": str(case["init_sdf"]),
                    "crystal_sdf": str(case["crystal_sdf"]),
                    "pocket_json": str(case["pocket_json"]),
                    "pocket": {
                        "center": [float(v) for v in pocket["center"]],
                        "size": [float(v) for v in pocket["size"]],
                    },
                    "heavy_atoms": int(case.get("heavy_atoms", 0)),
                    "rotatable_bonds": int(case.get("rotatable_bonds", 0)),
                }
            )
    return cases, provenance


def load_smina_cache(
    cache_dir: str | Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    directory = Path(cache_dir)
    files = {
        "casf85": "step4_r3_casf85_smina.json",
        "pb_unseen": "step4_r3_pb_unseen_smina.json",
    }
    rows_by_case: dict[str, dict[str, Any]] = {}
    provenance: dict[str, Any] = {
        "source": "cached_per_cohort_smina_json",
        "cache_dir": str(directory),
        "files": [],
    }
    for cohort, filename in files.items():
        path = directory / filename
        if not path.is_file():
            raise FileNotFoundError(f"smina cache missing: {path}")
        document = json.loads(path.read_text(encoding="utf-8"))
        rows = list(document.get("rows", []))
        provenance["files"].append(
            {
                "cohort": cohort,
                "path": str(path),
                "sha256": sha256_file(path),
                "n_rows": len(rows),
                "mode": document.get("mode"),
                "evaluated_at_utc": document.get("evaluated_at_utc"),
            }
        )
        for row in rows:
            case_id = str(row.get("case_id") or row.get("pdb_id"))
            rows_by_case[case_id] = {
                "cohort": cohort,
                "success": bool(row.get("pb_valid_and_le2")),
                "pb_chem_valid": bool(row.get("pb_chem_valid")),
                "top1_rmsd": row.get("top1_rmsd"),
                "elapsed_sec": row.get("elapsed_sec"),
                "status": row.get("status"),
            }
    return rows_by_case, provenance


# ---------------------------------------------------------------------------
# Worker execution
# ---------------------------------------------------------------------------

_WORKER_PB: Any = None
_WORKER_THREADS = 4


def _worker_init(threads_per_worker: int) -> None:
    global _WORKER_THREADS
    _WORKER_THREADS = int(threads_per_worker)
    os.environ["OMP_NUM_THREADS"] = str(_WORKER_THREADS)
    os.environ["OPENBLAS_NUM_THREADS"] = str(_WORKER_THREADS)
    os.environ["MKL_NUM_THREADS"] = str(_WORKER_THREADS)
    os.environ["NUMEXPR_NUM_THREADS"] = str(_WORKER_THREADS)
    os.environ["RAYON_NUM_THREADS"] = str(_WORKER_THREADS)


def _get_posebusters() -> Any:
    global _WORKER_PB
    if _WORKER_PB is None:
        from posebusters import PoseBusters
        _WORKER_PB = PoseBusters(config="redock")
    return _WORKER_PB


def _prepare_case_context(case: Mapping[str, Any]) -> dict[str, Any]:
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdMolAlign

    RDLogger.DisableLog("rdApp.*")
    init_path = case["init_sdf"]
    template_raw = Chem.SDMolSupplier(
        init_path, removeHs=False, sanitize=False
    )[0]
    template_sanitized = Chem.SDMolSupplier(
        init_path, removeHs=False, sanitize=True
    )[0]
    crystal = Chem.SDMolSupplier(
        case["crystal_sdf"], removeHs=False, sanitize=True
    )[0]
    if template_raw is None or template_sanitized is None or crystal is None:
        raise ValueError("RDKit could not parse ligand template/crystal SDF")
    template_noh = Chem.RemoveHs(Chem.Mol(template_sanitized))
    heavy_idx = [
        atom.GetIdx()
        for atom in template_sanitized.GetAtoms()
        if atom.GetAtomicNum() > 1
    ]
    crystal_noh = Chem.RemoveHs(Chem.Mol(crystal))
    if template_noh.GetNumAtoms() != len(heavy_idx):
        raise ValueError("template heavy atom count mismatch")

    def rmsd_fn(coordinates: Sequence[Sequence[float]]) -> float | None:
        mol = Chem.Mol(template_noh)
        conformer = mol.GetConformer()
        for target_index, source_index in enumerate(heavy_idx):
            xyz = coordinates[source_index]
            conformer.SetAtomPosition(
                target_index,
                (float(xyz[0]), float(xyz[1]), float(xyz[2])),
            )
        try:
            return float(
                rdMolAlign.CalcRMS(mol, crystal_noh, maxMatches=1000)
            )
        except Exception:
            try:
                return float(
                    rdMolAlign.GetBestRMS(
                        Chem.Mol(mol), Chem.Mol(crystal_noh), maxMatches=1000
                    )
                )
            except Exception:
                return None

    return {
        "template_raw": template_raw,
        "rmsd_fn": rmsd_fn,
    }


def _write_multi_pose_sdf(
    template_sdf: Any,
    coordinates_list: Sequence[Sequence[Sequence[float]]],
    out_sdf: Path,
    names: Sequence[str],
) -> None:
    from rdkit import Chem

    writer = Chem.SDWriter(str(out_sdf))
    writer.SetForceV3000(False)
    for coordinates, name in zip(coordinates_list, names):
        mol = Chem.Mol(template_sdf)
        mol.SetProp("_Name", str(name))
        conformer = mol.GetConformer()
        for atom_index, xyz in enumerate(coordinates):
            conformer.SetAtomPosition(
                atom_index,
                (float(xyz[0]), float(xyz[1]), float(xyz[2])),
            )
        writer.write(mol)
    writer.close()


def _audit_pose_indices(
    *,
    context: Mapping[str, Any],
    case: Mapping[str, Any],
    indices: Sequence[int],
    coordinates_list: Sequence[Sequence[Sequence[float]]],
    out_dir: Path,
    config_name: str,
    tag: str,
) -> tuple[dict[int, tuple[bool, list[str]]], float]:
    indices = [int(i) for i in indices]
    if not indices:
        return {}, 0.0
    out_sdf = out_dir / f"wave9_pb_{tag}.sdf"
    _write_multi_pose_sdf(
        context["template_raw"],
        [coordinates_list[i] for i in indices],
        out_sdf,
        [f"{case['case_id']}_{config_name}_{tag}_rank{i + 1}" for i in indices],
    )
    started = time.perf_counter()
    try:
        frame = _get_posebusters().bust(
            [str(out_sdf)],
            case["crystal_sdf"],
            case["receptor_pdb"],
        )
        if len(frame.index) != len(indices):
            raise ValueError(
                f"PoseBusters returned {len(frame.index)} rows for "
                f"{len(indices)} poses"
            )
        audited: dict[int, tuple[bool, list[str]]] = {}
        for row_index, pose_index in enumerate(indices):
            row = frame.iloc[row_index]
            fails = [
                str(col)
                for col in frame.columns
                if not str(col).lower().startswith("rmsd_")
                and not _as_bool(row[col])
            ]
            audited[pose_index] = (len(fails) == 0, fails)
        return audited, time.perf_counter() - started
    except Exception as exc:
        err = f"pb_error:{type(exc).__name__}:{exc}"
        return (
            {i: (False, [err]) for i in indices},
            time.perf_counter() - started,
        )


def _failed_config_result(
    *,
    error: str,
    wall_sec: float,
    guided_seeds_enabled: bool,
) -> dict[str, Any]:
    return {
        "status": "failed",
        "error": str(error),
        "wall_sec": float(wall_sec),
        "eval_sec": 0.0,
        "total_sec": float(wall_sec),
        "timings_sec": {},
        "pipeline_timings_sum_sec": 0.0,
        "unaccounted_timing_sec": 0.0,
        "guided_seeds_enabled": bool(guided_seeds_enabled),
        "guided_seeds_ms": 0.0,
        "guided_seed_count": 0,
        "torch_imported": "torch" in sys.modules,
        "success_top1": False,
        "success_top3": False,
        "success_top5": False,
        "rmsd_le2_top1": False,
        "rmsd_le2_top3": False,
        "rmsd_le2_top5": False,
        "pb_chem_valid_top1": False,
        "pb_chem_valid_top5_any": False,
        "top1_rmsd": None,
        "top1_candidate_id": None,
        "top1_score": None,
        "top1_pb_fails": ["pipeline_failed"],
        "pose_results": [],
    }


def _run_one_config(
    case: Mapping[str, Any],
    config_name: str,
    context: Mapping[str, Any],
    work_root: Path,
    eval_config: Mapping[str, Any],
) -> dict[str, Any]:
    import numpy as np
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    overrides = CONFIG_OVERRIDES[config_name]
    enabled_guided = bool(overrides.get("guided_seeds", False))
    out_dir = work_root / f"{case['case_id']}_{config_name}"
    out_dir.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    try:
        result = run_docking_pipeline(
            case["receptor_pdb"],
            case["init_sdf"],
            out_dir,
            pocket=case["pocket"],
            scorer_v2_config=ScorerV2Config(),
            **dict(eval_config),
            **overrides,
        )
    except Exception as exc:
        return _failed_config_result(
            error=f"{type(exc).__name__}: {exc}",
            wall_sec=time.perf_counter() - start,
            guided_seeds_enabled=enabled_guided,
        )
    wall = time.perf_counter() - start
    if result.get("status") != "ok":
        return _failed_config_result(
            error=str(result.get("error", "pipeline status failed")),
            wall_sec=wall,
            guided_seeds_enabled=enabled_guided,
        )
    try:
        top_poses_path = Path(
            str(result.get("top_poses_json_path", out_dir / "top_poses.json"))
        )
        top_poses = json.loads(top_poses_path.read_text(encoding="utf-8"))
        raw_poses = list(top_poses.get("poses", []))[:5]
        timings_raw = _sanitize_timings(result.get("timings_sec", {}) or {})
        pipeline_timings_sum = float(sum(timings_raw.values()))
        guided_ms = (
            1000.0 * float(timings_raw.get("guided_seeds", 0.0))
            if enabled_guided
            else 0.0
        )
        guided_info = result.get("guided_seeds") or {}
        guided_seed_count = (
            int(guided_info.get("seed_count", 0))
            if isinstance(guided_info, Mapping)
            else 0
        )
        rmsd_fn = context["rmsd_fn"]
        coordinates_list = [
            np.asarray(pose["coordinates"], dtype=np.float64).tolist()
            for pose in raw_poses
        ]
        rmsds = [rmsd_fn(coords) for coords in coordinates_list]
        poses_for_eval: list[dict[str, Any]] = []
        for idx, pose in enumerate(raw_poses):
            rmsd_val = rmsds[idx]
            poses_for_eval.append(
                {
                    "rank": int(pose.get("rank", idx + 1)),
                    "candidate_id": str(pose.get("candidate_id", "")),
                    "score": float(pose.get("score", 0.0)),
                    "rmsd": None if rmsd_val is None else float(rmsd_val),
                    "rmsd_le2": bool(
                        rmsd_val is not None
                        and float(rmsd_val) <= PB_RMSD_SUCCESS_ANGSTROM
                    ),
                    "pb_chem_valid": False,
                    "pb_fails": [],
                    "pb_valid_and_le2": False,
                    "pb_audited": False,
                }
            )
        audited: dict[int, tuple[bool, list[str]]] = {}
        eval_sec = 0.0

        def audit(indices: Sequence[int], tag: str) -> None:
            nonlocal eval_sec
            new_indices = sorted(
                {
                    int(i)
                    for i in indices
                    if 0 <= int(i) < len(poses_for_eval) and int(i) not in audited
                }
            )
            if not new_indices:
                return
            res_map, elapsed = _audit_pose_indices(
                context=context,
                case=case,
                indices=new_indices,
                coordinates_list=coordinates_list,
                out_dir=out_dir,
                config_name=config_name,
                tag=tag,
            )
            eval_sec += elapsed
            for i, (chem_valid, fails) in res_map.items():
                audited[i] = (chem_valid, fails)
                entry = poses_for_eval[i]
                entry["pb_chem_valid"] = bool(chem_valid)
                entry["pb_fails"] = [str(f) for f in fails]
                entry["pb_valid_and_le2"] = bool(
                    chem_valid and entry["rmsd_le2"]
                )
                entry["pb_audited"] = True

        def qualifies(i: int) -> bool:
            return bool(i in audited and poses_for_eval[i]["pb_valid_and_le2"])

        if poses_for_eval:
            # Audit all available top-5 poses in one external PoseBusters
            # call so Top-1/Top-3/Top-5 success and PB Chem-Valid are exact.
            audit(list(range(len(poses_for_eval))), "top5")

        top1 = poses_for_eval[0] if poses_for_eval else None
        top3 = poses_for_eval[:3]
        top5 = poses_for_eval[:5]
        return {
            "status": "ok",
            "error": None,
            "wall_sec": float(wall),
            "eval_sec": float(eval_sec),
            "total_sec": float(wall + eval_sec),
            "timings_sec": timings_raw,
            "pipeline_timings_sum_sec": pipeline_timings_sum,
            "unaccounted_timing_sec": float(wall - pipeline_timings_sum),
            "guided_seeds_enabled": enabled_guided,
            "guided_seeds_ms": float(guided_ms),
            "guided_seed_count": int(guided_seed_count),
            "torch_imported": "torch" in sys.modules,
            "success_top1": bool(top1 and top1["pb_valid_and_le2"]),
            "success_top3": any(p["pb_valid_and_le2"] for p in top3),
            "success_top5": any(p["pb_valid_and_le2"] for p in top5),
            "rmsd_le2_top1": bool(top1 and top1["rmsd_le2"]),
            "rmsd_le2_top3": any(p["rmsd_le2"] for p in top3),
            "rmsd_le2_top5": any(p["rmsd_le2"] for p in top5),
            "pb_chem_valid_top1": bool(top1 and top1["pb_chem_valid"]),
            "pb_chem_valid_top5_any": any(p["pb_chem_valid"] for p in top5),
            "top1_rmsd": None if top1 is None else top1["rmsd"],
            "top1_candidate_id": None if top1 is None else top1["candidate_id"],
            "top1_score": None if top1 is None else top1["score"],
            "top1_pb_fails": [] if top1 is None else list(top1["pb_fails"]),
            "pose_results": poses_for_eval,
        }
    except Exception as exc:
        return _failed_config_result(
            error=f"postprocessing error: {type(exc).__name__}: {exc}",
            wall_sec=wall,
            guided_seeds_enabled=enabled_guided,
        )


def process_case_entry(task: Mapping[str, Any]) -> dict[str, Any]:
    case = task["case"]
    work_root = Path(task["work_root"])
    eval_config = dict(task.get("eval_config", EVAL_CONFIG))
    work_root.mkdir(parents=True, exist_ok=True)
    module_paths = _verify_worktree_imports()
    config_results: dict[str, dict[str, Any]] = {}
    try:
        context = _prepare_case_context(case)
    except Exception as exc:
        err = f"case_context_error: {type(exc).__name__}: {exc}"
        for cfg in CONFIG_NAMES:
            config_results[cfg] = _failed_config_result(
                error=err,
                wall_sec=0.0,
                guided_seeds_enabled=bool(CONFIG_OVERRIDES[cfg]["guided_seeds"]),
            )
    else:
        for cfg in CONFIG_NAMES:
            config_results[cfg] = _run_one_config(
                case, cfg, context, work_root, eval_config
            )
    # Clean per-case scratch dir immediately to keep /tmp lean.
    for cfg in CONFIG_NAMES:
        case_dir = work_root / f"{case['case_id']}_{cfg}"
        if case_dir.is_dir():
            shutil.rmtree(case_dir, ignore_errors=True)
    return {
        "case_id": case["case_id"],
        "pdb_id": case["pdb_id"],
        "cohort": case["cohort"],
        "heavy_atoms": int(case.get("heavy_atoms", 0)),
        "rotatable_bonds": int(case.get("rotatable_bonds", 0)),
        "module_paths": module_paths,
        "configs": config_results,
    }


def _append_jsonl(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(payload, allow_nan=False, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
        handle.flush()


def _load_outcomes_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    outcomes: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return outcomes
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            try:
                row = json.loads(text)
            except json.JSONDecodeError:
                continue
            cid = row.get("case_id")
            if isinstance(cid, str) and isinstance(row.get("configs"), Mapping):
                outcomes[cid] = row
    return outcomes


def aggregate_report(
    cases: Sequence[Mapping[str, Any]],
    outcomes_by_case: Mapping[str, Mapping[str, Any]],
    *,
    manifest_provenance: Sequence[Mapping[str, Any]],
    smina_by_case: Mapping[str, Mapping[str, Any]],
    smina_provenance: Mapping[str, Any],
    workers: int,
    threads_per_worker: int,
    environment: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    cohort_groups: dict[str, list[str]] = {
        "CASF-85": [c["case_id"] for c in cases if c["cohort"] == "casf85"],
        "PB-Unseen-100": [c["case_id"] for c in cases if c["cohort"] == "pb_unseen"],
        "Pooled-185": [c["case_id"] for c in cases],
    }
    failures: list[dict[str, Any]] = []
    for c in cases:
        cid = c["case_id"]
        row = outcomes_by_case.get(cid)
        if not isinstance(row, Mapping):
            failures.append({"case_id": cid, "config": "*", "error": "missing_row"})
            continue
        for cfg in CONFIG_NAMES:
            entry = row.get("configs", {}).get(cfg)
            if not isinstance(entry, Mapping) or entry.get("status") != "ok":
                failures.append(
                    {
                        "case_id": cid,
                        "config": cfg,
                        "error": (
                            entry.get("error")
                            if isinstance(entry, Mapping)
                            else "missing_config"
                        ),
                    }
                )

    cohorts_out: dict[str, Any] = {}
    for label, cids in cohort_groups.items():
        n = len(cids)
        section: dict[str, Any] = {"n_cases": n, "configs": {}, "mcnemar": {}}
        for cfg in CONFIG_NAMES:
            ok_rows = []
            for cid in cids:
                row = outcomes_by_case.get(cid, {})
                entry = row.get("configs", {}).get(cfg)
                if isinstance(entry, Mapping) and entry.get("status") == "ok":
                    ok_rows.append(entry)

            def ok_flag(cid: str, key: str) -> bool:
                entry = outcomes_by_case.get(cid, {}).get("configs", {}).get(cfg)
                return bool(
                    isinstance(entry, Mapping)
                    and entry.get("status") == "ok"
                    and entry.get(key) is True
                )

            rmsds = [
                float(r["top1_rmsd"])
                for r in ok_rows
                if isinstance(r.get("top1_rmsd"), (int, float))
                and math.isfinite(float(r["top1_rmsd"]))
            ]
            walls = [float(r["wall_sec"]) for r in ok_rows]
            evals = [float(r.get("eval_sec", 0.0)) for r in ok_rows]
            totals = [float(r.get("total_sec", r["wall_sec"])) for r in ok_rows]
            guided_ms = [float(r.get("guided_seeds_ms", 0.0)) for r in ok_rows]
            phase_keys: list[str] = list(TIMING_ORDER)
            for r in ok_rows:
                timings = r.get("timings_sec", {})
                if isinstance(timings, Mapping):
                    for key in timings:
                        if key not in phase_keys:
                            phase_keys.append(str(key))
            timings_breakdown: dict[str, Any] = {}
            for phase in phase_keys:
                phase_values = []
                for r in ok_rows:
                    timings = r.get("timings_sec", {})
                    value = (
                        timings.get(phase, 0.0)
                        if isinstance(timings, Mapping)
                        else 0.0
                    )
                    if isinstance(value, (int, float)) and not isinstance(
                        value, bool
                    ):
                        phase_values.append(float(value))
                if phase_values:
                    timings_breakdown[phase] = _summary_stats(phase_values)
            timings_sum_values = [
                float(r.get("pipeline_timings_sum_sec", 0.0)) for r in ok_rows
            ]
            unaccounted_values = [
                float(r.get("unaccounted_timing_sec", 0.0)) for r in ok_rows
            ]
            torch_cases = sum(1 for r in ok_rows if r.get("torch_imported"))
            pb_fail_cats: dict[str, int] = {}
            for r in ok_rows:
                for fail_name in r.get("top1_pb_fails", []):
                    cat = categorize_pb_failure(fail_name)
                    pb_fail_cats[cat] = pb_fail_cats.get(cat, 0) + 1
            section["configs"][cfg] = {
                "completed_ok": len(ok_rows),
                "torch_imported_cases": int(torch_cases),
                "success_top1": _rate_block(
                    sum(ok_flag(cid, "success_top1") for cid in cids), n
                ),
                "success_top3": _rate_block(
                    sum(ok_flag(cid, "success_top3") for cid in cids), n
                ),
                "success_top5": _rate_block(
                    sum(ok_flag(cid, "success_top5") for cid in cids), n
                ),
                "rmsd_le2_top1": _rate_block(
                    sum(ok_flag(cid, "rmsd_le2_top1") for cid in cids), n
                ),
                "rmsd_le2_top3": _rate_block(
                    sum(ok_flag(cid, "rmsd_le2_top3") for cid in cids), n
                ),
                "rmsd_le2_top5": _rate_block(
                    sum(ok_flag(cid, "rmsd_le2_top5") for cid in cids), n
                ),
                "pb_chem_valid_top1": _rate_block(
                    sum(ok_flag(cid, "pb_chem_valid_top1") for cid in cids), n
                ),
                "pb_chem_valid_top5_any": _rate_block(
                    sum(ok_flag(cid, "pb_chem_valid_top5_any") for cid in cids), n
                ),
                "top1_rmsd": _summary_stats(rmsds),
                "wall_sec": _summary_stats(walls),
                "eval_sec": _summary_stats(evals),
                "total_sec": _summary_stats(totals),
                "pipeline_timings_sum_sec": _summary_stats(timings_sum_values),
                "unaccounted_timing_sec": _summary_stats(unaccounted_values),
                "guided_seeds_ms": _summary_stats(guided_ms),
                "timings_breakdown": timings_breakdown,
                "top1_pb_failure_categories": dict(sorted(pb_fail_cats.items())),
            }

        # Paired wall-time overhead (A1 - A0) and ratio (A1 / A0)
        wall_deltas = []
        wall_ratios = []
        eval_deltas = []
        total_deltas = []
        phase_deltas: dict[str, list[float]] = {}
        for cid in cids:
            e0 = outcomes_by_case.get(cid, {}).get("configs", {}).get("A0", {})
            e1 = outcomes_by_case.get(cid, {}).get("configs", {}).get("A1", {})
            if e0.get("status") == "ok" and e1.get("status") == "ok":
                w0 = float(e0["wall_sec"])
                w1 = float(e1["wall_sec"])
                wall_deltas.append(w1 - w0)
                eval_deltas.append(
                    float(e1.get("eval_sec", 0.0))
                    - float(e0.get("eval_sec", 0.0))
                )
                total_deltas.append(
                    float(e1.get("total_sec", w1))
                    - float(e0.get("total_sec", w0))
                )
                if w0 > 0.0:
                    wall_ratios.append(w1 / w0)
                t0 = e0.get("timings_sec", {})
                t1 = e1.get("timings_sec", {})
                t0 = t0 if isinstance(t0, Mapping) else {}
                t1 = t1 if isinstance(t1, Mapping) else {}
                for phase in set(t0.keys()) | set(t1.keys()):
                    v0 = t0.get(phase, 0.0)
                    v1 = t1.get(phase, 0.0)
                    if isinstance(v0, (int, float)) and not isinstance(
                        v0, bool
                    ) and isinstance(v1, (int, float)) and not isinstance(
                        v1, bool
                    ):
                        phase_deltas.setdefault(str(phase), []).append(
                            float(v1) - float(v0)
                        )
        mean_w0 = section["configs"]["A0"]["wall_sec"]["mean"]
        mean_w1 = section["configs"]["A1"]["wall_sec"]["mean"]
        med_w0 = section["configs"]["A0"]["wall_sec"]["median"]
        med_w1 = section["configs"]["A1"]["wall_sec"]["median"]
        section["overhead_A1_vs_A0"] = {
            "paired_wall_delta_sec": _summary_stats(wall_deltas),
            "paired_wall_ratio": _summary_stats(wall_ratios),
            "paired_eval_delta_sec": _summary_stats(eval_deltas),
            "paired_total_delta_sec": _summary_stats(total_deltas),
            "paired_phase_delta_sec": {
                phase: _summary_stats(values)
                for phase, values in sorted(phase_deltas.items())
            },
            "mean_wall_delta_sec": (
                None if mean_w0 is None or mean_w1 is None else float(mean_w1 - mean_w0)
            ),
            "mean_wall_ratio": (
                None if not mean_w0 or mean_w1 is None else float(mean_w1 / mean_w0)
            ),
            "median_wall_delta_sec": (
                None if med_w0 is None or med_w1 is None else float(med_w1 - med_w0)
            ),
            "median_wall_ratio": (
                None if not med_w0 or med_w1 is None else float(med_w1 / med_w0)
            ),
        }

        # Cached smina summary
        smina_ok = [smina_by_case[cid] for cid in cids if cid in smina_by_case]
        smina_succ = sum(
            1 for cid in cids if bool(smina_by_case.get(cid, {}).get("success"))
        )
        smina_chem = sum(
            1 for cid in cids if bool(smina_by_case.get(cid, {}).get("pb_chem_valid"))
        )
        smina_rmsds = [
            float(r["top1_rmsd"])
            for r in smina_ok
            if isinstance(r.get("top1_rmsd"), (int, float))
            and math.isfinite(float(r["top1_rmsd"]))
        ]
        section["cached_smina"] = {
            "n_matched": len(smina_ok),
            "success_top1": _rate_block(smina_succ, n),
            "pb_chem_valid_top1": _rate_block(smina_chem, n),
            "top1_rmsd": _summary_stats(smina_rmsds),
        }

        # Exact two-sided McNemar on Top-1 PB-Valid & RMSD <= 2.0 A
        seq_a0 = [
            bool(
                outcomes_by_case.get(cid, {})
                .get("configs", {})
                .get("A0", {})
                .get("success_top1")
                is True
            )
            for cid in cids
        ]
        seq_a1 = [
            bool(
                outcomes_by_case.get(cid, {})
                .get("configs", {})
                .get("A1", {})
                .get("success_top1")
                is True
            )
            for cid in cids
        ]
        seq_sm = [bool(smina_by_case.get(cid, {}).get("success")) for cid in cids]
        section["mcnemar"] = {
            "A1_vs_A0": mcnemar_exact_test(seq_a1, seq_a0),
            "A1_vs_smina": mcnemar_exact_test(seq_a1, seq_sm),
            "A0_vs_smina": mcnemar_exact_test(seq_a0, seq_sm),
        }
        # Also record discordant case IDs for A1 vs A0 for full transparency
        section["discordant_A1_vs_A0"] = {
            "A1_only_wins": [
                cid for cid, a1, a0 in zip(cids, seq_a1, seq_a0) if a1 and not a0
            ],
            "A0_only_wins": [
                cid for cid, a1, a0 in zip(cids, seq_a1, seq_a0) if a0 and not a1
            ],
        }
        cohorts_out[label] = section

    # Verdict computation (objective, zero-spin)
    casf = cohorts_out["CASF-85"]
    pb = cohorts_out["PB-Unseen-100"]
    pooled = cohorts_out["Pooled-185"]
    casf_a0_pct = float(casf["configs"]["A0"]["success_top1"]["pct"] or 0.0)
    casf_a1_pct = float(casf["configs"]["A1"]["success_top1"]["pct"] or 0.0)
    casf_sm_pct = float(casf["cached_smina"]["success_top1"]["pct"] or 0.0)
    pb_a0_pct = float(pb["configs"]["A0"]["success_top1"]["pct"] or 0.0)
    pb_a1_pct = float(pb["configs"]["A1"]["success_top1"]["pct"] or 0.0)
    pooled_a0_pct = float(pooled["configs"]["A0"]["success_top1"]["pct"] or 0.0)
    pooled_a1_pct = float(pooled["configs"]["A1"]["success_top1"]["pct"] or 0.0)
    casf_gap_a0 = casf_a0_pct - casf_sm_pct
    casf_gap_a1 = casf_a1_pct - casf_sm_pct
    casf_gap_closed = bool(casf_a1_pct >= casf_sm_pct)
    casf_mcnemar_p = float(casf["mcnemar"]["A1_vs_A0"]["p_value"])
    pooled_mcnemar_p = float(pooled["mcnemar"]["A1_vs_A0"]["p_value"])
    casf_a1_vs_smina_p = float(casf["mcnemar"]["A1_vs_smina"]["p_value"])
    pb_no_regression = bool(pb_a1_pct >= pb_a0_pct)
    pooled_improves = bool(pooled_a1_pct > pooled_a0_pct)
    significant = bool(casf_mcnemar_p < 0.05 or pooled_mcnemar_p < 0.05)
    decision_criteria = {
        "casf85_gap_closed_A1_ge_smina": casf_gap_closed,
        "pb_unseen_no_regression_A1_ge_A0": pb_no_regression,
        "pooled_185_A1_gt_A0": pooled_improves,
        "mcnemar_A1_vs_A0_p_lt_0.05_casf_or_pooled": significant,
    }
    promote_to_default = bool(all(decision_criteria.values()))
    if promote_to_default:
        recommendation = "promote_to_default"
    else:
        recommendation = "keep_opt_in"
    failed_criteria = [
        name for name, passed in decision_criteria.items() if not passed
    ]
    promotion_rationale = (
        "all pre-declared criteria passed"
        if promote_to_default
        else "failed criteria: " + ", ".join(failed_criteria)
    )
    completed_case_count = sum(
        1
        for c in cases
        if c["case_id"] in outcomes_by_case
        and all(
            outcomes_by_case[c["case_id"]]
            .get("configs", {})
            .get(cfg, {})
            .get("status")
            == "ok"
            for cfg in CONFIG_NAMES
        )
    )
    worker_module_paths: dict[str, int] = {}
    for c in cases:
        row = outcomes_by_case.get(c["case_id"], {})
        paths = row.get("module_paths")
        if isinstance(paths, Mapping):
            key = json.dumps(paths, sort_keys=True)
            worker_module_paths[key] = worker_module_paths.get(key, 0) + 1
    worker_imports_in_worktree = bool(worker_module_paths) and all(
        all(_is_within(path, REPO_ROOT) for path in json.loads(key).values())
        for key in worker_module_paths
    )

    return {
        "schema_id": SCHEMA_ID,
        "protocol_id": PROTOCOL_ID,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_head": _git_head(),
        **CLAIM_FLAGS,
        "environment": dict(environment) if environment is not None else {},
        "protocol": {
            "budget": "frozen_flagship_e16_p32_thread4",
            "eval_config": dict(EVAL_CONFIG),
            "configs": {
                cfg: {
                    "description": CONFIG_DESCRIPTIONS[cfg],
                    "overrides": dict(CONFIG_OVERRIDES[cfg]),
                }
                for cfg in CONFIG_NAMES
            },
            "parallel_execution": {
                "workers": int(workers),
                "threads_per_worker": int(threads_per_worker),
                "nominal_total_threads": int(workers * threads_per_worker),
            },
            "metric": "Top-1 / Top-3 / Top-5 PB-Valid & symmetry-corrected heavy-atom RMSD <= 2.0 A + RMSD <= 2.0 A (PoseBusters 0.3.1 redock); all available top-5 poses audited externally per case/config",
            "wall_definition": "wall_sec measures run_docking_pipeline only; external PoseBusters audit time is recorded separately as eval_sec; total_sec = wall_sec + eval_sec",
            "promotion_decision_rule": {
                "description": "Promote guided_seeds=True to default only if ALL of these pre-declared criteria hold",
                "criteria": {
                    "casf85_gap_closed_A1_ge_smina": "CASF-85 Top-1 PB-Valid & RMSD<=2.0A rate for A1 >= cached smina",
                    "pb_unseen_no_regression_A1_ge_A0": "PB-Unseen-100 A1 rate >= A0 rate",
                    "pooled_185_A1_gt_A0": "Pooled-185 A1 rate > A0 rate",
                    "mcnemar_A1_vs_A0_p_lt_0.05_casf_or_pooled": "exact two-sided McNemar p < 0.05 for A1 vs A0 on CASF-85 or Pooled-185",
                },
            },
        },
        "inputs": {
            "manifest_provenance": list(manifest_provenance),
            "case_count_total": len(cases),
            "completed_case_count": completed_case_count,
            "all_cases_completed": bool(completed_case_count == len(cases)),
            "missing_or_failed_count": len(failures),
            "case_ids_sha256": sha256_json([c["case_id"] for c in cases]),
            "smina_rows_matched": sum(
                1 for c in cases if c["case_id"] in smina_by_case
            ),
            "all_smina_rows_matched": bool(
                all(c["case_id"] in smina_by_case for c in cases)
            ),
            "worker_module_import_provenance": {
                "all_cases_in_worktree": worker_imports_in_worktree,
                "distinct_path_sets": len(worker_module_paths),
                "cases_with_paths": sum(worker_module_paths.values()),
            },
        },
        "baseline_provenance": {"cached_smina": dict(smina_provenance)},
        "cohorts": cohorts_out,
        "verdict": {
            "casf85_a0_vs_smina_gap_pp": round(casf_gap_a0, 3),
            "casf85_a1_vs_smina_gap_pp": round(casf_gap_a1, 3),
            "casf85_a1_vs_a0_delta_pp": round(casf_a1_pct - casf_a0_pct, 3),
            "pb_unseen_a1_vs_a0_delta_pp": round(pb_a1_pct - pb_a0_pct, 3),
            "pooled_185_a1_vs_a0_delta_pp": round(pooled_a1_pct - pooled_a0_pct, 3),
            "casf85_gap_closed": casf_gap_closed,
            "casf85_gap_resolved": casf_gap_closed,
            "casf85_mcnemar_A1_vs_A0_p": casf_mcnemar_p,
            "casf85_mcnemar_A1_vs_smina_p": casf_a1_vs_smina_p,
            "pooled_185_mcnemar_A1_vs_A0_p": pooled_mcnemar_p,
            "pb_unseen_no_regression": pb_no_regression,
            "decision_criteria": decision_criteria,
            "promote_to_default_supported": promote_to_default,
            "promotion_rationale": promotion_rationale,
            "recommendation": recommendation,
        },
        "failures": failures,
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    def cell(block: Mapping[str, Any]) -> str:
        pct = block.get("pct")
        pct_str = "n/a" if pct is None else f"{float(pct):.1f}%"
        return f"{block['success']}/{block['n']} ({pct_str})"

    def fmt(val: Any, digits: int = 3) -> str:
        return "n/a" if val is None else f"{float(val):.{digits}f}"

    lines = [
        "# Step 9 Wave A — Flagship e=16/p=32 `guided_seeds` A/B Report",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False`",
        f"- **protocol**: `{report['protocol_id']}` | budget: `{report['protocol']['budget']}`",
        f"- **git HEAD**: `{report['git_head']}` | generated UTC: `{report['generated_at_utc']}`",
        f"- **coverage**: `{report['inputs']['completed_case_count']}/{report['inputs']['case_count_total']}` completed, `{report['inputs']['missing_or_failed_count']}` missing/failed",
        f"- **eval_config**: `{json.dumps(report['protocol']['eval_config'], sort_keys=True)}`",
        f"- **parallel workers**: `{report['protocol']['parallel_execution']['workers']}` workers x `{report['protocol']['parallel_execution']['threads_per_worker']}` ILS threads (`{report['protocol']['parallel_execution']['nominal_total_threads']}` threads nominal)",
        "",
        "## 1. Success Rates (PB-Valid & RMSD <= 2.0 A, and RMSD <= 2.0 A)",
        "",
        "| Cohort | Config | Top-1 PB-Valid & <=2A | Top-3 PB-Valid & <=2A | Top-5 PB-Valid & <=2A | Top-1 <=2A | Top-3 <=2A | Top-5 <=2A | PB Chem-Valid Top-1 | Top-1 RMSD med / mean (A) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label in ("CASF-85", "PB-Unseen-100", "Pooled-185"):
        coh = report["cohorts"][label]
        for cfg in CONFIG_NAMES:
            c = coh["configs"][cfg]
            lines.append(
                f"| {label} | `{cfg}` | {cell(c['success_top1'])} | {cell(c['success_top3'])} | "
                f"{cell(c['success_top5'])} | {cell(c['rmsd_le2_top1'])} | {cell(c['rmsd_le2_top3'])} | "
                f"{cell(c['rmsd_le2_top5'])} | {cell(c['pb_chem_valid_top1'])} | "
                f"{fmt(c['top1_rmsd']['median'])} / {fmt(c['top1_rmsd']['mean'])} |"
            )
        sm = coh["cached_smina"]
        lines.append(
            f"| {label} | `smina (cached)` | {cell(sm['success_top1'])} | n/a | n/a | "
            f"n/a | n/a | n/a | {cell(sm['pb_chem_valid_top1'])} | "
            f"{fmt(sm['top1_rmsd']['median'])} / {fmt(sm['top1_rmsd']['mean'])} |"
        )

    lines.extend(
        [
            "",
            "## 2. Exact Two-Sided McNemar Tests (Top-1 PB-Valid & RMSD <= 2.0 A)",
            "",
            "| Cohort | Comparison | First-only wins | Second-only wins | Exact two-sided p-value |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for label in ("CASF-85", "PB-Unseen-100", "Pooled-185"):
        mc = report["cohorts"][label]["mcnemar"]
        for comp in ("A1_vs_A0", "A1_vs_smina", "A0_vs_smina"):
            e = mc[comp]
            lines.append(
                f"| {label} | `{comp}` | {e['discordant_first_only']} | "
                f"{e['discordant_second_only']} | {e['p_value']:.6g} |"
            )

    lines.extend(
        [
            "",
            "## 3. Wall-Time & Overhead (`A1` vs `A0`)",
            "",
            "| Cohort | A0 wall mean / med (s) | A1 wall mean / med (s) | Overhead mean / med (A1 - A0, s) | Ratio mean / med (A1 / A0) | `guided_seeds` mean / med (ms) | PB eval mean / med (s) | Total (pipeline+PB) mean / med (s) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for label in ("CASF-85", "PB-Unseen-100", "Pooled-185"):
        coh = report["cohorts"][label]
        w0 = coh["configs"]["A0"]["wall_sec"]
        w1 = coh["configs"]["A1"]["wall_sec"]
        ov = coh["overhead_A1_vs_A0"]
        gs = coh["configs"]["A1"]["guided_seeds_ms"]
        e1 = coh["configs"]["A1"]["eval_sec"]
        t0 = coh["configs"]["A0"]["total_sec"]
        t1 = coh["configs"]["A1"]["total_sec"]
        lines.append(
            f"| {label} | {fmt(w0['mean'])} / {fmt(w0['median'])} | "
            f"{fmt(w1['mean'])} / {fmt(w1['median'])} | "
            f"{fmt(ov['paired_wall_delta_sec']['mean'], 3)} / {fmt(ov['paired_wall_delta_sec']['median'], 3)} | "
            f"{fmt(ov['mean_wall_ratio'], 3)}x / {fmt(ov['median_wall_ratio'], 3)}x | "
            f"{fmt(gs['mean'], 1)} / {fmt(gs['median'], 1)} | "
            f"{fmt(e1['mean'])} / {fmt(e1['median'])} | "
            f"{fmt(t0['mean'])}/{fmt(t1['mean'])} / {fmt(t0['median'])}/{fmt(t1['median'])} |"
        )

    lines.extend(
        [
            "",
            "### 3a. Pipeline Timing Breakdown (mean seconds; paired delta mean / median A1 - A0)",
            "",
            "| Phase | CASF-85 A0 | CASF-85 A1 | CASF-85 delta | PB-Unseen-100 A0 | PB-Unseen-100 A1 | PB-Unseen-100 delta | Pooled-185 A0 | Pooled-185 A1 | Pooled-185 delta |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    breakdown_phases = [
        "load",
        "prepare",
        "conformers",
        "guided_seeds",
        "search",
        "grid_build",
        "ils_mc_bfgs",
        "exact_polish",
        "p0_validity",
        "rescorer_r2",
        "rescorer_r3_context",
        "rescorer_r3_extract",
        "rescorer_r3_infer",
        "rescorer_r3_pair_nn",
        "rescorer_total",
        "post_relax",
        "write",
    ]
    for phase in breakdown_phases:
        row_cells = []
        present = False
        for label in ("CASF-85", "PB-Unseen-100", "Pooled-185"):
            coh = report["cohorts"][label]
            a0 = coh["configs"]["A0"]["timings_breakdown"].get(phase)
            a1 = coh["configs"]["A1"]["timings_breakdown"].get(phase)
            delta = coh["overhead_A1_vs_A0"]["paired_phase_delta_sec"].get(
                phase
            )
            if a0 is not None or a1 is not None:
                present = True
            row_cells.extend(
                [
                    fmt(None if a0 is None else a0["mean"], 4),
                    fmt(None if a1 is None else a1["mean"], 4),
                    (
                        f"{fmt(None if delta is None else delta['mean'], 4)} / "
                        f"{fmt(None if delta is None else delta['median'], 4)}"
                    ),
                ]
            )
        if present:
            lines.append(f"| `{phase}` | " + " | ".join(row_cells) + " |")
    lines.extend(
        [
            "",
            "Paired totals (mean / median seconds):",
            "",
            "| Cohort | A0 wall | A1 wall | Overhead wall (mean / med) | PB eval delta (mean) | Total (pipeline+PB) delta (mean) |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for label in ("CASF-85", "PB-Unseen-100", "Pooled-185"):
        coh = report["cohorts"][label]
        a0 = coh["configs"]["A0"]
        a1 = coh["configs"]["A1"]
        ov = coh["overhead_A1_vs_A0"]
        lines.append(
            f"| {label} | {fmt(a0['wall_sec']['mean'], 3)} / {fmt(a0['wall_sec']['median'], 3)} | "
            f"{fmt(a1['wall_sec']['mean'], 3)} / {fmt(a1['wall_sec']['median'], 3)} | "
            f"{fmt(ov['paired_wall_delta_sec']['mean'], 4)} / {fmt(ov['paired_wall_delta_sec']['median'], 4)} | "
            f"{fmt(ov['paired_eval_delta_sec']['mean'], 4)} | "
            f"{fmt(ov['paired_total_delta_sec']['mean'], 4)} |"
        )

    v = report["verdict"]
    casf_disc = report["cohorts"]["CASF-85"]["discordant_A1_vs_A0"]
    pb_disc = report["cohorts"]["PB-Unseen-100"]["discordant_A1_vs_A0"]
    env = report.get("environment", {})
    lines.extend(
        [
            "",
            "## 4. Zero-Spin Judgment (Gap Closure & Default Promotion)",
            "",
            f"- **CASF-85 `A0` vs `smina` gap**: `{v['casf85_a0_vs_smina_gap_pp']:+.1f}%p`",
            f"- **CASF-85 `A1` vs `smina` gap**: `{v['casf85_a1_vs_smina_gap_pp']:+.1f}%p`",
            f"- **CASF-85 `A1 - A0` delta**: `{v['casf85_a1_vs_a0_delta_pp']:+.1f}%p` (A1-only wins: {len(casf_disc['A1_only_wins'])}, A0-only wins: {len(casf_disc['A0_only_wins'])}, McNemar p={report['cohorts']['CASF-85']['mcnemar']['A1_vs_A0']['p_value']:.6g})",
            f"- **PB-Unseen-100 `A1 - A0` delta**: `{v['pb_unseen_a1_vs_a0_delta_pp']:+.1f}%p` (A1-only wins: {len(pb_disc['A1_only_wins'])}, A0-only wins: {len(pb_disc['A0_only_wins'])}, McNemar p={report['cohorts']['PB-Unseen-100']['mcnemar']['A1_vs_A0']['p_value']:.6g})",
            f"- **Pooled-185 `A1 - A0` delta**: `{v['pooled_185_a1_vs_a0_delta_pp']:+.1f}%p` (McNemar p={report['cohorts']['Pooled-185']['mcnemar']['A1_vs_A0']['p_value']:.6g})",
            f"- **CASF-85 `-2.4%p` gap closed?**: `{'YES' if v['casf85_gap_closed'] else 'NO'}` (A1 `{report['cohorts']['CASF-85']['configs']['A1']['success_top1']['success']}/85` vs smina `{report['cohorts']['CASF-85']['cached_smina']['success_top1']['success']}/85`; A1 vs smina exact McNemar p={v['casf85_mcnemar_A1_vs_smina_p']:.6g})",
            f"- **Pre-declared promotion criteria**: `{json.dumps(v['decision_criteria'], sort_keys=True)}`",
            f"- **Promote `guided_seeds=True` to default supported?**: `{'YES' if v['promote_to_default_supported'] else 'NO'}` ({v['promotion_rationale']})",
            f"- **Promotion recommendation**: **`{v['recommendation']}`**",
            "",
            "### Discordant Top-1 Cases (`A1` vs `A0`)",
            f"- CASF-85 A1-only wins ({len(casf_disc['A1_only_wins'])}): `{casf_disc['A1_only_wins']}`",
            f"- CASF-85 A0-only wins ({len(casf_disc['A0_only_wins'])}): `{casf_disc['A0_only_wins']}`",
            f"- PB-Unseen-100 A1-only wins ({len(pb_disc['A1_only_wins'])}): `{pb_disc['A1_only_wins']}`",
            f"- PB-Unseen-100 A0-only wins ({len(pb_disc['A0_only_wins'])}): `{pb_disc['A0_only_wins']}`",
            "",
            "## 5. Honesty & Limitations",
            "",
            "- Public redocking benchmark only (not prospective affinity or therapeutic validation).",
            "- All claim flags remain `False` (`claim_safe=False`, `calibrated=False`, `scientifically_validated=False`).",
            f"- Zero `torch` imports verified across worker executions (`torch_imported_cases` A0/A1/Pooled: `{report['cohorts']['Pooled-185']['configs']['A0']['torch_imported_cases']}` / `{report['cohorts']['Pooled-185']['configs']['A1']['torch_imported_cases']}`).",
            f"- Coverage: `{report['inputs']['completed_case_count']}/{report['inputs']['case_count_total']}` cases completed for both arms; `{report['inputs']['missing_or_failed_count']}` failures; all smina rows matched: `{report['inputs']['all_smina_rows_matched']}`.",
            f"- Worktree import check: main environment `{env.get('repo_root')}`; worker module imports all inside worktree: `{report['inputs']['worker_module_import_provenance']['all_cases_in_worktree']}`; module files: `{json.dumps(env.get('module_files', {}), sort_keys=True)}`.",
            "- Timing: `wall_sec` is measured around `run_docking_pipeline`; external PoseBusters audit (`eval_sec`) is reported separately and included in `total_sec`.",
            "- The promotion decision rule was fixed in the protocol before seeing outcomes; no ceiling/floor clip, no winsorization, no outcome-based exclusions.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 9 Wave A flagship e=16/p=32 guided_seeds A/B benchmark."
    )
    parser.add_argument("--out-dir", default="/tmp/wave9_guided_e16_ab")
    parser.add_argument("--report-out", default=DEFAULT_REPORT_PATH)
    parser.add_argument("--markdown-out", default=DEFAULT_MARKDOWN_PATH)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--threads-per-worker", type=int, default=4)
    parser.add_argument("--smina-cache-dir", default=DEFAULT_SMINA_CACHE_DIR)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--aggregate-only", action="store_true")
    args = parser.parse_args(argv)

    environment = _environment_info()
    print(
        "wave9_guided_e16_ab: env "
        + json.dumps(environment, sort_keys=True),
        flush=True,
    )
    cases, manifest_prov = load_cases(DEFAULT_MANIFEST_PATHS)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    outcomes_path = out_dir / "outcomes.jsonl"
    work_root = out_dir / "work"

    if args.aggregate_only:
        outcomes = _load_outcomes_jsonl(outcomes_path)
    else:
        if args.resume:
            outcomes = _load_outcomes_jsonl(outcomes_path)
        else:
            outcomes_path.write_text("", encoding="utf-8")
            outcomes = {}
        pending = [
            c
            for c in cases
            if c["case_id"] not in outcomes
            or not all(
                outcomes[c["case_id"]].get("configs", {}).get(cfg, {}).get("status")
                == "ok"
                for cfg in CONFIG_NAMES
            )
        ]
        print(
            f"wave9_guided_e16_ab: total={len(cases)} done={len(outcomes)} "
            f"pending={len(pending)} workers={args.workers} threads/worker={args.threads_per_worker}",
            flush=True,
        )
        if pending:
            ctx = mp.get_context("spawn")
            started = time.perf_counter()
            done_now = 0
            with ProcessPoolExecutor(
                max_workers=args.workers,
                mp_context=ctx,
                initializer=_worker_init,
                initargs=(args.threads_per_worker,),
            ) as ex:
                fut_map = {
                    ex.submit(
                        process_case_entry,
                        {
                            "case": dict(c),
                            "work_root": str(work_root),
                            "eval_config": dict(EVAL_CONFIG),
                        },
                    ): c
                    for c in pending
                }
                for fut in as_completed(fut_map):
                    c = fut_map[fut]
                    try:
                        row = fut.result()
                    except Exception as exc:
                        row = {
                            "case_id": c["case_id"],
                            "pdb_id": c["pdb_id"],
                            "cohort": c["cohort"],
                            "heavy_atoms": c.get("heavy_atoms", 0),
                            "rotatable_bonds": c.get("rotatable_bonds", 0),
                            "configs": {
                                cfg: _failed_config_result(
                                    error=f"worker_exc: {type(exc).__name__}: {exc}",
                                    wall_sec=0.0,
                                    guided_seeds_enabled=bool(
                                        CONFIG_OVERRIDES[cfg]["guided_seeds"]
                                    ),
                                )
                                for cfg in CONFIG_NAMES
                            },
                        }
                    _append_jsonl(outcomes_path, row)
                    outcomes[c["case_id"]] = row
                    done_now += 1
                    el = time.perf_counter() - started
                    rate = done_now / el if el > 0 else 0.0
                    eta = (len(pending) - done_now) / rate if rate > 0 else 0.0
                    cfg_status = {
                        cfg: (
                            "ok"
                            if row.get("configs", {}).get(cfg, {}).get("status")
                            == "ok"
                            else str(
                                row.get("configs", {})
                                .get(cfg, {})
                                .get("error", "failed")
                            )[:120]
                        )
                        for cfg in CONFIG_NAMES
                    }
                    walls = {
                        cfg: round(
                            float(
                                row.get("configs", {})
                                .get(cfg, {})
                                .get("wall_sec", 0.0)
                            ),
                            3,
                        )
                        for cfg in CONFIG_NAMES
                    }
                    print(
                        f"wave9_guided_e16_ab: done={done_now}/{len(pending)} "
                        f"total={len(outcomes)}/{len(cases)} "
                        f"elapsed={el:.1f}s rate={rate:.3f} cases/s eta={eta:.0f}s "
                        f"case={c['case_id']} cohort={c['cohort']} "
                        f"wall={walls} status={cfg_status}",
                        flush=True,
                    )

    smina_rows, smina_prov = load_smina_cache(args.smina_cache_dir)
    report = aggregate_report(
        cases,
        outcomes,
        manifest_provenance=manifest_prov,
        smina_by_case=smina_rows,
        smina_provenance=smina_prov,
        workers=args.workers,
        threads_per_worker=args.threads_per_worker,
        environment=environment,
    )
    report_path = Path(args.report_out)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    md_path = Path(args.markdown_out)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(render_markdown(report), encoding="utf-8")
    print(f"wave9_guided_e16_ab: wrote {report_path} and {md_path}", flush=True)
    print(
        "wave9_guided_e16_ab: "
        f"completed={report['inputs']['completed_case_count']}/"
        f"{report['inputs']['case_count_total']} "
        f"failures={report['inputs']['missing_or_failed_count']} "
        f"CASF-85 A0={report['cohorts']['CASF-85']['configs']['A0']['success_top1']['success']}/85 "
        f"A1={report['cohorts']['CASF-85']['configs']['A1']['success_top1']['success']}/85 "
        f"PB-Unseen-100 A0={report['cohorts']['PB-Unseen-100']['configs']['A0']['success_top1']['success']}/100 "
        f"A1={report['cohorts']['PB-Unseen-100']['configs']['A1']['success_top1']['success']}/100 "
        f"gap_closed={report['verdict']['casf85_gap_closed']} "
        f"recommendation={report['verdict']['recommendation']}",
        flush=True,
    )
    complete = bool(
        report["inputs"]["all_cases_completed"]
        and report["inputs"]["missing_or_failed_count"] == 0
        and report["inputs"]["all_smina_rows_matched"]
    )
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
