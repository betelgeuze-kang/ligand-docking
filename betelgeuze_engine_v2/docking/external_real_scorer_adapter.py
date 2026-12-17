"""R7-SF Wave 6: production-compatible ChemistryPoseScorerV1 adapter.

This module is the *only* place that translates the reviewed
``ChemistryPoseScorerV1`` contract into the SF-1 scoring seam.  It never
imports the native extension itself and never executes a scorer at import
time.  A production caller must inject both a resource-supervisor callable
(Agent C's ``run_supervised_call`` contract) and a scorer loader.  The loader
returns a ``RealScorerSession``-shaped object describing the already-loaded
real scorer identity; the adapter hashes the extension, Cargo.lock and scorer
source with :func:`hashlib.sha256` at call time and compares them with the
reviewed pins below.

A clearly named test seam (``build_test_double_scorer_factory``) exists for
unit tests.  It is marked with ``is_test_double_seam = True`` so the entry can
distinguish it from a production loader without ever treating a plain mock
factory as a real scorer.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Mapping

from .external_scorer_connector import (
    RealScorerCallBlockedError as _ConnectorRealScorerCallBlockedError,
)


class RealScorerCallBlockedError(_ConnectorRealScorerCallBlockedError):
    """Adapter-level fail-closed error (subclass of the Wave 5 blocker).

    Kept as a real class in this module so the Wave 6 static readiness audit and
    the public adapter surface both expose one explicit refusal type.  Entry
    code catches this subclass; legacy callers catching the connector base
    class continue to work.
    """

__all__ = [
    "SF1_MAX_CALL_WALL_SECONDS",
    "SF1_MAX_ADDRESS_SPACE_BYTES",
    "SF1_MAX_RSS_BYTES",
    "EXPECTED_NATIVE_EXTENSION_SHA256",
    "EXPECTED_CARGO_LOCK_SHA256",
    "EXPECTED_SCORER_SOURCE_SHA256",
    "APPROVED_WORKER_SEAMS",
    "FORBIDDEN_WORKER_NAME_FRAGMENTS",
    "SUPERVISOR_STATUSES",
    "SCORER_KIND_REAL",
    "SCORER_KIND_TEST_DOUBLE",
    "RealScorerCallBlockedError",
    "RealScorerSupervisorError",
    "RealScorerSession",
    "verify_native_extension_identity",
    "verify_scorer_context_authority",
    "verify_approved_worker_identity",
    "verify_score_terms_binding",
    "build_production_scorer_factory",
    "build_test_double_scorer_factory",
]

SF1_MAX_CALL_WALL_SECONDS = 60.0
#: Per-call RLIMIT_AS virtual address-space cap passed to the supervisor.
#: This is NOT a peak-RSS (resident set) measurement or budget.
SF1_MAX_ADDRESS_SPACE_BYTES = 4 * 1024 ** 3
#: Backward-compatible alias for :data:`SF1_MAX_ADDRESS_SPACE_BYTES`.
#: Despite the historical name it limits address space, not observed RSS.
SF1_MAX_RSS_BYTES = SF1_MAX_ADDRESS_SPACE_BYTES
APPROVED_WORKER_MODULE = "betelgeuze_engine_v2.docking.external_real_scorer_worker"
APPROVED_WORKER_ATTR = "score_pose"
APPROVED_WORKER_SEAMS = frozenset({(APPROVED_WORKER_MODULE, APPROVED_WORKER_ATTR)})
FORBIDDEN_WORKER_NAME_FRAGMENTS = (
    "mock",
    "fake",
    "synthetic",
    "stub",
    "dummy",
)

# Reviewed pins from r7-evidence/r7-sf-wave4 (see docs/r7/R7-SF-1-REAL-SCORER-ADAPTER.md).
EXPECTED_NATIVE_EXTENSION_SHA256 = (
    "c914ca62e3cbf9abc052462a386ad702025b2176c0dd3d726456ba1ca27eff3c"
)
EXPECTED_CARGO_LOCK_SHA256 = (
    "2b8cfac4162a1571c177ece26fe8e2b3ebea25306d87ce31f3243fe4e6e925d5"
)
EXPECTED_SCORER_SOURCE_SHA256 = (
    "2aec60852e4d2ef3f4f0a852181efdec648f8a4abeb8adcdb82d35f61799bd81"
)

SUPERVISOR_STATUSES = frozenset(
    {
        "ok",
        "timeout",
        "memory_exceeded",
        "crashed",
        "protocol_error",
        "limits_unavailable",
    }
)
SCORER_KIND_REAL = "ChemistryPoseScorerV1"
SCORER_KIND_TEST_DOUBLE = "test_double"


class RealScorerSupervisorError(RuntimeError):
    """The isolated supervisor refused, killed or failed one scorer call.

    ``worker_started`` distinguishes a pre-run refusal (``False``: no worker or
    native evaluator was started) from a call that started and then failed
    (``True``/``None`` when the supervisor does not disclose it).
    """

    def __init__(
        self,
        status: str,
        message: str = "",
        *,
        worker_started: bool | None = None,
    ) -> None:
        self.status = status
        self.code = f"SUPERVISOR_{str(status).upper()}"
        self.worker_started = worker_started
        detail = message or f"supervisor returned {status}"
        super().__init__(f"{self.code}: {detail}")


def _canonical_json(payload: object) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def _sha256_json(payload: object) -> str:
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def _sha256_file(path: str | Path) -> str:
    hasher = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _blocked(code: str, message: str) -> RealScorerCallBlockedError:
    error = RealScorerCallBlockedError()
    error.code = code
    error.message = message
    error.args = (f"{code}: {message}",)
    return error


def _get(obj: object, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def verify_native_extension_identity(
    *,
    extension_path: str | Path | None,
    cargo_lock_path: str | Path | None = None,
    scorer_source_path: str | Path | None = None,
    expected_extension_sha256: str = EXPECTED_NATIVE_EXTENSION_SHA256,
    expected_cargo_lock_sha256: str = EXPECTED_CARGO_LOCK_SHA256,
    expected_scorer_source_sha256: str = EXPECTED_SCORER_SOURCE_SHA256,
) -> dict[str, Any]:
    """Hash the loaded native extension and reviewed files at runtime.

    Raises :class:`RealScorerCallBlockedError` unless all three reviewed
    identities are present, readable, and equal to the expected pins.
    """

    paths = {
        "native_extension": extension_path,
        "cargo_lock": cargo_lock_path,
        "scorer_source": scorer_source_path,
    }
    expected = {
        "native_extension": expected_extension_sha256,
        "cargo_lock": expected_cargo_lock_sha256,
        "scorer_source": expected_scorer_source_sha256,
    }
    observed: dict[str, str] = {}
    for label, path in paths.items():
        if path is None or str(path) == "":
            raise _blocked(
                "SCORER_IDENTITY_UNAVAILABLE",
                f"{label} path is required for real scorer identity verification",
            )
        try:
            digest = _sha256_file(path)
        except OSError as exc:
            raise _blocked(
                "SCORER_IDENTITY_UNAVAILABLE",
                f"{label} path is unreadable: {exc}",
            ) from exc
        if digest != expected[label]:
            raise _blocked(
                "SCORER_IDENTITY_MISMATCH",
                f"{label} sha256 {digest} does not match reviewed pin {expected[label]}",
            )
        observed[label] = digest
    return observed


def verify_approved_worker_identity(
    worker_module: object, worker_attr: object
) -> tuple[str, str]:
    """Return the approved production worker seam or fail closed.

    Only the reviewed native worker implementation is accepted.  Any worker
    module/attribute containing a mock/fake/synthetic-style marker is refused
    even if a future allowlist were to be widened by mistake.
    """

    if not isinstance(worker_module, str) or not worker_module:
        raise _blocked("SCORER_LOADER_BLOCKED", "worker_module is required")
    if not isinstance(worker_attr, str) or not worker_attr:
        raise _blocked("SCORER_LOADER_BLOCKED", "worker_attr is required")
    seam_text = f"{worker_module}.{worker_attr}".lower()
    for fragment in FORBIDDEN_WORKER_NAME_FRAGMENTS:
        if fragment in seam_text:
            raise _blocked(
                "SCORER_WORKER_NOT_APPROVED",
                f"worker seam {worker_module!r}.{worker_attr!r} names a "
                f"{fragment!r} worker; the production path refuses it",
            )
    if (worker_module, worker_attr) not in APPROVED_WORKER_SEAMS:
        raise _blocked(
            "SCORER_WORKER_NOT_APPROVED",
            f"worker seam {worker_module!r}.{worker_attr!r} is not on the "
            "approved production worker allowlist",
        )
    return worker_module, worker_attr


def _verify_receipt_projection(receipt: Mapping[str, Any], *, expected_sha256: str) -> None:
    """Verify a full worker backend-receipt projection against its digest."""

    if receipt.get("receipt_sha256") != expected_sha256:
        raise _blocked(
            "SCORER_RETURN_CONTRACT_VIOLATION",
            "worker backend_receipt receipt_sha256 does not match the session",
        )
    projection = {
        key: value for key, value in receipt.items() if key != "receipt_sha256"
    }
    if "schema_id" in projection:
        if _sha256_json(projection) != expected_sha256:
            raise _blocked(
                "SCORER_RETURN_CONTRACT_VIOLATION",
                "worker backend_receipt digest does not bind its projection",
            )


def verify_scorer_context_authority(
    *,
    request: Any,
    authority_input_receipt_sha256: str,
    expected_scorer_context_fingerprint_sha256: str,
    session_context_fingerprint_sha256: str | None = None,
) -> dict[str, str]:
    """Check the common SF-1 context against the scorer's own authority."""

    prepared = getattr(request, "prepared_target", None)
    if prepared is None:
        raise _blocked("SCORER_CONTEXT_AUTHORITY_MISMATCH", "request has no prepared target")
    context = getattr(prepared, "context", None)
    pin = getattr(prepared, "scorer_pin", None)
    if context is None or pin is None:
        raise _blocked(
            "SCORER_CONTEXT_AUTHORITY_MISMATCH",
            "request lacks the shared context or scorer pin",
        )
    pin_authority = getattr(pin, "scorer_context_fingerprint_sha256", None)
    for name, value in {
        "authority_input_receipt_sha256": authority_input_receipt_sha256,
        "expected_scorer_context_fingerprint_sha256": expected_scorer_context_fingerprint_sha256,
    }.items():
        if not _is_sha256(value):
            raise _blocked(
                "SCORER_CONTEXT_AUTHORITY_MISMATCH",
                f"{name} must be a sha256 digest",
            )
    if expected_scorer_context_fingerprint_sha256 != pin_authority:
        raise _blocked(
            "SCORER_CONTEXT_AUTHORITY_MISMATCH",
            "expected scorer context fingerprint does not match the prepared pin",
        )
    if session_context_fingerprint_sha256 is not None and (
        session_context_fingerprint_sha256 != expected_scorer_context_fingerprint_sha256
    ):
        raise _blocked(
            "SCORER_CONTEXT_AUTHORITY_MISMATCH",
            "loaded scorer context authority does not match the common context",
        )
    if getattr(context, "scorer_config_sha256", None) != getattr(
        pin, "scorer_config_sha256", None
    ):
        raise _blocked(
            "SCORER_CONTEXT_AUTHORITY_MISMATCH",
            "shared context scorer config does not match the scorer pin",
        )
    if (
        getattr(pin, "scorer_id", None),
        getattr(pin, "scorer_version", None),
    ) != (
        getattr(context, "scorer_id", None),
        getattr(context, "scorer_version", None),
    ):
        raise _blocked(
            "SCORER_CONTEXT_AUTHORITY_MISMATCH",
            "shared context scorer identity does not match the scorer pin",
        )
    return {
        "authority_input_receipt_sha256": authority_input_receipt_sha256,
        "scorer_context_fingerprint_sha256": expected_scorer_context_fingerprint_sha256,
        "context_fingerprint_sha256": getattr(context, "fingerprint_sha256", ""),
    }


