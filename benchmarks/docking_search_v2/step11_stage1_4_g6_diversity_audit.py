"""Step 11 Stage 1.4 G6 independent-cluster diversity feasibility audit.

Cluster-first audit of the remaining 11,346 undownloaded post-2025 RCSB
entries (366 prefilter-passing + 10,980 non-prefilter) plus a metadata+sequence
only 2024 temporal-cutoff sensitivity, realized net independent-cluster audit
of cluster-first representative mmCIF downloads, and a strict non-sealing /
zero-run distinction between Day-0 (`N>=150` structures, hard min 100,
1/cluster preference) and proposed v2 (`>=150` independent protein clusters).

All downloads/metadata/intermediates live under the persistent Stage-1.4
directory; nothing is committed raw.  Zero GPU/Torch/training, no Sealed-R5
docking/scoring/RMSD, no vault sealing and no writes to ``locked_v1/``.
"""

from __future__ import annotations

import collections
import concurrent.futures
import hashlib
import importlib
import json
import math
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parents[1]


def _load_base():
    for name in (
        "step11_g6_sealed_r5_pipeline",
        f"{__package__}.step11_g6_sealed_r5_pipeline" if __package__ else "",
    ):
        if not name:
            continue
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "posebusters_check_one_candidate"):
            return module
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    return importlib.import_module("step11_g6_sealed_r5_pipeline")


SCHEMA_ID = "betelgeuze.step11_stage1_4_w3_g6_diversity_audit/1.0.0"
STAGE = "STEP11_STAGE1_4_RESEARCH_DISCOVERY"
BASE_COMMIT = "98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20"
BRANCH = "w3/step11-stage1-4-g6-diversity-150"
PROPOSED_V2_LABEL = "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY"
DAY0_TARGET_N = 150
DAY0_HARD_MIN_N = 100
STRICT_V2_INDEPENDENT_CLUSTER_TARGET = 150
CUTOFF_2025 = "2025-01-01T00:00:00Z"
CUTOFF_2024_FROM = "2024-01-01T00:00:00Z"
CUTOFF_2024_TO = "2024-12-31T23:59:59Z"
EVIDENCE_JSON_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_4_w3_g6_diversity_audit.json"
)
EVIDENCE_MD_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_4_w3_g6_diversity_audit.md"
)
MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
MAX_DOWNLOAD_BYTES_TOTAL = 15 * 1024 * 1024 * 1024
MAX_REPRESENTATIVE_DOWNLOADS = 500
MAX_HTTP_WORKERS = 2
MAX_MMSEQS_THREADS = 4
MAX_CPU_THREADS = 5
MAX_RAM_GIB = 6.0
DISK_FREE_MIN_GIB = 50.0
HTTP_TIMEOUT_SEC = 90
HTTP_MAX_RETRIES = 6
SEARCH_API_URL = "https://search.rcsb.org/rcsbsearch/v2/query"
GRAPHQL_URL = "https://data.rcsb.org/graphql"
MMCIF_URL_TEMPLATE = "https://files.rcsb.org/download/{pdb_id}.cif.gz"

VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")
CACHE_ROOT = VAULT_ROOT / "work"
CANDIDATES_DIR = VAULT_ROOT / "candidates"
STAGE11_1_DIR = CACHE_ROOT / "step11_stage1_1"
STAGE11_3_DIR = CACHE_ROOT / "step11_stage1_3" / "w3"
STAGE11_3_JSON_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_3_w3_g6_313_feasibility.json"
)
STAGE11_1_REPRO_JSON_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_1_w3_g6_repro_audit.json"
)
LIT_MANIFEST_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json"
)
G4_FASTA_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/"
    "g4_target_sequences.fasta"
)
G4_POOL_JSON_PATH = Path("/tmp/step11_stage1/g4_exclusion_pool.json")
PERSIST_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity"
)
METADATA_DIR = PERSIST_ROOT / "metadata"
MMCIF_DIR = PERSIST_ROOT / "mmcif"
ANALYSIS_DIR = PERSIST_ROOT / "analysis"
WORK_DIR = PERSIST_ROOT / "work"

GRAPHQL_POLYMER_FIELDS = (
    "rcsb_id polymer_entities{"
    "rcsb_polymer_entity_container_identifiers{entity_id auth_asym_ids} "
    "entity_poly{pdbx_seq_one_letter_code_can}}"
)
GRAPHQL_FULL_FIELDS = (
    "rcsb_id rcsb_accession_info{initial_release_date} "
    "rcsb_entry_info{resolution_combined nonpolymer_entity_count} "
    "refine{ls_R_factor_R_free} "
    "nonpolymer_entities{rcsb_nonpolymer_entity{pdbx_description} "
    "nonpolymer_comp{chem_comp{id name formula formula_weight type} "
    "rcsb_chem_comp_descriptor{SMILES InChI InChIKey}}} "
    "polymer_entities{rcsb_polymer_entity_container_identifiers{"
    "entity_id auth_asym_ids} entity_poly{pdbx_seq_one_letter_code_can}}"
)

_WATER_CCDS = frozenset({"HOH", "WAT", "DOD", "H2O"})
_SPAN_COLUMNS = (
    "query", "target", "fident", "alnlen", "qlen", "tlen",
    "qstart", "qend", "tstart", "tend", "evalue", "bits",
)
_SPAN_FORMAT_OUTPUT = ",".join(_SPAN_COLUMNS)
_BASELINE_KEYS = (
    "default_47",
    "seq_id_mode_89",
    "global_pairwise_82",
    "span_sensitivity_A_120",
    "span_sensitivity_B_118",
)
_BASELINE_LABELS = {
    "default_47": "Default 47",
    "seq_id_mode_89": "Seq-id-mode 89",
    "global_pairwise_82": "Global-pairwise 82",
    "span_sensitivity_A_120": "Span-sensitivity-A 120",
    "span_sensitivity_B_118": "Span-sensitivity-B 118",
}
_EXPECTED_BASELINE_CLEAN_COUNTS = {
    "default_47": 47,
    "seq_id_mode_89": 89,
    "global_pairwise_82": 82,
    "span_sensitivity_A_120": 120,
    "span_sensitivity_B_118": 118,
}
_EXPECTED_BASELINE_CLUSTER_COUNTS = {
    "default_47": 15,
    "seq_id_mode_89": 35,
    "global_pairwise_82": 33,
    "span_sensitivity_A_120": 46,
    "span_sensitivity_B_118": 47,
}


def _load_s13():
    for name in (
        "step11_stage1_3_g6_313_feasibility",
        f"{__package__}.step11_stage1_3_g6_313_feasibility"
        if __package__
        else "",
    ):
        if not name:
            continue
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "audit_per_pocket_candidate"):
            return module
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    return importlib.import_module("step11_stage1_3_g6_313_feasibility")


def _sha256_file(path: str | Path) -> str | None:
    path = Path(path)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json_atomic(path: str | Path, payload: Any) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return _sha256_file(path)


def _action(kind: str, detail: Any = None) -> dict[str, Any]:
    base = _load_base()
    return base.make_action_record(kind, detail=detail)


def _zero_runs(base: Any) -> dict[str, int]:
    return {key: 0 for key in base.REQUIRED_RUN_KEYS}


def verify_non_sealing_guard(
    vault_root: str | Path = VAULT_ROOT,
    action_records: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Fail-closed non-sealing / zero-run guard; raises on violation."""
    base = _load_base()
    vault_root = Path(vault_root)
    locked_path = vault_root / "locked_v1"
    if locked_path.exists():
        raise RuntimeError(f"locked_v1 exists unexpectedly: {locked_path}")
    audit = base.audit_zero_run_counters(action_records)
    if not audit["runs_verified"]:
        raise RuntimeError(
            f"forbidden/nonzero action records: {audit['forbidden_action_records']}"
        )
    if audit["gpu_jobs"] != 0:
        raise RuntimeError("GPU action records detected")
    return {
        "guard": "non_sealing_zero_run_guard",
        "vault_root": str(vault_root),
        "locked_v1_path": str(locked_path),
        "locked_v1_exists": False,
        "locked_v1_absent": True,
        "vault_sealed": False,
        "vault_writes_performed": False,
        "runs": audit["runs"],
        "runs_verified": audit["runs_verified"],
        "gpu_jobs": audit["gpu_jobs"],
        "zero_torch_runtime": True,
        "audited_action_count": audit["audited_action_count"],
        "action_kind_counts": audit["action_kind_counts"],
        "forbidden_action_records": audit["forbidden_action_records"],
        "provenance": audit["provenance"],
    }


# ---------------------------------------------------------------------------
# Polite HTTP helpers (<=2 workers, retry/backoff, persistent raw pages)
# ---------------------------------------------------------------------------


def _http_post_raw(
    url: str,
    payload: Mapping[str, Any],
    *,
    timeout: int = HTTP_TIMEOUT_SEC,
    max_retries: int = HTTP_MAX_RETRIES,
) -> dict[str, Any]:
    import requests

    last_error = None
    t0 = time.time()
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.post(
                url,
                json=dict(payload),
                timeout=timeout,
                headers={"Accept": "application/json", "User-Agent": "step11-stage1-4-g6-diversity-audit/1.0"},
            )
            if response.status_code == 200:
                content = response.content
                try:
                    parsed = json.loads(content.decode("utf-8"))
                except Exception as exc:
                    raise RuntimeError(f"invalid JSON response: {exc}") from exc
                return {
                    "status_code": int(response.status_code),
                    "content_bytes": content,
                    "content_sha256": _sha256_bytes(content),
                    "json": parsed,
                    "attempts": attempt,
                    "elapsed_sec": round(time.time() - t0, 3),
                }
            last_error = (
                f"HTTP {response.status_code}: {response.text[:300]}"
            )
            if response.status_code not in (408, 429, 500, 502, 503, 504):
                raise RuntimeError(last_error)
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
            if attempt >= max_retries:
                break
        sleep_time = min(30.0, 1.0 * (2 ** (attempt - 1)) + random.random() * 0.25)
        time.sleep(sleep_time)
    raise RuntimeError(
        f"HTTP request failed after {max_retries} attempts: {last_error}"
    )


def _graphql_batch_query(ids: Sequence[str], fields: str) -> str:
    parts = []
    for index, pdb_id in enumerate(ids):
        safe_id = str(pdb_id).replace('"', "")
        parts.append(
            f'e{index}: entry(entry_id: "{safe_id}") {{{fields}}}'
        )
    return "{" + " ".join(parts) + "}"


def fetch_graphql_pages(
    ids: Sequence[str],
    *,
    fields: str,
    page_dir: str | Path,
    batch_size: int,
    label: str,
    max_workers: int = MAX_HTTP_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fetch GraphQL entry pages (raw JSON saved persistently with SHA)."""
    page_dir = Path(page_dir)
    page_dir.mkdir(parents=True, exist_ok=True)
    ordered_ids = sorted({str(pid) for pid in ids})
    chunks = [
        ordered_ids[i : i + batch_size]
        for i in range(0, len(ordered_ids), batch_size)
    ]
    workers = max(1, min(int(max_workers), MAX_HTTP_WORKERS))

    def _fetch_one(page_index: int):
        chunk = chunks[page_index]
        query = _graphql_batch_query(chunk, fields)
        result = _http_post_raw(GRAPHQL_URL, {"query": query})
        response_json = result["json"]
        if response_json.get("errors"):
            raise RuntimeError(
                f"GraphQL errors page {page_index}: "
                f"{str(response_json['errors'])[:300]}"
            )
        data = response_json.get("data") or {}
        missing_aliases = [
            i for i in range(len(chunk)) if f"e{i}" not in data
        ]
        null_entries = [
            chunk[i]
            for i in range(len(chunk))
            if data.get(f"e{i}") is None
        ]
        return {
            "page_index": page_index,
            "ids": chunk,
            "missing_aliases": missing_aliases,
            "null_entry_ids": null_entries,
            "result": result,
        }

    page_results: list[dict[str, Any]] = []
    if workers == 1 or len(chunks) <= 1:
        for index in range(len(chunks)):
            page_results.append(_fetch_one(index))
    else:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=workers
        ) as executor:
            futures = [
                executor.submit(_fetch_one, index)
                for index in range(len(chunks))
            ]
            for future in concurrent.futures.as_completed(futures):
                page_results.append(future.result())
                if len(page_results) % 25 == 0:
                    print(
                        f"[{label}] pages {len(page_results)}/{len(chunks)}",
                        flush=True,
                    )
    page_results.sort(key=lambda item: item["page_index"])
    manifest_pages = []
    total_bytes = 0
    null_ids: list[str] = []
    missing_alias_pages = []
    for item in page_results:
        page_index = item["page_index"]
        result = item["result"]
        raw_path = page_dir / f"page_{page_index:04d}.json"
        raw_path.write_bytes(result["content_bytes"])
        total_bytes += len(result["content_bytes"])
        null_ids.extend(item["null_entry_ids"])
        if item["missing_aliases"]:
            missing_alias_pages.append(page_index)
        manifest_pages.append(
            {
                "page_index": page_index,
                "raw_path": str(raw_path),
                "sha256": result["content_sha256"],
                "bytes": len(result["content_bytes"]),
                "ids": item["ids"],
                "n_ids": len(item["ids"]),
                "null_entry_ids": item["null_entry_ids"],
                "missing_aliases": item["missing_aliases"],
                "attempts": result["attempts"],
                "elapsed_sec": result["elapsed_sec"],
            }
        )
    manifest = {
        "schema_id": "betelgeuze.step11_stage1_4_graphql_pages/1.0.0",
        "label": label,
        "graphql_url": GRAPHQL_URL,
        "batch_size": int(batch_size),
        "page_dir": str(page_dir),
        "n_ids_requested": len(ordered_ids),
        "n_pages": len(manifest_pages),
        "total_response_bytes": total_bytes,
        "null_entry_ids": sorted(null_ids),
        "missing_alias_pages": missing_alias_pages,
        "pages": manifest_pages,
        "fields": fields,
    }
    manifest_path = page_dir / "pages_manifest.json"
    _write_json_atomic(manifest_path, manifest)
    manifest["manifest_path"] = str(manifest_path)
    manifest["manifest_sha256"] = _sha256_file(manifest_path)
    if action_log is not None:
        action_log.append(
            _action(
                "fetch_graphql_pages",
                detail={
                    "label": label,
                    "n_ids": len(ordered_ids),
                    "n_pages": len(manifest_pages),
                    "bytes": total_bytes,
                },
            )
        )
    return manifest


def load_graphql_pages(page_dir: str | Path) -> dict[str, dict[str, Any]]:
    """Reconstruct alias-stripped entry dicts from saved GraphQL pages."""
    page_dir = Path(page_dir)
    manifest = _read_json(page_dir / "pages_manifest.json")
    entries: dict[str, dict[str, Any]] = {}
    for page in manifest["pages"]:
        raw_path = Path(page["raw_path"])
        if _sha256_file(raw_path) != page["sha256"]:
            raise RuntimeError(f"GraphQL page SHA mismatch: {raw_path}")
        response = _read_json(raw_path)
        data = response.get("data") or {}
        ids = page["ids"]
        for index, pdb_id in enumerate(ids):
            entry = data.get(f"e{index}")
            if entry is not None:
                entries[str(pdb_id)] = entry
    return entries


