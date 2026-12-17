"""Isolated, allowlisted pickle loader for external posed candidates (preparation).

Real CASF deserialization is NOT approved.  This module implements the isolation and
resource controls that ``docs/r7/R7-1A-INPUT-VALIDATION-REQUEST.md`` expects:

- a separate interpreter (``-I -s``), never the parent process;
- bytes are read by the parent, hashed there, and passed to the child over stdin —
  the child never re-opens the path, so consumed bytes == frozen SHA;
- ``RLIMIT_AS`` (2 GiB), ``RLIMIT_CPU`` (120 s), ``RLIMIT_NOFILE`` (64);
- policy guards inside the child: no outbound sockets, no write-mode ``open``;
- a restricted unpickler with a narrow allowlist (builtins containers by default;
  RDKit names must be added explicitly after a runtime audit — see
  ``tools/r7/audit_loader_runtime.py``).

The guards are in-process policy, not a kernel sandbox; mount/network namespaces are
out of scope for the synthetic stage and are stated as a limitation in the request.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

from .loader_identity import (
    DEFAULT_INSPECTOR_PATH,
    LoaderIdentityError,
    assert_pinned,
    assert_runtime_matches,
    verify_default_identity,
)

DEFAULT_MAX_BYTES = 16 * 1024 * 1024
DEFAULT_TIMEOUT_S = 30.0
DEFAULT_MEMORY_BYTES = 2 * 1024 * 1024 * 1024
DEFAULT_CPU_SECONDS = 120
DEFAULT_NOFILE = 64
DEFAULT_ALLOWED = {
    "builtins": (
        "dict",
        "list",
        "tuple",
        "set",
        "frozenset",
        "str",
        "bytes",
        "bytearray",
        "int",
        "float",
        "bool",
        "complex",
    )
}


_GUARDS = r"""
import builtins, json, resource, socket, sys

policy = json.loads(sys.argv[1])
for extra in reversed(policy.get("extra_paths") or []):
    if extra not in sys.path:
        sys.path.insert(0, extra)
if policy.get("apply_rlimits", True):
    if policy.get("memory_bytes"):
        resource.setrlimit(resource.RLIMIT_AS, (policy["memory_bytes"],) * 2)
    if policy.get("cpu_seconds"):
        soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
        resource.setrlimit(resource.RLIMIT_CPU, (policy["cpu_seconds"], hard))
if policy.get("block_network", True):
    def _blocked(*args, **kwargs):
        raise PermissionError("network access blocked in isolated loader")
    socket.socket.connect = _blocked
    socket.socket.connect_ex = _blocked
    socket.create_connection = _blocked
if policy.get("block_writes", True):
    _real_open = builtins.open
    def _guarded_open(file, mode="r", *args, **kwargs):
        if any(flag in mode for flag in ("w", "a", "x", "+")):
            raise PermissionError("write access blocked in isolated loader")
        return _real_open(file, mode, *args, **kwargs)
    builtins.open = _guarded_open
"""

_CHILD = r"""
import hashlib, io, json, pickle, sys

policy = json.loads(sys.argv[1])
payload = sys.stdin.buffer.read()
digest = hashlib.sha256(payload).hexdigest()
expected = policy.get("expected_sha256")
if expected is not None and digest != expected:
    raise SystemExit("payload digest does not match the expected frozen SHA256")

class RestrictedUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        allowed = policy.get("allowed") or {}
        if module not in allowed or name not in allowed[module]:
            raise pickle.UnpicklingError("disallowed global %s.%s" % (module, name))
        return super().find_class(module, name)

obj = RestrictedUnpickler(io.BytesIO(payload)).load()
meta = {"type": type(obj).__name__, "payload_sha256": digest}
if isinstance(obj, (dict, list, tuple, set, frozenset, str, bytes, bytearray)):
    meta["len"] = len(obj)
if policy.get("inspect_file"):
    import importlib.util
    inspector_file = policy["inspect_file"]
    spec = importlib.util.spec_from_file_location("_r7_inspector", inspector_file)
    inspector = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(inspector)
    meta["inspector_path"] = str(inspector_file)
    with open(inspector_file, "rb") as handle:
        meta["inspector_sha256"] = hashlib.sha256(handle.read()).hexdigest()
    try:
        meta.update(inspector.inspect_object(obj))
    except TypeError as exc:
        meta["format_mismatch"] = str(exc)
