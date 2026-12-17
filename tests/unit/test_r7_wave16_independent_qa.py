"""Independent Wave 16 Agent C QA for SF-1C P0-1/P0-2/P0-3 review findings.

This module is an independent, read-only audit harness.  Every approval,
ledger root, binding store, scorer, counter, resource snapshot, and payload is
synthetic Python data created under ``tmp_path``.  No native scorer/extension,
CASF input, docking, molecular computation, or real scoring is executed.  The
only product interactions are pure JSON ledger operations and Python callables
replaced by local fakes.

The tests express the required Wave 16 behavior rather than a particular fix
shape.  In particular, review evidence is located by its documented directory
(``ledger_root/review``) and status/digest presence, not by an assumed filename
or field spelling.  There are no xfail/skip markers; failures against the
current source are retained as evidence.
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
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    prepare_candidate_scoring_inputs,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    PersistentScoringCallLedger,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_request,
    make_run_approval,
    mock_scorer,
)

BINDING_REGISTRY_ENV = "BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY"


@pytest.fixture(autouse=True)
def _isolate_binding_registry(monkeypatch, tmp_path):
    """Keep every binding store and state path inside this test's tmp_path."""

    monkeypatch.setenv(
        BINDING_REGISTRY_ENV, str(tmp_path / "binding-store-autouse")
    )
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state-autouse"))
    monkeypatch.setenv("HOME", str(tmp_path / "home-autouse"))


def _production_boundary(monkeypatch, tmp_path: Path) -> Path:
    """Classify this test's ledger root as a production binding store."""

    boundary = tmp_path / "unrelated-temp-root"
    boundary.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(boundary))
    return tmp_path / "ledger-production"


class _EscalatingMonitor:
    """Synthetic ResourceMonitor protocol fixture; no OS/process probing."""

    def __init__(self, *, limit_after_snapshots: int) -> None:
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
    """Synthetic production-seam scorer returning internally consistent rows."""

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
        self.factory_requests: list[Any] = []

        def factory(req):
            self.factory_requests.append(req)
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


class _SideEffectProbe:
    """Records every side effect that a fail-closed rejection must not cause."""

    def __init__(self) -> None:
        self.monitor = FakeResourceMonitor()
        self.factory_requests: list[Any] = []
        self.counter_calls = 0

        def factory(req):
            self.factory_requests.append(req)
            raise AssertionError(
                "scorer factory must not be reached after binding rejection"
            )

        factory.is_production_seam = True
        self.factory = factory

    def counter(self) -> int:
        self.counter_calls += 1
        return 104


def _approval(
    request,
    prepared,
    *,
    ledger_root: Path | None = None,
    approval_id: str = "wave16-sf1-approval",
    pass_ledger_root: bool = True,
) -> Sf1ExecutionApproval:
    kwargs: dict[str, Any] = {}
    if pass_ledger_root and ledger_root is not None:
        kwargs["ledger_root"] = ledger_root
    return Sf1ExecutionApproval.create(
        make_run_approval(request, prepared, approval_id=approval_id),
        selection_sha256=request.selection_sha256,
        selection_candidate_ids=request.selection_candidate_ids,
        code_sha256=entry_module_source_sha256(),
        scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
        **kwargs,
    )


def _run_id(approval: Sf1ExecutionApproval) -> str:
    return f"sf1-run-{approval.approval_digest_sha256[:16]}"


def _run_mock_success(request, approval, ledger_root: Path):
    scorer, calls = mock_scorer()

    def factory(req):
        return scorer

    monitor = FakeResourceMonitor()
    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=ledger_root,
        scorer_factory=factory,
        clock=fixed_clock,
        resource_monitor=monitor,
    )
    assert result.call_accounting["real_scorer_calls"] == 0
    assert len(calls) == 4
    return result