def search_rcsb_ids(
    query_payload: Mapping[str, Any],
    *,
    out_dir: str | Path,
    label: str,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run RCSB Search API v2 (paginated) and persist raw responses."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = json.loads(json.dumps(query_payload))
    payload.setdefault("return_type", "entry")
    payload.setdefault("request_options", {})
    payload["request_options"].setdefault("paginate", {})
    payload["request_options"]["paginate"]["rows"] = 10000
    all_ids: list[str] = []
    response_files = []
    total_count = None
    start = 0
    page_index = 0
    while True:
        payload["request_options"]["paginate"]["start"] = start
        result = _http_post_raw(SEARCH_API_URL, payload)
        raw_path = out_dir / f"{label}_search_page_{page_index:02d}.json"
        raw_path.write_bytes(result["content_bytes"])
        data = result["json"]
        if total_count is None:
            total_count = int(data.get("total_count") or 0)
        ids = [
            str(item.get("identifier"))
            for item in (data.get("result_set") or [])
            if item.get("identifier")
        ]
        all_ids.extend(ids)
        response_files.append(
            {
                "page": page_index,
                "start": start,
                "raw_path": str(raw_path),
                "sha256": result["content_sha256"],
                "bytes": len(result["content_bytes"]),
                "n_ids": len(ids),
            }
        )
        if not ids or len(all_ids) >= total_count:
            break
        start += len(ids)
        page_index += 1
        if page_index >= 5:
            break
    query_json_path = out_dir / f"{label}_search_query.json"
    query_text = json.dumps(payload, indent=2) + "\n"
    query_json_path.write_text(query_text, encoding="utf-8")
    unique_ids = sorted(set(all_ids))
    manifest = {
        "schema_id": "betelgeuze.step11_stage1_4_search_api/1.0.0",
        "label": label,
        "search_url": SEARCH_API_URL,
        "query_payload": payload,
        "query_json_path": str(query_json_path),
        "query_sha256": _sha256_file(query_json_path),
        "total_count": total_count,
        "n_ids_returned": len(all_ids),
        "n_unique_ids": len(unique_ids),
        "ids": unique_ids,
        "response_pages": response_files,
        "license": "RCSB PDB data CC0 1.0",
    }
    manifest_path = out_dir / f"{label}_search_manifest.json"
    _write_json_atomic(manifest_path, manifest)
    manifest["manifest_path"] = str(manifest_path)
    manifest["manifest_sha256"] = _sha256_file(manifest_path)
    if action_log is not None:
        action_log.append(
            _action(
                "search_rcsb_ids",
                detail={
                    "label": label,
                    "total_count": total_count,
                    "n_unique_ids": len(unique_ids),
                },
            )
        )
    return manifest


# ---------------------------------------------------------------------------
# Stage 1 prefilter rules (reproducible on cached/queried GraphQL metadata)
# ---------------------------------------------------------------------------

_PREFILTER_EXCL_IDS = set(
    """HOH WAT DOD GOL EDO PEG PGE PG4 P6G P4G P33 PE4 PE8 PEO 1PE 2PE
    3PE 4PE 5PE 6PE 7PE 8PE 9PE SO4 PO4 ACT FMT CIT MES EPE HEP TRS EOH
    IPA DMS DMF MPD MME ACY MOH ETOH BU3 PDO BME DTT TCEP EDTA EGTA NAG
    BMA MAN GAL GLC FUC SIA NGA BGC XYS RAM ARA TRE SUC FRU GLA GCS NDG
    BGA GLB GLY ALA VAL LEU ILE SER THR PRO PHE TYR TRP HIS LYS ARG ASP
    GLU GLN ASN CYS MET MSE ATP ADP AMP GTP GDP GMP UTP CTP UDP NAD NAP
    NDX NADH NADP NDP FAD FMN COA SAM SAH HEM HEC HES FES SF4 CLF MGD TPP
    PLP THP ACP PLM PLY LDA PCW OLC CHS CLR BCL BNZ BEN TOL PYR PHN PGO
    PGR MG CA ZN NA CL K FE MN CU CO NI CD HG LI I BR NO3 CO3 NH4
    OH""".split()
)
_PREFILTER_EXCL_PATTERNS = [
    r"\bwater\b", r"\bglycerol\b", r"\bethanol\b", r"\bmethanol\b",
    r"\bisopropanol\b", r"\bpropan-2-ol\b", r"\bdimethyl sulfoxide\b",
    r"\bdmso\b", r"\bdimethylformamide\b", r"\bdmf\b",
    r"\bacetate\b", r"\bacetic acid\b", r"\bformate\b", r"\bformic acid\b",
    r"\bcitrate\b", r"\bcitric acid\b", r"\btris\b", r"\btromethamine\b",
    r"\bhepes\b", r"\bmes\b", r"\bmops\b", r"\bbicine\b", r"\btricine\b",
    r"\bphosphate\b", r"\bsulfate\b", r"\bchloride\b", r"\bsodium\b",
    r"\bpotassium\b", r"\bmagnesium\b", r"\bcalcium\b", r"\bzinc\b",
    r"\biron\b", r"\bmanganese\b", r"\bcopper\b", r"\bnickel\b",
    r"\bcobalt\b", r"\bcadmium\b", r"\bmercury\b", r"\blithium\b",
    r"\biodide\b", r"\bbromide\b", r"\bfluoride\b", r"\bnitrate\b",
    r"\bcarbonate\b", r"\bbicarbonate\b", r"\bammonium\b",
    r"\bsucrose\b", r"\btrehalose\b", r"\bglucose\b", r"\bgalactose\b",
    r"\bfructose\b", r"\bmaltose\b", r"\blactose\b", r"\bmannose\b",
    r"\bfucose\b", r"\bsialic acid\b", r"\bribose\b", r"\barabinose\b",
    r"\bxylose\b", r"\bcyclodextrin\b", r"\bcholesterol\b",
    r"\bphosphatidyl\b", r"\bfatty acid\b", r"\bdetergent\b", r"\btween\b",
    r"\btriton\b", r"\bchaps\b", r"\bldao\b", r"\blauryl\b",
    r"\boctyl glucoside\b", r"\bbile\b", r"\badenosine\b", r"\batp\b",
    r"\badp\b", r"\bamp\b", r"\bgtp\b", r"\bgdp\b", r"\bgmp\b",
    r"\bbutp\b", r"\bctp\b", r"\budp\b", r"\bnad\b", r"\bnadh\b",
    r"\bnadp\b", r"\bfad\b", r"\bfmn\b", r"\bcoenzyme\b", r"\bcoa\b",
    r"\bacetyl-coa\b", r"\bs-adenosyl\b", r"\bheme\b", r"\bporphyrin\b",
    r"\bchlorophyll\b", r"\bretinal\b", r"\bubiquinone\b",
    r"\bthiamine\b", r"\bpyridoxal\b", r"\bbiotin\b", r"\bfolate\b",
    r"\bglutathione\b", r"\bspermidine\b", r"\bspermine\b",
    r"\bputrescine\b", r"\bcadaverine\b", r"\bbenzamidine\b",
    r"\bimidazole\b", r"\bedta\b", r"\begta\b", r"\bdtt\b",
    r"\bmercaptoethanol\b", r"\btcep\b", r"\btaurine\b", r"\bcholine\b",
    r"\bbetaine\b", r"\burea\b", r"\bguanidine\b",
    r"\bpolyethylene glycol\b", r"\bpoly\(ethylene glycol\)\b",
    r"\bpeg\b", r"\bbis-tris\b", r"\bbis\(2-hydroxyethyl\)",
    r"\bglycol\b", r"\btetraethylene\b", r"\btriethylene\b",
    r"\bdiethylene\b", r"\bpentaethylene\b", r"\bhexaethylene\b",
    r"\boctaethylene\b", r"\bsorbitol\b", r"\bglucosamine\b",
    r"\bn-acetyl\b", r"\blipid\b", r"\biron-sulfur\b",
    r"\biron/sulfur\b",
]
_PREFILTER_EXC_RE = re.compile("|".join(_PREFILTER_EXCL_PATTERNS), re.I)
_PREFILTER_ALLOWED_Z = {1, 5, 6, 7, 8, 9, 15, 16, 17, 35, 53}


def _prefilter_ligand_ok(
    comp: Mapping[str, Any], desc: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    from rdkit import Chem, RDLogger
    from rdkit.Chem import Descriptors, rdMolDescriptors

    RDLogger.DisableLog("rdApp.*")
    cid = str(comp.get("id") or "")
    if not cid or cid in _PREFILTER_EXCL_IDS:
        return None, "ccd_excl_id"
    name = str(comp.get("name") or "")
    if _PREFILTER_EXC_RE.search(name):
        return None, "name_excluded"
    smi = desc.get("SMILES") if isinstance(desc, Mapping) else None
    if not smi or not isinstance(smi, str):
        return None, "no_smiles"
    try:
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            return None, "rdkit_invalid"
    except Exception:
        return None, "rdkit_exception"
    heavy = mol.GetNumHeavyAtoms()
    if heavy < 10 or heavy > 60:
        return None, "heavy_atoms"
    try:
        mw = float(Descriptors.MolWt(mol))
    except Exception:
        return None, "mw_error"
    if mw < 150.0 or mw > 750.0:
        return None, "mw"
    try:
        rotors = int(rdMolDescriptors.CalcNumRotatableBonds(mol, strict=True))
    except Exception:
        try:
            rotors = int(rdMolDescriptors.CalcNumRotatableBonds(mol))
        except Exception:
            return None, "rot_error"
    if rotors > 15:
        return None, "rotors"
    if any(atom.GetAtomicNum() not in _PREFILTER_ALLOWED_Z for atom in mol.GetAtoms()):
        return None, "element"
    try:
        chiral = Chem.FindMolChiralCenters(
            mol, includeUnassigned=True, useLegacyImplementation=False
        )
        if any(item[1] == "?" for item in chiral):
            return None, "tetra_unspecified"
    except Exception:
        return None, "stereo_error"
    try:
        infos = Chem.FindPotentialStereo(
            mol, cleanIt=True, flagPossible=True
        )
    except Exception:
        infos = []
    for info in infos:
        if (
            str(getattr(info, "type", "")) == "Bond_Double"
            and (
                "unspecified" in str(getattr(info, "specified", "")).lower()
                or "unknown" in str(getattr(info, "specified", "")).lower()
            )
        ):
            return None, "double_unspecified"
    if len(Chem.GetMolFrags(mol)) > 1:
        return None, "multi_fragment"
    return {
        "ccd": cid,
        "name": name,
        "smiles": smi,
        "inchikey": desc.get("InChIKey") or "",
        "formula": comp.get("formula"),
        "mw": mw,
        "heavy_atoms": heavy,
        "rotors": rotors,
        "stereo_specified": True,
    }, ""


def stage1_prefilter_entry(
    pdb_id: str, entry: Mapping[str, Any]
) -> dict[str, Any]:
    """Apply Stage-1 prefilter rules to one GraphQL entry record."""
    refine = entry.get("refine") or [{}]
    rfree_raw = refine[0].get("ls_R_factor_R_free") if refine and isinstance(refine[0], Mapping) else None
    try:
        rfree = float(rfree_raw) if rfree_raw is not None else None
    except Exception:
        rfree = None
    info = entry.get("rcsb_entry_info") or {}
    res_raw = info.get("resolution_combined")
    try:
        resolution = float(res_raw[0]) if isinstance(res_raw, list) and res_raw else None
    except Exception:
        resolution = None
    release = str(
        (entry.get("rcsb_accession_info") or {}).get("initial_release_date")
        or ""
    )
    result = {
        "pdb_id": pdb_id,
        "initial_release_date": release,
        "resolution": resolution,
        "r_free": rfree,
        "passing_ligands": [],
        "reject_reason": None,
        "has_passing_ligand": False,
        "chosen_ligand": None,
    }
    if rfree is None or rfree > 0.28:
        result["reject_reason"] = "rfree_fail"
        return result
    if resolution is None or resolution > 2.5:
        result["reject_reason"] = "resolution_fail"
        return result
    if release < CUTOFF_2025:
        result["reject_reason"] = "temporal_fail"
        return result
    for entity in entry.get("nonpolymer_entities") or []:
        comp = (
            ((entity.get("nonpolymer_comp") or {}).get("chem_comp"))
            or {}
        )
        desc = (
            (entity.get("nonpolymer_comp") or {}).get(
                "rcsb_chem_comp_descriptor"
            )
            or {}
        )
        info_lig, reason = _prefilter_ligand_ok(comp, desc)
        if info_lig is not None:
            result["passing_ligands"].append(info_lig)
        else:
            result.setdefault("rejected_ligand_reasons", []).append(reason)
    result["passing_ligands"].sort(key=lambda item: item["ccd"])
    result["has_passing_ligand"] = bool(result["passing_ligands"])
    if result["has_passing_ligand"]:
        result["chosen_ligand"] = result["passing_ligands"][0]
    return result


def stage1_prefilter_2024_entry(
    pdb_id: str, entry: Mapping[str, Any]
) -> dict[str, Any]:
    """Stage-1 ligand/resolution/R_free prefilter for the 2024 sensitivity."""
    refine = entry.get("refine") or [{}]
    rfree_raw = refine[0].get("ls_R_factor_R_free") if refine and isinstance(refine[0], Mapping) else None
    try:
        rfree = float(rfree_raw) if rfree_raw is not None else None
    except Exception:
        rfree = None
    info = entry.get("rcsb_entry_info") or {}
    res_raw = info.get("resolution_combined")
    try:
        resolution = float(res_raw[0]) if isinstance(res_raw, list) and res_raw else None
    except Exception:
        resolution = None
    release = str(
        (entry.get("rcsb_accession_info") or {}).get("initial_release_date")
        or ""
    )
    result = {
        "pdb_id": pdb_id,
        "initial_release_date": release,
        "resolution": resolution,
        "r_free": rfree,
        "passing_ligands": [],
        "reject_reason": None,
        "has_passing_ligand": False,
        "chosen_ligand": None,
    }
    if rfree is None or rfree > 0.28:
        result["reject_reason"] = "rfree_fail"
        return result
    if resolution is None or resolution > 2.5:
        result["reject_reason"] = "resolution_fail"
        return result
    if not (CUTOFF_2024_FROM <= release <= CUTOFF_2024_TO):
        result["reject_reason"] = "temporal_2024_fail"
        return result
    for entity in entry.get("nonpolymer_entities") or []:
        comp = (
            ((entity.get("nonpolymer_comp") or {}).get("chem_comp"))
            or {}
        )
        desc = (
            (entity.get("nonpolymer_comp") or {}).get(
                "rcsb_chem_comp_descriptor"
            )
            or {}
        )
        info_lig, reason = _prefilter_ligand_ok(comp, desc)
        if info_lig is not None:
            result["passing_ligands"].append(info_lig)
        else:
            result.setdefault("rejected_ligand_reasons", []).append(reason)
    result["passing_ligands"].sort(key=lambda item: item["ccd"])
    result["has_passing_ligand"] = bool(result["passing_ligands"])
    if result["has_passing_ligand"]:
        result["chosen_ligand"] = result["passing_ligands"][0]
    return result


def extract_polymer_sequences_from_graphql_entry(
    entry: Mapping[str, Any],
) -> list[str]:
    sequences: list[str] = []
    for entity in entry.get("polymer_entities") or []:
        if not isinstance(entity, Mapping):
            continue
        poly = entity.get("entity_poly") or {}
        raw = poly.get("pdbx_seq_one_letter_code_can")
        if not raw:
            continue
        sequence = "".join(str(raw).replace(";", "").split()).upper()
        if sequence:
            sequences.append(sequence)
    return sorted(set(sequences))


def verify_2025_prefilter_rules(
    cached_graphql_entries: Mapping[str, Any],
    cached_prefilter_payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Verify our Stage-1 prefilter rules reproduce cached 2025 funnel."""
    prefiltered = {
        pdb_id: stage1_prefilter_entry(pdb_id, entry)
        for pdb_id, entry in cached_graphql_entries.items()
    }
    passing = [
        record for record in prefiltered.values() if record["has_passing_ligand"]
    ]
    ligand_total = sum(
        len(record["passing_ligands"]) for record in prefiltered.values()
    )
    cached_entries = cached_prefilter_payload.get("entries") or []
    cached_ids = sorted(str(entry["pdb_id"]) for entry in cached_entries)
    computed_ids = sorted(str(record["pdb_id"]) for record in passing)
    funnel = cached_prefilter_payload.get("funnel") or {}
    return {
        "n_graphql_entries": len(cached_graphql_entries),
        "computed_passing_entries": len(passing),
        "cached_passing_entries": len(cached_entries),
        "ids_match_cached_prefilter": bool(cached_ids == computed_ids),
        "computed_ligand_pass_total": ligand_total,
        "cached_ligand_pass_total": funnel.get("ligand_pass"),
        "ligand_pass_matches_cached": bool(
            ligand_total == funnel.get("ligand_pass")
        ),
        "cached_funnel_total_entries": funnel.get("total_entries"),
        "cached_funnel_rfree_and_res_pass": funnel.get("rfree_and_res_pass"),
        "rules_match_cached_stage1_prefilter": bool(
            cached_ids == computed_ids
            and ligand_total == funnel.get("ligand_pass")
        ),
    }


def build_2025_undownloaded_metadata(
    *,
    metadata_dir: str | Path = METADATA_DIR,
    analysis_dir: str | Path = ANALYSIS_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Consolidate all 11,346 undownloaded post-2025 entries + polymer seqs."""
    metadata_dir = Path(metadata_dir)
    analysis_dir = Path(analysis_dir)
    graphql_raw = _read_json(CACHE_ROOT / "graphql_raw.json")
    graphql_entries = graphql_raw.get("entries") or {}
    prefilter_payload = _read_json(CACHE_ROOT / "prefilter_passing2.json")
    prefilter_entries = prefilter_payload.get("entries") or []
    prefilter_ids = {str(entry["pdb_id"]) for entry in prefilter_entries}
    selection_ids = {
        str(entry["pdb_id"])
        for entry in (
            _read_json(CACHE_ROOT / "candidates_selection_2800.json").get(
                "entries"
            )
            or []
        )
    }
    download_payload = _read_json(CACHE_ROOT / "download_results.json")
    downloaded_ids = {
        str(item[0])
        for item in (download_payload.get("results") or [])
        if isinstance(item, (list, tuple)) and item
    }
    all_ids = sorted(str(pdb_id) for pdb_id in graphql_entries)
    undownloaded_ids = sorted(set(all_ids) - downloaded_ids)
    if len(all_ids) != 14146:
        raise RuntimeError(f"cached graphql total entries {len(all_ids)} != 14146")
    if len(prefilter_ids) != 3166:
        raise RuntimeError(f"prefilter entries {len(prefilter_ids)} != 3166")
    if len(selection_ids) != 2800 or len(downloaded_ids) != 2800:
        raise RuntimeError("candidate selection/downloaded count != 2800")
    if undownloaded_ids != sorted(set(all_ids) - selection_ids):
        raise RuntimeError("downloaded_ids != selection_ids")
    prefilter_undownloaded = sorted(prefilter_ids & set(undownloaded_ids))
    nonprefilter_undownloaded = sorted(
        set(undownloaded_ids) - prefilter_ids
    )
    if len(undownloaded_ids) != 11346:
        raise RuntimeError("undownloaded count != 11346")
    if len(prefilter_undownloaded) != 366:
        raise RuntimeError("prefilter undownloaded count != 366")
    if len(nonprefilter_undownloaded) != 10980:
        raise RuntimeError("non-prefilter undownloaded count != 10980")
    prefilter_rule_check = verify_2025_prefilter_rules(
        graphql_entries, prefilter_payload
    )
    if not prefilter_rule_check["rules_match_cached_stage1_prefilter"]:
        raise RuntimeError(
            f"2025 prefilter rule reproduction failed: {prefilter_rule_check}"
        )
    # Fetch missing polymer sequences for all 11,346 undownloaded entries.
    polymer_page_dir = metadata_dir / "2025_undownloaded_polymer_pages"
    if (
        not (polymer_page_dir / "pages_manifest.json").is_file()
        or True
    ):
        graphql_manifest = fetch_graphql_pages(
            undownloaded_ids,
            fields=GRAPHQL_POLYMER_FIELDS,
            page_dir=polymer_page_dir,
            batch_size=100,
            label="2025_undownloaded_polymer",
            action_log=action_log,
        )
    else:
        graphql_manifest = _read_json(polymer_page_dir / "pages_manifest.json")
    polymer_entries = load_graphql_pages(polymer_page_dir)
    missing_polymer_metadata = sorted(
        pdb_id for pdb_id in undownloaded_ids if pdb_id not in polymer_entries
    )
    prefilter_by_pdb = {
        str(entry["pdb_id"]): entry for entry in prefilter_entries
    }
    records = []
    for pdb_id in undownloaded_ids:
        cached_meta = graphql_entries.get(pdb_id) or {}
        poly_entry = polymer_entries.get(pdb_id) or {}
        sequences = extract_polymer_sequences_from_graphql_entry(poly_entry)
        if not sequences:
            sequences = extract_polymer_sequences_from_graphql_entry(cached_meta)
        prefilter_entry = prefilter_by_pdb.get(pdb_id)
        chosen_ligand = (
            prefilter_entry.get("chosen_ligand")
            if isinstance(prefilter_entry, Mapping)
            else None
        )
        records.append(
            {
                "pdb_id": pdb_id,
                "initial_release_date": (
                    (cached_meta.get("rcsb_accession_info") or {}).get(
                        "initial_release_date"
                    )
                    or (poly_entry.get("rcsb_accession_info") or {}).get(
                        "initial_release_date"
                    )
                ),
                "resolution": (
                    (
                        (cached_meta.get("rcsb_entry_info") or {}).get(
                            "resolution_combined"
                        )
                        or [None]
                    )[0]
                ),
                "r_free": (
                    (
                        (cached_meta.get("refine") or [{}])[0] or {}
                    ).get("ls_R_factor_R_free")
                ),
                "nonpolymer_entity_count": (
                    (cached_meta.get("rcsb_entry_info") or {}).get(
                        "nonpolymer_entity_count"
                    )
                ),
                "polymer_sequences": sequences,
                "n_polymer_sequences": len(sequences),
                "has_polymer_sequences": bool(sequences),
                "is_prefilter_passing": pdb_id in prefilter_ids,
                "is_prefilter_undownloaded_366": pdb_id
                in set(prefilter_undownloaded),
                "is_nonprefilter_undownloaded_10980": pdb_id
                in set(nonprefilter_undownloaded),
                "is_downloaded_2800": pdb_id in downloaded_ids,
                "has_chosen_ligand_metadata": chosen_ligand is not None,
                "chosen_ligand_ccd": (
                    chosen_ligand.get("ccd")
                    if isinstance(chosen_ligand, Mapping)
                    else None
                ),
            }
        )
    sequence_counts = {
        "all_11346": {
            "entries": len(undownloaded_ids),
            "entries_with_polymer_sequences": sum(
                1 for record in records if record["polymer_sequences"]
            ),
            "entries_without_polymer_sequences": sum(
                1 for record in records if not record["polymer_sequences"]
            ),
            "raw_sequence_occurrences": sum(
                record["n_polymer_sequences"] for record in records
            ),
            "unique_sequences": len(
                {
                    sequence
                    for record in records
                    for sequence in record["polymer_sequences"]
                }
            ),
        },
        "prefilter_passing_366": {
            "entries": len(prefilter_undownloaded),
            "entries_with_polymer_sequences": sum(
                1
                for record in records
                if record["is_prefilter_undownloaded_366"]
                and record["polymer_sequences"]
            ),
            "entries_without_polymer_sequences": sum(
                1
                for record in records
                if record["is_prefilter_undownloaded_366"]
                and not record["polymer_sequences"]
            ),
            "raw_sequence_occurrences": sum(
                record["n_polymer_sequences"]
                for record in records
                if record["is_prefilter_undownloaded_366"]
            ),
            "unique_sequences": len(
                {
                    sequence
                    for record in records
                    if record["is_prefilter_undownloaded_366"]
                    for sequence in record["polymer_sequences"]
                }
            ),
        },
        "nonprefilter_undownloaded_10980": {
            "entries": len(nonprefilter_undownloaded),
            "entries_with_polymer_sequences": sum(
                1
                for record in records
                if record["is_nonprefilter_undownloaded_10980"]
                and record["polymer_sequences"]
            ),
            "entries_without_polymer_sequences": sum(
                1
                for record in records
                if record["is_nonprefilter_undownloaded_10980"]
                and not record["polymer_sequences"]
            ),
            "raw_sequence_occurrences": sum(
                record["n_polymer_sequences"]
                for record in records
                if record["is_nonprefilter_undownloaded_10980"]
            ),
            "unique_sequences": len(
                {
                    sequence
                    for record in records
                    if record["is_nonprefilter_undownloaded_10980"]
                    for sequence in record["polymer_sequences"]
                }
            ),
        },
    }
    # Check whether any of the 10,980 non-prefilter entries has an eligible
    # Stage-1 passing ligand under metadata re-evaluation.
    nonprefilter_eligible = []
    for pdb_id in nonprefilter_undownloaded:
        entry = graphql_entries.get(pdb_id) or {}
        pre = stage1_prefilter_entry(pdb_id, entry)
        if pre["has_passing_ligand"]:
            nonprefilter_eligible.append(pdb_id)
    result = {
        "schema_id": "betelgeuze.step11_stage1_4_undownloaded_metadata/1.0.0",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cached_graphql_raw_sha256": _sha256_file(
            CACHE_ROOT / "graphql_raw.json"
        ),
        "cached_prefilter_sha256": _sha256_file(
            CACHE_ROOT / "prefilter_passing2.json"
        ),
        "cached_selection_sha256": _sha256_file(
            CACHE_ROOT / "candidates_selection_2800.json"
        ),
        "cached_download_results_sha256": _sha256_file(
            CACHE_ROOT / "download_results.json"
        ),
        "cached_counts": {
            "total_graphql_entries": len(all_ids),
            "total_search_entries": int(
                _read_json(CACHE_ROOT / "search_ids.json").get("total_count")
                or len(all_ids)
            ),
            "prefilter_passing_entries": len(prefilter_ids),
            "downloaded_selected_entries": len(selection_ids),
            "downloaded_results_entries": len(downloaded_ids),
            "graphql_missing_entries": len(graphql_raw.get("missing") or []),
            "undownloaded_total_11346": len(undownloaded_ids),
            "prefilter_passing_undownloaded_366": len(
                prefilter_undownloaded
            ),
            "nonprefilter_undownloaded_10980": len(
                nonprefilter_undownloaded
            ),
        },
        "prefilter_rule_reproduction_2025": prefilter_rule_check,
        "graphql_polymer_fetch": {
            "manifest_path": graphql_manifest.get("manifest_path"),
            "manifest_sha256": graphql_manifest.get("manifest_sha256"),
            "n_ids_requested": graphql_manifest.get("n_ids_requested"),
            "n_pages": graphql_manifest.get("n_pages"),
            "total_response_bytes": graphql_manifest.get(
                "total_response_bytes"
            ),
            "null_entry_ids_count": len(
                graphql_manifest.get("null_entry_ids") or []
            ),
            "missing_alias_pages": graphql_manifest.get(
                "missing_alias_pages"
            ),
            "missing_polymer_metadata_count": len(
                missing_polymer_metadata
            ),
        },
        "sequence_counts": sequence_counts,
        "nonprefilter_10980_metadata_reevaluated_with_passing_ligand_count": len(
            nonprefilter_eligible
        ),
        "nonprefilter_10980_metadata_reevaluated_with_passing_ligand_ids": sorted(
            nonprefilter_eligible
        ),
        "prefilter_passing_366_pdb_ids": prefilter_undownloaded,
        "nonprefilter_10980_pdb_ids": nonprefilter_undownloaded,
        "undownloaded_11346_pdb_ids": undownloaded_ids,
        "entries": records,
        "g4_pool_json_path": str(G4_POOL_JSON_PATH),
        "g4_pool_json_present": G4_POOL_JSON_PATH.is_file(),
        "g4_target_sequences_path": str(G4_FASTA_PATH),
        "g4_target_sequences_sha256": _sha256_file(G4_FASTA_PATH),
    }
    out_path = analysis_dir / "undownloaded_11346_metadata.json"
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = _write_json_atomic(out_path, result)
    if action_log is not None:
        action_log.append(
            _action(
                "build_2025_undownloaded_metadata",
                detail={
                    "undownloaded": len(undownloaded_ids),
                    "prefilter_366": len(prefilter_undownloaded),
                },
            )
        )
    return result


def fetch_selected_2800_polymer_metadata(
    *,
    metadata_dir: str | Path = METADATA_DIR,
    analysis_dir: str | Path = ANALYSIS_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fetch polymer sequences for all 2,800 selected entries (completes 14,146 pool)."""
    metadata_dir = Path(metadata_dir)
    analysis_dir = Path(analysis_dir)
    selection = _read_json(CACHE_ROOT / "candidates_selection_2800.json")
    selected_ids = sorted(
        str(entry["pdb_id"]) for entry in selection.get("entries") or []
    )
    if len(selected_ids) != 2800:
        raise RuntimeError(f"selected IDs {len(selected_ids)} != 2800")
    page_dir = metadata_dir / "2025_selected_polymer_pages"
    manifest_path = page_dir / "pages_manifest.json"
    if manifest_path.is_file():
        graphql_manifest = _read_json(manifest_path)
    else:
        graphql_manifest = fetch_graphql_pages(
            selected_ids,
            fields=GRAPHQL_POLYMER_FIELDS,
            page_dir=page_dir,
            batch_size=100,
            label="2025_selected_2800_polymer",
            action_log=action_log,
        )
    polymer_entries = load_graphql_pages(page_dir)
    missing = sorted(pdb_id for pdb_id in selected_ids if pdb_id not in polymer_entries)
    cached_meta = _read_json(CACHE_ROOT / "graphql_raw.json").get("entries") or {}
    prefilter_ids = {
        str(entry["pdb_id"])
        for entry in (
            _read_json(CACHE_ROOT / "prefilter_passing2.json").get("entries")
            or []
        )
    }
    records = []
    for pdb_id in selected_ids:
        meta = cached_meta.get(pdb_id) or {}
        poly_entry = polymer_entries.get(pdb_id) or {}
        sequences = extract_polymer_sequences_from_graphql_entry(poly_entry)
        records.append(
            {
                "pdb_id": pdb_id,
                "initial_release_date": (
                    (meta.get("rcsb_accession_info") or {}).get(
                        "initial_release_date"
                    )
                ),
                "resolution": (
                    (
                        (meta.get("rcsb_entry_info") or {}).get(
                            "resolution_combined"
                        )
                        or [None]
                    )[0]
                ),
                "r_free": (
                    ((meta.get("refine") or [{}])[0] or {}).get(
                        "ls_R_factor_R_free"
                    )
                ),
                "nonpolymer_entity_count": (
                    (meta.get("rcsb_entry_info") or {}).get(
                        "nonpolymer_entity_count"
                    )
                ),
                "polymer_sequences": sequences,
                "n_polymer_sequences": len(sequences),
                "has_polymer_sequences": bool(sequences),
                "is_prefilter_passing": pdb_id in prefilter_ids,
                "is_selected_2800": True,
            }
        )
    result = {
        "schema_id": "betelgeuze.step11_stage1_4_selected_2800_polymer/1.0.0",
        "graphql_polymer_fetch": {
            "manifest_path": graphql_manifest.get("manifest_path"),
            "manifest_sha256": graphql_manifest.get("manifest_sha256"),
            "n_ids_requested": graphql_manifest.get("n_ids_requested"),
            "n_pages": graphql_manifest.get("n_pages"),
            "total_response_bytes": graphql_manifest.get(
                "total_response_bytes"
            ),
            "null_entry_ids_count": len(
                graphql_manifest.get("null_entry_ids") or []
            ),
            "missing_polymer_metadata_count": len(missing),
        },
        "selected_2800_count": len(selected_ids),
        "entries_with_polymer_sequences": sum(
            1 for record in records if record["polymer_sequences"]
        ),
        "entries_without_polymer_sequences": sum(
            1 for record in records if not record["polymer_sequences"]
        ),
        "raw_sequence_occurrences": sum(
            record["n_polymer_sequences"] for record in records
        ),
        "unique_sequences": len(
            {
                sequence
                for record in records
                for sequence in record["polymer_sequences"]
            }
        ),
        "polymer_sequence_list_sha256": _sha256_text(
            "\n".join(
                f"{record['pdb_id']}:{_sha256_text('|'.join(record['polymer_sequences']))}"
                for record in records
            )
        ),
        "entries": records,
    }
    out_path = analysis_dir / "selected_2800_polymer_metadata.json"
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = _write_json_atomic(
        out_path, result
    )
    if action_log is not None:
        action_log.append(
            _action(
                "fetch_selected_2800_polymer_metadata",
                detail={"selected_ids": len(selected_ids)},
            )
        )
    return result


def query_2024_search_payload() -> dict[str, Any]:
    return {
        "query": {
            "type": "group",
            "logical_operator": "and",
            "nodes": [
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "rcsb_accession_info.initial_release_date",
                        "operator": "greater_or_equal",
                        "value": CUTOFF_2024_FROM,
                    },
                },
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "rcsb_accession_info.initial_release_date",
                        "operator": "less_or_equal",
                        "value": CUTOFF_2024_TO,
                    },
                },
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "exptl.method",
                        "operator": "exact_match",
                        "value": "X-RAY DIFFRACTION",
                    },
                },
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "rcsb_entry_info.resolution_combined",
                        "operator": "less_or_equal",
                        "value": 2.5,
                    },
                },
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "rcsb_entry_info.nonpolymer_entity_count",
                        "operator": "greater_or_equal",
                        "value": 1,
                    },
                },
            ],
        },
        "return_type": "entry",
        "request_options": {
            "paginate": {"start": 0, "rows": 10000},
            "results_content_type": ["experimental"],
        },
    }


def fetch_2024_sensitivity_metadata(
    *,
    metadata_dir: str | Path = METADATA_DIR,
    analysis_dir: str | Path = ANALYSIS_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Search + GraphQL metadata/sequences for 2024 temporal sensitivity."""
    metadata_dir = Path(metadata_dir)
    analysis_dir = Path(analysis_dir)
    search_dir = metadata_dir / "search_2024"
    query = query_2024_search_payload()
    search_manifest = search_rcsb_ids(
        query,
        out_dir=search_dir,
        label="2024_sensitivity",
        action_log=action_log,
    )
    ids = list(search_manifest.get("ids") or [])
    page_dir = metadata_dir / "2024_full_pages"
    manifest_path = page_dir / "pages_manifest.json"
    if manifest_path.is_file():
        graphql_manifest = _read_json(manifest_path)
    else:
        graphql_manifest = fetch_graphql_pages(
            ids,
            fields=GRAPHQL_FULL_FIELDS,
            page_dir=page_dir,
            batch_size=60,
            label="2024_sensitivity_full_metadata",
            action_log=action_log,
        )
    entries = load_graphql_pages(page_dir)
    missing_entries = sorted(pdb_id for pdb_id in ids if pdb_id not in entries)
    records = []
    prefilter_records = []
    release_dates = []
    missing_meta_fields = 0
    for pdb_id in ids:
        entry = entries.get(pdb_id)
        if entry is None:
            continue
        pre = stage1_prefilter_2024_entry(pdb_id, entry)
        sequences = extract_polymer_sequences_from_graphql_entry(entry)
        release = str(
            (entry.get("rcsb_accession_info") or {}).get(
                "initial_release_date"
            )
            or ""
        )
        if release:
            release_dates.append(release)
        resolution = pre["resolution"]
        rfree = pre["r_free"]
        if release == "" or resolution is None or rfree is None:
            missing_meta_fields += 1
        record = {
            "pdb_id": pdb_id,
            "initial_release_date": release,
            "resolution": resolution,
            "r_free": rfree,
            "nonpolymer_entity_count": (
                (entry.get("rcsb_entry_info") or {}).get(
                    "nonpolymer_entity_count"
                )
            ),
            "polymer_sequences": sequences,
            "n_polymer_sequences": len(sequences),
            "has_polymer_sequences": bool(sequences),
            "prefilter_passing": bool(pre["has_passing_ligand"]),
            "passing_ligand_count": len(pre["passing_ligands"]),
            "chosen_ligand": pre.get("chosen_ligand"),
            "prefilter_reject_reason": pre.get("reject_reason"),
        }
        records.append(record)
        if pre["has_passing_ligand"]:
            prefilter_records.append(
                {
                    "pdb_id": pdb_id,
                    "initial_release_date": release,
                    "resolution": resolution,
                    "r_free": rfree,
                    "passing_ligands": pre["passing_ligands"],
                    "chosen_ligand": pre["chosen_ligand"],
                }
            )
    summary = {
        "schema_id": "betelgeuze.step11_stage1_4_metadata_2024/1.0.0",
        "label": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
        "applied_to_stage1": False,
        "frozen_temporal_cutoff_unchanged": "2025-01-01T00:00:00Z",
        "sensitivity_window": {
            "from": CUTOFF_2024_FROM,
            "to": CUTOFF_2024_TO,
        },
        "search_api": {
            "query_payload": search_manifest.get("query_payload"),
            "query_json_path": search_manifest.get("query_json_path"),
            "query_sha256": search_manifest.get("query_sha256"),
            "search_manifest_path": search_manifest.get("manifest_path"),
            "search_manifest_sha256": search_manifest.get("manifest_sha256"),
            "total_count": search_manifest.get("total_count"),
            "n_ids_returned": search_manifest.get("n_ids_returned"),
            "n_unique_ids": search_manifest.get("n_unique_ids"),
            "response_pages": search_manifest.get("response_pages"),
            "license": "RCSB PDB data CC0 1.0",
        },
        "graphql_metadata_fetch": {
            "manifest_path": graphql_manifest.get("manifest_path"),
            "manifest_sha256": graphql_manifest.get("manifest_sha256"),
            "n_ids_requested": graphql_manifest.get("n_ids_requested"),
            "n_pages": graphql_manifest.get("n_pages"),
            "total_response_bytes": graphql_manifest.get(
                "total_response_bytes"
            ),
            "null_entry_ids_count": len(
                graphql_manifest.get("null_entry_ids") or []
            ),
            "missing_alias_pages": graphql_manifest.get(
                "missing_alias_pages"
            ),
        },
        "counts": {
            "search_total_count": search_manifest.get("total_count"),
            "entries_fetched": len(entries),
            "missing_entries_metadata_count": len(missing_entries),
            "missing_required_metadata_field_entries": missing_meta_fields,
            "release_date_min": min(release_dates) if release_dates else None,
            "release_date_max": max(release_dates) if release_dates else None,
            "entries_with_polymer_sequences": sum(
                1 for record in records if record["polymer_sequences"]
            ),
            "entries_without_polymer_sequences": sum(
                1 for record in records if not record["polymer_sequences"]
            ),
            "raw_sequence_occurrences": sum(
                record["n_polymer_sequences"] for record in records
            ),
            "unique_sequences": len(
                {
                    sequence
                    for record in records
                    for sequence in record["polymer_sequences"]
                }
            ),
            "stage1_prefilter_passing_entries": len(prefilter_records),
            "stage1_prefilter_passing_ligand_total": sum(
                record["passing_ligand_count"] for record in records
            ),
            "prefilter_passing_entries_with_polymer_sequences": sum(
                1
                for record in records
                if record["prefilter_passing"] and record["polymer_sequences"]
            ),
            "prefilter_raw_sequence_occurrences": sum(
                record["n_polymer_sequences"]
                for record in records
                if record["prefilter_passing"]
            ),
            "prefilter_unique_sequences": len(
                {
                    sequence
                    for record in records
                    if record["prefilter_passing"]
                    for sequence in record["polymer_sequences"]
                }
            ),
        },
        "prefilter_passing_pdb_ids": sorted(
            record["pdb_id"] for record in prefilter_records
        ),
        "prefilter_passing_entries": prefilter_records,
        "entries": records,
        "labels": {
            "protocol": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
            "metadata_and_sequence_only": True,
            "mmcif_downloads": 0,
            "posebusters_or_leakage_assertion": "NOT_RUN_2024_SENSITIVITY",
            "applied_to_stage1": False,
            "frozen_cutoff_2025_unchanged": True,
        },
    }
    out_path = analysis_dir / "metadata_2024_sensitivity.json"
    summary["persistent_cache_path"] = str(out_path)
    summary["persistent_cache_sha256"] = _write_json_atomic(out_path, summary)
    if action_log is not None:
        action_log.append(
            _action(
                "fetch_2024_sensitivity_metadata",
                detail={
                    "search_total": search_manifest.get("total_count"),
                    "n_fetched": len(entries),
                },
            )
        )
    return summary


# ---------------------------------------------------------------------------
# Sequence-universe construction, MMseqs2 span search, and clustering
# ---------------------------------------------------------------------------


def _run_easysearch(
    query_fasta: Path,
    target_fasta: Path,
    output_tsv: Path,
    tmp_dir: Path,
    *,
    extra_flags: Sequence[str] = (),
    threads: int = MAX_MMSEQS_THREADS,
) -> dict[str, Any]:
    base = _load_base()
    tmp_dir.parent.mkdir(parents=True, exist_ok=True)
    output_tsv.parent.mkdir(parents=True, exist_ok=True)
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    if output_tsv.exists():
        output_tsv.unlink()
    env = dict(os.environ)
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    command = [
        str(base.MMSEQS_BINARY),
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(output_tsv),
        str(tmp_dir),
        *base.MMSEQS_EASYSEARCH_SEARCH_FLAGS,
        *extra_flags,
        "--format-output",
        _SPAN_FORMAT_OUTPUT,
        "--threads",
        str(int(threads)),
    ]
    t0 = time.time()
    proc = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    elapsed = round(time.time() - t0, 3)
    if proc.returncode != 0 or not output_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 easy-search failed rc={proc.returncode}: "
            f"{proc.stderr[-1200:]}"
        )
    rows = sum(
        1
        for _ in output_tsv.open("rb")
    )
    return {
        "command": command,
        "returncode": int(proc.returncode),
        "elapsed_sec": elapsed,
        "rows": rows,
        "output_path": str(output_tsv),
        "output_sha256": _sha256_file(output_tsv),
        "query_fasta": str(query_fasta),
        "query_fasta_sha256": _sha256_file(query_fasta),
        "target_fasta": str(target_fasta),
        "target_fasta_sha256": _sha256_file(target_fasta),
        "threads": int(threads),
        "stderr_tail": proc.stderr[-500:],
    }


def _write_fasta(path: Path, records: Sequence[tuple[str, str]]) -> str:
    for identifier, sequence in records:
        if not sequence:
            raise ValueError(f"empty_sequence_in_fasta:{identifier}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for identifier, sequence in records:
            handle.write(f">{identifier}\n{sequence}\n")
    tmp.replace(path)
    return _sha256_file(path)


def _read_fasta_simple(path: Path) -> dict[str, str]:
    base = _load_base()
    return base.read_fasta_sequences(path)


def build_2025_sequence_universe(
    *,
    metadata_dir: str | Path = METADATA_DIR,
    analysis_dir: str | Path = ANALYSIS_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build unique sequence universe for all 14,146 post-2025 entries + refs."""
    metadata_dir = Path(metadata_dir)
    analysis_dir = Path(analysis_dir)
    und = _read_json(analysis_dir / "undownloaded_11346_metadata.json")
    sel = _read_json(analysis_dir / "selected_2800_polymer_metadata.json")
    und_records = list(und.get("entries") or [])
    sel_records = list(sel.get("entries") or [])
    if len(und_records) != 11346 or len(sel_records) != 2800:
        raise RuntimeError("unexpected undownloaded/selected metadata counts")
    und_by_pdb = {str(record["pdb_id"]): record for record in und_records}
    sel_by_pdb = {str(record["pdb_id"]): record for record in sel_records}
    if set(und_by_pdb) & set(sel_by_pdb):
        raise RuntimeError("undownloaded and selected PDB sets overlap")
    if len(set(und_by_pdb) | set(sel_by_pdb)) != 14146:
        raise RuntimeError("combined 2025+ pool != 14,146")
    existing772 = _read_json(CACHE_ROOT / "query_candidates.json")["entries"]
    existing772_by_pdb = {str(entry["pdb_id"]): entry for entry in existing772}
    existing772_ids = set(existing772_by_pdb)
    existing772_sequences: set[str] = set()
    for entry in existing772:
        for sequence in entry.get("full_chain_sequences") or []:
            existing772_sequences.add(str(sequence).upper())
    s13_evidence = _read_json(STAGE11_3_JSON_PATH)
    priority313_ids = {
        str(pid)
        for pid in s13_evidence.get("scope_313", {}).get(
            "priority_313_pdb_ids", []
        )
    }
    if len(priority313_ids) != 313:
        raise RuntimeError("priority313 IDs != 313")
    s13_new_queries = _read_json(STAGE11_3_DIR / "new_query_candidates.json")
    priority313_sequences: set[str] = set()
    for record in s13_new_queries.get("entries") or []:
        for sequence in record.get("full_chain_sequences") or []:
            priority313_sequences.add(str(sequence).upper())
    for pdb_id in priority313_ids:
        selected_record = sel_by_pdb.get(pdb_id)
        if record_sequences := (
            selected_record.get("polymer_sequences") if selected_record else None
        ):
            priority313_sequences.update(str(seq).upper() for seq in record_sequences)
    # Prior cohorts + G4 sequence reference union.
    ref_map = _read_json(CACHE_ROOT / "ref_full_map.json")
    ref_fasta = _read_fasta_simple(CACHE_ROOT / "ref_full.fasta")
    ref_sequences = {str(seq).upper() for seq in ref_fasta.values()}
    ref_map_ids = {str(entry["id"]) for entry in ref_map}
    if set(ref_fasta) != ref_map_ids:
        raise RuntimeError("ref_full.fasta IDs != ref_full_map")
    g4_fasta = (
        _read_fasta_simple(G4_FASTA_PATH) if G4_FASTA_PATH.is_file() else {}
    )
    g4_sequences = {str(seq).upper() for seq in g4_fasta.values()}
    g4_in_ref = len(g4_sequences & ref_sequences)
    g4_extra = g4_sequences - ref_sequences
    prior_g4_sequences = ref_sequences | g4_sequences
    # Candidate sequence universe.
    all_sequence_set: set[str] = set(prior_g4_sequences)
    all_sequence_set.update(existing772_sequences)
    all_sequence_set.update(priority313_sequences)
    for record in und_records + sel_records:
        all_sequence_set.update(
            str(seq).upper() for seq in record.get("polymer_sequences") or []
        )
    sorted_sequences = sorted(all_sequence_set)
    seq_id_by_sequence = {
        sequence: f"s{index:06d}"
        for index, sequence in enumerate(sorted_sequences)
    }
    sequence_by_id = {
        f"s{index:06d}": sequence
        for index, sequence in enumerate(sorted_sequences)
    }
    owner_sequences: dict[str, list[str]] = {}
    entries_meta: dict[str, dict[str, Any]] = {}
    for pdb_id, record in und_by_pdb.items():
        seqs = sorted(
            {str(seq).upper() for seq in record.get("polymer_sequences") or []}
        )
        owner_sequences[pdb_id] = [seq_id_by_sequence[seq] for seq in seqs]
        entries_meta[pdb_id] = {
            "pdb_id": pdb_id,
            "source": "undownloaded_2025",
            "is_undownloaded": True,
            "is_selected_2800": False,
            "is_prefilter_366": bool(record.get("is_prefilter_undownloaded_366")),
            "is_nonprefilter_10980": bool(
                record.get("is_nonprefilter_undownloaded_10980")
            ),
            "is_existing772": pdb_id in existing772_ids,
            "is_priority313": pdb_id in priority313_ids,
            "resolution": record.get("resolution"),
            "r_free": record.get("r_free"),
            "initial_release_date": record.get("initial_release_date"),
            "has_chosen_ligand_metadata": bool(
                record.get("has_chosen_ligand_metadata")
            ),
            "chosen_ligand_ccd": record.get("chosen_ligand_ccd"),
            "n_sequences": len(seqs),
        }
    for pdb_id, record in sel_by_pdb.items():
        seqs = sorted(
            {str(seq).upper() for seq in record.get("polymer_sequences") or []}
        )
        owner_sequences[pdb_id] = [seq_id_by_sequence[seq] for seq in seqs]
        entries_meta[pdb_id] = {
            "pdb_id": pdb_id,
            "source": "selected_2800_2025",
            "is_undownloaded": False,
            "is_selected_2800": True,
            "is_prefilter_366": False,
            "is_nonprefilter_10980": False,
            "is_existing772": pdb_id in existing772_ids,
            "is_priority313": pdb_id in priority313_ids,
            "resolution": record.get("resolution"),
            "r_free": record.get("r_free"),
            "initial_release_date": record.get("initial_release_date"),
            "has_chosen_ligand_metadata": False,
            "chosen_ligand_ccd": None,
            "n_sequences": len(seqs),
        }
    if len(entries_meta) != 14146:
        raise RuntimeError("entry metadata count != 14146")
    # Sequence-level source tags, keyed by sequence ID.
    seq_tags_by_id: dict[str, set[str]] = {}
    for sequence in sorted_sequences:
        tags: set[str] = set()
        if sequence in prior_g4_sequences:
            tags.add("prior_g4")
        if sequence in existing772_sequences:
            tags.add("existing772")
        if sequence in priority313_sequences:
            tags.add("priority313")
        seq_tags_by_id[seq_id_by_sequence[sequence]] = tags
    for pdb_id, seq_ids in owner_sequences.items():
        meta = entries_meta[pdb_id]
        for seq_id in seq_ids:
            tags = seq_tags_by_id[seq_id]
            if meta["is_undownloaded"]:
                if meta["is_prefilter_366"]:
                    tags.add("undownloaded366")
                else:
                    tags.add("undownloaded10980")
            if meta["is_selected_2800"]:
                tags.add("selected2800")
            if meta["is_existing772"]:
                tags.add("existing772")
            if meta["is_priority313"]:
                tags.add("priority313")
    candidate_unique_seq_ids = sorted(
        {
            seq_id
            for seq_ids in owner_sequences.values()
            for seq_id in seq_ids
        }
    )
    target_seq_ids = [f"s{index:06d}" for index in range(len(sorted_sequences))]
    query_fasta = analysis_dir / "seq_queries_2025_all_14146.fasta"
    target_fasta = analysis_dir / "seq_targets_2025_all_plus_refs.fasta"
    query_sha = _write_fasta(
        query_fasta,
        [(seq_id, sequence_by_id[seq_id]) for seq_id in candidate_unique_seq_ids],
    )
    target_sha = _write_fasta(
        target_fasta,
        [(seq_id, sequence_by_id[seq_id]) for seq_id in target_seq_ids],
    )
    # Convert tag sets and entry records to JSON-safe structures.
    seq_tags_json = {
        seq_id: sorted(tags) for seq_id, tags in seq_tags_by_id.items()
    }
    universe = {
        "schema_id": "betelgeuze.step11_stage1_4_sequence_universe_2025/1.0.0",
        "source_metadata": {
            "undownloaded_metadata_path": str(
                analysis_dir / "undownloaded_11346_metadata.json"
            ),
            "undownloaded_sha256": _sha256_file(
                analysis_dir / "undownloaded_11346_metadata.json"
            ),
            "selected_metadata_path": str(
                analysis_dir / "selected_2800_polymer_metadata.json"
            ),
            "selected_sha256": _sha256_file(
                analysis_dir / "selected_2800_polymer_metadata.json"
            ),
            "existing772_query_candidates_sha256": _sha256_file(
                CACHE_ROOT / "query_candidates.json"
            ),
            "priority313_evidence_sha256": _sha256_file(STAGE11_3_JSON_PATH),
            "priority313_new_query_cache_sha256": _sha256_file(
                STAGE11_3_DIR / "new_query_candidates.json"
            ),
            "ref_full_fasta_sha256": _sha256_file(
                CACHE_ROOT / "ref_full.fasta"
            ),
            "ref_full_map_sha256": _sha256_file(
                CACHE_ROOT / "ref_full_map.json"
            ),
            "g4_target_sequences_path": str(G4_FASTA_PATH),
            "g4_target_sequences_sha256": _sha256_file(G4_FASTA_PATH),
            "g4_pool_json_present": G4_POOL_JSON_PATH.is_file(),
        },
        "reference_coverage": {
            "prior_g4_unique_sequences": len(prior_g4_sequences),
            "ref_full_unique_sequences": len(ref_sequences),
            "g4_fasta_sequences": len(g4_sequences),
            "g4_fasta_sequences_present_in_ref_full": g4_in_ref,
            "g4_fasta_extra_sequences_added": len(g4_extra),
            "existing772_entries": len(existing772_ids),
            "existing772_sequences": len(existing772_sequences),
            "priority313_entries": len(priority313_ids),
            "priority313_sequences": len(priority313_sequences),
            "priority313_all_in_selected_2800": bool(
                priority313_ids <= set(sel_by_pdb)
            ),
            "existing772_all_in_selected_2800": bool(
                existing772_ids <= set(sel_by_pdb)
            ),
        },
        "sequence_counts": {
            "total_unique_sequences_in_universe": len(sorted_sequences),
            "candidate_unique_sequences_queries": len(candidate_unique_seq_ids),
            "selected_unique_sequences": len(
                {
                    seq_id
                    for pdb_id, seq_ids in owner_sequences.items()
                    if entries_meta[pdb_id]["is_selected_2800"]
                    for seq_id in seq_ids
                }
            ),
            "undownloaded_unique_sequences": len(
                {
                    seq_id
                    for pdb_id, seq_ids in owner_sequences.items()
                    if entries_meta[pdb_id]["is_undownloaded"]
                    for seq_id in seq_ids
                }
            ),
            "prefilter366_unique_sequences": len(
                {
                    seq_id
                    for pdb_id, seq_ids in owner_sequences.items()
                    if entries_meta[pdb_id]["is_prefilter_366"]
                    for seq_id in seq_ids
                }
            ),
            "prior_g4_reference_unique_sequences": len(prior_g4_sequences),
            "reference_only_sequences": len(
                set(target_seq_ids) - set(candidate_unique_seq_ids)
            ),
        },
        "entries_by_source": {
            "all_14146": len(entries_meta),
            "selected_2800": sum(
                1 for meta in entries_meta.values() if meta["is_selected_2800"]
            ),
            "undownloaded_11346": sum(
                1 for meta in entries_meta.values() if meta["is_undownloaded"]
            ),
            "undownloaded_prefilter_366": sum(
                1 for meta in entries_meta.values() if meta["is_prefilter_366"]
            ),
            "undownloaded_nonprefilter_10980": sum(
                1 for meta in entries_meta.values() if meta["is_nonprefilter_10980"]
            ),
            "existing772": sum(
                1 for meta in entries_meta.values() if meta["is_existing772"]
            ),
            "priority313": sum(
                1 for meta in entries_meta.values() if meta["is_priority313"]
            ),
        },
        "query_fasta_path": str(query_fasta),
        "query_fasta_sha256": query_sha,
        "target_fasta_path": str(target_fasta),
        "target_fasta_sha256": target_sha,
        "candidate_unique_sequence_ids": candidate_unique_seq_ids,
        "target_sequence_ids": target_seq_ids,
        "sequence_by_id": sequence_by_id,
        "seq_id_by_sequence": seq_id_by_sequence,
        "seq_tags_by_id": seq_tags_json,
        "owner_sequences": owner_sequences,
        "entries": entries_meta,
    }
    out_path = analysis_dir / "sequence_universe_2025.json"
    universe["persistent_cache_path"] = str(out_path)
    universe["persistent_cache_sha256"] = _write_json_atomic(
        out_path, universe
    )
    if action_log is not None:
        action_log.append(
            _action(
                "build_2025_sequence_universe",
                detail=universe["sequence_counts"],
            )
        )
    return universe


def run_2025_universe_mmseqs(
    universe: Mapping[str, Any],
    *,
    work_dir: str | Path = WORK_DIR,
    analysis_dir: str | Path = ANALYSIS_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    work_dir = Path(work_dir)
    analysis_dir = Path(analysis_dir)
    output_tsv = analysis_dir / "mm_2025_queries_vs_all_span.tsv"
    tmp_dir = work_dir / "mm_2025_queries_vs_all_tmp"
    search = _run_easysearch(
        Path(universe["query_fasta_path"]),
        Path(universe["target_fasta_path"]),
        output_tsv,
        tmp_dir,
        extra_flags=(),
        threads=MAX_MMSEQS_THREADS,
    )
    metadata = {
        "schema_id": "betelgeuze.step11_stage1_4_mmseqs_2025/1.0.0",
        "search": search,
        "universe_sha256": universe.get("persistent_cache_sha256"),
        "mmseqs_release": "15-6f452",
        "mmseqs_binary": str(_load_base().MMSEQS_BINARY),
        "mmseqs_binary_sha256": _sha256_file(_load_base().MMSEQS_BINARY),
    }
    out_path = analysis_dir / "mm_2025_search_metadata.json"
    metadata["persistent_cache_path"] = str(out_path)
    metadata["persistent_cache_sha256"] = _write_json_atomic(
        out_path, metadata
    )
    if action_log is not None:
        action_log.append(
            _action(
                "run_2025_universe_mmseqs",
                detail={"rows": search["rows"], "elapsed_sec": search["elapsed_sec"]},
            )
        )
    return metadata


def _components_for(nodes: Iterable[str], edges: Iterable[Any], base: Any) -> dict[str, Any]:
    node_set = set(str(node) for node in nodes)
    filtered = sorted(
        (str(a), str(b))
        for a, b in edges
        if str(a) in node_set and str(b) in node_set
    )
    return base._core.build_connected_components(sorted(node_set), filtered)


def analyze_2025_clusters(
    universe: Mapping[str, Any],
    mm_meta: Mapping[str, Any],
    *,
    analysis_dir: str | Path = ANALYSIS_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    base = _load_base()
    analysis_dir = Path(analysis_dir)
    output_path = Path(mm_meta["search"]["output_path"])
    parsed_rows = base._core.parse_mmseqs_file(
        output_path, columns=_SPAN_COLUMNS
    )
    sequence_by_id = universe["sequence_by_id"]
    seq_tags = {
        seq_id: set(tags)
        for seq_id, tags in (universe.get("seq_tags_by_id") or {}).items()
    }
    entries_meta = universe["entries"]
    owner_sequences = universe["owner_sequences"]
    # Parse hits into unique sequence edges and split statistics.
    seq_edges: set[tuple[str, str]] = set()
    raw_rows = 0
    qualifying_rows = 0
    qualifying_same_seq_skipped = 0
    hit_stats_by_query_scope: dict[str, Any] = {
        "undownloaded_queries": {
            "raw_rows": 0,
            "qualifying_rows": 0,
            "raw_rows_by_target_tag": collections.Counter(),
            "qualifying_rows_by_target_tag": collections.Counter(),
            "qualifying_edges_by_target_tag": collections.Counter(),
            "raw_rows_by_query_stratum": collections.Counter(),
            "qualifying_rows_by_query_stratum": collections.Counter(),
        },
        "selected_only_queries": {
            "raw_rows": 0,
            "qualifying_rows": 0,
            "raw_rows_by_target_tag": collections.Counter(),
            "qualifying_rows_by_target_tag": collections.Counter(),
            "qualifying_edges_by_target_tag": collections.Counter(),
            "raw_rows_by_query_stratum": collections.Counter(),
            "qualifying_rows_by_query_stratum": collections.Counter(),
        },
    }
    edge_target_tags: dict[tuple[str, str], set[str]] = {}
    for hit in parsed_rows:
        raw_rows += 1
        query_seq = str(hit.get("query"))
        target_seq = str(hit.get("target"))
        if query_seq not in sequence_by_id or target_seq not in sequence_by_id:
            raise RuntimeError("MMseqs hit ID outside universe")
        q_und = bool(
            seq_tags.get(query_seq, set())
            & {"undownloaded366", "undownloaded10980"}
        )
        q_sel = "selected2800" in seq_tags.get(query_seq, set())
        q_scope = (
            "undownloaded_queries"
            if q_und
            else ("selected_only_queries" if q_sel else "reference_only_queries")
        )
        if q_scope in hit_stats_by_query_scope:
            stats = hit_stats_by_query_scope[q_scope]
            stats["raw_rows"] += 1
            target_tags = seq_tags.get(target_seq, set())
            for tag in (
                "prior_g4",
                "existing772",
                "priority313",
                "undownloaded366",
                "undownloaded10980",
                "selected2800",
            ):
                if tag in target_tags:
                    stats["raw_rows_by_target_tag"][tag] += 1
            if q_scope == "undownloaded_queries":
                stratum = (
                    "prefilter_366"
                    if "undownloaded366" in seq_tags.get(query_seq, set())
                    else "nonprefilter_10980"
                )
                stats["raw_rows_by_query_stratum"][stratum] += 1
        qualifies = bool(
            base._core.is_full_chain_hit(
                hit,
                min_fident=base.FULL_CHAIN_MIN_FIDENT,
                min_cov=base.FULL_CHAIN_MIN_COVERAGE,
            )
        )
        if not qualifies:
            continue
        qualifying_rows += 1
        if query_seq == target_seq:
            qualifying_same_seq_skipped += 1
            continue
        edge = (
            (query_seq, target_seq)
            if query_seq < target_seq
            else (target_seq, query_seq)
        )
        seq_edges.add(edge)
        if q_scope in hit_stats_by_query_scope:
            stats = hit_stats_by_query_scope[q_scope]
            stats["qualifying_rows"] += 1
            target_tags = seq_tags.get(target_seq, set())
            for tag in (
                "prior_g4",
                "existing772",
                "priority313",
                "undownloaded366",
                "undownloaded10980",
                "selected2800",
            ):
                if tag in target_tags:
                    stats["qualifying_rows_by_target_tag"][tag] += 1
                if tag in target_tags:
                    stats["qualifying_edges_by_target_tag"].setdefault(
                        tag, set()
                    )
            if q_scope == "undownloaded_queries":
                stratum = (
                    "prefilter_366"
                    if "undownloaded366" in seq_tags.get(query_seq, set())
                    else "nonprefilter_10980"
                )
                stats["qualifying_rows_by_query_stratum"][stratum] += 1
        target_tags = seq_tags.get(target_seq, set())
        edge_target_tags.setdefault(edge, set()).update(target_tags)
    # Compute unique qualifying edges by target category for undownloaded queries.
    und_query_seq_ids = {
        seq_id
        for pdb_id, seq_ids in owner_sequences.items()
        if entries_meta[pdb_id]["is_undownloaded"]
        for seq_id in seq_ids
    }
    und_edge_tag_counts: collections.Counter[str] = collections.Counter()
    und_edges_total = 0
    und_self_candidate_edges = 0
    for a, b in seq_edges:
        if a in und_query_seq_ids or b in und_query_seq_ids:
            und_edges_total += 1
            if a in und_query_seq_ids and b in und_query_seq_ids:
                und_self_candidate_edges += 1
            other = b if a in und_query_seq_ids else a
            tags = seq_tags.get(other, set())
            for tag in (
                "prior_g4",
                "existing772",
                "priority313",
                "undownloaded366",
                "undownloaded10980",
                "selected2800",
            ):
                if tag in tags:
                    und_edge_tag_counts[tag] += 1
    # ---- Primary undownloaded graph: undownloaded entries + undownloaded/reference seqs.
    reference_tags = {"prior_g4", "existing772", "priority313"}
    allowed_seq_primary = {
        seq_id
        for seq_id, tags in seq_tags.items()
        if tags & (reference_tags | {"undownloaded366", "undownloaded10980"})
    }
    und_entry_ids = sorted(
        pdb_id for pdb_id, meta in entries_meta.items() if meta["is_undownloaded"]
    )
    primary_nodes = {f"e:{pdb_id}" for pdb_id in und_entry_ids} | {
        f"s:{seq_id}" for seq_id in allowed_seq_primary
    }
    primary_edges: list[tuple[str, str]] = []
    for pdb_id in und_entry_ids:
        for seq_id in owner_sequences[pdb_id]:
            if seq_id in allowed_seq_primary:
                primary_edges.append((f"e:{pdb_id}", f"s:{seq_id}"))
    for a, b in seq_edges:
        if a in allowed_seq_primary and b in allowed_seq_primary:
            primary_edges.append((f"s:{a}", f"s:{b}"))
    primary_components = _components_for(primary_nodes, primary_edges, base)
    novel_clusters = []
    reference_linked_clusters = []
    novel_entry_count = 0
    novel_prefilter_entry_count = 0
    novel_nonprefilter_entry_count = 0
    for component in primary_components["components"]:
        entries = sorted(
            node[2:] for node in component if node.startswith("e:")
        )
        if not entries:
            continue
        seq_nodes = [node[2:] for node in component if node.startswith("s:")]
        ref_sources = sorted(
            {
                tag
                for seq_node in seq_nodes
                for tag in seq_tags.get(seq_node, set())
                if tag in reference_tags
            }
        )
        prefilter_entries = sorted(
            pdb_id
            for pdb_id in entries
            if entries_meta[pdb_id]["is_prefilter_366"]
        )
        nonprefilter_entries = sorted(
            pdb_id
            for pdb_id in entries
            if entries_meta[pdb_id]["is_nonprefilter_10980"]
        )
        cluster_record = {
            "cluster_id": "pc_" + _sha256_text("|".join(entries))[:16],
            "candidate_entries": entries,
            "n_candidate_entries": len(entries),
            "prefilter_366_entries": prefilter_entries,
            "n_prefilter_366_entries": len(prefilter_entries),
            "nonprefilter_10980_entries": nonprefilter_entries,
            "n_nonprefilter_10980_entries": len(nonprefilter_entries),
            "sequence_count": len(seq_nodes),
            "reference_sources": ref_sources,
            "is_novel": not ref_sources,
        }
        if ref_sources:
            reference_linked_clusters.append(cluster_record)
        else:
            novel_clusters.append(cluster_record)
            novel_entry_count += len(entries)
            novel_prefilter_entry_count += len(prefilter_entries)
            novel_nonprefilter_entry_count += len(nonprefilter_entries)
    novel_clusters.sort(
        key=lambda item: (
            -item["n_candidate_entries"],
            item["candidate_entries"],
        )
    )
    reference_linked_clusters.sort(
        key=lambda item: (
            -item["n_candidate_entries"],
            item["candidate_entries"],
        )
    )
    novel_with_366 = [
        cluster for cluster in novel_clusters if cluster["n_prefilter_366_entries"] > 0
    ]
    novel_only_nonprefilter = [
        cluster
        for cluster in novel_clusters
        if cluster["n_prefilter_366_entries"] == 0
    ]
    novel_with_both = [
        cluster
        for cluster in novel_clusters
        if cluster["n_prefilter_366_entries"] > 0
        and cluster["n_nonprefilter_10980_entries"] > 0
    ]
    # Entry-level novelty status for the 366 and all entries.
    entry_to_primary_cluster: dict[str, str] = {}
    for cluster in novel_clusters + reference_linked_clusters:
        for pdb_id in cluster["candidate_entries"]:
            entry_to_primary_cluster[pdb_id] = cluster["cluster_id"]
    # ---- Combined graph (all 14,146 candidate owners) for comparisons.
    all_entry_ids = sorted(entries_meta)
    all_seq_ids = sorted(seq_tags)
    combined_nodes = {f"e:{pdb_id}" for pdb_id in all_entry_ids} | {
        f"s:{seq_id}" for seq_id in all_seq_ids
    }
    combined_edges: list[tuple[str, str]] = []
    for pdb_id in all_entry_ids:
        for seq_id in owner_sequences[pdb_id]:
            combined_edges.append((f"e:{pdb_id}", f"s:{seq_id}"))
    for a, b in seq_edges:
        combined_edges.append((f"s:{a}", f"s:{b}"))
    combined_components = _components_for(combined_nodes, combined_edges, base)
    combined_entry_component: dict[str, list[str]] = {}
    combined_seq_component: dict[str, list[str]] = {}
    for component in combined_components["components"]:
        entries = [node[2:] for node in component if node.startswith("e:")]
        seqs = [node[2:] for node in component if node.startswith("s:")]
        for pdb_id in entries:
            combined_entry_component[pdb_id] = component
        for seq_id in seqs:
            combined_seq_component[seq_id] = component
    selected_entry_ids = {
        pdb_id for pdb_id, meta in entries_meta.items() if meta["is_selected_2800"]
    }
    selected_components_with_entries: dict[str, dict[str, Any]] = {}
    for component in combined_components["components"]:
        sel_entries = sorted(
            node[2:]
            for node in component
            if node.startswith("e:")
            and node[2:] in selected_entry_ids
        )
        if not sel_entries:
            continue
        seq_nodes = [node[2:] for node in component if node.startswith("s:")]
        ref_sources = sorted(
            {
                tag
                for seq_node in seq_nodes
                for tag in seq_tags.get(seq_node, set())
                if tag in reference_tags
            }
        )
        selected_components_with_entries[
            "sc_" + _sha256_text("|".join(sel_entries))[:16]
        ] = {
            "selected_entries": sel_entries,
            "n_selected_entries": len(sel_entries),
            "reference_sources": ref_sources,
            "is_prior_g4_linked": "prior_g4" in ref_sources,
            "sequence_count": len(seq_nodes),
        }
    selected_clusters_total = len(selected_components_with_entries)
    selected_clusters_no_prior_g4 = sum(
        1
        for item in selected_components_with_entries.values()
        if not item["is_prior_g4_linked"]
    )
    # Map primary novel clusters into combined components and overlap with
    # selected-2800 / baseline populations.
    existing772_id_set = {
        str(entry["pdb_id"])
        for entry in _read_json(CACHE_ROOT / "query_candidates.json")[
            "entries"
        ]
    }
    priority313_ids = {
        str(pid)
        for pid in _read_json(STAGE11_3_JSON_PATH)
        .get("scope_313", {})
        .get("priority_313_pdb_ids", [])
    }
    primary_novel_overlap_selected = []
    for cluster in novel_clusters:
        example_entry = cluster["candidate_entries"][0]
        combined_component = combined_entry_component.get(example_entry, [])
        selected_members = sorted(
            node[2:]
            for node in combined_component
            if node.startswith("e:")
            and node[2:] in selected_entry_ids
        )
        selected_other = sorted(
            pdb_id
            for pdb_id in selected_members
            if pdb_id not in existing772_id_set
            and pdb_id not in priority313_ids
        )
        selected_baseline = sorted(
            pdb_id
            for pdb_id in selected_members
            if pdb_id in existing772_id_set or pdb_id in priority313_ids
        )
        primary_novel_overlap_selected.append(
            {
                "primary_cluster_id": cluster["cluster_id"],
                "n_candidate_entries": cluster["n_candidate_entries"],
                "n_prefilter_366_entries": cluster["n_prefilter_366_entries"],
                "represented_in_selected_2800": bool(selected_members),
                "selected_2800_nonselected_entries": selected_other,
                "selected_2800_baseline_entries": selected_baseline,
                "n_selected_other_entries": len(selected_other),
                "n_selected_baseline_entries": len(selected_baseline),
            }
        )
    novel_represented_selected = [
        item for item in primary_novel_overlap_selected
        if item["represented_in_selected_2800"]
    ]
    novel_absent_selected = [
        item for item in primary_novel_overlap_selected
        if not item["represented_in_selected_2800"]
    ]
    novel_366_ids = {cluster["cluster_id"] for cluster in novel_with_366}
    novel_366_represented_selected = [
        item
        for item in novel_represented_selected
        if item["primary_cluster_id"] in novel_366_ids
    ]
    novel_366_absent_selected = [
        item
        for item in novel_absent_selected
        if item["primary_cluster_id"] in novel_366_ids
    ]
    size_stats = {
        "primary_novel_entry_cluster_sizes": _stats(
            [cluster["n_candidate_entries"] for cluster in novel_clusters]
        ),
        "primary_reference_linked_entry_cluster_sizes": _stats(
            [
                cluster["n_candidate_entries"]
                for cluster in reference_linked_clusters
            ]
        ),
        "primary_novel_sequence_cluster_sizes": _stats(
            [cluster["sequence_count"] for cluster in novel_clusters]
        ),
        "primary_reference_linked_sequence_cluster_sizes": _stats(
            [cluster["sequence_count"] for cluster in reference_linked_clusters]
        ),
    }
    top_novel = []
    for cluster in novel_clusters[:20]:
        top_novel.append(
            {
                "cluster_id": cluster["cluster_id"],
                "n_candidate_entries": cluster["n_candidate_entries"],
                "n_prefilter_366_entries": cluster["n_prefilter_366_entries"],
                "n_nonprefilter_10980_entries": cluster[
                    "n_nonprefilter_10980_entries"
                ],
                "sequence_count": cluster["sequence_count"],
                "candidate_entries": cluster["candidate_entries"][:20],
            }
        )
    reference_source_cluster_counts = {
        source: sum(
            1
            for cluster in reference_linked_clusters
            if source in cluster["reference_sources"]
        )
        for source in sorted(reference_tags)
    }
    reference_source_entry_counts = {
        source: sum(
            cluster["n_candidate_entries"]
            for cluster in reference_linked_clusters
            if source in cluster["reference_sources"]
        )
        for source in sorted(reference_tags)
    }
    novel_prefilter_366_cluster_entries = sum(
        cluster["n_candidate_entries"] for cluster in novel_with_366
    )
    summary = {
        "schema_id": "betelgeuze.step11_stage1_4_cluster_2025/1.0.0",
        "sequence_universe_counts": universe["sequence_counts"],
        "entries_by_source": universe["entries_by_source"],
        "mmseqs_search": {
            "rows": mm_meta["search"]["rows"],
            "output_sha256": mm_meta["search"]["output_sha256"],
            "elapsed_sec": mm_meta["search"]["elapsed_sec"],
            "command": mm_meta["search"]["command"],
            "parsed_rows": len(parsed_rows),
            "raw_hit_rows": raw_rows,
            "qualifying_full_chain_span_rows": qualifying_rows,
            "qualifying_same_sequence_rows_skipped": qualifying_same_seq_skipped,
            "unique_qualifying_sequence_edges": len(seq_edges),
            "undownloaded_query_raw_rows": hit_stats_by_query_scope[
                "undownloaded_queries"
            ]["raw_rows"],
            "undownloaded_query_qualifying_rows": hit_stats_by_query_scope[
                "undownloaded_queries"
            ]["qualifying_rows"],
            "undownloaded_query_raw_rows_by_target_tag": {
                key: int(value)
                for key, value in sorted(
                    hit_stats_by_query_scope["undownloaded_queries"][
                        "raw_rows_by_target_tag"
                    ].items()
                )
            },
            "undownloaded_query_qualifying_rows_by_target_tag": {
                key: int(value)
                for key, value in sorted(
                    hit_stats_by_query_scope["undownloaded_queries"][
                        "qualifying_rows_by_target_tag"
                    ].items()
                )
            },
            "undownloaded_query_qualifying_rows_by_query_stratum": {
                key: int(value)
                for key, value in sorted(
                    hit_stats_by_query_scope["undownloaded_queries"][
                        "qualifying_rows_by_query_stratum"
                    ].items()
                )
            },
            "undownloaded_query_raw_rows_by_query_stratum": {
                key: int(value)
                for key, value in sorted(
                    hit_stats_by_query_scope["undownloaded_queries"][
                        "raw_rows_by_query_stratum"
                    ].items()
                )
            },
            "undownloaded_query_unique_qualifying_edges": und_edges_total,
            "undownloaded_self_candidate_unique_edges": und_self_candidate_edges,
            "undownloaded_query_unique_qualifying_edges_by_target_tag": {
                key: int(value)
                for key, value in sorted(und_edge_tag_counts.items())
            },
            "selected_only_query_raw_rows": hit_stats_by_query_scope[
                "selected_only_queries"
            ]["raw_rows"],
            "selected_only_query_qualifying_rows": hit_stats_by_query_scope[
                "selected_only_queries"
            ]["qualifying_rows"],
        },
        "primary_undownloaded_cluster_analysis": {
            "cluster_definition": (
                "Connected components via shared core over undownloaded entries "
                "(11,346) and allowed sequences (undownloaded candidate "
                "sequences + prior/G4 + existing772 + priority313 sequences); "
                "sequence edges require core.is_full_chain_hit(fident>=0.30, "
                "query_span_coverage>=0.80, target_span_coverage>=0.80); "
                "novel = component contains no prior_g4/existing772/priority313 "
                "reference sequence."
            ),
            "total_candidate_entry_clusters": len(novel_clusters)
            + len(reference_linked_clusters),
            "novel_independent_entry_clusters": len(novel_clusters),
            "reference_linked_entry_clusters": len(reference_linked_clusters),
            "novel_entry_count": novel_entry_count,
            "novel_prefilter_366_entry_count": novel_prefilter_entry_count,
            "novel_nonprefilter_10980_entry_count": (
                novel_nonprefilter_entry_count
            ),
            "novel_clusters_with_prefilter_366": len(novel_with_366),
            "novel_clusters_only_nonprefilter_10980": len(
                novel_only_nonprefilter
            ),
            "novel_clusters_with_both_prefilter_366_and_nonprefilter": len(
                novel_with_both
            ),
            "novel_clusters_with_prefilter_366_entry_coverage": len(
                novel_366_ids
            ),
            "novel_clusters_with_prefilter_366_total_candidate_entries": (
                novel_prefilter_366_cluster_entries
            ),
            "prefilter_366_entries_in_novel_clusters": novel_prefilter_entry_count,
            "prefilter_366_entries_in_reference_linked_clusters": (
                366 - novel_prefilter_entry_count
            ),
            "reference_linked_clusters_by_reference_source": (
                reference_source_cluster_counts
            ),
            "reference_linked_entries_by_reference_source": (
                reference_source_entry_counts
            ),
            "size_stats": size_stats,
            "top_20_novel_clusters": top_novel,
            "cluster_first_tail_366_novel_clusters_pdb_ids": sorted(
                cluster["candidate_entries"][0]
                for cluster in novel_with_366
            ),
        },
        "selected_2800_comparison": {
            "selected_2800_entry_cluster_count": selected_clusters_total,
            "selected_2800_clusters_not_prior_g4_linked": (
                selected_clusters_no_prior_g4
            ),
            "primary_undownloaded_novel_clusters_total": len(novel_clusters),
            "primary_novel_clusters_also_represented_in_selected_2800": len(
                novel_represented_selected
            ),
            "primary_novel_clusters_absent_from_selected_2800": len(
                novel_absent_selected
            ),
            "primary_novel_366_clusters_also_represented_in_selected_2800": len(
                novel_366_represented_selected
            ),
            "primary_novel_366_clusters_absent_from_selected_2800": len(
                novel_366_absent_selected
            ),
            "overlap_details": primary_novel_overlap_selected,
            "note": (
                "Selected-2800 comparison uses the full graph over all 14,146 "
                "entries; a primary undownloaded novel cluster is counted as "
                "represented in selected-2800 if its combined component "
                "contains any selected-2800 entry node."
            ),
        },
    }
    full = dict(summary)
    full["primary_novel_clusters"] = novel_clusters
    full["primary_reference_linked_clusters"] = reference_linked_clusters
    full["entry_primary_cluster_status"] = entry_to_primary_cluster
    out_path = analysis_dir / "cluster_2025_analysis.json"
    full["persistent_cache_path"] = str(out_path)
    full["persistent_cache_sha256"] = _write_json_atomic(out_path, full)
    # Return summary with cluster lists (needed for representative selection)
    # but keep a compact flag for evidence assembly.
    summary["primary_novel_clusters"] = novel_clusters
    summary["persistent_cache_path"] = str(out_path)
    summary["persistent_cache_sha256"] = full["persistent_cache_sha256"]
    if action_log is not None:
        action_log.append(
            _action(
                "analyze_2025_clusters",
                detail={
                    "novel_clusters": len(novel_clusters),
                    "novel_366_clusters": len(novel_with_366),
                },
            )
        )
    return summary


def _stats(values: Sequence[float]) -> dict[str, Any]:
    nums = [float(value) for value in values]
    if not nums:
        return {"n": 0, "min": None, "median": None, "max": None, "mean": None}
    return {
        "n": len(nums),
        "min": min(nums),
        "median": float(statistics.median(nums)),
        "max": max(nums),
        "mean": sum(nums) / len(nums),
    }


def select_cluster_representatives(
    novel_clusters: Sequence[Mapping[str, Any]],
    entries_meta: Mapping[str, Mapping[str, Any]],
    *,
    max_downloads: int = MAX_REPRESENTATIVE_DOWNLOADS,
    max_per_cluster: int = 2,
    prefilter_stratum_flag: str = "is_prefilter_366",
) -> dict[str, Any]:
    """Pure deterministic cluster-first representative selector (<=500).

    Only clusters containing at least one prefilter-passing entry are eligible
    (all other entries have no eligible passing ligand under Stage-1 metadata
    prefilter); primary = first deterministic candidate per eligible novel
    cluster, secondary = second distinct candidate per cluster while budget
    remains.  Deterministic candidate order:
    (has_chosen_ligand_metadata desc, resolution asc, r_free asc, pdb_id asc).
    """
    if max_downloads < 0 or max_per_cluster < 1 or max_per_cluster > 2:
        raise ValueError("invalid download/cluster bounds")
    eligible_clusters = []
    ineligible_clusters = []
    for cluster in novel_clusters:
        cluster_id = str(cluster.get("cluster_id"))
        members = list(cluster.get("candidate_entries") or [])
        prefilter_members = [
            pdb_id
            for pdb_id in members
            if entries_meta.get(pdb_id, {}).get(prefilter_stratum_flag)
        ]
        eligible_members = [pdb_id for pdb_id in prefilter_members]
        if not eligible_members:
            ineligible_clusters.append(cluster_id)
            continue
        ineligible_members = [
            pdb_id for pdb_id in members if pdb_id not in set(eligible_members)
        ]

        def _key(pdb_id: str):
            meta = entries_meta.get(pdb_id, {})
            resolution = meta.get("resolution")
            rfree = meta.get("r_free")
            return (
                0 if meta.get("has_chosen_ligand_metadata") else 1,
                float(resolution) if isinstance(resolution, (int, float)) else 1e9,
                float(rfree) if isinstance(rfree, (int, float)) else 1e9,
                str(pdb_id),
            )

        ordered = sorted(eligible_members, key=_key)
        excluded_noncandidate = sorted(ineligible_members)
        eligible_clusters.append(
            {
                "cluster_id": cluster_id,
                "n_candidate_entries": len(members),
                "ordered_eligible_pdbs": ordered,
                "n_eligible_pdbs": len(ordered),
                "excluded_ineligible_member_count": len(excluded_noncandidate),
            }
        )
    eligible_clusters.sort(
        key=lambda item: (item["ordered_eligible_pdbs"][0], item["cluster_id"])
    )
    selected = []
    cluster_coverage = {}
    if max_downloads > 0:
        for cluster in eligible_clusters:
            if len(selected) >= max_downloads:
                break
            pdb_id = cluster["ordered_eligible_pdbs"][0]
            selected.append(
                {
                    "pdb_id": pdb_id,
                    "cluster_id": cluster["cluster_id"],
                    "selection_role": "primary",
                    "selection_rank": 0,
                    "n_prefilter_candidates_in_cluster": cluster[
                        "n_eligible_pdbs"
                    ],
                    "n_candidate_entries_in_cluster": cluster[
                        "n_candidate_entries"
                    ],
                    "deterministic_order": cluster["ordered_eligible_pdbs"],
                }
            )
            cluster_coverage[cluster["cluster_id"]] = 1
        # Second representatives round-robin in deterministic cluster order.
        for rank in range(1, max_per_cluster):
            for cluster in eligible_clusters:
                if len(selected) >= max_downloads:
                    break
                if cluster["n_eligible_pdbs"] <= rank:
                    continue
                if cluster_coverage.get(cluster["cluster_id"], 0) != rank:
                    continue
                # Ensure previous ranks selected for this cluster.
                selected_for_cluster = cluster_coverage.get(
                    cluster["cluster_id"], 0
                )
                if selected_for_cluster < rank:
                    continue
                pdb_id = cluster["ordered_eligible_pdbs"][rank]
                selected.append(
                    {
                        "pdb_id": pdb_id,
                        "cluster_id": cluster["cluster_id"],
                        "selection_role": "secondary",
                        "selection_rank": rank,
                        "n_prefilter_candidates_in_cluster": cluster[
                            "n_eligible_pdbs"
                        ],
                        "n_candidate_entries_in_cluster": cluster[
                            "n_candidate_entries"
                        ],
                        "deterministic_order": cluster[
                            "ordered_eligible_pdbs"
                        ],
                    }
                )
                cluster_coverage[cluster["cluster_id"]] = rank + 1
    selected_pdbs = [item["pdb_id"] for item in selected]
    clusters_covered = sorted({item["cluster_id"] for item in selected})
    return {
        "selection_rule": (
            "Eligible novel clusters = clusters with >=1 prefilter-passing 366 "
            "entry with chosen-ligand metadata; deterministic order per cluster "
            "= (has_chosen_ligand_metadata desc, resolution asc, r_free asc, "
            "pdb_id asc); primary = first entry of every eligible cluster in "
            "sorted order, secondary (up to 2 total per cluster) round-robin "
            "while download budget remains; non-prefilter entries have no "
            "eligible passing Stage-1 ligand (metadata re-evaluation = 0) and "
            "are labeled UNSAMPLED_NONPREFILTER_10980."
        ),
        "max_downloads": int(max_downloads),
        "max_per_cluster": int(max_per_cluster),
        "eligible_novel_clusters_total": len(eligible_clusters),
        "ineligible_novel_clusters_total": len(ineligible_clusters),
        "eligible_novel_clusters_covered": len(clusters_covered),
        "eligible_novel_clusters_uncovered": max(
            0, len(eligible_clusters) - len(clusters_covered)
        ),
        "selected_count": len(selected),
        "primary_selected_count": sum(
            1 for item in selected if item["selection_role"] == "primary"
        ),
        "secondary_selected_count": sum(
            1 for item in selected if item["selection_role"] == "secondary"
        ),
        "selected_pdb_ids": selected_pdbs,
        "selected_entries": selected,
        "cluster_coverage": cluster_coverage,
        "eligible_cluster_details": eligible_clusters,
        "ineligible_cluster_ids": sorted(ineligible_clusters),
        "nonprefilter_scope_status": (
            "UNSAMPLED_NONPREFILTER_10980: 0/10,980 entries have eligible "
            "passing Stage-1 ligand under metadata re-evaluation; not "
            "downloaded for structural/PB/leakage evaluation"
        ),
        "within_budget": bool(len(selected) <= max_downloads),
    }


def analyze_2024_sensitivity_clusters(
    *,
    metadata_dir: str | Path = METADATA_DIR,
    analysis_dir: str | Path = ANALYSIS_DIR,
    work_dir: str | Path = WORK_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Metadata+sequence-only 2024 sensitivity clustering vs 2025+ pool."""
    base = _load_base()
    metadata_dir = Path(metadata_dir)
    analysis_dir = Path(analysis_dir)
    work_dir = Path(work_dir)
    meta24 = _read_json(analysis_dir / "metadata_2024_sensitivity.json")
    records24 = list(meta24.get("entries") or [])
    universe25 = _read_json(analysis_dir / "sequence_universe_2025.json")
    seq25 = universe25["sequence_by_id"]
    tags25 = {
        seq_id: set(tags)
        for seq_id, tags in universe25.get("seq_tags_by_id", {}).items()
    }
    # Build combined unique sequence map: keep 2025 IDs, add new 2024 IDs.
    sequence_to_id: dict[str, str] = {
        sequence: seq_id for seq_id, sequence in seq25.items()
    }
    next_new_index = 0
    query24_ids: list[str] = []
    entry24_sequences: dict[str, list[str]] = {}
    for record in records24:
        pdb_id = str(record["pdb_id"])
        seq_ids = []
        for sequence in sorted(
            {str(seq).upper() for seq in record.get("polymer_sequences") or []}
        ):
            if sequence in sequence_to_id:
                seq_id = sequence_to_id[sequence]
            else:
                seq_id = f"y{next_new_index:06d}"
                next_new_index += 1
                sequence_to_id[sequence] = seq_id
            seq_ids.append(seq_id)
            if seq_id.startswith("y"):
                tags25.setdefault(seq_id, set())
        entry24_sequences[pdb_id] = sorted(set(seq_ids))
    query24_ids = sorted(
        {seq_id for seq_ids in entry24_sequences.values() for seq_id in seq_ids}
    )
    # Build sequence_by_id for all 2025 targets and 2024-new IDs before
    # writing either FASTA; 2024-new queries (y000000...) are absent from
    # seq25, so resolving them after the write would silently emit "".
    id_to_sequence = dict(seq25)
    for sequence, seq_id in sequence_to_id.items():
        if seq_id not in id_to_sequence:
            id_to_sequence[seq_id] = sequence
    if any(not id_to_sequence.get(seq_id) for seq_id in query24_ids):
        raise ValueError("empty_sequence_in_2024_query_fasta")
    query_fasta = analysis_dir / "seq_queries_2024_sensitivity.fasta"
    target_fasta = analysis_dir / "seq_targets_2024_plus_2025_plus_prior.fasta"
    query_sha = _write_fasta(
        query_fasta,
        [(seq_id, id_to_sequence[seq_id]) for seq_id in query24_ids],
    )
    target_all_ids = sorted(id_to_sequence)
    target_sha = _write_fasta(
        target_fasta,
        [(seq_id, id_to_sequence[seq_id]) for seq_id in target_all_ids],
    )
    output_tsv = analysis_dir / "mm_2024_queries_vs_2025_prior_span.tsv"
    search = _run_easysearch(
        query_fasta,
        target_fasta,
        output_tsv,
        work_dir / "mm_2024_sensitivity_tmp",
        extra_flags=(),
        threads=MAX_MMSEQS_THREADS,
    )
    rows = base._core.parse_mmseqs_file(
        output_tsv, columns=_SPAN_COLUMNS
    )
    query24_set = set(query24_ids)
    # Sequence tags for 2024 novelty classification.
    seq_tags_24: dict[str, set[str]] = {}
    for seq_id, tags in tags25.items():
        if "prior_g4" in tags:
            seq_tags_24.setdefault(seq_id, set()).add("prior_g4")
        if tags & {"selected2800", "undownloaded366", "undownloaded10980"}:
            if "undownloaded366" in tags or "undownloaded10980" in tags:
                seq_tags_24.setdefault(seq_id, set()).add(
                    "pool_2025_undownloaded"
                )
            if "selected2800" in tags:
                seq_tags_24.setdefault(seq_id, set()).add(
                    "pool_2025_selected2800"
                )
    edges: set[tuple[str, str]] = set()
    raw_rows = 0
    qualifying_rows = 0
    for hit in rows:
        raw_rows += 1
        qseq = str(hit["query"])
        tseq = str(hit["target"])
        if qseq not in query24_set or tseq not in id_to_sequence:
            continue
        if not base._core.is_full_chain_hit(
            hit,
            min_fident=base.FULL_CHAIN_MIN_FIDENT,
            min_cov=base.FULL_CHAIN_MIN_COVERAGE,
        ):
            continue
        qualifying_rows += 1
        if qseq == tseq:
            continue
        edges.add((qseq, tseq) if qseq < tseq else (tseq, qseq))
    # Graph nodes: 2024 entry owners + all 2024/reference sequence nodes.
    nodes = {f"y24:{record['pdb_id']}" for record in records24}
    for seq_id in sorted(
        query24_set
        | {
            seq_id
            for seq_id, tags in seq_tags_24.items()
            if tags
        }
    ):
        nodes.add(f"seq:{seq_id}")
    graph_edges: list[tuple[str, str]] = []
    for pdb_id, seq_ids in entry24_sequences.items():
        for seq_id in seq_ids:
            graph_edges.append((f"y24:{pdb_id}", f"seq:{seq_id}"))
    for a, b in edges:
        if a in query24_set and b in query24_set:
            graph_edges.append((f"seq:{a}", f"seq:{b}"))
        elif a in query24_set and b in seq_tags_24:
            graph_edges.append((f"seq:{a}", f"seq:{b}"))
        elif b in query24_set and a in seq_tags_24:
            graph_edges.append((f"seq:{b}", f"seq:{a}"))
    components = _components_for(nodes, graph_edges, base)
    novel_clusters = []
    reference_linked = []
    prefilter_by_pdb = {
        str(record["pdb_id"]): bool(record.get("prefilter_passing"))
        for record in records24
    }
    for comp in components["components"]:
        entries = sorted(
            node[4:] for node in comp if node.startswith("y24:")
        )
        if not entries:
            continue
        seq_nodes = [
            node[4:] for node in comp if node.startswith("seq:")
        ]
        ref_sources = sorted(
            {
                tag
                for seq_node in seq_nodes
                for tag in seq_tags_24.get(seq_node, set())
            }
        )
        # If a 2024 query sequence is itself identical to a 2025/prior
        # sequence, the same sequence tag marks the component reference-linked.
        prefilter_entries = sorted(
            pdb_id for pdb_id in entries if prefilter_by_pdb.get(pdb_id)
        )
        rec = {
            "cluster_id": "c24_" + _sha256_text("|".join(entries))[:16],
            "candidate_entries": entries,
            "n_candidate_entries": len(entries),
            "prefilter_2024_entries": prefilter_entries,
            "n_prefilter_2024_entries": len(prefilter_entries),
            "sequence_count": len(seq_nodes),
            "reference_sources": ref_sources,
            "is_novel": not ref_sources,
        }
        if ref_sources:
            reference_linked.append(rec)
        else:
            novel_clusters.append(rec)
    novel_clusters.sort(
        key=lambda item: (-item["n_candidate_entries"], item["candidate_entries"])
    )
    reference_linked.sort(
        key=lambda item: (-item["n_candidate_entries"], item["candidate_entries"])
    )
    novel_prefilter = [
        c for c in novel_clusters if c["n_prefilter_2024_entries"] > 0
    ]
    reference_source_counts = {
        source: sum(
            1 for c in reference_linked if source in c["reference_sources"]
        )
        for source in (
            "prior_g4",
            "pool_2025_undownloaded",
            "pool_2025_selected2800",
        )
    }
    reference_source_entry_counts = {
        source: sum(
            c["n_candidate_entries"]
            for c in reference_linked
            if source in c["reference_sources"]
        )
        for source in (
            "prior_g4",
            "pool_2025_undownloaded",
            "pool_2025_selected2800",
        )
    }
    # Prefilter-2024 subset breakdown of entry clusters / novel clusters.
    prefilter_pdbs = {pdb for pdb, flag in prefilter_by_pdb.items() if flag}
    prefilter_entry_to_cluster = {}
    for cluster in novel_clusters + reference_linked:
        for pdb_id in cluster["candidate_entries"]:
            if pdb_id in prefilter_pdbs:
                prefilter_entry_to_cluster[pdb_id] = cluster
    prefilter_novel_entries = sum(
        1
        for pdb_id in prefilter_pdbs
        if pdb_id in prefilter_entry_to_cluster
        and prefilter_entry_to_cluster[pdb_id]["is_novel"]
    )
    prefilter_reference_linked_entries = len(prefilter_pdbs) - prefilter_novel_entries
    result = {
        "schema_id": "betelgeuze.step11_stage1_4_cluster_2024_sensitivity/1.0.0",
        "label": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
        "applied_to_stage1": False,
        "frozen_temporal_cutoff_unchanged": "2025-01-01T00:00:00Z",
        "sensitivity_window": {
            "from": CUTOFF_2024_FROM,
            "to": CUTOFF_2024_TO,
        },
        "metadata_source": {
            "metadata_2024_path": str(
                analysis_dir / "metadata_2024_sensitivity.json"
            ),
            "metadata_2024_sha256": _sha256_file(
                analysis_dir / "metadata_2024_sensitivity.json"
            ),
            "query_json_sha256": meta24.get("search_api", {}).get(
                "query_sha256"
            ),
        },
        "sequence_counts": {
            "entries_2024": len(records24),
            "prefilter_passing_entries_2024": len(prefilter_pdbs),
            "raw_sequence_occurrences": sum(
                record.get("n_polymer_sequences", 0) for record in records24
            ),
            "unique_sequences_2024": len(query24_ids),
            "unique_sequences_2025_prior_target": len(target_all_ids),
            "unique_sequences_2024_new_not_in_2025_prior": sum(
                1 for seq_id in query24_ids if seq_id.startswith("y")
            ),
        },
        "mmseqs_search": {
            "rows": search["rows"],
            "output_sha256": search["output_sha256"],
            "elapsed_sec": search["elapsed_sec"],
            "command": search["command"],
            "parsed_rows": len(rows),
            "raw_hit_rows": raw_rows,
            "qualifying_full_chain_span_rows": qualifying_rows,
            "unique_qualifying_sequence_edges": len(edges),
            "query_fasta_sha256": query_sha,
            "target_fasta_sha256": target_sha,
        },
        "cluster_analysis": {
            "cluster_definition": (
                "Connected components via shared core over 2024 entries and "
                "2024+2025+prior/G4 unique sequences; sequence edges require "
                "core.is_full_chain_hit(fident>=0.30, span coverage>=0.80 both "
                "sides); novel = no prior_g4 or 2025 candidate pool sequence "
                "in component (2025 pool includes selected 2,800 + all 11,346 "
                "undownloaded sequences)."
            ),
            "total_2024_entry_clusters": len(novel_clusters)
            + len(reference_linked),
            "novel_independent_2024_entry_clusters": len(novel_clusters),
            "reference_linked_2024_entry_clusters": len(reference_linked),
            "novel_2024_entry_count": sum(
                c["n_candidate_entries"] for c in novel_clusters
            ),
            "reference_linked_2024_entry_count": sum(
                c["n_candidate_entries"] for c in reference_linked
            ),
            "novel_clusters_with_2024_prefilter_passing_entries": len(
                novel_prefilter
            ),
            "novel_2024_prefilter_passing_entry_count": prefilter_novel_entries,
            "reference_linked_2024_prefilter_passing_entry_count": (
                prefilter_reference_linked_entries
            ),
            "novel_2024_prefilter_passing_clusters": [
                {
                    "cluster_id": c["cluster_id"],
                    "n_candidate_entries": c["n_candidate_entries"],
                    "n_prefilter_2024_entries": c[
                        "n_prefilter_2024_entries"
                    ],
                    "prefilter_2024_entries": c["prefilter_2024_entries"][:20],
                    "sequence_count": c["sequence_count"],
                }
                for c in novel_prefilter
            ],
            "reference_linked_clusters_by_source": reference_source_counts,
            "reference_linked_entries_by_source": reference_source_entry_counts,
            "novel_entry_cluster_size_stats": _stats(
                [c["n_candidate_entries"] for c in novel_clusters]
            ),
            "reference_linked_entry_cluster_size_stats": _stats(
                [c["n_candidate_entries"] for c in reference_linked]
            ),
            "top_20_novel_2024_clusters": [
                {
                    "cluster_id": c["cluster_id"],
                    "n_candidate_entries": c["n_candidate_entries"],
                    "n_prefilter_2024_entries": c[
                        "n_prefilter_2024_entries"
                    ],
                    "candidate_entries": c["candidate_entries"][:20],
                }
                for c in novel_clusters[:20]
            ],
        },
        "labels": {
            "protocol": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
            "metadata_and_sequence_only": True,
            "mmcif_downloads": 0,
            "posebusters_or_leakage_assertion": "NOT_RUN_2024_SENSITIVITY",
            "applied_to_stage1": False,
        },
        "search_metadata": {
            "search_total_count": meta24.get("search_api", {}).get(
                "total_count"
            ),
            "query_sha256": meta24.get("search_api", {}).get("query_sha256"),
            "graphql_manifest_sha256": meta24.get(
                "graphql_metadata_fetch", {}
            ).get("manifest_sha256"),
        },
    }
    full = dict(result)
    full["novel_clusters"] = novel_clusters
    full["reference_linked_clusters"] = reference_linked
    out_path = analysis_dir / "cluster_2024_sensitivity.json"
    full["persistent_cache_path"] = str(out_path)
    full["persistent_cache_sha256"] = _write_json_atomic(out_path, full)
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = full["persistent_cache_sha256"]
    if action_log is not None:
        action_log.append(
            _action(
                "analyze_2024_sensitivity_clusters",
                detail={
                    "novel_2024_clusters": len(novel_clusters),
                    "novel_2024_prefilter_clusters": len(novel_prefilter),
                },
            )
        )
    return result


def build_representative_selection(
    *,
    analysis_dir: str | Path = ANALYSIS_DIR,
    max_downloads: int = MAX_REPRESENTATIVE_DOWNLOADS,
    max_per_cluster: int = 2,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    analysis_dir = Path(analysis_dir)
    cluster_file = _read_json(analysis_dir / "cluster_2025_analysis.json")
    und_meta = _read_json(analysis_dir / "undownloaded_11346_metadata.json")
    entries_meta = {
        str(record["pdb_id"]): record for record in und_meta.get("entries") or []
    }
    # Normalize metadata booleans used by pure selector.
    for pdb_id, record in entries_meta.items():
        record["is_prefilter_366"] = bool(
            record.get("is_prefilter_undownloaded_366")
        )
        record["has_chosen_ligand_metadata"] = bool(
            record.get("has_chosen_ligand_metadata")
        )
    novel_clusters = list(cluster_file.get("primary_novel_clusters") or [])
    selection = select_cluster_representatives(
        novel_clusters,
        entries_meta,
        max_downloads=max_downloads,
        max_per_cluster=max_per_cluster,
    )
    selection["source_cluster_analysis_sha256"] = _sha256_file(
        analysis_dir / "cluster_2025_analysis.json"
    )
    selection["source_undownloaded_metadata_sha256"] = _sha256_file(
        analysis_dir / "undownloaded_11346_metadata.json"
    )
    selection["prefilter_366_novel_clusters_total"] = sum(
        1
        for cluster in novel_clusters
        if any(
            entries_meta.get(pdb_id, {}).get("is_prefilter_366")
            for pdb_id in cluster.get("candidate_entries") or []
        )
    )
    selection["nonprefilter_novel_clusters_total"] = sum(
        1
        for cluster in novel_clusters
        if not any(
            entries_meta.get(pdb_id, {}).get("is_prefilter_366")
            for pdb_id in cluster.get("candidate_entries") or []
        )
    )
    selection["all_novel_clusters_total"] = len(novel_clusters)
    selection["prefilter_366_novel_cluster_entries_covered"] = sorted(
        {
            pdb_id
            for cluster in novel_clusters
            for pdb_id in cluster.get("candidate_entries") or []
            if entries_meta.get(pdb_id, {}).get("is_prefilter_366")
            and pdb_id
            in set(
                pdb_id
                for item in selection["selected_entries"]
                for pdb_id in [item["pdb_id"]]
            )
        }
    )
    selection["selected_metadata_preview"] = [
        {
            "pdb_id": item["pdb_id"],
            "cluster_id": item["cluster_id"],
            "selection_role": item["selection_role"],
            "resolution": entries_meta[item["pdb_id"]].get("resolution"),
            "r_free": entries_meta[item["pdb_id"]].get("r_free"),
            "initial_release_date": entries_meta[item["pdb_id"]].get(
                "initial_release_date"
            ),
            "chosen_ligand_ccd": entries_meta[item["pdb_id"]].get(
                "chosen_ligand_ccd"
            ),
        }
        for item in selection["selected_entries"]
    ]
    selection["schema_id"] = (
        "betelgeuze.step11_stage1_4_representative_selection/1.0.0"
    )
    selection["prefilter_366_cluster_first_efficiency"] = {
        "prefilter_366_entries_total": 366,
        "prefilter_366_novel_clusters_total": selection[
            "prefilter_366_novel_clusters_total"
        ],
        "selected_representatives_total": selection["selected_count"],
        "downloads_saved_vs_downloading_all_366_prefilter_entries": (
            366 - selection["selected_count"]
        ),
        "novel_clusters_covered_by_selected": selection[
            "eligible_novel_clusters_covered"
        ],
        "novel_clusters_uncovered_by_selected": selection[
            "eligible_novel_clusters_uncovered"
        ],
        "note": (
            "Cluster-first selection downloads <=2 deterministic reps per "
            "novel cluster containing prefilter-passing 366 entries; all 32 "
            "such clusters are covered; remaining nonprefilter novel clusters "
            "are UNSAMPLED because 0/10,980 have an eligible passing ligand."
        ),
    }
    out_path = analysis_dir / "representative_selection.json"
    selection["persistent_cache_path"] = str(out_path)
    selection["persistent_cache_sha256"] = _write_json_atomic(
        out_path, selection
    )
    if action_log is not None:
        action_log.append(
            _action(
                "build_representative_selection",
                detail={
                    "selected": selection["selected_count"],
                    "clusters_covered": selection[
                        "eligible_novel_clusters_covered"
                    ],
                },
            )
        )
    return selection


def _http_download_file(
    url: str,
    dest_path: Path,
    *,
    timeout: int = HTTP_TIMEOUT_SEC,
    max_retries: int = HTTP_MAX_RETRIES,
) -> dict[str, Any]:
    import requests

    last_error = None
    t0 = time.time()
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.get(
                url,
                timeout=timeout,
                headers={
                    "Accept": "application/octet-stream",
                    "User-Agent": "step11-stage1-4-g6-diversity-audit/1.0",
                },
            )
            if response.status_code == 200:
                content = response.content
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest_path.with_name(dest_path.name + ".tmp")
                tmp.write_bytes(content)
                tmp.replace(dest_path)
                return {
                    "status_code": 200,
                    "bytes": len(content),
                    "sha256": _sha256_bytes(content),
                    "attempts": attempt,
                    "elapsed_sec": round(time.time() - t0, 3),
                }
            last_error = f"HTTP {response.status_code}: {response.text[:200]}"
            if response.status_code not in (408, 429, 500, 502, 503, 504):
                raise RuntimeError(last_error)
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:250]}"
            if attempt >= max_retries:
                break
        time.sleep(min(30.0, 1.0 * (2 ** (attempt - 1)) + random.random() * 0.25))
    return {
        "status_code": None,
        "error": last_error,
        "attempts": max_retries,
        "elapsed_sec": round(time.time() - t0, 3),
        "bytes": 0,
        "sha256": None,
    }


def download_representatives(
    selection: Mapping[str, Any],
    *,
    mmcif_dir: str | Path = MMCIF_DIR,
    max_workers: int = MAX_HTTP_WORKERS,
    max_downloads: int = MAX_REPRESENTATIVE_DOWNLOADS,
    max_bytes_total: int = MAX_DOWNLOAD_BYTES_TOTAL,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    mmcif_dir = Path(mmcif_dir)
    mmcif_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = mmcif_dir / "download_manifest.json"
    selected_entries = list(selection.get("selected_entries") or [])
    if len(selected_entries) > max_downloads:
        raise RuntimeError(
            f"selection {len(selected_entries)} exceeds max_downloads {max_downloads}"
        )
    existing_manifest = (
        _read_json(manifest_path) if manifest_path.is_file() else {}
    )
    existing_by_pdb = {
        str(item["pdb_id"]): item
        for item in existing_manifest.get("entries") or []
    }
    tasks = []
    for entry in selected_entries:
        pdb_id = str(entry["pdb_id"])
        dest = mmcif_dir / f"{pdb_id}.cif.gz"
        recorded = existing_by_pdb.get(pdb_id)
        if (
            recorded
            and recorded.get("status") == "ok"
            and dest.is_file()
            and _sha256_file(dest) == recorded.get("sha256")
        ):
            continue
        tasks.append((pdb_id, entry, dest))
    workers = max(1, min(int(max_workers), MAX_HTTP_WORKERS))

    def _one(item):
        pdb_id, entry, dest = item
        url = MMCIF_URL_TEMPLATE.format(pdb_id=pdb_id)
        result = _http_download_file(url, dest)
        parse_status = None
        parse_error = None
        if result.get("status_code") == 200 and dest.is_file():
            try:
                import gemmi

                structure = gemmi.read_structure(str(dest))
                parse_status = "parsed" if len(structure) else "empty_structure"
            except Exception as exc:
                parse_status = "parse_error"
                parse_error = f"{type(exc).__name__}:{str(exc)[:150]}"
        return {
            "pdb_id": pdb_id,
            "cluster_id": entry.get("cluster_id"),
            "selection_role": entry.get("selection_role"),
            "url": url,
            "path": str(dest),
            "status": "ok" if result.get("status_code") == 200 else "failed",
            "http_status": result.get("status_code"),
            "error": result.get("error"),
            "bytes": result.get("bytes", 0),
            "sha256": result.get("sha256"),
            "attempts": result.get("attempts"),
            "elapsed_sec": result.get("elapsed_sec"),
            "parse_status": parse_status,
            "parse_error": parse_error,
        }

    fetched = []
    if tasks:
        if workers == 1 or len(tasks) == 1:
            fetched = [_one(item) for item in tasks]
        else:
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=workers
            ) as executor:
                fetched = list(executor.map(_one, tasks))
        # Verify total byte cap.
        total_after = sum(
            int(item.get("bytes") or 0)
            for item in list(existing_by_pdb.values()) + fetched
            if item.get("status") == "ok"
        )
        if total_after > max_bytes_total:
            raise RuntimeError(
                f"download bytes {total_after} exceed limit {max_bytes_total}"
            )
    entries_by_pdb = dict(existing_by_pdb)
    for item in fetched:
        entries_by_pdb[str(item["pdb_id"])] = item
    for entry in selected_entries:
        pdb_id = str(entry["pdb_id"])
        if pdb_id not in entries_by_pdb:
            dest = mmcif_dir / f"{pdb_id}.cif.gz"
            entries_by_pdb[pdb_id] = {
                "pdb_id": pdb_id,
                "cluster_id": entry.get("cluster_id"),
                "selection_role": entry.get("selection_role"),
                "url": MMCIF_URL_TEMPLATE.format(pdb_id=pdb_id),
                "path": str(dest),
                "status": "missing_manifest",
                "http_status": None,
                "error": "not_fetched",
                "bytes": 0,
                "sha256": None,
                "attempts": 0,
                "elapsed_sec": 0.0,
                "parse_status": None,
                "parse_error": None,
            }
    ordered_entries = [
        entries_by_pdb[str(entry["pdb_id"])] for entry in selected_entries
    ]
    total_bytes = sum(
        int(item.get("bytes") or 0)
        for item in ordered_entries
        if item.get("status") == "ok"
    )
    manifest = {
        "schema_id": "betelgeuze.step11_stage1_4_mmcif_download_manifest/1.0.0",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "url_template": MMCIF_URL_TEMPLATE,
        "license": "RCSB PDB data CC0 1.0",
        "max_workers": workers,
        "max_downloads": int(max_downloads),
        "max_bytes_total": int(max_bytes_total),
        "selected_count": len(selected_entries),
        "attempted_new_count": len(tasks),
        "reused_existing_count": len(selected_entries) - len(tasks),
        "ok_count": sum(1 for item in ordered_entries if item.get("status") == "ok"),
        "failed_count": sum(
            1 for item in ordered_entries if item.get("status") != "ok"
        ),
        "total_bytes": total_bytes,
        "total_bytes_gib": round(total_bytes / (1024**3), 6),
        "within_download_budget": bool(
            len(selected_entries) <= max_downloads
            and total_bytes <= max_bytes_total
        ),
        "entries": ordered_entries,
        "selection_sha256": selection.get("persistent_cache_sha256"),
    }
    manifest["persistent_cache_path"] = str(manifest_path)
    manifest["persistent_cache_sha256"] = _write_json_atomic(
        manifest_path, manifest
    )
    if action_log is not None:
        action_log.append(
            _action(
                "download_representatives",
                detail={
                    "selected": len(selected_entries),
                    "new": len(tasks),
                    "ok": manifest["ok_count"],
                    "bytes": total_bytes,
                },
            )
        )
    return manifest


# ---------------------------------------------------------------------------
# Structural filter + PoseBusters 0.3.1 on downloaded representatives
# ---------------------------------------------------------------------------


def _structural_check_cif(
    pdb_id: str,
    ccd: str,
    cif_path: Path,
) -> dict[str, Any]:
    import gemmi

    try:
        structure = gemmi.read_structure(str(cif_path))
        block = gemmi.cif.read(str(cif_path)).sole_block()
    except Exception as exc:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "reject",
            "reason": f"parse_error:{type(exc).__name__}",
        }
    if len(structure) == 0:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "reject",
            "reason": "no_model",
        }
    model = structure[0]
    found = [
        (chain, residue)
        for chain in model
        for residue in chain
        if str(residue.name).strip().upper() == ccd.upper()
    ]
    if len(found) != 1:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "reject",
            "reason": "ligand_instance_not_one",
            "found": len(found),
        }
    chain, residue = found[0]
    occupancies = [float(atom.occ) for atom in residue if atom.occ is not None]
    if not occupancies or any(
        abs(value - 1.0) > 1e-4 for value in occupancies
    ):
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "reject",
            "reason": "occupancy_not_one",
        }
    if any(atom.altloc not in ("", " ", ".", "\x00") for atom in residue):
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "reject",
            "reason": "altloc_present",
        }
    heavy = [
        atom
        for atom in residue
        if atom.element is not None and not atom.element.is_hydrogen
    ]
    if len(heavy) < 10 or len(heavy) > 60:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "reject",
            "reason": "heavy_atom_count_struct",
            "n": len(heavy),
        }
    for atom in residue:
        x, y, z = float(atom.pos.x), float(atom.pos.y), float(atom.pos.z)
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            return {
                "pdb_id": pdb_id,
                "ccd": ccd,
                "status": "reject",
                "reason": "nonfinite_coords",
            }
    covalent = False
    conn_rows = 0
    try:
        table = block.find(
            "_struct_conn.",
            [
                "conn_type_id",
                "ptnr1_label_comp_id",
                "ptnr1_label_seq_id",
                "ptnr2_label_comp_id",
                "ptnr2_label_seq_id",
            ],
        )
        for row in table:
            conn_rows += 1
            conn_type = str(row[0]).strip().lower()
            if "covale" in conn_type and (
                str(row[1]).strip().upper() == ccd.upper()
                or str(row[3]).strip().upper() == ccd.upper()
            ):
                covalent = True
                break
    except Exception:
        pass
    if covalent:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "reject",
            "reason": "covalent_struct_conn",
        }
    return {
        "pdb_id": pdb_id,
        "ccd": ccd,
        "status": "pass",
        "chain": str(chain.name),
        "seqid": str(residue.seqid),
        "heavy_atoms": len(heavy),
        "occ_min": min(occupancies),
        "struct_conn_rows": conn_rows,
    }


