"""Types, validation, and stable identity for the W2 P0 global-search module.

This module is an independent, opt-in research surface.  It does not import
the W1/W3 modules or any existing search, placement, refiner, or scorer code.
The only supported inputs are finite synthetic geometric scenes.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar, TypeAlias

SCHEMA_VERSION = "betelgeuze.engine_v2_p0_global_search/1.0.0"
MAX_BUDGET = 4096
MAX_SEED = (1 << 63) - 1
MAX_ATTEMPTS_PER_CANDIDATE = 64
DEFAULT_MAX_ATTEMPTS = 16
DEFAULT_LOCAL_SCALE = 0.2
MAX_REGIONS = 64
MAX_EXCLUSIONS = 256
MAX_STARTS = 64

Vec3: TypeAlias = tuple[float, float, float]
Quat: TypeAlias = tuple[float, float, float, float]


class SearchInputError(ValueError):
    """A typed, fail-closed input error."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


class Strategy(str, Enum):
    """Allocation/sampling strategies compared by this independent module."""

    UNIFORM_SO3 = "uniform_so3"
    ANCHORED_UNIFORM = "anchored_uniform"
    LOW_DISCREPANCY = "low_discrepancy"
    MULTI_START = "multi_start"
    DIVERSE = "diverse"


class CandidateStatus(str, Enum):
    SUCCESS = "success"
    FAILURE = "failure"


class FailureCode(str, Enum):
    CONSTRAINT_EXHAUSTED = "constraint_exhausted"
    NON_FINITE_SAMPLE = "non_finite_sample"


def _is_real(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite_float(value: object, *, name: str) -> float:
    if not _is_real(value):
        raise SearchInputError("invalid_type", f"{name} must be a real number")
    result = float(value)
    if not math.isfinite(result):
        raise SearchInputError("non_finite", f"{name} must be finite")
    return result


def _to_vec3(value: object, *, name: str) -> Vec3:
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise SearchInputError("invalid_vector", f"{name} must contain three numbers")
    return (
        _finite_float(value[0], name=f"{name}[0]"),
        _finite_float(value[1], name=f"{name}[1]"),
        _finite_float(value[2], name=f"{name}[2]"),
    )


def _name(value: object, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SearchInputError("invalid_name", f"{name} must be a non-empty string")
    return value


def _bounded_exact_int(
    value: object, *, name: str, minimum: int, maximum: int
) -> int:
    if type(value) is not int:
        raise SearchInputError("invalid_type", f"{name} must be an exact integer")
    if value < minimum or value > maximum:
        raise SearchInputError(
            "out_of_range", f"{name} must be in [{minimum}, {maximum}]"
        )
    return value


@dataclass(frozen=True, slots=True)
class BoxRegion:
    """Axis-aligned allowed box, with inclusive boundaries."""

    name: str
    low: Vec3
    high: Vec3
    kind: ClassVar[str] = "box"

    def __post_init__(self) -> None:
        name = _name(self.name, name="region.name")
        low = _to_vec3(self.low, name=f"region[{name}].low")
        high = _to_vec3(self.high, name=f"region[{name}].high")
        if any(lo >= hi for lo, hi in zip(low, high)):
            raise SearchInputError(
                "degenerate_region", f"box region {name!r} must have low < high"
            )
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "low", low)
        object.__setattr__(self, "high", high)

    def volume(self) -> float:
        return math.prod(hi - lo for lo, hi in zip(self.low, self.high))

    def contains(self, point: Vec3) -> bool:
        return all(
            lo <= value <= hi
            for value, lo, hi in zip(point, self.low, self.high)
        )

    def bounds(self) -> tuple[Vec3, Vec3]:
        return self.low, self.high


@dataclass(frozen=True, slots=True)
class SphereRegion:
    """Allowed spherical shell, including both radial boundaries."""

    name: str
    center: Vec3
    radius: float
    inner_radius: float = 0.0
    kind: ClassVar[str] = "sphere"

    def __post_init__(self) -> None:
        name = _name(self.name, name="region.name")
        center = _to_vec3(self.center, name=f"region[{name}].center")
        radius = _finite_float(self.radius, name=f"region[{name}].radius")
        inner_radius = _finite_float(
            self.inner_radius, name=f"region[{name}].inner_radius"
        )
        if radius <= 0.0:
            raise SearchInputError(
                "out_of_range", f"sphere region {name!r} radius must be > 0"
            )
        if inner_radius < 0.0:
            raise SearchInputError(
                "out_of_range",
                f"sphere region {name!r} inner_radius must be >= 0",
            )
        if inner_radius >= radius:
            raise SearchInputError(
                "degenerate_region",
                f"sphere region {name!r} must have inner_radius < radius",
            )
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "center", center)
        object.__setattr__(self, "radius", radius)
        object.__setattr__(self, "inner_radius", inner_radius)

    def volume(self) -> float:
        return (4.0 / 3.0) * math.pi * (
            self.radius**3 - self.inner_radius**3
        )

    def contains(self, point: Vec3) -> bool:
        dx = point[0] - self.center[0]
        dy = point[1] - self.center[1]
        dz = point[2] - self.center[2]
        distance = math.sqrt(dx * dx + dy * dy + dz * dz)
        return self.inner_radius <= distance <= self.radius

    def bounds(self) -> tuple[Vec3, Vec3]:
        return (
            (
                self.center[0] - self.radius,
                self.center[1] - self.radius,
                self.center[2] - self.radius,
            ),
            (
                self.center[0] + self.radius,
                self.center[1] + self.radius,
                self.center[2] + self.radius,
            ),
        )