def _terms_mapping(terms: object) -> dict[str, Any]:
    to_dict = getattr(terms, "to_dict", None)
    if callable(to_dict):
        value = to_dict()
        if isinstance(value, Mapping):
            return dict(value)
    if isinstance(terms, Mapping):
        return dict(terms)
    fields = (
        "proposal_fingerprint_sha256",
        "authority_input_receipt_sha256",
        "context_fingerprint_sha256",
        "config_fingerprint_sha256",
        "backend_receipt_sha256",
        "typed_vdw",
        "electrostatics",
        "directional_hbond",
        "hydrophobic_contact",
        "desolvation_proxy",
        "torsion_energy",
        "ligand_strain",
        "weak_pocket_prior",
        "total_score",
    )
    payload = {name: getattr(terms, name) for name in fields if hasattr(terms, name)}
    if not payload:
        raise _blocked(
            "SCORER_RETURN_CONTRACT_VIOLATION",
            "score_terms returned an unsupported value",
        )
    return payload


def verify_score_terms_binding(
    terms: object,
    *,
    proposal_fingerprint_sha256: str,
    context_fingerprint_sha256: str,
    config_fingerprint_sha256: str,
    backend_receipt_sha256: str,
    authority_input_receipt_sha256: str | None = None,
) -> dict[str, Any]:
    """Bind a returned ``ScorerV1Terms`` payload to the exact call context.

    The comparison covers the proposal, shared context, config, backend
    receipt and (when supplied by the scorer) its authority receipt.
    """

    payload = _terms_mapping(terms)
    checks = {
        "proposal_fingerprint_sha256": proposal_fingerprint_sha256,
        "context_fingerprint_sha256": context_fingerprint_sha256,
        "config_fingerprint_sha256": config_fingerprint_sha256,
        "backend_receipt_sha256": backend_receipt_sha256,
    }
    for field, expected in checks.items():
        observed = payload.get(field)
        if observed != expected:
            raise _blocked(
                "SCORER_RETURN_CONTRACT_VIOLATION",
                f"score_terms {field} {observed!r} does not match {expected!r}",
            )
    if authority_input_receipt_sha256 is not None:
        observed = payload.get("authority_input_receipt_sha256")
        if observed is not None and observed != authority_input_receipt_sha256:
            raise _blocked(
                "SCORER_RETURN_CONTRACT_VIOLATION",
                "score_terms authority_input_receipt_sha256 does not match the loaded scorer",
            )
    total = payload.get("total_score")
    if (
        not isinstance(total, (int, float))
        or isinstance(total, bool)
        or not math.isfinite(float(total))
    ):
        raise _blocked(
            "SCORER_RETURN_CONTRACT_VIOLATION",
            "score_terms total_score must be a finite number",
        )
    return payload


