"""Deterministic SO(3) and constrained-position sampling.

All randomness is counter-based SHA-256; no process-global RNG, NumPy RNG, or
Python hash seed participates.  Quaternions use (w, x, y, z) order and are
canonicalized so w >= 0.  Low-discrepancy points use Halton coordinates and a
Hopf map onto unit quaternions.
"""

from __future__ import annotations

import hashlib
import math
from typing import Iterable

from .types import (
    BoxRegion,
    Quat,
    Region,
    SearchInputError,
    SearchScene,
    SphereRegion,
    Vec3,
)

_HALTON_BASES = (2, 3, 5)
_TWO_POW_64 = 18_446_744_073_709_551_616.0
_TWO_PI = 2.0 * math.pi


class _NonFiniteSample(RuntimeError):
    """Internal guard for a sampler that would emit NaN/Inf."""


def _counter_u01(
    *,
    seed: int,
    domain: str,
    proposal_index: int,
    attempt: int,
    draw: int,
) -> float:
    material = (
        f"betelgeuze.p0_search.counter/1.0.0|{seed}|{domain}|"
        f"{proposal_index}|{attempt}|{draw}"
    ).encode("utf-8")
    digest = hashlib.sha256(material).digest()
    return (int.from_bytes(digest[:8], "big") + 0.5) / _TWO_POW_64


def _finite(value: float, *, name: str) -> float:
    if not math.isfinite(value):
        raise _NonFiniteSample(f"{name} is not finite")
    return value


def _finite_vec3(values: tuple[float, float, float]) -> Vec3:
    return (
        _finite(values[0], name="position[0]"),
        _finite(values[1], name="position[1]"),
        _finite(values[2], name="position[2]"),
    )


def _radical_inverse(index: int, base: int) -> float:
    if index < 0:
        raise SearchInputError("out_of_range", "Halton index must be >= 0")
    if index == 0:
        return 0.0
    value = 0.0
    fraction = 1.0 / base
    current = index
    while current:
        current, digit = divmod(current, base)
        value += digit * fraction
        fraction /= base
    return value


def _halton_shift(seed: int, domain: str) -> tuple[float, float, float]:
    return (
        _counter_u01(
            seed=seed,
            domain=f"shift:{domain}",
            proposal_index=0,
            attempt=0,
            draw=0,
        ),
        _counter_u01(
            seed=seed,
            domain=f"shift:{domain}",
            proposal_index=0,
            attempt=0,
            draw=1,
        ),
        _counter_u01(
            seed=seed,
            domain=f"shift:{domain}",
            proposal_index=0,
            attempt=0,
            draw=2,
        ),
    )


def _halton_point(
    sequence_index: int, shift: tuple[float, float, float]
) -> tuple[float, float, float]:
    if sequence_index < 0:
        raise SearchInputError("out_of_range", "sequence index must be >= 0")
    return tuple(
        (_radical_inverse(sequence_index + 1, base) + offset) % 1.0
        for base, offset in zip(_HALTON_BASES, shift)
    )  # type: ignore[return-value]


def _canonical_quaternion(quaternion: Quat) -> Quat:
    w, x, y, z = quaternion
    flip = w < 0.0
    if w == 0.0:
        for component in (x, y, z):
            if component < 0.0:
                flip = True
                break
            if component > 0.0:
                break
    if flip:
        w, x, y, z = -w, -x, -y, -z
    # Canonicalization must be representation-stable too: adding +0.0 turns
    # signed zeros into +0.0, so q and -q have identical JSON/hex identities.
    return (w + 0.0, x + 0.0, y + 0.0, z + 0.0)


def _normalize_quaternion(quaternion: Quat) -> Quat:
    norm = math.sqrt(sum(component * component for component in quaternion))
    if not math.isfinite(norm) or norm <= 1.0e-15:
        raise _NonFiniteSample("quaternion norm is degenerate")
    normalized = (
        quaternion[0] / norm,
        quaternion[1] / norm,
        quaternion[2] / norm,
        quaternion[3] / norm,
    )
    return _canonical_quaternion(normalized)


def _haar_quaternion(u: tuple[float, float, float]) -> Quat:
    """Shoemake uniform-Haar quaternion from three uniforms in [0, 1)."""

    u1, u2, u3 = u
    first = math.sqrt(max(0.0, 1.0 - u1))
    second = math.sqrt(max(0.0, u1))
    quaternion = (
        first * math.sin(_TWO_PI * u2),
        first * math.cos(_TWO_PI * u2),
        second * math.sin(_TWO_PI * u3),
        second * math.cos(_TWO_PI * u3),
    )
    return _normalize_quaternion(quaternion)


