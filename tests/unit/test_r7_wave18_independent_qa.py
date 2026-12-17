"""Independent Wave 18 Agent C QA for production-factory and fixture policy.

Every object used here is synthetic Python data under ``tmp_path``.  No native
extension, real scorer, CASF input, docking, molecular computation, or external
process is executed.  The tests intentionally avoid xfail/skip so failures
against an unfixed source remain explicit review evidence.
"""

from __future__ import annotations

import ast
import hashlib
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import tests.unit.conftest as unit_conftest
from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry_module
from betelgeuze_engine_v2.docking import external_scoring_runner as runner_module
from betelgeuze_engine_v2.docking.external_real_scorer_adapter import (
    SCORER_KIND_REAL,
    build_production_scorer_factory,
)
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ScoreResult,
    Sf1EntryError,
    Sf1ExecutionApproval,
    entry_module_source_sha256,
    run_approved_sf1_scoring,
    verify_execution_approval,
)
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    prepare_candidate_scoring_inputs,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_BINDING_STORE_KIND_MISMATCH,
    APPROVAL_BINDING_STORE_MISMATCH,
    APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
    SF1C_APPROVAL_LEDGER_BINDING_ENV,
    PersistentScoringCallLedger,
    approval_binding_store_kind,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_request,
    make_run_approval,
)


_SYNTHETIC_REJECTION_CODES = frozenset(
    {
        APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
        APPROVAL_BINDING_STORE_KIND_MISMATCH,
        APPROVAL_BINDING_STORE_MISMATCH,
    }
)


class _Probe:
    """Record monitor/counter access that pre-claim rejection must avoid."""

    def __init__(self) -> None:
        self.monitor = FakeResourceMonitor()
        self.counter_calls = 0

    def counter(self) -> int:
        self.counter_calls += 1
        return 100


class _SyntheticHarness:
    """Synthetic scorer rows valid for result verification; no native call."""

    def __init__(self, request, prepared) -> None:
        self.request = request
        self.prepared = prepared
        self.pin = prepared.scorer_pin
        self.receipt_sha = self.pin.backend_receipt.receipt_sha256
        self.factory_requests: list[Any] = []
        self.score_calls = 0
        self.counter_value = 100
        self.candidates = {
            candidate.candidate_id: candidate
            for candidate in prepare_candidate_scoring_inputs(
                request.candidates, prepared
            )
        }

        def factory(req):
            self.factory_requests.append(req)
            return self.score

        self.factory = factory

    def counter(self) -> int:
        return self.counter_value

    def score(self, pose, context):
        candidate = self.candidates[pose.candidate_id]
        self.score_calls += 1
        self.counter_value += 1
        value = 1.0 + self.score_calls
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
            native_called=False,
            scorer_context_fingerprint_sha256=(
                self.pin.scorer_context_fingerprint_sha256
            ),
        )


@pytest.fixture(autouse=True)
def _isolate_environment(monkeypatch, tmp_path):
    monkeypatch.setenv(
        SF1C_APPROVAL_LEDGER_BINDING_ENV,
        str(tmp_path / "binding-store-autouse"),
    )
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state-autouse"))
    monkeypatch.setenv("HOME", str(tmp_path / "home-autouse"))