def _downloaded_single_pb_worker(task: tuple[Any, ...]) -> dict[str, Any]:
    (
        j,
        pdb_id,
        ccd,
        chosen_ligand,
        resolution,
        r_free,
        initial_release_date,
        cluster_id,
        selection_role,
        cif_path_str,
        mmcif_dir_str,
        tmp_dir_str,
    ) = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    base = _load_base()
    cif_path = Path(cif_path_str)
    structural = _structural_check_cif(pdb_id, ccd, cif_path)
    posebusters = None
    if structural.get("status") == "pass":
        entry = {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "ligand": dict(chosen_ligand)
            if isinstance(chosen_ligand, Mapping)
            else {},
            "resolution": resolution,
            "r_free": r_free,
            "initial_release_date": initial_release_date,
        }
        posebusters = base.posebusters_check_one_candidate(
            entry,
            mmcif_dir_str,
            representative_chain=structural["chain"],
            representative_seqid=structural["seqid"],
            tmp_dir=tmp_dir_str,
            run_posebusters=True,
        )
    return {
        "j": int(j),
        "pdb_id": pdb_id,
        "ccd": ccd,
        "cluster_id": cluster_id,
        "selection_role": selection_role,
        "resolution": resolution,
        "r_free": r_free,
        "initial_release_date": initial_release_date,
        "chosen_ligand": chosen_ligand,
        "cif_path": cif_path_str,
        "structural": structural,
        "posebusters": posebusters,
    }


