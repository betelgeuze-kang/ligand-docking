"""Interface connector for the real chemistry pose scorer (R7-SF, dry-run only).

The real scorer (:class:`betelgeuze_engine_v2.docking.scorer_v1.ChemistryPoseScorerV1`)
requires a constructed ``AuthenticatedDockingProblem`` and validated receptor/ligand
all-atom systems.  R7-SF does not have that authority and the real scorer call is
**not approved**.  This module therefore implements only the *interface verification*
and *call-plan* layer:

* it introspects the real scorer class lazily for interface facts (never instantiates
  it, never calls ``score``);
* verifies an explicit backend/config/context binding against the shared external
  scoring context and those facts;
* verifies an adapted external ``DockingProposal`` against the same identities;
* produces a deterministic, immutable call plan / dry-run receipt; and
* offers an explicit call-attempt guard that always raises
  :class:`RealScorerCallBlockedError` with a "blocked: real scorer call not approved"
  message before any real scorer invocation can happen.

No module here constructs a real scorer, reads a real receptor/ligand system, or runs
docking/minimization.  A future approved integration must wire a real authority and
replace this guard under a separate review; this module deliberately has no flag that
can authorize a call.
"""

from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import re
from dataclasses import dataclass
from typing import Any

from .external_pose_adapter import (
    ORIGINAL_POSE,
    SUCCESSOR,
    ExternalPoseAdapterError,
    ExternalPoseInput,
    adapt_external_pose,
)
from .external_scoring_batch import (
    ExternalScoringBatchInput,
    ExternalScoringCostEstimate,
    estimate_external_scoring_cost,
)
from .external_scoring_context import (
    ExternalScoringContext,
)
from .proposals import DockingProposal, DockingProposalError

__all__ = [
    "CONNECTOR_CONTRACT",
    "DRY_RUN_CONTRACT",
    "INTERFACE_FACTS_CONTRACT",
    "BACKEND_CONFIG_MISMATCH",
    "CALL_PLAN_FAILED",
    "CONTEXT_MISMATCH",
    "PROPOSAL_MISMATCH",
    "REAL_SCORER_CALL_BLOCKED",
    "REAL_SCORER_INTERFACE_MISMATCH",
    "SCORER_CONFIG_MISMATCH",
    "SCORER_IDENTITY_MISMATCH",
    "CandidateScorerBinding",
    "ChemistryPoseScorerV1InterfaceFacts",
    "ExternalScorerConnectorError",
    "ExternalScorerDryRunResult",
    "ExternalScorerDryRunRow",
    "ExternalScorerCallPlan",
    "RealScorerCallBlockedError",
    "build_real_scorer_call_plan",
    "create_candidate_scorer_binding",
    "dry_run_external_scorer_batch",
    "introspect_chemistry_pose_scorer_v1",
    "request_real_scorer_call",
    "verify_connector_backend_identity",
    "verify_proposal_for_real_scorer",
    "verify_real_scorer_binding",
]

CONNECTOR_CONTRACT = "r7-sf-external-scorer-connector/1.0.0"
DRY_RUN_CONTRACT = "r7-sf-external-scorer-dry-run/1.0.0"
INTERFACE_FACTS_CONTRACT = "r7-sf-chemistry-pose-scorer-v1-interface-facts/1.0.0"

#: Fixed identity of the real scorer interface this connector was reviewed against.
REAL_SCORER_MODULE = "betelgeuze_engine_v2.docking.scorer_v1"
REAL_SCORER_QUALNAME = "ChemistryPoseScorerV1"
REAL_SCORER_SCORE_PARAMETERS = ("self", "proposal")

BACKEND_IDENTITY_MISMATCH = "SCORER_BACKEND_MISMATCH"
BACKEND_CONFIG_MISMATCH = "SCORER_CONFIG_MISMATCH"
CONTEXT_MISMATCH = "SCORER_CONTEXT_MISMATCH"
SCORER_IDENTITY_MISMATCH = "SCORER_IDENTITY_MISMATCH"
SCORER_CONFIG_MISMATCH = "SCORER_CONFIG_MISMATCH"
FINGERPRINT_MISMATCH = "FINGERPRINT_MISMATCH"
PROPOSAL_MISMATCH = "PROPOSAL_MISMATCH"
REAL_SCORER_INTERFACE_MISMATCH = "REAL_SCORER_INTERFACE_MISMATCH"
REAL_SCORER_CALL_BLOCKED = "REAL_SCORER_CALL_BLOCKED"
CALL_PLAN_FAILED = "CALL_PLAN_FAILED"

REAL_SCORER_BACKENDS = frozenset(
    {"python_reference", "rust_cpu_required", "cpp_hip_required"}
)

ERROR_CODES = frozenset(
    {
        BACKEND_IDENTITY_MISMATCH,
        BACKEND_CONFIG_MISMATCH,
        CONTEXT_MISMATCH,
        SCORER_IDENTITY_MISMATCH,
        SCORER_CONFIG_MISMATCH,
        FINGERPRINT_MISMATCH,
        PROPOSAL_MISMATCH,
        REAL_SCORER_INTERFACE_MISMATCH,
        REAL_SCORER_CALL_BLOCKED,
        CALL_PLAN_FAILED,
    }
)

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_TARGET_RE = re.compile(r"[0-9][0-9a-z]{3}\Z")
_PLANNED = "PLANNED"
_FAILED = "FAILED"


def _is_token(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and not any(character.isspace() for character in value)
    )


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256_RE.fullmatch(value) is not None


