"""Independent Wave 7 QA: RLIMIT_AS vs RSS accounting in the supervisor.

Synthetic only: temporary pure-Python workers executed in a child process.
No real scorer/native call, no CASF loading, no molecule operation, no
docking, and no minimization.  Limits stay small and timeouts short.

Wave 7 contract under test:

* ``address_space_limit_bytes`` / ``effective_address_space_limit_bytes`` are
  the requested and applied ``RLIMIT_AS`` virtual address-space caps.
* ``memory_bytes`` / ``effective_memory_limit_bytes`` remain accepted as the
  backward-compatible names for the same values.
* ``peak_rss_bytes`` is always ``None`` because this supervisor never measures
  resident set size; the 4 GiB value must never be described as peak RSS.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import scorer_resource_supervisor as supervisor
from betelgeuze_engine_v2.docking.scorer_resource_supervisor import (
    ADDRESS_SPACE_ACCOUNTING_CONTRACT,
    STATUS_CRASHED,
    STATUS_LIMITS_UNAVAILABLE,
    STATUS_MEMORY_EXCEEDED,
    STATUS_OK,
    STATUS_TIMEOUT,
    SupervisedCallResult,
    run_supervised_call,
)

MIB = 1024 * 1024
DEFAULT_ADDRESS_SPACE = 256 * MIB
WORKER_MODULE = "w7_supervisor_workers"
WORKER_SOURCE = """\
import time


def echo(payload):
    return {"echo": payload}


def slow(payload):
    time.sleep(float(payload.get("seconds", 30.0)))
    return {"done": True}


def hog(payload):
    data = bytearray(int(payload.get("bytes", 512 * 1024 * 1024)))
    return {"len": len(data)}


def raise_error(payload):
    raise RuntimeError("boom")