def _hopf_quaternion(u: tuple[float, float, float]) -> Quat:
    """Hopf-fibration quaternion from three low-discrepancy uniforms."""

    u1, u2, u3 = u
    first = math.sqrt(max(0.0, 1.0 - u1))
    second = math.sqrt(max(0.0, u1))
    quaternion = (
        first * math.cos(_TWO_PI * u2),
        first * math.sin(_TWO_PI * u2),
        second * math.cos(_TWO_PI * u3),
        second * math.sin(_TWO_PI * u3),
    )
    return _normalize_quaternion(quaternion)


def _uniform_orientation(
    *, seed: int, domain: str, proposal_index: int, attempt: int
) -> Quat:
    values = tuple(
        _counter_u01(
            seed=seed,
            domain=f"orientation:{domain}",
            proposal_index=proposal_index,
            attempt=attempt,
            draw=draw,
        )
        for draw in range(3)
    )
    return _haar_quaternion(values)  # type: ignore[arg-type]


def _low_discrepancy_orientation(
    *, seed: int, domain: str, sequence_index: int
) -> Quat:
    shift = _halton_shift(seed, f"orientation:{domain}")
    return _hopf_quaternion(_halton_point(sequence_index, shift))


def quaternion_to_rotation_matrix(quaternion: Quat) -> tuple[Vec3, Vec3, Vec3]:
    """Return a row-major rotation matrix for a finite non-zero quaternion."""

    if (
        not isinstance(quaternion, (tuple, list))
        or len(quaternion) != 4
        or any(
            not isinstance(value, (int, float)) or isinstance(value, bool)
            for value in quaternion
        )
    ):
        raise SearchInputError("invalid_quaternion", "quaternion must contain four numbers")
    values = tuple(float(value) for value in quaternion)
    if not all(math.isfinite(value) for value in values):
        raise SearchInputError("non_finite", "quaternion must be finite")
    norm_squared = sum(value * value for value in values)
    if norm_squared <= 1.0e-30:
        raise SearchInputError("invalid_quaternion", "quaternion must be non-zero")
    scale = 1.0 / math.sqrt(norm_squared)
    w, x, y, z = (value * scale for value in values)
    return (
        (
            1.0 - 2.0 * (y * y + z * z),
            2.0 * (x * y - w * z),
            2.0 * (x * z + w * y),
        ),
        (
            2.0 * (x * y + w * z),
            1.0 - 2.0 * (x * x + z * z),
            2.0 * (y * z - w * x),
        ),
        (
            2.0 * (x * z - w * y),
            2.0 * (y * z + w * x),
            1.0 - 2.0 * (x * x + y * y),
        ),
    )


def quaternion_geodesic_distance(first: Quat, second: Quat) -> float:
    """Angle in radians between two proper rotations (quaternion double cover)."""

    for name, quaternion in (("first", first), ("second", second)):
        if (
            not isinstance(quaternion, (tuple, list))
            or len(quaternion) != 4
            or any(
                not isinstance(value, (int, float)) or isinstance(value, bool)
                for value in quaternion
            )
        ):
            raise SearchInputError(
                "invalid_quaternion", f"{name} quaternion must contain four numbers"
            )
        if not all(math.isfinite(float(value)) for value in quaternion):
            raise SearchInputError("non_finite", f"{name} quaternion must be finite")
    first_norm = math.sqrt(sum(float(value) ** 2 for value in first))
    second_norm = math.sqrt(sum(float(value) ** 2 for value in second))
    if first_norm <= 1.0e-15 or second_norm <= 1.0e-15:
        raise SearchInputError("invalid_quaternion", "quaternion must be non-zero")
    dot = abs(
        sum(float(a) * float(b) for a, b in zip(first, second))
        / (first_norm * second_norm)
    )
    dot = min(1.0, max(0.0, dot))
    # Non-unit q and -q can produce dot=1-1ulp; acos() would turn that into a
    # spurious nonzero angle.  Treat that round-off band as the same rotation.
    if dot >= 1.0 - 1.0e-15:
        return 0.0
    return 2.0 * math.acos(dot)


def _geodesic(first: Quat, second: Quat) -> float:
    dot = abs(
        first[0] * second[0]
        + first[1] * second[1]
        + first[2] * second[2]
        + first[3] * second[3]
    )
    return 2.0 * math.acos(min(1.0, max(0.0, dot)))


def _distance(first: Vec3, second: Vec3) -> float:
    return math.sqrt(
        (first[0] - second[0]) ** 2
        + (first[1] - second[1]) ** 2
        + (first[2] - second[2]) ** 2
    )


