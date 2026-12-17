"""Independent Wave 6 QA: OS-level scorer resource supervisor fault injection.

Synthetic only.  Every worker is a temporary pure-Python module executed in a
child process; there is no real scorer/native call, no CASF loading, no
molecule operation, no docking, and no minimization.  Timeouts are 0.4-0.8 s
and memory limits are 128-256 MiB so the whole module stays fast.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import scorer_resource_supervisor as supervisor
from betelgeuze_engine_v2.docking.scorer_resource_supervisor import (
    EXIT_MEMORY_EXCEEDED,
    EXIT_PROTOCOL_ERROR,
    STATUS_CRASHED,
    STATUS_LIMITS_UNAVAILABLE,
    STATUS_MEMORY_EXCEEDED,
    STATUS_OK,
    STATUS_PROTOCOL_ERROR,
    STATUS_TIMEOUT,
    SupervisedCallResult,
    run_supervised_call,
)

MIB = 1024 * 1024
DEFAULT_MEMORY = 256 * MIB
WORKER_MODULE = "w6_supervisor_workers"
WORKER_SOURCE = """\
import os
import signal
import subprocess
import sys
import time


def echo(payload):
    return {"echo": payload}


def slow(payload):
    time.sleep(float(payload.get("seconds", 30.0)))
    return {"done": True}


def ignore_sigterm_slow(payload):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(float(payload.get("seconds", 30.0)))
    return {"done": True}


def hog(payload):
    data = bytearray(int(payload.get("bytes", 512 * 1024 * 1024)))
    return {"len": len(data)}


def raise_memoryerror(payload):
    raise MemoryError("synthetic memory exhaustion")


def raise_error(payload):
    raise RuntimeError("boom")


def exit_nonzero(payload):
    raise SystemExit(7)


def exit_zero(payload):
    os._exit(0)


def abort_self(payload):
    os.kill(os.getpid(), signal.SIGABRT)


def kill_self(payload):
    os.kill(os.getpid(), signal.SIGKILL)


def return_none(payload):
    return None


def return_empty(payload):
    return {}


def return_list(payload):
    return [1, 2, 3]


def return_nan(payload):
    return {"score": float("nan")}


def return_inf(payload):
    return {"score": float("inf")}


def return_object(payload):
    return {"bad": object()}


NOT_CALLABLE = 5


def count_and_sleep(payload):
    with open(payload["counter"], "a", encoding="utf-8") as handle:
        handle.write("attempt\\n")
    time.sleep(float(payload.get("seconds", 30.0)))
    return {"done": True}


def count_and_raise(payload):
    with open(payload["counter"], "a", encoding="utf-8") as handle:
        handle.write("attempt\\n")
    raise RuntimeError("terminal")


def spawn_child_and_sleep(payload):
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"]
    )
    with open(payload["pid_file"], "w", encoding="utf-8") as handle:
        handle.write(str(child.pid))
    time.sleep(float(payload.get("seconds", 30.0)))
    return {"done": True}


def noisy_ok(payload):
    sys.stdout.write("stdout noise " * 5000 + "\\n")
    sys.stdout.flush()
    sys.stderr.write("stderr noise " * 5000 + "\\n")
    sys.stderr.flush()
    return {"ok": True}