def _attempt_real_probe(request, approval, ledger_root: Path, probe: _SideEffectProbe):
    try:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=probe.factory,
            native_evaluator_counter=probe.counter,
            clock=fixed_clock,
            resource_monitor=probe.monitor,
        )
    except Exception as exc:  # noqa: BLE001 - evidence is the exception object
        return exc
    return None


def _assert_no_side_effects(probe: _SideEffectProbe, ledger_root: Path) -> None:
    assert probe.monitor.started == 0, "resource monitor was started"
    assert probe.monitor.snapshot_calls == 0, "resource monitor was snapshotted"
    assert probe.monitor.stopped == 0, "resource monitor was stopped"
    assert probe.factory_requests == [], "scorer factory was reached"
    assert probe.counter_calls == 0, "native evaluator counter was queried"
    assert not Path(ledger_root).exists(), "ledger root was created"


def _assert_fail_closed(error, probe: _SideEffectProbe, ledger_root: Path) -> None:
    assert error is not None, (
        "expected fail-closed rejection but the real run returned normally; "
        f"monitor.started={probe.monitor.started}, "
        f"factory_calls={len(probe.factory_requests)}, "
        f"counter_calls={probe.counter_calls}, "
        f"ledger_exists={Path(ledger_root).exists()}"
    )
    assert isinstance(error, Sf1EntryError), (
        "expected a fail-closed Sf1EntryError, got "
        f"{type(error).__name__}: {error}; monitor.started={probe.monitor.started}, "
        f"factory_calls={len(probe.factory_requests)}, "
        f"counter_calls={probe.counter_calls}, "
        f"ledger_exists={Path(ledger_root).exists()}"
    )
    _assert_no_side_effects(probe, ledger_root)


def _store_contains_digest(store: Path, digest: str) -> bool:
    if not store.exists():
        return False
    for path in store.rglob("*"):
        if not path.is_file():
            continue
        if digest in path.name:
            return True
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if digest in text:
            return True
    return False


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
            "wave16 independent QA injected verification failure",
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
    review_dir = Path(ledger_root) / "review"
    assert review_dir.exists(), f"missing review evidence directory {review_dir}"
    files = sorted(path for path in review_dir.rglob("*") if path.is_file())
    assert files, f"no review evidence files under {review_dir}"

    texts: list[str] = []
    strings: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        texts.append(text)
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            strings.append(text)
        else:
            strings.extend(_iter_strings(data))

    combined = "\n".join(texts)
    upper = combined.upper()
    assert (
        "CONTRACT_VIOLATION" in upper or "REVIEW_REQUIRED" in upper
    ), f"review evidence lacks CONTRACT_VIOLATION/REVIEW_REQUIRED: {files}"
    assert payloads, "test did not capture an unverified payload"
    digest_candidates: set[str] = set()
    for payload in payloads:
        digest_candidates |= _payload_digest_candidates(payload)
    assert digest_candidates, "test could not compute an unverified payload digest"
    lower = combined.lower()
    assert any(
        candidate in lower for candidate in digest_candidates
    ), (
        "review evidence must preserve the unverified payload digest/payload; "
        f"expected one of {sorted(digest_candidates)[:3]} in {files}"
    )
    return combined


def _assert_no_published_result(
    ledger_root: Path, approval: Sf1ExecutionApproval
) -> None:
    if not Path(ledger_root).exists():
        return
    ledger = PersistentScoringCallLedger(ledger_root)
    path = ledger.result_path(
        approval.run_approval.approval_digest_sha256, _run_id(approval)
    )
    assert not path.exists(), f"unverified result was published at {path}"
    results_dir = Path(ledger_root) / "results"
    if results_dir.exists():
        files = sorted(
            path for path in results_dir.rglob("*.json") if path.is_file()
        )
        assert not files, f"unexpected result files were published: {files}"


def _published_payload(
    ledger_root: Path, approval: Sf1ExecutionApproval
) -> dict[str, Any]:
    ledger = PersistentScoringCallLedger(ledger_root)
    return ledger.load_result(
        approval.run_approval.approval_digest_sha256, _run_id(approval)
    )


