"""Bounded, deterministic, constraint-aware global proposal search.

This is an independent research module.  It does not call a scorer, refiner,
validity evaluator, MD engine, or any existing docking search pipeline.  It
preserves every budgeted slot, including failures, and never drops slots
silently.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Sequence

from .geometry import (
    _NonFiniteSample,
    _derived_starts,
    _distance,
    _geodesic,
    _low_discrepancy_local_point,
    _low_discrepancy_orientation,
    _low_discrepancy_region_point,
    _uniform_local_point,
    _uniform_orientation,
    _uniform_region_point,
)
from .types import (
    CandidateFailure,
    CandidateStatus,
    FailureCode,
    Quat,
    Region,
    SCHEMA_VERSION,
    SearchCandidate,
    SearchInputError,
    SearchMetrics,
    SearchRequest,
    SearchResult,
    SearchSpec,
    Strategy,
    StrategyComparison,
    Vec3,
    stable_json_sha256,
)

_ANCHOR_FRACTION = 1.0 / 8.0
_LOCAL_FRACTION = 1.0 / 2.0
_ANCHOR_RADIUS_FRACTION = 0.25
NEAR_POSITION_EPSILON = 1.0e-6
NEAR_ROTATION_EPSILON = 1.0e-6
DEFAULT_METRIC_CANDIDATES = 512
MAX_METRIC_CANDIDATES = 2048


@dataclass(frozen=True, slots=True)
class _Slot:
    proposal_index: int
    lane: str
    region: Region
    start: Vec3 | None = None
    radius: float | None = None


def _uses_low_discrepancy(strategy: Strategy) -> bool:
    return strategy in {
        Strategy.LOW_DISCREPANCY,
        Strategy.MULTI_START,
        Strategy.DIVERSE,
    }


def _region_local_radius(spec: SearchSpec, region: Region) -> float:
    low, high = region.bounds()
    diagonal = math.sqrt(sum((hi - lo) ** 2 for lo, hi in zip(low, high)))
    return min(spec.local_radius(), 0.25 * diagonal)


def _region_quota(
    regions: Sequence[Region], count: int, *, minimum_one: bool
) -> tuple[int, ...]:
    region_count = len(regions)
    if count <= 0:
        return (0,) * region_count
    volumes = [region.volume() for region in regions]
    total_volume = sum(volumes)
    if not math.isfinite(total_volume) or total_volume <= 0.0:
        raise SearchInputError(
            "non_finite_geometry", "allowed-region volume is not finite and positive"
        )
    if minimum_one and count >= region_count:
        allocated = [1] * region_count
        remaining = count - region_count
        if remaining:
            raw = [remaining * volume / total_volume for volume in volumes]
            floors = [math.floor(value) for value in raw]
            allocated = [base + floor for base, floor in zip(allocated, floors)]
            leftover = count - sum(allocated)
            order = sorted(
                range(region_count),
                key=lambda index: (-(raw[index] - floors[index]), index),
            )
            for index in order[:leftover]:
                allocated[index] += 1
        return tuple(allocated)
    raw = [count * volume / total_volume for volume in volumes]
    floors = [math.floor(value) for value in raw]
    allocated = list(floors)
    leftover = count - sum(allocated)
    order = sorted(
        range(region_count),
        key=lambda index: (-(raw[index] - floors[index]), index),
    )
    for index in order[:leftover]:
        allocated[index] += 1
    return tuple(allocated)


def _build_slots(request: SearchRequest) -> tuple[_Slot, ...]:
    spec = request.spec
    scene = spec.scene
    strategy = request.strategy
    budget = spec.budget
    region_by_name = {region.name: region for region in scene.regions}
    starts = _derived_starts(scene, spec.seed)
    primary = starts[0] if starts else None
    slots: list[_Slot] = []
    anchor_count = 0
    if (
        strategy in {Strategy.ANCHORED_UNIFORM, Strategy.MULTI_START, Strategy.DIVERSE}
        and primary is not None
    ):
        anchor_count = min(
            budget, max(1, math.ceil(budget * _ANCHOR_FRACTION))
        )
    if primary is not None and anchor_count:
        primary_point, primary_region_name = primary
        anchor_region = region_by_name[primary_region_name]
        anchor_radius = (
            _region_local_radius(spec, anchor_region) * _ANCHOR_RADIUS_FRACTION
        )
        for _ in range(anchor_count):
            slots.append(
                _Slot(
                    proposal_index=len(slots),
                    lane="anchor",
                    region=anchor_region,
                    start=primary_point,
                    radius=anchor_radius,
                )
            )
    if strategy is Strategy.MULTI_START and starts:
        local_end = min(
            budget,
            max(
                anchor_count,
                math.ceil(budget * _LOCAL_FRACTION),
            ),
        )
        for proposal_index in range(anchor_count, local_end):
            start_index = (proposal_index - anchor_count) % len(starts)
            start_point, start_region_name = starts[start_index]
            start_region = region_by_name[start_region_name]
            slots.append(
                _Slot(
                    proposal_index=len(slots),
                    lane=f"local_{start_index}",
                    region=start_region,
                    start=start_point,
                    radius=_region_local_radius(spec, start_region),
                )
            )
    remaining = budget - len(slots)
    quotas = _region_quota(
        scene.regions,
        remaining,
        minimum_one=strategy is Strategy.DIVERSE,
    )
    for region, quota in zip(scene.regions, quotas):
        for _ in range(quota):
            slots.append(
                _Slot(
                    proposal_index=len(slots),
                    lane="global",
                    region=region,
                )
            )
    if len(slots) != budget:
        raise RuntimeError("internal global-search allocation did not preserve budget")
    return tuple(slots)


def _position_for_slot(
    request: SearchRequest, slot: _Slot, attempt: int
) -> Vec3:
    spec = request.spec
    strategy = request.strategy
    domain = f"{strategy.value}:{slot.lane}:{slot.region.name}"
    sequence_index = slot.proposal_index + (attempt - 1) * spec.budget
    if slot.start is None:
        if _uses_low_discrepancy(strategy):
            return _low_discrepancy_region_point(
                slot.region,
                seed=spec.seed,
                domain=domain,
                sequence_index=sequence_index,
            )
        return _uniform_region_point(
            slot.region,
            seed=spec.seed,
            domain=domain,
            proposal_index=slot.proposal_index,
            attempt=attempt,
        )
    radius = slot.radius if slot.radius is not None else spec.local_radius()
    if _uses_low_discrepancy(strategy):
        return _low_discrepancy_local_point(
            slot.start,
            radius,
            seed=spec.seed,
            domain=domain,
            sequence_index=sequence_index,
        )
    return _uniform_local_point(
        slot.start,
        radius,
        seed=spec.seed,
        domain=domain,
        proposal_index=slot.proposal_index,
        attempt=attempt,
    )


def _orientation_for_slot(
    request: SearchRequest, slot: _Slot, attempt: int
) -> Quat:
    spec = request.spec
    strategy = request.strategy
    domain = f"{strategy.value}:{slot.lane}:{slot.region.name}"
    if _uses_low_discrepancy(strategy):
        sequence_index = slot.proposal_index + (attempt - 1) * spec.budget
        return _low_discrepancy_orientation(
            seed=spec.seed,
            domain=domain,
            sequence_index=sequence_index,
        )
    return _uniform_orientation(
        seed=spec.seed,
        domain=domain,
        proposal_index=slot.proposal_index,
        attempt=attempt,
    )


def _all_finite(values: Iterable[float]) -> bool:
    return all(math.isfinite(value) for value in values)


def _sample_slot(
    request: SearchRequest, slot: _Slot
) -> tuple[
    CandidateStatus,
    int,
    Vec3 | None,
    Quat | None,
    CandidateFailure | None,
]:
    spec = request.spec
    max_attempts = spec.max_attempts_per_candidate
    attempt = 0
    for attempt in range(1, max_attempts + 1):
        try:
            position = _position_for_slot(request, slot, attempt)
            if not _all_finite(position):
                raise _NonFiniteSample("sampled position is not finite")
            if not spec.scene.position_allowed(position):
                continue
            quaternion = _orientation_for_slot(request, slot, attempt)
            if not _all_finite(quaternion):
                raise _NonFiniteSample("sampled orientation is not finite")
            return (
                CandidateStatus.SUCCESS,
                attempt,
                position,
                quaternion,
                None,
            )
        except _NonFiniteSample as exc:
            return (
                CandidateStatus.FAILURE,
                attempt,
                None,
                None,
                CandidateFailure(FailureCode.NON_FINITE_SAMPLE, str(exc)),
            )
    return (
        CandidateStatus.FAILURE,
        attempt,
        None,
        None,
        CandidateFailure(
            FailureCode.CONSTRAINT_EXHAUSTED,
            f"no allowed position within {max_attempts} bounded attempts",
        ),
    )


def _candidate_fingerprint(
    *,
    request_fingerprint_sha256: str,
    slot: _Slot,
    status: CandidateStatus,
    attempts: int,
    position: Vec3 | None,
    quaternion: Quat | None,
    failure: CandidateFailure | None,
) -> str:
    payload: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "request_fingerprint_sha256": request_fingerprint_sha256,
        "proposal_index": slot.proposal_index,
        "lane": slot.lane,
        "region_name": slot.region.name,
        "status": status.value,
        "attempts": attempts,
        "position": (
            None
            if position is None
            else [float(value).hex() for value in position]
        ),
        "quaternion": (
            None
            if quaternion is None
            else [float(value).hex() for value in quaternion]
        ),
        "failure_code": None if failure is None else failure.code.value,
    }
    return stable_json_sha256(payload)


def run_global_search(request: SearchRequest) -> SearchResult:
    """Run one fixed-budget global search with bounded rejection.

    Every slot is returned in proposal-index order.  A slot that cannot find an
    allowed sample within ``max_attempts_per_candidate`` is a typed failure row,
    not a dropped row.  No scorer or native/reference coordinate is consulted.
    """

    if not isinstance(request, SearchRequest):
        raise SearchInputError("invalid_type", "request must be a SearchRequest")
    spec = request.spec
    request_fingerprint = request.fingerprint_sha256
    scene_fingerprint = request.scene_fingerprint_sha256
    candidates: list[SearchCandidate] = []
    for slot in _build_slots(request):
        status, attempts, position, quaternion, failure = _sample_slot(
            request, slot
        )
        fingerprint = _candidate_fingerprint(
            request_fingerprint_sha256=request_fingerprint,
            slot=slot,
            status=status,
            attempts=attempts,
            position=position,
            quaternion=quaternion,
            failure=failure,
        )
        candidates.append(
            SearchCandidate(
                candidate_id=f"p0w2-{fingerprint[:20]}",
                proposal_index=slot.proposal_index,
                status=status,
                strategy=request.strategy,
                lane=slot.lane,
                region_name=slot.region.name,
                attempts=attempts,
                position=position,
                quaternion=quaternion,
                failure=failure,
                fingerprint_sha256=fingerprint,
            )
        )
    successes = [candidate for candidate in candidates if candidate.succeeded]
    positions = {
        candidate.position
        for candidate in successes
        if candidate.position is not None
    }
    rotations = {
        candidate.quaternion
        for candidate in successes
        if candidate.quaternion is not None
    }
    failure_counts = Counter(
        candidate.failure.code.value
        for candidate in candidates
        if candidate.failure is not None
    )
    region_counts = Counter(
        candidate.region_name
        for candidate in successes
    )
    return SearchResult(
        schema_version=SCHEMA_VERSION,
        strategy=request.strategy,
        budget=spec.budget,
        seed=spec.seed,
        max_attempts_per_candidate=spec.max_attempts_per_candidate,
        local_scale=spec.local_scale,
        scene_fingerprint_sha256=scene_fingerprint,
        request_fingerprint_sha256=request_fingerprint,
        candidates=tuple(candidates),
        successful_count=len(successes),
        failure_count=len(candidates) - len(successes),
        failure_code_counts=tuple(sorted(failure_counts.items())),
        region_success_counts=tuple(
            (region.name, region_counts.get(region.name, 0))
            for region in spec.scene.regions
        ),
        unique_position_count=len(positions),
        duplicate_position_count=len(successes) - len(positions),
        unique_rotation_count=len(rotations),
        duplicate_rotation_count=len(successes) - len(rotations),
    )


def _metric_indices(count: int, limit: int) -> tuple[int, ...]:
    if count <= limit:
        return tuple(range(count))
    return tuple((index * count) // limit for index in range(limit))


def summarize_search(
    result: SearchResult, *, max_metric_candidates: int = DEFAULT_METRIC_CANDIDATES
) -> SearchMetrics:
    """Compute bounded, scorer-free geometric coverage metrics for a result."""

    if not isinstance(result, SearchResult):
        raise SearchInputError("invalid_type", "result must be a SearchResult")
    if type(max_metric_candidates) is not int:
        raise SearchInputError(
            "invalid_type", "max_metric_candidates must be an exact integer"
        )
    if not 2 <= max_metric_candidates <= MAX_METRIC_CANDIDATES:
        raise SearchInputError(
            "out_of_range",
            f"max_metric_candidates must be in [2, {MAX_METRIC_CANDIDATES}]",
        )
    successes = [
        candidate
        for candidate in result.candidates
        if candidate.succeeded
        and candidate.position is not None
        and candidate.quaternion is not None
    ]
    count = len(successes)
    if count <= 1:
        return SearchMetrics(
            strategy=result.strategy,
            budget=result.budget,
            successful_count=result.successful_count,
            failure_count=result.failure_count,
            unique_position_count=result.unique_position_count,
            duplicate_position_count=result.duplicate_position_count,
            unique_rotation_count=result.unique_rotation_count,
            duplicate_rotation_count=result.duplicate_rotation_count,
            near_duplicate_position_pairs=0,
            near_duplicate_rotation_pairs=0,
            position_nearest_neighbor_min=None,
            position_nearest_neighbor_median=None,
            position_nearest_neighbor_max=None,
            orientation_nearest_neighbor_min=None,
            orientation_nearest_neighbor_median=None,
            orientation_nearest_neighbor_max=None,
            metrics_sampled=False,
            metric_candidates=count,
        )
    indices = _metric_indices(count, max_metric_candidates)
    subset = [successes[index] for index in indices]
    subset_count = len(subset)
    position_min = [math.inf] * subset_count
    orientation_min = [math.inf] * subset_count
    near_positions = 0
    near_rotations = 0
    for first in range(subset_count):
        first_candidate = subset[first]
        assert first_candidate.position is not None
        assert first_candidate.quaternion is not None
        for second in range(first + 1, subset_count):
            second_candidate = subset[second]
            assert second_candidate.position is not None
            assert second_candidate.quaternion is not None
            position_distance = _distance(
                first_candidate.position, second_candidate.position
            )
            orientation_distance = _geodesic(
                first_candidate.quaternion, second_candidate.quaternion
            )
            if position_distance < position_min[first]:
                position_min[first] = position_distance
            if position_distance < position_min[second]:
                position_min[second] = position_distance
            if orientation_distance < orientation_min[first]:
                orientation_min[first] = orientation_distance
            if orientation_distance < orientation_min[second]:
                orientation_min[second] = orientation_distance
            if position_distance < NEAR_POSITION_EPSILON:
                near_positions += 1
            if orientation_distance < NEAR_ROTATION_EPSILON:
                near_rotations += 1
    return SearchMetrics(
        strategy=result.strategy,
        budget=result.budget,
        successful_count=result.successful_count,
        failure_count=result.failure_count,
        unique_position_count=result.unique_position_count,
        duplicate_position_count=result.duplicate_position_count,
        unique_rotation_count=result.unique_rotation_count,
        duplicate_rotation_count=result.duplicate_rotation_count,
        near_duplicate_position_pairs=near_positions,
        near_duplicate_rotation_pairs=near_rotations,
        position_nearest_neighbor_min=min(position_min),
        position_nearest_neighbor_median=float(statistics.median(position_min)),
        position_nearest_neighbor_max=max(position_min),
        orientation_nearest_neighbor_min=min(orientation_min),
        orientation_nearest_neighbor_median=float(statistics.median(orientation_min)),
        orientation_nearest_neighbor_max=max(orientation_min),
        metrics_sampled=subset_count < count,
        metric_candidates=subset_count,
    )


def compare_strategies(
    spec: SearchSpec,
    strategies: Sequence[Strategy] | None = None,
) -> StrategyComparison:
    """Compare allocation strategies at one fixed budget and seed."""

    if not isinstance(spec, SearchSpec):
        raise SearchInputError("invalid_type", "spec must be a SearchSpec")
    selected = tuple(Strategy) if strategies is None else tuple(strategies)
    if not selected:
        raise SearchInputError("empty_strategies", "at least one strategy is required")
    if any(not isinstance(strategy, Strategy) for strategy in selected):
        raise SearchInputError(
            "invalid_strategy", "strategies must contain Strategy values"
        )
    if len(set(selected)) != len(selected):
        raise SearchInputError("duplicate_strategy", "strategy list contains duplicates")
    results: list[SearchResult] = []
    metrics: list[SearchMetrics] = []
    for strategy in selected:
        request = SearchRequest(spec=spec, strategy=strategy)
        result = run_global_search(request)
        results.append(result)
        metrics.append(summarize_search(result))
    reference_request = SearchRequest(spec=spec, strategy=selected[0])
    return StrategyComparison(
        spec_fingerprint_sha256=reference_request.spec_fingerprint_sha256,
        budget=spec.budget,
        seed=spec.seed,
        results=tuple(results),
        metrics=tuple(metrics),
    )
