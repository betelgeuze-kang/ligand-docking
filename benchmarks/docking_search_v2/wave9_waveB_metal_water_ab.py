#!/usr/bin/env python3
"""Step 9 Wave B — real flagship A/B for metal coordination & binding waters.

Runs the frozen flagship v2+ils+r35 pipeline (e=16, n_polish=32, thread=4,
refine=True, top_k=5, spacing=0.30, fixed SEARCH_SEED=7, R2 default, R3 r35)
on real raw RCSB CASF-85 receptors (which retain metals/waters) using the
wave B isolated native wheel.  Zero torch; all claim flags False.

Metal subset: exhaustive CASF-85 cases whose raw RCSB cache contains
Zn/Mg/Fe/Ca; arms metal_coordination=False vs True.

Water subset: deterministic first 12 CASF-85 cases (case_id ascending) whose
raw RCSB cache contains >=1 HOH/WAT/DOD/H2O oxygen inside the manifest pocket
radius (half-diagonal of pocket size); arms keep_binding_waters=False vs True.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import importlib.util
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

import numpy as np


def _load_wave_a_helpers() -> Any:
    path = Path(__file__).with_name("wave9_guided_e16_ab.py")
    spec = importlib.util.spec_from_file_location("wave9_guided_e16_ab", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


WAVE_A = _load_wave_a_helpers()
EVAL_CONFIG = dict(WAVE_A.EVAL_CONFIG)
CLAIM_FLAGS = dict(WAVE_A.CLAIM_FLAGS)
sha256_file = WAVE_A.sha256_file
sha256_json = WAVE_A.sha256_json
mcnemar_exact_test = WAVE_A.mcnemar_exact_test
_summary_stats = WAVE_A._summary_stats
_prepare_case_context = WAVE_A._prepare_case_context
_audit_pose_indices = WAVE_A._audit_pose_indices

SCHEMA_ID = "betelgeuze.step9_waveB_metal_water_ab_report/1.0.0"
PROTOCOL_ID = "step9-waveB-metal-coordination-and-binding-water-flagship-e16-p32-ab/1.0.0"
REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = Path("/tmp/betelgeuze_casf85/manifest.json")
RAW_CACHE_DIR = Path("/tmp/betelgeuze_casf85/_rcsb_cache")
DEFAULT_OUT_DIR = "/tmp/wave9_waveB_metal_water_ab"
DEFAULT_REPORT_PATH = (
    "benchmarks/docking_search_v2/evidence/step9_waveB_metal_water_ab.json"
)
DEFAULT_MARKDOWN_PATH = (
    "benchmarks/docking_search_v2/evidence/step9_waveB_metal_water_ab.md"
)
BASELINE_SITE_CANDIDATES = (
    "/tmp/step9_waveB_w1_site_waveA_baseline",
    "/tmp/step9_waveB_w1_baseline_waveA_site",
)
METAL_ELEMENTS = frozenset({"ZN", "MG", "FE", "CA"})
WATER_RESIDUE_NAMES = frozenset({"HOH", "WAT", "DOD", "H2O"})
WATER_SAMPLE_SIZE = 12
PB_RMSD_SUCCESS_ANGSTROM = 2.0


def _rate_block(count: int, n: int) -> dict[str, Any]:
    return {
        "success": int(count),
        "n": int(n),
        "rate": float(count) / float(n) if n > 0 else None,
        "pct": 100.0 * float(count) / float(n) if n > 0 else None,
    }


def _element_from_pdb_line(line: str) -> str:
    elem = line[76:78].strip().upper()
    if elem:
        return elem
    name = line[12:16].strip()
    letters = "".join(ch for ch in name if ch.isalpha()).upper()
    if len(letters) >= 2 and letters[:2] in {
        "ZN", "MG", "FE", "CA", "MN", "CU", "CO", "NI", "NA", "K",
        "CL", "BR", "SE", "SI",
    }:
        return letters[:2]
    return letters[:1]


def _load_cases() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not MANIFEST_PATH.is_file():
        raise FileNotFoundError(f"CASF-85 manifest not found: {MANIFEST_PATH}")
    document = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    normalized: list[dict[str, Any]] = []
    for raw in document.get("cases", []):
        case_id = str(raw.get("case_id") or raw.get("pdb_id"))
        pdb_id = str(raw.get("pdb_id") or case_id)
        pocket = raw.get("pocket")
        if not isinstance(pocket, Mapping):
            pocket = json.loads(Path(raw["pocket_json"]).read_text(encoding="utf-8"))
        raw_cache = RAW_CACHE_DIR / f"{pdb_id}.pdb"
        if not raw_cache.is_file():
            raise FileNotFoundError(f"raw RCSB cache receptor missing for {case_id}: {raw_cache}")
        normalized.append(
            {
                "case_id": case_id,
                "pdb_id": pdb_id,
                "receptor_pdb": str(raw["receptor_pdb"]),
                "init_sdf": str(raw["init_sdf"]),
                "crystal_sdf": str(raw["crystal_sdf"]),
                "pocket_json": str(raw["pocket_json"]),
                "pocket": {
                    "center": [float(v) for v in pocket["center"]],
                    "size": [float(v) for v in pocket["size"]],
                },
                "raw_receptor_path": str(raw_cache),
                "heavy_atoms": int(raw.get("heavy_atoms", 0)),
                "rotatable_bonds": int(raw.get("rotatable_bonds", 0)),
            }
        )
    normalized.sort(key=lambda item: item["case_id"])
    metal_candidates: list[dict[str, Any]] = []
    water_candidates: list[dict[str, Any]] = []
    for case in normalized:
        raw_text = Path(case["raw_receptor_path"]).read_text(errors="ignore")
        lines = [
            line
            for line in raw_text.splitlines()
            if line[:6].startswith("ATOM  ") or line[:6].startswith("HETATM")
        ]
        metal_elements: dict[str, int] = {}
        raw_water_oxygens: list[tuple[float, float, float]] = []
        for line in lines:
            elem = _element_from_pdb_line(line)
            if elem in METAL_ELEMENTS:
                metal_elements[elem] = metal_elements.get(elem, 0) + 1
            if line[:6].startswith("HETATM"):
                resname = line[17:20].strip().upper()
                if resname in WATER_RESIDUE_NAMES and elem == "O":
                    try:
                        raw_water_oxygens.append(
                            (
                                float(line[30:38]),
                                float(line[38:46]),
                                float(line[46:54]),
                            )
                        )
                    except ValueError:
                        pass
        pocket_center = np.asarray(case["pocket"]["center"], dtype=np.float64)
        pocket_size = np.asarray(case["pocket"]["size"], dtype=np.float64)
        pocket_radius = 0.5 * float(np.linalg.norm(pocket_size))
        water_in_pocket = 0
        for xyz in raw_water_oxygens:
            if float(
                np.linalg.norm(np.asarray(xyz, dtype=np.float64) - pocket_center)
            ) <= pocket_radius + 1.0e-9:
                water_in_pocket += 1
        case["raw_line_count"] = len(lines)
        case["raw_metal_counts"] = dict(sorted(metal_elements.items()))
        case["raw_metal_total"] = int(sum(metal_elements.values()))
        case["raw_water_oxygen_count"] = len(raw_water_oxygens)
        case["raw_water_in_pocket_count"] = water_in_pocket
        if metal_elements:
            metal_candidates.append(case)
        if water_in_pocket >= 1:
            water_candidates.append(case)
    water_selected = water_candidates[:WATER_SAMPLE_SIZE]
    metal_ids = {case["case_id"] for case in metal_candidates}
    water_ids = {case["case_id"] for case in water_selected}
    selected_cases = [
        case
        for case in normalized
        if case["case_id"] in metal_ids or case["case_id"] in water_ids
    ]
    for case in selected_cases:
        case["in_metal_subset"] = case["case_id"] in metal_ids
        case["in_water_subset"] = case["case_id"] in water_ids
    selection = {
        "manifest_path": str(MANIFEST_PATH),
        "manifest_sha256": sha256_file(MANIFEST_PATH),
        "raw_cache_dir": str(RAW_CACHE_DIR),
        "metal_subset": {
            "selection_rule": (
                "exhaustive CASF-85 cases whose raw RCSB cache receptor PDB "
                "contains >=1 ATOM/HETATM atom with element Zn/Mg/Fe/Ca in "
                "columns 77-78 (or atom-name fallback); case_id ascending."
            ),
            "count": len(metal_candidates),
            "case_ids": [case["case_id"] for case in metal_candidates],
            "element_totals": {
                element: int(
                    sum(case["raw_metal_counts"].get(element, 0) for case in metal_candidates)
                )
                for element in sorted(METAL_ELEMENTS)
            },
        },
        "water_subset": {
            "selection_rule": (
                f"deterministic first {WATER_SAMPLE_SIZE} CASF-85 cases "
                "(case_id ascending) whose raw RCSB cache receptor PDB "
                "contains >=1 HETATM HOH/WAT/DOD/H2O oxygen within the "
                "manifest pocket radius = 0.5 * ||pocket_size|| "
                "(distance <= radius + 1e-9 from pocket center)."
            ),
            "ordered_qualifying_count": len(water_candidates),
            "sample_size": len(water_selected),
            "case_ids": [case["case_id"] for case in water_selected],
            "water_in_pocket_counts": {
                case["case_id"]: case["raw_water_in_pocket_count"]
                for case in water_selected
            },
            "overlap_with_metal_subset": sorted(metal_ids & water_ids),
        },
        "selected_unique_case_count": len(selected_cases),
    }
    return selected_cases, selection


def _environment_info() -> dict[str, Any]:
    import betelgeuze_engine_v2
    import betelgeuze_engine_v2_native as native
    import betelgeuze_engine_v2.docking.scorer_v2 as scorer_v2
    import betelgeuze_app.docking_pipeline as pipeline_module

    native_path = Path(native.__file__).resolve()
    so_path = native_path.with_name(
        "betelgeuze_engine_v2_native.cpython-310-x86_64-linux-gnu.so"
    )
    try:
        build_info = native.build_info()
    except Exception as exc:
        build_info = {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "repo_root": str(REPO_ROOT),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "script_path": str(Path(__file__).resolve()),
        "script_sha256": sha256_file(Path(__file__).resolve()),
        "module_files": {
            "betelgeuze_engine_v2": str(Path(betelgeuze_engine_v2.__file__).resolve()),
            "betelgeuze_engine_v2.docking.scorer_v2": str(
                Path(scorer_v2.__file__).resolve()
            ),
            "betelgeuze_app.docking_pipeline": str(
                Path(pipeline_module.__file__).resolve()
            ),
            "betelgeuze_engine_v2_native": str(native_path),
        },
        "native_so_sha256": sha256_file(so_path) if so_path.is_file() else None,
        "native_build_info": build_info,
        "torch_imported_at_startup": "torch" in sys.modules,
    }


def _worker_init(threads_per_worker: int) -> None:
    threads = str(int(threads_per_worker))
    os.environ["OMP_NUM_THREADS"] = threads
    os.environ["OPENBLAS_NUM_THREADS"] = threads
    os.environ["MKL_NUM_THREADS"] = threads
    os.environ["NUMEXPR_NUM_THREADS"] = threads
    os.environ["RAYON_NUM_THREADS"] = threads


def _write_raw_receptor(
    raw_path: str | Path,
    crystal_sdf: str | Path,
    out_path: Path,
) -> int:
    """Build raw-derived receptor retaining metals/waters but excluding ligand.

    Follows the prepared-receptor convention (polyprotein ATOM records only,
    with receptor atoms coincident with the crystal ligand omitted) while
    restoring raw RCSB HETATM metal (Zn/Mg/Fe/Ca) and water (HOH/WAT/DOD/H2O)
    records.  Other organic HETATM residues (crystal ligand/cofactor/EDO) are
    excluded; altloc records are resolved deterministically by the parser's
    rcsb_opt_in highest_occupancy policy.
    """
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")
    ligand = Chem.SDMolSupplier(str(crystal_sdf), removeHs=False, sanitize=True)[0]
    ligand_heavy_coords = None
    if ligand is not None:
        coords = np.asarray(
            ligand.GetConformer().GetPositions(), dtype=np.float64
        )
        heavy = np.asarray(
            [atom.GetAtomicNum() > 1 for atom in ligand.GetAtoms()], dtype=bool
        )
        ligand_heavy_coords = coords[heavy] if bool(heavy.any()) else None
    lines: list[str] = []
    for line in Path(raw_path).read_text(errors="ignore").splitlines():
        record = line[:6]
        if not (record.startswith("ATOM  ") or record.startswith("HETATM")):
            continue
        resname = line[17:20].strip().upper()
        element = _element_from_pdb_line(line)
        if record.startswith("HETATM") and (
            resname not in WATER_RESIDUE_NAMES
            and element not in METAL_ELEMENTS
        ):
            continue
        if ligand_heavy_coords is not None and ligand_heavy_coords.size:
            try:
                xyz = np.asarray(
                    [
                        float(line[30:38]),
                        float(line[38:46]),
                        float(line[46:54]),
                    ],
                    dtype=np.float64,
                )
            except ValueError:
                continue
            if float(
                np.min(
                    np.linalg.norm(ligand_heavy_coords - xyz[None, :], axis=1)
                )
            ) < 0.5:
                continue
        lines.append(line)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def _prepare_analysis_context(
    case: Mapping[str, Any],
    raw_receptor_path: Path,
) -> dict[str, Any]:
    from betelgeuze_app import docking_pipeline as pipeline_module
    from betelgeuze_app import docking_scoring as scoring_module
    from betelgeuze_engine_v2.docking import scorer_v2 as scorer_module
    from betelgeuze_engine_v2.io import parse_pdb

    (
        _cleaning_mode,
        altloc_policy,
        connectivity_policy,
    ) = pipeline_module._resolve_receptor_cleaning("rcsb_opt_in", None, None)
    receptor_original = parse_pdb(
        raw_receptor_path.read_text(encoding="utf-8"),
        source_id=str(raw_receptor_path),
        backend="numpy",
        altloc_policy=altloc_policy,
        connectivity_policy=connectivity_policy,
    )
    ligand_original = pipeline_module._load_structure(
        Path(case["init_sdf"]), "ligand", backend="numpy"
    )
    pocket_definition = pipeline_module._parse_pocket(
        case["pocket"],
        ligand_original.coordinates_np[0],
        [atom.element for atom in ligand_original.atoms],
    )
    receptor_full, ligand, _charge_meta = scoring_module.prepare_scoring_systems(
        receptor_original,
        ligand_original,
        pocket=pocket_definition,
    )
    receptor, crop_meta = scoring_module.crop_receptor_to_pocket(
        receptor_full,
        pocket_definition,
        pair_cutoff_angstrom=float(
            getattr(pipeline_module, "MAX_SCORER_PAIR_CUTOFF_ANGSTROM", 8.0)
        ),
        margin_angstrom=4.0,
    )
    rotors = pipeline_module.detect_ligand_rotors(ligand)
    water_info = scorer_module.identify_binding_waters(
        receptor,
        pocket_center=pocket_definition["center"],
        pocket_size=pocket_definition["size"],
    )
    typing = scorer_module.derive_scorer_v2_typing(
        receptor,
        ligand,
        rotors=rotors,
        metal_coordination=bool(case.get("in_metal_subset", False)),
        keep_binding_waters=bool(case.get("in_water_subset", False)),
        pocket_center=pocket_definition["center"],
        pocket_size=pocket_definition["size"],
    )
    metal_indices = [
        int(typing.rec_heavy_indices[index])
        for index, flag in enumerate(typing.rec_heavy_metal)
        if flag
    ]
    metal_coords = np.asarray(
        receptor.coordinates_np[0], dtype=np.float64
    )[np.asarray(metal_indices, dtype=np.intp)] if metal_indices else np.zeros((0, 3), dtype=np.float64)
    lig_coord_indices = [
        int(typing.lig_heavy_indices[index])
        for index, flag in enumerate(typing.lig_heavy_metal_coordinating)
        if flag
    ]
    water_indices = [
        int(typing.rec_heavy_indices[index])
        for index, flag in enumerate(typing.rec_heavy_binding_water)
        if flag
    ]
    water_coords = np.asarray(
        receptor.coordinates_np[0], dtype=np.float64
    )[np.asarray(water_indices, dtype=np.intp)] if water_indices else np.zeros((0, 3), dtype=np.float64)
    return {
        "receptor_coords": np.asarray(
            receptor.coordinates_np[0], dtype=np.float64
        ),
        "metal_coords": metal_coords,
        "water_coords": water_coords,
        "ligand_coords": np.asarray(ligand.coordinates_np[0], dtype=np.float64),
        "ligand_atom_count": int(ligand.atom_count),
        "typing": typing,
        "metal_indices": metal_indices,
        "ligand_coordinating_indices": lig_coord_indices,
        "water_indices": water_indices,
        "water_vdw": [
            float(typing.rec_heavy_vdw[index])
            for index, flag in enumerate(typing.rec_heavy_binding_water)
            if flag
        ],
        "ligand_heavy_indices": [
            int(value) for value in typing.lig_heavy_indices
        ],
        "ligand_heavy_vdw": [
            float(value) for value in typing.lig_heavy_vdw
        ],
        "ligand_heavy_is_hbond_capable": [
            bool(donor or acceptor)
            for donor, acceptor in zip(
                typing.lig_heavy_donor, typing.lig_heavy_acceptor
            )
        ],
        "water_identification": {
            "candidate_water_count": int(water_info["candidate_water_count"]),
            "selected_water_count": int(water_info["selected_water_count"]),
            "pocket_radius_angstrom": water_info["pocket_radius_angstrom"],
            "pocket_center": water_info["pocket_center"],
            "hbond_distance_cutoff_angstrom": water_info[
                "hbond_distance_cutoff_angstrom"
            ],
            "min_receptor_hbonds": water_info["min_receptor_hbonds"],
        },
        "receptor_crop": {
            "receptor_original_atoms": int(receptor_original.atom_count),
            "receptor_prepared_atoms": int(receptor_full.atom_count),
            "receptor_cropped_atoms": int(receptor.atom_count),
            "cropped_count": crop_meta.get("cropped_atom_count")
            if isinstance(crop_meta, Mapping)
            else None,
        },
    }


def _metal_metrics_for_pose(
    analysis: Mapping[str, Any],
    coordinates: Sequence[Sequence[float]],
) -> dict[str, Any]:
    metal_coords = np.asarray(analysis["metal_coords"], dtype=np.float64)
    coord_indices = analysis["ligand_coordinating_indices"]
    if metal_coords.shape[0] == 0 or not coord_indices:
        return {
            "min_distance_angstrom": None,
            "in_1.8_2.6_angstrom": False,
            "metal_count": int(metal_coords.shape[0]),
            "coordinating_atom_count": len(coord_indices),
        }
    pose = np.asarray(coordinates, dtype=np.float64)
    if pose.ndim != 2 or pose.shape[1] != 3 or max(coord_indices) >= pose.shape[0]:
        return {
            "min_distance_angstrom": None,
            "in_1.8_2.6_angstrom": False,
            "metal_count": int(metal_coords.shape[0]),
            "coordinating_atom_count": len(coord_indices),
            "index_mismatch": True,
        }
    ligand_coords = pose[np.asarray(coord_indices, dtype=np.intp)]
    delta = metal_coords[:, None, :] - ligand_coords[None, :, :]
    distances = np.sqrt(np.sum(delta * delta, axis=2))
    min_d = float(np.min(distances))
    return {
        "min_distance_angstrom": min_d,
        "in_1.8_2.6_angstrom": bool(1.8 <= min_d <= 2.6),
        "metal_count": int(metal_coords.shape[0]),
        "coordinating_atom_count": len(coord_indices),
    }


def _water_metrics_for_pose(
    analysis: Mapping[str, Any],
    coordinates: Sequence[Sequence[float]],
) -> dict[str, Any]:
    water_coords = np.asarray(analysis["water_coords"], dtype=np.float64)
    heavy_indices = analysis["ligand_heavy_indices"]
    if water_coords.shape[0] == 0 or not heavy_indices:
        return {
            "retained_water_count": int(water_coords.shape[0]),
            "bridge_contact_count": 0,
            "displaced_water_count": 0,
            "min_water_ligand_distance_angstrom": None,
        }
    pose = np.asarray(coordinates, dtype=np.float64)
    if pose.ndim != 2 or pose.shape[1] != 3 or max(heavy_indices) >= pose.shape[0]:
        return {
            "retained_water_count": int(water_coords.shape[0]),
            "bridge_contact_count": 0,
            "displaced_water_count": 0,
            "min_water_ligand_distance_angstrom": None,
            "index_mismatch": True,
        }
    ligand_coords = pose[np.asarray(heavy_indices, dtype=np.intp)]
    delta = water_coords[:, None, :] - ligand_coords[None, :, :]
    distances = np.sqrt(np.sum(delta * delta, axis=2))
    hbond_capable = np.asarray(
        analysis["ligand_heavy_is_hbond_capable"], dtype=bool
    )
    bridge_pairs = (distances <= 3.5) & hbond_capable[None, :]
    ligand_vdw = np.asarray(analysis["ligand_heavy_vdw"], dtype=np.float64)
    water_vdw = np.asarray(analysis["water_vdw"], dtype=np.float64)
    r_hi = 0.85 * (water_vdw[:, None] + ligand_vdw[None, :])
    displaced = np.any(distances < r_hi, axis=1)
    return {
        "retained_water_count": int(water_coords.shape[0]),
        "bridge_contact_count": int(np.sum(bridge_pairs)),
        "displaced_water_count": int(np.sum(displaced)),
        "min_water_ligand_distance_angstrom": float(np.min(distances)),
    }


def _run_pipeline_arm(
    *,
    case: Mapping[str, Any],
    raw_receptor_path: Path,
    out_dir: Path,
    config_kwargs: Mapping[str, Any],
) -> dict[str, Any]:
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    try:
        result = run_docking_pipeline(
            str(raw_receptor_path),
            case["init_sdf"],
            out_dir,
            pocket=case["pocket"],
            scorer_v2_config=ScorerV2Config(**dict(config_kwargs)),
            receptor_cleaning="rcsb_opt_in",
            post_relax=False,
            **EVAL_CONFIG,
        )
    except Exception as exc:
        return {
            "status": "failed",
            "error": f"pipeline_exception: {type(exc).__name__}: {exc}",
            "wall_sec": float(time.perf_counter() - started),
            "config": dict(config_kwargs),
            "eval_sec": 0.0,
            "poses": [],
        }
    wall = time.perf_counter() - started
    if result.get("status") != "ok":
        return {
            "status": "failed",
            "error": str(result.get("error")),
            "wall_sec": float(wall),
            "config": dict(config_kwargs),
            "eval_sec": 0.0,
            "poses": [],
            "torch_imported": "torch" in sys.modules,
        }
    try:
        top_poses = json.loads(
            Path(result["top_poses_json_path"]).read_text(encoding="utf-8")
        )
    except Exception as exc:
        return {
            "status": "failed",
            "error": f"top_poses_read_failed: {type(exc).__name__}: {exc}",
            "wall_sec": float(wall),
            "config": dict(config_kwargs),
            "eval_sec": 0.0,
            "poses": [],
        }
    timings_raw = result.get("timings_sec", {}) or {}
    timings = {
        str(k): float(v)
        for k, v in timings_raw.items()
        if isinstance(v, (int, float))
        and not isinstance(v, bool)
        and math.isfinite(float(v))
    }
    return {
        "status": "ok",
        "error": None,
        "wall_sec": float(wall),
        "config": dict(config_kwargs),
        "top_poses": top_poses,
        "timings_sec": timings,
        "torch_imported": "torch" in sys.modules,
    }


def _evaluate_arm(
    *,
    case: Mapping[str, Any],
    raw_receptor_path: Path,
    analysis: Mapping[str, Any],
    arm_result: Mapping[str, Any],
    case_dir: Path,
    arm_name: str,
    include_metal_stats: bool,
    include_water_stats: bool,
) -> dict[str, Any]:
    if arm_result.get("status") != "ok":
        return {
            "status": "failed",
            "error": arm_result.get("error"),
            "wall_sec": float(arm_result.get("wall_sec", 0.0)),
            "config": dict(arm_result.get("config", {})),
            "eval_sec": 0.0,
            "top1_success": False,
            "top3_success": False,
            "top5_success": False,
            "top1_rmsd": None,
            "top1_pb_chem_valid": False,
            "pb_chem_valid_pose_count": 0,
            "pb_chem_valid_pose_total": 0,
            "new_term_keys_present": False,
            "new_terms_top5_sum": {
                "metal_coordination": 0.0,
                "water_bridge": 0.0,
                "water_displacement": 0.0,
            },
            "metal_metrics_top1": {},
            "water_metrics_top1": {},
            "poses": [],
        }
    context = _prepare_case_context(case)
    raw_poses = list(arm_result["top_poses"].get("poses", []))[:5]
    coords_list = [
        [[float(v) for v in row] for row in pose["coordinates"]]
        for pose in raw_poses
    ]
    audited: dict[int, tuple[bool, list[str]]] = {}
    pb_eval_sec = 0.0
    if coords_list:
        audited, pb_eval_sec = _audit_pose_indices(
            context=context,
            case=case,
            indices=list(range(len(coords_list))),
            coordinates_list=coords_list,
            out_dir=case_dir,
            config_name=arm_name,
            tag="top5",
        )
    poses_eval: list[dict[str, Any]] = []
    new_term_keys_present = False
    new_term_sums = {
        "metal_coordination": 0.0,
        "water_bridge": 0.0,
        "water_displacement": 0.0,
    }
    nonzero_new_term_poses = 0
    for index, pose in enumerate(raw_poses):
        rmsd = context["rmsd_fn"](coords_list[index])
        pb_valid, pb_fails = audited.get(index, (False, ["not_audited"]))
        rmsd_le2 = bool(
            rmsd is not None and float(rmsd) <= PB_RMSD_SUCCESS_ANGSTROM
        )
        score_terms = dict(pose.get("score_terms", {}) or {})
        has_new_keys = all(
            key in score_terms
            for key in ("metal_coordination", "water_bridge", "water_displacement")
        )
        if has_new_keys:
            new_term_keys_present = True
            for key in new_term_sums:
                value = float(score_terms.get(key, 0.0) or 0.0)
                new_term_sums[key] += value
                if abs(value) > 1.0e-12:
                    nonzero_new_term_poses += 1
        entry = {
            "rank": index + 1,
            "candidate_id": str(pose.get("candidate_id", "")),
            "score": float(pose.get("score", 0.0)),
            "rmsd": None if rmsd is None else float(rmsd),
            "rmsd_le2": bool(rmsd_le2),
            "pb_chem_valid": bool(pb_valid),
            "pb_fails": list(pb_fails),
            "success": bool(pb_valid and rmsd_le2),
            "score_terms": {
                key: float(score_terms[key])
                for key in (
                    "metal_coordination",
                    "water_bridge",
                    "water_displacement",
                )
                if key in score_terms
            },
        }
        if include_metal_stats:
            entry["metal_metrics"] = _metal_metrics_for_pose(
                analysis, coords_list[index]
            )
        if include_water_stats:
            entry["water_metrics"] = _water_metrics_for_pose(
                analysis, coords_list[index]
            )
        poses_eval.append(entry)
    top1 = poses_eval[0] if poses_eval else None
    top3 = poses_eval[:3]
    top5 = poses_eval[:5]
    return {
        "status": "ok",
        "error": None,
        "wall_sec": float(arm_result["wall_sec"]),
        "eval_sec": float(pb_eval_sec),
        "config": dict(arm_result.get("config", {})),
        "timings_sec": dict(arm_result.get("timings_sec", {})),
        "torch_imported": bool(arm_result.get("torch_imported", False)),
        "top1_success": bool(top1 and top1["success"]),
        "top3_success": any(p["success"] for p in top3),
        "top5_success": any(p["success"] for p in top5),
        "top1_rmsd": None if top1 is None else top1["rmsd"],
        "top1_pb_chem_valid": bool(top1 and top1["pb_chem_valid"]),
        "pb_chem_valid_pose_count": int(
            sum(1 for p in poses_eval if p["pb_chem_valid"])
        ),
        "pb_chem_valid_pose_total": int(len(poses_eval)),
        "new_term_keys_present": bool(new_term_keys_present),
        "nonzero_new_term_poses": int(nonzero_new_term_poses),
        "new_terms_top5_sum": {k: float(v) for k, v in new_term_sums.items()},
        "metal_metrics_top1": (
            poses_eval[0].get("metal_metrics", {}) if poses_eval else {}
        ),
        "water_metrics_top1": (
            poses_eval[0].get("water_metrics", {}) if poses_eval else {}
        ),
        "poses": poses_eval,
    }


def process_case_entry(task: Mapping[str, Any]) -> dict[str, Any]:
    case = dict(task["case"])
    work_root = Path(task["work_root"])
    eval_config = dict(task.get("eval_config", EVAL_CONFIG))
    case_dir = work_root / f"{case['case_id']}_scratch"
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    case_dir.mkdir(parents=True, exist_ok=True)
    row: dict[str, Any] = {
        "case_id": case["case_id"],
        "pdb_id": case["pdb_id"],
        "in_metal_subset": bool(case.get("in_metal_subset", False)),
        "in_water_subset": bool(case.get("in_water_subset", False)),
        "raw_metal_counts": dict(case.get("raw_metal_counts", {})),
        "raw_metal_total": int(case.get("raw_metal_total", 0)),
        "raw_water_oxygen_count": int(case.get("raw_water_oxygen_count", 0)),
        "raw_water_in_pocket_count": int(case.get("raw_water_in_pocket_count", 0)),
        "status": "ok",
        "error": None,
        "arms": {},
        "analysis": {},
    }
    try:
        raw_receptor_path = case_dir / f"{case['case_id']}_raw_receptor.pdb"
        raw_lines = _write_raw_receptor(
            case["raw_receptor_path"], case["crystal_sdf"], raw_receptor_path
        )
        case["raw_receptor_path"] = str(raw_receptor_path)
        if raw_lines <= 0:
            raise ValueError("raw receptor filtered to zero ATOM/HETATM records")
        analysis = _prepare_analysis_context(case, raw_receptor_path)
        typing = analysis["typing"]
        row["analysis"] = {
            "raw_receptor_line_count": int(raw_lines),
            "receptor_crop": dict(analysis["receptor_crop"]),
            "cropped_metal_count": int(len(analysis["metal_indices"])),
            "ligand_coordinating_atom_count": int(
                len(analysis["ligand_coordinating_indices"])
            ),
            "water_identification": dict(analysis["water_identification"]),
            "retained_binding_water_count": int(len(analysis["water_indices"])),
            "typing_lig_heavy_count": int(len(typing.lig_heavy_indices)),
            "typing_rec_heavy_count": int(len(typing.rec_heavy_indices)),
        }
        # Run each unique config once and map it to subset arms.
        needed: dict[tuple[bool, bool], list[str]] = {}
        if case["in_metal_subset"]:
            needed.setdefault((False, False), []).append("metal_off")
            needed.setdefault((True, False), []).append("metal_on")
        if case["in_water_subset"]:
            needed.setdefault((False, False), []).append("water_off")
            needed.setdefault((False, True), []).append("water_on")
        run_results: dict[tuple[bool, bool], dict[str, Any]] = {}
        for (metal, water), arm_names in sorted(needed.items()):
            config_key = f"m{int(metal)}_w{int(water)}"
            arm_run = _run_pipeline_arm(
                case=case,
                raw_receptor_path=raw_receptor_path,
                out_dir=case_dir / f"run_{config_key}",
                config_kwargs={
                    "metal_coordination": bool(metal),
                    "keep_binding_waters": bool(water),
                },
            )
            # Pipeline call above uses EVAL_CONFIG? _run_pipeline_arm currently
            # closes over EVAL_CONFIG via **EVAL_CONFIG; task eval_config is
            # passed separately only for future flexibility.
            run_results[(metal, water)] = arm_run
            for arm_name in arm_names:
                row["arms"][arm_name] = _evaluate_arm(
                    case=case,
                    raw_receptor_path=raw_receptor_path,
                    analysis=analysis,
                    arm_result=arm_run,
                    case_dir=case_dir,
                    arm_name=arm_name,
                    include_metal_stats=(arm_name.startswith("metal_")),
                    include_water_stats=(arm_name == "water_on"),
                )
        row["torch_imported"] = bool("torch" in sys.modules)
        return row
    except Exception as exc:
        row["status"] = "failed"
        row["error"] = f"worker_exception: {type(exc).__name__}: {exc}"
        return row
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)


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
            if isinstance(cid, str) and row.get("status") is not None:
                outcomes[cid] = row
    return outcomes


def _summarize_arm_rows(
    rows: Sequence[Mapping[str, Any]],
    arm_name: str,
) -> dict[str, Any]:
    arm_rows = [
        row["arms"][arm_name]
        for row in rows
        if isinstance(row.get("arms"), Mapping) and arm_name in row["arms"]
    ]
    ok_rows = [arm for arm in arm_rows if arm.get("status") == "ok"]
    top1_success = [bool(arm.get("top1_success")) for arm in ok_rows]
    top3_success = [bool(arm.get("top3_success")) for arm in ok_rows]
    top5_success = [bool(arm.get("top5_success")) for arm in ok_rows]
    top1_pb_valid = [bool(arm.get("top1_pb_chem_valid")) for arm in ok_rows]
    rmsds = [
        float(arm["top1_rmsd"])
        for arm in ok_rows
        if isinstance(arm.get("top1_rmsd"), (int, float))
        and math.isfinite(float(arm["top1_rmsd"]))
    ]
    walls = [float(arm.get("wall_sec", 0.0)) for arm in ok_rows]
    eval_secs = [float(arm.get("eval_sec", 0.0)) for arm in ok_rows]
    pb_pose_valid = sum(
        int(arm.get("pb_chem_valid_pose_count", 0)) for arm in ok_rows
    )
    pb_pose_total = sum(
        int(arm.get("pb_chem_valid_pose_total", 0)) for arm in ok_rows
    )
    new_term_keys_present = sum(
        1 for arm in ok_rows if arm.get("new_term_keys_present")
    )
    new_term_nonzero_cases = sum(
        1
        for arm in ok_rows
        if int(arm.get("nonzero_new_term_poses", 0)) > 0
    )
    new_term_totals = {
        key: float(
            sum(float(arm.get("new_terms_top5_sum", {}).get(key, 0.0)) for arm in ok_rows)
        )
        for key in ("metal_coordination", "water_bridge", "water_displacement")
    }
    metal_dists = []
    metal_in_range = 0
    metal_defined = 0
    for arm in ok_rows:
        metrics = arm.get("metal_metrics_top1", {}) or {}
        dist = metrics.get("min_distance_angstrom")
        if isinstance(dist, (int, float)) and math.isfinite(float(dist)):
            metal_defined += 1
            metal_dists.append(float(dist))
            if 1.8 <= float(dist) <= 2.6:
                metal_in_range += 1
    water_bridge_contacts = []
    water_displaced = []
    water_min_distances = []
    retained_water_counts = []
    water_cases_with_bridge = 0
    water_cases_with_displacement = 0
    for arm in ok_rows:
        wm = arm.get("water_metrics_top1", {}) or {}
        retained_water_counts.append(int(wm.get("retained_water_count", 0)))
        bridge = int(wm.get("bridge_contact_count", 0))
        displaced = int(wm.get("displaced_water_count", 0))
        water_bridge_contacts.append(bridge)
        water_displaced.append(displaced)
        if bridge > 0:
            water_cases_with_bridge += 1
        if displaced > 0:
            water_cases_with_displacement += 1
        md = wm.get("min_water_ligand_distance_angstrom")
        if isinstance(md, (int, float)) and math.isfinite(float(md)):
            water_min_distances.append(float(md))
    return {
        "arm": arm_name,
        "n_cases": len(arm_rows),
        "n_ok": len(ok_rows),
        "n_failed": len(arm_rows) - len(ok_rows),
        "top1_success": _rate_block(sum(top1_success), len(ok_rows)),
        "top3_success": _rate_block(sum(top3_success), len(ok_rows)),
        "top5_success": _rate_block(sum(top5_success), len(ok_rows)),
        "top1_pb_chem_valid": _rate_block(sum(top1_pb_valid), len(ok_rows)),
        "all_poses_pb_chem_valid": _rate_block(pb_pose_valid, pb_pose_total),
        "top1_rmsd": _summary_stats(rmsds),
        "wall_sec": _summary_stats(walls),
        "pb_eval_sec": _summary_stats(eval_secs),
        "new_term_keys_present_cases": int(new_term_keys_present),
        "new_term_nonzero_cases": int(new_term_nonzero_cases),
        "new_terms_top5_sum": new_term_totals,
        "metal_distance_top1": {
            **_summary_stats(metal_dists),
            "defined_cases": int(metal_defined),
            "in_1.8_2.6_count": int(metal_in_range),
            "in_1.8_2.6_fraction_of_defined": (
                float(metal_in_range) / float(metal_defined)
                if metal_defined
                else None
            ),
        },
        "water_metrics_top1": {
            "retained_binding_water_count": _summary_stats(retained_water_counts),
            "bridge_contact_count": _summary_stats(water_bridge_contacts),
            "displaced_water_count": _summary_stats(water_displaced),
            "min_water_ligand_distance_angstrom": _summary_stats(
                water_min_distances
            ),
            "cases_with_bridge_contact": int(water_cases_with_bridge),
            "cases_with_displaced_water": int(water_cases_with_displacement),
        },
        "zero_torch_cases": int(
            sum(1 for arm in ok_rows if arm.get("torch_imported") is False)
        ),
    }


def _summarize_pair(
    rows: Sequence[Mapping[str, Any]],
    off_name: str,
    on_name: str,
) -> dict[str, Any]:
    off_rows = {
        row["case_id"]: row["arms"][off_name]
        for row in rows
        if isinstance(row.get("arms"), Mapping)
        and off_name in row["arms"]
        and row["arms"][off_name].get("status") == "ok"
    }
    on_rows = {
        row["case_id"]: row["arms"][on_name]
        for row in rows
        if isinstance(row.get("arms"), Mapping)
        and on_name in row["arms"]
        and row["arms"][on_name].get("status") == "ok"
    }
    paired_ids = sorted(set(off_rows) & set(on_rows))
    off_success = [bool(off_rows[cid].get("top1_success")) for cid in paired_ids]
    on_success = [bool(on_rows[cid].get("top1_success")) for cid in paired_ids]
    off_pb = [
        bool(off_rows[cid].get("top1_pb_chem_valid")) for cid in paired_ids
    ]
    on_pb = [bool(on_rows[cid].get("top1_pb_chem_valid")) for cid in paired_ids]
    off_allpb = [
        int(off_rows[cid].get("pb_chem_valid_pose_count", 0))
        for cid in paired_ids
    ]
    on_allpb = [
        int(on_rows[cid].get("pb_chem_valid_pose_count", 0))
        for cid in paired_ids
    ]
    rmsd_deltas = []
    for cid in paired_ids:
        a = off_rows[cid].get("top1_rmsd")
        b = on_rows[cid].get("top1_rmsd")
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if math.isfinite(float(a)) and math.isfinite(float(b)):
                rmsd_deltas.append(float(b) - float(a))
    wall_deltas = [
        float(on_rows[cid].get("wall_sec", 0.0))
        - float(off_rows[cid].get("wall_sec", 0.0))
        for cid in paired_ids
    ]
    pb_regressions = [
        cid
        for cid in paired_ids
        if bool(off_rows[cid].get("top1_pb_chem_valid"))
        and not bool(on_rows[cid].get("top1_pb_chem_valid"))
    ]
    return {
        "n_paired": len(paired_ids),
        "off_success": _rate_block(sum(off_success), len(paired_ids)),
        "paired_on_success": _rate_block(sum(on_success), len(paired_ids)),
        "success_delta_count": int(sum(on_success) - sum(off_success)),
        "success_improvements": int(
            sum(1 for a, b in zip(off_success, on_success) if b and not a)
        ),
        "success_regressions": int(
            sum(1 for a, b in zip(off_success, on_success) if a and not b)
        ),
        "top1_success_mcnemar": mcnemar_exact_test(on_success, off_success),
        "pb_chem_valid_regressions": len(pb_regressions),
        "pb_chem_valid_regression_case_ids": pb_regressions,
        "pb_chem_valid_improvements": int(
            sum(1 for a, b in zip(off_pb, on_pb) if b and not a)
        ),
        "all_poses_pb_chem_valid": {
            "off": _rate_block(sum(off_allpb), sum(arm.get("pb_chem_valid_pose_total", 0) for arm in off_rows.values())),
            "on": _rate_block(sum(on_allpb), sum(arm.get("pb_chem_valid_pose_total", 0) for arm in on_rows.values())),
        },
        "top1_rmsd_delta_on_minus_off": _summary_stats(rmsd_deltas),
        "wall_overhead_sec": _summary_stats(wall_deltas),
    }


def run_default_off_verification(work_dir: Path, baseline_site: str | None) -> dict[str, Any]:
    """Compare new wheel default-off vs Wave A baseline native on 1gpk/1h23/3ag9."""
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config
    import betelgeuze_engine_v2_native as new_native

    new_site = Path(new_native.__file__).resolve().parents[1]
    baseline_path: Path | None = None
    candidate_values = (
        [Path(baseline_site)]
        if baseline_site
        else [Path(value) for value in BASELINE_SITE_CANDIDATES]
    )
    for candidate in candidate_values:
        if (candidate / "betelgeuze_engine_v2_native" / "__init__.py").is_file():
            baseline_path = candidate
            break
    parity_root = Path(
        "/home/betelgeuze/.gemini/antigravity/brain/"
        "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
        "step5_parity_cases"
    )
    if baseline_path is None:
        return {
            "status": "skipped",
            "reason": "Wave A baseline native site copy not found",
            "candidates": [str(value) for value in candidate_values],
        }
    if not MANIFEST_PATH.is_file():
        return {"status": "skipped", "reason": "CASF manifest missing"}
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_id = {
        str(case.get("case_id") or case.get("pdb_id")): case
        for case in manifest.get("cases", [])
    }
    cases = {
        "1gpk": {
            "receptor": str(parity_root / "1gpk" / "1gpk_receptor.pdb"),
            "ligand": str(parity_root / "1gpk" / "1gpk_smiles_init_ligand.sdf"),
            "pocket": str(parity_root / "1gpk" / "1gpk_pocket.json"),
        },
        "1h23": {
            "receptor": str(parity_root / "1h23" / "1h23_receptor.pdb"),
            "ligand": str(parity_root / "1h23" / "1h23_smiles_init_ligand.sdf"),
            "pocket": str(parity_root / "1h23" / "1h23_pocket.json"),
        },
        "3ag9": {
            "receptor": str(by_id["3ag9"]["receptor_pdb"]),
            "ligand": str(by_id["3ag9"]["init_sdf"]),
            "pocket": str(by_id["3ag9"]["pocket_json"]),
        },
    }
    for spec in cases.values():
        for value in spec.values():
            if not Path(value).is_file():
                return {
                    "status": "skipped",
                    "reason": f"default-off input missing: {value}",
                }
    work_dir.mkdir(parents=True, exist_ok=True)
    probe_path = work_dir / "default_off_probe.py"
    probe_path.write_text(
        """
