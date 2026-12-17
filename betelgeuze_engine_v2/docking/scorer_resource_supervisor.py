"""R7 Wave 6: OS-level resource supervisor for one scorer worker call.

This module is standalone and stdlib-only.  Importing it never imports
``betelgeuze_engine_v2`` submodules, torch, the native extension, or RDKit, and
it never loads a molecule or receptor.

Each :func:`run_supervised_call` invocation:

* spawns exactly one child Python process (no shell, list argv);
* writes the worker payload to an explicit temporary JSON request file;
* lets the child lower its own address-space limit with ``RLIMIT_AS`` to
  ``memory_bytes`` *before* importing and calling the worker;
* waits at most ``wall_seconds`` in the parent and, on expiry, kills the
  worker's whole process group (``start_new_session=True`` +
  ``os.killpg``);
* reads a structured response from an explicit temporary JSON response file
  and returns a :class:`SupervisedCallResult`.

There is no retry, no second attempt, and no re-execution of a worker after any
termination.  Callers MUST reserve a ledger unit before invoking the supervisor
and MUST treat every non-``ok`` result as terminal.  Approval, identity, and
persistent-ledger policy belong to the caller (Agent B's entry point); this
module only enforces process isolation, wall time, memory, and result protocol.

Result statuses
---------------

``ok``
    Worker returned a non-empty JSON object.
``timeout``
    Parent reached the wall deadline and killed the process group.
``memory_exceeded``
    Child hit ``RLIMIT_AS`` (``MemoryError`` / exit code 86), or the worker
    was killed by ``SIGKILL`` without a response.  ``signal`` / ``exit_code``
    are still populated so the caller can audit the mechanism.
``crashed``
    Worker raised an exception, exited non-zero, or died from a fatal signal.
``protocol_error``
    Worker module/attribute could not be resolved, the worker returned
    ``None`` / a non-object / an empty object / non-strict-JSON data, or the
    response file was missing, empty, or malformed.
``limits_unavailable``
    Resource limits are unsupported on this platform (Windows / non-POSIX /
    no ``RLIMIT_AS``) or could not be applied.  No worker callable is invoked.
    With the platform check this refusal happens *before* spawning a child; a
    child-side ``setrlimit`` failure also maps here.

Interface for Agent B / MAIN
----------------------------

.. code-block:: python

    from betelgeuze_engine_v2.docking.scorer_resource_supervisor import (
        run_supervised_call,
    )

    result = run_supervised_call(
        worker_module,              # dotted module name, importable in child
        worker_attr,                # callable name in that module
        payload,                    # JSON-object dict handed to the callable
        wall_seconds=min(60.0, remaining_total_seconds),
        address_space_limit_bytes=4 * 1024**3,  # RLIMIT_AS cap, NOT peak RSS
        python_executable=None,     # default: sys.executable
        env=None,                   # default: os.environ copy
    )
    if result.status != "ok":
        # record started + terminal failure in the ledger; NEVER retry
        ...

The worker callable is ``worker(payload: dict) -> dict``.  It receives the JSON
request payload and must return a non-empty, strictly JSON-serializable mapping
(no NaN/Infinity).  ``payload`` is returned as ``result.payload`` on
``status == "ok"``.  A worker is passed only the payload; it is never told the
request/response paths and never receives shell-interpreted text.

``pythonpath`` is an optional convenience keyword (a sequence of directory
paths prepended to the child's ``PYTHONPATH``); tests use it to point the child
at a temporary worker module.  When ``env`` is supplied it is used as the
complete child environment apart from the supervisor's ``PYTHONPATH`` merge.

Wall budget semantics: the 300 s total budget and the 60 s per-call hard cap
are budgets of the *caller*.  The caller must pass
``wall_seconds=min(60.0, remaining_total_seconds)`` for every call; the
supervisor enforces that single value and never extends or retries it.

Memory semantics: the enforced limit is ``RLIMIT_AS`` (virtual address space)
on POSIX, not RSS.  A native scorer that reserves more virtual address space
than the limit fails with ``memory_exceeded`` even if RSS is small; this is the
conservative interpretation of the 4 GiB budget.  The 4 GiB value is an
**address-space limit**, not a measured or capped resident set size (RSS).

Accounting fields (Wave 7, additive; ``SUPERVISOR_CONTRACT`` stays 1.0.0 so
existing Wave 6 callers and manifests keep working):

* ``address_space_limit_bytes`` / ``effective_address_space_limit_bytes`` --
  the requested and child-reported applied ``RLIMIT_AS`` cap in bytes.
  ``memory_bytes`` / ``effective_memory_limit_bytes`` are retained as the
  backward-compatible names for the same values.
* ``memory_limit_kind`` -- ``"RLIMIT_AS"`` when the limit is in force for this
  call, otherwise ``None`` (pre-run refusal or spawn failure).
* ``peak_rss_bytes`` -- **always ``None``**: this supervisor does not measure
  resident memory.  Callers that need peak RSS must measure it separately and
  must never derive it from the address-space cap.

The optional keyword ``address_space_limit_bytes`` is the preferred name for
the limit; the legacy ``memory_bytes`` keyword remains accepted (exactly one
must be supplied, or both must agree).
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping as MappingABC
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

__all__ = [
    "SUPERVISOR_CONTRACT",
    "CHILD_RESPONSE_CONTRACT",
    "ADDRESS_SPACE_ACCOUNTING_CONTRACT",
    "STATUS_OK",
    "STATUS_TIMEOUT",
    "STATUS_MEMORY_EXCEEDED",
    "STATUS_CRASHED",
    "STATUS_PROTOCOL_ERROR",
    "STATUS_LIMITS_UNAVAILABLE",
    "STATUSES",
    "EXIT_OK",
    "EXIT_WORKER_EXCEPTION",
    "EXIT_PROTOCOL_ERROR",
    "EXIT_MEMORY_EXCEEDED",
    "EXIT_LIMITS_UNAVAILABLE",
    "SupervisedCallResult",
    "platform_limits_available",
    "run_supervised_call",
]

SUPERVISOR_CONTRACT = "r7-wave6-scorer-resource-supervisor/1.0.0"
CHILD_RESPONSE_CONTRACT = "r7-wave6-scorer-resource-supervisor-response/1.0.0"
# Additive Wave 7 accounting marker: distinguishes the RLIMIT_AS address-space
# cap from observed RSS.  SUPERVISOR_CONTRACT intentionally stays 1.0.0.
ADDRESS_SPACE_ACCOUNTING_CONTRACT = "r7-wave7-rlimit-as-accounting/1.0.0"

STATUS_OK = "ok"
STATUS_TIMEOUT = "timeout"
STATUS_MEMORY_EXCEEDED = "memory_exceeded"
STATUS_CRASHED = "crashed"
STATUS_PROTOCOL_ERROR = "protocol_error"
STATUS_LIMITS_UNAVAILABLE = "limits_unavailable"

STATUSES = frozenset(
    {
        STATUS_OK,
        STATUS_TIMEOUT,
        STATUS_MEMORY_EXCEEDED,
        STATUS_CRASHED,
        STATUS_PROTOCOL_ERROR,
        STATUS_LIMITS_UNAVAILABLE,
    }
)

EXIT_OK = 0
EXIT_WORKER_EXCEPTION = 1
EXIT_PROTOCOL_ERROR = 2
EXIT_MEMORY_EXCEEDED = 86
EXIT_LIMITS_UNAVAILABLE = 87

MEMORY_EXIT_CODES = frozenset({EXIT_MEMORY_EXCEEDED})
_SIGKILL = getattr(signal, "SIGKILL", None)
MEMORY_SIGNALS = frozenset(s for s in (_SIGKILL,) if s is not None)

_MODULE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_ATTR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_STDERR_EXCERPT_BYTES = 4096
_ERROR_TEXT_MAX_LENGTH = 2000
_KILL_WAIT_SECONDS = 5.0

_CHILD_BOOTSTRAP = (
    "import importlib.util, sys\n"
    "spec = importlib.util.spec_from_file_location("
    "'_r7_scorer_supervisor_child', sys.argv[1])\n"
    "mod = importlib.util.module_from_spec(spec)\n"
    "sys.modules[spec.name] = mod\n"
    "spec.loader.exec_module(mod)\n"
    "raise SystemExit(mod._child_main(sys.argv[2:]))\n"
)


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SupervisedCallResult:
    """Structured outcome of one supervised worker call (never raises for
    worker/runtime faults; invalid arguments raise ``ValueError``)."""

    contract: str
    status: str
    started: bool
    wall_seconds: float
    wall_limit_seconds: float
    # Backward-compatible name for the RLIMIT_AS address-space cap.  This is
    # NOT a measured resident-set (RSS) value; see peak_rss_bytes.
    memory_bytes: int
    worker_module: str
    worker_attr: str
    worker_pid: int | None = None
    exit_code: int | None = None
    signal: int | None = None
    signal_name: str | None = None
    payload: Any = None
    error: str | None = None
    error_type: str | None = None
    stderr_excerpt: str | None = None
    request_sha256: str | None = None
    limits_enforced: str | None = None
    effective_memory_limit_bytes: int | None = None
    killed: bool = False
    attempts: int = 0
    retry_allowed: bool = False
    # Wave 7 additive accounting fields (see module docstring).
    address_space_limit_bytes: int | None = None
    effective_address_space_limit_bytes: int | None = None
    memory_limit_kind: str | None = None
    peak_rss_bytes: int | None = None
    accounting_contract: str = ADDRESS_SPACE_ACCOUNTING_CONTRACT

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"unknown supervised status {self.status!r}")
        if self.retry_allowed:
            raise ValueError(
                "a supervised call is never retryable; retry_allowed must stay False"
            )
        if self.status == STATUS_OK and not self.started:
            raise ValueError("status ok requires started=True")
        if self.status == STATUS_OK and self.payload is None:
            raise ValueError("status ok requires a payload")
        if self.attempts not in (0, 1):
            raise ValueError("attempts must be 0 or 1")
        if self.address_space_limit_bytes is None:
            object.__setattr__(self, "address_space_limit_bytes", self.memory_bytes)
        elif self.address_space_limit_bytes != self.memory_bytes:
            raise ValueError(
                "address_space_limit_bytes must equal the backward-compatible "
                "memory_bytes value"
            )
        if self.effective_address_space_limit_bytes is None:
            if self.effective_memory_limit_bytes is not None:
                object.__setattr__(
                    self,
                    "effective_address_space_limit_bytes",
                    self.effective_memory_limit_bytes,
                )
        elif (
            self.effective_memory_limit_bytes is not None
            and self.effective_address_space_limit_bytes
            != self.effective_memory_limit_bytes
        ):
            raise ValueError(
                "effective_address_space_limit_bytes must equal "
                "effective_memory_limit_bytes"
            )
        if self.peak_rss_bytes is not None:
            raise ValueError(
                "this supervisor does not measure resident set size; "
                "peak_rss_bytes must stay None"
            )
        if self.memory_limit_kind is None and self.limits_enforced == "RLIMIT_AS":
            object.__setattr__(self, "memory_limit_kind", "RLIMIT_AS")

    @property
    def ok(self) -> bool:
        """True only for ``status == "ok"``."""

        return self.status == STATUS_OK

    @property
    def completed(self) -> bool:
        """True only when the worker returned a valid payload."""

        return self.status == STATUS_OK and self.started

    @property
    def returncode(self) -> int | None:
        """Alias for ``exit_code`` (negative values mean signal death)."""

        return self.exit_code

    @property
    def terminated(self) -> bool:
        """True when a started call ended in a non-ok terminal state."""

        return self.started and self.status != STATUS_OK

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "status": self.status,
            "started": self.started,
            "completed": self.completed,
            "wall_seconds": self.wall_seconds,
            "wall_limit_seconds": self.wall_limit_seconds,
            "memory_bytes": self.memory_bytes,
            "effective_memory_limit_bytes": self.effective_memory_limit_bytes,
            "address_space_limit_bytes": self.address_space_limit_bytes,
            "effective_address_space_limit_bytes": (
                self.effective_address_space_limit_bytes
            ),
            "memory_limit_kind": self.memory_limit_kind,
            "peak_rss_bytes": self.peak_rss_bytes,
            "accounting_contract": self.accounting_contract,
            "worker_module": self.worker_module,
            "worker_attr": self.worker_attr,
            "worker_pid": self.worker_pid,
            "exit_code": self.exit_code,
            "signal": self.signal,
            "signal_name": self.signal_name,
            "payload": self.payload,
            "error": self.error,
            "error_type": self.error_type,
            "stderr_excerpt": self.stderr_excerpt,
            "request_sha256": self.request_sha256,
            "limits_enforced": self.limits_enforced,
            "killed": self.killed,
            "attempts": self.attempts,
            "retry_allowed": self.retry_allowed,
        }

    @property
    def result(self) -> Any:
        """Alias for ``payload`` (ok-status worker return value)."""

        return self.payload

    def get(self, key: str, default: Any = None) -> Any:
        """Mapping-style access for callers that treat the result as a dict."""

        return self.to_dict().get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]

    def __contains__(self, key: object) -> bool:
        return key in self.to_dict()


# ---------------------------------------------------------------------------
# Platform capability
# ---------------------------------------------------------------------------


def platform_limits_available() -> tuple[bool, str]:
    """Return ``(available, reason)`` for POSIX process resource limits.

    Windows and platforms without ``resource.RLIMIT_AS`` / process-group kill
    report unavailable; :func:`run_supervised_call` then refuses pre-run.
    """

    if os.name != "posix":
        return (
            False,
            f"POSIX resource limits are unavailable on os.name={os.name!r}",
        )
    try:
        import resource  # noqa: F401  (stdlib, platform dependent)
    except ImportError as exc:  # pragma: no cover - non-POSIX platforms
        return False, f"resource module is unavailable: {exc}"
    if not hasattr(resource, "RLIMIT_AS"):
        return False, "resource.RLIMIT_AS is unavailable"
    if not hasattr(resource, "setrlimit"):
        return False, "resource.setrlimit is unavailable"
    if not hasattr(os, "killpg"):
        return False, "os.killpg is unavailable"
    return True, "RLIMIT_AS and process-group kill are available"


# ---------------------------------------------------------------------------
# Parent-side validation / helpers
# ---------------------------------------------------------------------------


def _truncate(text: str, limit: int = _ERROR_TEXT_MAX_LENGTH) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _validate_arguments(
    worker_module: object,
    worker_attr: object,
    payload: object,
    wall_seconds: object,
    memory_bytes: object,
    python_executable: object,
    env: object,
    limits_available: object,
    pythonpath: object,
    address_space_limit_bytes: object = None,
) -> tuple[str, str, dict[str, Any], float, int, str, dict[str, str], list[str]]:
    if not isinstance(worker_module, str) or not _MODULE_NAME_RE.fullmatch(
        worker_module
    ):
        raise ValueError("worker_module must be a dotted Python module name")
    if not isinstance(worker_attr, str) or not _ATTR_NAME_RE.fullmatch(worker_attr):
        raise ValueError("worker_attr must be a Python identifier")
    if not isinstance(payload, MappingABC):
        raise ValueError("payload must be a mapping (JSON object)")
    payload_dict = dict(payload)
    try:
        json.dumps(
            payload_dict,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"payload must be strictly JSON-serializable: {exc}") from exc
    if (
        not isinstance(wall_seconds, (int, float))
        or isinstance(wall_seconds, bool)
        or not math.isfinite(float(wall_seconds))
        or float(wall_seconds) <= 0.0
    ):
        raise ValueError("wall_seconds must be a finite positive number")
    if memory_bytes is None and address_space_limit_bytes is None:
        raise ValueError(
            "memory_bytes or address_space_limit_bytes is required "
            "(the RLIMIT_AS address-space cap in bytes)"
        )
    if memory_bytes is not None and (
        not isinstance(memory_bytes, int)
        or isinstance(memory_bytes, bool)
        or memory_bytes <= 0
    ):
        raise ValueError("memory_bytes must be a positive integer")
    if address_space_limit_bytes is not None and (
        not isinstance(address_space_limit_bytes, int)
        or isinstance(address_space_limit_bytes, bool)
        or address_space_limit_bytes <= 0
    ):
        raise ValueError("address_space_limit_bytes must be a positive integer")
    if (
        memory_bytes is not None
        and address_space_limit_bytes is not None
        and memory_bytes != address_space_limit_bytes
    ):
        raise ValueError(
            "memory_bytes and address_space_limit_bytes disagree; pass "
            "address_space_limit_bytes (or the legacy memory_bytes alias)"
        )
    memory_limit = (
        address_space_limit_bytes
        if address_space_limit_bytes is not None
        else memory_bytes
    )
    if python_executable is None:
        executable = sys.executable
    elif isinstance(python_executable, (str, os.PathLike)):
        executable = os.fspath(python_executable)
    else:
        raise ValueError("python_executable must be a path or None")
    if not isinstance(executable, str) or not executable:
        raise ValueError("python_executable must not be empty")
    if env is None:
        child_env = dict(os.environ)
    elif isinstance(env, MappingABC):
        child_env = {}
        for key, value in env.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise ValueError("env keys and values must be strings")
            child_env[key] = value
    else:
        raise ValueError("env must be a mapping or None")
    if limits_available is not None and not isinstance(limits_available, bool):
        raise ValueError("limits_available must be a bool or None")
    paths: list[str] = []
    if pythonpath is not None:
        if isinstance(pythonpath, (str, bytes)) or not isinstance(pythonpath, Sequence):
            raise ValueError("pythonpath must be a sequence of paths")
        for entry in pythonpath:
            if not isinstance(entry, (str, os.PathLike)):
                raise ValueError("pythonpath entries must be paths")
            paths.append(os.fspath(entry))
    return (
        worker_module,
        worker_attr,
        payload_dict,
        float(wall_seconds),
        int(memory_limit),
        executable,
        child_env,
        paths,
    )


def _child_environment(
    base_env: Mapping[str, str],
    pythonpath: Sequence[str],
    supervisor_file: Path,
) -> dict[str, str]:
    env = dict(base_env)
    # Ensure the repository root that contains this module is importable by
    # the child (worker modules may live in the product package).
    repo_root = str(supervisor_file.parents[2])
    parts = [str(p) for p in pythonpath] + [repo_root]
    existing = env.get("PYTHONPATH")
    if existing:
        parts.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(p for p in parts if p)
    return env


def _read_excerpt(path: Path) -> str | None:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(size - _STDERR_EXCERPT_BYTES, 0))
            data = handle.read()
    except OSError:
        return None
    if not data:
        return None
    text = data.decode("utf-8", errors="replace").strip()
    return text or None


def _read_response_file(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.exists():
        return None, "response file is missing"
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, f"response file is unreadable: {exc}"
    if not raw:
        return None, "response file is empty"
    if not raw.strip():
        return None, "response file is blank"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return None, f"response is not valid UTF-8: {exc}"
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"response is not valid JSON: {exc}"
    if not isinstance(document, dict):
        return None, "response JSON is not an object"
    return document, None


def _valid_worker_payload(value: object) -> bool:
    if not isinstance(value, MappingABC) or len(value) == 0:
        return False
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError):
        return False
    return True


def _signal_name(signum: int) -> str:
    try:
        return signal.Signals(signum).name
    except (ValueError, AttributeError):
        return f"SIG{signum}"


def _kill_process_group(proc: subprocess.Popen[bytes]) -> None:
    """Best-effort SIGKILL to the worker's process group (group id == pid)."""

    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
            return
        except ProcessLookupError:
            return
        except OSError:
            pass
    try:
        proc.kill()
    except ProcessLookupError:
        pass
    except OSError:  # pragma: no cover - defensive
        pass


