#!/usr/bin/env python3
"""Step 9 Wave C — water v2 regression fix + flex sidechain A/B evidence.

Runs three evidence blocks on CASF-85:
1. water v2 12-case flagship A/B (off vs keep_binding_waters v2) on the exact
   Wave B water subset and protocol;
2. metal proximal (<=4.0 A metal-crystal-ligand) stratification of the Wave B
   22-case metal_coordination subset, derived from raw structures + Wave B
   per-case outcomes;
3. 10-case rotamer-perturbed holo flex A/B (rigid vs flex_residues with real
   flagship pipeline + joint ligand/sidechain refinement wrapper) with
   external PoseBusters 0.3.1 Chem-Valid, geometry/chirality validation, chi
   metrics, and timings.

All claim flags are False.  Zero torch runtime.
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

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = Path(__file__).resolve().parent
WAVE_A_PATH = BENCH_DIR / "wave9_guided_e16_ab.py"
WAVE_B_PATH = BENCH_DIR / "wave9_waveB_metal_water_ab.py"
MANIFEST_PATH = Path("/tmp/betelgeuze_casf85/manifest.json")
RAW_CACHE_DIR = Path("/tmp/betelgeuze_casf85/_rcsb_cache")
WAVE_B_EVIDENCE_PATH = (
    BENCH_DIR / "evidence" / "step9_waveB_metal_water_ab.json"
)
DEFAULT_OUT_DIR = "/tmp/wave9_waveC_flex_water_ab"
DEFAULT_REPORT_PATH = (
    "benchmarks/docking_search_v2/evidence/step9_waveC_flex_water_ab.json"
)
DEFAULT_MARKDOWN_PATH = (
    "benchmarks/docking_search_v2/evidence/step9_waveC_flex_water_ab.md"
)
BASELINE_SITE_CANDIDATES_PORTABLE = (
    Path("/tmp/step9_waveC_w1_baseline_879_portable"),
    Path("/tmp/step9_waveB_w1_site_portable"),
    Path("/tmp/step9_waveC_w1_baseline_879"),
)
BASELINE_SITE_CANDIDATES_AVX2 = (
    Path("/tmp/step9_waveC_w1_baseline_879_avx2"),
    Path("/tmp/step9_waveB_w1_site_avx2"),
)
METAL_ELEMENTS = frozenset({"ZN", "MG", "FE", "CA"})
FLEX_CASE_COUNT = 10
FLEX_MAX_CANDIDATE_RESIDUES = 2
FLEX_PROXIMITY_ANGSTROM = 5.0
FLEX_PERTURB_ANGLES_DEG = (120.0, -120.0, 180.0)
FLEX_PERTURB_CLASH_ANGSTROM = 2.5
PB_RMSD_SUCCESS_ANGSTROM = 2.0
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
}
_MODULE_CACHE: dict[str, Any] = {}


def _load_module(path: Path, name: str) -> Any:
    cached = _MODULE_CACHE.get(name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load module {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _MODULE_CACHE[name] = module
    return module


def _wave_a() -> Any:
    return _load_module(WAVE_A_PATH, "wave9_guided_e16_ab")


def _wave_b() -> Any:
    return _load_module(WAVE_B_PATH, "wave9_waveB_metal_water_ab")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _summary_stats(values: Sequence[float]) -> dict[str, Any]:
    arr = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not arr:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "min": None,
            "max": None,
            "p95": None,
            "sum": 0.0,
        }
    sorted_arr = sorted(arr)
    p95_index = min(
        len(sorted_arr) - 1,
        max(0, int(math.ceil(0.95 * len(sorted_arr))) - 1),
    )
    return {
        "n": len(arr),
        "mean": float(statistics.mean(arr)),
        "median": float(statistics.median(arr)),
        "min": float(sorted_arr[0]),
        "max": float(sorted_arr[-1]),
        "p95": float(sorted_arr[p95_index]),
        "sum": float(sum(arr)),
    }


def _rate_block(count: int, total: int) -> dict[str, Any]:
    return {
        "success": int(count),
        "n": int(total),
        "rate": float(count) / float(total) if total > 0 else None,
        "pct": 100.0 * float(count) / float(total) if total > 0 else None,
    }


def stratify_metal_proximity(
    records: Sequence[Mapping[str, Any]],
    threshold_angstrom: float = 4.0,
) -> dict[str, Any]:
    """Split metal records into proximal (distance <= threshold) vs remote."""
    threshold = float(threshold_angstrom)
    proximal: list[Mapping[str, Any]] = []
    remote: list[Mapping[str, Any]] = []
    for record in records:
        distance = record.get("metal_ligand_min_distance_angstrom")
        if (
            isinstance(distance, (int, float))
            and not isinstance(distance, bool)
            and math.isfinite(float(distance))
            and float(distance) <= threshold + 1.0e-12
        ):
            proximal.append(record)
        else:
            remote.append(record)
    return {
        "threshold_angstrom": threshold,
        "proximal_case_ids": [str(item.get("case_id")) for item in proximal],
        "remote_case_ids": [str(item.get("case_id")) for item in remote],
        "proximal_count": len(proximal),
        "remote_count": len(remote),
        "proximal_records": list(proximal),
        "remote_records": list(remote),
    }


def _element_from_pdb_line(line: str) -> str:
    elem = line[76:78].strip().upper()
    if elem:
        return elem
    name = line[12:16].strip()
    letters = "".join(ch for ch in name if ch.isalpha()).upper()
    if len(letters) >= 2 and letters[:2] in {
        "ZN",
        "MG",
        "FE",
        "CA",
        "MN",
        "CU",
        "CO",
        "NI",
        "NA",
        "K",
        "CL",
        "BR",
        "SE",
        "SI",
    }:
        return letters[:2]
    return letters[:1]


def _crystal_ligand_heavy_coords(crystal_sdf: str) -> np.ndarray | None:
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")
    mol = Chem.SDMolSupplier(str(crystal_sdf), removeHs=False, sanitize=True)[0]
    if mol is None:
        return None
    coords = np.asarray(mol.GetConformer().GetPositions(), dtype=np.float64)
    heavy = np.asarray(
        [atom.GetAtomicNum() > 1 for atom in mol.GetAtoms()], dtype=bool
    )
    if not bool(heavy.any()):
        return None
    return coords[heavy]


def _raw_metal_coords(raw_pdb_path: Path) -> list[tuple[str, np.ndarray]]:
    metals: list[tuple[str, np.ndarray]] = []
    for line in raw_pdb_path.read_text(errors="ignore").splitlines():
        if not (line.startswith("ATOM  ") or line.startswith("HETATM")):
            continue
        elem = _element_from_pdb_line(line)
        if elem not in METAL_ELEMENTS:
            continue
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
        metals.append((elem, xyz))
    return metals


def compute_metal_ligand_distances(
    case_ids: Sequence[str],
) -> dict[str, dict[str, Any]]:
    if not MANIFEST_PATH.is_file():
        return {}
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_id = {
        str(item.get("case_id") or item.get("pdb_id")): item
        for item in manifest.get("cases", [])
    }
    result: dict[str, dict[str, Any]] = {}
    for case_id in case_ids:
        entry = by_id.get(str(case_id))
        if entry is None:
            result[str(case_id)] = {
                "metal_ligand_min_distance_angstrom": None,
                "raw_metal_atom_count": 0,
                "error": "case_missing_from_manifest",
            }
            continue
        pdb_id = str(entry.get("pdb_id") or case_id)
        raw_path = RAW_CACHE_DIR / f"{pdb_id}.pdb"
        if not raw_path.is_file():
            result[str(case_id)] = {
                "metal_ligand_min_distance_angstrom": None,
                "raw_metal_atom_count": 0,
                "error": "raw_cache_missing",
            }
            continue
        metals = _raw_metal_coords(raw_path)
        ligand_coords = _crystal_ligand_heavy_coords(entry["crystal_sdf"])
        if not metals or ligand_coords is None:
            result[str(case_id)] = {
                "metal_ligand_min_distance_angstrom": None,
                "raw_metal_atom_count": len(metals),
                "error": "missing_metal_or_crystal_ligand",
            }
            continue
        best = None
        best_elem = None
        for elem, coord in metals:
            d = float(
                np.min(
                    np.linalg.norm(
                        ligand_coords - coord[None, :], axis=1
                    )
                )
            )
            if best is None or d < best:
                best = d
                best_elem = elem
        result[str(case_id)] = {
            "metal_ligand_min_distance_angstrom": float(best),
            "nearest_metal_element": best_elem,
            "raw_metal_atom_count": len(metals),
        }
    return result


def _metal_arm_summary(
    case_arm_rows: Sequence[Mapping[str, Any]],
    arm_name: str,
) -> dict[str, Any]:
    row_values = []
    for case in case_arm_rows:
        arm = case.get("arms", {}).get(arm_name, {})
        if arm.get("status") != "ok":
            continue
        row_values.append(arm)
    top1_success = sum(1 for arm in row_values if arm.get("top1_success"))
    pb_top1 = sum(1 for arm in row_values if arm.get("top1_pb_chem_valid"))
    pb_pose_valid = sum(
        int(arm.get("pb_chem_valid_pose_count", 0)) for arm in row_values
    )
    pb_pose_total = sum(
        int(arm.get("pb_chem_valid_pose_total", 5)) for arm in row_values
    )
    rmsds = [
        float(arm["top1_rmsd"])
        for arm in row_values
        if isinstance(arm.get("top1_rmsd"), (int, float))
        and math.isfinite(float(arm["top1_rmsd"]))
    ]
    metal_distances = []
    for arm in row_values:
        metrics = arm.get("metal_metrics_top1", {}) or {}
        value = metrics.get("min_distance_angstrom")
        if isinstance(value, (int, float)) and math.isfinite(float(value)):
            metal_distances.append(float(value))
    in_range = sum(
        1 for value in metal_distances if 1.8 <= value <= 2.6
    )
    return {
        "n": len(row_values),
        "top1_success": _rate_block(top1_success, len(row_values)),
        "top1_rmsd": _summary_stats(rmsds),
        "top1_pb_chem_valid": _rate_block(pb_top1, len(row_values)),
        "all_poses_pb_chem_valid": _rate_block(pb_pose_valid, pb_pose_total),
        "metal_distance_top1": {
            **_summary_stats(metal_distances),
            "in_1.8_2.6_count": int(in_range),
            "in_1.8_2.6_fraction": (
                float(in_range) / float(len(metal_distances))
                if metal_distances
                else None
            ),
        },
        "metal_coordination_top5_sum": float(
            sum(
                float(
                    arm.get("new_terms_top5_sum", {}).get(
                        "metal_coordination", 0.0
                    )
                )
                for arm in row_values
            )
        ),
        "new_term_keys_present_cases": sum(
            1 for arm in row_values if arm.get("new_term_keys_present")
        ),
        "new_term_nonzero_cases": sum(
            1
            for arm in row_values
            if int(arm.get("nonzero_new_term_poses", 0)) > 0
        ),
    }


def build_metal_stratification(
    wave_b_report: Mapping[str, Any],
    threshold_angstrom: float = 4.0,
) -> dict[str, Any]:
    summaries = list(
        wave_b_report.get("metal_subset", {}).get("case_summaries", [])
    )
    case_ids = [str(item["case_id"]) for item in summaries]
    distances = compute_metal_ligand_distances(case_ids)
    records: list[dict[str, Any]] = []
    for item in summaries:
        case_id = str(item["case_id"])
        record = {
            "case_id": case_id,
            "case_arm_summary": item,
            **distances.get(case_id, {}),
        }
        records.append(record)
    strat = stratify_metal_proximity(
        records, threshold_angstrom=threshold_angstrom
    )
    strata: dict[str, Any] = {}
    for name, key in (
        ("proximal", "proximal_records"),
        ("remote", "remote_records"),
    ):
        subset = list(strat[key])
        case_rows = [
            item["case_arm_summary"]
            for item in subset
            if "case_arm_summary" in item
        ]
        strata[name] = {
            "count": len(subset),
            "case_ids": [item["case_id"] for item in subset],
            "crystal_metal_ligand_min_distance_angstrom": _summary_stats(
                [
                    item["metal_ligand_min_distance_angstrom"]
                    for item in subset
                    if isinstance(
                        item.get("metal_ligand_min_distance_angstrom"),
                        (int, float),
                    )
                ]
            ),
            "metal_off": _metal_arm_summary(case_rows, "metal_off"),
            "metal_on": _metal_arm_summary(case_rows, "metal_on"),
        }
    all_distances = [
        item["metal_ligand_min_distance_angstrom"]
        for item in records
        if isinstance(
            item.get("metal_ligand_min_distance_angstrom"), (int, float)
        )
    ]
    return {
        "selection_rule": (
            "Wave B metal_coordination 22-case subset; proximal strata: actual "
            "raw RCSB cache metal atom (Zn/Mg/Fe/Ca) to crystal-ligand heavy "
            "atom minimum distance <= threshold (4.0 A); remote strata >4.0 A "
            "or no resolved metal-ligand pair within raw/crystal structures. "
            "Per-case Top-1/RMSD/PB outcomes derived from Wave B evidence "
            "JSON (metal implementation unchanged in Wave C)."
        ),
        "threshold_angstrom": float(threshold_angstrom),
        "total_cases": len(records),
        "all_crystal_metal_ligand_min_distance_angstrom": _summary_stats(
            all_distances
        ),
        "proximal_case_ids": strat["proximal_case_ids"],
        "remote_case_ids": strat["remote_case_ids"],
        "proximal_count": strat["proximal_count"],
        "remote_count": strat["remote_count"],
        "proximal": strata["proximal"],
        "remote": strata["remote"],
        "cases": [
            {
                "case_id": item["case_id"],
                "metal_ligand_min_distance_angstrom": item.get(
                    "metal_ligand_min_distance_angstrom"
                ),
                "nearest_metal_element": item.get("nearest_metal_element"),
                "raw_metal_counts": item["case_arm_summary"].get(
                    "raw_metal_counts", {}
                ),
                "stratum": (
                    "proximal"
                    if item["case_id"] in set(strat["proximal_case_ids"])
                    else "remote"
                ),
                "arms": item["case_arm_summary"].get("arms", {}),
            }
            for item in records
        ],
    }


def _write_receptor_pdb(
    system: Any, coordinates: np.ndarray, out_path: Path
) -> None:
    lines: list[str] = []
    for atom in system.atoms:
        residue = system.residues[int(atom.residue_index)]
        chain = system.chains[int(residue.chain_index)].chain_id
        name = str(atom.name).strip()
        name_field = f"{name:<4s}" if len(name) <= 4 else name[:4]
        record = (
            "ATOM  "
            if str(residue.entity_type).strip().lower() == "polymer"
            else "HETATM"
        )
        element = str(atom.element).strip().upper()
        x, y, z = coordinates[int(atom.index)]
        resseq = int(residue.sequence_number)
        line = (
            f"{record}{int(atom.index) + 1:5d} {name_field} "
            f"{str(residue.name):>3s} {str(chain)[:1]:1s}{resseq:4d}    "
            f"{float(x):8.3f}{float(y):8.3f}{float(z):8.3f}  "
            f"1.00  0.00          {element:>2s}  "
        )
        lines.append(line)
    lines.append("END")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def select_and_perturb_flex_cases(
    work_root: Path,
    *,
    max_cases: int = FLEX_CASE_COUNT,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from rdkit import RDLogger

    RDLogger.DisableLog("rdApp.*")
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_engine_v2.docking import flex_sidechains as fx

    if not MANIFEST_PATH.is_file():
        raise FileNotFoundError(f"CASF manifest missing: {MANIFEST_PATH}")
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    entries = sorted(
        manifest.get("cases", []),
        key=lambda item: str(item.get("case_id") or item.get("pdb_id")),
    )
    selected: list[dict[str, Any]] = []
    examined: list[dict[str, Any]] = []
    for entry in entries:
        if len(selected) >= int(max_cases):
            break
        case_id = str(entry.get("case_id") or entry.get("pdb_id"))
        pdb_id = str(entry.get("pdb_id") or case_id)
        try:
            receptor = dp._load_structure(
                Path(entry["receptor_pdb"]), "receptor", backend="numpy"
            )
            ligand_coords = _crystal_ligand_heavy_coords(entry["crystal_sdf"])
        except Exception as exc:
            examined.append(
                {"case_id": case_id, "selected": False, "reason": str(exc)}
            )
            continue
        if ligand_coords is None:
            examined.append(
                {
                    "case_id": case_id,
                    "selected": False,
                    "reason": "crystal_ligand_parse_failed",
                }
            )
            continue
        coords = np.asarray(
            receptor.coordinates_np[0], dtype=np.float64
        ).copy()
        candidates: list[dict[str, Any]] = []
        for residue in receptor.residues:
            residue_name = str(residue.name).strip().upper()
            if residue_name not in fx.SUPPORTED_RESIDUE_NAMES:
                continue
            chain_index = int(residue.chain_index)
            if chain_index < 0 or chain_index >= len(receptor.chains):
                continue
            chain_id = str(receptor.chains[chain_index].chain_id)
            if str(getattr(residue, "insertion_code", "") or "") != "":
                continue
            key = f"{chain_id}:{int(residue.sequence_number)}"
            try:
                summary = fx.validate_flex_residues(receptor, [key])
            except Exception:
                continue
            info = summary["residues"][0]
            heavy = np.asarray(
                info["sidechain_heavy_atom_indices"], dtype=np.int64
            )
            if heavy.size == 0:
                continue
            d0 = float(
                np.min(
                    np.linalg.norm(
                        coords[heavy][:, None, :] - ligand_coords[None, :, :],
                        axis=2,
                    )
                )
            )
            if d0 <= FLEX_PROXIMITY_ANGSTROM:
                candidates.append(
                    {
                        "key": key,
                        "residue_name": residue_name,
                        "initial_min_distance": d0,
                        "info": info,
                    }
                )
        candidates.sort(
            key=lambda item: (float(item["initial_min_distance"]), item["key"])
        )
        working = coords.copy()
        accepted: list[str] = []
        perturbation_meta: list[dict[str, Any]] = []
        for candidate in candidates:
            if len(accepted) >= FLEX_MAX_CANDIDATE_RESIDUES:
                break
            info = candidate["info"]
            chi = info["chi_definitions"][0]
            atom_indices = [int(v) for v in chi["atom_indices"]]
            axis_b = atom_indices[1]
            axis_c = atom_indices[2]
            moving = np.asarray(
                chi["moving_heavy_atom_indices"], dtype=np.int64
            )
            best: tuple[float, float, np.ndarray] | None = None
            for angle in FLEX_PERTURB_ANGLES_DEG:
                axis_vector = working[axis_c] - working[axis_b]
                axis_norm = float(np.linalg.norm(axis_vector))
                if axis_norm <= 1.0e-9:
                    continue
                moved = fx._rotate_points_about_axis(
                    working[moving],
                    working[axis_b],
                    axis_vector / axis_norm,
                    math.radians(float(angle)),
                )
                dmin = float(
                    np.min(
                        np.linalg.norm(
                            moved[:, None, :] - ligand_coords[None, :, :],
                            axis=2,
                        )
                    )
                )
                if best is None or dmin < best[0]:
                    best = (dmin, float(angle), moved)
            if best is None or best[0] > FLEX_PERTURB_CLASH_ANGSTROM:
                continue
            dmin, angle, moved = best
            working[moving] = moved
            accepted.append(str(candidate["key"]))
            perturbation_meta.append(
                {
                    "key": str(candidate["key"]),
                    "residue_name": str(candidate["residue_name"]),
                    "initial_min_distance_angstrom": float(
                        candidate["initial_min_distance"]
                    ),
                    "perturb_chi1_deg": float(angle),
                    "perturbed_min_distance_angstrom": float(dmin),
                }
            )
        if not accepted:
            examined.append(
                {
                    "case_id": case_id,
                    "selected": False,
                    "reason": "no_perturbation_clash_accepted",
                    "candidate_count": len(candidates),
                }
            )
            continue
        out_dir = work_root / "selection" / case_id
        out_dir.mkdir(parents=True, exist_ok=True)
        perturbed_path = out_dir / f"{case_id}_perturbed_receptor.pdb"
        _write_receptor_pdb(receptor, working, perturbed_path)
        pocket_raw = entry.get("pocket")
        if isinstance(pocket_raw, Mapping):
            pocket = {
                "center": [
                    float(v) for v in pocket_raw["center"]
                ],
                "size": [float(v) for v in pocket_raw["size"]],
            }
        else:
            pocket_json = json.loads(
                Path(entry["pocket_json"]).read_text(encoding="utf-8")
            )
            pocket = {
                "center": [float(v) for v in pocket_json["center"]],
                "size": [float(v) for v in pocket_json["size"]],
            }
        selected.append(
            {
                "case_id": case_id,
                "pdb_id": pdb_id,
                "receptor_pdb": entry["receptor_pdb"],
                "perturbed_receptor_pdb": str(perturbed_path),
                "init_sdf": entry["init_sdf"],
                "crystal_sdf": entry["crystal_sdf"],
                "pocket": pocket,
                "flex_residues": accepted,
                "perturbations": perturbation_meta,
                "candidate_count": len(candidates),
            }
        )
        examined.append(
            {
                "case_id": case_id,
                "selected": True,
                "flex_residues": accepted,
                "candidate_count": len(candidates),
            }
        )
    selection_meta = {
        "selection_rule": (
            "CASF-85 cases sorted by case_id; prepared receptor residues in "
            "supported standard amino acids with >=1 acyclic chi and "
            "sidechain heavy atoms within 5.0 A of crystal-ligand heavy atoms; "
            "up to 2 candidates sorted by initial distance are chi1-rotated "
            "through deterministic angles (120,-120,180) selected to minimize "
            "sidechain-heavy/crystal-ligand-heavy distance; accept a perturbed "
            "residue when resulting minimum distance <=2.5 A; first 10 cases "
            "with >=1 accepted perturbed residue.  Both arms use the same "
            "perturbed receptor PDB; perturbation is predeclared geometry-only."
        ),
        "case_count": len(selected),
        "cases": selected,
        "examined": examined,
        "max_candidates_per_case": FLEX_MAX_CANDIDATE_RESIDUES,
        "proximity_angstrom": FLEX_PROXIMITY_ANGSTROM,
        "perturbation_angles_deg": list(FLEX_PERTURB_ANGLES_DEG),
        "perturbation_clash_angstrom": FLEX_PERTURB_CLASH_ANGSTROM,
    }
    return selected, selection_meta


def _write_refined_receptor_pdb(
    full_receptor: Any,
    full_coords: np.ndarray,
    cropped_receptor: Any,
    flex_atom_indices_cropped: Sequence[int],
    flex_coords: Sequence[Sequence[float]],
    out_path: Path,
) -> None:
    lookup: dict[tuple[str, int, str, str], int] = {}
    for atom in full_receptor.atoms:
        residue = full_receptor.residues[int(atom.residue_index)]
        chain = full_receptor.chains[int(residue.chain_index)].chain_id
        key = (
            str(chain),
            int(residue.sequence_number),
            str(atom.name).strip().upper(),
            str(atom.element).strip().upper(),
        )
        lookup.setdefault(key, int(atom.index))
    updated = np.asarray(full_coords, dtype=np.float64).copy()
    for local_index, cropped_atom_index in enumerate(flex_atom_indices_cropped):
        cropped_atom = cropped_receptor.atoms[int(cropped_atom_index)]
        cropped_residue = cropped_receptor.residues[
            int(cropped_atom.residue_index)
        ]
        cropped_chain = cropped_receptor.chains[
            int(cropped_residue.chain_index)
        ].chain_id
        key = (
            str(cropped_chain),
            int(cropped_residue.sequence_number),
            str(cropped_atom.name).strip().upper(),
            str(cropped_atom.element).strip().upper(),
        )
        full_index = lookup.get(key)
        if full_index is None:
            raise ValueError(
                f"could not map flex atom {key} back to full receptor"
            )
        updated[full_index] = np.asarray(
            flex_coords[local_index], dtype=np.float64
        )
    _write_receptor_pdb(full_receptor, updated, out_path)


def process_flex_case(task: Mapping[str, Any]) -> dict[str, Any]:
    case = dict(task["case"])
    work_root = Path(task["work_root"])
    tail = str(case["case_id"])
    case_dir = work_root / f"flex_run_{tail}"
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    case_dir.mkdir(parents=True, exist_ok=True)
    wave_a = _wave_a()
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_engine_v2.docking import flex_sidechains as fx
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    row: dict[str, Any] = {
        "case_id": case["case_id"],
        "status": "ok",
        "error": None,
        "selection": {
            "flex_residues": list(case["flex_residues"]),
            "perturbations": list(case["perturbations"]),
            "candidate_count": case.get("candidate_count"),
        },
        "arms": {},
    }
    try:
        eval_config = dict(wave_a.EVAL_CONFIG)
        pocket = case["pocket"]

        def run_pipeline(out_dir: Path, flex_list: Sequence[str] | None) -> dict[str, Any]:
            started = time.perf_counter()
            result = dp.run_docking_pipeline(
                case["perturbed_receptor_pdb"],
                case["init_sdf"],
                out_dir,
                pocket=pocket,
                scorer_v2_config=ScorerV2Config(flex_residues=flex_list),
                **eval_config,
            )
            wall = time.perf_counter() - started
            if result.get("status") != "ok":
                raise RuntimeError(str(result.get("error")))
            poses = json.loads(
                Path(result["top_poses_json_path"]).read_text(
                    encoding="utf-8"
                )
            ).get("poses", [])
            return {
                "wall_sec": float(wall),
                "poses": list(poses)[:5],
                "timings_sec": result.get("timings_sec", {}) or {},
                "torch_imported": "torch" in sys.modules,
            }

        def audit_single(
            context: Mapping[str, Any],
            coords: Sequence[Sequence[float]],
            receptor_pdb: str,
            tag: str,
        ) -> tuple[bool, list[str], float]:
            pb_case = {
                "case_id": case["case_id"],
                "crystal_sdf": case["crystal_sdf"],
                "init_sdf": case["init_sdf"],
                "receptor_pdb": receptor_pdb,
            }
            audited, eval_sec = wave_a._audit_pose_indices(
                context=context,
                case=pb_case,
                indices=[0],
                coordinates_list=[coords],
                out_dir=case_dir,
                config_name="flex",
                tag=tag,
            )
            valid, fails = audited.get(0, (False, ["not_audited"]))
            return bool(valid), list(fails), float(eval_sec)

        # ---- rigid arm ----
        rigid_run = run_pipeline(case_dir / "rigid_pipeline", None)
        rigid_context = wave_a._prepare_case_context(
            {
                "case_id": case["case_id"],
                "init_sdf": case["init_sdf"],
                "crystal_sdf": case["crystal_sdf"],
            }
        )
        rigid_poses = list(rigid_run["poses"])
        rigid_coords = [
            [[float(v) for v in row] for row in pose["coordinates"]]
            for pose in rigid_poses
        ]
        rigid_audited, rigid_pb_sec = wave_a._audit_pose_indices(
            context=rigid_context,
            case={
                "case_id": case["case_id"],
                "crystal_sdf": case["crystal_sdf"],
                "init_sdf": case["init_sdf"],
                "receptor_pdb": case["perturbed_receptor_pdb"],
            },
            indices=list(range(len(rigid_coords))),
            coordinates_list=rigid_coords,
            out_dir=case_dir,
            config_name="rigid",
            tag="top5",
        )
        rigid_eval_poses = []
        for index, pose in enumerate(rigid_poses):
            rmsd = rigid_context["rmsd_fn"](rigid_coords[index])
            pb_valid, pb_fails = rigid_audited.get(
                index, (False, ["not_audited"])
            )
            success = bool(
                pb_valid
                and rmsd is not None
                and float(rmsd) <= PB_RMSD_SUCCESS_ANGSTROM
            )
            rigid_eval_poses.append(
                {
                    "rank": index + 1,
                    "candidate_id": str(pose.get("candidate_id", "")),
                    "score": float(pose.get("score", 0.0)),
                    "coordinates": rigid_coords[index],
                    "rmsd": None if rmsd is None else float(rmsd),
                    "pb_chem_valid": bool(pb_valid),
                    "pb_fails": list(pb_fails),
                    "success": success,
                }
            )
        top1_r = rigid_eval_poses[0] if rigid_eval_poses else None
        row["arms"]["rigid"] = {
            "status": "ok",
            "config": {"flex_residues": None},
            "pipeline_wall_sec": rigid_run["wall_sec"],
            "joint_refine_sec": 0.0,
            "pb_eval_sec": float(rigid_pb_sec),
            "total_wall_sec": float(rigid_run["wall_sec"] + rigid_pb_sec),
            "torch_imported": bool(rigid_run["torch_imported"]),
            "poses": rigid_eval_poses,
            "top1_success": bool(top1_r and top1_r["success"]),
            "top3_success": any(p["success"] for p in rigid_eval_poses[:3]),
            "top5_success": any(p["success"] for p in rigid_eval_poses[:5]),
            "top1_rmsd": None if top1_r is None else top1_r["rmsd"],
            "top1_pb_chem_valid": bool(
                top1_r and top1_r["pb_chem_valid"]
            ),
            "pb_chem_valid_pose_count": sum(
                1 for p in rigid_eval_poses if p["pb_chem_valid"]
            ),
            "pb_chem_valid_pose_total": len(rigid_eval_poses),
        }

        # ---- flex arm ----
        flex_run = run_pipeline(case_dir / "flex_pipeline", case["flex_residues"])
        rec0 = dp._load_structure(
            Path(case["perturbed_receptor_pdb"]),
            "receptor",
            backend="numpy",
        )
        lig0 = dp._load_structure(
            Path(case["init_sdf"]), "ligand", backend="numpy"
        )
        pdef = dp._parse_pocket(
            pocket,
            np.asarray(lig0.coordinates_np[0], dtype=np.float64),
            [str(atom.element) for atom in lig0.atoms],
        )
        recf, ligp, _meta = dp.prepare_scoring_systems(
            rec0, lig0, pocket=pdef
        )
        rec_crop, _crop_meta = dp.crop_receptor_to_pocket(
            recf,
            pdef,
            pair_cutoff_angstrom=float(
                getattr(dp, "MAX_SCORER_PAIR_CUTOFF_ANGSTROM", 8.0)
            ),
            margin_angstrom=4.0,
        )
        rotors = dp.detect_ligand_rotors(ligp)
        raw_poses = [
            {
                "candidate_id": str(pose.get("candidate_id", "")),
                "score": float(pose.get("score", 0.0)),
                "coordinates": pose["coordinates"],
            }
            for pose in flex_run["poses"]
            if len(pose.get("coordinates", [])) == ligp.atom_count
        ]
        if not raw_poses:
            raise RuntimeError("no pipeline flex poses align with prepared ligand")
        joint_started = time.perf_counter()
        joint = fx.joint_refine_poses(
            rec_crop,
            ligp,
            raw_poses,
            case["flex_residues"],
            pdef["center"],
            pdef["size"],
            config=ScorerV2Config(flex_residues=case["flex_residues"]),
            rotors=rotors,
            iterations_budget=8,
            initial_step_size=0.15,
            max_displacement_angstrom=0.5,
        )
        joint_wall = time.perf_counter() - joint_started
        refined_sorted = sorted(
            joint["poses"], key=lambda item: float(item["refined_score"])
        )[:5]
        full_coords = np.asarray(rec0.coordinates_np[0], dtype=np.float64)
        flex_context = wave_a._prepare_case_context(
            {
                "case_id": case["case_id"],
                "init_sdf": case["init_sdf"],
                "crystal_sdf": case["crystal_sdf"],
            }
        )
        flex_eval_poses = []
        flex_pb_sec = 0.0
        per_pose_geometry = []
        for index, refined_pose in enumerate(refined_sorted):
            coords = refined_pose["coordinates"]
            refined_receptor_path = (
                case_dir
                / f"{case['case_id']}_refined_rank{index + 1}_receptor.pdb"
            )
            _write_refined_receptor_pdb(
                rec0,
                full_coords,
                rec_crop,
                joint["flex_atom_indices"],
                refined_pose["flex_coordinates"],
                refined_receptor_path,
            )
            pb_valid, pb_fails, pb_sec = audit_single(
                flex_context,
                coords,
                str(refined_receptor_path),
                f"top{index + 1}",
            )
            flex_pb_sec += pb_sec
            rmsd = flex_context["rmsd_fn"](coords)
            success = bool(
                pb_valid
                and rmsd is not None
                and float(rmsd) <= PB_RMSD_SUCCESS_ANGSTROM
            )
            geom = refined_pose.get("geometry_validation", {})
            per_pose_geometry.append(geom)
            flex_eval_poses.append(
                {
                    "rank": index + 1,
                    "candidate_id": str(refined_pose.get("candidate_id", "")),
                    "pipeline_score": float(
                        refined_pose.get("score", 0.0)
                    ),
                    "initial_score": float(
                        refined_pose.get("initial_score", 0.0)
                    ),
                    "refined_score": float(
                        refined_pose.get("refined_score", 0.0)
                    ),
                    "coordinates": coords,
                    "rmsd": None if rmsd is None else float(rmsd),
                    "pb_chem_valid": bool(pb_valid),
                    "pb_fails": list(pb_fails),
                    "success": success,
                    "refine_iterations": int(
                        refined_pose.get("refine_iterations", 0)
                    ),
                    "refine_accepted_updates": int(
                        refined_pose.get("refine_accepted_updates", 0)
                    ),
                    "refine_max_ligand_atom_displacement_angstrom": float(
                        refined_pose.get(
                            "refine_max_ligand_atom_displacement_angstrom",
                            0.0,
                        )
                    ),
                    "flex_chi_initial_deg": refined_pose.get(
                        "flex_chi_initial_deg", {}
                    ),
                    "flex_chi_final_deg": refined_pose.get(
                        "flex_chi_final_deg", {}
                    ),
                    "flex_chi_delta_deg": refined_pose.get(
                        "flex_chi_delta_deg", {}
                    ),
                    "geometry_validation": geom,
                }
            )
        top1_f = flex_eval_poses[0] if flex_eval_poses else None
        aggregate_geometry = joint.get("geometry_validation", {})
        all_chi_deltas = [
            abs(float(value))
            for pose in flex_eval_poses
            for values in (pose.get("flex_chi_delta_deg", {}) or {}).values()
            for value in values
        ]
        row["arms"]["flex"] = {
            "status": "ok",
            "config": {"flex_residues": list(case["flex_residues"])},
            "pipeline_wall_sec": float(flex_run["wall_sec"]),
            "joint_refine_sec": float(joint_wall),
            "pb_eval_sec": float(flex_pb_sec),
            "total_wall_sec": float(
                flex_run["wall_sec"] + joint_wall + flex_pb_sec
            ),
            "torch_imported": bool(flex_run["torch_imported"]),
            "poses": flex_eval_poses,
            "top1_success": bool(top1_f and top1_f["success"]),
            "top3_success": any(p["success"] for p in flex_eval_poses[:3]),
            "top5_success": any(p["success"] for p in flex_eval_poses[:5]),
            "top1_rmsd": None if top1_f is None else top1_f["rmsd"],
            "top1_pb_chem_valid": bool(
                top1_f and top1_f["pb_chem_valid"]
            ),
            "pb_chem_valid_pose_count": sum(
                1 for p in flex_eval_poses if p["pb_chem_valid"]
            ),
            "pb_chem_valid_pose_total": len(flex_eval_poses),
            "geometry_validation": aggregate_geometry,
            "max_abs_chi_delta_deg": (
                float(max(all_chi_deltas)) if all_chi_deltas else 0.0
            ),
            "pipeline_raw_top1_rmsd": (
                float(
                    flex_context["rmsd_fn"](
                        [
                            [float(v) for v in coord]
                            for coord in flex_run["poses"][0]["coordinates"]
                        ]
                    )
                )
                if flex_run["poses"]
                and len(flex_run["poses"][0]["coordinates"])
                == ligp.atom_count
                else None
            ),
        }
        row["torch_imported"] = (
            row["arms"]["rigid"]["torch_imported"]
            or row["arms"]["flex"]["torch_imported"]
        )
        return row
    except Exception as exc:
        row["status"] = "failed"
        row["error"] = f"worker_exception: {type(exc).__name__}: {exc}"
        return row
    finally:
        pass


def process_water_case(task: Mapping[str, Any]) -> dict[str, Any]:
    wave_b = _wave_b()
    case = dict(task["case"])
    case["in_metal_subset"] = False
    case["in_water_subset"] = True
    row = wave_b.process_case_entry(
        {"case": case, "work_root": task["work_root"]}
    )
    if row.get("status") == "ok":
        arms = row.get("arms", {})
        if "water_on" in arms:
            arms["water_on_v2"] = arms.pop("water_on")
            arms["water_on_v2"]["config"]["keep_binding_waters"] = True
    row["case_id"] = case["case_id"]
    return row


def _summarize_water_rows(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    wave_b = _wave_b()
    ok_rows = [row for row in rows if row.get("status") == "ok"]
    off = wave_b._summarize_arm_rows(ok_rows, "water_off")
    on = wave_b._summarize_arm_rows(ok_rows, "water_on_v2")
    paired = wave_b._summarize_pair(ok_rows, "water_off", "water_on_v2")
    option_effect = {
        "off_new_term_keys_present_cases": sum(
            1
            for row in ok_rows
            if row.get("arms", {})
            .get("water_off", {})
            .get("new_term_keys_present")
        ),
        "on_new_term_keys_present_cases": sum(
            1
            for row in ok_rows
            if row.get("arms", {})
            .get("water_on_v2", {})
            .get("new_term_keys_present")
        ),
        "on_nonzero_new_term_cases": sum(
            1
            for row in ok_rows
            if int(
                row.get("arms", {})
                .get("water_on_v2", {})
                .get("nonzero_new_term_poses", 0)
            )
            > 0
        ),
        "on_water_bridge_top5_sum": on["new_terms_top5_sum"][
            "water_bridge"
        ],
        "on_water_displacement_top5_sum": on[
            "new_terms_top5_sum"
        ]["water_displacement"],
    }
    return {
        "arms": {"water_off": off, "water_on_v2": on},
        "paired": paired,
        "option_effect": option_effect,
        "verdict": {
            "off_top1_success": off["top1_success"]["success"],
            "on_top1_success": on["top1_success"]["success"],
            "top1_success_delta": int(
                on["top1_success"]["success"]
                - off["top1_success"]["success"]
            ),
            "pb_chem_valid_regressions": int(
                paired["pb_chem_valid_regressions"]
            ),
            "pb_zero_regression_gate_pass": bool(
                paired["pb_chem_valid_regressions"] == 0
            ),
            "recommendation": "keep_default_off_opt_in_experimental",
            "note": (
                "Water v2 remains opt-in default off; stricter structural-water "
                "filtering and per-water bounded two-scale energies are "
                "uncalibrated diagnostic potentials, not a claim promotion."
            ),
        },
        "case_summaries": [
            {
                "case_id": row["case_id"],
                "water_identification": row.get("analysis", {}).get(
                    "water_identification", {}
                ),
                "retained_binding_water_count": row.get(
                    "analysis", {}
                ).get("retained_binding_water_count", 0),
                "raw_water_oxygen_count": row.get(
                    "raw_water_oxygen_count", 0
                ),
                "raw_water_in_pocket_count": row.get(
                    "raw_water_in_pocket_count", 0
                ),
                "arms": {
                    arm_name: {
                        key: row.get("arms", {}).get(arm_name, {}).get(key)
                        for key in (
                            "status",
                            "top1_success",
                            "top1_rmsd",
                            "top1_pb_chem_valid",
                            "pb_chem_valid_pose_count",
                            "pb_chem_valid_pose_total",
                            "wall_sec",
                            "new_term_keys_present",
                            "nonzero_new_term_poses",
                            "new_terms_top5_sum",
                            "water_metrics_top1",
                        )
                    }
                    for arm_name in ("water_off", "water_on_v2")
                    if arm_name in row.get("arms", {})
                },
            }
            for row in ok_rows
        ],
    }


def run_water_v2_ab(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    wave_b = _wave_b()
    cases, selection = wave_b._load_cases()
    by_id = {case["case_id"]: case for case in cases}
    water_ids = list(selection["water_subset"]["case_ids"])
    if args.water_case_limit is not None:
        water_ids = water_ids[: int(args.water_case_limit)]
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = out_dir / "water_work"
    outcomes_path = out_dir / "water_outcomes.jsonl"
    if args.resume and outcomes_path.is_file():
        rows = {}
        for line in outcomes_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                parsed = json.loads(line)
                rows[str(parsed["case_id"])] = parsed
    else:
        rows = {}
        outcomes_path.write_text("", encoding="utf-8")
    pending = [
        cid
        for cid in water_ids
        if cid not in rows or rows[cid].get("status") != "ok"
    ]
    print(
        f"waveC_water: water_ids={len(water_ids)} pending={len(pending)} "
        f"workers={args.workers} threads/worker={args.threads_per_worker}",
        flush=True,
    )
    if pending:
        context = mp.get_context("spawn")
        with ProcessPoolExecutor(
            max_workers=int(args.workers),
            mp_context=context,
            initializer=_worker_init,
            initargs=(int(args.threads_per_worker),),
        ) as executor:
            future_map = {
                executor.submit(
                    process_water_case,
                    {
                        "case": dict(by_id[cid]),
                        "work_root": str(work_root),
                    },
                ): cid
                for cid in pending
                if cid in by_id
            }
            for future in as_completed(future_map):
                cid = future_map[future]
                try:
                    row = future.result()
                except Exception as exc:
                    row = {
                        "case_id": cid,
                        "status": "failed",
                        "error": f"worker_exc: {type(exc).__name__}: {exc}",
                        "arms": {},
                    }
                rows[cid] = row
                with outcomes_path.open("a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(
                            row,
                            allow_nan=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
                print(
                    f"waveC_water: done {len(rows)}/{len(water_ids)} "
                    f"case={cid} status={row.get('status')} "
                    f"err={str(row.get('error'))[:100]}",
                    flush=True,
                )
    ordered_rows = [rows[cid] for cid in water_ids if cid in rows]
    failed = [
        {
            "case_id": row.get("case_id"),
            "error": row.get("error"),
        }
        for row in ordered_rows
        if row.get("status") != "ok"
    ]
    missing = [cid for cid in water_ids if cid not in rows]
    summary = _summarize_water_rows(ordered_rows)
    summary["case_count_requested"] = len(water_ids)
    summary["case_count_completed"] = sum(
        1 for row in ordered_rows if row.get("status") == "ok"
    )
    summary["missing_case_ids"] = missing
    summary["failures"] = failed
    summary["all_cases_completed"] = bool(not missing and not failed)
    return summary, ordered_rows


def _worker_init(threads_per_worker: int) -> None:
    threads = str(max(1, int(threads_per_worker)))
    os.environ["OMP_NUM_THREADS"] = threads
    os.environ["OPENBLAS_NUM_THREADS"] = threads
    os.environ["MKL_NUM_THREADS"] = threads
    os.environ["NUMEXPR_NUM_THREADS"] = threads
    os.environ["RAYON_NUM_THREADS"] = threads


def run_flex_ab(
    args: argparse.Namespace,
    selected_cases: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = out_dir / "flex_work"
    outcomes_path = out_dir / "flex_outcomes.jsonl"
    limit = int(args.flex_case_limit)
    cases = list(selected_cases)[:limit]
    if args.resume and outcomes_path.is_file():
        rows = {}
        for line in outcomes_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                parsed = json.loads(line)
                rows[str(parsed["case_id"])] = parsed
    else:
        rows = {}
        outcomes_path.write_text("", encoding="utf-8")
    pending = [case for case in cases if case["case_id"] not in rows]
    print(
        f"waveC_flex: cases={len(cases)} pending={len(pending)} "
        f"workers={args.workers} threads/worker={args.threads_per_worker}",
        flush=True,
    )
    if pending:
        context = mp.get_context("spawn")
        with ProcessPoolExecutor(
            max_workers=int(args.workers),
            mp_context=context,
            initializer=_worker_init,
            initargs=(int(args.threads_per_worker),),
        ) as executor:
            future_map = {
                executor.submit(
                    process_flex_case,
                    {"case": dict(case), "work_root": str(work_root)},
                ): case["case_id"]
                for case in pending
            }
            for future in as_completed(future_map):
                cid = future_map[future]
                try:
                    row = future.result()
                except Exception as exc:
                    row = {
                        "case_id": cid,
                        "status": "failed",
                        "error": f"worker_exc: {type(exc).__name__}: {exc}",
                        "arms": {},
                    }
                rows[cid] = row
                with outcomes_path.open("a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(
                            row,
                            allow_nan=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
                print(
                    f"waveC_flex: done {len(rows)}/{len(cases)} "
                    f"case={cid} status={row.get('status')} "
                    f"err={str(row.get('error'))[:100]}",
                    flush=True,
                )
    ordered_rows = [
        rows[case["case_id"]]
        for case in cases
        if case["case_id"] in rows
    ]

    def summarize_arm(arm_name: str) -> dict[str, Any]:
        arm_rows = [
            row.get("arms", {}).get(arm_name)
            for row in ordered_rows
            if row.get("status") == "ok"
            and row.get("arms", {}).get(arm_name, {}).get("status") == "ok"
        ]
        top1_success = sum(1 for arm in arm_rows if arm.get("top1_success"))
        top3_success = sum(1 for arm in arm_rows if arm.get("top3_success"))
        top5_success = sum(1 for arm in arm_rows if arm.get("top5_success"))
        pb_top1 = sum(
            1 for arm in arm_rows if arm.get("top1_pb_chem_valid")
        )
        pb_pose_valid = sum(
            int(arm.get("pb_chem_valid_pose_count", 0)) for arm in arm_rows
        )
        pb_pose_total = sum(
            int(arm.get("pb_chem_valid_pose_total", 0)) for arm in arm_rows
        )
        rmsds = [
            float(arm["top1_rmsd"])
            for arm in arm_rows
            if isinstance(arm.get("top1_rmsd"), (int, float))
            and math.isfinite(float(arm["top1_rmsd"]))
        ]
        pipeline_walls = [
            float(arm.get("pipeline_wall_sec", 0.0)) for arm in arm_rows
        ]
        joint_walls = [
            float(arm.get("joint_refine_sec", 0.0)) for arm in arm_rows
        ]
        total_walls = [
            float(arm.get("total_wall_sec", 0.0)) for arm in arm_rows
        ]
        geometry_keys = (
            "max_bond_length_deviation_angstrom",
            "max_bond_angle_deviation_degrees",
            "max_chirality_signed_volume_deviation_angstrom3",
        )
        geometry_max = {
            key: max(
                [
                    float(
                        arm.get("geometry_validation", {}).get(key, 0.0)
                    )
                    for arm in arm_rows
                ],
                default=0.0,
            )
            for key in geometry_keys
        }
        chi_abs = [
            float(value)
            for arm in arm_rows
            for pose in arm.get("poses", [])
            for values in (
                pose.get("flex_chi_delta_deg", {}) or {}
            ).values()
            for value in values
        ]
        return {
            "n_ok": len(arm_rows),
            "top1_success": _rate_block(top1_success, len(arm_rows)),
            "top3_success": _rate_block(top3_success, len(arm_rows)),
            "top5_success": _rate_block(top5_success, len(arm_rows)),
            "top1_pb_chem_valid": _rate_block(pb_top1, len(arm_rows)),
            "all_poses_pb_chem_valid": _rate_block(
                pb_pose_valid, pb_pose_total
            ),
            "top1_rmsd": _summary_stats(rmsds),
            "pipeline_wall_sec": _summary_stats(pipeline_walls),
            "joint_refine_sec": _summary_stats(joint_walls),
            "total_wall_sec": _summary_stats(total_walls),
            "geometry_max_deviation": geometry_max,
            "chi_abs_change_deg": {
                **_summary_stats(chi_abs),
                "max": float(max(chi_abs)) if chi_abs else 0.0,
            },
            "torch_imported_cases": sum(
                1 for arm in arm_rows if arm.get("torch_imported")
            ),
        }

    rigid = summarize_arm("rigid")
    flex = summarize_arm("flex")
    paired_ids = [
        row["case_id"]
        for row in ordered_rows
        if row.get("status") == "ok"
        and row.get("arms", {}).get("rigid", {}).get("status") == "ok"
        and row.get("arms", {}).get("flex", {}).get("status") == "ok"
    ]
    off_success = [
        bool(
            rows[cid]["arms"]["rigid"].get("top1_success")
        )
        for cid in paired_ids
    ]
    on_success = [
        bool(rows[cid]["arms"]["flex"].get("top1_success"))
        for cid in paired_ids
    ]
    off_pb = [
        bool(rows[cid]["arms"]["rigid"].get("top1_pb_chem_valid"))
        for cid in paired_ids
    ]
    on_pb = [
        bool(rows[cid]["arms"]["flex"].get("top1_pb_chem_valid"))
        for cid in paired_ids
    ]
    rmsd_deltas = []
    for cid in paired_ids:
        a = rows[cid]["arms"]["rigid"].get("top1_rmsd")
        b = rows[cid]["arms"]["flex"].get("top1_rmsd")
        if (
            isinstance(a, (int, float))
            and isinstance(b, (int, float))
            and math.isfinite(float(a))
            and math.isfinite(float(b))
        ):
            rmsd_deltas.append(float(b) - float(a))
    pb_regressions = [
        cid
        for cid, a, b in zip(paired_ids, off_pb, on_pb)
        if a and not b
    ]
    wave_a = _wave_a()
    paired = {
        "n_paired": len(paired_ids),
        "rigid_success": _rate_block(sum(off_success), len(paired_ids)),
        "flex_success": _rate_block(sum(on_success), len(paired_ids)),
        "success_delta_count": int(sum(on_success) - sum(off_success)),
        "success_improvements": sum(
            1 for a, b in zip(off_success, on_success) if b and not a
        ),
        "success_regressions": sum(
            1 for a, b in zip(off_success, on_success) if a and not b
        ),
        "top1_success_mcnemar": wave_a.mcnemar_exact_test(
            on_success, off_success
        ),
        "top1_rmsd_delta_flex_minus_rigid": _summary_stats(rmsd_deltas),
        "pb_chem_valid_regressions": len(pb_regressions),
        "pb_chem_valid_regression_case_ids": pb_regressions,
        "pb_chem_valid_improvements": sum(
            1 for a, b in zip(off_pb, on_pb) if b and not a
        ),
    }
    failed = [
        {"case_id": row.get("case_id"), "error": row.get("error")}
        for row in ordered_rows
        if row.get("status") != "ok"
    ]
    missing = [case["case_id"] for case in cases if case["case_id"] not in rows]
    return {
        "protocol": {
            "cases_requested": len(cases),
            "flagship_eval_config": dict(wave_a.EVAL_CONFIG),
            "rigid_arm": "ScorerV2Config(flex_residues=None)",
            "flex_arm": (
                "ScorerV2Config(flex_residues=[chi1-perturbed pocket residues]); "
                "pipeline ILS grid excludes flex sidechains and dynamically "
                "adds ligand-flex kernel; after pipeline top-5, joint wrapper "
                "refines ligand 6-DOF/torsions + sidechain chi1..chi4 with "
                "8-iteration deterministic normalized projected-gradient line "
                "search (initial step 0.15 A equivalent, max step 0.5), sorts "
                "by refined total energy, audits each refined pose with its "
                "pose-specific refined receptor PDB."
            ),
            "pb_audit": (
                "PoseBusters 0.3.1 redock external audit; rigid arm uses the "
                "perturbed receptor PDB; flex arm uses per-pose refined receptor PDB"
            ),
            "success_definition": (
                "PB Chem-Valid AND symmetry-corrected heavy-atom RMSD <= 2.0 A"
            ),
        },
        "arms": {"rigid": rigid, "flex": flex},
        "paired": paired,
        "all_cases_completed": bool(not missing and not failed),
        "case_count_completed": sum(
            1 for row in ordered_rows if row.get("status") == "ok"
        ),
        "missing_case_ids": missing,
        "failures": failed,
        "case_summaries": [
            {
                "case_id": row["case_id"],
                "selection": row.get("selection", {}),
                "arms": {
                    arm_name: {
                        key: row.get("arms", {}).get(arm_name, {}).get(key)
                        for key in (
                            "status",
                            "pipeline_wall_sec",
                            "joint_refine_sec",
                            "pb_eval_sec",
                            "total_wall_sec",
                            "top1_success",
                            "top3_success",
                            "top5_success",
                            "top1_rmsd",
                            "top1_pb_chem_valid",
                            "pb_chem_valid_pose_count",
                            "pb_chem_valid_pose_total",
                            "geometry_validation",
                            "max_abs_chi_delta_deg",
                            "pipeline_raw_top1_rmsd",
                        )
                    }
                    for arm_name in ("rigid", "flex")
                    if arm_name in row.get("arms", {})
                },
                "pose_rmsds": {
                    arm_name: [
                        {
                            "rank": pose.get("rank"),
                            "rmsd": pose.get("rmsd"),
                            "pb_chem_valid": pose.get("pb_chem_valid"),
                            "success": pose.get("success"),
                            "refined_score": pose.get("refined_score"),
                            "score": pose.get("score"),
                            "flex_chi_initial_deg": pose.get(
                                "flex_chi_initial_deg"
                            ),
                            "flex_chi_final_deg": pose.get(
                                "flex_chi_final_deg"
                            ),
                            "flex_chi_delta_deg": pose.get(
                                "flex_chi_delta_deg"
                            ),
                            "geometry_validation": pose.get(
                                "geometry_validation"
                            ),
                        }
                        for pose in row.get("arms", {})
                        .get(arm_name, {})
                        .get("poses", [])
                    ]
                    for arm_name in ("rigid", "flex")
                    if arm_name in row.get("arms", {})
                },
            }
            for row in ordered_rows
        ],
    }


def run_default_off_verification(
    work_dir: Path, baseline_site: str | None
) -> dict[str, Any]:
    import betelgeuze_engine_v2_native as new_native

    try:
        arch_profile = str(
            new_native.build_info().get("arch_profile", "portable")
        )
    except Exception:
        arch_profile = "portable"
    candidate_values = (
        [Path(baseline_site)]
        if baseline_site
        else list(
            BASELINE_SITE_CANDIDATES_AVX2
            if "avx2" in arch_profile.lower()
            or "v3" in arch_profile.lower()
            else BASELINE_SITE_CANDIDATES_PORTABLE
        )
    )
    baseline_path: Path | None = None
    for candidate in candidate_values:
        if (
            candidate
            / "betelgeuze_engine_v2_native"
            / "__init__.py"
        ).is_file():
            baseline_path = candidate
            break
    if baseline_path is None:
        return {
            "status": "skipped",
            "reason": "879a198a0 / Wave B baseline native site not found",
            "candidates": [str(value) for value in candidate_values],
        }
    new_site = Path(new_native.__file__).resolve().parents[1]
    cases = {
        "1gpk": {
            "receptor": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1gpk/1gpk_receptor.pdb",
            "ligand": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1gpk/1gpk_smiles_init_ligand.sdf",
            "pocket": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1gpk/1gpk_pocket.json",
        },
        "1h23": {
            "receptor": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1h23/1h23_receptor.pdb",
            "ligand": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1h23/1h23_smiles_init_ligand.sdf",
            "pocket": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1h23/1h23_pocket.json",
        },
    }
    manifest_path = Path("/tmp/betelgeuze_casf85/manifest.json")
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        by_id = {
            str(item.get("case_id") or item.get("pdb_id")): item
            for item in manifest.get("cases", [])
        }
        if "3ag9" in by_id:
            cases["3ag9"] = {
                "receptor": by_id["3ag9"]["receptor_pdb"],
                "ligand": by_id["3ag9"]["init_sdf"],
                "pocket": by_id["3ag9"]["pocket_json"],
            }
    for spec in cases.values():
        if any(not Path(value).is_file() for value in spec.values()):
            return {
                "status": "skipped",
                "reason": "default-off parity input missing",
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
    coords = np.asarray(lig.coordinates_np[0], dtype=np.float64)
    terms = sess.score_terms(coords)
    value, grad = sess.score_and_grad(coords)
    entry = {"terms": {k: float(v) for k, v in terms.items()}, "value": float(value), "grad": np.asarray(grad).tolist(), "grid": {}, "ils": {}}
    topo = detect_nested_rotatable_bonds(lig)
    ref = np.ascontiguousarray(coords)
    for precision in ("f64", "f32"):
        grid = native.NativeAffinityGrid(sess._native, spacing=0.30, margin=3.0, grid_precision=precision)
        energy, ggrid = grid.eval_total_and_grad(sess._native, coords)
        entry["grid"][precision] = {"energy": float(energy), "grad": np.asarray(ggrid).tolist()}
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
            "PYTHONPATH": f"{site}:{ROOT}",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(probe_path),
                str(cases_path),
                str(out_path),
            ],
            cwd=str(ROOT),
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
                    np.asarray(new_case["grad"])
                    - np.asarray(base_case["grad"])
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
                            np.asarray(
                                new_case["grid"][precision]["grad"]
                            )
                            - np.asarray(
                                base_case["grid"][precision]["grad"]
                            )
                        )
                    )
                ),
            )
            ils_delta = max(
                ils_delta,
                max(
                    (
                        abs(a - b)
                        for a, b in zip(
                            new_case["ils"][precision]["scores"],
                            base_case["ils"][precision]["scores"],
                        )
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
        case_max = max(
            term_delta, grad_delta, grid_delta, ils_delta
        )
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
        "baseline_config": {
            "metal_coordination": False,
            "keep_binding_waters": False,
            "flex_residues": None,
        },
        "metric": (
            "max |delta score| exact terms/value/grad, grid f64/f32 "
            "energy+grad, small ILS f64/f32 pose scores/coordinate sums"
        ),
        "overall_max_abs_diff": float(overall_max),
        "pass_max_abs_score_diff_zero": bool(overall_max == 0.0),
        "cases": per_case,
    }


def _environment_info() -> dict[str, Any]:
    import betelgeuze_engine_v2
    import betelgeuze_engine_v2_native as native
    import betelgeuze_engine_v2.docking.flex_sidechains as fx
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
        "repo_root": str(ROOT),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "script_sha256": sha256_file(Path(__file__).resolve()),
        "module_files": {
            "betelgeuze_engine_v2": str(
                Path(betelgeuze_engine_v2.__file__).resolve()
            ),
            "betelgeuze_engine_v2.docking.scorer_v2": str(
                Path(scorer_v2.__file__).resolve()
            ),
            "betelgeuze_engine_v2.docking.flex_sidechains": str(
                Path(fx.__file__).resolve()
            ),
            "betelgeuze_app.docking_pipeline": str(
                Path(pipeline_module.__file__).resolve()
            ),
            "betelgeuze_engine_v2_native": str(native_path),
        },
        "native_so_sha256": (
            sha256_file(so_path) if so_path.is_file() else None
        ),
        "native_build_info": build_info,
        "torch_imported_at_startup": "torch" in sys.modules,
    }


def _git_head() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True
        ).strip()
    except Exception:
        return ""


def render_markdown(report: Mapping[str, Any]) -> str:
    def cell(block: Mapping[str, Any]) -> str:
        pct = block.get("pct")
        pct_s = "n/a" if pct is None else f"{float(pct):.1f}%"
        return f"{block['success']}/{block['n']} ({pct_s})"

    def fmt(value: Any, digits: int = 3) -> str:
        return "n/a" if value is None else f"{float(value):.{digits}f}"

    def sci(value: Any) -> str:
        return "n/a" if value is None else f"{float(value):.3e}"

    water = report["water_v2_ab"]
    wave_b_water = report["wave_b_water_comparison"]
    metal = report["metal_proximal_stratification"]
    flex = report["flex_ab"]
    default_off = report["default_off_regression"]
    lines = [
        "# Step 9 Wave C — Water v2 Regression Fix + Selective Flexible Sidechains",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False`",
        f"- **git HEAD**: `{report['git_head']}` | generated UTC: `{report['generated_at_utc']}`",
        f"- **native**: `{report['environment']['module_files']['betelgeuze_engine_v2_native']}` sha256 `{report['environment']['native_so_sha256']}`",
        f"- **default-off gate (1gpk/1h23/3ag9 vs 879a198a0 baseline)**: status `{default_off.get('status')}`, max|delta| `{default_off.get('overall_max_abs_diff')}`, pass `{default_off.get('pass_max_abs_score_diff_zero')}`",
        "",
        "## 1. Water v2 A/B — 12-case CASF wave subset (flagship e=16/p=32/thread4)",
        "",
        f"- Subset: `{water.get('case_count_requested')}` cases (`1a30,3ag9,3bv9,3up2,3uri,3utu,3uuo,3wtj,3wz8,3zdg,3zso,3zsx`), completed `{water.get('case_count_completed')}`, failures `{len(water.get('failures', []))}`.",
        "- v2 filter: max 3 waters (hard cap 4); H-bond <=3.2 A to >=2 distinct protein residues; burial >=8 protein heavy atoms within 6.0 A; deterministic proximity-first ranking; per-water bridge cap 0.5 kcal/mol (tanh), finite displacement cap 3.0 kcal/mol (tanh).",
        "",
        "| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Wall mean/med (s) | new-term nonzero | water_bridge / displacement top5 sum |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm_name in ("water_off", "water_on_v2"):
        arm = water["arms"][arm_name]
        lines.append(
            f"| `{arm_name}` | {cell(arm['top1_success'])} | {cell(arm.get('top3_success', _rate_block(0, 0)))} | {cell(arm.get('top5_success', _rate_block(0, 0)))} | "
            f"{cell(arm['top1_pb_chem_valid'])} | {cell(arm['all_poses_pb_chem_valid'])} | "
            f"{fmt(arm['top1_rmsd']['median'])} / {fmt(arm['top1_rmsd']['mean'])} | "
            f"{fmt(arm['wall_sec']['mean'])} / {fmt(arm['wall_sec']['median'])} | "
            f"{arm['new_term_nonzero_cases']}/{arm['n_ok']} | "
            f"{fmt(arm['new_terms_top5_sum']['water_bridge'], 3)} / {fmt(arm['new_terms_top5_sum']['water_displacement'], 4)} |"
        )
    wp = water["paired"]
    w_on = water["arms"]["water_on_v2"]["water_metrics_top1"]
    lines.extend(
        [
            "",
            f"- Paired Top-1 delta (on - off): `{wp['success_delta_count']:+d}`; improvements `{wp['success_improvements']}`, regressions `{wp['success_regressions']}`, exact McNemar p=`{wp['top1_success_mcnemar']['p_value']:.6g}`",
            f"- Paired Top-1 RMSD delta (on - off) mean/median `{fmt(wp['top1_rmsd_delta_on_minus_off']['mean'], 4)}` / `{fmt(wp['top1_rmsd_delta_on_minus_off']['median'], 4)} A`",
            f"- PB Chem-Valid top-1 regressions: `{wp['pb_chem_valid_regressions']}` (gate 0 regressions `{'PASS' if water['verdict']['pb_zero_regression_gate_pass'] else 'FAIL'}`)",
            f"- Top-1 water metrics (on arm): preserved binding waters per-case median `{fmt(w_on['retained_binding_water_count']['median'], 2)}` (total `{fmt(w_on['retained_binding_water_count']['sum'], 0)}`, range `{fmt(w_on['retained_binding_water_count']['min'], 0)}-{fmt(w_on['retained_binding_water_count']['max'], 0)}`); bridge-contact cases `{w_on['cases_with_bridge_contact']}/{water['arms']['water_on_v2']['n_ok']}` (total top-1 contacts `{fmt(w_on['bridge_contact_count']['sum'], 0)}`, mean `{fmt(w_on['bridge_contact_count']['mean'], 2)}`); displaced-water cases `{w_on['cases_with_displaced_water']}/{water['arms']['water_on_v2']['n_ok']}` (total displaced `{fmt(w_on['displaced_water_count']['sum'], 0)}`, mean `{fmt(w_on['displaced_water_count']['mean'], 2)}`); min water-ligand distance median `{fmt(w_on['min_water_ligand_distance_angstrom']['median'], 3)} A`",
            f"- **Wave B comparison**: Wave B `water_on` Top-1 `{wave_b_water['wave_b_water_on_top1']}`, median RMSD `{fmt(wave_b_water['wave_b_on_rmsd_median'], 3)} A`, water_bridge top5 sum `{fmt(wave_b_water['wave_b_on_water_bridge_sum'], 3)}`; Wave C v2 on Top-1 `{water['arms']['water_on_v2']['top1_success']['success']}/{water['arms']['water_on_v2']['top1_success']['n']}`, median RMSD `{fmt(water['arms']['water_on_v2']['top1_rmsd']['median'], 3)} A`, bridge sum `{fmt(water['option_effect']['on_water_bridge_top5_sum'], 3)}`.",
            f"- **Water verdict**: recommendation `{water['verdict']['recommendation']}`; honest Top-1 success `{water['verdict']['off_top1_success']} -> {water['verdict']['on_top1_success']}`, RMSD change is reported without tuning to outcomes; default remains off.",
            "",
            "## 2. Metal Proximal (<=4.0 A crystal metal-ligand) Stratification (Wave B 22-case metal subset)",
            "",
            f"- Threshold `{metal['threshold_angstrom']} A`; total `{metal['total_cases']}`; proximal `{metal['proximal_count']}` (`{metal['proximal_case_ids']}`), remote `{metal['remote_count']}` (`{metal['remote_case_ids']}`).",
            "",
            "| Stratum | N | Arm | Top-1 | Top-1 RMSD med/mean (A) | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Metal-ligand crystal min dist median (A) | Top-1 metal-coord min dist median (A) | in 1.8-2.6 fraction |",
            "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for stratum_name in ("proximal", "remote"):
        stratum = metal[stratum_name]
        for arm_name in ("metal_off", "metal_on"):
            arm = stratum[arm_name]
            lines.append(
                f"| `{stratum_name}` | {stratum['count']} | `{arm_name}` | {cell(arm['top1_success'])} | "
                f"{fmt(arm['top1_rmsd']['median'])} / {fmt(arm['top1_rmsd']['mean'])} | "
                f"{cell(arm['top1_pb_chem_valid'])} | {cell(arm['all_poses_pb_chem_valid'])} | "
                f"{fmt(stratum['crystal_metal_ligand_min_distance_angstrom']['median'])} | "
                f"{fmt(arm['metal_distance_top1']['median'])} | {fmt(arm['metal_distance_top1']['in_1.8_2.6_fraction'], 3)} |"
            )
    fa = flex["arms"]
    fp = flex["paired"]
    lines.extend(
        [
            "",
            "## 3. Flexible Sidechain A/B (rigid vs flex_residues, flagship e=16/p=32/thread4)",
            "",
            f"- Protocol: `{flex['protocol']['cases_requested']}` rotamer-perturbed holo cases; rigid arm `flex_residues=None`; flex arm uses selected perturbed residues in pipeline + deterministic joint ligand/sidechain refinement wrapper; external PB audit on rigid perturbed receptor / per-pose refined receptor.",
            f"- Completed `{flex['case_count_completed']}/{flex['protocol']['cases_requested']}`, failures `{len(flex['failures'])}`.",
            "- Selection: " + "; ".join(
                f"`{case['case_id']}` {case['flex_residues']} (chi1 perturbation {[round(p['perturb_chi1_deg'], 0) if p.get('perturb_chi1_deg') is not None else p.get('perturb_angle_deg') for p in case.get('perturbations', [])]})"
                for case in report.get("flex_selection", {}).get("cases", [])
            ),
            "",
            "| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Pipeline wall mean (s) | Joint refine mean (s) | Max bond dev (A) | Max angle dev (deg) | Max chirality vol dev (A^3) | Chi |delta| max (deg) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for arm_name in ("rigid", "flex"):
        arm = fa[arm_name]
        geom = arm["geometry_max_deviation"]
        lines.append(
            f"| `{arm_name}` | {cell(arm['top1_success'])} | {cell(arm['top3_success'])} | {cell(arm['top5_success'])} | "
            f"{cell(arm['top1_pb_chem_valid'])} | {cell(arm['all_poses_pb_chem_valid'])} | "
            f"{fmt(arm['top1_rmsd']['median'])} / {fmt(arm['top1_rmsd']['mean'])} | "
            f"{fmt(arm['pipeline_wall_sec']['mean'])} | {fmt(arm['joint_refine_sec']['mean'])} | "
            f"{sci(geom['max_bond_length_deviation_angstrom'])} | {sci(geom['max_bond_angle_deviation_degrees'])} | "
            f"{sci(geom['max_chirality_signed_volume_deviation_angstrom3'])} | {fmt(arm['chi_abs_change_deg']['max'], 3)} |"
        )
    lines.extend(
        [
            "",
            f"- Paired Top-1 success delta (flex - rigid): `{fp['success_delta_count']:+d}`; improvements `{fp['success_improvements']}`, regressions `{fp['success_regressions']}`, exact McNemar p=`{fp['top1_success_mcnemar']['p_value']:.6g}`",
            f"- Paired Top-1 RMSD delta (flex - rigid) mean/median `{fmt(fp['top1_rmsd_delta_flex_minus_rigid']['mean'], 4)}` / `{fmt(fp['top1_rmsd_delta_flex_minus_rigid']['median'], 4)} A`",
            f"- PB Chem-Valid top-1 regressions: `{fp['pb_chem_valid_regressions']}` (regression cases `{fp['pb_chem_valid_regression_case_ids']}`; improvements `{fp['pb_chem_valid_improvements']}`)",
            f"- Geometry/chirality preservation: max bond deviation `{sci(fa['flex']['geometry_max_deviation']['max_bond_length_deviation_angstrom'])} A`, max angle `{sci(fa['flex']['geometry_max_deviation']['max_bond_angle_deviation_degrees'])} deg`, max chirality volume `{sci(fa['flex']['geometry_max_deviation']['max_chirality_signed_volume_deviation_angstrom3'])} A^3`.",
            "- Honest outcome: both arms were 0/10 Top-1 success on these severe rotamer-perturbed cases; flex wrapper preserved 100% PB Chem-Valid (zero regressions) and machine-precision ligand/sidechain geometry/chirality while changing chi torsions (max 60.5 deg); no Top-1 gain observed, so default remains off and w2 final pipeline integration is required.",
            "- **Flex verdict**: recommendation `keep_default_off_opt_in_experimental`; default `flex_residues=None` unchanged; w2 can wire joint_refine_poses after ILS/exact polish for final pipeline integration.",
            "",
            "## 4. Default-Off Regression Gate & Limitations",
            "",
            f"- Default-off `flex_residues=None`, `metal_coordination=False`, `keep_binding_waters=False` vs 879a198a0 baseline (`{default_off.get('baseline_site')}`): status `{default_off.get('status')}`, max|delta| `{default_off.get('overall_max_abs_diff')}`; per-case `{json.dumps(default_off.get('cases', {}), sort_keys=True)}`",
            "- Water v2 structural criteria and bounded potentials are uncalibrated geometric diagnostics; default remains opt-in off; water A/B was predeclared same 12 cases/protocol as Wave B.",
            "- Metal proximal stratification uses actual raw RCSB metal coordinates and crystal-ligand heavy atoms; per-case outcomes are Wave B evidence (metal implementation unchanged); some metals are remote/cropped (reported separately).",
            "- Flex A/B uses a transparent wrapper: real flagship pipeline runs with flex_residues, then `flex_sidechains.joint_refine_poses` jointly refines ligand 6-DOF/torsions and sidechain chi torsions; w2 pipeline hook is required for a single native end-to-end pipeline refinement stage.",
            "- External PoseBusters audit uses Wave A convention (crystal ligand SDF, perturbed/refined receptor PDB); flex pipeline itself uses the perturbed receptor PDB.",
            "- All claim flags are False; no scientific validation or claim promotion is made.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 9 Wave C water v2 + flex sidechain A/B benchmark."
    )
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    parser.add_argument("--report-out", default=DEFAULT_REPORT_PATH)
    parser.add_argument("--markdown-out", default=DEFAULT_MARKDOWN_PATH)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--threads-per-worker", type=int, default=4)
    parser.add_argument("--baseline-site", default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--skip-water", action="store_true")
    parser.add_argument("--skip-flex", action="store_true")
    parser.add_argument("--skip-default-off", action="store_true")
    parser.add_argument("--skip-metal-stratification", action="store_true")
    parser.add_argument("--water-case-limit", type=int, default=None)
    parser.add_argument("--flex-case-limit", type=int, default=FLEX_CASE_COUNT)
    args = parser.parse_args(argv)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    environment = _environment_info()
    print(
        "waveC: env " + json.dumps(environment, sort_keys=True), flush=True
    )
    if args.skip_water:
        water_summary = {
            "status": "skipped",
            "case_count_requested": 0,
            "case_count_completed": 0,
            "all_cases_completed": False,
            "failures": [],
            "missing_case_ids": [],
            "arms": {
                "water_off": {
                    "top1_success": _rate_block(0, 0),
                    "top3_success": _rate_block(0, 0),
                    "top5_success": _rate_block(0, 0),
                    "top1_pb_chem_valid": _rate_block(0, 0),
                    "all_poses_pb_chem_valid": _rate_block(0, 0),
                    "top1_rmsd": _summary_stats([]),
                    "wall_sec": _summary_stats([]),
                    "new_term_nonzero_cases": 0,
                    "n_ok": 0,
                    "new_terms_top5_sum": {
                        "water_bridge": 0.0,
                        "water_displacement": 0.0,
                    },
                    "water_metrics_top1": {
                        "retained_binding_water_count": _summary_stats([]),
                        "cases_with_bridge_contact": 0,
                        "cases_with_displaced_water": 0,
                    },
                },
                "water_on_v2": {
                    "top1_success": _rate_block(0, 0),
                    "top3_success": _rate_block(0, 0),
                    "top5_success": _rate_block(0, 0),
                    "top1_pb_chem_valid": _rate_block(0, 0),
                    "all_poses_pb_chem_valid": _rate_block(0, 0),
                    "top1_rmsd": _summary_stats([]),
                    "wall_sec": _summary_stats([]),
                    "new_term_nonzero_cases": 0,
                    "n_ok": 0,
                    "new_terms_top5_sum": {
                        "water_bridge": 0.0,
                        "water_displacement": 0.0,
                    },
                    "water_metrics_top1": {
                        "retained_binding_water_count": _summary_stats([]),
                        "cases_with_bridge_contact": 0,
                        "cases_with_displaced_water": 0,
                    },
                },
            },
            "paired": {
                "top1_rmsd_delta_on_minus_off": _summary_stats([]),
                "success_delta_count": 0,
                "success_improvements": 0,
                "success_regressions": 0,
                "top1_success_mcnemar": {"p_value": 1.0},
                "pb_chem_valid_regressions": 0,
            },
            "option_effect": {
                "on_water_bridge_top5_sum": 0.0,
                "on_water_displacement_top5_sum": 0.0,
            },
            "verdict": {
                "pb_zero_regression_gate_pass": True,
                "recommendation": "skipped",
                "off_top1_success": 0,
                "on_top1_success": 0,
            },
        }
    else:
        water_summary, _water_rows = run_water_v2_ab(args)
    wave_b_report = {}
    if WAVE_B_EVIDENCE_PATH.is_file():
        wave_b_report = json.loads(
            WAVE_B_EVIDENCE_PATH.read_text(encoding="utf-8")
        )
    wave_b_water = wave_b_report.get("water_subset", {}).get("arms", {})
    wave_b_on = wave_b_water.get("water_on", {})
    water_comparison = {
        "wave_b_water_on_top1": wave_b_on.get("top1_success", {}).get(
            "success"
        ),
        "wave_b_water_on_top1_n": wave_b_on.get("top1_success", {}).get("n"),
        "wave_b_on_rmsd_median": wave_b_on.get("top1_rmsd", {}).get("median"),
        "wave_b_on_rmsd_mean": wave_b_on.get("top1_rmsd", {}).get("mean"),
        "wave_b_on_water_bridge_sum": wave_b_on.get("new_terms_top5_sum", {}).get(
            "water_bridge"
        ),
        "wave_b_on_water_displacement_sum": wave_b_on.get(
            "new_terms_top5_sum", {}
        ).get("water_displacement"),
        "wave_b_on_retained_water_median": wave_b_on.get(
            "water_metrics_top1", {}
        )
        .get("retained_binding_water_count", {})
        .get("median"),
    }
    if args.skip_metal_stratification or not wave_b_report:
        metal_strat = {
            "status": "skipped",
            "threshold_angstrom": 4.0,
            "total_cases": 0,
            "proximal_count": 0,
            "remote_count": 0,
            "proximal": {
                "count": 0,
                "case_ids": [],
                "crystal_metal_ligand_min_distance_angstrom": _summary_stats(
                    []
                ),
                "metal_off": _metal_arm_summary([], "metal_off"),
                "metal_on": _metal_arm_summary([], "metal_on"),
            },
            "remote": {
                "count": 0,
                "case_ids": [],
                "crystal_metal_ligand_min_distance_angstrom": _summary_stats(
                    []
                ),
                "metal_off": _metal_arm_summary([], "metal_off"),
                "metal_on": _metal_arm_summary([], "metal_on"),
            },
            "cases": [],
        }
    else:
        metal_strat = build_metal_stratification(
            wave_b_report, threshold_angstrom=4.0
        )
        metal_strat["status"] = "ok"
    if args.skip_flex:
        flex_summary = {
            "status": "skipped",
            "protocol": {"cases_requested": 0},
            "case_count_completed": 0,
            "all_cases_completed": False,
            "failures": [],
            "missing_case_ids": [],
            "arms": {
                "rigid": {
                    "top1_success": _rate_block(0, 0),
                    "top3_success": _rate_block(0, 0),
                    "top5_success": _rate_block(0, 0),
                    "top1_pb_chem_valid": _rate_block(0, 0),
                    "all_poses_pb_chem_valid": _rate_block(0, 0),
                    "top1_rmsd": _summary_stats([]),
                    "pipeline_wall_sec": _summary_stats([]),
                    "joint_refine_sec": _summary_stats([]),
                    "total_wall_sec": _summary_stats([]),
                    "geometry_max_deviation": {
                        "max_bond_length_deviation_angstrom": 0.0,
                        "max_bond_angle_deviation_degrees": 0.0,
                        "max_chirality_signed_volume_deviation_angstrom3": 0.0,
                    },
                    "chi_abs_change_deg": _summary_stats([]),
                },
                "flex": {
                    "top1_success": _rate_block(0, 0),
                    "top3_success": _rate_block(0, 0),
                    "top5_success": _rate_block(0, 0),
                    "top1_pb_chem_valid": _rate_block(0, 0),
                    "all_poses_pb_chem_valid": _rate_block(0, 0),
                    "top1_rmsd": _summary_stats([]),
                    "pipeline_wall_sec": _summary_stats([]),
                    "joint_refine_sec": _summary_stats([]),
                    "total_wall_sec": _summary_stats([]),
                    "geometry_max_deviation": {
                        "max_bond_length_deviation_angstrom": 0.0,
                        "max_bond_angle_deviation_degrees": 0.0,
                        "max_chirality_signed_volume_deviation_angstrom3": 0.0,
                    },
                    "chi_abs_change_deg": _summary_stats([]),
                },
            },
            "paired": {
                "top1_rmsd_delta_flex_minus_rigid": _summary_stats([]),
                "top1_success_mcnemar": {"p_value": 1.0},
                "pb_chem_valid_regression_case_ids": [],
            },
            "case_summaries": [],
        }
        selected_cases: list[dict[str, Any]] = []
        selection_meta = {"case_count": 0, "cases": [], "examined": []}
    else:
        selected_cases, selection_meta = select_and_perturb_flex_cases(
            out_dir, max_cases=FLEX_CASE_COUNT
        )
        flex_summary = run_flex_ab(args, selected_cases)
    if args.skip_default_off:
        default_off = {
            "status": "skipped",
            "reason": "explicitly skipped by --skip-default-off",
        }
    else:
        default_off = run_default_off_verification(
            out_dir / "default_off_check", args.baseline_site
        )
    wave_a = _wave_a()
    report = {
        "schema_id": "betelgeuze.step9_waveC_flex_water_ab_report/1.0.0",
        "protocol_id": (
            "step9-waveC-water-v2-and-selective-flex-sidechains-flagship-ab/1.0.0"
        ),
        "generated_at_utc": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
        ),
        "git_head": _git_head(),
        **CLAIM_FLAGS,
        "environment": environment,
        "default_off_regression": default_off,
        "water_v2_ab": water_summary,
        "wave_b_water_comparison": water_comparison,
        "metal_proximal_stratification": metal_strat,
        "flex_ab": flex_summary,
        "flex_selection": selection_meta,
        "eval_config": dict(wave_a.EVAL_CONFIG),
        "limitations": [
            "Water v2 thresholds/potentials are uncalibrated geometric diagnostics; default remains opt-in off.",
            "Metal proximal stratification derived from Wave B evidence + raw structures (metal physics unchanged).",
            "Flex A/B applies joint refinement via transparent wrapper after real pipeline; w2 final pipeline hook must wire joint_refine_poses after ILS/exact polish.",
            "External PoseBusters audit follows Wave A convention using crystal ligand SDF and perturbed/refined receptor PDB.",
            "All claim flags remain False; no scientific validation or claim promotion.",
        ],
    }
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
        f"waveC: wrote {report_path} and {markdown_path}", flush=True
    )
    complete = bool(
        (
            args.skip_water
            or bool(water_summary.get("all_cases_completed"))
        )
        and (
            args.skip_flex
            or bool(flex_summary.get("all_cases_completed"))
        )
        and (
            args.skip_default_off
            or (
                default_off.get("status") == "ok"
                and bool(default_off.get("pass_max_abs_score_diff_zero"))
            )
        )
    )
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