if policy.get("report_runtime"):
    import hashlib, sys
    runtime = {"python_executable": sys.executable, "python_version": sys.version.split()[0]}
    try:
        import rdkit
        runtime["rdkit_file"] = getattr(rdkit, "__file__", None)
        with open(rdkit.__file__, "rb") as handle:
            runtime["rdkit_sha256"] = hashlib.sha256(handle.read()).hexdigest()
        from rdkit.Chem import rdchem as _rdchem
        runtime["rdkit_rdchem_file"] = getattr(_rdchem, "__file__", None)
        with open(_rdchem.__file__, "rb") as handle:
            runtime["rdkit_rdchem_sha256"] = hashlib.sha256(handle.read()).hexdigest()
    except BaseException as exc:
        runtime["error"] = type(exc).__name__ + ": " + str(exc)
    meta["runtime"] = runtime
print(json.dumps(meta))
"""


REAL_INPUT_ALLOWLIST: dict[str, tuple[str, ...]] = {
    "builtins": DEFAULT_ALLOWED["builtins"],
    "rdkit.Chem.rdchem": ("Mol",),
}

BWRAP_BINARY = "bwrap"
_BWRAP_ARGS = (
    "--unshare-net",
    "--die-with-parent",
    "--ro-bind",
    "/",
    "/",
    "--proc",
    "/proc",
    "--dev",
    "/dev",
)
_ISOLATION_CACHE: dict[str, bool] = {}


class IsolatedPickleError(RuntimeError):
    """The isolated loader refused a payload or the child process failed."""


class PayloadDigestMismatchError(IsolatedPickleError):
    """Consumed bytes do not match the expected frozen SHA256."""


class IsolationUnavailableError(IsolatedPickleError):
    """OS-level isolation was requested but cannot be established."""


class PayloadFormatMismatchError(IsolatedPickleError):
    """The payload violates the tuple contract (target-level stop, not a row failure)."""


def os_isolation_available() -> bool:
    """Probe bubblewrap once: network unshared, filesystem read-only."""

    if "available" in _ISOLATION_CACHE:
        return _ISOLATION_CACHE["available"]
    binary = shutil.which(BWRAP_BINARY)
    available = False
    if binary is not None:
        completed = subprocess.run(
            [binary, *_BWRAP_ARGS, sys.executable, "-I", "-s", "-c", "pass"],
            capture_output=True,
            check=False,
            timeout=15,
        )
        available = completed.returncode == 0
    _ISOLATION_CACHE["available"] = available
    return available


def require_os_isolation() -> None:
    if not os_isolation_available():
        raise IsolationUnavailableError(
            "OS-level isolation (bubblewrap) is unavailable; refusing to read inputs"
        )


def probe_os_isolation() -> dict[str, object]:
    """Show what the OS-level sandbox blocks, without unpickling anything."""

    if not os_isolation_available():
        return {"available": False}
    binary = shutil.which(BWRAP_BINARY) or BWRAP_BINARY
    code = (
        "import json, socket\n"
        "out = {}\n"
        "try:\n"
        "    open('/tmp/r7_os_probe', 'w').write('x')\n"
        "    out['write'] = 'allowed'\n"
        "except OSError as exc:\n"
        "    out['write'] = 'denied:' + type(exc).__name__\n"
        "try:\n"
        "    socket.create_connection(('1.1.1.1', 53), timeout=0.2)\n"
        "    out['network'] = 'allowed'\n"
        "except OSError as exc:\n"
        "    out['network'] = 'denied:' + type(exc).__name__\n"
        "print(json.dumps(out))\n"
    )
    completed = subprocess.run(
        [binary, *_BWRAP_ARGS, sys.executable, "-I", "-s", "-c", code],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    return {"available": True, "returncode": completed.returncode, "stdout": completed.stdout.strip()}


@dataclass(frozen=True)
class LoadLimits:
    memory_bytes: int = DEFAULT_MEMORY_BYTES
    cpu_seconds: int = DEFAULT_CPU_SECONDS
    nofile: int = DEFAULT_NOFILE
    timeout_s: float = DEFAULT_TIMEOUT_S


def _run_child(
    script: str,
    *,
    policy: dict[str, object],
    payload: bytes | None,
    limits: LoadLimits,
    isolation: str = "none",
) -> str:
    composed = _GUARDS + "\n" + script
    command = [sys.executable, "-I", "-s", "-c", composed, json.dumps(policy)]
    if isolation == "bwrap":
        command = [shutil.which(BWRAP_BINARY) or BWRAP_BINARY, *_BWRAP_ARGS, *command]

    def _limits() -> None:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds + 30))
        resource.setrlimit(resource.RLIMIT_NOFILE, (limits.nofile, limits.nofile))

    try:
        completed = subprocess.run(
            command,
            input=payload,
            capture_output=True,
            timeout=limits.timeout_s,
            check=False,
            preexec_fn=_limits,
        )
    except subprocess.TimeoutExpired as exc:
        raise IsolatedPickleError("isolated loader timed out") from exc
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", "replace").strip().splitlines()
        raise IsolatedPickleError(detail[-1] if detail else "isolated loader failed")
    return completed.stdout.decode("utf-8", "replace").strip()


def load_pickle_metadata(
    path: str | Path,
    *,
    expected_sha256: str | None = None,
    allowed: dict[str, tuple[str, ...]] | None = None,
    extra_paths: tuple[str, ...] = (),
    limits: LoadLimits | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    inspect_file: str | Path | None = None,
    isolation: str = "none",
    identity: object | None = None,
    report_runtime: bool = False,
) -> dict[str, object]:
    """Load a pickle in an isolated child process and return metadata only."""

    if isolation == "bwrap":
        require_os_isolation()
        assert_pinned(identity if identity is not None else verify_default_identity())  # type: ignore[arg-type]
    payload_path = Path(path)
    if expected_sha256 is None:
        raise IsolatedPickleError("expected_sha256 is required for frozen inputs")
    data = payload_path.read_bytes()
    if not data or len(data) > max_bytes:
        raise IsolatedPickleError("pickle payload size is outside the allowed range")
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected_sha256:
        raise PayloadDigestMismatchError(
            "payload bytes do not match the expected frozen SHA256"
        )
    policy: dict[str, object] = {
        "apply_rlimits": True,
        "memory_bytes": DEFAULT_MEMORY_BYTES,
        "cpu_seconds": DEFAULT_CPU_SECONDS,
        "block_network": True,
        "block_writes": True,
        "allowed": {module: list(names) for module, names in (allowed or DEFAULT_ALLOWED).items()},
        "extra_paths": list(extra_paths),
        "expected_sha256": expected_sha256,
    }
    if inspect_file is not None:
        policy["inspect_file"] = str(inspect_file)
    if report_runtime:
        policy["report_runtime"] = True
    raw = _run_child(
        _CHILD,
        policy=policy,
        payload=data,
        limits=limits or LoadLimits(),
        isolation=isolation,
    )
    try:
        meta = json.loads(raw.splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as exc:
        raise IsolatedPickleError("isolated loader returned malformed metadata") from exc
    format_error = meta.pop("format_mismatch", None)
    if format_error:
        raise PayloadFormatMismatchError(format_error)
    return meta


def probe_import(module: str, *, extra_paths: tuple[str, ...] = ()) -> dict[str, object]:
    """Import a module inside the isolated child and report its identity."""

    code = (
        "import importlib, json, sys\n"
        "mod = importlib.import_module(%r)\n"
        "print(json.dumps({'module': %r, 'version': getattr(mod, '__version__', None), "
        "'file': getattr(mod, '__file__', None)}))\n" % (module, module)
    )
    policy = {
        "apply_rlimits": True,
        "memory_bytes": DEFAULT_MEMORY_BYTES,
        "cpu_seconds": DEFAULT_CPU_SECONDS,
        "block_network": True,
        "block_writes": True,
        "allowed": {},
        "extra_paths": list(extra_paths),
    }
    raw = _run_child(code, policy=policy, payload=None, limits=LoadLimits())
    return json.loads(raw.splitlines()[-1])


def load_frozen_candidate(
    path: str | Path,
    *,
    expected_sha256: str,
    user_site: str,
    limits: LoadLimits | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout_seconds: float | None = None,
) -> dict[str, object]:
    """Real-input entry point: pinned identity, OS isolation, REAL allowlist, inspector."""

    if timeout_seconds is not None:
        base = limits or LoadLimits()
        limits = LoadLimits(
            memory_bytes=base.memory_bytes,
            cpu_seconds=base.cpu_seconds,
            nofile=base.nofile,
            timeout_s=float(timeout_seconds),
        )
    identity = verify_default_identity()
    approved = assert_runtime_matches(user_site)
    meta = load_pickle_metadata(
        path,
        expected_sha256=expected_sha256,
        allowed=REAL_INPUT_ALLOWLIST,
        extra_paths=(user_site,),
        limits=limits,
        max_bytes=max_bytes,
        inspect_file=DEFAULT_INSPECTOR_PATH,
        isolation="bwrap",
        identity=identity,
        report_runtime=True,
    )
    loaded = meta.get("runtime") or {}
    if loaded.get("rdkit_sha256") != approved["rdkit_init_sha256"]:
        raise LoaderIdentityError("child loaded a different rdkit __init__.py than the pinned runtime")
    if loaded.get("rdkit_rdchem_sha256") != approved["rdkit_rdchem_so_sha256"]:
        raise LoaderIdentityError("child loaded a different rdkit native module than the pinned runtime")
    if not str(loaded.get("rdkit_file", "")).startswith(str(Path(user_site).resolve())):
        raise LoaderIdentityError("child imported rdkit outside the approved user_site")
    meta["identity"] = {**identity.as_dict(), **approved}
    return meta


def probe_allocation(n_bytes: int, *, memory_bytes: int) -> dict[str, object]:
    """Try to allocate ``n_bytes`` inside a child capped at ``memory_bytes``."""

    code = (
        "import json\n"
        "try:\n"
        "    buf = bytearray(%d)\n"
        "    print(json.dumps({'allocated': True, 'bytes': len(buf)}))\n"
        "except MemoryError:\n"
        "    print(json.dumps({'allocated': False, 'error': 'MemoryError'}))\n" % n_bytes
    )
    policy = {
        "apply_rlimits": True,
        "memory_bytes": memory_bytes,
        "cpu_seconds": DEFAULT_CPU_SECONDS,
        "block_network": True,
        "block_writes": True,
        "allowed": {},
        "extra_paths": [],
    }
    limits = LoadLimits(memory_bytes=memory_bytes)
    raw = _run_child(code, policy=policy, payload=None, limits=limits)
    return json.loads(raw.splitlines()[-1])


def probe_environment(
    limits: LoadLimits | None = None, *, isolation: str = "none"
) -> dict[str, object]:
    """Run a tiny probe child and report which guards and limits are active."""

    probe = r"""