@dataclass(frozen=True)
class RealScorerSession:
    """Loader-returned description of one loaded real scorer.

    ``scorer_loader(request)`` may return this object (or anything with the
    same attributes).  ``worker_module``/``worker_attr`` name the importable
    worker callable that the OS supervisor will execute in the isolated child.
    ``payload_for_call(pose, context)`` returns a strict-JSON payload for that
    worker.  When omitted, the adapter sends only the identity facts (the
    worker is then expected to rebuild the proposal from them).
    """

    worker_module: str
    worker_attr: str
    native_extension_path: str
    cargo_lock_path: str
    scorer_source_path: str
    authority_input_receipt_sha256: str
    scorer_context_fingerprint_sha256: str
    config_fingerprint_sha256: str
    backend_receipt: Mapping[str, Any]
    backend_receipt_sha256: str
    scorer_kind: str = SCORER_KIND_REAL
    native_called: bool = True
    payload_for_call: Callable[[Any, Any], Mapping[str, Any]] | None = None


def _get_session_value(session: object, *names: str) -> Any:
    for name in names:
        value = _get(session, name)
        if value is not None:
            return value
    return None


def _validate_session(request: Any, session: object) -> dict[str, Any]:
    if session is None:
        raise _blocked("SCORER_LOADER_BLOCKED", "scorer_loader returned no session")
    worker_module, worker_attr = verify_approved_worker_identity(
        _get(session, "worker_module"), _get(session, "worker_attr")
    )
    if _get(session, "scorer_kind", SCORER_KIND_REAL) != SCORER_KIND_REAL:
        raise _blocked(
            "SCORER_WORKER_NOT_APPROVED",
            "production scorer session must declare chemistry-pose-scorer-v1 real kind",
        )
    if _get(session, "native_called", True) is not True:
        raise _blocked(
            "SCORER_WORKER_NOT_APPROVED",
            "production scorer session must declare native_called=True",
        )
    authority = _get_session_value(
        session, "authority_input_receipt_sha256", "authority_input_receipt"
    )
    scorer_context = _get_session_value(
        session,
        "scorer_context_fingerprint_sha256",
        "expected_scorer_context_fingerprint_sha256",
    )
    config_fingerprint = _get_session_value(
        session, "config_fingerprint_sha256", "scorer_config_fingerprint_sha256"
    )
    backend_receipt = _get(session, "backend_receipt")
    backend_receipt_sha256 = _get(
        session, "backend_receipt_sha256", None
    )
    if isinstance(backend_receipt, Mapping) and backend_receipt_sha256 is None:
        backend_receipt_sha256 = backend_receipt.get("receipt_sha256")
    if backend_receipt_sha256 is None:
        raise _blocked(
            "SCORER_IDENTITY_UNAVAILABLE",
            "backend receipt identity is required",
        )
    identity = verify_scorer_context_authority(
        request=request,
        authority_input_receipt_sha256=authority,
        expected_scorer_context_fingerprint_sha256=scorer_context,
        session_context_fingerprint_sha256=(
            _get(session, "scorer_context_fingerprint_sha256")
            if _get(session, "scorer_context_fingerprint_sha256") is not None
            else None
        ),
    )
    context = request.prepared_target.context
    if config_fingerprint != getattr(context, "scorer_config_sha256", None):
        raise _blocked(
            "SCORER_CONTEXT_AUTHORITY_MISMATCH",
            "session config fingerprint does not match the shared context",
        )
    verified_files = verify_native_extension_identity(
        extension_path=_get_session_value(
            session, "native_extension_path", "extension_path"
        ),
        cargo_lock_path=_get_session_value(session, "cargo_lock_path"),
        scorer_source_path=_get_session_value(
            session, "scorer_source_path", "scorer_source"
        ),
    )
    return {
        "worker_module": worker_module,
        "worker_attr": worker_attr,
        "authority_input_receipt_sha256": identity[
            "authority_input_receipt_sha256"
        ],
        "scorer_context_fingerprint_sha256": identity[
            "scorer_context_fingerprint_sha256"
        ],
        "config_fingerprint_sha256": config_fingerprint,
        "backend_receipt": dict(backend_receipt)
        if isinstance(backend_receipt, Mapping)
        else backend_receipt,
        "backend_receipt_sha256": backend_receipt_sha256,
        "scorer_kind": _get(session, "scorer_kind", SCORER_KIND_REAL),
        "native_called": bool(_get(session, "native_called", True)),
        "payload_for_call": _get(session, "payload_for_call"),
        "verified_files": verified_files,
    }