def _spawn_failure(
    exc: OSError,
    started_at: float,
    wall_limit: float,
    memory_limit: int,
    worker_module: str,
    worker_attr: str,
    request_sha256: str,
) -> SupervisedCallResult:
    elapsed = max(time.monotonic() - started_at, 0.0)
    return SupervisedCallResult(
        contract=SUPERVISOR_CONTRACT,
        status=STATUS_CRASHED,
        started=False,
        wall_seconds=elapsed,
        wall_limit_seconds=wall_limit,
        memory_bytes=memory_limit,
        worker_module=worker_module,
        worker_attr=worker_attr,
        error=f"failed to start supervisor child: {exc}",
        error_type=type(exc).__name__,
        request_sha256=request_sha256,
        limits_enforced=None,
        attempts=0,
        retry_allowed=False,
    )


def run_supervised_call(
    worker_module: str,
    worker_attr: str,
    payload: Mapping[str, Any],
    *,
    wall_seconds: float,
    memory_bytes: int | None = None,
    address_space_limit_bytes: int | None = None,
    python_executable: str | os.PathLike[str] | None = None,
    env: Mapping[str, str] | None = None,
    limits_available: bool | None = None,
    pythonpath: Sequence[str | os.PathLike[str]] | None = None,
    import_worker_before_limit: bool = False,
) -> SupervisedCallResult:
    """Run one worker call in a separate, resource-limited process.

    Raises ``ValueError`` only for invalid supervisor arguments.  Every runtime
    outcome (including refusal, spawn failure, timeout, memory excess, crash,
    and malformed output) is returned as a :class:`SupervisedCallResult`.
    Exactly one worker attempt is made; there is no retry path.

    The memory argument is an ``RLIMIT_AS`` *address-space* cap, not a
    resident-set (RSS) measurement.  Supply ``address_space_limit_bytes`` or
    the legacy ``memory_bytes`` alias (exactly one, or both equal).  The
    result's ``peak_rss_bytes`` is always ``None``; this supervisor never
    measures RSS.

    By default the worker module is imported after ``RLIMIT_AS`` is applied,
    so import-time allocations are charged to the limit.  Callers whose
    worker imports large shared-library stacks (for example a package whose
    ``__init__`` imports a framework mapping more than the cap in virtual
    memory) may pass ``import_worker_before_limit=True``: the child then
    imports and resolves the worker callable before applying ``RLIMIT_AS``.
    The limit is still active for the worker call and result serialization,
    and ``limits_enforced`` continues to report ``RLIMIT_AS``.  This is an
    explicit opt-in; the default contract is unchanged.
    """

    if not isinstance(import_worker_before_limit, bool):
        raise ValueError("import_worker_before_limit must be a bool")
    started_at = time.monotonic()
    (
        worker_module,
        worker_attr,
        payload_dict,
        wall_limit,
        memory_limit,
        executable,
        base_env,
        path_list,
    ) = _validate_arguments(
        worker_module,
        worker_attr,
        payload,
        wall_seconds,
        memory_bytes,
        python_executable,
        env,
        limits_available,
        pythonpath,
        address_space_limit_bytes,
    )

    supervisor_file = Path(__file__).resolve()
    request_document = {
        "contract": SUPERVISOR_CONTRACT,
        "worker_module": worker_module,
        "worker_attr": worker_attr,
        "payload": payload_dict,
        "memory_bytes": memory_limit,
        "address_space_limit_bytes": memory_limit,
        "wall_seconds": wall_limit,
        "import_worker_before_limit": import_worker_before_limit,
    }
    request_bytes = json.dumps(
        request_document,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    request_sha256 = hashlib.sha256(request_bytes).hexdigest()

    if limits_available is None:
        available, reason = platform_limits_available()
    else:
        available = limits_available
        reason = (
            "limits_available injected as True"
            if available
            else "limits_available injected as False"
        )
    if not available:
        return SupervisedCallResult(
            contract=SUPERVISOR_CONTRACT,
            status=STATUS_LIMITS_UNAVAILABLE,
            started=False,
            wall_seconds=0.0,
            wall_limit_seconds=wall_limit,
            memory_bytes=memory_limit,
            worker_module=worker_module,
            worker_attr=worker_attr,
            error=(f"refused before start: resource limits unavailable ({reason})"),
            request_sha256=request_sha256,
            limits_enforced=None,
            attempts=0,
            retry_allowed=False,
        )

    with tempfile.TemporaryDirectory(prefix="r7-scorer-supervisor-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        request_path = tmp_path / "request.json"
        response_path = tmp_path / "response.json"
        stdout_path = tmp_path / "stdout.log"
        stderr_path = tmp_path / "stderr.log"
        request_path.write_bytes(request_bytes)

        child_env = _child_environment(base_env, path_list, supervisor_file)
        command = [
            executable,
            "-c",
            _CHILD_BOOTSTRAP,
            str(supervisor_file),
            str(request_path),
            str(response_path),
        ]

        proc: subprocess.Popen[bytes]
        try:
            stdout_handle = stdout_path.open("wb")
        except OSError as exc:
            return _spawn_failure(
                exc,
                started_at,
                wall_limit,
                memory_limit,
                worker_module,
                worker_attr,
                request_sha256,
            )
        try:
            stderr_handle = stderr_path.open("wb")
        except OSError as exc:
            stdout_handle.close()
            return _spawn_failure(
                exc,
                started_at,
                wall_limit,
                memory_limit,
                worker_module,
                worker_attr,
                request_sha256,
            )
        try:
            proc = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=stdout_handle,
                stderr=stderr_handle,
                env=child_env,
                start_new_session=(os.name == "posix"),
                shell=False,
            )
        except OSError as exc:
            return _spawn_failure(
                exc,
                started_at,
                wall_limit,
                memory_limit,
                worker_module,
                worker_attr,
                request_sha256,
            )
        finally:
            stdout_handle.close()
            stderr_handle.close()

        worker_pid = proc.pid
        timed_out = False
        exit_code: int | None
        try:
            try:
                exit_code = proc.wait(timeout=wall_limit)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_process_group(proc)
                try:
                    exit_code = proc.wait(timeout=_KILL_WAIT_SECONDS)
                except subprocess.TimeoutExpired:
                    exit_code = None
            except BaseException:
                _kill_process_group(proc)
                try:
                    proc.wait(timeout=_KILL_WAIT_SECONDS)
                except subprocess.TimeoutExpired:
                    pass
                raise
        finally:
            # Remove any descendants the worker left in its group.
            _kill_process_group(proc)

        elapsed = max(time.monotonic() - started_at, 0.0)
        stderr_excerpt = _read_excerpt(stderr_path)
        response_doc, response_problem = _read_response_file(response_path)
        signal_number = -exit_code if exit_code is not None and exit_code < 0 else None

        common: dict[str, Any] = {
            "contract": SUPERVISOR_CONTRACT,
            "started": True,
            "wall_seconds": elapsed,
            "wall_limit_seconds": wall_limit,
            "memory_bytes": memory_limit,
            "worker_module": worker_module,
            "worker_attr": worker_attr,
            "worker_pid": worker_pid,
            "exit_code": exit_code,
            "signal": signal_number,
            "signal_name": (
                _signal_name(signal_number) if signal_number is not None else None
            ),
            "stderr_excerpt": stderr_excerpt,
            "request_sha256": request_sha256,
            "limits_enforced": "RLIMIT_AS",
            "attempts": 1,
            "retry_allowed": False,
        }

        def terminal(
            status: str,
            *,
            error: str | None = None,
            error_type: str | None = None,
            payload: Any = None,
            effective_memory_limit_bytes: int | None = None,
            killed: bool = False,
        ) -> SupervisedCallResult:
            return SupervisedCallResult(
                status=status,
                payload=payload,
                error=(_truncate(error) if error is not None else None),
                error_type=error_type,
                effective_memory_limit_bytes=effective_memory_limit_bytes,
                killed=killed,
                **common,
            )

        if timed_out:
            return terminal(
                STATUS_TIMEOUT,
                error=(
                    f"wall limit {wall_limit:.3f}s exceeded; process group "
                    f"killed (pid {worker_pid})"
                ),
                error_type="TimeoutExpired",
                killed=True,
            )

        if response_doc is None:
            # No parseable response: classify from the exit status alone.
            if exit_code in MEMORY_EXIT_CODES:
                return terminal(
                    STATUS_MEMORY_EXCEEDED,
                    error=(
                        f"worker exited with memory-exceeded code {exit_code} "
                        f"without a response ({response_problem})"
                    ),
                    error_type="MemoryError",
                )
            if exit_code == EXIT_LIMITS_UNAVAILABLE:
                return terminal(
                    STATUS_LIMITS_UNAVAILABLE,
                    error=(f"child could not apply RLIMIT_AS ({response_problem})"),
                    error_type="LimitsUnavailable",
                    killed=True,
                )
            if exit_code == EXIT_PROTOCOL_ERROR:
                return terminal(
                    STATUS_PROTOCOL_ERROR,
                    error=(
                        f"worker protocol error without a response ({response_problem})"
                    ),
                    error_type="ProtocolError",
                )
            if exit_code == EXIT_OK:
                return terminal(
                    STATUS_PROTOCOL_ERROR,
                    error=(
                        f"worker exited 0 but produced no response ({response_problem})"
                    ),
                    error_type="MissingOutput",
                )
            if exit_code is None:
                return terminal(
                    STATUS_CRASHED,
                    error=(
                        "worker process did not exit after SIGKILL "
                        f"({response_problem})"
                    ),
                    error_type="UnkillableWorker",
                )
            if exit_code < 0:
                sig = -exit_code
                name = _signal_name(sig)
                if sig in MEMORY_SIGNALS:
                    return terminal(
                        STATUS_MEMORY_EXCEEDED,
                        error=(
                            f"worker killed by signal {name} without a "
                            "response (memory-limit policy)"
                        ),
                        error_type=name,
                    )
                return terminal(
                    STATUS_CRASHED,
                    error=f"worker killed by signal {name}",
                    error_type=name,
                )
            return terminal(
                STATUS_CRASHED,
                error=(f"worker exited with code {exit_code} without a response"),
                error_type="WorkerExit",
            )

        if response_doc.get("contract") != CHILD_RESPONSE_CONTRACT:
            return terminal(
                STATUS_PROTOCOL_ERROR,
                error="response contract mismatch or missing",
                error_type="ProtocolError",
            )
        effective = response_doc.get("effective_memory_limit_bytes")
        if not isinstance(effective, int) or isinstance(effective, bool):
            effective = None
        child_status = response_doc.get("status")
        child_error = response_doc.get("error")
        if not isinstance(child_error, str):
            child_error = None

        if child_status == STATUS_OK:
            result_payload = response_doc.get("result")
            if exit_code != EXIT_OK:
                return terminal(
                    STATUS_PROTOCOL_ERROR,
                    error=(f"child reported ok but exited with code {exit_code}"),
                    error_type="ProtocolError",
                    effective_memory_limit_bytes=effective,
                )
            if not _valid_worker_payload(result_payload):
                return terminal(
                    STATUS_PROTOCOL_ERROR,
                    error=(
                        "response payload is null, empty, not an object, "
                        "or not strict JSON"
                    ),
                    error_type="ProtocolError",
                    effective_memory_limit_bytes=effective,
                )
            return terminal(
                STATUS_OK,
                payload=result_payload,
                effective_memory_limit_bytes=effective,
            )
        if child_status == STATUS_MEMORY_EXCEEDED:
            return terminal(
                STATUS_MEMORY_EXCEEDED,
                error=child_error or "worker hit RLIMIT_AS",
                error_type="MemoryError",
                effective_memory_limit_bytes=effective,
            )
        if child_status == STATUS_LIMITS_UNAVAILABLE:
            return terminal(
                STATUS_LIMITS_UNAVAILABLE,
                error=child_error or "child could not apply RLIMIT_AS",
                error_type="LimitsUnavailable",
                effective_memory_limit_bytes=effective,
                killed=True,
            )
        if child_status == STATUS_PROTOCOL_ERROR:
            return terminal(
                STATUS_PROTOCOL_ERROR,
                error=child_error or "worker protocol error",
                error_type="ProtocolError",
                effective_memory_limit_bytes=effective,
            )
        if child_status == "worker_exception":
            child_type = response_doc.get("error_type")
            if not isinstance(child_type, str):
                child_type = "WorkerException"
            return terminal(
                STATUS_CRASHED,
                error=child_error or "worker raised an exception",
                error_type=child_type,
                effective_memory_limit_bytes=effective,
            )
        return terminal(
            STATUS_PROTOCOL_ERROR,
            error=f"unknown child status {child_status!r}",
            error_type="ProtocolError",
            effective_memory_limit_bytes=effective,
        )


# ---------------------------------------------------------------------------
# Child process implementation (executed in the worker process)
# ---------------------------------------------------------------------------


class _ChildProtocolError(Exception):
    """Internal child-side protocol violation marker."""


def _write_child_response_text(response_path: Path, text: str) -> bool:
    tmp_path = response_path.with_name(f".{response_path.name}.{os.getpid()}.tmp")
    try:
        tmp_path.write_text(text, encoding="utf-8")
        os.replace(tmp_path, response_path)
        return True
    except OSError:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        return False


def _write_child_response(
    response_path: Path,
    document: Mapping[str, Any],
    *,
    under_memory_limit: bool = False,
) -> bool:
    try:
        text = json.dumps(document, allow_nan=False)
    except (TypeError, ValueError) as exc:
        if under_memory_limit:
            raise
        text = json.dumps(
            {
                "contract": CHILD_RESPONSE_CONTRACT,
                "status": STATUS_PROTOCOL_ERROR,
                "error": f"cannot serialize child response: {exc}",
            }
        )
    return _write_child_response_text(response_path, text)


def _child_main(argv: Sequence[str]) -> int:
    if len(argv) != 2:
        return EXIT_PROTOCOL_ERROR
    request_path = Path(argv[0])
    response_path = Path(argv[1])

    def fail(status: str, error: str, code: int, **extra: Any) -> int:
        document: dict[str, Any] = {
            "contract": CHILD_RESPONSE_CONTRACT,
            "status": status,
            "error": _truncate(error),
        }
        document.update(extra)
        _write_child_response(response_path, document)
        return code

    try:
        request_text = request_path.read_text(encoding="utf-8")
        request = json.loads(request_text)
    except Exception as exc:  # noqa: BLE001 - fail closed as protocol error
        return fail(
            STATUS_PROTOCOL_ERROR,
            f"cannot read request: {exc!r}",
            EXIT_PROTOCOL_ERROR,
        )
    if not isinstance(request, dict):
        return fail(
            STATUS_PROTOCOL_ERROR,
            "request JSON is not an object",
            EXIT_PROTOCOL_ERROR,
        )
    worker_module = request.get("worker_module")
    worker_attr = request.get("worker_attr")
    payload = request.get("payload")
    memory_bytes = request.get("memory_bytes")
    import_before_limit = request.get("import_worker_before_limit", False)
    if (
        not isinstance(worker_module, str)
        or not isinstance(worker_attr, str)
        or not isinstance(payload, dict)
        or not isinstance(memory_bytes, int)
        or isinstance(memory_bytes, bool)
        or memory_bytes <= 0
        or not isinstance(import_before_limit, bool)
    ):
        return fail(
            STATUS_PROTOCOL_ERROR,
            "request is missing required fields",
            EXIT_PROTOCOL_ERROR,
        )

    try:
        import resource
    except ImportError as exc:
        return fail(
            STATUS_LIMITS_UNAVAILABLE,
            f"resource module unavailable in child: {exc}",
            EXIT_LIMITS_UNAVAILABLE,
        )
    if not hasattr(resource, "RLIMIT_AS"):
        return fail(
            STATUS_LIMITS_UNAVAILABLE,
            "RLIMIT_AS unavailable in child",
            EXIT_LIMITS_UNAVAILABLE,
        )

    original_soft, original_hard = resource.getrlimit(resource.RLIMIT_AS)
    effective = memory_bytes
    if original_hard != resource.RLIM_INFINITY:
        effective = min(memory_bytes, original_hard)
    if effective <= 0:
        return fail(
            STATUS_LIMITS_UNAVAILABLE,
            "computed RLIMIT_AS limit is not positive",
            EXIT_LIMITS_UNAVAILABLE,
        )

    def restore_limit() -> None:
        try:
            resource.setrlimit(resource.RLIMIT_AS, (original_soft, original_hard))
        except (ValueError, OSError):  # pragma: no cover - defensive
            pass

    def resolve_worker() -> Any:
        module = importlib.import_module(worker_module)
        worker = getattr(module, worker_attr)
        if not callable(worker):
            raise _ChildProtocolError(
                f"worker attribute {worker_attr!r} is not callable"
            )
        return worker

    worker: Any = None
    if import_before_limit:
        # Explicit opt-in for workers whose normal import already exceeds
        # the RLIMIT_AS cap in virtual mappings (large shared libraries).
        try:
            worker = resolve_worker()
        except MemoryError as exc:
            return fail(
                STATUS_MEMORY_EXCEEDED,
                f"MemoryError while loading worker before limit: {exc}",
                EXIT_MEMORY_EXCEEDED,
                effective_memory_limit_bytes=effective,
            )
        except _ChildProtocolError as exc:
            return fail(
                STATUS_PROTOCOL_ERROR,
                str(exc),
                EXIT_PROTOCOL_ERROR,
                effective_memory_limit_bytes=effective,
            )
        except Exception as exc:  # noqa: BLE001 - import/attribute failure
            return fail(
                STATUS_PROTOCOL_ERROR,
                f"cannot resolve worker {worker_module}:{worker_attr}: "
                f"{type(exc).__name__}: {exc}",
                EXIT_PROTOCOL_ERROR,
                effective_memory_limit_bytes=effective,
            )

    try:
        resource.setrlimit(resource.RLIMIT_AS, (effective, original_hard))
    except (ValueError, OSError) as exc:
        return fail(
            STATUS_LIMITS_UNAVAILABLE,
            f"cannot apply RLIMIT_AS: {exc}",
            EXIT_LIMITS_UNAVAILABLE,
        )

    # The memory limit is active for the worker call (and, by default, for
    # the worker module import as well).
    if not import_before_limit:
        try:
            worker = resolve_worker()
        except MemoryError as exc:
            restore_limit()
            return fail(
                STATUS_MEMORY_EXCEEDED,
                f"MemoryError while loading worker: {exc}",
                EXIT_MEMORY_EXCEEDED,
                effective_memory_limit_bytes=effective,
            )
        except _ChildProtocolError as exc:
            restore_limit()
            return fail(
                STATUS_PROTOCOL_ERROR,
                str(exc),
                EXIT_PROTOCOL_ERROR,
                effective_memory_limit_bytes=effective,
            )
        except Exception as exc:  # noqa: BLE001 - import/attribute failure
            restore_limit()
            return fail(
                STATUS_PROTOCOL_ERROR,
                f"cannot resolve worker {worker_module}:{worker_attr}: "
                f"{type(exc).__name__}: {exc}",
                EXIT_PROTOCOL_ERROR,
                effective_memory_limit_bytes=effective,
            )

    try:
        result = worker(payload)
    except MemoryError as exc:
        restore_limit()
        return fail(
            STATUS_MEMORY_EXCEEDED,
            f"MemoryError in worker: {exc}",
            EXIT_MEMORY_EXCEEDED,
            effective_memory_limit_bytes=effective,
        )
    except Exception as exc:  # noqa: BLE001 - report any worker exception
        error_text = f"{type(exc).__name__}: {exc}"
        error_type = type(exc).__name__
        restore_limit()
        return fail(
            "worker_exception",
            error_text,
            EXIT_WORKER_EXCEPTION,
            error_type=error_type,
            effective_memory_limit_bytes=effective,
        )
    # SystemExit / KeyboardInterrupt intentionally propagate here: the child
    # exits without a response and the parent classifies by exit code/signal.

    try:
        if result is None:
            raise _ChildProtocolError(
                "worker returned None (null output is a protocol error)"
            )
        if not isinstance(result, MappingABC):
            raise _ChildProtocolError(
                f"worker returned {type(result).__name__}, expected a JSON object"
            )
        if len(result) == 0:
            raise _ChildProtocolError("worker returned an empty object")
        result_text = json.dumps(result, allow_nan=False)
        response_text = json.dumps(
            {
                "contract": CHILD_RESPONSE_CONTRACT,
                "status": STATUS_OK,
                "result": result,
                "effective_memory_limit_bytes": effective,
            },
            allow_nan=False,
        )
    except MemoryError as exc:
        restore_limit()
        return fail(
            STATUS_MEMORY_EXCEEDED,
            f"MemoryError while serializing worker result: {exc}",
            EXIT_MEMORY_EXCEEDED,
            effective_memory_limit_bytes=effective,
        )
    except _ChildProtocolError as exc:
        restore_limit()
        return fail(
            STATUS_PROTOCOL_ERROR,
            str(exc),
            EXIT_PROTOCOL_ERROR,
            effective_memory_limit_bytes=effective,
        )
    except (TypeError, ValueError) as exc:
        restore_limit()
        return fail(
            STATUS_PROTOCOL_ERROR,
            f"worker result is not strict JSON: {type(exc).__name__}: {exc}",
            EXIT_PROTOCOL_ERROR,
            effective_memory_limit_bytes=effective,
        )

    restore_limit()
    if not _write_child_response_text(response_path, response_text):
        return EXIT_PROTOCOL_ERROR
    # Keep `result_text` referenced so the strict check is not optimized away.
    _ = result_text
    return EXIT_OK