Region: TypeAlias = BoxRegion | SphereRegion


@dataclass(frozen=True, slots=True)
class ExclusionSphere:
    """Forbidden open ball.  Points exactly on its boundary remain allowed."""

    name: str
    center: Vec3
    radius: float

    def __post_init__(self) -> None:
        name = _name(self.name, name="exclusion.name")
        center = _to_vec3(self.center, name=f"exclusion[{name}].center")
        radius = _finite_float(self.radius, name=f"exclusion[{name}].radius")
        if radius <= 0.0:
            raise SearchInputError(
                "out_of_range", f"exclusion {name!r} radius must be > 0"
            )
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "center", center)
        object.__setattr__(self, "radius", radius)

    def blocks(self, point: Vec3) -> bool:
        dx = point[0] - self.center[0]
        dy = point[1] - self.center[1]
        dz = point[2] - self.center[2]
        return dx * dx + dy * dy + dz * dz < self.radius * self.radius


@dataclass(frozen=True, slots=True)
class SearchScene:
    """Union of allowed regions minus exclusion spheres, plus optional starts."""

    regions: tuple[Region, ...]
    exclusions: tuple[ExclusionSphere, ...] = ()
    starts: tuple[Vec3, ...] = ()

    def __post_init__(self) -> None:
        regions = tuple(self.regions)
        exclusions = tuple(self.exclusions)
        starts = tuple(self.starts)
        if not regions:
            raise SearchInputError("empty_regions", "at least one allowed region is required")
        if len(regions) > MAX_REGIONS:
            raise SearchInputError(
                "out_of_range", f"at most {MAX_REGIONS} regions are supported"
            )
        if len(exclusions) > MAX_EXCLUSIONS:
            raise SearchInputError(
                "out_of_range", f"at most {MAX_EXCLUSIONS} exclusions are supported"
            )
        if len(starts) > MAX_STARTS:
            raise SearchInputError(
                "out_of_range", f"at most {MAX_STARTS} starts are supported"
            )
        region_names: set[str] = set()
        normalized_regions: list[Region] = []
        for region in regions:
            if not isinstance(region, (BoxRegion, SphereRegion)):
                raise SearchInputError(
                    "invalid_type", "regions must contain BoxRegion or SphereRegion"
                )
            if region.name in region_names:
                raise SearchInputError(
                    "duplicate_name", f"duplicate region name {region.name!r}"
                )
            region_names.add(region.name)
            normalized_regions.append(region)
        exclusion_names: set[str] = set()
        normalized_exclusions: list[ExclusionSphere] = []
        for exclusion in exclusions:
            if not isinstance(exclusion, ExclusionSphere):
                raise SearchInputError(
                    "invalid_type", "exclusions must contain ExclusionSphere"
                )
            if exclusion.name in exclusion_names:
                raise SearchInputError(
                    "duplicate_name",
                    f"duplicate exclusion name {exclusion.name!r}",
                )
            exclusion_names.add(exclusion.name)
            normalized_exclusions.append(exclusion)
        normalized_starts = tuple(
            _to_vec3(start, name=f"starts[{index}]")
            for index, start in enumerate(starts)
        )
        object.__setattr__(self, "regions", tuple(normalized_regions))
        object.__setattr__(self, "exclusions", tuple(normalized_exclusions))
        object.__setattr__(self, "starts", normalized_starts)
        if not math.isfinite(self.total_volume()) or self.total_volume() <= 0.0:
            raise SearchInputError(
                "non_finite_geometry", "total allowed volume must be finite and > 0"
            )
        if not math.isfinite(self.bbox_diagonal()) or self.bbox_diagonal() <= 0.0:
            raise SearchInputError(
                "non_finite_geometry", "scene bounding diagonal must be finite and > 0"
            )
        for index, start in enumerate(normalized_starts):
            if not self.position_allowed(start):
                raise SearchInputError(
                    "start_not_allowed",
                    f"starts[{index}] is outside the allowed constrained space",
                )

    def position_allowed(self, point: Vec3) -> bool:
        return any(region.contains(point) for region in self.regions) and not any(
            exclusion.blocks(point) for exclusion in self.exclusions
        )

    def region_for_point(self, point: Vec3) -> Region | None:
        for region in self.regions:
            if region.contains(point):
                return region
        return None

    def bounds(self) -> tuple[Vec3, Vec3]:
        lows: list[float] = []
        highs: list[float] = []
        for region in self.regions:
            low, high = region.bounds()
            lows.append(low[0])
            lows.append(low[1])
            lows.append(low[2])
            highs.append(high[0])
            highs.append(high[1])
            highs.append(high[2])
        low_vec = (
            min(lows[0::3]),
            min(lows[1::3]),
            min(lows[2::3]),
        )
        high_vec = (
            max(highs[0::3]),
            max(highs[1::3]),
            max(highs[2::3]),
        )
        return low_vec, high_vec

    def bbox_diagonal(self) -> float:
        low, high = self.bounds()
        return math.sqrt(sum((hi - lo) ** 2 for lo, hi in zip(low, high)))

    def total_volume(self) -> float:
        return sum(region.volume() for region in self.regions)