def _unit_ball_from_uniforms(
    u: tuple[float, float, float],
) -> Vec3:
    radial = u[0] ** (1.0 / 3.0)
    z = 2.0 * u[1] - 1.0
    rho = math.sqrt(max(0.0, 1.0 - z * z))
    angle = _TWO_PI * u[2]
    return (
        radial * rho * math.cos(angle),
        radial * rho * math.sin(angle),
        radial * z,
    )


def _region_point_from_unit(region: Region, u: tuple[float, float, float]) -> Vec3:
    if isinstance(region, BoxRegion):
        return _finite_vec3(
            tuple(
                lo + value * (hi - lo)
                for value, lo, hi in zip(u, region.low, region.high)
            )  # type: ignore[return-value]
        )
    if isinstance(region, SphereRegion):
        inner3 = region.inner_radius**3
        outer3 = region.radius**3
        radial = (inner3 + u[0] * (outer3 - inner3)) ** (1.0 / 3.0)
        z = 1.0 - 2.0 * u[1]
        rho = math.sqrt(max(0.0, 1.0 - z * z))
        angle = _TWO_PI * u[2]
        return _finite_vec3(
            (
                region.center[0] + radial * rho * math.cos(angle),
                region.center[1] + radial * rho * math.sin(angle),
                region.center[2] + radial * z,
            )
        )
    raise SearchInputError("invalid_type", "unsupported region type")


def _uniform_region_point(
    region: Region,
    *,
    seed: int,
    domain: str,
    proposal_index: int,
    attempt: int,
) -> Vec3:
    values = tuple(
        _counter_u01(
            seed=seed,
            domain=f"position:{domain}",
            proposal_index=proposal_index,
            attempt=attempt,
            draw=draw,
        )
        for draw in range(3)
    )
    return _region_point_from_unit(region, values)  # type: ignore[arg-type]


def _low_discrepancy_region_point(
    region: Region,
    *,
    seed: int,
    domain: str,
    sequence_index: int,
) -> Vec3:
    shift = _halton_shift(seed, f"position:{domain}")
    return _region_point_from_unit(region, _halton_point(sequence_index, shift))


def _uniform_local_point(
    start: Vec3,
    radius: float,
    *,
    seed: int,
    domain: str,
    proposal_index: int,
    attempt: int,
) -> Vec3:
    values = tuple(
        _counter_u01(
            seed=seed,
            domain=f"position:{domain}",
            proposal_index=proposal_index,
            attempt=attempt,
            draw=draw,
        )
        for draw in range(3)
    )
    unit = _unit_ball_from_uniforms(values)  # type: ignore[arg-type]
    return _finite_vec3(
        (
            start[0] + radius * unit[0],
            start[1] + radius * unit[1],
            start[2] + radius * unit[2],
        )
    )


def _low_discrepancy_local_point(
    start: Vec3,
    radius: float,
    *,
    seed: int,
    domain: str,
    sequence_index: int,
) -> Vec3:
    shift = _halton_shift(seed, f"position:{domain}")
    unit = _unit_ball_from_uniforms(_halton_point(sequence_index, shift))
    return _finite_vec3(
        (
            start[0] + radius * unit[0],
            start[1] + radius * unit[1],
            start[2] + radius * unit[2],
        )
    )


def _derived_starts(scene: SearchScene, seed: int) -> tuple[tuple[Vec3, str], ...]:
    """Derive bounded deterministic starts if the caller supplied none.

    User-supplied starts are already validated.  Derived starts include the
    region center when allowed plus three low-discrepancy interior points when
    they satisfy the external constraints.  No unbounded search is performed.
    """

    if scene.starts:
        result: list[tuple[Vec3, str]] = []
        for start in scene.starts:
            region = scene.region_for_point(start)
            if region is None:
                raise SearchInputError(
                    "start_not_allowed", "validated start has no owning region"
                )
            result.append((start, region.name))
        return tuple(result)
    starts: list[tuple[Vec3, str]] = []
    for region in scene.regions:
        candidates: list[Vec3] = []
        if isinstance(region, BoxRegion):
            center = tuple(
                (lo + hi) * 0.5 for lo, hi in zip(region.low, region.high)
            )
        else:
            center = region.center
        candidates.append(center)  # type: ignore[arg-type]
        shift = _halton_shift(seed, f"start:{region.name}")
        for index in range(3):
            u = _halton_point(index, shift)
            candidates.append(_region_point_from_unit(region, u))
        seen: set[Vec3] = set()
        for candidate in candidates:
            finite_candidate = _finite_vec3(candidate)
            if (
                finite_candidate not in seen
                and scene.position_allowed(finite_candidate)
            ):
                seen.add(finite_candidate)
                starts.append((finite_candidate, region.name))
    return tuple(starts)


def _halton_bases() -> Iterable[int]:
    return _HALTON_BASES
