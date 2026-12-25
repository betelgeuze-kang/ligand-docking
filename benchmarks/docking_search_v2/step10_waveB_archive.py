#!/usr/bin/env python3
"""Persistent Wave 10B data archive materialization and provenance manifest.

Creates new persistent data ONLY under /home/betelgeuze/.betelgeuze/benchmarks:
  * casf2016_rcsb: 260 fetched RCSB PDBs for CASF-2016 core (existing manifest
    from fetch is verified; all 285 core IDs covered with 25 local originals).
  * lit_pcba/<target>: cleaned receptor.pdb, pocket.json, actives.tsv.gz,
    decoys.tsv.gz, ligands_metadata.json for 5 core + 5 extra public targets.
No repo existing data is modified; no sealed data is read.
"""

from __future__ import annotations

import csv
import gzip
import json
from pathlib import Path
import shutil
import sys
import time
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from step10_waveA_common import (  # noqa: E402
    CASF_ROOT,
    LIT_PCBA_LABELS,
    RCSB_CACHE,
    STANDARD_AMINO_ACIDS,
    WATER_RESNAMES,
    load_rdkit,
    parse_pdb_receptor_clean,
    sha256_file,
    write_all_atom_pdb,
)
from step10_waveA_lit_pcba_uncapped import POCKET_FROM_STEP7  # noqa: E402

PERSIST_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks")
CASF_PERSIST = PERSIST_ROOT / "casf2016_rcsb"
LIT_PERSIST = PERSIST_ROOT / "lit_pcba"
SMILES_SOURCE_ROOT = Path(
    "/tmp/step10_wave10A/w1/lit_pcba_smiles/LIT_PCBA_AVE_docked_released/Gold"
)
EXPECTED_CAP_BYTES = 3 * 1024 ** 3

# target -> (receptor PDB, bound ligand key or exact pocket, source, role)
TARGET_SPECS = {
    "ESR1_ant": {"pdb": "1XP1", "kind": "exact_pocket", "role": "core5"},
    "ESR1_ago": {
        "pdb": "4IVW",
        "kind": "cofactor_ligand",
        "ligand": ("A", "601", "1GJ"),
        "role": "core5",
    },
    "MTORC1": {
        "pdb": "1FAP",
        "kind": "cofactor_ligand",
        "ligand": ("A", "108", "RAP"),
        "role": "core5",
    },
    "PPARG": {"pdb": "2I4J", "kind": "auto_ligand", "role": "core5"},
    "TP53": {
        "pdb": "2VUK",
        "kind": "cofactor_ligand",
        "ligand": ("B", "1291", "P83"),
        "role": "core5",
    },
    "FEN1": {
        "pdb": "5FV7",
        "kind": "auto_ligand",
        "role": "extra5",
    },
    "GBA": {"pdb": "2V3D", "kind": "auto_ligand", "role": "extra5"},
    "KAT2A": {"pdb": "5H84", "kind": "auto_ligand", "role": "extra5"},
    "OPRK1": {"pdb": "6B73", "kind": "auto_ligand", "role": "extra5"},
    "PKM2": {"pdb": "4JPG", "kind": "auto_ligand", "role": "extra5"},
}


def _dir_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _ligand_heavy_coords(
    pdb_text: str, chain: str, seq: str, resname: str
) -> tuple[np.ndarray, int]:
    pts = []
    atoms = 0
    for line in pdb_text.splitlines():
        if not line.startswith(("ATOM  ", "HETATM")):
            continue
        if (
            line[21] == chain
            and line[22:27].strip() == seq
            and line[17:20].strip().upper() == resname.upper()
        ):
            elem = line[76:78].strip().upper()
            if not elem:
                elem = "".join(c for c in line[12:16] if c.isalpha()).upper()[:1]
            if elem in {"H", "D"}:
                continue
            try:
                pts.append(
                    [
                        float(line[30:38]),
                        float(line[38:46]),
                        float(line[46:54]),
                    ]
                )
                atoms += 1
            except ValueError:
                continue
    if not pts:
        raise ValueError(f"no heavy ligand atoms for {chain}:{seq}:{resname}")
    return np.asarray(pts, dtype=np.float64), atoms


