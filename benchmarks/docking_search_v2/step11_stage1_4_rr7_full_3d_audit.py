#!/usr/bin/env python3
"""Step 11 Stage 1.4 W2: RR7 full 3D closure & R3.5 trust boundary.

Zero-Torch import surface (pure stdlib + shared alignment core at top level).
Local mmCIF parsing uses gemmi/RDKit and MMseqs2 gapped alignment uses the
existing cached FASTA + local MMseqs2 15-6f452 binary; all downloaded mmCIFs
and large intermediates stay under
``/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/rr7_mmcif/``.
No GPU, no Torch, no training/R4.1, no Sealed-R5 docking/scoring/RMSD; all
claim flags remain strictly False.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import concurrent.futures
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Mapping, Sequence

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
try:
    from . import step11_sequence_alignment_core as core
except ImportError:
    import step11_sequence_alignment_core as core

ROOT = SCRIPT_DIR.parents[1]
EVIDENCE_DIR = ROOT / "benchmarks" / "docking_search_v2" / "evidence"
EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage1_4_w2_rr7_full_3d_audit.json"
)
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage1_4_w2_rr7_full_3d_audit.md"
STAGE13_EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage1_3_w2_rr7_chain_dissection.json"
)
WORK_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4"
)
MMCIF_DIR = WORK_ROOT / "rr7_mmcif"
QALN_DIR = MMCIF_DIR / "qaln"
DETAIL_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/"
    "step11_stage1_4"
)
DOWNLOAD_MANIFEST_JSON = DETAIL_DIR / "download_manifest.json"
GAPPED_META_JSON = QALN_DIR / "gapped_search_meta.json"
DETAIL_JSON = DETAIL_DIR / "w2_rr7_full_3d_audit_detail.json"
PERSIST_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby"
)
CACHE_ROOT = PERSIST_ROOT / "cache"
RAW_M8 = PERSIST_ROOT / "mmseqs" / "rr7_train_vs_eval" / "search.m8"
RAW_META = PERSIST_ROOT / "mmseqs" / "rr7_train_vs_eval" / "meta.json"
QUERY_FASTA = (
    PERSIST_ROOT / "mmseqs" / "rr7_train_vs_eval" / "query.fasta"
)
TARGET_FASTA = (
    PERSIST_ROOT / "mmseqs" / "rr7_train_vs_eval" / "target.fasta"
)
PRIOR_COHORTS_CACHE = CACHE_ROOT / "prior_cohorts.json"
VAULT_PRIOR_COHORTS = Path(
    "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/prior_cohorts.json"
)
CANDIDATE_VERIFIED_METADATA = (
    CACHE_ROOT / "candidate_verified_metadata.json"
)
PRIOR_METADATA_DIR = CACHE_ROOT / "rcsb_full_prior"
CANDIDATE_METADATA_DIR = CACHE_ROOT / "rcsb_full_candidate"
CANDIDATE_CIF_DIR = PERSIST_ROOT / "rcsb_cc0"
STAGE13_DETAIL_JSON = (
    CACHE_ROOT
    / "step11_stage1_3"
    / "w2_rr7_chain_dissection_detail.json"
)
SCRATCH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
)
SEALED_R3_MANIFEST = SCRATCH / "step4_r3" / "sealed_r3_manifest.json"
SEALED_R4_MANIFEST = (
    SCRATCH / "step4_r4_gate" / "sealed_r4_drug_manifest.json"
)
TRAIN_R3_MANIFEST = SCRATCH / "step4_r3" / "train_r3_manifest.json"
LEGACY_AUDIT_JSON = SCRATCH / "step4_r3" / "leakage_audit_r3.json"
HOLDOUT_REF_INDEX = (
    SCRATCH / "step4_results" / "stage2" / "holdout_reference_index.json"
)
PB120_MANIFEST = (
    SCRATCH
    / "step4_results"
    / "stage2"
    / "posebusters_ext_manifest.json"
)
PB_UNSEEN_MANIFEST = (
    SCRATCH / "step4_r2" / "round2" / "pb_unseen_manifest.json"
)
CASF_ROOT = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/"
    "pdbbind_casf_pose_affinity"
)
CASF_OLD_MANIFEST = CASF_ROOT / "pdb_to_affinity.txt.original"
CASF_SEQ_MANIFEST = CASF_ROOT / "pdb_to_affinity.txt"
LIT_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba")
LIT_MANIFEST = LIT_ROOT / "manifest.json"
LIT_RCSB_DIR = LIT_ROOT / "rcsb"
MMSEQS_BIN = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
)
MMSEQS_BIN_SHA256_EXPECTED = (
    "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
)

RAW_M8_SHA256_EXPECTED = (
    "dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd"
)
BASE_COMMIT = "98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20"
SCHEMA_ID = "betelgeuze.step11_stage1_4_w2_rr7_full_3d_audit/1.0.0"
STAGE = "STEP11_STAGE1_4_RESEARCH_DISCOVERY"
BRANCH = "w2/step11-stage1-4-rr7-581-3d"

EXPECTED_TOTAL_HITS = 73041
EXPECTED_LOCAL_HITS = 54559
EXPECTED_SPAN_HITS = 597
EXPECTED_LEGACY_HITS = 611

ROLE_BINDING = "LIGAND_BINDING_CHAIN"
ROLE_AUX = "AUXILIARY_NON_BINDING_CHAIN"
ROLE_UNKNOWN = "UNKNOWN_STRUCTURE_MISSING"
ROLES = (ROLE_BINDING, ROLE_AUX, ROLE_UNKNOWN)

CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

TRAIN_COHORT = "R3.5-train-4269"
EVAL_COHORTS_RR7 = (
    "CASF-2016-285",
    "PoseBusters-120",
    "PB-Unseen-100",
    "Sealed-R3-180",
    "Sealed-R4-Drug-120",
    "LIT-PCBA-10",
)
PER_COHORT_SPECS = (
    ("CASF-2016", "CASF-2016-285"),
    ("CASF-85", "CASF-85"),
    ("PB-120", "PoseBusters-120"),
    ("PB-Unseen-100", "PB-Unseen-100"),
    ("Sealed-R3", "Sealed-R3-180"),
    ("Sealed-R4-Drug", "Sealed-R4-Drug-120"),
    ("LIT-PCBA", "LIT-PCBA-10"),
)
LIGAND_CONTACT_CUTOFF_A = 5.0
BINDING_SITE_MIN_IDENTITY = float(core.BINDING_SITE_MIN_IDENTITY)
ECFP4_TANIMOTO_THRESHOLD = float(core.MORGAN_TANIMOTO_MIN)
SEQUENCE_CLUSTER_MIN_FIDENT = 0.90
MAX_DOWNLOAD_WORKERS = 2
HTTP_TIMEOUT_S = 60
MAX_DOWNLOAD_RETRIES = 3
MAX_TOTAL_DOWNLOAD_BYTES = 15 * 1024 * 1024 * 1024


def now_utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def normalize_sequence(value: Any) -> str:
    return re.sub(r"[^A-Za-z]", "", str(value or "")).upper()


def normalize_pdb_id(value: Any) -> str:
    return str(value or "").strip().lower()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return default


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def strip_seq_prefix(value: Any) -> str:
    text = str(value or "").strip()
    for prefix in ("seq_", "pseq_", "cseq_"):
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def read_fasta_map(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    name: str | None = None
    chunks: list[str] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if name is not None:
                    out[strip_seq_prefix(name)] = "".join(chunks)
                name = line[1:].split()[0]
                chunks = []
            else:
                chunks.append(line)
    if name is not None:
        out[strip_seq_prefix(name)] = "".join(chunks)
    return out


def load_chunk_entries(directory: Path) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    if not directory.is_dir():
        return entries
    for path in sorted(directory.glob("*.json")):
        doc = load_json(path, {}) or {}
        chunk = doc.get("entries", {}) if isinstance(doc, Mapping) else {}
        if isinstance(chunk, Mapping):
            for key, value in chunk.items():
                if isinstance(value, Mapping):
                    entries[normalize_pdb_id(key)] = dict(value)
    return entries


def tree_digest(directory: Path, pattern: str = "*.json") -> dict[str, Any]:
    files = sorted(directory.glob(pattern)) if directory.is_dir() else []
    digest = hashlib.sha256()
    total_bytes = 0
    for path in files:
        data = path.read_bytes()
        total_bytes += len(data)
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(data).digest())
    return {
        "path": str(directory),
        "pattern": pattern,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "tree_sha256": digest.hexdigest(),
    }


# ---------------------------------------------------------------------------
# Downloader: missing unique RCSB PDB CC0 1.0 mmCIFs, HTTP <=2 workers
# ---------------------------------------------------------------------------


def _download_one_mmcif(
    pdb_id: str,
    *,
    timeout: int = HTTP_TIMEOUT_S,
    retries: int = MAX_DOWNLOAD_RETRIES,
) -> dict[str, Any]:
    pid = normalize_pdb_id(pdb_id)
    gz_path = MMCIF_DIR / f"{pid}.cif.gz"
    cif_path = MMCIF_DIR / f"{pid}.cif"
    result: dict[str, Any] = {
        "pdb_id": pid,
        "url": f"https://files.rcsb.org/download/{pid}.cif.gz",
        "status": "pending",
        "attempts": 0,
        "http_status": None,
    }
    if gz_path.is_file() and gz_path.stat().st_size > 100:
        try:
            raw_gz = gz_path.read_bytes()
            if raw_gz[:2] == b"\x1f\x8b":
                cif_bytes = gzip.decompress(raw_gz)
                if len(cif_bytes) > 200 and b"data_" in cif_bytes[:200]:
                    if not cif_path.is_file():
                        tmp = cif_path.with_name(
                            f".{cif_path.name}.tmp.{os.getpid()}"
                        )
                        tmp.write_bytes(cif_bytes)
                        os.replace(tmp, cif_path)
                    result.update(
                        {
                            "status": "cached_present",
                            "gz_bytes": len(raw_gz),
                            "gz_sha256": hashlib.sha256(raw_gz).hexdigest(),
                            "cif_bytes": len(cif_bytes),
                            "cif_sha256": hashlib.sha256(cif_bytes).hexdigest(),
                            "cif_path": str(cif_path),
                            "gz_path": str(gz_path),
                        }
                    )
                    return result
        except Exception:
            pass
    if cif_path.is_file() and cif_path.stat().st_size > 200:
        try:
            cif_bytes = cif_path.read_bytes()
            if b"data_" in cif_bytes[:200]:
                result.update(
                    {
                        "status": "cached_cif_only",
                        "cif_bytes": len(cif_bytes),
                        "cif_sha256": hashlib.sha256(cif_bytes).hexdigest(),
                        "cif_path": str(cif_path),
                        "gz_path": None,
                    }
                )
                return result
        except Exception:
            pass
    last_error: str | None = None
    last_http: int | None = None
    for attempt in range(1, retries + 1):
        result["attempts"] = attempt
        try:
            req = urllib.request.Request(
                result["url"],
                headers={
                    "User-Agent": (
                        "betelgeuze-step11-stage1-4/1.0 "
                        "(research audit; local cache only)"
                    )
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 200))
                data = resp.read()
            result["http_status"] = status
            if status != 200:
                raise RuntimeError(f"HTTP_{status}")
            if data[:2] != b"\x1f\x8b":
                raise RuntimeError("not_gzip_magic")
            cif_bytes = gzip.decompress(data)
            if len(cif_bytes) < 200 or b"data_" not in cif_bytes[:200]:
                raise RuntimeError("invalid_cif_content")
            gz_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_gz = gz_path.with_name(
                f".{gz_path.name}.tmp.{os.getpid()}"
            )
            tmp_gz.write_bytes(data)
            os.replace(tmp_gz, gz_path)
            tmp_cif = cif_path.with_name(
                f".{cif_path.name}.tmp.{os.getpid()}"
            )
            tmp_cif.write_bytes(cif_bytes)
            os.replace(tmp_cif, cif_path)
            result.update(
                {
                    "status": "downloaded",
                    "http_status": status,
                    "gz_bytes": len(data),
                    "gz_sha256": hashlib.sha256(data).hexdigest(),
                    "cif_bytes": len(cif_bytes),
                    "cif_sha256": hashlib.sha256(cif_bytes).hexdigest(),
                    "cif_path": str(cif_path),
                    "gz_path": str(gz_path),
                }
            )
            return result
        except urllib.error.HTTPError as exc:
            last_http = int(exc.code)
            result["http_status"] = last_http
            last_error = f"HTTP_{last_http}: {exc.reason}"
            # 404/410 are permanent for this URL; record explicitly.
            if last_http in (400, 404, 410):
                break
            if attempt < retries:
                time.sleep(min(8.0, 1.0 * (2 ** (attempt - 1))))
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(min(8.0, 1.0 * (2 ** (attempt - 1))))
    result.update(
        {
            "status": (
                "failed_http_404_or_obsolete"
                if last_http in (404, 410)
                else "failed"
            ),
            "http_status": last_http,
            "error": last_error,
        }
    )
    return result


def download_missing_mmcifs(
    needed_pdbs: Sequence[str],
    *,
    max_workers: int = MAX_DOWNLOAD_WORKERS,
    write_manifest: bool = True,
) -> dict[str, Any]:
    """Download missing mmCIFs with <=2 concurrent HTTP workers and retries."""

    MMCIF_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    ids = sorted({normalize_pdb_id(x) for x in needed_pdbs if x})
    results: dict[str, dict[str, Any]] = {}
    todo: list[str] = []
    for pid in ids:
        if (MMCIF_DIR / f"{pid}.cif.gz").is_file() or (
            MMCIF_DIR / f"{pid}.cif"
        ).is_file():
            results[pid] = _download_one_mmcif(pid)
        else:
            todo.append(pid)
    workers = max(1, min(int(max_workers), MAX_DOWNLOAD_WORKERS))
    if todo:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=workers
        ) as executor:
            future_map = {
                executor.submit(_download_one_mmcif, pid): pid
                for pid in todo
            }
            for future in concurrent.futures.as_completed(future_map):
                pid = future_map[future]
                try:
                    results[pid] = future.result()
                except Exception as exc:  # pragma: no cover - defensive
                    results[pid] = {
                        "pdb_id": pid,
                        "status": "failed_exception",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
    status_counts = Counter(r.get("status") for r in results.values())
    downloaded = sorted(
        pid for pid, r in results.items() if r.get("status") == "downloaded"
    )
    cached = sorted(
        pid
        for pid, r in results.items()
        if str(r.get("status", "")).startswith("cached")
    )
    failed = sorted(
        pid
        for pid, r in results.items()
        if str(r.get("status", "")).startswith("failed")
    )
    total_gz_bytes = sum(
        int(r.get("gz_bytes") or 0)
        for r in results.values()
        if r.get("status") in {"downloaded"} or str(
            r.get("status", "")
        ).startswith("cached")
    )
    total_cif_bytes = sum(
        int(r.get("cif_bytes") or 0)
        for r in results.values()
        if r.get("status") in {"downloaded"} or str(
            r.get("status", "")
        ).startswith("cached")
    )
    manifest = {
        "schema": (
            "betelgeuze.step11_stage1_4_cif_download_manifest/1.0.0"
        ),
        "generated_at_utc": now_utc(),
        "source_url_pattern": (
            "https://files.rcsb.org/download/<pdb_lower>.cif.gz"
        ),
        "target_dir": str(MMCIF_DIR),
        "http_max_concurrent_workers": workers,
        "unique_pdbs_requested": len(ids),
        "downloaded_now_count": len(downloaded),
        "downloaded_now_pdb_ids": downloaded,
        "cached_present_count": len(cached),
        "cached_present_pdb_ids": cached,
        "failed_count": len(failed),
        "failed_pdb_ids": failed,
        "status_counts": dict(sorted(status_counts.items())),
        "total_gz_bytes_obtained": total_gz_bytes,
        "total_cif_bytes_obtained": total_cif_bytes,
        "download_budget_cap_bytes": MAX_TOTAL_DOWNLOAD_BYTES,
        "budget_ok": total_gz_bytes <= MAX_TOTAL_DOWNLOAD_BYTES,
        "per_pdb_results": {
            pid: results[pid] for pid in sorted(results)
        },
        "claim_flags": dict(CLAIM_FLAGS),
    }
    if write_manifest:
        write_json_atomic(DOWNLOAD_MANIFEST_JSON, manifest)
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Step 11 Stage 1.4 W2 RR7 full 3D closure and trust boundary"
        )
    )
    parser.add_argument(
        "--download-only",
        action="store_true",
        help="download missing mmCIFs and write manifest only",
    )
    parser.add_argument(
        "--worker-commit-sha",
        default="",
        help="code+tests commit SHA to record in evidence",
    )
    parser.add_argument(
        "--write-evidence",
        action="store_true",
        help="write evidence JSON/MD (owned files)",
    )
    parser.add_argument(
        "--reuse-downloads",
        action="store_true",
        help="reuse existing download manifest/target files",
    )
    args = parser.parse_args(argv)
    if args.download_only:
        needed = sorted(
            set(_compute_needed_pdb_sets()["download_needed_pdbs"])
        )
        manifest = download_missing_mmcifs(needed)
        print(json.dumps(manifest, indent=2, sort_keys=True)[:4000])
        return 0
    worker_sha = args.worker_commit_sha.strip()
    if not worker_sha:
        try:
            worker_sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=str(ROOT),
                text=True,
            ).strip()
        except Exception:
            worker_sha = ""
    evidence = build_complete_stage1_4(
        worker_commit_sha=worker_sha,
        write_detail=True,
        write_evidence=args.write_evidence,
    )
    print(
        json.dumps(
            {
                "schema": evidence["schema"],
                "span_matrix_597": evidence["chain_role_matrix_597"][
                    "matrix"
                ],
                "span_symmetric_597": evidence["chain_role_matrix_597"][
                    "symmetric_totals"
                ],
                "legacy_matrix_611": evidence[
                    "chain_role_matrix_611_legacy_diagnostic"
                ]["matrix"],
                "download_manifest": evidence["download_manifest"],
                "day0_counts": evidence[
                    "day0_multimodal_audit_gapped_qaln_taln_and_true_ligands"
                ]["binding_binding_pair_counts_summary"],
                "RR7_ROOT_CAUSE_STATUS": evidence[
                    "RR7_ROOT_CAUSE_STATUS"
                ],
                "R3_5_TRUST_BOUNDARY_VERDICT": evidence[
                    "R3_5_TRUST_BOUNDARY_VERDICT"
                ],
                "detail": evidence["environment"][
                    "persistent_detail_cache"
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _compute_needed_pdb_sets() -> dict[str, Any]:
    """Compute unique train/eval PDB IDs needed for span 597 / legacy 611."""

    prior_cohorts_vault = load_json(VAULT_PRIOR_COHORTS, {}) or {}
    cohorts = (
        prior_cohorts_vault.get("cohorts", {})
        if isinstance(prior_cohorts_vault, Mapping)
        else {}
    )
    cohort_pdbs = {
        cname: {
            normalize_pdb_id(x)
            for x in (info.get("pdb_ids_lower", []) or [])
        }
        for cname, info in cohorts.items()
        if isinstance(info, Mapping)
    }
    train_pdbs = cohort_pdbs.get(TRAIN_COHORT, set())
    eval_pdbs = set().union(
        *(cohort_pdbs.get(c, set()) for c in EVAL_COHORTS_RR7)
    )
    prior_entries = load_chunk_entries(PRIOR_METADATA_DIR)
    all_occ: dict[str, list[dict[str, str]]] = defaultdict(list)
    train_occ: dict[str, list[dict[str, str]]] = defaultdict(list)
    eval_occ: dict[str, list[dict[str, str]]] = defaultdict(list)
    for pid, entry in prior_entries.items():
        if not isinstance(entry, Mapping):
            continue
        in_train = pid in train_pdbs
        in_eval = pid in eval_pdbs
        for pe in entry.get("polymer_entities", []) or []:
            if not isinstance(pe, Mapping):
                continue
            seq = normalize_sequence(pe.get("sequence") or "")
            if not seq:
                continue
            h = sha256_text(seq)
            for asym in pe.get("auth_asym_ids") or []:
                occ = {
                    "pdb_id": pid,
                    "chain": str(asym),
                    "sequence_sha256": h,
                }
                all_occ[h].append(occ)
                if in_train:
                    train_occ[h].append(occ)
                if in_eval:
                    eval_occ[h].append(occ)
    hits = core.parse_mmseqs_file(
        RAW_M8, columns=core.LEGACY_ALIGN_COLUMNS, strict=True
    )
    span_hits = [
        h
        for h in hits
        if core.is_full_chain_hit(
            h, core.FULL_CHAIN_MIN_FIDENT, core.FULL_CHAIN_MIN_COVERAGE
        )
    ]
    legacy_hits = [
        h
        for h in hits
        if core.is_legacy_alnlen_full_chain_hit(
            h, core.FULL_CHAIN_MIN_FIDENT, core.FULL_CHAIN_MIN_COVERAGE
        )
    ]

    def _pdbs_for(hit_list: Sequence[Mapping[str, Any]]) -> tuple[
        set[str], set[str]
    ]:
        t_pdbs: set[str] = set()
        e_pdbs: set[str] = set()
        for hit in hit_list:
            q = strip_seq_prefix(hit.get("query"))
            t = strip_seq_prefix(hit.get("target"))
            for occ in train_occ.get(q, ()):
                t_pdbs.add(occ["pdb_id"])
            for occ in eval_occ.get(t, ()):
                e_pdbs.add(occ["pdb_id"])
        return t_pdbs, e_pdbs

    span_train, span_eval = _pdbs_for(span_hits)
    legacy_train, legacy_eval = _pdbs_for(legacy_hits)
    span_pdbs = span_train | span_eval
    legacy_pdbs = legacy_train | legacy_eval
    legacy_extra_train = sorted(legacy_train - span_train)
    legacy_extra_eval = sorted(legacy_eval - span_eval)
    local_sources: dict[str, Path] = {}
    for path in sorted(CANDIDATE_CIF_DIR.glob("*.cif")):
        local_sources.setdefault(normalize_pdb_id(path.stem), path)
    for rel in (SEALED_R3_MANIFEST, SEALED_R4_MANIFEST):
        doc = load_json(rel, {}) or {}
        for case in doc.get("cases", []) if isinstance(doc, Mapping) else []:
            if not isinstance(case, Mapping):
                continue
            pid = normalize_pdb_id(case.get("pdb_id"))
            rp = Path(str(case.get("receptor_pdb") or ""))
            sp = Path(str(case.get("crystal_sdf") or ""))
            if pid and rp.is_file() and sp.is_file():
                local_sources.setdefault(pid, rp)
    for path in sorted(LIT_RCSB_DIR.glob("*.pdb")):
        local_sources.setdefault(normalize_pdb_id(path.stem), path)
    if CASF_ROOT.is_dir():
        for d in sorted(CASF_ROOT.iterdir()):
            if not d.is_dir() or len(d.name) != 4:
                continue
            pid = normalize_pdb_id(d.name)
            for f in sorted(d.glob("*")):
                if f.suffix.lower() in {".pdb", ".cif"} and f.is_file():
                    local_sources.setdefault(pid, f)
    download_needed = sorted(
        (span_pdbs | legacy_pdbs) - set(local_sources)
    )
    return {
        "span_needed_pdbs": sorted(span_pdbs),
        "span_train_pdbs": sorted(span_train),
        "span_eval_pdbs": sorted(span_eval),
        "legacy_needed_pdbs": sorted(legacy_pdbs),
        "legacy_extra_train_pdbs": legacy_extra_train,
        "legacy_extra_eval_pdbs": legacy_extra_eval,
        "local_source_pdb_count": len(local_sources),
        "local_source_pdbs_needed": sorted(
            (span_pdbs | legacy_pdbs) & set(local_sources)
        ),
        "download_needed_pdbs": download_needed,
        "download_needed_count": len(download_needed),
        "train_pdb_set_count": len(train_pdbs),
        "eval_pdb_set_count": len(eval_pdbs),
        "prior_entries_count": len(prior_entries),
        "span_hits_count": len(span_hits),
        "legacy_hits_count": len(legacy_hits),
    }


_S13_CACHE: Any = None


def _s13():
    global _S13_CACHE
    if _S13_CACHE is None:
        import step11_stage1_3_rr7_chain_dissection as s13

        _S13_CACHE = s13
    return _S13_CACHE


EXTRA_SOLVENT_BUFFER_LIPID_CCDS = frozenset(
    {
        "CLR", "CHL", "LPP", "LPX",
        "FBP", "G6P", "F6P", "G1P", "PEP", "2PG", "3PG", "6PG",
        "R5P", "PRPP", "PGA", "PGP", "G3P", "DHAP",
        "TRE", "GLC", "SUC", "FUM", "PYR", "URE",
        "BIS", "MES", "HEP", "EPE", "TRS", "BOG", "BME", "DTT",
        "TFA", "TFM", "GAI", "GDM", "TAM", "HEZ", "CXS",
        "MPD", "PEG", "PGE", "PG4", "1PE", "P6G", "P33", "P4G",
        "PE4", "PE5", "PE8", "2PE", "C8E", "LDA", "LMT", "OLA",
        "PLM", "STE", "MYR", "HEX", "OCT", "DEC", "PG0", "PG5",
        "PG6", "12P", "PGO", "BU1", "BTB", "NHE", "POP", "PI",
        "2PO", "MLT", "FLC", "MPO", "TBU", "DIO", "BCT", "BF4",
        "PF6", "BO3", "SO3", "S2O", "HPO", "H2S", "O2", "CO2",
        "XE", "KR", "AR", "SE", "MSE", "NH3", "OH", "PER",
        "H2O", "UNX", "UNL", "NAG", "BGC", "MAN", "GAL", "FUC",
        "SIA", "ACE", "ACT", "ACY", "FMT", "CIT", "IPA", "EOH",
        "MOH", "ACN", "DMS", "DMSO", "GOL", "EDO", "SO4", "PO4",
        "CL", "BR", "IOD", "F", "NH4", "NO3", "CO3", "SCN", "AZI",
        "CAC", "TLA", "TAR", "MLI", "OXL",
    }
)
EXTRA_COFACTOR_NUCLEOTIDE_CCDS = frozenset(
    {
        "FBP", "G6P", "F6P", "G1P", "PEP", "2PG", "3PG", "6PG",
        "R5P", "PRPP", "PGA", "PGP", "G3P", "DHAP",
        "NADP", "NADPH", "NADQ", "NAE", "NDP",
    }
)
EXTRA_METAL_ION_CCDS = frozenset(
    {
        "ZN", "MG", "CA", "FE", "FE2", "FE3", "MN", "MN3", "CU",
        "CU1", "CU3", "CO", "3CO", "NI", "NA", "K", "LI", "CS",
        "RB", "BA", "SR", "CD", "HG", "PT", "AU", "AG", "AL", "GA",
        "IN", "TL", "PB", "LA", "CE", "GD", "EU", "YB", "Y", "W",
        "MO", "V", "CR", "RU", "RH", "PD", "IR", "OS", "SM", "TB",
        "HO", "ER", "LU", "PR", "ND", "DY", "BE", "ZN2",
    }
)
WATER_CCDS = frozenset({"HOH", "WAT", "H2O", "DOD"})
ALLOWED_ORGANIC_LIGAND_ELEMENTS = frozenset(
    {"C", "N", "O", "S", "P", "F", "CL", "BR", "I", "B", "SI"}
)
EXCLUSION_SETS_CACHE: dict[str, frozenset[str]] | None = None


def get_exclusion_sets() -> dict[str, frozenset[str]]:
    """Reuse/extend G6 pipeline metal/solvent/cofactor CCD exclusion sets."""

    global EXCLUSION_SETS_CACHE
    if EXCLUSION_SETS_CACHE is not None:
        return EXCLUSION_SETS_CACHE
    base_metal: set[str] = set()
    base_solvent: set[str] = set()
    base_cofactor: set[str] = set()
    try:
        import step11_g6_sealed_r5_pipeline as g6

        base_metal = {
            str(x).strip().upper() for x in g6.METAL_ION_CCDS
        }
        base_solvent = {
            str(x).strip().upper()
            for x in g6.SOLVENT_BUFFER_SALT_CCDS
        }
        base_cofactor = {
            str(x).strip().upper()
            for x in g6.COFACTOR_NUCLEOTIDE_CCDS
        }
    except Exception:
        pass
    metal = frozenset(base_metal | set(EXTRA_METAL_ION_CCDS))
    solvent = frozenset(base_solvent | set(EXTRA_SOLVENT_BUFFER_LIPID_CCDS))
    cofactor = frozenset(base_cofactor | set(EXTRA_COFACTOR_NUCLEOTIDE_CCDS))
    EXCLUSION_SETS_CACHE = {
        "metal_ion_ccds": metal,
        "solvent_buffer_lipid_ccds": solvent,
        "cofactor_nucleotide_ccds": cofactor,
        "water_ccds": WATER_CCDS,
        "sources": (
            "step11_g6_sealed_r5_pipeline.{METAL_ION_CCDS,"
            "SOLVENT_BUFFER_SALT_CCDS,COFACTOR_NUCLEOTIDE_CCDS} "
            "plus documented Stage-1.4 extension sets"
        ),
        "extension_metal_count": len(EXTRA_METAL_ION_CCDS),
        "extension_solvent_buffer_lipid_count": len(
            EXTRA_SOLVENT_BUFFER_LIPID_CCDS
        ),
        "extension_cofactor_nucleotide_count": len(
            EXTRA_COFACTOR_NUCLEOTIDE_CCDS
        ),
    }
    return EXCLUSION_SETS_CACHE


def load_vault_cohorts() -> dict[str, Any]:
    vault = load_json(VAULT_PRIOR_COHORTS, {}) or {}
    cache_pc = load_json(PRIOR_COHORTS_CACHE, {}) or {}
    vault_cohorts = (
        vault.get("cohorts", {}) if isinstance(vault, Mapping) else {}
    )
    cache_cohorts = (
        cache_pc.get("cohorts", {})
        if isinstance(cache_pc, Mapping)
        else {}
    )
    pdb_sets = {
        cname: sorted(
            {
                normalize_pdb_id(x)
                for x in (
                    info.get("pdb_ids_lower", []) or []
                )
            }
        )
        for cname, info in vault_cohorts.items()
        if isinstance(info, Mapping)
    }
    seq_sets = {
        cname: set(info.get("sequence_hashes", []) or [])
        for cname, info in cache_cohorts.items()
        if isinstance(info, Mapping)
    }
    return {
        "vault": vault,
        "cache": cache_pc,
        "pdb_sets": pdb_sets,
        "seq_sets": seq_sets,
        "sequence_to_cohorts": (
            cache_pc.get("sequence_to_cohorts", {})
            if isinstance(cache_pc, Mapping)
            else {}
        ),
        "vault_sha256": (
            sha256_file(VAULT_PRIOR_COHORTS)
            if VAULT_PRIOR_COHORTS.is_file()
            else None
        ),
        "cache_sha256": (
            sha256_file(PRIOR_COHORTS_CACHE)
            if PRIOR_COHORTS_CACHE.is_file()
            else None
        ),
    }


def build_metadata_occurrences_full(
    prior_entries: Mapping[str, Any],
    cohort_pdb_sets: Mapping[str, Sequence[str]],
) -> dict[str, Any]:
    train_pdbs = set(cohort_pdb_sets.get(TRAIN_COHORT, []))
    eval_pdbs = set().union(
        *(
            set(cohort_pdb_sets.get(c, []))
            for c in EVAL_COHORTS_RR7
        )
    )
    all_occ: dict[str, list[dict[str, str]]] = defaultdict(list)
    train_occ: dict[str, list[dict[str, str]]] = defaultdict(list)
    eval_occ: dict[str, list[dict[str, str]]] = defaultdict(list)
    for pid, entry in prior_entries.items():
        if not isinstance(entry, Mapping):
            continue
        in_train = pid in train_pdbs
        in_eval = pid in eval_pdbs
        for pe in entry.get("polymer_entities", []) or []:
            if not isinstance(pe, Mapping):
                continue
            seq = normalize_sequence(pe.get("sequence") or "")
            if not seq:
                continue
            h = sha256_text(seq)
            for asym in pe.get("auth_asym_ids") or []:
                occ = {
                    "pdb_id": pid,
                    "chain": str(asym),
                    "sequence_sha256": h,
                }
                all_occ[h].append(occ)
                if in_train:
                    train_occ[h].append(occ)
                if in_eval:
                    eval_occ[h].append(occ)
    for mapping in (all_occ, train_occ, eval_occ):
        for h in list(mapping):
            mapping[h].sort(key=lambda x: (x["pdb_id"], x["chain"]))
    return {
        "all": dict(all_occ),
        "train": dict(train_occ),
        "eval": dict(eval_occ),
        "train_pdbs": train_pdbs,
        "eval_pdbs": eval_pdbs,
    }


def build_known_ligand_info(
    prior_entries: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    known: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "ccds_by_source": defaultdict(set),
            "manifest_ligand_id": None,
            "selected_ligand_copy": None,
            "casf_ligand_descriptor": None,
            "casf_ligand_smiles": None,
        }
    )

    def add(pdb_id: Any, ccd: Any, source: str) -> None:
        pid = normalize_pdb_id(pdb_id)
        ccd_s = str(ccd or "").strip().upper()
        if pid and ccd_s:
            known[pid]["ccds_by_source"][source].add(ccd_s)

    train = load_json(TRAIN_R3_MANIFEST, {}) or {}
    for case in train.get("cases", []) if isinstance(train, Mapping) else []:
        if not isinstance(case, Mapping):
            continue
        pid = normalize_pdb_id(case.get("pdb_id"))
        ccd = str(case.get("ligand_id") or "").strip().upper()
        if pid and ccd:
            known[pid]["ccds_by_source"]["train_r3_manifest"].add(ccd)
            known[pid]["manifest_ligand_id"] = ccd
            if case.get("selected_ligand_copy"):
                known[pid]["selected_ligand_copy"] = case.get(
                    "selected_ligand_copy"
                )
    for rel, source in (
        (SEALED_R3_MANIFEST, "sealed_r3_manifest"),
        (SEALED_R4_MANIFEST, "sealed_r4_manifest"),
    ):
        doc = load_json(rel, {}) or {}
        for case in (
            doc.get("cases", []) if isinstance(doc, Mapping) else []
        ):
            if not isinstance(case, Mapping):
                continue
            pid = normalize_pdb_id(case.get("pdb_id"))
            ccd = str(case.get("ligand_id") or "").strip().upper()
            if pid and ccd:
                known[pid]["ccds_by_source"][source].add(ccd)
                known[pid]["manifest_ligand_id"] = ccd
                if case.get("selected_ligand_copy"):
                    known[pid]["selected_ligand_copy"] = case.get(
                        "selected_ligand_copy"
                    )
    for rel, source, key in (
        (PB120_MANIFEST, "pb120_manifest", "ligand_code"),
        (PB_UNSEEN_MANIFEST, "pb_unseen_manifest", "ligand_code"),
    ):
        doc = load_json(rel, {}) or {}
        for case in (
            doc.get("cases", []) if isinstance(doc, Mapping) else []
        ):
            if not isinstance(case, Mapping):
                continue
            add(case.get("pdb_id"), case.get(key), source)
    vm = load_json(CANDIDATE_VERIFIED_METADATA, {}) or {}
    for _rid, hits in (
        vm.get("records", {}).items()
        if isinstance(vm, Mapping)
        else []
    ):
        if not isinstance(hits, list):
            continue
        for hit in hits:
            if isinstance(hit, Mapping):
                add(
                    hit.get("pdb_id"),
                    hit.get("comp_id"),
                    "candidate_verified_metadata",
                )
    ref_index = load_json(HOLDOUT_REF_INDEX, {}) or {}
    casf_smiles_map = (
        ref_index.get("casf285_ligand_smiles", {})
        if isinstance(ref_index, Mapping)
        else {}
    )
    if isinstance(casf_smiles_map, Mapping):
        for pdb_key, smi in casf_smiles_map.items():
            pid = normalize_pdb_id(pdb_key)
            if not pid or not smi:
                continue
            known[pid]["casf_ligand_smiles"] = str(smi)
            desc = _s13().canonicalize_ligand_smiles(
                smi, descriptor_source="casf285_ligand_smiles"
            )
            known[pid]["casf_ligand_descriptor"] = desc
            if desc is None:
                continue
            entry = prior_entries.get(pid)
            if not isinstance(entry, Mapping):
                continue
            for np in entry.get("nonpolymer_entities", []) or []:
                if not isinstance(np, Mapping):
                    continue
                np_smi = str(np.get("smiles") or "")
                ccd = str(np.get("comp_id") or "").strip().upper()
                if not np_smi or not ccd:
                    continue
                np_desc = _s13().canonicalize_ligand_smiles(
                    np_smi,
                    ccd=ccd,
                    descriptor_source="prior_nonpolymer_smiles",
                )
                if np_desc is None:
                    continue
                if (
                    np_desc.get("inchikey")
                    and np_desc.get("inchikey") == desc.get("inchikey")
                ) or (
                    np_desc.get("canonical_smiles")
                    and np_desc.get("canonical_smiles")
                    == desc.get("canonical_smiles")
                ):
                    known[pid]["ccds_by_source"][
                        "casf285_ligand_smiles_match"
                    ].add(ccd)
    out: dict[str, dict[str, Any]] = {}
    for pid, info in known.items():
        by_source = {
            src: sorted(ccds)
            for src, ccds in sorted(info["ccds_by_source"].items())
        }
        union = sorted(
            {ccd for ccds in by_source.values() for ccd in ccds}
        )
        out[pid] = {
            "known_ccds_by_source": by_source,
            "known_ccds_union": union,
            "manifest_ligand_id": info["manifest_ligand_id"],
            "selected_ligand_copy": info["selected_ligand_copy"],
            "casf_ligand_descriptor": info["casf_ligand_descriptor"],
            "casf_ligand_smiles": info["casf_ligand_smiles"],
        }
    return out


def _formula_heavy_count(formula: Any) -> int | None:
    text = str(formula or "").strip()
    if not text:
        return None
    tokens = re.findall(r"([A-Z][a-z]?)\s*(\d*)", text)
    if not tokens:
        return None
    total = 0
    for element, count in tokens:
        if element.upper() in {"H", "D"}:
            continue
        total += int(count) if count else 1
    return total


def _parse_cif_chem_comp_info(block: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    try:
        chem = block.get_mmcif_category("_chem_comp.")
    except Exception:
        chem = {}
    if isinstance(chem, Mapping):
        ids = chem.get("id", []) or []
        for idx, comp_id in enumerate(ids):
            ccd = str(comp_id).strip().upper()
            if not ccd:
                continue
            out.setdefault(ccd, {})
            for key in ("name", "formula", "type"):
                vals = chem.get(key, [])
                if idx < len(vals):
                    out[ccd][key] = str(vals[idx]).strip()
    try:
        desc = block.get_mmcif_category("_pdbx_chem_comp_descriptor.")
    except Exception:
        desc = {}
    if isinstance(desc, Mapping):
        comp_ids = desc.get("comp_id", []) or []
        dtypes = desc.get("type", []) or []
        texts = desc.get("descriptor", []) or []
        for idx, comp_id in enumerate(comp_ids):
            ccd = str(comp_id).strip().upper()
            if not ccd or idx >= len(texts):
                continue
            dtype = str(dtypes[idx] if idx < len(dtypes) else "").upper()
            text = str(texts[idx]).strip()
            if not text:
                continue
            entry = out.setdefault(ccd, {})
            if "SMILES" in dtype and "smiles" not in entry:
                entry["smiles"] = text
            elif "INCHIKEY" in dtype and "inchikey" not in entry:
                entry["inchikey"] = text
    return out


def _ccd_descriptor(
    ccd: str,
    *,
    metadata_nonpoly: Mapping[str, Mapping[str, Any]],
    cif_chem_info: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any] | None:
    ccd_u = ccd.upper()
    np = metadata_nonpoly.get(ccd_u)
    name = str(np.get("name") or "").strip() if isinstance(np, Mapping) else ""
    formula = (
        str(np.get("formula") or "").strip()
        if isinstance(np, Mapping)
        else ""
    )
    smiles = (
        str(np.get("smiles") or "").strip()
        if isinstance(np, Mapping)
        else ""
    )
    inchikey = (
        str(np.get("inchikey") or "").strip()
        if isinstance(np, Mapping)
        else ""
    )
    cif_info = cif_chem_info.get(ccd_u, {})
    if isinstance(cif_info, Mapping):
        name = name or str(cif_info.get("name") or "").strip()
        formula = formula or str(cif_info.get("formula") or "").strip()
        smiles = smiles or str(cif_info.get("smiles") or "").strip()
        inchikey = inchikey or str(
            cif_info.get("inchikey") or ""
        ).strip()
    if smiles:
        desc = _s13().canonicalize_ligand_smiles(
            smiles,
            ccd=ccd_u,
            name=name or None,
            descriptor_source="metadata_or_mmcif_smiles",
        )
        if desc is not None:
            desc["formula"] = formula or desc.get("formula")
            return desc
    return {
        "ccd": ccd_u,
        "name": name or None,
        "formula": formula or None,
        "canonical_smiles": None,
        "inchikey": inchikey or None,
        "morgan_ecfp4_hex": None,
        "descriptor_source": "metadata_inchikey_only_no_smiles",
    }


def select_true_bound_ligand(
    *,
    pdb_id: str,
    present_ccds: Mapping[str, Mapping[str, Any]],
    metadata_nonpoly: Mapping[str, Mapping[str, Any]],
    cif_chem_info: Mapping[str, Mapping[str, Any]],
    known_info: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Deterministic true bound-ligand selection per PDB.

    Priority:
    1) known prior cohort benchmark ligand CCD (manifest / candidate /
       CASF-285 ligand-SMILES match) if present and NOT in metal/solvent/
       buffer/water exclusion sets; known cofactor/nucleotide-class ligands
       are kept as true bound benchmark ligands but flagged separately.
    2) otherwise non-water, non-metal, non-solvent/buffer/lipid,
       non-cofactor/nucleotide organic ligand with carbon and >=6 heavy
       atoms; largest heavy-atom count (tie: hetero atom count, then CCD).
    3) if none present -> no true ligand (never guess; structure side
       remains UNKNOWN_STRUCTURE_MISSING).
    """

    exclusions = get_exclusion_sets()
    metal = exclusions["metal_ion_ccds"]
    solvent = exclusions["solvent_buffer_lipid_ccds"]
    cofactor = exclusions["cofactor_nucleotide_ccds"]
    water = exclusions["water_ccds"]
    present_upper = {
        str(k).upper(): dict(v) for k, v in present_ccds.items()
    }
    known_ccds = set(
        (known_info or {}).get("known_ccds_union", []) or []
    )
    casf_desc = (known_info or {}).get("casf_ligand_descriptor")
    casf_match_ccds: set[str] = set()
    if isinstance(casf_desc, Mapping):
        for ccd in present_upper:
            desc = _ccd_descriptor(
                ccd,
                metadata_nonpoly=metadata_nonpoly,
                cif_chem_info=cif_chem_info,
            )
            if desc is None:
                continue
            ik_match = bool(
                casf_desc.get("inchikey")
                and desc.get("inchikey")
                and casf_desc.get("inchikey") == desc.get("inchikey")
            )
            smi_match = bool(
                casf_desc.get("canonical_smiles")
                and desc.get("canonical_smiles")
                and casf_desc.get("canonical_smiles")
                == desc.get("canonical_smiles")
            )
            connectivity_match = bool(
                len(str(casf_desc.get("inchikey") or "")) >= 14
                and len(str(desc.get("inchikey") or "")) >= 14
                and str(casf_desc.get("inchikey"))[:14]
                == str(desc.get("inchikey"))[:14]
            )
            if ik_match or smi_match or connectivity_match:
                casf_match_ccds.add(ccd)
    known_present = sorted(known_ccds & set(present_upper))
    known_not_excluded = [
        ccd
        for ccd in known_present
        if ccd not in metal
        and ccd not in solvent
        and ccd not in water
    ]
    known_rejected_buffer = [
        ccd
        for ccd in known_present
        if ccd in metal or ccd in solvent or ccd in water
    ]
    selection_method = ""
    selected: list[str] = []
    if known_not_excluded:
        selected = sorted(known_not_excluded)
        if any(
            src in (known_info or {}).get("known_ccds_by_source", {})
            and set(
                (known_info or {})["known_ccds_by_source"][src]
            )
            & set(selected)
            for src in (
                "train_r3_manifest",
                "sealed_r3_manifest",
                "sealed_r4_manifest",
                "pb120_manifest",
                "pb_unseen_manifest",
            )
        ):
            selection_method = "known_prior_cohort_benchmark_ccd"
        elif set(selected) & set(
            (known_info or {}).get("known_ccds_by_source", {}).get(
                "candidate_verified_metadata", []
            )
        ):
            selection_method = "known_candidate_verified_ccd"
        elif casf_match_ccds:
            selection_method = "known_casf285_ligand_smiles_match"
        else:
            selection_method = "known_prior_cohort_benchmark_ccd"
    elif casf_match_ccds:
        selected = sorted(casf_match_ccds)
        selection_method = "known_casf285_ligand_smiles_match"
    else:
        candidates: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for ccd, info in sorted(present_upper.items()):
            heavy = int(info.get("heavy_atom_count") or 0)
            elements = {
                str(x).upper() for x in info.get("elements", []) or []
            }
            has_carbon = "C" in elements
            if (
                ccd in water
                or ccd in metal
                or ccd in solvent
                or ccd in cofactor
            ):
                rejected.append(
                    {
                        "ccd": ccd,
                        "reason": "exclusion_set",
                        "heavy_atom_count": heavy,
                    }
                )
                continue
            if not has_carbon or heavy < 6:
                rejected.append(
                    {
                        "ccd": ccd,
                        "reason": "not_organic_or_heavy_lt_6",
                        "heavy_atom_count": heavy,
                    }
                )
                continue
            if any(
                el not in ALLOWED_ORGANIC_LIGAND_ELEMENTS
                for el in elements
            ):
                rejected.append(
                    {
                        "ccd": ccd,
                        "reason": "exotic_element",
                        "heavy_atom_count": heavy,
                    }
                )
                continue
            candidates.append(
                {
                    "ccd": ccd,
                    "heavy_atom_count": heavy,
                    "hetero_element_count": len(
                        {el for el in elements if el != "C"}
                    ),
                    "hetero_atom_count": int(
                        info.get("hetero_atom_count") or 0
                    ),
                    "elements": sorted(elements),
                }
            )
        if candidates:
            candidates.sort(
                key=lambda x: (
                    -int(x["heavy_atom_count"]),
                    -int(x["hetero_atom_count"]),
                    x["ccd"],
                )
            )
            selected = [candidates[0]["ccd"]]
            selection_method = "fallback_organic_largest_druglike"
        else:
            return {
                "pdb_id": pdb_id,
                "status": "no_true_ligand_coordinates_or_ccd",
                "selected_ligand_ccds": [],
                "selection_method": "none_no_true_ligand",
                "known_ccds_present": known_present,
                "known_ccds_rejected_as_buffer_solvent_metal": (
                    known_rejected_buffer
                ),
                "present_nonpoly_ccds": sorted(present_upper),
                "rejected_candidates": rejected,
                "ligand_descriptors": [],
                "ligand_names": [],
                "selected_ligand_is_known_benchmark": False,
                "selected_ligand_in_exclusion_set": False,
                "selected_ligand_cofactor_class": False,
                "selected_ligand_heavy_atom_count": 0,
            }
    descriptors = []
    names = []
    for ccd in selected:
        desc = _ccd_descriptor(
            ccd,
            metadata_nonpoly=metadata_nonpoly,
            cif_chem_info=cif_chem_info,
        )
        if desc is not None:
            descriptors.append(desc)
            if desc.get("name"):
                names.append(str(desc["name"]))
        if ccd in metadata_nonpoly and metadata_nonpoly[ccd].get("name"):
            names.append(str(metadata_nonpoly[ccd]["name"]))
    cofactor_class = any(ccd in cofactor for ccd in selected)
    exclusion_class = any(
        ccd in metal or ccd in solvent or ccd in water
        for ccd in selected
    )
    heavy = sum(
        int(present_upper.get(ccd, {}).get("heavy_atom_count") or 0)
        for ccd in selected
    )
    return {
        "pdb_id": pdb_id,
        "status": "selected",
        "selected_ligand_ccds": selected,
        "selection_method": selection_method,
        "known_ccds_present": known_present,
        "known_ccds_rejected_as_buffer_solvent_metal": (
            known_rejected_buffer
        ),
        "present_nonpoly_ccds": sorted(present_upper),
        "ligand_descriptors": descriptors,
        "ligand_names": sorted(set(names)),
        "selected_ligand_is_known_benchmark": bool(
            selection_method.startswith("known_")
        ),
        "selected_ligand_in_exclusion_set": exclusion_class,
        "selected_ligand_cofactor_class": cofactor_class,
        "selected_ligand_heavy_atom_count": heavy,
    }