import builtins, json, resource, socket
out = {"limits": {
    "as": resource.getrlimit(resource.RLIMIT_AS),
    "cpu": resource.getrlimit(resource.RLIMIT_CPU),
    "nofile": resource.getrlimit(resource.RLIMIT_NOFILE),
}}
try:
    socket.create_connection(("127.0.0.1", 9), timeout=0.1)
    out["network"] = "allowed"
except PermissionError:
    out["network"] = "blocked"
except Exception as exc:
    out["network"] = "error:" + type(exc).__name__
try:
    builtins.open("/tmp/r7_probe_write", "w").write("x")
    out["writes"] = "allowed"
except PermissionError:
    out["writes"] = "blocked"
print(json.dumps(out))
"""
    policy = {
        "apply_rlimits": True,
        "memory_bytes": DEFAULT_MEMORY_BYTES,
        "cpu_seconds": DEFAULT_CPU_SECONDS,
        "block_network": True,
        "block_writes": True,
        "allowed": {},
        "extra_paths": [],
    }
    raw = _run_child(
        probe, policy=policy, payload=None, limits=limits or LoadLimits(), isolation=isolation
    )
    return json.loads(raw.splitlines()[-1])


__all__ = [
    "DEFAULT_ALLOWED",
    "DEFAULT_MAX_BYTES",
    "DEFAULT_MEMORY_BYTES",
    "IsolatedPickleError",
    "LoadLimits",
    "PayloadDigestMismatchError",
    "PayloadFormatMismatchError",
    "load_frozen_candidate",
    "load_pickle_metadata",
    "os_isolation_available",
    "probe_os_isolation",
    "require_os_isolation",
    "REAL_INPUT_ALLOWLIST",
    "IsolationUnavailableError",
    "probe_allocation",
    "probe_environment",
    "probe_import",
]
