"""Step 11 Stage 2.0 W1 multi-year Sealed-R5 Protocol v2 feasibility audit.

Metadata + sequence + ligand-prefilter ONLY feasibility audit covering the
2025/2024 frozen caches and freshly fetched 2023/2022 RCSB metadata.  No
mmCIF downloads, no docking, no model training/inference, no RMSD evaluation,
no GPU, no torch, no locked_v1 creation, no vault sealing, and no writes to
the frozen Stage-1.4/Stage-1.5 caches.

All raw RCSB pages, FASTAs, MMseqs2 TSVs and large intermediates live only
under ``PERSIST_ROOT`` (outside git); the committed evidence JSON stays well
below 2 MiB.
"""

from __future__ import annotations

import collections
import concurrent.futures
import datetime
import hashlib
import importlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Collection, Iterable, Mapping, Sequence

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
        if module is not None and hasattr(module, "_core"):
            return module
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    return importlib.import_module("step11_g6_sealed_r5_pipeline")


def _load_stage1_4():
    for name in (
        "step11_stage1_4_g6_diversity_audit",
        f"{__package__}.step11_stage1_4_g6_diversity_audit"
        if __package__
        else "",
    ):
        if not name:
            continue
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "_prefilter_ligand_ok"):
            return module
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    return importlib.import_module("step11_stage1_4_g6_diversity_audit")


SCHEMA_ID = "betelgeuze.step11_stage2_w1_protocol_v2_feasibility/1.0.0"
STAGE = "STEP11_STAGE2_PROTOCOL_V2_FEASIBILITY_AUDIT"
WORKER = "W1"
VERSION = "v0.13.0-beta"
BASE_COMMIT = "c4e2d263c9d88db1d0509fb85e7424ba37f46f72"
BRANCH = "feat/step11-s2-w1-multiyear-feasibility"
LABEL = "PROPOSED_V2_MULTIYEAR_FEASIBILITY_ONLY"
CACHE_SCHEMA_VERSION = "v2_provenance_bound"

MAX_HTTP_WORKERS = 2
MAX_MMSEQS_THREADS = 2
MAX_CPU_THREADS = 5
HTTP_TIMEOUT_SEC = 90
HTTP_MAX_RETRIES = 6
GRAPHQL_BATCH_SIZE = 100
MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
SEARCH_API_URL = "https://search.rcsb.org/rcsbsearch/v2/query"
GRAPHQL_URL = "https://data.rcsb.org/graphql"

TARGET_INDEPENDENT_CLUSTERS = 150
HARD_MIN_INDEPENDENT_CLUSTERS = 100
HARD_MIN_SAFETY_MARGIN = 0.20
YEAR_RANGE = (2021, 2022, 2023, 2024, 2025, 2026)
CALENDAR_YEAR_RANGE = (2021, 2022, 2023, 2024, 2025)
SNAPSHOT_YEARS = (2025, 2026)
CALENDAR_WINDOW_ORDER = (
    "2025_calendar_only",
    "2024_2025_calendar",
    "2023_2025_calendar",
    "2022_2025_calendar",
    "2021_2025_calendar",
)
SNAPSHOT_WINDOW_ORDER = (
    "2026_snapshot_only",
    "2025_2026_snapshot",
    "2024_2026_snapshot",
    "2023_2026_snapshot",
    "2022_2026_snapshot",
    "2021_2026_snapshot",
)
WINDOW_ORDER = CALENDAR_WINDOW_ORDER + SNAPSHOT_WINDOW_ORDER
WINDOW_YEARS = {
    # True calendar-bounded windows: 2026 entries are excluded.
    "2025_calendar_only": (2025,),
    "2024_2025_calendar": (2024, 2025),
    "2023_2025_calendar": (2023, 2024, 2025),
    "2022_2025_calendar": (2022, 2023, 2024, 2025),
    "2021_2025_calendar": (2021, 2022, 2023, 2024, 2025),
    # Snapshot-inclusive windows: include the partial 2026 snapshot cache.
    "2026_snapshot_only": (2026,),
    "2025_2026_snapshot": (2025, 2026),
    "2024_2026_snapshot": (2024, 2025, 2026),
    "2023_2026_snapshot": (2023, 2024, 2025, 2026),
    "2022_2026_snapshot": (2022, 2023, 2024, 2025, 2026),
    "2021_2026_snapshot": (2021, 2022, 2023, 2024, 2025, 2026),
}
WINDOW_CUTOFF_LABEL = {
    "2025_calendar_only": "2025-01-01T00:00:00Z",
    "2024_2025_calendar": "2024-01-01T00:00:00Z",
    "2023_2025_calendar": "2023-01-01T00:00:00Z",
    "2022_2025_calendar": "2022-01-01T00:00:00Z",
    "2021_2025_calendar": "2021-01-01T00:00:00Z",
    "2026_snapshot_only": "2026-01-01T00:00:00Z",
    "2025_2026_snapshot": "2025-01-01T00:00:00Z",
    "2024_2026_snapshot": "2024-01-01T00:00:00Z",
    "2023_2026_snapshot": "2023-01-01T00:00:00Z",
    "2022_2026_snapshot": "2022-01-01T00:00:00Z",
    "2021_2026_snapshot": "2021-01-01T00:00:00Z",
}
WINDOW_KIND = {
    **{window: "calendar_bounded" for window in CALENDAR_WINDOW_ORDER},
    **{window: "snapshot_inclusive" for window in SNAPSHOT_WINDOW_ORDER},
}
CALENDAR_WINDOW_BY_START_YEAR = {
    2025: "2025_calendar_only",
    2024: "2024_2025_calendar",
    2023: "2023_2025_calendar",
    2022: "2022_2025_calendar",
    2021: "2021_2025_calendar",
}
SNAPSHOT_WINDOW_BY_START_YEAR = {
    2026: "2026_snapshot_only",
    2025: "2025_2026_snapshot",
    2024: "2024_2026_snapshot",
    2023: "2023_2026_snapshot",
    2022: "2022_2026_snapshot",
    2021: "2021_2026_snapshot",
}
CALENDAR_WINDOW_END = "2025-12-31T23:59:59Z"
RHOS = (0.0, 0.25, 0.50, 0.75, 1.0)
YIELD_SCENARIOS = ("conservative", "empirical_median", "optimistic")
TAIL_THRESHOLDS = (100, 120, 150)
CUTOFF_2025 = "2025-01-01T00:00:00Z"
YEAR_WINDOWS = {
    2025: {"from": CUTOFF_2025, "to": None},
    2024: {"from": "2024-01-01T00:00:00Z", "to": "2024-12-31T23:59:59Z"},
    2023: {"from": "2023-01-01T00:00:00Z", "to": "2023-12-31T23:59:59Z"},
    2022: {"from": "2022-01-01T00:00:00Z", "to": "2022-12-31T23:59:59Z"},
    2021: {"from": "2021-01-01T00:00:00Z", "to": "2021-12-31T23:59:59Z"},
}
FETCH_YEARS = (2023, 2022, 2021)
REQUIRED_FETCH_YEARS = (2023, 2022)
EXTENSION_FETCH_YEARS = (2021,)

RULE_SPAN_B = "span_b"
RULE_SPAN_A = "span_a"
RULE_LOCAL = "local_strict"
RULE_ORDER = (RULE_SPAN_B, RULE_SPAN_A, RULE_LOCAL)
RULE_DEFINITIONS = {
    RULE_SPAN_B: (
        "fident >= 0.30 and min(query_span_coverage, target_span_coverage) "
        ">= 0.80 (core.is_full_chain_hit; primary span benchmark)"
    ),
    RULE_SPAN_A: (
        "fident >= 0.30 and max(query_span_coverage, target_span_coverage) "
        ">= 0.80"
    ),
    RULE_LOCAL: (
        "fident >= 0.30 regardless of span coverage (conservative lower "
        "bound)"
    ),
}
SCOPE_ORDER = ("strict_current_g4_scope", "verified_g4_scope")

SPAN_COLUMNS = (
    "query",
    "target",
    "fident",
    "alnlen",
    "qlen",
    "tlen",
    "qstart",
    "qend",
    "tstart",
    "tend",
    "evalue",
    "bits",
)
SPAN_FORMAT_OUTPUT = ",".join(SPAN_COLUMNS)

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

REQUIRED_CLAIM_FLAGS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)
ALL_CLAIM_FLAGS_FALSE = {key: False for key in REQUIRED_CLAIM_FLAGS}
G4_STATUS = "BLOCKED"
G6_STATUS = "BLOCKED"
STAGE2_TRAINING_AUTHORIZED = False

VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")
VAULT_WORK = VAULT_ROOT / "work"
STAGE14_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity"
)
STAGE14_ANALYSIS = STAGE14_ROOT / "analysis"
STAGE15_ANALYSIS = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis"
)
PERSIST_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_protocol_v2/"
    "w1_multiyear"
)
ANALYSIS_DIR = PERSIST_ROOT / "analysis"
WORK_DIR = PERSIST_ROOT / "work"
FASTA_DIR = PERSIST_ROOT / "fasta"

EVIDENCE_JSON_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_w1_protocol_v2_feasibility.json"
)
EVIDENCE_MD_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_w1_protocol_v2_feasibility.md"
)

FROZEN_CACHE_PATHS = {
    "sequence_universe_2025": STAGE14_ANALYSIS / "sequence_universe_2025.json",
    "cluster_2025_analysis": STAGE14_ANALYSIS / "cluster_2025_analysis.json",
    "metadata_2024_sensitivity": (
        STAGE14_ANALYSIS / "metadata_2024_sensitivity.json"
    ),
    "cluster_2024_sensitivity": (
        STAGE14_ANALYSIS / "cluster_2024_sensitivity.json"
    ),
    "protected_reference_sequences": (
        STAGE14_ANALYSIS / "protected_reference_sequences.json"
    ),
    "part_b_g4_scope_sets": STAGE15_ANALYSIS / "part_b_g4_scope_sets.json",
    "part_b_unified_analysis": (
        STAGE15_ANALYSIS / "part_b_unified_analysis.json"
    ),
}
SUPPLEMENTARY_FROZEN_CACHE_PATHS = {
    "prefilter_passing2": VAULT_WORK / "prefilter_passing2.json",
    "graphql_raw_2025": VAULT_WORK / "graphql_raw.json",
    "vault_ref_full_fasta": VAULT_WORK / "ref_full.fasta",
    "vault_ref_full_map": VAULT_WORK / "ref_full_map.json",
    "vault_ref_ligands": VAULT_WORK / "ref_ligands.json",
    "vault_prior_cohorts": VAULT_WORK / "prior_cohorts.json",
    "stage15_unified_pool": STAGE15_ANALYSIS / "part_b_unified_pool.json",
    "stage15_unified_full_local_tsv": (
        Path(
            "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/work/"
            "unified_full_local.tsv"
        )
    ),
    "representative_selection": (
        STAGE14_ANALYSIS / "representative_selection.json"
    ),
    "protected_full_targets_fasta": (
        STAGE14_ANALYSIS / "protected_full_targets.fasta"
    ),
}
REPO_EVIDENCE_PATHS = {
    "stage1_1_repro_audit": (
        _REPO_ROOT
        / "benchmarks/docking_search_v2/evidence/"
        "step11_stage1_1_w3_g6_repro_audit.json"
    ),
    "stage1_3_g6_313_feasibility": (
        _REPO_ROOT
        / "benchmarks/docking_search_v2/evidence/"
        "step11_stage1_3_w3_g6_313_feasibility.json"
    ),
    "stage1_4_g6_diversity_audit": (
        _REPO_ROOT
        / "benchmarks/docking_search_v2/evidence/"
        "step11_stage1_4_w3_g6_diversity_audit.json"
    ),
    "stage1_5_train_purge_g6_union": (
        _REPO_ROOT
        / "benchmarks/docking_search_v2/evidence/"
        "step11_stage1_5_w3_train_purge_g6_union.json"
    ),
}


# ---------------------------------------------------------------------------
# Basic hashing / IO / guards
# ---------------------------------------------------------------------------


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


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_SHA256_TEXT = sha256_text


def canonical_json_text(obj: Any) -> str:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json_atomic(path: str | Path, payload: Any) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return _sha256_file(path) or ""


def _write_bytes_atomic(path: str | Path, data: bytes) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return _sha256_bytes(data)


def _action(kind: str, detail: Any = None) -> dict[str, Any]:
    base = _load_base()
    return base.make_action_record(kind, detail=detail)


class CacheProvenanceError(RuntimeError):
    """Raised when a provenance-bound cache does not match its inputs."""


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
    if dict(ALL_CLAIM_FLAGS_FALSE) != {
        key: False for key in REQUIRED_CLAIM_FLAGS
    }:
        raise RuntimeError("claim flags not all false")
    if G4_STATUS != "BLOCKED" or G6_STATUS != "BLOCKED":
        raise RuntimeError("G4/G6 status not BLOCKED")
    if STAGE2_TRAINING_AUTHORIZED is not False:
        raise RuntimeError("stage2_training_authorized not false")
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
        "zero_torch_runtime": _torch_not_imported(),
        "audited_action_count": audit["audited_action_count"],
        "action_kind_counts": audit["action_kind_counts"],
        "forbidden_action_records": audit["forbidden_action_records"],
        "provenance": audit["provenance"],
        "claim_flags": dict(ALL_CLAIM_FLAGS_FALSE),
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
    }


def _torch_not_imported() -> bool:
    loaded = sys.modules.get("torch")
    return loaded is None


# ---------------------------------------------------------------------------
# Polite HTTP helpers (<=2 workers, retry/backoff on 408/429/5xx)
# ---------------------------------------------------------------------------


def http_post_json(
    url: str,
    payload: Mapping[str, Any],
    *,
    timeout: int = HTTP_TIMEOUT_SEC,
    max_retries: int = HTTP_MAX_RETRIES,
    user_agent: str = "step11-stage2-w1-multiyear-feasibility/1.0",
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
                headers={
                    "Accept": "application/json",
                    "User-Agent": user_agent,
                },
            )
            if response.status_code == 200:
                content = response.content
                try:
                    parsed = json.loads(content.decode("utf-8"))
                except Exception as exc:
                    raise RuntimeError(
                        f"invalid JSON response: {exc}"
                    ) from exc
                return {
                    "status_code": int(response.status_code),
                    "content_bytes": content,
                    "content_sha256": _sha256_bytes(content),
                    "json": parsed,
                    "attempts": attempt,
                    "elapsed_sec": round(time.time() - t0, 3),
                }
            last_error = f"HTTP {response.status_code}: {response.text[:300]}"
            if response.status_code not in (
                408,
                429,
                500,
                502,
                503,
                504,
            ):
                raise RuntimeError(last_error)
        except RuntimeError:
            raise
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
        if attempt >= max_retries:
            break
        sleep_time = min(
            30.0, 1.0 * (2 ** (attempt - 1)) + random.random() * 0.25
        )
        time.sleep(sleep_time)
    raise RuntimeError(
        f"HTTP request failed after {max_retries} attempts: {last_error}"
    )


def query_payload_for_year(year: int) -> dict[str, Any]:
    window = YEAR_WINDOWS[int(year)]
    nodes = []
    if window.get("from"):
        nodes.append(
            {
                "type": "terminal",
                "service": "text",
                "parameters": {
                    "attribute": "rcsb_accession_info.initial_release_date",
                    "operator": "greater_or_equal",
                    "value": window["from"],
                },
            }
        )
    if window.get("to"):
        nodes.append(
            {
                "type": "terminal",
                "service": "text",
                "parameters": {
                    "attribute": "rcsb_accession_info.initial_release_date",
                    "operator": "less_or_equal",
                    "value": window["to"],
                },
            }
        )
    nodes.extend(
        [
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
        ]
    )
    return {
        "query": {
            "type": "group",
            "logical_operator": "and",
            "nodes": nodes,
        },
        "return_type": "entry",
        "request_options": {
            "paginate": {"start": 0, "rows": 10000},
            "results_content_type": ["experimental"],
        },
    }


def search_payload_canonical_sha256(payload: Mapping[str, Any]) -> str:
    return sha256_text(canonical_json_text(payload))


def build_search_cache_key(payload: Mapping[str, Any]) -> str:
    return sha256_text(
        canonical_json_text(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "search_url": SEARCH_API_URL,
                "binding_query_sha256": search_payload_canonical_sha256(
                    payload
                ),
            }
        )
    )


def build_graphql_provenance(
    binding_query_sha256: str,
    fields: str,
    ids: Sequence[str],
    batch_size: int,
) -> dict[str, Any]:
    ordered_ids = sorted({str(pid) for pid in ids})
    fields_sha = sha256_text(fields)
    ids_sha = sha256_text(canonical_json_text(ordered_ids))
    key_payload = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "graphql_url": GRAPHQL_URL,
        "binding_query_sha256": binding_query_sha256,
        "fields_sha256": fields_sha,
        "ids_sha256": ids_sha,
        "batch_size": int(batch_size),
    }
    return {
        "schema_version": CACHE_SCHEMA_VERSION,
        "graphql_url": GRAPHQL_URL,
        "binding_query_sha256": str(binding_query_sha256),
        "fields_sha256": fields_sha,
        "ids_sha256": ids_sha,
        "batch_size": int(batch_size),
        "n_ids_requested": len(ordered_ids),
        "cache_key": sha256_text(canonical_json_text(key_payload)),
    }


# ---------------------------------------------------------------------------
# RCSB Search API v2 with verified cache
# ---------------------------------------------------------------------------


def _search_manifest_valid(
    search_dir: Path, payload: Mapping[str, Any]
) -> dict[str, Any] | None:
    manifest_path = search_dir / "search_manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = _read_json(manifest_path)
    except Exception:
        return None
    expected_key = build_search_cache_key(payload)
    if manifest.get("schema_version") != CACHE_SCHEMA_VERSION:
        return None
    if manifest.get("cache_key") != expected_key:
        return None
    if manifest.get("binding_query_sha256") != (
        search_payload_canonical_sha256(payload)
    ):
        return None
    if manifest.get("query_payload") != json.loads(json.dumps(payload)):
        return None
    pages = manifest.get("response_pages") or []
    if not pages:
        return None
    all_ids: list[str] = []
    for page in pages:
        raw_path = Path(str(page.get("raw_path") or ""))
        if not raw_path.is_absolute() or raw_path.parent.resolve() != (
            search_dir.resolve()
        ):
            return None
        if not raw_path.is_file():
            return None
        if _sha256_file(raw_path) != page.get("sha256"):
            return None
        raw = _read_json(raw_path)
        ids = [
            str(item.get("identifier"))
            for item in (raw.get("result_set") or [])
            if item.get("identifier")
        ]
        if len(ids) != int(page.get("n_ids") or -1):
            return None
        all_ids.extend(ids)
    if sorted(set(all_ids)) != sorted(manifest.get("ids") or []):
        return None
    total_count = manifest.get("total_count")
    if total_count is None or len(all_ids) < int(total_count):
        return None
    manifest["manifest_path"] = str(manifest_path)
    manifest["manifest_sha256"] = _sha256_file(manifest_path)
    return manifest


