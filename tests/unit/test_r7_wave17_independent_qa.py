"""Independent Wave 17 Agent C QA for approval binding-store and P0-2/P0-3 holes.

This module is an independent, read-only audit harness.  Every request,
approval, ledger root, binding store, scorer, counter, monitor, and payload is
synthetic Python data created under ``tmp_path``.  No native extension, real
scorer, CASF input, docking, molecular computation, or external process is
executed.

The tests express the required Wave 17 policy:

* real execution (``scorer_factory=None``) must be bound to a production
  binding-store identity, and the root/kind/env/store must still agree at
  verification time before any ledger, monitor, factory, or scorer side effect;
* test-double/production-seam factories keep their reviewed compatibility path;
* final and partial results must be verified before publish;
* every normal and partial termination path takes a fresh evaluator counter
  snapshot and fails explicitly when the counter cannot be read.

There are no xfail/skip markers.  Failures against the current source are
retained as defect evidence.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any, Mapping

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry_module
from betelgeuze_engine_v2.docking import external_scoring_runner as runner_module
from betelgeuze_engine_v2.docking.external_real_scorer_adapter import SCORER_KIND_REAL
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ResourceSnapshot,
    ScoreResult,
    Sf1ContextError,
    Sf1EntryError,
    Sf1ExecutionApproval,
    Sf1ResourceLimitError,
    Sf1ScoringRunResult,
    entry_module_source_sha256,
    run_approved_sf1_scoring,
    verify_execution_approval,
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    prepare_candidate_scoring_inputs,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_BINDING_STORE_KIND_MISMATCH,
    APPROVAL_BINDING_STORE_MISSING,
    APPROVAL_BINDING_STORE_MISMATCH,
    APPROVAL_LEDGER_MISMATCH,
    APPROVAL_LEDGER_ROOT_REQUIRED,
    APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
    SF1C_APPROVAL_LEDGER_BINDING_ENV,
    PersistentScoringCallLedger,
    approval_binding_store_directory,
    approval_binding_store_kind,
    approval_ledger_root_sha256,
    verify_approval_binding_store_identity,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_request,
    make_run_approval,
    mock_scorer,
)


class _EscalatingMonitor:
    """Synthetic monitor that reaches the wall limit after N snapshots."""

    def __init__(self, *, limit_after_snapshots: int = 4) -> None:
        self._limit_after = limit_after_snapshots
        self.snapshot_calls = 0
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        self.started += 1

    def snapshot(self) -> ResourceSnapshot:
        self.snapshot_calls += 1
        wall = 300.001 if self.snapshot_calls >= self._limit_after else 0.0
        return ResourceSnapshot(wall_seconds=wall, rss_bytes=1024)

    def stop(self) -> None:
        self.stopped += 1


class _ProductionHarness:
    """Synthetic production-seam scorer returning verifier-consistent rows."""

    def __init__(self, request, prepared) -> None:
        self.request = request
        self.prepared = prepared
        self.pin = prepared.scorer_pin
        self.receipt_sha = self.pin.backend_receipt.receipt_sha256
        self.candidates = {
            candidate.candidate_id: candidate
            for candidate in prepare_candidate_scoring_inputs(
                request.candidates, prepared
            )
        }
        self.real_calls = 0
        self.counter_value = 100

        def factory(req):
            return self.score

        factory.is_production_seam = True
        self.factory = factory

    def counter(self) -> int:
        return self.counter_value

    def score(self, pose, context):
        candidate = self.candidates[pose.candidate_id]
        self.real_calls += 1
        self.counter_value += 1
        value = 1.0 + self.real_calls
        terms = {
            "proposal_fingerprint_sha256": candidate.proposal_fingerprint_sha256,
            "context_fingerprint_sha256": candidate.context_fingerprint_sha256,
            "config_fingerprint_sha256": self.pin.scorer_config_sha256,
            "backend_receipt_sha256": self.receipt_sha,
            "total_score": value,
        }
        return ScoreResult(
            score=value,
            scoring_terms=terms,
            proposal_fingerprint_sha256=candidate.proposal_fingerprint_sha256,
            context_fingerprint_sha256=candidate.context_fingerprint_sha256,
            config_fingerprint_sha256=self.pin.scorer_config_sha256,
            config_fingerprint_source="synthetic",
            backend_receipt={"receipt_sha256": self.receipt_sha},
            backend_receipt_sha256=self.receipt_sha,
            scorer_kind=SCORER_KIND_REAL,
            native_called=True,
            scorer_context_fingerprint_sha256=(
                self.pin.scorer_context_fingerprint_sha256
            ),
        )


class _StrictProbe:
    """Records side effects that a real-execution rejection must not cause."""

    def __init__(self) -> None:
        self.monitor = FakeResourceMonitor()
        self.factory_requests: list[Any] = []
        self.counter_calls = 0

        def factory(req):
            self.factory_requests.append(req)
            raise AssertionError(
                "production scorer factory must not be reached before binding checks"
            )

        factory.is_production_seam = True
        self.factory = factory

    def counter(self) -> int:
        self.counter_calls += 1
        return 104


@pytest.fixture(autouse=True)
def _isolate_environment(monkeypatch, tmp_path):
    """Keep every binding registry/state path inside this test's tmp_path."""

    monkeypatch.setenv(
        SF1C_APPROVAL_LEDGER_BINDING_ENV,
        str(tmp_path / "binding-store-autouse"),
    )
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state-autouse"))
    monkeypatch.setenv("HOME", str(tmp_path / "home-autouse"))