def _require_sha256(value: object, *, name: str, nonzero: bool = True) -> str:
    if not _is_sha256(value):
        raise ValueError(f"{name} must be lowercase 64-hex sha256")
    if nonzero and value == "0" * 64:
        raise ValueError(f"{name} must not be the all-zero placeholder digest")
    return value


def _require_token(value: object, *, name: str) -> str:
    if not _is_token(value):
        raise ValueError(f"{name} must be a non-empty whitespace-free token")
    return value


class ExternalScorerConnectorError(ValueError):
    """A context/backend/config/proposal identity check failed closed."""

    def __init__(self, code: str, message: str, *, field_name: str | None = None) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"unknown connector error code: {code!r}")
        super().__init__(message)
        self.code = code
        self.field_name = field_name


class RealScorerCallBlockedError(ExternalScorerConnectorError):
    """Typed guard error: the real scorer call is not approved."""

    def __init__(self, call_plan_sha256: str | None = None) -> None:
        if call_plan_sha256 is not None:
            _require_sha256(call_plan_sha256, name="call_plan_sha256")
        message = "blocked: real scorer call not approved"
        if call_plan_sha256 is not None:
            message += f" (call plan {call_plan_sha256})"
        super().__init__(REAL_SCORER_CALL_BLOCKED, message)
        self.call_plan_sha256 = call_plan_sha256
        self.real_scorer_called = False
        self.call_attempted = False


@dataclass(frozen=True)
class ChemistryPoseScorerV1InterfaceFacts:
    """Read-only interface facts observed from the real scorer class.

    Obtaining these facts imports the module and inspects the class; it never
    instantiates the class and never invokes ``score``.
    """

    module: str
    qualname: str
    scorer_id: str
    scorer_version: str
    validated_for_docking_ranking: bool
    score_parameters: tuple[str, ...]
    score_accepts_context: bool
    has_assert_proposal_identity: bool
    has_assert_bound_state: bool
    contract: str = INTERFACE_FACTS_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != INTERFACE_FACTS_CONTRACT:
            raise ValueError("interface facts contract is unknown")
        _require_token(self.module, name="module")
        _require_token(self.qualname, name="qualname")
        _require_token(self.scorer_id, name="scorer_id")
        _require_token(self.scorer_version, name="scorer_version")
        if not isinstance(self.score_parameters, tuple) or not all(
            isinstance(parameter, str) for parameter in self.score_parameters
        ):
            raise ValueError("score_parameters must be a tuple of names")
        if type(self.validated_for_docking_ranking) is not bool:
            raise ValueError("validated_for_docking_ranking must be bool")
        if type(self.score_accepts_context) is not bool:
            raise ValueError("score_accepts_context must be bool")
        if type(self.has_assert_proposal_identity) is not bool:
            raise ValueError("has_assert_proposal_identity must be bool")
        if type(self.has_assert_bound_state) is not bool:
            raise ValueError("has_assert_bound_state must be bool")

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "qualname": self.qualname,
            "scorer_id": self.scorer_id,
            "scorer_version": self.scorer_version,
            "validated_for_docking_ranking": self.validated_for_docking_ranking,
            "score_parameters": list(self.score_parameters),
            "score_accepts_context": self.score_accepts_context,
            "has_assert_proposal_identity": self.has_assert_proposal_identity,
            "has_assert_bound_state": self.has_assert_bound_state,
            "contract": self.contract,
        }


def introspect_chemistry_pose_scorer_v1() -> ChemistryPoseScorerV1InterfaceFacts:
    """Lazily inspect the real scorer class without constructing or calling it."""

    try:
        module = importlib.import_module(".scorer_v1", __package__)
        scorer_class = getattr(module, REAL_SCORER_QUALNAME)
    except Exception as exc:  # import/interface failure is a typed mismatch
        raise ExternalScorerConnectorError(
            REAL_SCORER_INTERFACE_MISMATCH,
            "real scorer class cannot be imported for interface verification: "
            f"{type(exc).__name__}: {exc}",
        ) from exc
    if not isinstance(scorer_class, type):
        raise ExternalScorerConnectorError(
            REAL_SCORER_INTERFACE_MISMATCH,
            "real scorer interface symbol is not a class",
        )
    try:
        parameters = inspect.signature(scorer_class.score).parameters
    except (TypeError, ValueError) as exc:
        raise ExternalScorerConnectorError(
            REAL_SCORER_INTERFACE_MISMATCH,
            "real scorer score signature cannot be inspected",
        ) from exc
    score_parameters = tuple(parameters)
    score_accepts_context = "context" in parameters or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )
    return ChemistryPoseScorerV1InterfaceFacts(
        module=getattr(scorer_class, "__module__", ""),
        qualname=getattr(scorer_class, "__qualname__", ""),
        scorer_id=getattr(scorer_class, "scorer_id", ""),
        scorer_version=getattr(scorer_class, "scorer_version", ""),
        validated_for_docking_ranking=getattr(
            scorer_class, "validated_for_docking_ranking", None
        ),
        score_parameters=score_parameters,
        score_accepts_context=score_accepts_context,
        has_assert_proposal_identity=callable(
            getattr(scorer_class, "_assert_proposal_identity", None)
        ),
        has_assert_bound_state=callable(
            getattr(scorer_class, "_assert_bound_state", None)
        ),
    )