def fetch_rcsb_search_ids(
    payload: Mapping[str, Any],
    *,
    search_dir: str | Path,
    label: str,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fetch RCSB Search API v2 IDs using a provenance-bound cache."""
    search_dir = Path(search_dir)
    search_dir.mkdir(parents=True, exist_ok=True)
    cached = _search_manifest_valid(search_dir, payload)
    if cached is not None:
        cached["cache_reused"] = True
        return cached
    active_payload = json.loads(json.dumps(payload))
    active_payload.setdefault("return_type", "entry")
    active_payload.setdefault("request_options", {})
    active_payload["request_options"].setdefault("paginate", {})
    active_payload["request_options"]["paginate"]["rows"] = 10000
    all_ids: list[str] = []
    response_pages: list[dict[str, Any]] = []
    total_count = None
    start = 0
    page_index = 0
    while True:
        active_payload["request_options"]["paginate"]["start"] = start
        result = http_post_json(SEARCH_API_URL, active_payload)
        raw_path = search_dir / f"search_{label}_page_{page_index:02d}.json"
        _write_bytes_atomic(raw_path, result["content_bytes"])
        data = result["json"]
        if total_count is None:
            total_count = int(data.get("total_count") or 0)
        ids = [
            str(item.get("identifier"))
            for item in (data.get("result_set") or [])
            if item.get("identifier")
        ]
        all_ids.extend(ids)
        response_pages.append(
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
    unique_ids = sorted(set(all_ids))
    query_json_path = search_dir / "search_query.json"
    query_json_path.write_text(
        json.dumps(active_payload, indent=2) + "\n", encoding="utf-8"
    )
    manifest = {
        "schema_id": f"{SCHEMA_ID}/search_api",
        "schema_version": CACHE_SCHEMA_VERSION,
        "label": label,
        "search_url": SEARCH_API_URL,
        "cache_key": build_search_cache_key(payload),
        "binding_query_sha256": search_payload_canonical_sha256(payload),
        "query_payload": payload,
        "query_json_path": str(query_json_path),
        "query_json_sha256": _sha256_file(query_json_path),
        "total_count": total_count,
        "n_ids_returned": len(all_ids),
        "n_unique_ids": len(unique_ids),
        "ids": unique_ids,
        "response_pages": response_pages,
        "license": "RCSB PDB data CC0 1.0",
    }
    manifest_path = search_dir / "search_manifest.json"
    _write_json_atomic(manifest_path, manifest)
    manifest["manifest_path"] = str(manifest_path)
    manifest["manifest_sha256"] = _sha256_file(manifest_path)
    manifest["cache_reused"] = False
    if action_log is not None:
        action_log.append(
            _action(
                "search_rcsb_ids",
                detail={
                    "label": label,
                    "total_count": total_count,
                    "n_unique_ids": len(unique_ids),
                    "cache_key": manifest["cache_key"],
                },
            )
        )
    return manifest


# ---------------------------------------------------------------------------
# GraphQL metadata fetch with provenance-bound cache
# ---------------------------------------------------------------------------


def graphql_batch_query(ids: Sequence[str], fields: str) -> str:
    parts = []
    for index, pdb_id in enumerate(ids):
        safe_id = str(pdb_id).replace('"', "")
        parts.append(f'e{index}: entry(entry_id: "{safe_id}") {{{fields}}}')
    return "{" + " ".join(parts) + "}"


def _graphql_cache_dir(base_dir: Path, cache_key: str) -> Path:
    return base_dir / f"graphql_{cache_key[:24]}"


def validate_graphql_cache(
    page_dir: str | Path, provenance: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Return loaded entries+manifest iff cache matches provenance exactly."""
    page_dir = Path(page_dir)
    manifest_path = page_dir / "pages_manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = _read_json(manifest_path)
    except Exception:
        return None
    for key in (
        "schema_version",
        "graphql_url",
        "binding_query_sha256",
        "fields_sha256",
        "ids_sha256",
        "batch_size",
        "cache_key",
        "n_ids_requested",
    ):
        if manifest.get(key) != provenance.get(key):
            return None
    if sha256_text(str(manifest.get("fields") or "")) != provenance.get(
        "fields_sha256"
    ):
        return None
    pages = manifest.get("pages") or []
    ordered_ids = _ordered_ids_from_cache_manifest(manifest, pages)
    if ordered_ids is None:
        return None
    if sha256_text(canonical_json_text(ordered_ids)) != provenance.get(
        "ids_sha256"
    ):
        return None
    entries: dict[str, dict[str, Any]] = {}
    null_ids: list[str] = []
    for page in pages:
        raw_path = Path(str(page.get("raw_path") or ""))
        if not raw_path.is_absolute() or raw_path.parent.resolve() != (
            page_dir.resolve()
        ):
            return None
        if not raw_path.is_file():
            return None
        if _sha256_file(raw_path) != page.get("sha256"):
            return None
        response = _read_json(raw_path)
        data = response.get("data") or {}
        ids = list(page.get("ids") or [])
        if len(ids) != int(page.get("n_ids") or -1):
            return None
        for index, pdb_id in enumerate(ids):
            entry = data.get(f"e{index}")
            if entry is None:
                null_ids.append(str(pdb_id))
            else:
                entries[str(pdb_id)] = entry
    if sorted(null_ids) != sorted(manifest.get("null_entry_ids") or []):
        return None
    if sorted(entries) != sorted(
        pdb_id for pdb_id in ordered_ids if pdb_id not in set(null_ids)
    ):
        return None
    manifest["manifest_path"] = str(manifest_path)
    manifest["manifest_sha256"] = _sha256_file(manifest_path)
    return {"manifest": manifest, "entries": entries}


def _ordered_ids_from_cache_manifest(
    manifest: Mapping[str, Any], pages: Sequence[Mapping[str, Any]]
) -> list[str] | None:
    ordered_ids: list[str] = []
    for page in pages:
        ids = [str(x) for x in (page.get("ids") or [])]
        if len(ids) != int(page.get("n_ids") or -1):
            return None
        ordered_ids.extend(ids)
    if len(ordered_ids) != int(manifest.get("n_ids_requested") or -1):
        return None
    if len(set(ordered_ids)) != len(ordered_ids):
        return None
    if sha256_text(canonical_json_text(sorted(ordered_ids))) != sha256_text(
        canonical_json_text(sorted(set(ordered_ids)))
    ):
        return None
    return ordered_ids


def fetch_graphql_pages_verified(
    ids: Sequence[str],
    *,
    fields: str,
    base_dir: str | Path,
    binding_query_sha256: str,
    batch_size: int = GRAPHQL_BATCH_SIZE,
    label: str,
    max_workers: int = MAX_HTTP_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fetch GraphQL entry pages with provenance-bound verified cache."""
    base_dir = Path(base_dir)
    ordered_ids = sorted({str(pid) for pid in ids})
    if not ordered_ids:
        raise ValueError("graphql_fetch_empty_ids")
    if batch_size not in (50, 100):
        raise ValueError(f"unsupported batch_size={batch_size}")
    provenance = build_graphql_provenance(
        binding_query_sha256, fields, ordered_ids, batch_size
    )
    page_dir = _graphql_cache_dir(base_dir, provenance["cache_key"])
    cached = validate_graphql_cache(page_dir, provenance)
    if cached is not None:
        manifest = cached["manifest"]
        manifest["cache_reused"] = True
        return {
            "manifest": manifest,
            "entries": cached["entries"],
            "provenance": provenance,
            "page_dir": str(page_dir),
            "cache_reused": True,
        }
    page_dir.mkdir(parents=True, exist_ok=True)
    chunks = [
        ordered_ids[i : i + batch_size]
        for i in range(0, len(ordered_ids), batch_size)
    ]
    workers = max(1, min(int(max_workers), MAX_HTTP_WORKERS))

    def _fetch_one(page_index: int) -> dict[str, Any]:
        chunk = chunks[page_index]
        query = graphql_batch_query(chunk, fields)
        result = http_post_json(GRAPHQL_URL, {"query": query})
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
                if len(page_results) % 10 == 0:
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
        _write_bytes_atomic(raw_path, result["content_bytes"])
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
        "schema_id": f"{SCHEMA_ID}/graphql_pages",
        "label": label,
        "schema_version": provenance["schema_version"],
        "graphql_url": provenance["graphql_url"],
        "binding_query_sha256": provenance["binding_query_sha256"],
        "fields_sha256": provenance["fields_sha256"],
        "ids_sha256": provenance["ids_sha256"],
        "batch_size": provenance["batch_size"],
        "cache_key": provenance["cache_key"],
        "n_ids_requested": len(ordered_ids),
        "n_pages": len(manifest_pages),
        "total_response_bytes": total_bytes,
        "null_entry_ids": sorted(null_ids),
        "missing_alias_pages": missing_alias_pages,
        "fields": fields,
        "pages": manifest_pages,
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
                    "cache_key": manifest["cache_key"],
                },
            )
        )
    validated = validate_graphql_cache(page_dir, provenance)
    if validated is None:
        raise CacheProvenanceError("fresh graphql cache failed validation")
    manifest = validated["manifest"]
    manifest["cache_reused"] = False
    return {
        "manifest": manifest,
        "entries": validated["entries"],
        "provenance": provenance,
        "page_dir": str(page_dir),
        "cache_reused": False,
    }


# ---------------------------------------------------------------------------
# Frozen Stage-1 prefilter (exact same ligand rules, zero weakening)
# ---------------------------------------------------------------------------


def _gate_rfree_resolution_window(
    entry: Mapping[str, Any], window_from: str, window_to: str | None
) -> dict[str, Any]:
    refine = entry.get("refine") or [{}]
    rfree_raw = (
        refine[0].get("ls_R_factor_R_free")
        if refine and isinstance(refine[0], Mapping)
        else None
    )
    try:
        rfree = float(rfree_raw) if rfree_raw is not None else None
    except Exception:
        rfree = None
    info = entry.get("rcsb_entry_info") or {}
    res_raw = info.get("resolution_combined")
    try:
        resolution = (
            float(res_raw[0])
            if isinstance(res_raw, list) and res_raw
            else None
        )
    except Exception:
        resolution = None
    release = str(
        (entry.get("rcsb_accession_info") or {}).get("initial_release_date")
        or ""
    )
    reject = None
    if rfree is None or rfree > 0.28:
        reject = "rfree_fail"
    elif resolution is None or resolution > 2.5:
        reject = "resolution_fail"
    elif release < window_from or (
        window_to is not None and release > window_to
    ):
        reject = "temporal_fail"
    return {
        "r_free": rfree,
        "resolution": resolution,
        "initial_release_date": release,
        "gate_reject_reason": reject,
    }


def prefilter_entry_for_window(
    pdb_id: str,
    entry: Mapping[str, Any],
    window_from: str,
    window_to: str | None,
) -> dict[str, Any]:
    """Exact frozen Stage-1 ligand prefilter with a configurable date window."""
    gate = _gate_rfree_resolution_window(entry, window_from, window_to)
    result = {
        "pdb_id": pdb_id,
        "initial_release_date": gate["initial_release_date"],
        "resolution": gate["resolution"],
        "r_free": gate["r_free"],
        "passing_ligands": [],
        "reject_reason": None,
        "has_passing_ligand": False,
        "chosen_ligand": None,
    }
    if gate["gate_reject_reason"] is not None:
        result["reject_reason"] = gate["gate_reject_reason"]
        return result
    frozen = _load_stage1_4()
    for entity in entry.get("nonpolymer_entities") or []:
        comp = (
            ((entity.get("nonpolymer_comp") or {}).get("chem_comp")) or {}
        )
        desc = (
            (entity.get("nonpolymer_comp") or {}).get(
                "rcsb_chem_comp_descriptor"
            )
            or {}
        )
        info_lig, reason = frozen._prefilter_ligand_ok(comp, desc)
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


# ---------------------------------------------------------------------------
# FASTA + MMseqs2 provenance-bound execution
# ---------------------------------------------------------------------------


def read_fasta_sequences(path: str | Path) -> dict[str, str]:
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"fasta_missing:{path}")
    records: dict[str, str] = {}
    current: str | None = None
    chunks: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith(">"):
            if current is not None:
                seq = "".join(chunks).strip()
                if not seq:
                    raise ValueError(f"fasta_empty_sequence:{current}")
                if current in records:
                    raise ValueError(f"fasta_duplicate_id:{current}")
                records[current] = seq
            current = line[1:].split()[0]
            if not current:
                raise ValueError("fasta_empty_header")
            chunks = []
        else:
            if current is None:
                raise ValueError("fasta_sequence_before_header")
            chunks.append(line)
    if current is not None:
        seq = "".join(chunks).strip()
        if not seq:
            raise ValueError(f"fasta_empty_sequence:{current}")
        if current in records:
            raise ValueError(f"fasta_duplicate_id:{current}")
        records[current] = seq
    if not records:
        raise ValueError(f"fasta_empty_records:{path}")
    return records


def write_fasta_strict(
    path: str | Path, records: Sequence[tuple[str, str]]
) -> dict[str, Any]:
    if not records:
        raise ValueError("refusing_to_write_empty_fasta")
    path = Path(path)
    seen: set[str] = set()
    lines: list[str] = []
    for identifier, sequence in records:
        ident = str(identifier).strip()
        seq = str(sequence).strip().upper()
        if not ident:
            raise ValueError("empty_fasta_identifier")
        if ident in seen:
            raise ValueError(f"duplicate_fasta_identifier:{ident}")
        if not seq:
            raise ValueError(f"empty_fasta_sequence:{ident}")
        seen.add(ident)
        lines.append(f">{ident}\n{seq}\n")
    return {
        "path": str(path),
        "sha256": _write_bytes_atomic(
            path, "".join(lines).encode("utf-8")
        ),
        "n_records": len(records),
        "bytes": path.stat().st_size,
    }


def assert_fasta_nonempty(path: str | Path) -> int:
    try:
        records = read_fasta_sequences(path)
    except ValueError as exc:
        raise RuntimeError(f"FAIL_CLOSED_FASTA_GUARD:{exc}") from exc
    if not records:
        raise RuntimeError(f"FAIL_CLOSED_FASTA_GUARD:zero_records:{path}")
    return len(records)


def run_mmseqs_easysearch(
    query_fasta: str | Path,
    target_fasta: str | Path,
    output_tsv: str | Path,
    tmp_dir: str | Path,
    *,
    meta_path: str | Path,
    extra_flags: Sequence[str] = (),
    format_output: str = SPAN_FORMAT_OUTPUT,
    threads: int = MAX_MMSEQS_THREADS,
    label: str = "mmseqs",
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run pinned MMseqs2 15-6f452 easy-search with verified cache."""
    base = _load_base()
    query_fasta = Path(query_fasta)
    target_fasta = Path(target_fasta)
    output_tsv = Path(output_tsv)
    tmp_dir = Path(tmp_dir)
    meta_path = Path(meta_path)
    if int(threads) < 1 or int(threads) > MAX_MMSEQS_THREADS:
        raise ValueError(f"threads_out_of_polite_range:{threads}")
    n_query = assert_fasta_nonempty(query_fasta)
    n_target = assert_fasta_nonempty(target_fasta)
    if n_query <= 0 or n_target <= 0:
        raise RuntimeError("FAIL_CLOSED_EMPTY_FASTA")
    binary = Path(base.MMSEQS_BINARY)
    binary_sha = _sha256_file(binary)
    expected_sha = base.MMSEQS_BINARY_SHA256_EXPECTED
    if binary_sha != expected_sha:
        raise RuntimeError(
            f"mmseqs_binary_sha_mismatch:{binary_sha}!={expected_sha}"
        )
    query_sha = _sha256_file(query_fasta)
    target_sha = _sha256_file(target_fasta)
    params = list(base.MMSEQS_EASYSEARCH_SEARCH_FLAGS) + list(extra_flags)
    provenance = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "label": label,
        "mmseqs_release": base.MMSEQS_RELEASE,
        "mmseqs_binary": str(binary),
        "mmseqs_binary_sha256": binary_sha,
        "query_fasta": str(query_fasta),
        "query_fasta_sha256": query_sha,
        "query_seq_count": n_query,
        "target_fasta": str(target_fasta),
        "target_fasta_sha256": target_sha,
        "target_seq_count": n_target,
        "params": params,
        "format_output": format_output,
        "threads": int(threads),
    }
    if meta_path.is_file():
        try:
            cached = _read_json(meta_path)
        except Exception:
            cached = None
        if cached is not None and mmseqs_cache_provenance_matches(
            cached, provenance
        ):
            if (
                output_tsv.is_file()
                and _sha256_file(output_tsv) == cached.get("output_sha256")
            ):
                cached["output_path"] = str(output_tsv)
                cached["cache_reused"] = True
                return cached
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
        str(binary),
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(output_tsv),
        str(tmp_dir),
        *params,
        "--format-output",
        format_output,
        "--threads",
        str(int(threads)),
    ]
    t0 = time.time()
    proc = subprocess.run(
        command, capture_output=True, text=True, check=False, env=env
    )
    elapsed = round(time.time() - t0, 3)
    if proc.returncode != 0 or not output_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 easy-search failed rc={proc.returncode}: "
            f"{proc.stderr[-1200:]}"
        )
    with output_tsv.open("rb") as handle:
        rows = sum(1 for _ in handle)
    result = {
        **provenance,
        "command": command,
        "returncode": int(proc.returncode),
        "elapsed_sec": elapsed,
        "rows": rows,
        "output_path": str(output_tsv),
        "output_sha256": _sha256_file(output_tsv),
        "stderr_tail": proc.stderr[-500:],
        "cache_reused": False,
    }
    _write_json_atomic(meta_path, result)
    if action_log is not None:
        action_log.append(
            _action(
                "run_mmseqs_search",
                detail={
                    "label": label,
                    "n_query": n_query,
                    "n_target": n_target,
                    "rows": rows,
                    "elapsed_sec": elapsed,
                },
            )
        )
    return result


def mmseqs_cache_provenance_matches(
    cached_metadata: Mapping[str, Any],
    expected_provenance: Mapping[str, Any],
) -> bool:
    """Pure provenance check for a cached MMseqs2 search result."""
    required_keys = (
        "schema_version",
        "label",
        "mmseqs_release",
        "mmseqs_binary",
        "mmseqs_binary_sha256",
        "query_fasta",
        "query_fasta_sha256",
        "query_seq_count",
        "target_fasta",
        "target_fasta_sha256",
        "target_seq_count",
        "params",
        "format_output",
        "threads",
    )
    for key in required_keys:
        if cached_metadata.get(key) != expected_provenance.get(key):
            return False
    return True


# ---------------------------------------------------------------------------
# Sequence hit rules, clustering, cumulative windows, yield projection
# ---------------------------------------------------------------------------


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


_ISO_RELEASE_DATE_RE = re.compile(
    r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})"
    r"(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?$"
)
_RELEASE_YEAR_MIN = 1900
_RELEASE_YEAR_MAX = 2100


def extract_release_year_strict(
    initial_release_date: str | None,
    *,
    allowed_years: Collection[int] | None = None,
) -> int:
    """Parse ISO-8601 ``YYYY-MM-DD...`` and return the release year.

    Fails closed (``ValueError``) on missing, malformed, calendar-invalid, or
    out-of-range dates.  When ``allowed_years`` is supplied, the parsed year
    must also belong to that exact collection (fail-closed temporal routing).
    """
    if not isinstance(initial_release_date, str):
        raise ValueError(
            f"missing_or_nonstring_initial_release_date:"
            f"{initial_release_date!r}"
        )
    text = initial_release_date.strip()
    if not text:
        raise ValueError("missing_initial_release_date")
    match = _ISO_RELEASE_DATE_RE.match(text)
    if match is None:
        raise ValueError(f"malformed_initial_release_date:{initial_release_date!r}")
    year = int(match.group("year"))
    month = int(match.group("month"))
    day = int(match.group("day"))
    try:
        datetime.date(year, month, day)
    except ValueError as exc:
        raise ValueError(
            f"invalid_calendar_initial_release_date:{initial_release_date!r}"
        ) from exc
    if year < _RELEASE_YEAR_MIN or year > _RELEASE_YEAR_MAX:
        raise ValueError(f"out_of_range_release_year:{year}")
    if allowed_years is not None:
        allowed = {int(value) for value in allowed_years}
        if year not in allowed:
            raise ValueError(
                f"release_year_outside_allowed_years:{year} not in {sorted(allowed)}"
            )
    return year


def partition_records_by_true_release_year(
    records: Iterable[Mapping[str, Any]],
    *,
    allowed_years: Collection[int] | None = None,
    declared_year: int | None = None,
) -> dict[int, list[Mapping[str, Any]]]:
    """Route records by true ``initial_release_date`` year, fail-closed.

    If ``declared_year`` is given, every record must belong to that exact
    calendar year (cross-year contamination raises ``ValueError``).  Otherwise
    every record must parse to a year in ``allowed_years`` and is routed to its
    true release-year bucket.
    """
    allowed = (
        {int(declared_year)}
        if declared_year is not None
        else (None if allowed_years is None else {int(y) for y in allowed_years})
    )
    buckets: dict[int, list[Mapping[str, Any]]] = {}
    for record in records:
        pdb_id = str(record.get("pdb_id") or record.get("rcsb_id") or "?")
        try:
            year = extract_release_year_strict(
                record.get("initial_release_date"), allowed_years=allowed
            )
        except ValueError as exc:
            if declared_year is not None:
                raise ValueError(
                    f"year_contamination:declared={declared_year}:"
                    f"pdb_id={pdb_id}:{exc}"
                ) from exc
            raise
        buckets.setdefault(year, []).append(record)
    return buckets


def hit_matches_rule(
    hit: Mapping[str, Any],
    rule: str,
    *,
    min_fident: float = 0.30,
    min_cov: float = 0.80,
) -> bool:
    """Apply Span B / Span A / local strict predicates to a parsed hit."""
    if rule not in RULE_ORDER:
        raise ValueError(f"unknown_rule:{rule}")
    fident = _finite_float(hit.get("fident"))
    if fident is None or fident < min_fident:
        return False
    if rule == RULE_LOCAL:
        return True
    qc = _finite_float(hit.get("query_span_coverage"))
    tc = _finite_float(hit.get("target_span_coverage"))
    if qc is None or tc is None:
        return False
    if not (0.0 <= qc <= 1.0 and 0.0 <= tc <= 1.0):
        return False
    if rule == RULE_SPAN_B:
        return min(qc, tc) >= min_cov
    return max(qc, tc) >= min_cov


def cluster_entries_pure(
    entry_sequences: Mapping[str, Sequence[str]],
    seq_edges: Iterable[tuple[str, str]],
    *,
    candidate_entries: Iterable[str] | None = None,
    cluster_id_prefix: str = "cl",
) -> dict[str, Any]:
    """Deterministic connected components over candidate entries + sequences."""
    if candidate_entries is None:
        candidates = sorted(str(key) for key in entry_sequences)
    else:
        candidates = sorted({str(key) for key in candidate_entries})
    for pdb_id in candidates:
        if pdb_id not in entry_sequences:
            raise ValueError(f"candidate_missing_sequences:{pdb_id}")
    parent = {pdb_id: pdb_id for pdb_id in candidates}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if ra < rb:
            parent[rb] = ra
        else:
            parent[ra] = rb

    owners: dict[str, list[str]] = collections.defaultdict(list)
    for pdb_id in candidates:
        for seq in entry_sequences[pdb_id]:
            owners[str(seq)].append(pdb_id)
    for seq, seq_owners in owners.items():
        if len(seq_owners) > 1:
            first = sorted(seq_owners)[0]
            for other in sorted(seq_owners)[1:]:
                union(first, other)
    edge_count = 0
    for edge in seq_edges:
        a, b = str(edge[0]), str(edge[1])
        owners_a = owners.get(a)
        owners_b = owners.get(b)
        if not owners_a or not owners_b:
            continue
        edge_count += 1
        first = sorted(owners_a)[0]
        for owner_b in owners_b:
            union(first, owner_b)
        first_b = sorted(owners_b)[0]
        for owner_a in owners_a:
            union(first_b, owner_a)
    grouped: dict[str, list[str]] = collections.defaultdict(list)
    for pdb_id in candidates:
        grouped[find(pdb_id)].append(pdb_id)
    components = []
    for members in grouped.values():
        members = sorted(members)
        cluster_id = (
            f"{cluster_id_prefix}_"
            + sha256_text("\n".join(members))[:16]
        )
        components.append(
            {"cluster_id": cluster_id, "members": members, "size": len(members)}
        )
    components.sort(key=lambda item: (-item["size"], item["members"]))
    sizes = [item["size"] for item in components]
    histogram = dict(
        sorted(collections.Counter(sizes).items())
    )
    return {
        "n_entries": len(candidates),
        "n_clusters": len(components),
        "cluster_size_histogram": {
            str(key): value for key, value in histogram.items()
        },
        "largest_cluster_size": max(sizes) if sizes else 0,
        "mean_cluster_size": round(sum(sizes) / len(sizes), 4)
        if sizes
        else 0.0,
        "singleton_cluster_count": sum(1 for size in sizes if size == 1),
        "qualifying_sequence_edges_considered": edge_count,
        "components": components,
    }


def cumulative_window_clusters(
    entries: Sequence[Mapping[str, Any]],
    seq_edges_by_rule: Mapping[str, Sequence[tuple[str, str]]],
    *,
    windows: Mapping[str, Sequence[int]] | None = None,
    rules: Sequence[str] = RULE_ORDER,
) -> dict[str, Any]:
    """Cluster entries per cumulative window without cross-year double count.

    ``entries`` are already leakage-filtered entries with keys ``pdb_id``,
    ``year`` and ``sequences``.  Each cumulative window pools entries whose
    year is in the window and clusters them jointly, so a cluster shared by
    2024 and 2023 entries is counted once.
    """
    windows = dict(windows or WINDOW_YEARS)
    entry_sequences = {
        str(item["pdb_id"]): [str(s) for s in item["sequences"]]
        for item in entries
    }
    entries_by_year: dict[int, list[str]] = collections.defaultdict(list)
    for item in entries:
        entries_by_year[int(item["year"])].append(str(item["pdb_id"]))
    out: dict[str, Any] = {}
    for window_name in windows:
        years = set(int(y) for y in windows[window_name])
        candidate_entries = sorted(
            pdb_id
            for year in years
            for pdb_id in entries_by_year.get(year, [])
        )
        per_rule: dict[str, Any] = {}
        for rule in rules:
            result = cluster_entries_pure(
                entry_sequences,
                seq_edges_by_rule.get(rule, ()),
                candidate_entries=candidate_entries,
                cluster_id_prefix=f"{window_name}_{rule}",
            )
            per_rule[rule] = result
        out[window_name] = {
            "years": sorted(years),
            "n_entries": len(candidate_entries),
            "per_rule": per_rule,
        }
    return out


def cluster_success_probability(k: int, p_entry: float) -> float:
    """P(cluster yields >=1 clean entry) = 1 - (1 - p_entry)^k."""
    if int(k) != k or int(k) < 0:
        raise ValueError(f"invalid_cluster_size:{k}")
    k = int(k)
    p = float(p_entry)
    if not math.isfinite(p) or p < 0.0 or p > 1.0:
        raise ValueError(f"invalid_p_entry:{p_entry}")
    if k == 0 or p == 0.0:
        return 0.0
    if p == 1.0:
        return 1.0
    return 1.0 - (1.0 - p) ** k


def cluster_survival_prob_betabinomial(
    k: int, p_entry: float, rho: float
) -> float:
    """Exact Beta-Binomial within-cluster survival probability.

    Models exchangeable entries inside a sequence cluster with marginal
    per-entry pass probability ``p_entry`` and intra-cluster correlation
    ``rho``:

    * ``rho == 0``: independent entries, ``1 - (1 - p_entry) ** k``.
    * ``rho == 1``: perfect correlation, cluster survives iff picked, ``p_entry``.
    * ``0 < rho < 1``: Beta-Binomial with
      ``alpha = p * (1 - rho) / rho`` and
      ``beta = (1 - p) * (1 - rho) / rho``;
      ``P(0 passes) = prod_{j=0}^{k-1} (beta + j) / (alpha + beta + j)``,
      so survival is ``1 - P(0 passes)``.
    """
    if isinstance(k, bool) or not isinstance(k, int):
        if isinstance(k, float) and math.isfinite(k) and int(k) == k:
            k = int(k)
        else:
            raise ValueError(f"invalid_cluster_size:{k}")
    if k < 1:
        raise ValueError(f"invalid_cluster_size:{k}")
    if isinstance(p_entry, bool):
        raise ValueError(f"invalid_p_entry:{p_entry}")
    if isinstance(rho, bool):
        raise ValueError(f"invalid_rho:{rho}")
    try:
        p = float(p_entry)
        r = float(rho)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"invalid_betabinomial_parameters:p={p_entry},rho={rho}"
        ) from exc
    if not math.isfinite(p) or p < 0.0 or p > 1.0:
        raise ValueError(f"invalid_p_entry:{p_entry}")
    if not math.isfinite(r) or r < 0.0 or r > 1.0:
        raise ValueError(f"invalid_rho:{rho}")
    if k == 1:
        return p
    if r == 0.0:
        if p == 0.0:
            return 0.0
        if p == 1.0:
            return 1.0
        return 1.0 - (1.0 - p) ** k
    if r == 1.0:
        return p
    alpha = p * (1.0 - r) / r
    beta = (1.0 - p) * (1.0 - r) / r
    if beta == 0.0:
        return 1.0
    if alpha == 0.0:
        return 0.0
    p_all_fail = 1.0
    for j in range(k):
        p_all_fail *= (beta + j) / (alpha + beta + j)
    return 1.0 - p_all_fail


def exact_poisson_binomial_summary(
    cluster_probs: Sequence[float],
) -> dict[str, Any]:
    """Deterministic exact Poisson-Binomial PMF convolution + summary.

    ``cluster_probs`` are independent cluster-survival probabilities
    ``q_i = P(Y_i = 1)``; the number of realized independent clusters is
    ``K = sum_i Y_i``.  The full PMF is computed by exact dynamic-programming
    convolution (no Monte Carlo noise).  Discrete quantiles are the smallest
    integer ``k`` with ``P(K <= k) >= target``.
    """
    probs: list[float] = []
    for index, value in enumerate(cluster_probs):
        if isinstance(value, bool):
            raise ValueError(f"invalid_cluster_probability_at_{index}:{value!r}")
        try:
            q = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"invalid_cluster_probability_at_{index}:{value!r}"
            ) from exc
        if not math.isfinite(q) or q < 0.0 or q > 1.0:
            raise ValueError(
                f"invalid_cluster_probability_at_{index}:{value!r}"
            )
        probs.append(q)
    n_clusters = len(probs)
    pmf: list[float] = [1.0]
    for q in probs:
        if q == 0.0:
            pmf.append(0.0)
            continue
        if q == 1.0:
            pmf = [0.0] + pmf
            continue
        nq = 1.0 - q
        new = [0.0] * (len(pmf) + 1)
        new[0] = pmf[0] * nq
        for k in range(1, len(pmf)):
            new[k] = pmf[k] * nq + pmf[k - 1] * q
        new[len(pmf)] = pmf[-1] * q
        pmf = new
    # Guard exact-PMF numerical hygiene without changing deterministic values.
    pmf_sum = sum(pmf)
    cdf: list[float] = []
    running = 0.0
    for value in pmf:
        running += value
        cdf.append(running)

    def _discrete_quantile(target: float) -> int:
        if n_clusters == 0:
            return 0
        if target <= 0.0:
            return 0
        if target >= 1.0:
            return n_clusters
        for k, cumulative in enumerate(cdf):
            if cumulative >= target - 1e-15:
                return k
        return n_clusters

    expected_k = sum(probs)
    variance_k = sum(q * (1.0 - q) for q in probs)
    std_k = math.sqrt(max(0.0, variance_k))
    tail_probs: dict[str, float] = {}
    for threshold in TAIL_THRESHOLDS:
        threshold_int = int(threshold)
        if threshold_int <= 0:
            tail_probs[f"prob_ge_{threshold_int}"] = 1.0
        elif n_clusters < threshold_int:
            tail_probs[f"prob_ge_{threshold_int}"] = 0.0
        else:
            tail_probs[f"prob_ge_{threshold_int}"] = sum(
                pmf[threshold_int:]
            )
    return {
        "n_clusters": n_clusters,
        "expected_k": expected_k,
        "std_k": std_k,
        "variance_k": variance_k,
        "pi_95": [_discrete_quantile(0.025), _discrete_quantile(0.975)],
        "median_k": _discrete_quantile(0.50),
        "prob_ge_100": tail_probs.get("prob_ge_100", 0.0),
        "prob_ge_120": tail_probs.get("prob_ge_120", 0.0),
        "prob_ge_150": tail_probs.get("prob_ge_150", 0.0),
        "pmf_sum": pmf_sum,
        "pmf": pmf,
    }