@dataclass(frozen=True, slots=True)
class SearchSpec:
    """Budget, seed, constraints, and bounded rejection settings."""

    budget: int
    seed: int
    scene: SearchScene
    max_attempts_per_candidate: int = DEFAULT_MAX_ATTEMPTS
    local_scale: float = DEFAULT_LOCAL_SCALE

    def __post_init__(self) -> None:
        budget = _bounded_exact_int(
            self.budget, name="budget", minimum=1, maximum=MAX_BUDGET
        )
        seed = _bounded_exact_int(
            self.seed, name="seed", minimum=0, maximum=MAX_SEED
        )
        if not isinstance(self.scene, SearchScene):
            raise SearchInputError("invalid_type", "scene must be a SearchScene")
        attempts = _bounded_exact_int(
            self.max_attempts_per_candidate,
            name="max_attempts_per_candidate",
            minimum=1,
            maximum=MAX_ATTEMPTS_PER_CANDIDATE,
        )
        local_scale = _finite_float(self.local_scale, name="local_scale")
        if not 0.0 < local_scale <= 1.0:
            raise SearchInputError(
                "out_of_range", "local_scale must be in (0, 1]"
            )
        object.__setattr__(self, "budget", budget)
        object.__setattr__(self, "seed", seed)
        object.__setattr__(
            self, "max_attempts_per_candidate", attempts
        )
        object.__setattr__(self, "local_scale", local_scale)

    def local_radius(self) -> float:
        return self.scene.bbox_diagonal() * self.local_scale


@dataclass(frozen=True, slots=True)
class SearchRequest:
    spec: SearchSpec
    strategy: Strategy

    def __post_init__(self) -> None:
        if not isinstance(self.spec, SearchSpec):
            raise SearchInputError("invalid_type", "spec must be a SearchSpec")
        if not isinstance(self.strategy, Strategy):
            raise SearchInputError("invalid_strategy", "strategy must be a Strategy")

    @property
    def scene_fingerprint_sha256(self) -> str:
        return stable_json_sha256(_scene_projection(self.spec.scene))

    @property
    def spec_fingerprint_sha256(self) -> str:
        return stable_json_sha256(
            {
                "scene_sha256": self.scene_fingerprint_sha256,
                "budget": self.spec.budget,
                "seed": self.spec.seed,
                "max_attempts_per_candidate": self.spec.max_attempts_per_candidate,
                "local_scale": _fhex(self.spec.local_scale),
            }
        )

    @property
    def fingerprint_sha256(self) -> str:
        return stable_json_sha256(
            {
                "schema_version": SCHEMA_VERSION,
                "spec_sha256": self.spec_fingerprint_sha256,
                "strategy": self.strategy.value,
            }
        )