@dataclass(frozen=True)
class CandidateScorerBinding:
    """Explicit identity of one real-scorer backend candidate binding.

    Every field is an identity digest or validated label.  The binding is scoped to
    one shared external scoring context and carries the real scorer's backend,
    implementation source, options, and backend receipt identities.  It contains no
    score, no authority object, and no "approved" flag.
    """

    shared_context_fingerprint_sha256: str
    backend_id: str
    scorer_id: str
    scorer_version: str
    implementation_source_sha256: str
    backend: str
    backend_version: str
    backend_options_fingerprint_sha256: str
    backend_receipt_sha256: str
    scorer_config_fingerprint_sha256: str
    scorer_context_fingerprint_sha256: str
    problem_fingerprint_sha256: str
    search_space_fingerprint_sha256: str
    contract: str = CONNECTOR_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != CONNECTOR_CONTRACT:
            raise ValueError("candidate scorer binding contract is unknown")
        for name in (
            "shared_context_fingerprint_sha256",
            "implementation_source_sha256",
            "backend_options_fingerprint_sha256",
            "backend_receipt_sha256",
            "scorer_config_fingerprint_sha256",
            "scorer_context_fingerprint_sha256",
            "problem_fingerprint_sha256",
            "search_space_fingerprint_sha256",
        ):
            _require_sha256(getattr(self, name), name=name)
        _require_token(self.backend_id, name="backend_id")
        _require_token(self.scorer_id, name="scorer_id")
        _require_token(self.scorer_version, name="scorer_version")
        _require_token(self.backend_version, name="backend_version")
        if self.backend not in REAL_SCORER_BACKENDS:
            raise ValueError("backend is not a ChemistryPoseScorerV1 backend")

    def to_dict(self) -> dict[str, str]:
        return {
            "contract": self.contract,
            "shared_context_fingerprint_sha256": self.shared_context_fingerprint_sha256,
            "backend_id": self.backend_id,
            "scorer_id": self.scorer_id,
            "scorer_version": self.scorer_version,
            "implementation_source_sha256": self.implementation_source_sha256,
            "backend": self.backend,
            "backend_version": self.backend_version,
            "backend_options_fingerprint_sha256": self.backend_options_fingerprint_sha256,
            "backend_receipt_sha256": self.backend_receipt_sha256,
            "scorer_config_fingerprint_sha256": self.scorer_config_fingerprint_sha256,
            "scorer_context_fingerprint_sha256": self.scorer_context_fingerprint_sha256,
            "problem_fingerprint_sha256": self.problem_fingerprint_sha256,
            "search_space_fingerprint_sha256": self.search_space_fingerprint_sha256,
        }


def create_candidate_scorer_binding(
    *,
    context: ExternalScoringContext,
    backend_id: str,
    implementation_source_sha256: str,
    backend: str = "python_reference",
    backend_version: str = "1.0.0",
    backend_options_fingerprint_sha256: str,
    backend_receipt_sha256: str,
    scorer_context_fingerprint_sha256: str,
) -> CandidateScorerBinding:
    """Build a binding whose shared-scorer identities come from the context."""

    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    return CandidateScorerBinding(
        shared_context_fingerprint_sha256=context.fingerprint_sha256,
        backend_id=backend_id,
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        implementation_source_sha256=implementation_source_sha256,
        backend=backend,
        backend_version=backend_version,
        backend_options_fingerprint_sha256=backend_options_fingerprint_sha256,
        backend_receipt_sha256=backend_receipt_sha256,
        scorer_config_fingerprint_sha256=context.scorer_config_sha256,
        scorer_context_fingerprint_sha256=scorer_context_fingerprint_sha256,
        problem_fingerprint_sha256=context.problem_fingerprint_sha256,
        search_space_fingerprint_sha256=context.search_space_fingerprint_sha256,
    )


def _verify_shared_context(
    context: ExternalScoringContext, binding: CandidateScorerBinding
) -> None:
    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if not isinstance(binding, CandidateScorerBinding):
        raise TypeError("binding must be CandidateScorerBinding")
    if binding.shared_context_fingerprint_sha256 != context.fingerprint_sha256:
        raise ExternalScorerConnectorError(
            CONTEXT_MISMATCH,
            "binding was created for a different shared target context fingerprint",
            field_name="shared_context_fingerprint_sha256",
        )
    for field_name, observed, expected in (
        ("scorer_id", binding.scorer_id, context.scorer_id),
        ("scorer_version", binding.scorer_version, context.scorer_version),
        ("problem_fingerprint_sha256", binding.problem_fingerprint_sha256, context.problem_fingerprint_sha256),
        ("search_space_fingerprint_sha256", binding.search_space_fingerprint_sha256, context.search_space_fingerprint_sha256),
    ):
        if observed != expected:
            code = (
                SCORER_IDENTITY_MISMATCH
                if field_name in ("scorer_id", "scorer_version")
                else CONTEXT_MISMATCH
            )
            raise ExternalScorerConnectorError(
                code,
                f"binding {field_name} does not match the shared scoring context",
                field_name=field_name,
            )
    if binding.scorer_config_fingerprint_sha256 != context.scorer_config_sha256:
        raise ExternalScorerConnectorError(
            SCORER_CONFIG_MISMATCH,
            "binding scorer config fingerprint does not match the shared context",
            field_name="scorer_config_fingerprint_sha256",
        )


