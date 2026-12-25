#!/usr/bin/env python3
"""Wave 10B R4-PoseVS evaluation: CASF-2016 scoring/ranking + pose gate.

Pose gate locally reconstructible cohorts:
  * CASF-85 (85 CASF-2016 core cases from r35 list, reconstructed from local
    archive + persistent RCSB downloads)
  * Sealed-R3 allowed evaluation cases (180 cases from step4_r3 manifest:
    Source C-87 + Sealed-R3 non-C 93); SEALED-R4-DRUG IS NEVER READ/EVALUATED.
PB-120 / PB-Unseen-100 input structures are absent locally; those 220 cases of
Drug-like-398 are reported as an explicit coverage gap (no fabricated data).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import shutil
import statistics
import sys
import time
from typing import Any, Mapping, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from step10_waveA_common import (  # noqa: E402
    CASF_ROOT,
    CLAIM_FLAGS,
    audit_poses_with_pb,
    deterministic_rigid_transform,
    kendall_tau_b,
    linear_calibration_metrics,
    load_rdkit,
    mol_heavy_coords,
    parse_pdb_receptor_clean,
    pearson_r,
    pocket_from_heavy_coords,
    rate_block,
    read_pickle_mol,
    sha256_file,
    smina_score_only,
    spearman_r,
    stats_block,
    symmetry_rmsd_mols,
    write_all_atom_pdb,
    write_sdf_coords,
    write_sdf_mol,
)
from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import (  # noqa: E402
    extract_pose_feature_vectors,
    load_r4_rescorer,
)

PERSIST_CASF = Path("/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb")
SEALED_R3_DIR = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3"
)
R35_CASF85 = (
    Path("/home/betelgeuze/.gemini/antigravity/brain/")
    / "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_casf85.json"
)
R35_SEALED = (
    Path("/home/betelgeuze/.gemini/antigravity/brain/")
    / "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_sealed_r3.json"
)
WORK_ROOT = Path("/tmp/step10_waveB/r4_eval")
POSE_CASES_DIR = WORK_ROOT / "pose_cases"
CASF_OUT = WORK_ROOT / "casf2016_rows.jsonl"
POSE_OUT = WORK_ROOT / "pose_gate_rows.jsonl"
EVIDENCE_JSON = ROOT / "benchmarks/docking_search_v2/evidence/step10_waveB_r4_pose_vs_report.json"
EVIDENCE_MD = ROOT / "benchmarks/docking_search_v2/evidence/step10_waveB_r4_pose_vs_report.md"
DEFAULT_MODEL = ROOT / "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json"
SOURCE_C_GROUP = "sealed_r3_sourceC_new_rcsb_2024_2026"
SEQUENCE_GROUP_IDENTITY = 0.85


def _set_threads(n: int = 1) -> None:
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "RAYON_NUM_THREADS"):
        os.environ[key] = str(max(1, int(n)))


def _affinity_map() -> dict[str, float]:
    out = {}
    for line in (CASF_ROOT / "pdb_to_affinity.txt.original").read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2:
            out[parts[0].strip().lower()] = float(parts[1])
    return out


def _casf_pdb_path(pdb_id: str) -> Path:
    lower = pdb_id.lower()
    local_dir = CASF_ROOT / lower
    if local_dir.is_dir():
        files = sorted(local_dir.glob("*.pdb"))
        if files:
            files.sort(key=lambda p: (0 if "receptor" in p.name else 1, str(p)))
            return files[0]
    persistent = PERSIST_CASF / f"{pdb_id.upper()}.pdb"
    if persistent.is_file():
        return persistent
    raise FileNotFoundError(f"CASF-2016 receptor PDB missing for {pdb_id}")


def _casf_ligand_pickle(pdb_id: str) -> Path:
    lower = pdb_id.lower()
    p = CASF_ROOT / "data_5_sdf" / f"{lower}_ligand"
    if p.is_file():
        return p
    alt = CASF_ROOT / "data_5_sdf" / lower
    if alt.is_file():
        return alt
    raise FileNotFoundError(f"CASF-2016 reference ligand pickle missing for {pdb_id}")


def _clean_receptor_from_path(
    raw_pdb: Path,
    out_pdb: Path,
    ligand_mol: Any | None = None,
) -> str:
    parsed, _ = parse_pdb_receptor_clean(raw_pdb.read_text(errors="ignore"), keep_metals=True)
    write_all_atom_pdb(parsed, out_pdb)
    if ligand_mol is not None and ligand_mol.GetNumConformers() > 0:
        lig_coords = np.asarray(
            ligand_mol.GetConformer().GetPositions(), dtype=np.float64
        )
        kept = []
        for line in out_pdb.read_text(encoding="utf-8").splitlines():
            if line.startswith(("ATOM  ", "HETATM")):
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
                    kept.append(line)
                    continue
                if float(
                    np.min(np.linalg.norm(lig_coords - xyz[None, :], axis=1))
                ) < 0.5:
                    continue
            kept.append(line)
        out_pdb.write_text("\n".join(kept) + "\n", encoding="utf-8")
    return sha256_file(out_pdb)


def _receptor_sequence(pdb_path: Path) -> str:
    aa = {
        "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
        "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
        "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
        "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
        "MSE": "M",
    }
    chains: dict[str, dict[str, str]] = {}
    for line in pdb_path.read_text(errors="ignore").splitlines():
        if not line.startswith("ATOM  "):
            continue
        rn = line[17:20].strip().upper()
        if rn in aa and line[12:16].strip() == "CA":
            chains.setdefault(line[21], {})[line[22:27].strip()] = aa[rn]
    seqs = []
    for cid in sorted(chains):
        try:
            seqs.append("".join(v for _, v in sorted(chains[cid].items(), key=lambda kv: int(kv[0]))))
        except ValueError:
            seqs.append("".join(v for _, v in sorted(chains[cid].items())))
    return max(seqs, key=len) if seqs else ""


def _seq_groups(seqs: Mapping[str, str], threshold: float = SEQUENCE_GROUP_IDENTITY) -> list[list[str]]:
    import difflib

    ids = sorted(seqs)
    parent = {i: i for i in ids}

    def find(a: str) -> str:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, a in enumerate(ids):
        sa = seqs[a]
        if not sa:
            continue
        for b in ids[i + 1 :]:
            sb = seqs[b]
            if not sb:
                continue
            sm = difflib.SequenceMatcher(None, sa, sb, autojunk=False)
            matches = sum(block.size for block in sm.get_matching_blocks())
            if matches / min(len(sa), len(sb)) >= threshold:
                union(a, b)
    groups: dict[str, list[str]] = {}
    for cid in ids:
        groups.setdefault(find(cid), []).append(cid)
    return sorted((sorted(v) for v in groups.values()), key=lambda g: (-len(g), g[0]))


def _casf2016_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    _set_threads(1)
    from betelgeuze_engine_v2.docking.rescorer_r2 import (
        R2ComplexContext,
        compute_pose_raw_features,
        load_rescorer_r2_model,
        normalize_complex_features,
    )
    from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
        build_pair_context,
        extract_pair_geometry,
        load_rescorer_r3_model,
    )
    from step10_waveA_common import prepare_scoring_context

    pdb_id = str(task["pdb_id"])
    case_dir = Path(task["case_dir"])
    case_dir.mkdir(parents=True, exist_ok=True)
    receptor_pdb = case_dir / "receptor_clean.pdb"
    crystal_sdf = case_dir / "crystal.sdf"
    pocket_json = case_dir / "pocket.json"
    try:
        raw_pdb = _casf_pdb_path(pdb_id)
        mol = read_pickle_mol(_casf_ligand_pickle(pdb_id))
        write_sdf_mol(mol, crystal_sdf, name=f"{pdb_id}_crystal")
        rec_sha = _clean_receptor_from_path(raw_pdb, receptor_pdb, mol)
        pocket = pocket_from_heavy_coords(mol_heavy_coords(mol), padding=8.0, min_size=18.0)
        pocket_json.write_text(json.dumps(pocket, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        rec_crop, ligp, session, _rotors, pdef = prepare_scoring_context(
            receptor_pdb, crystal_sdf, pocket
        )
        coords = np.asarray(ligp.coordinates_np[0], dtype=np.float64)
        terms = session.score_terms(coords)
        b0 = float(terms["total_score"])
        r2_ctx = R2ComplexContext.from_prepared(rec_crop, ligp, session, ligand_reference_coordinates=coords)
        raw = compute_pose_raw_features(r2_ctx, coords, terms)
        fm = normalize_complex_features([raw], [True])
        r2m = load_rescorer_r2_model("default")
        r2d = float(r2m.predict(fm)[0]) if r2m is not None else 0.0
        r3ctx = build_pair_context(r2_ctx)
        geom = extract_pair_geometry(r2_ctx, r3ctx, coords)
        r3m = load_rescorer_r3_model("r35")
        r3d = float(r3m.predict_geometry([geom], r2_features=fm)[0]) if r3m is not None else 0.0
        r35 = b0 + r3d
        r4 = load_r4_rescorer(task["model_path"])
        r4_out = r4.score_pose(r2_ctx, coords, terms, base_score=b0)
        smina_score, smina_err = smina_score_only(receptor_pdb, crystal_sdf)
        return {
            "pdb_id": pdb_id,
            "status": "ok",
            "error": None,
            "raw_pdb": str(raw_pdb),
            "raw_pdb_sha256": sha256_file(raw_pdb),
            "receptor_clean_pdb": str(receptor_pdb),
            "receptor_clean_pdb_sha256": rec_sha,
            "crystal_sdf": str(crystal_sdf),
            "crystal_sdf_sha256": sha256_file(crystal_sdf),
            "heavy_atoms": int(ligp.atom_count),
            "B0": b0,
            "R3.5-MC-B0": r35,
            "R4-PoseVS": float(r4_out["pose_score"]),
            "R4_predicted_pKd": float(r4_out["predicted_pKd"]),
            "R4_confidence_tier": str(r4_out["confidence_tier"]),
            "R4_applicability_warning": r4_out["applicability_warning"],
            "R4_wall_offset": float(r4_out["pose_score"] - b0),
            "smina": smina_score,
            "smina_error": smina_err or None,
            "R2_delta": r2d,
            "R35_delta": r3d,
            "torch_imported": bool("torch" in sys.modules),
        }
    except Exception as exc:
        return {"pdb_id": pdb_id, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def run_casf2016(model_path: Path, *, workers: int = 8, resume: bool = True) -> dict[str, Any]:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    list_lines = [
        line.strip()
        for line in (CASF_ROOT / "data_5_sdf.list").read_text().splitlines()
        if line.strip()
    ]
    ids = sorted({line.split("_", 1)[0] for line in list_lines})
    affinity = _affinity_map()
    rows: dict[str, dict[str, Any]] = {}
    if resume and CASF_OUT.is_file():
        for line in CASF_OUT.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                rows[str(row["pdb_id"])] = row
    pending = [pid for pid in ids if pid not in rows or rows[pid].get("status") != "ok"]
    print(f"r4_casf2016: ids={len(ids)} pending={len(pending)} workers={workers}", flush=True)
    if pending:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(max_workers=int(workers), mp_context=ctx) as ex:
            fmap = {
                ex.submit(
                    _casf2016_worker,
                    {"pdb_id": pid, "case_dir": str(WORK_ROOT / "casf_cases" / pid), "model_path": str(model_path)},
                ): pid
                for pid in pending
            }
            done = 0
            for fut in as_completed(fmap):
                pid = fmap[fut]
                try:
                    row = fut.result()
                except Exception as exc:
                    row = {"pdb_id": pid, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
                rows[pid] = row
                with CASF_OUT.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, allow_nan=False, sort_keys=True) + "\n")
                done += 1
                if done % 20 == 0 or done == len(pending):
                    print(f"r4_casf2016: done {done}/{len(pending)} ok={sum(1 for r in rows.values() if r.get('status')=='ok')}", flush=True)
    ordered = [rows[pid] for pid in ids if pid in rows]
    ok = [r for r in ordered if r.get("status") == "ok" and pid_in(r, affinity)]
    # evaluation metrics
    methods = ("B0", "R3.5-MC-B0", "R4-PoseVS", "smina")
    scoring: dict[str, Any] = {}
    for method in methods:
        vals = [r.get(method) for r in ok]
        pairs = [(str(r["pdb_id"]), float(v)) for r, v in zip(ok, vals) if isinstance(v, (int, float)) and math.isfinite(float(v))]
        if len(pairs) < 2:
            scoring[method] = {"n": len(pairs)}
            continue
        raw = [v for _, v in pairs]
        a = [affinity[pid.lower()] for pid, _ in pairs]
        binding = [-v for v in raw]
        cal = linear_calibration_metrics(binding, a)
        scoring[method] = {
            "n": len(pairs),
            "pearson_r_binding_strength_vs_affinity": cal["pearson_r"],
            "pearson_r_raw_score_vs_affinity": pearson_r(raw, a),
            "spearman_rho_binding_strength_vs_affinity": cal["spearman_rho"],
            "kendall_tau_b_binding_strength_vs_affinity": cal["kendall_tau_b"],
            "rmse": cal["rmse"],
            "sd": cal["sd"],
            "target_sd": cal["target_sd"],
            "ols_slope": cal["slope"],
            "ols_intercept": cal["intercept"],
            "score_stats": stats_block(raw),
        }
    # sequence grouping & ranking power
    seqs = {}
    for r in ok:
        try:
            seqs[str(r["pdb_id"])] = _receptor_sequence(Path(r["raw_pdb"]))
        except Exception:
            seqs[str(r["pdb_id"])] = ""
    groups = _seq_groups(seqs, SEQUENCE_GROUP_IDENTITY)
    ranking: dict[str, Any] = {"n_groups_total": len(groups), "n_groups_ge2": sum(1 for g in groups if len(g) >= 2), "n_groups_ge5": sum(1 for g in groups if len(g) >= 5), "group_sizes": [len(g) for g in groups], "methods": {}}
    rmap = {str(r["pdb_id"]): r for r in ok}
    for method in methods:
        gres = []
        for g in groups:
            members = [pid for pid in g if pid in rmap and isinstance(rmap[pid].get(method), (int, float))]
            if len(members) < 2:
                continue
            affg = [affinity[pid.lower()] for pid in members]
            binding = [-float(rmap[pid][method]) for pid in members]
            gres.append({
                "members": members,
                "n": len(members),
                "spearman_rho": spearman_r(binding, affg),
                "kendall_tau_b": kendall_tau_b(binding, affg),
            })
        rhos = [g["spearman_rho"] for g in gres if g["spearman_rho"] is not None]
        taus = [g["kendall_tau_b"] for g in gres if g["kendall_tau_b"] is not None]
        ranking["methods"][method] = {
            "n_groups": len(gres),
            "n_cases": sum(g["n"] for g in gres),
            "spearman_mean": float(statistics.mean(rhos)) if rhos else None,
            "spearman_median": float(statistics.median(rhos)) if rhos else None,
            "kendall_mean": float(statistics.mean(taus)) if taus else None,
            "kendall_median": float(statistics.median(taus)) if taus else None,
            "groups": gres,
        }
    result = {
        "schema_id": "betelgeuze.step10_waveB_r4_casf2016_eval/1.0.0",
        **CLAIM_FLAGS,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "n_ids": len(ids),
        "n_ok": len(ok),
        "n_failed": len(ordered) - len(ok),
        "failed_ids": [r.get("pdb_id") for r in ordered if r.get("status") != "ok"],
        "model_path": str(model_path),
        "model_sha256": sha256_file(model_path) if Path(model_path).is_file() else None,
        "affinity_source": str(CASF_ROOT / "pdb_to_affinity.txt.original"),
        "affinity_source_sha256": sha256_file(CASF_ROOT / "pdb_to_affinity.txt.original"),
        "affinity_units": "pKd/pKi",
        "scoring_power": scoring,
        "ranking_power": ranking,
        "rows": ordered,
    }
    (WORK_ROOT / "casf2016_results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def pid_in(row: Mapping[str, Any], affinity: Mapping[str, float]) -> bool:
    return str(row.get("pdb_id", "")).lower() in affinity


def _prepare_pose_gate_cases(model_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    _set_threads(1)
    POSE_CASES_DIR.mkdir(parents=True, exist_ok=True)
    cases: list[dict[str, Any]] = []
    # CASF-85 from R35 list; reconstruct from local archive + persistent PDBs
    r35 = json.loads(R35_CASF85.read_text(encoding="utf-8"))
    casf85_ids = sorted({str(r.get("pdb_id") or r.get("case_id")).lower() for r in r35.get("rows", [])})
    for pid in casf85_ids:
        cdir = POSE_CASES_DIR / f"casf85_{pid}"
        cdir.mkdir(parents=True, exist_ok=True)
        receptor = cdir / "receptor.pdb"
        crystal = cdir / "crystal.sdf"
        input_sdf = cdir / "input.sdf"
        pocket_json = cdir / "pocket.json"
        try:
            raw_pdb = _casf_pdb_path(pid)
            mol = read_pickle_mol(_casf_ligand_pickle(pid))
            write_sdf_mol(mol, crystal, name=f"{pid}_crystal")
            rec_sha = _clean_receptor_from_path(raw_pdb, receptor, mol)
            pocket = pocket_from_heavy_coords(mol_heavy_coords(mol), padding=8.0, min_size=18.0)
            pocket_json.write_text(json.dumps(pocket, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            moved, transform = deterministic_rigid_transform(mol, f"casf85:{pid}", max_translation=1.5)
            write_sdf_coords(mol, moved, input_sdf, name=f"{pid}_input")
            cases.append({
                "case_id": f"casf85_{pid}",
                "cohort": "CASF-85",
                "pdb_id": pid,
                "source_group": None,
                "receptor_pdb": str(receptor),
                "receptor_pdb_sha256": rec_sha,
                "crystal_sdf": str(crystal),
                "crystal_sdf_sha256": sha256_file(crystal),
                "input_sdf": str(input_sdf),
                "input_sdf_sha256": sha256_file(input_sdf),
                "pocket": pocket,
                "pocket_json": str(pocket_json),
                "heavy_atoms": int(mol_heavy_coords(mol).shape[0]),
                "rotors": None,
                "raw_pdb_sha256": sha256_file(raw_pdb),
            })
        except Exception as exc:
            print(f"pose_gate case prep failed casf85 {pid}: {exc}", flush=True)
    # Sealed-R3 allowed 180 cases (Source C + non-C), explicitly NOT sealed_r4
    manifest = json.loads((SEALED_R3_DIR / "sealed_r3_manifest.json").read_text(encoding="utf-8"))
    for case in manifest.get("cases", []):
        cid = str(case.get("case_id") or case.get("pdb_id"))
        required = ("receptor_pdb", "crystal_sdf", "init_sdf", "pocket_json")
        if not all(Path(case.get(k, "")).is_file() for k in required):
            continue
        cases.append({
            "case_id": f"sealed_r3_{cid}",
            "cohort": "Source C-87" if case.get("source_group") == SOURCE_C_GROUP else "Sealed-R3-nonC-93",
            "source_cohort": "sealed_r3",
            "pdb_id": str(case.get("pdb_id")),
            "source_group": case.get("source_group"),
            "receptor_pdb": case["receptor_pdb"],
            "receptor_pdb_sha256": sha256_file(case["receptor_pdb"]),
            "crystal_sdf": case["crystal_sdf"],
            "crystal_sdf_sha256": sha256_file(case["crystal_sdf"]),
            "input_sdf": case["init_sdf"],
            "input_sdf_sha256": sha256_file(case["init_sdf"]),
            "pocket": json.loads(Path(case["pocket_json"]).read_text(encoding="utf-8")),
            "pocket_json": case["pocket_json"],
            "heavy_atoms": int(case.get("heavy_atoms", 0) or 0),
            "rotors": int(case.get("rotatable_bonds", 0) or 0),
        })
    meta = {
        "schema_id": "betelgeuze.step10_waveB_pose_gate_cases/1.0.0",
        "n_cases": len(cases),
        "cohort_counts": {
            c: sum(1 for x in cases if x["cohort"] == c)
            for c in sorted({x["cohort"] for x in cases})
        },
        "casf85_source": str(R35_CASF85),
        "casf85_source_sha256": sha256_file(R35_CASF85),
        "sealed_r3_manifest": str(SEALED_R3_DIR / "sealed_r3_manifest.json"),
        "sealed_r3_manifest_sha256": sha256_file(SEALED_R3_DIR / "sealed_r3_manifest.json"),
        "anti_leakage_note": "ONLY CASF-2016 (CASF-85 subset) and allowed Sealed-R3 cases (Source C-87 + non-C 93) are evaluated. Sealed-R4-Drug/R5 data were never read, trained on, or evaluated.",
    }
    (WORK_ROOT / "pose_gate_cases.json").write_text(json.dumps({"meta": meta, "cases": cases}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return cases, meta


def _write_pose_sdf_one(template_sdf: Path, coords: Sequence[Sequence[float]], out_sdf: Path) -> None:
    Chem, _, _ = load_rdkit()
    template = Chem.SDMolSupplier(str(template_sdf), removeHs=False, sanitize=True)[0]
    if template is None:
        raise ValueError(f"template SDF unreadable: {template_sdf}")
    writer = Chem.SDWriter(str(out_sdf))
    mol = Chem.Mol(template)
    conf = mol.GetConformer()
    for i, xyz in enumerate(coords):
        conf.SetAtomPosition(int(i), (float(xyz[0]), float(xyz[1]), float(xyz[2])))
    writer.write(mol)
    writer.close()


def _pose_gate_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    _set_threads(1)
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.rescorer_r2 import R2ComplexContext
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config
    from step10_waveA_common import prepare_scoring_context
    from step10_waveA_metal_proximal_30 import PIPELINE_EVAL_CONFIG

    case = dict(task["case"])
    out_dir = Path(task["out_dir"]) / case["case_id"]
    if out_dir.exists():
        shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        Chem, _, _ = load_rdkit()
        crystal_mol = Chem.SDMolSupplier(str(case["crystal_sdf"]), removeHs=False, sanitize=True)[0]
        input_mol = Chem.SDMolSupplier(str(case["input_sdf"]), removeHs=False, sanitize=True)[0]
        if crystal_mol is None or input_mol is None:
            raise ValueError("ligand SDF parse failed")
        result = run_docking_pipeline(
            case["receptor_pdb"],
            case["input_sdf"],
            out_dir / "pipeline",
            pocket=case["pocket"],
            scorer_v2_config=ScorerV2Config(),
            receptor_cleaning="rcsb_opt_in",
            post_relax=False,
            **{**PIPELINE_EVAL_CONFIG, "ils_thread_count": 1, "top_k": 16},
        )
        if result.get("status") != "ok":
            return {"case_id": case["case_id"], "cohort": case["cohort"], "status": "failed", "error": str(result.get("error")), "arms": {}}
        top_poses = json.loads(Path(result["top_poses_json_path"]).read_text(encoding="utf-8")).get("poses", [])
        if not top_poses:
            return {"case_id": case["case_id"], "cohort": case["cohort"], "status": "failed", "error": "empty_top_poses", "arms": {}}
        # Rebuild R2 context for R4 feature extraction using input ligand topology
        rec_crop, ligp, session, _rotors, pdef = prepare_scoring_context(
            Path(case["receptor_pdb"]), Path(case["input_sdf"]), case["pocket"]
        )
        base_ref = np.asarray(ligp.coordinates_np[0], dtype=np.float64)
        r2_ctx = R2ComplexContext.from_prepared(rec_crop, ligp, session, ligand_reference_coordinates=base_ref)
        coords_list = [np.asarray(pose["coordinates"], dtype=np.float64) for pose in top_poses]
        base_scores = [float(pose.get("score", 0.0)) for pose in top_poses]
        feats = extract_pose_feature_vectors(r2_ctx, coords_list, base_scores=base_scores)
        r4 = load_r4_rescorer(task["model_path"])
        r4_outs = r4.predict_from_feature_vectors(feats, feats)
        b0_scores = [float(p.get("score", 0.0)) for p in top_poses]
        r35_scores = [float(p.get("rescorer_r3_score", p.get("rescore_score", p.get("score", 0.0)))) for p in top_poses]
        r4_scores = [float(o["pose_score"]) for o in r4_outs]
        idx_b0 = int(np.argmin(b0_scores))
        idx_r35 = int(np.argmin(r35_scores))
        idx_r4 = int(np.argmin(r4_scores))
        selected = {"B0": idx_b0, "R3.5-MC-B0": idx_r35, "R4-PoseVS": idx_r4}
        # Evaluate selected top1 poses (dedupe identical indices)
        arms: dict[str, Any] = {}
        for name, idx in selected.items():
            pose_sdf = out_dir / f"{name.replace('/', '_')}_top1.sdf"
            _write_pose_sdf_one(Path(case["input_sdf"]), coords_list[idx], pose_sdf)
            # symmetry-corrected heavy RMSD via molecule graph matching
            pose_mol = Chem.SDMolSupplier(str(pose_sdf), removeHs=False, sanitize=True)[0]
            rmsd = symmetry_rmsd_mols(pose_mol, crystal_mol) if pose_mol is not None else None
            pb_audit, pb_sec = audit_poses_with_pb(pose_sdf, Path(case["crystal_sdf"]), Path(case["receptor_pdb"]))
            pb_valid, pb_fails = pb_audit.get(0, (False, ["not_audited"]))
            arms[name] = {
                "candidate_index": int(idx),
                "score": float((b0_scores if name == "B0" else r35_scores if name == "R3.5-MC-B0" else r4_scores)[idx]),
                "rmsd": rmsd,
                "pb_chem_valid": bool(pb_valid),
                "pb_fails": list(pb_fails),
                "success": bool(pb_valid and rmsd is not None and float(rmsd) <= 2.0),
                "pb_sec": float(pb_sec),
            }
        return {
            "case_id": case["case_id"],
            "cohort": case["cohort"],
            "source_cohort": case.get("source_cohort"),
            "source_group": case.get("source_group"),
            "pdb_id": case.get("pdb_id"),
            "status": "ok",
            "error": None,
            "n_candidates": len(top_poses),
            "n_polished": int(result.get("n_polished", len(top_poses)) or len(top_poses)),
            "arms": arms,
            "r4_top1_confidence_tier": str(r4_outs[idx_r4]["confidence_tier"]),
            "r4_top1_applicability_warning": r4_outs[idx_r4]["applicability_warning"],
            "r4_top1_predicted_pKd": float(r4_outs[idx_r4]["predicted_pKd"]),
            "r4_top1_vs_rank_score": float(r4_outs[idx_r4]["vs_rank_score"]),
            "r4_selected_changed_vs_r35": bool(idx_r4 != idx_r35),
            "r4_selected_changed_vs_b0": bool(idx_r4 != idx_b0),
            "r4_candidate_score_span": float(max(r4_scores) - min(r4_scores)),
            "r4_candidate_scores": r4_scores,
            "r35_candidate_scores": r35_scores,
            "b0_candidate_scores": b0_scores,
            "torch_imported": bool("torch" in sys.modules),
        }
    except Exception as exc:
        return {"case_id": case.get("case_id"), "cohort": case.get("cohort"), "status": "failed", "error": f"{type(exc).__name__}: {exc}", "arms": {}}


def run_pose_gate(model_path: Path, *, workers: int = 8, resume: bool = True) -> dict[str, Any]:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    cases, meta = _prepare_pose_gate_cases(model_path)
    rows: dict[str, dict[str, Any]] = {}
    if resume and POSE_OUT.is_file():
        for line in POSE_OUT.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows[str(r["case_id"])] = r
    pending = [c for c in cases if c["case_id"] not in rows or rows[c["case_id"]].get("status") != "ok"]
    print(f"r4_pose_gate: cases={len(cases)} pending={len(pending)} workers={workers}", flush=True)
    if pending:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(max_workers=int(workers), mp_context=ctx) as ex:
            fmap = {
                ex.submit(_pose_gate_worker, {"case": c, "out_dir": str(WORK_ROOT / "runs"), "model_path": str(model_path)}): c["case_id"]
                for c in pending
            }
            done = 0
            for fut in as_completed(fmap):
                cid = fmap[fut]
                try:
                    row = fut.result()
                except Exception as exc:
                    row = {"case_id": cid, "status": "failed", "error": f"{type(exc).__name__}: {exc}", "arms": {}}
                rows[cid] = row
                with POSE_OUT.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, allow_nan=False, sort_keys=True) + "\n")
                done += 1
                if done % 10 == 0 or done == len(pending):
                    print(f"r4_pose_gate: done {done}/{len(pending)} ok={sum(1 for r in rows.values() if r.get('status')=='ok')}", flush=True)
    ordered = [rows[c["case_id"]] for c in cases if c["case_id"] in rows]

    def summarize(selected_rows: Sequence[Mapping[str, Any]], label: str) -> dict[str, Any]:
        ok = [r for r in selected_rows if r.get("status") == "ok"]
        res: dict[str, Any] = {"cohort": label, "n_cases": len(selected_rows), "n_ok": len(ok), "n_failed": len(selected_rows) - len(ok), "arms": {}}
        for arm in ("B0", "R3.5-MC-B0", "R4-PoseVS"):
            aa = [r["arms"][arm] for r in ok if arm in r.get("arms", {})]
            succ = sum(1 for a in aa if a.get("success"))
            pb = sum(1 for a in aa if a.get("pb_chem_valid"))
            rmsds = [float(a["rmsd"]) for a in aa if isinstance(a.get("rmsd"), (int, float)) and math.isfinite(float(a["rmsd"]))]
            res["arms"][arm] = {
                "n": len(aa),
                "success": rate_block(succ, len(aa)),
                "pb_chem_valid_top1": rate_block(pb, len(aa)),
                "top1_rmsd": stats_block(rmsds),
            }
        if ok:
            r4 = [r["arms"]["R4-PoseVS"] for r in ok if "R4-PoseVS" in r.get("arms", {})]
            r35 = [r["arms"]["R3.5-MC-B0"] for r in ok if "R3.5-MC-B0" in r.get("arms", {})]
            pairs = [(a.get("success"), b.get("success")) for a, b in zip(r4, r35)]
            res["r4_vs_r35"] = {
                "paired_n": len(pairs),
                "r4_only": sum(1 for a, b in pairs if a and not b),
                "r35_only": sum(1 for a, b in pairs if b and not a),
                "both": sum(1 for a, b in pairs if a and b),
                "neither": sum(1 for a, b in pairs if not a and not b),
                "delta_success": sum(1 for a, b in pairs if a) - sum(1 for a, b in pairs if b),
                "changed_selection_cases": sum(1 for r in ok if r.get("r4_selected_changed_vs_r35")),
                "confidence_tiers": {t: sum(1 for r in ok if r.get("r4_top1_confidence_tier") == t) for t in ("high", "medium", "low")},
                "warning_cases": sum(1 for r in ok if r.get("r4_top1_applicability_warning")),
                "pb_chem_valid_top1_r4": rate_block(sum(1 for r in ok if r.get("arms", {}).get("R4-PoseVS", {}).get("pb_chem_valid")), len(ok)),
            }
        return res

    summary_rows = {
        "CASF-85": [r for r in ordered if r.get("cohort") == "CASF-85"],
        "Source C-87": [r for r in ordered if r.get("cohort") == "Source C-87"],
        "Sealed-R3-nonC-93": [r for r in ordered if r.get("cohort") == "Sealed-R3-nonC-93"],
        "Drug-like-partial-178": [r for r in ordered if r.get("cohort") in ("CASF-85", "Sealed-R3-nonC-93")],
        "All-local-265": ordered,
    }
    result = {
        "schema_id": "betelgeuze.step10_waveB_r4_pose_gate_eval/1.0.0",
        **CLAIM_FLAGS,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "model_path": str(model_path),
        "model_sha256": sha256_file(model_path) if Path(model_path).is_file() else None,
        "cases_meta": meta,
        "cohorts": {name: summarize(rows_sub, name) for name, rows_sub in summary_rows.items()},
        "rows": ordered,
    }
    (WORK_ROOT / "pose_gate_results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="R4-PoseVS evaluation")
    parser.add_argument("--model", default=str(DEFAULT_MODEL))
    parser.add_argument("--mode", choices=["casf2016", "pose_gate", "both", "rescue_casf2016", "rescue_pose_gate"], default="both")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--casf-one", default=None)
    parser.add_argument("--pose-one", default=None)
    args = parser.parse_args(argv)
    model_path = Path(args.model)
    if not model_path.is_file():
        raise SystemExit(f"model JSON missing: {model_path}")
    if args.casf_one:
        row = _casf2016_worker(
            {
                "pdb_id": str(args.casf_one),
                "case_dir": str(WORK_ROOT / "casf_cases" / str(args.casf_one)),
                "model_path": str(model_path),
            }
        )
        print(json.dumps(row, allow_nan=False, sort_keys=True))
        return 0
    if args.pose_one:
        payload = json.loads((WORK_ROOT / "pose_gate_cases.json").read_text(encoding="utf-8"))
        case = next((c for c in payload["cases"] if c["case_id"] == str(args.pose_one)), None)
        if case is None:
            raise SystemExit(f"unknown pose_gate case_id {args.pose_one}")
        row = _pose_gate_worker(
            {
                "case": case,
                "out_dir": str(WORK_ROOT / "runs"),
                "model_path": str(model_path),
            }
        )
        print(json.dumps(row, allow_nan=False, sort_keys=True))
        return 0
    if args.mode == "rescue_pose_gate":
        from concurrent.futures import ThreadPoolExecutor
        import subprocess

        payload = json.loads((WORK_ROOT / "pose_gate_cases.json").read_text(encoding="utf-8"))
        cases = payload["cases"]
        existing: dict[str, dict[str, Any]] = {}
        if POSE_OUT.is_file():
            for line in POSE_OUT.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    if r.get("status") == "ok":
                        existing[str(r["case_id"])] = r
        todo = [c for c in cases if c["case_id"] not in existing or existing[c["case_id"]].get("status") != "ok"]
        print(f"rescue_pose_gate: existing_ok={len(existing)} todo={len(todo)}", flush=True)
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        def run_one(case: dict[str, Any]) -> dict[str, Any]:
            cid = str(case["case_id"])
            try:
                proc = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve()), "--pose-one", cid, "--model", str(model_path)],
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=180,
                )
                if proc.returncode != 0:
                    return {"case_id": cid, "cohort": case.get("cohort"), "status": "failed", "error": f"subprocess_rc={proc.returncode}:{(proc.stderr or '')[-300:]}", "arms": {}}
                return json.loads(proc.stdout.strip().splitlines()[-1])
            except Exception as exc:
                return {"case_id": cid, "cohort": case.get("cohort"), "status": "failed", "error": f"rescue_exc:{type(exc).__name__}:{exc}", "arms": {}}

        rescued = dict(existing)
        done = 0
        with ThreadPoolExecutor(max_workers=int(args.workers)) as ex:
            for r in ex.map(run_one, todo):
                rescued[str(r["case_id"])] = r
                done += 1
                if done % 10 == 0 or done == len(todo):
                    print(f"rescue_pose_gate: done {done}/{len(todo)} ok={sum(1 for x in rescued.values() if x.get('status')=='ok')}", flush=True)
        ordered = [rescued[c["case_id"]] for c in cases if c["case_id"] in rescued]
        POSE_OUT.write_text(
            "\n".join(json.dumps(r, allow_nan=False, sort_keys=True) for r in ordered) + "\n",
            encoding="utf-8",
        )
        print(f"rescue_pose_gate: wrote {POSE_OUT} ok={sum(1 for r in ordered if r.get('status')=='ok')}/{len(ordered)}", flush=True)
        args.mode = "pose_gate"
    if args.mode == "rescue_casf2016":
        from concurrent.futures import ThreadPoolExecutor
        import subprocess

        ids = sorted(
            {
                line.strip().split("_", 1)[0]
                for line in (CASF_ROOT / "data_5_sdf.list").read_text().splitlines()
                if line.strip()
            }
        )
        existing: dict[str, dict[str, Any]] = {}
        if CASF_OUT.is_file():
            for line in CASF_OUT.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    if r.get("status") == "ok":
                        existing[str(r["pdb_id"])] = r
        todo = [pid for pid in ids if pid not in existing]
        print(f"rescue_casf2016: existing_ok={len(existing)} todo={len(todo)}", flush=True)
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        def run_one(pid: str) -> dict[str, Any]:
            try:
                proc = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve()), "--casf-one", pid, "--model", str(model_path)],
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=120,
                )
                if proc.returncode != 0:
                    return {"pdb_id": pid, "status": "failed", "error": f"subprocess_rc={proc.returncode}:{(proc.stderr or '')[-200:]}"}
                return json.loads(proc.stdout.strip().splitlines()[-1])
            except Exception as exc:
                return {"pdb_id": pid, "status": "failed", "error": f"rescue_exc:{type(exc).__name__}:{exc}"}

        rescued = dict(existing)
        with ThreadPoolExecutor(max_workers=int(args.workers)) as ex:
            for r in ex.map(run_one, todo):
                rescued[str(r["pdb_id"])] = r
        ordered = [rescued[pid] for pid in ids if pid in rescued]
        CASF_OUT.write_text(
            "\n".join(json.dumps(r, allow_nan=False, sort_keys=True) for r in ordered) + "\n",
            encoding="utf-8",
        )
        print(f"rescue_casf2016: wrote {CASF_OUT} ok={sum(1 for r in ordered if r.get('status')=='ok')}/{len(ordered)}", flush=True)
        args.mode = "casf2016"
    if args.mode in ("casf2016", "both"):
        r = run_casf2016(model_path, workers=args.workers, resume=not args.no_resume)
        print("r4_casf2016 done:", json.dumps({m: {k: v for k, v in d.items() if k in ("n", "pearson_r_binding_strength_vs_affinity", "spearman_rho_binding_strength_vs_affinity", "rmse")} for m, d in r["scoring_power"].items()}), flush=True)
    if args.mode in ("pose_gate", "both"):
        r = run_pose_gate(model_path, workers=args.workers, resume=not args.no_resume)
        print("r4_pose_gate done:", json.dumps({c: {a: v["success"] for a, v in d["arms"].items()} for c, d in r["cohorts"].items()}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
