"""Independent Wave 6 tests for the real-scorer adapter and test seam.

No native extension, CASF file, scorer, or molecule operation is touched.
The only "scorer" here is an in-process Python fake; the only supervisor is a
fake callable that records the exact protocol arguments it receives.


NOTE (Wave 7): HISTORICAL_SOURCE_DRIFT. Wave 7 hardening restricts the
production worker allowlist to the approved native worker seam; the tests below
keep their assertions and only the seam literal was updated to the approved
module. The Wave 6 evidence bundle is unchanged (historical).
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter
from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from tests.unit.r7_sf_fixtures import SHA_A, SHA_B, SHA_D, SHA_F
from tests.unit.test_r7_independent_wave5_approval import _Harness


class _FakeSupervisor:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if not self.outcomes:
            return {"status": "ok", "payload": {}}
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _pose():
    return SimpleNamespace(proposal_fingerprint_sha256=SHA_A)


def _context(harness):
    return SimpleNamespace(fingerprint_sha256=harness.context.fingerprint_sha256)


def _test_double(harness, supervisor, scorer=None):
    calls = []

    def fake_scorer(pose, context):
        calls.append((pose, context))
        if scorer is not None:
            return scorer(pose, context)
        return entry.ScoreResult(42.0)

    request = harness.request()
    factory = adapter.build_test_double_scorer_factory(
        request,
        fake_scorer,
        supervisor,
        authority_input_receipt_sha256=SHA_A,
        expected_scorer_context_fingerprint_sha256=SHA_F,
    )
    return factory(request), calls


def _session(harness, tmp_path, **changes):
    defaults = dict(
        worker_module="betelgeuze_engine_v2.docking.external_real_scorer_worker",
        worker_attr="score_pose",
        native_extension_path=str(tmp_path / "extension.so"),
        cargo_lock_path=str(tmp_path / "Cargo.lock"),
        scorer_source_path=str(tmp_path / "scorer_v1.py"),
        authority_input_receipt_sha256=SHA_A,
        scorer_context_fingerprint_sha256=SHA_F,
        config_fingerprint_sha256=harness.context.scorer_config_sha256,
        backend_receipt={
            "receipt_sha256": harness.prepared.scorer_pin.backend_receipt.receipt_sha256
        },
        backend_receipt_sha256=None,
        scorer_kind=adapter.SCORER_KIND_REAL,
        native_called=True,
        payload_for_call=None,
    )
    defaults.update(changes)
    return SimpleNamespace(**defaults)


def _terms(harness, **changes):
    terms = {
        "proposal_fingerprint_sha256": SHA_A,
        "context_fingerprint_sha256": harness.context.fingerprint_sha256,
        "config_fingerprint_sha256": harness.context.scorer_config_sha256,
        "backend_receipt_sha256": harness.prepared.scorer_pin.backend_receipt.receipt_sha256,
        "total_score": 12.5,
        "typed_vdw": 1.0,
    }
    terms.update(changes)
    return terms


def _patched_identity(monkeypatch):
    monkeypatch.setattr(
        adapter,
        "verify_native_extension_identity",
        lambda **kwargs: {"identity": "synthetic"},
    )


def test_supervisor_constants_are_hard_caps():
    assert adapter.SF1_MAX_CALL_WALL_SECONDS == 60.0
    assert adapter.SF1_MAX_RSS_BYTES == 4 * 1024**3
    assert adapter.SUPERVISOR_STATUSES == {
        "ok",
        "timeout",
        "memory_exceeded",
        "crashed",
        "protocol_error",
        "limits_unavailable",
    }


def test_test_double_factory_attributes_and_authority_rejection(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = _FakeSupervisor([])
    request = harness.request()
    good = adapter.build_test_double_scorer_factory(
        request,
        lambda pose, context: entry.ScoreResult(1.0),
        supervisor,
        authority_input_receipt_sha256=SHA_A,
        expected_scorer_context_fingerprint_sha256=SHA_F,
    )
    assert good.is_test_double_seam is True
    assert good.is_test_double_factory is True
    assert good.request is request
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        adapter.build_test_double_scorer_factory(
            request,
            lambda pose, context: entry.ScoreResult(1.0),
            supervisor,
            authority_input_receipt_sha256=SHA_A,
            expected_scorer_context_fingerprint_sha256=SHA_A,
        )
    assert exc.value.code == "SCORER_CONTEXT_AUTHORITY_MISMATCH"


def test_test_double_factory_rejects_other_request_and_missing_supervisor(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = _FakeSupervisor([])
    request = harness.request()
    factory = adapter.build_test_double_scorer_factory(
        request,
        lambda pose, context: entry.ScoreResult(1.0),
        supervisor,
        authority_input_receipt_sha256=SHA_A,
        expected_scorer_context_fingerprint_sha256=SHA_F,
    )
    other = _Harness(tmp_path / "other")
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        factory(other.request())
    assert exc.value.code == "SCORER_LOADER_BLOCKED"
    no_supervisor = adapter.build_test_double_scorer_factory(
        request,
        lambda pose, context: entry.ScoreResult(1.0),
        None,
        authority_input_receipt_sha256=SHA_A,
        expected_scorer_context_fingerprint_sha256=SHA_F,
    )
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        no_supervisor(request)
    assert exc.value.code == "REAL_SCORER_GATE_MISSING"


def test_test_double_success_contract_and_provenance(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = _FakeSupervisor([{"status": "ok", "payload": {}}])
    scorer_fn, calls = _test_double(
        harness,
        supervisor,
        scorer=lambda pose, context: entry.ScoreResult(
            42.0, scorer_kind="mock", native_called=False
        ),
    )
    result = scorer_fn(_pose(), _context(harness))
    assert result.score == 42.0
    assert result.scorer_kind == "test_double"
    assert result.native_called is False
    assert result.native_effective_config_status == "NOT_VERIFIED"
    assert len(calls) == 1
    assert len(supervisor.calls) == 1
    call = supervisor.calls[0]
    assert (
        call["worker_module"]
        == "betelgeuze_engine_v2.docking.external_real_scorer_adapter"
    )
    assert call["worker_attr"] == "_test_double_worker"
    assert call["payload"]["test_double"] is True
    assert call["payload"]["proposal_fingerprint_sha256"] == SHA_A
    assert (
        call["payload"]["context_fingerprint_sha256"]
        == harness.context.fingerprint_sha256
    )
    assert call["wall_seconds"] == 60.0
    assert call["memory_bytes"] == 4 * 1024**3


@pytest.mark.parametrize(
    "status",
    ["timeout", "memory_exceeded", "crashed", "protocol_error", "limits_unavailable"],
)
def test_test_double_supervisor_failure_blocks_scorer(tmp_path, status):
    harness = _Harness(tmp_path)
    supervisor = _FakeSupervisor([{"status": status, "error": "injected"}])
    scorer_fn, calls = _test_double(harness, supervisor)
    with pytest.raises(adapter.RealScorerSupervisorError) as exc:
        scorer_fn(_pose(), _context(harness))
    assert exc.value.status == status
    assert exc.value.code == f"SUPERVISOR_{status.upper()}"
    assert calls == []


def test_test_double_supervisor_protocol_typeerror(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = lambda run, **kwargs: {"status": "ok"}  # noqa: E731
    scorer_fn, calls = _test_double(harness, supervisor)
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        scorer_fn(_pose(), _context(harness))
    assert exc.value.code == "SUPERVISOR_PROTOCOL_ERROR"
    assert calls == []


def test_test_double_supervisor_none_is_protocol_error(tmp_path):
    harness = _Harness(tmp_path)
    scorer_fn, calls = _test_double(harness, _FakeSupervisor([None]))
    with pytest.raises(adapter.RealScorerSupervisorError) as exc:
        scorer_fn(_pose(), _context(harness))
    assert exc.value.status == "protocol_error"
    assert exc.value.code == "SUPERVISOR_PROTOCOL_ERROR"
    assert calls == []


@pytest.mark.parametrize("missing", ["supervisor", "loader"])
def test_production_factory_missing_hooks(tmp_path, missing):
    harness = _Harness(tmp_path)
    supervisor = None if missing == "supervisor" else _FakeSupervisor([])
    loader = None if missing == "loader" else (lambda request: None)
    factory = adapter.build_production_scorer_factory(supervisor, loader)
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        factory(harness.request())
    assert exc.value.code == "REAL_SCORER_GATE_MISSING"


def test_production_factory_both_hooks_missing(tmp_path):
    harness = _Harness(tmp_path)
    factory = adapter.build_production_scorer_factory(None, None)
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        factory(harness.request())
    assert exc.value.code == "REAL_SCORER_GATE_MISSING"


def test_production_loader_exception_is_blocked(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = _FakeSupervisor([])

    def loader(request):
        raise RuntimeError("synthetic loader failure")

    factory = adapter.build_production_scorer_factory(supervisor, loader)
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        factory(harness.request())
    assert exc.value.code == "SCORER_LOADER_BLOCKED"
    assert supervisor.calls == []


def test_production_identity_missing_files_blocked(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = _FakeSupervisor([])
    factory = adapter.build_production_scorer_factory(
        supervisor, lambda request: _session(harness, tmp_path)
    )
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        factory(harness.request())
    assert exc.value.code == "SCORER_IDENTITY_UNAVAILABLE"
    assert supervisor.calls == []


def test_production_identity_mismatch_blocked(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = _FakeSupervisor([])
    session = _session(harness, tmp_path)
    for name in ("native_extension_path", "cargo_lock_path", "scorer_source_path"):
        with open(getattr(session, name), "wb") as handle:
            handle.write(b"not the reviewed file")
    factory = adapter.build_production_scorer_factory(
        supervisor, lambda request: session
    )
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        factory(harness.request())
    assert exc.value.code == "SCORER_IDENTITY_MISMATCH"
    assert supervisor.calls == []


def test_production_loader_missing_worker_fields(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = _FakeSupervisor([])
    session = _session(harness, tmp_path, worker_module=None, worker_attr=None)
    factory = adapter.build_production_scorer_factory(
        supervisor, lambda request: session
    )
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        factory(harness.request())
    assert exc.value.code == "SCORER_LOADER_BLOCKED"
    assert supervisor.calls == []


def test_production_success_provenance_and_worker_payload(tmp_path, monkeypatch):
    harness = _Harness(tmp_path)
    _patched_identity(monkeypatch)
    terms = _terms(harness)
    supervisor = _FakeSupervisor([{"status": "ok", "payload": {"score_terms": terms}}])
    session = _session(harness, tmp_path)
    factory = adapter.build_production_scorer_factory(
        supervisor, lambda request: session
    )
    scorer_fn = factory(harness.request())
    result = scorer_fn(_pose(), _context(harness))
    assert result.score == 12.5
    assert result.scoring_terms["total_score"] == 12.5
    assert result.proposal_fingerprint_sha256 == SHA_A
    assert result.context_fingerprint_sha256 == harness.context.fingerprint_sha256
    assert result.config_fingerprint_sha256 == harness.context.scorer_config_sha256
    assert result.config_fingerprint_source == "ScorerV1Terms.config_fingerprint_sha256"
    assert result.backend_receipt_sha256 == harness.prepared.scorer_pin.backend_receipt.receipt_sha256
    assert result.scorer_kind == adapter.SCORER_KIND_REAL
    assert result.native_called is True
    assert result.native_effective_config_status == "NOT_VERIFIED"
    assert (
        result.return_value_digest
        == hashlib.sha256(adapter._canonical_json({"score_terms": terms})).hexdigest()
    )
    call = supervisor.calls[0]
    assert call["worker_module"] == "betelgeuze_engine_v2.docking.external_real_scorer_worker"
    assert call["worker_attr"] == "score_pose"
    assert call["payload"]["proposal_fingerprint_sha256"] == SHA_A
    assert (
        call["payload"]["context_fingerprint_sha256"]
        == harness.context.fingerprint_sha256
    )
    assert call["payload"]["authority_input_receipt_sha256"] == SHA_A
    assert (
        call["payload"]["config_fingerprint_sha256"]
        == harness.context.scorer_config_sha256
    )
    assert call["payload"]["scorer_context_fingerprint_sha256"] == SHA_F
    assert call["wall_seconds"] == 60.0
    assert call["memory_bytes"] == 4 * 1024**3


def test_production_terms_binding_tamper_blocked(tmp_path, monkeypatch):
    harness = _Harness(tmp_path)
    _patched_identity(monkeypatch)
    terms = _terms(harness, proposal_fingerprint_sha256=SHA_B)
    supervisor = _FakeSupervisor([{"status": "ok", "payload": {"score_terms": terms}}])
    factory = adapter.build_production_scorer_factory(
        supervisor, lambda request: _session(harness, tmp_path)
    )
    scorer_fn = factory(harness.request())
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        scorer_fn(_pose(), _context(harness))
    assert exc.value.code == "SCORER_RETURN_CONTRACT_VIOLATION"


def test_production_missing_terms_blocked(tmp_path, monkeypatch):
    harness = _Harness(tmp_path)
    _patched_identity(monkeypatch)
    supervisor = _FakeSupervisor([{"status": "ok", "payload": {}}])
    factory = adapter.build_production_scorer_factory(
        supervisor, lambda request: _session(harness, tmp_path)
    )
    scorer_fn = factory(harness.request())
    with pytest.raises(adapter.RealScorerCallBlockedError) as exc:
        scorer_fn(_pose(), _context(harness))
    assert exc.value.code == "SCORER_RETURN_CONTRACT_VIOLATION"


def test_production_supervisor_failure_is_typed(tmp_path, monkeypatch):
    harness = _Harness(tmp_path)
    _patched_identity(monkeypatch)
    supervisor = _FakeSupervisor([{"status": "timeout", "error": "injected"}])
    factory = adapter.build_production_scorer_factory(
        supervisor, lambda request: _session(harness, tmp_path)
    )
    scorer_fn = factory(harness.request())
    with pytest.raises(adapter.RealScorerSupervisorError) as exc:
        scorer_fn(_pose(), _context(harness))
    assert exc.value.status == "timeout"
    assert exc.value.code == "SUPERVISOR_TIMEOUT"


def test_worker_placeholder_protocol():
    payload = {"test_double": True, "proposal_fingerprint_sha256": SHA_A}
    result = adapter._test_double_worker(payload)
    assert result["test_double"] is True
    assert result["accepted"] is True
    assert (
        result["payload_sha256"]
        == hashlib.sha256(adapter._canonical_json(payload)).hexdigest()
    )