def _verify_backend_facts(
    context: ExternalScoringContext,
    binding: CandidateScorerBinding,
    facts: ChemistryPoseScorerV1InterfaceFacts,
) -> None:
    if not isinstance(facts, ChemistryPoseScorerV1InterfaceFacts):
        raise TypeError("facts must be ChemistryPoseScorerV1InterfaceFacts")
    if (facts.module, facts.qualname) != (REAL_SCORER_MODULE, REAL_SCORER_QUALNAME):
        raise ExternalScorerConnectorError(
            REAL_SCORER_INTERFACE_MISMATCH,
            "interface facts do not describe the reviewed ChemistryPoseScorerV1 class",
            field_name="module/qualname",
        )
    if facts.scorer_id != binding.scorer_id or facts.scorer_id != context.scorer_id:
        raise ExternalScorerConnectorError(
            SCORER_IDENTITY_MISMATCH,
            "real scorer id facts do not match the binding/context",
            field_name="scorer_id",
        )
    if (
        facts.scorer_version != binding.scorer_version
        or facts.scorer_version != context.scorer_version
    ):
        raise ExternalScorerConnectorError(
            SCORER_IDENTITY_MISMATCH,
            "real scorer version facts do not match the binding/context",
            field_name="scorer_version",
        )
    if facts.score_parameters != REAL_SCORER_SCORE_PARAMETERS:
        raise ExternalScorerConnectorError(
            REAL_SCORER_INTERFACE_MISMATCH,
            "real scorer score signature changed from the reviewed "
            f"{REAL_SCORER_SCORE_PARAMETERS} interface",
            field_name="score_parameters",
        )
    if facts.score_accepts_context:
        raise ExternalScorerConnectorError(
            REAL_SCORER_INTERFACE_MISMATCH,
            "real scorer interface unexpectedly accepts a context keyword; "
            "the external context is not a ScorerV1Context",
            field_name="score_accepts_context",
        )
    if not (
        facts.has_assert_proposal_identity and facts.has_assert_bound_state
    ):
        raise ExternalScorerConnectorError(
            REAL_SCORER_INTERFACE_MISMATCH,
            "real scorer interface lacks the reviewed proposal/bound-state guards",
            field_name="guard_methods",
        )
    if facts.validated_for_docking_ranking:
        raise ExternalScorerConnectorError(
            REAL_SCORER_INTERFACE_MISMATCH,
            "real scorer now claims docking-ranking validation; connector review "
            "must be redone before approval",
            field_name="validated_for_docking_ranking",
        )


def verify_connector_backend_identity(
    binding: CandidateScorerBinding,
    *,
    expected_backend_id: str,
) -> str:
    """Verify the binding names the expected external scorer backend id."""

    if not isinstance(binding, CandidateScorerBinding):
        raise TypeError("binding must be CandidateScorerBinding")
    _require_token(expected_backend_id, name="expected_backend_id")
    if binding.backend_id != expected_backend_id:
        raise ExternalScorerConnectorError(
            BACKEND_IDENTITY_MISMATCH,
            "binding backend id does not match the expected scorer backend id",
            field_name="backend_id",
        )
    return binding.backend_id


def verify_real_scorer_binding(
    context: ExternalScoringContext,
    binding: CandidateScorerBinding,
    *,
    facts: ChemistryPoseScorerV1InterfaceFacts | None = None,
) -> ChemistryPoseScorerV1InterfaceFacts:
    """Verify the binding against the shared context and real scorer interface facts."""

    _verify_shared_context(context, binding)
    if facts is None:
        facts = introspect_chemistry_pose_scorer_v1()
    _verify_backend_facts(context, binding, facts)
    return facts


def verify_proposal_for_real_scorer(
    proposal: DockingProposal,
    *,
    context: ExternalScoringContext,
    binding: CandidateScorerBinding,
    expected_proposal_fingerprint_sha256: str | None = None,
) -> str:
    """Verify that one adapted proposal satisfies the accepted real-scorer contract."""

    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if not isinstance(binding, CandidateScorerBinding):
        raise TypeError("binding must be CandidateScorerBinding")
    if not isinstance(proposal, DockingProposal):
        raise ExternalScorerConnectorError(
            PROPOSAL_MISMATCH,
            "real scorer interface requires a DockingProposal",
            field_name="proposal",
        )
    if expected_proposal_fingerprint_sha256 is not None:
        _require_sha256(
            expected_proposal_fingerprint_sha256,
            name="expected_proposal_fingerprint_sha256",
        )
    try:
        proposal.assert_integrity()
    except (DockingProposalError, ValueError, TypeError) as exc:
        raise ExternalScorerConnectorError(
            PROPOSAL_MISMATCH,
            f"adapted proposal fails DockingProposal integrity: {exc}",
            field_name="proposal",
        ) from exc
    if proposal.problem_fingerprint_sha256 != context.problem_fingerprint_sha256 or (
        proposal.problem_fingerprint_sha256 != binding.problem_fingerprint_sha256
    ):
        raise ExternalScorerConnectorError(
            PROPOSAL_MISMATCH,
            "proposal problem fingerprint does not match the shared context/binding",
            field_name="problem_fingerprint_sha256",
        )
    if (
        proposal.search_space_fingerprint_sha256
        != context.search_space_fingerprint_sha256
        or proposal.search_space_fingerprint_sha256
        != binding.search_space_fingerprint_sha256
    ):
        raise ExternalScorerConnectorError(
            PROPOSAL_MISMATCH,
            "proposal search-space fingerprint does not match the shared context/binding",
            field_name="search_space_fingerprint_sha256",
        )
    if tuple(proposal.coordinates.shape) != (context.atom_count, 3):
        raise ExternalScorerConnectorError(
            PROPOSAL_MISMATCH,
            "proposal coordinate shape does not match the context ligand atom count",
            field_name="coordinates",
        )
    if tuple(proposal.torsion_angles.shape) != (context.atom_count,):
        raise ExternalScorerConnectorError(
            PROPOSAL_MISMATCH,
            "proposal torsion vector shape does not match the context ligand atom count",
            field_name="torsion_angles",
        )
    if not _is_sha256(proposal.fingerprint_sha256):
        raise ExternalScorerConnectorError(
            PROPOSAL_MISMATCH,
            "proposal fingerprint is not a lowercase sha256",
            field_name="fingerprint_sha256",
        )
    if expected_proposal_fingerprint_sha256 is not None and (
        proposal.fingerprint_sha256 != expected_proposal_fingerprint_sha256
    ):
        raise ExternalScorerConnectorError(
            PROPOSAL_MISMATCH,
            "proposal fingerprint does not match the expected proposal fingerprint",
            field_name="fingerprint_sha256",
        )
    return proposal.fingerprint_sha256