# ---------------------------------------------------------------------------
# P0-1: approval must bind ledger root and binding-store identity
# ---------------------------------------------------------------------------


def test_p0_1_real_execution_requires_ledger_root_sha256_before_side_effects(
    tmp_path,
):
    request, prepared, _shared = make_request(tmp_path)
    try:
        approval = _approval(
            request, prepared, ledger_root=None, pass_ledger_root=False
        )
    except (TypeError, ValueError):
        # Construction-time refusal is a valid fail-closed implementation.
        return

    ledger_root = tmp_path / "ledger-unbound-approval"
    probe = _SideEffectProbe()
    error = _attempt_real_probe(request, approval, ledger_root, probe)
    _assert_fail_closed(error, probe, ledger_root)


def test_p0_1_env_override_change_after_approval_rejected_before_side_effects(
    monkeypatch, tmp_path
):
    store_a = tmp_path / "store-a"
    store_b = tmp_path / "store-b"
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(store_a))
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "ledger-env-change"
    approval = _approval(request, prepared, ledger_root=ledger_root)
    _run_mock_success(request, approval, ledger_root)
    assert _store_contains_digest(store_a, approval.approval_digest_sha256)

    shutil.rmtree(ledger_root)
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(store_b))
    probe = _SideEffectProbe()
    error = _attempt_real_probe(request, approval, ledger_root, probe)
    _assert_fail_closed(error, probe, ledger_root)


def test_p0_1_binding_store_removal_after_approval_rejected_before_side_effects(
    monkeypatch, tmp_path
):
    store_a = tmp_path / "store-removed"
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(store_a))
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "ledger-store-removed"
    approval = _approval(request, prepared, ledger_root=ledger_root)
    _run_mock_success(request, approval, ledger_root)
    assert _store_contains_digest(store_a, approval.approval_digest_sha256)

    shutil.rmtree(store_a)
    shutil.rmtree(ledger_root)
    probe = _SideEffectProbe()
    error = _attempt_real_probe(request, approval, ledger_root, probe)
    _assert_fail_closed(error, probe, ledger_root)


def test_p0_1_env_override_removal_after_approval_rejected_before_side_effects(
    monkeypatch, tmp_path
):
    store_a = tmp_path / "store-before-removal"
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(store_a))
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "ledger-env-removed"
    approval = _approval(request, prepared, ledger_root=ledger_root)
    _run_mock_success(request, approval, ledger_root)
    assert _store_contains_digest(store_a, approval.approval_digest_sha256)

    shutil.rmtree(ledger_root)
    monkeypatch.delenv(BINDING_REGISTRY_ENV, raising=False)
    fake_tmp = tmp_path / "system-tmp-after-removal"
    fake_tmp.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(fake_tmp))
    probe = _SideEffectProbe()
    error = _attempt_real_probe(request, approval, ledger_root, probe)
    _assert_fail_closed(error, probe, ledger_root)


def test_p0_1_synthetic_and_production_binding_stores_are_separated(
    monkeypatch, tmp_path
):
    monkeypatch.delenv(BINDING_REGISTRY_ENV, raising=False)
    system_tmp = tmp_path / "system-tmp"
    system_tmp.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(system_tmp))
    xdg_state = tmp_path / "xdg-separate"
    monkeypatch.setenv("XDG_STATE_HOME", str(xdg_state))

    synth_root = system_tmp / "ledger-synthetic"
    prod_root = tmp_path / "production-area" / "ledger-production"
    prod_root.parent.mkdir(parents=True)

    synth_store = runner_module.approval_ledger_binding_directory(synth_root)
    prod_store = runner_module.approval_ledger_binding_directory(prod_root)
    assert synth_store.resolve() != prod_store.resolve()
    assert not synth_store.resolve().is_relative_to(prod_store.resolve())
    assert not prod_store.resolve().is_relative_to(synth_store.resolve())
    assert synth_store.resolve().is_relative_to(system_tmp.resolve())
    assert prod_store.resolve().is_relative_to(xdg_state.resolve())

    request_dir = tmp_path / "req-separated-stores"
    request_dir.mkdir()
    request, prepared, _shared = make_request(request_dir)
    synth_approval = _approval(
        request,
        prepared,
        ledger_root=synth_root,
        approval_id="wave16-synthetic-store",
    )
    prod_approval = _approval(
        request,
        prepared,
        ledger_root=prod_root,
        approval_id="wave16-production-store",
    )
    _run_mock_success(request, synth_approval, synth_root)
    _run_mock_success(request, prod_approval, prod_root)

    assert _store_contains_digest(
        synth_store, synth_approval.approval_digest_sha256
    )
    assert _store_contains_digest(
        prod_store, prod_approval.approval_digest_sha256
    )
    assert not _store_contains_digest(
        prod_store, synth_approval.approval_digest_sha256
    )
    assert not _store_contains_digest(
        synth_store, prod_approval.approval_digest_sha256
    )