def _set_temp_boundary(monkeypatch, path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    real_tempfile = tempfile

    class _TempProxy:
        def __getattr__(self, name):
            return getattr(real_tempfile, name)

        def gettempdir(self):
            return str(path)

    monkeypatch.setattr(runner_module, "tempfile", _TempProxy())


def _synthetic_ledger_root(monkeypatch, tmp_path: Path) -> Path:
    temp_root = tmp_path / "synthetic-temp-root"
    _set_temp_boundary(monkeypatch, temp_root)
    return temp_root / "ledger-synthetic"


def _production_ledger_root(monkeypatch, tmp_path: Path) -> Path:
    _set_temp_boundary(monkeypatch, tmp_path / "unrelated-temp-root")
    return tmp_path / "ledger-production"


def _approval(
    request,
    prepared,
    *,
    ledger_root: Path | None = None,
    require_production_binding: bool = False,
    approval_id: str = "wave18-sf1-approval",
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


def _run(
    request,
    approval,
    ledger_root: Path,
    *,
    scorer_factory=None,
    supervisor=None,
    scorer_loader=None,
    probe: _Probe,
):
    try:
        result = run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=scorer_factory,
            supervisor=supervisor,
            scorer_loader=scorer_loader,
            native_evaluator_counter=probe.counter,
            clock=fixed_clock,
            resource_monitor=probe.monitor,
        )
    except Exception as exc:  # noqa: BLE001 - the exception is the evidence
        return None, exc
    return result, None


def _assert_rejected_before_side_effects(
    result,
    error,
    probe: _Probe,
    ledger_root: Path,
    ledger_before: dict[str, str],
    *,
    allowed_codes: frozenset[str] | None = None,
) -> None:
    assert probe.monitor.started == 0, (
        "resource monitor was started before production-factory rejection; "
        f"error={error!r}"
    )
    assert probe.monitor.snapshot_calls == 0, "resource monitor was snapshotted"
    assert probe.monitor.stopped == 0, "resource monitor was stopped"
    assert ledger_root.exists() is False or _ledger_state(ledger_root) == ledger_before
    assert not (ledger_root / "claims").exists(), "claim was written"
    assert probe.counter_calls == 0, "native evaluator counter was queried"
    assert result is None and error is not None, (
        "expected fail-closed rejection before side effects; "
        f"result={result!r}, error={error!r}"
    )
    assert isinstance(error, Sf1EntryError), (
        f"expected Sf1EntryError, got {type(error).__name__}: {error}"
    )
    if allowed_codes is not None:
        code = getattr(error, "code", None)
        assert code in allowed_codes, (
            f"expected rejection code in {sorted(allowed_codes)}, got {code!r}; "
            f"error={error}"
        )


# ---------------------------------------------------------------------------
# Production factory policy (Wave 18 item 1)
# ---------------------------------------------------------------------------


def test_wave18_product_factory_rejects_synthetic_store_before_side_effects(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _synthetic_ledger_root(monkeypatch, tmp_path)
    assert approval_binding_store_kind(ledger_root) == "synthetic"
    approval = _approval(request, prepared, ledger_root=ledger_root)
    assert approval.approval_binding_store_kind == "synthetic"

    supervisor_calls: list[Any] = []
    loader_calls: list[Any] = []

    def supervisor(**kwargs):
        supervisor_calls.append(kwargs)
        raise AssertionError("production supervisor must not be called")

    def scorer_loader(req):
        loader_calls.append(req)
        raise AssertionError("production scorer loader must not be called")

    raw_product_factory = build_production_scorer_factory(supervisor, scorer_loader)
    assert getattr(raw_product_factory, "is_production_seam", False) is True
    factory_calls: list[Any] = []

    def product_factory(req):
        factory_calls.append(req)
        return raw_product_factory(req)

    product_factory.is_production_seam = True
    probe = _Probe()
    ledger_before = _ledger_state(ledger_root)

    result, error = _run(
        request,
        approval,
        ledger_root,
        scorer_factory=product_factory,
        supervisor=supervisor,
        scorer_loader=scorer_loader,
        probe=probe,
    )

    assert factory_calls == [], "product scorer_factory was reached"
    assert loader_calls == [], "product scorer_loader was reached"
    assert supervisor_calls == [], "product supervisor was reached"
    _assert_rejected_before_side_effects(
        result,
        error,
        probe,
        ledger_root,
        ledger_before,
        allowed_codes=_SYNTHETIC_REJECTION_CODES,
    )


def test_wave18_bare_is_production_seam_marker_is_not_an_exemption(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _synthetic_ledger_root(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    assert approval.approval_binding_store_kind == "synthetic"

    harness = _SyntheticHarness(request, prepared)
    # No product-factory constructor and no explicit test-double marker: this
    # is the sole ``is_production_seam = True`` exception used by older tests.
    harness.factory.is_production_seam = True
    probe = _Probe()
    ledger_before = _ledger_state(ledger_root)

    result, error = _run(
        request,
        approval,
        ledger_root,
        scorer_factory=harness.factory,
        probe=probe,
    )

    assert harness.factory_requests == [], "bare seam factory was reached"
    assert harness.score_calls == 0, "bare seam scorer was reached"
    _assert_rejected_before_side_effects(
        result,
        error,
        probe,
        ledger_root,
        ledger_before,
        allowed_codes=_SYNTHETIC_REJECTION_CODES,
    )


def test_wave18_explicit_test_double_harness_is_allowed_with_synthetic_store(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _synthetic_ledger_root(monkeypatch, tmp_path)
    approval = _approval(request, prepared, ledger_root=ledger_root)
    harness = _SyntheticHarness(request, prepared)
    harness.factory.is_test_double_seam = True
    harness.factory.is_test_double_factory = True

    def supervisor(**kwargs):
        return {"status": "ok", "payload": {}}

    probe = _Probe()
    ledger_before = _ledger_state(ledger_root)
    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=ledger_root,
        scorer_factory=harness.factory,
        supervisor=supervisor,
        clock=fixed_clock,
        resource_monitor=probe.monitor,
    )
    assert result is not None
    assert harness.factory_requests, "explicit synthetic factory was not reached"
    assert harness.score_calls == 4
    assert probe.monitor.started == 1
    assert _ledger_state(ledger_root) != ledger_before


def test_wave18_product_factory_accepted_with_production_store(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_ledger_root(monkeypatch, tmp_path)
    assert approval_binding_store_kind(ledger_root) == "production"
    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        require_production_binding=True,
    )
    assert approval.approval_binding_store_kind == "production"

    supervisor_calls: list[Any] = []
    loader_calls: list[Any] = []

    def supervisor(**kwargs):
        supervisor_calls.append(kwargs)
        raise AssertionError("synthetic product supervisor must not be called")

    def scorer_loader(req):
        loader_calls.append(req)
        raise AssertionError("synthetic product loader must not run a scorer")

    raw_product_factory = build_production_scorer_factory(supervisor, scorer_loader)
    factory_calls: list[Any] = []

    def product_factory(req):
        factory_calls.append(req)
        return raw_product_factory(req)

    product_factory.is_production_seam = True
    probe = _Probe()
    result, error = _run(
        request,
        approval,
        ledger_root,
        scorer_factory=product_factory,
        supervisor=supervisor,
        scorer_loader=scorer_loader,
        probe=probe,
    )

    assert factory_calls, "production factory was not called"
    assert loader_calls, "production factory path was rejected before loader"
    assert result is None and error is not None
    assert not (
        isinstance(error, Sf1EntryError)
        and getattr(error, "code", None) in _SYNTHETIC_REJECTION_CODES
    ), f"production store path was rejected as synthetic: {error}"
    assert probe.monitor.started == 1


# ---------------------------------------------------------------------------
# Approval create/verify/claim policy consistency
# ---------------------------------------------------------------------------


def test_wave18_approval_create_verify_claim_reject_synthetic_store(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _synthetic_ledger_root(monkeypatch, tmp_path)
    assert approval_binding_store_kind(ledger_root) == "synthetic"
    before = _ledger_state(ledger_root)

    with pytest.raises(Sf1EntryError) as create_exc:
        _approval(
            request,
            prepared,
            ledger_root=ledger_root,
            require_production_binding=True,
            approval_id="wave18-create-synthetic",
        )
    assert create_exc.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert _ledger_state(ledger_root) == before

    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        approval_id="wave18-verify-synthetic",
    )
    assert approval.approval_binding_store_kind == "synthetic"
    with pytest.raises(Sf1EntryError) as verify_exc:
        verify_execution_approval(
            approval,
            request,
            ledger_root=ledger_root,
            clock=fixed_clock,
            require_verified_identity=False,
            require_production_binding=True,
        )
    assert verify_exc.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED

    ledger = PersistentScoringCallLedger(ledger_root)
    claim_before = _ledger_state(ledger_root)
    with pytest.raises(runner_module.ScoringRunnerError) as claim_exc:
        ledger.claim_approval(
            approval.run_approval,
            run_id="wave18-direct-claim-synthetic",
            now=fixed_clock(),
            request_package_sha256=approval.request_package_sha256,
            command_sha256=approval.command_sha256,
            ledger_root_sha256=approval.ledger_root_sha256,
            approval_binding_store_sha256=(
                approval.approval_binding_store_sha256
            ),
            approval_binding_store_kind="synthetic",
            execution_approval_digest_sha256=approval.approval_digest_sha256,
            require_production_binding_store=True,
        )
    assert claim_exc.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert _ledger_state(ledger_root) == claim_before
    assert not (ledger_root / "claims").exists()


def test_wave18_approval_create_verify_claim_accept_production_store(
    monkeypatch, tmp_path
):
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = _production_ledger_root(monkeypatch, tmp_path)
    assert approval_binding_store_kind(ledger_root) == "production"
    approval = _approval(
        request,
        prepared,
        ledger_root=ledger_root,
        require_production_binding=True,
        approval_id="wave18-create-verify-claim-production",
    )
    assert approval.approval_binding_store_kind == "production"
    assert approval.ledger_root_sha256 is not None
    assert approval.approval_binding_store_sha256 is not None

    verified, _batch, _candidates, _identity = verify_execution_approval(
        approval,
        request,
        ledger_root=ledger_root,
        clock=fixed_clock,
        require_verified_identity=False,
        require_production_binding=True,
    )
    assert verified.approval_digest_sha256 == approval.approval_digest_sha256

    ledger = PersistentScoringCallLedger(ledger_root)
    consumption = ledger.claim_approval(
        approval.run_approval,
        run_id="wave18-direct-claim-production",
        now=fixed_clock(),
        request_package_sha256=approval.request_package_sha256,
        command_sha256=approval.command_sha256,
        ledger_root_sha256=approval.ledger_root_sha256,
        approval_binding_store_sha256=approval.approval_binding_store_sha256,
        approval_binding_store_kind="production",
        execution_approval_digest_sha256=approval.approval_digest_sha256,
        require_production_binding_store=True,
    )
    assert consumption.approval_digest_sha256 == (
        approval.run_approval.approval_digest_sha256
    )
    assert (ledger_root / "claims").exists()


# ---------------------------------------------------------------------------
# P1 fixture-scope audit
# ---------------------------------------------------------------------------


_LEGACY_FILES = frozenset(
    {
        "test_r7_sf_wave5_entry.py",
        "test_r7_independent_wave6_contract.py",
        "test_r7_independent_wave6_integration.py",
        "test_r7_sf_wave7_worker.py",
    }
)


def _repo_root() -> Path:
    return Path(unit_conftest.__file__).resolve().parents[2]


def test_wave18_legacy_fixture_scope_is_exactly_the_historical_four_files():
    assert unit_conftest._LEGACY_PRODUCTION_PATH_TESTS == _LEGACY_FILES
    repo = _repo_root()
    for filename in _LEGACY_FILES:
        assert (repo / "tests" / "unit" / filename).is_file(), filename
    for filename in (
        "test_r7_wave15_data_contract.py",
        "test_r7_wave15_execution_controls.py",
        "test_r7_wave15_independent_qa.py",
        "test_r7_wave16_data_contract.py",
        "test_r7_wave16_independent_qa.py",
        "test_r7_wave17_independent_qa.py",
        "test_r7_wave18_independent_qa.py",
    ):
        assert filename not in unit_conftest._LEGACY_PRODUCTION_PATH_TESTS


def test_wave18_legacy_fixture_does_not_touch_nonlegacy_tests(monkeypatch, tmp_path):
    before_env = os.environ.get(SF1C_APPROVAL_LEDGER_BINDING_ENV)
    before_temp = tempfile.gettempdir()
    called: list[str] = []

    def getfixturevalue(name: str):
        called.append(name)
        raise AssertionError("nonlegacy fixture must not request tmp_path")

    for filename in (
        "test_r7_wave15_data_contract.py",
        "test_r7_wave15_execution_controls.py",
        "test_r7_wave15_independent_qa.py",
        "test_r7_wave16_data_contract.py",
        "test_r7_wave16_independent_qa.py",
        "test_r7_wave17_independent_qa.py",
        "test_r7_wave18_independent_qa.py",
    ):
        request = SimpleNamespace(
            path=Path(filename),
            getfixturevalue=getfixturevalue,
        )
        unit_conftest._legacy_production_binding_store.__wrapped__(
            request, monkeypatch
        )

    assert called == []
    assert os.environ.get(SF1C_APPROVAL_LEDGER_BINDING_ENV) == before_env
    assert tempfile.gettempdir() == before_temp


def test_wave18_legacy_fixture_changes_temp_and_binding_env_only_for_legacy(
    monkeypatch, tmp_path
):
    legacy_base = tmp_path / "legacy-temp"
    legacy_base.mkdir()
    request = SimpleNamespace(
        path=Path("test_r7_sf_wave5_entry.py"),
        getfixturevalue=lambda name: legacy_base,
    )
    unit_conftest._legacy_production_binding_store.__wrapped__(
        request, monkeypatch
    )

    assert tempfile.gettempdir() == str(legacy_base / "not-a-temp-root")
    assert (legacy_base / "not-a-temp-root").is_dir()
    assert os.environ.get(SF1C_APPROVAL_LEDGER_BINDING_ENV) == str(
        legacy_base / "binding-registry"
    )


def test_wave18_no_other_conftest_changes_temp_or_binding_registry():
    repo = _repo_root()
    hits: list[str] = []
    for path in sorted((repo / "tests").rglob("conftest.py")):
        text = path.read_text(encoding="utf-8")
        if "gettempdir" in text or "BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY" in text:
            hits.append(path.relative_to(repo).as_posix())
    assert hits == ["tests/unit/conftest.py"]


def test_wave18_unit_conftest_has_one_guarded_autouse_fixture():
    path = _repo_root() / "tests" / "unit" / "conftest.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    autouse_functions: list[str] = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            text = ast.unparse(decorator)
            if "pytest.fixture" in text and "autouse=True" in text:
                autouse_functions.append(node.name)
    assert autouse_functions == ["_legacy_production_binding_store"]
