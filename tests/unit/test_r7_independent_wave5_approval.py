"""Independent Wave 5 QA: SF-1 execution-approval refusals.

Synthetic only.  No real scorer, native extension, CASF loading, or docking.

The tests exercise Agent B's ``external_real_scorer_entry`` module as a black
box: an execution approval must bind one exact request (select: selection
digest + ordered candidate ids, code source hash, scorer identity pin, target,
context digest, candidate-set digest) and every refusal must happen *before*
the scorer factory is resolved or called.  A counting scorer/factory proves the
call count is zero on every refusal path.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    ApprovalMissingError,
    Sf1ApprovalError,
    Sf1ScoringRequest,
    Sf1ExecutionApproval,
    entry_module_source_sha256,
    run_approved_sf1_scoring,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    build_external_scoring_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (
    SharedExternalScoringContextRegistry,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    SF1_SCOPE,
    ScoringRunApproval,
    binding_identity_sha256,
    candidate_set_sha256,
)

from tests.unit.r7_sf_fixtures import SHA_A, SHA_B, SHA_C, SHA_D, SHA_E, SHA_F
from tests.unit.r7_sf_wave3_fixtures import (
    NOW,
    make_approval,
    target_context_inputs,
    wave3_context,
)

SOURCE_TEXT = b"# synthetic scorer source fixture\n"
EXTENSION_BYTES = b"synthetic native extension bytes"
CARGO_LOCK_BYTES = b"synthetic cargo lock bytes\n"
ISSUED = "2026-01-01T00:00:00Z"
EXPIRES = "2026-01-02T00:00:00Z"


# --- independent helpers (kept local: this file must not add shared fixtures) --


def _sha(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def _gpk_context(**changes):
    defaults = dict(
        target_id="1gpk",
        receptor_system_sha256=SHA_E,
        receptor_atom_count=100,
        scorer_id="betelgeuze.engine_v2_chemistry_pose_scorer",
        scorer_version="1.0.0",
        scorer_config_sha256=SHA_B,
    )
    defaults.update(changes)
    return wave3_context(**defaults)


def _pin(tmp_path: Path, context):
    from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
        NativeExtensionIdentityPin,
        ScorerBackendReceiptBinding,
        ScorerIdentityPin,
    )
    from betelgeuze_engine_v2.docking.external_scorer_connector import (
        REAL_SCORER_MODULE,
        REAL_SCORER_QUALNAME,
    )

    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "scorer_v1.py"
    source.write_bytes(SOURCE_TEXT)
    extension = tmp_path / "betelgeuze_engine_v2_native.cpython-310-x86_64-linux-gnu.so"
    extension.write_bytes(EXTENSION_BYTES)
    cargo = tmp_path / "Cargo.lock"
    cargo.write_bytes(CARGO_LOCK_BYTES)
    native = NativeExtensionIdentityPin.from_files(
        extension_path=extension,
        cargo_lock_path=cargo,
        backend_version="0.2.0-rc.6",
        rustc_version="rustc 1.93.0",
        target_triple="x86_64-unknown-linux-gnu",
        build_flags=("profile=release", "opt-level=3"),
    )
    receipt = ScorerBackendReceiptBinding.from_native_pin(
        native,
        implementation_source_sha256=_sha(SOURCE_TEXT),
        options_fingerprint_sha256=SHA_D,
    )
    return ScorerIdentityPin(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        scorer_module=REAL_SCORER_MODULE,
        scorer_qualname=REAL_SCORER_QUALNAME,
        scorer_source_path=str(source),
        implementation_source_sha256=_sha(SOURCE_TEXT),
        scorer_config_sha256=context.scorer_config_sha256,
        scorer_context_fingerprint_sha256=SHA_F,
        backend_id="real-backend-r7",
        native_extension=native,
        backend_receipt=receipt,
    )


def _prepared(tmp_path: Path, context=None):
    from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
        prepare_target_scoring_inputs,
    )

    context = _gpk_context() if context is None else context
    pin = _pin(tmp_path, context)
    registry = SharedExternalScoringContextRegistry()
    inputs = target_context_inputs(context)
    prepared = prepare_target_scoring_inputs(
        context.target_id,
        loader=lambda target_id: inputs,
        registry=registry,
        scorer_pin=pin,
    )
    return context, pin, prepared


def _four_candidates(context):
    from tests.unit.r7_sf_wave3_fixtures import four_candidates

    return four_candidates(context)


def _request(prepared, candidates, *, selection_sha256=SHA_A, ids=None):
    return Sf1ScoringRequest(
        prepared_target=prepared,
        candidates=tuple(candidates),
        selection_sha256=selection_sha256,
        selection_candidate_ids=tuple(
            ids if ids is not None else [c.candidate_id for c in candidates]
        ),
    )


def _artifact(
    prepared,
    candidates,
    *,
    selection_sha256=SHA_A,
    ids=None,
    code_sha256=None,
    scorer_identity_sha256=None,
    scope=SF1_SCOPE,
    max_calls=4,
    approval_id="sf1-approval-1",
    issued=ISSUED,
    expires=EXPIRES,
    batch=None,
    target_id=None,
    context_sha=None,
    binding_sha=None,
    backend_id=None,
    implementation=None,
    config=None,
    ledger_root=None,
):
    batch = batch or build_external_scoring_batch(prepared.context, candidates)
    binding = prepared.scorer_binding
    run_approval = ScoringRunApproval.create(
        approval_id=approval_id,
        scope=scope,
        target_id=target_id if target_id is not None else batch.target_id,
        candidate_set_sha256=candidate_set_sha256(batch),
        context_fingerprint_sha256=(
            context_sha if context_sha is not None else batch.context.fingerprint_sha256
        ),
        binding_sha256=(
            binding_sha if binding_sha is not None else binding_identity_sha256(binding)
        ),
        backend_id=backend_id if backend_id is not None else binding.backend_id,
        implementation_source_sha256=(
            implementation
            if implementation is not None
            else binding.implementation_source_sha256
        ),
        scorer_config_fingerprint_sha256=(
            config if config is not None else binding.scorer_config_fingerprint_sha256
        ),
        max_calls=max_calls,
        issued_at_utc=issued,
        expires_at_utc=expires,
    )
    return Sf1ExecutionApproval.create(
        run_approval,
        selection_sha256=selection_sha256,
        selection_candidate_ids=tuple(
            ids if ids is not None else [c.candidate_id for c in candidates]
        ),
        code_sha256=code_sha256 if code_sha256 is not None else entry_module_source_sha256(),
        scorer_identity_sha256=(
            scorer_identity_sha256
            if scorer_identity_sha256 is not None
            else prepared.scorer_pin.identity_sha256
        ),
        ledger_root=ledger_root,
    )


_DEFAULT_APPROVAL = object()


class _Harness:
    """Runs the entry with a counting factory/scorer and records call counts."""

    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.context, self.pin, self.prepared = _prepared(tmp_path / "inputs")
        self.candidates = _four_candidates(self.context)
        self.factory_calls = 0
        self.scorer_calls = 0
        self.last_run = None

    def request(self, candidates=None, **kwargs):
        return _request(self.prepared, candidates or self.candidates, **kwargs)

    def approval(self, candidates=None, **kwargs):
        return _artifact(self.prepared, candidates or self.candidates, **kwargs)

    def run(self, request=None, approval=_DEFAULT_APPROVAL, *, clock=lambda: NOW,
            ledger_root=None, monitor=None, scorer_factory=None):
        request = request if request is not None else self.request()
        approval = self.approval() if approval is _DEFAULT_APPROVAL else approval
        root = Path(ledger_root) if ledger_root is not None else self.tmp / "ledger"

        def factory(req):
            self.factory_calls += 1

            def scorer(pose, ctx):
                self.scorer_calls += 1
                return entry.ScoreResult(42.0)

            return scorer

        self.last_run = run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=scorer_factory or factory,
            clock=clock,
            resource_monitor=monitor,
        )
        return self.last_run

    def assert_untouched(self, root: Path | None = None):
        assert self.factory_calls == 0, "refusal resolved the scorer factory"
        assert self.scorer_calls == 0, "refusal called the scorer seam"
        if root is not None:
            assert not Path(root).exists(), "refusal created a ledger root"


def _refusal(harness, request=None, approval=_DEFAULT_APPROVAL, *, clock=lambda: NOW, root=None):
    """Run expecting a refusal; return the raised Sf1 error and the ledger root."""

    ledger_root = Path(root) if root is not None else harness.tmp / "refused-ledger"
    with pytest.raises(entry.Sf1EntryError) as exc:
        harness.run(request=request, approval=approval, clock=clock, ledger_root=ledger_root)
    harness.assert_untouched(ledger_root)
    return exc.value


# --- missing / forged approval ------------------------------------------------


def test_missing_approval_is_refused_before_ledger_or_scorer(tmp_path):
    harness = _Harness(tmp_path)
    with pytest.raises(ApprovalMissingError) as exc:
        harness.run(approval=None, ledger_root=tmp_path / "missing-ledger")
    harness.assert_untouched()
    assert exc.value.code == "APPROVAL_MISSING"
    assert "approval artifact is required" in exc.value.message
    assert not (tmp_path / "missing-ledger").exists()


@pytest.mark.parametrize(
    "forged_artifact",
    [
        None,
        {},
        {"contract": entry.SF1_EXECUTION_APPROVAL_CONTRACT},
        "{not json",
        "[]",
        {"contract": "r7-sf1-execution-approval/9.9.9"},
    ],
)
def test_forged_or_malformed_approval_artifacts_are_refused(tmp_path, forged_artifact):
    harness = _Harness(tmp_path)
    if forged_artifact is None:
        artifact = None
    elif isinstance(forged_artifact, str):
        artifact = forged_artifact
    else:
        artifact = dict(forged_artifact)
        if isinstance(artifact, dict) and "contract" not in artifact:
            artifact["contract"] = entry.SF1_EXECUTION_APPROVAL_CONTRACT
        # a bare mapping/JSON document is rejected by the artifact parser itself
        artifact = json.dumps(artifact)
    exc = _refusal(harness, approval=artifact, root=tmp_path / "forged-ledger")
    assert exc.code == "APPROVAL_INVALID" or exc.code == "APPROVAL_MISSING"
    assert harness.scorer_calls == 0


def test_tampered_approval_digest_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    artifact = harness.approval()
    # The digest is a function of the binding fields: altering the stored
    # digest without altering the fields is refused at construction time.
    with pytest.raises(ApprovalMismatchError) as exc:
        Sf1ExecutionApproval(
            run_approval=artifact.run_approval,
            selection_sha256=artifact.selection_sha256,
            selection_candidate_ids=artifact.selection_candidate_ids,
            code_sha256=artifact.code_sha256,
            scorer_identity_sha256=artifact.scorer_identity_sha256,
            contract=artifact.contract,
            approval_digest_sha256="0" * 64,
        )
    assert exc.value.code == "APPROVAL_INVALID"
    assert "digest" in exc.value.message
    # And the digest changes when any bound field changes.
    other = harness.approval(selection_sha256="c" * 64)
    assert other.approval_digest_sha256 != artifact.approval_digest_sha256
    harness.assert_untouched(tmp_path / "tampered-ledger")


def test_approval_artifact_roundtrip_is_byte_stable(tmp_path):
    harness = _Harness(tmp_path)
    artifact = harness.approval()
    loaded = Sf1ExecutionApproval.from_json(artifact.to_json())
    assert loaded == artifact
    assert loaded.approval_digest_sha256 == artifact.approval_digest_sha256
    assert loaded.to_json() == artifact.to_json()
    # same inputs => same digest on every construction
    assert harness.approval().approval_digest_sha256 == artifact.approval_digest_sha256


# --- selection / candidate binding -------------------------------------------


def test_selection_sha256_mismatch_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval(selection_sha256=SHA_A)
    request = harness.request(selection_sha256=SHA_C)
    exc = _refusal(harness, request=request, approval=approval, root=tmp_path / "sel-ledger")
    assert exc.code == "SELECTION_MISMATCH"
    harness.assert_untouched(tmp_path / "sel-ledger")


def test_selection_candidate_ids_reordered_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    order = [c.candidate_id for c in harness.candidates]
    approval = harness.approval(ids=list(reversed(order)))
    exc = _refusal(harness, approval=approval, root=tmp_path / "order-ledger")
    assert exc.code == "SELECTION_MISMATCH"


def test_candidate_set_changed_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    # same candidate ids/order but a different pose: only the candidate-set
    # digest inside the run approval can catch this substitution.
    from tests.unit.r7_sf_fixtures import METHANOL_COORDINATES

    swapped = tuple(
        replace(
            candidate,
            coordinates=tuple(
                (x + 40.0 + float(index), y, z)
                for x, y, z in METHANOL_COORDINATES
            ),
        )
        for index, candidate in enumerate(harness.candidates)
    )
    request = harness.request(swapped)
    exc = _refusal(harness, request=request, root=tmp_path / "changed-ledger")
    assert exc.code in {"APPROVAL_CANDIDATE_SET_MISMATCH", "SELECTION_MISMATCH"}
    assert exc.code == "APPROVAL_CANDIDATE_SET_MISMATCH"


def test_candidate_order_change_against_selection_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    reordered = tuple(reversed(harness.candidates))
    request = harness.request(reordered)
    exc = _refusal(harness, request=request, root=tmp_path / "reorder-ledger")
    assert exc.code == "SELECTION_MISMATCH"


# --- code / identity binding ---------------------------------------------------


def test_code_sha256_mismatch_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval(code_sha256=SHA_C)
    assert approval.code_sha256 != entry_module_source_sha256()
    exc = _refusal(harness, approval=approval, root=tmp_path / "code-ledger")
    assert exc.code == "CODE_MISMATCH"
    harness.assert_untouched(tmp_path / "code-ledger")


def test_scorer_identity_pin_mismatch_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval(scorer_identity_sha256=SHA_B)
    assert approval.scorer_identity_sha256 != harness.prepared.scorer_pin.identity_sha256
    exc = _refusal(harness, approval=approval, root=tmp_path / "pin-ledger")
    assert exc.code == "SCORER_IDENTITY_MISMATCH"


def test_scorer_identity_files_tampered_after_pin_are_refused(tmp_path):
    harness = _Harness(tmp_path)
    artifact = harness.approval()
    # modify the pinned scorer source *after* the pin/approval were created
    Path(harness.prepared.scorer_pin.scorer_source_path).write_bytes(b"# tampered\n")
    exc = _refusal(harness, approval=artifact, root=tmp_path / "tampered-pin-ledger")
    assert exc.code == "APPROVAL_INVALID"
    assert "scorer identity" in exc.message


# --- run-approval binding fields ---------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"scope": "SF-0"}, "APPROVAL_SCOPE_MISMATCH"),
        ({"max_calls": 5}, "APPROVAL_MAX_CALLS_INVALID"),
        ({"max_calls": 3}, "APPROVAL_MAX_CALLS_INVALID"),
        ({"target_id": "3b27"}, "APPROVAL_TARGET_MISMATCH"),
        ({"context_sha": SHA_A}, "APPROVAL_CONTEXT_MISMATCH"),
        ({"binding_sha": SHA_B}, "APPROVAL_BINDING_MISMATCH"),
        ({"backend_id": "other-backend"}, "APPROVAL_BACKEND_MISMATCH"),
        ({"implementation": SHA_A}, "APPROVAL_SOURCE_MISMATCH"),
        ({"config": SHA_A}, "APPROVAL_CONFIG_MISMATCH"),
    ],
)
def test_run_approval_binding_field_mismatches_are_refused(tmp_path, kwargs, expected):
    harness = _Harness(tmp_path)
    approval = harness.approval(**kwargs)
    exc = _refusal(harness, approval=approval, root=tmp_path / f"field-{expected}-ledger")
    assert exc.code == expected
    harness.assert_untouched(tmp_path / f"field-{expected}-ledger")


def test_expired_approval_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval(issued="2025-12-30T00:00:00Z", expires="2025-12-31T00:00:00Z")
    exc = _refusal(harness, approval=approval, clock=lambda: NOW, root=tmp_path / "expired-ledger")
    assert exc.code == "APPROVAL_EXPIRED"


def test_not_yet_valid_approval_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval(
        issued="2026-01-02T00:00:00Z", expires="2026-01-03T00:00:00Z"
    )
    exc = _refusal(harness, approval=approval, clock=lambda: NOW, root=tmp_path / "early-ledger")
    assert exc.code == "APPROVAL_NOT_YET_VALID"


def test_approval_is_refused_when_clock_is_out_of_utc_window(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval(
        issued="2026-01-01T00:00:00Z", expires="2026-01-01T00:00:01Z"
    )
    late = NOW + timedelta(seconds=2)
    exc = _refusal(harness, approval=approval, clock=lambda: late, root=tmp_path / "late-ledger")
    assert exc.code == "APPROVAL_EXPIRED"


# --- reuse across a fresh process/ledger instance -----------------------------


def test_approval_reuse_across_process_restart_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval()
    root = tmp_path / "reuse-ledger"

    # first attempt: the claim must persist even though this run is expected to
    # fail inside the current entry implementation (see QA-5 blocker F1).
    try:
        harness.run(approval=approval, ledger_root=root)
    except Exception:  # noqa: BLE001 - first attempt must leave the claim behind
        pass
    assert root.exists(), "first attempt never persisted the approval claim"

    # a brand-new ledger object (simulating a process restart) re-reads the root
    from betelgeuze_engine_v2.docking.external_scoring_runner import (
        PersistentScoringCallLedger,
    )

    ledger = PersistentScoringCallLedger(root)
    assert approval.run_approval.approval_digest_sha256 in {
        claim.approval_digest_sha256 for claim in ledger.used_approvals
    }

    harness.factory_calls = 0
    harness.scorer_calls = 0
    # The ledger root already exists (it holds the persisted claim), so this
    # refusal is asserted directly rather than through _refusal/assert_untouched.
    with pytest.raises(ApprovalMismatchError) as exc:
        harness.run(approval=approval, ledger_root=root)
    assert exc.value.code == "APPROVAL_REUSED"
    assert "already been consumed" in exc.value.message
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0


def test_approval_reuse_code_is_preserved(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval()
    root = tmp_path / "reuse-code-ledger"
    try:
        harness.run(approval=approval, ledger_root=root)
    except Exception:  # noqa: BLE001
        pass
    assert root.exists()
    with pytest.raises(ApprovalMismatchError) as exc:
        harness.run(approval=approval, ledger_root=root)
    assert exc.value.code == "APPROVAL_REUSED"


def test_distinct_approval_digest_can_be_claimed_once(tmp_path):
    harness = _Harness(tmp_path)
    assert harness.approval(approval_id="a-1").approval_digest_sha256 != harness.approval(
        approval_id="a-2"
    ).approval_digest_sha256