def test_p0_1_unbound_approval_reuse_across_rotated_store_and_root_rejected(
    monkeypatch, tmp_path
):
    store_a = tmp_path / "store-rotated-a"
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(store_a))
    request, prepared, _shared = make_request(tmp_path)
    try:
        approval = _approval(
            request,
            prepared,
            ledger_root=None,
            pass_ledger_root=False,
            approval_id="wave16-unbound-rotation",
        )
    except (TypeError, ValueError):
        return

    root_a = tmp_path / "ledger-rotation-a"
    root_b = tmp_path / "ledger-rotation-b"
    _run_mock_success(request, approval, root_a)
    shutil.rmtree(root_a)
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(tmp_path / "store-rotated-b"))

    probe = _SideEffectProbe()
    error = _attempt_real_probe(request, approval, root_b, probe)
    _assert_fail_closed(error, probe, root_b)


def test_p0_1_bound_approval_reuse_at_different_ledger_root_rejected(
    monkeypatch, tmp_path
):
    monkeypatch.setenv(
        BINDING_REGISTRY_ENV, str(tmp_path / "store-different-root")
    )
    request, prepared, _shared = make_request(tmp_path)
    root_a = tmp_path / "ledger-bound-a"
    root_b = tmp_path / "ledger-bound-b"
    approval = _approval(request, prepared, ledger_root=root_a)
    _run_mock_success(request, approval, root_a)
    shutil.rmtree(root_a)

    probe = _SideEffectProbe()
    error = _attempt_real_probe(request, approval, root_b, probe)
    _assert_fail_closed(error, probe, root_b)


# ---------------------------------------------------------------------------
# P0-2: verification must precede publication; failures preserve evidence
# ---------------------------------------------------------------------------