@dataclass(frozen=True)
class ExternalScorerCallPlan:
    """Immutable dry-run call plan; no real scorer invocation is authorized."""

    target_id: str
    candidate_id: str
    source_kind: str
    source_receipt_sha256: str | None
    context_fingerprint_sha256: str
    candidate_identity_sha256: str
    backend_id: str
    scorer_id: str
    scorer_version: str
    scorer_config_fingerprint_sha256: str
    scorer_context_fingerprint_sha256: str
    implementation_source_sha256: str
    backend: str
    backend_version: str
    backend_options_fingerprint_sha256: str
    backend_receipt_sha256: str
    problem_fingerprint_sha256: str
    search_space_fingerprint_sha256: str
    proposal_fingerprint_sha256: str
    coordinate_evidence_sha256: str
    proposal_index: int
    interface_module: str
    interface_qualname: str
    score_parameters: tuple[str, ...]
    score_accepts_context: bool
    validated_for_docking_ranking: bool
    contract: str = CONNECTOR_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != CONNECTOR_CONTRACT:
            raise ValueError("call plan contract is unknown")
        if not isinstance(self.target_id, str) or _TARGET_RE.fullmatch(
            self.target_id
        ) is None:
            raise ValueError("call plan target_id must be a pdb id")
        _require_token(self.candidate_id, name="candidate_id")
        if self.source_kind not in (ORIGINAL_POSE, SUCCESSOR):
            raise ValueError("call plan source_kind is unknown")
        if self.source_kind == ORIGINAL_POSE and self.source_receipt_sha256 is not None:
            raise ValueError("an original call plan cannot carry a search receipt")
        if self.source_kind == SUCCESSOR and self.source_receipt_sha256 is None:
            raise ValueError("a successor call plan must carry its search receipt")
        for name in (
            "context_fingerprint_sha256",
            "candidate_identity_sha256",
            "scorer_config_fingerprint_sha256",
            "scorer_context_fingerprint_sha256",
            "implementation_source_sha256",
            "backend_options_fingerprint_sha256",
            "backend_receipt_sha256",
            "problem_fingerprint_sha256",
            "search_space_fingerprint_sha256",
            "proposal_fingerprint_sha256",
            "coordinate_evidence_sha256",
        ):
            _require_sha256(getattr(self, name), name=name)
        if self.source_receipt_sha256 is not None:
            _require_sha256(
                self.source_receipt_sha256, name="source_receipt_sha256"
            )
        for name in (
            "backend_id",
            "scorer_id",
            "scorer_version",
            "backend_version",
        ):
            _require_token(getattr(self, name), name=name)
        if self.backend not in REAL_SCORER_BACKENDS:
            raise ValueError("call plan backend is unknown")
        if self.backend_receipt_sha256 == self.coordinate_evidence_sha256:
            raise ValueError(
                "backend receipt and coordinate evidence must be independent identities"
            )
        if type(self.proposal_index) is not int or self.proposal_index < 0:
            raise ValueError("proposal_index must be a non-negative integer")
        if type(self.score_parameters) is not tuple or not all(
            isinstance(parameter, str) for parameter in self.score_parameters
        ):
            raise ValueError("score_parameters must be a tuple of names")
        if type(self.score_accepts_context) is not bool:
            raise ValueError("score_accepts_context must be bool")
        if type(self.validated_for_docking_ranking) is not bool:
            raise ValueError("validated_for_docking_ranking must be bool")

    @property
    def real_scorer_call_approved(self) -> bool:
        """Constant False: this plan is dry-run only."""

        return False

    @property
    def authorization_status(self) -> str:
        return "NOT_APPROVED"

    @property
    def real_scorer_called(self) -> bool:
        return False

    @property
    def call_attempted(self) -> bool:
        return False

    @property
    def invocation_target(self) -> str:
        """Textual target only; this module never resolves it to an instance."""

        return f"{REAL_SCORER_QUALNAME}.score(proposal)"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "contract": self.contract,
            "target_id": self.target_id,
            "candidate_id": self.candidate_id,
            "source_kind": self.source_kind,
            "source_receipt_sha256": self.source_receipt_sha256,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "candidate_identity_sha256": self.candidate_identity_sha256,
            "backend_id": self.backend_id,
            "scorer_id": self.scorer_id,
            "scorer_version": self.scorer_version,
            "scorer_config_fingerprint_sha256": self.scorer_config_fingerprint_sha256,
            "scorer_context_fingerprint_sha256": self.scorer_context_fingerprint_sha256,
            "implementation_source_sha256": self.implementation_source_sha256,
            "backend": self.backend,
            "backend_version": self.backend_version,
            "backend_options_fingerprint_sha256": (
                self.backend_options_fingerprint_sha256
            ),
            "backend_receipt_sha256": self.backend_receipt_sha256,
            "problem_fingerprint_sha256": self.problem_fingerprint_sha256,
            "search_space_fingerprint_sha256": self.search_space_fingerprint_sha256,
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "coordinate_evidence_sha256": self.coordinate_evidence_sha256,
            "proposal_index": self.proposal_index,
            "interface_module": self.interface_module,
            "interface_qualname": self.interface_qualname,
            "score_parameters": list(self.score_parameters),
            "score_accepts_context": self.score_accepts_context,
            "validated_for_docking_ranking": self.validated_for_docking_ranking,
            "invocation_target": self.invocation_target,
            "real_scorer_call_approved": self.real_scorer_call_approved,
            "authorization_status": self.authorization_status,
            "real_scorer_called": self.real_scorer_called,
            "call_attempted": self.call_attempted,
            "blocked_reason": "blocked: real scorer call not approved",
        }
        payload["call_plan_sha256"] = _digest(payload)
        return payload

    @property
    def call_plan_sha256(self) -> str:
        payload = self.to_dict()
        payload.pop("call_plan_sha256")
        return _digest(payload)