def _outcome_status(outcome: object) -> tuple[str, object, str | None]:
    status = _get(outcome, "status")
    if not isinstance(status, str):
        status = "protocol_error"
    payload = _get(outcome, "payload")
    error = _get(outcome, "error")
    return status, payload, error if isinstance(error, str) else None


def _remaining_wall_seconds(scorer_callable: object) -> float:
    """Return the remaining total wall budget, clamped to the 60 s call cap.

    The entry installs ``_remaining_wall_seconds`` on the scorer callable it
    receives from a factory.  Standalone adapter users get the full 60 s
    per-call cap.  The supervisor still receives the final bounded value, so
    an obdurate worker cannot exceed either the per-call or total budget.
    """

    provider = getattr(scorer_callable, "_remaining_wall_seconds", None)
    if callable(provider):
        try:
            value = float(provider())
        except Exception as exc:  # noqa: BLE001 - fail closed on budget lookup
            raise _blocked(
                "SCORER_WALL_BUDGET_UNAVAILABLE",
                f"remaining wall budget provider failed: {type(exc).__name__}: {exc}",
            ) from exc
        if not math.isfinite(value) or value < 0:
            raise _blocked(
                "SCORER_WALL_BUDGET_UNAVAILABLE",
                "remaining wall budget must be a finite non-negative number",
            )
        return min(SF1_MAX_CALL_WALL_SECONDS, value)
    return SF1_MAX_CALL_WALL_SECONDS


