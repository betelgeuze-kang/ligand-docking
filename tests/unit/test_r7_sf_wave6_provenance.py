"""R7-SF Wave 6: score result provenance through the real adapter path.

Synthetic only: the native-evaluator counter and supervisor are in-process
fakes, and the file-identity gate is patched with fixed hashes.  No native
extension, CASF input, molecule operation or real scorer is executed.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    run_approved_sf1_scoring,
)
from betelgeuze_engine_v2.docking.external_real_scorer_adapter import (
    RealScorerSession,
    build_production_scorer_factory,
)
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    prepare_candidate_scoring_inputs,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_execution_approval,
    make_request,
)

SHA_AUTHORITY = "a" * 64


def _production_ledger_root(monkeypatch, base):
    """Classify this test's ledger root as a production binding store."""

    boundary = base / "unrelated-temp-root"
    boundary.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(boundary))
    return base / "ledger"


def _canonical_sha256(payload: object) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _session(request, tmp_path) -> RealScorerSession:
    prepared = request.prepared_target
    pin = prepared.scorer_pin
    identity_dir = tmp_path / "adapter_identity"
    identity_dir.mkdir(parents=True, exist_ok=True)
    extension = identity_dir / "synthetic_extension.so"
    cargo_lock = identity_dir / "Cargo.lock"
    source = identity_dir / "scorer_source.py"
    extension.write_bytes(b"synthetic extension bytes")
    cargo_lock.write_bytes(b"synthetic cargo lock")
    source.write_bytes(b"# synthetic scorer source\n")
    receipt = {"receipt_sha256": pin.backend_receipt.receipt_sha256}
    return RealScorerSession(
        worker_module="betelgeuze_engine_v2.docking.external_real_scorer_worker",
        worker_attr="score_pose",
        native_extension_path=str(extension),
        cargo_lock_path=str(cargo_lock),
        scorer_source_path=str(source),
        authority_input_receipt_sha256=SHA_AUTHORITY,
        scorer_context_fingerprint_sha256=pin.scorer_context_fingerprint_sha256,
        config_fingerprint_sha256=prepared.context.scorer_config_sha256,
        backend_receipt=receipt,
        backend_receipt_sha256=receipt["receipt_sha256"],
    )


def _run(tmp_path, monkeypatch):
    request, prepared_target, _shared = make_request(tmp_path)
    root = _production_ledger_root(monkeypatch, tmp_path)
    approval = make_execution_approval(
        request, request.prepared_target, ledger_root=root
    )
    session = _session(request, tmp_path)
    monkeypatch.setattr(
        adapter, "verify_native_extension_identity", lambda **_kwargs: {"patched": True}
    )
    observed: dict[str, object] = {"calls": 0, "terms": []}

    def supervisor(
        *, worker_module, worker_attr, payload, wall_seconds, memory_bytes
    ):
        del worker_module, worker_attr, wall_seconds, memory_bytes
        index = int(observed["calls"]) + 1
        observed["calls"] = index
        terms = {
            "proposal_fingerprint_sha256": payload["proposal_fingerprint_sha256"],
            "context_fingerprint_sha256": payload["context_fingerprint_sha256"],
            "config_fingerprint_sha256": payload["config_fingerprint_sha256"],
            "authority_input_receipt_sha256": payload[
                "authority_input_receipt_sha256"
            ],
            "backend_receipt_sha256": session.backend_receipt_sha256,
            "typed_vdw": -1.0 - index,
            "electrostatics": -0.5 * index,
            "directional_hbond": -0.25,
            "hydrophobic_contact": -0.125,
            "desolvation_proxy": -0.0625,
            "torsion_energy": 0.03125,
            "ligand_strain": 0.015625,
            "weak_pocket_prior": -0.0078125,
            "total_score": -1.5 * index,
        }
        observed["terms"].append(terms)
        payload_out = {"score_terms": terms, "extra": f"call-{index}"}
        observed.setdefault("payloads", []).append(payload_out)
        return SimpleNamespace(status="ok", payload=payload_out, started=True)

    counter = {"value": 0}
    original_supervisor = supervisor

    def counting_supervisor(**kwargs):
        outcome = original_supervisor(**kwargs)
        counter["value"] += 1
        return outcome

    def read_counter():
        return counter["value"]

    factory = build_production_scorer_factory(counting_supervisor, lambda _request: session)
    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=root,
        scorer_factory=factory,
        supervisor=counting_supervisor,
        scorer_loader=lambda _request: session,
        native_evaluator_counter=read_counter,
        clock=fixed_clock,
        resource_monitor=FakeResourceMonitor(),
    )
    return result, request, observed, session, counter