def run_structural_pb_on_representatives(
    selection: Mapping[str, Any],
    download_manifest: Mapping[str, Any],
    *,
    analysis_dir: str | Path = ANALYSIS_DIR,
    mmcif_dir: str | Path = MMCIF_DIR,
    work_dir: str | Path = WORK_DIR,
    max_workers: int = MAX_MMSEQS_THREADS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    selection_entries = list(selection.get("selected_entries") or [])
    download_by_pdb = {
        str(item["pdb_id"]): item
        for item in download_manifest.get("entries") or []
    }
    prefilter_by_pdb = {
        str(entry["pdb_id"]): entry
        for entry in (
            _read_json(CACHE_ROOT / "prefilter_passing2.json").get("entries")
            or []
        )
    }
    tasks = []
    for j, item in enumerate(
        sorted(selection_entries, key=lambda entry: str(entry["pdb_id"]))
    ):
        pdb_id = str(item["pdb_id"])
        prefilter_entry = prefilter_by_pdb.get(pdb_id)
        if prefilter_entry is None:
            raise RuntimeError(f"missing prefilter metadata for {pdb_id}")
        chosen_ligand = prefilter_entry.get("chosen_ligand") or {}
        ccd = str(chosen_ligand.get("ccd") or "")
        if not ccd:
            raise RuntimeError(f"missing chosen_ligand ccd for {pdb_id}")
        download_row = download_by_pdb.get(pdb_id)
        if not download_row or download_row.get("status") != "ok":
            raise RuntimeError(f"missing downloaded CIF for {pdb_id}")
        tasks.append(
            (
                j,
                pdb_id,
                ccd,
                dict(chosen_ligand),
                prefilter_entry.get("resolution"),
                prefilter_entry.get("r_free"),
                prefilter_entry.get("initial_release_date"),
                item.get("cluster_id"),
                item.get("selection_role"),
                str(download_row["path"]),
                str(mmcif_dir),
                str(Path(work_dir) / "pb_tmp"),
            )
        )
    workers = max(1, min(int(max_workers), MAX_MMSEQS_THREADS))
    if workers == 1 or len(tasks) <= 1:
        entries = [_downloaded_single_pb_worker(task) for task in tasks]
    else:
        previous = {
            key: os.environ.get(key)
            for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
        }
        os.environ["OMP_NUM_THREADS"] = "1"
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        os.environ["MKL_NUM_THREADS"] = "1"
        try:
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=workers
            ) as executor:
                entries = list(
                    executor.map(_downloaded_single_pb_worker, tasks)
                )
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    entries.sort(key=lambda row: str(row["pdb_id"]))
    structural_status: collections.Counter[str] = collections.Counter()
    structural_reasons: collections.Counter[str] = collections.Counter()
    pb_status: collections.Counter[str] = collections.Counter()
    pb_reasons: collections.Counter[str] = collections.Counter()
    check_failures: collections.Counter[str] = collections.Counter()
    per_config_failures: dict[str, collections.Counter[str]] = {
        "dock": collections.Counter(),
        "redock": collections.Counter(),
    }
    for row in entries:
        structural_status[str(row["structural"].get("status"))] += 1
        if row["structural"].get("status") != "pass":
            structural_reasons[str(row["structural"].get("reason"))] += 1
        pb = row.get("posebusters")
        if isinstance(pb, Mapping):
            pb_status[str(pb.get("status"))] += 1
            if pb.get("reason"):
                pb_reasons[str(pb["reason"])] += 1
            for config in ("dock", "redock"):
                payload = (pb.get("pb") or {}).get(config) or {}
                for failed in payload.get("failed") or []:
                    per_config_failures[config][str(failed)] += 1
                    check_failures[str(failed)] += 1
    structural_pass = [
        row for row in entries if row["structural"].get("status") == "pass"
    ]
    pb_pass = [
        row
        for row in entries
        if isinstance(row.get("posebusters"), Mapping)
        and row["posebusters"].get("status") == "pass"
    ]
    base = _load_base()
    summary = {
        "schema_id": "betelgeuze.step11_stage1_4_representative_structural_pb/1.0.0",
        "n_downloaded_representatives_checked": len(entries),
        "structural_pass_count": len(structural_pass),
        "structural_reject_count": len(entries) - len(structural_pass),
        "structural_status_counts": dict(sorted(structural_status.items())),
        "structural_reject_reason_counts": dict(sorted(structural_reasons.items())),
        "posebusters_version": base._package_version(
            ["posebusters"], "posebusters"
        ),
        "posebusters_configs": ["dock", "redock"],
        "posebusters_crystal_protein_ligand_only": True,
        "posebusters_full_report": False,
        "docking_or_inference_used": False,
        "posebusters_checked_count": sum(
            1 for row in entries if row.get("posebusters") is not None
        ),
        "posebusters_status_counts": dict(sorted(pb_status.items())),
        "posebusters_reject_reason_counts": dict(sorted(pb_reasons.items())),
        "posebusters_pass_count": len(pb_pass),
        "posebusters_pass_pdb_ids": sorted(str(row["pdb_id"]) for row in pb_pass),
        "posebusters_reject_pdb_ids": sorted(
            str(row["pdb_id"])
            for row in entries
            if row.get("posebusters") is not None
            and row["posebusters"].get("status") != "pass"
        ),
        "structural_reject_pdb_ids": sorted(
            str(row["pdb_id"])
            for row in entries
            if row["structural"].get("status") != "pass"
        ),
        "per_check_failure_breakdown": {
            "per_config_failed_check_counts": {
                config: {
                    key: int(counter[key])
                    for key in sorted(counter)
                }
                for config, counter in per_config_failures.items()
            },
            "combined_failed_check_counts": {
                key: int(check_failures[key]) for key in sorted(check_failures)
            },
        },
        "entries": entries,
    }
    out_path = Path(analysis_dir) / "downloaded_reps_structural_pb.json"
    summary["persistent_cache_path"] = str(out_path)
    summary["persistent_cache_sha256"] = _write_json_atomic(
        out_path, summary
    )
    if action_log is not None:
        action_log.append(
            _action(
                "run_structural_pb_on_representatives",
                detail={
                    "n": len(entries),
                    "pb_pass": len(pb_pass),
                },
            )
        )
    return summary