def _outcome_worker_started(outcome: object, status: str) -> bool | None:
    value = _get(outcome, "started")
    if isinstance(value, bool):
        return value
    if status == "limits_unavailable":
        return False
    if status == "ok":
        return True
    return None


def _call_worker(
    supervisor: Callable[..., Any],
    *,
    worker_module: str,
    worker_attr: str,
    payload: Mapping[str, Any],
    remaining_wall_seconds: float = SF1_MAX_CALL_WALL_SECONDS,
) -> tuple[str, object, str | None]:
    wall_seconds = min(
        SF1_MAX_CALL_WALL_SECONDS, float(remaining_wall_seconds)
    )
    try:
        outcome = supervisor(
            worker_module=worker_module,
            worker_attr=worker_attr,
            payload=dict(payload),
            wall_seconds=wall_seconds,
            # Legacy supervisor keyword; the value is an RLIMIT_AS virtual
            # address-space cap, never an observed RSS measurement.
            memory_bytes=SF1_MAX_ADDRESS_SPACE_BYTES,
        )
    except TypeError as exc:
        raise _blocked(
            "SUPERVISOR_PROTOCOL_ERROR",
            f"supervisor does not implement the required call protocol: {exc}",
        ) from exc
    except RealScorerCallBlockedError:
        raise
    except Exception as exc:  # noqa: BLE001 - supervisor failure is a call failure
        raise RealScorerSupervisorError(
            "crashed", f"{type(exc).__name__}: {exc}", worker_started=None
        ) from exc
    status, result_payload, error = _outcome_status(outcome)
    if status != "ok":
        raise RealScorerSupervisorError(
            status, error or "", worker_started=_outcome_worker_started(outcome, status)
        )
    return status, result_payload, error