def _set_temp_boundary(monkeypatch, path: Path) -> None:
    """Replace ``tempfile.gettempdir`` for store-kind classification."""

    path.mkdir(parents=True, exist_ok=True)
    real_tempfile = tempfile

    class _TempProxy:
        def __getattr__(self, name):
            return getattr(real_tempfile, name)

        def gettempdir(self):
            return str(path)

    monkeypatch.setattr(runner_module, "tempfile", _TempProxy())


def _production_boundary(monkeypatch, tmp_path: Path) -> Path:
    """Make ledger roots under tmp_path classify as production stores."""

    _set_temp_boundary(monkeypatch, tmp_path / "unrelated-temp-root")
    return tmp_path / "ledger-production"


def _approval(
    request,
    prepared,
    *,
    ledger_root: Path | None = None,
    require_production_binding: bool = False,
    approval_id: str = "wave17-sf1-approval",
) -> Sf1ExecutionApproval:
    return Sf1ExecutionApproval.create(
        make_run_approval(request, prepared, approval_id=approval_id),
        selection_sha256=request.selection_sha256,
        selection_candidate_ids=request.selection_candidate_ids,
        code_sha256=entry_module_source_sha256(),
        scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
        ledger_root=ledger_root,
        require_production_binding=require_production_binding,
    )


def _attempt_strict(
    monkeypatch,
    request,
    approval,
    ledger_root: Path,
    probe: _StrictProbe,
):
    """Attempt the real default path; return the raised exception object."""

    monkeypatch.setattr(
        entry_module,
        "_default_scorer_factory",
        lambda req: probe.factory(req),
    )
    try:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=None,
            native_evaluator_counter=probe.counter,
            clock=fixed_clock,
            resource_monitor=probe.monitor,
        )
    except Exception as exc:  # noqa: BLE001 - the exception is the evidence
        return exc
    return None


def _run_strict_success(
    monkeypatch,
    request,
    approval,
    ledger_root: Path,
    harness: _ProductionHarness,
    monitor=None,
):
    monkeypatch.setattr(
        entry_module,
        "_default_scorer_factory",
        lambda req: harness.factory(req),
    )
    return run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=ledger_root,
        scorer_factory=None,
        native_evaluator_counter=harness.counter,
        clock=fixed_clock,
        resource_monitor=monitor if monitor is not None else FakeResourceMonitor(),
    )


def _run_seam_success(
    request,
    approval,
    ledger_root: Path,
    harness: _ProductionHarness,
    monitor=None,
):
    return run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=ledger_root,
        scorer_factory=harness.factory,
        native_evaluator_counter=harness.counter,
        clock=fixed_clock,
        resource_monitor=monitor if monitor is not None else FakeResourceMonitor(),
    )


