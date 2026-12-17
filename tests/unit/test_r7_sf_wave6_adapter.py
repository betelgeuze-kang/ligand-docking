"""R7-SF Wave 6: production adapter identity, supervisor protocol and bindings.

The native extension is never imported or loaded: identity checks hash synthetic
bytes and the supervisor is always an in-process fake.
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter
from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking.external_real_scorer_adapter import (
    EXPECTED_CARGO_LOCK_SHA256,
    EXPECTED_NATIVE_EXTENSION_SHA256,
    EXPECTED_SCORER_SOURCE_SHA256,
    RealScorerCallBlockedError,
    RealScorerSupervisorError,
    build_production_scorer_factory,
    build_test_double_scorer_factory,
    verify_native_extension_identity,
)
from tests.unit.r7_sf_fixtures import SHA_A, SHA_D, SHA_F
from tests.unit.r7_sf_wave5_fixtures import make_request


class RecordingSupervisor:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcome.pop(0) if isinstance(self.outcome, list) else self.outcome
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class TermSupervisor:
    """Synthetic worker: echoes the payload identities into bound terms."""

    def __init__(self, mutate=None):
        self.calls = []
        self.mutate = mutate

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        payload = kwargs["payload"]
        terms = {
            "proposal_fingerprint_sha256": payload["proposal_fingerprint_sha256"],
            "context_fingerprint_sha256": payload["context_fingerprint_sha256"],
            "config_fingerprint_sha256": payload["config_fingerprint_sha256"],
            "backend_receipt_sha256": SHA_D,
            "authority_input_receipt_sha256": payload[
                "authority_input_receipt_sha256"
            ],
            "total_score": 12.5,
            "typed_vdw": 1.0,
        }
        if self.mutate is not None:
            self.mutate(terms)
        return {"status": "ok", "payload": {"score_terms": terms}}


def _session(request, tmp_path, **overrides):
    values = dict(
        worker_module="betelgeuze_engine_v2.docking.external_real_scorer_worker",
        worker_attr="score_pose",
        native_extension_path=str(tmp_path / "fake_extension.so"),
        cargo_lock_path=str(tmp_path / "Cargo.lock"),
        scorer_source_path=str(tmp_path / "scorer_v1.py"),
        authority_input_receipt_sha256=SHA_A,
        scorer_context_fingerprint_sha256=SHA_F,
        config_fingerprint_sha256=request.prepared_target.context.scorer_config_sha256,
        backend_receipt={"receipt_sha256": SHA_D},
        backend_receipt_sha256=None,
        scorer_kind=adapter.SCORER_KIND_REAL,
        native_called=True,
        payload_for_call=None,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _pose():
    return SimpleNamespace(proposal_fingerprint_sha256="b" * 64)


def _production_request(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    request, _prepared, _shared = make_request(tmp_path)
    return request


def test_expected_identity_pins_are_the_reviewed_digests():
    assert EXPECTED_NATIVE_EXTENSION_SHA256 == (
        "c914ca62e3cbf9abc052462a386ad702025b2176c0dd3d726456ba1ca27eff3c"
    )
    assert EXPECTED_CARGO_LOCK_SHA256 == (
        "2b8cfac4162a1571c177ece26fe8e2b3ebea25306d87ce31f3243fe4e6e925d5"
    )
    assert EXPECTED_SCORER_SOURCE_SHA256 == (
        "2aec60852e4d2ef3f4f0a852181efdec648f8a4abeb8adcdb82d35f61799bd81"
    )


def test_identity_verification_hashes_files_at_runtime(tmp_path):
    extension = tmp_path / "ext.so"
    cargo = tmp_path / "Cargo.lock"
    source = tmp_path / "scorer_v1.py"
    extension.write_bytes(b"extension bytes")
    cargo.write_bytes(b"lock bytes")
    source.write_bytes(b"scorer bytes")
    observed = verify_native_extension_identity(
        extension_path=extension,
        cargo_lock_path=cargo,
        scorer_source_path=source,
        expected_extension_sha256=hashlib.sha256(extension.read_bytes()).hexdigest(),
        expected_cargo_lock_sha256=hashlib.sha256(cargo.read_bytes()).hexdigest(),
        expected_scorer_source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    )
    assert observed["native_extension"] == hashlib.sha256(b"extension bytes").hexdigest()
    assert observed["cargo_lock"] == hashlib.sha256(b"lock bytes").hexdigest()
    assert observed["scorer_source"] == hashlib.sha256(b"scorer bytes").hexdigest()


def test_identity_verification_rejects_unreviewed_bytes(tmp_path):
    with pytest.raises(RealScorerCallBlockedError) as exc:
        verify_native_extension_identity(
            extension_path=tmp_path / "missing.so",
            cargo_lock_path=tmp_path / "Cargo.lock",
            scorer_source_path=tmp_path / "scorer_v1.py",
        )
    assert exc.value.code == "SCORER_IDENTITY_UNAVAILABLE"


def test_identity_verification_rejects_hash_mismatch(tmp_path):
    extension = tmp_path / "ext.so"
    cargo = tmp_path / "Cargo.lock"
    source = tmp_path / "scorer_v1.py"
    for path, data in (
        (extension, b"extension bytes"),
        (cargo, b"lock bytes"),
        (source, b"scorer bytes"),
    ):
        path.write_bytes(data)
    with pytest.raises(RealScorerCallBlockedError) as exc:
        verify_native_extension_identity(
            extension_path=extension,
            cargo_lock_path=cargo,
            scorer_source_path=source,
        )
    assert exc.value.code == "SCORER_IDENTITY_MISMATCH"


@pytest.mark.parametrize(
    "supervisor,loader",
    [(None, None), (object(), None), (None, object())],
)
def test_production_factory_fails_closed_without_hooks(supervisor, loader, tmp_path):
    request = _production_request(tmp_path)
    factory = build_production_scorer_factory(supervisor, loader)
    assert factory.is_production_seam is True
    with pytest.raises(RealScorerCallBlockedError) as exc:
        factory(request)
    assert exc.value.code == "REAL_SCORER_GATE_MISSING"


def test_production_factory_requires_reviewed_identity_before_worker(tmp_path):
    request = _production_request(tmp_path)
    for name in ("fake_extension.so", "Cargo.lock", "scorer_v1.py"):
        (tmp_path / name).write_bytes(b"synthetic unreviewed bytes")
    supervisor = RecordingSupervisor({"status": "ok", "payload": {}})
    factory = build_production_scorer_factory(
        supervisor, lambda _request: _session(request, tmp_path)
    )
    with pytest.raises(RealScorerCallBlockedError) as exc:
        factory(request)
    assert exc.value.code == "SCORER_IDENTITY_MISMATCH"
    assert supervisor.calls == []


def test_context_authority_mismatch_blocks_before_worker(tmp_path, monkeypatch):
    request = _production_request(tmp_path)
    monkeypatch.setattr(adapter, "verify_native_extension_identity", lambda **k: {})
    supervisor = RecordingSupervisor({"status": "ok", "payload": {}})
    session = _session(request, tmp_path, scorer_context_fingerprint_sha256="e" * 64)
    factory = build_production_scorer_factory(supervisor, lambda _r: session)
    with pytest.raises(RealScorerCallBlockedError) as exc:
        factory(request)
    assert exc.value.code == "SCORER_CONTEXT_AUTHORITY_MISMATCH"
    assert supervisor.calls == []


def test_call_context_must_match_prepared_common_context(tmp_path, monkeypatch):
    request = _production_request(tmp_path)
    monkeypatch.setattr(adapter, "verify_native_extension_identity", lambda **k: {})
    supervisor = TermSupervisor()
    factory = build_production_scorer_factory(supervisor, lambda _r: _session(request, tmp_path))
    scorer = factory(request)
    wrong_context = SimpleNamespace(fingerprint_sha256="1" * 64)
    with pytest.raises(RealScorerCallBlockedError) as exc:
        scorer(_pose(), wrong_context)
    assert exc.value.code == "SCORER_CONTEXT_AUTHORITY_MISMATCH"
    assert supervisor.calls == []


def test_production_supervisor_receives_bounded_limits_and_identity_payload(tmp_path, monkeypatch):
    request = _production_request(tmp_path)
    monkeypatch.setattr(adapter, "verify_native_extension_identity", lambda **k: {})
    supervisor = TermSupervisor()
    factory = build_production_scorer_factory(supervisor, lambda _r: _session(request, tmp_path))
    scorer = factory(request)
    result = scorer(_pose(), request.prepared_target.context)
    assert result.score == 12.5
    assert result.scorer_kind == adapter.SCORER_KIND_REAL
    assert result.native_called is True
    assert result.native_effective_config_status == "NOT_VERIFIED"
    assert result.native_effective_config_readback == "NOT_VERIFIED"
    call = supervisor.calls[0]
    assert call["worker_module"] == "betelgeuze_engine_v2.docking.external_real_scorer_worker"
    assert call["worker_attr"] == "score_pose"
    assert call["wall_seconds"] == entry.SF1_MAX_CALL_WALL_SECONDS == 60.0
    assert call["memory_bytes"] == entry.SF1_MAX_RSS_BYTES == 4 * 1024**3
    assert call["payload"]["authority_input_receipt_sha256"] == SHA_A
    assert call["payload"]["scorer_context_fingerprint_sha256"] == SHA_F
    assert call["payload"]["proposal_fingerprint_sha256"] == "b" * 64


@pytest.mark.parametrize(
    "field",
    [
        "proposal_fingerprint_sha256",
        "context_fingerprint_sha256",
        "config_fingerprint_sha256",
        "backend_receipt_sha256",
        "authority_input_receipt_sha256",
    ],
)
def test_score_terms_binding_mismatch_is_rejected(tmp_path, monkeypatch, field):
    request = _production_request(tmp_path)
    monkeypatch.setattr(adapter, "verify_native_extension_identity", lambda **k: {})

    def mutate(terms):
        terms[field] = "0" * 64

    supervisor = TermSupervisor(mutate=mutate)
    factory = build_production_scorer_factory(supervisor, lambda _r: _session(request, tmp_path))
    scorer = factory(request)
    with pytest.raises(RealScorerCallBlockedError) as exc:
        scorer(_pose(), request.prepared_target.context)
    assert exc.value.code == "SCORER_RETURN_CONTRACT_VIOLATION"


def test_worker_return_without_bound_terms_is_rejected(tmp_path, monkeypatch):
    request = _production_request(tmp_path)
    monkeypatch.setattr(adapter, "verify_native_extension_identity", lambda **k: {})
    supervisor = RecordingSupervisor({"status": "ok", "payload": {"score": 1.0}})
    factory = build_production_scorer_factory(supervisor, lambda _r: _session(request, tmp_path))
    scorer = factory(request)
    with pytest.raises(RealScorerCallBlockedError) as exc:
        scorer(_pose(), request.prepared_target.context)
    assert exc.value.code == "SCORER_RETURN_CONTRACT_VIOLATION"


def test_supervisor_outcome_classification_distinguishes_pre_call():
    def supervisor(**_kwargs):
        return {"status": "limits_unavailable"}
    with pytest.raises(RealScorerSupervisorError) as exc:
        adapter._call_worker(
            supervisor,
            worker_module="synthetic.worker",
            worker_attr="score_pose",
            payload={},
        )
    assert exc.value.status == "limits_unavailable"
    assert exc.value.worker_started is False


def test_supervisor_outcome_started_flag_is_honored():
    for outcome, expected in (
        ({"status": "timeout", "started": True}, True),
        ({"status": "crashed", "started": False}, False),
        ({"status": "protocol_error"}, None),
    ):
        with pytest.raises(RealScorerSupervisorError) as exc:
            adapter._call_worker(
                lambda _outcome=outcome, **kwargs: _outcome,
                worker_module="synthetic.worker",
                worker_attr="score_pose",
                payload={},
            )
        assert exc.value.worker_started is expected


def test_supervisor_raising_exception_is_unknown_started():
    def supervisor(**kwargs):
        raise RuntimeError("supervisor failed")

    with pytest.raises(RealScorerSupervisorError) as exc:
        adapter._call_worker(
            supervisor,
            worker_module="synthetic.worker",
            worker_attr="score_pose",
            payload={},
        )
    assert exc.value.worker_started is None


def test_test_double_factory_is_explicit_and_supervised(tmp_path):
    request = _production_request(tmp_path)
    calls = []

    def fake_scorer(pose, context):
        calls.append((pose.proposal_fingerprint_sha256, context.fingerprint_sha256))
        return entry.ScoreResult(score=7.0, native_called=True)

    unsupervised = build_test_double_scorer_factory(
        request, fake_scorer, None, SHA_A, SHA_F
    )
    assert unsupervised.is_test_double_seam is True
    with pytest.raises(RealScorerCallBlockedError) as exc:
        unsupervised(request)
    assert exc.value.code == "REAL_SCORER_GATE_MISSING"

    supervisor = RecordingSupervisor({"status": "ok", "payload": {}})
    factory = build_test_double_scorer_factory(
        request, fake_scorer, supervisor, SHA_A, SHA_F
    )
    scorer = factory(request)
    result = scorer(_pose(), request.prepared_target.context)
    assert len(calls) == 1
    assert result.scorer_kind == adapter.SCORER_KIND_TEST_DOUBLE
    assert result.native_called is False
    assert result.native_effective_config_status == "NOT_VERIFIED"


def test_test_double_factory_rejects_wrong_authority_or_request(tmp_path):
    request = _production_request(tmp_path)
    with pytest.raises(RealScorerCallBlockedError) as exc:
        build_test_double_scorer_factory(
            request, lambda _p, _c: 1.0, RecordingSupervisor({}), "not-a-digest", SHA_F
        )
    assert exc.value.code == "SCORER_CONTEXT_AUTHORITY_MISMATCH"

    supervisor = RecordingSupervisor({"status": "ok", "payload": {}})
    factory = build_test_double_scorer_factory(
        request, lambda _p, _c: 1.0, supervisor, SHA_A, SHA_F
    )
    other_request = _production_request(tmp_path / "other")
    with pytest.raises(RealScorerCallBlockedError) as exc:
        factory(other_request)
    assert exc.value.code == "SCORER_LOADER_BLOCKED"
    assert supervisor.calls == []