def test_real_adapter_result_preserves_terms_and_provenance(tmp_path, monkeypatch):
    result, request, observed, session, counter = _run(tmp_path, monkeypatch)
    assert result.call_accounting["calls_reserved"] == 4
    assert result.call_accounting["calls_started"] == 4
    assert result.call_accounting["calls_completed"] == 4
    assert result.call_accounting["calls_failed"] == 0
    assert result.call_accounting["calls_not_run"] == 0
    assert result.call_accounting["real_scorer_calls"] == 4
    assert result.call_accounting["native_evaluator_calls_before"] == 0
    assert result.call_accounting["native_evaluator_calls_after"] == 4
    assert result.real_scorer_calls == 4
    assert observed["calls"] == 4
    assert counter["value"] == 4
    assert len(result.rows) == 4

    prepared_by_candidate = {
        prepared.candidate_id: prepared
        for prepared in prepare_candidate_scoring_inputs(
            request.candidates, request.prepared_target
        )
    }
    for index, (row, produced_terms, payload_out) in enumerate(
        zip(result.rows, observed["terms"], observed["payloads"]), start=1
    ):
        prepared = prepared_by_candidate[row.candidate_id]
        assert row.score_status == "SCORED"
        assert row.score == produced_terms["total_score"] == -1.5 * index
        assert row.scoring_terms == produced_terms
        assert row.scoring_terms["typed_vdw"] == -1.0 - index
        assert row.proposal_fingerprint_sha256 == prepared.proposal_fingerprint_sha256
        assert row.context_fingerprint_sha256 == prepared.context_fingerprint_sha256
        assert row.config_fingerprint_sha256 == (
            request.prepared_target.context.scorer_config_sha256
        )
        assert row.config_fingerprint_source == (
            "ScorerV1Terms.config_fingerprint_sha256"
        )
        assert row.backend_receipt == session.backend_receipt
        assert row.backend_receipt_sha256 == session.backend_receipt_sha256
        assert row.scorer_kind == "ChemistryPoseScorerV1"
        assert row.native_called is True
        assert row.real_scorer_called is True
        assert row.return_value_digest == _canonical_sha256(payload_out)
        assert row.native_effective_config_status == "NOT_VERIFIED"
        assert row.scorer_context_fingerprint_sha256 == (
            session.scorer_context_fingerprint_sha256
        )
        assert row.authority_input_receipt_sha256 == SHA_AUTHORITY


def test_result_payload_reloads_scoring_terms(tmp_path, monkeypatch):
    result, _request, _observed, _session_obj, _counter = _run(
        tmp_path, monkeypatch
    )
    from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
        verify_sf1_result_payload,
    )

    payload = result.to_dict()
    verify_sf1_result_payload(payload)
    reloaded = payload["rows"]
    assert len(reloaded) == 4
    for original, row in zip(result.rows, reloaded):
        assert row["score"] == original.score
        assert row["scoring_terms"] == dict(original.scoring_terms)
        assert row["proposal_fingerprint_sha256"] == original.proposal_fingerprint_sha256
        assert row["context_fingerprint_sha256"] == original.context_fingerprint_sha256
        assert row["config_fingerprint_source"] == original.config_fingerprint_source
        assert row["backend_receipt"] == original.backend_receipt
        assert row["scorer_kind"] == "ChemistryPoseScorerV1"
        assert row["native_called"] is True
        assert row["return_value_digest"] == original.return_value_digest
        assert row["native_effective_config_readback"] == "NOT_VERIFIED"


def _production_environment(request, monkeypatch):
    monkeypatch.setattr(
        adapter, "verify_native_extension_identity", lambda **_kwargs: {"patched": True}
    )
    session = _session(request, request_identity_dir(request))
    return session


def request_identity_dir(request):
    # The prepared pin's synthetic source file lives beside the request files;
    # use a dedicated directory for the adapter's identity files.
    from pathlib import Path

    return Path(request.prepared_target.scorer_pin.scorer_source_path).parent / "identity"