def _ledger_state(root: Path) -> dict[str, str]:
    state: dict[str, str] = {}
    if not root.exists():
        return state
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        if path.is_dir():
            state[rel] = "dir"
        else:
            state[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return state


def _assert_rejected(
    error,
    probe: _StrictProbe,
    ledger_root: Path,
    *,
    expected_codes: set[str] | None = None,
    ledger_was_present: bool = False,
    ledger_before: dict[str, str] | None = None,
) -> None:
    assert error is not None, (
        "expected fail-closed rejection but the real run returned normally; "
        f"monitor.started={probe.monitor.started}, "
        f"factory_calls={len(probe.factory_requests)}, "
        f"counter_calls={probe.counter_calls}"
    )
    assert isinstance(error, Sf1EntryError), (
        f"expected Sf1EntryError, got {type(error).__name__}: {error}"
    )
    if expected_codes is not None:
        code = getattr(error, "code", None)
        assert code in expected_codes, (
            f"expected one of {sorted(expected_codes)}, got code={code!r}; "
            f"error={error}"
        )
    assert probe.monitor.started == 0, "resource monitor was started"
    assert probe.monitor.snapshot_calls == 0, "resource monitor was snapshotted"
    assert probe.monitor.stopped == 0, "resource monitor was stopped"
    assert probe.factory_requests == [], "scorer factory was reached"
    assert probe.counter_calls == 0, "native evaluator counter was queried"
    if not ledger_was_present:
        assert not ledger_root.exists(), "ledger root was created"
    elif ledger_before is not None:
        assert _ledger_state(ledger_root) == ledger_before, "ledger was mutated"


def _run_id(approval: Sf1ExecutionApproval) -> str:
    return f"sf1-run-{approval.approval_digest_sha256[:16]}"


def _result_path(ledger_root: Path, approval: Sf1ExecutionApproval) -> Path:
    ledger = PersistentScoringCallLedger(ledger_root)
    return ledger.result_path(
        approval.run_approval.approval_digest_sha256, _run_id(approval)
    )


def _published_payload(
    ledger_root: Path, approval: Sf1ExecutionApproval
) -> dict[str, Any]:
    path = _result_path(ledger_root, approval)
    assert path.exists(), f"expected published result at {path}"
    return json.loads(path.read_text(encoding="utf-8"))


def _assert_no_published_result(
    ledger_root: Path, approval: Sf1ExecutionApproval
) -> None:
    if not ledger_root.exists():
        return
    path = _result_path(ledger_root, approval)
    assert not path.exists(), f"unverified result was published at {path}"


def _spy_result_payloads(monkeypatch) -> list[dict[str, Any]]:
    captured: list[dict[str, Any]] = []
    original = Sf1ScoringRunResult.to_dict

    def spy(self):
        payload = original(self)
        captured.append(payload)
        return payload

    monkeypatch.setattr(Sf1ScoringRunResult, "to_dict", spy)
    return captured


def _install_failing_verify(monkeypatch) -> list[dict[str, Any]]:
    captured: list[dict[str, Any]] = []

    def failing_verify(payload):
        captured.append(dict(payload))
        raise Sf1ContextError(
            "CONTRACT_VIOLATION",
            "wave17 independent QA injected verification failure",
        )

    monkeypatch.setattr(entry_module, "verify_sf1_result_payload", failing_verify)
    return captured


def _iter_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield from _iter_strings(key)
            yield from _iter_strings(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _iter_strings(item)


def _payload_digest_candidates(payload: Mapping[str, Any]) -> set[str]:
    candidates: set[str] = set()
    result_sha = payload.get("result_sha256")
    if isinstance(result_sha, str):
        candidates.add(result_sha.lower())
    try:
        body = {key: value for key, value in payload.items() if key != "result_sha256"}
        canonical = json.dumps(
            body,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
        candidates.add(hashlib.sha256(canonical).hexdigest())
        full = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
        candidates.add(hashlib.sha256(full).hexdigest())
        candidates.add(hashlib.sha256(full + b"\n").hexdigest())
    except (TypeError, ValueError):
        pass
    return candidates


def _assert_review_evidence(
    ledger_root: Path, payloads: list[Mapping[str, Any]]
) -> str:
    review_dir = ledger_root / "review"
    assert review_dir.exists(), f"missing review evidence directory {review_dir}"
    files = sorted(path for path in review_dir.rglob("*") if path.is_file())
    assert files, f"no review evidence files under {review_dir}"
    texts: list[str] = []
    for path in files:
        texts.append(path.read_text(encoding="utf-8", errors="replace"))
    combined = "\n".join(texts)
    upper = combined.upper()
    assert (
        "CONTRACT_VIOLATION" in upper or "REVIEW_REQUIRED" in upper
    ), f"review evidence lacks required status: {files}"
    assert payloads, "test did not capture an unverified payload"
    digest_candidates: set[str] = set()
    for payload in payloads:
        digest_candidates |= _payload_digest_candidates(payload)
    assert digest_candidates, "could not compute unverified payload digest"
    lower = combined.lower()
    assert any(
        candidate in lower for candidate in digest_candidates
    ), (
        "review evidence must preserve the unverified payload digest/payload; "
        f"expected one of {sorted(digest_candidates)[:3]} in {files}"
    )
    return combined


# ---------------------------------------------------------------------------
# P0-1: production binding-store kind, identity, env/temp/removal/reuse
# ---------------------------------------------------------------------------


def test_p0_1_production_approval_binds_root_store_identity_and_kind(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))

    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        require_production_binding=True,
    )
    assert approval.ledger_root_sha256 == approval_ledger_root_sha256(ledger_root)
    assert approval.approval_binding_store_kind == "production"
    assert approval.approval_binding_store_sha256

    identity = runner_module.read_approval_binding_store_identity(
        ledger_root, expected_kind="production", require_production=True
    )
    assert identity["store_kind"] == "production"
    assert identity["store_sha256"] == approval.approval_binding_store_sha256
    assert runner_module.verify_approval_binding_store_identity(
        ledger_root,
        approval.approval_binding_store_sha256,
        expected_kind="production",
        require_production=True,
    )["store_sha256"] == approval.approval_binding_store_sha256

    verified, _batch, _candidates, _identity = verify_execution_approval(
        approval,
        request,
        ledger_root=ledger_root,
        clock=fixed_clock,
        require_production_binding=True,
    )
    assert verified.approval_digest_sha256 == approval.approval_digest_sha256
    assert approval_binding_store_directory(ledger_root).name == "production"
    assert approval_binding_store_kind(ledger_root) == "production"


def test_p0_1_store_and_binding_helpers_enforce_kind_requirements(
    monkeypatch, tmp_path
):
    production_root = _production_boundary(monkeypatch, tmp_path)
    synthetic_root = tmp_path / "unrelated-temp-root" / "synthetic-store-ledger"
    synthetic_identity = runner_module.initialize_approval_binding_store(
        synthetic_root
    )
    production_identity = runner_module.initialize_approval_binding_store(
        production_root, require_production=True
    )
    assert synthetic_identity["store_kind"] == "synthetic"
    assert production_identity["store_kind"] == "production"
    assert synthetic_identity["store_sha256"] != production_identity["store_sha256"]

    with pytest.raises(runner_module.ScoringRunnerError) as excinfo:
        runner_module.verify_approval_binding_store_identity(
            production_root,
            production_identity["store_sha256"],
            expected_kind="synthetic",
        )
    assert excinfo.value.code == APPROVAL_BINDING_STORE_KIND_MISMATCH

    with pytest.raises(runner_module.ScoringRunnerError) as excinfo:
        runner_module.verify_approval_binding_store_identity(
            synthetic_root,
            synthetic_identity["store_sha256"],
            require_production=True,
        )
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED

    unbound_digest = "a" * 64
    synthetic_binding = (
        runner_module.approval_ledger_binding_directory(synthetic_root)
        / f"{unbound_digest}.json"
    )
    with pytest.raises(runner_module.ScoringRunnerError) as excinfo:
        runner_module.check_approval_ledger_binding(
            unbound_digest,
            synthetic_root,
            require_production_binding_store=True,
        )
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert not synthetic_binding.exists()

    production_binding = (
        runner_module.approval_ledger_binding_directory(production_root)
        / f"{unbound_digest}.json"
    )
    with pytest.raises(runner_module.ScoringRunnerError) as excinfo:
        runner_module.check_approval_ledger_binding(
            unbound_digest,
            production_root,
            expected_approval_binding_store_kind="synthetic",
        )
    assert excinfo.value.code == APPROVAL_BINDING_STORE_KIND_MISMATCH
    assert not production_binding.exists()


def test_p0_1_create_with_production_requirement_rejects_synthetic_store(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    synthetic_root = tmp_path / "ledger-synthetic"
    store_dir = approval_binding_store_directory(synthetic_root)
    assert approval_binding_store_kind(synthetic_root) == "synthetic"

    with pytest.raises(Sf1EntryError) as excinfo:
        _approval(
            request,
            prepared,
            ledger_root=synthetic_root,
            require_production_binding=True,
        )
    assert getattr(excinfo.value, "code", None) == (
        APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    )
    assert not store_dir.exists(), "rejected approval creation created a store"


def test_p0_1_verify_with_production_requirement_rejects_synthetic_approval(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    ledger_root = tmp_path / "ledger-synthetic"
    approval = _approval(request, prepared, ledger_root=ledger_root)
    assert approval.approval_binding_store_kind == "synthetic"

    with pytest.raises(Sf1EntryError) as excinfo:
        verify_execution_approval(
            approval,
            request,
            ledger_root=ledger_root,
            clock=fixed_clock,
            require_production_binding=True,
        )
    assert getattr(excinfo.value, "code", None) in {
        APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
        APPROVAL_BINDING_STORE_KIND_MISMATCH,
    }


def test_p0_1_default_real_run_rejects_synthetic_store_before_side_effects(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    ledger_root = tmp_path / "ledger-default-synthetic"
    # A synthetic approval cannot be created with require_production_binding;
    # create it under the compatibility path, then invoke the real default path.
    approval = _approval(request, prepared, ledger_root=ledger_root)
    assert approval.approval_binding_store_kind == "synthetic"
    probe = _StrictProbe()

    error = _attempt_strict(monkeypatch, request, approval, ledger_root, probe)
    _assert_rejected(
        error,
        probe,
        ledger_root,
        expected_codes={
            APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
            APPROVAL_BINDING_STORE_KIND_MISMATCH,
        },
    )


def test_p0_1_production_store_real_run_publishes_verified_result(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        require_production_binding=True,
    )
    harness = _ProductionHarness(request, prepared)

    result = _run_strict_success(
        monkeypatch, request, approval, ledger_root, harness
    )
    assert result.call_accounting["real_scorer_calls"] == 4 == harness.real_calls
    assert result.call_accounting["native_evaluator_calls_before"] == 100
    assert (
        result.call_accounting["native_evaluator_calls_after"]
        == 100 + harness.real_calls
    )
    payload = _published_payload(ledger_root, approval)
    verify_sf1_result_payload(payload)
    assert payload["call_accounting"]["real_scorer_calls"] == 4
    assert payload["resource"]["evaluator_counter_mode"] == "REAL_NATIVE_COUNTER"


def test_p0_1_env_override_change_after_approval_fails_closed(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        require_production_binding=True,
    )
    harness = _ProductionHarness(request, prepared)
    _run_strict_success(monkeypatch, request, approval, ledger_root, harness)
    before = _ledger_state(ledger_root)
    db_before = approval_binding_store_directory(ledger_root)

    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-b"))
    probe = _StrictProbe()
    error = _attempt_strict(monkeypatch, request, approval, ledger_root, probe)
    _assert_rejected(
        error,
        probe,
        ledger_root,
        expected_codes={
            APPROVAL_BINDING_STORE_MISSING,
            APPROVAL_BINDING_STORE_MISMATCH,
            APPROVAL_BINDING_STORE_KIND_MISMATCH,
            APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
        },
        ledger_was_present=True,
        ledger_before=before,
    )
    assert approval_binding_store_directory(ledger_root) != db_before


def test_p0_1_binding_store_removal_after_approval_fails_closed(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        require_production_binding=True,
    )
    store_dir = approval_binding_store_directory(ledger_root)
    assert (store_dir / "store.json").exists()
    shutil.rmtree(store_dir)
    assert not store_dir.exists()
    probe = _StrictProbe()

    error = _attempt_strict(monkeypatch, request, approval, ledger_root, probe)
    _assert_rejected(
        error,
        probe,
        ledger_root,
        expected_codes={
            APPROVAL_BINDING_STORE_MISSING,
            APPROVAL_BINDING_STORE_MISMATCH,
        },
    )


def test_p0_1_binding_store_identity_change_after_approval_fails_closed(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        require_production_binding=True,
    )
    store_file = approval_binding_store_directory(ledger_root) / "store.json"
    metadata = json.loads(store_file.read_text(encoding="utf-8"))
    metadata["store_id"] = "rotated-store-identity"
    store_file.write_text(json.dumps(metadata), encoding="utf-8")
    probe = _StrictProbe()

    error = _attempt_strict(monkeypatch, request, approval, ledger_root, probe)
    _assert_rejected(
        error,
        probe,
        ledger_root,
        expected_codes={
            APPROVAL_BINDING_STORE_MISMATCH,
            APPROVAL_BINDING_STORE_KIND_MISMATCH,
        },
    )


def test_p0_1_temp_boundary_shift_after_approval_fails_closed(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        require_production_binding=True,
    )
    assert approval_binding_store_kind(ledger_root) == "production"
    # The same root now lies inside the temp boundary and classifies synthetic.
    _set_temp_boundary(monkeypatch, tmp_path)
    assert approval_binding_store_kind(ledger_root) == "synthetic"
    probe = _StrictProbe()

    error = _attempt_strict(monkeypatch, request, approval, ledger_root, probe)
    _assert_rejected(
        error,
        probe,
        ledger_root,
        expected_codes={
            APPROVAL_BINDING_STORE_MISSING,
            APPROVAL_BINDING_STORE_MISMATCH,
            APPROVAL_BINDING_STORE_KIND_MISMATCH,
            APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
        },
    )


def test_p0_1_bound_approval_reuse_across_ledger_roots_rejected(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    other_root = tmp_path / "ledger-production-other"
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        require_production_binding=True,
    )
    harness = _ProductionHarness(request, prepared)
    _run_strict_success(monkeypatch, request, approval, ledger_root, harness)
    probe = _StrictProbe()

    error = _attempt_strict(monkeypatch, request, approval, other_root, probe)
    _assert_rejected(
        error,
        probe,
        other_root,
        expected_codes={APPROVAL_LEDGER_MISMATCH},
    )
    assert not other_root.exists()


def test_p0_1_synthetic_and_production_store_namespaces_are_separated(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    fake_temp = tmp_path / "temp-area"
    _set_temp_boundary(monkeypatch, fake_temp)
    monkeypatch.setenv(
        SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "shared-store-base")
    )
    synthetic_root = fake_temp / "ledger-synthetic"
    production_root = tmp_path / "ledger-production"

    synthetic_approval = _approval(request, prepared, ledger_root=synthetic_root)
    production_approval = _approval(
        request,
        prepared,
        ledger_root=production_root,
        require_production_binding=True,
    )
    synthetic_dir = approval_binding_store_directory(synthetic_root)
    production_dir = approval_binding_store_directory(production_root)
    assert synthetic_dir != production_dir
    assert synthetic_dir.parent == production_dir.parent
    assert synthetic_dir.name == "synthetic"
    assert production_dir.name == "production"
    assert approval_binding_store_kind(synthetic_root) == "synthetic"
    assert approval_binding_store_kind(production_root) == "production"
    assert synthetic_approval.approval_binding_store_kind == "synthetic"
    assert production_approval.approval_binding_store_kind == "production"
    assert synthetic_approval.approval_binding_store_sha256 != (
        production_approval.approval_binding_store_sha256
    )
    # A synthetic approval cannot be replayed against a production root.
    with pytest.raises(Sf1EntryError):
        verify_execution_approval(
            synthetic_approval,
            request,
            ledger_root=production_root,
            clock=fixed_clock,
            require_production_binding=True,
        )


def test_p0_1_legacy_approval_mock_ok_but_real_default_rejects(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(tmp_path / "store-a"))
    legacy_mock = _approval(
        request, prepared, ledger_root=None, approval_id="wave17-legacy-mock"
    )
    legacy_real = _approval(
        request, prepared, ledger_root=None, approval_id="wave17-legacy-real"
    )
    for legacy in (legacy_mock, legacy_real):
        assert legacy.ledger_root_sha256 is None
        assert legacy.approval_binding_store_sha256 is None
        assert legacy.approval_binding_store_kind is None

    # Legacy approvals remain usable by the synthetic/mock seam, but not by
    # the real default path.
    scorer, calls = mock_scorer()

    result = run_approved_sf1_scoring(
        request,
        legacy_mock,
        ledger_root=tmp_path / "ledger-legacy-mock",
        scorer_factory=lambda req: scorer,
        clock=fixed_clock,
        resource_monitor=FakeResourceMonitor(),
    )
    assert len(calls) == 4
    assert result.call_accounting["real_scorer_calls"] == 0
    verify_sf1_result_payload(result.to_dict())

    probe = _StrictProbe()
    error = _attempt_strict(monkeypatch, request, legacy_real, ledger_root, probe)
    _assert_rejected(
        error,
        probe,
        ledger_root,
        expected_codes={APPROVAL_LEDGER_ROOT_REQUIRED},
    )


# ---------------------------------------------------------------------------
# P0-2: final/partial result verified before publish
# ---------------------------------------------------------------------------


def test_p0_1_direct_claim_rejects_synthetic_store_before_ledger_write(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    synthetic_root = tmp_path / "claim-synthetic"
    synthetic_approval = _approval(
        request, prepared, ledger_root=synthetic_root
    )
    assert approval_binding_store_kind(synthetic_root) == "synthetic"
    ledger = PersistentScoringCallLedger(synthetic_root)
    state_before = _ledger_state(synthetic_root)
    with pytest.raises(runner_module.ScoringRunnerError) as excinfo:
        ledger.claim_approval(
            synthetic_approval.run_approval,
            run_id="wave17-direct-claim-synthetic",
            now=fixed_clock(),
            ledger_root_sha256=synthetic_approval.ledger_root_sha256,
            approval_binding_store_sha256=(
                synthetic_approval.approval_binding_store_sha256
            ),
            approval_binding_store_kind="synthetic",
            require_production_binding_store=True,
        )
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert _ledger_state(synthetic_root) == state_before, (
        "synthetic claim mutated the ledger root"
    )
    assert not (synthetic_root / "claims").exists(), (
        "synthetic claim reached the claims directory"
    )

    production_root = _production_boundary(monkeypatch, tmp_path)
    production_approval = _approval(
        request,
        prepared,
        ledger_root=production_root,
        require_production_binding=True,
    )
    production_ledger = PersistentScoringCallLedger(production_root)
    claim = production_ledger.claim_approval(
        production_approval.run_approval,
        run_id="wave17-direct-claim-production",
        now=fixed_clock(),
        request_package_sha256=production_approval.request_package_sha256,
        command_sha256=production_approval.command_sha256,
        ledger_root_sha256=production_approval.ledger_root_sha256,
        execution_approval_digest_sha256=(
            production_approval.approval_digest_sha256
        ),
        approval_binding_store_sha256=(
            production_approval.approval_binding_store_sha256
        ),
        approval_binding_store_kind="production",
        require_production_binding_store=True,
    )
    assert claim.approval_binding_store_kind == "production"
    assert claim.approval_binding_store_sha256 == (
        production_approval.approval_binding_store_sha256
    )
    assert (production_root / "claims").exists()


def test_p0_2_verify_runs_before_publish_on_normal_success(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _ProductionHarness(request, prepared)
    events: list[str] = []
    original_verify = entry_module.verify_sf1_result_payload
    original_publish = PersistentScoringCallLedger.publish_result

    def spy_verify(payload):
        events.append("verify")
        return original_verify(payload)

    def spy_publish(self, *args, **kwargs):
        events.append("publish")
        return original_publish(self, *args, **kwargs)

    monkeypatch.setattr(entry_module, "verify_sf1_result_payload", spy_verify)
    monkeypatch.setattr(
        PersistentScoringCallLedger, "publish_result", spy_publish
    )

    result = _run_seam_success(request, approval, ledger_root, harness)
    assert result.call_accounting["real_scorer_calls"] == 4
    assert "publish" in events, "expected the normal result to be published"
    first_verify = events.index("verify")
    first_publish = events.index("publish")
    assert first_verify < first_publish, (
        f"result was published before verification: events={events}"
    )
    assert events.count("verify") >= 2, (
        "expected pre-publish and post-publish reload verification"
    )
    verify_sf1_result_payload(_published_payload(ledger_root, approval))


def test_p0_2_verify_failure_prevents_publish_and_preserves_evidence(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _ProductionHarness(request, prepared)
    payloads = _spy_result_payloads(monkeypatch)
    _install_failing_verify(monkeypatch)

    with pytest.raises(Sf1EntryError):
        _run_seam_success(request, approval, ledger_root, harness)

    _assert_no_published_result(ledger_root, approval)
    _assert_review_evidence(ledger_root, payloads)
    assert any(
        payload.get("call_accounting", {}).get("real_scorer_calls") == 4
        for payload in payloads
    ), "expected the unverified final payload to be captured"


def test_p0_2_partial_verify_failure_prevents_publish_and_preserves_evidence(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _ProductionHarness(request, prepared)
    payloads = _spy_result_payloads(monkeypatch)
    _install_failing_verify(monkeypatch)
    monitor = _EscalatingMonitor(limit_after_snapshots=4)

    with pytest.raises(Sf1EntryError):
        _run_seam_success(
            request, approval, ledger_root, harness, monitor=monitor
        )

    _assert_no_published_result(ledger_root, approval)
    _assert_review_evidence(ledger_root, payloads)
    assert any(
        payload.get("call_accounting", {}).get("real_scorer_calls", 0) >= 1
        for payload in payloads
    ), "expected the unverified partial payload to be captured"


# ---------------------------------------------------------------------------
# P0-3: fresh counter snapshots and explicit unknown on all termination paths
# ---------------------------------------------------------------------------


def test_p0_3_normal_success_counter_delta_matches_real_calls(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _ProductionHarness(request, prepared)

    result = _run_seam_success(request, approval, ledger_root, harness)
    accounting = result.call_accounting
    assert accounting["real_scorer_calls"] == 4 == harness.real_calls
    assert accounting["native_evaluator_calls_before"] == 100
    assert accounting["native_evaluator_calls_after"] == 100 + harness.real_calls
    assert (
        accounting["native_evaluator_calls_after"]
        - accounting["native_evaluator_calls_before"]
        == harness.real_calls
    )
    payload = _published_payload(ledger_root, approval)
    verify_sf1_result_payload(payload)
    assert payload["resource"]["evaluator_counter_mode"] == "REAL_NATIVE_COUNTER"
    lookup_errors = {
        key: value
        for key, value in payload["resource"].items()
        if "lookup_error" in key
    }
    assert lookup_errors, "result.resource lacks counter lookup_error field"
    assert all(value in (None, "") for value in lookup_errors.values())


def test_p0_3_resource_limit_partial_after_success_uses_fresh_counter(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _ProductionHarness(request, prepared)
    monitor = _EscalatingMonitor(limit_after_snapshots=4)

    with pytest.raises(Sf1ResourceLimitError):
        _run_seam_success(
            request, approval, ledger_root, harness, monitor=monitor
        )

    payload = _published_payload(ledger_root, approval)
    verify_sf1_result_payload(payload)
    accounting = payload["call_accounting"]
    assert accounting["real_scorer_calls"] == 1 == harness.real_calls
    assert accounting["native_evaluator_calls_before"] == 100
    assert accounting["native_evaluator_calls_after"] == 100 + harness.real_calls
    assert (
        accounting["native_evaluator_calls_after"]
        - accounting["native_evaluator_calls_before"]
        == harness.real_calls
    )
    assert payload["resource"]["evaluator_counter_mode"] == "REAL_NATIVE_COUNTER"
    lookup_errors = {
        key: value
        for key, value in payload["resource"].items()
        if "lookup_error" in key
    }
    assert lookup_errors, "result.resource lacks counter lookup_error field"
    assert all(value in (None, "") for value in lookup_errors.values())


def test_p0_3_normal_counter_query_failure_is_explicit_not_normal(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _ProductionHarness(request, prepared)
    payloads = _spy_result_payloads(monkeypatch)
    calls = {"count": 0}
    message = "wave17 synthetic normal counter query failure"

    def flaky_counter():
        calls["count"] += 1
        if calls["count"] == 1:
            return 100
        raise RuntimeError(message)

    with pytest.raises(Sf1EntryError):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=harness.factory,
            native_evaluator_counter=flaky_counter,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    _assert_no_published_result(ledger_root, approval)
    _assert_review_evidence(ledger_root, payloads)
    payloads_with_calls = [
        payload
        for payload in payloads
        if payload.get("call_accounting", {}).get("real_scorer_calls", 0) > 0
    ]
    assert payloads_with_calls, "expected a built final payload with real calls"
    accounting = payloads_with_calls[-1]["call_accounting"]
    assert accounting["native_evaluator_calls_after"] is None
    resource = payloads_with_calls[-1]["resource"]
    assert resource.get("evaluator_counter_mode") == "REAL_COUNTER_UNAVAILABLE"
    lookup_errors = {
        key: value for key, value in resource.items() if "lookup_error" in key
    }
    assert any(message in str(value) for value in lookup_errors.values()), (
        f"counter lookup failure must be explicit; resource={resource}"
    )


def test_p0_3_partial_counter_query_failure_is_explicit_not_normal(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _ProductionHarness(request, prepared)
    payloads = _spy_result_payloads(monkeypatch)
    calls = {"count": 0}
    message = "wave17 synthetic partial counter query failure"

    def flaky_counter():
        calls["count"] += 1
        if calls["count"] == 1:
            return 100
        raise RuntimeError(message)

    monitor = _EscalatingMonitor(limit_after_snapshots=4)
    with pytest.raises(Sf1EntryError):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=harness.factory,
            native_evaluator_counter=flaky_counter,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    _assert_no_published_result(ledger_root, approval)
    _assert_review_evidence(ledger_root, payloads)
    payloads_with_calls = [
        payload
        for payload in payloads
        if payload.get("call_accounting", {}).get("real_scorer_calls", 0) > 0
    ]
    assert payloads_with_calls, "expected a built partial payload with a real call"
    accounting = payloads_with_calls[-1]["call_accounting"]
    assert accounting["real_scorer_calls"] == 1 == harness.real_calls
    assert accounting["native_evaluator_calls_after"] is None
    resource = payloads_with_calls[-1]["resource"]
    assert resource.get("evaluator_counter_mode") == "REAL_COUNTER_UNAVAILABLE"
    lookup_errors = {
        key: value for key, value in resource.items() if "lookup_error" in key
    }
    assert any(message in str(value) for value in lookup_errors.values()), (
        f"counter lookup failure must be explicit; resource={resource}"
    )
