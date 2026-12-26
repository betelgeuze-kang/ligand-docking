"""Slim commercial docking API and viewer host.

Only the product surface is mounted here: static viewer, health, docking job
submission/status/cancel, and confined artifact download.  The legacy CAMEO,
CASP, governance and license routers from ``api.main`` are intentionally not
imported or mounted.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
import importlib.util
import importlib.machinery
import csv
import hashlib
import hmac
import inspect
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import sys
import threading
import time
import types
import uuid
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Literal, Protocol

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator
from starlette.background import BackgroundTask
from starlette.requests import ClientDisconnect

try:
    from api.artifact_access import open_confined_regular_file, read_confined_json_object
except ImportError:  # slim commercial wheel excludes core / betelgeuze_ai_md
    open_confined_regular_file = None
    read_confined_json_object = None
from api.job_store import SQLiteJobStore
try:
    from api.security import (
        BLOCKED_REQUESTS,
        HTTP_REQUESTS,
        METRICS_REGISTRY,
        SECURITY_HEADERS,
        security_metrics_text as _security_metrics_text,
    )
except Exception:  # pragma: no cover - slim installs without prometheus_client
    METRICS_REGISTRY = None
    HTTP_REQUESTS = None
    BLOCKED_REQUESTS = None
    SECURITY_HEADERS = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
    }

    def _security_metrics_text() -> str:
        return "# prometheus_client unavailable; product metrics disabled\n"

from api.security_ledger import SQLiteSecurityLedger
from betelgeuze_app.engine_profiles import (
    CLAIM_SAFE,
    FLAGSHIP_PIPELINE_KWARGS,
    FLAGSHIP_PROFILE_ALIASES,
    FLAGSHIP_PROFILE_ID,
    LEGACY_PROFILE_ALIASES,
    LEGACY_PROFILE_ID,
    PRODUCT_STATUS,
    RELEASE_LABEL,
)


ROOT = Path(__file__).resolve().parents[1]
VIEWER_DIR = ROOT / "viewer"
VIEWER_REQUIRED_ASSETS = (
    "index.html",
    "app.js",
    "commercial_bridge.js",
    "vendor/molstar/4.5.0/molstar.js",
    "vendor/manifest.json",
)
API_VERSION = "v1"
DEFAULT_WORK_DIR = "./results/commercial_work"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
DEFAULT_RATE_LIMIT_PER_MINUTE = 120
DEFAULT_TENANT_DAILY_QUOTA = 5000
DEFAULT_MAX_PAYLOAD_BYTES = 20 * 1024 * 1024
DEFAULT_WORKER_LEASE_SECONDS = 300
DEFAULT_WORKER_HEARTBEAT_INTERVAL_SECONDS = 30.0
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
STORE_TERMINAL_STATUSES = frozenset(
    {"completed", "succeeded", "failed", "cancelled"}
)
PUBLIC_STATUS_BY_STORE_STATUS = {
    "submitted": "queued",
    "retry_ready": "queued",
    "queued": "queued",
    "running": "running",
    "completed": "succeeded",
    "succeeded": "succeeded",
    "failed": "failed",
    "cancelled": "cancelled",
}
SAFE_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
SAFE_ARTIFACT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SAFE_BATCH_ID_RE = SAFE_JOB_ID_RE
BATCH_DIR_NAME = "batches"
BATCH_ARTIFACT_DIR_NAME = "batch_artifacts"
BATCH_CHECKPOINT_DIR_NAME = "batch_checkpoints"
VS_HITS_CSV_FILENAME = "vs_hits.csv"
ENRICHMENT_READY_JSON_FILENAME = "enrichment_ready.json"
VS_STREAM_MAX_LIGANDS = 5000
RECEPTOR_EXTENSIONS = frozenset({".pdb", ".cif", ".mmcif"})
LIGAND_EXTENSIONS = frozenset({".sdf", ".mol", ".pdb"})
MEDIA_TYPES = {
    ".json": "application/json",
    ".csv": "text/csv; charset=utf-8",
    ".pdb": "chemical/x-pdb",
    ".sdf": "chemical/x-mdl-sdfile",
    ".mol": "chemical/x-mdl-molfile",
    ".cif": "chemical/x-cif",
    ".mmcif": "chemical/x-mmcif",
}
HEALTH_PATH = "/api/v1/health"
BATCH_MAX_LIGANDS = 100
DEFAULT_MAX_STEREOISOMERS = 8
MAX_ALLOWED_STEREOISOMERS = 64
ISOMER_SUMMARY_CSV_FILENAME = "isomer_summary.csv"
ISOMERS_MANIFEST_FILENAME = "isomers_manifest.json"
SMILES_PREP_MODULE = "betelgeuze_engine_v2.io.smiles_prep"
PREPARATION_POLICY_OFF = "off"
# Legacy wire-compatible policy id: now means deterministic pH-aware
# approximate-pKa heuristic at the requested prepare_ph (not fixed pH 7.4).
PREPARATION_POLICY_PH74 = "ph74_heuristic"
PREPARATION_SDF_FILENAME = "prepared_ligand.sdf"
PREPARATION_JSON_FILENAME = "preparation.json"
PREPARATION_MAX_METADATA_BYTES = 2 * 1024 * 1024
GUIDED_ANCHORS_MODULE = "betelgeuze_engine_v2.docking.guided_anchors"
GB_NUMPY_MODULE = "betelgeuze_engine_v2.physics.gb_numpy"
HIP_PROVIDER_MODULE = "betelgeuze_engine_v2.docking.hip_affinity_provider"
HIP_ILS_PROVIDER_MODULE = "betelgeuze_engine_v2.docking.hip_ils_provider"
HIP_BATCH_SCOPE = "grid_scoring_only"
DEFAULT_GRID_PRECISION = "f64"
GRID_PRECISION_CHOICES = ("f64", "f32")
DEFAULT_SEARCH_BACKEND = "rust_ils"
SEARCH_BACKEND_CHOICES = ("rust_ils", "hip_ils")
MAX_GRID_CACHE_POOL_ENTRIES = 8
MAX_FLEX_RESIDUES = 4
BATCH_OPTION_FIELD_NAMES = frozenset(
    {
        "grid_precision",
        "metal_coordination",
        "keep_binding_waters",
        "search_backend",
        "clean_rcsb_receptor",
        "receptor_cleaning",
        "flex_residues",
    }
)
PREPARE_PH_DESCRIPTION = (
    "Requested preparation pH: any finite float in [0, 14] (default 7.4; no "
    "|pH-7.4| restriction, not fixed pH 7.4). With "
    "protonation_policy='ph74_heuristic' (legacy policy id), runs a "
    "deterministic pH-aware approximate-pKa heuristic (SMARTS/rule; approximate "
    "pKa rules) at this requested prepare_ph; the heuristic is uncalibrated and "
    "not scientifically validated, not a pKa/free-energy/binding-affinity "
    "prediction, and all claim flags remain false."
)
PROTONATION_POLICY_DESCRIPTION = (
    "Protonation policy enum: 'off' preserves input protonation; "
    "'ph74_heuristic' is a legacy wire id meaning a deterministic pH-aware "
    "approximate-pKa heuristic (SMARTS/rule; approximate pKa rules) at the "
    "requested prepare_ph in [0, 14] (not fixed pH 7.4). The heuristic is "
    "uncalibrated and not scientifically validated; claim flags remain false."
)
LIGAND_UPLOAD_DESCRIPTION = (
    "Ligand file upload (SDF/PDB/mol2), mutually exclusive with "
    "ligand_smiles; exactly one ligand source is required."
)
LIGAND_SMILES_JOB_DESCRIPTION = (
    "Single ligand SMILES string, mutually exclusive with ligand upload "
    "(exactly one ligand source required). Prepared lazily through "
    "betelgeuze_engine_v2.io.smiles_prep.prepare_ligand_from_smiles using "
    "prepare_ph and protonation_policy (legacy id 'ph74_heuristic' means the "
    "pH-aware approximate-pKa heuristic at the requested prepare_ph, "
    "uncalibrated/not validated); writes prepared_ligand.sdf and "
    "preparation.json artifacts and returns preparation metadata. Molecular "
    "preparation failures return HTTP 400 with the propagated error_code and "
    "create no partial jobs; all claim flags remain false."
)
LIGAND_UPLOADS_BATCH_DESCRIPTION = (
    "Batch ligand file uploads (up to 100), mutually exclusive with "
    "ligand_smiles; exactly one batch ligand source is required."
)
LIGAND_SMILES_BATCH_DESCRIPTION = (
    "Batch ligand SMILES, mutually exclusive with ligands upload (exactly one "
    "batch ligand source required): up to 100 trimmed non-empty SMILES strings "
    "as a list, or a newline/comma-separated .smi string. Each ligand is "
    "prepared lazily with prepare_ph and protonation_policy (legacy id "
    "'ph74_heuristic' means the pH-aware approximate-pKa heuristic at the "
    "requested prepare_ph, uncalibrated/not validated) into "
    "prepared_ligand.sdf and preparation.json artifacts; molecular "
    "preparation failures return HTTP 400 error_code with no partial "
    "jobs/batches; all claim flags remain false."
)
HIP_BATCH_SCOPE_DESCRIPTION = (
    "ScorerV2 3D affinity-grid batch provider only "
    "(grid-scoring-only scope); does not accelerate docking search, ILS "
    "search, or conformer generation."
)
HIP_BATCH_OPTION_DESCRIPTION = (
    "Opt-in ScorerV2 3D affinity-grid batch provider "
    "(grid-scoring-only scope). Provides batch 3D affinity-grid scoring "
    "acceleration only; does NOT accelerate docking search, ILS search, or "
    "conformer generation. Fail-closed when unavailable with no CPU fallback; "
    "all claim flags remain false."
)
FEATURE_CLAIM_FIELDS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
FEATURE_MATURITY = {
    "post_relax": "experimental_deprecated",
    "guided_seeds": "experimental",
    "metal_coordination": "experimental",
    "keep_binding_waters": "experimental",
    "flex_residues": "experimental",
    "rust_ils": "beta_default",
    "r35": "beta_default",
    "smiles_prep": "beta",
    "stereoisomers": "beta",
    "hip_ils": "beta",
}
MATURITY_LEVELS = frozenset(
    {"beta_default", "beta", "experimental", "experimental_deprecated"}
)


def _openapi_maturity_description() -> str:
    return "Maturity metadata: " + "; ".join(
        f"{name}={level}" for name, level in FEATURE_MATURITY.items()
    ) + "."


def _install_maturity_openapi(application: Any) -> None:
    """Add explicit maturity metadata extensions to the OpenAPI schema."""

    from fastapi.openapi.utils import get_openapi

    def _custom_openapi() -> dict[str, Any]:
        if application.openapi_schema:
            return application.openapi_schema
        schema = get_openapi(
            title=application.title,
            version=application.version,
            description=application.description,
            routes=application.routes,
        )
        maturity = dict(FEATURE_MATURITY)
        schema["x-betelgeuze-maturity"] = maturity
        info = schema.setdefault("info", {})
        if isinstance(info, dict):
            info["x-betelgeuze-maturity"] = maturity
        components = schema.setdefault("components", {}).setdefault(
            "schemas", {}
        )
        field_maturity = {
            "post_relax": "experimental_deprecated",
            "guided_seeds": "experimental",
            "metal_coordination": "experimental",
            "keep_binding_waters": "experimental",
            "flex_residues": "experimental",
            "search_backend": {
                "rust_ils": "beta_default",
                "hip_ils": "beta",
            },
            "rescorer": {"r35": "beta_default"},
            "rescorer_model": {
                "r35": "beta_default",
                "r4": "beta",
            },
            "enumerate_stereoisomers": "beta",
            "search_engine": {"ils": "beta_default"},
        }
        for component in components.values():
            if not isinstance(component, dict):
                continue
            properties = component.get("properties")
            if not isinstance(properties, dict):
                continue
            for field_name, field_maturity_value in field_maturity.items():
                prop = properties.get(field_name)
                if isinstance(prop, dict):
                    prop.setdefault(
                        "x-betelgeuze-maturity", field_maturity_value
                    )
        application.openapi_schema = schema
        return schema

    application.openapi = _custom_openapi


DOCKING_JOBS = None
if METRICS_REGISTRY is not None:
    try:
        from prometheus_client import Counter as _PrometheusCounter
    except Exception:  # pragma: no cover - optional prometheus_client
        _PrometheusCounter = None
    if _PrometheusCounter is not None:
        try:
            DOCKING_JOBS = _PrometheusCounter(
                "betelgeuze_commercial_docking_jobs_total",
                "Commercial docking jobs by terminal status.",
                ("status",),
                registry=METRICS_REGISTRY,
            )
        except Exception:  # pragma: no cover - duplicate collector on module reload
            DOCKING_JOBS = None


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


def _env_positive_int(name: str, default: int) -> int:
    value = _env_int(name, default)
    return value if value > 0 else default


def _env_positive_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value) or value <= 0:
        return default
    return value


def _public_status(status: Any) -> str:
    text = str(status or "queued")
    return PUBLIC_STATUS_BY_STORE_STATUS.get(text, text)


def _metric_path(path: str) -> str:
    if not path.startswith("/api/v1/docking/jobs/"):
        return path
    normalized = re.sub(
        r"^/api/v1/docking/jobs/[^/]+",
        "/api/v1/docking/jobs/{job_id}",
        path,
    )
    return re.sub(r"(/artifacts/)[^/]+$", r"\1{filename}", normalized)


def _record_http_request(
    method: str,
    path: str,
    status_code: int,
    blocked_code: str = "",
) -> None:
    if HTTP_REQUESTS is None:
        return
    try:
        HTTP_REQUESTS.labels(
            method=method,
            path=path,
            status_code=str(status_code),
            blocked_code=blocked_code,
        ).inc()
        if blocked_code and BLOCKED_REQUESTS is not None:
            BLOCKED_REQUESTS.labels(code=blocked_code).inc()
    except Exception:  # pragma: no cover - metrics must never break requests
        pass


def _record_docking_job(status: str) -> None:
    if DOCKING_JOBS is None:
        return
    try:
        DOCKING_JOBS.labels(status=status).inc()
    except Exception:  # pragma: no cover - metrics must never break jobs
        pass


def _scope_headers(scope: Mapping[str, Any]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for raw_key, raw_value in scope.get("headers", []) or []:
        try:
            key = bytes(raw_key).decode("latin-1").lower()
            value = bytes(raw_value).decode("latin-1")
        except Exception:  # pragma: no cover - defensive against odd ASGI servers
            continue
        headers[key] = value
    return headers


def _credential_for_rate_key(headers: Mapping[str, str]) -> str:
    authorization = headers.get("authorization", "").strip()
    if authorization:
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
            if token:
                return token
        return authorization
    return headers.get("x-api-key", "").strip()


def _attach_security_headers(response: Any) -> None:
    for key, value in SECURITY_HEADERS.items():
        if key not in response.headers:
            response.headers[key] = value


def _headers_with_security_defaults(
    headers: list[tuple[bytes, bytes]],
) -> list[tuple[bytes, bytes]]:
    present = {bytes(key).lower() for key, _ in headers}
    for key, value in SECURITY_HEADERS.items():
        encoded_key = key.lower().encode("latin-1")
        if encoded_key not in present:
            headers.append((encoded_key, value.encode("latin-1")))
            present.add(encoded_key)
    return headers


class _PayloadLimitExceeded(RuntimeError):
    pass


def _normalize_single_smiles(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("ligand_smiles must be a non-empty string")
    text = value.strip()
    return text or None


def _normalize_batch_smiles(
    value: Any, *, max_ligands: int = BATCH_MAX_LIGANDS
) -> list[str] | None:
    if value is None:
        return None
    entries: list[str] = []
    if isinstance(value, str):
        for segment in re.split(r"[\n\r,]+", value):
            text = segment.strip()
            if not text:
                continue
            if any(character.isspace() for character in text):
                # Typical .smi line: "<SMILES> [name]".
                text = text.split(None, 1)[0].strip()
            if text:
                entries.append(text)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value, start=1):
            if not isinstance(item, str):
                raise ValueError(f"ligand_smiles[{index}] must be a string")
            text = item.strip()
            if not text:
                raise ValueError(f"ligand_smiles[{index}] must be non-empty")
            entries.append(text)
    else:
        raise ValueError("ligand_smiles must be a string or a list of strings")
    if not entries:
        raise ValueError("ligand_smiles must contain at least one SMILES")
    if len(entries) > int(max_ligands):
        raise ValueError(
            f"ligand_smiles supports at most {int(max_ligands)} entries"
        )
    return entries


class StructureUpload(BaseModel):
    filename: str
    content: str


class _DockingOptionsBase(BaseModel):
    pocket: Any = None
    top_k: int = Field(default=5, ge=1, le=20)
    refine: bool = True
    max_conformers: int = Field(default=8, ge=1, le=16)
    engine_profile: str | None = None
    scorer_version: str | None = None
    search_engine: str | None = Field(
        default=None,
        description=(
            "Search engine: 'ils' (maturity=beta_default on the flagship "
            "v2 profile) or 'halton' (legacy)."
        ),
        json_schema_extra={"maturity": {"ils": "beta_default"}},
    )
    rescorer: str | None = Field(
        default=None,
        description=(
            "Rescorer selection: flagship default 'r35' "
            "(maturity=beta_default); 'r4' selects the R4-PoseVS dual-output "
            "rescorer (maturity=beta; fail-closed HTTP 400 "
            "rescorer_unavailable when module/weights are unavailable, no "
            "silent r35 fallback); 'r3'/'r2'/'off' are opt-in legacy modes."
        ),
        json_schema_extra={
            "maturity": {"r35": "beta_default", "r4": "beta"}
        },
    )
    rescorer_model: Literal["r35", "r4"] = Field(
        default="r35",
        description=(
            "Rescorer model selection: 'r35' (default flagship R3.5-MC-B0, "
            "maturity=beta_default) or 'r4' (R4-PoseVS dual-output "
            "pose_score/predicted_pKd/vs_rank_score/confidence_tier/"
            "applicability_warning; maturity=beta; fail-closed HTTP 400 "
            "rescorer_unavailable when unavailable, no silent r35 fallback)."
        ),
        json_schema_extra={
            "maturity": {"r35": "beta_default", "r4": "beta"}
        },
    )
    guided_seeds: bool = Field(
        default=False,
        description=(
            "Opt-in guided-seed option (maturity=experimental); default "
            "false; fail-closed when unavailable."
        ),
        json_schema_extra={"maturity": "experimental"},
    )
    post_relax: bool = Field(
        default=False,
        description=(
            "Opt-in GBSA-proxy post-relaxation option "
            "(maturity=experimental_deprecated); default false; "
            "fail-closed when unavailable."
        ),
        json_schema_extra={"maturity": "experimental_deprecated"},
    )
    hip_batch: bool = Field(
        default=False,
        description=HIP_BATCH_OPTION_DESCRIPTION,
    )
    grid_precision: Literal["f64", "f32"] = Field(
        default=DEFAULT_GRID_PRECISION,
        description=(
            "Receptor affinity-grid search precision ('f64' default or 'f32'; "
            "exact final polish remains f64)."
        ),
    )
    metal_coordination: bool = Field(
        default=False,
        description=(
            "Opt-in metal coordination handling in ScorerV2Config (default "
            "false; maturity=experimental; fail-closed when unsupported on "
            "the running branch)."
        ),
        json_schema_extra={"maturity": "experimental"},
    )
    keep_binding_waters: bool = Field(
        default=False,
        description=(
            "Opt-in binding-water retention in ScorerV2Config (default false; "
            "maturity=experimental; fail-closed when unsupported on the "
            "running branch)."
        ),
        json_schema_extra={"maturity": "experimental"},
    )
    search_backend: Literal["rust_ils", "hip_ils"] = Field(
        default=DEFAULT_SEARCH_BACKEND,
        description=(
            "ILS search backend: 'rust_ils' (default CPU Rust ILS; "
            "maturity=beta_default) or 'hip_ils' (opt-in GPU-resident HIP "
            "ILS; maturity=beta; fail-closed HTTP 400 hip_ils_unavailable "
            "when unavailable, no CPU fallback)."
        ),
        json_schema_extra={
            "maturity": {"rust_ils": "beta_default", "hip_ils": "beta"}
        },
    )
    flex_residues: list[str] | None = Field(
        default=None,
        description=(
            "Optional receptor flexible-residue selection as a list of "
            "'CHAIN:RESSEQ' strings (example: ['A:120','A:145']; max 4). "
            "Runs w1 selective sidechain validation and joint ligand/sidechain "
            "refinement on the flagship v2 ILS path. Fail-closed HTTP 400 "
            "flex_residues_invalid for malformed/over-limit/duplicate/"
            "nonexistent/unsupported residues; hip_ils + flex_residues fails "
            "closed hip_ils_unsupported_physics. maturity=experimental."
        ),
        json_schema_extra={"maturity": "experimental"},
    )
    clean_rcsb_receptor: bool = Field(
        default=False,
        description=(
            "Opt-in deterministic RCSB receptor cleaning (altloc="
            "highest_occupancy, connectivity=record_unrepresented) for "
            "LINK/SSBOND/_struct_conn-containing receptors (default false)."
        ),
    )
    receptor_cleaning: Literal["strict", "rcsb_opt_in"] | None = Field(
        default=None,
        description=(
            "Optional explicit receptor cleaning mode override; "
            "'rcsb_opt_in' enables deterministic RCSB cleaning."
        ),
    )
    prepare_ph: float = Field(
        default=7.4,
        description=PREPARE_PH_DESCRIPTION,
    )
    protonation_policy: Literal["off", "ph74_heuristic"] = Field(
        default="off",
        description=PROTONATION_POLICY_DESCRIPTION,
    )
    enumerate_stereoisomers: bool = Field(
        default=False,
        description=(
            "Opt in to deterministic enumeration of unassigned tetrahedral "
            "chiral centers and E/Z double bonds for SMILES inputs (fail-closed "
            "with HTTP 400 stereoisomer_limit_exceeded when count > "
            "max_stereoisomers); maturity=beta."
        ),
        json_schema_extra={"maturity": "beta"},
    )
    max_stereoisomers: int = Field(
        default=DEFAULT_MAX_STEREOISOMERS,
        ge=1,
        le=MAX_ALLOWED_STEREOISOMERS,
        description=(
            "Maximum stereoisomers allowed when enumerate_stereoisomers=True "
            "(1-64, default 8; fail-closed if exceeded)."
        ),
    )
    vs_streaming: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "vs_streaming", "vs_stream", "stream_vs_batch"
        ),
        description=(
            "Opt-in batch-level virtual-screening streaming for "
            "search_backend='hip_ils' and chunked CPU batches (default false; "
            "backward compatible). When true, writes durable checkpoint/"
            "resume metadata and downloadable vs_hits.csv + "
            "enrichment_ready.json artifacts using top_percent hit filtering; "
            "all claim flags remain false."
        ),
    )
    top_percent: float = Field(
        default=10.0,
        gt=0.0,
        le=100.0,
        validation_alias=AliasChoices("top_percent", "vs_top_percent"),
        description=(
            "VS hit filter percentage in (0, 100] (default 10.0): selects "
            "ceil(n_ligands * top_percent / 100) top-scoring ligands (at "
            "least one) for vs_hits.csv; descriptive filter only, no "
            "statistical enrichment claim."
        ),
    )
    vs_batch_size: int = Field(
        default=64,
        ge=1,
        le=256,
        validation_alias=AliasChoices("vs_batch_size", "batch_size"),
        description=(
            "VS streaming chunk size in ligands per batch (1-256, default "
            "64); checkpointed after every completed chunk."
        ),
    )
    vs_resume: bool = Field(
        default=True,
        validation_alias=AliasChoices("vs_resume", "resume"),
        description=(
            "Resume an existing VS streaming checkpoint when the checkpoint "
            "signature matches (default true)."
        ),
    )
    vs_checkpoint_key: str | None = Field(
        default=None,
        max_length=128,
        pattern=r"^[A-Za-z0-9_-]{1,128}$",
        validation_alias=AliasChoices(
            "vs_checkpoint_key", "checkpoint_key"
        ),
        description=(
            "Optional safe checkpoint key (alphanumeric/_/-) used to derive "
            "a durable batch checkpoint path under the API work directory; "
            "default derives it from batch_id."
        ),
    )
    store_top_pose_coords: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "store_top_pose_coords", "vs_store_top_pose_coords"
        ),
        description=(
            "Opt-in checkpoint v2 flag (default false): when true, bundled "
            "top-pose coordinates are persisted in checkpoint results and "
            "validated on resume; unsupported/missing coordinates fail "
            "closed as checkpoint_corrupted."
        ),
    )

    @field_validator(
        "top_k",
        "max_conformers",
        "max_stereoisomers",
        "vs_batch_size",
        mode="before",
    )
    @classmethod
    def _reject_boolean_integer(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("must be an integer, not a boolean")
        return value

    @field_validator(
        "refine",
        "guided_seeds",
        "post_relax",
        "hip_batch",
        "enumerate_stereoisomers",
        "metal_coordination",
        "keep_binding_waters",
        "clean_rcsb_receptor",
        "vs_streaming",
        "vs_resume",
        "store_top_pose_coords",
        mode="before",
    )
    @classmethod
    def _require_boolean(cls, value: Any) -> Any:
        if not isinstance(value, bool):
            raise ValueError("must be a boolean")
        return value

    @field_validator("top_percent", mode="before")
    @classmethod
    def _require_finite_top_percent(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("top_percent must be a finite number in (0, 100]")
        if not math.isfinite(float(value)):
            raise ValueError("top_percent must be a finite number in (0, 100]")
        return value

    @model_validator(mode="after")
    def _require_consistent_rescorer_model(self) -> "_DockingOptionsBase":
        explicit = set(getattr(self, "model_fields_set", ()) or ())
        if (
            "rescorer" in explicit
            and "rescorer_model" in explicit
            and self.rescorer is not None
            and self.rescorer != self.rescorer_model
        ):
            raise ValueError(
                "rescorer and rescorer_model must agree when both are provided"
            )
        if self.rescorer == "r4":
            self.rescorer_model = "r4"
        elif self.rescorer_model == "r4" and self.rescorer is None:
            self.rescorer = "r4"
        return self

    @field_validator("engine_profile", mode="before")
    @classmethod
    def _require_known_engine_profile(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str) or value not in (FLAGSHIP_PROFILE_ALIASES | LEGACY_PROFILE_ALIASES):
            raise ValueError("engine_profile must be a supported profile id")
        return value

    @field_validator("prepare_ph", mode="before")
    @classmethod
    def _require_finite_prepare_ph(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("prepare_ph must be a finite number between 0 and 14")
        number = float(value)
        if not math.isfinite(number) or number < 0.0 or number > 14.0:
            raise ValueError("prepare_ph must be a finite number between 0 and 14")
        return number

    @field_validator("scorer_version", mode="before")
    @classmethod
    def _require_known_scorer_version(cls, value: Any) -> Any:
        if value is None:
            return None
        if value not in {"v1", "v2"}:
            raise ValueError("scorer_version must be v1 or v2")
        return value

    @field_validator("search_engine", mode="before")
    @classmethod
    def _require_known_search_engine(cls, value: Any) -> Any:
        if value is None:
            return None
        if value not in {"halton", "ils"}:
            raise ValueError("search_engine must be halton or ils")
        return value

    @field_validator("rescorer", mode="before")
    @classmethod
    def _require_known_rescorer(cls, value: Any) -> Any:
        if value is None:
            return None
        if value not in {"r35", "r4", "r3", "r2", "off"}:
            raise ValueError("rescorer must be r35, r4, r3, r2, or off")
        return value


class DockingJobSubmission(_DockingOptionsBase):
    receptor: StructureUpload
    ligand: StructureUpload | None = Field(
        default=None,
        description=LIGAND_UPLOAD_DESCRIPTION,
    )
    ligand_smiles: str | None = Field(
        default=None,
        description=LIGAND_SMILES_JOB_DESCRIPTION,
    )

    @model_validator(mode="after")
    def _validate_ligand_source(self) -> "DockingJobSubmission":
        has_upload = self.ligand is not None
        smiles = _normalize_single_smiles(self.ligand_smiles)
        if has_upload and smiles is not None:
            raise ValueError("provide exactly one of ligand or ligand_smiles")
        if not has_upload and smiles is None:
            raise ValueError("exactly one of ligand or ligand_smiles is required")
        if has_upload:
            self.ligand_smiles = None
        else:
            self.ligand_smiles = smiles
        return self


class DockingBatchSubmission(_DockingOptionsBase):
    receptor: StructureUpload
    ligands: list[StructureUpload] | None = Field(
        default=None,
        description=LIGAND_UPLOADS_BATCH_DESCRIPTION,
    )
    ligand_smiles: list[str] | str | None = Field(
        default=None,
        description=LIGAND_SMILES_BATCH_DESCRIPTION,
    )

    @model_validator(mode="after")
    def _validate_batch_ligand_source(self) -> "DockingBatchSubmission":
        uploads = self.ligands
        smiles: list[str] | None = None
        max_ligands = (
            VS_STREAM_MAX_LIGANDS
            if bool(getattr(self, "vs_streaming", False))
            else BATCH_MAX_LIGANDS
        )
        if self.ligand_smiles is not None:
            smiles = _normalize_batch_smiles(
                self.ligand_smiles, max_ligands=max_ligands
            )
        if uploads is not None and smiles is not None:
            raise ValueError("provide exactly one of ligands or ligand_smiles")
        if uploads is None and smiles is None:
            raise ValueError("exactly one of ligands or ligand_smiles is required")
        if uploads is not None:
            if not (1 <= len(uploads) <= max_ligands):
                raise ValueError(
                    f"ligands must contain between 1 and {max_ligands} entries"
                )
            self.ligand_smiles = None
        else:
            if not smiles:
                raise ValueError("ligand_smiles must contain at least one SMILES")
            self.ligand_smiles = smiles
        return self


class DockingExecutor(Protocol):
    """Callable that runs one docking job inside ``out_dir``."""

    def __call__(
        self,
        receptor_path: Path,
        ligand_path: Path,
        out_dir: Path,
        pocket: dict[str, Any] | None,
    ) -> dict[str, Any]: ...


def _rescorer_kwargs(rescorer: str) -> dict[str, Any]:
    if rescorer == "r4":
        return {
            "rescorer_r2_enabled": True,
            "rescorer_r2_model": "default",
            "rescorer_r3_model": None,
            "rescorer_model": "r4",
        }
    return {
        "rescorer_r2_enabled": rescorer != "off",
        "rescorer_r2_model": None if rescorer == "off" else "default",
        "rescorer_r3_model": {
            "r35": "r35",
            "r3": "default",
            "r2": None,
            "off": None,
        }[rescorer],
    }


def _r4_rescorer_availability() -> dict[str, Any]:
    """Probe the pipeline's defensive R4-PoseVS module/weights contract."""

    try:
        from betelgeuze_app import docking_pipeline as pipeline_module
    except Exception as exc:  # noqa: BLE001 - fail closed
        return {
            "available": False,
            "error_code": "rescorer_unavailable",
            "reason": f"docking pipeline unavailable: {type(exc).__name__}: {exc}",
        }
    probe = getattr(pipeline_module, "r4_rescorer_availability", None)
    if not callable(probe):
        return {
            "available": False,
            "error_code": "rescorer_unavailable",
            "reason": "r4_rescorer_availability probe missing",
        }
    try:
        result = probe()
    except Exception as exc:  # noqa: BLE001 - fail closed
        return {
            "available": False,
            "error_code": "rescorer_unavailable",
            "reason": f"r4_rescorer_availability failed: {type(exc).__name__}: {exc}",
        }
    if not isinstance(result, Mapping):
        return {
            "available": False,
            "error_code": "rescorer_unavailable",
            "reason": "r4_rescorer_availability returned non-mapping",
        }
    return dict(result)


