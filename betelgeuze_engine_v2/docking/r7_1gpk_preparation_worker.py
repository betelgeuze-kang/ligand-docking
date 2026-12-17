"""SF-1A preparation worker and supervised-execution helpers (Wave 9).

The CLI runs this module as a child of the OS-level resource supervisor
(``scorer_resource_supervisor.run_supervised_call``).  The callable
``run_preparation_worker`` is the JSON protocol entry point; the module also
holds the shared approval/seam/verification helpers and the parent-side
evidence finalizer used after a supervisor timeout or crash.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Mapping, Sequence

from . import r7_1gpk_preparation as prep
from . import r7_1gpk_preparation_runner as runner_mod

WORKER_CONTRACT = "r7-sf1a-preparation-worker/1.0.0"
WORKER_MODULE = "betelgeuze_engine_v2.docking.r7_1gpk_preparation_worker"
WORKER_ATTR = "run_preparation_worker"
SYNTHETIC_DELAY_ENV = "SF1A_SYNTHETIC_DELAY_SECONDS"
PROGRESS_KIND = "preparation-run-progress"

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_APPROVAL_FAILED = 3
EXIT_RUN_FAILED = 4
EXIT_DEPENDENCY_MISSING = 5
EXIT_WALL_TIMEOUT = 6
EXIT_MEMORY_EXCEEDED = 7
EXIT_LIMITS_UNAVAILABLE = 8

SUPERVISOR_STATUS_EXIT_CODES = {
    "timeout": EXIT_WALL_TIMEOUT,
    "memory_exceeded": EXIT_MEMORY_EXCEEDED,
    "limits_unavailable": EXIT_LIMITS_UNAVAILABLE,
    "crashed": EXIT_RUN_FAILED,
    "protocol_error": EXIT_RUN_FAILED,
}
SUPERVISOR_STATUS_ABORT_CODES = {
    "timeout": "WALL_TIME_LIMIT_EXCEEDED",
    "memory_exceeded": "MEMORY_LIMIT_EXCEEDED",
    "limits_unavailable": "ADDRESS_SPACE_LIMIT_UNAVAILABLE",
    "crashed": "SUPERVISOR_CHILD_CRASHED",
    "protocol_error": "SUPERVISOR_PROTOCOL_ERROR",
}
SUPERVISOR_TIMEOUT_ABORT_CODE = "WALL_TIME_LIMIT_EXCEEDED"
SUPERVISOR_MEMORY_ABORT_CODE = "MEMORY_LIMIT_EXCEEDED"


class CliError(Exception):
    """A fail-closed error carrying a stable code and exit status."""

    def __init__(self, code: str, message: str, exit_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code


def _sha256_arg(value: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(ch not in "0123456789abcdef" for ch in value)
    ):
        raise CliError(
            "APPROVAL_SHA256_INVALID",
            "approval sha256 must be 64 lowercase hex characters",
            EXIT_USAGE,
        )
    return value


def _parse_approval_bytes(raw: bytes) -> runner_mod.SF1AApprovalArtifact:
    try:
        payload: Any = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise prep.PreparationError(
            runner_mod.APPROVAL_INVALID, f"approval file is not valid JSON: {exc}"
        ) from exc
    if not isinstance(payload, Mapping):
        raise prep.PreparationError(
            runner_mod.APPROVAL_INVALID, "approval file must contain a JSON object"
        )
    return runner_mod.SF1AApprovalArtifact.from_dict(payload)


def _check_dependencies_present() -> None:
    paths = runner_mod.source_binding_paths()
    missing = []
    for field_name, label in (
        ("loader_source_sha256", "RealCASFLoader (r7_1gpk_casf_loader.py)"),
        (
            "provider_source_sha256",
            "FrozenPDBComplexProvider (r7_1gpk_complex_provider.py)",
        ),
    ):
        path = paths.get(field_name)
        if path is None or not Path(path).is_file():
            missing.append(label)
    if missing:
        raise CliError(
            "DEPENDENCY_MISSING",
            "Agent A seam unavailable: " + ", ".join(missing),
            EXIT_DEPENDENCY_MISSING,
        )


def approval_gate(
    args: Any,
    *,
    now: Any = None,
    parse_approval: Callable[[bytes], runner_mod.SF1AApprovalArtifact] | None = None,
    check_dependencies: Callable[[], None] | None = None,
) -> tuple[runner_mod.SF1AApprovalArtifact, bytes]:
    """Validate approval bytes SHA, status/nonce/expiry, pins and claim binding."""

    parse_approval = parse_approval or _parse_approval_bytes
    check_dependencies = check_dependencies or _check_dependencies_present
    try:
        raw = runner_mod.verify_approval_file_sha256(
            args.approval, args.approval_sha256
        )
        approval = parse_approval(raw)
        runner_mod.verify_frozen_bindings(
            approval, now=now, synthetic_qa=bool(args.synthetic_qa)
        )
        runner_mod.verify_claim_path_binding(approval, args.claim_path)
        if Path(args.claim_path).exists():
            raise prep.PreparationError(
                runner_mod.CLAIM_ALREADY_CONSUMED,
                f"single-use claim path already exists: {args.claim_path}",
            )
        check_dependencies()
        runner_mod.verify_source_bindings(approval)
    except CliError:
        raise
    except prep.PreparationError as exc:
        code = (
            runner_mod.APPROVAL_INVALID
            if exc.code
            in {
                prep.CANDIDATE_MISSING,
                prep.CANDIDATE_NOT_APPROVED,
                prep.CANDIDATE_ORDER_MISMATCH,
                prep.DUPLICATE_CANDIDATE,
            }
            else exc.code
        )
        raise CliError(code, str(exc), EXIT_APPROVAL_FAILED) from exc
    return approval, raw


def _agent_a_classes() -> tuple[type[Any], type[Any]]:
    try:
        from .r7_1gpk_casf_loader import RealCASFLoader  # noqa: PLC0415
        from .r7_1gpk_complex_provider import (  # noqa: PLC0415
            FrozenPDBComplexProvider,
        )
    except ImportError as exc:
        raise CliError(
            "DEPENDENCY_MISSING",
            f"Agent A seam modules are not available yet: {exc}",
            EXIT_DEPENDENCY_MISSING,
        ) from exc
    return RealCASFLoader, FrozenPDBComplexProvider


def build_agent_a_seams(
    args: Any,
    approval: runner_mod.SF1AApprovalArtifact,
    *,
    loader_factory: Callable[..., Any] | None = None,
    provider_factory: Callable[..., Any] | None = None,
) -> tuple[Any, Any]:
    if loader_factory is None or provider_factory is None:
        real_loader_cls, real_provider_cls = _agent_a_classes()
    else:
        real_loader_cls, real_provider_cls = None, None
    try:
        if loader_factory is not None:
            loader = loader_factory(
                args.candidate_input_dir,
                expected_sha256_by_candidate=dict(
                    approval.casf_file_sha256_by_candidate
                ),
            )
        else:
            loader = real_loader_cls(
                args.candidate_input_dir,
                expected_sha256_by_candidate=dict(
                    approval.casf_file_sha256_by_candidate
                ),
            )
        provider_kwargs = {
            "expected_complex_sha256": approval.frame_complex_sha256,
            "frame_freeze_path": args.frame_freeze,
            "expected_frame_freeze_sha256": approval.frame_freeze_sha256,
            "reference_mapping_path": args.reference_mapping,
            "expected_reference_mapping_sha256": approval.reference_mapping_sha256,
            "expected_reference_mapping_artifact_sha256": (
                approval.reference_mapping_artifact_sha256
            ),
        }
        if provider_factory is not None:
            provider = provider_factory(args.complex_pdb, **provider_kwargs)
        else:
            provider = real_provider_cls(args.complex_pdb, **provider_kwargs)
    except CliError:
        raise
    except prep.PreparationError:
        raise
    except Exception as exc:
        raise CliError(
            "DEPENDENCY_CONSTRUCTION_FAILED",
            f"Agent A seam construction failed: {exc}",
            EXIT_DEPENDENCY_MISSING,
        ) from exc
    return loader, provider


def verify_persisted_result(
    output_dir: str | Path, expected: runner_mod.PreparationRunResult
) -> dict[str, Any]:
    """Independently reload result.json and verify its SHA bindings."""

    result_path = Path(output_dir) / "result.json"
    try:
        raw = result_path.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise prep.PreparationError(
            runner_mod.RELOAD_VERIFICATION_FAILED,
            f"cannot reload persisted result: {exc}",
        ) from exc
    if not isinstance(payload, dict):
        raise prep.PreparationError(
            runner_mod.RELOAD_VERIFICATION_FAILED,
            "persisted result wrapper must be an object",
        )
    result_payload = payload.get("result")
    if not isinstance(result_payload, dict):
        raise prep.PreparationError(
            runner_mod.RELOAD_VERIFICATION_FAILED,
            "persisted result payload missing",
        )
    if result_payload != expected.to_dict():
        raise prep.PreparationError(
            runner_mod.RELOAD_VERIFICATION_FAILED,
            "persisted result payload differs from in-memory result",
        )
    expected_sha = hashlib.sha256(
        prep._canonical_json(result_payload).encode("utf-8")
    ).hexdigest()
    if (
        payload.get("result_sha256") != expected_sha
        or payload.get("preparation_binding_sha256")
        != expected.preparation_binding_sha256
        or payload.get("kind") != "preparation-run-result"
        or payload.get("contract") != runner_mod.RUNNER_CONTRACT
    ):
        raise prep.PreparationError(
            runner_mod.RELOAD_VERIFICATION_FAILED,
            "persisted result wrapper SHA/contract verification failed",
        )
    return payload


def summarize_result(
    result: runner_mod.PreparationRunResult,
    payload: Mapping[str, Any],
    *,
    approval_file_sha: str,
    output_dir: str | os.PathLike[str],
) -> dict[str, Any]:
    result_dict = result.to_dict()
    statuses = {
        row.candidate_id: {
            "status": row.status,
            "status_detail": row.status_detail,
            "failure_code": row.failure.error_code if row.failure else None,
        }
        for row in result.candidates
    }
    return {
        "status": result.status,
        "approval_id": result.approval_id,
        "approval_file_sha256": approval_file_sha,
        "preparation_policy": result.preparation_policy,
        "preparation_binding_sha256": result.preparation_binding_sha256,
        "result_sha256": payload["result_sha256"],
        "output_dir": str(output_dir),
        "attempted_count": result.attempted_count,
        "completed_count": result.completed_count,
        "failed_count": result.failed_count,
        "not_run_count": result.not_run_count,
        "candidate_count": result.candidate_count,
        "candidate_statuses": statuses,
        "abort_code": result.abort_code,
        "abort_message": result.abort_message,
        "wall_elapsed_seconds": result.wall_elapsed_seconds,
        "wall_time_limit_seconds": result.wall_time_limit_seconds,
        "peak_rss_bytes": result.peak_rss_bytes,
        "address_space_limit_bytes": result.address_space_limit_bytes,
        "address_space_limit_kind": result.address_space_limit_kind,
        "observed_memory_kind": result.observed_memory_kind,
        "address_space_limit_enforced": result.address_space_limit_enforced,
        "applied_soft_limit_bytes": result.applied_soft_limit_bytes,
        "applied_hard_limit_bytes": result.applied_hard_limit_bytes,
        "scorer_called": False,
        "scorer_status": result.scorer_status,
        "evaluator_calls_before": result.evaluator_calls_before,
        "evaluator_calls_after": result.evaluator_calls_after,
        "result_keys": sorted(result_dict),
    }


def execute_cli(
    args: Any,
    *,
    loader_factory: Callable[..., Any] | None = None,
    provider_factory: Callable[..., Any] | None = None,
    runner_factory: Callable[..., Any] | None = None,
    now: Any = None,
    approval_gate_fn: Callable[..., Any] | None = None,
    build_seams_fn: Callable[..., Any] | None = None,
    verify_fn: Callable[..., Any] | None = None,
    pre_candidate_hook: Callable[[], None] | None = None,
    enforce_address_space_limit: bool = True,
) -> dict[str, Any]:
    """Run the complete fail-closed CLI flow and return a result summary."""

    gate = approval_gate_fn or approval_gate
    seams_builder = build_seams_fn or build_agent_a_seams
    verifier = verify_fn or verify_persisted_result
    approval, raw = gate(args, now=now)
    approval_file_sha = hashlib.sha256(raw).hexdigest()
    try:
        loader, provider = seams_builder(
            args,
            approval,
            loader_factory=loader_factory,
            provider_factory=provider_factory,
        )
        try:
            candidate_set = runner_mod.build_candidate_set_for_approval(
                approval, synthetic_qa=bool(args.synthetic_qa)
            )
        except prep.PreparationError as exc:
            raise CliError(exc.code, str(exc), EXIT_APPROVAL_FAILED) from exc
        binding_inputs = runner_mod.SF1ABindingInputs(
            candidate_set=candidate_set,
            casf_loader=loader,
            complex_provider=provider,
        )
        runner_kwargs: dict[str, Any] = {
            "binding_inputs": binding_inputs,
            "claim_path": args.claim_path,
            "output_dir": args.output_dir,
            "approval_sha256": approval_file_sha,
            "synthetic_qa": bool(args.synthetic_qa),
            "enforce_address_space_limit": enforce_address_space_limit,
            "pre_candidate_hook": pre_candidate_hook,
        }
        if runner_factory is not None:
            runner = runner_factory(approval, **runner_kwargs)
        else:
            runner = runner_mod.SF1APreparationRunner(approval, **runner_kwargs)
        result = runner.run()
        if not isinstance(result, runner_mod.PreparationRunResult):
            raise CliError(
                "RUNNER_RESULT_INVALID",
                "runner did not return a PreparationRunResult",
                EXIT_RUN_FAILED,
            )
        payload = verifier(args.output_dir, result)
    except CliError:
        raise
    except prep.PreparationError as exc:
        exit_code = (
            EXIT_LIMITS_UNAVAILABLE
            if exc.code == runner_mod.ADDRESS_SPACE_LIMIT_UNAVAILABLE
            else EXIT_RUN_FAILED
        )
        raise CliError(exc.code, str(exc), exit_code) from exc
    return summarize_result(
        result,
        payload,
        approval_file_sha=approval_file_sha,
        output_dir=args.output_dir,
    )


def _worker_args_from_payload(payload: Any) -> SimpleNamespace:
    if not isinstance(payload, Mapping):
        raise CliError(
            "WORKER_PAYLOAD_INVALID", "worker payload must be a JSON object", EXIT_USAGE
        )
    required = (
        "approval",
        "approval_sha256",
        "claim_path",
        "output_dir",
        "candidate_input_dir",
        "complex_pdb",
        "frame_freeze",
        "reference_mapping",
        "wall_seconds",
    )
    values: dict[str, Any] = {}
    for name in required:
        if name not in payload:
            raise CliError(
                "WORKER_PAYLOAD_INVALID",
                f"worker payload missing {name}",
                EXIT_USAGE,
            )
    for name in required:
        if name == "wall_seconds":
            continue
        value = payload[name]
        if not isinstance(value, str) or not value:
            raise CliError(
                "WORKER_PAYLOAD_INVALID",
                f"worker payload {name} must be a non-empty string",
                EXIT_USAGE,
            )
        values[name] = value
    _sha256_arg(values["approval_sha256"])
    synthetic_qa = payload.get("synthetic_qa", False)
    if not isinstance(synthetic_qa, bool):
        raise CliError(
            "WORKER_PAYLOAD_INVALID", "synthetic_qa must be a boolean", EXIT_USAGE
        )
    values["synthetic_qa"] = synthetic_qa
    wall = payload["wall_seconds"]
    if isinstance(wall, bool) or not isinstance(wall, (int, float)):
        raise CliError(
            "WALL_SECONDS_INVALID",
            "wall_seconds must be a positive finite number <= 300",
            EXIT_USAGE,
        )
    wall_value = float(wall)
    if not math.isfinite(wall_value) or wall_value <= 0 or wall_value > 300:
        raise CliError(
            "WALL_SECONDS_INVALID",
            "wall_seconds must be a positive finite number <= 300",
            EXIT_USAGE,
        )
    values["wall_seconds"] = wall_value
    return SimpleNamespace(**values)


def synthetic_delay_hook(args: Any) -> Callable[[], None] | None:
    """Return a sleep hook only for explicitly synthetic QA runs."""

    if not getattr(args, "synthetic_qa", False):
        return None
    raw = os.environ.get(SYNTHETIC_DELAY_ENV)
    if raw is None or raw.strip() == "":
        return None
    try:
        delay = float(raw)
    except ValueError as exc:
        raise CliError(
            "SYNTHETIC_DELAY_INVALID",
            f"{SYNTHETIC_DELAY_ENV} must be a finite non-negative number",
            EXIT_USAGE,
        ) from exc
    if not math.isfinite(delay) or delay < 0:
        raise CliError(
            "SYNTHETIC_DELAY_INVALID",
            f"{SYNTHETIC_DELAY_ENV} must be a finite non-negative number",
            EXIT_USAGE,
        )

    def _sleep() -> None:
        if delay > 0:
            time.sleep(delay)

    return _sleep


class _DelayedComplexProvider:
    """Synthetic-QA-only wrapper that delays before the first complex load.

    The claim and the ``claimed`` progress checkpoint are already durable when
    the runner calls this method, so a supervisor wall-time kill preserves
    partial evidence instead of losing the run.
    """

    def __init__(self, inner: Any, hook: Callable[[], None]) -> None:
        self._inner = inner
        self._hook = hook

    def load(self) -> Any:
        self._hook()
        return self._inner.load()


def run_preparation_worker(payload: Mapping[str, Any]) -> dict[str, Any]:
    """JSON-protocol callable executed inside the supervised child process."""

    try:
        args = _worker_args_from_payload(payload)
        hook = synthetic_delay_hook(args)
        seams_builder = build_agent_a_seams

        if hook is not None:

            def _delayed_seams(
                seam_args: Any,
                approval: runner_mod.SF1AApprovalArtifact,
                **kwargs: Any,
            ) -> tuple[Any, Any]:
                loader, provider = build_agent_a_seams(seam_args, approval, **kwargs)
                return loader, _DelayedComplexProvider(provider, hook)

            seams_builder = _delayed_seams

        summary = execute_cli(
            args,
            build_seams_fn=seams_builder,
            # The delay hook is installed at the provider seam instead of the
            # runner's synthetic hook so it fires after claim persistence.
            pre_candidate_hook=None,
            enforce_address_space_limit=True,
        )
        return {
            "contract": WORKER_CONTRACT,
            "kind": "preparation-worker-response",
            "worker_status": "OK",
            "summary": summary,
        }
    except CliError as exc:
        return {
            "contract": WORKER_CONTRACT,
            "kind": "preparation-worker-response",
            "worker_status": "REFUSED",
            "error_code": exc.code,
            "message": exc.message,
            "exit_code": exc.exit_code,
        }
    except prep.PreparationError as exc:
        exit_code = (
            EXIT_LIMITS_UNAVAILABLE
            if exc.code == runner_mod.ADDRESS_SPACE_LIMIT_UNAVAILABLE
            else EXIT_RUN_FAILED
        )
        return {
            "contract": WORKER_CONTRACT,
            "kind": "preparation-worker-response",
            "worker_status": "REFUSED",
            "error_code": exc.code,
            "message": str(exc),
            "exit_code": exit_code,
        }
    except MemoryError:
        # Let the supervisor child report memory_exceeded (exit code 86)
        # instead of converting the allocation failure into a protocol reply.
        raise
    except Exception as exc:  # fail closed without hiding the worker crash
        return {
            "contract": WORKER_CONTRACT,
            "kind": "preparation-worker-response",
            "worker_status": "ERROR",
            "error_code": "WORKER_INTERNAL_ERROR",
            "message": f"{type(exc).__name__}: {exc}",
            "exit_code": EXIT_RUN_FAILED,
        }


def _canonical_sha256(payload: Any) -> str:
    return hashlib.sha256(prep._canonical_json(payload).encode("utf-8")).hexdigest()


def _load_progress(output_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    path = output_dir / "progress.json"
    if not path.is_file():
        return None, None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"cannot reload progress.json: {exc}"
    if not isinstance(payload, dict):
        return None, "progress.json is not an object"
    if payload.get("kind") != PROGRESS_KIND:
        return None, "progress.json kind mismatch"
    body = {key: value for key, value in payload.items() if key != "progress_sha256"}
    if _canonical_sha256(body) != payload.get("progress_sha256"):
        return None, "progress.json sha mismatch"
    return payload, None


def _failure_evidence_state(
    output_dir: Path, candidate_ids: Sequence[str]
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "progress_present": False,
        "progress_trusted": False,
        "result_present": False,
        "result_sha256": None,
        "failure_ledger_present": False,
        "claim_present": False,
        "candidate_ids": list(candidate_ids),
    }
    if not output_dir.is_dir():
        state["output_dir_present"] = False
        return state
    state["output_dir_present"] = True
    state["claim_present"] = (output_dir / "claim_receipt.json").is_file()
    result_path = output_dir / "result.json"
    if result_path.is_file():
        state["result_present"] = True
        try:
            wrapper = json.loads(result_path.read_text(encoding="utf-8"))
            if isinstance(wrapper, dict):
                state["result_sha256"] = wrapper.get("result_sha256")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            state["result_sha256"] = None
    state["failure_ledger_present"] = (output_dir / "failure_ledger.json").is_file()
    progress, error = _load_progress(output_dir)
    state["progress_present"] = (output_dir / "progress.json").is_file()
    if progress is not None:
        state["progress_trusted"] = True
        rows = progress.get("candidates")
        state["progress_candidate_count"] = len(rows) if isinstance(rows, list) else 0
        state["progress_phase"] = progress.get("phase")
    elif error:
        state["progress_error"] = error
    return state


def persist_supervisor_failure(
    payload: Mapping[str, Any], supervision: Mapping[str, Any]
) -> dict[str, Any]:
    """Preserve partial evidence after timeout/memory/crash; never overwrite.

    The worker checkpoints ``progress.json`` at claim, receptor and candidate
    boundaries.  This parent-side finalizer converts the last trusted
    checkpoint into a terminal ABORTED result wrapper, failure ledger and
    supervisor evidence file.  Existing files (especially ``result.json`` and
    ``failure_ledger.json``) are never overwritten.
    """

    output_dir = Path(str(payload.get("output_dir", "")))
    candidate_ids = [str(cid) for cid in payload.get("candidate_ids", []) or []]
    supervisor_status = str(supervision.get("status", "protocol_error"))
    supervisor_detail = str(
        supervision.get("error") or supervision.get("error_type") or supervisor_status
    )
    state = _failure_evidence_state(output_dir, candidate_ids)
    evidence: dict[str, Any] = {
        "contract": WORKER_CONTRACT,
        "kind": "supervisor-failure-finalization",
        "supervisor_status": supervisor_status,
        "supervisor_detail": supervisor_detail,
        "exit_code": SUPERVISOR_STATUS_EXIT_CODES.get(
            supervisor_status, EXIT_RUN_FAILED
        ),
        "abort_code": SUPERVISOR_STATUS_ABORT_CODES.get(
            supervisor_status, "SUPERVISOR_PROTOCOL_ERROR"
        ),
        "state": state,
        "result_written": False,
        "failure_ledger_written": False,
        "supervisor_failure_written": False,
        "errors": [],
    }
    if not state.get("output_dir_present"):
        return evidence
    if not candidate_ids:
        progress, _ = _load_progress(output_dir)
        if progress is not None and isinstance(progress.get("candidate_ids"), list):
            candidate_ids = [str(cid) for cid in progress["candidate_ids"]]

    progress, progress_error = _load_progress(output_dir)
    abort_code = evidence["abort_code"]
    not_run_detail = f"NOT_RUN: supervisor {supervisor_status}: {supervisor_detail}"
    rows: list[dict[str, Any]] = []
    progress_metrics: dict[str, Any] = {}
    claim_receipt: dict[str, Any] | None = None
    result_dict: dict[str, Any] | None = None
    if progress is not None:
        progress_metrics = (
            progress.get("resource_metrics")
            if isinstance(progress.get("resource_metrics"), dict)
            else {}
        )
        if isinstance(progress.get("claim_receipt"), dict):
            claim_receipt = progress["claim_receipt"]
        candidate_rows = progress.get("candidates")
        if isinstance(candidate_rows, list) and all(
            isinstance(row, dict) for row in candidate_rows
        ):
            rows = candidate_rows
        progress_ids = progress.get("candidate_ids")
        if isinstance(progress_ids, list) and progress_ids:
            candidate_ids = [str(cid) for cid in progress_ids]
        row_ids = [row.get("candidate_id") for row in rows if isinstance(row, dict)]
        if (
            rows
            and sorted(row_ids) == sorted(candidate_ids)
            and progress.get("receptor_system_sha256") is not None
            and progress.get("receptor_coordinates_sha256") is not None
            and progress.get("reference_coordinates_sha256") is not None
            and claim_receipt is not None
            and all(
                isinstance(row.get("contract"), str)
                and row.get("status") in {"COMPLETED", "FAILED", "NOT_RUN"}
                for row in rows
            )
        ):
            for row in rows:
                if row.get("status") == "NOT_RUN":
                    row["status_detail"] = not_run_detail
            completed = sum(1 for row in rows if row.get("status") == "COMPLETED")
            failed = sum(1 for row in rows if row.get("status") == "FAILED")
            not_run = sum(1 for row in rows if row.get("status") == "NOT_RUN")
            supervisor_wall = supervision.get("wall_seconds")
            progress_wall = progress_metrics.get("wall_elapsed_seconds", 0.0)
            try:
                elapsed = max(float(progress_wall), float(supervisor_wall or 0.0))
            except (TypeError, ValueError):
                elapsed = float(supervisor_wall or 0.0)
            wall_limit = supervision.get("wall_limit_seconds", 300.0)
            try:
                wall_limit_int = max(1, int(math.ceil(float(wall_limit))))
            except (TypeError, ValueError):
                wall_limit_int = runner_mod.WALL_TIME_LIMIT_SECONDS
            failures = progress.get("failures")
            if not isinstance(failures, list):
                failures = []
            result_dict = {
                "contract": runner_mod.RUNNER_CONTRACT,
                "approval_id": progress.get("approval_id"),
                "status": "ABORTED",
                "preparation_policy": progress.get("preparation_policy"),
                "attempted_count": completed + failed,
                "completed_count": completed,
                "failed_count": failed,
                "not_run_count": not_run,
                "candidate_count": len(candidate_ids),
                "candidates": rows,
                "failures": failures,
                "receptor_system_sha256": progress.get("receptor_system_sha256"),
                "receptor_coordinates_sha256": progress.get(
                    "receptor_coordinates_sha256"
                ),
                "reference_coordinates_sha256": progress.get(
                    "reference_coordinates_sha256"
                ),
                "reference_mapping_sha256": progress.get("reference_mapping_sha256"),
                "preparation_binding_sha256": None,
                "claim_receipt": claim_receipt,
                "abort_code": abort_code,
                "abort_message": (
                    f"supervisor {supervisor_status}: {supervisor_detail}"
                ),
                "wall_elapsed_seconds": elapsed,
                "wall_time_limit_seconds": wall_limit_int,
                "peak_rss_bytes": progress_metrics.get("peak_rss_bytes", 0),
                "address_space_limit_bytes": progress_metrics.get(
                    "address_space_limit_bytes",
                    runner_mod.ADDRESS_SPACE_LIMIT_BYTES,
                ),
                "address_space_limit_kind": runner_mod.ADDRESS_SPACE_LIMIT_KIND,
                "observed_memory_kind": runner_mod.OBSERVED_MEMORY_KIND,
                "address_space_limit_enforced": bool(
                    progress_metrics.get("address_space_limit_enforced", False)
                ),
                "applied_soft_limit_bytes": progress_metrics.get(
                    "applied_soft_limit_bytes"
                ),
                "applied_hard_limit_bytes": progress_metrics.get(
                    "applied_hard_limit_bytes"
                ),
                "scorer_called": False,
                "scorer_status": runner_mod.RUNNER_SCORER_STATUS,
                "evaluator_calls_before": runner_mod.EVALUATOR_CALLS_AT_WAVE7_AUTHORING,
                "evaluator_calls_after": runner_mod.EVALUATOR_CALLS_AT_WAVE7_AUTHORING,
                "output_dir": str(output_dir),
                "hydrogen_geometry": runner_mod.hydrogen_geometry_entries(rows),
                "hydrogen_geometry_status": runner_mod.summarize_hydrogen_geometry(
                    rows
                ),
                "sf1b_called": False,
                "sf1c_called": False,
                "sf1b_calls": 0,
                "sf1c_calls": 0,
                "native_scorer_calls": 0,
            }
            result_dict["resource_metrics"] = {
                "wall_elapsed_seconds": elapsed,
                "wall_time_limit_seconds": wall_limit_int,
                "peak_rss_bytes": result_dict["peak_rss_bytes"],
                "address_space_limit_bytes": result_dict["address_space_limit_bytes"],
                "address_space_limit_kind": runner_mod.ADDRESS_SPACE_LIMIT_KIND,
                "observed_memory_kind": runner_mod.OBSERVED_MEMORY_KIND,
                "address_space_limit_enforced": result_dict[
                    "address_space_limit_enforced"
                ],
                "applied_soft_limit_bytes": result_dict["applied_soft_limit_bytes"],
                "applied_hard_limit_bytes": result_dict["applied_hard_limit_bytes"],
            }

    # 1) result.json: exclusive write only if the worker never wrote one.
    result_path = output_dir / "result.json"
    if result_dict is not None and not result_path.exists():
        wrapper = {
            "contract": runner_mod.RUNNER_CONTRACT,
            "kind": "preparation-run-result",
            "result": result_dict,
            "scorer_status": runner_mod.RUNNER_SCORER_STATUS,
            "preparation_binding_sha256": None,
            "result_sha256": _canonical_sha256(result_dict),
            "terminated_by_supervisor": True,
            "supervisor_status": supervisor_status,
            "supervisor_detail": supervisor_detail,
            "supervisor_exit_code": supervision.get("exit_code"),
            "supervisor_signal": supervision.get("signal"),
            "supervisor_killed": bool(supervision.get("killed", False)),
            "supervisor_wall_seconds": supervision.get("wall_seconds"),
            "supervisor_wall_limit_seconds": supervision.get("wall_limit_seconds"),
            "supervisor_limits_enforced": supervision.get("limits_enforced"),
            "supervisor_effective_address_space_limit_bytes": supervision.get(
                "effective_address_space_limit_bytes"
            ),
        }
        try:
            runner_mod._write_json(result_path, wrapper)
            evidence["result_written"] = True
            runner_mod.verify_result_evidence_file(result_path)
        except prep.PreparationError as exc:
            evidence["errors"].append(f"result.json: {exc.code}: {exc}")

    # 2) failure_ledger.json: exclusive write only if the runner did not finish.
    ledger_path = output_dir / "failure_ledger.json"
    if not ledger_path.exists():
        if result_dict is not None:
            candidate_statuses = [
                {
                    "candidate_id": row.get("candidate_id"),
                    "status": row.get("status"),
                    "status_detail": row.get("status_detail"),
                    "failure": row.get("failure"),
                }
                for row in rows
            ]
            failures = result_dict.get("failures", [])
            counts = {
                "attempted_count": result_dict["attempted_count"],
                "completed_count": result_dict["completed_count"],
                "failed_count": result_dict["failed_count"],
                "not_run_count": result_dict["not_run_count"],
                "candidate_count": result_dict["candidate_count"],
                "approval_id": result_dict["approval_id"],
                "wall_elapsed_seconds": result_dict["wall_elapsed_seconds"],
                "wall_time_limit_seconds": result_dict["wall_time_limit_seconds"],
                "peak_rss_bytes": result_dict["peak_rss_bytes"],
                "address_space_limit_bytes": result_dict["address_space_limit_bytes"],
                "address_space_limit_kind": runner_mod.ADDRESS_SPACE_LIMIT_KIND,
                "observed_memory_kind": runner_mod.OBSERVED_MEMORY_KIND,
                "address_space_limit_enforced": result_dict[
                    "address_space_limit_enforced"
                ],
                "applied_soft_limit_bytes": result_dict["applied_soft_limit_bytes"],
                "applied_hard_limit_bytes": result_dict["applied_hard_limit_bytes"],
            }
        else:
            candidate_statuses = [
                {
                    "candidate_id": candidate_id,
                    "status": "NOT_RUN",
                    "status_detail": not_run_detail,
                    "failure": None,
                }
                for candidate_id in candidate_ids
            ]
            failures = []
            counts = {
                "attempted_count": 0,
                "completed_count": 0,
                "failed_count": 0,
                "not_run_count": len(candidate_ids),
                "candidate_count": len(candidate_ids),
                "approval_id": payload.get("approval_id"),
                "wall_elapsed_seconds": supervision.get("wall_seconds", 0.0),
                "wall_time_limit_seconds": supervision.get(
                    "wall_limit_seconds", runner_mod.WALL_TIME_LIMIT_SECONDS
                ),
                "peak_rss_bytes": 0,
                "address_space_limit_bytes": progress_metrics.get(
                    "address_space_limit_bytes",
                    runner_mod.ADDRESS_SPACE_LIMIT_BYTES,
                ),
                "address_space_limit_kind": runner_mod.ADDRESS_SPACE_LIMIT_KIND,
                "observed_memory_kind": runner_mod.OBSERVED_MEMORY_KIND,
                "address_space_limit_enforced": bool(
                    progress_metrics.get("address_space_limit_enforced", False)
                ),
                "applied_soft_limit_bytes": progress_metrics.get(
                    "applied_soft_limit_bytes"
                ),
                "applied_hard_limit_bytes": progress_metrics.get(
                    "applied_hard_limit_bytes"
                ),
            }
        ledger: dict[str, Any] = {
            "contract": runner_mod.RUNNER_CONTRACT,
            "kind": "failure-accounting",
            **counts,
            "abort_code": abort_code,
            "abort_message": f"supervisor {supervisor_status}: {supervisor_detail}",
            "failures": failures,
            "candidate_statuses": candidate_statuses,
            "no_automatic_regeneration": True,
            "no_automatic_retry": True,
            "terminated_by_supervisor": True,
            "supervisor_status": supervisor_status,
            "supervisor_detail": supervisor_detail,
            "supervisor_exit_code": supervision.get("exit_code"),
            "supervisor_signal": supervision.get("signal"),
            "supervisor_killed": bool(supervision.get("killed", False)),
            "supervisor_wall_seconds": supervision.get("wall_seconds"),
            "supervisor_wall_limit_seconds": supervision.get("wall_limit_seconds"),
            "supervisor_effective_address_space_limit_bytes": supervision.get(
                "effective_address_space_limit_bytes"
            ),
            "supervisor_progress_trusted": progress is not None,
        }
        if progress_error:
            ledger["progress_error"] = progress_error
        ledger["ledger_sha256"] = _canonical_sha256(ledger)
        try:
            runner_mod._write_json(ledger_path, ledger)
            evidence["failure_ledger_written"] = True
        except prep.PreparationError as exc:
            evidence["errors"].append(f"failure_ledger.json: {exc.code}: {exc}")

    # 3) supervisor_failure.json: exclusive evidence record, always attempted.
    supervisor_path = output_dir / "supervisor_failure.json"
    if not supervisor_path.exists():
        supervisor_payload = {
            "contract": WORKER_CONTRACT,
            "kind": "supervisor-failure-evidence",
            "approval_id": payload.get("approval_id"),
            "output_dir": str(output_dir),
            "supervisor": dict(supervision),
            "finalization": {
                "status": supervisor_status,
                "abort_code": abort_code,
                "result_written_by_parent": evidence["result_written"],
                "failure_ledger_written_by_parent": evidence["failure_ledger_written"],
                "progress_trusted": progress is not None,
                "progress_error": progress_error,
                "result_present": result_path.is_file(),
                "result_sha256": _failure_evidence_state(output_dir, candidate_ids).get(
                    "result_sha256"
                ),
                "no_automatic_retry": True,
                "no_overwrite": True,
            },
        }
        try:
            runner_mod._write_json(supervisor_path, supervisor_payload)
            evidence["supervisor_failure_written"] = True
        except prep.PreparationError as exc:
            evidence["errors"].append(f"supervisor_failure.json: {exc.code}: {exc}")
    evidence["state"] = _failure_evidence_state(output_dir, candidate_ids)
    return evidence


__all__ = [
    "EXIT_APPROVAL_FAILED",
    "EXIT_DEPENDENCY_MISSING",
    "EXIT_LIMITS_UNAVAILABLE",
    "EXIT_MEMORY_EXCEEDED",
    "EXIT_OK",
    "EXIT_RUN_FAILED",
    "EXIT_USAGE",
    "EXIT_WALL_TIMEOUT",
    "SUPERVISOR_STATUS_ABORT_CODES",
    "SUPERVISOR_STATUS_EXIT_CODES",
    "SYNTHETIC_DELAY_ENV",
    "WORKER_ATTR",
    "WORKER_CONTRACT",
    "WORKER_MODULE",
    "CliError",
    "SYNTHETIC_DELAY_ENV",
    "approval_gate",
    "build_agent_a_seams",
    "execute_cli",
    "persist_supervisor_failure",
    "run_preparation_worker",
    "synthetic_delay_hook",
    "verify_persisted_result",
]
