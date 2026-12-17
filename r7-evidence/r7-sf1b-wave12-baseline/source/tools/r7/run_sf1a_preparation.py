#!/usr/bin/env python3
"""Fail-closed CLI for SF-1A 1GPK ligand preparation (Wave 9).

The CLI validates the externally supplied approval artifact before importing
Agent A seams, then executes preparation in a child process supervised by
``scorer_resource_supervisor.run_supervised_call``.  The supervisor applies the
4 GiB ``RLIMIT_AS`` address-space limit in the child and enforces the whole-run
wall budget with an OS-level process-group kill.  A worker checkpoints
``progress.json`` at claim, receptor and candidate boundaries; on a supervisor
failure the parent preserves that partial evidence and marks remaining
candidates ``NOT_RUN`` (no retry, no overwrite).  No scorer and no SF-1B helper
is ever called.

Synthetic/static QA inputs are permitted only when ``--synthetic-qa`` is
explicitly passed; the default path keeps all frozen production anchors.

Exit codes:
  0  success (result.json written and independently reload-verified)
  2  argument/parse/payload refusal (including invalid --wall-seconds)
  3  approval/claim/preflight refusal
  4  dependency/execution/verification failure (including supervisor crash
     or protocol error)
  5  Agent A dependency module missing
  6  supervisor wall timeout (process group killed; partial evidence preserved)
  7  supervisor memory_exceeded (RLIMIT_AS exceeded in the child)
  8  supervisor limits_unavailable (platform/RLIMIT_AS unsupported; refused
     before any candidate input is loaded)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _install_isolated_package_stubs() -> None:
    """Load SF-1A modules without executing the heavy docking package __init__.

    The docking package eagerly imports torch/scorer modules whose shared
    libraries map more virtual address space than the 4 GiB RLIMIT_AS cap.
    SF-1A itself only needs pure-Python preparation/runner modules, so the
    CLI (and the supervised worker importing this module) installs namespace
    stubs with the real package paths before importing them.  If the real
    package was already imported by the host process/test, the stubs are not
    installed and normal semantics apply.
    """

    import types

    for name, relative in (
        ("betelgeuze_engine_v2", "betelgeuze_engine_v2"),
        ("betelgeuze_engine_v2.docking", "betelgeuze_engine_v2/docking"),
    ):
        if name in sys.modules:
            continue
        module = types.ModuleType(name)
        module.__path__ = [str(_REPO_ROOT / relative)]
        module.__package__ = name
        sys.modules[name] = module


_install_isolated_package_stubs()

from betelgeuze_engine_v2.docking import scorer_resource_supervisor as supervisor  # noqa: E402
from betelgeuze_engine_v2.docking import (  # noqa: E402
    r7_1gpk_preparation_worker as worker_mod,
)
from betelgeuze_engine_v2.docking import (  # noqa: E402
    r7_1gpk_preparation_runner as runner_mod,
)

EXIT_OK = worker_mod.EXIT_OK
EXIT_USAGE = worker_mod.EXIT_USAGE
EXIT_APPROVAL_FAILED = worker_mod.EXIT_APPROVAL_FAILED
EXIT_RUN_FAILED = worker_mod.EXIT_RUN_FAILED
EXIT_DEPENDENCY_MISSING = worker_mod.EXIT_DEPENDENCY_MISSING
EXIT_WALL_TIMEOUT = worker_mod.EXIT_WALL_TIMEOUT
EXIT_MEMORY_EXCEEDED = worker_mod.EXIT_MEMORY_EXCEEDED
EXIT_LIMITS_UNAVAILABLE = worker_mod.EXIT_LIMITS_UNAVAILABLE
DEFAULT_WALL_SECONDS = 300.0
MAX_WALL_SECONDS = 300.0

CliError = worker_mod.CliError


def _sha256_arg(value: str) -> str:
    if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
        raise argparse.ArgumentTypeError("must be 64 lowercase hex characters")
    return value


def _wall_seconds_arg(value: str) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("must be a finite number") from exc
    if not math.isfinite(parsed) or parsed <= 0 or parsed > MAX_WALL_SECONDS:
        raise argparse.ArgumentTypeError(
            f"must be > 0 and <= {MAX_WALL_SECONDS:g} seconds"
        )
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_sf1a_preparation.py",
        description=(
            "Fail-closed SF-1A preparation runner CLI (preparation only; "
            "supervised child execution)."
        ),
    )
    parser.add_argument("--approval", required=True, help="external approval JSON path")
    parser.add_argument(
        "--approval-sha256",
        required=True,
        type=_sha256_arg,
        help="64-hex SHA-256 of the approval file bytes",
    )
    parser.add_argument(
        "--claim-path", required=True, help="approval-bound single-use claim path"
    )
    parser.add_argument("--output-dir", required=True, help="empty output directory")
    parser.add_argument(
        "--candidate-input-dir",
        required=True,
        help="directory containing candidate CASF inputs (Agent A)",
    )
    parser.add_argument(
        "--complex-pdb", required=True, help="frozen 1gpk complex PDB path (Agent A)"
    )
    parser.add_argument(
        "--frame-freeze", required=True, help="frozen frame-freeze path (Agent A)"
    )
    parser.add_argument(
        "--reference-mapping",
        required=True,
        help="frozen reference-mapping path (Agent A)",
    )
    parser.add_argument(
        "--wall-seconds",
        type=_wall_seconds_arg,
        default=DEFAULT_WALL_SECONDS,
        help=(
            "whole-run supervisor wall budget in seconds (default 300.0; must be "
            "> 0 and <= 300; QA/tests may pass a small value)"
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit a machine-readable JSON summary/error on stdout",
    )
    parser.add_argument(
        "--synthetic-qa",
        action="store_true",
        help=(
            "QA-only seam: permit synthetic approval SHA pins for candidate/"
            "complex/freeze/reference files and gate the synthetic delay hook; "
            "all other gates stay enforced"
        ),
    )
    return parser


# ---------------------------------------------------------------------------
# Backward-compatible Wave 8 helper surface (used by existing unit tests and
# external callers).  These wrappers keep monkeypatching ``cli.*`` effective
# while the implementation lives in the worker module.
# ---------------------------------------------------------------------------


def _parse_approval_bytes(raw: bytes) -> Any:
    return worker_mod._parse_approval_bytes(raw)


def _check_dependencies_present() -> None:
    worker_mod._check_dependencies_present()


def approval_gate(args: argparse.Namespace, *, now: Any = None) -> tuple[Any, bytes]:
    """Validate approval bytes SHA, status/nonce/expiry, pins and claim binding."""

    return worker_mod.approval_gate(
        args,
        now=now,
        parse_approval=_parse_approval_bytes,
        check_dependencies=_check_dependencies_present,
    )


def _agent_a_classes() -> tuple[type[Any], type[Any]]:
    return worker_mod._agent_a_classes()


def build_agent_a_seams(
    args: argparse.Namespace,
    approval: Any,
    *,
    loader_factory: Callable[..., Any] | None = None,
    provider_factory: Callable[..., Any] | None = None,
) -> tuple[Any, Any]:
    return worker_mod.build_agent_a_seams(
        args,
        approval,
        loader_factory=loader_factory,
        provider_factory=provider_factory,
    )


def verify_persisted_result(output_dir: str | Path, expected: Any) -> dict[str, Any]:
    """Independently reload result.json and verify its SHA bindings."""

    return worker_mod.verify_persisted_result(output_dir, expected)


def execute_cli(
    args: argparse.Namespace,
    *,
    loader_factory: Callable[..., Any] | None = None,
    provider_factory: Callable[..., Any] | None = None,
    runner_factory: Callable[..., Any] | None = None,
    now: Any = None,
    pre_candidate_hook: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """In-process CLI flow for legacy QA tests (the real CLI is supervised).

    ``RLIMIT_AS`` is deliberately NOT lowered in this helper: pytest/host
    processes have already mapped numpy/OpenMP/RDKit shared libraries whose
    virtual address space exceeds the 4 GiB cap, so applying the cap here
    would break the parent process rather than isolate the run.  The real
    CLI executes the worker in a fresh supervised child, where
    ``run_preparation_worker`` forces ``enforce_address_space_limit=True``.
    """

    return worker_mod.execute_cli(
        args,
        loader_factory=loader_factory,
        provider_factory=provider_factory,
        runner_factory=runner_factory,
        now=now,
        approval_gate_fn=approval_gate,
        build_seams_fn=build_agent_a_seams,
        verify_fn=verify_persisted_result,
        pre_candidate_hook=pre_candidate_hook,
        enforce_address_space_limit=False,
    )


def _worker_payload(args: argparse.Namespace, approval: Any) -> dict[str, Any]:
    return {
        "approval": str(args.approval),
        "approval_sha256": str(args.approval_sha256),
        "claim_path": str(args.claim_path),
        "output_dir": str(args.output_dir),
        "candidate_input_dir": str(args.candidate_input_dir),
        "complex_pdb": str(args.complex_pdb),
        "frame_freeze": str(args.frame_freeze),
        "reference_mapping": str(args.reference_mapping),
        "wall_seconds": float(getattr(args, "wall_seconds", DEFAULT_WALL_SECONDS)),
        "synthetic_qa": bool(args.synthetic_qa),
        "approval_id": approval.approval_id,
        "candidate_ids": list(approval.candidate_ids),
    }


def execute_supervised_cli(
    args: argparse.Namespace,
    *,
    now: Any = None,
    python_executable: str | None = None,
) -> dict[str, Any]:
    """Run the preparation in a supervised child and return its summary.

    The parent validates the approval and claim gates, applies the OS-level
    wall timeout and child RLIMIT_AS through ``run_supervised_call`` and
    preserves partial evidence on timeout/memory/crash.  It refuses BEFORE
    spawning (and therefore before any candidate input is loaded) when the
    platform cannot provide the limits.
    """

    available, reason = supervisor.platform_limits_available()
    if not available:
        raise CliError(
            "ADDRESS_SPACE_LIMIT_UNAVAILABLE",
            f"supervisor resource limits are unavailable: {reason}",
            EXIT_LIMITS_UNAVAILABLE,
        )
    approval, _raw = approval_gate(args, now=now)
    wall_seconds = float(getattr(args, "wall_seconds", DEFAULT_WALL_SECONDS))
    payload = _worker_payload(args, approval)
    supervision_result = supervisor.run_supervised_call(
        "run_sf1a_preparation",
        "run_preparation_worker_entry",
        payload,
        wall_seconds=wall_seconds,
        address_space_limit_bytes=runner_mod.ADDRESS_SPACE_LIMIT_BYTES,
        python_executable=python_executable,
        pythonpath=[str(Path(__file__).resolve().parent)],
    )
    supervision = supervision_result.to_dict()
    status = supervision.get("status")
    if status == "ok":
        response = supervision.get("payload")
        if (
            not isinstance(response, Mapping)
            or response.get("contract") != worker_mod.WORKER_CONTRACT
            or response.get("kind") != "preparation-worker-response"
        ):
            supervision = {
                **supervision,
                "status": "protocol_error",
                "error": "worker response wrapper contract mismatch",
            }
            status = "protocol_error"
        else:
            worker_status = response.get("worker_status")
            summary = response.get("summary")
            if worker_status == "OK" and isinstance(summary, Mapping):
                return dict(summary)
            error_code = str(response.get("error_code") or "WORKER_REFUSED")
            message = str(response.get("message") or "worker refused the request")
            exit_code = response.get("exit_code")
            if not isinstance(exit_code, int) or isinstance(exit_code, bool):
                exit_code = EXIT_RUN_FAILED
            if exit_code not in {2, 3, 4, 5, 6, 7, 8}:
                exit_code = EXIT_RUN_FAILED
            if worker_status not in {"REFUSED", "ERROR"}:
                error_code = "WORKER_PROTOCOL_ERROR"
                exit_code = EXIT_RUN_FAILED
            raise CliError(error_code, message, exit_code)

    # timeout / memory_exceeded / limits_unavailable / crashed / protocol_error
    supervision = {**supervision, "status": status}
    finalization = worker_mod.persist_supervisor_failure(payload, supervision)
    abort_code = worker_mod.SUPERVISOR_STATUS_ABORT_CODES.get(
        str(status), "SUPERVISOR_PROTOCOL_ERROR"
    )
    exit_code = worker_mod.SUPERVISOR_STATUS_EXIT_CODES.get(
        str(status), EXIT_RUN_FAILED
    )
    detail = str(supervision.get("error") or supervision.get("error_type") or status)
    evidence = "; ".join(finalization.get("errors", []))
    message = (
        f"supervised execution ended with status={status}: {detail}; "
        f"partial evidence preserved in {args.output_dir} "
        f"(result_written={finalization.get('result_written')}, "
        f"failure_ledger_written={finalization.get('failure_ledger_written')}"
    )
    if evidence:
        message += f"; finalization errors: {evidence}"
    message += ")"
    raise CliError(abort_code, message, exit_code)


def run_preparation_worker_entry(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Supervisor child entry point (imported as a top-level module)."""

    return worker_mod.run_preparation_worker(payload)


def _emit_error(error: CliError, *, json_mode: bool) -> None:
    payload = {
        "status": "REJECTED",
        "error_code": error.code,
        "message": error.message,
        "exit_code": error.exit_code,
    }
    if json_mode:
        print(json.dumps(payload, sort_keys=True))
    else:
        print(f"ERROR [{error.code}]: {error.message}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_USAGE
        return code
    try:
        summary = execute_supervised_cli(args)
    except CliError as exc:
        _emit_error(exc, json_mode=bool(args.json))
        return exc.exit_code
    except Exception as exc:  # fail closed: never leak a partial success
        error = CliError(
            "CLI_INTERNAL_ERROR",
            f"{type(exc).__name__}: {exc}",
            EXIT_RUN_FAILED,
        )
        _emit_error(error, json_mode=bool(args.json))
        return EXIT_RUN_FAILED
    if args.json:
        print(json.dumps(summary, sort_keys=True))
    else:
        print(
            f"SF-1A preparation {summary['status']}: "
            f"{summary['completed_count']}/{summary['candidate_count']} completed, "
            f"{summary['failed_count']} failed, {summary['not_run_count']} not_run; "
            f"binding={summary['preparation_binding_sha256']}"
        )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
