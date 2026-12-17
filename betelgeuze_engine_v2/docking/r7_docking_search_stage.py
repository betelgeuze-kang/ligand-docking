"""R7-1C opt-in docking search stage: generation capture and comparison.

This module owns the *source* structure needed before an actual docking search
is executed (approval for real execution is separate and HOLD as of Wave 5):

* a search callable is injected and refused when an approval artifact is absent,
* each generation (``baseline`` / ``relaxed``) keeps its pre- and post-search
  coordinates and score identity as digests, never re-scoring anything,
* the baseline/successor comparison pairs rows by an explicit contract
  (candidate ID + seed + rank) and preserves every refinement/search failure in
  the denominator instead of dropping it,
* the cost model is a pure function over measured per-call timings.

Nothing here runs docking, minimization, or a scorer, and no production
default changes: the stage is reachable only through :func:`run_search_stage`
with an explicit approval object.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import Callable, Sequence

CONTRACT = "r7-1c-docking-search-stage/1.1.0"
COMPARISON_CONTRACT = "r7-1c-baseline-successor-comparison/1.0.0"
GENERATIONS = ("baseline", "relaxed")
SEARCH_STATUSES = frozenset({"success", "search_failed"})
REFINEMENT_STATUSES = frozenset(
    {"not_applied", "applied", "refinement_failed", "refinement_deferred"}
)
SCORE_STATUSES = frozenset({"scored", "not_scored"})

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class R7DockingSearchError(ValueError):
    """Invalid input to the R7-1C search stage or comparison."""


class R7SearchNotApprovedError(R7DockingSearchError):
    """The stage was asked to execute without an approval artifact."""


def _sha256_hexdigest(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _require_sha(value: object, *, name: str) -> str:
    digest = str(value or "").strip()
    if not _SHA256.match(digest):
        raise R7DockingSearchError(f"{name} must be a lowercase SHA-256")
    return digest


def _require_positive_int(value: object, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise R7DockingSearchError(f"{name} must be a positive int")
    return value


@dataclass(frozen=True, slots=True)
class SearchApproval:
    """Approval artifact for an actual search run (never enabled by default)."""

    approval_sha256: str
    request_sha256: str
    max_attempts: int
    wall_clock_limit_s: float

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "approval_sha256", _require_sha(self.approval_sha256, name="approval_sha256")
        )
        object.__setattr__(
            self, "request_sha256", _require_sha(self.request_sha256, name="request_sha256")
        )
        _require_positive_int(self.max_attempts, name="max_attempts")
        limit = float(self.wall_clock_limit_s)
        if not math.isfinite(limit) or limit <= 0:
            raise R7DockingSearchError("wall_clock_limit_s must be finite and positive")
        object.__setattr__(self, "wall_clock_limit_s", limit)


@dataclass(frozen=True, slots=True)
class SearchPoseRecord:
    """One search pose with pre- and post-search coordinate identity digests.

    ``pre_coordinates_sha256`` is the (receptor-frame) coordinate identity before
    refinement; ``post_coordinates_sha256`` is the identity after refinement when
    it ran. ``score`` and ``score_status`` are only ever those reported by the
    search generation: the comparison never substitutes a score.
    """

    candidate_id: str
    seed: int
    rank: int
    generation: str
    search_status: str
    refinement_status: str
    score: float
    score_status: str
    pre_coordinates_sha256: str | None
    post_coordinates_sha256: str | None = None

    def __post_init__(self) -> None:
        candidate = str(self.candidate_id or "").strip()
        if not candidate:
            raise R7DockingSearchError("candidate_id must be non-empty")
        object.__setattr__(self, "candidate_id", candidate)
        for name in ("seed", "rank"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise R7DockingSearchError(f"{name} must be a non-negative int")
        if self.generation not in GENERATIONS:
            raise R7DockingSearchError("generation must be baseline or relaxed")
        if self.search_status not in SEARCH_STATUSES:
            raise R7DockingSearchError("invalid search_status")
        if self.refinement_status not in REFINEMENT_STATUSES:
            raise R7DockingSearchError("invalid refinement_status")
        if self.score_status not in SCORE_STATUSES:
            raise R7DockingSearchError("invalid score_status")
        score = float(self.score)
        if not math.isfinite(score):
            raise R7DockingSearchError("score must be finite")
        object.__setattr__(self, "score", score)
        pre = self.pre_coordinates_sha256
        if pre is None:
            if self.search_status != "search_failed":
                raise R7DockingSearchError(
                    "successful search rows require pre-search coordinates"
                )
        else:
            pre = _require_sha(pre, name="pre_coordinates_sha256")
            object.__setattr__(self, "pre_coordinates_sha256", pre)
        post = self.post_coordinates_sha256
        if post is not None:
            object.__setattr__(
                self, "post_coordinates_sha256", _require_sha(post, name="post_coordinates_sha256")
            )
        if self.search_status == "search_failed" and self.score_status != "not_scored":
            raise R7DockingSearchError("failed search rows cannot carry a scored status")
        if self.refinement_status == "applied" and post is None:
            raise R7DockingSearchError("applied refinement requires post coordinates")
        if self.refinement_status in {"not_applied", "refinement_failed"}:
            if post is not None:
                raise R7DockingSearchError("non-applied refinement cannot carry post coordinates")
        # 1.1.0: a successful search row that skipped refinement keeps its own
        # reported score (contract allows not_applied + scored); a row whose
        # refinement failed must not appear scored.
        if self.refinement_status == "refinement_failed" and self.score_status == "scored":
            raise R7DockingSearchError(
                "rows with failed refinement cannot be recorded as scored"
            )

    def payload(self) -> dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "seed": self.seed,
            "rank": self.rank,
            "generation": self.generation,
            "search_status": self.search_status,
            "refinement_status": self.refinement_status,
            "score": self.score,
            "score_status": self.score_status,
            "pre_coordinates_sha256": self.pre_coordinates_sha256,
            "post_coordinates_sha256": self.post_coordinates_sha256,
        }

    @property
    def payload_sha256(self) -> str:
        body = json.dumps(self.payload(), sort_keys=True, separators=(",", ":"))
        return _sha256_hexdigest(body)


@dataclass(frozen=True, slots=True)
class SearchGeneration:
    """One search generation (baseline or joint-relaxed) as reported by a search."""

    generation: str
    request_sha256: str
    engine_identity_sha256: str
    rows: tuple[SearchPoseRecord, ...]

    def __post_init__(self) -> None:
        if self.generation not in GENERATIONS:
            raise R7DockingSearchError("generation must be baseline or relaxed")
        object.__setattr__(
            self, "request_sha256", _require_sha(self.request_sha256, name="request_sha256")
        )
        object.__setattr__(
            self,
            "engine_identity_sha256",
            _require_sha(self.engine_identity_sha256, name="engine_identity_sha256"),
        )
        records = tuple(self.rows)
        seen: set[tuple[str, int, int]] = set()
        for record in records:
            if not isinstance(record, SearchPoseRecord):
                raise R7DockingSearchError("rows must be SearchPoseRecord")
            if record.generation != self.generation:
                raise R7DockingSearchError("row generation does not match its generation")
            key = (record.candidate_id, record.seed, record.rank)
            if key in seen:
                raise R7DockingSearchError(f"duplicate search row {key}")
            seen.add(key)
        object.__setattr__(self, "rows", records)

    def payload(self) -> dict[str, object]:
        return {
            "contract": CONTRACT,
            "generation": self.generation,
            "request_sha256": self.request_sha256,
            "engine_identity_sha256": self.engine_identity_sha256,
            "rows": [record.payload() for record in self.rows],
        }

    @property
    def payload_sha256(self) -> str:
        body = json.dumps(self.payload(), sort_keys=True, separators=(",", ":"))
        return _sha256_hexdigest(body)


SearchCallable = Callable[[str, SearchApproval], Sequence[SearchPoseRecord]]


def run_search_stage(
    search: SearchCallable,
    *,
    generation: str,
    request_sha256: str,
    engine_identity_sha256: str,
    approval: SearchApproval | None,
) -> SearchGeneration:
    """Execute ``search`` only when an approval artifact is supplied.

    The search callable is the seam for real docking later; this module never
    imports an engine. Without ``approval`` the callable is not invoked at all.
    """

    if approval is None:
        raise R7SearchNotApprovedError("search execution requires an approval artifact")
    if not callable(search):
        raise R7DockingSearchError("search must be callable")
    if generation not in GENERATIONS:
        raise R7DockingSearchError("generation must be baseline or relaxed")
    records = tuple(search(generation, approval))
    if len(records) > approval.max_attempts:
        raise R7DockingSearchError(
            "search returned more attempts than the approval allows"
        )
    return SearchGeneration(
        generation=generation,
        request_sha256=request_sha256,
        engine_identity_sha256=engine_identity_sha256,
        rows=records,
    )


@dataclass(frozen=True, slots=True)
class PairedSearchCandidate:
    """One baseline/relaxed pair plus every failure that kept it from pairing."""

    candidate_id: str
    seed: int
    rank: int
    baseline: SearchPoseRecord | None
    relaxed: SearchPoseRecord | None
    status: str

    def __post_init__(self) -> None:
        if self.status not in {"paired", "baseline_only", "relaxed_only", "search_failed"}:
            raise R7DockingSearchError("invalid paired candidate status")
        if self.status == "paired" and (self.baseline is None or self.relaxed is None):
            raise R7DockingSearchError("paired status requires both records")


@dataclass(frozen=True, slots=True)
class BaselineSuccessorComparison:
    """Pairing of two search generations with explicit denominators."""

    baseline_sha256: str
    relaxed_sha256: str
    pairs: tuple[PairedSearchCandidate, ...]
    pairing_contract: str = COMPARISON_CONTRACT

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "baseline_sha256", _require_sha(self.baseline_sha256, name="baseline_sha256")
        )
        object.__setattr__(
            self, "relaxed_sha256", _require_sha(self.relaxed_sha256, name="relaxed_sha256")
        )
        pairs = tuple(self.pairs)
        if not pairs:
            raise R7DockingSearchError("comparison requires at least one pair")
        keys: set[tuple[str, int, int]] = set()
        for pair in pairs:
            if not isinstance(pair, PairedSearchCandidate):
                raise R7DockingSearchError("pairs must be PairedSearchCandidate")
            key = (pair.candidate_id, pair.seed, pair.rank)
            if key in keys:
                raise R7DockingSearchError(f"duplicate comparison pair {key}")
            keys.add(key)
            for record in (pair.baseline, pair.relaxed):
                if record is not None and record.score_status == "scored":
                    if record.score in (math.inf, -math.inf):
                        raise R7DockingSearchError("scored rows must be finite")
        object.__setattr__(self, "pairs", pairs)

    @property
    def counts(self) -> dict[str, int]:
        counters = {
            "paired": 0,
            "baseline_only": 0,
            "relaxed_only": 0,
            "search_failed": 0,
        }
        for pair in self.pairs:
            counters[pair.status] += 1
        counters["total"] = len(self.pairs)
        counters["baseline_rows"] = sum(
            pair.baseline is not None for pair in self.pairs
        )
        counters["relaxed_rows"] = sum(
            pair.relaxed is not None for pair in self.pairs
        )
        counters["paired_scored"] = sum(
            pair.status == "paired"
            and pair.baseline is not None
            and pair.relaxed is not None
            and pair.baseline.score_status == "scored"
            and pair.relaxed.score_status == "scored"
            for pair in self.pairs
        )
        counters["refinement_failed"] = sum(
            (pair.baseline is not None and pair.baseline.refinement_status == "refinement_failed")
            or (pair.relaxed is not None and pair.relaxed.refinement_status == "refinement_failed")
            for pair in self.pairs
        )
        return counters

    def payload(self) -> dict[str, object]:
        return {
            "contract": self.pairing_contract,
            "baseline_sha256": self.baseline_sha256,
            "relaxed_sha256": self.relaxed_sha256,
            "counts": self.counts,
            "pairs": [
                {
                    "candidate_id": pair.candidate_id,
                    "seed": pair.seed,
                    "rank": pair.rank,
                    "status": pair.status,
                    "baseline_sha256": None
                    if pair.baseline is None
                    else pair.baseline.payload_sha256,
                    "relaxed_sha256": None
                    if pair.relaxed is None
                    else pair.relaxed.payload_sha256,
                }
                for pair in self.pairs
            ],
        }

    @property
    def payload_sha256(self) -> str:
        body = json.dumps(self.payload(), sort_keys=True, separators=(",", ":"))
        return _sha256_hexdigest(body)


def build_baseline_successor_comparison(
    baseline: SearchGeneration,
    relaxed: SearchGeneration,
) -> BaselineSuccessorComparison:
    """Pair rows by (candidate_id, seed, rank), preserving every failure row.

    Rows that exist in only one generation are kept with their status rather
    than dropped; duplicate keys are rejected by :class:`SearchGeneration`. A
    relaxed row whose search failed is reported as ``search_failed`` so the
    failure stays in the denominator.
    """

    if not isinstance(baseline, SearchGeneration):
        raise R7DockingSearchError("baseline must be SearchGeneration")
    if not isinstance(relaxed, SearchGeneration):
        raise R7DockingSearchError("relaxed must be SearchGeneration")
    if baseline.generation != "baseline" or relaxed.generation != "relaxed":
        raise R7DockingSearchError("comparison requires baseline and relaxed generations")
    keys = sorted(
        {(r.candidate_id, r.seed, r.rank) for r in baseline.rows}
        | {(r.candidate_id, r.seed, r.rank) for r in relaxed.rows}
    )
    base_by_key = {(r.candidate_id, r.seed, r.rank): r for r in baseline.rows}
    relaxed_by_key = {(r.candidate_id, r.seed, r.rank): r for r in relaxed.rows}
    pairs: list[PairedSearchCandidate] = []
    for key in keys:
        base = base_by_key.get(key)
        rel = relaxed_by_key.get(key)
        if base is not None and base.search_status == "search_failed":
            status = "search_failed"
        elif rel is not None and rel.search_status == "search_failed":
            status = "search_failed"
        elif base is not None and rel is not None:
            status = "paired"
        elif base is not None:
            status = "baseline_only"
        else:
            status = "relaxed_only"
        pairs.append(
            PairedSearchCandidate(
                candidate_id=key[0],
                seed=key[1],
                rank=key[2],
                baseline=base,
                relaxed=rel,
                status=status,
            )
        )
    return BaselineSuccessorComparison(
        baseline_sha256=baseline.payload_sha256,
        relaxed_sha256=relaxed.payload_sha256,
        pairs=tuple(pairs),
    )


@dataclass(frozen=True, slots=True)
class SearchCostEstimate:
    """Cost model over measured per-attempt timings (seconds)."""

    measured_attempt_seconds: tuple[float, ...]
    planned_attempts: int
    overhead_seconds: float = 0.0

    def __post_init__(self) -> None:
        samples = tuple(float(value) for value in self.measured_attempt_seconds)
        if not samples:
            raise R7DockingSearchError("cost estimate needs at least one measured attempt")
        for value in samples:
            if not math.isfinite(value) or value < 0:
                raise R7DockingSearchError("measured attempt seconds must be finite and >= 0")
        _require_positive_int(self.planned_attempts, name="planned_attempts")
        overhead = float(self.overhead_seconds)
        if not math.isfinite(overhead) or overhead < 0:
            raise R7DockingSearchError("overhead_seconds must be finite and >= 0")
        object.__setattr__(self, "measured_attempt_seconds", samples)
        object.__setattr__(self, "overhead_seconds", overhead)

    @property
    def p50_attempt_seconds(self) -> float:
        ordered = sorted(self.measured_attempt_seconds)
        middle = len(ordered) // 2
        if len(ordered) % 2:
            return ordered[middle]
        return (ordered[middle - 1] + ordered[middle]) / 2.0

    @property
    def estimated_seconds(self) -> float:
        return self.p50_attempt_seconds * self.planned_attempts + self.overhead_seconds

    def payload(self) -> dict[str, object]:
        return {
            "contract": CONTRACT,
            "measured_attempts": len(self.measured_attempt_seconds),
            "p50_attempt_seconds": self.p50_attempt_seconds,
            "planned_attempts": self.planned_attempts,
            "overhead_seconds": self.overhead_seconds,
            "estimated_seconds": self.estimated_seconds,
        }