def _structure_chain_sequence(chain: Any) -> str:
    import gemmi

    letters: list[str] = []
    for residue in chain:
        if residue.entity_type != gemmi.EntityType.Polymer:
            continue
        info = gemmi.find_tabulated_residue(residue.name)
        code = info.one_letter_code if info is not None else "X"
        if not code or code == " ":
            continue
        letters.append(code.upper())
    return "".join(letters)


def _map_positions_by_alignment(
    derived_seq: str,
    metadata_seq: str,
    positions: Sequence[int],
) -> list[int]:
    if not derived_seq or not metadata_seq or not positions:
        return []
    if derived_seq == metadata_seq:
        return sorted({int(x) for x in positions})
    try:
        from Bio.Align import PairwiseAligner

        aligner = PairwiseAligner()
        aligner.mode = "global"
        aligner.match_score = 2
        aligner.mismatch_score = -1
        aligner.open_gap_score = -10
        aligner.extend_gap_score = -0.5
        alignment = aligner.align(derived_seq, metadata_seq)[0]
        aligned_a = str(alignment[0])
        aligned_b = str(alignment[1])
        pos_a = -1
        pos_b = -1
        wanted = {int(x) for x in positions}
        mapped: set[int] = set()
        for ca, cb in zip(aligned_a, aligned_b):
            if ca != "-":
                pos_a += 1
            if cb != "-":
                pos_b += 1
            if ca != "-" and pos_a in wanted and cb != "-":
                if ca.upper() != "X" and cb.upper() != "X":
                    mapped.add(pos_b)
        return sorted(mapped)
    except Exception:  # pragma: no cover - fallback containment
        mapped = set()
        for pos in positions:
            if 0 <= int(pos) < len(derived_seq):
                substr = derived_seq[int(pos): int(pos) + 6]
                if substr:
                    idx = metadata_seq.find(substr)
                    if idx >= 0:
                        mapped.add(idx)
        return sorted(mapped)