def project_cluster_yield(
    cluster_sizes: Sequence[int], p_entry: float
) -> dict[str, Any]:
    """Sum cluster-level success probabilities across all clusters."""
    sizes = [int(k) for k in cluster_sizes]
    if any(k < 1 for k in sizes):
        raise ValueError("cluster sizes must be >= 1")
    expected = sum(cluster_success_probability(k, p_entry) for k in sizes)
    by_k = []
    for k in sorted(set(sizes)):
        n = sum(1 for size in sizes if size == k)
        prob = cluster_success_probability(k, p_entry)
        by_k.append(
            {
                "k_entries": k,
                "n_clusters": n,
                "p_cluster_success": round(prob, 6),
                "expected_realized_clusters": round(n * prob, 4),
            }
        )
    expected_entries_if_independent = len(sizes) and sum(sizes) * float(
        p_entry
    )
    return {
        "p_entry": round(float(p_entry), 6),
        "n_clusters": len(sizes),
        "n_entries": sum(sizes),
        "expected_realized_clusters": round(expected, 4),
        "naive_entry_sum_upper_bound": round(
            expected_entries_if_independent, 4
        ),
        "by_k": by_k,
    }


def entry_probability_from_components(
    p_struct: float, p_pb_given_struct: float, p_residual_clean_given_metadata: float
) -> float:
    vals = (
        float(p_struct),
        float(p_pb_given_struct),
        float(p_residual_clean_given_metadata),
    )
    if any(v < 0.0 or v > 1.0 or not math.isfinite(v) for v in vals):
        raise ValueError(f"invalid_component_probability:{vals}")
    return vals[0] * vals[1] * vals[2]


# ---------------------------------------------------------------------------
# Frozen cache loading + provenance verification
# ---------------------------------------------------------------------------

REFERENCE_VARIANTS = (
    "strict_current_g4_scope",
    "verified_g4_scope",
    "strict_current_g4_scope_plus_existing772_priority313",
    "verified_g4_scope_plus_existing772_priority313",
)
PRIMARY_REFERENCE_VARIANTS = (
    "strict_current_g4_scope",
    "verified_g4_scope",
)


def snapshot_paths(paths: Mapping[str, str | Path]) -> dict[str, Any]:
    snapshot: dict[str, Any] = {}
    for key, path in paths.items():
        p = Path(path)
        snapshot[key] = {
            "path": str(p),
            "exists": p.is_file(),
            "bytes": p.stat().st_size if p.is_file() else None,
            "sha256": _sha256_file(p),
        }
    return snapshot


def _normalize_sequence_list(sequences: Iterable[str]) -> list[str]:
    return sorted(
        {
            "".join(str(seq).split()).upper()
            for seq in sequences
            if str(seq).strip()
        }
    )


def verify_2025_prefilter_exact(
    graphql_entries: Mapping[str, Any],
    prefilter_cache: Mapping[str, Any],
) -> dict[str, Any]:
    """Recompute frozen Stage-1 prefilter on cached 2025 GraphQL entries."""
    frozen = _load_stage1_4()
    cached_by_id = {
        str(item["pdb_id"]): item
        for item in (prefilter_cache.get("entries") or [])
    }
    computed_passing: dict[str, Mapping[str, Any]] = {}
    ligand_total = 0
    for pdb_id, entry in graphql_entries.items():
        record = frozen.stage1_prefilter_entry(str(pdb_id), entry)
        ligand_total += len(record["passing_ligands"])
        if record["has_passing_ligand"]:
            computed_passing[str(pdb_id)] = record
    chosen_mismatches = []
    for pdb_id, record in computed_passing.items():
        cached = cached_by_id.get(pdb_id)
        if cached is None:
            chosen_mismatches.append(pdb_id)
            continue
        chosen_a = record.get("chosen_ligand") or {}
        chosen_b = cached.get("chosen_ligand") or {}
        if (
            str(chosen_a.get("ccd") or "") != str(chosen_b.get("ccd") or "")
            or str(chosen_a.get("smiles") or "")
            != str(chosen_b.get("smiles") or "")
            or str(chosen_a.get("inchikey") or "")
            != str(chosen_b.get("inchikey") or "")
        ):
            chosen_mismatches.append(pdb_id)
    cached_ids = sorted(cached_by_id)
    computed_ids = sorted(computed_passing)
    cached_ligand_total = sum(
        len(item.get("ligands") or []) for item in cached_by_id.values()
    )
    result = {
        "n_graphql_entries": len(graphql_entries),
        "computed_passing_entries": len(computed_passing),
        "cached_passing_entries": len(cached_ids),
        "passing_ids_exact_match": computed_ids == cached_ids,
        "computed_ligand_pass_total": ligand_total,
        "cached_ligand_pass_total": cached_ligand_total,
        "ligand_total_exact_match": ligand_total == cached_ligand_total,
        "chosen_ligand_mismatch_count": len(chosen_mismatches),
        "chosen_ligand_mismatch_examples": chosen_mismatches[:10],
        "rules_match_cached_stage1_prefilter": bool(
            computed_ids == cached_ids
            and ligand_total == cached_ligand_total
            and not chosen_mismatches
        ),
    }
    if not result["rules_match_cached_stage1_prefilter"]:
        raise RuntimeError(
            f"frozen_2025_prefilter_verification_failed:{result}"
        )
    return result


def _validate_2024_prefilter_cache(
    metadata_2024: Mapping[str, Any],
) -> dict[str, Any]:
    entries = list(metadata_2024.get("entries") or [])
    passing = list(metadata_2024.get("prefilter_passing_entries") or [])
    passing_ids = sorted(str(item["pdb_id"]) for item in passing)
    entries_passing_ids = sorted(
        str(item["pdb_id"]) for item in entries if item.get("prefilter_passing")
    )
    declared_ids = sorted(
        str(pid)
        for pid in (metadata_2024.get("prefilter_passing_pdb_ids") or [])
    )
    ligand_total = sum(
        len(item.get("passing_ligands") or []) for item in passing
    )
    counts = metadata_2024.get("counts") or {}
    entry_by_pdb = {
        str(item["pdb_id"]): item for item in entries
    }
    checks = {
        "entries_count_matches": len(entries)
        == int(counts.get("entries_fetched") or -1),
        "prefilter_passing_entries_count_matches": len(passing)
        == int(counts.get("stage1_prefilter_passing_entries") or -1),
        "prefilter_passing_ids_match_entries": passing_ids
        == entries_passing_ids
        == declared_ids,
        "prefilter_ligand_total_matches": ligand_total
        == int(counts.get("stage1_prefilter_passing_ligand_total") or -1),
        "all_prefilter_passing_have_sequences": all(
            bool(
                (entry_by_pdb.get(str(item["pdb_id"])) or {}).get(
                    "polymer_sequences"
                )
            )
            for item in passing
        ),
    }
    if not all(checks.values()):
        raise RuntimeError(f"frozen_2024_prefilter_cache_invalid:{checks}")
    return {
        "entries_fetched": len(entries),
        "prefilter_passing_entries": len(passing),
        "prefilter_passing_ligand_total": ligand_total,
        "checks": checks,
    }