def default_docking_executor(
    receptor_path: Path,
    ligand_path: Path,
    out_dir: Path,
    pocket: dict[str, Any] | None,
    top_k: int = 5,
    refine: bool = True,
    max_conformers: int = 8,
    *,
    engine_profile: str | None = None,
    scorer_version: str | None = None,
    search_engine: str | None = None,
    rescorer: str | None = None,
    rescorer_model: str | None = None,
    guided_seeds: bool = False,
    post_relax: bool = False,
    hip_batch: bool = False,
    enumerate_stereoisomers: bool = False,
    max_stereoisomers: int = DEFAULT_MAX_STEREOISOMERS,
    prepared_isomers: list[dict[str, Any]] | None = None,
    grid_precision: str = DEFAULT_GRID_PRECISION,
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
    search_backend: str = DEFAULT_SEARCH_BACKEND,
    clean_rcsb_receptor: bool = False,
    receptor_cleaning: str | None = None,
    receptor_grid_cache: Any | None = None,
    flex_residues: list[str] | None = None,
) -> dict[str, Any]:
    """Lazy production binding to the v0.13.0-beta docking pipeline.

    Production calls default to the flagship ``v2+ils+r35`` profile; legacy
    callers may explicitly request ``v1+halton``. Keyword forwarding is guarded
    so injected/fake executors and older pipeline callables remain compatible.
    """

    try:
        from betelgeuze_app.docking_pipeline import run_docking_pipeline
    except ImportError as exc:
        raise RuntimeError(f"docking pipeline is unavailable: {exc}") from exc
    effective_profile = FLAGSHIP_PROFILE_ID if engine_profile is None else engine_profile
    if effective_profile in FLAGSHIP_PROFILE_ALIASES:
        engine_kwargs: dict[str, Any] = dict(FLAGSHIP_PIPELINE_KWARGS)
    elif effective_profile in LEGACY_PROFILE_ALIASES:
        engine_kwargs = {}
    else:
        raise ValueError(f"unknown engine profile: {effective_profile!r}")
    if scorer_version is not None:
        engine_kwargs["scorer_version"] = scorer_version
    if search_engine is not None:
        engine_kwargs["search_engine"] = search_engine
    if rescorer is not None:
        engine_kwargs.update(_rescorer_kwargs(rescorer))
    if rescorer_model is not None:
        if rescorer_model not in {"r35", "r4"}:
            raise ValueError("rescorer_model must be 'r35' or 'r4'")
        if rescorer_model == "r4":
            if rescorer is not None and rescorer != "r4":
                raise ValueError(
                    "rescorer and rescorer_model must agree when both are provided"
                )
            engine_kwargs.update(_rescorer_kwargs("r4"))
        if not _supports_keyword(run_docking_pipeline, "rescorer_model"):
            if rescorer_model == "r4":
                raise ValueError(
                    "rescorer_unavailable: docking pipeline does not support "
                    "rescorer_model='r4'; fail-closed; no silent r35 fallback"
                )
        else:
            engine_kwargs["rescorer_model"] = rescorer_model
    for name, enabled in (
        ("guided_seeds", guided_seeds),
        ("post_relax", post_relax),
        ("hip_batch", hip_batch),
    ):
        if not isinstance(enabled, bool):
            raise ValueError(f"{name} must be a bool")
        if enabled:
            if not _supports_keyword(run_docking_pipeline, name):
                raise ValueError(
                    f"docking pipeline does not support {name}; fail closed"
                )
            engine_kwargs[name] = True
    call_kwargs: dict[str, Any] = {"pocket": pocket}
    for name, value in (
        ("top_k", top_k),
        ("refine", refine),
        ("max_conformers", max_conformers),
    ):
        if _supports_keyword(run_docking_pipeline, name):
            call_kwargs[name] = value
    for name, value in engine_kwargs.items():
        if _supports_keyword(run_docking_pipeline, name):
            call_kwargs[name] = value
    if not isinstance(grid_precision, str) or grid_precision not in GRID_PRECISION_CHOICES:
        raise ValueError("grid_precision must be 'f64' or 'f32'")
    if not isinstance(search_backend, str) or search_backend not in SEARCH_BACKEND_CHOICES:
        raise ValueError("search_backend must be 'rust_ils' or 'hip_ils'")
    for name, enabled in (
        ("metal_coordination", metal_coordination),
        ("keep_binding_waters", keep_binding_waters),
        ("clean_rcsb_receptor", clean_rcsb_receptor),
    ):
        if not isinstance(enabled, bool):
            raise ValueError(f"{name} must be a bool")
    if search_backend == "hip_ils" and not _supports_keyword(
        run_docking_pipeline, "search_backend"
    ):
        raise ValueError(
            "docking pipeline does not support search_backend='hip_ils'; "
            "fail closed; no CPU fallback"
        )
    if metal_coordination and not _supports_keyword(
        run_docking_pipeline, "metal_coordination"
    ):
        raise ValueError(
            "docking pipeline does not support metal_coordination; fail closed"
        )
    if keep_binding_waters and not _supports_keyword(
        run_docking_pipeline, "keep_binding_waters"
    ):
        raise ValueError(
            "docking pipeline does not support keep_binding_waters; fail closed"
        )
    if grid_precision != DEFAULT_GRID_PRECISION and not _supports_keyword(
        run_docking_pipeline, "grid_precision"
    ):
        raise ValueError(
            "docking pipeline does not support grid_precision; fail closed"
        )
    for name, value in (
        ("grid_precision", str(grid_precision)),
        ("metal_coordination", bool(metal_coordination)),
        ("keep_binding_waters", bool(keep_binding_waters)),
        ("search_backend", str(search_backend)),
    ):
        if _supports_keyword(run_docking_pipeline, name):
            call_kwargs[name] = value
    effective_receptor_cleaning = receptor_cleaning
    if clean_rcsb_receptor:
        effective_receptor_cleaning = "rcsb_opt_in"
    if effective_receptor_cleaning == "rcsb_opt_in":
        if not _supports_keyword(run_docking_pipeline, "receptor_cleaning"):
            raise ValueError(
                "docking pipeline does not support receptor_cleaning; "
                "fail closed"
            )
        call_kwargs["receptor_cleaning"] = "rcsb_opt_in"
        if _supports_keyword(run_docking_pipeline, "receptor_altloc_policy"):
            call_kwargs["receptor_altloc_policy"] = "highest_occupancy"
        if _supports_keyword(run_docking_pipeline, "receptor_connectivity_policy"):
            call_kwargs["receptor_connectivity_policy"] = "record_unrepresented"
    elif effective_receptor_cleaning == "strict":
        if _supports_keyword(run_docking_pipeline, "receptor_cleaning"):
            call_kwargs["receptor_cleaning"] = "strict"
        if _supports_keyword(run_docking_pipeline, "receptor_altloc_policy"):
            call_kwargs["receptor_altloc_policy"] = "reject"
        if _supports_keyword(run_docking_pipeline, "receptor_connectivity_policy"):
            call_kwargs["receptor_connectivity_policy"] = "reject_unrepresented"
    if receptor_grid_cache is not None:
        if not _supports_keyword(run_docking_pipeline, "receptor_grid_cache"):
            raise ValueError(
                "docking pipeline does not support receptor_grid_cache; "
                "fail closed"
            )
        call_kwargs["receptor_grid_cache"] = receptor_grid_cache
    if flex_residues is not None:
        if not _supports_keyword(run_docking_pipeline, "flex_residues"):
            raise ValueError(
                "docking pipeline does not support flex_residues; fail closed"
            )
        call_kwargs["flex_residues"] = list(flex_residues)
    if enumerate_stereoisomers:
        if _supports_keyword(run_docking_pipeline, "enumerate_stereoisomers"):
            call_kwargs["enumerate_stereoisomers"] = True
        if _supports_keyword(run_docking_pipeline, "max_stereoisomers"):
            call_kwargs["max_stereoisomers"] = int(max_stereoisomers)
        if prepared_isomers is not None and _supports_keyword(
            run_docking_pipeline, "prepared_isomers"
        ):
            call_kwargs["prepared_isomers"] = prepared_isomers
    return run_docking_pipeline(
        receptor_path,
        ligand_path,
        out_dir,
        **call_kwargs,
    )


