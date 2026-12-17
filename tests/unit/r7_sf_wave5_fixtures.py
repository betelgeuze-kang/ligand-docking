"""Shared synthetic fixtures for the R7-SF Wave 5 unit tests.

Nothing here loads a CASF input, imports the native extension, or calls a real
scorer.  The synthetic 1gpk shared context is pinned with synthetic files so the
static identity verifier can hash bytes.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    Sf1ExecutionApproval,
    Sf1ScoringRequest,
    entry_module_source_sha256,
)
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    NativeExtensionIdentityPin,
    PreparedTargetScoringInputs,
    ScorerBackendReceiptBinding,
    ScorerIdentityPin,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (
    REAL_SCORER_MODULE,
    REAL_SCORER_QUALNAME,
    create_candidate_scorer_binding,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    build_external_scoring_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (
    ExternalScoringContext,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    ScoringRunApproval,
    candidate_set_sha256,
)
from betelgeuze_engine_v2.docking.external_synthetic_target_context import (
    Sf1SyntheticSharedContext,
    build_synthetic_shared_context,
)
from betelgeuze_engine_v2.docking.external_target_context_contract import (
    TargetContextBuildResult,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SELECTION_PATH = REPO_ROOT / "r7-evidence" / "r7-sf-1-selection" / "selection.json"
SELECTION_SHA256 = "cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd"
CANDIDATE_SET_SHA256 = "948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489"
SELECTION_CANDIDATE_IDS = (
    "1gpk_159",
    "1gpk_182",
    "1gpk_194",
    "1gpk_231",
)
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_D = "d" * 64
SHA_F = "f" * 64


def selection_evidence_sha256() -> str:
    return hashlib.sha256(SELECTION_PATH.read_bytes()).hexdigest()


def selection_evidence_ids() -> tuple[str, ...]:
    payload = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
    return tuple(payload["candidate_ids"])


def synthetic_context() -> Sf1SyntheticSharedContext:
    return build_synthetic_shared_context("1gpk")


def synthetic_pin(tmp_path: Path, context: ExternalScoringContext) -> ScorerIdentityPin:
    source = tmp_path / "synthetic_scorer_v1.py"
    if not source.exists():
        source.write_bytes(b"# synthetic scorer source for wave5 tests\n")
    extension = tmp_path / "betelgeuze_engine_v2_native.synthetic.so"
    if not extension.exists():
        extension.write_bytes(b"synthetic native extension bytes for wave5")
    cargo = tmp_path / "Cargo.lock"
    if not cargo.exists():
        cargo.write_bytes(b"synthetic cargo lock bytes\n")
    native = NativeExtensionIdentityPin.from_files(
        extension_path=extension,
        cargo_lock_path=cargo,
        backend_version="0.0.0-synthetic",
        rustc_version="rustc synthetic",
        target_triple="x86_64-unknown-linux-gnu",
        build_flags=("profile=synthetic",),
    )
    receipt = ScorerBackendReceiptBinding.from_native_pin(
        native,
        implementation_source_sha256=_sha(source.read_bytes()),
        options_fingerprint_sha256=SHA_D,
    )
    return ScorerIdentityPin(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        scorer_module=REAL_SCORER_MODULE,
        scorer_qualname=REAL_SCORER_QUALNAME,
        scorer_source_path=str(source),
        implementation_source_sha256=_sha(source.read_bytes()),
        scorer_config_sha256=context.scorer_config_sha256,
        scorer_context_fingerprint_sha256=SHA_F,
        backend_id="wave5-synthetic-backend",
        native_extension=native,
        backend_receipt=receipt,
    )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def prepared_target(
    tmp_path: Path,
    *,
    context: Sf1SyntheticSharedContext | None = None,
) -> PreparedTargetScoringInputs:
    shared = synthetic_context() if context is None else context
    pin = synthetic_pin(tmp_path, shared.context)
    binding = create_candidate_scorer_binding(
        context=shared.context,
        backend_id=pin.backend_id,
        implementation_source_sha256=pin.implementation_source_sha256,
        backend=pin.backend_receipt.backend,
        backend_version=pin.backend_receipt.backend_version,
        backend_options_fingerprint_sha256=(
            pin.backend_receipt.options_fingerprint_sha256
        ),
        backend_receipt_sha256=pin.backend_receipt.receipt_sha256,
        scorer_context_fingerprint_sha256=pin.scorer_context_fingerprint_sha256,
    )
    build = TargetContextBuildResult(
        context=shared.context,
        reused=False,
        loader_called=True,
        inputs_sha256=None,
    )
    return PreparedTargetScoringInputs(
        target_id=shared.target_id,
        context=shared.context,
        context_build=build,
        scorer_pin=pin,
        scorer_binding=binding,
        context_inputs_sha256=None,
    )


def make_request(
    tmp_path: Path,
    *,
    context: Sf1SyntheticSharedContext | None = None,
    prepared: PreparedTargetScoringInputs | None = None,
) -> tuple[Sf1ScoringRequest, PreparedTargetScoringInputs, Sf1SyntheticSharedContext]:
    shared = synthetic_context() if context is None else context
    target = prepared_target(tmp_path, context=shared) if prepared is None else prepared
    request = Sf1ScoringRequest(
        prepared_target=target,
        candidates=shared.candidates,
        selection_sha256=SELECTION_SHA256,
        selection_candidate_ids=SELECTION_CANDIDATE_IDS,
    )
    return request, target, shared


def make_run_approval(
    request: Sf1ScoringRequest,
    prepared: PreparedTargetScoringInputs,
    *,
    approval_id: str = "wave5-sf1-approval",
    max_calls: int = 4,
):
    batch = build_external_scoring_batch(
        request.prepared_target.context, request.candidates
    )
    return ScoringRunApproval.create(
        approval_id=approval_id,
        scope="SF-1",
        target_id=prepared.target_id,
        candidate_set_sha256=candidate_set_sha256(batch),
        context_fingerprint_sha256=prepared.context.fingerprint_sha256,
        binding_sha256=prepared.scorer_binding_sha256,
        backend_id=prepared.scorer_pin.backend_id,
        implementation_source_sha256=prepared.scorer_pin.implementation_source_sha256,
        scorer_config_fingerprint_sha256=prepared.context.scorer_config_sha256,
        max_calls=max_calls,
        issued_at_utc="2026-01-01T00:00:00Z",
        expires_at_utc="2026-01-02T00:00:00Z",
    )


def make_execution_approval(
    request: Sf1ScoringRequest,
    prepared: PreparedTargetScoringInputs,
    *,
    approval_id: str = "wave5-sf1-approval",
    code_sha256: str | None = None,
    selection_sha256: str | None = None,
    selection_candidate_ids: tuple[str, ...] | None = None,
    scorer_identity_sha256: str | None = None,
    ledger_root: str | Path | None = None,
) -> Sf1ExecutionApproval:
    run_approval = make_run_approval(
        request, prepared, approval_id=approval_id
    )
    return Sf1ExecutionApproval.create(
        run_approval,
        selection_sha256=(
            request.selection_sha256 if selection_sha256 is None else selection_sha256
        ),
        selection_candidate_ids=(
            request.selection_candidate_ids
            if selection_candidate_ids is None
            else selection_candidate_ids
        ),
        code_sha256=entry_module_source_sha256() if code_sha256 is None else code_sha256,
        scorer_identity_sha256=(
            prepared.scorer_pin.identity_sha256
            if scorer_identity_sha256 is None
            else scorer_identity_sha256
        ),
        ledger_root=ledger_root,
    )


def fixed_clock() -> datetime:
    return datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


class FakeResourceMonitor:
    """Deterministic protocol monitor: every snapshot uses the supplied pair."""

    def __init__(self, wall_seconds=0.0, rss_bytes=1024):
        from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
            ResourceSnapshot,
        )

        self._snapshot = ResourceSnapshot(
            wall_seconds=float(wall_seconds), rss_bytes=int(rss_bytes)
        )
        self.started = 0
        self.stopped = 0
        self.snapshot_calls = 0

    def start(self) -> None:
        self.started += 1

    def snapshot(self):
        self.snapshot_calls += 1
        return self._snapshot

    def stop(self) -> None:
        self.stopped += 1


def mock_scorer():
    calls = []

    def scorer(pose, context):
        from betelgeuze_engine_v2.docking.external_real_scorer_entry import ScoreResult

        calls.append((pose.candidate_id, context.fingerprint_sha256))
        return ScoreResult(score=float(len(calls)) * -1.5)

    return scorer, calls