def load_frozen_bundle(
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Load and hash-verify every consumed frozen cache (read-only)."""
    paths_to_snapshot = {}
    paths_to_snapshot.update(FROZEN_CACHE_PATHS)
    paths_to_snapshot.update(SUPPLEMENTARY_FROZEN_CACHE_PATHS)
    paths_to_snapshot.update(REPO_EVIDENCE_PATHS)
    before = snapshot_paths(paths_to_snapshot)
    missing = [
        key
        for key in FROZEN_CACHE_PATHS
        if not before[key]["exists"]
    ]
    if missing:
        raise FileNotFoundError(f"missing_required_frozen_caches:{missing}")
    data = {}
    for key, path in FROZEN_CACHE_PATHS.items():
        data[key] = _read_json(path)
    for key, path in SUPPLEMENTARY_FROZEN_CACHE_PATHS.items():
        if Path(path).is_file():
            if Path(path).suffix == ".json":
                data[key] = _read_json(path)
            elif Path(path).suffix == ".fasta":
                data[key] = read_fasta_sequences(path)
            else:
                data[key] = None
        else:
            data[key] = None
    for key, path in REPO_EVIDENCE_PATHS.items():
        data[key] = _read_json(path)

    universe = data["sequence_universe_2025"]
    prefilter_cache = data.get("prefilter_passing2")
    if not prefilter_cache:
        raise FileNotFoundError("missing_prefilter_passing2")
    graphql_raw = data.get("graphql_raw_2025")
    if not graphql_raw:
        raise FileNotFoundError("missing_graphql_raw_2025")
    protected = data["protected_reference_sequences"]
    protected_fasta = data.get("protected_full_targets_fasta")
    if not protected_fasta:
        raise FileNotFoundError("missing_protected_full_targets_fasta")
    if (
        _sha256_file(SUPPLEMENTARY_FROZEN_CACHE_PATHS["protected_full_targets_fasta"])
        != protected.get("full_target_fasta_sha256")
    ):
        raise RuntimeError("protected_full_targets_fasta_sha_mismatch")

    # Verify recorded Stage-1.4 cache hashes against frozen evidence.
    s14_evidence = data["stage1_4_g6_diversity_audit"]
    recorded = s14_evidence.get("persistent_cache_sha256") or {}
    frozen_hash_checks = {}
    for key, path in FROZEN_CACHE_PATHS.items():
        observed = before[key]["sha256"]
        recorded_name = Path(path).name
        recorded_sha = recorded.get(recorded_name)
        frozen_hash_checks[key] = {
            "observed_sha256": observed,
            "recorded_stage1_4_sha256": recorded_sha,
            "matches_recorded": (
                recorded_sha is None or recorded_sha == observed
            ),
        }
        if recorded_sha is not None and recorded_sha != observed:
            raise RuntimeError(
                f"frozen_cache_recorded_sha_mismatch:{key}:{observed}!={recorded_sha}"
            )

    # Verify 2025 sequence universe vs prefilter cache.
    prefilter_entries = list(prefilter_cache.get("entries") or [])
    prefilter_ids = {str(item["pdb_id"]) for item in prefilter_entries}
    universe_entries = universe.get("entries") or {}
    selected_ids = {
        str(pid)
        for pid, meta in universe_entries.items()
        if meta.get("is_selected_2800")
    }
    prefilter_366_ids = {
        str(pid)
        for pid, meta in universe_entries.items()
        if meta.get("is_prefilter_366")
    }
    existing772_ids = {
        str(pid)
        for pid, meta in universe_entries.items()
        if meta.get("is_existing772")
    }
    priority313_ids = {
        str(pid)
        for pid, meta in universe_entries.items()
        if meta.get("is_priority313")
    }
    if len(prefilter_ids) != 3166 or len(selected_ids) != 2800:
        raise RuntimeError("unexpected_2025_prefilter_or_selected_counts")
    if len(prefilter_366_ids) != 366:
        raise RuntimeError("unexpected_2025_prefilter_366_count")
    if len(existing772_ids) != 772 or len(priority313_ids) != 313:
        raise RuntimeError("unexpected_2025_baseline_pool_counts")
    if prefilter_ids != (selected_ids | prefilter_366_ids):
        raise RuntimeError("prefilter_ids_mismatch_universe_flags")
    rep_selection = data.get("representative_selection")
    if not rep_selection:
        raise RuntimeError("missing_representative_selection")
    reps_ids = {str(pid) for pid in rep_selection.get("selected_pdb_ids") or []}
    if len(reps_ids) != 39 or not reps_ids <= prefilter_366_ids:
        raise RuntimeError("unexpected_representative_selection")
    unaudited_327_ids = prefilter_366_ids - reps_ids
    if len(unaudited_327_ids) != 327:
        raise RuntimeError("unexpected_unaudited_327_count")

    prefilter_verification = verify_2025_prefilter_exact(
        graphql_raw.get("entries") or {}, prefilter_cache
    )
    validation_2024 = _validate_2024_prefilter_cache(
        data["metadata_2024_sensitivity"]
    )
    scope_sets = data["part_b_g4_scope_sets"]
    unified = data["part_b_unified_analysis"]
    g4_summary = unified.get("g4_scope_summary") or {}
    scope_checks = {}
    for scope in SCOPE_ORDER:
        sets = scope_sets[scope]
        summary = g4_summary.get(scope) or {}
        combined = summary.get("combined_counts") or {}
        scope_checks[scope] = {
            "pdb_ids": len(sets["pdb_ids"]),
            "ligand_canonical_smiles": len(sets["ligand_canonical_smiles"]),
            "ligand_inchikeys": len(sets["ligand_inchikeys"]),
            "full_target_ids": len(sets["full_target_ids"]),
            "matches_frozen_summary": (
                len(sets["pdb_ids"]) == combined.get("pdb_ids")
                and len(sets["ligand_canonical_smiles"])
                == combined.get("ligand_canonical_smiles")
                and len(sets["ligand_inchikeys"])
                == combined.get("ligand_inchikeys")
                and len(sets["full_target_ids"])
                == combined.get("full_target_sequence_rows")
            ),
        }
        if not scope_checks[scope]["matches_frozen_summary"]:
            raise RuntimeError(f"scope_set_count_mismatch:{scope}")
    cluster_2024 = data["cluster_2024_sensitivity"]
    cluster_2024_summary = cluster_2024.get("cluster_analysis") or {}
    frozen_2024_reference = {
        "entries_2024": cluster_2024.get("sequence_counts", {}).get(
            "entries_2024"
        ),
        "prefilter_passing_entries_2024": cluster_2024.get(
            "sequence_counts", {}
        ).get("prefilter_passing_entries_2024"),
        "novel_2024_clusters": cluster_2024_summary.get(
            "novel_independent_2024_entry_clusters"
        ),
        "novel_2024_clusters_with_prefilter_passing_entries": (
            cluster_2024_summary.get(
                "novel_clusters_with_2024_prefilter_passing_entries"
            )
        ),
        "novel_2024_prefilter_passing_entry_count": cluster_2024_summary.get(
            "novel_2024_prefilter_passing_entry_count"
        ),
    }
    if action_log is not None:
        action_log.append(
            _action(
                "read_frozen_caches",
                detail={
                    "n_required": len(FROZEN_CACHE_PATHS),
                    "n_supplementary": len(SUPPLEMENTARY_FROZEN_CACHE_PATHS),
                    "n_repo_evidence": len(REPO_EVIDENCE_PATHS),
                    "prefilter_2025_verified": prefilter_verification[
                        "rules_match_cached_stage1_prefilter"
                    ],
                    "prefilter_2024_verified": all(
                        validation_2024["checks"].values()
                    ),
                },
            )
        )
    return {
        "data": data,
        "hashes_before": before,
        "frozen_hash_checks": frozen_hash_checks,
        "prefilter_2025_verification": prefilter_verification,
        "prefilter_2024_validation": validation_2024,
        "scope_checks": scope_checks,
        "frozen_2024_reference": frozen_2024_reference,
        "sets": {
            "prefilter_2025_ids": prefilter_ids,
            "selected_2800_ids": selected_ids,
            "prefilter_366_ids": prefilter_366_ids,
            "existing772_ids": existing772_ids,
            "priority313_ids": priority313_ids,
            "reps39_ids": reps_ids,
            "unaudited_327_ids": unaudited_327_ids,
        },
    }


def build_candidate_universe(bundle: Mapping[str, Any]) -> dict[int, list[dict[str, Any]]]:
    """Build normalized prefilter-passing candidate records for all true years.

    The frozen ``>= 2025-01-01`` cache spans both 2025 and 2026 and is routed
    strictly by each entry's true ``initial_release_date`` year.  The
    2021/2022/2023/2024 caches are validated fail-closed for exact calendar-year
    membership (any cross-year contamination raises ``ValueError``).
    """
    data = bundle["data"]
    sets = bundle["sets"]
    universe = data["sequence_universe_2025"]
    seq_by_id = universe["sequence_by_id"]
    owner_sequences = universe["owner_sequences"]
    seq_tags = universe.get("seq_tags_by_id") or {}
    prefilter_entries = data["prefilter_passing2"]["entries"]
    candidates: dict[int, list[dict[str, Any]]] = {
        year: [] for year in sorted(YEAR_RANGE, reverse=True)
    }

    # Strict raw accounting/validation of the frozen >= 2025-01-01 cache.
    raw_2025_2026 = data["graphql_raw_2025"]["entries"]
    raw_year_by_pdb: dict[str, int] = {}
    raw_counts_2025_2026: dict[int, int] = {2025: 0, 2026: 0}
    for pdb_id, entry in raw_2025_2026.items():
        if not isinstance(entry, Mapping):
            raise ValueError(f"malformed_raw_graphql_entry:{pdb_id}")
        release_date = (entry.get("rcsb_accession_info") or {}).get(
            "initial_release_date"
        )
        year = extract_release_year_strict(
            release_date, allowed_years=SNAPSHOT_YEARS
        )
        raw_year_by_pdb[str(pdb_id)] = year
        raw_counts_2025_2026[year] += 1
    prefilter_year_counts: dict[int, int] = {2025: 0, 2026: 0}
    for raw in prefilter_entries:
        pdb_id = str(raw["pdb_id"])
        release_date = str(raw.get("initial_release_date") or "")
        true_year = extract_release_year_strict(
            release_date, allowed_years=SNAPSHOT_YEARS
        )
        if pdb_id in raw_year_by_pdb and raw_year_by_pdb[pdb_id] != true_year:
            raise ValueError(
                f"prefilter_raw_year_mismatch:{pdb_id}:"
                f"{raw_year_by_pdb[pdb_id]}!={true_year}"
            )
        if pdb_id not in raw_year_by_pdb:
            raise ValueError(f"prefilter_id_missing_from_raw_cache:{pdb_id}")
        prefilter_year_counts[true_year] += 1
        meta = (universe.get("entries") or {}).get(pdb_id) or {}
        seqs = _normalize_sequence_list(
            seq_by_id[sid] for sid in owner_sequences.get(pdb_id, [])
        )
        candidates[true_year].append(
            {
                "pdb_id": pdb_id,
                "year": true_year,
                "initial_release_date": release_date,
                "resolution": raw.get("resolution"),
                "r_free": raw.get("r_free"),
                "chosen_ligand": dict(raw.get("chosen_ligand") or {}),
                "passing_ligand_count": len(raw.get("ligands") or []),
                "polymer_sequences": seqs,
                "source_flags": {
                    "is_selected_2800": bool(meta.get("is_selected_2800")),
                    "is_prefilter_366": bool(meta.get("is_prefilter_366")),
                    "is_existing772": bool(meta.get("is_existing772")),
                    "is_priority313": bool(meta.get("is_priority313")),
                    "is_representative39": pdb_id in sets["reps39_ids"],
                    "is_unaudited_327": pdb_id in sets["unaudited_327_ids"],
                },
                "sequence_tags": sorted(
                    {
                        str(tag)
                        for sid in owner_sequences.get(pdb_id, [])
                        for tag in (seq_tags.get(sid) or [])
                    }
                ),
            }
        )

    # Strict calendar-year validation for the 2024 frozen cache (all raw rows).
    metadata_2024 = data["metadata_2024_sensitivity"]
    for raw in metadata_2024.get("entries") or []:
        pdb_id = str(raw.get("pdb_id") or "?")
        try:
            extract_release_year_strict(
                raw.get("initial_release_date"), allowed_years=(2024,)
            )
        except ValueError as exc:
            raise ValueError(
                f"year_contamination:declared=2024:pdb_id={pdb_id}:{exc}"
            ) from exc
    passing_2024 = [
        item
        for item in (metadata_2024.get("entries") or [])
        if item.get("prefilter_passing")
    ]
    for raw in passing_2024:
        true_year = extract_release_year_strict(
            raw.get("initial_release_date"), allowed_years=(2024,)
        )
        candidates[2024].append(
            {
                "pdb_id": str(raw["pdb_id"]),
                "year": true_year,
                "initial_release_date": str(
                    raw.get("initial_release_date") or ""
                ),
                "resolution": raw.get("resolution"),
                "r_free": raw.get("r_free"),
                "chosen_ligand": dict(raw.get("chosen_ligand") or {}),
                "passing_ligand_count": int(
                    raw.get("passing_ligand_count") or 0
                ),
                "polymer_sequences": _normalize_sequence_list(
                    raw.get("polymer_sequences") or []
                ),
                "source_flags": {"source": "frozen_2024_sensitivity_cache"},
            }
        )

    # Strict calendar-year validation for 2021/2022/2023 fetched caches.
    for year in FETCH_YEARS:
        meta_path = ANALYSIS_DIR / f"metadata_{year}_protocol_v2.json"
        if not meta_path.is_file():
            raise FileNotFoundError(f"missing_fetched_metadata_summary:{year}")
        fetched = _read_json(meta_path)
        if int(fetched.get("year") or 0) != int(year):
            raise RuntimeError(f"fetched_metadata_year_mismatch:{year}")
        for raw in fetched.get("entries") or []:
            pdb_id = str(raw.get("pdb_id") or "?")
            try:
                true_year = extract_release_year_strict(
                    raw.get("initial_release_date"), allowed_years=(year,)
                )
            except ValueError as exc:
                raise ValueError(
                    f"year_contamination:declared={year}:pdb_id={pdb_id}:{exc}"
                ) from exc
            candidates[year].append(
                {
                    "pdb_id": pdb_id,
                    "year": true_year,
                    "initial_release_date": str(
                        raw.get("initial_release_date") or ""
                    ),
                    "resolution": raw.get("resolution"),
                    "r_free": raw.get("r_free"),
                    "chosen_ligand": dict(raw.get("chosen_ligand") or {}),
                    "passing_ligand_count": int(
                        raw.get("passing_ligand_count")
                        or len(raw.get("passing_ligands") or [])
                    ),
                    "polymer_sequences": _normalize_sequence_list(
                        raw.get("polymer_sequences") or []
                    ),
                    "source_flags": {"source": f"fetched_{year}_protocol_v2"},
                }
            )

    expected = {
        2026: 1701,
        2025: 1465,
        2024: 1513,
        2023: 1513,
        2022: 1628,
        2021: 1303,
    }
    expected_raw_2025_2026 = {2025: 7151, 2026: 6995}
    expected_prefilter_2025_2026 = {2025: 1465, 2026: 1701}
    if raw_counts_2025_2026 != expected_raw_2025_2026:
        raise RuntimeError(
            f"raw_release_year_count_mismatch:{raw_counts_2025_2026}"
        )
    if prefilter_year_counts != expected_prefilter_2025_2026:
        raise RuntimeError(
            f"prefilter_release_year_count_mismatch:{prefilter_year_counts}"
        )
    for year in sorted(YEAR_RANGE, reverse=True):
        count = len(candidates[year])
        if year in expected and count != expected[year]:
            raise RuntimeError(
                f"candidate_count_mismatch:{year}:{count}!={expected[year]}"
            )
        if count <= 0:
            raise RuntimeError(f"empty_candidate_year:{year}")
        for record in candidates[year]:
            if not record["polymer_sequences"]:
                raise RuntimeError(
                    f"candidate_missing_sequences:{year}:{record['pdb_id']}"
                )
            if not record["chosen_ligand"].get("smiles"):
                raise RuntimeError(
                    f"candidate_missing_ligand_smiles:{year}:{record['pdb_id']}"
                )
        candidates[year].sort(key=lambda item: item["pdb_id"])
    seen_pdb_ids: set[str] = set()
    for year in sorted(YEAR_RANGE, reverse=True):
        for record in candidates[year]:
            pdb_id = str(record["pdb_id"])
            if pdb_id in seen_pdb_ids:
                raise RuntimeError(f"duplicate_candidate_pdb_id:{pdb_id}")
            seen_pdb_ids.add(pdb_id)
    return candidates


def _load_cached_year_raw_metadata(
    year: int,
) -> tuple[dict[str, Any], dict[str, Mapping[str, Any]]]:
    """Read persisted raw GraphQL pages for a fetched year with hash checks."""
    meta_path = ANALYSIS_DIR / f"metadata_{year}_protocol_v2.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"missing_fetched_metadata_summary:{year}")
    meta = _read_json(meta_path)
    if int(meta.get("year") or 0) != int(year):
        raise RuntimeError(f"fetched_metadata_year_mismatch:{year}")
    manifest_path = Path(
        str((meta.get("graphql_provenance") or {}).get("manifest_path") or "")
    )
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"missing_graphql_cache_manifest:{year}:{manifest_path}"
        )
    manifest = _read_json(manifest_path)
    entries: dict[str, Mapping[str, Any]] = {}
    for page in manifest.get("pages") or []:
        raw_path = Path(str(page.get("raw_path") or ""))
        if not raw_path.is_file():
            raise FileNotFoundError(
                f"missing_graphql_cache_page:{year}:{raw_path}"
            )
        if _sha256_file(raw_path) != page.get("sha256"):
            raise RuntimeError(
                f"graphql_cache_page_sha_mismatch:{year}:{raw_path}"
            )
        response = _read_json(raw_path)
        data = response.get("data") or {}
        ids = list(page.get("ids") or [])
        if len(ids) != int(page.get("n_ids") or -1):
            raise RuntimeError(f"graphql_cache_page_id_count:{year}")
        for index, pdb_id in enumerate(ids):
            entry = data.get(f"e{index}")
            if entry is not None:
                entries[str(pdb_id)] = entry
    expected_count = int((meta.get("counts") or {}).get("entries_fetched") or -1)
    if expected_count >= 0 and len(entries) != expected_count:
        raise RuntimeError(
            f"graphql_cache_entry_count_mismatch:{year}:"
            f"{len(entries)}!={expected_count}"
        )
    return meta, entries


def compute_data_snapshot_metadata(
    bundle: Mapping[str, Any],
    *,
    fetched_metadata: Mapping[int, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build fail-closed true-release-year accounting + snapshot freeze metadata."""
    data = bundle["data"]
    raw_counts: dict[int, int] = {}
    prefilter_counts: dict[int, int] = {}
    max_date_by_year: dict[int, str | None] = {}
    raw_total_by_year: dict[int, int] = {}
    checks: dict[str, Any] = {}
    all_dates: list[str] = []

    def _record_dates(year: int, records: Iterable[Mapping[str, Any]], date_key: str):
        dates = [str(record.get(date_key) or "") for record in records]
        dates = [date for date in dates if date]
        if dates:
            candidate_max = max(dates)
            current = max_date_by_year.get(year)
            if current is None or candidate_max > current:
                max_date_by_year[year] = candidate_max
            all_dates.extend(dates)

    # 2021/2022/2023 raw GraphQL pages + prefilter summary records.
    for year in sorted(FETCH_YEARS):
        meta, raw_entries = _load_cached_year_raw_metadata(year)
        raw_records: list[dict[str, Any]] = []
        for pdb_id, entry in raw_entries.items():
            release = (entry.get("rcsb_accession_info") or {}).get(
                "initial_release_date"
            )
            try:
                true_year = extract_release_year_strict(
                    release, allowed_years=(year,)
                )
            except ValueError as exc:
                raise ValueError(
                    f"year_contamination:declared={year}:source=raw_graphql:"
                    f"pdb_id={pdb_id}:{exc}"
                ) from exc
            raw_records.append(
                {
                    "pdb_id": str(pdb_id),
                    "initial_release_date": str(release or ""),
                    "true_year": true_year,
                }
            )
        prefilter_records = [
            dict(row) for row in (meta.get("entries") or [])
        ]
        for record in prefilter_records:
            pdb_id = str(record.get("pdb_id") or "?")
            try:
                extract_release_year_strict(
                    record.get("initial_release_date"), allowed_years=(year,)
                )
            except ValueError as exc:
                raise ValueError(
                    f"year_contamination:declared={year}:source=prefilter:"
                    f"pdb_id={pdb_id}:{exc}"
                ) from exc
        raw_counts[year] = len(raw_records)
        prefilter_counts[year] = len(prefilter_records)
        raw_total_by_year[year] = len(raw_records)
        _record_dates(year, raw_records, "initial_release_date")
        _record_dates(year, prefilter_records, "initial_release_date")
        checks[str(year)] = {
            "expected_release_year": year,
            "sources": ["raw_graphql_pages", "prefilter_metadata_summary"],
            "raw_records_checked": len(raw_records),
            "prefilter_records_checked": len(prefilter_records),
            "all_dates_match_declared_calendar_year": True,
        }

    # 2024 frozen sensitivity cache: validate every raw row, not only passing.
    metadata_2024 = data["metadata_2024_sensitivity"]
    entries_2024 = list(metadata_2024.get("entries") or [])
    for record in entries_2024:
        pdb_id = str(record.get("pdb_id") or "?")
        try:
            extract_release_year_strict(
                record.get("initial_release_date"), allowed_years=(2024,)
            )
        except ValueError as exc:
            raise ValueError(
                f"year_contamination:declared=2024:source=frozen_2024_cache:"
                f"pdb_id={pdb_id}:{exc}"
            ) from exc
    passing_2024 = [
        record
        for record in entries_2024
        if record.get("prefilter_passing")
    ]
    raw_counts[2024] = len(entries_2024)
    prefilter_counts[2024] = len(passing_2024)
    raw_total_by_year[2024] = len(entries_2024)
    _record_dates(2024, entries_2024, "initial_release_date")
    _record_dates(2024, passing_2024, "initial_release_date")
    checks["2024"] = {
        "expected_release_year": 2024,
        "sources": ["frozen_metadata_2024_sensitivity_cache"],
        "raw_records_checked": len(entries_2024),
        "prefilter_records_checked": len(passing_2024),
        "all_dates_match_declared_calendar_year": True,
    }

    # Frozen >= 2025-01-01 cache: route every raw and prefilter entry by true year.
    raw_entries_2025_2026 = data["graphql_raw_2025"]["entries"]
    prefilter_entries_2025_2026 = list(
        data["prefilter_passing2"]["entries"]
    )
    raw_year_by_pdb: dict[str, int] = {}
    raw_split_records: dict[int, list[dict[str, Any]]] = {
        2025: [],
        2026: [],
    }
    for pdb_id, entry in raw_entries_2025_2026.items():
        release = (entry.get("rcsb_accession_info") or {}).get(
            "initial_release_date"
        )
        try:
            true_year = extract_release_year_strict(
                release, allowed_years=SNAPSHOT_YEARS
            )
        except ValueError as exc:
            raise ValueError(
                f"year_contamination:allowed={SNAPSHOT_YEARS}:"
                f"source=post_2025_raw_cache:pdb_id={pdb_id}:{exc}"
            ) from exc
        raw_year_by_pdb[str(pdb_id)] = true_year
        raw_split_records[true_year].append(
            {
                "pdb_id": str(pdb_id),
                "initial_release_date": str(release or ""),
                "true_year": true_year,
            }
        )
    prefilter_split_records: dict[int, list[dict[str, Any]]] = {
        2025: [],
        2026: [],
    }
    for record in prefilter_entries_2025_2026:
        pdb_id = str(record.get("pdb_id") or "?")
        release = record.get("initial_release_date")
        try:
            true_year = extract_release_year_strict(
                release, allowed_years=SNAPSHOT_YEARS
            )
        except ValueError as exc:
            raise ValueError(
                f"year_contamination:allowed={SNAPSHOT_YEARS}:"
                f"source=post_2025_prefilter_cache:pdb_id={pdb_id}:{exc}"
            ) from exc
        if pdb_id not in raw_year_by_pdb:
            raise ValueError(
                f"post_2025_prefilter_missing_from_raw:pdb_id={pdb_id}"
            )
        if raw_year_by_pdb[pdb_id] != true_year:
            raise ValueError(
                f"post_2025_prefilter_raw_year_mismatch:pdb_id={pdb_id}"
            )
        prefilter_split_records[true_year].append(dict(record))
    raw_total_2025_2026 = sum(
        len(records) for records in raw_split_records.values()
    )
    prefilter_total_2025_2026 = sum(
        len(records) for records in prefilter_split_records.values()
    )
    if raw_total_2025_2026 != len(raw_entries_2025_2026):
        raise RuntimeError("post_2025_raw_total_mismatch")
    if prefilter_total_2025_2026 != len(prefilter_entries_2025_2026):
        raise RuntimeError("post_2025_prefilter_total_mismatch")
    for year in SNAPSHOT_YEARS:
        raw_counts[year] = len(raw_split_records[year])
        prefilter_counts[year] = len(prefilter_split_records[year])
        raw_total_by_year[year] = len(raw_split_records[year])
        _record_dates(year, raw_split_records[year], "initial_release_date")
        _record_dates(
            year, prefilter_split_records[year], "initial_release_date"
        )
        checks[str(year)] = {
            "allowed_release_years": list(SNAPSHOT_YEARS),
            "true_release_year": year,
            "sources": [
                "frozen_post_2025_graphql_raw_cache",
                "frozen_post_2025_prefilter_passing_cache",
            ],
            "raw_records_checked": len(raw_split_records[year]),
            "prefilter_records_checked": len(
                prefilter_split_records[year]
            ),
            "all_dates_route_to_true_release_year": True,
        }
    if len(raw_year_by_pdb) != raw_total_2025_2026:
        raise RuntimeError("post_2025_raw_pdb_uniqueness_failure")
    if not all_dates:
        raise RuntimeError("missing_snapshot_release_dates")
    snapshot_max_date = max(all_dates)
    pct_2026_prefilter = round(
        100.0 * prefilter_counts[2026] / prefilter_total_2025_2026, 4
    )
    pct_2026_raw = round(
        100.0 * raw_counts[2026] / raw_total_2025_2026, 4
    )
    snapshot_metadata = {
        "raw_counts_by_true_release_year": {
            str(year): raw_counts[year] for year in sorted(YEAR_RANGE)
        },
        "prefilter_passing_counts_by_true_release_year": {
            str(year): prefilter_counts[year] for year in sorted(YEAR_RANGE)
        },
        "prefilter_counts_by_true_release_year": {
            str(year): prefilter_counts[year] for year in sorted(YEAR_RANGE)
        },
        "true_release_year_counts": {
            str(year): {
                "raw": raw_counts[year],
                "prefilter_passing": prefilter_counts[year],
            }
            for year in sorted(YEAR_RANGE)
        },
        "post_2025_split": {
            "2025": {
                "raw": raw_counts[2025],
                "prefilter_passing": prefilter_counts[2025],
            },
            "2026": {
                "raw": raw_counts[2026],
                "prefilter_passing": prefilter_counts[2026],
            },
            "total": {
                "raw": raw_total_2025_2026,
                "prefilter_passing": prefilter_total_2025_2026,
            },
            "pct_2026_of_post2025_prefilter": pct_2026_prefilter,
        },
        "post_2025_raw_cache": {
            "raw_counts_by_true_release_year": {
                "2025": raw_counts[2025],
                "2026": raw_counts[2026],
            },
            "total_raw": raw_total_2025_2026,
            "pct_2026_of_post2025_raw": pct_2026_raw,
        },
        "post_2025_prefilter_cache": {
            "prefilter_passing_counts_by_true_release_year": {
                "2025": prefilter_counts[2025],
                "2026": prefilter_counts[2026],
            },
            "total_prefilter_passing": prefilter_total_2025_2026,
            "pct_2026_of_post2025_prefilter": pct_2026_prefilter,
        },
        "post_2025_raw_total": raw_total_2025_2026,
        "post_2025_prefilter_total": prefilter_total_2025_2026,
        "pct_2026_of_post2025_prefilter": pct_2026_prefilter,
        "max_initial_release_date_by_true_release_year": {
            str(year): max_date_by_year.get(year)
            for year in sorted(YEAR_RANGE)
        },
        "snapshot_max_initial_release_date": snapshot_max_date,
        "snapshot_freeze_note": (
            "2026 is a partial-year snapshot frozen at "
            f"snapshot_max_initial_release_date={snapshot_max_date}; "
            "snapshot-inclusive windows include every 2026 entry present in "
            "the frozen >=2025-01-01 cache through this date and must not be "
            "interpreted as complete calendar-year 2026 coverage. Calendar-"
            "bounded *_calendar windows strictly exclude all 2026 entries."
        ),
        "year_contamination_checks": checks,
    }
    return snapshot_metadata


def build_reference_variants(
    bundle: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Build scope-specific PDB/ligand/sequence reference sets."""
    data = bundle["data"]
    protected = data["protected_reference_sequences"]
    scope_sets = data["part_b_g4_scope_sets"]
    protected_fasta = data["protected_full_targets_fasta"]
    sources = protected["full_target_sources"]
    prior_headers = {
        h for h, source in sources.items() if source == "prior_g4"
    }
    audited_headers = {
        h for h, source in sources.items() if source != "prior_g4"
    }
    if not prior_headers <= set(protected_fasta):
        raise RuntimeError("protected_fasta_missing_prior_headers")
    if not audited_headers <= set(protected_fasta):
        raise RuntimeError("protected_fasta_missing_audited_headers")
    extra_smiles = set(
        protected["reference_ligand_sets_by_source"]["existing772_smiles"]
    ) | set(
        protected["reference_ligand_sets_by_source"]["priority313_smiles"]
    )
    extra_ik = set(
        protected["reference_ligand_sets_by_source"]["existing772_inchikeys"]
    ) | set(
        protected["reference_ligand_sets_by_source"]["priority313_inchikeys"]
    )
    extra_pdb = set(
        protected["reference_pdb_ids_by_source"]["existing772_lower"]
    ) | set(
        protected["reference_pdb_ids_by_source"]["priority313_lower"]
    )
    variants: dict[str, dict[str, Any]] = {}
    for scope in SCOPE_ORDER:
        sets = scope_sets[scope]
        scope_pdb = set(sets["pdb_ids"])
        scope_smiles = set(sets["ligand_canonical_smiles"])
        scope_ik = set(sets["ligand_inchikeys"])
        scope_full_ids = set(sets["full_target_ids"])
        if not scope_full_ids <= prior_headers:
            raise RuntimeError(f"scope_full_ids_not_prior:{scope}")
        scope_target_headers = scope_full_ids
        plus_target_headers = scope_full_ids | audited_headers
        variants[scope] = {
            "base_scope": scope,
            "includes_existing772_priority313": False,
            "pdb_ids": sorted(scope_pdb),
            "ligand_smiles": sorted(scope_smiles),
            "ligand_inchikeys": sorted(scope_ik),
            "sequence_target_ids": sorted(scope_target_headers),
            "sequence_target_sources": {
                "prior_g4": len(scope_target_headers),
                "existing772": 0,
                "priority313": 0,
            },
        }
        plus_key = f"{scope}_plus_existing772_priority313"
        variants[plus_key] = {
            "base_scope": scope,
            "includes_existing772_priority313": True,
            "pdb_ids": sorted(scope_pdb | extra_pdb),
            "ligand_smiles": sorted(scope_smiles | extra_smiles),
            "ligand_inchikeys": sorted(scope_ik | extra_ik),
            "sequence_target_ids": sorted(plus_target_headers),
            "sequence_target_sources": {
                "prior_g4": len(scope_target_headers),
                "existing772_priority313": len(audited_headers),
            },
        }
    return variants


def _canonical_ligand_descriptors(
    smiles: Any,
) -> tuple[str | None, str | None]:
    from rdkit import Chem, RDLogger
    from rdkit.Chem import inchi

    RDLogger.DisableLog("rdApp.*")
    if not isinstance(smiles, str) or not smiles:
        return None, None
    try:
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return None, None
        canonical = Chem.MolToSmiles(mol, isomericSmiles=True, canonical=True)
        try:
            ik = inchi.MolToInchiKey(mol)
        except Exception:
            ik = None
        return canonical, ik
    except Exception:
        return None, None


def screen_ligands_against_reference_variants(
    candidates_by_year: Mapping[int, Sequence[Mapping[str, Any]]],
    reference_variants: Mapping[str, Mapping[str, Any]],
    *,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Apply exact + Morgan ECFP4 >=0.85 ligand exclusion per reference variant."""
    base = _load_base()
    from rdkit import DataStructs

    all_candidates = [
        record
        for year in sorted(candidates_by_year)
        for record in candidates_by_year[year]
    ]
    canonical_cache: dict[str, tuple[str | None, str | None]] = {}
    fp_cache: dict[str, Any] = {}
    ref_sets = {
        variant: {
            "smiles": set(reference_variants[variant]["ligand_smiles"]),
            "ik": set(reference_variants[variant]["ligand_inchikeys"]),
        }
        for variant in REFERENCE_VARIANTS
    }
    ref_fps: dict[str, list[Any]] = {}

    def _fps_for(smiles_values: Iterable[str]) -> list[Any]:
        fps = []
        for smi in sorted(set(smiles_values)):
            fp = base._smiles_fingerprint(smi)
            if fp is not None:
                fps.append(fp)
        return fps

    for variant in REFERENCE_VARIANTS:
        ref_fps[variant] = _fps_for(
            reference_variants[variant]["ligand_smiles"]
        )

    def _max_sim(fp: Any, ref_list: Sequence[Any]) -> float:
        if fp is None or not ref_list:
            return -1.0
        sims = DataStructs.BulkTanimotoSimilarity(fp, list(ref_list))
        return float(max(sims)) if sims else -1.0

    screen: dict[str, dict[str, dict[str, Any]]] = {
        variant: {} for variant in REFERENCE_VARIANTS
    }
    t0 = time.time()
    for record in all_candidates:
        pdb_id = record["pdb_id"]
        chosen = record.get("chosen_ligand") or {}
        raw_smiles = str(chosen.get("smiles") or "")
        raw_ik = str(chosen.get("inchikey") or "")
        if raw_smiles not in canonical_cache:
            canonical_cache[raw_smiles] = _canonical_ligand_descriptors(
                raw_smiles
            )
        canonical_smiles, canonical_ik = canonical_cache[raw_smiles]
        fp_key = canonical_smiles or raw_smiles
        if fp_key not in fp_cache:
            fp_cache[fp_key] = base._smiles_fingerprint(fp_key)
        fp = fp_cache[fp_key]
        for variant in REFERENCE_VARIANTS:
            ref = reference_variants[variant]
            ref_sm = ref_sets[variant]["smiles"]
            ref_ik = ref_sets[variant]["ik"]
            exact = (
                (canonical_smiles in ref_sm if canonical_smiles else False)
                or (raw_smiles in ref_sm if raw_smiles else False)
                or (canonical_ik in ref_ik if canonical_ik else False)
                or (raw_ik in ref_ik if raw_ik else False)
            )
            max_sim = _max_sim(fp, ref_fps[variant])
            tanimoto_hit = max_sim >= base.MORGAN_TANIMOTO_MIN
            excluded = bool(exact or tanimoto_hit)
            screen[variant][pdb_id] = {
                "canonical_smiles": canonical_smiles,
                "canonical_inchikey": canonical_ik,
                "exact_match": bool(exact),
                "max_tanimoto": round(float(max_sim), 6),
                "tanimoto_ge_0.85": bool(tanimoto_hit),
                "excluded": excluded,
                "exclusion_reason": (
                    "exact_ligand_match"
                    if exact
                    else ("tanimoto_ge_0.85" if tanimoto_hit else None)
                ),
            }
    elapsed = round(time.time() - t0, 3)
    summary = {}
    for variant in REFERENCE_VARIANTS:
        ref = reference_variants[variant]
        summary[variant] = {
            "reference_pdb_ids": len(ref["pdb_ids"]),
            "reference_ligand_smiles": len(ref["ligand_smiles"]),
            "reference_ligand_inchikeys": len(ref["ligand_inchikeys"]),
            "reference_fingerprints": len(
                ref_fps[variant]
            ),
            "candidates_screened": len(all_candidates),
            "exact_match_candidates": sum(
                1 for row in screen[variant].values() if row["exact_match"]
            ),
            "tanimoto_ge_0.85_candidates": sum(
                1
                for row in screen[variant].values()
                if row["tanimoto_ge_0.85"]
            ),
            "excluded_candidates": sum(
                1 for row in screen[variant].values() if row["excluded"]
            ),
        }
    if action_log is not None:
        action_log.append(
            _action(
                "screen_ligands",
                detail={
                    "candidates": len(all_candidates),
                    "variants": len(REFERENCE_VARIANTS),
                    "elapsed_sec": elapsed,
                },
            )
        )
    return {
        "screen": screen,
        "summary": summary,
        "elapsed_sec": elapsed,
        "morgan_radius": 2,
        "morgan_nbits": 2048,
        "tanimoto_threshold": 0.85,
        "exact_match_policy": "zero_allowed",
    }


# ---------------------------------------------------------------------------
# 2023/2022 metadata fetch + prefilter (provenance-bound cache)
# ---------------------------------------------------------------------------


def fetch_year_metadata(
    year: int,
    *,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    year = int(year)
    if year not in FETCH_YEARS:
        raise ValueError(f"year_not_in_fetch_scope:{year}")
    payload = query_payload_for_year(year)
    search_key = build_search_cache_key(payload)
    year_dir = PERSIST_ROOT / str(year)
    search_dir = year_dir / f"search_{search_key[:16]}"
    search = fetch_rcsb_search_ids(
        payload,
        search_dir=search_dir,
        label=f"{year}_protocol_v2",
        action_log=action_log,
    )
    ids = list(search["ids"])
    if search["total_count"] is None or len(ids) < int(
        search["total_count"]
    ):
        raise RuntimeError(
            f"incomplete_search_ids:{year}:{len(ids)}/{search['total_count']}"
        )
    provenance = build_graphql_provenance(
        search["binding_query_sha256"],
        GRAPHQL_FULL_FIELDS,
        ids,
        GRAPHQL_BATCH_SIZE,
    )
    graphql = fetch_graphql_pages_verified(
        ids,
        fields=GRAPHQL_FULL_FIELDS,
        base_dir=year_dir,
        binding_query_sha256=search["binding_query_sha256"],
        batch_size=GRAPHQL_BATCH_SIZE,
        label=f"{year}_full_metadata",
        max_workers=MAX_HTTP_WORKERS,
        action_log=action_log,
    )
    entries = graphql["entries"]
    missing_entries = sorted(str(pid) for pid in ids if str(pid) not in entries)
    window = YEAR_WINDOWS[year]
    raw_release_year_counts: dict[str, int] = {}
    raw_release_dates: list[str] = []
    for pdb_id, entry in entries.items():
        release = (entry.get("rcsb_accession_info") or {}).get(
            "initial_release_date"
        )
        try:
            true_year = extract_release_year_strict(
                release, allowed_years=(year,)
            )
        except ValueError as exc:
            raise ValueError(
                f"year_contamination:declared={year}:source=graphql_fetch:"
                f"pdb_id={pdb_id}:{exc}"
            ) from exc
        raw_release_year_counts[str(true_year)] = (
            raw_release_year_counts.get(str(true_year), 0) + 1
        )
        if isinstance(release, str) and release:
            raw_release_dates.append(release)
    prefilter_records: list[dict[str, Any]] = []
    release_dates: list[str] = []
    missing_required_fields = 0
    entries_with_sequences = 0
    entries_without_sequences = 0
    raw_sequence_occurrences = 0
    all_unique_sequences: set[str] = set()
    prefilter_raw_sequence_occurrences = 0
    prefilter_unique_sequences: set[str] = set()
    passing_ligand_total = 0
    for pdb_id in sorted(ids):
        entry = entries.get(str(pdb_id))
        if entry is None:
            continue
        pre = prefilter_entry_for_window(
            str(pdb_id), entry, window["from"], window["to"]
        )
        release = str(pre["initial_release_date"] or "")
        if release:
            release_dates.append(release)
        if (
            release == ""
            or pre["resolution"] is None
            or pre["r_free"] is None
        ):
            missing_required_fields += 1
        sequences = extract_polymer_sequences_from_graphql_entry(entry)
        if sequences:
            entries_with_sequences += 1
        else:
            entries_without_sequences += 1
        raw_sequence_occurrences += len(sequences)
        all_unique_sequences.update(sequences)
        if pre["has_passing_ligand"]:
            passing_ligand_total += len(pre["passing_ligands"])
            prefilter_raw_sequence_occurrences += len(sequences)
            prefilter_unique_sequences.update(sequences)
            prefilter_records.append(
                {
                    "pdb_id": str(pdb_id),
                    "year": year,
                    "initial_release_date": release,
                    "resolution": pre["resolution"],
                    "r_free": pre["r_free"],
                    "chosen_ligand": dict(pre.get("chosen_ligand") or {}),
                    "passing_ligand_count": len(pre["passing_ligands"]),
                    "polymer_sequences": sequences,
                }
            )
    if missing_entries:
        raise RuntimeError(
            f"missing_graphql_entries:{year}:{len(missing_entries)}:"
            f"{missing_entries[:10]}"
        )
    counts = {
        "search_total_count": search["total_count"],
        "entries_fetched": len(entries),
        "missing_entries_metadata_count": len(missing_entries),
        "missing_required_metadata_field_entries": missing_required_fields,
        "release_date_min": min(release_dates) if release_dates else None,
        "release_date_max": max(release_dates) if release_dates else None,
        "raw_release_year_counts": raw_release_year_counts,
        "raw_release_date_max": max(raw_release_dates)
        if raw_release_dates
        else None,
        "release_year_strict_validation_passed": True,
        "entries_with_polymer_sequences": entries_with_sequences,
        "entries_without_polymer_sequences": entries_without_sequences,
        "raw_sequence_occurrences": raw_sequence_occurrences,
        "unique_sequences": len(all_unique_sequences),
        "stage1_prefilter_passing_entries": len(prefilter_records),
        "stage1_prefilter_passing_ligand_total": passing_ligand_total,
        "prefilter_passing_entries_with_polymer_sequences": sum(
            1 for row in prefilter_records if row["polymer_sequences"]
        ),
        "prefilter_raw_sequence_occurrences": (
            prefilter_raw_sequence_occurrences
        ),
        "prefilter_unique_sequences": len(prefilter_unique_sequences),
    }
    summary = {
        "schema_id": f"{SCHEMA_ID}/metadata_{year}",
        "year": year,
        "label": LABEL,
        "window": window,
        "search_provenance": {
            "cache_key": search["cache_key"],
            "binding_query_sha256": search["binding_query_sha256"],
            "query_json_path": search.get("query_json_path"),
            "query_json_sha256": search.get("query_json_sha256"),
            "search_manifest_path": search.get("manifest_path"),
            "search_manifest_sha256": search.get("manifest_sha256"),
            "total_count": search["total_count"],
            "n_unique_ids": search["n_unique_ids"],
            "response_pages": search.get("response_pages"),
            "cache_reused": bool(search.get("cache_reused")),
        },
        "graphql_provenance": {
            "cache_key": provenance["cache_key"],
            "schema_version": provenance["schema_version"],
            "binding_query_sha256": provenance["binding_query_sha256"],
            "fields_sha256": provenance["fields_sha256"],
            "ids_sha256": provenance["ids_sha256"],
            "batch_size": provenance["batch_size"],
            "manifest_path": graphql["manifest"].get("manifest_path"),
            "manifest_sha256": graphql["manifest"].get("manifest_sha256"),
            "n_pages": graphql["manifest"].get("n_pages"),
            "total_response_bytes": graphql["manifest"].get(
                "total_response_bytes"
            ),
            "null_entry_ids_count": len(
                graphql["manifest"].get("null_entry_ids") or []
            ),
            "cache_reused": bool(graphql.get("cache_reused")),
        },
        "counts": counts,
        "prefilter_rule_source": (
            "exact frozen _prefilter_ligand_ok + rfree<=0.28 / "
            "resolution<=2.5 / window gate (zero weakening)"
        ),
        "entries": prefilter_records,
    }
    out_path = ANALYSIS_DIR / f"metadata_{year}_protocol_v2.json"
    summary["persistent_cache_path"] = str(out_path)
    summary["persistent_cache_sha256"] = _write_json_atomic(
        out_path, summary
    )
    if action_log is not None:
        action_log.append(
            _action(
                "prefilter_metadata",
                detail={
                    "year": year,
                    "entries": len(entries),
                    "prefilter_passing": len(prefilter_records),
                    "ligands": passing_ligand_total,
                },
            )
        )
    return summary


# ---------------------------------------------------------------------------
# FASTA preparation + MMseqs2 provenance-bound searches
# ---------------------------------------------------------------------------


def prepare_sequence_assets(
    candidates_by_year: Mapping[int, Sequence[Mapping[str, Any]]],
    bundle: Mapping[str, Any],
) -> dict[str, Any]:
    FASTA_DIR.mkdir(parents=True, exist_ok=True)
    unique_sequences = sorted(
        {
            sequence
            for year in sorted(candidates_by_year)
            for record in candidates_by_year[year]
            for sequence in record["polymer_sequences"]
        }
    )
    if not unique_sequences:
        raise RuntimeError("FAIL_CLOSED_EMPTY_CANDIDATE_SEQUENCE_UNIVERSE")
    sid_by_sequence = {
        sequence: f"s{index:06d}"
        for index, sequence in enumerate(unique_sequences)
    }
    sequence_by_sid = {
        sid: sequence for sequence, sid in sid_by_sequence.items()
    }
    entry_sids: dict[str, list[str]] = {}
    entry_year: dict[str, int] = {}
    for year in sorted(candidates_by_year):
        for record in candidates_by_year[year]:
            pdb_id = str(record["pdb_id"])
            sids = sorted(
                {sid_by_sequence[sequence] for sequence in record["polymer_sequences"]}
            )
            if not sids:
                raise RuntimeError(f"empty_entry_sequence_set:{pdb_id}")
            entry_sids[pdb_id] = sids
            entry_year[pdb_id] = int(year)
    candidate_fasta_path = (
        FASTA_DIR / "all_years_prefilter_unique_sequences.fasta"
    )
    candidate_fasta = write_fasta_strict(
        candidate_fasta_path,
        [(sid, sequence_by_sid[sid]) for sid in sorted(sequence_by_sid)],
    )
    assert_fasta_nonempty(candidate_fasta_path)
    protected_fasta = bundle["data"]["protected_full_targets_fasta"]
    strict_records = sorted(
        (str(header), str(sequence))
        for header, sequence in protected_fasta.items()
    )
    if len(strict_records) != int(
        bundle["data"]["protected_reference_sequences"]["counts"][
            "combined_full_target_sequences"
        ]
    ):
        raise RuntimeError("protected_target_record_count_mismatch")
    strict_target_path = FASTA_DIR / "protected_targets_strict_all.fasta"
    strict_target_meta = write_fasta_strict(
        strict_target_path, strict_records
    )
    verified_ids = set(
        bundle["data"]["part_b_g4_scope_sets"]["verified_g4_scope"][
            "full_target_ids"
        ]
    )
    protected = bundle["data"]["protected_reference_sequences"]
    sources = protected["full_target_sources"]
    verified_records = [
        (header, sequence)
        for header, sequence in strict_records
        if sources.get(header) != "prior_g4" or header in verified_ids
    ]
    verified_target_path = FASTA_DIR / "protected_targets_verified_scope.fasta"
    verified_target_meta = write_fasta_strict(
        verified_target_path, verified_records
    )
    return {
        "unique_sequence_count": len(unique_sequences),
        "sequence_by_sid": sequence_by_sid,
        "sid_by_sequence": sid_by_sequence,
        "entry_sids": entry_sids,
        "entry_year": entry_year,
        "candidate_fasta_path": str(candidate_fasta_path),
        "candidate_fasta": candidate_fasta,
        "strict_target_fasta_path": str(strict_target_path),
        "strict_target_fasta": strict_target_meta,
        "verified_target_fasta_path": str(verified_target_path),
        "verified_target_fasta": verified_target_meta,
    }


def _iter_parsed_mmseqs_chunks(
    path: str | Path,
    *,
    columns: Sequence[str] = SPAN_COLUMNS,
    chunk_size: int = 4000,
) -> Iterable[list[dict[str, Any]]]:
    core = _load_base()._core
    columns = tuple(columns)
    with Path(path).open(encoding="utf-8", errors="replace") as handle:
        chunk: list[str] = []
        for line in handle:
            if not line.strip():
                continue
            chunk.append(line)
            if len(chunk) >= chunk_size:
                yield core.parse_mmseqs_rows(chunk, columns=columns)
                chunk = []
        if chunk:
            yield core.parse_mmseqs_rows(chunk, columns=columns)


def run_protocol_sequence_searches(
    sequence_assets: Mapping[str, Any],
    *,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    mm_root = PERSIST_ROOT / "mmseqs"
    reference = run_mmseqs_easysearch(
        sequence_assets["candidate_fasta_path"],
        sequence_assets["strict_target_fasta_path"],
        mm_root / "candidates_vs_protected_targets.tsv",
        WORK_DIR / "mmseqs_candidates_vs_protected_tmp",
        meta_path=mm_root / "candidates_vs_protected_targets_meta.json",
        label="candidates_vs_protected_targets",
        action_log=action_log,
    )
    self_search = run_mmseqs_easysearch(
        sequence_assets["candidate_fasta_path"],
        sequence_assets["candidate_fasta_path"],
        mm_root / "prefilter_all_vs_all_self.tsv",
        WORK_DIR / "mmseqs_prefilter_all_vs_all_self_tmp",
        meta_path=mm_root / "prefilter_all_vs_all_self_meta.json",
        extra_flags=("--add-self-matches", "1"),
        label="prefilter_all_vs_all_self",
        action_log=action_log,
    )
    return {"reference_search": reference, "self_search": self_search}


def process_reference_sequence_hits(
    reference_search: Mapping[str, Any],
    reference_variants: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    target_to_variants: dict[str, list[str]] = collections.defaultdict(list)
    for variant in REFERENCE_VARIANTS:
        for target_id in reference_variants[variant]["sequence_target_ids"]:
            target_to_variants[str(target_id)].append(variant)
    rejected: dict[str, dict[str, set[str]]] = {
        variant: {rule: set() for rule in RULE_ORDER}
        for variant in REFERENCE_VARIANTS
    }
    qualifying_rows: dict[str, dict[str, int]] = {
        variant: {rule: 0 for rule in RULE_ORDER}
        for variant in REFERENCE_VARIANTS
    }
    parsed_rows = 0
    for hits in _iter_parsed_mmseqs_chunks(reference_search["output_path"]):
        for hit in hits:
            parsed_rows += 1
            variants = target_to_variants.get(str(hit["target"]))
            if not variants:
                continue
            matched_rules = [
                rule for rule in RULE_ORDER if hit_matches_rule(hit, rule)
            ]
            if not matched_rules:
                continue
            query = str(hit["query"])
            for variant in variants:
                for rule in matched_rules:
                    rejected[variant][rule].add(query)
                    qualifying_rows[variant][rule] += 1
    stats = {
        variant: {
            rule: {
                "qualifying_rows": qualifying_rows[variant][rule],
                "rejected_query_sequences": len(rejected[variant][rule]),
            }
            for rule in RULE_ORDER
        }
        for variant in REFERENCE_VARIANTS
    }
    return {
        "parsed_rows": parsed_rows,
        "target_to_variants_count": len(target_to_variants),
        "rejected_sids": rejected,
        "stats": stats,
    }


def process_self_sequence_hits(
    self_search: Mapping[str, Any],
) -> dict[str, Any]:
    edge_sets: dict[str, set[tuple[str, str]]] = {
        rule: set() for rule in RULE_ORDER
    }
    qualifying_rows = {rule: 0 for rule in RULE_ORDER}
    parsed_rows = 0
    for hits in _iter_parsed_mmseqs_chunks(self_search["output_path"]):
        for hit in hits:
            parsed_rows += 1
            query = str(hit["query"])
            target = str(hit["target"])
            if query == target:
                continue
            matched_rules = [
                rule for rule in RULE_ORDER if hit_matches_rule(hit, rule)
            ]
            if matched_rules:
                pair = (
                    (query, target) if query < target else (target, query)
                )
                for rule in matched_rules:
                    edge_sets[rule].add(pair)
                    qualifying_rows[rule] += 1
    return {
        "parsed_rows": parsed_rows,
        "qualifying_rows": qualifying_rows,
        "edges_by_rule": edge_sets,
        "edge_counts": {
            rule: len(edge_sets[rule]) for rule in RULE_ORDER
        },
    }


def compute_funnel_and_survivors(
    candidates_by_year: Mapping[int, Sequence[Mapping[str, Any]]],
    reference_variants: Mapping[str, Mapping[str, Any]],
    ligand_screen: Mapping[str, Mapping[str, Mapping[str, Any]]],
    rejected_sids: Mapping[str, Mapping[str, set[str]]],
    entry_sids: Mapping[str, Sequence[str]],
) -> dict[str, Any]:
    funnel: dict[str, Any] = {}
    survivors: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for variant in REFERENCE_VARIANTS:
        ref = reference_variants[variant]
        pdb_ref = set(ref["pdb_ids"])
        per_year: dict[str, Any] = {}
        variant_survivors = {
            rule: {year: [] for year in YEAR_RANGE}
            for rule in RULE_ORDER
        }
        for year in sorted(candidates_by_year, reverse=True):
            records = list(candidates_by_year[year])
            pre_lig: list[Mapping[str, Any]] = []
            pdb_excluded = 0
            for record in records:
                if str(record["pdb_id"]).lower() in pdb_ref:
                    pdb_excluded += 1
                else:
                    pre_lig.append(record)
            ligand_excluded = 0
            exact_excluded = 0
            tanimoto_excluded = 0
            post_lig: list[Mapping[str, Any]] = []
            for record in pre_lig:
                info = ligand_screen[variant][str(record["pdb_id"])]
                if info["exact_match"]:
                    exact_excluded += 1
                if info["tanimoto_ge_0.85"]:
                    tanimoto_excluded += 1
                if info["excluded"]:
                    ligand_excluded += 1
                else:
                    post_lig.append(record)
            per_rule = {}
            for rule in RULE_ORDER:
                rejected = rejected_sids[variant][rule]
                sequence_excluded = 0
                novel: list[Mapping[str, Any]] = []
                for record in post_lig:
                    pdb_id = str(record["pdb_id"])
                    if any(sid in rejected for sid in entry_sids[pdb_id]):
                        sequence_excluded += 1
                    else:
                        novel.append(record)
                novel_sids = {
                    sid
                    for record in novel
                    for sid in entry_sids[str(record["pdb_id"])]
                }
                per_rule[rule] = {
                    "sequence_excluded_entries": sequence_excluded,
                    "novel_prefilter_passing_entries": len(novel),
                    "novel_unique_sequences": len(novel_sids),
                }
                variant_survivors[rule][year] = [
                    {
                        "pdb_id": str(record["pdb_id"]),
                        "year": int(year),
                        "sequences": list(
                            entry_sids[str(record["pdb_id"])]
                        ),
                    }
                    for record in novel
                ]
            per_year[str(year)] = {
                "prefilter_passing_entries": len(records),
                "pdb_excluded_entries": pdb_excluded,
                "pre_ligand_filter_entries": len(pre_lig),
                "ligand_exact_match_excluded_entries": exact_excluded,
                "ligand_tanimoto_ge_0.85_excluded_entries": (
                    tanimoto_excluded
                ),
                "ligand_excluded_entries_union": ligand_excluded,
                "post_ligand_filter_entries": len(post_lig),
                "per_rule": per_rule,
            }
        funnel[variant] = {
            "base_scope": ref["base_scope"],
            "includes_existing772_priority313": ref[
                "includes_existing772_priority313"
            ],
            "reference_counts": {
                "pdb_ids": len(ref["pdb_ids"]),
                "ligand_smiles": len(ref["ligand_smiles"]),
                "ligand_inchikeys": len(ref["ligand_inchikeys"]),
                "sequence_target_ids": len(ref["sequence_target_ids"]),
                "sequence_target_sources": ref["sequence_target_sources"],
            },
            "per_year": per_year,
        }
        survivors[variant] = {
            rule: [
                entry
                for year in YEAR_RANGE
                for entry in variant_survivors[rule][year]
            ]
            for rule in RULE_ORDER
        }
    return {"funnel": funnel, "survivors": survivors}


def compute_cluster_analysis(
    survivors: Mapping[str, Mapping[str, Sequence[Mapping[str, Any]]]],
    edges_by_rule: Mapping[str, Iterable[tuple[str, str]]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    cluster_summary: dict[str, Any] = {}
    cluster_full: dict[str, Any] = {}
    for variant in REFERENCE_VARIANTS:
        cluster_summary[variant] = {}
        cluster_full[variant] = {}
        for rule in RULE_ORDER:
            entries = list(survivors[variant][rule])
            result = cumulative_window_clusters(
                entries,
                {rule: list(edges_by_rule[rule])},
                windows=WINDOW_YEARS,
                rules=(rule,),
            )
            for window in WINDOW_ORDER:
                stats = result[window]["per_rule"][rule]
                compact = {
                    key: value
                    for key, value in stats.items()
                    if key != "components"
                }
                compact["top_clusters"] = stats["components"][:5]
                cluster_summary[variant].setdefault(window, {})[rule] = compact
                cluster_full[variant].setdefault(window, {})[rule] = stats[
                    "components"
                ]
    return cluster_summary, cluster_full


def compute_per_year_cluster_contribution(
    survivors: Mapping[str, Mapping[str, Sequence[Mapping[str, Any]]]],
    edges_by_rule: Mapping[str, Iterable[tuple[str, str]]],
    cluster_summary: Mapping[str, Any],
) -> dict[str, Any]:
    """Standalone + snapshot/calendar marginal novel cluster yield per year."""
    out: dict[str, Any] = {}
    years_desc = sorted(YEAR_RANGE, reverse=True)
    for variant in REFERENCE_VARIANTS:
        out[variant] = {}
        for rule in RULE_ORDER:
            entries = list(survivors[variant][rule])
            entry_sequences = {
                str(record["pdb_id"]): [
                    str(sequence) for sequence in record["sequences"]
                ]
                for record in entries
            }
            entries_by_year: dict[int, list[str]] = collections.defaultdict(
                list
            )
            for record in entries:
                entries_by_year[int(record["year"])].append(
                    str(record["pdb_id"])
                )
            per_year: dict[str, Any] = {}
            for year in years_desc:
                standalone = cluster_entries_pure(
                    entry_sequences,
                    edges_by_rule[rule],
                    candidate_entries=entries_by_year.get(year, []),
                    cluster_id_prefix=f"standalone_{year}_{rule}",
                )
                snapshot_window = SNAPSHOT_WINDOW_BY_START_YEAR[year]
                snapshot_current = cluster_summary[variant][
                    snapshot_window
                ][rule]
                if year == 2026:
                    snapshot_newer_clusters = 0
                    snapshot_newer_entries = 0
                else:
                    newer_window = SNAPSHOT_WINDOW_BY_START_YEAR[year + 1]
                    newer_summary = cluster_summary[variant][
                        newer_window
                    ][rule]
                    snapshot_newer_clusters = int(newer_summary["n_clusters"])
                    snapshot_newer_entries = int(newer_summary["n_entries"])
                snapshot_marginal_clusters = (
                    int(snapshot_current["n_clusters"])
                    - snapshot_newer_clusters
                )
                snapshot_marginal_entries = (
                    int(snapshot_current["n_entries"])
                    - snapshot_newer_entries
                )
                if year == 2026:
                    calendar_marginal_clusters = None
                    calendar_marginal_entries = None
                    calendar_standalone_clusters = None
                else:
                    calendar_window = CALENDAR_WINDOW_BY_START_YEAR[year]
                    calendar_current = cluster_summary[variant][
                        calendar_window
                    ][rule]
                    if year == 2025:
                        calendar_newer_clusters = 0
                        calendar_newer_entries = 0
                    else:
                        newer_calendar_window = (
                            CALENDAR_WINDOW_BY_START_YEAR[year + 1]
                        )
                        newer_calendar = cluster_summary[variant][
                            newer_calendar_window
                        ][rule]
                        calendar_newer_clusters = int(
                            newer_calendar["n_clusters"]
                        )
                        calendar_newer_entries = int(
                            newer_calendar["n_entries"]
                        )
                    calendar_marginal_clusters = (
                        int(calendar_current["n_clusters"])
                        - calendar_newer_clusters
                    )
                    calendar_marginal_entries = (
                        int(calendar_current["n_entries"])
                        - calendar_newer_entries
                    )
                    calendar_standalone_clusters = int(
                        standalone["n_clusters"]
                    )
                per_year[str(year)] = {
                    "true_release_year": year,
                    "standalone_n_entries": int(standalone["n_entries"]),
                    "standalone_n_clusters": int(standalone["n_clusters"]),
                    "standalone_largest_cluster_size": int(
                        standalone["largest_cluster_size"]
                    ),
                    "standalone_singleton_cluster_count": int(
                        standalone["singleton_cluster_count"]
                    ),
                    "snapshot_marginal_n_entries_added": (
                        snapshot_marginal_entries
                    ),
                    "snapshot_marginal_n_clusters_added": (
                        snapshot_marginal_clusters
                    ),
                    "calendar_marginal_n_entries_added": (
                        calendar_marginal_entries
                    ),
                    "calendar_marginal_n_clusters_added": (
                        calendar_marginal_clusters
                    ),
                    "calendar_standalone_n_clusters": (
                        calendar_standalone_clusters
                    ),
                }
            out[variant][rule] = per_year
    return out


def validate_calendar_window_members(
    cluster_full: Mapping[str, Any],
    entry_year_map: Mapping[str, int],
) -> dict[str, Any]:
    """Fail-closed proof that no 2026 PDB enters any *_calendar window."""
    calendar_windows = set(CALENDAR_WINDOW_ORDER)
    checked_windows = 0
    checked_components = 0
    checked_members = 0
    for variant, windows in cluster_full.items():
        for window, per_rule in windows.items():
            if window not in calendar_windows:
                continue
            checked_windows += 1
            allowed_years = set(WINDOW_YEARS[window])
            if 2026 in allowed_years:
                raise RuntimeError(f"calendar_window_includes_2026:{window}")
            for rule, components in per_rule.items():
                for component in components:
                    checked_components += 1
                    for member in component["members"]:
                        checked_members += 1
                        year = entry_year_map.get(str(member))
                        if year is None:
                            raise RuntimeError(
                                f"calendar_window_unknown_member:"
                                f"{variant}:{window}:{rule}:{member}"
                            )
                        if int(year) == 2026 or int(year) not in allowed_years:
                            raise RuntimeError(
                                f"calendar_window_year_leak:"
                                f"{variant}:{window}:{rule}:{member}:year={year}"
                            )
    return {
        "calendar_windows_checked": checked_windows,
        "calendar_window_components_checked": checked_components,
        "calendar_window_members_checked": checked_members,
        "no_2026_entries_in_calendar_windows": True,
    }


def _compact_yield_distribution_row(
    rho: float, summary: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "rho": float(rho),
        "n_clusters": int(summary["n_clusters"]),
        "expected_k": summary["expected_k"],
        "std_k": summary["std_k"],
        "pi_95": list(summary["pi_95"]),
        "median_k": int(summary["median_k"]),
        "prob_ge_100": summary["prob_ge_100"],
        "prob_ge_120": summary["prob_ge_120"],
        "prob_ge_150": summary["prob_ge_150"],
        "pmf_sum": summary["pmf_sum"],
    }


def compute_yield_distribution_sensitivity(
    cluster_summary: Mapping[str, Any],
    empirical_rates: Mapping[str, Any],
    *,
    variants: Sequence[str] = PRIMARY_REFERENCE_VARIANTS,
    rhos: Sequence[float] = RHOS,
) -> dict[str, Any]:
    """Exact Poisson-Binomial yield distribution across rho sensitivity grid."""
    out: dict[str, Any] = {}
    for variant in variants:
        base_scope = (
            "strict_current_g4_scope"
            if variant.startswith("strict_current_g4_scope")
            else "verified_g4_scope"
        )
        out[variant] = {}
        for window in WINDOW_ORDER:
            out[variant][window] = {}
            for rule in RULE_ORDER:
                hist = cluster_summary[variant][window][rule][
                    "cluster_size_histogram"
                ]
                sizes = [
                    int(k)
                    for k, count in hist.items()
                    for _ in range(int(count))
                ]
                per_scenario: dict[str, Any] = {}
                for scenario in YIELD_SCENARIOS:
                    p_entry = float(
                        empirical_rates["scenarios"][base_scope][rule][
                            scenario
                        ]["p_entry"]
                    )
                    rows = []
                    for rho in rhos:
                        cluster_probs = [
                            cluster_survival_prob_betabinomial(
                                k, p_entry, float(rho)
                            )
                            for k in sizes
                        ]
                        summary = exact_poisson_binomial_summary(
                            cluster_probs
                        )
                        rows.append(
                            _compact_yield_distribution_row(
                                float(rho), summary
                            )
                        )
                    per_scenario[scenario] = {
                        "p_entry": p_entry,
                        "rho_sensitivity": rows,
                    }
                out[variant][window][rule] = per_scenario
    return out


def quantify_unaudited_327(
    candidates_by_year: Mapping[int, Sequence[Mapping[str, Any]]],
    sequence_assets: Mapping[str, Any],
    edges_by_rule: Mapping[str, Iterable[tuple[str, str]]],
    reference_variants: Mapping[str, Mapping[str, Any]],
    rejected_sids: Mapping[str, Mapping[str, set[str]]],
    ligand_screen: Mapping[str, Mapping[str, Mapping[str, Any]]],
    bundle: Mapping[str, Any],
) -> dict[str, Any]:
    sets = bundle["sets"]
    # The frozen Stage-1.4 "2025" baseline pool was drawn from the >=2025-01-01
    # cache and therefore actually spans true 2025 + 2026 entries.  Quantify
    # the unaudited 327 on that exact frozen pool, with an explicit year split.
    entries_2025 = list(candidates_by_year[2025]) + list(
        candidates_by_year[2026]
    )
    entry_true_year = {
        str(record["pdb_id"]): int(record["year"])
        for record in entries_2025
    }
    entry_sequences = {
        str(record["pdb_id"]): list(
            sequence_assets["entry_sids"][str(record["pdb_id"])]
        )
        for record in entries_2025
    }
    all_ids = sorted(entry_sequences)
    baseline = (
        sets["existing772_ids"]
        | sets["priority313_ids"]
        | sets["reps39_ids"]
    )
    u327 = set(sets["unaudited_327_ids"])

    def _split_by_true_year(ids: Iterable[str]) -> dict[str, int]:
        counts = {"2025": 0, "2026": 0}
        for pdb_id in ids:
            year = entry_true_year.get(str(pdb_id))
            if year is not None:
                counts[str(year)] += 1
        return counts

    out: dict[str, Any] = {
        "frozen_2025_labeled_pool_true_release_year_split": {
            "pool_definition": (
                "Frozen Stage-1.4 '2025' baseline pool is the >=2025-01-01 "
                "RCSB cache, which spans true 2025 and 2026 release years; "
                "all counts below use that exact frozen pool."
            ),
            "all_prefilter_entries": _split_by_true_year(all_ids),
            "prefilter_366": _split_by_true_year(
                sets["prefilter_366_ids"]
            ),
            "existing772": _split_by_true_year(sets["existing772_ids"]),
            "priority313": _split_by_true_year(sets["priority313_ids"]),
            "reps39": _split_by_true_year(sets["reps39_ids"]),
            "unaudited_327": _split_by_true_year(u327),
        },
        "audited_baseline_union_count": len(baseline),
        "baseline_components": {
            "existing772": len(sets["existing772_ids"]),
            "priority313": len(sets["priority313_ids"]),
            "reps39": len(sets["reps39_ids"]),
            "overlap_772_313": len(
                sets["existing772_ids"] & sets["priority313_ids"]
            ),
            "overlap_any": len(
                sets["existing772_ids"] & sets["priority313_ids"]
            )
            + len(
                (sets["existing772_ids"] | sets["priority313_ids"])
                & sets["reps39_ids"]
            ),
        },
        "unaudited_327_count": len(u327),
        "prefilter_366_count": len(sets["prefilter_366_ids"]),
        "per_rule": {},
    }
    for rule in RULE_ORDER:
        components = cluster_entries_pure(
            entry_sequences,
            edges_by_rule[rule],
            candidate_entries=all_ids,
            cluster_id_prefix=f"all2025_{rule}",
        )["components"]
        member_component: dict[str, set[str]] = {}
        component_map: dict[str, list[str]] = {}
        for component in components:
            cid = component["cluster_id"]
            members = set(component["members"])
            component_map[cid] = sorted(members)
            for member in members:
                member_component[member] = cid
        rule_result: dict[str, Any] = {
            "all_2025_prefilter_entries": len(all_ids),
            "all_2025_clusters": len(components),
            "frozen_pool_true_release_year_split": _split_by_true_year(
                all_ids
            ),
            "scopes": {},
        }
        for scope in PRIMARY_REFERENCE_VARIANTS:
            pdb_ref = set(reference_variants[scope]["pdb_ids"])
            ref_linked: dict[str, bool] = {}
            for record in entries_2025:
                pdb_id = str(record["pdb_id"])
                ref_linked[pdb_id] = bool(
                    pdb_id.lower() in pdb_ref
                    or ligand_screen[scope][pdb_id]["excluded"]
                    or any(
                        sid in rejected_sids[scope][rule]
                        for sid in entry_sequences[pdb_id]
                    )
                )
            u327_component_ids = {
                member_component[pid] for pid in u327
            }
            with_baseline = 0
            without_baseline = 0
            without_baseline_reference_linked = 0
            novel_beyond_baseline_and_reference = 0
            novel_components = []
            u327_entries_in_components = 0
            u327_entries_in_baseline_components = 0
            u327_entries_in_novel_components = 0
            for cid in sorted(u327_component_ids):
                members = component_map[cid]
                u_members = [m for m in members if m in u327]
                u327_entries_in_components += len(u_members)
                has_baseline = any(m in baseline for m in members)
                ref_any = any(ref_linked.get(m, False) for m in members)
                if has_baseline:
                    with_baseline += 1
                    u327_entries_in_baseline_components += len(u_members)
                else:
                    without_baseline += 1
                    if ref_any:
                        without_baseline_reference_linked += 1
                    else:
                        novel_beyond_baseline_and_reference += 1
                        u327_entries_in_novel_components += len(u_members)
                        novel_components.append(
                            {
                                "cluster_id": cid,
                                "n_members": len(members),
                                "u327_members": u_members,
                            }
                        )
            surviving_u327 = sum(
                1 for pid in u327 if not ref_linked[pid]
            )
            rule_result["scopes"][scope] = {
                "components_with_any_u327_entries": len(
                    u327_component_ids
                ),
                "components_with_baseline_member": with_baseline,
                "components_without_baseline_member": without_baseline,
                "components_without_baseline_and_prior_reference_linked": (
                    without_baseline_reference_linked
                ),
                "novel_clusters_beyond_baseline_and_reference": (
                    novel_beyond_baseline_and_reference
                ),
                "u327_entries_in_components": u327_entries_in_components,
                "u327_entries_in_baseline_components": (
                    u327_entries_in_baseline_components
                ),
                "u327_entries_in_novel_components": (
                    u327_entries_in_novel_components
                ),
                "u327_entries_surviving_scope_metadata_filters": (
                    surviving_u327
                ),
                "novel_component_examples": novel_components[:10],
            }
        out["per_rule"][rule] = rule_result
    return out


def _parse_candidate_index_from_stage15_query(query: str) -> int | None:
    text = str(query)
    if not text.startswith("q"):
        return None
    head = text.split("|", 1)[0][1:]
    try:
        return int(head)
    except ValueError:
        return None


def compute_stage15_residual_calibration(
    bundle: Mapping[str, Any],
) -> dict[str, Any]:
    """Measure residual site/LIT survival after metadata filters on Stage1.5 pool."""
    data = bundle["data"]
    base = _load_base()
    from rdkit import DataStructs

    pool = data.get("stage15_unified_pool")
    unified = data["part_b_unified_analysis"]
    scope_sets = data["part_b_g4_scope_sets"]
    if not pool:
        raise FileNotFoundError("missing_stage15_unified_pool")
    entries = list(pool["entries"])
    tsv_path = SUPPLEMENTARY_FROZEN_CACHE_PATHS[
        "stage15_unified_full_local_tsv"
    ]
    out: dict[str, Any] = {"n_pb_pass_unified_pool": len(entries)}
    for scope in SCOPE_ORDER:
        sets = scope_sets[scope]
        pdb_ref = set(sets["pdb_ids"])
        ref_sm = set(sets["ligand_canonical_smiles"])
        ref_ik = set(sets["ligand_inchikeys"])
        target_ids = set(sets["full_target_ids"])
        ref_fps = []
        for smi in sorted(ref_sm):
            fp = base._smiles_fingerprint(smi)
            if fp is not None:
                ref_fps.append(fp)
        pdb_or_lig_rej: set[int] = set()
        for entry in entries:
            j = int(entry["j"])
            if str(entry["pdb_id_lower"]) in pdb_ref:
                pdb_or_lig_rej.add(j)
                continue
            if (
                entry["canonical_smiles"] in ref_sm
                or entry["inchikey"] in ref_ik
            ):
                pdb_or_lig_rej.add(j)
                continue
            fp = base._smiles_fingerprint(entry["canonical_smiles"])
            if fp is not None and ref_fps:
                sims = DataStructs.BulkTanimotoSimilarity(fp, ref_fps)
                if sims and max(sims) >= base.MORGAN_TANIMOTO_MIN:
                    pdb_or_lig_rej.add(j)
        seq_rej = {rule: set() for rule in RULE_ORDER}
        for hits in _iter_parsed_mmseqs_chunks(
            tsv_path, columns=SPAN_COLUMNS
        ):
            for hit in hits:
                if str(hit["target"]) not in target_ids:
                    continue
                j = _parse_candidate_index_from_stage15_query(hit["query"])
                if j is None:
                    continue
                for rule in RULE_ORDER:
                    if hit_matches_rule(hit, rule):
                        seq_rej[rule].add(j)
        modes = unified["leakage_analysis"][scope]["modes"]
        mode_for_rule = {
            RULE_SPAN_B: "span_sensitivity_B_118",
            RULE_SPAN_A: "span_sensitivity_A_120",
            RULE_LOCAL: "span_sensitivity_B_118",
        }
        # Metadata survival is calibrated with the governing Span-B rule;
        # site/LIT attrition conditional on metadata pass is then applied to
        # every clustering/leakage rule (binding-site/LIT attrition is not a
        # function of the sequence-span predicate).
        metadata_rejected = pdb_or_lig_rej | seq_rej[RULE_SPAN_B]
        m_count = len(entries) - len(metadata_rejected)
        if m_count <= 0:
            raise RuntimeError(
                f"invalid_stage15_calibration:{scope}:empty_metadata_pass"
            )
        scope_out = {}
        for rule in RULE_ORDER:
            mode = modes[mode_for_rule[rule]]
            post_lit = int(mode["post_lit_clean_count"])
            pre_lit = int(mode["pre_lit_clean_count"])
            if post_lit > m_count:
                raise RuntimeError(
                    f"invalid_stage15_calibration:{scope}:{rule}:"
                    f"m={m_count},clean={post_lit}"
                )
            scope_out[rule] = {
                "metadata_pass_entries": m_count,
                "pdb_or_ligand_rejected_entries": len(pdb_or_lig_rej),
                "sequence_rejected_entries": len(seq_rej[rule]),
                "sequence_rejected_entries_span_b": len(
                    seq_rej[RULE_SPAN_B]
                ),
                "clean_entries": post_lit,
                "pre_lit_clean_entries": pre_lit,
                "residual_clean_survival_given_metadata": round(
                    post_lit / m_count, 6
                ),
                "site_default_survival_given_metadata": (
                    round(pre_lit / m_count, 6)
                    if rule != RULE_LOCAL
                    else None
                ),
                "lit_pcba_survival_given_pre_lit": (
                    round(post_lit / pre_lit, 6) if pre_lit else None
                ),
                "clean_mode_used": mode_for_rule[rule],
            }
        out[scope] = scope_out
    return out


def compute_empirical_rates(
    bundle: Mapping[str, Any],
) -> dict[str, Any]:
    data = bundle["data"]
    s11 = data["stage1_1_repro_audit"]
    s13 = data["stage1_3_g6_313_feasibility"]
    s14 = data["stage1_4_g6_diversity_audit"]
    unified = data["part_b_unified_analysis"]
    f11 = s11["funnel"]
    n_downloaded_11 = int(f11["candidate_selection"]["downloaded_requested"])
    struct_pass_11 = int(f11["structural_filter"]["struct_pass"])
    pb_pass_11 = int(f11["posebusters_crystal_self_check"]["pass"])
    rows11 = {
        row["base_reason_set"]: row
        for row in s11["unified_span_sequence_sensitivity"]["rows"]
    }
    clean_11_span_b = len(
        rows11["default_strict_mm_site_base"][
            "unified_span_post_lit_clean_pdb_ids"
        ]
    )
    clean_11_span_a = len(
        rows11["short_mode_site_base"][
            "unified_span_post_lit_clean_pdb_ids"
        ]
    )
    pool_313 = len(s13["scope_313"]["priority_313_pdb_ids"])
    pb_313 = int(s13["posebusters"]["pass_count"])
    modes13 = s13["leakage_audit"]["modes"]
    clean_13_span_b = int(
        modes13["span_sensitivity_B_118"]["post_lit_clean_count"]
    )
    clean_13_span_a = int(
        modes13["span_sensitivity_A_120"]["post_lit_clean_count"]
    )
    reps_14 = int(s14["representative_selection"]["selected_count"])
    struct_14 = int(s14["structural_and_posebusters"]["structural_pass_count"])
    pb_14 = int(
        s14["structural_and_posebusters"]["posebusters_pass_count"]
    )
    modes14 = s14["realized_net_clusters_and_leakage"]["modes"]
    clean_14_span_b = int(
        modes14["span_sensitivity_B_118"]["post_lit_clean_count"]
    )
    clean_14_span_a = int(
        modes14["span_sensitivity_A_120"]["post_lit_clean_count"]
    )
    residual = compute_stage15_residual_calibration(bundle)
    p_struct_11 = struct_pass_11 / n_downloaded_11
    p_struct_14 = struct_14 / reps_14
    p_pb_11 = pb_pass_11 / struct_pass_11
    p_pb_14 = pb_14 / struct_14 if struct_14 else 0.0
    scenarios: dict[str, Any] = {}
    residual_by_scope_rule = {
        scope: {
            rule: float(
                residual[scope][rule]["residual_clean_survival_given_metadata"]
            )
            for rule in RULE_ORDER
        }
        for scope in SCOPE_ORDER
    }
    for scope in SCOPE_ORDER:
        scenarios[scope] = {}
        for rule in RULE_ORDER:
            res_here = residual_by_scope_rule[scope][rule]
            res_max = max(
                residual_by_scope_rule["strict_current_g4_scope"][rule],
                residual_by_scope_rule["verified_g4_scope"][rule],
            )
            conservative = entry_probability_from_components(
                p_struct_14, p_pb_11, res_here
            )
            median = entry_probability_from_components(
                p_struct_11, p_pb_11, res_here
            )
            optimistic = entry_probability_from_components(
                p_struct_11, max(p_pb_11, p_pb_14), res_max
            )
            scenarios[scope][rule] = {
                "conservative": {
                    "p_struct": round(p_struct_14, 6),
                    "p_pb_given_struct": round(p_pb_11, 6),
                    "p_residual_clean_given_metadata": round(res_here, 6),
                    "p_entry": round(conservative, 6),
                    "basis": (
                        "Stage1.4 structural 10/39 + Stage1.1 PB 772/837 "
                        "+ scope residual site/LIT survival"
                    ),
                },
                "empirical_median": {
                    "p_struct": round(p_struct_11, 6),
                    "p_pb_given_struct": round(p_pb_11, 6),
                    "p_residual_clean_given_metadata": round(res_here, 6),
                    "p_entry": round(median, 6),
                    "basis": (
                        "Stage1.1 structural 837/2800 (29.9%) + Stage1.1 "
                        "PB 772/837 (92.2%) + scope residual site/LIT survival"
                    ),
                },
                "optimistic": {
                    "p_struct": round(p_struct_11, 6),
                    "p_pb_given_struct": round(max(p_pb_11, p_pb_14), 6),
                    "p_residual_clean_given_metadata": round(res_max, 6),
                    "p_entry": round(optimistic, 6),
                    "basis": (
                        "Stage1.1 structural 29.9% + Stage1.4 PB 10/10 upper "
                        "bound + max strict/verified residual site/LIT"
                    ),
                },
            }
    upper_bounds = unified.get("upper_bounds") or {}
    audited_baseline = {
        "strict_current_g4_scope": {
            "pb_pass_unified_pool": int(
                unified["leakage_analysis"]["strict_current_g4_scope"][
                    "n_pb_pass"
                ]
            ),
            "span_b_single_policy_max_clusters": int(
                upper_bounds["span"]["strict_current_g4_scope"][
                    "max_single_mode_clusters"
                ]
            ),
            "span_a_single_policy_clusters": int(
                upper_bounds["span"]["strict_current_g4_scope"][
                    "single_mode_clusters"
                ]["span_sensitivity_A_120"]
            ),
            "span_union_all_clean_modes_clusters": int(
                upper_bounds["span"]["strict_current_g4_scope"][
                    "union_all_clean_modes_clusters"
                ]
            ),
            "local_b_single_policy_max_clusters": int(
                upper_bounds["local"]["strict_current_g4_scope"][
                    "max_single_mode_clusters"
                ]
            ),
            "local_union_all_clean_modes_clusters": int(
                upper_bounds["local"]["strict_current_g4_scope"][
                    "union_all_clean_modes_clusters"
                ]
            ),
            "clean_candidate_union_count": int(
                upper_bounds["span"]["strict_current_g4_scope"][
                    "union_all_clean_modes_clean_candidates"
                ]
            ),
        },
        "verified_g4_scope": {
            "pb_pass_unified_pool": int(
                unified["leakage_analysis"]["verified_g4_scope"][
                    "n_pb_pass"
                ]
            ),
            "span_b_single_policy_max_clusters": int(
                upper_bounds["span"]["verified_g4_scope"][
                    "max_single_mode_clusters"
                ]
            ),
            "span_a_single_policy_clusters": int(
                upper_bounds["span"]["verified_g4_scope"][
                    "single_mode_clusters"
                ]["span_sensitivity_A_120"]
            ),
            "span_union_all_clean_modes_clusters": int(
                upper_bounds["span"]["verified_g4_scope"][
                    "union_all_clean_modes_clusters"
                ]
            ),
            "local_b_single_policy_max_clusters": int(
                upper_bounds["local"]["verified_g4_scope"][
                    "max_single_mode_clusters"
                ]
            ),
            "local_union_all_clean_modes_clusters": int(
                upper_bounds["local"]["verified_g4_scope"][
                    "union_all_clean_modes_clusters"
                ]
            ),
            "clean_candidate_union_count": int(
                upper_bounds["span"]["verified_g4_scope"][
                    "union_all_clean_modes_clean_candidates"
                ]
            ),
        },
        "sealed_r5_locked_complex_count": 0,
    }
    return {
        "stage1_1": {
            "downloaded_candidates": n_downloaded_11,
            "structural_pass": struct_pass_11,
            "posebusters_pass": pb_pass_11,
            "structural_pass_rate": round(p_struct_11, 6),
            "pb_given_struct_rate": round(p_pb_11, 6),
            "span_b_clean_entries": clean_11_span_b,
            "span_a_clean_entries": clean_11_span_a,
            "span_b_clean_given_pb": round(
                clean_11_span_b / pb_pass_11, 6
            ),
            "span_b_clean_clusters_baseline": 47,
        },
        "stage1_3": {
            "priority_pool": pool_313,
            "posebusters_pass": pb_313,
            "span_b_clean_entries": clean_13_span_b,
            "span_a_clean_entries": clean_13_span_a,
            "span_b_clean_given_pb": round(clean_13_span_b / pb_313, 6),
            "span_b_new_independent_clusters": int(
                next(
                    row
                    for row in s13["cluster_net_increment"]["baseline_rows"]
                    if row["baseline_key"] == "span_sensitivity_B_118"
                )["sensitivity_cluster_counts_by_rule"][
                    "canonical_unified_span_ge_0.80_fident_ge_0.30"
                ]["new_independent_clusters"]
            ),
        },
        "stage1_4": {
            "representatives": reps_14,
            "structural_pass": struct_14,
            "posebusters_pass": pb_14,
            "structural_pass_rate": round(p_struct_14, 6),
            "span_b_clean_entries": clean_14_span_b,
            "span_a_clean_entries": clean_14_span_a,
            "span_b_new_independent_clusters": int(
                modes14["span_sensitivity_B_118"][
                    "new_independent_clusters_post_lit"
                ]
            ),
        },
        "stage1_5_unified_audited_baseline": audited_baseline,
        "stage1_5_residual_calibration": residual,
        "scenarios": scenarios,
        "frozen_2024_sensitivity_reference": bundle[
            "frozen_2024_reference"
        ],
    }


def compute_window_projections(
    cluster_summary: Mapping[str, Any],
    empirical_rates: Mapping[str, Any],
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for variant in REFERENCE_VARIANTS:
        base_scope = (
            "strict_current_g4_scope"
            if variant.startswith("strict_current_g4_scope")
            else "verified_g4_scope"
        )
        out[variant] = {}
        for window in WINDOW_ORDER:
            out[variant][window] = {}
            for rule in RULE_ORDER:
                hist = cluster_summary[variant][window][rule][
                    "cluster_size_histogram"
                ]
                sizes = [
                    int(k)
                    for k, count in hist.items()
                    for _ in range(int(count))
                ]
                per_scenario = {}
                for scenario in (
                    "conservative",
                    "empirical_median",
                    "optimistic",
                ):
                    p_entry = empirical_rates["scenarios"][base_scope][
                        rule
                    ][scenario]["p_entry"]
                    projection = project_cluster_yield(sizes, p_entry)
                    projection.pop("by_k", None)
                    per_scenario[scenario] = projection
                out[variant][window][rule] = per_scenario
    return out


def derive_recommendation(
    projections: Mapping[str, Any],
    empirical_rates: Mapping[str, Any],
    yield_sensitivity: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate target/hard-min reliability with exact tails + rho sensitivity.

    Expectation ``E[K] < 150`` is an expected-yield statement only and does
    not mathematically rule out ``K >= 150``; exact tail probabilities and
    within-cluster correlation sensitivity are reported alongside every
    projected window.
    """
    selected_rhos = (0.0, 0.5, 1.0)

    def _compact_rho_block(
        variant: str, window: str, rule: str
    ) -> dict[str, Any] | None:
        if yield_sensitivity is None:
            return None
        block = (
            (yield_sensitivity.get(variant) or {})
            .get(window, {})
            .get(rule)
        )
        if not block:
            return None
        compact: dict[str, Any] = {}
        for scenario in YIELD_SCENARIOS:
            scenario_block = block.get(scenario) or {}
            rows = [
                {
                    key: row[key]
                    for key in (
                        "rho",
                        "n_clusters",
                        "expected_k",
                        "std_k",
                        "pi_95",
                        "median_k",
                        "prob_ge_100",
                        "prob_ge_120",
                        "prob_ge_150",
                    )
                }
                for row in (scenario_block.get("rho_sensitivity") or [])
                if float(row.get("rho", -1.0)) in selected_rhos
            ]
            compact[scenario] = {
                "p_entry": scenario_block.get("p_entry"),
                "rho_sensitivity": rows,
            }
        return compact

    table = {}
    for window in WINDOW_ORDER:
        per_rule = {}
        for rule in RULE_ORDER:
            proj = projections["strict_current_g4_scope"][window][rule]
            per_rule[rule] = {
                scenario: proj[scenario]["expected_realized_clusters"]
                for scenario in YIELD_SCENARIOS
            }
        span_b = per_rule[RULE_SPAN_B]
        table[window] = {
            "cutoff": WINDOW_CUTOFF_LABEL[window],
            "window_kind": WINDOW_KIND[window],
            "years": list(WINDOW_YEARS[window]),
            "projected_realized_clusters_strict_span_b": span_b,
            "reaches_150_conservative": span_b["conservative"] >= 150.0,
            "reaches_150_empirical_median": (
                span_b["empirical_median"] >= 150.0
            ),
            "reaches_150_optimistic": span_b["optimistic"] >= 150.0,
            "hard_min_100_margin_20pct_conservative": (
                span_b["conservative"] >= 120.0
            ),
            "hard_min_100_margin_20pct_median": (
                span_b["empirical_median"] >= 120.0
            ),
            "per_rule": per_rule,
        }
        rho_block = _compact_rho_block(
            "strict_current_g4_scope", window, RULE_SPAN_B
        )
        if rho_block is not None:
            table[window][
                "strict_span_b_exact_yield_by_rho"
            ] = rho_block
    verified_table = {}
    for window in WINDOW_ORDER:
        proj = projections["verified_g4_scope"][window][RULE_SPAN_B]
        verified_table[window] = {
            "cutoff": WINDOW_CUTOFF_LABEL[window],
            "window_kind": WINDOW_KIND[window],
            "years": list(WINDOW_YEARS[window]),
            "projected_realized_clusters": {
                scenario: proj[scenario]["expected_realized_clusters"]
                for scenario in YIELD_SCENARIOS
            },
            "reaches_150_empirical_median": (
                proj["empirical_median"]["expected_realized_clusters"]
                >= 150.0
            ),
            "reaches_150_optimistic": (
                proj["optimistic"]["expected_realized_clusters"] >= 150.0
            ),
        }
        rho_block_verified = _compact_rho_block(
            "verified_g4_scope", window, RULE_SPAN_B
        )
        if rho_block_verified is not None:
            verified_table[window][
                "verified_span_b_exact_yield_by_rho"
            ] = rho_block_verified

    selected_cutoff_for_150 = None
    selected_window_for_150 = None
    selected_cutoff_for_100_margin_median = None
    selected_window_for_100_margin_median = None
    selected_cutoff_for_100_margin_conservative = None
    selected_window_for_100_margin_conservative = None
    selected_cutoff_for_100_margin_optimistic = None
    selected_window_for_100_margin_optimistic = None
    criterion = None
    for window in WINDOW_ORDER:
        row = table[window]
        p = row["projected_realized_clusters_strict_span_b"]
        if selected_cutoff_for_150 is None and row[
            "reaches_150_empirical_median"
        ]:
            selected_cutoff_for_150 = row["cutoff"]
            selected_window_for_150 = window
            criterion = (
                "minimum window whose strict_current_g4_scope Span-B "
                "empirical-median expected realized clusters at rho=0 >= 150 "
                "(expectation-only criterion; exact tails reported separately)"
            )
        if (
            selected_cutoff_for_100_margin_median is None
            and row["hard_min_100_margin_20pct_median"]
        ):
            selected_cutoff_for_100_margin_median = row["cutoff"]
            selected_window_for_100_margin_median = window
        if (
            selected_cutoff_for_100_margin_conservative is None
            and row["hard_min_100_margin_20pct_conservative"]
        ):
            selected_cutoff_for_100_margin_conservative = row["cutoff"]
            selected_window_for_100_margin_conservative = window
        if (
            selected_cutoff_for_100_margin_optimistic is None
            and p["optimistic"] >= 120.0
        ):
            selected_cutoff_for_100_margin_optimistic = row["cutoff"]
            selected_window_for_100_margin_optimistic = window
    recommended_cutoff = selected_cutoff_for_100_margin_median

    def _tail_text(window: str, scenario: str) -> str:
        if yield_sensitivity is None:
            return "unavailable"
        rows = (
            yield_sensitivity["strict_current_g4_scope"][window][
                RULE_SPAN_B
            ][scenario]["rho_sensitivity"]
        )
        by_rho = {round(float(row["rho"]), 2): row for row in rows}
        r0 = by_rho.get(0.0)
        r50 = by_rho.get(0.5)
        r100 = by_rho.get(1.0)
        if r0 is None or r50 is None or r100 is None:
            return "unavailable"
        return (
            f"E[K]={r0['expected_k']:.3f}, PI95={r0['pi_95']}, "
            f"P>=100/120/150={r0['prob_ge_100']:.5g}/"
            f"{r0['prob_ge_120']:.5g}/{r0['prob_ge_150']:.5g} at rho=0.0; "
            f"E[K]={r50['expected_k']:.3f}, "
            f"P>=100/120/150={r50['prob_ge_100']:.5g}/"
            f"{r50['prob_ge_120']:.5g}/{r50['prob_ge_150']:.5g} at rho=0.50; "
            f"E[K]={r100['expected_k']:.3f}, "
            f"P>=100/120/150={r100['prob_ge_100']:.5g}/"
            f"{r100['prob_ge_120']:.5g}/{r100['prob_ge_150']:.5g} at rho=1.0"
        )

    tail_calendar = _tail_text("2021_2025_calendar", "empirical_median")
    tail_snapshot = _tail_text("2021_2026_snapshot", "empirical_median")
    correlation_caveat = (
        "E[K] < 150 is an expectation-only shortfall and does NOT "
        "mathematically rule out K >= 150; exact tail probabilities and 95% "
        "prediction intervals are reported instead. Even the >=100 hard "
        "minimum is NOT guaranteed under moderate-to-high intra-cluster "
        "correlation (rho >= 0.50) for 2021-2025 calendar or 2021-2026 "
        "snapshot: "
        f"2021_2025_calendar strict Span-B empirical-median {tail_calendar}; "
        f"2021_2026_snapshot strict Span-B empirical-median {tail_snapshot}."
    )
    if selected_cutoff_for_150 is not None:
        verdict = (
            "PROTOCOL_V2_MINIMUM_WINDOW_"
            + str(selected_window_for_150)
            + "_HAS_RHO0_EXPECTED_EK_GE_150_SPAN_B_STRICT; "
            "TAIL_PROBABILITIES_AND_RHO_SENSITIVITY_REPORTED_SEPARATELY"
        )
        reliability_note = (
            "Selected window has rho=0 expected realized clusters >=150 in "
            "the strict_current_g4_scope Span-B empirical-median scenario; "
            "expectation is not a guarantee. " + correlation_caveat
        )
    elif recommended_cutoff is not None:
        verdict = (
            "PROTOCOL_V2_NO_WINDOW_THROUGH_2021_HAS_RHO0_EXPECTED_EK_GE_150_"
            "SPAN_B_STRICT; 150_IS_NOT_MATHEMATICALLY_RULED_OUT; "
            + recommended_cutoff[:4]
            + "_SNAPSHOT_WINDOW_CLEARS_120_EXPECTED_YIELD_MARGIN_MEDIAN_ONLY"
        )
        reliability_note = (
            "No evaluated window through 2021 has rho=0 expected realized "
            "clusters >=150 under strict_current_g4_scope Span-B in any "
            "scenario, but that expectation-only shortfall does not "
            "mathematically rule out K >= 150 because the count distribution "
            "has nonzero right tail. "
            f"Earliest cutoff/window clearing the >=100 hard minimum with "
            f">20% margin (E[K]>=120) in the empirical-median scenario is "
            f"{recommended_cutoff} ({selected_window_for_100_margin_median}); "
            "it still misses E[K]>=150 and misses E[K]>=120 in the "
            "conservative scenario. "
            + correlation_caveat
        )
    else:
        verdict = (
            "PROTOCOL_V2_NO_WINDOW_THROUGH_2021_CLEARS_120_EXPECTED_YIELD_"
            "MARGIN_SPAN_B_STRICT; 150_NOT_MATHEMATICALLY_RULED_OUT; "
            "GE100_NOT_GUARANTEED_AT_RHO_GE_0.50"
        )
        reliability_note = (
            "No evaluated window through 2021 clears the >=100 hard minimum "
            "with >20% expected-yield margin under strict_current_g4_scope "
            "Span-B. " + correlation_caveat
        )
    if criterion is None:
        criterion = (
            "no evaluated window through 2021 reaches rho=0 expected "
            "realized clusters >=150 under strict_current_g4_scope Span-B; "
            "earliest >=120 expected-yield margin window reported separately; "
            "exact tails and rho sensitivity reported for all windows"
        )
    return {
        "governing_scope": "strict_current_g4_scope",
        "primary_rule": RULE_SPAN_B,
        "target_independent_clusters": TARGET_INDEPENDENT_CLUSTERS,
        "hard_min_independent_clusters": HARD_MIN_INDEPENDENT_CLUSTERS,
        "hard_min_with_20pct_margin": 120,
        "expectation_is_not_proof_of_unattainability": True,
        "intra_cluster_correlation_rho_grid": list(RHOS),
        "audited_v1_strict_span_b_clusters": empirical_rates[
            "stage1_5_unified_audited_baseline"
        ]["strict_current_g4_scope"]["span_b_single_policy_max_clusters"],
        "audited_v1_strict_union_clusters": empirical_rates[
            "stage1_5_unified_audited_baseline"
        ]["strict_current_g4_scope"][
            "span_union_all_clean_modes_clusters"
        ],
        "window_table_strict_span_b": table,
        "window_table_verified_scope_sensitivity_span_b": verified_table,
        "selected_cutoff": recommended_cutoff,
        "selected_window": selected_window_for_100_margin_median,
        "selected_cutoff_for_150": selected_cutoff_for_150,
        "selected_window_for_150": selected_window_for_150,
        "minimum_cutoff_100_hard_min_20pct_margin_empirical_median": (
            selected_cutoff_for_100_margin_median
        ),
        "minimum_window_100_hard_min_20pct_margin_empirical_median": (
            selected_window_for_100_margin_median
        ),
        "minimum_cutoff_100_hard_min_20pct_margin_conservative": (
            selected_cutoff_for_100_margin_conservative
        ),
        "minimum_window_100_hard_min_20pct_margin_conservative": (
            selected_window_for_100_margin_conservative
        ),
        "minimum_cutoff_100_hard_min_20pct_margin_optimistic": (
            selected_cutoff_for_100_margin_optimistic
        ),
        "minimum_window_100_hard_min_20pct_margin_optimistic": (
            selected_window_for_100_margin_optimistic
        ),
        "selection_criterion": criterion,
        "reliability_note": reliability_note,
        "verdict": verdict,
    }


def _compact_search_meta(meta: Mapping[str, Any]) -> dict[str, Any]:
    keys = (
        "schema_version",
        "label",
        "mmseqs_release",
        "mmseqs_binary",
        "mmseqs_binary_sha256",
        "query_fasta",
        "query_fasta_sha256",
        "query_seq_count",
        "target_fasta",
        "target_fasta_sha256",
        "target_seq_count",
        "params",
        "format_output",
        "threads",
        "rows",
        "output_path",
        "output_sha256",
        "elapsed_sec",
        "cache_reused",
    )
    return {key: meta.get(key) for key in keys}


def _window_funnel_counts(
    funnel_variant: Mapping[str, Any], window: str
) -> dict[str, Any]:
    years = [str(year) for year in WINDOW_YEARS[window]]
    per_year = funnel_variant["per_year"]
    totals = {
        "prefilter_passing_entries": 0,
        "pdb_excluded_entries": 0,
        "pre_ligand_filter_entries": 0,
        "ligand_exact_match_excluded_entries": 0,
        "ligand_tanimoto_ge_0.85_excluded_entries": 0,
        "ligand_excluded_entries_union": 0,
        "post_ligand_filter_entries": 0,
    }
    rule_totals = {
        rule: {
            "sequence_excluded_entries": 0,
            "novel_prefilter_passing_entries": 0,
        }
        for rule in RULE_ORDER
    }
    for year in years:
        row = per_year.get(year) or {}
        for key in totals:
            totals[key] += int(row.get(key) or 0)
        for rule in RULE_ORDER:
            rule_row = (row.get("per_rule") or {}).get(rule) or {}
            rule_totals[rule][
                "sequence_excluded_entries"
            ] += int(rule_row.get("sequence_excluded_entries") or 0)
            rule_totals[rule][
                "novel_prefilter_passing_entries"
            ] += int(rule_row.get("novel_prefilter_passing_entries") or 0)
    return {"years": WINDOW_YEARS[window], "totals": totals, "per_rule": rule_totals}


def _compact_cluster_summary(
    summary: Mapping[str, Any],
    *,
    include_top: bool,
) -> dict[str, Any]:
    out = {
        "n_entries": summary["n_entries"],
        "n_clusters": summary["n_clusters"],
        "cluster_size_histogram": summary["cluster_size_histogram"],
        "largest_cluster_size": summary["largest_cluster_size"],
        "mean_cluster_size": summary["mean_cluster_size"],
        "singleton_cluster_count": summary["singleton_cluster_count"],
        "qualifying_sequence_edges_considered": summary[
            "qualifying_sequence_edges_considered"
        ],
    }
    if include_top:
        out["top_clusters"] = [
            {
                "cluster_id": cluster["cluster_id"],
                "size": cluster["size"],
                "members_preview": cluster["members"][:20],
            }
            for cluster in (summary.get("top_clusters") or [])[:5]
        ]
    return out


def assemble_evidence(
    *,
    bundle: Mapping[str, Any],
    fetched_metadata: Mapping[int, Mapping[str, Any]],
    candidates_by_year: Mapping[int, Sequence[Mapping[str, Any]]],
    reference_variants: Mapping[str, Mapping[str, Any]],
    ligand_result: Mapping[str, Any],
    sequence_assets: Mapping[str, Any],
    searches: Mapping[str, Any],
    reference_hit_result: Mapping[str, Any],
    self_hit_result: Mapping[str, Any],
    funnel_result: Mapping[str, Any],
    cluster_summary: Mapping[str, Any],
    unaudited_327: Mapping[str, Any],
    empirical_rates: Mapping[str, Any],
    projections: Mapping[str, Any],
    recommendation: Mapping[str, Any],
    data_snapshot_metadata: Mapping[str, Any] | None = None,
    yield_sensitivity: Mapping[str, Any] | None = None,
    per_year_cluster_contribution: Mapping[str, Any] | None = None,
    calendar_window_validation: Mapping[str, Any] | None = None,
    hashes_after: Mapping[str, Any],
    guard_before: Mapping[str, Any],
    guard_after: Mapping[str, Any],
    action_log: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    frozen_before = bundle["hashes_before"]
    frozen_unchanged = {}
    for key, before in frozen_before.items():
        after = hashes_after.get(key) or {}
        frozen_unchanged[key] = bool(
            before.get("sha256") is not None
            and before.get("sha256") == after.get("sha256")
        )
    snapshot_metadata = (
        dict(data_snapshot_metadata)
        if data_snapshot_metadata is not None
        else compute_data_snapshot_metadata(
            bundle, fetched_metadata=fetched_metadata
        )
    )
    snapshot_max_date = snapshot_metadata[
        "snapshot_max_initial_release_date"
    ]
    ids_2026 = {
        str(record["pdb_id"])
        for record in (candidates_by_year.get(2026) or [])
    }
    window_results = {}
    for window in WINDOW_ORDER:
        window_kind = WINDOW_KIND[window]
        includes_2026 = 2026 in WINDOW_YEARS[window]
        window_end = (
            CALENDAR_WINDOW_END
            if window_kind == "calendar_bounded"
            else snapshot_max_date
        )
        per_variant = {}
        for variant in REFERENCE_VARIANTS:
            funnel_counts = _window_funnel_counts(
                funnel_result["funnel"][variant], window
            )
            per_rule = {}
            for rule in RULE_ORDER:
                summary = cluster_summary[variant][window][rule]
                include_top = (
                    variant in PRIMARY_REFERENCE_VARIANTS
                    and rule == RULE_SPAN_B
                )
                compact_clusters = _compact_cluster_summary(
                    summary, include_top=include_top
                )
                if window_kind == "calendar_bounded" and include_top:
                    for top_cluster in compact_clusters.get(
                        "top_clusters"
                    ) or []:
                        leaked = sorted(
                            set(top_cluster.get("members_preview") or [])
                            & ids_2026
                        )
                        if leaked:
                            raise RuntimeError(
                                f"calendar_window_top_cluster_2026_leak:"
                                f"{window}:{variant}:{rule}:{leaked[:10]}"
                            )
                per_rule[rule] = {
                    "funnel": {
                        **funnel_counts["totals"],
                        "sequence_excluded_entries": funnel_counts[
                            "per_rule"
                        ][rule]["sequence_excluded_entries"],
                        "novel_prefilter_passing_entries": funnel_counts[
                            "per_rule"
                        ][rule]["novel_prefilter_passing_entries"],
                    },
                    "clusters": compact_clusters,
                    "projected_realized_clusters": projections[variant][
                        window
                    ][rule],
                }
                if (
                    yield_sensitivity is not None
                    and variant in yield_sensitivity
                    and window in yield_sensitivity[variant]
                    and rule in yield_sensitivity[variant][window]
                ):
                    per_rule[rule][
                        "exact_yield_distribution_by_rho"
                    ] = yield_sensitivity[variant][window][rule]
            per_variant[variant] = {
                "reference_definition": {
                    "base_scope": reference_variants[variant]["base_scope"],
                    "includes_existing772_priority313": (
                        reference_variants[variant][
                            "includes_existing772_priority313"
                        ]
                    ),
                    "reference_counts": funnel_result["funnel"][variant][
                        "reference_counts"
                    ],
                },
                "per_rule": per_rule,
            }
        window_results[window] = {
            "cutoff": WINDOW_CUTOFF_LABEL[window],
            "window_kind": window_kind,
            "window_start": WINDOW_CUTOFF_LABEL[window],
            "window_end": window_end,
            "calendar_bounded": window_kind == "calendar_bounded",
            "snapshot_inclusive": window_kind == "snapshot_inclusive",
            "includes_2026": includes_2026,
            "years": list(WINDOW_YEARS[window]),
            "per_variant": per_variant,
        }
    fetched_summary = {}
    for year in FETCH_YEARS:
        meta = fetched_metadata[year]
        fetched_summary[str(year)] = {
            "year": year,
            "window": meta["window"],
            "search_provenance": {
                key: value
                for key, value in meta["search_provenance"].items()
                if key != "response_pages"
            },
            "search_response_pages_count": len(
                meta["search_provenance"]["response_pages"] or []
            ),
            "graphql_provenance": meta["graphql_provenance"],
            "counts": meta["counts"],
            "persistent_cache_path": meta["persistent_cache_path"],
            "persistent_cache_sha256": meta["persistent_cache_sha256"],
        }
    variant_definitions = {}
    for variant in REFERENCE_VARIANTS:
        ref = reference_variants[variant]
        variant_definitions[variant] = {
            "base_scope": ref["base_scope"],
            "includes_existing772_priority313": ref[
                "includes_existing772_priority313"
            ],
            "counts": {
                "pdb_ids": len(ref["pdb_ids"]),
                "ligand_smiles": len(ref["ligand_smiles"]),
                "ligand_inchikeys": len(ref["ligand_inchikeys"]),
                "sequence_target_ids": len(ref["sequence_target_ids"]),
                "sequence_target_sources": ref["sequence_target_sources"],
            },
        }
    per_year = {}
    for variant in REFERENCE_VARIANTS:
        per_year[variant] = funnel_result["funnel"][variant]["per_year"]
    fetched_counts_compact = {
        str(year): fetched_metadata[year]["counts"]
        for year in FETCH_YEARS
    }
    reference_search_meta = _compact_search_meta(
        searches["reference_search"]
    )
    self_search_meta = _compact_search_meta(searches["self_search"])
    evidence = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "worker": WORKER,
        "version": VERSION,
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "generated_at_utc": datetime.datetime.now(
            datetime.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "label": LABEL,
        "proposed_v2_feasibility_only": True,
        "applied_to_stage1": False,
        "applied_to_stage1_evidence": False,
        "applied_to_frozen_stage1_evidence": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "stage2_training_authorized": False,
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "claim_flags": dict(ALL_CLAIM_FLAGS_FALSE),
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
        "runs": {
            "docking_runs_executed": 0,
            "model_inferences_executed": 0,
            "rmsd_evaluations_executed": 0,
        },
        "zero_torch_runtime": _torch_not_imported(),
        "guards": {
            "before": guard_before,
            "after": guard_after,
            "mmcif_downloads": 0,
            "metadata_only": True,
            "vault_writes_performed": False,
            "frozen_caches_unchanged": all(frozen_unchanged.values()),
        },
        "provenance": {
            "frozen_caches": {
                key: {
                    "path": before["path"],
                    "bytes": before["bytes"],
                    "sha256_before": before["sha256"],
                    "sha256_after": (hashes_after.get(key) or {}).get(
                        "sha256"
                    ),
                    "unchanged": frozen_unchanged[key],
                }
                for key, before in frozen_before.items()
            },
            "frozen_cache_hash_checks": bundle["frozen_hash_checks"],
            "prefilter_2025_verification": bundle[
                "prefilter_2025_verification"
            ],
            "prefilter_2024_validation": bundle[
                "prefilter_2024_validation"
            ],
            "scope_set_checks": bundle["scope_checks"],
            "fetched_metadata": fetched_summary,
            "ligand_prefilter_screen": {
                "summary": ligand_result["summary"],
                "morgan_radius": ligand_result["morgan_radius"],
                "morgan_nbits": ligand_result["morgan_nbits"],
                "tanimoto_threshold": ligand_result["tanimoto_threshold"],
                "exact_match_policy": ligand_result["exact_match_policy"],
                "elapsed_sec": ligand_result["elapsed_sec"],
            },
            "sequence_fastas": {
                "candidates_unique_sequences": sequence_assets[
                    "candidate_fasta"
                ],
                "protected_targets_strict_all": sequence_assets[
                    "strict_target_fasta"
                ],
                "protected_targets_verified_scope": sequence_assets[
                    "verified_target_fasta"
                ],
                "all_prefilter_unique_sequence_count": sequence_assets[
                    "unique_sequence_count"
                ],
            },
            "mmseqs2_reference_search": reference_search_meta,
            "mmseqs2_self_search": self_search_meta,
            "mmseqs2_reference_hit_processing": {
                "parsed_rows": reference_hit_result["parsed_rows"],
                "target_to_variants_count": reference_hit_result[
                    "target_to_variants_count"
                ],
                "stats": reference_hit_result["stats"],
            },
            "mmseqs2_self_hit_processing": {
                "parsed_rows": self_hit_result["parsed_rows"],
                "qualifying_rows": self_hit_result["qualifying_rows"],
                "unique_sequence_edges": self_hit_result["edge_counts"],
            },
            "action_count": len(action_log),
            "action_kind_counts": dict(
                collections.Counter(
                    str(record.get("kind")) for record in action_log
                )
            ),
        },
        "methods": {
            "reference_variants": variant_definitions,
            "rule_definitions": RULE_DEFINITIONS,
            "years_covered": [
                2026,
                2025,
                2024,
                2023,
                2022,
                2021,
            ],
            "calendar_bounded_windows": list(CALENDAR_WINDOW_ORDER),
            "snapshot_inclusive_windows": list(SNAPSHOT_WINDOW_ORDER),
            "window_definitions": {
                window: {
                    "kind": WINDOW_KIND[window],
                    "years": list(WINDOW_YEARS[window]),
                    "cutoff": WINDOW_CUTOFF_LABEL[window],
                    "includes_2026": 2026 in WINDOW_YEARS[window],
                }
                for window in WINDOW_ORDER
            },
            "release_year_classification": (
                "Every entry is classified by extract_release_year_strict() "
                "parsing ISO-8601 initial_release_date; the frozen "
                ">=2025-01-01 cache is split into true 2025 vs 2026 buckets "
                "and 2021/2022/2023/2024 caches fail closed on any cross-year "
                "contamination. Calendar-bounded *_calendar windows strictly "
                "exclude 2026; snapshot-inclusive *_snapshot windows include "
                "the frozen partial-2026 cache through "
                "snapshot_max_initial_release_date."
            ),
            "year_2021_extension_reason": (
                "Requirement-4 fallback evaluation: 2022-2025 projected "
                "yields remain below 150 under strict_current_g4_scope "
                "Span-B, so 2021-01-01 was evaluated with the identical "
                "provenance-bound metadata prefilter and leakage rules."
            ),
            "novelty_definition": (
                "Novel prefilter-passing entries must pass exact PDB-ID "
                "exclusion, exact ligand canonical-SMILES/InChIKey or Morgan "
                "ECFP4 r=2/2048 Tanimoto>=0.85 exclusion, and full-chain "
                "MMseqs2 15-6f452 sequence-overlap exclusion against the "
                "scope reference under the rule; cumulative windows self-"
                "cluster surviving novel entries jointly so cross-year "
                "clusters are never double-counted."
            ),
            "prefilter_rule": (
                "Exact frozen Stage-1 ligand prefilter (_prefilter_ligand_ok: "
                "R_free<=0.28, resolution<=2.5A, heavy atoms 10-60, MW "
                "150-750, rotatable bonds 0-15, allowed organic elements, "
                "fully specified stereo, single fragment, excluded "
                "CCD/solvent/buffer/cofactor/sugar/lipid list); zero "
                "weakening."
            ),
            "metadata_sequence_ligand_only": True,
            "no_mmcif_downloads": True,
            "no_docking_training_inference_rmsd": True,
            "no_threshold_weakening": True,
            "tail_probability_method": (
                "Exact deterministic Poisson-Binomial DP convolution over "
                "cluster survival probabilities; no Monte Carlo noise. "
                "95% prediction intervals are exact discrete quantiles and "
                "P(K>=100), P(K>=120), P(K>=150) are exact PMF tail sums."
            ),
            "within_cluster_correlation_model": (
                "Beta-Binomial exchangeable cluster survival with marginal "
                "entry probability p_entry and intra-cluster correlation rho: "
                "rho=0 equals independent entries 1-(1-p)^k; rho=1 equals "
                "perfect correlation where each cluster survives with "
                "probability p regardless of k; intermediate rho uses "
                "alpha=p*(1-rho)/rho, beta=(1-p)*(1-rho)/rho and "
                "P(0 passes)=prod_j (beta+j)/(alpha+beta+j)."
            ),
            "expectation_not_proof_note": (
                "E[K] < 150 is an expectation-only statement and does not "
                "mathematically rule out K >= 150; exact tails, 95% "
                "prediction intervals, and rho sensitivity are reported for "
                "every window."
            ),
        },
        "http_provenance": {
            "endpoints_used": [SEARCH_API_URL, GRAPHQL_URL],
            "mmcif_downloads": 0,
            "max_http_workers": MAX_HTTP_WORKERS,
            "max_mmseqs_threads": MAX_MMSEQS_THREADS,
        },
        "fetched_metadata_counts": fetched_counts_compact,
        "frozen_2024_sensitivity_reference": bundle[
            "frozen_2024_reference"
        ],
        "data_snapshot_metadata": snapshot_metadata,
        "calendar_window_validation": (
            dict(calendar_window_validation)
            if calendar_window_validation is not None
            else {
                "preview_2026_exclusion_enforced_in_evidence_assembly": True
            }
        ),
        "per_year_funnel": per_year,
        "per_year_cluster_contribution": (
            dict(per_year_cluster_contribution)
            if per_year_cluster_contribution is not None
            else {}
        ),
        "intra_cluster_correlation_rho_grid": list(RHOS),
        "exact_yield_distribution_results_location": (
            "window_results[window].per_variant[strict_current_g4_scope|"
            "verified_g4_scope].per_rule[rule].exact_yield_distribution_by_rho"
            "[scenario].rho_sensitivity[]"
        ),
        "window_results": window_results,
        "unaudited_327_quantification": unaudited_327,
        "empirical_attrition_and_projection_model": empirical_rates,
        "recommendation": recommendation,
        "limitations": [
            "PROPOSED_V2_FEASIBILITY_ONLY: metadata + sequence + ligand-"
            "prefilter audit only; zero mmCIF downloads, zero PoseBusters/"
            "structural re-audit of new entries, zero docking/training/"
            "inference/RMSD, locked_v1 absent, vault unsealed, all five "
            "claim flags false, G4/G6 BLOCKED, stage2_training_authorized "
            "false.",
            "Projected realized cluster expectations use cluster-level "
            "1-(1-p_entry)^k at rho=0 (within-cluster independence) with "
            "empirical Stage-1.1/1.3/1.4 structural, PoseBusters 0.3.1, and "
            "residual site/LIT attrition. Exact Poisson-Binomial tails and a "
            "Beta-Binomial intra-cluster correlation sensitivity grid rho in "
            "{0.0,0.25,0.50,0.75,1.0} are reported for every cumulative "
            "window and scenario; under moderate-to-high correlation "
            "(rho>=0.50) even the >=100 hard minimum is not guaranteed for "
            "2021-2025 calendar or 2021-2026 snapshot. E[K]<150 does not "
            "mathematically rule out K>=150; exact tail probabilities are "
            "reported instead.",
            "2026 is a partial-year snapshot frozen at the observed maximum "
            "initial_release_date across the local 2021-2026 caches; "
            "snapshot-inclusive *_snapshot windows cover the frozen cache "
            "through that date and are not complete calendar-year 2026 "
            "coverage. The frozen >=2025-01-01 cache actually spans true "
            "2025 (7151 raw / 1465 prefilter) and 2026 (6995 raw / 1701 "
            "prefilter); all calendar-bounded windows exclude 2026.",
            "Binding-site 3D verification remains PARTIAL_3D_SITE_UNVERIFIED "
            "for the frozen prior/G4 reference fallback; only sequence-level "
            "site default survival is calibrated empirically and used in "
            "projections; no certified 3D-binding-site zero-leakage claim is "
            "made.",
            "2025/2024 frozen caches are consumed read-only and hash-"
            "verified; 2023/2022 (and the 2021-01-01 requirement-4 fallback "
            "extension) RCSB Search+GraphQL metadata are reused from "
            "provenance-bound local caches (binding query SHA-256, field spec "
            "SHA-256, schema v2_provenance_bound) with zero new network calls "
            "and exact frozen prefilter.",
        ],
    }
    return evidence


def render_markdown(evidence: Mapping[str, Any]) -> str:
    lines: list[str] = []
    lines.append(
        "# Step 11 Stage 2.0 W1 — Multi-Year Protocol v2 Feasibility Audit"
    )
    lines.append("")
    lines.append(f"- **schema:** `{evidence['schema_id']}`")
    lines.append(
        f"- **base_commit:** `{evidence['base_commit']}`; "
        f"**branch:** `{evidence['branch']}`"
    )
    lines.append(
        f"- **label:** `{evidence['label']}`; "
        "**applied_to_stage1=false**; **locked_v1_exists=false**; "
        "**vault_sealed=false**; **stage2_training_authorized=false**"
    )
    lines.append(
        "- **G4_STATUS=BLOCKED**; **G6_STATUS=BLOCKED**; "
        "**claim_flags all false**; **zero-torch=true**; "
        "**mmcif_downloads=0**; **docking/training/inference/RMSD=0**"
    )
    rec = evidence["recommendation"]
    lines.append(f"- **verdict:** `{rec['verdict']}`")
    lines.append(f"- **selected cutoff:** `{rec['selected_cutoff']}`")
    lines.append(f"- **selected window:** `{rec.get('selected_window')}`")
    lines.append("")
    lines.append("## 1. Data snapshot metadata & true 2021–2026 release-year split")
    snap = evidence["data_snapshot_metadata"]
    raw_counts = snap["raw_counts_by_true_release_year"]
    pre_counts = snap["prefilter_passing_counts_by_true_release_year"]
    lines.append(
        "| true release year | raw RCSB entries | prefilter-passing entries |"
    )
    lines.append("|---|---:|---:|")
    for year in ("2021", "2022", "2023", "2024", "2025", "2026"):
        lines.append(
            f"| {year} | {raw_counts.get(year)} | {pre_counts.get(year)} |"
        )
    lines.append(
        f"- post-2025 frozen cache (`>=2025-01-01`): "
        f"2025 = `{raw_counts['2025']}` raw / `{pre_counts['2025']}` prefilter, "
        f"2026 = `{raw_counts['2026']}` raw / `{pre_counts['2026']}` prefilter; "
        f"total `{snap['post_2025_raw_total']}` raw / "
        f"`{snap['post_2025_prefilter_total']}` prefilter; "
        f"`pct_2026_of_post2025_prefilter` = "
        f"`{snap['pct_2026_of_post2025_prefilter']}%`"
    )
    lines.append(
        f"- `snapshot_max_initial_release_date`: "
        f"`{snap['snapshot_max_initial_release_date']}`"
    )
    lines.append(f"- freeze note: {snap['snapshot_freeze_note']}")
    checks = snap.get("year_contamination_checks") or {}
    lines.append(
        "- strict calendar-year contamination checks (fail-closed): "
        + ", ".join(
            f"{year}=raw:{row.get('raw_records_checked')}/"
            f"prefilter:{row.get('prefilter_records_checked')}"
            for year, row in sorted(checks.items())
        )
    )
    cal_val = evidence.get("calendar_window_validation") or {}
    lines.append(
        "- calendar-window 2026 exclusion validation: "
        f"`{cal_val}`"
    )
    lines.append("")
    lines.append("## 2. Frozen cache + fetched metadata provenance")
    for key, row in evidence["provenance"]["frozen_caches"].items():
        lines.append(
            f"- `{key}`: sha256 `{row['sha256_before']}` "
            f"({row['bytes']} B), unchanged=`{row['unchanged']}`"
        )
    p2025 = evidence["provenance"]["prefilter_2025_verification"]
    p2024 = evidence["provenance"]["prefilter_2024_validation"]
    lines.append(
        f"- frozen >=2025-01-01 prefilter recomputation matches cache: "
        f"`{p2025['rules_match_cached_stage1_prefilter']}` "
        f"({p2025['computed_passing_entries']} entries, "
        f"{p2025['computed_ligand_pass_total']} passing ligands across true "
        "2025+2026)"
    )
    lines.append(
        f"- 2024 prefilter cache checks: "
        f"`{p2024['checks']}` "
        f"({p2024['entries_fetched']} entries, "
        f"{p2024['prefilter_passing_entries']} passing, "
        f"{p2024['prefilter_passing_ligand_total']} ligands)"
    )
    for year in ("2023", "2022", "2021"):
        meta = evidence["provenance"]["fetched_metadata"][year]
        c = meta["counts"]
        lines.append(
            f"- {year} cached metadata: search_total `{c['search_total_count']}`, "
            f"GraphQL `{c['entries_fetched']}` entries "
            f"({meta['graphql_provenance']['n_pages']} pages, "
            f"{meta['graphql_provenance']['total_response_bytes']} B), "
            f"prefilter passing `{c['stage1_prefilter_passing_entries']}` "
            f"/ `{c['stage1_prefilter_passing_ligand_total']}` ligands, "
            f"binding_query_sha256 `{meta['search_provenance']['binding_query_sha256']}`"
        )
    mm = evidence["provenance"]["mmseqs2_reference_search"]
    lines.append(
        f"- MMseqs2 `{mm['mmseqs_release']}` binary sha "
        f"`{mm['mmseqs_binary_sha256']}`; query sha "
        f"`{mm['query_fasta_sha256']}` ({mm['query_seq_count']} seqs); "
        f"target sha `{mm['target_fasta_sha256']}` "
        f"({mm['target_seq_count']} seqs); params `{mm['params']}`; "
        f"threads `{mm['threads']}`; rows `{mm['rows']}`"
    )
    lines.append("")
    lines.append("## 3. Cumulative multi-year window results (calendar vs snapshot)")
    lines.append(
        "Calendar-bounded `*_calendar` windows strictly exclude 2026; "
        "snapshot-inclusive `*_snapshot` windows include the frozen partial "
        "2026 cache through `snapshot_max_initial_release_date`. "
        "Projected values below are expected realized clusters `E[K]` at "
        "`rho=0` (within-cluster independence); `E[K] < 150` is an "
        "expectation-only statement and does NOT mathematically rule out "
        "`K >= 150`. Exact tails and rho sensitivity follow in section 4."
    )
    lines.append("")
    lines.append(
        "| window | kind | scope (reference) | rule | novel entries | "
        "clusters | E[K] conservative | E[K] empirical-median | "
        "E[K] optimistic |"
    )
    lines.append("|---|---|---|---|---:|---:|---:|---:|---:|")
    for window in WINDOW_ORDER:
        wmeta = evidence["window_results"][window]
        for variant in REFERENCE_VARIANTS:
            for rule in RULE_ORDER:
                entry = wmeta["per_variant"][variant]["per_rule"][rule]
                proj = entry["projected_realized_clusters"]
                lines.append(
                    f"| `{window}` | `{wmeta['window_kind']}` | "
                    f"`{variant}` | `{rule}` | "
                    f"{entry['clusters']['n_entries']} | "
                    f"{entry['clusters']['n_clusters']} | "
                    f"{proj['conservative']['expected_realized_clusters']} | "
                    f"{proj['empirical_median']['expected_realized_clusters']} | "
                    f"{proj['optimistic']['expected_realized_clusters']} |"
                )
    lines.append("")
    lines.append(
        "## 4. Exact yield distribution, tail probabilities & within-cluster "
        "correlation sensitivity"
    )
    lines.append(
        "Method: exact deterministic Poisson-Binomial DP convolution over "
        "Beta-Binomial cluster survival probabilities with `rho` in "
        "`[0.0, 0.25, 0.5, 0.75, 1.0]`; zero Monte Carlo noise. `rho=0.0` is "
        "independent-entry optimistic (`1-(1-p)^k`); `rho=1.0` is perfect "
        "within-cluster correlation (`P(cluster survives)=p` regardless of "
        "k). 95% PIs are exact discrete quantiles."
    )
    lines.append(
        "Even the `>=100` hard minimum is NOT guaranteed under moderate-to-"
        "high intra-cluster correlation (`rho >= 0.50`) for `2021_2025_calendar` "
        "or `2021_2026_snapshot`; exact probabilities are reported below and "
        "in JSON for conservative, empirical-median, and optimistic p_entry."
    )
    lines.append("")
    key_windows = ("2021_2025_calendar", "2021_2026_snapshot")
    lines.append(
        "### 4a. Key windows — Span B strict & verified, all scenarios, "
        "`rho` 0.0 / 0.5 / 1.0"
    )
    lines.append(
        "| window | scope | scenario | rho | entries | clusters | E[K] | "
        "95% PI | P(K>=100) | P(K>=120) | P(K>=150) |"
    )
    lines.append(
        "|---|---|---|---:|---:|---:|---:|---|---:|---:|---:|"
    )
    for window in key_windows:
        wmeta = evidence["window_results"][window]
        for variant in PRIMARY_REFERENCE_VARIANTS:
            entry = wmeta["per_variant"][variant]["per_rule"][RULE_SPAN_B]
            n_entries = entry["clusters"]["n_entries"]
            sens = entry["exact_yield_distribution_by_rho"]
            for scenario in YIELD_SCENARIOS:
                rows = {
                    round(float(row["rho"]), 2): row
                    for row in sens[scenario]["rho_sensitivity"]
                }
                for rho in (0.0, 0.5, 1.0):
                    row = rows[rho]
                    lines.append(
                        f"| `{window}` | `{variant}` | `{scenario}` | "
                        f"{rho:.1f} | {n_entries} | {row['n_clusters']} | "
                        f"{row['expected_k']:.4f} | `{row['pi_95']}` | "
                        f"{row['prob_ge_100']:.6g} | "
                        f"{row['prob_ge_120']:.6g} | "
                        f"{row['prob_ge_150']:.6g} |"
                    )
    lines.append("")
    lines.append(
        "### 4b. All windows — Span B empirical-median scenario, "
        "`rho` 0.0 / 0.5 / 1.0"
    )
    lines.append(
        "| window | kind | scope | rho | E[K] | 95% PI | P(K>=100) | "
        "P(K>=120) | P(K>=150) |"
    )
    lines.append("|---|---|---|---:|---:|---|---:|---:|---:|")
    for window in WINDOW_ORDER:
        wmeta = evidence["window_results"][window]
        for variant in PRIMARY_REFERENCE_VARIANTS:
            entry = wmeta["per_variant"][variant]["per_rule"][RULE_SPAN_B]
            rows = {
                round(float(row["rho"]), 2): row
                for row in entry["exact_yield_distribution_by_rho"][
                    "empirical_median"
                ]["rho_sensitivity"]
            }
            for rho in (0.0, 0.5, 1.0):
                row = rows[rho]
                lines.append(
                    f"| `{window}` | `{wmeta['window_kind']}` | "
                    f"`{variant}` | {rho:.1f} | {row['expected_k']:.4f} | "
                    f"`{row['pi_95']}` | {row['prob_ge_100']:.6g} | "
                    f"{row['prob_ge_120']:.6g} | {row['prob_ge_150']:.6g} |"
                )
    lines.append("")
    lines.append("## 5. Per-year leakage funnel (novel entries)")
    lines.append(
        "| year | scope (reference) | prefilter | pre-ligand | post-ligand | "
        "Span B novel | Span A novel | Local novel |"
    )
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for year in (2026, 2025, 2024, 2023, 2022, 2021):
        for variant in REFERENCE_VARIANTS:
            row = evidence["per_year_funnel"][variant][str(year)]
            rules = row["per_rule"]
            lines.append(
                f"| {year} | `{variant}` | "
                f"{row['prefilter_passing_entries']} | "
                f"{row['pre_ligand_filter_entries']} | "
                f"{row['post_ligand_filter_entries']} | "
                f"{rules['span_b']['novel_prefilter_passing_entries']} | "
                f"{rules['span_a']['novel_prefilter_passing_entries']} | "
                f"{rules['local_strict']['novel_prefilter_passing_entries']} |"
            )
    lines.append("")
    lines.append("## 6. Per-year standalone & marginal novel cluster contribution")
    lines.append(
        "Standalone = clustering only that true release year's novel entries. "
        "Snapshot marginal = cluster-count delta when adding that year to all "
        "later years in the snapshot-inclusive line (2026 alone -> +2025 -> "
        "... -> +2021); calendar marginal = same delta along the calendar-"
        "bounded 2025-only -> 2021-2025 line (2026 has no calendar value)."
    )
    lines.append("")
    lines.append(
        "| year | scope (reference) | rule | standalone entries | "
        "standalone clusters | snapshot marginal clusters | "
        "calendar marginal clusters |"
    )
    lines.append("|---|---|---|---:|---:|---:|---:|")
    for year in (2026, 2025, 2024, 2023, 2022, 2021):
        for variant in PRIMARY_REFERENCE_VARIANTS:
            for rule in RULE_ORDER:
                row = evidence["per_year_cluster_contribution"][variant][
                    rule
                ][str(year)]
                lines.append(
                    f"| {year} | `{variant}` | `{rule}` | "
                    f"{row['standalone_n_entries']} | "
                    f"{row['standalone_n_clusters']} | "
                    f"{row['snapshot_marginal_n_clusters_added']} | "
                    f"{row['calendar_marginal_n_clusters_added']} |"
                )
    lines.append("")
    lines.append("## 7. Unaudited 327 / 366 2025-labeled baseline quantification")
    u = evidence["unaudited_327_quantification"]
    split = u.get("frozen_2025_labeled_pool_true_release_year_split") or {}
    lines.append(
        f"- audited baseline union `772 ∪ 313 ∪ 39 reps` = "
        f"`{u['audited_baseline_union_count']}` PDBs; "
        f"frozen '2025'-labeled unaudited 327 entries = "
        f"`{u['unaudited_327_count']}` "
        f"(true release-year split: `{split.get('unaudited_327')}`)"
    )
    lines.append(
        f"- frozen '2025' prefilter-366 true release-year split: "
        f"`{split.get('prefilter_366')}`; all prefilter entries: "
        f"`{split.get('all_prefilter_entries')}`"
    )
    for rule in RULE_ORDER:
        for scope in PRIMARY_REFERENCE_VARIANTS:
            row = u["per_rule"][rule]["scopes"][scope]
            lines.append(
                f"- `{rule}` / `{scope}`: components touching 327 = "
                f"`{row['components_with_any_u327_entries']}`, "
                f"with baseline = `{row['components_with_baseline_member']}`, "
                f"without baseline = `{row['components_without_baseline_member']}`, "
                f"novel beyond baseline + prior reference = "
                f"`{row['novel_clusters_beyond_baseline_and_reference']}`, "
                f"surviving 327 entries = "
                f"`{row['u327_entries_surviving_scope_metadata_filters']}`"
            )
    lines.append("")
    lines.append("## 8. Audited Protocol v1 baseline + attrition model")
    base = evidence["empirical_attrition_and_projection_model"][
        "stage1_5_unified_audited_baseline"
    ]
    lines.append(
        f"- strict_current_g4_scope audited baseline: Span-B max "
        f"`{base['strict_current_g4_scope']['span_b_single_policy_max_clusters']}` "
        f"clusters (union `{base['strict_current_g4_scope']['span_union_all_clean_modes_clusters']}`), "
        f"local union `{base['strict_current_g4_scope']['local_union_all_clean_modes_clusters']}`"
    )
    lines.append(
        f"- verified_g4_scope sensitivity baseline: Span-B max "
        f"`{base['verified_g4_scope']['span_b_single_policy_max_clusters']}` "
        f"clusters (union `{base['verified_g4_scope']['span_union_all_clean_modes_clusters']}`), "
        f"local union `{base['verified_g4_scope']['local_union_all_clean_modes_clusters']}`"
    )
    scen = evidence["empirical_attrition_and_projection_model"]["scenarios"]
    for scope in SCOPE_ORDER:
        for scenario in YIELD_SCENARIOS:
            row = scen[scope][RULE_SPAN_B][scenario]
            lines.append(
                f"- {scope} Span-B {scenario}: p_struct="
                f"{row['p_struct']}, p_pb|struct={row['p_pb_given_struct']}, "
                f"p_residual_clean|metadata="
                f"{row['p_residual_clean_given_metadata']} -> "
                f"p_entry={row['p_entry']}"
            )
    lines.append("")
    lines.append("## 9. Recommendation")
    lines.append(f"- verdict: `{rec['verdict']}`")
    lines.append(f"- selected cutoff: `{rec['selected_cutoff']}`")
    lines.append(f"- selected window: `{rec.get('selected_window')}`")
    lines.append(
        f"- selected cutoff for >=150 (rho=0 expectation): "
        f"`{rec['selected_cutoff_for_150']}`"
    )
    lines.append(
        "- minimum cutoff for >=100 with >20% margin (>=120, rho=0 expectation): "
        f"empirical-median `{rec['minimum_cutoff_100_hard_min_20pct_margin_empirical_median']}`, "
        f"conservative `{rec['minimum_cutoff_100_hard_min_20pct_margin_conservative']}`, "
        f"optimistic `{rec['minimum_cutoff_100_hard_min_20pct_margin_optimistic']}`"
    )
    lines.append(f"- criterion: `{rec['selection_criterion']}`")
    lines.append(f"- reliability note: {rec['reliability_note']}")
    lines.append("")
    lines.append("## 10. Limitations / unknowns")
    for limitation in evidence["limitations"]:
        lines.append(f"- {limitation}")
    lines.append("")
    return "\n".join(lines)


def write_evidence(
    evidence: Mapping[str, Any],
    *,
    json_path: str | Path = EVIDENCE_JSON_PATH,
    md_path: str | Path = EVIDENCE_MD_PATH,
) -> dict[str, Any]:
    json_path = Path(json_path)
    md_path = Path(md_path)
    json_text = json.dumps(evidence, indent=2, sort_keys=False) + "\n"
    data = json_text.encode("utf-8")
    if len(data) >= MAX_EVIDENCE_BYTES:
        raise RuntimeError(
            f"evidence_json_too_large:{len(data)}>={MAX_EVIDENCE_BYTES}"
        )
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_bytes(data)
    markdown = render_markdown(evidence)
    md_path.write_text(markdown, encoding="utf-8")
    return {
        "json_path": str(json_path),
        "json_bytes": len(data),
        "json_sha256": _sha256_bytes(data),
        "markdown_path": str(md_path),
        "markdown_bytes": md_path.stat().st_size,
        "markdown_sha256": _sha256_file(md_path),
        "under_2mib": len(data) < MAX_EVIDENCE_BYTES,
    }


def run_pipeline(
    *,
    write_outputs: bool = True,
) -> dict[str, Any]:
    action_log: list[dict[str, Any]] = []
    guard_before = verify_non_sealing_guard(VAULT_ROOT, action_log)
    bundle = load_frozen_bundle(action_log)
    fetched_metadata = {}
    for year in FETCH_YEARS:
        fetched_metadata[year] = fetch_year_metadata(
            year, action_log=action_log
        )
    candidates_by_year = build_candidate_universe(bundle)
    data_snapshot_metadata = compute_data_snapshot_metadata(
        bundle, fetched_metadata=fetched_metadata
    )
    entry_year_map = {
        str(record["pdb_id"]): int(year)
        for year, records in candidates_by_year.items()
        for record in records
    }
    reference_variants = build_reference_variants(bundle)
    ligand_result = screen_ligands_against_reference_variants(
        candidates_by_year, reference_variants, action_log=action_log
    )
    sequence_assets = prepare_sequence_assets(
        candidates_by_year, bundle
    )
    searches = run_protocol_sequence_searches(
        sequence_assets, action_log=action_log
    )
    reference_hit_result = process_reference_sequence_hits(
        searches["reference_search"], reference_variants
    )
    self_hit_result = process_self_sequence_hits(
        searches["self_search"]
    )
    funnel_result = compute_funnel_and_survivors(
        candidates_by_year,
        reference_variants,
        ligand_result["screen"],
        reference_hit_result["rejected_sids"],
        sequence_assets["entry_sids"],
    )
    cluster_summary, cluster_full = compute_cluster_analysis(
        funnel_result["survivors"], self_hit_result["edges_by_rule"]
    )
    calendar_window_validation = validate_calendar_window_members(
        cluster_full, entry_year_map
    )
    per_year_cluster_contribution = compute_per_year_cluster_contribution(
        funnel_result["survivors"],
        self_hit_result["edges_by_rule"],
        cluster_summary,
    )
    unaudited_327 = quantify_unaudited_327(
        candidates_by_year,
        sequence_assets,
        self_hit_result["edges_by_rule"],
        reference_variants,
        reference_hit_result["rejected_sids"],
        ligand_result["screen"],
        bundle,
    )
    empirical_rates = compute_empirical_rates(bundle)
    projections = compute_window_projections(
        cluster_summary, empirical_rates
    )
    yield_sensitivity = compute_yield_distribution_sensitivity(
        cluster_summary, empirical_rates
    )
    recommendation = derive_recommendation(
        projections, empirical_rates, yield_sensitivity
    )
    # Persist raw/large detailed analysis under PERSIST_ROOT only.
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    _write_json_atomic(
        ANALYSIS_DIR / "cluster_components_primary.json",
        {
            variant: cluster_full[variant]
            for variant in PRIMARY_REFERENCE_VARIANTS
        },
    )
    complete_paths = {}
    complete_paths.update(FROZEN_CACHE_PATHS)
    complete_paths.update(SUPPLEMENTARY_FROZEN_CACHE_PATHS)
    complete_paths.update(REPO_EVIDENCE_PATHS)
    hashes_after = snapshot_paths(complete_paths)
    guard_after = verify_non_sealing_guard(VAULT_ROOT, action_log)
    evidence = assemble_evidence(
        bundle=bundle,
        fetched_metadata=fetched_metadata,
        candidates_by_year=candidates_by_year,
        reference_variants=reference_variants,
        ligand_result=ligand_result,
        sequence_assets=sequence_assets,
        searches=searches,
        reference_hit_result=reference_hit_result,
        self_hit_result=self_hit_result,
        funnel_result=funnel_result,
        cluster_summary=cluster_summary,
        unaudited_327=unaudited_327,
        empirical_rates=empirical_rates,
        projections=projections,
        recommendation=recommendation,
        data_snapshot_metadata=data_snapshot_metadata,
        yield_sensitivity=yield_sensitivity,
        per_year_cluster_contribution=per_year_cluster_contribution,
        calendar_window_validation=calendar_window_validation,
        hashes_after=hashes_after,
        guard_before=guard_before,
        guard_after=guard_after,
        action_log=action_log,
    )
    outputs = write_evidence(evidence) if write_outputs else {}
    return {
        "evidence": evidence,
        "outputs": outputs,
        "cluster_full": cluster_full,
    }


__all__ = [
    "SCHEMA_ID",
    "STAGE",
    "CACHE_SCHEMA_VERSION",
    "MAX_HTTP_WORKERS",
    "MAX_MMSEQS_THREADS",
    "MAX_EVIDENCE_BYTES",
    "FROZEN_CACHE_PATHS",
    "RULE_ORDER",
    "SCOPE_ORDER",
    "WINDOW_ORDER",
    "WINDOW_YEARS",
    "CALENDAR_WINDOW_ORDER",
    "SNAPSHOT_WINDOW_ORDER",
    "WINDOW_KIND",
    "RHOS",
    "extract_release_year_strict",
    "partition_records_by_true_release_year",
    "query_payload_for_year",
    "build_search_cache_key",
    "build_graphql_provenance",
    "validate_graphql_cache",
    "fetch_rcsb_search_ids",
    "fetch_graphql_pages_verified",
    "prefilter_entry_for_window",
    "extract_polymer_sequences_from_graphql_entry",
    "read_fasta_sequences",
    "write_fasta_strict",
    "assert_fasta_nonempty",
    "run_mmseqs_easysearch",
    "hit_matches_rule",
    "cluster_entries_pure",
    "cumulative_window_clusters",
    "cluster_success_probability",
    "cluster_survival_prob_betabinomial",
    "exact_poisson_binomial_summary",
    "project_cluster_yield",
    "entry_probability_from_components",
    "compute_data_snapshot_metadata",
    "compute_yield_distribution_sensitivity",
    "compute_per_year_cluster_contribution",
    "validate_calendar_window_members",
    "verify_non_sealing_guard",
]