def test_p0_2_final_verify_failure_prevents_publish_and_preserves_evidence(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "ledger-final-verify"
    approval = _approval(request, prepared, ledger_root=ledger_root)
    payloads = _spy_result_payloads(monkeypatch)
    verified_payloads = _install_failing_verify(monkeypatch)
    scorer, calls = mock_scorer()
    monitor = FakeResourceMonitor()

    with pytest.raises(Exception) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=lambda req: scorer,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert isinstance(excinfo.value, Sf1EntryError)
    assert verified_payloads, (
        "final result was not passed to verify_sf1_result_payload"
    )
    assert payloads, "final result payload was never built"
    _assert_no_published_result(ledger_root, approval)
    _assert_review_evidence(ledger_root, payloads + verified_payloads)


def test_p0_2_partial_verify_failure_prevents_publish_and_preserves_evidence(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "ledger-partial-verify"
    approval = _approval(request, prepared, ledger_root=ledger_root)
    payloads = _spy_result_payloads(monkeypatch)
    verified_payloads = _install_failing_verify(monkeypatch)
    scorer, calls = mock_scorer()
    monitor = _EscalatingMonitor(limit_after_snapshots=4)

    with pytest.raises(Exception) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=lambda req: scorer,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert isinstance(excinfo.value, Sf1EntryError)
    assert payloads, "partial result payload was never built"
    _assert_no_published_result(ledger_root, approval)
    _assert_review_evidence(ledger_root, payloads + verified_payloads)


def test_p0_2_counter_invalid_final_result_not_published(monkeypatch, tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    payloads = _spy_result_payloads(monkeypatch)
    harness = _ProductionHarness(request, prepared)

    with pytest.raises(Exception) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=harness.factory,
            native_evaluator_counter=lambda: 104,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert isinstance(excinfo.value, Sf1EntryError)
    assert harness.real_calls == 4
    invalid_payloads = [
        payload
        for payload in payloads
        if payload.get("call_accounting", {}).get("real_scorer_calls") == 4
    ]
    assert invalid_payloads, "expected a final payload with four real calls"
    accounting = invalid_payloads[-1]["call_accounting"]
    assert accounting["native_evaluator_calls_before"] == 104
    assert accounting["native_evaluator_calls_after"] == 104
    delta = (
        accounting["native_evaluator_calls_after"]
        - accounting["native_evaluator_calls_before"]
    )
    assert delta == 0
    assert delta != accounting["real_scorer_calls"]
    _assert_no_published_result(ledger_root, approval)
    _assert_review_evidence(ledger_root, [invalid_payloads[-1]])


def test_p0_2_post_publish_reload_mismatch_is_not_normal_return(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "ledger-reload-mismatch"
    approval = _approval(request, prepared, ledger_root=ledger_root)
    payloads = _spy_result_payloads(monkeypatch)
    original_publish = PersistentScoringCallLedger.publish_result

    def tampered_publish(
        self, result_or_approval_digest, run_id=None, payload=None, **kwargs
    ):
        reloaded = original_publish(
            self, result_or_approval_digest, run_id, payload, **kwargs
        )
        if isinstance(result_or_approval_digest, str):
            digest = result_or_approval_digest
            path = self.result_path(digest, run_id)
            data = json.loads(path.read_text(encoding="utf-8"))
            data["target_id"] = "wave16-tampered-target"
            data["result_sha256"] = "0" * 64
            path.write_text(
                json.dumps(data, sort_keys=True, ensure_ascii=True) + "\n",
                encoding="utf-8",
            )
            tampered = dict(reloaded)
            tampered["target_id"] = data["target_id"]
            tampered["result_sha256"] = data["result_sha256"]
        else:
            tampered = dict(reloaded)
            tampered["target_id"] = "wave16-tampered-target"
            tampered["result_sha256"] = "0" * 64
        payloads.append(tampered)
        return tampered

    monkeypatch.setattr(
        PersistentScoringCallLedger, "publish_result", tampered_publish
    )
    scorer, calls = mock_scorer()
    monitor = FakeResourceMonitor()

    with pytest.raises(Exception) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=lambda req: scorer,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert isinstance(excinfo.value, Sf1EntryError)
    _assert_review_evidence(ledger_root, payloads)


# ---------------------------------------------------------------------------
# P0-3: fresh evaluator counter snapshot on normal and partial paths
# ---------------------------------------------------------------------------


def test_p0_3_normal_real_completion_records_fresh_counter_snapshot(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _ProductionHarness(request, prepared)

    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=ledger_root,
        scorer_factory=harness.factory,
        native_evaluator_counter=harness.counter,
        clock=fixed_clock,
        resource_monitor=FakeResourceMonitor(),
    )
    accounting = result.call_accounting
    assert accounting["real_scorer_calls"] == 4 == harness.real_calls
    assert accounting["native_evaluator_calls_before"] == 100
    assert (
        accounting["native_evaluator_calls_after"]
        == 100 + harness.real_calls
    )
    assert (
        accounting["native_evaluator_calls_after"]
        - accounting["native_evaluator_calls_before"]
        == harness.real_calls
    )
    verify_sf1_result_payload(result.to_dict())


def test_p0_3_counter_lookup_failure_on_normal_completion_is_explicit(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    payloads = _spy_result_payloads(monkeypatch)
    harness = _ProductionHarness(request, prepared)
    counter_calls = {"count": 0}
    failure_message = "wave16 synthetic evaluator counter query failure"

    def flaky_counter():
        counter_calls["count"] += 1
        if counter_calls["count"] == 1:
            return 100
        raise RuntimeError(failure_message)

    with pytest.raises(Exception) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=harness.factory,
            native_evaluator_counter=flaky_counter,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert isinstance(excinfo.value, Sf1EntryError)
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
        key: value
        for key, value in resource.items()
        if "lookup_error" in key
    }
    assert lookup_errors, "result.resource lacks explicit counter lookup_error"
    assert any(
        failure_message in str(value) for value in lookup_errors.values()
    ), f"counter lookup failure is not explicit: {lookup_errors}"


def test_p0_3_resource_limit_partial_after_success_records_fresh_counter(
    monkeypatch, tmp_path,
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _ProductionHarness(request, prepared)
    monitor = _EscalatingMonitor(limit_after_snapshots=4)

    with pytest.raises(Sf1ResourceLimitError):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=harness.factory,
            native_evaluator_counter=harness.counter,
            clock=fixed_clock,
            resource_monitor=monitor,
        )

    payload = _published_payload(ledger_root, approval)
    verify_sf1_result_payload(payload)
    accounting = payload["call_accounting"]
    assert accounting["real_scorer_calls"] == 1 == harness.real_calls
    assert accounting["native_evaluator_calls_before"] == 100
    assert (
        accounting["native_evaluator_calls_after"]
        == 100 + harness.real_calls
    )
    assert (
        accounting["native_evaluator_calls_after"]
        - accounting["native_evaluator_calls_before"]
        == harness.real_calls
    )
    resource = payload["resource"]
    assert resource.get("evaluator_counter_mode") == "REAL_NATIVE_COUNTER"
    lookup_errors = {
        key: value
        for key, value in resource.items()
        if "lookup_error" in key
    }
    assert lookup_errors, "result.resource lacks counter lookup_error field"
    assert all(
        value in (None, "") for value in lookup_errors.values()
    ), f"successful counter snapshot reported a lookup error: {lookup_errors}"


def test_p0_3_counter_lookup_failure_on_partial_path_is_explicit(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_boundary(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    payloads = _spy_result_payloads(monkeypatch)
    harness = _ProductionHarness(request, prepared)
    counter_calls = {"count": 0}
    failure_message = "wave16 synthetic partial counter query failure"

    def flaky_counter():
        counter_calls["count"] += 1
        if counter_calls["count"] == 1:
            return 100
        raise RuntimeError(failure_message)

    monitor = _EscalatingMonitor(limit_after_snapshots=4)
    with pytest.raises(Exception) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=harness.factory,
            native_evaluator_counter=flaky_counter,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert isinstance(excinfo.value, Sf1EntryError)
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
        key: value
        for key, value in resource.items()
        if "lookup_error" in key
    }
    assert lookup_errors, "result.resource lacks explicit counter lookup_error"
    assert any(
        failure_message in str(value) for value in lookup_errors.values()
    ), f"partial counter lookup failure is not explicit: {lookup_errors}"


def test_p0_3_mock_mode_counter_semantics_unchanged(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "ledger-mock-counter-control"
    approval = _approval(request, prepared, ledger_root=ledger_root)
    scorer, calls = mock_scorer()

    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=ledger_root,
        scorer_factory=lambda req: scorer,
        clock=fixed_clock,
        resource_monitor=FakeResourceMonitor(),
    )
    assert len(calls) == 4
    assert result.call_accounting["real_scorer_calls"] == 0
    assert result.call_accounting["native_evaluator_calls_before"] is None
    assert result.call_accounting["native_evaluator_calls_after"] is None
    verify_sf1_result_payload(result.to_dict())