"""


@pytest.fixture(scope="session")
def worker_path(tmp_path_factory) -> Path:
    directory = tmp_path_factory.mktemp("w6_supervisor_workers")
    (directory / f"{WORKER_MODULE}.py").write_text(WORKER_SOURCE, encoding="utf-8")
    return directory


def _call(
    worker_path: Path,
    attr: str,
    payload: dict | None = None,
    *,
    wall_seconds: float = 3.0,
    memory_bytes: int = DEFAULT_MEMORY,
    **kwargs,
) -> SupervisedCallResult:
    return run_supervised_call(
        WORKER_MODULE,
        attr,
        {} if payload is None else payload,
        wall_seconds=wall_seconds,
        memory_bytes=memory_bytes,
        pythonpath=[str(worker_path)],
        **kwargs,
    )


def _assert_terminal(result: SupervisedCallResult, status: str) -> None:
    assert result.status == status
    assert result.started is True
    assert result.completed is False
    assert result.ok is False
    assert result.terminated is True
    assert result.attempts == 1
    assert result.retry_allowed is False
    assert result.worker_pid is not None and result.worker_pid > 0


def _process_dead_or_zombie(pid: int) -> bool:
    stat = Path(f"/proc/{pid}/stat")
    if not stat.exists():
        return True
    try:
        fields = stat.read_text(encoding="utf-8").rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return True
    return fields and fields[0] == "Z"


# ---------------------------------------------------------------------------
# Happy path / protocol
# ---------------------------------------------------------------------------


def test_echo_call_returns_structured_ok_result(worker_path):
    result = _call(
        worker_path,
        "echo",
        {"candidate_id": "c1", "score_hint": 1.5, "nested": {"a": [1, 2, 3]}},
    )
    assert isinstance(result, SupervisedCallResult)
    assert result.status == STATUS_OK
    assert result.ok is True
    assert result.completed is True
    assert result.started is True
    assert result.terminated is False
    assert result.exit_code == 0
    assert result.returncode == 0
    assert result.signal is None
    assert result.signal_name is None
    assert result.worker_pid is not None and result.worker_pid > 0
    assert result.worker_pid != os.getpid()
    assert result.payload == {
        "echo": {
            "candidate_id": "c1",
            "score_hint": 1.5,
            "nested": {"a": [1, 2, 3]},
        }
    }
    assert result.attempts == 1
    assert result.retry_allowed is False
    assert result.killed is False
    assert result.limits_enforced == "RLIMIT_AS"
    assert 0 < result.effective_memory_limit_bytes <= DEFAULT_MEMORY
    assert result.wall_seconds > 0.0
    assert result.wall_seconds <= result.wall_limit_seconds + 3.0
    assert len(result.request_sha256) == 64
    assert result.error is None
    serialized = result.to_dict()
    assert serialized["status"] == "ok"
    assert serialized["completed"] is True
    assert serialized["retry_allowed"] is False
    assert json.loads(json.dumps(serialized))["payload"] == result.payload


def test_unicode_payload_roundtrip(worker_path):
    payload = {"target": "1gpk", "label": "메탄올 후보", "note": "α→β"}
    result = _call(worker_path, "echo", payload)
    assert result.status == STATUS_OK
    assert result.payload == {"echo": payload}


def test_request_sha256_is_deterministic(worker_path):
    first = _call(worker_path, "echo", {"a": 1}, wall_seconds=2.0)
    second = _call(worker_path, "echo", {"a": 1}, wall_seconds=2.0)
    other = _call(worker_path, "echo", {"a": 2}, wall_seconds=2.0)
    assert first.request_sha256 == second.request_sha256
    assert first.request_sha256 != other.request_sha256


def test_noisy_stdout_and_stderr_do_not_break_protocol(worker_path):
    result = _call(worker_path, "noisy_ok")
    assert result.status == STATUS_OK
    assert result.payload == {"ok": True}
    assert result.stderr_excerpt is not None
    assert len(result.stderr_excerpt) <= 4096


def test_worker_exception_is_crashed_with_error(worker_path):
    result = _call(worker_path, "raise_error")
    _assert_terminal(result, STATUS_CRASHED)
    assert result.exit_code == 1
    assert result.error_type == "RuntimeError"
    assert "boom" in (result.error or "")
    assert result.payload is None


def test_worker_nonzero_exit_is_crashed(worker_path):
    result = _call(worker_path, "exit_nonzero")
    _assert_terminal(result, STATUS_CRASHED)
    assert result.exit_code == 7
    assert "code 7" in (result.error or "")


def test_worker_zero_exit_without_response_is_protocol_error(worker_path):
    result = _call(worker_path, "exit_zero")
    _assert_terminal(result, STATUS_PROTOCOL_ERROR)
    assert result.exit_code == 0
    assert "no response" in (result.error or "")


def test_worker_fatal_signal_is_crashed(worker_path):
    result = _call(worker_path, "abort_self")
    _assert_terminal(result, STATUS_CRASHED)
    assert result.exit_code == -signal.SIGABRT
    assert result.signal == signal.SIGABRT
    assert result.signal_name == "SIGABRT"


def test_sigkill_without_response_is_memory_exceeded_policy(worker_path):
    result = _call(worker_path, "kill_self")
    _assert_terminal(result, STATUS_MEMORY_EXCEEDED)
    assert result.exit_code == -signal.SIGKILL
    assert result.signal == signal.SIGKILL
    assert result.signal_name == "SIGKILL"
    assert "memory-limit policy" in (result.error or "")


# ---------------------------------------------------------------------------
# Protocol violations / null and empty output
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "attr, fragment",
    [
        ("return_none", "None"),
        ("return_empty", "empty"),
        ("return_list", "expected a JSON object"),
        ("return_nan", "strict JSON"),
        ("return_inf", "strict JSON"),
        ("return_object", "strict JSON"),
    ],
)
def test_invalid_worker_payload_is_protocol_error(worker_path, attr, fragment):
    result = _call(worker_path, attr)
    _assert_terminal(result, STATUS_PROTOCOL_ERROR)
    assert result.exit_code == EXIT_PROTOCOL_ERROR
    assert result.payload is None
    assert fragment in (result.error or "")


def test_missing_worker_module_is_protocol_error(worker_path):
    result = run_supervised_call(
        "w6_module_that_does_not_exist",
        "echo",
        {},
        wall_seconds=2.0,
        memory_bytes=DEFAULT_MEMORY,
        pythonpath=[str(worker_path)],
    )
    _assert_terminal(result, STATUS_PROTOCOL_ERROR)
    assert result.exit_code == EXIT_PROTOCOL_ERROR
    assert "cannot resolve worker" in (result.error or "")


def test_missing_worker_attr_is_protocol_error(worker_path):
    result = _call(worker_path, "no_such_attr")
    _assert_terminal(result, STATUS_PROTOCOL_ERROR)
    assert result.exit_code == EXIT_PROTOCOL_ERROR
    assert "no_such_attr" in (result.error or "")


def test_non_callable_worker_attr_is_protocol_error(worker_path):
    result = _call(worker_path, "NOT_CALLABLE")
    _assert_terminal(result, STATUS_PROTOCOL_ERROR)
    assert result.exit_code == EXIT_PROTOCOL_ERROR
    assert "not callable" in (result.error or "")


# ---------------------------------------------------------------------------
# Wall-clock timeout / process-group kill
# ---------------------------------------------------------------------------


def test_long_sleep_worker_is_killed_at_wall_limit(worker_path):
    result = _call(
        worker_path,
        "slow",
        {"seconds": 30.0},
        wall_seconds=0.4,
        memory_bytes=DEFAULT_MEMORY,
    )
    _assert_terminal(result, STATUS_TIMEOUT)
    assert result.killed is True
    assert result.exit_code == -signal.SIGKILL
    assert result.signal == signal.SIGKILL
    assert result.wall_seconds >= 0.4 - 0.01
    assert result.wall_seconds < 5.0
    assert "wall limit" in (result.error or "")


def test_timeout_kills_worker_that_ignores_sigterm(worker_path):
    result = _call(
        worker_path,
        "ignore_sigterm_slow",
        {"seconds": 30.0},
        wall_seconds=0.4,
    )
    _assert_terminal(result, STATUS_TIMEOUT)
    assert result.exit_code == -signal.SIGKILL


def test_timeout_kills_process_group_descendant(worker_path, tmp_path):
    if not Path("/proc").exists():
        pytest.skip("/proc is required to observe descendant processes")
    pid_file = tmp_path / "descendant.pid"
    result = _call(
        worker_path,
        "spawn_child_and_sleep",
        {"pid_file": str(pid_file), "seconds": 30.0},
        wall_seconds=0.6,
    )
    _assert_terminal(result, STATUS_TIMEOUT)
    assert pid_file.exists()
    descendant = int(pid_file.read_text(encoding="utf-8"))
    assert descendant != result.worker_pid
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if _process_dead_or_zombie(descendant):
            break
        time.sleep(0.05)
    else:
        pytest.fail(f"grandchild pid {descendant} survived the process-group kill")


# ---------------------------------------------------------------------------
# Memory limit (RLIMIT_AS)
# ---------------------------------------------------------------------------


def test_memory_hog_is_classified_memory_exceeded(worker_path):
    result = _call(
        worker_path,
        "hog",
        {"bytes": 512 * MIB},
        wall_seconds=5.0,
        memory_bytes=192 * MIB,
    )
    _assert_terminal(result, STATUS_MEMORY_EXCEEDED)
    assert result.exit_code == EXIT_MEMORY_EXCEEDED
    assert result.error_type == "MemoryError"
    assert 0 < result.effective_memory_limit_bytes <= 192 * MIB


def test_worker_raising_memoryerror_is_memory_exceeded(worker_path):
    result = _call(worker_path, "raise_memoryerror")
    _assert_terminal(result, STATUS_MEMORY_EXCEEDED)
    assert result.exit_code == EXIT_MEMORY_EXCEEDED
    assert "synthetic memory exhaustion" in (result.error or "")


def test_memory_limit_is_smaller_than_parent_and_worker_can_succeed_under_it(
    worker_path,
):
    result = _call(
        worker_path,
        "echo",
        {"ok": True},
        memory_bytes=128 * MIB,
    )
    assert result.status == STATUS_OK
    assert 0 < result.effective_memory_limit_bytes <= 128 * MIB


# ---------------------------------------------------------------------------
# No retry
# ---------------------------------------------------------------------------


def test_timeout_does_not_retry_worker(worker_path, tmp_path):
    counter = tmp_path / "attempts.txt"
    result = _call(
        worker_path,
        "count_and_sleep",
        {"counter": str(counter), "seconds": 30.0},
        wall_seconds=0.4,
    )
    _assert_terminal(result, STATUS_TIMEOUT)
    lines = counter.read_text(encoding="utf-8").splitlines()
    assert lines == ["attempt"]


def test_crash_does_not_retry_worker(worker_path, tmp_path):
    counter = tmp_path / "attempts.txt"
    result = _call(
        worker_path,
        "count_and_raise",
        {"counter": str(counter)},
    )
    _assert_terminal(result, STATUS_CRASHED)
    lines = counter.read_text(encoding="utf-8").splitlines()
    assert lines == ["attempt"]


# ---------------------------------------------------------------------------
# Capability refusal
# ---------------------------------------------------------------------------


def test_limits_unavailable_refuses_before_spawn(worker_path, tmp_path):
    counter = tmp_path / "attempts.txt"
    started_at = time.monotonic()
    result = _call(
        worker_path,
        "count_and_sleep",
        {"counter": str(counter), "seconds": 5.0},
        limits_available=False,
    )
    elapsed = time.monotonic() - started_at
    assert result.status == STATUS_LIMITS_UNAVAILABLE
    assert result.started is False
    assert result.completed is False
    assert result.attempts == 0
    assert result.retry_allowed is False
    assert result.worker_pid is None
    assert result.exit_code is None
    assert result.wall_seconds == 0.0
    assert result.wall_limit_seconds == 3.0
    assert result.limits_enforced is None
    assert "injected as False" in (result.error or "")
    assert elapsed < 1.0
    assert not counter.exists()


def test_limits_unavailable_does_not_resolve_worker(worker_path):
    result = run_supervised_call(
        "w6_module_that_does_not_exist",
        "no_such_attr",
        {},
        wall_seconds=2.0,
        memory_bytes=DEFAULT_MEMORY,
        pythonpath=[str(worker_path)],
        limits_available=False,
    )
    assert result.status == STATUS_LIMITS_UNAVAILABLE
    assert result.started is False
    assert result.attempts == 0


def test_platform_capability_true_on_posix():
    if os.name != "posix":
        pytest.skip("POSIX only")
    available, reason = supervisor.platform_limits_available()
    assert available is True
    assert "RLIMIT_AS" in reason


def test_platform_capability_reports_windows_like_unavailable(monkeypatch):
    import types

    monkeypatch.setattr(supervisor, "os", types.SimpleNamespace(name="nt"))
    available, reason = supervisor.platform_limits_available()
    assert available is False
    assert "nt" in reason


# ---------------------------------------------------------------------------
# Argument validation / shell safety / import isolation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"wall_seconds": 0},
        {"wall_seconds": -1},
        {"wall_seconds": float("nan")},
        {"wall_seconds": float("inf")},
        {"wall_seconds": True},
        {"memory_bytes": 0},
        {"memory_bytes": -1},
        {"memory_bytes": 1.5},
        {"memory_bytes": True},
        {"limits_available": "no"},
        {"python_executable": ""},
        {"env": {"X": 1}},
        {"pythonpath": "/tmp"},
    ],
)
def test_invalid_supervisor_arguments_raise_value_error(worker_path, kwargs):
    base = dict(
        wall_seconds=1.0,
        memory_bytes=DEFAULT_MEMORY,
        pythonpath=[str(worker_path)],
    )
    base.update(kwargs)
    with pytest.raises(ValueError):
        run_supervised_call(WORKER_MODULE, "echo", {}, **base)


@pytest.mark.parametrize(
    "module, attr, payload",
    [
        ("bad-module", "echo", {}),
        ("", "echo", {}),
        ("w6_supervisor_workers; rm -rf /", "echo", {}),
        (WORKER_MODULE, "not valid", {}),
        (WORKER_MODULE, "echo", [1, 2, 3]),
        (WORKER_MODULE, "echo", {"x": float("nan")}),
        (WORKER_MODULE, "echo", {"x": object()}),
    ],
)
def test_invalid_worker_spec_or_payload_raises_value_error(
    worker_path, module, attr, payload
):
    with pytest.raises(ValueError):
        run_supervised_call(
            module,
            attr,
            payload,
            wall_seconds=1.0,
            memory_bytes=DEFAULT_MEMORY,
            pythonpath=[str(worker_path)],
        )


def test_payload_shell_metacharacters_are_not_interpreted(worker_path, tmp_path):
    marker = tmp_path / "shell_injection_marker"
    text = (
        f"; touch {marker}; $(touch {marker}) `touch {marker}` "
        f"&& touch {marker} | touch {marker}"
    )
    result = _call(worker_path, "echo", {"note": text})
    assert result.status == STATUS_OK
    assert result.payload == {"echo": {"note": text}}
    assert not marker.exists()


def test_supervisor_module_imports_only_stdlib_without_native_torch_rdkit():
    module_file = Path(supervisor.__file__).resolve()
    probe = (
        "import importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('probe_sup', sys.argv[1])\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "sys.modules[spec.name] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "bad = sorted(\n"
        "    name for name in sys.modules\n"
        "    if name.split('.')[0] in {'torch', 'rdkit'}\n"
        "    or 'betelgeuze_engine' in name\n"
        "    or 'native' in name.split('.')[0].lower()\n"
        ")\n"
        "print('BAD=' + ','.join(bad))\n"
        "raise SystemExit(1 if bad else 0)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", probe, str(module_file)],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=str(Path(__file__).resolve().parents[2]),
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "BAD=\n" in completed.stdout + "\n"