@dataclass(frozen=True, slots=True)
class CandidateFailure:
    code: FailureCode
    message: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, FailureCode):
            raise SearchInputError("invalid_type", "failure code must be a FailureCode")
        if not isinstance(self.message, str) or not self.message:
            raise SearchInputError("invalid_type", "failure message must be non-empty")


@dataclass(frozen=True, slots=True)
class SearchCandidate:
    """One preserved candidate slot, successful or failed."""

    candidate_id: str
    proposal_index: int
    status: CandidateStatus
    strategy: Strategy
    lane: str
    region_name: str
    attempts: int
    position: Vec3 | None
    quaternion: Quat | None
    failure: CandidateFailure | None
    fingerprint_sha256: str

    @property
    def succeeded(self) -> bool:
        return self.status is CandidateStatus.SUCCESS


@dataclass(frozen=True, slots=True)
class SearchResult:
    schema_version: str
    strategy: Strategy
    budget: int
    seed: int
    max_attempts_per_candidate: int
    local_scale: float
    scene_fingerprint_sha256: str
    request_fingerprint_sha256: str
    candidates: tuple[SearchCandidate, ...]
    successful_count: int
    failure_count: int
    failure_code_counts: tuple[tuple[str, int], ...]
    region_success_counts: tuple[tuple[str, int], ...]
    unique_position_count: int
    duplicate_position_count: int
    unique_rotation_count: int
    duplicate_rotation_count: int
    blockers: tuple[str, ...] = field(
        default=(
            "synthetic_fixtures_only",
            "scientific_performance_unknown",
            "not_wired_to_v7_production",
        )
    )

    @property
    def scientific_performance(self) -> str:
        return "UNKNOWN"


@dataclass(frozen=True, slots=True)
class SearchMetrics:
    strategy: Strategy
    budget: int
    successful_count: int
    failure_count: int
    unique_position_count: int
    duplicate_position_count: int
    unique_rotation_count: int
    duplicate_rotation_count: int
    near_duplicate_position_pairs: int
    near_duplicate_rotation_pairs: int
    position_nearest_neighbor_min: float | None
    position_nearest_neighbor_median: float | None
    position_nearest_neighbor_max: float | None
    orientation_nearest_neighbor_min: float | None
    orientation_nearest_neighbor_median: float | None
    orientation_nearest_neighbor_max: float | None
    metrics_sampled: bool
    metric_candidates: int


@dataclass(frozen=True, slots=True)
class StrategyComparison:
    spec_fingerprint_sha256: str
    budget: int
    seed: int
    results: tuple[SearchResult, ...]
    metrics: tuple[SearchMetrics, ...]


def _fhex(value: float) -> str:
    return float(value).hex()


def _region_projection(region: Region) -> dict[str, object]:
    if isinstance(region, BoxRegion):
        return {
            "kind": region.kind,
            "name": region.name,
            "low": [_fhex(value) for value in region.low],
            "high": [_fhex(value) for value in region.high],
        }
    return {
        "kind": region.kind,
        "name": region.name,
        "center": [_fhex(value) for value in region.center],
        "radius": _fhex(region.radius),
        "inner_radius": _fhex(region.inner_radius),
    }


def _scene_projection(scene: SearchScene) -> dict[str, object]:
    return {
        "regions": [_region_projection(region) for region in scene.regions],
        "exclusions": [
            {
                "name": exclusion.name,
                "center": [_fhex(value) for value in exclusion.center],
                "radius": _fhex(exclusion.radius),
            }
            for exclusion in scene.exclusions
        ],
        "starts": [[_fhex(value) for value in start] for start in scene.starts],
    }


def stable_json_sha256(payload: object) -> str:
    """Hash a JSON-compatible payload with sorted keys and compact separators."""

    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