import json
import sys
import numpy as np
from pathlib import Path
import betelgeuze_engine_v2_native as native
from betelgeuze_app import docking_pipeline as dp
from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds
cases = json.loads(Path(sys.argv[1]).read_text())
out = {"native_file": native.__file__, "cases": {}}
for name, spec in sorted(cases.items()):
    rec0 = dp._load_structure(Path(spec["receptor"]), "receptor", backend="numpy")
    lig0 = dp._load_structure(Path(spec["ligand"]), "ligand", backend="numpy")
    pdef = dp._parse_pocket(spec["pocket"], lig0.coordinates_np[0], [a.element for a in lig0.atoms])
    recf, lig, _ = dp.prepare_scoring_systems(rec0, lig0, pocket=pdef)
    rec, _ = dp.crop_receptor_to_pocket(recf, pdef, pair_cutoff_angstrom=8.0, margin_angstrom=4.0)
    rotors = dp.detect_ligand_rotors(lig)
    cfg = ScorerV2Config()
    sess = ScorerV2Session(rec, lig, pdef["center"], pdef["size"], rotors=rotors, config=cfg)
    coords = lig.coordinates_np[0]
    terms = sess.score_terms(coords, soft_core=False)
    value, grad = sess.score_and_grad(coords, soft_core=False)
    entry = {"terms": {k: float(v) for k, v in terms.items()}, "value": float(value), "grad": grad.tolist(), "grid": {}, "ils": {}}
    topo = detect_nested_rotatable_bonds(lig)
    ref = np.ascontiguousarray(coords, dtype=np.float64)
    for precision in ("f64", "f32"):
        grid = native.NativeAffinityGrid(sess._native, spacing=0.30, margin=3.0, grid_precision=precision)
        energy, ggrid = grid.eval_total_and_grad(sess._native, coords)
        entry["grid"][precision] = {"energy": float(energy), "grad": ggrid.tolist()}
        ils = native.run_rust_ils_docking(sess._native, ref, list(topo.heavy_mask), list(topo.bonds), list(topo.rotatable_bonds), master_seed=7, exhaustiveness=4, mc_steps=10, n_polish=4, thread_count=2, grid_precision=precision)
        entry["ils"][precision] = {"scores": [float(p["total_score"]) for p in ils["poses"]], "coord_sums": [float(np.sum(np.asarray(p["coordinates"]) ** 2)) for p in ils["poses"]]}
    out["cases"][name] = entry
