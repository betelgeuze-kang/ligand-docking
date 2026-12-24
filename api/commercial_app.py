"""Slim commercial docking API and viewer host.

Only the product surface is mounted here: static viewer, health, docking job
submission/status/cancel, and confined artifact download.  The legacy CAMEO,
CASP, governance and license routers from ``api.main`` are intentionally not
imported or mounted.
"""

from __future__ import annotations

import importlib.util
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
import uuid
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Protocol

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.background import BackgroundTask

try:
    from api.artifact_access import open_confined_regular_file, read_confined_json_object
except ImportError:  # slim commercial wheel excludes core / betelgeuze_ai_md
    open_confined_regular_file = None
    read_confined_json_object = None
from api.job_store import SQLiteJobStore
from api.security import SECURITY_HEADERS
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
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
SAFE_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
SAFE_ARTIFACT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
RECEPTOR_EXTENSIONS = frozenset({".pdb"})
LIGAND_EXTENSIONS = frozenset({".sdf", ".mol", ".pdb"})
MEDIA_TYPES = {
    ".json": "application/json",
    ".pdb": "chemical/x-pdb",
    ".sdf": "chemical/x-mdl-sdfile",
    ".mol": "chemical/x-mdl-molfile",
}
HEALTH_PATH = "/api/v1/health"


class StructureUpload(BaseModel):
    filename: str
    content: str


