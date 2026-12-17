"""R7-1C product docking-search connection (opt-in, dry-run first).

This module connects the existing ``DockingPipeline`` / guided-search result
shape to the R7-1C search-stage contract.  It does **not** re-implement search,
refinement, or scoring: a product search callable supplies the rows, the stage
owns coordinate digests and failure denominators, and the connection only
plans, validates and maps.

Execution rules:

* ``dry_run_product_search`` never invokes the runner and reports evaluator
  call count 0.  It checks the plan, the runner seam and the engine identity
  pin, and reports the planned attempt count.
* ``execute_product_search`` requires an explicit :class:`SearchApproval`
  whose request digest and attempt budget match the plan, then refuses any
  returned row that falls outside the approved candidate/seed denominator.
  Missing denominator rows are an error rather than a silent drop.
* Extracting a generation from a pipeline result marks un-refined scored rows
  as ``not_applied``/``scored`` and refinement failures as
  ``refinement_failed``/``not_scored`` so every failure stays in the
  denominator.
* No production default is changed and no native scorer or docking code is
  imported or executed here.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import Callable, Sequence

from .r7_docking_search_stage import (
    GENERATIONS,
    R7DockingSearchError,
    R7SearchNotApprovedError,
    SearchApproval,
    SearchGeneration,
    SearchPoseRecord,
)

CONNECTION_CONTRACT = "r7-1c-product-search-connection/1.0.0"
DRY_RUN_CONTRACT = "r7-1c-product-search-dry-run/1.0.0"
DRY_RUN_READY = "DRY_RUN_READY"
DRY_RUN_BLOCKED = "BLOCKED"
SERIALIZATION_CONTRACT = "r7-1c-product-search-connection-payload/1.0.0"

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class R7DockingSearchConnectionError(R7DockingSearchError):
    """Invalid plan, runner seam or result mapping for the product search."""


def _sha64(value: object, *, name: str) -> str:
    text = str(value or "").strip()
    if text.startswith("sha256:"):
        text = text[7:]
    if not _SHA256.match(text):
        raise R7DockingSearchConnectionError(f"{name} must be a SHA-256 digest")
    return text


def _canonical_sha256(value: object) -> str:
    body = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ProductSearchPlan:
    """Explicit, approved-scope description of one search generation."""

    target_id: str
    generation: str
    request_sha256: str
    engine_identity_sha256: str
    candidate_ids: tuple[str, ...]
    seeds: tuple[int, ...] = (0,)
    max_attempts: int = 0

    def __post_init__(self) -> None:
        target = str(self.target_id or "").strip()
        if not target:
            raise R7DockingSearchConnectionError("target_id must be non-empty")
        object.__setattr__(self, "target_id", target)
        if self.generation not in GENERATIONS:
            raise R7DockingSearchConnectionError("generation must be baseline or relaxed")
        object.__setattr__(
            self, "request_sha256", _sha64(self.request_sha256, name="request_sha256")
        )
        object.__setattr__(
            self,
            "engine_identity_sha256",
            _sha64(self.engine_identity_sha256, name="engine_identity_sha256"),
        )
        candidates = tuple(str(value) for value in self.candidate_ids)
        if not candidates:
            raise R7DockingSearchConnectionError("candidate_ids must be non-empty")
        if any(not value.strip() for value in candidates):
            raise R7DockingSearchConnectionError("candidate_ids must be non-empty strings")
        if len(set(candidates)) != len(candidates):
            raise R7DockingSearchConnectionError("candidate_ids must be unique")
        object.__setattr__(self, "candidate_ids", candidates)
        seeds = tuple(self.seeds)
        if not seeds:
            raise R7DockingSearchConnectionError("seeds must be non-empty")
        for seed in seeds:
            if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
                raise R7DockingSearchConnectionError("seeds must be non-negative ints")
        if len(set(seeds)) != len(seeds):
            raise R7DockingSearchConnectionError("seeds must be unique")
        object.__setattr__(self, "seeds", seeds)
        max_attempts = int(self.max_attempts)
        if max_attempts <= 0:
            raise R7DockingSearchConnectionError("max_attempts must be a positive int")
        if self.planned_attempts > max_attempts:
            raise R7DockingSearchConnectionError(
                "planned attempts exceed the approved max_attempts"
            )
        object.__setattr__(self, "max_attempts", max_attempts)

    @property
    def planned_attempts(self) -> int:
        return len(self.candidate_ids) * len(self.seeds)

    @property
    def planned_keys(self) -> frozenset[tuple[str, int]]:
        return frozenset(
            (candidate, seed)
            for candidate in self.candidate_ids
            for seed in self.seeds
        )

    def payload(self) -> dict[str, object]:
        return {
            "contract": CONNECTION_CONTRACT,
            "target_id": self.target_id,
            "generation": self.generation,
            "request_sha256": self.request_sha256,
            "engine_identity_sha256": self.engine_identity_sha256,
            "candidate_ids": list(self.candidate_ids),
            "seeds": list(self.seeds),
            "planned_attempts": self.planned_attempts,
            "max_attempts": self.max_attempts,
        }

    @property
    def payload_sha256(self) -> str:
        return _canonical_sha256(self.payload())


SearchRunner = Callable[[ProductSearchPlan], Sequence[SearchPoseRecord]]


@dataclass(frozen=True, slots=True)
class ProductSearchDryRun:
    """Result of a dry-run: never more than zero evaluator calls."""

    status: str
    reasons: tuple[str, ...]
    plan_sha256: str
    planned_attempts: int
    evaluator_calls: int = 0
    approval_supplied: bool = False
    expected_engine_identity_sha256: str | None = None
    contract: str = DRY_RUN_CONTRACT

    def __post_init__(self) -> None:
        if self.status not in {DRY_RUN_READY, DRY_RUN_BLOCKED}:
            raise R7DockingSearchConnectionError("invalid dry-run status")
        if self.evaluator_calls != 0:
            raise R7DockingSearchConnectionError("dry-run cannot consume evaluator calls")
        if self.status == DRY_RUN_READY and self.reasons:
            raise R7DockingSearchConnectionError("ready dry-run cannot carry block reasons")
        if self.status == DRY_RUN_BLOCKED and not self.reasons:
            raise R7DockingSearchConnectionError("blocked dry-run requires a reason")

    @property
    def ready(self) -> bool:
        return self.status == DRY_RUN_READY

    def payload(self) -> dict[str, object]:
        return {
            "contract": self.contract,
            "status": self.status,
            "ready": self.ready,
            "reasons": list(self.reasons),
            "plan_sha256": self.plan_sha256,
            "planned_attempts": self.planned_attempts,
            "evaluator_calls": self.evaluator_calls,
            "approval_supplied": self.approval_supplied,
            "expected_engine_identity_sha256": self.expected_engine_identity_sha256,
        }

    @property
    def payload_sha256(self) -> str:
        return _canonical_sha256(self.payload())


def _check_approval(
    plan: ProductSearchPlan,
    approval: SearchApproval | None,
) -> tuple[str, ...]:
    if approval is None:
        return ()
    reasons: list[str] = []
    if not isinstance(approval, SearchApproval):
        return ("approval_not_search_approval",)
    if approval.request_sha256 != plan.request_sha256:
        reasons.append("approval_request_mismatch")
    if approval.max_attempts < plan.planned_attempts:
        reasons.append("approval_attempt_budget_insufficient")
    return tuple(reasons)


def dry_run_product_search(
    plan: ProductSearchPlan,
    *,
    runner: SearchRunner | None,
    expected_engine_identity_sha256: str | None = None,
    approval: SearchApproval | None = None,
) -> ProductSearchDryRun:
    """Validate the connection without invoking ``runner``.

    ``runner`` must already be a callable seam (product search wiring).  The
    dry-run reports whether the plan would be accepted; it never executes
    search or scoring, and it always reports zero evaluator calls.
    """

    if not isinstance(plan, ProductSearchPlan):
        raise R7DockingSearchConnectionError("plan must be ProductSearchPlan")
    reasons: list[str] = []
    if not callable(runner):
        reasons.append("runner_not_callable")
    if expected_engine_identity_sha256 is not None:
        expected = _sha64(
            expected_engine_identity_sha256, name="expected_engine_identity_sha256"
        )
        if expected != plan.engine_identity_sha256:
            reasons.append("engine_identity_mismatch")
    else:
        expected = None
    reasons.extend(_check_approval(plan, approval))
    unique = tuple(dict.fromkeys(reasons))
    return ProductSearchDryRun(
        status=DRY_RUN_READY if not unique else DRY_RUN_BLOCKED,
        reasons=unique,
        plan_sha256=plan.payload_sha256,
        planned_attempts=plan.planned_attempts,
        approval_supplied=approval is not None,
        expected_engine_identity_sha256=expected,
    )


def execute_product_search(
    plan: ProductSearchPlan,
    *,
    runner: SearchRunner,
    approval: SearchApproval | None,
) -> SearchGeneration:
    """Run an approved product search and enforce the approved denominator.

    Without an approval the runner is never called.  Returned rows must stay
    inside the approved ``candidate_ids x seeds`` scope and every approved
    key must appear at least once; otherwise the run is rejected instead of
    silently shrinking the denominator.
    """

    if not isinstance(plan, ProductSearchPlan):
        raise R7DockingSearchConnectionError("plan must be ProductSearchPlan")
    if approval is None:
        raise R7SearchNotApprovedError("product search execution requires an approval")
    if not isinstance(approval, SearchApproval):
        raise R7DockingSearchConnectionError("approval must be SearchApproval")
    if approval.request_sha256 != plan.request_sha256:
        raise R7DockingSearchConnectionError("approval request digest does not match plan")
    if approval.max_attempts < plan.planned_attempts:
        raise R7DockingSearchConnectionError("approval attempt budget is insufficient")
    if not callable(runner):
        raise R7DockingSearchConnectionError("runner must be callable")

    records = tuple(runner(plan))
    for record in records:
        if not isinstance(record, SearchPoseRecord):
            raise R7DockingSearchConnectionError("runner rows must be SearchPoseRecord")
        if record.generation != plan.generation:
            raise R7DockingSearchConnectionError("runner row generation does not match plan")
    seen_keys = {(record.candidate_id, record.seed) for record in records}
    missing = plan.planned_keys - seen_keys
    extra = seen_keys - plan.planned_keys
    if missing:
        raise R7DockingSearchConnectionError(
            f"product search dropped rows from the approved denominator: {sorted(missing)}"
        )
    if extra:
        raise R7DockingSearchConnectionError(
            f"product search returned rows outside the approved denominator: {sorted(extra)}"
        )
    if len(records) > approval.max_attempts:
        raise R7DockingSearchConnectionError(
            "product search exceeded the approved max_attempts"
        )
    return SearchGeneration(
        generation=plan.generation,
        request_sha256=plan.request_sha256,
        engine_identity_sha256=plan.engine_identity_sha256,
        rows=records,
    )


@dataclass(frozen=True, slots=True)
class ProductSearchConnection:
    """Bundles a plan, a runner seam and an identity pin for one generation."""

    plan: ProductSearchPlan
    runner: SearchRunner
    expected_engine_identity_sha256: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.plan, ProductSearchPlan):
            raise R7DockingSearchConnectionError("plan must be ProductSearchPlan")
        if not callable(self.runner):
            raise R7DockingSearchConnectionError("runner must be callable")
        if self.expected_engine_identity_sha256 is not None:
            object.__setattr__(
                self,
                "expected_engine_identity_sha256",
                _sha64(
                    self.expected_engine_identity_sha256,
                    name="expected_engine_identity_sha256",
                ),
            )

    def dry_run(self, approval: SearchApproval | None = None) -> ProductSearchDryRun:
        return dry_run_product_search(
            self.plan,
            runner=self.runner,
            expected_engine_identity_sha256=self.expected_engine_identity_sha256,
            approval=approval,
        )

    def execute(self, approval: SearchApproval | None) -> SearchGeneration:
        if (
            self.expected_engine_identity_sha256 is not None
            and self.expected_engine_identity_sha256 != self.plan.engine_identity_sha256
        ):
            raise R7DockingSearchConnectionError("engine identity pin mismatch")
        return execute_product_search(
            self.plan, runner=self.runner, approval=approval
        )


@dataclass(frozen=True, slots=True)
class SelectedSuccessor:
    """One selected pose as a coordinate carrier (never a score result)."""

    candidate_id: str
    proposal_index: int
    proposal_fingerprint_sha256: str | None
    coordinate_sha256: str | None
    score_status: str

    def payload(self) -> dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "proposal_index": self.proposal_index,
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "coordinate_sha256": self.coordinate_sha256,
            "score_status": self.score_status,
        }


def _search_result_rows(result: object) -> Sequence[object]:
    guided = getattr(result, "guided_search_result", None)
    authenticated = getattr(guided, "authenticated_search_result", None) if guided is not None else None
    search = getattr(authenticated, "search_result", None) if authenticated is not None else None
    if search is None:
        search = getattr(getattr(result, "authenticated_search_result", None), "search_result", None)
    if search is None:
        raise R7DockingSearchConnectionError(
            "result does not expose an authenticated search result"
        )
    rows = getattr(search, "rows", None)
    if rows is None:
        raise R7DockingSearchConnectionError("search result has no rows")
    return tuple(rows)


def _row_seed(row: object, seeds: tuple[int, ...]) -> int:
    proposal = getattr(row, "proposal", None)
    seed = getattr(proposal, "seed", None) if proposal is not None else None
    if seed is None:
        seed = getattr(row, "seed", None)
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        if len(seeds) == 1:
            return seeds[0]
        raise R7DockingSearchConnectionError(
            "pipeline row lacks seed attribution and multiple seeds are planned"
        )
    if seed not in seeds:
        raise R7DockingSearchConnectionError("pipeline row seed is outside planned seeds")
    return seed


def generation_from_pipeline_result(
    result: object,
    *,
    generation: str,
    request_sha256: str,
    engine_identity_sha256: str,
    seeds: tuple[int, ...] = (0,),
    pre_coordinate_resolver: Callable[[object], str | None] | None = None,
) -> SearchGeneration:
    """Map an existing pipeline search result to one R7-1C generation.

    ``result`` is duck-typed so synthetic fixtures in tests use the same shape
    as ``DockingPipelineResultV1``.  Scores are only ever the values reported
    by the search rows; nothing is re-scored.  A succeeded row that skipped
    refinement keeps its reported score; a failed search row is recorded as
    ``search_failed`` with no coordinate digest; a refined row requires a
    pre-refinement coordinate digest from the row or the injected resolver.
    """

    if generation not in GENERATIONS:
        raise R7DockingSearchConnectionError("generation must be baseline or relaxed")
    request = _sha64(request_sha256, name="request_sha256")
    engine = _sha64(engine_identity_sha256, name="engine_identity_sha256")
    seed_values = tuple(seeds)
    if not seed_values:
        raise R7DockingSearchConnectionError("seeds must be non-empty")
    records: list[SearchPoseRecord] = []
    for row in _search_result_rows(result):
        candidate_id = str(getattr(row, "candidate_id", "") or "").strip()
        if not candidate_id:
            raise R7DockingSearchConnectionError("search row lacks candidate_id")
        index = getattr(row, "proposal_index", None)
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise R7DockingSearchConnectionError("search row lacks a valid proposal_index")
        proposal = getattr(row, "proposal", None)
        status = str(getattr(row, "status", "") or "")
        succeeded = bool(getattr(row, "succeeded", status == "success" and proposal is not None))
        refined = bool(getattr(row, "refined", False))
        raw_score = getattr(row, "score", None)
        if succeeded:
            if raw_score is None:
                raise R7DockingSearchConnectionError("succeeded search row has no score")
            score = float(raw_score)
            if not math.isfinite(score):
                raise R7DockingSearchConnectionError("search row score must be finite")
            score_status = "scored"
        else:
            score = 0.0
            score_status = "not_scored"
        if succeeded and proposal is None:
            raise R7DockingSearchConnectionError("succeeded search row has no proposal")
        if succeeded:
            if refined:
                pre = pre_coordinate_resolver(row) if pre_coordinate_resolver else None
                if pre is None:
                    pre = getattr(row, "pre_refinement_coordinate_sha256", None)
                if pre is None:
                    pre = getattr(row, "pre_coordinates_sha256", None)
                if pre is None:
                    raise R7DockingSearchConnectionError(
                        "refined pipeline row lacks a pre-refinement coordinate digest"
                    )
                post_raw = getattr(proposal, "coordinate_fingerprint_sha256", None)
                if post_raw is None:
                    raise R7DockingSearchConnectionError(
                        "refined pipeline row proposal lacks a coordinate digest"
                    )
                post = _sha64(post_raw, name="post coordinate digest")
                pre_sha = _sha64(pre, name="pre coordinate digest")
                refinement_status = "applied"
            else:
                pre_raw = getattr(proposal, "coordinate_fingerprint_sha256", None)
                if pre_raw is None:
                    raise R7DockingSearchConnectionError(
                        "pipeline row proposal lacks a coordinate digest"
                    )
                pre_sha = _sha64(pre_raw, name="pre coordinate digest")
                post = None
                refinement_status = "not_applied"
        else:
            pre_sha = None
            post = None
            refinement_status = "not_applied"
        records.append(
            SearchPoseRecord(
                candidate_id=candidate_id,
                seed=_row_seed(row, seed_values),
                rank=index,
                generation=generation,
                search_status="success" if succeeded else "search_failed",
                refinement_status=refinement_status,
                score=score,
                score_status=score_status,
                pre_coordinates_sha256=pre_sha,
                post_coordinates_sha256=post,
            )
        )
    return SearchGeneration(
        generation=generation,
        request_sha256=request,
        engine_identity_sha256=engine,
        rows=tuple(records),
    )


def selected_successors(result: object) -> tuple[SelectedSuccessor, ...]:
    """Return selected rows as coordinate carriers, never as scores."""

    search = getattr(
        getattr(
            getattr(result, "guided_search_result", None),
            "authenticated_search_result",
            None,
        ),
        "search_result",
        None,
    )
    if search is None:
        rows = _search_result_rows(result)
        top_rows = tuple(row for row in rows if bool(getattr(row, "selection_eligible", False)))
    else:
        top_rows = tuple(getattr(search, "top_rows", ()) or ())
        if not top_rows:
            top_rows = tuple(
                row for row in _search_result_rows(result)
                if bool(getattr(row, "selection_eligible", False))
            )
    carriers: list[SelectedSuccessor] = []
    for row in top_rows:
        candidate_id = str(getattr(row, "candidate_id", "") or "").strip()
        index = getattr(row, "proposal_index", None)
        if not candidate_id or isinstance(index, bool) or not isinstance(index, int):
            raise R7DockingSearchConnectionError("selected row lacks candidate identity")
        proposal = getattr(row, "proposal", None)
        raw_coord = getattr(proposal, "coordinate_fingerprint_sha256", None) if proposal is not None else None
        coord = None if raw_coord is None else _sha64(raw_coord, name="coordinate digest")
        proposal_fp = getattr(row, "result_proposal_fingerprint_sha256", None)
        carrier = SelectedSuccessor(
            candidate_id=candidate_id,
            proposal_index=index,
            proposal_fingerprint_sha256=None if proposal_fp is None else str(proposal_fp),
            coordinate_sha256=coord,
            score_status="scored" if getattr(row, "score", None) is not None else "not_scored",
        )
        carriers.append(carrier)
    return tuple(carriers)


@dataclass(frozen=True, slots=True)
class InternalEvaluatorUpperBound:
    """Upper bound on internal evaluator calls for a search plan."""

    planned_attempts: int
    scorer_calls_per_attempt: int
    evaluator_calls_upper_bound: int

    def payload(self) -> dict[str, object]:
        return {
            "contract": CONNECTION_CONTRACT,
            "planned_attempts": self.planned_attempts,
            "scorer_calls_per_attempt": self.scorer_calls_per_attempt,
            "evaluator_calls_upper_bound": self.evaluator_calls_upper_bound,
        }


def internal_evaluator_upper_bound(
    plan: ProductSearchPlan,
    *,
    scorer_calls_per_attempt: int = 1,
) -> InternalEvaluatorUpperBound:
    """Bound internal search-evaluator calls without running any."""

    if not isinstance(plan, ProductSearchPlan):
        raise R7DockingSearchConnectionError("plan must be ProductSearchPlan")
    if isinstance(scorer_calls_per_attempt, bool) or not isinstance(scorer_calls_per_attempt, int) or scorer_calls_per_attempt <= 0:
        raise R7DockingSearchConnectionError("scorer_calls_per_attempt must be a positive int")
    planned = plan.planned_attempts
    return InternalEvaluatorUpperBound(
        planned_attempts=planned,
        scorer_calls_per_attempt=scorer_calls_per_attempt,
        evaluator_calls_upper_bound=planned * scorer_calls_per_attempt,
    )


__all__ = [
    "CONNECTION_CONTRACT",
    "DRY_RUN_CONTRACT",
    "DRY_RUN_BLOCKED",
    "DRY_RUN_READY",
    "InternalEvaluatorUpperBound",
    "ProductSearchConnection",
    "ProductSearchDryRun",
    "ProductSearchPlan",
    "R7DockingSearchConnectionError",
    "SearchRunner",
    "SelectedSuccessor",
    "dry_run_product_search",
    "execute_product_search",
    "generation_from_pipeline_result",
    "internal_evaluator_upper_bound",
    "selected_successors",
]