def _auto_ligand(pdb_text: str) -> tuple[str, str, str, int]:
    Chem, _, _ = load_rdkit()
    counts: dict[tuple[str, str, str], int] = {}
    for line in pdb_text.splitlines():
        if not line.startswith("HETATM"):
            continue
        rn = line[17:20].strip().upper()
        if rn in WATER_RESNAMES or rn in STANDARD_AMINO_ACIDS:
            continue
        elem = line[76:78].strip().upper()
        if not elem:
            elem = "".join(c for c in line[12:16] if c.isalpha()).upper()[:1]
        if elem in {"H", "D"}:
            continue
        key = (line[21], line[22:27].strip(), rn)
        counts[key] = counts.get(key, 0) + 1
    if not counts:
        raise ValueError("no organic HETATM ligand found for auto_ligand")
    # deterministic: largest heavy atom count; exclude common buffer/ions/small
    buffer_names = {
        "SO4", "PO4", "GOL", "EDO", "ACT", "CL", "NA", "K", "MG", "ZN",
        "CA", "MN", "FE", "CU", "CO", "NI", "CD", "HG", "HOH", "DMS",
        "PEG", "MPD", "TRS", "EPE", "FMT", "ACN", "IPA", "NO3", "I", "BR",
        "CL", "F", "SCN", "BME", "DTT", "GSH", "NAG", "FUC", "MAN", "BMA",
    }
    candidates = [(n, key) for key, n in counts.items() if key[2] not in buffer_names and n >= 6]
    if not candidates:
        raise ValueError("no suitable organic ligand among HETATM")
    candidates.sort(key=lambda item: (-item[0], item[1]))
    n, (chain, seq, resname) = candidates[0]
    return chain, seq, resname, n