class DockingJobSubmission(BaseModel):
    receptor: StructureUpload
    ligand: StructureUpload
    pocket: Any = None
    top_k: int = Field(default=5, ge=1, le=20)
    refine: bool = True
    max_conformers: int = Field(default=8, ge=1, le=16)
    engine_profile: str | None = None
    scorer_version: str | None = None
    search_engine: str | None = None
    rescorer: str | None = None

    @field_validator("top_k", "max_conformers", mode="before")
    @classmethod
    def _reject_boolean_integer(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("must be an integer, not a boolean")
        return value

    @field_validator("refine", mode="before")
    @classmethod
    def _require_boolean(cls, value: Any) -> Any:
        if not isinstance(value, bool):
            raise ValueError("must be a boolean")
        return value

    @field_validator("engine_profile", mode="before")
    @classmethod
    def _require_known_engine_profile(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str) or value not in (FLAGSHIP_PROFILE_ALIASES | LEGACY_PROFILE_ALIASES):
            raise ValueError("engine_profile must be a supported profile id")
        return value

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
        if value not in {"r35", "r3", "r2", "off"}:
            raise ValueError("rescorer must be r35, r3, r2, or off")
        return value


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
) -> dict[str, Any]:
    """Lazy production binding to the v0.5.0-beta docking pipeline.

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
    """Enforce PRODUCT_API_AUTH_REQUIRED for ``/api/v1/*`` except liveness.

    ``/api/v1/health`` is intentionally exempt as a liveness probe so load
    balancers and the viewer can check availability without credentials.
    All other ``/api/v1/*`` routes require either ``Authorization: Bearer
    <token>`` or ``X-API-Key: <token>`` matching ``PRODUCT_API_TOKEN``.  When
    auth is required but no token is configured, protected requests fail
    closed with HTTP 503.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        protected = (path == "/api/v1" or path.startswith("/api/v1/")) and path != HEALTH_PATH
        if not protected or os.environ.get("PRODUCT_API_AUTH_REQUIRED", "0") != "1":
            await self.app(scope, receive, send)
            return

        expected = os.environ.get("PRODUCT_API_TOKEN", "")
        if not expected:
            response = JSONResponse(
                status_code=503,
                content={"detail": "API authentication is required but PRODUCT_API_TOKEN is not configured"},
            )
            await response(scope, receive, send)
            return

        headers: dict[str, str] = {}
        for raw_key, raw_value in scope.get("headers", []):
            headers[raw_key.decode("latin-1").lower()] = raw_value.decode("latin-1")
        candidates: list[str] = []
        authorization = headers.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            candidates.append(authorization[7:].strip())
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
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


@dataclass
class _JobHandle:
    job_id: str
    job_dir: Path
    cancel_event: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass
class _Runtime:
    work_dir: Path
    store: SQLiteJobStore
    executor: DockingExecutor
    job_pool: ThreadPoolExecutor
    jobs: dict[str, _JobHandle] = field(default_factory=dict)
    jobs_lock: threading.Lock = field(default_factory=threading.Lock)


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


def _normalize_options(options: Mapping[str, Any] | None) -> dict[str, Any]:
    normalized: dict[str, Any] = {
        "top_k": 5,
        "refine": True,
        "max_conformers": 8,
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
    if rescorer in {"r35", "r3", "r2", "off"}:
        normalized["rescorer"] = rescorer
    return normalized


def _job_options(record: Mapping[str, Any]) -> dict[str, Any]:
    request = record.get("request")
    options = request.get("options") if isinstance(request, Mapping) else None
    return _normalize_options(options if isinstance(options, Mapping) else None)


def _executor_kwargs(
    executor: Any, options: Mapping[str, Any]
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    for name in ("top_k", "refine", "max_conformers"):
        if _supports_keyword(executor, name):
            kwargs[name] = options[name]
    for name in ("engine_profile", "scorer_version", "search_engine", "rescorer"):
        if name in options and _supports_keyword(executor, name):
            kwargs[name] = options[name]
    return kwargs


def _invoke_executor(
    executor: Any,
    receptor_path: Path,
    ligand_path: Path,
    out_dir: Path,
    pocket: dict[str, Any] | None,
    options: Mapping[str, Any],
) -> Any:
    kwargs = _executor_kwargs(executor, options)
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
            )
            app.state.commercial_runtime = runtime
    return runtime


def _max_concurrent_jobs() -> int:
    raw = os.environ.get("BETELGEUZE_MAX_CONCURRENT_JOBS", "2")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 2
    return max(1, value)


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
    stages = {
        "queued": "waiting",
        "running": "docking",
        "succeeded": "done",
        "failed": "done",
        "cancelled": "done",
    }
    return {
        "stage": stages.get(status, status),
        "terminal": status in TERMINAL_STATUSES,
    }


def _job_response(runtime: _Runtime, record: dict[str, Any]) -> dict[str, Any]:
    job_id = str(record.get("job_id") or "")
    job_dir = _job_dir(runtime, job_id)
    status = str(record.get("status") or "queued")
    summary: dict[str, Any] | None = None
    if (job_dir / "summary.json").is_file():
        summary = _read_summary_json(job_dir)
    error = str(record.get("error") or "")
    options = _job_options(record)
    effective_profile = options.get("engine_profile", FLAGSHIP_PROFILE_ID)
    is_flagship = effective_profile in FLAGSHIP_PROFILE_ALIASES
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
        "release_label": RELEASE_LABEL,
        "product_status": PRODUCT_STATUS,
        "claim_safe": CLAIM_SAFE,
        "engine_profile": FLAGSHIP_PROFILE_ID if is_flagship else LEGACY_PROFILE_ID,
        "scorer_version": options.get("scorer_version", "v2" if is_flagship else "v1"),
        "search_engine": options.get("search_engine", "ils" if is_flagship else "halton"),
        "rescorer": options.get("rescorer", "r35" if is_flagship else "off"),
        "summary": summary,
        "hbond_summary": _hbond_summary_for_job(job_id, summary),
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


def _run_job(
    runtime: _Runtime,
    handle: _JobHandle,
    receptor_path: Path,
    ligand_path: Path,
    pocket: dict[str, Any] | None,
    options: Mapping[str, Any] | None = None,
) -> None:
    handle_dir = handle.job_dir
    normalized_options = _normalize_options(options)
    with handle.lock:
        if handle.cancel_event.is_set():
            return
        runtime.store.update_job(handle.job_id, status="running")

    try:
        result = _invoke_executor(
            runtime.executor,
            receptor_path,
            ligand_path,
            handle_dir,
            pocket,
            normalized_options,
        )
    except Exception as exc:  # noqa: BLE001 - surface executor failures as job failure
        with handle.lock:
            if handle.cancel_event.is_set():
                return
            runtime.store.update_job(handle.job_id, status="failed", error=_sanitize_error(exc))
        return

    summary_path = handle_dir / "summary.json"
    summary = result if isinstance(result, dict) else {}
    if not summary_path.exists():
        try:
            summary_path.write_text(
                json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n",
                encoding="utf-8",
            )
        except (OSError, TypeError, ValueError) as exc:
            with handle.lock:
                if handle.cancel_event.is_set():
                    return
                runtime.store.update_job(handle.job_id, status="failed", error=_sanitize_error(exc))
            return

    pipeline_failed = str(summary.get("status", "")).lower() == "failed"
    with handle.lock:
        if handle.cancel_event.is_set():
            return
        if pipeline_failed:
            error = str(summary.get("error") or "docking pipeline reported failure")
            runtime.store.update_job(handle.job_id, status="failed", error=error[:1000])
        else:
            runtime.store.update_job(handle.job_id, status="succeeded", result_file="summary.json")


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
        try:
            yield
        finally:
            pool = application.state.commercial_config.get("job_pool")
            if pool is not None:
                pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(
        title=f"Betelgeuze {RELEASE_LABEL} Public Beta Docking API (claim_safe={CLAIM_SAFE})",
        version=API_VERSION,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    max_workers = _max_concurrent_jobs()
    app.state.commercial_config = {
        "work_dir": configured_work_dir,
        "executor": executor or default_docking_executor,
        "executor_injected": injected,
        "lock": threading.Lock(),
        "max_workers": max_workers,
        "job_pool": ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="commercial-docking",
        ),
    }
    # Add auth first so the outer security-headers middleware wraps its replies.
    app.add_middleware(_ProductAuthMiddleware)
    app.add_middleware(_SecurityHeadersMiddleware)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(VIEWER_DIR / "index.html", media_type="text/html")

    @app.get("/api/v1/health")
    def health(request: Request) -> dict[str, Any]:
        config = request.app.state.commercial_config
        executor_available = bool(config["executor_injected"])
        if not executor_available:
            executor_available = importlib.util.find_spec("betelgeuze_app.docking_pipeline") is not None
        return {
            "status": "ok",
            "api_version": API_VERSION,
            "version": _package_version(),
            "release_label": RELEASE_LABEL,
            "product_status": PRODUCT_STATUS,
            "claim_safe": CLAIM_SAFE,
            "engine_profile": FLAGSHIP_PROFILE_ID,
            "scorer_version": "v2",
            "search_engine": "ils",
            "rescorer": "r35",
            "engine": os.environ.get("BETELGEUZE_ENGINE", "betelgeuze_engine_v2"),
            "backend": os.environ.get("BETELGEUZE_DOCKING_BACKEND", "engine_v2"),
            "executor": "injected" if config["executor_injected"] else "betelgeuze_app.docking_pipeline",
            "executor_available": executor_available,
            "native_rust_cpu": _native_rust_cpu_available(),
            "rdkit_available": _rdkit_available(),
            "viewer_ready": _viewer_ready(),
        }

    @app.post("/api/v1/docking/jobs", status_code=202)
    async def submit_job(payload: DockingJobSubmission, request: Request) -> JSONResponse:
        receptor_name, receptor_suffix = _validated_upload_name(
            payload.receptor.filename, label="receptor", allowed=RECEPTOR_EXTENSIONS
        )
        ligand_name, ligand_suffix = _validated_upload_name(
            payload.ligand.filename, label="ligand", allowed=LIGAND_EXTENSIONS
        )
        parsed_pocket = _parse_pocket(payload.pocket)
        receptor_bytes = _encode_upload(payload.receptor.content, label="receptor")
        ligand_bytes = _encode_upload(payload.ligand.content, label="ligand")
        options = {
            "top_k": int(payload.top_k),
            "refine": bool(payload.refine),
            "max_conformers": int(payload.max_conformers),
        }
        for name in ("engine_profile", "scorer_version", "search_engine", "rescorer"):
            value = getattr(payload, name)
            if value is not None:
                options[name] = value

        runtime = _get_runtime(request.app)
        job_id = uuid.uuid4().hex
        job_dir = _job_dir(runtime, job_id)
        inputs_dir = job_dir / "inputs"
        inputs_dir.mkdir(parents=True, exist_ok=False)
        receptor_path = inputs_dir / f"receptor{receptor_suffix}"
        ligand_path = inputs_dir / f"ligand{ligand_suffix}"
        try:
            receptor_path.write_bytes(receptor_bytes)
            ligand_path.write_bytes(ligand_bytes)
            runtime.store.create_job(
                job_id,
                {
                    "receptor_filename": receptor_name,
                    "ligand_filename": ligand_name,
                    "pocket": parsed_pocket,
                    "options": options,
                },
                status="queued",
            )
        except Exception:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise

        handle = _handle_for(runtime, job_id)
        try:
            runtime.job_pool.submit(
                _run_job,
                runtime,
                handle,
                receptor_path,
                ligand_path,
                parsed_pocket,
                options,
            )
        except Exception as exc:  # noqa: BLE001
            with handle.lock:
                runtime.store.update_job(job_id, status="failed", error=_sanitize_error(exc))
        record = runtime.store.get_job(job_id) or {"job_id": job_id, "status": "queued"}
        return JSONResponse(status_code=202, content=_job_response(runtime, record))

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
        with handle.lock:
            current = runtime.store.get_job(job_id) or record
            if str(current.get("status")) in TERMINAL_STATUSES:
                return _job_response(runtime, current)
            handle.cancel_event.set()
            updated = runtime.store.update_job(job_id, status="cancelled", error="") or current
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
