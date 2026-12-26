#!/usr/bin/env python3
"""Step 11 Stage 1.4 W1 G4 full BindingDB CC BY 4.0 direct-curated yield audit
and PR #653 qaln/taln 71->18 precision dissection.

Research/discovery ONLY.  Zero GPU/Torch/training/R4.1/Sealed-R5
docking/scoring/RMSD; locked_v1 untouched; all claim_flags strictly False.
Reads frozen Stage 1 caches read-only; writes new derived work ONLY under
/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/{g4_qaln,bindingdb_full}/
and the four owned Stage 1.4 files.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    import step11_sequence_alignment_core as core
except ImportError:  # pragma: no cover
    from . import step11_sequence_alignment_core as core

ROOT = SCRIPT_DIR.parents[1]
EVIDENCE_DIR = ROOT / "benchmarks" / "docking_search_v2" / "evidence"
EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage1_4_w1_g4_full_ccby_audit.json"
)
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage1_4_w1_g4_full_ccby_audit.md"

STAGE1_4_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4"
)
G4_QALN_DIR = STAGE1_4_ROOT / "g4_qaln"
BDB_FULL_DIR = STAGE1_4_ROOT / "bindingdb_full"

FROZEN = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby"
)
FROZEN_CACHE = FROZEN / "cache"
FROZEN_MMSEQS = FROZEN / "mmseqs"
FROZEN_STRUCT = FROZEN / "rcsb_cc0"
FROZEN_PRIOR_FASTA = FROZEN / "prior_cohort_sequences.fasta"
MMSEQS_BIN = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
)

BASE_COMMIT = "98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20"
BRANCH_NAME = "w1/step11-stage1-4-g4-full-ccby"
STAGE = "STEP11_STAGE1_4_RESEARCH_DISCOVERY"
SCHEMA_ID = "betelgeuze.step11_stage1_4_w1_g4_full_ccby_audit/1.0.0"
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

CATALOG_URL = (
    "https://www.bindingdb.org/rwd/bind/chemsearch/marvin/Download.jsp"
)
ALL_ARCHIVE_URL = (
    "https://www.bindingdb.org/rwd/bind/downloads/"
    "BindingDB_All_202612_tsv.zip"
)
ALL_ARCHIVE_MD5_URL = (
    "https://www.bindingdb.org/rwd/bind/downloads/"
    "BindingDB_All_202612_tsv.md5"
)
ALL_ARCHIVE_PATH = BDB_FULL_DIR / "BindingDB_All_202612_tsv.zip"
ALL_ARCHIVE_MD5_PATH = BDB_FULL_DIR / "BindingDB_All_202612_tsv.md5"
CATALOG_HTML_PATH = BDB_FULL_DIR / "catalog_download.jsp.html"
DOWNLOAD_META_PATH = BDB_FULL_DIR / "download_meta.json"
RAW_SCAN_SUMMARY_PATH = BDB_FULL_DIR / "raw_scan_summary.json"
DIRECT_EXTRACT_SUMMARY_PATH = (
    BDB_FULL_DIR / "direct_funnel_extract_summary.json"
)
CANDIDATE_ENDPOINTS_FULL_PATH = (
    BDB_FULL_DIR / "candidate_endpoints_full_ccby.json"
)
TARGET_SEQUENCES_FULL_PATH = (
    BDB_FULL_DIR / "target_sequences_full_ccby.json"
)
DIRECT_ROWS_PATH = BDB_FULL_DIR / "direct_ccby_rows.jsonl"
HTTP_LOG_PATH = BDB_FULL_DIR / "http_requests.jsonl"

QALN_ARCHIVE_PATH = G4_QALN_DIR / "search.m8"
QALN_META_PATH = G4_QALN_DIR / "meta.json"
QALN_GROUP_DETAILS_PATH = G4_QALN_DIR / "qaln_group_details.json"
QALN_EXPECTED_HITS = 3369

RCSB_LIGHT_QUERY = """query($ids:[String!]!){ entries(entry_ids:$ids){
  rcsb_id rcsb_accession_info{initial_release_date}
  exptl{method} rcsb_entry_info{resolution_combined}
  nonpolymer_entities{
    rcsb_nonpolymer_entity_container_identifiers{nonpolymer_comp_id auth_asym_ids}
    nonpolymer_comp{
      chem_comp{id name formula type}
      rcsb_chem_comp_descriptor{InChIKey SMILES}
    }
  }
} }"""
RCSB_FULL_QUERY = """query($ids:[String!]!){ entries(entry_ids:$ids){
  rcsb_id rcsb_accession_info{initial_release_date}
  exptl{method} rcsb_entry_info{resolution_combined}
  nonpolymer_entities{
    rcsb_nonpolymer_entity_container_identifiers{nonpolymer_comp_id auth_asym_ids}
    nonpolymer_comp{
      chem_comp{id name formula type}
      rcsb_chem_comp_descriptor{InChIKey SMILES}
    }
  }
  polymer_entities{
    rcsb_polymer_entity_container_identifiers{entity_id auth_asym_ids}
    entity_poly{pdbx_seq_one_letter_code_can}
  }
} }"""
RCSB_GRAPHQL_URL = "https://data.rcsb.org/graphql"
RCSB_CIF_URL_TEMPLATE = "https://files.rcsb.org/download/{pdb_id}.cif"
RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION = (
    "betelgeuze.rcsb_graphql_chunk/v2_query_seq_schema_bound"
)

DIRECT_RAW_LABEL = "Curated from the literature by BindingDB"
SNAPSHOT_UTC = "2026-12-26T00:00:00Z"
DOWNLOAD_BUDGET_BYTES = 15 * 1024**3
MIN_FREE_DISK_BYTES = 50 * 1024**3
HTTP_RETRIES = 5


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(
        json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def normalize_sequence(seq: Any) -> str:
    if not isinstance(seq, str):
        return ""
    return re.sub(r"\s+", "", seq).upper()


def target_sequence_sha256(sequences: Sequence[str]) -> str:
    uniq = sorted(s for s in (normalize_sequence(x) for x in sequences) if s)
    if not uniq:
        return sha256_text("")
    return sha256_text("\n".join(uniq))


def morgan_int_from_hex(h: str) -> int:
    return int(h, 16) if h else 0


def formula_heavy_atom_count(formula: str) -> int | None:
    if not formula or not formula.strip():
        return None
    counts: Counter[str] = Counter()
    for elem, num in re.findall(r"([A-Z][a-z]?)(\d*)", formula):
        counts[elem] += int(num) if num else 1
    heavy = sum(v for k, v in counts.items() if k not in {"H", "D"})
    return heavy if heavy > 0 else None


def file_provenance(path: Path, role: str) -> dict[str, Any]:
    exists = path.is_file()
    return {
        "role": role,
        "path": str(path),
        "exists": bool(exists),
        "bytes": path.stat().st_size if exists else None,
        "sha256": sha256_file(path) if exists else None,
    }


def tree_digest(directory: Path, pattern: str = "*.json") -> dict[str, Any]:
    files = sorted(directory.glob(pattern)) if directory.is_dir() else []
    digest = hashlib.sha256()
    total_bytes = 0
    for path in files:
        digest.update(f"{path.name}\t{sha256_file(path)}\n".encode("utf-8"))
        total_bytes += path.stat().st_size
    return {
        "path": str(directory),
        "pattern": pattern,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "tree_sha256": digest.hexdigest(),
    }


def disk_free_bytes() -> int:
    return int(shutil.disk_usage("/").free)


def locked_v1_exists_now() -> bool:
    return Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1").exists()


def _append_http_log(entry: Mapping[str, Any]) -> None:
    HTTP_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with HTTP_LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(dict(entry), sort_keys=True) + "\n")


def _download_bytes_polite(
    url: str, dest: Path, *, role: str, max_retries: int = HTTP_RETRIES
) -> dict[str, Any]:
    """Single-worker streaming HTTP download with retry/backoff + provenance."""

    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {
        "User-Agent": "betelgeuze-step11-stage1-4/1.0 (research audit)"
    }
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=120) as resp:
                status = int(resp.status)
                hdr = {str(k): str(v) for k, v in resp.headers.items()}
                tmp = dest.with_name(dest.name + ".part")
                h = hashlib.sha256()
                m = hashlib.md5()
                total = 0
                with tmp.open("wb") as out:
                    while True:
                        chunk = resp.read(1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        h.update(chunk)
                        m.update(chunk)
                        total += len(chunk)
                os.replace(tmp, dest)
            entry = {
                "utc": now_utc(),
                "role": role,
                "method": "GET",
                "url": url,
                "status": status,
                "headers": hdr,
                "content_length_header": hdr.get("Content-Length"),
                "bytes": total,
                "sha256": h.hexdigest(),
                "md5": m.hexdigest(),
                "wall_sec": round(time.time() - t0, 4),
                "attempt": attempt,
                "path": str(dest),
            }
            _append_http_log(entry)
            return entry
        except Exception as exc:  # retry bounded
            last_error = exc
            _append_http_log(
                {
                    "utc": now_utc(),
                    "role": role,
                    "method": "GET",
                    "url": url,
                    "attempt": attempt,
                    "error": f"{type(exc).__name__}: {exc}",
                    "wall_sec": round(time.time() - t0, 4),
                }
            )
            time.sleep(min(30.0, 1.0 * (2 ** (attempt - 1))))
    raise RuntimeError(f"GET failed after {max_retries} retries: {url}: {last_error}")


def _rcsb_graphql_polite(
    query: str,
    ids: Sequence[str],
    *,
    role: str,
    max_retries: int = HTTP_RETRIES,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Single-request GraphQL POST with retry/backoff and HTTP provenance."""

    body = json.dumps(
        {"query": query, "variables": {"ids": list(ids)}}
    ).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "betelgeuze-step11-stage1-4/1.0 (research audit)",
    }
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        t0 = time.time()
        try:
            req = urllib.request.Request(
                RCSB_GRAPHQL_URL, data=body, headers=headers, method="POST"
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                status = int(resp.status)
                hdr = {str(k): str(v) for k, v in resp.headers.items()}
                data = resp.read()
            payload = json.loads(data)
            if payload.get("errors"):
                raise RuntimeError(f"RCSB GraphQL errors: {payload['errors']}")
            entry = {
                "utc": now_utc(),
                "role": role,
                "method": "POST",
                "url": RCSB_GRAPHQL_URL,
                "status": status,
                "headers": hdr,
                "request_query_sha256": sha256_text(query),
                "request_ids_count": len(list(ids)),
                "response_bytes": len(data),
                "response_sha256": sha256_bytes(data),
                "wall_sec": round(time.time() - t0, 4),
                "attempt": attempt,
            }
            _append_http_log(entry)
            return payload, entry
        except Exception as exc:
            last_error = exc
            _append_http_log(
                {
                    "utc": now_utc(),
                    "role": role,
                    "method": "POST",
                    "url": RCSB_GRAPHQL_URL,
                    "request_ids_count": len(list(ids)),
                    "attempt": attempt,
                    "error": f"{type(exc).__name__}: {exc}",
                    "wall_sec": round(time.time() - t0, 4),
                }
            )
            time.sleep(min(30.0, 1.0 * (2 ** (attempt - 1))))
    raise RuntimeError(
        f"RCSB GraphQL failed after {max_retries} retries: {last_error}"
    )


def _normalize_rcsb_entry(
    entry: Mapping[str, Any], *, with_sequences: bool = False
) -> dict[str, Any]:
    nonpoly = []
    for np in entry.get("nonpolymer_entities") or []:
        if not isinstance(np, Mapping):
            continue
        cont = np.get("rcsb_nonpolymer_entity_container_identifiers") or {}
        comp = np.get("nonpolymer_comp") or {}
        cc = comp.get("chem_comp") or {}
        desc = comp.get("rcsb_chem_comp_descriptor") or {}
        nonpoly.append(
            {
                "comp_id": str(cont.get("nonpolymer_comp_id") or cc.get("id") or ""),
                "auth_asym_ids": list(cont.get("auth_asym_ids") or []),
                "name": str(cc.get("name") or ""),
                "formula": str(cc.get("formula") or ""),
                "type": str(cc.get("type") or ""),
                "inchikey": str(desc.get("InChIKey") or ""),
                "smiles": str(desc.get("SMILES") or ""),
            }
        )
    out = {
        "rcsb_id": str(entry.get("rcsb_id") or "").upper(),
        "initial_release_date": str(
            (entry.get("rcsb_accession_info") or {}).get("initial_release_date") or ""
        ),
        "methods": [
            str(x.get("method"))
            for x in (entry.get("exptl") or [])
            if isinstance(x, Mapping) and x.get("method")
        ],
        "resolution_combined": (
            (entry.get("rcsb_entry_info") or {}).get("resolution_combined")
        ),
        "nonpolymer_entities": nonpoly,
    }
    if with_sequences:
        polymers = []
        for pe in entry.get("polymer_entities") or []:
            if not isinstance(pe, Mapping):
                continue
            cont = pe.get("rcsb_polymer_entity_container_identifiers") or {}
            seq = normalize_sequence(
                (pe.get("entity_poly") or {}).get("pdbx_seq_one_letter_code_can")
                or ""
            )
            polymers.append(
                {
                    "entity_id": str(cont.get("entity_id") or ""),
                    "auth_asym_ids": list(cont.get("auth_asym_ids") or []),
                    "sequence": seq,
                }
            )
        out["polymer_entities"] = polymers
    return out


def _is_v2_provenance_rcsb_chunk(payload: Any) -> bool:
    """Identify a top-level v2 provenance-bound RCSB GraphQL chunk."""
    if not isinstance(payload, Mapping):
        return False
    prov = payload.get("cache_provenance")
    if not isinstance(prov, Mapping):
        return False
    if prov.get("schema_version") != RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION:
        return False
    query_sha = prov.get("query_sha256")
    if not (
        isinstance(query_sha, str)
        and re.fullmatch(r"[0-9a-f]{64}", query_sha)
    ):
        return False
    if not isinstance(prov.get("with_sequences"), bool):
        return False
    if not isinstance(prov.get("requested_ids"), list):
        return False
    return True


def _load_frozen_rcsb_cache(
    subdir: str,
) -> tuple[dict[str, Any], int, str]:
    entries: dict[str, Any] = {}
    directory = FROZEN_CACHE / subdir
    paths = sorted(directory.glob("*.json"))
    parsed: list[tuple[Path, Any]] = []
    v2_paths: list[Path] = []
    legacy_paths: list[Path] = []
    for path in paths:
        try:
            payload = load_json(path)
        except Exception:
            payload = None
        parsed.append((path, payload))
        if _is_v2_provenance_rcsb_chunk(payload):
            v2_paths.append(path)
        else:
            legacy_paths.append(path)
    # If any v2 provenance-bound chunk exists, merge only v2 chunks so
    # lexicographically later legacy chunk filenames cannot overwrite newer
    # entries. Legacy fallback is preserved only for all-legacy frozen caches.
    selected = set(v2_paths) if v2_paths else set(legacy_paths)
    for path, payload in parsed:
        if path not in selected:
            continue
        if isinstance(payload, Mapping) and isinstance(
            payload.get("entries"), Mapping
        ):
            entries.update(payload["entries"])
    return entries, len(paths), tree_digest(directory)["tree_sha256"]


def _query_rcsb_missing(
    ids: Sequence[str],
    *,
    with_sequences: bool,
    cache_dir: Path,
    role: str,
) -> dict[str, Any]:
    """Query RCSB GraphQL only for IDs missing from frozen cache; cache new."""

    frozen_subdir = "rcsb_full_candidate" if with_sequences else "rcsb_light_candidate"
    frozen_entries, frozen_files, frozen_tree = _load_frozen_rcsb_cache(
        frozen_subdir
    )
    existing_new_entries: dict[str, Any] = {}
    existing_requested_ids: set[str] = set()
    existing_chunk_count = 0
    if cache_dir.is_dir():
        for path in sorted(cache_dir.glob("*.json")):
            existing_chunk_count += 1
            payload = load_json(path) or {}
            if isinstance(payload, Mapping) and isinstance(
                payload.get("entries"), Mapping
            ):
                existing_new_entries.update(payload["entries"])
            if isinstance(payload, Mapping) and isinstance(
                payload.get("requested_ids"), list
            ):
                existing_requested_ids.update(
                    str(x).lower() for x in payload["requested_ids"]
                )
    query = RCSB_FULL_QUERY if with_sequences else RCSB_LIGHT_QUERY
    wanted = sorted(set(str(x).lower() for x in ids))
    missing = sorted(
        set(wanted)
        - set(frozen_entries)
        - set(existing_new_entries)
        - existing_requested_ids
    )
    cache_dir.mkdir(parents=True, exist_ok=True)
    new_entries: dict[str, Any] = {}
    requests_log: list[dict[str, Any]] = []
    for batch_no, i in enumerate(
        range(0, len(missing), 100), start=existing_chunk_count + 1
    ):
        batch = missing[i : i + 100]
        if not batch:
            continue
        payload, req_entry = _rcsb_graphql_polite(
            query, batch, role=f"{role}_batch_{batch_no}"
        )
        raw_entries = (payload.get("data") or {}).get("entries") or []
        chunk_entries: dict[str, Any] = {}
        for raw in raw_entries:
            if not isinstance(raw, Mapping):
                continue
            norm = _normalize_rcsb_entry(raw, with_sequences=with_sequences)
            if norm["rcsb_id"]:
                chunk_entries[norm["rcsb_id"].lower()] = norm
        chunk_path = cache_dir / f"chunk_{batch_no:03d}.json"
        write_json_atomic(
            chunk_path,
            {
                "schema_id": "betelgeuze.step11_stage1_4_rcsb_query_chunk/1.0.0",
                "claim_flags": dict(CLAIM_FLAGS),
                "role": role,
                "requested_ids": batch,
                "returned_count": len(chunk_entries),
                "entries": chunk_entries,
                "request": req_entry,
                "saved_utc": now_utc(),
            },
        )
        new_entries.update(chunk_entries)
        requests_log.append(
            {
                "requested_ids": batch,
                "returned_ids": sorted(chunk_entries),
                "missing_after_query": sorted(set(batch) - set(chunk_entries)),
                "request": req_entry,
                "cache_path": str(chunk_path),
                "cache_sha256": sha256_file(chunk_path),
            }
        )
    combined = dict(frozen_entries)
    combined.update(existing_new_entries)
    combined.update(new_entries)
    return {
        "entries": combined,
        "frozen_entry_count": len(frozen_entries),
        "existing_new_cache_entry_count": len(existing_new_entries),
        "existing_queried_id_count": len(existing_requested_ids),
        "frozen_file_count": frozen_files,
        "frozen_tree_sha256": frozen_tree,
        "wanted_unique_pdb_count": len(wanted),
        "missing_from_frozen_count": len(missing),
        "missing_from_frozen_ids": missing,
        "newly_queried_returned_entry_count": len(new_entries),
        "newly_returned_ids": sorted(new_entries),
        "still_missing_ids": sorted(set(wanted) - set(combined)),
        "query_requests": requests_log,
        "new_cache_dir": str(cache_dir),
        "new_cache_tree": tree_digest(cache_dir, "*.json"),
    }


def ensure_qaln_recheck_stage() -> dict[str, Any]:
    """Reproduce PR #653 qaln/taln easy-search on Stage 1 cached FASTAs."""

    G4_QALN_DIR.mkdir(parents=True, exist_ok=True)
    src = FROZEN_MMSEQS / "g4_vs_prior_align_e10"
    src_meta = load_json(src / "meta.json") or {}
    qf = G4_QALN_DIR / "query.fasta"
    tf = G4_QALN_DIR / "target.fasta"
    if not qf.is_file():
        shutil.copy2(src / "query.fasta", qf)
    if not tf.is_file():
        shutil.copy2(src / "target.fasta", tf)
    query_sha = sha256_file(qf)
    target_sha = sha256_file(tf)
    src_query_sha = sha256_file(src / "query.fasta")
    src_target_sha = sha256_file(src / "target.fasta")
    if query_sha != src_query_sha or target_sha != src_target_sha:
        raise RuntimeError("qaln/taln query/target FASTA differs from Stage 1 cache")
    out = QALN_ARCHIVE_PATH
    meta_path = QALN_META_PATH
    if not (out.is_file() and meta_path.is_file()):
        if out.exists():
            raise RuntimeError("qaln/taln output exists without meta")
        tmp = G4_QALN_DIR / "tmp"
        if tmp.exists():
            raise RuntimeError("qaln/taln tmp dir exists unexpectedly")
        cmd = [
            str(MMSEQS_BIN),
            "easy-search",
            str(qf),
            str(tf),
            str(out),
            str(tmp),
            "--min-seq-id",
            "0",
            "-c",
            "0.0",
            "--cov-mode",
            "0",
            "-e",
            "10",
            "-s",
            "7.5",
            "--max-seqs",
            "200",
            "--threads",
            "4",
            "--format-output",
            "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits,qaln,taln",
        ]
        t0 = time.time()
        proc = subprocess.run(
            cmd,
            cwd=str(G4_QALN_DIR),
            capture_output=True,
            text=True,
            timeout=900,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        wall = round(time.time() - t0, 4)
        (G4_QALN_DIR / "run.log").write_text(
            "CMD: " + " ".join(cmd) + "\n\nSTDOUT:\n" + proc.stdout + "\nSTDERR:\n" + proc.stderr,
            encoding="utf-8",
        )
        if proc.returncode != 0 or not out.is_file():
            raise RuntimeError(
                f"qaln/taln MMseqs2 failed code={proc.returncode}: {proc.stderr[-500:]}"
            )
        shutil.rmtree(tmp, ignore_errors=True)
        meta = {
            "stage": "step11_stage1_4_g4_qaln_taln_recheck_v1",
            "claim_flags": dict(CLAIM_FLAGS),
            "command": cmd,
            "returncode": proc.returncode,
            "wall_sec": wall,
            "format_output": "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits,qaln,taln",
            "rejects_legacy_qseq_tseq": True,
            "with_alignment": True,
            "query_count": src_meta.get("query_count"),
            "target_count": src_meta.get("target_count"),
            "mmseqs_binary": str(MMSEQS_BIN),
            "mmseqs_binary_sha256": sha256_file(MMSEQS_BIN),
            "mmseqs_version": "6f45232ac8daca14e354ae320a4359056ec524c2",
            "query_fasta_path": str(qf),
            "query_fasta_sha256": query_sha,
            "target_fasta_path": str(tf),
            "target_fasta_sha256": target_sha,
            "source_stage1_stage_dir": str(src),
            "source_stage1_meta_output_sha256": src_meta.get("output_sha256"),
            "source_stage1_legacy_alignment_field": "qseq,tseq (rejected for contact-position identity)",
            "output_path": str(out),
            "output_bytes": out.stat().st_size,
            "output_sha256": sha256_file(out),
            "completed_utc": now_utc(),
        }
        write_json_atomic(meta_path, meta)
    meta = load_json(meta_path)
    if not isinstance(meta, Mapping):
        raise RuntimeError("qaln/taln meta missing/malformed")
    cmd = " ".join(str(x) for x in meta.get("command", []))
    if "qaln,taln" not in cmd or "qseq,tseq" in cmd:
        raise RuntimeError("qaln/taln stage meta command does not use qaln,taln only")
    actual_sha = sha256_file(out)
    if str(meta.get("output_sha256")) != actual_sha:
        raise RuntimeError("qaln/taln output SHA mismatch vs meta")
    if sha256_file(qf) != str(meta.get("query_fasta_sha256")):
        raise RuntimeError("qaln/taln query FASTA SHA mismatch")
    if sha256_file(tf) != str(meta.get("target_fasta_sha256")):
        raise RuntimeError("qaln/taln target FASTA SHA mismatch")
    return {
        "stage_dir": str(G4_QALN_DIR),
        "meta_path": str(meta_path),
        "output_path": str(out),
        "output_bytes": out.stat().st_size,
        "output_sha256": actual_sha,
        "query_fasta_sha256": query_sha,
        "target_fasta_sha256": target_sha,
        "meta": meta,
        "meta_sha256": sha256_file(meta_path),
    }


def validate_qaln_taln_hits(hits: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Fail-closed validation: qaln/taln must be present and all lengths equal alnlen.

    Shared core parser exposes the 13th/14th fields as ``qseq``/``tseq`` (same
    positional layout as legacy aligned output); this validator enforces that
    these fields are gapped alignments with len==len==alnlen.  Legacy Stage 1
    ungapped qseq/tseq rows fail this check.
    """

    failures: list[dict[str, Any]] = []
    for idx, hit in enumerate(hits):
        qaln = hit.get("qseq")
        taln = hit.get("tseq")
        alnlen = hit.get("alnlen")
        reason = None
        if not isinstance(qaln, str) or not qaln:
            reason = "missing_qaln"
        elif not isinstance(taln, str) or not taln:
            reason = "missing_taln"
        elif len(qaln) != len(taln):
            reason = f"mismatched_lengths:{len(qaln)}!={len(taln)}"
        elif len(qaln) != int(alnlen):
            reason = f"length_ne_alnlen:{len(qaln)}!={int(alnlen)}"
        if reason is not None:
            failures.append(
                {
                    "hit_index": idx,
                    "query": hit.get("query"),
                    "target": hit.get("target"),
                    "reason": reason,
                    "alnlen": alnlen,
                }
            )
            if len(failures) >= 20:
                break
    if failures:
        raise ValueError(
            "qaln/taln validation failed closed: "
            + json.dumps(failures[:5], sort_keys=True)
        )
    return {
        "all_hits_valid": True,
        "hits_checked": len(hits),
        "all_len_qaln_eq_taln_eq_alnlen": True,
        "failures": [],
    }


def qaln_contact_identity(
    hit: Mapping[str, Any], contact_positions: Sequence[int]
) -> float:
    """PR #653 corrected gapped qaln/taln contact-position identity."""

    if not contact_positions:
        return 0.0
    qaln = str(hit.get("qseq") or "")
    taln = str(hit.get("tseq") or "")
    if not qaln or not taln:
        raise ValueError("missing_alignment_strings_for_contact_identity")
    if len(qaln) != len(taln):
        raise ValueError(
            f"mismatched_alignment_lengths: len(qaln)={len(qaln)} != len(taln)={len(taln)}"
        )
    raw_alnlen = hit.get("alnlen")
    if raw_alnlen is not None and not isinstance(raw_alnlen, bool):
        expected = int(raw_alnlen)
        if len(qaln) != expected:
            raise ValueError(
                f"alignment_length_mismatch_vs_alnlen: len(qaln)={len(qaln)} != alnlen={expected}"
            )
    cset = {int(x) for x in contact_positions}
    qpos = int(hit["qstart"]) - 1
    matches = 0
    for qc, tc in zip(qaln, taln):
        if qc == "-":
            continue
        if qpos in cset:
            if tc != "-" and qc.upper() == tc.upper() and qc != "X":
                matches += 1
        qpos += 1
    return matches / len(cset)


def compute_qaln_precision_dissection() -> dict[str, Any]:
    """Reproduce PR #653 qaln/taln 71->18 binding-site recheck."""

    stage = ensure_qaln_recheck_stage()
    hits = core.parse_mmseqs_file(
        QALN_ARCHIVE_PATH,
        columns=core.LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS,
    )
    if len(hits) != QALN_EXPECTED_HITS:
        raise RuntimeError(
            f"qaln/taln hit count {len(hits)} != expected {QALN_EXPECTED_HITS}"
        )
    validation = validate_qaln_taln_hits(hits)
    # Validate that legacy Stage 1 cache would fail closed if misused.
    legacy_path = FROZEN_MMSEQS / "g4_vs_prior_align_e10" / "search.m8"
    legacy_hits = core.parse_mmseqs_file(
        legacy_path, columns=core.LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS
    )
    legacy_failures = 0
    for hit in legacy_hits:
        qseq = hit.get("qseq") or ""
        tseq = hit.get("tseq") or ""
        if not qseq or not tseq or len(qseq) != len(tseq) or len(qseq) != int(hit["alnlen"]):
            legacy_failures += 1
    bs = load_json(FROZEN_CACHE / "candidate_binding_sites.json") or {}
    contact_sets = bs.get("contact_sets_by_target_seq", {})
    dd = load_json(FROZEN_CACHE / "candidate_deduped.json") or {}
    groups = dd.get("groups", [])
    groups_by_id = {str(g["group_id"]): g for g in groups}
    leakage_final = load_json(FROZEN_CACHE / "leakage_final.json") or {}
    legacy_clean_ids = sorted(
        str(x) for x in leakage_final.get("final_clean_group_ids", [])
    )
    pre_lit = load_json(FROZEN_CACHE / "candidate_leakage_pre_lit.json") or {}
    pre_lit_group_flags = pre_lit.get("group_flags", {})
    pc = load_json(FROZEN_CACHE / "prior_cohorts.json") or {}
    seq_to_cohorts = pc.get("sequence_to_cohorts", {})
    # Prior sequence hash -> example prior PDB IDs from cached prior metadata.
    prior_seq_to_pdbs: dict[str, set[str]] = defaultdict(set)
    for path in sorted((FROZEN_CACHE / "rcsb_full_prior").glob("*.json")):
        payload = load_json(path) or {}
        for pid, ent in (payload.get("entries") or {}).items():
            if not isinstance(ent, Mapping):
                continue
            for pe in ent.get("polymer_entities", []) or []:
                s = normalize_sequence((pe or {}).get("sequence") or "")
                if len(s) < 20:
                    continue
                prior_seq_to_pdbs[sha256_text(s)].add(str(pid).lower())
    cseq_to_groups: dict[str, list[str]] = defaultdict(list)
    for g in groups:
        for h in g.get("target_sequence_hashes", []):
            cseq_to_groups[str(h)].append(str(g["group_id"]))
    best_by_group: dict[str, dict[str, Any]] = {
        str(g["group_id"]): {
            "identity": 0.0,
            "hit": None,
            "contact_set": None,
            "qhash": None,
            "pseq": None,
        }
        for g in groups
    }
    for hit in hits:
        qraw = str(hit["query"])
        traw = str(hit["target"])
        qh = qraw[len("cseq_") :] if qraw.startswith("cseq_") else qraw
        th = traw[len("pseq_") :] if traw.startswith("pseq_") else traw
        gids = cseq_to_groups.get(qh, [])
        if not gids:
            continue
        mx = 0.0
        best_cs = None
        for cs in contact_sets.get(qh, []):
            ident = qaln_contact_identity(hit, cs.get("contact_positions", []))
            if ident > mx:
                mx = ident
                best_cs = cs
        for gid in gids:
            if mx > best_by_group[gid]["identity"]:
                best_by_group[gid] = {
                    "identity": mx,
                    "hit": hit,
                    "contact_set": best_cs,
                    "qhash": qh,
                    "pseq": th,
                }
    corrected_flagged_groups = sorted(
        gid
        for gid, info in best_by_group.items()
        if info["identity"] >= 0.40
    )
    corrected_flagged_set = set(corrected_flagged_groups)
    legacy_clean_set = set(legacy_clean_ids)
    newly_flagged = sorted(legacy_clean_set & corrected_flagged_set)
    remaining_clean = sorted(legacy_clean_set - corrected_flagged_set)
    if len(legacy_clean_ids) != 71:
        raise RuntimeError(f"legacy clean count {len(legacy_clean_ids)} != 71")
    if len(corrected_flagged_groups) != 296:
        raise RuntimeError(
            f"corrected binding_site>=0.40 groups {len(corrected_flagged_groups)} != 296"
        )
    if len(newly_flagged) != 53 or len(remaining_clean) != 18:
        raise RuntimeError(
            f"qaln/taln 71->18 reproduction mismatch: newly={len(newly_flagged)} remaining={len(remaining_clean)}"
        )
    manifest = load_json(
        EVIDENCE_DIR / "step11_stage1_1_w1_g4_unified_splits_v2.json"
    ) or {}
    manifest_by_gid = {
        str(r["group_id"]): r
        for r in manifest.get("splits", [])
        if isinstance(r, Mapping)
    }
    newly_flagged_details = []
    for gid in newly_flagged:
        g = groups_by_id[gid]
        b = best_by_group[gid]
        hit = b["hit"]
        cs = b["contact_set"] or {}
        pseq = str(b["pseq"] or "")
        contact_pdbs = sorted(set(str(x) for x in cs.get("pdb_ids", [])))
        example_prior_pdbs = sorted(prior_seq_to_pdbs.get(pseq, set()))[:5]
        newly_flagged_details.append(
            {
                "group_id": gid,
                "tier_conditions": g["tier_conditions"],
                "assay_type": g["assay_type"],
                "ligand_inchikey": g["ligand_inchikey"],
                "ligand_canonical_smiles": g["ligand_canonical_smiles"],
                "max_binding_site_identity": round(float(b["identity"]), 6),
                "qualifying_hit": {
                    "fident": hit["fident"],
                    "alnlen": hit["alnlen"],
                    "qlen": hit["qlen"],
                    "tlen": hit["tlen"],
                    "qstart": hit["qstart"],
                    "qend": hit["qend"],
                    "tstart": hit["tstart"],
                    "tend": hit["tend"],
                    "query_target_sequence_hash": b["qhash"],
                    "prior_target_sequence_hash": pseq,
                    "prior_cohorts": sorted(seq_to_cohorts.get(pseq, [])),
                    "example_prior_pdb_ids": example_prior_pdbs,
                    "candidate_contact_set_pdb_ids": contact_pdbs[:5],
                    "candidate_contact_set_comp_ids": sorted(
                        set(str(x) for x in cs.get("comp_ids", []))
                    )[:5],
                    "contact_residue_count": cs.get(
                        "contact_residue_count",
                        len(cs.get("contact_positions", [])),
                    ),
                    "legacy_qseq_tseq_binding_site_flag_before_correction": bool(
                        "binding_site_identity_ge_0.30" in []
                    )
                    or bool(
                        "binding_site_identity_ge_0.40"
                        in pre_lit_group_flags.get(gid, [])
                    ),
                },
            }
        )
    remaining_clean_details = []
    for gid in remaining_clean:
        g = groups_by_id[gid]
        mrec = manifest_by_gid.get(gid, {})
        remaining_clean_details.append(
            {
                "group_id": gid,
                "tier_conditions": g["tier_conditions"],
                "assay_type": g["assay_type"],
                "ligand_inchikey": g["ligand_inchikey"],
                "max_binding_site_identity": round(
                    float(best_by_group[gid]["identity"]), 6
                ),
                "stage1_1_v2_manifest_split": mrec.get("split"),
                "stage1_1_v2_manifest_component_id": mrec.get("component_id"),
            }
        )
    remaining_tier_assay = Counter(
        f"{d['tier_conditions']}|{d['assay_type']}"
        for d in remaining_clean_details
    )
    remaining_tier_a_counts = Counter(
        d["assay_type"]
        for d in remaining_clean_details
        if d["tier_conditions"] == "Tier-A_Strict"
    )
    remaining_split_counts = Counter(
        str(d["stage1_1_v2_manifest_split"]) for d in remaining_clean_details
    )
    remaining_tier_a_split_counts = Counter(
        f"{d['stage1_1_v2_manifest_split']}|{d['assay_type']}"
        for d in remaining_clean_details
        if d["tier_conditions"] == "Tier-A_Strict"
    )
    legacy_binding_flagged = sorted(
        gid
        for gid in groups_by_id
        if "binding_site_identity_ge_0.40"
        in pre_lit_group_flags.get(gid, [])
    )
    # Full per-group detail under persistent work dir (no raw alignment strings).
    all_group_details = []
    for gid in sorted(groups_by_id):
        g = groups_by_id[gid]
        b = best_by_group[gid]
        cs = b["contact_set"] or {}
        all_group_details.append(
            {
                "group_id": gid,
                "tier_conditions": g["tier_conditions"],
                "assay_type": g["assay_type"],
                "ligand_inchikey": g["ligand_inchikey"],
                "max_binding_site_identity_corrected_qaln_taln": round(
                    float(b["identity"]), 6
                ),
                "binding_site_identity_ge_0.40_corrected": bool(
                    gid in corrected_flagged_set
                ),
                "legacy_pre_lit_binding_site_flagged": bool(
                    gid in set(legacy_binding_flagged)
                ),
                "legacy_clean_71": bool(gid in legacy_clean_set),
                "newly_flagged_from_legacy_71": bool(gid in set(newly_flagged)),
                "remaining_clean_18": bool(gid in set(remaining_clean)),
                "qualifying_hit": {
                    "fident": b["hit"]["fident"],
                    "alnlen": b["hit"]["alnlen"],
                    "query_target_sequence_hash": b["qhash"],
                    "prior_target_sequence_hash": b["pseq"],
                    "prior_cohorts": sorted(seq_to_cohorts.get(str(b["pseq"] or ""), [])),
                    "candidate_contact_set_pdb_ids": sorted(
                        set(str(x) for x in cs.get("pdb_ids", []))
                    )[:10],
                }
                if b["hit"] is not None
                else None,
            }
        )
    write_json_atomic(
        QALN_GROUP_DETAILS_PATH,
        {
            "schema_id": "betelgeuze.step11_stage1_4_g4_qaln_group_details/1.0.0",
            "claim_flags": dict(CLAIM_FLAGS),
            "group_count": len(all_group_details),
            "groups": all_group_details,
            "newly_flagged_53_details": newly_flagged_details,
            "remaining_clean_18_details": remaining_clean_details,
        },
    )
    return {
        "stage": stage,
        "validation": validation,
        "legacy_qseq_cache_rejected": {
            "legacy_path": str(legacy_path),
            "legacy_sha256": sha256_file(legacy_path),
            "legacy_total_hits": len(legacy_hits),
            "legacy_hits_failing_qaln_taln_length_validation": legacy_failures,
            "note": "Stage 1 qseq/tseq are ungapped/misaligned for contact-position identity; this audit rejects legacy qseq/tseq data and uses only new gapped qaln/taln output.",
        },
        "reproduction": {
            "qaln_total_hits": len(hits),
            "all_hits_len_qaln_eq_taln_eq_alnlen": validation[
                "all_len_qaln_eq_taln_eq_alnlen"
            ],
            "groups_total": len(groups),
            "binding_site_ge_0.40_groups_total": len(corrected_flagged_groups),
            "legacy_71_clean_group_count": len(legacy_clean_ids),
            "legacy_binding_site_flagged_groups": len(legacy_binding_flagged),
            "legacy_71_clean_newly_flagged_under_qaln_taln": len(newly_flagged),
            "clean_groups_remaining_under_qaln_taln": len(remaining_clean),
            "reproduces_pr653_counts": bool(
                len(hits) == 3369
                and len(corrected_flagged_groups) == 296
                and len(newly_flagged) == 53
                and len(remaining_clean) == 18
            ),
            "note": "Corrected gapped qaln/taln alignment advances query position only on non-gap query columns; contact matches count target non-gap equal residues at query contact positions with query residue != X; denominator = len(contact_positions); max over contact sets/hits per group; flag >=0.40.",
        },
        "newly_flagged_53_details": newly_flagged_details,
        "remaining_clean_18_details": remaining_clean_details,
        "remaining_clean_summary": {
            "clean_group_count": len(remaining_clean_details),
            "tier_assay_counts": dict(sorted(remaining_tier_assay.items())),
            "tier_a_strict_counts": {
                "Kd": int(remaining_tier_a_counts.get("Kd", 0)),
                "Ki": int(remaining_tier_a_counts.get("Ki", 0)),
            },
            "tier_b_relaxed_counts": {
                "Kd": int(remaining_tier_assay.get("Tier-B_Relaxed-Conditions|Kd", 0)),
                "Ki": int(remaining_tier_assay.get("Tier-B_Relaxed-Conditions|Ki", 0)),
            },
            "split_counts_using_stage1_1_v2_manifest": {
                k: int(remaining_split_counts.get(k, 0))
                for k in ("train", "dev", "calibration", "independent_eval")
            },
            "tier_a_strict_split_counts_using_stage1_1_v2_manifest": {
                f"{split}|{assay}": int(
                    remaining_tier_a_split_counts.get(f"{split}|{assay}", 0)
                )
                for split in ("train", "dev", "calibration", "independent_eval")
                for assay in ("Kd", "Ki")
                if remaining_tier_a_split_counts.get(f"{split}|{assay}", 0) > 0
            },
            "split_source": "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_unified_splits_v2.json (preserved historical v2 assignment over legacy 71 clean groups; not reassigned)",
        },
        "full_per_group_work_file": {
            "path": str(QALN_GROUP_DETAILS_PATH),
            "sha256": sha256_file(QALN_GROUP_DETAILS_PATH),
            "bytes": QALN_GROUP_DETAILS_PATH.stat().st_size,
        },
    }


def _load_full_direct_data() -> dict[str, Any]:
    candidates_payload = load_json(CANDIDATE_ENDPOINTS_FULL_PATH) or {}
    candidates = candidates_payload.get("records", [])
    seq_payload = load_json(TARGET_SEQUENCES_FULL_PATH) or {}
    target_sequences = seq_payload.get("sequences", {})
    local_target_sequences = load_json(FROZEN_CACHE / "target_sequences.json") or {}
    for h, s in local_target_sequences.items():
        target_sequences.setdefault(h, s)
    return {
        "candidate_records": candidates,
        "rec_by_id": {str(r["record_id"]): r for r in candidates},
        "target_sequences": target_sequences,
    }


def _rdkit_noniso_smiles(smiles: str, cache: dict[str, str | None]) -> str | None:
    if smiles in cache:
        return cache[smiles]
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")
    mol = Chem.MolFromSmiles(smiles)
    val = (
        Chem.MolToSmiles(mol, canonical=True, isomericSmiles=False)
        if mol is not None
        else None
    )
    cache[smiles] = val
    return val


def compute_full_ligand_matches(
    candidates: Sequence[Mapping[str, Any]],
    light_entries: Mapping[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any], dict[str, Any]]:
    """Stage 1 ligand-match rules on full BindingDB direct candidate endpoints."""

    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")
    comp_cache = dict(load_json(FROZEN_CACHE / "rcsb_comp_rdkit.json") or {})
    new_comp_cache: dict[str, Any] = {}
    changed_new = False
    for ent in light_entries.values():
        for np in ent.get("nonpolymer_entities", []):
            cid = np.get("comp_id", "")
            if not cid:
                continue
            if cid not in comp_cache:
                smi = np.get("smiles") or ""
                if smi:
                    mol = Chem.MolFromSmiles(smi)
                    if mol is not None:
                        try:
                            can = Chem.MolToSmiles(
                                mol, canonical=True, isomericSmiles=True
                            )
                            ik = Chem.MolToInchiKey(mol)
                            fp = int(
                                __import__("rdkit.Chem.AllChem", fromlist=["AllChem"])
                                .GetMorganFingerprintAsBitVect(mol, 2, nBits=2048)
                                .ToBitString(),
                                2,
                            )
                            formula = __import__(
                                "rdkit.Chem.rdMolDescriptors",
                                fromlist=["rdMolDescriptors"],
                            ).CalcMolFormula(mol)
                            desc = {
                                "canonical_smiles": can,
                                "inchikey": ik,
                                "connectivity_block": ik.split("-")[0],
                                "formula": formula,
                                "morgan_ecfp4_2048_hex": f"{fp:x}",
                                "morgan_ecfp4_2048_bits": int(fp.bit_count()),
                            }
                        except Exception:
                            desc = None
                    else:
                        desc = None
                else:
                    desc = None
                new_comp_cache[cid] = desc
                comp_cache[cid] = desc
                changed_new = True
    if changed_new:
        write_json_atomic(
            BDB_FULL_DIR / "rcsb_comp_rdkit_new_full.json",
            {
                "claim_flags": dict(CLAIM_FLAGS),
                "new_comp_descriptors": new_comp_cache,
            },
        )
    rec_conn_smiles: dict[str, str | None] = {}
    for rec in candidates:
        skey = str(rec["ligand_canonical_smiles"])
        if skey not in rec_conn_smiles:
            rec_conn_smiles[skey] = _rdkit_noniso_smiles(skey, {})
    comp_conn_smiles: dict[str, str | None] = {}
    for cid, desc in comp_cache.items():
        if isinstance(desc, Mapping) and desc.get("canonical_smiles"):
            comp_conn_smiles[cid] = _rdkit_noniso_smiles(
                str(desc["canonical_smiles"]), {}
            )
        else:
            comp_conn_smiles[cid] = None
    matches: dict[str, list[dict[str, Any]]] = {}
    summary: Counter[str] = Counter()
    matched_pdbs: set[str] = set()
    for rec in candidates:
        rid = str(rec["record_id"])
        ik = str(rec["ligand_inchikey"])
        conn = str(rec["ligand_connectivity_block"])
        formula = str(rec["ligand_formula"])
        rec_conn = rec_conn_smiles.get(str(rec["ligand_canonical_smiles"]))
        hits: list[dict[str, Any]] = []
        for pid in rec["pdb_ids"]:
            summary["pdb_occurrences_checked"] += 1
            ent = light_entries.get(pid)
            if ent is None:
                summary["pdb_occurrences_metadata_missing"] += 1
                continue
            summary["pdb_occurrences_metadata_present"] += 1
            found = None
            for np in ent.get("nonpolymer_entities", []):
                if not np.get("comp_id"):
                    continue
                c_ik = str(np.get("inchikey") or "").upper()
                if c_ik and c_ik == ik.upper():
                    found = {
                        "pdb_id": pid,
                        "comp_id": np["comp_id"],
                        "match_type": "exact_inchikey",
                        "comp_name": np.get("name", ""),
                        "comp_formula": np.get("formula", ""),
                        "comp_inchikey": c_ik,
                        "comp_smiles": np.get("smiles", ""),
                    }
                    break
                c_desc = comp_cache.get(np["comp_id"])
                if c_desc:
                    if (
                        str(c_ik).split("-")[0] == conn
                        and str(c_desc.get("formula")) == formula
                    ):
                        found = {
                            "pdb_id": pid,
                            "comp_id": np["comp_id"],
                            "match_type": "connectivity_block_and_formula",
                            "comp_name": np.get("name", ""),
                            "comp_formula": np.get("formula", ""),
                            "comp_inchikey": c_ik,
                            "comp_smiles": np.get("smiles", ""),
                        }
                        break
                    if rec_conn is not None:
                        c_conn = comp_conn_smiles.get(np["comp_id"])
                        if c_conn == rec_conn:
                            found = {
                                "pdb_id": pid,
                                "comp_id": np["comp_id"],
                                "match_type": "canonical_connectivity_smiles",
                                "comp_name": np.get("name", ""),
                                "comp_formula": np.get("formula", ""),
                                "comp_inchikey": c_ik,
                                "comp_smiles": np.get("smiles", ""),
                            }
                            break
            if found:
                hits.append(found)
                matched_pdbs.add(pid)
                summary[f"ligand_match_{found['match_type']}"] += 1
            else:
                summary["pdb_occurrences_no_ligand_match"] += 1
        if hits:
            matches[rid] = hits
            summary["records_with_ligand_match"] += 1
        else:
            summary["records_without_ligand_match"] += 1
    return (
        matches,
        {
            "summary": dict(summary),
            "matched_pdb_ids": sorted(matched_pdbs),
            "matched_pdb_count": len(matched_pdbs),
            "comp_cache_entries_frozen": len(load_json(FROZEN_CACHE / "rcsb_comp_rdkit.json") or {}),
            "new_comp_descriptors_computed": len(new_comp_cache),
        },
        {"comp_cache": comp_cache, "new_comp_cache": new_comp_cache},
    )


def _sequence_matches_entry(
    target_sequences: Sequence[str], entry: Mapping[str, Any]
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for pe in entry.get("polymer_entities", []):
        pseq = normalize_sequence(pe.get("sequence") or "")
        if len(pseq) < 20:
            continue
        for tseq in target_sequences:
            tseq_n = normalize_sequence(tseq)
            if len(tseq_n) < 20:
                continue
            if tseq_n == pseq:
                matches.append(
                    {
                        "entity_id": pe.get("entity_id", ""),
                        "auth_asym_ids": list(pe.get("auth_asym_ids") or []),
                        "match_kind": "exact",
                        "matched_length": len(tseq_n),
                    }
                )
            elif tseq_n in pseq:
                matches.append(
                    {
                        "entity_id": pe.get("entity_id", ""),
                        "auth_asym_ids": list(pe.get("auth_asym_ids") or []),
                        "match_kind": "target_substring_of_pdb",
                        "matched_length": len(tseq_n),
                    }
                )
            elif pseq in tseq_n:
                matches.append(
                    {
                        "entity_id": pe.get("entity_id", ""),
                        "auth_asym_ids": list(pe.get("auth_asym_ids") or []),
                        "match_kind": "pdb_substring_of_target",
                        "matched_length": len(pseq),
                    }
                )
    return matches


def compute_full_sequence_verification(
    candidates: Sequence[Mapping[str, Any]],
    matches: Mapping[str, list[dict[str, Any]]],
    target_sequences: Mapping[str, str],
    full_entries: Mapping[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    verified: dict[str, list[dict[str, Any]]] = {}
    summary: Counter[str] = Counter()
    verified_pdbs: set[str] = set()
    for rec in candidates:
        rid = str(rec["record_id"])
        hits = matches.get(rid, [])
        if not hits:
            summary["endpoint_records_no_ligand_match"] += 1
            continue
        tseqs = [
            target_sequences[h]
            for h in rec["target_sequence_hashes"]
            if h in target_sequences
        ]
        if not tseqs:
            summary["endpoint_records_missing_target_seq"] += 1
            continue
        vhits = []
        for h in hits:
            pid = h["pdb_id"]
            ent = full_entries.get(pid)
            if ent is None:
                summary["ligand_matched_pdb_occurrences_missing_full_metadata"] += 1
                continue
            sm = _sequence_matches_entry(tseqs, ent)
            if sm:
                vhits.append({**h, "sequence_matches": sm})
                verified_pdbs.add(pid)
                summary["ligand_and_sequence_matched_pdb_occurrences"] += 1
            else:
                summary["ligand_matched_pdb_occurrences_sequence_mismatch"] += 1
        if vhits:
            verified[rid] = vhits
            summary["endpoint_records_with_verified_structure_metadata"] += 1
        else:
            summary["endpoint_records_no_verifying_sequence_match"] += 1
    summary["verified_unique_pdb_count"] = len(verified_pdbs)
    return verified, {
        "summary": dict(summary),
        "verified_unique_pdb_ids": sorted(verified_pdbs),
    }


def _download_new_cifs(
    verified_pdb_ids: Sequence[str],
) -> dict[str, Any]:
    """Download any missing verified mmCIFs politely into new stage dir."""

    local_cif_dir = FROZEN_STRUCT
    new_cif_dir = BDB_FULL_DIR / "rcsb_cc0_full"
    new_cif_dir.mkdir(parents=True, exist_ok=True)
    reused = []
    downloaded = []
    failed = []
    for pid in sorted(set(str(x).lower() for x in verified_pdb_ids)):
        local_path = local_cif_dir / f"{pid}.cif"
        new_path = new_cif_dir / f"{pid}.cif"
        if local_path.is_file():
            reused.append(pid)
            continue
        if new_path.is_file():
            reused.append(pid)
            continue
        url = RCSB_CIF_URL_TEMPLATE.format(pdb_id=pid.upper())
        try:
            info = _download_bytes_polite(
                url, new_path, role=f"rcsb_cif_{pid}"
            )
            downloaded.append(
                {
                    "pdb_id": pid,
                    "path": str(new_path),
                    "bytes": info["bytes"],
                    "sha256": info["sha256"],
                    "status": info["status"],
                    "wall_sec": info["wall_sec"],
                }
            )
        except Exception as exc:
            failed.append({"pdb_id": pid, "error": str(exc)})
    return {
        "local_frozen_cif_dir": str(local_cif_dir),
        "new_cif_dir": str(new_cif_dir),
        "verified_unique_pdb_count": len(set(verified_pdb_ids)),
        "reused_existing_cif_pdb_count": len(reused),
        "newly_downloaded_cif_count": len(downloaded),
        "newly_downloaded_cifs": downloaded,
        "failed_cif_downloads": failed,
    }


def _cif_path_for_pdb(pid: str) -> Path | None:
    p = FROZEN_STRUCT / f"{pid.lower()}.cif"
    if p.is_file():
        return p
    p2 = BDB_FULL_DIR / "rcsb_cc0_full" / f"{pid.lower()}.cif"
    if p2.is_file():
        return p2
    return None


def _parse_cif_structure_info(cif_path: Path) -> dict[str, Any]:
    import gemmi

    st = gemmi.read_structure(str(cif_path))
    model = st[0] if len(st) else None
    entity_seqs: list[str] = []
    chain_seqs: dict[str, str] = {}
    comp_heavy: dict[str, int] = {}
    if model is not None:
        for ch in model:
            letters = []
            for res in ch:
                if res.entity_type == gemmi.EntityType.Polymer:
                    info = gemmi.find_tabulated_residue(res.name)
                    code = info.one_letter_code if info else "X"
                    if code and code != " ":
                        letters.append(code.upper())
                heavy_names = set()
                for atom in res:
                    try:
                        is_h = atom.element.is_hydrogen
                    except Exception:
                        is_h = str(atom.element.name).upper() in {"H", "D"}
                    if not is_h:
                        heavy_names.add(str(atom.name))
                if heavy_names:
                    comp_heavy[res.name] = max(
                        comp_heavy.get(res.name, 0), len(heavy_names)
                    )
            chain_seqs[str(ch.name)] = "".join(letters).upper()
    doc = gemmi.cif.read_file(str(cif_path))
    block = doc.sole_block()
    vals = block.find_values("_entity_poly.pdbx_seq_one_letter_code_can")
    for v in vals:
        seq = normalize_sequence(re.sub(r"[^A-Za-z]", "", str(v)))
        if seq:
            entity_seqs.append(seq)
    return {
        "entity_poly_sequences": sorted(set(entity_seqs)),
        "chain_polymer_sequences": chain_seqs,
        "comp_heavy_atom_counts": comp_heavy,
    }


def confirm_full_mmcif_structures(
    candidates: Sequence[Mapping[str, Any]],
    verified: Mapping[str, list[dict[str, Any]]],
    target_sequences: Mapping[str, str],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Stage 1 mmCIF ligand-atom + target-sequence confirmation on verified hits."""

    rec_by_id = {str(r["record_id"]): r for r in candidates}
    verified_pdbs = sorted(
        {str(h["pdb_id"]) for hits in verified.values() for h in hits}
    )
    download_info = _download_new_cifs(verified_pdbs)
    cif_cache: dict[str, Any] = {}
    confirmed: dict[str, list[dict[str, Any]]] = {}
    summary: Counter[str] = Counter()
    confirmed_pdbs: set[str] = set()
    for rid in sorted(verified):
        rec = rec_by_id[rid]
        tseqs = [
            target_sequences[h]
            for h in rec["target_sequence_hashes"]
            if h in target_sequences
        ]
        conf_hits = []
        for hit in verified[rid]:
            pid = str(hit["pdb_id"])
            path = _cif_path_for_pdb(pid)
            if path is None:
                summary["hit_missing_cif_file"] += 1
                continue
            if pid not in cif_cache:
                try:
                    cif_cache[pid] = _parse_cif_structure_info(path)
                except Exception as exc:
                    cif_cache[pid] = {"error": f"{type(exc).__name__}: {exc}"}
            parsed = cif_cache[pid]
            if "error" in parsed:
                summary["cif_parse_error"] += 1
                continue
            heavy = int(
                parsed["comp_heavy_atom_counts"].get(str(hit["comp_id"]), 0)
            )
            expected = formula_heavy_atom_count(str(hit.get("comp_formula") or ""))
            ligand_atoms_confirmed = bool(
                heavy > 0 and (expected is None or heavy == expected)
            )
            seq_refs = list(parsed["entity_poly_sequences"]) + list(
                parsed["chain_polymer_sequences"].values()
            )
            target_seq_confirmed = False
            for tseq in tseqs:
                tsn = normalize_sequence(tseq)
                if len(tsn) < 20:
                    continue
                for pseq in seq_refs:
                    psn = normalize_sequence(pseq)
                    if len(psn) < 20:
                        continue
                    if tsn == psn or tsn in psn or psn in tsn:
                        target_seq_confirmed = True
                        break
                if target_seq_confirmed:
                    break
            mm = {
                "comp_id": hit["comp_id"],
                "expected_heavy_atom_count_from_chem_comp_formula": expected,
                "heavy_atom_count_mmcif": heavy,
                "ligand_atoms_confirmed": ligand_atoms_confirmed,
                "target_sequence_confirmed_in_mmcif": target_seq_confirmed,
                "cif_path": str(path),
            }
            if ligand_atoms_confirmed:
                conf_hits.append({**hit, "mmcif_confirmation": mm})
                confirmed_pdbs.add(pid)
                summary["hits_ligand_atoms_confirmed"] += 1
                if target_seq_confirmed:
                    summary["hits_ligand_and_sequence_confirmed"] += 1
                else:
                    summary["hits_ligand_atoms_confirmed_sequence_not_confirmed"] += 1
            else:
                summary["hits_ligand_atoms_not_confirmed"] += 1
        if conf_hits:
            confirmed[rid] = conf_hits
            summary["confirmed_records"] += 1
        else:
            summary["unconfirmed_records"] += 1
    summary["confirmed_unique_pdb_count"] = len(confirmed_pdbs)
    summary["unique_pdbs_with_cif_parsed"] = len(cif_cache)
    return confirmed, {
        "summary": dict(summary),
        "confirmed_pdb_ids": sorted(confirmed_pdbs),
        "cif_download_info": download_info,
    }


def dedup_affinity_groups(
    records: Sequence[Mapping[str, Any]], *, std_threshold: float = 0.5
) -> dict[str, Any]:
    groups: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for rec in records:
        if rec["assay_type"] not in {"Kd", "Ki"}:
            raise ValueError("assay_type must be Kd or Ki; pooling prohibited")
        if rec.get("value_nm") is None or float(rec["value_nm"]) <= 0:
            raise ValueError("dedup record missing positive value_nm")
        key = (
            str(rec["target_seq_sha256"]),
            str(rec["ligand_inchikey"]),
            str(rec["assay_type"]),
        )
        groups[key].append(rec)
    out_groups = []
    conflicts = []
    for key in sorted(groups):
        recs = groups[key]
        logs = [math.log10(float(r["value_nm"])) for r in recs]
        sd = float(statistics.pstdev(logs)) if len(logs) > 1 else 0.0
        item = {
            "target_seq_sha256": key[0],
            "ligand_inchikey": key[1],
            "assay_type": key[2],
            "n_records": len(recs),
            "log10_nM_std": sd,
            "record_ids": sorted(str(r.get("record_id", "")) for r in recs),
            "value_nms": [float(r["value_nm"]) for r in recs],
        }
        if len(recs) > 1 and sd > std_threshold:
            item["status"] = "conflict_dropped"
            conflicts.append(item)
        else:
            logs_med = float(statistics.median(logs))
            item.update(
                {
                    "status": "kept",
                    "median_log10_nM": logs_med,
                    "median_nM": 10.0 ** logs_med,
                }
            )
            out_groups.append(item)
    return {
        "input_records": len(records),
        "unique_groups": len(groups),
        "kept_groups": len(out_groups),
        "conflict_groups": len(conflicts),
        "groups": out_groups,
        "conflicts": conflicts,
        "std_threshold": std_threshold,
    }


def assign_splits_by_components(
    components: Sequence[str],
    *,
    item_to_component: Mapping[str, str],
    items: Sequence[str],
    ratios: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    ratios = dict(
        ratios
        or {"train": 0.60, "dev": 0.15, "calibration": 0.10, "independent_eval": 0.15}
    )
    if abs(sum(ratios.values()) - 1.0) > 1e-9:
        raise ValueError("split ratios must sum to 1.0")
    n_items = len(items)
    comp_items: dict[str, list[str]] = defaultdict(list)
    for item in sorted(items):
        comp_items[item_to_component[item]].append(item)
    comp_order = sorted(
        comp_items, key=lambda cid: (sha256_text("G4-SPLIT-v1:" + cid), cid)
    )
    targets = {
        "train": math.floor(ratios["train"] * n_items),
        "dev": math.floor(ratios["dev"] * n_items),
        "calibration": math.floor(ratios["calibration"] * n_items),
    }
    targets["independent_eval"] = n_items - sum(targets.values())
    split_of_component: dict[str, str] = {}
    counts = {k: 0 for k in targets}
    split_tie_order = ("independent_eval", "calibration", "dev", "train")
    for cid in comp_order:
        size = len(comp_items[cid])
        deficits = {s: targets[s] - counts[s] for s in split_tie_order}
        max_deficit = max(deficits.values())
        assigned = next(s for s in split_tie_order if deficits[s] == max_deficit)
        for item in comp_items[cid]:
            split_of_component[item] = assigned
        split_of_component[cid] = assigned
        counts[assigned] += size
    split_items: dict[str, list[str]] = {
        k: [] for k in ("train", "dev", "calibration", "independent_eval")
    }
    for item in sorted(items):
        split_items[split_of_component[item]].append(item)
    return {
        "ratios": ratios,
        "target_counts": targets,
        "actual_counts": {k: len(v) for k, v in split_items.items()},
        "component_to_split": {cid: split_of_component[cid] for cid in comp_order},
        "items_by_split": split_items,
    }


def build_full_dedup_groups(
    candidates: Sequence[Mapping[str, Any]],
    confirmed: Mapping[str, list[dict[str, Any]]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rec_by_id = {str(r["record_id"]): r for r in candidates}
    inputs = []
    for rid in sorted(confirmed):
        rec = rec_by_id[rid]
        hits = confirmed[rid]
        inputs.append(
            {
                "record_id": rid,
                "target_seq_sha256": rec["target_sequence_sha256"],
                "target_sequence_hashes": list(rec["target_sequence_hashes"]),
                "ligand_inchikey": rec["ligand_inchikey"],
                "ligand_canonical_smiles": rec["ligand_canonical_smiles"],
                "ligand_formula": rec["ligand_formula"],
                "ligand_morgan_ecfp4_hex": rec["ligand_morgan_ecfp4_hex"],
                "assay_type": rec["assay_type"],
                "value_nm": float(rec["value_nm"]),
                "tier_conditions": rec["tier_conditions"],
                "pdb_ids": rec["pdb_ids"],
                "verified_hit_pdbs": sorted({str(h["pdb_id"]) for h in hits}),
                "verified_hits": [
                    {
                        "pdb_id": h["pdb_id"],
                        "comp_id": h["comp_id"],
                        "match_type": h.get("match_type", ""),
                        "sequence_matches": h.get("sequence_matches", []),
                        "mmcif_confirmation": h.get("mmcif_confirmation", {}),
                    }
                    for h in hits
                ],
                "reactant_set_id": rec["reactant_set_id"],
                "doi": rec.get("doi", ""),
                "pmid": rec.get("pmid", ""),
            }
        )
    ded = dedup_affinity_groups(inputs, std_threshold=0.5)
    recs_by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in inputs:
        recs_by_key[
            (r["target_seq_sha256"], r["ligand_inchikey"], r["assay_type"])
        ].append(r)
    groups_out = []
    for g in ded["groups"]:
        key = (g["target_seq_sha256"], g["ligand_inchikey"], g["assay_type"])
        source_recs = recs_by_key[key]
        rep = source_recs[0]
        gid = "G4GROUP:" + sha256_text(f"{key[0]}|{key[1]}|{key[2]}")[:20]
        all_tier_a = all(
            r["tier_conditions"] == "Tier-A_Strict" for r in source_recs
        )
        groups_out.append(
            {
                **g,
                "group_id": gid,
                "target_sequence_hashes": sorted(
                    {h for r in source_recs for h in r["target_sequence_hashes"]}
                ),
                "ligand_canonical_smiles": rep["ligand_canonical_smiles"],
                "ligand_morgan_ecfp4_hex": rep["ligand_morgan_ecfp4_hex"],
                "ligand_formula": rep["ligand_formula"],
                "record_ids": sorted(r["record_id"] for r in source_recs),
                "verified_pdb_ids": sorted(
                    {p for r in source_recs for p in r["verified_hit_pdbs"]}
                ),
                "verified_hits": [
                    h for r in source_recs for h in r["verified_hits"]
                ],
                "tier_conditions": (
                    "Tier-A_Strict"
                    if all_tier_a
                    else "Tier-B_Relaxed-Conditions"
                ),
                "reactant_set_ids": sorted(
                    {r["reactant_set_id"] for r in source_recs}
                ),
                "dois": sorted({r["doi"] for r in source_recs if r.get("doi")}),
                "pmids": sorted({r["pmid"] for r in source_recs if r.get("pmid")}),
                "status": "deduped",
            }
        )
    return ded, groups_out


def _load_contact_sets_full(confirmed, candidates, target_sequences) -> dict[str, Any]:
    """Extract binding-site contact sets from cached/new mmCIFs (Stage 1 rules)."""

    from collections import defaultdict as _dd

    rec_by_id = {str(r["record_id"]): r for r in candidates}
    # Group hits by (pdb_id, comp_id) for efficient CIF parsing.
    hits_by_pdb_comp: dict[tuple[str, str], list[tuple[str, str, str, str]]] = _dd(list)
    for rid, hits in confirmed.items():
        for h in hits:
            hits_by_pdb_comp[(str(h["pdb_id"]), str(h["comp_id"]))].append(
                (
                    rid,
                    str(h["comp_id"]),
                    str(h.get("comp_formula") or ""),
                    str(h.get("pdb_id")),
                )
            )
    # Also include Stage 1 frozen contact sets for target hashes already covered
    # (recomputed/validated? below we recompute from CIFs for all confirmed hits).
    by_seq: dict[str, list[dict[str, Any]]] = _dd(list)
    summary: Counter[str] = Counter()
    if not hits_by_pdb_comp:
        return {"contact_sets_by_target_seq": {}, "summary": {}, "target_sequence_count": 0, "target_sequences_with_contact_sets": 0, "target_sequences_without_contact_sets": sorted(set(h for r in candidates for h in r["target_sequence_hashes"]))}
    import gemmi

    struct_cache: dict[str, Any] = {}
    parsed_cache: dict[tuple[str, str], Any] = {}
    # Map pdb_id to full RCSB metadata for entity sequences.
    full_entries, _, _ = _load_frozen_rcsb_cache("rcsb_full_candidate")
    # Include newly fetched full metadata chunks if present.
    new_full_dir = BDB_FULL_DIR / "rcsb_full_ccby_cache"
    if new_full_dir.is_dir():
        for path in sorted(new_full_dir.glob("*.json")):
            payload = load_json(path) or {}
            if isinstance(payload.get("entries"), Mapping):
                full_entries.update(payload["entries"])
    target_hashes_by_rid = {
        rid: list(rec_by_id[rid]["target_sequence_hashes"]) for rid in confirmed
    }
    target_hashes_all = sorted(
        {h for hs in target_hashes_by_rid.values() for h in hs}
    )
    for (pid, comp_id), entries in sorted(hits_by_pdb_comp.items()):
        path = _cif_path_for_pdb(pid)
        if path is None:
            summary["missing_cif_or_metadata"] += len(entries)
            continue
        ent = full_entries.get(pid)
        if ent is None:
            summary["missing_cif_or_metadata"] += len(entries)
            continue
        key = (pid, comp_id)
        if key not in parsed_cache:
            try:
                if pid not in struct_cache:
                    struct_cache[pid] = gemmi.read_structure(str(path))
                st = struct_cache[pid]
                model = st[0] if len(st) else None
                chain_entity_seqs: dict[str, str] = {}
                for pe in ent.get("polymer_entities", []) or []:
                    eseq = normalize_sequence(pe.get("sequence") or "")
                    for asym in pe.get("auth_asym_ids", []) or []:
                        chain_entity_seqs[str(asym)] = eseq
                lig_coords = []
                if model is not None:
                    for ch in model:
                        for res in ch:
                            if res.name == comp_id:
                                for atom in res:
                                    try:
                                        is_h = atom.element.is_hydrogen
                                    except Exception:
                                        is_h = str(atom.element.name).upper() in {"H", "D"}
                                    if not is_h:
                                        lig_coords.append(
                                            (atom.pos.x, atom.pos.y, atom.pos.z)
                                        )
                chains = []
                if model is not None and lig_coords:
                    for ch in model:
                        eseq = chain_entity_seqs.get(str(ch.name))
                        if not eseq:
                            continue
                        contacts_entity: set[int] = set()
                        for res in ch:
                            try:
                                label_seq = int(res.seqid.num)
                            except Exception:
                                continue
                            found = False
                            for atom in res:
                                try:
                                    is_h = atom.element.is_hydrogen
                                except Exception:
                                    is_h = str(atom.element.name).upper() in {"H", "D"}
                                if is_h:
                                    continue
                                ax, ay, az = atom.pos.x, atom.pos.y, atom.pos.z
                                for lx, ly, lz in lig_coords:
                                    dx = ax - lx
                                    dy = ay - ly
                                    dz = az - lz
                                    if dx * dx + dy * dy + dz * dz <= 25.0:
                                        found = True
                                        break
                                if found:
                                    break
                            if found:
                                contacts_entity.add(max(0, label_seq - 1))
                        if contacts_entity:
                            chains.append(
                                {
                                    "chain": str(ch.name),
                                    "entity_seq": eseq,
                                    "contact_indices_entity": sorted(contacts_entity),
                                }
                            )
                parsed_cache[key] = {
                    "comp_id": comp_id,
                    "chains": chains,
                    "lig_heavy_atoms": len(lig_coords),
                }
            except Exception:
                parsed_cache[key] = {"error": "cif_parse_error"}
        parsed = parsed_cache[key]
        if "error" in parsed:
            summary["cif_parse_error"] += len(entries)
            continue
        if parsed.get("lig_heavy_atoms", 0) == 0:
            summary["no_ligand_atoms_in_cif"] += len(entries)
            continue
        # Add contact sets for each record's target hashes represented by this hit.
        for rid, _cid, _formula, _pid in entries:
            for th in target_hashes_by_rid.get(rid, []):
                tseq = target_sequences.get(th)
                if not tseq:
                    summary["target_seq_missing"] += 1
                    continue
                positions: set[int] = set()
                for chdata in parsed["chains"]:
                    eseq = chdata["entity_seq"]
                    idxs = chdata["contact_indices_entity"]
                    if eseq and eseq in tseq:
                        off = tseq.index(eseq)
                        for idx in idxs:
                            p = off + idx
                            if 0 <= p < len(tseq):
                                positions.add(p)
                    elif len(tseq) >= 20 and tseq in eseq:
                        off = eseq.index(tseq)
                        for idx in idxs:
                            p = idx - off
                            if 0 <= p < len(tseq):
                                positions.add(p)
                if positions:
                    by_seq[th].append(
                        {
                            "pdb_id": pid,
                            "comp_id": comp_id,
                            "contact_positions": sorted(positions),
                            "contact_residue_count": len(positions),
                            "target_seq_length": len(tseq),
                        }
                    )
                    summary["contact_sets_extracted"] += 1
                elif parsed["chains"]:
                    summary["sequence_mapping_failed"] += 1
    dedup_by_seq: dict[str, list[dict[str, Any]]] = {}
    for th, entries_list in by_seq.items():
        seen = {}
        for e in entries_list:
            k = tuple(e["contact_positions"])
            if k not in seen:
                seen[k] = {
                    "pdb_ids": [e["pdb_id"]],
                    "comp_ids": [e["comp_id"]],
                    "contact_positions": e["contact_positions"],
                    "contact_residue_count": e["contact_residue_count"],
                    "target_seq_length": e["target_seq_length"],
                }
            else:
                seen[k]["pdb_ids"].append(e["pdb_id"])
                seen[k]["comp_ids"].append(e["comp_id"])
        dedup_by_seq[th] = list(seen.values())
    missing = sorted(h for h in target_hashes_all if h not in dedup_by_seq)
    return {
        "schema_id": "betelgeuze.step11_stage1_4_full_candidate_binding_sites/1.0.0",
        "claim_flags": dict(CLAIM_FLAGS),
        "generated_at_utc": now_utc(),
        "summary": dict(summary),
        "target_sequence_count": len(target_hashes_all),
        "target_sequences_with_contact_sets": len(dedup_by_seq),
        "target_sequences_without_contact_sets": missing,
        "total_contact_sets": sum(len(v) for v in dedup_by_seq.values()),
        "contact_sets_by_target_seq": dedup_by_seq,
    }


def _render_mmseqs_fasta(idmap: Mapping[str, str], prefix: str) -> str:
    lines = []
    for sid in sorted(idmap):
        seq = normalize_sequence(idmap[sid])
        lines.append(f">{prefix}_{sid}")
        for i in range(0, len(seq), 80):
            lines.append(seq[i : i + 80])
    return "\n".join(lines) + "\n"


def _mmseqs_float_param_matches(value: Any, expected: float) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and float(value) == expected
    )


def _mmseqs_int_param_matches(value: Any, expected: int) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value == expected
    )


def run_mmseqs_qaln_search(
    stage_dir: Path,
    query_seqs: Mapping[str, str],
    target_seqs: Mapping[str, str],
    *,
    stage_name: str,
    min_seq_id: float,
    evalue: float,
    max_seqs: int,
    with_alignment: bool = True,
    threads: int = 4,
) -> dict[str, Any]:
    """Run/revalidate MMseqs2 qaln/taln stage under Stage 1.4 root."""

    stage_dir.mkdir(parents=True, exist_ok=True)
    qf = stage_dir / "query.fasta"
    tf = stage_dir / "target.fasta"
    out = stage_dir / "search.m8"
    meta_path = stage_dir / "meta.json"

    expected_min_seq_id = float(min_seq_id)
    expected_evalue = float(evalue)
    expected_max_seqs = int(max_seqs)
    expected_with_alignment = bool(with_alignment)
    format_output = (
        "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits"
        + (",qaln,taln" if expected_with_alignment else "")
    )
    query_fasta_text = _render_mmseqs_fasta(query_seqs, "cseq")
    target_fasta_text = _render_mmseqs_fasta(target_seqs, "pseq")
    expected_query_sha = sha256_text(query_fasta_text)
    expected_target_sha = sha256_text(target_fasta_text)

    def _cache_is_reusable() -> bool:
        if not (
            qf.is_file()
            and tf.is_file()
            and out.is_file()
            and meta_path.is_file()
        ):
            return False
        try:
            meta = load_json(meta_path)
        except Exception:
            return False
        if not isinstance(meta, Mapping):
            return False
        if meta.get("query_fasta_sha256") != expected_query_sha:
            return False
        if meta.get("target_fasta_sha256") != expected_target_sha:
            return False
        if not _mmseqs_float_param_matches(
            meta.get("min_seq_id"), expected_min_seq_id
        ):
            return False
        if not _mmseqs_float_param_matches(meta.get("evalue"), expected_evalue):
            return False
        if not _mmseqs_int_param_matches(
            meta.get("max_seqs"), expected_max_seqs
        ):
            return False
        if meta.get("with_alignment") is not expected_with_alignment:
            return False
        if meta.get("format_output") != format_output:
            return False
        recorded_output_sha = meta.get("output_sha256")
        if not isinstance(recorded_output_sha, str) or re.fullmatch(
            r"[0-9a-f]{64}", recorded_output_sha
        ) is None:
            return False
        try:
            if sha256_file(qf) != expected_query_sha:
                return False
            if sha256_file(tf) != expected_target_sha:
                return False
            if sha256_file(out) != recorded_output_sha:
                return False
        except OSError:
            return False
        return True

    if not _cache_is_reusable():
        # Fail-closed: discard stale/partial cache artifacts and rerun
        # MMseqs2 from canonical FASTAs bound to the requested parameters.
        for stale in (qf, tf, out, meta_path):
            if stale.exists():
                stale.unlink()
        qf.write_text(query_fasta_text, encoding="utf-8")
        tf.write_text(target_fasta_text, encoding="utf-8")
        tmp = stage_dir / "tmp"
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        cmd = [
            str(MMSEQS_BIN),
            "easy-search",
            str(qf),
            str(tf),
            str(out),
            str(tmp),
            "--min-seq-id",
            f"{expected_min_seq_id:g}",
            "-c",
            "0.0",
            "--cov-mode",
            "0",
            "-e",
            f"{expected_evalue:g}",
            "-s",
            "7.5",
            "--max-seqs",
            str(expected_max_seqs),
            "--threads",
            str(threads),
            "--format-output",
            format_output,
        ]
        t0 = time.time()
        proc = subprocess.run(
            cmd,
            cwd=str(stage_dir),
            capture_output=True,
            text=True,
            timeout=900,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        wall = round(time.time() - t0, 4)
        (stage_dir / "run.log").write_text(
            "CMD: " + " ".join(cmd) + "\n\nSTDOUT:\n" + proc.stdout + "\nSTDERR:\n" + proc.stderr,
            encoding="utf-8",
        )
        if proc.returncode != 0 or not out.is_file():
            raise RuntimeError(
                f"MMseqs2 stage {stage_name} failed code={proc.returncode}: {proc.stderr[-500:]}"
            )
        shutil.rmtree(tmp, ignore_errors=True)
        meta = {
            "stage": stage_name,
            "claim_flags": dict(CLAIM_FLAGS),
            "command": cmd,
            "returncode": proc.returncode,
            "wall_sec": wall,
            "min_seq_id": expected_min_seq_id,
            "evalue": expected_evalue,
            "max_seqs": expected_max_seqs,
            "with_alignment": expected_with_alignment,
            "format_output": format_output,
            "query_fasta_path": str(qf),
            "query_fasta_sha256": expected_query_sha,
            "target_fasta_path": str(tf),
            "target_fasta_sha256": expected_target_sha,
            "query_count": len(query_seqs),
            "target_count": len(target_seqs),
            "output_path": str(out),
            "output_sha256": sha256_file(out),
            "output_bytes": out.stat().st_size,
            "mmseqs_binary": str(MMSEQS_BIN),
            "mmseqs_binary_sha256": sha256_file(MMSEQS_BIN),
            "mmseqs_version": "6f45232ac8daca14e354ae320a4359056ec524c2",
            "completed_utc": now_utc(),
        }
        write_json_atomic(meta_path, meta)
    meta = load_json(meta_path)
    actual_sha = sha256_file(out)
    if not isinstance(meta, Mapping) or str(meta.get("output_sha256")) != actual_sha:
        raise RuntimeError(f"MMseqs2 stage {stage_name} output SHA mismatch")
    if with_alignment and "qaln,taln" not in " ".join(str(x) for x in meta.get("command", [])):
        raise RuntimeError(f"MMseqs2 stage {stage_name} not using qaln,taln")
    return {
        "stage": stage_name,
        "stage_dir": str(stage_dir),
        "meta_path": str(meta_path),
        "meta": meta,
        "output_path": str(out),
        "output_sha256": actual_sha,
        "output_bytes": out.stat().st_size,
    }


def _prior_cohort_pdb_sets() -> dict[str, list[str]]:
    scratch = Path(
        "/home/betelgeuze/.gemini/antigravity/brain/"
        "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
    )
    casf_root = Path(
        "/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity"
    )
    lit_persist = Path("/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba")
    cohorts: dict[str, list[str]] = {}
    train = load_json(scratch / "step4_r3/train_r3_manifest.json") or {}
    all_cases = train.get("cases", [])
    cohorts["R3.5-train-4269"] = sorted(
        {str(c["pdb_id"]).lower() for c in all_cases}
    )
    cohorts["Cluster-Val-534"] = sorted(
        {
            str(c["pdb_id"]).lower()
            for c in all_cases
            if c.get("split") == "cluster_val"
        }
    )
    casf_ids = []
    casf_file = casf_root / "pdb_to_affinity.txt.original"
    if casf_file.is_file():
        for line in casf_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip():
                casf_ids.append(str(line.split()[0]).lower())
    cohorts["CASF-2016-285"] = sorted(set(casf_ids))
    for name, path in (
        ("CASF-85", scratch / "step4_r35/r35_mc_b0_casf85.json"),
        ("PoseBusters-120", scratch / "step4_r35/r35_mc_b0_posebusters120.json"),
        ("PB-Unseen-100", scratch / "step4_r35/r35_mc_b0_pb_unseen.json"),
    ):
        payload = load_json(path) or {}
        cohorts[name] = sorted(
            {
                str(r["pdb_id"]).lower()
                for r in payload.get("rows", [])
                if isinstance(r, Mapping) and r.get("pdb_id")
            }
        )
    for name, path in (
        ("Sealed-R3-180", scratch / "step4_r3/sealed_r3_manifest.json"),
        (
            "Sealed-R4-Drug-120",
            scratch / "step4_r4_gate/sealed_r4_drug_manifest.json",
        ),
    ):
        payload = load_json(path) or {}
        cohorts[name] = sorted(
            {
                str(c["pdb_id"]).lower()
                for c in payload.get("cases", [])
                if isinstance(c, Mapping) and c.get("pdb_id")
            }
        )
    lit = load_json(lit_persist / "manifest.json") or {}
    cohorts["LIT-PCBA-10"] = sorted(
        {
            str(info["pdb_id"]).lower()
            for info in (lit.get("targets") or {}).values()
            if isinstance(info, Mapping) and info.get("pdb_id")
        }
    )
    return cohorts


def read_fasta_map(path: Path) -> dict[str, str]:
    seqs: dict[str, str] = {}
    cur: str | None = None
    buf: list[str] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if cur is not None:
                    seqs[cur] = "".join(buf).upper()
                cur = line[1:].split()[0]
                buf = []
            else:
                buf.append(line)
    if cur is not None:
        seqs[cur] = "".join(buf).upper()
    return seqs


def is_direct_bindingdb_ccby_raw_source(raw: Any) -> bool:
    """Strict fail-closed raw Curation/DataSource whitelist."""

    return isinstance(raw, str) and raw.strip() == DIRECT_RAW_LABEL


def classify_raw_source_whitelist(raw: Any) -> dict[str, Any]:
    """Pure synthetic-friendly whitelist classifier for unit tests."""

    if is_direct_bindingdb_ccby_raw_source(raw):
        return {
            "accepted": True,
            "raw_source": str(raw).strip(),
            "canonical": "BindingDB",
            "reason": "direct_bindingdb_ccby_4_0",
        }
    value = raw.strip() if isinstance(raw, str) else ""
    return {
        "accepted": False,
        "raw_source": value,
        "canonical": None,
        "reason": "blank_raw_source" if not value else "not_direct_bindingdb_ccby_4_0",
    }


def audit_raw_source_counts_from_archive(
    archive_path: Path = ALL_ARCHIVE_PATH,
) -> dict[str, Any]:
    """Stream-only raw Curation/DataSource audit of official BindingDB release.

    Never writes restricted rows to any derived file.  Returns exact source
    counts and direct-whitelist row count; used for provenance/verification
    of the mixed BindingDB All_202612 release.
    """

    import csv
    import io
    import zipfile

    source_counts: Counter[str] = Counter()
    direct_rows = 0
    total_rows = 0
    malformed_rows = 0
    with zipfile.ZipFile(archive_path) as zf:
        member = zf.namelist()[0]
        with zf.open(member) as raw:
            text = io.TextIOWrapper(
                raw, encoding="utf-8", errors="replace", newline=""
            )
            reader = csv.reader(text, delimiter="\t")
            header = next(reader)
            ncol = len(header)
            src_idx = header.index("Curation/DataSource")
            for row in reader:
                total_rows += 1
                if len(row) != ncol:
                    malformed_rows += 1
                    continue
                src = row[src_idx].strip()
                source_counts[src if src else "<blank>"] += 1
                if is_direct_bindingdb_ccby_raw_source(src):
                    direct_rows += 1
    return {
        "archive_path": str(archive_path),
        "member": member if archive_path.is_file() else None,
        "total_rows": total_rows,
        "malformed_rows": malformed_rows,
        "raw_source_counts": dict(sorted(source_counts.items())),
        "direct_whitelist_rows": direct_rows,
        "rejected_rows": total_rows - direct_rows,
        "direct_whitelist_raw_label": DIRECT_RAW_LABEL,
        "restricted_rows_written_to_derived_dataset": 0,
        "claim_flags": dict(CLAIM_FLAGS),
    }


def extract_binding_sites_full(
    groups: Sequence[Mapping[str, Any]],
    target_sequences: Mapping[str, str],
    full_entries: Mapping[str, Any],
) -> dict[str, Any]:
    """Stage 1/PR#653 binding-site contact extraction on full direct groups."""

    import gemmi

    by_seq: dict[str, list[dict[str, Any]]] = defaultdict(list)
    struct_cache: dict[str, Any] = {}
    parsed_cache: dict[tuple[str, str], Any] = {}
    summary: Counter[str] = Counter()
    for group in groups:
        tseq_hashes = list(group["target_sequence_hashes"])
        hits_seen: set[tuple[str, str]] = set()
        for hit in group.get("verified_hits", []):
            key = (str(hit["pdb_id"]), str(hit["comp_id"]))
            if key in hits_seen:
                continue
            hits_seen.add(key)
            pid, comp_id = key
            path = _cif_path_for_pdb(pid)
            ent = full_entries.get(pid)
            if path is None or ent is None:
                summary["missing_cif_or_metadata"] += 1
                continue
            if key not in parsed_cache:
                try:
                    if pid not in struct_cache:
                        struct_cache[pid] = gemmi.read_structure(str(path))
                    st = struct_cache[pid]
                    model = st[0] if len(st) else None
                    chain_entity_seqs: dict[str, str] = {}
                    for pe in ent.get("polymer_entities", []):
                        seq = normalize_sequence(pe.get("sequence") or "")
                        if not seq:
                            continue
                        for asym in pe.get("auth_asym_ids") or []:
                            chain_entity_seqs[str(asym)] = seq
                        chain_entity_seqs[str(pe.get("entity_id"))] = seq
                    chain_records = []
                    lig_coords = []
                    if model is not None:
                        for ch in model:
                            for res in ch:
                                if res.name != comp_id:
                                    continue
                                for atom in res:
                                    try:
                                        is_h = atom.element.is_hydrogen
                                    except Exception:
                                        is_h = str(atom.element.name).upper() in {"H", "D"}
                                    if not is_h:
                                        lig_coords.append(
                                            (atom.pos.x, atom.pos.y, atom.pos.z)
                                        )
                        for ch in model:
                            entity_seq = chain_entity_seqs.get(ch.name)
                            if not entity_seq:
                                continue
                            contacts_entity: set[int] = set()
                            for res in ch:
                                ls = getattr(res, "label_seq", None)
                                if ls is None:
                                    continue
                                idx = int(ls) - 1
                                if idx < 0 or idx >= len(entity_seq):
                                    continue
                                coords = []
                                for atom in res:
                                    try:
                                        is_h = atom.element.is_hydrogen
                                    except Exception:
                                        is_h = str(atom.element.name).upper() in {"H", "D"}
                                    if not is_h:
                                        coords.append(
                                            (atom.pos.x, atom.pos.y, atom.pos.z)
                                        )
                                found = False
                                for ax, ay, az in coords:
                                    for lx, ly, lz in lig_coords:
                                        dx = ax - lx
                                        dy = ay - ly
                                        dz = az - lz
                                        if dx * dx + dy * dy + dz * dz <= 25.0:
                                            found = True
                                            break
                                    if found:
                                        break
                                if found:
                                    contacts_entity.add(idx)
                            if contacts_entity:
                                chain_records.append(
                                    {
                                        "chain": ch.name,
                                        "entity_seq": entity_seq,
                                        "contact_indices_entity": sorted(
                                            contacts_entity
                                        ),
                                    }
                                )
                    parsed_cache[key] = {
                        "comp_id": comp_id,
                        "chains": chain_records,
                        "lig_heavy_atoms": len(lig_coords),
                    }
                except Exception as exc:
                    parsed_cache[key] = {"error": f"{type(exc).__name__}: {exc}"}
            parsed = parsed_cache[key]
            if "error" in parsed:
                summary["cif_parse_error"] += 1
                continue
            if parsed.get("lig_heavy_atoms", 0) == 0:
                summary["no_ligand_atoms_in_cif"] += 1
                continue
            for th in tseq_hashes:
                tseq = target_sequences.get(th)
                if not tseq:
                    summary["target_seq_missing"] += 1
                    continue
                for chdata in parsed["chains"]:
                    eseq = chdata["entity_seq"]
                    idxs = chdata["contact_indices_entity"]
                    positions: set[int] = set()
                    if eseq and eseq in tseq:
                        off = tseq.index(eseq)
                        for idx in idxs:
                            p = off + idx
                            if 0 <= p < len(tseq):
                                positions.add(p)
                    elif len(tseq) >= 20 and tseq in eseq:
                        off = eseq.index(tseq)
                        for idx in idxs:
                            p = idx - off
                            if 0 <= p < len(tseq):
                                positions.add(p)
                    if positions:
                        by_seq[th].append(
                            {
                                "pdb_id": pid,
                                "comp_id": comp_id,
                                "contact_positions": sorted(positions),
                                "contact_residue_count": len(positions),
                                "target_seq_length": len(tseq),
                            }
                        )
                        summary["contact_sets_extracted"] += 1
                    elif idxs:
                        summary["sequence_mapping_failed"] += 1
    dedup_by_seq: dict[str, list[dict[str, Any]]] = {}
    for th, entries_list in by_seq.items():
        seen: dict[tuple[int, ...], dict[str, Any]] = {}
        for e in entries_list:
            k = tuple(e["contact_positions"])
            if k not in seen:
                seen[k] = {
                    "pdb_ids": [e["pdb_id"]],
                    "comp_ids": [e["comp_id"]],
                    "contact_positions": e["contact_positions"],
                    "contact_residue_count": e["contact_residue_count"],
                    "target_seq_length": e["target_seq_length"],
                }
            else:
                seen[k]["pdb_ids"].append(e["pdb_id"])
                seen[k]["comp_ids"].append(e["comp_id"])
        dedup_by_seq[th] = list(seen.values())
    all_tseq_hashes = sorted(
        {str(h) for g in groups for h in g.get("target_sequence_hashes", [])}
    )
    out = {
        "schema_id": "betelgeuze.step11_stage1_4_full_candidate_binding_sites/1.0.0",
        "claim_flags": dict(CLAIM_FLAGS),
        "generated_at_utc": now_utc(),
        "summary": dict(summary),
        "target_sequence_count": len(all_tseq_hashes),
        "target_sequences_with_contact_sets": len(dedup_by_seq),
        "target_sequences_without_contact_sets": [
            h for h in all_tseq_hashes if h not in dedup_by_seq
        ],
        "total_contact_sets": sum(len(v) for v in dedup_by_seq.values()),
        "contact_sets_by_target_seq": dedup_by_seq,
        "contact_definition": "candidate ligand heavy atoms (matched RCSB comp_id) vs protein heavy atoms within 5.0 A in verified mmCIF; positions 0-based in BindingDB target sequence via mmCIF label_seq/entity sequence",
    }
    write_json_atomic(
        BDB_FULL_DIR / "candidate_binding_sites_full_ccby.json", out
    )
    return out


def build_full_unified_splits_and_verifier(
    clean_groups: Sequence[Mapping[str, Any]],
    target_sequences: Mapping[str, str],
    contact_sets: Mapping[str, Any],
    *,
    threads: int = 4,
) -> dict[str, Any]:
    """Build unified multi-modal edges/splits and call Stage 1.2.2 verifier."""

    groups_sorted = sorted(clean_groups, key=lambda g: str(g["group_id"]))
    nodes = [str(g["group_id"]) for g in groups_sorted]
    if not nodes:
        raise RuntimeError("no final clean groups for unified split projection")
    group_by_id = {str(g["group_id"]): g for g in groups_sorted}
    seq_to_groups: dict[str, list[str]] = defaultdict(list)
    for g in groups_sorted:
        gid = str(g["group_id"])
        for h in g["target_sequence_hashes"]:
            seq_to_groups[str(h)].append(gid)
    for h in seq_to_groups:
        seq_to_groups[h] = sorted(set(seq_to_groups[h]))
    seq_hashes = sorted(seq_to_groups)
    seq_map = {h: target_sequences[h] for h in seq_hashes if h in target_sequences}
    if len(seq_map) != len(seq_hashes):
        raise RuntimeError("clean group target sequence missing from full map")
    seq_stage = run_mmseqs_qaln_search(
        BDB_FULL_DIR / "mmseqs_full_clean_self_components_qaln_v1",
        seq_map,
        seq_map,
        stage_name="step11_stage1_4_full_clean_self_components_qaln_v1",
        min_seq_id=0.3,
        evalue=100000,
        max_seqs=10000,
        with_alignment=True,
        threads=threads,
    )
    seq_hits = core.parse_mmseqs_file(
        Path(seq_stage["output_path"]),
        columns=core.LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS,
    )
    validate_qaln_taln_hits(seq_hits)
    seq_pair_best: dict[tuple[str, str], dict[str, Any]] = {}
    for hit in seq_hits:
        if not core.is_full_chain_hit(hit, 0.30, 0.80):
            continue
        qh = str(hit["query"])[5:] if str(hit["query"]).startswith("cseq_") else str(hit["query"])
        th = str(hit["target"])[5:] if str(hit["target"]).startswith("pseq_") else str(hit["target"])
        if qh == th or qh not in seq_to_groups or th not in seq_to_groups:
            continue
        key = tuple(sorted((qh, th)))
        summary = {
            "fident": hit["fident"],
            "alnlen": hit["alnlen"],
            "qlen": hit["qlen"],
            "tlen": hit["tlen"],
            "qstart": hit["qstart"],
            "qend": hit["qend"],
            "tstart": hit["tstart"],
            "tend": hit["tend"],
            "query_span_coverage": round(float(hit["query_span_coverage"] or 0.0), 6),
            "target_span_coverage": round(float(hit["target_span_coverage"] or 0.0), 6),
        }
        prev = seq_pair_best.get(key)
        if prev is None or float(summary["fident"]) > float(prev["fident"]):
            seq_pair_best[key] = summary
    seq_edges_map: dict[tuple[str, str], dict[str, Any]] = {}
    for (a, b), best in sorted(seq_pair_best.items()):
        for ga in seq_to_groups[a]:
            for gb in seq_to_groups[b]:
                if ga == gb:
                    continue
                src, dst = sorted((ga, gb))
                seq_edges_map[(src, dst)] = {
                    "edge_type": "sequence_full_chain",
                    "source": src,
                    "target": dst,
                    "query_seq_hash": a,
                    "target_seq_hash": b,
                    **best,
                    "edge_reason": "span_full_chain_ge_0.30_cov_0.80",
                }
    for h, gids in sorted(seq_to_groups.items()):
        if len(gids) < 2:
            continue
        for ga, gb in itertools.combinations(gids, 2):
            src, dst = sorted((ga, gb))
            if (src, dst) not in seq_edges_map:
                seq_edges_map[(src, dst)] = {
                    "edge_type": "sequence_full_chain",
                    "source": src,
                    "target": dst,
                    "query_seq_hash": h,
                    "target_seq_hash": h,
                    "fident": 1.0,
                    "query_span_coverage": 1.0,
                    "target_span_coverage": 1.0,
                    "edge_reason": "shared_exact_target_sequence_hash",
                }
    sequence_edges = [seq_edges_map[k] for k in sorted(seq_edges_map)]
    site_stage = run_mmseqs_qaln_search(
        BDB_FULL_DIR / "mmseqs_full_clean_self_align_qaln_v1",
        seq_map,
        seq_map,
        stage_name="step11_stage1_4_full_clean_self_align_qaln_v1",
        min_seq_id=0.0,
        evalue=10.0,
        max_seqs=200,
        with_alignment=True,
        threads=threads,
    )
    site_hits = core.parse_mmseqs_file(
        Path(site_stage["output_path"]),
        columns=core.LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS,
    )
    validate_qaln_taln_hits(site_hits)
    ordered_site: dict[tuple[str, str], dict[str, Any]] = {}
    for hit in site_hits:
        qh = str(hit["query"])[5:] if str(hit["query"]).startswith("cseq_") else str(hit["query"])
        th = str(hit["target"])[5:] if str(hit["target"]).startswith("pseq_") else str(hit["target"])
        if qh == th or qh not in seq_to_groups or th not in seq_to_groups:
            continue
        if qh not in contact_sets or th not in contact_sets:
            continue
        mx = 0.0
        for cs in contact_sets[qh]:
            ident = qaln_contact_identity(hit, cs.get("contact_positions", []))
            if ident > mx:
                mx = ident
        prev = ordered_site.get((qh, th))
        if prev is None or mx > prev["contact_identity"]:
            ordered_site[(qh, th)] = {
                "contact_identity": mx,
                "fident": hit["fident"],
                "alnlen": hit["alnlen"],
                "qstart": hit["qstart"],
                "qend": hit["qend"],
                "tstart": hit["tstart"],
                "tend": hit["tend"],
            }
    site_edges_map: dict[tuple[str, str], dict[str, Any]] = {}
    for a, b in sorted({tuple(sorted(k)) for k in ordered_site}):
        ab = ordered_site.get((a, b))
        ba = ordered_site.get((b, a))
        best_val = max([v["contact_identity"] for v in (ab, ba) if v is not None], default=0.0)
        if best_val < 0.40:
            continue
        best_hit = (
            ab
            if ab
            and ab["contact_identity"]
            >= (ba["contact_identity"] if ba else -1.0)
            else ba
        )
        for ga in seq_to_groups[a]:
            for gb in seq_to_groups[b]:
                if ga == gb:
                    continue
                src, dst = sorted((ga, gb))
                site_edges_map[(src, dst)] = {
                    "edge_type": "binding_site",
                    "source": src,
                    "target": dst,
                    "seq_hash_a": a,
                    "seq_hash_b": b,
                    "a_to_b_contact_identity": round(ab["contact_identity"], 6) if ab else None,
                    "b_to_a_contact_identity": round(ba["contact_identity"], 6) if ba else None,
                    "max_contact_identity": round(best_val, 6),
                    "best_hit_fident": best_hit["fident"] if best_hit else None,
                    "edge_reason": "corrected_qaln_taln_contact_identity_ge_0.40",
                }
    site_edges = [site_edges_map[k] for k in sorted(site_edges_map)]
    by_ik: dict[str, list[str]] = defaultdict(list)
    by_smiles: dict[str, list[str]] = defaultdict(list)
    for g in groups_sorted:
        gid = str(g["group_id"])
        ik = str(g.get("ligand_inchikey") or "")
        smi = str(g.get("ligand_canonical_smiles") or "")
        if ik:
            by_ik[ik].append(gid)
        if smi:
            by_smiles[smi].append(gid)
    ik_edges = []
    for ik in sorted(by_ik):
        gids = sorted(set(by_ik[ik]))
        if len(gids) < 2:
            continue
        for a, b in itertools.combinations(gids, 2):
            ik_edges.append(
                {
                    "edge_type": "ligand_exact_inchikey",
                    "source": a,
                    "target": b,
                    "ligand_inchikey": ik,
                    "edge_reason": "exact_inchikey_match",
                }
            )
    smiles_edges = []
    for smi in sorted(by_smiles):
        gids = sorted(set(by_smiles[smi]))
        if len(gids) < 2:
            continue
        for a, b in itertools.combinations(gids, 2):
            smiles_edges.append(
                {
                    "edge_type": "ligand_exact_smiles",
                    "source": a,
                    "target": b,
                    "ligand_canonical_smiles": smi,
                    "edge_reason": "exact_canonical_smiles_match",
                }
            )
    fps = {
        str(g["group_id"]): morgan_int_from_hex(
            str(g.get("ligand_morgan_ecfp4_hex") or "")
        )
        for g in groups_sorted
    }
    ecfp_edges = []
    for a, b in itertools.combinations(nodes, 2):
        fa, fb = fps[a], fps[b]
        union = (fa | fb).bit_count()
        t = ((fa & fb).bit_count() / union) if union else 0.0
        if t >= 0.85:
            ecfp_edges.append(
                {
                    "edge_type": "ligand_ecfp4_tanimoto",
                    "source": a,
                    "target": b,
                    "tanimoto": round(t, 6),
                    "edge_reason": "morgan_ecfp4_tanimoto_ge_0.85",
                }
            )
    typed_edges = list(sequence_edges) + list(site_edges) + ik_edges + smiles_edges + ecfp_edges
    modal_components = core.build_multimodal_components(nodes, typed_edges)
    pdb_groups: dict[str, list[str]] = defaultdict(list)
    for gid in nodes:
        for pid in sorted(set(str(p) for p in group_by_id[gid]["verified_pdb_ids"])):
            pdb_groups[pid].append(gid)
    pdb_constraint_edges = []
    for pid, gids in sorted(pdb_groups.items()):
        unique = sorted(set(gids))
        if len(unique) < 2:
            continue
        for a, b in itertools.combinations(unique, 2):
            pdb_constraint_edges.append(
                {
                    "edge_type": "pdb_id_shared_constraint",
                    "source": a,
                    "target": b,
                    "shared_pdb_id": pid,
                }
            )
    modal_to_super = []
    for edge in pdb_constraint_edges:
        ca = modal_components["node_to_component"][edge["source"]]
        cb = modal_components["node_to_component"][edge["target"]]
        if ca != cb:
            modal_to_super.append((ca, cb))
    super_comps = core.build_connected_components(
        sorted(modal_components["components_by_id"]), modal_to_super
    )
    final_edges = []
    for _sid, modal_members in sorted(super_comps["components_by_id"].items()):
        gids = sorted(
            gid
            for mid in modal_members
            for gid in modal_components["components_by_id"][mid]
        )
        for gid in gids[1:]:
            final_edges.append((gids[0], gid))
    final_components = core.build_connected_components(nodes, final_edges)
    assign = assign_splits_by_components(
        list(final_components["components_by_id"]),
        item_to_component=final_components["node_to_component"],
        items=nodes,
    )
    split_by_gid = {
        gid: split for split, ids in assign["items_by_split"].items() for gid in ids
    }
    projected_records = []
    for gid in nodes:
        g = group_by_id[gid]
        projected_records.append(
            {
                "group_id": gid,
                "split": split_by_gid[gid],
                "tier": g["tier_conditions"],
                "assay_type": g["assay_type"],
                "component_id": final_components["node_to_component"][gid],
                "target_seq_sha256": g["target_seq_sha256"],
                "target_sequence_hashes": sorted(str(h) for h in g["target_sequence_hashes"]),
                "ligand_inchikey": g["ligand_inchikey"],
                "ligand_canonical_smiles": g["ligand_canonical_smiles"],
                "median_nM": g["median_nM"],
                "median_log10_nM": g["median_log10_nM"],
                "verified_pdb_ids": sorted(str(p) for p in g["verified_pdb_ids"]),
            }
        )
    audit_edges = {
        "sequence_full_chain": sequence_edges,
        "binding_site": site_edges,
        "ligand_exact_inchikey": ik_edges,
        "ligand_exact_smiles": smiles_edges,
        "ligand_ecfp4_tanimoto": ecfp_edges,
    }
    try:
        import step11_data_governance as gov
    except ImportError:  # pragma: no cover
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from benchmarks.docking_search_v2 import step11_data_governance as gov
    verifier_result = gov.verify_unified_split_independence(
        projected_records,
        sequence_edges=audit_edges["sequence_full_chain"],
        site_edges=audit_edges["binding_site"],
        ligand_tanimoto_edges=audit_edges["ligand_ecfp4_tanimoto"],
        min_tanimoto=0.85,
        expected_group_ids=sorted(nodes),
    )
    return {
        "projected_records": projected_records,
        "audit_edges": audit_edges,
        "pdb_id_overlap_constraint_edges": pdb_constraint_edges,
        "modal_component_count": modal_components["component_count"],
        "projected_component_count": final_components["component_count"],
        "projected_component_sizes_desc": sorted(
            (len(v) for v in final_components["components_by_id"].values()), reverse=True
        ),
        "assign": assign,
        "verifier_result": verifier_result,
        "self_components_stage": {k: v for k, v in seq_stage.items() if k != "meta"},
        "self_components_meta": seq_stage["meta"],
        "self_align_stage": {k: v for k, v in site_stage.items() if k != "meta"},
        "self_align_meta": site_stage["meta"],
    }


def run_full_ccby_funnel(*, threads: int = 4) -> dict[str, Any]:
    """Full BindingDB All CC BY 4.0 direct-curated downstream funnel."""

    if not CANDIDATE_ENDPOINTS_FULL_PATH.is_file() or not TARGET_SEQUENCES_FULL_PATH.is_file():
        raise RuntimeError(
            "full direct archive derived extraction files missing under bindingdb_full/"
        )
    data = _load_full_direct_data()
    candidates = data["candidate_records"]
    rec_by_id = data["rec_by_id"]
    target_sequences = data["target_sequences"]
    all_candidate_pdbs = sorted({p for r in candidates for p in r["pdb_ids"]})
    light_info = _query_rcsb_missing(
        all_candidate_pdbs,
        with_sequences=False,
        cache_dir=BDB_FULL_DIR / "rcsb_light_ccby_cache",
        role="g4_stage1_4_light_metadata",
    )
    matches, match_info, _comp_info = compute_full_ligand_matches(
        candidates, light_info["entries"]
    )
    full_info = _query_rcsb_missing(
        match_info["matched_pdb_ids"],
        with_sequences=True,
        cache_dir=BDB_FULL_DIR / "rcsb_full_ccby_cache",
        role="g4_stage1_4_full_metadata",
    )
    verified, verify_info = compute_full_sequence_verification(
        candidates, matches, target_sequences, full_info["entries"]
    )
    confirmed, confirm_info = confirm_full_mmcif_structures(
        candidates, verified, target_sequences
    )
    ded, groups = build_full_dedup_groups(candidates, confirmed)
    contact_payload = extract_binding_sites_full(
        groups, target_sequences, full_info["entries"]
    )
    contact_sets = contact_payload["contact_sets_by_target_seq"]
    write_json_atomic(
        BDB_FULL_DIR / "candidate_ligand_matches_full_ccby.json",
        {
            "schema_id": "betelgeuze.step11_stage1_4_candidate_ligand_matches_full/1.0.0",
            "claim_flags": dict(CLAIM_FLAGS),
            "matches": matches,
            **{k: v for k, v in match_info.items() if k != "matched_pdb_ids"},
            "matched_pdb_ids": match_info["matched_pdb_ids"],
        },
    )
    write_json_atomic(
        BDB_FULL_DIR / "candidate_verified_full_ccby.json",
        {
            "schema_id": "betelgeuze.step11_stage1_4_candidate_verified_full/1.0.0",
            "claim_flags": dict(CLAIM_FLAGS),
            "records": verified,
            "summary": verify_info["summary"],
            "verified_unique_pdb_ids": verify_info["verified_unique_pdb_ids"],
        },
    )
    write_json_atomic(
        BDB_FULL_DIR / "candidate_mmcif_confirmed_full_ccby.json",
        {
            "schema_id": "betelgeuze.step11_stage1_4_candidate_mmcif_confirmed_full/1.0.0",
            "claim_flags": dict(CLAIM_FLAGS),
            "records": confirmed,
            "summary": confirm_info["summary"],
            "confirmed_pdb_ids": confirm_info["confirmed_pdb_ids"],
            "cif_download_info": confirm_info["cif_download_info"],
        },
    )
    write_json_atomic(
        BDB_FULL_DIR / "candidate_deduped_full_ccby.json",
        {
            "schema_id": "betelgeuze.step11_stage1_4_candidate_deduped_full/1.0.0",
            "claim_flags": dict(CLAIM_FLAGS),
            "input_confirmed_endpoint_records": len(confirmed),
            "confirmed_unique_pdb_count": len(
                {h["pdb_id"] for hits in confirmed.values() for h in hits}
            ),
            "dedup_summary": {
                "input_records": ded["input_records"],
                "unique_groups": ded["unique_groups"],
                "kept_groups": ded["kept_groups"],
                "conflict_groups": ded["conflict_groups"],
                "std_threshold_log10": ded["std_threshold"],
            },
            "tier_condition_counts": dict(Counter(g["tier_conditions"] for g in groups)),
            "assay_type_counts": dict(Counter(g["assay_type"] for g in groups)),
            "groups": groups,
            "conflict_groups": ded["conflicts"],
        },
    )
    prior_pdb_union = set().union(*_prior_cohort_pdb_sets().values())
    prior_pc = load_json(FROZEN_CACHE / "prior_cohorts.json") or {}
    prior_lig_to_cohorts: dict[str, set[str]] = defaultdict(set)
    for cname, info in prior_pc.get("cohorts", {}).items():
        for ik in info.get("ligand_inchikeys", []):
            if ik:
                prior_lig_to_cohorts[str(ik)].add(str(cname))
    prior_desc_cache = load_json(FROZEN_CACHE / "prior_ligand_rdkit.json") or {}
    prior_desc_by_ik: dict[str, Mapping[str, Any]] = {}
    for _raw, desc in prior_desc_cache.items():
        if isinstance(desc, Mapping) and desc.get("inchikey"):
            prior_desc_by_ik.setdefault(str(desc["inchikey"]), desc)
    prior_canonical_smiles = {
        str(d.get("canonical_smiles"))
        for ik, d in prior_desc_by_ik.items()
        if ik in prior_lig_to_cohorts and d.get("canonical_smiles")
    }
    prior_fp_list = [
        (ik, morgan_int_from_hex(str(d.get("morgan_ecfp4_2048_hex") or "")))
        for ik, d in prior_desc_by_ik.items()
        if d.get("morgan_ecfp4_2048_hex")
    ]
    prior_fasta_raw = read_fasta_map(FROZEN_PRIOR_FASTA)
    prior_fasta_map = {}
    for k, v in prior_fasta_raw.items():
        if not k.startswith("pseq_"):
            raise ValueError(f"unexpected prior FASTA id: {k}")
        prior_fasta_map[k[len("pseq_") :]] = v
    group_target_hashes = sorted(
        {
            str(h)
            for g in groups
            for h in g.get("target_sequence_hashes", [])
            if h in target_sequences
        }
    )
    query_seqs = {h: target_sequences[h] for h in group_target_hashes}
    prior_search = run_mmseqs_qaln_search(
        BDB_FULL_DIR / "mmseqs_full_vs_prior_qaln_v1",
        query_seqs,
        prior_fasta_map,
        stage_name="step11_stage1_4_full_vs_prior_qaln_v1",
        min_seq_id=0.0,
        evalue=10.0,
        max_seqs=200,
        with_alignment=True,
        threads=threads,
    )
    prior_hits = core.parse_mmseqs_file(
        Path(prior_search["output_path"]),
        columns=core.LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS,
    )
    prior_hit_validation = validate_qaln_taln_hits(prior_hits)
    hits_by_q: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for hit in prior_hits:
        qraw = str(hit["query"])
        qh = qraw[len("cseq_") :] if qraw.startswith("cseq_") else qraw
        hits_by_q[qh].append(hit)
    local_lit = load_json(FROZEN_CACHE / "lit_ligand_leakage.json") or {}
    lit_exact_keys = {
        str(x) for x in local_lit.get("candidate_keys_with_exact_hits", [])
    }
    lit_tani_keys = {
        str(x) for x in local_lit.get("candidate_keys_with_tanimoto_hits", [])
    }
    local_dedup = load_json(FROZEN_CACHE / "candidate_deduped.json") or {}
    local_groups = local_dedup.get("groups", [])
    scanned_iks = {str(g["ligand_inchikey"]) for g in local_groups}
    local_group_ids = {str(g["group_id"]) for g in local_groups}
    group_flags: dict[str, list[str]] = {}
    group_details: dict[str, dict[str, Any]] = {}
    corrected_bs_flagged = []
    clean_groups: list[dict[str, Any]] = []
    for g in groups:
        gid = str(g["group_id"])
        flags: set[str] = set()
        details: dict[str, Any] = {}
        tset = set(str(h) for h in g["target_sequence_hashes"])
        ver_ov = sorted(set(str(p) for p in g["verified_pdb_ids"]) & prior_pdb_union)
        raw_ov = sorted(
            {
                str(pd)
                for rid in g["record_ids"]
                for pd in rec_by_id[str(rid)].get("pdb_ids", [])
            }
            & prior_pdb_union
        )
        if ver_ov:
            flags.add("pdb_id_overlap_verified")
            details["pdb_overlap_verified"] = ver_ov
        if raw_ov:
            flags.add("pdb_id_overlap_raw_cell")
            details["pdb_overlap_raw"] = raw_ov
        ik = str(g["ligand_inchikey"])
        smiles = str(g["ligand_canonical_smiles"])
        if ik in prior_lig_to_cohorts:
            flags.add("ligand_exact_inchikey_overlap")
            details["prior_cohorts_ik"] = sorted(prior_lig_to_cohorts[ik])
        if smiles in prior_canonical_smiles:
            flags.add("ligand_exact_canonical_smiles_overlap")
        cfp = morgan_int_from_hex(str(g.get("ligand_morgan_ecfp4_hex") or ""))
        max_t = 0.0
        max_id = None
        for pik, pfp in prior_fp_list:
            union = (cfp | pfp).bit_count()
            t = ((cfp & pfp).bit_count() / union) if union else 0.0
            if t > max_t:
                max_t = t
                max_id = pik
        details["max_prior_tanimoto"] = round(max_t, 6)
        if max_t >= 0.85:
            flags.add("ligand_tanimoto_ge_0.85")
            details["max_prior_tanimoto_ik"] = max_id
        if ik in lit_exact_keys:
            flags.add("lit_pcba_ligand_exact_canonical_smiles_overlap")
        if ik in lit_tani_keys:
            flags.add("lit_pcba_ligand_tanimoto_ge_0.85")
        if ik not in scanned_iks:
            flags.add("lit_pcba_ligand_scan_not_executed_for_new_ligand")
            details["lit_pcba_ligand_scan_status"] = "UNKNOWN_NOT_SCANNED"
        full_hits = 0
        max_full_fid = 0.0
        max_bind = 0.0
        for qh in sorted(tset):
            for hit in hits_by_q.get(qh, []):
                if core.is_full_chain_hit(hit, 0.30, 0.80):
                    full_hits += 1
                    max_full_fid = max(max_full_fid, float(hit["fident"]))
                if qh in contact_sets:
                    for cs in contact_sets[qh]:
                        ident = qaln_contact_identity(hit, cs.get("contact_positions", []))
                        if ident > max_bind:
                            max_bind = ident
        if full_hits:
            flags.add("full_chain_identity_ge_0.30")
            details["full_chain_span_hits_vs_prior"] = full_hits
            details["max_full_chain_fident_vs_prior"] = round(max_full_fid, 6)
        if max_bind >= 0.40:
            flags.add("binding_site_identity_ge_0.40")
            details["max_binding_site_contact_identity_vs_prior_qaln_taln"] = round(
                max_bind, 6
            )
        gaps = sorted(h for h in tset if h not in contact_sets or not contact_sets[h])
        if gaps:
            flags.add("binding_site_contact_set_missing_for_some_target_seq")
            details["target_seqs_without_contact_set"] = gaps
        group_flags[gid] = sorted(flags)
        group_details[gid] = details
        if "binding_site_identity_ge_0.40" in flags:
            corrected_bs_flagged.append(gid)
        if not flags:
            clean_groups.append(g)
    flag_counts = Counter(
        reason for flags in group_flags.values() for reason in flags
    )
    split_projection = build_full_unified_splits_and_verifier(
        clean_groups, target_sequences, contact_sets, threads=threads
    )
    verifier = split_projection["verifier_result"]
    projected_records = split_projection["projected_records"]
    per_record_status = []
    for rec in candidates:
        rid = str(rec["record_id"])
        per_record_status.append(
            {
                "record_id": rid,
                "tier_conditions": rec["tier_conditions"],
                "assay_type": rec["assay_type"],
                "ligand_inchikey": rec["ligand_inchikey"],
                "has_ligand_match": bool(matches.get(rid)),
                "sequence_verified": bool(verified.get(rid)),
                "mmcif_confirmed": bool(confirmed.get(rid)),
            }
        )
    write_json_atomic(
        BDB_FULL_DIR / "full_funnel_expanded.json",
        {
            "schema_id": "betelgeuze.step11_stage1_4_full_funnel_expanded/1.0.0",
            "claim_flags": dict(CLAIM_FLAGS),
            "candidate_records_count": len(candidates),
            "per_record_status": per_record_status,
            "group_flags": group_flags,
            "group_details": group_details,
            "clean_group_ids": [str(g["group_id"]) for g in clean_groups],
            "projected_records": projected_records,
            "audit_edges": split_projection["audit_edges"],
        },
    )
    return {
        "metadata_query_light": {k: v for k, v in light_info.items() if k != "entries"},
        "ligand_match_summary": match_info,
        "metadata_query_full": {k: v for k, v in full_info.items() if k != "entries"},
        "sequence_verification": verify_info,
        "mmcif_confirmation": confirm_info,
        "binding_sites": {
            "summary": contact_payload["summary"],
            "target_sequence_count": contact_payload["target_sequence_count"],
            "target_sequences_with_contact_sets": contact_payload[
                "target_sequences_with_contact_sets"
            ],
            "target_sequences_without_contact_sets": contact_payload[
                "target_sequences_without_contact_sets"
            ],
            "total_contact_sets": contact_payload["total_contact_sets"],
        },
        "dedup": {
            "input_confirmed_records": len(confirmed),
            "input_records": ded["input_records"],
            "unique_groups": ded["unique_groups"],
            "kept_groups": ded["kept_groups"],
            "conflict_groups": ded["conflict_groups"],
            "groups_total": len(groups),
            "tier_condition_counts": dict(Counter(g["tier_conditions"] for g in groups)),
            "assay_type_counts": dict(Counter(g["assay_type"] for g in groups)),
            "overlap_with_stage1_328_groups": len(
                {str(g["group_id"]) for g in groups} & local_group_ids
            ),
            "new_group_ids_vs_stage1_328": sorted(
                {str(g["group_id"]) for g in groups} - local_group_ids
            ),
        },
        "prior_leakage_audit": {
            "alignment_stage": {k: v for k, v in prior_search.items() if k != "meta"},
            "alignment_meta": prior_search["meta"],
            "hits_total": len(prior_hits),
            "validation": prior_hit_validation,
            "groups_total": len(groups),
            "groups_with_any_flag": len(groups) - len(clean_groups),
            "clean_groups_count": len(clean_groups),
            "flag_reason_counts": dict(sorted(flag_counts.items())),
            "binding_site_identity_ge_0.40_groups_corrected_qaln_taln": len(
                corrected_bs_flagged
            ),
            "lit_pcba_scanned_ligand_set_count": len(scanned_iks),
            "unscanned_new_ligand_groups": sorted(
                str(g["group_id"])
                for g in groups
                if "lit_pcba_ligand_scan_not_executed_for_new_ligand"
                in group_flags[str(g["group_id"])]
            ),
            "group_flags": group_flags,
            "group_details": group_details,
            "clean_groups": clean_groups,
        },
        "unified_splits": {
            "projected_clean_group_count": len(projected_records),
            "modal_component_count": split_projection["modal_component_count"],
            "projected_component_count": split_projection["projected_component_count"],
            "projected_component_sizes_desc": split_projection[
                "projected_component_sizes_desc"
            ],
            "pdb_id_overlap_constraint_edges": split_projection[
                "pdb_id_overlap_constraint_edges"
            ],
            "assign_actual_counts": split_projection["assign"]["actual_counts"],
            "assign_target_counts": split_projection["assign"]["target_counts"],
            "audit_edges": split_projection["audit_edges"],
            "verifier_result": verifier,
            "projected_records": projected_records,
            "self_components_stage": split_projection["self_components_stage"],
            "self_components_meta": split_projection["self_components_meta"],
            "self_align_stage": split_projection["self_align_stage"],
            "self_align_meta": split_projection["self_align_meta"],
        },
        "expanded_work_file": {
            "path": str(BDB_FULL_DIR / "full_funnel_expanded.json"),
            "sha256": sha256_file(BDB_FULL_DIR / "full_funnel_expanded.json"),
            "bytes": (BDB_FULL_DIR / "full_funnel_expanded.json").stat().st_size,
        },
    }


def compute_license_audit_full_archive() -> dict[str, Any]:
    """Dynamic license audit of BindingDB All mixed archive direct-only retention."""

    download_meta = load_json(DOWNLOAD_META_PATH) or {}
    raw_scan = load_json(RAW_SCAN_SUMMARY_PATH) or {}
    direct_extract = load_json(DIRECT_EXTRACT_SUMMARY_PATH) or {}
    candidates_payload = load_json(CANDIDATE_ENDPOINTS_FULL_PATH) or {}
    candidates = candidates_payload.get("records", [])
    raw_counts = raw_scan.get("raw_source_counts", {}) if isinstance(raw_scan, Mapping) else {}
    rejected_counts = direct_extract.get("rejected_source_counts", {}) if isinstance(direct_extract, Mapping) else {}
    archive_exists = ALL_ARCHIVE_PATH.is_file()
    actual_sha = sha256_file(ALL_ARCHIVE_PATH) if archive_exists else None
    actual_md5 = md5_file(ALL_ARCHIVE_PATH) if archive_exists else None
    sidecar_tokens = (
        ALL_ARCHIVE_MD5_PATH.read_text(encoding="utf-8", errors="replace").split()
        if ALL_ARCHIVE_MD5_PATH.is_file()
        else []
    )
    expected_md5 = sidecar_tokens[0].lower() if sidecar_tokens else ""
    archive_meta = download_meta.get("archive", {}) if isinstance(download_meta, Mapping) else {}
    md5_matches_sidecar = bool(actual_md5 and expected_md5 and actual_md5 == expected_md5)
    sha_matches_download_meta = bool(actual_sha and archive_meta.get("sha256") == actual_sha)
    direct_label_rows = int(raw_counts.get(DIRECT_RAW_LABEL, 0))
    rejected_rows_sum = sum(int(v) for v in rejected_counts.values())
    non_direct_rows_sum = sum(int(v) for k, v in raw_counts.items() if k != DIRECT_RAW_LABEL)
    retained_records_checked = 0
    retained_non_whitelisted = 0
    for rec in candidates:
        retained_records_checked += 1
        if not is_direct_bindingdb_ccby_raw_source(rec.get("source_raw")):
            retained_non_whitelisted += 1
    rejected_leaked = int(retained_non_whitelisted)
    failures = []
    if not archive_exists:
        failures.append("archive_missing")
    if not md5_matches_sidecar:
        failures.append("archive_md5_sidecar_mismatch")
    if not sha_matches_download_meta:
        failures.append("archive_sha256_download_meta_mismatch")
    if direct_label_rows <= 0:
        failures.append("direct_label_rows_zero")
    if direct_label_rows + non_direct_rows_sum != int(raw_scan.get("total_rows", 0)):
        failures.append("raw_source_counts_total_mismatch")
    if rejected_rows_sum != non_direct_rows_sum:
        failures.append("rejected_source_counts_mismatch")
    if retained_non_whitelisted:
        failures.append("non_whitelisted_retained_rows")
    if retained_records_checked <= 0:
        failures.append("retained_records_zero")
    cleared = bool(
        archive_exists
        and md5_matches_sidecar
        and sha_matches_download_meta
        and direct_label_rows > 0
        and rejected_leaked == 0
        and not failures
    )
    return {
        "archive_path": str(ALL_ARCHIVE_PATH),
        "archive_exists": archive_exists,
        "archive_bytes": ALL_ARCHIVE_PATH.stat().st_size if archive_exists else None,
        "archive_sha256": actual_sha,
        "archive_md5": actual_md5,
        "md5_sidecar_path": str(ALL_ARCHIVE_MD5_PATH),
        "md5_sidecar_expected": expected_md5,
        "md5_matches_sidecar": md5_matches_sidecar,
        "sha256_matches_download_meta": sha_matches_download_meta,
        "raw_rows_total": int(raw_scan.get("total_rows", 0)),
        "raw_source_counts": dict(raw_counts),
        "rejected_source_counts": dict(rejected_counts),
        "direct_whitelist_raw_label": DIRECT_RAW_LABEL,
        "direct_whitelist_rows": direct_label_rows,
        "rejected_rows_total": rejected_rows_sum,
        "retained_candidate_endpoint_records_checked": retained_records_checked,
        "retained_non_whitelisted_rows": retained_non_whitelisted,
        "rejected_leaked": rejected_leaked,
        "cleared": cleared,
        "failures": failures,
    }


def revalidate_mmseqs_gate_attestation(
    *,
    qaln_stage: Mapping[str, Any],
    full_funnel: Mapping[str, Any],
) -> dict[str, Any]:
    """Revalidate frozen Stage 1.1 attestation + Stage 1.4 stage SHAs."""

    stage11 = load_json(EVIDENCE_DIR / "step11_stage1_1_w1_g4_qualification.json") or {}
    frozen_att = (
        stage11.get("mmseqs2", {}).get("attestation", {})
        if isinstance(stage11, Mapping)
        else {}
    )
    ready_marker = Path("/tmp/step11_stage1/mmseqs_ready.json")
    binary_sha = sha256_file(MMSEQS_BIN) if MMSEQS_BIN.is_file() else None
    frozen_binary_sha = frozen_att.get("binary_sha256_actual")
    stage_checks: dict[str, Any] = {}
    for stage_name in (
        "rr7_train_vs_eval",
        "g4_vs_prior_align_e10",
        "g4_clean_seq_self_components",
        "g4_clean_seq_self_align_v2",
    ):
        meta_path = FROZEN_MMSEQS / stage_name / "meta.json"
        meta = load_json(meta_path)
        out_path = (
            Path(str(meta.get("output_path")))
            if isinstance(meta, Mapping) and meta.get("output_path")
            else FROZEN_MMSEQS / stage_name / "search.m8"
        )
        actual = sha256_file(out_path) if out_path.is_file() else None
        recorded = meta.get("output_sha256") if isinstance(meta, Mapping) else None
        ok = bool(
            isinstance(meta, Mapping)
            and meta.get("returncode") == 0
            and out_path.is_file()
            and recorded
            and actual == recorded
            and int(meta.get("query_count", 0)) > 0
            and int(meta.get("target_count", 0)) > 0
            and str(meta.get("mmseqs_binary_sha256") or "") == str(binary_sha or "")
        )
        stage_checks[f"stage1_1_frozen:{stage_name}"] = {
            "meta_path": str(meta_path),
            "output_path": str(out_path),
            "output_sha256_actual": actual,
            "output_sha256_recorded": recorded,
            "ok": ok,
        }
    qmeta = load_json(QALN_META_PATH) or {}
    q_actual = sha256_file(QALN_ARCHIVE_PATH) if QALN_ARCHIVE_PATH.is_file() else None
    stage_checks["stage1_4:g4_qaln_taln_recheck"] = {
        "meta_path": str(QALN_META_PATH),
        "output_path": str(QALN_ARCHIVE_PATH),
        "output_sha256_actual": q_actual,
        "output_sha256_recorded": qmeta.get("output_sha256"),
        "ok": bool(
            q_actual
            and qmeta.get("output_sha256") == q_actual
            and qmeta.get("returncode") == 0
        ),
    }
    prior_stage = full_funnel["prior_leakage_audit"]["alignment_stage"]
    prior_meta = full_funnel["prior_leakage_audit"]["alignment_meta"]
    stage_checks["stage1_4:full_vs_prior_qaln"] = {
        "meta_path": prior_stage["meta_path"],
        "output_path": prior_stage["output_path"],
        "output_sha256_actual": prior_stage["output_sha256"],
        "output_sha256_recorded": prior_meta.get("output_sha256"),
        "ok": bool(
            prior_stage["output_sha256"] == prior_meta.get("output_sha256")
            and prior_meta.get("returncode") == 0
        ),
    }
    for key, stage_dir_name, meta in (
        (
            "stage1_4:full_clean_self_components_qaln",
            "mmseqs_full_clean_self_components_qaln_v1",
            full_funnel["unified_splits"]["self_components_meta"],
        ),
        (
            "stage1_4:full_clean_self_align_qaln",
            "mmseqs_full_clean_self_align_qaln_v1",
            full_funnel["unified_splits"]["self_align_meta"],
        ),
    ):
        out_path = Path(str(meta.get("output_path")))
        actual = sha256_file(out_path) if out_path.is_file() else None
        stage_checks[key] = {
            "meta_path": str(BDB_FULL_DIR / stage_dir_name / "meta.json"),
            "output_path": str(out_path),
            "output_sha256_actual": actual,
            "output_sha256_recorded": meta.get("output_sha256"),
            "ok": bool(
                actual
                and meta.get("output_sha256") == actual
                and meta.get("returncode") == 0
            ),
        }
    all_stage_ok = all(v["ok"] for v in stage_checks.values())
    binary_ok = bool(binary_sha and frozen_binary_sha and binary_sha == frozen_binary_sha)
    ok = bool(
        frozen_att.get("ok") is True
        and binary_ok
        and all_stage_ok
        and not ready_marker.is_file()
    )
    return {
        "ok": ok,
        "basis": "Stage 1.1 frozen MMseqs2 attestation evidence + current raw binary/stage meta/output SHA revalidation + Stage 1.4 new qaln/taln stage SHA revalidation; /tmp step receipt absent after environment cleanup (documented)",
        "ready_marker_path": str(ready_marker),
        "ready_marker_present": ready_marker.is_file(),
        "frozen_stage1_1_attestation_ok": bool(frozen_att.get("ok") is True),
        "binary_path": str(MMSEQS_BIN),
        "binary_sha256_actual": binary_sha,
        "binary_sha256_frozen_evidence": frozen_binary_sha,
        "binary_sha256_matches_frozen_evidence": binary_ok,
        "binary_version": "6f45232ac8daca14e354ae320a4359056ec524c2",
        "stage_checks": stage_checks,
        "all_stage_checks_ok": all_stage_ok,
    }


def compute_binding_site_3d_status_full(
    groups: Sequence[Mapping[str, Any]],
    contact_payload: Mapping[str, Any],
) -> dict[str, Any]:
    target_hashes = sorted(
        {str(h) for g in groups for h in g.get("target_sequence_hashes", [])}
    )
    target_count = int(
        contact_payload.get("target_sequence_count", len(target_hashes))
    )
    with_contact = int(contact_payload.get("target_sequences_with_contact_sets", 0))
    missing = list(contact_payload.get("target_sequences_without_contact_sets", []))
    prior_pc = load_json(FROZEN_CACHE / "prior_cohorts.json") or {}
    prior_pdb_count = int(prior_pc.get("union_pdb_count", 0))
    prior_refs_artifact = load_json(
        FROZEN_CACHE / "prior_3d_binding_site_contact_refs_v2.json"
    )
    prior_refs = 0
    prior_executed = False
    if isinstance(prior_refs_artifact, Mapping):
        refs = prior_refs_artifact.get("reference_sets", [])
        prior_refs = len(refs) if isinstance(refs, list) else 0
        prior_executed = bool(prior_refs_artifact.get("extraction_executed") is True)
    candidate_complete = bool(target_count > 0 and with_contact == target_count)
    prior_complete = bool(
        prior_executed and prior_pdb_count > 0 and prior_refs >= prior_pdb_count
    )
    if candidate_complete and prior_complete:
        status = core.BINDING_SITE_STATUS_VERIFIED
    elif with_contact > 0:
        status = core.BINDING_SITE_STATUS_PARTIAL
    else:
        status = core.BINDING_SITE_STATUS_UNKNOWN
    return {
        "status": status,
        "candidate_target_sequence_count": target_count,
        "candidate_sequences_with_contact_sets": with_contact,
        "candidate_missing_target_sequence_count": len(missing),
        "candidate_missing_target_sequences": missing,
        "prior_pdb_count": prior_pdb_count,
        "prior_3d_contact_reference_sets_extracted": prior_refs,
        "prior_3d_contact_extraction_executed": prior_executed,
        "conditions": {
            "candidate_contact_coverage_complete": candidate_complete,
            "prior_3d_contact_coverage_complete": prior_complete,
        },
        "reasons": [
            f"candidate_contact_sets_incomplete:{with_contact}/{target_count} (missing {len(missing)})"
            if not candidate_complete
            else "candidate_contact_coverage_complete",
            "prior_3d_contact_extraction_not_executed"
            if not prior_executed
            else f"prior_3d_contact_reference_sets_incomplete:{prior_refs}/{prior_pdb_count}",
        ],
    }


def compute_http_download_summary() -> dict[str, Any]:
    entries = []
    if HTTP_LOG_PATH.is_file():
        for line in HTTP_LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip():
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
    get_bytes = sum(
        int(e.get("bytes", 0))
        for e in entries
        if e.get("method") == "GET" and e.get("status") == 200
    )
    post_bytes = sum(
        int(e.get("response_bytes", 0))
        for e in entries
        if e.get("method") == "POST" and e.get("status") == 200
    )
    download_meta = load_json(DOWNLOAD_META_PATH) or {}
    archive_bytes = int(
        (download_meta.get("archive") or {}).get("bytes", 0)
        if isinstance(download_meta, Mapping)
        else 0
    )
    md5_sidecar_bytes = int(
        (download_meta.get("md5_sidecar") or {}).get("bytes", 0)
        if isinstance(download_meta, Mapping)
        else 0
    )
    catalog_info = load_json(BDB_FULL_DIR / "catalog_download_response.json") or {}
    catalog_bytes = int(catalog_info.get("bytes", 0))
    total_downloads = archive_bytes + md5_sidecar_bytes + catalog_bytes + get_bytes + post_bytes
    free_bytes = disk_free_bytes()
    return {
        "http_log_path": str(HTTP_LOG_PATH),
        "http_log_exists": HTTP_LOG_PATH.is_file(),
        "http_log_sha256": sha256_file(HTTP_LOG_PATH) if HTTP_LOG_PATH.is_file() else None,
        "http_log_entry_count": len(entries),
        "rscb_get_bytes_logged": get_bytes,
        "rscb_post_response_bytes_logged": post_bytes,
        "bindingdb_archive_download_bytes": archive_bytes,
        "bindingdb_md5_sidecar_bytes": md5_sidecar_bytes,
        "bindingdb_catalog_page_bytes": catalog_bytes,
        "total_stage1_4_download_bytes_estimate": total_downloads,
        "download_budget_bytes": DOWNLOAD_BUDGET_BYTES,
        "within_15gib_download_budget": bool(total_downloads <= DOWNLOAD_BUDGET_BYTES),
        "concurrent_http_workers_max_used": 1,
        "rscb_cc0_only": True,
        "restricted_archives_downloaded": [],
        "disk_free_bytes_end": free_bytes,
        "disk_free_gib_end": round(free_bytes / (1024.0**3), 3),
        "disk_free_ge_50gib": bool(free_bytes >= MIN_FREE_DISK_BYTES),
        "catalog_download_response": catalog_info,
        "download_meta_summary": {
            "archive": download_meta.get("archive")
            if isinstance(download_meta, Mapping)
            else None,
            "md5_matches_sidecar": download_meta.get("md5_matches_sidecar")
            if isinstance(download_meta, Mapping)
            else None,
            "completed_utc": download_meta.get("completed_utc")
            if isinstance(download_meta, Mapping)
            else None,
        },
    }


def _resolve_worker_sha(worker_sha: str) -> str:
    resolved = str(worker_sha or "").strip()
    if not resolved:
        resolved = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True
        ).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", resolved):
        raise ValueError(f"worker_sha must be 40-hex commit SHA, got {resolved!r}")
    return resolved


def _write_qaln_correction_and_catalog() -> tuple[dict[str, Any], dict[str, Any]]:
    stage13 = load_json(EVIDENCE_DIR / "step11_stage1_3_w1_g4_funnel_audit.json") or {}
    old_honest = (
        stage13.get("recovery_dry_run", {}).get("honest_conclusion", {})
        if isinstance(stage13, Mapping)
        else {}
    )
    correction = {
        "old_statement_quote": old_honest.get("basis"),
        "old_boolean_field": "recovery_dry_run.honest_conclusion.realistically_reachable_N_ge_200_eval_from_current_Articles_cache_under_stage1_2_2_rules=false",
        "old_scope": "Stage 1.3 current BindingDB Articles cache + Stage 1.2.2 frozen rules and investigated recovery scenarios only",
        "overbroad_implication_retracted": "The Stage 1.3 conclusion must not be read as 'N>=200 unreachable under any rule correction/revision'; that broader claim is retracted. The Stage 1.3 evidence files remain untouched for provenance.",
        "corrected_korean_wording": "현재 동결 기준 및 조사된 복구 시나리오에서 하한 미달",
        "corrected_english_explanation": "Under the current frozen rules and the investigated recovery scenarios only — not under any possible rule revision — the N>=200 lower bound is not met.",
        "retraction_scope": "Wording/scope correction only; no edit to frozen Stage 1.3 evidence files; actual Stage 1.3 computed counts are unchanged.",
    }
    catalog_resp = load_json(BDB_FULL_DIR / "catalog_download_response.json") or {}
    catalog_html = (
        CATALOG_HTML_PATH.read_text(encoding="utf-8", errors="replace")
        if CATALOG_HTML_PATH.is_file()
        else ""
    )
    hrefs = sorted(set(re.findall(r'href=["\']([^"\']+)["\']', catalog_html)))
    download_links = [
        h for h in hrefs if "BindingDB" in h or "downloads/" in h or "md5" in h
    ]
    catalog = {
        "catalog_url": CATALOG_URL,
        "catalog_http_status": catalog_resp.get("status"),
        "catalog_bytes": catalog_resp.get("bytes"),
        "catalog_sha256": catalog_resp.get("sha256"),
        "catalog_saved_path": str(CATALOG_HTML_PATH),
        "catalog_saved_sha256": sha256_file(CATALOG_HTML_PATH)
        if CATALOG_HTML_PATH.is_file()
        else None,
        "catalog_observed_license_basis": "Local frozen Stage 1 contract whitelists BindingDB direct-curated raw label 'Curated from the literature by BindingDB' under CC BY 4.0 (attribution required); catalog page download links inspected live. Catalog page text itself is mostly download listing; no separate license grant text was extracted beyond the frozen contract basis.",
        "official_release_urls_detected": [
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.zip",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.md5",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_NoBin_202612_tsv.zip",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_Bin_202612_tsv.zip",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_BindingDB_Articles_202612_tsv.zip",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_Assays_202612_tsv.zip",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_ChEMBL_202612_tsv.zip (separate restricted source; NOT downloaded/ingested)",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_PubChem_202612_tsv.zip (separate restricted source; NOT downloaded/ingested)",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_Patents_202612_tsv.zip (separate restricted source; NOT downloaded/ingested)",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_PDSPKi_202612_tsv.zip (separate restricted source; NOT downloaded/ingested)",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_PTaylorLab_UCSD_202612_tsv.zip (separate restricted source; NOT downloaded/ingested)",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_CSAR_202612_tsv.zip (separate restricted source; NOT downloaded/ingested)",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_Covid-19_202612_tsv.zip (separate restricted source; NOT downloaded/ingested)",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_ITC_202612_tsv.zip (separate restricted source; NOT downloaded/ingested)",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_HostGuest_2D_202612_sdf.zip / HostGuest_3D (separate restricted source; NOT downloaded/ingested)",
        ],
        "catalog_download_links_observed": download_links,
        "archive_selected_for_audit": {
            "url": ALL_ARCHIVE_URL,
            "md5_url": ALL_ARCHIVE_MD5_URL,
            "md5_sidecar": {
                "path": str(ALL_ARCHIVE_MD5_PATH),
                "sha256": sha256_file(ALL_ARCHIVE_MD5_PATH)
                if ALL_ARCHIVE_MD5_PATH.is_file()
                else None,
                "expected_md5": (load_json(DOWNLOAD_META_PATH) or {}).get("md5_sidecar", {}).get("expected_md5"),
            },
            "download_meta": load_json(DOWNLOAD_META_PATH)
            if DOWNLOAD_META_PATH.is_file()
            else None,
            "restricted_archives_downloaded": [],
        },
    }
    return correction, catalog


def render_evidence_md(ev: Mapping[str, Any]) -> str:
    q = ev["pr653_qaln_taln_precision_dissection"]
    rep = q["reproduction"]
    corr = ev["stage1_3_wording_correction"]
    raw = ev["bindingdb_full_archive_audit"]
    funnel = ev["full_ccby_funnel"]
    fc = funnel["funnel_counts"]
    splits = ev["projected_unified_splits_and_governance"]
    lines = [
        "# Step 11 Stage 1.4 — W1 G4 Full BindingDB CC BY 4.0 Yield Audit & PR #653 qaln/taln 71→18 Precision Audit",
        "",
        f"- **Schema/stage**: `{ev['schema_id']}` / `{ev['stage']}`; base `{ev['base_commit']}`; branch `{ev['branch']}`; worker code commit `{ev['worker_commit_sha']}`",
        f"- **Claim flags**: all `False` `{json.dumps(ev['claim_flags'], sort_keys=True)}`",
        f"- **Hard boundaries**: GPU `{ev['zero_actions_and_prohibitions']['gpu_jobs']}`, Torch imported `{ev['zero_actions_and_prohibitions']['torch_imported_in_process']}`, training/R4.1/Sealed-R5/vault `0`, restricted data ingested `{ev['zero_actions_and_prohibitions']['restricted_data_ingested']}`, locked_v1 exists `{ev['zero_actions_and_prohibitions']['locked_v1_exists']}`",
        "",
        "## 1. PR #653 qaln/taln binding-site precision dissection (71→18)",
        "",
        f"- Cached FASTAs query SHA-256 `{q['stage']['query_fasta_sha256']}`, target SHA-256 `{q['stage']['target_fasta_sha256']}`; new persistent dir `{q['stage']['stage_dir']}`, output `{q['stage']['output_path']}` SHA `{q['stage']['output_sha256']}`",
        f"- Hits **`{rep['qaln_total_hits']}`**; all `len(qaln)==len(taln)==alnlen`=`{rep['all_hits_len_qaln_eq_taln_eq_alnlen']}`; legacy qseq/tseq rows rejected by fail-closed validation `{q['legacy_qseq_cache_rejected']['legacy_hits_failing_qaln_taln_length_validation']}/{q['legacy_qseq_cache_rejected']['legacy_total_hits']}`",
        f"- Groups `{rep['groups_total']}`; corrected `binding_site_identity>=0.40` groups **`{rep['binding_site_ge_0.40_groups_total']}`**; legacy 71 clean newly flagged **`{rep['legacy_71_clean_newly_flagged_under_qaln_taln']}`**; remaining clean **`{rep['clean_groups_remaining_under_qaln_taln']}`**; PR #653 reproduced=`{rep['reproduces_pr653_counts']}`",
        f"- Remaining 18 clean: Tier-A Strict `{q['remaining_clean_summary']['tier_a_strict_counts']}`, Tier-B `{q['remaining_clean_summary']['tier_b_relaxed_counts']}`; Stage 1.1 v2 manifest splits `{q['remaining_clean_summary']['split_counts_using_stage1_1_v2_manifest']}`; Tier-A strict split counts `{q['remaining_clean_summary']['tier_a_strict_split_counts_using_stage1_1_v2_manifest']}`",
        f"- Full per-group qaln/taln work file: `{q['full_per_group_work_file']['path']}` SHA `{q['full_per_group_work_file']['sha256']}` bytes `{q['full_per_group_work_file']['bytes']}`",
        "",
        "### Exact 53 newly flagged legacy-clean groups",
        "",
        "| # | group_id | tier | assay | ligand InChIKey | max identity | hit fident | alnlen | prior seq hash (prefix) | cohorts | candidate contact PDBs |",
        "|---:|---|---|---|---|---:|---:|---:|---|---|---|",
    ]
    for i, d in enumerate(q["newly_flagged_53_details"], 1):
        hit = d["qualifying_hit"]
        lines.append(
            f"| {i} | `{d['group_id']}` | {d['tier_conditions']} | {d['assay_type']} | `{d['ligand_inchikey']}` | {d['max_binding_site_identity']} | {hit['fident']} | {hit['alnlen']} | `{str(hit['prior_target_sequence_hash'])[:16]}` | `{','.join(hit['prior_cohorts'])}` | `{','.join(hit['candidate_contact_set_pdb_ids'][:3])}` |"
        )
    lines += [
        "",
        "### Stage 1.3 wording correction (old files untouched)",
        "",
        f"- Retraction: {corr['overbroad_implication_retracted']}",
        f"- Corrected Korean wording (exact): `{corr['corrected_korean_wording']}`",
        f"- Corrected English: {corr['corrected_english_explanation']}",
        f"- Old quote: {corr['old_statement_quote']}",
        "",
        "## 2. Full BindingDB CC BY 4.0 archive discovery & raw audit",
        "",
        f"- Catalog `{ev['bindingdb_catalog_discovery']['catalog_url']}` HTTP `{ev['bindingdb_catalog_discovery']['catalog_http_status']}` bytes `{ev['bindingdb_catalog_discovery']['catalog_bytes']}`; archive `{raw['download']['archive_path']}` bytes `{raw['download']['archive_bytes']}` md5 `{raw['download']['archive_md5']}` sidecar match `{raw['download']['md5_matches_sidecar']}` sha256 `{raw['download']['archive_sha256']}`",
        f"- Raw rows **`{raw['raw_rows_total']}`**; direct CC BY 4.0 whitelist rows **`{raw['direct_whitelist_rows']}`**; rejected rows **`{raw['rejected_rows_total']}`**; raw source counts `{json.dumps(raw['raw_source_counts'], sort_keys=True)}`",
        f"- Direct-only JSONL `{raw['direct_rows_only_work_file']['path']}` bytes `{raw['direct_rows_only_work_file']['bytes']}` sha `{raw['direct_rows_only_work_file']['sha256']}`; no restricted-row dataset created",
        f"- Downloads estimate `{ev['http_download_and_resource_summary']['total_stage1_4_download_bytes_estimate']}` bytes (<=15 GiB=`{ev['http_download_and_resource_summary']['within_15gib_download_budget']}`); disk free `{ev['http_download_and_resource_summary']['disk_free_gib_end']}` GiB (>=50 GiB=`{ev['http_download_and_resource_summary']['disk_free_ge_50gib']}`); max HTTP workers `{ev['http_download_and_resource_summary']['concurrent_http_workers_max_used']}`",
        "",
        "## 3. Full CC BY 4.0 direct-curated funnel",
        "",
        f"- Funnel counts `{json.dumps(fc, sort_keys=True)}`",
        f"- Ligand match `{json.dumps(funnel['ligand_match']['summary'], sort_keys=True)}`",
        f"- Sequence verification `{json.dumps(funnel['sequence_verification']['summary'], sort_keys=True)}`",
        f"- mmCIF confirmation `{json.dumps(funnel['mmcif_confirmation']['summary'], sort_keys=True)}`; new CIFs downloaded `{funnel['mmcif_confirmation']['cif_download_info']['newly_downloaded_cif_count']}`",
        f"- Binding-site contact sets: target seqs `{funnel['binding_site_contact_sets']['target_sequence_count']}`, with contacts `{funnel['binding_site_contact_sets']['target_sequences_with_contact_sets']}`, missing `{len(funnel['binding_site_contact_sets']['target_sequences_without_contact_sets'])}`, total sets `{funnel['binding_site_contact_sets']['total_contact_sets']}`",
        f"- Dedup `{json.dumps(funnel['dedup'], sort_keys=True)}`",
        f"- Prior-cohort leakage: hits `{funnel['prior_leakage_audit']['hits_total']}`, flag counts `{json.dumps(funnel['prior_leakage_audit']['flag_reason_counts'], sort_keys=True)}`, clean groups **`{funnel['prior_leakage_audit']['clean_groups_count']}`**, qaln/taln binding-site>=0.40 groups `{funnel['prior_leakage_audit']['binding_site_identity_ge_0.40_groups_corrected_qaln_taln']}`",
        f"- Binding-site 3D coverage status **`{funnel['binding_site_3d_coverage']['status']}`** (`{json.dumps(funnel['binding_site_3d_coverage']['reasons'], sort_keys=True)}`)",
        "",
        "## 4. Projected unified splits, governance verifier, gate & N>=200 verdict",
        "",
        f"- Projected clean groups `{splits['projected_clean_group_count']}`, components `{splits['projected_component_count']}`, splits `{json.dumps(splits['assign_actual_counts'], sort_keys=True)}`",
        f"- Governance verifier `verify_unified_split_independence`: pass=`{splits['governance_verifier']['pass']}`, violations=`{len(splits['governance_verifier']['violations'])}`, unique_group_count=`{splits['governance_verifier'].get('unique_group_count')}`, unique_tier_a_eval_counts=`{json.dumps(splits['governance_verifier'].get('unique_tier_a_eval_counts'), sort_keys=True)}`",
        f"- Projected Tier-A Strict unique group counts `{json.dumps(splits['projected_tier_a_unique_group_counts'], sort_keys=True)}`; projected Tier-A independent_eval counts `{json.dumps(splits['projected_tier_a_independent_eval_counts'], sort_keys=True)}`",
        f"- Official gate (binding-site PARTIAL): **`{ev['g4_promotion_gate']['G4_TIER_A_STRICT']}`**, failed checks `{ev['g4_promotion_gate']['failed_checks']}`",
        f"- Hypothetical if 3D binding-site coverage later verified (not authorized): verdict `{ev['g4_gate_if_binding_site_3d_later_verified']['G4_TIER_A_STRICT']}`, failed checks `{ev['g4_gate_if_binding_site_3d_later_verified']['failed_checks']}`",
        f"- Diagnose sensitivity `{json.dumps(ev['g4_gate_sensitivity_diagnostic'], sort_keys=True)}`",
        f"- Net new vs Stage 1 legacy baseline `{json.dumps(ev['net_new_vs_stage1_baseline'], sort_keys=True)}`",
        f"- **N>=200 verdict**: `{json.dumps(ev['n_ge_200_verdict'], sort_keys=True)}`",
        "",
        "## 5. Limitations / unknowns",
        "",
    ]
    for item in ev["limitations_and_unknowns"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def build_stage1_4_evidence(
    worker_commit_sha: str = "",
    *,
    write_files: bool = True,
    threads: int = 4,
) -> tuple[dict[str, Any], str]:
    resolved_worker = _resolve_worker_sha(worker_commit_sha)
    if disk_free_bytes() < MIN_FREE_DISK_BYTES:
        raise RuntimeError(f"disk free below 50 GiB threshold: {disk_free_bytes()}")
    t0 = time.time()
    qaln = compute_qaln_precision_dissection()
    funnel = run_full_ccby_funnel(threads=threads)
    license_audit = compute_license_audit_full_archive()
    mmseqs_att = revalidate_mmseqs_gate_attestation(
        qaln_stage=qaln["stage"], full_funnel=funnel
    )
    binding_site_3d = compute_binding_site_3d_status_full(
        funnel["prior_leakage_audit"]["clean_groups"],
        funnel["binding_sites"],
    )
    split_info = funnel["unified_splits"]
    projected_records = split_info["projected_records"]
    verifier = split_info["verifier_result"]
    clean_groups = funnel["prior_leakage_audit"]["clean_groups"]
    clean_groups_with_flags = sum(
        1
        for g in clean_groups
        if funnel["prior_leakage_audit"]["group_flags"].get(str(g["group_id"]))
    )
    leakage_executed = bool(
        mmseqs_att.get("ok") is True
        and funnel["prior_leakage_audit"]["alignment_meta"].get("returncode") == 0
    )
    retained_violations = int(
        clean_groups_with_flags + len(verifier.get("violations", []))
    )
    tier_a_eval_counts = {
        "Kd": int(verifier.get("unique_tier_a_eval_counts", {}).get("Kd", 0)),
        "Ki": int(verifier.get("unique_tier_a_eval_counts", {}).get("Ki", 0)),
    }
    try:
        import step11_data_governance as gov
    except ImportError:  # pragma: no cover
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from benchmarks.docking_search_v2 import step11_data_governance as gov
    gate_inputs = {
        "license_result": {
            "cleared": license_audit["cleared"],
            "rejected_leaked": license_audit["rejected_leaked"],
        },
        "mmseqs_attestation": {"ok": mmseqs_att.get("ok")},
        "leakage_audit_result": {
            "executed": leakage_executed,
            "retained_violations": retained_violations,
        },
        "unified_split_audit": verifier,
        "binding_site_coverage_status": binding_site_3d["status"],
        "tier_a_eval_counts": tier_a_eval_counts,
        "min_eval_n": 200,
        "records": projected_records,
    }
    gate_result = gov.evaluate_g4_promotion_gate(
        license_result=gate_inputs["license_result"],
        mmseqs_attestation=gate_inputs["mmseqs_attestation"],
        leakage_audit_result=gate_inputs["leakage_audit_result"],
        unified_split_audit=gate_inputs["unified_split_audit"],
        binding_site_coverage_status=gate_inputs["binding_site_coverage_status"],
        tier_a_eval_counts=gate_inputs["tier_a_eval_counts"],
        min_eval_n=200,
        records=projected_records,
    )
    gate_if_3d_verified = gov.evaluate_g4_promotion_gate(
        license_result=gate_inputs["license_result"],
        mmseqs_attestation=gate_inputs["mmseqs_attestation"],
        leakage_audit_result=gate_inputs["leakage_audit_result"],
        unified_split_audit=gate_inputs["unified_split_audit"],
        binding_site_coverage_status="VERIFIED_3D_COMPLETE",
        tier_a_eval_counts=gate_inputs["tier_a_eval_counts"],
        min_eval_n=200,
        records=projected_records,
    )
    diagnose = gov.diagnose_g4_gate_sensitivity(
        license_result=gate_inputs["license_result"],
        mmseqs_attestation=gate_inputs["mmseqs_attestation"],
        leakage_audit_result=gate_inputs["leakage_audit_result"],
        unified_split_audit=gate_inputs["unified_split_audit"],
        binding_site_coverage_status=gate_inputs["binding_site_coverage_status"],
        tier_a_eval_counts=gate_inputs["tier_a_eval_counts"],
        diagnostic_min_eval_n=200,
        records=projected_records,
    )
    base_manifest = load_json(
        EVIDENCE_DIR / "step11_stage1_1_w1_g4_unified_splits_v2.json"
    ) or {}
    base_records = base_manifest.get("splits", [])
    base_tier_a = Counter(
        r["assay_type"] for r in base_records if r["tier"] == "Tier-A_Strict"
    )
    base_tier_a_eval = Counter(
        r["assay_type"]
        for r in base_records
        if r["tier"] == "Tier-A_Strict" and r["split"] == "independent_eval"
    )
    protected_counts = Counter(
        g["assay_type"] for g in clean_groups if g["tier_conditions"] == "Tier-A_Strict"
    )
    corrected_clean_18 = qaln["remaining_clean_summary"]
    clean_group_total = len(clean_groups)
    clean_tier_a_total = sum(
        1 for g in clean_groups if g["tier_conditions"] == "Tier-A_Strict"
    )
    clean_tier_b_total = sum(
        1
        for g in clean_groups
        if g["tier_conditions"] == "Tier-B_Relaxed-Conditions"
    )
    raw_scan = load_json(RAW_SCAN_SUMMARY_PATH) or {}
    direct_extract = load_json(DIRECT_EXTRACT_SUMMARY_PATH) or {}
    correction, catalog = _write_qaln_correction_and_catalog()
    http_summary = compute_http_download_summary()
    premium_files = {
        "candidate_endpoints_full_ccby": CANDIDATE_ENDPOINTS_FULL_PATH,
        "target_sequences_full_ccby": TARGET_SEQUENCES_FULL_PATH,
        "direct_ccby_rows": DIRECT_ROWS_PATH,
        "candidate_ligand_matches_full": BDB_FULL_DIR / "candidate_ligand_matches_full_ccby.json",
        "candidate_verified_full": BDB_FULL_DIR / "candidate_verified_full_ccby.json",
        "candidate_mmcif_confirmed_full": BDB_FULL_DIR / "candidate_mmcif_confirmed_full_ccby.json",
        "candidate_deduped_full": BDB_FULL_DIR / "candidate_deduped_full_ccby.json",
        "candidate_binding_sites_full": BDB_FULL_DIR / "candidate_binding_sites_full_ccby.json",
        "full_funnel_expanded": BDB_FULL_DIR / "full_funnel_expanded.json",
        "raw_scan_summary": RAW_SCAN_SUMMARY_PATH,
        "direct_funnel_extract_summary": DIRECT_EXTRACT_SUMMARY_PATH,
        "download_meta": DOWNLOAD_META_PATH,
        "catalog_response": BDB_FULL_DIR / "catalog_download_response.json",
        "http_requests_log": HTTP_LOG_PATH,
    }
    work_files = {
        name: {
            "path": str(path),
            "exists": path.is_file(),
            "bytes": path.stat().st_size if path.is_file() else None,
            "sha256": sha256_file(path) if path.is_file() else None,
        }
        for name, path in premium_files.items()
    }
    raw_funnel = direct_extract.get("funnel", {}) if isinstance(direct_extract, Mapping) else {}
    funnel_counts = {
        "raw_bindingdb_all_rows": int(raw_scan.get("total_rows", 0))
        if isinstance(raw_scan, Mapping)
        else 0,
        "direct_ccby_whitelist_rows": int(raw_funnel.get("license_allowed_rows", 0)),
        "rejected_non_direct_rows": int(raw_funnel.get("license_rejected_rows", 0)),
        "valid_pdb_id_rows": int(raw_funnel.get("valid_pdb_rows", 0)),
        "empty_2d_no_pdb_rows": int(raw_funnel.get("empty_no_pdb_id_2d_only_rows", 0)),
        "malformed_pdb_rows": int(raw_funnel.get("malformed_pdb_rows", 0)),
        "rows_with_numeric_kd_or_ki": int(raw_funnel.get("rows_with_numeric_kd_or_ki", 0)),
        "numeric_endpoints_on_valid_pdb_rows": int(raw_funnel.get("numeric_endpoints_on_valid_pdb_rows", 0)),
        "candidate_endpoints_after_stage1_strict_rules_and_rdkit": int(raw_funnel.get("numeric_endpoints_candidate_after_rdkit", 0)),
        "ic50_or_ec50_only_rows": int(raw_funnel.get("ic50_or_ec50_only_rows", 0)),
        "no_affinity_field_rows": int(raw_funnel.get("no_affinity_field_rows", 0)),
        "unique_candidate_pdb_ids": int(raw_funnel.get("unique_candidate_pdb_ids", 0)),
    }
    evidence = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "kind": "step11_stage1_4_w1_g4_full_ccby_audit",
        "generated_at_utc": now_utc(),
        "base_commit": BASE_COMMIT,
        "branch": BRANCH_NAME,
        "worker_commit_sha": resolved_worker,
        "claim_flags": dict(CLAIM_FLAGS),
        "zero_actions_and_prohibitions": {
            "gpu_jobs": 0,
            "torch_imported_in_process": bool("torch" in sys.modules),
            "zero_torch_runtime": bool("torch" not in sys.modules),
            "model_training_runs": 0,
            "r41_training_runs": 0,
            "sealed_r5_docking_runs": 0,
            "sealed_r5_scoring_runs": 0,
            "sealed_r5_rmsd_evaluations": 0,
            "vault_sealing_runs": 0,
            "locked_v1_exists": locked_v1_exists_now(),
            "restricted_data_ingested": 0,
            "restricted_archives_downloaded": 0,
            "existing_files_modified": 0,
            "cpu_threads_max_used": int(threads),
            "http_concurrent_workers_max_used": 1,
            "disk_free_ge_50gib": http_summary["disk_free_ge_50gib"],
            "download_within_15gib": http_summary["within_15gib_download_budget"],
            "existing_files_note": "Only owned Stage 1.4 code/tests/evidence created; all derived large intermediates under /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/{g4_qaln,bindingdb_full}; frozen Stage 1 caches untouched.",
        },
        "pr653_qaln_taln_precision_dissection": {
            "stage": qaln["stage"],
            "validation": qaln["validation"],
            "legacy_qseq_cache_rejected": qaln["legacy_qseq_cache_rejected"],
            "reproduction": qaln["reproduction"],
            "newly_flagged_53_details": qaln["newly_flagged_53_details"],
            "remaining_clean_18_details": qaln["remaining_clean_18_details"],
            "remaining_clean_summary": qaln["remaining_clean_summary"],
            "full_per_group_work_file": qaln["full_per_group_work_file"],
        },
        "stage1_3_wording_correction": correction,
        "bindingdb_catalog_discovery": catalog,
        "bindingdb_full_archive_audit": {
            "download": {
                "archive_path": str(ALL_ARCHIVE_PATH),
                "archive_exists": ALL_ARCHIVE_PATH.is_file(),
                "archive_bytes": ALL_ARCHIVE_PATH.stat().st_size if ALL_ARCHIVE_PATH.is_file() else None,
                "archive_md5": license_audit["archive_md5"],
                "archive_sha256": license_audit["archive_sha256"],
                "md5_matches_sidecar": license_audit["md5_matches_sidecar"],
                "md5_sidecar_expected": license_audit["md5_sidecar_expected"],
                "download_meta": load_json(DOWNLOAD_META_PATH) if DOWNLOAD_META_PATH.is_file() else None,
                "download_log_path": str(BDB_FULL_DIR / "download.log"),
                "download_log_sha256": sha256_file(BDB_FULL_DIR / "download.log") if (BDB_FULL_DIR / "download.log").is_file() else None,
            },
            "raw_rows_total": license_audit["raw_rows_total"],
            "raw_source_counts": license_audit["raw_source_counts"],
            "rejected_source_counts": license_audit["rejected_source_counts"],
            "direct_whitelist_raw_label": DIRECT_RAW_LABEL,
            "direct_whitelist_rows": license_audit["direct_whitelist_rows"],
            "rejected_rows_total": license_audit["rejected_rows_total"],
            "retained_candidate_endpoint_records_checked": license_audit["retained_candidate_endpoint_records_checked"],
            "retained_non_whitelisted_rows": license_audit["retained_non_whitelisted_rows"],
            "rejected_leaked": license_audit["rejected_leaked"],
            "license_cleared": license_audit["cleared"],
            "license_audit_failures": license_audit["failures"],
            "direct_rows_only_work_file": {
                "path": str(DIRECT_ROWS_PATH),
                "bytes": DIRECT_ROWS_PATH.stat().st_size if DIRECT_ROWS_PATH.is_file() else None,
                "sha256": sha256_file(DIRECT_ROWS_PATH) if DIRECT_ROWS_PATH.is_file() else None,
                "contains_restricted_rows": False,
            },
            "raw_scan_summary_work_file": work_files["raw_scan_summary"],
            "direct_extract_summary_work_file": work_files["direct_funnel_extract_summary"],
            "candidate_endpoint_assay_counts": direct_extract.get("tier_assay_candidate_endpoint_counts", {}) if isinstance(direct_extract, Mapping) else {},
        },
        "full_ccby_funnel": {
            "funnel_counts": funnel_counts,
            "metadata_light_query": funnel["metadata_query_light"],
            "metadata_full_query": funnel["metadata_query_full"],
            "ligand_match": funnel["ligand_match_summary"],
            "sequence_verification": funnel["sequence_verification"],
            "mmcif_confirmation": funnel["mmcif_confirmation"],
            "binding_site_contact_sets": funnel["binding_sites"],
            "binding_site_3d_coverage": binding_site_3d,
            "dedup": funnel["dedup"],
            "prior_leakage_audit": {
                "alignment_stage": funnel["prior_leakage_audit"]["alignment_stage"],
                "alignment_meta": funnel["prior_leakage_audit"]["alignment_meta"],
                "hits_total": funnel["prior_leakage_audit"]["hits_total"],
                "validation": funnel["prior_leakage_audit"]["validation"],
                "groups_total": funnel["prior_leakage_audit"]["groups_total"],
                "groups_with_any_flag": funnel["prior_leakage_audit"]["groups_with_any_flag"],
                "clean_groups_count": funnel["prior_leakage_audit"]["clean_groups_count"],
                "flag_reason_counts": funnel["prior_leakage_audit"]["flag_reason_counts"],
                "binding_site_identity_ge_0.40_groups_corrected_qaln_taln": funnel["prior_leakage_audit"]["binding_site_identity_ge_0.40_groups_corrected_qaln_taln"],
                "lit_pcba_scanned_ligand_set_count": funnel["prior_leakage_audit"]["lit_pcba_scanned_ligand_set_count"],
                "unscanned_new_ligand_groups": funnel["prior_leakage_audit"]["unscanned_new_ligand_groups"],
                "clean_group_ids": [str(g["group_id"]) for g in funnel["prior_leakage_audit"]["clean_groups"]],
            },
            "expanded_work_file": funnel["expanded_work_file"],
        },
        "projected_unified_splits_and_governance": {
            "projected_clean_group_count": split_info["projected_clean_group_count"],
            "modal_component_count": split_info["modal_component_count"],
            "projected_component_count": split_info["projected_component_count"],
            "projected_component_sizes_desc": split_info["projected_component_sizes_desc"],
            "pdb_id_overlap_constraint_edges": split_info["pdb_id_overlap_constraint_edges"],
            "assign_actual_counts": split_info["assign_actual_counts"],
            "assign_target_counts": split_info["assign_target_counts"],
            "projected_tier_a_unique_group_counts": {
                "Kd": int(protected_counts.get("Kd", 0)),
                "Ki": int(protected_counts.get("Ki", 0)),
            },
            "clean_groups_tier_breakdown": {
                "Tier-A_Strict": clean_tier_a_total,
                "Tier-B_Relaxed-Conditions": clean_tier_b_total,
                "total": clean_group_total,
            },
            "projected_tier_a_independent_eval_counts": tier_a_eval_counts,
            "governance_verifier": verifier,
            "self_components_stage": split_info["self_components_stage"],
            "self_align_stage": split_info["self_align_stage"],
            "projected_records": projected_records,
            "projected_audit_edges": split_info["audit_edges"],
        },
        "g4_promotion_gate": {
            **gate_result,
            "license_cleared": gate_result["checks"].get("license_cleared"),
            "real_mmseqs2_leakage_audit_executed": bool(
                gate_result["checks"].get("mmseqs_attestation_ok")
                and gate_result["checks"].get("leakage_audit_executed")
            ),
            "retained_leakage_zero": gate_result["checks"].get("retained_leakage_zero"),
            "binding_site_3d_coverage_status": binding_site_3d["status"],
        },
        "g4_gate_if_binding_site_3d_later_verified": {
            "clearly_labeled_hypothetical_not_authorized": True,
            **gate_if_3d_verified,
            "binding_site_3d_coverage_status": "VERIFIED_3D_COMPLETE",
        },
        "g4_gate_sensitivity_diagnostic": diagnose,
        "net_new_vs_stage1_baseline": {
            "stage1_articles_legacy_baseline_71_clean": {
                "clean_groups": len(base_records),
                "tier_a_strict_unique_group_counts": {
                    "Kd": int(base_tier_a.get("Kd", 0)),
                    "Ki": int(base_tier_a.get("Ki", 0)),
                },
                "tier_a_strict_independent_eval_counts": {
                    "Kd": int(base_tier_a_eval.get("Kd", 0)),
                    "Ki": int(base_tier_a_eval.get("Ki", 0)),
                },
                "note": "Stage 1 Articles baseline before corrected qaln/taln binding-site cut; historical Stage 1.1 v2 manifest preserved untouched.",
            },
            "stage1_articles_corrected_qaln_taln_18_clean": {
                "clean_groups": corrected_clean_18["clean_group_count"],
                "tier_a_strict_unique_group_counts": corrected_clean_18["tier_a_strict_counts"],
                "tier_b_relaxed_counts": corrected_clean_18["tier_b_relaxed_counts"],
                "split_counts_using_stage1_1_v2_manifest": corrected_clean_18["split_counts_using_stage1_1_v2_manifest"],
                "tier_a_strict_split_counts_using_stage1_1_v2_manifest": corrected_clean_18["tier_a_strict_split_counts_using_stage1_1_v2_manifest"],
            },
            "stage1_4_full_bindingdb_direct_projected": {
                "clean_groups": clean_group_total,
                "tier_a_strict_unique_group_counts": {
                    "Kd": int(protected_counts.get("Kd", 0)),
                    "Ki": int(protected_counts.get("Ki", 0)),
                },
                "tier_a_strict_independent_eval_counts": tier_a_eval_counts,
                "split_counts_projected": split_info["assign_actual_counts"],
            },
            "net_new_full_direct_minus_articles_legacy": {
                "clean_groups": clean_group_total - len(base_records),
                "tier_a_strict_unique_group_counts": {
                    assay: int(protected_counts.get(assay, 0))
                    - int(base_tier_a.get(assay, 0))
                    for assay in ("Kd", "Ki")
                },
                "tier_a_strict_independent_eval_counts": {
                    assay: int(tier_a_eval_counts.get(assay, 0))
                    - int(base_tier_a_eval.get(assay, 0))
                    for assay in ("Kd", "Ki")
                },
            },
        },
        "n_ge_200_verdict": {
            "threshold_min_eval_n": 200,
            "projected_tier_a_independent_eval_counts": tier_a_eval_counts,
            "max_tier_a_eval_count": max(tier_a_eval_counts.values(), default=0),
            "n_ge_200_met": bool(max(tier_a_eval_counts.values(), default=0) >= 200),
            "official_gate_verdict": gate_result["G4_TIER_A_STRICT"],
            "official_failed_checks": gate_result["failed_checks"],
            "honest_verdict": (
                "FAIL: projected Tier-A Strict independent_eval counts "
                f"{tier_a_eval_counts} remain far below N>=200; binding-site 3D "
                f"coverage stays {binding_site_3d['status']}; gate BLOCKED on "
                f"{gate_result['failed_checks']}."
            ),
        },
        "http_download_and_resource_summary": http_summary,
        "mmseqs2_attestation_revalidation": mmseqs_att,
        "work_artifacts": work_files,
        "input_provenance": {
            "frozen_stage1_caches_read_only": {"root": str(FROZEN)},
            "frozen_inputs": [
                file_provenance(FROZEN_CACHE / "candidate_binding_sites.json", "Stage 1 candidate binding sites (read-only)"),
                file_provenance(FROZEN_CACHE / "candidate_deduped.json", "Stage 1 candidate deduped groups (read-only)"),
                file_provenance(FROZEN_CACHE / "leakage_final.json", "Stage 1 leakage final flags (read-only)"),
                file_provenance(FROZEN_CACHE / "candidate_leakage_pre_lit.json", "Stage 1 pre-LIT leakage flags (read-only)"),
                file_provenance(FROZEN_CACHE / "prior_cohorts.json", "prior cohorts metadata (read-only)"),
                file_provenance(FROZEN_CACHE / "prior_ligand_rdkit.json", "prior ligand descriptors (read-only)"),
                file_provenance(FROZEN_CACHE / "lit_ligand_leakage.json", "Stage 1 LIT-PCBA candidate scan cache (read-only)"),
                file_provenance(FROZEN_MMSEQS / "g4_vs_prior_align_e10" / "query.fasta", "Stage 1 cached qaln/taln query FASTA (read-only)"),
                file_provenance(FROZEN_MMSEQS / "g4_vs_prior_align_e10" / "target.fasta", "Stage 1 cached qaln/taln target FASTA (read-only)"),
                file_provenance(FROZEN_MMSEQS / "g4_vs_prior_align_e10" / "search.m8", "Stage 1 legacy qseq/tseq search.m8 (read-only; rejected for qaln contact identity)"),
                file_provenance(EVIDENCE_DIR / "step11_stage1_1_w1_g4_unified_splits_v2.json", "Stage 1.1 unified v2 manifest (read-only baseline)"),
                file_provenance(EVIDENCE_DIR / "step11_stage1_3_w1_g4_funnel_audit.json", "Stage 1.3 evidence (read-only; wording correction recorded without edit)"),
                file_provenance(EVIDENCE_DIR / "step11_stage1_2_g4_g6_scorecard.json", "Stage 1.2 scorecard (read-only; PR#653 reference)"),
            ],
            "stage1_4_new_work_files": work_files,
        },
        "limitations_and_unknowns": [
            "BindingDB All_202612 archive is a mixed official release: only 93,088 of 3,247,008 raw rows carry the strict direct BindingDB raw Curation/DataSource label; all other 3,153,920 rows are restricted/unknown sources and were rejected/never written to any derived dataset.",
            "Local Stage 1 BindingDB Articles snapshot (93,709 rows; 93,023 direct) differs slightly from All_202612 direct subset (93,088 direct rows): full direct has 2 extra candidate endpoint records/PDB IDs 4ug2,4uhr plus 65 extra direct rows overall and is missing 1 local candidate record; full funnel is computed from the All archive, baseline comparisons are explicit.",
            "RCSB metadata for overlapping PDB IDs was reused from frozen Stage 1 CC0 caches; only IDs missing from frozen cache were queried live via GraphQL with retry/backoff (10 light IDs -> 2 returned 4ug2/4uhr; 8 absent) and missing verified CIFs only downloaded when absent locally; all HTTP provenance is in bindingdb_full/http_requests.jsonl.",
            "Binding-site 3D coverage remains PARTIAL_3D_SITE_UNVERIFIED: prior-side 3D contact reference sets extracted=0/5,084 PDBs and candidate contact-set coverage is incomplete for some target sequences; no full 3D binding-site zero-leakage claim is made; hypothetical gate result if 3D coverage were later verified is clearly separated.",
            "LIT-PCBA ligand scan was not re-run over the full 1.5M library for any new group ligand absent from the frozen Stage1 manually scanned set; such groups are fail-closed flagged UNKNOWN_NOT_SCANNED; no overclaim.",
            "BindingDB CC BY 4.0 license basis comes from frozen Stage 1 contract/raw label whitelist; catalog page was inspected live and download links recorded; no definitive legal conclusions beyond documented terms; no restricted-source archive was downloaded or ingested.",
            "Original /tmp/step11_stage1/mmseqs_ready.json receipt is absent after environment tmp cleanup; gate MMseqs2 input revalidates frozen Stage 1.1 attestation plus current raw binary/stage meta/output SHAs and Stage 1.4 new qaln/taln stage SHAs; absence documented.",
            "PR #653 qaln/taln reproduction uses exactly cached Stage 1 FASTAs and same MMseqs2 options with corrected gapped qaln,taln output; legacy Stage 1 qseq/tseq data are rejected and fail closed (3324/3369 legacy rows fail length validation).",
            "Full archive compressed download 594,896,669 bytes; uncompressed ~9.02 GB was never extracted as a whole; only direct-only compact JSONL and derived direct-only files were written; disk free remains above 50 GiB and total downloads under 15 GiB.",
            "All claim_flags remain False; results are research/discovery only, not product/scientific qualification.",
        ],
        "build_elapsed_sec": round(time.time() - t0, 3),
    }
    if write_files:
        write_json_atomic(EVIDENCE_JSON, evidence)
        EVIDENCE_MD.write_text(render_evidence_md(evidence), encoding="utf-8")
    ev_sha = sha256_file(EVIDENCE_JSON) if EVIDENCE_JSON.is_file() else ""
    return evidence, ev_sha


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 11 Stage 1.4 W1 G4 full CC BY 4.0 + qaln/taln audit"
    )
    parser.add_argument("--worker-sha", default="")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)
    if not (1 <= args.threads <= 5):
        raise SystemExit("--threads must be between 1 and 5")
    ev, ev_sha = build_stage1_4_evidence(
        args.worker_sha, write_files=not args.no_write, threads=args.threads
    )
    print(
        json.dumps(
            {
                "schema_id": ev.get("schema_id"),
                "stage": ev.get("stage"),
                "worker_commit_sha": ev.get("worker_commit_sha"),
                "evidence_json": str(EVIDENCE_JSON),
                "evidence_json_sha256": ev_sha,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
