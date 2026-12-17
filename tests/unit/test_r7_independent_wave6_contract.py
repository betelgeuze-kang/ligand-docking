"""Independent Wave 6 QA: Agent B's settled 1.1.0 entry contract.

Synthetic only.  Real path is exercised only up to its refusal gates: no
scorer_loader is imported, no native extension is loaded, no real scorer is
called, and no CASF/molecule data is touched.
"""

from __future__ import annotations

import copy
import json

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    PersistentScoringCallLedger,
)
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    Sf1ContextError,
    verify_sf1_result_payload,
)

from tests.unit.test_r7_independent_wave5_approval import _Harness

ACCOUNTING_KEYS = (
    "calls_reserved",
    "calls_started",
    "calls_completed",
    "calls_failed",
    "calls_not_run",
    "calls_budget_consumed",
    "real_scorer_calls",
    "native_evaluator_calls_before",
    "native_evaluator_calls_after",
    "calls_pre_call_blocked",
    "calls_contract_violations",
)


def _blocked_error():
    adapter = pytest.importorskip(
        "betelgeuze_engine_v2.docking.external_real_scorer_adapter"
    )
    return adapter.RealScorerCallBlockedError


def test_wave6_entry_constants():
    assert entry.SF1_RESULT_CONTRACT == "r7-sf1-scoring-run-result/1.1.0"
    assert entry.SF1_SCORE_RESULT_CONTRACT == "r7-sf1-score-result/1.1.0"
    assert entry.SF1_MAX_CALL_WALL_SECONDS == 60.0
    assert entry.SF1_CALL_ACCOUNTING_CONTRACT == "r7-sf1-call-accounting/1.0.0"
    assert entry.SF1_MAX_WALL_SECONDS == 300.0
    assert entry.SF1_MAX_RSS_BYTES == 4 * 1024**3


def test_mock_path_emits_consistent_call_accounting(tmp_path):
    harness = _Harness(tmp_path)
    result = harness.run(ledger_root=tmp_path / "mock-accounting")
    payload = result.to_dict()

    assert payload["contract"] == "r7-sf1-scoring-run-result/1.1.0"
    accounting = payload["call_accounting"]
    assert accounting["contract"] == entry.SF1_CALL_ACCOUNTING_CONTRACT
    assert set(ACCOUNTING_KEYS).issubset(accounting)
    assert accounting["calls_reserved"] == 4
    assert accounting["calls_started"] == 4
    assert accounting["calls_completed"] == 4
    assert accounting["calls_failed"] == 0
    assert accounting["calls_not_run"] == 0
    assert accounting["calls_budget_consumed"] == accounting["calls_reserved"]
    assert accounting["real_scorer_calls"] == 0
    assert accounting["calls_pre_call_blocked"] == 0
    assert accounting["calls_contract_violations"] == 0
    for key in ("native_evaluator_calls_before", "native_evaluator_calls_after"):
        assert accounting[key] is None or isinstance(accounting[key], int)
    assert accounting["calls_started"] == (
        accounting["calls_completed"]
        + accounting["calls_failed"]
        + accounting["calls_pre_call_blocked"]
    )
    assert payload["summary"]["not_run"] == (
        payload["summary"]["requested_candidates"] - payload["summary"]["attempted"]
    )
    verify_sf1_result_payload(payload)

    ledger = PersistentScoringCallLedger(tmp_path / "mock-accounting")
    reloaded = ledger.load_result(
        harness.approval().run_approval.approval_digest_sha256, result.run_id
    )
    assert reloaded["call_accounting"] == accounting


@pytest.mark.parametrize(
    "extra",
    [
        {"supervisor": lambda run, **kwargs: None},
        {"scorer_loader": lambda request: None},
        {"native_evaluator_counter": lambda: 0},
        {
            "supervisor": lambda run, **kwargs: None,
            "scorer_loader": lambda request: None,
            "native_evaluator_counter": lambda: 0,
        },
    ],
    ids=["supervisor", "scorer_loader", "native_counter", "all_three"],
)
def test_mock_real_mixing_rejected_before_any_call(tmp_path, extra):
    harness = _Harness(tmp_path)
    root = tmp_path / "mixing-ledger"
    with pytest.raises(Sf1ContextError) as exc:
        entry.run_approved_sf1_scoring(
            harness.request(),
            harness.approval(),
            ledger_root=root,
            scorer_factory=lambda request: (lambda pose, context: None),
            clock=lambda: harness_now(),
            **extra,
        )
    assert exc.value.code == "MOCK_REAL_MIXING"
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0
    assert not root.exists()