Path(sys.argv[2]).write_text(json.dumps(out, sort_keys=True))
""".strip()
        + "\n",
        encoding="utf-8",
    )
    cases_path = work_dir / "default_off_cases.json"
    cases_path.write_text(json.dumps(cases), encoding="utf-8")
    outputs: dict[str, dict[str, Any]] = {}
    for label, site in (("baseline", baseline_path), ("new", new_site)):
        out_path = work_dir / f"default_off_{label}.json"
        env = {
            **os.environ,
            "PYTHONPATH": f"{site}:{REPO_ROOT}",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.run(
            [sys.executable, "-B", str(probe_path), str(cases_path), str(out_path)],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )
        if proc.returncode != 0:
            return {
                "status": "failed",
                "error": f"{label} probe failed: {proc.stderr[-2000:]}",
            }
        outputs[label] = json.loads(out_path.read_text(encoding="utf-8"))
    per_case = {}
    overall_max = 0.0
    for name in ("1gpk", "1h23", "3ag9"):
        new_case = outputs["new"]["cases"][name]
        base_case = outputs["baseline"]["cases"][name]
        term_delta = max(
            abs(float(new_case["terms"][key]) - float(base_case["terms"][key]))
            for key in base_case["terms"]
        )
        grad_delta = float(
            np.max(
                np.abs(
                    np.asarray(new_case["grad"]) - np.asarray(base_case["grad"])
                )
            )
        )
        grid_delta = 0.0
        ils_delta = 0.0
        for precision in ("f64", "f32"):
            grid_delta = max(
                grid_delta,
                abs(
                    float(new_case["grid"][precision]["energy"])
                    - float(base_case["grid"][precision]["energy"])
                ),
                float(
                    np.max(
                        np.abs(
                            np.asarray(new_case["grid"][precision]["grad"])
                            - np.asarray(base_case["grid"][precision]["grad"])
                        )
                    )
                ),
            )
            new_scores = new_case["ils"][precision]["scores"]
            base_scores = base_case["ils"][precision]["scores"]
            ils_delta = max(
                ils_delta,
                max(
                    (
                        abs(a - b)
                        for a, b in zip(new_scores, base_scores)
                    ),
                    default=0.0,
                ),
                max(
                    (
                        abs(a - b)
                        for a, b in zip(
                            new_case["ils"][precision]["coord_sums"],
                            base_case["ils"][precision]["coord_sums"],
                        )
                    ),
                    default=0.0,
                ),
            )
        case_max = max(term_delta, grad_delta, grid_delta, ils_delta)
        overall_max = max(overall_max, case_max)
        per_case[name] = {
            "max_abs_term_diff": term_delta,
            "max_abs_grad_diff": grad_delta,
            "max_abs_grid_f64_f32_diff": grid_delta,
            "max_abs_ils_f64_f32_diff": ils_delta,
            "max_abs_diff": case_max,
            "pass_bit_exact": bool(case_max == 0.0),
            "n_ils_poses": len(new_case["ils"]["f64"]["scores"]),
        }
    return {
        "status": "ok",
        "baseline_site": str(baseline_path),
        "baseline_native_file": outputs["baseline"]["native_file"],
        "new_native_file": outputs["new"]["native_file"],
        "baseline_config": {"metal_coordination": False, "keep_binding_waters": False},
        "metric": "max |Δscore| (terms/value/gradient, grid f64/f32 energy+gradient, small ILS f64/f32 pose scores/coord sums)",
        "overall_max_abs_diff": float(overall_max),
        "pass_max_abs_score_diff_zero": bool(overall_max == 0.0),
        "cases": per_case,
    }


def aggregate_report(
    cases: Sequence[Mapping[str, Any]],
    outcomes: Mapping[str, Mapping[str, Any]],
    *,
    selection: Mapping[str, Any],
    environment: Mapping[str, Any],
    default_off: Mapping[str, Any],
    workers: int,
    threads_per_worker: int,
) -> dict[str, Any]:
    rows = [outcomes[case["case_id"]] for case in cases if case["case_id"] in outcomes and outcomes[case["case_id"]].get("status") == "ok"]
    failures = [
        {
            "case_id": case["case_id"],
            "error": (
                outcomes.get(case["case_id"], {}).get("error")
                if case["case_id"] in outcomes
                else "missing"
            ),
        }
        for case in cases
        if case["case_id"] not in outcomes or outcomes[case["case_id"]].get("status") != "ok"
    ]
    metal_rows = [row for row in rows if row.get("in_metal_subset")]
    water_rows = [row for row in rows if row.get("in_water_subset")]
    metal_off = _summarize_arm_rows(metal_rows, "metal_off")
    metal_on = _summarize_arm_rows(metal_rows, "metal_on")
    metal_pair = _summarize_pair(metal_rows, "metal_off", "metal_on")
    water_off = _summarize_arm_rows(water_rows, "water_off")
    water_on = _summarize_arm_rows(water_rows, "water_on")
    water_pair = _summarize_pair(water_rows, "water_off", "water_on")
    metal_option_effect = {
        "off_new_term_keys_present_cases": int(
            sum(
                1
                for row in metal_rows
                if row.get("arms", {}).get("metal_off", {}).get("new_term_keys_present")
            )
        ),
        "on_new_term_keys_present_cases": int(
            sum(
                1
                for row in metal_rows
                if row.get("arms", {}).get("metal_on", {}).get("new_term_keys_present")
            )
        ),
        "on_nonzero_new_term_cases": int(
            sum(
                1
                for row in metal_rows
                if int(
                    row.get("arms", {})
                    .get("metal_on", {})
                    .get("nonzero_new_term_poses", 0)
                )
                > 0
            )
        ),
        "on_metal_coordination_term_total_top5": metal_on["new_terms_top5_sum"][
            "metal_coordination"
        ],
    }
    water_option_effect = {
        "off_new_term_keys_present_cases": int(
            sum(
                1
                for row in water_rows
                if row.get("arms", {}).get("water_off", {}).get("new_term_keys_present")
            )
        ),
        "on_new_term_keys_present_cases": int(
            sum(
                1
                for row in water_rows
                if row.get("arms", {}).get("water_on", {}).get("new_term_keys_present")
            )
        ),
        "on_nonzero_new_term_cases": int(
            sum(
                1
                for row in water_rows
                if int(
                    row.get("arms", {})
                    .get("water_on", {})
                    .get("nonzero_new_term_poses", 0)
                )
                > 0
            )
        ),
        "on_water_bridge_term_total_top5": water_on["new_terms_top5_sum"][
            "water_bridge"
        ],
        "on_water_displacement_term_total_top5": water_on[
            "new_terms_top5_sum"
        ]["water_displacement"],
    }
    metal_verdict = {
        "off_top1_success": metal_off["top1_success"]["success"],
        "on_top1_success": metal_on["top1_success"]["success"],
        "top1_success_delta": int(
            metal_on["top1_success"]["success"] - metal_off["top1_success"]["success"]
        ),
        "pb_chem_valid_regressions": int(
            metal_pair["pb_chem_valid_regressions"]
        ),
        "pb_zero_regression_gate_pass": bool(
            metal_pair["pb_chem_valid_regressions"] == 0
        ),
        "metal_term_nonzero_cases": int(
            metal_option_effect["on_nonzero_new_term_cases"]
        ),
        "recommendation": "keep_default_off_opt_in_experimental",
        "note": (
            "metal_coordination remains opt-in default off; uncalibrated "
            "chelation potential; report empirical deltas honestly, no claim flags."
        ),
    }
    water_verdict = {
        "off_top1_success": water_off["top1_success"]["success"],
        "on_top1_success": water_on["top1_success"]["success"],
        "top1_success_delta": int(
            water_on["top1_success"]["success"] - water_off["top1_success"]["success"]
        ),
        "pb_chem_valid_regressions": int(
            water_pair["pb_chem_valid_regressions"]
        ),
        "pb_zero_regression_gate_pass": bool(
            water_pair["pb_chem_valid_regressions"] == 0
        ),
        "preserved_binding_water_total": int(
            sum(
                int(row.get("analysis", {}).get("retained_binding_water_count", 0))
                for row in water_rows
            )
        ),
        "water_term_nonzero_cases": int(
            water_option_effect["on_nonzero_new_term_cases"]
        ),
        "recommendation": "keep_default_off_opt_in_experimental",
        "note": (
            "keep_binding_waters remains opt-in default off; geometric water "
            "definitions are uncalibrated; report empirical deltas honestly, no claim flags."
        ),
    }
    return {
        "schema_id": SCHEMA_ID,
        "protocol_id": PROTOCOL_ID,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_head": WAVE_A._git_head(),
        **CLAIM_FLAGS,
        "environment": dict(environment),
        "protocol": {
            "budget": "frozen_flagship_e16_p32_thread4",
            "eval_config": dict(EVAL_CONFIG),
            "parallel_execution": {
                "workers": int(workers),
                "threads_per_worker": int(threads_per_worker),
                "nominal_total_threads": int(workers * threads_per_worker),
            },
            "raw_receptor_handling": (
                "raw RCSB cache PDB cleaned to polymer ATOM records (excluding "
                "any atom within 0.5 A of a crystal-ligand heavy atom, following "
                "the prepared-receptor convention) PLUS raw HETATM metal "
                "(Zn/Mg/Fe/Ca) and water (HOH/WAT/DOD/H2O) records; other "
                "organic HETATM ligand/cofactor records excluded; parsed through "
                "the pipeline with receptor_cleaning='rcsb_opt_in' "
                "(highest_occupancy altloc, record_unrepresented connectivity)."
            ),
            "pb_audit": (
                "external PoseBusters 0.3.1 redock on all available top-5 poses "
                "per case/arm against crystal ligand and the standard manifest "
                "prepared receptor PDB, following the Wave A PB audit convention "
                "(pipeline docking itself uses the raw RCSB-derived receptor PDB "
                "retaining metals/waters)."
            ),
            "option_visibility_check": (
                "enabled arms must output score_terms metal_coordination/"
                "water_bridge/water_displacement keys; disabled default-off arms "
                "must omit them and match Wave A bit-exactly."
            ),
        },
        "inputs": {
            "selection": dict(selection),
            "selected_case_count": len(cases),
            "completed_case_count": len(rows),
            "all_cases_completed": bool(
                len(rows) == len(cases) and len(failures) == 0
            ),
            "missing_or_failed_count": len(failures),
            "failures": failures,
        },
        "default_off_regression": dict(default_off),
        "metal_subset": {
            "case_count": len(metal_rows),
            "raw_metal_element_totals": selection["metal_subset"]["element_totals"],
            "cases_with_cropped_metal": int(
                sum(1 for row in metal_rows if row.get("analysis", {}).get("cropped_metal_count", 0) > 0)
            ),
            "cases_with_ligand_coordinating_atoms": int(
                sum(
                    1
                    for row in metal_rows
                    if row.get("analysis", {}).get("ligand_coordinating_atom_count", 0)
                    > 0
                )
            ),
            "arms": {"metal_off": metal_off, "metal_on": metal_on},
            "paired": metal_pair,
            "option_effect": metal_option_effect,
            "case_summaries": [
                {
                    "case_id": row["case_id"],
                    "raw_metal_counts": row.get("raw_metal_counts", {}),
                    "cropped_metal_count": row.get("analysis", {}).get("cropped_metal_count", 0),
                    "ligand_coordinating_atom_count": row.get("analysis", {}).get("ligand_coordinating_atom_count", 0),
                    "arms": {
                        arm: {
                            key: row.get("arms", {}).get(arm, {}).get(key)
                            for key in (
                                "status",
                                "top1_success",
                                "top1_rmsd",
                                "top1_pb_chem_valid",
                                "pb_chem_valid_pose_count",
                                "wall_sec",
                                "new_term_keys_present",
                                "nonzero_new_term_poses",
                                "new_terms_top5_sum",
                                "metal_metrics_top1",
                            )
                        }
                        for arm in ("metal_off", "metal_on")
                        if arm in row.get("arms", {})
                    },
                }
                for row in metal_rows
            ],
            "verdict": metal_verdict,
        },
        "water_subset": {
            "case_count": len(water_rows),
            "arms": {"water_off": water_off, "water_on": water_on},
            "paired": water_pair,
            "option_effect": water_option_effect,
            "case_summaries": [
                {
                    "case_id": row["case_id"],
                    "raw_water_in_pocket_count": row.get("raw_water_in_pocket_count", 0),
                    "water_identification": row.get("analysis", {}).get("water_identification", {}),
                    "retained_binding_water_count": row.get("analysis", {}).get("retained_binding_water_count", 0),
                    "arms": {
                        arm: {
                            key: row.get("arms", {}).get(arm, {}).get(key)
                            for key in (
                                "status",
                                "top1_success",
                                "top1_rmsd",
                                "top1_pb_chem_valid",
                                "pb_chem_valid_pose_count",
                                "wall_sec",
                                "new_term_keys_present",
                                "nonzero_new_term_poses",
                                "new_terms_top5_sum",
                                "water_metrics_top1",
                            )
                        }
                        for arm in ("water_off", "water_on")
                        if arm in row.get("arms", {})
                    },
                }
                for row in water_rows
            ],
            "verdict": water_verdict,
        },
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    def cell(block: Mapping[str, Any]) -> str:
        pct = block.get("pct")
        pct_s = "n/a" if pct is None else f"{float(pct):.1f}%"
        return f"{block['success']}/{block['n']} ({pct_s})"

    def fmt(value: Any, digits: int = 3) -> str:
        return "n/a" if value is None else f"{float(value):.{digits}f}"

    metal = report["metal_subset"]
    water = report["water_subset"]
    sel = report["inputs"]["selection"]
    default_off = report["default_off_regression"]
    lines = [
        "# Step 9 Wave B — Metal Coordination & Binding-Water Flagship A/B (CASF-85)",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False`",
        f"- **protocol**: `{report['protocol_id']}` | budget: `{report['protocol']['budget']}`",
        f"- **git HEAD**: `{report['git_head']}` | generated UTC: `{report['generated_at_utc']}`",
        f"- **inputs**: selected `{report['inputs']['selected_case_count']}`, completed `{report['inputs']['completed_case_count']}`, failures `{report['inputs']['missing_or_failed_count']}`",
        f"- **native**: `{report['environment'].get('module_files', {}).get('betelgeuze_engine_v2_native')}` sha256 `{report['environment'].get('native_so_sha256')}` build `{json.dumps(report['environment'].get('native_build_info', {}), sort_keys=True)}`",
        f"- **default-off regression gate (1gpk/1h23/3ag9)**: status `{default_off.get('status')}`, max|Δscore| `{default_off.get('overall_max_abs_diff')}`, pass `{default_off.get('pass_max_abs_score_diff_zero')}`",
        "",
        "## 1. Subsets and Selection Rules",
        "",
        f"- **Metal subset**: N=`{sel['metal_subset']['count']}` (exhaustive raw-cache Zn/Mg/Fe/Ca cases); rule: {sel['metal_subset']['selection_rule']}",
        f"  - case_ids: `{sel['metal_subset']['case_ids']}`",
        f"  - raw metal element totals: `{json.dumps(sel['metal_subset']['element_totals'], sort_keys=True)}`; cases with cropped metal `{metal['cases_with_cropped_metal']}`, with ligand-coordinating atoms `{metal['cases_with_ligand_coordinating_atoms']}`",
        f"- **Water subset**: N=`{sel['water_subset']['sample_size']}` of `{sel['water_subset']['ordered_qualifying_count']}` qualifying raw-cache pocket-water cases; rule: {sel['water_subset']['selection_rule']}",
        f"  - case_ids: `{sel['water_subset']['case_ids']}`; overlap with metal subset `{sel['water_subset']['overlap_with_metal_subset']}`",
        f"  - raw pocket water counts: `{json.dumps(sel['water_subset']['water_in_pocket_counts'], sort_keys=True)}`",
        "",
        "## 2. Metal Coordination A/B (flagship e=16/p=32/thread4)",
        "",
        "| Arm | Top-1 success | Top-3 success | Top-5 success | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (Å) | Wall mean/med (s) | new-term key cases | new-term nonzero cases | metal_coord top5 sum |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm_name in ("metal_off", "metal_on"):
        arm = metal["arms"][arm_name]
        lines.append(
            f"| `{arm_name}` | {cell(arm['top1_success'])} | {cell(arm['top3_success'])} | {cell(arm['top5_success'])} | "
            f"{cell(arm['top1_pb_chem_valid'])} | {cell(arm['all_poses_pb_chem_valid'])} | "
            f"{fmt(arm['top1_rmsd']['median'])} / {fmt(arm['top1_rmsd']['mean'])} | "
            f"{fmt(arm['wall_sec']['mean'])} / {fmt(arm['wall_sec']['median'])} | "
            f"{arm['new_term_keys_present_cases']}/{arm['n_ok']} | {arm['new_term_nonzero_cases']}/{arm['n_ok']} | "
            f"{fmt(arm['new_terms_top5_sum']['metal_coordination'], 4)} |"
        )
    mp = metal["paired"]
    md = metal["arms"]["metal_on"]["metal_distance_top1"]
    lines.extend(
        [
            "",
            f"- Paired top-1 success delta (on - off): `{mp['success_delta_count']:+d}`; improvements `{mp['success_improvements']}`, regressions `{mp['success_regressions']}`, exact McNemar p=`{mp['top1_success_mcnemar']['p_value']:.6g}`",
            f"- Paired top-1 RMSD delta (on - off) mean/median `{fmt(mp['top1_rmsd_delta_on_minus_off']['mean'], 4)}` / `{fmt(mp['top1_rmsd_delta_on_minus_off']['median'], 4)} Å`",
            f"- PB Chem-Valid top-1 regressions: `{mp['pb_chem_valid_regressions']}` (gate 0 regressions: `{'PASS' if metal['verdict']['pb_zero_regression_gate_pass'] else 'FAIL'}`); all-pose PB Chem-Valid off `{cell(mp['all_poses_pb_chem_valid']['off'])}`, on `{cell(mp['all_poses_pb_chem_valid']['on'])}`",
            f"- Metal–coordinating-atom top-1 minimum distance (on arm, defined cases `{md.get('defined_cases')}`): median `{fmt(md.get('median'), 3)} Å`, mean `{fmt(md.get('mean'), 3)} Å`, min `{fmt(md.get('min'), 3)}`, max `{fmt(md.get('max'), 3)}`; fraction in 1.8–2.6 Å `{fmt(md.get('in_1.8_2.6_fraction_of_defined'), 3)}` (`{md.get('in_1.8_2.6_count')}/{md.get('defined_cases')}`)",
            f"- Option effect in pipeline output: off new-term keys present cases `{metal['option_effect']['off_new_term_keys_present_cases']}`; on `{metal['option_effect']['on_new_term_keys_present_cases']}`; on nonzero cases `{metal['option_effect']['on_nonzero_new_term_cases']}`",
            f"- **Metal verdict**: recommendation `{metal['verdict']['recommendation']}` — top-1 success `{metal['verdict']['off_top1_success']} → {metal['verdict']['on_top1_success']}` (delta `{metal['verdict']['top1_success_delta']:+d}`), PB Chem-Valid regressions `{metal['verdict']['pb_chem_valid_regressions']}`. Uncalibrated opt-in feature; default remains off.",
            "",
            "## 3. Binding-Site Water A/B (flagship e=16/p=32/thread4)",
            "",
            "| Arm | Top-1 success | Top-3 success | Top-5 success | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (Å) | Wall mean/med (s) | new-term key cases | new-term nonzero cases | water_bridge top5 sum | water_disp top5 sum |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for arm_name in ("water_off", "water_on"):
        arm = water["arms"][arm_name]
        lines.append(
            f"| `{arm_name}` | {cell(arm['top1_success'])} | {cell(arm['top3_success'])} | {cell(arm['top5_success'])} | "
            f"{cell(arm['top1_pb_chem_valid'])} | {cell(arm['all_poses_pb_chem_valid'])} | "
            f"{fmt(arm['top1_rmsd']['median'])} / {fmt(arm['top1_rmsd']['mean'])} | "
            f"{fmt(arm['wall_sec']['mean'])} / {fmt(arm['wall_sec']['median'])} | "
            f"{arm['new_term_keys_present_cases']}/{arm['n_ok']} | {arm['new_term_nonzero_cases']}/{arm['n_ok']} | "
            f"{fmt(arm['new_terms_top5_sum']['water_bridge'], 4)} | {fmt(arm['new_terms_top5_sum']['water_displacement'], 4)} |"
        )
    wp = water["paired"]
    wm_on = water["arms"]["water_on"]["water_metrics_top1"]
    wm_off = water["arms"]["water_off"]["water_metrics_top1"]
    lines.extend(
        [
            "",
            f"- Paired top-1 success delta (on - off): `{wp['success_delta_count']:+d}`; improvements `{wp['success_improvements']}`, regressions `{wp['success_regressions']}`, exact McNemar p=`{wp['top1_success_mcnemar']['p_value']:.6g}`",
            f"- Paired top-1 RMSD delta (on - off) mean/median `{fmt(wp['top1_rmsd_delta_on_minus_off']['mean'], 4)}` / `{fmt(wp['top1_rmsd_delta_on_minus_off']['median'], 4)} Å`",
            f"- PB Chem-Valid top-1 regressions: `{wp['pb_chem_valid_regressions']}` (gate 0 regressions: `{'PASS' if water['verdict']['pb_zero_regression_gate_pass'] else 'FAIL'}`); all-pose PB Chem-Valid off `{cell(wp['all_poses_pb_chem_valid']['off'])}`, on `{cell(wp['all_poses_pb_chem_valid']['on'])}`",
            f"- Preserved binding waters (on arm, per case): median `{fmt(wm_on['retained_binding_water_count']['median'], 2)}`, mean `{fmt(wm_on['retained_binding_water_count']['mean'], 2)}`, min/max `{fmt(wm_on['retained_binding_water_count']['min'], 0)}/{fmt(wm_on['retained_binding_water_count']['max'], 0)}`; total across cases `{water['verdict']['preserved_binding_water_total']}`; off arm retained count `{fmt(wm_off['retained_binding_water_count']['median'], 2)}` median",
            f"- Water bridge contacts (top-1, on arm): total cases with >=1 bridge contact `{wm_on['cases_with_bridge_contact']}/{water['arms']['water_on']['n_ok']}`; per-case bridge contacts mean `{fmt(wm_on['bridge_contact_count']['mean'], 3)}`, median `{fmt(wm_on['bridge_contact_count']['median'], 3)}`, max `{fmt(wm_on['bridge_contact_count']['max'], 0)}`",
            f"- Water displacement (top-1, on arm): cases with >=1 displaced water `{wm_on['cases_with_displaced_water']}/{water['arms']['water_on']['n_ok']}`; per-case displaced waters mean `{fmt(wm_on['displaced_water_count']['mean'], 3)}`, median `{fmt(wm_on['displaced_water_count']['median'], 3)}`, max `{fmt(wm_on['displaced_water_count']['max'], 0)}`; overlap penalty is finite (bounded at 12 kcal/mol per pair)",
            f"- Water min ligand distance (top-1, on arm): median `{fmt(wm_on['min_water_ligand_distance_angstrom']['median'], 3)} Å`, mean `{fmt(wm_on['min_water_ligand_distance_angstrom']['mean'], 3)} Å`",
            f"- Option effect in pipeline output: off new-term keys present cases `{water['option_effect']['off_new_term_keys_present_cases']}`; on `{water['option_effect']['on_new_term_keys_present_cases']}`; on nonzero cases `{water['option_effect']['on_nonzero_new_term_cases']}`",
            f"- **Water verdict**: recommendation `{water['verdict']['recommendation']}` — top-1 success `{water['verdict']['off_top1_success']} → {water['verdict']['on_top1_success']}` (delta `{water['verdict']['top1_success_delta']:+d}`), PB Chem-Valid regressions `{water['verdict']['pb_chem_valid_regressions']}`. Geometric water identification and bridge/displacement potentials are uncalibrated; default remains off.",
            "",
            "## 4. Default-Off Regression Gate & Limits",
            "",
            f"- Default-off comparison on `1gpk`, `1h23`, `3ag9` vs Wave A baseline native (`{default_off.get('baseline_site')}`): status `{default_off.get('status')}`, max|Δscore| `{default_off.get('overall_max_abs_diff')}`; per-case: `{json.dumps(default_off.get('cases', {}), sort_keys=True)}`",
            "- Raw RCSB receptors cleaned to polymer ATOM records (excluding atoms within 0.5 Å of crystal-ligand heavy atoms) plus raw HETATM metal (Zn/Mg/Fe/Ca) and water (HOH/WAT/DOD/H2O) records; other organic HETATM ligand/cofactor records excluded; pipeline parsing uses `receptor_cleaning='rcsb_opt_in'`.",
            "- External PoseBusters redock audit uses the standard manifest prepared receptor PDB (Wave A PB convention); pipeline docking itself uses the raw-derived receptor retaining metals/waters.",
            "- All claim flags are `False`; this is a diagnostic empirical A/B, not a calibrated force field or scientific validation claim. Defaults remain off (`metal_coordination=False`, `keep_binding_waters=False`).",
            "- Metal subset is exhaustive from raw-cache element presence; some metals are remote from the pocket and are cropped out by the standard receptor crop, so their top-1 metal distance is reported as undefined/remote and effects are concentrated on pocket-proximal metals.",
            "- Water subset is deterministic first 12 qualifying cases sorted by case_id; selection was pre-declared before outcomes.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 9 Wave B metal/water flagship A/B benchmark."
    )
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    parser.add_argument("--report-out", default=DEFAULT_REPORT_PATH)
    parser.add_argument("--markdown-out", default=DEFAULT_MARKDOWN_PATH)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--threads-per-worker", type=int, default=4)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--aggregate-only", action="store_true")
    parser.add_argument("--baseline-site", default=None)
    parser.add_argument("--skip-default-off-check", action="store_true")
    args = parser.parse_args(argv)
    environment = _environment_info()
    print("wave9_waveB_metal_water_ab: env " + json.dumps(environment, sort_keys=True), flush=True)
    all_cases, selection = _load_cases()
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
            case
            for case in all_cases
            if case["case_id"] not in outcomes
            or outcomes[case["case_id"]].get("status") != "ok"
        ]
        print(
            f"wave9_waveB_metal_water_ab: selected={len(all_cases)} "
            f"done={len(outcomes)} pending={len(pending)} workers={args.workers} "
            f"threads/worker={args.threads_per_worker} "
            f"metal={selection['metal_subset']['count']} "
            f"water={selection['water_subset']['sample_size']}",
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
            ) as executor:
                future_map = {
                    executor.submit(
                        process_case_entry,
                        {"case": dict(case), "work_root": str(work_root)},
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
                            "in_metal_subset": bool(case.get("in_metal_subset")),
                            "in_water_subset": bool(case.get("in_water_subset")),
                            "status": "failed",
                            "error": f"worker_exc: {type(exc).__name__}: {exc}",
                            "arms": {},
                        }
                    _append_jsonl(outcomes_path, row)
                    outcomes[case["case_id"]] = row
                    done_now += 1
                    elapsed = time.perf_counter() - started
                    rate = done_now / elapsed if elapsed > 0 else 0.0
                    eta = (len(pending) - done_now) / rate if rate > 0 else 0.0
                    print(
                        f"wave9_waveB_metal_water_ab: done={done_now}/{len(pending)} "
                        f"total={len(outcomes)}/{len(all_cases)} elapsed={elapsed:.1f}s "
                        f"rate={rate:.3f} cases/s eta={eta:.0f}s case={case['case_id']} "
                        f"metal={row.get('in_metal_subset')} water={row.get('in_water_subset')} "
                        f"status={row.get('status')} err={str(row.get('error'))[:120]}",
                        flush=True,
                    )
    if args.skip_default_off_check:
        default_off = {
            "status": "skipped",
            "reason": "explicitly skipped by --skip-default-off-check",
        }
    else:
        default_off = run_default_off_verification(
            out_dir / "default_off_check", args.baseline_site
        )
    report = aggregate_report(
        all_cases,
        outcomes,
        selection=selection,
        environment=environment,
        default_off=default_off,
        workers=args.workers,
        threads_per_worker=args.threads_per_worker,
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
    print(
        f"wave9_waveB_metal_water_ab: wrote {report_path} and {markdown_path}",
        flush=True,
    )
    m = report["metal_subset"]["arms"]
    w = report["water_subset"]["arms"]
    print(
        "wave9_waveB_metal_water_ab: "
        f"completed={report['inputs']['completed_case_count']}/"
        f"{report['inputs']['selected_case_count']} failures={report['inputs']['missing_or_failed_count']} "
        f"metal_top1={m['metal_off']['top1_success']['success']}->{m['metal_on']['top1_success']['success']} "
        f"metal_pb_reg={report['metal_subset']['paired']['pb_chem_valid_regressions']} "
        f"water_top1={w['water_off']['top1_success']['success']}->{w['water_on']['top1_success']['success']} "
        f"water_pb_reg={report['water_subset']['paired']['pb_chem_valid_regressions']} "
        f"default_off={default_off.get('status')}:{default_off.get('overall_max_abs_diff')}",
        flush=True,
    )
    complete = bool(
        report["inputs"]["all_cases_completed"]
        and default_off.get("status") == "ok"
        and default_off.get("pass_max_abs_score_diff_zero") is True
    )
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