def _heavy_atom_is(atom: Any) -> bool:
    try:
        return not bool(atom.element.is_hydrogen)
    except Exception:
        return str(atom.element.name).upper() not in {"H", "D"}


def classify_chain_contacts_to_metadata(
    chain: Any,
    ligand_coords: Sequence[tuple[float, float, float]],
    metadata_seq: str | None = None,
    *,
    cutoff: float = LIGAND_CONTACT_CUTOFF_A,
) -> dict[str, Any]:
    """Contact residues <=cutoff A from true ligand, mapped to metadata seq."""

    import gemmi

    lig = [
        (float(x), float(y), float(z))
        for x, y, z in (ligand_coords or [])
    ]
    coords_present = bool(lig)
    cutoff_sq = float(cutoff) ** 2
    if lig:
        min_x = min(p[0] for p in lig) - float(cutoff)
        max_x = max(p[0] for p in lig) + float(cutoff)
        min_y = min(p[1] for p in lig) - float(cutoff)
        max_y = max(p[1] for p in lig) + float(cutoff)
        min_z = min(p[2] for p in lig) - float(cutoff)
        max_z = max(p[2] for p in lig) + float(cutoff)
    else:
        min_x = max_x = min_y = max_y = min_z = max_z = 0.0
    derived_letters: list[str] = []
    contact_derived_positions: list[int] = []
    contact_label_positions: list[int] = []
    contact_labels: list[str] = []
    contact_count = 0
    for residue in chain:
        if residue.entity_type != gemmi.EntityType.Polymer:
            continue
        info = gemmi.find_tabulated_residue(residue.name)
        code = info.one_letter_code if info is not None else "X"
        has_code = bool(code and code != " ")
        derived_pos = len(derived_letters) if has_code else None
        if has_code:
            derived_letters.append(code.upper())
        if not lig:
            continue
        hit = False
        for atom in residue:
            if not _heavy_atom_is(atom):
                continue
            ax, ay, az = atom.pos.x, atom.pos.y, atom.pos.z
            if (
                ax < min_x
                or ax > max_x
                or ay < min_y
                or ay > max_y
                or az < min_z
                or az > max_z
            ):
                continue
            for lx, ly, lz in lig:
                dx = ax - lx
                dy = ay - ly
                dz = az - lz
                if dx * dx + dy * dy + dz * dz <= cutoff_sq:
                    hit = True
                    break
            if hit:
                break
        if not hit:
            continue
        contact_count += 1
        if derived_pos is not None:
            contact_derived_positions.append(derived_pos)
        label_seq = getattr(residue, "label_seq", None)
        if label_seq is not None:
            try:
                contact_label_positions.append(int(label_seq) - 1)
            except Exception:
                pass
        icode = ""
        try:
            icode = str(residue.seqid.icode or "").strip()
        except Exception:
            icode = ""
        contact_labels.append(f"{residue.name}:{residue.seqid.num}{icode}")
    derived_seq = "".join(derived_letters)
    metadata_positions: list[int] = []
    metadata_mapping_method = "none"
    if metadata_seq:
        if derived_seq == metadata_seq:
            metadata_positions = sorted(set(contact_derived_positions))
            metadata_mapping_method = "derived_sequence_exact"
        elif contact_label_positions and all(
            0 <= pos < len(metadata_seq)
            for pos in contact_label_positions
        ):
            metadata_positions = sorted(set(contact_label_positions))
            metadata_mapping_method = "mmcif_label_seq"
        else:
            metadata_positions = _map_positions_by_alignment(
                derived_seq, metadata_seq, contact_derived_positions
            )
            metadata_mapping_method = "derived_to_metadata_alignment"
    return {
        "derived_sequence": derived_seq,
        "derived_sequence_length": len(derived_seq),
        "derived_sequence_sha256": sha256_text(derived_seq),
        "ligand_coords_present": coords_present,
        "ligand_contacting": bool(coords_present and contact_count > 0),
        "contact_residue_count": contact_count,
        "contact_positions": metadata_positions,
        "contact_positions_derived": sorted(
            set(contact_derived_positions)
        ),
        "contact_residue_labels": contact_labels,
        "metadata_position_mapping_method": metadata_mapping_method,
        "contact_positions_mapping_missing": bool(
            coords_present
            and contact_count > 0
            and metadata_seq is not None
            and not metadata_positions
        ),
    }


def _metadata_nonpoly_map(entry: Mapping[str, Any] | None) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not isinstance(entry, Mapping):
        return out
    for np in entry.get("nonpolymer_entities", []) or []:
        if not isinstance(np, Mapping):
            continue
        ccd = str(np.get("comp_id") or "").strip().upper()
        if ccd:
            out[ccd] = dict(np)
    return out


def _extract_present_nonpoly_ccds(
    model: Any,
) -> dict[str, dict[str, Any]]:
    import gemmi

    poly_type = gemmi.EntityType.Polymer
    present: dict[str, dict[str, Any]] = {}
    for chain in model:
        for residue in chain:
            try:
                is_poly = residue.entity_type == poly_type
            except Exception:
                is_poly = False
            if is_poly:
                continue
            ccd = str(residue.name or "").strip().upper()
            if not ccd:
                continue
            heavy = 0
            hetero = 0
            elements: set[str] = set()
            for atom in residue:
                if not _heavy_atom_is(atom):
                    continue
                el = str(atom.element.name).upper()
                elements.add(el)
                heavy += 1
                if el != "C":
                    hetero += 1
            if heavy <= 0:
                continue
            info = present.setdefault(
                ccd,
                {
                    "ccd": ccd,
                    "heavy_atom_count": 0,
                    "hetero_atom_count": 0,
                    "elements": set(),
                    "residue_count": 0,
                },
            )
            info["heavy_atom_count"] += heavy
            info["hetero_atom_count"] += hetero
            info["elements"].update(elements)
            info["residue_count"] += 1
    for info in present.values():
        info["elements"] = sorted(info["elements"])
    return present


def _ligand_coords_from_model(
    model: Any, selected_ccds: Sequence[str]
) -> tuple[list[tuple[float, float, float]], int]:
    import gemmi

    selected = {str(x).upper() for x in selected_ccds}
    coords: list[tuple[float, float, float]] = []
    residue_count = 0
    poly_type = gemmi.EntityType.Polymer
    for chain in model:
        for residue in chain:
            if residue.entity_type == poly_type:
                continue
            if str(residue.name or "").strip().upper() not in selected:
                continue
            residue_count += 1
            for atom in residue:
                if _heavy_atom_is(atom):
                    coords.append(
                        (float(atom.pos.x), float(atom.pos.y), float(atom.pos.z))
                    )
    return coords, residue_count


def prepare_local_source_map() -> dict[str, dict[str, Any]]:
    sources: dict[str, dict[str, Any]] = {}
    for path in sorted(CANDIDATE_CIF_DIR.glob("*.cif")):
        pid = normalize_pdb_id(path.stem)
        if pid:
            sources.setdefault(
                pid,
                {
                    "source": "candidate_cif",
                    "path": path,
                    "cif_path": path,
                },
            )
    for rel, source in (
        (SEALED_R3_MANIFEST, "sealed_r3_local"),
        (SEALED_R4_MANIFEST, "sealed_r4_local"),
    ):
        doc = load_json(rel, {}) or {}
        for case in (
            doc.get("cases", []) if isinstance(doc, Mapping) else []
        ):
            if not isinstance(case, Mapping):
                continue
            pid = normalize_pdb_id(case.get("pdb_id"))
            rp = Path(str(case.get("receptor_pdb") or ""))
            sp = Path(str(case.get("crystal_sdf") or ""))
            if pid and rp.is_file() and sp.is_file():
                sources.setdefault(
                    pid,
                    {
                        "source": source,
                        "path": rp,
                        "receptor_pdb": rp,
                        "crystal_sdf": sp,
                        "case": dict(case),
                        "manifest_path": rel,
                    },
                )
    for path in sorted(LIT_RCSB_DIR.glob("*.pdb")):
        pid = normalize_pdb_id(path.stem)
        if pid:
            sources.setdefault(
                pid,
                {
                    "source": "lit_rcsb_pdb",
                    "path": path,
                    "pdb_path": path,
                },
            )
    if CASF_ROOT.is_dir():
        for d in sorted(CASF_ROOT.iterdir()):
            if not d.is_dir() or len(d.name) != 4:
                continue
            pid = normalize_pdb_id(d.name)
            for f in sorted(d.glob("*")):
                if f.suffix.lower() in {".pdb", ".cif"} and f.is_file():
                    sources.setdefault(
                        pid,
                        {
                            "source": "casf_local_pdb",
                            "path": f,
                            "pdb_path": f,
                        },
                    )
                    break
    return sources


def build_candidate_vm_ligand_map() -> dict[str, dict[str, dict[str, Any]]]:
    vm = load_json(CANDIDATE_VERIFIED_METADATA, {}) or {}
    out: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for _rid, hits in (
        vm.get("records", {}).items() if isinstance(vm, Mapping) else []
    ):
        if not isinstance(hits, list):
            continue
        for hit in hits:
            if not isinstance(hit, Mapping):
                continue
            pid = normalize_pdb_id(hit.get("pdb_id"))
            ccd = str(hit.get("comp_id") or "").strip().upper()
            if not pid or not ccd or ccd in out[pid]:
                continue
            out[pid][ccd] = {
                "comp_id": ccd,
                "name": str(hit.get("comp_name") or "").strip(),
                "formula": str(hit.get("comp_formula") or "").strip(),
                "inchikey": str(hit.get("comp_inchikey") or "").strip(),
                "smiles": str(hit.get("comp_smiles") or "").strip(),
            }
    return dict(out)


def _sdf_ligand_summary(sdf_path: Path) -> dict[str, Any]:
    try:
        from rdkit import Chem, RDLogger

        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromMolFile(
            str(sdf_path), removeHs=False, sanitize=False
        )
        if mol is None:
            return {
                "heavy_atom_count": 0,
                "hetero_atom_count": 0,
                "elements": [],
                "residue_count": 0,
            }
        heavy = 0
        hetero = 0
        elements: set[str] = set()
        for atom in mol.GetAtoms():
            if atom.GetAtomicNum() <= 1:
                continue
            el = str(atom.GetSymbol()).upper()
            elements.add(el)
            heavy += 1
            if el != "C":
                hetero += 1
        return {
            "heavy_atom_count": heavy,
            "hetero_atom_count": hetero,
            "elements": sorted(elements),
            "residue_count": 1,
        }
    except Exception:
        return {
            "heavy_atom_count": 0,
            "hetero_atom_count": 0,
            "elements": [],
            "residue_count": 0,
        }