def _digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_real_scorer_call_plan(
    candidate: ExternalPoseInput,
    *,
    context: ExternalScoringContext,
    binding: CandidateScorerBinding,
    facts: ChemistryPoseScorerV1InterfaceFacts | None = None,
) -> ExternalScorerCallPlan:
    """Validate everything up to the scorer call and return a dry-run plan.

    The plan records the real interface facts and all identity fingerprints, but
    carries constant ``real_scorer_call_approved=False``, ``real_scorer_called=False``,
    and ``call_attempted=False``.  It does not import or instantiate a scorer by
    itself except for lazy class introspection when ``facts`` is not supplied.
    """

    if not isinstance(candidate, ExternalPoseInput):
        raise TypeError("candidate must be ExternalPoseInput")
    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if not isinstance(binding, CandidateScorerBinding):
        raise TypeError("binding must be CandidateScorerBinding")
    if candidate.context_fingerprint_sha256 != context.fingerprint_sha256:
        raise ExternalScorerConnectorError(
            CONTEXT_MISMATCH,
            "candidate was built for a different shared target context",
            field_name="context_fingerprint_sha256",
        )
    if candidate.target_id != context.target_id:
        raise ExternalScorerConnectorError(
            CONTEXT_MISMATCH,
            "candidate target does not match the shared context target",
            field_name="target_id",
        )
    checked_facts = verify_real_scorer_binding(context, binding, facts=facts)
    try:
        adapted = adapt_external_pose(candidate, context)
    except ExternalPoseAdapterError:
        raise
    proposal_fingerprint = verify_proposal_for_real_scorer(
        adapted.proposal,
        context=context,
        binding=binding,
    )
    return ExternalScorerCallPlan(
        target_id=context.target_id,
        candidate_id=candidate.candidate_id,
        source_kind=candidate.source_kind,
        source_receipt_sha256=candidate.source_receipt_sha256,
        context_fingerprint_sha256=context.fingerprint_sha256,
        candidate_identity_sha256=candidate.candidate_identity_sha256,
        backend_id=binding.backend_id,
        scorer_id=binding.scorer_id,
        scorer_version=binding.scorer_version,
        scorer_config_fingerprint_sha256=binding.scorer_config_fingerprint_sha256,
        scorer_context_fingerprint_sha256=binding.scorer_context_fingerprint_sha256,
        implementation_source_sha256=binding.implementation_source_sha256,
        backend=binding.backend,
        backend_version=binding.backend_version,
        backend_options_fingerprint_sha256=(
            binding.backend_options_fingerprint_sha256
        ),
        backend_receipt_sha256=binding.backend_receipt_sha256,
        problem_fingerprint_sha256=binding.problem_fingerprint_sha256,
        search_space_fingerprint_sha256=binding.search_space_fingerprint_sha256,
        proposal_fingerprint_sha256=proposal_fingerprint,
        coordinate_evidence_sha256=adapted.coordinate_evidence_sha256,
        proposal_index=candidate.proposal_index,
        interface_module=checked_facts.module,
        interface_qualname=checked_facts.qualname,
        score_parameters=checked_facts.score_parameters,
        score_accepts_context=checked_facts.score_accepts_context,
        validated_for_docking_ranking=(
            checked_facts.validated_for_docking_ranking
        ),
    )


def request_real_scorer_call(
    candidate: ExternalPoseInput,
    *,
    context: ExternalScoringContext,
    binding: CandidateScorerBinding,
    facts: ChemistryPoseScorerV1InterfaceFacts | None = None,
) -> ExternalScorerCallPlan:
    """Build a valid call plan, then always refuse to call the real scorer.

    This is the only call-attempt entry point.  It never constructs or invokes the
    real scorer; it raises :class:`RealScorerCallBlockedError` unconditionally after
    validating the plan so a caller cannot mistake a rejection for a bad identity.
    """

    plan = build_real_scorer_call_plan(
        candidate, context=context, binding=binding, facts=facts
    )
    raise RealScorerCallBlockedError(plan.call_plan_sha256)