class _SecurityHeadersMiddleware:
    """Attach the shared product security headers to every response."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                message = dict(message)
                headers = list(message.get("headers", []))
                present = {key.lower() for key, _ in headers}
                for key, value in SECURITY_HEADERS.items():
                    encoded = key.lower().encode("latin-1")
                    if encoded not in present:
                        headers.append((encoded, value.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


class _ProductAuthMiddleware:
    """Pure-ASGI commercial product security middleware.

    Enforces optional bearer/X-API-Key authentication for ``/api/v1/*``
    (except the liveness probe) and for ``/metrics`` when auth is active,
    persistent per-tenant rate limits and daily quotas, a streaming request
    payload byte limit, and Prometheus request/blocked counters.
    """

    def __init__(self, app: Any, *, work_dir: str | Path | None = None) -> None:
        self.app = app
        self.work_dir = (
            Path(work_dir)
            if work_dir is not None
            else Path(os.environ.get("BETELGEUZE_WORK_DIR", DEFAULT_WORK_DIR))
        ).expanduser()
        self._ledger: SQLiteSecurityLedger | None = None
        self._ledger_lock = threading.Lock()

    def _get_ledger(self) -> SQLiteSecurityLedger:
        if self._ledger is None:
            with self._ledger_lock:
                if self._ledger is None:
                    self._ledger = SQLiteSecurityLedger(
                        self.work_dir / "security.sqlite3"
                    )
        return self._ledger

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", "") or "")
        method = str(scope.get("method", "GET") or "GET")
        headers = _scope_headers(scope)
        is_api = path == "/api/v1" or path.startswith("/api/v1/")
        is_health = path == HEALTH_PATH and method == "GET"
        is_metrics = path == "/metrics"
        auth_required = os.environ.get("PRODUCT_API_AUTH_REQUIRED", "0") == "1"
        metrics_enabled = os.environ.get("PRODUCT_API_METRICS_ENABLED", "1") != "0"
        protected = (is_api and not is_health) or (is_metrics and auth_required)
        metric_path = _metric_path(path)
        recorded = False

        def finalize(status_code: int, blocked_code: str = "") -> None:
            nonlocal recorded
            if recorded:
                return
            recorded = True
            _record_http_request(method, metric_path, status_code, blocked_code)

        async def send_blocked(
            response: JSONResponse,
            blocked_code: str = "",
        ) -> None:
            _attach_security_headers(response)
            finalize(response.status_code, blocked_code)
            await response(scope, receive, send)

        # 1. Authentication boundary.  /api/v1/health remains an
        # unauthenticated liveness probe; /metrics shares the auth check when
        # auth is active so scrapes cannot leak runtime metadata.
        if protected and auth_required:
            expected = os.environ.get("PRODUCT_API_TOKEN", "")
            if not expected:
                response = JSONResponse(
                    status_code=503,
                    content={
                        "detail": (
                            "API authentication is required but "
                            "PRODUCT_API_TOKEN is not configured"
                        )
                    },
                )
                await send_blocked(response, "auth_not_configured")
                return

            candidates: list[str] = []
            authorization = headers.get("authorization", "")
            if authorization.lower().startswith("bearer "):
                token = authorization[7:].strip()
                if token:
                    candidates.append(token)
            api_key = headers.get("x-api-key", "").strip()
            if api_key:
                candidates.append(api_key)
            expected_bytes = expected.encode("utf-8")
            if not any(
                hmac.compare_digest(candidate.encode("utf-8"), expected_bytes)
                for candidate in candidates
            ):
                response = JSONResponse(
                    status_code=401,
                    content={"detail": "invalid or missing API credentials"},
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await send_blocked(response, "auth_required")
                return

        # 2. Metrics visibility (authentication above already ran).
        if is_metrics and not metrics_enabled:
            response = JSONResponse(
                status_code=404,
                content={"detail": "not found"},
            )
            await send_blocked(response)
            return

        # 3. Persistent rate limit and tenant daily quota for API calls only.
        if is_api and not is_health:
            rate_limit = _env_int(
                "PRODUCT_API_RATE_LIMIT_PER_MINUTE",
                DEFAULT_RATE_LIMIT_PER_MINUTE,
            )
            daily_quota = _env_int(
                "PRODUCT_API_TENANT_DAILY_QUOTA",
                DEFAULT_TENANT_DAILY_QUOTA,
            )
            if rate_limit > 0 or daily_quota > 0:
                credential = _credential_for_rate_key(headers)
                client_host = "unknown"
                client = scope.get("client")
                if isinstance(client, (list, tuple)) and client:
                    client_host = str(client[0] or "unknown")
                if credential:
                    digest = hashlib.sha256(
                        credential.encode("utf-8")
                    ).hexdigest()[:48]
                    tenant_id = f"token:{digest}"
                    rate_key = f"token:{digest}"
                else:
                    digest = hashlib.sha256(
                        client_host.encode("utf-8")
                    ).hexdigest()[:48]
                    tenant_id = f"ip:{digest}"
                    rate_key = f"ip:{digest}"
                try:
                    block_code = self._get_ledger().consume(
                        rate_key=rate_key,
                        tenant_id=tenant_id,
                        rate_limit_per_minute=max(0, rate_limit),
                        tenant_daily_quota=max(0, daily_quota),
                    )
                except Exception:  # noqa: BLE001 - fail closed on ledger errors
                    response = JSONResponse(
                        status_code=503,
                        content={"detail": "security ledger unavailable"},
                    )
                    await send_blocked(response, "security_ledger_unavailable")
                    return
                if block_code:
                    detail = (
                        "daily tenant quota exceeded"
                        if block_code == "tenant_quota_exceeded"
                        else "rate limit exceeded"
                    )
                    response = JSONResponse(
                        status_code=429,
                        content={"detail": detail, "blocked_code": block_code},
                    )
                    await send_blocked(response, block_code)
                    return

        # 4. Streaming request payload limit with buffered replay for the app.
        max_payload = _env_int(
            "PRODUCT_API_MAX_PAYLOAD_BYTES",
            DEFAULT_MAX_PAYLOAD_BYTES,
        )
        if max_payload < 0:
            max_payload = 0
        raw_headers = list(scope.get("headers", []) or [])
        content_lengths = [
            value
            for key, value in raw_headers
            if bytes(key).lower() == b"content-length"
        ]
        transfer_encodings = [
            value
            for key, value in raw_headers
            if bytes(key).lower() == b"transfer-encoding"
        ]
        if transfer_encodings:
            if (
                content_lengths
                or len(transfer_encodings) != 1
                or transfer_encodings[0].strip().lower() != b"chunked"
            ):
                response = JSONResponse(
                    status_code=400,
                    content={"detail": "invalid transfer encoding"},
                )
                await send_blocked(response, "invalid_transfer_encoding")
                return
        if len(content_lengths) > 1:
            response = JSONResponse(
                status_code=400,
                content={"detail": "invalid content length"},
            )
            await send_blocked(response, "invalid_content_length")
            return
        if content_lengths:
            raw_length = content_lengths[0].strip()
            if not raw_length or not raw_length.isdigit():
                response = JSONResponse(
                    status_code=400,
                    content={"detail": "invalid content length"},
                )
                await send_blocked(response, "invalid_content_length")
                return
            if int(raw_length) > max_payload:
                response = JSONResponse(
                    status_code=413,
                    content={
                        "detail": f"request payload exceeds {max_payload} bytes",
                        "blocked_code": "payload_too_large",
                    },
                )
                await send_blocked(response, "payload_too_large")
                return

        buffered_request: list[dict[str, Any]] = []
        consumed = 0

        async def limited_receive() -> dict[str, Any]:
            nonlocal consumed
            message = await receive()
            if message.get("type") == "http.request":
                chunk = message.get("body", b"") or b""
                consumed += len(chunk)
                if consumed > max_payload:
                    raise _PayloadLimitExceeded()
            return message

        try:
            while True:
                message = await limited_receive()
                if message.get("type") == "http.disconnect":
                    finalize(499)
                    return
                buffered_request.append(message)
                if message.get("type") == "http.request" and not bool(
                    message.get("more_body", False)
                ):
                    break
        except _PayloadLimitExceeded:
            buffered_request.clear()
            response = JSONResponse(
                status_code=413,
                content={
                    "detail": f"request payload exceeds {max_payload} bytes",
                    "blocked_code": "payload_too_large",
                },
            )
            await send_blocked(response, "payload_too_large")
            return
        except ClientDisconnect:
            buffered_request.clear()
            finalize(499)
            return

        replay_index = 0

        async def replay_receive() -> dict[str, Any]:
            nonlocal replay_index
            if replay_index < len(buffered_request):
                message = buffered_request[replay_index]
                replay_index += 1
                return message
            return await limited_receive()

        response_started = False
        response_status = 500

        async def send_with_security_headers(message: dict[str, Any]) -> None:
            nonlocal response_started, response_status
            if message.get("type") == "http.response.start":
                response_status = int(message.get("status", 500))
                response_started = True
                message = dict(message)
                message["headers"] = _headers_with_security_defaults(
                    list(message.get("headers", []))
                )
            await send(message)

        try:
            await self.app(scope, replay_receive, send_with_security_headers)
        except Exception:
            finalize(response_status if response_started else 500)
            raise
        finalize(response_status if response_started else 500)


@dataclass
class _JobHandle:
    job_id: str
    job_dir: Path
    cancel_event: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass
class _BatchRuntimeState:
    batch_id: str
    total_jobs: int
    remaining_jobs: int
    grid_cache_registry: Any | None = None
    started_monotonic: float = field(default_factory=time.monotonic)
    completed_monotonic: float | None = None
    terminal_job_ids: set[str] = field(default_factory=set)


@dataclass
class _Runtime:
    work_dir: Path
    store: SQLiteJobStore
    executor: DockingExecutor
    job_pool: ThreadPoolExecutor
    max_workers: int = 2
    lease_seconds: int = DEFAULT_WORKER_LEASE_SECONDS
    heartbeat_interval_seconds: float = DEFAULT_WORKER_HEARTBEAT_INTERVAL_SECONDS
    jobs: dict[str, _JobHandle] = field(default_factory=dict)
    jobs_lock: threading.Lock = field(default_factory=threading.Lock)
    active_claims: dict[str, dict[str, Any]] = field(default_factory=dict)
    active_workers: int = 0
    stop_event: threading.Event = field(default_factory=threading.Event)
    started: bool = False
    startup_lock: threading.Lock = field(default_factory=threading.Lock)
    shutdown_done: bool = False
    batch_states: dict[str, _BatchRuntimeState] = field(default_factory=dict)
    batch_states_lock: threading.Lock = field(default_factory=threading.Lock)
    grid_cache_pool: OrderedDict[str, Any] = field(default_factory=OrderedDict)
    grid_cache_pool_lock: threading.Lock = field(default_factory=threading.Lock)


def _package_version() -> str:
    try:
        return metadata.version("betelgeuze-md-product")
    except metadata.PackageNotFoundError:
        return "0.1.0"


def _supports_keyword(func: Any, keyword: str) -> bool:
    """Return whether ``func`` accepts ``keyword`` as a keyword argument."""

    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    for parameter in parameters.values():
        if parameter.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if parameter.name == keyword and parameter.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            return True
    return False


def _feature_claim_fields() -> dict[str, bool]:
    return dict(FEATURE_CLAIM_FIELDS)


def _locate_module_spec_without_import(module_name: str) -> tuple[Any | None, str]:
    """Locate a module spec without executing any parent package __init__."""

    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing, "loaded"
    parts = module_name.split(".")
    spec: Any | None = None
    for index, part in enumerate(parts):
        current = ".".join(parts[: index + 1])
        try:
            if index == 0:
                spec = importlib.util.find_spec(current)
                if spec is None:
                    spec = importlib.machinery.PathFinder.find_spec(current, None)
            else:
                if spec is None or not spec.submodule_search_locations:
                    return None, f"not a package: {'.'.join(parts[:index])}"
                spec = importlib.machinery.PathFinder.find_spec(
                    current,
                    list(spec.submodule_search_locations),
                )
        except Exception as exc:  # noqa: BLE001 - defensive spec discovery
            return None, f"{type(exc).__name__}: {exc}"
        if spec is None:
            return None, "module not found"
    return spec, ""


def _probe_pure_module(module_name: str) -> tuple[Any | None, bool, str]:
    """Safely import a pure optional module without importing heavy parents."""

    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing, True, ""
    spec, detail = _locate_module_spec_without_import(module_name)
    if spec is None:
        return None, False, detail or "module not found"
    parts = module_name.split(".")
    placeholders: list[str] = []
    try:
        for index in range(len(parts) - 1):
            parent_name = ".".join(parts[: index + 1])
            if parent_name in sys.modules:
                continue
            parent_spec, parent_detail = _locate_module_spec_without_import(parent_name)
            if parent_spec is None or not getattr(
                parent_spec, "submodule_search_locations", None
            ):
                return None, False, f"parent {parent_name} unavailable: {parent_detail}"
            placeholder = types.ModuleType(parent_name)
            placeholder.__package__ = parent_name
            placeholder.__path__ = list(parent_spec.submodule_search_locations)
            placeholder.__spec__ = parent_spec
            sys.modules[parent_name] = placeholder
            placeholders.append(parent_name)
        module = importlib.import_module(module_name)
        return module, True, ""
    except Exception as exc:  # noqa: BLE001 - fail closed on probe errors
        return None, False, f"import failed: {type(exc).__name__}: {exc}"
    finally:
        for name in list(sys.modules):
            if any(
                name == placeholder
                or name.startswith(f"{placeholder}.")
                for placeholder in placeholders
            ):
                sys.modules.pop(name, None)


def _sanitize_feature_value(value: Any, *, depth: int = 0) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping) and depth < 3:
        return {
            str(key)[:128]: _sanitize_feature_value(item, depth=depth + 1)
            for key, item in list(value.items())[:64]
        }
    if isinstance(value, (list, tuple)) and depth < 3:
        return [
            _sanitize_feature_value(item, depth=depth + 1)
            for item in list(value)[:64]
        ]
    return str(value)[:256]


def _pipeline_feature_support() -> dict[str, Any]:
    module, detail, status = _load_optional_module("betelgeuze_app.docking_pipeline")
    run_pipeline = getattr(module, "run_docking_pipeline", None) if module is not None else None
    support: dict[str, Any] = {
        "pipeline_importable": module is not None,
        "pipeline_detail": detail,
        "guided_seeds": False,
        "post_relax": False,
        "grid_precision": False,
        "metal_coordination": False,
        "keep_binding_waters": False,
        "search_backend": False,
        "receptor_grid_cache": False,
        "receptor_cleaning": False,
    }
    if callable(run_pipeline):
        try:
            parameters = inspect.signature(run_pipeline).parameters
        except (TypeError, ValueError):
            parameters = {}
        for keyword in (
            "guided_seeds",
            "post_relax",
            "grid_precision",
            "metal_coordination",
            "keep_binding_waters",
            "search_backend",
            "receptor_grid_cache",
            "receptor_cleaning",
        ):
            for parameter in parameters.values():
                if parameter.kind == inspect.Parameter.VAR_KEYWORD:
                    support[keyword] = True
                    break
                if parameter.name == keyword and parameter.kind in (
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    inspect.Parameter.KEYWORD_ONLY,
                ):
                    support[keyword] = True
                    break
    return support


def _call_hip_feature_callable(func: Any) -> Any:
    try:
        return func(device_ordinal=0)
    except TypeError:
        try:
            return func(0)
        except TypeError:
            return func()


def _hip_batch_feature() -> dict[str, Any]:
    module, module_importable, module_detail = _probe_pure_module(HIP_PROVIDER_MODULE)
    errors: list[str] = []
    provider_status: dict[str, Any] = {}
    backend_status = "fail_closed_stub"
    status_available = False
    status_fail_closed = True
    batch_available = False
    if module is None or not module_importable:
        errors.append(module_detail or "module not found")
    else:
        status_func = getattr(module, "hip_provider_status", None)
        batch_func = getattr(module, "hip_batch_available", None)
        status_obj: Any = None
        if callable(status_func):
            try:
                status_obj = _call_hip_feature_callable(status_func)
            except Exception as exc:  # noqa: BLE001 - fail closed
                errors.append(
                    f"hip_provider_status failed: {type(exc).__name__}: {exc}"
                )
        else:
            errors.append("hip_provider_status missing")
        if isinstance(status_obj, Mapping):
            sanitized = _sanitize_feature_value(status_obj)
            if isinstance(sanitized, dict):
                provider_status = sanitized
                for flag in FEATURE_CLAIM_FIELDS:
                    provider_status[flag] = False
            status_available = status_obj.get("available") is True
            status_fail_closed = bool(
                status_obj.get("fail_closed", not status_available)
            )
            raw_backend_status = status_obj.get("backend_status")
            if isinstance(raw_backend_status, str) and raw_backend_status.strip():
                backend_status = raw_backend_status.strip()[:128]
            elif status_available:
                backend_status = "available"
        elif status_obj is not None and callable(status_func):
            errors.append("hip_provider_status returned a non-mapping value")
        if callable(batch_func):
            try:
                batch_available = bool(_call_hip_feature_callable(batch_func))
            except Exception as exc:  # noqa: BLE001 - fail closed
                errors.append(
                    f"hip_batch_available failed: {type(exc).__name__}: {exc}"
                )
                batch_available = False
        else:
            errors.append("hip_batch_available missing")
    available = bool(
        status_available and batch_available and not status_fail_closed
    )
    if available:
        fail_closed = False
        if not backend_status or backend_status in {"fail_closed_stub", "unavailable"}:
            backend_status = "available"
        detail = f"{HIP_BATCH_SCOPE_DESCRIPTION} scope={HIP_BATCH_SCOPE}"
    else:
        fail_closed = True
        if backend_status in {"", "available"}:
            backend_status = "fail_closed_stub"
        detail = "; ".join(errors).strip()
        suffix = (
            f"{HIP_BATCH_SCOPE_DESCRIPTION} scope={HIP_BATCH_SCOPE}; "
            f"HIP batch provider unavailable (backend_status={backend_status}); "
            "fail-closed; no CPU fallback"
        )
        detail = f"{detail}; {suffix}" if detail else suffix
    feature = {
        "available": available,
        "status": "available" if available else "fail_closed",
        "module": HIP_PROVIDER_MODULE,
        "module_importable": module_importable,
        "backend_status": backend_status,
        "fail_closed": fail_closed,
        "hip_batch_available": batch_available,
        "scope": HIP_BATCH_SCOPE,
        "scope_description": HIP_BATCH_SCOPE_DESCRIPTION,
        "accelerates_docking_search": False,
        "accelerates_ils_search": False,
        "accelerates_conformer_generation": False,
        "provider_status": provider_status,
        "opt_in": True,
        "default_enabled": False,
        "detail": detail,
    }
    feature["maturity"] = "experimental"
    feature.update(_feature_claim_fields())
    return feature


def _hip_ils_feature() -> dict[str, Any]:
    """Probe the optional GPU-resident HIP ILS provider fail-closed.

    The provider is created by the Wave B w3 worker and may be absent on this
    branch.  Missing/broken providers are reported as unavailable with
    ``fail_closed=True`` and explicit ``backend_status``/error detail; no CPU
    fallback is ever implied.
    """

    module, module_importable, module_detail = _probe_pure_module(
        HIP_ILS_PROVIDER_MODULE
    )
    errors: list[str] = []
    provider_probe: dict[str, Any] = {}
    backend_status = "fail_closed_unavailable"
    available = False
    fail_closed = True
    error_code = ""
    error_detail = ""
    single_entrypoint = False
    batch_entrypoint = False
    if module is None or not module_importable:
        error_code = "hip_ils_provider_missing"
        error_detail = module_detail or "HIP ILS provider module not found"
        errors.append(error_detail)
    else:
        probe_func = getattr(module, "probe", None)
        if callable(probe_func):
            try:
                raw_probe = probe_func()
            except Exception as exc:  # noqa: BLE001 - fail closed
                error_code = "hip_ils_probe_failed"
                error_detail = f"{type(exc).__name__}: {exc}"
                errors.append(f"probe failed: {error_detail}")
                raw_probe = None
            if isinstance(raw_probe, Mapping):
                sanitized = _sanitize_feature_value(raw_probe)
                if isinstance(sanitized, dict):
                    for flag in FEATURE_CLAIM_FIELDS:
                        sanitized[flag] = False
                    provider_probe = sanitized
                available = raw_probe.get("available") is True
                fail_closed = bool(raw_probe.get("fail_closed", not available))
                raw_status = raw_probe.get("backend_status")
                if isinstance(raw_status, str) and raw_status.strip():
                    backend_status = raw_status.strip()[:128]
                else:
                    backend_status = (
                        "available" if available else "fail_closed_unavailable"
                    )
                raw_error_code = raw_probe.get("error_code")
                raw_error = raw_probe.get("error")
                if isinstance(raw_error_code, str) and raw_error_code.strip():
                    error_code = raw_error_code.strip()[:128]
                if isinstance(raw_error, str) and raw_error.strip():
                    error_detail = raw_error.strip()[:512]
                if error_code or error_detail:
                    errors.append(
                        f"{error_code or 'probe_error'}: {error_detail}".strip()
                    )
            elif raw_probe is not None:
                error_code = "hip_ils_probe_invalid"
                error_detail = "probe() returned a non-mapping value"
                errors.append(error_detail)
        else:
            error_code = "hip_ils_probe_missing"
            error_detail = "HIP ILS provider lacks probe()"
            errors.append(error_detail)
        is_available_func = getattr(module, "is_available", None)
        if callable(is_available_func):
            try:
                available_flag = bool(is_available_func())
            except Exception as exc:  # noqa: BLE001 - fail closed
                available_flag = False
                errors.append(
                    f"is_available failed: {type(exc).__name__}: {exc}"
                )
            if not available_flag:
                available = False
        runner = getattr(module, "run_hip_ils_docking", None)
        single_entrypoint = callable(runner)
        batch_runner = getattr(module, "run_hip_ils_docking_batch", None)
        batch_entrypoint = callable(batch_runner)
        if not single_entrypoint and not batch_entrypoint:
            error_code = error_code or "hip_ils_runner_missing"
            error_detail = error_detail or (
                "HIP ILS provider lacks run_hip_ils_docking() and "
                "run_hip_ils_docking_batch()"
            )
            errors.append(error_detail)
            available = False
    if available and not fail_closed:
        fail_closed = False
        if backend_status in {"", "fail_closed_unavailable"}:
            backend_status = "available"
        detail = (
            "GPU-resident HIP ILS search backend available (opt-in; "
            "claim_safe=false; no CPU fallback on failure)"
        )
    else:
        available = False
        fail_closed = True
        if backend_status in {"", "available"}:
            backend_status = "fail_closed_unavailable"
        if not error_code:
            error_code = "hip_ils_unavailable"
        if not error_detail and errors:
            error_detail = errors[0]
        detail = "; ".join(errors).strip()
        suffix = (
            f"HIP ILS provider unavailable (backend_status={backend_status}, "
            f"error_code={error_code}); fail-closed; no CPU fallback"
        )
        detail = f"{detail}; {suffix}" if detail else suffix
    feature: dict[str, Any] = {
        "available": bool(available),
        "status": "available" if available else "fail_closed",
        "module": HIP_ILS_PROVIDER_MODULE,
        "module_importable": module_importable,
        "backend_status": backend_status,
        "fail_closed": bool(fail_closed),
        "error_code": error_code,
        "error": error_detail,
        "provider_probe": provider_probe,
        "opt_in": True,
        "default_enabled": False,
        "no_cpu_fallback": True,
        "detail": detail,
    }
    feature["maturity"] = "beta"
    feature["metal_coordination_supported"] = bool(
        provider_probe.get("metal_coordination_supported", False)
    )
    feature["keep_binding_waters_supported"] = bool(
        provider_probe.get("keep_binding_waters_supported", False)
    )
    feature["flex_residues_supported"] = bool(
        provider_probe.get("flex_residues_supported", False)
    )
    feature["single_entrypoint"] = bool(single_entrypoint)
    feature["batch_entrypoint"] = bool(batch_entrypoint)
    for key in (
        "library_path",
        "device",
        "gpu_arch",
        "max_batch_workgroups",
        "max_walkers_per_ligand",
        "guided_seeds_supported",
        "supports_guided_seeds",
    ):
        if key in provider_probe:
            feature[key] = provider_probe[key]
    feature.update(_feature_claim_fields())
    return feature


def _runtime_feature_capabilities() -> dict[str, Any]:
    """Probe opt-in Wave 4 features without importing torch or heavy modules."""

    pipeline = _pipeline_feature_support()
    guided_module, guided_importable, guided_detail = _probe_pure_module(
        GUIDED_ANCHORS_MODULE
    )
    gb_module, gb_importable, gb_detail = _probe_pure_module(GB_NUMPY_MODULE)
    guided_pipeline = bool(pipeline.get("guided_seeds"))
    post_pipeline = bool(pipeline.get("post_relax"))
    guided_available = bool(guided_pipeline and guided_importable)
    post_available = bool(post_pipeline and gb_importable)

    guided_detail_parts: list[str] = []
    if not guided_pipeline:
        guided_detail_parts.append(
            "pipeline run_docking_pipeline lacks guided_seeds keyword"
            + (f" ({pipeline.get('pipeline_detail')})" if pipeline.get("pipeline_detail") else "")
        )
    if not guided_importable:
        guided_detail_parts.append(
            f"{GUIDED_ANCHORS_MODULE}: {guided_detail or 'module not found'}"
        )
    post_detail_parts: list[str] = []
    if not post_pipeline:
        post_detail_parts.append(
            "pipeline run_docking_pipeline lacks post_relax keyword"
            + (f" ({pipeline.get('pipeline_detail')})" if pipeline.get("pipeline_detail") else "")
        )
    if not gb_importable:
        post_detail_parts.append(
            f"{GB_NUMPY_MODULE}: {gb_detail or 'module not found'}"
        )

    guided_feature: dict[str, Any] = {
        "available": guided_available,
        "status": "available" if guided_available else "unavailable",
        "module": GUIDED_ANCHORS_MODULE,
        "module_importable": guided_importable,
        "pipeline_keyword": guided_pipeline,
        "pipeline_parameter": guided_pipeline,
        "opt_in": True,
        "default_enabled": False,
        "detail": "; ".join(guided_detail_parts),
    }
    guided_feature["maturity"] = FEATURE_MATURITY["guided_seeds"]
    guided_feature.update(_feature_claim_fields())
    post_feature: dict[str, Any] = {
        "available": post_available,
        "status": "available" if post_available else "unavailable",
        "module": GB_NUMPY_MODULE,
        "module_importable": gb_importable,
        "pipeline_keyword": post_pipeline,
        "pipeline_parameter": post_pipeline,
        "proxy": "gbsa_proxy_uncalibrated",
        "uncalibrated": True,
        "binding_free_energy_claim": False,
        "opt_in": True,
        "default_enabled": False,
        "detail": "; ".join(post_detail_parts),
    }
    post_feature["maturity"] = FEATURE_MATURITY["post_relax"]
    post_feature.update(_feature_claim_fields())
    return {
        "guided_seeds": guided_feature,
        "post_relax": post_feature,
        "hip_batch": _hip_batch_feature(),
        "hip_ils": _hip_ils_feature(),
    }


def _feature_available(features: Mapping[str, Any], name: str) -> bool:
    feature = features.get(name)
    return bool(isinstance(feature, Mapping) and feature.get("available") is True)


class _FeatureUnavailableError(Exception):
    """Fail-closed option error returned as HTTP 400 with an error_code."""

    def __init__(self, detail: str, error_code: str) -> None:
        self.detail = str(detail)
        self.error_code = str(error_code)
        super().__init__(self.detail)


def _metal_water_option_support() -> dict[str, Any]:
    module, _detail, _status = _load_optional_module(
        "betelgeuze_app.docking_pipeline"
    )
    support_fn = (
        getattr(module, "scorer_v2_option_support", None)
        if module is not None
        else None
    )
    if callable(support_fn):
        try:
            result = support_fn()
        except Exception as exc:  # noqa: BLE001 - fail closed
            return {
                "supported": {
                    "metal_coordination": False,
                    "keep_binding_waters": False,
                },
                "all_supported": False,
                "detail": f"scorer_v2_option_support failed: {type(exc).__name__}: {exc}",
            }
        if isinstance(result, Mapping):
            raw_supported = result.get("supported")
            supported = {
                "metal_coordination": bool(
                    isinstance(raw_supported, Mapping)
                    and raw_supported.get("metal_coordination") is True
                ),
                "keep_binding_waters": bool(
                    isinstance(raw_supported, Mapping)
                    and raw_supported.get("keep_binding_waters") is True
                ),
            }
            return {**dict(result), "supported": supported}
    run_pipeline = (
        getattr(module, "run_docking_pipeline", None)
        if module is not None
        else None
    )
    if callable(run_pipeline):
        supported = {
            name: _supports_keyword(run_pipeline, name)
            for name in ("metal_coordination", "keep_binding_waters")
        }
        return {
            "supported": supported,
            "all_supported": all(supported.values()),
            "detail": "fallback pipeline signature probe",
        }
    return {
        "supported": {
            "metal_coordination": False,
            "keep_binding_waters": False,
        },
        "all_supported": False,
        "detail": "docking pipeline is unavailable",
    }


def _validate_job_feature_options(
    runtime: "_Runtime",
    options: Mapping[str, Any],
    *,
    receptor_bytes: bytes | None = None,
    receptor_suffix: str | None = None,
    is_batch: bool = False,
) -> None:
    features = _runtime_feature_capabilities()
    if options.get("rescorer") == "r4" or options.get("rescorer_model") == "r4":
        availability = _r4_rescorer_availability()
        if availability.get("available") is not True:
            reason = str(
                availability.get("reason")
                or availability.get("error_code")
                or "module/weights unavailable"
            )
            raise _FeatureUnavailableError(
                "rescorer_unavailable: R4-PoseVS rescorer requested but "
                f"unavailable ({reason}); fail-closed; no silent r35 fallback",
                "rescorer_unavailable",
            )
        if not _supports_keyword(runtime.executor, "rescorer_model"):
            raise _FeatureUnavailableError(
                "rescorer_unavailable: R4-PoseVS rescorer requested but the "
                "configured docking executor does not support rescorer_model; "
                "fail-closed; no silent r35 fallback",
                "rescorer_unavailable",
            )
    for name in ("guided_seeds", "post_relax", "hip_batch"):
        if options.get(name) is not True:
            continue
        feature = features.get(name)
        if name == "hip_batch":
            if not _feature_available(features, name) or bool(
                isinstance(feature, Mapping) and feature.get("fail_closed")
            ):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "hip_batch requested but HIP batch provider is unavailable "
                        "(ScorerV2 3D affinity-grid batch provider; "
                        "grid-scoring-only scope; does not accelerate docking "
                        "search, ILS search, or conformer generation; "
                        "fail-closed, no CPU fallback)"
                    ),
                )
        elif not _feature_available(features, name):
            if name == "post_relax":
                detail = (
                    "post_relax requested but GBSA-proxy post-relaxation feature "
                    "is unavailable (requires pipeline post_relax support and "
                    f"{GB_NUMPY_MODULE}; fail-closed)"
                )
            else:
                detail = (
                    "guided_seeds requested but guided-seed feature is unavailable "
                    f"(requires pipeline guided_seeds support and {GUIDED_ANCHORS_MODULE}; fail-closed)"
                )
            raise HTTPException(status_code=400, detail=detail)
        if not _supports_keyword(runtime.executor, name):
            if name == "hip_batch":
                detail = (
                    "hip_batch requested but the configured docking executor "
                    "does not support the hip_batch option (ScorerV2 3D "
                    "affinity-grid batch provider; grid-scoring-only scope; "
                    "does not accelerate docking search, ILS search, or "
                    "conformer generation; fail-closed)"
                )
            else:
                detail = (
                    f"{name} requested but the configured docking executor "
                    f"does not support the {name} option (fail-closed)"
                )
            raise HTTPException(
                status_code=400,
                detail=detail,
            )
    search_backend = str(
        options.get("search_backend", DEFAULT_SEARCH_BACKEND)
    )
    if search_backend == "hip_ils":
        feature = features.get("hip_ils")
        unsupported_physics = [
            name
            for name, cap_key in (
                ("metal_coordination", "metal_coordination_supported"),
                ("keep_binding_waters", "keep_binding_waters_supported"),
            )
            if options.get(name) is True
            and not (
                isinstance(feature, Mapping)
                and feature.get(cap_key) is True
            )
        ]
        if (
            options.get("flex_residues") is not None
            and isinstance(feature, Mapping)
            and feature.get("flex_residues_supported") is not True
        ):
            unsupported_physics.append("flex_residues")
        if unsupported_physics:
            raise _FeatureUnavailableError(
                "hip_ils_unsupported_physics: search_backend='hip_ils' does "
                f"not yet support {', '.join(unsupported_physics)}; "
                "fail-closed (no silent ignore and no CPU fallback)",
                "hip_ils_unsupported_physics",
            )
        backend_status = (
            feature.get("backend_status")
            if isinstance(feature, Mapping)
            else None
        )
        error_code = (
            feature.get("error_code")
            if isinstance(feature, Mapping)
            else None
        )
        if not _feature_available(features, "hip_ils") or bool(
            isinstance(feature, Mapping) and feature.get("fail_closed")
        ):
            raise _FeatureUnavailableError(
                "hip_ils_unavailable: search_backend='hip_ils' requested but "
                "HIP ILS provider is unavailable "
                f"(backend_status={backend_status or 'fail_closed_unavailable'}, "
                f"error_code={error_code or 'hip_ils_unavailable'}); "
                "fail-closed; no CPU fallback",
                "hip_ils_unavailable",
            )
        if not _supports_keyword(runtime.executor, "search_backend"):
            raise _FeatureUnavailableError(
                "hip_ils_unavailable: search_backend='hip_ils' requested but "
                "the configured docking executor does not support "
                "search_backend; fail-closed; no CPU fallback",
                "hip_ils_unavailable",
            )
        if options.get("guided_seeds") is True and isinstance(feature, Mapping):
            for flag in ("guided_seeds_supported", "supports_guided_seeds"):
                if feature.get(flag) is False:
                    raise _FeatureUnavailableError(
                        "hip_ils_guided_seeds_unsupported: guided_seeds=True "
                        "requested but HIP ILS provider declares guided_seeds "
                        "unsupported; fail-closed (no silent ignore)",
                        "hip_ils_guided_seeds_unsupported",
                    )
        if is_batch and runtime.executor is default_docking_executor:
            if (
                isinstance(feature, Mapping)
                and feature.get("batch_entrypoint") is False
            ):
                raise _FeatureUnavailableError(
                    "hip_ils_unavailable: search_backend='hip_ils' batch "
                    "requires provider run_hip_ils_docking_batch batch "
                    "entrypoint; fail-closed; no CPU fallback",
                    "hip_ils_unavailable",
                )
            if options.get("vs_streaming") is True:
                try:
                    streamer_module = importlib.import_module(
                        "betelgeuze_engine_v2.docking.vs_batch_streamer"
                    )
                except Exception as exc:  # noqa: BLE001 - fail closed
                    raise _FeatureUnavailableError(
                        "hip_ils_unavailable: VS batch streaming requested "
                        "but vs_batch_streamer is unavailable "
                        f"({type(exc).__name__}: {exc}); fail-closed; no CPU "
                        "fallback",
                        "hip_ils_unavailable",
                    ) from exc
                if not callable(
                    getattr(streamer_module, "stream_vs_batch", None)
                ):
                    raise _FeatureUnavailableError(
                        "hip_ils_unavailable: VS batch streaming requested "
                        "but vs_batch_streamer.stream_vs_batch is missing; "
                        "fail-closed; no CPU fallback",
                        "hip_ils_unavailable",
                    )
        elif not is_batch and isinstance(feature, Mapping):
            if feature.get("single_entrypoint") is False:
                raise _FeatureUnavailableError(
                    "hip_ils_unavailable: search_backend='hip_ils' requires "
                    "provider run_hip_ils_docking single entrypoint; "
                    "fail-closed; no CPU fallback",
                    "hip_ils_unavailable",
                )
    grid_precision = options.get("grid_precision")
    if grid_precision is not None and not _supports_keyword(
        runtime.executor, "grid_precision"
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "grid_precision requested but the configured docking executor "
                "does not support the grid_precision option (fail-closed)"
            ),
        )
    metal_water_support: dict[str, Any] | None = None
    for name in ("metal_coordination", "keep_binding_waters"):
        if options.get(name) is not True:
            continue
        if not _supports_keyword(runtime.executor, name):
            raise _FeatureUnavailableError(
                f"{name}_unsupported: {name} requested but the configured "
                "docking executor does not support it; fail-closed",
                f"{name}_unsupported",
            )
        if runtime.executor is default_docking_executor:
            if metal_water_support is None:
                metal_water_support = _metal_water_option_support()
            supported = metal_water_support.get("supported", {})
            if not (
                isinstance(supported, Mapping)
                and supported.get(name) is True
            ):
                raise _FeatureUnavailableError(
                    f"{name}_unsupported: {name}=True requested but "
                    "ScorerV2Config/native metal/water support is unavailable "
                    "on this branch; fail-closed (no silent ignore)",
                    f"{name}_unsupported",
                )
    clean_requested = options.get("clean_rcsb_receptor") is True or options.get(
        "receptor_cleaning"
    ) == "rcsb_opt_in"
    if clean_requested and not (
        _supports_keyword(runtime.executor, "clean_rcsb_receptor")
        or _supports_keyword(runtime.executor, "receptor_cleaning")
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "clean_rcsb_receptor requested but the configured docking "
                "executor does not support receptor cleansing options "
                "(fail-closed)"
            ),
        )
    raw_flex_residues = options.get("flex_residues")
    if raw_flex_residues is not None:
        try:
            from betelgeuze_app.docking_pipeline import (
                flex_residues_option_support,
                validate_flex_residues_against_receptor,
            )
        except Exception as exc:  # noqa: BLE001 - fail closed
            raise _FeatureUnavailableError(
                "flex_residues_unsupported: unable to import docking "
                f"pipeline flex contract helpers: {type(exc).__name__}: {exc}",
                "flex_residues_unsupported",
            ) from exc
        cleaning_mode = "rcsb_opt_in" if clean_requested else "strict"
        try:
            normalized_flex = validate_flex_residues_against_receptor(
                raw_flex_residues,
                receptor_bytes=receptor_bytes,
                receptor_suffix=receptor_suffix,
                receptor_cleaning=cleaning_mode,
            )
        except Exception as exc:  # noqa: BLE001 - invalid format/existence
            detail = str(exc)
            if "flex_residues_invalid" not in detail:
                detail = f"flex_residues_invalid: {detail}"
            raise _FeatureUnavailableError(
                detail,
                "flex_residues_invalid",
            ) from exc
        if normalized_flex is None:
            if isinstance(options, dict):
                options.pop("flex_residues", None)
        else:
            if isinstance(options, dict):
                options["flex_residues"] = list(normalized_flex)
            support = flex_residues_option_support()
            if not (
                isinstance(support, Mapping)
                and support.get("supported") is True
            ):
                raise _FeatureUnavailableError(
                    "flex_residues_unsupported: flex_residues requested but "
                    "w1 flex-residue physics support is unavailable in this "
                    "deployment; fail-closed (no silent ignore)",
                    "flex_residues_unsupported",
                )
    if options.get("flex_residues") is not None and not _supports_keyword(
        runtime.executor, "flex_residues"
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "flex_residues requested but the configured docking executor "
                "does not support the flex_residues option (fail-closed)"
            ),
        )


def _load_optional_module(name: str) -> tuple[Any | None, str, str]:
    """Import an optional module without raising capability-probe errors."""

    try:
        spec = importlib.util.find_spec(name)
    except Exception as exc:  # noqa: BLE001 - fake or blocked sys.modules entry
        module = sys.modules.get(name)
        if module is not None:
            return module, "", "available"
        return None, f"{type(exc).__name__}: {exc}", "unavailable"
    if spec is None:
        return None, "module not found", "unavailable"
    try:
        return importlib.import_module(name), "", "available"
    except Exception as exc:  # noqa: BLE001 - capability probe must be safe
        return None, f"import failed: {type(exc).__name__}: {exc}", "error"


def _native_rust_cpu_capability() -> dict[str, Any]:
    module_name = "betelgeuze_engine_v2_native"
    capability: dict[str, Any] = {
        "module": module_name,
        "available": False,
        "status": "unavailable",
        "detail": "",
        "backend": "",
        "version": "",
    }
    module, detail, status = _load_optional_module(module_name)
    if module is None:
        capability["status"] = status
        capability["detail"] = detail
        return capability
    capability["available"] = True
    capability["status"] = "available"
    build_info = getattr(module, "build_info", None)
    try:
        info = build_info() if callable(build_info) else build_info
    except Exception as exc:  # noqa: BLE001 - optional native metadata
        info = None
        capability["detail"] = f"build_info unavailable: {type(exc).__name__}: {exc}"
    if isinstance(info, Mapping):
        capability["backend"] = str(
            info.get("backend_id") or info.get("backend") or ""
        )
        capability["version"] = str(
            info.get("backend_version") or info.get("version") or ""
        )
    if not capability["version"]:
        try:
            capability["version"] = str(getattr(module, "__version__", "") or "")
        except Exception:  # noqa: BLE001
            capability["version"] = ""
    return capability


def _rdkit_capability() -> dict[str, Any]:
    capability: dict[str, Any] = {
        "module": "rdkit",
        "available": False,
        "status": "unavailable",
        "detail": "",
        "version": "",
    }
    module, detail, status = _load_optional_module("rdkit")
    if module is None:
        capability["status"] = status
        capability["detail"] = detail
        return capability
    capability["available"] = True
    capability["status"] = "available"
    try:
        rd_base = importlib.import_module("rdkit.rdBase")
        capability["version"] = str(getattr(rd_base, "rdkitVersion", "") or "")
    except Exception as exc:  # noqa: BLE001 - optional version probe
        capability["detail"] = f"version unavailable: {type(exc).__name__}: {exc}"
    return capability


def _viewer_asset_status() -> dict[str, Any]:
    assets = {
        relative: (VIEWER_DIR / relative).is_file()
        for relative in VIEWER_REQUIRED_ASSETS
    }
    missing = [relative for relative, present in assets.items() if not present]
    return {
        "viewer_ready": not missing,
        "assets": assets,
        "missing_assets": missing,
    }


def runtime_capabilities() -> dict[str, Any]:
    """Return safe runtime readiness probes used by health and diagnostics."""

    viewer = _viewer_asset_status()
    return {
        "native_rust_cpu": _native_rust_cpu_capability(),
        "rdkit_conformer_engine": _rdkit_capability(),
        "viewer": viewer,
    }


def _native_rust_cpu_available() -> bool:
    return bool(_native_rust_cpu_capability()["available"])


def _rdkit_available() -> bool:
    return bool(_rdkit_capability()["available"])


def _viewer_ready() -> bool:
    return bool(_viewer_asset_status()["viewer_ready"])


class _SmilesPrepError(Exception):
    def __init__(
        self,
        error_code: str,
        detail: str,
        *,
        index: int | None = None,
    ) -> None:
        self.error_code = str(error_code or "smiles_prep_failed")
        self.detail = str(detail or "SMILES preparation failed")
        self.index = index
        super().__init__(f"{self.error_code}: {self.detail}")


def _smiles_prep_error_response(error: _SmilesPrepError) -> JSONResponse:
    detail = error.detail
    if error.index is not None:
        detail = f"ligand {error.index}: {detail}"
    return JSONResponse(
        status_code=400,
        content={"detail": detail, "error_code": error.error_code},
    )


def _resolve_smiles_prep():
    module, module_detail, status = _load_optional_module(SMILES_PREP_MODULE)
    if module is None:
        raise _SmilesPrepError(
            "smiles_prep_unavailable",
            f"SMILES preparation module is unavailable: {module_detail or status}",
        )
    prepare = getattr(module, "prepare_ligand_from_smiles", None)
    if not callable(prepare):
        raise _SmilesPrepError(
            "smiles_prep_unavailable",
            "SMILES preparation function prepare_ligand_from_smiles is unavailable",
        )
    return prepare


def _sanitize_preparation_metadata(
    result: Mapping[str, Any],
    *,
    ph: float,
    protonation_policy: str,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for key, value in result.items():
        name = str(key)
        if name == "sdf_text":
            continue
        if name == "isomers" and isinstance(value, list):
            sanitized_isomers: list[dict[str, Any]] = []
            for item in value[:MAX_ALLOWED_STEREOISOMERS]:
                if not isinstance(item, Mapping):
                    continue
                sanitized_isomers.append(
                    {
                        str(k)[:128]: _sanitize_feature_value(v)
                        for k, v in item.items()
                        if str(k) != "sdf_text"
                    }
                )
            metadata[name] = sanitized_isomers
            continue
        metadata[name] = _sanitize_feature_value(value)
    metadata["sdf_filename"] = PREPARATION_SDF_FILENAME
    metadata.setdefault("ph", float(ph))
    metadata.setdefault("protonation_policy", protonation_policy)
    metadata.setdefault("status", "ok")
    for flag in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    ):
        metadata[flag] = False
    return metadata


def _prepare_one_smiles_with_isomers(
    prepare: Any,
    smiles: str,
    *,
    ph: float,
    protonation_policy: str,
    enumerate_stereoisomers: bool = False,
    max_stereoisomers: int = DEFAULT_MAX_STEREOISOMERS,
    index: int | None = None,
) -> tuple[bytes, dict[str, Any], list[dict[str, Any]] | None]:
    """Run lazy W1 SMILES preparation for one ligand, optionally enumerating isomers."""
    call_kwargs: dict[str, Any] = {
        "ph": float(ph),
        "protonation_policy": protonation_policy,
    }
    if enumerate_stereoisomers:
        if not _supports_keyword(prepare, "enumerate_stereoisomers"):
            raise _SmilesPrepError(
                "smiles_prep_unavailable",
                "SMILES preparation does not support enumerate_stereoisomers (fail-closed)",
                index=index,
            )
        call_kwargs["enumerate_stereoisomers"] = True
        call_kwargs["max_stereoisomers"] = int(max_stereoisomers)
    try:
        result = prepare(smiles, **call_kwargs)
    except NotImplementedError as exc:
        raise _SmilesPrepError(
            "smiles_prep_unavailable",
            "SMILES preparation is not implemented (fail-closed)",
            index=index,
        ) from exc
    except Exception as exc:  # noqa: BLE001 - fail closed with HTTP 400
        raise _SmilesPrepError(
            "smiles_prep_failed",
            f"SMILES preparation failed: {_sanitize_error(exc)}",
            index=index,
        ) from exc
    if not isinstance(result, Mapping):
        raise _SmilesPrepError(
            "smiles_prep_failed",
            "SMILES preparation returned a non-mapping response",
            index=index,
        )
    status = str(result.get("status") or "").strip().lower()
    if status != "ok":
        raw_code = result.get("error_code")
        error_code = (
            str(raw_code).strip()[:80]
            if isinstance(raw_code, str) and raw_code.strip()
            else "smiles_prep_failed"
        )
        raw_error = result.get("error")
        detail = (
            str(raw_error).strip()[:1000]
            if isinstance(raw_error, str) and raw_error.strip()
            else "SMILES preparation failed"
        )
        raise _SmilesPrepError(error_code, detail, index=index)
    sdf_text = result.get("sdf_text")
    if not isinstance(sdf_text, str) or not sdf_text.strip():
        raise _SmilesPrepError(
            "smiles_prep_failed",
            "SMILES preparation did not return SDF text",
            index=index,
        )
    sdf_bytes = sdf_text.encode("utf-8")
    if len(sdf_bytes) > MAX_UPLOAD_BYTES:
        raise _SmilesPrepError(
            "smiles_prep_failed",
            f"prepared SDF exceeds {MAX_UPLOAD_BYTES} bytes",
            index=index,
        )
    isomer_entries: list[dict[str, Any]] | None = None
    if enumerate_stereoisomers:
        raw_isomers = result.get("isomers")
        if isinstance(raw_isomers, list) and raw_isomers:
            if len(raw_isomers) > int(max_stereoisomers):
                raise _SmilesPrepError(
                    "stereoisomer_limit_exceeded",
                    (
                        f"enumerated stereoisomer count ({len(raw_isomers)}) "
                        f"exceeds max_stereoisomers ({int(max_stereoisomers)})"
                    ),
                    index=index,
                )
            isomer_entries = []
            for fallback_idx, iso in enumerate(raw_isomers):
                if not isinstance(iso, Mapping):
                    continue
                iso_sdf = iso.get("sdf_text")
                if not isinstance(iso_sdf, str) or not iso_sdf.strip():
                    raise _SmilesPrepError(
                        "smiles_prep_failed",
                        f"isomer {fallback_idx} did not return SDF text",
                        index=index,
                    )
                iso_bytes = iso_sdf.encode("utf-8")
                if len(iso_bytes) > MAX_UPLOAD_BYTES:
                    raise _SmilesPrepError(
                        "smiles_prep_failed",
                        f"prepared isomer SDF exceeds {MAX_UPLOAD_BYTES} bytes",
                        index=index,
                    )
                isomer_entries.append(
                    {
                        "isomer_index": int(iso.get("isomer_index", fallback_idx)),
                        "isomer_smiles": str(
                            iso.get("isomer_smiles")
                            or iso.get("prepared_smiles")
                            or ""
                        ),
                        "formal_charge": iso.get("formal_charge"),
                        "fingerprint_sha256": iso.get("fingerprint_sha256"),
                        "sdf_bytes": iso_bytes,
                    }
                )
    metadata = _sanitize_preparation_metadata(
        result,
        ph=ph,
        protonation_policy=protonation_policy,
    )
    return sdf_bytes, metadata, isomer_entries


def _prepare_one_smiles(
    prepare: Any,
    smiles: str,
    *,
    ph: float,
    protonation_policy: str,
    index: int | None = None,
) -> tuple[bytes, dict[str, Any]]:
    sdf_bytes, metadata, _ = _prepare_one_smiles_with_isomers(
        prepare,
        smiles,
        ph=ph,
        protonation_policy=protonation_policy,
        enumerate_stereoisomers=False,
        index=index,
    )
    return sdf_bytes, metadata


async def _prepare_smiles_entries_async(
    smiles_entries: list[str],
    *,
    ph: float,
    protonation_policy: str,
    enumerate_stereoisomers: bool = False,
    max_stereoisomers: int = DEFAULT_MAX_STEREOISOMERS,
) -> list[tuple[bytes, dict[str, Any], list[dict[str, Any]] | None]]:
    """Prepare SMILES entries off the event loop without partial job creation."""
    prepare = _resolve_smiles_prep()

    async def _run(
        index: int, smiles: str
    ) -> tuple[bytes, dict[str, Any], list[dict[str, Any]] | None]:
        return await asyncio.to_thread(
            _prepare_one_smiles_with_isomers,
            prepare,
            smiles,
            ph=float(ph),
            protonation_policy=protonation_policy,
            enumerate_stereoisomers=bool(enumerate_stereoisomers),
            max_stereoisomers=int(max_stereoisomers),
            index=index,
        )

    if len(smiles_entries) == 1:
        try:
            return [await _run(1, smiles_entries[0])]
        except _SmilesPrepError as exc:
            if exc.index is None:
                exc.index = 1
            raise

    semaphore = asyncio.Semaphore(8)

    async def _bounded(
        index: int,
        smiles: str,
    ) -> tuple[bytes, dict[str, Any], list[dict[str, Any]] | None]:
        async with semaphore:
            return await _run(index, smiles)

    results = await asyncio.gather(
        *(_bounded(index, smiles) for index, smiles in enumerate(smiles_entries, start=1)),
        return_exceptions=True,
    )
    for index, result in enumerate(results, start=1):
        if isinstance(result, _SmilesPrepError):
            if result.index is None:
                result.index = index
            raise result
        if isinstance(result, BaseException):
            raise _SmilesPrepError(
                "smiles_prep_failed",
                f"SMILES preparation failed: {_sanitize_error(result)}",
                index=index,
            ) from result
    return list(results)  # type: ignore[arg-type]


def _smiles_prep_available() -> bool:
    module, _detail, _status = _load_optional_module(SMILES_PREP_MODULE)
    return bool(
        module is not None
        and callable(getattr(module, "prepare_ligand_from_smiles", None))
    )


def _smiles_prep_policy_metadata(enabled: bool) -> dict[str, Any]:
    return {
        "enabled": bool(enabled),
        "protonation_policies": [
            PREPARATION_POLICY_OFF,
            PREPARATION_POLICY_PH74,
        ],
        "default_protonation_policy": PREPARATION_POLICY_OFF,
        "legacy_policy_id": PREPARATION_POLICY_PH74,
        "legacy_policy_meaning": (
            "deterministic pH-aware approximate-pKa heuristic at the requested "
            "prepare_ph (not fixed pH 7.4)"
        ),
        "prepare_ph_min": 0.0,
        "prepare_ph_max": 14.0,
        "default_prepare_ph": 7.4,
        "prepare_ph_any_finite_in_range": True,
        "enumerate_stereoisomers_supported": True,
        "default_max_stereoisomers": DEFAULT_MAX_STEREOISOMERS,
        "max_allowed_stereoisomers": MAX_ALLOWED_STEREOISOMERS,
        "heuristic": (
            "pH-aware approximate-pKa heuristic (SMARTS/rule; approximate pKa "
            "rules) at requested prepare_ph"
        ),
        "uncalibrated": True,
        "scientifically_validated": False,
        "claim_safe": False,
        "calibrated": False,
        "note": (
            "uncalibrated and not scientifically validated; not a pKa, "
            "free-energy, or binding-affinity prediction; all claim flags false"
        ),
    }


def _normalize_options(options: Mapping[str, Any] | None) -> dict[str, Any]:
    normalized: dict[str, Any] = {
        "top_k": 5,
        "refine": True,
        "max_conformers": 8,
        "guided_seeds": False,
        "post_relax": False,
        "hip_batch": False,
        "prepare_ph": 7.4,
        "protonation_policy": PREPARATION_POLICY_OFF,
    }
    if not isinstance(options, Mapping):
        return normalized
    top_k = options.get("top_k")
    if isinstance(top_k, int) and not isinstance(top_k, bool) and 1 <= top_k <= 20:
        normalized["top_k"] = top_k
    refine = options.get("refine")
    if isinstance(refine, bool):
        normalized["refine"] = refine
    max_conformers = options.get("max_conformers")
    if (
        isinstance(max_conformers, int)
        and not isinstance(max_conformers, bool)
        and 1 <= max_conformers <= 16
    ):
        normalized["max_conformers"] = max_conformers
    engine_profile = options.get("engine_profile")
    if isinstance(engine_profile, str) and engine_profile in (FLAGSHIP_PROFILE_ALIASES | LEGACY_PROFILE_ALIASES):
        normalized["engine_profile"] = engine_profile
    scorer_version = options.get("scorer_version")
    if scorer_version in {"v1", "v2"}:
        normalized["scorer_version"] = scorer_version
    search_engine = options.get("search_engine")
    if search_engine in {"halton", "ils"}:
        normalized["search_engine"] = search_engine
    rescorer = options.get("rescorer")
    if rescorer in {"r35", "r4", "r3", "r2", "off"}:
        normalized["rescorer"] = rescorer
    rescorer_model = options.get("rescorer_model")
    if rescorer_model in {"r35", "r4"}:
        normalized["rescorer_model"] = rescorer_model
        if rescorer_model == "r4":
            normalized["rescorer"] = "r4"
    elif rescorer == "r4":
        normalized["rescorer_model"] = "r4"
    if "vs_streaming" in options:
        normalized["vs_streaming"] = bool(options.get("vs_streaming") is True)
    if isinstance(options.get("top_percent"), (int, float)) and not isinstance(
        options.get("top_percent"), bool
    ):
        top_percent_value = float(options["top_percent"])
        if math.isfinite(top_percent_value) and 0.0 < top_percent_value <= 100.0:
            normalized["top_percent"] = top_percent_value
    if isinstance(options.get("vs_batch_size"), int) and not isinstance(
        options.get("vs_batch_size"), bool
    ):
        batch_size_value = int(options["vs_batch_size"])
        if 1 <= batch_size_value <= 256:
            normalized["vs_batch_size"] = batch_size_value
    if "vs_resume" in options:
        normalized["vs_resume"] = bool(options.get("vs_resume") is True)
    vs_checkpoint_key = options.get("vs_checkpoint_key")
    if isinstance(vs_checkpoint_key, str) and re.fullmatch(
        r"[A-Za-z0-9_-]{1,128}", vs_checkpoint_key
    ):
        normalized["vs_checkpoint_key"] = vs_checkpoint_key
    if "store_top_pose_coords" in options:
        normalized["store_top_pose_coords"] = bool(
            options.get("store_top_pose_coords") is True
        )
    for name in ("guided_seeds", "post_relax", "hip_batch"):
        value = options.get(name)
        if isinstance(value, bool):
            normalized[name] = value
    grid_precision = options.get("grid_precision")
    if isinstance(grid_precision, str) and grid_precision in GRID_PRECISION_CHOICES:
        normalized["grid_precision"] = grid_precision
    for name in ("metal_coordination", "keep_binding_waters", "clean_rcsb_receptor"):
        value = options.get(name)
        if isinstance(value, bool):
            normalized[name] = value
    search_backend = options.get("search_backend")
    if isinstance(search_backend, str) and search_backend in SEARCH_BACKEND_CHOICES:
        normalized["search_backend"] = search_backend
    flex_residues = options.get("flex_residues")
    if isinstance(flex_residues, (list, tuple)) and all(
        isinstance(item, str) for item in flex_residues
    ):
        normalized["flex_residues"] = list(flex_residues)
    receptor_cleaning = options.get("receptor_cleaning")
    if receptor_cleaning in {"strict", "rcsb_opt_in"}:
        normalized["receptor_cleaning"] = receptor_cleaning
    enumerate_stereo = options.get("enumerate_stereoisomers")
    max_stereoisomers = options.get("max_stereoisomers")
    has_custom_max_stereo = (
        isinstance(max_stereoisomers, int)
        and not isinstance(max_stereoisomers, bool)
        and 1 <= max_stereoisomers <= MAX_ALLOWED_STEREOISOMERS
        and max_stereoisomers != DEFAULT_MAX_STEREOISOMERS
    )
    if enumerate_stereo is True or has_custom_max_stereo:
        normalized["enumerate_stereoisomers"] = bool(enumerate_stereo is True)
        if (
            isinstance(max_stereoisomers, int)
            and not isinstance(max_stereoisomers, bool)
            and 1 <= max_stereoisomers <= MAX_ALLOWED_STEREOISOMERS
        ):
            normalized["max_stereoisomers"] = max_stereoisomers
        else:
            normalized["max_stereoisomers"] = DEFAULT_MAX_STEREOISOMERS
    prepare_ph = options.get("prepare_ph")
    if isinstance(prepare_ph, (int, float)) and not isinstance(prepare_ph, bool):
        ph_value = float(prepare_ph)
        if math.isfinite(ph_value) and 0.0 <= ph_value <= 14.0:
            normalized["prepare_ph"] = ph_value
    protonation_policy = options.get("protonation_policy")
    if isinstance(protonation_policy, str) and protonation_policy in {
        PREPARATION_POLICY_OFF,
        PREPARATION_POLICY_PH74,
    }:
        normalized["protonation_policy"] = protonation_policy
    return normalized


def _job_options(record: Mapping[str, Any]) -> dict[str, Any]:
    request = record.get("request")
    options = request.get("options") if isinstance(request, Mapping) else None
    return _normalize_options(options if isinstance(options, Mapping) else None)


def _executor_kwargs(
    executor: Any,
    options: Mapping[str, Any],
    *,
    prepared_isomers: list[dict[str, Any]] | None = None,
    receptor_grid_cache: Any | None = None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    for name in ("top_k", "refine", "max_conformers"):
        if _supports_keyword(executor, name):
            kwargs[name] = options[name]
    for name in (
        "engine_profile",
        "scorer_version",
        "search_engine",
        "rescorer",
        "rescorer_model",
    ):
        if name in options and _supports_keyword(executor, name):
            kwargs[name] = options[name]
    for name in ("guided_seeds", "post_relax", "hip_batch"):
        if name in options and _supports_keyword(executor, name):
            kwargs[name] = bool(options[name])
    for name in (
        "grid_precision",
        "metal_coordination",
        "keep_binding_waters",
        "search_backend",
        "clean_rcsb_receptor",
        "receptor_cleaning",
        "flex_residues",
    ):
        if name in options and _supports_keyword(executor, name):
            kwargs[name] = options[name]
    if options.get("enumerate_stereoisomers") is True:
        if _supports_keyword(executor, "enumerate_stereoisomers"):
            kwargs["enumerate_stereoisomers"] = True
        if _supports_keyword(executor, "max_stereoisomers"):
            kwargs["max_stereoisomers"] = int(
                options.get("max_stereoisomers", DEFAULT_MAX_STEREOISOMERS)
            )
        if prepared_isomers is not None and _supports_keyword(
            executor, "prepared_isomers"
        ):
            kwargs["prepared_isomers"] = prepared_isomers
    if receptor_grid_cache is not None and _supports_keyword(
        executor, "receptor_grid_cache"
    ):
        kwargs["receptor_grid_cache"] = receptor_grid_cache
    return kwargs


def _invoke_executor(
    executor: Any,
    receptor_path: Path,
    ligand_path: Path,
    out_dir: Path,
    pocket: dict[str, Any] | None,
    options: Mapping[str, Any],
    *,
    prepared_isomers: list[dict[str, Any]] | None = None,
    receptor_grid_cache: Any | None = None,
) -> Any:
    kwargs = _executor_kwargs(
        executor,
        options,
        prepared_isomers=prepared_isomers,
        receptor_grid_cache=receptor_grid_cache,
    )
    return executor(receptor_path, ligand_path, out_dir, pocket, **kwargs)


def _coerce_nonnegative_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number >= 0 else default


def _hbond_summary_for_job(
    job_id: str, summary: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    """Build an evidence-only H-bond BackMap report from job summary contacts."""

    if not isinstance(summary, Mapping):
        return None
    try:
        from betelgeuze_product.hbond_backmap_report import (
            build_hbond_backmap_report,
        )
    except Exception:  # noqa: BLE001 - optional product report helper
        return None
    ranking = summary.get("ranking")
    top: Mapping[str, Any] = {}
    if (
        isinstance(ranking, list)
        and ranking
        and isinstance(ranking[0], Mapping)
    ):
        top = ranking[0]
    interactions = top.get("interactions")
    if not isinstance(interactions, Mapping):
        interactions = (
            summary.get("interactions")
            if isinstance(summary.get("interactions"), Mapping)
            else {}
        )
    score_terms = top.get("score_terms")
    if not isinstance(score_terms, Mapping):
        score_terms = {}
    count_candidates: list[Any] = [
        interactions.get("hbond_count"),
        score_terms.get("hbond_count"),
        top.get("hbond_count"),
        summary.get("hbond_count"),
    ]
    if isinstance(interactions.get("counts"), Mapping):
        count_candidates.append(interactions["counts"].get("hbond"))
    hbond_count = 0
    for candidate in count_candidates:
        if candidate is not None:
            hbond_count = _coerce_nonnegative_int(candidate, 0)
            break
    residues_value = interactions.get("key_residues")
    if residues_value is None:
        residues_value = top.get("key_residues")
    if residues_value is None:
        residues_value = summary.get("key_residues")
    key_residues: list[str] = []
    if isinstance(residues_value, (list, tuple)):
        key_residues = [str(item) for item in residues_value if item is not None]
    elif isinstance(residues_value, str) and residues_value.strip():
        key_residues = [residues_value.strip()]
    if not key_residues:
        hbonds = interactions.get("hbonds")
        if isinstance(hbonds, list):
            seen: set[str] = set()
            for contact in hbonds[:32]:
                if not isinstance(contact, Mapping):
                    continue
                label = contact.get("receptor_residue") or contact.get("residue")
                if isinstance(label, str) and label.strip() and label not in seen:
                    seen.add(label)
                    key_residues.append(label.strip())
    donor_count = _coerce_nonnegative_int(
        interactions.get("donor_count"), 0
    )
    acceptor_count = _coerce_nonnegative_int(
        interactions.get("acceptor_count"), 0
    )
    elements_value = (
        interactions.get("polar_site_elements")
        or interactions.get("elements")
        or summary.get("polar_site_elements")
        or []
    )
    elements = (
        [str(item) for item in elements_value]
        if isinstance(elements_value, (list, tuple))
        else []
    )
    roles = ["donor"] * donor_count + ["acceptor"] * acceptor_count
    evidence = {
        "claim_safe": False,
        "mapped_site_count": 0,
        "site_count": len(key_residues),
        "roles": roles,
        "role_counts": {
            "donor": donor_count,
            "acceptor": acceptor_count,
            "none": 0,
        },
        "elements": elements,
        "mapping_source": "commercial_geometric_contacts_only",
        "backmap_status": "not_assessed",
        "blocked_reason": (
            "geometric_interaction_diagnostics_only_no_onsps_mapping"
        ),
    }
    report = build_hbond_backmap_report(evidence, entry_id=str(job_id))
    report["claim_safe"] = False
    report["evidence_tier"] = "evidence_only"
    report["hbond_count"] = hbond_count
    report["key_residues"] = key_residues
    report["source_pose_rank"] = 1
    report["evidence_source"] = "commercial_geometric_contacts_only"
    return report


def _job_dir(runtime: _Runtime, job_id: str) -> Path:
    return runtime.work_dir / "jobs" / job_id


def _grid_cache_pool_key(
    receptor_bytes: bytes,
    receptor_suffix: str,
    parsed_pocket: Mapping[str, Any] | None,
    options: Mapping[str, Any],
) -> str:
    option_keys = sorted(str(key) for key in options)
    payload = {
        "schema": "betelgeuze.api_batch_grid_cache_pool_key/1.0.0",
        "receptor_sha256": hashlib.sha256(receptor_bytes).hexdigest(),
        "receptor_suffix": str(receptor_suffix),
        "pocket": dict(parsed_pocket) if isinstance(parsed_pocket, Mapping) else None,
        "options": {
            key: options.get(key)
            for key in option_keys
            if key
            in {
                "top_k",
                "refine",
                "max_conformers",
                "engine_profile",
                "scorer_version",
                "search_engine",
                "rescorer",
                "guided_seeds",
                "post_relax",
                "hip_batch",
                "grid_precision",
                "metal_coordination",
                "keep_binding_waters",
                "search_backend",
                "clean_rcsb_receptor",
                "receptor_cleaning",
                "flex_residues",
                "prepare_ph",
                "protonation_policy",
                "enumerate_stereoisomers",
                "max_stereoisomers",
            }
        },
        "effective_defaults": {
            "grid_precision": options.get("grid_precision", DEFAULT_GRID_PRECISION),
            "metal_coordination": bool(options.get("metal_coordination", False)),
            "keep_binding_waters": bool(options.get("keep_binding_waters", False)),
            "search_backend": options.get("search_backend", DEFAULT_SEARCH_BACKEND),
            "engine_profile": options.get("engine_profile", FLAGSHIP_PROFILE_ID),
            "clean_rcsb_receptor": bool(
                options.get("clean_rcsb_receptor", False)
            ),
            "receptor_cleaning": options.get("receptor_cleaning"),
            "flex_residues": options.get("flex_residues"),
        },
    }
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _shared_grid_cache_registry(
    runtime: _Runtime,
    pool_key: str,
) -> Any | None:
    with runtime.grid_cache_pool_lock:
        existing = runtime.grid_cache_pool.get(pool_key)
        if existing is not None:
            runtime.grid_cache_pool.move_to_end(pool_key)
            return existing
        try:
            from betelgeuze_app.docking_pipeline import ReceptorGridCacheRegistry
        except Exception:  # pragma: no cover - slim/fake pipeline modules
            return None
        registry = ReceptorGridCacheRegistry(
            label=f"api-batch-{pool_key[:16]}"
        )
        while len(runtime.grid_cache_pool) >= MAX_GRID_CACHE_POOL_ENTRIES:
            runtime.grid_cache_pool.popitem(last=False)
        runtime.grid_cache_pool[pool_key] = registry
        return registry


def _register_batch_state(
    runtime: _Runtime,
    batch_id: str,
    *,
    total_jobs: int,
    grid_cache_registry: Any | None,
) -> None:
    with runtime.batch_states_lock:
        runtime.batch_states[batch_id] = _BatchRuntimeState(
            batch_id=batch_id,
            total_jobs=int(total_jobs),
            remaining_jobs=int(total_jobs),
            grid_cache_registry=grid_cache_registry,
        )
        if len(runtime.batch_states) > 64:
            completed = [
                key
                for key, state in runtime.batch_states.items()
                if state.completed_monotonic is not None
            ]
            for key in completed:
                if len(runtime.batch_states) <= 64:
                    break
                runtime.batch_states.pop(key, None)


def _batch_state_for(
    runtime: _Runtime,
    batch_id: str,
) -> _BatchRuntimeState | None:
    if not batch_id:
        return None
    with runtime.batch_states_lock:
        return runtime.batch_states.get(batch_id)


def _remove_batch_state(runtime: _Runtime, batch_id: str) -> None:
    if not batch_id:
        return
    with runtime.batch_states_lock:
        runtime.batch_states.pop(batch_id, None)


def _checkpoint_job_store_wal(store: SQLiteJobStore) -> None:
    try:
        connection = sqlite3.connect(str(store.path), timeout=5.0)
        try:
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            connection.commit()
        finally:
            connection.close()
    except Exception:  # pragma: no cover - best-effort WAL maintenance
        pass


def _record_batch_job_terminal(
    runtime: _Runtime,
    batch_id: str,
    job_id: str,
) -> None:
    if not batch_id or not job_id:
        return
    checkpoint = False
    with runtime.batch_states_lock:
        state = runtime.batch_states.get(batch_id)
        if state is None:
            return
        if job_id in state.terminal_job_ids:
            return
        state.terminal_job_ids.add(job_id)
        state.remaining_jobs = max(0, state.remaining_jobs - 1)
        if state.remaining_jobs == 0:
            state.completed_monotonic = time.monotonic()
            checkpoint = True
    if checkpoint:
        _checkpoint_job_store_wal(runtime.store)
        try:
            metadata_path = _batch_file_path(runtime, batch_id)
            if metadata_path.is_file():
                metadata = json.loads(
                    metadata_path.read_text(encoding="utf-8")
                )
                if isinstance(metadata, Mapping):
                    _batch_response(runtime, metadata)
        except Exception:  # pragma: no cover - best-effort metadata refresh
            pass


def _hip_ils_batch_entrypoint_ready() -> bool:
    module = sys.modules.get(HIP_ILS_PROVIDER_MODULE)
    if module is None:
        try:
            module = importlib.import_module(HIP_ILS_PROVIDER_MODULE)
        except Exception:  # noqa: BLE001 - fail closed
            return False
    probe = getattr(module, "probe", None)
    if not callable(probe):
        return False
    try:
        probe_result = probe()
    except Exception:  # noqa: BLE001
        return False
    if not isinstance(probe_result, Mapping):
        return False
    if probe_result.get("available") is not True:
        return False
    if bool(probe_result.get("fail_closed", False)):
        return False
    is_available = getattr(module, "is_available", None)
    if callable(is_available):
        try:
            if not bool(is_available()):
                return False
        except Exception:  # noqa: BLE001
            return False
    return callable(getattr(module, "run_hip_ils_docking_batch", None))


def _direct_hip_ils_batch_selected(
    runtime: _Runtime,
    options: Mapping[str, Any],
) -> bool:
    if str(options.get("search_backend", DEFAULT_SEARCH_BACKEND)) != "hip_ils":
        return False
    if options.get("enumerate_stereoisomers") is True:
        return False
    if options.get("guided_seeds") is True or options.get("post_relax") is True:
        return False
    # Direct GPU batch execution is a production default-executor path. Keep
    # injected executors on the legacy per-job executor contract so dependency
    # injection remains observable and testable regardless of GPU availability.
    return runtime.executor is default_docking_executor


def _direct_hip_ils_batch_pipeline_kwargs(
    options: Mapping[str, Any],
    pocket: dict[str, Any] | None,
) -> dict[str, Any]:
    effective_profile = str(options.get("engine_profile") or FLAGSHIP_PROFILE_ID)
    if effective_profile in FLAGSHIP_PROFILE_ALIASES:
        engine_kwargs: dict[str, Any] = dict(FLAGSHIP_PIPELINE_KWARGS)
    elif effective_profile in LEGACY_PROFILE_ALIASES:
        engine_kwargs = {}
    else:
        raise ValueError(f"unknown engine profile: {effective_profile!r}")
    if options.get("scorer_version") is not None:
        engine_kwargs["scorer_version"] = str(options["scorer_version"])
    if options.get("search_engine") is not None:
        engine_kwargs["search_engine"] = str(options["search_engine"])
    if options.get("rescorer") is not None:
        engine_kwargs.update(_rescorer_kwargs(str(options["rescorer"])))
    requested_precision = options.get("grid_precision")
    if requested_precision is None:
        # The GPU HIP ILS provider accepts f32 search grids only; default
        # (unspecified) API option maps to the provider-qualified f32 search
        # precision.  Explicit f64 remains explicit and is not silently
        # rewritten (it fails closed at the provider boundary).
        effective_precision = "f32"
    else:
        effective_precision = str(requested_precision)
    call_kwargs: dict[str, Any] = {
        "pocket": pocket,
        "top_k": int(options.get("top_k", 5)),
        "refine": bool(options.get("refine", True)),
        "max_conformers": int(options.get("max_conformers", 8)),
        "grid_precision": effective_precision,
        "metal_coordination": bool(
            options.get("metal_coordination", False)
        ),
        "keep_binding_waters": bool(
            options.get("keep_binding_waters", False)
        ),
        "search_backend": "hip_ils",
        "flex_residues": options.get("flex_residues"),
        "guided_seeds": False,
        "post_relax": False,
    }
    clean_requested = options.get("clean_rcsb_receptor") is True or options.get(
        "receptor_cleaning"
    ) == "rcsb_opt_in"
    if clean_requested:
        call_kwargs["receptor_cleaning"] = "rcsb_opt_in"
        call_kwargs["receptor_altloc_policy"] = "highest_occupancy"
        call_kwargs["receptor_connectivity_policy"] = "record_unrepresented"
    else:
        call_kwargs["receptor_cleaning"] = "strict"
        call_kwargs["receptor_altloc_policy"] = "reject"
        call_kwargs["receptor_connectivity_policy"] = (
            "reject_unrepresented"
        )
    for name, value in engine_kwargs.items():
        if name in {"guided_seeds", "post_relax", "hip_batch"}:
            continue
        call_kwargs[name] = value
    return call_kwargs


def _write_direct_batch_failure_summary(
    job_dir: Path,
    job_id: str,
    error_message: str,
    error_code: str | None,
) -> None:
    try:
        job_dir.mkdir(parents=True, exist_ok=True)
        summary: dict[str, Any] = {
            "run_id": f"direct-{job_id[:12]}",
            "status": "failed",
            "claim_safe": False,
            "error": error_message[:1000],
            "error_code": error_code,
            "ranking": [],
            "counts": {},
            "outputs": {"summary": "summary.json"},
        }
        summary_path = job_dir / "summary.json"
        if not summary_path.exists():
            summary_path.write_text(
                json.dumps(summary, indent=2, sort_keys=True, allow_nan=False)
                + "\n",
                encoding="utf-8",
            )
        receipt_path = job_dir / "receipt.json"
        if not receipt_path.exists():
            receipt_path.write_text(
                json.dumps(
                    {
                        "run_id": summary["run_id"],
                        "status": "failed",
                        "inputs_sha256": {},
                        "outputs": {},
                        "elapsed_sec": 0.0,
                        "error": error_message[:1000],
                    },
                    indent=2,
                    sort_keys=True,
                    allow_nan=False,
                )
                + "\n",
                encoding="utf-8",
            )
    except Exception:
        pass


def _run_direct_hip_ils_batch_task(
    runtime: _Runtime,
    batch_id: str,
    metadata: Mapping[str, Any],
    job_specs: list[dict[str, Any]],
    options: Mapping[str, Any],
    parsed_pocket: Mapping[str, Any] | None,
) -> None:
    try:
        from betelgeuze_app.docking_pipeline import (
            run_hip_ils_docking_batch_pipeline,
        )

        if not job_specs:
            return
        pipeline_jobs = [
            {
                "job_id": spec["job_id"],
                "out_dir": spec["out_dir"],
                "ligand_path": spec["ligand_path"],
            }
            for spec in job_specs
        ]
        call_kwargs = _direct_hip_ils_batch_pipeline_kwargs(
            options, dict(parsed_pocket) if parsed_pocket else None
        )
        streaming_requested = bool(options.get("vs_streaming"))
        artifact_dir = _batch_artifact_dir(runtime, batch_id)
        checkpoint_path = _vs_stream_checkpoint_path(
            runtime, batch_id, options
        )
        if streaming_requested:
            artifact_dir.mkdir(parents=True, exist_ok=True)
            checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            call_kwargs.update(
                {
                    "vs_streaming": True,
                    "top_percent": float(options.get("top_percent", 10.0)),
                    "checkpoint_path": checkpoint_path,
                    "vs_batch_size": int(options.get("vs_batch_size", 64)),
                    "vs_resume": bool(options.get("vs_resume", True)),
                    "vs_store_top_pose_coords": bool(
                        options.get("store_top_pose_coords", False)
                    ),
                    "vs_hits_csv_path": artifact_dir / VS_HITS_CSV_FILENAME,
                    "enrichment_ready_path": (
                        artifact_dir / ENRICHMENT_READY_JSON_FILENAME
                    ),
                }
            )
        pipeline_result = run_hip_ils_docking_batch_pipeline(
            job_specs[0]["receptor_path"],
            pipeline_jobs,
            **call_kwargs,
        )
        provider_summary = dict(
            pipeline_result.get("provider_summary", {}) or {}
        )
        try:
            updated_metadata = dict(metadata)
            updated_metadata["hip_ils_provider_batch"] = provider_summary
            updated_metadata["hip_ils_batch_launch_count"] = int(
                provider_summary.get("launch_count", 0)
            )
            vs_meta = pipeline_result.get("vs_streaming")
            if streaming_requested:
                if not isinstance(vs_meta, Mapping):
                    vs_meta = {
                        "enabled": True,
                        "top_percent": float(
                            options.get("top_percent", 10.0)
                        ),
                        "checkpoint_path": str(checkpoint_path),
                        "vs_hits_csv": (
                            VS_HITS_CSV_FILENAME
                            if (
                                artifact_dir / VS_HITS_CSV_FILENAME
                            ).is_file()
                            else None
                        ),
                        "enrichment_ready_json": (
                            ENRICHMENT_READY_JSON_FILENAME
                            if (
                                artifact_dir
                                / ENRICHMENT_READY_JSON_FILENAME
                            ).is_file()
                            else None
                        ),
                        "claim_safe": False,
                        "calibrated": False,
                        "scientifically_validated": False,
                    }
                updated_metadata["vs_streaming"] = dict(vs_meta)
                updated_metadata["vs_checkpoint_path"] = str(
                    checkpoint_path
                )
            _write_batch_metadata(runtime, updated_metadata)
        except Exception:
            pass
        results_by_job = {
            str(item.get("job_id") or ""): item
            for item in pipeline_result.get("results", [])
            if isinstance(item, Mapping)
        }
        for spec in job_specs:
            job_id = str(spec["job_id"])
            job_dir = Path(spec["out_dir"])
            item = results_by_job.get(job_id)
            current = runtime.store.get_job(job_id) or {}
            if str(current.get("status")) == "cancelled":
                _record_batch_job_terminal(runtime, batch_id, job_id)
                continue
            if item is not None and str(item.get("status")) == "ok":
                runtime.store.update_job(
                    job_id,
                    status="completed",
                    result_file="summary.json",
                )
                _record_docking_job("succeeded")
            else:
                error_message = str(
                    (item or {}).get("error")
                    or "HIP ILS direct batch job failed"
                )
                error_code = (item or {}).get("error_code")
                if not (job_dir / "summary.json").is_file():
                    _write_direct_batch_failure_summary(
                        job_dir,
                        job_id,
                        error_message,
                        error_code,
                    )
                runtime.store.update_job(
                    job_id,
                    status="failed",
                    error=error_message[:1000],
                    result_file=(
                        "summary.json"
                        if (job_dir / "summary.json").is_file()
                        else ""
                    ),
                )
                _record_docking_job("failed")
            _record_batch_job_terminal(runtime, batch_id, job_id)
    except Exception as exc:  # noqa: BLE001 - fail closed batch task
        error_message = (
            f"{type(exc).__name__}: {exc}"[:1000]
        )
        checkpoint_code = _vs_checkpoint_exception_code(exc)
        error_code = getattr(exc, "error_code", None) or checkpoint_code or (
            "rescorer_unavailable"
            if "rescorer_unavailable" in error_message.lower()
            else
            "hip_ils_unavailable"
            if "hip_ils" in error_message.lower()
            else None
        )
        for spec in job_specs:
            job_id = str(spec["job_id"])
            job_dir = Path(spec["out_dir"])
            try:
                _write_direct_batch_failure_summary(
                    job_dir, job_id, error_message, error_code
                )
                runtime.store.update_job(
                    job_id,
                    status="failed",
                    error=error_message,
                    result_file="summary.json",
                )
                _record_docking_job("failed")
            except Exception:
                pass
            _record_batch_job_terminal(runtime, batch_id, job_id)
        if bool(options.get("vs_streaming")):
            try:
                updated_metadata = dict(metadata)
                updated_metadata["vs_streaming"] = {
                    "enabled": True,
                    "status": "failed",
                    "completed": False,
                    "checkpoint_path": str(
                        _vs_stream_checkpoint_path(
                            runtime, batch_id, options
                        )
                    ),
                    "error": error_message,
                    "error_code": error_code,
                    "claim_safe": False,
                    "calibrated": False,
                    "scientifically_validated": False,
                }
                _write_batch_metadata(runtime, updated_metadata)
            except Exception:
                pass
            _checkpoint_job_store_wal(runtime.store)


def _handle_for(runtime: _Runtime, job_id: str) -> _JobHandle:
    with runtime.jobs_lock:
        handle = runtime.jobs.get(job_id)
        if handle is None:
            handle = _JobHandle(job_id=job_id, job_dir=_job_dir(runtime, job_id))
            runtime.jobs[job_id] = handle
        return handle


def _get_runtime(app: FastAPI) -> _Runtime:
    runtime = getattr(app.state, "commercial_runtime", None)
    if runtime is not None:
        _ensure_runtime_started(runtime)
        return runtime
    config = app.state.commercial_config
    with config["lock"]:
        runtime = getattr(app.state, "commercial_runtime", None)
        if runtime is None:
            work_dir = Path(config["work_dir"])
            work_dir.mkdir(parents=True, exist_ok=True)
            runtime = _Runtime(
                work_dir=work_dir,
                store=SQLiteJobStore(work_dir / "jobs.sqlite3"),
                executor=config["executor"],
                job_pool=config["job_pool"],
                max_workers=int(config.get("max_workers", 2)),
                lease_seconds=_env_positive_int(
                    "BETELGEUZE_WORKER_LEASE_SECONDS",
                    DEFAULT_WORKER_LEASE_SECONDS,
                ),
                heartbeat_interval_seconds=_env_positive_float(
                    "BETELGEUZE_WORKER_HEARTBEAT_INTERVAL_SECONDS",
                    DEFAULT_WORKER_HEARTBEAT_INTERVAL_SECONDS,
                ),
            )
            app.state.commercial_runtime = runtime
    _ensure_runtime_started(runtime)
    return runtime


def _max_concurrent_jobs() -> int:
    raw = os.environ.get("BETELGEUZE_MAX_CONCURRENT_JOBS", "2")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 2
    return max(1, value)


def _schedule_jobs(runtime: _Runtime) -> None:
    """Fill available worker slots when claimable jobs exist."""

    with runtime.jobs_lock:
        if runtime.stop_event.is_set():
            return
        if runtime.active_workers >= runtime.max_workers:
            return
        try:
            claimable = runtime.store.has_claimable_jobs()
        except Exception:
            claimable = False
        if not claimable:
            return
        while runtime.active_workers < runtime.max_workers:
            runtime.active_workers += 1
            try:
                runtime.job_pool.submit(_worker_task, runtime)
            except Exception:
                runtime.active_workers -= 1
                break


def _resume_incomplete_cpu_vs_streaming_batches(runtime: _Runtime) -> None:
    """Resume any interrupted CPU VS streaming batches before generic scheduling."""

    batches_dir = runtime.work_dir / BATCH_DIR_NAME
    if not batches_dir.is_dir():
        return
    try:
        entries = sorted(batches_dir.iterdir())
    except OSError:
        return
    for entry in entries:
        if (
            entry.is_symlink()
            or not entry.is_file()
            or not entry.name.endswith(".json")
        ):
            continue
        batch_id = entry.name[: -len(".json")]
        if not SAFE_BATCH_ID_RE.fullmatch(batch_id):
            continue
        try:
            metadata = json.loads(entry.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(metadata, dict):
            continue
        if metadata.get("vs_streaming_requested") is not True:
            continue
        if metadata.get("hip_ils_batch_direct") is True:
            continue
        vs_info = metadata.get("vs_streaming")
        vs_status = (
            str(vs_info.get("status") or "").lower()
            if isinstance(vs_info, Mapping)
            else ""
        )
        if (
            vs_status in {"completed", "succeeded", "failed"}
            or (isinstance(vs_info, Mapping) and vs_info.get("completed") is True)
        ):
            continue
        raw_specs = metadata.get("vs_job_specs")
        if not isinstance(raw_specs, list) or not raw_specs:
            continue
        job_specs = [
            dict(item)
            for item in raw_specs
            if isinstance(item, Mapping)
            and isinstance(item.get("job_id"), str)
            and isinstance(item.get("out_dir"), str)
            and isinstance(item.get("receptor_path"), str)
            and isinstance(item.get("ligand_path"), str)
        ]
        if not job_specs:
            continue
        has_active_child = False
        for spec in job_specs:
            jid = str(spec["job_id"])
            rec = runtime.store.get_job(jid) or {}
            status = str(rec.get("status") or "")
            if status in STORE_TERMINAL_STATUSES:
                continue
            has_active_child = True
            if status != "running":
                try:
                    runtime.store.update_job(jid, status="running")
                except Exception:
                    pass
        if not has_active_child:
            continue
        options = (
            dict(metadata.get("options"))
            if isinstance(metadata.get("options"), Mapping)
            else {}
        )
        options["vs_resume"] = True
        parsed_pocket = (
            dict(metadata.get("vs_pocket"))
            if isinstance(metadata.get("vs_pocket"), Mapping)
            else None
        )
        try:
            runtime.job_pool.submit(
                _run_vs_streaming_cpu_batch_task,
                runtime,
                batch_id,
                dict(metadata),
                job_specs,
                options,
                parsed_pocket,
            )
        except Exception:
            _run_vs_streaming_cpu_batch_task(
                runtime,
                batch_id,
                dict(metadata),
                job_specs,
                options,
                parsed_pocket,
            )


def _resume_incomplete_direct_vs_streaming_batches(
    runtime: _Runtime,
) -> None:
    """Resume interrupted direct HIP ILS streaming batches from checkpoint."""

    batches_dir = runtime.work_dir / BATCH_DIR_NAME
    if not batches_dir.is_dir():
        return
    try:
        entries = sorted(batches_dir.iterdir())
    except OSError:
        return
    for entry in entries:
        if (
            entry.is_symlink()
            or not entry.is_file()
            or not entry.name.endswith(".json")
        ):
            continue
        batch_id = entry.name[: -len(".json")]
        if not SAFE_BATCH_ID_RE.fullmatch(batch_id):
            continue
        try:
            metadata = json.loads(entry.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(metadata, dict):
            continue
        if metadata.get("vs_streaming_requested") is not True:
            continue
        if metadata.get("hip_ils_batch_direct") is not True:
            continue
        vs_info = metadata.get("vs_streaming")
        vs_status = (
            str(vs_info.get("status") or "").lower()
            if isinstance(vs_info, Mapping)
            else ""
        )
        if (
            vs_status in {"completed", "succeeded", "failed"}
            or (isinstance(vs_info, Mapping) and vs_info.get("completed") is True)
        ):
            continue
        raw_specs = metadata.get("vs_job_specs")
        if not isinstance(raw_specs, list) or not raw_specs:
            continue
        job_specs = [
            dict(item)
            for item in raw_specs
            if isinstance(item, Mapping)
            and isinstance(item.get("job_id"), str)
            and isinstance(item.get("out_dir"), str)
            and isinstance(item.get("receptor_path"), str)
            and isinstance(item.get("ligand_path"), str)
        ]
        if not job_specs:
            continue
        has_active_child = False
        for spec in job_specs:
            jid = str(spec["job_id"])
            rec = runtime.store.get_job(jid) or {}
            status = str(rec.get("status") or "")
            if status in STORE_TERMINAL_STATUSES:
                continue
            has_active_child = True
            if status != "running":
                try:
                    runtime.store.update_job(jid, status="running")
                except Exception:
                    pass
        if not has_active_child:
            continue
        options = (
            dict(metadata.get("options"))
            if isinstance(metadata.get("options"), Mapping)
            else {}
        )
        options["vs_resume"] = True
        parsed_pocket = (
            dict(metadata.get("vs_pocket"))
            if isinstance(metadata.get("vs_pocket"), Mapping)
            else None
        )
        try:
            runtime.job_pool.submit(
                _run_direct_hip_ils_batch_task,
                runtime,
                batch_id,
                dict(metadata),
                job_specs,
                options,
                parsed_pocket,
            )
        except Exception:
            _run_direct_hip_ils_batch_task(
                runtime,
                batch_id,
                dict(metadata),
                job_specs,
                options,
                parsed_pocket,
            )


def _write_vs_mismatch_failure_summary(
    job_dir: Path,
    job_id: str,
    error_message: str,
) -> None:
    try:
        job_dir.mkdir(parents=True, exist_ok=True)
        summary = {
            "run_id": f"mismatch-{job_id[:12]}",
            "status": "failed",
            "claim_safe": False,
            "error": error_message[:1000],
            "error_code": "vs_streaming_artifact_mismatch",
            "ranking": [],
            "counts": {},
            "outputs": {"summary": "summary.json"},
        }
        _write_json_atomic(job_dir / "summary.json", summary)
        receipt = {
            "run_id": summary["run_id"],
            "status": "failed",
            "inputs_sha256": {},
            "outputs": {"summary": "summary.json"},
            "elapsed_sec": 0.0,
            "error": error_message[:1000],
            "error_code": "vs_streaming_artifact_mismatch",
        }
        _write_json_atomic(job_dir / "receipt.json", receipt)
    except Exception:
        pass


def _vs_streaming_disk_mismatch_reason(
    runtime: _Runtime,
    metadata: Mapping[str, Any],
) -> str | None:
    if metadata.get("vs_streaming_requested") is not True:
        return None
    job_ids = [
        str(job_id)
        for job_id in metadata.get("job_ids", [])
        if isinstance(job_id, str)
    ]
    if not job_ids:
        return None
    vs_info = metadata.get("vs_streaming")
    vs_status = (
        str(vs_info.get("status") or "").lower()
        if isinstance(vs_info, Mapping)
        else ""
    )
    completed_claim = (
        vs_status in {"completed", "succeeded"}
        or (
            isinstance(vs_info, Mapping)
            and vs_info.get("completed") is True
        )
    )
    completed_jobs: list[str] = []
    for job_id in job_ids:
        record = runtime.store.get_job(job_id) or {}
        status = str(record.get("status") or "")
        if status in {"completed", "succeeded"}:
            completed_jobs.append(job_id)
            job_dir = _job_dir(runtime, job_id)
            summary_path = job_dir / "summary.json"
            if not summary_path.is_file():
                return (
                    "vs_streaming_artifact_mismatch: SQLite job "
                    f"{job_id} marked {status} but summary.json is missing"
                )
            try:
                summary = json.loads(
                    summary_path.read_text(encoding="utf-8")
                )
            except (OSError, json.JSONDecodeError):
                return (
                    "vs_streaming_artifact_mismatch: SQLite job "
                    f"{job_id} summary.json unreadable"
                )
            if not isinstance(summary, Mapping):
                return (
                    "vs_streaming_artifact_mismatch: SQLite job "
                    f"{job_id} summary.json is not an object"
                )
            summary_status = str(summary.get("status") or "").lower()
            if summary_status not in {
                "ok",
                "succeeded",
                "completed",
            }:
                return (
                    "vs_streaming_artifact_mismatch: SQLite job "
                    f"{job_id} marked {status} but disk summary status "
                    f"is {summary_status!r}"
                )
    if not completed_claim and not completed_jobs:
        return None
    batch_id = str(metadata.get("batch_id") or "")
    artifact_dir = _batch_artifact_dir(runtime, batch_id)
    csv_path = artifact_dir / VS_HITS_CSV_FILENAME
    json_path = artifact_dir / ENRICHMENT_READY_JSON_FILENAME
    if not csv_path.is_file():
        return (
            "vs_streaming_artifact_mismatch: batch artifact "
            "vs_hits.csv missing"
        )
    if not json_path.is_file():
        return (
            "vs_streaming_artifact_mismatch: batch artifact "
            "enrichment_ready.json missing"
        )
    try:
        enrichment = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return (
            "vs_streaming_artifact_mismatch: enrichment_ready.json "
            "unreadable"
        )
    if not isinstance(enrichment, Mapping):
        return (
            "vs_streaming_artifact_mismatch: enrichment_ready.json "
            "is not an object"
        )
    if enrichment.get("claim_safe") is not False:
        return (
            "vs_streaming_artifact_mismatch: enrichment_ready "
            "claim_safe must be false"
        )
    counts = enrichment.get("counts")
    if not isinstance(counts, Mapping):
        return (
            "vs_streaming_artifact_mismatch: enrichment_ready counts "
            "missing"
        )
    if completed_claim:
        if enrichment.get("completed") is not True:
            return (
                "vs_streaming_artifact_mismatch: metadata claims "
                "completed but enrichment_ready is not completed"
            )
        if int(counts.get("n_cases", -1)) != len(job_ids):
            return (
                "vs_streaming_artifact_mismatch: enrichment_ready "
                "n_cases mismatch"
            )
        if int(counts.get("n_completed", -1)) != len(job_ids):
            return (
                "vs_streaming_artifact_mismatch: enrichment_ready "
                "n_completed mismatch"
            )
        if int(counts.get("hits_count", -1)) != int(
            enrichment.get("hits_count", -2)
        ):
            return (
                "vs_streaming_artifact_mismatch: enrichment_ready "
                "hits_count mismatch"
            )
    try:
        csv_rows = list(
            csv.DictReader(
                csv_path.read_text(encoding="utf-8").splitlines()
            )
        )
    except (OSError, csv.Error):
        return (
            "vs_streaming_artifact_mismatch: vs_hits.csv unreadable"
        )
    if completed_claim and len(csv_rows) != int(
        enrichment.get("hits_count", -1)
    ):
        return (
            "vs_streaming_artifact_mismatch: vs_hits.csv row count "
            "does not match enrichment_ready hits_count"
        )
    for row in csv_rows:
        if str(row.get("claim_safe", "")).lower() != "false":
            return (
                "vs_streaming_artifact_mismatch: vs_hits.csv row "
                "claim_safe must be false"
            )
        if str(row.get("case_id", "")) not in set(job_ids):
            return (
                "vs_streaming_artifact_mismatch: vs_hits.csv case_id "
                "not bound to batch job_ids"
            )
    checkpoint_path = metadata.get("vs_checkpoint_path") or (
        vs_info.get("checkpoint_path")
        if isinstance(vs_info, Mapping)
        else None
    )
    if completed_claim:
        if not isinstance(checkpoint_path, str) or not Path(
            checkpoint_path
        ).is_file():
            return (
                "vs_streaming_artifact_mismatch: checkpoint file missing"
            )
        checkpoint_file = Path(checkpoint_path)
        extra = (
            vs_info.get("extra")
            if isinstance(vs_info, Mapping)
            else None
        )
        cpu_batch = (
            isinstance(extra, Mapping)
            and extra.get("cpu_chunked") is True
        )
        checkpoint_header_schema: str | None = None
        try:
            first_line = checkpoint_file.read_text(
                encoding="utf-8"
            ).splitlines()[0]
            header_payload = json.loads(first_line)
            if isinstance(header_payload, Mapping):
                schema_raw = header_payload.get("schema_id")
                if isinstance(schema_raw, str):
                    checkpoint_header_schema = schema_raw
        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            IndexError,
        ):
            if cpu_batch:
                return (
                    "vs_streaming_artifact_mismatch: checkpoint "
                    "header unreadable"
                )
        if cpu_batch or checkpoint_header_schema == (
            "betelgeuze.vs_streaming_checkpoint/2.0.0"
        ):
            expected_checkpoint_sha = (
                vs_info.get("checkpoint_sha256")
                if isinstance(vs_info, Mapping)
                else None
            )
            if isinstance(
                expected_checkpoint_sha, str
            ) and expected_checkpoint_sha:
                actual_checkpoint_sha = hashlib.sha256(
                    checkpoint_file.read_bytes()
                ).hexdigest()
                if actual_checkpoint_sha != expected_checkpoint_sha:
                    return (
                        "vs_streaming_artifact_mismatch: checkpoint file "
                        "sha256 does not match metadata"
                    )
            try:
                from betelgeuze_app import (
                    docking_pipeline as pipeline_module,
                )

                loaded = pipeline_module.vs_load_checkpoint_v2(
                    checkpoint_file
                )
                loaded_batches = loaded.get("batches") or {}
            except Exception as exc:  # noqa: BLE001 - fail closed
                return (
                    "vs_streaming_artifact_mismatch: checkpoint "
                    f"validation failed: {exc}"
                )
            result_case_ids = {
                str(result.get("case_id"))
                for batch in loaded_batches.values()
                if isinstance(batch, Mapping)
                for result in batch.get("results", [])
                if isinstance(result, Mapping)
            }
            for job_id in job_ids:
                record = runtime.store.get_job(job_id) or {}
                if str(record.get("status") or "") in {
                    "completed",
                    "succeeded",
                } and job_id not in result_case_ids:
                    return (
                        "vs_streaming_artifact_mismatch: checkpoint missing "
                        f"completed job result for {job_id}"
                    )
    return None


def _validate_vs_streaming_batch_disk_state(runtime: _Runtime) -> None:
    """Fail closed when terminal SQLite status disagrees with disk artifacts."""

    batches_dir = runtime.work_dir / BATCH_DIR_NAME
    if not batches_dir.is_dir():
        return
    try:
        entries = sorted(batches_dir.iterdir())
    except OSError:
        return
    mutated = False
    for entry in entries:
        if (
            entry.is_symlink()
            or not entry.is_file()
            or not entry.name.endswith(".json")
        ):
            continue
        batch_id = entry.name[: -len(".json")]
        if not SAFE_BATCH_ID_RE.fullmatch(batch_id):
            continue
        try:
            metadata = json.loads(entry.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(metadata, dict):
            continue
        try:
            reason = _vs_streaming_disk_mismatch_reason(
                runtime, metadata
            )
        except Exception as exc:  # noqa: BLE001 - fail closed
            reason = (
                f"vs_streaming_artifact_mismatch: validation error: {exc}"
            )
        if reason is None:
            continue
        mutated = True
        for job_id in metadata.get("job_ids", []):
            if not isinstance(job_id, str):
                continue
            record = runtime.store.get_job(job_id) or {}
            if str(record.get("status") or "") not in {
                "completed",
                "succeeded",
            }:
                continue
            job_dir = _job_dir(runtime, job_id)
            try:
                _write_vs_mismatch_failure_summary(
                    job_dir, job_id, reason
                )
                runtime.store.update_job(
                    job_id,
                    status="failed",
                    error=reason[:1000],
                    result_file="summary.json",
                )
                _record_docking_job("failed")
            except Exception:
                pass
        try:
            updated = dict(metadata)
            vs_info = (
                dict(metadata.get("vs_streaming"))
                if isinstance(metadata.get("vs_streaming"), Mapping)
                else {"enabled": True}
            )
            vs_info.update(
                {
                    "enabled": True,
                    "status": "failed",
                    "completed": False,
                    "error": reason[:1000],
                    "error_code": "vs_streaming_artifact_mismatch",
                    "claim_safe": False,
                    "calibrated": False,
                    "scientifically_validated": False,
                }
            )
            updated["vs_streaming"] = vs_info
            _write_batch_metadata(runtime, updated)
        except Exception:
            pass
    if mutated:
        _checkpoint_job_store_wal(runtime.store)


def _ensure_runtime_started(runtime: _Runtime) -> None:
    """Recover stale running jobs once and start scheduling queued work."""

    with runtime.startup_lock:
        if runtime.started:
            return
        runtime.started = True
        try:
            recovered = runtime.store.recover_stale_running_jobs()
        except Exception:
            recovered = []
        for record in recovered:
            if _public_status(record.get("status")) == "failed":
                _record_docking_job("failed")
        _resume_incomplete_direct_vs_streaming_batches(runtime)
        _resume_incomplete_cpu_vs_streaming_batches(runtime)
        _validate_vs_streaming_batch_disk_state(runtime)
    _schedule_jobs(runtime)


def _shutdown_runtime(runtime: _Runtime) -> None:
    """Stop claiming, release active leases, and prevent orphan running rows."""

    with runtime.startup_lock:
        if runtime.shutdown_done:
            return
        runtime.shutdown_done = True
    with runtime.jobs_lock:
        # Set the stop flag under the same lock used by worker acquisition so
        # a lingering worker cannot pass the loop guard, claim a job released
        # below, and burn an extra attempt during graceful shutdown.
        runtime.stop_event.set()
        claims = list(runtime.active_claims.items())
        runtime.active_claims.clear()
    needs_recovery_fallback = False
    for job_id, claim in claims:
        stop_heartbeat = claim.get("stop_heartbeat")
        if isinstance(stop_heartbeat, threading.Event):
            stop_heartbeat.set()
        worker_id = str(claim.get("worker_id") or "")
        attempt_token = str(claim.get("attempt_token") or "")
        if not worker_id or not attempt_token:
            needs_recovery_fallback = True
            continue
        try:
            released = runtime.store.release_job_for_retry(
                job_id,
                worker_id,
                attempt_token=attempt_token,
                error="server shutting down",
            )
        except Exception:
            released = None
        if released is None:
            needs_recovery_fallback = True
        elif str(released.get("status")) == "failed":
            _record_docking_job("failed")
    if needs_recovery_fallback:
        try:
            recovered = runtime.store.recover_stale_running_jobs(
                error="server shutting down",
            )
        except Exception:
            recovered = []
        allowed_job_ids = {job_id for job_id, _ in claims}
        for record in recovered:
            if (
                str(record.get("job_id")) in allowed_job_ids
                and _public_status(record.get("status")) == "failed"
            ):
                _record_docking_job("failed")
    with runtime.grid_cache_pool_lock:
        runtime.grid_cache_pool.clear()


def _validate_job_id(job_id: str) -> str:
    if not SAFE_JOB_ID_RE.fullmatch(job_id or ""):
        raise HTTPException(status_code=400, detail="invalid job id")
    return job_id


def _get_record(runtime: _Runtime, job_id: str) -> dict[str, Any] | None:
    return runtime.store.get_job(_validate_job_id(job_id))


def _local_confined_open(job_dir: Path, filename: str) -> BinaryIO:
    """Self-contained no-symlink open used when artifact_access is unavailable."""

    directory_flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    file_flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    dir_fd = os.open(job_dir, directory_flags)
    try:
        file_fd = os.open(filename, file_flags, dir_fd=dir_fd)
    finally:
        os.close(dir_fd)
    try:
        metadata = os.fstat(file_fd)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise OSError("artifact is not a regular single-link file")
        return os.fdopen(file_fd, "rb")
    except Exception:
        os.close(file_fd)
        raise


def _open_artifact_handle(job_dir: Path, filename: str) -> BinaryIO:
    if open_confined_regular_file is None:
        return _local_confined_open(job_dir, filename)
    _, handle = open_confined_regular_file(job_dir, filename, label="artifact")
    return handle


def _read_summary_json(job_dir: Path) -> dict[str, Any] | None:
    if read_confined_json_object is not None:
        try:
            return read_confined_json_object(job_dir, "summary.json", label="summary")
        except HTTPException:
            return None
    try:
        with _local_confined_open(job_dir, "summary.json") as handle:
            payload = handle.read(16 * 1024 * 1024 + 1)
    except (OSError, ValueError):
        return None
    if len(payload) > 16 * 1024 * 1024:
        return None
    try:
        decoded = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return decoded if isinstance(decoded, dict) else None


def _read_preparation_json(job_dir: Path) -> dict[str, Any] | None:
    try:
        with _local_confined_open(job_dir, PREPARATION_JSON_FILENAME) as handle:
            payload = handle.read(PREPARATION_MAX_METADATA_BYTES + 1)
    except (OSError, ValueError, HTTPException):
        return None
    if len(payload) > PREPARATION_MAX_METADATA_BYTES:
        return None
    try:
        decoded = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return decoded if isinstance(decoded, dict) else None


def _artifact_names(job_dir: Path) -> list[str]:
    if not job_dir.is_dir():
        return []
    names: list[str] = []
    for entry in job_dir.iterdir():
        if entry.is_symlink() or not entry.is_file():
            continue
        if SAFE_ARTIFACT_RE.fullmatch(entry.name) and ".." not in entry.name:
            names.append(entry.name)
    return sorted(names)


def _progress_for(status: str) -> dict[str, Any]:
    public_status = _public_status(status)
    stages = {
        "queued": "waiting",
        "running": "docking",
        "succeeded": "done",
        "failed": "done",
        "cancelled": "done",
    }
    return {
        "stage": stages.get(public_status, public_status),
        "terminal": public_status in TERMINAL_STATUSES,
    }


def _job_response(runtime: _Runtime, record: dict[str, Any]) -> dict[str, Any]:
    job_id = str(record.get("job_id") or "")
    job_dir = _job_dir(runtime, job_id)
    status = _public_status(record.get("status") or "queued")
    summary: dict[str, Any] | None = None
    if (job_dir / "summary.json").is_file():
        summary = _read_summary_json(job_dir)
    raw_error = str(record.get("error") or "")
    error = raw_error if status in {"failed", "cancelled"} else ""
    options = _job_options(record)
    effective_profile = options.get("engine_profile", FLAGSHIP_PROFILE_ID)
    is_flagship = effective_profile in FLAGSHIP_PROFILE_ALIASES
    request = record.get("request")
    if not isinstance(request, Mapping):
        request = {}
    preparation_payload: dict[str, Any] | None = None
    request_preparation = request.get("preparation")
    prepared_sdf_path = job_dir / PREPARATION_SDF_FILENAME
    prep_json_path = job_dir / PREPARATION_JSON_FILENAME
    if (
        isinstance(request_preparation, Mapping)
        or prepared_sdf_path.is_file()
        or prep_json_path.is_file()
    ):
        file_preparation = _read_preparation_json(job_dir)
        if file_preparation is not None:
            preparation_payload = dict(file_preparation)
        elif isinstance(request_preparation, Mapping):
            preparation_payload = dict(request_preparation)
        else:
            preparation_payload = {}
        prepared_sdf_ready = bool(
            prepared_sdf_path.is_file() and prepared_sdf_path.stat().st_size > 0
        )
        preparation_json_ready = bool(
            prep_json_path.is_file() and prep_json_path.stat().st_size > 0
        )
        preparation_payload["sdf_filename"] = PREPARATION_SDF_FILENAME
        preparation_payload["prepared_ligand_sdf"] = PREPARATION_SDF_FILENAME
        preparation_payload["preparation_json"] = PREPARATION_JSON_FILENAME
        preparation_payload["prepared_ligand_sdf_available"] = prepared_sdf_ready
        preparation_payload["preparation_metadata_available"] = preparation_json_ready
        preparation_payload["artifact_ready"] = bool(
            prepared_sdf_ready and preparation_json_ready
        )
        for flag in (
            "claim_safe",
            "calibrated",
            "scientifically_validated",
            "scientific_validity_green",
            "product_qualified",
        ):
            preparation_payload[flag] = False
    stereoisomers_info: dict[str, Any] | None = None
    stereoisomer_count: int | None = None
    if isinstance(summary, Mapping) and isinstance(summary.get("stereoisomers"), Mapping):
        stereoisomers_info = dict(summary["stereoisomers"])
        raw_cnt = stereoisomers_info.get("count")
        if isinstance(raw_cnt, int) and not isinstance(raw_cnt, bool):
            stereoisomer_count = raw_cnt
    elif options.get("enumerate_stereoisomers") is True:
        raw_req_cnt = request.get("stereoisomer_count")
        raw_req_smiles = request.get("isomer_smiles")
        if (
            not isinstance(raw_req_cnt, int)
            and isinstance(preparation_payload, Mapping)
            and isinstance(preparation_payload.get("stereoisomer_count"), int)
        ):
            raw_req_cnt = preparation_payload["stereoisomer_count"]
        if (
            not isinstance(raw_req_smiles, list)
            and isinstance(preparation_payload, Mapping)
            and isinstance(preparation_payload.get("isomer_smiles"), list)
        ):
            raw_req_smiles = preparation_payload["isomer_smiles"]
        if isinstance(raw_req_cnt, int) and not isinstance(raw_req_cnt, bool):
            stereoisomer_count = raw_req_cnt
        stereoisomers_info = {
            "enabled": True,
            "count": stereoisomer_count,
            "max_stereoisomers": int(
                options.get("max_stereoisomers", DEFAULT_MAX_STEREOISOMERS)
            ),
            "isomer_smiles": list(raw_req_smiles) if isinstance(raw_req_smiles, list) else [],
            "isomer_summary_csv": (
                ISOMER_SUMMARY_CSV_FILENAME
                if (job_dir / ISOMER_SUMMARY_CSV_FILENAME).is_file()
                else None
            ),
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
        }
    summary_mapping = summary if isinstance(summary, Mapping) else None
    grid_cache_hits = _coerce_nonnegative_int(
        summary_mapping.get("grid_cache_hits") if summary_mapping else 0,
        0,
    )
    grid_cache_misses = _coerce_nonnegative_int(
        summary_mapping.get("grid_cache_misses") if summary_mapping else 0,
        0,
    )
    if summary_mapping is not None and isinstance(
        summary_mapping.get("grid_cache_hit_rate"), (int, float)
    ) and not isinstance(summary_mapping.get("grid_cache_hit_rate"), bool):
        grid_cache_hit_rate = float(summary_mapping["grid_cache_hit_rate"])
        if not math.isfinite(grid_cache_hit_rate):
            grid_cache_hit_rate = 0.0
    else:
        total_grid_calls = grid_cache_hits + grid_cache_misses
        grid_cache_hit_rate = (
            float(grid_cache_hits) / float(total_grid_calls)
            if total_grid_calls > 0
            else 0.0
        )
    grid_precision = str(
        options.get("grid_precision")
        or (
            summary_mapping.get("grid_precision")
            if summary_mapping is not None
            else None
        )
        or DEFAULT_GRID_PRECISION
    )
    search_backend = str(
        options.get("search_backend")
        or (
            summary_mapping.get("search_backend")
            if summary_mapping is not None
            else None
        )
        or DEFAULT_SEARCH_BACKEND
    )
    metal_coordination = bool(
        options.get("metal_coordination", False)
        or (
            summary_mapping.get("metal_coordination")
            if summary_mapping is not None
            else False
        )
    )
    keep_binding_waters = bool(
        options.get("keep_binding_waters", False)
        or (
            summary_mapping.get("keep_binding_waters")
            if summary_mapping is not None
            else False
        )
    )
    flex_residues_payload: list[str] | None = None
    if isinstance(options.get("flex_residues"), (list, tuple)):
        flex_residues_payload = [
            str(item) for item in options["flex_residues"]
        ]
    elif summary_mapping is not None and isinstance(
        summary_mapping.get("flex_residues"), (list, tuple)
    ):
        flex_residues_payload = [
            str(item) for item in summary_mapping["flex_residues"]
        ]
    flex_sidechains_payload = (
        summary_mapping.get("flex_sidechains")
        if summary_mapping is not None
        else None
    )
    flex_refinement_payload = (
        summary_mapping.get("flex_refinement")
        if summary_mapping is not None
        else None
    )
    geometry_validation_payload = (
        summary_mapping.get("geometry_validation")
        if summary_mapping is not None
        else None
    )
    chi_angles_payload = (
        summary_mapping.get("chi_angles")
        if summary_mapping is not None
        else None
    )
    binding_waters_payload = (
        summary_mapping.get("binding_waters")
        if summary_mapping is not None
        else None
    )
    metal_ions_payload = (
        summary_mapping.get("metal_ions")
        if summary_mapping is not None
        else None
    )
    resolved_rescorer_model = (
        "r4"
        if options.get("rescorer_model") == "r4"
        or options.get("rescorer") == "r4"
        or (
            summary_mapping is not None
            and summary_mapping.get("rescorer_model") == "r4"
        )
        else "r35"
    )
    r4_summary_payload = (
        summary_mapping.get("rescorer_r4")
        if summary_mapping is not None
        else None
    )
    r4_pose_fields: dict[str, Any] = {}
    r4_field_names = (
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
    )
    if isinstance(summary_mapping, Mapping):
        candidates: list[Mapping[str, Any]] = [summary_mapping]
        if isinstance(summary_mapping.get("rescorer_r4"), Mapping):
            candidates.append(summary_mapping["rescorer_r4"])
        ranking_value = summary_mapping.get("ranking")
        if (
            isinstance(ranking_value, (list, tuple))
            and ranking_value
            and isinstance(ranking_value[0], Mapping)
        ):
            candidates.append(ranking_value[0])
            if isinstance(ranking_value[0].get("rescorer_r4"), Mapping):
                candidates.append(ranking_value[0]["rescorer_r4"])
        if all(
            any(name in candidate for candidate in candidates)
            for name in r4_field_names
        ):
            r4_pose_fields = {
                name: next(
                    candidate[name]
                    for candidate in candidates
                    if name in candidate
                )
                for name in r4_field_names
            }
    return {
        "job_id": job_id,
        "status": status,
        "progress": _progress_for(status),
        "error": error or None,
        "created_at_utc": record.get("created_at_utc"),
        "updated_at_utc": record.get("updated_at_utc"),
        "options": options,
        "top_k": options["top_k"],
        "refine": options["refine"],
        "max_conformers": options["max_conformers"],
        "guided_seeds": bool(options.get("guided_seeds", False)),
        "post_relax": bool(options.get("post_relax", False)),
        "hip_batch": bool(options.get("hip_batch", False)),
        "grid_precision": grid_precision,
        "metal_coordination": metal_coordination,
        "keep_binding_waters": keep_binding_waters,
        "search_backend": search_backend,
        "grid_cache_hits": int(grid_cache_hits),
        "grid_cache_misses": int(grid_cache_misses),
        "grid_cache_hit_rate": float(grid_cache_hit_rate),
        "clean_rcsb_receptor": bool(
            options.get("clean_rcsb_receptor") is True
            or options.get("receptor_cleaning") == "rcsb_opt_in"
        ),
        "receptor_cleaning": str(
            options.get("receptor_cleaning")
            or (
                summary_mapping.get("receptor_cleaning")
                if summary_mapping is not None
                else None
            )
            or "strict"
        ),
        "flex_residues": flex_residues_payload,
        **(
            {"flex_sidechains": dict(flex_sidechains_payload)}
            if isinstance(flex_sidechains_payload, Mapping)
            else {}
        ),
        **(
            {"flex_refinement": dict(flex_refinement_payload)}
            if isinstance(flex_refinement_payload, Mapping)
            else {}
        ),
        **(
            {"geometry_validation": dict(geometry_validation_payload)}
            if isinstance(geometry_validation_payload, Mapping)
            else {}
        ),
        **(
            {"chi_angles": list(chi_angles_payload)}
            if isinstance(chi_angles_payload, (list, tuple))
            else {}
        ),
        **(
            {"binding_waters": list(binding_waters_payload)}
            if isinstance(binding_waters_payload, (list, tuple))
            else {}
        ),
        **(
            {"metal_ions": list(metal_ions_payload)}
            if isinstance(metal_ions_payload, (list, tuple))
            else {}
        ),
        "enumerate_stereoisomers": bool(
            options.get("enumerate_stereoisomers", False)
        ),
        "max_stereoisomers": int(
            options.get("max_stereoisomers", DEFAULT_MAX_STEREOISOMERS)
        ),
        "stereoisomer_count": stereoisomer_count,
        "stereoisomers": stereoisomers_info,
        "release_label": RELEASE_LABEL,
        "product_status": PRODUCT_STATUS,
        "claim_safe": CLAIM_SAFE,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
        "engine_profile": FLAGSHIP_PROFILE_ID if is_flagship else LEGACY_PROFILE_ID,
        "scorer_version": options.get("scorer_version", "v2" if is_flagship else "v1"),
        "search_engine": options.get("search_engine", "ils" if is_flagship else "halton"),
        "rescorer": options.get("rescorer", "r35" if is_flagship else "off"),
        **(
            {
                "rescorer_model": resolved_rescorer_model,
                **(
                    {"rescorer_r4": dict(r4_summary_payload)}
                    if isinstance(r4_summary_payload, Mapping)
                    else {}
                ),
                **r4_pose_fields,
            }
            if resolved_rescorer_model == "r4"
            else {}
        ),
        "batch_id": request.get("batch_id"),
        "ligand_filename": request.get("ligand_filename"),
        "summary": summary,
        "hbond_summary": _hbond_summary_for_job(job_id, summary),
        "preparation": preparation_payload,
        "artifacts": _artifact_names(job_dir),
    }


def _list_job_ids(store: SQLiteJobStore, limit: int = 100) -> list[str]:
    with sqlite3.connect(store.path) as conn:
        rows = conn.execute(
            "SELECT job_id FROM simulation_jobs ORDER BY created_at_utc DESC, job_id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [str(row[0]) for row in rows]


def _finite_vector(value: Any, label: str) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise HTTPException(status_code=400, detail=f"pocket {label} must be [x, y, z]")
    vector: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise HTTPException(status_code=400, detail=f"pocket {label} must be numeric")
        number = float(item)
        if not math.isfinite(number):
            raise HTTPException(status_code=400, detail=f"pocket {label} must be finite")
        vector.append(number)
    return vector


def _parse_pocket(payload: Any) -> dict[str, Any] | None:
    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="pocket must be an object")
    center = _finite_vector(payload.get("center"), "center")
    size = _finite_vector(payload.get("size"), "size")
    if any(component <= 0 for component in size):
        raise HTTPException(status_code=400, detail="pocket size must be positive")
    return {"center": center, "size": size}


def _validated_upload_name(name: str, *, label: str, allowed: frozenset[str]) -> tuple[str, str]:
    original = Path(str(name or "")).name
    suffix = Path(original).suffix.lower()
    if not original or suffix not in allowed:
        allowed_text = ", ".join(sorted(allowed))
        raise HTTPException(
            status_code=400,
            detail=f"{label} file extension must be one of: {allowed_text}",
        )
    return original, suffix


def _encode_upload(content: str, *, label: str) -> bytes:
    data = str(content or "").encode("utf-8")
    if not data:
        raise HTTPException(status_code=400, detail=f"{label} is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"{label} exceeds {MAX_UPLOAD_BYTES} bytes")
    return data


def _sanitize_error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:1000]


def _submission_options(payload: Any) -> dict[str, Any]:
    options = {
        "top_k": int(payload.top_k),
        "refine": bool(payload.refine),
        "max_conformers": int(payload.max_conformers),
        "guided_seeds": bool(payload.guided_seeds),
        "post_relax": bool(payload.post_relax),
        "hip_batch": bool(payload.hip_batch),
        "prepare_ph": float(payload.prepare_ph),
        "protonation_policy": str(payload.protonation_policy),
    }
    if bool(payload.enumerate_stereoisomers) or int(payload.max_stereoisomers) != DEFAULT_MAX_STEREOISOMERS:
        options["enumerate_stereoisomers"] = bool(payload.enumerate_stereoisomers)
        options["max_stereoisomers"] = int(payload.max_stereoisomers)
    explicit_fields = set(getattr(payload, "model_fields_set", ()) or ())
    grid_precision = str(
        getattr(payload, "grid_precision", DEFAULT_GRID_PRECISION)
    )
    if (
        grid_precision != DEFAULT_GRID_PRECISION
        or "grid_precision" in explicit_fields
    ):
        options["grid_precision"] = grid_precision
    for name in ("metal_coordination", "keep_binding_waters"):
        value = bool(getattr(payload, name, False))
        if value or name in explicit_fields:
            options[name] = value
    search_backend = str(
        getattr(payload, "search_backend", DEFAULT_SEARCH_BACKEND)
    )
    if (
        search_backend != DEFAULT_SEARCH_BACKEND
        or "search_backend" in explicit_fields
    ):
        options["search_backend"] = search_backend
    clean_rcsb = bool(getattr(payload, "clean_rcsb_receptor", False))
    receptor_cleaning = getattr(payload, "receptor_cleaning", None)
    if receptor_cleaning == "rcsb_opt_in":
        clean_rcsb = True
    if (
        clean_rcsb
        or "clean_rcsb_receptor" in explicit_fields
        or "receptor_cleaning" in explicit_fields
    ):
        options["clean_rcsb_receptor"] = clean_rcsb
        options["receptor_cleaning"] = (
            "rcsb_opt_in" if clean_rcsb else "strict"
        )
    flex_residues = getattr(payload, "flex_residues", None)
    if flex_residues is not None:
        options["flex_residues"] = list(flex_residues)
    rescorer_model = getattr(payload, "rescorer_model", "r35")
    if rescorer_model == "r4" or "rescorer_model" in explicit_fields:
        options["rescorer_model"] = str(rescorer_model)
    for name in ("engine_profile", "scorer_version", "search_engine", "rescorer"):
        value = getattr(payload, name)
        if value is not None:
            options[name] = value
    if options.get("rescorer_model") == "r4":
        options["rescorer"] = "r4"
    streaming_explicit = any(
        name in explicit_fields
        for name in (
            "vs_streaming",
            "top_percent",
            "vs_batch_size",
            "vs_resume",
            "vs_checkpoint_key",
            "store_top_pose_coords",
        )
    )
    vs_streaming = bool(getattr(payload, "vs_streaming", False))
    if (
        not vs_streaming
        and "vs_streaming" not in explicit_fields
        and streaming_explicit
    ):
        vs_streaming = True
    if vs_streaming or streaming_explicit:
        if vs_streaming or "vs_streaming" in explicit_fields:
            options["vs_streaming"] = bool(vs_streaming)
        if vs_streaming or "top_percent" in explicit_fields:
            options["top_percent"] = float(payload.top_percent)
        if vs_streaming or "vs_batch_size" in explicit_fields:
            options["vs_batch_size"] = int(payload.vs_batch_size)
        if vs_streaming or "vs_resume" in explicit_fields:
            options["vs_resume"] = bool(payload.vs_resume)
        checkpoint_key = getattr(payload, "vs_checkpoint_key", None)
        if checkpoint_key is not None:
            options["vs_checkpoint_key"] = str(checkpoint_key)
        if (
            bool(getattr(payload, "store_top_pose_coords", False))
            or "store_top_pose_coords" in explicit_fields
        ):
            options["store_top_pose_coords"] = bool(
                getattr(payload, "store_top_pose_coords", False)
            )
    return options


def _create_job_record(
    runtime: _Runtime,
    *,
    receptor_name: str,
    receptor_suffix: str,
    receptor_bytes: bytes,
    ligand_name: str,
    ligand_suffix: str,
    ligand_bytes: bytes,
    parsed_pocket: dict[str, Any] | None,
    options: dict[str, Any],
    batch_id: str | None = None,
    preparation: dict[str, Any] | None = None,
    isomer_entries: list[dict[str, Any]] | None = None,
    initial_status: str = "submitted",
) -> tuple[str, Path]:
    job_id = uuid.uuid4().hex
    job_dir = _job_dir(runtime, job_id)
    inputs_dir = job_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=False)
    receptor_path = inputs_dir / f"receptor{receptor_suffix}"
    ligand_path = inputs_dir / f"ligand{ligand_suffix}"
    request_metadata: dict[str, Any] = {
        "receptor_filename": receptor_name,
        "ligand_filename": ligand_name,
        "pocket": parsed_pocket,
        "options": options,
        "ligand_source": "smiles" if preparation is not None else "upload",
    }
    if batch_id is not None:
        request_metadata["batch_id"] = batch_id
    if preparation is not None:
        request_metadata["preparation"] = dict(preparation)
    if isomer_entries:
        request_metadata["stereoisomer_count"] = len(isomer_entries)
        request_metadata["isomer_smiles"] = [
            str(entry.get("isomer_smiles") or "") for entry in isomer_entries
        ]
    try:
        receptor_path.write_bytes(receptor_bytes)
        ligand_path.write_bytes(ligand_bytes)
        if isomer_entries:
            manifest_rows: list[dict[str, Any]] = []
            for fallback_idx, entry in enumerate(isomer_entries):
                iso_idx = int(entry.get("isomer_index", fallback_idx))
                sdf_filename = f"isomer_{iso_idx:03d}.sdf"
                (inputs_dir / sdf_filename).write_bytes(bytes(entry["sdf_bytes"]))
                manifest_rows.append(
                    {
                        "isomer_index": iso_idx,
                        "isomer_smiles": str(entry.get("isomer_smiles") or ""),
                        "sdf_filename": sdf_filename,
                        "formal_charge": entry.get("formal_charge"),
                        "fingerprint_sha256": entry.get("fingerprint_sha256"),
                    }
                )
            (inputs_dir / ISOMERS_MANIFEST_FILENAME).write_text(
                json.dumps(
                    manifest_rows,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                    allow_nan=False,
                )
                + "\n",
                encoding="utf-8",
            )
        if preparation is not None:
            (job_dir / PREPARATION_JSON_FILENAME).write_text(
                json.dumps(
                    preparation,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                    allow_nan=False,
                )
                + "\n",
                encoding="utf-8",
            )
            (job_dir / PREPARATION_SDF_FILENAME).write_bytes(ligand_bytes)
        runtime.store.create_job(
            job_id,
            request_metadata,
            status=initial_status,
        )
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    return job_id, job_dir


def _job_input_paths(
    job_dir: Path,
    request: Mapping[str, Any],
) -> tuple[Path | None, Path | None]:
    inputs_dir = job_dir / "inputs"

    def _locate(prefix: str, original: Any) -> Path | None:
        candidates: list[Path] = []
        if isinstance(original, str) and original:
            suffix = Path(original).suffix.lower()
            if suffix:
                candidates.append(inputs_dir / f"{prefix}{suffix}")
        if inputs_dir.is_dir():
            try:
                entries = sorted(inputs_dir.iterdir(), key=lambda path: path.name)
            except OSError:
                entries = []
            for entry in entries:
                if (
                    entry.name.startswith(prefix)
                    and not entry.is_symlink()
                    and entry.is_file()
                ):
                    candidates.append(entry)
        seen: set[Path] = set()
        for candidate in candidates:
            if candidate in seen:
                continue
            seen.add(candidate)
            if not candidate.is_symlink() and candidate.is_file():
                return candidate
        return None

    return (
        _locate("receptor", request.get("receptor_filename")),
        _locate("ligand", request.get("ligand_filename")),
    )


def _job_pocket(request: Mapping[str, Any]) -> dict[str, Any] | None:
    pocket = request.get("pocket")
    if pocket is None:
        return None
    try:
        return _parse_pocket(pocket)
    except HTTPException:
        return None


def _heartbeat_loop(
    runtime: _Runtime,
    job_id: str,
    worker_id: str,
    attempt_token: str,
    stop_heartbeat: threading.Event,
) -> None:
    while not stop_heartbeat.is_set():
        try:
            updated = runtime.store.heartbeat_job(
                job_id,
                worker_id,
                attempt_token=attempt_token,
                lease_seconds=runtime.lease_seconds,
            )
        except Exception:
            break
        if updated is None:
            break
        if stop_heartbeat.wait(runtime.heartbeat_interval_seconds):
            break


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(
                dict(payload),
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                allow_nan=False,
                default=str,
            )
            + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass


def _vs_checkpoint_exception_code(exc: BaseException) -> str | None:
    from betelgeuze_app import docking_pipeline as pipeline_module

    return pipeline_module.vs_checkpoint_error_code(exc)


def _vs_cpu_checkpoint_expected_header(
    job_specs: Sequence[Mapping[str, Any]],
    options: Mapping[str, Any],
    parsed_pocket: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    from betelgeuze_app import docking_pipeline as pipeline_module

    if not job_specs:
        raise ValueError("CPU streaming checkpoint requires job specs")
    receptor_path = Path(str(job_specs[0]["receptor_path"]))
    if not receptor_path.is_file():
        raise ValueError("CPU streaming receptor input missing")
    ligand_pairs: list[tuple[str, str]] = []
    for spec in job_specs:
        job_id = str(spec["job_id"])
        ligand_path = Path(str(spec["ligand_path"]))
        if not ligand_path.is_file():
            raise ValueError(
                f"CPU streaming ligand input missing for {job_id}"
            )
        ligand_pairs.append(
            (job_id, pipeline_module.vs_sha256_file(ligand_path))
        )
    rescorer_model = (
        "r4"
        if (
            options.get("rescorer") == "r4"
            or options.get("rescorer_model") == "r4"
        )
        else None
    )
    (
        rescorer_weights_sha256,
        feature_schema_version,
        _weights_path,
    ) = pipeline_module.vs_rescorer_checkpoint_identity(rescorer_model)
    settings = {
        "cpu_chunked": True,
        "vs_batch_size": int(options.get("vs_batch_size", 64)),
        "top_percent": float(options.get("top_percent", 10.0)),
        "top_k": int(options.get("top_k", 5)),
        "refine": bool(options.get("refine", True)),
        "max_conformers": int(options.get("max_conformers", 8)),
        "rescorer": str(options.get("rescorer") or "r35"),
        "rescorer_model": str(options.get("rescorer_model") or "r35"),
        "scorer_version": str(options.get("scorer_version") or "v2"),
        "search_engine": str(options.get("search_engine") or "ils"),
        "grid_precision": str(options.get("grid_precision") or "f64"),
        "prepare_ph": float(options.get("prepare_ph", 7.4)),
        "protonation_policy": str(
            options.get("protonation_policy", "off")
        ),
        "enumerate_stereoisomers": bool(
            options.get("enumerate_stereoisomers", False)
        ),
        "max_stereoisomers": int(options.get("max_stereoisomers", 8)),
        "clean_rcsb_receptor": bool(
            options.get("clean_rcsb_receptor", False)
        ),
        "receptor_cleaning": str(
            options.get("receptor_cleaning") or "strict"
        ),
        "store_top_pose_coords": bool(
            options.get("store_top_pose_coords", False)
        ),
    }
    pocket_payload = (
        dict(parsed_pocket)
        if isinstance(parsed_pocket, Mapping)
        else {}
    )
    return pipeline_module.vs_build_checkpoint_header(
        case_ids=[str(spec["job_id"]) for spec in job_specs],
        settings=settings,
        receptor_sha256=pipeline_module.vs_sha256_file(receptor_path),
        ligand_manifest_sha256=pipeline_module.vs_ligand_manifest_sha256(
            ligand_pairs
        ),
        pocket_sha256=pipeline_module.vs_canonical_pocket_sha256(
            pocket_payload
        ),
        engine_build_sha256=pipeline_module.vs_compute_engine_build_sha256(),
        rescorer_weights_sha256=rescorer_weights_sha256,
        feature_schema_version=feature_schema_version,
        store_top_pose_coords=bool(
            options.get("store_top_pose_coords", False)
        ),
    )


def _preflight_vs_streaming_checkpoint(
    runtime: "_Runtime",
    batch_id: str,
    options: Mapping[str, Any],
) -> None:
    checkpoint_path = _vs_stream_checkpoint_path(runtime, batch_id, options)
    if not checkpoint_path.is_file():
        return
    from betelgeuze_app import docking_pipeline as pipeline_module
    from betelgeuze_app.docking_pipeline import VsCheckpointContractError

    pipeline_module.vs_load_checkpoint_v2(checkpoint_path)
    raise VsCheckpointContractError(
        "checkpoint_signature_mismatch",
        "checkpoint path already exists for a new batch submission; "
        "refusing duplicate/re-submitted UUID/key checkpoint collision",
    )


def _append_vs_cpu_checkpoint_line(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                dict(payload),
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            )
            + "\n"
        )
        handle.flush()
        os.fsync(handle.fileno())


def _write_vs_compact_job_summary(
    job_dir: Path,
    job_id: str,
    compact: Mapping[str, Any],
    *,
    options: Mapping[str, Any],
) -> None:
    summary_path = job_dir / "summary.json"
    if summary_path.is_file():
        return
    ranking = []
    for index, pose in enumerate(compact.get("top_k", []) or [], start=1):
        if not isinstance(pose, Mapping):
            continue
        ranking.append(
            {
                "rank": index,
                "candidate_id": f"stream_{index:03d}",
                "score": float(pose.get("total_score", 0.0)),
                "score_terms": dict(pose.get("score_terms", {}) or {}),
                "refined": bool(options.get("refine", True)),
                "validity": {
                    "valid": None,
                    "streaming_compact_only": True,
                },
                "streaming_compact_only": True,
                "geometry_available": False,
            }
        )
    summary = {
        "run_id": f"stream-{job_id[:12]}",
        "status": str(compact.get("status") or "ok"),
        "claim_safe": False,
        "claim_safe_reason": (
            "uncalibrated pose-ordering/VS screening; claim_safe=False; "
            "not calibrated or scientifically validated"
        ),
        "streaming_compact_only": True,
        "geometry_available": False,
        "ranking": ranking,
        "counts": {"ranked_candidates": len(ranking)},
        "outputs": {"summary": "summary.json"},
    }
    _write_json_atomic(summary_path, summary)
    receipt_path = job_dir / "receipt.json"
    if not receipt_path.is_file():
        _write_json_atomic(
            receipt_path,
            {
                "run_id": summary["run_id"],
                "status": summary["status"],
                "inputs_sha256": {},
                "outputs": {"summary": "summary.json"},
                "elapsed_sec": 0.0,
                "error": None,
                "streaming_compact_only": True,
                "geometry_available": False,
            },
        )


def _run_vs_streaming_cpu_batch_task(
    runtime: _Runtime,
    batch_id: str,
    metadata: Mapping[str, Any],
    job_specs: list[dict[str, Any]],
    options: Mapping[str, Any],
    parsed_pocket: Mapping[str, Any] | None,
) -> None:
    """Chunked CPU batch execution with durable JSONL checkpoint/resume."""

    try:
        from betelgeuze_app import docking_pipeline as pipeline_module

        top_percent = float(options.get("top_percent", 10.0))
        if not math.isfinite(top_percent) or not (0.0 < top_percent <= 100.0):
            raise ValueError("top_percent must be a finite number in (0, 100]")
        batch_size = int(options.get("vs_batch_size", 64))
        if not (1 <= batch_size <= 256):
            raise ValueError("vs_batch_size must be in [1, 256]")
        resume = bool(options.get("vs_resume", True))
        store_top_pose_coords = bool(
            options.get("store_top_pose_coords", False)
        )
        checkpoint_path = _vs_stream_checkpoint_path(
            runtime, batch_id, options
        )
        artifact_dir = _batch_artifact_dir(runtime, batch_id)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        expected_header = _vs_cpu_checkpoint_expected_header(
            job_specs, options, parsed_pocket
        )
        signature_sha = expected_header["signature_sha256"]
        completed_batches: dict[int, dict[str, Any]] = {}
        trailing_incomplete = False
        if checkpoint_path.is_file():
            if not resume:
                checkpoint_path.unlink()
            else:
                loaded = pipeline_module.vs_load_checkpoint_v2(
                    checkpoint_path,
                    expected_header=expected_header,
                )
                completed_batches = loaded["batches"]
                trailing_incomplete = bool(
                    loaded.get("trailing_incomplete")
                )
        if not checkpoint_path.is_file():
            pipeline_module.vs_rewrite_checkpoint_v2(
                checkpoint_path, expected_header, {}
            )
        chunks = [
            job_specs[start : start + batch_size]
            for start in range(0, len(job_specs), batch_size)
        ]
        batches_executed = 0
        batches_resumed = 0
        compact_by_job: dict[str, dict[str, Any]] = {}
        pending_updates: list[tuple[str, str, str, str]] = []
        for batch_index, chunk in enumerate(chunks):
            chunk_ids = [str(spec["job_id"]) for spec in chunk]
            if batch_index in completed_batches:
                entry = completed_batches[batch_index]
                if entry.get("job_ids") != chunk_ids:
                    raise ValueError(
                        f"checkpoint batch {batch_index} job_ids mismatch"
                    )
                results = entry.get("results", []) or []
                for spec, compact in zip(chunk, results):
                    if isinstance(compact, Mapping):
                        compact_by_job[str(spec["job_id"])] = dict(compact)
                        job_dir = Path(str(spec["out_dir"]))
                        _write_vs_compact_job_summary(
                            job_dir,
                            str(spec["job_id"]),
                            compact,
                            options=options,
                        )
                        record = runtime.store.get_job(
                            str(spec["job_id"])
                        ) or {}
                        if (
                            str(record.get("status")) not in STORE_TERMINAL_STATUSES
                            and str(compact.get("status")) != "cancelled"
                        ):
                            pending_updates.append(
                                (
                                    str(spec["job_id"]),
                                    (
                                        "completed"
                                        if str(compact.get("status")) == "ok"
                                        else "failed"
                                    ),
                                    (
                                        ""
                                        if str(compact.get("status")) == "ok"
                                        else "streaming checkpoint recorded failure"
                                    ),
                                    "summary.json",
                                )
                            )
                batches_resumed += 1
                continue
            chunk_results: list[dict[str, Any]] = []
            for spec in chunk:
                if runtime.stop_event.is_set():
                    raise RuntimeError("server shutting down during VS streaming")
                job_id = str(spec["job_id"])
                job_dir = Path(spec["out_dir"])
                handle = _handle_for(runtime, job_id)
                record = runtime.store.get_job(job_id) or {}
                if (
                    handle.cancel_event.is_set()
                    or str(record.get("status") or "") in STORE_TERMINAL_STATUSES
                ):
                    cancelled_compact = {
                        "case_id": job_id,
                        "status": "cancelled",
                        "n_poses": 0,
                        "top_k": [],
                        "summary": {
                            "total_mc_evals": 0,
                            "total_workgroups": 0,
                            "pack_factor": 1,
                        },
                    }
                    chunk_results.append(cancelled_compact)
                    compact_by_job[job_id] = cancelled_compact
                    _record_batch_job_terminal(runtime, batch_id, job_id)
                    continue
                request = (
                    record.get("request")
                    if isinstance(record, Mapping)
                    else {}
                )
                if not isinstance(request, Mapping):
                    request = {}
                receptor_path = Path(str(spec["receptor_path"]))
                ligand_path = Path(str(spec["ligand_path"]))
                pocket = _job_pocket(request)
                if pocket is None and isinstance(parsed_pocket, Mapping):
                    pocket = dict(parsed_pocket)
                job_options = _job_options(record)
                prepared_isomers: list[dict[str, Any]] | None = None
                if job_options.get("enumerate_stereoisomers") is True:
                    manifest_path = (
                        job_dir / "inputs" / ISOMERS_MANIFEST_FILENAME
                    )
                    if manifest_path.is_file():
                        try:
                            raw_manifest = json.loads(
                                manifest_path.read_text(encoding="utf-8")
                            )
                        except (OSError, json.JSONDecodeError):
                            raw_manifest = []
                        if isinstance(raw_manifest, list) and raw_manifest:
                            prepared_isomers = [
                                {
                                    "isomer_index": int(
                                        item.get("isomer_index", idx)
                                    ),
                                    "isomer_smiles": str(
                                        item.get("isomer_smiles") or ""
                                    ),
                                    "sdf_path": str(
                                        job_dir
                                        / "inputs"
                                        / str(item["sdf_filename"])
                                    ),
                                    "formal_charge": item.get(
                                        "formal_charge"
                                    ),
                                }
                                for idx, item in enumerate(raw_manifest)
                                if isinstance(item, Mapping)
                                and isinstance(
                                    item.get("sdf_filename"), str
                                )
                            ]
                started = time.perf_counter()
                failure: str | None = None
                try:
                    result = _invoke_executor(
                        runtime.executor,
                        receptor_path,
                        ligand_path,
                        job_dir,
                        pocket,
                        job_options,
                        prepared_isomers=prepared_isomers,
                    )
                except Exception as exc:  # noqa: BLE001 - fail closed job
                    if runtime.stop_event.is_set():
                        raise RuntimeError(
                            "server shutting down during VS streaming"
                        ) from exc
                    failure = _sanitize_error(exc)
                    result = {
                        "status": "failed",
                        "claim_safe": False,
                        "error": failure,
                        "error_code": getattr(exc, "error_code", None),
                        "ranking": [],
                    }
                if runtime.stop_event.is_set():
                    raise RuntimeError(
                        "server shutting down during VS streaming"
                    )
                summary_path = job_dir / "summary.json"
                if not summary_path.is_file():
                    try:
                        _write_json_atomic(
                            summary_path,
                            result
                            if isinstance(result, Mapping)
                            else {
                                "status": "failed",
                                "claim_safe": False,
                                "error": "executor returned non-mapping",
                                "ranking": [],
                            },
                        )
                    except Exception as exc:  # noqa: BLE001
                        failure = failure or _sanitize_error(exc)
                summary = (
                    result
                    if isinstance(result, Mapping)
                    else {
                        "status": "failed",
                        "claim_safe": False,
                        "error": failure or "executor returned non-mapping",
                        "ranking": [],
                    }
                )
                if failure is None and str(summary.get("status", "")).lower() == "failed":
                    failure = str(
                        summary.get("error") or "docking pipeline reported failure"
                    )[:1000]
                if failure is not None:
                    pending_updates.append(
                        (
                            job_id,
                            "failed",
                            failure[:1000],
                            (
                                "summary.json"
                                if summary_path.is_file()
                                else ""
                            ),
                        )
                    )
                else:
                    pending_updates.append(
                        (
                            job_id,
                            "completed",
                            "",
                            "summary.json",
                        )
                    )
                compact = _compact_record_from_summary(
                    job_id,
                    summary,
                    store_top_pose_coords=store_top_pose_coords,
                )
                if failure is not None:
                    compact["status"] = "failed"
                    compact["error"] = failure[:1000]
                compact["elapsed_ms"] = float(
                    (time.perf_counter() - started) * 1000.0
                )
                chunk_results.append(compact)
                compact_by_job[job_id] = compact
            if store_top_pose_coords:
                pipeline_module._vs_validate_checkpoint_top_pose_coords(
                    chunk_results
                )
            entry = {
                "type": "batch",
                "batch_index": batch_index,
                "job_ids": chunk_ids,
                "case_ids": chunk_ids,
                "results": chunk_results,
                "result_sha256": pipeline_module.vs_sha256_text(
                    pipeline_module.vs_canonical_json_text(
                        chunk_results
                    )
                ),
                "claim_safe": False,
            }
            _append_vs_cpu_checkpoint_line(checkpoint_path, entry)
            batches_executed += 1
        ordered_records = [
            compact_by_job[str(spec["job_id"])]
            for spec in job_specs
            if str(spec["job_id"]) in compact_by_job
        ]
        checkpoint_sha256 = (
            hashlib.sha256(checkpoint_path.read_bytes()).hexdigest()
            if checkpoint_path.is_file()
            else None
        )
        results_sha256 = hashlib.sha256(
            json.dumps(
                ordered_records,
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            ).encode("utf-8")
        ).hexdigest()
        n_completed = sum(
            1
            for record in ordered_records
            if str(record.get("status")) == "ok"
        )
        completed = bool(
            len(ordered_records) == len(job_specs)
            and n_completed == len(job_specs)
        )
        vs_meta = _write_batch_vs_artifacts(
            runtime,
            batch_id,
            job_specs,
            ordered_records,
            top_percent=top_percent,
            checkpoint_path=checkpoint_path,
            checkpoint_sha256=checkpoint_sha256,
            batches_total=len(chunks),
            batches_executed=batches_executed,
            batches_resumed=batches_resumed,
            n_cases=len(job_specs),
            n_completed=n_completed,
            completed=completed,
            results_sha256=results_sha256,
            extra_metadata={
                "signature_sha256": signature_sha,
                "checkpoint_schema_id": expected_header["schema_id"],
                "checkpoint_format_version": expected_header[
                    "checkpoint_format_version"
                ],
                "receptor_sha256": expected_header["receptor_sha256"],
                "ligand_manifest_sha256": expected_header[
                    "ligand_manifest_sha256"
                ],
                "pocket_sha256": expected_header["pocket_sha256"],
                "engine_build_sha256": expected_header[
                    "engine_build_sha256"
                ],
                "rescorer_weights_sha256": expected_header[
                    "rescorer_weights_sha256"
                ],
                "feature_schema_version": expected_header[
                    "feature_schema_version"
                ],
                "store_top_pose_coords": store_top_pose_coords,
                "cpu_chunked": True,
                "trailing_incomplete_lines_rewritten": 1
                if trailing_incomplete
                else 0,
            },
        )
        updated_metadata = dict(metadata)
        updated_metadata["vs_streaming"] = dict(vs_meta)
        updated_metadata["vs_checkpoint_path"] = str(checkpoint_path)
        updated_metadata["vs_artifact_dir"] = str(artifact_dir)
        _write_batch_metadata(runtime, updated_metadata)
        _checkpoint_job_store_wal(runtime.store)
        for job_id, status_value, error_text, result_file in pending_updates:
            handle = _handle_for(runtime, job_id)
            published = False
            with handle.lock:
                current = runtime.store.get_job(job_id) or {}
                current_status = str(current.get("status") or "")
                if (
                    handle.cancel_event.is_set()
                    or current_status in STORE_TERMINAL_STATUSES
                ):
                    published = False
                else:
                    runtime.store.update_job(
                        job_id,
                        status=status_value,
                        error=error_text,
                        result_file=result_file,
                    )
                    published = True
            if published:
                _record_docking_job(
                    "succeeded" if status_value == "completed" else "failed"
                )
            _record_batch_job_terminal(runtime, batch_id, job_id)
        _checkpoint_job_store_wal(runtime.store)
    except Exception as exc:  # noqa: BLE001 - fail closed streaming batch
        if runtime.stop_event.is_set():
            _checkpoint_job_store_wal(runtime.store)
            return
        error_message = _sanitize_error(exc)
        checkpoint_code = _vs_checkpoint_exception_code(exc)
        error_code = checkpoint_code or getattr(
            exc, "error_code", None
        ) or (
            "vs_streaming_checkpoint_mismatch"
            if "signature mismatch" in error_message.lower()
            else "vs_streaming_failed"
        )
        for spec in job_specs:
            job_id = str(spec["job_id"])
            job_dir = Path(str(spec["out_dir"]))
            try:
                current = runtime.store.get_job(job_id) or {}
                if str(current.get("status")) in STORE_TERMINAL_STATUSES:
                    continue
                _write_direct_batch_failure_summary(
                    job_dir, job_id, error_message, error_code
                )
                runtime.store.update_job(
                    job_id,
                    status="failed",
                    error=error_message[:1000],
                    result_file="summary.json",
                )
                _record_docking_job("failed")
            except Exception:
                pass
            _record_batch_job_terminal(runtime, batch_id, job_id)
        try:
            updated_metadata = dict(metadata)
            updated_metadata["vs_streaming"] = {
                "enabled": True,
                "status": "failed",
                "error": error_message[:1000],
                "error_code": error_code,
                "claim_safe": False,
                "calibrated": False,
                "scientifically_validated": False,
            }
            _write_batch_metadata(runtime, updated_metadata)
        except Exception:
            pass
        _checkpoint_job_store_wal(runtime.store)


def _execute_claimed_job(
    runtime: _Runtime,
    record: Mapping[str, Any],
    handle: _JobHandle,
    worker_id: str,
    attempt_token: str,
) -> None:
    job_id = str(record.get("job_id") or "")
    job_dir = handle.job_dir
    request = record.get("request")
    if not isinstance(request, Mapping):
        request = {}
    receptor_path, ligand_path = _job_input_paths(job_dir, request)
    pocket = _job_pocket(request)
    options = _job_options(record)
    batch_id = str(request.get("batch_id") or "")
    batch_state = _batch_state_for(runtime, batch_id)
    shared_grid_cache_registry = (
        batch_state.grid_cache_registry if batch_state is not None else None
    )
    failure_error: str | None = None
    result: Any = None
    try:
        if receptor_path is None or ligand_path is None:
            raise RuntimeError("job input files are missing")
        prepared_isomers: list[dict[str, Any]] | None = None
        if options.get("enumerate_stereoisomers") is True:
            manifest_path = job_dir / "inputs" / ISOMERS_MANIFEST_FILENAME
            if manifest_path.is_file():
                raw_manifest = json.loads(
                    manifest_path.read_text(encoding="utf-8")
                )
                if isinstance(raw_manifest, list) and raw_manifest:
                    prepared_isomers = [
                        {
                            "isomer_index": int(item.get("isomer_index", idx)),
                            "isomer_smiles": str(item.get("isomer_smiles") or ""),
                            "sdf_path": str(
                                job_dir / "inputs" / str(item["sdf_filename"])
                            ),
                            "formal_charge": item.get("formal_charge"),
                        }
                        for idx, item in enumerate(raw_manifest)
                        if isinstance(item, Mapping)
                        and isinstance(item.get("sdf_filename"), str)
                    ]
        result = _invoke_executor(
            runtime.executor,
            receptor_path,
            ligand_path,
            job_dir,
            pocket,
            options,
            prepared_isomers=prepared_isomers,
            receptor_grid_cache=shared_grid_cache_registry,
        )
    except Exception as exc:  # noqa: BLE001 - surface executor failures as retries
        failure_error = _sanitize_error(exc)

    if runtime.stop_event.is_set() or handle.cancel_event.is_set():
        return

    summary_path = job_dir / "summary.json"
    summary = result if isinstance(result, dict) else {}
    if failure_error is None and not summary_path.exists():
        try:
            summary_path.write_text(
                json.dumps(
                    summary,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                    allow_nan=False,
                )
                + "\n",
                encoding="utf-8",
            )
        except (OSError, TypeError, ValueError) as exc:
            failure_error = _sanitize_error(exc)

    if failure_error is None:
        pipeline_failed = str(summary.get("status", "")).lower() == "failed"
        if pipeline_failed:
            failure_error = (
                str(summary.get("error") or "docking pipeline reported failure")[:1000]
            )
            if not failure_error:
                failure_error = "docking pipeline reported failure"

    if runtime.stop_event.is_set() or handle.cancel_event.is_set():
        return

    if failure_error is not None:
        try:
            released = runtime.store.release_job_for_retry(
                job_id,
                worker_id,
                attempt_token=attempt_token,
                error=failure_error,
            )
        except Exception:
            released = None
        if released is not None and str(released.get("status")) == "failed":
            _record_docking_job("failed")
            _record_batch_job_terminal(runtime, batch_id, job_id)
        return

    try:
        updated = runtime.store.update_job(
            job_id,
            status="completed",
            result_file="summary.json",
            expected_worker_id=worker_id,
            expected_attempt_token=attempt_token,
        )
    except Exception:
        updated = None
    if updated is not None:
        _record_docking_job("succeeded")
        _record_batch_job_terminal(runtime, batch_id, job_id)


def _run_claimed_job(
    runtime: _Runtime,
    acquired: Mapping[str, Any],
    worker_id: str,
    *,
    handle: _JobHandle | None = None,
    claim: dict[str, Any] | None = None,
) -> None:
    job_id = str(acquired.get("job_id") or "")
    attempt_token = str(acquired.get("attempt_token") or "")
    if not job_id or not attempt_token:
        return
    if handle is None:
        handle = _handle_for(runtime, job_id)
    if claim is None:
        heartbeat_stop = threading.Event()
        claim = {
            "worker_id": worker_id,
            "attempt_token": attempt_token,
            "stop_heartbeat": heartbeat_stop,
        }
        with runtime.jobs_lock:
            # Never register a claim after shutdown has begun; release it
            # immediately via the worker acquisition path instead.
            if runtime.stop_event.is_set():
                try:
                    runtime.store.release_job_for_retry(
                        job_id,
                        worker_id,
                        attempt_token=attempt_token,
                        error="server shutting down",
                    )
                except Exception:
                    pass
                return
            runtime.active_claims[job_id] = claim
    heartbeat_stop = claim["stop_heartbeat"]
    heartbeat_thread = threading.Thread(
        target=_heartbeat_loop,
        args=(runtime, job_id, worker_id, attempt_token, heartbeat_stop),
        name=f"commercial-heartbeat-{job_id[:8]}",
        daemon=True,
    )
    try:
        if runtime.stop_event.is_set() or handle.cancel_event.is_set():
            if runtime.stop_event.is_set():
                try:
                    released = runtime.store.release_job_for_retry(
                        job_id,
                        worker_id,
                        attempt_token=attempt_token,
                        error="server shutting down",
                    )
                except Exception:
                    released = None
                if released is not None and str(released.get("status")) == "failed":
                    _record_docking_job("failed")
            return
        heartbeat_thread.start()
        _execute_claimed_job(
            runtime,
            acquired,
            handle,
            worker_id,
            attempt_token,
        )
    finally:
        heartbeat_stop.set()
        if heartbeat_thread.is_alive():
            heartbeat_thread.join(
                timeout=min(1.0, max(0.05, runtime.heartbeat_interval_seconds))
            )
        with runtime.jobs_lock:
            if runtime.active_claims.get(job_id) is claim:
                runtime.active_claims.pop(job_id, None)


def _worker_task(runtime: _Runtime) -> None:
    try:
        while True:
            with runtime.jobs_lock:
                if runtime.stop_event.is_set():
                    break
                worker_id = f"commercial-worker-{uuid.uuid4().hex[:16]}"
                try:
                    acquired = runtime.store.acquire_next_job(
                        worker_id,
                        lease_seconds=runtime.lease_seconds,
                    )
                except Exception:
                    break
                if acquired is None:
                    break
                job_id = str(acquired.get("job_id") or "")
                attempt_token = str(acquired.get("attempt_token") or "")
                if not job_id or not attempt_token:
                    break
                if runtime.stop_event.is_set():
                    try:
                        runtime.store.release_job_for_retry(
                            job_id,
                            worker_id,
                            attempt_token=attempt_token,
                            error="server shutting down",
                        )
                    except Exception:
                        pass
                    break
                handle = runtime.jobs.get(job_id)
                if handle is None:
                    handle = _JobHandle(
                        job_id=job_id,
                        job_dir=_job_dir(runtime, job_id),
                    )
                    runtime.jobs[job_id] = handle
                heartbeat_stop = threading.Event()
                claim = {
                    "worker_id": worker_id,
                    "attempt_token": attempt_token,
                    "stop_heartbeat": heartbeat_stop,
                }
                runtime.active_claims[job_id] = claim
            _run_claimed_job(
                runtime,
                acquired,
                worker_id,
                handle=handle,
                claim=claim,
            )
    finally:
        with runtime.jobs_lock:
            runtime.active_workers = max(0, runtime.active_workers - 1)
        if not runtime.stop_event.is_set():
            _schedule_jobs(runtime)


def _batch_aggregate_status(statuses: list[str]) -> str:
    """Deterministic batch status derived from public child statuses.

    Non-terminal children dominate (running, then queued); homogeneous
    terminal sets keep their status; mixed terminal sets with any failure are
    ``partial_failed``; mixed succeeded/cancelled sets report ``cancelled``.
    """

    if not statuses:
        return "queued"
    unique = set(statuses)
    if "running" in unique:
        return "running"
    if "queued" in unique:
        return "queued"
    if unique == {"succeeded"}:
        return "succeeded"
    if unique == {"failed"}:
        return "failed"
    if unique == {"cancelled"}:
        return "cancelled"
    if "failed" in unique:
        return "partial_failed"
    if "cancelled" in unique:
        return "cancelled"
    return "succeeded"


def _batch_file_path(runtime: _Runtime, batch_id: str) -> Path:
    return runtime.work_dir / BATCH_DIR_NAME / f"{batch_id}.json"


def _batch_artifact_dir(runtime: _Runtime, batch_id: str) -> Path:
    return runtime.work_dir / BATCH_ARTIFACT_DIR_NAME / batch_id


def _vs_stream_checkpoint_path(
    runtime: _Runtime,
    batch_id: str,
    options: Mapping[str, Any],
) -> Path:
    raw_key = options.get("vs_checkpoint_key")
    key = (
        str(raw_key)
        if isinstance(raw_key, str)
        and SAFE_JOB_ID_RE.fullmatch(raw_key)
        else batch_id
    )
    return (
        runtime.work_dir
        / BATCH_CHECKPOINT_DIR_NAME
        / f"{key}.vs_checkpoint.jsonl"
    )


def _compact_record_from_summary(
    job_id: str,
    summary: Mapping[str, Any],
    *,
    store_top_pose_coords: bool = False,
) -> dict[str, Any]:
    ranking = summary.get("ranking")
    top_k: list[dict[str, Any]] = []
    if isinstance(ranking, (list, tuple)):
        for entry in ranking[:20]:
            if not isinstance(entry, Mapping):
                continue
            raw_score = entry.get("score", entry.get("rescore_score"))
            try:
                score_value = (
                    float(raw_score)
                    if isinstance(raw_score, (int, float))
                    and not isinstance(raw_score, bool)
                    and math.isfinite(float(raw_score))
                    else 0.0
                )
            except (TypeError, ValueError):
                score_value = 0.0
            compact: dict[str, Any] = {
                "total_score": score_value,
                "grid_energy": score_value,
                "translation": list(entry.get("position", []) or []),
                "quaternion": list(entry.get("quaternion", []) or []),
                "torsions": [],
                "coordinates_sha256": entry.get("coordinates_sha256"),
                "score_terms": dict(entry.get("score_terms", {}) or {}),
            }
            for r4_name in (
                "pose_score",
                "predicted_pKd",
                "vs_rank_score",
                "confidence_tier",
                "applicability_warning",
            ):
                if r4_name in entry:
                    compact[r4_name] = entry[r4_name]
            if store_top_pose_coords:
                raw_coords = entry.get(
                    "coordinates", entry.get("pose_coordinates")
                )
                if isinstance(raw_coords, (list, tuple)):
                    import numpy as np

                    try:
                        coords = np.asarray(
                            raw_coords, dtype=np.float64
                        )
                        if coords.ndim == 3 and coords.shape[0] == 1:
                            coords = coords[0]
                        if (
                            coords.ndim == 2
                            and coords.shape[1] == 3
                            and coords.shape[0] > 0
                            and bool(np.isfinite(coords).all())
                        ):
                            compact["coordinates"] = np.asarray(
                                np.float32(coords), dtype=np.float64
                            ).tolist()
                    except (TypeError, ValueError):
                        pass
            top_k.append(compact)
    status = str(summary.get("status") or "")
    record = {
        "case_id": str(job_id),
        "status": "ok" if status in {"ok", "succeeded", "completed"} else "failed",
        "n_poses": len(top_k),
        "top_k": top_k,
        "summary": {
            "total_mc_evals": 0,
            "total_workgroups": 0,
            "pack_factor": 1,
        },
    }
    encoded = json.dumps(
        record, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        default=str,
    )
    record["result_sha256"] = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return record


def _write_batch_vs_artifacts(
    runtime: _Runtime,
    batch_id: str,
    job_specs: list[dict[str, Any]],
    compact_records: list[dict[str, Any]],
    *,
    top_percent: float,
    checkpoint_path: Path,
    checkpoint_sha256: str | None,
    batches_total: int | None,
    batches_executed: int | None,
    batches_resumed: int | None,
    n_cases: int,
    n_completed: int,
    completed: bool,
    results_sha256: str | None,
    extra_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    from betelgeuze_app.docking_pipeline import write_vs_streaming_artifacts

    artifact_dir = _batch_artifact_dir(runtime, batch_id)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    csv_path = artifact_dir / VS_HITS_CSV_FILENAME
    json_path = artifact_dir / ENRICHMENT_READY_JSON_FILENAME
    metadata = write_vs_streaming_artifacts(
        compact_records,
        vs_hits_csv_path=csv_path,
        enrichment_ready_path=json_path,
        top_percent=float(top_percent),
        checkpoint_path=checkpoint_path,
        checkpoint_sha256=checkpoint_sha256,
        batches_total=batches_total,
        batches_executed=batches_executed,
        batches_resumed=batches_resumed,
        n_cases=n_cases,
        n_completed=n_completed,
        completed=completed,
        results_sha256=results_sha256,
        extra_metadata=extra_metadata,
    )
    for spec in job_specs:
        job_dir = Path(str(spec.get("out_dir") or ""))
        if not job_dir.is_dir():
            continue
        for source in (csv_path, json_path):
            if source.is_file():
                destination = job_dir / source.name
                try:
                    shutil.copy2(source, destination)
                except OSError:
                    pass
    return metadata


def _write_batch_metadata(
    runtime: _Runtime,
    metadata: Mapping[str, Any],
) -> None:
    batch_id = str(metadata.get("batch_id") or "")
    if not SAFE_BATCH_ID_RE.fullmatch(batch_id):
        raise ValueError("invalid batch id")
    path = _batch_file_path(runtime, batch_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (
        json.dumps(
            dict(metadata),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
        + "\n"
    )
    temp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp_path.write_text(encoded, encoding="utf-8")
        os.replace(temp_path, path)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise


def _batch_response(
    runtime: _Runtime,
    metadata: Mapping[str, Any],
) -> dict[str, Any]:
    job_ids = [
        str(job_id)
        for job_id in metadata.get("job_ids", [])
        if isinstance(job_id, str)
    ]
    jobs: list[dict[str, Any]] = []
    for job_id in job_ids:
        record = runtime.store.get_job(job_id)
        if record is not None:
            jobs.append(_job_response(runtime, record))
    statuses = [str(job.get("status") or "queued") for job in jobs]
    options = metadata.get("options")
    normalized_options = _normalize_options(
        options if isinstance(options, Mapping) else None
    )
    batch_id = str(metadata.get("batch_id") or "")
    raw_options = options if isinstance(options, Mapping) else {}
    grid_cache_hits = sum(
        _coerce_nonnegative_int(job.get("grid_cache_hits"), 0)
        for job in jobs
    )
    grid_cache_misses = sum(
        _coerce_nonnegative_int(job.get("grid_cache_misses"), 0)
        for job in jobs
    )
    total_grid_calls = grid_cache_hits + grid_cache_misses
    grid_cache_hit_rate = (
        float(grid_cache_hits) / float(total_grid_calls)
        if total_grid_calls > 0
        else 0.0
    )
    grid_precision = str(
        raw_options.get("grid_precision")
        or next(
            (
                job.get("grid_precision")
                for job in jobs
                if job.get("grid_precision")
            ),
            DEFAULT_GRID_PRECISION,
        )
        or DEFAULT_GRID_PRECISION
    )
    search_backend = str(
        raw_options.get("search_backend")
        or next(
            (
                job.get("search_backend")
                for job in jobs
                if job.get("search_backend")
            ),
            DEFAULT_SEARCH_BACKEND,
        )
        or DEFAULT_SEARCH_BACKEND
    )
    metal_coordination = bool(
        raw_options.get("metal_coordination", False)
        or any(job.get("metal_coordination") is True for job in jobs)
    )
    keep_binding_waters = bool(
        raw_options.get("keep_binding_waters", False)
        or any(job.get("keep_binding_waters") is True for job in jobs)
    )
    flex_residues_batch: list[str] | None = None
    raw_flex = raw_options.get("flex_residues")
    if isinstance(raw_flex, (list, tuple)):
        flex_residues_batch = [str(item) for item in raw_flex]
    else:
        for job in jobs:
            job_flex = job.get("flex_residues")
            if isinstance(job_flex, (list, tuple)):
                flex_residues_batch = [str(item) for item in job_flex]
                break
    state = _batch_state_for(runtime, batch_id)
    all_terminal = bool(
        jobs and all(status in TERMINAL_STATUSES for status in statuses)
    )
    elapsed_sec: float | None = None
    if state is not None and state.completed_monotonic is not None:
        elapsed_sec = max(0.0, state.completed_monotonic - state.started_monotonic)
    if (elapsed_sec is None or elapsed_sec <= 0.0) and jobs:
        try:
            created_values = [
                datetime.fromisoformat(str(job.get("created_at_utc") or ""))
                for job in jobs
                if job.get("created_at_utc")
            ]
            updated_values = [
                datetime.fromisoformat(str(job.get("updated_at_utc") or ""))
                for job in jobs
                if job.get("updated_at_utc")
            ]
            if created_values and updated_values:
                elapsed_sec = max(
                    0.0,
                    (max(updated_values) - min(created_values)).total_seconds(),
                )
        except ValueError:
            elapsed_sec = None
    if (elapsed_sec is None or elapsed_sec <= 0.0) and jobs:
        summary_elapsed = [
            float(job["summary"].get("elapsed_sec"))
            for job in jobs
            if isinstance(job.get("summary"), Mapping)
            and isinstance(job["summary"].get("elapsed_sec"), (int, float))
            and not isinstance(job["summary"].get("elapsed_sec"), bool)
            and math.isfinite(float(job["summary"]["elapsed_sec"]))
        ]
        if summary_elapsed:
            elapsed_sec = max(summary_elapsed)
    if elapsed_sec is None:
        elapsed_sec = 0.0
    completed_count = sum(
        1 for status in statuses if status in TERMINAL_STATUSES
    )
    if completed_count > 0:
        ligands_per_second = float(completed_count) / max(
            float(elapsed_sec), 1.0e-6
        )
    else:
        ligands_per_second = 0.0
    response = {
        "batch_id": str(metadata.get("batch_id") or ""),
        "status": _batch_aggregate_status(statuses),
        "claim_safe": CLAIM_SAFE,
        "created_at_utc": metadata.get("created_at_utc"),
        "job_ids": job_ids,
        "jobs": jobs,
        "count": len(jobs),
        "options": normalized_options,
        "receptor_filename": metadata.get("receptor_filename"),
        "grid_precision": grid_precision,
        "metal_coordination": metal_coordination,
        "keep_binding_waters": keep_binding_waters,
        "search_backend": search_backend,
        **(
            {"flex_residues": flex_residues_batch}
            if flex_residues_batch is not None
            else {}
        ),
        "grid_cache_hits": int(grid_cache_hits),
        "grid_cache_misses": int(grid_cache_misses),
        "grid_cache_hit_rate": float(grid_cache_hit_rate),
        "ligands_per_second": float(ligands_per_second),
        "elapsed_sec": float(elapsed_sec),
        "hip_ils_provider_batch": metadata.get("hip_ils_provider_batch"),
        "hip_ils_batch_launch_count": metadata.get(
            "hip_ils_batch_launch_count"
        ),
    }
    vs_metadata = metadata.get("vs_streaming")
    if isinstance(vs_metadata, Mapping):
        response["vs_streaming"] = dict(vs_metadata)
        response["vs_streaming_enabled"] = bool(
            vs_metadata.get("enabled", True)
        )
        for key in (
            "checkpoint_path",
            "checkpoint_sha256",
            "batches_total",
            "batches_executed",
            "batches_resumed",
            "counts",
            "hits",
            "hits_count",
            "top_percent",
            "vs_hits_csv",
            "enrichment_ready_json",
            "completed",
            "status",
            "error",
            "error_code",
        ):
            if key in vs_metadata:
                response[key] = vs_metadata[key]
        response["vs_hits_csv"] = vs_metadata.get(
            "vs_hits_csv", VS_HITS_CSV_FILENAME
        )
        response["enrichment_ready_json"] = vs_metadata.get(
            "enrichment_ready_json", ENRICHMENT_READY_JSON_FILENAME
        )
    if all_terminal:
        try:
            updated_metadata = dict(metadata)
            updated_metadata.update(
                {
                    "grid_precision": grid_precision,
                    "metal_coordination": metal_coordination,
                    "keep_binding_waters": keep_binding_waters,
                    "search_backend": search_backend,
                    "grid_cache_hits": int(grid_cache_hits),
                    "grid_cache_misses": int(grid_cache_misses),
                    "grid_cache_hit_rate": float(grid_cache_hit_rate),
                    "ligands_per_second": float(ligands_per_second),
                    "elapsed_sec": float(elapsed_sec),
                }
            )
            if any(
                metadata.get(key) != value
                for key, value in updated_metadata.items()
            ):
                _write_batch_metadata(runtime, updated_metadata)
        except Exception:
            pass
    return response


def _list_batches(runtime: _Runtime) -> list[dict[str, Any]]:
    _validate_vs_streaming_batch_disk_state(runtime)
    batches_dir = runtime.work_dir / BATCH_DIR_NAME
    if not batches_dir.is_dir():
        return []
    metadata_rows: list[dict[str, Any]] = []
    try:
        entries = list(batches_dir.iterdir())
    except OSError:
        return []
    for entry in entries:
        if (
            entry.is_symlink()
            or not entry.is_file()
            or not entry.name.endswith(".json")
        ):
            continue
        batch_id = entry.name[: -len(".json")]
        if not SAFE_BATCH_ID_RE.fullmatch(batch_id):
            continue
        try:
            payload = json.loads(entry.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if (
            isinstance(payload, Mapping)
            and str(payload.get("batch_id") or "") == batch_id
        ):
            metadata_rows.append(dict(payload))
    metadata_rows.sort(
        key=lambda item: (
            str(item.get("created_at_utc") or ""),
            str(item.get("batch_id") or ""),
        ),
        reverse=True,
    )
    return [_batch_response(runtime, metadata) for metadata in metadata_rows]


def _iter_handle(handle: BinaryIO, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    try:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            yield chunk
    finally:
        handle.close()


def create_app(
    *,
    work_dir: str | Path | None = None,
    executor: DockingExecutor | None = None,
) -> FastAPI:
    """Build the slim commercial API app.

    ``executor`` exists so tests can drive the full job lifecycle without the
    heavy docking engine.  Production callers leave it unset and get the lazy
    ``betelgeuze_app.docking_pipeline.run_docking_pipeline`` binding.
    """

    configured_work_dir = (
        Path(work_dir)
        if work_dir is not None
        else Path(os.environ.get("BETELGEUZE_WORK_DIR", DEFAULT_WORK_DIR))
    ).expanduser()
    injected = executor is not None

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> Iterator[None]:
        runtime = _get_runtime(application)
        try:
            yield
        finally:
            _shutdown_runtime(runtime)
            pool = application.state.commercial_config.get("job_pool")
            if pool is not None:
                pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(
        title=f"Betelgeuze {RELEASE_LABEL} Public Beta Docking API (claim_safe={CLAIM_SAFE})",
        description=(
            "Commercial product docking API (public beta; claim_safe=False, "
            "calibrated=False, scientifically_validated=False). SMILES "
            "preparation accepts any finite prepare_ph in [0, 14] (default "
            "7.4); protonation_policy='ph74_heuristic' is a legacy policy id "
            "meaning a deterministic pH-aware approximate-pKa heuristic at the "
            "requested prepare_ph (not fixed pH 7.4), uncalibrated and not "
            "validated. hip_batch selects the ScorerV2 3D affinity-grid batch "
            "provider only (grid-scoring-only scope); it does not "
            "accelerate docking search, ILS search, or conformer generation "
            "and fails closed with no CPU fallback. search_backend='hip_ils' "
            "is an opt-in GPU-resident HIP ILS backend and fails closed with "
            "HTTP 400 hip_ils_unavailable and no CPU fallback when unavailable; "
            "grid_precision='f64'|'f32' selects search-grid precision while "
            "exact final polish remains f64; metal_coordination and "
            "keep_binding_waters are opt-in ScorerV2Config options that fail "
            "closed when unsupported; flex_residues accepts at most 4 "
            "'CHAIN:RESSEQ' entries and fails closed with HTTP 400 "
            "flex_residues_invalid (malformed/duplicate/nonexistent/"
            "unsupported), runs selective sidechain joint refinement on the "
            "flagship v2 ILS path, and hip_ils + flex_residues fails closed "
            "with "
            "hip_ils_unsupported_physics. rescorer_model='r4' selects the "
            "opt-in R4-PoseVS dual-output rescorer (pose_score, predicted_pKd, "
            "vs_rank_score, confidence_tier, applicability_warning) and fails "
            "closed with HTTP 400 rescorer_unavailable and no silent r35 "
            "fallback when the module/weights are unavailable; default "
            "remains rescorer_model='r35'. "
            + _openapi_maturity_description()
        ),
        version=API_VERSION,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    _install_maturity_openapi(app)
    max_workers = _max_concurrent_jobs()
    app.state.commercial_config = {
        "work_dir": configured_work_dir,
        "executor": executor or default_docking_executor,
        "executor_injected": injected,
        "lock": threading.Lock(),
        "max_workers": max_workers,
        "lease_seconds": _env_positive_int(
            "BETELGEUZE_WORKER_LEASE_SECONDS",
            DEFAULT_WORKER_LEASE_SECONDS,
        ),
        "heartbeat_interval_seconds": _env_positive_float(
            "BETELGEUZE_WORKER_HEARTBEAT_INTERVAL_SECONDS",
            DEFAULT_WORKER_HEARTBEAT_INTERVAL_SECONDS,
        ),
        "job_pool": ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="commercial-docking",
        ),
    }
    # Add auth first so the outer security-headers middleware wraps its replies.
    app.add_middleware(
        _ProductAuthMiddleware,
        work_dir=configured_work_dir,
    )
    app.add_middleware(_SecurityHeadersMiddleware)

    @app.exception_handler(RequestValidationError)
    async def _validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        if any(
            any(str(part) == "flex_residues" for part in error.get("loc", ()))
            for error in errors
        ):
            return JSONResponse(
                status_code=400,
                content={
                    "detail": (
                        "flex_residues_invalid: flex_residues must be null or "
                        "a list of 'CHAIN:RESSEQ' strings (max 4); "
                        "fail-closed (no silent ignore)"
                    ),
                    "error_code": "flex_residues_invalid",
                    "errors": jsonable_encoder(errors),
                },
            )
        if any(
            any(
                str(part) in BATCH_OPTION_FIELD_NAMES
                for part in error.get("loc", ())
            )
            for error in errors
        ):
            return JSONResponse(
                status_code=400,
                content={
                    "detail": jsonable_encoder(errors),
                    "error_code": "invalid_option",
                },
            )
        return await request_validation_exception_handler(request, exc)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(VIEWER_DIR / "index.html", media_type="text/html")

    @app.get("/api/v1/health")
    def health(request: Request) -> JSONResponse:
        config = request.app.state.commercial_config
        executor_injected = bool(config["executor_injected"])
        executor_available = executor_injected
        if not executor_available:
            executor_available = importlib.util.find_spec("betelgeuze_app.docking_pipeline") is not None
        native_cap = _native_rust_cpu_capability()
        native_preload_error = native_cap.get("status") == "error"
        if native_preload_error and not executor_injected:
            executor_available = False
        ready = bool(executor_available) and not (
            native_preload_error and not executor_injected
        )
        features = _runtime_feature_capabilities()
        smiles_prep_enabled = _smiles_prep_available()
        payload = {
            "status": "ok" if ready else "degraded",
            "ready": ready,
            "api_version": API_VERSION,
            "version": _package_version(),
            "release_label": RELEASE_LABEL,
            "product_status": PRODUCT_STATUS,
            "claim_safe": CLAIM_SAFE,
            "calibrated": False,
            "scientifically_validated": False,
            "scientific_validity_green": False,
            "product_qualified": False,
            "engine_profile": FLAGSHIP_PROFILE_ID,
            "scorer_version": "v2",
            "search_engine": "ils",
            "rescorer": "r35",
            "engine": os.environ.get("BETELGEUZE_ENGINE", "betelgeuze_engine_v2"),
            "backend": os.environ.get("BETELGEUZE_DOCKING_BACKEND", "engine_v2"),
            "executor": "injected" if executor_injected else "betelgeuze_app.docking_pipeline",
            "executor_available": executor_available,
            "native_rust_cpu": bool(native_cap.get("available")),
            "native_rust_cpu_status": str(native_cap.get("status") or "unavailable"),
            "native_rust_cpu_error": (
                str(native_cap.get("detail") or "")
                if native_preload_error
                else None
            ),
            "rdkit_available": _rdkit_available(),
            "viewer_ready": _viewer_ready(),
            "smiles_prep": smiles_prep_enabled,
            "smiles_prep_policy": _smiles_prep_policy_metadata(
                smiles_prep_enabled
            ),
            "maturity": dict(FEATURE_MATURITY),
            "guided_seeds": _feature_available(features, "guided_seeds"),
            "post_relax": _feature_available(features, "post_relax"),
            "hip_batch": _feature_available(features, "hip_batch"),
            "hip_ils": _feature_available(features, "hip_ils"),
            "features": features,
        }
        return JSONResponse(status_code=200 if ready else 503, content=payload)

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> PlainTextResponse:
        if os.environ.get("PRODUCT_API_METRICS_ENABLED", "1") == "0":
            raise HTTPException(status_code=404, detail="not found")
        return PlainTextResponse(_security_metrics_text())

    @app.post("/api/v1/docking/jobs", status_code=202)
    async def submit_job(payload: DockingJobSubmission, request: Request) -> JSONResponse:
        """Submit one docking job (ligand upload or ligand_smiles).

        SMILES jobs prepare the ligand lazily with prepare_ph in [0, 14] and
        protonation_policy ('ph74_heuristic' is a legacy policy id for the
        deterministic pH-aware approximate-pKa heuristic at the requested
        prepare_ph, not fixed pH 7.4; uncalibrated/not validated). Molecular
        preparation failures return HTTP 400 with error_code and no partial
        jobs. hip_batch is a grid-scoring-only ScorerV2 3D affinity-grid batch
        provider option and does not accelerate docking search/ILS/conformer
        generation; all claim flags remain false.
        """
        receptor_name, receptor_suffix = _validated_upload_name(
            payload.receptor.filename, label="receptor", allowed=RECEPTOR_EXTENSIONS
        )
        upload_spec: tuple[str, str, bytes] | None = None
        ligand_smiles: str | None = None
        if payload.ligand is not None:
            ligand_name, ligand_suffix = _validated_upload_name(
                payload.ligand.filename, label="ligand", allowed=LIGAND_EXTENSIONS
            )
            ligand_bytes = _encode_upload(payload.ligand.content, label="ligand")
            upload_spec = (ligand_name, ligand_suffix, ligand_bytes)
        else:
            ligand_smiles = _normalize_single_smiles(payload.ligand_smiles)
            if ligand_smiles is None:
                raise HTTPException(
                    status_code=422,
                    detail="exactly one of ligand or ligand_smiles is required",
                )
        parsed_pocket = _parse_pocket(payload.pocket)
        receptor_bytes = _encode_upload(payload.receptor.content, label="receptor")
        options = _submission_options(payload)

        runtime = _get_runtime(request.app)
        try:
            _validate_job_feature_options(
                runtime,
                options,
                receptor_bytes=receptor_bytes,
                receptor_suffix=receptor_suffix,
            )
        except _FeatureUnavailableError as exc:
            return JSONResponse(
                status_code=400,
                content={"detail": exc.detail, "error_code": exc.error_code},
            )
        preparation: dict[str, Any] | None = None
        isomer_entries: list[dict[str, Any]] | None = None
        if upload_spec is not None:
            ligand_name, ligand_suffix, ligand_bytes = upload_spec
        else:
            try:
                prepared = await _prepare_smiles_entries_async(
                    [ligand_smiles],
                    ph=options["prepare_ph"],
                    protonation_policy=options["protonation_policy"],
                    enumerate_stereoisomers=bool(
                        options.get("enumerate_stereoisomers", False)
                    ),
                    max_stereoisomers=int(
                        options.get("max_stereoisomers", DEFAULT_MAX_STEREOISOMERS)
                    ),
                )
            except _SmilesPrepError as exc:
                return _smiles_prep_error_response(exc)
            ligand_bytes, preparation, isomer_entries = prepared[0]
            ligand_name = PREPARATION_SDF_FILENAME
            ligand_suffix = ".sdf"
        job_id, _ = _create_job_record(
            runtime,
            receptor_name=receptor_name,
            receptor_suffix=receptor_suffix,
            receptor_bytes=receptor_bytes,
            ligand_name=ligand_name,
            ligand_suffix=ligand_suffix,
            ligand_bytes=ligand_bytes,
            parsed_pocket=parsed_pocket,
            options=options,
            preparation=preparation,
            isomer_entries=isomer_entries,
        )
        _schedule_jobs(runtime)
        record = runtime.store.get_job(job_id) or {
            "job_id": job_id,
            "status": "submitted",
        }
        return JSONResponse(status_code=202, content=_job_response(runtime, record))

    @app.post("/api/v1/docking/batches", status_code=202)
    async def submit_batch(
        payload: DockingBatchSubmission,
        request: Request,
    ) -> JSONResponse:
        """Submit a ligand batch (upload list or ligand_smiles up to 100).

        SMILES batches prepare every ligand before creating any child job,
        using prepare_ph in [0, 14] and protonation_policy ('ph74_heuristic'
        is a legacy policy id for the deterministic
        pH-aware approximate-pKa heuristic at the requested prepare_ph,
        not fixed pH 7.4;
        uncalibrated/not validated). Molecular preparation failures return
        HTTP 400 error_code with no partial jobs/batches. hip_batch is the
        grid-scoring-only ScorerV2 3D affinity-grid batch provider option and
        does not accelerate docking search/ILS/conformer generation; all claim
        flags remain false.
        """
        receptor_name, receptor_suffix = _validated_upload_name(
            payload.receptor.filename, label="receptor", allowed=RECEPTOR_EXTENSIONS
        )
        receptor_bytes = _encode_upload(payload.receptor.content, label="receptor")
        parsed_pocket = _parse_pocket(payload.pocket)
        options = _submission_options(payload)
        max_ligands_for_request = (
            VS_STREAM_MAX_LIGANDS
            if options.get("vs_streaming") is True
            else BATCH_MAX_LIGANDS
        )
        upload_specs: list[tuple[str, str, bytes]] | None = None
        smiles_entries: list[str] | None = None
        if payload.ligands is not None:
            if not (1 <= len(payload.ligands) <= max_ligands_for_request):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"ligands must contain between 1 and "
                        f"{max_ligands_for_request} entries"
                    ),
                )
            upload_specs = []
            for index, ligand in enumerate(payload.ligands, start=1):
                ligand_name, ligand_suffix = _validated_upload_name(
                    ligand.filename,
                    label=f"ligand[{index}]",
                    allowed=LIGAND_EXTENSIONS,
                )
                ligand_bytes = _encode_upload(
                    ligand.content,
                    label=f"ligand[{index}]",
                )
                upload_specs.append((ligand_name, ligand_suffix, ligand_bytes))
        else:
            try:
                smiles_entries = _normalize_batch_smiles(
                    payload.ligand_smiles,
                    max_ligands=max_ligands_for_request,
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if not smiles_entries:
                raise HTTPException(
                    status_code=422,
                    detail="ligand_smiles must contain at least one SMILES",
                )

        runtime = _get_runtime(request.app)
        try:
            _validate_job_feature_options(
                runtime,
                options,
                receptor_bytes=receptor_bytes,
                receptor_suffix=receptor_suffix,
                is_batch=True,
            )
        except _FeatureUnavailableError as exc:
            return JSONResponse(
                status_code=400,
                content={"detail": exc.detail, "error_code": exc.error_code},
            )
        prepared_specs: list[
            tuple[str, str, bytes, dict[str, Any] | None, list[dict[str, Any]] | None]
        ] = []
        if upload_specs is not None:
            prepared_specs = [
                (ligand_name, ligand_suffix, ligand_bytes, None, None)
                for ligand_name, ligand_suffix, ligand_bytes in upload_specs
            ]
        else:
            try:
                prepared_ligands = await _prepare_smiles_entries_async(
                    smiles_entries or [],
                    ph=options["prepare_ph"],
                    protonation_policy=options["protonation_policy"],
                    enumerate_stereoisomers=bool(
                        options.get("enumerate_stereoisomers", False)
                    ),
                    max_stereoisomers=int(
                        options.get("max_stereoisomers", DEFAULT_MAX_STEREOISOMERS)
                    ),
                )
            except _SmilesPrepError as exc:
                return _smiles_prep_error_response(exc)
            prepared_specs = [
                (
                    PREPARATION_SDF_FILENAME,
                    ".sdf",
                    ligand_bytes,
                    preparation,
                    isomer_entries,
                )
                for ligand_bytes, preparation, isomer_entries in prepared_ligands
            ]
        batch_id = uuid.uuid4().hex
        if options.get("vs_streaming") is True:
            try:
                _preflight_vs_streaming_checkpoint(
                    runtime, batch_id, options
                )
            except Exception as exc:  # noqa: BLE001 - fail closed preflight
                checkpoint_code = _vs_checkpoint_exception_code(exc)
                code = (
                    checkpoint_code
                    or getattr(exc, "error_code", None)
                    or "vs_streaming_checkpoint_invalid"
                )
                return JSONResponse(
                    status_code=400,
                    content={
                        "detail": str(exc)[:1000],
                        "error_code": str(code),
                    },
                )
        created_job_ids: list[str] = []
        created_job_dirs: list[Path] = []
        direct_hip_ils_batch = _direct_hip_ils_batch_selected(runtime, options)
        vs_streaming_requested = options.get("vs_streaming") is True
        cpu_vs_streaming = (
            vs_streaming_requested and not direct_hip_ils_batch
        )
        if (
            direct_hip_ils_batch
            and runtime.executor is default_docking_executor
            and not _hip_ils_batch_entrypoint_ready()
        ):
            return JSONResponse(
                status_code=400,
                content={
                    "detail": (
                        "hip_ils_unavailable: search_backend='hip_ils' batch "
                        "requires provider run_hip_ils_docking_batch batch "
                        "entrypoint; fail-closed; no CPU fallback"
                    ),
                    "error_code": "hip_ils_unavailable",
                },
            )
        grid_cache_pool_key = _grid_cache_pool_key(
            receptor_bytes,
            receptor_suffix,
            parsed_pocket,
            options,
        )
        shared_grid_cache_registry = (
            None
            if direct_hip_ils_batch or cpu_vs_streaming
            else _shared_grid_cache_registry(runtime, grid_cache_pool_key)
        )
        # Register the batch cache state *before* creating job rows: active
        # worker threads may otherwise claim newly created rows and execute
        # them before this submission handler reaches the end of the loop.
        _register_batch_state(
            runtime,
            batch_id,
            total_jobs=len(prepared_specs),
            grid_cache_registry=shared_grid_cache_registry,
        )
        direct_job_specs: list[dict[str, Any]] = []
        try:
            for (
                ligand_name,
                ligand_suffix,
                ligand_bytes,
                preparation,
                isomer_entries,
            ) in prepared_specs:
                job_id, job_dir = _create_job_record(
                    runtime,
                    receptor_name=receptor_name,
                    receptor_suffix=receptor_suffix,
                    receptor_bytes=receptor_bytes,
                    ligand_name=ligand_name,
                    ligand_suffix=ligand_suffix,
                    ligand_bytes=ligand_bytes,
                    parsed_pocket=parsed_pocket,
                    options=options,
                    batch_id=batch_id,
                    preparation=preparation,
                    isomer_entries=isomer_entries,
                    initial_status=(
                        "running"
                        if (direct_hip_ils_batch or cpu_vs_streaming)
                        else "submitted"
                    ),
                )
                created_job_ids.append(job_id)
                created_job_dirs.append(job_dir)
                if direct_hip_ils_batch or cpu_vs_streaming:
                    direct_job_specs.append(
                        {
                            "job_id": job_id,
                            "out_dir": str(job_dir),
                            "receptor_path": str(
                                job_dir / "inputs" / f"receptor{receptor_suffix}"
                            ),
                            "ligand_path": str(
                                job_dir / "inputs" / f"ligand{ligand_suffix}"
                            ),
                        }
                    )
            created_at = (
                datetime.now(timezone.utc)
                .replace(microsecond=0)
                .isoformat()
            )
            metadata = {
                "batch_id": batch_id,
                "created_at_utc": created_at,
                "job_ids": created_job_ids,
                "options": options,
                "receptor_filename": receptor_name,
                "ligand_filenames": [spec[0] for spec in prepared_specs],
                "grid_precision": options.get(
                    "grid_precision", DEFAULT_GRID_PRECISION
                ),
                "metal_coordination": bool(
                    options.get("metal_coordination", False)
                ),
                "keep_binding_waters": bool(
                    options.get("keep_binding_waters", False)
                ),
                "search_backend": options.get(
                    "search_backend", DEFAULT_SEARCH_BACKEND
                ),
                "clean_rcsb_receptor": bool(
                    options.get("clean_rcsb_receptor", False)
                ),
                "receptor_cleaning": options.get("receptor_cleaning")
                or (
                    "rcsb_opt_in"
                    if options.get("clean_rcsb_receptor") is True
                    else "strict"
                ),
                "grid_cache_enabled": shared_grid_cache_registry is not None,
                "grid_cache_pool_key": grid_cache_pool_key,
                "hip_ils_batch_direct": bool(direct_hip_ils_batch),
                "vs_streaming_requested": bool(vs_streaming_requested),
            }
            if vs_streaming_requested:
                checkpoint_path = _vs_stream_checkpoint_path(
                    runtime, batch_id, options
                )
                artifact_dir = _batch_artifact_dir(runtime, batch_id)
                artifact_dir.mkdir(parents=True, exist_ok=True)
                metadata["vs_checkpoint_path"] = str(checkpoint_path)
                metadata["vs_artifact_dir"] = str(artifact_dir)
                metadata["vs_job_specs"] = [
                    dict(spec) for spec in direct_job_specs
                ]
                if isinstance(parsed_pocket, Mapping):
                    metadata["vs_pocket"] = dict(parsed_pocket)
                metadata["vs_streaming"] = {
                    "enabled": True,
                    "status": "pending",
                    "top_percent": float(
                        options.get("top_percent", 10.0)
                    ),
                    "batch_size": int(
                        options.get("vs_batch_size", 64)
                    ),
                    "resume": bool(options.get("vs_resume", True)),
                    "checkpoint_path": str(checkpoint_path),
                    "vs_hits_csv": VS_HITS_CSV_FILENAME,
                    "enrichment_ready_json": (
                        ENRICHMENT_READY_JSON_FILENAME
                    ),
                    "claim_safe": False,
                    "calibrated": False,
                    "scientifically_validated": False,
                }
            _write_batch_metadata(runtime, metadata)
        except Exception:
            _remove_batch_state(runtime, batch_id)
            for job_id in created_job_ids:
                try:
                    runtime.store.cancel_job(job_id, error="batch creation failed")
                except Exception:
                    pass
            for job_dir in created_job_dirs:
                shutil.rmtree(job_dir, ignore_errors=True)
            raise
        if direct_hip_ils_batch:
            try:
                runtime.job_pool.submit(
                    _run_direct_hip_ils_batch_task,
                    runtime,
                    batch_id,
                    dict(metadata),
                    direct_job_specs,
                    dict(options),
                    parsed_pocket,
                )
            except Exception:
                _run_direct_hip_ils_batch_task(
                    runtime,
                    batch_id,
                    dict(metadata),
                    direct_job_specs,
                    dict(options),
                    parsed_pocket,
                )
        elif cpu_vs_streaming:
            try:
                runtime.job_pool.submit(
                    _run_vs_streaming_cpu_batch_task,
                    runtime,
                    batch_id,
                    dict(metadata),
                    direct_job_specs,
                    dict(options),
                    parsed_pocket,
                )
            except Exception:
                _run_vs_streaming_cpu_batch_task(
                    runtime,
                    batch_id,
                    dict(metadata),
                    direct_job_specs,
                    dict(options),
                    parsed_pocket,
                )
        else:
            _schedule_jobs(runtime)
        return JSONResponse(status_code=202, content=_batch_response(runtime, metadata))

    @app.get("/api/v1/docking/batches")
    def list_batches(request: Request) -> dict[str, Any]:
        runtime = _get_runtime(request.app)
        return {"batches": _list_batches(runtime)}

    @app.get(
        "/api/v1/docking/batches/{batch_id}/artifacts/{filename:path}"
    )
    def get_batch_artifact(
        batch_id: str,
        filename: str,
        request: Request,
    ) -> StreamingResponse:
        runtime = _get_runtime(request.app)
        if not SAFE_BATCH_ID_RE.fullmatch(batch_id):
            raise HTTPException(status_code=404, detail="batch not found")
        metadata_path = _batch_file_path(runtime, batch_id)
        if not metadata_path.is_file():
            raise HTTPException(status_code=404, detail="batch not found")
        if not SAFE_ARTIFACT_RE.fullmatch(filename) or ".." in filename:
            raise HTTPException(status_code=400, detail="invalid artifact filename")
        artifact_dir = _batch_artifact_dir(runtime, batch_id)
        try:
            handle = _open_artifact_handle(artifact_dir, filename)
        except HTTPException as exc:
            if not (artifact_dir / filename).exists():
                raise HTTPException(
                    status_code=404, detail="artifact not found"
                ) from exc
            raise HTTPException(
                status_code=403, detail="artifact is not accessible"
            ) from exc
        except (OSError, ValueError) as exc:
            if not (artifact_dir / filename).exists():
                raise HTTPException(
                    status_code=404, detail="artifact not found"
                ) from exc
            raise HTTPException(
                status_code=403, detail="artifact is not accessible"
            ) from exc
        media_type = MEDIA_TYPES.get(
            Path(filename).suffix.lower(), "application/octet-stream"
        )
        return StreamingResponse(
            _iter_handle(handle),
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"'
            },
            background=BackgroundTask(handle.close),
        )

    @app.get("/api/v1/docking/jobs")
    def list_jobs(request: Request) -> dict[str, Any]:
        runtime = _get_runtime(request.app)
        jobs = []
        for job_id in _list_job_ids(runtime.store):
            record = runtime.store.get_job(job_id)
            if record is not None:
                jobs.append(_job_response(runtime, record))
        return {"jobs": jobs}

    @app.get("/api/v1/docking/jobs/{job_id}")
    def get_job(job_id: str, request: Request) -> dict[str, Any]:
        runtime = _get_runtime(request.app)
        record = _get_record(runtime, job_id)
        if record is None:
            raise HTTPException(status_code=404, detail="job not found")
        return _job_response(runtime, record)

    @app.get("/api/v1/docking/jobs/{job_id}/artifacts/{filename:path}")
    def get_artifact(job_id: str, filename: str, request: Request) -> StreamingResponse:
        runtime = _get_runtime(request.app)
        if _get_record(runtime, job_id) is None:
            raise HTTPException(status_code=404, detail="job not found")
        if not SAFE_ARTIFACT_RE.fullmatch(filename) or ".." in filename:
            raise HTTPException(status_code=400, detail="invalid artifact filename")
        job_dir = _job_dir(runtime, job_id)
        try:
            handle = _open_artifact_handle(job_dir, filename)
        except HTTPException as exc:
            if not (job_dir / filename).exists():
                raise HTTPException(status_code=404, detail="artifact not found") from exc
            raise HTTPException(status_code=403, detail="artifact is not accessible") from exc
        except (OSError, ValueError) as exc:
            if not (job_dir / filename).exists():
                raise HTTPException(status_code=404, detail="artifact not found") from exc
            raise HTTPException(status_code=403, detail="artifact is not accessible") from exc
        media_type = MEDIA_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")
        response = StreamingResponse(
            _iter_handle(handle),
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            background=BackgroundTask(handle.close),
        )
        return response

    @app.post("/api/v1/docking/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, request: Request) -> dict[str, Any]:
        runtime = _get_runtime(request.app)
        record = _get_record(runtime, job_id)
        if record is None:
            raise HTTPException(status_code=404, detail="job not found")
        handle = _handle_for(runtime, job_id)
        cancelled = False
        with handle.lock:
            current = runtime.store.get_job(job_id) or record
            if (
                str(current.get("status")) in STORE_TERMINAL_STATUSES
                or _public_status(current.get("status")) in TERMINAL_STATUSES
            ):
                return _job_response(runtime, current)
            handle.cancel_event.set()
            updated = runtime.store.cancel_job(job_id, error="")
            if updated is None:
                updated = runtime.store.get_job(job_id) or current
            if _public_status(updated.get("status")) == "cancelled":
                cancelled = True
        if cancelled:
            _record_docking_job("cancelled")
            request_payload = updated.get("request") if isinstance(updated, dict) else None
            if not isinstance(request_payload, Mapping):
                request_payload = record.get("request")
            batch_id = (
                str(request_payload.get("batch_id") or "")
                if isinstance(request_payload, Mapping)
                else ""
            )
            _record_batch_job_terminal(runtime, batch_id, job_id)
        return _job_response(runtime, updated)

    app.mount("/static", StaticFiles(directory=str(VIEWER_DIR)), name="viewer-static")
    app.mount("/", StaticFiles(directory=str(VIEWER_DIR), html=True), name="viewer")
    return app


def serve(host: str = "127.0.0.1", port: int = 8000, work_dir: str | Path | None = None) -> None:
    """Serve the commercial API and viewer with uvicorn."""

    import uvicorn

    uvicorn.run(create_app(work_dir=work_dir), host=host, port=int(port))


app = create_app()


if __name__ == "__main__":
    serve()
