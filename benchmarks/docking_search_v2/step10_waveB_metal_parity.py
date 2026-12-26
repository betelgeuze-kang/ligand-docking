#!/usr/bin/env python3
"""Default-off (metal_coordination=False) bit-exact parity on 1gpk/1h23/3ag9.

Compares baseline native site (/tmp/step9_waveC_w1_site_portable) against w3
early metal-v2 AVX2 site (/tmp/step10_wave10B/w3_early_site) for crystal-pose
ScorerV2 total_score with metal_coordination=False.  Requirement: max|dscore|=0.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from step10_waveA_common import (  # noqa: E402
    CASF_ROOT,
    parse_pdb_receptor_clean,
    write_all_atom_pdb,
    write_sdf_mol,
    pocket_from_heavy_coords,
    mol_heavy_coords,
    read_pickle_mol,
    sha256_file,
)

PERSIST = Path("/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb")
BASELINE_SITE = Path("/tmp/step9_waveC_w1_site_portable")
EARLY_SITE = Path("/tmp/step10_wave10B/w3_early_site")
OUT_JSON = Path("/tmp/step10_waveB/metal_default_off_parity.json")
OUT_MD = Path("/tmp/step10_waveB/metal_default_off_parity.md")
CASE_IDS = ("1gpk", "1h23", "3ag9")


def _prepare(pdb_id: str) -> dict[str, Any]:
    from step10_waveA_common import prepare_scoring_context
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

    root = Path("/tmp/step10_waveB/metal_parity_cases") / pdb_id
    root.mkdir(parents=True, exist_ok=True)
    local_dir = CASF_ROOT / pdb_id.lower()
    if local_dir.is_dir():
        files = sorted(local_dir.glob("*.pdb"))
        raw = files[0]
    else:
        raw = PERSIST / f"{pdb_id.upper()}.pdb"
    parsed, _ = parse_pdb_receptor_clean(raw.read_text(errors="ignore"), keep_metals=True)
    rec = root / "receptor.pdb"
    write_all_atom_pdb(parsed, rec)
    mol = read_pickle_mol(CASF_ROOT / "data_5_sdf" / f"{pdb_id.lower()}_ligand")
    lig = root / "crystal.sdf"
    write_sdf_mol(mol, lig)
    pocket = pocket_from_heavy_coords(mol_heavy_coords(mol), padding=8.0, min_size=18.0)
    rec_crop, ligp, session, _rot, _p = prepare_scoring_context(
        rec, lig, pocket, config=ScorerV2Config(metal_coordination=False)
    )
    coords = np.asarray(ligp.coordinates_np[0], dtype=np.float64)
    terms = session.score_terms(coords)
    return {
        "pdb_id": pdb_id,
        "raw_pdb": str(raw),
        "raw_pdb_sha256": sha256_file(raw),
        "receptor_pdb_sha256": sha256_file(rec),
        "crystal_sdf_sha256": sha256_file(lig),
        "total_score": float(terms["total_score"]),
        "score_terms": {str(k): float(v) for k, v in terms.items()},
        "native_module": sys.modules.get("betelgeuze_engine_v2_native").__file__ if "betelgeuze_engine_v2_native" in sys.modules else None,
        "anion_or_metal_present": True,
    }


def _worker(args: argparse.Namespace) -> int:
    out = _prepare(args.worker_case)
    print(json.dumps(out, sort_keys=True))
    return 0


def _run_with_site(site: Path, pdb_id: str) -> dict[str, Any]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = f"{site}:{ROOT}:{Path(__file__).resolve().parent}"
    proc = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--worker-case", pdb_id],
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"worker {pdb_id} {site} failed: {proc.stderr[-1000:]}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="metal v2 default-off parity")
    parser.add_argument("--worker-case", default=None)
    args = parser.parse_args(argv)
    if args.worker_case:
        return _worker(args)
    baseline = {}
    early = {}
    for pid in CASE_IDS:
        baseline[pid] = _run_with_site(BASELINE_SITE, pid)
        early[pid] = _run_with_site(EARLY_SITE, pid)
    rows = []
    for pid in CASE_IDS:
        b = baseline[pid]
        e = early[pid]
        d = abs(float(b["total_score"]) - float(e["total_score"]))
        term_diffs = {
            k: abs(float(b["score_terms"].get(k, 0.0)) - float(e["score_terms"].get(k, 0.0)))
            for k in sorted(set(b["score_terms"]) | set(e["score_terms"]))
        }
        rows.append(
            {
                "pdb_id": pid,
                "baseline_total_score": b["total_score"],
                "early_v2_total_score": e["total_score"],
                "abs_diff": d,
                "max_abs_term_diff": max(term_diffs.values()) if term_diffs else 0.0,
                "baseline_native": b["native_module"],
                "early_native": e["native_module"],
                "raw_pdb_sha256": b["raw_pdb_sha256"],
            }
        )
    max_diff = max(r["abs_diff"] for r in rows)
    report = {
        "schema_id": "betelgeuze.step10_waveB_metal_default_off_parity/1.0.0",
        "case_ids": list(CASE_IDS),
        "baseline_site": str(BASELINE_SITE),
        "early_metal_v2_site": str(EARLY_SITE),
        "metal_coordination": False,
        "rows": rows,
        "max_abs_delta_total_score": max_diff,
        "max_abs_delta_term": max(r["max_abs_term_diff"] for r in rows),
        "bit_exact_gate_pass": bool(max_diff == 0.0),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md = [
        "# Metal v2 default-off parity (1gpk/1h23/3ag9)",
        "",
        f"- baseline site `{BASELINE_SITE}` vs early metal-v2 site `{EARLY_SITE}`; metal_coordination=False.",
        f"- **max |d total_score| = {max_diff:.3e}**; max |d term| = {report['max_abs_delta_term']:.3e}; gate `{report['bit_exact_gate_pass']}`.",
        "",
        "| Case | Baseline B0 | Early-v2 B0 | abs diff |",
        "|---|---:|---:|---:|",
    ]
    for r in rows:
        md.append(f"| {r['pdb_id']} | {r['baseline_total_score']:.12f} | {r['early_v2_total_score']:.12f} | {r['abs_diff']:.3e} |")
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"max_abs_delta": max_diff, "gate": report["bit_exact_gate_pass"]}, indent=1))
    return 0 if max_diff == 0.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
