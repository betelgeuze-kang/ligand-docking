"""Static, post-hoc cohort diagnostics and explicit zero-eligible fallback.

The helpers in this module operate on caller-supplied candidate outcome
records only.  They never select a pose in a production pipeline, never
promote an ineligible candidate, and do not reconstruct causal before/after
effects from a static selection table.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Iterable, Mapping

from .diagnostics import ValidityDiagnosticError


COHORT_SCHEMA_ID = "betelgeuze.docking.p0_validity_cohort/1.0.0"
ZERO_ELIGIBLE_FALLBACK_PROTOCOL = (
    "fail_closed_no_selection_no_invalid_candidate_promotion"
)
COHORT_OBSERVATION_LIMITS = (
    "static_post_hoc_records_are_not_an_online_gate",
    "no_before_after_trajectory_or_rescue_causal_attribution",
    "failure_modes_are_multi_label_and_may_overlap",
    "single_vs_compound_is_unique_blocker_count_not_causal_decomposition",
    "no_ranking_quality_or_proposal_oracle_measurement",
    "zero_eligible_fallback_never_promotes_an_invalid_candidate",
    "no_posebusters_equivalence_claim",
)


def _nonempty_text(value: object, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidityDiagnosticError(
            "invalid_cohort_record",
            f"{name} must be a non-empty string",
        )
    return value.strip()


def _freeze_nested(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType(
            {str(key): _freeze_nested(item) for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_nested(item) for item in value)
    return value


def _jsonable(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


@dataclass(frozen=True)
class CohortRecord:
    """One static candidate outcome with explicit, multi-label blockers."""

    target_id: str
    method_id: str
    candidate_id: str
    eligible: bool
    blockers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        target = _nonempty_text(self.target_id, name="target_id")
        method = _nonempty_text(self.method_id, name="method_id")
        candidate = _nonempty_text(self.candidate_id, name="candidate_id")
        if not isinstance(self.eligible, bool):
            raise ValidityDiagnosticError(
                "invalid_cohort_record",
                "eligible must be a bool",
            )
        raw_blockers = self.blockers
        if isinstance(raw_blockers, str):
            raise ValidityDiagnosticError(
                "invalid_cohort_record",
                "blockers must be an iterable of labels, not a string",
            )
        try:
            blockers = tuple(
                sorted(
                    {
                        _nonempty_text(item, name="blocker")
                        for item in raw_blockers
                    }
                )
            )
        except TypeError as exc:
            raise ValidityDiagnosticError(
                "invalid_cohort_record",
                "blockers must be an iterable of labels",
            ) from exc
        if self.eligible and blockers:
            raise ValidityDiagnosticError(
                "invalid_cohort_record",
                "an eligible candidate cannot carry blockers",
            )
        if not self.eligible and not blockers:
            raise ValidityDiagnosticError(
                "invalid_cohort_record",
                "an ineligible candidate must carry at least one blocker",
            )
        object.__setattr__(self, "target_id", target)
        object.__setattr__(self, "method_id", method)
        object.__setattr__(self, "candidate_id", candidate)
        object.__setattr__(self, "blockers", blockers)

    def to_dict(self) -> dict[str, object]:
        return {
            "target_id": self.target_id,
            "method_id": self.method_id,
            "candidate_id": self.candidate_id,
            "eligible": self.eligible,
            "blockers": list(self.blockers),
        }


@dataclass(frozen=True)
class TargetMethodSummary:
    target_id: str
    method_id: str
    candidate_count: int
    eligible_count: int
    ineligible_count: int
    failure_mode_counts: Mapping[str, int]
    single_failure_count: int
    compound_failure_count: int
    fallback_required: bool

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "failure_mode_counts",
            MappingProxyType(dict(self.failure_mode_counts)),
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "target_id": self.target_id,
            "method_id": self.method_id,
            "candidate_count": self.candidate_count,
            "eligible_count": self.eligible_count,
            "ineligible_count": self.ineligible_count,
            "failure_mode_counts": dict(self.failure_mode_counts),
            "single_failure_count": self.single_failure_count,
            "compound_failure_count": self.compound_failure_count,
            "fallback_required": self.fallback_required,
        }


@dataclass(frozen=True)
class TargetSummary:
    target_id: str
    method_count: int
    candidate_count: int
    eligible_count: int
    ineligible_count: int
    failure_mode_counts: Mapping[str, int]
    single_failure_count: int
    compound_failure_count: int
    fallback_required: bool

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "failure_mode_counts",
            MappingProxyType(dict(self.failure_mode_counts)),
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "target_id": self.target_id,
            "method_count": self.method_count,
            "candidate_count": self.candidate_count,
            "eligible_count": self.eligible_count,
            "ineligible_count": self.ineligible_count,
            "failure_mode_counts": dict(self.failure_mode_counts),
            "single_failure_count": self.single_failure_count,
            "compound_failure_count": self.compound_failure_count,
            "fallback_required": self.fallback_required,
        }


@dataclass(frozen=True)
class ZeroEligibleFallback:
    triggered: bool
    protocol: str = ZERO_ELIGIBLE_FALLBACK_PROTOCOL
    selected_candidate_id: str | None = None
    invalid_promotion_allowed: bool = False
    requires_explicit_owner_review: bool = False
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "triggered": self.triggered,
            "protocol": self.protocol,
            "selected_candidate_id": self.selected_candidate_id,
            "invalid_promotion_allowed": self.invalid_promotion_allowed,
            "requires_explicit_owner_review": (
                self.requires_explicit_owner_review
            ),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class CohortSummary:
    schema_id: str
    candidate_count: int
    eligible_count: int
    ineligible_count: int
    target_count: int
    target_method_count: int
    target_methods: tuple[TargetMethodSummary, ...]
    targets: tuple[TargetSummary, ...]
    failure_mode_counts: Mapping[str, int]
    single_failure_count: int
    compound_failure_count: int
    zero_eligible_targets: tuple[str, ...]
    zero_eligible_target_methods: tuple[str, ...]
    fallback: ZeroEligibleFallback
    observation_limits: tuple[str, ...] = field(
        default_factory=lambda: COHORT_OBSERVATION_LIMITS
    )
    claim_safe: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "failure_mode_counts",
            MappingProxyType(dict(self.failure_mode_counts)),
        )
        object.__setattr__(
            self,
            "observation_limits",
            tuple(self.observation_limits),
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_id": self.schema_id,
            "candidate_count": self.candidate_count,
            "eligible_count": self.eligible_count,
            "ineligible_count": self.ineligible_count,
            "target_count": self.target_count,
            "target_method_count": self.target_method_count,
            "targets": [item.to_dict() for item in self.targets],
            "target_methods": [item.to_dict() for item in self.target_methods],
            "failure_mode_counts": dict(self.failure_mode_counts),
            "single_failure_count": self.single_failure_count,
            "compound_failure_count": self.compound_failure_count,
            "zero_eligible_targets": list(self.zero_eligible_targets),
            "zero_eligible_target_methods": list(
                self.zero_eligible_target_methods
            ),
            "fallback": self.fallback.to_dict(),
            "observation_limits": list(self.observation_limits),
            "claim_safe": False,
        }


def _summarize_records(
    records: Iterable[CohortRecord],
) -> tuple[
    int,
    int,
    int,
    dict[str, int],
    int,
    int,
]:
    candidates = 0
    eligible = 0
    ineligible = 0
    failure_modes: dict[str, int] = {}
    single = 0
    compound = 0
    for record in records:
        if not isinstance(record, CohortRecord):
            raise ValidityDiagnosticError(
                "invalid_cohort_record",
                "cohort records must be CohortRecord instances",
            )
        candidates += 1
        if record.eligible:
            eligible += 1
            continue
        ineligible += 1
        if len(record.blockers) == 1:
            single += 1
        else:
            compound += 1
        for blocker in record.blockers:
            failure_modes[blocker] = failure_modes.get(blocker, 0) + 1
    return (
        candidates,
        eligible,
        ineligible,
        failure_modes,
        single,
        compound,
    )


def summarize_cohort(
    records: Iterable[CohortRecord],
) -> CohortSummary:
    """Summarize per-target and per-target-method failures without ranking."""

    materialized = tuple(records)
    if not materialized:
        raise ValidityDiagnosticError(
            "invalid_cohort_record",
            "cohort records must be non-empty",
        )
    seen_candidates: set[tuple[str, str, str]] = set()
    for record in materialized:
        if not isinstance(record, CohortRecord):
            raise ValidityDiagnosticError(
                "invalid_cohort_record",
                "cohort records must be CohortRecord instances",
            )
        identity = (
            record.target_id,
            record.method_id,
            record.candidate_id,
        )
        if identity in seen_candidates:
            raise ValidityDiagnosticError(
                "invalid_cohort_record",
                "duplicate target/method/candidate identity",
            )
        seen_candidates.add(identity)

    grouped: dict[tuple[str, str], list[CohortRecord]] = {}
    for record in materialized:
        grouped.setdefault(
            (record.target_id, record.method_id),
            [],
        ).append(record)

    target_methods: list[TargetMethodSummary] = []
    target_aggregate: dict[str, list[CohortRecord]] = {}
    for (target_id, method_id), group in sorted(grouped.items()):
        (
            candidates,
            eligible,
            ineligible,
            failure_modes,
            single,
            compound,
        ) = _summarize_records(group)
        target_methods.append(
            TargetMethodSummary(
                target_id=target_id,
                method_id=method_id,
                candidate_count=candidates,
                eligible_count=eligible,
                ineligible_count=ineligible,
                failure_mode_counts=failure_modes,
                single_failure_count=single,
                compound_failure_count=compound,
                fallback_required=eligible == 0,
            )
        )
        target_aggregate.setdefault(target_id, []).extend(group)

    targets: list[TargetSummary] = []
    for target_id, group in sorted(target_aggregate.items()):
        (
            candidates,
            eligible,
            ineligible,
            failure_modes,
            single,
            compound,
        ) = _summarize_records(group)
        targets.append(
            TargetSummary(
                target_id=target_id,
                method_count=len({record.method_id for record in group}),
                candidate_count=candidates,
                eligible_count=eligible,
                ineligible_count=ineligible,
                failure_mode_counts=failure_modes,
                single_failure_count=single,
                compound_failure_count=compound,
                fallback_required=eligible == 0,
            )
        )

    (
        candidate_count,
        eligible_count,
        ineligible_count,
        failure_mode_counts,
        single_failure_count,
        compound_failure_count,
    ) = _summarize_records(materialized)
    zero_targets = tuple(
        item.target_id for item in targets if item.fallback_required
    )
    zero_target_methods = tuple(
        f"{item.target_id}::{item.method_id}"
        for item in target_methods
        if item.fallback_required
    )
    triggered = eligible_count == 0
    fallback = ZeroEligibleFallback(
        triggered=triggered,
        selected_candidate_id=None,
        invalid_promotion_allowed=False,
        requires_explicit_owner_review=triggered,
        reason=(
            "zero_eligible_candidates_in_all_target_methods_fail_closed"
            if triggered
            else "not_applicable_at_least_one_eligible_candidate"
        ),
    )
    return CohortSummary(
        schema_id=COHORT_SCHEMA_ID,
        candidate_count=candidate_count,
        eligible_count=eligible_count,
        ineligible_count=ineligible_count,
        target_count=len(targets),
        target_method_count=len(target_methods),
        target_methods=tuple(target_methods),
        targets=tuple(targets),
        failure_mode_counts=failure_mode_counts,
        single_failure_count=single_failure_count,
        compound_failure_count=compound_failure_count,
        zero_eligible_targets=zero_targets,
        zero_eligible_target_methods=zero_target_methods,
        fallback=fallback,
        observation_limits=COHORT_OBSERVATION_LIMITS,
    )
