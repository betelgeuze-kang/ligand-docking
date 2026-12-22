"""Slim commercial docking API and viewer host.

Only the product surface is mounted here: static viewer, health, docking job
submission/status/cancel, and confined artifact download.  The legacy CAMEO,
CASP, governance and license routers from ``api.main`` are intentionally not
imported or mounted.
"""

from __future__ import annotations

import importlib.util
import hmac
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Protocol

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

try:
    from api.artifact_access import open_confined_regular_file, read_confined_json_object
except ImportError:  # slim commercial wheel excludes core / betelgeuze_ai_md
    open_confined_regular_file = None
    read_confined_json_object = None
from api.job_store import SQLiteJobStore
from api.security import SECURITY_HEADERS


ROOT = Path(__file__).resolve().parents[1]
VIEWER_DIR = ROOT / "viewer"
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


class DockingExecutor(Protocol):
    """Callable that runs one docking job inside ``out_dir``."""

    def __call__(
        self,
        receptor_path: Path,
        ligand_path: Path,
        out_dir: Path,
        pocket: dict[str, Any] | None,
    ) -> dict[str, Any]: ...


def default_docking_executor(
    receptor_path: Path,
    ligand_path: Path,
    out_dir: Path,
    pocket: dict[str, Any] | None,
) -> dict[str, Any]:
    """Lazy production binding to the W2 end-to-end docking pipeline."""

    try:
        from betelgeuze_app.docking_pipeline import run_docking_pipeline
    except ImportError as exc:
        raise RuntimeError(f"docking pipeline is unavailable: {exc}") from exc
    return run_docking_pipeline(
        receptor_path,
        ligand_path,
        out_dir,
        pocket=pocket,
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
    return {
        "job_id": job_id,
        "status": status,
        "progress": _progress_for(status),
        "error": error or None,
        "created_at_utc": record.get("created_at_utc"),
        "updated_at_utc": record.get("updated_at_utc"),
        "summary": summary,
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
) -> None:
    handle_dir = handle.job_dir
    with handle.lock:
        if handle.cancel_event.is_set():
            return
        runtime.store.update_job(handle.job_id, status="running")

    try:
        result = runtime.executor(receptor_path, ligand_path, handle_dir, pocket)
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
        title="Betelgeuze Commercial Docking API",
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
            "engine": os.environ.get("BETELGEUZE_ENGINE", "betelgeuze_engine_v2"),
            "backend": os.environ.get("BETELGEUZE_DOCKING_BACKEND", "engine_v2"),
            "executor": "injected" if config["executor_injected"] else "betelgeuze_app.docking_pipeline",
            "executor_available": executor_available,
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