def _verify_worker_response(
    worker_payload: Mapping[str, Any],
    *,
    proposal_fingerprint_sha256: str,
    context_fingerprint_sha256: str,
    validated: Mapping[str, Any],
    common_context: Any,
) -> Mapping[str, Any]:
    """Validate optional strict worker response fields; return score terms."""

    from .external_real_scorer_worker import (
        WORKER_RESPONSE_CONTRACT,
        NativeScorerWorkerError,
        _verify_terms_document,
    )

    contract = worker_payload.get("contract")
    strict = contract is not None
    if strict and contract != WORKER_RESPONSE_CONTRACT:
        raise _blocked(
            "SCORER_RETURN_CONTRACT_VIOLATION",
            f"unknown worker response contract {contract!r}",
        )
    if strict:
        for field in ("worker_module", "worker_attr"):
            if worker_payload.get(field) != validated.get(field):
                raise _blocked(
                    "SCORER_RETURN_CONTRACT_VIOLATION",
                    f"worker response {field} does not match the loaded session",
                )
        digest = worker_payload.get("result_digest_sha256")
        if not _is_sha256(digest):
            raise _blocked(
                "SCORER_RETURN_CONTRACT_VIOLATION",
                "worker response has no valid result_digest_sha256",
            )
        digest_payload = {
            key: value
            for key, value in worker_payload.items()
            if key != "result_digest_sha256"
        }
        if _sha256_json(digest_payload) != digest:
            raise _blocked(
                "SCORER_RETURN_CONTRACT_VIOLATION",
                "worker response digest does not bind the returned payload",
            )
        expected_top_level = {
            "scorer_id": getattr(common_context, "scorer_id", None),
            "scorer_version": getattr(common_context, "scorer_version", None),
            "proposal_fingerprint_sha256": proposal_fingerprint_sha256,
            "context_fingerprint_sha256": context_fingerprint_sha256,
            "config_fingerprint_sha256": validated.get("config_fingerprint_sha256"),
            "backend_receipt_sha256": validated.get("backend_receipt_sha256"),
            "authority_input_receipt_sha256": validated.get(
                "authority_input_receipt_sha256"
            ),
            "scorer_context_fingerprint_sha256": validated.get(
                "scorer_context_fingerprint_sha256"
            ),
        }
        for field, expected in expected_top_level.items():
            if worker_payload.get(field) != expected:
                raise _blocked(
                    "SCORER_RETURN_CONTRACT_VIOLATION",
                    f"worker response {field} does not match the loaded call",
                )
    else:
        for field in ("worker_module", "worker_attr"):
            if field in worker_payload and worker_payload.get(field) != validated.get(field):
                raise _blocked(
                    "SCORER_RETURN_CONTRACT_VIOLATION",
                    f"worker response {field} does not match the loaded session",
                )
        for field, expected in (
            ("proposal_fingerprint_sha256", proposal_fingerprint_sha256),
            ("context_fingerprint_sha256", context_fingerprint_sha256),
            ("config_fingerprint_sha256", validated.get("config_fingerprint_sha256")),
            ("backend_receipt_sha256", validated.get("backend_receipt_sha256")),
            (
                "authority_input_receipt_sha256",
                validated.get("authority_input_receipt_sha256"),
            ),
            (
                "scorer_context_fingerprint_sha256",
                validated.get("scorer_context_fingerprint_sha256"),
            ),
        ):
            if field in worker_payload and worker_payload.get(field) != expected:
                raise _blocked(
                    "SCORER_RETURN_CONTRACT_VIOLATION",
                    f"worker response {field} does not match the loaded call",
                )

    response_receipt = worker_payload.get("backend_receipt")
    if response_receipt is None and strict:
        raise _blocked(
            "SCORER_RETURN_CONTRACT_VIOLATION",
            "strict worker response carries no backend_receipt projection",
        )
    if response_receipt is not None:
        if not isinstance(response_receipt, Mapping):
            raise _blocked(
                "SCORER_RETURN_CONTRACT_VIOLATION",
                "worker backend_receipt must be a mapping",
            )
        receipt_sha = validated.get("backend_receipt_sha256")
        if response_receipt.get("receipt_sha256") != receipt_sha:
            raise _blocked(
                "SCORER_RETURN_CONTRACT_VIOLATION",
                "worker backend_receipt does not match the session receipt",
            )
        if strict:
            _verify_receipt_projection(
                response_receipt, expected_sha256=str(receipt_sha)
            )
        session_receipt = validated.get("backend_receipt")
        if isinstance(session_receipt, Mapping):
            for key, value in session_receipt.items():
                if key == "receipt_sha256":
                    continue
                if response_receipt.get(key) != value:
                    raise _blocked(
                        "SCORER_RETURN_CONTRACT_VIOLATION",
                        f"worker backend_receipt {key} does not match the session",
                    )

    terms = worker_payload.get("score_terms", worker_payload.get("terms"))
    if terms is None and "total_score" in worker_payload:
        terms = {k: v for k, v in worker_payload.items() if k != "contract"}
    if terms is None:
        raise _blocked(
            "SCORER_RETURN_CONTRACT_VIOLATION",
            "worker result carries no score_terms",
        )
    terms_payload = verify_score_terms_binding(
        terms,
        proposal_fingerprint_sha256=proposal_fingerprint_sha256,
        context_fingerprint_sha256=context_fingerprint_sha256,
        config_fingerprint_sha256=validated["config_fingerprint_sha256"],
        backend_receipt_sha256=validated["backend_receipt_sha256"],
        authority_input_receipt_sha256=validated["authority_input_receipt_sha256"],
    )
    if strict or "receipt_sha256" in terms_payload:
        try:
            _verify_terms_document(
                terms_payload,
                proposal_fingerprint_sha256=proposal_fingerprint_sha256,
                context_fingerprint_sha256=context_fingerprint_sha256,
                config_fingerprint_sha256=validated["config_fingerprint_sha256"],
                backend_receipt_sha256=validated["backend_receipt_sha256"],
                authority_input_receipt_sha256=validated[
                    "authority_input_receipt_sha256"
                ],
            )
        except NativeScorerWorkerError as exc:
            raise _blocked(
                "SCORER_RETURN_CONTRACT_VIOLATION",
                f"worker score_terms failed independent validation: {exc}",
            ) from exc
    if strict:
        response_total = worker_payload.get("total_score")
        if float(response_total) != float(terms_payload["total_score"]):
            raise _blocked(
                "SCORER_RETURN_CONTRACT_VIOLATION",
                "worker response total_score does not match score_terms",
            )
    return terms_payload


