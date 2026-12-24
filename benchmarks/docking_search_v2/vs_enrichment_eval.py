#!/usr/bin/env python3
"""Step 7 Track A virtual-screening enrichment evaluation (bounded LIT-PCBA).

Fixed protocol:
  * 5 deterministic LIT-PCBA targets from the coordinator-provided bounded
    subset (/tmp/lit_pcba_subset_400): ESR1_ago, ESR1_ant, MTORC1, PPARG, TP53.
  * All detected actives are kept; decoys are capped deterministically to the
    first N decoys per target in the supplied deterministic ligands.tsv order
    (default N=100; total 316 actives + 500 decoys = 816 compounds).
  * Each SMILES is prepared once with ``prepare_ligand_from_smiles``
    (ph74_heuristic, pH 7.4, seed 2026); both engines consume identical
    prepared SDFs and identical receptor/pocket boxes.
  * Betelgeuze: flagship v2 + ILS + r35 fast screening budget
    (e=4, n_polish=8, mc_steps=0, grid=0.30, refine=False, top_k=1,
    max_conformers=1, thread_count=1, R2/R3 enabled). Score = top-1
    rescorer_r3_score (fallback raw top-1 score); lower is better.
  * smina: scratch smina.static --scoring vina --exhaustiveness 4
    --num_modes 1 --seed 7 --cpu 4, 6 parallel workers; top-1 affinity score.
  * Metrics: EF1%, EF5%, BEDROC (alpha=80.5), ROC-AUC, PR-AUC (average
    precision), mean seconds/ligand, active/decoy counts; per-target + pooled.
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
import re
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any, Mapping, Sequence


SCHEMA_ID = "betelgeuze.step7_vs_enrichment_report/1.0.0"
PROTOCOL_ID = "step7-track-a-lit-pcba-bounded-vs/1.0.0"
DEFAULT_SUBSET_ROOT = "/tmp/lit_pcba_subset_400"
DEFAULT_PREP_CACHE = "/tmp/lit_pcba_subset_400/_prepared"
DEFAULT_OUT_DIR = "/tmp/lit_pcba_vs_enrichment"
DEFAULT_SMINA_BIN = (
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/smina.static"
)
DEFAULT_REPORT_PATH = "benchmarks/docking_search_v2/evidence/vs_enrichment_report.json"
DEFAULT_MARKDOWN_PATH = "benchmarks/docking_search_v2/evidence/vs_enrichment_report.md"
LIT_PCBA_ARCHIVE_PATH = (
    "data/public_benchmarks/lit_pcba/LIT_PCBA_AVE_docked_released.tar.xz"
)
LIT_PCBA_LABELS_PATH = "data/public_benchmarks/lit_pcba/lit_pcba_source_labels.csv"
TARGET_ORDER = ("ESR1_ago", "ESR1_ant", "MTORC1", "PPARG", "TP53")
BEDROC_ALPHA = 80.5
BG_PIPELINE_CONFIG = {
    "top_k": 1,
    "refine": False,
    "max_conformers": 1,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 4,
    "ils_mc_steps": 0,
    "ils_n_polish": 8,
    "ils_thread_count": 1,
    "ils_grid_spacing": 0.30,
    "rescorer_r2_enabled": True,
    "rescorer_r2_model": "default",
    "rescorer_r3_model": "r35",
}
PREP_POLICY = "ph74_heuristic"
PREP_PH = 7.4
PREP_SEED = 2026
SMINA_EXHAUSTIVENESS = 4
SMINA_NUM_MODES = 1
SMINA_SEED = 7
SMINA_CPU = 4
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


def _as_bool_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes"}


def load_target_subset(
    subset_root: str | Path,
    *,
    decoys_per_target: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    root = Path(subset_root)
    if not root.is_dir():
        raise FileNotFoundError(f"subset root not found: {root}")
    if decoys_per_target < 0:
        raise ValueError("decoys_per_target must be >= 0")
    cases: list[dict[str, Any]] = []
    target_provenance: dict[str, Any] = {}
    seen: set[tuple[str, str]] = set()
    for target in TARGET_ORDER:
        target_dir = root / target
        ligand_path = target_dir / "ligands.tsv"
        receptor_path = target_dir / "receptor.pdb"
        pocket_path = target_dir / "pocket.json"
        for path in (ligand_path, receptor_path, pocket_path):
            if not path.is_file():
                raise FileNotFoundError(f"missing {target} file: {path}")
        with ligand_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            required = {"ligand_id", "smiles", "is_binder"}
            if reader.fieldnames is None or not required.issubset(reader.fieldnames):
                raise ValueError(
                    f"{ligand_path} must have columns {sorted(required)}"
                )
            rows = list(reader)
        all_actives = [
            row for row in rows if _as_bool_flag(row.get("is_binder"))
        ]
        all_decoys = [
            row for row in rows if not _as_bool_flag(row.get("is_binder"))
        ]
        selected_decoys = all_decoys[:decoys_per_target]
        selected_rows = all_actives + selected_decoys
        pocket = json.loads(pocket_path.read_text(encoding="utf-8"))
        target_provenance[target] = {
            "ligands_tsv": str(ligand_path),
            "ligands_tsv_sha256": sha256_file(ligand_path),
            "receptor_pdb": str(receptor_path),
            "receptor_pdb_sha256": sha256_file(receptor_path),
            "pocket_json": str(pocket_path),
            "pocket_json_sha256": sha256_file(pocket_path),
            "pocket": pocket,
            "all_actives_in_file": len(all_actives),
            "all_decoys_in_file": len(all_decoys),
            "selected_actives": len(all_actives),
            "selected_decoys": len(selected_decoys),
            "total_selected": len(selected_rows),
            "decoy_selection_rule": (
                f"first {decoys_per_target} decoys in provided "
                "deterministic ligands.tsv order (actives all retained)"
            ),
        }
        for row in selected_rows:
            ligand_id = str(row["ligand_id"]).strip()
            if not ligand_id:
                raise ValueError(f"empty ligand_id in {ligand_path}")
            key = (target, ligand_id)
            if key in seen:
                raise ValueError(f"duplicate ligand_id in {target}: {ligand_id}")
            seen.add(key)
            cases.append(
                {
                    "target": target,
                    "ligand_id": ligand_id,
                    "smiles": str(row["smiles"]).strip(),
                    "is_binder": _as_bool_flag(row.get("is_binder")),
                    "receptor_pdb": str(receptor_path),
                    "pocket": {
                        "center": [float(v) for v in pocket["center"]],
                        "size": [float(v) for v in pocket["size"]],
                    },
                }
            )
    summary = {
        "subset_root": str(root),
        "decoys_per_target": int(decoys_per_target),
        "selected_compounds_total": len(cases),
        "selected_actives_total": sum(1 for case in cases if case["is_binder"]),
        "selected_decoys_total": sum(1 for case in cases if not case["is_binder"]),
        "selection_rule": (
            "all detected actives retained; deterministic first "
            f"{decoys_per_target} decoys per target in provided ligands.tsv order"
        ),
        "prevalence_inflation_warning": (
            "Decoys are capped on the coordinator-provided bounded subset, so "
            "active prevalence is inflated relative to full LIT-PCBA; absolute "
            "EF values are conditional on this bounded subset and are not "
            "comparable to full-library LIT-PCBA metrics."
        ),
        "source_archive": LIT_PCBA_ARCHIVE_PATH,
        "source_labels": LIT_PCBA_LABELS_PATH,
        "targets": target_provenance,
    }
    return cases, summary


# ---------------------------------------------------------------------------
# Pure metrics (unit-testable without RDKit/pipeline/subprocess)
# ---------------------------------------------------------------------------

def rank_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    score_key: str = "score",
    id_key: str = "ligand_id",
) -> list[Mapping[str, Any]]:
    """Sort best-first; missing/non-finite scores are ranked last deterministically."""

    def sort_key(row: Mapping[str, Any]) -> tuple[Any, ...]:
        raw = row.get(score_key)
        valid_score = isinstance(raw, (int, float)) and math.isfinite(float(raw))
        return (
            0 if valid_score else 1,
            float(raw) if valid_score else 0.0,
            str(row.get(id_key, "")),
        )

    return sorted(rows, key=sort_key)


def enrichment_factor(
    ranked: Sequence[Mapping[str, Any]],
    fraction: float,
    *,
    active_key: str = "is_binder",
) -> float:
    n_total = len(ranked)
    n_active = sum(1 for row in ranked if bool(row.get(active_key)))
    if n_total == 0 or n_active == 0:
        return 0.0
    if not (0.0 < fraction <= 1.0):
        raise ValueError("fraction must be in (0, 1]")
    top_n = max(1, int(math.ceil(n_total * fraction)))
    hits = sum(1 for row in ranked[:top_n] if bool(row.get(active_key)))
    active_rate = hits / float(top_n)
    baseline_rate = n_active / float(n_total)
    return float(active_rate / baseline_rate)


def roc_auc(
    ranked: Sequence[Mapping[str, Any]],
    *,
    active_key: str = "is_binder",
) -> float:
    n_total = len(ranked)
    n_active = sum(1 for row in ranked if bool(row.get(active_key)))
    n_inactive = n_total - n_active
    if n_total == 0 or n_active == 0:
        return 0.0
    if n_inactive == 0:
        return 1.0
    active_rank_sum = 0.0
    for index, row in enumerate(ranked, start=1):
        if bool(row.get(active_key)):
            active_rank_sum += float(index)
    auc = (
        n_active * n_inactive
        + n_active * (n_active + 1) / 2.0
        - active_rank_sum
    ) / float(n_active * n_inactive)
    return float(max(0.0, min(1.0, auc)))


def pr_auc_average_precision(
    ranked: Sequence[Mapping[str, Any]],
    *,
    active_key: str = "is_binder",
) -> float:
    n_active = sum(1 for row in ranked if bool(row.get(active_key)))
    if n_active == 0:
        return 0.0
    hits = 0
    precision_sum = 0.0
    for index, row in enumerate(ranked, start=1):
        if bool(row.get(active_key)):
            hits += 1
            precision_sum += hits / float(index)
    return float(precision_sum / n_active)


def bedroc(
    ranked: Sequence[Mapping[str, Any]],
    *,
    alpha: float = BEDROC_ALPHA,
    active_key: str = "is_binder",
) -> float:
    n_total = len(ranked)
    n_active = sum(1 for row in ranked if bool(row.get(active_key)))
    if n_total == 0 or n_active == 0:
        return 0.0
    if n_active == n_total:
        return 1.0
    if alpha <= 0.0:
        raise ValueError("alpha must be > 0")
    denominator = (1.0 / n_total) * (
        (1.0 - math.exp(-alpha))
        / (math.exp(alpha / n_total) - 1.0)
    )
    weighted_sum = 0.0
    for index, row in enumerate(ranked):
        if bool(row.get(active_key)):
            weighted_sum += math.exp((-alpha * (index + 1)) / n_total)
    rie = weighted_sum / (n_active * denominator)
    ratio = n_active / float(n_total)
    rie_max = (1.0 - math.exp(-alpha * ratio)) / (
        ratio * (1.0 - math.exp(-alpha))
    )
    rie_min = (1.0 - math.exp(alpha * ratio)) / (
        ratio * (1.0 - math.exp(alpha))
    )
    if rie_max == rie_min:
        return 1.0
    return float((rie - rie_min) / (rie_max - rie_min))


def compute_metrics(
    rows: Sequence[Mapping[str, Any]],
    *,
    score_key: str = "score",
    active_key: str = "is_binder",
    id_key: str = "ligand_id",
) -> dict[str, Any]:
    ranked = rank_rows(rows, score_key=score_key, id_key=id_key)
    n_total = len(ranked)
    n_active = sum(1 for row in ranked if bool(row.get(active_key)))
    n_inactive = n_total - n_active
    scored = [
        row
        for row in ranked
        if isinstance(row.get(score_key), (int, float))
        and math.isfinite(float(row[score_key]))
    ]
    top1 = ranked[0] if ranked else None
    return {
        "n_total": n_total,
        "n_active": n_active,
        "n_inactive": n_inactive,
        "n_scored": len(scored),
        "n_failed_or_unscored": n_total - len(scored),
        "active_prevalence": (
            None if n_total == 0 else n_active / float(n_total)
        ),
        "ef1": enrichment_factor(ranked, 0.01, active_key=active_key),
        "ef5": enrichment_factor(ranked, 0.05, active_key=active_key),
        "bedroc_80_5": bedroc(ranked, alpha=BEDROC_ALPHA, active_key=active_key),
        "roc_auc": roc_auc(ranked, active_key=active_key),
        "pr_auc": pr_auc_average_precision(ranked, active_key=active_key),
        "top1_ligand_id": None if top1 is None else top1.get(id_key),
        "top1_score": (
            None
            if top1 is None
            or not isinstance(top1.get(score_key), (int, float))
            else float(top1[score_key])
        ),
        "top1_is_binder": (
            False if top1 is None else bool(top1.get(active_key))
        ),
    }


def _timing_summary(values: Sequence[float]) -> dict[str, Any]:
    numbers = [float(v) for v in values if isinstance(v, (int, float)) and math.isfinite(float(v))]
    if not numbers:
        return {"n": 0, "mean": None, "median": None, "max": None, "sum": 0.0}
    return {
        "n": len(numbers),
        "mean": float(statistics.fmean(numbers)),
        "median": float(statistics.median(numbers)),
        "max": float(max(numbers)),
        "sum": float(sum(numbers)),
    }


# ---------------------------------------------------------------------------
# Parallel workers (lazy imports; zero torch)
# ---------------------------------------------------------------------------

def _prep_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    from betelgeuze_engine_v2.io.smiles_prep import prepare_ligand_from_smiles
    result = prepare_ligand_from_smiles(
        task["smiles"],
        ph=PREP_PH,
        protonation_policy=PREP_POLICY,
        seed=PREP_SEED,
    )
    record = {
        "target": task["target"],
        "ligand_id": task["ligand_id"],
        "status": result["status"],
        "error_code": result.get("error_code"),
        "error": result.get("error"),
        "prepared_smiles": result.get("prepared_smiles"),
        "canonical_smiles": result.get("canonical_smiles"),
        "formal_charge": result.get("formal_charge"),
        "stereochemistry_status": result.get("stereochemistry_status"),
        "fingerprint_sha256": result.get("fingerprint_sha256"),
        "sdf_path": None,
    }
    if result["status"] == "ok":
        out_path = Path(task["sdf_path"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(result["sdf_text"], encoding="utf-8")
        record["sdf_path"] = str(out_path)
    return record


def _bg_init() -> None:
    for key in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "RAYON_NUM_THREADS",
    ):
        os.environ[key] = "1"


def _bg_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    import numpy as np
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    started = time.perf_counter()
    out_root = Path(task["work_root"])
    out_root.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(
            prefix=f"bg_{task['target']}_{task['ligand_id']}_",
            dir=str(out_root),
        ) as temp_dir:
            result = run_docking_pipeline(
                task["receptor_pdb"],
                task["sdf_path"],
                Path(temp_dir) / "out",
                pocket=task["pocket"],
                scorer_v2_config=ScorerV2Config(),
                **BG_PIPELINE_CONFIG,
            )
            wall = time.perf_counter() - started
            if result.get("status") != "ok":
                return {
                    "target": task["target"],
                    "ligand_id": task["ligand_id"],
                    "status": "failed",
                    "error": str(result.get("error")),
                    "score": None,
                    "score_v2": None,
                    "wall_sec": float(wall),
                }
            ranking = list(result.get("ranking", []))
            if not ranking:
                return {
                    "target": task["target"],
                    "ligand_id": task["ligand_id"],
                    "status": "failed",
                    "error": "empty ranking",
                    "score": None,
                    "score_v2": None,
                    "wall_sec": float(wall),
                }
            top = ranking[0]
            score_v2 = top.get("score")
            score_r3 = top.get("rescorer_r3_score")
            score = (
                float(score_r3)
                if isinstance(score_r3, (int, float))
                and math.isfinite(float(score_r3))
                else float(score_v2)
            )
            return {
                "target": task["target"],
                "ligand_id": task["ligand_id"],
                "status": "ok",
                "error": None,
                "score": float(score),
                "score_v2": (
                    None
                    if not isinstance(score_v2, (int, float))
                    else float(score_v2)
                ),
                "score_r3": (
                    None
                    if not isinstance(score_r3, (int, float))
                    else float(score_r3)
                ),
                "candidate_id": top.get("candidate_id"),
                "wall_sec": float(wall),
            }
    except Exception as exc:
        return {
            "target": task["target"],
            "ligand_id": task["ligand_id"],
            "status": "failed",
            "error": f"{type(exc).__name__}: {exc}",
            "score": None,
            "score_v2": None,
            "wall_sec": float(time.perf_counter() - started),
        }


_SMINA_AFFINITY_RE = re.compile(
    r"(?m)^\s*1\s+(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s+"
)


def _smina_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    work_root = Path(task["work_root"])
    work_root.mkdir(parents=True, exist_ok=True)
    pocket = task["pocket"]
    with tempfile.TemporaryDirectory(
        prefix=f"smina_{task['target']}_{task['ligand_id']}_",
        dir=str(work_root),
    ) as temp_dir:
        out_sdf = Path(temp_dir) / "smina_out.sdf"
        cmd = [
            str(task["smina_bin"]),
            "-r",
            str(task["receptor_pdb"]),
            "-l",
            str(task["sdf_path"]),
            "--center_x",
            f"{float(pocket['center'][0]):.4f}",
            "--center_y",
            f"{float(pocket['center'][1]):.4f}",
            "--center_z",
            f"{float(pocket['center'][2]):.4f}",
            "--size_x",
            f"{float(pocket['size'][0]):.4f}",
            "--size_y",
            f"{float(pocket['size'][1]):.4f}",
            "--size_z",
            f"{float(pocket['size'][2]):.4f}",
            "--scoring",
            "vina",
            "--exhaustiveness",
            str(SMINA_EXHAUSTIVENESS),
            "--num_modes",
            str(SMINA_NUM_MODES),
            "--seed",
            str(SMINA_SEED),
            "--cpu",
            str(SMINA_CPU),
            "-o",
            str(out_sdf),
        ]
        env = dict(os.environ)
        env["OMP_NUM_THREADS"] = str(SMINA_CPU)
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
            )
        except subprocess.TimeoutExpired:
            return {
                "target": task["target"],
                "ligand_id": task["ligand_id"],
                "status": "timeout",
                "error": "smina timeout",
                "score": None,
                "wall_sec": float(time.perf_counter() - started),
            }
        wall = time.perf_counter() - started
        if proc.returncode != 0 or not out_sdf.is_file():
            return {
                "target": task["target"],
                "ligand_id": task["ligand_id"],
                "status": "failed",
                "error": (
                    f"returncode={proc.returncode}; "
                    f"stderr={proc.stderr[-200:]}"
                ),
                "score": None,
                "wall_sec": float(wall),
            }
        match = _SMINA_AFFINITY_RE.search(proc.stdout)
        if match is None:
            return {
                "target": task["target"],
                "ligand_id": task["ligand_id"],
                "status": "failed",
                "error": "could not parse smina affinity from stdout",
                "score": None,
                "wall_sec": float(wall),
            }
        return {
            "target": task["target"],
            "ligand_id": task["ligand_id"],
            "status": "ok",
            "error": None,
            "score": float(match.group(1)),
            "wall_sec": float(wall),
        }


def _load_jsonl(path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    rows: dict[tuple[str, str], dict[str, Any]] = {}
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
            key = (str(row.get("target")), str(row.get("ligand_id")))
            rows[key] = row
    return rows


def _append_jsonl(path: Path, row: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(row, allow_nan=False, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
        handle.flush()


def _run_parallel_jsonl(
    tasks: Sequence[Mapping[str, Any]],
    worker: Any,
    *,
    workers: int,
    out_path: Path,
    label: str,
    init: Any = None,
    mp_context_name: str = "spawn",
    progress_every: int = 25,
) -> dict[tuple[str, str], dict[str, Any]]:
    existing = _load_jsonl(out_path)
    pending = [
        dict(task)
        for task in tasks
        if (str(task["target"]), str(task["ligand_id"])) not in existing
    ]
    if not pending:
        return existing
    print(
        f"[vs_enrichment] {label}: done={len(existing)} pending={len(pending)} "
        f"workers={workers}",
        flush=True,
    )
    started = time.perf_counter()
    completed_now = 0
    context = mp.get_context(mp_context_name)
    with ProcessPoolExecutor(
        max_workers=workers,
        mp_context=context,
        initializer=init,
    ) as executor:
        future_map = {
            executor.submit(worker, task): task for task in pending
        }
        for future in as_completed(future_map):
            task = future_map[future]
            try:
                row = future.result()
            except Exception as exc:
                row = {
                    "target": task["target"],
                    "ligand_id": task["ligand_id"],
                    "status": "failed",
                    "error": f"worker_exception: {type(exc).__name__}: {exc}",
                    "score": None,
                    "wall_sec": 0.0,
                }
            _append_jsonl(out_path, row)
            existing[(str(row["target"]), str(row["ligand_id"]))] = row
            completed_now += 1
            if completed_now % progress_every == 0 or completed_now == len(pending):
                elapsed = time.perf_counter() - started
                rate = completed_now / elapsed if elapsed > 0 else 0.0
                remaining = len(pending) - completed_now
                eta = remaining / rate if rate > 0 else 0.0
                print(
                    f"[vs_enrichment] {label}: done_now={completed_now}/{len(pending)} "
                    f"total={len(existing)} elapsed={elapsed:.1f}s "
                    f"rate={rate:.2f}/s eta={eta:.0f}s last={task['target']}:{task['ligand_id']}",
                    flush=True,
                )
    return existing


def _engine_target_report(
    cases: Sequence[Mapping[str, Any]],
    results: Mapping[tuple[str, str], Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    by_target: dict[str, dict[str, Any]] = {}
    all_rows: list[dict[str, Any]] = []
    for target in TARGET_ORDER:
        target_cases = [case for case in cases if case["target"] == target]
        rows = []
        for case in target_cases:
            result = results.get((target, case["ligand_id"]), {})
            row = {
                "target": target,
                "ligand_id": case["ligand_id"],
                "is_binder": bool(case["is_binder"]),
                "score": result.get("score"),
                "status": result.get("status", "not_run"),
                "error": result.get("error"),
                "wall_sec": result.get("wall_sec"),
            }
            rows.append(row)
        metrics = compute_metrics(rows)
        status_counts: dict[str, int] = {}
        for row in rows:
            status = str(row["status"])
            status_counts[status] = status_counts.get(status, 0) + 1
        metrics["status_counts"] = dict(sorted(status_counts.items()))
        metrics["mean_wall_sec"] = _timing_summary(
            [row["wall_sec"] for row in rows if row["wall_sec"] is not None]
        )["mean"]
        metrics["wall_sec"] = _timing_summary(
            [row["wall_sec"] for row in rows if row["wall_sec"] is not None]
        )
        metrics["failures"] = [
            {
                "ligand_id": row["ligand_id"],
                "status": row["status"],
                "error": row["error"],
            }
            for row in rows
            if row["status"] != "ok"
        ]
        by_target[target] = metrics
        all_rows.extend(rows)
    pooled = compute_metrics(all_rows)
    status_counts = {}
    for row in all_rows:
        status = str(row["status"])
        status_counts[status] = status_counts.get(status, 0) + 1
    pooled["status_counts"] = dict(sorted(status_counts.items()))
    pooled["mean_wall_sec"] = _timing_summary(
        [row["wall_sec"] for row in all_rows if row["wall_sec"] is not None]
    )["mean"]
    pooled["wall_sec"] = _timing_summary(
        [row["wall_sec"] for row in all_rows if row["wall_sec"] is not None]
    )
    pooled["failures"] = [
        {
            "target": row["target"],
            "ligand_id": row["ligand_id"],
            "status": row["status"],
            "error": row["error"],
        }
        for row in all_rows
        if row["status"] != "ok"
    ]
    return by_target, pooled


def build_report(
    *,
    cases: Sequence[Mapping[str, Any]],
    subset_provenance: Mapping[str, Any],
    prep_results: Mapping[tuple[str, str], Mapping[str, Any]],
    bg_results: Mapping[tuple[str, str], Mapping[str, Any]],
    smina_results: Mapping[tuple[str, str], Mapping[str, Any]],
    smina_bin: str,
    smina_bin_sha256: str,
    bg_workers: int,
    smina_workers: int,
    prep_cache: str,
) -> dict[str, Any]:
    bg_by_target, bg_pooled = _engine_target_report(cases, bg_results)
    smina_by_target, smina_pooled = _engine_target_report(cases, smina_results)
    prep_ok = sum(1 for value in prep_results.values() if value.get("status") == "ok")
    prep_failures = [
        {
            "target": value.get("target"),
            "ligand_id": value.get("ligand_id"),
            "error_code": value.get("error_code"),
            "error": value.get("error"),
        }
        for value in prep_results.values()
        if value.get("status") != "ok"
    ]
    comparison = {}
    for metric in ("ef1", "ef5", "bedroc_80_5", "roc_auc", "pr_auc"):
        bg_value = bg_pooled.get(metric)
        smina_value = smina_pooled.get(metric)
        comparison[metric] = {
            "betelgeuze": bg_value,
            "smina": smina_value,
            "delta_betelgeuze_minus_smina": (
                None
                if bg_value is None or smina_value is None
                else float(bg_value - smina_value)
            ),
        }
    return {
        "schema_id": SCHEMA_ID,
        "protocol_id": PROTOCOL_ID,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        **CLAIM_FLAGS,
        "claim_boundary": (
            "Bounded virtual-screening enrichment diagnostic only. It is not "
            "a full LIT-PCBA benchmark, not a prospective validation, and not "
            "evidence of calibrated affinity or product qualification. All "
            "claim flags remain False."
        ),
        "data_provenance": dict(subset_provenance),
        "preparation": {
            "function": "betelgeuze_engine_v2.io.smiles_prep.prepare_ligand_from_smiles",
            "protonation_policy": PREP_POLICY,
            "ph": PREP_PH,
            "seed": PREP_SEED,
            "prepared_ok": prep_ok,
            "prepared_failed": len(prep_failures),
            "prepared_total": len(cases),
            "prep_cache_dir": str(prep_cache),
            "failures": prep_failures,
            "sdf_format": "pure V2000 molfile ending M  END + $$$$ (no SD fields)",
            "pka_approximation_note": (
                "uncalibrated heuristic SMARTS approximation, not validated "
                "pKa/free-energy prediction"
            ),
        },
        "engines": {
            "betelgeuze": {
                "name": "betelgeuze_v2_ils_r35",
                "pipeline_config": dict(BG_PIPELINE_CONFIG),
                "scorer_v2_config": "ScorerV2Config() defaults",
                "score_definition": (
                    "top-1 ranked pose rescorer_r3_score (fallback raw score); "
                    "lower is better"
                ),
                "workers": int(bg_workers),
                "threads_per_worker": 1,
                "score_source": "top-1 product ranking (flagship v2+ils+r35)",
            },
            "smina": {
                "name": "smina_static_vina",
                "binary_path": str(smina_bin),
                "binary_sha256": str(smina_bin_sha256),
                "argv_protocol": (
                    "smina.static -r receptor.pdb -l prepared.sdf "
                    "--center_x/y/z pocket.center --size_x/y/z pocket.size "
                    "--scoring vina --exhaustiveness 4 --num_modes 1 "
                    "--seed 7 --cpu 4 -o out.sdf"
                ),
                "exhaustiveness": SMINA_EXHAUSTIVENESS,
                "num_modes": SMINA_NUM_MODES,
                "seed": SMINA_SEED,
                "cpu_per_worker": SMINA_CPU,
                "workers": int(smina_workers),
                "score_definition": "top-1 smina Vina affinity (kcal/mol); lower is better",
            },
        },
        "targets": {
            target: {
                "n_selected": bg_by_target[target]["n_total"],
                "n_actives": bg_by_target[target]["n_active"],
                "n_decoys": bg_by_target[target]["n_inactive"],
                "betelgeuze": bg_by_target[target],
                "smina": smina_by_target[target],
            }
            for target in TARGET_ORDER
        },
        "pooled": {
            "n_selected": bg_pooled["n_total"],
            "n_actives": bg_pooled["n_active"],
            "n_decoys": bg_pooled["n_inactive"],
            "betelgeuze": bg_pooled,
            "smina": smina_pooled,
            "comparison": comparison,
        },
        "honest_limitations": [
            "Bounded subset only: decoys are deterministically capped on the coordinator-provided subset_400 files; all detected actives retained; prevalence is inflated relative to full LIT-PCBA, so absolute EF values are conditional and not comparable to full-library LIT-PCBA results.",
            "Fast screening budget for both engines: Betelgeuze uses e=4/p=8, refine=False, top_k=1, max_conformers=1, single thread per worker, R2/R3 enabled; smina uses exhaustiveness=4/num_modes=1/seed=7/cpu=4. These are not the sealed e16/p32 or smina exh8/modes9 configurations used in published redocking tables.",
            "Only 5 deterministic targets (ESR1_ago, ESR1_ant, MTORC1, PPARG, TP53) from the bounded local subset; not the full LIT-PCBA 15-target benchmark.",
            "Identical prepared SDFs (same pH 7.4 heuristic, deterministic ETKDGv3/MMFF94s) and identical receptor/pocket boxes are used by both engines; preparation failures (if any) count as unscored ranked-last rows.",
            "Pooled metrics concatenate raw top-1 scores across targets; raw scores may not be calibrated across targets, so per-target tables are the primary diagnostic. Uncalibrated research prototype; claim_safe/calibrated/scientifically_validated all false.",
            "PR-AUC is reported as average precision (step integral); ties are broken deterministically by ligand_id; EF uses ceil(N*1%)/ceil(N*5%) with a minimum of one compound.",
        ],
    }


def _markdown_report(report: Mapping[str, Any]) -> str:
    targets = report["targets"]
    lines = [
        "# Step 7 Track A — Bounded LIT-PCBA VS Enrichment Diagnostic",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: "
        f"{report['claim_safe']} / {report['calibrated']} / "
        f"{report['scientifically_validated']}",
        f"- **protocol**: `{report['protocol_id']}`; "
        f"selected compounds: {report['data_provenance']['selected_compounds_total']} "
        f"(actives {report['data_provenance']['selected_actives_total']}, "
        f"decoys {report['data_provenance']['selected_decoys_total']})",
        f"- **selection**: {report['data_provenance']['selection_rule']}",
        "",
        "> Bounded subset warning: decoy cap inflates prevalence versus full "
        "LIT-PCBA; metrics are conditional on this subset and the reduced fast "
        "budget, and are not comparable to sealed e16/p32 or full-library "
        "LIT-PCBA results.",
        "",
        "## Engine protocol",
        "",
        f"- Betelgeuze: `{json.dumps(report['engines']['betelgeuze']['pipeline_config'], sort_keys=True)}`; "
        "score = top-1 `rescorer_r3_score` (lower better).",
        "- smina: `"
        + report["engines"]["smina"]["argv_protocol"]
        + "`; score = top-1 Vina affinity (lower better).",
        "",
        "## Per-target enrichment",
        "",
        "| Target | Actives/Decoys | Engine | EF1% | EF5% | BEDROC(80.5) | ROC-AUC | PR-AUC | mean s/ligand | ok/failed |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for target in TARGET_ORDER:
        entry = targets[target]
        for engine_name in ("betelgeuze", "smina"):
            metrics = entry[engine_name]
            status_counts = metrics.get("status_counts", {})
            lines.append(
                f"| {target} | {entry['n_actives']}/{entry['n_decoys']} | "
                f"{engine_name} | {metrics['ef1']:.3f} | {metrics['ef5']:.3f} | "
                f"{metrics['bedroc_80_5']:.3f} | {metrics['roc_auc']:.3f} | "
                f"{metrics['pr_auc']:.3f} | "
                f"{metrics['mean_wall_sec'] if metrics['mean_wall_sec'] is not None else float('nan'):.3f} | "
                f"{status_counts.get('ok', 0)}/{metrics['n_total'] - status_counts.get('ok', 0)} |"
            )
    pooled = report["pooled"]
    lines.extend(
        [
            "",
            "## Pooled (raw-score concatenation; diagnostic only)",
            "",
            "| Engine | N | Actives/Decoys | EF1% | EF5% | BEDROC(80.5) | ROC-AUC | PR-AUC | mean s/ligand | ok/failed |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for engine_name in ("betelgeuze", "smina"):
        metrics = pooled[engine_name]
        status_counts = metrics.get("status_counts", {})
        lines.append(
            f"| {engine_name} | {pooled['n_selected']} | "
            f"{pooled['n_actives']}/{pooled['n_decoys']} | "
            f"{metrics['ef1']:.3f} | {metrics['ef5']:.3f} | "
            f"{metrics['bedroc_80_5']:.3f} | {metrics['roc_auc']:.3f} | "
            f"{metrics['pr_auc']:.3f} | "
            f"{metrics['mean_wall_sec'] if metrics['mean_wall_sec'] is not None else float('nan'):.3f} | "
            f"{status_counts.get('ok', 0)}/{metrics['n_total'] - status_counts.get('ok', 0)} |"
        )
    lines.extend(
        [
            "",
            "## Honest limitations",
            "",
        ]
    )
    for item in report.get("honest_limitations", []):
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bounded LIT-PCBA Track A VS enrichment evaluation."
    )
    parser.add_argument("--subset-root", default=DEFAULT_SUBSET_ROOT)
    parser.add_argument("--decoys-per-target", type=int, default=100)
    parser.add_argument("--prep-cache", default=DEFAULT_PREP_CACHE)
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    parser.add_argument("--report-out", default=DEFAULT_REPORT_PATH)
    parser.add_argument("--markdown-out", default=DEFAULT_MARKDOWN_PATH)
    parser.add_argument("--smina-bin", default=DEFAULT_SMINA_BIN)
    parser.add_argument("--bg-workers", type=int, default=20)
    parser.add_argument("--smina-workers", type=int, default=6)
    parser.add_argument("--prep-workers", type=int, default=20)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--aggregate-only", action="store_true")
    parser.add_argument("--max-ligands", type=int, default=0)
    args = parser.parse_args(argv)
    if args.bg_workers < 1 or args.smina_workers < 1 or args.prep_workers < 1:
        raise SystemExit("worker counts must be >= 1")
    cases, subset_provenance = load_target_subset(
        args.subset_root, decoys_per_target=args.decoys_per_target
    )
    if args.max_ligands > 0:
        cases = cases[: args.max_ligands]
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    prep_cache = Path(args.prep_cache)
    prep_cache.mkdir(parents=True, exist_ok=True)
    work_root = out_dir / "work"
    work_root.mkdir(parents=True, exist_ok=True)
    prep_results_path = out_dir / "prep_results.jsonl"
    bg_results_path = out_dir / "bg_results.jsonl"
    smina_results_path = out_dir / "smina_results.jsonl"
    # Preparation.
    prep_tasks = []
    for case in cases:
        ligand_safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", case["ligand_id"])
        prep_tasks.append(
            {
                "target": case["target"],
                "ligand_id": case["ligand_id"],
                "smiles": case["smiles"],
                "sdf_path": str(
                    prep_cache / case["target"] / f"{ligand_safe}.sdf"
                ),
            }
        )
    if args.aggregate_only:
        prep_results = _load_jsonl(prep_results_path)
        bg_results = _load_jsonl(bg_results_path)
        smina_results = _load_jsonl(smina_results_path)
    else:
        if not args.resume and prep_results_path.exists():
            prep_results_path.unlink()
        prep_results = _run_parallel_jsonl(
            prep_tasks,
            _prep_worker,
            workers=args.prep_workers,
            out_path=prep_results_path,
            label="prep",
            progress_every=100,
        )
        bg_tasks = []
        for case in cases:
            prep = prep_results.get((case["target"], case["ligand_id"]))
            if not isinstance(prep, Mapping) or prep.get("status") != "ok":
                continue
            bg_tasks.append(
                {
                    "target": case["target"],
                    "ligand_id": case["ligand_id"],
                    "receptor_pdb": case["receptor_pdb"],
                    "pocket": case["pocket"],
                    "sdf_path": prep["sdf_path"],
                    "work_root": str(work_root),
                }
            )
        if not args.resume and bg_results_path.exists():
            bg_results_path.unlink()
        bg_results = _run_parallel_jsonl(
            bg_tasks,
            _bg_worker,
            workers=args.bg_workers,
            out_path=bg_results_path,
            label="betelgeuze",
            init=_bg_init,
            progress_every=25,
        )
        smina_bin = Path(args.smina_bin)
        if not smina_bin.is_file():
            raise FileNotFoundError(f"smina binary not found: {smina_bin}")
        smina_tasks = []
        for case in cases:
            prep = prep_results.get((case["target"], case["ligand_id"]))
            if not isinstance(prep, Mapping) or prep.get("status") != "ok":
                continue
            smina_tasks.append(
                {
                    "target": case["target"],
                    "ligand_id": case["ligand_id"],
                    "receptor_pdb": case["receptor_pdb"],
                    "pocket": case["pocket"],
                    "sdf_path": prep["sdf_path"],
                    "smina_bin": str(smina_bin),
                    "work_root": str(work_root),
                }
            )
        if not args.resume and smina_results_path.exists():
            smina_results_path.unlink()
        smina_results = _run_parallel_jsonl(
            smina_tasks,
            _smina_worker,
            workers=args.smina_workers,
            out_path=smina_results_path,
            label="smina",
            progress_every=25,
        )
    smina_bin = Path(args.smina_bin)
    smina_sha = sha256_file(smina_bin) if smina_bin.is_file() else None
    report = build_report(
        cases=cases,
        subset_provenance=subset_provenance,
        prep_results=prep_results,
        bg_results=bg_results,
        smina_results=smina_results,
        smina_bin=str(smina_bin),
        smina_bin_sha256=str(smina_sha),
        bg_workers=args.bg_workers,
        smina_workers=args.smina_workers,
        prep_cache=str(prep_cache),
    )
    report_path = Path(args.report_out)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    markdown_path = Path(args.markdown_out)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(_markdown_report(report), encoding="utf-8")
    print(
        f"[vs_enrichment] report={report_path} markdown={markdown_path} "
        f"n={report['data_provenance']['selected_compounds_total']} "
        f"BG EF1={report['pooled']['betelgeuze']['ef1']:.3f} "
        f"smina EF1={report['pooled']['smina']['ef1']:.3f}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