@dataclass(frozen=True)
class ExternalScorerDryRunRow:
    """Failure-accounting row for one requested candidate in a dry run."""

    candidate_id: str
    source_kind: str
    source_receipt_sha256: str | None
    proposal_index: int
    row_status: str
    error_code: str | None
    error_message: str | None
    context_fingerprint_sha256: str
    candidate_identity_sha256: str
    backend_id: str | None
    scorer_config_fingerprint_sha256: str | None
    proposal_fingerprint_sha256: str | None = None
    coordinate_evidence_sha256: str | None = None
    call_plan_sha256: str | None = None

    @property
    def call_attempted(self) -> bool:
        return False

    @property
    def real_scorer_called(self) -> bool:
        return False

    def __post_init__(self) -> None:
        if self.source_kind not in (ORIGINAL_POSE, SUCCESSOR):
            raise ValueError("dry-run row source_kind is unknown")
        if self.source_kind == ORIGINAL_POSE and self.source_receipt_sha256 is not None:
            raise ValueError("an original dry-run row cannot carry a search receipt")
        if self.source_kind == SUCCESSOR and self.source_receipt_sha256 is None:
            raise ValueError("a successor dry-run row must carry its search receipt")
        if self.row_status not in (_PLANNED, _FAILED):
            raise ValueError("dry-run row status is unknown")
        _require_token(self.candidate_id, name="candidate_id")
        _require_sha256(
            self.context_fingerprint_sha256,
            name="context_fingerprint_sha256",
        )
        _require_sha256(
            self.candidate_identity_sha256, name="candidate_identity_sha256"
        )
        if self.row_status == _PLANNED:
            if self.error_code is not None or self.error_message is not None:
                raise ValueError("a planned row must not carry an error")
            if (
                self.call_plan_sha256 is None
                or self.proposal_fingerprint_sha256 is None
                or self.coordinate_evidence_sha256 is None
                or self.backend_id is None
                or self.scorer_config_fingerprint_sha256 is None
            ):
                raise ValueError(
                    "a planned row needs call plan, proposal, backend, and config identities"
                )
        else:
            if not self.error_code or not self.error_message:
                raise ValueError("a failed row needs an error code and message")
        for name in (
            "proposal_fingerprint_sha256",
            "coordinate_evidence_sha256",
            "call_plan_sha256",
        ):
            value = getattr(self, name)
            if value is not None:
                _require_sha256(value, name=name)
        if self.backend_id is not None:
            _require_token(self.backend_id, name="backend_id")
        if self.scorer_config_fingerprint_sha256 is not None:
            _require_sha256(
                self.scorer_config_fingerprint_sha256,
                name="scorer_config_fingerprint_sha256",
            )
        if type(self.proposal_index) is not int or self.proposal_index < 0:
            raise ValueError("proposal_index must be a non-negative integer")

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "source_kind": self.source_kind,
            "source_receipt_sha256": self.source_receipt_sha256,
            "proposal_index": self.proposal_index,
            "row_status": self.row_status,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "candidate_identity_sha256": self.candidate_identity_sha256,
            "backend_id": self.backend_id,
            "scorer_config_fingerprint_sha256": self.scorer_config_fingerprint_sha256,
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "coordinate_evidence_sha256": self.coordinate_evidence_sha256,
            "call_plan_sha256": self.call_plan_sha256,
            "call_attempted": self.call_attempted,
            "real_scorer_called": self.real_scorer_called,
        }


@dataclass(frozen=True)
class ExternalScorerDryRunResult:
    """Full-denominator dry-run accounting with zero real scorer calls."""

    target_id: str
    context_fingerprint_sha256: str
    binding: CandidateScorerBinding
    rows: tuple[ExternalScorerDryRunRow, ...]
    cost_estimate: ExternalScoringCostEstimate
    contract: str = DRY_RUN_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != DRY_RUN_CONTRACT:
            raise ValueError("dry-run result contract is unknown")
        if not isinstance(self.binding, CandidateScorerBinding):
            raise TypeError("binding must be CandidateScorerBinding")
        if not self.rows:
            raise ValueError("a dry-run result must account for at least one row")
        if self.context_fingerprint_sha256 != self.binding.shared_context_fingerprint_sha256:
            raise ValueError("dry-run result context does not match its binding")
        if type(self.cost_estimate) is not ExternalScoringCostEstimate:
            raise ValueError("cost_estimate must be ExternalScoringCostEstimate")
        if self.cost_estimate.requested_candidate_count != len(self.rows):
            raise ValueError("cost estimate and row accounting disagree on denominator")
        for row in self.rows:
            if row.context_fingerprint_sha256 != self.context_fingerprint_sha256:
                raise ValueError("dry-run row belongs to a different context")
            if row.row_status == _PLANNED and row.backend_id != self.binding.backend_id:
                raise ValueError("planned row backend does not match binding")

    @property
    def requested_count(self) -> int:
        return len(self.rows)

    @property
    def planned_count(self) -> int:
        return sum(1 for row in self.rows if row.row_status == _PLANNED)

    @property
    def failed_count(self) -> int:
        return sum(1 for row in self.rows if row.row_status == _FAILED)

    @property
    def call_attempted_count(self) -> int:
        return sum(1 for row in self.rows if row.call_attempted)

    @property
    def real_scorer_call_count(self) -> int:
        return sum(1 for row in self.rows if row.real_scorer_called)

    @property
    def real_scorer_call_approved(self) -> bool:
        return False

    @property
    def authorization_status(self) -> str:
        return "NOT_APPROVED"

    def summary(self) -> dict[str, int]:
        return {
            "requested": self.requested_count,
            "planned": self.planned_count,
            "failed": self.failed_count,
            "call_attempted": self.call_attempted_count,
            "real_scorer_called": self.real_scorer_call_count,
        }

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "contract": self.contract,
            "target_id": self.target_id,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "binding": self.binding.to_dict(),
            "rows": [row.to_dict() for row in self.rows],
            "summary": self.summary(),
            "cost_estimate": self.cost_estimate.to_dict(),
            "real_scorer_call_approved": self.real_scorer_call_approved,
            "authorization_status": self.authorization_status,
            "real_scorer_call_count": self.real_scorer_call_count,
            "call_attempted_count": self.call_attempted_count,
            "blocked_reason": "blocked: real scorer call not approved",
        }
        payload["result_sha256"] = _digest(payload)
        return payload

    @property
    def result_sha256(self) -> str:
        payload = self.to_dict()
        payload.pop("result_sha256")
        return _digest(payload)


