"""R7-SF Wave 7: native-worker seam through the production adapter and entry.

Every test uses the synthetic Wave 5 shared context, an in-process fake
supervisor that stands in for the isolated worker process, and synthetic
identity bytes.  No real scorer, native extension, CASF input, minimization,
or docking is loaded or executed.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter
from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking import external_real_scorer_worker as worker
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ScoreResult,
    Sf1ScorerError,
    run_approved_sf1_scoring,
)
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    SCORER_V1_BACKEND_RECEIPT_SCHEMA_ID,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    FAILED_CALL,
    FAILED_PRE_CALL,
    PersistentScoringCallLedger,
    ScoringRunnerError,
)
from tests.unit.r7_sf_fixtures import SHA_A, SHA_F
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_execution_approval,
    make_request,
)

TERM_VALUES = {
    "typed_vdw": -1.5,
    "electrostatics": 0.5,
    "directional_hbond": -0.25,
    "hydrophobic_contact": -0.75,
    "desolvation_proxy": 0.75,
    "torsion_energy": 0.25,
    "ligand_strain": 0.5,
    "weak_pocket_prior": 0.0,
}
TERM_TOTAL = sum(TERM_VALUES.values())
COUNT_FIELDS = worker._TERM_COUNT_FIELDS


def _projected_receipt(pin):
    receipt = pin.backend_receipt
    projection = {
        "schema_id": SCORER_V1_BACKEND_RECEIPT_SCHEMA_ID,
        "backend": receipt.backend,
        "backend_version": receipt.backend_version,
        "implementation_source_sha256": receipt.implementation_source_sha256,
        "options_fingerprint_sha256": receipt.options_fingerprint_sha256,
        "extension_sha256": receipt.extension_sha256,
        "cargo_lock_sha256": receipt.cargo_lock_sha256,
        "rustc_version": receipt.rustc_version,
        "target_triple": receipt.target_triple,
        "build_flags": list(receipt.build_flags),
        "implicit_fallback_allowed": False,
    }
    return {**projection, "receipt_sha256": receipt.receipt_sha256}


def _session(request, tmp_path):
    pin = request.prepared_target.scorer_pin
    receipt = _projected_receipt(pin)
    return SimpleNamespace(
        worker_module=worker.WORKER_MODULE,
        worker_attr=worker.WORKER_ATTR,
        native_extension_path=str(tmp_path / "fake_extension.so"),
        cargo_lock_path=str(tmp_path / "Cargo.lock"),
        scorer_source_path=str(tmp_path / "scorer_v1.py"),
        authority_input_receipt_sha256=SHA_A,
        scorer_context_fingerprint_sha256=pin.scorer_context_fingerprint_sha256,
        config_fingerprint_sha256=request.prepared_target.context.scorer_config_sha256,
        backend_receipt=receipt,
        backend_receipt_sha256=receipt["receipt_sha256"],
        scorer_kind=adapter.SCORER_KIND_REAL,
        native_called=True,
        payload_for_call=None,
    )


def _terms_document(
    *,
    proposal: str,
    context: str,
    config: str,
    backend_receipt: str,
    authority: str,
) -> dict:
    doc = {
        "schema_id": worker._SCORER_V1_TERMS_SCHEMA_ID,
        "score_id": worker._SCORER_V1_SCORE_ID,
        "proposal_fingerprint_sha256": proposal,
        "authority_input_receipt_sha256": authority,
        "context_fingerprint_sha256": context,
        "config_fingerprint_sha256": config,
        "backend_receipt_sha256": backend_receipt,
        "total_score": TERM_TOTAL,
    }
    for name, value in TERM_VALUES.items():
        doc[name] = value
    floats = {**TERM_VALUES, "total_score": TERM_TOTAL}
    for name, value in floats.items():
        doc[f"{name}_binary64_hex"] = float(value).hex()
    for name in COUNT_FIELDS:
        doc[name] = 0
    for name in ("calibrated", "scientifically_validated", "claim_safe"):
        doc[name] = False
    projection = {
        "schema_id": doc["schema_id"],
        "score_id": doc["score_id"],
        **{
            name: doc[name]
            for name in (
                "proposal_fingerprint_sha256",
                "authority_input_receipt_sha256",
                "context_fingerprint_sha256",
                "config_fingerprint_sha256",
                "backend_receipt_sha256",
            )
        },
        **{f"{name}_binary64_hex": doc[f"{name}_binary64_hex"] for name in floats},
        **{name: doc[name] for name in COUNT_FIELDS},
        "calibrated": False,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    doc["receipt_sha256"] = worker._sha256_json(projection)
    return doc


def _resign(response):
    response["result_digest_sha256"] = worker._sha256_json(
        {k: v for k, v in response.items() if k != "result_digest_sha256"}
    )


def _strict_response(request, payload, *, session):
    pin = request.prepared_target.scorer_pin
    context = request.prepared_target.context
    receipt = session.backend_receipt
    terms = _terms_document(
        proposal=payload["proposal_fingerprint_sha256"],
        context=payload["context_fingerprint_sha256"],
        config=payload["config_fingerprint_sha256"],
        backend_receipt=receipt["receipt_sha256"],
        authority=payload["authority_input_receipt_sha256"],
    )
    response = {
        "contract": worker.WORKER_RESPONSE_CONTRACT,
        "worker_module": worker.WORKER_MODULE,
        "worker_attr": worker.WORKER_ATTR,
        "scorer_id": context.scorer_id,
        "scorer_version": context.scorer_version,
        "proposal_fingerprint_sha256": payload["proposal_fingerprint_sha256"],
        "context_fingerprint_sha256": payload["context_fingerprint_sha256"],
        "config_fingerprint_sha256": payload["config_fingerprint_sha256"],
        "backend_receipt_sha256": receipt["receipt_sha256"],
        "authority_input_receipt_sha256": payload["authority_input_receipt_sha256"],
        "scorer_context_fingerprint_sha256": (
            pin.scorer_context_fingerprint_sha256
            if payload.get("scorer_context_fingerprint_sha256") is None
            else payload["scorer_context_fingerprint_sha256"]
        ),
        "score_terms": terms,
        "total_score": terms["total_score"],
        "backend_receipt": receipt,
    }
    _resign(response)
    return response


class SyntheticWorkerSupervisor:
    """In-process stand-in for the isolated real worker process.

    It never imports the real scorer.  It validates the adapter request shape,
    produces the same strict response contract the real worker produces, and
    can be switched to a timeout/crash outcome or a response mutation.
    """

    def __init__(
        self,
        request,
        *,
        session=None,
        outcome: str = "ok",
        mutate=None,
    ):
        self.request = request
        self.session = session
        self.outcome = outcome
        self.mutate = mutate
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.outcome == "timeout":
            return {
                "status": "timeout",
                "started": True,
                "error": "synthetic worker wall limit",
            }
        if self.outcome == "crashed":
            return {
                "status": "crashed",
                "started": True,
                "error": "synthetic worker crash",
            }
        if self.outcome == "limits_unavailable":
            return {
                "status": "limits_unavailable",
                "started": False,
                "error": "synthetic limits unavailable",
            }
        assert self.session is not None
        response = _strict_response(
            self.request, kwargs["payload"], session=self.session
        )
        if self.mutate is not None:
            self.mutate(response)
        return {"status": "ok", "payload": response, "started": True}


def _setup(tmp_path, name, *, outcome="ok", mutate=None, session_overrides=None):
    directory = tmp_path / name
    directory.mkdir(parents=True, exist_ok=True)
    request, _prepared, _shared = make_request(directory)
    root = directory / "ledger"
    approval = make_execution_approval(
        request, request.prepared_target, ledger_root=root
    )
    session = _session(request, directory)
    if session_overrides:
        for key, value in session_overrides.items():
            setattr(session, key, value)
    supervisor = SyntheticWorkerSupervisor(
        request, session=session, outcome=outcome, mutate=mutate
    )
    return request, approval, session, supervisor, root


def _run(tmp_path, name, monkeypatch, **kwargs):
    request, approval, session, supervisor, root = _setup(
        tmp_path, name, **kwargs
    )
    monkeypatch.setattr(
        adapter,
        "verify_native_extension_identity",
        lambda **ignored: {
            "native_extension": "synthetic-extension",
            "cargo_lock": "synthetic-cargo",
            "scorer_source": "synthetic-source",
        },
    )
    counter_state = {"calls": 0, "reads": 0}
    accepted_path = kwargs.get("outcome", "ok") == "ok" and kwargs.get("mutate") is None

    def native_counter() -> int:
        counter_state["reads"] += 1
        return len(supervisor.calls) if accepted_path else 0

    ledger = PersistentScoringCallLedger(root)
    result = None
    error = None
    try:
        result = run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            supervisor=supervisor,
            scorer_loader=lambda _request: session,
            native_evaluator_counter=native_counter,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    except Exception as exc:  # noqa: BLE001 - tests inspect the raised error
        error = exc
    claim = ledger.used_approvals[0]
    try:
        payload = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    except ScoringRunnerError:
        # A failure before the first started call publishes no partial result.
        payload = None
    return {
        "request": request,
        "approval": approval,
        "session": session,
        "supervisor": supervisor,
        "root": root,
        "ledger": ledger,
        "result": result,
        "error": error,
        "payload": payload,
        "native_counter": counter_state,
    }


def _accounting(run):
    return run["payload"]["call_accounting"]


def test_production_path_accepts_synthetic_worker_and_counts_exactly(
    tmp_path, monkeypatch
):
    run = _run(tmp_path, "accepted", monkeypatch)
    assert run["error"] is None
    result = run["result"]
    assert result is not None
    assert result.call_accounting["calls_reserved"] == 4
    assert result.call_accounting["calls_started"] == 4
    assert result.call_accounting["calls_completed"] == 4
    assert result.call_accounting["calls_failed"] == 0
    assert result.call_accounting["calls_not_run"] == 0
    assert result.call_accounting["calls_budget_consumed"] == 4
    assert result.call_accounting["calls_pre_call_blocked"] == 0
    assert result.call_accounting["calls_contract_violations"] == 0
    assert result.call_accounting["real_scorer_calls"] == 4
    assert result.call_accounting["native_evaluator_calls_before"] == 0
    assert result.call_accounting["native_evaluator_calls_after"] == 4
    assert run["native_counter"]["reads"] >= 2
    assert len(run["supervisor"].calls) == 4
    assert len(run["payload"]["rows"]) == 4
    for row in run["payload"]["rows"]:
        assert row["scorer_kind"] == "ChemistryPoseScorerV1"
        assert row["native_called"] is True
        assert row["scoring_terms"]["total_score"] == TERM_TOTAL
        assert row["scoring_terms"]["typed_vdw"] == TERM_VALUES["typed_vdw"]
    assert run["payload"]["summary"]["failed"] == 0
    assert run["payload"]["summary"]["not_run"] == 0
    assert not any(run["ledger"].failure_class_counts().values())
    # The adapter supplied the approved supervisor protocol, including the
    # legacy memory_bytes keyword whose value is an address-space cap.
    for call in run["supervisor"].calls:
        assert call["worker_module"] == worker.WORKER_MODULE
        assert call["worker_attr"] == worker.WORKER_ATTR
        assert call["memory_bytes"] == adapter.SF1_MAX_ADDRESS_SPACE_BYTES
        assert call["wall_seconds"] <= adapter.SF1_MAX_CALL_WALL_SECONDS


@pytest.mark.parametrize(
    "worker_module",
    (
        "synthetic.worker",
        "tests.mock_worker",
        "fake.worker",
        "stub.worker",
        "dummy.worker",
        "betelgeuze_engine_v2.docking.external_real_scorer_worker.mock",
        "betelgeuze_engine_v2.docking.other_worker",
    ),
)
def test_mock_or_unapproved_worker_module_is_rejected_before_scoring(
    tmp_path, monkeypatch, worker_module
):
    run = _run(
        tmp_path,
        f"rejected-{worker_module.replace('.', '-').replace('/', '-')}",
        monkeypatch,
        session_overrides={"worker_module": worker_module},
    )
    error = run["error"]
    assert isinstance(error, adapter.RealScorerCallBlockedError)
    assert error.code == "SCORER_WORKER_NOT_APPROVED"
    assert run["supervisor"].calls == []
    assert run["payload"] is None
    assert len(run["ledger"].entries) == 1
    entry = run["ledger"].entries[0]
    assert entry.status == "FAILED"
    assert entry.error_code == "REAL_SCORER_CALL_BLOCKED"
    assert run["ledger"].failure_class_counts().get(FAILED_PRE_CALL) == 1


def test_address_space_cap_and_observed_rss_are_distinct_metrics():
    """The 4 GiB RLIMIT_AS cap is not the observed-RSS monitor limit."""

    assert entry.SF1_MAX_ADDRESS_SPACE_BYTES == 4 * 1024**3
    assert entry.SF1_MAX_RSS_BYTES == 4 * 1024**3
    assert entry.SF1_MAX_OBSERVED_RSS_BYTES == 4 * 1024**3
    assert adapter.SF1_MAX_ADDRESS_SPACE_BYTES == entry.SF1_MAX_ADDRESS_SPACE_BYTES
    # Legacy adapter alias remains for Wave 6 callers but documents the cap.
    assert adapter.SF1_MAX_RSS_BYTES == adapter.SF1_MAX_ADDRESS_SPACE_BYTES
    assert "RLIMIT_AS" in (entry.__doc__ or "")


@pytest.mark.parametrize(
    "overrides",
    (
        {"scorer_kind": adapter.SCORER_KIND_TEST_DOUBLE},
        {"native_called": False},
        {"worker_attr": "mock_score"},
        {"config_fingerprint_sha256": "0" * 64},
    ),
)
def test_unapproved_session_identity_is_rejected_before_scoring(
    tmp_path, monkeypatch, overrides
):
    run = _run(
        tmp_path,
        "session-reject-" + next(iter(overrides)).replace("_", "-"),
        monkeypatch,
        session_overrides=overrides,
    )
    error = run["error"]
    assert isinstance(error, adapter.RealScorerCallBlockedError)
    assert error.code in {
        "SCORER_WORKER_NOT_APPROVED",
        "SCORER_CONTEXT_AUTHORITY_MISMATCH",
    }
    assert run["supervisor"].calls == []
    assert run["payload"] is None
    entry = run["ledger"].entries[0]
    assert entry.status == "FAILED"
    assert entry.error_code == "REAL_SCORER_CALL_BLOCKED"
    assert run["ledger"].failure_class_counts().get(FAILED_PRE_CALL) == 1


def _mutate_terms_value(response):
    response["score_terms"]["typed_vdw"] = 123.0


def _mutate_terms_total_mismatch(response):
    response["total_score"] = 999.0


def _mutate_terms_receipt(response):
    response["score_terms"]["receipt_sha256"] = "0" * 64


def _mutate_missing_terms(response):
    del response["score_terms"]
    del response["total_score"]


def _mutate_backend_receipt_version(response):
    response["backend_receipt"]["backend_version"] = "tampered"


def _mutate_backend_receipt_missing(response):
    del response["backend_receipt"]


def _mutate_proposal_fingerprint(response):
    response["proposal_fingerprint_sha256"] = "0" * 64
    response["score_terms"]["proposal_fingerprint_sha256"] = "0" * 64


def _mutate_context_fingerprint(response):
    response["context_fingerprint_sha256"] = "0" * 64
    response["score_terms"]["context_fingerprint_sha256"] = "0" * 64


def _mutate_config_fingerprint(response):
    response["config_fingerprint_sha256"] = "0" * 64
    response["score_terms"]["config_fingerprint_sha256"] = "0" * 64


WORKER_RESPONSE_TAMPERS = (
    ("tampered-term", _mutate_terms_value),
    ("total-mismatch", _mutate_terms_total_mismatch),
    ("terms-receipt", _mutate_terms_receipt),
    ("missing-terms", _mutate_missing_terms),
    ("receipt-version", _mutate_backend_receipt_version),
    ("receipt-missing", _mutate_backend_receipt_missing),
    ("proposal", _mutate_proposal_fingerprint),
    ("context", _mutate_context_fingerprint),
    ("config", _mutate_config_fingerprint),
)


@pytest.mark.parametrize(("name", "mutate"), WORKER_RESPONSE_TAMPERS)
def test_tampered_worker_payload_is_rejected_and_accounted(
    tmp_path, monkeypatch, name, mutate
):
    def mutate_and_resign(response):
        mutate(response)
        _resign(response)

    run = _run(
        tmp_path,
        f"tamper-{name}",
        monkeypatch,
        mutate=mutate_and_resign,
    )
    error = run["error"]
    assert isinstance(error, adapter.RealScorerCallBlockedError)
    assert error.code == "SCORER_RETURN_CONTRACT_VIOLATION"
    assert getattr(error, "worker_started", False) is True
    assert len(run["supervisor"].calls) == 1
    accounting = _accounting(run)
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 1
    assert accounting["calls_completed"] == 0
    assert accounting["calls_failed"] == 1
    assert accounting["calls_not_run"] == 3
    assert accounting["calls_budget_consumed"] == 1
    assert accounting["calls_pre_call_blocked"] == 0
    assert accounting["real_scorer_calls"] == 0
    assert accounting["calls_contract_violations"] == 1
    assert accounting["native_evaluator_calls_after"] == 0
    assert len(run["payload"]["rows"]) == 1
    row = run["payload"]["rows"][0]
    assert row["call_attempted"] is True
    assert row["error_code"] == "SCORER_RETURN_CONTRACT_VIOLATION"
    assert row["scorer_kind"] == "ChemistryPoseScorerV1"
    assert row["native_called"] is False
    assert run["ledger"].failure_class_counts().get(FAILED_CALL) == 1
    assert run["ledger"].entries[0].error_code == "SCORER_RETURN_CONTRACT_VIOLATION"


@pytest.mark.parametrize("outcome", ("timeout", "crashed"))
def test_supervisor_timeout_or_crash_preserves_call_state_and_accounting(
    tmp_path, monkeypatch, outcome
):
    run = _run(tmp_path, outcome, monkeypatch, outcome=outcome)
    error = run["error"]
    assert isinstance(error, adapter.RealScorerSupervisorError)
    assert error.status == outcome
    assert error.worker_started is True
    assert len(run["supervisor"].calls) == 1
    accounting = _accounting(run)
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 1
    assert accounting["calls_completed"] == 0
    assert accounting["calls_failed"] == 1
    assert accounting["calls_not_run"] == 3
    assert accounting["calls_budget_consumed"] == 1
    assert accounting["calls_pre_call_blocked"] == 0
    assert accounting["real_scorer_calls"] == 0
    assert accounting["calls_contract_violations"] == 0
    assert accounting["native_evaluator_calls_before"] == 0
    assert accounting["native_evaluator_calls_after"] == 0
    assert len(run["payload"]["rows"]) == 1
    row = run["payload"]["rows"][0]
    assert row["call_attempted"] is True
    assert row["error_code"] == "SCORER_RAISED"
    assert row["scorer_kind"] == "ChemistryPoseScorerV1"
    assert row["native_called"] is False
    assert run["ledger"].entries[0].status == "FAILED"
    assert run["ledger"].failure_class_counts().get(FAILED_CALL) == 1


def test_timeout_before_worker_started_is_reclassified_as_pre_call_blocked(
    tmp_path, monkeypatch
):
    run = _run(tmp_path, "limits-unavailable", monkeypatch, outcome="limits_unavailable")
    error = run["error"]
    assert isinstance(error, adapter.RealScorerSupervisorError)
    assert error.status == "limits_unavailable"
    assert error.worker_started is False
    accounting = _accounting(run)
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 0
    assert accounting["calls_completed"] == 0
    assert accounting["calls_failed"] == 0
    assert accounting["calls_not_run"] == 3
    assert accounting["calls_budget_consumed"] == 0
    assert accounting["calls_pre_call_blocked"] == 1
    assert accounting["real_scorer_calls"] == 0
    assert len(run["payload"]["rows"]) == 1
    assert run["payload"]["rows"][0]["call_attempted"] is False
    assert run["payload"]["rows"][0]["error_code"] == "REAL_SCORER_CALL_BLOCKED"
    assert run["payload"]["rows"][0]["native_called"] is False
    assert run["ledger"].failure_class_counts().get(FAILED_PRE_CALL) == 1


def test_runtime_mock_result_in_production_factory_is_refused(tmp_path, monkeypatch):
    """A factory claiming the production seam cannot return a mock ScoreResult."""

    request, approval, _session_obj, _supervisor, root = _setup(
        tmp_path, "mock-result"
    )
    monkeypatch.setattr(
        adapter,
        "verify_native_extension_identity",
        lambda **ignored: {
            "native_extension": "synthetic-extension",
            "cargo_lock": "synthetic-cargo",
            "scorer_source": "synthetic-source",
        },
    )

    def mock_result_scorer(pose, context):
        del pose, context
        return ScoreResult(
            score=-1.0,
            scorer_kind="mock",
            native_called=False,
            proposal_fingerprint_sha256="b" * 64,
            context_fingerprint_sha256=request.prepared_target.context.fingerprint_sha256,
        )

    def factory(_request):
        return mock_result_scorer

    factory.is_production_seam = True
    with pytest.raises(Sf1ScorerError) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=factory,
            native_evaluator_counter=lambda: 0,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert excinfo.value.code == "SCORE_CONTRACT_VIOLATION"
    ledger = PersistentScoringCallLedger(root)
    claim = ledger.used_approvals[0]
    payload = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 1
    assert accounting["calls_failed"] == 1
    assert accounting["calls_completed"] == 0
    assert accounting["calls_not_run"] == 3
    assert accounting["calls_budget_consumed"] == 1
    assert accounting["calls_contract_violations"] == 1
    assert accounting["real_scorer_calls"] == 0
    assert accounting["native_evaluator_calls_after"] == 0
    row = payload["rows"][0]
    assert row["error_code"] == "SCORE_CONTRACT_VIOLATION"
    assert row["native_called"] is False
    assert row["scorer_kind"] == "ChemistryPoseScorerV1"
    assert ledger.failure_class_counts().get(FAILED_CALL) == 1


def test_explicit_test_double_seam_is_allowed_and_marked_test_double(
    tmp_path, monkeypatch
):
    """Mock results are accepted only through the distinct test-double seam."""

    request, _prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, request.prepared_target)
    calls = []

    def gate_supervisor(**kwargs):
        calls.append(kwargs)
        return {"status": "ok", "payload": {"test_double": True}}

    def mock_scorer(pose, context):
        del pose, context
        return ScoreResult(
            score=-1.0,
            scorer_kind="mock",
            proposal_fingerprint_sha256="b" * 64,
            context_fingerprint_sha256=request.prepared_target.context.fingerprint_sha256,
        )

    factory = adapter.build_test_double_scorer_factory(
        request,
        mock_scorer,
        gate_supervisor,
        SHA_A,
        SHA_F,
    )
    assert factory.is_test_double_seam is True
    root = tmp_path / "ledger"
    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=root,
        scorer_factory=factory,
        supervisor=gate_supervisor,
        native_evaluator_counter=lambda: 0,
        clock=fixed_clock,
        resource_monitor=FakeResourceMonitor(),
    )
    assert result.call_accounting["calls_completed"] == 4
    assert result.call_accounting["real_scorer_calls"] == 0
    assert result.call_accounting["native_evaluator_calls_before"] == 0
    assert result.call_accounting["native_evaluator_calls_after"] == 0
    assert len(calls) == 4
    for call in calls:
        assert call["worker_module"] == (
            "betelgeuze_engine_v2.docking.external_real_scorer_adapter"
        )
        assert call["worker_attr"] == "_test_double_worker"
        assert call["payload"]["test_double"] is True
    ledger = PersistentScoringCallLedger(root)
    claim = ledger.used_approvals[0]
    payload = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    for row in payload["rows"]:
        assert row["scorer_kind"] == "test_double"
        assert row["native_called"] is False


def test_plain_mock_factory_with_real_hooks_is_refused_before_the_ledger(
    tmp_path,
):
    request, _prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, request.prepared_target)

    def mock_scorer(pose, context):
        del pose, context
        return ScoreResult(score=-1.0)

    with pytest.raises(Exception) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=lambda _request: mock_scorer,
            supervisor=lambda **kwargs: {"status": "ok", "payload": {}},
            scorer_loader=lambda _r: _session(request, tmp_path),
            native_evaluator_counter=lambda: 0,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert getattr(excinfo.value, "code", None) == "MOCK_REAL_MIXING"
    assert not (tmp_path / "ledger").exists()


def _fake_identity_pin(*, source: str, extension: str, cargo: str, others: str = "1" * 64):
    native = SimpleNamespace(
        extension_sha256=extension,
        cargo_lock_sha256=cargo,
        extension_module="betelgeuze_engine_v2_native",
    )
    receipt = SimpleNamespace(
        implementation_source_sha256=source,
        verify_against_native=lambda _native: None,
    )
    return SimpleNamespace(
        implementation_source_sha256=source,
        native_extension=native,
        backend_receipt=receipt,
        scorer_id=others,
        scorer_version=others,
        scorer_config_sha256=others,
        scorer_context_fingerprint_sha256=others,
    )


@pytest.mark.parametrize("mismatch", ("source", "extension", "cargo"))
def test_worker_validate_identity_rejects_pinned_sha_mismatch(
    monkeypatch, mismatch
):
    pin = _fake_identity_pin(
        source="a" * 64, extension="b" * 64, cargo="c" * 64
    )
    expected = {
        "source": "a" * 64,
        "extension": "b" * 64,
        "cargo": "c" * 64,
    }
    expected[mismatch] = "0" * 64
    monkeypatch.setattr(worker, "_reconstruct_pin", lambda _doc: pin)
    with pytest.raises(worker.NativeScorerWorkerError) as excinfo:
        worker._validate_identity(
            payload={"scorer_pin": {}},
            context=SimpleNamespace(),
            scorer_module=SimpleNamespace(),
            verify_files=False,
            expected_identity=(
                expected["source"],
                expected["extension"],
                expected["cargo"],
            ),
            config_obj=SimpleNamespace(),
            receipt_obj=SimpleNamespace(),
            options_obj=SimpleNamespace(),
        )
    assert excinfo.value.code == "WORKER_IDENTITY_MISMATCH"