def _result_from_worker_payload(
    request_proposal_fingerprint: str,
    *,
    proposal_fingerprint_sha256: str,
    context_fingerprint_sha256: str,
    validated: Mapping[str, Any],
    worker_payload: object,
    common_context: Any = None,
):
    if not isinstance(worker_payload, Mapping):
        raise _blocked(
            "SCORER_RETURN_CONTRACT_VIOLATION",
            "supervisor returned no mapping result",
        )
    terms_payload = _verify_worker_response(
        worker_payload,
        proposal_fingerprint_sha256=proposal_fingerprint_sha256,
        context_fingerprint_sha256=context_fingerprint_sha256,
        validated=validated,
        common_context=common_context,
    )
    from .external_real_scorer_entry import ScoreResult

    return ScoreResult(
        score=float(terms_payload["total_score"]),
        scoring_terms=terms_payload,
        proposal_fingerprint_sha256=proposal_fingerprint_sha256,
        context_fingerprint_sha256=context_fingerprint_sha256,
        config_fingerprint_sha256=validated["config_fingerprint_sha256"],
        config_fingerprint_source="ScorerV1Terms.config_fingerprint_sha256",
        backend_receipt=validated["backend_receipt"],
        backend_receipt_sha256=validated["backend_receipt_sha256"],
        scorer_kind=validated["scorer_kind"],
        native_called=validated["native_called"],
        return_value_digest=_sha256_json(dict(worker_payload)),
        native_effective_config_status="NOT_VERIFIED",
        scorer_context_fingerprint_sha256=validated[
            "scorer_context_fingerprint_sha256"
        ],
        authority_input_receipt_sha256=validated[
            "authority_input_receipt_sha256"
        ],
        native_effective_config_readback="NOT_VERIFIED",
    )


def build_production_scorer_factory(
    supervisor: Callable[..., Any] | None,
    scorer_loader: Callable[[Any], Any] | None,
) -> Callable[[Any], Callable[[object, object], object]]:
    """Return the production SF-1 factory (fail closed on missing hooks).

    The factory never imports ``betelgeuze_engine_v2_native``.  The injected
    ``scorer_loader`` is responsible for obtaining the real scorer session; the
    adapter only hashes the already-loaded extension identity and binds terms
    returned by the supervisor worker.
    """

    def blocked_factory(request: Any) -> Any:
        del request
        if not callable(supervisor) or not callable(scorer_loader):
            raise _blocked(
                "REAL_SCORER_GATE_MISSING",
                "real scorer path requires supervisor and scorer_loader hooks",
            )
        raise _blocked(
            "REAL_SCORER_GATE_MISSING",
            "real scorer factory is unavailable without a valid session",
        )

    if not callable(supervisor) or not callable(scorer_loader):
        blocked_factory.is_production_seam = True  # type: ignore[attr-defined]
        return blocked_factory

    def factory(request: Any) -> Callable[[object, object], object]:
        if request is None or not hasattr(request, "prepared_target"):
            raise _blocked("SCORER_LOADER_BLOCKED", "request is invalid")
        try:
            session = scorer_loader(request)
        except RealScorerCallBlockedError:
            raise
        except Exception as exc:  # noqa: BLE001 - loader failure is fail-closed
            raise _blocked(
                "SCORER_LOADER_BLOCKED",
                f"scorer_loader failed: {type(exc).__name__}: {exc}",
            ) from exc
        validated = _validate_session(request, session)
        prepared = request.prepared_target
        common_context = prepared.context
        payload_for_call = validated.get("payload_for_call")

        def real_scorer(pose: object, context: object) -> object:
            proposal_fingerprint = getattr(pose, "proposal_fingerprint_sha256", None)
            if proposal_fingerprint is None:
                proposal_fingerprint = getattr(getattr(pose, "proposal", None), "fingerprint_sha256", None)
            if not _is_sha256(proposal_fingerprint):
                raise _blocked(
                    "SCORER_RETURN_CONTRACT_VIOLATION",
                    "proposal has no fingerprint for score_terms binding",
                )
            context_fingerprint = getattr(context, "fingerprint_sha256", None)
            if context_fingerprint != getattr(common_context, "fingerprint_sha256", None):
                raise _blocked(
                    "SCORER_CONTEXT_AUTHORITY_MISMATCH",
                    "call context does not match the prepared common context",
                )
            if callable(payload_for_call):
                payload = payload_for_call(pose, context)
            else:
                payload = {}
            if not isinstance(payload, Mapping):
                raise _blocked(
                    "SCORER_LOADER_BLOCKED",
                    "payload_for_call must return a mapping",
                )
            worker_payload_in = dict(payload)
            worker_payload_in.setdefault("proposal_fingerprint_sha256", proposal_fingerprint)
            worker_payload_in.setdefault("context_fingerprint_sha256", context_fingerprint)
            worker_payload_in.setdefault(
                "authority_input_receipt_sha256",
                validated["authority_input_receipt_sha256"],
            )
            worker_payload_in.setdefault(
                "config_fingerprint_sha256",
                validated["config_fingerprint_sha256"],
            )
            worker_payload_in.setdefault(
                "scorer_context_fingerprint_sha256",
                validated["scorer_context_fingerprint_sha256"],
            )
            _, result_payload, _ = _call_worker(
                supervisor,
                worker_module=validated["worker_module"],
                worker_attr=validated["worker_attr"],
                payload=worker_payload_in,
                remaining_wall_seconds=_remaining_wall_seconds(real_scorer),
            )
            try:
                return _result_from_worker_payload(
                    proposal_fingerprint,
                    proposal_fingerprint_sha256=proposal_fingerprint,
                    context_fingerprint_sha256=context_fingerprint,
                    validated=validated,
                    worker_payload=result_payload,
                    common_context=common_context,
                )
            except RealScorerCallBlockedError as exc:
                # The supervisor already ran the worker.  A bad worker return
                # payload is a started-call failure, not a pre-call refusal.
                exc.worker_started = True
                raise

        real_scorer.supports_remaining_wall_budget = True  # type: ignore[attr-defined]
        return real_scorer

    factory.is_production_seam = True  # type: ignore[attr-defined]
    return factory


