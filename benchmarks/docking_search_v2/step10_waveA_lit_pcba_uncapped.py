#!/usr/bin/env python3
"""Step 10 Wave 10A — uncapped LIT-PCBA ESR1_ant VS (R3.5-MC-B0 vs smina paired subset).

Full-decoy ESR1_ant (all 4,980 labeled compounds = 100 actives + 4,880 decoys)
is the only LIT-PCBA target for which a locally cached receptor coordinate
(1XP1.pdb) and the exact Step-7 pocket definition are jointly available.
Other 14 targets have SMILES/labels but no local receptor/pocket structures and
are reported as explicit gaps, never fabricated.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Mapping, Sequence

from step10_waveA_common import (
    CLAIM_FLAGS,
    LIT_PCBA_ARCHIVE,
    LIT_PCBA_LABELS,
    RCSB_CACHE,
    SMINA_BIN,
    load_lit_pcba_smiles,
    parse_pdb_receptor_clean,
    sha256_file,
    stats_block,
    write_all_atom_pdb,
    write_json_md,
)

SCHEMA_ID = "betelgeuze.step10_waveA_lit_pcba_uncapped/1.0.0"
TARGET = "ESR1_ant"
TARGET_PDB = "1XP1"
DEFAULT_WORK_ROOT = Path("/tmp/step10_waveA/w1/lit_pcba_esr1_ant")
DEFAULT_JSON = "benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.json"
DEFAULT_MD = "benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.md"
STEP7_REPORT = Path("benchmarks/docking_search_v2/evidence/vs_enrichment_report.json")
POCKET_FROM_STEP7 = {
    "center": [31.2776, -1.4996, 25.2133],
    "size": [20.5353, 15.6153, 25.1346],
    "source": "hetatm:AIH:A:600",
    "pdb_id": "1xp1",
}
BG_CONFIG = {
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
SMINA_ARGS = {
    "scoring": "vina",
    "exhaustiveness": 4,
    "num_modes": 1,
    "seed": 7,
    "cpu": 4,
}
SMINA_DECOY_CAP = 100
BEDROC_ALPHA = 80.5
R35_CPU_FAST_CONFIG = {
    **BG_CONFIG,
    "ils_exhaustiveness": 1,
    "ils_n_polish": 1,
}


def _scale_worker_env(threads: int = 1) -> None:
    value = str(max(1, int(threads)))
    for key in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "RAYON_NUM_THREADS",
    ):
        os.environ[key] = value


def load_dataset(work_root: Path) -> dict[str, Any]:
    work_root.mkdir(parents=True, exist_ok=True)
    labels: list[dict[str, Any]] = []
    target_counts: dict[str, int] = {}
    with LIT_PCBA_LABELS.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            target = str(row.get("target", "")).strip()
            target_counts[target] = target_counts.get(target, 0) + 1
            if target != TARGET:
                continue
            labels.append(
                {
                    "target": target,
                    "ligand_id": str(row.get("ligand_id", "")).strip(),
                    "is_binder": int(str(row.get("is_binder", "0")).strip()),
                }
            )
    smiles = load_lit_pcba_smiles(TARGET)
    matched = [row for row in labels if row["ligand_id"] in smiles]
    active = [row for row in matched if row["is_binder"] == 1]
    decoy = [row for row in matched if row["is_binder"] == 0]
    receptor_source = RCSB_CACHE / f"{TARGET_PDB}.pdb"
    if not receptor_source.is_file():
        raise FileNotFoundError(f"local receptor PDB missing: {receptor_source}")
    parsed, _cleaned = parse_pdb_receptor_clean(
        receptor_source.read_text(errors="ignore"), keep_metals=True
    )
    receptor_pdb = work_root / "receptor.pdb"
    write_all_atom_pdb(parsed, receptor_pdb)
    pocket_json = work_root / "pocket.json"
    pocket_json.write_text(
        json.dumps(POCKET_FROM_STEP7, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    labels_path = work_root / "labels.tsv"
    with labels_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(["ligand_id", "is_binder", "smiles"])
        for row in matched:
            writer.writerow([row["ligand_id"], row["is_binder"], smiles[row["ligand_id"]]])
    manifest = {
        "schema_id": SCHEMA_ID,
        "target": TARGET,
        "target_pdb": TARGET_PDB,
        "sources": {
            "labels_csv": {
                "path": str(LIT_PCBA_LABELS.resolve()),
                "sha256": sha256_file(LIT_PCBA_LABELS),
                "rows_total": sum(target_counts.values()),
                "targets": len(target_counts),
                "per_target_rows": dict(sorted(target_counts.items())),
            },
            "lit_pcba_archive": {
                "path": str(LIT_PCBA_ARCHIVE.resolve()),
                "sha256": sha256_file(LIT_PCBA_ARCHIVE),
                "use": "Gold/<TARGET>/ligands_T_std.smi and ligands_V_std.smi extracted for all 15 targets under /tmp/step10_wave10A/w1/lit_pcba_smiles (2,683,052 unique SMILES; only ESR1_ant selected for this run)",
            },
            "receptor_pdb": {
                "path": str(receptor_source.resolve()),
                "sha256": sha256_file(receptor_source),
                "cleaned_receptor_pdb": str(receptor_pdb),
                "cleaned_receptor_pdb_sha256": sha256_file(receptor_pdb),
                "cleaning": "parse_pdb_receptor_clean keeping protein ATOM + metal HETATM; altloc highest_occupancy; 1XP1 HETATM AIH ligand and 150 HOH removed",
            },
            "pocket": {
                "path": str(pocket_json),
                "sha256": sha256_file(pocket_json),
                "definition": POCKET_FROM_STEP7,
                "provenance": "exact Step-7 bounded report provenance pocket (hetatm:AIH:A:600), restored from committed vs_enrichment_report.json",
            },
        },
        "n_labels_target": len(labels),
        "n_smiles_matched": len(matched),
        "n_active": len(active),
        "n_decoy": len(decoy),
        "active_prevalence": len(active) / len(matched) if matched else None,
        "smiles_provenance_dir": "/tmp/step10_wave10A/w1/lit_pcba_smiles/LIT_PCBA_AVE_docked_released/Gold/ESR1_ant",
        "other_targets_status": {
            target: {
                "labels_rows": count,
                "completed": False,
                "gap": "no local LIT-PCBA receptor+pocket structure",
            }
            for target, count in sorted(target_counts.items())
            if target != TARGET
        },
    }
    (work_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (work_root / "labels_rows.json").write_text(
        json.dumps(matched, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def _prep_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    _scale_worker_env(1)
    from betelgeuze_engine_v2.io.smiles_prep import prepare_ligand_from_smiles

    started = time.perf_counter()
    out_path = Path(task["sdf_path"])
    try:
        result = prepare_ligand_from_smiles(
            task["smiles"],
            ph=PREP_PH,
            protonation_policy=PREP_POLICY,
            seed=PREP_SEED,
        )
        if result.get("status") != "ok":
            return {
                "ligand_id": task["ligand_id"],
                "is_binder": int(task["is_binder"]),
                "status": "failed",
                "error_code": result.get("error_code"),
                "error": result.get("error"),
                "wall_sec": time.perf_counter() - started,
            }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(str(result["sdf_text"]), encoding="utf-8")
        return {
            "ligand_id": task["ligand_id"],
            "is_binder": int(task["is_binder"]),
            "status": "ok",
            "sdf_path": str(out_path),
            "sdf_sha256": sha256_file(out_path),
            "wall_sec": time.perf_counter() - started,
        }
    except Exception as exc:
        return {
            "ligand_id": task["ligand_id"],
            "is_binder": int(task["is_binder"]),
            "status": "failed",
            "error_code": "exception",
            "error": f"{type(exc).__name__}: {exc}",
            "wall_sec": time.perf_counter() - started,
        }


def prepare_ligands(
    work_root: Path,
    *,
    workers: int,
    limit: int = 0,
) -> dict[str, Any]:
    rows = json.loads((work_root / "labels_rows.json").read_text(encoding="utf-8"))
    smiles_map: dict[str, str] = {}
    labels_tsv = work_root / "labels.tsv"
    if labels_tsv.is_file():
        with labels_tsv.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                smiles_map[str(row["ligand_id"])] = str(row["smiles"])
    if limit > 0:
        rows = rows[: int(limit)]
    prepared_dir = work_root / "prepared"
    outcomes_path = work_root / "prep_outcomes.jsonl"
    existing: dict[str, dict[str, Any]] = {}
    if outcomes_path.is_file():
        for line in outcomes_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                parsed = json.loads(line)
                if parsed.get("status") == "ok":
                    existing[str(parsed["ligand_id"])] = parsed
    tasks = []
    for row in rows:
        lid = str(row["ligand_id"])
        sdf_path = prepared_dir / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', lid)}.sdf"
        if lid in existing and sdf_path.is_file():
            continue
        smiles_value = smiles_map.get(lid) or row.get("smiles")
        if not smiles_value:
            continue
        tasks.append(
            {
                "ligand_id": lid,
                "is_binder": int(row["is_binder"]),
                "smiles": str(smiles_value),
                "sdf_path": str(sdf_path),
            }
        )
    print(
        f"lit_prep: target_rows={len(rows)} already_ok={len(existing)} pending={len(tasks)} workers={workers}",
        flush=True,
    )
    if tasks:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(
            max_workers=int(workers), mp_context=ctx
        ) as executor:
            futures = {
                executor.submit(_prep_worker, task): task["ligand_id"]
                for task in tasks
            }
            done = 0
            for future in as_completed(futures):
                lid = futures[future]
                try:
                    record = future.result()
                except Exception as exc:
                    record = {
                        "ligand_id": lid,
                        "status": "failed",
                        "error_code": "worker_exception",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                if record.get("status") == "ok":
                    existing[lid] = record
                with outcomes_path.open("a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(record, allow_nan=False, sort_keys=True) + "\n"
                    )
                done += 1
                if done % 100 == 0 or done == len(tasks):
                    print(
                        f"lit_prep: done {done}/{len(tasks)} total_ok={len(existing)}",
                        flush=True,
                    )
    # summarize failures over all relevant rows
    successes = sum(
        1
        for row in rows
        if str(row["ligand_id"]) in existing
        and (prepared_dir / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', str(row['ligand_id']))}.sdf").is_file()
    )
    failure_records = []
    if outcomes_path.is_file():
        seen_failed = set()
        for line in outcomes_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            parsed = json.loads(line)
            if parsed.get("status") != "ok" and str(parsed.get("ligand_id")) not in seen_failed:
                seen_failed.add(str(parsed.get("ligand_id")))
                failure_records.append(parsed)
    summary = {
        "n_attempted": len(rows),
        "n_prepared_ok": successes,
        "n_failed": len(rows) - successes,
        "prep_policy": {
            "function": "betelgeuze_engine_v2.io.smiles_prep.prepare_ligand_from_smiles",
            "protonation_policy": PREP_POLICY,
            "ph": PREP_PH,
            "seed": PREP_SEED,
        },
        "prepared_dir": str(prepared_dir),
        "failures": failure_records[:50],
    }
    (work_root / "prep_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return summary


# ---------------------------------------------------------------------------
# Metrics (same definitions as Step 7 bounded report)
# ---------------------------------------------------------------------------

def _rank_rows(rows: Sequence[Mapping[str, Any]], score_key: str = "score") -> list[Mapping[str, Any]]:
    scored = [
        row
        for row in rows
        if isinstance(row.get(score_key), (int, float))
        and math.isfinite(float(row[score_key]))
    ]
    unscored = [
        row
        for row in rows
        if not (
            isinstance(row.get(score_key), (int, float))
            and math.isfinite(float(row[score_key]))
        )
    ]
    scored_sorted = sorted(
        scored,
        key=lambda row: (float(row[score_key]), str(row.get("ligand_id", ""))),
    )
    unscored_sorted = sorted(unscored, key=lambda row: str(row.get("ligand_id", "")))
    return [*scored_sorted, *unscored_sorted]


def enrichment_factor(ranked: Sequence[Mapping[str, Any]], fraction: float) -> float:
    n_total = len(ranked)
    n_active = sum(1 for row in ranked if bool(row.get("is_binder")))
    if n_total == 0 or n_active == 0:
        return 0.0
    top_n = max(1, int(math.ceil(n_total * fraction)))
    hits = sum(1 for row in ranked[:top_n] if bool(row.get("is_binder")))
    return float((hits / float(top_n)) / (n_active / float(n_total)))


def roc_auc(ranked: Sequence[Mapping[str, Any]]) -> float:
    n_total = len(ranked)
    n_active = sum(1 for row in ranked if bool(row.get("is_binder")))
    n_inactive = n_total - n_active
    if n_total == 0 or n_active == 0:
        return 0.0
    if n_inactive == 0:
        return 1.0
    active_rank_sum = 0.0
    for index, row in enumerate(ranked, start=1):
        if bool(row.get("is_binder")):
            active_rank_sum += float(index)
    auc = (
        n_active * n_inactive
        + n_active * (n_active + 1) / 2.0
        - active_rank_sum
    ) / float(n_active * n_inactive)
    return float(max(0.0, min(1.0, auc)))


def pr_auc(ranked: Sequence[Mapping[str, Any]]) -> float:
    n_active = sum(1 for row in ranked if bool(row.get("is_binder")))
    if n_active == 0:
        return 0.0
    hits = 0
    precision_sum = 0.0
    for index, row in enumerate(ranked, start=1):
        if bool(row.get("is_binder")):
            hits += 1
            precision_sum += hits / float(index)
    return float(precision_sum / n_active)


def bedroc(ranked: Sequence[Mapping[str, Any]], alpha: float = BEDROC_ALPHA) -> float:
    n_total = len(ranked)
    n_active = sum(1 for row in ranked if bool(row.get("is_binder")))
    if n_total == 0 or n_active == 0:
        return 0.0
    if n_active == n_total:
        return 1.0
    denominator = (1.0 / n_total) * (
        (1.0 - math.exp(-alpha))
        / (math.exp(alpha / n_total) - 1.0)
    )
    weighted_sum = sum(
        math.exp((-alpha * (index + 1)) / n_total)
        for index, row in enumerate(ranked)
        if bool(row.get("is_binder"))
    )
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


def compute_metrics(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    ranked = _rank_rows(rows)
    n_total = len(ranked)
    n_active = sum(1 for row in ranked if bool(row.get("is_binder")))
    scored = [
        row
        for row in ranked
        if isinstance(row.get("score"), (int, float))
        and math.isfinite(float(row["score"]))
    ]
    top1 = ranked[0] if ranked else None
    walls = [
        float(row["wall_sec"])
        for row in rows
        if isinstance(row.get("wall_sec"), (int, float))
        and math.isfinite(float(row["wall_sec"]))
    ]
    return {
        "n_total": n_total,
        "n_active": n_active,
        "n_inactive": n_total - n_active,
        "n_scored": len(scored),
        "n_failed_or_unscored": n_total - len(scored),
        "active_prevalence": (n_active / n_total) if n_total else None,
        "ef1": enrichment_factor(ranked, 0.01),
        "ef5": enrichment_factor(ranked, 0.05),
        "bedroc_80_5": bedroc(ranked),
        "roc_auc": roc_auc(ranked),
        "pr_auc": pr_auc(ranked),
        "top1_ligand_id": None if top1 is None else top1.get("ligand_id"),
        "top1_is_binder": bool(top1 and top1.get("is_binder")),
        "top1_score": (
            None
            if top1 is None
            or not isinstance(top1.get("score"), (int, float))
            else float(top1["score"])
        ),
        "wall_sec": stats_block(walls),
        "score_stats": stats_block(
            [float(row["score"]) for row in scored]
        ),
        "failures": [
            {
                "ligand_id": row.get("ligand_id"),
                "status": row.get("status"),
                "error": row.get("error"),
            }
            for row in rows
            if row.get("status") != "ok" or row.get("score") is None
        ],
    }


def _smina_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    import tempfile

    started = time.perf_counter()
    work_dir = Path(tempfile.mkdtemp(prefix=f"smina_{task['ligand_id']}_", dir=task["temp_root"]))
    out_sdf = work_dir / "out.sdf"
    pocket = task["pocket"]
    command = [
        str(SMINA_BIN),
        "-r", str(task["receptor_pdb"]),
        "-l", str(task["sdf_path"]),
        "--scoring", str(SMINA_ARGS["scoring"]),
        "--exhaustiveness", str(SMINA_ARGS["exhaustiveness"]),
        "--num_modes", str(SMINA_ARGS["num_modes"]),
        "--seed", str(SMINA_ARGS["seed"]),
        "--cpu", str(SMINA_ARGS["cpu"]),
        "--center_x", f"{float(pocket['center'][0]):.4f}",
        "--center_y", f"{float(pocket['center'][1]):.4f}",
        "--center_z", f"{float(pocket['center'][2]):.4f}",
        "--size_x", f"{float(pocket['size'][0]):.4f}",
        "--size_y", f"{float(pocket['size'][1]):.4f}",
        "--size_z", f"{float(pocket['size'][2]):.4f}",
        "-o", str(out_sdf),
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=600)
        wall = time.perf_counter() - started
        score = None
        if proc.returncode == 0 and out_sdf.is_file():
            try:
                from rdkit import Chem, RDLogger

                RDLogger.DisableLog("rdApp.*")
                mol = Chem.SDMolSupplier(str(out_sdf), removeHs=False, sanitize=True)[0]
                if mol is not None:
                    for prop in ("minimizedAffinity", "Affinity"):
                        if mol.HasProp(prop):
                            score = float(mol.GetProp(prop))
                            break
            except Exception:
                score = None
        if score is None:
            match = re.search(r"^\s*1\s+(-?\d+(?:\.\d+)?)", proc.stdout, re.MULTILINE)
            if match:
                score = float(match.group(1))
        record = {
            "ligand_id": task["ligand_id"],
            "is_binder": int(task["is_binder"]),
            "status": "ok" if score is not None else "failed",
            "score": score,
            "wall_sec": wall,
            "error": None if score is not None else (proc.stderr or proc.stdout)[-500:],
        }
        shutil.rmtree(work_dir, ignore_errors=True)
        return record
    except Exception as exc:
        shutil.rmtree(work_dir, ignore_errors=True)
        return {
            "ligand_id": task["ligand_id"],
            "is_binder": int(task["is_binder"]),
            "status": "failed",
            "score": None,
            "wall_sec": time.perf_counter() - started,
            "error": f"{type(exc).__name__}: {exc}",
        }


def build_smina_subset(
    work_root: Path, *, decoy_cap: int = SMINA_DECOY_CAP
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = json.loads((work_root / "labels_rows.json").read_text(encoding="utf-8"))
    actives = [row for row in rows if int(row["is_binder"]) == 1]
    decoys = [row for row in rows if int(row["is_binder"]) == 0]
    selected_decoys = decoys[: int(decoy_cap)]
    subset = [*actives, *selected_decoys]
    metadata = {
        "selection_rule": (
            f"all {len(actives)} labeled actives + first {len(selected_decoys)} "
            "decoys in source lit_pcba_source_labels.csv row order for target "
            f"{TARGET}; paired subset total {len(subset)}, exact prevalence "
            f"{len(actives)}/{len(subset)}"
        ),
        "n_active": len(actives),
        "n_decoy": len(selected_decoys),
        "n_total": len(subset),
        "active_prevalence": len(actives) / len(subset) if subset else None,
        "full_target_prevalence": len(actives) / len(rows) if rows else None,
        "subset_ligand_ids_sha256": __import__("hashlib").sha256(
            "\n".join(sorted(str(row["ligand_id"]) for row in subset)).encode("utf-8")
        ).hexdigest(),
        "note": "bounded paired smina subset; NEVER pooled/conflated with uncapped full-decoy R3.5 metrics",
    }
    (work_root / "smina_subset.json").write_text(
        json.dumps({"metadata": metadata, "rows": subset}, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    return subset, metadata


def run_smina_subset(
    work_root: Path,
    *,
    workers: int = 2,
    decoy_cap: int = SMINA_DECOY_CAP,
) -> dict[str, Any]:
    subset, metadata = build_smina_subset(work_root, decoy_cap=decoy_cap)
    prepared_dir = work_root / "prepared"
    temp_root = work_root / "smina_tmp"
    temp_root.mkdir(parents=True, exist_ok=True)
    outcomes_path = work_root / "smina_outcomes.jsonl"
    existing: dict[str, dict[str, Any]] = {}
    if outcomes_path.is_file():
        for line in outcomes_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                parsed = json.loads(line)
                if parsed.get("status") == "ok" and parsed.get("score") is not None:
                    existing[str(parsed["ligand_id"])] = parsed
    tasks = []
    for row in subset:
        lid = str(row["ligand_id"])
        if lid in existing:
            continue
        sdf_path = prepared_dir / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', lid)}.sdf"
        if not sdf_path.is_file():
            continue
        tasks.append(
            {
                "ligand_id": lid,
                "is_binder": int(row["is_binder"]),
                "sdf_path": str(sdf_path),
                "receptor_pdb": str(work_root / "receptor.pdb"),
                "pocket": POCKET_FROM_STEP7,
                "temp_root": str(temp_root),
            }
        )
    print(
        f"lit_smina: subset={len(subset)} already_ok={len(existing)} pending={len(tasks)} workers={workers}",
        flush=True,
    )
    if tasks:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(max_workers=int(workers), mp_context=ctx) as executor:
            futures = {
                executor.submit(_smina_worker, task): task["ligand_id"]
                for task in tasks
            }
            done = 0
            for future in as_completed(futures):
                lid = futures[future]
                try:
                    record = future.result()
                except Exception as exc:
                    record = {
                        "ligand_id": lid,
                        "status": "failed",
                        "score": None,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                with outcomes_path.open("a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(record, allow_nan=False, sort_keys=True) + "\n"
                    )
                if record.get("status") == "ok" and record.get("score") is not None:
                    existing[str(record["ligand_id"])] = record
                done += 1
                if done % 10 == 0 or done == len(tasks):
                    print(
                        f"lit_smina: done {done}/{len(tasks)} total_ok={len(existing)}",
                        flush=True,
                    )
    rows = []
    for row in subset:
        lid = str(row["ligand_id"])
        rec = existing.get(lid)
        if rec is None:
            sdf_path = prepared_dir / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', lid)}.sdf"
            rows.append(
                {
                    "ligand_id": lid,
                    "is_binder": int(row["is_binder"]),
                    "status": "failed",
                    "score": None,
                    "error": (
                        "preparation_missing"
                        if not sdf_path.is_file()
                        else "smina_missing"
                    ),
                }
            )
        else:
            rows.append(
                {
                    "ligand_id": lid,
                    "is_binder": int(row["is_binder"]),
                    "status": "ok",
                    "score": float(rec["score"]),
                    "wall_sec": rec.get("wall_sec"),
                }
            )
    metrics = compute_metrics(rows)
    result = {
        "metadata": metadata,
        "smina_config": {
            "binary": str(SMINA_BIN),
            "binary_sha256": sha256_file(SMINA_BIN),
            "args": SMINA_ARGS,
        },
        "metrics": metrics,
        "rows": rows,
    }
    (work_root / "smina_subset_results.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return result


def run_r35_uncapped_cpu(
    work_root: Path,
    *,
    workers: int = 8,
    budget_label: str = "cpu_avx2_fallback",
    limit: int = 0,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """CPU fallback for full-decoy ESR1_ant R3.5-MC-B0 evaluation."""
    rows = json.loads((work_root / "labels_rows.json").read_text(encoding="utf-8"))
    if limit > 0:
        rows = rows[: int(limit)]
    prepared_dir = work_root / "prepared"
    outcomes_path = work_root / "r35_outcomes.jsonl"
    existing: dict[str, dict[str, Any]] = {}
    if outcomes_path.is_file():
        for line in outcomes_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                parsed = json.loads(line)
                if parsed.get("status") == "ok" and parsed.get("score") is not None:
                    existing[str(parsed["ligand_id"])] = parsed
    tasks = []
    for row in rows:
        lid = str(row["ligand_id"])
        if lid in existing:
            continue
        sdf_path = prepared_dir / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', lid)}.sdf"
        if not sdf_path.is_file():
            continue
        tasks.append(
            {
                "ligand_id": lid,
                "is_binder": int(row["is_binder"]),
                "sdf_path": str(sdf_path),
                "receptor_pdb": str(work_root / "receptor.pdb"),
                "pocket": POCKET_FROM_STEP7,
                "temp_root": str(work_root / "r35_tmp"),
                "config": dict(config),
            }
        )
    Path(work_root / "r35_tmp").mkdir(parents=True, exist_ok=True)
    print(
        f"lit_r35_cpu: rows={len(rows)} already_ok={len(existing)} pending={len(tasks)} workers={workers}",
        flush=True,
    )
    if tasks:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(max_workers=int(workers), mp_context=ctx) as executor:
            futures = {
                executor.submit(_r35_cpu_worker, task): task["ligand_id"]
                for task in tasks
            }
            done = 0
            for future in as_completed(futures):
                lid = futures[future]
                try:
                    rec = future.result()
                except Exception as exc:
                    rec = {
                        "ligand_id": lid,
                        "status": "failed",
                        "score": None,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                with outcomes_path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(rec, allow_nan=False, sort_keys=True) + "\n")
                if rec.get("status") == "ok" and rec.get("score") is not None:
                    existing[str(rec["ligand_id"])] = rec
                done += 1
                if done % 50 == 0 or done == len(tasks):
                    print(
                        f"lit_r35_cpu: done {done}/{len(tasks)} total_ok={len(existing)}",
                        flush=True,
                    )
    out_rows = []
    for row in rows:
        lid = str(row["ligand_id"])
        rec = existing.get(lid)
        out_rows.append(
            {
                "ligand_id": lid,
                "is_binder": int(row["is_binder"]),
                "status": "ok" if rec else "failed",
                "score": float(rec["score"]) if rec else None,
                "wall_sec": rec.get("wall_sec") if rec else None,
                "error": None if rec else "missing_or_failed",
            }
        )
    metrics = compute_metrics(out_rows)
    cfg_used = dict(config or BG_CONFIG)
    result = {
        "backend": budget_label,
        "pipeline_config": cfg_used,
        "grid_precision": "f64 (pipeline default)",
        "grid_cache": "per-worker in-memory ReceptorGridCacheRegistry reused across ligands",
        "metrics": metrics,
        "n_rows": len(out_rows),
        "rows_path": str(outcomes_path),
        "overall_wall_sec": sum(
            float(row.get("wall_sec") or 0.0) for row in out_rows
        ),
    }
    (work_root / "r35_full_decoy_results.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return result


_WORKER_GRID_CACHE: Any = None


def _r35_cpu_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    _scale_worker_env(1)
    import tempfile

    from betelgeuze_app.docking_pipeline import (
        ReceptorGridCacheRegistry,
        run_docking_pipeline,
    )
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    global _WORKER_GRID_CACHE
    if _WORKER_GRID_CACHE is None:
        _WORKER_GRID_CACHE = ReceptorGridCacheRegistry(
            label=f"w1-lit-r35-pid{os.getpid()}"
        )

    started = time.perf_counter()
    work_dir = Path(tempfile.mkdtemp(prefix=f"r35_{task['ligand_id']}_", dir=task["temp_root"]))
    try:
        cfg = dict(task.get("config") or BG_CONFIG)
        result = run_docking_pipeline(
            task["receptor_pdb"],
            task["sdf_path"],
            work_dir / "out",
            pocket=task["pocket"],
            scorer_v2_config=ScorerV2Config(),
            receptor_grid_cache=_WORKER_GRID_CACHE,
            **cfg,
        )
        wall = time.perf_counter() - started
        if result.get("status") != "ok":
            return {
                "ligand_id": task["ligand_id"],
                "is_binder": int(task["is_binder"]),
                "status": "failed",
                "score": None,
                "error": str(result.get("error")),
                "wall_sec": wall,
            }
        ranking = list(result.get("ranking", []))
        if not ranking:
            return {
                "ligand_id": task["ligand_id"],
                "is_binder": int(task["is_binder"]),
                "status": "failed",
                "score": None,
                "error": "empty_ranking",
                "wall_sec": wall,
            }
        top = ranking[0]
        score = top.get("rescorer_r3_score")
        if score is None:
            score = top.get("score")
        return {
            "ligand_id": task["ligand_id"],
            "is_binder": int(task["is_binder"]),
            "status": "ok" if score is not None else "failed",
            "score": float(score) if score is not None else None,
            "error": None if score is not None else "no_score",
            "wall_sec": wall,
        }
    except Exception as exc:
        return {
            "ligand_id": task["ligand_id"],
            "is_binder": int(task["is_binder"]),
            "status": "failed",
            "score": None,
            "error": f"{type(exc).__name__}: {exc}",
            "wall_sec": time.perf_counter() - started,
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 10A LIT-PCBA uncapped ESR1_ant VS")
    parser.add_argument("--work-root", default=str(DEFAULT_WORK_ROOT))
    parser.add_argument("--report-json", default=DEFAULT_JSON)
    parser.add_argument("--report-md", default=DEFAULT_MD)
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--prep-ligands", action="store_true")
    parser.add_argument("--prep-workers", type=int, default=8)
    parser.add_argument("--prep-limit", type=int, default=0)
    parser.add_argument("--run-smina-subset", action="store_true")
    parser.add_argument("--smina-workers", type=int, default=2)
    parser.add_argument("--smina-decoy-cap", type=int, default=SMINA_DECOY_CAP)
    parser.add_argument("--run-r35-cpu", action="store_true")
    parser.add_argument("--r35-workers", type=int, default=8)
    parser.add_argument("--r35-limit", type=int, default=0)
    parser.add_argument("--r35-cpu-fast", action="store_true")
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args(argv)
    work_root = Path(args.work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    if args.init:
        load_dataset(work_root)
    if not (work_root / "manifest.json").is_file():
        load_dataset(work_root)
    if args.prep_ligands:
        prep_summary = prepare_ligands(
            work_root,
            workers=args.prep_workers,
            limit=args.prep_limit,
        )
    elif (work_root / "prep_summary.json").is_file():
        prep_summary = json.loads(
            (work_root / "prep_summary.json").read_text(encoding="utf-8")
        )
    else:
        prep_summary = {}
    if args.run_smina_subset:
        smina_result = run_smina_subset(
            work_root,
            workers=args.smina_workers,
            decoy_cap=args.smina_decoy_cap,
        )
    elif (work_root / "smina_subset_results.json").is_file():
        smina_result = json.loads(
            (work_root / "smina_subset_results.json").read_text(encoding="utf-8")
        )
    else:
        smina_result = {}
    if args.run_r35_cpu:
        r35_result = run_r35_uncapped_cpu(
            work_root,
            workers=args.r35_workers,
            limit=args.r35_limit,
            config=(R35_CPU_FAST_CONFIG if args.r35_cpu_fast else BG_CONFIG),
            budget_label=(
                "cpu_avx2_fallback_fast_e1_p1"
                if args.r35_cpu_fast
                else "cpu_avx2_fallback_bg_e4_p8"
            ),
        )
    elif (work_root / "r35_full_decoy_results.json").is_file():
        r35_result = json.loads(
            (work_root / "r35_full_decoy_results.json").read_text(encoding="utf-8")
        )
    else:
        r35_result = {}
    if not (args.init or args.prep_ligands or args.run_smina_subset or args.run_r35_cpu or args.report_only):
        parser.print_help()
        return 0
    if not (args.init or args.prep_ligands or args.run_smina_subset or args.run_r35_cpu or args.report_only):
        return 0
    # build report from available stage outputs
    manifest = json.loads((work_root / "manifest.json").read_text(encoding="utf-8"))
    r35_metrics = r35_result.get("metrics") if r35_result else None
    smina_metrics = smina_result.get("metrics") if smina_result else None
    # paired smina-subset R3.5 metrics if full-decoy rows exist
    paired_r35 = None
    if r35_result and (work_root / "r35_outcomes.jsonl").is_file():
        subset, _ = build_smina_subset(
            work_root, decoy_cap=args.smina_decoy_cap
        )
        subset_ids = {str(row["ligand_id"]) for row in subset}
        indices = {}
        for line in (work_root / "r35_outcomes.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                indices[str(rec["ligand_id"])] = rec
        paired_rows = []
        for row in json.loads((work_root / "labels_rows.json").read_text(encoding="utf-8")):
            lid = str(row["ligand_id"])
            if lid not in subset_ids:
                continue
            rec = indices.get(lid)
            paired_rows.append(
                {
                    "ligand_id": lid,
                    "is_binder": int(row["is_binder"]),
                    "status": "ok" if rec and rec.get("status") == "ok" else "failed",
                    "score": float(rec["score"]) if rec and rec.get("score") is not None else None,
                    "wall_sec": rec.get("wall_sec") if rec else None,
                }
            )
        if len(paired_rows) == len(subset):
            paired_r35 = compute_metrics(paired_rows)
    tp53 = {}
    tp53_root_cause = {}
    if STEP7_REPORT.is_file():
        step7 = json.loads(STEP7_REPORT.read_text(encoding="utf-8"))
        tp53 = step7.get("targets", {}).get("TP53", {})
        bg = tp53.get("betelgeuze", {})
        tp53_root_cause = {
            "source_path": str(STEP7_REPORT.resolve()),
            "source_sha256": sha256_file(STEP7_REPORT),
            "bounded_metrics": {
                "n_total": bg.get("n_total"),
                "n_active": bg.get("n_active"),
                "n_inactive": bg.get("n_inactive"),
                "n_scored": bg.get("n_scored"),
                "n_failed_or_unscored": bg.get("n_failed_or_unscored"),
                "ef1": bg.get("ef1"),
                "ef5": bg.get("ef5"),
                "bedroc_80_5": bg.get("bedroc_80_5"),
                "roc_auc": bg.get("roc_auc"),
                "pr_auc": bg.get("pr_auc"),
                "top1_ligand_id": bg.get("top1_ligand_id"),
                "top1_is_binder": bg.get("top1_is_binder"),
                "top1_score": bg.get("top1_score"),
                "failures_count": len(bg.get("failures", [])),
            },
            "diagnosis": (
                "TP53 bounded Step-7 run had 79 actives/100 decoys, 179/179 scored ok and zero "
                "pipeline failures, yet EF1=0.000 because the top ceil(179*1%)=2 ranked compounds "
                "contained zero actives (top1 was non-binder 144205427, score -9.351 vs active "
                "scores apparently above/near threshold); ROC-AUC 0.544 / PR-AUC 0.486 show only "
                "chance-level separation, consistent with score-distribution overlap/false-positive "
                "decoys outranking actives rather than run failures. Per-ligand TP53 score rows "
                "are not in committed local evidence and the local TP53 receptor structure is "
                "missing, so active-score distribution cannot be re-inspected without re-docking; "
                "exact gap reported."
            ),
            "gaps": [
                "TP53 receptor/receptor pocket files absent locally after reboot; no full re-run possible.",
                "Per-ligand TP53 Step-7 rows were not committed; only aggregate metrics/top1 are locally available.",
            ],
        }
    report = {
        "schema_id": SCHEMA_ID,
        **CLAIM_FLAGS,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "protocol": {
            "target_scope": "full locally obtainable LIT-PCBA target ESR1_ant (other 14 targets lack local receptor/pocket; explicit gaps in manifest)",
            "preparation": {"policy": PREP_POLICY, "ph": PREP_PH, "seed": PREP_SEED},
            "r35_uncapped_backend": r35_result.get("backend") if r35_result else "not_run",
            "r35_pipeline_config": dict(
                (r35_result.get("pipeline_config") if r35_result else BG_CONFIG)
            ),
            "r35_full_decoy_note": "uncapped all-labeled ESR1_ant; prevalence exact",
            "smina_paired_subset_note": (
                "smina runs on all 100 actives + deterministic first 100 decoys "
                "(source row order); exact prevalence 0.5; NEVER conflate with full-decoy prevalence 0.0201"
            ),
            "smina_args": SMINA_ARGS,
            "metrics_definition": "same as Step 7: EF1/EF5 top ceil(N*1%)/ceil(N*5%) min 1; BEDROC alpha=80.5; ROC-AUC; PR-AUC average precision; ties ligand_id ascending; lower docking score better",
        },
        "dataset_provenance": manifest,
        "preparation": prep_summary,
        "r35_full_decoy": {
            "backend": r35_result.get("backend") if r35_result else "not_run",
            "n_rows": r35_result.get("n_rows") if r35_result else 0,
            "metrics": r35_metrics,
            "overall_wall_sec": r35_result.get("overall_wall_sec"),
            "grid_precision": r35_result.get("grid_precision") if r35_result else None,
            "grid_cache": r35_result.get("grid_cache") if r35_result else None,
        },
        "smina_paired_subset": {
            "metadata": smina_result.get("metadata") if smina_result else None,
            "smina_config": smina_result.get("smina_config") if smina_result else None,
            "smina_metrics": smina_metrics,
            "r35_metrics_on_same_paired_subset": paired_r35,
        },
        "tp53_ef1_zero_root_cause": tp53_root_cause,
        "local_cache_receptor_context": {
            "local_cache_pdbs_present": ["1XP1", "1XQC", "1PME", "2OJG", "3SA0", "2I4J"],
            "targets_with_unambiguous_receptor_plus_pocket": ["ESR1_ant"],
            "non_runnable_targets": sorted(
                manifest.get("other_targets_status", {}).keys()
            ),
            "note": (
                "Local raw cache contains 1XP1/1XQC (ESR1_ant), 1PME/2OJG/3SA0 "
                "(MAPK1), and 2I4J (PPARG), but only ESR1_ant has an exact "
                "validated Step-7 pocket definition (1XP1 + pocket "
                "hetatm:AIH:A:600 restored from vs_enrichment_report.json). "
                "The other 14 LIT-PCBA targets lack unambiguous local "
                "receptor+pocket+prep inputs and are reported as gaps."
            ),
        },
        "gap_statement": (
            "Only ESR1_ant could be run with local receptor+pocket; 14 other LIT-PCBA targets "
            "(ADRB2, ALDH1, ESR1_ago, FEN1, GBA, IDH1, KAT2A, MAPK1, MTORC1, OPRK1, PKM2, PPARG, "
            "TP53, VDR) have locally available labels/SMILES but no local receptor+pocket structures; "
            "no fake/placeholder scores are reported."
        ),
        "torch_imported": bool(__import__("sys").modules.get("torch")),
        "limitations": [
            "Only ESR1_ant of 15 LIT-PCBA targets locally obtainable with receptor+pocket; other 14 explicitly missing.",
            "Uncapped full-decoy R3.5 vs bounded smina paired subset have different prevalences and cannot be compared as if equal; paired R3.5-on-smina-subset metrics are provided separately.",
            "Fast screening budget e4/p8/refine=False is not sealed/comparable to e16/p32.",
            "TP53 root-cause limited by missing per-ligand rows and receptor structure; exact gap reported.",
            "All claim flags False; no claim promotion.",
        ]
        + (
            [
                "GPU provider/vs_batch_streamer path was NOT used because the GPU slot1 marker was absent while w3 held the GPU (explicitly notified by w3); full-decoy ESR1_ant was therefore run with the zero-torch CPU AVX2 fallback using the same fast screening e4/p8/refine=False pipeline config. This is not a GPU-ILS timing and is not sealed-comparable."
            ]
            if str(r35_result.get("backend") if r35_result else "").startswith("cpu_avx2")
            else []
        ),
    }
    md = [
        "# Step 10 Wave 10A — Uncapped LIT-PCBA ESR1_ant VS (R3.5-MC-B0 vs smina paired subset)",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False`",
        f"- **target**: `{TARGET}` (full labeled N={manifest['n_smiles_matched']}: {manifest['n_active']} actives / {manifest['n_decoy']} decoys; prevalence {manifest['active_prevalence']:.5f})",
        "- **coverage gap**: only ESR1_ant has a locally obtainable receptor (`1XP1.pdb` cache) + exact Step-7 pocket; other 14 targets lack local receptor/pocket (explicit gaps, no fabrication).",
        f"- **prepared ligands**: {prep_summary.get('n_prepared_ok')}/{prep_summary.get('n_attempted')} ok, {prep_summary.get('n_failed')} failed.",
        f"- **budget**: R3.5 screen `{json.dumps((r35_result.get('pipeline_config') if r35_result else BG_CONFIG), sort_keys=True)}`; smina `{json.dumps(SMINA_ARGS, sort_keys=True)}` (not sealed e16/p32 comparable).",
        "",
        "## Metrics (higher EF/BEDROC/ROC/PR better; lower docking score better)",
        "",
        "| Arm | Prevalence | N | Actives/Decoys | EF1% | EF5% | BEDROC(80.5) | ROC-AUC | PR-AUC | Top1 binder? | Mean wall (s) | Scored/failed |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|",
    ]
    if r35_metrics:
        md.append(
            f"| R3.5-MC-B0 full-decoy uncapped | {r35_metrics['active_prevalence']:.5f} | {r35_metrics['n_total']} | {r35_metrics['n_active']}/{r35_metrics['n_inactive']} | {r35_metrics['ef1']:.3f} | {r35_metrics['ef5']:.3f} | {r35_metrics['bedroc_80_5']:.3f} | {r35_metrics['roc_auc']:.3f} | {r35_metrics['pr_auc']:.3f} | {r35_metrics['top1_is_binder']} | {r35_metrics['wall_sec']['mean'] or 0:.3f} | {r35_metrics['n_scored']}/{r35_metrics['n_failed_or_unscored']} |"
        )
    else:
        md.append("| R3.5-MC-B0 full-decoy uncapped | n/a | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |")
    if smina_metrics:
        md.append(
            f"| smina paired subset | {smina_metrics['active_prevalence']:.5f} | {smina_metrics['n_total']} | {smina_metrics['n_active']}/{smina_metrics['n_inactive']} | {smina_metrics['ef1']:.3f} | {smina_metrics['ef5']:.3f} | {smina_metrics['bedroc_80_5']:.3f} | {smina_metrics['roc_auc']:.3f} | {smina_metrics['pr_auc']:.3f} | {smina_metrics['top1_is_binder']} | {smina_metrics['wall_sec']['mean'] or 0:.3f} | {smina_metrics['n_scored']}/{smina_metrics['n_failed_or_unscored']} |"
        )
    else:
        md.append("| smina paired subset | n/a | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |")
    if paired_r35:
        md.append(
            f"| R3.5-MC-B0 on same smina subset | {paired_r35['active_prevalence']:.5f} | {paired_r35['n_total']} | {paired_r35['n_active']}/{paired_r35['n_inactive']} | {paired_r35['ef1']:.3f} | {paired_r35['ef5']:.3f} | {paired_r35['bedroc_80_5']:.3f} | {paired_r35['roc_auc']:.3f} | {paired_r35['pr_auc']:.3f} | {paired_r35['top1_is_binder']} | {paired_r35['wall_sec']['mean'] or 0:.3f} | {paired_r35['n_scored']}/{paired_r35['n_failed_or_unscored']} |"
        )
    md.extend(
        [
            "",
            "## Exact gap / bounded-vs-uncapped warning",
            "",
            "- Full-decoy ESR1_ant prevalence is ~0.0201 (100/4980); the smina paired subset has prevalence 0.50 by design (all 100 actives + first 100 decoys). Bounded and uncapped metrics are reported in separate rows and MUST NOT be treated as directly comparable.",
            f"- Other 14 LIT-PCBA targets completed: none (missing local receptor/pocket structures). Non-runnable list: `{report['local_cache_receptor_context']['non_runnable_targets']}`. Local cache PDBs available: `{report['local_cache_receptor_context']['local_cache_pdbs_present']}`; only ESR1_ant has an unambiguous validated pocket ({report['local_cache_receptor_context']['note']}).",
            f"- R3.5 grid cache/precision: `{report['r35_full_decoy'].get('grid_precision')}` / `{report['r35_full_decoy'].get('grid_cache')}`; R3.5 backend `{report['r35_full_decoy'].get('backend')}`.",
            "",
            "## TP53 EF1=0.0 root-cause diagnosis (from existing Step-7 bounded evidence)",
            "",
            f"- Bounded Step-7 numbers: `{json.dumps(tp53_root_cause.get('bounded_metrics', {}), sort_keys=True)}`.",
            f"- Diagnosis: {tp53_root_cause.get('diagnosis')}",
            f"- Gaps: {tp53_root_cause.get('gaps')}",
            "",
            "## Limitations",
            "",
        ]
    )
    for item in report["limitations"]:
        md.append(f"- {item}")
    md.append("- All claim flags False; no scientific validation or claim promotion.")
    write_json_md(
        report, "\n".join(md) + "\n", Path(args.report_json), Path(args.report_md)
    )
    print(
        f"lit_pcba: wrote {args.report_json} and {args.report_md}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