"""


@pytest.fixture(scope="session")
def worker_path(tmp_path_factory) -> Path:
    directory = tmp_path_factory.mktemp("w7_supervisor_workers")
    (directory / f"{WORKER_MODULE}.py").write_text(WORKER_SOURCE, encoding="utf-8")
    return directory


def _call(
    worker_path: Path,
    attr: str,
    payload: dict | None = None,
    *,
    wall_seconds: float = 3.0,
    **kwargs,
) -> SupervisedCallResult:
    return run_supervised_call(
        WORKER_MODULE,
        attr,
        {} if payload is None else payload,
        wall_seconds=wall_seconds,
        pythonpath=[str(worker_path)],
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Argument contract: preferred name vs legacy alias
# ---------------------------------------------------------------------------


def test_address_space_limit_keyword_is_accepted(worker_path):
    result = _call(
        worker_path,
        "echo",
        {"value": 1},
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
    )
    assert result.status == STATUS_OK
    assert result.address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.memory_bytes == DEFAULT_ADDRESS_SPACE
    assert result.memory_limit_kind == "RLIMIT_AS"
    assert result.limits_enforced == "RLIMIT_AS"
    assert result.peak_rss_bytes is None
    assert result.accounting_contract == ADDRESS_SPACE_ACCOUNTING_CONTRACT


def test_legacy_memory_bytes_alias_is_accepted(worker_path):
    result = _call(
        worker_path,
        "echo",
        {"value": 1},
        memory_bytes=DEFAULT_ADDRESS_SPACE,
    )
    assert result.status == STATUS_OK
    assert result.memory_bytes == DEFAULT_ADDRESS_SPACE
    assert result.address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.peak_rss_bytes is None


def test_both_names_accepted_when_equal(worker_path):
    result = _call(
        worker_path,
        "echo",
        {"value": 1},
        memory_bytes=DEFAULT_ADDRESS_SPACE,
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
    )
    assert result.status == STATUS_OK
    assert result.address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.memory_bytes == DEFAULT_ADDRESS_SPACE


def test_both_names_disagree_raise_value_error(worker_path):
    with pytest.raises(ValueError, match="disagree"):
        _call(
            worker_path,
            "echo",
            {},
            memory_bytes=DEFAULT_ADDRESS_SPACE,
            address_space_limit_bytes=DEFAULT_ADDRESS_SPACE + MIB,
        )


def test_neither_memory_name_supplied_raises_value_error(worker_path):
    with pytest.raises(ValueError, match="required"):
        run_supervised_call(
            WORKER_MODULE,
            "echo",
            {},
            wall_seconds=1.0,
            pythonpath=[str(worker_path)],
        )


@pytest.mark.parametrize(
    "value",
    [0, -1, 1.5, True, "268435456"],
)
def test_invalid_address_space_limit_raises_value_error(worker_path, value):
    with pytest.raises(ValueError, match="address_space_limit_bytes"):
        _call(worker_path, "echo", {}, address_space_limit_bytes=value)


def test_legacy_keyword_invalid_message_unchanged(worker_path):
    with pytest.raises(ValueError, match="memory_bytes must be a positive integer"):
        _call(worker_path, "echo", {}, memory_bytes=-5)


def test_request_hash_changes_with_limit_and_is_stable(worker_path):
    first = _call(
        worker_path,
        "echo",
        {"value": 1},
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
    )
    second = _call(
        worker_path,
        "echo",
        {"value": 1},
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
    )
    other = _call(
        worker_path,
        "echo",
        {"value": 1},
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE + MIB,
    )
    assert first.request_sha256 == second.request_sha256
    assert first.request_sha256 != other.request_sha256
    assert len(first.request_sha256) == 64


# ---------------------------------------------------------------------------
# Accounting distinction: RLIMIT_AS cap vs peak RSS
# ---------------------------------------------------------------------------


def test_success_reports_address_space_cap_and_no_rss_measurement(worker_path):
    result = _call(
        worker_path,
        "echo",
        {"value": 1},
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
    )
    assert result.ok
    assert result.memory_limit_kind == "RLIMIT_AS"
    assert result.address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.effective_address_space_limit_bytes is not None
    assert 0 < result.effective_address_space_limit_bytes <= DEFAULT_ADDRESS_SPACE
    # Both alias families describe the same address-space cap.
    assert result.memory_bytes == result.address_space_limit_bytes
    assert (
        result.effective_memory_limit_bytes
        == result.effective_address_space_limit_bytes
    )
    # RSS is never measured or inferred by this supervisor.
    assert result.peak_rss_bytes is None


def test_to_dict_contains_distinct_fields_and_null_rss(worker_path):
    result = _call(
        worker_path,
        "echo",
        {"value": 1},
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
    )
    document = result.to_dict()
    serialized = json.loads(json.dumps(document, allow_nan=False))
    assert serialized["address_space_limit_bytes"] == DEFAULT_ADDRESS_SPACE
    assert serialized["memory_bytes"] == DEFAULT_ADDRESS_SPACE
    assert serialized["memory_limit_kind"] == "RLIMIT_AS"
    assert serialized["peak_rss_bytes"] is None
    assert serialized["accounting_contract"] == ADDRESS_SPACE_ACCOUNTING_CONTRACT
    assert (
        serialized["effective_address_space_limit_bytes"]
        == serialized["effective_memory_limit_bytes"]
    )
    # Mapping-style access exposes the same additive keys.
    assert result["address_space_limit_bytes"] == DEFAULT_ADDRESS_SPACE
    assert result.get("peak_rss_bytes", "missing") is None
    assert "address_space_limit_bytes" in result
    assert "peak_rss_bytes" in result


def test_timeout_still_reported_with_limit_accounting(worker_path):
    result = _call(
        worker_path,
        "slow",
        {"seconds": 10.0},
        wall_seconds=0.4,
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
    )
    assert result.status == STATUS_TIMEOUT
    assert result.started is True
    assert result.killed is True
    assert result.attempts == 1
    assert result.retry_allowed is False
    assert result.address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.memory_limit_kind == "RLIMIT_AS"
    assert result.peak_rss_bytes is None
    assert result.error is not None and "wall limit" in result.error


def test_memory_exceeded_still_enforced_and_not_labeled_rss(worker_path):
    result = _call(
        worker_path,
        "hog",
        {"bytes": 512 * MIB},
        wall_seconds=5.0,
        address_space_limit_bytes=128 * MIB,
    )
    assert result.status == STATUS_MEMORY_EXCEEDED
    assert result.started is True
    assert result.attempts == 1
    assert result.retry_allowed is False
    assert result.address_space_limit_bytes == 128 * MIB
    assert result.memory_limit_kind == "RLIMIT_AS"
    assert result.limits_enforced == "RLIMIT_AS"
    assert result.peak_rss_bytes is None
    assert result.effective_address_space_limit_bytes is not None
    assert 0 < result.effective_address_space_limit_bytes <= 128 * MIB
    assert result.error is not None
    assert "peak RSS" not in result.error
    assert "peak_rss" not in result.error


def test_crash_still_reported_with_limit_accounting(worker_path):
    result = _call(
        worker_path,
        "raise_error",
        {},
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
    )
    assert result.status == STATUS_CRASHED
    assert result.started is True
    assert result.attempts == 1
    assert result.address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.memory_limit_kind == "RLIMIT_AS"
    assert result.peak_rss_bytes is None


def test_limits_unavailable_pre_run_reports_no_effective_limit(worker_path):
    result = _call(
        worker_path,
        "echo",
        {},
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
        limits_available=False,
    )
    assert result.status == STATUS_LIMITS_UNAVAILABLE
    assert result.started is False
    assert result.attempts == 0
    assert result.address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.effective_address_space_limit_bytes is None
    assert result.memory_limit_kind is None
    assert result.limits_enforced is None
    assert result.peak_rss_bytes is None


def test_spawn_failure_reports_requested_limit_but_no_effective_limit(worker_path):
    result = _call(
        worker_path,
        "echo",
        {},
        address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
        python_executable="/nonexistent/r7-python-interpreter",
    )
    assert result.status == STATUS_CRASHED
    assert result.started is False
    assert result.attempts == 0
    assert result.address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.effective_address_space_limit_bytes is None
    assert result.memory_limit_kind is None
    assert result.peak_rss_bytes is None


# ---------------------------------------------------------------------------
# Dataclass invariants and documentation semantics
# ---------------------------------------------------------------------------


def test_result_dataclass_rejects_claimed_peak_rss():
    with pytest.raises(ValueError, match="peak_rss_bytes must stay None"):
        SupervisedCallResult(
            contract=supervisor.SUPERVISOR_CONTRACT,
            status=STATUS_CRASHED,
            started=False,
            wall_seconds=0.0,
            wall_limit_seconds=1.0,
            memory_bytes=DEFAULT_ADDRESS_SPACE,
            worker_module=WORKER_MODULE,
            worker_attr="echo",
            attempts=0,
            peak_rss_bytes=1024,
        )


def test_result_dataclass_rejects_mismatched_address_space_alias():
    with pytest.raises(ValueError, match="address_space_limit_bytes"):
        SupervisedCallResult(
            contract=supervisor.SUPERVISOR_CONTRACT,
            status=STATUS_CRASHED,
            started=False,
            wall_seconds=0.0,
            wall_limit_seconds=1.0,
            memory_bytes=DEFAULT_ADDRESS_SPACE,
            worker_module=WORKER_MODULE,
            worker_attr="echo",
            attempts=0,
            address_space_limit_bytes=DEFAULT_ADDRESS_SPACE + MIB,
        )


def test_result_dataclass_autofills_address_space_fields():
    result = SupervisedCallResult(
        contract=supervisor.SUPERVISOR_CONTRACT,
        status=STATUS_CRASHED,
        started=False,
        wall_seconds=0.0,
        wall_limit_seconds=1.0,
        memory_bytes=DEFAULT_ADDRESS_SPACE,
        worker_module=WORKER_MODULE,
        worker_attr="echo",
        attempts=0,
        effective_memory_limit_bytes=DEFAULT_ADDRESS_SPACE,
        limits_enforced="RLIMIT_AS",
    )
    assert result.address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.effective_address_space_limit_bytes == DEFAULT_ADDRESS_SPACE
    assert result.memory_limit_kind == "RLIMIT_AS"
    assert result.peak_rss_bytes is None


def test_module_documentation_distinguishes_rlimit_as_from_rss():
    docstring = supervisor.__doc__ or ""
    normalized = " ".join(docstring.split())
    assert "RLIMIT_AS" in normalized
    assert "not RSS" in normalized
    assert "address-space limit" in normalized
    assert "not a measured or capped resident set size (RSS)" in normalized
    assert "this supervisor does not measure resident memory" in normalized
    # The module must not advertise the cap as a measured peak RSS value.
    assert "peak RSS 4 GiB" not in normalized
    assert "peak RSS = 4 GiB" not in normalized
    assert "peak RSS of 4 GiB" not in normalized


def test_peak_rss_never_filled_by_any_status(worker_path):
    outcomes = [
        _call(
            worker_path,
            "echo",
            {},
            address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
        ),
        _call(
            worker_path,
            "slow",
            {"seconds": 10.0},
            wall_seconds=0.3,
            address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
        ),
        _call(
            worker_path,
            "hog",
            {"bytes": 512 * MIB},
            wall_seconds=5.0,
            address_space_limit_bytes=128 * MIB,
        ),
        _call(
            worker_path,
            "raise_error",
            {},
            address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
        ),
        _call(
            worker_path,
            "echo",
            {},
            address_space_limit_bytes=DEFAULT_ADDRESS_SPACE,
            limits_available=False,
        ),
    ]
    assert {outcome.status for outcome in outcomes} == {
        STATUS_OK,
        STATUS_TIMEOUT,
        STATUS_MEMORY_EXCEEDED,
        STATUS_CRASHED,
        STATUS_LIMITS_UNAVAILABLE,
    }
    for outcome in outcomes:
        assert outcome.peak_rss_bytes is None
        assert outcome.to_dict()["peak_rss_bytes"] is None
        # memory_bytes remains the legacy alias of the address-space cap.
        assert outcome.memory_bytes == outcome.address_space_limit_bytes