def load_protected_baselines() -> dict[str, Any]:
    """Read-only Stage-1.1 clean ID sets + Stage-1.3 canonical cluster counts."""
    s11 = _read_json(STAGE11_1_REPRO_JSON_PATH)
    s13 = _read_json(STAGE11_3_JSON_PATH)
    query_candidates = _read_json(CACHE_ROOT / "query_candidates.json")["entries"]
    existing_ids = {str(entry["pdb_id"]) for entry in query_candidates}
    by_mode = s11.get("clean_candidate_pdb_ids_by_mode", {})
    span_rows = {
        row.get("base_reason_set"): row
        for row in s11.get("unified_span_sequence_sensitivity", {}).get(
            "rows", []
        )
    }
    raw_sets = {
        "default_47": list(
            by_mode.get("default_fident_strict_stage1_artifact") or []
        ),
        "seq_id_mode_89": list(by_mode.get("seq_id_mode_short") or []),
        "global_pairwise_82": list(
            by_mode.get("global_pairwise_verified") or []
        ),
        "span_sensitivity_A_120": list(
            (span_rows.get("short_mode_site_base") or {}).get(
                "unified_span_post_lit_clean_pdb_ids"
            )
            or []
        ),
        "span_sensitivity_B_118": list(
            (span_rows.get("default_strict_mm_site_base") or {}).get(
                "unified_span_post_lit_clean_pdb_ids"
            )
            or []
        ),
    }
    stage13_rows = {
        str(row["baseline_key"]): row
        for row in s13.get("cluster_net_increment", {}).get(
            "baseline_rows", []
        )
    }
    baselines = {}
    prior = _read_json(CACHE_ROOT / "prior_cohorts.json")
    all_prior_ids = {
        str(pid).lower() for pid in (prior.get("unique_pdb_ids") or [])
    }
    for cohort in prior.get("cohorts", {}).values():
        all_prior_ids.update(
            str(pid).lower() for pid in (cohort.get("pdb_ids_lower") or [])
        )
    for key in _BASELINE_KEYS:
        ids = sorted({str(pid) for pid in raw_sets[key] if str(pid)})
        expected_count = _EXPECTED_BASELINE_CLEAN_COUNTS[key]
        if len(ids) != expected_count:
            raise RuntimeError(
                f"baseline {key} clean count {len(ids)} != {expected_count}"
            )
        if not set(ids) <= existing_ids:
            raise RuntimeError(f"baseline {key} IDs not subset existing 772")
        if any(pid.lower() in all_prior_ids for pid in ids):
            raise RuntimeError(f"baseline {key} overlaps prior/G4 PDB IDs")
        s13_row = stage13_rows.get(key, {})
        s13_baseline_clean = s13_row.get("baseline_clean_count")
        s13_clusters = s13_row.get("baseline_cluster_count")
        expected_clusters = _EXPECTED_BASELINE_CLUSTER_COUNTS[key]
        if s13_baseline_clean != expected_count:
            raise RuntimeError(
                f"Stage-1.3 baseline clean mismatch {key}: {s13_baseline_clean}"
            )
        if s13_clusters != expected_clusters:
            raise RuntimeError(
                f"Stage-1.3 baseline clusters mismatch {key}: {s13_clusters} "
                f"!= {expected_clusters}"
            )
        baselines[key] = {
            "baseline_key": key,
            "label": _BASELINE_LABELS[key],
            "clean_count": len(ids),
            "pdb_ids": ids,
            "pdb_ids_sha256": _sha256_text("\n".join(ids)),
            "canonical_independent_cluster_count": expected_clusters,
            "stage1_1_evidence_matches": True,
            "stage1_3_evidence_matches": True,
        }
    return {
        "schema_id": "betelgeuze.step11_stage1_4_protected_baselines/1.0.0",
        "read_only_baseline_source": True,
        "stage1_1_repro_evidence_path": str(STAGE11_1_REPRO_JSON_PATH),
        "stage1_1_repro_evidence_sha256": _sha256_file(STAGE11_1_REPRO_JSON_PATH),
        "stage1_3_evidence_path": str(STAGE11_3_JSON_PATH),
        "stage1_3_evidence_sha256": _sha256_file(STAGE11_3_JSON_PATH),
        "existing772_pdb_count": len(existing_ids),
        "baselines": baselines,
        "baseline_order": list(_BASELINE_KEYS),
        "expected_clean_counts": dict(_EXPECTED_BASELINE_CLEAN_COUNTS),
        "expected_canonical_cluster_counts": dict(
            _EXPECTED_BASELINE_CLUSTER_COUNTS
        ),
        "counts_match_expected": True,
    }