def _ledger_payload(root):
    from betelgeuze_engine_v2.docking.external_scoring_runner import (
        PersistentScoringCallLedger,
    )

    ledger = PersistentScoringCallLedger(root)
    claim = ledger.used_approvals[0]
    return ledger, ledger.load_result(claim.approval_digest_sha256, claim.run_id)


def test_post_worker_return_contract_failure_is_started_not_precall(tmp_path, monkeypatch):
    from betelgeuze_engine_v2.docking.external_real_scorer_adapter import (
        RealScorerCallBlockedError,
    )

    request_dir = tmp_path / "post-worker"
    request_dir.mkdir(parents=True, exist_ok=True)
    request, _prepared, _shared = make_request(request_dir)
    root = _production_ledger_root(monkeypatch, tmp_path)
    approval = make_execution_approval(
        request, request.prepared_target, ledger_root=root
    )
    session = _production_environment(request, monkeypatch)

    def supervisor(**_kwargs):
        return SimpleNamespace(
            status="ok", payload={"not": "score terms"}, started=True
        )

    factory = build_production_scorer_factory(supervisor, lambda _request: session)
    with pytest.raises(RealScorerCallBlockedError) as exc:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=factory,
            supervisor=supervisor,
            scorer_loader=lambda _request: session,
            native_evaluator_counter=lambda: 0,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert exc.value.code == "SCORER_RETURN_CONTRACT_VIOLATION"
    assert getattr(exc.value, "worker_started", False) is True
    _ledger, payload = _ledger_payload(root)
    from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
        verify_sf1_result_payload,
    )

    verify_sf1_result_payload(payload)
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 1
    assert accounting["calls_completed"] == 0
    assert accounting["calls_failed"] == 1
    assert accounting["calls_contract_violations"] == 1
    assert accounting["calls_pre_call_blocked"] == 0
    assert accounting["calls_not_run"] == 3
    assert accounting["calls_budget_consumed"] == 1
    assert accounting["real_scorer_calls"] == 0
    row = payload["rows"][0]
    assert row["call_attempted"] is True
    assert row["row_status"] == "FAILED"
    assert row["error_code"] == "SCORER_RETURN_CONTRACT_VIOLATION"
    assert row["real_scorer_called"] is False
    assert row["native_called"] is False


def test_pre_call_supervisor_refusal_is_not_counted_as_started(tmp_path, monkeypatch):
    from betelgeuze_engine_v2.docking.external_real_scorer_adapter import (
        RealScorerSupervisorError,
    )

    request_dir = tmp_path / "pre-call"
    request_dir.mkdir(parents=True, exist_ok=True)
    request, _prepared, _shared = make_request(request_dir)
    root = _production_ledger_root(monkeypatch, tmp_path)
    approval = make_execution_approval(
        request, request.prepared_target, ledger_root=root
    )
    session = _production_environment(request, monkeypatch)
    calls = []

    def supervisor(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            status="limits_unavailable", started=False, error="limits unavailable"
        )

    factory = build_production_scorer_factory(supervisor, lambda _request: session)
    with pytest.raises(RealScorerSupervisorError) as exc:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=factory,
            supervisor=supervisor,
            scorer_loader=lambda _request: session,
            native_evaluator_counter=lambda: 0,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert exc.value.status == "limits_unavailable"
    assert exc.value.worker_started is False
    assert len(calls) == 1
    _ledger, payload = _ledger_payload(root)
    from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
        verify_sf1_result_payload,
    )

    verify_sf1_result_payload(payload)
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 0
    assert accounting["calls_completed"] == 0
    assert accounting["calls_failed"] == 0
    assert accounting["calls_pre_call_blocked"] == 1
    assert accounting["calls_not_run"] == 3
    assert accounting["calls_budget_consumed"] == 0
    assert accounting["real_scorer_calls"] == 0
    row = payload["rows"][0]
    assert row["call_attempted"] is False
    assert row["row_status"] == "FAILED"
    assert row["error_code"] == "REAL_SCORER_CALL_BLOCKED"
    assert "SUPERVISOR_LIMITS_UNAVAILABLE" in row["error_message"]
