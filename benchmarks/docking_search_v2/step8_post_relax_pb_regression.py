#!/usr/bin/env python3
"""Step8 P1 post_relax chemistry-preservation external PoseBusters proof.

Deterministic sample: first 30 cases (sorted by case_id) from CASF-85 and
first 30 cases (sorted by case_id) from PB-Unseen-100.  Runs flagship
``v2+ils+r35`` with the documented fast diagnostic budget
(e=4, n_polish=8, threads=4, top_k=5, refine=True, R2/R3 enabled) on identical
receptors/pockets, comparing:

  A0: default product post_relax=False
  A2: post_relax=True (chemistry-preserving restraints + strict gate)
  A2 repeat: determinism check on every sampled case

Top-1 poses are audited with external PoseBusters 0.3.1 redock + symmetry-
corrected RDKit heavy-atom RMSD.  The proof reports exact baseline/after
PB Chem-Valid counts/regressions, post-relax accepted/rejected/geometry
rejections, wall overhead, RMSD/success changes and failures.  All claim
flags remain False; the reduced budget is not comparable to sealed e16/p32
tables.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
import hashlib
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any, Mapping, Sequence


SCHEMA_ID = "betelgeuze.step8_p1_post_relax_pb_regression/1.0.0"
PROTOCOL_ID = "step8-p1-chemistry-preserving-post-relax-30-30/1.0.0"
BASE_COMMIT = "bd5c7bf56e020dc1dd021db6ccc94671ec280cd9"
MANIFESTS = {
    "casf85": Path("/tmp/betelgeuze_casf85/manifest.json"),
    "pb_unseen": Path("/tmp/betelgeuze_pb_unseen/manifest.json"),
}
COHORT_LABELS = {
    "casf85": "CASF-85",
    "pb_unseen": "PB-Unseen-100",
}
SAMPLE_PER_COHORT = 30
PIPELINE_CONFIG = {
    "top_k": 5,
    "refine": True,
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
DEFAULT_REPORT_PATH = (
    "benchmarks/docking_search_v2/evidence/"
    "step8_p1_post_relax_pb_regression.json"
)
DEFAULT_MARKDOWN_PATH = (
    "benchmarks/docking_search_v2/evidence/"
    "step8_p1_post_relax_pb_regression.md"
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


def _summary_stats(values: Sequence[float]) -> dict[str, Any]:
    numbers = [
        float(value)
        for value in values
        if isinstance(value, (int, float)) and math.isfinite(float(value))
    ]
    if not numbers:
        return {"n": 0, "mean": None, "median": None, "max": None, "sum": 0.0}
    return {
        "n": len(numbers),
        "mean": float(statistics.fmean(numbers)),
        "median": float(statistics.median(numbers)),
        "max": float(max(numbers)),
        "sum": float(sum(numbers)),
    }


def load_samples(
    manifests: Mapping[str, Path],
    sample_per_cohort: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if sample_per_cohort < 1:
        raise ValueError("sample_per_cohort must be >= 1")
    cases: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    for cohort in ("casf85", "pb_unseen"):
        path = Path(manifests[cohort])
        if not path.is_file():
            raise FileNotFoundError(f"manifest not found: {path}")
        document = json.loads(path.read_text(encoding="utf-8"))
        raw_cases = list(document.get("cases", []))
        normalized = []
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
                    "pdb_id": str(case.get("pdb_id")),
                    "cohort": cohort,
                    "receptor_pdb": str(case["receptor_pdb"]),
                    "init_sdf": str(case["init_sdf"]),
                    "crystal_sdf": str(case["crystal_sdf"]),
                    "pocket": {
                        "center": [float(v) for v in pocket["center"]],
                        "size": [float(v) for v in pocket["size"]],
                    },
                    "heavy_atoms": int(case.get("heavy_atoms", 0)),
                    "rotatable_bonds": int(case.get("rotatable_bonds", 0)),
                }
            )
        normalized.sort(key=lambda case: case["case_id"])
        selected = normalized[: min(sample_per_cohort, len(normalized))]
        if len(selected) != sample_per_cohort:
            raise ValueError(
                f"cohort {cohort} has only {len(normalized)} cases; "
                f"requested {sample_per_cohort}"
            )
        for case in selected:
            for key in ("receptor_pdb", "init_sdf", "crystal_sdf"):
                if not Path(case[key]).is_file():
                    raise FileNotFoundError(
                        f"missing {key} for {case['case_id']}: {case[key]}"
                    )
            cases.append(case)
        provenance.append(
            {
                "cohort": cohort,
                "manifest_path": str(path),
                "manifest_sha256": sha256_file(path),
                "manifest_total": len(raw_cases),
                "sample_rule": (
                    f"first {sample_per_cohort} cases after deterministic "
                    "case_id ascending sort (no outcome-based selection)"
                ),
                "sample_count": len(selected),
                "sample_case_ids": [case["case_id"] for case in selected],
                "sample_case_ids_sha256": sha256_json(
                    [case["case_id"] for case in selected]
                ),
            }
        )
    return cases, provenance


def _categorize_pb_failure(name: str) -> str:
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
    return "other"


def _symmetry_rmsd(
    pred_coordinates: Sequence[Sequence[float]],
    init_sdf: str,
    crystal_sdf: str,
) -> float | None:
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdMolAlign

    RDLogger.DisableLog("rdApp.*")
    try:
        template_sanitized = Chem.SDMolSupplier(
            init_sdf, removeHs=False, sanitize=True
        )[0]
        crystal = Chem.SDMolSupplier(
            crystal_sdf, removeHs=False, sanitize=True
        )[0]
        if template_sanitized is None or crystal is None:
            return None
        template_noh = Chem.RemoveHs(Chem.Mol(template_sanitized))
        heavy_idx = [
            atom.GetIdx()
            for atom in template_sanitized.GetAtoms()
            if atom.GetAtomicNum() > 1
        ]
        crystal_noh = Chem.RemoveHs(Chem.Mol(crystal))
        mol = Chem.Mol(template_noh)
        conformer = mol.GetConformer()
        for target_index, source_index in enumerate(heavy_idx):
            xyz = pred_coordinates[source_index]
            conformer.SetAtomPosition(
                target_index,
                (float(xyz[0]), float(xyz[1]), float(xyz[2])),
            )
        try:
            return float(rdMolAlign.CalcRMS(mol, crystal_noh, maxMatches=1000))
        except Exception:
            try:
                return float(
                    rdMolAlign.GetBestRMS(
                        Chem.Mol(mol), Chem.Mol(crystal_noh), maxMatches=1000
                    )
                )
            except Exception:
                return None
    except Exception:
        return None


def _write_top1_sdf(
    top_poses_sdf: Path,
    top1_out: Path,
) -> bool:
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")
    try:
        mol = Chem.SDMolSupplier(str(top_poses_sdf), removeHs=False, sanitize=False)[0]
        if mol is None:
            return False
        writer = Chem.SDWriter(str(top1_out))
        writer.SetForceV3000(False)
        writer.write(mol)
        writer.close()
        return top1_out.is_file()
    except Exception:
        return False


def _external_pb_audit(
    *,
    top_poses: Mapping[str, Any],
    top_poses_sdf: Path,
    case: Mapping[str, Any],
    work_dir: Path,
) -> dict[str, Any]:
    from posebusters import PoseBusters

    work_dir.mkdir(parents=True, exist_ok=True)
    top1_sdf = work_dir / "top1_for_pb.sdf"
    if not _write_top1_sdf(top_poses_sdf, top1_sdf):
        return {
            "pb_eval_ok": False,
            "pb_chem_valid": False,
            "pb_fails": ["top1_sdf_write_failed"],
            "pb_failure_categories": ["top1_sdf_write_failed"],
            "pb_error": "unable to extract top1 SDF",
            "rmsd": None,
        }
    started = time.perf_counter()
    try:
        frame = PoseBusters(config="redock").bust(
            [str(top1_sdf)],
            case["crystal_sdf"],
            case["receptor_pdb"],
        )
        row = frame.iloc[0]
        fails = [
            str(column)
            for column in frame.columns
            if column not in {"rmsd_≤_2å", "rmsd_<=_2å"}
            and not bool(row[column])
        ]
        pb_ok = True
        pb_error = None
    except Exception as exc:
        fails = [f"pb_error:{type(exc).__name__}"]
        pb_ok = False
        pb_error = f"{type(exc).__name__}: {exc}"
    eval_sec = time.perf_counter() - started
    top_pose = top_poses["poses"][0]
    rmsd = _symmetry_rmsd(
        top_pose["coordinates"], case["init_sdf"], case["crystal_sdf"]
    )
    chem_valid = bool(pb_ok and len(fails) == 0)
    return {
        "pb_eval_ok": pb_ok,
        "pb_chem_valid": chem_valid,
        "pb_fails": fails,
        "pb_failure_categories": sorted(
            {_categorize_pb_failure(name) for name in fails}
        ),
        "pb_error": pb_error,
        "pb_eval_sec": float(eval_sec),
        "rmsd": rmsd,
        "top1_success": bool(
            chem_valid and rmsd is not None and float(rmsd) <= 2.0
        ),
        "top1_candidate_id": str(top_pose.get("candidate_id", "")),
        "top1_score": float(top_pose.get("score", 0.0)),
        "top1_rescorer_r3_score": (
            None
            if top_pose.get("rescorer_r3_score") is None
            else float(top_pose["rescorer_r3_score"])
        ),
    }


def _run_pipeline_once(
    *,
    case: Mapping[str, Any],
    out_dir: Path,
    post_relax: bool,
) -> dict[str, Any]:
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    started = time.perf_counter()
    try:
        result = run_docking_pipeline(
            case["receptor_pdb"],
            case["init_sdf"],
            out_dir,
            pocket=case["pocket"],
            scorer_v2_config=ScorerV2Config(),
            post_relax=post_relax,
            **PIPELINE_CONFIG,
        )
    except Exception as exc:
        return {
            "status": "failed",
            "error": f"pipeline_exception: {type(exc).__name__}: {exc}",
            "wall_sec": float(time.perf_counter() - started),
        }
    wall = time.perf_counter() - started
    if result.get("status") != "ok":
        return {
            "status": "failed",
            "error": str(result.get("error")),
            "wall_sec": float(wall),
        }
    try:
        top_poses = json.loads(
            Path(result["top_poses_json_path"]).read_text(encoding="utf-8")
        )
        summary = json.loads(
            Path(result["summary_path"]).read_text(encoding="utf-8")
        )
    except Exception as exc:
        return {
            "status": "failed",
            "error": f"artifact_read_failed: {type(exc).__name__}: {exc}",
            "wall_sec": float(wall),
        }
    return {
        "status": "ok",
        "error": None,
        "wall_sec": float(wall),
        "top_poses": top_poses,
        "top_poses_sdf": Path(result["top_poses_sdf_path"]),
        "summary": summary,
        "post_relax": result.get("post_relax"),
        "timings_sec": result.get("timings_sec", {}),
    }


def _compact_post_relax(summary: Mapping[str, Any] | None) -> dict[str, Any] | None:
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
                "energy_before": float(pose.get("energy_before", 0.0)),
                "energy_after": float(pose.get("energy_after", 0.0)),
                "energy_delta": float(pose.get("energy_delta", 0.0)),
                "gb_energy_before": float(pose.get("gb_energy_before", 0.0)),
                "gb_energy_after": float(pose.get("gb_energy_after", 0.0)),
                "pb_valid_before": bool(pose.get("pb_valid_before")),
                "pb_valid_after": bool(pose.get("pb_valid_after")),
                "iterations": int(pose.get("iterations", 0)),
                "max_displacement": float(pose.get("max_displacement", 0.0)),
                "reject_reason": pose.get("reject_reason"),
                "chemistry_gate_enabled": bool(
                    pose.get("chemistry_gate_enabled", False)
                ),
            }
        )
    return {
        "enabled": bool(summary.get("enabled", True)),
        "accepted_count": int(summary.get("accepted_count", 0)),
        "rejected_count": int(summary.get("rejected_count", 0)),
        "rejected_chemistry_count": int(
            summary.get("rejected_chemistry_count", 0)
        ),
        "chemistry_gate_enabled": bool(
            summary.get("chemistry_gate_enabled", False)
        ),
        "backend": str(summary.get("backend", "")),
        "timings_sec": float(summary.get("timings_sec", 0.0)),
        "poses": poses,
    }


def _deterministic_projection(
    top_poses: Mapping[str, Any],
    post_relax: Mapping[str, Any] | None,
) -> Any:
    poses = []
    for pose in top_poses.get("poses", []) or []:
        poses.append(
            {
                "rank": pose.get("rank"),
                "candidate_id": pose.get("candidate_id"),
                "score": pose.get("score"),
                "coordinates": pose.get("coordinates"),
                "validity": pose.get("validity"),
            }
        )
    post_projection = None
    if isinstance(post_relax, Mapping):
        compact = _compact_post_relax(post_relax)
        if compact is not None:
            post_projection = {
                "accepted_count": compact["accepted_count"],
                "rejected_count": compact["rejected_count"],
                "rejected_chemistry_count": compact[
                    "rejected_chemistry_count"
                ],
                "backend": compact["backend"],
                "poses": compact["poses"],
            }
    return {"poses": poses, "post_relax": post_projection}


def process_case(task: Mapping[str, Any]) -> dict[str, Any]:
    case = task["case"]
    work_root = Path(task["work_root"])
    work_root.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {
        "case_id": case["case_id"],
        "pdb_id": case["pdb_id"],
        "cohort": case["cohort"],
        "heavy_atoms": case["heavy_atoms"],
        "rotatable_bonds": case["rotatable_bonds"],
        "status": "ok",
        "error": None,
    }
    try:
        with tempfile.TemporaryDirectory(
            prefix=f"step8_{case['cohort']}_{case['case_id']}_",
            dir=str(work_root),
        ) as temp_dir:
            temp_path = Path(temp_dir)
            baseline = _run_pipeline_once(
                case=case,
                out_dir=temp_path / "baseline_a0",
                post_relax=False,
            )
            if baseline["status"] != "ok":
                result["status"] = "failed"
                result["error"] = baseline.get("error")
                return result
            after = _run_pipeline_once(
                case=case,
                out_dir=temp_path / "post_relax_a2",
                post_relax=True,
            )
            if after["status"] != "ok":
                result["status"] = "failed"
                result["error"] = after.get("error")
                return result
            baseline_audit = _external_pb_audit(
                top_poses=baseline["top_poses"],
                top_poses_sdf=baseline["top_poses_sdf"],
                case=case,
                work_dir=temp_path / "baseline_audit",
            )
            after_audit = _external_pb_audit(
                top_poses=after["top_poses"],
                top_poses_sdf=after["top_poses_sdf"],
                case=case,
                work_dir=temp_path / "after_audit",
            )
            deterministic = None
            if task.get("determinism_repeat", True):
                repeat = _run_pipeline_once(
                    case=case,
                    out_dir=temp_path / "post_relax_repeat",
                    post_relax=True,
                )
                if repeat["status"] != "ok":
                    deterministic = False
                else:
                    deterministic = (
                        _deterministic_projection(
                            after["top_poses"], after.get("post_relax")
                        )
                        == _deterministic_projection(
                            repeat["top_poses"], repeat.get("post_relax")
                        )
                    )
            post_compact = _compact_post_relax(after.get("post_relax"))
            result.update(
                {
                    "baseline": {
                        **baseline_audit,
                        "wall_sec": baseline["wall_sec"],
                    },
                    "after": {
                        **after_audit,
                        "wall_sec": after["wall_sec"],
                    },
                    "post_relax": post_compact,
                    "deterministic_repeat": deterministic,
                    "torch_imported": bool(
                        sys.modules.get("torch") is not None
                    ),
                }
            )
            return result
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"worker_exception: {type(exc).__name__}: {exc}"
        return result


def _worker_init() -> None:
    os.environ["OMP_NUM_THREADS"] = "4"
    os.environ["OPENBLAS_NUM_THREADS"] = "4"
    os.environ["MKL_NUM_THREADS"] = "4"
    os.environ["NUMEXPR_NUM_THREADS"] = "4"
    os.environ["RAYON_NUM_THREADS"] = "4"


def _load_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return rows
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            try:
                row = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(row.get("case_id"), str):
                rows[row["case_id"]] = row
    return rows


def _aggregate_cohort(
    cases: Sequence[Mapping[str, Any]],
    rows_by_case: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    n = len(cases)
    failure_rows = []
    base_valid = 0
    after_valid = 0
    regressions = 0
    improvements = 0
    both_valid = 0
    base_fail_categories: dict[str, int] = {}
    after_fail_categories: dict[str, int] = {}
    base_success = 0
    after_success = 0
    base_rmsds: list[float] = []
    after_rmsds: list[float] = []
    base_walls: list[float] = []
    after_walls: list[float] = []
    eval_secs: list[float] = []
    post_ms_values: list[float] = []
    accepted = 0
    rejected = 0
    rejected_chem = 0
    accepted_energy_deltas: list[float] = []
    accepted_gb_deltas: list[float] = []
    top1_accepted = 0
    top1_rejected = 0
    top1_reject_reasons: dict[str, int] = {}
    all_reject_reasons: dict[str, int] = {}
    ranking_unchanged = 0
    deterministic_cases = 0
    torch_clean = 0
    gate_cases = 0
    n_ok = 0
    for case in cases:
        row = rows_by_case.get(case["case_id"])
        if not isinstance(row, Mapping) or row.get("status") != "ok":
            failure_rows.append(
                {
                    "case_id": case["case_id"],
                    "error": (
                        row.get("error")
                        if isinstance(row, Mapping)
                        else "missing_result"
                    ),
                }
            )
            continue
        n_ok += 1
        baseline = row["baseline"]
        after = row["after"]
        if baseline["pb_chem_valid"]:
            base_valid += 1
        if after["pb_chem_valid"]:
            after_valid += 1
        if baseline["pb_chem_valid"] and not after["pb_chem_valid"]:
            regressions += 1
        if not baseline["pb_chem_valid"] and after["pb_chem_valid"]:
            improvements += 1
        if baseline["pb_chem_valid"] and after["pb_chem_valid"]:
            both_valid += 1
        for category in baseline.get("pb_failure_categories", []):
            base_fail_categories[category] = (
                base_fail_categories.get(category, 0) + 1
            )
        for category in after.get("pb_failure_categories", []):
            after_fail_categories[category] = (
                after_fail_categories.get(category, 0) + 1
            )
        if baseline["top1_success"]:
            base_success += 1
        if after["top1_success"]:
            after_success += 1
        if isinstance(baseline.get("rmsd"), (int, float)):
            base_rmsds.append(float(baseline["rmsd"]))
        if isinstance(after.get("rmsd"), (int, float)):
            after_rmsds.append(float(after["rmsd"]))
        base_walls.append(float(baseline["wall_sec"]))
        after_walls.append(float(after["wall_sec"]))
        eval_secs.append(float(baseline.get("pb_eval_sec", 0.0)))
        if row.get("deterministic_repeat") is True:
            deterministic_cases += 1
        if row.get("torch_imported") is False:
            torch_clean += 1
        post = row.get("post_relax")
        if isinstance(post, Mapping):
            if post.get("chemistry_gate_enabled"):
                gate_cases += 1
            accepted += int(post.get("accepted_count", 0))
            rejected += int(post.get("rejected_count", 0))
            rejected_chem += int(post.get("rejected_chemistry_count", 0))
            post_ms_values.append(float(post.get("timings_sec", 0.0)) * 1000.0)
            poses = post.get("poses", [])
            if poses:
                top1_pose = poses[0]
                if top1_pose.get("accepted"):
                    top1_accepted += 1
                else:
                    top1_rejected += 1
                    reason = str(
                        top1_pose.get("reject_reason")
                        or "unspecified_rejection"
                    )
                    top1_reject_reasons[reason] = (
                        top1_reject_reasons.get(reason, 0) + 1
                    )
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
        if (
            str(baseline.get("top1_candidate_id"))
            == str(after.get("top1_candidate_id"))
            and baseline.get("top1_score") == after.get("top1_score")
            and baseline.get("top1_rescorer_r3_score")
            == after.get("top1_rescorer_r3_score")
        ):
            ranking_unchanged += 1
    overheads = [
        after_wall - base_wall
        for after_wall, base_wall in zip(after_walls, base_walls)
    ]
    rmsd_deltas = [
        a - b for a, b in zip(after_rmsds, base_rmsds)
    ]
    return {
        "cohort": COHORT_LABELS.get(
            str(cases[0]["cohort"]) if cases else "", ""
        ),
        "n_cases": n,
        "n_ok": n_ok,
        "n_failed": len(failure_rows),
        "failures": failure_rows,
        "baseline_pb_chem_valid": base_valid,
        "after_pb_chem_valid": after_valid,
        "pb_chem_valid_regressions": regressions,
        "pb_chem_valid_improvements": improvements,
        "both_pb_chem_valid": both_valid,
        "baseline_pb_failure_categories": dict(
            sorted(base_fail_categories.items())
        ),
        "after_pb_failure_categories": dict(
            sorted(after_fail_categories.items())
        ),
        "baseline_top1_success": base_success,
        "after_top1_success": after_success,
        "baseline_rmsd": _summary_stats(base_rmsds),
        "after_rmsd": _summary_stats(after_rmsds),
        "rmsd_delta_after_minus_baseline": _summary_stats(rmsd_deltas),
        "post_relax": {
            "chemistry_gate_enabled_cases": gate_cases,
            "poses_total": accepted + rejected,
            "accepted_count": accepted,
            "rejected_count": rejected,
            "rejected_chemistry_count": rejected_chem,
            "accepted_rate": (
                None if accepted + rejected == 0 else accepted / (accepted + rejected)
            ),
            "rollback_count": rejected,
            "top1_accepted_cases": top1_accepted,
            "top1_rejected_cases": top1_rejected,
            "top1_rollback_cases": top1_rejected,
            "top1_reject_reasons": dict(sorted(top1_reject_reasons.items())),
            "all_reject_reasons": dict(sorted(all_reject_reasons.items())),
            "accepted_pose_energy_delta": _summary_stats(
                accepted_energy_deltas
            ),
            "accepted_pose_gb_energy_delta": _summary_stats(
                accepted_gb_deltas
            ),
        },
        "ranking_top1_unchanged_cases": ranking_unchanged,
        "deterministic_repeat_cases": deterministic_cases,
        "zero_torch_cases": torch_clean,
        "baseline_wall_sec": _summary_stats(base_walls),
        "after_wall_sec": _summary_stats(after_walls),
        "wall_overhead_sec": _summary_stats(overheads),
        "pb_eval_wall_sec": _summary_stats(eval_secs),
        "post_relax_ms": _summary_stats(post_ms_values),
    }


def build_report(
    *,
    cases: Sequence[Mapping[str, Any]],
    rows_by_case: Mapping[str, Mapping[str, Any]],
    manifest_provenance: Sequence[Mapping[str, Any]],
    sample_per_cohort: int,
) -> dict[str, Any]:
    by_cohort = {}
    pooled_cases = [
        case
        for cohort in ("casf85", "pb_unseen")
        for case in cases
        if case["cohort"] == cohort
    ]
    for cohort in ("casf85", "pb_unseen"):
        cohort_cases = [case for case in cases if case["cohort"] == cohort]
        by_cohort[COHORT_LABELS[cohort]] = _aggregate_cohort(
            cohort_cases, rows_by_case
        )
    pooled = _aggregate_cohort(pooled_cases, rows_by_case)
    return {
        "schema_id": SCHEMA_ID,
        "protocol_id": PROTOCOL_ID,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base_commit": BASE_COMMIT,
        **CLAIM_FLAGS,
        "claim_boundary": (
            "Uncalibrated research-prototype empirical chemistry-preservation "
            "proof on bounded samples of public redocking cohorts. No "
            "scientific validity, calibrated affinity, or product qualification "
            "claim. PB Chem-Valid is a geometric/chemistry diagnostic."
        ),
        "budget": {
            "label": "fast_reduced_e4_p8_thread4_diagnostic",
            "pipeline_config": dict(PIPELINE_CONFIG),
            "not_comparable_to_sealed_e16_p32_tables": True,
        },
        "sample": {
            "cases_per_cohort": int(sample_per_cohort),
            "total_cases": len(cases),
            "manifests": list(manifest_provenance),
            "sample_case_ids_sha256": sha256_json(
                [case["case_id"] for case in cases]
            ),
        },
        "external_evaluator": {
            "posebusters": "0.3.1",
            "mode": "redock full_report",
            "rmsd_method": (
                "RDKit rdMolAlign.CalcRMS symmetry-corrected heavy atoms "
                "(maxMatches=1000); GetBestRMS fallback"
            ),
            "rmsd_success_threshold_angstrom": 2.0,
        },
        "chemistry_gate": {
            "schema_id": "betelgeuze.engine_v2_post_relax_chemistry_gate/1.0.0",
            "enabled_in_pipeline": True,
            "restraints": {
                "bond_k_kcal_mol_a2": 2000.0,
                "angle_k_kcal_mol_rad2": 1000.0,
                "bond_tolerance_angstrom": 0.02,
                "angle_tolerance_degrees": 1.0,
                "steric_clash_vdw_scale": 0.65,
            },
            "checks": [
                "covalent bond lengths",
                "bond angles",
                "tetrahedral chirality signed volumes",
                "planar center out-of-plane volumes",
                "nonbonded VDW steric clash",
                "RDKit topology/sanitization/isomeric-SMILES stereochemistry",
                "validity callback preservation",
            ],
        },
        "cohorts": by_cohort,
        "pooled": pooled,
        "determinism": {
            "deterministic_repeat_cases": pooled["deterministic_repeat_cases"],
            "total_ok_cases": pooled["n_ok"],
            "all_ok_cases_deterministic": bool(
                pooled["n_ok"] > 0
                and pooled["deterministic_repeat_cases"] == pooled["n_ok"]
            ),
        },
        "zero_torch": {
            "cases_with_torch_not_imported": pooled["zero_torch_cases"],
            "total_ok_cases": pooled["n_ok"],
        },
        "honest_limitations": [
            "Fixed deterministic samples (first 30 sorted case_id per cohort), not full cohorts; no outcome-based cherry-picking.",
            "Fast diagnostic budget e=4/p=8/thread=4 differ from sealed e16/p32 published card tables.",
            "Top-1 external PoseBusters audit only for this proof; internal post_relax chemistry gate validates all top-k poses.",
            "All claim flags false; geometric/chemical validity is not affinity prediction or prospective validation.",
        ],
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Step8 P1 — post_relax chemistry gate + external PoseBusters proof",
        "",
        f"- **claim_safe / calibrated / scientifically_validated**: "
        f"{report['claim_safe']} / {report['calibrated']} / "
        f"{report['scientifically_validated']}",
        f"- **base commit**: `{report['base_commit']}`; protocol `{report['protocol_id']}`",
        f"- **sample**: {report['sample']['total_cases']} cases "
        f"({report['sample']['cases_per_cohort']} per cohort; deterministic first "
        "sorted case_ids)",
        f"- **budget**: `{report['budget']['label']}` — reduced fast diagnostic, "
        "not comparable to sealed e16/p32 tables",
        "",
        "## Evidence table",
        "",
        "| Cohort | N | Baseline PB Chem-Valid | After PB Chem-Valid | Regressions | Improvements | Both valid | Baseline top1 success | After top1 success | accepted/rejected top-k | rejected chemistry | top1 rejected | deterministic repeats |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label in ("CASF-85", "PB-Unseen-100"):
        entry = report["cohorts"][label]
        post = entry["post_relax"]
        lines.append(
            f"| {label} | {entry['n_cases']} | "
            f"{entry['baseline_pb_chem_valid']}/{entry['n_cases']} | "
            f"{entry['after_pb_chem_valid']}/{entry['n_cases']} | "
            f"{entry['pb_chem_valid_regressions']} | "
            f"{entry['pb_chem_valid_improvements']} | "
            f"{entry['both_pb_chem_valid']}/{entry['n_cases']} | "
            f"{entry['baseline_top1_success']}/{entry['n_cases']} | "
            f"{entry['after_top1_success']}/{entry['n_cases']} | "
            f"{post['accepted_count']}/{post['rejected_count']} | "
            f"{post['rejected_chemistry_count']} | "
            f"{post['top1_rejected_cases']}/{entry['n_cases']} | "
            f"{entry['deterministic_repeat_cases']}/{entry['n_ok']} |"
        )
    pooled = report["pooled"]
    post = pooled["post_relax"]
    lines.extend(
        [
            f"| **Pooled** | **{pooled['n_cases']}** | "
            f"**{pooled['baseline_pb_chem_valid']}/{pooled['n_cases']}** | "
            f"**{pooled['after_pb_chem_valid']}/{pooled['n_cases']}** | "
            f"**{pooled['pb_chem_valid_regressions']}** | "
            f"**{pooled['pb_chem_valid_improvements']}** | "
            f"**{pooled['both_pb_chem_valid']}/{pooled['n_cases']}** | "
            f"**{pooled['baseline_top1_success']}/{pooled['n_cases']}** | "
            f"**{pooled['after_top1_success']}/{pooled['n_cases']}** | "
            f"**{post['accepted_count']}/{post['rejected_count']}** | "
            f"**{post['rejected_chemistry_count']}** | "
            f"**{post['top1_rejected_cases']}/{pooled['n_cases']}** | "
            f"**{pooled['deterministic_repeat_cases']}/{pooled['n_ok']}** |",
            "",
            "## Failure categories and reject reasons",
            "",
        ]
    )
    for label in ("CASF-85", "PB-Unseen-100"):
        entry = report["cohorts"][label]
        lines.append(
            f"- **{label}** baseline PB failure categories: "
            f"`{entry['baseline_pb_failure_categories']}`; after: "
            f"`{entry['after_pb_failure_categories']}`"
        )
        lines.append(
            f"  - post-relax reject reasons: "
            f"`{entry['post_relax']['all_reject_reasons']}`"
        )
        lines.append(
            f"  - top1 reject reasons: "
            f"`{entry['post_relax']['top1_reject_reasons']}`"
        )
        lines.append(
            f"  - ranking top-1 candidate/score unchanged: "
            f"{entry['ranking_top1_unchanged_cases']}/{entry['n_ok']}"
        )
    lines.extend(
        [
            "",
            "## Timing / RMSD",
            "",
            "| Cohort | baseline wall mean/median (s) | after wall mean/median (s) | overhead mean/median (s) | post_relax ms mean | baseline RMSD median | after RMSD median |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for label in ("CASF-85", "PB-Unseen-100"):
        entry = report["cohorts"][label]
        def fmt(value: Any, digits: int = 3) -> str:
            return "n/a" if value is None else f"{float(value):.{digits}f}"
        lines.append(
            f"| {label} | {fmt(entry['baseline_wall_sec']['mean'])} / "
            f"{fmt(entry['baseline_wall_sec']['median'])} | "
            f"{fmt(entry['after_wall_sec']['mean'])} / "
            f"{fmt(entry['after_wall_sec']['median'])} | "
            f"{fmt(entry['wall_overhead_sec']['mean'])} / "
            f"{fmt(entry['wall_overhead_sec']['median'])} | "
            f"{fmt(entry['post_relax_ms']['mean'])} | "
            f"{fmt(entry['baseline_rmsd']['median'])} | "
            f"{fmt(entry['after_rmsd']['median'])} |"
        )
    lines.extend(
        [
            "",
            "## Chemistry gate and limitations",
            "",
            f"- Gate schema: `{report['chemistry_gate']['schema_id']}`; checks: "
            + ", ".join(report["chemistry_gate"]["checks"])
            + ".",
            f"- Determinism: {report['determinism']['deterministic_repeat_cases']}/"
            f"{report['determinism']['total_ok_cases']} cases exact repeat match "
            f"(all deterministic: {report['determinism']['all_ok_cases_deterministic']}); "
            f"zero-torch cases: {report['zero_torch']['cases_with_torch_not_imported']}/"
            f"{report['zero_torch']['total_ok_cases']}.",
        ]
    )
    for limitation in report["honest_limitations"]:
        lines.append(f"- {limitation}")
    lines.append("")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Step8 P1 30+30 post_relax external PB regression proof."
    )
    parser.add_argument(
        "--out-dir", default="/tmp/step8_p1_post_relax_pb_regression"
    )
    parser.add_argument("--report-out", default=DEFAULT_REPORT_PATH)
    parser.add_argument("--markdown-out", default=DEFAULT_MARKDOWN_PATH)
    parser.add_argument("--sample-per-cohort", type=int, default=SAMPLE_PER_COHORT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--aggregate-only", action="store_true")
    parser.add_argument(
        "--determinism-repeat",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    with_manifests = parser.add_argument_group("manifest overrides")
    with_manifests.add_argument("--casf85-manifest", default=str(MANIFESTS["casf85"]))
    with_manifests.add_argument("--pb-unseen-manifest", default=str(MANIFESTS["pb_unseen"]))
    args = parser.parse_args(argv)
    if args.workers < 1:
        raise SystemExit("--workers must be >= 1")
    manifests = {
        "casf85": Path(args.casf85_manifest),
        "pb_unseen": Path(args.pb_unseen_manifest),
    }
    cases, provenance = load_samples(manifests, args.sample_per_cohort)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = out_dir / "work"
    work_root.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.jsonl"
    rows = (
        _load_jsonl(results_path)
        if (args.resume or args.aggregate_only)
        else {}
    )
    if args.aggregate_only and not rows:
        raise SystemExit(f"aggregate-only requires existing results: {results_path}")
    pending = [
        case
        for case in cases
        if case["case_id"] not in rows
    ]
    if not args.aggregate_only and pending:
        if not args.resume:
            results_path.write_text("", encoding="utf-8")
        print(
            f"[step8_p1] cases={len(cases)} done={len(rows)} pending={len(pending)} "
            f"workers={args.workers}",
            flush=True,
        )
        context = mp.get_context("spawn")
        started = time.perf_counter()
        completed_now = 0
        with ProcessPoolExecutor(
            max_workers=args.workers,
            mp_context=context,
            initializer=_worker_init,
        ) as executor:
            future_map = {
                executor.submit(
                    process_case,
                    {
                        "case": dict(case),
                        "work_root": str(work_root),
                        "determinism_repeat": bool(args.determinism_repeat),
                    },
                ): case
                for case in pending
            }
            for future in as_completed(future_map):
                case = future_map[future]
                try:
                    row = future.result()
                except Exception as exc:
                    row = {
                        "case_id": case["case_id"],
                        "pdb_id": case["pdb_id"],
                        "cohort": case["cohort"],
                        "status": "failed",
                        "error": f"worker_exception: {type(exc).__name__}: {exc}",
                    }
                with results_path.open("a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(
                            row,
                            allow_nan=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
                    handle.flush()
                rows[case["case_id"]] = row
                completed_now += 1
                if completed_now % 5 == 0 or completed_now == len(pending):
                    elapsed = time.perf_counter() - started
                    rate = completed_now / elapsed if elapsed > 0 else 0.0
                    remaining = len(pending) - completed_now
                    eta = remaining / rate if rate > 0 else 0.0
                    print(
                        f"[step8_p1] done_now={completed_now}/{len(pending)} "
                        f"elapsed={elapsed:.1f}s rate={rate:.2f}/s eta={eta:.0f}s "
                        f"last={case['cohort']}:{case['case_id']}",
                        flush=True,
                    )
    report = build_report(
        cases=cases,
        rows_by_case=rows,
        manifest_provenance=provenance,
        sample_per_cohort=args.sample_per_cohort,
    )
    report_path = Path(args.report_out)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    markdown_path = Path(args.markdown_out)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    try:
        import shutil
        shutil.rmtree(work_root, ignore_errors=True)
    except Exception:
        pass
    pooled = report["pooled"]
    print(
        f"[step8_p1] report={report_path} markdown={markdown_path} "
        f"cases={pooled['n_cases']} ok={pooled['n_ok']} "
        f"PB_valid={pooled['baseline_pb_chem_valid']}->{pooled['after_pb_chem_valid']} "
        f"regressions={pooled['pb_chem_valid_regressions']} "
        f"accepted/rejected={pooled['post_relax']['accepted_count']}/"
        f"{pooled['post_relax']['rejected_count']} "
        f"rejected_chemistry={pooled['post_relax']['rejected_chemistry_count']} "
        f"deterministic={pooled['deterministic_repeat_cases']}/{pooled['n_ok']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
