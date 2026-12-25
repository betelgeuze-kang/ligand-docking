#!/usr/bin/env python3
"""Step 9 Wave A Turn 2 CPU-kernel benchmark + evidence merge (numpy-only, zero torch).

Measures wall/phase timings for three isolated native builds:
  baseline  -> frozen f7c2ca0d3 module in /tmp/step9_baseline_native_backup
  portable  -> Wave A portable wheel extracted under /tmp/step9_w3_turn2_site_portable
  avx2      -> Wave A x86-64-v3 wheel extracted under /tmp/step9_w3_turn2_site_avx2

Workloads:
  fast_screening_mc30 : exhaustiveness=8, mc_steps=30, n_polish=6 (screening/cache-dominated)
  flagship_e16_p32    : exhaustiveness=16, mc_steps=0 (auto/full), n_polish=32 (frozen flagship)

Both workloads run the same 10-case single-ligand cohort and an ESR1_ago
same-receptor batch (50 ligands for fast_screening_mc30, 20 ligands for
flagship_e16_p32). The module also has a ``merge`` subcommand that preserves
the existing evidence file and adds labelled phase summaries and new flagship
results without modifying prior parity/f32/AVX2 sections.

All timings use thread_count=4 and perf_counter wall clock; repeats=3 median.
No torch import is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
CASF_MANIFEST = Path("/tmp/betelgeuze_casf85/manifest.json")
PB_UNSEEN_MANIFEST = Path("/tmp/betelgeuze_pb_unseen/manifest.json")  # sealed; not used for docking
DATA_5_SDF = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/"
    "pdbbind_casf_pose_affinity/data_5_sdf"
)
PDBBIND_1GPK_COMPLEX = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/"
    "pdbbind_casf_pose_affinity/1gpk/1gpk_complex.pdb"
)
ESR1_DIR = Path("/tmp/lit_pcba_subset_400/ESR1_ago")
ESR1_PREP = Path("/tmp/lit_pcba_subset_400/_prepared/ESR1_ago")
CASE_TMP = Path("/tmp/step9_w3_wave9_cases")

PRIMARY_CASF_IDS = ["1a30", "3ag9", "3bv9", "4cr9", "4ivd", "4k18", "4m0z", "3wz8"]
SELECTED_CASE_IDS = ["1gpk", "1h23", "1a30", "3ag9", "3bv9", "4cr9", "4ivd", "4k18", "4m0z", "3wz8"]

EXPECTED_NATIVE_PREFIXES = {
    "baseline": "/tmp/step9_baseline_native_backup/betelgeuze_engine_v2_native/",
    "portable": "/tmp/step9_w3_turn2_site_portable/betelgeuze_engine_v2_native/",
    "avx2": "/tmp/step9_w3_turn2_site_avx2/betelgeuze_engine_v2_native/",
}

WORKLOADS = {
    "fast_screening_mc30": {
        "settings": {
            "exhaustiveness": 8,
            "mc_steps": 30,
            "n_polish": 6,
            "thread_count": 4,
            "grid_spacing": 0.30,
            "grid_margin": 3.0,
            "master_seed": 7,
            "mc_bfgs_iters": 30,
            "polish_bfgs_iters": 120,
            "cluster_rmsd": 1.0,
        },
        "batch_dataset": "/tmp/lit_pcba_subset_400/ESR1_ago (first 50 prepared SDFs sorted by filename)",
        "batch_limit": 50,
    },
    "flagship_e16_p32": {
        "settings": {
            "exhaustiveness": 16,
            "mc_steps": 0,
            "n_polish": 32,
            "thread_count": 4,
            "grid_spacing": 0.30,
            "grid_margin": 3.0,
            "master_seed": 7,
            "mc_bfgs_iters": 30,
            "polish_bfgs_iters": 120,
            "cluster_rmsd": 1.0,
        },
        "batch_dataset": "/tmp/lit_pcba_subset_400/ESR1_ago (first 20 prepared SDFs sorted by filename)",
        "batch_limit": 20,
    },
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _prepare_1gpk_files() -> Path:
    root = CASE_TMP / "1gpk"
    receptor = root / "receptor.pdb"
    ligand = root / "ligand.pdb"
    pocket_json = root / "pocket.json"
    if receptor.is_file() and ligand.is_file() and pocket_json.is_file():
        return root
    from betelgeuze_app import redocking_benchmark as rb

    root.mkdir(parents=True, exist_ok=True)
    atoms, het, conect = rb._parse_complex_pdb(PDBBIND_1GPK_COMPLEX)
    selected = rb._select_ligand(het, conect)
    rb._write_receptor(receptor, atoms)
    rb._write_ligand_pdb(ligand, selected, [(a.x, a.y, a.z) for a in selected.atoms])
    pocket = rb._pocket_from_ligand(selected)
    pocket_json.write_text(json.dumps(pocket, indent=2), encoding="utf-8")
    return root


def _load_case_defs() -> dict[str, dict[str, Any]]:
    manifest = json.loads(CASF_MANIFEST.read_text(encoding="utf-8"))
    by_id = {c["pdb_id"]: c for c in manifest["cases"]}
    defs: dict[str, dict[str, Any]] = {}
    for cid in PRIMARY_CASF_IDS:
        c = by_id[cid]
        pocket = c.get("pocket")
        if not isinstance(pocket, dict):
            pocket = json.loads(Path(c["pocket_json"]).read_text(encoding="utf-8"))
        defs[cid] = {
            "case_id": cid,
            "cohort": "casf85",
            "receptor_pdb": c["receptor_pdb"],
            "init_sdf": c["init_sdf"],
            "crystal_sdf": c["crystal_sdf"],
            "pocket": {
                "center": [float(v) for v in pocket["center"]],
                "size": [float(v) for v in pocket["size"]],
            },
        }
    one_gpk = _prepare_1gpk_files()
    defs["1gpk"] = {
        "case_id": "1gpk",
        "cohort": "1gpk_real_complex",
        "receptor_pdb": str(one_gpk / "receptor.pdb"),
        "init_sdf": str(one_gpk / "ligand.pdb"),
        "crystal_sdf": str(one_gpk / "ligand.pdb"),
        "pocket": json.loads((one_gpk / "pocket.json").read_text(encoding="utf-8")),
    }
    defs["1h23"] = {
        "case_id": "1h23",
        "cohort": "casf_ligand_1h23_synthetic_pocket",
        "receptor_pdb": None,
        "init_sdf": None,
        "crystal_sdf": None,
        "pocket": None,
    }
    return defs


def _synthetic_1h23():
    from rdkit import Chem
    from betelgeuze_engine_v2.io import parse_sdf_v2000
    from betelgeuze_engine_v2._numpy_molecular import (
        AllAtomSystem,
        Atom,
        Chain,
        Residue,
        StructureProvenance,
        atomic_number_for_element,
    )

    p = DATA_5_SDF / "1h23"
    with p.open("rb") as handle:
        mol = pickle.load(handle)[0]
    mol = Chem.AddHs(mol, addCoords=True)
    sdf_text = Chem.MolToMolBlock(mol, forceV3000=False) + "\n$$$$\n"
    lig = parse_sdf_v2000(sdf_text, source_id="casf_1h23", backend="numpy")
    heavy_mask = [str(a.element).upper() != "H" for a in lig.atoms]
    ref_coords = np.ascontiguousarray(lig.coordinates_np[0], dtype=np.float64)
    heavy_coords = ref_coords[np.asarray(heavy_mask, dtype=bool)]
    rng = np.random.default_rng(123)
    elems = ["C", "C", "C", "N", "O", "C", "S", "O", "N", "ZN"]
    center = heavy_coords.mean(axis=0)
    atoms = []
    rec_coords = []
    for i in range(40):
        anchor = heavy_coords[i % len(heavy_coords)]
        for _ in range(50):
            v = rng.normal(size=3)
            v = v / np.linalg.norm(v)
            pos = anchor + rng.uniform(3.2, 5.0) * v
            d_min = float(np.min(np.linalg.norm(heavy_coords - pos[None, :], axis=1)))
            if d_min >= 3.0:
                break
        el = elems[i % len(elems)]
        atoms.append(
            Atom(
                index=i,
                name=f"{el}{i}",
                element=el,
                atomic_number=atomic_number_for_element(el),
                residue_index=0,
                partial_charge_e=0.0,
            )
        )
        rec_coords.append(tuple(float(x) for x in pos))
    res = Residue(
        index=0,
        name="ALA",
        chain_index=0,
        sequence_number=1,
        atom_indices=tuple(range(len(atoms))),
        entity_type="polymer",
        hetero=False,
    )
    chain = Chain(index=0, chain_id="A", residue_indices=(0,))
    rec = AllAtomSystem(
        system_id="synth_pocket_1h23",
        atoms=tuple(atoms),
        bonds=(),
        residues=(res,),
        chains=(chain,),
        coordinates=np.asarray([rec_coords], dtype=np.float64),
        provenance=StructureProvenance(source_format="synthetic", source_id="synth_pocket_1h23"),
    )
    pocket = {"center": center.tolist(), "size": [24.0, 24.0, 24.0]}
    return lig, rec, pocket, ref_coords, heavy_mask


def load_case(case_id: str) -> dict[str, Any]:
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_app.docking_scoring import prepare_scoring_systems
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
    from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

    a = json.loads(CASF_MANIFEST.read_text(encoding="utf-8"))
    by_id = {c["pdb_id"]: c for c in a["cases"]}
    case = by_id.get(case_id)
    if case_id == "1h23":
        lig, rec, pocket, _, _ = _synthetic_1h23()
        prec, plig, _ = prepare_scoring_systems(rec, lig, pocket=pocket)
    else:
        if case is None:
            # 1gpk synthetic definition from _load_case_defs
            defs = _load_case_defs()
            entry = defs[case_id]
            pocket = entry["pocket"]
            lig = dp._load_structure(Path(entry["init_sdf"]), "ligand", backend="numpy")
            rec = dp._load_structure(
                Path(entry["receptor_pdb"]),
                "receptor",
                backend="numpy",
                altloc_policy="reject",
                connectivity_policy="reject_unrepresented",
            )
        else:
            pocket = case.get("pocket")
            if not isinstance(pocket, dict):
                pocket = json.loads(Path(case["pocket_json"]).read_text(encoding="utf-8"))
            pocket = {
                "center": [float(v) for v in pocket["center"]],
                "size": [float(v) for v in pocket["size"]],
            }
            lig = dp._load_structure(Path(case["init_sdf"]), "ligand", backend="numpy")
            rec = dp._load_structure(
                Path(case["receptor_pdb"]),
                "receptor",
                backend="numpy",
                altloc_policy="reject",
                connectivity_policy="reject_unrepresented",
            )
        prec, plig, _ = prepare_scoring_systems(rec, lig, pocket=pocket)
    topo = detect_nested_rotatable_bonds(plig)
    sess = ScorerV2Session(
        prec,
        plig,
        pocket["center"],
        pocket["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    coords = np.ascontiguousarray(plig.coordinates_np[0], dtype=np.float64)
    return {
        "case_id": case_id,
        "pocket": pocket,
        "sess": sess,
        "ref_coords": coords,
        "heavy_mask": list(topo.heavy_mask),
        "n_heavy": int(sum(topo.heavy_mask)),
        "bonds": list(topo.bonds),
        "rotatable_bonds": list(topo.rotatable_bonds),
        "n_rot": int(topo.n_rot),
        "lig_n_atoms": int(plig.atom_count),
        "rec_n_atoms": int(prec.atom_count),
    }


def esr1_ligand_paths(limit: int) -> list[Path]:
    return sorted(ESR1_PREP.glob("*.sdf"))[:limit]


def esr1_receptor():
    from betelgeuze_app import docking_pipeline as dp

    return dp._load_structure(
        ESR1_DIR / "receptor.pdb",
        "receptor",
        backend="numpy",
        altloc_policy="reject",
        connectivity_policy="reject_unrepresented",
    )


def load_esr1_case(ligand_path: Path, receptor, pocket: dict[str, Any]) -> dict[str, Any]:
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_app.docking_scoring import prepare_scoring_systems
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
    from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

    lig = dp._load_structure(Path(ligand_path), "ligand", backend="numpy")
    prec, plig, _ = prepare_scoring_systems(receptor, lig, pocket=pocket)
    topo = detect_nested_rotatable_bonds(plig)
    sess = ScorerV2Session(
        prec,
        plig,
        pocket["center"],
        pocket["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    coords = np.ascontiguousarray(plig.coordinates_np[0], dtype=np.float64)
    return {
        "case_id": ligand_path.stem,
        "pocket": pocket,
        "sess": sess,
        "ref_coords": coords,
        "heavy_mask": list(topo.heavy_mask),
        "n_heavy": int(sum(topo.heavy_mask)),
        "bonds": list(topo.bonds),
        "rotatable_bonds": list(topo.rotatable_bonds),
        "n_rot": int(topo.n_rot),
        "lig_n_atoms": int(plig.atom_count),
        "rec_n_atoms": int(prec.atom_count),
    }


def _rmsd_fn(case_id: str, data: dict[str, Any]):
    if case_id in ("1gpk", "1h23"):
        heavy_idx = [i for i, m in enumerate(data["heavy_mask"]) if m]
        crystal_heavy = np.asarray(data["ref_coords"])[heavy_idx]

        def fn(coords):
            arr = np.asarray(coords, dtype=np.float64)[heavy_idx]
            return float(np.sqrt(np.mean(np.sum((arr - crystal_heavy) ** 2, axis=1))))

        return fn, "in_place_heavy_rmsd_to_crystal_input"
    from rdkit import Chem
    from rdkit.Chem import rdMolAlign

    manifest = json.loads(CASF_MANIFEST.read_text(encoding="utf-8"))
    case = next(c for c in manifest["cases"] if c["pdb_id"] == case_id)
    template = Chem.SDMolSupplier(case["init_sdf"], removeHs=False, sanitize=True)[0]
    crystal = Chem.SDMolSupplier(case["crystal_sdf"], removeHs=False, sanitize=True)[0]
    heavy_idx = [a.GetIdx() for a in template.GetAtoms() if a.GetAtomicNum() > 1]
    t_noh = Chem.RemoveHs(Chem.Mol(template))
    c_noh = Chem.RemoveHs(Chem.Mol(crystal))

    def fn(coords):
        mol = Chem.Mol(t_noh)
        conf = mol.GetConformer()
        for ti, si in enumerate(heavy_idx):
            xyz = coords[si]
            conf.SetAtomPosition(ti, (float(xyz[0]), float(xyz[1]), float(xyz[2])))
        return float(rdMolAlign.CalcRMS(mol, c_noh, maxMatches=1000))

    return fn, "rdkit_symmetry_aware_heavy_rmsd"


def _call_docking(native, data, settings, *, use_cache: bool, cache):
    kwargs = dict(settings)
    if use_cache:
        kwargs["grid_precision"] = "f32"
        kwargs["receptor_grid_cache"] = cache
    return native.run_rust_ils_docking(
        data["sess"]._native,
        data["ref_coords"],
        data["heavy_mask"],
        data["bonds"],
        data["rotatable_bonds"],
        **kwargs,
    )


def _wilson_interval(k: int, n: int, z: float = 1.96):
    if n <= 0:
        return [0.0, 0.0]
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return [max(0.0, center - half), min(1.0, center + half)]


def _sample_record(native, data, settings, *, use_cache: bool, cache_init_ms: float):
    if use_cache:
        cache = native.NativeReceptorGridCache(
            data["sess"]._native,
            spacing=settings["grid_spacing"],
            margin=settings["grid_margin"],
            grid_precision="f32",
            thread_count=settings["thread_count"],
            prebuild_palette=False,
        )
    else:
        cache = None
    t0 = time.perf_counter()
    res = _call_docking(native, data, settings, use_cache=use_cache, cache=cache)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    top = res["poses"][0]
    coords = np.ascontiguousarray(np.asarray(top["coordinates"], dtype="<f8"))
    phase_grid = float(res.get("grid_build_ms", 0.0)) + (cache_init_ms if use_cache else 0.0)
    return {
        "wall_ms": wall_ms,
        "grid_build_ms": phase_grid,
        "native_grid_build_ms": float(res.get("grid_build_ms", 0.0)),
        "cache_init_ms": cache_init_ms if use_cache else 0.0,
        "ils_ms": float(res.get("ils_mc_bfgs_ms", 0.0)),
        "polish_ms": float(res.get("exact_polish_ms", 0.0)),
        "overhead_ms": wall_ms - phase_grid - float(res.get("ils_mc_bfgs_ms", 0.0)) - float(res.get("exact_polish_ms", 0.0)),
        "top1_score": float(top["total_score"]),
        "top1_grid_energy": float(top["grid_energy"]),
        "top1_coords_sha256": hashlib.sha256(coords.tobytes()).hexdigest(),
        "top1_coords": coords.tolist(),
        "effective_exhaustiveness": int(res.get("exhaustiveness", 0)),
        "effective_mc_steps": int(res.get("mc_steps_per_worker", 0)),
        "total_mc_evals": int(res.get("total_mc_evals", 0)),
        "grid_n_lig_types": int(res.get("grid_n_lig_types", 0)),
        "grid_dims": list(res.get("grid_dims", [])),
        "grid_precision": res.get("grid_precision"),
        "grid_cache_hit": bool(res.get("grid_cache_hit", False)),
        "n_poses": len(res["poses"]),
    }


def _timed_cache_init(native, data, settings):
    t0 = time.perf_counter()
    cache = native.NativeReceptorGridCache(
        data["sess"]._native,
        spacing=settings["grid_spacing"],
        margin=settings["grid_margin"],
        grid_precision="f32",
        thread_count=settings["thread_count"],
        prebuild_palette=False,
    )
    init_ms = (time.perf_counter() - t0) * 1000.0
    return cache, init_ms


def _sample_with_cache_init(native, data, settings):
    cache, init_ms = _timed_cache_init(native, data, settings)
    t0 = time.perf_counter()
    res = _call_docking(native, data, settings, use_cache=True, cache=cache)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    top = res["poses"][0]
    coords = np.ascontiguousarray(np.asarray(top["coordinates"], dtype="<f8"))
    return {
        "wall_ms": wall_ms + init_ms,
        "grid_build_ms": float(res.get("grid_build_ms", 0.0)) + init_ms,
        "native_grid_build_ms": float(res.get("grid_build_ms", 0.0)),
        "cache_init_ms": init_ms,
        "ils_ms": float(res.get("ils_mc_bfgs_ms", 0.0)),
        "polish_ms": float(res.get("exact_polish_ms", 0.0)),
        "overhead_ms": (wall_ms + init_ms) - (float(res.get("grid_build_ms", 0.0)) + init_ms) - float(res.get("ils_mc_bfgs_ms", 0.0)) - float(res.get("exact_polish_ms", 0.0)),
        "top1_score": float(top["total_score"]),
        "top1_grid_energy": float(top["grid_energy"]),
        "top1_coords_sha256": hashlib.sha256(coords.tobytes()).hexdigest(),
        "top1_coords": coords.tolist(),
        "effective_exhaustiveness": int(res.get("exhaustiveness", 0)),
        "effective_mc_steps": int(res.get("mc_steps_per_worker", 0)),
        "total_mc_evals": int(res.get("total_mc_evals", 0)),
        "grid_n_lig_types": int(res.get("grid_n_lig_types", 0)),
        "grid_dims": list(res.get("grid_dims", [])),
        "grid_precision": res.get("grid_precision"),
        "grid_cache_hit": bool(res.get("grid_cache_hit", False)),
        "n_poses": len(res["poses"]),
    }


def _warmup(native, data, settings, *, use_cache: bool):
    small = dict(settings)
    small.update({"exhaustiveness": 2, "mc_steps": 2, "n_polish": 1})
    if use_cache:
        cache = native.NativeReceptorGridCache(
            data["sess"]._native,
            spacing=settings["grid_spacing"],
            margin=settings["grid_margin"],
            grid_precision="f32",
            thread_count=settings["thread_count"],
            prebuild_palette=False,
        )
    else:
        cache = None
    _call_docking(native, data, small, use_cache=use_cache, cache=cache)


def bench_single_case(native, cid: str, data: dict[str, Any], settings: dict[str, Any], *, use_cache: bool, repeats: int):
    _warmup(native, data, settings, use_cache=use_cache)
    samples = []
    for _ in range(repeats):
        samples.append(_sample_with_cache_init(native, data, settings) if use_cache else _sample_record(native, data, settings, use_cache=False, cache_init_ms=0.0))
    def med(key: str) -> float:
        return float(statistics.median([s[key] for s in samples]))
    first = samples[0]
    deterministic = all(
        s["top1_score"] == first["top1_score"] and s["top1_coords_sha256"] == first["top1_coords_sha256"]
        for s in samples[1:]
    )
    rmsd_fn, rmsd_metric = _rmsd_fn(cid, data)
    rmsd = rmsd_fn(first["top1_coords"])
    return {
        "case_id": cid,
        "n_rot": data["n_rot"],
        "lig_n_atoms": data["lig_n_atoms"],
        "rec_n_atoms": data["rec_n_atoms"],
        "rmsd_metric": rmsd_metric,
        "samples": samples,
        "median_ms": med("wall_ms"),
        "grid_build_median_ms": med("grid_build_ms"),
        "ils_median_ms": med("ils_ms"),
        "polish_median_ms": med("polish_ms"),
        "overhead_median_ms": med("overhead_ms"),
        "cache_init_median_ms": med("cache_init_ms"),
        "top1_score": first["top1_score"],
        "top1_grid_energy": first["top1_grid_energy"],
        "top1_coords_sha256": first["top1_coords_sha256"],
        "top1_rmsd_angstrom": rmsd,
        "top1_success_rmsd_le_2A": bool(rmsd <= 2.0),
        "deterministic_across_repeats": bool(deterministic),
        "effective_exhaustiveness": first["effective_exhaustiveness"],
        "effective_mc_steps": first["effective_mc_steps"],
        "total_mc_evals": first["total_mc_evals"],
        "grid_n_lig_types": first["grid_n_lig_types"],
        "grid_dims": first["grid_dims"],
    }


def bench_batch(native, data_list: list[dict[str, Any]], settings: dict[str, Any], *, use_cache: bool, repeats: int):
    _warmup(native, data_list[0], settings, use_cache=use_cache)
    repeats_out = []
    for _ in range(repeats):
        per_ligand = []
        cache_hits = 0
        t_batch0 = time.perf_counter()
        cache_init_ms = 0.0
        cache = None
        if use_cache:
            t0 = time.perf_counter()
            cache = native.NativeReceptorGridCache(
                data_list[0]["sess"]._native,
                spacing=settings["grid_spacing"],
                margin=settings["grid_margin"],
                grid_precision="f32",
                thread_count=settings["thread_count"],
                prebuild_palette=True,
            )
            cache_init_ms = (time.perf_counter() - t0) * 1000.0
        for data in data_list:
            t0 = time.perf_counter()
            res = _call_docking(native, data, settings, use_cache=use_cache, cache=cache)
            wall_ms = (time.perf_counter() - t0) * 1000.0
            top = res["poses"][0]
            coords = np.ascontiguousarray(np.asarray(top["coordinates"], dtype="<f8"))
            hit = bool(res.get("grid_cache_hit", False))
            if hit:
                cache_hits += 1
            per_ligand.append({
                "case_id": data["case_id"],
                "n_rot": data["n_rot"],
                "lig_n_atoms": data["lig_n_atoms"],
                "wall_ms": wall_ms,
                "grid_build_ms": float(res.get("grid_build_ms", 0.0)),
                "ils_ms": float(res.get("ils_mc_bfgs_ms", 0.0)),
                "polish_ms": float(res.get("exact_polish_ms", 0.0)),
                "top1_score": float(top["total_score"]),
                "top1_coords_sha256": hashlib.sha256(coords.tobytes()).hexdigest(),
                "effective_exhaustiveness": int(res.get("exhaustiveness", 0)),
                "effective_mc_steps": int(res.get("mc_steps_per_worker", 0)),
                "total_mc_evals": int(res.get("total_mc_evals", 0)),
                "grid_cache_hit": hit,
            })
        batch_wall_ms = (time.perf_counter() - t_batch0) * 1000.0
        phase_grid = cache_init_ms + sum(p["grid_build_ms"] for p in per_ligand)
        phase_ils = sum(p["ils_ms"] for p in per_ligand)
        phase_polish = sum(p["polish_ms"] for p in per_ligand)
        repeats_out.append({
            "batch_wall_ms": batch_wall_ms,
            "cache_init_ms": cache_init_ms,
            "grid_build_ms": phase_grid,
            "ils_ms": phase_ils,
            "polish_ms": phase_polish,
            "overhead_ms": batch_wall_ms - phase_grid - phase_ils - phase_polish,
            "cache_hits": cache_hits,
            "cache_hit_rate": (cache_hits / len(data_list)) if data_list else 0.0,
            "per_ligand": per_ligand,
        })
    def med(key: str) -> float:
        return float(statistics.median([r[key] for r in repeats_out]))
    first = repeats_out[0]
    deterministic = all(
        [(p["top1_score"], p["top1_coords_sha256"]) for p in r["per_ligand"]]
        == [(p["top1_score"], p["top1_coords_sha256"]) for p in first["per_ligand"]]
        for r in repeats_out[1:]
    )
    per_ligand_medians = []
    for idx, p in enumerate(first["per_ligand"]):
        per_ligand_medians.append({
            "case_id": p["case_id"],
            "n_rot": p["n_rot"],
            "lig_n_atoms": p["lig_n_atoms"],
            "median_wall_ms": float(statistics.median([r["per_ligand"][idx]["wall_ms"] for r in repeats_out])),
            "median_grid_build_ms": float(statistics.median([r["per_ligand"][idx]["grid_build_ms"] for r in repeats_out])),
            "median_ils_ms": float(statistics.median([r["per_ligand"][idx]["ils_ms"] for r in repeats_out])),
            "median_polish_ms": float(statistics.median([r["per_ligand"][idx]["polish_ms"] for r in repeats_out])),
            "top1_score": p["top1_score"],
            "top1_coords_sha256": p["top1_coords_sha256"],
            "effective_exhaustiveness": p["effective_exhaustiveness"],
            "effective_mc_steps": p["effective_mc_steps"],
            "total_mc_evals": p["total_mc_evals"],
        })
    return {
        "n_ligands": len(data_list),
        "ligand_ids": [d["case_id"] for d in data_list],
        "repeats": repeats_out,
        "median_wall_ms": med("batch_wall_ms"),
        "grid_build_median_ms": med("grid_build_ms"),
        "ils_median_ms": med("ils_ms"),
        "polish_median_ms": med("polish_ms"),
        "overhead_median_ms": med("overhead_ms"),
        "cache_init_median_ms": med("cache_init_ms"),
        "cache_hits_last_repeat": first["cache_hits"],
        "cache_hit_rate_last_repeat": first["cache_hit_rate"],
        "per_ligand_medians": per_ligand_medians,
        "deterministic_across_repeats": bool(deterministic),
        "total_mc_evals_median": float(statistics.median([sum(p["total_mc_evals"] for p in r["per_ligand"]) for r in repeats_out])),
    }


def verify_native_identity(variant: str, native) -> dict[str, Any]:
    actual = str(Path(native.__file__).resolve())
    expected_prefix = EXPECTED_NATIVE_PREFIXES[variant]
    if not actual.startswith(expected_prefix):
        raise RuntimeError(
            f"variant {variant}: imported native module {actual} does not match expected prefix {expected_prefix}; "
            "check isolated PYTHONPATH (site-packages shadowing)."
        )
    info = {k: str(v) for k, v in native.build_info().items()}
    return {
        "native_file": actual,
        "native_so_path": str(sorted(Path(actual).parent.glob("*.so"))[0]),
        "native_so_sha256": sha256_file(sorted(Path(actual).parent.glob("*.so"))[0]),
        "build_info_subset": {
            k: info.get(k)
            for k in (
                "backend_version",
                "arch_profile",
                "avx2",
                "fma",
                "target_features",
                "build_wrapper_control",
                "rust_lib_sha256",
                "build_script_sha256",
                "rustflags_count",
                "rustflags_sha256",
            )
        },
    }


def run_variant(args):
    import betelgeuze_engine_v2_native as native

    variant = args.variant
    use_cache = variant != "baseline"
    if use_cache and not hasattr(native, "NativeReceptorGridCache"):
        raise RuntimeError(f"variant {variant}: NativeReceptorGridCache missing")
    if variant == "baseline" and hasattr(native, "NativeReceptorGridCache"):
        raise RuntimeError("baseline variant unexpectedly exposes NativeReceptorGridCache")
    identity = verify_native_identity(variant, native)
    workloads = args.workloads.split(",") if args.workloads else list(WORKLOADS)
    for name in workloads:
        if name not in WORKLOADS:
            raise ValueError(f"unknown workload {name}")
    out: dict[str, Any] = {
        "schema_id": "betelgeuze.step9_waveA_turn2_cpu_kernel_bench_run/1.0.0",
        "variant": variant,
        "native": identity,
        "repeats": args.repeats,
        "thread_count": 4,
        "torch_imported": False,
        "workloads": {},
    }
    if "torch" in sys.modules:
        raise RuntimeError("torch must not be imported by benchmark")
    t_load0 = time.perf_counter()
    cases = {cid: load_case(cid) for cid in SELECTED_CASE_IDS}
    out["case_prepare_s"] = time.perf_counter() - t_load0
    esr1_loaded: dict[int, list[dict[str, Any]]] = {}
    if any(w in workloads for w in WORKLOADS):
        t_prep0 = time.perf_counter()
        receptor = esr1_receptor()
        pocket = json.loads((ESR1_DIR / "pocket.json").read_text(encoding="utf-8"))
        max_limit = max(WORKLOADS[w]["batch_limit"] for w in workloads)
        paths = esr1_ligand_paths(max_limit)
        if len(paths) != max_limit:
            raise RuntimeError(f"expected {max_limit} ESR1 prepared SDFs, found {len(paths)}")
        full_batch = [load_esr1_case(p, receptor, pocket) for p in paths]
        esr1_loaded[0] = full_batch
        out["batch_prepare_s"] = time.perf_counter() - t_prep0
        out["esr1_dataset"] = {
            "receptor_pdb": str(ESR1_DIR / "receptor.pdb"),
            "receptor_pdb_sha256": sha256_file(ESR1_DIR / "receptor.pdb"),
            "pocket": pocket,
            "available_prepared_sdfs": len(sorted(ESR1_PREP.glob("*.sdf"))),
            "selected_ligand_ids": [d["case_id"] for d in full_batch],
        }
    for name in workloads:
        spec = WORKLOADS[name]
        settings = spec["settings"]
        wl_out: dict[str, Any] = {
            "label": name,
            "settings": settings,
            "cohort": SELECTED_CASE_IDS,
            "batch_dataset": spec["batch_dataset"],
            "batch_limit": spec["batch_limit"],
            "cases": {},
        }
        for cid in SELECTED_CASE_IDS:
            wl_out["cases"][cid] = bench_single_case(
                native, cid, cases[cid], settings, use_cache=use_cache, repeats=args.repeats
            )
            c = wl_out["cases"][cid]
            print(
                f"[{variant}][{name}] {cid} wall={c['median_ms']:.1f}ms "
                f"grid={c['grid_build_median_ms']:.1f} ils={c['ils_median_ms']:.1f} "
                f"polish={c['polish_median_ms']:.1f} top={c['top1_score']:.4f} "
                f"rmsd={c['top1_rmsd_angstrom']:.2f}",
                flush=True,
            )
        batch_data = esr1_loaded[0][: spec["batch_limit"]]
        wl_out["batch"] = bench_batch(
            native, batch_data, settings, use_cache=use_cache, repeats=args.repeats
        )
        b = wl_out["batch"]
        print(
            f"[{variant}][{name}] batch{b['n_ligands']} "
            f"median={b['median_wall_ms']:.1f}ms grid={b['grid_build_median_ms']:.1f} "
            f"ils={b['ils_median_ms']:.1f} polish={b['polish_median_ms']:.1f} "
            f"hits={b['cache_hits_last_repeat']}/{b['n_ligands']}",
            flush=True,
        )
        out["workloads"][name] = wl_out
    out["elapsed_s"] = time.perf_counter() - t_load0
    out["torch_imported"] = "torch" in sys.modules
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {out_path} elapsed={out['elapsed_s']:.1f}s torch={out['torch_imported']}", flush=True)


def _phase_summary(variant_data: dict[str, Any], key_kind: str) -> dict[str, Any]:
    wl = variant_data["workloads"][variant_data["_workload"]]
    if key_kind == "single":
        cases = wl["cases"]
        wall = sum(c["median_ms"] for c in cases.values())
        grid = sum(c["grid_build_median_ms"] for c in cases.values())
        ils = sum(c["ils_median_ms"] for c in cases.values())
        polish = sum(c["polish_median_ms"] for c in cases.values())
        overhead = sum(c["overhead_median_ms"] for c in cases.values())
        rmsds = [c["top1_rmsd_angstrom"] for c in cases.values()]
        success = sum(1 for c in cases.values() if c["top1_success_rmsd_le_2A"])
        return {
            "wall_ms_total_of_case_medians": wall,
            "grid_build_ms_total": grid,
            "ils_ms_total": ils,
            "polish_ms_total": polish,
            "overhead_ms_total": overhead,
            "wall_share_pct": {
                "grid_build": 100.0 * grid / wall if wall else 0.0,
                "ils": 100.0 * ils / wall if wall else 0.0,
                "polish": 100.0 * polish / wall if wall else 0.0,
            },
            "phase_sum_share_pct": {
                "grid_build": 100.0 * grid / (grid + ils + polish) if (grid + ils + polish) else 0.0,
                "ils": 100.0 * ils / (grid + ils + polish) if (grid + ils + polish) else 0.0,
                "polish": 100.0 * polish / (grid + ils + polish) if (grid + ils + polish) else 0.0,
            },
            "top1_success_count": success,
            "top1_success_rate": success / len(cases) if cases else 0.0,
            "top1_success_wilson95": _wilson_interval(success, len(cases)),
            "rmsd_median_angstrom": float(np.median(rmsds)) if rmsds else None,
            "rmsd_mean_angstrom": float(np.mean(rmsds)) if rmsds else None,
            "deterministic_all_cases": all(c["deterministic_across_repeats"] for c in cases.values()),
            "per_case": {
                cid: {
                    "median_ms": c["median_ms"],
                    "grid_build_median_ms": c["grid_build_median_ms"],
                    "ils_median_ms": c["ils_median_ms"],
                    "polish_median_ms": c["polish_median_ms"],
                    "cache_init_median_ms": c["cache_init_median_ms"],
                    "n_rot": c["n_rot"],
                    "top1_score": c["top1_score"],
                    "top1_rmsd_angstrom": c["top1_rmsd_angstrom"],
                    "top1_success_rmsd_le_2A": c["top1_success_rmsd_le_2A"],
                    "effective_exhaustiveness": c["effective_exhaustiveness"],
                    "effective_mc_steps": c["effective_mc_steps"],
                    "total_mc_evals": c["total_mc_evals"],
                    "deterministic_across_repeats": c["deterministic_across_repeats"],
                }
                for cid, c in cases.items()
            },
        }
    b = wl["batch"]
    wall = b["median_wall_ms"]
    grid = b["grid_build_median_ms"]
    ils = b["ils_median_ms"]
    polish = b["polish_median_ms"]
    overhead = b["overhead_median_ms"]
    return {
        "n_ligands": b["n_ligands"],
        "ligand_ids": b["ligand_ids"],
        "wall_median_ms": wall,
        "grid_build_ms_total_median": grid,
        "ils_ms_total_median": ils,
        "polish_ms_total_median": polish,
        "overhead_ms_total_median": overhead,
        "grid_build_ms_per_ligand": grid / b["n_ligands"] if b["n_ligands"] else 0.0,
        "ils_ms_per_ligand": ils / b["n_ligands"] if b["n_ligands"] else 0.0,
        "polish_ms_per_ligand": polish / b["n_ligands"] if b["n_ligands"] else 0.0,
        "wall_share_pct": {
            "grid_build": 100.0 * grid / wall if wall else 0.0,
            "ils": 100.0 * ils / wall if wall else 0.0,
            "polish": 100.0 * polish / wall if wall else 0.0,
        },
        "phase_sum_share_pct": {
            "grid_build": 100.0 * grid / (grid + ils + polish) if (grid + ils + polish) else 0.0,
            "ils": 100.0 * ils / (grid + ils + polish) if (grid + ils + polish) else 0.0,
            "polish": 100.0 * polish / (grid + ils + polish) if (grid + ils + polish) else 0.0,
        },
        "cache_init_median_ms": b["cache_init_median_ms"],
        "cache_hits_last_repeat": b["cache_hits_last_repeat"],
        "cache_hit_rate_last_repeat": b["cache_hit_rate_last_repeat"],
        "deterministic_across_repeats": b["deterministic_across_repeats"],
        "total_mc_evals_median": b["total_mc_evals_median"],
        "per_ligand_medians": b["per_ligand_medians"],
    }


def _variant_payload(run_data: dict[str, Any], workload: str):
    copy = dict(run_data)
    copy["_workload"] = workload
    return copy


def _strip_coords(value):
    """Remove bulky top1_coords lists from raw evidence runs (hashes/metrics retained)."""
    if isinstance(value, dict):
        return {k: _strip_coords(v) for k, v in value.items() if k != "top1_coords"}
    if isinstance(value, list):
        return [_strip_coords(v) for v in value]
    return value


def _build_workload_summary(runs: dict[str, dict[str, Any]], workload: str) -> dict[str, Any]:
    variants = {}
    for variant in ("baseline", "portable", "avx2"):
        run_data = runs[variant]
        variants[variant] = {
            "single_10_case": _phase_summary(_variant_payload(run_data, workload), "single"),
            "batch": _phase_summary(_variant_payload(run_data, workload), "batch"),
        }
    out: dict[str, Any] = {"label": workload, "settings": WORKLOADS[workload]["settings"], "variants": variants}
    for section in ("single_10_case", "batch"):
        base = variants["baseline"][section]
        speed = {}
        phase_speed = {}
        for variant in ("portable", "avx2"):
            opt = variants[variant][section]
            if section == "single_10_case":
                b_ms = base["wall_ms_total_of_case_medians"]
                o_ms = opt["wall_ms_total_of_case_medians"]
                b_phases = {
                    "grid_build": base["grid_build_ms_total"],
                    "ils": base["ils_ms_total"],
                    "polish": base["polish_ms_total"],
                }
                o_phases = {
                    "grid_build": opt["grid_build_ms_total"],
                    "ils": opt["ils_ms_total"],
                    "polish": opt["polish_ms_total"],
                }
            else:
                b_ms = base["wall_median_ms"]
                o_ms = opt["wall_median_ms"]
                b_phases = {
                    "grid_build": base["grid_build_ms_total_median"],
                    "ils": base["ils_ms_total_median"],
                    "polish": base["polish_ms_total_median"],
                }
                o_phases = {
                    "grid_build": opt["grid_build_ms_total_median"],
                    "ils": opt["ils_ms_total_median"],
                    "polish": opt["polish_ms_total_median"],
                }
            speed[variant] = {
                "baseline_ms": b_ms,
                "optimized_ms": o_ms,
                "speedup_baseline_ms_over_optimized_ms": b_ms / o_ms if o_ms else None,
                "formula": "baseline_ms / optimized_ms (>1 means optimized faster; never inverted)",
            }
            phase_speed[variant] = {
                phase: {
                    "baseline_ms": b_phases[phase],
                    "optimized_ms": o_phases[phase],
                    "speedup_baseline_ms_over_optimized_ms": b_phases[phase] / o_phases[phase] if o_phases[phase] else None,
                    "formula": "baseline_phase_ms / optimized_phase_ms (>1 means optimized faster; never inverted)",
                }
                for phase in ("grid_build", "ils", "polish")
            }
        out[section] = {"overall_speedup": speed, "phase_speedup": phase_speed}
    return out


def merge_evidence(args):
    runs = {
        "baseline": json.loads(Path(args.baseline).read_text(encoding="utf-8")),
        "portable": json.loads(Path(args.portable).read_text(encoding="utf-8")),
        "avx2": json.loads(Path(args.avx2).read_text(encoding="utf-8")),
    }
    evidence_path = Path(args.evidence)
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    for variant, run_data in runs.items():
        if run_data["variant"] != variant:
            raise ValueError(f"{variant} run file has variant {run_data['variant']}")
        if run_data.get("torch_imported"):
            raise ValueError("torch imported during benchmark")
    # Preserved fast_screening old numbers (10-case + batch) from existing evidence.
    old_speed = evidence["speed"]
    old_10 = old_speed["workload_i_10_case_single_ligand_set"]
    old_b = old_speed["workload_ii_50_ligand_same_receptor_batch"]
    preserved_fast = {
        "label": "fast_screening_mc30",
        "settings": old_speed["workload_common"],
        "single_10_case_preserved": {
            "baseline_total_ms": old_10["baseline_sse2_hashmap"]["total_ms_sum_of_case_medians"],
            "portable_total_ms": old_10["optimized_portable_csr_pool_gridcache_f32"]["total_ms_sum_of_case_medians"],
            "avx2_total_ms": old_10["optimized_avx2_x86_64_v3"]["total_ms_sum_of_case_medians"],
            "speedup": old_10["speedup"],
        },
        "batch_50_preserved": {
            "baseline_median_ms": old_b["baseline_sse2_hashmap"]["median_ms"],
            "portable_median_ms": old_b["optimized_portable_csr_pool_gridcache_f32"]["median_ms"],
            "avx2_median_ms": old_b["optimized_avx2_x86_64_v3"]["median_ms"],
            "speedup": old_b["speedup"],
        },
    }
    # Old 10-case phase decomposition from existing per-case last_breakdown.
    base_pc = old_10["baseline_sse2_hashmap"]["per_case"]
    port_pc = old_10["optimized_portable_csr_pool_gridcache_f32"]["per_case"]
    avx_pc = old_10["optimized_avx2_x86_64_v3"]["per_case"]
    def old_phases(pc):
        wall = sum(v["median_ms"] for v in pc.values())
        grid = sum(v["last_breakdown"]["grid_build_ms"] for v in pc.values())
        ils = sum(v["last_breakdown"]["ils_ms"] for v in pc.values())
        polish = sum(v["last_breakdown"]["polish_ms"] for v in pc.values())
        return {"wall_ms": wall, "grid_build_ms": grid, "ils_ms": ils, "polish_ms": polish}
    old_phase_base = old_phases(base_pc)
    old_phase_port = old_phases(port_pc)
    old_phase_avx = old_phases(avx_pc)
    for ph in (old_phase_port, old_phase_avx):
        # optimized old entries had grid cache creation outside last_breakdown; derive cache+setup from wall - ils - polish
        ph["grid_cache_and_overhead_derived_ms"] = ph["wall_ms"] - ph["ils_ms"] - ph["polish_ms"]
    preserved_fast["single_10_case_preserved"]["phase_decomposition_preserved"] = {
        "baseline": {
            **old_phase_base,
            "wall_share_pct": {
                "grid_build": 100.0 * old_phase_base["grid_build_ms"] / old_phase_base["wall_ms"],
                "ils": 100.0 * old_phase_base["ils_ms"] / old_phase_base["wall_ms"],
                "polish": 100.0 * old_phase_base["polish_ms"] / old_phase_base["wall_ms"],
            },
        },
        "portable": {
            **old_phase_port,
            "grid_build_plus_overhead_derived": True,
            "wall_share_pct": {
                "grid_build_or_cache_overhead": 100.0 * old_phase_port["grid_cache_and_overhead_derived_ms"] / old_phase_port["wall_ms"],
                "ils": 100.0 * old_phase_port["ils_ms"] / old_phase_port["wall_ms"],
                "polish": 100.0 * old_phase_port["polish_ms"] / old_phase_port["wall_ms"],
            },
        },
        "avx2": {
            **old_phase_avx,
            "grid_build_plus_overhead_derived": True,
            "wall_share_pct": {
                "grid_build_or_cache_overhead": 100.0 * old_phase_avx["grid_cache_and_overhead_derived_ms"] / old_phase_avx["wall_ms"],
                "ils": 100.0 * old_phase_avx["ils_ms"] / old_phase_avx["wall_ms"],
                "polish": 100.0 * old_phase_avx["polish_ms"] / old_phase_avx["wall_ms"],
            },
        },
        "phase_speedup": {
            "portable": {
                "grid_build": old_phase_base["grid_build_ms"] / old_phase_port["grid_cache_and_overhead_derived_ms"],
                "ils": old_phase_base["ils_ms"] / old_phase_port["ils_ms"],
                "polish": old_phase_base["polish_ms"] / old_phase_port["polish_ms"],
            },
            "avx2": {
                "grid_build": old_phase_base["grid_build_ms"] / old_phase_avx["grid_cache_and_overhead_derived_ms"],
                "ils": old_phase_base["ils_ms"] / old_phase_avx["ils_ms"],
                "polish": old_phase_base["polish_ms"] / old_phase_avx["polish_ms"],
            },
        },
        "note": "Computed from preserved Wave A evidence: baseline grid_build share 70.21% of wall; optimized grid/cache phase derived as wall - ils - polish (includes cache creation and small wrapper overhead). Fresh rerun below measures cache_init_ms explicitly.",
    }
    fresh_fast_summary = _build_workload_summary(runs, "fast_screening_mc30")
    fresh_flagship_summary = _build_workload_summary(runs, "flagship_e16_p32")
    preserved_fast["fresh_rerun_phase_decomposition"] = fresh_fast_summary
    flagship_summary = dict(fresh_flagship_summary)
    flagship_summary["cohort"] = {
        "single_10_case": {
            "cases": SELECTED_CASE_IDS,
            "size": len(SELECTED_CASE_IDS),
            "composition": "8 cases from /tmp/betelgeuze_casf85/manifest.json (incl. 3ag9) + real 1gpk complex from local 1gpk_complex.pdb + 1h23 CASF ligand with deterministic synthetic pocket receptor (no local 1h23 receptor PDB).",
            "manifest_path": str(CASF_MANIFEST),
            "manifest_sha256": sha256_file(CASF_MANIFEST),
        },
        "batch": {
            "dataset": WORKLOADS["flagship_e16_p32"]["batch_dataset"],
            "n_ligands": 20,
            "ligand_ids": runs["baseline"]["workloads"]["flagship_e16_p32"]["batch"]["ligand_ids"],
            "receptor_pdb": str(ESR1_DIR / "receptor.pdb"),
            "receptor_pdb_sha256": sha256_file(ESR1_DIR / "receptor.pdb"),
        },
    }
    flagship_summary["native_identity"] = {
        variant: runs[variant]["native"] for variant in ("baseline", "portable", "avx2")
    }
    # Additive labels to existing speed section (preserve values).
    old_speed.setdefault("workload_labels", {})
    old_speed["workload_labels"].update({
        "workload_i_10_case_single_ligand_set": "fast_screening_mc30",
        "workload_ii_50_ligand_same_receptor_batch": "fast_screening_mc30",
    })
    old_speed["flagship_e16_p32"] = {
        "label": "flagship_e16_p32",
        "settings": WORKLOADS["flagship_e16_p32"]["settings"],
        "summary": flagship_summary,
        "raw_runs": {
            variant: _strip_coords({
                "native": runs[variant]["native"],
                "case_prepare_s": runs[variant].get("case_prepare_s"),
                "batch_prepare_s": runs[variant].get("batch_prepare_s"),
                "elapsed_s": runs[variant].get("elapsed_s"),
                "cases": runs[variant]["workloads"]["flagship_e16_p32"]["cases"],
                "batch": runs[variant]["workloads"]["flagship_e16_p32"]["batch"],
            })
            for variant in ("baseline", "portable", "avx2")
        },
    }
    old_speed["fast_screening_mc30_rerun"] = {
        "label": "fast_screening_mc30",
        "settings": WORKLOADS["fast_screening_mc30"]["settings"],
        "summary": fresh_fast_summary,
        "raw_runs": {
            variant: _strip_coords({
                "native": runs[variant]["native"],
                "case_prepare_s": runs[variant].get("case_prepare_s"),
                "batch_prepare_s": runs[variant].get("batch_prepare_s"),
                "elapsed_s": runs[variant].get("elapsed_s"),
                "cases": runs[variant]["workloads"]["fast_screening_mc30"]["cases"],
                "batch": runs[variant]["workloads"]["fast_screening_mc30"]["batch"],
            })
            for variant in ("baseline", "portable", "avx2")
        },
    }
    evidence["schema_revision"] = "1.1-turn2"
    evidence["turn2_revision"] = {
        "date_utc": "2026-12-25",
        "description": "Adversarial review correction: labelled old mc_steps=30 workload as fast_screening_mc30; added flagship e16/p32 empirical workload with phase decomposition; preserved prior parity/f32/AVX2 data.",
        "benchmark_script": "benchmarks/docking_search_v2/wave9_cpu_kernel_bench.py",
        "benchmark_commands": {
            "baseline": "PYTHONPATH=/tmp/step9_baseline_native_backup:$PWD python3 benchmarks/docking_search_v2/wave9_cpu_kernel_bench.py run --variant baseline --workloads fast_screening_mc30,flagship_e16_p32 --repeats 3 --out <run.json>",
            "portable": "PYTHONPATH=/tmp/step9_w3_turn2_site_portable:$PWD python3 benchmarks/docking_search_v2/wave9_cpu_kernel_bench.py run --variant portable --workloads fast_screening_mc30,flagship_e16_p32 --repeats 3 --out <run.json>",
            "avx2": "PYTHONPATH=/tmp/step9_w3_turn2_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_cpu_kernel_bench.py run --variant avx2 --workloads fast_screening_mc30,flagship_e16_p32 --repeats 3 --out <run.json>",
            "merge": "python3 benchmarks/docking_search_v2/wave9_cpu_kernel_bench.py merge --baseline <run_baseline.json> --portable <run_portable.json> --avx2 <run_avx2.json> --evidence benchmarks/docking_search_v2/evidence/step9_waveA_cpu_kernel_speedup.json",
        },
    }
    evidence["summary"] = {
        "fast_screening_mc30": preserved_fast,
        "flagship_e16_p32": flagship_summary,
    }
    extra_limitations = [
        "fast_screening_mc30 (mc_steps=30, n_polish=6) is an ultra-fast screening workload whose wall time is dominated by grid/cache construction (~70% grid-build share in baseline); its 5.21x/5.67x batch speedups must not be presented as flagship-budget search speedups.",
        "flagship_e16_p32 uses the frozen flagship budget exhaustiveness=16, mc_steps=0 (native auto/full heuristic; effective exhaustiveness can auto-bump 16->24 for n_rot>=6 and mc_steps auto 160..1500), n_polish=32, thread_count=4, grid_spacing=0.30, grid_margin=3.0, seed=7, mc_bfgs_iters=30, polish_bfgs_iters=120. ILS dominates flagship wall time; report the measured as-is numbers.",
        "Optimized variants' grid_build phase includes NativeReceptorGridCache creation/initial channel build (prebuild_palette=False per single case; prebuild_palette=True once per same-receptor batch), so grid phase speedups reflect cache build reuse only via wall totals/shared cache.",
        "Repeat-run timing varies with host load/cache state; the evidence run used sequential variants (no concurrent timing contention), thread_count=4 fixed, repeats=3 median.",
    ]
    existing_lim = evidence.setdefault("limitations", [])
    for item in extra_limitations:
        if item not in existing_lim:
            existing_lim.append(item)
    # Arithmetic invariants for new summary.
    def check_speed(section):
        for variant in ("portable", "avx2"):
            s = section["overall_speedup"][variant]
            if s["baseline_ms"] is not None and s["optimized_ms"]:
                assert abs(s["speedup_baseline_ms_over_optimized_ms"] - s["baseline_ms"] / s["optimized_ms"]) < 1e-12
            for phase in ("grid_build", "ils", "polish"):
                p = section["phase_speedup"][variant][phase]
                if p["baseline_ms"] is not None and p["optimized_ms"]:
                    assert abs(p["speedup_baseline_ms_over_optimized_ms"] - p["baseline_ms"] / p["optimized_ms"]) < 1e-12
    check_speed(fresh_fast_summary["single_10_case"])
    check_speed(fresh_fast_summary["batch"])
    check_speed(fresh_flagship_summary["single_10_case"])
    check_speed(fresh_flagship_summary["batch"])
    evidence_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(f"merged evidence -> {evidence_path}", flush=True)
    for label, wl in (("fast_screening_mc30", fresh_fast_summary), ("flagship_e16_p32", fresh_flagship_summary)):
        for section in ("single_10_case", "batch"):
            s = wl[section]
            print(label, section, {
                v: {
                    "speedup": round(s["overall_speedup"][v]["speedup_baseline_ms_over_optimized_ms"], 4),
                    "phase_speedup": {ph: round(s["phase_speedup"][v][ph]["speedup_baseline_ms_over_optimized_ms"], 4) for ph in ("grid_build", "ils", "polish")},
                }
                for v in ("portable", "avx2")
            }, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_run = sub.add_parser("run")
    p_run.add_argument("--variant", choices=["baseline", "portable", "avx2"], required=True)
    p_run.add_argument("--workloads", default="fast_screening_mc30,flagship_e16_p32")
    p_run.add_argument("--repeats", type=int, default=3)
    p_run.add_argument("--out", required=True)
    p_run.set_defaults(func=run_variant)
    p_merge = sub.add_parser("merge")
    p_merge.add_argument("--baseline", required=True)
    p_merge.add_argument("--portable", required=True)
    p_merge.add_argument("--avx2", required=True)
    p_merge.add_argument("--evidence", required=True)
    p_merge.set_defaults(func=merge_evidence)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
