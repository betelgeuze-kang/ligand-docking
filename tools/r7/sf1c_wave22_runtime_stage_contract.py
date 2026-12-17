"""Static stage model verifier for SF-1C Wave 22 runtime readiness evidence.

The Wave 19 readiness report records nine historical open items.  That report
is frozen: this module preserves all nine IDs and does not rewrite the report
or turn historical unresolved items into PASS.  Wave 22 separates the items
into pre-approval-required components and components that can only exist after
request generation, approval, or execution.

This Wave 22 contract is a minimal correction of the Wave 21 stage model:
WORKER_REQUEST_MATERIALIZATION is a REQUEST_GENERATION artifact, not a
pre-approval requirement, so a complete worker request body is no longer
required before request approval.

This module is read-only and side-effect free.  It validates a Wave 22
verification report and pre-approval closure mapping for a caller-supplied
historical Wave 19 report, expected scope, and expected target binding.  It
never imports the application, native extension, scorer, worker, bridge, or
molecular modules and never executes a scorer, worker, native call, or
evaluator.  Hash verification and semantic verification are reported
separately.  Schema checks do not establish issuer authority authenticity.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

HISTORICAL_READINESS_REL = (
    "r7-evidence/r7-wave19-agent-b-runtime-readiness/runtime-readiness.json"
)
DEFAULT_VERIFICATION_REL = (
    "r7-evidence/r7-sf1c-wave22-runtime-stages/runtime-stage-verification.json"
)
DEFAULT_MAPPING_REL = (
    "r7-evidence/r7-sf1c-wave22-runtime-stages/pre-approval-closure-mapping.json"
)

HISTORICAL_READINESS_SCHEMA = "r7-wave19-runtime-identity-readiness/1.0.0"
HISTORICAL_READINESS_SHA256 = (
    "c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4"
)
HISTORICAL_EVALUATOR_CUMULATIVE_CALLS = 104
HISTORICAL_READINESS_ROW_COUNT = 21
HISTORICAL_BASELINE_ENTRIES = 511
HISTORICAL_BASELINE_MANIFEST_SHA256 = (
    "14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd"
)

VERIFICATION_SCHEMA = "r7-sf1c-wave22-runtime-stage-verification/1.0.0"
VERIFICATION_CONTRACT = (
    "r7-sf1c-wave22-runtime-stage-verification-record/1.0.0"
)
MAPPING_SCHEMA = "r7-sf1c-wave22-pre-approval-closure-mapping/1.0.0"
MAPPING_CONTRACT = "r7-sf1c-wave22-pre-approval-closure-mapping-record/1.0.0"
RESULT_SCHEMA = "r7-sf1c-wave22-pre-approval-runtime-verification/1.0.0"
RESULT_CONTRACT = (
    "r7-sf1c-wave22-pre-approval-runtime-verification-record/1.0.0"
)
CONTRACT_VERSION = "1.0.0"

REAL_EVIDENCE_SCOPE = "REAL_EXTERNAL_EVIDENCE_ONLY"
SYNTHETIC_EVIDENCE_SCOPE = "SYNTHETIC_TEST_FIXTURE"
EVIDENCE_SCOPE_VALUES = (REAL_EVIDENCE_SCOPE, SYNTHETIC_EVIDENCE_SCOPE)
EVIDENCE_ORIGIN_BY_SCOPE = {
    REAL_EVIDENCE_SCOPE: "REAL_EXTERNAL",
    SYNTHETIC_EVIDENCE_SCOPE: "SYNTHETIC_TEST_FIXTURE",
}

STAGE_PRE_APPROVAL = "PRE_APPROVAL"
STAGE_REQUEST_GENERATION = "REQUEST_GENERATION"
STAGE_POST_REQUEST_APPROVAL = "POST_REQUEST_APPROVAL"
STAGE_POST_EXECUTION = "POST_EXECUTION"
STAGE_VALUES = (
    STAGE_PRE_APPROVAL,
    STAGE_REQUEST_GENERATION,
    STAGE_POST_REQUEST_APPROVAL,
    STAGE_POST_EXECUTION,
)
EXPECTED_STAGE_DEPENDENCIES = {
    STAGE_PRE_APPROVAL: (),
    STAGE_REQUEST_GENERATION: (STAGE_PRE_APPROVAL,),
    STAGE_POST_REQUEST_APPROVAL: (STAGE_REQUEST_GENERATION,),
    STAGE_POST_EXECUTION: (STAGE_POST_REQUEST_APPROVAL,),
}
DEFERRED_STATUS_BY_STAGE = {
    STAGE_REQUEST_GENERATION: "DEFERRED_TO_REQUEST_GENERATION",
    STAGE_POST_REQUEST_APPROVAL: "DEFERRED_TO_APPROVAL",
    STAGE_POST_EXECUTION: "DEFERRED_TO_POST_EXECUTION",
}
COMPONENT_PASS = "PASS"
COMPONENT_FAIL = "FAIL"
COMPONENT_UNVERIFIED = "UNVERIFIED"
COMPONENT_MISSING = "MISSING"
PRE_APPROVAL_COMPONENT_STATUS_VALUES = (
    COMPONENT_PASS,
    COMPONENT_FAIL,
    COMPONENT_UNVERIFIED,
)
COMPONENT_STATUS_VALUES = PRE_APPROVAL_COMPONENT_STATUS_VALUES + tuple(
    DEFERRED_STATUS_BY_STAGE.values()
)
DEFERRED_COMPONENT_STATUS_VALUES = tuple(DEFERRED_STATUS_BY_STAGE.values())

STATUS_HISTORICAL_INVALID = "HISTORICAL_RUNTIME_READINESS_INVALID"
STATUS_MISSING_EVIDENCE = "MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE"
STATUS_INVALID = "PRE_APPROVAL_RUNTIME_VERIFICATION_INVALID"
STATUS_VERIFIED = "PRE_APPROVAL_RUNTIME_VERIFIED"
HISTORICAL_ITEM_NOT_CLOSED = "NOT_CLOSED_HISTORICAL_ITEM"

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

HISTORICAL_UNCONFIRMED_IDS = (
    "UNCONFIRMED-RUNTIME-IDENTITY",
    "UNCONFIRMED-SCORER-IDENTITY",
    "UNCONFIRMED-WORKER",
    "UNCONFIRMED-PRODUCT-CONTEXT",
)
HISTORICAL_BLOCKER_IDS = (
    "BLOCKER-01",
    "BLOCKER-02",
    "BLOCKER-03",
    "BLOCKER-04",
    "BLOCKER-05",
)
HISTORICAL_ITEM_IDS = HISTORICAL_UNCONFIRMED_IDS + HISTORICAL_BLOCKER_IDS
HISTORICAL_ITEM_KINDS = {
    **{item_id: "UNCONFIRMED_ITEM" for item_id in HISTORICAL_UNCONFIRMED_IDS},
    **{item_id: "BLOCKING_ITEM" for item_id in HISTORICAL_BLOCKER_IDS},
}
HISTORICAL_ITEM_STATUSES = {
    **{item_id: "UNCONFIRMED" for item_id in HISTORICAL_UNCONFIRMED_IDS},
    **{item_id: "OPEN_BLOCKER" for item_id in HISTORICAL_BLOCKER_IDS},
}

# The stage model is deliberately explicit.  Every historical item keeps its
# original unresolved identity and is represented by one or more components.
# PRE_APPROVAL components are the only components required for the Wave 22
# pre-approval evaluation.  Every non-PRE_APPROVAL component carries a
# non-PASS deferred status and remains visible in results and documentation.
STAGE_COMPONENT_SPECS = (
    # UNCONFIRMED-RUNTIME-IDENTITY
    {
        "item_id": "UNCONFIRMED-RUNTIME-IDENTITY",
        "component_id": "RUNTIME_IDENTITY_PIN_REVIEW",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Reviewed real runtime identity pin prepared before request approval.",
        "rationale": "Authority review of the observed runtime identity can be prepared before an SF-1C request or execution approval exists.",
    },
    {
        "item_id": "UNCONFIRMED-RUNTIME-IDENTITY",
        "component_id": "RUNTIME_SESSION_RECEIPT",
        "phase": STAGE_POST_EXECUTION,
        "required_for_pre_approval": False,
        "description": "Real-session receipt from an authorized runtime execution.",
        "rationale": "Pre-approval-impossible: a real-session receipt requires an approved execution, so it is deferred and is never marked PASS as pre-approval evidence.",
    },
    # UNCONFIRMED-SCORER-IDENTITY
    {
        "item_id": "UNCONFIRMED-SCORER-IDENTITY",
        "component_id": "SCORER_IDENTITY_CONFIG_CONTEXT_REVIEW",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Caller-supplied scorer identity pin, config, and context fingerprint review.",
        "rationale": "These authority-supplied identity objects can be reviewed before an SF-1C execution approval exists.",
    },
    {
        "item_id": "UNCONFIRMED-SCORER-IDENTITY",
        "component_id": "SCORER_BACKEND_RECEIPT_REVIEW",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Scorer backend receipt binding review.",
        "rationale": "The backend receipt binding can be reviewed as pre-approval scope evidence without running the scorer.",
    },
    {
        "item_id": "UNCONFIRMED-SCORER-IDENTITY",
        "component_id": "SCORER_EXECUTION_RECEIPT",
        "phase": STAGE_POST_EXECUTION,
        "required_for_pre_approval": False,
        "description": "Scorer execution receipt produced by an authorized real scorer run.",
        "rationale": "Pre-approval-impossible: an actual scorer receipt requires approved execution, so it is deferred and is never marked PASS as pre-approval evidence.",
    },
    # UNCONFIRMED-WORKER
    {
        "item_id": "UNCONFIRMED-WORKER",
        "component_id": "WORKER_REQUEST_MATERIALIZATION",
        "phase": STAGE_REQUEST_GENERATION,
        "required_for_pre_approval": False,
        "description": "Worker request body materialization at request generation; the generated request is a request-generation artifact, not an execution authorization.",
        "rationale": "The worker request body is generated in the request-generation stage after pre-approval; it is not pre-approval evidence and does not authorize worker execution.",
    },
    {
        "item_id": "UNCONFIRMED-WORKER",
        "component_id": "WORKER_RUNTIME_IDENTITY_REVIEW",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Worker runtime identity scope review.",
        "rationale": "Worker runtime identity can be reviewed from authority objects before an execution approval exists.",
    },
    {
        "item_id": "UNCONFIRMED-WORKER",
        "component_id": "WORKER_EXECUTION_RECEIPT",
        "phase": STAGE_POST_EXECUTION,
        "required_for_pre_approval": False,
        "description": "Worker execution receipt from an authorized real worker run.",
        "rationale": "Pre-approval-impossible: a real worker receipt requires approved execution, so it is deferred and is never marked PASS as pre-approval evidence.",
    },
    # UNCONFIRMED-PRODUCT-CONTEXT
    {
        "item_id": "UNCONFIRMED-PRODUCT-CONTEXT",
        "component_id": "POCKET_AUTHORITY_REVIEW",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Caller-approved pocket authority review.",
        "rationale": "A caller-approved pocket authority can be reviewed before request approval without materializing an SF-1C product context.",
    },
    {
        "item_id": "UNCONFIRMED-PRODUCT-CONTEXT",
        "component_id": "PRODUCT_BRIDGE_AUTHORITY_REVIEW",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Product bridge authority review.",
        "rationale": "Product bridge authority is an authority input and can be reviewed pre-approval; the bridge itself is not executed here.",
    },
    {
        "item_id": "UNCONFIRMED-PRODUCT-CONTEXT",
        "component_id": "PRODUCT_CONTEXT_INPUTS_REVIEW",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Product context input authority review.",
        "rationale": "Caller authority inputs can be reviewed before approval; product context outputs are not pre-approval evidence.",
    },
    {
        "item_id": "UNCONFIRMED-PRODUCT-CONTEXT",
        "component_id": "PRODUCT_CONTEXT_OUTPUTS",
        "phase": STAGE_POST_EXECUTION,
        "required_for_pre_approval": False,
        "description": "Stored SF-1C product context outputs from an authorized materialization run.",
        "rationale": "Pre-approval-impossible: product context outputs require an authorized SF-1C product materialization run, so they are deferred and never marked PASS as pre-approval evidence.",
    },
    # BLOCKER-01: split between request generation and post-request approval.
    {
        "item_id": "BLOCKER-01",
        "component_id": "REQUEST_GENERATION",
        "phase": STAGE_REQUEST_GENERATION,
        "required_for_pre_approval": False,
        "description": "SF-1C request generation (absence of the request package).",
        "rationale": "Deferred because a request cannot be generated until the pre-approval G6 evaluation succeeds; it must not be a G6 precondition.",
    },
    {
        "item_id": "BLOCKER-01",
        "component_id": "POST_REQUEST_APPROVAL",
        "phase": STAGE_POST_REQUEST_APPROVAL,
        "required_for_pre_approval": False,
        "description": "SF-1C execution approval (absence of an approval for an existing request).",
        "rationale": "Deferred because an SF-1C execution approval can exist only after request generation; requiring it before approval is circular.",
    },
    # BLOCKER-02: runtime identity pre-approval; real session binding deferred.
    {
        "item_id": "BLOCKER-02",
        "component_id": "RUNTIME_IDENTITY_PRE_APPROVAL",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Approved runtime identity scope review before request approval.",
        "rationale": "Runtime identity and file-binding scope can be reviewed as pre-approval evidence; a real execution session receipt is separately deferred.",
    },
    {
        "item_id": "BLOCKER-02",
        "component_id": "REAL_RUNTIME_SESSION_BINDING",
        "phase": STAGE_POST_EXECUTION,
        "required_for_pre_approval": False,
        "description": "Real runtime file-session binding receipt from an authorized execution.",
        "rationale": "Pre-approval-impossible: the real file-session binding can only be observed in an authorized execution session, so it is deferred and never marked PASS as pre-approval evidence.",
    },
    # BLOCKER-03: scorer/config/backend and worker request schema/input scope are pre-approval reviews; the worker request body materializes during request generation.
    {
        "item_id": "BLOCKER-03",
        "component_id": "SCORER_CONFIG_BACKEND_PRE_APPROVAL",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Scorer/config/backend authority scope review.",
        "rationale": "The scorer/config/backend authority scope can be reviewed before request approval without executing the scorer.",
    },
    {
        "item_id": "BLOCKER-03",
        "component_id": "WORKER_REQUEST_SCOPE_PRE_APPROVAL",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Worker request schema and input-scope review.",
        "rationale": "The worker request schema and input scope can be reviewed before request approval without requiring the request body, which is generated later in the request-generation stage.",
    },
    # BLOCKER-04: product bridge authority review; context materialization deferred.
    {
        "item_id": "BLOCKER-04",
        "component_id": "PRODUCT_BRIDGE_AUTHORITY_PRE_APPROVAL",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Product bridge authority scope review.",
        "rationale": "Product bridge authority can be reviewed as a pre-approval authority scope; product context materialization is a separate deferred result.",
    },
    {
        "item_id": "BLOCKER-04",
        "component_id": "PRODUCT_CONTEXT_MATERIALIZATION_RESULT",
        "phase": STAGE_POST_EXECUTION,
        "required_for_pre_approval": False,
        "description": "Product context materialization result from an authorized execution.",
        "rationale": "Pre-approval-impossible: product context materialization requires an authorized SF-1C run, so it is deferred and never marked PASS as pre-approval evidence.",
    },
    # BLOCKER-05: store identity pre-approval; approval-store binding deferred.
    {
        "item_id": "BLOCKER-05",
        "component_id": "PRODUCTION_BINDING_STORE_IDENTITY",
        "phase": STAGE_PRE_APPROVAL,
        "required_for_pre_approval": True,
        "description": "Production binding-store identity scope review before request approval.",
        "rationale": "The production runtime binding-store identity can be reviewed pre-approval; binding it to an SF-1C approval cannot happen until that approval exists.",
    },
    {
        "item_id": "BLOCKER-05",
        "component_id": "APPROVAL_STORE_BINDING",
        "phase": STAGE_POST_REQUEST_APPROVAL,
        "required_for_pre_approval": False,
        "description": "SF-1C approval-to-binding-store binding recorded against an existing approval.",
        "rationale": "Deferred because approval-store binding requires an SF-1C approval that can exist only after request generation; requiring it pre-approval is circular.",
    },
)

REQUIRED_PRE_APPROVAL_COMPONENT_IDS = tuple(
    spec["component_id"]
    for spec in STAGE_COMPONENT_SPECS
    if spec["required_for_pre_approval"]
)
DEFERRED_COMPONENT_IDS = tuple(
    spec["component_id"]
    for spec in STAGE_COMPONENT_SPECS
    if not spec["required_for_pre_approval"]
)
EXPECTED_COMPONENT_IDS_BY_ITEM: dict[str, tuple[str, ...]] = {
    item_id: tuple(
        spec["component_id"]
        for spec in STAGE_COMPONENT_SPECS
        if spec["item_id"] == item_id
    )
    for item_id in HISTORICAL_ITEM_IDS
}
COMPONENT_SPEC_BY_ID: dict[str, dict[str, Any]] = {
    spec["component_id"]: spec for spec in STAGE_COMPONENT_SPECS
}
COMPONENT_PHASE_BY_ID = {
    spec["component_id"]: spec["phase"] for spec in STAGE_COMPONENT_SPECS
}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.fullmatch(value))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _version_matches(obj: Mapping[str, Any]) -> bool:
    """Accept a documented ``schema_version`` (preferred) or ``version``."""
    if "schema_version" in obj:
        return obj.get("schema_version") == CONTRACT_VERSION
    return obj.get("version") == CONTRACT_VERSION


def _has_version_field(obj: Mapping[str, Any]) -> bool:
    return "schema_version" in obj or "version" in obj


def _canonical_json(value: Any) -> str | None:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError):
        return None


def _json_equal(left: Any, right: Any) -> bool:
    left_json = _canonical_json(left)
    right_json = _canonical_json(right)
    return (
        left_json is not None
        and right_json is not None
        and left_json == right_json
    )


def _safe_relative_file(
    evidence_root: Path, value: Any, label: str
) -> tuple[Path | None, list[str]]:
    errors: list[str] = []
    if not isinstance(value, str) or not value.strip():
        return None, [f"{label}: must be a nonempty string"]
    candidate = Path(value)
    if candidate.is_absolute() or ".." in candidate.parts or "\\" in value:
        return None, [f"{label}: must be a safe relative path"]
    resolved = (evidence_root / candidate).resolve()
    try:
        resolved.relative_to(evidence_root)
    except ValueError:
        return None, [f"{label}: escapes evidence root"]
    return resolved, errors


def _resolve_path(
    evidence_root: Path, explicit: Any, default_rel: str
) -> Path:
    if explicit is None:
        return (evidence_root / default_rel).resolve()
    candidate = Path(explicit)
    if candidate.is_absolute():
        return candidate
    return (evidence_root / candidate).resolve()


def _read_bytes(path: Path) -> tuple[bytes | None, str | None]:
    try:
        return path.read_bytes(), None
    except (OSError, ValueError) as exc:
        return None, f"{path}: {exc}"


def _parse_json_object(
    data: bytes | None, label: str
) -> tuple[dict[str, Any] | None, str | None]:
    if data is None:
        return None, f"{label}: bytes unavailable"
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{label}: invalid JSON: {exc}"
    if not isinstance(parsed, dict):
        return None, f"{label}: JSON root must be an object"
    return parsed, None


def _normalize_now_utc(now_utc: Any) -> tuple[str | None, str | None]:
    if now_utc is None:
        return (
            datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
                "+00:00", "Z"
            ),
            None,
        )
    if isinstance(now_utc, datetime):
        value = now_utc
        if value.tzinfo is None:
            return None, "now_utc: datetime must be timezone-aware"
        return (
            value.astimezone(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
            None,
        )
    if isinstance(now_utc, str) and now_utc.strip():
        text = now_utc.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None, "now_utc: must be an ISO-8601 timestamp"
        if parsed.tzinfo is None:
            return None, "now_utc: must include a timezone"
        return (
            parsed.astimezone(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
            None,
        )
    return None, "now_utc: must be a timestamp string or datetime"


def _expected_stage_dependencies_json() -> dict[str, list[str]]:
    return {
        stage: list(deps) for stage, deps in EXPECTED_STAGE_DEPENDENCIES.items()
    }


def _stage_dependency_errors(value: Any) -> list[str]:
    if not isinstance(value, Mapping):
        return ["stage_dependencies: must be an object"]
    errors: list[str] = []
    actual_keys = set(value.keys())
    expected_keys = set(EXPECTED_STAGE_DEPENDENCIES.keys())
    if actual_keys != expected_keys:
        errors.append(
            "stage_dependencies: must contain exactly the four documented stages"
        )
    graph: dict[str, list[str]] = {}
    for stage, expected_deps in EXPECTED_STAGE_DEPENDENCIES.items():
        deps = value.get(stage)
        if not isinstance(deps, list) or not all(
            isinstance(dep, str) for dep in deps
        ):
            errors.append(f"stage_dependencies.{stage}: must be a list of strings")
            graph[stage] = []
            continue
        if len(set(deps)) != len(deps):
            errors.append(f"stage_dependencies.{stage}: duplicate dependency")
        unknown = [dep for dep in deps if dep not in STAGE_VALUES]
        if unknown:
            errors.append(
                f"stage_dependencies.{stage}: unknown dependency {sorted(unknown)}"
            )
        if set(deps) != set(expected_deps):
            errors.append(
                f"stage_dependencies.{stage}: expected {list(expected_deps)}"
            )
        if stage == STAGE_PRE_APPROVAL and deps:
            errors.append(
                "stage_dependencies.PRE_APPROVAL: must not depend on later stages"
            )
        graph[stage] = [dep for dep in deps if dep in STAGE_VALUES]
    # Explicit cycle detection in addition to exact graph equality, so a
    # circular precondition is reported as such and can never look benign.
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for dep in graph.get(node, []):
            if visit(dep):
                return True
        visiting.remove(node)
        visited.add(node)
        return False

    if any(visit(stage) for stage in STAGE_VALUES):
        errors.append("stage_dependencies: circular precondition detected")
    return errors


def _validate_expected_binding(
    expected_binding: Any,
) -> tuple[dict[str, Any] | None, str | None, list[str]]:
    if not isinstance(expected_binding, Mapping):
        return None, None, ["expected_binding: must be a mapping"]
    try:
        binding = dict(expected_binding)
    except (TypeError, ValueError):
        return None, None, ["expected_binding: cannot be converted to a dict"]
    errors: list[str] = []
    for key in ("target_id", "candidate_ids", "input_identity"):
        if key not in binding:
            errors.append(f"expected_binding: missing {key}")
    if not _is_nonempty_str(binding.get("target_id")):
        errors.append("expected_binding.target_id: must be a nonempty string")
    candidate_ids = binding.get("candidate_ids")
    if not isinstance(candidate_ids, list) or not all(
        isinstance(value, str) and value for value in candidate_ids
    ):
        errors.append("expected_binding.candidate_ids: must be a list of strings")
    if not isinstance(binding.get("input_identity"), Mapping):
        errors.append("expected_binding.input_identity: must be an object")
    canonical = _canonical_json(binding)
    if canonical is None:
        errors.append("expected_binding: not JSON-serializable")
    return binding, canonical, errors


def _validate_historical_reported_items(
    obj: Mapping[str, Any],
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    errors: list[str] = []
    metadata: dict[str, dict[str, Any]] = {}
    for key, expected_ids, kind in (
        ("unconfirmed_items", HISTORICAL_UNCONFIRMED_IDS, "UNCONFIRMED_ITEM"),
        ("blocking_items", HISTORICAL_BLOCKER_IDS, "BLOCKING_ITEM"),
    ):
        entries = obj.get(key)
        if not isinstance(entries, list):
            errors.append(f"historical_readiness.{key}: must be a list")
            continue
        seen: list[str] = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                errors.append(f"historical_readiness.{key}: entry must be an object")
                continue
            item_id = entry.get("id")
            if not _is_nonempty_str(item_id):
                errors.append(f"historical_readiness.{key}: id must be nonempty")
                continue
            if item_id in seen:
                errors.append(
                    f"historical_readiness.{key}: duplicate id {item_id}"
                )
                continue
            if item_id in metadata:
                errors.append(
                    f"historical_readiness: item {item_id} appears in both lists"
                )
                continue
            seen.append(item_id)
            if item_id not in expected_ids:
                errors.append(
                    f"historical_readiness.{key}: unknown id {item_id}"
                )
                continue
            if kind == "UNCONFIRMED_ITEM" and entry.get("status") != "UNCONFIRMED":
                errors.append(
                    f"historical_readiness: {item_id} must remain UNCONFIRMED"
                )
            metadata[item_id] = dict(entry)
        for item_id in expected_ids:
            if item_id not in seen:
                errors.append(
                    f"historical_readiness.{key}: missing id {item_id}"
                )
    return errors, metadata


def verify_historical_runtime_readiness(readiness_path: Path) -> dict[str, Any]:
    """Verify the frozen Wave 19 report without modifying it."""
    errors: list[str] = []
    data, read_error = _read_bytes(readiness_path)
    actual_sha: str | None = None
    obj: dict[str, Any] | None = None
    if read_error is not None:
        errors.append(f"historical_readiness: unreadable: {read_error}")
    elif data is not None:
        actual_sha = _sha256_bytes(data)
        if actual_sha != HISTORICAL_READINESS_SHA256:
            errors.append(
                "historical_readiness: sha256 mismatch with frozen Wave 19 pin"
            )
        obj, parse_error = _parse_json_object(data, "historical_readiness")
        if parse_error is not None:
            errors.append(parse_error)
        elif obj is not None:
            if obj.get("schema") != HISTORICAL_READINESS_SCHEMA:
                errors.append("historical_readiness.schema mismatch")
            if obj.get("wave") not in (19, "19"):
                errors.append("historical_readiness.wave must be 19")
            if obj.get("evaluator_cumulative_calls") != (
                HISTORICAL_EVALUATOR_CUMULATIVE_CALLS
            ):
                errors.append(
                    "historical_readiness.evaluator_cumulative_calls must be 104"
                )
            item_errors, _ = _validate_historical_reported_items(obj)
            errors.extend(item_errors)
    item_errors: list[str] = []
    metadata: dict[str, dict[str, Any]] = {}
    if obj is not None:
        item_errors, metadata = _validate_historical_reported_items(obj)
    return {
        "path": str(readiness_path),
        "sha256": actual_sha,
        "pinned_sha256": HISTORICAL_READINESS_SHA256,
        "schema_expected": HISTORICAL_READINESS_SCHEMA,
        "schema_observed": obj.get("schema") if obj is not None else None,
        "wave": obj.get("wave") if obj is not None else None,
        "evaluator_cumulative_calls": (
            obj.get("evaluator_cumulative_calls") if obj is not None else None
        ),
        "valid": not errors,
        "hash_matches_pinned": (
            actual_sha == HISTORICAL_READINESS_SHA256
        ),
        "errors": errors,
        "unconfirmed_item_ids": list(HISTORICAL_UNCONFIRMED_IDS),
        "blocking_item_ids": list(HISTORICAL_BLOCKER_IDS),
        "historical_item_ids": list(HISTORICAL_ITEM_IDS),
        "items": metadata,
    }


def _expected_component_spec(item_id: str, component_id: str) -> dict[str, Any] | None:
    spec = COMPONENT_SPEC_BY_ID.get(component_id)
    if spec is None or spec["item_id"] != item_id:
        return None
    return spec


def _header_errors(
    obj: Mapping[str, Any],
    kind: str,
    expected_scope: str,
    expected_binding_canonical: str | None,
) -> list[str]:
    errors: list[str] = []
    if kind == "verification":
        expected_schema = VERIFICATION_SCHEMA
        expected_contract = VERIFICATION_CONTRACT
    else:
        expected_schema = MAPPING_SCHEMA
        expected_contract = MAPPING_CONTRACT
    if obj.get("schema") != expected_schema:
        errors.append(f"{kind}.schema mismatch")
    if obj.get("contract") != expected_contract:
        errors.append(f"{kind}.contract mismatch")
    if not _has_version_field(obj) or not _version_matches(obj):
        errors.append(f"{kind}.schema_version must be {CONTRACT_VERSION}")
    wave = obj.get("wave")
    if type(wave) is not int or wave != 22:
        errors.append(f"{kind}.wave must be 22")
    if not _is_nonempty_str(obj.get("generated_by")):
        errors.append(f"{kind}.generated_by must be a nonempty string")
    if not _is_nonempty_str(obj.get("no_execution_statement")):
        errors.append(f"{kind}.no_execution_statement must be a nonempty string")
    if obj.get("evaluator_cumulative_calls") != (
        HISTORICAL_EVALUATOR_CUMULATIVE_CALLS
    ):
        errors.append(f"{kind}.evaluator_cumulative_calls must be 104")
    if obj.get("evaluator_cumulative_calls") is True:
        errors.append(f"{kind}.evaluator_cumulative_calls must not be boolean")
    if obj.get("historical_readiness_sha256") != HISTORICAL_READINESS_SHA256:
        errors.append(f"{kind}.historical_readiness_sha256 mismatch")
    if not _is_hex64(obj.get("historical_readiness_sha256")):
        errors.append(f"{kind}.historical_readiness_sha256 must be 64-hex")

    scope = obj.get("evidence_scope")
    if scope not in EVIDENCE_SCOPE_VALUES:
        errors.append(f"{kind}.evidence_scope is not a documented scope")
    elif scope != expected_scope:
        errors.append(f"{kind}.evidence_scope does not match expected_scope")
    expected_origin = EVIDENCE_ORIGIN_BY_SCOPE.get(expected_scope)
    if scope in EVIDENCE_ORIGIN_BY_SCOPE:
        expected_origin_for_scope = EVIDENCE_ORIGIN_BY_SCOPE[scope]
        if obj.get("verification_origin") != expected_origin_for_scope:
            errors.append(f"{kind}.verification_origin does not match scope")
    else:
        expected_origin_for_scope = None
    if expected_origin is None and expected_scope not in EVIDENCE_SCOPE_VALUES:
        errors.append("expected_scope: not a documented scope")
    elif (
        expected_origin is not None
        and obj.get("verification_origin") != expected_origin
    ):
        errors.append(f"{kind}.verification_origin does not match expected_scope")

    errors.extend(
        f"{kind}.{message}"
        for message in _stage_dependency_errors(obj.get("stage_dependencies"))
    )
    if kind == "mapping":
        verification_sha = obj.get("verification_sha256")
        if not _is_hex64(verification_sha):
            errors.append("mapping.verification_sha256 must be 64-hex")
    target_binding = obj.get("target_binding")
    if not isinstance(target_binding, Mapping):
        errors.append(f"{kind}.target_binding must be an object")
    elif expected_binding_canonical is None:
        errors.append(f"{kind}.target_binding cannot be compared")
    elif _canonical_json(target_binding) != expected_binding_canonical:
        errors.append(f"{kind}.target_binding does not equal expected_binding")
    return errors


def _validate_document_items(
    obj: Mapping[str, Any],
    kind: str,
) -> tuple[
    list[str],
    dict[str, dict[str, dict[str, Any]]],
    list[str],
    list[str],
    list[str],
    list[str],
]:
    errors: list[str] = []
    observed: dict[str, dict[str, dict[str, Any]]] = {}
    seen_items: list[str] = []
    seen_components: set[str] = set()
    items = obj.get("items")
    if not isinstance(items, list):
        return (
            [f"{kind}.items must be a list"],
            observed,
            list(HISTORICAL_ITEM_IDS),
            list(COMPONENT_SPEC_BY_ID.keys()),
            [],
            list(HISTORICAL_ITEM_IDS),
        )
    for entry in items:
        if not isinstance(entry, Mapping):
            errors.append(f"{kind}.items: entry must be an object")
            continue
        item_id = entry.get("item_id")
        if not _is_nonempty_str(item_id):
            errors.append(f"{kind}.items: item_id must be a nonempty string")
            continue
        if item_id in seen_items:
            errors.append(f"{kind}.items: duplicate item {item_id}")
            continue
        if item_id not in HISTORICAL_ITEM_IDS:
            errors.append(f"{kind}.items: unknown item {item_id}")
            continue
        seen_items.append(item_id)
        expected_kind = HISTORICAL_ITEM_KINDS[item_id]
        if entry.get("item_kind") != expected_kind:
            errors.append(f"{kind}.items.{item_id}: item_kind mismatch")
        if entry.get("historical_status") != HISTORICAL_ITEM_STATUSES[item_id]:
            errors.append(
                f"{kind}.items.{item_id}: historical_status must remain "
                f"{HISTORICAL_ITEM_STATUSES[item_id]}"
            )
        components = entry.get("components")
        if not isinstance(components, list):
            errors.append(f"{kind}.items.{item_id}.components must be a list")
            continue
        observed_components: dict[str, dict[str, Any]] = {}
        for component in components:
            if not isinstance(component, Mapping):
                errors.append(
                    f"{kind}.items.{item_id}.components: entry must be an object"
                )
                continue
            component_id = component.get("component_id")
            if not _is_nonempty_str(component_id):
                errors.append(
                    f"{kind}.items.{item_id}: component_id must be nonempty"
                )
                continue
            if component_id in seen_components:
                errors.append(
                    f"{kind}.components: duplicate component {component_id}"
                )
                continue
            seen_components.add(component_id)
            spec = _expected_component_spec(item_id, component_id)
            if spec is None:
                errors.append(
                    f"{kind}.items.{item_id}: unknown component {component_id}"
                )
                continue
            observed_components[component_id] = dict(component)
            phase = component.get("phase")
            if phase != spec["phase"]:
                errors.append(
                    f"{kind}.{item_id}.{component_id}: phase must be {spec['phase']}"
                )
            required = component.get("required_for_pre_approval")
            if not isinstance(required, bool) or required != spec[
                "required_for_pre_approval"
            ]:
                errors.append(
                    f"{kind}.{item_id}.{component_id}: "
                    "required_for_pre_approval must match the stage specification"
                )
            status = component.get("status")
            expected_phase = spec["phase"]
            if expected_phase == STAGE_PRE_APPROVAL:
                if status in DEFERRED_COMPONENT_STATUS_VALUES:
                    errors.append(
                        f"{kind}.{item_id}.{component_id}: pre-approval component "
                        "must not be deferred"
                    )
                elif status not in PRE_APPROVAL_COMPONENT_STATUS_VALUES:
                    errors.append(
                        f"{kind}.{item_id}.{component_id}: status is not documented"
                    )
                elif status != COMPONENT_PASS:
                    errors.append(
                        f"{kind}.{item_id}.{component_id}: required pre-approval "
                        f"component is not PASS ({status})"
                    )
                if status == COMPONENT_PASS:
                    evidence_ref = component.get("evidence_ref")
                    if kind == "verification" and not _is_nonempty_str(evidence_ref):
                        errors.append(
                            f"{kind}.{item_id}.{component_id}: PASS requires "
                            "nonempty evidence_ref"
                        )
            else:
                expected_deferred_status = DEFERRED_STATUS_BY_STAGE[
                    expected_phase
                ]
                if status in (
                    COMPONENT_PASS,
                    "CLOSED",
                    "CLOSED_PASS",
                    "VERIFIED",
                ):
                    errors.append(
                        f"{kind}.{item_id}.{component_id}: deferred component "
                        f"must not claim {status} as pre-approval evidence; "
                        f"expected {expected_deferred_status}"
                    )
                elif status != expected_deferred_status:
                    errors.append(
                        f"{kind}.{item_id}.{component_id}: deferred status must "
                        f"be {expected_deferred_status}"
                    )
        observed[item_id] = observed_components
    missing_items = [
        item_id for item_id in HISTORICAL_ITEM_IDS if item_id not in seen_items
    ]
    for item_id in missing_items:
        errors.append(f"{kind}.items: missing item {item_id}")
    missing_components: list[str] = []
    for item_id in HISTORICAL_ITEM_IDS:
        for component_id in EXPECTED_COMPONENT_IDS_BY_ITEM[item_id]:
            if component_id not in observed.get(item_id, {}):
                missing_components.append(component_id)
                errors.append(
                    f"{kind}.items.{item_id}: missing component {component_id}"
                )
    extra_item_ids = [
        item_id for item_id in seen_items if item_id not in HISTORICAL_ITEM_IDS
    ]
    return (
        errors,
        observed,
        missing_items,
        missing_components,
        extra_item_ids,
        seen_items,
    )


def _mapping_component_errors(
    verification: dict[str, dict[str, dict[str, Any]]],
    mapping: dict[str, dict[str, dict[str, Any]]],
) -> list[str]:
    errors: list[str] = []
    for item_id in HISTORICAL_ITEM_IDS:
        for component_id in EXPECTED_COMPONENT_IDS_BY_ITEM[item_id]:
            ver_component = verification.get(item_id, {}).get(component_id)
            map_component = mapping.get(item_id, {}).get(component_id)
            if ver_component is None or map_component is None:
                continue
            for field in ("phase", "required_for_pre_approval", "status"):
                if ver_component.get(field) != map_component.get(field):
                    errors.append(
                        f"mapping.{item_id}.{component_id}.{field} does not "
                        "match verification"
                    )
    return errors


def _build_historical_items(
    historical_metadata: Mapping[str, dict[str, Any]],
    observed_components: Mapping[str, Mapping[str, Mapping[str, Any]]],
    include_observed: bool,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item_id in HISTORICAL_ITEM_IDS:
        metadata = historical_metadata.get(item_id, {})
        components: list[dict[str, Any]] = []
        for spec in STAGE_COMPONENT_SPECS:
            if spec["item_id"] != item_id:
                continue
            observed = observed_components.get(item_id, {}).get(
                spec["component_id"]
            )
            if include_observed and observed is not None:
                status = observed.get("status")
                evidence_ref = observed.get("evidence_ref")
                status_source = "verification"
            else:
                if spec["required_for_pre_approval"]:
                    status = COMPONENT_MISSING
                else:
                    status = DEFERRED_STATUS_BY_STAGE[spec["phase"]]
                evidence_ref = None
                status_source = "contract_default"
            component = {
                "item_id": item_id,
                "component_id": spec["component_id"],
                "phase": spec["phase"],
                "required_for_pre_approval": spec["required_for_pre_approval"],
                "deferred": not spec["required_for_pre_approval"],
                "description": spec["description"],
                "rationale": spec["rationale"],
                "status": status,
                "evidence_ref": evidence_ref,
                "status_source": status_source,
            }
            components.append(component)
        items.append(
            {
                "item_id": item_id,
                "item_kind": HISTORICAL_ITEM_KINDS[item_id],
                "historical_status": HISTORICAL_ITEM_STATUSES[item_id],
                "historical_open": True,
                "historical_item_closure_status": HISTORICAL_ITEM_NOT_CLOSED,
                "historical_item": metadata,
                "components": components,
            }
        )
    return items


def _component_views(
    historical_items: list[dict[str, Any]],
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, str],
]:
    required: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    deferred_statuses: dict[str, str] = {}
    for item in historical_items:
        for component in item["components"]:
            view = {
                "item_id": component["item_id"],
                "component_id": component["component_id"],
                "phase": component["phase"],
                "required_for_pre_approval": component[
                    "required_for_pre_approval"
                ],
                "status": component["status"],
                "evidence_ref": component["evidence_ref"],
                "description": component["description"],
            }
            if component["required_for_pre_approval"]:
                view["passed"] = component["status"] == COMPONENT_PASS
                required.append(view)
            else:
                spec = COMPONENT_SPEC_BY_ID[component["component_id"]]
                view["expected_status"] = DEFERRED_STATUS_BY_STAGE[spec["phase"]]
                deferred.append(view)
                deferred_statuses[component["component_id"]] = component[
                    "status"
                ]
    return required, deferred, deferred_statuses


def verify_pre_approval_runtime_closure(
    evidence_root: str | Path,
    *,
    readiness_path: str | Path | None = None,
    verification_path: str | Path | None = None,
    mapping_path: str | Path | None = None,
    expected_scope: str = REAL_EVIDENCE_SCOPE,
    expected_binding: Mapping[str, Any] | None = None,
    now_utc: str | datetime | None = None,
) -> dict[str, Any]:
    """Verify a Wave 22 pre-approval runtime-stage closure package.

    The function is fail-closed and never raises for missing, malformed, or
    tampered evidence.  It returns a structured result containing all nine
    preserved historical item IDs, required pre-approval component results,
    deferred components and their statuses, hash/semantic verification flags,
    and errors.

    The pre-approval evaluation never requires an SF-1C request or execution
    approval to exist.  Request-generation and post-request-approval
    components are deferred and reported separately.
    """
    root = Path(evidence_root).resolve()
    readiness = _resolve_path(root, readiness_path, HISTORICAL_READINESS_REL)
    verification = _resolve_path(
        root, verification_path, DEFAULT_VERIFICATION_REL
    )
    mapping = _resolve_path(root, mapping_path, DEFAULT_MAPPING_REL)
    now_value, now_error = _normalize_now_utc(now_utc)
    expected_obj, expected_binding_canonical, expected_binding_errors = (
        _validate_expected_binding(expected_binding)
    )
    expected_binding_sha = (
        _sha256_bytes(expected_binding_canonical.encode("utf-8"))
        if expected_binding_canonical is not None
        else None
    )

    historical = verify_historical_runtime_readiness(readiness)
    verification_exists = verification.is_file()
    mapping_exists = mapping.is_file()
    missing_files: list[str] = []
    if not verification_exists:
        missing_files.append("verification")
    if not mapping_exists:
        missing_files.append("mapping")

    # Build the preserved item view lazily.  Missing follow-up evidence never
    # erases the nine historical IDs or their stage classification.
    historical_metadata = historical["items"]
    observed_components: dict[str, dict[str, dict[str, Any]]] = {}
    all_items_default = _build_historical_items(
        historical_metadata, observed_components, include_observed=False
    )
    required_components, deferred_components, deferred_statuses = (
        _component_views(all_items_default)
    )
    missing_item_ids = list(HISTORICAL_ITEM_IDS)
    missing_component_ids = list(COMPONENT_SPEC_BY_ID.keys())

    base: dict[str, Any] = {
        "schema": RESULT_SCHEMA,
        "schema_version": CONTRACT_VERSION,
        "contract": RESULT_CONTRACT,
        "wave": 22,
        "evidence_root": str(root),
        "readiness": historical,
        "historical_readiness": historical,
        "historical_readiness_sha256": historical["sha256"],
        "historical_readiness_pinned_sha256": HISTORICAL_READINESS_SHA256,
        "historical_item_ids": list(HISTORICAL_ITEM_IDS),
        "historical_items": all_items_default,
        "historical_items_preserved_once": True,
        "historical_closure_status": "INCOMPLETE_HISTORICAL_ITEMS_PRESERVED",
        "required_pre_approval_component_ids": list(
            REQUIRED_PRE_APPROVAL_COMPONENT_IDS
        ),
        "required_pre_approval_components": required_components,
        "deferred_component_ids": list(DEFERRED_COMPONENT_IDS),
        "deferred_components": deferred_components,
        "deferred_component_statuses": deferred_statuses,
        "missing_item_ids": missing_item_ids,
        "missing_component_ids": missing_component_ids,
        "missing_followup_files": missing_files,
        "mapping_missing_item_ids": list(HISTORICAL_ITEM_IDS),
        "mapping_missing_component_ids": list(COMPONENT_SPEC_BY_ID.keys()),
        "expected_scope": expected_scope,
        "expected_binding_sha256": expected_binding_sha,
        "actual_binding_sha256": None,
        "expected_binding_valid": not expected_binding_errors,
        "verification_origin": None,
        "expected_verification_origin": EVIDENCE_ORIGIN_BY_SCOPE.get(
            expected_scope
        ),
        "evidence_scope": None,
        "hash_verified": False,
        "semantic_verified": False,
        "binding_verified": False,
        "pre_approval_components_met": False,
        "required_pre_approval_components_met": False,
        "failed_required_pre_approval_component_ids": list(
            REQUIRED_PRE_APPROVAL_COMPONENT_IDS
        ),
        "met": False,
        "status": STATUS_MISSING_EVIDENCE,
        "hash_errors": [],
        "semantic_errors": [],
        "errors": [],
        "required_for_pre_approval": list(REQUIRED_PRE_APPROVAL_COMPONENT_IDS),
        "deferred_ids": list(DEFERRED_COMPONENT_IDS),
        "execution_approval_required_for_pre_approval": False,
        "request_generation_required_for_pre_approval": False,
        "stage_dependencies": _expected_stage_dependencies_json(),
        "stage_dependencies_valid": False,
        "issuer_authority_verified": False,
        "authority_authenticity_note": (
            "schema and hash checks do not establish issuer authority "
            "authenticity; no approval or execution authority is granted"
        ),
        "evaluator_cumulative_calls": (
            historical["evaluator_cumulative_calls"]
            if historical["valid"]
            else None
        ),
        "now_utc": now_value,
    }

    # Historical report is a required precondition.  Its hash is pinned, so a
    # changed/missing historical report fails closed before follow-up evidence.
    if not historical["valid"]:
        base["status"] = STATUS_HISTORICAL_INVALID
        base["errors"] = list(historical["errors"])
        if now_error is not None:
            base["semantic_errors"] = [now_error]
            base["errors"].extend([now_error])
        return base

    # Missing Wave 22 evidence is a clean structured missing result, not an
    # exception.  No expected-binding/scope validation error is fabricated for
    # an absent package.
    if missing_files:
        base["status"] = STATUS_MISSING_EVIDENCE
        base["errors"] = []
        if now_error is not None:
            base["semantic_errors"] = [now_error]
            base["errors"].append(now_error)
        return base

    verification_bytes, verification_read_error = _read_bytes(verification)
    mapping_bytes, mapping_read_error = _read_bytes(mapping)
    verification_obj: dict[str, Any] | None = None
    mapping_obj: dict[str, Any] | None = None
    semantic_errors: list[str] = []
    hash_errors: list[str] = []
    if now_error is not None:
        semantic_errors.append(now_error)
    if verification_read_error is not None:
        semantic_errors.append(f"verification: unreadable: {verification_read_error}")
    if mapping_read_error is not None:
        semantic_errors.append(f"mapping: unreadable: {mapping_read_error}")
    if verification_bytes is not None:
        verification_obj, error = _parse_json_object(
            verification_bytes, "verification"
        )
        if error is not None:
            semantic_errors.append(error)
    if mapping_bytes is not None:
        mapping_obj, error = _parse_json_object(mapping_bytes, "mapping")
        if error is not None:
            semantic_errors.append(error)
    actual_verification_sha = (
        _sha256_bytes(verification_bytes)
        if verification_bytes is not None
        else None
    )
    actual_mapping_sha = (
        _sha256_bytes(mapping_bytes) if mapping_bytes is not None else None
    )
    base["verification_sha256"] = actual_verification_sha
    base["mapping_sha256"] = actual_mapping_sha

    # Separate hash-link verification from semantic validation.  A caller can
    # see hash_verified=True and semantic_verified=False (or vice versa).
    if verification_obj is None or mapping_obj is None:
        if verification_obj is None:
            hash_errors.append("verification: hash links cannot be verified")
        if mapping_obj is None:
            hash_errors.append("mapping: hash links cannot be verified")
    else:
        declared_historical = verification_obj.get("historical_readiness_sha256")
        if declared_historical != HISTORICAL_READINESS_SHA256:
            hash_errors.append(
                "verification.historical_readiness_sha256 does not match frozen pin"
            )
        declared_historical_mapping = mapping_obj.get(
            "historical_readiness_sha256"
        )
        if declared_historical_mapping != HISTORICAL_READINESS_SHA256:
            hash_errors.append(
                "mapping.historical_readiness_sha256 does not match frozen pin"
            )
        declared_verification_sha = mapping_obj.get("verification_sha256")
        if not _is_hex64(declared_verification_sha):
            hash_errors.append(
                "mapping.verification_sha256 is not a valid sha256"
            )
        elif actual_verification_sha is not None and (
            declared_verification_sha != actual_verification_sha
        ):
            hash_errors.append("mapping.verification_sha256 mismatch")
    hash_verified = (
        historical["hash_matches_pinned"]
        and verification_obj is not None
        and mapping_obj is not None
        and not hash_errors
    )

    expected_scope_for_validation = (
        expected_scope if isinstance(expected_scope, str) else ""
    )
    header_errors: list[str] = []
    if verification_obj is not None:
        header_errors.extend(
            _header_errors(
                verification_obj,
                "verification",
                expected_scope_for_validation,
                expected_binding_canonical,
            )
        )
    if mapping_obj is not None:
        header_errors.extend(
            _header_errors(
                mapping_obj,
                "mapping",
                expected_scope_for_validation,
                expected_binding_canonical,
            )
        )
    semantic_errors.extend(header_errors)
    semantic_errors.extend(expected_binding_errors)

    verification_items_errors: list[str] = []
    mapping_items_errors: list[str] = []
    verification_observed: dict[str, dict[str, dict[str, Any]]] = {}
    mapping_observed: dict[str, dict[str, dict[str, Any]]] = {}
    verification_missing_items = list(HISTORICAL_ITEM_IDS)
    verification_missing_components = list(COMPONENT_SPEC_BY_ID.keys())
    verification_extra_items: list[str] = []
    mapping_missing_items = list(HISTORICAL_ITEM_IDS)
    mapping_missing_components = list(COMPONENT_SPEC_BY_ID.keys())
    if verification_obj is not None:
        (
            verification_items_errors,
            verification_observed,
            verification_missing_items,
            verification_missing_components,
            verification_extra_items,
            _,
        ) = _validate_document_items(verification_obj, "verification")
        semantic_errors.extend(verification_items_errors)
    if mapping_obj is not None:
        (
            mapping_items_errors,
            mapping_observed,
            mapping_missing_items,
            mapping_missing_components,
            _,
            _,
        ) = _validate_document_items(mapping_obj, "mapping")
        semantic_errors.extend(mapping_items_errors)
    if verification_obj is not None and mapping_obj is not None:
        semantic_errors.extend(
            _mapping_component_errors(verification_observed, mapping_observed)
        )

    observed_for_view: dict[str, dict[str, dict[str, Any]]] = {}
    if verification_obj is not None:
        observed_for_view = verification_observed
    include_observed = verification_obj is not None
    historical_items = _build_historical_items(
        historical_metadata, observed_for_view, include_observed=include_observed
    )
    required_components, deferred_components, deferred_statuses = (
        _component_views(historical_items)
    )
    required_met = all(
        component["status"] == COMPONENT_PASS for component in required_components
    )
    failed_required_ids = [
        component["component_id"]
        for component in required_components
        if component["status"] != COMPONENT_PASS
    ]
    if not required_met:
        semantic_errors.append(
            "required pre-approval components are not all PASS: "
            + ", ".join(failed_required_ids)
        )
    binding_errors = [
        error
        for error in header_errors
        if ".target_binding" in error
    ] + expected_binding_errors
    binding_verified = (
        not expected_binding_errors
        and expected_binding_canonical is not None
        and verification_obj is not None
        and mapping_obj is not None
        and not binding_errors
    )
    semantic_verified = (
        historical["valid"]
        and verification_obj is not None
        and mapping_obj is not None
        and not semantic_errors
    )
    actual_binding_sha = None
    if (
        isinstance(verification_obj, Mapping)
        and _canonical_json(verification_obj.get("target_binding")) is not None
    ):
        actual_binding_canonical = _canonical_json(
            verification_obj.get("target_binding")
        )
        actual_binding_sha = _sha256_bytes(
            actual_binding_canonical.encode("utf-8")
        )
    met = bool(
        historical["valid"]
        and hash_verified
        and semantic_verified
        and binding_verified
        and required_met
        and not semantic_errors
        and not hash_errors
    )
    combined_errors = list(semantic_errors) + list(hash_errors)
    status = STATUS_VERIFIED if met else STATUS_INVALID

    base.update(
        {
            "historical_items": historical_items,
            "required_pre_approval_components": required_components,
            "deferred_components": deferred_components,
            "deferred_component_statuses": deferred_statuses,
            "missing_item_ids": verification_missing_items,
            "missing_component_ids": verification_missing_components,
            "mapping_missing_item_ids": mapping_missing_items,
            "mapping_missing_component_ids": mapping_missing_components,
            "expected_scope": expected_scope,
            "expected_binding_sha256": expected_binding_sha,
            "actual_binding_sha256": actual_binding_sha,
            "expected_binding_valid": not expected_binding_errors,
            "evidence_scope": (
                verification_obj.get("evidence_scope")
                if verification_obj is not None
                else None
            ),
            "verification_origin": (
                verification_obj.get("verification_origin")
                if verification_obj is not None
                else None
            ),
            "hash_verified": hash_verified,
            "semantic_verified": semantic_verified,
            "binding_verified": binding_verified,
            "pre_approval_components_met": required_met,
            "required_pre_approval_components_met": required_met,
            "failed_required_pre_approval_component_ids": failed_required_ids,
            "met": met,
            "status": status,
            "hash_errors": hash_errors,
            "semantic_errors": semantic_errors,
            "errors": combined_errors,
            "stage_dependencies_valid": not any(
                "stage_dependencies" in error or "circular precondition" in error
                for error in header_errors
            ),
            "evaluator_cumulative_calls": HISTORICAL_EVALUATOR_CUMULATIVE_CALLS,
            "now_utc": now_value,
        }
    )
    return base


def stage_component_specs() -> list[dict[str, Any]]:
    """Return a copy of the documented item/component/phase breakdown."""
    return [dict(spec) for spec in STAGE_COMPONENT_SPECS]