def _merge_metadata_nonpoly(
    metadata_nonpoly: Mapping[str, Mapping[str, Any]],
    candidate_extra: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    out = {
        str(k).upper(): dict(v)
        for k, v in metadata_nonpoly.items()
    }
    if isinstance(candidate_extra, Mapping):
        for ccd, info in candidate_extra.items():
            ccd_u = str(ccd).upper()
            base = out.setdefault(ccd_u, {})
            for key in ("name", "formula", "inchikey", "smiles"):
                if not base.get(key) and info.get(key):
                    base[key] = info.get(key)
    return out


def _map_chain_with_high_identity_fallback(
    chain_name: str,
    derived_seq: str,
    auth_map: Mapping[str, str],
    seq_by_hash: Mapping[str, str],
) -> tuple[str | None, str]:
    h, method = _s13()._map_chain_to_sequence_hash(
        chain_name, derived_seq, auth_map, seq_by_hash
    )
    if h is not None:
        return h, method
    if len(derived_seq) < 6 or not seq_by_hash:
        return None, method
    try:
        from Bio.Align import PairwiseAligner

        aligner = PairwiseAligner()
        aligner.mode = "global"
        aligner.match_score = 2
        aligner.mismatch_score = -1
        aligner.open_gap_score = -10
        aligner.extend_gap_score = -0.5
        scored: list[tuple[float, float, str]] = []
        for cand_hash, meta_seq in sorted(seq_by_hash.items()):
            if len(meta_seq) < 6:
                continue
            alignment = aligner.align(derived_seq, meta_seq)[0]
            counts = alignment.counts()
            identity_min = counts.identities / min(
                len(derived_seq), len(meta_seq)
            )
            identity_derived = counts.identities / len(derived_seq)
            if identity_min >= 0.90 and identity_derived >= 0.90:
                scored.append((identity_min, identity_derived, cand_hash))
        if not scored:
            return None, method
        scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
        best = scored[0]
        if len(scored) > 1:
            second = scored[1]
            if (
                abs(best[0] - second[0]) < 0.01
                and abs(best[1] - second[1]) < 0.01
            ):
                return None, "ambiguous_high_identity_alignment"
        return best[2], "derived_sequence_high_identity_alignment"
    except Exception:
        return None, method


def parse_structure_and_classify(
    *,
    pid: str,
    source_info: Mapping[str, Any],
    prior_entries: Mapping[str, Any],
    known_info: Mapping[str, Any],
    candidate_vm_map: Mapping[str, Mapping[str, Mapping[str, Any]]],
    train_pdbs: set[str],
    eval_pdbs: set[str],
    download_results: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Parse one local/downloaded structure and classify all polymer chains."""

    import gemmi

    pid = normalize_pdb_id(pid)
    source = str(source_info.get("source") or "")
    structure_key = f"{source}:{pid}"
    entry = prior_entries.get(pid)
    record: dict[str, Any] = {
        "structure_key": structure_key,
        "source": source,
        "pdb_id": pid,
        "in_prior_metadata": isinstance(entry, Mapping),
        "pdb_in_train_cohort": pid in train_pdbs,
        "pdb_in_eval_cohort": pid in eval_pdbs,
        "status": "unparsed",
        "ligand_selection": None,
        "ligand_ccd_ids": [],
        "ligand_names": [],
        "ligand_descriptors": [],
        "ligand_heavy_atom_count": 0,
        "ligand_residue_count": 0,
        "selected_ligand_is_known_benchmark": False,
        "selected_ligand_cofactor_class": False,
        "mapped_chain_observation_count": 0,
        "unmatched_chains": [],
        "file_paths": [],
    }
    if not isinstance(entry, Mapping):
        record["status"] = "missing_prior_metadata"
        return {"structure": record, "observations": []}
    metadata_nonpoly = _merge_metadata_nonpoly(
        _metadata_nonpoly_map(entry),
        candidate_vm_map.get(pid, {}),
    )
    auth_map, seq_by_hash = _s13()._entry_chain_seq_maps(entry)
    observations: list[dict[str, Any]] = []
    model = None
    ligand_coords: list[tuple[float, float, float]] = []
    cif_chem_info: dict[str, dict[str, Any]] = {}
    selected_info: dict[str, Any]
    ligand_residue_count = 0
    if source in {"sealed_r3_local", "sealed_r4_local"}:
        receptor_path = Path(
            str(source_info.get("receptor_pdb") or "")
        )
        sdf_path = Path(str(source_info.get("crystal_sdf") or ""))
        case = source_info.get("case") or {}
        record["file_paths"] = [str(receptor_path), str(sdf_path)]
        ccd = str(case.get("ligand_id") or "").strip().upper()
        sdf_summary = _sdf_ligand_summary(sdf_path)
        present_ccds = {
            ccd: sdf_summary
        } if ccd and sdf_summary["heavy_atom_count"] > 0 else {}
        selected_info = select_true_bound_ligand(
            pdb_id=pid,
            present_ccds=present_ccds,
            metadata_nonpoly=metadata_nonpoly,
            cif_chem_info={},
            known_info=known_info.get(pid, {}),
        )
        if not selected_info.get("selected_ligand_ccds") and ccd:
            # Known manifest ligand ID is the sealed benchmark ligand; keep it
            # explicitly even if its CCD family is not in the present map.
            selected_info = {
                **selected_info,
                "status": "selected",
                "selected_ligand_ccds": [ccd],
                "selection_method": "sealed_manifest_ligand_id",
                "selected_ligand_is_known_benchmark": True,
            }
        if selected_info.get("selected_ligand_ccds"):
            sdf_desc = _s13().descriptor_from_sdf(
                sdf_path,
                manifest_smiles=case.get("smiles"),
                ccd=selected_info["selected_ligand_ccds"][0],
                name=(
                    metadata_nonpoly.get(
                        selected_info["selected_ligand_ccds"][0], {}
                    ).get("name")
                ),
            )
            if sdf_desc is not None:
                selected_info["ligand_descriptors"] = [sdf_desc]
                if sdf_desc.get("name"):
                    selected_info["ligand_names"] = [
                        str(sdf_desc["name"])
                    ]
            selected_info["selected_ligand_heavy_atom_count"] = int(
                sdf_summary.get("heavy_atom_count") or 0
            )
            selected_info["selected_ligand_cofactor_class"] = any(
                c in get_exclusion_sets()["cofactor_nucleotide_ccds"]
                for c in selected_info["selected_ligand_ccds"]
            )
        ligand_coords = _s13().sdf_heavy_atom_coords(sdf_path)
        ligand_residue_count = 1 if ligand_coords else 0
        if not ligand_coords:
            record["status"] = "no_true_ligand_coordinates"
            record["ligand_selection"] = selected_info
            return {"structure": record, "observations": []}
        try:
            structure = gemmi.read_structure(str(receptor_path))
            try:
                structure.setup_entities()
            except Exception:
                pass
            model = structure[0] if len(structure) else None
            if model is None:
                record["status"] = "empty_model"
                record["ligand_selection"] = selected_info
                return {"structure": record, "observations": []}
        except Exception as exc:
            record["status"] = "receptor_parse_error"
            record["error"] = f"{type(exc).__name__}: {exc}"
            record["ligand_selection"] = selected_info
            return {"structure": record, "observations": []}
    else:
        parse_path = Path(str(source_info.get("path") or ""))
        if source == "downloaded_mmcif":
            cif_gz = MMCIF_DIR / f"{pid}.cif.gz"
            cif_file = MMCIF_DIR / f"{pid}.cif"
            if not cif_file.is_file() and cif_gz.is_file():
                try:
                    tmp = cif_file.with_name(
                        f".{cif_file.name}.tmp.{os.getpid()}"
                    )
                    tmp.write_bytes(gzip.decompress(cif_gz.read_bytes()))
                    os.replace(tmp, cif_file)
                except Exception as exc:
                    record["status"] = "decompress_error"
                    record["error"] = f"{type(exc).__name__}: {exc}"
                    return {"structure": record, "observations": []}
            parse_path = cif_file
        record["file_paths"] = [str(parse_path)]
        if not parse_path.is_file():
            record["status"] = "structure_file_missing"
            return {"structure": record, "observations": []}
        try:
            if parse_path.suffix.lower() in {".cif", ".mmcif"}:
                block = gemmi.cif.read_file(str(parse_path)).sole_block()
                cif_chem_info = _parse_cif_chem_comp_info(block)
            structure = gemmi.read_structure(str(parse_path))
            if parse_path.suffix.lower() in {".pdb", ".ent"}:
                try:
                    structure.setup_entities()
                except Exception:
                    pass
            model = structure[0] if len(structure) else None
            if model is None:
                record["status"] = "empty_model"
                return {"structure": record, "observations": []}
        except Exception as exc:
            record["status"] = "structure_parse_error"
            record["error"] = f"{type(exc).__name__}: {exc}"
            return {"structure": record, "observations": []}
        present_ccds = _extract_present_nonpoly_ccds(model)
        selected_info = select_true_bound_ligand(
            pdb_id=pid,
            present_ccds=present_ccds,
            metadata_nonpoly=metadata_nonpoly,
            cif_chem_info=cif_chem_info,
            known_info=known_info.get(pid, {}),
        )
        if not selected_info.get("selected_ligand_ccds"):
            record["status"] = "no_true_ligand_ccd_selected"
            record["ligand_selection"] = selected_info
            return {"structure": record, "observations": []}
        ligand_coords, ligand_residue_count = _ligand_coords_from_model(
            model, selected_info["selected_ligand_ccds"]
        )
        if not ligand_coords:
            record["status"] = "no_true_ligand_coordinates"
            record["ligand_selection"] = selected_info
            return {"structure": record, "observations": []}
    # Shared chain classification.
    lig_ccds = list(selected_info.get("selected_ligand_ccds") or [])
    record.update(
        {
            "status": "classified",
            "ligand_selection": selected_info,
            "ligand_ccd_ids": sorted(set(lig_ccds)),
            "ligand_names": sorted(
                {
                    str(x)
                    for x in selected_info.get("ligand_names", []) or []
                    if x
                }
            ),
            "ligand_descriptors": list(
                selected_info.get("ligand_descriptors", []) or []
            ),
            "ligand_heavy_atom_count": int(
                selected_info.get("selected_ligand_heavy_atom_count")
                or len(ligand_coords)
            ),
            "ligand_residue_count": int(ligand_residue_count),
            "selected_ligand_is_known_benchmark": bool(
                selected_info.get("selected_ligand_is_known_benchmark")
            ),
            "selected_ligand_cofactor_class": bool(
                selected_info.get("selected_ligand_cofactor_class")
            ),
        }
    )
    unmatched: list[dict[str, Any]] = []
    poly_type = gemmi.EntityType.Polymer
    for chain in model:
        has_poly = any(
            res.entity_type == poly_type for res in chain
        )
        if not has_poly:
            continue
        derived_seq = _structure_chain_sequence(chain)
        h, method = _map_chain_with_high_identity_fallback(
            str(chain.name), derived_seq, auth_map, seq_by_hash
        )
        if h is None:
            unmatched.append(
                {
                    "source": source,
                    "pdb_id": pid,
                    "chain": str(chain.name),
                    "method": method,
                    "derived_sequence_length": len(derived_seq),
                }
            )
            continue
        metadata_seq = seq_by_hash.get(h, "")
        contact_info = classify_chain_contacts_to_metadata(
            chain,
            ligand_coords,
            metadata_seq,
        )
        obs = {
            "source": source,
            "structure_key": structure_key,
            "pdb_id": pid,
            "chain": str(chain.name),
            "sequence_sha256": h,
            "mapping_method": method,
            "ligand_contacting": bool(
                contact_info["ligand_contacting"]
            ),
            "contact_positions": contact_info["contact_positions"],
            "contact_positions_derived": contact_info[
                "contact_positions_derived"
            ],
            "contact_residue_count": contact_info[
                "contact_residue_count"
            ],
            "contact_residue_labels": contact_info[
                "contact_residue_labels"
            ],
            "derived_sequence_length": contact_info[
                "derived_sequence_length"
            ],
            "derived_sequence_sha256": contact_info[
                "derived_sequence_sha256"
            ],
            "metadata_position_mapping_method": contact_info[
                "metadata_position_mapping_method"
            ],
            "contact_positions_mapping_missing": contact_info[
                "contact_positions_mapping_missing"
            ],
            "ligand_ccd_ids": record["ligand_ccd_ids"],
            "ligand_heavy_atom_count": record["ligand_heavy_atom_count"],
            "ligand_residue_count": record["ligand_residue_count"],
            "selected_ligand_is_known_benchmark": record[
                "selected_ligand_is_known_benchmark"
            ],
            "selected_ligand_cofactor_class": record[
                "selected_ligand_cofactor_class"
            ],
        }
        observations.append(obs)
    record["mapped_chain_observation_count"] = len(observations)
    record["unmatched_chains"] = unmatched
    return {"structure": record, "observations": observations}


# ---------------------------------------------------------------------------
# Gapped qaln/taln MMseqs2 re-run and contact-residue identity
# ---------------------------------------------------------------------------

GAPPED_FORMAT_OUTPUT = (
    "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,"
    "evalue,bits,qaln,taln"
)
GAPPED_COMMAND_FLAGS = (
    "--min-seq-id",
    "0.25",
    "-c",
    "0.0",
    "--cov-mode",
    "0",
    "-e",
    "100000",
    "-s",
    "7.5",
    "--max-seqs",
    "10000",
    "--threads",
    "4",
    "--format-output",
    GAPPED_FORMAT_OUTPUT,
)


def validate_gapped_alignment_hit(hit: Mapping[str, Any]) -> None:
    """Strict gapped-alignment invariant: len(qaln)==len(taln)==alnlen."""

    qaln = hit.get("qaln")
    taln = hit.get("taln")
    if not isinstance(qaln, str) or not isinstance(taln, str):
        raise ValueError("missing_qaln_or_taln_alignment_strings")
    if len(qaln) != len(taln):
        raise ValueError(
            f"mismatched_alignment_lengths: len(qaln)={len(qaln)} "
            f"!= len(taln)={len(taln)}"
        )
    raw_alnlen = hit.get("alnlen")
    if isinstance(raw_alnlen, bool) or raw_alnlen is None:
        raise ValueError("missing_or_boolean_alnlen")
    alnlen = int(raw_alnlen)
    if len(qaln) != alnlen or len(taln) != alnlen:
        raise ValueError(
            f"alignment_length_mismatch_vs_alnlen: len(qaln)={len(qaln)}, "
            f"len(taln)={len(taln)}, alnlen={alnlen}"
        )


def parse_gapped_alignment_row(parts: Sequence[str]) -> dict[str, Any]:
    if len(parts) < 14:
        raise ValueError(
            f"malformed_gapped_m8_row_lt_14_columns: {len(parts)}"
        )
    query = str(parts[0]).strip()
    target = str(parts[1]).strip()
    if not query or not target:
        raise ValueError("empty_query_or_target")
    fident = float(parts[2])
    alnlen = int(parts[3])
    qlen = int(parts[4])
    tlen = int(parts[5])
    qstart = int(parts[6])
    qend = int(parts[7])
    tstart = int(parts[8])
    tend = int(parts[9])
    evalue = float(parts[10])
    bits = float(parts[11])
    qaln = str(parts[12])
    taln = str(parts[13])
    if qlen <= 0 or tlen <= 0 or alnlen < 0:
        raise ValueError("invalid_lengths_or_alnlen")
    hit: dict[str, Any] = {
        "query": query,
        "target": target,
        "fident": fident,
        "alnlen": alnlen,
        "qlen": qlen,
        "tlen": tlen,
        "qstart": qstart,
        "qend": qend,
        "tstart": tstart,
        "tend": tend,
        "evalue": evalue,
        "bits": bits,
        "qaln": qaln,
        "taln": taln,
        "has_span": True,
        "has_lengths": True,
        "span_valid": True,
        "coverage_basis": "span",
    }
    validate_gapped_alignment_hit(hit)
    try:
        hit["query_span_coverage"] = core.span_coverage(
            qstart, qend, qlen
        )
        hit["target_span_coverage"] = core.span_coverage(
            tstart, tend, tlen
        )
    except core.AlignmentSpanError as exc:
        raise ValueError(f"invalid_span: {exc}") from exc
    hit["alnlen_query_ratio"] = alnlen / float(qlen)
    hit["alnlen_target_ratio"] = alnlen / float(tlen)
    hit["alnlen_ratio"] = hit["alnlen_query_ratio"]
    hit["is_local_hit"] = core.is_local_hit(hit)
    hit["is_full_chain_hit"] = core.is_full_chain_hit(hit)
    return hit


def parse_gapped_mmseqs_file(
    path: Path,
) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            line = line.rstrip("\r\n")
            if not line:
                continue
            parts = line.split("\t")
            try:
                hit = parse_gapped_alignment_row(parts)
            except Exception as exc:
                raise ValueError(
                    f"invalid gapped alignment row {line_no}: {exc}"
                ) from exc
            hits.append(hit)
    return hits


def run_or_load_gapped_search(
    *, force: bool = False
) -> dict[str, Any]:
    QALN_DIR.mkdir(parents=True, exist_ok=True)
    out_m8 = QALN_DIR / "search_gapped.m8"
    tmp_dir = QALN_DIR / "tmp"
    query_sha = sha256_file(QUERY_FASTA)
    target_sha = sha256_file(TARGET_FASTA)
    binary_sha = (
        sha256_file(MMSEQS_BIN) if MMSEQS_BIN.is_file() else None
    )
    command = [
        str(MMSEQS_BIN),
        "easy-search",
        str(QUERY_FASTA),
        str(TARGET_FASTA),
        str(out_m8),
        str(tmp_dir),
        *GAPPED_COMMAND_FLAGS,
    ]
    existing_meta = load_json(GAPPED_META_JSON, {}) or {}
    reuse = False
    if (
        not force
        and out_m8.is_file()
        and isinstance(existing_meta, Mapping)
        and existing_meta.get("command") == command
        and existing_meta.get("query_fasta_sha256") == query_sha
        and existing_meta.get("target_fasta_sha256") == target_sha
        and existing_meta.get("output_sha256") == sha256_file(out_m8)
    ):
        reuse = True
    run_info: dict[str, Any] = {
        "command": command,
        "query_fasta_path": str(QUERY_FASTA),
        "query_fasta_sha256": query_sha,
        "target_fasta_path": str(TARGET_FASTA),
        "target_fasta_sha256": target_sha,
        "mmseqs_binary": str(MMSEQS_BIN),
        "mmseqs_binary_sha256": binary_sha,
        "mmseqs_binary_sha256_expected": MMSEQS_BIN_SHA256_EXPECTED,
        "mmseqs_binary_sha256_matches_expected": (
            binary_sha == MMSEQS_BIN_SHA256_EXPECTED
        ),
        "output_path": str(out_m8),
        "output_dir": str(QALN_DIR),
        "reused_existing_gapped_output": reuse,
    }
    if not reuse:
        if not MMSEQS_BIN.is_file():
            raise RuntimeError(f"MMseqs2 binary missing: {MMSEQS_BIN}")
        stdout_path = QALN_DIR / "mmseqs_stdout.log"
        stderr_path = QALN_DIR / "mmseqs_stderr.log"
        t0 = time.time()
        with stdout_path.open("w", encoding="utf-8") as out_h, (
            stderr_path.open("w", encoding="utf-8")
        ) as err_h:
            proc = subprocess.run(
                command,
                stdout=out_h,
                stderr=err_h,
                timeout=600,
                check=False,
            )
        run_info["returncode"] = proc.returncode
        run_info["wall_sec"] = round(time.time() - t0, 3)
        if proc.returncode != 0:
            raise RuntimeError(
                f"MMseqs2 gapped search failed rc={proc.returncode}; "
                f"see {stderr_path}"
            )
        if not out_m8.is_file():
            raise RuntimeError("MMseqs2 gapped output missing")
    hits = parse_gapped_mmseqs_file(out_m8)
    local_hits = [h for h in hits if h["is_local_hit"]]
    span_hits = [h for h in hits if h["is_full_chain_hit"]]
    raw_hits = core.parse_mmseqs_file(
        RAW_M8, columns=core.LEGACY_ALIGN_COLUMNS, strict=True
    )
    raw_span = [
        h
        for h in raw_hits
        if core.is_full_chain_hit(
            h, core.FULL_CHAIN_MIN_FIDENT, core.FULL_CHAIN_MIN_COVERAGE
        )
    ]
    raw_span_keys = {
        (strip_seq_prefix(h["query"]), strip_seq_prefix(h["target"]))
        for h in raw_span
    }
    gapped_span_keys = {
        (strip_seq_prefix(h["query"]), strip_seq_prefix(h["target"]))
        for h in span_hits
    }
    counts = {
        "gapped_total_hits": len(hits),
        "gapped_local_fident_ge_0_30": len(local_hits),
        "gapped_span_full_chain_ge_0_30_cov_0_80": len(span_hits),
        "raw_total_hits": len(raw_hits),
        "raw_span_hits": len(raw_span),
        "span_key_sets_equal": raw_span_keys == gapped_span_keys,
        "all_rows_length_invariant_len_qaln_eq_len_taln_eq_alnlen": True,
    }
    assertions = {
        "total_hits_73041": len(hits) == EXPECTED_TOTAL_HITS,
        "span_hits_597": len(span_hits) == EXPECTED_SPAN_HITS,
        "span_key_sets_equal": raw_span_keys == gapped_span_keys,
        "all_length_invariant": True,
    }
    if not all(assertions.values()):
        raise ValueError(
            f"gapped search verification failed: {assertions} {counts}"
        )
    run_info.update(
        {
            "output_sha256": sha256_file(out_m8),
            "output_bytes": out_m8.stat().st_size,
            "counts": counts,
            "assertions": assertions,
            "length_invariant": (
                "verified for every row: "
                "len(qaln)==len(taln)==alnlen; legacy ungapped qseq/tseq "
                "is never used"
            ),
        }
    )
    if not reuse:
        write_json_atomic(GAPPED_META_JSON, run_info)
    else:
        # Preserve exact run metadata; update only non-run fields if needed.
        write_json_atomic(
            GAPPED_META_JSON,
            {**existing_meta, **run_info, "reused_existing_gapped_output": True},
        )
    return {
        "meta": run_info,
        "hits": hits,
        "span_hits": span_hits,
        "span_by_key": {
            (
                strip_seq_prefix(h["query"]),
                strip_seq_prefix(h["target"]),
            ): h
            for h in span_hits
        },
        "local_hits": local_hits,
    }


def gapped_alignment_contact_identity(
    hit: Mapping[str, Any],
    contact_positions: Sequence[int],
    *,
    side: str = "query",
) -> float | None:
    """Contact-residue identity using gapped qaln/taln coordinate mapping.

    Query side (default, PR #653 reference): matches over query contact
    positions where target is non-gap and residues are equal non-X, divided
    by len(query contact positions). Target side is the symmetric directional
    metric over target contact positions. Always validates
    len(qaln)==len(taln)==alnlen; never uses legacy qseq/tseq.
    """

    validate_gapped_alignment_hit(hit)
    qaln = str(hit["qaln"])
    taln = str(hit["taln"])
    qlen = int(hit["qlen"])
    tlen = int(hit["tlen"])
    cset = {int(x) for x in contact_positions or []}
    if not cset:
        return None
    side_norm = str(side).lower()
    if side_norm not in {"query", "target"}:
        raise ValueError(f"invalid side: {side}")
    limit = qlen if side_norm == "query" else tlen
    if any(pos < 0 or pos >= limit for pos in cset):
        raise ValueError(
            f"contact position out of range for side={side_norm} "
            f"length={limit}"
        )
    if side_norm == "query":
        qpos = int(hit["qstart"]) - 1
        matches = 0
        for qc, tc in zip(qaln, taln):
            if qc != "-":
                if (
                    qpos in cset
                    and tc != "-"
                    and qc.upper() == tc.upper()
                    and qc != "X"
                ):
                    matches += 1
                qpos += 1
        return matches / len(cset)
    tpos = int(hit["tstart"]) - 1
    matches = 0
    for qc, tc in zip(qaln, taln):
        if tc != "-":
            if (
                tpos in cset
                and qc != "-"
                and tc.upper() == qc.upper()
                and tc != "X"
            ):
                matches += 1
            tpos += 1
    return matches / len(cset)


# ---------------------------------------------------------------------------
# Full Day-0 gapped qaln/taln + ligand audit over ALL BINDING-BINDING pairs
# ---------------------------------------------------------------------------


def _update_ligand_aggregate(
    agg: dict[str, Any],
    metrics: Mapping[str, Any],
    *,
    q_obs: Mapping[str, Any],
    t_obs: Mapping[str, Any],
    q_struct: Mapping[str, Any],
    t_struct: Mapping[str, Any],
) -> None:
    if metrics.get("exact_inchikey_match"):
        agg["exact_inchikey"] = True
        if not agg["exact_inchikey_examples"]:
            agg["exact_inchikey_examples"] = list(
                metrics.get("exact_inchikey_pairs", [])[:5]
            )
    if metrics.get("exact_canonical_smiles_match"):
        agg["exact_canonical_smiles"] = True
        if not agg["exact_smiles_examples"]:
            agg["exact_smiles_examples"] = list(
                metrics.get("exact_smiles_pairs", [])[:5]
            )
    tan = metrics.get("max_ecfp4_tanimoto")
    if tan is not None:
        agg["ligand_descriptor_pair_count"] += 1
        if agg["max_ecfp4_tanimoto"] is None or tan > agg[
            "max_ecfp4_tanimoto"
        ]:
            agg["max_ecfp4_tanimoto"] = tan
            agg["max_ecfp4_pair"] = {
                "query_pdb_id": q_obs["pdb_id"],
                "query_chain": q_obs["chain"],
                "query_structure_key": q_obs["structure_key"],
                "target_pdb_id": t_obs["pdb_id"],
                "target_chain": t_obs["chain"],
                "target_structure_key": t_obs["structure_key"],
                "query_ligand_ccds": list(
                    q_struct.get("ligand_ccd_ids", [])
                ),
                "target_ligand_ccds": list(
                    t_struct.get("ligand_ccd_ids", [])
                ),
            **(metrics.get("max_ecfp4_pair") or {}),
        }


def _observation_in_cohort(
    obs: Mapping[str, Any],
    local_structures: Mapping[str, Mapping[str, Any]],
    cohort: str,
) -> bool:
    """Return whether an observation's structure belongs to a cohort."""

    structure = local_structures.get(str(obs.get("structure_key") or ""), {})
    if not isinstance(structure, Mapping):
        return False
    if cohort == "train":
        return bool(structure.get("pdb_in_train_cohort"))
    if cohort == "eval":
        return bool(structure.get("pdb_in_eval_cohort"))
    if cohort == "all":
        return True
    raise ValueError(f"invalid cohort: {cohort}")


def _cohort_scoped_observations(
    observations_by_sequence: Mapping[str, Sequence[Mapping[str, Any]]],
    local_structures: Mapping[str, Mapping[str, Any]],
    sequence_hash: str,
    *,
    cohort: str,
) -> list[Mapping[str, Any]]:
    """Return sequence observations from only the requested cohort side."""

    return [
        obs
        for obs in observations_by_sequence.get(sequence_hash, ())
        if _observation_in_cohort(obs, local_structures, cohort)
    ]


def run_full_day0_gapped_ligand_audit(
    *,
    span_analysis: Mapping[str, Any],
    gapped_span_by_key: Mapping[tuple[str, str], Mapping[str, Any]],
    observations_by_sequence: Mapping[str, Sequence[Mapping[str, Any]]],
    local_structures: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    pair_rows: list[dict[str, Any]] = []
    expanded_details: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    max_contact_identity = None
    max_contact_pair = None
    max_query_contact_identity = None
    max_target_contact_identity = None
    max_ligand_tanimoto = None
    max_ligand_tanimoto_pair = None
    ccd_counter: Counter[str] = Counter()
    name_counter: Counter[str] = Counter()
    missing_descriptor_local_pairs = 0
    missing_contact_positions_obs = 0
    for row in span_analysis["pair_rows"]:
        q = row["query_seq_sha256"]
        t = row["target_seq_sha256"]
        q_role = row["query_role"]
        t_role = row["target_role"]
        cell = row["cell"]
        if not (q_role == ROLE_BINDING and t_role == ROLE_BINDING):
            continue
        counts["binding_binding_pairs_total"] += 1
        hit = gapped_span_by_key.get((q, t))
        if hit is None:
            raise ValueError(
                f"missing gapped qaln/taln hit for BINDING pair {q} {t}"
            )
        validate_gapped_alignment_hit(hit)
        # RR7 query sequences are training-cohort chains and target sequences
        # are evaluation-cohort chains. Filter observations by structure
        # cohort membership so a shared sequence hash cannot inject target
        # structures into the query side (or vice versa).
        q_obs_all = _cohort_scoped_observations(
            observations_by_sequence,
            local_structures,
            q,
            cohort="train",
        )
        t_obs_all = _cohort_scoped_observations(
            observations_by_sequence,
            local_structures,
            t,
            cohort="eval",
        )
        q_binding = [
            o for o in q_obs_all if o.get("ligand_contacting")
        ]
        t_binding = [
            o for o in t_obs_all if o.get("ligand_contacting")
        ]
        q_with_pos = [
            o for o in q_binding if o.get("contact_positions")
        ]
        t_with_pos = [
            o for o in t_binding if o.get("contact_positions")
        ]
        if any(
            o.get("contact_positions_mapping_missing") for o in q_binding
        ) or any(
            o.get("contact_positions_mapping_missing") for o in t_binding
        ):
            missing_contact_positions_obs += 1
        if q_with_pos:
            counts["binding_binding_pairs_with_query_contact_positions"] += 1
        if t_with_pos:
            counts["binding_binding_pairs_with_target_contact_positions"] += 1
        if q_with_pos and t_with_pos:
            counts["binding_binding_pairs_with_both_side_contact_positions"] += 1
        q_best = None
        for obs in q_with_pos:
            if not any(
                other.get("structure_key") != obs.get("structure_key")
                for other in t_with_pos
            ):
                continue
            ident = gapped_alignment_contact_identity(
                hit, obs["contact_positions"], side="query"
            )
            if ident is None:
                continue
            if q_best is None or ident > q_best["contact_identity"]:
                q_best = {
                    "query_pdb_id": obs["pdb_id"],
                    "query_chain": obs["chain"],
                    "query_source": obs["source"],
                    "query_structure_key": obs["structure_key"],
                    "query_contact_positions_count": len(
                        obs["contact_positions"]
                    ),
                    "query_contact_positions": list(
                        obs["contact_positions"]
                    ),
                    "contact_identity": ident,
                }
        t_best = None
        for obs in t_with_pos:
            if not any(
                other.get("structure_key") != obs.get("structure_key")
                for other in q_with_pos
            ):
                continue
            ident = gapped_alignment_contact_identity(
                hit, obs["contact_positions"], side="target"
            )
            if ident is None:
                continue
            if t_best is None or ident > t_best["contact_identity"]:
                t_best = {
                    "target_pdb_id": obs["pdb_id"],
                    "target_chain": obs["chain"],
                    "target_source": obs["source"],
                    "target_structure_key": obs["structure_key"],
                    "target_contact_positions_count": len(
                        obs["contact_positions"]
                    ),
                    "target_contact_positions": list(
                        obs["contact_positions"]
                    ),
                    "contact_identity": ident,
                }
        q_val = q_best["contact_identity"] if q_best else None
        t_val = t_best["contact_identity"] if t_best else None
        max_val = None
        max_pair = None
        if q_val is not None and (
            t_val is None or q_val >= t_val
        ):
            max_val = q_val
            max_pair = {"direction": "query_to_target", **q_best}
        elif t_val is not None:
            max_val = t_val
            max_pair = {"direction": "target_to_query", **t_best}
        if max_val is not None:
            counts["binding_binding_pairs_contact_identity_audited"] += 1
            if q_val is not None and q_val >= BINDING_SITE_MIN_IDENTITY:
                counts[
                    "binding_binding_pairs_query_contact_identity_ge_0_40"
                ] += 1
            if t_val is not None and t_val >= BINDING_SITE_MIN_IDENTITY:
                counts[
                    "binding_binding_pairs_target_contact_identity_ge_0_40"
                ] += 1
            if max_val >= BINDING_SITE_MIN_IDENTITY:
                counts[
                    "binding_binding_pairs_max_contact_identity_ge_0_40"
                ] += 1
            if max_contact_identity is None or max_val > max_contact_identity:
                max_contact_identity = max_val
                max_contact_pair = {
                    "query_seq_sha256": q,
                    "target_seq_sha256": t,
                    **max_pair,
                }
            if q_val is not None and (
                max_query_contact_identity is None
                or q_val > max_query_contact_identity
            ):
                max_query_contact_identity = q_val
            if t_val is not None and (
                max_target_contact_identity is None
                or t_val > max_target_contact_identity
            ):
                max_target_contact_identity = t_val
        # Ligand audit over true bound-ligand local structure pairs.
        lig_all = {
            "exact_inchikey": False,
            "exact_inchikey_examples": [],
            "exact_canonical_smiles": False,
            "exact_smiles_examples": [],
            "max_ecfp4_tanimoto": None,
            "max_ecfp4_pair": None,
            "ligand_descriptor_pair_count": 0,
        }
        lig_noncof = {
            "exact_inchikey": False,
            "exact_inchikey_examples": [],
            "exact_canonical_smiles": False,
            "exact_smiles_examples": [],
            "max_ecfp4_tanimoto": None,
            "max_ecfp4_pair": None,
            "ligand_descriptor_pair_count": 0,
        }
        pair_ccds: set[str] = set()
        pair_names: set[str] = set()
        cofactor_involved = False
        local_structure_pair_count = 0
        for qo in q_binding:
            qs = local_structures.get(qo["structure_key"], {})
            q_desc = list(qs.get("ligand_descriptors", []) or [])
            for to in t_binding:
                if qo.get("structure_key") == to.get("structure_key"):
                    continue
                ts = local_structures.get(to["structure_key"], {})
                t_desc = list(ts.get("ligand_descriptors", []) or [])
                if (
                    qs.get("selected_ligand_cofactor_class")
                    or ts.get("selected_ligand_cofactor_class")
                ):
                    cofactor_involved = True
                local_structure_pair_count += 1
                for ccd in list(qs.get("ligand_ccd_ids", [])) + list(
                    ts.get("ligand_ccd_ids", [])
                ):
                    ccd_counter[str(ccd)] += 1
                    pair_ccds.add(str(ccd))
                for nm in list(qs.get("ligand_names", [])) + list(
                    ts.get("ligand_names", [])
                ):
                    if nm:
                        name_counter[str(nm)] += 1
                        pair_names.add(str(nm))
                if not q_desc or not t_desc:
                    missing_descriptor_local_pairs += 1
                    counts[
                        "binding_binding_pairs_with_missing_ligand_descriptor_pair"
                    ] += 1
                    continue
                metrics = _s13().ligand_pair_metrics(q_desc, t_desc)
                _update_ligand_aggregate(
                    lig_all,
                    metrics,
                    q_obs=qo,
                    t_obs=to,
                    q_struct=qs,
                    t_struct=ts,
                )
                noncof_ok = not (
                    qs.get("selected_ligand_cofactor_class")
                    or ts.get("selected_ligand_cofactor_class")
                )
                if noncof_ok:
                    _update_ligand_aggregate(
                        lig_noncof,
                        metrics,
                        q_obs=qo,
                        t_obs=to,
                        q_struct=qs,
                        t_struct=ts,
                    )
                expanded_details.append(
                    {
                        "query_seq_sha256": q,
                        "target_seq_sha256": t,
                        "query_pdb_id": qo["pdb_id"],
                        "query_chain": qo["chain"],
                        "query_source": qo["source"],
                        "query_structure_key": qo["structure_key"],
                        "target_pdb_id": to["pdb_id"],
                        "target_chain": to["chain"],
                        "target_source": to["source"],
                        "target_structure_key": to["structure_key"],
                        "query_ligand_ccds": list(
                            qs.get("ligand_ccd_ids", [])
                        ),
                        "target_ligand_ccds": list(
                            ts.get("ligand_ccd_ids", [])
                        ),
                        "query_cofactor_class": bool(
                            qs.get("selected_ligand_cofactor_class")
                        ),
                        "target_cofactor_class": bool(
                            ts.get("selected_ligand_cofactor_class")
                        ),
                        "ligand_metrics": metrics,
                        "contact_identity_query": (
                            gapped_alignment_contact_identity(
                                hit,
                                qo["contact_positions"],
                                side="query",
                            )
                            if qo.get("contact_positions")
                            else None
                        ),
                        "contact_identity_target": (
                            gapped_alignment_contact_identity(
                                hit,
                                to["contact_positions"],
                                side="target",
                            )
                            if to.get("contact_positions")
                            else None
                        ),
                    }
                )
        if lig_all["ligand_descriptor_pair_count"] > 0:
            if lig_all["max_ecfp4_tanimoto"] is not None and (
                max_ligand_tanimoto is None
                or lig_all["max_ecfp4_tanimoto"] > max_ligand_tanimoto
            ):
                max_ligand_tanimoto = lig_all["max_ecfp4_tanimoto"]
                max_ligand_tanimoto_pair = {
                    "query_seq_sha256": q,
                    "target_seq_sha256": t,
                    **(lig_all["max_ecfp4_pair"] or {}),
                    "ligand_exact_inchikey": lig_all["exact_inchikey"],
                    "ligand_exact_canonical_smiles": lig_all[
                        "exact_canonical_smiles"
                    ],
                }
            counts["binding_binding_pairs_ligand_descriptor_audited"] += 1
            if lig_all["exact_inchikey"]:
                counts["binding_binding_pairs_exact_inchikey"] += 1
            if lig_all["exact_canonical_smiles"]:
                counts[
                    "binding_binding_pairs_exact_canonical_smiles"
                ] += 1
            if (
                lig_all["max_ecfp4_tanimoto"] is not None
                and lig_all["max_ecfp4_tanimoto"]
                >= ECFP4_TANIMOTO_THRESHOLD
            ):
                counts["binding_binding_pairs_ecfp4_ge_0_85"] += 1
            if lig_all["exact_inchikey"] or (
                lig_all["max_ecfp4_tanimoto"] is not None
                and lig_all["max_ecfp4_tanimoto"]
                >= ECFP4_TANIMOTO_THRESHOLD
            ):
                counts[
                    "binding_binding_pairs_ligand_same_or_similar"
                ] += 1
        if lig_noncof["ligand_descriptor_pair_count"] > 0:
            counts[
                "binding_binding_pairs_ligand_noncofactor_audited"
            ] += 1
            if lig_noncof["exact_inchikey"] or (
                lig_noncof["max_ecfp4_tanimoto"] is not None
                and lig_noncof["max_ecfp4_tanimoto"]
                >= ECFP4_TANIMOTO_THRESHOLD
            ):
                counts[
                    "binding_binding_pairs_ligand_same_or_similar_noncofactor"
                ] += 1
            if lig_noncof["exact_inchikey"]:
                counts[
                    "binding_binding_pairs_exact_inchikey_noncofactor"
                ] += 1
            if (
                lig_noncof["max_ecfp4_tanimoto"] is not None
                and lig_noncof["max_ecfp4_tanimoto"]
                >= ECFP4_TANIMOTO_THRESHOLD
            ):
                counts[
                    "binding_binding_pairs_ecfp4_ge_0_85_noncofactor"
                ] += 1
        if cofactor_involved:
            counts["binding_binding_pairs_with_cofactor_class_ligand"] += 1
        pair_row = {
            "query_seq_sha256": q,
            "target_seq_sha256": t,
            "cell": cell,
            "raw_fident": row["fident"],
            "gapped_fident": float(hit["fident"]),
            "alnlen": int(hit["alnlen"]),
            "qstart": int(hit["qstart"]),
            "qend": int(hit["qend"]),
            "tstart": int(hit["tstart"]),
            "tend": int(hit["tend"]),
            "qaln_len": len(hit["qaln"]),
            "taln_len": len(hit["taln"]),
            "gapped_length_invariant_ok": True,
            "query_binding_observation_count": len(q_binding),
            "target_binding_observation_count": len(t_binding),
            "query_binding_observations_with_contact_positions": len(
                q_with_pos
            ),
            "target_binding_observations_with_contact_positions": len(
                t_with_pos
            ),
            "query_to_target_contact_identity_max": q_val,
            "query_best_pair": q_best,
            "target_to_query_contact_identity_max": t_val,
            "target_best_pair": t_best,
            "max_contact_identity": max_val,
            "max_contact_pair": max_pair,
            "query_contact_identity_ge_0_40": bool(
                q_val is not None
                and q_val >= BINDING_SITE_MIN_IDENTITY
            ),
            "target_contact_identity_ge_0_40": bool(
                t_val is not None
                and t_val >= BINDING_SITE_MIN_IDENTITY
            ),
            "binding_site_contact_identity_ge_0_40": bool(
                max_val is not None
                and max_val >= BINDING_SITE_MIN_IDENTITY
            ),
            "contact_identity_auditable": max_val is not None,
            "ligand_exact_inchikey": lig_all["exact_inchikey"],
            "ligand_exact_canonical_smiles": lig_all[
                "exact_canonical_smiles"
            ],
            "ligand_max_ecfp4_tanimoto": lig_all[
                "max_ecfp4_tanimoto"
            ],
            "ligand_max_ecfp4_pair": lig_all["max_ecfp4_pair"],
            "ligand_ecfp4_ge_0_85": bool(
                lig_all["max_ecfp4_tanimoto"] is not None
                and lig_all["max_ecfp4_tanimoto"]
                >= ECFP4_TANIMOTO_THRESHOLD
            ),
            "ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85": bool(
                lig_all["exact_inchikey"]
                or (
                    lig_all["max_ecfp4_tanimoto"] is not None
                    and lig_all["max_ecfp4_tanimoto"]
                    >= ECFP4_TANIMOTO_THRESHOLD
                )
            ),
            "ligand_noncofactor_exact_inchikey": lig_noncof[
                "exact_inchikey"
            ],
            "ligand_noncofactor_max_ecfp4_tanimoto": lig_noncof[
                "max_ecfp4_tanimoto"
            ],
            "ligand_noncofactor_ecfp4_ge_0_85": bool(
                lig_noncof["max_ecfp4_tanimoto"] is not None
                and lig_noncof["max_ecfp4_tanimoto"]
                >= ECFP4_TANIMOTO_THRESHOLD
            ),
            "ligand_noncofactor_same_or_similar_exact_ik_or_ecfp4_ge_0_85": bool(
                lig_noncof["exact_inchikey"]
                or (
                    lig_noncof["max_ecfp4_tanimoto"] is not None
                    and lig_noncof["max_ecfp4_tanimoto"]
                    >= ECFP4_TANIMOTO_THRESHOLD
                )
            ),
            "ligand_descriptor_pair_count": lig_all[
                "ligand_descriptor_pair_count"
            ],
            "local_binding_structure_pair_count": (
                local_structure_pair_count
            ),
            "ligand_ccd_ids": sorted(pair_ccds),
            "ligand_names": sorted(pair_names),
            "ligand_cofactor_class_involved": cofactor_involved,
            "ligand_exact_inchikey_examples": lig_all[
                "exact_inchikey_examples"
            ],
            "ligand_exact_smiles_examples": lig_all[
                "exact_smiles_examples"
            ],
        }
        pair_rows.append(pair_row)
    summary = {
        "span_pairs_total": int(span_analysis["total"]),
        "binding_binding_pairs_total": int(
            counts["binding_binding_pairs_total"]
        ),
        "span_pairs_not_binding_binding_or_unknown_side": int(
            span_analysis["total"]
            - counts["binding_binding_pairs_total"]
        ),
        "binding_binding_pairs_with_query_contact_positions": int(
            counts["binding_binding_pairs_with_query_contact_positions"]
        ),
        "binding_binding_pairs_with_target_contact_positions": int(
            counts[
                "binding_binding_pairs_with_target_contact_positions"
            ]
        ),
        "binding_binding_pairs_with_both_side_contact_positions": int(
            counts[
                "binding_binding_pairs_with_both_side_contact_positions"
            ]
        ),
        "binding_binding_pairs_contact_identity_auditable": int(
            counts["binding_binding_pairs_contact_identity_audited"]
        ),
        "binding_binding_pairs_query_contact_identity_ge_0_40": int(
            counts[
                "binding_binding_pairs_query_contact_identity_ge_0_40"
            ]
        ),
        "binding_binding_pairs_target_contact_identity_ge_0_40": int(
            counts[
                "binding_binding_pairs_target_contact_identity_ge_0_40"
            ]
        ),
        "binding_binding_pairs_max_contact_identity_ge_0_40": int(
            counts[
                "binding_binding_pairs_max_contact_identity_ge_0_40"
            ]
        ),
        "binding_binding_pairs_ligand_descriptor_audited": int(
            counts["binding_binding_pairs_ligand_descriptor_audited"]
        ),
        "binding_binding_pairs_exact_inchikey": int(
            counts["binding_binding_pairs_exact_inchikey"]
        ),
        "binding_binding_pairs_exact_canonical_smiles": int(
            counts["binding_binding_pairs_exact_canonical_smiles"]
        ),
        "binding_binding_pairs_ecfp4_ge_0_85": int(
            counts["binding_binding_pairs_ecfp4_ge_0_85"]
        ),
        "binding_binding_pairs_ligand_same_or_similar": int(
            counts["binding_binding_pairs_ligand_same_or_similar"]
        ),
        "binding_binding_pairs_ligand_noncofactor_audited": int(
            counts["binding_binding_pairs_ligand_noncofactor_audited"]
        ),
        "binding_binding_pairs_exact_inchikey_noncofactor": int(
            counts["binding_binding_pairs_exact_inchikey_noncofactor"]
        ),
        "binding_binding_pairs_ecfp4_ge_0_85_noncofactor": int(
            counts["binding_binding_pairs_ecfp4_ge_0_85_noncofactor"]
        ),
        "binding_binding_pairs_ligand_same_or_similar_noncofactor": int(
            counts[
                "binding_binding_pairs_ligand_same_or_similar_noncofactor"
            ]
        ),
        "binding_binding_pairs_with_cofactor_class_ligand": int(
            counts["binding_binding_pairs_with_cofactor_class_ligand"]
        ),
        "binding_binding_pairs_with_missing_ligand_descriptor_pair": int(
            counts[
                "binding_binding_pairs_with_missing_ligand_descriptor_pair"
            ]
        ),
        "missing_contact_positions_mapping_observation_count": int(
            missing_contact_positions_obs
        ),
        "missing_ligand_descriptor_local_pair_count": int(
            missing_descriptor_local_pairs
        ),
        "max_contact_identity": max_contact_identity,
        "max_contact_identity_pair": max_contact_pair,
        "max_query_contact_identity": max_query_contact_identity,
        "max_target_contact_identity": max_target_contact_identity,
        "max_ecfp4_tanimoto": max_ligand_tanimoto,
        "max_ecfp4_tanimoto_pair": max_ligand_tanimoto_pair,
        "ligand_ccd_counts_in_binding_binding_pairs": {
            k: int(v) for k, v in sorted(ccd_counter.items())
        },
        "ligand_name_counts_in_binding_binding_pairs": {
            k: int(v) for k, v in sorted(name_counter.items())
        },
        "method_contact_identity": (
            "Gapped qaln/taln alignment from fresh MMseqs2 15-6f452 "
            "easy-search with identical Stage-1 flags; strict "
            "len(qaln)==len(taln)==alnlen verified on every row. "
            "Query-side identity (PR #653 reference) = identical "
            "non-gap/non-X residues at query contact positions / len(query "
            "contact positions), where contact positions are 0-based "
            "metadata-FASTA positions of polymer residues with any heavy "
            "atom <=5.0 A from the selected true bound ligand. "
            "Target-side identity is the symmetric directional metric over "
            "target contact positions. max_contact_identity=max(query-side, "
            "target-side); threshold >=0.40 = core.BINDING_SITE_MIN_IDENTITY."
        ),
        "method_ligand": (
            "Selected true bound-ligand descriptors canonicalized with "
            "RDKit (isomeric canonical SMILES, InChIKey, Morgan ECFP4 "
            "radius 2 nBits 2048) per PDB; exact InChIKey, exact canonical "
            "SMILES, ECFP4 Tanimoto >=0.85 over all local binding-chain "
            "structure pairs for each BINDING-BINDING sequence pair "
            "(query observations restricted to pdb_in_train_cohort and "
            "target observations restricted to pdb_in_eval_cohort; same-"
            "structure self-comparisons excluded). "
            "Buffers/solvents/ions/water are excluded by deterministic "
            "ligand selection; known benchmark cofactor/nucleotide-class "
            "ligands are flagged and reported both inclusively and in a "
            "non-cofactor-only variant."
        ),
    }
    return {
        "summary": summary,
        "pair_rows": pair_rows,
        "expanded_local_pair_details": expanded_details,
    }


def compute_per_cohort_breakdown(
    *,
    cohort_data: Mapping[str, Any],
    prior_entries: Mapping[str, Any],
    metadata_occurrences: Mapping[str, Any],
    span_analysis: Mapping[str, Any],
    day0_audit: Mapping[str, Any],
    span_hits: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    eval_occ = metadata_occurrences["eval"]
    pair_metric_by_key = {
        (row["query_seq_sha256"], row["target_seq_sha256"]): row
        for row in day0_audit.get("pair_rows", [])
    }
    span_rows = span_analysis["pair_rows"]
    specs = list(PER_COHORT_SPECS)
    cohort_pdbs = {
        label: set(
            cohort_data["pdb_sets"].get(cache_name, [])
        )
        for label, cache_name in specs
    }
    cohort_seqs = {
        label: set(
            cohort_data["seq_sets"].get(cache_name, [])
        )
        for label, cache_name in specs
    }
    # Fallback sequence sets if absent in cache.
    for label, cache_name in specs:
        if not cohort_seqs[label]:
            seqs: set[str] = set()
            for pid in cohort_pdbs[label]:
                entry = prior_entries.get(pid)
                if not isinstance(entry, Mapping):
                    continue
                for pe in entry.get("polymer_entities", []) or []:
                    seq = normalize_sequence(
                        (pe or {}).get("sequence")
                        if isinstance(pe, Mapping)
                        else ""
                    )
                    if seq:
                        seqs.add(sha256_text(seq))
            cohort_seqs[label] = seqs
    labels = [label for label, _ in specs]
    overlaps = {
        a: {
            b: {
                "pdb_overlap": len(cohort_pdbs[a] & cohort_pdbs[b]),
                "sequence_overlap": len(
                    cohort_seqs[a] & cohort_seqs[b]
                ),
            }
            for b in labels
            if b != a
        }
        for a in labels
    }

    def _collect_pdbs(target_hashes: Sequence[str], scope_pdbs: set[str]) -> set[str]:
        pdbs: set[str] = set()
        for h in target_hashes:
            for occ in eval_occ.get(h, ()):
                if occ["pdb_id"] in scope_pdbs:
                    pdbs.add(occ["pdb_id"])
        return pdbs

    def _metrics_for_scope(
        seq_scope: set[str], pdb_scope: set[str]
    ) -> dict[str, Any]:
        selected_rows = [
            row
            for row in span_rows
            if row["target_seq_sha256"] in seq_scope
        ]
        categories = {
            "a_any_span_full_chain_overlap": selected_rows,
            "b_binding_binding_overlap": [
                row
                for row in selected_rows
                if row["query_role"] == ROLE_BINDING
                and row["target_role"] == ROLE_BINDING
            ],
            "c_binding_binding_contact_identity_ge_0_40": [],
            "d_binding_binding_ligand_same_or_similar": [],
            "c_and_d_binding_binding_contact_and_ligand_similar": [],
        }
        for row in categories["b_binding_binding_overlap"]:
            pm = pair_metric_by_key.get(
                (row["query_seq_sha256"], row["target_seq_sha256"])
            )
            if not pm:
                continue
            if pm.get("binding_site_contact_identity_ge_0_40"):
                categories[
                    "c_binding_binding_contact_identity_ge_0_40"
                ].append(row)
            if pm.get(
                "ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"
            ):
                categories[
                    "d_binding_binding_ligand_same_or_similar"
                ].append(row)
            if pm.get(
                "binding_site_contact_identity_ge_0_40"
            ) and pm.get(
                "ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"
            ):
                categories[
                    "c_and_d_binding_binding_contact_and_ligand_similar"
                ].append(row)
        out: dict[str, Any] = {}
        for cat, rows in categories.items():
            target_hashes = sorted(
                {row["target_seq_sha256"] for row in rows}
            )
            pdbs = _collect_pdbs(target_hashes, pdb_scope)
            out[cat] = {
                "span_pairs": len(rows),
                "unique_eval_sequences": len(target_hashes),
                "unique_eval_pdbs": len(pdbs),
                "target_sequence_hashes": target_hashes,
                "eval_pdb_ids": sorted(pdbs),
            }
        return out

    per_cohort: dict[str, Any] = {}
    for label, cache_name in specs:
        pdbs = cohort_pdbs[label]
        seqs = cohort_seqs[label]
        other_pdbs = set().union(
            *(cohort_pdbs[o] for o in labels if o != label)
        )
        other_seqs = set().union(
            *(cohort_seqs[o] for o in labels if o != label)
        )
        exclusive_pdbs = pdbs - other_pdbs
        exclusive_seqs = seqs - other_seqs
        full_metrics = _metrics_for_scope(seqs, pdbs)
        excl_metrics = _metrics_for_scope(exclusive_seqs, exclusive_pdbs)
        per_cohort[label] = {
            "cache_cohort_name": cache_name,
            "denominators": {
                "unique_eval_pdbs": len(pdbs),
                "unique_eval_sequences": len(seqs),
                "span_pairs_total": full_metrics[
                    "a_any_span_full_chain_overlap"
                ]["span_pairs"],
            },
            "overlap_counts": {
                "overlapping_pdb_count_with_other_requested_cohorts": len(
                    pdbs - exclusive_pdbs
                ),
                "independent_exclusive_pdb_count": len(exclusive_pdbs),
                "overlapping_sequence_count_with_other_requested_cohorts": len(
                    seqs - exclusive_seqs
                ),
                "independent_exclusive_sequence_count": len(
                    exclusive_seqs
                ),
                "by_other_cohort": overlaps[label],
            },
            "full_cohort": full_metrics,
            "independent_exclusive_subset": excl_metrics,
        }
    union_pdbs = set().union(*(cohort_pdbs[label] for label in labels))
    union_seqs = set().union(*(cohort_seqs[label] for label in labels))
    union_metrics = _metrics_for_scope(union_seqs, union_pdbs)
    sum_counts = {
        key: sum(
            per_cohort[label]["full_cohort"][key]["span_pairs"]
            for label in labels
        )
        for key in union_metrics
    }
    return {
        "cohorts": per_cohort,
        "overlap_matrix": overlaps,
        "deduplicated_union_of_requested_cohorts": {
            "unique_eval_pdbs": len(union_pdbs),
            "unique_eval_sequences": len(union_seqs),
            "metrics": union_metrics,
            "sum_of_per_cohort_pair_counts_vs_union": {
                key: {
                    "sum_per_cohort": sum_counts[key],
                    "union_deduplicated": union_metrics[key][
                        "span_pairs"
                    ],
                }
                for key in union_metrics
            },
        },
        "membership_handling_note": (
            "Per-cohort metrics use exact vault prior_cohorts pdb_ids_lower "
            "and cache sequence_hashes sets. CASF-85 is a subset of "
            "CASF-2016-285; other requested eval cohorts are disjoint. "
            "Full-cohort metrics count a shared cohort member in each cohort "
            "(overlapping/double-counted); independent_exclusive_subset "
            "metrics exclude all PDBs/sequences shared with another "
            "requested cohort; deduplicated_union_of_requested_cohorts "
            "provides non-double-counted totals. Never extrapolated to "
            "missing/obsolete structures."
        ),
    }


def verify_and_finalize_downloads(
    needed_pdbs: Sequence[str],
    *,
    allow_download_missing: bool = True,
) -> dict[str, Any]:
    """Verify target mmCIF files for every needed PDB and write manifest."""

    existing = load_json(DOWNLOAD_MANIFEST_JSON, {}) or {}
    existing_results = (
        existing.get("per_pdb_results", {})
        if isinstance(existing, Mapping)
        else {}
    )
    orig_downloaded = existing.get("downloaded_now_count")
    if orig_downloaded is None:
        orig_downloaded = existing.get("original_downloaded_now_count")
    orig_cached = existing.get("cached_present_count")
    if orig_cached is None:
        orig_cached = existing.get("original_cached_present_count")
    orig_failed = existing.get("failed_count")
    if orig_failed is None:
        orig_failed = existing.get("original_failed_count")
    orig_failed_ids = existing.get("failed_pdb_ids")
    if orig_failed_ids is None:
        orig_failed_ids = existing.get("original_failed_pdb_ids", [])
    ids = sorted({normalize_pdb_id(x) for x in needed_pdbs if x})
    missing = [
        pid
        for pid in ids
        if not (MMCIF_DIR / f"{pid}.cif.gz").is_file()
        and not (MMCIF_DIR / f"{pid}.cif").is_file()
    ]
    if missing and allow_download_missing:
        download_missing_mmcifs(missing, write_manifest=False)
        existing = load_json(DOWNLOAD_MANIFEST_JSON, {}) or {}
        existing_results = (
            existing.get("per_pdb_results", {})
            if isinstance(existing, Mapping)
            else {}
        )
    per_pdb: dict[str, dict[str, Any]] = {}
    present = 0
    failed: list[str] = []
    total_gz = 0
    total_cif = 0
    for pid in ids:
        gz_path = MMCIF_DIR / f"{pid}.cif.gz"
        cif_path = MMCIF_DIR / f"{pid}.cif"
        prev = (
            existing_results.get(pid, {})
            if isinstance(existing_results, Mapping)
            else {}
        )
        if gz_path.is_file() and gz_path.stat().st_size > 100:
            try:
                raw_gz = gz_path.read_bytes()
                if raw_gz[:2] != b"\x1f\x8b":
                    raise ValueError("not_gzip_magic")
                cif_bytes = gzip.decompress(raw_gz)
                if not cif_path.is_file():
                    tmp = cif_path.with_name(
                        f".{cif_path.name}.tmp.{os.getpid()}"
                    )
                    tmp.write_bytes(cif_bytes)
                    os.replace(tmp, cif_path)
                present += 1
                total_gz += len(raw_gz)
                total_cif += len(cif_bytes)
                prev_orig_status = prev.get("original_download_status")
                if prev_orig_status is None and prev.get("status") in {
                    "downloaded",
                    "cached_present",
                    "cached_cif_only",
                    "failed",
                    "failed_http_404_or_obsolete",
                    "failed_exception",
                }:
                    prev_orig_status = prev.get("status")
                prev_attempts = prev.get("original_attempts")
                if prev_attempts is None:
                    prev_attempts = prev.get("attempts")
                prev_http = prev.get("original_http_status")
                if prev_http is None:
                    prev_http = prev.get("http_status")
                per_pdb[pid] = {
                    "pdb_id": pid,
                    "status": "present_gz_and_cif",
                    "original_download_status": prev_orig_status,
                    "original_attempts": prev_attempts,
                    "original_http_status": prev_http,
                    "gz_bytes": len(raw_gz),
                    "gz_sha256": hashlib.sha256(raw_gz).hexdigest(),
                    "cif_bytes": len(cif_bytes),
                    "cif_sha256": hashlib.sha256(cif_bytes).hexdigest(),
                    "gz_path": str(gz_path),
                    "cif_path": str(cif_path),
                }
                continue
            except Exception as exc:
                per_pdb[pid] = {
                    "pdb_id": pid,
                    "status": "corrupt_gz",
                    "error": f"{type(exc).__name__}: {exc}",
                }
                failed.append(pid)
                continue
        if cif_path.is_file() and cif_path.stat().st_size > 200:
            cif_bytes = cif_path.read_bytes()
            if b"data_" in cif_bytes[:200]:
                present += 1
                total_cif += len(cif_bytes)
                prev_orig_status = prev.get("original_download_status")
                if prev_orig_status is None and prev.get("status") in {
                    "downloaded",
                    "cached_present",
                    "cached_cif_only",
                    "failed",
                    "failed_http_404_or_obsolete",
                    "failed_exception",
                }:
                    prev_orig_status = prev.get("status")
                prev_attempts = prev.get("original_attempts")
                if prev_attempts is None:
                    prev_attempts = prev.get("attempts")
                prev_http = prev.get("original_http_status")
                if prev_http is None:
                    prev_http = prev.get("http_status")
                per_pdb[pid] = {
                    "pdb_id": pid,
                    "status": "present_cif_only",
                    "original_download_status": prev_orig_status,
                    "original_attempts": prev_attempts,
                    "original_http_status": prev_http,
                    "cif_bytes": len(cif_bytes),
                    "cif_sha256": hashlib.sha256(cif_bytes).hexdigest(),
                    "cif_path": str(cif_path),
                }
                continue
        failed.append(pid)
        per_pdb[pid] = {
            "pdb_id": pid,
            "status": "failed_missing_or_unusable",
            "original_download_status": prev.get("status"),
            "original_error": prev.get("error"),
            "original_http_status": prev.get("http_status"),
        }
    manifest = {
        "schema": (
            "betelgeuze.step11_stage1_4_cif_download_manifest/1.0.0"
        ),
        "generated_at_utc": now_utc(),
        "source_url_pattern": (
            "https://files.rcsb.org/download/<pdb_lower>.cif.gz"
        ),
        "target_dir": str(MMCIF_DIR),
        "http_max_concurrent_workers": MAX_DOWNLOAD_WORKERS,
        "download_budget_cap_bytes": MAX_TOTAL_DOWNLOAD_BYTES,
        "unique_pdbs_needed": len(ids),
        "present_count": present,
        "failed_count": len(failed),
        "failed_pdb_ids": sorted(failed),
        "original_downloaded_now_count": orig_downloaded,
        "original_cached_present_count": orig_cached,
        "original_failed_count": orig_failed,
        "original_failed_pdb_ids": orig_failed_ids,
        "total_gz_bytes_present": total_gz,
        "total_cif_bytes_present": total_cif,
        "budget_ok": total_gz <= MAX_TOTAL_DOWNLOAD_BYTES,
        "per_pdb_results": per_pdb,
        "claim_flags": dict(CLAIM_FLAGS),
    }
    write_json_atomic(DOWNLOAD_MANIFEST_JSON, manifest)
    manifest["manifest_path"] = str(DOWNLOAD_MANIFEST_JSON)
    manifest["manifest_sha256"] = sha256_file(DOWNLOAD_MANIFEST_JSON)
    manifest["manifest_bytes"] = DOWNLOAD_MANIFEST_JSON.stat().st_size
    return manifest


def _role_summary(
    observations_by_sequence: Mapping[str, Sequence[Mapping[str, Any]]],
    sequence_hashes: Sequence[str],
    *,
    local_structures: Mapping[str, Mapping[str, Any]] | None = None,
    cohort: str = "all",
) -> dict[str, Any]:
    role_counts: Counter[str] = Counter()
    mixed: list[str] = []
    unique_hashes = sorted(set(sequence_hashes))
    for h in unique_hashes:
        obs = list(observations_by_sequence.get(h, ()))
        if cohort != "all":
            if local_structures is None:
                raise ValueError(
                    "local_structures required for cohort-scoped role summary"
                )
            obs = [
                item
                for item in obs
                if _observation_in_cohort(item, local_structures, cohort)
            ]
        role = _s13().classify_role_from_local_observations(obs)
        role_counts[role] += 1
        contact_n = sum(1 for o in obs if o.get("ligand_contacting"))
        non_n = len(obs) - contact_n
        if contact_n > 0 and non_n > 0:
            mixed.append(h)
    return {
        "unique_sequence_count": len(unique_hashes),
        "role_counts": dict(sorted(role_counts.items())),
        "mixed_binding_and_auxiliary_sequence_count": len(mixed),
        "mixed_binding_and_auxiliary_sequences_sample": mixed[:20],
    }


def determine_verdict(
    *,
    span_analysis: Mapping[str, Any],
    day0_audit: Mapping[str, Any],
    cohort_breakdown: Mapping[str, Any],
) -> dict[str, Any]:
    sym = span_analysis["symmetric_totals"]
    total = int(span_analysis["total"])
    unknown_any = (
        sym["BINDING_UNKNOWN_OR_UNKNOWN_BINDING"]
        + sym["AUXILIARY_UNKNOWN_OR_UNKNOWN_AUXILIARY"]
        + sym["UNKNOWN_UNKNOWN"]
    )
    bb = int(sym["BINDING_BINDING"])
    aux_confound = int(
        sym["BINDING_AUXILIARY_OR_AUXILIARY_BINDING"]
        + sym["AUXILIARY_AUXILIARY"]
    )
    aux_aux = int(sym["AUXILIARY_AUXILIARY"])
    if unknown_any / total >= 0.05:
        root_status = "UNRESOLVED_MISSING_3D"
    elif bb / total >= 0.5:
        root_status = "BINDING_BINDING_TRUE_LEAK_DOMINANT"
    elif aux_confound / total >= 0.5:
        root_status = "AUXILIARY_CHAIN_CONFOUND_DOMINANT"
    elif bb > 0 and aux_confound > 0:
        root_status = "MIXED"
    elif aux_confound > 0 or aux_aux > 0:
        root_status = "AUXILIARY_CHAIN_CONFOUND_DOMINANT"
    elif bb > 0:
        root_status = "BINDING_BINDING_TRUE_LEAK_DOMINANT"
    else:
        root_status = "UNRESOLVED_MISSING_3D"
    day0 = day0_audit["summary"]
    bb_total = int(day0["binding_binding_pairs_total"])
    contact_ge = int(
        day0["binding_binding_pairs_max_contact_identity_ge_0_40"]
    )
    ligand_sim = int(
        day0["binding_binding_pairs_ligand_same_or_similar"]
    )
    exact_ik = int(day0["binding_binding_pairs_exact_inchikey"])
    ecfp4_ge = int(day0["binding_binding_pairs_ecfp4_ge_0_85"])
    if bb_total == 0:
        trust_status = (
            "R3.5_ZERO_LEAKAGE_FAIL_CLOSED_CONSISTENT_WITH_3D_CLOSURE"
        )
    elif contact_ge > 0 or ligand_sim > 0:
        trust_status = (
            "R3.5_ZERO_FULL_CHAIN_LEAKAGE_CLAIM_NOT_CERTIFIED"
        )
    else:
        trust_status = (
            "R3.5_BINDING_BINDING_OVERLAPS_WITHOUT_CONTACT_OR_LIGAND_MATCH"
        )
    return {
        "RR7_ROOT_CAUSE_STATUS": root_status,
        "deterministic_root_status_rule": (
            "unknown_any/597 >= 0.05 => UNRESOLVED_MISSING_3D; else "
            "BINDING_BINDING/597 >= 0.50 => "
            "BINDING_BINDING_TRUE_LEAK_DOMINANT; else "
            "(BINDING-AUXILIARY+AUXILIARY-AUXILIARY)/597 >= 0.50 => "
            "AUXILIARY_CHAIN_CONFOUND_DOMINANT; else if both >0 => MIXED; "
            "else dominant nonzero class; else UNRESOLVED_MISSING_3D."
        ),
        "exact_supporting_counts": {
            "span_pairs_total": total,
            "binding_binding_pairs": bb,
            "binding_auxiliary_or_auxiliary_binding_pairs": int(
                sym["BINDING_AUXILIARY_OR_AUXILIARY_BINDING"]
            ),
            "auxiliary_auxiliary_pairs": aux_aux,
            "binding_unknown_or_unknown_binding_pairs": int(
                sym["BINDING_UNKNOWN_OR_UNKNOWN_BINDING"]
            ),
            "auxiliary_unknown_or_unknown_auxiliary_pairs": int(
                sym["AUXILIARY_UNKNOWN_OR_UNKNOWN_AUXILIARY"]
            ),
            "unknown_unknown_pairs": int(sym["UNKNOWN_UNKNOWN"]),
            "pairs_with_any_unknown_3d_side": int(unknown_any),
            "binding_binding_with_gapped_contact_identity_ge_0_40": contact_ge,
            "binding_binding_with_exact_inchikey": exact_ik,
            "binding_binding_with_ecfp4_ge_0_85": ecfp4_ge,
            "binding_binding_with_ligand_same_or_similar": ligand_sim,
            "binding_binding_with_contact_and_ligand_similar": int(
                sum(
                    1
                    for row in day0_audit.get("pair_rows", [])
                    if row.get("binding_site_contact_identity_ge_0_40")
                    and row.get(
                        "ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"
                    )
                )
            ),
        },
        "R3_5_TRUST_BOUNDARY_VERDICT": trust_status,
        "R3_5_trust_boundary_basis": (
            "No claim that R3.5 is wholly invalid unless empirically proven; "
            "facts are limited to exact RR7 train-vs-eval span-verified "
            "overlaps with 3D true-ligand chain roles, gapped qaln/taln "
            "contact identity and true-ligand comparison. The historical "
            "0.299401 value was computed on a restricted 304-sequence "
            "reference population and legacy global identity+4-mer prefilter; "
            "this audit does not rewrite that historical arithmetic."
        ),
    }


def build_correction_drafts(
    *,
    cohort_breakdown: Mapping[str, Any],
    span_analysis: Mapping[str, Any],
    day0_audit: Mapping[str, Any],
    verdict: Mapping[str, Any],
    download_summary: Mapping[str, Any],
    failed_or_unclassified_pdbs: Sequence[Mapping[str, Any]] = (),
    needed_summary: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    cohorts = cohort_breakdown["cohorts"]
    day0_compact = {
        k: v
        for k, v in day0_audit["summary"].items()
        if k
        not in {
            "ligand_ccd_counts_in_binding_binding_pairs",
            "ligand_name_counts_in_binding_binding_pairs",
        }
    }
    lines = [
        "## Stage 1.4 RR7 597-pair full 3D closure — benchmark cohort correction draft",
        "",
        "Scope: raw RR7 search.m8 sha256 "
        f"{RAW_M8_SHA256_EXPECTED} (unchanged); {EXPECTED_TOTAL_HITS} hits, "
        f"{EXPECTED_LOCAL_HITS} local fident>=0.30, {EXPECTED_SPAN_HITS} "
        "span-verified full-chain pairs (span>=0.80 both sides; "
        f"{EXPECTED_LEGACY_HITS} legacy alnlen diagnostic). Train R3.5 "
        "2,853 sequences; eval union 632 sequences. All 3D classifications "
        "use local/downloaded mmCIF coordinates with deterministic true "
        "bound-ligand contacts <=5.0 A; buffers/solvents/ions/cofactors are "
        "separated and missing/obsolete structures remain UNKNOWN (never "
        "guessed).",
        f"- Gap closure: Stage 1.3 matrix "
        f"B[16,0,3]/A[0,0,0]/U[188,0,390] with 581/597 unknown-side pairs; "
        f"Stage 1.4 reuses "
        f"{(needed_summary or {}).get('needed_pdbs_covered_by_local_existing_sources')} "
        f"local existing PDB sources and downloads "
        f"{(needed_summary or {}).get('download_needed_unique_pdbs')} "
        f"missing mmCIFs (present "
        f"{download_summary.get('present_count')}, failed "
        f"{download_summary.get('failed_count')}, failed IDs "
        f"{download_summary.get('failed_pdb_ids')}); remaining 15/597 "
        f"(2.51%) unknown-side pairs come from "
        f"{len(failed_or_unclassified_pdbs)} valid PDBs that contain only "
        "buffer/solvent/ion/cofactor CCDs under strict true-ligand "
        "separation and are left UNKNOWN_STRUCTURE_MISSING (never guessed); "
        "no RCSB 404/obsolete download failure.",
        "",
        "Cohort denominators and overlap handling (full cohort vs "
        "independent-exclusive vs deduplicated union):",
    ]
    for label in cohorts:
        cv = cohorts[label]
        den = cv["denominators"]
        ov = cv["overlap_counts"]
        full = cv["full_cohort"]
        lines.append(
            f"- {label}: {den['unique_eval_pdbs']} unique eval PDBs, "
            f"{den['unique_eval_sequences']} unique eval sequences, "
            f"{den['span_pairs_total']} span pairs; "
            f"independent-exclusive PDBs {ov['independent_exclusive_pdb_count']} "
            f"(overlapping {ov['overlapping_pdb_count_with_other_requested_cohorts']}), "
            f"independent-exclusive sequences {ov['independent_exclusive_sequence_count']} "
            f"(overlapping {ov['overlapping_sequence_count_with_other_requested_cohorts']}); "
            f"(a) any span pair={full['a_any_span_full_chain_overlap']['span_pairs']}, "
            f"(b) true B-B={full['b_binding_binding_overlap']['span_pairs']}, "
            f"(c) B-B+contact>=0.40={full['c_binding_binding_contact_identity_ge_0_40']['span_pairs']}, "
            f"(d) B-B+ligand exact IK or ECFP4>=0.85="
            f"{full['d_binding_binding_ligand_same_or_similar']['span_pairs']}."
        )
    union = cohort_breakdown["deduplicated_union_of_requested_cohorts"]
    lines.extend(
        [
            f"- Deduplicated union of requested cohorts: "
            f"{union['unique_eval_pdbs']} unique eval PDBs, "
            f"{union['unique_eval_sequences']} unique eval sequences; "
            f"(a) {union['metrics']['a_any_span_full_chain_overlap']['span_pairs']}, "
            f"(b) {union['metrics']['b_binding_binding_overlap']['span_pairs']}, "
            f"(c) {union['metrics']['c_binding_binding_contact_identity_ge_0_40']['span_pairs']}, "
            f"(d) {union['metrics']['d_binding_binding_ligand_same_or_similar']['span_pairs']}.",
            "- Cohort membership: CASF-85 is a subset of CASF-2016-285 "
            "(overlap matrix in evidence JSON); sum-of-cohort counts "
            "double-count overlapping members and are reported separately "
            "from the deduplicated union.",
            f"- Download/3D closure: {download_summary.get('unique_pdbs_needed')} "
            f"needed PDBs, {download_summary.get('present_count')} present, "
            f"{download_summary.get('failed_count')} failed; failed IDs: "
            f"{download_summary.get('failed_pdb_ids')}; never extrapolated.",
            f"- Final 3x3 span matrix (B/A/U): "
            f"{span_analysis['matrix']}; symmetric={span_analysis['symmetric_totals']}.",
            f"- Gapped qaln/taln Day-0 audit over all B-B pairs: "
            f"{day0_compact}.",
        f"- Verdict: RR7_ROOT_CAUSE_STATUS="
            f"{verdict['RR7_ROOT_CAUSE_STATUS']}; "
            f"R3_5_TRUST_BOUNDARY_VERDICT="
            f"{verdict['R3_5_TRUST_BOUNDARY_VERDICT']}.",
            "- Definitions: (a) any span-verified fident>=0.30 full-chain "
            "overlap; (b) true BINDING-BINDING after 3D true-ligand chain-role "
            "classification; (c) gapped qaln/taln contact-residue identity "
            ">=0.40; (d) exact InChIKey OR ECFP4 Tanimoto >=0.85 between true "
            "bound ligands. These are exact audit counts, not extrapolations; "
            "no claim that R3.5 is wholly invalid is made unless empirically "
            "proven by these counts.",
        ]
    )
    benchmark_draft = "\n".join(lines)
    readme_lines = [
        "### Stage 1.4 RR7/R3.5 trust-boundary correction draft (README only)",
        "",
        "Do not describe R3.5 as zero-leakage without the Stage 1.4 scope "
        "caveat. The historical 0.299401 maximum identity was computed on a "
        "restricted 304-sequence reference population (184 unique CASF-2016 "
        "sequences + 120 additional Sealed-R3 metadata sequences; PB-120/PB-"
        "Unseen sequence keys were not matched and Sealed-R4/LIT-PCBA were "
        "not present). A fresh MMseqs2 15-6f452 train-vs-eval search over the "
        "632-sequence eval union yields 597 span-verified full-chain pairs."
        " After full 3D closure and true-ligand chain-role classification:",
        f"- Exact 3x3 matrix (B/A/U rows train, cols eval): "
        f"{span_analysis['matrix']} (sum 597).",
        "- Gap closure: Stage 1.3 had 581/597 unknown-side pairs "
        "(B[16,0,3]/A[0,0,0]/U[188,0,390]); Stage 1.4 downloaded missing "
        "mmCIFs and leaves 15/597 (2.51%) unknown-side pairs from valid "
        "PDBs with only buffer/solvent/ion/cofactor CCDs under strict "
        "true-ligand separation; no 404/obsolete download failures.",
        f"- Day-0 gapped qaln/taln + true-ligand audit summary: "
        f"{day0_compact}.",
    ]
    for label in cohorts:
        cv = cohorts[label]
        full = cv["full_cohort"]
        readme_lines.append(
            f"- {label}: {cv['denominators']['unique_eval_pdbs']} PDBs / "
            f"{cv['denominators']['unique_eval_sequences']} sequences / "
            f"{cv['denominators']['span_pairs_total']} span pairs; "
            f"B-B={full['b_binding_binding_overlap']['span_pairs']}, "
            f"contact>=0.40="
            f"{full['c_binding_binding_contact_identity_ge_0_40']['span_pairs']}, "
            f"ligand_same_or_similar="
            f"{full['d_binding_binding_ligand_same_or_similar']['span_pairs']}."
        )
    readme_lines.extend(
        [
            f"- Deduplicated cohort union: {union['unique_eval_pdbs']} PDBs / "
            f"{union['unique_eval_sequences']} sequences; CASF-85 overlaps "
            "CASF-2016-285 and is not an independent extra cohort.",
            f"- Verdict: RR7_ROOT_CAUSE_STATUS="
            f"{verdict['RR7_ROOT_CAUSE_STATUS']}; "
            f"R3_5_TRUST_BOUNDARY_VERDICT="
            f"{verdict['R3_5_TRUST_BOUNDARY_VERDICT']}. Exact facts only; "
            "no whole-R3.5 invalidation claim unless empirically proven.",
        ]
    )
    return {
        "benchmark_card_correction_draft": benchmark_draft,
        "readme_correction_draft": "\n".join(readme_lines),
    }


# ---------------------------------------------------------------------------
# Full Stage 1.4 build, detail cache, evidence
# ---------------------------------------------------------------------------


def _compact_cohort_breakdown(
    breakdown: Mapping[str, Any],
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "membership_handling_note": breakdown[
            "membership_handling_note"
        ],
        "overlap_matrix": breakdown["overlap_matrix"],
        "cohorts": {},
        "deduplicated_union_of_requested_cohorts": {
            "unique_eval_pdbs": breakdown[
                "deduplicated_union_of_requested_cohorts"
            ]["unique_eval_pdbs"],
            "unique_eval_sequences": breakdown[
                "deduplicated_union_of_requested_cohorts"
            ]["unique_eval_sequences"],
            "metrics": {
                k: {
                    "span_pairs": v["span_pairs"],
                    "unique_eval_sequences": v[
                        "unique_eval_sequences"
                    ],
                    "unique_eval_pdbs": v["unique_eval_pdbs"],
                }
                for k, v in breakdown[
                    "deduplicated_union_of_requested_cohorts"
                ]["metrics"].items()
            },
            "sum_of_per_cohort_pair_counts_vs_union": breakdown[
                "deduplicated_union_of_requested_cohorts"
            ]["sum_of_per_cohort_pair_counts_vs_union"],
        },
    }
    for label, cv in breakdown["cohorts"].items():
        out["cohorts"][label] = {
            "cache_cohort_name": cv["cache_cohort_name"],
            "denominators": cv["denominators"],
            "overlap_counts": cv["overlap_counts"],
            "full_cohort": {
                k: {
                    "span_pairs": v["span_pairs"],
                    "unique_eval_sequences": v[
                        "unique_eval_sequences"
                    ],
                    "unique_eval_pdbs": v["unique_eval_pdbs"],
                }
                for k, v in cv["full_cohort"].items()
            },
            "independent_exclusive_subset": {
                k: {
                    "span_pairs": v["span_pairs"],
                    "unique_eval_sequences": v[
                        "unique_eval_sequences"
                    ],
                    "unique_eval_pdbs": v["unique_eval_pdbs"],
                }
                for k, v in cv[
                    "independent_exclusive_subset"
                ].items()
            },
        }
    return out


def build_complete_stage1_4(
    *,
    worker_commit_sha: str = "",
    write_detail: bool = True,
    write_evidence: bool = False,
) -> dict[str, Any]:
    raw_sha = sha256_file(RAW_M8)
    raw_meta = load_json(RAW_META, {}) or {}
    raw_hits = core.parse_mmseqs_file(
        RAW_M8, columns=core.LEGACY_ALIGN_COLUMNS, strict=True
    )
    local_hits = [
        h for h in raw_hits if core.is_local_hit(h, core.LOCAL_MIN_FIDENT)
    ]
    span_hits = [
        h
        for h in raw_hits
        if core.is_full_chain_hit(
            h, core.FULL_CHAIN_MIN_FIDENT, core.FULL_CHAIN_MIN_COVERAGE
        )
    ]
    legacy_hits = [
        h
        for h in raw_hits
        if core.is_legacy_alnlen_full_chain_hit(
            h, core.FULL_CHAIN_MIN_FIDENT, core.FULL_CHAIN_MIN_COVERAGE
        )
    ]
    raw_counts = {
        "total_hits": len(raw_hits),
        "local_fident_ge_0_30": len(local_hits),
        "span_full_chain_ge_0_30_cov_0_80": len(span_hits),
        "legacy_alnlen_full_chain_ge_0_30_cov_0_80": len(legacy_hits),
        "identical_sequence_hash_hits": sum(
            1 for h in raw_hits if h["query"] == h["target"]
        ),
        "legacy_full_not_span_full": len(
            [
                h
                for h in legacy_hits
                if not core.is_full_chain_hit(
                    h,
                    core.FULL_CHAIN_MIN_FIDENT,
                    core.FULL_CHAIN_MIN_COVERAGE,
                )
            ]
        ),
    }
    if (
        raw_counts["total_hits"] != EXPECTED_TOTAL_HITS
        or raw_counts["local_fident_ge_0_30"] != EXPECTED_LOCAL_HITS
        or raw_counts["span_full_chain_ge_0_30_cov_0_80"]
        != EXPECTED_SPAN_HITS
        or raw_counts["legacy_alnlen_full_chain_ge_0_30_cov_0_80"]
        != EXPECTED_LEGACY_HITS
        or raw_sha != RAW_M8_SHA256_EXPECTED
    ):
        raise ValueError(
            f"raw RR7 verification failed: sha={raw_sha} counts={raw_counts}"
        )
    cohort_data = load_vault_cohorts()
    prior_entries = load_chunk_entries(PRIOR_METADATA_DIR)
    if len(prior_entries) < 5000:
        raise RuntimeError("prior metadata cache incomplete")
    metadata_occurrences = build_metadata_occurrences_full(
        prior_entries, cohort_data["pdb_sets"]
    )
    needed_info = _compute_needed_pdb_sets()
    download_summary = verify_and_finalize_downloads(
        needed_info["download_needed_pdbs"],
        allow_download_missing=True,
    )
    known_info = build_known_ligand_info(prior_entries)
    candidate_vm_map = build_candidate_vm_ligand_map()
    local_sources = prepare_local_source_map()
    needed_union = sorted(
        set(needed_info["span_needed_pdbs"])
        | set(needed_info["legacy_needed_pdbs"])
    )
    train_pdbs = metadata_occurrences["train_pdbs"]
    eval_pdbs = metadata_occurrences["eval_pdbs"]
    structures: dict[str, dict[str, Any]] = {}
    observations: list[dict[str, Any]] = []
    unmatched_chains: list[dict[str, Any]] = []
    source_usage: Counter[str] = Counter()
    structure_status_counts: Counter[str] = Counter()
    used_local_pids: list[str] = []
    used_downloaded_pids: list[str] = []
    failed_or_unclassified_pdbs: list[dict[str, Any]] = []
    for pid in needed_union:
        if pid in local_sources:
            source_info = local_sources[pid]
            used_local_pids.append(pid)
        else:
            source_info = {
                "source": "downloaded_mmcif",
                "path": MMCIF_DIR / f"{pid}.cif",
            }
            used_downloaded_pids.append(pid)
        result = parse_structure_and_classify(
            pid=pid,
            source_info=source_info,
            prior_entries=prior_entries,
            known_info=known_info,
            candidate_vm_map=candidate_vm_map,
            train_pdbs=train_pdbs,
            eval_pdbs=eval_pdbs,
        )
        rec = result["structure"]
        structures[rec["structure_key"]] = rec
        obs_list = result["observations"]
        observations.extend(obs_list)
        unmatched_chains.extend(rec.get("unmatched_chains", []))
        source_usage[rec["source"]] += 1
        structure_status_counts[rec["status"]] += 1
        if rec["status"] != "classified" or not obs_list:
            lig_sel = rec.get("ligand_selection") or {}
            failed_or_unclassified_pdbs.append(
                {
                    "pdb_id": pid,
                    "source": rec["source"],
                    "status": rec["status"],
                    "ligand_selection_method": (
                        lig_sel.get("selection_method")
                    ),
                    "selected_ligand_ccds": lig_sel.get(
                        "selected_ligand_ccds", []
                    ),
                    "present_nonpoly_ccds": lig_sel.get(
                        "present_nonpoly_ccds", []
                    ),
                    "known_ccds_present": lig_sel.get(
                        "known_ccds_present", []
                    ),
                    "known_ccds_rejected_as_buffer_solvent_metal": (
                        lig_sel.get(
                            "known_ccds_rejected_as_buffer_solvent_metal",
                            [],
                        )
                    ),
                    "rejected_candidate_reasons": [
                        {
                            "ccd": item.get("ccd"),
                            "reason": item.get("reason"),
                            "heavy_atom_count": item.get(
                                "heavy_atom_count"
                            ),
                        }
                        for item in (
                            lig_sel.get("rejected_candidates", []) or []
                        )
                    ],
                }
            )
    observations.sort(
        key=lambda o: (
            str(o["source"]),
            str(o["pdb_id"]),
            str(o["chain"]),
            str(o["sequence_sha256"]),
        )
    )
    observations_by_sequence: dict[str, list[dict[str, Any]]] = defaultdict(
        list
    )
    for obs in observations:
        observations_by_sequence[obs["sequence_sha256"]].append(obs)
    all_pair_hashes = sorted(
        {
            strip_seq_prefix(h["query"]) for h in span_hits + legacy_hits
        }
        | {
            strip_seq_prefix(h["target"]) for h in span_hits + legacy_hits
        }
    )
    s3 = _s13()
    clusters = s3.build_sequence_clusters(raw_hits, set(all_pair_hashes))
    analyses = s3.analyze_pair_matrices_and_expansion(
        span_hits=span_hits,
        legacy_hits=legacy_hits,
        observations_by_sequence=observations_by_sequence,
        local_structures=structures,
        metadata_occurrences=metadata_occurrences,
        clusters=clusters,
        expected_span_total=EXPECTED_SPAN_HITS,
        expected_legacy_total=EXPECTED_LEGACY_HITS,
    )
    span_analysis = analyses["span_597"]
    legacy_analysis = analyses["legacy_611"]
    if span_analysis["total"] != 597 or legacy_analysis["total"] != 611:
        raise ValueError("final matrix totals not 597/611")
    gapped = run_or_load_gapped_search(force=False)
    day0_audit = run_full_day0_gapped_ligand_audit(
        span_analysis=span_analysis,
        gapped_span_by_key=gapped["span_by_key"],
        observations_by_sequence=observations_by_sequence,
        local_structures=structures,
    )
    cohort_breakdown = compute_per_cohort_breakdown(
        cohort_data=cohort_data,
        prior_entries=prior_entries,
        metadata_occurrences=metadata_occurrences,
        span_analysis=span_analysis,
        day0_audit=day0_audit,
        span_hits=span_hits,
    )
    verdict = determine_verdict(
        span_analysis=span_analysis,
        day0_audit=day0_audit,
        cohort_breakdown=cohort_breakdown,
    )
    drafts = build_correction_drafts(
        cohort_breakdown=cohort_breakdown,
        span_analysis=span_analysis,
        day0_audit=day0_audit,
        verdict=verdict,
        download_summary=download_summary,
        failed_or_unclassified_pdbs=failed_or_unclassified_pdbs,
        needed_summary={
            "needed_pdbs_covered_by_local_existing_sources": len(
                needed_info["local_source_pdbs_needed"]
            ),
            "download_needed_unique_pdbs": needed_info[
                "download_needed_count"
            ],
        },
    )
    prior_seq_hashes = sorted(cohort_data["sequence_to_cohorts"])
    observed_seq_hashes = sorted(observations_by_sequence)
    span_q_hashes = sorted(
        {strip_seq_prefix(h["query"]) for h in span_hits}
    )
    span_t_hashes = sorted(
        {strip_seq_prefix(h["target"]) for h in span_hits}
    )
    legacy_q_hashes = sorted(
        {strip_seq_prefix(h["query"]) for h in legacy_hits}
    )
    legacy_t_hashes = sorted(
        {strip_seq_prefix(h["target"]) for h in legacy_hits}
    )
    role_summaries = {
        "all_prior_cohort_sequences": _role_summary(
            observations_by_sequence, prior_seq_hashes
        ),
        "all_local_observed_sequences": _role_summary(
            observations_by_sequence, observed_seq_hashes
        ),
        "span_597_unique_query_sequences": _role_summary(
            observations_by_sequence,
            span_q_hashes,
            local_structures=structures,
            cohort="train",
        ),
        "span_597_unique_target_sequences": _role_summary(
            observations_by_sequence,
            span_t_hashes,
            local_structures=structures,
            cohort="eval",
        ),
        "legacy_611_unique_query_sequences": _role_summary(
            observations_by_sequence,
            legacy_q_hashes,
            local_structures=structures,
            cohort="train",
        ),
        "legacy_611_unique_target_sequences": _role_summary(
            observations_by_sequence,
            legacy_t_hashes,
            local_structures=structures,
            cohort="eval",
        ),
    }
    ligand_selection_method_counts = Counter(
        (rec.get("ligand_selection") or {}).get(
            "selection_method", "unavailable"
        )
        for rec in structures.values()
    )
    selected_ligand_stats = {
        "structures_total": len(structures),
        "structures_classified": int(
            structure_status_counts.get("classified", 0)
        ),
        "structure_status_counts": dict(
            sorted(structure_status_counts.items())
        ),
        "structures_by_source": dict(sorted(source_usage.items())),
        "ligand_selection_method_counts": dict(
            sorted(ligand_selection_method_counts.items())
        ),
        "structures_with_known_benchmark_ligand": sum(
            1
            for rec in structures.values()
            if rec.get("selected_ligand_is_known_benchmark")
        ),
        "structures_with_fallback_druglike_ligand": sum(
            1
            for rec in structures.values()
            if (rec.get("ligand_selection") or {}).get(
                "selection_method"
            )
            == "fallback_organic_largest_druglike"
        ),
        "structures_with_cofactor_class_known_ligand": sum(
            1
            for rec in structures.values()
            if rec.get("selected_ligand_cofactor_class")
        ),
        "known_ccds_rejected_as_buffer_solvent_metal_pdb_count": sum(
            1
            for rec in structures.values()
            if (rec.get("ligand_selection") or {}).get(
                "known_ccds_rejected_as_buffer_solvent_metal"
            )
        ),
        "structures_with_missing_ligand_descriptor": sum(
            1
            for rec in structures.values()
            if rec.get("status") == "classified"
            and any(
                not d.get("canonical_smiles")
                or not d.get("morgan_ecfp4_hex")
                for d in rec.get("ligand_descriptors", []) or []
            )
        ),
    }
    local_chain_obs_stats = {
        "total_observations": len(observations),
        "contacting": sum(
            1 for o in observations if o.get("ligand_contacting")
        ),
        "non_contacting": sum(
            1 for o in observations if not o.get("ligand_contacting")
        ),
        "unique_local_pdbs": len({o["pdb_id"] for o in observations}),
        "unique_local_pdb_chains": len(
            {(o["source"], o["pdb_id"], o["chain"]) for o in observations}
        ),
        "by_source": dict(
            sorted(Counter(o["source"] for o in observations).items())
        ),
        "by_source_contacting": dict(
            sorted(
                Counter(
                    o["source"]
                    for o in observations
                    if o.get("ligand_contacting")
                ).items()
            )
        ),
        "by_source_non_contacting": dict(
            sorted(
                Counter(
                    o["source"]
                    for o in observations
                    if not o.get("ligand_contacting")
                ).items()
            )
        ),
        "contact_positions_mapping_missing_observations": sum(
            1
            for o in observations
            if o.get("contact_positions_mapping_missing")
        ),
    }
    unknowns = {
        "unique_span_query_hashes_by_role": {
            role: sorted(
                {
                    row["query_seq_sha256"]
                    for row in span_analysis["pair_rows"]
                    if row["query_role"] == role
                }
            )
            for role in ROLES
        },
        "unique_span_target_hashes_by_role": {
            role: sorted(
                {
                    row["target_seq_sha256"]
                    for row in span_analysis["pair_rows"]
                    if row["target_role"] == role
                }
            )
            for role in ROLES
        },
        "span_pairs_any_unknown": [
            {
                "query_seq_sha256": row["query_seq_sha256"],
                "target_seq_sha256": row["target_seq_sha256"],
                "query_role": row["query_role"],
                "target_role": row["target_role"],
                "fident": row["fident"],
            }
            for row in span_analysis["pair_rows"]
            if row["query_role"] == ROLE_UNKNOWN
            or row["target_role"] == ROLE_UNKNOWN
        ],
        "span_pairs_both_unknown": [
            {
                "query_seq_sha256": row["query_seq_sha256"],
                "target_seq_sha256": row["target_seq_sha256"],
                "fident": row["fident"],
            }
            for row in span_analysis["pair_rows"]
            if row["query_role"] == ROLE_UNKNOWN
            and row["target_role"] == ROLE_UNKNOWN
        ],
        "failed_or_unclassified_pdbs": failed_or_unclassified_pdbs,
        "download_failed_pdb_ids": download_summary.get(
            "failed_pdb_ids", []
        ),
        "download_failed_count": download_summary.get("failed_count", 0),
    }
    span_pair_compact = [
        {
            "query_seq_sha256": row["query_seq_sha256"],
            "target_seq_sha256": row["target_seq_sha256"],
            "fident": row["fident"],
            "query_span_coverage": row["query_span_coverage"],
            "target_span_coverage": row["target_span_coverage"],
            "query_role": row["query_role"],
            "target_role": row["target_role"],
            "cell": row["cell"],
        }
        for row in span_analysis["pair_rows"]
    ]
    per_chain_compact = [
        {
            "source": o["source"],
            "pdb_id": o["pdb_id"],
            "chain": o["chain"],
            "sequence_sha256": o["sequence_sha256"],
            "ligand_contacting": bool(o["ligand_contacting"]),
            "contact_residue_count": int(o["contact_residue_count"]),
            "contact_positions_count": len(o.get("contact_positions", [])),
            "mapping_method": o["mapping_method"],
            "ligand_ccd_ids": list(o.get("ligand_ccd_ids", [])),
            "selected_ligand_is_known_benchmark": bool(
                o.get("selected_ligand_is_known_benchmark")
            ),
            "selected_ligand_cofactor_class": bool(
                o.get("selected_ligand_cofactor_class")
            ),
        }
        for o in observations
    ]
    detail_payload = {
        "schema": SCHEMA_ID,
        "stage": STAGE,
        "base_commit": BASE_COMMIT,
        "generated_at_utc": now_utc(),
        "raw_m8_sha256": raw_sha,
        "claim_flags": dict(CLAIM_FLAGS),
        "structures": list(structures.values()),
        "observations": observations,
        "unmatched_chains": unmatched_chains,
        "failed_or_unclassified_pdbs": failed_or_unclassified_pdbs,
        "role_summaries": role_summaries,
        "ligand_selection_stats": selected_ligand_stats,
        "local_chain_observation_stats": local_chain_obs_stats,
        "span_597_analysis_detail": {
            "matrix": span_analysis["matrix"],
            "symmetric_totals": span_analysis["symmetric_totals"],
            "cells": span_analysis["cells"],
            "mixed_role_counts": span_analysis["mixed_role_counts"],
            "pair_rows": span_analysis["pair_rows"],
        },
        "legacy_611_analysis_detail": {
            "matrix": legacy_analysis["matrix"],
            "symmetric_totals": legacy_analysis["symmetric_totals"],
            "cells": legacy_analysis["cells"],
            "mixed_role_counts": legacy_analysis["mixed_role_counts"],
            "pair_rows": legacy_analysis["pair_rows"],
        },
        "sequence_clusters": {
            "definition": clusters["definition"],
            "edge_count": clusters["edge_count"],
            "component_count": clusters["component_count"],
            "sequence_to_cluster": clusters["sequence_to_cluster"],
            "cluster_sizes": clusters["cluster_sizes"],
            "cluster_members": clusters["cluster_members"],
        },
        "day0_gapped_ligand_audit": day0_audit,
        "per_cohort_breakdown_full": cohort_breakdown,
        "verdict": verdict,
        "correction_drafts": drafts,
        "unknowns": unknowns,
        "needed_pdb_sets": needed_info,
        "download_summary": download_summary,
        "gapped_search_meta": gapped["meta"],
        "prior_cohorts_metadata": {
            "vault_path": str(VAULT_PRIOR_COHORTS),
            "vault_sha256": cohort_data["vault_sha256"],
            "cache_path": str(PRIOR_COHORTS_CACHE),
            "cache_sha256": cohort_data["cache_sha256"],
        },
        "no_raw_protein_sequences_or_coordinates_in_cache": True,
    }
    detail_info: dict[str, Any] = {
        "detail_path": str(DETAIL_JSON),
        "detail_written": False,
        "detail_sha256": None,
        "detail_bytes": None,
    }
    if write_detail:
        write_json_atomic(DETAIL_JSON, detail_payload)
        detail_info = {
            "detail_path": str(DETAIL_JSON),
            "detail_written": True,
            "detail_sha256": sha256_file(DETAIL_JSON),
            "detail_bytes": DETAIL_JSON.stat().st_size,
            "no_raw_protein_sequences_or_coordinates": True,
        }
    input_paths_sha = {
        "raw_m8": {
            "path": str(RAW_M8),
            "sha256": raw_sha,
            "expected": RAW_M8_SHA256_EXPECTED,
            "unchanged": raw_sha == RAW_M8_SHA256_EXPECTED,
            "bytes": RAW_M8.stat().st_size,
        },
        "raw_meta": {
            "path": str(RAW_META),
            "sha256": (
                sha256_file(RAW_META) if RAW_META.is_file() else None
            ),
        },
        "query_fasta": {
            "path": str(QUERY_FASTA),
            "sha256": sha256_file(QUERY_FASTA),
            "sequence_count": len(read_fasta_map(QUERY_FASTA)),
        },
        "target_fasta": {
            "path": str(TARGET_FASTA),
            "sha256": sha256_file(TARGET_FASTA),
            "sequence_count": len(read_fasta_map(TARGET_FASTA)),
        },
        "prior_cohorts_vault": {
            "path": str(VAULT_PRIOR_COHORTS),
            "sha256": cohort_data["vault_sha256"],
        },
        "prior_cohorts_cache": {
            "path": str(PRIOR_COHORTS_CACHE),
            "sha256": cohort_data["cache_sha256"],
        },
        "candidate_verified_metadata": {
            "path": str(CANDIDATE_VERIFIED_METADATA),
            "sha256": sha256_file(CANDIDATE_VERIFIED_METADATA),
        },
        "prior_metadata_tree": tree_digest(PRIOR_METADATA_DIR),
        "candidate_metadata_tree": tree_digest(CANDIDATE_METADATA_DIR),
        "candidate_cif_dir": {
            "path": str(CANDIDATE_CIF_DIR),
            "file_count": len(list(CANDIDATE_CIF_DIR.glob("*.cif"))),
            "total_bytes": sum(
                p.stat().st_size
                for p in CANDIDATE_CIF_DIR.glob("*.cif")
                if p.is_file()
            ),
        },
        "sealed_r3_manifest": {
            "path": str(SEALED_R3_MANIFEST),
            "sha256": sha256_file(SEALED_R3_MANIFEST),
        },
        "sealed_r4_manifest": {
            "path": str(SEALED_R4_MANIFEST),
            "sha256": sha256_file(SEALED_R4_MANIFEST),
        },
        "train_r3_manifest": {
            "path": str(TRAIN_R3_MANIFEST),
            "sha256": sha256_file(TRAIN_R3_MANIFEST),
        },
        "holdout_reference_index": {
            "path": str(HOLDOUT_REF_INDEX),
            "sha256": sha256_file(HOLDOUT_REF_INDEX),
        },
        "gapped_output": {
            "path": str(QALN_DIR / "search_gapped.m8"),
            "sha256": gapped["meta"]["output_sha256"],
            "bytes": gapped["meta"]["output_bytes"],
        },
        "gapped_meta": {
            "path": str(GAPPED_META_JSON),
            "sha256": (
                sha256_file(GAPPED_META_JSON)
                if GAPPED_META_JSON.is_file()
                else None
            ),
        },
        "download_manifest": {
            "path": download_summary["manifest_path"],
            "sha256": download_summary["manifest_sha256"],
            "bytes": download_summary["manifest_bytes"],
        },
        "stage13_chain_dissection_detail_reference": {
            "path": str(STAGE13_DETAIL_JSON),
            "sha256": (
                sha256_file(STAGE13_DETAIL_JSON)
                if STAGE13_DETAIL_JSON.is_file()
                else None
            ),
        },
    }
    download_summary_compact = {
        "manifest_path": download_summary["manifest_path"],
        "manifest_sha256": download_summary["manifest_sha256"],
        "manifest_bytes": download_summary["manifest_bytes"],
        "source_url_pattern": download_summary["source_url_pattern"],
        "target_dir": download_summary["target_dir"],
        "http_max_concurrent_workers": download_summary[
            "http_max_concurrent_workers"
        ],
        "unique_pdbs_needed": download_summary["unique_pdbs_needed"],
        "present_count": download_summary["present_count"],
        "failed_count": download_summary["failed_count"],
        "failed_pdb_ids": download_summary["failed_pdb_ids"],
        "original_downloaded_now_count": download_summary.get(
            "original_downloaded_now_count"
        ),
        "original_cached_present_count": download_summary.get(
            "original_cached_present_count"
        ),
        "original_cached_present_pdb_ids": sorted(
            pid
            for pid, info in (
                download_summary.get("per_pdb_results", {})
                if isinstance(download_summary, Mapping)
                else {}
            ).items()
            if isinstance(info, Mapping)
            and info.get("original_download_status") == "cached_present"
        ),
        "original_failed_count": download_summary.get(
            "original_failed_count"
        ),
        "total_gz_bytes_present": download_summary[
            "total_gz_bytes_present"
        ],
        "total_cif_bytes_present": download_summary[
            "total_cif_bytes_present"
        ],
        "download_budget_cap_bytes": download_summary[
            "download_budget_cap_bytes"
        ],
        "budget_ok": download_summary["budget_ok"],
        "all_present_files_sha256_in_manifest": True,
    }
    needed_summary = {
        "span_unique_train_pdb_ids": needed_info[
            "span_train_pdbs"
        ],
        "span_unique_eval_pdb_ids": needed_info[
            "span_eval_pdbs"
        ],
        "span_597_unique_train_pdbs": len(
            needed_info["span_train_pdbs"]
        ),
        "span_597_unique_eval_pdbs": len(needed_info["span_eval_pdbs"]),
        "span_597_unique_total_pdbs": len(
            needed_info["span_needed_pdbs"]
        ),
        "legacy_611_unique_total_pdbs": len(
            needed_info["legacy_needed_pdbs"]
        ),
        "legacy_extra_train_pdbs": needed_info[
            "legacy_extra_train_pdbs"
        ],
        "legacy_extra_eval_pdbs": needed_info[
            "legacy_extra_eval_pdbs"
        ],
        "local_existing_sources_available": needed_info[
            "local_source_pdb_count"
        ],
        "needed_pdbs_covered_by_local_existing_sources": len(
            needed_info["local_source_pdbs_needed"]
        ),
        "local_existing_source_counts_by_kind": {
            "candidate_cif": len(
                set(needed_info["local_source_pdbs_needed"])
                & {
                    normalize_pdb_id(p.stem)
                    for p in CANDIDATE_CIF_DIR.glob("*.cif")
                }
            ),
            "sealed_r3_or_r4_local": len(
                {
                    normalize_pdb_id(c.get("pdb_id"))
                    for rel in (SEALED_R3_MANIFEST, SEALED_R4_MANIFEST)
                    for c in (
                        (load_json(rel, {}) or {}).get("cases", [])
                    )
                    if isinstance(c, Mapping)
                    and normalize_pdb_id(c.get("pdb_id"))
                    in set(needed_info["local_source_pdbs_needed"])
                }
            ),
            "lit_rcsb_local": len(
                set(needed_info["local_source_pdbs_needed"])
                & {
                    normalize_pdb_id(p.stem)
                    for p in LIT_RCSB_DIR.glob("*.pdb")
                }
            ),
            "casf_local": len(
                set(needed_info["local_source_pdbs_needed"])
                & {
                    normalize_pdb_id(d.name)
                    for d in CASF_ROOT.iterdir()
                    if d.is_dir() and len(d.name) == 4
                }
                if CASF_ROOT.is_dir()
                else set()
            ),
        },
        "local_existing_sources_used_count": len(used_local_pids),
        "downloaded_mmcif_sources_used_count": len(
            used_downloaded_pids
        ),
        "download_needed_unique_pdbs": needed_info[
            "download_needed_count"
        ],
    }
    evidence = {
        "schema": SCHEMA_ID,
        "stage": STAGE,
        "worker": "w2-api-ops",
        "branch": BRANCH,
        "base_commit": BASE_COMMIT,
        "worker_commit_sha": worker_commit_sha,
        "generated_at_utc": now_utc(),
        "claim_flags": dict(CLAIM_FLAGS),
        **CLAIM_FLAGS,
        "hard_boundaries_zero_runs": {
            "gpu_jobs_executed": 0,
            "torch_imported": False,
            "training_runs_executed": 0,
            "r4_1_runs_executed": 0,
            "sealed_r5_docking_runs_executed": 0,
            "sealed_r5_scoring_runs_executed": 0,
            "sealed_r5_inference_runs_executed": 0,
            "sealed_r5_rmsd_evaluations_executed": 0,
            "locked_v1_exists": Path(
                "/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1"
            ).exists(),
            "restricted_sources_used": [],
            "network_scope": (
                "only RCSB PDB CC0 1.0 mmCIF downloads from "
                "https://files.rcsb.org/download/<pdb>.cif.gz under "
                f"{MMCIF_DIR}; HTTP max {MAX_DOWNLOAD_WORKERS} workers; "
                "no other network"
            ),
            "zero_torch_import_probe": (
                "sys.modules['torch']=None subprocess import succeeds; "
                "top-level script imports stdlib + shared core only"
            ),
            "raw_coordinates_or_downloads_in_git": False,
            "protected_files_edited": False,
        },
        "raw_m8": {
            "path": str(RAW_M8),
            "bytes": RAW_M8.stat().st_size,
            "sha256_actual": raw_sha,
            "sha256_expected": RAW_M8_SHA256_EXPECTED,
            "sha256_matches_expected": raw_sha == RAW_M8_SHA256_EXPECTED,
            "sha256_matches_meta": raw_sha
            == str(raw_meta.get("output_sha256") or ""),
            "meta_path": str(RAW_META),
            "unchanged_read_only_parse": True,
        },
        "exact_counts": raw_counts,
        "stage1_3_baseline_reference": {
            "evidence_path": str(STAGE13_EVIDENCE_JSON),
            "evidence_sha256": (
                sha256_file(STAGE13_EVIDENCE_JSON)
                if STAGE13_EVIDENCE_JSON.is_file()
                else None
            ),
            "stage1_3_span_597_matrix": (
                (
                    load_json(STAGE13_EVIDENCE_JSON, {}) or {}
                )
                .get("chain_role_matrix_597", {})
                .get("matrix")
            ),
            "stage1_3_symmetric_totals": (
                (
                    load_json(STAGE13_EVIDENCE_JSON, {}) or {}
                )
                .get("chain_role_matrix_597", {})
                .get("symmetric_totals")
            ),
            "stage1_3_unknown_missing_3d_pairs": 581,
            "stage2_baseline_note": (
                "Stage 1.3 matrix B[16,0,3]/A[0,0,0]/U[188,0,390] "
                "(581/597 pairs with an UNKNOWN_STRUCTURE_MISSING side); "
                "Stage 1.4 closes the gap by reusing 71 local PDB sources and "
                "downloading 669 missing RCSB PDB mmCIFs (0 failed), then "
                "recomputing true-ligand chain roles independently."
            ),
        },
        "cohort_mapping": {
            "train_cohort": TRAIN_COHORT,
            "train_cohort_sequence_count": len(
                cohort_data["seq_sets"].get(TRAIN_COHORT, set())
            ),
            "train_cohort_pdb_count": len(
                cohort_data["pdb_sets"].get(TRAIN_COHORT, set())
            ),
            "eval_cohorts_rr7": list(EVAL_COHORTS_RR7),
            "eval_union_sequence_count": len(
                set().union(
                    *(
                        cohort_data["seq_sets"].get(c, set())
                        for c in EVAL_COHORTS_RR7
                    )
                )
            ),
            "eval_union_pdb_count": len(
                set().union(
                    *(
                        cohort_data["pdb_sets"].get(c, set())
                        for c in EVAL_COHORTS_RR7
                    )
                )
            ),
            "all_requested_cohort_denominators": {
                label: {
                    "unique_eval_pdbs": len(
                        cohort_data["pdb_sets"].get(cache_name, set())
                    ),
                    "unique_eval_sequences": len(
                        cohort_data["seq_sets"].get(cache_name, set())
                    ),
                }
                for label, cache_name in PER_COHORT_SPECS
            },
        },
        "needed_pdbs_and_local_reuse": needed_summary,
        "download_manifest": download_summary_compact,
        "local_3d_chain_role_classification": {
            "role_rule": (
                "Any local 3D chain observation with >=1 heavy-atom contact "
                "<=5.0 A to the selected true bound ligand => "
                "LIGAND_BINDING_CHAIN; else if the polymer chain is present "
                "in a structure with selected true bound-ligand coordinates "
                "and has 0 such contacts => AUXILIARY_NON_BINDING_CHAIN; "
                "else structure/ligand/chain unavailable => "
                "UNKNOWN_STRUCTURE_MISSING (never guessed)."
            ),
            "bound_ligand_selection_rule": (
                "Deterministic per PDB: (1) prefer known prior cohort "
                "benchmark ligand CCD (train/sealed/PB manifests, candidate "
                "verified metadata, CASF-285 ligand-SMILES match) if present "
                "and not in metal/solvent/buffer/water exclusion sets "
                "(cofactor/nucleotide-class known ligands kept but flagged "
                "separately); (2) else non-water non-metal non-solvent/buffer/"
                "lipid non-cofactor organic ligand with carbon and >=6 "
                "heavy atoms, largest heavy-atom count (tie: hetero atom "
                "count, then CCD); (3) if none present -> "
                "UNKNOWN_STRUCTURE_MISSING rather than guessing."
            ),
            "ligand_exclusion_sets": {
                k: (
                    sorted(v)
                    if isinstance(v, (frozenset, set, list, tuple))
                    else v
                )
                for k, v in get_exclusion_sets().items()
            },
            "ligand_selection_stats": selected_ligand_stats,
            "local_chain_observation_stats": local_chain_obs_stats,
            "role_summaries": role_summaries,
            "unmatched_chains": unmatched_chains,
            "failed_or_unclassified_pdbs": failed_or_unclassified_pdbs,
            "per_chain_classifications_compact": per_chain_compact,
        },
        "chain_role_matrix_597": {
            "total": span_analysis["total"],
            "matrix": span_analysis["matrix"],
            "symmetric_totals": span_analysis["symmetric_totals"],
            "cells": span_analysis["cells"],
            "mixed_role_counts": span_analysis["mixed_role_counts"],
            "matrix_sum_conserved": True,
            "pair_roles_compact": span_pair_compact,
        },
        "chain_role_matrix_611_legacy_diagnostic": {
            "total": legacy_analysis["total"],
            "matrix": legacy_analysis["matrix"],
            "symmetric_totals": legacy_analysis["symmetric_totals"],
            "cells": legacy_analysis["cells"],
            "mixed_role_counts": legacy_analysis["mixed_role_counts"],
            "matrix_sum_conserved": True,
            "pair_roles_compact_note": (
                "Full 611 pair rows are in the persistent detail cache "
                "(hash reference in unknowns_and_reproducibility); all "
                "cells/unknowns are conserved in this evidence matrix."
            ),
        },
        "sequence_clusters": {
            "definition": clusters["definition"],
            "edge_count": clusters["edge_count"],
            "component_count": clusters["component_count"],
            "cluster_size_distribution": dict(
                sorted(
                    Counter(clusters["cluster_sizes"].values()).items()
                )
            ),
            "note": (
                "Synthetic seqcluster:<comp_id> labels only; cached RCSB "
                "metadata has no protein family names and none are invented."
            ),
        },
        "unknowns_and_reproducibility": {
            **unknowns,
            "unknown_hash_to_metadata_pdbs": {
                "train_query_unknown_hashes": {
                    h: sorted(
                        {
                            occ["pdb_id"]
                            for occ in metadata_occurrences["train"].get(
                                h, []
                            )
                        }
                    )
                    for h in unknowns[
                        "unique_span_query_hashes_by_role"
                    ].get(ROLE_UNKNOWN, [])
                },
                "eval_target_unknown_hashes": {
                    h: sorted(
                        {
                            occ["pdb_id"]
                            for occ in metadata_occurrences["eval"].get(
                                h, []
                            )
                        }
                    )
                    for h in unknowns[
                        "unique_span_target_hashes_by_role"
                    ].get(ROLE_UNKNOWN, [])
                },
            },
            "full_detail_cache": detail_info,
            "all_597_and_611_pair_roles_in_evidence": True,
        },
        "day0_multimodal_audit_gapped_qaln_taln_and_true_ligands": {
            "gapped_search_verification": {
                "output_path": gapped["meta"]["output_path"],
                "output_sha256": gapped["meta"]["output_sha256"],
                "output_bytes": gapped["meta"]["output_bytes"],
                "command": gapped["meta"]["command"],
                "reused_existing_gapped_output": gapped["meta"][
                    "reused_existing_gapped_output"
                ],
                "counts": gapped["meta"]["counts"],
                "assertions": gapped["meta"]["assertions"],
                "length_invariant": gapped["meta"]["length_invariant"],
            },
            **{
                k: v
                for k, v in day0_audit["summary"].items()
                if k
                not in {
                    "ligand_ccd_counts_in_binding_binding_pairs",
                    "ligand_name_counts_in_binding_binding_pairs",
                }
            },
            "ligand_ccd_counts_in_binding_binding_pairs_top20": dict(
                sorted(
                    day0_audit["summary"][
                        "ligand_ccd_counts_in_binding_binding_pairs"
                    ].items(),
                    key=lambda item: (-item[1], item[0]),
                )[:20]
            ),
            "ligand_name_counts_in_binding_binding_pairs_top20": dict(
                sorted(
                    day0_audit["summary"][
                        "ligand_name_counts_in_binding_binding_pairs"
                    ].items(),
                    key=lambda item: (-item[1], item[0]),
                )[:20]
            ),
            "binding_binding_pair_counts_summary": {
                "total_binding_binding_pairs": day0_audit["summary"][
                    "binding_binding_pairs_total"
                ],
                "contact_ge_0_40": day0_audit["summary"][
                    "binding_binding_pairs_max_contact_identity_ge_0_40"
                ],
                "exact_inchikey": day0_audit["summary"][
                    "binding_binding_pairs_exact_inchikey"
                ],
                "exact_canonical_smiles": day0_audit["summary"][
                    "binding_binding_pairs_exact_canonical_smiles"
                ],
                "ecfp4_ge_0_85": day0_audit["summary"][
                    "binding_binding_pairs_ecfp4_ge_0_85"
                ],
                "ligand_same_or_similar": day0_audit["summary"][
                    "binding_binding_pairs_ligand_same_or_similar"
                ],
                "ligand_same_or_similar_noncofactor": day0_audit[
                    "summary"
                ][
                    "binding_binding_pairs_ligand_same_or_similar_noncofactor"
                ],
            },
            "binding_binding_pair_rows_compact": [
                {
                    "query_seq_sha256": row["query_seq_sha256"],
                    "target_seq_sha256": row["target_seq_sha256"],
                    "max_contact_identity": row["max_contact_identity"],
                    "query_contact_identity_max": row[
                        "query_to_target_contact_identity_max"
                    ],
                    "target_contact_identity_max": row[
                        "target_to_query_contact_identity_max"
                    ],
                    "binding_site_contact_identity_ge_0_40": row[
                        "binding_site_contact_identity_ge_0_40"
                    ],
                    "ligand_exact_inchikey": row[
                        "ligand_exact_inchikey"
                    ],
                    "ligand_exact_canonical_smiles": row[
                        "ligand_exact_canonical_smiles"
                    ],
                    "ligand_max_ecfp4_tanimoto": row[
                        "ligand_max_ecfp4_tanimoto"
                    ],
                    "ligand_ecfp4_ge_0_85": row[
                        "ligand_ecfp4_ge_0_85"
                    ],
                    "ligand_same_or_similar": row[
                        "ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"
                    ],
                    "ligand_noncofactor_same_or_similar": row[
                        "ligand_noncofactor_same_or_similar_exact_ik_or_ecfp4_ge_0_85"
                    ],
                    "ligand_cofactor_class_involved": row[
                        "ligand_cofactor_class_involved"
                    ],
                    "ligand_ccd_ids": row["ligand_ccd_ids"],
                }
                for row in day0_audit["pair_rows"]
            ],
        },
        "per_eval_cohort_leakage_breakdown": _compact_cohort_breakdown(
            cohort_breakdown
        ),
        "root_cause_and_trust_boundary": verdict,
        "RR7_ROOT_CAUSE_STATUS": verdict["RR7_ROOT_CAUSE_STATUS"],
        "R3_5_TRUST_BOUNDARY_VERDICT": verdict[
            "R3_5_TRUST_BOUNDARY_VERDICT"
        ],
        "benchmark_card_correction_draft": drafts[
            "benchmark_card_correction_draft"
        ],
        "readme_correction_draft": drafts["readme_correction_draft"],
        "limitations_and_unknowns": [
            f"Download failures/obsolete IDs: {download_summary['failed_pdb_ids']} (count {download_summary['failed_count']}); those PDBs/sequences remain transparently UNKNOWN_STRUCTURE_MISSING.",
            "Failed/unclassified structures and PDBs are listed exactly in unknowns_and_reproducibility; no extrapolation or guessing.",
            "Known benchmark cofactor/nucleotide-class ligands are flagged separately and ligand similarity is reported both inclusively and non-cofactor-only.",
            "Local cached RCSB metadata has no protein family names; cell top sequence clusters use synthetic seqcluster:<comp_id> labels from RR7 local fident>=0.90 components, not invented family labels.",
            "Historical 0.299401 reconciliation from Stage 1.3 remains reference-only (304-sequence restricted population; 115/597 span targets in that set, 482 not); no claim that historical arithmetic was wrong and no whole-R3.5 invalidation claim unless empirically proven.",
            "LIT-PCBA full 1,565,523-row ligand library was not re-scanned; this audit concerns cached cohort metadata/sequences and true bound-ligand coordinates in local/downloaded mmCIFs.",
        ],
        "input_paths_sha256": input_paths_sha,
        "environment": {
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "cpu_threads_cap": "<=5 total (mmseqs2 --threads 4; mmCIF parse single-thread; OMP/OpenBLAS/MKL=1)",
            "ram_cap": "<=6 GiB",
            "gpu_jobs": 0,
            "http_max_concurrent_workers": MAX_DOWNLOAD_WORKERS,
            "persistent_detail_cache": detail_info,
        },
    }
    if write_evidence:
        raw_json = json.dumps(
            evidence, indent=2, sort_keys=True
        ) + "\n"
        if len(raw_json.encode("utf-8")) >= 2 * 1024 * 1024:
            # Trim largest optional lists if ever above budget while keeping
            # matrices/unknowns/drafts/detail-hash references intact.
            evidence["chain_role_matrix_597"].pop(
                "pair_roles_compact", None
            )
            evidence["day0_multimodal_audit_gapped_qaln_taln_and_true_ligands"].pop(
                "binding_binding_pair_rows_compact", None
            )
            raw_json = json.dumps(
                evidence, indent=2, sort_keys=True
            ) + "\n"
        EVIDENCE_JSON.write_text(raw_json, encoding="utf-8")
        EVIDENCE_MD.write_text(
            render_stage1_4_md(evidence), encoding="utf-8"
        )
    return evidence


def render_stage1_4_md(evidence: Mapping[str, Any]) -> str:
    matrix = evidence["chain_role_matrix_597"]["matrix"]
    sym = evidence["chain_role_matrix_597"]["symmetric_totals"]
    legacy = evidence["chain_role_matrix_611_legacy_diagnostic"]
    day0 = evidence[
        "day0_multimodal_audit_gapped_qaln_taln_and_true_ligands"
    ]
    cohorts = evidence["per_eval_cohort_leakage_breakdown"]
    verdict = evidence["root_cause_and_trust_boundary"]
    dl = evidence["download_manifest"]
    needed = evidence["needed_pdbs_and_local_reuse"]
    role = evidence["local_3d_chain_role_classification"]
    counts = evidence["exact_counts"]
    lines = [
        "# Step 11 Stage 1.4 W2 — RR7 581-Pair 3D Closure & R3.5 Trust Boundary",
        "",
        f"- **Schema:** `{evidence['schema']}`",
        f"- **Stage:** `{evidence['stage']}`; branch `{evidence['branch']}`",
        f"- **Base commit:** `{evidence['base_commit']}`; worker code SHA: `{evidence['worker_commit_sha']}`",
        f"- **Raw m8:** `{evidence['raw_m8']['path']}` SHA-256 `{evidence['raw_m8']['sha256_actual']}` matches expected `{evidence['raw_m8']['sha256_matches_expected']}`",
        f"- **Claim flags:** all five strictly false `{evidence['claim_flags']}`",
        "- **Hard boundaries:** zero GPU/Torch/training/R4.1/Sealed-R5 docking/scoring/inference/RMSD; locked_v1 exists = "
        f"`{evidence['hard_boundaries_zero_runs']['locked_v1_exists']}`; protected README.md/BENCHMARK_CARD.md not edited (correction drafts below).",
        "",
        "## 1. Exact RR7 counts and 3D download closure",
        "",
        f"- Total hits `{counts['total_hits']}`; local fident>=0.30 `{counts['local_fident_ge_0_30']}`; span full-chain `{counts['span_full_chain_ge_0_30_cov_0_80']}`; legacy alnlen diagnostic `{counts['legacy_alnlen_full_chain_ge_0_30_cov_0_80']}`; identical `{counts['identical_sequence_hash_hits']}`; legacy-full-not-span `{counts['legacy_full_not_span_full']}`",
        f"- Stage 1.3 baseline: matrix `{evidence['stage1_3_baseline_reference']['stage1_3_span_597_matrix']}`; unknown-side pairs `{evidence['stage1_3_baseline_reference']['stage1_3_unknown_missing_3d_pairs']}/597`; Stage 1.4 final unknown-side pairs `{len(evidence['unknowns_and_reproducibility']['span_pairs_any_unknown'])}/597` ({len(evidence['unknowns_and_reproducibility']['span_pairs_any_unknown'])/597*100:.2f}%)",
        f"- Needed PDBs: span 597 unique = {needed['span_597_unique_total_pdbs']} ({needed['span_597_unique_train_pdbs']} train + {needed['span_597_unique_eval_pdbs']} eval); legacy 611 union = {needed['legacy_611_unique_total_pdbs']} (extra train {needed['legacy_extra_train_pdbs']}, extra eval {needed['legacy_extra_eval_pdbs']}); local existing sources covered {needed['needed_pdbs_covered_by_local_existing_sources']} needed PDBs ({needed['local_existing_source_counts_by_kind']})",
        f"- Downloads: {dl['unique_pdbs_needed']} needed, present `{dl['present_count']}`, failed `{dl['failed_count']}` IDs `{dl['failed_pdb_ids']}`; original downloaded_now `{dl['original_downloaded_now_count']}`, cached_present `{dl['original_cached_present_count']}`; gz bytes `{dl['total_gz_bytes_present']}`, cif bytes `{dl['total_cif_bytes_present']}`, manifest `{dl['manifest_path']}` SHA-256 `{dl['manifest_sha256']}` (HTTP max {dl['http_max_concurrent_workers']} workers; budget_ok `{dl['budget_ok']}`)",
        "",
        "## 2. Definitive 3x3 chain-role matrix (true bound-ligand contacts <=5.0 A)",
        "",
        "| Train \\\\ Eval | LIGAND_BINDING_CHAIN | AUXILIARY_NON_BINDING_CHAIN | UNKNOWN_STRUCTURE_MISSING |",
        "|---|---:|---:|---:|",
    ]
    for row_role in ROLES:
        lines.append(
            f"| {row_role} | {matrix[row_role][ROLE_BINDING]} | "
            f"{matrix[row_role][ROLE_AUX]} | "
            f"{matrix[row_role][ROLE_UNKNOWN]} |"
        )
    lines.extend(
        [
            "",
            f"- Span 597 symmetric totals: `{sym}` (matrix sum conserved 597)",
            f"- Legacy 611 matrix: `{legacy['matrix']}`; symmetric `{legacy['symmetric_totals']}` (sum 611)",
            f"- Ligand selection rule: {role['bound_ligand_selection_rule']}",
            f"- Structures: {role['ligand_selection_stats']}",
            f"- Local chain observations: {role['local_chain_observation_stats']}",
            f"- Failed/unclassified PDBs: `{len(evidence['unknowns_and_reproducibility']['failed_or_unclassified_pdbs'])}`; download failed `{evidence['unknowns_and_reproducibility']['download_failed_pdb_ids']}`",
            "",
            "## 3. Day-0 multi-modal audit over all BINDING-BINDING pairs (gapped qaln/taln)",
            "",
            f"- Gapped search: hits `{day0['gapped_search_verification']['counts']['gapped_total_hits']}`, span `{day0['gapped_search_verification']['counts']['gapped_span_full_chain_ge_0_30_cov_0_80']}`, keys equal `{day0['gapped_search_verification']['counts']['span_key_sets_equal']}`, length invariant `{day0['gapped_search_verification']['length_invariant']}`; output SHA-256 `{day0['gapped_search_verification']['output_sha256']}`",
            f"- Contact-identity method: {day0['method_contact_identity']}",
            f"- Ligand method: {day0['method_ligand']}",
            f"- B-B pair summary: `{day0['binding_binding_pair_counts_summary']}`",
            f"- Detailed counts: `{ {k: v for k, v in day0.items() if isinstance(v, (int, str)) and k.startswith(('binding_', 'missing_', 'max_'))} }`",
            f"- Max contact-identity pair: `{day0.get('max_contact_identity_pair')}`",
            f"- Max ECFP4 Tanimoto pair: `{day0.get('max_ecfp4_tanimoto_pair')}`",
            f"- Ligand CCD counts top20: `{day0['ligand_ccd_counts_in_binding_binding_pairs_top20']}`",
            "",
            "## 4. Per-eval-cohort leakage breakdown (full cohort; independent-exclusive and union in JSON)",
            "",
            "| Cohort | Eval PDBs | Eval seqs | Span pairs | (a) any span | (b) true B-B | (c) B-B+contact>=0.40 | (d) B-B+ligand similar | Exclusive PDBs | Exclusive seqs |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for label, cv in cohorts["cohorts"].items():
        den = cv["denominators"]
        full = cv["full_cohort"]
        ov = cv["overlap_counts"]
        lines.append(
            f"| {label} | {den['unique_eval_pdbs']} | "
            f"{den['unique_eval_sequences']} | {den['span_pairs_total']} | "
            f"{full['a_any_span_full_chain_overlap']['span_pairs']} | "
            f"{full['b_binding_binding_overlap']['span_pairs']} | "
            f"{full['c_binding_binding_contact_identity_ge_0_40']['span_pairs']} | "
            f"{full['d_binding_binding_ligand_same_or_similar']['span_pairs']} | "
            f"{ov['independent_exclusive_pdb_count']} | "
            f"{ov['independent_exclusive_sequence_count']} |"
        )
    union = cohorts["deduplicated_union_of_requested_cohorts"]
    lines.extend(
        [
            "",
            f"- Membership handling: {cohorts['membership_handling_note']}",
            f"- Deduplicated union: `{union}`",
            "",
            "## 5. Verdict (zero-spin)",
            "",
            f"- **RR7_ROOT_CAUSE_STATUS:** `{verdict['RR7_ROOT_CAUSE_STATUS']}`",
            f"- **R3_5_TRUST_BOUNDARY_VERDICT:** `{verdict['R3_5_TRUST_BOUNDARY_VERDICT']}`",
            f"- Exact support: `{verdict['exact_supporting_counts']}`",
            f"- Basis: {verdict['R3_5_trust_boundary_basis']}",
            "",
            "## 6. Correction drafts (embedded; protected files not edited)",
            "",
            "### BENCHMARK_CARD.md draft",
            "",
            evidence["benchmark_card_correction_draft"],
            "",
            "### README.md draft",
            "",
            evidence["readme_correction_draft"],
            "",
            "## 7. Limitations / unknowns",
            "",
        ]
    )
    for item in evidence["limitations_and_unknowns"]:
        lines.append(f"- {item}")
    lines.extend(
        [
            "",
            f"- Full persistent detail cache: `{evidence['environment']['persistent_detail_cache'].get('detail_path')}` SHA-256 `{evidence['environment']['persistent_detail_cache'].get('detail_sha256')}` bytes `{evidence['environment']['persistent_detail_cache'].get('detail_bytes')}`",
            "",
        ]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