def build_test_double_scorer_factory(
    request: Any,
    scorer: Callable[[object, object], object],
    supervisor: Callable[..., Any] | None,
    authority_input_receipt_sha256: str,
    expected_scorer_context_fingerprint_sha256: str,
) -> Callable[[Any], Callable[[object, object], object]]:
    """Explicit unit-test seam: a supervised fake scorer.

    Returned factory carries ``is_test_double_seam = True``.  The entry allows
    this seam to be combined with a supervisor, while a plain ``scorer_factory``
    combined with any real hook is rejected as ``MOCK_REAL_MIXING``.  The seam
    calls the supervisor as a gate and then the injected in-process fake scorer;
    it must never be registered as a production loader.
    """

    if not callable(scorer):
        raise TypeError("scorer must be callable")
    if not _is_sha256(authority_input_receipt_sha256):
        raise _blocked(
            "SCORER_CONTEXT_AUTHORITY_MISMATCH",
            "authority_input_receipt_sha256 must be a sha256 digest",
        )
    if not _is_sha256(expected_scorer_context_fingerprint_sha256):
        raise _blocked(
            "SCORER_CONTEXT_AUTHORITY_MISMATCH",
            "expected_scorer_context_fingerprint_sha256 must be a sha256 digest",
        )
    verify_scorer_context_authority(
        request=request,
        authority_input_receipt_sha256=authority_input_receipt_sha256,
        expected_scorer_context_fingerprint_sha256=(
            expected_scorer_context_fingerprint_sha256
        ),
    )

    def factory(req: Any) -> Callable[[object, object], object]:
        if req is not request:
            raise _blocked(
                "SCORER_LOADER_BLOCKED",
                "test double factory is bound to one request",
            )
        if not callable(supervisor):
            raise _blocked(
                "REAL_SCORER_GATE_MISSING",
                "test double path requires a supervisor hook",
            )

        def test_double(pose: object, context: object) -> object:
            proposal_fingerprint = getattr(pose, "proposal_fingerprint_sha256", None)
            if proposal_fingerprint is None:
                proposal_fingerprint = getattr(
                    getattr(pose, "proposal", None), "fingerprint_sha256", None
                )
            context_fingerprint = getattr(context, "fingerprint_sha256", None)
            wall_seconds = min(
                SF1_MAX_CALL_WALL_SECONDS, _remaining_wall_seconds(test_double)
            )
            try:
                outcome = supervisor(
                    worker_module="betelgeuze_engine_v2.docking.external_real_scorer_adapter",
                    worker_attr="_test_double_worker",
                    payload={
                        "test_double": True,
                        "proposal_fingerprint_sha256": proposal_fingerprint,
                        "context_fingerprint_sha256": context_fingerprint,
                    },
                    wall_seconds=wall_seconds,
                    memory_bytes=SF1_MAX_ADDRESS_SPACE_BYTES,
                )
            except TypeError as exc:
                raise _blocked(
                    "SUPERVISOR_PROTOCOL_ERROR",
                    f"supervisor does not implement the required call protocol: {exc}",
                ) from exc
            status, _, error = _outcome_status(outcome)
            if status != "ok":
                raise RealScorerSupervisorError(status, error or "")
            result = scorer(pose, context)
            if hasattr(result, "scorer_kind"):
                result = replace(
                    result,
                    scorer_kind=SCORER_KIND_TEST_DOUBLE,
                    native_called=False,
                    native_effective_config_status="NOT_VERIFIED",
                )
            return result

        test_double.supports_remaining_wall_budget = True  # type: ignore[attr-defined]
        return test_double

    factory.is_test_double_seam = True  # type: ignore[attr-defined]
    factory.is_test_double_factory = True  # type: ignore[attr-defined]
    factory.request = request  # type: ignore[attr-defined]
    factory.scorer = scorer  # type: ignore[attr-defined]
    factory.supervisor = supervisor  # type: ignore[attr-defined]
    factory.authority_input_receipt_sha256 = authority_input_receipt_sha256  # type: ignore[attr-defined]
    factory.expected_scorer_context_fingerprint_sha256 = (  # type: ignore[attr-defined]
        expected_scorer_context_fingerprint_sha256
    )
    return factory


def _test_double_worker(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Placeholder worker name used only by the explicit test seam.

    Real tests inject an in-process fake supervisor.  Production wiring must
    use a session's ``worker_module``/``worker_attr`` instead.
    """

    return {
        "test_double": True,
        "accepted": True,
        "payload_sha256": _sha256_json(dict(payload)),
    }