def build_protected_reference_sequences(
    *,
    analysis_dir: str | Path = ANALYSIS_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build full-chain/site/ligand reference sets for existing772 + priority313."""
    analysis_dir = Path(analysis_dir)
    s13 = _load_s13()
    base = _load_base()
    query_candidates = _read_json(CACHE_ROOT / "query_candidates.json")["entries"]
    existing772 = {}
    for entry in query_candidates:
        pdb_id = str(entry["pdb_id"])
        existing772[pdb_id] = {
            "full_sequences": sorted(
                {str(seq).upper() for seq in entry.get("full_chain_sequences") or []}
            ),
            "site_sequences": sorted(
                {str(seq).upper() for seq in entry.get("binding_site_sequences") or []}
            ),
            "canonical_smiles": entry.get("canonical_smiles"),
            "inchikey": entry.get("inchikey"),
        }
    s13_scope = _read_json(
        STAGE11_3_DIR / "priority_313_scope.json"
    )
    priority_ids = sorted(
        str(pid) for pid in s13_scope.get("priority_313_pdb_ids") or []
    )
    per_pocket = _read_json(STAGE11_3_DIR / "per_pocket_audit_313.json")
    canonical_by_pdb = {
        str(row["pdb_id"]): row
        for row in per_pocket.get("entries") or []
        if row.get("status") == "ok"
    }
    s13_new_queries = _read_json(STAGE11_3_DIR / "new_query_candidates.json")
    cached_priority_queries = {
        str(record["pdb_id"]): record
        for record in s13_new_queries.get("entries") or []
    }
    selected_meta = _read_json(
        analysis_dir / "selected_2800_polymer_metadata.json"
    )
    selected_by_pdb = {
        str(record["pdb_id"]): record
        for record in selected_meta.get("entries") or []
    }
    prefilter_by_pdb = {
        str(entry["pdb_id"]): entry
        for entry in (
            _read_json(CACHE_ROOT / "prefilter_passing2.json").get("entries")
            or []
        )
    }
    priority = {}
    extracted_missing_site_count = 0
    for pdb_id in priority_ids:
        selected_record = selected_by_pdb.get(pdb_id) or {}
        full_sequences = sorted(
            {str(seq).upper() for seq in selected_record.get("polymer_sequences") or []}
        )
        cached = cached_priority_queries.get(pdb_id)
        if cached is not None:
            site_sequences = sorted(
                {str(seq).upper() for seq in cached.get("binding_site_sequences") or []}
            )
            canonical_smiles = cached.get("canonical_smiles")
            inchikey = cached.get("inchikey")
        else:
            # Extract canonical binding-site sequence from cached mmCIF using
            # Stage-1.3 canonical copy; only for PB-fail priority IDs missing
            # from the Stage-1.3 query cache.
            per_pocket_row = canonical_by_pdb.get(pdb_id)
            prefilter_entry = prefilter_by_pdb.get(pdb_id)
            if per_pocket_row is None or prefilter_entry is None:
                site_sequences = []
                canonical_smiles = None
                inchikey = None
            else:
                chosen_ligand = prefilter_entry.get("chosen_ligand") or {}
                ccd = str(chosen_ligand.get("ccd") or "")
                record = s13._extract_new_query_worker(
                    (
                        len(priority),
                        pdb_id,
                        ccd,
                        "priority313_reference",
                        str(per_pocket_row["canonical_chain"]),
                        str(per_pocket_row["canonical_seqid"]),
                        dict(chosen_ligand),
                        str(CANDIDATES_DIR),
                    )
                )
                site_sequences = sorted(
                    {str(seq).upper() for seq in record.get("binding_site_sequences") or []}
                )
                canonical_smiles = record.get("canonical_smiles")
                inchikey = record.get("inchikey")
                extracted_missing_site_count += 1
        priority[pdb_id] = {
            "full_sequences": full_sequences,
            "site_sequences": site_sequences,
            "canonical_smiles": canonical_smiles,
            "inchikey": inchikey,
        }
    # Combined ligand sets and PDB IDs.
    prior = _read_json(CACHE_ROOT / "prior_cohorts.json")
    ref_ligands = _read_json(CACHE_ROOT / "ref_ligands.json")
    all_prior_ids = {
        str(pid).lower() for pid in (prior.get("unique_pdb_ids") or [])
    }
    for cohort in prior.get("cohorts", {}).values():
        all_prior_ids.update(
            str(pid).lower() for pid in (cohort.get("pdb_ids_lower") or [])
        )
    priority_ligand_smiles = set()
    priority_ligand_iks = set()
    for pdb_id, record in priority.items():
        if record.get("canonical_smiles"):
            priority_ligand_smiles.add(str(record["canonical_smiles"]))
        if record.get("inchikey"):
            priority_ligand_iks.add(str(record["inchikey"]))
    # Prefill priority ligand set from all 313 prefilter chosen ligands for
    # completeness (including any missing extraction).
    for pdb_id in priority_ids:
        prefilter_entry = prefilter_by_pdb.get(pdb_id)
        if not prefilter_entry:
            continue
        chosen = prefilter_entry.get("chosen_ligand") or {}
        smiles = chosen.get("smiles")
        if smiles:
            canonical, ik = base._canonical_smiles_and_inchikey(str(smiles))
            if canonical:
                priority_ligand_smiles.add(canonical)
            if ik:
                priority_ligand_iks.add(ik)
            if chosen.get("inchikey"):
                priority_ligand_iks.add(str(chosen["inchikey"]))
    existing_ligand_smiles = {
        str(record["canonical_smiles"])
        for record in existing772.values()
        if record.get("canonical_smiles")
    }
    existing_ligand_iks = {
        str(record["inchikey"])
        for record in existing772.values()
        if record.get("inchikey")
    }
    # Write combined full-chain and site target FASTAs.
    full_target_lines = []
    full_target_sources: dict[str, str] = {}
    full_fasta = _read_fasta_simple(CACHE_ROOT / "ref_full.fasta")
    for ref_id, sequence in full_fasta.items():
        full_target_lines.append((str(ref_id), sequence))
        full_target_sources[str(ref_id)] = "prior_g4"
    for pdb_id in sorted(existing772):
        for k, sequence in enumerate(existing772[pdb_id]["full_sequences"]):
            header = f"ex:{pdb_id}:{k}"
            full_target_lines.append((header, sequence))
            full_target_sources[header] = "existing772"
    for pdb_id in sorted(priority):
        for k, sequence in enumerate(priority[pdb_id]["full_sequences"]):
            header = f"pr:{pdb_id}:{k}"
            full_target_lines.append((header, sequence))
            full_target_sources[header] = "priority313"
    full_target_fasta = analysis_dir / "protected_full_targets.fasta"
    full_target_sha = _write_fasta(
        full_target_fasta, full_target_lines
    )
    site_target_lines = []
    site_target_sources: dict[str, str] = {}
    ref_site_fasta = _read_fasta_simple(CACHE_ROOT / "ref_site.fasta")
    ref_site_map = {
        entry["id"]: entry
        for entry in _read_json(CACHE_ROOT / "ref_site_map.json")
    }
    for site_id, sequence in ref_site_fasta.items():
        site_target_lines.append((str(site_id), sequence))
        site_target_sources[str(site_id)] = (
            "prior_g4_crystal_site_le5A"
            if ref_site_map.get(site_id, {}).get("ref_type")
            == "crystal_site_le5A"
            else "prior_g4_full_chain_fallback"
        )
    for pdb_id in sorted(existing772):
        for k, sequence in enumerate(existing772[pdb_id]["site_sequences"]):
            header = f"exs:{pdb_id}:{k}"
            site_target_lines.append((header, sequence))
            site_target_sources[header] = "existing772_crystal_site_le5A"
    for pdb_id in sorted(priority):
        for k, sequence in enumerate(priority[pdb_id]["site_sequences"]):
            header = f"prs:{pdb_id}:{k}"
            site_target_lines.append((header, sequence))
            site_target_sources[header] = "priority313_crystal_site_le5A"
    site_target_fasta = analysis_dir / "protected_site_targets.fasta"
    site_target_sha = _write_fasta(
        site_target_fasta, site_target_lines
    )
    reference_ligand_smiles = sorted(
        set(ref_ligands.get("canonical_smiles") or [])
        | existing_ligand_smiles
        | priority_ligand_smiles
    )
    reference_ligand_iks = sorted(
        set(ref_ligands.get("inchikeys") or [])
        | existing_ligand_iks
        | priority_ligand_iks
    )
    all_ref_pdb_ids = sorted(
        all_prior_ids | {pdb_id.lower() for pdb_id in existing772} | {pdb_id.lower() for pdb_id in priority}
    )
    result = {
        "schema_id": "betelgeuze.step11_stage1_4_protected_references/1.0.0",
        "counts": {
            "prior_g4_full_sequences": len(full_fasta),
            "existing772_pdb_count": len(existing772),
            "existing772_full_sequence_occurrences": sum(
                len(item["full_sequences"]) for item in existing772.values()
            ),
            "existing772_site_sequence_occurrences": sum(
                len(item["site_sequences"]) for item in existing772.values()
            ),
            "priority313_pdb_count": len(priority),
            "priority313_full_sequence_occurrences": sum(
                len(item["full_sequences"]) for item in priority.values()
            ),
            "priority313_site_sequence_occurrences": sum(
                len(item["site_sequences"]) for item in priority.values()
            ),
            "priority313_missing_site_extracted_count": extracted_missing_site_count,
            "combined_full_target_sequences": len(full_target_lines),
            "combined_site_target_sequences": len(site_target_lines),
            "prior_g4_ligand_canonical_smiles": len(
                set(ref_ligands.get("canonical_smiles") or [])
            ),
            "prior_g4_ligand_inchikeys": len(
                set(ref_ligands.get("inchikeys") or [])
            ),
            "existing772_ligand_canonical_smiles": len(existing_ligand_smiles),
            "existing772_ligand_inchikeys": len(existing_ligand_iks),
            "priority313_ligand_canonical_smiles": len(priority_ligand_smiles),
            "priority313_ligand_inchikeys": len(priority_ligand_iks),
            "combined_ligand_canonical_smiles": len(reference_ligand_smiles),
            "combined_ligand_inchikeys": len(reference_ligand_iks),
            "combined_reference_pdb_ids": len(all_ref_pdb_ids),
        },
        "full_target_fasta_path": str(full_target_fasta),
        "full_target_fasta_sha256": full_target_sha,
        "full_target_sources": full_target_sources,
        "site_target_fasta_path": str(site_target_fasta),
        "site_target_fasta_sha256": site_target_sha,
        "site_target_sources": site_target_sources,
        "reference_ligand_smiles": reference_ligand_smiles,
        "reference_ligand_inchikeys": reference_ligand_iks,
        "reference_ligand_sets_by_source": {
            "prior_g4_smiles": sorted(
                set(ref_ligands.get("canonical_smiles") or [])
            ),
            "prior_g4_inchikeys": sorted(
                set(ref_ligands.get("inchikeys") or [])
            ),
            "existing772_smiles": sorted(existing_ligand_smiles),
            "existing772_inchikeys": sorted(existing_ligand_iks),
            "priority313_smiles": sorted(priority_ligand_smiles),
            "priority313_inchikeys": sorted(priority_ligand_iks),
        },
        "reference_pdb_ids_by_source": {
            "prior_g4_lower": sorted(all_prior_ids),
            "existing772_lower": sorted(pdb_id.lower() for pdb_id in existing772),
            "priority313_lower": sorted(pdb_id.lower() for pdb_id in priority),
        },
    }
    out_path = analysis_dir / "protected_reference_sequences.json"
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = _write_json_atomic(
        out_path, result
    )
    if action_log is not None:
        action_log.append(
            _action(
                "build_protected_reference_sequences",
                detail=result["counts"],
            )
        )
    return result


# ---------------------------------------------------------------------------
# Representative queries, MMseqs2 leakage, LIT scan, realized net clusters
# ---------------------------------------------------------------------------


def extract_downloaded_rep_queries(
    *,
    analysis_dir: str | Path = ANALYSIS_DIR,
    mmcif_dir: str | Path = MMCIF_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    analysis_dir = Path(analysis_dir)
    s13 = _load_s13()
    pb = _read_json(analysis_dir / "downloaded_reps_structural_pb.json")
    pb_pass_entries = [
        row
        for row in pb.get("entries") or []
        if isinstance(row.get("posebusters"), Mapping)
        and row["posebusters"].get("status") == "pass"
    ]
    pb_pass_entries.sort(key=lambda row: str(row["pdb_id"]))
    prefilter_by_pdb = {
        str(entry["pdb_id"]): entry
        for entry in (
            _read_json(CACHE_ROOT / "prefilter_passing2.json").get("entries")
            or []
        )
    }
    records = []
    for j, row in enumerate(pb_pass_entries):
        pdb_id = str(row["pdb_id"])
        prefilter_entry = prefilter_by_pdb.get(pdb_id) or {}
        chosen_ligand = (
            prefilter_entry.get("chosen_ligand")
            or row.get("chosen_ligand")
            or {}
        )
        structural = row["structural"]
        ccd = str(row.get("ccd") or chosen_ligand.get("ccd") or "")
        record = s13._extract_new_query_worker(
            (
                j,
                pdb_id,
                ccd,
                str(row.get("selection_role") or "representative"),
                str(structural["chain"]),
                str(structural["seqid"]),
                dict(chosen_ligand),
                str(mmcif_dir),
            )
        )
        record["cluster_id"] = row.get("cluster_id")
        record["selection_role"] = row.get("selection_role")
        record["resolution"] = row.get("resolution")
        record["r_free"] = row.get("r_free")
        record["initial_release_date"] = row.get("initial_release_date")
        record["stratum"] = "post2025_prefilter_novel_representative"
        records.append(record)
    records.sort(key=lambda row: int(row["j"]))
    for index, record in enumerate(records):
        if int(record["j"]) != index:
            raise RuntimeError("representative query j mismatch")
    full_fasta = analysis_dir / "downloaded_rep_query_full.fasta"
    site_fasta = analysis_dir / "downloaded_rep_query_site.fasta"
    full_records = []
    site_records = []
    for record in records:
        j = int(record["j"])
        pdb_id = record["pdb_id"]
        for k, sequence in enumerate(record.get("full_chain_sequences") or []):
            full_records.append((f"q{j}|{pdb_id}|full|{k}", sequence))
        for k, sequence in enumerate(record.get("binding_site_sequences") or []):
            site_records.append((f"q{j}|{pdb_id}|site|{k}", sequence))
    full_sha = _write_fasta(full_fasta, full_records)
    site_sha = _write_fasta(site_fasta, site_records)
    result = {
        "schema_id": "betelgeuze.step11_stage1_4_rep_queries/1.0.0",
        "n_pb_pass_representatives": len(records),
        "n_distinct_novel_clusters_among_pb_pass": len(
            {record.get("cluster_id") for record in records}
        ),
        "cluster_ids_among_pb_pass": sorted(
            {record.get("cluster_id") for record in records}
        ),
        "entries": records,
        "query_full_fasta": str(full_fasta),
        "query_full_fasta_sha256": full_sha,
        "query_site_fasta": str(site_fasta),
        "query_site_fasta_sha256": site_sha,
    }
    out_path = analysis_dir / "downloaded_rep_queries.json"
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = _write_json_atomic(out_path, result)
    if action_log is not None:
        action_log.append(
            _action(
                "extract_downloaded_rep_queries",
                detail={"n_pb_pass": len(records)},
            )
        )
    return result


def run_rep_leakage_searches(
    *,
    analysis_dir: str | Path = ANALYSIS_DIR,
    work_dir: str | Path = WORK_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    analysis_dir = Path(analysis_dir)
    work_dir = Path(work_dir)
    queries = _read_json(analysis_dir / "downloaded_rep_queries.json")
    refs = _read_json(analysis_dir / "protected_reference_sequences.json")
    query_full = Path(queries["query_full_fasta"])
    query_site = Path(queries["query_site_fasta"])
    full_target = Path(refs["full_target_fasta_path"])
    site_target = Path(refs["site_target_fasta_path"])
    input_files = [query_full, query_site, full_target, site_target]
    hashes_before = {str(path): _sha256_file(path) for path in input_files}
    searches = {
        "full_local": (
            query_full,
            full_target,
            analysis_dir / "rep_mm_full_local.tsv",
            work_dir / "rep_mm_full_local_tmp",
            (),
        ),
        "full_short": (
            query_full,
            full_target,
            analysis_dir / "rep_mm_full_short.tsv",
            work_dir / "rep_mm_full_short_tmp",
            ("--seq-id-mode", "1"),
        ),
        "site_local": (
            query_site,
            site_target,
            analysis_dir / "rep_mm_site_local.tsv",
            work_dir / "rep_mm_site_local_tmp",
            (),
        ),
        "site_short": (
            query_site,
            site_target,
            analysis_dir / "rep_mm_site_short.tsv",
            work_dir / "rep_mm_site_short_tmp",
            ("--seq-id-mode", "1"),
        ),
    }
    results = {}
    for name, (qpath, tpath, output, tmp, flags) in searches.items():
        results[name] = _run_easysearch(
            qpath, tpath, output, tmp, extra_flags=flags,
            threads=MAX_MMSEQS_THREADS,
        )
    hashes_after = {str(path): _sha256_file(path) for path in input_files}
    if hashes_before != hashes_after:
        raise RuntimeError("representative leakage search inputs changed")
    metadata = {
        "schema_id": "betelgeuze.step11_stage1_4_rep_leakage_searches/1.0.0",
        "searches": results,
        "reference_files_unchanged": True,
        "input_files_sha256": hashes_before,
        "mmseqs_binary": str(_load_base().MMSEQS_BINARY),
        "mmseqs_binary_sha256": _sha256_file(_load_base().MMSEQS_BINARY),
        "mmseqs_release": "15-6f452",
    }
    out_path = analysis_dir / "rep_leakage_search_metadata.json"
    metadata["persistent_cache_path"] = str(out_path)
    metadata["persistent_cache_sha256"] = _write_json_atomic(
        out_path, metadata
    )
    if action_log is not None:
        action_log.append(
            _action(
                "run_rep_leakage_searches",
                detail={
                    name: payload["rows"]
                    for name, payload in results.items()
                },
            )
        )
    return metadata


def run_rep_lit_scan(
    *,
    analysis_dir: str | Path = ANALYSIS_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    base = _load_base()
    analysis_dir = Path(analysis_dir)
    queries = _read_json(analysis_dir / "downloaded_rep_queries.json")
    entries = queries["entries"]
    output_path = analysis_dir / "rep_lit_scan_results.json"
    result = base.run_lit_pcba_ligand_scan_for_queries(
        entries,
        manifest_path=LIT_MANIFEST_PATH,
        output_path=output_path,
        max_workers=MAX_MMSEQS_THREADS,
        action_log=action_log,
    )
    declared_total = sum(
        int(item.get("declared_rows") or 0)
        for item in result.get("input_files", [])
    )
    scanned = int(result["summary"].get("n_lit_rows_scanned", 0))
    if scanned != declared_total:
        raise RuntimeError(
            f"rep LIT scan rows {scanned} != declared {declared_total}"
        )
    result["declared_total_rows"] = declared_total
    result["row_count_matches_declared_total"] = bool(scanned == declared_total)
    result["output_path"] = str(output_path)
    _write_json_atomic(output_path, result)
    result["output_sha256"] = _sha256_file(output_path)
    return result


def analyze_rep_leakage_and_realized_clusters(
    *,
    analysis_dir: str | Path = ANALYSIS_DIR,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    base = _load_base()
    analysis_dir = Path(analysis_dir)
    queries = _read_json(analysis_dir / "downloaded_rep_queries.json")
    entries = list(queries["entries"])
    n = len(entries)
    baseline_bundle = load_protected_baselines()
    refs = _read_json(analysis_dir / "protected_reference_sequences.json")
    search_meta = _read_json(analysis_dir / "rep_leakage_search_metadata.json")
    lit = _read_json(analysis_dir / "rep_lit_scan_results.json")
    lit_bad = {int(j) for j in lit.get("lit_bad_indices") or []}
    if int(lit.get("summary", {}).get("n_queries", -1)) != n:
        raise RuntimeError("rep LIT query count mismatch")
    full_source = refs["full_target_sources"]
    site_source = refs["site_target_sources"]
    full_target_fasta = Path(refs["full_target_fasta_path"])
    rows_local = base._core.parse_mmseqs_file(
        Path(search_meta["searches"]["full_local"]["output_path"]),
        columns=_SPAN_COLUMNS,
    )
    rows_short = base._core.parse_mmseqs_file(
        Path(search_meta["searches"]["full_short"]["output_path"]),
        columns=_SPAN_COLUMNS,
    )
    rows_site_local = base._core.parse_mmseqs_file(
        Path(search_meta["searches"]["site_local"]["output_path"]),
        columns=_SPAN_COLUMNS,
    )
    rows_site_short = base._core.parse_mmseqs_file(
        Path(search_meta["searches"]["site_short"]["output_path"]),
        columns=_SPAN_COLUMNS,
    )

    def _full_rejections(rows, predicate):
        rejected = set()
        rejected_by_source: dict[str, set[int]] = collections.defaultdict(set)
        qualifying_rows = 0
        source_rows = collections.Counter()
        for hit in rows:
            target = str(hit["target"])
            source = full_source.get(target)
            if source is None:
                continue
            if source in ("existing772", "priority313"):
                scope_key = source
            else:
                scope_key = "prior_g4"
            j = base._candidate_index_from_mmseqs_id(str(hit["query"]))
            if predicate == "local":
                ok = base._core.is_local_hit(
                    hit, min_fident=base.FULL_CHAIN_MIN_FIDENT
                )
            elif predicate == "span":
                ok = base._core.is_full_chain_hit(
                    hit,
                    min_fident=base.FULL_CHAIN_MIN_FIDENT,
                    min_cov=base.FULL_CHAIN_MIN_COVERAGE,
                )
            else:
                ok = base._core.is_legacy_alnlen_full_chain_hit(
                    hit,
                    min_fident=base.FULL_CHAIN_MIN_FIDENT,
                    min_cov=base.FULL_CHAIN_MIN_COVERAGE,
                )
            if not ok:
                continue
            qualifying_rows += 1
            source_rows[scope_key] += 1
            rejected.add(j)
            rejected_by_source[scope_key].add(j)
        return {
            "rejected_indices": rejected,
            "rejected_by_source": {
                key: sorted(values)
                for key, values in rejected_by_source.items()
            },
            "qualifying_rows": qualifying_rows,
            "qualifying_rows_by_source": dict(sorted(source_rows.items())),
        }

    local_full = _full_rejections(rows_local, "local")
    short_full = _full_rejections(rows_short, "local")
    span_full = _full_rejections(rows_local, "span")
    legacy_full = _full_rejections(rows_local, "legacy")

    def _site_rejections(rows, require_coverage):
        rejected = set()
        rejected_by_source: dict[str, set[int]] = collections.defaultdict(set)
        qualifying_rows = 0
        source_rows = collections.Counter()
        for hit in rows:
            target = str(hit["target"])
            source = site_source.get(target)
            if source is None:
                continue
            if source.startswith("existing772"):
                scope_key = "existing772_candidate_site"
            elif source.startswith("priority313"):
                scope_key = "priority313_candidate_site"
            elif source == "prior_g4_crystal_site_le5A":
                scope_key = "prior_g4_crystal_site_le5A"
            else:
                scope_key = "prior_g4_full_chain_fallback"
            fident = hit.get("fident")
            if not isinstance(fident, (int, float)) or fident < base.BINDING_SITE_MIN_IDENTITY:
                continue
            if require_coverage:
                alnlen = float(hit.get("alnlen"))
                qlen = float(hit.get("qlen"))
                tlen = float(hit.get("tlen"))
                if "full_chain_fallback" in source:
                    passes = alnlen >= base.FULL_CHAIN_MIN_COVERAGE * qlen
                else:
                    passes = alnlen >= base.FULL_CHAIN_MIN_COVERAGE * min(
                        qlen, tlen
                    )
                if not passes:
                    continue
            j = base._candidate_index_from_mmseqs_id(str(hit["query"]))
            qualifying_rows += 1
            source_rows[scope_key] += 1
            rejected.add(j)
            rejected_by_source[scope_key].add(j)
        return {
            "rejected_indices": rejected,
            "rejected_by_source": {
                key: sorted(values)
                for key, values in rejected_by_source.items()
            },
            "qualifying_rows": qualifying_rows,
            "qualifying_rows_by_source": dict(sorted(source_rows.items())),
        }

    site_default = _site_rejections(rows_site_local, True)
    site_short = _site_rejections(rows_site_short, False)
    # Global pairwise targets: all targets already found in local+short full hits.
    from_collections_targets: dict[int, set[str]] = collections.defaultdict(set)
    for rows in (rows_local, rows_short):
        for hit in rows:
            target = str(hit["target"])
            if target in full_source:
                from_collections_targets[
                    base._candidate_index_from_mmseqs_id(str(hit["query"]))
                ].add(target)
    # PDB ID / ligand overlaps with protected references.
    pdb_sets = {
        key: set(values)
        for key, values in refs["reference_pdb_ids_by_source"].items()
    }
    pdb_hits_any = set()
    pdb_hits_by_source: dict[str, set[int]] = collections.defaultdict(set)
    for j, record in enumerate(entries):
        pid = str(record["pdb_id"]).lower()
        for key, values in pdb_sets.items():
            if pid in values:
                pdb_hits_by_source[key].add(j)
                pdb_hits_any.add(j)
    ref_smiles_set = set(refs["reference_ligand_smiles"])
    ref_ik_set = set(refs["reference_ligand_inchikeys"])
    source_ref_sets = refs["reference_ligand_sets_by_source"]
    exact_any = set()
    exact_by_source: dict[str, set[int]] = collections.defaultdict(set)
    for j, record in enumerate(entries):
        smiles = str(record.get("canonical_smiles") or "")
        ik = str(record.get("inchikey") or "")
        if smiles in ref_smiles_set or (ik and ik in ref_ik_set):
            exact_any.add(j)
        for scope, prefix in (
            ("prior_g4", "prior_g4"),
            ("existing772", "existing772"),
            ("priority313", "priority313"),
        ):
            smiles_set = set(source_ref_sets[f"{prefix}_smiles"])
            ik_set = set(source_ref_sets[f"{prefix}_inchikeys"])
            if smiles in smiles_set or (ik and ik in ik_set):
                exact_by_source[scope].add(j)
    ref_fps = []
    for smiles in refs["reference_ligand_smiles"]:
        fp = base._smiles_fingerprint(smiles)
        if fp is not None:
            ref_fps.append(fp)
    max_tanimoto_by_j: dict[int, float] = {}
    tanimoto_any = set()
    source_fps = {}
    for scope in ("prior_g4", "existing772", "priority313"):
        fps = []
        for smiles in source_ref_sets[f"{scope}_smiles"]:
            fp = base._smiles_fingerprint(smiles)
            if fp is not None:
                fps.append(fp)
        source_fps[scope] = fps
    tanimoto_by_source: dict[str, set[int]] = collections.defaultdict(set)
    for j, record in enumerate(entries):
        smiles = str(record.get("canonical_smiles") or "")
        max_sim = base._max_tanimoto_against_reference_fps(smiles, ref_fps)
        max_tanimoto_by_j[j] = max_sim
        if max_sim >= base.MORGAN_TANIMOTO_MIN:
            tanimoto_any.add(j)
        for scope, fps in source_fps.items():
            sim = base._max_tanimoto_against_reference_fps(smiles, fps)
            if sim >= base.MORGAN_TANIMOTO_MIN:
                tanimoto_by_source[scope].add(j)
    # Global pairwise verification on base_short-clean candidates.
    base_short = (
        pdb_hits_any
        | exact_any
        | tanimoto_any
        | site_short["rejected_indices"]
    )
    base_default = (
        pdb_hits_any
        | exact_any
        | tanimoto_any
        | site_default["rejected_indices"]
    )
    base_clean_short = [j for j in range(n) if j not in base_short]
    global_result = base.compute_global_pairwise_rejections(
        base_clean_short,
        Path(queries["query_full_fasta"]),
        full_target_fasta,
        from_collections_targets,
        min_identity=base.FULL_CHAIN_MIN_FIDENT,
    )
    global_rejected = global_result["rejected_candidate_indices"]
    full_rejections_by_key = {
        "default_47": local_full["rejected_indices"],
        "seq_id_mode_89": short_full["rejected_indices"],
        "global_pairwise_82": global_rejected,
        "span_sensitivity_A_120": span_full["rejected_indices"],
        "span_sensitivity_B_118": span_full["rejected_indices"],
    }
    base_by_key = {
        "default_47": base_short,
        "seq_id_mode_89": base_short,
        "global_pairwise_82": base_short,
        "span_sensitivity_A_120": base_short,
        "span_sensitivity_B_118": base_default,
    }
    mode_defs = {
        "default_47": (
            "Stage-1 default artifact: base_short (PDB ID/exact/ECFP4>=0.85/"
            "site short any-coverage vs prior/G4 + existing772 + priority313) "
            "+ full-chain local fident>=0.30 any coverage vs combined targets "
            "+ LIT exact/Tanimoto>=0.85"
        ),
        "seq_id_mode_89": (
            "base_short + seq-id-mode-1 local full-chain fident>=0.30 any "
            "coverage + LIT"
        ),
        "global_pairwise_82": (
            "base_short + Biopython global PairwiseAligner identities/"
            "max(1,min(len_a,len_b))>=0.30 vs union local/short targets + LIT"
        ),
        "span_sensitivity_A_120": (
            "base_short + shared-core full-chain span coverage>=0.80 both "
            "sides & fident>=0.30 + LIT"
        ),
        "span_sensitivity_B_118": (
            "base_default (strict prior crystal/fallback site condition) + "
            "shared-core full-chain span coverage>=0.80 + LIT"
        ),
    }
    cluster_id_by_j = {j: str(record.get("cluster_id")) for j, record in enumerate(entries)}
    pdb_by_j = {j: str(record["pdb_id"]) for j, record in enumerate(entries)}
    modes = {}
    for key in _BASELINE_KEYS:
        base_set = base_by_key[key]
        full_set = full_rejections_by_key[key]
        pre_indices = [
            j for j in range(n) if j not in base_set and j not in full_set
        ]
        post_indices = [j for j in pre_indices if j not in lit_bad]
        clean_clusters = collections.defaultdict(list)
        for j in post_indices:
            clean_clusters[cluster_id_by_j[j]].append(pdb_by_j[j])
        pre_clusters = collections.defaultdict(list)
        for j in pre_indices:
            pre_clusters[cluster_id_by_j[j]].append(pdb_by_j[j])
        modes[key] = {
            "baseline_key": key,
            "baseline_label": _BASELINE_LABELS[key],
            "definition": mode_defs[key],
            "base_rejected_count": len(base_set),
            "full_chain_rejected_count": len(full_set),
            "pre_lit_clean_count": len(pre_indices),
            "post_lit_clean_count": len(post_indices),
            "clean_pdb_ids": sorted(pdb_by_j[j] for j in post_indices),
            "pre_lit_clean_pdb_ids": sorted(pdb_by_j[j] for j in pre_indices),
            "new_independent_clusters_post_lit": len(clean_clusters),
            "new_independent_clusters_pre_lit": len(pre_clusters),
            "clean_clusters": {
                cid: sorted(pdbs) for cid, pdbs in sorted(clean_clusters.items())
            },
            "pre_lit_clean_clusters": {
                cid: sorted(pdbs) for cid, pdbs in sorted(pre_clusters.items())
            },
        }
    binding_site_status = base.compute_binding_site_reference_status(
        list(
            _read_json(CACHE_ROOT / "ref_site_map.json")
        )
    )
    # Realized net clusters vs five protected baselines.
    realized_rows = {}
    for key in _BASELINE_KEYS:
        base_row = baseline_bundle["baselines"][key]
        mode = modes[key]
        baseline_clean = int(base_row["clean_count"])
        baseline_clusters = int(
            base_row["canonical_independent_cluster_count"]
        )
        new_clean_reps = int(mode["post_lit_clean_count"])
        new_clusters = int(mode["new_independent_clusters_post_lit"])
        delivered_clean = baseline_clean + new_clean_reps
        delivered_clusters = baseline_clusters + new_clusters
        realized_rows[key] = {
            "baseline_label": _BASELINE_LABELS[key],
            "baseline_clean_count": baseline_clean,
            "baseline_canonical_cluster_count": baseline_clusters,
            "baseline_clean_pdb_ids_sha256": base_row["pdb_ids_sha256"],
            "filter_definition": mode["definition"],
            "rescued_representatives_pb_pass": n,
            "rescued_pre_lit_clean_count": mode["pre_lit_clean_count"],
            "rescued_post_lit_clean_count": new_clean_reps,
            "rescued_clean_pdb_ids": mode["clean_pdb_ids"],
            "rescued_clean_clusters": mode["clean_clusters"],
            "new_independent_clusters_added": new_clusters,
            "new_independent_cluster_ids": sorted(mode["clean_clusters"]),
            "delivered_total_clean_candidates": delivered_clean,
            "delivered_total_independent_clusters": delivered_clusters,
            "cluster_target_150": STRICT_V2_INDEPENDENT_CLUSTER_TARGET,
            "cluster_deficit_to_150": max(
                0, STRICT_V2_INDEPENDENT_CLUSTER_TARGET - delivered_clusters
            ),
            "cluster_target_met": bool(
                delivered_clusters >= STRICT_V2_INDEPENDENT_CLUSTER_TARGET
            ),
            "clean_candidate_deficit_to_150": max(
                0, DAY0_TARGET_N - delivered_clean
            ),
            "clean_candidate_target_150_met": bool(
                delivered_clean >= DAY0_TARGET_N
            ),
            "verdict": (
                "REACHES_150_INDEPENDENT_CLUSTERS"
                if delivered_clusters >= STRICT_V2_INDEPENDENT_CLUSTER_TARGET
                else "DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS"
            ),
        }
    delivered_clusters_values = [
        row["delivered_total_independent_clusters"]
        for row in realized_rows.values()
    ]
    any_reaches = any(
        value >= STRICT_V2_INDEPENDENT_CLUSTER_TARGET
        for value in delivered_clusters_values
    )
    overall_verdict = (
        "POST_2025_CLUSTER_FIRST_REALIZED_REACHES_150_INDEPENDENT_CLUSTERS"
        if any_reaches
        else "POST_2025_CLUSTER_FIRST_REALIZED_DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS"
    )
    detail = {
        "schema_id": "betelgeuze.step11_stage1_4_rep_leakage_realized/1.0.0",
        "n_pb_pass_representatives": n,
        "pb_pass_pdb_ids": sorted(pdb_by_j.values()),
        "distinct_novel_clusters_among_pb_pass": len(set(cluster_id_by_j.values())),
        "pb_pass_cluster_ids": sorted(set(cluster_id_by_j.values())),
        "pdb_id_overlap_count": len(pdb_hits_any),
        "pdb_id_overlap_by_source": {
            key: sorted(pdb_by_j[j] for j in values)
            for key, values in sorted(pdb_hits_by_source.items())
        },
        "exact_ligand_overlap_count": len(exact_any),
        "exact_ligand_overlap_by_source": {
            key: sorted(pdb_by_j[j] for j in values)
            for key, values in sorted(exact_by_source.items())
        },
        "tanimoto_ge_0.85_count": len(tanimoto_any),
        "tanimoto_ge_0.85_by_source": {
            key: sorted(pdb_by_j[j] for j in values)
            for key, values in sorted(tanimoto_by_source.items())
        },
        "max_tanimoto_overall": max(max_tanimoto_by_j.values(), default=-1.0),
        "max_tanimoto_by_pdb": {
            pdb_by_j[j]: max_tanimoto_by_j[j] for j in sorted(max_tanimoto_by_j)
        },
        "full_chain_local_rejected_count": len(local_full["rejected_indices"]),
        "full_chain_local_rejected_by_source": local_full["rejected_by_source"],
        "full_chain_short_rejected_count": len(short_full["rejected_indices"]),
        "full_chain_short_rejected_by_source": short_full["rejected_by_source"],
        "full_chain_span_rejected_count": len(span_full["rejected_indices"]),
        "full_chain_span_rejected_by_source": span_full["rejected_by_source"],
        "full_chain_legacy_alnlen_diagnostic_rejected_count": len(
            legacy_full["rejected_indices"]
        ),
        "full_chain_qualifying_rows_by_source": {
            "local": local_full["qualifying_rows_by_source"],
            "short": short_full["qualifying_rows_by_source"],
            "span": span_full["qualifying_rows_by_source"],
        },
        "site_default_rejected_count": len(site_default["rejected_indices"]),
        "site_default_rejected_by_source": site_default["rejected_by_source"],
        "site_short_rejected_count": len(site_short["rejected_indices"]),
        "site_short_rejected_by_source": site_short["rejected_by_source"],
        "global_pairwise_rejected_count": len(global_rejected),
        "global_pairwise_aligned_pairs": global_result["aligned_pairs"],
        "base_short_rejected_count": len(base_short),
        "base_default_rejected_count": len(base_default),
        "lit_scan_summary": lit.get("summary"),
        "lit_declared_total_rows": lit.get("declared_total_rows"),
        "lit_row_count_matches_declared_total": lit.get(
            "row_count_matches_declared_total"
        ),
        "lit_exact_count": lit.get("summary", {}).get("n_exact_overlap"),
        "lit_tanimoto_ge_0.85_count": lit.get("summary", {}).get(
            "n_tanimoto_ge_0.85"
        ),
        "lit_bad_count": len(lit_bad),
        "binding_site_3d_verification_status": binding_site_status[
            "binding_site_3d_verification_status"
        ],
        "binding_site_3d_verification": binding_site_status,
        "protected_reference_counts": refs["counts"],
        "modes": modes,
        "realized_net_clusters_by_baseline": realized_rows,
        "delivered_total_independent_clusters_range": {
            "min": min(delivered_clusters_values),
            "max": max(delivered_clusters_values),
        },
        "exact_deficits_by_baseline": {
            key: row["cluster_deficit_to_150"]
            for key, row in realized_rows.items()
        },
        "any_baseline_reaches_150_independent_clusters": any_reaches,
        "overall_verdict": overall_verdict,
    }
    out_path = analysis_dir / "representatives_leakage_realized.json"
    detail["persistent_cache_path"] = str(out_path)
    detail["persistent_cache_sha256"] = _write_json_atomic(out_path, detail)
    if action_log is not None:
        action_log.append(
            _action(
                "analyze_rep_leakage_and_realized_clusters",
                detail={
                    "n_pb_pass": n,
                    "overall_verdict": overall_verdict,
                },
            )
        )
    return detail


def build_roadmap(
    cluster_2025: Mapping[str, Any],
    cluster_2024: Mapping[str, Any],
    selection: Mapping[str, Any],
    download_manifest: Mapping[str, Any],
    structural_pb: Mapping[str, Any],
    leakage_realized: Mapping[str, Any],
) -> dict[str, Any]:
    """Assemble Day-0 vs proposed v2 distinction and go/no-go roadmap."""
    primary = cluster_2025["primary_undownloaded_cluster_analysis"]
    selected_cmp = cluster_2025["selected_2800_comparison"]
    realized = leakage_realized["realized_net_clusters_by_baseline"]
    delivered_values = [
        row["delivered_total_independent_clusters"]
        for row in realized.values()
    ]
    delivered_clean_values = [
        row["delivered_total_clean_candidates"] for row in realized.values()
    ]
    cls24 = cluster_2024["cluster_analysis"]
    deficits = {
        key: row["cluster_deficit_to_150"] for key, row in realized.items()
    }
    max_delivered_clusters = max(delivered_values)
    max_delivered_clean = max(delivered_clean_values)
    day0 = {
        "contract": "Day-0 frozen contract (Stage 1)",
        "target_n_structures": DAY0_TARGET_N,
        "hard_min_structures": DAY0_HARD_MIN_N,
        "one_per_cluster_preference": True,
        "frozen_stage1_baseline_clean_counts": {
            k: _EXPECTED_BASELINE_CLEAN_COUNTS[k] for k in _BASELINE_KEYS
        },
        "frozen_stage1_status": "BLOCKED",
        "frozen_stage1_reason": (
            "Stage-1 primary clean counts 47/89/82 are below hard minimum "
            "100 and target 150; span sensitivity 120/118 not applied"
        ),
        "post2025_realized_best_clean_candidates": max_delivered_clean,
        "day0_hard_min_100_met": bool(max_delivered_clean >= DAY0_HARD_MIN_N),
        "day0_target_150_met": bool(max_delivered_clean >= DAY0_TARGET_N),
        "day0_clean_candidate_deficit_to_150": max(
            0, DAY0_TARGET_N - max_delivered_clean
        ),
    }
    v2 = {
        "proposed_target": ">=150 independent protein clusters",
        "label": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
        "applied_to_stage1": False,
        "frozen_temporal_cutoff_unchanged": "2025-01-01T00:00:00Z",
        "realized_total_independent_clusters_by_baseline": {
            key: realized[key]["delivered_total_independent_clusters"]
            for key in _BASELINE_KEYS
        },
        "realized_deficits_to_150_independent_clusters": deficits,
        "best_realized_total_independent_clusters": max_delivered_clusters,
        "best_realized_deficit_to_150": max(
            0, STRICT_V2_INDEPENDENT_CLUSTER_TARGET - max_delivered_clusters
        ),
        "any_baseline_reaches_150": bool(
            max_delivered_clusters >= STRICT_V2_INDEPENDENT_CLUSTER_TARGET
        ),
        "verdict": (
            "GO_FOR_2025_CLUSTER_FIRST_TARGET"
            if max_delivered_clusters >= STRICT_V2_INDEPENDENT_CLUSTER_TARGET
            else "NO_GO_CURRENT_2025_CLUSTER_FIRST_POOL_BELOW_150_CLUSTERS"
        ),
        "post2025_cluster_first_denominator": {
            "undownloaded_entries_total": 11346,
            "prefilter_passing_366": 366,
            "nonprefilter_10980": 10980,
            "novel_independent_entry_clusters_all_undownloaded": primary[
                "novel_independent_entry_clusters"
            ],
            "novel_clusters_with_prefilter_366": primary[
                "novel_clusters_with_prefilter_366"
            ],
            "novel_clusters_only_nonprefilter_10980": primary[
                "novel_clusters_only_nonprefilter_10980"
            ],
            "cluster_first_representatives_selected": selection[
                "selected_count"
            ],
            "cluster_first_representatives_downloaded_ok": download_manifest[
                "ok_count"
            ],
            "representatives_structural_pass": structural_pb[
                "structural_pass_count"
            ],
            "representatives_pb_pass": structural_pb["posebusters_pass_count"],
            "representatives_pb_pass_distinct_novel_clusters": leakage_realized[
                "distinct_novel_clusters_among_pb_pass"
            ],
            "novel_366_clusters_upper_bound_if_all_clean": primary[
                "novel_clusters_with_prefilter_366"
            ],
            "best_realized_total_if_all_32_clean": (
                _EXPECTED_BASELINE_CLUSTER_COUNTS["span_sensitivity_B_118"]
                + primary["novel_clusters_with_prefilter_366"]
            ),
        },
        "cluster_first_design_gain_vs_stage1_top_resolution": {
            "stage1_top_resolution_downloaded_entries": 2800,
            "stage1_top_resolution_baseline_clean_counts": {
                k: _EXPECTED_BASELINE_CLEAN_COUNTS[k] for k in _BASELINE_KEYS
            },
            "stage1_top_resolution_baseline_clusters": {
                k: _EXPECTED_BASELINE_CLUSTER_COUNTS[k] for k in _BASELINE_KEYS
            },
            "stage1_selected_2800_entry_clusters": selected_cmp[
                "selected_2800_entry_cluster_count"
            ],
            "stage1_selected_2800_clusters_not_prior_g4_linked": selected_cmp[
                "selected_2800_clusters_not_prior_g4_linked"
            ],
            "undownloaded_prefilter_366_novel_clusters": primary[
                "novel_clusters_with_prefilter_366"
            ],
            "undownloaded_prefilter_366_novel_clusters_absent_from_selected_2800": selected_cmp[
                "primary_novel_366_clusters_absent_from_selected_2800"
            ],
            "undownloaded_prefilter_366_novel_clusters_present_in_selected_2800": selected_cmp[
                "primary_novel_366_clusters_also_represented_in_selected_2800"
            ],
            "cluster_first_representatives_selected": selection[
                "selected_count"
            ],
            "downloads_saved_vs_all_366_prefilter_tail_entries": max(
                0, 366 - int(selection["selected_count"])
            ),
            "realized_new_clean_reps_by_baseline": {
                key: realized[key]["rescued_post_lit_clean_count"]
                for key in _BASELINE_KEYS
            },
            "realized_new_independent_clusters_by_baseline": {
                key: realized[key]["new_independent_clusters_added"]
                for key in _BASELINE_KEYS
            },
        },
        "sensitivity_2024_cutoff": {
            "label": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
            "metadata_and_sequence_only": True,
            "mmcif_downloads": 0,
            "posebusters_or_leakage_asserted": False,
            "entries_2024": cluster_2024["sequence_counts"][
                "entries_2024"
            ],
            "prefilter_passing_entries_2024": cluster_2024[
                "sequence_counts"
            ]["prefilter_passing_entries_2024"],
            "novel_2024_entry_clusters": cls24[
                "novel_independent_2024_entry_clusters"
            ],
            "novel_2024_clusters_with_prefilter_passing_entries": cls24[
                "novel_clusters_with_2024_prefilter_passing_entries"
            ],
            "frozen_cutoff_unchanged": True,
        },
        "nonprefilter_10980_scope_status": (
            "UNSAMPLED_NONPREFILTER_10980: 0 entries have eligible Stage-1 "
            "passing ligand under metadata re-evaluation; their "
            f"{primary['novel_clusters_only_nonprefilter_10980']} novel "
            "clusters remain UNKNOWN_SEPARATE_SCOPE (not downloaded/audited)."
        ),
        "binding_site_3d_status": (
            "PARTIAL_3D_SITE_UNVERIFIED: true crystal 308 vs full-chain "
            "fallback 4,775 UNKNOWN; no certified 3D-binding-site zero-leakage "
            "claim for fallback portion."
        ),
        "roadmap_steps": [
            (
                "Step A — current post-2025 cluster-first pool: realized best "
                f"{max_delivered_clusters} independent clusters across five "
                f"baselines; exact deficits {deficits}. NO-GO for >=150 "
                "independent clusters from this pool under frozen thresholds."
            ),
            (
                "Step B — prefilter-passing 366 novel tail: 32 novel clusters "
                "max; all 32 covered by 39 deterministic representatives; "
                "upper bound if all 32 were clean is still below 150 for all "
                "baselines; realized subset limited by structural/PB/leakage "
                "attrition."
            ),
            (
                "Step C — non-prefilter 10,980 entries: "
                f"{primary['novel_clusters_only_nonprefilter_10980']} novel "
                "clusters exist in sequence space, but 0/10,980 pass Stage-1 "
                "ligand prefilter; accessing them requires an owner-approved "
                "protocol/prefilter change and is NOT applied."
            ),
            (
                "Step D — 2024 temporal cutoff sensitivity (metadata+sequence "
                f"only): {cls24['novel_independent_2024_entry_clusters']} novel "
                "2024 clusters overall, "
                f"{cls24['novel_clusters_with_2024_prefilter_passing_entries']} "
                "with prefilter-passing 2024 entries; requires protocol v2 "
                "temporal-cutoff approval plus full mmCIF/PB/leakage audit; "
                "currently PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY and not "
                "applied to Stage 1."
            ),
            (
                "Step E — binding-site 3D verification: prior/G4 reference "
                "status is PARTIAL_3D_SITE_UNVERIFIED (true crystal 308 vs "
                "fallback 4,775 UNKNOWN); any path to Sealed-R5 Lock-1 must "
                "resolve or explicitly govern fallback 3D-site uncertainty "
                "and re-run a fresh owner-approved preregistration. No "
                "threshold weakening or Lock-1 sealing was performed."
            ),
        ],
    }
    return {"day0_vs_proposed_v2": {"day0": day0, "proposed_v2": v2}}


# ---------------------------------------------------------------------------
# Evidence assembly, Markdown writer, and cache loader
# ---------------------------------------------------------------------------


def _strip_keys(payload: Mapping[str, Any], keys: Sequence[str]) -> dict[str, Any]:
    out = dict(payload)
    for key in keys:
        out.pop(key, None)
    return out


def _environment_snapshot() -> dict[str, Any]:
    base = _load_base()
    return {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "python_full": sys.version.split()[0],
        "rdkit": base._package_version(["rdkit", "rdkit-pypi"], "rdkit"),
        "posebusters": base._package_version(["posebusters"], "posebusters"),
        "gemmi": base._package_version(["gemmi"], "gemmi"),
        "biopython": base._package_version(["biopython"], "Bio"),
        "mmseqs_release": "15-6f452",
        "mmseqs_binary": str(base.MMSEQS_BINARY),
        "mmseqs_binary_sha256": _sha256_file(base.MMSEQS_BINARY),
        "torch_imported": bool(
            "torch" in sys.modules and sys.modules.get("torch") is not None
        ),
        "zero_torch_runtime": True,
        "gpu_jobs": 0,
    }


def assemble_stage1_4_evidence(
    *,
    worker_code_commit_sha: str = "",
    generated_at_utc: str | None = None,
    action_records: Sequence[Mapping[str, Any]] = (),
    analysis_dir: str | Path = ANALYSIS_DIR,
) -> dict[str, Any]:
    base = _load_base()
    analysis_dir = Path(analysis_dir)
    guard_before = verify_non_sealing_guard(
        VAULT_ROOT, action_records=action_records
    )
    if guard_before["locked_v1_exists"] or guard_before["vault_sealed"]:
        raise RuntimeError("non-sealing guard failed")
    runs = dict(guard_before["runs"])
    if runs != _zero_runs(base):
        raise RuntimeError(f"nonzero derived runs: {runs}")
    claim_flags = base.derive_claim_flags()
    if any(value is not False for value in claim_flags.values()):
        raise RuntimeError("claim flags must all be False")
    # Load persistent stage results.
    und_meta = _read_json(analysis_dir / "undownloaded_11346_metadata.json")
    selected_meta = _read_json(
        analysis_dir / "selected_2800_polymer_metadata.json"
    )
    meta_2024 = _read_json(analysis_dir / "metadata_2024_sensitivity.json")
    universe = _read_json(analysis_dir / "sequence_universe_2025.json")
    mm_2025 = _read_json(analysis_dir / "mm_2025_search_metadata.json")
    cluster_2025 = _read_json(analysis_dir / "cluster_2025_analysis.json")
    cluster_2024 = _read_json(analysis_dir / "cluster_2024_sensitivity.json")
    selection = _read_json(analysis_dir / "representative_selection.json")
    download = _read_json(MMCIF_DIR / "download_manifest.json")
    structural_pb = _read_json(
        analysis_dir / "downloaded_reps_structural_pb.json"
    )
    rep_queries = _read_json(analysis_dir / "downloaded_rep_queries.json")
    rep_search = _read_json(analysis_dir / "rep_leakage_search_metadata.json")
    rep_lit = _read_json(analysis_dir / "rep_lit_scan_results.json")
    rep_leakage = _read_json(
        analysis_dir / "representatives_leakage_realized.json"
    )
    protected_refs = _read_json(
        analysis_dir / "protected_reference_sequences.json"
    )
    roadmap = build_roadmap(
        cluster_2025,
        cluster_2024,
        selection,
        download,
        structural_pb,
        rep_leakage,
    )
    g4_pool_path = G4_POOL_JSON_PATH
    raw_input_paths = {
        "graphql_raw.json": CACHE_ROOT / "graphql_raw.json",
        "prefilter_passing2.json": CACHE_ROOT / "prefilter_passing2.json",
        "candidates_selection_2800.json": CACHE_ROOT
        / "candidates_selection_2800.json",
        "download_results.json": CACHE_ROOT / "download_results.json",
        "search_ids.json": CACHE_ROOT / "search_ids.json",
        "ref_full.fasta": CACHE_ROOT / "ref_full.fasta",
        "ref_full_map.json": CACHE_ROOT / "ref_full_map.json",
        "ref_site.fasta": CACHE_ROOT / "ref_site.fasta",
        "ref_site_map.json": CACHE_ROOT / "ref_site_map.json",
        "ref_ligands.json": CACHE_ROOT / "ref_ligands.json",
        "prior_cohorts.json": CACHE_ROOT / "prior_cohorts.json",
        "query_candidates.json": CACHE_ROOT / "query_candidates.json",
        "query_full.fasta": CACHE_ROOT / "query_full.fasta",
        "stage11_1_repro_evidence.json": STAGE11_1_REPRO_JSON_PATH,
        "stage11_3_feasibility_evidence.json": STAGE11_3_JSON_PATH,
        "g4_target_sequences.fasta": G4_FASTA_PATH,
        "lit_pcba_manifest.json": LIT_MANIFEST_PATH,
    }
    raw_hashes = {
        name: _sha256_file(path)
        for name, path in raw_input_paths.items()
    }
    raw_missing = [name for name, digest in raw_hashes.items() if digest is None]
    stage1_1_raw = dict(
        _read_json(STAGE11_1_REPRO_JSON_PATH).get("raw_input_file_sha256")
        or {}
    )
    stage1_1_matches = {
        name: bool(stage1_1_raw.get(name) == digest)
        for name, digest in raw_hashes.items()
        if name in stage1_1_raw
    }
    # Search-derived reference caches were verified unchanged in stage metadata.
    search_unchanged = bool(
        mm_2025.get("search", {}).get("returncode") == 0
        and rep_search.get("reference_files_unchanged") is True
    )
    raw_inputs_unchanged = bool(
        not raw_missing
        and all(stage1_1_matches.values())
        and search_unchanged
    )
    persistent_hashes = {
        "undownloaded_11346_metadata.json": _sha256_file(
            analysis_dir / "undownloaded_11346_metadata.json"
        ),
        "selected_2800_polymer_metadata.json": _sha256_file(
            analysis_dir / "selected_2800_polymer_metadata.json"
        ),
        "metadata_2024_sensitivity.json": _sha256_file(
            analysis_dir / "metadata_2024_sensitivity.json"
        ),
        "sequence_universe_2025.json": _sha256_file(
            analysis_dir / "sequence_universe_2025.json"
        ),
        "mm_2025_search_metadata.json": _sha256_file(
            analysis_dir / "mm_2025_search_metadata.json"
        ),
        "cluster_2025_analysis.json": _sha256_file(
            analysis_dir / "cluster_2025_analysis.json"
        ),
        "cluster_2024_sensitivity.json": _sha256_file(
            analysis_dir / "cluster_2024_sensitivity.json"
        ),
        "representative_selection.json": _sha256_file(
            analysis_dir / "representative_selection.json"
        ),
        "download_manifest.json": _sha256_file(
            MMCIF_DIR / "download_manifest.json"
        ),
        "downloaded_reps_structural_pb.json": _sha256_file(
            analysis_dir / "downloaded_reps_structural_pb.json"
        ),
        "downloaded_rep_queries.json": _sha256_file(
            analysis_dir / "downloaded_rep_queries.json"
        ),
        "rep_leakage_search_metadata.json": _sha256_file(
            analysis_dir / "rep_leakage_search_metadata.json"
        ),
        "rep_lit_scan_results.json": _sha256_file(
            analysis_dir / "rep_lit_scan_results.json"
        ),
        "representatives_leakage_realized.json": _sha256_file(
            analysis_dir / "representatives_leakage_realized.json"
        ),
        "protected_reference_sequences.json": _sha256_file(
            analysis_dir / "protected_reference_sequences.json"
        ),
    }
    graphql_meta = und_meta.get("graphql_polymer_fetch", {})
    selected_fetch = selected_meta.get("graphql_polymer_fetch", {})
    cluster25_summary = _strip_keys(
        cluster_2025,
        ("primary_novel_clusters", "entry_primary_cluster_status"),
    )
    cluster25_summary["selected_2800_comparison"] = _strip_keys(
        cluster_2025.get("selected_2800_comparison", {}),
        ("overlap_details",),
    )
    cluster24_summary = _strip_keys(
        cluster_2024,
        ("novel_clusters", "reference_linked_clusters"),
    )
    structural_pb_summary = _strip_keys(structural_pb, ("entries",))
    rep_queries_summary = _strip_keys(rep_queries, ("entries",))
    protected_refs_summary = _strip_keys(
        protected_refs,
        (
            "full_target_sources",
            "site_target_sources",
            "reference_ligand_smiles",
            "reference_ligand_inchikeys",
            "reference_ligand_sets_by_source",
            "reference_pdb_ids_by_source",
        ),
    )
    meta_2024_summary = _strip_keys(
        meta_2024,
        ("entries", "prefilter_passing_entries", "prefilter_passing_pdb_ids"),
    )
    prior_payload = _read_json(CACHE_ROOT / "prior_cohorts.json")
    ref_ligands_payload = _read_json(CACHE_ROOT / "ref_ligands.json")
    g4_cohort = prior_payload.get("cohorts", {}).get(
        "G4-BindingDB-pool", {}
    )
    g4_ligands = prior_payload.get("ligands", {}).get(
        "G4-BindingDB-pool", {}
    )
    g4_pdb_ids = {
        str(pid).lower() for pid in (g4_cohort.get("pdb_ids_lower") or [])
    }
    g4_ligand_smiles = {
        str(s) for s in (g4_ligands.get("smiles") or [])
    }
    g4_ligand_iks = {
        str(s) for s in (g4_ligands.get("inchikeys") or [])
    }
    ref_ligand_smiles_set = {
        str(s) for s in (ref_ligands_payload.get("canonical_smiles") or [])
    }
    ref_ligand_iks_set = {
        str(s) for s in (ref_ligands_payload.get("inchikeys") or [])
    }
    g4_coverage = {
        "g4_pool_json_path": str(G4_POOL_JSON_PATH),
        "g4_pool_json_present": G4_POOL_JSON_PATH.is_file(),
        "g4_cohort_pdb_ids": len(g4_pdb_ids),
        "g4_ligand_canonical_smiles": len(g4_ligand_smiles),
        "g4_ligand_inchikeys": len(g4_ligand_iks),
        "g4_pdb_ids_subset_unique_prior_ids": bool(
            g4_pdb_ids
            <= {
                str(pid).lower()
                for pid in (prior_payload.get("unique_pdb_ids") or [])
            }
        ),
        "g4_smiles_subset_ref_ligands_canonical_smiles": bool(
            g4_ligand_smiles <= ref_ligand_smiles_set
        ),
        "g4_inchikeys_subset_ref_ligands_inchikeys": bool(
            g4_ligand_iks <= ref_ligand_iks_set
        ),
        "g4_target_sequences_fasta_path": str(G4_FASTA_PATH),
        "g4_target_sequences_fasta_sha256": _sha256_file(G4_FASTA_PATH),
        "g4_target_sequences_count": universe.get(
            "reference_coverage", {}
        ).get("g4_fasta_sequences"),
        "g4_target_sequences_present_in_ref_full": universe.get(
            "reference_coverage", {}
        ).get("g4_fasta_sequences_present_in_ref_full"),
        "g4_target_sequences_extra_added": universe.get(
            "reference_coverage", {}
        ).get("g4_fasta_extra_sequences_added"),
        "reference_coverage": universe.get("reference_coverage"),
        "enforcement_note": (
            "The optional /tmp g4_exclusion_pool.json file was absent at "
            "audit time; G4 exclusion uses cached raw prior_cohorts.json "
            "G4-BindingDB-pool cohort + ref_full_map/ref_ligands + local "
            "g4_target_sequences.fasta (all G4 fasta sequences verified "
            "present in ref_full_map/ref_full)."
        ),
    }
    und_meta_summary = _strip_keys(
        und_meta,
        (
            "entries",
            "nonprefilter_10980_pdb_ids",
            "undownloaded_11346_pdb_ids",
        ),
    )
    selection_summary = _strip_keys(
        selection,
        ("eligible_cluster_details", "ineligible_cluster_ids"),
    )
    lit_summary = _strip_keys(
        rep_lit, ("maxsim", "input_files")
    )
    disk_free_gib = round(shutil.disk_usage(str(VAULT_ROOT)).free / (1024**3), 2)
    vault_size_bytes = sum(
        path.stat().st_size
        for path in VAULT_ROOT.rglob("*")
        if path.is_file()
    )
    persistent_root_bytes = sum(
        path.stat().st_size
        for path in PERSIST_ROOT.rglob("*")
        if path.is_file()
    )
    guard_labels = {
        "label": "PROPOSED_V2_FEASIBILITY_ONLY",
        "applied_to_stage1": "applied_to_stage1=false",
        "applied_to_stage1_evidence": "applied_to_stage1_evidence=false",
        "locked_v1_exists": "locked_v1_exists=false",
        "vault_sealed": "vault_sealed=false",
        "docking_runs_executed": f"docking_runs_executed={runs['docking_runs_executed']}",
        "model_inferences_executed": f"model_inferences_executed={runs['model_inferences_executed']}",
        "rmsd_evaluations_executed": f"rmsd_evaluations_executed={runs['rmsd_evaluations_executed']}",
        "claim_flags_all_false": "claim_flags_all_false=true",
    }
    evidence = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "worker_code_commit_sha": worker_code_commit_sha,
        "generated_at_utc": generated_at_utc
        or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "label": "PROPOSED_V2_FEASIBILITY_ONLY",
        "proposed_v2_feasibility_only": True,
        "applied_to_stage1": False,
        "applied_to_stage1_evidence": False,
        "applied_to_frozen_stage1_evidence": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "docking_runs_executed": int(runs["docking_runs_executed"]),
        "model_inferences_executed": int(runs["model_inferences_executed"]),
        "rmsd_evaluations_executed": int(runs["rmsd_evaluations_executed"]),
        "runs": runs,
        "claim_flags": claim_flags,
        "guard_labels": guard_labels,
        "non_sealing_guard": guard_before,
        "zero_run_audit": guard_before,
        "scope_11346_breakdown": und_meta_summary,
        "selected_2800_metadata": _strip_keys(
            selected_meta, ("entries",)
        ),
        "sequence_clusters_2025_undownloaded": cluster25_summary,
        "representative_selection": selection_summary,
        "download_manifest": download,
        "structural_and_posebusters": structural_pb_summary,
        "rep_queries": rep_queries_summary,
        "rep_leakage_searches": rep_search,
        "rep_lit_scan": lit_summary,
        "protected_reference_sequences": protected_refs_summary,
        "realized_net_clusters_and_leakage": rep_leakage,
        "sensitivity_2024_temporal_cutoff": meta_2024_summary,
        "sensitivity_2024_clusters": cluster24_summary,
        "day0_vs_proposed_v2_roadmap": roadmap,
        "raw_input_file_sha256": raw_hashes,
        "raw_input_paths": {
            name: str(path) for name, path in raw_input_paths.items()
        },
        "raw_input_missing": raw_missing,
        "raw_inputs_unchanged_during_run": raw_inputs_unchanged,
        "raw_inputs_match_stage1_1_recorded_hashes": {
            "checked_files": len(stage1_1_matches),
            "all_match": bool(
                not stage1_1_matches or all(stage1_1_matches.values())
            ),
            "matches_by_file": stage1_1_matches,
        },
        "search_reference_files_unchanged": search_unchanged,
        "g4_pool_json_path": str(g4_pool_path),
        "g4_pool_json_present": g4_pool_path.is_file(),
        "g4_fasta_sha256": _sha256_file(G4_FASTA_PATH),
        "g4_fasta_sequences_verified_in_ref_full": bool(
            universe.get("reference_coverage", {}).get(
                "g4_fasta_sequences_present_in_ref_full"
            )
            == universe.get("reference_coverage", {}).get(
                "g4_fasta_sequences"
            )
        ),
        "g4_exclusion_coverage": g4_coverage,
        "persistent_cache_sha256": persistent_hashes,
        "persistent_cache_root": str(PERSIST_ROOT),
        "persistent_cache_bytes": persistent_root_bytes,
        "mmseqs_2025_search_metadata": mm_2025,
        "environment": _environment_snapshot(),
        "resources": {
            "budget": {
                "cpu_threads_cap": MAX_CPU_THREADS,
                "mmseqs_threads_cap": MAX_MMSEQS_THREADS,
                "http_workers_cap": MAX_HTTP_WORKERS,
                "ram_cap_gib": MAX_RAM_GIB,
                "disk_free_min_gib": DISK_FREE_MIN_GIB,
                "max_downloads": MAX_REPRESENTATIVE_DOWNLOADS,
                "max_download_bytes": MAX_DOWNLOAD_BYTES_TOTAL,
                "gpu_jobs_allowed": 0,
            },
            "actual": {
                "disk_free_gib": disk_free_gib,
                "vault_size_bytes": vault_size_bytes,
                "vault_size_mib": round(vault_size_bytes / (1024**2), 1),
                "persistent_stage14_dir_bytes": persistent_root_bytes,
                "downloaded_mmcif_count": download.get("ok_count"),
                "downloaded_mmcif_total_bytes": download.get("total_bytes"),
                "download_within_budget": download.get(
                    "within_download_budget"
                ),
                "within_budget": bool(
                    disk_free_gib >= DISK_FREE_MIN_GIB
                    and download.get("within_download_budget") is True
                    and guard_before["gpu_jobs"] == 0
                ),
            },
        },
        "commands": {
            "http_endpoints": [
                SEARCH_API_URL,
                GRAPHQL_URL,
                MMCIF_URL_TEMPLATE.format(pdb_id="{pdb_id}"),
            ],
            "http_workers": MAX_HTTP_WORKERS,
            "graphql_2025_undownloaded_fetch": graphql_meta,
            "graphql_2025_selected_fetch": selected_fetch,
            "search_2024_query_payload": meta_2024.get("search_api", {}),
            "mmseqs_2025_universe_search": mm_2025.get("search"),
            "mmseqs_2024_search": cluster_2024.get("mmseqs_search"),
            "mmseqs_rep_leakage_searches": rep_search.get("searches"),
            "posebusters": {
                "version": structural_pb.get("posebusters_version"),
                "configs": structural_pb.get("posebusters_configs"),
                "crystal_protein_ligand_only": structural_pb.get(
                    "posebusters_crystal_protein_ligand_only"
                ),
                "docking_or_inference_used": structural_pb.get(
                    "docking_or_inference_used"
                ),
            },
            "lit_pcba": {
                "manifest_path": str(LIT_MANIFEST_PATH),
                "manifest_sha256": _sha256_file(LIT_MANIFEST_PATH),
                "summary": rep_lit.get("summary"),
                "declared_total_rows": rep_lit.get("declared_total_rows"),
            },
        },
        "limitations": [
            (
                "PROPOSED_V2_FEASIBILITY_ONLY: Stage-1.4 research discovery "
                "audit only; nothing is applied to frozen Stage 1; "
                "locked_v1 absent; vault_sealed=false; zero GPU/Torch/training/"
                "docking/scoring/inference/RMSD/sealing; all claim flags False."
            ),
            (
                "11,346 undownloaded post-2025 entries fully partitioned into "
                "366 prefilter-passing + 10,980 non-prefilter; 0/10,980 have an "
                "eligible passing ligand under exact Stage-1 metadata prefilter "
                "re-evaluation; 1,597 novel clusters confined to non-prefilter "
                "entries remain UNSAMPLED/UNKNOWN_SEPARATE_SCOPE."
            ),
            (
                "Cluster-first representative selection covers all 32 novel "
                "clusters containing prefilter-passing 366 entries with 39 "
                "deterministic reps (32 primary + 7 secondary; budget <=500); "
                "structural filter rejected 29/39 (22 ligand_instance_not_one, "
                "7 occupancy_not_one); PoseBusters 0.3.1 passed 10/10 for "
                "structurally passing reps; no PB failures among PB-checked."
            ),
            (
                "Only 10 PB-pass reps from 9 distinct novel clusters were "
                "audited for leakage/LIT; realized net independent clusters "
                f"range {min(rep_leakage['delivered_total_independent_clusters_range'].values())}"
                f"-{max(rep_leakage['delivered_total_independent_clusters_range'].values())} "
                "across five baselines; deficits remain large. This is the "
                "measured realized result from the selected representatives, "
                "not an estimate for all 32/1,629 novel clusters."
            ),
            (
                "Full-chain leakage references include prior cohorts/G4 "
                "(4,775 sequences; G4 17,075 PDB IDs / 1,810 ligands via "
                "prior_cohorts + ref_full/ref_ligands + g4 fasta 1,263 "
                "sequences all present in ref_full), existing772 (854 full "
                "sequence occurrences), priority313 (353 full sequences), and "
                "combined ligand/site references; prior/G4 binding-site status "
                "remains PARTIAL_3D_SITE_UNVERIFIED (true crystal 308 vs "
                "fallback 4,775 UNKNOWN); no certified 3D-binding-site "
                "zero-leakage claim is made for fallback."
            ),
            (
                "2024 temporal-cutoff sensitivity is metadata+sequence only: "
                "RCSB CC0 1.0 search returned 6,426 entries (missing metadata "
                "0; 11 missing required metadata fields), Stage-1 prefilter "
                "passed 1,513 entries/1,540 ligands, "
                f"{cluster_24_novel_count(cluster_2024)} novel 2024 clusters "
                f"overall and {cluster_24_novel_prefilter_count(cluster_2024)} "
                "with prefilter-passing 2024 entries; NO 2024 mmCIF downloads, "
                "PoseBusters, or leakage assertions were performed; frozen "
                "temporal cutoff remains 2025-01-01."
            ),
            (
                "G4 /tmp/step11_stage1/g4_exclusion_pool.json was absent at "
                "audit time; G4 exclusion was enforced via cached prior_cohorts "
                "G4-BindingDB-pool cohort ("
                f"{g4_coverage['g4_cohort_pdb_ids']} PDB IDs, "
                f"{g4_coverage['g4_ligand_inchikeys']} ligand InChIKeys, "
                f"{g4_coverage['g4_ligand_canonical_smiles']} canonical SMILES) "
                "and ref_full_map/ref_ligands plus local g4_target_sequences.fasta "
                f"({g4_coverage['g4_target_sequences_count']} G4 fasta "
                f"sequences, {g4_coverage['g4_target_sequences_present_in_ref_full']} "
                "verified present in ref_full)."
            ),
        ],
    }
    return evidence


def cluster_24_novel_prefilter_count(cluster_2024: Mapping[str, Any]) -> int:
    return int(
        cluster_2024.get("cluster_analysis", {}).get(
            "novel_clusters_with_2024_prefilter_passing_entries", 0
        )
    )


def cluster_24_novel_count(cluster_2024: Mapping[str, Any]) -> int:
    return int(
        cluster_2024.get("cluster_analysis", {}).get(
            "novel_independent_2024_entry_clusters", 0
        )
    )


def render_stage1_4_markdown(evidence: Mapping[str, Any]) -> str:
    scope = evidence["scope_11346_breakdown"]
    cl25 = evidence["sequence_clusters_2025_undownloaded"]
    primary = cl25["primary_undownloaded_cluster_analysis"]
    selc = cl25["selected_2800_comparison"]
    sel = evidence["representative_selection"]
    dl = evidence["download_manifest"]
    pb = evidence["structural_and_posebusters"]
    leak = evidence["realized_net_clusters_and_leakage"]
    c24 = evidence["sensitivity_2024_clusters"]
    m24 = evidence["sensitivity_2024_temporal_cutoff"]
    road = evidence["day0_vs_proposed_v2_roadmap"]["day0_vs_proposed_v2"]
    lines = [
        "# Step 11 Stage 1.4 — G6 Independent-Cluster Diversity ≥150 Feasibility Audit",
        "",
        "- **label:** `PROPOSED_V2_FEASIBILITY_ONLY`",
        "- **applied_to_stage1=false**; **applied_to_stage1_evidence=false**; "
        "**locked_v1_exists=false**; **vault_sealed=false**",
        "- **docking_runs_executed=0**; **model_inferences_executed=0**; "
        "**rmsd_evaluations_executed=0**",
        f"- **schema:** `{evidence['schema_id']}`; **stage:** `{evidence['stage']}`",
        f"- **base_commit:** `{evidence['base_commit']}`; **branch:** `{evidence['branch']}`; "
        f"**worker_code_commit_sha:** `{evidence['worker_code_commit_sha']}`",
        f"- **claim flags:** `{json.dumps(evidence['claim_flags'], sort_keys=True)}`",
        f"- **overall post-2025 realized verdict:** `{leak['overall_verdict']}`",
        "",
        "## 1. Exact 11,346 undownloaded post-2025 breakdown",
        "",
        f"- cached total entries: {scope['cached_counts']['total_graphql_entries']}; "
        f"prefilter passing: {scope['cached_counts']['prefilter_passing_entries']}; "
        f"downloaded/selected: {scope['cached_counts']['downloaded_selected_entries']}",
        f"- **undownloaded total: {scope['cached_counts']['undownloaded_total_11346']}** = "
        f"**prefilter-passing 366: {scope['cached_counts']['prefilter_passing_undownloaded_366']}** + "
        f"**non-prefilter 10,980: {scope['cached_counts']['nonprefilter_undownloaded_10980']}**",
        f"- Stage-1 prefilter rule reproduction on cached 14,146: "
        f"`{json.dumps(scope['prefilter_rule_reproduction_2025'], sort_keys=True)}`",
        f"- non-prefilter entries with eligible passing ligand on metadata re-evaluation: "
        f"**{scope['nonprefilter_10980_metadata_reevaluated_with_passing_ligand_count']}**",
        f"- GraphQL polymer metadata fetch: 11,346 IDs, {scope['graphql_polymer_fetch']['n_pages']} pages, "
        f"missing metadata {scope['graphql_polymer_fetch']['missing_polymer_metadata_count']}, "
        f"response bytes {scope['graphql_polymer_fetch']['total_response_bytes']}",
        f"- sequence counts: `{json.dumps(scope['sequence_counts'], sort_keys=True)}`",
        "",
        "## 2. MMseqs2 15-6f452 cluster-first results (all 11,346 vs refs/existing772/priority313)",
        "",
        f"- sequence universe: `{json.dumps(cl25['sequence_universe_counts'], sort_keys=True)}`",
        f"- MMseqs2 hits: rows {cl25['mmseqs_search']['raw_hit_rows']}, qualifying span rows "
        f"{cl25['mmseqs_search']['qualifying_full_chain_span_rows']}, unique sequence edges "
        f"{cl25['mmseqs_search']['unique_qualifying_sequence_edges']}",
        f"- undownloaded-query raw/qualifying rows: {cl25['mmseqs_search']['undownloaded_query_raw_rows']}/"
        f"{cl25['mmseqs_search']['undownloaded_query_qualifying_rows']}; unique edges "
        f"{cl25['mmseqs_search']['undownloaded_query_unique_qualifying_edges']}",
        f"- target-tag qualifying rows: `{json.dumps(cl25['mmseqs_search']['undownloaded_query_qualifying_rows_by_target_tag'], sort_keys=True)}`",
        f"- **novel independent entry clusters (all undownloaded): {primary['novel_independent_entry_clusters']}**; "
        f"total candidate entry clusters {primary['total_candidate_entry_clusters']}; "
        f"reference-linked {primary['reference_linked_entry_clusters']}",
        f"- novel entries {primary['novel_entry_count']} (prefilter-366 entries "
        f"{primary['novel_prefilter_366_entry_count']}; nonprefilter entries "
        f"{primary['novel_nonprefilter_10980_entry_count']})",
        f"- **novel clusters with prefilter-366: {primary['novel_clusters_with_prefilter_366']}**; "
        f"only nonprefilter: {primary['novel_clusters_only_nonprefilter_10980']}; "
        f"both: {primary['novel_clusters_with_both_prefilter_and_nonprefilter'] if 'novel_clusters_with_both_prefilter_and_nonprefilter' in primary else primary['novel_clusters_with_both_prefilter_366_and_nonprefilter']}",
        f"- prefilter-366 entries in novel clusters: {primary['prefilter_366_entries_in_novel_clusters']}; "
        f"in reference-linked clusters: {primary['prefilter_366_entries_in_reference_linked_clusters']}",
        f"- reference-linked clusters by source: `{json.dumps(primary['reference_linked_clusters_by_reference_source'], sort_keys=True)}`",
        f"- selected-2800 comparison: `{json.dumps({k: v for k, v in selc.items() if k != 'overlap_details'}, sort_keys=True)}`",
        "",
        "Top novel clusters:",
        "```json",
        json.dumps(primary["top_20_novel_clusters"][:10], indent=2),
        "```",
        "",
        "## 3. Cluster-first representative selection + bounded downloads",
        "",
        f"- eligible novel clusters (with prefilter-366 entries): **{sel['eligible_novel_clusters_total']}**; "
        f"covered **{sel['eligible_novel_clusters_covered']}**; uncovered {sel['eligible_novel_clusters_uncovered']}",
        f"- selected representatives: **{sel['selected_count']}** (primary {sel['primary_selected_count']}, "
        f"secondary {sel['secondary_selected_count']}); ineligible novel clusters {sel['ineligible_novel_clusters_total']}",
        f"- selection rule: {sel['selection_rule']}",
        f"- downloads: selected {dl['selected_count']}, attempted new {dl['attempted_new_count']}, "
        f"**ok {dl['ok_count']}**, failed {dl['failed_count']}, bytes {dl['total_bytes']} "
        f"({dl['total_bytes_gib']} GiB), within budget {dl['within_download_budget']}",
        f"- downloaded PDB IDs: `{', '.join(sel['selected_pdb_ids'])}`",
        "",
        "## 4. Structural filter + PoseBusters 0.3.1 + LIT/leakage realized net clusters",
        "",
        f"- structural checked {pb['n_downloaded_representatives_checked']}: pass **{pb['structural_pass_count']}**, "
        f"reject {pb['structural_reject_count']} `{json.dumps(pb['structural_reject_reason_counts'], sort_keys=True)}`",
        f"- PoseBusters `{pb['posebusters_version']}` checked {pb['posebusters_checked_count']}: "
        f"pass **{pb['posebusters_pass_count']}**, statuses `{json.dumps(pb['posebusters_status_counts'], sort_keys=True)}`; "
        f"per-check failures `{json.dumps(pb['per_check_failure_breakdown']['combined_failed_check_counts'], sort_keys=True)}`",
        f"- PB-pass reps: `{', '.join(pb['posebusters_pass_pdb_ids'])}`; distinct novel clusters among PB pass "
        f"**{leak['distinct_novel_clusters_among_pb_pass']}**",
        f"- leakage: PDB overlap {leak['pdb_id_overlap_count']}; exact ligand {leak['exact_ligand_overlap_count']}; "
        f"Tanimoto>=0.85 {leak['tanimoto_ge_0.85_count']}; site default {leak['site_default_rejected_count']}/short "
        f"{leak['site_short_rejected_count']}; full local {leak['full_chain_local_rejected_count']}/short "
        f"{leak['full_chain_short_rejected_count']}/span {leak['full_chain_span_rejected_count']}/global "
        f"{leak['global_pairwise_rejected_count']}",
        f"- LIT-PCBA full scan: `{json.dumps(rep_lit_summary(evidence), sort_keys=True)}`",
        f"- binding-site status: `{leak['binding_site_3d_verification_status']}` "
        f"(true crystal {leak['binding_site_3d_verification']['true_crystal_3d_site_reference_sequences']} vs "
        f"fallback {leak['binding_site_3d_verification']['full_chain_fallback_reference_sequences']} "
        f"`{leak['binding_site_3d_verification']['full_chain_fallback_verification_status']}`)",
        "",
        "Realized net independent clusters vs five protected baselines:",
        "| baseline | base clean | base clusters | rescued clean | new clusters | delivered clean | delivered clusters | deficit to 150 | verdict |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for key in _BASELINE_KEYS:
        row = leak["realized_net_clusters_by_baseline"][key]
        lines.append(
            f"| `{row['baseline_label']}` | {row['baseline_clean_count']} | "
            f"{row['baseline_canonical_cluster_count']} | {row['rescued_post_lit_clean_count']} | "
            f"{row['new_independent_clusters_added']} | {row['delivered_total_clean_candidates']} | "
            f"{row['delivered_total_independent_clusters']} | {row['cluster_deficit_to_150']} | "
            f"`{row['verdict']}` |"
        )
    lines.extend(
        [
            "",
            f"- overall verdict: **`{leak['overall_verdict']}`**; exact deficits "
            f"`{json.dumps(leak['exact_deficits_by_baseline'], sort_keys=True)}`",
            "",
            "## 5. Separate 2024+ temporal cutoff sensitivity (metadata+sequence ONLY)",
            "",
            "- **label:** `PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY`; applied_to_stage1=false; "
            "frozen cutoff 2025-01-01 unchanged; mmCIF downloads=0; PB/leakage NOT RUN.",
            f"- search query SHA-256: `{m24['search_api']['query_sha256']}`; total_count "
            f"**{m24['search_api']['total_count']}**; unique IDs {m24['search_api']['n_unique_ids']}; "
            f"metadata missing {m24['counts']['missing_entries_metadata_count']}; required-field missing "
            f"{m24['counts']['missing_required_metadata_field_entries']}",
            f"- counts: `{json.dumps(m24['counts'], sort_keys=True)}`",
            f"- clustering: `{json.dumps({k: v for k, v in c24['cluster_analysis'].items() if k not in ('novel_2024_prefilter_passing_clusters','top_20_novel_2024_clusters')}, sort_keys=True)}`",
            f"- 2024 MMseqs2: `{json.dumps({k: v for k, v in c24['mmseqs_search'].items() if k != 'command'}, sort_keys=True)}`",
            "",
            "## 6. Day-0 vs strict proposed-v2 target and go/no-go roadmap",
            "",
            "```json",
            json.dumps(road, indent=2),
            "```",
            "",
            "## 7. Input hashes / zero-run provenance / resources",
            "",
            f"- raw inputs unchanged during run: **{evidence['raw_inputs_unchanged_during_run']}**; "
            f"Stage-1.1 recorded hash matches: **{evidence['raw_inputs_match_stage1_1_recorded_hashes']['all_match']}** "
            f"({evidence['raw_inputs_match_stage1_1_recorded_hashes']['checked_files']} files)",
            f"- zero-run guard verified: **{evidence['zero_run_audit']['runs_verified']}**; "
            f"audited actions {evidence['zero_run_audit']['audited_action_count']}; "
            f"forbidden records {len(evidence['zero_run_audit']['forbidden_action_records'])}; gpu_jobs 0",
            f"- environment: `{json.dumps(evidence['environment'], sort_keys=True)}`",
            f"- resources: `{json.dumps(evidence['resources'], sort_keys=True)}`",
            "",
            "## Limitations / unknowns",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in evidence["limitations"])
    lines.append("")
    return "\n".join(lines)


def rep_lit_summary(evidence: Mapping[str, Any]) -> dict[str, Any]:
    lit = evidence.get("rep_lit_scan", {})
    return {
        "summary": lit.get("summary"),
        "declared_total_rows": lit.get("declared_total_rows"),
        "row_count_matches_declared_total": lit.get(
            "row_count_matches_declared_total"
        ),
        "output_sha256": lit.get("output_sha256"),
    }


def write_stage1_4_evidence(
    evidence: Mapping[str, Any],
    json_path: str | Path = EVIDENCE_JSON_PATH,
    md_path: str | Path = EVIDENCE_MD_PATH,
) -> dict[str, Any]:
    json_path = Path(json_path)
    md_path = Path(md_path)
    json_text = json.dumps(evidence, indent=2) + "\n"
    md_text = render_stage1_4_markdown(evidence)
    if len(json_text.encode("utf-8")) >= MAX_EVIDENCE_BYTES:
        raise RuntimeError("Stage-1.4 evidence JSON would exceed 2 MiB")
    if len(md_text.encode("utf-8")) >= MAX_EVIDENCE_BYTES:
        raise RuntimeError("Stage-1.4 evidence Markdown would exceed 2 MiB")
    for path, text in ((json_path, json_text), (md_path, md_text)):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    return {
        "json_path": str(json_path),
        "json_sha256": _sha256_file(json_path),
        "json_bytes": json_path.stat().st_size,
        "md_path": str(md_path),
        "md_sha256": _sha256_file(md_path),
        "md_bytes": md_path.stat().st_size,
    }


def assemble_evidence_from_cache(
    *,
    analysis_dir: str | Path = ANALYSIS_DIR,
    worker_code_commit_sha: str = "",
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    """Load persistent Stage-1.4 caches and assemble/write final evidence."""
    analysis_dir = Path(analysis_dir)
    action_path = analysis_dir / "stage14_action_log.json"
    action_records = (
        list(_read_json(action_path)) if action_path.is_file() else []
    )
    action_records.append(
        _action(
            "assemble_stage1_4_evidence_from_cache",
            detail={"analysis_dir": str(analysis_dir)},
        )
    )
    evidence = assemble_stage1_4_evidence(
        worker_code_commit_sha=worker_code_commit_sha,
        generated_at_utc=generated_at_utc,
        action_records=action_records,
        analysis_dir=analysis_dir,
    )
    written = write_stage1_4_evidence(evidence)
    return {"evidence": evidence, "written": written}