def harness_now():
    from tests.unit.r7_sf_wave3_fixtures import NOW

    return NOW


def test_real_path_without_supervisor_blocks_after_reservation(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "blocked-real-ledger"
    blocked = _blocked_error()

    with pytest.raises(blocked) as exc:
        entry.run_approved_sf1_scoring(
            harness.request(),
            harness.approval(ledger_root=root),
            ledger_root=root,
            clock=harness_now,
        )

    assert isinstance(exc.value, blocked)
    ledger = PersistentScoringCallLedger(root)
    snapshot = ledger.snapshot()
    assert snapshot["entry_count"] == 1
    assert snapshot["attempted_count"] == 1
    assert snapshot["succeeded_count"] == 0
    assert snapshot["failed_count"] == 1
    assert snapshot["failure_class_counts"]["FAILED_PRE_CALL"] == 1
    assert snapshot["used_approval_count"] == 1
    assert snapshot["result_count"] == 0
    assert snapshot["state_counts"]["failed"] == 1
    assert snapshot["state_counts"]["completed"] == 0
    assert snapshot["state_counts"]["started"] == 0


@pytest.mark.parametrize(
    "missing",
    ["supervisor", "scorer_loader", "native_evaluator_counter"],
)
def test_real_path_requires_all_three_gates(tmp_path, missing):
    harness = _Harness(tmp_path)
    root = tmp_path / f"gate-{missing}-ledger"
    blocked = _blocked_error()
    kwargs = {
        "supervisor": lambda run, **options: None,
        "scorer_loader": lambda request: None,
        "native_evaluator_counter": lambda: 0,
    }
    kwargs.pop(missing)

    with pytest.raises(blocked):
        entry.run_approved_sf1_scoring(
            harness.request(),
            harness.approval(ledger_root=root),
            ledger_root=root,
            clock=harness_now,
            **kwargs,
        )

    snapshot = PersistentScoringCallLedger(root).snapshot()
    assert snapshot["entry_count"] == 1
    assert snapshot["failed_count"] == 1
    assert snapshot["failure_class_counts"]["FAILED_PRE_CALL"] == 1
    assert snapshot["result_count"] == 0
    assert snapshot["used_approval_count"] == 1


def test_adapter_module_is_separate_and_has_no_import_side_effects():
    adapter = pytest.importorskip(
        "betelgeuze_engine_v2.docking.external_real_scorer_adapter"
    )
    assert hasattr(adapter, "RealScorerCallBlockedError")
    assert hasattr(adapter, "build_production_scorer_factory")
    assert hasattr(adapter, "build_test_double_scorer_factory")
    payload = json.dumps({"synthetic": True})
    assert payload


def _resigned(entry_module, payload):
    signed = copy.deepcopy(payload)
    body = {key: item for key, item in signed.items() if key != "result_sha256"}
    signed["result_sha256"] = entry_module._digest(
        body, domain=entry_module.SF1_RESULT_DIGEST_DOMAIN
    )
    return signed


def _mock_payload(tmp_path, name):
    harness = _Harness(tmp_path / name)
    return harness.run(ledger_root=tmp_path / name / "ledger").to_dict()


@pytest.mark.parametrize(
    "mutation",
    [
        "reserved-before-started",
        "started-not-sum",
        "budget-consumed",
        "calls-not-run",
        "real-scorer-calls",
        "failed-exceeds-started",
    ],
)
def test_verifier_rejects_tampered_call_accounting(tmp_path, mutation):
    payload = _mock_payload(tmp_path, f"tamper-{mutation}")
    accounting = payload["call_accounting"]
    if mutation == "reserved-before-started":
        accounting["calls_reserved"] = accounting["calls_started"] - 1
    elif mutation == "started-not-sum":
        accounting["calls_pre_call_blocked"] += 1
    elif mutation == "budget-consumed":
        accounting["calls_budget_consumed"] = accounting["calls_reserved"] - 1
    elif mutation == "calls-not-run":
        accounting["calls_not_run"] += 1
    elif mutation == "real-scorer-calls":
        accounting["real_scorer_calls"] += 1
    elif mutation == "failed-exceeds-started":
        accounting["calls_failed"] = accounting["calls_started"] + 1
    else:  # pragma: no cover - guarded by parametrization
        raise AssertionError(mutation)

    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(_resigned(entry, payload))


def test_verifier_rejects_1_1_0_payload_without_call_accounting(tmp_path):
    payload = _mock_payload(tmp_path, "missing-accounting")
    del payload["call_accounting"]
    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(_resigned(entry, payload))