def materialize_lit_target(target: str, spec: dict[str, Any]) -> dict[str, Any]:
    out_dir = LIT_PERSIST / target
    out_dir.mkdir(parents=True, exist_ok=True)
    pdb_id = spec["pdb"].upper()
    local_cache = RCSB_CACHE / f"{pdb_id}.pdb"
    persistent_raw = LIT_PERSIST / "rcsb" / f"{pdb_id}.pdb"
    if local_cache.is_file():
        raw_text = local_cache.read_text(errors="ignore")
        receptor_source = str(local_cache)
        receptor_source_sha = sha256_file(local_cache)
    elif persistent_raw.is_file():
        raw_text = persistent_raw.read_text(errors="ignore")
        receptor_source = str(persistent_raw)
        receptor_source_sha = sha256_file(persistent_raw)
    else:
        raise FileNotFoundError(f"receptor PDB missing for {target}: {pdb_id}")
    parsed, _cleaned = parse_pdb_receptor_clean(raw_text, keep_metals=True)
    receptor_path = out_dir / "receptor.pdb"
    write_all_atom_pdb(parsed, receptor_path)
    if spec["kind"] == "exact_pocket":
        pocket = {
            "center": list(POCKET_FROM_STEP7["center"]),
            "size": list(POCKET_FROM_STEP7["size"]),
            "source": str(POCKET_FROM_STEP7["source"]),
            "pdb_id": pdb_id.lower(),
        }
        ligand_meta = {
            "source": "exact Step-7 pocket provenance (hetatm:AIH:A:600)",
            "ligand": ["A", "600", "AIH"],
        }
    else:
        if spec["kind"] == "cofactor_ligand":
            chain, seq, resname = spec["ligand"]
        else:
            chain, seq, resname, _n = _auto_ligand(raw_text)
        coords, n_heavy = _ligand_heavy_coords(raw_text, chain, seq, resname)
        lo = coords.min(axis=0)
        hi = coords.max(axis=0)
        extent = hi - lo
        center = 0.5 * (lo + hi)
        size = np.maximum(extent + 16.0, 18.0)
        pocket = {
            "center": [float(v) for v in center],
            "size": [float(v) for v in size],
            "source": f"cofactor_ligand_bbox_plus_16A_padding:{resname}:{chain}:{seq}",
            "pdb_id": pdb_id.lower(),
            "ligand_heavy_atoms": int(n_heavy),
            "ligand_bbox_extent": [float(v) for v in extent],
        }
        ligand_meta = {
            "source": "bound cofactor/ligand heavy atom bbox + 16 A padding (min 18 A)",
            "ligand": [chain, seq, resname],
            "ligand_heavy_atoms": int(n_heavy),
        }
    pocket_path = out_dir / "pocket.json"
    pocket_path.write_text(json.dumps(pocket, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # labels + archive SMILES -> compressed active/decoy sets
    smiles_dir = SMILES_SOURCE_ROOT / target
    smiles: dict[str, str] = {}
    for name in ("ligands_T_std.smi", "ligands_V_std.smi"):
        path = smiles_dir / name
        if not path.is_file():
            raise FileNotFoundError(f"missing LIT smiles file {path}")
        for line in path.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                smiles[parts[1].strip()] = parts[0].strip()
    actives: list[tuple[str, str]] = []
    decoys: list[tuple[str, str]] = []
    labels_rows = 0
    matched_rows = 0
    with LIT_PCBA_LABELS.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if str(row.get("target", "")).strip() != target:
                continue
            labels_rows += 1
            lid = str(row.get("ligand_id", "")).strip()
            smi = smiles.get(lid)
            if not smi:
                continue
            matched_rows += 1
            if int(str(row.get("is_binder", "0")).strip() or 0) == 1:
                actives.append((lid, smi))
            else:
                decoys.append((lid, smi))
    actives.sort(key=lambda x: x[0])
    decoys.sort(key=lambda x: x[0])

    def write_tsv_gz(path: Path, rows: list[tuple[str, str]]) -> dict[str, Any]:
        with path.open("wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
                gz.write(b"ligand_id\tsmiles\n")
                for lid, smi in rows:
                    gz.write(f"{lid}\t{smi}\n".encode("utf-8"))
        return {
            "path": str(path),
            "n": len(rows),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }

    active_meta = write_tsv_gz(out_dir / "actives.tsv.gz", actives)
    decoy_meta = write_tsv_gz(out_dir / "decoys.tsv.gz", decoys)
    metadata = {
        "schema_id": "betelgeuze.step10_waveB_lit_target_materialization/1.0.0",
        "target": target,
        "role": spec["role"],
        "receptor": {
            "pdb_id": pdb_id,
            "source_path": receptor_source,
            "source_sha256": receptor_source_sha,
            "cleaned_receptor_pdb": str(receptor_path),
            "cleaned_receptor_pdb_sha256": sha256_file(receptor_path),
            "bytes": receptor_path.stat().st_size,
        },
        "pocket": {
            "path": str(pocket_path),
            "sha256": sha256_file(pocket_path),
            "definition": pocket,
            "provenance": ligand_meta,
        },
        "ligand_sets": {
            "labels_rows_target": labels_rows,
            "matched_smiles": matched_rows,
            "n_active": len(actives),
            "n_decoy": len(decoys),
            "active_prevalence": len(actives) / matched_rows if matched_rows else None,
            "actives_tsv_gz": active_meta,
            "decoys_tsv_gz": decoy_meta,
            "smiles_source_dir": str(smiles_dir),
            "smiles_source_files": [
                {"path": str(smiles_dir / n), "sha256": sha256_file(smiles_dir / n)}
                for n in ("ligands_T_std.smi", "ligands_V_std.smi")
            ],
        },
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }
    (out_dir / "ligands_metadata.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return metadata


def main() -> int:
    started = time.perf_counter()
    PERSIST_ROOT.mkdir(parents=True, exist_ok=True)
    # CASF verification summary
    casf_manifest_path = CASF_PERSIST / "manifest.json"
    casf_manifest = json.loads(casf_manifest_path.read_text(encoding="utf-8"))
    status_counts: dict[str, int] = {}
    for row in casf_manifest["rows"]:
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
    casf_rcsb_ids = {r["pdb_id"] for r in casf_manifest["rows"] if r["status"] in ("downloaded", "cached")}
    casf_local_ids = set(casf_manifest["local_complete_ids"])
    casf_covered = sorted(casf_rcsb_ids | casf_local_ids)
    casf_missing = sorted(set(casf_manifest["all_ids"] if "all_ids" in casf_manifest else []) - set(casf_covered))
    # rederive all IDs from source list
    list_lines = [
        line.strip()
        for line in (CASF_ROOT / "data_5_sdf.list").read_text().splitlines()
        if line.strip()
    ]
    all_ids = sorted({line.split("_", 1)[0] for line in list_lines})
    local_dirs = sorted(d.name for d in CASF_ROOT.iterdir() if d.is_dir() and d.name != "data_5_sdf")
    casf_covered = sorted(set(casf_rcsb_ids) | set(local_dirs))
    casf_missing = sorted(set(all_ids) - set(casf_covered))
    casf_summary = {
        "persistent_dir": str(CASF_PERSIST),
        "fetched_pdb_count": len(casf_rcsb_ids),
        "fetch_status_counts": status_counts,
        "downloaded_bytes": _dir_bytes(CASF_PERSIST / "manifest.json") + sum(
            int(r.get("bytes", 0)) for r in casf_manifest["rows"]
        ),
        "local_original_pdb_count": len(local_dirs),
        "total_covered_count": len(casf_covered),
        "missing_count": len(casf_missing),
        "missing_ids": casf_missing,
        "manifest_path": str(casf_manifest_path),
        "manifest_sha256": sha256_file(casf_manifest_path),
        "archive_source": casf_manifest.get("source"),
        "source_list_sha256": sha256_file(CASF_ROOT / "data_5_sdf.list"),
        "affinity_file_sha256": sha256_file(CASF_ROOT / "pdb_to_affinity.txt.original"),
    }
    lit_manifest: dict[str, Any] = {}
    for target, spec in TARGET_SPECS.items():
        try:
            meta = materialize_lit_target(target, spec)
            lit_manifest[target] = {
                "role": meta["role"],
                "pdb_id": meta["receptor"]["pdb_id"],
                "receptor_sha256": meta["receptor"]["cleaned_receptor_pdb_sha256"],
                "pocket_sha256": meta["pocket"]["sha256"],
                "n_active": meta["ligand_sets"]["n_active"],
                "n_decoy": meta["ligand_sets"]["n_decoy"],
                "matched_smiles": meta["ligand_sets"]["matched_smiles"],
                "metadata_path": str(LIT_PERSIST / target / "ligands_metadata.json"),
                "status": "ok",
            }
        except Exception as exc:
            lit_manifest[target] = {
                "role": spec["role"],
                "pdb_id": spec["pdb"],
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
            }
    lit_root_manifest = {
        "schema_id": "betelgeuze.step10_waveB_lit_pcba_manifest/1.0.0",
        "persistent_dir": str(LIT_PERSIST),
        "core5_targets": [t for t, s in TARGET_SPECS.items() if s["role"] == "core5"],
        "targets": lit_manifest,
        "n_targets_ok": sum(1 for m in lit_manifest.values() if m["status"] == "ok"),
        "n_core5_ok": sum(
            1
            for t, m in lit_manifest.items()
            if m["status"] == "ok" and m["role"] == "core5"
        ),
        "n_extra5_ok": sum(
            1
            for t, m in lit_manifest.items()
            if m["status"] == "ok" and m["role"] == "extra5"
        ),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }
    (LIT_PERSIST / "manifest.json").write_text(
        json.dumps(lit_root_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    total_persistent_bytes = _dir_bytes(PERSIST_ROOT)
    summary = {
        "schema_id": "betelgeuze.step10_waveB_archive_summary/1.0.0",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "persistent_root": str(PERSIST_ROOT),
        "casf2016": casf_summary,
        "lit_pcba": lit_root_manifest,
        "persistent_total_bytes": total_persistent_bytes,
        "persistent_total_gib": total_persistent_bytes / (1024 ** 3),
        "persistent_cap_gib": 3.0,
        "within_cap": total_persistent_bytes <= EXPECTED_CAP_BYTES,
        "disk_free_gib_end": shutil.disk_usage("/").free / (1024 ** 3),
        "wall_sec": time.perf_counter() - started,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    out = Path("/tmp/step10_waveB/archive_summary.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "casf_fetched": casf_summary["fetched_pdb_count"],
        "casf_covered": casf_summary["total_covered_count"],
        "casf_missing": casf_summary["missing_count"],
        "lit_ok": lit_root_manifest["n_targets_ok"],
        "lit_core5": lit_root_manifest["n_core5_ok"],
        "persistent_gib": summary["persistent_total_gib"],
        "disk_free_gib": summary["disk_free_gib_end"],
    }, indent=1))
    return 0 if casf_summary["missing_count"] == 0 and lit_root_manifest["n_core5_ok"] >= 5 else 1


if __name__ == "__main__":
    raise SystemExit(main())
