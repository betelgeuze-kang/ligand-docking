#!/usr/bin/env python3
"""Step 11 Stage 2.2 W2: full 1,801-candidate structural, crystallography and
external PoseBusters 0.3.1 crystal self-check eligibility audit.

Research-discovery audit only.  Strictly read-only against the frozen Stage
1.1/1.3/1.4/1.5/2.0/2.1 caches and the frozen 1,801-candidate manifest.  All
new mmCIF downloads and large detail JSONs live only under the persistent
Stage-2.2 directory and are never committed.  The pipeline never runs docking,
model training/inference, RMSD evaluation or GPU jobs; it never imports torch,
never creates ``locked_v1/`` and never seals or writes to the vault.  All five
claim flags remain False and G4/G6 statuses remain BLOCKED.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import gzip
import hashlib
import importlib
import json
import math
import os
import platform
import random
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parents[1]

SCHEMA_ID = "betelgeuze.step11_stage2_2_w2_structural_pb_audit/1.0.0"
DETAIL_SCHEMA_ID = (
    "betelgeuze.step11_stage2_2_w2_structural_pb_1801_detail/1.0.0"
)
STAGE = "STEP11_STAGE2_2_STRUCTURAL_CRYSTALLOGRAPHY_POSEBUSTERS_AUDIT"
WORKER = "W2"
VERSION = "v0.13.0-beta"
BASE_COMMIT = "32f19d174ea3eefb65732c202cf3fbb22bbdc752"
BRANCH = "feat/step11-s22-w2-structural-pb-1801"
LABEL = "RESEARCH_DISCOVERY_ONLY_ZERO_TRAINING_NO_SEAL"

PERSIST_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2"
)
MANIFEST_PATH = PERSIST_ROOT / "frozen_population_1801_manifest.json"
MMCIF_DIR = PERSIST_ROOT / "mmcif"
PB_TMP_DIR = PERSIST_ROOT / "pb_tmp"
DETAIL_PATH = PERSIST_ROOT / "w2_structural_pb_1801_detail.json"

EVIDENCE_JSON_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_2_w2_structural_pb_audit.json"
)
EVIDENCE_MD_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_2_w2_structural_pb_audit.md"
)

VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")
VAULT_CANDIDATES = VAULT_ROOT / "candidates"
STAGE14_MMCIF = (
    Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity")
    / "mmcif"
)
HIST_STRUCTURAL = VAULT_ROOT / "work" / "structural_filter_results.json"
HIST_PB = VAULT_ROOT / "work" / "pb_results2.json"
HIST_EXISTING772 = VAULT_ROOT / "work" / "query_candidates.json"
HIST_REP39 = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity/"
    "analysis/downloaded_reps_structural_pb.json"
)

MMCIF_URL_TEMPLATE = "https://files.rcsb.org/download/{pdb_id}.cif.gz"
MAX_HTTP_WORKERS = 2
MAX_CPU_WORKERS = 4
HTTP_TIMEOUT_SEC = 90
HTTP_MAX_RETRIES = 5
MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024 * 1024
DISK_FREE_FLOOR_GIB = 50.0
MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
CONTACT_CUTOFF_A = 5.0
RETRYABLE_HTTP_STATUS = frozenset({408, 429, 500, 502, 503, 504})

EXPECTED_N_ENTRIES = 1801
EXPECTED_N_CLUSTERS = 479
YEAR_RANGE = tuple(range(2015, 2027))
W1_ASSUMED_P_STRUCT = 0.298929
W1_ASSUMED_P_PB_GIVEN_STRUCT = 0.922342
W1_ASSUMED_STRUCTURAL_PB_PRODUCT = (
    W1_ASSUMED_P_STRUCT * W1_ASSUMED_P_PB_GIVEN_STRUCT
)
STAGE2_1_HISTORICAL_RHO = 0.3352278514288797

CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
G4_STATUS = "BLOCKED"
G6_STATUS = "BLOCKED"
STAGE2_TRAINING_AUTHORIZED = False

WATER_CCDS = frozenset({"HOH", "WAT", "DOD", "H2O"})
AA3_TO_ONE = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
    "MSE": "M", "SEC": "U", "PYL": "O", "ASX": "B", "GLX": "Z",
    "UNK": "X",
    # Nucleic-acid residue names in PDBx/mmCIF.
    "A": "A", "C": "C", "G": "G", "U": "U", "T": "T", "I": "A",
    "DA": "A", "DC": "C", "DG": "G", "DT": "T", "DU": "U", "DI": "A",
}


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def sha256_file(path: str | Path) -> str:
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_sequence(value: Any) -> str:
    return re.sub(r"[^A-Za-z]", "", str(value or "")).upper()


def rate(numerator: int, denominator: int) -> float | None:
    if not denominator:
        return None
    return round(float(numerator) / float(denominator), 9)


def write_json_atomic(path: str | Path, payload: Any, *, indent: int = 2) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=indent, sort_keys=False) + "\n"
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return sha256_file(path)


def write_text_atomic(path: str | Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _base_modules():
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    g6 = importlib.import_module("step11_g6_sealed_r5_pipeline")
    s14 = importlib.import_module(
        "step11_stage1_4_g6_diversity_audit"
    )
    return g6, s14


def _package_version(dist_name: str, module_name: str | None = None) -> str | None:
    try:
        return importlib.metadata.version(dist_name)
    except Exception:
        pass
    if module_name:
        try:
            module = importlib.import_module(module_name)
            version = getattr(module, "__version__", None)
            if version is not None:
                return str(version)
        except Exception:
            return None
    return None


def _torch_import_status() -> dict[str, Any]:
    torch_prefix = "torch" + "."
    loaded = sorted(
        name
        for name in list(sys.modules)
        if (name == "torch" or name.startswith(torch_prefix))
        and sys.modules.get(name) is not None
    )
    return {
        "torch_imported": bool(loaded),
        "torch_modules_loaded": loaded[:10],
        "zero_torch_runtime": not loaded,
    }


def _worker_env() -> None:
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(key, "1")
    if sys.modules.get("torch") is not None:
        raise RuntimeError("zero-torch guard violated in worker")


def _disk_free_gib(path: str | Path) -> float:
    usage = shutil.disk_usage(str(path))
    return float(usage.free) / float(1024**3)


def _assert_disk_free_floor(path: str | Path = PERSIST_ROOT) -> float:
    free = _disk_free_gib(path)
    if free < DISK_FREE_FLOOR_GIB:
        raise RuntimeError(
            f"disk free {free:.3f} GiB below floor {DISK_FREE_FLOOR_GIB} GiB"
        )
    return free


# ---------------------------------------------------------------------------
# Frozen manifest
# ---------------------------------------------------------------------------


def load_manifest(path: str | Path = MANIFEST_PATH) -> tuple[dict[str, Any], str]:
    path = Path(path)
    if not path.is_file():
        raise RuntimeError(f"frozen manifest missing: {path}")
    raw = path.read_bytes()
    digest = sha256_bytes(raw)
    manifest = json.loads(raw.decode("utf-8"))
    entries = manifest.get("entries")
    clusters = manifest.get("preliminary_clusters")
    if not isinstance(entries, list) or len(entries) != EXPECTED_N_ENTRIES:
        raise RuntimeError(
            f"manifest entries {len(entries) if isinstance(entries, list) else None}"
            f" != {EXPECTED_N_ENTRIES}"
        )
    if not isinstance(clusters, list) or len(clusters) != EXPECTED_N_CLUSTERS:
        raise RuntimeError(
            f"manifest clusters {len(clusters) if isinstance(clusters, list) else None}"
            f" != {EXPECTED_N_CLUSTERS}"
        )
    if int(manifest.get("n_entries", -1)) != EXPECTED_N_ENTRIES:
        raise RuntimeError("manifest n_entries mismatch")
    if int(manifest.get("n_preliminary_clusters", -1)) != EXPECTED_N_CLUSTERS:
        raise RuntimeError("manifest n_preliminary_clusters mismatch")
    by_pdb: dict[str, Mapping[str, Any]] = {}
    for entry in entries:
        pdb_id = str(entry.get("pdb_id", "")).strip().upper()
        if not pdb_id or pdb_id in by_pdb:
            raise RuntimeError(f"duplicate or empty manifest pdb_id: {pdb_id}")
        if pdb_id != str(entry.get("pdb_id")):
            raise RuntimeError(f"non-canonical manifest pdb_id: {pdb_id}")
        year = int(entry.get("year"))
        if year not in YEAR_RANGE:
            raise RuntimeError(f"manifest year out of window: {pdb_id} {year}")
        ligand = entry.get("chosen_ligand") or {}
        if not str(ligand.get("ccd") or ""):
            raise RuntimeError(f"missing chosen ligand CCD: {pdb_id}")
        by_pdb[pdb_id] = entry
    if len(by_pdb) != EXPECTED_N_ENTRIES:
        raise RuntimeError("manifest pdb_id uniqueness failure")
    cluster_ids: set[str] = set()
    member_owner: dict[str, str] = {}
    for cluster in clusters:
        cluster_id = str(cluster.get("cluster_id") or "")
        members = list(cluster.get("members") or [])
        if not cluster_id or cluster_id in cluster_ids:
            raise RuntimeError(f"duplicate or empty cluster_id: {cluster_id}")
        cluster_ids.add(cluster_id)
        if int(cluster.get("size", -1)) != len(members):
            raise RuntimeError(f"cluster size mismatch: {cluster_id}")
        for member in members:
            if member not in by_pdb:
                raise RuntimeError(
                    f"cluster member not in entries: {cluster_id} {member}"
                )
            if member in member_owner:
                raise RuntimeError(f"duplicate cluster member: {member}")
            member_owner[member] = cluster_id
            if str(by_pdb[member].get("preliminary_cluster_id")) != cluster_id:
                raise RuntimeError(f"cluster id mismatch for {member}")
        sizes = int(by_pdb[members[0]].get("preliminary_cluster_size", -1))
        if sizes != len(members):
            raise RuntimeError(f"entry cluster size mismatch: {cluster_id}")
    if set(member_owner) != set(by_pdb):
        raise RuntimeError("preliminary clusters do not cover all entries")
    return manifest, digest


# ---------------------------------------------------------------------------
# mmCIF cache preparation (read-only reuse + polite download)
# ---------------------------------------------------------------------------


def _verify_gzip_bytes(data: bytes) -> bool:
    try:
        decompressed = gzip.decompress(data)
    except Exception:
        return False
    return bool(decompressed)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(
        f".{path.name}.tmp.{os.getpid()}.{id(data)}"
    )
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _existing_source_candidates(pdb_id: str) -> list[tuple[Path, str]]:
    candidates: list[tuple[Path, str]] = []
    for root, label in (
        (VAULT_CANDIDATES, "sealed_r5_vault_candidates"),
        (STAGE14_MMCIF, "stage11_stage1_4_g6_diversity_mmcif"),
    ):
        for suffix in (".cif.gz", ".cif"):
            path = Path(root) / f"{pdb_id}{suffix}"
            if path.is_file():
                candidates.append((path, label))
    return candidates


def _download_mmcif_bytes(pdb_id: str) -> dict[str, Any]:
    import requests

    url = MMCIF_URL_TEMPLATE.format(pdb_id=pdb_id)
    last_error = None
    last_status = None
    t0 = time.time()
    for attempt in range(1, HTTP_MAX_RETRIES + 1):
        try:
            response = requests.get(
                url,
                timeout=HTTP_TIMEOUT_SEC,
                headers={
                    "Accept": "application/octet-stream",
                    "User-Agent": "step11-stage2-2-w2-structural-pb-audit/1.0",
                },
            )
            status = int(response.status_code)
            last_status = status
            if status == 200:
                content = response.content
                if not _verify_gzip_bytes(content):
                    raise RuntimeError("gzip_integrity_verification_failed")
                return {
                    "ok": True,
                    "bytes_content": content,
                    "http_status": status,
                    "attempts": attempt,
                    "elapsed_sec": round(time.time() - t0, 3),
                    "error": None,
                    "url": url,
                }
            last_error = f"HTTP {status}: {response.text[:200]}"
            if status not in RETRYABLE_HTTP_STATUS:
                break
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:250]}"
        if attempt >= HTTP_MAX_RETRIES:
            break
        time.sleep(
            min(30.0, 1.0 * (2 ** (attempt - 1)) + random.random() * 0.25)
        )
    return {
        "ok": False,
        "bytes_content": b"",
        "http_status": last_status,
        "attempts": HTTP_MAX_RETRIES,
        "elapsed_sec": round(time.time() - t0, 3),
        "error": last_error,
        "url": url,
    }


def _prepare_one_mmcif(task: tuple[str, str, Mapping[str, Any] | None]) -> dict[str, Any]:
    pdb_id, cache_path_str, prior = task
    cache_path = Path(cache_path_str)
    t0 = time.time()
    prior = prior if isinstance(prior, Mapping) else {}
    # 1) Resume-safe own persistent cache.
    if cache_path.is_file():
        try:
            data = cache_path.read_bytes()
            digest = sha256_bytes(data)
            prior_sha = prior.get("cif_sha256")
            if (not prior_sha) or digest == prior_sha:
                if _verify_gzip_bytes(data):
                    merged = dict(prior)
                    merged.update(
                        {
                            "ok": True,
                            "source": str(
                                prior.get("source")
                                or "stage11_stage2_2_mmcif_cache_resume"
                            ),
                            "cache_path": str(cache_path),
                            "cif_sha256": digest,
                            "bytes": len(data),
                            "gzip_verified": True,
                            "reused": True,
                            "downloaded": False,
                            "attempts": int(prior.get("attempts") or 0),
                            "http_status": prior.get("http_status"),
                            "error": None,
                            "elapsed_sec": round(time.time() - t0, 3),
                        }
                    )
                    return merged
        except Exception:
            pass
    # 2) Read-only reuse of existing frozen local mmCIF caches.
    for source_path, source_label in _existing_source_candidates(pdb_id):
        try:
            source_bytes = source_path.read_bytes()
            if source_path.suffix == ".gz":
                if not _verify_gzip_bytes(source_bytes):
                    continue
                stored_bytes = source_bytes
                source_sha = sha256_bytes(source_bytes)
            else:
                source_sha = sha256_bytes(source_bytes)
                stored_bytes = gzip.compress(source_bytes, mtime=0)
                if not _verify_gzip_bytes(stored_bytes):
                    continue
            _atomic_write_bytes(cache_path, stored_bytes)
            return {
                "ok": True,
                "source": source_label,
                "source_path": str(source_path),
                "source_sha256": source_sha,
                "cache_path": str(cache_path),
                "cif_sha256": sha256_bytes(stored_bytes),
                "bytes": len(stored_bytes),
                "gzip_verified": True,
                "reused": True,
                "downloaded": False,
                "attempts": 0,
                "http_status": None,
                "error": None,
                "elapsed_sec": round(time.time() - t0, 3),
            }
        except Exception:
            continue
    # 3) Polite download of missing entries from RCSB.
    result = _download_mmcif_bytes(pdb_id)
    if not result.get("ok"):
        return {
            "ok": False,
            "source": "rcsb_download_failed",
            "source_path": None,
            "source_sha256": None,
            "cache_path": str(cache_path),
            "cif_sha256": None,
            "bytes": 0,
            "gzip_verified": False,
            "reused": False,
            "downloaded": False,
            "attempts": int(result.get("attempts") or 0),
            "http_status": result.get("http_status"),
            "error": result.get("error"),
            "elapsed_sec": round(time.time() - t0, 3),
            "url": result.get("url"),
        }
    content = result["bytes_content"]
    _atomic_write_bytes(cache_path, content)
    return {
        "ok": True,
        "source": "rcsb_files_rcsb_org_download",
        "source_path": result.get("url"),
        "source_sha256": sha256_bytes(content),
        "cache_path": str(cache_path),
        "cif_sha256": sha256_bytes(content),
        "bytes": len(content),
        "gzip_verified": True,
        "reused": False,
        "downloaded": True,
        "attempts": int(result.get("attempts") or 0),
        "http_status": result.get("http_status"),
        "error": None,
        "elapsed_sec": round(time.time() - t0, 3),
        "url": result.get("url"),
    }


def _download_complete(record: Any, pdb_id: str) -> bool:
    if not isinstance(record, Mapping) or record.get("ok") is not True:
        return False
    path = MMCIF_DIR / f"{pdb_id}.cif.gz"
    expected = record.get("cif_sha256")
    if not path.is_file() or not isinstance(expected, str):
        return False
    try:
        return sha256_file(path) == expected
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Frozen crystallography checks + extended receptor/CCD inventory checks
# ---------------------------------------------------------------------------


def _residue_one_letter(residue: Any) -> str:
    import gemmi

    name = str(residue.name).strip().upper()
    code = AA3_TO_ONE.get(name)
    if code:
        return code
    try:
        info = gemmi.find_tabulated_residue(name)
    except Exception:
        info = None
    if info is not None:
        one = str(getattr(info, "one_letter_code", "") or "").strip().upper()
        if len(one) == 1 and one.isalpha():
            return one
    return "X"


def _extended_crystallography_checks(
    structure: Any,
    block: Any,
    ccd: str,
    ligand_heavy_atoms: int,
) -> dict[str, Any]:
    import gemmi

    model = structure[0]
    ligand_residue = None
    for chain in model:
        for residue in chain:
            if str(residue.name).strip().upper() == ccd.upper():
                ligand_residue = residue
                break
        if ligand_residue is not None:
            break
    if ligand_residue is None:
        return {
            "ligand_residue_found": False,
            "ligand_heavy_occ_all_one": False,
            "receptor_heavy_atoms": 0,
            "receptor_nonfinite_heavy_atoms": 0,
            "ccd_inventory_status": "missing",
            "ccd_inventory_heavy_atoms": 0,
            "residue_heavy_atoms": 0,
            "ccd_inventory_missing_atoms": [],
            "ccd_inventory_extra_atoms": [],
        }
    heavy = [
        atom
        for atom in ligand_residue
        if atom.element is not None and not atom.element.is_hydrogen
    ]
    ligand_heavy_occ_all_one = bool(heavy)
    for atom in heavy:
        if atom.occ is None or not math.isfinite(float(atom.occ)):
            ligand_heavy_occ_all_one = False
            break
        if abs(float(atom.occ) - 1.0) > 1e-4:
            ligand_heavy_occ_all_one = False
            break
    residue_heavy_names = [str(atom.name) for atom in heavy]
    ccd_heavy_names: list[str] = []
    try:
        for row in block.find(
            "_chem_comp_atom.", ["comp_id", "atom_id", "type_symbol"]
        ):
            comp_id_raw = gemmi.cif.as_string(row[0])
            atom_id_raw = gemmi.cif.as_string(row[1])
            symbol_raw = gemmi.cif.as_string(row[2])
            if str(comp_id_raw).strip().upper() != ccd.upper():
                continue
            symbol = str(symbol_raw).strip().upper()
            if symbol in ("H", "D"):
                continue
            ccd_heavy_names.append(str(atom_id_raw).strip())
    except Exception:
        ccd_heavy_names = []
    if not ccd_heavy_names:
        inventory_status = "missing"
    elif (
        len(residue_heavy_names) == len(set(residue_heavy_names))
        and len(ccd_heavy_names) == len(set(ccd_heavy_names))
        and set(residue_heavy_names) == set(ccd_heavy_names)
    ):
        inventory_status = "match"
    else:
        inventory_status = "mismatch"
    ligand_heavy_occ_ok = (
        len(heavy) == int(ligand_heavy_atoms) and ligand_heavy_occ_all_one
    )
    receptor_heavy_atoms = 0
    receptor_nonfinite = 0
    for chain in model:
        for residue in chain:
            try:
                is_polymer = residue.entity_type == gemmi.EntityType.Polymer
            except Exception:
                is_polymer = False
            if not is_polymer:
                continue
            for atom in residue:
                if atom.element is not None and atom.element.is_hydrogen:
                    continue
                receptor_heavy_atoms += 1
                x, y, z = (
                    float(atom.pos.x),
                    float(atom.pos.y),
                    float(atom.pos.z),
                )
                if not (
                    math.isfinite(x)
                    and math.isfinite(y)
                    and math.isfinite(z)
                ):
                    receptor_nonfinite += 1
    return {
        "ligand_residue_found": True,
        "ligand_heavy_occ_all_one": ligand_heavy_occ_all_one,
        "ligand_heavy_occ_ok_with_count": ligand_heavy_occ_ok,
        "receptor_heavy_atoms": receptor_heavy_atoms,
        "receptor_nonfinite_heavy_atoms": receptor_nonfinite,
        "ccd_inventory_status": inventory_status,
        "ccd_inventory_heavy_atoms": len(ccd_heavy_names),
        "residue_heavy_atoms": len(residue_heavy_names),
        "ccd_inventory_missing_atoms": sorted(
            set(ccd_heavy_names) - set(residue_heavy_names)
        ),
        "ccd_inventory_extra_atoms": sorted(
            set(residue_heavy_names) - set(ccd_heavy_names)
        ),
    }


def _crystallography_task(task: tuple[str, str, str]) -> dict[str, Any]:
    pdb_id, ccd, cif_path_str = task
    _worker_env()
    try:
        import gemmi

        _, s14 = _base_modules()
        result = dict(s14._structural_check_cif(pdb_id, ccd, Path(cif_path_str)))
        if result.get("status") == "pass":
            try:
                structure = gemmi.read_structure(str(cif_path_str))
                block = gemmi.cif.read(str(cif_path_str)).sole_block()
                extra = _extended_crystallography_checks(
                    structure,
                    block,
                    ccd,
                    int(result.get("heavy_atoms") or 0),
                )
                result.update(extra)
                if not extra.get("ligand_residue_found"):
                    result["status"] = "reject"
                    result["reason"] = "ligand_instance_not_one"
                elif extra.get("receptor_nonfinite_heavy_atoms", 0) > 0:
                    result["status"] = "reject"
                    result["reason"] = "nonfinite_coords"
                    result["nonfinite_scope"] = "receptor"
                elif not extra.get("ligand_heavy_occ_all_one", False):
                    result["status"] = "reject"
                    result["reason"] = "occupancy_not_one"
                elif extra.get("ccd_inventory_status") == "missing":
                    result["status"] = "reject"
                    result["reason"] = "ccd_atom_inventory_missing"
                elif extra.get("ccd_inventory_status") != "match":
                    result["status"] = "reject"
                    result["reason"] = "ccd_atom_inventory_mismatch"
                else:
                    result["status"] = "pass"
                    result["reason"] = None
            except Exception as exc:
                result["status"] = "reject"
                result["reason"] = (
                    f"extended_check_exception:{type(exc).__name__}:{str(exc)[:120]}"
                )
        return {"pdb_id": pdb_id, "crystallography": result}
    except Exception as exc:
        return {
            "pdb_id": pdb_id,
            "crystallography": {
                "pdb_id": pdb_id,
                "ccd": ccd,
                "status": "reject",
                "reason": f"worker_exception:{type(exc).__name__}:{str(exc)[:120]}",
            },
        }


# ---------------------------------------------------------------------------
# Frozen PoseBusters 0.3.1 crystal self-check
# ---------------------------------------------------------------------------


def _posebusters_task(task: tuple[Any, ...]) -> dict[str, Any]:
    (
        pdb_id,
        ccd,
        chosen_ligand,
        resolution,
        r_free,
        initial_release_date,
        mmcif_dir_str,
        tmp_dir_str,
    ) = task
    _worker_env()
    try:
        g6, _ = _base_modules()
        entry = {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "ligand": dict(chosen_ligand),
            "resolution": resolution,
            "r_free": r_free,
            "initial_release_date": initial_release_date,
        }
        result = g6.posebusters_check_one_candidate(
            entry,
            mmcif_dir_str,
            representative_chain=None,
            representative_seqid=None,
            tmp_dir=tmp_dir_str,
            run_posebusters=True,
        )
        return {"pdb_id": pdb_id, "posebusters": result}
    except Exception as exc:
        return {
            "pdb_id": pdb_id,
            "posebusters": {
                "pdb_id": pdb_id,
                "ccd": ccd,
                "status": "reject",
                "reason": f"worker_exception:{type(exc).__name__}:{str(exc)[:150]}",
            },
        }


# ---------------------------------------------------------------------------
# 3D crystal ligand-contacting polymer chains (<= 5.0 A)
# ---------------------------------------------------------------------------


def _parse_entity_poly(block: Any) -> dict[str, dict[str, Any]]:
    if block is None:
        return {}
    mapping: dict[str, dict[str, Any]] = {}
    rows = []
    try:
        rows = list(
            block.find(
                "_entity_poly.",
                ["entity_id", "pdbx_strand_id", "pdbx_seq_one_letter_code_can"],
            )
        )
    except Exception:
        try:
            rows = list(
                block.find(
                    "_entity_poly.",
                    ["entity_id", "pdbx_strand_id", "pdbx_seq_one_letter_code"],
                )
            )
        except Exception:
            rows = []
    for row in rows:
        entity_id = str(row[0]).strip()
        sequence = normalize_sequence(row[2])
        if not entity_id or not sequence:
            continue
        strands = [
            token.strip()
            for token in str(row[1]).split(",")
            if token.strip()
        ]
        mapping[entity_id] = {
            "sequence": sequence,
            "strands": strands,
        }
    return mapping


def _chain_contact_metrics(
    residues: Sequence[Any],
    ligand_xyz: np.ndarray,
    cutoff: float,
) -> dict[str, Any]:
    cutoff_sq = float(cutoff) ** 2
    residue_letters: list[str] = []
    coord_rows: list[tuple[float, float, float]] = []
    residue_indices: list[int] = []
    for index, residue in enumerate(residues):
        residue_letters.append(_residue_one_letter(residue))
        for atom in residue:
            if atom.element is None or atom.element.is_hydrogen:
                continue
            x = float(atom.pos.x)
            y = float(atom.pos.y)
            z = float(atom.pos.z)
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                raise ValueError("nonfinite_polymer_atom_coordinates")
            coord_rows.append((x, y, z))
            residue_indices.append(index)
    if not coord_rows:
        return {
            "contact_residue_count": 0,
            "contact_atom_count": 0,
            "min_heavy_atom_distance_angstrom": None,
            "binding_site_sequence": "",
            "contacting_residue_indices": [],
        }
    polymer_xyz = np.asarray(coord_rows, dtype=np.float64)
    residue_index_array = np.asarray(residue_indices, dtype=np.int64)
    pair_count = 0
    hit_residues: set[int] = set()
    min_d2 = math.inf
    chunk_size = 4096
    for start in range(0, polymer_xyz.shape[0], chunk_size):
        end = min(polymer_xyz.shape[0], start + chunk_size)
        chunk = polymer_xyz[start:end]
        diff = chunk[:, None, :] - ligand_xyz[None, :, :]
        d2 = np.einsum("ijk,ijk->ij", diff, diff)
        mask = d2 <= cutoff_sq
        if not np.any(mask):
            continue
        pair_count += int(mask.sum())
        atom_hits = np.any(mask, axis=1)
        hit_residues.update(
            int(value)
            for value in np.unique(
                residue_index_array[start:end][atom_hits]
            )
        )
        local_min = float(d2[mask].min())
        if local_min < min_d2:
            min_d2 = local_min
    if pair_count == 0:
        return {
            "contact_residue_count": 0,
            "contact_atom_count": 0,
            "min_heavy_atom_distance_angstrom": None,
            "binding_site_sequence": "",
            "contacting_residue_indices": [],
        }
    sorted_hits = sorted(hit_residues)
    site_sequence = "".join(residue_letters[i] for i in sorted_hits)
    min_distance = math.sqrt(min_d2)
    if min_distance > cutoff:
        min_distance = float(cutoff)
    if pair_count < len(sorted_hits):
        raise RuntimeError(
            "contact_atom_count_less_than_contact_residue_count:"
            f"{pair_count}<{len(sorted_hits)}"
        )
    if len(site_sequence) != len(sorted_hits):
        raise RuntimeError("binding_site_sequence_length_mismatch")
    return {
        "contact_residue_count": len(sorted_hits),
        "contact_atom_count": pair_count,
        "min_heavy_atom_distance_angstrom": min_distance,
        "binding_site_sequence": site_sequence,
        "contacting_residue_indices": sorted_hits,
    }


def extract_contacts_from_structure(
    structure: Any,
    block: Any,
    ccd: str,
    *,
    cutoff: float = CONTACT_CUTOFF_A,
    preliminary_cluster_id: str | None = None,
) -> dict[str, Any]:
    """Extract 3D crystal ligand-contacting polymer chains <= cutoff A."""
    import gemmi

    if not (isinstance(cutoff, (int, float)) and math.isfinite(float(cutoff))):
        raise ValueError("invalid contact cutoff")
    cutoff = float(cutoff)
    if cutoff <= 0.0:
        raise ValueError("contact cutoff must be positive")
    if len(structure) == 0:
        raise ValueError("empty_structure")
    model = structure[0]
    ligand_found = []
    for chain in model:
        for residue in chain:
            if str(residue.name).strip().upper() == str(ccd).strip().upper():
                ligand_found.append((chain, residue))
    if len(ligand_found) != 1:
        raise ValueError(f"ligand_instance_not_one:{len(ligand_found)}")
    ligand_chain, ligand_residue = ligand_found[0]
    ligand_heavy = [
        atom
        for atom in ligand_residue
        if atom.element is not None and not atom.element.is_hydrogen
    ]
    if not ligand_heavy:
        raise ValueError("ligand_has_no_heavy_atoms")
    ligand_rows = []
    for atom in ligand_heavy:
        x = float(atom.pos.x)
        y = float(atom.pos.y)
        z = float(atom.pos.z)
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            raise ValueError("nonfinite_ligand_atom_coordinates")
        ligand_rows.append((x, y, z))
    ligand_xyz = np.asarray(ligand_rows, dtype=np.float64)

    entity_map = _parse_entity_poly(block)
    strand_sequence: dict[str, str] = {}
    for item in entity_map.values():
        for strand in item["strands"]:
            strand_sequence[strand] = item["sequence"]

    all_polymer_chains: list[dict[str, Any]] = []
    contacting_chains: list[dict[str, Any]] = []
    for chain in model:
        polymer_residues = [
            residue
            for residue in chain
            if residue.entity_type == gemmi.EntityType.Polymer
            and residue is not ligand_residue
        ]
        if not polymer_residues:
            continue
        auth_asym_id = str(chain.name)
        label_ids = sorted(
            {
                str(residue.subchain)
                for residue in polymer_residues
                if str(residue.subchain)
            }
        )
        label_asym_id = label_ids[0] if label_ids else ""
        entity_ids = sorted(
            {
                str(residue.entity_id)
                for residue in polymer_residues
                if str(residue.entity_id)
            }
        )
        entity_id = entity_ids[0] if entity_ids else ""
        entity_info = entity_map.get(entity_id)
        if entity_info is None:
            sequence_candidate = strand_sequence.get(auth_asym_id)
            if sequence_candidate:
                entity_info = {
                    "sequence": sequence_candidate,
                    "strands": [auth_asym_id],
                }
        if entity_info is not None and entity_info.get("sequence"):
            polymer_sequence = normalize_sequence(entity_info["sequence"])
            sequence_source = "entity_poly_pdbx_seq_one_letter_code_can"
        else:
            polymer_sequence = normalize_sequence(
                "".join(
                    _residue_one_letter(residue)
                    for residue in polymer_residues
                )
            )
            sequence_source = "derived_from_3d_residues"
        if not polymer_sequence:
            raise ValueError(f"empty_polymer_sequence:{auth_asym_id}")
        seq_digest = sha256_text(polymer_sequence)
        metrics = _chain_contact_metrics(polymer_residues, ligand_xyz, cutoff)
        all_polymer_chains.append(
            {
                "auth_asym_id": auth_asym_id,
                "label_asym_id": label_asym_id,
                "label_asym_ids": label_ids,
                "entity_id": entity_id,
                "entity_ids": entity_ids,
                "seq_sha256": seq_digest,
                "sequence_length": len(polymer_sequence),
                "sequence_source": sequence_source,
                "polymer_sequence": polymer_sequence,
            }
        )
        if metrics["contact_residue_count"] > 0:
            chain_entry = {
                "auth_asym_id": auth_asym_id,
                "label_asym_id": label_asym_id,
                "entity_id": entity_id,
                "contact_residue_count": int(
                    metrics["contact_residue_count"]
                ),
                "contact_atom_count": int(metrics["contact_atom_count"]),
                "min_heavy_atom_distance_angstrom": float(
                    metrics["min_heavy_atom_distance_angstrom"]
                ),
                "seq_sha256": seq_digest,
                "polymer_sequence": polymer_sequence,
                "binding_site_sequence": metrics["binding_site_sequence"],
                "binding_site_length": len(
                    metrics["binding_site_sequence"]
                ),
                "sequence_source": sequence_source,
            }
            if preliminary_cluster_id is not None:
                chain_entry["preliminary_cluster_id"] = (
                    preliminary_cluster_id
                )
            contacting_chains.append(chain_entry)
    all_polymer_chains.sort(key=lambda row: row["auth_asym_id"])
    contacting_chains.sort(key=lambda row: row["auth_asym_id"])
    return {
        "ligand_ccd": str(ccd),
        "ligand_chain": str(ligand_chain.name),
        "ligand_label_asym_id": str(ligand_residue.subchain),
        "ligand_seqid": str(ligand_residue.seqid),
        "ligand_heavy_atom_count": len(ligand_heavy),
        "contact_cutoff_angstrom": cutoff,
        "contacting_chains": contacting_chains,
        "contacting_chain_count": len(contacting_chains),
        "all_polymer_chains": all_polymer_chains,
        "binding_site_sequence_order": "polymer_chain_residue_order",
    }


def _contacts_task(task: tuple[str, str, str, str | None]) -> dict[str, Any]:
    pdb_id, ccd, cif_path_str, preliminary_cluster_id = task
    _worker_env()
    try:
        import gemmi

        structure = gemmi.read_structure(str(cif_path_str))
        block = gemmi.cif.read(str(cif_path_str)).sole_block()
        contacts = extract_contacts_from_structure(
            structure,
            block,
            ccd,
            cutoff=CONTACT_CUTOFF_A,
            preliminary_cluster_id=preliminary_cluster_id,
        )
        return {"pdb_id": pdb_id, "contacts": contacts, "error": None}
    except Exception as exc:
        return {
            "pdb_id": pdb_id,
            "contacts": None,
            "error": f"{type(exc).__name__}: {str(exc)[:200]}",
        }


# ---------------------------------------------------------------------------
# Ligand canonicalization and detail record helpers
# ---------------------------------------------------------------------------


def _augment_chosen_ligand(chosen_ligand: Mapping[str, Any]) -> dict[str, Any]:
    payload = dict(chosen_ligand)
    smiles = str(payload.get("smiles") or "")
    canonical_smiles = smiles
    inchikey = str(payload.get("inchikey") or "")
    try:
        from rdkit import Chem

        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is not None:
            canonical_smiles = Chem.MolToSmiles(
                mol, isomericSmiles=True, canonical=True
            )
            inchikey = Chem.MolToInchiKey(mol)
    except Exception:
        pass
    payload["canonical_smiles"] = canonical_smiles
    payload["inchikey"] = inchikey
    payload["manifest_smiles"] = smiles
    payload["manifest_inchikey"] = str(chosen_ligand.get("inchikey") or "")
    return payload


def _manifest_ligand_payload(chosen_ligand: Mapping[str, Any]) -> dict[str, Any]:
    keys = (
        "ccd",
        "name",
        "smiles",
        "inchikey",
        "formula",
        "mw",
        "heavy_atoms",
        "rotors",
        "stereo_specified",
    )
    return {key: chosen_ligand.get(key) for key in keys}


def _new_entry_record(manifest_entry: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "pdb_id": str(manifest_entry["pdb_id"]),
        "year": int(manifest_entry["year"]),
        "preliminary_cluster_id": str(
            manifest_entry["preliminary_cluster_id"]
        ),
        "preliminary_cluster_size": int(
            manifest_entry["preliminary_cluster_size"]
        ),
        "initial_release_date": manifest_entry.get("initial_release_date"),
        "resolution": manifest_entry.get("resolution"),
        "r_free": manifest_entry.get("r_free"),
        "source_flags": dict(manifest_entry.get("source_flags") or {}),
        "chosen_ligand": _augment_chosen_ligand(
            dict(manifest_entry.get("chosen_ligand") or {})
        ),
        "download": None,
        "crystallography": None,
        "posebusters": None,
        "pb_pass": False,
        "contacts": None,
    }


def load_or_init_detail(
    manifest: Mapping[str, Any], manifest_sha: str
) -> dict[str, Any]:
    if DETAIL_PATH.is_file():
        existing = json.loads(DETAIL_PATH.read_text(encoding="utf-8"))
        if existing.get("manifest_sha256") == manifest_sha:
            entry_map = {
                str(row["pdb_id"]): row
                for row in existing.get("entries") or []
                if isinstance(row, Mapping) and row.get("pdb_id")
            }
            entries = []
            for manifest_entry in manifest["entries"]:
                pdb_id = str(manifest_entry["pdb_id"])
                if pdb_id in entry_map:
                    row = entry_map[pdb_id]
                    # Refresh immutable manifest-derived metadata only.
                    for key in (
                        "year",
                        "preliminary_cluster_id",
                        "preliminary_cluster_size",
                        "initial_release_date",
                        "resolution",
                        "r_free",
                        "source_flags",
                    ):
                        row[key] = manifest_entry.get(key)
                    row["chosen_ligand"] = _augment_chosen_ligand(
                        dict(manifest_entry.get("chosen_ligand") or {})
                    )
                    entries.append(row)
                else:
                    entries.append(_new_entry_record(manifest_entry))
            existing["entries"] = entries
            existing.setdefault("action_log", [])
            existing.setdefault("n_entries", EXPECTED_N_ENTRIES)
            existing.setdefault("n_preliminary_clusters", EXPECTED_N_CLUSTERS)
            existing["contact_cutoff_angstrom"] = CONTACT_CUTOFF_A
            return existing
        raise RuntimeError(
            "persistent detail manifest_sha256 mismatch: refusing to mix "
            f"{existing.get('manifest_sha256')} != {manifest_sha}"
        )
    entries = [
        _new_entry_record(manifest_entry)
        for manifest_entry in manifest["entries"]
    ]
    return {
        "schema_id": DETAIL_SCHEMA_ID,
        "generated_at_utc": utc_now(),
        "updated_at_utc": utc_now(),
        "manifest_path": str(MANIFEST_PATH),
        "manifest_sha256": manifest_sha,
        "n_entries": EXPECTED_N_ENTRIES,
        "n_preliminary_clusters": EXPECTED_N_CLUSTERS,
        "contact_cutoff_angstrom": CONTACT_CUTOFF_A,
        "entries": entries,
        "action_log": [],
    }


def save_detail(detail: Mapping[str, Any]) -> tuple[str, int]:
    detail_to_write = dict(detail)
    detail_to_write["updated_at_utc"] = utc_now()
    text = json.dumps(detail_to_write, indent=2, sort_keys=False) + "\n"
    tmp = DETAIL_PATH.with_name(f".{DETAIL_PATH.name}.tmp.{os.getpid()}")
    DETAIL_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, DETAIL_PATH)
    return sha256_file(DETAIL_PATH), len(text.encode("utf-8"))


def _record_action(
    detail: dict[str, Any], kind: str, action_detail: Mapping[str, Any]
) -> None:
    g6, _ = _base_modules()
    detail.setdefault("action_log", []).append(
        g6.make_action_record(kind, detail=dict(action_detail))
    )


def _entries_map(detail: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(entry["pdb_id"]): entry
        for entry in detail["entries"]
    }


# ---------------------------------------------------------------------------
# Phase runners with resume-safe checkpoints
# ---------------------------------------------------------------------------


def run_mmcif_download_phase(
    detail: dict[str, Any],
    *,
    http_workers: int = MAX_HTTP_WORKERS,
) -> dict[str, Any]:
    idx = _entries_map(detail)
    manifest_entries = json.loads(
        MANIFEST_PATH.read_text(encoding="utf-8")
    )["entries"]
    MMCIF_DIR.mkdir(parents=True, exist_ok=True)
    disk_free_before = _assert_disk_free_floor(PERSIST_ROOT)
    disk_free_min = disk_free_before
    tasks = []
    for manifest_entry in manifest_entries:
        pdb_id = str(manifest_entry["pdb_id"])
        entry = idx[pdb_id]
        prior = entry.get("download")
        if _download_complete(prior, pdb_id):
            continue
        tasks.append(
            (
                pdb_id,
                str(MMCIF_DIR / f"{pdb_id}.cif.gz"),
                prior if isinstance(prior, Mapping) else None,
            )
        )
    workers = max(1, min(int(http_workers), MAX_HTTP_WORKERS))
    downloaded_bytes = 0
    new_downloads = 0
    reused_count = 0
    failures = 0
    last_checkpoint = time.time()
    completed = 0
    if tasks:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=workers
        ) as executor:
            future_map = {
                executor.submit(_prepare_one_mmcif, task): task[0]
                for task in tasks
            }
            for future in concurrent.futures.as_completed(future_map):
                pdb_id = future_map[future]
                try:
                    result = future.result()
                except Exception as exc:
                    result = {
                        "ok": False,
                        "source": "worker_exception",
                        "cache_path": str(MMCIF_DIR / f"{pdb_id}.cif.gz"),
                        "cif_sha256": None,
                        "bytes": 0,
                        "gzip_verified": False,
                        "reused": False,
                        "downloaded": False,
                        "attempts": 1,
                        "http_status": None,
                        "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                    }
                entry = idx[pdb_id]
                entry["download"] = result
                if result.get("ok"):
                    if result.get("downloaded"):
                        new_downloads += 1
                        downloaded_bytes += int(result.get("bytes") or 0)
                    else:
                        reused_count += 1
                else:
                    failures += 1
                completed += 1
                if downloaded_bytes > MAX_DOWNLOAD_BYTES:
                    raise RuntimeError(
                        "download bytes exceed 15 GiB cap"
                    )
                now = time.time()
                if completed % 100 == 0 or now - last_checkpoint >= 30.0:
                    disk_free_now = _assert_disk_free_floor(PERSIST_ROOT)
                    disk_free_min = min(disk_free_min, disk_free_now)
                    save_detail(detail)
                    last_checkpoint = now
                    print(
                        f"[mmcif] {completed}/{len(tasks)} "
                        f"new={new_downloads} reused={reused_count} "
                        f"failed={failures} "
                        f"bytes={downloaded_bytes}",
                        flush=True,
                    )
    # Count existing completed entries not in tasks for summary counters.
    existing_downloaded = sum(
        1
        for entry in detail["entries"]
        if isinstance(entry.get("download"), Mapping)
        and entry["download"].get("ok") is True
        and entry["download"].get("downloaded") is True
    )
    existing_reused = sum(
        1
        for entry in detail["entries"]
        if isinstance(entry.get("download"), Mapping)
        and entry["download"].get("ok") is True
        and not entry["download"].get("downloaded")
    )
    existing_failed = sum(
        1
        for entry in detail["entries"]
        if not (
            isinstance(entry.get("download"), Mapping)
            and entry["download"].get("ok") is True
        )
    )
    disk_free_after = _assert_disk_free_floor(PERSIST_ROOT)
    disk_free_min = min(disk_free_min, disk_free_after)
    if tasks:
        _record_action(
            detail,
            "mmcif_cache_prepare_and_download",
            {
                "attempted": len(tasks),
                "new_downloads": new_downloads,
                "reused": reused_count,
                "failed": failures,
                "downloaded_bytes": downloaded_bytes,
            },
        )
    summary = {
        "max_http_workers": MAX_HTTP_WORKERS,
        "http_workers_used": workers,
        "disk_free_floor_gib": DISK_FREE_FLOOR_GIB,
        "disk_free_before_gib": round(disk_free_before, 6),
        "disk_free_after_gib": round(disk_free_after, 6),
        "disk_free_min_observed_gib": round(disk_free_min, 6),
        "disk_free_floor_ok": bool(
            disk_free_min >= DISK_FREE_FLOOR_GIB
        ),
        "max_download_bytes": MAX_DOWNLOAD_BYTES,
        "max_download_gib": round(
            MAX_DOWNLOAD_BYTES / float(1024**3), 6
        ),
        "total_downloaded_bytes": int(
            sum(
                int(entry["download"].get("bytes") or 0)
                for entry in detail["entries"]
                if isinstance(entry.get("download"), Mapping)
                and entry["download"].get("downloaded") is True
            )
        ),
        "total_attempted_new_download_bytes": downloaded_bytes,
        "reused_count": existing_reused,
        "downloaded_count": existing_downloaded,
        "failed_count": existing_failed,
        "ok_count": existing_reused + existing_downloaded,
        "gzip_integrity_verified": all(
            bool((entry.get("download") or {}).get("gzip_verified"))
            for entry in detail["entries"]
            if isinstance(entry.get("download"), Mapping)
            and entry["download"].get("ok") is True
        ),
        "atomic_tmp_writes": True,
        "retry_backoff_policy": (
            "requests.get timeout=90s; retry on HTTP 408/429/500/502/503/504 "
            "and transport/gzip errors; exponential backoff "
            "min(30s, 2^(attempt-1)+jitter); max 5 attempts"
        ),
        "write_policy": (
            "read-only reuse of sealed_r5_vault/candidates and "
            "step11_stage1_4/g6_diversity/mmcif; copies and new downloads "
            "written atomically only under step11_stage2_2/mmcif"
        ),
    }
    summary["total_downloaded_gib"] = round(
        summary["total_downloaded_bytes"] / float(1024**3), 6
    )
    summary["within_download_budget"] = bool(
        summary["total_downloaded_bytes"] <= MAX_DOWNLOAD_BYTES
    )
    if not summary["disk_free_floor_ok"]:
        raise RuntimeError("disk free floor violated")
    if not summary["within_download_budget"]:
        raise RuntimeError("download budget exceeded")
    detail["download_summary"] = summary
    save_detail(detail)
    return summary


def run_crystallography_phase(
    detail: dict[str, Any],
    *,
    cpu_workers: int = MAX_CPU_WORKERS,
    collect_only: bool = False,
) -> None:
    tasks = []
    for entry in detail["entries"]:
        if not (entry.get("download") or {}).get("ok"):
            continue
        cryst = entry.get("crystallography")
        if isinstance(cryst, Mapping) and isinstance(cryst.get("status"), str):
            continue
        if collect_only:
            continue
        tasks.append(
            (
                str(entry["pdb_id"]),
                str(entry["chosen_ligand"]["ccd"]),
                str(MMCIF_DIR / f"{entry['pdb_id']}.cif.gz"),
            )
        )
    if not tasks:
        return
    idx = _entries_map(detail)
    workers = max(1, min(int(cpu_workers), MAX_CPU_WORKERS))
    completed = 0
    last_checkpoint = time.time()
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=workers
    ) as executor:
        future_map = {
            executor.submit(_crystallography_task, task): task[0]
            for task in tasks
        }
        for future in concurrent.futures.as_completed(future_map):
            pdb_id = future_map[future]
            try:
                result = future.result()
                cryst = result["crystallography"]
            except Exception as exc:
                cryst = {
                    "pdb_id": pdb_id,
                    "ccd": idx[pdb_id]["chosen_ligand"]["ccd"],
                    "status": "reject",
                    "reason": (
                        f"pool_exception:{type(exc).__name__}:{str(exc)[:120]}"
                    ),
                }
            idx[pdb_id]["crystallography"] = cryst
            completed += 1
            now = time.time()
            if completed % 100 == 0 or now - last_checkpoint >= 30.0:
                save_detail(detail)
                last_checkpoint = now
                print(
                    f"[crystallography] {completed}/{len(tasks)}",
                    flush=True,
                )
    _record_action(
        detail,
        "crystallography_checks_1801",
        {"computed": len(tasks), "cpu_workers": workers},
    )
    save_detail(detail)


def run_posebusters_phase(
    detail: dict[str, Any],
    *,
    cpu_workers: int = MAX_CPU_WORKERS,
    collect_only: bool = False,
) -> None:
    PB_TMP_DIR.mkdir(parents=True, exist_ok=True)
    tasks = []
    idx = _entries_map(detail)
    for entry in detail["entries"]:
        if not (entry.get("download") or {}).get("ok"):
            continue
        cryst = entry.get("crystallography") or {}
        if cryst.get("status") != "pass":
            continue
        pb = entry.get("posebusters")
        if isinstance(pb, Mapping) and pb.get("status") in ("pass", "reject"):
            continue
        if collect_only:
            continue
        chosen = entry["chosen_ligand"]
        tasks.append(
            (
                str(entry["pdb_id"]),
                str(chosen["ccd"]),
                _manifest_ligand_payload(chosen),
                entry.get("resolution"),
                entry.get("r_free"),
                entry.get("initial_release_date"),
                str(MMCIF_DIR),
                str(PB_TMP_DIR),
            )
        )
    if not tasks:
        return
    workers = max(1, min(int(cpu_workers), MAX_CPU_WORKERS))
    completed = 0
    last_checkpoint = time.time()
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=workers
    ) as executor:
        future_map = {
            executor.submit(_posebusters_task, task): task[0]
            for task in tasks
        }
        for future in concurrent.futures.as_completed(future_map):
            pdb_id = future_map[future]
            try:
                result = future.result()
                pb = result["posebusters"]
            except Exception as exc:
                pb = {
                    "pdb_id": pdb_id,
                    "ccd": idx[pdb_id]["chosen_ligand"]["ccd"],
                    "status": "reject",
                    "reason": (
                        f"pool_exception:{type(exc).__name__}:{str(exc)[:120]}"
                    ),
                }
            idx[pdb_id]["posebusters"] = pb
            idx[pdb_id]["pb_pass"] = bool(pb.get("status") == "pass")
            completed += 1
            now = time.time()
            if completed % 40 == 0 or now - last_checkpoint >= 30.0:
                save_detail(detail)
                last_checkpoint = now
                print(
                    f"[posebusters] {completed}/{len(tasks)}",
                    flush=True,
                )
    _record_action(
        detail,
        "posebusters_crystal_selfcheck",
        {"computed": len(tasks), "cpu_workers": workers},
    )
    save_detail(detail)


def run_contacts_phase(
    detail: dict[str, Any],
    *,
    cpu_workers: int = MAX_CPU_WORKERS,
    collect_only: bool = False,
) -> None:
    tasks = []
    for entry in detail["entries"]:
        if entry.get("pb_pass") is not True:
            continue
        contacts = entry.get("contacts")
        if isinstance(contacts, Mapping) and "contacting_chains" in contacts:
            continue
        if collect_only:
            continue
        tasks.append(
            (
                str(entry["pdb_id"]),
                str(entry["chosen_ligand"]["ccd"]),
                str(MMCIF_DIR / f"{entry['pdb_id']}.cif.gz"),
                entry.get("preliminary_cluster_id"),
            )
        )
    if not tasks:
        return
    idx = _entries_map(detail)
    workers = max(1, min(int(cpu_workers), MAX_CPU_WORKERS))
    completed = 0
    last_checkpoint = time.time()
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=workers
    ) as executor:
        future_map = {
            executor.submit(_contacts_task, task): task[0]
            for task in tasks
        }
        for future in concurrent.futures.as_completed(future_map):
            pdb_id = future_map[future]
            result = future.result()
            if result.get("error"):
                raise RuntimeError(
                    f"contact extraction failed for {pdb_id}: "
                    f"{result['error']}"
                )
            idx[pdb_id]["contacts"] = result["contacts"]
            completed += 1
            now = time.time()
            if completed % 25 == 0 or now - last_checkpoint >= 30.0:
                save_detail(detail)
                last_checkpoint = now
                print(
                    f"[contacts] {completed}/{len(tasks)}",
                    flush=True,
                )
    _record_action(
        detail,
        "crystal_contact_extraction_5a",
        {"computed": len(tasks), "cpu_workers": workers},
    )
    save_detail(detail)


# ---------------------------------------------------------------------------
# Summary, conservation, empirical calibration and cross-checks
# ---------------------------------------------------------------------------


def entry_download_ok(entry: Mapping[str, Any]) -> bool:
    download = entry.get("download")
    return isinstance(download, Mapping) and download.get("ok") is True


def entry_crystallography_pass(entry: Mapping[str, Any]) -> bool:
    cryst = entry.get("crystallography")
    return isinstance(cryst, Mapping) and cryst.get("status") == "pass"


def entry_pb_pass(entry: Mapping[str, Any]) -> bool:
    if entry.get("pb_pass") is True:
        return True
    pb = entry.get("posebusters")
    return isinstance(pb, Mapping) and pb.get("status") == "pass"


def verify_denominator_conservation(
    download_failed: int,
    cryst_failed: int,
    pb_failed: int,
    pb_passed: int,
    *,
    n_entries: int = EXPECTED_N_ENTRIES,
) -> dict[str, Any]:
    values = {
        "download_failed": download_failed,
        "cryst_failed": cryst_failed,
        "pb_failed": pb_failed,
        "pb_passed": pb_passed,
    }
    for key, value in values.items():
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f"invalid_funnel_count:{key}:{value!r}")
    rhs = sum(values.values())
    if rhs != int(n_entries):
        raise ValueError(
            f"denominator_conservation_failed:{n_entries}!={rhs}"
        )
    return {
        "identity": (
            f"{n_entries} == download_failed + cryst_failed + "
            "pb_failed + pb_passed"
        ),
        "counts": values,
        "n_entries": int(n_entries),
        "rhs": int(rhs),
        "holds": True,
    }


def compute_funnel(
    entries: Sequence[Mapping[str, Any]],
    *,
    expected_entries: int = EXPECTED_N_ENTRIES,
) -> dict[str, Any]:
    counts = collections.Counter()
    for entry in entries:
        download_ok = entry_download_ok(entry)
        cryst_pass = entry_crystallography_pass(entry)
        pb_pass = entry_pb_pass(entry)
        pb_obj = entry.get("posebusters")
        if pb_pass and not (isinstance(pb_obj, Mapping) and pb_obj.get("status") == "pass"):
            raise RuntimeError(
                f"pb_pass flag contradicts PoseBusters record: {entry.get('pdb_id')}"
            )
        if not download_ok:
            if cryst_pass or pb_pass:
                raise RuntimeError(
                    f"download_failed entry has downstream pass: {entry.get('pdb_id')}"
                )
            counts["download_failed"] += 1
        elif not cryst_pass:
            if pb_pass:
                raise RuntimeError(
                    f"crystallography_failed entry has pb_pass: {entry.get('pdb_id')}"
                )
            counts["cryst_failed"] += 1
        elif not pb_pass:
            counts["pb_failed"] += 1
        else:
            counts["pb_passed"] += 1
    n_entries = len(entries)
    if n_entries != int(expected_entries):
        raise RuntimeError(f"entries {n_entries} != {expected_entries}")
    conservation = verify_denominator_conservation(
        counts["download_failed"],
        counts["cryst_failed"],
        counts["pb_failed"],
        counts["pb_passed"],
        n_entries=n_entries,
    )
    download_ok = sum(1 for entry in entries if entry_download_ok(entry))
    cryst_pass = sum(
        1 for entry in entries if entry_crystallography_pass(entry)
    )
    pb_pass = sum(1 for entry in entries if entry_pb_pass(entry))
    if download_ok != n_entries - counts["download_failed"]:
        raise RuntimeError("download_ok inconsistent")
    return {
        "n_entries": n_entries,
        "download_ok": int(download_ok),
        "download_failed": int(counts["download_failed"]),
        "cryst_pass": int(cryst_pass),
        "cryst_failed": int(counts["cryst_failed"]),
        "posebusters_checked": int(cryst_pass),
        "pb_pass": int(pb_pass),
        "pb_passed": int(pb_pass),
        "pb_failed": int(counts["pb_failed"]),
        "conservation": conservation,
        "conservation_ok": bool(conservation["holds"]),
    }


def compute_per_year(entries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    per_year: dict[str, dict[str, int]] = {
        str(year): {
            "n_entries": 0,
            "download_ok": 0,
            "download_failed": 0,
            "cryst_pass": 0,
            "cryst_failed": 0,
            "pb_pass": 0,
            "pb_failed": 0,
        }
        for year in YEAR_RANGE
    }
    for entry in entries:
        key = str(int(entry["year"]))
        if key not in per_year:
            raise RuntimeError(f"year out of range: {key}")
        row = per_year[key]
        row["n_entries"] += 1
        download_ok = entry_download_ok(entry)
        cryst_pass = entry_crystallography_pass(entry)
        pb_pass = entry_pb_pass(entry)
        if download_ok:
            row["download_ok"] += 1
            if cryst_pass:
                row["cryst_pass"] += 1
                if pb_pass:
                    row["pb_pass"] += 1
                else:
                    row["pb_failed"] += 1
            else:
                row["cryst_failed"] += 1
        else:
            row["download_failed"] += 1
    total = 0
    output: dict[str, Any] = {}
    for year in YEAR_RANGE:
        key = str(year)
        row = per_year[key]
        total += row["n_entries"]
        if (
            row["download_ok"] + row["download_failed"] != row["n_entries"]
            or row["cryst_pass"] + row["cryst_failed"] != row["download_ok"]
            or row["pb_pass"] + row["pb_failed"] != row["cryst_pass"]
        ):
            raise RuntimeError(f"per-year conservation failed: {key}")
        row["download_pass_rate"] = rate(
            row["download_ok"], row["n_entries"]
        )
        row["crystallography_pass_rate_over_total"] = rate(
            row["cryst_pass"], row["n_entries"]
        )
        row["crystallography_pass_rate_given_download"] = rate(
            row["cryst_pass"], row["download_ok"]
        )
        row["pb_pass_rate_over_total"] = rate(
            row["pb_pass"], row["n_entries"]
        )
        row["pb_pass_rate_given_crystallography"] = rate(
            row["pb_pass"], row["cryst_pass"]
        )
        row["overall_structural_pb_pass_rate"] = rate(
            row["pb_pass"], row["n_entries"]
        )
        row["w1_assumed_structural_pb_product"] = (
            W1_ASSUMED_STRUCTURAL_PB_PRODUCT
        )
        observed = row["overall_structural_pb_pass_rate"]
        row["delta_vs_w1_assumed_product"] = (
            round(observed - W1_ASSUMED_STRUCTURAL_PB_PRODUCT, 9)
            if observed is not None
            else None
        )
        output[key] = row
    if total != len(entries):
        raise RuntimeError("per-year entry total mismatch")
    return output


def compute_cluster_survival(
    entries: Sequence[Mapping[str, Any]],
    preliminary_clusters: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    by_pdb = {str(entry["pdb_id"]): entry for entry in entries}
    if len(by_pdb) != len(entries):
        raise RuntimeError("duplicate entry pdb_id")
    size_histogram: collections.Counter[int] = collections.Counter()
    pb_histogram: collections.Counter[int] = collections.Counter()
    clusters_summary: list[dict[str, Any]] = []
    seen_members: set[str] = set()
    total_entries = 0
    with_ge1 = 0
    with_zero = 0
    multi_entry = 0
    multi_with_ge1 = 0
    survived_via_non_first = 0
    for cluster in preliminary_clusters:
        cluster_id = str(cluster["cluster_id"])
        members = list(cluster.get("members") or [])
        if len(members) != int(cluster.get("size", -1)):
            raise RuntimeError(f"cluster size mismatch: {cluster_id}")
        for member in members:
            if member not in by_pdb or member in seen_members:
                raise RuntimeError(
                    f"cluster member missing or duplicated: {cluster_id} {member}"
                )
            seen_members.add(member)
        n_pb = sum(
            1 for member in members if entry_pb_pass(by_pdb[member])
        )
        survived = n_pb > 0
        sorted_members = sorted(members)
        first_pb = bool(
            sorted_members
            and entry_pb_pass(by_pdb[sorted_members[0]])
        )
        survived_non_first_flag = bool(survived and not first_pb)
        size = len(members)
        total_entries += size
        size_histogram[size] += 1
        pb_histogram[n_pb] += 1
        if survived:
            with_ge1 += 1
        else:
            with_zero += 1
        if size > 1:
            multi_entry += 1
            if survived:
                multi_with_ge1 += 1
        if survived_non_first_flag:
            survived_via_non_first += 1
        clusters_summary.append(
            {
                "cluster_id": cluster_id,
                "size": size,
                "n_pb_pass": n_pb,
                "survived": survived,
                "survived_via_non_first_entry": survived_non_first_flag,
            }
        )
    if seen_members != set(by_pdb):
        raise RuntimeError("preliminary clusters do not cover all entries")
    if total_entries != len(entries):
        raise RuntimeError("cluster membership total mismatch")
    clusters_with_ge1 = with_ge1
    clusters_with_0 = with_zero
    if clusters_with_ge1 + clusters_with_0 != len(preliminary_clusters):
        raise RuntimeError("cluster survival denominator mismatch")
    return {
        "n_preliminary_clusters": len(preliminary_clusters),
        "clusters_with_ge1_pb_pass": clusters_with_ge1,
        "clusters_with_0_pb_pass": clusters_with_0,
        "conservation": {
            "identity": (
                f"{len(preliminary_clusters)} == "
                "clusters_with_ge1_pb_pass + clusters_with_0_pb_pass"
            ),
            "lhs": len(preliminary_clusters),
            "rhs": clusters_with_ge1 + clusters_with_0,
            "holds": bool(
                clusters_with_ge1 + clusters_with_0
                == len(preliminary_clusters)
            ),
        },
        "conservation_ok": bool(
            clusters_with_ge1 + clusters_with_0 == len(preliminary_clusters)
        ),
        "entries_covered": total_entries,
        "multi_entry_clusters": multi_entry,
        "multi_entry_clusters_with_ge1_pb_pass": multi_with_ge1,
        "clusters_survived_via_non_first_sorted_entry": survived_via_non_first,
        "cluster_size_histogram": {
            str(key): int(size_histogram[key])
            for key in sorted(size_histogram)
        },
        "pb_pass_count_histogram": {
            str(key): int(pb_histogram[key])
            for key in sorted(pb_histogram)
        },
        "clusters": clusters_summary,
    }


def compute_pair_weighted_rho(
    entries: Sequence[Mapping[str, Any]],
    preliminary_clusters: Sequence[Mapping[str, Any]],
    *,
    n_entries: int | None = None,
) -> dict[str, Any]:
    by_pdb = {str(entry["pdb_id"]): entry for entry in entries}
    counts: list[tuple[int, int]] = []
    for cluster in preliminary_clusters:
        members = list(cluster.get("members") or [])
        if not members:
            continue
        k = sum(1 for member in members if entry_pb_pass(by_pdb[member]))
        counts.append((len(members), k))
    ordered_pairs = sum(n * (n - 1) for n, _ in counts)
    entries_total = sum(n for n, _ in counts)
    passed_total = sum(k for _, k in counts)
    if n_entries is not None and entries_total != n_entries:
        raise RuntimeError("rho entry denominator mismatch")
    result: dict[str, Any] = {
        "entries": int(entries_total),
        "passed": int(passed_total),
        "groups": len(counts),
        "groups_with_pass": int(sum(1 for _, k in counts if k > 0)),
        "multi_entry_groups": int(sum(1 for n, _ in counts if n > 1)),
        "unordered_pairs": int(ordered_pairs // 2),
        "ordered_pairs": int(ordered_pairs),
        "pair_endpoint_pass_rate": None,
        "pair_joint_pass_rate": None,
        "pair_weighted_rho": None,
        "stage2_1_historical_rho": STAGE2_1_HISTORICAL_RHO,
        "delta_vs_stage2_1_rho": None,
        "formula": (
            "pair-weighted binary correlation over all within-cluster "
            "unordered pairs: p=sum(k*(n-1))/sum(n*(n-1)), "
            "joint=sum(k*(k-1))/sum(n*(n-1)), rho=(joint-p^2)/(p*(1-p))"
        ),
        "outcome_definition": (
            "binary final structural+crystallography+PoseBusters 0.3.1 pass "
            "(dock AND redock 100% boolean pass) over all 1,801 entries"
        ),
    }
    if ordered_pairs <= 0:
        return result
    p = sum(k * (n - 1) for n, k in counts) / float(ordered_pairs)
    joint = sum(k * (k - 1) for _, k in counts) / float(ordered_pairs)
    result["pair_endpoint_pass_rate"] = p
    result["pair_joint_pass_rate"] = joint
    if 0.0 < p < 1.0:
        rho = (joint - p * p) / (p * (1.0 - p))
        result["pair_weighted_rho"] = rho
        result["delta_vs_stage2_1_rho"] = rho - STAGE2_1_HISTORICAL_RHO
    return result


def summarize_crystallography(entries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    checked = [
        entry["crystallography"]
        for entry in entries
        if entry_download_ok(entry)
        and isinstance(entry.get("crystallography"), Mapping)
    ]
    status_counts = collections.Counter(
        str(row.get("status")) for row in checked
    )
    reason_counts = collections.Counter(
        str(row.get("reason"))
        for row in checked
        if row.get("status") != "pass" and row.get("reason")
    )
    inventory_counts = collections.Counter(
        str(row.get("ccd_inventory_status"))
        for row in checked
        if row.get("ccd_inventory_status") is not None
    )
    return {
        "checked_download_ok_count": len(checked),
        "pass_count": int(status_counts.get("pass", 0)),
        "reject_count": int(len(checked) - status_counts.get("pass", 0)),
        "status_counts": {
            key: int(status_counts[key]) for key in sorted(status_counts)
        },
        "reject_reason_counts": {
            key: int(reason_counts[key]) for key in sorted(reason_counts)
        },
        "ccd_inventory_status_counts": {
            key: int(inventory_counts[key])
            for key in sorted(inventory_counts)
        },
        "checks": [
            "chosen ligand occupancy exactly 1.0 on every heavy atom",
            "no altloc on chosen ligand",
            "single ligand instance / binding site for chosen CCD",
            "finite ligand heavy-atom coordinates",
            "finite receptor polymer heavy-atom coordinates",
            "non-covalent: no covalent _struct_conn involving chosen ligand",
            "heavy atom count 10-60",
            "complete heavy-atom inventory vs _chem_comp_atom CCD definition",
        ],
        "frozen_structural_check_source": (
            "step11_stage1_4_g6_diversity_audit._structural_check_cif"
        ),
        "extended_checks_source": (
            "step11_stage2_2_structural_pb_audit."
            "_extended_crystallography_checks"
        ),
    }


def summarize_posebusters(
    entries: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    checked = []
    for entry in entries:
        if not (
            entry_download_ok(entry)
            and entry_crystallography_pass(entry)
        ):
            continue
        pb = entry.get("posebusters")
        if not isinstance(pb, Mapping):
            raise RuntimeError(
                f"missing PoseBusters record for crystallography pass: "
                f"{entry.get('pdb_id')}"
            )
        checked.append(pb)
    status_counts = collections.Counter(str(row.get("status")) for row in checked)
    reason_counts = collections.Counter(
        str(row.get("reason"))
        for row in checked
        if row.get("status") != "pass" and row.get("reason")
    )
    per_config_failures: dict[str, collections.Counter[str]] = {
        "dock": collections.Counter(),
        "redock": collections.Counter(),
    }
    combined_failures: collections.Counter[str] = collections.Counter()
    for row in checked:
        pb_payload = row.get("pb") if isinstance(row.get("pb"), Mapping) else {}
        for config in ("dock", "redock"):
            failed_checks = (pb_payload.get(config) or {}).get("failed") or []
            for failed in failed_checks:
                per_config_failures[config][str(failed)] += 1
                combined_failures[str(failed)] += 1
        if row.get("status") == "pass":
            for config in ("dock", "redock"):
                config_payload = pb_payload.get(config) or {}
                if config_payload.get("all_pass") is not True:
                    raise RuntimeError(
                        f"PoseBusters pass without 100% {config} all_pass: "
                        f"{row.get('pdb_id')}"
                    )
                if config_payload.get("failed"):
                    raise RuntimeError(
                        f"PoseBusters pass with failed checks: "
                        f"{row.get('pdb_id')}"
                    )
    pass_count = int(status_counts.get("pass", 0))
    return {
        "posebusters_version": _package_version(
            "posebusters", "posebusters"
        ),
        "configs": ["dock", "redock"],
        "require_all_boolean_checks_pass_both_configs": True,
        "crystal_protein_ligand_only": True,
        "full_report": False,
        "docking_or_inference_used": False,
        "checked_count": len(checked),
        "pass_count": pass_count,
        "reject_count": int(len(checked) - pass_count),
        "status_counts": {
            key: int(status_counts[key]) for key in sorted(status_counts)
        },
        "reject_reason_counts": {
            key: int(reason_counts[key]) for key in sorted(reason_counts)
        },
        "per_config_failed_check_counts": {
            config: {
                key: int(counter[key]) for key in sorted(counter)
            }
            for config, counter in per_config_failures.items()
        },
        "combined_failed_check_counts": {
            key: int(combined_failures[key])
            for key in sorted(combined_failures)
        },
        "frozen_posebusters_source": (
            "step11_g6_sealed_r5_pipeline.posebusters_check_one_candidate"
        ),
    }


def compute_assumptions_comparison(
    funnel: Mapping[str, Any],
) -> dict[str, Any]:
    n_entries = int(funnel["n_entries"])
    download_ok = int(funnel["download_ok"])
    cryst_pass = int(funnel["cryst_pass"])
    pb_pass = int(funnel["pb_pass"])
    observed_struct_over_total = (
        float(cryst_pass) / float(n_entries) if n_entries else None
    )
    observed_struct_given_download = (
        float(cryst_pass) / float(download_ok) if download_ok else None
    )
    observed_pb_given_struct = (
        float(pb_pass) / float(cryst_pass) if cryst_pass else None
    )
    observed_overall = (
        float(pb_pass) / float(n_entries) if n_entries else None
    )
    assumed_product = W1_ASSUMED_STRUCTURAL_PB_PRODUCT
    return {
        "w1_assumed_p_struct": W1_ASSUMED_P_STRUCT,
        "w1_assumed_p_pb_given_struct": W1_ASSUMED_P_PB_GIVEN_STRUCT,
        "w1_assumed_structural_pb_product": assumed_product,
        "w1_assumed_structural_pb_product_pct": round(
            assumed_product * 100.0, 6
        ),
        "observed_p_struct_over_total": (
            round(observed_struct_over_total, 9)
            if observed_struct_over_total is not None
            else None
        ),
        "observed_p_struct_given_download": (
            round(observed_struct_given_download, 9)
            if observed_struct_given_download is not None
            else None
        ),
        "observed_p_pb_given_struct": (
            round(observed_pb_given_struct, 9)
            if observed_pb_given_struct is not None
            else None
        ),
        "observed_structural_pb_product_over_total": (
            round(observed_overall, 9)
            if observed_overall is not None
            else None
        ),
        "observed_structural_pb_product_pct": (
            round(observed_overall * 100.0, 6)
            if observed_overall is not None
            else None
        ),
        "delta_overall_vs_w1_assumed_product": (
            round(observed_overall - assumed_product, 9)
            if observed_overall is not None
            else None
        ),
        "ratio_overall_vs_w1_assumed_product": (
            round(observed_overall / assumed_product, 9)
            if observed_overall is not None
            else None
        ),
        "delta_p_struct_vs_w1_assumed": (
            round(observed_struct_over_total - W1_ASSUMED_P_STRUCT, 9)
            if observed_struct_over_total is not None
            else None
        ),
        "delta_p_pb_given_struct_vs_w1_assumed": (
            round(
                observed_pb_given_struct - W1_ASSUMED_P_PB_GIVEN_STRUCT, 9
            )
            if observed_pb_given_struct is not None
            else None
        ),
    }


def summarize_contacts(entries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    pb_entries = [entry for entry in entries if entry_pb_pass(entry)]
    chain_hist: collections.Counter[int] = collections.Counter()
    total_chains = 0
    total_contact_residues = 0
    total_contact_atoms = 0
    zero_contact_ids: list[str] = []
    invariant_errors: list[str] = []
    min_distance_global = None
    max_contacted_residues = 0
    for entry in pb_entries:
        pdb_id = str(entry["pdb_id"])
        contacts = entry.get("contacts")
        if not isinstance(contacts, Mapping):
            invariant_errors.append(f"missing_contacts:{pdb_id}")
            continue
        chains = list(contacts.get("contacting_chains") or [])
        chain_hist[len(chains)] += 1
        if not chains:
            zero_contact_ids.append(pdb_id)
        all_poly = {
            str(chain.get("auth_asym_id")): chain
            for chain in contacts.get("all_polymer_chains") or []
        }
        for chain in contacts.get("all_polymer_chains") or []:
            seq = str(chain.get("polymer_sequence") or "")
            digest = str(chain.get("seq_sha256") or "")
            if not seq or digest != sha256_text(seq):
                invariant_errors.append(
                    f"all_polymer_chain_seq_hash:{pdb_id}:"
                    f"{chain.get('auth_asym_id')}"
                )
        for chain in chains:
            total_chains += 1
            auth = str(chain.get("auth_asym_id") or "")
            residue_count = chain.get("contact_residue_count")
            atom_count = chain.get("contact_atom_count")
            min_distance = chain.get("min_heavy_atom_distance_angstrom")
            site_seq = str(chain.get("binding_site_sequence") or "")
            seq = str(chain.get("polymer_sequence") or "")
            digest = str(chain.get("seq_sha256") or "")
            if not isinstance(residue_count, int) or residue_count <= 0:
                invariant_errors.append(
                    f"invalid_contact_residue_count:{pdb_id}:{auth}"
                )
                continue
            if not isinstance(atom_count, int) or atom_count < residue_count:
                invariant_errors.append(
                    f"contact_atom_count_lt_residue_count:{pdb_id}:{auth}"
                )
            if (
                not isinstance(min_distance, (int, float))
                or not math.isfinite(float(min_distance))
                or float(min_distance) <= 0.0
                or float(min_distance) > CONTACT_CUTOFF_A
            ):
                invariant_errors.append(
                    f"invalid_min_heavy_atom_distance:{pdb_id}:{auth}"
                )
            else:
                if min_distance_global is None or float(min_distance) < min_distance_global:
                    min_distance_global = float(min_distance)
            if len(site_seq) != residue_count:
                invariant_errors.append(
                    f"binding_site_length_mismatch:{pdb_id}:{auth}"
                )
            if not seq or digest != sha256_text(seq):
                invariant_errors.append(
                    f"seq_sha256_mismatch:{pdb_id}:{auth}"
                )
            poly_chain = all_poly.get(auth)
            if poly_chain is None:
                invariant_errors.append(
                    f"contacting_chain_missing_from_all_polymer_chains:"
                    f"{pdb_id}:{auth}"
                )
            elif str(poly_chain.get("seq_sha256")) != digest:
                invariant_errors.append(
                    f"contacting_chain_seq_sha256_mismatch:{pdb_id}:{auth}"
                )
            total_contact_residues += int(residue_count)
            total_contact_atoms += int(atom_count)
            max_contacted_residues = max(
                max_contacted_residues, int(residue_count)
            )
    return {
        "contact_cutoff_angstrom": CONTACT_CUTOFF_A,
        "pb_pass_structures": len(pb_entries),
        "pb_pass_structures_with_contact_extraction": sum(
            1
            for entry in pb_entries
            if isinstance(entry.get("contacts"), Mapping)
        ),
        "pb_pass_structures_with_contacting_chains": len(pb_entries)
        - len(zero_contact_ids),
        "pb_pass_structures_with_zero_contacting_chains": len(
            zero_contact_ids
        ),
        "zero_contacting_pdb_ids": sorted(zero_contact_ids),
        "total_contacting_chains": total_chains,
        "total_contact_residue_count": total_contact_residues,
        "total_contact_atom_count": total_contact_atoms,
        "global_min_heavy_atom_distance_angstrom": (
            min_distance_global
        ),
        "max_contact_residue_count": max_contacted_residues,
        "contacting_chain_count_histogram": {
            str(key): int(chain_hist[key])
            for key in sorted(chain_hist)
        },
        "invariants_ok": not invariant_errors,
        "invariant_errors": invariant_errors[:100],
        "binding_site_sequence_order": "polymer_chain_residue_order",
        "contact_extraction_policy": (
            "deposited crystal mmCIF heavy atoms only; Euclidean cutoff "
            "<=5.0 A; zero minimization, zero docking, zero hydrogens added"
        ),
        "w3_consumption_fields": (
            "persistent detail records contacting_chains with auth_asym_id, "
            "label_asym_id, contact_residue_count, contact_atom_count, "
            "min_heavy_atom_distance_angstrom, seq_sha256, polymer_sequence, "
            "binding_site_sequence; all_polymer_chains with auth_asym_id, "
            "label_asym_id, seq_sha256, polymer_sequence; chosen_ligand with "
            "ccd, canonical_smiles, inchikey"
        ),
    }


def _load_historical_json(path: Path) -> tuple[Any, dict[str, Any]]:
    if not path.is_file():
        return None, {
            "path": str(path),
            "sha256": None,
            "available": False,
        }
    return (
        json.loads(path.read_text(encoding="utf-8")),
        {"path": str(path), "sha256": sha256_file(path), "available": True},
    )


def compute_cross_check(
    entries: Sequence[Mapping[str, Any]],
    manifest: Mapping[str, Any],
) -> dict[str, Any]:
    by_pdb = {str(entry["pdb_id"]): entry for entry in entries}
    structural_raw, structural_meta = _load_historical_json(HIST_STRUCTURAL)
    pb_raw, pb_meta = _load_historical_json(HIST_PB)
    existing772_raw, existing772_meta = _load_historical_json(HIST_EXISTING772)
    rep39_raw, rep39_meta = _load_historical_json(HIST_REP39)
    result: dict[str, Any] = {
        "sources": {
            "historical_structural_filter_2800": structural_meta,
            "historical_pb_results": pb_meta,
            "historical_existing772": existing772_meta,
            "historical_representative39": rep39_meta,
        }
    }
    hist_struct = {}
    if isinstance(structural_raw, Mapping):
        hist_struct = {
            str(row["pdb_id"]): row
            for row in structural_raw.get("entries") or []
            if isinstance(row, Mapping) and row.get("pdb_id")
        }
    hist_pb = {}
    if isinstance(pb_raw, Mapping):
        hist_pb = {
            str(row["pdb_id"]): row
            for row in pb_raw.get("entries") or []
            if isinstance(row, Mapping) and row.get("pdb_id")
        }
    existing772_ids = set()
    if isinstance(existing772_raw, Mapping):
        existing772_ids = {
            str(row["pdb_id"])
            for row in existing772_raw.get("entries") or []
            if isinstance(row, Mapping) and row.get("pdb_id")
        }
    rep39 = {}
    if isinstance(rep39_raw, Mapping):
        rep39 = {
            str(row["pdb_id"]): row
            for row in rep39_raw.get("entries") or []
            if isinstance(row, Mapping) and row.get("pdb_id")
        }

    # 1) Historical structural-filter 2800 overlap.
    struct_overlap = sorted(set(by_pdb) & set(hist_struct))
    struct_mismatches = []
    struct_agree = 0
    for pdb_id in struct_overlap:
        ours = by_pdb[pdb_id].get("crystallography") or {}
        theirs = hist_struct[pdb_id]
        ours_status = "pass" if ours.get("status") == "pass" else "reject"
        theirs_status = "pass" if theirs.get("status") == "pass" else "reject"
        ours_reason = None if ours_status == "pass" else ours.get("reason")
        theirs_reason = None if theirs_status == "pass" else theirs.get("reason")
        if ours_status == theirs_status and (
            ours_status == "pass" or ours_reason == theirs_reason
        ):
            struct_agree += 1
        else:
            struct_mismatches.append(
                {
                    "pdb_id": pdb_id,
                    "historical_status": theirs_status,
                    "historical_reason": theirs_reason,
                    "our_status": ours_status,
                    "our_reason": ours_reason,
                }
            )
    result["historical_structural_filter_2800_overlap"] = {
        "historical_total_entries": len(hist_struct),
        "overlap_entries": len(struct_overlap),
        "agreement_count": struct_agree,
        "mismatch_count": len(struct_mismatches),
        "agreement_rate": rate(struct_agree, len(struct_overlap)),
        "all_agree": struct_agree == len(struct_overlap),
        "mismatches": struct_mismatches[:50],
    }

    # 2) Historical PB results overlap.
    pb_overlap = sorted(set(by_pdb) & set(hist_pb))
    pb_mismatches = []
    pb_agree = 0
    pb_detail_agree = 0
    for pdb_id in pb_overlap:
        ours = by_pdb[pdb_id].get("posebusters")
        theirs = hist_pb[pdb_id]
        our_status = (
            str(ours.get("status")) if isinstance(ours, Mapping) else None
        )
        their_status = str(theirs.get("status"))
        our_reason = ours.get("reason") if isinstance(ours, Mapping) else None
        their_reason = theirs.get("reason")
        if our_status == their_status and (
            our_status == "pass" or our_reason == their_reason
        ):
            pb_agree += 1
            detail_ok = True
            if our_status == "pass":
                our_pb = (ours or {}).get("pb") or {}
                their_pb = theirs.get("pb") or {}
                for config in ("dock", "redock"):
                    if bool((our_pb.get(config) or {}).get("all_pass")) != bool(
                        (their_pb.get(config) or {}).get("all_pass")
                    ):
                        detail_ok = False
                    if list((our_pb.get(config) or {}).get("failed") or []) != list(
                        (their_pb.get(config) or {}).get("failed") or []
                    ):
                        detail_ok = False
            if detail_ok:
                pb_detail_agree += 1
        else:
            pb_mismatches.append(
                {
                    "pdb_id": pdb_id,
                    "historical_status": their_status,
                    "historical_reason": their_reason,
                    "our_status": our_status,
                    "our_reason": our_reason,
                }
            )
    result["historical_pb_results_overlap"] = {
        "historical_total_entries": len(hist_pb),
        "overlap_entries": len(pb_overlap),
        "agreement_count": pb_agree,
        "detail_agreement_count": pb_detail_agree,
        "mismatch_count": len(pb_mismatches),
        "agreement_rate": rate(pb_agree, len(pb_overlap)),
        "all_agree": pb_agree == len(pb_overlap),
        "mismatches": pb_mismatches[:50],
    }

    # 3) existing772 cohort agreement.
    manifest_existing772 = sorted(
        str(entry["pdb_id"])
        for entry in manifest["entries"]
        if (entry.get("source_flags") or {}).get("is_existing772") is True
    )
    existing_struct_agree = 0
    existing_pb_agree = 0
    existing_meta_agree = 0
    existing_mismatches = []
    for pdb_id in manifest_existing772:
        ours = by_pdb[pdb_id]
        our_cryst_pass = entry_crystallography_pass(ours)
        our_pb_pass = entry_pb_pass(ours)
        hist_row = hist_struct.get(pdb_id) or {}
        hist_status = (
            "pass" if hist_row.get("status") == "pass" else "reject"
        )
        if our_cryst_pass == (hist_status == "pass"):
            existing_struct_agree += 1
        if our_pb_pass and pdb_id in existing772_ids:
            existing_pb_agree += 1
        elif pdb_id not in existing772_ids:
            existing_mismatches.append(
                {
                    "pdb_id": pdb_id,
                    "issue": "missing_from_historical_existing772",
                    "our_pb_pass": our_pb_pass,
                }
            )
        else:
            existing_mismatches.append(
                {
                    "pdb_id": pdb_id,
                    "issue": "our_pb_not_pass_but_historical_existing772",
                    "our_crystallography": ours.get("crystallography"),
                    "our_posebusters": ours.get("posebusters"),
                }
            )
        hist_pb_row = hist_pb.get(pdb_id) or {}
        if (
            our_pb_pass
            and hist_pb_row.get("status") == "pass"
            and (ours.get("posebusters") or {}).get("status") == "pass"
        ):
            our_cryst = ours.get("crystallography") or {}
            if (
                str(our_cryst.get("chain")) == str(hist_pb_row.get("chain"))
                and str(our_cryst.get("seqid"))
                == str(hist_pb_row.get("seqid"))
                and int(our_cryst.get("heavy_atoms") or -1)
                == int(hist_pb_row.get("heavy_atoms") or -2)
            ):
                existing_meta_agree += 1
    result["existing772"] = {
        "historical_cohort_size": len(existing772_ids),
        "manifest_entries_with_is_existing772_flag": len(
            manifest_existing772
        ),
        "all_manifest_existing772_in_historical_set": bool(
            set(manifest_existing772) <= existing772_ids
        ),
        "structural_agreement_count": existing_struct_agree,
        "structural_agreement_rate": rate(
            existing_struct_agree, len(manifest_existing772)
        ),
        "pb_agreement_count": existing_pb_agree,
        "pb_agreement_rate": rate(
            existing_pb_agree, len(manifest_existing772)
        ),
        "chain_seqid_heavy_atoms_agreement_count": existing_meta_agree,
        "all_agree": (
            existing_struct_agree == len(manifest_existing772)
            and existing_pb_agree == len(manifest_existing772)
            and existing_meta_agree == len(manifest_existing772)
            and set(manifest_existing772) <= existing772_ids
        ),
        "mismatches": existing_mismatches[:50],
    }

    # 4) Stage-1.4 representative39 overlap.
    rep39_overlap = sorted(set(by_pdb) & set(rep39))
    rep_struct_mismatches = []
    rep_pb_mismatches = []
    rep_struct_agree = 0
    rep_pb_checked = 0
    rep_pb_agree = 0
    for pdb_id in rep39_overlap:
        ours = by_pdb[pdb_id]
        theirs = rep39[pdb_id]
        our_struct = ours.get("crystallography") or {}
        their_struct = theirs.get("structural") or {}
        our_s_status = "pass" if our_struct.get("status") == "pass" else "reject"
        their_s_status = (
            "pass"
            if their_struct.get("status") == "pass"
            else "reject"
        )
        our_s_reason = (
            None if our_s_status == "pass" else our_struct.get("reason")
        )
        their_s_reason = (
            None if their_s_status == "pass" else their_struct.get("reason")
        )
        if our_s_status == their_s_status and (
            our_s_status == "pass" or our_s_reason == their_s_reason
        ):
            rep_struct_agree += 1
        else:
            rep_struct_mismatches.append(
                {
                    "pdb_id": pdb_id,
                    "historical_status": their_s_status,
                    "historical_reason": their_s_reason,
                    "our_status": our_s_status,
                    "our_reason": our_s_reason,
                }
            )
        their_pb = theirs.get("posebusters")
        if isinstance(their_pb, Mapping) or ours.get("posebusters") is not None:
            rep_pb_checked += 1
            our_pb = ours.get("posebusters") or {}
            if (
                isinstance(their_pb, Mapping)
                and our_pb.get("status") == their_pb.get("status")
                and (
                    our_pb.get("status") == "pass"
                    or our_pb.get("reason") == their_pb.get("reason")
                )
            ):
                rep_pb_agree += 1
            else:
                rep_pb_mismatches.append(
                    {
                        "pdb_id": pdb_id,
                        "historical_posebusters": their_pb,
                        "our_posebusters": our_pb or None,
                    }
                )
    result["representative39"] = {
        "historical_entries": len(rep39),
        "overlap_entries": len(rep39_overlap),
        "overlap_pdb_ids": rep39_overlap,
        "structural_agreement_count": rep_struct_agree,
        "structural_agreement_rate": rate(
            rep_struct_agree, len(rep39_overlap)
        ),
        "pb_checked_overlap": rep_pb_checked,
        "pb_agreement_count": rep_pb_agree,
        "pb_agreement_rate": rate(rep_pb_agree, rep_pb_checked),
        "structural_mismatches": rep_struct_mismatches[:50],
        "pb_mismatches": rep_pb_mismatches[:50],
        "all_agree": (
            rep_struct_agree == len(rep39_overlap)
            and rep_pb_agree == rep_pb_checked
        ),
    }
    all_sections = [
        result["historical_structural_filter_2800_overlap"],
        result["historical_pb_results_overlap"],
        result["existing772"],
        result["representative39"],
    ]
    result["all_overlaps_agree"] = all(
        bool(section.get("all_agree")) for section in all_sections
    )
    result["total_mismatches"] = sum(
        int(section.get("mismatch_count") or 0)
        for section in all_sections
    ) + len(existing_mismatches) + len(rep_struct_mismatches) + len(
        rep_pb_mismatches
    )
    return result


# ---------------------------------------------------------------------------
# Guard, evidence assembly, markdown
# ---------------------------------------------------------------------------


def verify_non_sealing_guard(
    vault_root: str | Path = VAULT_ROOT,
    action_records: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    g6, _ = _base_modules()
    vault = Path(vault_root)
    locked_path = vault / "locked_v1"
    if locked_path.exists():
        raise RuntimeError(f"locked_v1 exists unexpectedly: {locked_path}")
    audit = g6.audit_zero_run_counters(action_records)
    if not audit["runs_verified"]:
        raise RuntimeError(
            f"forbidden/nonzero action records: {audit['forbidden_action_records']}"
        )
    if audit["gpu_jobs"] != 0:
        raise RuntimeError("GPU action records detected")
    torch_status = _torch_import_status()
    if not torch_status["zero_torch_runtime"]:
        raise RuntimeError(
            f"torch modules loaded: {torch_status['torch_modules_loaded']}"
        )
    return {
        "guard": "non_sealing_zero_run_guard",
        "vault_root": str(vault),
        "locked_v1_path": str(locked_path),
        "locked_v1_exists": False,
        "locked_v1_absent": True,
        "vault_sealed": False,
        "vault_writes_performed": False,
        "runs": audit["runs"],
        "runs_verified": audit["runs_verified"],
        "gpu_jobs": audit["gpu_jobs"],
        "zero_torch_runtime": torch_status["zero_torch_runtime"],
        "torch_imported": torch_status["torch_imported"],
        "torch_modules_loaded": torch_status["torch_modules_loaded"],
        "audited_action_count": audit["audited_action_count"],
        "action_kind_counts": audit["action_kind_counts"],
        "forbidden_action_records": audit["forbidden_action_records"],
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
        "provenance": (
            "Counters are derived by step11_g6_sealed_r5_pipeline."
            "audit_zero_run_counters() from this audit's runtime action log; "
            "the pipeline never invokes docking, rescoring, model inference, "
            "RMSD evaluation, GPU jobs or torch on Stage 2.2 W2."
        ),
    }


def _compact_entry(entry: Mapping[str, Any]) -> dict[str, Any]:
    download = entry.get("download") or {}
    cryst = entry.get("crystallography") or {}
    pb = entry.get("posebusters")
    pb_status = "not_run" if not isinstance(pb, Mapping) else str(pb.get("status"))
    pb_reason = None if not isinstance(pb, Mapping) else pb.get("reason")
    contacts = entry.get("contacts")
    contact_count = None
    if entry_pb_pass(entry) and isinstance(contacts, Mapping):
        contact_count = int(
            len(list(contacts.get("contacting_chains") or []))
        )
    return {
        "pdb_id": str(entry["pdb_id"]),
        "year": int(entry["year"]),
        "preliminary_cluster_id": str(entry["preliminary_cluster_id"]),
        "preliminary_cluster_size": int(entry["preliminary_cluster_size"]),
        "ccd": str(entry["chosen_ligand"]["ccd"]),
        "cif_source": download.get("source"),
        "cif_sha256": download.get("cif_sha256"),
        "download_ok": entry_download_ok(entry),
        "crystallography_status": (
            str(cryst.get("status")) if cryst else None
        ),
        "crystallography_reason": cryst.get("reason") if cryst else None,
        "pb_status": pb_status,
        "pb_reason": pb_reason,
        "pb_pass": entry_pb_pass(entry),
        "heavy_atoms": (
            int(cryst.get("heavy_atoms"))
            if cryst.get("heavy_atoms") is not None
            else None
        ),
        "contacting_chain_count": contact_count,
    }


def render_markdown(evidence: Mapping[str, Any]) -> str:
    lines: list[str] = []
    lines.append(
        "# Step 11 Stage 2.2 W2 — Full 1,801-Candidate Structural, "
        "Crystallography & PoseBusters 0.3.1 Eligibility Audit"
    )
    lines.append("")
    lines.append(
        f"- **label:** `{evidence['label']}`; **status:** `{evidence['status']}`"
    )
    lines.append(
        f"- **base_commit:** `{evidence['base_commit']}`; "
        f"**branch:** `{evidence['branch']}`"
    )
    lines.append(
        f"- **frozen manifest:** `{evidence['manifest']['path']}` "
        f"(sha256 `{evidence['manifest']['sha256']}`)"
    )
    lines.append(
        f"- **persistent detail:** `{evidence['persistent_detail']['path']}` "
        f"(sha256 `{evidence['persistent_detail']['sha256']}`, "
        f"{evidence['persistent_detail']['bytes']} bytes; NOT committed)"
    )
    lines.append(
        f"- **committed evidence JSON:** {evidence['evidence_json_bytes']} bytes "
        f"(< 2 MiB), no raw sequences/coordinates"
    )
    guard = evidence["guard"]
    lines.append(
        f"- **guards:** claim_flags all false; G4=`{guard['G4_STATUS']}`, "
        f"G6=`{guard['G6_STATUS']}`, "
        f"stage2_training_authorized=`{str(guard['stage2_training_authorized']).lower()}`, "
        f"locked_v1_exists=`{str(guard['locked_v1_exists']).lower()}`, "
        f"vault_sealed=`{str(guard['vault_sealed']).lower()}`, "
        f"zero_torch=`{str(guard['zero_torch_runtime']).lower()}`, "
        f"docking/inference/RMSD runs=0"
    )
    lines.append("")
    lines.append("## 1. Exact 1,801 funnel (denominator conservation)")
    lines.append("")
    f = evidence["funnel"]
    lines.append("| Stage | Count |")
    lines.append("|---|---:|")
    lines.append(f"| Frozen entries | {f['n_entries']} |")
    lines.append(f"| mmCIF download/readiness OK | {f['download_ok']} |")
    lines.append(f"| Download failed | {f['download_failed']} |")
    lines.append(f"| Crystallography pass | {f['cryst_pass']} |")
    lines.append(f"| Crystallography failed | {f['cryst_failed']} |")
    lines.append(f"| PoseBusters 0.3.1 checked | {f['posebusters_checked']} |")
    lines.append(f"| PoseBusters 0.3.1 pass (dock+redock) | {f['pb_pass']} |")
    lines.append(f"| PoseBusters 0.3.1 failed | {f['pb_failed']} |")
    lines.append("")
    lines.append(
        f"- Conservation: `{f['conservation']['identity']}` → "
        f"`{f['n_entries']} == {f['download_failed']} + {f['cryst_failed']} "
        f"+ {f['pb_failed']} + {f['pb_passed']}` "
        f"(holds=`{str(f['conservation_ok']).lower()}`)"
    )
    lines.append(
        f"- Crystallography reject reasons: "
        f"`{json.dumps(evidence['structural_crystallography']['reject_reason_counts'], sort_keys=True)}`"
    )
    lines.append(
        f"- PoseBusters status counts: "
        f"`{json.dumps(evidence['posebusters']['status_counts'], sort_keys=True)}`; "
        f"reject reasons: "
        f"`{json.dumps(evidence['posebusters']['reject_reason_counts'], sort_keys=True)}`"
    )
    lines.append("")
    lines.append("## 2. Per-year breakdown (2015–2026)")
    lines.append("")
    lines.append(
        "| Year | Entries | Download OK | Cryst pass (rate) | PB pass (rate) | Structural+PB rate |"
    )
    lines.append("|---:|---:|---:|---:|---:|---:|")
    for year in YEAR_RANGE:
        row = evidence["per_year"][str(year)]
        def fmt(value: Any) -> str:
            return "n/a" if value is None else f"{float(value) * 100:.2f}%"
        lines.append(
            f"| {year} | {row['n_entries']} | {row['download_ok']} | "
            f"{row['cryst_pass']} ({fmt(row['crystallography_pass_rate_over_total'])}) | "
            f"{row['pb_pass']} ({fmt(row['pb_pass_rate_over_total'])}) | "
            f"{fmt(row['overall_structural_pb_pass_rate'])} |"
        )
    lines.append("")
    ac = evidence["assumptions_comparison"]
    lines.append("## 3. Empirical calibration vs W1 / Stage 2.1 assumptions")
    lines.append("")
    lines.append(
        f"- W1 assumed `p_struct={ac['w1_assumed_p_struct']}` and "
        f"`p_pb|struct={ac['w1_assumed_p_pb_given_struct']}` "
        f"(product `{ac['w1_assumed_structural_pb_product_pct']}%`)."
    )
    lines.append(
        f"- Observed structural pass rate over all 1,801: "
        f"`{ac['observed_p_struct_over_total']}` "
        f"({float(ac['observed_p_struct_over_total']) * 100:.2f}%); "
        f"PB pass rate given crystallography pass: "
        f"`{ac['observed_p_pb_given_struct']}` "
        f"({float(ac['observed_p_pb_given_struct']) * 100:.2f}%); "
        f"observed structural+PB rate: "
        f"`{ac['observed_structural_pb_product_over_total']}` "
        f"({ac['observed_structural_pb_product_pct']}%)."
    )
    lines.append(
        f"- Delta vs W1 assumed 27.57% product: "
        f"`{ac['delta_overall_vs_w1_assumed_product']}`; "
        f"ratio `{ac['ratio_overall_vs_w1_assumed_product']}`."
    )
    cs = evidence["cluster_survival"]
    rho = evidence["pair_weighted_rho"]
    lines.append(
        f"- Empirical within-cluster survival correlation "
        f"`pair_weighted_rho = {rho['pair_weighted_rho']}` "
        f"(vs Stage 2.1 historical `{rho['stage2_1_historical_rho']}`, "
        f"delta `{rho['delta_vs_stage2_1_rho']}`; "
        f"entries={rho['entries']}, passed={rho['passed']}, "
        f"unordered_pairs={rho['unordered_pairs']}, "
        f"p={rho['pair_endpoint_pass_rate']}, joint={rho['pair_joint_pass_rate']})."
    )
    lines.append("")
    lines.append("## 4. Preliminary cluster survival (479 clusters)")
    lines.append("")
    lines.append(
        f"- Clusters with ≥1 PB-passing entry: "
        f"**{cs['clusters_with_ge1_pb_pass']}**; clusters with 0: "
        f"**{cs['clusters_with_0_pb_pass']}**; conservation "
        f"`{cs['clusters_with_ge1_pb_pass']} + {cs['clusters_with_0_pb_pass']} "
        f"= {cs['n_preliminary_clusters']}` "
        f"(holds=`{str(cs['conservation_ok']).lower()}`)."
    )
    lines.append(
        f"- Multi-entry clusters: {cs['multi_entry_clusters']} "
        f"({cs['multi_entry_clusters_with_ge1_pb_pass']} surviving); "
        f"clusters surviving only via a non-first sorted entry: "
        f"{cs['clusters_survived_via_non_first_sorted_entry']}."
    )
    lines.append(
        f"- Size histogram: "
        f"`{json.dumps(cs['cluster_size_histogram'], sort_keys=True)}`"
    )
    lines.append("")
    lines.append("## 5. Cross-check against historical Stage 1.1 / 1.4 outcomes")
    lines.append("")
    cc = evidence["cross_check_historical"]
    e772 = cc["existing772"]
    r39 = cc["representative39"]
    hs = cc["historical_structural_filter_2800_overlap"]
    hp = cc["historical_pb_results_overlap"]
    lines.append(
        f"- `existing772` ({e772['manifest_entries_with_is_existing772_flag']} "
        f"overlap): structural agreement "
        f"{e772['structural_agreement_count']}/{e772['manifest_entries_with_is_existing772_flag']}, "
        f"PB agreement {e772['pb_agreement_count']}/{e772['manifest_entries_with_is_existing772_flag']}, "
        f"chain/seqid/heavy-atom agreement "
        f"{e772['chain_seqid_heavy_atoms_agreement_count']}/"
        f"{e772['manifest_entries_with_is_existing772_flag']}."
    )
    lines.append(
        f"- `representative39` ({r39['overlap_entries']} overlap): "
        f"structural agreement {r39['structural_agreement_count']}/"
        f"{r39['overlap_entries']}, PB agreement "
        f"{r39['pb_agreement_count']}/{r39['pb_checked_overlap']}."
    )
    lines.append(
        f"- Historical structural-filter 2,800 overlap "
        f"({hs['overlap_entries']}): agreement {hs['agreement_count']}/"
        f"{hs['overlap_entries']}, mismatches {hs['mismatch_count']}."
    )
    lines.append(
        f"- Historical PoseBusters 837 overlap ({hp['overlap_entries']}): "
        f"agreement {hp['agreement_count']}/{hp['overlap_entries']}, "
        f"detail agreement {hp['detail_agreement_count']}, "
        f"mismatches {hp['mismatch_count']}."
    )
    lines.append(
        f"- All overlaps agree: "
        f"`{str(cc['all_overlaps_agree']).lower()}`."
    )
    lines.append("")
    lines.append("## 6. 3D crystal ligand-contacting chains (W3 hand-off)")
    lines.append("")
    ct = evidence["contacts"]
    lines.append(
        f"- Extracted directly from deposited crystal mmCIF for all "
        f"**{ct['pb_pass_structures']}** PB-passing structures using "
        f"heavy atoms only at `<= {ct['contact_cutoff_angstrom']} Å` "
        f"(zero minimization, zero docking, zero hydrogens added)."
    )
    lines.append(
        f"- Structures with >=1 contacting chain: "
        f"{ct['pb_pass_structures_with_contacting_chains']}; "
        f"zero contacting chains: "
        f"{ct['pb_pass_structures_with_zero_contacting_chains']}; "
        f"total contacting chains: {ct['total_contacting_chains']}; "
        f"total contact residue count: {ct['total_contact_residue_count']}; "
        f"total contact atom pairs: {ct['total_contact_atom_count']}; "
        f"invariants_ok=`{str(ct['invariants_ok']).lower()}`."
    )
    lines.append(
        "- W3 hand-off data (persistent detail only): `contacting_chains` "
        "(auth/label chain, contact_residue_count, contact_atom_count, "
        "min_heavy_atom_distance_angstrom, seq_sha256, polymer_sequence, "
        "binding_site_sequence), `all_polymer_chains`, and `chosen_ligand` "
        "(ccd, canonical_smiles, inchikey)."
    )
    lines.append("")
    lines.append("## 7. Environment and resources")
    lines.append("")
    env = evidence["environment"]
    res = evidence["resources"]
    lines.append(
        f"- python `{env['python']}`, gemmi `{env['gemmi']}`, "
        f"rdkit `{env['rdkit']}`, posebusters `{env['posebusters']}`, "
        f"numpy `{env['numpy']}`, torch imported=`{str(env['torch_imported_in_process']).lower()}`."
    )
    lines.append(
        f"- wall time {res['wall_time_sec']} s; HTTP workers cap "
        f"{evidence['download']['max_http_workers']}; CPU workers cap "
        f"{evidence['download'].get('cpu_workers_cap', MAX_CPU_WORKERS)}."
    )
    lines.append("")
    lines.append("## 8. Limitations")
    lines.append("")
    for limitation in evidence["limitations"]:
        lines.append(f"- {limitation}")
    lines.append("")
    lines.append("## Reproduction")
    lines.append("")
    lines.append("```bash")
    lines.append(evidence["commands"]["run"])
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def build_evidence(
    detail: Mapping[str, Any],
    *,
    manifest: Mapping[str, Any],
    manifest_sha: str,
    download_summary: Mapping[str, Any] | None = None,
    detail_sha: str,
    detail_bytes: int,
    wall_time_sec: float,
) -> dict[str, Any]:
    entries = list(detail["entries"])
    if len(entries) != EXPECTED_N_ENTRIES:
        raise RuntimeError("detail entries count mismatch")
    funnel = compute_funnel(entries)
    per_year = compute_per_year(entries)
    clusters = list(manifest["preliminary_clusters"])
    cluster_survival = compute_cluster_survival(entries, clusters)
    rho = compute_pair_weighted_rho(
        entries, clusters, n_entries=EXPECTED_N_ENTRIES
    )
    crystallography = summarize_crystallography(entries)
    posebusters = summarize_posebusters(entries)
    assumptions = compute_assumptions_comparison(funnel)
    contacts = summarize_contacts(entries)
    cross_check = compute_cross_check(entries, manifest)
    action_log = list(detail.get("action_log") or [])
    g6, _ = _base_modules()
    action_log.append(
        g6.make_action_record(
            "assemble_evidence_from_persistent_cache",
            detail={"entries": len(entries)},
        )
    )
    guard = verify_non_sealing_guard(VAULT_ROOT, action_log)
    torch_status = _torch_import_status()
    download = dict(
        download_summary
        or detail.get("download_summary")
        or {}
    )
    if not download:
        # Reconstruct from persistent detail when assembling from checkpoint.
        download = {
            "max_http_workers": MAX_HTTP_WORKERS,
            "http_workers_used": MAX_HTTP_WORKERS,
            "disk_free_floor_gib": DISK_FREE_FLOOR_GIB,
            "disk_free_after_gib": round(_disk_free_gib(PERSIST_ROOT), 6),
            "disk_free_floor_ok": _disk_free_gib(PERSIST_ROOT)
            >= DISK_FREE_FLOOR_GIB,
            "max_download_bytes": MAX_DOWNLOAD_BYTES,
            "max_download_gib": round(
                MAX_DOWNLOAD_BYTES / float(1024**3), 6
            ),
            "total_downloaded_bytes": int(
                sum(
                    int((entry.get("download") or {}).get("bytes") or 0)
                    for entry in entries
                    if (entry.get("download") or {}).get("downloaded") is True
                )
            ),
            "reused_count": sum(
                1
                for entry in entries
                if entry_download_ok(entry)
                and not (entry.get("download") or {}).get("downloaded")
            ),
            "downloaded_count": sum(
                1
                for entry in entries
                if entry_download_ok(entry)
                and (entry.get("download") or {}).get("downloaded") is True
            ),
            "failed_count": sum(
                1 for entry in entries if not entry_download_ok(entry)
            ),
            "ok_count": sum(
                1 for entry in entries if entry_download_ok(entry)
            ),
            "gzip_integrity_verified": all(
                bool((entry.get("download") or {}).get("gzip_verified"))
                for entry in entries
                if entry_download_ok(entry)
            ),
            "atomic_tmp_writes": True,
            "retry_backoff_policy": (
                "requests.get timeout=90s; retry on HTTP 408/429/500/502/503/504 "
                "and transport/gzip errors; exponential backoff; max 5 attempts"
            ),
            "write_policy": (
                "read-only reuse of existing caches; copies and new downloads "
                "written atomically only under step11_stage2_2/mmcif"
            ),
        }
        download["total_downloaded_gib"] = round(
            download["total_downloaded_bytes"] / float(1024**3), 6
        )
        download["within_download_budget"] = bool(
            download["total_downloaded_bytes"] <= MAX_DOWNLOAD_BYTES
        )
    download["cpu_workers_cap"] = MAX_CPU_WORKERS
    # Persistent mmCIF cache summary from actual files.
    cache_files = [
        MMCIF_DIR / f"{entry['pdb_id']}.cif.gz"
        for entry in entries
        if (MMCIF_DIR / f"{entry['pdb_id']}.cif.gz").is_file()
    ]
    source_counts = collections.Counter(
        str((entry.get("download") or {}).get("source") or "unknown")
        for entry in entries
        if entry_download_ok(entry)
    )
    mmcif_cache = {
        "dir": str(MMCIF_DIR),
        "n_cached_files": len(cache_files),
        "total_bytes": int(
            sum(path.stat().st_size for path in cache_files)
        ),
        "source_counts": {
            key: int(source_counts[key]) for key in sorted(source_counts)
        },
        "reused_count": sum(
            1
            for entry in entries
            if entry_download_ok(entry)
            and (entry.get("download") or {}).get("reused") is True
        ),
        "downloaded_count": sum(
            1
            for entry in entries
            if entry_download_ok(entry)
            and (entry.get("download") or {}).get("downloaded") is True
        ),
        "failed_count": sum(
            1 for entry in entries if not entry_download_ok(entry)
        ),
        "ever_entry_sha256_recorded": all(
            isinstance((entry.get("download") or {}).get("cif_sha256"), str)
            and len(str((entry.get("download") or {}).get("cif_sha256"))) == 64
            for entry in entries
            if entry_download_ok(entry)
        ),
        "raw_mmcifs_committed": False,
    }
    download["max_http_workers"] = min(
        int(download.get("max_http_workers") or MAX_HTTP_WORKERS),
        MAX_HTTP_WORKERS,
    )
    environment = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "gemmi": _package_version("gemmi", "gemmi"),
        "rdkit": _package_version("rdkit", "rdkit"),
        "posebusters": _package_version("posebusters", "posebusters"),
        "numpy": _package_version("numpy", "numpy"),
        "requests": _package_version("requests", "requests"),
        "torch_imported_in_process": torch_status["torch_imported"],
        "torch_modules_loaded": torch_status["torch_modules_loaded"],
        "zero_torch_runtime": torch_status["zero_torch_runtime"],
    }
    evidence: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "worker": WORKER,
        "version": VERSION,
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "generated_at_utc": utc_now(),
        "label": LABEL,
        "status": (
            "FULL_1801_STRUCTURAL_CRYSTALLOGRAPHY_POSEBUSTERS_"
            "ELIGIBILITY_AUDIT_COMPLETE"
        ),
        "source_sha256": sha256_file(Path(__file__).resolve()),
        "manifest": {
            "path": str(MANIFEST_PATH),
            "sha256": manifest_sha,
            "schema_id": manifest.get("schema_id"),
            "window": manifest.get("window"),
            "reference_scope": manifest.get("reference_scope"),
            "rule": manifest.get("rule"),
            "n_entries": int(manifest["n_entries"]),
            "n_preliminary_clusters": int(
                manifest["n_preliminary_clusters"]
            ),
            "option_a_evidence_sha256": manifest.get(
                "option_a_evidence_sha256"
            ),
            "component_sha256": manifest.get("component_sha256"),
        },
        "persistent_detail": {
            "path": str(DETAIL_PATH),
            "sha256": detail_sha,
            "bytes": int(detail_bytes),
            "schema_id": detail.get("schema_id"),
            "n_entries": int(len(entries)),
            "n_preliminary_clusters": EXPECTED_N_CLUSTERS,
            "contains_raw_sequences_and_3d_contact_detail": True,
            "committed_to_git": False,
        },
        "mmcif_cache": mmcif_cache,
        "download": download,
        "funnel": funnel,
        "structural_crystallography": crystallography,
        "posebusters": posebusters,
        "per_year": per_year,
        "assumptions_comparison": assumptions,
        "cluster_survival": cluster_survival,
        "pair_weighted_rho": rho,
        "contacts": contacts,
        "cross_check_historical": cross_check,
        "entries": [_compact_entry(entry) for entry in entries],
        "guard": guard,
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
        "locked_v1_exists": False,
        "locked_v1_absent": True,
        "vault_sealed": False,
        "vault_writes_performed": False,
        "zero_torch_runtime": torch_status["zero_torch_runtime"],
        "runs": {
            "docking_runs_executed": 0,
            "model_inferences_executed": 0,
            "rmsd_evaluations_executed": 0,
        },
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
        "gpu_jobs": 0,
        "vault_docking_or_inference_used": False,
        "environment": environment,
        "commands": {
            "run": (
                "python3 -B benchmarks/docking_search_v2/"
                "step11_stage2_2_structural_pb_audit.py"
            ),
            "assemble_only": (
                "python3 -B benchmarks/docking_search_v2/"
                "step11_stage2_2_structural_pb_audit.py --assemble-only"
            ),
        },
        "resources": {
            "wall_time_sec": round(float(wall_time_sec), 3),
            "max_http_workers": MAX_HTTP_WORKERS,
            "max_cpu_workers": MAX_CPU_WORKERS,
            "disk_free_floor_gib": DISK_FREE_FLOOR_GIB,
            "download_budget_gib": round(
                MAX_DOWNLOAD_BYTES / float(1024**3), 6
            ),
        },
        "limitations": [
            "Research-discovery eligibility audit only; no docking, model "
            "training/inference, RMSD evaluation, GPU jobs, torch, sealing "
            "or locked_v1 creation was performed.",
            "Crystallography + PoseBusters 0.3.1 crystal self-check is a "
            "necessary structural/format filter, not proof of pose quality, "
            "binding affinity, novelty or biological relevance.",
            "PoseBusters 0.3.1 was run with the frozen crystal protein/"
            "ligand-only dock and redock configs requiring 100% boolean "
            "checks pass; no relaxation of any boolean test was applied.",
            "Binding-chain attribution, 3D site/full-chain/LIT-PCBA leakage "
            "and final cluster recomputation are W3 hand-off steps; the "
            "clusters_with_ge1_pb_pass count is preliminary structural/PB "
            "survival before W3 binding-chain attribution and residual "
            "leakage filtering.",
            "All 1,801 entries were evaluated through multi-entry clusters; "
            "no cluster was dropped after testing only one representative.",
            "Persistent detail JSON contains crystal polymer sequences and "
            "binding-site strings for W3 and is stored only outside git; "
            "committed evidence contains no raw sequences or coordinates.",
        ],
    }
    evidence["evidence_json_bytes"] = None
    return evidence


def write_evidence(
    evidence: Mapping[str, Any],
) -> tuple[int, str]:
    payload = dict(evidence)
    size = None
    text = ""
    for _ in range(5):
        text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
        new_size = len(text.encode("utf-8"))
        if new_size >= MAX_EVIDENCE_BYTES:
            raise RuntimeError(
                f"committed evidence JSON {new_size} bytes >= "
                f"{MAX_EVIDENCE_BYTES}"
            )
        payload["evidence_json_bytes"] = new_size
        if new_size == size:
            break
        size = new_size
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    size = len(text.encode("utf-8"))
    if size >= MAX_EVIDENCE_BYTES:
        raise RuntimeError(
            f"committed evidence JSON {size} bytes >= {MAX_EVIDENCE_BYTES}"
        )
    write_text_atomic(EVIDENCE_JSON_PATH, text)
    markdown = render_markdown(payload)
    write_text_atomic(EVIDENCE_MD_PATH, markdown)
    return size, sha256_file(EVIDENCE_JSON_PATH)


def validate_complete_detail(detail: Mapping[str, Any]) -> None:
    for entry in detail["entries"]:
        pdb_id = str(entry.get("pdb_id"))
        download = entry.get("download")
        if not isinstance(download, Mapping) or not isinstance(
            download.get("ok"), bool
        ):
            raise RuntimeError(
                f"missing or invalid download record: {pdb_id}"
            )
        download_ok = entry_download_ok(entry)
        if not download_ok:
            if entry.get("crystallography") is not None:
                raise RuntimeError(
                    f"download failed but crystallography present: {pdb_id}"
                )
            continue
        cryst = entry.get("crystallography")
        if not isinstance(cryst, Mapping):
            raise RuntimeError(f"missing crystallography record: {pdb_id}")
        if cryst.get("status") == "pass":
            pb = entry.get("posebusters")
            if not isinstance(pb, Mapping):
                raise RuntimeError(f"missing PoseBusters record: {pdb_id}")
            pb_pass = pb.get("status") == "pass"
            if bool(entry.get("pb_pass")) != pb_pass:
                raise RuntimeError(f"pb_pass flag mismatch: {pdb_id}")
            if pb_pass and not isinstance(entry.get("contacts"), Mapping):
                raise RuntimeError(f"missing contacts record: {pdb_id}")
        elif cryst.get("status") == "reject":
            if entry.get("posebusters") is not None:
                raise RuntimeError(
                    f"crystallography reject has PB record: {pdb_id}"
                )
        else:
            raise RuntimeError(f"invalid crystallography status: {pdb_id}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--assemble-only",
        action="store_true",
        help="assemble evidence from existing persistent detail without network/CPU phases",
    )
    parser.add_argument(
        "--http-workers",
        type=int,
        default=MAX_HTTP_WORKERS,
        help="HTTP worker count (hard cap 2)",
    )
    parser.add_argument(
        "--cpu-workers",
        type=int,
        default=MAX_CPU_WORKERS,
        help="CPU worker count (hard cap 4)",
    )
    args = parser.parse_args(argv)
    t0 = time.time()
    if sys.modules.get("torch") is not None:
        raise RuntimeError("zero-torch guard failed: torch already imported")
    sys.modules.setdefault("torch", None)
    http_workers = max(1, min(int(args.http_workers), MAX_HTTP_WORKERS))
    cpu_workers = max(1, min(int(args.cpu_workers), MAX_CPU_WORKERS))
    _assert_disk_free_floor(PERSIST_ROOT)
    manifest, manifest_sha = load_manifest(MANIFEST_PATH)
    detail = load_or_init_detail(manifest, manifest_sha)
    if not args.assemble_only:
        _record_action(
            detail,
            "load_frozen_manifest_1801",
            {
                "n_entries": int(manifest["n_entries"]),
                "n_preliminary_clusters": int(
                    manifest["n_preliminary_clusters"]
                ),
                "manifest_sha256": manifest_sha,
            },
        )
        save_detail(detail)
        download_summary = run_mmcif_download_phase(
            detail, http_workers=http_workers
        )
        run_crystallography_phase(
            detail, cpu_workers=cpu_workers
        )
        run_posebusters_phase(detail, cpu_workers=cpu_workers)
        run_contacts_phase(detail, cpu_workers=cpu_workers)
        validate_complete_detail(detail)
        detail_sha, detail_bytes = save_detail(detail)
    else:
        validate_complete_detail(detail)
        download_summary = None
        detail_sha = sha256_file(DETAIL_PATH)
        detail_bytes = int(DETAIL_PATH.stat().st_size)
    evidence = build_evidence(
        detail,
        manifest=manifest,
        manifest_sha=manifest_sha,
        download_summary=download_summary,
        detail_sha=detail_sha,
        detail_bytes=detail_bytes,
        wall_time_sec=time.time() - t0,
    )
    evidence_size, evidence_sha = write_evidence(evidence)
    print(
        json.dumps(
            {
                "funnel": {
                    "n_entries": evidence["funnel"]["n_entries"],
                    "download_ok": evidence["funnel"]["download_ok"],
                    "cryst_pass": evidence["funnel"]["cryst_pass"],
                    "pb_pass": evidence["funnel"]["pb_pass"],
                },
                "clusters_with_ge1_pb_pass": evidence[
                    "cluster_survival"
                ]["clusters_with_ge1_pb_pass"],
                "pair_weighted_rho": evidence["pair_weighted_rho"][
                    "pair_weighted_rho"
                ],
                "detail_sha256": detail_sha,
                "evidence_json_bytes": evidence_size,
                "evidence_json_sha256": evidence_sha,
                "wall_time_sec": evidence["resources"]["wall_time_sec"],
            },
            indent=2,
        ),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