def dry_run_external_scorer_batch(
    batch: ExternalScoringBatchInput,
    *,
    binding: CandidateScorerBinding,
    facts: ChemistryPoseScorerV1InterfaceFacts | None = None,
) -> ExternalScorerDryRunResult:
    """Plan every candidate without any scorer call and account for every failure."""

    if not isinstance(batch, ExternalScoringBatchInput):
        raise TypeError("batch must be ExternalScoringBatchInput")
    if not isinstance(binding, CandidateScorerBinding):
        raise TypeError("binding must be CandidateScorerBinding")
    checked_facts = verify_real_scorer_binding(batch.context, binding, facts=facts)
    rows: list[ExternalScorerDryRunRow] = []
    for candidate in batch.candidates:
        try:
            plan = build_real_scorer_call_plan(
                candidate,
                context=batch.context,
                binding=binding,
                facts=checked_facts,
            )
        except ExternalPoseAdapterError as exc:
            rows.append(
                ExternalScorerDryRunRow(
                    candidate_id=candidate.candidate_id,
                    source_kind=candidate.source_kind,
                    source_receipt_sha256=candidate.source_receipt_sha256,
                    proposal_index=candidate.proposal_index,
                    row_status=_FAILED,
                    error_code=exc.code,
                    error_message=exc.message,
                    context_fingerprint_sha256=batch.context.fingerprint_sha256,
                    candidate_identity_sha256=candidate.candidate_identity_sha256,
                    backend_id=binding.backend_id,
                    scorer_config_fingerprint_sha256=(
                        binding.scorer_config_fingerprint_sha256
                    ),
                )
            )
        except ExternalScorerConnectorError as exc:
            rows.append(
                ExternalScorerDryRunRow(
                    candidate_id=candidate.candidate_id,
                    source_kind=candidate.source_kind,
                    source_receipt_sha256=candidate.source_receipt_sha256,
                    proposal_index=candidate.proposal_index,
                    row_status=_FAILED,
                    error_code=exc.code,
                    error_message=str(exc),
                    context_fingerprint_sha256=batch.context.fingerprint_sha256,
                    candidate_identity_sha256=candidate.candidate_identity_sha256,
                    backend_id=binding.backend_id,
                    scorer_config_fingerprint_sha256=(
                        binding.scorer_config_fingerprint_sha256
                    ),
                )
            )
        except Exception as exc:  # preserve the denominator on unexpected failures
            rows.append(
                ExternalScorerDryRunRow(
                    candidate_id=candidate.candidate_id,
                    source_kind=candidate.source_kind,
                    source_receipt_sha256=candidate.source_receipt_sha256,
                    proposal_index=candidate.proposal_index,
                    row_status=_FAILED,
                    error_code=CALL_PLAN_FAILED,
                    error_message=f"{type(exc).__name__}: {exc}",
                    context_fingerprint_sha256=batch.context.fingerprint_sha256,
                    candidate_identity_sha256=candidate.candidate_identity_sha256,
                    backend_id=binding.backend_id,
                    scorer_config_fingerprint_sha256=(
                        binding.scorer_config_fingerprint_sha256
                    ),
                )
            )
        else:
            rows.append(
                ExternalScorerDryRunRow(
                    candidate_id=candidate.candidate_id,
                    source_kind=candidate.source_kind,
                    source_receipt_sha256=candidate.source_receipt_sha256,
                    proposal_index=candidate.proposal_index,
                    row_status=_PLANNED,
                    error_code=None,
                    error_message=None,
                    context_fingerprint_sha256=batch.context.fingerprint_sha256,
                    candidate_identity_sha256=candidate.candidate_identity_sha256,
                    backend_id=binding.backend_id,
                    scorer_config_fingerprint_sha256=(
                        binding.scorer_config_fingerprint_sha256
                    ),
                    proposal_fingerprint_sha256=plan.proposal_fingerprint_sha256,
                    coordinate_evidence_sha256=plan.coordinate_evidence_sha256,
                    call_plan_sha256=plan.call_plan_sha256,
                )
            )
    cost = estimate_external_scoring_cost(
        batch.context, candidate_count=len(batch.candidates)
    )
    return ExternalScorerDryRunResult(
        target_id=batch.target_id,
        context_fingerprint_sha256=batch.context.fingerprint_sha256,
        binding=binding,
        rows=tuple(rows),
        cost_estimate=cost,
    )
