"""Receipt-bound torsion contact rescue layered after rigid V6 refinement.

The refiner deliberately reuses the authority-proven torsion tree.  It does
not perceive new chemistry, alter ring bonds, consult PoseBusters/RMSD, or
replace the retained source lane.  A torsion move is accepted only when a
bounded receptor-plus-internal quartic-overlap objective strictly decreases
without increasing its receptor component.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import json
import math
import os

import numpy as np
from types import MappingProxyType
from typing import Mapping, Sequence, cast

import torch

from betelgeuze_engine_v2.molecular import AllAtomSystem, canonical_system_sha256

from .authority import AuthenticatedDockingProblem
from .contact_validity import ElementAwarePoseValidityContext, VdwContactPolicy
from .identity import coordinate_fingerprint
from .development_lineage import DevelopmentObserver, emit_coordinate_snapshot
from .guided_placement import (
    SourcePairedTorsionRescueAllocation,
    SourcePairedTorsionRescuePolicy,
    SourcePairedTorsionRescueProposalReceipt,
    _torsion_metadata_sha256,
)
from .interaction_refinement import (
    ClashReliefRefinementError,
    InteractionAwareRigidClearanceConfigV4,
    InteractionAwareRigidConfigV2,
    InteractionAwareRigidConfigV3,
    InteractionAwareRigidHybridClearanceEnsembleRefinerV6,
)
from .proposals import DockingProposal
from .validity import POSE_VALIDITY_RECEPTOR_COORDINATES_SCHEMA_ID


INTERACTION_AWARE_TORSION_CONTACT_CONFIG_V7_SCHEMA_ID = (
    "betelgeuze.engine_v2_interaction_aware_torsion_contact_config/7.0.0"
)
INTERACTION_AWARE_TORSION_CONTACT_REFINER_V7_ID = (
    "betelgeuze.engine_v2_interaction_aware_torsion_contact_refiner"
)
INTERACTION_AWARE_TORSION_CONTACT_REFINER_V7_VERSION = "7.0.0"
INTERACTION_AWARE_TORSION_CONTACT_RECEIPT_V7_SCHEMA_ID = (
    "betelgeuze.engine_v2_interaction_aware_torsion_contact_receipt/7.0.0"
)
INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_CONFIG_SCHEMA_ID = (
    "betelgeuze.engine_v2_source_paired_torsion_rescue_refiner_config/1.0.0"
)
INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_REFINER_ID = (
    "betelgeuze.engine_v2_source_paired_torsion_rescue_refiner"
)
INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_REFINER_VERSION = "1.0.0"
INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_RECEIPT_V1_SCHEMA_ID = (
    "betelgeuze.engine_v2_source_paired_torsion_rescue_receipt/1.0.0"
)
INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_RECEIPT_SCHEMA_ID = (
    "betelgeuze.engine_v2_source_paired_torsion_rescue_receipt/1.1.0"
)
SOURCE_PAIRED_TORSION_RESCUE_ACTIVATION_SNAPSHOT_SCHEMA_ID = (
    "betelgeuze.engine_v2_source_paired_torsion_rescue_activation_snapshot/1.2.0"
)
MAX_SOURCE_PAIRED_TORSION_RESCUE_VARIANTS = 4
SOURCE_PAIRED_TORSION_RESCUE_CANDIDATE_COUNT = 64
MAX_RECEPTOR_CLEARANCE_PAIR_COUNT = 1_000_000
SOURCE_PAIRED_TORSION_RESCUE_VDW_CONTACT_POLICY_SHA256 = (
    VdwContactPolicy().fingerprint_sha256
)
INTERACTION_AWARE_TORSION_CLEARANCE_CONFIG_V8_SCHEMA_ID = (
    "betelgeuze.engine_v2_interaction_aware_torsion_clearance_config/8.0.0"
)
INTERACTION_AWARE_TORSION_CLEARANCE_REFINER_V8_ID = (
    "betelgeuze.engine_v2_interaction_aware_torsion_clearance_refiner"
)
INTERACTION_AWARE_TORSION_CLEARANCE_REFINER_V8_VERSION = "8.0.0"
INTERACTION_AWARE_TORSION_CLEARANCE_RECEIPT_V8_SCHEMA_ID = (
    "betelgeuze.engine_v2_interaction_aware_torsion_clearance_receipt/8.0.0"
)


class TorsionContactRefinementError(ClashReliefRefinementError):
    """The bounded torsion-contact evidence contract failed closed."""


_TORSION_NATIVE_TOGGLE_ENVS = (
    "BETELGEUZE_DISABLE_RUST_TORSION_CONTACT",
    "BETELGEUZE_DISABLE_RUST_TORSION_CONTACT_REFINEMENT",
)


def _native_torsion_function(name: str):
    """Return an installed native torsion-contact kernel, or None for fallback."""
    for env_name in _TORSION_NATIVE_TOGGLE_ENVS:
        value = os.environ.get(env_name)
        if value is not None and value.strip().lower() in {"1", "true", "yes", "on"}:
            return None
    try:
        import importlib

        native = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    function = getattr(native, name, None)
    return function if callable(function) else None


def _canonical_bytes(value: object) -> bytes:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise TorsionContactRefinementError(
            "torsion-contact state is not canonical JSON"
        ) from exc


def _sha256(value: object) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _freeze_activation_json(value: object) -> object:
    """Recursively freeze one already-canonical activation projection."""

    if value is None or type(value) in {bool, int, str}:
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise TorsionContactRefinementError(
                "activation snapshot contains a non-finite float"
            )
        return value
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            raise TorsionContactRefinementError(
                "activation snapshot mapping keys must be strings"
            )
        return MappingProxyType(
            {key: _freeze_activation_json(value[key]) for key in sorted(value)}
        )
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_activation_json(item) for item in value)
    raise TorsionContactRefinementError(
        "activation snapshot contains an unsupported value"
    )


def _thaw_activation_json(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _thaw_activation_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_activation_json(item) for item in value]
    return value


def _canonical_binary64_tensor_payload(
    value: torch.Tensor,
    *,
    name: str,
) -> dict[str, object]:
    if (
        not isinstance(value, torch.Tensor)
        or value.device.type != "cpu"
        or not value.is_floating_point()
        or not bool(torch.isfinite(value).all().item())
    ):
        raise TorsionContactRefinementError(
            f"{name} must be a finite CPU floating tensor"
        )
    canonical = value.detach().to(dtype=torch.float64, device="cpu").contiguous()
    return {
        "dtype": "float64",
        "shape": [int(size) for size in canonical.shape],
        "values_binary64_hex": [
            float(item).hex() for item in canonical.reshape(-1).tolist()
        ],
    }


def _canonical_coordinate_payload(
    value: torch.Tensor,
    *,
    expected_sha256: str,
    name: str,
) -> dict[str, object]:
    if value.ndim != 2 or value.shape[1:] != (3,) or not len(value):
        raise TorsionContactRefinementError(
            f"{name} must have canonical coordinate shape [N,3]"
        )
    payload = _canonical_binary64_tensor_payload(value, name=name)
    values_binary64_hex = cast(list[object], payload["values_binary64_hex"])
    shape = cast(list[object], payload["shape"])
    canonical = torch.tensor(
        [float.fromhex(str(item)) for item in values_binary64_hex],
        dtype=torch.float64,
    ).reshape(tuple(int(size) for size in shape))
    observed_source_sha256 = coordinate_fingerprint(value)
    observed_canonical_sha256 = coordinate_fingerprint(canonical)
    if (
        observed_source_sha256 != expected_sha256
        or observed_canonical_sha256 != expected_sha256
    ):
        raise TorsionContactRefinementError(
            f"{name} coordinate SHA-256 cross-check failed"
        )
    payload["coordinate_sha256"] = expected_sha256
    return payload


def _canonical_validity_receptor_coordinate_payload(
    value: torch.Tensor,
    *,
    expected_sha256: str,
) -> dict[str, object]:
    """Seal the exact receptor tensor under the validity-context identity."""

    if value.ndim != 2 or value.shape[1:] != (3,) or not len(value):
        raise TorsionContactRefinementError(
            "activation receptor coordinates must have shape [N,3]"
        )
    payload = _canonical_binary64_tensor_payload(
        value,
        name="activation receptor coordinates",
    )
    values_binary64_hex = cast(list[object], payload["values_binary64_hex"])
    shape = cast(list[object], payload["shape"])
    observed = _sha256(
        {
            "schema_id": POSE_VALIDITY_RECEPTOR_COORDINATES_SCHEMA_ID,
            "shape": [int(size) for size in shape],
            "values_hex": [str(item) for item in values_binary64_hex],
        }
    )
    if observed != expected_sha256:
        raise TorsionContactRefinementError(
            "activation receptor coordinates are cross-wired to the validity context"
        )
    payload["validity_coordinate_sha256"] = expected_sha256
    return payload


@dataclass(frozen=True, slots=True)
class InteractionAwareTorsionContactConfigV7:
    """Deterministic bounded coordinate descent over proven rotor subtrees."""

    receptor_overlap_scale: float = 1.0
    internal_overlap_scale: float = 0.80
    internal_overlap_weight: float = 1.0
    maximum_baseline_v6_steps: int = 20
    maximum_torsions_evaluated: int = 4
    maximum_torsion_steps: int = 4
    maximum_backtracking_evaluations: int = 3
    maximum_torsion_step_radians: float = math.pi / 8.0
    minimum_torsion_step_radians: float = math.pi / 32.0
    maximum_total_torsion_path_radians: float = math.pi / 2.0
    maximum_centroid_offset_angstrom: float = 4.0
    minimum_selected_final_receptor_penalty: float = 2.0
    maximum_selected_final_receptor_penalty: float = 4.0
    penalty_tolerance: float = 1.0e-18
    epsilon_angstrom: float = 1.0e-9
    schema_id: str = INTERACTION_AWARE_TORSION_CONTACT_CONFIG_V7_SCHEMA_ID
    _fingerprint_sha256: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.schema_id != INTERACTION_AWARE_TORSION_CONTACT_CONFIG_V7_SCHEMA_ID:
            raise TorsionContactRefinementError(
                "unsupported torsion-contact configuration schema"
            )
        finite_positive = (
            self.receptor_overlap_scale,
            self.internal_overlap_scale,
            self.internal_overlap_weight,
            self.maximum_torsion_step_radians,
            self.minimum_torsion_step_radians,
            self.maximum_total_torsion_path_radians,
            self.maximum_centroid_offset_angstrom,
            self.penalty_tolerance,
            self.epsilon_angstrom,
        )
        if any(
            not math.isfinite(float(value)) or float(value) <= 0.0
            for value in finite_positive
        ):
            raise TorsionContactRefinementError(
                "torsion-contact floating values must be finite and positive"
            )
        if not 0.55 <= self.receptor_overlap_scale <= 1.0:
            raise TorsionContactRefinementError(
                "receptor_overlap_scale must be in [0.55,1.0]"
            )
        if not 0.55 <= self.internal_overlap_scale <= 1.0:
            raise TorsionContactRefinementError(
                "internal_overlap_scale must be in [0.55,1.0]"
            )
        if not (
            self.minimum_torsion_step_radians
            <= self.maximum_torsion_step_radians
            <= self.maximum_total_torsion_path_radians
            <= math.pi
        ):
            raise TorsionContactRefinementError(
                "torsion-contact angular bounds are inconsistent"
            )
        integer_bounds = (
            (self.maximum_baseline_v6_steps, 1, 64, "maximum_baseline_v6_steps"),
            (self.maximum_torsions_evaluated, 1, 32, "maximum_torsions_evaluated"),
            (self.maximum_torsion_steps, 1, 8, "maximum_torsion_steps"),
            (
                self.maximum_backtracking_evaluations,
                1,
                8,
                "maximum_backtracking_evaluations",
            ),
        )
        for value, minimum, maximum, name in integer_bounds:
            if type(value) is not int or not minimum <= value <= maximum:
                raise TorsionContactRefinementError(
                    f"{name} must be an integer in [{minimum},{maximum}]"
                )
        if not 0.5 <= self.maximum_centroid_offset_angstrom <= 8.0:
            raise TorsionContactRefinementError(
                "maximum centroid offset must be in [0.5,8.0] angstrom"
            )
        selection_window = (
            self.minimum_selected_final_receptor_penalty,
            self.maximum_selected_final_receptor_penalty,
        )
        if any(not math.isfinite(float(value)) for value in selection_window):
            raise TorsionContactRefinementError(
                "torsion-contact selection window bounds must be finite"
            )
        if not (
            0.0
            <= self.minimum_selected_final_receptor_penalty
            < self.maximum_selected_final_receptor_penalty
        ):
            raise TorsionContactRefinementError(
                "torsion-contact selection window must satisfy 0 <= minimum < maximum"
            )
        object.__setattr__(self, "_fingerprint_sha256", _sha256(self.to_dict()))

    @property
    def fingerprint_sha256(self) -> str:
        observed = _sha256(self.to_dict())
        if observed != self._fingerprint_sha256:
            raise TorsionContactRefinementError("torsion-contact configuration changed")
        return observed

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_id": self.schema_id,
            "receptor_overlap_scale_binary64_hex": (self.receptor_overlap_scale.hex()),
            "internal_overlap_scale_binary64_hex": (self.internal_overlap_scale.hex()),
            "internal_overlap_weight_binary64_hex": (
                self.internal_overlap_weight.hex()
            ),
            "maximum_baseline_v6_steps": self.maximum_baseline_v6_steps,
            "maximum_torsions_evaluated": self.maximum_torsions_evaluated,
            "maximum_torsion_steps": self.maximum_torsion_steps,
            "maximum_backtracking_evaluations": (self.maximum_backtracking_evaluations),
            "maximum_torsion_step_radians_binary64_hex": (
                self.maximum_torsion_step_radians.hex()
            ),
            "minimum_torsion_step_radians_binary64_hex": (
                self.minimum_torsion_step_radians.hex()
            ),
            "maximum_total_torsion_path_radians_binary64_hex": (
                self.maximum_total_torsion_path_radians.hex()
            ),
            "maximum_centroid_offset_angstrom_binary64_hex": (
                self.maximum_centroid_offset_angstrom.hex()
            ),
            "minimum_selected_final_receptor_penalty_binary64_hex": (
                self.minimum_selected_final_receptor_penalty.hex()
            ),
            "maximum_selected_final_receptor_penalty_binary64_hex": (
                self.maximum_selected_final_receptor_penalty.hex()
            ),
            "penalty_tolerance_binary64_hex": self.penalty_tolerance.hex(),
            "epsilon_angstrom_binary64_hex": self.epsilon_angstrom.hex(),
            "optimization_variables": "authority_proven_rotatable_child_subtrees",
            "objective": "quartic_receptor_plus_internal_vdw_overlap",
            "selection_policy": (
                "strict_combined_decrease_and_receptor_component_nonincrease_"
                "then_final_receptor_penalty_half_open_window"
            ),
            "selection_window_role": "historical_development_guardrail",
            "selection_window_development_tuned": True,
            "selection_window_monotonicity_pruning": True,
            "posebusters_or_rmsd_used_for_selection": False,
            "source_lane_retention_required": True,
            "scientifically_validated": False,
        }


@dataclass(frozen=True, slots=True)
class InteractionAwareTorsionClearanceConfigV8:
    """Development-only guard for V7 states outside its historical window."""

    clearance_tolerance_angstrom: float = 1.0e-9
    schema_id: str = INTERACTION_AWARE_TORSION_CLEARANCE_CONFIG_V8_SCHEMA_ID
    _fingerprint_sha256: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.schema_id != INTERACTION_AWARE_TORSION_CLEARANCE_CONFIG_V8_SCHEMA_ID:
            raise TorsionContactRefinementError(
                "unsupported torsion-clearance configuration schema"
            )
        tolerance = float(self.clearance_tolerance_angstrom)
        if not math.isfinite(tolerance) or not 0.0 < tolerance <= 1.0e-6:
            raise TorsionContactRefinementError(
                "torsion-clearance tolerance must be in (0,1e-6] angstrom"
            )
        object.__setattr__(self, "clearance_tolerance_angstrom", tolerance)
        object.__setattr__(self, "_fingerprint_sha256", _sha256(self.to_dict()))

    @property
    def fingerprint_sha256(self) -> str:
        observed = _sha256(self.to_dict())
        if observed != self._fingerprint_sha256:
            raise TorsionContactRefinementError(
                "torsion-clearance configuration changed"
            )
        return observed

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_id": self.schema_id,
            "clearance_tolerance_angstrom_binary64_hex": (
                self.clearance_tolerance_angstrom.hex()
            ),
            "selection_policy": (
                "retain_v7_unless_outside_window_optimized_state_strictly_"
                "improves_minimum_vdw_surface_gap_with_raw_distance_and_"
                "receptor_internal_objective_nonregression"
            ),
            "candidate_scope": "existing_uniform_v3_source_paired_slots_only",
            "candidate_budget_changed": False,
            "posebusters_or_rmsd_used_for_selection": False,
            "ranking_score_used_for_selection": False,
            "source_lane_retention_required": True,
            "stage0_eligible": False,
            "scientifically_validated": False,
            "claim_safe": False,
        }


@dataclass(frozen=True, slots=True)
class _TorsionOptimizedState:
    coordinates: torch.Tensor
    torsion_angles: torch.Tensor


@dataclass(frozen=True, slots=True)
class _ReceptorClearanceStatistics:
    minimum_distance_angstrom: float
    minimum_distance_ligand_atom_index: int
    minimum_distance_receptor_atom_index: int
    minimum_vdw_surface_gap_angstrom: float
    minimum_vdw_surface_gap_ligand_atom_index: int
    minimum_vdw_surface_gap_receptor_atom_index: int
    minimum_vdw_ratio: float
    minimum_vdw_ratio_ligand_atom_index: int
    minimum_vdw_ratio_receptor_atom_index: int

    def to_dict(self) -> dict[str, object]:
        return {
            "minimum_distance_angstrom_binary64_hex": (
                self.minimum_distance_angstrom.hex()
            ),
            "minimum_distance_ligand_atom_index": (
                self.minimum_distance_ligand_atom_index
            ),
            "minimum_distance_receptor_atom_index": (
                self.minimum_distance_receptor_atom_index
            ),
            "minimum_vdw_surface_gap_angstrom_binary64_hex": (
                self.minimum_vdw_surface_gap_angstrom.hex()
            ),
            "minimum_vdw_surface_gap_ligand_atom_index": (
                self.minimum_vdw_surface_gap_ligand_atom_index
            ),
            "minimum_vdw_surface_gap_receptor_atom_index": (
                self.minimum_vdw_surface_gap_receptor_atom_index
            ),
            "minimum_vdw_ratio_binary64_hex": self.minimum_vdw_ratio.hex(),
            "minimum_vdw_ratio_ligand_atom_index": (
                self.minimum_vdw_ratio_ligand_atom_index
            ),
            "minimum_vdw_ratio_receptor_atom_index": (
                self.minimum_vdw_ratio_receptor_atom_index
            ),
        }


@dataclass(frozen=True, slots=True, init=False)
class SourcePairedTorsionRescueActivationSnapshotV1:
    """Builder-only immutable source evidence for later activation logic."""

    _projection: Mapping[str, object]
    _snapshot_sha256: str

    def __init__(self) -> None:
        raise TypeError(
            "SourcePairedTorsionRescueActivationSnapshotV1 is builder-produced"
        )

    @property
    def snapshot_sha256(self) -> str:
        projection = _thaw_activation_json(self._projection)
        observed = _sha256(projection)
        if observed != self._snapshot_sha256:
            raise TorsionContactRefinementError(
                "source-paired activation snapshot changed"
            )
        return observed

    def to_dict(self) -> dict[str, object]:
        projection = _thaw_activation_json(self._projection)
        if not isinstance(projection, dict):
            raise TorsionContactRefinementError(
                "source-paired activation snapshot projection is invalid"
            )
        return {**projection, "snapshot_sha256": self.snapshot_sha256}


_ACTIVATION_SNAPSHOT_BUILDER_TOKEN = object()


def _build_source_paired_activation_snapshot(
    projection: Mapping[str, object],
    *,
    _builder_token: object,
) -> SourcePairedTorsionRescueActivationSnapshotV1:
    if _builder_token is not _ACTIVATION_SNAPSHOT_BUILDER_TOKEN:
        raise TorsionContactRefinementError(
            "source-paired activation snapshots require the refiner builder"
        )
    canonical_projection = deepcopy(dict(projection))
    if (
        canonical_projection.get("schema_id")
        != (SOURCE_PAIRED_TORSION_RESCUE_ACTIVATION_SNAPSHOT_SCHEMA_ID)
        or "snapshot_sha256" in canonical_projection
    ):
        raise TorsionContactRefinementError(
            "source-paired activation snapshot projection is invalid"
        )
    snapshot_sha256 = _sha256(canonical_projection)
    frozen_projection = _freeze_activation_json(canonical_projection)
    if not isinstance(frozen_projection, Mapping):
        raise TorsionContactRefinementError(
            "source-paired activation snapshot projection is invalid"
        )
    snapshot = object.__new__(SourcePairedTorsionRescueActivationSnapshotV1)
    object.__setattr__(snapshot, "_projection", frozen_projection)
    object.__setattr__(snapshot, "_snapshot_sha256", snapshot_sha256)
    return snapshot


def _receptor_clearance_statistics(
    coordinates: torch.Tensor,
    *,
    receptor_coordinates: torch.Tensor,
    ligand_radii: torch.Tensor,
    receptor_radii: torch.Tensor,
    receptor_atom_indices: tuple[int, ...],
) -> _ReceptorClearanceStatistics:
    ligand = coordinates.to(dtype=torch.float64, device="cpu").contiguous()
    receptor = receptor_coordinates.to(dtype=torch.float64, device="cpu").contiguous()
    ligand_radius = ligand_radii.to(dtype=torch.float64, device="cpu").contiguous()
    receptor_radius = receptor_radii.to(
        dtype=torch.float64,
        device="cpu",
    ).contiguous()
    if (
        ligand.ndim != 2
        or ligand.shape[1:] != (3,)
        or receptor.ndim != 2
        or receptor.shape[1:] != (3,)
        or not len(ligand)
        or not len(receptor)
        or ligand_radius.shape != (len(ligand),)
        or receptor_radius.shape != (len(receptor),)
        or len(receptor_atom_indices) != len(receptor)
        or receptor_atom_indices != tuple(sorted(set(receptor_atom_indices)))
        or not bool(torch.isfinite(ligand).all().item())
        or not bool(torch.isfinite(receptor).all().item())
        or not bool(torch.isfinite(ligand_radius).all().item())
        or not bool(torch.isfinite(receptor_radius).all().item())
        or bool((ligand_radius <= 0.0).any().item())
        or bool((receptor_radius <= 0.0).any().item())
    ):
        raise TorsionContactRefinementError(
            "torsion-clearance receptor geometry is invalid"
        )
    native = _native_torsion_function("p0_torsion_receptor_clearance")
    if native is not None:
        raw = native(
            ligand.detach().cpu().numpy().astype("float64", copy=False),
            ligand_radius.detach().cpu().numpy().astype("float64", copy=False),
            receptor.detach().cpu().numpy().astype("float64", copy=False),
            receptor_radius.detach().cpu().numpy().astype("float64", copy=False),
            tuple(int(index) for index in receptor_atom_indices),
        )
        return _ReceptorClearanceStatistics(
            minimum_distance_angstrom=float(raw["minimum_distance_angstrom"]),
            minimum_distance_ligand_atom_index=int(
                raw["minimum_distance_ligand_atom_index"]
            ),
            minimum_distance_receptor_atom_index=int(
                raw["minimum_distance_receptor_atom_index"]
            ),
            minimum_vdw_surface_gap_angstrom=float(
                raw["minimum_vdw_surface_gap_angstrom"]
            ),
            minimum_vdw_surface_gap_ligand_atom_index=int(
                raw["minimum_vdw_surface_gap_ligand_atom_index"]
            ),
            minimum_vdw_surface_gap_receptor_atom_index=int(
                raw["minimum_vdw_surface_gap_receptor_atom_index"]
            ),
            minimum_vdw_ratio=float(raw["minimum_vdw_ratio"]),
            minimum_vdw_ratio_ligand_atom_index=int(
                raw["minimum_vdw_ratio_ligand_atom_index"]
            ),
            minimum_vdw_ratio_receptor_atom_index=int(
                raw["minimum_vdw_ratio_receptor_atom_index"]
            ),
        )
    minimum_distance: tuple[float, int, int] | None = None
    minimum_gap: tuple[float, int, int] | None = None
    minimum_ratio: tuple[float, int, int] | None = None
    for start in range(0, len(receptor), 4096):
        stop = min(start + 4096, len(receptor))
        delta = ligand[:, None, :] - receptor[None, start:stop, :]
        distance = torch.linalg.vector_norm(delta, dim=-1)
        radii_sum = ligand_radius[:, None] + receptor_radius[None, start:stop]
        metrics = (distance, distance - radii_sum, distance / radii_sum)
        observed: list[tuple[float, int, int]] = []
        width = stop - start
        for metric in metrics:
            flat_index = int(torch.argmin(metric).item())
            ligand_index = flat_index // width
            receptor_local_index = start + flat_index % width
            value = float(metric.reshape(-1)[flat_index].item())
            if not math.isfinite(value):
                raise TorsionContactRefinementError(
                    "torsion-clearance metric is non-finite"
                )
            observed.append(
                (
                    value,
                    ligand_index,
                    receptor_atom_indices[receptor_local_index],
                )
            )
        if minimum_distance is None or observed[0] < minimum_distance:
            minimum_distance = observed[0]
        if minimum_gap is None or observed[1] < minimum_gap:
            minimum_gap = observed[1]
        if minimum_ratio is None or observed[2] < minimum_ratio:
            minimum_ratio = observed[2]
    if minimum_distance is None or minimum_gap is None or minimum_ratio is None:
        raise TorsionContactRefinementError(
            "torsion-clearance metric denominator is empty"
        )
    return _ReceptorClearanceStatistics(
        minimum_distance_angstrom=minimum_distance[0],
        minimum_distance_ligand_atom_index=minimum_distance[1],
        minimum_distance_receptor_atom_index=minimum_distance[2],
        minimum_vdw_surface_gap_angstrom=minimum_gap[0],
        minimum_vdw_surface_gap_ligand_atom_index=minimum_gap[1],
        minimum_vdw_surface_gap_receptor_atom_index=minimum_gap[2],
        minimum_vdw_ratio=minimum_ratio[0],
        minimum_vdw_ratio_ligand_atom_index=minimum_ratio[1],
        minimum_vdw_ratio_receptor_atom_index=minimum_ratio[2],
    )


class InteractionAwareTorsionContactEnsembleRefinerV7:
    """Layer bounded torsion contact rescue over the receipt-complete V6 lane."""

    refiner_id = INTERACTION_AWARE_TORSION_CONTACT_REFINER_V7_ID
    refiner_version = INTERACTION_AWARE_TORSION_CONTACT_REFINER_V7_VERSION

    def __init__(
        self,
        authority: AuthenticatedDockingProblem,
        receptor_system: AllAtomSystem,
        ligand_system: AllAtomSystem,
        *,
        implementation_source_sha256: str,
        v3_proposal_indices: tuple[int, ...],
        source_paired_torsion_rescue_profile: bool = False,
        source_paired_torsion_rescue_allocation: (
            SourcePairedTorsionRescueAllocation | None
        ) = None,
        torsion_config: InteractionAwareTorsionContactConfigV7 | None = None,
        v2_config: InteractionAwareRigidConfigV2 | None = None,
        v3_config: InteractionAwareRigidConfigV3 | None = None,
        clearance_config: InteractionAwareRigidClearanceConfigV4 | None = None,
        radii_policy: VdwContactPolicy | None = None,
        development_observer: DevelopmentObserver | None = None,
    ) -> None:
        if development_observer is not None and not callable(development_observer):
            raise TypeError("development_observer must be callable")
        self._development_observer = development_observer
        if not isinstance(authority, AuthenticatedDockingProblem):
            raise TypeError("authority must be AuthenticatedDockingProblem")
        if canonical_system_sha256(receptor_system) != authority.receptor_system_sha256:
            raise TorsionContactRefinementError("receptor system is cross-wired")
        if canonical_system_sha256(ligand_system) != authority.ligand_system_sha256:
            raise TorsionContactRefinementError("ligand system is cross-wired")
        if len(implementation_source_sha256) != 64 or any(
            character not in "0123456789abcdef"
            for character in implementation_source_sha256
        ):
            raise TorsionContactRefinementError("implementation source hash is invalid")
        if type(source_paired_torsion_rescue_profile) is not bool:
            raise TorsionContactRefinementError(
                "source-paired torsion-rescue profile flag must be boolean"
            )
        if source_paired_torsion_rescue_profile:
            if type(source_paired_torsion_rescue_allocation) is not (
                SourcePairedTorsionRescueAllocation
            ):
                raise TorsionContactRefinementError(
                    "source-paired torsion rescue requires typed allocation evidence"
                )
            allocation = source_paired_torsion_rescue_allocation
            allocation.allocation_sha256
            policy = SourcePairedTorsionRescuePolicy()
            authority_rotor_count = int(
                torch.count_nonzero(authority.search_space.rotatable_mask).item()
            )
            expected_v3_indices = tuple(
                target for target, _ in allocation.v3_target_parent_pairs
            )
            if (
                allocation.authenticated_input_receipt_sha256
                != authority.input_receipt_sha256
                or allocation.rescue_policy_sha256 != policy.fingerprint_sha256
                or allocation.base_guided_policy_sha256
                != policy.base_guided_policy.fingerprint_sha256
                or allocation.candidate_count
                != SOURCE_PAIRED_TORSION_RESCUE_CANDIDATE_COUNT
                or allocation.authority_rotor_count != authority_rotor_count
                or tuple(v3_proposal_indices) != expected_v3_indices
            ):
                raise TorsionContactRefinementError(
                    "source-paired torsion-rescue allocation is cross-wired"
                )
            normalized_rescue_pairs = allocation.rescue_target_parent_pairs
        else:
            if source_paired_torsion_rescue_allocation is not None:
                raise TorsionContactRefinementError(
                    "typed torsion-rescue allocation requires the development profile"
                )
            allocation = None
            normalized_rescue_pairs = ()
        rescue_targets = tuple(row[0] for row in normalized_rescue_pairs)
        rescue_parents = tuple(row[1] for row in normalized_rescue_pairs)
        if (
            normalized_rescue_pairs != tuple(sorted(normalized_rescue_pairs))
            or len(normalized_rescue_pairs) > MAX_SOURCE_PAIRED_TORSION_RESCUE_VARIANTS
            or len(rescue_targets) != len(set(rescue_targets))
            or len(rescue_parents) != len(set(rescue_parents))
            or set(rescue_targets) & set(rescue_parents)
            or set(rescue_targets) & set(v3_proposal_indices)
            or set(rescue_parents) & set(v3_proposal_indices)
        ):
            raise TorsionContactRefinementError(
                "source-paired torsion-rescue lanes overlap or exceed their cap"
            )
        selected_config = torsion_config or InteractionAwareTorsionContactConfigV7()
        selected_policy = radii_policy or VdwContactPolicy()
        selected_policy_sha256 = selected_policy.fingerprint_sha256
        if (
            source_paired_torsion_rescue_profile
            and selected_policy_sha256
            != SOURCE_PAIRED_TORSION_RESCUE_VDW_CONTACT_POLICY_SHA256
        ):
            raise TorsionContactRefinementError(
                "source-paired torsion rescue requires the frozen vdW policy"
            )
        self._v6 = InteractionAwareRigidHybridClearanceEnsembleRefinerV6(
            authority,
            receptor_system,
            ligand_system,
            implementation_source_sha256=implementation_source_sha256,
            v3_proposal_indices=v3_proposal_indices,
            v2_config=v2_config,
            v3_config=v3_config,
            clearance_config=(
                clearance_config or InteractionAwareRigidClearanceConfigV4()
            ),
            radii_policy=selected_policy,
        )
        self._authority = authority
        self._config = selected_config
        self._implementation_source_sha256 = implementation_source_sha256
        self._v3_proposal_indices = tuple(v3_proposal_indices)
        self._v3_proposal_index_set = frozenset(v3_proposal_indices)
        self._source_paired_torsion_rescue_profile = (
            source_paired_torsion_rescue_profile
        )
        self._source_paired_torsion_rescue_pairs = normalized_rescue_pairs
        self._source_paired_torsion_rescue_allocation = allocation
        self._source_paired_torsion_rescue_parent_by_target = MappingProxyType(
            dict(normalized_rescue_pairs)
        )
        self._source_paired_torsion_rescue_index_set = frozenset(rescue_targets)
        self._radii_policy_sha256 = selected_policy_sha256
        self._torsion_eligible_proposal_index_set = (
            self._v3_proposal_index_set | self._source_paired_torsion_rescue_index_set
        )
        if source_paired_torsion_rescue_profile:
            self.refiner_id = INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_REFINER_ID
            self.refiner_version = (
                INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_REFINER_VERSION
            )
        self._search_space = authority.search_space
        self._search_space.assert_integrity()
        receptor_indices = list(authority.receptor_atom_indices)
        self._receptor_coordinates = (
            receptor_system.coordinates[
                authority.receptor_model_index,
                receptor_indices,
            ]
            .to(dtype=torch.float64, device="cpu")
            .contiguous()
        )
        self._receptor_radii = torch.tensor(
            [
                selected_policy.radius(receptor_system.atoms[index].element)
                for index in receptor_indices
            ],
            dtype=torch.float64,
        )
        self._ligand_radii = torch.tensor(
            [selected_policy.radius(atom.element) for atom in ligand_system.atoms],
            dtype=torch.float64,
        )
        exclusions = set(authority.validity_context.excluded_nonbonded_pairs)
        internal_pairs = tuple(
            (first, second)
            for first in range(ligand_system.atom_count)
            for second in range(first + 1, ligand_system.atom_count)
            if (first, second) not in exclusions
        )
        self._internal_first = torch.tensor(
            [row[0] for row in internal_pairs], dtype=torch.long
        )
        self._internal_second = torch.tensor(
            [row[1] for row in internal_pairs], dtype=torch.long
        )
        children: list[list[int]] = [[] for _ in range(self._search_space.atom_count)]
        for child, raw_parent in enumerate(self._search_space.parent.tolist()):
            parent = int(raw_parent)
            if parent >= 0:
                children[parent].append(child)
        descendants: dict[int, tuple[int, ...]] = {}
        rotor_indices = tuple(
            int(value)
            for value in torch.nonzero(
                self._search_space.rotatable_mask,
                as_tuple=False,
            )
            .reshape(-1)
            .tolist()
        )
        for rotor in rotor_indices:
            pending = [rotor]
            observed: list[int] = []
            while pending:
                node = pending.pop()
                observed.append(node)
                pending.extend(reversed(children[node]))
            descendants[rotor] = tuple(sorted(observed))
        descendant_index_tensors = {
            rotor: torch.tensor(descendants[rotor], dtype=torch.long)
            for rotor in rotor_indices
        }
        descendant_sets = {
            rotor: frozenset(descendants[rotor]) for rotor in rotor_indices
        }
        cross_internal_pair_indices = {
            rotor: tuple(
                pair_index
                for pair_index, (first, second) in enumerate(internal_pairs)
                if (first in descendant_sets[rotor])
                != (second in descendant_sets[rotor])
            )
            for rotor in rotor_indices
        }
        self._rotor_indices = rotor_indices
        self._descendants = MappingProxyType(descendants)
        self._descendant_index_tensors = MappingProxyType(descendant_index_tensors)
        self._cross_internal_pair_indices = MappingProxyType(
            cross_internal_pair_indices
        )
        component_config: dict[str, object] = {
            "schema_id": INTERACTION_AWARE_TORSION_CONTACT_CONFIG_V7_SCHEMA_ID,
            "baseline_v6_config_sha256": self._v6.config_fingerprint_sha256,
            "torsion_config_sha256": selected_config.fingerprint_sha256,
            "radii_policy_sha256": self._radii_policy_sha256,
            "authority_input_receipt_sha256": authority.input_receipt_sha256,
            "search_space_fingerprint_sha256": (self._search_space.fingerprint_sha256),
            "rotatable_child_atom_indices": list(rotor_indices),
            "rotor_descendant_atom_indices": {
                str(index): list(descendants[index]) for index in rotor_indices
            },
            "rotor_cross_internal_pair_indices": {
                str(index): list(cross_internal_pair_indices[index])
                for index in rotor_indices
            },
            "excluded_internal_pair_count": len(exclusions),
            "evaluated_internal_pair_count": len(internal_pairs),
            "source_lane_retained": True,
            "scientifically_validated": False,
        }
        if source_paired_torsion_rescue_profile:
            component_config.update(
                {
                    "schema_id": (
                        INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_CONFIG_SCHEMA_ID
                    ),
                    "legacy_v7_config_sha256": _sha256(component_config),
                    "v3_proposal_indices": list(self._v3_proposal_indices),
                    "source_paired_torsion_rescue_pairs": [
                        {
                            "target_proposal_index": target,
                            "parent_proposal_index": parent,
                        }
                        for target, parent in normalized_rescue_pairs
                    ],
                    "source_paired_torsion_rescue_allocation_sha256": (
                        allocation.allocation_sha256
                    ),
                    "source_paired_torsion_rescue_policy_sha256": (
                        allocation.rescue_policy_sha256
                    ),
                    "source_paired_torsion_rescue_guidance_context_sha256": (
                        allocation.guidance_context_sha256
                    ),
                    "source_paired_torsion_rescue_budget_sha256": (
                        allocation.budget_sha256
                    ),
                    "source_paired_torsion_rescue_variant_cap": (
                        MAX_SOURCE_PAIRED_TORSION_RESCUE_VARIANTS
                    ),
                    "nested_v6_receives_only_v3_indices": True,
                    "result_dependent_eligibility": False,
                    "development_only": True,
                    "stage0_eligible": False,
                    "fresh_execution_authorized": False,
                    "claim_safe": False,
                }
            )
        self._component_config_fingerprint_sha256 = _sha256(component_config)
        self._receipts: dict[str, Mapping[str, object]] = {}
        self._baseline_states: dict[str, _TorsionOptimizedState] = {}
        self._optimized_states: dict[str, _TorsionOptimizedState] = {}
        self._activation_snapshot_projections: dict[
            str,
            Mapping[str, object],
        ] = {}

    @property
    def problem_fingerprint_sha256(self) -> str:
        return self._authority.problem.fingerprint_sha256

    @property
    def config_fingerprint_sha256(self) -> str:
        return self._component_config_fingerprint_sha256

    @property
    def implementation_source_sha256(self) -> str:
        if self._v6.implementation_source_sha256 != self._implementation_source_sha256:
            raise TorsionContactRefinementError(
                "nested V6 implementation identity changed"
            )
        return self._implementation_source_sha256

    @property
    def receipts(self) -> Mapping[str, Mapping[str, object]]:
        return MappingProxyType(
            {
                key: MappingProxyType(deepcopy(dict(receipt)))
                for key, receipt in self._receipts.items()
            }
        )

    def activation_snapshot(
        self,
        proposal_fingerprint_sha256: str,
        *,
        proposal_receipt: SourcePairedTorsionRescueProposalReceipt,
    ) -> SourcePairedTorsionRescueActivationSnapshotV1:
        """Clone sealed activation evidence for one already-refined rescue target."""

        if (
            type(proposal_fingerprint_sha256) is not str
            or len(proposal_fingerprint_sha256) != 64
            or any(
                character not in "0123456789abcdef"
                for character in proposal_fingerprint_sha256
            )
        ):
            raise TorsionContactRefinementError(
                "activation snapshot proposal fingerprint must be canonical SHA-256"
            )
        if not self._source_paired_torsion_rescue_profile:
            raise TorsionContactRefinementError(
                "activation snapshots require the source-paired V1.1 profile"
            )
        if proposal_fingerprint_sha256 not in self._receipts:
            raise TorsionContactRefinementError(
                "activation snapshot requires the exact proposal to be refined"
            )
        try:
            projection = self._activation_snapshot_projections[
                proposal_fingerprint_sha256
            ]
        except KeyError as exc:
            receipt = self._receipts[proposal_fingerprint_sha256]
            if receipt.get("proposal_torsion_eligibility_lane") != (
                "source_paired_torsion_rescue_variant"
            ):
                reason = "proposal is not a fixed source-paired rescue target"
            else:
                reason = "complete source-paired clearance evidence is unavailable"
            raise TorsionContactRefinementError(reason) from exc
        cloned_projection = _thaw_activation_json(projection)
        if not isinstance(cloned_projection, Mapping):
            raise TorsionContactRefinementError(
                "source-paired activation snapshot projection is invalid"
            )
        if type(proposal_receipt) is not SourcePairedTorsionRescueProposalReceipt:
            raise TypeError(
                "proposal_receipt must be the exact "
                "SourcePairedTorsionRescueProposalReceipt type"
            )
        if type(proposal_receipt.allocation) is not (
            SourcePairedTorsionRescueAllocation
        ):
            raise TypeError(
                "proposal_receipt allocation must be the exact "
                "SourcePairedTorsionRescueAllocation type"
            )
        proposal_receipt_sha256 = proposal_receipt.receipt_sha256
        proposal_payload = proposal_receipt.to_dict()
        proposal_projection = deepcopy(proposal_payload)
        embedded_proposal_sha256 = proposal_projection.pop("receipt_sha256", None)
        proposal_index = cloned_projection.get("proposal_index")
        parent_index = cloned_projection.get("source_paired_parent_proposal_index")
        if type(proposal_index) is not int or type(parent_index) is not int:
            raise TorsionContactRefinementError(
                "activation snapshot proposal indices are invalid"
            )
        candidate_slots = proposal_payload.get("candidate_slots")
        if (
            embedded_proposal_sha256 != proposal_receipt_sha256
            or _sha256(proposal_projection) != proposal_receipt_sha256
            or proposal_receipt.allocation.allocation_sha256
            != self._source_paired_torsion_rescue_allocation.allocation_sha256
            or proposal_receipt.authenticated_input_receipt_sha256
            != self._authority.input_receipt_sha256
            or proposal_receipt.candidate_ids[proposal_index]
            != cloned_projection.get("candidate_id")
            or proposal_receipt.proposal_fingerprint_sha256s[proposal_index]
            != cloned_projection.get("source_proposal_fingerprint_sha256")
            or proposal_receipt.proposal_coordinate_fingerprint_sha256s[proposal_index]
            != cloned_projection.get("source_coordinate_sha256")
            or proposal_receipt.proposal_torsion_metadata_sha256s[proposal_index]
            != cloned_projection.get("source_torsion_metadata_sha256")
            or not isinstance(candidate_slots, list)
            or len(candidate_slots) != SOURCE_PAIRED_TORSION_RESCUE_CANDIDATE_COUNT
        ):
            raise TorsionContactRefinementError(
                "activation snapshot proposal receipt is cross-wired"
            )
        target_slot = deepcopy(candidate_slots[proposal_index])
        parent_slot = deepcopy(candidate_slots[parent_index])
        if (
            not isinstance(target_slot, dict)
            or target_slot.get("proposal_index") != proposal_index
            or not isinstance(parent_slot, dict)
            or parent_slot.get("proposal_index") != parent_index
        ):
            raise TorsionContactRefinementError(
                "activation snapshot proposal slots are cross-wired"
            )
        cloned_projection = dict(cloned_projection)
        cloned_projection.update(
            {
                "source_proposal_receipt_payload": proposal_payload,
                "source_proposal_receipt_sha256": proposal_receipt_sha256,
                "source_proposal_slot": target_slot,
                "source_parent_slot": parent_slot,
            }
        )
        return _build_source_paired_activation_snapshot(
            cloned_projection,
            _builder_token=_ACTIVATION_SNAPSHOT_BUILDER_TOKEN,
        )

    def _activation_snapshot_projection(
        self,
        *,
        proposal: DockingProposal,
        refined: DockingProposal,
        receipt: Mapping[str, object],
        baseline_state: _TorsionOptimizedState,
        optimized_state: _TorsionOptimizedState,
        baseline_clearance: _ReceptorClearanceStatistics,
        optimized_clearance: _ReceptorClearanceStatistics,
        baseline_receptor_objective: float,
        baseline_internal_objective: float,
        baseline_combined_objective: float,
        optimized_receptor_objective: float,
        optimized_internal_objective: float,
        optimized_combined_objective: float,
    ) -> dict[str, object]:
        allocation = self._source_paired_torsion_rescue_allocation
        if type(allocation) is not SourcePairedTorsionRescueAllocation:
            raise TorsionContactRefinementError(
                "activation snapshot allocation evidence is unavailable"
            )
        proposal.assert_integrity()
        refined.assert_integrity()
        receipt_payload = deepcopy(dict(receipt))
        receipt_projection = deepcopy(receipt_payload)
        source_v11_receipt_sha256 = receipt_projection.pop("receipt_sha256", None)
        if (
            receipt_payload.get("schema_id")
            != INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_RECEIPT_SCHEMA_ID
            or source_v11_receipt_sha256 != _sha256(receipt_projection)
            or receipt_payload.get("source_proposal_sha256")
            != proposal.fingerprint_sha256
            or receipt_payload.get("source_paired_torsion_rescue_allocation_sha256")
            != allocation.allocation_sha256
            or receipt_payload.get("proposal_torsion_eligibility_lane")
            != "source_paired_torsion_rescue_variant"
            or receipt_payload.get("clearance_measurement_evaluated") is not True
            or receipt_payload.get("clearance_measurement_unavailable_reason") != "none"
        ):
            raise TorsionContactRefinementError(
                "activation snapshot source V1.1 receipt is invalid"
            )
        allocation_payload = allocation.to_dict()
        allocation_projection = deepcopy(allocation_payload)
        allocation_sha256 = allocation_projection.pop("allocation_sha256", None)
        if (
            allocation_sha256 != allocation.allocation_sha256
            or allocation_sha256 != _sha256(allocation_projection)
        ):
            raise TorsionContactRefinementError(
                "activation snapshot allocation receipt is invalid"
            )
        validity_context = self._authority.validity_context
        if type(validity_context) is not ElementAwarePoseValidityContext:
            raise TorsionContactRefinementError(
                "activation snapshots require the exact element-aware validity context"
            )
        authenticated_input_receipt_payload = deepcopy(self._authority.to_dict())
        validity_context_payload = deepcopy(validity_context.to_dict())
        receptor_coordinates = _canonical_validity_receptor_coordinate_payload(
            self._receptor_coordinates,
            expected_sha256=validity_context.receptor_coordinates_sha256,
        )
        if (
            authenticated_input_receipt_payload.get("input_receipt_sha256")
            != self._authority.input_receipt_sha256
            or authenticated_input_receipt_payload.get(
                "validity_context_fingerprint_sha256"
            )
            != validity_context.fingerprint_sha256
            or validity_context_payload.get("receptor_coordinates_sha256")
            != receptor_coordinates["validity_coordinate_sha256"]
            or validity_context_payload.get("contact_policy_sha256")
            != self._radii_policy_sha256
            or validity_context_payload.get("contact_policy")
            != validity_context.contact_policy.to_dict()
            or len(validity_context.ligand_elements) != len(self._ligand_radii)
            or len(validity_context.receptor_elements) != len(self._receptor_radii)
        ):
            raise TorsionContactRefinementError(
                "activation snapshot authenticated geometry is cross-wired"
            )
        expected_parent_index = self._source_paired_torsion_rescue_parent_by_target.get(
            proposal.proposal_index
        )
        if (
            expected_parent_index is None
            or receipt_payload.get("source_paired_parent_proposal_index")
            != expected_parent_index
        ):
            raise TorsionContactRefinementError(
                "activation snapshot proposal identity is cross-wired"
            )
        baseline_coordinates_sha256 = str(
            receipt_payload.get("baseline_coordinates_sha256") or ""
        )
        optimized_coordinates_sha256 = str(
            receipt_payload.get("optimized_coordinates_sha256") or ""
        )
        baseline_coordinates = _canonical_coordinate_payload(
            baseline_state.coordinates,
            expected_sha256=baseline_coordinates_sha256,
            name="V6 baseline coordinates",
        )
        optimized_coordinates = _canonical_coordinate_payload(
            optimized_state.coordinates,
            expected_sha256=optimized_coordinates_sha256,
            name="optimized coordinates",
        )
        baseline_torsion_angles = _canonical_binary64_tensor_payload(
            baseline_state.torsion_angles,
            name="V6 baseline torsion angles",
        )
        optimized_torsion_angles = _canonical_binary64_tensor_payload(
            optimized_state.torsion_angles,
            name="optimized torsion angles",
        )
        if (
            baseline_coordinates["shape"] != [len(self._ligand_radii), 3]
            or optimized_coordinates["shape"] != [len(self._ligand_radii), 3]
            or baseline_torsion_angles["shape"] != [len(self._ligand_radii)]
            or optimized_torsion_angles["shape"] != [len(self._ligand_radii)]
        ):
            raise TorsionContactRefinementError(
                "activation snapshot ligand state shape is cross-wired"
            )
        objective_fields = {
            "baseline_receptor_objective_binary64_hex": (
                baseline_receptor_objective.hex()
            ),
            "baseline_internal_objective_binary64_hex": (
                baseline_internal_objective.hex()
            ),
            "baseline_combined_objective_binary64_hex": (
                baseline_combined_objective.hex()
            ),
            "optimized_receptor_objective_binary64_hex": (
                optimized_receptor_objective.hex()
            ),
            "optimized_internal_objective_binary64_hex": (
                optimized_internal_objective.hex()
            ),
            "optimized_combined_objective_binary64_hex": (
                optimized_combined_objective.hex()
            ),
        }
        receipt_objective_fields = {
            "baseline_receptor_objective_binary64_hex": (
                "baseline_v6_receptor_penalty_binary64_hex"
            ),
            "baseline_internal_objective_binary64_hex": (
                "baseline_v6_internal_penalty_binary64_hex"
            ),
            "baseline_combined_objective_binary64_hex": (
                "baseline_v6_combined_penalty_binary64_hex"
            ),
            "optimized_receptor_objective_binary64_hex": (
                "optimized_receptor_penalty_binary64_hex"
            ),
            "optimized_internal_objective_binary64_hex": (
                "optimized_internal_penalty_binary64_hex"
            ),
            "optimized_combined_objective_binary64_hex": (
                "optimized_combined_penalty_binary64_hex"
            ),
        }
        if any(
            receipt_payload.get(receipt_name) != objective_fields[snapshot_name]
            for snapshot_name, receipt_name in receipt_objective_fields.items()
        ):
            raise TorsionContactRefinementError(
                "activation snapshot objectives are cross-wired"
            )
        ligand_atom_count = len(self._ligand_radii)
        receptor_atom_count = len(self._receptor_radii)
        exact_pair_count = ligand_atom_count * receptor_atom_count
        if (
            receipt_payload.get("clearance_ligand_atom_count") != ligand_atom_count
            or receipt_payload.get("clearance_receptor_atom_count")
            != receptor_atom_count
            or receipt_payload.get("clearance_full_cartesian_pair_count")
            != exact_pair_count
            or receipt_payload.get("clearance_radii_policy_sha256")
            != self._radii_policy_sha256
            or receipt_payload.get(
                "baseline_v6_minimum_vdw_surface_gap_angstrom_binary64_hex"
            )
            != baseline_clearance.minimum_vdw_surface_gap_angstrom.hex()
            or receipt_payload.get(
                "optimized_minimum_vdw_surface_gap_angstrom_binary64_hex"
            )
            != optimized_clearance.minimum_vdw_surface_gap_angstrom.hex()
        ):
            raise TorsionContactRefinementError(
                "activation snapshot clearance evidence is cross-wired"
            )
        torsion_variant_available = receipt_payload.get("torsion_variant_available")
        torsion_selected = receipt_payload.get("torsion_selected")
        if (
            type(torsion_variant_available) is not bool
            or type(torsion_selected) is not bool
        ):
            raise TorsionContactRefinementError(
                "activation snapshot torsion state is invalid"
            )
        source_torsion_metadata_sha256 = _torsion_metadata_sha256(
            proposal.torsion_angles
        )
        candidate_torsion_metadata_sha256 = _torsion_metadata_sha256(
            refined.torsion_angles
        )
        baseline_torsion_metadata_sha256 = _torsion_metadata_sha256(
            baseline_state.torsion_angles
        )
        optimized_torsion_metadata_sha256 = _torsion_metadata_sha256(
            optimized_state.torsion_angles
        )
        if (
            baseline_torsion_metadata_sha256 != source_torsion_metadata_sha256
            or candidate_torsion_metadata_sha256
            != (
                optimized_torsion_metadata_sha256
                if torsion_selected
                else baseline_torsion_metadata_sha256
            )
        ):
            raise TorsionContactRefinementError(
                "activation snapshot torsion identities are cross-wired"
            )
        objectives = {
            "baseline": {
                "receptor_binary64_hex": baseline_receptor_objective.hex(),
                "internal_binary64_hex": baseline_internal_objective.hex(),
                "combined_binary64_hex": baseline_combined_objective.hex(),
            },
            "optimized": {
                "receptor_binary64_hex": optimized_receptor_objective.hex(),
                "internal_binary64_hex": optimized_internal_objective.hex(),
                "combined_binary64_hex": optimized_combined_objective.hex(),
            },
        }
        clearance = {
            "evaluated": True,
            "reason": "none",
            "unavailable_reason": "none",
            "radii_policy_sha256": self._radii_policy_sha256,
            "ligand_atom_count": ligand_atom_count,
            "receptor_atom_count": receptor_atom_count,
            "exact_pair_count": exact_pair_count,
            "pair_count_bound": MAX_RECEPTOR_CLEARANCE_PAIR_COUNT,
            "baseline": baseline_clearance.to_dict(),
            "optimized": optimized_clearance.to_dict(),
        }
        torsion_state = {
            "evaluated": bool(receipt_payload.get("torsion_evaluated")),
            "variant_available": torsion_variant_available,
            "selected": torsion_selected,
            "evaluated_steps": int(receipt_payload.get("evaluated_torsion_steps", 0)),
            "evaluated_moves": deepcopy(
                receipt_payload.get("evaluated_torsion_moves", [])
            ),
        }
        v6_baseline_state = {
            "coordinates": baseline_coordinates,
            "torsion_angles": baseline_torsion_angles,
        }
        optimized_state_payload = {
            "coordinates": optimized_coordinates,
            "torsion_angles": optimized_torsion_angles,
        }
        return {
            "schema_id": SOURCE_PAIRED_TORSION_RESCUE_ACTIVATION_SNAPSHOT_SCHEMA_ID,
            "source_v11_receipt_payload": receipt_payload,
            "source_v11_receipt_sha256": source_v11_receipt_sha256,
            "allocation_receipt_payload": allocation_payload,
            "allocation_receipt_sha256": allocation_sha256,
            "authenticated_input_receipt_payload": (
                authenticated_input_receipt_payload
            ),
            "authenticated_input_receipt_sha256": (
                self._authority.input_receipt_sha256
            ),
            "validity_context_payload": validity_context_payload,
            "receptor_coordinates": receptor_coordinates,
            "candidate_id": refined.candidate_id,
            "proposal_index": refined.proposal_index,
            "candidate_proposal_fingerprint_sha256": refined.fingerprint_sha256,
            "source_proposal_fingerprint_sha256": proposal.fingerprint_sha256,
            "generic_v7_config_sha256": self._config.fingerprint_sha256,
            "vdw_contact_policy_sha256": self._radii_policy_sha256,
            "source_coordinate_sha256": proposal.coordinate_fingerprint_sha256,
            "candidate_coordinate_sha256": refined.coordinate_fingerprint_sha256,
            "source_torsion_metadata_sha256": source_torsion_metadata_sha256,
            "candidate_torsion_metadata_sha256": (candidate_torsion_metadata_sha256),
            "v6_baseline_torsion_metadata_sha256": (baseline_torsion_metadata_sha256),
            "optimized_torsion_metadata_sha256": (optimized_torsion_metadata_sha256),
            "source_paired_parent_proposal_index": expected_parent_index,
            "v6_baseline_state": v6_baseline_state,
            "optimized_state": optimized_state_payload,
            "objectives": objectives,
            "clearance": clearance,
            "torsion_state": torsion_state,
            "v6_baseline_coordinates": baseline_coordinates,
            "optimized_coordinates": optimized_coordinates,
            "v6_baseline_torsion_angles": baseline_torsion_angles,
            "optimized_torsion_angles": optimized_torsion_angles,
            "baseline_clearance_statistics": baseline_clearance.to_dict(),
            "optimized_clearance_statistics": optimized_clearance.to_dict(),
            **objective_fields,
            "ligand_atom_count": ligand_atom_count,
            "receptor_atom_count": receptor_atom_count,
            "exact_pair_count": exact_pair_count,
            "evaluated_internal_pair_count": len(self._internal_first),
            "clearance_radii_policy_sha256": self._radii_policy_sha256,
            "torsion_evaluated": torsion_state["evaluated"],
            "torsion_variant_available": torsion_variant_available,
            "torsion_selected": torsion_selected,
            "evaluated_torsion_steps": torsion_state["evaluated_steps"],
            "evaluated_torsion_moves": torsion_state["evaluated_moves"],
            "result_dependent_allocation": False,
            "selection_applied": False,
            "default_v7_output_changed": False,
            "development_only": True,
            "stage0_eligible": False,
            "fresh_execution_authorized": False,
            "claim_safe": False,
        }

    def _optimized_state_for_experimental_v8(
        self,
        source_proposal_sha256: str,
    ) -> _TorsionOptimizedState:
        if source_proposal_sha256 not in self._receipts:
            raise TorsionContactRefinementError(
                "V7 receipt must exist before experimental V8 selection"
            )
        try:
            state = self._optimized_states[source_proposal_sha256]
        except KeyError as exc:
            raise TorsionContactRefinementError(
                "V7 optimized state is unavailable"
            ) from exc
        return _TorsionOptimizedState(
            coordinates=state.coordinates.clone(),
            torsion_angles=state.torsion_angles.clone(),
        )

    def _baseline_state_for_experimental_v8(
        self,
        source_proposal_sha256: str,
    ) -> _TorsionOptimizedState:
        if source_proposal_sha256 not in self._receipts:
            raise TorsionContactRefinementError(
                "V7 receipt must exist before experimental V8 selection"
            )
        try:
            state = self._baseline_states[source_proposal_sha256]
        except KeyError as exc:
            raise TorsionContactRefinementError(
                "V7 baseline state is unavailable"
            ) from exc
        return _TorsionOptimizedState(
            coordinates=state.coordinates.clone(),
            torsion_angles=state.torsion_angles.clone(),
        )

    def _receptor_penalty_by_atom(self, coordinates: torch.Tensor) -> torch.Tensor:
        native = _native_torsion_function("p0_torsion_receptor_penalty_by_atom")
        if native is not None:
            raw = native(
                coordinates.detach().cpu().numpy().astype("float64", copy=False),
                self._ligand_radii.detach().cpu().numpy().astype("float64", copy=False),
                self._receptor_coordinates.detach().cpu().numpy().astype(
                    "float64", copy=False
                ),
                self._receptor_radii.detach().cpu().numpy().astype(
                    "float64", copy=False
                ),
                float(self._config.epsilon_angstrom),
                float(self._config.receptor_overlap_scale),
            )
            return torch.from_numpy(raw)
        per_atom = torch.zeros(len(coordinates), dtype=torch.float64)
        for start in range(0, len(self._receptor_coordinates), 4096):
            stop = min(start + 4096, len(self._receptor_coordinates))
            receptor = self._receptor_coordinates[start:stop]
            receptor_radii = self._receptor_radii[start:stop]
            delta = coordinates[:, None, :] - receptor[None, :, :]
            distance = torch.linalg.vector_norm(delta, dim=-1).clamp_min(
                self._config.epsilon_angstrom
            )
            cutoff = self._config.receptor_overlap_scale * (
                self._ligand_radii[:, None] + receptor_radii[None, :]
            )
            overlap = (cutoff - distance).clamp_min(0.0)
            per_atom += (overlap * overlap * overlap * overlap).sum(dim=1)
        return per_atom

    def _internal_pair_penalties(self, coordinates: torch.Tensor) -> torch.Tensor:
        if not len(self._internal_first):
            return torch.zeros(0, dtype=torch.float64)
        native = _native_torsion_function("p0_torsion_internal_pair_penalties")
        if native is not None:
            raw = native(
                coordinates.detach().cpu().numpy().astype("float64", copy=False),
                self._internal_first.detach().cpu().numpy().astype(
                    "int64", copy=False
                ),
                self._internal_second.detach().cpu().numpy().astype(
                    "int64", copy=False
                ),
                self._ligand_radii.detach().cpu().numpy().astype("float64", copy=False),
                float(self._config.epsilon_angstrom),
                float(self._config.internal_overlap_scale),
            )
            return torch.from_numpy(raw)
        delta = coordinates[self._internal_first] - coordinates[self._internal_second]
        distance = torch.linalg.vector_norm(delta, dim=-1).clamp_min(
            self._config.epsilon_angstrom
        )
        cutoff = self._config.internal_overlap_scale * (
            self._ligand_radii[self._internal_first]
            + self._ligand_radii[self._internal_second]
        )
        overlap = (cutoff - distance).clamp_min(0.0)
        return overlap * overlap * overlap * overlap

    def _objective(
        self,
        coordinates: torch.Tensor,
    ) -> tuple[float, float, float, torch.Tensor, torch.Tensor]:
        receptor_by_atom = self._receptor_penalty_by_atom(coordinates)
        internal_by_pair = self._internal_pair_penalties(coordinates)
        receptor = float(receptor_by_atom.sum().item())
        internal = float(internal_by_pair.sum().item())
        combined = receptor + self._config.internal_overlap_weight * internal
        return receptor, internal, combined, receptor_by_atom, internal_by_pair

    def _rotor_priority(
        self,
        rotor: int,
        receptor_by_atom: torch.Tensor,
        internal_by_pair: torch.Tensor,
    ) -> float:
        receptor = float(
            receptor_by_atom[self._descendant_index_tensors[rotor]].sum().item()
        )
        pair_indices = self._cross_internal_pair_indices[rotor]
        internal = (
            0.0
            if not pair_indices
            else float(internal_by_pair[list(pair_indices)].sum().item())
        )
        return receptor + self._config.internal_overlap_weight * internal

    def _rotated_subtree(
        self,
        coordinates: torch.Tensor,
        *,
        rotor: int,
        delta_radians: float,
    ) -> torch.Tensor:
        parent = int(self._search_space.parent[rotor].item())
        if parent < 0:
            raise TorsionContactRefinementError(
                "authority marked a root atom as rotatable"
            )
        origin = coordinates[parent]
        axis = coordinates[rotor] - origin
        norm = float(torch.linalg.vector_norm(axis).item())
        if not math.isfinite(norm) or norm <= self._config.epsilon_angstrom:
            raise TorsionContactRefinementError(
                "torsion-contact central bond is degenerate"
            )
        axis = axis / norm
        indices = self._descendant_index_tensors[rotor]
        native = _native_torsion_function("p0_torsion_rotated_subtree")
        if native is not None:
            raw = native(
                coordinates.detach().cpu().numpy().astype("float64", copy=False),
                int(parent),
                int(rotor),
                indices.detach().cpu().numpy().astype("int64", copy=False),
                float(delta_radians),
            )
            return torch.from_numpy(raw)
        vectors = coordinates[indices] - origin
        cosine = math.cos(delta_radians)
        sine = math.sin(delta_radians)
        cross = torch.cross(axis.expand_as(vectors), vectors, dim=1)
        projection = (vectors * axis).sum(dim=1, keepdim=True) * axis
        rotated = vectors * cosine + cross * sine + projection * (1.0 - cosine)
        result = coordinates.clone()
        result[indices] = origin + rotated
        return result

    @staticmethod
    def _normalized_angle(value: float) -> float:
        return math.atan2(math.sin(value), math.cos(value))

    def refine(self, proposal: DockingProposal, *, max_steps: int) -> DockingProposal:
        proposal.assert_integrity()
        if proposal.fingerprint_sha256 in self._receipts:
            raise TorsionContactRefinementError("proposal was already refined")
        if type(max_steps) is not int or not 0 <= max_steps <= 10_000:
            raise TorsionContactRefinementError(
                "max_steps must be an integer in [0,10000]"
            )
        self._search_space.assert_integrity()
        if proposal.search_space_fingerprint_sha256 != (
            self._search_space.fingerprint_sha256
        ):
            raise TorsionContactRefinementError(
                "proposal is cross-wired to a different torsion search space"
            )

        baseline_v6_max_steps = min(
            max_steps,
            self._config.maximum_baseline_v6_steps,
        )
        if self._development_observer is not None:
            self._development_observer(
                "rigid_v6", "start", {"proposal_index": proposal.proposal_index}
            )
        baseline = self._v6.refine(
            proposal,
            max_steps=baseline_v6_max_steps,
        )
        baseline_receipt = dict(self._v6.receipts[proposal.fingerprint_sha256])
        if self._development_observer is not None:
            emit_coordinate_snapshot(
                self._development_observer,
                "post_v6",
                proposal,
                coordinates=baseline.coordinates,
                baseline_v6_receipt_sha256=baseline_receipt["receipt_sha256"],
            )
            self._development_observer(
                "rigid_v6", "complete", {"proposal_index": proposal.proposal_index}
            )
            self._development_observer(
                "torsion_v7", "start", {"proposal_index": proposal.proposal_index}
            )
        self._baseline_states[proposal.fingerprint_sha256] = _TorsionOptimizedState(
            coordinates=baseline.coordinates.clone(),
            torsion_angles=baseline.torsion_angles.clone(),
        )
        source_coordinates = proposal.coordinates.to(
            dtype=torch.float64,
            device="cpu",
        )
        (
            source_receptor,
            source_internal,
            source_combined,
            _source_receptor_by_atom,
            _source_internal_by_pair,
        ) = self._objective(source_coordinates)
        coordinates = baseline.coordinates.to(dtype=torch.float64, device="cpu")
        torsion_angles = baseline.torsion_angles.clone().to(
            dtype=torch.float64,
            device="cpu",
        )
        (
            baseline_receptor,
            baseline_internal,
            baseline_combined,
            receptor_by_atom,
            internal_by_pair,
        ) = self._objective(coordinates)
        current_receptor = baseline_receptor
        current_internal = baseline_internal
        current_combined = baseline_combined
        evaluation_count = 2
        torsion_trial_evaluation_count = 0
        total_torsion_path = 0.0
        accepted_moves: list[dict[str, object]] = []
        baseline_steps = int(baseline_receipt["accepted_steps"])
        remaining_steps = max(0, max_steps - baseline_steps)
        torsion_step_budget = min(
            self._config.maximum_torsion_steps,
            remaining_steps,
        )
        selection_window_reachable = bool(
            baseline_receptor + torsion_step_budget * self._config.penalty_tolerance
            >= self._config.minimum_selected_final_receptor_penalty
        )
        proposal_is_torsion_rescue = (
            proposal.proposal_index in self._source_paired_torsion_rescue_index_set
        )
        proposal_is_torsion_eligible = (
            proposal.proposal_index in self._torsion_eligible_proposal_index_set
        )
        if not proposal_is_torsion_eligible:
            torsion_evaluation_skip_reason = (
                "not_v3_or_source_paired_torsion_rescue_variant"
                if self._source_paired_torsion_rescue_profile
                else "not_v3_variant"
            )
        elif not self._rotor_indices:
            torsion_evaluation_skip_reason = "no_authority_rotor"
        elif torsion_step_budget == 0:
            torsion_evaluation_skip_reason = "no_remaining_torsion_step_budget"
        elif current_combined <= self._config.penalty_tolerance:
            torsion_evaluation_skip_reason = "objective_at_or_below_tolerance"
        elif not selection_window_reachable:
            torsion_evaluation_skip_reason = (
                "selection_window_unreachable_under_receptor_nonincrease"
            )
        else:
            torsion_evaluation_skip_reason = "none"
        torsion_evaluated = bool(
            proposal_is_torsion_eligible
            and self._rotor_indices
            and torsion_step_budget > 0
            and current_combined > self._config.penalty_tolerance
            and selection_window_reachable
        )
        evaluation_stopped_after_selection_window_became_unreachable = False

        for _ in range(torsion_step_budget if torsion_evaluated else 0):
            prioritized = sorted(
                (
                    (
                        -self._rotor_priority(
                            rotor,
                            receptor_by_atom,
                            internal_by_pair,
                        ),
                        rotor,
                    )
                    for rotor in self._rotor_indices
                ),
                key=lambda row: (row[0], row[1]),
            )[: self._config.maximum_torsions_evaluated]
            evaluated_rotors = tuple(row[1] for row in prioritized)
            best: (
                tuple[
                    float,
                    float,
                    float,
                    int,
                    int,
                    float,
                    torch.Tensor,
                    torch.Tensor,
                    torch.Tensor,
                    torch.Tensor,
                ]
                | None
            ) = None
            step = self._config.maximum_torsion_step_radians
            for _backtracking in range(self._config.maximum_backtracking_evaluations):
                if step + self._config.penalty_tolerance < (
                    self._config.minimum_torsion_step_radians
                ):
                    break
                if total_torsion_path + step > (
                    self._config.maximum_total_torsion_path_radians
                    + self._config.penalty_tolerance
                ):
                    step *= 0.5
                    continue
                for rotor in evaluated_rotors:
                    for sign_order, sign in enumerate((-1.0, 1.0)):
                        delta = sign * step
                        candidate = self._rotated_subtree(
                            coordinates,
                            rotor=rotor,
                            delta_radians=delta,
                        )
                        centroid_offset = float(
                            torch.linalg.vector_norm(
                                candidate.mean(dim=0) - self._authority.pocket.center
                            ).item()
                        )
                        if centroid_offset > (
                            self._config.maximum_centroid_offset_angstrom
                            + self._config.penalty_tolerance
                        ):
                            continue
                        (
                            receptor,
                            internal,
                            combined,
                            candidate_receptor_by_atom,
                            candidate_internal_by_pair,
                        ) = self._objective(candidate)
                        evaluation_count += 1
                        torsion_trial_evaluation_count += 1
                        if receptor > (
                            current_receptor + self._config.penalty_tolerance
                        ) or combined >= (
                            current_combined - self._config.penalty_tolerance
                        ):
                            continue
                        candidate_key = (
                            combined,
                            receptor,
                            internal,
                            rotor,
                            sign_order,
                        )
                        if best is None or candidate_key < best[:5]:
                            next_angles = torsion_angles.clone()
                            next_angles[rotor] = self._normalized_angle(
                                float(next_angles[rotor].item()) + delta
                            )
                            best = (
                                combined,
                                receptor,
                                internal,
                                rotor,
                                sign_order,
                                delta,
                                candidate,
                                next_angles,
                                candidate_receptor_by_atom,
                                candidate_internal_by_pair,
                            )
                if best is not None:
                    break
                step *= 0.5
            if best is None:
                break
            (
                current_combined,
                current_receptor,
                current_internal,
                rotor,
                _sign_order,
                delta,
                coordinates,
                torsion_angles,
                receptor_by_atom,
                internal_by_pair,
            ) = best
            total_torsion_path += abs(delta)
            accepted_moves.append(
                {
                    "rotatable_child_atom_index": rotor,
                    "delta_radians_binary64_hex": delta.hex(),
                    "receptor_penalty_binary64_hex": current_receptor.hex(),
                    "internal_penalty_binary64_hex": current_internal.hex(),
                    "combined_penalty_binary64_hex": current_combined.hex(),
                }
            )
            remaining_torsion_steps = torsion_step_budget - len(accepted_moves)
            if (
                current_receptor
                + remaining_torsion_steps * self._config.penalty_tolerance
                < self._config.minimum_selected_final_receptor_penalty
            ):
                evaluation_stopped_after_selection_window_became_unreachable = True
                break

        torsion_variant_available = bool(accepted_moves)
        optimized_coordinates = coordinates
        optimized_torsion_angles = torsion_angles
        optimized_receptor = current_receptor
        optimized_internal = current_internal
        optimized_combined = current_combined
        evaluated_moves = accepted_moves
        evaluated_total_torsion_path = total_torsion_path
        optimized_state_coordinates = optimized_coordinates.to(
            dtype=proposal.coordinates.dtype
        )
        optimized_state_torsion_angles = optimized_torsion_angles.to(
            dtype=proposal.torsion_angles.dtype
        )
        self._optimized_states[proposal.fingerprint_sha256] = _TorsionOptimizedState(
            coordinates=optimized_state_coordinates.clone(),
            torsion_angles=optimized_state_torsion_angles.clone(),
        )
        if self._development_observer is not None:
            emit_coordinate_snapshot(
                self._development_observer,
                "post_v7_optimization",
                proposal,
                coordinates=optimized_state_coordinates,
                objective_id="v7_receptor_plus_internal_quartic_overlap",
                objective_unit="angstrom^4",
                objective_semantics="geometric_overlap_proxy_not_physical_energy",
                receptor_penalty_binary64_hex=optimized_receptor.hex(),
                internal_penalty_binary64_hex=optimized_internal.hex(),
                combined_penalty_binary64_hex=optimized_combined.hex(),
                torsion_evaluated=torsion_evaluated,
                torsion_trial_evaluation_count=torsion_trial_evaluation_count,
                torsion_evaluation_skip_reason=torsion_evaluation_skip_reason,
            )
            self._development_observer(
                "torsion_v7", "complete", {"proposal_index": proposal.proposal_index}
            )
        torsion_selected = bool(
            torsion_variant_available
            and self._config.minimum_selected_final_receptor_penalty
            <= optimized_receptor
            < self._config.maximum_selected_final_receptor_penalty
        )
        if torsion_selected:
            final_coordinates = optimized_state_coordinates
            final_torsion_angles = optimized_state_torsion_angles
            final_receptor = optimized_receptor
            final_internal = optimized_internal
            final_combined = optimized_combined
            selected_moves = evaluated_moves
            selected_total_torsion_path = evaluated_total_torsion_path
        else:
            final_coordinates = baseline.coordinates
            final_torsion_angles = baseline.torsion_angles
            final_receptor = baseline_receptor
            final_internal = baseline_internal
            final_combined = baseline_combined
            selected_moves = []
            selected_total_torsion_path = 0.0
        if torsion_selected:
            selection_reason = "final_receptor_penalty_window_selected"
        elif torsion_variant_available:
            selection_reason = "v6_retained_outside_final_receptor_penalty_window"
        else:
            selection_reason = "v6_baseline_retained_no_torsion_objective_reduction"
        clearance_measurement_target = bool(
            self._source_paired_torsion_rescue_profile and proposal_is_torsion_rescue
        )
        clearance_measurement_evaluated = False
        clearance_measurement_unavailable_reason = "not_source_paired_rescue_target"
        clearance_radii_policy_sha256 = ""
        baseline_v6_minimum_vdw_surface_gap = ""
        optimized_minimum_vdw_surface_gap = ""
        optimized_coordinates_sha256 = ""
        clearance_ligand_atom_count = 0
        clearance_receptor_atom_count = 0
        clearance_full_cartesian_pair_count = 0
        if clearance_measurement_target:
            clearance_ligand_atom_count = len(self._ligand_radii)
            clearance_receptor_atom_count = len(self._receptor_radii)
            clearance_full_cartesian_pair_count = (
                clearance_ligand_atom_count * clearance_receptor_atom_count
            )
        if clearance_measurement_target and (
            clearance_full_cartesian_pair_count > MAX_RECEPTOR_CLEARANCE_PAIR_COUNT
        ):
            clearance_measurement_unavailable_reason = (
                "full_cartesian_pair_count_exceeds_fixed_bound"
            )
        elif clearance_measurement_target:
            clearance_measurement_evaluated = True
            clearance_measurement_unavailable_reason = "none"
            baseline_clearance = _receptor_clearance_statistics(
                baseline.coordinates,
                receptor_coordinates=self._receptor_coordinates,
                ligand_radii=self._ligand_radii,
                receptor_radii=self._receptor_radii,
                receptor_atom_indices=tuple(self._authority.receptor_atom_indices),
            )
            optimized_clearance = _receptor_clearance_statistics(
                optimized_state_coordinates,
                receptor_coordinates=self._receptor_coordinates,
                ligand_radii=self._ligand_radii,
                receptor_radii=self._receptor_radii,
                receptor_atom_indices=tuple(self._authority.receptor_atom_indices),
            )
            clearance_radii_policy_sha256 = self._radii_policy_sha256
            baseline_v6_minimum_vdw_surface_gap = (
                baseline_clearance.minimum_vdw_surface_gap_angstrom.hex()
            )
            optimized_minimum_vdw_surface_gap = (
                optimized_clearance.minimum_vdw_surface_gap_angstrom.hex()
            )
            optimized_coordinates_sha256 = coordinate_fingerprint(
                optimized_state_coordinates
            )
        receipt: dict[str, object] = {
            "schema_id": (
                INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_RECEIPT_SCHEMA_ID
                if self._source_paired_torsion_rescue_profile
                else INTERACTION_AWARE_TORSION_CONTACT_RECEIPT_V7_SCHEMA_ID
            ),
            "source_proposal_sha256": proposal.fingerprint_sha256,
            "config_sha256": self.config_fingerprint_sha256,
            "lane": (
                (
                    "source_paired_torsion_rescue"
                    if proposal_is_torsion_rescue
                    else "torsion_contact_v7_rescue"
                )
                if torsion_selected
                else "rigid_v6_retained"
            ),
            "selection_reason": selection_reason,
            "baseline_v6_receipt_sha256": baseline_receipt["receipt_sha256"],
            "baseline_v6_receipt_payload": baseline_receipt,
            "baseline_v6_max_steps": baseline_v6_max_steps,
            "v3_proposal_indices": list(self._v3_proposal_indices),
            "rotatable_child_atom_indices": list(self._rotor_indices),
            "torsion_step_budget": torsion_step_budget,
            "selection_window_reachable_from_baseline_v6_receptor_penalty": (
                selection_window_reachable
            ),
            "torsion_evaluation_skip_reason": torsion_evaluation_skip_reason,
            "evaluation_stopped_after_selection_window_became_unreachable": (
                evaluation_stopped_after_selection_window_became_unreachable
            ),
            "torsion_evaluated": torsion_evaluated,
            "torsion_variant_available": torsion_variant_available,
            "torsion_selected": torsion_selected,
            "evaluated_torsion_steps": len(evaluated_moves),
            "evaluated_torsion_moves": evaluated_moves,
            "evaluated_total_torsion_path_radians_binary64_hex": (
                evaluated_total_torsion_path.hex()
            ),
            "accepted_torsion_steps": len(selected_moves),
            "accepted_torsion_moves": selected_moves,
            "objective_evaluation_count": evaluation_count,
            "fixed_objective_evaluation_count": 2,
            "torsion_trial_objective_evaluation_count": (
                torsion_trial_evaluation_count
            ),
            "initial_receptor_penalty_binary64_hex": source_receptor.hex(),
            "baseline_v6_receptor_penalty_binary64_hex": (baseline_receptor.hex()),
            "optimized_receptor_penalty_binary64_hex": (optimized_receptor.hex()),
            "final_receptor_penalty_binary64_hex": final_receptor.hex(),
            "initial_internal_penalty_binary64_hex": source_internal.hex(),
            "baseline_v6_internal_penalty_binary64_hex": (baseline_internal.hex()),
            "optimized_internal_penalty_binary64_hex": optimized_internal.hex(),
            "final_internal_penalty_binary64_hex": final_internal.hex(),
            "initial_combined_penalty_binary64_hex": source_combined.hex(),
            "baseline_v6_combined_penalty_binary64_hex": (baseline_combined.hex()),
            "optimized_combined_penalty_binary64_hex": (optimized_combined.hex()),
            "final_combined_penalty_binary64_hex": final_combined.hex(),
            "initial_penalty_binary64_hex": source_combined.hex(),
            "final_penalty_binary64_hex": final_combined.hex(),
            "generic_penalty_scope": (
                "source_proposal_to_final_coordinates_v7_objective"
            ),
            "baseline_v6_penalty_scope": ("post_v6_coordinates_v7_objective"),
            "minimum_selected_final_receptor_penalty_binary64_hex": (
                self._config.minimum_selected_final_receptor_penalty.hex()
            ),
            "maximum_selected_final_receptor_penalty_binary64_hex": (
                self._config.maximum_selected_final_receptor_penalty.hex()
            ),
            "total_torsion_path_radians_binary64_hex": (
                selected_total_torsion_path.hex()
            ),
            "accepted_steps": baseline_steps + len(selected_moves),
            "accepted_translation_steps": baseline_receipt.get(
                "accepted_translation_steps",
                baseline_steps,
            ),
            "accepted_rigid_rotation_steps": baseline_receipt.get(
                "accepted_rotation_steps", 0
            ),
            "accepted_rotation_steps": (
                int(baseline_receipt.get("accepted_rotation_steps", 0))
                + len(selected_moves)
            ),
            "accepted_rotation_steps_include_torsion": True,
            "line_search_evaluation_count": (
                int(baseline_receipt.get("line_search_evaluation_count", 0))
                + torsion_trial_evaluation_count
            ),
            "fallback_direction_step_count": baseline_receipt.get(
                "fallback_direction_step_count",
                0,
            ),
            "original_pose_valid": baseline_receipt["original_pose_valid"],
            "total_translation_binary64_hex": baseline_receipt[
                "total_translation_binary64_hex"
            ],
            "total_rotation_vector_binary64_hex": baseline_receipt[
                "total_rotation_vector_binary64_hex"
            ],
            "pre_coordinates_sha256": baseline_receipt["pre_coordinates_sha256"],
            "baseline_coordinates_sha256": coordinate_fingerprint(baseline.coordinates),
            "post_coordinates_sha256": coordinate_fingerprint(final_coordinates),
            "ranking_score_reused_as_physical_energy": False,
            "posebusters_or_rmsd_used_for_selection": False,
            "source_lane_retained": True,
            "scientifically_validated": False,
        }
        if self._source_paired_torsion_rescue_profile:
            receipt.update(
                {
                    "legacy_v7_receipt_schema_id": (
                        INTERACTION_AWARE_TORSION_CONTACT_RECEIPT_V7_SCHEMA_ID
                    ),
                    "source_paired_torsion_rescue_profile": True,
                    "source_paired_torsion_rescue_pairs": [
                        {
                            "target_proposal_index": target,
                            "parent_proposal_index": parent,
                        }
                        for target, parent in (self._source_paired_torsion_rescue_pairs)
                    ],
                    "source_paired_torsion_rescue_allocation_sha256": (
                        self._source_paired_torsion_rescue_allocation.allocation_sha256
                    ),
                    "source_paired_torsion_rescue_policy_sha256": (
                        self._source_paired_torsion_rescue_allocation.rescue_policy_sha256
                    ),
                    "source_paired_torsion_rescue_guidance_context_sha256": (
                        self._source_paired_torsion_rescue_allocation.guidance_context_sha256
                    ),
                    "source_paired_torsion_rescue_budget_sha256": (
                        self._source_paired_torsion_rescue_allocation.budget_sha256
                    ),
                    "source_paired_torsion_rescue_variant_cap": (
                        MAX_SOURCE_PAIRED_TORSION_RESCUE_VARIANTS
                    ),
                    "proposal_torsion_eligibility_lane": (
                        "source_paired_torsion_rescue_variant"
                        if proposal_is_torsion_rescue
                        else (
                            "uniform_v3_rigid_ensemble"
                            if proposal.proposal_index in self._v3_proposal_index_set
                            else "ineligible_source_or_other_lane"
                        )
                    ),
                    "source_paired_parent_proposal_index": (
                        self._source_paired_torsion_rescue_parent_by_target.get(
                            proposal.proposal_index
                        )
                    ),
                    "nested_v6_treated_proposal_as_v3_variant": (
                        proposal.proposal_index in self._v3_proposal_index_set
                    ),
                    "rescue_target_excluded_from_nested_v3_indices": (
                        proposal_is_torsion_rescue
                    ),
                    "result_dependent_eligibility": False,
                    "clearance_measurement_evaluated": (
                        clearance_measurement_evaluated
                    ),
                    "clearance_measurement_unavailable_reason": (
                        clearance_measurement_unavailable_reason
                    ),
                    "clearance_radii_policy_sha256": (clearance_radii_policy_sha256),
                    "clearance_ligand_atom_count": clearance_ligand_atom_count,
                    "clearance_receptor_atom_count": clearance_receptor_atom_count,
                    "clearance_full_cartesian_pair_count": (
                        clearance_full_cartesian_pair_count
                    ),
                    "clearance_pair_count_bound": (MAX_RECEPTOR_CLEARANCE_PAIR_COUNT),
                    "baseline_v6_minimum_vdw_surface_gap_angstrom_binary64_hex": (
                        baseline_v6_minimum_vdw_surface_gap
                    ),
                    "optimized_minimum_vdw_surface_gap_angstrom_binary64_hex": (
                        optimized_minimum_vdw_surface_gap
                    ),
                    "optimized_coordinates_sha256": optimized_coordinates_sha256,
                    "development_only": True,
                    "stage0_eligible": False,
                    "fresh_execution_authorized": False,
                    "claim_safe": False,
                }
            )
        receipt_sha256 = _sha256(receipt)
        receipt["receipt_sha256"] = receipt_sha256
        refined = proposal.with_refined_coordinates(
            final_coordinates,
            refiner_id=self.refiner_id,
            refiner_version=self.refiner_version,
            refinement_receipt_sha256=receipt_sha256,
            torsion_angles=final_torsion_angles,
        )
        activation_projection: Mapping[str, object] | None = None
        if clearance_measurement_evaluated:
            raw_projection = self._activation_snapshot_projection(
                proposal=proposal,
                refined=refined,
                receipt=receipt,
                baseline_state=_TorsionOptimizedState(
                    coordinates=baseline.coordinates,
                    torsion_angles=baseline.torsion_angles,
                ),
                optimized_state=_TorsionOptimizedState(
                    coordinates=optimized_state_coordinates,
                    torsion_angles=optimized_state_torsion_angles,
                ),
                baseline_clearance=baseline_clearance,
                optimized_clearance=optimized_clearance,
                baseline_receptor_objective=baseline_receptor,
                baseline_internal_objective=baseline_internal,
                baseline_combined_objective=baseline_combined,
                optimized_receptor_objective=optimized_receptor,
                optimized_internal_objective=optimized_internal,
                optimized_combined_objective=optimized_combined,
            )
            frozen_projection = _freeze_activation_json(raw_projection)
            if not isinstance(frozen_projection, Mapping):
                raise TorsionContactRefinementError(
                    "source-paired activation projection is invalid"
                )
            activation_projection = frozen_projection
        self._receipts[proposal.fingerprint_sha256] = MappingProxyType(receipt)
        if activation_projection is not None:
            self._activation_snapshot_projections[proposal.fingerprint_sha256] = (
                activation_projection
            )
        emit_coordinate_snapshot(
            self._development_observer,
            "refinement_selected",
            refined,
            parent_proposal_fingerprint_sha256=proposal.fingerprint_sha256,
            refinement_receipt_sha256=receipt_sha256,
            selection_reason=selection_reason,
            torsion_selected=torsion_selected,
            objective_id="v7_receptor_plus_internal_quartic_overlap",
            objective_unit="angstrom^4",
            objective_semantics="geometric_overlap_proxy_not_physical_energy",
            final_penalty_binary64_hex=final_combined.hex(),
        )
        return refined


    def _batch_config_arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        v6 = self._v6
        v2 = v6._v2._config
        v3 = v6._v3._config
        clearance = v6._clearance_v3._config
        v7 = self._config
        v2_params = np.asarray(
            [
                v2.overlap_scale,
                v2.maximum_step_angstrom,
                v2.minimum_step_angstrom,
                v2.maximum_total_translation_angstrom,
                v2.maximum_backtracking_evaluations,
                v2.penalty_tolerance,
                v2.epsilon_angstrom,
            ],
            dtype=np.float64,
        )
        v3_params = np.asarray(
            [
                v3.overlap_scale,
                v3.maximum_step_angstrom,
                v3.minimum_step_angstrom,
                v3.maximum_total_translation_angstrom,
                v3.maximum_rotation_step_radians,
                v3.minimum_rotation_step_radians,
                v3.maximum_total_rotation_radians,
                v3.maximum_rotation_steps,
                v3.minimum_rotation_relative_penalty_reduction,
                v3.maximum_centroid_offset_angstrom,
                v3.maximum_backtracking_evaluations,
                v3.penalty_tolerance,
                v3.epsilon_angstrom,
            ],
            dtype=np.float64,
        )
        clearance_params = np.asarray(
            [
                clearance.overlap_scale,
                clearance.maximum_step_angstrom,
                clearance.minimum_step_angstrom,
                clearance.maximum_total_translation_angstrom,
                clearance.maximum_rotation_step_radians,
                clearance.minimum_rotation_step_radians,
                clearance.maximum_total_rotation_radians,
                clearance.maximum_rotation_steps,
                clearance.minimum_rotation_relative_penalty_reduction,
                clearance.maximum_centroid_offset_angstrom,
                clearance.maximum_backtracking_evaluations,
                clearance.penalty_tolerance,
                clearance.epsilon_angstrom,
            ],
            dtype=np.float64,
        )
        v7_params = np.asarray(
            [
                v7.receptor_overlap_scale,
                v7.internal_overlap_scale,
                v7.internal_overlap_weight,
                v7.maximum_baseline_v6_steps,
                v7.maximum_torsions_evaluated,
                v7.maximum_torsion_steps,
                v7.maximum_backtracking_evaluations,
                v7.maximum_torsion_step_radians,
                v7.minimum_torsion_step_radians,
                v7.maximum_total_torsion_path_radians,
                v7.maximum_centroid_offset_angstrom,
                v7.minimum_selected_final_receptor_penalty,
                v7.maximum_selected_final_receptor_penalty,
                v7.penalty_tolerance,
                v7.epsilon_angstrom,
            ],
            dtype=np.float64,
        )
        return v2_params, v3_params, clearance_params, v7_params

    def _batch_supported(self, proposals: tuple[DockingProposal, ...], max_steps: int) -> bool:
        if not proposals or self._development_observer is not None:
            return False
        if self._source_paired_torsion_rescue_profile:
            return False
        if type(max_steps) is not int or not 1 <= max_steps <= 10_000:
            return False
        fingerprints = [proposal.fingerprint_sha256 for proposal in proposals]
        if len(fingerprints) != len(set(fingerprints)):
            return False
        if any(fingerprint in self._receipts for fingerprint in fingerprints):
            return False
        for proposal in proposals:
            try:
                proposal.assert_integrity()
            except Exception:
                return False
            if proposal.search_space_fingerprint_sha256 != (
                self._search_space.fingerprint_sha256
            ):
                return False
        return True

    def refine_batch(
        self,
        proposals: Sequence[DockingProposal],
        *,
        max_steps: int,
    ) -> tuple[DockingProposal, ...]:
        """Refine multiple proposals in one native batch call when available.

        The native path performs the complete V6/V7 external loops in a single
        Rust/Rayon call.  Missing native functions, unsupported profiles, or
        the environment toggle fall back losslessly to the Python loops.
        """
        ordered = tuple(proposals)
        if not ordered:
            return ()
        native = _native_torsion_function("p0_torsion_contact_batch_refine")
        if native is None or not self._batch_supported(ordered, max_steps):
            return tuple(
                self.refine(proposal, max_steps=max_steps)
                for proposal in ordered
            )
        coordinates_np = np.ascontiguousarray(
            np.stack(
                [
                    proposal.coordinates.to(dtype=torch.float64, device="cpu")
                    .detach()
                    .cpu()
                    .numpy()
                    for proposal in ordered
                ]
            ),
            dtype=np.float64,
        )
        angles_np = np.ascontiguousarray(
            np.stack(
                [
                    proposal.torsion_angles.to(dtype=torch.float64, device="cpu")
                    .detach()
                    .cpu()
                    .numpy()
                    for proposal in ordered
                ]
            ),
            dtype=np.float64,
        )
        rotor_indices = list(self._rotor_indices)
        descendants = [
            [int(index) for index in self._descendants[rotor]]
            for rotor in rotor_indices
        ]
        cross_pairs = [
            [int(index) for index in self._cross_internal_pair_indices[rotor]]
            for rotor in rotor_indices
        ]
        v3_mask = np.asarray(
            [proposal.proposal_index in self._v3_proposal_index_set for proposal in ordered],
            dtype=np.uint8,
        )
        torsion_eligible_mask = np.asarray(
            [
                proposal.proposal_index in self._torsion_eligible_proposal_index_set
                for proposal in ordered
            ],
            dtype=np.uint8,
        )
        v2_params, v3_params, clearance_params, v7_params = self._batch_config_arrays()
        raw = native(
            coordinates_np,
            angles_np,
            np.ascontiguousarray(self._ligand_radii.detach().cpu().numpy(), dtype=np.float64),
            np.ascontiguousarray(
                self._internal_first.detach().cpu().numpy(), dtype=np.int64
            ),
            np.ascontiguousarray(
                self._internal_second.detach().cpu().numpy(), dtype=np.int64
            ),
            np.ascontiguousarray(
                self._receptor_coordinates.detach().cpu().numpy(), dtype=np.float64
            ),
            np.ascontiguousarray(
                self._receptor_radii.detach().cpu().numpy(), dtype=np.float64
            ),
            np.ascontiguousarray(
                self._search_space.parent.detach().cpu().numpy(), dtype=np.int64
            ),
            np.asarray(rotor_indices, dtype=np.int64),
            descendants,
            cross_pairs,
            v3_mask,
            torsion_eligible_mask,
            np.ascontiguousarray(
                self._authority.pocket.center.to(dtype=torch.float64).cpu().numpy(),
                dtype=np.float64,
            ),
            float(self._authority.pocket.radius_angstrom),
            int(max_steps),
            v2_params,
            v3_params,
            clearance_params,
            v7_params,
        )
        final_coordinates = np.asarray(raw["final_coordinates"], dtype=np.float64)
        baseline_coordinates = np.asarray(raw["baseline_coordinates"], dtype=np.float64)
        optimized_coordinates = np.asarray(raw["optimized_coordinates"], dtype=np.float64)
        final_angles = np.asarray(raw["final_torsion_angles"], dtype=np.float64)
        optimized_angles = np.asarray(raw["optimized_torsion_angles"], dtype=np.float64)
        stats_list = list(raw["stats"])
        refined_results: list[DockingProposal] = []
        for index, proposal in enumerate(ordered):
            stats = dict(stats_list[index])
            v6_stats = dict(stats["v6_selected"])
            final_coords_tensor = torch.from_numpy(
                final_coordinates[index].copy()
            ).to(dtype=proposal.coordinates.dtype)
            v6_receipt_payload = {
                "schema_id": (
                    "betelgeuze.engine_v2_interaction_aware_rigid_hybrid_clearance_ensemble_receipt/6.0.0"
                ),
                "source_proposal_sha256": proposal.fingerprint_sha256,
                "config_sha256": self._v6.config_fingerprint_sha256,
                "lane": str(stats["v6_lane"]),
                "selection_reason": str(stats["v6_selection_reason"]),
                "baseline_duplicate_of_v2_refinement": bool(stats["baseline_duplicate"]),
                "clearance_evaluated": bool(stats["clearance_evaluated"]),
                "clearance_selected": bool(stats["clearance_selected"]),
                "accepted_steps": int(v6_stats["accepted_steps"]),
                "accepted_translation_steps": int(
                    v6_stats["accepted_translation_steps"]
                ),
                "accepted_rotation_steps": int(v6_stats["accepted_rotation_steps"]),
                "initial_penalty_binary64_hex": float(
                    v6_stats["initial_penalty"]
                ).hex(),
                "final_penalty_binary64_hex": float(
                    v6_stats["final_penalty"]
                ).hex(),
                "native_batch_stats_only": True,
            }
            v6_receipt_payload["receipt_sha256"] = _sha256(v6_receipt_payload)
            selected_optimized = bool(stats["torsion_selected"])
            receipt: dict[str, object] = {
                "schema_id": INTERACTION_AWARE_TORSION_CONTACT_RECEIPT_V7_SCHEMA_ID,
                "source_proposal_sha256": proposal.fingerprint_sha256,
                "config_sha256": self.config_fingerprint_sha256,
                "lane": (
                    "torsion_contact_v7_rescue"
                    if selected_optimized
                    else "rigid_v6_retained"
                ),
                "selection_reason": str(stats["selection_reason"]),
                "native_batch": True,
                "native_batch_kernel_id": "betelgeuze.engine_v2_native.torsion_contact_refinement.rust/1.0.0",
                "pre_coordinates_sha256": coordinate_fingerprint(
                    proposal.coordinates
                ),
                "post_coordinates_sha256": coordinate_fingerprint(
                    final_coords_tensor
                ),
                "source_lane_retained": True,
                "scientifically_validated": False,
                "ranking_score_reused_as_physical_energy": False,
                "posebusters_or_rmsd_used_for_selection": False,
                "baseline_v6_receipt_sha256": v6_receipt_payload["receipt_sha256"],
                "baseline_v6_receipt_payload": v6_receipt_payload,
                "torsion_evaluated": bool(stats["torsion_evaluated"]),
                "torsion_variant_available": bool(stats["torsion_variant_available"]),
                "torsion_selected": selected_optimized,
                "torsion_evaluation_skip_reason": str(stats["torsion_skip_reason"]),
                "accepted_torsion_steps": (
                    int(stats["accepted_torsion_steps"])
                    if selected_optimized
                    else 0
                ),
                "evaluated_torsion_steps": int(stats["evaluated_torsion_steps"]),
                "torsion_trial_objective_evaluation_count": int(
                    stats["torsion_trial_count"]
                ),
                "objective_evaluation_count": int(stats["evaluation_count"]),
                "accepted_steps": int(v6_stats["accepted_steps"])
                + (
                    int(stats["accepted_torsion_steps"])
                    if selected_optimized
                    else 0
                ),
                "initial_receptor_penalty_binary64_hex": float(
                    stats["source_receptor"]
                ).hex(),
                "baseline_v6_receptor_penalty_binary64_hex": float(
                    stats["baseline_receptor"]
                ).hex(),
                "optimized_receptor_penalty_binary64_hex": float(
                    stats["optimized_receptor"]
                ).hex(),
                "final_receptor_penalty_binary64_hex": float(
                    stats["final_receptor"]
                ).hex(),
                "initial_internal_penalty_binary64_hex": float(
                    stats["source_internal"]
                ).hex(),
                "baseline_v6_internal_penalty_binary64_hex": float(
                    stats["baseline_internal"]
                ).hex(),
                "optimized_internal_penalty_binary64_hex": float(
                    stats["optimized_internal"]
                ).hex(),
                "final_internal_penalty_binary64_hex": float(
                    stats["final_internal"]
                ).hex(),
                "initial_combined_penalty_binary64_hex": float(
                    stats["source_combined"]
                ).hex(),
                "baseline_v6_combined_penalty_binary64_hex": float(
                    stats["baseline_combined"]
                ).hex(),
                "optimized_combined_penalty_binary64_hex": float(
                    stats["optimized_combined"]
                ).hex(),
                "final_combined_penalty_binary64_hex": float(
                    stats["final_combined"]
                ).hex(),
                "total_torsion_path_radians_binary64_hex": float(
                    stats["total_torsion_path"]
                ).hex(),
                "torsion_step_budget": int(stats["torsion_step_budget"]),
                "evaluation_stopped_after_selection_window_became_unreachable": bool(
                    stats["stopped_unreachable"]
                ),
                "evaluated_torsion_moves": [
                    {
                        "rotatable_child_atom_index": int(move[0]),
                        "delta_radians_binary64_hex": float(move[1]).hex(),
                        "receptor_penalty_binary64_hex": float(move[2]).hex(),
                        "internal_penalty_binary64_hex": float(move[3]).hex(),
                        "combined_penalty_binary64_hex": float(move[4]).hex(),
                    }
                    for move in stats["moves"]
                ],
                "accepted_rotation_steps_include_torsion": True,
                "historical_receptor_penalty_window_enabled": False,
                "batch_stats": stats,
            }
            receipt["accepted_torsion_moves"] = (
                receipt["evaluated_torsion_moves"] if selected_optimized else []
            )
            receipt_sha256 = _sha256(receipt)
            receipt["receipt_sha256"] = receipt_sha256
            final_angles_tensor = torch.from_numpy(
                final_angles[index].copy()
            ).to(dtype=proposal.torsion_angles.dtype)
            refined = proposal.with_refined_coordinates(
                final_coords_tensor,
                refiner_id=self.refiner_id,
                refiner_version=self.refiner_version,
                refinement_receipt_sha256=receipt_sha256,
                torsion_angles=final_angles_tensor,
            )
            self._baseline_states[proposal.fingerprint_sha256] = _TorsionOptimizedState(
                coordinates=torch.from_numpy(
                    baseline_coordinates[index].copy()
                ).to(dtype=proposal.coordinates.dtype),
                torsion_angles=proposal.torsion_angles.clone(),
            )
            self._optimized_states[proposal.fingerprint_sha256] = _TorsionOptimizedState(
                coordinates=torch.from_numpy(
                    optimized_coordinates[index].copy()
                ).to(dtype=proposal.coordinates.dtype),
                torsion_angles=torch.from_numpy(
                    optimized_angles[index].copy()
                ).to(dtype=proposal.torsion_angles.dtype),
            )
            self._receipts[proposal.fingerprint_sha256] = MappingProxyType(receipt)
            refined_results.append(refined)
        return tuple(refined_results)


class InteractionAwareTorsionClearanceEnsembleRefinerV8:
    """Development-only clearance selection over exact V7 optimized states."""

    refiner_id = INTERACTION_AWARE_TORSION_CLEARANCE_REFINER_V8_ID
    refiner_version = INTERACTION_AWARE_TORSION_CLEARANCE_REFINER_V8_VERSION

    def __init__(
        self,
        authority: AuthenticatedDockingProblem,
        receptor_system: AllAtomSystem,
        ligand_system: AllAtomSystem,
        *,
        implementation_source_sha256: str,
        v3_proposal_indices: tuple[int, ...],
        clearance_guard_config: InteractionAwareTorsionClearanceConfigV8 | None = None,
        torsion_config: InteractionAwareTorsionContactConfigV7 | None = None,
        v2_config: InteractionAwareRigidConfigV2 | None = None,
        v3_config: InteractionAwareRigidConfigV3 | None = None,
        clearance_config: InteractionAwareRigidClearanceConfigV4 | None = None,
        radii_policy: VdwContactPolicy | None = None,
    ) -> None:
        selected_guard = (
            clearance_guard_config or InteractionAwareTorsionClearanceConfigV8()
        )
        selected_policy = radii_policy or VdwContactPolicy()
        self._v7 = InteractionAwareTorsionContactEnsembleRefinerV7(
            authority,
            receptor_system,
            ligand_system,
            implementation_source_sha256=implementation_source_sha256,
            v3_proposal_indices=v3_proposal_indices,
            torsion_config=torsion_config,
            v2_config=v2_config,
            v3_config=v3_config,
            clearance_config=clearance_config,
            radii_policy=selected_policy,
        )
        self._authority = authority
        self._config = selected_guard
        self._implementation_source_sha256 = implementation_source_sha256
        self._v3_proposal_indices = tuple(v3_proposal_indices)
        self._receptor_atom_indices = tuple(authority.receptor_atom_indices)
        self._receptor_coordinates = self._v7._receptor_coordinates.clone()
        self._receptor_radii = self._v7._receptor_radii.clone()
        self._ligand_radii = self._v7._ligand_radii.clone()
        self._component_config_fingerprint_sha256 = _sha256(
            {
                "schema_id": INTERACTION_AWARE_TORSION_CLEARANCE_CONFIG_V8_SCHEMA_ID,
                "legacy_v7_config_sha256": self._v7.config_fingerprint_sha256,
                "clearance_guard_config_sha256": selected_guard.fingerprint_sha256,
                "radii_policy_sha256": selected_policy.fingerprint_sha256,
                "authority_input_receipt_sha256": authority.input_receipt_sha256,
                "v3_proposal_indices": list(v3_proposal_indices),
                "source_lane_retained": True,
                "stage0_eligible": False,
                "scientifically_validated": False,
            }
        )
        self._receipts: dict[str, Mapping[str, object]] = {}
        self._legacy_results: dict[str, tuple[int, DockingProposal]] = {}

    @property
    def problem_fingerprint_sha256(self) -> str:
        return self._v7.problem_fingerprint_sha256

    @property
    def config_fingerprint_sha256(self) -> str:
        return self._component_config_fingerprint_sha256

    @property
    def implementation_source_sha256(self) -> str:
        if self._v7.implementation_source_sha256 != self._implementation_source_sha256:
            raise TorsionContactRefinementError(
                "nested V7 implementation identity changed"
            )
        return self._implementation_source_sha256

    @property
    def receipts(self) -> Mapping[str, Mapping[str, object]]:
        return MappingProxyType(
            {
                key: MappingProxyType(deepcopy(dict(receipt)))
                for key, receipt in self._receipts.items()
            }
        )

    def _clearance_statistics(
        self,
        coordinates: torch.Tensor,
    ) -> _ReceptorClearanceStatistics:
        return _receptor_clearance_statistics(
            coordinates,
            receptor_coordinates=self._receptor_coordinates,
            ligand_radii=self._ligand_radii,
            receptor_radii=self._receptor_radii,
            receptor_atom_indices=self._receptor_atom_indices,
        )

    def refine(self, proposal: DockingProposal, *, max_steps: int) -> DockingProposal:
        proposal.assert_integrity()
        if proposal.fingerprint_sha256 in self._receipts:
            raise TorsionContactRefinementError("proposal was already refined")
        if type(max_steps) is not int or not 0 <= max_steps <= 10_000:
            raise TorsionContactRefinementError(
                "max_steps must be an integer in [0,10000]"
            )
        cached_legacy = self._legacy_results.get(proposal.fingerprint_sha256)
        if cached_legacy is None:
            legacy_v7 = self._v7.refine(proposal, max_steps=max_steps)
            self._legacy_results[proposal.fingerprint_sha256] = (
                max_steps,
                legacy_v7,
            )
        else:
            cached_max_steps, legacy_v7 = cached_legacy
            if cached_max_steps != max_steps:
                raise TorsionContactRefinementError(
                    "experimental V8 retry must use the original max_steps"
                )
        legacy_v7_receipt = dict(self._v7.receipts[proposal.fingerprint_sha256])
        legacy_projection = dict(legacy_v7_receipt)
        legacy_receipt_sha256 = legacy_projection.pop("receipt_sha256", "")
        if (
            legacy_receipt_sha256 != _sha256(legacy_projection)
            or legacy_v7_receipt.get("source_proposal_sha256")
            != proposal.fingerprint_sha256
        ):
            raise TorsionContactRefinementError("nested V7 receipt is invalid")
        optimized_state = self._v7._optimized_state_for_experimental_v8(
            proposal.fingerprint_sha256
        )
        baseline_state = self._v7._baseline_state_for_experimental_v8(
            proposal.fingerprint_sha256
        )
        (
            observed_baseline_receptor,
            observed_baseline_internal,
            observed_baseline_combined,
            _baseline_receptor_by_atom,
            _baseline_internal_by_pair,
        ) = self._v7._objective(
            baseline_state.coordinates.to(dtype=torch.float64, device="cpu")
        )
        (
            observed_optimized_receptor,
            observed_optimized_internal,
            observed_optimized_combined,
            _receptor_by_atom,
            _internal_by_pair,
        ) = self._v7._objective(
            optimized_state.coordinates.to(dtype=torch.float64, device="cpu")
        )
        (
            observed_legacy_final_receptor,
            observed_legacy_final_internal,
            observed_legacy_final_combined,
            _legacy_final_receptor_by_atom,
            _legacy_final_internal_by_pair,
        ) = self._v7._objective(
            legacy_v7.coordinates.to(dtype=torch.float64, device="cpu")
        )
        try:
            baseline_receptor = float.fromhex(
                str(legacy_v7_receipt["baseline_v6_receptor_penalty_binary64_hex"])
            )
            baseline_internal = float.fromhex(
                str(legacy_v7_receipt["baseline_v6_internal_penalty_binary64_hex"])
            )
            baseline_combined = float.fromhex(
                str(legacy_v7_receipt["baseline_v6_combined_penalty_binary64_hex"])
            )
            optimized_receptor = float.fromhex(
                str(legacy_v7_receipt["optimized_receptor_penalty_binary64_hex"])
            )
            optimized_internal = float.fromhex(
                str(legacy_v7_receipt["optimized_internal_penalty_binary64_hex"])
            )
            optimized_combined = float.fromhex(
                str(legacy_v7_receipt["optimized_combined_penalty_binary64_hex"])
            )
            legacy_final_receptor = float.fromhex(
                str(legacy_v7_receipt["final_receptor_penalty_binary64_hex"])
            )
            legacy_final_internal = float.fromhex(
                str(legacy_v7_receipt["final_internal_penalty_binary64_hex"])
            )
            legacy_final_combined = float.fromhex(
                str(legacy_v7_receipt["final_combined_penalty_binary64_hex"])
            )
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise TorsionContactRefinementError(
                "nested V7 objective receipt is invalid"
            ) from exc
        tolerance = self._v7._config.penalty_tolerance
        optimized_dtype = optimized_state.coordinates.dtype
        precision = (
            float(torch.finfo(optimized_dtype).eps)
            if optimized_dtype.is_floating_point
            else 0.0
        )
        validation_scale = max(
            1.0,
            abs(observed_optimized_receptor),
            abs(observed_optimized_internal),
            abs(observed_optimized_combined),
            abs(observed_baseline_receptor),
            abs(observed_baseline_internal),
            abs(observed_baseline_combined),
            abs(observed_legacy_final_receptor),
            abs(observed_legacy_final_internal),
            abs(observed_legacy_final_combined),
            abs(optimized_receptor),
            abs(optimized_internal),
            abs(optimized_combined),
        )
        objective_validation_tolerance = max(
            tolerance,
            128.0 * precision * validation_scale,
        )
        if (
            any(
                not math.isfinite(value) or value < 0.0
                for value in (
                    baseline_receptor,
                    baseline_internal,
                    baseline_combined,
                    optimized_receptor,
                    optimized_internal,
                    optimized_combined,
                    legacy_final_receptor,
                    legacy_final_internal,
                    legacy_final_combined,
                )
            )
            or abs(observed_optimized_receptor - optimized_receptor)
            > objective_validation_tolerance
            or abs(observed_optimized_internal - optimized_internal)
            > objective_validation_tolerance
            or abs(observed_optimized_combined - optimized_combined)
            > objective_validation_tolerance
            or abs(observed_baseline_receptor - baseline_receptor)
            > objective_validation_tolerance
            or abs(observed_baseline_internal - baseline_internal)
            > objective_validation_tolerance
            or abs(observed_baseline_combined - baseline_combined)
            > objective_validation_tolerance
            or abs(observed_legacy_final_receptor - legacy_final_receptor)
            > objective_validation_tolerance
            or abs(observed_legacy_final_internal - legacy_final_internal)
            > objective_validation_tolerance
            or abs(observed_legacy_final_combined - legacy_final_combined)
            > objective_validation_tolerance
        ):
            raise TorsionContactRefinementError(
                "nested V7 optimized objective is cross-wired"
            )
        baseline_receptor = observed_baseline_receptor
        baseline_internal = observed_baseline_internal
        baseline_combined = observed_baseline_combined
        optimized_receptor = observed_optimized_receptor
        optimized_internal = observed_optimized_internal
        optimized_combined = observed_optimized_combined
        legacy_final_receptor = observed_legacy_final_receptor
        legacy_final_internal = observed_legacy_final_internal
        legacy_final_combined = observed_legacy_final_combined
        legacy_clearance = self._clearance_statistics(legacy_v7.coordinates)
        optimized_clearance = self._clearance_statistics(optimized_state.coordinates)
        torsion_variant_available = bool(
            legacy_v7_receipt.get("torsion_variant_available")
        )
        legacy_v7_selected = bool(legacy_v7_receipt.get("torsion_selected"))
        combined_guard = bool(optimized_combined < baseline_combined - tolerance)
        receptor_guard = bool(optimized_receptor <= baseline_receptor + tolerance)
        internal_guard = bool(optimized_internal <= baseline_internal + tolerance)
        surface_gap_guard = bool(
            optimized_clearance.minimum_vdw_surface_gap_angstrom
            > legacy_clearance.minimum_vdw_surface_gap_angstrom
            + self._config.clearance_tolerance_angstrom
        )
        raw_distance_guard = bool(
            optimized_clearance.minimum_distance_angstrom
            + self._config.clearance_tolerance_angstrom
            >= legacy_clearance.minimum_distance_angstrom
        )
        clearance_guard_passed = bool(
            torsion_variant_available
            and combined_guard
            and receptor_guard
            and internal_guard
            and surface_gap_guard
            and raw_distance_guard
        )
        v8_clearance_selected = bool(not legacy_v7_selected and clearance_guard_passed)
        if v8_clearance_selected:
            final_coordinates = optimized_state.coordinates
            final_torsion_angles = optimized_state.torsion_angles
            final_receptor = optimized_receptor
            final_internal = optimized_internal
            final_combined = optimized_combined
            accepted_torsion_steps = int(legacy_v7_receipt["evaluated_torsion_steps"])
            accepted_torsion_moves = list(legacy_v7_receipt["evaluated_torsion_moves"])
            total_torsion_path = str(
                legacy_v7_receipt["evaluated_total_torsion_path_radians_binary64_hex"]
            )
            selection_reason = "outside_v7_window_clearance_guard_selected"
        else:
            final_coordinates = legacy_v7.coordinates
            final_torsion_angles = legacy_v7.torsion_angles
            final_receptor = legacy_final_receptor
            final_internal = legacy_final_internal
            final_combined = legacy_final_combined
            accepted_torsion_steps = int(legacy_v7_receipt["accepted_torsion_steps"])
            accepted_torsion_moves = list(legacy_v7_receipt["accepted_torsion_moves"])
            total_torsion_path = str(
                legacy_v7_receipt["total_torsion_path_radians_binary64_hex"]
            )
            selection_reason = (
                "legacy_v7_window_selection_retained"
                if legacy_v7_selected
                else "legacy_v7_retained_clearance_guard_rejected"
            )
        final_clearance = (
            optimized_clearance if v8_clearance_selected else legacy_clearance
        )
        baseline_steps = int(legacy_v7_receipt["accepted_steps"]) - int(
            legacy_v7_receipt["accepted_torsion_steps"]
        )
        accepted_rigid_rotation_steps = int(
            legacy_v7_receipt.get("accepted_rigid_rotation_steps", 0)
        )
        receipt: dict[str, object] = {
            "schema_id": INTERACTION_AWARE_TORSION_CLEARANCE_RECEIPT_V8_SCHEMA_ID,
            "source_proposal_sha256": proposal.fingerprint_sha256,
            "config_sha256": self.config_fingerprint_sha256,
            "lane": (
                "torsion_clearance_v8_experimental"
                if v8_clearance_selected
                else "torsion_contact_v7_retained"
            ),
            "selection_reason": selection_reason,
            "legacy_v7_receipt_sha256": legacy_receipt_sha256,
            "legacy_v7_receipt_payload": legacy_v7_receipt,
            "v3_proposal_indices": list(self._v3_proposal_indices),
            "clearance_tolerance_angstrom_binary64_hex": (
                self._config.clearance_tolerance_angstrom.hex()
            ),
            "optimized_objective_validation_tolerance_binary64_hex": (
                objective_validation_tolerance.hex()
            ),
            "optimized_objective_recomputed_from_output_coordinates": True,
            "legacy_v7_selected": legacy_v7_selected,
            "torsion_variant_available": torsion_variant_available,
            "combined_strict_decrease_guard_passed": combined_guard,
            "receptor_nonincrease_guard_passed": receptor_guard,
            "internal_nonincrease_guard_passed": internal_guard,
            "minimum_vdw_surface_gap_improvement_guard_passed": (surface_gap_guard),
            "raw_minimum_distance_nonregression_guard_passed": raw_distance_guard,
            "v8_clearance_guard_passed": clearance_guard_passed,
            "v8_clearance_selected": v8_clearance_selected,
            "legacy_v7_clearance": legacy_clearance.to_dict(),
            "optimized_clearance": optimized_clearance.to_dict(),
            "final_clearance": final_clearance.to_dict(),
            "initial_receptor_penalty_binary64_hex": legacy_v7_receipt[
                "initial_receptor_penalty_binary64_hex"
            ],
            "baseline_v6_receptor_penalty_binary64_hex": baseline_receptor.hex(),
            "optimized_receptor_penalty_binary64_hex": optimized_receptor.hex(),
            "final_receptor_penalty_binary64_hex": final_receptor.hex(),
            "initial_internal_penalty_binary64_hex": legacy_v7_receipt[
                "initial_internal_penalty_binary64_hex"
            ],
            "baseline_v6_internal_penalty_binary64_hex": baseline_internal.hex(),
            "optimized_internal_penalty_binary64_hex": optimized_internal.hex(),
            "final_internal_penalty_binary64_hex": final_internal.hex(),
            "initial_combined_penalty_binary64_hex": legacy_v7_receipt[
                "initial_combined_penalty_binary64_hex"
            ],
            "baseline_v6_combined_penalty_binary64_hex": baseline_combined.hex(),
            "optimized_combined_penalty_binary64_hex": optimized_combined.hex(),
            "final_combined_penalty_binary64_hex": final_combined.hex(),
            "initial_penalty_binary64_hex": legacy_v7_receipt[
                "initial_penalty_binary64_hex"
            ],
            "final_penalty_binary64_hex": final_combined.hex(),
            "accepted_torsion_steps": accepted_torsion_steps,
            "accepted_torsion_moves": accepted_torsion_moves,
            "total_torsion_path_radians_binary64_hex": total_torsion_path,
            "accepted_steps": baseline_steps + accepted_torsion_steps,
            "accepted_translation_steps": legacy_v7_receipt[
                "accepted_translation_steps"
            ],
            "accepted_rigid_rotation_steps": accepted_rigid_rotation_steps,
            "accepted_rotation_steps": (
                accepted_rigid_rotation_steps + accepted_torsion_steps
            ),
            "accepted_rotation_steps_include_torsion": True,
            "line_search_evaluation_count": legacy_v7_receipt[
                "line_search_evaluation_count"
            ],
            "fallback_direction_step_count": legacy_v7_receipt[
                "fallback_direction_step_count"
            ],
            "original_pose_valid": legacy_v7_receipt["original_pose_valid"],
            "total_translation_binary64_hex": legacy_v7_receipt[
                "total_translation_binary64_hex"
            ],
            "total_rotation_vector_binary64_hex": legacy_v7_receipt[
                "total_rotation_vector_binary64_hex"
            ],
            "pre_coordinates_sha256": legacy_v7_receipt["pre_coordinates_sha256"],
            "legacy_v7_coordinates_sha256": coordinate_fingerprint(
                legacy_v7.coordinates
            ),
            "optimized_coordinates_sha256": coordinate_fingerprint(
                optimized_state.coordinates
            ),
            "post_coordinates_sha256": coordinate_fingerprint(final_coordinates),
            "ranking_score_reused_as_physical_energy": False,
            "posebusters_or_rmsd_used_for_selection": False,
            "source_lane_retained": True,
            "development_experimental": True,
            "stage0_eligible": False,
            "scientifically_validated": False,
        }
        receipt_sha256 = _sha256(receipt)
        receipt["receipt_sha256"] = receipt_sha256
        refined = proposal.with_refined_coordinates(
            final_coordinates,
            refiner_id=self.refiner_id,
            refiner_version=self.refiner_version,
            refinement_receipt_sha256=receipt_sha256,
            torsion_angles=final_torsion_angles,
        )
        self._receipts[proposal.fingerprint_sha256] = MappingProxyType(receipt)
        return refined


__all__ = [
    "INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_CONFIG_SCHEMA_ID",
    "INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_RECEIPT_V1_SCHEMA_ID",
    "INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_RECEIPT_SCHEMA_ID",
    "INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_REFINER_ID",
    "INTERACTION_AWARE_SOURCE_PAIRED_TORSION_RESCUE_REFINER_VERSION",
    "INTERACTION_AWARE_TORSION_CLEARANCE_CONFIG_V8_SCHEMA_ID",
    "INTERACTION_AWARE_TORSION_CLEARANCE_RECEIPT_V8_SCHEMA_ID",
    "INTERACTION_AWARE_TORSION_CLEARANCE_REFINER_V8_ID",
    "INTERACTION_AWARE_TORSION_CLEARANCE_REFINER_V8_VERSION",
    "INTERACTION_AWARE_TORSION_CONTACT_CONFIG_V7_SCHEMA_ID",
    "INTERACTION_AWARE_TORSION_CONTACT_RECEIPT_V7_SCHEMA_ID",
    "INTERACTION_AWARE_TORSION_CONTACT_REFINER_V7_ID",
    "INTERACTION_AWARE_TORSION_CONTACT_REFINER_V7_VERSION",
    "MAX_SOURCE_PAIRED_TORSION_RESCUE_VARIANTS",
    "MAX_RECEPTOR_CLEARANCE_PAIR_COUNT",
    "SOURCE_PAIRED_TORSION_RESCUE_VDW_CONTACT_POLICY_SHA256",
    "InteractionAwareTorsionClearanceConfigV8",
    "InteractionAwareTorsionClearanceEnsembleRefinerV8",
    "InteractionAwareTorsionContactConfigV7",
    "InteractionAwareTorsionContactEnsembleRefinerV7",
    "TorsionContactRefinementError",
]
