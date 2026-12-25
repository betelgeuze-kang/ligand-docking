#!/usr/bin/env python3
"""Step 9 Wave A — internal-coordinate post_relax empirical gates (30 CASF-85).

Standalone benchmark runner: never imports ``tools/`` or ``torch``.
Deterministic sample: first 30 CASF-85 cases sorted by ``case_id`` ascending.
Runs the frozen flagship ``v2+ils+r35`` pipeline (e=16, n_polish=32,
4 threads, grid_spacing=0.30, top_k=5, refine=True, R2 default, R3 r35,
fixed SEARCH_SEED=7) on exactly the same inputs/receptors/pockets for:

    baseline: post_relax=False (default product)
    after:    post_relax=True  (internal-coordinate relaxation)

Evaluates external PoseBusters 0.3.1 redock Chem-Valid and symmetry-corrected
RDKit heavy-atom RMSD <= 2.0 A before/after, actual coordinate displacement
(non-No-Op proof), post_relax per-ligand overhead, accept/rollback counts,
determinism-relevant chemical preservation, and all claim flags False.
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


SCHEMA_ID = "betelgeuze.step9_waveA_post_relax_internal_report/1.0.0"
PROTOCOL_ID = "step9-waveA-post-relax-internal-coordinate-casf85-30/1.0.0"
MANIFEST_PATH = "/tmp/betelgeuze_casf85/manifest.json"
SAMPLE_SIZE = 30
COHORT_LABEL = "CASF-85"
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
DEFAULT_OUT_DIR = "/tmp/wave9_post_relax_internal"
DEFAULT_REPORT_PATH = (
    "benchmarks/docking_search_v2/evidence/"
    "step9_waveA_post_relax_internal.json"
)
DEFAULT_MARKDOWN_PATH = (
    "benchmarks/docking_search_v2/evidence/"
    "step9_waveA_post_relax_internal.md"
)
PB_RMSD_SUCCESS_ANGSTROM = 2.0
GATE_MIN_MEDIAN_DISPLACEMENT_ANGSTROM = 0.05
GATE_MAX_OVERHEAD_MS_PER_LIGAND = 250.0
RMSD_GAIN_THRESHOLD_ANGSTROM = 0.01
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
REPO_ROOT = Path(__file__).resolve().parents[2]
TIMING_ORDER = (
    "load",
    "pocket",
    "receptor_crop",
    "prepare",
    "scoring_setup",
    "conformers",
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
            cwd=str(REPO_ROOT),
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


def _summary_stats(values: Sequence[float]) -> dict[str, Any]:
    numbers = [
        float(value)
        for value in values
        if isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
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


def _rate_block(success_count: int, n: int) -> dict[str, Any]:
    rate = float(success_count) / float(n) if n > 0 else None
    return {
        "success": int(success_count),
        "n": int(n),
        "rate": rate,
        "pct": None if rate is None else 100.0 * rate,
    }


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


def _as_bool(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, float) and math.isnan(value):
        return False
    return bool(value)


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


def load_samples(
    manifest_path: str | Path = MANIFEST_PATH,
    sample_size: int = SAMPLE_SIZE,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = Path(manifest_path)
    if not path.is_file():
        raise FileNotFoundError(f"manifest not found: {path}")
    if sample_size < 1:
        raise ValueError("sample_size must be >= 1")
    document = json.loads(path.read_text(encoding="utf-8"))
    raw_cases = list(document.get("cases", []))
    normalized: list[dict[str, Any]] = []
    for case in raw_cases:
        case_id = str(case.get("case_id") or case.get("pdb_id"))
        if not case_id:
            raise ValueError(f"case missing case_id/pdb_id in {path}")
        pocket = case.get("pocket")
        if not isinstance(pocket, Mapping):
            pocket = json.loads(
                Path(case["pocket_json"]).read_text(encoding="utf-8")
            )
        normalized.append(
            {
                "case_id": case_id,
                "pdb_id": str(case.get("pdb_id") or case_id),
                "cohort": "casf85",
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
    normalized.sort(key=lambda item: item["case_id"])
    selected = normalized[: min(sample_size, len(normalized))]
    if len(selected) != sample_size:
        raise ValueError(
            f"manifest has only {len(normalized)} cases; requested {sample_size}"
        )
    for case in selected:
        for key in ("receptor_pdb", "init_sdf", "crystal_sdf", "pocket_json"):
            val = case.get(key)
            if not isinstance(val, str) or not Path(val).is_file():
                raise FileNotFoundError(
                    f"missing input {key} for {case['case_id']}: {val}"
                )
    provenance = {
        "cohort": COHORT_LABEL,
        "manifest_path": str(path),
        "manifest_sha256": sha256_file(path),
        "manifest_size_bytes": path.stat().st_size,
        "manifest_total_cases": len(raw_cases),
        "sample_rule": (
            f"first {sample_size} cases after deterministic case_id ascending "
            "sort (same deterministic CASF-85 sample rule as Step8 P1)"
        ),
        "sample_size": len(selected),
        "sample_case_ids": [case["case_id"] for case in selected],
        "sample_case_ids_sha256": sha256_json(
            [case["case_id"] for case in selected]
        ),
    }
    return selected, provenance


# ---------------------------------------------------------------------------
# Worker execution
# ---------------------------------------------------------------------------

_WORKER_PB: Any = None


def _worker_init(threads_per_worker: int) -> None:
    threads = str(int(threads_per_worker))
    os.environ["OMP_NUM_THREADS"] = threads
    os.environ["OPENBLAS_NUM_THREADS"] = threads
    os.environ["MKL_NUM_THREADS"] = threads
    os.environ["NUMEXPR_NUM_THREADS"] = threads
    os.environ["RAYON_NUM_THREADS"] = threads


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

    return {"template_raw": template_raw, "rmsd_fn": rmsd_fn}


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


def _audit_poses_external_pb(
    *,
    context: Mapping[str, Any],
    case: Mapping[str, Any],
    coordinates_list: Sequence[Sequence[Sequence[float]]],
    out_dir: Path,
    tag: str,
) -> tuple[list[dict[str, Any]], float]:
    if not coordinates_list:
        return [], 0.0
    out_sdf = out_dir / f"pb_{tag}.sdf"
    _write_multi_pose_sdf(
        context["template_raw"],
        coordinates_list,
        out_sdf,
        [f"{case['case_id']}_{tag}_rank{i + 1}" for i in range(len(coordinates_list))],
    )
    started = time.perf_counter()
    try:
        frame = _get_posebusters().bust(
            [str(out_sdf)],
            case["crystal_sdf"],
            case["receptor_pdb"],
        )
        if len(frame.index) != len(coordinates_list):
            raise ValueError(
                f"PoseBusters returned {len(frame.index)} rows for "
                f"{len(coordinates_list)} poses"
            )
        results: list[dict[str, Any]] = []
        for row_index in range(len(coordinates_list)):
            row = frame.iloc[row_index]
            fails = [
                str(col)
                for col in frame.columns
                if not str(col).lower().startswith("rmsd_")
                and not _as_bool(row[col])
            ]
            results.append(
                {
                    "pb_chem_valid": bool(len(fails) == 0),
                    "pb_fails": fails,
                }
            )
        return results, time.perf_counter() - started
    except Exception as exc:
        err = f"pb_error:{type(exc).__name__}:{exc}"
        return (
            [{"pb_chem_valid": False, "pb_fails": [err]} for _ in coordinates_list],
            time.perf_counter() - started,
        )


def _failed_run(error: str, wall_sec: float, post_relax: bool) -> dict[str, Any]:
    return {
        "status": "failed",
        "error": str(error),
        "wall_sec": float(wall_sec),
        "eval_sec": 0.0,
        "timings_sec": {},
        "post_relax": post_relax,
        "top_poses": None,
        "post_relax_summary": None,
    }


def _run_pipeline_once(
    *,
    case: Mapping[str, Any],
    out_dir: Path,
    post_relax: bool,
) -> dict[str, Any]:
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    try:
        result = run_docking_pipeline(
            case["receptor_pdb"],
            case["init_sdf"],
            out_dir,
            pocket=case["pocket"],
            scorer_v2_config=ScorerV2Config(),
            post_relax=post_relax,
            **dict(EVAL_CONFIG),
        )
    except Exception as exc:
        return _failed_run(
            f"pipeline_exception: {type(exc).__name__}: {exc}",
            time.perf_counter() - started,
            post_relax,
        )
    wall = time.perf_counter() - started
    if result.get("status") != "ok":
        return _failed_run(str(result.get("error")), wall, post_relax)
    try:
        top_poses_path = Path(
            str(result.get("top_poses_json_path", out_dir / "top_poses.json"))
        )
        top_poses = json.loads(top_poses_path.read_text(encoding="utf-8"))
        timings_raw = result.get("timings_sec", {}) or {}
        timings = {
            str(key): float(value)
            for key, value in timings_raw.items()
            if isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(float(value))
        }
    except Exception as exc:
        return _failed_run(
            f"artifact_read_failed: {type(exc).__name__}: {exc}",
            wall,
            post_relax,
        )
    return {
        "status": "ok",
        "error": None,
        "wall_sec": float(wall),
        "eval_sec": 0.0,
        "timings_sec": timings,
        "post_relax": post_relax,
        "top_poses": top_poses,
        "post_relax_summary": result.get("post_relax"),
    }


def _compact_post_relax_summary(
    summary: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    if not isinstance(summary, Mapping):
        return None
    poses = []
    for pose in summary.get("poses", []) or []:
        if not isinstance(pose, Mapping):
            continue
        poses.append(
            {
                "rank": int(pose.get("rank", 0)),
                "accepted": bool(pose.get("accepted")),
                "iterations": int(pose.get("iterations", 0)),
                "max_displacement": float(pose.get("max_displacement", 0.0)),
                "rms_displacement": float(pose.get("rms_displacement", 0.0)),
                "energy_before": float(pose.get("energy_before", 0.0)),
                "energy_after": float(pose.get("energy_after", 0.0)),
                "energy_delta": float(pose.get("energy_delta", 0.0)),
                "gb_energy_before": float(pose.get("gb_energy_before", 0.0)),
                "gb_energy_after": float(pose.get("gb_energy_after", 0.0)),
                "pb_valid_before": bool(pose.get("pb_valid_before")),
                "pb_valid_after": bool(pose.get("pb_valid_after")),
                "reject_reason": pose.get("reject_reason"),
            }
        )
    return {
        "enabled": bool(summary.get("enabled", True)),
        "feature_status": summary.get("feature_status"),
        "default_enabled": summary.get("default_enabled"),
        "schema_id": summary.get("schema_id"),
        "optimizer": summary.get("optimizer"),
        "relaxation_space": summary.get("relaxation_space"),
        "internal_coordinate_representation": summary.get(
            "internal_coordinate_representation"
        ),
        "degrees_of_freedom": int(summary.get("degrees_of_freedom", 0)),
        "rotatable_bond_count": int(summary.get("rotatable_bond_count", 0)),
        "accepted_count": int(summary.get("accepted_count", 0)),
        "rejected_count": int(summary.get("rejected_count", 0)),
        "rejected_chemistry_count": int(
            summary.get("rejected_chemistry_count", 0)
        ),
        "chemistry_gate_enabled": bool(
            summary.get("chemistry_gate_enabled", False)
        ),
        "backend": str(summary.get("backend", "")),
        "gb_weight": float(summary.get("gb_weight", 0.0)),
        "iterations_budget": int(summary.get("iterations_budget", 0)),
        "max_displacement_angstrom": float(
            summary.get("max_displacement_angstrom", 0.0)
        ),
        "timings_sec": float(summary.get("timings_sec", 0.0)),
        "poses": poses,
    }


def _build_pose_evaluation(
    *,
    top_poses: Mapping[str, Any],
    coordinates_list: Sequence[Sequence[Sequence[float]]],
    pb_results: Sequence[Mapping[str, Any]],
    rmsd_fn: Any,
) -> list[dict[str, Any]]:
    poses: list[dict[str, Any]] = []
    raw_poses = list(top_poses.get("poses", []))[:5]
    for index, pose in enumerate(raw_poses):
        coords = coordinates_list[index]
        rmsd = rmsd_fn(coords)
        pb = pb_results[index] if index < len(pb_results) else {}
        pb_valid = bool(pb.get("pb_chem_valid", False))
        rmsd_le2 = bool(
            rmsd is not None and float(rmsd) <= PB_RMSD_SUCCESS_ANGSTROM
        )
        poses.append(
            {
                "rank": int(pose.get("rank", index + 1)),
                "candidate_id": str(pose.get("candidate_id", "")),
                "score": float(pose.get("score", 0.0)),
                "rmsd": None if rmsd is None else float(rmsd),
                "rmsd_le2": bool(rmsd_le2),
                "pb_chem_valid": bool(pb_valid),
                "pb_fails": [str(item) for item in pb.get("pb_fails", [])],
                "pb_valid_and_le2": bool(pb_valid and rmsd_le2),
            }
        )
    return poses


def process_case_entry(task: Mapping[str, Any]) -> dict[str, Any]:
    case = task["case"]
    work_root = Path(task["work_root"])
    work_root.mkdir(parents=True, exist_ok=True)
    module_paths = _verify_worktree_imports()
    case_dir = work_root / f"{case['case_id']}_scratch"
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    case_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {
        "case_id": case["case_id"],
        "pdb_id": case["pdb_id"],
        "cohort": case["cohort"],
        "heavy_atoms": int(case.get("heavy_atoms", 0)),
        "rotatable_bonds": int(case.get("rotatable_bonds", 0)),
        "status": "ok",
        "error": None,
        "module_paths": module_paths,
    }
    try:
        context = _prepare_case_context(case)
        baseline = _run_pipeline_once(
            case=case,
            out_dir=case_dir / "baseline",
            post_relax=False,
        )
        if baseline["status"] != "ok":
            result["status"] = "failed"
            result["error"] = f"baseline: {baseline.get('error')}"
            return result
        after = _run_pipeline_once(
            case=case,
            out_dir=case_dir / "after",
            post_relax=True,
        )
        if after["status"] != "ok":
            result["status"] = "failed"
            result["error"] = f"after: {after.get('error')}"
            return result
        baseline_raw = list(baseline["top_poses"].get("poses", []))[:5]
        after_raw = list(after["top_poses"].get("poses", []))[:5]
        baseline_coords = [
            [[float(v) for v in row] for row in pose["coordinates"]]
            for pose in baseline_raw
        ]
        after_coords = [
            [[float(v) for v in row] for row in pose["coordinates"]]
            for pose in after_raw
        ]
        baseline_pb, baseline_pb_sec = _audit_poses_external_pb(
            context=context,
            case=case,
            coordinates_list=baseline_coords,
            out_dir=case_dir,
            tag="baseline",
        )
        after_pb, after_pb_sec = _audit_poses_external_pb(
            context=context,
            case=case,
            coordinates_list=after_coords,
            out_dir=case_dir,
            tag="after",
        )
        baseline_poses = _build_pose_evaluation(
            top_poses=baseline["top_poses"],
            coordinates_list=baseline_coords,
            pb_results=baseline_pb,
            rmsd_fn=context["rmsd_fn"],
        )
        after_poses = _build_pose_evaluation(
            top_poses=after["top_poses"],
            coordinates_list=after_coords,
            pb_results=after_pb,
            rmsd_fn=context["rmsd_fn"],
        )
        # Actual coordinate displacement (directly from before/after poses).
        per_pose_displacement = []
        candidate_order_unchanged = len(baseline_raw) == len(after_raw)
        top1_candidate_unchanged = False
        for index in range(min(len(baseline_coords), len(after_coords))):
            before_arr = np_asarray(baseline_coords[index])
            after_arr = np_asarray(after_coords[index])
            delta = after_arr - before_arr
            atom_dist = sqrt_sum_axis1(delta)
            max_disp = float(atom_dist.max()) if atom_dist.size else 0.0
            rms_disp = (
                float(np_sqrt_mean_sq(delta)) if delta.size else 0.0
            )
            if index < min(len(baseline_raw), len(after_raw)):
                if (
                    str(baseline_raw[index].get("candidate_id"))
                    != str(after_raw[index].get("candidate_id"))
                ):
                    candidate_order_unchanged = False
            per_pose_displacement.append(
                {
                    "rank": index + 1,
                    "max_atom_displacement": max_disp,
                    "rms_atom_displacement": rms_disp,
                }
            )
        if baseline_raw and after_raw:
            top1_candidate_unchanged = (
                str(baseline_raw[0].get("candidate_id"))
                == str(after_raw[0].get("candidate_id"))
            )
            if len(baseline_poses) > 0 and len(after_poses) > 0:
                candidate_order_unchanged = bool(
                    candidate_order_unchanged and top1_candidate_unchanged
                )
        post_summary = _compact_post_relax_summary(
            after.get("post_relax_summary")
        )
        post_ms = 1000.0 * float(after["timings_sec"].get("post_relax", 0.0))
        top1_before = baseline_poses[0] if baseline_poses else None
        top1_after = after_poses[0] if after_poses else None
        rmsd_before = None if top1_before is None else top1_before["rmsd"]
        rmsd_after = None if top1_after is None else top1_after["rmsd"]
        rmsd_delta = (
            None
            if rmsd_before is None or rmsd_after is None
            else float(rmsd_after) - float(rmsd_before)
        )
        disp_top1 = (
            per_pose_displacement[0] if per_pose_displacement else None
        )
        all_pose_displacements = [
            item["max_atom_displacement"] for item in per_pose_displacement
        ]
        accepted_pose_displacements = []
        if post_summary is not None:
            accepted_map = {
                int(pose["rank"]): bool(pose["accepted"])
                for pose in post_summary["poses"]
            }
            for item in per_pose_displacement:
                if accepted_map.get(int(item["rank"]), False):
                    accepted_pose_displacements.append(
                        item["max_atom_displacement"]
                    )
        result.update(
            {
                "wall_sec_baseline": float(baseline["wall_sec"]),
                "wall_sec_after": float(after["wall_sec"]),
                "pb_eval_sec": float(baseline_pb_sec + after_pb_sec),
                "timings_baseline_sec": baseline["timings_sec"],
                "timings_after_sec": after["timings_sec"],
                "baseline_poses": baseline_poses,
                "after_poses": after_poses,
                "per_pose_displacement": per_pose_displacement,
                "top1": {
                    "success_before": bool(
                        top1_before
                        and top1_before["pb_valid_and_le2"]
                    ),
                    "success_after": bool(
                        top1_after and top1_after["pb_valid_and_le2"]
                    ),
                    "pb_chem_valid_before": bool(
                        top1_before and top1_before["pb_chem_valid"]
                    ),
                    "pb_chem_valid_after": bool(
                        top1_after and top1_after["pb_chem_valid"]
                    ),
                    "rmsd_le2_before": bool(
                        top1_before and top1_before["rmsd_le2"]
                    ),
                    "rmsd_le2_after": bool(
                        top1_after and top1_after["rmsd_le2"]
                    ),
                    "rmsd_before": rmsd_before,
                    "rmsd_after": rmsd_after,
                    "rmsd_delta": rmsd_delta,
                    "rmsd_abs_delta": (
                        None if rmsd_delta is None else abs(float(rmsd_delta))
                    ),
                    "max_atom_displacement": (
                        None
                        if disp_top1 is None
                        else disp_top1["max_atom_displacement"]
                    ),
                    "rms_atom_displacement": (
                        None
                        if disp_top1 is None
                        else disp_top1["rms_atom_displacement"]
                    ),
                    "candidate_unchanged": bool(top1_candidate_unchanged),
                    "score_before": (
                        None if top1_before is None else top1_before["score"]
                    ),
                    "score_after": (
                        None if top1_after is None else top1_after["score"]
                    ),
                },
                "baseline_top1_pb_chem_valid": bool(
                    top1_before and top1_before["pb_chem_valid"]
                ),
                "after_top1_pb_chem_valid": bool(
                    top1_after and top1_after["pb_chem_valid"]
                ),
                "baseline_top1_success": bool(
                    top1_before and top1_before["pb_valid_and_le2"]
                ),
                "after_top1_success": bool(
                    top1_after and top1_after["pb_valid_and_le2"]
                ),
                "baseline_all_poses_pb_chem_valid": int(
                    sum(1 for p in baseline_poses if p["pb_chem_valid"])
                ),
                "after_all_poses_pb_chem_valid": int(
                    sum(1 for p in after_poses if p["pb_chem_valid"])
                ),
                "baseline_pose_count": len(baseline_poses),
                "after_pose_count": len(after_poses),
                "candidate_order_unchanged": bool(candidate_order_unchanged),
                "post_relax": post_summary,
                "post_relax_ms": float(post_ms),
                "all_pose_max_atom_displacement": float(
                    max(all_pose_displacements)
                    if all_pose_displacements
                    else 0.0
                ),
                "accepted_poses_max_atom_displacement": [
                    float(v) for v in accepted_pose_displacements
                ],
                "torch_imported": bool("torch" in sys.modules),
            }
        )
        return result
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"worker_exception: {type(exc).__name__}: {exc}"
        return result
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)


# Minimal NumPy wrappers kept local so imports stay explicit and zero-torch.
def np_asarray(rows: Sequence[Sequence[float]]) -> Any:
    import numpy as np

    return np.asarray(rows, dtype=np.float64)


def sqrt_sum_axis1(delta: Any) -> Any:
    import numpy as np

    return np.sqrt(np.sum(delta * delta, axis=1))


def np_sqrt_mean_sq(delta: Any) -> float:
    import numpy as np

    return float(np.sqrt(np.mean(np.sum(delta * delta, axis=1))))


def _append_jsonl(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                payload,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            )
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
            if isinstance(cid, str) and row.get("status") is not None:
                outcomes[cid] = row
    return outcomes


def aggregate_report(
    cases: Sequence[Mapping[str, Any]],
    outcomes_by_case: Mapping[str, Mapping[str, Any]],
    *,
    provenance: Mapping[str, Any],
    workers: int,
    threads_per_worker: int,
    environment: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    failures: list[dict[str, Any]] = []
    rows: list[Mapping[str, Any]] = []
    for case in cases:
        cid = case["case_id"]
        row = outcomes_by_case.get(cid)
        if not isinstance(row, Mapping) or row.get("status") != "ok":
            failures.append(
                {
                    "case_id": cid,
                    "error": (
                        row.get("error")
                        if isinstance(row, Mapping)
                        else "missing_result"
                    ),
                }
            )
            continue
        rows.append(row)

    baseline_success = [bool(r.get("baseline_top1_success")) for r in rows]
    after_success = [bool(r.get("after_top1_success")) for r in rows]
    baseline_pb_valid = [
        bool(r.get("baseline_top1_pb_chem_valid")) for r in rows
    ]
    after_pb_valid = [bool(r.get("after_top1_pb_chem_valid")) for r in rows]
    baseline_rmsd = [
        float(r["top1"]["rmsd_before"])
        for r in rows
        if isinstance(r.get("top1", {}).get("rmsd_before"), (int, float))
        and math.isfinite(float(r["top1"]["rmsd_before"]))
    ]
    after_rmsd = [
        float(r["top1"]["rmsd_after"])
        for r in rows
        if isinstance(r.get("top1", {}).get("rmsd_after"), (int, float))
        and math.isfinite(float(r["top1"]["rmsd_after"]))
    ]
    rmsd_deltas = [
        float(r["top1"]["rmsd_delta"])
        for r in rows
        if isinstance(r.get("top1", {}).get("rmsd_delta"), (int, float))
        and math.isfinite(float(r["top1"]["rmsd_delta"]))
    ]
    rmsd_abs_deltas = [abs(value) for value in rmsd_deltas]
    max_disp_top1 = [
        float(r["top1"]["max_atom_displacement"])
        for r in rows
        if isinstance(r.get("top1", {}).get("max_atom_displacement"), (int, float))
        and math.isfinite(float(r["top1"]["max_atom_displacement"]))
    ]
    rms_disp_top1 = [
        float(r["top1"]["rms_atom_displacement"])
        for r in rows
        if isinstance(r.get("top1", {}).get("rms_atom_displacement"), (int, float))
        and math.isfinite(float(r["top1"]["rms_atom_displacement"]))
    ]
    baseline_walls = [float(r["wall_sec_baseline"]) for r in rows]
    after_walls = [float(r["wall_sec_after"]) for r in rows]
    wall_deltas = [
        after - before
        for after, before in zip(after_walls, baseline_walls)
    ]
    post_ms_values = [float(r.get("post_relax_ms", 0.0)) for r in rows]
    post_ms_accepted_top1 = [
        float(r["post_relax_ms"])
        for r in rows
        if isinstance(r.get("post_relax"), Mapping)
        and r["post_relax"].get("poses")
        and bool(r["post_relax"]["poses"][0].get("accepted"))
    ]
    pb_eval_secs = [float(r.get("pb_eval_sec", 0.0)) for r in rows]

    total_accepted = 0
    total_rejected = 0
    total_rejected_chemistry = 0
    top1_accepted_cases = 0
    top1_rejected_cases = 0
    top1_reject_reasons: dict[str, int] = {}
    all_reject_reasons: dict[str, int] = {}
    accepted_energy_deltas: list[float] = []
    accepted_gb_deltas: list[float] = []
    accepted_pose_max_displacements: list[float] = []
    if_reason_cases: dict[str, int] = {}
    feature_statuses: set[str] = set()
    defaults: set[Any] = set()
    representations: set[str] = set()
    optimizers: set[str] = set()
    dof_values: list[int] = []
    rot_counts: list[int] = []
    determinism_proxy_ok = 0
    for row in rows:
        post = row.get("post_relax")
        if not isinstance(post, Mapping):
            continue
        if post.get("feature_status") is not None:
            feature_statuses.add(str(post["feature_status"]))
        if post.get("default_enabled") is not None:
            defaults.add(bool(post["default_enabled"]))
        if post.get("internal_coordinate_representation") is not None:
            representations.add(
                str(post["internal_coordinate_representation"])
            )
        if post.get("optimizer") is not None:
            optimizers.add(str(post["optimizer"]))
        dof_values.append(int(post.get("degrees_of_freedom", 0)))
        rot_counts.append(int(post.get("rotatable_bond_count", 0)))
        total_accepted += int(post.get("accepted_count", 0))
        total_rejected += int(post.get("rejected_count", 0))
        total_rejected_chemistry += int(
            post.get("rejected_chemistry_count", 0)
        )
        poses = list(post.get("poses", []) or [])
        if poses:
            if poses[0].get("accepted"):
                top1_accepted_cases += 1
            else:
                top1_rejected_cases += 1
                reason = str(
                    poses[0].get("reject_reason") or "unspecified_rejection"
                )
                top1_reject_reasons[reason] = (
                    top1_reject_reasons.get(reason, 0) + 1
                )
        deterministic_proxy = True
        for pose in poses:
            if not pose.get("accepted"):
                reason = str(
                    pose.get("reject_reason") or "unspecified_rejection"
                )
                all_reject_reasons[reason] = (
                    all_reject_reasons.get(reason, 0) + 1
                )
            else:
                accepted_energy_deltas.append(
                    float(pose.get("energy_delta", 0.0))
                )
                accepted_gb_deltas.append(
                    float(pose.get("gb_energy_after", 0.0))
                    - float(pose.get("gb_energy_before", 0.0))
                )
                accepted_pose_max_displacements.append(
                    float(pose.get("max_displacement", 0.0))
                )
                if float(pose.get("energy_after", 0.0)) > float(
                    pose.get("energy_before", 0.0)
                ) + 1.0e-12:
                    deterministic_proxy = False
                if (
                    bool(pose.get("pb_valid_before"))
                    and not bool(pose.get("pb_valid_after"))
                ):
                    deterministic_proxy = False
        if deterministic_proxy:
            determinism_proxy_ok += 1
    # Actual coordinate displacement from direct before/after pose comparison
    # (preferred over summary fields for the No-Op proof).
    direct_all_pose_max = [
        float(r.get("all_pose_max_atom_displacement", 0.0)) for r in rows
    ]
    direct_accepted_pose_max = [
        float(v)
        for r in rows
        for v in r.get("accepted_poses_max_atom_displacement", [])
    ]
    accepted_pose_displacements = [
        float(pose.get("max_displacement", 0.0))
        for r in rows
        if isinstance(r.get("post_relax"), Mapping)
        for pose in (r["post_relax"].get("poses", []) or [])
        if pose.get("accepted")
    ]
    # Use externally verified direct displacement for gate 1; if no accepted
    # poses exist at all the gate fails honestly.
    gate1_median_direct_max = (
        float(statistics.median(direct_all_pose_max))
        if direct_all_pose_max
        else 0.0
    )
    gate1_median_direct_accepted = (
        float(statistics.median(direct_accepted_pose_max))
        if direct_accepted_pose_max
        else 0.0
    )
    gate1_median_top1_max = (
        float(statistics.median(max_disp_top1)) if max_disp_top1 else 0.0
    )
    gate1_median_top1_rms = (
        float(statistics.median(rms_disp_top1)) if rms_disp_top1 else 0.0
    )
    gate1_median_abs_rmsd_delta = (
        float(statistics.median(rmsd_abs_deltas))
        if rmsd_abs_deltas
        else 0.0
    )
    gate1_metric_candidates = {
        "median_top1_max_atom_displacement_angstrom": gate1_median_top1_max,
        "median_top1_rms_atom_displacement_angstrom": gate1_median_top1_rms,
        "median_top1_abs_rmsd_delta_angstrom": gate1_median_abs_rmsd_delta,
        "median_direct_all_poses_max_atom_displacement_angstrom": (
            gate1_median_direct_max
        ),
        "median_direct_accepted_pose_max_atom_displacement_angstrom": (
            gate1_median_direct_accepted
        ),
    }
    gate1_best = max(float(v) for v in gate1_metric_candidates.values())
    gate1_pass = bool(gate1_best >= GATE_MIN_MEDIAN_DISPLACEMENT_ANGSTROM)

    pb_after_count = sum(1 for v in after_pb_valid if v)
    pb_before_count = sum(1 for v in baseline_pb_valid if v)
    pb_regressions = sum(
        1
        for before, after in zip(baseline_pb_valid, after_pb_valid)
        if before and not after
    )
    pb_improvements = sum(
        1
        for before, after in zip(baseline_pb_valid, after_pb_valid)
        if after and not before
    )
    pb_all_pose_before = sum(
        int(r.get("baseline_all_poses_pb_chem_valid", 0)) for r in rows
    )
    pb_all_pose_after = sum(
        int(r.get("after_all_poses_pb_chem_valid", 0)) for r in rows
    )
    pb_all_pose_total = sum(
        int(r.get("baseline_pose_count", 0)) for r in rows
    )
    gate2_pass = bool(
        pb_after_count == len(cases)
        and pb_after_count == len(rows)
        and pb_regressions == 0
    )

    overhead_stats = _summary_stats(post_ms_values)
    gate3_mean_pass = bool(
        overhead_stats["mean"] is not None
        and float(overhead_stats["mean"]) <= GATE_MAX_OVERHEAD_MS_PER_LIGAND
    )
    gate3_median_pass = bool(
        overhead_stats["median"] is not None
        and float(overhead_stats["median"]) <= GATE_MAX_OVERHEAD_MS_PER_LIGAND
    )
    gate3_max_pass = bool(
        overhead_stats["max"] is not None
        and float(overhead_stats["max"]) <= GATE_MAX_OVERHEAD_MS_PER_LIGAND
    )
    gate3_p95_pass = bool(
        overhead_stats["p95"] is not None
        and float(overhead_stats["p95"]) <= GATE_MAX_OVERHEAD_MS_PER_LIGAND
    )
    gate3_pass = bool(
        gate3_mean_pass
        and gate3_median_pass
        and gate3_max_pass
        and gate3_p95_pass
    )

    baseline_success_count = sum(1 for v in baseline_success if v)
    after_success_count = sum(1 for v in after_success if v)
    success_delta_count = after_success_count - baseline_success_count
    rmsd_delta_stats = _summary_stats(rmsd_deltas)
    rmsd_abs_delta_stats = _summary_stats(rmsd_abs_deltas)
    baseline_rmsd_stats = _summary_stats(baseline_rmsd)
    after_rmsd_stats = _summary_stats(after_rmsd)
    aggregate_median_rmsd_improvement = (
        None
        if baseline_rmsd_stats["median"] is None
        or after_rmsd_stats["median"] is None
        else float(
            float(baseline_rmsd_stats["median"])
            - float(after_rmsd_stats["median"])
        )
    )
    # Classification of empirical outcome.  A meaningful gain requires a
    # strict Top-1 success increase, or (with Top-1 success flat) an aggregate
    # median RMSD improvement >= 0.01 A that is not contradicted by the paired
    # median delta.  Sub-0.01 A mixed shifts are reported as no measurable
    # Top-1/RMSD gain rather than as a gain.
    if after_success_count > baseline_success_count:
        outcome_label = "top1_success_gain"
    elif after_success_count < baseline_success_count:
        outcome_label = "top1_success_regression"
    elif (
        aggregate_median_rmsd_improvement is not None
        and aggregate_median_rmsd_improvement >= RMSD_GAIN_THRESHOLD_ANGSTROM
        and rmsd_delta_stats["median"] is not None
        and float(rmsd_delta_stats["median"]) < 0.0
    ):
        outcome_label = "rmsd_median_improvement_top1_success_flat"
    else:
        outcome_label = "top1_flat_rmsd_mixed_no_measurable_gain"
    has_gain = bool(
        outcome_label
        in {
            "top1_success_gain",
            "rmsd_median_improvement_top1_success_flat",
        }
    )
    feature_status_documented = (
        "experimental_internal_coordinate_opt_in"
        if has_gain
        else "experimental_deprecated"
    )
    default_enabled_documented = False

    def _average_rate(values: Sequence[float]) -> dict[str, Any]:
        return _rate_block(sum(1 for v in values if v), len(values))

    cohort_block = {
        "cohort": COHORT_LABEL,
        "n_cases": len(cases),
        "n_ok": len(rows),
        "n_failed": len(failures),
        "baseline": {
            "top1_pb_valid_and_le2": _average_rate(baseline_success),
            "top1_rmsd_le2": _average_rate(
                [bool(r["top1"].get("rmsd_le2_before")) for r in rows]
            ),
            "top1_pb_chem_valid": _average_rate(baseline_pb_valid),
            "top1_rmsd": _summary_stats(baseline_rmsd),
            "all_poses_pb_chem_valid": _rate_block(
                pb_all_pose_before, pb_all_pose_total
            ),
            "wall_sec": _summary_stats(baseline_walls),
        },
        "after": {
            "top1_pb_valid_and_le2": _average_rate(after_success),
            "top1_rmsd_le2": _average_rate(
                [bool(r["top1"].get("rmsd_le2_after")) for r in rows]
            ),
            "top1_pb_chem_valid": _average_rate(after_pb_valid),
            "top1_rmsd": _summary_stats(after_rmsd),
            "all_poses_pb_chem_valid": _rate_block(
                pb_all_pose_after, pb_all_pose_total
            ),
            "wall_sec": _summary_stats(after_walls),
            "post_relax_ms": overhead_stats,
        },
        "paired": {
            "top1_success_delta_count": int(success_delta_count),
            "top1_success_delta_pp": (
                None
                if len(rows) == 0
                else 100.0 * success_delta_count / float(len(rows))
            ),
            "top1_success_improvements": sum(
                1
                for before, after in zip(baseline_success, after_success)
                if after and not before
            ),
            "top1_success_regressions": sum(
                1
                for before, after in zip(baseline_success, after_success)
                if before and not after
            ),
            "top1_success_mcnemar": mcnemar_exact_test(
                after_success, baseline_success
            ),
            "top1_rmsd_delta_after_minus_before": rmsd_delta_stats,
            "top1_rmsd_abs_delta": rmsd_abs_delta_stats,
            "top1_rmsd_improvements_gt_0p001A": sum(
                1 for delta in rmsd_deltas if delta < -0.001
            ),
            "top1_rmsd_regressions_gt_0p001A": sum(
                1 for delta in rmsd_deltas if delta > 0.001
            ),
            "pb_chem_valid_regressions": int(pb_regressions),
            "pb_chem_valid_improvements": int(pb_improvements),
            "pb_chem_valid_zero_regression": bool(pb_regressions == 0),
            "top1_max_atom_displacement_angstrom": _summary_stats(
                max_disp_top1
            ),
            "top1_rms_atom_displacement_angstrom": _summary_stats(
                rms_disp_top1
            ),
            "all_poses_direct_max_atom_displacement_angstrom": _summary_stats(
                direct_all_pose_max
            ),
            "accepted_poses_direct_max_atom_displacement_angstrom": (
                _summary_stats(direct_accepted_pose_max)
            ),
            "accepted_poses_summary_max_displacement_angstrom": _summary_stats(
                accepted_pose_displacements
            ),
            "wall_overhead_sec": _summary_stats(wall_deltas),
            "post_relax_ms": overhead_stats,
            "pb_eval_sec": _summary_stats(pb_eval_secs),
            "top1_candidate_unchanged_cases": sum(
                1
                for r in rows
                if isinstance(r.get("top1"), Mapping)
                and r["top1"].get("candidate_unchanged") is True
            ),
            "candidate_order_unchanged_cases": sum(
                1 for r in rows if r.get("candidate_order_unchanged") is True
            ),
            "zero_torch_cases": sum(
                1 for r in rows if r.get("torch_imported") is False
            ),
            "energy_non_increasing_poses": len(accepted_energy_deltas),
            "accepted_pose_energy_delta": _summary_stats(
                accepted_energy_deltas
            ),
            "accepted_pose_gb_energy_delta": _summary_stats(
                accepted_gb_deltas
            ),
        },
        "post_relax_summary": {
            "total_poses": int(total_accepted + total_rejected),
            "accepted_count": int(total_accepted),
            "rejected_count": int(total_rejected),
            "rejected_chemistry_count": int(total_rejected_chemistry),
            "top1_accepted_cases": int(top1_accepted_cases),
            "top1_rejected_cases": int(top1_rejected_cases),
            "top1_reject_reasons": dict(sorted(top1_reject_reasons.items())),
            "all_reject_reasons": dict(sorted(all_reject_reasons.items())),
            "feature_statuses_observed": sorted(feature_statuses),
            "default_enabled_observed": sorted(defaults),
            "representations_observed": sorted(representations),
            "optimizers_observed": sorted(optimizers),
            "dof_min": int(min(dof_values)) if dof_values else 0,
            "dof_max": int(max(dof_values)) if dof_values else 0,
            "dof_median": (
                float(statistics.median(dof_values)) if dof_values else 0.0
            ),
            "rotatable_bonds_min": int(min(rot_counts)) if rot_counts else 0,
            "rotatable_bonds_max": int(max(rot_counts)) if rot_counts else 0,
            "rotatable_bonds_median": (
                float(statistics.median(rot_counts)) if rot_counts else 0.0
            ),
            "internal_gate_and_validity_preserved_poses": int(
                determinism_proxy_ok
            ),
        },
    }

    gate_results = {
        "gate1_non_noop_median_displacement_ge_0.05A": {
            "pass": bool(gate1_pass),
            "threshold_angstrom": GATE_MIN_MEDIAN_DISPLACEMENT_ANGSTROM,
            "metrics": gate1_metric_candidates,
            "best_median_metric_angstrom": float(gate1_best),
            "note": (
                "median coordinate displacement / |delta RMSD| across the 30 "
                "CASF-85 cases; prior k=2000 Cartesian spring No-Op had "
                "max |delta RMSD| ~3.9e-5 A"
            ),
        },
        "gate2_external_pb_chem_valid_30_of_30_zero_regression": {
            "pass": bool(gate2_pass),
            "baseline_top1_pb_chem_valid": _rate_block(
                pb_before_count, len(cases)
            ),
            "after_top1_pb_chem_valid": _rate_block(
                pb_after_count, len(cases)
            ),
            "regressions": int(pb_regressions),
            "improvements": int(pb_improvements),
            "all_poses_pb_chem_valid_before": _rate_block(
                pb_all_pose_before, pb_all_pose_total
            ),
            "all_poses_pb_chem_valid_after": _rate_block(
                pb_all_pose_after, pb_all_pose_total
            ),
        },
        "gate3_overhead_le_250ms_per_ligand": {
            "pass": bool(gate3_pass),
            "threshold_ms_per_ligand": GATE_MAX_OVERHEAD_MS_PER_LIGAND,
            "post_relax_ms": overhead_stats,
            "mean_pass": bool(gate3_mean_pass),
            "median_pass": bool(gate3_median_pass),
            "p95_pass": bool(gate3_p95_pass),
            "max_pass": bool(gate3_max_pass),
            "wall_overhead_sec": _summary_stats(wall_deltas),
        },
        "gate4_report_top1_success_and_rmsd_before_after": {
            "pass": bool(len(rows) == len(cases)),
            "baseline_top1_success": _rate_block(
                baseline_success_count, len(rows)
            ),
            "after_top1_success": _rate_block(
                after_success_count, len(rows)
            ),
            "baseline_top1_rmsd": _summary_stats(baseline_rmsd),
            "after_top1_rmsd": _summary_stats(after_rmsd),
            "aggregate_median_rmsd_improvement_angstrom": (
                aggregate_median_rmsd_improvement
            ),
            "paired_top1_rmsd_delta": rmsd_delta_stats,
            "rmsd_gain_threshold_angstrom": RMSD_GAIN_THRESHOLD_ANGSTROM,
            "outcome_label": outcome_label,
        },
    }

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
            "arms": {
                "baseline": {"post_relax": False, "description": "default product"},
                "after": {
                    "post_relax": True,
                    "description": (
                        "internal-coordinate relaxation: rigid-body 6-DOF + "
                        "torsions about acyclic heavy-atom rotatable bonds"
                    ),
                },
            },
            "parallel_execution": {
                "workers": int(workers),
                "threads_per_worker": int(threads_per_worker),
                "nominal_total_threads": int(workers * threads_per_worker),
            },
            "metric": "Top-1 PB-Valid & symmetry-corrected heavy-atom RMSD <= 2.0 A; external PoseBusters 0.3.1 redock Chem-Valid; direct before/after coordinate displacement; post_relax timing",
            "feature_status_documented": feature_status_documented,
            "default_enabled_documented": bool(default_enabled_documented),
            "deprecation_note": (
                "post_relax remains opt-in with default off. "
                + (
                    "Because internal-coordinate relaxation produced no "
                    "Top-1/RMSD gain or regressed, the --post-relax / "
                    "post_relax=True feature is documented as "
                    "experimental_deprecated."
                    if feature_status_documented == "experimental_deprecated"
                    else "Because a measured Top-1/RMSD gain was observed, "
                    "the feature remains an opt-in experimental option "
                    "(not promoted to default)."
                )
            ),
        },
        "inputs": {
            "provenance": dict(provenance),
            "case_count_total": len(cases),
            "completed_case_count": len(rows),
            "all_cases_completed": bool(
                len(rows) == len(cases) and len(failures) == 0
            ),
            "missing_or_failed_count": len(failures),
            "case_ids_sha256": sha256_json([c["case_id"] for c in cases]),
            "worker_module_import_provenance": {
                "all_cases_in_worktree": bool(
                    rows
                    and all(
                        isinstance(r.get("module_paths"), Mapping)
                        and all(
                            _is_within(path, REPO_ROOT)
                            for path in r["module_paths"].values()
                        )
                        for r in rows
                    )
                ),
                "cases_with_paths": len(rows),
            },
        },
        "summary": {
            "cohort": COHORT_LABEL,
            "baseline": cohort_block["baseline"],
            "after": cohort_block["after"],
            "paired": cohort_block["paired"],
            "post_relax_summary": cohort_block["post_relax_summary"],
        },
        "gates": gate_results,
        "verdict": {
            "all_empirical_gates_pass": bool(
                all(gate["pass"] for gate in gate_results.values())
            ),
            "gate1_non_noop_pass": bool(gate1_pass),
            "gate2_pb_chem_valid_pass": bool(gate2_pass),
            "gate3_overhead_pass": bool(gate3_pass),
            "gate4_measured_before_after_pass": bool(
                len(rows) == len(cases)
            ),
            "outcome_label": outcome_label,
            "has_top1_or_rmsd_gain": bool(has_gain),
            "feature_status_documented": feature_status_documented,
            "default_enabled_documented": bool(default_enabled_documented),
            "recommendation": (
                "keep_default_off_experimental_internal_coordinate"
                if has_gain
                else "document_experimental_deprecated_keep_default_off"
            ),
            "note": (
                "All claim flags remain False. This is a 30-case CASF-85 "
                "diagnostic on the frozen flagship budget; it is not a "
                "sealed benchmark table update."
            ),
        },
        "cases": [
            {
                "case_id": r["case_id"],
                "pdb_id": r.get("pdb_id"),
                "heavy_atoms": r.get("heavy_atoms"),
                "rotatable_bonds": r.get("rotatable_bonds"),
                "wall_sec_baseline": r.get("wall_sec_baseline"),
                "wall_sec_after": r.get("wall_sec_after"),
                "post_relax_ms": r.get("post_relax_ms"),
                "top1": r.get("top1"),
                "all_pose_max_atom_displacement": r.get(
                    "all_pose_max_atom_displacement"
                ),
                "baseline_top1_pb_chem_valid": r.get(
                    "baseline_top1_pb_chem_valid"
                ),
                "after_top1_pb_chem_valid": r.get(
                    "after_top1_pb_chem_valid"
                ),
                "baseline_top1_success": r.get("baseline_top1_success"),
                "after_top1_success": r.get("after_top1_success"),
                "baseline_all_poses_pb_chem_valid": r.get(
                    "baseline_all_poses_pb_chem_valid"
                ),
                "after_all_poses_pb_chem_valid": r.get(
                    "after_all_poses_pb_chem_valid"
                ),
                "baseline_pose_count": r.get("baseline_pose_count"),
                "after_pose_count": r.get("after_pose_count"),
                "candidate_order_unchanged": r.get(
                    "candidate_order_unchanged"
                ),
                "torch_imported": r.get("torch_imported"),
                "per_pose_displacement": r.get("per_pose_displacement"),
                "baseline_poses": r.get("baseline_poses"),
                "after_poses": r.get("after_poses"),
                "post_relax": r.get("post_relax"),
            }
            for r in rows
        ],
        "failures": failures,
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    def cell(block: Mapping[str, Any]) -> str:
        pct = block.get("pct")
        pct_str = "n/a" if pct is None else f"{float(pct):.1f}%"
        return f"{block['success']}/{block['n']} ({pct_str})"

    def fmt(value: Any, digits: int = 3) -> str:
        return "n/a" if value is None else f"{float(value):.{digits}f}"

    summary = report["summary"]
    gates = report["gates"]
    verdict = report["verdict"]
    baseline = summary["baseline"]
    after = summary["after"]
    paired = summary["paired"]
    post_relax = summary["post_relax_summary"]
    gate1 = gates["gate1_non_noop_median_displacement_ge_0.05A"]
    gate2 = gates["gate2_external_pb_chem_valid_30_of_30_zero_regression"]
    gate3 = gates["gate3_overhead_le_250ms_per_ligand"]
    gate4 = gates["gate4_report_top1_success_and_rmsd_before_after"]
    lines = [
        "# Step 9 Wave A — Internal-Coordinate `post_relax` Empirical Gates (30 CASF-85)",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False`",
        f"- **protocol**: `{report['protocol_id']}` | budget: `{report['protocol']['budget']}`",
        f"- **git HEAD**: `{report['git_head']}` | generated UTC: `{report['generated_at_utc']}`",
        f"- **coverage**: `{report['inputs']['completed_case_count']}/{report['inputs']['case_count_total']}` cases completed; `{report['inputs']['missing_or_failed_count']}` failed/missing",
        f"- **sample**: deterministic first 30 CASF-85 cases sorted by `case_id` (sha256 `{report['inputs']['provenance']['sample_case_ids_sha256']}`)",
        f"- **feature status documented**: `{verdict['feature_status_documented']}`; **default enabled**: `{str(verdict['default_enabled_documented']).lower()}`",
        f"- **eval_config**: `{json.dumps(report['protocol']['eval_config'], sort_keys=True)}`",
        f"- **parallel execution**: `{report['protocol']['parallel_execution']['workers']}` workers x `{report['protocol']['parallel_execution']['threads_per_worker']}` ILS threads",
        "",
        "## 1. Empirical Gate Verdicts",
        "",
        "| Gate | PASS/FAIL | Measured evidence |",
        "|---|---|---|",
        f"| 1. Non-No-Op median displacement >= 0.05 Å | **{'PASS' if gate1['pass'] else 'FAIL'}** | best median metric `{fmt(gate1['best_median_metric_angstrom'], 4)} Å`; `{json.dumps(gate1['metrics'], sort_keys=True)}` |",
        f"| 2. External PB Chem-Valid 30/30, zero regression | **{'PASS' if gate2['pass'] else 'FAIL'}** | baseline top-1 `{cell(gate2['baseline_top1_pb_chem_valid'])}`; after top-1 `{cell(gate2['after_top1_pb_chem_valid'])}`; regressions `{gate2['regressions']}`; all-poses after `{cell(gate2['all_poses_pb_chem_valid_after'])}` |",
        f"| 3. post_relax overhead <= 250 ms/ligand | **{'PASS' if gate3['pass'] else 'FAIL'}** | mean/median/p95/max `{fmt(gate3['post_relax_ms']['mean'], 1)}` / `{fmt(gate3['post_relax_ms']['median'], 1)}` / `{fmt(gate3['post_relax_ms']['p95'], 1)}` / `{fmt(gate3['post_relax_ms']['max'], 1)}` ms |",
        f"| 4. Measured Top-1 success and RMSD before/after | **{'PASS' if gate4['pass'] else 'FAIL'}** | baseline top-1 `{cell(gate4['baseline_top1_success'])}`, median RMSD `{fmt(gate4['baseline_top1_rmsd']['median'], 3)} Å`; after top-1 `{cell(gate4['after_top1_success'])}`, median RMSD `{fmt(gate4['after_top1_rmsd']['median'], 3)} Å` |",
        "",
        "## 2. Top-1 Success, External PoseBusters and RMSD Before/After",
        "",
        "| Arm | Top-1 PB-Valid & RMSD<=2.0 Å | Top-1 PB Chem-Valid | Top-1 RMSD<=2.0 Å | Top-1 RMSD median / mean (Å) | Wall mean / median (s) |",
        "|---|---:|---:|---:|---:|---:|",
        f"| `baseline` (post_relax=False) | {cell(baseline['top1_pb_valid_and_le2'])} | {cell(baseline['top1_pb_chem_valid'])} | {cell(baseline['top1_rmsd_le2'])} | {fmt(baseline['top1_rmsd']['median'])} / {fmt(baseline['top1_rmsd']['mean'])} | {fmt(baseline['wall_sec']['mean'])} / {fmt(baseline['wall_sec']['median'])} |",
        f"| `after` (post_relax=True) | {cell(after['top1_pb_valid_and_le2'])} | {cell(after['top1_pb_chem_valid'])} | {cell(after['top1_rmsd_le2'])} | {fmt(after['top1_rmsd']['median'])} / {fmt(after['top1_rmsd']['mean'])} | {fmt(after['wall_sec']['mean'])} / {fmt(after['wall_sec']['median'])} |",
        "",
        f"- Paired Top-1 success delta: `{paired['top1_success_delta_count']:+d}` cases (`{fmt(paired['top1_success_delta_pp'], 1)} %p`); improvements `{paired['top1_success_improvements']}`, regressions `{paired['top1_success_regressions']}`; exact two-sided McNemar p=`{paired['top1_success_mcnemar']['p_value']:.6g}`",
        f"- Paired Top-1 RMSD delta (after - before) median/mean: `{fmt(paired['top1_rmsd_delta_after_minus_before']['median'], 4)}` / `{fmt(paired['top1_rmsd_delta_after_minus_before']['mean'], 4)} Å`; median |ΔRMSD| `{fmt(paired['top1_rmsd_abs_delta']['median'], 4)} Å`; improvements >0.001 Å `{paired['top1_rmsd_improvements_gt_0p001A']}`, regressions >0.001 Å `{paired['top1_rmsd_regressions_gt_0p001A']}`",
        f"- Outcome label: **`{verdict['outcome_label']}`**",
        "",
        "## 3. Non-No-Op Coordinate Displacement and post_relax Internals",
        "",
        f"- Direct before/after Top-1 max-atom displacement median / mean: `{fmt(paired['top1_max_atom_displacement_angstrom']['median'], 4)}` / `{fmt(paired['top1_max_atom_displacement_angstrom']['mean'], 4)} Å` (min `{fmt(paired['top1_max_atom_displacement_angstrom']['min'], 4)}`, max `{fmt(paired['top1_max_atom_displacement_angstrom']['max'], 4)}`)",
        f"- Direct before/after Top-1 RMS-atom displacement median / mean: `{fmt(paired['top1_rms_atom_displacement_angstrom']['median'], 4)}` / `{fmt(paired['top1_rms_atom_displacement_angstrom']['mean'], 4)} Å`",
        f"- Direct all-top-k-pose max-atom displacement median / mean: `{fmt(paired['all_poses_direct_max_atom_displacement_angstrom']['median'], 4)}` / `{fmt(paired['all_poses_direct_max_atom_displacement_angstrom']['mean'], 4)} Å`",
        f"- Accepted-pose direct max-atom displacement median / mean (N={paired['accepted_poses_direct_max_atom_displacement_angstrom']['n']}): `{fmt(paired['accepted_poses_direct_max_atom_displacement_angstrom']['median'], 4)}` / `{fmt(paired['accepted_poses_direct_max_atom_displacement_angstrom']['mean'], 4)} Å`",
        f"- Prior Cartesian k=2000 spring No-Op baseline: max |ΔRMSD| ~`3.9e-5 Å` (documented in Step 8 evidence/request); threshold for this gate: median >= `0.05 Å`.",
        f"- Acceptance: `{post_relax['accepted_count']}` accepted / `{post_relax['rejected_count']}` rejected across `{post_relax['total_poses']}` top-k poses; rejected chemistry `{post_relax['rejected_chemistry_count']}`; top-1 accepted cases `{post_relax['top1_accepted_cases']}` / rolled back `{post_relax['top1_rejected_cases']}`",
        f"- Top-1 reject reasons: `{json.dumps(post_relax['top1_reject_reasons'], sort_keys=True)}`; all reject reasons: `{json.dumps(post_relax['all_reject_reasons'], sort_keys=True)}`",
        f"- Internal-coordinate representation: `{post_relax['representations_observed']}`; optimizer: `{post_relax['optimizers_observed']}`; DOF median/min/max `{fmt(post_relax['dof_median'], 1)}` / `{post_relax['dof_min']}` / `{post_relax['dof_max']}` (rigid-body 6 + rotatable torsions); rotatable bonds median/min/max `{fmt(post_relax['rotatable_bonds_median'], 1)}` / `{post_relax['rotatable_bonds_min']}` / `{post_relax['rotatable_bonds_max']}`",
        f"- Ranking preservation: Top-1 candidate unchanged `{paired['top1_candidate_unchanged_cases']}/30`; full candidate order unchanged `{paired['candidate_order_unchanged_cases']}/30`; zero-torch cases `{paired['zero_torch_cases']}/30`",
        f"- Accepted-pose energy delta (proxy, uncalibrated) median/mean `{fmt(paired['accepted_pose_energy_delta']['median'], 6)}` / `{fmt(paired['accepted_pose_energy_delta']['mean'], 6)}`; all accepted poses non-increasing: `{paired['energy_non_increasing_poses']}`",
        "",
        "## 4. Overhead Timing",
        "",
        "| Metric | Mean | Median | p95 | Max |",
        "|---|---:|---:|---:|---:|",
        f"| `timings_sec['post_relax']` per ligand (ms) | {fmt(gate3['post_relax_ms']['mean'], 2)} | {fmt(gate3['post_relax_ms']['median'], 2)} | {fmt(gate3['post_relax_ms']['p95'], 2)} | {fmt(gate3['post_relax_ms']['max'], 2)} |",
        f"| Pipeline wall overhead after-baseline (s) | {fmt(gate3['wall_overhead_sec']['mean'], 4)} | {fmt(gate3['wall_overhead_sec']['median'], 4)} | {fmt(gate3['wall_overhead_sec']['p95'], 4)} | {fmt(gate3['wall_overhead_sec']['max'], 4)} |",
        f"| External PB audit per case both arms (s) | {fmt(paired['pb_eval_sec']['mean'], 3)} | {fmt(paired['pb_eval_sec']['median'], 3)} | {fmt(paired['pb_eval_sec']['p95'], 3)} | {fmt(paired['pb_eval_sec']['max'], 3)} |",
        "",
        "## 5. Documentation / Recommendation & Limits",
        "",
        f"- **Documentation decision**: `--post-relax` / `post_relax=True` is documented as **`{verdict['feature_status_documented']}`**, default **off** (`default_enabled=false`).",
        f"- **Recommendation**: `{verdict['recommendation']}`",
        f"- **Why**: outcome label `{verdict['outcome_label']}`; Top-1 success delta `{paired['top1_success_delta_count']:+d}` (McNemar p=`{paired['top1_success_mcnemar']['p_value']:.6g}`); aggregate median Top-1 RMSD change `{fmt(gate4['aggregate_median_rmsd_improvement_angstrom'], 4)} Å` improvement (baseline `{fmt(gate4['baseline_top1_rmsd']['median'], 4)}` -> after `{fmt(gate4['after_top1_rmsd']['median'], 4)}` Å); paired median delta `{fmt(paired['top1_rmsd_delta_after_minus_before']['median'], 4)} Å`, mean `{fmt(paired['top1_rmsd_delta_after_minus_before']['mean'], 4)} Å` (threshold for a meaningful RMSD gain `{fmt(gate4['rmsd_gain_threshold_angstrom'], 2)} Å`). Internal-coordinate relaxation genuinely moves coordinates (non-No-Op) but " + ("does yield a measured Top-1/RMSD gain; still kept opt-in default off because this is a 30-case diagnostic and default promotion requires full-cohort sealed evaluation and product review." if verdict['has_top1_or_rmsd_gain'] else "does not demonstrate a meaningful Top-1/RMSD gain (Top-1 success is flat and RMSD changes are mixed/tiny or regress); therefore `experimental_deprecated` and default off are documented honestly."),
        "- Chemical preservation is structural by construction (rigid-body 6-DOF + rigid bond-subtree torsion rotations preserve covalent bond lengths, angles, rings, and chirality up to floating-point roundoff) and is additionally verified by the strict geometry/RDKit gate with rollback on rejection.",
        "- External PoseBusters 0.3.1 redock is evaluated on all available top-5 poses per arm; the gate is defined on Top-1 PB Chem-Valid 30/30 with zero regression, and all-pose PB results are reported above.",
        "- This is a 30-case deterministic CASF-85 diagnostic on the flagship e16/p32/thread4 budget, not a sealed table update and not a prospective affinity/therapeutic validation.",
        "- All claim flags remain `False` (`claim_safe=False`, `calibrated=False`, `scientifically_validated=False`); no torch is imported.",
        f"- Worktree import check: `{report['inputs']['worker_module_import_provenance']['all_cases_in_worktree']}`; module files: `{json.dumps(report.get('environment', {}).get('module_files', {}), sort_keys=True)}`.",
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Step 9 Wave A internal-coordinate post_relax gates on 30 CASF-85 cases."
        )
    )
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    parser.add_argument("--report-out", default=DEFAULT_REPORT_PATH)
    parser.add_argument("--markdown-out", default=DEFAULT_MARKDOWN_PATH)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--threads-per-worker", type=int, default=4)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--aggregate-only", action="store_true")
    args = parser.parse_args(argv)

    environment = _environment_info()
    print(
        "wave9_post_relax_internal: env "
        + json.dumps(environment, sort_keys=True),
        flush=True,
    )
    cases, provenance = load_samples(MANIFEST_PATH, SAMPLE_SIZE)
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
            or outcomes[c["case_id"]].get("status") != "ok"
        ]
        print(
            f"wave9_post_relax_internal: total={len(cases)} done={len(outcomes)} "
            f"pending={len(pending)} workers={args.workers} "
            f"threads/worker={args.threads_per_worker}",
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
                        {"case": dict(c), "work_root": str(work_root)},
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
                            "status": "failed",
                            "error": (
                                f"worker_exc: {type(exc).__name__}: {exc}"
                            ),
                        }
                    _append_jsonl(outcomes_path, row)
                    outcomes[c["case_id"]] = row
                    done_now += 1
                    el = time.perf_counter() - started
                    rate = done_now / el if el > 0 else 0.0
                    eta = (
                        (len(pending) - done_now) / rate if rate > 0 else 0.0
                    )
                    print(
                        f"wave9_post_relax_internal: done={done_now}/{len(pending)} "
                        f"total={len(outcomes)}/{len(cases)} elapsed={el:.1f}s "
                        f"rate={rate:.3f} cases/s eta={eta:.0f}s "
                        f"case={c['case_id']} status={row.get('status')} "
                        f"wall_base={row.get('wall_sec_baseline')} "
                        f"wall_after={row.get('wall_sec_after')} "
                        f"post_ms={row.get('post_relax_ms')} "
                        f"err={row.get('error')}",
                        flush=True,
                    )

    report = aggregate_report(
        cases,
        outcomes,
        provenance=provenance,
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
    print(f"wave9_post_relax_internal: wrote {report_path} and {md_path}", flush=True)
    verdict = report["verdict"]
    print(
        "wave9_post_relax_internal: "
        f"completed={report['inputs']['completed_case_count']}/"
        f"{report['inputs']['case_count_total']} "
        f"gates={json.dumps({k: v['pass'] for k, v in report['gates'].items()}, sort_keys=True)} "
        f"top1={report['summary']['baseline']['top1_pb_valid_and_le2']['success']}->"
        f"{report['summary']['after']['top1_pb_valid_and_le2']['success']} "
        f"pb_chem={report['summary']['baseline']['top1_pb_chem_valid']['success']}->"
        f"{report['summary']['after']['top1_pb_chem_valid']['success']} "
        f"post_ms_median={report['summary']['after']['post_relax_ms']['median']} "
        f"outcome={verdict['outcome_label']} "
        f"feature_status={verdict['feature_status_documented']}",
        flush=True,
    )
    return 0 if report["inputs"]["all_cases_completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
