# ruff: noqa: E402, F401, F821, F841 — legacy optional-torch globals and lazy imports in the frozen pipeline surface
"""Single-call end-to-end docking pipeline (research prototype).

Composes the ported P0 modules into one deterministic execution path:

1. parse and validate real receptor/ligand inputs with Engine v2 I/O,
2. derive an explicit or ligand-auto pocket,
3. sample a deterministic 2,048-pose coarse pool with ``p0_search``
   coarse-to-fine low-discrepancy search and diversify to 64 fine candidates,
4. score all 64 fine candidates with the uncalibrated chemistry-aware Engine
   v2 ``scorer_v1``,
5. refine a bounded top set with two-stage soft-core then hard-core
   ``p0_refinement`` (rigid L-BFGS plus detected ligand torsions), recovering
   best-evaluated coordinates when the fail-closed core rolls back, and apply
   an explicit greedy guard against worse refined scores,
6. rescore refined coordinates with ``scorer_v1``,
7. diagnose pose validity with ``p0_validity``,

and writes ``summary.json``, ``top_poses.json``, ``top_poses.pdb``,
``top_poses.sdf`` (when V2000 export succeeds; fail-closed otherwise) and a
minimal ``receipt.json``.  This module deliberately makes no scientific
validity claim: ``claim_safe`` is always ``False`` and the score is an
uncalibrated chemistry-aware pose-ordering score with unvalidated proxy partial
charges, not a calibrated binding free energy or affinity estimate.
"""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
import copy
import csv
import dataclasses
import importlib
import importlib.util
import inspect
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from typing import Any, Callable, Literal, Mapping, Sequence
from uuid import uuid4

import numpy as np

from betelgeuze_engine_v2._array_backend import (
    array_like,
    clone_like,
    is_torch_tensor,
    lazy_import_torch,
    to_numpy,
)
from betelgeuze_engine_v2.docking.p0_search import (
    ExclusionSphere,
    Strategy,
)
from betelgeuze_engine_v2.docking.p0_validity import (
    DEFAULT_RADII_ANGSTROM,
    diagnose_pose,
)
from betelgeuze_engine_v2.io import (
    parse_mmcif_receptor,
    parse_pdb,
    parse_sdf_v2000,
)
from betelgeuze_engine_v2.io.writers import (
    sdf_v2000_record_with_properties,
    write_multi_pose_sdf,
)
from betelgeuze_engine_v2._numpy_molecular import AllAtomSystem
from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

_ORIGINAL_SCORER_V2_CONFIG = ScorerV2Config

from betelgeuze_app.docking_interactions import analyze_pose_interactions
from betelgeuze_app.candidate_reevaluation import (
    CANDIDATE_REEVALUATION_SCHEMA_ID,
    COMBINATION_POLICY,
    POSE_SCORE_ONLY_DIRECTION,
    POSE_SCORE_ONLY_POLICY,
    POSE_SCORE_ONLY_TIE_BREAK,
    POSE_SCORE_ONLY_TIE_POLICY,
    SharedR4ResponseCoordinator,
    TIE_POLICY,
    TwoLayerLoggingRecorder,
    V_ZERO_NO_PHYSICAL_RESPONSE_STATE,
    build_fail_closed_incomplete_layer_b_record,
    compact_candidate_reevaluation_payload,
    make_layer_a_from_r4_output,
    normalize_candidate_reevaluation_pool,
    reevaluate_candidate_pools,
    validate_layer_a_record,
    validate_layer_b_shared_response_group,
    validate_two_layer_logging_backend,
)
from betelgeuze_app.docking_scoring import (
    MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
    SCORER_BACKEND_ID,
    SCORER_SCORE_UNITS,
    crop_receptor_to_pocket,
    prepare_scoring_systems,
)
from betelgeuze_app.docking_torsions import detect_ligand_rotors, rotors_to_dicts

COARSE_CANDIDATE_COUNT = 2048
COARSE_TOP_POOL_SIZE = 512
FINE_CANDIDATE_COUNT = 64
DIVERSITY_RMSD_ANGSTROM = 1.0
SEARCH_BUDGET = FINE_CANDIDATE_COUNT
SEARCH_SEED = 7
MULTI_CONFORMER_FINE_CANDIDATE_COUNT = 96
MULTI_CONFORMER_SEARCH_CAP = 4
MIN_COARSE_POSES_PER_CONFORMER = 1024
MAX_MULTI_CONFORMER_COARSE_CANDIDATES = 4096
RIGID_LIGAND_MIN_HEAVY_ATOMS = 6
DEFAULT_MAX_CONFORMERS = 8
MAX_PIPELINE_CONFORMERS = 16
DEFAULT_CONFORMER_RMSD_THRESHOLD = 0.5
DEFAULT_MAX_STEREOISOMERS = 8
MAX_PIPELINE_STEREOISOMERS = 64
DEFAULT_GRID_PRECISION = "f64"
GRID_PRECISION_CHOICES = ("f64", "f32")
DEFAULT_SEARCH_BACKEND = "rust_ils"
SEARCH_BACKEND_CHOICES = ("rust_ils", "hip_ils")
HIP_ILS_PROVIDER_MODULE = "betelgeuze_engine_v2.docking.hip_ils_provider"
MAX_FLEX_RESIDUES = 4
_FLEX_RESIDUE_PATTERN = re.compile(r"^([A-Za-z0-9_]{1,8}):(-?\d+)$")
ENGINE_VERSION = "v0.13.0-beta"
SDF_MISSING_RESCORE_VALUE = "NA"
R4_RESCORER_MODULE = "betelgeuze_engine_v2.docking.rescorer_r4_pose_vs"
R4_RESCORER_WEIGHTS_FILENAME = "rescorer_r4_pose_vs.json"
R4_RESCORER_CHOICES = ("r35", "r4")
R4_RESCORER_FIELDS = (
    "pose_score",
    "predicted_pKd",
    "vs_rank_score",
    "confidence_tier",
    "applicability_warning",
)
R4_INTERNAL_REQUIRED_FIELDS = (
    "raw_pose",
    "bounded",
    "wall",
    "clash_min_distance_ratio",
)
R4_INTERNAL_OPTIONAL_FIELDS = (
    "anchor_base_score",
    "baseline_r35_delta",
    "r4_feature_vector_sha256",
    "pose_member_std",
    "vs_member_std",
)
R4_INTERNAL_FIELDS = (
    R4_INTERNAL_REQUIRED_FIELDS + R4_INTERNAL_OPTIONAL_FIELDS
)
PIPELINE_TWO_LAYER_LOGGING_SCHEMA_ID = (
    "betelgeuze.stage2_6_9.pipeline_two_layer_logging/1.0.0"
)
DOCKING_TRACE_SCHEMA_ID = "betelgeuze.docking_stage_trace/1.0.0"
DEFAULT_TRACE_MAX_EVENTS = 5000
VS_STREAMING_ARTIFACT_SCHEMA = "betelgeuze.vs_streaming_batch/1.0.0"
VS_HITS_CSV_FILENAME = "vs_hits.csv"
ENRICHMENT_READY_JSON_FILENAME = "enrichment_ready.json"
_VS_STREAM_PROVIDER_LOCK = threading.Lock()
_ORIGINAL_SCORE_POSE_COORDINATES = None
_LEGACY_STATE: dict[str, object] = {}


class DockingPipelineError(RuntimeError):
    """Pipeline error carrying a stable machine-readable ``error_code``."""

    def __init__(self, message: str, *, error_code: str | None = None) -> None:
        super().__init__(message)
        self.error_code = str(error_code) if error_code else None


def _r4_rescorer_error(reason: str) -> DockingPipelineError:
    return DockingPipelineError(
        f"rescorer_unavailable: R4-PoseVS rescorer unavailable ({reason}); "
        "fail-closed; no silent r35 fallback",
        error_code="rescorer_unavailable",
    )


def _trace_number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _trace_coordinates(value: Any) -> list[list[float]] | None:
    if value is None:
        return None
    try:
        array = to_numpy(value, dtype=np.float64)
        if hasattr(array, "detach"):
            array = array.detach().cpu().numpy()
        array = np.asarray(array, dtype=np.float64)
    except Exception:
        return None
    if array.ndim != 2 or array.shape[1] != 3:
        return None
    return [[float(v) for v in row] for row in array]


def _trace_validity(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    blockers = value.get("blockers")
    if isinstance(blockers, (list, tuple)):
        blocker_list = [str(item) for item in blockers]
    elif blockers is None:
        blocker_list = []
    else:
        blocker_list = [str(blockers)]
    return {
        "valid": bool(value.get("valid")),
        "complete": bool(value.get("complete")),
        "claim_safe": False,
        "blockers": blocker_list,
    }


def _trace_event(
    *,
    stage: str,
    event_type: str,
    candidate_id: str | None = None,
    parent_id: str | None = None,
    worker_id: int | None = None,
    step_id: int | None = None,
    conformer_index: int | None = None,
    seed: int | None = None,
    rng_state: int | None = None,
    score: float | None = None,
    grid_energy: float | None = None,
    rank: int | None = None,
    accepted: bool | None = None,
    validity: dict[str, Any] | None = None,
    rejection_reason: str | None = None,
    archive_action: str | None = None,
    archive_size: int | None = None,
    evicted_candidate_id: str | None = None,
    eviction_reason: str | None = None,
    coordinates: list[list[float]] | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "stage": stage,
        "event_type": event_type,
        "candidate_id": candidate_id,
        "parent_id": parent_id,
        "worker_id": worker_id,
        "step_id": step_id,
        "conformer_index": conformer_index,
        "seed": seed,
        "rng_state": rng_state,
        "score": score,
        "grid_energy": grid_energy,
        "rank": rank,
        "accepted": accepted,
        "validity": validity,
        "rejection_reason": rejection_reason,
        "archive_action": archive_action,
        "archive_size": archive_size,
        "evicted_candidate_id": evicted_candidate_id,
        "eviction_reason": eviction_reason,
        "coordinates": coordinates,
        "metadata": dict(metadata) if metadata else {},
    }


_NATIVE_TRACE_STAGES = ("search_initial", "search_mc", "search_cluster", "search_polish")


class _DockingTrace:
    """Optional bounded stage trace; disabled traces never enter this class."""

    def __init__(
        self,
        run_id: str,
        *,
        search_backend: str,
        max_events: int,
        seed_base: int,
    ) -> None:
        self.run_id = run_id
        self.search_backend = str(search_backend)
        self.max_events = max(1, int(max_events))
        self.seed_base = int(seed_base)
        self.engine_events: list[dict[str, Any]] = []
        self.pipeline_events: list[dict[str, Any]] = []
        self.candidate_sources: dict[str, dict[str, Any]] = {}
        self.seeds: list[int] = []
        self.search_metadata: dict[str, Any] = {}
        self.fast_path = False
        self.r4_recorded = False
        self.candidate_reevaluation_requested = False
        self.engine_truncated = False
        self.worker_losses: Counter[str] = Counter()
        self.native_losses: Counter[str] = Counter()
        self.truncated = False
        self._next_seq = 0
        self.limitations: list[str] = []

    def add_stage(self, **kwargs: Any) -> None:
        if kwargs["stage"] == "input":
            kwargs["candidate_id"] = "input"
        elif kwargs["stage"] == "search_input":
            kwargs["candidate_id"] = f"c{kwargs.get('conformer_index', 0)}_input"
            kwargs["parent_id"] = "input"
        event = _trace_event(**kwargs)
        self._next_seq += 1
        event["__seq"] = self._next_seq
        self.pipeline_events.append(event)

    def add_input_event(
        self,
        *,
        receptor_path: Path,
        ligand_path: Path | None,
        pocket: Mapping[str, Any],
        scorer_version: str,
        refine: bool,
        top_k: int,
        max_conformers: int,
        coordinates: Any,
    ) -> None:
        self.add_stage(
            stage="input",
            event_type="input",
            seed=self.seed_base,
            coordinates=_trace_coordinates(coordinates),
            metadata={
                "receptor_path": str(receptor_path),
                "ligand_path": str(ligand_path) if ligand_path is not None else None,
                "pocket_center": [float(v) for v in pocket.get("center", [])],
                "pocket_size": [float(v) for v in pocket.get("size", [])],
                "scorer_version": str(scorer_version),
                "search_backend": self.search_backend,
                "refine": bool(refine),
                "top_k": int(top_k),
                "max_conformers": int(max_conformers),
                "trace_max_events": int(self.max_events),
                "seed_base": int(self.seed_base),
            },
        )

    def register_candidate(self, candidate_id: str, pose: Mapping[str, Any]) -> None:
        self.candidate_sources[str(candidate_id)] = {
            "conformer_index": int(pose.get("conformer_index", 0)),
            "worker_id": int(pose.get("worker_id", 0)),
            "step_id": int(pose.get("step_id", 0)),
            "search_id": (
                f"c{int(pose.get('conformer_index', 0))}_"
                f"w{int(pose.get('worker_id', 0))}_"
                f"s{int(pose.get('step_id', 0))}_polish"
            ),
        }

    def record_native_trace(
        self, result: Mapping[str, Any], *, conformer_index: int, seed: int
    ) -> None:
        raw = result.get("trace")
        counts = result.get("trace_stage_counts")
        error = DockingPipelineError(
            "trace_unavailable: missing or inconsistent native trace counts or events; "
            "rebuild the native extension",
            error_code="trace_unavailable",
        )
        if not isinstance(raw, (list, tuple)) or not isinstance(counts, Mapping):
            raise error
        received: Counter[str] = Counter()
        for event in raw:
            if not isinstance(event, Mapping) or event.get("stage") not in _NATIVE_TRACE_STAGES:
                raise error
            if event.get("archive_action") in ("replace_cluster", "replace_worst"):
                if not event.get("evicted_candidate_id") or not event.get("eviction_reason"):
                    raise error
            received[event["stage"]] += 1
        workers: Counter[str] = Counter()
        native: Counter[str] = Counter()
        for stage in _NATIVE_TRACE_STAGES:
            pair = counts.get(stage)
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise error
            generated, after_worker = pair
            if (type(generated) is not int or type(after_worker) is not int
                    or not generated >= after_worker >= received[stage]):
                raise error
            workers[stage] = generated - after_worker
            native[stage] = after_worker - received[stage]
        truncated = bool(sum(workers.values()) + sum(native.values()))
        if result.get("trace_truncated") is not truncated:
            raise error
        self.fast_path = True
        self.worker_losses.update(workers)
        self.native_losses.update(native)
        self.engine_truncated |= truncated
        for event in raw:
            self.add_engine_event(event, conformer_index=conformer_index, seed=seed)

    def add_engine_event(
        self,
        event: Mapping[str, Any],
        *,
        conformer_index: int,
        seed: int,
    ) -> None:
        prefix = f"c{int(conformer_index)}_"

        def prefixed(value: Any) -> str | None:
            if value is None:
                return None
            return prefix + str(value)

        item = _trace_event(
            stage=str(event.get("stage", "search_unknown")),
            event_type=str(event.get("event_type", "search_event")),
            candidate_id=prefixed(event.get("candidate_id")),
            parent_id=(
                prefix + "input" if event.get("stage") == "search_initial"
                else prefixed(event.get("parent_id"))
            ),
            evicted_candidate_id=prefixed(event.get("evicted_candidate_id")),
            eviction_reason=event.get("eviction_reason"),
            worker_id=event.get("worker_id"),
            step_id=event.get("step_id"),
            conformer_index=int(conformer_index),
            seed=int(seed),
            rng_state=event.get("rng_state"),
            score=_trace_number(event.get("score")),
            grid_energy=_trace_number(event.get("grid_energy")),
            rank=event.get("rank"),
            accepted=event.get("accepted"),
            rejection_reason=event.get("rejection_reason"),
            archive_action=event.get("archive_action"),
            archive_size=event.get("archive_size"),
            coordinates=_trace_coordinates(event.get("coordinates")),
            metadata={"coordinate_state": "search_event_snapshot"},
        )
        self._next_seq += 1
        item["__seq"] = self._next_seq
        self.engine_events.append(item)

    def record_evaluated(
        self,
        evaluated: Sequence[Mapping[str, Any]],
        evaluated_top: Sequence[Mapping[str, Any]],
    ) -> None:
        top_ids = {id(item) for item in evaluated_top}
        for rank, item in enumerate(evaluated, start=1):
            candidate_id = str(item.get("candidate_id", ""))
            source = self.candidate_sources.get(candidate_id, {})
            conformer_index = source.get("conformer_index")
            seed = (
                self.seed_base + int(conformer_index) * 7919
                if isinstance(conformer_index, int)
                else None
            )
            parent_id = source.get("search_id")
            validity = _trace_validity(item.get("validity"))
            coordinates = _trace_coordinates(item.get("coordinates"))
            stage_values: dict[str, Any] = {
                "candidate_id": candidate_id,
                "parent_id": parent_id,
                "worker_id": source.get("worker_id"),
                "step_id": source.get("step_id"),
                "conformer_index": conformer_index,
                "seed": seed,
                "score": _trace_number(item.get("score")),
                "grid_energy": _trace_number(item.get("search_score")),
                "rank": int(rank),
                "validity": validity,
                "coordinates": coordinates,
            }
            self.add_stage(
                stage="candidate_evaluation",
                event_type="candidate",
                accepted=None,
                rejection_reason=None,
                metadata={
                    "search_rank": item.get("search_rank"),
                    "refined": bool(item.get("refined", False)),
                },
                **stage_values,
            )
            accepted = id(item) in top_ids
            self.add_stage(
                stage="top_k_cut",
                event_type="selection",
                accepted=bool(accepted),
                rejection_reason=None if accepted else "outside_top_k",
                metadata={
                    "evaluated_rank": int(rank),
                    "top_k_kept": int(len(evaluated_top)),
                },
                **stage_values,
            )

    def record_candidate_reselection(
        self,
        evaluated: Sequence[Mapping[str, Any]],
        evaluated_top: Sequence[Mapping[str, Any]],
        *,
        baseline_ids: Sequence[str],
        selection_applied: bool,
        failure_reason: str | None = None,
        pool_mode: Any = None,
        pool_size: Any = None,
        selection_policy: str | None = None,
        shortfall: int | None = None,
        reason_counts: Mapping[str, int] | None = None,
    ) -> None:
        """Record final-selection events separately from the original cut."""

        self.candidate_reevaluation_requested = True
        baseline_id_set = {str(value) for value in baseline_ids}
        final_id_set = {
            str(item.get("candidate_id", "")) for item in evaluated_top
        }
        final_rank_by_id = {
            str(item.get("candidate_id", "")): rank
            for rank, item in enumerate(evaluated_top, start=1)
        }
        for rank, item in enumerate(evaluated, start=1):
            candidate_id = str(item.get("candidate_id", ""))
            source = self.candidate_sources.get(candidate_id, {})
            conformer_index = source.get("conformer_index")
            seed = (
                self.seed_base + int(conformer_index) * 7919
                if isinstance(conformer_index, int)
                else None
            )
            accepted = candidate_id in final_id_set
            if accepted:
                rejection_reason = None
            elif not selection_applied:
                rejection_reason = "candidate_reevaluation_failed_preserve_baseline"
            elif candidate_id in baseline_id_set:
                rejection_reason = "dropped_by_candidate_reevaluation"
            else:
                rejection_reason = "outside_reevaluated_top_k"
            event_metadata: dict[str, Any] = {
                "baseline_rank": int(rank),
                "baseline_selected": candidate_id in baseline_id_set,
                "final_selected": bool(accepted),
                "final_rank": final_rank_by_id.get(candidate_id),
                "selection_applied": bool(selection_applied),
                "failure_reason": failure_reason,
                "pool_mode": pool_mode,
                "pool_size": pool_size,
            }
            if selection_policy is not None:
                event_metadata["selection_policy"] = selection_policy
            if shortfall is not None:
                event_metadata["shortfall"] = int(shortfall)
            if reason_counts is not None:
                event_metadata["reason_counts"] = {
                    str(key): int(value)
                    for key, value in reason_counts.items()
                }
            self.add_stage(
                stage="candidate_reselection",
                event_type="selection",
                candidate_id=candidate_id,
                parent_id=source.get("search_id"),
                worker_id=source.get("worker_id"),
                step_id=source.get("step_id"),
                conformer_index=conformer_index,
                seed=seed,
                score=_trace_number(item.get("score")),
                grid_energy=_trace_number(item.get("search_score")),
                rank=final_rank_by_id.get(candidate_id, int(rank)),
                accepted=bool(accepted),
                rejection_reason=rejection_reason,
                validity=_trace_validity(item.get("validity")),
                coordinates=_trace_coordinates(item.get("coordinates")),
                metadata=event_metadata,
            )

    def record_r4(
        self,
        evaluated_top: Sequence[Mapping[str, Any]],
        *,
        r4_call_metadata: Mapping[str, Any] | None = None,
        r4_call_records: Sequence[Mapping[str, Any]] | None = None,
    ) -> None:
        successful_ids = None
        if r4_call_metadata is not None:
            successful_ids = set(
                r4_call_metadata.get("r4_available_candidate_ids")
                or r4_call_metadata.get("r4_successful_candidate_ids")
                or []
            )
        for rank, item in enumerate(evaluated_top, start=1):
            candidate_id = str(item.get("candidate_id", ""))
            fields = _r4_pose_payload_fields(item)
            try:
                validated_r4 = (
                    _validate_r4_pose_result(fields) if fields else None
                )
            except Exception:
                validated_r4 = None
            accepted = (
                validated_r4 is not None
                and (
                    successful_ids is None
                    or candidate_id in successful_ids
                )
            )
            if accepted:
                self.r4_recorded = True
            source = self.candidate_sources.get(candidate_id, {})
            conformer_index = source.get("conformer_index")
            seed = (
                self.seed_base + int(conformer_index) * 7919
                if isinstance(conformer_index, int)
                else None
            )
            r4_values = {
                name: item.get(name) for name in R4_RESCORER_FIELDS
            }
            call_record = None
            if r4_call_records is not None:
                call_record = next(
                    (
                        dict(record)
                        for record in r4_call_records
                        if str(record.get("candidate_id", "")) == candidate_id
                    ),
                    None,
                )
            self.add_stage(
                stage="r4_application",
                event_type="rescore",
                candidate_id=candidate_id,
                parent_id=source.get("search_id"),
                worker_id=source.get("worker_id"),
                step_id=source.get("step_id"),
                conformer_index=conformer_index,
                seed=seed,
                score=_trace_number(item.get("score")),
                grid_energy=_trace_number(item.get("search_score")),
                rank=int(rank),
                accepted=bool(accepted),
                rejection_reason=(
                    None
                    if accepted
                    else "r4_result_missing_unvalidated_or_not_available"
                ),
                validity=_trace_validity(item.get("validity")),
                coordinates=_trace_coordinates(item.get("coordinates")),
                metadata={
                    "r4": {
                        **r4_values,
                        "call_available": bool(accepted),
                        "call_record": call_record,
                    },
                },
            )

    def record_final_outputs(
        self,
        evaluated_top: Sequence[Mapping[str, Any]],
        ranking: Sequence[Mapping[str, Any]],
    ) -> None:
        by_id = {id(item): item for item in evaluated_top}
        for rank, entry in enumerate(ranking, start=1):
            candidate_id = str(entry.get("candidate_id", ""))
            source = self.candidate_sources.get(candidate_id, {})
            item = by_id.get(id(entry))
            if item is None:
                item = next(
                    (
                        candidate
                        for candidate in evaluated_top
                        if str(candidate.get("candidate_id", "")) == candidate_id
                    ),
                    {},
                )
            conformer_index = source.get("conformer_index")
            seed = (
                self.seed_base + int(conformer_index) * 7919
                if isinstance(conformer_index, int)
                else None
            )
            self.add_stage(
                stage="final_output",
                event_type="output",
                candidate_id=candidate_id,
                parent_id=source.get("search_id"),
                worker_id=source.get("worker_id"),
                step_id=source.get("step_id"),
                conformer_index=conformer_index,
                seed=seed,
                score=_trace_number(entry.get("score")),
                grid_energy=_trace_number(item.get("search_score")),
                rank=int(rank),
                accepted=True,
                validity=_trace_validity(entry.get("validity")),
                coordinates=_trace_coordinates(item.get("coordinates")),
                metadata={"output_rank": int(rank)},
            )

    def finalize(
        self,
        *,
        r4_requested: bool,
    ) -> dict[str, Any]:
        events = sorted(
            [*self.engine_events, *self.pipeline_events],
            key=lambda item: int(item.get("__seq", 0)),
        )
        before_python = Counter(event["stage"] for event in events)
        events = [dict(event) for event in events]
        for event in events:
            event.pop("__seq", None)
        if len(events) > self.max_events:
            if self.max_events == 1:
                events = events[:1]
            else:
                events = events[:1] + events[-(self.max_events - 1):]
            self.truncated = True
        for index, event in enumerate(events):
            event["event_index"] = index

        retained = Counter(event["stage"] for event in events)
        retained_ids = {e["candidate_id"] for e in events if e["candidate_id"]}
        for event in events:
            for key in ("parent_id", "evicted_candidate_id"):
                ref = event[key]
                event[key + "_retained"] = ref in retained_ids if ref else None

        # Alias counts overlap raw stages. Sum only raw stages for total events.
        stages = (
            "input",
            "search_input",
            *_NATIVE_TRACE_STAGES,
            "candidate_evaluation",
            "top_k_cut",
        )
        if self.candidate_reevaluation_requested:
            stages += ("candidate_reselection",)
        stages += ("r4_application", "final_output")
        groups = {key: (key,) for key in stages}
        groups["search_archive"] = ("search_initial", "search_mc")
        groups["search_clustering"] = ("search_cluster",)
        coverage: dict[str, str] = {}
        stage_counts = {}
        for key, members in groups.items():
            kept = sum(retained[k] for k in members)
            received = sum(before_python[k] for k in members)
            worker_loss = sum(self.worker_losses[k] for k in members)
            native_loss = sum(self.native_losses[k] for k in members)
            generated = received + worker_loss + native_loss
            supported = not key.startswith("search_") or self.fast_path
            if key == "r4_application":
                supported = self.r4_recorded
            if key == "r4_application" and not r4_requested:
                status = "not_requested"
            elif not supported:
                status = "UNKNOWN"
            elif not kept:
                status = "missing"
            else:
                status = "captured" if kept == generated else "partial"
            coverage[key] = status
            stage_counts[key] = {
                "instrumented": supported,
                "generated": generated if status != "UNKNOWN" else None,
                "dropped_worker": worker_loss,
                "dropped_native": native_loss,
                "before_python_limit": received,
                "dropped_python": received - kept,
                "retained": kept,
                "dropped": generated - kept if status != "UNKNOWN" else None,
                "status": status,
            }
        limitations = list(self.limitations)
        if not self.fast_path:
            limitations.append(
                "Legacy CPU search internals were not instrumented; "
                "search_archive/search_clustering/search_polish are UNKNOWN."
            )
        return {
            "schema_id": DOCKING_TRACE_SCHEMA_ID,
            "run_id": self.run_id,
            "enabled": True,
            "search_backend": self.search_backend,
            "search_path": (
                "fast_rust_ils" if self.fast_path else "legacy_cpu"
            ),
            "seed_base": self.seed_base,
            "conformer_seeds": list(self.seeds),
            "search": dict(self.search_metadata),
            "max_events": int(self.max_events),
            "event_count": len(events),
            "truncated": bool(self.truncated or self.engine_truncated),
            "engine_truncated": bool(self.engine_truncated),
            "coverage": coverage,
            "stage_counts": stage_counts,
            "generated_event_count": sum(before_python.values())
            + sum(self.worker_losses.values()) + sum(self.native_losses.values()),
            "limitations": limitations,
            "events": events,
        }


def _r4_rescorer_weights_path(module: Any) -> Path | None:
    explicit = getattr(module, "WEIGHTS_PATH", None) or getattr(
        module, "R4_WEIGHTS_PATH", None
    )
    if explicit is not None:
        try:
            return Path(str(explicit))
        except (TypeError, ValueError):
            return None
    module_file = getattr(module, "__file__", None)
    if module_file is None:
        return None
    try:
        return Path(str(module_file)).with_name(R4_RESCORER_WEIGHTS_FILENAME)
    except (TypeError, ValueError):
        return None


def r4_rescorer_availability() -> dict[str, Any]:
    """Defensive probe for the w1 R4-PoseVS module + weights contract."""

    result: dict[str, Any] = {
        "available": False,
        "error_code": "rescorer_unavailable",
        "reason": "",
        "module": R4_RESCORER_MODULE,
        "weights_path": None,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }
    try:
        module = importlib.import_module(R4_RESCORER_MODULE)
    except Exception as exc:  # noqa: BLE001 - fail-closed probe
        result["reason"] = (
            f"module unavailable: {type(exc).__name__}: {exc}"
        )
        return result
    loader = getattr(module, "load_r4_rescorer", None)
    if not callable(loader):
        result["reason"] = "load_r4_rescorer missing or non-callable"
        return result
    weights_path = _r4_rescorer_weights_path(module)
    result["weights_path"] = str(weights_path) if weights_path is not None else None
    if weights_path is None or not weights_path.is_file():
        result["reason"] = (
            "weights JSON missing or unreadable"
            + (
                f": {weights_path}"
                if weights_path is not None
                else ""
            )
        )
        return result
    try:
        try:
            model = loader()
        except TypeError:
            model = loader(None)
    except Exception as exc:  # noqa: BLE001 - fail-closed loader
        result["reason"] = (
            f"load_r4_rescorer failed: {type(exc).__name__}: {exc}"
        )
        return result
    if model is None:
        result["reason"] = "load_r4_rescorer returned None"
        return result
    if not callable(getattr(model, "score_pose", None)) and not callable(
        getattr(module, "score_pose", None)
    ):
        result["reason"] = "score_pose missing or non-callable"
        return result
    result["available"] = True
    result["error_code"] = None
    return result


def _load_r4_rescorer_runtime() -> tuple[Any, Any, Path]:
    """Load the R4-PoseVS module/weights or fail closed with a stable code."""

    try:
        module = importlib.import_module(R4_RESCORER_MODULE)
    except Exception as exc:  # noqa: BLE001 - fail-closed loader
        raise _r4_rescorer_error(
            f"module unavailable: {type(exc).__name__}: {exc}"
        ) from exc
    loader = getattr(module, "load_r4_rescorer", None)
    if not callable(loader):
        raise _r4_rescorer_error("load_r4_rescorer missing or non-callable")
    weights_path = _r4_rescorer_weights_path(module)
    if weights_path is None or not weights_path.is_file():
        raise _r4_rescorer_error(
            "weights JSON missing or unreadable"
            + (f": {weights_path}" if weights_path is not None else "")
        )
    try:
        try:
            model = loader()
        except TypeError:
            model = loader(None)
    except Exception as exc:  # noqa: BLE001 - fail-closed loader
        raise _r4_rescorer_error(
            f"load_r4_rescorer failed: {type(exc).__name__}: {exc}"
        ) from exc
    if model is None:
        raise _r4_rescorer_error("load_r4_rescorer returned None")
    if not callable(getattr(model, "score_pose", None)) and not callable(
        getattr(module, "score_pose", None)
    ):
        raise _r4_rescorer_error("score_pose missing or non-callable")
    return module, model, weights_path


def _validate_r4_pose_result_impl(
    result: Any, *, include_internal_components: bool = False
) -> dict[str, Any]:
    if not isinstance(result, Mapping):
        raise _r4_rescorer_error("score_pose result is not a mapping")
    missing = [name for name in R4_RESCORER_FIELDS if name not in result]
    if missing:
        raise _r4_rescorer_error(
            f"score_pose result missing fields: {', '.join(missing)}"
        )
    validated: dict[str, Any] = {}
    for name in ("pose_score", "predicted_pKd", "vs_rank_score"):
        value = result[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _r4_rescorer_error(
                f"score_pose field {name} must be a finite number"
            )
        number = float(value)
        if not math.isfinite(number):
            raise _r4_rescorer_error(
                f"score_pose field {name} must be finite"
            )
        validated[name] = number
    tier = result["confidence_tier"]
    if not isinstance(tier, str) or tier not in {"high", "medium", "low"}:
        raise _r4_rescorer_error(
            "score_pose confidence_tier must be high|medium|low"
        )
    validated["confidence_tier"] = tier
    warning = result["applicability_warning"]
    if warning is not None and not isinstance(warning, str):
        raise _r4_rescorer_error(
            "score_pose applicability_warning must be str or None"
        )
    validated["applicability_warning"] = warning
    if include_internal_components:
        missing_internal = [
            name
            for name in R4_INTERNAL_REQUIRED_FIELDS
            if name not in result or result.get(name) is None
        ]
        if missing_internal:
            raise _r4_rescorer_error(
                "score_pose result missing internal component fields: "
                + ", ".join(missing_internal)
            )
        for name in R4_INTERNAL_REQUIRED_FIELDS:
            value = result[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise _r4_rescorer_error(
                    f"score_pose internal field {name} must be a finite number"
                )
            number = float(value)
            if not math.isfinite(number):
                raise _r4_rescorer_error(
                    f"score_pose internal field {name} must be finite"
                )
            if name in ("wall", "clash_min_distance_ratio") and number < 0.0:
                raise _r4_rescorer_error(
                    f"score_pose internal field {name} must be non-negative"
                )
            validated[name] = number
        for name in R4_INTERNAL_OPTIONAL_FIELDS:
            if name not in result:
                continue
            value = result[name]
            if name == "r4_feature_vector_sha256":
                if not (
                    isinstance(value, str)
                    and re.fullmatch(r"[0-9a-f]{64}", value) is not None
                ):
                    raise _r4_rescorer_error(
                        "score_pose internal field r4_feature_vector_sha256 "
                        "must be 64 lowercase hex characters"
                    )
                validated[name] = value
                continue
            if value is None or isinstance(value, bool) or not isinstance(
                value, (int, float)
            ):
                raise _r4_rescorer_error(
                    f"score_pose internal field {name} must be a finite number"
                )
            number = float(value)
            if not math.isfinite(number):
                raise _r4_rescorer_error(
                    f"score_pose internal field {name} must be finite"
                )
            if name in ("pose_member_std", "vs_member_std") and number < 0.0:
                raise _r4_rescorer_error(
                    f"score_pose internal field {name} must be non-negative"
                )
            validated[name] = number
        if "anchor_base_score" in validated:
            implied_pose_score = (
                validated["anchor_base_score"]
                + validated["bounded"]
                + validated["wall"]
            )
            if abs(implied_pose_score - validated["pose_score"]) > 1.0e-9:
                raise _r4_rescorer_error(
                    "score_pose internal anchor+bounded+wall is inconsistent "
                    "with pose_score"
                )
    return validated


def _validate_r4_pose_result(
    result: Any, *, include_internal_components: bool = False
) -> dict[str, Any]:
    try:
        return _validate_r4_pose_result_impl(
            result,
            include_internal_components=include_internal_components,
        )
    except Exception as exc:  # noqa: BLE001 - preserve raw rejected mapping
        if include_internal_components and isinstance(result, Mapping):
            try:
                raw_copy = copy.deepcopy(dict(result))
            except Exception:  # noqa: BLE001 - best-effort raw preservation
                raw_copy = dict(result)
            try:
                setattr(exc, "raw_r4_output", raw_copy)
            except Exception:  # noqa: BLE001 - attribute attach is best-effort
                pass
        raise


def _r4_complete_fields(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return a validated existing R4 result, or None if absent/invalid."""

    existing = item.get("rescorer_r4")
    if not isinstance(existing, Mapping) or not existing:
        fields = _r4_pose_payload_fields(item)
        if not fields:
            return None
        existing = fields
    try:
        return _validate_r4_pose_result(existing)
    except Exception:  # noqa: BLE001 - invalid existing result is not reusable
        return None


def _r4_has_partial_existing(item: Mapping[str, Any]) -> bool:
    existing = item.get("rescorer_r4")
    if isinstance(existing, Mapping) and existing:
        return _r4_complete_fields(item) is None
    return any(name in item for name in R4_RESCORER_FIELDS) and (
        _r4_complete_fields(item) is None
    )


def _call_r4_score_pose(
    module: Any,
    model: Any,
    r2_ctx: Any,
    coords: Any,
    score_terms: Mapping[str, Any],
    *,
    base_score: float,
    on_call: Callable[[], None] | None = None,
    include_internal_components: bool = False,
) -> dict[str, Any]:
    scorer = getattr(model, "score_pose", None)
    if not callable(scorer):
        scorer = getattr(module, "score_pose", None)
    if not callable(scorer):
        raise _r4_rescorer_error("score_pose missing or non-callable")
    if isinstance(base_score, bool) or not isinstance(
        base_score, (int, float)
    ):
        raise _r4_rescorer_error("base score must be a finite number")
    if not math.isfinite(float(base_score)):
        raise _r4_rescorer_error("base score must be finite")
    if not isinstance(score_terms, Mapping):
        raise _r4_rescorer_error("score_terms must be a mapping")
    pose_coords = np.asarray(coords, dtype=np.float64)
    if (
        pose_coords.ndim != 2
        or pose_coords.shape[1] != 3
        or pose_coords.shape[0] == 0
        or not np.all(np.isfinite(pose_coords))
    ):
        raise _r4_rescorer_error(
            "R4 coordinates must be a non-empty finite (N, 3) array"
        )
    if include_internal_components:
        runtime_route = " ".join(
            [
                str(getattr(module, "__name__", "")),
                str(getattr(model, "__module__", "")),
                type(model).__name__,
            ]
        ).lower()
        if "rust" in runtime_route:
            raise DockingPipelineError(
                "candidate_reevaluation_two_layer_logging: Rust runtime "
                "routing detected; fail-closed",
                error_code="logging_backend_unsupported_rust_fail_closed",
            )
    if on_call is not None:
        on_call()
    try:
        if include_internal_components:
            result = scorer(
                r2_ctx,
                pose_coords,
                dict(score_terms),
                base_score=float(base_score),
                include_internal_components=True,
            )
        else:
            result = scorer(
                r2_ctx,
                pose_coords,
                dict(score_terms),
                base_score=float(base_score),
            )
    except DockingPipelineError:
        raise
    except Exception as exc:  # noqa: BLE001 - fail-closed scoring
        raise _r4_rescorer_error(
            f"score_pose failed: {type(exc).__name__}: {exc}"
        ) from exc
    if include_internal_components:
        return _validate_r4_pose_result(
            result, include_internal_components=True
        )
    return _validate_r4_pose_result(result)


def _r4_pose_payload_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    if not all(name in item for name in R4_RESCORER_FIELDS):
        return {}
    return {name: item[name] for name in R4_RESCORER_FIELDS}


def _r4_pose_coords_for_item(
    item: Mapping[str, Any],
    index: int,
    full_pose_coords: Sequence[Any],
) -> np.ndarray:
    proposal_index = item.get("proposal_index", index)
    if (
        isinstance(proposal_index, bool)
        or not isinstance(proposal_index, int)
        or proposal_index < 0
        or proposal_index >= len(full_pose_coords)
    ):
        raise ValueError(
            "candidate coordinates unavailable and proposal_index "
            "is missing or out of range"
        )
    full_pose = np.asarray(
        full_pose_coords[proposal_index], dtype=np.float64
    )
    item_coords = item.get("coordinates")
    if item_coords is not None:
        item_pose = np.asarray(item_coords, dtype=np.float64)
        if (
            item_pose.ndim != 2
            or item_pose.shape[1] != 3
            or item_pose.shape[0] == 0
            or not np.all(np.isfinite(item_pose))
        ):
            raise ValueError(
                "R4 coordinates must be a non-empty finite (N, 3) array"
            )
        # ``item['coordinates']`` is the output ligand prefix sliced to the
        # original ligand atom count.  Restore any extra hydrogen atoms that
        # follow that prefix in the full native pose before scoring R4.
        if item_pose.shape[0] == full_pose.shape[0]:
            pose_coords = item_pose.copy()
        elif item_pose.shape[0] < full_pose.shape[0]:
            pose_coords = full_pose.copy()
            pose_coords[: item_pose.shape[0]] = item_pose
        else:
            raise ValueError(
                "R4 candidate coordinates cannot be longer than the full pose"
            )
    else:
        pose_coords = full_pose.copy()
    if (
        pose_coords.ndim != 2
        or pose_coords.shape[1] != 3
        or pose_coords.shape[0] == 0
        or not np.all(np.isfinite(pose_coords))
    ):
        raise ValueError(
            "R4 coordinates must be a non-empty finite (N, 3) array"
        )
    return pose_coords.copy()


def _apply_r4_to_selected_poses(
    evaluated_top: list[dict[str, Any]],
    *,
    full_pose_coords: Sequence[Any],
    r2_ctx: Any,
    reuse_existing: bool = False,
    r4_weights_path: str | Path | None = None,
    call_records: list[dict[str, Any]] | None = None,
    include_internal_components: bool = False,
) -> dict[str, Any]:
    module = None
    model = None
    weights_path: Path | None = (
        Path(r4_weights_path) if r4_weights_path is not None else None
    )
    runtime_loaded = False
    pose_rows: list[dict[str, Any]] = []
    for index, item in enumerate(evaluated_top):
        if reuse_existing:
            scored = _r4_complete_fields(item)
            if scored is None:
                raise _r4_rescorer_error(
                    "selected candidate is missing a finite complete R4 result "
                    "while reuse_existing=True"
                )
        else:
            base_score, pose_coords, score_terms = (
                _validate_r4_call_inputs(item, index, full_pose_coords)
            )
            if not runtime_loaded:
                module, model, loaded_path = _load_r4_rescorer_runtime()
                weights_path = loaded_path
                runtime_loaded = True
            candidate_id = str(item.get("candidate_id", ""))
            record: dict[str, Any] | None = None
            if call_records is not None:
                record = {
                    "candidate_id": candidate_id,
                    "status": "prepared",
                }
                call_records.append(record)

            def on_call(
                *,
                _record: dict[str, Any] | None = record,
            ) -> None:
                if _record is not None:
                    _record["status"] = "attempted"

            try:
                if include_internal_components:
                    scored = _call_r4_score_pose(
                        module,
                        model,
                        r2_ctx,
                        pose_coords,
                        score_terms,
                        base_score=base_score,
                        on_call=on_call,
                        include_internal_components=True,
                    )
                else:
                    scored = _call_r4_score_pose(
                        module,
                        model,
                        r2_ctx,
                        pose_coords,
                        score_terms,
                        base_score=base_score,
                        on_call=on_call,
                    )
            except Exception as exc:
                if record is not None:
                    record["status"] = "failed"
                    record["error"] = f"{type(exc).__name__}: {exc}"
                raise
            if record is not None:
                record["status"] = "success"
            if include_internal_components:
                core = {
                    name: scored[name] for name in R4_RESCORER_FIELDS
                }
                internal = {
                    name: scored[name]
                    for name in R4_INTERNAL_FIELDS
                    if name in scored
                }
                item.update(core)
                item["rescorer_r4"] = dict(core)
                item["rescorer_r4_internal"] = dict(internal)
                scored = core
            else:
                item.update(scored)
                item["rescorer_r4"] = dict(scored)
        pose_rows.append(
            {
                "rank": index + 1,
                "candidate_id": str(item.get("candidate_id", "")),
                **scored,
            }
        )
    top = pose_rows[0] if pose_rows else {name: None for name in R4_RESCORER_FIELDS}
    summary: dict[str, Any] = {
        "enabled": True,
        "model": "r4",
        "module": R4_RESCORER_MODULE,
        "weights_path": str(weights_path) if weights_path is not None else None,
        "selected_pose_count": len(pose_rows),
        **{name: top.get(name) for name in R4_RESCORER_FIELDS},
        "top_pose": {
            name: top.get(name) for name in R4_RESCORER_FIELDS
        },
        "poses": pose_rows,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    return summary


def _validate_r4_call_inputs(
    item: Mapping[str, Any],
    index: int,
    full_pose_coords: Sequence[Any],
) -> tuple[float, np.ndarray, dict[str, Any]]:
    base_value = item.get("score")
    if (
        base_value is None
        or isinstance(base_value, bool)
        or not isinstance(base_value, (int, float))
    ):
        raise ValueError("base score is missing or non-finite")
    base_score = float(base_value)
    if not math.isfinite(base_score):
        raise ValueError("base score is missing or non-finite")
    score_terms = item.get("score_terms", {}) or {}
    if not isinstance(score_terms, Mapping):
        raise ValueError("score_terms must be a mapping")
    coords = _r4_pose_coords_for_item(item, index, full_pose_coords)
    return base_score, coords, dict(score_terms)


def _score_r4_candidate_pool(
    selected_pool: Sequence[Mapping[str, Any]],
    *,
    full_pose_coords: Sequence[Any],
    r2_ctx: Any,
    include_internal_components: bool = False,
) -> tuple[dict[str, str], dict[str, Any], float]:
    """Score R4 for the selected candidate pool and track call identity.

    Existing scores are reused. A missing R4 runtime, non-finite base score,
    duplicate input ID, or scoring error is recorded rather than hidden.
    """

    phase = time.perf_counter()
    candidate_ids = [str(item.get("candidate_id", "")) for item in selected_pool]
    requested_ids = list(dict.fromkeys(candidate_ids))
    counts = Counter(candidate_ids)
    duplicates = sorted(cid for cid, count in counts.items() if count > 1)
    metadata: dict[str, Any] = {
        "pool_input_ids": candidate_ids,
        "r4_requested_candidate_ids": requested_ids,
        "r4_call_target_ids": [],
        "r4_validated_candidate_ids": [],
        "r4_available_candidate_ids": [],
        "r4_call_candidate_ids": [],
        "r4_attempted_candidate_ids": [],
        "r4_scored_candidate_ids": [],
        "r4_successful_candidate_ids": [],
        "r4_reused_candidate_ids": [],
        "r4_failed_candidate_ids": [],
        "r4_call_records": [],
        "r4_rejected_raw_outputs": {},
        "r4_runtime_loaded": False,
        "r4_weights_path": None,
        "duplicate_candidate_ids": duplicates,
        "r4_load_failed": False,
        "r4_load_error": None,
    }
    errors: dict[str, str] = {}
    if duplicates:
        for candidate_id in requested_ids:
            errors[candidate_id] = "duplicate candidate_id in selected R4 pool"
        metadata["r4_failed_candidate_ids"] = list(requested_ids)
        return errors, metadata, time.perf_counter() - phase
    available: list[str] = []
    validated_targets: list[tuple[int, Mapping[str, Any], str, float, np.ndarray, dict[str, Any]]] = []
    for index, item in enumerate(selected_pool):
        candidate_id = str(item.get("candidate_id", ""))
        existing = _r4_complete_fields(item)
        if existing is not None:
            metadata["r4_reused_candidate_ids"].append(candidate_id)
            available.append(candidate_id)
            continue
        if _r4_has_partial_existing(item):
            errors[candidate_id] = (
                "existing R4 result is incomplete or has non-finite fields"
            )
            continue
        try:
            base_score, pose_coords, score_terms = _validate_r4_call_inputs(
                item, index, full_pose_coords
            )
        except Exception as exc:  # noqa: BLE001 - recorded per candidate
            errors[candidate_id] = f"{type(exc).__name__}: {exc}"
            continue
        # Only inputs that passed coordinate/score validation become actual
        # call targets; the attempted IDs are recorded immediately before the
        # scorer invocation in ``_call_r4_score_pose``.
        metadata["r4_call_target_ids"].append(candidate_id)
        metadata["r4_validated_candidate_ids"].append(candidate_id)
        validated_targets.append(
            (index, item, candidate_id, base_score, pose_coords, score_terms)
        )

    if validated_targets:
        try:
            module, model, weights_path = _load_r4_rescorer_runtime()
            metadata["r4_runtime_loaded"] = True
            metadata["r4_weights_path"] = str(weights_path)
        except Exception as exc:  # noqa: BLE001 - preserved as explicit failure
            reason = f"R4 runtime unavailable: {type(exc).__name__}: {exc}"
            metadata["r4_load_failed"] = True
            metadata["r4_load_error"] = reason
            for _, _, candidate_id, *_ in validated_targets:
                errors[candidate_id] = reason
        else:
            if include_internal_components:
                runtime_route = " ".join(
                    [
                        str(getattr(module, "__name__", "")),
                        str(getattr(model, "__module__", "")),
                        type(model).__name__,
                    ]
                ).lower()
                if "rust" in runtime_route:
                    raise DockingPipelineError(
                        "candidate_reevaluation_two_layer_logging: Rust "
                        "runtime routing detected before candidate scoring; "
                        "fail-closed",
                        error_code=(
                            "logging_backend_unsupported_rust_fail_closed"
                        ),
                    )
            for (
                _index,
                item,
                candidate_id,
                base_score,
                pose_coords,
                score_terms,
            ) in validated_targets:
                call_record = {
                    "candidate_id": candidate_id,
                    "status": "prepared",
                }
                metadata["r4_call_records"].append(call_record)

                def on_call(*, _cid: str = candidate_id, _rec: dict[str, Any] = call_record) -> None:
                    _rec["status"] = "attempted"
                    metadata["r4_call_candidate_ids"].append(_cid)
                    metadata["r4_attempted_candidate_ids"].append(_cid)

                try:
                    if include_internal_components:
                        scored = _call_r4_score_pose(
                            module,
                            model,
                            r2_ctx,
                            pose_coords,
                            score_terms,
                            base_score=base_score,
                            on_call=on_call,
                            include_internal_components=True,
                        )
                    else:
                        scored = _call_r4_score_pose(
                            module,
                            model,
                            r2_ctx,
                            pose_coords,
                            score_terms,
                            base_score=base_score,
                            on_call=on_call,
                        )
                    if include_internal_components:
                        core = {
                            name: scored[name]
                            for name in R4_RESCORER_FIELDS
                        }
                        internal = {
                            name: scored[name]
                            for name in R4_INTERNAL_FIELDS
                            if name in scored
                        }
                        item.update(core)
                        item["rescorer_r4"] = dict(core)
                        item["rescorer_r4_internal"] = dict(internal)
                    else:
                        item.update(scored)
                        item["rescorer_r4"] = dict(scored)
                    metadata["r4_scored_candidate_ids"].append(candidate_id)
                    metadata["r4_successful_candidate_ids"].append(candidate_id)
                    available.append(candidate_id)
                    call_record["status"] = "success"
                except Exception as exc:  # noqa: BLE001 - recorded per candidate
                    rejected_raw = getattr(exc, "raw_r4_output", None)
                    if include_internal_components and isinstance(
                        rejected_raw, Mapping
                    ):
                        raw_outputs = metadata.get("r4_rejected_raw_outputs")
                        if not isinstance(raw_outputs, dict):
                            raw_outputs = {}
                            metadata["r4_rejected_raw_outputs"] = raw_outputs
                        raw_outputs[candidate_id] = copy.deepcopy(
                            dict(rejected_raw)
                        )
                    reason = f"{type(exc).__name__}: {exc}"
                    errors[candidate_id] = reason
                    call_record["status"] = "failed"
                    call_record["error"] = reason

    available_set = set(available)
    metadata["r4_available_candidate_ids"] = list(
        dict.fromkeys(available)
    )
    metadata["r4_failed_candidate_ids"] = [
        candidate_id
        for candidate_id in requested_ids
        if candidate_id not in available_set
    ]
    return errors, metadata, time.perf_counter() - phase


def _build_candidate_reevaluation_payload(
    evaluated: Sequence[Mapping[str, Any]],
    *,
    pool: int | str,
    top_k: int,
    r4_errors: Mapping[str, str],
    timing: Mapping[str, Any],
    pose_score_only: bool = False,
) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    for item in evaluated:
        candidate_id = str(item.get("candidate_id", ""))
        validity = item.get("validity")
        r4 = item.get("rescorer_r4")
        record: dict[str, Any] = {
            "candidate_id": candidate_id,
            "base_score": item.get("score"),
            "valid": (
                validity.get("valid") is True
                if isinstance(validity, Mapping)
                else False
            ),
            "rescorer_r4": dict(r4) if isinstance(r4, Mapping) else {},
        }
        error = r4_errors.get(candidate_id)
        if error is not None:
            record["r4_error"] = error
        records.append(record)
    return reevaluate_candidate_pools(
        records,
        pools=[pool],
        top_k=top_k,
        timing=timing,
        pose_score_only=pose_score_only,
    )


def _r4_preserved_summary(
    evaluated_top: Sequence[Mapping[str, Any]],
    *,
    failure_reason: str,
    r4_errors: Mapping[str, str],
    weights_path: str | None = None,
) -> dict[str, Any]:
    """Describe already-available R4 fields without another R4 call."""

    module = R4_RESCORER_MODULE
    pose_rows: list[dict[str, Any]] = []
    missing_ids: list[str] = []
    for index, item in enumerate(evaluated_top):
        candidate_id = str(item.get("candidate_id", ""))
        fields = _r4_pose_payload_fields(item)
        if not fields:
            missing_ids.append(candidate_id)
            fields = {name: None for name in R4_RESCORER_FIELDS}
        pose_rows.append(
            {"rank": index + 1, "candidate_id": candidate_id, **fields}
        )
    top = pose_rows[0] if pose_rows else {name: None for name in R4_RESCORER_FIELDS}
    return {
        "enabled": True,
        "model": "r4",
        "module": module,
        "weights_path": weights_path,
        "selected_pose_count": len(pose_rows),
        **{name: top.get(name) for name in R4_RESCORER_FIELDS},
        "top_pose": {name: top.get(name) for name in R4_RESCORER_FIELDS},
        "poses": pose_rows,
        "complete": False,
        "status": "incomplete",
        "failure_reason": str(failure_reason),
        "missing_candidate_ids": missing_ids,
        "r4_errors": dict(r4_errors),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }


def _unique_list(values: Sequence[Any]) -> list[str]:
    return list(dict.fromkeys(str(value) for value in values))


def _r4_accounting_fields(
    metadata: Mapping[str, Any],
    *,
    selected_ids: Sequence[Any],
    r4_selected_ids: Sequence[Any] | None = None,
) -> dict[str, Any]:
    requested = _unique_list(
        metadata.get("r4_requested_candidate_ids")
        or metadata.get("pool_input_ids")
        or []
    )
    reused = _unique_list(metadata.get("r4_reused_candidate_ids") or [])
    successful = _unique_list(
        metadata.get("r4_successful_candidate_ids")
        or metadata.get("r4_scored_candidate_ids")
        or []
    )
    available = _unique_list(
        metadata.get("r4_available_candidate_ids")
        or [*reused, *successful]
    )
    validated = _unique_list(metadata.get("r4_validated_candidate_ids") or [])
    call_targets = _unique_list(metadata.get("r4_call_target_ids") or [])
    attempted = _unique_list(
        metadata.get("r4_attempted_candidate_ids")
        or metadata.get("r4_call_candidate_ids")
        or []
    )
    failed = _unique_list(
        metadata.get("r4_failed_candidate_ids")
        or [candidate_id for candidate_id in requested if candidate_id not in set(available)]
    )
    final_selected = _unique_list(selected_ids)
    r4_selected = _unique_list(
        r4_selected_ids if r4_selected_ids is not None else selected_ids
    )
    counts = {
        "requested": len(requested),
        "call_targets": len(call_targets),
        "available": len(available),
        "validated": len(validated),
        "attempted": len(attempted),
        "successful": len(successful),
        "reused": len(reused),
        "failed": len(failed),
        "selected": len(r4_selected),
        "final_selected": len(final_selected),
    }
    checks = {
        "requested_partition": counts["available"] + counts["failed"]
        == counts["requested"],
        "call_targets_equal_validated": set(call_targets) == set(validated),
        "call_targets_subset_of_requested": set(call_targets).issubset(requested),
        "available_subset_of_requested": set(available).issubset(requested),
        "attempted_subset_of_validated": set(attempted).issubset(validated),
        "successful_subset_of_available": set(successful).issubset(available),
        "reused_subset_of_available": set(reused).issubset(available),
        "reused_successful_disjoint": not set(reused) & set(successful),
        "failed_available_disjoint": not set(failed) & set(available),
        "available_composition": counts["successful"] + counts["reused"]
        == counts["available"],
        "attempted_ge_successful": counts["attempted"] >= counts["successful"],
        "selected_subset_of_available": set(r4_selected).issubset(available),
    }
    checks["all_id_sets_consistent"] = all(checks.values())
    return {
        "r4_call_target_ids": call_targets,
        "r4_requested_candidate_ids": requested,
        "r4_available_candidate_ids": available,
        "r4_validated_candidate_ids": validated,
        "r4_attempted_candidate_ids": attempted,
        "r4_successful_candidate_ids": successful,
        "r4_reused_candidate_ids": reused,
        "r4_failed_candidate_ids": failed,
        "r4_selected_candidate_ids": r4_selected,
        "selected_candidate_ids": final_selected,
        "r4_counts": counts,
        "r4_count_checks": checks,
    }


def _candidate_reevaluation_failure_payload(
    *,
    mode: int | str,
    evaluated: Sequence[Mapping[str, Any]],
    selected_pool: Sequence[Mapping[str, Any]],
    top_k: int,
    failure_reason: str,
    error_type: str,
    error_message: str,
    r4_errors: Mapping[str, str],
    metadata: Mapping[str, Any],
    timing: Mapping[str, Any],
    base_payload: Mapping[str, Any] | None = None,
    pose_score_only: bool = False,
    pose_incomplete_reasons: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Omit no failure: retain baseline selection on an incomplete ranking."""

    requested = len(evaluated) if mode == "all" else int(mode)
    available = len(evaluated)
    pool_ids = [str(item.get("candidate_id", "")) for item in selected_pool]
    baseline_ids = [
        str(item.get("candidate_id", ""))
        for item in evaluated[: min(top_k, len(evaluated))]
    ]
    failure = {
        "type": str(error_type),
        "message": str(error_message),
    }
    if base_payload is None:
        duplicate_ids = list(metadata.get("duplicate_candidate_ids", []))
        payload: dict[str, Any] = {
            "schema_id": CANDIDATE_REEVALUATION_SCHEMA_ID,
            "enabled": True,
            "combination_policy": COMBINATION_POLICY,
            "tie_policy": TIE_POLICY,
            "top_k": int(top_k),
            "candidate_count_total": available,
            "baseline_reference_ids": baseline_ids,
            "pools": [
                {
                    "pool_mode": mode,
                    "pool_size": len(selected_pool),
                    "pool_candidate_ids": pool_ids,
                    "r4_pool_denominator": len(selected_pool),
                    "baseline_selected_ids": baseline_ids,
                    "r4_selected_ids": [],
                    "combined_selected_ids": [],
                    "r4_coverage": {
                        "status": "not_evaluated_invalid_pool_input",
                        "complete": False,
                    },
                    "combined_ranking_complete": False,
                    "incomplete_reasons": [failure_reason],
                    "duplicate_candidate_ids": duplicate_ids,
                    "ledger": [],
                }
            ],
        }
    else:
        payload = dict(base_payload)
        payload["pools"] = [dict(pool) for pool in payload.get("pools", [])]
    accounting = _r4_accounting_fields(
        metadata,
        selected_ids=baseline_ids,
        r4_selected_ids=[],
    )
    payload.update(
        {
            "status": "failed",
            "selection_applied": False,
            "original_selection_preserved": True,
            "failure_reason": str(failure_reason),
            "failure": failure,
            "requested_pool_mode": mode,
            "requested_pool_size": requested,
            "available_candidate_count": available,
            "selected_pool_size": len(selected_pool),
            "selected_pool_ids": pool_ids,
            "requested_input_shortfall": max(0, requested - available),
            "r4_input_candidate_ids": list(pool_ids),
            "r4_call_candidate_ids": list(
                metadata.get("r4_call_candidate_ids", [])
            ),
            "r4_call_count": len(
                metadata.get("r4_call_candidate_ids", [])
            ),
            "r4_call_target_count": len(
                metadata.get("r4_call_target_ids", [])
            ),
            "r4_call_target_ids": list(
                metadata.get("r4_call_target_ids", [])
            ),
            "r4_reused_candidate_ids": list(
                metadata.get("r4_reused_candidate_ids", [])
            ),
            "r4_failed_candidate_ids": list(
                metadata.get("r4_failed_candidate_ids", [])
            ),
            "r4_scoring": dict(metadata),
            "r4_errors": dict(r4_errors),
            **accounting,
            "timing": dict(timing),
        }
    )
    for pool in payload["pools"]:
        if not isinstance(pool, dict):
            continue
        if "r4_pool_denominator" not in pool:
            pool["r4_pool_denominator"] = len(selected_pool)
        if "pool_candidate_ids" not in pool:
            pool["pool_candidate_ids"] = list(pool_ids)
        if "r4_coverage" not in pool:
            pool["r4_coverage"] = {
                "status": "not_evaluated_incomplete_reevaluation",
                "complete": False,
            }
        if "combined_ranking_complete" not in pool:
            pool["combined_ranking_complete"] = False
        if not pool.get("incomplete_reasons"):
            pool["incomplete_reasons"] = [failure_reason]
    if pose_score_only:
        pose_reasons = (
            [str(item) for item in pose_incomplete_reasons]
            if pose_incomplete_reasons is not None
            else [str(failure_reason)]
        )
        for pool in payload["pools"]:
            if not isinstance(pool, dict):
                continue
            pose_shortfall = int(
                pool.get("pose_score_selection_shortfall", top_k)
            )
            pose_counts = dict(pool.get("pose_score_reason_counts", {}))
            cover = pool.get("pose_score_coverage")
            if not isinstance(cover, Mapping):
                cover = {
                    "status": "not_evaluated_incomplete_reevaluation",
                    "complete": False,
                }
            pool.update(
                {
                    "pose_score_selected_ids": list(
                        pool.get("pose_score_selected_ids", [])
                    ),
                    "pose_score_selection_shortfall": pose_shortfall,
                    "shortfall": pose_shortfall,
                    "pose_score_ranking_complete": False,
                    "pose_score_substitution_required": True,
                    "pose_score_coverage": dict(cover),
                    "pose_score_selection_delta_vs_baseline": dict(
                        pool.get(
                            "pose_score_selection_delta_vs_baseline",
                            {
                                "entered": [],
                                "dropped": [],
                                "rescued_from_below_topk": [],
                            },
                        )
                    ),
                    "pose_score_incomplete_reasons": list(pose_reasons),
                    "pose_score_reason_counts": pose_counts,
                    "reason_counts": dict(
                        pool.get("reason_counts", pose_counts)
                    ),
                    "incomplete_reasons": list(
                        dict.fromkeys(
                            [
                                *pool.get("incomplete_reasons", []),
                                *pose_reasons,
                            ]
                        )
                    ),
                }
            )
        first_pool = (
            payload["pools"][0]
            if payload.get("pools")
            and isinstance(payload["pools"][0], dict)
            else {}
        )
        summary = dict(payload.get("pose_score_only") or {})
        summary.update(
            {
                "enabled": True,
                "policy": POSE_SCORE_ONLY_POLICY,
                "direction": POSE_SCORE_ONLY_DIRECTION,
                "tie_policy": POSE_SCORE_ONLY_TIE_POLICY,
                "tie_break": list(POSE_SCORE_ONLY_TIE_BREAK),
                "selected_ids": list(
                    first_pool.get("pose_score_selected_ids", [])
                ),
                "shortfall": int(first_pool.get("shortfall", top_k)),
                "ranking_complete": False,
                "substitution_required": True,
                "reason_counts": dict(
                    first_pool.get("pose_score_reason_counts", {})
                ),
                "incomplete_reasons": list(pose_reasons),
                "coverage": dict(
                    first_pool.get("pose_score_coverage", {})
                ),
            }
        )
        payload.update(
            {
                "selection_policy": POSE_SCORE_ONLY_POLICY,
                "substitution_applied": True,
                "pose_score_only_policy": POSE_SCORE_ONLY_POLICY,
                "pose_score_only_direction": POSE_SCORE_ONLY_DIRECTION,
                "pose_score_only_tie_policy": POSE_SCORE_ONLY_TIE_POLICY,
                "pose_score_only_tie_break": list(
                    POSE_SCORE_ONLY_TIE_BREAK
                ),
                "pose_score_selected_ids": list(
                    first_pool.get("pose_score_selected_ids", [])
                ),
                "pose_score_selection_shortfall": int(
                    first_pool.get("shortfall", top_k)
                ),
                "shortfall": int(first_pool.get("shortfall", top_k)),
                "pose_score_ranking_complete": False,
                "pose_score_substitution_required": True,
                "pose_score_coverage": dict(
                    first_pool.get("pose_score_coverage", {})
                ),
                "pose_score_incomplete_reasons": list(pose_reasons),
                "pose_score_reason_counts": dict(
                    first_pool.get("pose_score_reason_counts", {})
                ),
                "reason_counts": dict(
                    first_pool.get("reason_counts", {})
                ),
                "incomplete_reasons": list(pose_reasons),
                "pose_score_only": summary,
            }
        )
    return payload


def _write_rescorer_r4_summary_csv(
    path: Path,
    ranked_poses: Sequence[Mapping[str, Any]],
) -> str:
    fieldnames = (
        "rank",
        "candidate_id",
        "rescorer_r4_pose_score",
        "rescorer_r4_predicted_pKd",
        "rescorer_r4_vs_rank_score",
        "rescorer_r4_confidence_tier",
        "rescorer_r4_applicability_warning",
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
        "claim_safe",
    )
    temporary_path: str | None = None
    try:
        descriptor, temporary_path = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=str(path.parent),
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for rank, pose in enumerate(ranked_poses, start=1):
                fields = _r4_pose_payload_fields(pose)
                if not fields:
                    continue
                warning = fields["applicability_warning"]
                row = {
                    "rank": int(pose.get("rank", rank)),
                    "candidate_id": str(pose.get("candidate_id", "")),
                    "rescorer_r4_pose_score": repr(
                        float(fields["pose_score"])
                    ),
                    "rescorer_r4_predicted_pKd": repr(
                        float(fields["predicted_pKd"])
                    ),
                    "rescorer_r4_vs_rank_score": repr(
                        float(fields["vs_rank_score"])
                    ),
                    "rescorer_r4_confidence_tier": str(
                        fields["confidence_tier"]
                    ),
                    "rescorer_r4_applicability_warning": (
                        "" if warning is None else str(warning)
                    ),
                    "pose_score": repr(float(fields["pose_score"])),
                    "predicted_pKd": repr(float(fields["predicted_pKd"])),
                    "vs_rank_score": repr(float(fields["vs_rank_score"])),
                    "confidence_tier": str(fields["confidence_tier"]),
                    "applicability_warning": (
                        "" if warning is None else str(warning)
                    ),
                    "claim_safe": "false",
                }
                writer.writerow(row)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
        return str(path)
    finally:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass


def _vs_compact_score(record: Mapping[str, Any]) -> float:
    top_k = record.get("top_k")
    if isinstance(top_k, (list, tuple)) and top_k:
        top = top_k[0]
        if isinstance(top, Mapping):
            for key in ("total_score", "grid_energy", "score"):
                value = top.get(key)
                if isinstance(value, (int, float)) and not isinstance(
                    value, bool
                ):
                    number = float(value)
                    if math.isfinite(number):
                        return number
    value = record.get("score")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if math.isfinite(number):
            return number
    return float("inf")


def _vs_compact_r4_fields(record: Mapping[str, Any]) -> dict[str, Any]:
    top_k = record.get("top_k")
    if not (isinstance(top_k, (list, tuple)) and top_k):
        return {}
    top = top_k[0]
    if not isinstance(top, Mapping):
        return {}
    candidates: list[Mapping[str, Any]] = [top]
    nested = top.get("rescorer_r4")
    if isinstance(nested, Mapping):
        candidates.append(nested)
    terms = top.get("score_terms")
    if isinstance(terms, Mapping):
        candidates.append(terms)
    result: dict[str, Any] = {}
    for name in R4_RESCORER_FIELDS:
        for candidate in candidates:
            if name in candidate and candidate[name] is not None:
                result[name] = candidate[name]
                break
    return result


def write_vs_streaming_artifacts(
    records: Sequence[Mapping[str, Any]],
    *,
    vs_hits_csv_path: str | os.PathLike[str] | None,
    enrichment_ready_path: str | os.PathLike[str] | None,
    top_percent: float,
    checkpoint_path: str | os.PathLike[str] | None = None,
    checkpoint_sha256: str | None = None,
    batches_total: int | None = None,
    batches_executed: int | None = None,
    batches_resumed: int | None = None,
    n_cases: int | None = None,
    n_completed: int | None = None,
    completed: bool | None = None,
    results_sha256: str | None = None,
    extra_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Write deterministic top_percent VS hit artifacts (claim_safe=False).

    The hit filter sorts by best compact pose total_score ascending (lower is
    better), selects ceil(n * top_percent / 100) hits with at least one hit,
    and never makes statistical enrichment or scientific validity claims.
    """

    if (
        isinstance(top_percent, bool)
        or not isinstance(top_percent, (int, float))
        or not math.isfinite(float(top_percent))
        or not (0.0 < float(top_percent) <= 100.0)
    ):
        raise ValueError("top_percent must be a finite number in (0, 100]")
    percent = float(top_percent)
    indexed = [
        (index, dict(record))
        for index, record in enumerate(records)
        if isinstance(record, Mapping)
    ]
    indexed.sort(
        key=lambda pair: (
            _vs_compact_score(pair[1]),
            str(pair[1].get("case_id", f"case_{pair[0]}")),
        )
    )
    n_records = len(indexed)
    hits_count = (
        max(1, min(n_records, int(math.ceil(n_records * percent / 100.0))))
        if n_records
        else 0
    )
    hits: list[dict[str, Any]] = []
    for rank, (original_index, record) in enumerate(
        indexed[:hits_count], start=1
    ):
        r4 = _vs_compact_r4_fields(record)
        hits.append(
            {
                "rank": rank,
                "case_id": str(
                    record.get("case_id") or f"case_{original_index}"
                ),
                "score": (
                    None
                    if not math.isfinite(_vs_compact_score(record))
                    else float(_vs_compact_score(record))
                ),
                "top_percent": percent,
                "result_sha256": record.get("result_sha256"),
                "pose_score": r4.get("pose_score"),
                "predicted_pKd": r4.get("predicted_pKd"),
                "vs_rank_score": r4.get("vs_rank_score"),
                "confidence_tier": r4.get("confidence_tier"),
                "applicability_warning": r4.get("applicability_warning"),
                "claim_safe": False,
            }
        )
    csv_path = (
        Path(vs_hits_csv_path) if vs_hits_csv_path is not None else None
    )
    json_path = (
        Path(enrichment_ready_path)
        if enrichment_ready_path is not None
        else None
    )
    csv_sha256: str | None = None
    if csv_path is not None:
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = (
            "rank",
            "case_id",
            "score",
            "top_percent",
            "result_sha256",
            "pose_score",
            "predicted_pKd",
            "vs_rank_score",
            "confidence_tier",
            "applicability_warning",
            "claim_safe",
        )
        temporary = csv_path.with_name(
            f".{csv_path.name}.{uuid4().hex}.tmp"
        )
        try:
            with temporary.open(
                "w", encoding="utf-8", newline=""
            ) as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
                for hit in hits:
                    row = dict(hit)
                    for key in (
                        "score",
                        "pose_score",
                        "predicted_pKd",
                        "vs_rank_score",
                    ):
                        value = row.get(key)
                        row[key] = (
                            SDF_MISSING_RESCORE_VALUE
                            if value is None
                            else repr(float(value))
                        )
                    row["confidence_tier"] = str(
                        row.get("confidence_tier") or ""
                    )
                    row["applicability_warning"] = str(
                        row.get("applicability_warning") or ""
                    )
                    row["result_sha256"] = str(
                        row.get("result_sha256") or ""
                    )
                    row["claim_safe"] = "false"
                    writer.writerow(row)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, csv_path)
            csv_sha256 = sha256(csv_path.read_bytes()).hexdigest()
        finally:
            if temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass
    metadata: dict[str, Any] = {
        "schema": VS_STREAMING_ARTIFACT_SCHEMA,
        "enabled": True,
        "top_percent": percent,
        "n_cases": int(n_cases if n_cases is not None else n_records),
        "n_completed": int(
            n_completed if n_completed is not None else n_records
        ),
        "hits_count": int(hits_count),
        "hits": hits,
        "vs_hits_csv": (
            csv_path.name if csv_path is not None else None
        ),
        "vs_hits_csv_path": str(csv_path) if csv_path is not None else None,
        "vs_hits_csv_sha256": csv_sha256,
        "enrichment_ready_json": (
            json_path.name if json_path is not None else None
        ),
        "enrichment_ready_json_path": (
            str(json_path) if json_path is not None else None
        ),
        "checkpoint_path": (
            str(checkpoint_path) if checkpoint_path is not None else None
        ),
        "checkpoint_sha256": checkpoint_sha256,
        "batches_total": (
            int(batches_total) if batches_total is not None else None
        ),
        "batches_executed": (
            int(batches_executed) if batches_executed is not None else 0
        ),
        "batches_resumed": (
            int(batches_resumed) if batches_resumed is not None else 0
        ),
        "completed": bool(completed),
        "results_sha256": results_sha256,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
        "enrichment_claim": False,
        "note": (
            "Top-percent hit selection is a deterministic descriptive filter; "
            "it makes no statistical enrichment, calibration, or scientific "
            "validity claim."
        ),
    }
    metadata["counts"] = {
        "n_cases": metadata["n_cases"],
        "n_completed": metadata["n_completed"],
        "batches_total": metadata["batches_total"],
        "batches_executed": metadata["batches_executed"],
        "batches_resumed": metadata["batches_resumed"],
        "hits_count": metadata["hits_count"],
    }
    if extra_metadata:
        metadata["extra"] = dict(extra_metadata)
    if json_path is not None:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            **metadata,
            "vs_hits_csv_sha256": csv_sha256,
            "enrichment_ready": True,
        }
        temporary_json = json_path.with_name(
            f".{json_path.name}.{uuid4().hex}.tmp"
        )
        try:
            temporary_json.write_text(
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                    allow_nan=False,
                )
                + "\n",
                encoding="utf-8",
            )
            os.replace(temporary_json, json_path)
        finally:
            if temporary_json.exists():
                try:
                    temporary_json.unlink()
                except OSError:
                    pass
        metadata["enrichment_ready_json_sha256"] = (
            sha256(json_path.read_bytes()).hexdigest()
        )
    metadata["artifacts_sha256"] = {
        "vs_hits.csv": csv_sha256,
        "enrichment_ready.json": metadata.get(
            "enrichment_ready_json_sha256"
        ),
    }
    return metadata


from betelgeuze_engine_v2.docking import vs_batch_streamer as _vs_streamer

VS_CHECKPOINT_SCHEMA_ID = _vs_streamer.CHECKPOINT_SCHEMA_ID
VS_CHECKPOINT_FORMAT_VERSION = _vs_streamer.CHECKPOINT_FORMAT_VERSION
VS_CHECKPOINT_HEADER_TYPE = "header"
VS_CHECKPOINT_REQUIRED_HEADER_FIELDS = _vs_streamer.HEADER_REQUIRED_FIELDS
VS_CHECKPOINT_ERROR_CODES = _vs_streamer.CHECKPOINT_ERROR_CODES
VS_RAW_SIDECAR_SCHEMA_ID = (
    "betelgeuze.vs_streaming_raw_sidecar/2.0.0"
)
VS_RAW_MANIFEST_SCHEMA_ID = (
    "betelgeuze.vs_streaming_raw_sidecar_manifest/2.0.0"
)
VS_RAW_MANIFEST_FILENAME = "manifest.json"
VS_DEFAULT_FEATURE_SCHEMA_VERSION = _vs_streamer.R4_SCHEMA_ID


class VsCheckpointContractError(_vs_streamer.CheckpointError):
    """Frozen checkpoint v2 contract error with a stable error_code prefix."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(f"{error_code}: {message}", error_code=str(error_code))


def _vs_contract_error(
    error_code: str, message: str
) -> VsCheckpointContractError:
    return VsCheckpointContractError(error_code, message)


def _vs_canonical_json_text(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def vs_canonical_json_text(value: Any) -> str:
    return _vs_canonical_json_text(value)


def vs_sha256_text(text: str) -> str:
    return _vs_streamer.sha256_text(text)


def vs_sha256_file(path: str | os.PathLike[str]) -> str:
    return _vs_streamer.sha256_file(Path(path))


def _vs_require_sha256(value: Any, *, field: str) -> str:
    if not isinstance(value, str):
        raise _vs_contract_error(
            "checkpoint_corrupted",
            f"{field} must be a lowercase 64-hex SHA-256 string",
        )
    normalized = value.strip()
    if not re.fullmatch(r"[0-9a-f]{64}", normalized):
        raise _vs_contract_error(
            "checkpoint_corrupted",
            f"{field} must be a lowercase 64-hex SHA-256 string",
        )
    return normalized


def vs_canonical_pocket_sha256(pocket: Any) -> str:
    """Return canonical pocket hash via the single-source streamer helper.

    Explicit 3D pockets delegate directly to ``vs_batch_streamer.canonical_pocket_sha256``.
    When a CPU streaming batch omits ``pocket`` (``None`` or empty mapping so the
    executor derives an automatic pocket from ligand coordinates), return a
    deterministic auto-pocket sentinel hash instead of raising.
    """

    if pocket is None:
        return _vs_streamer.sha256_text(
            _vs_canonical_json_text({"mode": "auto", "center": [], "size": []})
        )
    if isinstance(pocket, Mapping):
        raw_center = pocket.get("center", pocket.get("pocket_center"))
        raw_size = pocket.get("size", pocket.get("pocket_size"))
        if raw_center is None and raw_size is None:
            return _vs_streamer.sha256_text(
                _vs_canonical_json_text({"mode": "auto", "center": [], "size": []})
            )
        normalized = {
            "center": list(raw_center) if isinstance(raw_center, (list, tuple)) else [],
            "size": list(raw_size) if isinstance(raw_size, (list, tuple)) else [],
        }
        return _vs_streamer.canonical_pocket_sha256(normalized)
    raise ValueError("pocket must be a mapping with center and size or None")


def vs_ligand_manifest_sha256(entries: Sequence[Any]) -> str:
    cases: list[dict[str, str]] = []
    for entry in entries:
        if isinstance(entry, Mapping):
            case_id = entry.get("case_id") or entry.get("job_id")
            digest = entry.get("ligand_content_sha256") or entry.get(
                "sha256"
            )
        elif isinstance(entry, (list, tuple)) and len(entry) == 2:
            case_id, digest = entry[0], entry[1]
        else:
            raise ValueError(
                "ligand manifest entries must be (case_id, sha256) pairs"
            )
        if not isinstance(case_id, str) or not case_id:
            raise ValueError("ligand manifest case_id must be non-empty")
        cases.append(
            {
                "case_id": case_id,
                "ligand_content_sha256": _vs_require_sha256(
                    digest, field="ligand_sha256"
                ),
            }
        )
    return _vs_streamer.ligand_manifest_sha256(cases)


def vs_compute_engine_build_sha256(
    explicit: str | None = None,
    *,
    streamer_module: Any | None = None,
) -> str:
    if explicit is not None:
        return _vs_require_sha256(explicit, field="engine_build_sha256")
    module = streamer_module if streamer_module is not None else _vs_streamer
    helper = getattr(module, "compute_engine_build_sha256", None)
    if callable(helper):
        return str(helper())
    return _vs_streamer.compute_engine_build_sha256()


def vs_rescorer_checkpoint_identity(
    rescorer_model: str | None,
) -> tuple[str | None, str | None, Path | None]:
    """Return (weights_sha256, feature_schema_version, weights_path) for R4."""

    if str(rescorer_model or "").lower() != "r4":
        return None, None, None
    availability = r4_rescorer_availability()
    if availability.get("available") is not True:
        raise _r4_rescorer_error(
            str(
                availability.get("reason")
                or availability.get("error_code")
                or "module/weights unavailable"
            )
        )
    weights_raw = availability.get("weights_path")
    if not isinstance(weights_raw, str):
        raise _r4_rescorer_error("weights path unavailable")
    weights_path = Path(weights_raw)
    if not weights_path.is_file():
        raise _r4_rescorer_error(
            f"weights JSON missing or unreadable: {weights_path}"
        )
    module = importlib.import_module(R4_RESCORER_MODULE)
    schema_version = getattr(module, "SCHEMA_ID", None)
    if not isinstance(schema_version, str) or not schema_version:
        schema_version = VS_DEFAULT_FEATURE_SCHEMA_VERSION
    return vs_sha256_file(weights_path), schema_version, weights_path


def vs_build_checkpoint_header(
    *,
    case_ids: Sequence[str],
    settings: Mapping[str, Any],
    receptor_sha256: str,
    ligand_manifest_sha256: str,
    pocket_sha256: str,
    engine_build_sha256: str,
    rescorer_weights_sha256: str | None = None,
    feature_schema_version: str | None = None,
    store_top_pose_coords: bool = False,
) -> dict[str, Any]:
    normalized_case_ids = [str(case_id) for case_id in case_ids]
    if not normalized_case_ids:
        raise ValueError("checkpoint header requires at least one case_id")
    if len(set(normalized_case_ids)) != len(normalized_case_ids):
        raise ValueError("checkpoint header case_ids must be unique")
    if not isinstance(store_top_pose_coords, bool):
        raise ValueError("store_top_pose_coords must be a bool")
    receptor = _vs_require_sha256(
        receptor_sha256, field="receptor_sha256"
    )
    ligand_manifest = _vs_require_sha256(
        ligand_manifest_sha256, field="ligand_manifest_sha256"
    )
    pocket = _vs_require_sha256(pocket_sha256, field="pocket_sha256")
    engine_build = _vs_require_sha256(
        engine_build_sha256, field="engine_build_sha256"
    )
    rescorer_weights = (
        None
        if rescorer_weights_sha256 is None
        else _vs_require_sha256(
            rescorer_weights_sha256, field="rescorer_weights_sha256"
        )
    )
    if feature_schema_version is not None and (
        not isinstance(feature_schema_version, str)
        or not feature_schema_version
    ):
        raise ValueError(
            "feature_schema_version must be a non-empty string or None"
        )
    case_ids_sha256 = vs_sha256_text(
        _vs_canonical_json_text(normalized_case_ids)
    )
    signature = {
        "schema_id": VS_CHECKPOINT_SCHEMA_ID,
        "checkpoint_format_version": VS_CHECKPOINT_FORMAT_VERSION,
        "case_ids": normalized_case_ids,
        "case_ids_sha256": case_ids_sha256,
        "receptor_sha256": receptor,
        "ligand_manifest_sha256": ligand_manifest,
        "pocket_sha256": pocket,
        "engine_build_sha256": engine_build,
        "rescorer_weights_sha256": rescorer_weights,
        "feature_schema_version": feature_schema_version,
        "store_top_pose_coords": bool(store_top_pose_coords),
        "settings": dict(settings),
    }
    signature_sha256 = vs_sha256_text(
        _vs_canonical_json_text(signature)
    )
    return {
        "type": VS_CHECKPOINT_HEADER_TYPE,
        "schema_id": VS_CHECKPOINT_SCHEMA_ID,
        "checkpoint_format_version": VS_CHECKPOINT_FORMAT_VERSION,
        "case_ids": normalized_case_ids,
        "case_ids_sha256": case_ids_sha256,
        "receptor_sha256": receptor,
        "ligand_manifest_sha256": ligand_manifest,
        "pocket_sha256": pocket,
        "engine_build_sha256": engine_build,
        "rescorer_weights_sha256": rescorer_weights,
        "feature_schema_version": feature_schema_version,
        "store_top_pose_coords": bool(store_top_pose_coords),
        "signature": signature,
        "signature_sha256": signature_sha256,
        **dict(_vs_streamer.CLAIM_FLAGS),
    }


def _vs_validate_checkpoint_top_pose_coords(
    results: Sequence[Any],
) -> None:
    for result in results:
        if not isinstance(result, Mapping):
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "checkpoint result must be a mapping",
            )
        if str(result.get("status") or "") != "ok":
            continue
        top_k = result.get("top_k")
        if not isinstance(top_k, (list, tuple)) or not top_k:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "checkpoint ok result missing top_k list",
            )
        for pose in top_k:
            try:
                _vs_streamer.validate_pose_record(
                    pose, store_top_pose_coords=True
                )
            except _vs_streamer.CheckpointError as exc:
                raise _vs_contract_error(
                    exc.error_code or "checkpoint_corrupted",
                    str(exc),
                ) from exc


def vs_validate_checkpoint_header(
    header: Any,
    *,
    expected_header: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(header, Mapping) and header.get("type") != VS_CHECKPOINT_HEADER_TYPE:
        raise _vs_contract_error(
            "checkpoint_corrupted", "checkpoint first line is not a header"
        )
    try:
        validated = _vs_streamer.validate_checkpoint_header_v2(header)
    except _vs_streamer.CheckpointError as exc:
        raise _vs_contract_error(
            exc.error_code or "checkpoint_corrupted",
            str(exc),
        ) from exc
    _vs_require_sha256(
        validated["engine_build_sha256"], field="engine_build_sha256"
    )
    case_ids = validated.get("case_ids")
    if case_ids is not None:
        if (
            not isinstance(case_ids, (list, tuple))
            or not case_ids
            or not all(isinstance(item, str) and item for item in case_ids)
            or len(set(case_ids)) != len(case_ids)
        ):
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "checkpoint header case_ids must be unique non-empty strings",
            )
        if validated.get("case_ids_sha256") != vs_sha256_text(
            _vs_canonical_json_text([str(item) for item in case_ids])
        ):
            raise _vs_contract_error(
                "checkpoint_signature_mismatch",
                "header case_ids_sha256 mismatch",
            )
    else:
        sig_case_ids_sha = (
            validated["signature"].get("case_ids_sha256")
            if isinstance(validated.get("signature"), Mapping)
            else None
        )
        try:
            _vs_require_sha256(
                sig_case_ids_sha, field="signature.case_ids_sha256"
            )
        except VsCheckpointContractError as exc:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "checkpoint header missing case_ids and valid signature.case_ids_sha256",
            ) from exc
    if expected_header is not None:
        expected = vs_validate_checkpoint_header(
            expected_header, expected_header=None
        )
        fields_to_compare: tuple[str, ...] = VS_CHECKPOINT_REQUIRED_HEADER_FIELDS
        if "case_ids" in expected or "case_ids" in validated:
            fields_to_compare = (*fields_to_compare, "case_ids")
        for field in fields_to_compare:
            if validated.get(field) != expected.get(field):
                raise _vs_contract_error(
                    "checkpoint_signature_mismatch",
                    f"checkpoint header field {field} mismatch on resume",
                )
    return validated


def vs_rewrite_checkpoint_v2(
    path: str | os.PathLike[str],
    header: Mapping[str, Any],
    batches: Mapping[int, Mapping[str, Any]],
) -> None:
    _vs_streamer.rewrite_checkpoint_v2(Path(path), header, batches)


def vs_load_checkpoint_v2(
    path: str | os.PathLike[str],
    *,
    expected_header: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    checkpoint_path = Path(path)
    if not checkpoint_path.is_file():
        return {
            "header": None,
            "batches": {},
            "trailing_incomplete": False,
        }
    try:
        header, batches, trailing_incomplete = _vs_streamer.parse_checkpoint_v2(
            checkpoint_path
        )
    except _vs_streamer.CheckpointError as exc:
        raise _vs_contract_error(
            exc.error_code or "checkpoint_corrupted",
            str(exc),
        ) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise _vs_contract_error(
            "checkpoint_corrupted",
            f"checkpoint unreadable/invalid UTF-8: {exc}",
        ) from exc
    header = vs_validate_checkpoint_header(
        header, expected_header=expected_header
    )
    for batch_index, payload in batches.items():
        case_ids_field = payload.get("case_ids")
        if (
            not isinstance(case_ids_field, (list, tuple))
            or not case_ids_field
            or not all(
                isinstance(item, str) and item
                for item in case_ids_field
            )
            or len(set(case_ids_field)) != len(case_ids_field)
        ):
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"checkpoint batch {batch_index} missing/invalid case_ids",
            )
        results = payload.get("results", [])
        result_case_ids = [
            str(item.get("case_id"))
            for item in results
            if isinstance(item, Mapping)
        ]
        if len(result_case_ids) != len(results) or result_case_ids != [
            str(item) for item in case_ids_field
        ]:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"checkpoint batch {batch_index} case_ids mismatch",
            )
        if (
            expected_header is not None
            and isinstance(expected_header.get("case_ids"), (list, tuple))
        ):
            expected_cases = set(
                str(item) for item in expected_header["case_ids"]
            )
            if not set(str(item) for item in case_ids_field).issubset(
                expected_cases
            ):
                raise _vs_contract_error(
                    "checkpoint_signature_mismatch",
                    f"checkpoint batch {batch_index} case_ids not bound to header",
                )
    if trailing_incomplete:
        vs_rewrite_checkpoint_v2(checkpoint_path, header, batches)
    return {
        "header": header,
        "batches": batches,
        "trailing_incomplete": trailing_incomplete,
    }


def vs_checkpoint_error_code(exc: BaseException) -> str | None:
    text = str(exc)
    for code in VS_CHECKPOINT_ERROR_CODES:
        if text == code or text.startswith(f"{code}:"):
            return code
    for attr in ("error_code", "code"):
        value = getattr(exc, attr, None)
        if value in VS_CHECKPOINT_ERROR_CODES:
            return str(value)
    return None


def _vs_json_safe_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _vs_json_safe_value(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_vs_json_safe_value(item) for item in value]
    if isinstance(value, np.ndarray):
        return _vs_json_safe_value(value.tolist())
    if hasattr(value, "tolist") and not isinstance(
        value, (str, bytes)
    ):
        try:
            return _vs_json_safe_value(value.tolist())
        except Exception:  # noqa: BLE001
            pass
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def vs_raw_sidecar_dir(
    checkpoint_path: str | os.PathLike[str],
) -> Path:
    return Path(str(checkpoint_path) + ".raw")


def _vs_read_checkpoint_header_identity(
    checkpoint_path: str | os.PathLike[str] | None,
) -> tuple[str | None, str | None]:
    if checkpoint_path is None:
        return None, None
    path = Path(checkpoint_path)
    if not path.is_file():
        return None, None
    try:
        with path.open("r", encoding="utf-8") as handle:
            first_line = handle.readline()
        header = json.loads(first_line)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None, None
    if not isinstance(header, Mapping) or header.get("type") != "header":
        return None, None
    schema_id = header.get("schema_id")
    signature = header.get("signature_sha256")
    return (
        str(schema_id) if isinstance(schema_id, str) else None,
        str(signature) if isinstance(signature, str) else None,
    )


def vs_write_raw_sidecar(
    raw_dir: str | os.PathLike[str],
    case_id: str,
    result: Mapping[str, Any],
    *,
    checkpoint_path: str | os.PathLike[str] | None = None,
) -> tuple[Path, dict[str, Any]]:
    directory = Path(raw_dir)
    directory.mkdir(parents=True, exist_ok=True)
    safe_result = _vs_json_safe_value(dict(result))
    result_sha = vs_sha256_text(
        _vs_canonical_json_text(safe_result)
    )
    schema_id, signature_sha = _vs_read_checkpoint_header_identity(
        checkpoint_path
    )
    payload = {
        "schema_id": VS_RAW_SIDECAR_SCHEMA_ID,
        "case_id": str(case_id),
        "checkpoint_schema_id": schema_id,
        "checkpoint_signature_sha256": signature_sha,
        "result_sha256": result_sha,
        "result": safe_result,
    }
    sidecar = directory / (
        vs_sha256_text(str(case_id)) + ".json"
    )
    temporary = sidecar.with_name(
        f".{sidecar.name}.{uuid4().hex}.tmp"
    )
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(
                _vs_canonical_json_text(payload) + "\n"
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, sidecar)
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass
    return sidecar, {
        "case_id": str(case_id),
        "filename": sidecar.name,
        "result_sha256": result_sha,
    }


def vs_update_raw_manifest(
    raw_dir: str | os.PathLike[str],
    *,
    checkpoint_path: str | os.PathLike[str] | None = None,
    new_entries: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    directory = Path(raw_dir)
    directory.mkdir(parents=True, exist_ok=True)
    manifest_path = directory / VS_RAW_MANIFEST_FILENAME
    existing_entries: dict[str, dict[str, Any]] = {}
    schema_id, signature_sha = _vs_read_checkpoint_header_identity(
        checkpoint_path
    )
    if manifest_path.is_file():
        try:
            existing = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"raw sidecar manifest unreadable: {exc}",
            ) from exc
        if not isinstance(existing, Mapping) or existing.get(
            "schema_id"
        ) != VS_RAW_MANIFEST_SCHEMA_ID:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "raw sidecar manifest schema mismatch",
            )
        if existing.get("checkpoint_signature_sha256") != signature_sha:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "raw sidecar manifest checkpoint signature mismatch",
            )
        raw_entries = existing.get("entries")
        if not isinstance(raw_entries, list) or existing.get(
            "manifest_sha256"
        ) != vs_sha256_text(
            _vs_canonical_json_text(raw_entries)
        ):
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "raw sidecar manifest hash mismatch",
            )
        for item in raw_entries:
            if isinstance(item, Mapping) and isinstance(
                item.get("case_id"), str
            ):
                existing_entries[str(item["case_id"])] = dict(item)
    for entry in new_entries:
        if not isinstance(entry, Mapping):
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "raw sidecar manifest entry invalid",
            )
        case_id = str(entry.get("case_id") or "")
        filename = str(entry.get("filename") or "")
        digest = str(entry.get("result_sha256") or "")
        if not case_id or not filename or not re.fullmatch(
            r"[0-9a-f]{64}", digest
        ):
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "raw sidecar manifest entry missing fields",
            )
        previous = existing_entries.get(case_id)
        if previous is not None and previous.get(
            "result_sha256"
        ) != digest:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"raw sidecar result mismatch for case {case_id}",
            )
        existing_entries[case_id] = {
            "case_id": case_id,
            "filename": filename,
            "result_sha256": digest,
        }
    entries = [
        existing_entries[key] for key in sorted(existing_entries)
    ]
    manifest = {
        "schema_id": VS_RAW_MANIFEST_SCHEMA_ID,
        "checkpoint_schema_id": schema_id,
        "checkpoint_signature_sha256": signature_sha,
        "entries": entries,
        "manifest_sha256": vs_sha256_text(
            _vs_canonical_json_text(entries)
        ),
    }
    temporary = manifest_path.with_name(
        f".{manifest_path.name}.{uuid4().hex}.tmp"
    )
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(
                _vs_canonical_json_text(manifest) + "\n"
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, manifest_path)
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass
    return manifest


def vs_load_raw_sidecars(
    raw_dir: str | os.PathLike[str],
    *,
    checkpoint_path: str | os.PathLike[str] | None = None,
    expected_signature_sha256: str | None = None,
) -> tuple[dict[str, dict[str, Any]], str | None]:
    directory = Path(raw_dir)
    if not directory.is_dir():
        return {}, None
    manifest_path = directory / VS_RAW_MANIFEST_FILENAME
    sidecar_files = sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.name != VS_RAW_MANIFEST_FILENAME
    )
    if not sidecar_files and not manifest_path.is_file():
        return {}, None
    if not manifest_path.is_file():
        raise _vs_contract_error(
            "checkpoint_corrupted",
            "raw sidecar manifest missing; refusing unverified .raw sidecars",
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _vs_contract_error(
            "checkpoint_corrupted",
            f"raw sidecar manifest unreadable: {exc}",
        ) from exc
    if not isinstance(manifest, Mapping) or manifest.get(
        "schema_id"
    ) != VS_RAW_MANIFEST_SCHEMA_ID:
        raise _vs_contract_error(
            "checkpoint_corrupted", "raw sidecar manifest schema mismatch"
        )
    entries = manifest.get("entries")
    if not isinstance(entries, list) or manifest.get(
        "manifest_sha256"
    ) != vs_sha256_text(_vs_canonical_json_text(entries)):
        raise _vs_contract_error(
            "checkpoint_corrupted", "raw sidecar manifest hash mismatch"
        )
    header_schema, header_signature = _vs_read_checkpoint_header_identity(
        checkpoint_path
    )
    if expected_signature_sha256 is None:
        expected_signature_sha256 = header_signature
    if expected_signature_sha256 is None and header_signature is not None:
        expected_signature_sha256 = header_signature
    manifest_signature = manifest.get("checkpoint_signature_sha256")
    if (
        expected_signature_sha256 is not None
        and manifest_signature != expected_signature_sha256
    ):
        raise _vs_contract_error(
            "checkpoint_corrupted",
            "raw sidecar manifest checkpoint signature mismatch",
        )
    manifest_schema = manifest.get("checkpoint_schema_id")
    if (
        header_schema is not None
        and manifest_schema is not None
        and manifest_schema != header_schema
    ):
        raise _vs_contract_error(
            "checkpoint_corrupted",
            "raw sidecar manifest checkpoint schema mismatch",
        )
    expected_files: set[str] = set()
    raw_results: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise _vs_contract_error(
                "checkpoint_corrupted", "raw sidecar entry invalid"
            )
        case_id = entry.get("case_id")
        filename = entry.get("filename")
        result_sha = entry.get("result_sha256")
        if (
            not isinstance(case_id, str)
            or not case_id
            or not isinstance(filename, str)
            or not filename
            or "/" in filename
            or "\\" in filename
            or filename == VS_RAW_MANIFEST_FILENAME
            or not isinstance(result_sha, str)
            or not re.fullmatch(r"[0-9a-f]{64}", result_sha)
        ):
            raise _vs_contract_error(
                "checkpoint_corrupted",
                "raw sidecar manifest entry fields invalid",
            )
        if case_id in raw_results:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"duplicate raw sidecar case {case_id}",
            )
        expected_files.add(filename)
        sidecar = directory / filename
        if not sidecar.is_file():
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"raw sidecar missing for case {case_id}",
            )
        try:
            payload = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"raw sidecar unreadable for case {case_id}: {exc}",
            ) from exc
        if not isinstance(payload, Mapping) or payload.get(
            "schema_id"
        ) != VS_RAW_SIDECAR_SCHEMA_ID:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"raw sidecar schema mismatch for case {case_id}",
            )
        result = payload.get("result")
        if not isinstance(result, Mapping) or payload.get(
            "case_id"
        ) != case_id or payload.get("result_sha256") != result_sha:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"raw sidecar entry hash mismatch for case {case_id}",
            )
        if expected_signature_sha256 is not None and payload.get(
            "checkpoint_signature_sha256"
        ) != expected_signature_sha256:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"raw sidecar checkpoint binding mismatch for case {case_id}",
            )
        if vs_sha256_text(
            _vs_canonical_json_text(result)
        ) != result_sha:
            raise _vs_contract_error(
                "checkpoint_corrupted",
                f"raw sidecar content hash mismatch for case {case_id}",
            )
        raw_results[case_id] = dict(result)
    actual_files = {path.name for path in sidecar_files}
    if actual_files != expected_files:
        raise _vs_contract_error(
            "checkpoint_corrupted",
            "raw sidecar directory contains missing/unlisted files",
        )
    return raw_results, vs_sha256_text(
        _vs_canonical_json_text(entries)
    )


def _scorer_v2_config_class() -> Any:
    """Resolve the active ScorerV2Config class (supports test/W1 patching)."""

    import betelgeuze_engine_v2.docking.scorer_v2 as scorer_v2_module

    module_attr = getattr(
        scorer_v2_module, "ScorerV2Config", _ORIGINAL_SCORER_V2_CONFIG
    )
    pipeline_attr = globals().get("ScorerV2Config", _ORIGINAL_SCORER_V2_CONFIG)
    if pipeline_attr is not _ORIGINAL_SCORER_V2_CONFIG:
        return pipeline_attr
    return module_attr


def _flex_validation_error(exc: BaseException) -> DockingPipelineError:
    detail = str(exc)
    if "flex_residues_invalid" not in detail:
        detail = f"flex_residues_invalid: {detail}"
    if "fail-closed" not in detail.lower():
        detail = f"{detail}; fail-closed (no silent ignore)"
    return DockingPipelineError(detail, error_code="flex_residues_invalid")


def _import_flex_sidechains() -> Any | None:
    try:
        return importlib.import_module(
            "betelgeuze_engine_v2.docking.flex_sidechains"
        )
    except Exception:  # noqa: BLE001 - optional module probe
        return None


def normalize_flex_residues(flex_residues: Any) -> list[str] | None:
    """Validate/normalize ``CHAIN:RESSEQ`` flex residue specifications.

    Delegates to the Wave C w1 :mod:`flex_sidechains` canonical validator.
    Returns ``None`` for absent/empty input, otherwise the canonical list in
    requested order.  Invalid format/type/duplicate/over-limit input fails
    closed with ``flex_residues_invalid``.
    """

    if flex_residues is None:
        return None
    flex_module = _import_flex_sidechains()
    if flex_module is not None and callable(
        getattr(flex_module, "normalize_flex_residue_tokens", None)
    ):
        try:
            tokens = flex_module.normalize_flex_residue_tokens(flex_residues)
        except ValueError as exc:
            raise _flex_validation_error(exc) from exc
        except Exception as exc:  # noqa: BLE001 - fail closed
            raise _flex_validation_error(exc) from exc
        if tokens is None:
            return None
        return [str(token) for token in tokens]
    # Minimal fallback only when the w1 module itself is unavailable.
    if isinstance(flex_residues, str) or not isinstance(
        flex_residues, (list, tuple)
    ):
        raise DockingPipelineError(
            "flex_residues_invalid: flex_residues must be a sequence of "
            "'CHAIN:RESSEQ' strings or null; fail-closed (no silent ignore)",
            error_code="flex_residues_invalid",
        )
    raw_items = list(flex_residues)
    if not raw_items:
        return None
    if len(raw_items) > MAX_FLEX_RESIDUES:
        raise _flex_validation_error(
            ValueError(
                f"at most {MAX_FLEX_RESIDUES} flexible residues are supported"
            )
        )
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_item in raw_items:
        if not isinstance(raw_item, str):
            raise _flex_validation_error(
                ValueError("each flexible residue key must be a string")
            )
        text = raw_item.strip()
        match = _FLEX_RESIDUE_PATTERN.fullmatch(text)
        if match is None:
            raise _flex_validation_error(
                ValueError(f"malformed residue key {raw_item!r}")
            )
        canonical = f"{match.group(1)}:{int(match.group(2))}"
        if canonical in seen:
            raise _flex_validation_error(
                ValueError(f"duplicate flexible residue key {canonical!r}")
            )
        seen.add(canonical)
        normalized.append(canonical)
    return normalized


def _scorer_config_field_names(config_cls: Any) -> set[str]:
    names: set[str] = set()
    if dataclasses.is_dataclass(config_cls):
        try:
            names.update(field.name for field in dataclasses.fields(config_cls))
        except TypeError:
            pass
    try:
        signature = inspect.signature(config_cls)
    except (TypeError, ValueError):
        signature = None
    if signature is not None:
        for name, parameter in signature.parameters.items():
            if parameter.kind in (
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            ):
                names.add(name)
    return names


def flex_residues_option_support() -> dict[str, Any]:
    """Probe whether the current scorer/native stack can consume flex residues.

    Requires both the w1 ``ScorerV2Config.flex_residues`` field and the real
    ``flex_sidechains`` validation/joint-refinement API.  Missing pieces stay
    fail-closed.
    """

    config_cls = _scorer_v2_config_class()
    field_names = _scorer_config_field_names(config_cls)
    config_field = next(
        (
            name
            for name in ("flex_residues", "flex_sidechains")
            if name in field_names
        ),
        None,
    )
    session_keyword = False
    try:
        from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Session

        session_keyword = _callable_accepts_keyword(
            ScorerV2Session, "flex_residues"
        )
    except Exception:
        session_keyword = False
    flex_module = _import_flex_sidechains()
    module_detail = ""
    required_api = (
        "normalize_flex_residue_tokens",
        "validate_flex_residues",
        "flex_residue_summary",
        "build_flex_sidechain_model",
        "joint_refine_poses",
    )
    module_supported = bool(
        flex_module is not None
        and all(
            callable(getattr(flex_module, name, None))
            for name in required_api
        )
    )
    if flex_module is None:
        module_detail = "flex_sidechains module unavailable"
    elif not module_supported:
        missing = [
            name
            for name in required_api
            if not callable(getattr(flex_module, name, None))
        ]
        module_detail = f"flex_sidechains missing API: {missing}"
    session_joint_refine = False
    try:
        from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Session

        session_joint_refine = callable(
            getattr(ScorerV2Session, "joint_refine_poses", None)
        )
    except Exception:
        session_joint_refine = False
    supported = bool(
        config_field and module_supported and session_joint_refine
    )
    return {
        "supported": supported,
        "config_field": config_field,
        "session_keyword": session_keyword,
        "session_joint_refine": session_joint_refine,
        "module_supported": module_supported,
        "module_detail": module_detail,
        "detail": (
            "w1 flex_sidechains validation + joint_refine_poses available"
            if supported
            else "flex_residues physics support is incomplete in "
            "ScorerV2Config/ScorerV2Session/flex_sidechains; fail-closed"
        ),
    }


def _apply_flex_residues_config(
    config: Any,
    flex_residues: Sequence[str] | None,
) -> tuple[Any, dict[str, Any]]:
    if flex_residues is None:
        return config, {"supported": False, "config_field": None, "session_keyword": False}
    support = flex_residues_option_support()
    if not support["supported"]:
        raise DockingPipelineError(
            "flex_residues_unsupported: flex_residues requested but Wave C "
            "w1 flex-residue physics support is unavailable on this branch; "
            "fail-closed (no silent ignore)",
            error_code="flex_residues_unsupported",
        )
    config_field = support.get("config_field")
    if config_field:
        values = tuple(str(v) for v in flex_residues)
        value: Any = values
        try:
            if dataclasses.is_dataclass(config) and not isinstance(config, type):
                config = dataclasses.replace(config, **{config_field: value})
            else:
                new_config = copy.copy(config)
                object.__setattr__(new_config, config_field, value)
                config = new_config
        except Exception as exc:
            raise DockingPipelineError(
                "flex_residues_unsupported: unable to apply flex_residues to "
                f"ScorerV2Config: {type(exc).__name__}: {exc}; fail-closed",
                error_code="flex_residues_unsupported",
            ) from exc
    return config, dict(support)


def _receptor_residue_keys(system: AllAtomSystem) -> set[str]:
    chain_ids = {
        chain.index: (str(chain.chain_id).strip() or "A")
        for chain in system.chains
    }
    keys: set[str] = set()
    for residue in system.residues:
        chain_id = chain_ids.get(residue.chain_index, "A")
        keys.add(f"{chain_id}:{int(residue.sequence_number)}")
    return keys


def validate_flex_residues_against_system(
    flex_residues: Sequence[str] | None,
    receptor_system: AllAtomSystem,
) -> list[str] | None:
    normalized = normalize_flex_residues(flex_residues)
    if normalized is None:
        return None
    flex_module = _import_flex_sidechains()
    if flex_module is not None and callable(
        getattr(flex_module, "validate_flex_residues", None)
    ):
        try:
            validated = flex_module.validate_flex_residues(
                receptor_system, normalized
            )
        except ValueError as exc:
            raise _flex_validation_error(exc) from exc
        except Exception as exc:  # noqa: BLE001 - fail closed
            raise _flex_validation_error(exc) from exc
        if not isinstance(validated, Mapping) or validated.get("enabled") is not True:
            raise DockingPipelineError(
                "flex_residues_invalid: flex_sidechains validation did not "
                "enable the requested residues; fail-closed (no silent ignore)",
                error_code="flex_residues_invalid",
            )
        return normalized
    available = _receptor_residue_keys(receptor_system)
    missing = [spec for spec in normalized if spec not in available]
    if missing:
        raise DockingPipelineError(
            "flex_residues_invalid: flex residue(s) not found in receptor: "
            + ", ".join(missing)
            + "; fail-closed (no silent ignore)",
            error_code="flex_residues_invalid",
        )
    return normalized


def validate_flex_residues_against_receptor(
    flex_residues: Sequence[str] | None,
    *,
    receptor_path: str | Path | None = None,
    receptor_bytes: bytes | None = None,
    receptor_suffix: str | None = None,
    receptor_cleaning: str | bool | None = "strict",
    receptor_altloc_policy: str | None = None,
    receptor_connectivity_policy: str | None = None,
) -> list[str] | None:
    """Validate flex residue specs against receptor structure fail-closed."""

    normalized = normalize_flex_residues(flex_residues)
    if normalized is None:
        return None
    cleaning_mode, altloc_policy, connectivity_policy = _resolve_receptor_cleaning(
        receptor_cleaning,
        receptor_altloc_policy,
        receptor_connectivity_policy,
    )
    system: AllAtomSystem | None = None
    if receptor_path is not None:
        path = Path(receptor_path)
        system = _load_structure(
            path,
            "receptor",
            backend="numpy",
            altloc_policy=altloc_policy,
            connectivity_policy=connectivity_policy,
        )
    elif receptor_bytes is not None:
        suffix = str(receptor_suffix or "").lower()
        text = bytes(receptor_bytes).decode("utf-8")
        if suffix in {".cif", ".mmcif"}:
            system = parse_mmcif_receptor(
                text,
                source_id="api_receptor",
                backend="numpy",
                altloc_policy=altloc_policy,
                connectivity_policy=connectivity_policy,
            )
        elif suffix == ".pdb":
            system = parse_pdb(
                text,
                source_id="api_receptor",
                backend="numpy",
                altloc_policy=altloc_policy,
                connectivity_policy=connectivity_policy,
            )
        else:
            raise DockingPipelineError(
                "flex_residues_invalid: unsupported receptor extension for "
                f"flex residue validation: {receptor_suffix!r}; "
                "fail-closed (no silent ignore)",
                error_code="flex_residues_invalid",
            )
    if system is None:
        return normalized
    return validate_flex_residues_against_system(normalized, system)


_FLEX_POSE_METADATA_KEYS = (
    "initial_score",
    "refined_score",
    "flex_initial_score",
    "flex_refined_score",
    "ils_total_score",
    "flex_chi_initial_deg",
    "flex_chi_final_deg",
    "flex_chi_delta_deg",
    "flex_coordinates",
    "geometry_validation",
    "refine_iterations",
    "refine_accepted_updates",
    "refine_max_ligand_atom_displacement_angstrom",
)


def _flex_pose_payload_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key in _FLEX_POSE_METADATA_KEYS:
        if key not in item:
            continue
        value = item[key]
        if key in {
            "initial_score",
            "refined_score",
            "flex_initial_score",
            "flex_refined_score",
            "ils_total_score",
            "refine_max_ligand_atom_displacement_angstrom",
        }:
            fields[key] = float(value)
        elif key in {"refine_iterations", "refine_accepted_updates"}:
            fields[key] = int(value)
        elif key in {
            "flex_chi_initial_deg",
            "flex_chi_final_deg",
            "flex_chi_delta_deg",
            "geometry_validation",
        }:
            fields[key] = dict(value) if isinstance(value, Mapping) else {}
        else:
            fields[key] = value
    return fields


def _joint_refine_flex_poses(
    scorer_v2_session: Any,
    poses: Sequence[Mapping[str, Any]],
    flex_residues: Sequence[str],
) -> tuple[list[dict[str, Any]], dict[str, Any], float, dict[str, Any]]:
    """Run w1 joint ligand+sidechain refinement on selected ILS poses.

    w1's ``refined_score`` (background rigid-receptor context + dynamic
    flexible-sidechain evaluator at the refined flex coordinates) is the
    authoritative joint energy for flex mode; the pipeline propagates it into
    ``total_score``/``score``/``score_terms['total_score']`` while preserving
    the original ILS score for provenance.  Default ``flex_residues=None``
    never enters this function and remains bit-exact.
    """

    started = time.perf_counter()
    joint_inputs: list[dict[str, Any]] = []
    for pose in poses:
        item = dict(pose)
        item["coordinates"] = np.ascontiguousarray(
            np.asarray(pose["coordinates"], dtype=np.float64)
        )
        joint_inputs.append(item)
    try:
        joint = scorer_v2_session.joint_refine_poses(
            joint_inputs,
            iterations_budget=8,
            initial_step_size=0.15,
            max_displacement_angstrom=0.5,
        )
    except ValueError as exc:
        raise _flex_validation_error(exc) from exc
    except Exception as exc:  # noqa: BLE001 - fail closed
        raise DockingPipelineError(
            "flex_refinement_failed: w1 joint_refine_poses failed: "
            f"{type(exc).__name__}: {exc}; fail-closed (no silent ignore)",
            error_code="flex_refinement_failed",
        ) from exc
    if not isinstance(joint, Mapping):
        raise DockingPipelineError(
            "flex_refinement_failed: joint_refine_poses returned a "
            "non-mapping result; fail-closed",
            error_code="flex_refinement_failed",
        )
    raw_refined = joint.get("poses")
    if not isinstance(raw_refined, (list, tuple)) or len(raw_refined) != len(
        joint_inputs
    ):
        raise DockingPipelineError(
            "flex_refinement_failed: joint_refine_poses returned an invalid "
            "pose sequence; fail-closed",
            error_code="flex_refinement_failed",
        )
    refined_poses: list[dict[str, Any]] = []
    for original, refined_raw in zip(joint_inputs, raw_refined):
        if not isinstance(refined_raw, Mapping):
            raise DockingPipelineError(
                "flex_refinement_failed: joint_refine_poses returned a "
                "non-mapping pose; fail-closed",
                error_code="flex_refinement_failed",
            )
        item = dict(refined_raw)
        for key, value in original.items():
            if key not in item:
                item[key] = value
        old_total = float(
            original.get("total_score", original.get("score", 0.0))
        )
        initial_score = float(item.get("initial_score", old_total))
        refined_score = float(item.get("refined_score", initial_score))
        if not (
            math.isfinite(initial_score) and math.isfinite(refined_score)
        ):
            raise DockingPipelineError(
                "flex_refinement_failed: non-finite joint refinement score; "
                "fail-closed",
                error_code="flex_refinement_failed",
            )
        item["ils_total_score"] = old_total
        item["flex_initial_score"] = initial_score
        item["flex_refined_score"] = refined_score
        item["initial_score"] = initial_score
        item["refined_score"] = refined_score
        item["total_score"] = refined_score
        item["score"] = refined_score
        terms = dict(original.get("score_terms", {}) or {})
        terms["total_score"] = refined_score
        terms["flex_joint_initial_score"] = initial_score
        terms["flex_joint_refined_score"] = refined_score
        item["score_terms"] = terms
        refined_poses.append(item)
    refined_poses.sort(
        key=lambda p: (
            float(p.get("flex_refined_score", p.get("total_score", 0.0))),
            int(p.get("conformer_index", 0)),
            int(p.get("worker_id", 0)),
            int(p.get("step_id", 0)),
        )
    )
    elapsed = time.perf_counter() - started
    geometry = dict(joint.get("geometry_validation", {}) or {})
    timings = dict(joint.get("timings_sec", {}) or {})
    if not timings.get("total"):
        timings["total"] = elapsed
    timings["pipeline_hook_total"] = elapsed
    summary = {
        "enabled": True,
        "schema_id": joint.get("schema_id"),
        "flex_residues": [str(v) for v in flex_residues],
        "flex_atom_indices": [
            int(v) for v in joint.get("flex_atom_indices", []) or []
        ],
        "geometry_validation": geometry,
        "timings_sec": timings,
        "iterations_budget": 8,
        "initial_step_size": 0.15,
        "max_displacement_angstrom": 0.5,
        "poses_refined": len(refined_poses),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }
    return refined_poses, dict(joint), elapsed, summary


def _physics_sites_metadata(
    scorer_v2_session: Any,
    receptor: AllAtomSystem,
    *,
    metal_coordination: bool,
    keep_binding_waters: bool,
) -> dict[str, Any]:
    """Extract deterministic metal/water site metadata from w1 typing flags."""

    typing = getattr(scorer_v2_session, "typing", None)
    if typing is None:
        return {}
    chain_ids = {
        chain.index: (str(chain.chain_id).strip() or "A")
        for chain in receptor.chains
    }

    def _site(global_index: int) -> dict[str, Any]:
        atom = receptor.atoms[int(global_index)]
        residue = receptor.residues[int(atom.residue_index)]
        chain = chain_ids.get(int(residue.chain_index), "A")
        resname = str(residue.name).strip().upper()
        resseq = int(residue.sequence_number)
        return {
            "label": f"{resname} {chain}:{resseq}",
            "residue": resname,
            "residue_name": resname,
            "chain": chain,
            "resseq": resseq,
            "atom_name": str(atom.name),
            "atom_index": int(global_index),
            "element": str(atom.element).upper(),
        }

    rec_heavy_indices = list(getattr(typing, "rec_heavy_indices", ()) or ())
    metadata: dict[str, Any] = {}
    if metal_coordination:
        metal_flags = list(getattr(typing, "rec_heavy_metal", ()) or ())
        metal_sites: list[dict[str, Any]] = []
        for flag_index, is_metal in enumerate(metal_flags):
            if not is_metal or flag_index >= len(rec_heavy_indices):
                continue
            site = _site(int(rec_heavy_indices[flag_index]))
            site["ion"] = site["element"]
            metal_sites.append(site)
        metadata["metal_ions"] = metal_sites
        metadata["metal_ion_count"] = len(metal_sites)
    if keep_binding_waters:
        water_flags = list(
            getattr(typing, "rec_heavy_binding_water", ()) or ()
        )
        water_sites: list[dict[str, Any]] = []
        for flag_index, is_water in enumerate(water_flags):
            if not is_water or flag_index >= len(rec_heavy_indices):
                continue
            site = _site(int(rec_heavy_indices[flag_index]))
            if site["residue_name"] not in {
                "HOH",
                "WAT",
                "H2O",
                "DOD",
                "D2O",
                "TIP3",
                "TIP3P",
                "SOL",
                "BWAT",
            }:
                site["residue_name"] = "HOH"
                site["residue"] = "HOH"
                site["label"] = (
                    f"HOH {site['chain']}:{site['resseq']}"
                )
            water_sites.append(site)
        metadata["binding_waters"] = water_sites
        metadata["binding_water_count"] = len(water_sites)
        metadata["binding_waters_present"] = bool(water_sites)
    return metadata


def scorer_v2_option_support() -> dict[str, Any]:
    """Probe whether ``ScorerV2Config`` supports Wave B metal/water fields.

    The Wave B w1 fields are optional on this branch.  The probe is
    intentionally fail-closed: callers must not silently drop requested
    ``metal_coordination`` / ``keep_binding_waters`` flags when the config
    class does not declare them.
    """

    config_cls = _scorer_v2_config_class()
    field_names: set[str] = set()
    if dataclasses.is_dataclass(config_cls):
        try:
            field_names.update(
                field.name for field in dataclasses.fields(config_cls)
            )
        except TypeError:
            pass
    try:
        signature = inspect.signature(config_cls)
    except (TypeError, ValueError):
        signature = None
    if signature is not None:
        for name, parameter in signature.parameters.items():
            if parameter.kind in (
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            ):
                field_names.add(name)
    for name in ("metal_coordination", "keep_binding_waters"):
        if hasattr(config_cls, name):
            field_names.add(name)
    supported = {
        name: name in field_names
        for name in ("metal_coordination", "keep_binding_waters")
    }
    missing = [name for name, present in supported.items() if not present]
    return {
        "config_class": getattr(config_cls, "__name__", str(config_cls)),
        "supported": supported,
        "metal_coordination_supported": supported["metal_coordination"],
        "keep_binding_waters_supported": supported["keep_binding_waters"],
        "all_supported": not missing,
        "missing": missing,
        "detail": (
            "ScorerV2Config supports metal_coordination/keep_binding_waters"
            if not missing
            else "ScorerV2Config lacks Wave B fields: " + ", ".join(missing)
        ),
    }


def _apply_scorer_v2_option_flags(
    config: Any,
    *,
    metal_coordination: bool,
    keep_binding_waters: bool,
) -> Any:
    if not metal_coordination and not keep_binding_waters:
        return config
    support = scorer_v2_option_support()
    unsupported = [
        name
        for name, requested in (
            ("metal_coordination", metal_coordination),
            ("keep_binding_waters", keep_binding_waters),
        )
        if requested and not support["supported"].get(name, False)
    ]
    if unsupported:
        raise DockingPipelineError(
            "metal_water_option_unsupported: "
            + ", ".join(unsupported)
            + " requested but ScorerV2Config on this branch lacks the field(s); "
            "fail-closed (no silent ignore)",
            error_code="metal_water_option_unsupported",
        )
    updates = {
        name: True
        for name, requested in (
            ("metal_coordination", metal_coordination),
            ("keep_binding_waters", keep_binding_waters),
        )
        if requested
    }
    try:
        if dataclasses.is_dataclass(config) and not isinstance(config, type):
            return dataclasses.replace(config, **updates)
        new_config = copy.copy(config)
        for name, value in updates.items():
            if not hasattr(new_config, name):
                raise AttributeError(
                    f"config object lacks requested field {name!r}"
                )
            try:
                object.__setattr__(new_config, name, value)
            except Exception:
                setattr(new_config, name, value)
        return new_config
    except Exception as exc:
        raise DockingPipelineError(
            "metal_water_option_unsupported: unable to apply requested "
            f"ScorerV2Config option(s) {sorted(updates)}: "
            f"{type(exc).__name__}: {exc}; fail-closed",
            error_code="metal_water_option_unsupported",
        ) from exc


def _scorer_v2_effective_flags(
    config: Any | None,
    *,
    metal_coordination: bool,
    keep_binding_waters: bool,
) -> tuple[bool, bool]:
    effective_metal = bool(metal_coordination)
    effective_waters = bool(keep_binding_waters)
    if config is not None:
        if getattr(config, "metal_coordination", None) is True:
            effective_metal = True
        if getattr(config, "keep_binding_waters", None) is True:
            effective_waters = True
    return effective_metal, effective_waters


def _scorer_v2_config_fingerprint(config: Any | None) -> dict[str, Any]:
    if config is None:
        return {}
    if dataclasses.is_dataclass(config) and not isinstance(config, type):
        return {
            str(field.name): repr(getattr(config, field.name, None))
            for field in dataclasses.fields(config)
        }
    if isinstance(config, Mapping):
        return {str(key): repr(value) for key, value in sorted(config.items())}
    return {"repr": repr(config)}


class ReceptorGridCacheRegistry:
    """Thread-safe lazily populated registry of NativeReceptorGridCache objects.

    Jobs in the same batch share one registry.  The first job to reach the
    native ILS stage creates the cache from its existing
    ``ScorerV2Session._native`` context (``prebuild_palette=True``); concurrent
    jobs with the same cache key block on the registry lock and reuse that
    cache instead of rebuilding the receptor affinity grid.
    """

    def __init__(self, *, label: str = "") -> None:
        self.label = str(label or "")
        self._lock = threading.Lock()
        self._caches: dict[str, Any] = {}
        self._creation_count = 0
        self._last_key: str | None = None

    def get_or_create(
        self,
        *,
        key: str,
        scorer_ctx: Any,
        spacing: float,
        margin: float,
        grid_precision: str,
        thread_count: int,
        prebuild_palette: bool = True,
    ) -> tuple[Any, bool]:
        normalized_key = str(key)
        if not normalized_key:
            raise ValueError("receptor grid cache key must be non-empty")
        with self._lock:
            existing = self._caches.get(normalized_key)
            if existing is not None:
                self._last_key = normalized_key
                return existing, False
            try:
                import betelgeuze_engine_v2_native as native
            except Exception as exc:  # noqa: BLE001 - fail closed
                raise DockingPipelineError(
                    "receptor_grid_cache_unavailable: unable to import "
                    f"betelgeuze_engine_v2_native: {type(exc).__name__}: {exc}; "
                    "fail-closed",
                    error_code="receptor_grid_cache_unavailable",
                ) from exc
            cache_cls = getattr(native, "NativeReceptorGridCache", None)
            if cache_cls is None:
                raise DockingPipelineError(
                    "receptor_grid_cache_unavailable: installed native binding "
                    "lacks NativeReceptorGridCache; fail-closed",
                    error_code="receptor_grid_cache_unavailable",
                )
            cache = cache_cls(
                scorer_ctx,
                spacing=float(spacing),
                margin=float(margin),
                grid_precision=str(grid_precision),
                thread_count=int(thread_count),
                prebuild_palette=bool(prebuild_palette),
            )
            self._caches[normalized_key] = cache
            self._creation_count += 1
            self._last_key = normalized_key
            return cache, True

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "label": self.label,
                "entries": len(self._caches),
                "creations": self._creation_count,
                "last_key": self._last_key,
            }

    def clear(self) -> None:
        with self._lock:
            self._caches.clear()


def _grid_cache_key(
    *,
    receptor_sha256: str | None,
    pocket_center: Sequence[float],
    pocket_size: Sequence[float],
    scorer_config: Any | None,
    grid_precision: str,
    grid_spacing: float,
    grid_margin: float,
    thread_count: int,
    metal_coordination: bool,
    keep_binding_waters: bool,
    receptor_cleaning_mode: str | None = None,
    receptor_altloc_policy: str | None = None,
    receptor_connectivity_policy: str | None = None,
) -> str:
    payload = {
        "schema": "betelgeuze.receptor_grid_cache_key/1.0.0",
        "receptor_sha256": str(receptor_sha256 or ""),
        "pocket_center": [float(value) for value in pocket_center],
        "pocket_size": [float(value) for value in pocket_size],
        "scorer_config": _scorer_v2_config_fingerprint(scorer_config),
        "grid_precision": str(grid_precision),
        "grid_spacing": float(grid_spacing),
        "grid_margin": float(grid_margin),
        "thread_count": int(thread_count),
        "metal_coordination": bool(metal_coordination),
        "keep_binding_waters": bool(keep_binding_waters),
        "receptor_cleaning_mode": receptor_cleaning_mode,
        "receptor_altloc_policy": receptor_altloc_policy,
        "receptor_connectivity_policy": receptor_connectivity_policy,
    }
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return sha256(encoded.encode("utf-8")).hexdigest()


def _resolve_native_grid_cache(
    receptor_grid_cache: Any | None,
    *,
    cache_key: str,
    scorer_ctx: Any,
    spacing: float,
    margin: float,
    grid_precision: str,
    thread_count: int,
) -> Any | None:
    if receptor_grid_cache is None:
        return None
    get_or_create = getattr(receptor_grid_cache, "get_or_create", None)
    if callable(get_or_create):
        cache, _created = get_or_create(
            key=cache_key,
            scorer_ctx=scorer_ctx,
            spacing=float(spacing),
            margin=float(margin),
            grid_precision=str(grid_precision),
            thread_count=int(thread_count),
            prebuild_palette=True,
        )
        return cache
    # Support callers that pass a pre-built NativeReceptorGridCache directly.
    cache_precision = getattr(receptor_grid_cache, "grid_precision", None)
    cache_spacing = getattr(receptor_grid_cache, "spacing", None)
    cache_margin = getattr(receptor_grid_cache, "margin", None)
    if cache_precision is not None and str(cache_precision) != str(grid_precision):
        raise DockingPipelineError(
            "grid_precision does not match receptor_grid_cache precision "
            f"({grid_precision!r} != {cache_precision!r})",
            error_code="grid_precision_mismatch",
        )
    if cache_spacing is not None and abs(float(cache_spacing) - float(spacing)) > 1.0e-9:
        raise DockingPipelineError(
            "grid_spacing does not match receptor_grid_cache spacing "
            f"({spacing!r} != {cache_spacing!r})",
            error_code="grid_cache_mismatch",
        )
    if cache_margin is not None and abs(float(cache_margin) - float(margin)) > 1.0e-9:
        raise DockingPipelineError(
            "grid_margin does not match receptor_grid_cache margin "
            f"({margin!r} != {cache_margin!r})",
            error_code="grid_cache_mismatch",
        )
    return receptor_grid_cache


def _hip_ils_provider_supports_guided_seeds(
    runner: Any,
    probe: Mapping[str, Any],
) -> bool:
    for key in (
        "guided_seeds_supported",
        "supports_guided_seeds",
        "guided_seeds",
    ):
        if key in probe and probe.get(key) is False:
            return False
    supported_options = probe.get("supported_options")
    if isinstance(supported_options, Mapping):
        if supported_options.get("guided_seeds") is False:
            return False
    elif isinstance(supported_options, (list, tuple, set, frozenset)):
        if "guided_seeds" not in {str(item) for item in supported_options}:
            return False
    return _callable_accepts_keyword(runner, "guided_seeds")


def _load_hip_ils_provider(*, guided_seeds: bool) -> Any:
    try:
        module = importlib.import_module(HIP_ILS_PROVIDER_MODULE)
    except Exception as exc:  # noqa: BLE001 - fail closed; no CPU fallback
        raise DockingPipelineError(
            "hip_ils_unavailable: Cannot import HIP ILS provider "
            f"{HIP_ILS_PROVIDER_MODULE}: {type(exc).__name__}: {exc}; "
            "fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        ) from exc
    probe_fn = getattr(module, "probe", None)
    if not callable(probe_fn):
        raise DockingPipelineError(
            "hip_ils_unavailable: HIP ILS provider lacks probe(); "
            "fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    try:
        probe_result = probe_fn()
    except Exception as exc:  # noqa: BLE001 - fail closed
        raise DockingPipelineError(
            "hip_ils_unavailable: HIP ILS provider probe() failed: "
            f"{type(exc).__name__}: {exc}; fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        ) from exc
    if not isinstance(probe_result, Mapping):
        raise DockingPipelineError(
            "hip_ils_unavailable: HIP ILS provider probe() must return a "
            "mapping; fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    available = probe_result.get("available") is True
    fail_closed = bool(probe_result.get("fail_closed", not available))
    if not available or fail_closed:
        backend_status = str(
            probe_result.get("backend_status") or "fail_closed_unavailable"
        )
        error_code = str(
            probe_result.get("error_code") or "hip_ils_unavailable"
        )
        error = str(probe_result.get("error") or "")
        detail = (
            "hip_ils_unavailable: HIP ILS provider unavailable "
            f"(backend_status={backend_status}, error_code={error_code}, "
            f"error={error}); fail-closed; no CPU fallback"
        )
        raise DockingPipelineError(detail, error_code="hip_ils_unavailable")
    is_available = getattr(module, "is_available", None)
    if callable(is_available):
        try:
            available_flag = bool(is_available())
        except Exception as exc:  # noqa: BLE001 - fail closed
            raise DockingPipelineError(
                "hip_ils_unavailable: HIP ILS provider is_available() failed: "
                f"{type(exc).__name__}: {exc}; fail-closed; no CPU fallback",
                error_code="hip_ils_unavailable",
            ) from exc
        if not available_flag:
            raise DockingPipelineError(
                "hip_ils_unavailable: HIP ILS provider is_available() returned "
                "False; fail-closed; no CPU fallback",
                error_code="hip_ils_unavailable",
            )
    runner = getattr(module, "run_hip_ils_docking", None)
    if not callable(runner):
        raise DockingPipelineError(
            "hip_ils_unavailable: HIP ILS provider lacks "
            "run_hip_ils_docking(); fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    for required_keyword in (
        "scorer_v2_session",
        "master_seed",
        "exhaustiveness",
        "mc_steps",
        "grid_spacing",
        "grid_margin",
        "n_polish",
        "cluster_rmsd",
        "thread_count",
        "mc_bfgs_iters",
        "polish_bfgs_iters",
        "grid_precision",
        "receptor_grid_cache",
    ):
        if not _callable_accepts_keyword(runner, required_keyword):
            raise DockingPipelineError(
                "hip_ils_unavailable: HIP ILS provider run_hip_ils_docking "
                f"does not accept required keyword {required_keyword!r}; "
                "fail-closed; no CPU fallback",
                error_code="hip_ils_unavailable",
            )
    if guided_seeds and not _hip_ils_provider_supports_guided_seeds(
        runner, probe_result
    ):
        raise DockingPipelineError(
            "hip_ils_guided_seeds_unsupported: guided_seeds=True requested but "
            "HIP ILS provider does not declare/accept guided_seeds support; "
            "fail-closed (no silent ignore)",
            error_code="hip_ils_guided_seeds_unsupported",
        )
    return module, runner, dict(probe_result)


def _ensure_legacy_loaded() -> None:
    """Import torch-era v1/Halton/L-BFGS symbols lazily for legacy paths only."""
    if _LEGACY_STATE.get("loaded"):
        return
    _LEGACY_STATE["loaded"] = True
    import torch as _torch
    from betelgeuze_engine_v2.docking import p0_refinement as _pr
    from betelgeuze_app import docking_scoring as _ds
    from betelgeuze_app import docking_search as _dsearch

    globals().update(
        {
            "torch": _torch,
            "P0RefinementConfig": _pr.P0RefinementConfig,
            "P0RigidTorsionModel": _pr.P0RigidTorsionModel,
            "minimize_rigid_torsion": _pr.minimize_rigid_torsion,
            "build_chemistry_objective": _ds.build_chemistry_objective,
            "build_pocket_definition": _ds.build_pocket_definition,
            "build_scoring_session": _ds.build_scoring_session,
            "score_pose_batch": _ds.score_pose_batch,
            "score_pose_coordinates": _ds.score_pose_coordinates,
            "_ORIGINAL_SCORE_POSE_COORDINATES": _ds.score_pose_coordinates,
            "BestEvaluatedTracker": _dsearch.BestEvaluatedTracker,
            "COARSE_CANDIDATE_COUNT": _dsearch.COARSE_CANDIDATE_COUNT,
            "COARSE_TOP_POOL_SIZE": _dsearch.COARSE_TOP_POOL_SIZE,
            "DIVERSITY_RMSD_ANGSTROM": _dsearch.DIVERSITY_RMSD_ANGSTROM,
            "FINE_CANDIDATE_COUNT": _dsearch.FINE_CANDIDATE_COUNT,
            "build_soft_core_chemistry_objective": _dsearch.build_soft_core_chemistry_objective,
            "generate_coarse_to_fine_candidates": _dsearch.generate_coarse_to_fine_candidates,
        }
    )
POCKET_PADDING_ANGSTROM = 4.0
MIN_POCKET_HALF_EXTENT_ANGSTROM = 6.0
MAX_SEARCH_EXCLUSIONS = 256
REFINEMENT_MAX_ITERATIONS = 60
REFINEMENT_MAX_EVALUATIONS = 1200
REFINEMENT_GRADIENT_TOLERANCE = 1.0e-4
REFINEMENT_MAX_TRANSLATION_STEP = 0.5
REFINEMENT_MAX_ROTATION_STEP = 0.25
REFINEMENT_MAX_TORSION_STEP = 0.25
SOFT_CORE_MAX_ITERATIONS = 35
SOFT_CORE_MAX_EVALUATIONS = 800
SOFT_CORE_GRADIENT_TOLERANCE = 1.0e-3
SOFT_CORE_MAX_TRANSLATION_STEP = 0.75
SOFT_CORE_MAX_ROTATION_STEP = 0.35
SOFT_CORE_MAX_TORSION_STEP = 0.5
REFINEMENT_SET_MAX = 16
REFINEMENT_SET_MIN = 12
CLAIM_SAFE_REASON = (
    "research prototype: the active flagship pose score is the uncalibrated "
    "chemistry-aware scorer_v2 (v2+ils+r35) ordering score with unvalidated "
    "deterministic proxy partial charges; legacy v1 mode uses the historical "
    "scorer_v1 with the same unvalidated proxy charges; these scores are not "
    "a calibrated or validated binding affinity; p0_validity is a diagnostic, "
    "not a PoseBusters or production gate; no scientific validity, "
    "calibrated free-energy, or affinity claim is made"
)
DEFAULT_RADIUS_ANGSTROM = 1.70


def _sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if is_torch_tensor(value):
        return _jsonable(value.detach().cpu().tolist())
    if isinstance(value, np.ndarray):
        return _jsonable(value.tolist())
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite float in pipeline output")
        return value
    if isinstance(value, (bool, int, str)) or value is None:
        return value
    return str(value)


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(_jsonable(payload), indent=2, sort_keys=True, allow_nan=False)
        + "\n",
        encoding="utf-8",
    )


def _resolve_receptor_cleaning(
    receptor_cleaning: str | bool | None,
    receptor_altloc_policy: str | None,
    receptor_connectivity_policy: str | None,
) -> tuple[str, str, str]:
    if receptor_cleaning is None:
        cleaning_mode = "strict"
    elif isinstance(receptor_cleaning, bool):
        cleaning_mode = "rcsb_opt_in" if receptor_cleaning else "strict"
    elif isinstance(receptor_cleaning, str):
        normalized = receptor_cleaning.strip().lower()
        if normalized in {"strict", "none", "off", "default", "false"}:
            cleaning_mode = "strict"
        elif normalized in {"rcsb_opt_in", "rcsb", "clean", "true", "on"}:
            cleaning_mode = "rcsb_opt_in"
        else:
            raise ValueError(
                f"unsupported receptor_cleaning: {receptor_cleaning!r}"
            )
    else:
        raise ValueError("receptor_cleaning must be a bool or string")

    if receptor_altloc_policy is None:
        altloc_policy = (
            "highest_occupancy"
            if cleaning_mode == "rcsb_opt_in"
            else "reject"
        )
    else:
        altloc_policy = str(receptor_altloc_policy).strip().lower()
        if altloc_policy not in {"reject", "first", "highest_occupancy"}:
            raise ValueError(
                f"unsupported receptor_altloc_policy: {receptor_altloc_policy!r}"
            )
    if receptor_connectivity_policy is None:
        connectivity_policy = (
            "record_unrepresented"
            if cleaning_mode == "rcsb_opt_in"
            else "reject_unrepresented"
        )
    else:
        connectivity_policy = str(receptor_connectivity_policy).strip().lower()
        if connectivity_policy not in {
            "reject_unrepresented",
            "record_unrepresented",
        }:
            raise ValueError(
                "unsupported receptor_connectivity_policy: "
                f"{receptor_connectivity_policy!r}"
            )
    return cleaning_mode, altloc_policy, connectivity_policy


def _receptor_cleaning_summary(
    cleaning_mode: str,
    altloc_policy: str,
    connectivity_policy: str,
) -> dict[str, Any]:
    if (
        cleaning_mode == "strict"
        and altloc_policy == "reject"
        and connectivity_policy == "reject_unrepresented"
    ):
        return {}
    return {
        "receptor_cleaning": cleaning_mode,
        "receptor_altloc_policy": altloc_policy,
        "receptor_connectivity_policy": connectivity_policy,
    }


def _load_structure(
    path: Path,
    kind: str,
    *,
    backend: str = "torch",
    altloc_policy: str = "reject",
    connectivity_policy: str = "reject_unrepresented",
) -> AllAtomSystem:
    if not path.is_file():
        raise FileNotFoundError(f"{kind} file not found: {path}")
    suffix = path.suffix.lower()
    if suffix in {".cif", ".mmcif"}:
        if kind != "receptor":
            raise ValueError(
                f"unsupported {kind} extension {suffix!r}; expected .pdb, .sdf or .mol"
            )
        text = path.read_text(encoding="utf-8")
        system = parse_mmcif_receptor(
            text,
            source_id=str(path),
            backend=backend,
            altloc_policy=altloc_policy,
            connectivity_policy=connectivity_policy,
        )
    elif suffix == ".pdb":
        text = path.read_text(encoding="utf-8")
        system = parse_pdb(
            text,
            source_id=str(path),
            backend=backend,
            altloc_policy=altloc_policy,
            connectivity_policy=connectivity_policy,
        )
    elif suffix in {".sdf", ".mol"}:
        text = path.read_text(encoding="utf-8")
        system = parse_sdf_v2000(text, source_id=str(path), backend=backend)
    else:
        expected = (
            ".pdb, .cif, .mmcif, .sdf or .mol"
            if kind == "receptor"
            else ".pdb, .sdf or .mol"
        )
        raise ValueError(
            f"unsupported {kind} extension {suffix!r}; expected {expected}"
        )
    if system.model_count != 1:
        raise ValueError(
            f"{kind} must contain exactly one model, got {system.model_count}"
        )
    if system.atom_count == 0:
        raise ValueError(f"{kind} contains no atoms")
    coordinates = system.coordinates_np[0]
    if not bool(np.isfinite(coordinates).all()):
        raise ValueError(f"{kind} contains non-finite coordinates")
    return system


def _radii(elements: Sequence[str]) -> np.ndarray:
    return np.asarray(
        [
            float(DEFAULT_RADII_ANGSTROM.get(str(element).upper(), DEFAULT_RADIUS_ANGSTROM))
            for element in elements
        ],
        dtype=np.float64,
    )


def _parse_pocket(
    pocket: Mapping[str, Any] | str | Path | None,
    ligand_coordinates: Any,
    ligand_elements: Sequence[str],
) -> dict[str, Any]:
    coords_np = to_numpy(ligand_coordinates, dtype=np.float64)
    if pocket is None:
        heavy = [
            index
            for index, element in enumerate(ligand_elements)
            if str(element).upper() != "H"
        ]
        selected = heavy or list(range(len(ligand_elements)))
        heavy_coordinates = coords_np[np.asarray(selected, dtype=np.int64)]
        center = heavy_coordinates.mean(axis=0)
        half_extent = np.abs(heavy_coordinates - center).max(axis=0)
        half_extent = np.maximum(
            half_extent + POCKET_PADDING_ANGSTROM,
            MIN_POCKET_HALF_EXTENT_ANGSTROM,
        )
        return {
            "source": "auto_ligand_heavy_atom_centroid",
            "center": center.tolist(),
            "size": (2.0 * half_extent).tolist(),
            "box_low": (center - half_extent).tolist(),
            "box_high": (center + half_extent).tolist(),
        }
    if isinstance(pocket, (str, Path)):
        pocket = _load_pocket_file(pocket)
    if not isinstance(pocket, Mapping):
        raise ValueError(
            "pocket must be None, a mapping with center and size, or a JSON file path"
        )
    if "center" not in pocket or "size" not in pocket:
        raise ValueError("explicit pocket requires 'center' and 'size'")
    center = pocket["center"]
    size = pocket["size"]
    if not isinstance(center, (list, tuple)) or not isinstance(size, (list, tuple)):
        raise ValueError("pocket center and size must each contain 3 numbers")
    if len(center) != 3 or len(size) != 3:
        raise ValueError("pocket center and size must each contain 3 numbers")
    try:
        center_values = [float(value) for value in center]
        size_values = [float(value) for value in size]
    except (TypeError, ValueError) as exc:
        raise ValueError("pocket center and size must contain numbers") from exc
    if not all(math.isfinite(value) for value in center_values + size_values):
        raise ValueError("pocket center and size must be finite")
    if any(value <= 0.0 for value in size_values):
        raise ValueError("pocket size must be strictly positive on every axis")
    half = [0.5 * value for value in size_values]
    return {
        "source": "explicit",
        "center": center_values,
        "size": size_values,
        "box_low": [center_values[i] - half[i] for i in range(3)],
        "box_high": [center_values[i] + half[i] for i in range(3)],
    }


def _load_pocket_file(pocket: str | Path) -> Mapping[str, Any]:
    if isinstance(pocket, str):
        path = Path(pocket)
        if not path.is_file():
            stripped = pocket.strip()
            if stripped.startswith("{"):
                try:
                    decoded = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"invalid inline pocket JSON: {exc}") from exc
                if not isinstance(decoded, Mapping):
                    raise ValueError(
                        "pocket JSON must decode to an object with 'center' and 'size'"
                    )
                return decoded
            raise ValueError(f"pocket JSON file not found: {pocket}")
    else:
        path = pocket
        if not path.is_file():
            raise ValueError(f"pocket JSON file not found: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"unable to read pocket JSON file {path}: {exc}") from exc
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid pocket JSON in {path}: {exc}") from exc
    if not isinstance(decoded, Mapping):
        raise ValueError(f"pocket JSON in {path} must decode to an object")
    return decoded


def _search_exclusions(
    receptor_coordinates: Any,
    receptor_radii: Any,
    pocket: Mapping[str, Any],
) -> tuple[ExclusionSphere, ...]:
    receptor_coordinates = to_numpy(receptor_coordinates, dtype=np.float64)
    receptor_radii = to_numpy(receptor_radii, dtype=np.float64).reshape(-1)
    center = np.asarray(pocket["center"], dtype=np.float64)
    half = 0.5 * np.asarray(pocket["size"], dtype=np.float64)
    margin = 4.0
    low = center - half - margin
    high = center + half + margin
    mask = ((receptor_coordinates >= low) & (receptor_coordinates <= high)).all(axis=1)
    indices = np.flatnonzero(mask).tolist()
    if len(indices) > MAX_SEARCH_EXCLUSIONS:
        distances = (
            (receptor_coordinates[indices] - center) ** 2
        ).sum(axis=1)
        order = np.argsort(distances)[:MAX_SEARCH_EXCLUSIONS]
        indices = [indices[int(i)] for i in order.tolist()]
    return tuple(
        ExclusionSphere(
            name=f"receptor_atom_{index}",
            center=tuple(float(v) for v in receptor_coordinates[index].tolist()),
            radius=float(0.55 * receptor_radii[index]),
        )
        for index in indices
    )


def _validity_payload(diagnostic: Any) -> dict[str, Any]:
    payload = diagnostic.to_dict()
    keys = (
        "schema_id",
        "algorithm",
        "valid",
        "complete",
        "valid_within_evaluated_scope",
        "claim_safe",
        "clash_pair_count",
        "internal_clash_pair_count",
        "receptor_ligand_clash_pair_count",
        "ligand_ligand_contact_count",
        "receptor_ligand_contact_count",
        "min_atom_distance_angstrom",
        "receptor_ligand_min_distance_angstrom",
        "min_surface_gap_angstrom",
        "max_overlap_angstrom",
        "min_vdw_distance_ratio",
        "max_clash_severity",
        "minimum_distance_global",
        "blockers",
        "observability_limits",
        "stereochemistry_checked",
        "stereochemistry_matches",
        "stereochemistry_error",
        "posebusters_minimum_distance_checked",
        "posebusters_minimum_distance_angstrom",
        "posebusters_minimum_distance_ratio",
        "posebusters_minimum_distance_passed",
        "posebusters_clash_pair_count",
        "internal_dg_clash_checked",
        "internal_dg_clash_passed",
        "internal_dg_clash_pair_count",
        "internal_dg_min_bound_percent_error",
        "internal_dg_topology_sha256",
        "internal_dg_clash_rule",
    )
    result = {key: payload.get(key) for key in keys}
    result["valid"] = bool(diagnostic.valid)
    result["claim_safe"] = False
    return result


_WATER_RESNAMES = frozenset({"HOH", "WAT", "DOD"})
# Standard modified polymer amino-acid residue codes that appear as HETATM in
# PDB files (e.g. selenomethionine MSE, phosphorylated SEP/TPO/PTR, etc.).
# PoseBusters protein.py treats these as protein atoms (NOT cofactors), so they
# must never be excluded from minimum_distance_to_protein clash checks.
_MODIFIED_AMINO_ACID_RESNAMES = frozenset(
    {
        "MSE", "SEP", "TPO", "PTR", "CSO", "KCX", "MLY", "M3L", "ALY",
        "CME", "OCS", "HYP", "PCA", "CSD", "CSS", "CSX", "LLP", "SMC",
        "TYS", "YCM", "MLZ", "FME", "ACE", "NME",
    }
)


def _receptor_validity_roles(receptor: AllAtomSystem) -> tuple[str, ...]:
    """Map receptor atoms to PoseBusters-aligned validity roles."""
    residues = receptor.residues
    roles: list[str] = []
    for atom in receptor.atoms:
        residue = residues[atom.residue_index]
        resname = str(residue.name).strip().upper()
        if resname in _WATER_RESNAMES:
            roles.append("water")
        elif (
            str(residue.entity_type).strip().lower() == "polymer"
            or resname in _MODIFIED_AMINO_ACID_RESNAMES
        ):
            roles.append("receptor")
        else:
            roles.append("cofactor")
    return tuple(roles)


def _evaluated_sort_key(item: Mapping[str, Any]) -> tuple[int, float, str]:
    """Rank valid poses before invalid poses while preserving scorer order."""
    validity = item.get("validity")
    is_valid = isinstance(validity, Mapping) and validity.get("valid") is True
    return (
        0 if is_valid else 1,
        float(item.get("score", float("inf"))),
        str(item.get("candidate_id", "")),
    )


def _pdb_atom_line(
    record: str,
    serial: int,
    name: str,
    resname: str,
    chain: str,
    resseq: int,
    x: float,
    y: float,
    z: float,
    element: str,
) -> str:
    atom_name = str(name).strip()[:4]
    if len(atom_name) >= 4:
        name_field = atom_name[:4]
    else:
        name_field = f" {atom_name:<3}"
    return (
        f"{record:<6}{serial:>5} {name_field} {str(resname)[:3]:>3} {str(chain or 'A')[:1]}"
        f"{int(resseq):>4}    {x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{0.0:6.2f}"
        f"          {str(element).upper()[:2]:>2}"
    )


def _write_pose_pdb(
    path: Path,
    receptor: AllAtomSystem,
    ligand: AllAtomSystem,
    ranked_poses: Sequence[Mapping[str, Any]],
) -> None:
    receptor_atoms = receptor.atoms
    receptor_residues = receptor.residues
    chain_ids = {chain.index: chain.chain_id for chain in receptor.chains}
    ligand_resseq = max(
        (residue.sequence_number for residue in receptor_residues), default=0
    ) + 1
    lines: list[str] = ["REMARK top-ranked ligand poses in receptor frame"]
    for model_index, pose in enumerate(ranked_poses, start=1):
        rank = int(pose.get("rank", model_index))
        lines.append(f"MODEL     {model_index:>4}")
        lines.append(f"REMARK    RANK {rank} SCORE {pose['score']:.4f}")
        serial = 1
        for atom in receptor_atoms:
            residue = receptor_residues[atom.residue_index]
            x, y, z = (
                float(v) for v in receptor.coordinates_np[0, atom.index]
            )
            lines.append(
                _pdb_atom_line(
                    "ATOM",
                    serial,
                    atom.name,
                    residue.name,
                    chain_ids.get(residue.chain_index, "A"),
                    residue.sequence_number,
                    x,
                    y,
                    z,
                    atom.element,
                )
            )
            serial += 1
        lines.append("TER")
        for index, atom in enumerate(ligand.atoms):
            x, y, z = (float(v) for v in pose["coordinates"][index])
            lines.append(
                _pdb_atom_line(
                    "HETATM",
                    serial,
                    atom.name,
                    "LIG",
                    "L",
                    ligand_resseq,
                    x,
                    y,
                    z,
                    atom.element,
                )
            )
            serial += 1
        lines.extend(["TER", "ENDMDL"])
    lines.append("END")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _sdf_pose_properties(
    item: Mapping[str, Any], *, rank: int
) -> dict[str, str]:
    """Build the frozen eight-tag SDF property table for one ranked pose."""
    score = float(item["score"])
    if not math.isfinite(score):
        raise ValueError("non-finite pose score cannot be exported to SDF")
    validity = item.get("validity")
    valid = bool(
        isinstance(validity, Mapping) and validity.get("valid") is True
    )

    def rescore_value(key: str) -> str:
        if key not in item or item[key] is None:
            return SDF_MISSING_RESCORE_VALUE
        value = float(item[key])
        if not math.isfinite(value):
            raise ValueError(f"non-finite {key} cannot be exported to SDF")
        return repr(value)

    props = {
        "BETELGEUZE_RANK": str(int(rank)),
        "BETELGEUZE_CANDIDATE_ID": str(item.get("candidate_id", "")),
        "BETELGEUZE_SCORE_V2": repr(score),
        "BETELGEUZE_RESCORE_R2": rescore_value("rescore_score"),
        "BETELGEUZE_RESCORE_R35": rescore_value("rescorer_r3_score"),
        "BETELGEUZE_PB_VALID": "true" if valid else "false",
        "BETELGEUZE_ENGINE_VERSION": ENGINE_VERSION,
        "BETELGEUZE_CLAIM_SAFE": "false",
    }
    if all(name in item for name in R4_RESCORER_FIELDS):
        for property_name, field_name in (
            ("BETELGEUZE_POSE_SCORE", "pose_score"),
            ("BETELGEUZE_PREDICTED_PKD", "predicted_pKd"),
            ("BETELGEUZE_VS_RANK_SCORE", "vs_rank_score"),
        ):
            props[property_name] = rescore_value(field_name)
        props["BETELGEUZE_CONFIDENCE_TIER"] = str(
            item["confidence_tier"]
        )
        warning = item["applicability_warning"]
        props["BETELGEUZE_APPLICABILITY_WARNING"] = (
            "" if warning is None else str(warning).replace("\n", " ")
        )
    if item.get("isomer_index") is not None:
        props["BETELGEUZE_ISOMER_INDEX"] = str(int(item["isomer_index"]))
    if item.get("isomer_smiles") is not None:
        props["BETELGEUZE_ISOMER_SMILES"] = str(item["isomer_smiles"])
    return props


def _system_with_pose_coordinates(
    system: AllAtomSystem, coordinates: Any
) -> AllAtomSystem:
    pose_coords = np.asarray(coordinates, dtype=np.float64)
    if pose_coords.ndim == 3 and pose_coords.shape[0] == 1:
        pose_coords = pose_coords[0]
    if pose_coords.ndim != 2 or pose_coords.shape != (system.atom_count, 3):
        raise ValueError(
            f"pose coordinates shape {pose_coords.shape} does not match "
            f"topology atom_count {system.atom_count}"
        )
    if not bool(np.isfinite(pose_coords).all()):
        raise ValueError("pose coordinates must be finite")
    return AllAtomSystem(
        system_id=system.system_id,
        atoms=system.atoms,
        bonds=system.bonds,
        residues=system.residues,
        chains=system.chains,
        coordinates=np.ascontiguousarray(pose_coords, dtype=np.float64)[None, :, :],
        provenance=system.provenance,
        cell=system.cell,
        coordinate_unit=system.coordinate_unit,
        metadata=dict(system.metadata),
        schema_id=system.schema_id,
    )


def _write_multi_system_top_poses_sdf(
    path: Path,
    pose_systems: Sequence[AllAtomSystem],
    ranked_poses: Sequence[Mapping[str, Any]],
) -> tuple[str | None, str | None]:
    """Write ranked poses with per-pose ligand topologies atomically to SDF."""
    if len(pose_systems) != len(ranked_poses) or not ranked_poses:
        return None, "ValueError: pose_systems and ranked_poses must be non-empty and aligned"
    temporary_path: str | None = None
    try:
        records: list[str] = []
        for rank, (ligand_system, item) in enumerate(
            zip(pose_systems, ranked_poses), start=1
        ):
            pose_system = _system_with_pose_coordinates(
                ligand_system, item["coordinates"]
            )
            title = (
                f"Betelgeuze {ENGINE_VERSION} rank {rank} "
                f"{item.get('candidate_id', '')}"
            )
            record_text, _ = sdf_v2000_record_with_properties(
                pose_system,
                model_index=0,
                title=" ".join(title.split())[:80],
                properties=_sdf_pose_properties(item, rank=rank),
            )
            records.append(record_text)
        file_text = "".join(records)
        descriptor, temporary_path = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=str(path.parent),
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(file_text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
        return str(path), None
    except Exception as exc:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return None, f"{type(exc).__name__}: {exc}"


def _write_multi_system_pose_pdb(
    path: Path,
    receptor: AllAtomSystem,
    pose_systems: Sequence[AllAtomSystem],
    ranked_poses: Sequence[Mapping[str, Any]],
) -> None:
    receptor_atoms = receptor.atoms
    receptor_residues = receptor.residues
    chain_ids = {chain.index: chain.chain_id for chain in receptor.chains}
    ligand_resseq = max(
        (residue.sequence_number for residue in receptor_residues), default=0
    ) + 1
    lines: list[str] = ["REMARK top-ranked ligand poses in receptor frame"]
    for model_index, (ligand_system, pose) in enumerate(
        zip(pose_systems, ranked_poses), start=1
    ):
        rank = int(pose.get("rank", model_index))
        isomer_suffix = (
            f" ISOMER {int(pose['isomer_index'])}"
            if pose.get("isomer_index") is not None
            else ""
        )
        lines.append(f"MODEL     {model_index:>4}")
        lines.append(f"REMARK    RANK {rank} SCORE {pose['score']:.4f}{isomer_suffix}")
        serial = 1
        for atom in receptor_atoms:
            residue = receptor_residues[atom.residue_index]
            x, y, z = (
                float(v) for v in receptor.coordinates_np[0, atom.index]
            )
            lines.append(
                _pdb_atom_line(
                    "ATOM",
                    serial,
                    atom.name,
                    residue.name,
                    chain_ids.get(residue.chain_index, "A"),
                    residue.sequence_number,
                    x,
                    y,
                    z,
                    atom.element,
                )
            )
            serial += 1
        lines.append("TER")
        for index, atom in enumerate(ligand_system.atoms):
            x, y, z = (float(v) for v in pose["coordinates"][index])
            lines.append(
                _pdb_atom_line(
                    "HETATM",
                    serial,
                    atom.name,
                    "LIG",
                    "L",
                    ligand_resseq,
                    x,
                    y,
                    z,
                    atom.element,
                )
            )
            serial += 1
        lines.extend(["TER", "ENDMDL"])
    lines.append("END")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_isomer_summary_csv(
    path: Path,
    isomer_rows: Sequence[Mapping[str, Any]],
) -> str:
    fieldnames = (
        "isomer_index",
        "isomer_smiles",
        "status",
        "formal_charge",
        "best_rank",
        "best_score",
        "best_rescore_r2",
        "best_rescore_r35",
        "best_ranking_score",
        "best_rescorer_r4_pose_score",
        "best_rescorer_r4_predicted_pKd",
        "best_rescorer_r4_vs_rank_score",
        "best_rescorer_r4_confidence_tier",
        "best_rescorer_r4_applicability_warning",
        "best_pose_score",
        "best_predicted_pKd",
        "best_vs_rank_score",
        "best_confidence_tier",
        "best_applicability_warning",
        "valid_pose_count",
        "pose_count",
        "best_pb_valid",
        "claim_safe",
    )
    temporary_path: str | None = None
    try:
        descriptor, temporary_path = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=str(path.parent),
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in isomer_rows:
                writer.writerow(
                    {
                        "isomer_index": int(row["isomer_index"]),
                        "isomer_smiles": str(row.get("isomer_smiles") or ""),
                        "status": str(row.get("status") or "failed"),
                        "formal_charge": (
                            ""
                            if row.get("formal_charge") is None
                            else str(int(row["formal_charge"]))
                        ),
                        "best_rank": (
                            ""
                            if row.get("best_rank") is None
                            else str(int(row["best_rank"]))
                        ),
                        "best_score": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_score") is None
                            else repr(float(row["best_score"]))
                        ),
                        "best_rescore_r2": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_rescore_r2") is None
                            else repr(float(row["best_rescore_r2"]))
                        ),
                        "best_rescore_r35": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_rescore_r35") is None
                            else repr(float(row["best_rescore_r35"]))
                        ),
                        "best_ranking_score": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_ranking_score") is None
                            else repr(float(row["best_ranking_score"]))
                        ),
                        "best_rescorer_r4_pose_score": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_rescorer_r4_pose_score") is None
                            else repr(
                                float(row["best_rescorer_r4_pose_score"])
                            )
                        ),
                        "best_rescorer_r4_predicted_pKd": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_rescorer_r4_predicted_pKd") is None
                            else repr(
                                float(row["best_rescorer_r4_predicted_pKd"])
                            )
                        ),
                        "best_rescorer_r4_vs_rank_score": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_rescorer_r4_vs_rank_score") is None
                            else repr(
                                float(row["best_rescorer_r4_vs_rank_score"])
                            )
                        ),
                        "best_rescorer_r4_confidence_tier": str(
                            row.get("best_rescorer_r4_confidence_tier") or ""
                        ),
                        "best_rescorer_r4_applicability_warning": str(
                            row.get("best_rescorer_r4_applicability_warning")
                            or ""
                        ),
                        "best_pose_score": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_pose_score") is None
                            else repr(float(row["best_pose_score"]))
                        ),
                        "best_predicted_pKd": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_predicted_pKd") is None
                            else repr(float(row["best_predicted_pKd"]))
                        ),
                        "best_vs_rank_score": (
                            SDF_MISSING_RESCORE_VALUE
                            if row.get("best_vs_rank_score") is None
                            else repr(float(row["best_vs_rank_score"]))
                        ),
                        "best_confidence_tier": str(
                            row.get("best_confidence_tier") or ""
                        ),
                        "best_applicability_warning": str(
                            row.get("best_applicability_warning") or ""
                        ),
                        "valid_pose_count": int(row.get("valid_pose_count", 0)),
                        "pose_count": int(row.get("pose_count", 0)),
                        "best_pb_valid": (
                            "true" if row.get("best_pb_valid") is True else "false"
                        ),
                        "claim_safe": "false",
                    }
                )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
        return str(path)
    finally:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass


def _pose_ranking_score(item: Mapping[str, Any]) -> float:
    for key in ("rescorer_r3_score", "rescore_score", "score"):
        value = item.get(key)
        if value is not None:
            number = float(value)
            if math.isfinite(number):
                return number
    return float("inf")


def _stereoisomer_sort_key(item: Mapping[str, Any]) -> tuple[int, float, int, str]:
    validity = item.get("validity")
    is_valid = isinstance(validity, Mapping) and validity.get("valid") is True
    return (
        0 if is_valid else 1,
        _pose_ranking_score(item),
        int(item.get("isomer_index", 0)),
        str(item.get("candidate_id", "")),
    )


_APP_PIPELINE_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_APP_PIPELINE",
    "BETELGEUZE_DISABLE_RUST_APP",
    "BETELGEUZE_DISABLE_RUST",
)


def _rust_app_pipeline_module(*function_names: str) -> Any | None:
    for env_name in _APP_PIPELINE_ENV_VARS:
        value = str(os.environ.get(env_name, "")).strip().lower()
        if value in {"1", "true", "yes", "on"}:
            return None
    try:
        package = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    module = getattr(package, "betelgeuze_engine_v2_native", package)
    for candidate in (module, package):
        if all(
            callable(getattr(candidate, name, None))
            for name in function_names
        ):
            return candidate
    return None


def _sort_poses_native(
    items: list[dict[str, Any]],
    *,
    score_key: str | None = None,
    stereoisomer: bool = False,
) -> None:
    if len(items) < 2:
        return
    native = _rust_app_pipeline_module(
        "app_rank_stereoisomer"
        if stereoisomer
        else "app_rank_evaluated"
    )
    if native is not None:
        try:
            valid_flags = np.asarray(
                [
                    1
                    if (
                        isinstance(item.get("validity"), Mapping)
                        and item.get("validity", {}).get("valid") is True
                    )
                    else 0
                    for item in items
                ],
                dtype=np.uint8,
            )
            candidate_ids = [
                str(item.get("candidate_id", "")) for item in items
            ]
            if stereoisomer:
                ranking_scores = np.asarray(
                    [_pose_ranking_score(item) for item in items],
                    dtype=np.float64,
                )
                isomer_indices = np.asarray(
                    [int(item.get("isomer_index", 0)) for item in items],
                    dtype=np.int64,
                )
                order = native.app_rank_stereoisomer(
                    valid_flags,
                    ranking_scores,
                    isomer_indices,
                    candidate_ids,
                )
            else:
                key = "score" if score_key is None else score_key
                scores = np.asarray(
                    [float(item.get(key, float("inf"))) for item in items],
                    dtype=np.float64,
                )
                if bool(np.isnan(scores).any()):
                    raise ValueError("NaN score")
                order = native.app_rank_evaluated(
                    valid_flags, scores, candidate_ids
                )
            order_list = [int(value) for value in np.asarray(order).tolist()]
            if sorted(order_list) != list(range(len(items))):
                raise ValueError("rank permutation invalid")
            items[:] = [items[index] for index in order_list]
            return
        except Exception:
            pass
    if stereoisomer:
        items.sort(key=_stereoisomer_sort_key)
    elif score_key is None:
        items.sort(key=_evaluated_sort_key)
    else:
        items.sort(
            key=lambda item: (
                0
                if (
                    isinstance(item.get("validity"), Mapping)
                    and item.get("validity", {}).get("valid") is True
                )
                else 1,
                float(item.get(score_key, float("inf"))),
                str(item.get("candidate_id", "")),
            )
        )


def _native_dedup_rmsd_filter(
    heavy_coordinates: Any,
    threshold: float,
    max_count: int,
) -> list[int] | None:
    native = _rust_app_pipeline_module(
        "app_pairwise_rmsd_centroid_filter"
    )
    if native is None:
        return None
    try:
        result = native.app_pairwise_rmsd_centroid_filter(
            np.asarray(heavy_coordinates, dtype=np.float64),
            float(threshold),
            float("inf"),
            int(max_count),
        )
        return [int(value) for value in np.asarray(result).tolist()]
    except Exception:
        return None


def _combined_rescore_scores(
    items: Sequence[Mapping[str, Any]],
    delta_scores: Any,
) -> np.ndarray | None:
    native = _rust_app_pipeline_module("app_combine_scores")
    if native is None:
        return None
    try:
        base_scores = np.asarray(
            [float(item["score"]) for item in items],
            dtype=np.float64,
        )
        deltas = np.asarray(delta_scores, dtype=np.float64)
        if deltas.shape != base_scores.shape:
            return None
        return np.asarray(
            native.app_combine_scores(base_scores, deltas),
            dtype=np.float64,
        )
    except Exception:
        return None


def _write_top_poses_sdf(
    path: Path,
    ligand: AllAtomSystem,
    ranked_poses: Sequence[Mapping[str, Any]],
) -> tuple[str | None, str | None]:
    """Write ranked poses to one multi-record SDF, fail-closed on any error."""
    try:
        coordinates = [
            np.asarray(item["coordinates"], dtype=np.float64)
            for item in ranked_poses
        ]
        properties = [
            _sdf_pose_properties(item, rank=rank)
            for rank, item in enumerate(ranked_poses, start=1)
        ]
        titles = []
        for rank, item in enumerate(ranked_poses, start=1):
            title = (
                f"Betelgeuze {ENGINE_VERSION} rank {rank} "
                f"{item.get('candidate_id', '')}"
            )
            titles.append(" ".join(title.split())[:80])
        write_multi_pose_sdf(
            path,
            ligand,
            coordinates,
            titles=titles,
            properties=properties,
        )
        return str(path), None
    except Exception as exc:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return None, f"{type(exc).__name__}: {exc}"


def _objective_value(objective: Any, coordinates: torch.Tensor) -> float:
    _ensure_legacy_loaded()
    sample = objective(coordinates.detach().clone())
    value = float(sample.value)
    if not math.isfinite(value):
        raise ValueError("refinement objective produced a non-finite value")
    return value


def _run_p0_refinement_stage(
    base_coordinates: torch.Tensor,
    rotors: Sequence[Any],
    objective: Any,
    config: P0RefinementConfig,
    *,
    objective_label: str,
) -> tuple[torch.Tensor, dict[str, Any]]:
    """Run one bounded P0 stage and recover best evaluated coordinates.

    Engine v2's ``p0_refinement`` is fail-closed and returns the exact starting
    coordinates whenever it does not reach ``gradient_norm <=
    gradient_tolerance`` (status != ``converged``).  Near severe clashes that
    tolerance is practically unreachable within the iteration budget.  The
    objective wrapper used here is monotone in the same values P0 evaluates,
    so if P0 rolls back after accepting steps we may use the lowest finite
    objective coordinate set actually evaluated by the objective, and record
    that explicitly in metadata.  Hard-core final ranking is still done by
    the real ``ChemistryPoseScorerV1`` and greedy-guarded by the pipeline.
    """
    _ensure_legacy_loaded()

    coordinates = (
        base_coordinates.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    tracker = BestEvaluatedTracker(objective)
    model = P0RigidTorsionModel(
        base_coordinates=coordinates,
        rotors=tuple(rotors),
        rotation_pivot=coordinates.mean(dim=0),
    )
    result = minimize_rigid_torsion(model, tracker, config)
    if result.initial_objective is None or result.final_objective is None:
        raise ValueError(
            f"P0 refinement {objective_label} failed at initial evaluation: "
            f"{result.status}"
        )
    initial_objective = float(result.initial_objective)
    final_objective = float(result.final_objective)
    fallback_used = False
    if result.status == "converged":
        final_coordinates = (
            result.coordinates.detach()
            .to(dtype=torch.float64, device="cpu")
            .clone()
        )
        coordinates_source = "p0_converged_result"
    elif (
        tracker.best_coordinates is not None
        and tracker.best_value is not None
        and tracker.best_value < initial_objective - 1.0e-12
    ):
        final_coordinates = (
            tracker.best_coordinates.detach()
            .to(dtype=torch.float64, device="cpu")
            .clone()
        )
        final_objective = float(tracker.best_value)
        fallback_used = True
        coordinates_source = "best_evaluated_objective_tracker_after_p0_rollback"
    else:
        final_coordinates = (
            result.coordinates.detach()
            .to(dtype=torch.float64, device="cpu")
            .clone()
        )
        coordinates_source = "p0_rollback_start_coordinates"
    if not bool(torch.isfinite(final_coordinates).all().item()):
        raise ValueError(f"P0 refinement {objective_label} produced non-finite coordinates")
    info = {
        "objective": objective_label,
        "status": result.status,
        "termination_reason": result.termination_reason,
        "converged": bool(result.converged),
        "initial_objective": initial_objective,
        "final_objective": final_objective,
        "initial_gradient_norm": (
            None
            if result.initial_gradient_norm is None
            else float(result.initial_gradient_norm)
        ),
        "final_gradient_norm": (
            None
            if result.final_gradient_norm is None
            else float(result.final_gradient_norm)
        ),
        "accepted_iterations": int(result.accepted_iterations),
        "objective_evaluation_count": int(result.objective_evaluation_count),
        "rollback_applied": bool(result.rollback_applied),
        "best_evaluated_objective": (
            None if tracker.best_value is None else float(tracker.best_value)
        ),
        "best_evaluated_fallback_used": bool(fallback_used),
        "best_evaluated_evaluation_count": int(tracker.evaluation_count),
        "coordinates_source": coordinates_source,
        "scientific_blockers": list(result.scientific_blockers),
        "max_iterations": int(config.max_iterations),
        "max_evaluations": int(config.max_evaluations),
        "gradient_tolerance": float(config.gradient_tolerance),
    }
    return final_coordinates, info


def _failed_stage_info(objective_label: str, exc: Exception) -> dict[str, Any]:
    return {
        "objective": objective_label,
        "status": "failed",
        "termination_reason": "stage_exception",
        "error": f"{type(exc).__name__}: {exc}",
        "converged": False,
        "initial_objective": None,
        "final_objective": None,
        "initial_gradient_norm": None,
        "final_gradient_norm": None,
        "accepted_iterations": 0,
        "objective_evaluation_count": 0,
        "rollback_applied": False,
        "best_evaluated_objective": None,
        "best_evaluated_fallback_used": False,
        "best_evaluated_evaluation_count": 0,
        "coordinates_source": "pre_refinement_stage_failure",
        "scientific_blockers": [],
    }


def _refine_candidate_two_stage(
    candidate_coordinates: torch.Tensor,
    rotors: Sequence[Any],
    soft_objective: Any,
    hard_objective: Any,
    soft_config: P0RefinementConfig,
    hard_config: P0RefinementConfig,
) -> tuple[torch.Tensor, dict[str, Any]]:
    """Run soft-core then hard-core P0 refinement for one candidate."""
    _ensure_legacy_loaded()

    original = (
        candidate_coordinates.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    hard_initial_objective = _objective_value(hard_objective, original)
    soft_objective_label = (
        "docking_search.build_soft_core_chemistry_objective"
    )
    hard_objective_label = "docking_scoring.build_chemistry_objective"
    try:
        soft_coordinates, soft_info = _run_p0_refinement_stage(
            original,
            rotors,
            soft_objective,
            soft_config,
            objective_label=soft_objective_label,
        )
    except Exception as exc:  # stage-local failure recorded; hard stage from start
        soft_info = _failed_stage_info(soft_objective_label, exc)
        soft_coordinates = original.clone()
    hard_coordinates, hard_info = _run_p0_refinement_stage(
        soft_coordinates,
        rotors,
        hard_objective,
        hard_config,
        objective_label=hard_objective_label,
    )
    stages = {"soft_core": soft_info, "hard_core": hard_info}
    accepted_iterations = int(soft_info.get("accepted_iterations", 0)) + int(
        hard_info.get("accepted_iterations", 0)
    )
    evaluation_count = int(
        soft_info.get("objective_evaluation_count", 0)
    ) + int(hard_info.get("objective_evaluation_count", 0))
    rollback_applied = bool(soft_info.get("rollback_applied")) or bool(
        hard_info.get("rollback_applied")
    )
    best_fallback_used = bool(
        soft_info.get("best_evaluated_fallback_used")
    ) or bool(hard_info.get("best_evaluated_fallback_used"))
    refinement_info: dict[str, Any] = {
        "status": hard_info["status"],
        "termination_reason": hard_info["termination_reason"],
        "converged": bool(hard_info["converged"]),
        "initial_objective": hard_initial_objective,
        "final_objective": float(hard_info["final_objective"]),
        "accepted_iterations": accepted_iterations,
        "objective_evaluation_count": evaluation_count,
        "rollback_applied": rollback_applied,
        "scientific_blockers": list(hard_info.get("scientific_blockers", [])),
        "rotor_count": len(rotors),
        "stages": stages,
        "attempted_final_objective": float(hard_info["final_objective"]),
        "best_evaluated_fallback_used": best_fallback_used,
        "p0_rollback_recovered_by_best_evaluated": best_fallback_used,
        "coordinates_source": hard_info.get("coordinates_source"),
        "rejected_by_greedy_guard": False,
    }
    for prefix, stage_info in (("soft_core", soft_info), ("hard_core", hard_info)):
        for key in (
            "status",
            "termination_reason",
            "converged",
            "initial_objective",
            "final_objective",
            "accepted_iterations",
            "objective_evaluation_count",
            "rollback_applied",
            "best_evaluated_objective",
            "best_evaluated_fallback_used",
            "coordinates_source",
        ):
            refinement_info[f"{prefix}_{key}"] = stage_info.get(key)
    return hard_coordinates, refinement_info


def _failed_result(
    out_dir: Path,
    run_id: str,
    started: float,
    inputs_sha256: Mapping[str, str | None],
    error: str,
    *,
    error_code: str | None = None,
) -> dict[str, Any]:
    elapsed = time.perf_counter() - started
    summary: dict[str, Any] = {
        "run_id": run_id,
        "status": "failed",
        "claim_safe": False,
        "claim_safe_reason": CLAIM_SAFE_REASON,
        "error": error,
        "elapsed_sec": elapsed,
        "ranking": [],
        "counts": {},
        "outputs": {"summary": "summary.json"},
    }
    if error_code is not None:
        summary["error_code"] = str(error_code)
    outputs: dict[str, str] = {}
    try:
        _write_json(out_dir / "summary.json", summary)
        outputs["summary"] = "summary.json"
    except Exception as exc:  # pragma: no cover - filesystem failure path
        error = f"{error}; summary write failed: {type(exc).__name__}: {exc}"
    receipt = {
        "run_id": run_id,
        "status": "failed",
        "inputs_sha256": dict(inputs_sha256),
        "outputs": outputs,
        "elapsed_sec": time.perf_counter() - started,
        "error": error,
    }
    try:
        _write_json(out_dir / "receipt.json", receipt)
    except Exception as exc:  # pragma: no cover - filesystem failure path
        return {
            **summary,
            "status": "failed",
            "error": f"{error}; receipt write failed: {type(exc).__name__}: {exc}",
            "receipt_path": None,
            "top_poses_sdf_path": None,
        }
    return {
        **summary,
        "status": "failed",
        "error": error,
        "summary_path": str(out_dir / "summary.json"),
        "receipt_path": str(out_dir / "receipt.json"),
        "top_poses_sdf_path": None,
    }


_CONFORMER_COORDINATE_KEYS = (
    "conformer_coordinates",
    "coordinates",
    "selected_conformers",
    "conformers",
    "ligand_conformers",
    "selected_coordinates",
)


def _normalize_conformer_tensor(
    value: Any,
    *,
    atom_count: int,
    label: str,
) -> torch.Tensor:
    _ensure_legacy_loaded()
    if isinstance(value, torch.Tensor):
        tensor = (
            value.detach()
            .to(dtype=torch.float64, device="cpu")
            .clone()
            .contiguous()
        )
    else:
        tensor = (
            torch.as_tensor(value, dtype=torch.float64, device="cpu")
            .detach()
            .clone()
            .contiguous()
        )
    if tuple(tensor.shape) != (atom_count, 3):
        raise ValueError(
            f"{label} must have shape ({atom_count},3), got {tuple(tensor.shape)}"
        )
    if not bool(torch.isfinite(tensor).all().item()):
        raise ValueError(f"{label} must be finite")
    return tensor


def _extract_conformer_coordinate_list(
    value: Any,
    *,
    atom_count: int,
) -> list[Any]:
    _ensure_legacy_loaded()
    if value is None:
        return []
    if isinstance(value, torch.Tensor):
        tensor = value.detach().to(dtype=torch.float64, device="cpu")
        if tensor.ndim == 2 and tuple(tensor.shape) == (atom_count, 3):
            return [tensor.clone().contiguous()]
        if tensor.ndim == 3 and tuple(tensor.shape[1:]) == (atom_count, 3):
            return [
                tensor[index].clone().contiguous()
                for index in range(int(tensor.shape[0]))
            ]
    else:
        try:
            tensor = torch.as_tensor(value, dtype=torch.float64, device="cpu")
        except Exception:
            tensor = None
        if tensor is not None:
            if tensor.ndim == 2 and tuple(tensor.shape) == (atom_count, 3):
                return [tensor.detach().clone().contiguous()]
            if tensor.ndim == 3 and tuple(tensor.shape[1:]) == (atom_count, 3):
                return [
                    tensor[index].detach().clone().contiguous()
                    for index in range(int(tensor.shape[0]))
                ]
    if isinstance(value, Mapping):
        for key in _CONFORMER_COORDINATE_KEYS:
            if value.get(key) is not None:
                return _extract_conformer_coordinate_list(
                    value[key], atom_count=atom_count
                )
        extracted: list[Any] = []
        for item in value.values():
            if isinstance(item, Mapping) and any(
                item.get(key) is not None
                for key in _CONFORMER_COORDINATE_KEYS
            ):
                extracted.extend(
                    _extract_conformer_coordinate_list(
                        item, atom_count=atom_count
                    )
                )
        return extracted
    if isinstance(value, (list, tuple)):
        extracted = []
        for item in value:
            if isinstance(item, Mapping):
                raw_item = None
                for key in _CONFORMER_COORDINATE_KEYS:
                    if item.get(key) is not None:
                        raw_item = item[key]
                        break
                if raw_item is None:
                    continue
            elif hasattr(item, "coordinates"):
                raw_item = getattr(item, "coordinates")
            else:
                raw_item = item
            extracted.extend(
                _extract_conformer_coordinate_list(
                    raw_item, atom_count=atom_count
                )
            )
        return extracted
    raw_coordinates = getattr(value, "coordinates", None)
    if raw_coordinates is not None:
        return _extract_conformer_coordinate_list(
            raw_coordinates, atom_count=atom_count
        )
    return []


def _extract_conformer_metadata(raw: Any) -> dict[str, Any]:
    metadata: dict[str, Any] = {}

    def merge_mapping(source: Mapping[str, Any]) -> None:
        for key, value in source.items():
            if str(key) in _CONFORMER_COORDINATE_KEYS:
                continue
            if isinstance(value, Mapping):
                metadata.setdefault(str(key), dict(value))
            elif isinstance(
                value, (str, int, float, bool, list, tuple, type(None))
            ):
                metadata.setdefault(str(key), value)

    if isinstance(raw, Mapping):
        nested = raw.get("metadata") or raw.get("summary")
        if isinstance(nested, Mapping):
            merge_mapping(nested)
        merge_mapping(raw)
    else:
        nested = getattr(raw, "metadata", None)
        if isinstance(nested, Mapping):
            merge_mapping(nested)
        to_dict = getattr(raw, "to_dict", None)
        if callable(to_dict):
            try:
                projected = to_dict()
            except Exception:
                projected = None
            if isinstance(projected, Mapping):
                merge_mapping(projected)
    return metadata


def _generate_pipeline_conformers(
    ligand: AllAtomSystem,
    ligand_coordinates: torch.Tensor,
    *,
    max_conformers: int,
    seed: int,
) -> tuple[list[torch.Tensor], dict[str, Any]]:
    """Call C1's optional RDKit conformer generator with explicit fallback."""
    _ensure_legacy_loaded()

    base = (
        ligand_coordinates.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    summary: dict[str, Any] = {
        "requested": int(max_conformers),
        "selected": 1,
        "method": "single_input_conformer_fallback",
        "rdkit_used": False,
        "fallback_reason": "",
        "available": False,
        "used": False,
        "input_conformer_preserved": True,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    try:
        module = importlib.import_module("betelgeuze_app.docking_conformers")
        generator = getattr(module, "generate_ligand_conformers", None)
        if not callable(generator):
            raise AttributeError(
                "betelgeuze_app.docking_conformers lacks callable "
                "generate_ligand_conformers"
            )
    except Exception as exc:
        summary["fallback_reason"] = f"{type(exc).__name__}: {exc}"
        return [base], summary
    summary["available"] = True
    summary["generator"] = (
        "betelgeuze_app.docking_conformers.generate_ligand_conformers"
    )
    try:
        raw = generator(
            ligand,
            max_conformers=int(max_conformers),
            seed=int(seed),
            rmsd_threshold=DEFAULT_CONFORMER_RMSD_THRESHOLD,
        )
        if (
            isinstance(raw, tuple)
            and len(raw) == 2
            and isinstance(raw[1], Mapping)
        ):
            raw_coordinates, raw_metadata = raw
        elif (
            isinstance(raw, list)
            and len(raw) == 2
            and isinstance(raw[1], Mapping)
        ):
            raw_coordinates, raw_metadata = raw
        elif isinstance(raw, Mapping):
            raw_coordinates = raw
            raw_metadata = raw
        else:
            raw_coordinates = raw
            raw_metadata = raw
        extracted = _extract_conformer_coordinate_list(
            raw_coordinates, atom_count=ligand.atom_count
        )
        if not extracted:
            raise ValueError("conformer generator returned no conformers")
        conformers = [
            _normalize_conformer_tensor(
                item,
                atom_count=ligand.atom_count,
                label=f"conformer[{index}]",
            )
            for index, item in enumerate(extracted)
        ]
        # C1 guarantees exact input conformer #0; enforce the invariant so an
        # alternative/stub implementation cannot drop or replace the input.
        if not torch.equal(conformers[0], base):
            conformers = [base] + [
                item for item in conformers if not torch.equal(item, base)
            ]
            summary["input_conformer_prepended"] = True
        conformers = conformers[: int(max_conformers)]
        metadata = _extract_conformer_metadata(raw_metadata)
        summary.update(metadata)
        summary.update(
            {
                "requested": int(max_conformers),
                "selected": int(len(conformers)),
                "method": str(
                    metadata.get("method", "c1_conformer_generation")
                ),
                "rdkit_used": bool(metadata.get("rdkit_used", False)),
                "fallback_reason": str(
                    metadata.get("fallback_reason", "") or ""
                ),
                "available": True,
                "used": True,
                "input_conformer_preserved": bool(
                    torch.equal(conformers[0], base)
                ),
                "scientifically_validated": False,
                "claim_safe": False,
            }
        )
        return conformers, summary
    except Exception as exc:
        summary.update(
            {
                "selected": 1,
                "method": "single_input_conformer_fallback",
                "rdkit_used": False,
                "fallback_reason": f"{type(exc).__name__}: {exc}",
                "available": True,
                "used": False,
                "input_conformer_preserved": True,
            }
        )
        return [base], summary


def _callable_accepts_keyword(function: Any, keyword: str) -> bool:
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return False
    if keyword in signature.parameters:
        return True
    return any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values()
    )


def _resolve_coordinate_backend(
    scorer_version: str,
    search_engine: str | None,
    scorer_v2_config: Any | None,
) -> str:
    if scorer_version != "v2":
        return "torch"
    config_cls = _scorer_v2_config_class()
    cfg = (
        scorer_v2_config
        if isinstance(scorer_v2_config, config_cls)
        else config_cls()
    )
    want_ils = search_engine == "ils" or (
        search_engine is None
        and cfg.hbond_mode == "nondirectional"
        and cfg.w_elec == 0.0
    )
    return "numpy" if want_ils else "torch"


def _native_binding_supports_guided_seeds(function: Any) -> bool:
    try:
        parameters = inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False
    for parameter in parameters.values():
        if parameter.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if parameter.name == "guided_seeds" and parameter.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            return True
    return False


def _derive_isomer_smiles_from_sdf(sdf_path: Path) -> str:
    try:
        from rdkit import Chem

        mol = Chem.MolFromMolFile(str(sdf_path), removeHs=True, sanitize=True)
        if mol is not None and mol.GetNumAtoms() > 0:
            Chem.AssignStereochemistryFrom3D(mol)
            return Chem.MolToSmiles(mol, isomericSmiles=True, canonical=True)
    except Exception:
        pass
    return ""


def _run_stereoisomer_docking_pipeline(
    receptor_file: Path,
    ligand_file: Path | None,
    out_path: Path,
    *,
    run_id: str,
    started: float,
    inputs_sha256: dict[str, str | None],
    pocket: Mapping[str, Any] | str | Path | None,
    top_k: int,
    refine: bool,
    max_conformers: int,
    scorer_version: str,
    scorer_v2_config: Any | None,
    search_engine: str | None,
    ils_exhaustiveness: int,
    ils_mc_steps: int,
    ils_n_polish: int,
    ils_thread_count: int | None,
    ils_grid_spacing: float,
    rescorer_r2_enabled: bool,
    rescorer_r2_model: Any | None,
    rescorer_r3_model: Any | None,
    rescorer_model: str | None,
    receptor_cleaning: str | bool | None,
    receptor_altloc_policy: str | None,
    receptor_connectivity_policy: str | None,
    guided_seeds: bool,
    post_relax: bool,
    max_stereoisomers: int,
    ligand_smiles: str | None,
    prepare_ph: float,
    protonation_policy: str,
    prepared_isomers: Sequence[Mapping[str, Any]] | None,
    grid_precision: str = DEFAULT_GRID_PRECISION,
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
    search_backend: str = DEFAULT_SEARCH_BACKEND,
    receptor_grid_cache: Any | None = None,
    flex_residues: Sequence[str] | None = None,
) -> dict[str, Any]:
    if (
        not isinstance(max_stereoisomers, int)
        or isinstance(max_stereoisomers, bool)
        or not (1 <= max_stereoisomers <= MAX_PIPELINE_STEREOISOMERS)
    ):
        raise ValueError(
            f"max_stereoisomers must be an integer between 1 and {MAX_PIPELINE_STEREOISOMERS}"
        )

    isomers_work_dir = out_path / "_isomers"
    isomers_work_dir.mkdir(parents=True, exist_ok=True)
    resolved_isomers: list[dict[str, Any]] = []
    enumeration_metadata: dict[str, Any] | None = None

    if prepared_isomers is not None:
        raw_list = list(prepared_isomers)
        if not raw_list:
            raise ValueError("prepared_isomers must contain at least one isomer")
        if len(raw_list) > max_stereoisomers:
            return _failed_result(
                out_path,
                run_id,
                started,
                inputs_sha256,
                (
                    f"stereoisomer count ({len(raw_list)}) exceeds "
                    f"max_stereoisomers ({max_stereoisomers})"
                ),
                error_code="stereoisomer_limit_exceeded",
            )
        for fallback_idx, entry in enumerate(raw_list):
            iso_idx = int(entry.get("isomer_index", fallback_idx))
            iso_smiles = str(
                entry.get("isomer_smiles")
                or entry.get("prepared_smiles")
                or ""
            )
            sdf_path_raw = entry.get("sdf_path")
            if sdf_path_raw is not None and Path(sdf_path_raw).is_file():
                iso_sdf_path = Path(sdf_path_raw)
            else:
                sdf_text = entry.get("sdf_text")
                if not isinstance(sdf_text, str) or not sdf_text.strip():
                    raise ValueError(
                        f"prepared_isomers[{fallback_idx}] missing sdf_path and sdf_text"
                    )
                iso_sdf_path = isomers_work_dir / f"isomer_{iso_idx:03d}.sdf"
                iso_sdf_path.write_text(sdf_text, encoding="utf-8")
            if not iso_smiles:
                iso_smiles = _derive_isomer_smiles_from_sdf(iso_sdf_path)
            resolved_isomers.append(
                {
                    "isomer_index": iso_idx,
                    "isomer_smiles": iso_smiles,
                    "sdf_path": iso_sdf_path,
                    "formal_charge": entry.get("formal_charge"),
                }
            )
    elif ligand_smiles is not None and str(ligand_smiles).strip():
        from betelgeuze_engine_v2.io.smiles_prep import (
            enumerate_smiles_stereoisomers,
        )

        enum_result = enumerate_smiles_stereoisomers(
            str(ligand_smiles).strip(),
            ph=float(prepare_ph),
            protonation_policy=str(protonation_policy),
            max_stereoisomers=int(max_stereoisomers),
        )
        if enum_result.get("status") != "ok":
            return _failed_result(
                out_path,
                run_id,
                started,
                inputs_sha256,
                str(enum_result.get("error") or "stereoisomer enumeration failed"),
                error_code=str(
                    enum_result.get("error_code") or "smiles_prep_failed"
                ),
            )
        enumeration_metadata = {
            key: value
            for key, value in enum_result.items()
            if key not in {"sdf_text", "isomers"}
        }
        for entry in enum_result.get("isomers", []):
            iso_idx = int(entry["isomer_index"])
            iso_sdf_path = isomers_work_dir / f"isomer_{iso_idx:03d}.sdf"
            iso_sdf_path.write_text(str(entry["sdf_text"]), encoding="utf-8")
            resolved_isomers.append(
                {
                    "isomer_index": iso_idx,
                    "isomer_smiles": str(entry["isomer_smiles"]),
                    "sdf_path": iso_sdf_path,
                    "formal_charge": entry.get("formal_charge"),
                }
            )
        prepared_primary = out_path / "prepared_ligand.sdf"
        if resolved_isomers and not prepared_primary.exists():
            prepared_primary.write_bytes(resolved_isomers[0]["sdf_path"].read_bytes())
        if inputs_sha256.get("ligand") is None and resolved_isomers:
            inputs_sha256["ligand"] = _sha256_file(resolved_isomers[0]["sdf_path"])
    elif ligand_file is not None:
        manifest_path = ligand_file.parent / "isomers_manifest.json"
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(manifest, list) and manifest:
                if len(manifest) > max_stereoisomers:
                    return _failed_result(
                        out_path,
                        run_id,
                        started,
                        inputs_sha256,
                        (
                            f"stereoisomer count ({len(manifest)}) exceeds "
                            f"max_stereoisomers ({max_stereoisomers})"
                        ),
                        error_code="stereoisomer_limit_exceeded",
                    )
                for fallback_idx, entry in enumerate(manifest):
                    iso_idx = int(entry.get("isomer_index", fallback_idx))
                    sdf_name = str(entry.get("sdf_filename") or "")
                    iso_sdf_path = ligand_file.parent / sdf_name
                    resolved_isomers.append(
                        {
                            "isomer_index": iso_idx,
                            "isomer_smiles": str(entry.get("isomer_smiles") or ""),
                            "sdf_path": iso_sdf_path,
                            "formal_charge": entry.get("formal_charge"),
                        }
                    )
        if not resolved_isomers:
            resolved_isomers.append(
                {
                    "isomer_index": 0,
                    "isomer_smiles": _derive_isomer_smiles_from_sdf(ligand_file),
                    "sdf_path": ligand_file,
                    "formal_charge": None,
                }
            )
    else:
        raise ValueError("ligand_path, ligand_smiles, or prepared_isomers is required")

    resolved_isomers.sort(key=lambda item: int(item["isomer_index"]))
    backend = _resolve_coordinate_backend(
        scorer_version, search_engine, scorer_v2_config
    )
    (
        receptor_cleaning_mode,
        resolved_altloc_policy,
        resolved_connectivity_policy,
    ) = _resolve_receptor_cleaning(
        receptor_cleaning,
        receptor_altloc_policy,
        receptor_connectivity_policy,
    )
    receptor_original = _load_structure(
        receptor_file,
        "receptor",
        backend="numpy",
        altloc_policy=resolved_altloc_policy,
        connectivity_policy=resolved_connectivity_policy,
    )

    # Derive one shared pocket box so every stereoisomer is docked and scored
    # in the exact same pocket frame.
    if pocket is None:
        first_ligand = _load_structure(
            resolved_isomers[0]["sdf_path"], "ligand", backend="numpy"
        )
        shared_pocket_def = _parse_pocket(
            None,
            first_ligand.coordinates_np[0],
            [atom.element for atom in first_ligand.atoms],
        )
        pocket_for_runs: Mapping[str, Any] = {
            "center": list(shared_pocket_def["center"]),
            "size": list(shared_pocket_def["size"]),
        }
    else:
        first_ligand = _load_structure(
            resolved_isomers[0]["sdf_path"], "ligand", backend="numpy"
        )
        shared_pocket_def = _parse_pocket(
            pocket,
            first_ligand.coordinates_np[0],
            [atom.element for atom in first_ligand.atoms],
        )
        pocket_for_runs = {
            "center": list(shared_pocket_def["center"]),
            "size": list(shared_pocket_def["size"]),
        }

    isomer_runs: list[dict[str, Any]] = []
    all_candidates: list[dict[str, Any]] = []
    isomer_systems: dict[int, AllAtomSystem] = {}
    first_ok_summary: dict[str, Any] | None = None
    grid_cache_hits_total = 0
    grid_cache_misses_total = 0
    resolved_grid_precision = str(grid_precision)
    effective_metal_coordination = bool(metal_coordination)
    effective_keep_binding_waters = bool(keep_binding_waters)

    for iso in resolved_isomers:
        iso_idx = int(iso["isomer_index"])
        iso_smiles = str(iso["isomer_smiles"])
        iso_sdf_path = Path(iso["sdf_path"])
        iso_out_dir = isomers_work_dir / f"run_{iso_idx:03d}"
        iso_system = _load_structure(iso_sdf_path, "ligand", backend="numpy")
        isomer_systems[iso_idx] = iso_system
        formal_charge = iso.get("formal_charge")
        if formal_charge is None:
            formal_charge = int(sum(int(atom.formal_charge) for atom in iso_system.atoms))

        iso_result = run_docking_pipeline(
            receptor_path=receptor_file,
            ligand_path=iso_sdf_path,
            out_dir=iso_out_dir,
            pocket=pocket_for_runs,
            top_k=top_k,
            refine=refine,
            max_conformers=max_conformers,
            scorer_version=scorer_version,
            scorer_v2_config=scorer_v2_config,
            search_engine=search_engine,
            ils_exhaustiveness=ils_exhaustiveness,
            ils_mc_steps=ils_mc_steps,
            ils_n_polish=ils_n_polish,
            ils_thread_count=ils_thread_count,
            ils_grid_spacing=ils_grid_spacing,
            rescorer_r2_enabled=rescorer_r2_enabled,
            rescorer_r2_model=rescorer_r2_model,
            rescorer_r3_model=rescorer_r3_model,
            rescorer_model=rescorer_model,
            receptor_cleaning=receptor_cleaning,
            receptor_altloc_policy=receptor_altloc_policy,
            receptor_connectivity_policy=receptor_connectivity_policy,
            guided_seeds=guided_seeds,
            post_relax=post_relax,
            enumerate_stereoisomers=False,
            grid_precision=grid_precision,
            metal_coordination=metal_coordination,
            keep_binding_waters=keep_binding_waters,
            search_backend=search_backend,
            receptor_grid_cache=receptor_grid_cache,
            flex_residues=flex_residues,
        )
        if isinstance(iso_result, Mapping):
            grid_cache_hits_total += int(
                iso_result.get("grid_cache_hits", 0) or 0
            )
            grid_cache_misses_total += int(
                iso_result.get("grid_cache_misses", 0) or 0
            )
            if iso_result.get("grid_precision"):
                resolved_grid_precision = str(iso_result["grid_precision"])
            if iso_result.get("metal_coordination"):
                effective_metal_coordination = True
            if iso_result.get("keep_binding_waters"):
                effective_keep_binding_waters = True
        if iso_result.get("status") != "ok":
            isomer_runs.append(
                {
                    "isomer_index": iso_idx,
                    "isomer_smiles": iso_smiles,
                    "status": "failed",
                    "error": str(iso_result.get("error") or "docking failed"),
                    "error_code": iso_result.get("error_code"),
                    "formal_charge": int(formal_charge),
                    "poses": [],
                }
            )
            continue

        if first_ok_summary is None:
            first_ok_summary = iso_result
        iso_poses_json = json.loads(
            (iso_out_dir / "top_poses.json").read_text(encoding="utf-8")
        )
        ranking_by_cid = {
            str(entry["candidate_id"]): entry
            for entry in iso_result.get("ranking", [])
            if isinstance(entry, Mapping)
        }
        iso_poses: list[dict[str, Any]] = []
        for pose in iso_poses_json.get("poses", []):
            orig_cid = str(pose.get("candidate_id", ""))
            rank_meta = dict(ranking_by_cid.get(orig_cid, {}))
            merged_pose: dict[str, Any] = {
                **rank_meta,
                **pose,
                "candidate_id": f"iso{iso_idx:02d}_{orig_cid}",
                "source_candidate_id": orig_cid,
                "isomer_index": iso_idx,
                "isomer_smiles": iso_smiles,
            }
            iso_poses.append(merged_pose)
            all_candidates.append(merged_pose)
        _sort_poses_native(iso_poses, stereoisomer=True)
        isomer_runs.append(
            {
                "isomer_index": iso_idx,
                "isomer_smiles": iso_smiles,
                "status": "ok",
                "error": None,
                "formal_charge": int(formal_charge),
                "poses": iso_poses,
                "elapsed_sec": float(iso_result.get("elapsed_sec", 0.0)),
            }
        )

    if not all_candidates or first_ok_summary is None:
        errors = "; ".join(
            f"isomer {r['isomer_index']}: {r.get('error')}"
            for r in isomer_runs
            if r.get("status") != "ok"
        )
        first_error_code = next(
            (
                str(r["error_code"])
                for r in isomer_runs
                if r.get("status") != "ok" and r.get("error_code")
            ),
            None,
        )
        raise DockingPipelineError(
            f"all stereoisomer docking runs failed ({errors})",
            error_code=first_error_code,
        )

    _sort_poses_native(all_candidates, stereoisomer=True)
    succeeded_runs = [r for r in isomer_runs if r["status"] == "ok" and r["poses"]]
    if top_k >= len(succeeded_runs):
        # Guarantee each succeeded stereoisomer's best pose is represented in
        # the unified top-K pool, then fill remaining slots globally by rank.
        selected: list[dict[str, Any]] = []
        selected_ids: set[str] = set()
        for run in succeeded_runs:
            best_pose = run["poses"][0]
            selected.append(best_pose)
            selected_ids.add(str(best_pose["candidate_id"]))
        for pose in all_candidates:
            if len(selected) >= top_k:
                break
            cid = str(pose["candidate_id"])
            if cid not in selected_ids:
                selected.append(pose)
                selected_ids.add(cid)
        _sort_poses_native(selected, stereoisomer=True)
    else:
        selected = all_candidates[: min(top_k, len(all_candidates))]

    best_rank_by_isomer: dict[int, int] = {}
    unified_ranking: list[dict[str, Any]] = []
    selected_systems: list[AllAtomSystem] = []
    for rank, pose in enumerate(selected, start=1):
        iso_idx = int(pose["isomer_index"])
        best_rank_by_isomer.setdefault(iso_idx, rank)
        selected_systems.append(isomer_systems[iso_idx])
        entry = {key: value for key, value in pose.items() if key != "coordinates"}
        entry["rank"] = rank
        entry["score_units"] = SCORER_SCORE_UNITS
        unified_ranking.append(entry)

    isomer_summary_rows: list[dict[str, Any]] = []
    for run in isomer_runs:
        iso_idx = int(run["isomer_index"])
        poses = run["poses"]
        if poses:
            best = poses[0]
            best_score = float(best["score"])
            best_r2 = (
                None if best.get("rescore_score") is None else float(best["rescore_score"])
            )
            best_r35 = (
                None
                if best.get("rescorer_r3_score") is None
                else float(best["rescorer_r3_score"])
            )
            best_r4 = _r4_pose_payload_fields(best)
            best_ranking_score = _pose_ranking_score(best)
            valid_count = sum(
                1 for p in poses if isinstance(p.get("validity"), Mapping) and p["validity"].get("valid") is True
            )
            best_valid = bool(
                isinstance(best.get("validity"), Mapping)
                and best["validity"].get("valid") is True
            )
        else:
            best_score = None
            best_r2 = None
            best_r35 = None
            best_r4 = {}
            best_ranking_score = None
            valid_count = 0
            best_valid = False
        isomer_summary_rows.append(
            {
                "isomer_index": iso_idx,
                "isomer_smiles": str(run["isomer_smiles"]),
                "status": str(run["status"]),
                "formal_charge": run["formal_charge"],
                "best_rank": best_rank_by_isomer.get(iso_idx),
                "best_score": best_score,
                "best_rescore_r2": best_r2,
                "best_rescore_r35": best_r35,
                "best_ranking_score": best_ranking_score,
                "best_rescorer_r4_pose_score": best_r4.get("pose_score"),
                "best_rescorer_r4_predicted_pKd": best_r4.get("predicted_pKd"),
                "best_rescorer_r4_vs_rank_score": best_r4.get("vs_rank_score"),
                "best_rescorer_r4_confidence_tier": best_r4.get(
                    "confidence_tier"
                ),
                "best_rescorer_r4_applicability_warning": best_r4.get(
                    "applicability_warning"
                ),
                "best_pose_score": best_r4.get("pose_score"),
                "best_predicted_pKd": best_r4.get("predicted_pKd"),
                "best_vs_rank_score": best_r4.get("vs_rank_score"),
                "best_confidence_tier": best_r4.get("confidence_tier"),
                "best_applicability_warning": best_r4.get(
                    "applicability_warning"
                ),
                "valid_pose_count": int(valid_count),
                "pose_count": int(len(poses)),
                "best_pb_valid": bool(best_valid),
                "claim_safe": False,
            }
        )

    isomer_csv_path = _write_isomer_summary_csv(
        out_path / "isomer_summary.csv",
        isomer_summary_rows,
    )
    r4_csv_path: str | None = None
    if rescorer_model == "r4":
        r4_csv_path = _write_rescorer_r4_summary_csv(
            out_path / "rescorer_r4_summary.csv",
            unified_ranking,
        )
    pose_payload = {
        "run_id": run_id,
        "claim_safe": False,
        "claim_safe_reason": CLAIM_SAFE_REASON,
        "coordinate_unit": "angstrom",
        "score_units": SCORER_SCORE_UNITS,
        "enumerate_stereoisomers": True,
        "stereoisomer_count": len(resolved_isomers),
        "pose_count": len(selected),
        "poses": [
            {
                "rank": rank,
                "candidate_id": pose["candidate_id"],
                "isomer_index": int(pose["isomer_index"]),
                "isomer_smiles": str(pose["isomer_smiles"]),
                "score": float(pose["score"]),
                "score_terms": pose.get("score_terms", {}),
                "rotor_count": int(pose.get("rotor_count", 0)),
                "refined": bool(pose.get("refined", refine)),
                "coordinates": pose["coordinates"],
                "validity": pose.get("validity", {}),
                **_flex_pose_payload_fields(pose),
                **(
                    {"rescore_score": float(pose["rescore_score"])}
                    if pose.get("rescore_score") is not None
                    else {}
                ),
                **(
                    {"rescorer_r3_score": float(pose["rescorer_r3_score"])}
                    if pose.get("rescorer_r3_score") is not None
                    else {}
                ),
            }
            for rank, pose in enumerate(selected, start=1)
        ],
    }
    _write_json(out_path / "top_poses.json", pose_payload)
    ranked_selected = [
        {**pose, "rank": rank}
        for rank, pose in enumerate(selected, start=1)
    ]
    _write_multi_system_pose_pdb(
        out_path / "top_poses.pdb",
        receptor_original,
        selected_systems,
        ranked_selected,
    )
    sdf_path, sdf_error = _write_multi_system_top_poses_sdf(
        out_path / "top_poses.sdf",
        selected_systems,
        ranked_selected,
    )
    stereoisomers_summary = {
        "enabled": True,
        "count": len(resolved_isomers),
        "succeeded_count": len(succeeded_runs),
        "failed_count": len(resolved_isomers) - len(succeeded_runs),
        "max_stereoisomers": int(max_stereoisomers),
        "isomer_smiles": [row["isomer_smiles"] for row in isomer_summary_rows],
        "isomers": isomer_summary_rows,
        "isomer_summary_csv": "isomer_summary.csv",
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }
    if enumeration_metadata is not None:
        stereoisomers_summary["preparation"] = enumeration_metadata

    summary: dict[str, Any] = {
        "run_id": run_id,
        "status": "ok",
        "engine_version": ENGINE_VERSION,
        "claim_safe": False,
        "claim_safe_reason": CLAIM_SAFE_REASON,
        "receptor_path": str(receptor_file.resolve()),
        "ligand_path": (
            str(ligand_file.resolve())
            if ligand_file is not None
            else str(resolved_isomers[0]["sdf_path"].resolve())
        ),
        "inputs_sha256": inputs_sha256,
        "pocket": shared_pocket_def,
        "top_k": top_k,
        "refine": refine,
        "max_conformers": int(max_conformers),
        "enumerate_stereoisomers": True,
        "max_stereoisomers": int(max_stereoisomers),
        "search_backend": str(search_backend),
        "grid_precision": str(resolved_grid_precision),
        "grid_cache_hits": int(grid_cache_hits_total),
        "grid_cache_misses": int(grid_cache_misses_total),
        "grid_cache_hit_rate": (
            float(grid_cache_hits_total)
            / float(grid_cache_hits_total + grid_cache_misses_total)
            if (grid_cache_hits_total + grid_cache_misses_total) > 0
            else 0.0
        ),
        "metal_coordination": bool(effective_metal_coordination),
        "keep_binding_waters": bool(effective_keep_binding_waters),
        "stereoisomer_count": len(resolved_isomers),
        "stereoisomers": stereoisomers_summary,
        **_receptor_cleaning_summary(
            receptor_cleaning_mode,
            resolved_altloc_policy,
            resolved_connectivity_policy,
        ),
        "score_units": SCORER_SCORE_UNITS,
        "backend": dict(first_ok_summary.get("backend", {})),
        "scoring": dict(first_ok_summary.get("scoring", {})),
        "ranking": unified_ranking,
        "counts": {
            "receptor_atoms": int(receptor_original.atom_count),
            "stereoisomers_enumerated": len(resolved_isomers),
            "stereoisomers_succeeded": len(succeeded_runs),
            "evaluated_candidates": len(all_candidates),
            "ranked_candidates": len(unified_ranking),
            "refined_candidates": sum(
                1 for p in unified_ranking if p.get("refined")
            ),
            "valid_poses": sum(
                1
                for p in unified_ranking
                if isinstance(p.get("validity"), Mapping)
                and p["validity"].get("valid") is True
            ),
        },
        "elapsed_sec": time.perf_counter() - started,
        "outputs": {
            "summary": "summary.json",
            "top_poses_json": "top_poses.json",
            "top_poses_pdb": "top_poses.pdb",
            "top_poses_sdf": "top_poses.sdf" if sdf_path is not None else None,
            "isomer_summary_csv": "isomer_summary.csv",
            **(
                {"rescorer_r4_summary_csv": "rescorer_r4_summary.csv"}
                if r4_csv_path is not None
                else {}
            ),
        },
    }
    if flex_residues is not None:
        summary["flex_residues"] = list(flex_residues)
    if isinstance(first_ok_summary, Mapping):
        for key in (
            "flex_sidechains",
            "flex_refinement",
            "geometry_validation",
            "flex_geometry_validation",
            "chi_angles",
            "chi_angles_by_residue",
            "metal_ions",
            "metal_ion_count",
            "binding_waters",
            "binding_water_count",
            "binding_waters_present",
            "rescorer_model",
        ):
            if key in first_ok_summary and key not in summary:
                summary[key] = copy.deepcopy(first_ok_summary[key])
    if rescorer_model == "r4":
        r4_template = (
            first_ok_summary.get("rescorer_r4")
            if isinstance(first_ok_summary, Mapping)
            and isinstance(first_ok_summary.get("rescorer_r4"), Mapping)
            else {}
        )
        r4_pose_rows = [
            {
                "rank": int(entry.get("rank", idx)),
                "candidate_id": str(entry.get("candidate_id", "")),
                "isomer_index": entry.get("isomer_index"),
                "isomer_smiles": entry.get("isomer_smiles"),
                **{name: entry.get(name) for name in R4_RESCORER_FIELDS},
            }
            for idx, entry in enumerate(unified_ranking, start=1)
            if any(name in entry for name in R4_RESCORER_FIELDS)
        ]
        top_r4 = (
            r4_pose_rows[0]
            if r4_pose_rows
            else {name: None for name in R4_RESCORER_FIELDS}
        )
        unified_r4_summary: dict[str, Any] = {
            "enabled": True,
            "model": "r4",
            "module": str(r4_template.get("module") or R4_RESCORER_MODULE),
            "weights_path": r4_template.get("weights_path"),
            "selected_pose_count": len(r4_pose_rows),
            **{name: top_r4.get(name) for name in R4_RESCORER_FIELDS},
            "top_pose": {
                name: top_r4.get(name) for name in R4_RESCORER_FIELDS
            },
            "poses": r4_pose_rows,
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "scientific_validity_green": False,
            "product_qualified": False,
        }
        summary["rescorer_r4"] = unified_r4_summary
        for name in R4_RESCORER_FIELDS:
            summary[name] = top_r4.get(name)
    if rescorer_model is not None:
        summary["rescorer_model"] = rescorer_model
    if sdf_path is None:
        summary["sdf_export_error"] = sdf_error or "SDF export failed"
    _write_json(out_path / "summary.json", summary)
    receipt = {
        "run_id": run_id,
        "status": "ok",
        "inputs_sha256": inputs_sha256,
        "outputs": {
            key: value
            for key, value in summary["outputs"].items()
            if isinstance(value, str)
        },
        "elapsed_sec": time.perf_counter() - started,
        "error": None,
    }
    _write_json(out_path / "receipt.json", receipt)
    return {
        **summary,
        "summary_path": str(out_path / "summary.json"),
        "top_poses_json_path": str(out_path / "top_poses.json"),
        "top_poses_pdb_path": str(out_path / "top_poses.pdb"),
        "top_poses_sdf_path": sdf_path,
        "isomer_summary_csv_path": isomer_csv_path,
        **(
            {"rescorer_r4_summary_csv_path": r4_csv_path}
            if r4_csv_path is not None
            else {}
        ),
        "receipt_path": str(out_path / "receipt.json"),
        "receipt": receipt,
    }



def _resolve_two_layer_logging_context(
    *,
    run_id: str,
    context: Mapping[str, Any] | None,
    receptor_path: str | Path,
) -> dict[str, Any]:
    """Resolve deterministic safe Layer B identity metadata for opt-in logging."""
    if context is not None and not isinstance(context, Mapping):
        raise DockingPipelineError(
            "candidate_reevaluation_logging_context must be a mapping or None; "
            "fail-closed",
            error_code="candidate_reevaluation_logging_context_invalid",
        )
    supplied = dict(context or {})
    resolved_run_id = supplied.get("run_id", run_id)
    if not isinstance(resolved_run_id, str) or not resolved_run_id:
        raise DockingPipelineError(
            "candidate_reevaluation_logging_context.run_id must be a "
            "non-empty string; fail-closed",
            error_code="candidate_reevaluation_logging_context_invalid",
        )
    default_target = Path(receptor_path).stem or "pipeline_target"
    resolved_target_id = supplied.get("target_id", default_target)
    if not isinstance(resolved_target_id, str) or not resolved_target_id:
        raise DockingPipelineError(
            "candidate_reevaluation_logging_context.target_id must be a "
            "non-empty string; fail-closed",
            error_code="candidate_reevaluation_logging_context_invalid",
        )
    resolved_cluster_id = supplied.get("cluster_id", "pipeline_cluster")
    if not isinstance(resolved_cluster_id, str) or not resolved_cluster_id:
        raise DockingPipelineError(
            "candidate_reevaluation_logging_context.cluster_id must be a "
            "non-empty string; fail-closed",
            error_code="candidate_reevaluation_logging_context_invalid",
        )
    resolved_seed = supplied.get("seed", SEARCH_SEED)
    if not (
        (
            isinstance(resolved_seed, int)
            and not isinstance(resolved_seed, bool)
            and resolved_seed >= 0
        )
        or (isinstance(resolved_seed, str) and resolved_seed)
    ):
        raise DockingPipelineError(
            "candidate_reevaluation_logging_context.seed must be a "
            "non-negative int or non-empty string; fail-closed",
            error_code="candidate_reevaluation_logging_context_invalid",
        )
    return {
        "run_id": resolved_run_id,
        "target_id": resolved_target_id,
        "cluster_id": resolved_cluster_id,
        "seed": resolved_seed,
    }


def _two_layer_response_canonical_sha256(
    entries: Sequence[Mapping[str, Any]],
    *,
    target_id: Any,
    cluster_id: Any,
    seed: Any,
) -> str:
    payload = {
        "target_id": str(target_id),
        "cluster_id": str(cluster_id),
        "seed": seed,
        "entries": [
            {
                "candidate_id": str(entry.get("candidate_id", "")),
                "r4_output": entry.get("r4_output", {}),
            }
            for entry in sorted(
                entries, key=lambda item: str(item.get("candidate_id", ""))
            )
        ],
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return sha256(canonical.encode("utf-8")).hexdigest()


def _build_pipeline_two_layer_logging_section(
    *,
    recorder: TwoLayerLoggingRecorder,
    context: Mapping[str, Any],
    selected_pool: Sequence[Mapping[str, Any]],
    r4_pool_errors: Mapping[str, str],
    r4_pool_meta: Mapping[str, Any],
    payload: Mapping[str, Any],
    r4_scoring_seconds: float | None,
    baseline_selection_wall_seconds: float,
    selection_wall_seconds: float,
    pose_score_only: bool,
) -> dict[str, Any]:
    """Collect actual pipeline Layer A/B records and validate group consistency.

    Stage 2.6.10 corrections:
    * valid candidates, attempted physical calls, scored responses and accepted
      Layer A records are tracked as four distinct quantities;
    * no_physical_r4_response_issued is true only when all three of valid
      candidates, attempted calls and scored responses are zero;
    * raw R4 wall time is preserved without artificial positive clamping;
      non-positive/non-finite wall with actual calls fails closed;
    * pool_m > 32 fails closed for baseline and initial Layer B records while
      preserving the original total candidate count.
    """
    target_id = str(context["target_id"])
    cluster_id = str(context["cluster_id"])
    seed = context["seed"]
    run_id = str(context["run_id"])
    pool_m = int(len(selected_pool))
    valid_candidate_count = sum(
        1
        for item in selected_pool
        if isinstance(item, Mapping)
        and isinstance(item.get("validity"), Mapping)
        and item["validity"].get("valid") is True
    )
    layer_b_attempts: list[dict[str, Any]] = []
    source_entries: list[dict[str, Any]] = []
    r4_call_candidate_ids = [
        str(value)
        for value in (r4_pool_meta.get("r4_call_candidate_ids") or [])
    ]
    attempted_call_count = len(r4_call_candidate_ids)
    scored_response_count = len(
        list(r4_pool_meta.get("r4_scored_candidate_ids") or [])
    )
    r4_failed_candidate_ids = [
        str(value)
        for value in (r4_pool_meta.get("r4_failed_candidate_ids") or [])
    ]
    rejected_raw_outputs = (
        r4_pool_meta.get("r4_rejected_raw_outputs")
        if isinstance(r4_pool_meta.get("r4_rejected_raw_outputs"), Mapping)
        else {}
    )
    raw_wall: float | None
    try:
        raw_wall_value = float(r4_scoring_seconds)
    except (TypeError, ValueError):
        raw_wall = None
    else:
        raw_wall = raw_wall_value if math.isfinite(raw_wall_value) else None

    for item in selected_pool:
        if not isinstance(item, Mapping):
            continue
        validity = item.get("validity")
        if not (
            isinstance(validity, Mapping)
            and validity.get("valid") is True
        ):
            continue
        candidate_id = str(item.get("candidate_id", ""))
        core = (
            item.get("rescorer_r4")
            if isinstance(item.get("rescorer_r4"), Mapping)
            else {}
        )
        internal = (
            item.get("rescorer_r4_internal")
            if isinstance(item.get("rescorer_r4_internal"), Mapping)
            else {}
        )
        error = r4_pool_errors.get(candidate_id)
        rejected_raw = rejected_raw_outputs.get(candidate_id)
        if error is not None or not core or not internal:
            if isinstance(rejected_raw, Mapping):
                raw_output = {}
                for raw_key, raw_value in dict(rejected_raw).items():
                    if isinstance(raw_value, float) and not math.isfinite(
                        raw_value
                    ):
                        # Keep the invalid value machine-visible while keeping
                        # the pipeline JSON output finite/JSON-serializable.
                        raw_output[raw_key] = f"non_finite:{raw_value!r}"
                    else:
                        raw_output[raw_key] = raw_value
            else:
                raw_output = {**dict(core), **dict(internal)}
            raw = make_layer_a_from_r4_output(
                target_id=target_id,
                cluster_id=cluster_id,
                seed=seed,
                candidate_id=candidate_id,
                r4_output=raw_output,
                r4_error=error or "missing_r4_internal_components",
            )
            recorder.record_layer_a(raw)
            continue
        r4_output = {**dict(core), **dict(internal)}
        record = make_layer_a_from_r4_output(
            target_id=target_id,
            cluster_id=cluster_id,
            seed=seed,
            candidate_id=candidate_id,
            r4_output=r4_output,
            r4_error=None,
        )
        result = recorder.record_layer_a(record)
        if result is not None and result.get("accepted") is True:
            source_entries.append(
                {
                    "candidate_id": candidate_id,
                    "r4_output": {
                        key: r4_output[key]
                        for key in sorted(r4_output)
                    },
                }
            )
    layer_a_accepted_count = len(recorder.layer_a_records)
    error_list = [
        f"{candidate_id}: {reason}"
        for candidate_id, reason in sorted(r4_pool_errors.items())
    ]
    payload_failure_reason = payload.get("failure_reason")
    pool_contract_failure = pool_m > 32
    actual_call_activity = (
        attempted_call_count > 0 or valid_candidate_count > 0
    )
    time_incomplete = bool(
        actual_call_activity
        and (raw_wall is None or raw_wall <= 0.0)
    )
    r4_incomplete = bool(
        pool_contract_failure
        or bool(error_list)
        or layer_a_accepted_count != valid_candidate_count
        or attempted_call_count != valid_candidate_count
        or scored_response_count != valid_candidate_count
        or (valid_candidate_count > 0 and payload_failure_reason is not None)
        or time_incomplete
    )
    shared_key = None
    if (
        valid_candidate_count > 0
        and not r4_incomplete
        and layer_a_accepted_count == valid_candidate_count
        and len(source_entries) == valid_candidate_count
    ):
        shared_key = _two_layer_response_canonical_sha256(
            source_entries,
            target_id=target_id,
            cluster_id=cluster_id,
            seed=seed,
        )
    coordinator_key = shared_key or sha256(
        V_ZERO_NO_PHYSICAL_RESPONSE_STATE.encode("utf-8")
    ).hexdigest()
    r4_error_count = int(
        max(
            0,
            len(r4_pool_errors),
            valid_candidate_count - layer_a_accepted_count,
            len(r4_failed_candidate_ids),
        )
    )
    fail_closed_reasons = list(error_list)
    if time_incomplete:
        fail_closed_reasons.append(
            "r4_scoring_wall_seconds_non_positive_after_call"
        )
    if pool_contract_failure:
        fail_closed_reasons.append(
            "pool_total_candidates_exceeds_32_contract"
        )
    if (
        layer_a_accepted_count != valid_candidate_count
        and not error_list
        and not pool_contract_failure
        and not time_incomplete
    ):
        fail_closed_reasons.append("layer_a_accepted_count_mismatch")
    if (
        attempted_call_count != valid_candidate_count
        and not error_list
        and not pool_contract_failure
        and not time_incomplete
    ):
        fail_closed_reasons.append("r4_attempted_call_count_mismatch")
    if (
        scored_response_count != valid_candidate_count
        and not error_list
        and not pool_contract_failure
        and not time_incomplete
    ):
        fail_closed_reasons.append("r4_scored_response_count_mismatch")
    initial_variant_id = (
        "pose_score_top5"
        if pose_score_only
        else "candidate_reevaluation_initial"
    )
    no_physical_response = bool(
        valid_candidate_count == 0
        and attempted_call_count == 0
        and scored_response_count == 0
    )

    def _incomplete_record(
        *,
        variant_id: str,
        run_id_suffix: str,
        error_text: str,
    ) -> dict[str, Any]:
        record = build_fail_closed_incomplete_layer_b_record(
            run_id=f"{run_id}:{run_id_suffix}",
            target_id=target_id,
            cluster_id=cluster_id,
            seed=seed,
            variant_id=variant_id,
            r4_scoring_wall_seconds=raw_wall,
            r4_call_count=attempted_call_count,
            error=error_text,
        )
        record["r4_error_count"] = int(r4_error_count)
        return record

    if pool_contract_failure:
        incomplete = _incomplete_record(
            variant_id="baseline_top5",
            run_id_suffix="baseline_top5",
            error_text="pool_total_candidates_exceeds_32_contract",
        )
        recorder.record_layer_b(incomplete)
        layer_b_attempts.append(incomplete)
        incomplete_initial = _incomplete_record(
            variant_id=initial_variant_id,
            run_id_suffix=initial_variant_id,
            error_text="pool_total_candidates_exceeds_32_contract",
        )
        recorder.record_layer_b(incomplete_initial)
        layer_b_attempts.append(incomplete_initial)
    else:
        coordinator = SharedR4ResponseCoordinator(
            target_id=target_id,
            cluster_id=cluster_id,
            seed=seed,
            shared_response_key=coordinator_key,
            pool_total_candidates=pool_m,
            pool_valid_candidates=valid_candidate_count,
            logging_backend=recorder.logging_backend,
        )
        baseline = coordinator.make_variant_record(
            run_id=f"{run_id}:baseline_top5",
            variant_id="baseline_top5",
            selection_wall_seconds=baseline_selection_wall_seconds,
            r4_scoring_wall_seconds=0.0,
            r4_error_count=0,
        )
        if baseline.get("accepted") is False:
            incomplete = _incomplete_record(
                variant_id="baseline_top5",
                run_id_suffix="baseline_top5",
                error_text="baseline_rejected:"
                + ",".join(baseline.get("failure_codes", [])),
            )
            recorder.record_layer_b(incomplete)
            layer_b_attempts.append(incomplete)
            r4_incomplete = True
        else:
            recorder.record_layer_b(baseline)
            layer_b_attempts.append(baseline)
        if r4_incomplete:
            incomplete_error = "; ".join(fail_closed_reasons)
            if not incomplete_error:
                incomplete_error = str(payload_failure_reason)
            incomplete = _incomplete_record(
                variant_id=initial_variant_id,
                run_id_suffix=initial_variant_id,
                error_text=incomplete_error,
            )
            recorder.record_layer_b(incomplete)
            layer_b_attempts.append(incomplete)
        else:
            initial = coordinator.make_variant_record(
                run_id=f"{run_id}:{initial_variant_id}",
                variant_id=initial_variant_id,
                selection_wall_seconds=selection_wall_seconds,
                r4_scoring_wall_seconds=raw_wall,
                r4_error_count=0,
            )
            if initial.get("accepted") is False:
                incomplete = _incomplete_record(
                    variant_id=initial_variant_id,
                    run_id_suffix=initial_variant_id,
                    error_text="initial_rejected:"
                    + ",".join(initial.get("failure_codes", [])),
                )
                recorder.record_layer_b(incomplete)
                layer_b_attempts.append(incomplete)
            else:
                recorder.record_layer_b(initial)
                layer_b_attempts.append(initial)
    group_validation = validate_layer_b_shared_response_group(
        layer_b_attempts
    )
    snapshot = recorder.snapshot()
    source_pose_scores = {
        str(item.get("candidate_id", "")): float(
            item.get("rescorer_r4", {}).get("pose_score")
        )
        for item in selected_pool
        if isinstance(item, Mapping)
        and isinstance(item.get("rescorer_r4"), Mapping)
        and isinstance(
            item.get("rescorer_r4", {}).get("pose_score"), (int, float)
        )
        and not isinstance(
            item.get("rescorer_r4", {}).get("pose_score"), bool
        )
    }
    score_identity_ok = all(
        "anchor_base_score" not in rec
        or abs(
            (
                float(rec["anchor_base_score"])
                + float(rec["bounded"])
                + float(rec["wall"])
            )
            - source_pose_scores.get(str(rec.get("candidate_id")), float("nan"))
        )
        <= 1.0e-9
        for rec in snapshot["layer_a_records"]
    )
    pool_zero = (
        payload.get("pools", [{}])[0]
        if isinstance(payload.get("pools"), Sequence)
        and payload.get("pools")
        else {}
    )
    ledger_rows = (
        pool_zero.get("ledger", [])
        if isinstance(pool_zero, Mapping)
        else []
    )
    no_valid_candidates_preserved = bool(
        valid_candidate_count == 0
        and isinstance(ledger_rows, Sequence)
        and len(ledger_rows) > 0
        and all(
            not (isinstance(row, Mapping) and row.get("valid") is True)
            for row in ledger_rows
        )
    )
    accepted_validated = bool(
        group_validation.get("accepted") is True
        and snapshot["counts"]["rejected"] == 0
        and not r4_incomplete
    )
    return {
        "schema_id": PIPELINE_TWO_LAYER_LOGGING_SCHEMA_ID,
        "pipeline_two_layer_logging_wired_in_patch": True,
        "enabled": True,
        "logging_backend": recorder.logging_backend,
        "backend_validation": copy.deepcopy(recorder.backend_validation),
        "layer_a_records": copy.deepcopy(snapshot["layer_a_records"]),
        "layer_b_records": copy.deepcopy(snapshot["layer_b_records"]),
        "rejected_records": copy.deepcopy(snapshot["rejected_records"]),
        "group_validation": copy.deepcopy(group_validation),
        "r4_shared_response_key": shared_key,
        "counts": dict(snapshot["counts"]),
        "r4_pool_total_candidates": pool_m,
        "r4_pool_valid_candidates": valid_candidate_count,
        "r4_attempted_call_count": attempted_call_count,
        "r4_scored_response_count": scored_response_count,
        "layer_a_accepted_count": layer_a_accepted_count,
        "r4_call_candidate_ids": list(r4_call_candidate_ids),
        "r4_failed_candidate_ids": list(r4_failed_candidate_ids),
        "baseline_selection_wall_seconds": float(
            baseline_selection_wall_seconds
        ),
        "selection_wall_seconds": float(selection_wall_seconds),
        "r4_scoring_wall_seconds": raw_wall,
        "r4_scoring_wall_seconds_non_positive_after_call": time_incomplete,
        "r4_error_count": int(r4_error_count),
        "fail_closed_reasons": list(fail_closed_reasons),
        "no_physical_r4_response_issued": no_physical_response,
        "no_physical_r4_response_state": (
            V_ZERO_NO_PHYSICAL_RESPONSE_STATE
            if no_physical_response
            else None
        ),
        "no_valid_candidates_preserved": no_valid_candidates_preserved,
        "score_identity_ok": bool(score_identity_ok),
        "fail_closed_state": (
            "ACCEPTED_VALIDATED" if accepted_validated else "UNKNOWN"
        ),
    }


def run_docking_pipeline(
    receptor_path: str | Path,
    ligand_path: str | Path | None,
    out_dir: str | Path,
    pocket: Mapping[str, Any] | str | Path | None = None,
    top_k: int = 5,
    refine: bool = True,
    max_conformers: int = DEFAULT_MAX_CONFORMERS,
    *,
    scorer_version: str = "v1",
    scorer_v2_config: Any | None = None,
    search_engine: str | None = None,
    ils_exhaustiveness: int = 16,
    ils_mc_steps: int = 0,
    ils_n_polish: int = 32,
    ils_thread_count: int | None = None,
    ils_grid_spacing: float = 0.30,
    rescorer_r2_enabled: bool = False,
    rescorer_r2_model: Any | None = None,
    rescorer_r3_model: Any | None = None,
    rescorer_model: str | None = None,
    receptor_cleaning: str | bool | None = "strict",
    receptor_altloc_policy: str | None = None,
    receptor_connectivity_policy: str | None = None,
    guided_seeds: bool = False,
    post_relax: bool = False,
    enumerate_stereoisomers: bool = False,
    max_stereoisomers: int = DEFAULT_MAX_STEREOISOMERS,
    ligand_smiles: str | None = None,
    prepare_ph: float = 7.4,
    protonation_policy: str = "ph74_heuristic",
    prepared_isomers: Sequence[Mapping[str, Any]] | None = None,
    grid_precision: Literal["f64", "f32"] = DEFAULT_GRID_PRECISION,
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
    search_backend: Literal["rust_ils", "hip_ils"] = DEFAULT_SEARCH_BACKEND,
    receptor_grid_cache: Any | None = None,
    flex_residues: Sequence[str] | None = None,
    trace: bool = False,
    trace_max_events: int = DEFAULT_TRACE_MAX_EVENTS,
    candidate_reevaluation_pool: int | str | None = None,
    candidate_reevaluation_pose_score_only: bool = False,
    candidate_reevaluation_two_layer_logging: bool = False,
    candidate_reevaluation_logging_backend: str = "python_opt_in",
    candidate_reevaluation_logging_context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the full docking pipeline on real inputs and write artifacts.

    ``pocket`` is either ``None`` (box auto-derived from the ligand's heavy-atom
    centroid and extent; a redocking/pose-refinement scenario, not blind pocket
    prediction), a mapping ``{"center": [x, y, z], "size": [sx, sy, sz]}`` in
    Angstrom, or a path to a UTF-8 JSON file containing such a mapping.  Errors
    are reported as ``status="failed"`` with a receipt rather than raised.
    With ``trace=True``, a bounded ``docking_trace.json`` is written with
    explicit stage coverage; disabled tracing leaves default outputs untouched.
    ``candidate_reevaluation_pool`` is a default-OFF experiment: when set,
    the CPU v2 Rust-ILS path evaluates R4 on that candidate pool and selects
    the final top-k with the documented combined rank policy.  The default
    path does not compute or write any candidate-re-evaluation artifacts.
    ``candidate_reevaluation_pose_score_only`` is a separate default-OFF
    opt-in: when True it requires ``candidate_reevaluation_pool`` and selects
    the final top-k solely by finite ``r4_pose_score`` (lower is better),
    never by a ``pose_score + baseline`` combination; incomplete coverage or
    shortfall fails closed by preserving the original baseline selection.
    """

    started = time.perf_counter()
    run_id = f"dock-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{uuid4().hex[:8]}"
    two_layer_logging_recorder: TwoLayerLoggingRecorder | None = None
    two_layer_logging_context: dict[str, Any] | None = None
    two_layer_logging_section: dict[str, Any] | None = None
    out_path = Path(out_dir)
    receptor_file = Path(receptor_path)
    ligand_file = Path(ligand_path) if ligand_path is not None else None
    inputs_sha256: dict[str, str | None] = {"receptor": None, "ligand": None}
    grid_cache_hits = 0
    grid_cache_misses = 0
    resolved_grid_precision = str(grid_precision)
    effective_metal_coordination = bool(metal_coordination)
    effective_keep_binding_waters = bool(keep_binding_waters)
    native_grid_cache: Any | None = None
    v2_cfg: Any | None = None
    normalized_flex_residues: list[str] | None = None
    flex_session_kwarg: list[str] | None = None
    flex_joint_result: dict[str, Any] | None = None
    flex_refinement_summary: dict[str, Any] | None = None
    flex_sidechain_summary: dict[str, Any] | None = None
    physics_sites_summary: dict[str, Any] = {}
    resolved_rescorer_model: str | None = None
    rescorer_r4_summary: dict[str, Any] | None = None
    rescorer_r4_csv_path: str | None = None
    trace_payload: dict[str, Any] | None = None
    trace_path: Path | None = None
    candidate_reevaluation_payload: dict[str, Any] | None = None
    candidate_reevaluation_path: Path | None = None
    try:
        out_path.mkdir(parents=True, exist_ok=True)
        if receptor_file.is_file():
            inputs_sha256["receptor"] = _sha256_file(receptor_file)
        if ligand_file is not None and ligand_file.is_file():
            inputs_sha256["ligand"] = _sha256_file(ligand_file)
        if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1:
            raise ValueError("top_k must be a positive integer")
        if not isinstance(refine, bool):
            raise ValueError("refine must be a bool")
        if not isinstance(trace, bool):
            raise ValueError("trace must be a bool")
        if (
            not isinstance(trace_max_events, int)
            or isinstance(trace_max_events, bool)
            or trace_max_events < 1
        ):
            raise ValueError("trace_max_events must be a positive integer")
        if (
            not isinstance(max_conformers, int)
            or isinstance(max_conformers, bool)
            or not (1 <= max_conformers <= MAX_PIPELINE_CONFORMERS)
        ):
            raise ValueError(
                f"max_conformers must be an integer between 1 and "
                f"{MAX_PIPELINE_CONFORMERS}"
            )
        if not isinstance(enumerate_stereoisomers, bool):
            raise ValueError("enumerate_stereoisomers must be a bool")
        if (
            not isinstance(grid_precision, str)
            or grid_precision not in GRID_PRECISION_CHOICES
        ):
            raise ValueError("grid_precision must be 'f64' or 'f32'")
        if (
            not isinstance(search_backend, str)
            or search_backend not in SEARCH_BACKEND_CHOICES
        ):
            raise ValueError("search_backend must be 'rust_ils' or 'hip_ils'")
        if not isinstance(metal_coordination, bool):
            raise ValueError("metal_coordination must be a bool")
        if not isinstance(keep_binding_waters, bool):
            raise ValueError("keep_binding_waters must be a bool")
        if rescorer_model is not None:
            if rescorer_model not in R4_RESCORER_CHOICES:
                raise ValueError("rescorer_model must be 'r35' or 'r4'")
            if rescorer_model == "r4":
                resolved_rescorer_model = "r4"
        if not isinstance(candidate_reevaluation_pose_score_only, bool):
            raise ValueError(
                "candidate_reevaluation_pose_score_only must be a bool"
            )
        if (
            candidate_reevaluation_pose_score_only
            and candidate_reevaluation_pool is None
        ):
            raise DockingPipelineError(
                "candidate_reevaluation_unsupported: "
                "candidate_reevaluation_pose_score_only=True requires "
                "candidate_reevaluation_pool; fail-closed",
                error_code="candidate_reevaluation_unsupported",
            )
        if not isinstance(candidate_reevaluation_two_layer_logging, bool):
            raise DockingPipelineError(
                "candidate_reevaluation_two_layer_logging must be a bool; "
                "fail-closed",
                error_code="candidate_reevaluation_two_layer_logging_invalid",
            )
        if candidate_reevaluation_logging_context is not None and not isinstance(
            candidate_reevaluation_logging_context, Mapping
        ):
            raise DockingPipelineError(
                "candidate_reevaluation_logging_context must be a mapping or "
                "None; fail-closed",
                error_code="candidate_reevaluation_logging_context_invalid",
            )
        if candidate_reevaluation_two_layer_logging:
            if candidate_reevaluation_pool is None:
                raise DockingPipelineError(
                    "candidate_reevaluation_two_layer_logging=True requires "
                    "candidate_reevaluation_pool (candidate_reevaluation "
                    "enabled); fail-closed",
                    error_code=(
                        "candidate_reevaluation_two_layer_logging_requires_"
                        "candidate_reevaluation"
                    ),
                )
            two_layer_backend_validation = (
                validate_two_layer_logging_backend(
                    candidate_reevaluation_logging_backend,
                    logging_enabled=True,
                )
            )
            if not two_layer_backend_validation["accepted"]:
                backend_codes = list(
                    two_layer_backend_validation.get("failure_codes") or []
                )
                raise DockingPipelineError(
                    "candidate_reevaluation_two_layer_logging backend "
                    "rejected: " + ",".join(backend_codes) + "; fail-closed",
                    error_code=(
                        backend_codes[0]
                        if backend_codes
                        else "logging_backend_unsupported_fail_closed"
                    ),
                )
            two_layer_logging_context = _resolve_two_layer_logging_context(
                run_id=run_id,
                context=candidate_reevaluation_logging_context,
                receptor_path=receptor_path,
            )
            two_layer_logging_recorder = TwoLayerLoggingRecorder(
                enabled=True,
                logging_backend=candidate_reevaluation_logging_backend,
            )
        if resolved_rescorer_model == "r4":
            if scorer_version != "v2":
                raise DockingPipelineError(
                    "rescorer_unavailable: R4-PoseVS requires "
                    "scorer_version='v2'; fail-closed; no silent r35 fallback",
                    error_code="rescorer_unavailable",
                )
            # Validate module/weights/load contract up front (fail closed
            # before any docking work; no silent r35 fallback).
            # Candidate re-evaluation needs to preserve the original top-k
            # selection if its R4 runtime is absent; that path records the
            # failure explicitly after evaluation instead of aborting here.
            if candidate_reevaluation_pool is None:
                _load_r4_rescorer_runtime()
        candidate_reevaluation_pool_mode: int | str | None = None
        if candidate_reevaluation_pool is not None:
            candidate_reevaluation_pool_mode = (
                normalize_candidate_reevaluation_pool(
                    candidate_reevaluation_pool
                )
            )
            if resolved_rescorer_model != "r4":
                raise DockingPipelineError(
                    "candidate_reevaluation_unavailable: requires "
                    "rescorer_model='r4'; fail-closed; no silent r35 fallback",
                    error_code="candidate_reevaluation_unavailable",
                )
            if post_relax:
                raise DockingPipelineError(
                    "candidate_reevaluation_unsupported: post_relax=True is "
                    "not supported; fail-closed",
                    error_code="candidate_reevaluation_unsupported",
                )
            if enumerate_stereoisomers:
                raise DockingPipelineError(
                    "candidate_reevaluation_unsupported: "
                    "enumerate_stereoisomers=True is not supported; fail-closed",
                    error_code="candidate_reevaluation_unsupported",
                )
            if search_backend != "rust_ils":
                raise DockingPipelineError(
                    "candidate_reevaluation_unsupported: requires "
                    "search_backend='rust_ils'; fail-closed",
                    error_code="candidate_reevaluation_unsupported",
                )
        effective_rescorer_r2_enabled = bool(rescorer_r2_enabled) or (
            resolved_rescorer_model == "r4"
        )
        normalized_flex_residues = normalize_flex_residues(flex_residues)
        if normalized_flex_residues is None and scorer_v2_config is not None:
            configured_flex = getattr(scorer_v2_config, "flex_residues", None)
            if configured_flex is not None:
                normalized_flex_residues = normalize_flex_residues(
                    configured_flex
                )
        if (metal_coordination or keep_binding_waters) and scorer_version != "v2":
            raise DockingPipelineError(
                "metal_water_option_unsupported: metal_coordination/"
                "keep_binding_waters require scorer_version='v2'; fail-closed",
                error_code="metal_water_option_unsupported",
            )
        if search_backend == "hip_ils":
            if (
                metal_coordination
                or keep_binding_waters
                or normalized_flex_residues is not None
            ):
                unsupported = [
                    name
                    for name, enabled in (
                        ("metal_coordination", metal_coordination),
                        ("keep_binding_waters", keep_binding_waters),
                        ("flex_residues", normalized_flex_residues is not None),
                    )
                    if enabled
                ]
                raise DockingPipelineError(
                    "hip_ils_unsupported_physics: search_backend='hip_ils' "
                    f"does not yet support {', '.join(unsupported)}; "
                    "fail-closed (no silent ignore and no CPU fallback)",
                    error_code="hip_ils_unsupported_physics",
                )
            if scorer_version != "v2":
                raise DockingPipelineError(
                    "hip_ils_unavailable: search_backend='hip_ils' requires "
                    "scorer_version='v2'; fail-closed; no CPU fallback",
                    error_code="hip_ils_unavailable",
                )
            if search_engine not in (None, "ils"):
                raise DockingPipelineError(
                    "hip_ils_unavailable: search_backend='hip_ils' requires "
                    "search_engine='ils' (flagship profile); fail-closed; "
                    "no CPU fallback",
                    error_code="hip_ils_unavailable",
                )
        if trace and search_backend == "hip_ils":
            raise DockingPipelineError(
                "trace_unavailable: trace currently supports only CPU "
                "Rust ILS; fail-closed for search_backend='hip_ils'",
                error_code="trace_unavailable",
            )
        resolved_grid_precision = str(grid_precision)
        if enumerate_stereoisomers:
            if trace:
                raise ValueError(
                    "trace is not supported with enumerate_stereoisomers=True"
                )
            return _run_stereoisomer_docking_pipeline(
                receptor_file,
                ligand_file,
                out_path,
                run_id=run_id,
                started=started,
                inputs_sha256=inputs_sha256,
                pocket=pocket,
                top_k=top_k,
                refine=refine,
                max_conformers=max_conformers,
                scorer_version=scorer_version,
                scorer_v2_config=scorer_v2_config,
                search_engine=search_engine,
                ils_exhaustiveness=ils_exhaustiveness,
                ils_mc_steps=ils_mc_steps,
                ils_n_polish=ils_n_polish,
                ils_thread_count=ils_thread_count,
                ils_grid_spacing=ils_grid_spacing,
                rescorer_r2_enabled=rescorer_r2_enabled,
                rescorer_r2_model=rescorer_r2_model,
                rescorer_r3_model=rescorer_r3_model,
                rescorer_model=resolved_rescorer_model,
                receptor_cleaning=receptor_cleaning,
                receptor_altloc_policy=receptor_altloc_policy,
                receptor_connectivity_policy=receptor_connectivity_policy,
                guided_seeds=guided_seeds,
                post_relax=post_relax,
                max_stereoisomers=max_stereoisomers,
                ligand_smiles=ligand_smiles,
                prepare_ph=prepare_ph,
                protonation_policy=protonation_policy,
                prepared_isomers=prepared_isomers,
                grid_precision=grid_precision,
                metal_coordination=metal_coordination,
                keep_binding_waters=keep_binding_waters,
                search_backend=search_backend,
                receptor_grid_cache=receptor_grid_cache,
                flex_residues=normalized_flex_residues,
            )
        if ligand_file is None:
            raise ValueError("ligand_path is required when enumerate_stereoisomers=False")

        backend = _resolve_coordinate_backend(
            scorer_version, search_engine, scorer_v2_config
        )
        if resolved_rescorer_model == "r4" and backend != "numpy":
            raise DockingPipelineError(
                "rescorer_unavailable: R4-PoseVS requires the flagship v2 "
                "numpy ScorerV2 path; fail-closed; no silent r35 fallback",
                error_code="rescorer_unavailable",
            )
        if normalized_flex_residues is not None and (
            backend != "numpy" or scorer_version != "v2"
        ):
            raise DockingPipelineError(
                "flex_residues_unsupported: flex_residues requires the "
                "flagship v2 native ILS backend; fail-closed (no silent ignore)",
                error_code="flex_residues_unsupported",
            )
        (
            receptor_cleaning_mode,
            resolved_altloc_policy,
            resolved_connectivity_policy,
        ) = _resolve_receptor_cleaning(
            receptor_cleaning,
            receptor_altloc_policy,
            receptor_connectivity_policy,
        )
        if not isinstance(guided_seeds, bool):
            raise ValueError("guided_seeds must be a bool")
        if guided_seeds and backend != "numpy":
            raise ValueError(
                "guided_seeds=True requires the flagship v2 Rust ILS path "
                "(scorer_version='v2', search_engine='ils')"
            )
        if not isinstance(post_relax, bool):
            raise ValueError("post_relax must be a bool")
        if post_relax and backend != "numpy":
            raise ValueError(
                "post_relax=True requires the flagship v2 Rust ILS path "
                "(scorer_version='v2', search_engine='ils')"
            )
        if backend == "torch":
            _ensure_legacy_loaded()
        timings: dict[str, float] = {}
        phase = time.perf_counter()
        receptor_original = _load_structure(
            receptor_file,
            "receptor",
            backend=backend,
            altloc_policy=resolved_altloc_policy,
            connectivity_policy=resolved_connectivity_policy,
        )
        ligand_original = _load_structure(
            ligand_file, "ligand", backend=backend
        )
        if normalized_flex_residues is not None:
            normalized_flex_residues = validate_flex_residues_against_system(
                normalized_flex_residues, receptor_original
            )
        orig_receptor_count = receptor_original.atom_count
        orig_ligand_count = ligand_original.atom_count
        if backend == "numpy":
            orig_receptor_coordinates = receptor_original.coordinates_np[0].copy()
            orig_ligand_coordinates = ligand_original.coordinates_np[0].copy()
        else:
            orig_receptor_coordinates = receptor_original.coordinates[0].to(torch.float64)
            orig_ligand_coordinates = ligand_original.coordinates[0].to(torch.float64)
        orig_receptor_elements = [atom.element for atom in receptor_original.atoms]
        orig_ligand_elements = [atom.element for atom in ligand_original.atoms]
        orig_ligand_bond_pairs = tuple(
            (bond.atom_i, bond.atom_j) for bond in ligand_original.bonds
        )
        timings["load"] = time.perf_counter() - phase

        # The pocket is defined in the frame of the input ligand heavy atoms;
        # compute it before protonation adds hydrogen atoms.
        phase = time.perf_counter()
        pocket_definition = _parse_pocket(
            pocket, orig_ligand_coordinates, orig_ligand_elements
        )
        timings["pocket"] = time.perf_counter() - phase
        trace_state = (
            _DockingTrace(
                run_id,
                search_backend=search_backend,
                max_events=trace_max_events,
                seed_base=SEARCH_SEED,
            )
            if trace
            else None
        )
        if trace_state is not None:
            trace_state.add_input_event(
                receptor_path=receptor_file,
                ligand_path=ligand_file,
                pocket=pocket_definition,
                scorer_version=scorer_version,
                refine=refine,
                top_k=top_k,
                max_conformers=max_conformers,
                coordinates=orig_ligand_coordinates,
            )

        phase = time.perf_counter()
        receptor, ligand, charge_metadata = prepare_scoring_systems(
            receptor_original,
            ligand_original,
            pocket=pocket_definition,
        )
        receptor_full = receptor
        full_receptor_elements = [atom.element for atom in receptor_full.atoms]
        # Crop only after full-receptor protonation/charge assignment so the
        # retained atoms keep bit-identical charges and chemistry metadata.
        # The retained complete residues include every atom the authority and
        # scorer receptor subset can select from the full receptor.
        phase_crop = time.perf_counter()
        receptor, receptor_crop = crop_receptor_to_pocket(
            receptor_full,
            pocket_definition,
            pair_cutoff_angstrom=MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
            margin_angstrom=4.0,
        )
        if normalized_flex_residues is not None:
            normalized_flex_residues = validate_flex_residues_against_system(
                normalized_flex_residues, receptor
            )
        timings["receptor_crop"] = time.perf_counter() - phase_crop
        rotors = detect_ligand_rotors(ligand)
        if backend == "numpy":
            receptor_coordinates = receptor.coordinates_np[0].copy()
            ligand_coordinates = ligand.coordinates_np[0].copy()
        else:
            receptor_coordinates = receptor.coordinates[0].to(torch.float64)
            ligand_coordinates = ligand.coordinates[0].to(torch.float64)
        ligand_elements = [atom.element for atom in ligand.atoms]
        receptor_elements = [atom.element for atom in receptor.atoms]
        receptor_radii = _radii(receptor_elements)
        timings["prepare"] = time.perf_counter() - phase
        raw_protonation = dict(charge_metadata.get("protonation", {}) or {})
        protonation_summary = {
            **raw_protonation,
            "receptor_added_h": int(
                raw_protonation.get(
                    "receptor_added_h",
                    max(0, receptor_full.atom_count - orig_receptor_count),
                )
            ),
            "receptor_total_h": int(
                raw_protonation.get(
                    "receptor_total_h",
                    sum(
                        1
                        for element in full_receptor_elements
                        if str(element).upper() == "H"
                    ),
                )
            ),
            "receptor_donors": int(raw_protonation.get("receptor_donors", 0)),
            "receptor_orig_atom_count": int(
                raw_protonation.get("receptor_orig_atom_count", orig_receptor_count)
            ),
            "ligand_added_h": int(
                raw_protonation.get(
                    "ligand_added_h",
                    max(0, ligand.atom_count - orig_ligand_count),
                )
            ),
            "ligand_total_atoms": int(
                raw_protonation.get("ligand_total_atoms", ligand.atom_count)
            ),
            "ligand_total_h": int(
                raw_protonation.get(
                    "ligand_total_h",
                    sum(
                        1
                        for element in ligand_elements
                        if str(element).upper() == "H"
                    ),
                )
            ),
            "ligand_orig_atom_count": int(
                raw_protonation.get("ligand_orig_atom_count", orig_ligand_count)
            ),
            "ligand_donors": int(raw_protonation.get("ligand_donors", 0)),
            "used_rdkit": bool(
                raw_protonation.get(
                    "used_rdkit", charge_metadata.get("rdkit_used", False)
                )
            ),
            "method_id": str(raw_protonation.get("method_id", "") or ""),
            "ligand_method_id": str(
                charge_metadata.get("ligand_method_id", "") or ""
            ),
            "receptor_method_id": str(
                charge_metadata.get("receptor_method_id", "") or ""
            ),
        }

        phase = time.perf_counter()
        if scorer_version not in {"v1", "v2"}:
            raise ValueError(f"unsupported scorer_version: {scorer_version!r}")
        if search_engine not in {None, "halton", "ils"}:
            raise ValueError(f"unsupported search_engine: {search_engine!r}")
        use_scorer_v2 = scorer_version == "v2"
        scorer_v2_session: Any | None = None
        nested_topology: Any | None = None
        use_rust_ils = False
        guided_payload: dict[str, Any] | None = None
        guided_native_seed_count = 0
        guided_seed_summary: dict[str, Any] | None = None
        post_relax_summary: dict[str, Any] | None = None
        scoring_session: Any | None = None
        large_ring_rigid_fallback = False
        large_ring_fallback_reason = ""
        if use_scorer_v2:
            from betelgeuze_engine_v2.docking.scorer_v2 import (
                SCORER_V2_BACKEND_ID,
                ScorerV2Session,
            )

            config_cls = _scorer_v2_config_class()
            v2_cfg = (
                scorer_v2_config
                if isinstance(scorer_v2_config, config_cls)
                else config_cls()
            )
            v2_cfg = _apply_scorer_v2_option_flags(
                v2_cfg,
                metal_coordination=bool(metal_coordination),
                keep_binding_waters=bool(keep_binding_waters),
            )
            if normalized_flex_residues is not None:
                v2_cfg, flex_support = _apply_flex_residues_config(
                    v2_cfg, normalized_flex_residues
                )
                if flex_support.get("session_keyword") and not flex_support.get(
                    "config_field"
                ):
                    flex_session_kwarg = list(normalized_flex_residues)
            (
                effective_metal_coordination,
                effective_keep_binding_waters,
            ) = _scorer_v2_effective_flags(
                v2_cfg,
                metal_coordination=bool(metal_coordination),
                keep_binding_waters=bool(keep_binding_waters),
            )
            want_ils = search_engine == "ils" or (
                search_engine is None
                and v2_cfg.hbond_mode == "nondirectional"
                and v2_cfg.w_elec == 0.0
            )
            if normalized_flex_residues is not None and not want_ils:
                raise DockingPipelineError(
                    "flex_residues_unsupported: flex_residues requires the "
                    "flagship v2 native ILS search path; fail-closed "
                    "(no silent ignore)",
                    error_code="flex_residues_unsupported",
                )
            if search_backend == "hip_ils" and not want_ils:
                raise DockingPipelineError(
                    "hip_ils_unavailable: search_backend='hip_ils' requires "
                    "the flagship v2 Rust ILS path (scorer_version='v2', "
                    "search_engine='ils'); fail-closed; no CPU fallback",
                    error_code="hip_ils_unavailable",
                )
            if want_ils:
                from betelgeuze_engine_v2.docking.torsion_tree import (
                    detect_nested_rotatable_bonds,
                )

                nested_topology = detect_nested_rotatable_bonds(ligand)
                use_rust_ils = True
                scorer_v2_session = ScorerV2Session(
                    receptor,
                    ligand,
                    pocket_definition["center"],
                    pocket_definition["size"],
                    rotors=nested_topology.as_p0_rotors_for_rigid_groups(),
                    config=v2_cfg,
                    **(
                        {"flex_residues": flex_session_kwarg}
                        if flex_session_kwarg is not None
                        else {}
                    ),
                )
                hard_objective = None
                soft_objective = None
            else:
                pocket_authenticated = build_pocket_definition(
                    pocket_definition,
                    source=str(pocket_definition.get("source", "")),
                )
                scoring_session = build_scoring_session(
                    receptor,
                    ligand,
                    pocket_authenticated,
                    charge_metadata={
                        **charge_metadata,
                        "receptor_crop": dict(receptor_crop),
                    },
                    crop_receptor=False,
                )
                large_ring_rigid_fallback = bool(
                    getattr(scoring_session, "large_ring_rigid_fallback", False)
                )
                large_ring_fallback_reason = str(
                    getattr(scoring_session, "fallback_reason", "") or ""
                )
                scorer_v2_session = ScorerV2Session(
                    receptor,
                    ligand,
                    pocket_definition["center"],
                    pocket_definition["size"],
                    rotors=rotors,
                    config=v2_cfg,
                    **(
                        {"flex_residues": flex_session_kwarg}
                        if flex_session_kwarg is not None
                        else {}
                    ),
                )
                hard_objective = (
                    scorer_v2_session.build_objective(soft_core=False)
                    if refine
                    else None
                )
                soft_objective = (
                    scorer_v2_session.build_objective(soft_core=True)
                    if refine
                    else None
                )
        else:
            pocket_authenticated = build_pocket_definition(
                pocket_definition,
                source=str(pocket_definition.get("source", "")),
            )
            scoring_session = build_scoring_session(
                receptor,
                ligand,
                pocket_authenticated,
                charge_metadata={
                    **charge_metadata,
                    "receptor_crop": dict(receptor_crop),
                },
                crop_receptor=False,
            )
            large_ring_rigid_fallback = bool(
                getattr(scoring_session, "large_ring_rigid_fallback", False)
            )
            large_ring_fallback_reason = str(
                getattr(scoring_session, "fallback_reason", "") or ""
            )
            hard_objective = (
                build_chemistry_objective(scoring_session) if refine else None
            )
            soft_objective = (
                build_soft_core_chemistry_objective(scoring_session) if refine else None
            )
        timings["scoring_setup"] = time.perf_counter() - phase
        if use_scorer_v2 and scorer_v2_session is not None:
            if normalized_flex_residues is not None:
                try:
                    flex_sidechain_summary = (
                        scorer_v2_session.flex_residue_summary()
                    )
                except Exception:
                    flex_sidechain_summary = None
            if (
                effective_metal_coordination
                or effective_keep_binding_waters
            ):
                physics_sites_summary = _physics_sites_metadata(
                    scorer_v2_session,
                    receptor,
                    metal_coordination=bool(
                        effective_metal_coordination
                    ),
                    keep_binding_waters=bool(
                        effective_keep_binding_waters
                    ),
                )

        if candidate_reevaluation_pool_mode is not None and not (
            use_rust_ils
            and scorer_v2_session is not None
            and nested_topology is not None
        ):
            raise DockingPipelineError(
                "candidate_reevaluation_unsupported: requires the CPU "
                "scorer_version='v2' Rust ILS fast path with a nested torsion "
                "tree; fail-closed (no legacy fallback)",
                error_code="candidate_reevaluation_unsupported",
            )

        # Fast-path Step 3 Rust Native Nested Torsion Tree + 3D Grid Multithreaded ILS
        if use_rust_ils and scorer_v2_session is not None and nested_topology is not None:
            import os
            import numpy as np
            import betelgeuze_engine_v2_native as _native_v2
            from betelgeuze_engine_v2.docking.p0_validity.stereochemistry import (
                derive_stereochemistry_reference,
            )
            from betelgeuze_engine_v2.docking.torsion_tree import (
                has_flexible_nonaromatic_ring,
            )

            phase = time.perf_counter()
            ref_smiles = ""
            ref_profile = None
            try:
                ref_profile = derive_stereochemistry_reference(
                    ligand_original, orig_ligand_coordinates
                )
                ref_smiles = str(ref_profile.get("reference_isomeric_smiles", ""))
            except Exception:
                ref_profile = None
                ref_smiles = ""

            # Step 3 Core 3: Never run multi-conformer ETKDG for acyclic rotatable bonds.
            # Only optionally generate up to 2 lightweight ring-puckering conformers
            # (strictly deterministic: <= 2 attempts, no wall-clock cutoff) if a
            # flexible non-aromatic ring exists.
            flex_ring = (
                int(max_conformers) > 1 and has_flexible_nonaromatic_ring(ligand)
            )
            if flex_ring:
                from betelgeuze_app.docking_conformers import (
                    generate_lightweight_ring_conformers,
                )

                try:
                    conformer_coordinates, conformer_summary = (
                        generate_lightweight_ring_conformers(
                            ligand,
                            ligand_coordinates,
                            max_conformers=min(3, int(max_conformers)),
                            seed=SEARCH_SEED,
                            max_attempts=2,
                            time_budget_sec=None,
                        )
                    )
                except Exception as exc:
                    conformer_coordinates = [
                        np.ascontiguousarray(
                            to_numpy(ligand_coordinates, dtype=np.float64)
                        ).copy()
                    ]
                    conformer_summary = {
                        "method": "ils_single_input_fallback",
                        "selected": 1,
                        "fallback_reason": f"{type(exc).__name__}: {exc}",
                        "stereochemistry_reference_smiles": ref_smiles,
                        "scientifically_validated": False,
                        "claim_safe": False,
                    }
            else:
                conformer_coordinates = [
                    np.ascontiguousarray(
                        to_numpy(ligand_coordinates, dtype=np.float64)
                    ).copy()
                ]
                conformer_summary = {
                    "method": "ils_direct_input_single_conformer",
                    "requested": 1,
                    "generated": 1,
                    "selected": 1,
                    "rdkit_used": False,
                    "flexible_nonaromatic_ring": False,
                    "stereochemistry_reference_smiles": ref_smiles,
                    "scientifically_validated": False,
                    "claim_safe": False,
                }
            timings["conformers"] = time.perf_counter() - phase

            # Determine deterministic thread count honoring RAYON_NUM_THREADS
            if ils_thread_count is not None:
                eff_threads = max(1, min(64, int(ils_thread_count)))
            else:
                env_thr = os.environ.get("RAYON_NUM_THREADS", "").strip()
                if env_thr.isdigit() and int(env_thr) >= 1:
                    eff_threads = max(1, min(64, int(env_thr)))
                else:
                    eff_threads = max(1, min(4, int(os.cpu_count() or 4)))

            hip_runner: Any | None = None
            hip_probe: dict[str, Any] | None = None
            if search_backend == "hip_ils":
                _hip_module, hip_runner, hip_probe = _load_hip_ils_provider(
                    guided_seeds=bool(guided_seeds)
                )

            if guided_seeds:
                if search_backend != "hip_ils" and not _native_binding_supports_guided_seeds(
                    _native_v2.run_rust_ils_docking
                ):
                    raise RuntimeError(
                        "installed betelgeuze_engine_v2_native.run_rust_ils_docking "
                        "does not support guided_seeds; rebuild the Wave 3 native "
                        "binding or disable guided_seeds"
                    )
                from betelgeuze_engine_v2.docking.guided_anchors import (
                    extract_guided_anchors,
                    guided_seed_tuples,
                )

                guided_phase = time.perf_counter()
                guided_payload = extract_guided_anchors(
                    ligand,
                    receptor,
                    ligand_coordinates=ligand_coordinates,
                    receptor_coordinates=receptor_coordinates,
                    pocket_center=pocket_definition["center"],
                    pocket_size=pocket_definition["size"],
                )
                guided_seed_tuples(guided_payload)
                timings["guided_seeds"] = time.perf_counter() - guided_phase

            native_supports_grid_precision = _callable_accepts_keyword(
                _native_v2.run_rust_ils_docking, "grid_precision"
            )
            native_supports_grid_cache = _callable_accepts_keyword(
                _native_v2.run_rust_ils_docking, "receptor_grid_cache"
            )
            native_supports_trace = trace_state is not None and _callable_accepts_keyword(
                _native_v2.run_rust_ils_docking, "trace"
            )
            if search_backend == "rust_ils":
                if trace_state is not None and not native_supports_trace:
                    raise DockingPipelineError(
                        "trace_unavailable: installed native "
                        "run_rust_ils_docking does not support trace; "
                        "rebuild the native extension or set trace=False",
                        error_code="trace_unavailable",
                    )
                if grid_precision != "f64" and not native_supports_grid_precision:
                    raise DockingPipelineError(
                        "grid_precision_unsupported: installed native "
                        "run_rust_ils_docking does not support grid_precision; "
                        "fail-closed",
                        error_code="grid_precision_unsupported",
                    )
                if receptor_grid_cache is not None and not native_supports_grid_cache:
                    raise DockingPipelineError(
                        "receptor_grid_cache_unavailable: installed native "
                        "run_rust_ils_docking does not support "
                        "receptor_grid_cache; fail-closed",
                        error_code="receptor_grid_cache_unavailable",
                    )
            if search_backend == "hip_ils" and hip_runner is not None:
                for option_name, requested_value in (
                    ("metal_coordination", effective_metal_coordination),
                    ("keep_binding_waters", effective_keep_binding_waters),
                ):
                    if requested_value and not _callable_accepts_keyword(
                        hip_runner, option_name
                    ):
                        raise DockingPipelineError(
                            "hip_ils_unavailable: HIP ILS provider "
                            f"run_hip_ils_docking does not accept {option_name!r}; "
                            "fail-closed; no CPU fallback",
                            error_code="hip_ils_unavailable",
                        )
            if receptor_grid_cache is not None:
                grid_cache_key_value = _grid_cache_key(
                    receptor_sha256=inputs_sha256.get("receptor"),
                    pocket_center=pocket_definition["center"],
                    pocket_size=pocket_definition["size"],
                    scorer_config=v2_cfg,
                    grid_precision=str(grid_precision),
                    grid_spacing=float(ils_grid_spacing),
                    grid_margin=3.0,
                    thread_count=int(eff_threads),
                    metal_coordination=bool(effective_metal_coordination),
                    keep_binding_waters=bool(effective_keep_binding_waters),
                    receptor_cleaning_mode=receptor_cleaning_mode,
                    receptor_altloc_policy=resolved_altloc_policy,
                    receptor_connectivity_policy=resolved_connectivity_policy,
                )
                native_grid_cache = _resolve_native_grid_cache(
                    receptor_grid_cache,
                    cache_key=grid_cache_key_value,
                    scorer_ctx=scorer_v2_session._native,
                    spacing=float(ils_grid_spacing),
                    margin=3.0,
                    grid_precision=str(grid_precision),
                    thread_count=int(eff_threads),
                )

            phase = time.perf_counter()
            n_conf = len(conformer_coordinates)
            grid_build_ms_total = 0.0
            ils_mc_bfgs_ms_total = 0.0
            exact_polish_ms_total = 0.0
            total_mc_evals = 0
            all_rust_poses: list[dict[str, Any]] = []
            last_ils_meta: dict[str, Any] = {}
            for c_idx, c_tensor in enumerate(conformer_coordinates):
                # Full exhaustiveness on validated input #0; bounded secondary budget on extra ring conformers
                conf_exh = (
                    int(ils_exhaustiveness)
                    if c_idx == 0
                    else max(8, int(ils_exhaustiveness) // 2)
                )
                ref_np = np.ascontiguousarray(
                    to_numpy(c_tensor, dtype=np.float64), dtype=np.float64
                )
                conformer_seed = int(SEARCH_SEED) + c_idx * 7919
                common_native_kwargs = {
                    "master_seed": conformer_seed,
                    "exhaustiveness": conf_exh,
                    "mc_steps": int(ils_mc_steps),
                    "grid_spacing": float(ils_grid_spacing),
                    "grid_margin": 3.0,
                    "n_polish": int(ils_n_polish),
                    "cluster_rmsd": 1.0,
                    "thread_count": eff_threads,
                    "mc_bfgs_iters": 30,
                    "polish_bfgs_iters": 120 if refine else 1,
                }
                if trace_state is not None:
                    trace_state.seeds.append(conformer_seed)
                    trace_state.add_stage(
                        stage="search_input",
                        event_type="search",
                        conformer_index=c_idx,
                        seed=conformer_seed,
                        parent_id="input",
                        coordinates=_trace_coordinates(ref_np),
                        metadata={
                            "backend": str(search_backend),
                            "exhaustiveness": int(conf_exh),
                            "mc_steps": int(ils_mc_steps),
                            "n_polish": int(ils_n_polish),
                            "cluster_rmsd": 1.0,
                        },
                    )
                if search_backend == "hip_ils":
                    assert hip_runner is not None
                    hip_kwargs: dict[str, Any] = {
                        **common_native_kwargs,
                        "scorer_v2_session": scorer_v2_session,
                        "grid_precision": str(grid_precision),
                        "receptor_grid_cache": native_grid_cache,
                    }
                    if _callable_accepts_keyword(
                        hip_runner, "metal_coordination"
                    ):
                        hip_kwargs["metal_coordination"] = bool(
                            effective_metal_coordination
                        )
                    if _callable_accepts_keyword(
                        hip_runner, "keep_binding_waters"
                    ):
                        hip_kwargs["keep_binding_waters"] = bool(
                            effective_keep_binding_waters
                        )
                    if guided_seeds:
                        assert guided_payload is not None
                        hip_kwargs["guided_seeds"] = [
                            [float(value) for value in seed]
                            for seed in guided_payload["seeds"]
                        ]
                    ils_res = hip_runner(
                        scorer_v2_session._native,
                        ref_np,
                        list(nested_topology.heavy_mask),
                        list(nested_topology.bonds),
                        list(nested_topology.rotatable_bonds),
                        **hip_kwargs,
                    )
                else:
                    native_kwargs: dict[str, Any] = dict(common_native_kwargs)
                    if native_supports_grid_precision:
                        native_kwargs["grid_precision"] = str(grid_precision)
                    if native_grid_cache is not None:
                        native_kwargs["receptor_grid_cache"] = native_grid_cache
                    if guided_seeds:
                        assert guided_payload is not None
                        native_kwargs["guided_seeds"] = [
                            [float(value) for value in seed]
                            for seed in guided_payload["seeds"]
                        ]
                    if trace_state is not None:
                        native_kwargs["trace"] = True
                        native_kwargs["trace_max_events"] = int(
                            trace_state.max_events
                        )
                    ils_res = _native_v2.run_rust_ils_docking(
                        scorer_v2_session._native,
                        ref_np,
                        list(nested_topology.heavy_mask),
                        list(nested_topology.bonds),
                        list(nested_topology.rotatable_bonds),
                        **native_kwargs,
                    )
                if not isinstance(ils_res, Mapping):
                    raise DockingPipelineError(
                        (
                            "hip_ils_invalid_result: "
                            if search_backend == "hip_ils"
                            else "native_ils_invalid_result: "
                        )
                        + "ILS backend returned a non-mapping result; "
                        "fail-closed",
                        error_code=(
                            "hip_ils_invalid_result"
                            if search_backend == "hip_ils"
                            else "native_ils_invalid_result"
                        ),
                    )
                if search_backend == "hip_ils":
                    missing_ils_keys = [
                        key
                        for key in (
                            "grid_build_ms",
                            "ils_mc_bfgs_ms",
                            "exact_polish_ms",
                            "total_mc_evals",
                            "poses",
                        )
                        if key not in ils_res
                    ]
                    if missing_ils_keys:
                        raise DockingPipelineError(
                            "hip_ils_invalid_result: HIP ILS provider result "
                            f"missing keys {missing_ils_keys}; "
                            "fail-closed",
                            error_code="hip_ils_invalid_result",
                        )
                grid_hit = bool(ils_res.get("grid_cache_hit", False))
                if grid_hit:
                    grid_cache_hits += 1
                else:
                    grid_cache_misses += 1
                if ils_res.get("grid_precision"):
                    resolved_grid_precision = str(ils_res["grid_precision"])
                grid_build_ms_total += float(ils_res.get("grid_build_ms", 0.0))
                ils_mc_bfgs_ms_total += float(
                    ils_res.get("ils_mc_bfgs_ms", 0.0)
                )
                exact_polish_ms_total += float(
                    ils_res.get("exact_polish_ms", 0.0)
                )
                total_mc_evals += int(ils_res.get("total_mc_evals", 0))
                if guided_seeds:
                    guided_native_seed_count = max(
                        guided_native_seed_count,
                        int(
                            ils_res.get(
                                "guided_seed_count",
                                len(guided_payload["seeds"])
                                if guided_payload is not None
                                else 0,
                            )
                        ),
                    )
                last_ils_meta = dict(ils_res)
                if trace_state is not None and search_backend == "rust_ils":
                    trace_state.record_native_trace(
                        ils_res, conformer_index=c_idx, seed=conformer_seed
                    )
                for pose in ils_res.get("poses", []):
                    pose["conformer_index"] = c_idx
                    all_rust_poses.append(pose)

            if trace_state is not None and trace_state.fast_path:
                trace_state.search_metadata = {
                    "engine": "rust_ils",
                    "backend": "rust_torsion_tree_3d_grid_ils",
                    "master_seed_base": int(SEARCH_SEED),
                    "conformer_count": int(n_conf),
                    "conformer_seeds": list(trace_state.seeds),
                    "exhaustiveness_requested": int(ils_exhaustiveness),
                    "mc_steps_per_worker": int(
                        last_ils_meta.get("mc_steps_per_worker", 0) or 0
                    ),
                    "n_polish": int(ils_n_polish),
                    "cluster_rmsd": 1.0,
                    "grid_spacing": float(ils_grid_spacing),
                    "grid_margin": 3.0,
                    "grid_precision": str(resolved_grid_precision),
                    "grid_dims": list(last_ils_meta.get("grid_dims", []) or []),
                    "grid_n_lig_types": int(
                        last_ils_meta.get("grid_n_lig_types", 0) or 0
                    ),
                    "thread_count": int(eff_threads),
                    "total_mc_evals": int(total_mc_evals),
                }

            # Merge multi-conformer pools deterministically & keep top ils_n_polish unique basins
            all_rust_poses.sort(
                key=lambda p: (
                    float(p["total_score"]),
                    int(p["conformer_index"]),
                    int(p["worker_id"]),
                    int(p["step_id"]),
                )
            )
            if n_conf > 1:
                heavy_idx_arr = [
                    i for i, h in enumerate(nested_topology.heavy_mask) if h
                ]
                deduped: list[dict[str, Any]] = []
                selected_indices: list[int] | None = None
                try:
                    heavy_coords = np.asarray(
                        [
                            np.asarray(
                                p["coordinates"], dtype=np.float64
                            )[heavy_idx_arr]
                            for p in all_rust_poses
                        ],
                        dtype=np.float64,
                    )
                    selected_indices = _native_dedup_rmsd_filter(
                        heavy_coords,
                        0.75,
                        int(ils_n_polish),
                    )
                except Exception:
                    selected_indices = None
                if selected_indices is not None:
                    deduped = [
                        all_rust_poses[index]
                        for index in selected_indices
                        if 0 <= index < len(all_rust_poses)
                    ]
                else:
                    for p in all_rust_poses:
                        if len(deduped) >= int(ils_n_polish):
                            break
                        c_h = np.asarray(
                            p["coordinates"], dtype=np.float64
                        )[heavy_idx_arr]
                        if all(
                            float(
                                np.sqrt(
                                    np.mean(
                                        np.sum(
                                            (
                                                c_h
                                                - np.asarray(
                                                    d["coordinates"],
                                                    dtype=np.float64,
                                                )[heavy_idx_arr]
                                            )
                                            ** 2,
                                            axis=1,
                                        )
                                    )
                                )
                            )
                            >= 0.75
                            for d in deduped
                        ):
                            deduped.append(p)
                selected_rust_poses = deduped or all_rust_poses[: int(ils_n_polish)]
            else:
                selected_rust_poses = all_rust_poses[: int(ils_n_polish)]

            timings["search"] = time.perf_counter() - phase
            timings["grid_build"] = grid_build_ms_total / 1000.0
            timings["ils_mc_bfgs"] = ils_mc_bfgs_ms_total / 1000.0
            timings["exact_polish"] = exact_polish_ms_total / 1000.0
            timings["batch_scoring"] = 0.0
            if normalized_flex_residues is not None:
                if scorer_v2_session is None:
                    raise DockingPipelineError(
                        "flex_residues_unsupported: flex_residues requires a "
                        "prepared ScorerV2Session; fail-closed",
                        error_code="flex_residues_unsupported",
                    )
                (
                    selected_rust_poses,
                    flex_joint_result,
                    flex_joint_elapsed,
                    flex_refinement_summary,
                ) = _joint_refine_flex_poses(
                    scorer_v2_session,
                    selected_rust_poses,
                    normalized_flex_residues,
                )
                timings["flex_joint_refine"] = float(flex_joint_elapsed)
                if flex_sidechain_summary is None:
                    try:
                        flex_sidechain_summary = (
                            scorer_v2_session.flex_residue_summary()
                        )
                    except Exception:
                        flex_sidechain_summary = None
            if guided_seeds and guided_payload is not None:
                guided_seed_summary = {
                    **guided_payload,
                    "enabled": True,
                    "native_guided_seed_count": int(guided_native_seed_count),
                    "timings_sec": float(timings.get("guided_seeds", 0.0)),
                    "claim_safe": False,
                    "calibrated": False,
                    "scientifically_validated": False,
                }

            phase = time.perf_counter()
            receptor_validity_roles = _receptor_validity_roles(receptor)
            evaluated = []
            full_pose_coords: list[np.ndarray] = []
            for order, pose in enumerate(selected_rust_poses, start=1):
                coords_np = np.ascontiguousarray(
                    np.asarray(pose["coordinates"], dtype=np.float64)
                )
                output_coordinates = np.ascontiguousarray(
                    coords_np[:orig_ligand_count].copy()
                )
                full_pose_coords.append(coords_np.copy())
                validity_receptor_coordinates = receptor_coordinates
                if normalized_flex_residues is not None:
                    flex_atom_indices = list(
                        (flex_joint_result or {}).get(
                            "flex_atom_indices", []
                        )
                        or []
                    )
                    pose_flex_coords = pose.get("flex_coordinates")
                    if (
                        flex_atom_indices
                        and isinstance(pose_flex_coords, (list, tuple))
                        and len(pose_flex_coords) == len(flex_atom_indices)
                    ):
                        validity_receptor_coordinates = np.asarray(
                            receptor_coordinates, dtype=np.float64
                        ).copy()
                        for flex_index, xyz in zip(
                            flex_atom_indices, pose_flex_coords
                        ):
                            idx = int(flex_index)
                            if 0 <= idx < validity_receptor_coordinates.shape[0]:
                                validity_receptor_coordinates[idx] = [
                                    float(v) for v in xyz
                                ]
                diagnostic = diagnose_pose(
                    output_coordinates,
                    orig_ligand_elements,
                    validity_receptor_coordinates,
                    receptor_elements,
                    receptor_roles=receptor_validity_roles,
                    bond_pairs=orig_ligand_bond_pairs,
                    algorithm="sparse",
                    reference_ligand_system=ligand_original,
                    reference_ligand_coordinates=orig_ligand_coordinates,
                    reference_stereochemistry_profile=ref_profile,
                )
                evaluated_item: dict[str, Any] = {
                    "candidate_id": f"ils_{order:03d}_c{pose['conformer_index']}_w{pose['worker_id']}",
                    "proposal_index": order - 1,
                    "search_rank": order,
                    "search_score": float(pose["grid_energy"]),
                    "score": float(pose["total_score"]),
                    "score_terms": dict(pose["score_terms"]),
                    "rotor_count": int(nested_topology.n_rot),
                    "refined": bool(refine),
                    "refinement": {
                        "status": "converged",
                        "backend": "rust_torsion_tree_bfgs_exact_v2",
                        "rotor_count": int(nested_topology.n_rot),
                        "polish_evals": int(pose["polish_evals"]),
                        "grid_energy": float(pose["grid_energy"]),
                        "rejected_by_greedy_guard": False,
                    },
                    "position": [float(v) for v in pose["translation"]],
                    "quaternion": [float(v) for v in pose["quaternion"]],
                    "coordinates": output_coordinates.tolist(),
                    "validity": _validity_payload(diagnostic),
                    "interactions": {},
                }
                if normalized_flex_residues is not None:
                    evaluated_item.update(_flex_pose_payload_fields(pose))
                    evaluated_item.setdefault(
                        "flex_initial_score",
                        float(pose.get("initial_score", evaluated_item["score"])),
                    )
                    evaluated_item.setdefault(
                        "flex_refined_score",
                        float(pose.get("refined_score", evaluated_item["score"])),
                    )
                    evaluated_item["refinement"][
                        "backend"
                    ] = "rust_torsion_tree_bfgs_exact_v2+flex_sidechain_joint_refine"
                    evaluated_item["refinement"]["flex_joint_refine"] = {
                        "enabled": True,
                        "iterations": int(pose.get("refine_iterations", 0)),
                        "accepted_updates": int(
                            pose.get("refine_accepted_updates", 0)
                        ),
                        "initial_score": float(
                            evaluated_item["flex_initial_score"]
                        ),
                        "refined_score": float(
                            evaluated_item["flex_refined_score"]
                        ),
                        "geometry_validation": dict(
                            pose.get("geometry_validation", {}) or {}
                        ),
                    }
                if trace_state is not None:
                    trace_state.register_candidate(
                        evaluated_item["candidate_id"], pose
                    )
                evaluated.append(evaluated_item)
            timings["p0_validity"] = time.perf_counter() - phase
            timings["evaluate"] = timings["p0_validity"]

            if effective_rescorer_r2_enabled:
                phase = time.perf_counter()
                from betelgeuze_engine_v2.docking.rescorer_r2 import (
                    FEATURE_NAMES as _R2_FEATURE_NAMES,
                    R2ComplexContext as _R2ComplexContext,
                    compute_pose_raw_features as _compute_r2_raw_features,
                    load_rescorer_r2_model as _load_r2_model,
                    normalize_complex_features as _normalize_r2_features,
                )

                r2_ctx = _R2ComplexContext.from_prepared(
                    receptor,
                    ligand,
                    scorer_v2_session,
                    ligand_reference_coordinates=ligand.coordinates_np[0],
                )
                raw_feature_dicts = []
                for item, full_coords in zip(evaluated, full_pose_coords):
                    raw_feature_dicts.append(
                        _compute_r2_raw_features(
                            r2_ctx,
                            np.asarray(full_coords, dtype=np.float64),
                            item["score_terms"],
                        )
                    )
                valid_flags = [
                    bool(item["validity"].get("valid")) for item in evaluated
                ]
                feature_matrix = _normalize_r2_features(
                    raw_feature_dicts, valid_flags
                )
                r2_model = _load_r2_model(rescorer_r2_model)
                delta_scores = (
                    r2_model.predict(feature_matrix)
                    if r2_model is not None
                    else None
                )
                combined_scores = (
                    _combined_rescore_scores(evaluated, delta_scores)
                    if delta_scores is not None
                    else None
                )
                for index, item in enumerate(evaluated):
                    raw = raw_feature_dicts[index]
                    item["rescorer_r2_features"] = [
                        float(v) for v in feature_matrix[index]
                    ]
                    item["e_internal_total"] = float(
                        item["score_terms"].get("internal", 0.0) or 0.0
                    )
                    item["e_internal_repulsive_only"] = float(
                        raw["E_int_repulsive_only"]
                    )
                    if delta_scores is not None:
                        item["rescore_delta"] = float(delta_scores[index])
                        if combined_scores is not None:
                            item["rescore_score"] = float(
                                combined_scores[index]
                            )
                        else:
                            item["rescore_score"] = float(
                                item["score"] + delta_scores[index]
                            )
                timings["rescorer_r2"] = time.perf_counter() - phase
                if delta_scores is not None:
                    _sort_poses_native(
                        evaluated, score_key="rescore_score"
                    )
                else:
                    _sort_poses_native(evaluated)
                rescorer_r2_summary = {
                    "enabled": True,
                    "model_applied": r2_model is not None,
                    "feature_dim": len(_R2_FEATURE_NAMES),
                    "feature_names": list(_R2_FEATURE_NAMES),
                    "overhead_sec": float(timings["rescorer_r2"]),
                    "claim_safe": False,
                    "normalization": "valid_pool_median_centered_except_mmff_pool_min",
                }
                rescorer_r3_summary = {"enabled": False}
                if rescorer_r3_model is not None:
                    phase_r3 = time.perf_counter()
                    from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
                        build_pair_context as _build_r3_pair_context,
                        extract_pair_geometry as _extract_r3_pair_geometry,
                        load_rescorer_r3_model as _load_r3_model,
                    )

                    r3_model = _load_r3_model(rescorer_r3_model)
                    phase_ctx = time.perf_counter()
                    r3_pctx = _build_r3_pair_context(r2_ctx)
                    phase_feat = time.perf_counter()
                    r3_geoms = [
                        _extract_r3_pair_geometry(
                            r2_ctx,
                            r3_pctx,
                            np.asarray(
                                full_pose_coords[int(item["proposal_index"])],
                                dtype=np.float64,
                            ),
                        )
                        for item in evaluated
                    ]
                    phase_extract = time.perf_counter()
                    r3_r2_feats = np.asarray(
                        [
                            feature_matrix[int(item["proposal_index"])]
                            for item in evaluated
                        ],
                        dtype=np.float32,
                    )
                    r3_deltas = (
                        r3_model.predict_geometry(
                            r3_geoms, r2_features=r3_r2_feats
                        )
                        if r3_model is not None
                        else None
                    )
                    phase_infer = time.perf_counter()
                    if r3_deltas is not None:
                        r3_anchor = str(getattr(r3_model, "anchor", "e_v040"))
                        for item, r3_delta in zip(evaluated, r3_deltas):
                            if r3_anchor == "b0":
                                anchor_score = float(item.get("score", 0.0))
                            else:
                                anchor_score = float(
                                    item.get("rescore_score", item.get("score", 0.0))
                                )
                            item["rescorer_r3_delta"] = float(r3_delta)
                            item["rescorer_r3_score"] = anchor_score + float(r3_delta)
                        _sort_poses_native(
                            evaluated, score_key="rescorer_r3_score"
                        )
                    timings["rescorer_r3_context"] = phase_ctx - phase_r3
                    timings["rescorer_r3_extract"] = phase_extract - phase_ctx
                    timings["rescorer_r3_infer"] = phase_infer - phase_extract
                    timings["rescorer_r3_pair_nn"] = phase_infer - phase_r3
                    timings["rescorer_total"] = float(
                        timings["rescorer_r2"] + timings["rescorer_r3_pair_nn"]
                    )
                    rescorer_r3_summary = {
                        "enabled": True,
                        "model_applied": r3_model is not None,
                        "claim_safe": False,
                        "alpha_max": float(getattr(r3_model, "alpha_max", 5.0)),
                        "normalization": str(
                            getattr(r3_model, "normalization", "sqrt_n_heavy")
                        ),
                        "n_members": int(getattr(r3_model, "n_members", 0)),
                        "params_per_member": list(
                            getattr(r3_model, "member_param_counts", [])
                        ),
                        "timings_sec": {
                            "context": float(timings["rescorer_r3_context"]),
                            "extract": float(timings["rescorer_r3_extract"]),
                            "infer": float(timings["rescorer_r3_infer"]),
                            "total": float(timings["rescorer_r3_pair_nn"]),
                            "total_rescoring": float(timings["rescorer_total"]),
                        },
                    }
            else:
                rescorer_r2_summary = {"enabled": False}
                rescorer_r3_summary = {"enabled": False}
                _sort_poses_native(evaluated)
            all_evaluated_count = len(evaluated)
            baseline_selection_started = time.perf_counter()
            evaluated_top = evaluated[: min(top_k, len(evaluated))]
            baseline_selection_wall_seconds = max(
                0.0,
                float(time.perf_counter() - baseline_selection_started),
            )
            if trace_state is not None:
                # The slice shares pose dictionaries with evaluated. Snapshot
                # selection before relaxation rewrites coordinates and validity.
                trace_state.record_evaluated(evaluated, evaluated_top)
            if post_relax:
                from betelgeuze_engine_v2.docking.post_relax import (
                    run_post_relax_top_k,
                )

                post_phase = time.perf_counter()
                if (
                    ligand.atom_count == orig_ligand_count
                    and ligand_original.atom_count == orig_ligand_count
                ):
                    post_charge_atoms = ligand.atoms
                else:
                    post_charge_atoms = ligand_original.atoms
                post_charges = [
                    float(atom.partial_charge_e)
                    if getattr(atom, "partial_charge_e", None) is not None
                    else float(getattr(atom, "formal_charge", 0))
                    for atom in post_charge_atoms
                ]
                if len(post_charges) != orig_ligand_count:
                    post_charges = [
                        float(getattr(atom, "formal_charge", 0))
                        for atom in ligand_original.atoms
                    ]
                post_scorer_and_grad = None
                if (
                    scorer_v2_session is not None
                    and ligand.atom_count == orig_ligand_count
                ):
                    def _post_relax_scorer_and_grad(
                        coordinates: Any,
                        _session: Any = scorer_v2_session,
                    ) -> tuple[float, np.ndarray]:
                        return _session.score_and_grad(
                            np.asarray(coordinates, dtype=np.float64),
                            soft_core=False,
                        )

                    post_scorer_and_grad = _post_relax_scorer_and_grad

                def _post_relax_validity(
                    coordinates: np.ndarray,
                ) -> dict[str, Any]:
                    diagnostic = diagnose_pose(
                        coordinates,
                        orig_ligand_elements,
                        receptor_coordinates,
                        receptor_elements,
                        receptor_roles=receptor_validity_roles,
                        bond_pairs=orig_ligand_bond_pairs,
                        algorithm="sparse",
                        reference_ligand_system=ligand_original,
                        reference_ligand_coordinates=orig_ligand_coordinates,
                        reference_stereochemistry_profile=ref_profile,
                    )
                    return _validity_payload(diagnostic)

                post_ligand_bonds = [
                    {
                        "atom_i": int(bond.atom_i),
                        "atom_j": int(bond.atom_j),
                        "order": float(bond.order),
                        "aromatic": bool(bond.aromatic),
                    }
                    for bond in ligand_original.bonds
                ]
                post_formal_charges = [
                    int(atom.formal_charge) for atom in ligand_original.atoms
                ]
                post_payload = run_post_relax_top_k(
                    evaluated_top,
                    ligand_atom_count=orig_ligand_count,
                    ligand_elements=orig_ligand_elements,
                    ligand_charges=post_charges,
                    receptor_coordinates=receptor_coordinates,
                    receptor_elements=receptor_elements,
                    validity_evaluator=_post_relax_validity,
                    scorer_and_grad=post_scorer_and_grad,
                    # Covalent topology/orders + formal charges for chemistry-
                    # preserving relaxation and the strict geometry gate;
                    # rings/chirality are derived deterministically from this
                    # topology and the reference pose coordinates.
                    ligand_bonds=post_ligand_bonds,
                    ligand_bond_pairs=orig_ligand_bond_pairs,
                    ligand_formal_charges=post_formal_charges,
                )
                timings["post_relax"] = time.perf_counter() - post_phase
                post_payload["timings_sec"] = float(timings["post_relax"])
                post_relax_summary = post_payload
            r4_call_records: list[dict[str, Any]] | None = (
                [] if trace_state is not None else None
            )
            if resolved_rescorer_model == "r4":
                if r2_ctx is None:
                    raise _r4_rescorer_error(
                        "R2ComplexContext unavailable for R4-PoseVS"
                    )
                if candidate_reevaluation_pool_mode is None:
                    rescorer_r4_summary = _apply_r4_to_selected_poses(
                        evaluated_top,
                        full_pose_coords=full_pose_coords,
                        r2_ctx=r2_ctx,
                        call_records=r4_call_records,
                    )
                    rescorer_r4_csv_path = _write_rescorer_r4_summary_csv(
                        out_path / "rescorer_r4_summary.csv",
                        evaluated_top,
                    )
                else:
                    reevaluation_started = time.perf_counter()
                    mode = candidate_reevaluation_pool_mode
                    available_count = len(evaluated)
                    requested_count = (
                        available_count if mode == "all" else int(mode)
                    )
                    pool_size = (
                        available_count
                        if mode == "all"
                        else min(int(mode), available_count)
                    )
                    selected_pool = list(evaluated[:pool_size])
                    pool_ids = [
                        str(item.get("candidate_id", ""))
                        for item in selected_pool
                    ]
                    duplicate_ids = sorted(
                        candidate_id
                        for candidate_id, count in Counter(pool_ids).items()
                        if count > 1
                    )
                    r4_pool_errors: dict[str, str] = {}
                    r4_pool_seconds = 0.0
                    r4_pool_meta: dict[str, Any] = {
                        "pool_input_ids": list(pool_ids),
                        "r4_call_candidate_ids": [],
                        "r4_scored_candidate_ids": [],
                        "r4_reused_candidate_ids": [],
                        "r4_failed_candidate_ids": [],
                        "duplicate_candidate_ids": list(duplicate_ids),
                        "r4_load_failed": False,
                        "r4_load_error": None,
                        "r4_rejected_raw_outputs": {},
                    }
                    pre_scoring_failure: str | None = None
                    if (
                        candidate_reevaluation_two_layer_logging
                        and len(selected_pool) > 32
                    ):
                        pre_scoring_failure = (
                            "pool_total_candidates_exceeds_32_contract"
                        )
                        r4_pool_meta["r4_call_candidate_ids"] = []
                        r4_pool_meta["r4_attempted_candidate_ids"] = []
                        r4_pool_meta["r4_scored_candidate_ids"] = []
                        r4_pool_meta["r4_failed_candidate_ids"] = list(
                            pool_ids
                        )
                        r4_pool_seconds = 0.0
                        r4_pool_errors = {
                            candidate_id: pre_scoring_failure
                            for candidate_id in pool_ids
                        }
                    elif duplicate_ids:
                        pre_scoring_failure = (
                            "duplicate_candidate_ids_in_selected_pool: "
                            f"{duplicate_ids}"
                        )
                        r4_pool_meta["r4_failed_candidate_ids"] = list(
                            duplicate_ids
                        )
                        for candidate_id in duplicate_ids:
                            r4_pool_errors[candidate_id] = (
                                "duplicate candidate_id in selected R4 pool"
                            )
                    else:
                        scoring_pool = selected_pool
                        if candidate_reevaluation_two_layer_logging:
                            # R4 scoring scope is valid_candidates_only when
                            # opt-in two-layer logging is enabled.
                            scoring_pool = [
                                item
                                for item in selected_pool
                                if isinstance(item.get("validity"), Mapping)
                                and item.get("validity", {}).get("valid")
                                is True
                            ]
                        try:
                            if (
                                candidate_reevaluation_two_layer_logging
                                and not scoring_pool
                            ):
                                # No valid candidate means no physical R4
                                # response/call: keep zero timing and empty
                                # call/scored metadata without invoking the
                                # pool scorer at all.
                                r4_pool_errors = {}
                                r4_pool_meta["r4_call_candidate_ids"] = []
                                r4_pool_meta["r4_attempted_candidate_ids"] = []
                                r4_pool_meta["r4_scored_candidate_ids"] = []
                                r4_pool_meta["r4_failed_candidate_ids"] = []
                                r4_pool_seconds = 0.0
                            elif candidate_reevaluation_two_layer_logging:
                                (
                                    r4_pool_errors,
                                    r4_pool_meta,
                                    r4_pool_seconds,
                                ) = _score_r4_candidate_pool(
                                    scoring_pool,
                                    full_pose_coords=full_pose_coords,
                                    r2_ctx=r2_ctx,
                                    include_internal_components=True,
                                )
                            else:
                                (
                                    r4_pool_errors,
                                    r4_pool_meta,
                                    r4_pool_seconds,
                                ) = _score_r4_candidate_pool(
                                    scoring_pool,
                                    full_pose_coords=full_pose_coords,
                                    r2_ctx=r2_ctx,
                                )
                        except Exception as exc:  # noqa: BLE001
                            if (
                                isinstance(exc, DockingPipelineError)
                                and exc.error_code
                                == "logging_backend_unsupported_rust_fail_closed"
                            ):
                                raise
                            pre_scoring_failure = (
                                "r4_pool_scoring_exception: "
                                f"{type(exc).__name__}: {exc}"
                            )
                            reason = pre_scoring_failure
                            r4_pool_errors = {
                                candidate_id: reason
                                for candidate_id in pool_ids
                            }
                            r4_pool_meta["r4_failed_candidate_ids"] = list(
                                pool_ids
                            )
                            r4_pool_meta["r4_load_failed"] = True
                            r4_pool_meta["r4_load_error"] = reason
                    reevaluation_timings = {
                        "r4_pool_scoring_seconds": float(r4_pool_seconds),
                        "ledger_build_seconds": 0.0,
                    }
                    r4_pool_meta_output = dict(r4_pool_meta)
                    rejected_raw_outputs = r4_pool_meta.get(
                        "r4_rejected_raw_outputs"
                    )
                    if isinstance(rejected_raw_outputs, Mapping):
                        sanitized_raw_outputs: dict[str, Any] = {}
                        for raw_candidate_id, raw_output in (
                            rejected_raw_outputs.items()
                        ):
                            if isinstance(raw_output, Mapping):
                                sanitized_raw_outputs[
                                    str(raw_candidate_id)
                                ] = {
                                    str(key): (
                                        f"non_finite:{value!r}"
                                        if isinstance(value, float)
                                        and not math.isfinite(value)
                                        else value
                                    )
                                    for key, value in raw_output.items()
                                }
                        r4_pool_meta_output["r4_rejected_raw_outputs"] = (
                            sanitized_raw_outputs
                        )
                    payload: dict[str, Any] | None = None
                    build_failure: str | None = None
                    if pre_scoring_failure is None:
                        try:
                            ledger_started = time.perf_counter()
                            payload = _build_candidate_reevaluation_payload(
                                evaluated,
                                pool=mode,
                                top_k=top_k,
                                r4_errors=r4_pool_errors,
                                timing=reevaluation_timings,
                                pose_score_only=(
                                    candidate_reevaluation_pose_score_only
                                ),
                            )
                            reevaluation_timings["ledger_build_seconds"] = float(
                                time.perf_counter() - ledger_started
                            )
                        except Exception as exc:  # noqa: BLE001
                            build_failure = (
                                "candidate_reevaluation_build_error: "
                                f"{type(exc).__name__}: {exc}"
                            )
                    failure_reason = pre_scoring_failure or build_failure
                    r4_accounting: dict[str, Any] | None = None
                    failure_type = (
                        "duplicate_candidate_ids"
                        if duplicate_ids
                        else "r4_pool_scoring_error"
                        if pre_scoring_failure is not None
                        else "candidate_reevaluation_build_error"
                        if build_failure is not None
                        else None
                    )
                    pose_incomplete_reasons: list[str] | None = None
                    if payload is not None:
                        pool_result = payload["pools"][0]
                        if candidate_reevaluation_pose_score_only:
                            # R-02 precedence: pose_score_coverage is computed
                            # over valid rows only; invalid-row r4_error
                            # diagnostics never flip valid-row coverage, while
                            # valid-row r4_error/missing/non-finite coverage
                            # drives fail-closed baseline substitution here.
                            incomplete = list(
                                pool_result.get(
                                    "pose_score_incomplete_reasons"
                                )
                                or []
                            )
                            if not pool_result.get(
                                "pose_score_ranking_complete"
                            ):
                                if not incomplete:
                                    incomplete.append(
                                        "pose_score_ranking_incomplete"
                                    )
                            if r4_pool_meta.get("r4_load_failed"):
                                incomplete.append("r4_runtime_unavailable")
                            if not pool_result.get("pose_score_selected_ids"):
                                incomplete.append("pose_score_selection_empty")
                            pose_incomplete_reasons = list(
                                dict.fromkeys(
                                    str(item) for item in incomplete
                                )
                            )
                            if incomplete:
                                failure_reason = "; ".join(
                                    pose_incomplete_reasons
                                )
                                failure_type = (
                                    "incomplete_pose_score_reevaluation"
                                )
                        else:
                            incomplete = list(
                                pool_result.get("incomplete_reasons") or []
                            )
                            if not pool_result.get(
                                "combined_ranking_complete"
                            ):
                                if not incomplete:
                                    incomplete.append(
                                        "combined_ranking_incomplete"
                                    )
                            if r4_pool_meta.get("r4_load_failed"):
                                incomplete.append("r4_runtime_unavailable")
                            if not pool_result.get("combined_selected_ids"):
                                incomplete.append("combined_selection_empty")
                            if incomplete:
                                failure_reason = "; ".join(
                                    dict.fromkeys(
                                        str(item) for item in incomplete
                                    )
                                )
                                failure_type = (
                                    "incomplete_candidate_reevaluation"
                                )
                    if failure_reason is not None and payload is None:
                        payload = _candidate_reevaluation_failure_payload(
                            mode=mode,
                            evaluated=evaluated,
                            selected_pool=selected_pool,
                            top_k=top_k,
                            failure_reason=failure_reason,
                            error_type=failure_type
                            or "candidate_reevaluation_failure",
                            error_message=failure_reason,
                            r4_errors=r4_pool_errors,
                            metadata=r4_pool_meta_output,
                            timing=reevaluation_timings,
                            base_payload=None,
                            pose_score_only=(
                                candidate_reevaluation_pose_score_only
                            ),
                            pose_incomplete_reasons=pose_incomplete_reasons,
                        )
                    selected_ids = []
                    by_candidate_id = {
                        str(item.get("candidate_id", "")): item
                        for item in evaluated
                    }
                    if failure_reason is None and payload is not None:
                        pool_result = payload["pools"][0]
                        selected_ids = list(
                            pool_result["pose_score_selected_ids"]
                            if candidate_reevaluation_pose_score_only
                            else pool_result["combined_selected_ids"]
                        )
                        expected_selected_count = min(top_k, available_count)
                        r4_accounting = _r4_accounting_fields(
                            r4_pool_meta,
                            selected_ids=selected_ids,
                            r4_selected_ids=selected_ids,
                        )
                        missing_ids = [
                            candidate_id
                            for candidate_id in selected_ids
                            if candidate_id not in by_candidate_id
                        ]
                        repeated_selected = sorted(
                            candidate_id
                            for candidate_id, count in Counter(
                                selected_ids
                            ).items()
                            if count > 1
                        )
                        outside_pool = [
                            candidate_id
                            for candidate_id in selected_ids
                            if candidate_id not in set(pool_ids)
                        ]
                        if (
                            missing_ids
                            or repeated_selected
                            or outside_pool
                            or pool_size < expected_selected_count
                            or len(selected_ids) != expected_selected_count
                            or not all(
                                r4_accounting["r4_count_checks"].values()
                            )
                            or not selected_ids
                        ):
                            failure_reason = (
                                "candidate_reevaluation_inconsistent: "
                                f"missing={missing_ids}; "
                                f"repeated={repeated_selected}; "
                                f"outside_pool={outside_pool}; "
                                f"selected_count={len(selected_ids)}; "
                                f"top_k={top_k}; "
                                f"expected_count={expected_selected_count}; "
                                f"pool_size={pool_size}; "
                                f"accounting={r4_accounting['r4_count_checks']}"
                            )
                            failure_type = "candidate_reevaluation_inconsistent"
                    if failure_reason is not None:
                        payload = _candidate_reevaluation_failure_payload(
                            mode=mode,
                            evaluated=evaluated,
                            selected_pool=selected_pool,
                            top_k=top_k,
                            failure_reason=failure_reason,
                            error_type=failure_type
                            or "candidate_reevaluation_failure",
                            error_message=failure_reason,
                            r4_errors=r4_pool_errors,
                            metadata=r4_pool_meta_output,
                            timing=reevaluation_timings,
                            base_payload=payload,
                            pose_score_only=(
                                candidate_reevaluation_pose_score_only
                            ),
                            pose_incomplete_reasons=(
                                pose_incomplete_reasons
                                if pose_incomplete_reasons
                                else (
                                    [failure_reason]
                                    if candidate_reevaluation_pose_score_only
                                    else None
                                )
                            ),
                        )
                        final_selection_started = time.perf_counter()
                        rescorer_r4_summary = _r4_preserved_summary(
                            evaluated_top,
                            failure_reason=failure_reason,
                            r4_errors=r4_pool_errors,
                            weights_path=r4_pool_meta.get("r4_weights_path"),
                        )
                        rescorer_r4_csv_path = _write_rescorer_r4_summary_csv(
                            out_path / "rescorer_r4_summary.csv",
                            evaluated_top,
                        )
                    else:
                        final_selection_started = time.perf_counter()
                        evaluated_top = [
                            by_candidate_id[candidate_id]
                            for candidate_id in selected_ids
                        ]
                        rescorer_r4_summary = _apply_r4_to_selected_poses(
                            evaluated_top,
                            full_pose_coords=full_pose_coords,
                            r2_ctx=r2_ctx,
                            reuse_existing=True,
                            r4_weights_path=r4_pool_meta.get(
                                "r4_weights_path"
                            ),
                            call_records=r4_call_records,
                        )
                        rescorer_r4_csv_path = _write_rescorer_r4_summary_csv(
                            out_path / "rescorer_r4_summary.csv",
                            evaluated_top,
                        )
                        assert payload is not None
                        assert r4_accounting is not None
                        payload.update(
                            {
                                "status": "applied",
                                "selection_applied": True,
                                "original_selection_preserved": False,
                                "failure_reason": None,
                                "failure": None,
                                "requested_pool_mode": mode,
                                "requested_pool_size": requested_count,
                                "available_candidate_count": available_count,
                                "selected_pool_size": len(selected_pool),
                                "selected_pool_ids": list(pool_ids),
                                "requested_input_shortfall": max(
                                    0, requested_count - available_count
                                ),
                                "r4_input_candidate_ids": list(pool_ids),
                                "r4_call_candidate_ids": list(
                                    r4_pool_meta.get(
                                        "r4_call_candidate_ids", []
                                    )
                                ),
                                "r4_call_count": len(
                                    r4_pool_meta.get(
                                        "r4_call_candidate_ids", []
                                    )
                                ),
                                "r4_call_target_count": len(
                                    r4_pool_meta.get(
                                        "r4_call_target_ids", []
                                    )
                                ),
                                "r4_call_target_ids": list(
                                    r4_pool_meta.get(
                                        "r4_call_target_ids", []
                                    )
                                ),
                                "r4_reused_candidate_ids": list(
                                    r4_pool_meta.get(
                                        "r4_reused_candidate_ids", []
                                    )
                                ),
                                "r4_failed_candidate_ids": list(
                                    r4_pool_meta.get(
                                        "r4_failed_candidate_ids", []
                                    )
                                ),
                                "r4_scoring": dict(r4_pool_meta_output),
                                "r4_errors": dict(r4_pool_errors),
                                **r4_accounting,
                            }
                        )
                        if candidate_reevaluation_pose_score_only:
                            pose_pool_result = payload["pools"][0]
                            payload.update(
                                {
                                    "selection_policy": (
                                        POSE_SCORE_ONLY_POLICY
                                    ),
                                    "substitution_applied": False,
                                    "pose_score_selection_shortfall": int(
                                        pose_pool_result.get(
                                            "pose_score_selection_shortfall",
                                            0,
                                        )
                                    ),
                                    "shortfall": int(
                                        pose_pool_result.get("shortfall", 0)
                                    ),
                                    "reason_counts": dict(
                                        pose_pool_result.get(
                                            "reason_counts", {}
                                        )
                                    ),
                                    "incomplete_reasons": list(
                                        pose_pool_result.get(
                                            "pose_score_incomplete_reasons",
                                            [],
                                        )
                                    ),
                                }
                            )
                    assert payload is not None
                    reevaluation_timings[
                        "final_selection_r4_summary_seconds"
                    ] = float(time.perf_counter() - final_selection_started)
                    reevaluation_timings["preparation_total_seconds"] = float(
                        time.perf_counter() - reevaluation_started
                    )
                    reevaluation_timings["scope"] = (
                        "preparation excludes candidate_reevaluation.json write"
                    )
                    payload["timing"] = dict(reevaluation_timings)
                    timings["candidate_reevaluation"] = dict(
                        reevaluation_timings
                    )
                    if candidate_reevaluation_two_layer_logging:
                        assert two_layer_logging_recorder is not None
                        assert two_layer_logging_context is not None
                        raw_reevaluation_wall_seconds = max(
                            0.0,
                            float(
                                time.perf_counter() - reevaluation_started
                            ),
                        )
                        r4_pool_wall_for_selection = max(
                            0.0, float(r4_pool_seconds)
                        )
                        selection_wall_seconds = max(
                            0.0,
                            raw_reevaluation_wall_seconds
                            - r4_pool_wall_for_selection,
                        )
                        two_layer_logging_section = (
                            _build_pipeline_two_layer_logging_section(
                                recorder=two_layer_logging_recorder,
                                context=two_layer_logging_context,
                                selected_pool=selected_pool,
                                r4_pool_errors=r4_pool_errors,
                                r4_pool_meta=r4_pool_meta,
                                payload=payload,
                                r4_scoring_seconds=r4_pool_seconds,
                                baseline_selection_wall_seconds=(
                                    baseline_selection_wall_seconds
                                ),
                                selection_wall_seconds=(
                                    selection_wall_seconds
                                ),
                                pose_score_only=(
                                    candidate_reevaluation_pose_score_only
                                ),
                            )
                        )
                        payload["two_layer_logging"] = (
                            two_layer_logging_section
                        )
                    candidate_reevaluation_payload = payload
                    candidate_reevaluation_path = (
                        out_path / "candidate_reevaluation.json"
                    )
                    _write_json(
                        candidate_reevaluation_path,
                        candidate_reevaluation_payload,
                    )
            if (
                trace_state is not None
                and candidate_reevaluation_payload is not None
            ):
                pool_zero = candidate_reevaluation_payload["pools"][0]
                trace_state.record_candidate_reselection(
                    evaluated,
                    evaluated_top,
                    baseline_ids=(
                        pool_zero.get("baseline_selected_ids")
                        or candidate_reevaluation_payload.get(
                            "baseline_reference_ids", []
                        )
                    ),
                    selection_applied=bool(
                        candidate_reevaluation_payload.get(
                            "selection_applied", False
                        )
                    ),
                    failure_reason=candidate_reevaluation_payload.get(
                        "failure_reason"
                    ),
                    pool_mode=pool_zero.get("pool_mode"),
                    pool_size=candidate_reevaluation_payload.get(
                        "selected_pool_size", pool_zero.get("pool_size")
                    ),
                    selection_policy=(
                        POSE_SCORE_ONLY_POLICY
                        if candidate_reevaluation_pose_score_only
                        else None
                    ),
                    shortfall=(
                        pool_zero.get("shortfall")
                        if candidate_reevaluation_pose_score_only
                        else None
                    ),
                    reason_counts=(
                        pool_zero.get("reason_counts")
                        if candidate_reevaluation_pose_score_only
                        else None
                    ),
                )
            for item in evaluated_top:
                item["interactions"] = analyze_pose_interactions(
                    receptor,
                    ligand_original,
                    np.asarray(item["coordinates"], dtype=np.float64),
                )

            ranking = []
            for rank, item in enumerate(evaluated_top, start=1):
                entry = {
                    key: value for key, value in item.items() if key != "coordinates"
                }
                entry["rank"] = rank
                entry["score_units"] = SCORER_SCORE_UNITS
                ranking.append(entry)

            if trace_state is not None:
                if (
                    rescorer_r4_summary is not None
                    and rescorer_r4_summary.get("status") != "incomplete"
                ):
                    r4_trace_metadata = None
                    if candidate_reevaluation_payload is not None:
                        r4_trace_metadata = (
                            candidate_reevaluation_payload.get("r4_scoring")
                        )
                    trace_state.record_r4(
                        evaluated_top,
                        r4_call_metadata=r4_trace_metadata,
                        r4_call_records=(
                            candidate_reevaluation_payload.get(
                                "r4_scoring", {}
                            ).get("r4_call_records")
                            if candidate_reevaluation_payload is not None
                            else r4_call_records
                        ),
                    )
                trace_state.record_final_outputs(evaluated_top, ranking)
                if trace_state.fast_path:
                    trace_state.limitations.append(
                        "Rust ILS search events are sampled before/after "
                        "archive, cluster, and polish stages; they are not a "
                        "continuous trajectory. Coordinates are per-event "
                        "snapshots, not all internal intermediate coordinates."
                    )
                trace_payload = trace_state.finalize(
                    r4_requested=resolved_rescorer_model == "r4"
                )
                trace_path = out_path / "docking_trace.json"
                _write_json(trace_path, trace_payload)

            phase = time.perf_counter()
            pose_payload = {
                "run_id": run_id,
                "claim_safe": False,
                "claim_safe_reason": CLAIM_SAFE_REASON,
                "coordinate_unit": "angstrom",
                "score_units": SCORER_SCORE_UNITS,
                "rotor_count": int(nested_topology.n_rot),
                "ligand_atoms": [
                    {
                        "index": atom.index,
                        "name": atom.name,
                        "element": atom.element,
                    }
                    for atom in ligand_original.atoms
                ],
                "pose_count": len(evaluated_top),
                "poses": [
                    {
                        "rank": index + 1,
                        "candidate_id": item["candidate_id"],
                        "score": item["score"],
                        "score_terms": item["score_terms"],
                        "rotor_count": item["rotor_count"],
                        "refined": item["refined"],
                        "coordinates": item["coordinates"],
                        "validity": item["validity"],
                        **_flex_pose_payload_fields(item),
                        **_r4_pose_payload_fields(item),
                        **(
                            {
                                "rescorer_r2_features": item["rescorer_r2_features"],
                                "e_internal_total": item["e_internal_total"],
                                "e_internal_repulsive_only": item[
                                    "e_internal_repulsive_only"
                                ],
                                **(
                                    {
                                        "rescore_delta": item["rescore_delta"],
                                        "rescore_score": item["rescore_score"],
                                    }
                                    if "rescore_score" in item
                                    else {}
                                ),
                            }
                            if "rescorer_r2_features" in item
                            else {}
                        ),
                        **(
                            {
                                "rescorer_r3_delta": item["rescorer_r3_delta"],
                                "rescorer_r3_score": item["rescorer_r3_score"],
                            }
                            if "rescorer_r3_score" in item
                            else {}
                        ),
                    }
                    for index, item in enumerate(evaluated_top)
                ],
                "all_polished_poses": [
                    {
                        "rank": index + 1,
                        "candidate_id": item["candidate_id"],
                        "score": item["score"],
                        "coordinates": item["coordinates"],
                        "validity": item["validity"],
                        **_flex_pose_payload_fields(item),
                        **_r4_pose_payload_fields(item),
                        **(
                            {
                                "rescorer_r2_features": item["rescorer_r2_features"],
                                "e_internal_total": item["e_internal_total"],
                                "e_internal_repulsive_only": item[
                                    "e_internal_repulsive_only"
                                ],
                                **(
                                    {
                                        "rescore_delta": item["rescore_delta"],
                                        "rescore_score": item["rescore_score"],
                                    }
                                    if "rescore_score" in item
                                    else {}
                                ),
                            }
                            if "rescorer_r2_features" in item
                            else {}
                        ),
                        **(
                            {
                                "rescorer_r3_delta": item["rescorer_r3_delta"],
                                "rescorer_r3_score": item["rescorer_r3_score"],
                            }
                            if "rescorer_r3_score" in item
                            else {}
                        ),
                    }
                    for index, item in enumerate(evaluated)
                ],
            }
            flex_summary_fields: dict[str, Any] = {}
            if normalized_flex_residues is not None:
                top_flex = evaluated_top[0] if evaluated_top else (
                    evaluated[0] if evaluated else {}
                )
                raw_chi_map = top_flex.get("flex_chi_final_deg", {})
                final_chi_map: dict[str, list[float]] = {}
                if isinstance(raw_chi_map, Mapping):
                    for residue_key, values in raw_chi_map.items():
                        if isinstance(values, (list, tuple)):
                            final_chi_map[str(residue_key)] = [
                                float(v) for v in values
                            ]
                flat_chi_angles = [
                    float(value)
                    for values in final_chi_map.values()
                    for value in values
                ]
                geometry_validation = dict(
                    (flex_refinement_summary or {}).get(
                        "geometry_validation", {}
                    )
                    or {}
                )
                flex_sidechains_payload = dict(
                    flex_sidechain_summary or {}
                )
                sidechain_residues = flex_sidechains_payload.get(
                    "residues"
                )
                if isinstance(sidechain_residues, list):
                    normalized_sidechain_residues: list[dict[str, Any]] = []
                    for residue_entry in sidechain_residues:
                        if not isinstance(residue_entry, Mapping):
                            continue
                        residue_copy = dict(residue_entry)
                        label = residue_copy.get("key")
                        if not isinstance(label, str) or not label:
                            label = (
                                f"{residue_copy.get('chain_id', 'A')}:"
                                f"{residue_copy.get('sequence_number', '')}"
                            )
                        residue_copy.setdefault("label", label)
                        residue_copy.setdefault("chain_residue", label)
                        normalized_sidechain_residues.append(residue_copy)
                    flex_sidechains_payload[
                        "residues"
                    ] = normalized_sidechain_residues
                flex_summary_fields = {
                    "flex_residues": list(normalized_flex_residues),
                    "flex_sidechains": flex_sidechains_payload,
                    "flex_refinement": dict(
                        flex_refinement_summary
                        or {
                            "enabled": True,
                            "flex_residues": list(normalized_flex_residues),
                        }
                    ),
                    "geometry_validation": geometry_validation,
                    "flex_geometry_validation": dict(geometry_validation),
                    "chi_angles": flat_chi_angles,
                    "chi_angles_by_residue": final_chi_map,
                }
            physics_summary_fields = (
                dict(physics_sites_summary)
                if physics_sites_summary
                else {}
            )
            summary = {
                "run_id": run_id,
                "status": "ok",
                "engine_version": ENGINE_VERSION,
                "claim_safe": False,
                "claim_safe_reason": CLAIM_SAFE_REASON,
                "receptor_path": str(receptor_file.resolve()),
                "ligand_path": str(ligand_file.resolve()),
                "inputs_sha256": inputs_sha256,
                "pocket": pocket_definition,
                "top_k": top_k,
                "refine": refine,
                "max_conformers": int(max_conformers),
                **_receptor_cleaning_summary(
                    receptor_cleaning_mode,
                    resolved_altloc_policy,
                    resolved_connectivity_policy,
                ),
                "conformers": dict(conformer_summary),
                "score_units": SCORER_SCORE_UNITS,
                "rotor_count": int(nested_topology.n_rot),
                "rotors_detected": [
                    {"axis_atom_a": a, "axis_atom_b": b}
                    for a, b in nested_topology.rotatable_bonds
                ],
                "large_ring_rigid_fallback": large_ring_rigid_fallback,
                "large_ring_fallback_reason": large_ring_fallback_reason,
                "orig_ligand_atom_count": orig_ligand_count,
                "receptor_occupancy_audit": dict(
                    receptor_original.metadata.get("occupancy_audit", {})
                ),
                "orig_receptor_atom_count": orig_receptor_count,
                "receptor_crop": dict(receptor_crop),
                "protonation": protonation_summary,
                "backend": {
                    "search": (
                        "hip_ils"
                        if search_backend == "hip_ils"
                        else "rust_torsion_tree_3d_grid_ils"
                    ),
                    "scoring": SCORER_V2_BACKEND_ID,
                    "refinement": (
                        "rust_torsion_tree_bfgs_exact_v2+flex_sidechain_joint_refine"
                        if normalized_flex_residues is not None
                        else (
                            "rust_torsion_tree_bfgs_exact_v2"
                            if refine
                            else None
                        )
                    ),
                    "validity": "p0_validity.sparse",
                    "io": "betelgeuze_engine_v2.io",
                },
                "scoring": {
                    "backend": SCORER_V2_BACKEND_ID,
                    "score_units": SCORER_SCORE_UNITS,
                    "scorer_id": "scorer_v2_base_nd",
                    "scorer_version": "v2",
                    "validated_for_docking_ranking": False,
                    "claim_safe": False,
                    "receptor_crop": dict(receptor_crop),
                    "candidate_failure_count": 0,
                    "candidate_failures": [],
                },
                "search_backend": str(search_backend),
                "grid_precision": str(resolved_grid_precision),
                "grid_cache_hits": int(grid_cache_hits),
                "grid_cache_misses": int(grid_cache_misses),
                "grid_cache_hit_rate": (
                    float(grid_cache_hits)
                    / float(grid_cache_hits + grid_cache_misses)
                    if (grid_cache_hits + grid_cache_misses) > 0
                    else 0.0
                ),
                "metal_coordination": bool(effective_metal_coordination),
                "keep_binding_waters": bool(effective_keep_binding_waters),
                **flex_summary_fields,
                **physics_summary_fields,
                "search": {
                    "backend": (
                        "hip_ils"
                        if search_backend == "hip_ils"
                        else "rust_torsion_tree_3d_grid_ils"
                    ),
                    "seed": SEARCH_SEED,
                    "exhaustiveness": int(ils_exhaustiveness),
                    "mc_steps_per_worker": int(
                        last_ils_meta.get("mc_steps_per_worker", 0)
                    ),
                    "total_mc_evals": int(total_mc_evals),
                    "thread_count": int(eff_threads),
                    "grid_spacing": float(ils_grid_spacing),
                    "grid_precision": str(resolved_grid_precision),
                    "grid_cache_hits": int(grid_cache_hits),
                    "grid_cache_misses": int(grid_cache_misses),
                    "grid_cache_hit_rate": (
                        float(grid_cache_hits)
                        / float(grid_cache_hits + grid_cache_misses)
                        if (grid_cache_hits + grid_cache_misses) > 0
                        else 0.0
                    ),
                    "grid_dims": list(last_ils_meta.get("grid_dims", [])),
                    "grid_n_lig_types": int(
                        last_ils_meta.get("grid_n_lig_types", 0)
                    ),
                    "conformer_count": int(n_conf),
                    "polished_basin_count": int(all_evaluated_count),
                    **(
                        {
                            "guided_seeds": {
                                "enabled": True,
                                "seed_count": int(
                                    guided_seed_summary["seed_count"]
                                ),
                                "native_guided_seed_count": int(
                                    guided_seed_summary[
                                        "native_guided_seed_count"
                                    ]
                                ),
                                "mode": str(guided_seed_summary["mode"]),
                                "anchor_count": int(
                                    guided_seed_summary["anchor_count"]
                                ),
                                "fingerprint_sha256": str(
                                    guided_seed_summary[
                                        "fingerprint_sha256"
                                    ]
                                ),
                                "timings_sec": float(
                                    guided_seed_summary["timings_sec"]
                                ),
                                "claim_safe": False,
                                "calibrated": False,
                                "scientifically_validated": False,
                            },
                            "guided_seed_count": int(
                                guided_seed_summary["native_guided_seed_count"]
                            ),
                            "guided_seed_requested_count": int(
                                guided_seed_summary["seed_count"]
                            ),
                        }
                        if guided_seed_summary is not None
                        else {}
                    ),
                },
                **(
                    {"guided_seeds": guided_seed_summary}
                    if guided_seed_summary is not None
                    else {}
                ),
                **(
                    {"post_relax": post_relax_summary}
                    if post_relax_summary is not None
                    else {}
                ),
                **(
                    {"rescorer_r2": rescorer_r2_summary}
                    if effective_rescorer_r2_enabled
                    else {}
                ),
                **(
                    {"rescorer_r3": rescorer_r3_summary}
                    if rescorer_r3_model is not None
                    else {}
                ),
                **(
                    {
                        "rescorer_model": resolved_rescorer_model,
                        "rescorer_r4": rescorer_r4_summary,
                        **{
                            name: rescorer_r4_summary.get(name)
                            for name in R4_RESCORER_FIELDS
                        },
                    }
                    if rescorer_r4_summary is not None
                    else {}
                ),
                **(
                    {
                        "candidate_reevaluation": (
                            compact_candidate_reevaluation_payload(
                                candidate_reevaluation_payload
                            )
                        )
                    }
                    if candidate_reevaluation_payload is not None
                    else {}
                ),
                **(
                    {
                        "two_layer_logging": copy.deepcopy(
                            two_layer_logging_section
                        )
                    }
                    if two_layer_logging_section is not None
                    else {}
                ),
                "ranking": ranking,
                "counts": {
                    "receptor_atoms": orig_receptor_count,
                    "protonated_receptor_atoms": receptor_full.atom_count,
                    "scoring_receptor_atoms": receptor.atom_count,
                    "scoring_receptor_residues": len(receptor.residues),
                    "ligand_atoms": orig_ligand_count,
                    "protonated_ligand_atoms": ligand.atom_count,
                    "ligand_bonds": len(ligand_original.bonds),
                    "protonated_ligand_bonds": len(ligand.bonds),
                    "rotor_count": int(nested_topology.n_rot),
                    "scored_candidates": int(all_evaluated_count),
                    "conformers_selected": int(n_conf),
                    "scoring_failures": 0,
                    "ranked_candidates": len(ranking),
                    "refined_candidates": sum(1 for p in ranking if p["refined"]),
                    "evaluated_candidates": int(all_evaluated_count),
                    "valid_poses": sum(
                        1 for p in ranking if p["validity"].get("valid")
                    ),
                },
                "timings_sec": timings,
                "elapsed_sec": time.perf_counter() - started,
                "outputs": {
                    "summary": "summary.json",
                    "top_poses_json": "top_poses.json",
                    "top_poses_pdb": "top_poses.pdb",
                    "top_poses_sdf": "top_poses.sdf",
                    **(
                        {
                            "rescorer_r4_summary_csv": (
                                "rescorer_r4_summary.csv"
                            )
                        }
                        if rescorer_r4_csv_path is not None
                        else {}
                    ),
                    **(
                        {"docking_trace": "docking_trace.json"}
                        if trace_path is not None
                        else {}
                    ),
                    **(
                        {
                            "candidate_reevaluation": (
                                "candidate_reevaluation.json"
                            )
                        }
                        if candidate_reevaluation_path is not None
                        else {}
                    ),
                },
            }
            _write_json(out_path / "top_poses.json", pose_payload)
            _write_pose_pdb(
                out_path / "top_poses.pdb",
                receptor_original,
                ligand_original,
                evaluated_top,
            )
            sdf_path, sdf_error = _write_top_poses_sdf(
                out_path / "top_poses.sdf",
                ligand_original,
                evaluated_top,
            )
            if sdf_path is None:
                summary["outputs"]["top_poses_sdf"] = None
                summary["sdf_export_error"] = sdf_error or "SDF export failed"
            timings["write"] = time.perf_counter() - phase
            summary["elapsed_sec"] = time.perf_counter() - started
            _write_json(out_path / "summary.json", summary)
            receipt = {
                "run_id": run_id,
                "status": "ok",
                "inputs_sha256": inputs_sha256,
                "outputs": {
                    key: value
                    for key, value in summary["outputs"].items()
                    if isinstance(value, str)
                },
                "elapsed_sec": time.perf_counter() - started,
                "error": None,
            }
            if rescorer_r4_summary is not None:
                receipt["rescorer_model"] = "r4"
                receipt["rescorer_r4"] = rescorer_r4_summary
                receipt.update(
                    {
                        name: rescorer_r4_summary.get(name)
                        for name in R4_RESCORER_FIELDS
                    }
                )
            _write_json(out_path / "receipt.json", receipt)
            return {
                **summary,
                "summary_path": str(out_path / "summary.json"),
                "top_poses_json_path": str(out_path / "top_poses.json"),
                "top_poses_pdb_path": str(out_path / "top_poses.pdb"),
                "top_poses_sdf_path": sdf_path,
                **(
                    {"docking_trace_path": str(trace_path)}
                    if trace_path is not None
                    else {}
                ),
                **(
                    {
                        "rescorer_r4_summary_csv_path": (
                            rescorer_r4_csv_path
                        )
                    }
                    if rescorer_r4_csv_path is not None
                    else {}
                ),
                **(
                    {
                        "candidate_reevaluation_path": str(
                            candidate_reevaluation_path
                        )
                    }
                    if candidate_reevaluation_path is not None
                    else {}
                ),
                "receipt_path": str(out_path / "receipt.json"),
                "receipt": receipt,
            }

        _ensure_legacy_loaded()
        phase = time.perf_counter()
        orig_heavy_count = sum(
            1 for element in orig_ligand_elements if str(element).upper() != "H"
        )
        rigid_single_conformer_shortcut = (
            len(rotors) == 0 and orig_heavy_count >= RIGID_LIGAND_MIN_HEAVY_ATOMS
        )
        if rigid_single_conformer_shortcut:
            # The existing rigid-ligand gate below always retains only
            # conformer #0 (exact input coordinates). Skip generating unused
            # RDKit conformers while still priming the 3D stereochemistry
            # reference profile once so p0_validity retains full coverage.
            from betelgeuze_engine_v2.docking.p0_validity.stereochemistry import (
                derive_stereochemistry_reference,
            )

            ref_smiles = ""
            try:
                ref_profile = derive_stereochemistry_reference(
                    ligand_original, orig_ligand_coordinates
                )
                ref_smiles = str(ref_profile.get("reference_isomeric_smiles", ""))
            except Exception:
                ref_smiles = ""
            conformer_coordinates = [ligand_coordinates.detach().clone()]
            conformer_summary = {
                "method": "rigid_single_conformer_gate",
                "requested": int(max_conformers),
                "generated": 1,
                "selected": 1,
                "rdkit_used": False,
                "rdkit_version": "",
                "optimizer": "none",
                "rmsd_threshold": float(DEFAULT_CONFORMER_RMSD_THRESHOLD),
                "seed": int(SEARCH_SEED),
                "energies": [0.0],
                "fallback_reason": "",
                "atom_count": int(ligand.atom_count),
                "heavy_atom_count": int(orig_heavy_count),
                "scientifically_validated": False,
                "claim_safe": False,
                "source": "input_ligand_coordinates_rigid_gate",
                "rigid_gate_applied": True,
                "stereochemistry_reference_smiles": ref_smiles,
                "stereochemistry_validation": {
                    "method": "rdkit_3d_reperceived_canonical_isomeric_smiles",
                    "reference_isomeric_smiles": ref_smiles,
                    "checked_count": 0,
                    "accepted_count": 0,
                    "rejected_count": 0,
                    "attempts": 0,
                    "max_attempts": 0,
                    "phases": ["rigid_gate_input_only"],
                    "fail_closed": False,
                    "all_selected_match_reference": True,
                },
            }
        else:
            conformer_coordinates, conformer_summary = (
                _generate_pipeline_conformers(
                    ligand,
                    ligand_coordinates,
                    max_conformers=max_conformers,
                    seed=SEARCH_SEED,
                )
            )
        timings["conformers"] = time.perf_counter() - phase

        phase = time.perf_counter()
        exclusions = _search_exclusions(
            receptor_coordinates, receptor_radii, pocket_definition
        )
        search_supports_conformers = _callable_accepts_keyword(
            generate_coarse_to_fine_candidates,
            "conformer_coordinates",
        )
        active_conformers = list(conformer_coordinates)
        if rigid_single_conformer_shortcut:
            active_conformers = active_conformers[:1]
            conformer_summary["rigid_gate_applied"] = True
        elif len(active_conformers) > MULTI_CONFORMER_SEARCH_CAP:
            active_conformers = active_conformers[:MULTI_CONFORMER_SEARCH_CAP]
            conformer_summary["search_conformer_capped"] = True
        use_multi_conformer_search = (
            len(active_conformers) > 1 and search_supports_conformers
        )
        if use_multi_conformer_search:
            search_budget = MULTI_CONFORMER_FINE_CANDIDATE_COUNT
            effective_coarse_count = min(
                MAX_MULTI_CONFORMER_COARSE_CANDIDATES,
                max(
                    COARSE_CANDIDATE_COUNT,
                    MIN_COARSE_POSES_PER_CONFORMER * len(active_conformers),
                ),
            )
            effective_top_pool = min(
                1024,
                max(COARSE_TOP_POOL_SIZE, 256 * len(active_conformers)),
            )
            search_kwargs: dict[str, Any] = {
                "conformer_coordinates": active_conformers,
            }
            conformer_summary["search_conformer_count"] = int(
                len(active_conformers)
            )
            conformer_summary["search_conformer_fallback_reason"] = ""
        else:
            search_budget = FINE_CANDIDATE_COUNT
            effective_coarse_count = COARSE_CANDIDATE_COUNT
            effective_top_pool = COARSE_TOP_POOL_SIZE
            search_kwargs = {}
            conformer_summary["search_conformer_count"] = 1
            conformer_summary["search_conformer_fallback_reason"] = (
                "generate_coarse_to_fine_candidates lacks conformer_coordinates "
                "support"
                if len(active_conformers) > 1
                else ""
            )
        if use_scorer_v2 and scorer_v2_session is not None and _callable_accepts_keyword(
            generate_coarse_to_fine_candidates,
            "coarse_scorer_fn",
        ):
            search_kwargs["coarse_scorer_fn"] = (
                lambda coords_batch: scorer_v2_session.score_batch(
                    coords_batch, soft_core=False
                )
            )
        coarse_search = generate_coarse_to_fine_candidates(
            receptor_coordinates,
            receptor_elements,
            ligand_coordinates,
            ligand_elements,
            pocket_definition,
            rotors=rotors,
            seed=SEARCH_SEED,
            coarse_candidate_count=effective_coarse_count,
            top_pool_size=effective_top_pool,
            fine_candidate_count=search_budget,
            diversity_rmsd_angstrom=DIVERSITY_RMSD_ANGSTROM,
            **search_kwargs,
        )
        timings["search"] = time.perf_counter() - phase
        if coarse_search.fine_candidate_count == 0:
            raise RuntimeError(
                "p0_search coarse-to-fine search produced no feasible proposal"
            )

        phase = time.perf_counter()
        batch_candidates: list[dict[str, Any]] = []
        for candidate in coarse_search.candidates:
            rotation = (
                candidate.rotation.detach()
                .to(dtype=torch.float64, device="cpu")
                .clone()
                .contiguous()
            )
            position = (
                candidate.translation.detach()
                .to(dtype=torch.float64, device="cpu")
                .clone()
                .contiguous()
            )
            coordinates = (
                candidate.coordinates.detach()
                .to(dtype=torch.float64, device="cpu")
                .clone()
                .contiguous()
            )
            batch_candidates.append(
                {
                    "candidate_id": candidate.candidate_id,
                    "proposal_index": int(candidate.proposal_index),
                    "coordinates": coordinates,
                    "rotation": rotation,
                    "translation": position,
                }
            )
        batch_size = int(scoring_session.scorer.backend_options.max_batch_size)
        batch_count = (
            int(math.ceil(len(batch_candidates) / float(batch_size)))
            if batch_candidates
            else 0
        )
        single_pose_scorer_overridden = (
            score_pose_coordinates is not _ORIGINAL_SCORE_POSE_COORDINATES
        )
        if use_scorer_v2 and scorer_v2_session is not None:
            batch_terms = [
                scorer_v2_session.score_terms(payload["coordinates"], soft_core=False)
                for payload in batch_candidates
            ]
            batch_failures = []
            batch_scoring_used = True
        elif single_pose_scorer_overridden:
            # Preserve explicit single-pose scorer overrides (e.g. tests that
            # wrap ``pipeline.score_pose_coordinates`` to count calls or inject
            # failures) instead of bypassing them through the batch path.
            batch_terms = []
            batch_failures = []
            for position, payload in enumerate(batch_candidates):
                try:
                    terms = score_pose_coordinates(
                        scoring_session,
                        payload["coordinates"],
                        proposal_index=int(payload["proposal_index"]),
                        seed=SEARCH_SEED,
                        rotation=payload["rotation"],
                        translation=payload["translation"],
                    )
                except Exception as exc:
                    batch_terms.append(None)
                    batch_failures.append(
                        {
                            "index": position,
                            "candidate_id": payload["candidate_id"],
                            "proposal_index": int(payload["proposal_index"]),
                            "stage": "single_pose_override",
                            "error": f"{type(exc).__name__}: {exc}",
                            "batch_error": "",
                        }
                    )
                else:
                    batch_terms.append(terms)
            batch_scoring_used = False
            batch_count = 0
        else:
            batch_terms, batch_failures = score_pose_batch(
                scoring_session,
                batch_candidates,
                seed=SEARCH_SEED,
                start_proposal_index=0,
            )
            batch_scoring_used = True
        timings["batch_scoring"] = time.perf_counter() - phase
        scored: list[dict[str, Any]] = []
        scoring_failures: list[dict[str, Any]] = []
        failure_by_index = {
            int(failure["index"]): failure for failure in batch_failures
        }
        for position, (candidate, candidate_payload, score_terms) in enumerate(
            zip(
                coarse_search.candidates,
                batch_candidates,
                batch_terms,
                strict=True,
            )
        ):
            if score_terms is None:
                failure = failure_by_index.get(position, {})
                failure_record: dict[str, Any] = {
                    "candidate_id": candidate.candidate_id,
                    "proposal_index": int(candidate.proposal_index),
                    "error": str(
                        failure.get(
                            "error",
                            "score_pose_batch returned no terms",
                        )
                    ),
                }
                if failure.get("stage"):
                    failure_record["stage"] = str(failure["stage"])
                if failure.get("batch_error"):
                    failure_record["batch_error"] = str(
                        failure["batch_error"]
                    )
                scoring_failures.append(failure_record)
                continue
            scored.append(
                {
                    "candidate": candidate,
                    "coordinates": candidate_payload["coordinates"],
                    "rotation": candidate_payload["rotation"],
                    "translation": candidate_payload["translation"],
                    "score_terms": score_terms,
                    "total_score": float(score_terms["total_score"]),
                }
            )
        if not scored:
            detail = (
                f"; first failure: {scoring_failures[0]['error']}"
                if scoring_failures
                else ""
            )
            raise RuntimeError(
                "no pose candidate could be scored by scorer_v1" + detail
            )
        scored.sort(
            key=lambda item: (item["total_score"], item["candidate"].candidate_id)
        )
        if refine:
            refinement_target = min(
                REFINEMENT_SET_MAX,
                max(top_k * 3, REFINEMENT_SET_MIN),
            )
            selected = scored[: min(refinement_target, len(scored))]
            evaluated_selection_count = len(selected)
        else:
            selected = scored[: min(top_k, len(scored))]
            evaluated_selection_count = len(selected)

        soft_refinement_config = P0RefinementConfig(
            max_iterations=SOFT_CORE_MAX_ITERATIONS,
            max_evaluations=SOFT_CORE_MAX_EVALUATIONS,
            gradient_tolerance=SOFT_CORE_GRADIENT_TOLERANCE,
            max_translation_step_angstrom=SOFT_CORE_MAX_TRANSLATION_STEP,
            max_rotation_step_radians=SOFT_CORE_MAX_ROTATION_STEP,
            max_torsion_step_radians=SOFT_CORE_MAX_TORSION_STEP,
        )
        hard_refinement_config = P0RefinementConfig(
            max_iterations=(
                max(REFINEMENT_MAX_ITERATIONS, 120)
                if use_scorer_v2
                else REFINEMENT_MAX_ITERATIONS
            ),
            max_evaluations=(
                max(REFINEMENT_MAX_EVALUATIONS, 600)
                if use_scorer_v2
                else REFINEMENT_MAX_EVALUATIONS
            ),
            gradient_tolerance=REFINEMENT_GRADIENT_TOLERANCE,
            max_translation_step_angstrom=REFINEMENT_MAX_TRANSLATION_STEP,
            max_rotation_step_radians=REFINEMENT_MAX_ROTATION_STEP,
            max_torsion_step_radians=REFINEMENT_MAX_TORSION_STEP,
        )
        evaluated: list[dict[str, Any]] = []
        receptor_validity_roles = _receptor_validity_roles(receptor)
        try:
            from betelgeuze_engine_v2.docking.p0_validity.stereochemistry import (
                derive_stereochemistry_reference,
            )

            non_ils_ref_profile = derive_stereochemistry_reference(
                ligand_original, orig_ligand_coordinates
            )
        except Exception:
            non_ils_ref_profile = None
        for order, item in enumerate(selected, start=1):
            candidate = item["candidate"]
            coordinates = item["coordinates"].clone()
            rotation = item["rotation"]
            translation = item["translation"]
            initial_score = float(item["total_score"])
            score = initial_score
            score_terms = dict(item["score_terms"])
            refinement_info: dict[str, Any] | None = None
            refined = False
            if refine:
                try:
                    assert soft_objective is not None
                    assert hard_objective is not None
                    refined_coordinates, refinement_info = _refine_candidate_two_stage(
                        coordinates,
                        rotors,
                        soft_objective,
                        hard_objective,
                        soft_refinement_config,
                        hard_refinement_config,
                    )
                    if not bool(torch.isfinite(refined_coordinates).all().item()):
                        raise ValueError("refinement produced non-finite coordinates")
                    if use_scorer_v2 and scorer_v2_session is not None:
                        final_terms = scorer_v2_session.score_terms(
                            refined_coordinates,
                            soft_core=False,
                        )
                    else:
                        final_terms = score_pose_coordinates(
                            scoring_session,
                            refined_coordinates,
                            proposal_index=int(candidate.proposal_index),
                            seed=SEARCH_SEED,
                            rotation=rotation,
                            translation=translation,
                        )
                    refined = True
                    final_score = float(final_terms["total_score"])
                    if final_score > initial_score:
                        # Greedy guard: a refined pose may never rank worse
                        # than the already-scored pre-refinement pose.
                        refinement_info["rejected_by_greedy_guard"] = True
                        refinement_info["attempted_final_score"] = final_score
                        refinement_info["attempted_final_objective"] = float(
                            refinement_info.get("final_objective", initial_score)
                        )
                        refinement_info["final_objective"] = float(
                            refinement_info.get("initial_objective", 0.0)
                        )
                        refinement_info["coordinates_source"] = (
                            "pre_refinement_greedy_guard"
                        )
                        coordinates = item["coordinates"].clone()
                        score_terms = dict(item["score_terms"])
                        score = initial_score
                    else:
                        refinement_info["rejected_by_greedy_guard"] = False
                        coordinates = refined_coordinates
                        score_terms = final_terms
                        score = final_score
                except Exception as exc:  # candidate-local failure keeps search pose
                    refinement_info = {
                        "status": "failed",
                        "error": f"{type(exc).__name__}: {exc}",
                        "rotor_count": len(rotors),
                        "rejected_by_greedy_guard": False,
                    }
            output_coordinates = (
                coordinates[:orig_ligand_count]
                .detach()
                .to(dtype=torch.float64, device="cpu")
                .clone()
                .contiguous()
            )
            diagnostic = diagnose_pose(
                output_coordinates,
                orig_ligand_elements,
                receptor_coordinates,
                receptor_elements,
                receptor_roles=receptor_validity_roles,
                bond_pairs=orig_ligand_bond_pairs,
                algorithm="sparse",
                reference_ligand_system=ligand_original,
                reference_ligand_coordinates=orig_ligand_coordinates,
                reference_stereochemistry_profile=non_ils_ref_profile,
            )
            interactions = analyze_pose_interactions(
                receptor,
                ligand_original,
                output_coordinates,
            )
            evaluated.append(
                {
                    "candidate_id": candidate.candidate_id,
                    "proposal_index": candidate.proposal_index,
                    "search_rank": order,
                    "search_score": initial_score,
                    "score": float(score),
                    "score_terms": score_terms,
                    "rotor_count": len(rotors),
                    "refined": refined,
                    "refinement": refinement_info,
                    "position": [float(v) for v in candidate.translation],
                    "quaternion": [float(v) for v in candidate.quaternion],
                    "coordinates": output_coordinates.tolist(),
                    "validity": _validity_payload(diagnostic),
                    "interactions": interactions,
                }
            )
        timings["evaluate"] = time.perf_counter() - phase

        _sort_poses_native(evaluated)
        trace_all_evaluated = list(evaluated) if trace_state is not None else None
        evaluated = evaluated[: min(top_k, len(evaluated))]
        ranking: list[dict[str, Any]] = []
        for rank, item in enumerate(evaluated, start=1):
            entry = {key: value for key, value in item.items() if key != "coordinates"}
            entry["rank"] = rank
            entry["score_units"] = SCORER_SCORE_UNITS
            ranking.append(entry)

        if trace_state is not None:
            trace_state.record_evaluated(trace_all_evaluated or evaluated, evaluated)
            trace_state.record_final_outputs(evaluated, ranking)
            trace_state.limitations.append(
                "Trace was requested on the legacy search path. "
                "Search archive, clustering, and polish internals are not "
                "instrumented there; those stages remain UNKNOWN."
            )
            if resolved_rescorer_model == "r4":
                trace_state.limitations.append(
                    "R4 was requested on the legacy path but no R4 "
                    "application was observable; r4_application is UNKNOWN."
                )
            trace_payload = trace_state.finalize(
                r4_requested=resolved_rescorer_model == "r4"
            )
            trace_path = out_path / "docking_trace.json"
            _write_json(trace_path, trace_payload)

        phase = time.perf_counter()
        pose_payload = {
            "run_id": run_id,
            "claim_safe": False,
            "claim_safe_reason": CLAIM_SAFE_REASON,
            "coordinate_unit": "angstrom",
            "score_units": SCORER_SCORE_UNITS,
            "rotor_count": len(rotors),
            "ligand_atoms": [
                {
                    "index": atom.index,
                    "name": atom.name,
                    "element": atom.element,
                }
                for atom in ligand_original.atoms
            ],
            "pose_count": len(evaluated),
            "poses": [
                {
                    "rank": index + 1,
                    "candidate_id": item["candidate_id"],
                    "score": item["score"],
                    "score_terms": item["score_terms"],
                    "rotor_count": item["rotor_count"],
                    "refined": item["refined"],
                    "coordinates": item["coordinates"],
                    "validity": item["validity"],
                }
                for index, item in enumerate(evaluated)
            ],
        }
        scorer_backend_active = str(
            scoring_session.charge_metadata.get(
                "scorer_backend_active",
                scoring_session.scorer.backend.value,
            )
        )
        scorer_backend_fallback_reason = str(
            scoring_session.charge_metadata.get(
                "scorer_backend_fallback_reason",
                "",
            )
        )
        scorer_backend_attempts = [
            dict(attempt)
            for attempt in scoring_session.charge_metadata.get(
                "scorer_backend_attempts", []
            )
        ]
        scorer_backend_options = dict(
            scoring_session.charge_metadata.get(
                "scorer_backend_options", {}
            )
        )
        scorer_backend_requested = str(
            scoring_session.charge_metadata.get(
                "scorer_backend_requested",
                "rust_cpu_required",
            )
        )
        summary = {
            "run_id": run_id,
            "status": "ok",
            "engine_version": ENGINE_VERSION,
            "claim_safe": False,
            "claim_safe_reason": CLAIM_SAFE_REASON,
            "receptor_path": str(receptor_file.resolve()),
            "ligand_path": str(ligand_file.resolve()),
            "inputs_sha256": inputs_sha256,
            "pocket": pocket_definition,
            "top_k": top_k,
            "refine": refine,
            "max_conformers": int(max_conformers),
            "search_backend": str(search_backend),
            "grid_precision": str(resolved_grid_precision),
            "grid_cache_hits": int(grid_cache_hits),
            "grid_cache_misses": int(grid_cache_misses),
            "grid_cache_hit_rate": (
                float(grid_cache_hits)
                / float(grid_cache_hits + grid_cache_misses)
                if (grid_cache_hits + grid_cache_misses) > 0
                else 0.0
            ),
            "metal_coordination": bool(effective_metal_coordination),
            "keep_binding_waters": bool(effective_keep_binding_waters),
            **(
                {"flex_residues": list(normalized_flex_residues)}
                if normalized_flex_residues is not None
                else {}
            ),
            **_receptor_cleaning_summary(
                receptor_cleaning_mode,
                resolved_altloc_policy,
                resolved_connectivity_policy,
            ),
            "conformers": dict(conformer_summary),
            "score_units": SCORER_SCORE_UNITS,
            "rotor_count": len(rotors),
            "rotors_detected": rotors_to_dicts(rotors),
            "large_ring_rigid_fallback": large_ring_rigid_fallback,
            "large_ring_fallback_reason": large_ring_fallback_reason,
            "orig_ligand_atom_count": orig_ligand_count,
            "receptor_occupancy_audit": dict(
                receptor_original.metadata.get("occupancy_audit", {})
            ),
            "orig_receptor_atom_count": orig_receptor_count,
            "receptor_crop": dict(receptor_crop),
            "protonation": protonation_summary,
            "backend": {
                "search": coarse_search.backend,
                "scoring": SCORER_BACKEND_ID,
                "refinement": "p0_refinement.rigid_lbfgs" if refine else None,
                "validity": "p0_validity.sparse",
                "io": "betelgeuze_engine_v2.io",
            },
            "scoring": {
                "backend": SCORER_BACKEND_ID,
                "score_units": SCORER_SCORE_UNITS,
                "scorer_id": scoring_session.scorer.scorer_id,
                "scorer_version": scoring_session.scorer.scorer_version,
                "scorer_backend_active": scorer_backend_active,
                "scorer_backend_requested": scorer_backend_requested,
                "scorer_backend_fallback_reason": scorer_backend_fallback_reason,
                "scorer_backend_attempts": scorer_backend_attempts,
                "scorer_backend_options": scorer_backend_options,
                "scorer_backend_fallback_used": bool(
                    scoring_session.charge_metadata.get(
                        "scorer_backend_fallback_used",
                        scorer_backend_active == "python_reference",
                    )
                ),
                "batch_scoring_used": bool(batch_scoring_used),
                "batch_api": (
                    "score_terms_batch"
                    if batch_scoring_used
                    else "single_pose_scorer_override"
                ),
                "batch_size": int(batch_size),
                "batch_count": int(batch_count),
                "batch_candidate_count": int(len(batch_candidates)),
                "batch_failure_count": int(len(batch_failures)),
                "batch_scoring_timing_sec": float(
                    timings.get("batch_scoring", 0.0)
                ),
                "validated_for_docking_ranking": False,
                "claim_safe": False,
                "charge_assignment": dict(scoring_session.charge_metadata),
                "large_ring_rigid_fallback": large_ring_rigid_fallback,
                "fallback_reason": large_ring_fallback_reason,
                "config": dict(
                    scoring_session.charge_metadata.get("scorer_config", {})
                ),
                "receptor_crop": dict(receptor_crop),
                "candidate_failure_count": len(scoring_failures),
                "candidate_failures": scoring_failures,
            },
            "search": {
                "budget": search_budget,
                "requested_fine_candidate_count": search_budget,
                "seed": SEARCH_SEED,
                "strategy": Strategy.LOW_DISCREPANCY.value,
                "backend": coarse_search.backend,
                "coarse_backend": coarse_search.coarse_backend,
                "successful_count": coarse_search.fine_candidate_count,
                "failure_count": coarse_search.coarse_failure_count
                + max(0, search_budget - coarse_search.fine_candidate_count),
                "exclusion_count": len(exclusions),
                "scene_fingerprint_sha256": coarse_search.scene_fingerprint_sha256,
                "coarse_candidate_count": coarse_search.coarse_candidate_count,
                "coarse_budget": coarse_search.coarse_budget,
                "coarse_scored_count": coarse_search.coarse_scored_count,
                "coarse_failure_count": coarse_search.coarse_failure_count,
                "coarse_elapsed_sec": coarse_search.coarse_elapsed_sec,
                "coarse_timings_sec": dict(coarse_search.timings_sec),
                "coarse_receptor_atom_count": coarse_search.coarse_receptor_atom_count,
                "receptor_atom_count": coarse_search.receptor_atom_count,
                "coarse_top_pool_size": coarse_search.top_pool_size,
                "top_pool_size": coarse_search.top_pool_size,
                "fine_candidate_count": coarse_search.fine_candidate_count,
                "diverse_candidate_count": coarse_search.diverse_candidate_count,
                "conformer_count": int(
                    getattr(
                        coarse_search,
                        "conformer_count",
                        conformer_summary.get("search_conformer_count", 1),
                    )
                ),
                "conformer_indices": [
                    int(value)
                    for value in getattr(
                        coarse_search,
                        "conformer_indices",
                        (0,),
                    )
                ],
                "multi_conformer_search": bool(
                    use_multi_conformer_search
                ),
                "diversity_rmsd_angstrom": coarse_search.diversity_rmsd_angstrom,
                "diversity_threshold_applied": coarse_search.diversity_threshold_applied,
                "diversity_fallback_used": coarse_search.diversity_fallback_used,
                "diversity_pool_expanded": coarse_search.diversity_pool_expanded,
                "diversity_fallback_steps": [
                    dict(step) for step in coarse_search.diversity_fallback_steps
                ],
                "coarse_score_min": coarse_search.coarse_score_min,
                "coarse_score_max": coarse_search.coarse_score_max,
                "coarse_score_median": coarse_search.coarse_score_median,
            },
            "ranking": ranking,
            "counts": {
                "receptor_atoms": orig_receptor_count,
                "protonated_receptor_atoms": receptor_full.atom_count,
                "scoring_receptor_atoms": receptor.atom_count,
                "scoring_receptor_residues": len(receptor.residues),
                "ligand_atoms": orig_ligand_count,
                "protonated_ligand_atoms": ligand.atom_count,
                "ligand_bonds": len(ligand_original.bonds),
                "protonated_ligand_bonds": len(ligand.bonds),
                "rotor_count": len(rotors),
                "scored_candidates": len(scored),
                "conformers_selected": int(
                    conformer_summary.get("selected", 1)
                ),
                "scoring_failures": len(scoring_failures),
                "ranked_candidates": len(ranking),
                "refined_candidates": sum(1 for p in ranking if p["refined"]),
                "evaluated_candidates": len(evaluated),
                "refinement_selection_count": evaluated_selection_count,
                "valid_poses": sum(
                    1 for p in ranking if p["validity"].get("valid")
                ),
            },
            "timings_sec": timings,
            "elapsed_sec": time.perf_counter() - started,
            "outputs": {
                "summary": "summary.json",
                "top_poses_json": "top_poses.json",
                "top_poses_pdb": "top_poses.pdb",
                "top_poses_sdf": "top_poses.sdf",
                **(
                    {"docking_trace": "docking_trace.json"}
                    if trace_path is not None
                    else {}
                ),
            },
        }
        _write_json(out_path / "top_poses.json", pose_payload)
        _write_pose_pdb(
            out_path / "top_poses.pdb",
            receptor_original,
            ligand_original,
            evaluated,
        )
        sdf_path, sdf_error = _write_top_poses_sdf(
            out_path / "top_poses.sdf",
            ligand_original,
            evaluated,
        )
        if sdf_path is None:
            summary["outputs"]["top_poses_sdf"] = None
            summary["sdf_export_error"] = sdf_error or "SDF export failed"
        timings["write"] = time.perf_counter() - phase
        _write_json(out_path / "summary.json", summary)
        receipt = {
            "run_id": run_id,
            "status": "ok",
            "inputs_sha256": inputs_sha256,
            "outputs": {
                key: value
                for key, value in summary["outputs"].items()
                if isinstance(value, str)
            },
            "elapsed_sec": time.perf_counter() - started,
            "error": None,
        }
        _write_json(out_path / "receipt.json", receipt)
        return {
            **summary,
            "summary_path": str(out_path / "summary.json"),
            "top_poses_json_path": str(out_path / "top_poses.json"),
            "top_poses_pdb_path": str(out_path / "top_poses.pdb"),
            "top_poses_sdf_path": sdf_path,
            **(
                {"docking_trace_path": str(trace_path)}
                if trace_path is not None
                else {}
            ),
            "receipt_path": str(out_path / "receipt.json"),
            "receipt": receipt,
        }
    except Exception as exc:
        return _failed_result(
            out_path,
            run_id,
            started,
            inputs_sha256,
            f"{type(exc).__name__}: {exc}",
            error_code=getattr(exc, "error_code", None),
        )


# Backward/API-compatible alias for callers using the descriptive name.
dock_ligand_with_native_engine = run_docking_pipeline


# ---------------------------------------------------------------------------
# Wave C: GPU-resident HIP ILS direct multi-ligand batch entrypoint
# ---------------------------------------------------------------------------
def _load_hip_ils_batch_provider() -> tuple[Any, Any, dict[str, Any]]:
    """Load/probe the optional HIP ILS provider batch entrypoint fail-closed."""

    try:
        module = importlib.import_module(HIP_ILS_PROVIDER_MODULE)
    except Exception as exc:  # noqa: BLE001 - fail closed; no CPU fallback
        raise DockingPipelineError(
            "hip_ils_unavailable: Cannot import HIP ILS provider "
            f"{HIP_ILS_PROVIDER_MODULE}: {type(exc).__name__}: {exc}; "
            "fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        ) from exc
    probe_fn = getattr(module, "probe", None)
    if not callable(probe_fn):
        raise DockingPipelineError(
            "hip_ils_unavailable: HIP ILS provider lacks probe(); "
            "fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    try:
        probe_result = probe_fn()
    except Exception as exc:  # noqa: BLE001
        raise DockingPipelineError(
            "hip_ils_unavailable: HIP ILS provider probe() failed: "
            f"{type(exc).__name__}: {exc}; fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        ) from exc
    if not isinstance(probe_result, Mapping):
        raise DockingPipelineError(
            "hip_ils_unavailable: HIP ILS provider probe() must return a "
            "mapping; fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    available = probe_result.get("available") is True
    fail_closed = bool(probe_result.get("fail_closed", not available))
    if not available or fail_closed:
        raise DockingPipelineError(
            "hip_ils_unavailable: HIP ILS provider unavailable "
            f"(backend_status={probe_result.get('backend_status')!r}, "
            f"error_code={probe_result.get('error_code')!r}); fail-closed; "
            "no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    is_available = getattr(module, "is_available", None)
    if callable(is_available):
        try:
            if not bool(is_available()):
                raise DockingPipelineError(
                    "hip_ils_unavailable: HIP ILS provider is_available() "
                    "returned False; fail-closed; no CPU fallback",
                    error_code="hip_ils_unavailable",
                )
        except DockingPipelineError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DockingPipelineError(
                "hip_ils_unavailable: HIP ILS provider is_available() failed: "
                f"{type(exc).__name__}: {exc}; fail-closed; no CPU fallback",
                error_code="hip_ils_unavailable",
            ) from exc
    batch_runner = getattr(module, "run_hip_ils_docking_batch", None)
    if not callable(batch_runner):
        raise DockingPipelineError(
            "hip_ils_unavailable: HIP ILS provider lacks "
            "run_hip_ils_docking_batch(); fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    return module, batch_runner, dict(probe_result)


def _hip_batch_elapsed_threads(ils_thread_count: int | None) -> int:
    if ils_thread_count is not None:
        return max(1, min(64, int(ils_thread_count)))
    env_thr = os.environ.get("RAYON_NUM_THREADS", "").strip()
    if env_thr.isdigit() and int(env_thr) >= 1:
        return max(1, min(64, int(env_thr)))
    return max(1, min(4, int(os.cpu_count() or 4)))


def _finalize_hip_ils_batch_case(
    context: Mapping[str, Any],
    ils_res: Mapping[str, Any],
    *,
    top_k: int,
    refine: bool,
    max_conformers: int,
    rescorer_r2_enabled: bool,
    rescorer_r2_model: Any,
    rescorer_r3_model: Any,
    rescorer_model: str | None,
    receptor_cleaning_mode: str,
    resolved_altloc_policy: str,
    resolved_connectivity_policy: str,
    ils_exhaustiveness: int,
    ils_mc_steps: int,
    ils_n_polish: int,
    eff_threads: int,
    ils_grid_spacing: float,
    grid_precision: str,
    provider_batch_info: Mapping[str, Any],
) -> dict[str, Any]:
    from betelgeuze_engine_v2.docking.scorer_v2 import SCORER_V2_BACKEND_ID

    started = float(context["started"])
    out_path = Path(context["out_path"])
    run_id = str(context["run_id"])
    receptor_file = Path(context["receptor_file"])
    ligand_file = Path(context["ligand_file"])
    inputs_sha256 = dict(context["inputs_sha256"])
    receptor_original = context["receptor_original"]
    ligand_original = context["ligand_original"]
    receptor = context["receptor"]
    ligand = context["ligand"]
    receptor_crop = dict(context["receptor_crop"])
    pocket_definition = dict(context["pocket_definition"])
    nested_topology = context["nested_topology"]
    scorer_v2_session = context["scorer_v2_session"]
    orig_receptor_count = int(context["orig_receptor_count"])
    orig_ligand_count = int(context["orig_ligand_count"])
    orig_ligand_coordinates = context["orig_ligand_coordinates"]
    orig_ligand_elements = list(context["orig_ligand_elements"])
    orig_ligand_bond_pairs = tuple(context["orig_ligand_bond_pairs"])
    receptor_coordinates = receptor.coordinates_np[0].copy()
    receptor_elements = [atom.element for atom in receptor.atoms]
    ref_profile = context.get("ref_profile")
    protonation_summary = dict(context["protonation_summary"])
    timings = dict(context.get("timings", {}))
    resolved_rescorer_model = "r4" if rescorer_model == "r4" else None
    effective_rescorer_r2_enabled = bool(rescorer_r2_enabled) or (
        resolved_rescorer_model == "r4"
    )
    rescorer_r4_summary: dict[str, Any] | None = None
    rescorer_r4_csv_path: str | None = None
    if resolved_rescorer_model == "r4":
        _load_r4_rescorer_runtime()

    poses_raw = list(ils_res.get("poses", []) or [])
    if not poses_raw:
        raise DockingPipelineError(
            "hip_ils_invalid_result: HIP ILS provider returned no poses for "
            "this ligand; fail-closed",
            error_code="hip_ils_invalid_result",
        )
    receptor_validity_roles = _receptor_validity_roles(receptor)
    evaluated: list[dict[str, Any]] = []
    full_pose_coords: list[np.ndarray] = []
    for order, pose in enumerate(poses_raw, start=1):
        pose_total_score = float(
            pose.get(
                "total_score",
                pose.get("score", pose.get("grid_energy", 0.0)),
            )
        )
        coords_np = np.ascontiguousarray(
            np.asarray(pose["coordinates"], dtype=np.float64)
        )
        if coords_np.ndim != 2 or coords_np.shape[1] != 3:
            raise ValueError("hip_ils pose coordinates must have shape [N,3]")
        if not bool(np.isfinite(coords_np).all()):
            raise ValueError("hip_ils pose coordinates must be finite")
        output_coordinates = np.ascontiguousarray(
            coords_np[:orig_ligand_count].copy()
        )
        full_pose_coords.append(coords_np.copy())
        diagnostic = diagnose_pose(
            output_coordinates,
            orig_ligand_elements,
            receptor_coordinates,
            receptor_elements,
            receptor_roles=receptor_validity_roles,
            bond_pairs=orig_ligand_bond_pairs,
            algorithm="sparse",
            reference_ligand_system=ligand_original,
            reference_ligand_coordinates=orig_ligand_coordinates,
            reference_stereochemistry_profile=ref_profile,
        )
        evaluated.append(
            {
                "candidate_id": (
                    f"ils_{order:03d}_c0_w{int(pose.get('worker_id', 0))}"
                ),
                "proposal_index": order - 1,
                "search_rank": order,
                "search_score": float(
                    pose.get("grid_energy", pose_total_score)
                ),
                "score": pose_total_score,
                "score_terms": dict(pose.get("score_terms", {})),
                "rotor_count": int(nested_topology.n_rot),
                "refined": bool(refine),
                "refinement": {
                    "status": "converged",
                    "backend": "hip_ils_cpu_exact_f64_polish",
                    "rotor_count": int(nested_topology.n_rot),
                    "polish_evals": int(pose.get("polish_evals", 0)),
                    "grid_energy": float(
                        pose.get("grid_energy", pose_total_score)
                    ),
                    "rejected_by_greedy_guard": False,
                },
                "position": [
                    float(v) for v in pose.get("translation", [0.0, 0.0, 0.0])
                ],
                "quaternion": [
                    float(v) for v in pose.get("quaternion", [1.0, 0.0, 0.0, 0.0])
                ],
                "coordinates": output_coordinates.tolist(),
                "validity": _validity_payload(diagnostic),
                "interactions": {},
            }
        )
    timings["evaluate"] = time.perf_counter() - started
    rescorer_r2_summary: dict[str, Any] = {"enabled": False}
    rescorer_r3_summary: dict[str, Any] = {"enabled": False}
    if effective_rescorer_r2_enabled:
        phase = time.perf_counter()
        from betelgeuze_engine_v2.docking.rescorer_r2 import (
            FEATURE_NAMES as _R2_FEATURE_NAMES,
            R2ComplexContext as _R2ComplexContext,
            compute_pose_raw_features as _compute_r2_raw_features,
            load_rescorer_r2_model as _load_r2_model,
            normalize_complex_features as _normalize_r2_features,
        )

        r2_ctx = _R2ComplexContext.from_prepared(
            receptor,
            ligand,
            scorer_v2_session,
            ligand_reference_coordinates=ligand.coordinates_np[0],
        )
        raw_feature_dicts = [
            _compute_r2_raw_features(
                r2_ctx,
                np.asarray(full_coords, dtype=np.float64),
                item["score_terms"],
            )
            for item, full_coords in zip(evaluated, full_pose_coords)
        ]
        valid_flags = [
            bool(item["validity"].get("valid")) for item in evaluated
        ]
        feature_matrix = _normalize_r2_features(raw_feature_dicts, valid_flags)
        r2_model = _load_r2_model(rescorer_r2_model)
        delta_scores = (
            r2_model.predict(feature_matrix) if r2_model is not None else None
        )
        combined_scores = (
            _combined_rescore_scores(evaluated, delta_scores)
            if delta_scores is not None
            else None
        )
        for index, item in enumerate(evaluated):
            raw = raw_feature_dicts[index]
            item["rescorer_r2_features"] = [
                float(v) for v in feature_matrix[index]
            ]
            item["e_internal_total"] = float(
                item["score_terms"].get("internal", 0.0) or 0.0
            )
            item["e_internal_repulsive_only"] = float(
                raw["E_int_repulsive_only"]
            )
            if delta_scores is not None:
                item["rescore_delta"] = float(delta_scores[index])
                if combined_scores is not None:
                    item["rescore_score"] = float(combined_scores[index])
                else:
                    item["rescore_score"] = float(
                        item["score"] + delta_scores[index]
                    )
        timings["rescorer_r2"] = time.perf_counter() - phase
        if delta_scores is not None:
            _sort_poses_native(
                evaluated, score_key="rescore_score"
            )
        else:
            _sort_poses_native(evaluated)
        rescorer_r2_summary = {
            "enabled": True,
            "model_applied": r2_model is not None,
            "feature_dim": len(_R2_FEATURE_NAMES),
            "feature_names": list(_R2_FEATURE_NAMES),
            "overhead_sec": float(timings["rescorer_r2"]),
            "claim_safe": False,
            "normalization": "valid_pool_median_centered_except_mmff_pool_min",
        }
        if rescorer_r3_model is not None:
            phase_r3 = time.perf_counter()
            from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
                build_pair_context as _build_r3_pair_context,
                extract_pair_geometry as _extract_r3_pair_geometry,
                load_rescorer_r3_model as _load_r3_model,
            )

            r3_model = _load_r3_model(rescorer_r3_model)
            phase_ctx = time.perf_counter()
            r3_pctx = _build_r3_pair_context(r2_ctx)
            phase_feat = time.perf_counter()
            r3_geoms = [
                _extract_r3_pair_geometry(
                    r2_ctx,
                    r3_pctx,
                    np.asarray(
                        full_pose_coords[int(item["proposal_index"])],
                        dtype=np.float64,
                    ),
                )
                for item in evaluated
            ]
            r3_r2_feats = np.asarray(
                [
                    feature_matrix[int(item["proposal_index"])]
                    for item in evaluated
                ],
                dtype=np.float32,
            )
            r3_deltas = (
                r3_model.predict_geometry(
                    r3_geoms, r2_features=r3_r2_feats
                )
                if r3_model is not None
                else None
            )
            if r3_deltas is not None:
                r3_anchor = str(getattr(r3_model, "anchor", "e_v040"))
                for item, r3_delta in zip(evaluated, r3_deltas):
                    anchor_score = (
                        float(item.get("score", 0.0))
                        if r3_anchor == "b0"
                        else float(
                            item.get(
                                "rescore_score", item.get("score", 0.0)
                            )
                        )
                    )
                    item["rescorer_r3_delta"] = float(r3_delta)
                    item["rescorer_r3_score"] = float(
                        anchor_score + float(r3_delta)
                    )
                _sort_poses_native(
                    evaluated, score_key="rescorer_r3_score"
                )
            phase_infer = time.perf_counter()
            timings["rescorer_r3_context"] = phase_ctx - phase_r3
            timings["rescorer_r3_extract"] = phase_feat - phase_ctx
            timings["rescorer_r3_infer"] = phase_infer - phase_feat
            timings["rescorer_r3_pair_nn"] = phase_infer - phase_r3
            timings["rescorer_total"] = float(
                timings["rescorer_r2"] + timings["rescorer_r3_pair_nn"]
            )
            rescorer_r3_summary = {
                "enabled": True,
                "model_applied": r3_model is not None,
                "claim_safe": False,
                "alpha_max": float(getattr(r3_model, "alpha_max", 5.0)),
                "normalization": str(
                    getattr(r3_model, "normalization", "sqrt_n_heavy")
                ),
                "n_members": int(getattr(r3_model, "n_members", 0)),
                "params_per_member": list(
                    getattr(r3_model, "member_param_counts", [])
                ),
                "timings_sec": {
                    "context": float(timings["rescorer_r3_context"]),
                    "extract": float(timings["rescorer_r3_extract"]),
                    "infer": float(timings["rescorer_r3_infer"]),
                    "total": float(timings["rescorer_r3_pair_nn"]),
                    "total_rescoring": float(timings["rescorer_total"]),
                },
            }
    else:
        _sort_poses_native(evaluated)
    all_evaluated_count = len(evaluated)
    evaluated_top = evaluated[: min(top_k, len(evaluated))]
    if resolved_rescorer_model == "r4":
        if r2_ctx is None:
            raise _r4_rescorer_error(
                "R2ComplexContext unavailable for R4-PoseVS"
            )
        rescorer_r4_summary = _apply_r4_to_selected_poses(
            evaluated_top,
            full_pose_coords=full_pose_coords,
            r2_ctx=r2_ctx,
        )
        rescorer_r4_csv_path = _write_rescorer_r4_summary_csv(
            out_path / "rescorer_r4_summary.csv",
            evaluated_top,
        )
    for item in evaluated_top:
        item["interactions"] = analyze_pose_interactions(
            receptor,
            ligand_original,
            np.asarray(item["coordinates"], dtype=np.float64),
        )
    ranking: list[dict[str, Any]] = []
    for rank, item in enumerate(evaluated_top, start=1):
        entry = {
            key: value for key, value in item.items() if key != "coordinates"
        }
        entry["rank"] = rank
        entry["score_units"] = SCORER_SCORE_UNITS
        ranking.append(entry)

    pose_payload = {
        "run_id": run_id,
        "claim_safe": False,
        "claim_safe_reason": CLAIM_SAFE_REASON,
        "coordinate_unit": "angstrom",
        "score_units": SCORER_SCORE_UNITS,
        "rotor_count": int(nested_topology.n_rot),
        "ligand_atoms": [
            {"index": atom.index, "name": atom.name, "element": atom.element}
            for atom in ligand_original.atoms
        ],
        "pose_count": len(evaluated_top),
        "poses": [
            {
                "rank": index + 1,
                "candidate_id": item["candidate_id"],
                "score": item["score"],
                "score_terms": item["score_terms"],
                "rotor_count": item["rotor_count"],
                "refined": item["refined"],
                "coordinates": item["coordinates"],
                "validity": item["validity"],
                **_r4_pose_payload_fields(item),
            }
            for index, item in enumerate(evaluated_top)
        ],
        "all_polished_poses": [
            {
                "rank": index + 1,
                "candidate_id": item["candidate_id"],
                "score": item["score"],
                "coordinates": item["coordinates"],
                "validity": item["validity"],
                **_r4_pose_payload_fields(item),
            }
            for index, item in enumerate(evaluated)
        ],
    }
    _write_json(out_path / "top_poses.json", pose_payload)
    _write_pose_pdb(
        out_path / "top_poses.pdb",
        receptor_original,
        ligand_original,
        evaluated_top,
    )
    sdf_path, sdf_error = _write_top_poses_sdf(
        out_path / "top_poses.sdf", ligand_original, evaluated_top
    )
    grid_hit = bool(ils_res.get("grid_cache_hit", False))
    resolved_grid_precision = str(
        ils_res.get("grid_precision", grid_precision)
    )
    grid_cache_hits = 1 if grid_hit else 0
    grid_cache_misses = 0 if grid_hit else 1
    grid_cache_hit_rate = (
        float(grid_cache_hits)
        / float(grid_cache_hits + grid_cache_misses)
        if (grid_cache_hits + grid_cache_misses) > 0
        else 0.0
    )
    total_mc_evals = int(ils_res.get("total_mc_evals") or 0)
    summary: dict[str, Any] = {
        "run_id": run_id,
        "status": "ok",
        "engine_version": ENGINE_VERSION,
        "claim_safe": False,
        "claim_safe_reason": CLAIM_SAFE_REASON,
        "receptor_path": str(receptor_file.resolve()),
        "ligand_path": str(ligand_file.resolve()),
        "inputs_sha256": inputs_sha256,
        "pocket": pocket_definition,
        "top_k": top_k,
        "refine": refine,
        "max_conformers": int(max_conformers),
        **_receptor_cleaning_summary(
            receptor_cleaning_mode,
            resolved_altloc_policy,
            resolved_connectivity_policy,
        ),
        "conformers": {
            "method": "ils_direct_input_single_conformer",
            "requested": 1,
            "generated": 1,
            "selected": 1,
            "claim_safe": False,
        },
        "score_units": SCORER_SCORE_UNITS,
        "rotor_count": int(nested_topology.n_rot),
        "rotors_detected": [
            {"axis_atom_a": a, "axis_atom_b": b}
            for a, b in nested_topology.rotatable_bonds
        ],
        "large_ring_rigid_fallback": False,
        "large_ring_fallback_reason": "",
        "orig_ligand_atom_count": orig_ligand_count,
        "receptor_occupancy_audit": dict(
            receptor_original.metadata.get("occupancy_audit", {})
        ),
        "orig_receptor_atom_count": orig_receptor_count,
        "receptor_crop": receptor_crop,
        "protonation": protonation_summary,
        "search_backend": "hip_ils",
        "grid_precision": resolved_grid_precision,
        "grid_cache_hits": int(grid_cache_hits),
        "grid_cache_misses": int(grid_cache_misses),
        "grid_cache_hit_rate": float(grid_cache_hit_rate),
        "metal_coordination": False,
        "keep_binding_waters": False,
        "backend": {
            "search": "hip_ils",
            "scoring": SCORER_V2_BACKEND_ID,
            "refinement": (
                "hip_ils_cpu_exact_f64_polish" if refine else None
            ),
            "validity": "p0_validity.sparse",
            "io": "betelgeuze_engine_v2.io",
        },
        "scoring": {
            "backend": SCORER_V2_BACKEND_ID,
            "score_units": SCORER_SCORE_UNITS,
            "scorer_id": "scorer_v2_base_nd",
            "scorer_version": "v2",
            "validated_for_docking_ranking": False,
            "claim_safe": False,
            "receptor_crop": receptor_crop,
            "candidate_failure_count": 0,
            "candidate_failures": [],
        },
        "search": {
            "backend": "hip_ils",
            "seed": SEARCH_SEED,
            "exhaustiveness": int(ils_exhaustiveness),
            "mc_steps_per_worker": int(
                ils_res.get("mc_steps_per_worker", 0)
            ),
            "total_mc_evals": total_mc_evals,
            "thread_count": int(eff_threads),
            "grid_spacing": float(ils_grid_spacing),
            "grid_precision": resolved_grid_precision,
            "grid_cache_hits": int(grid_cache_hits),
            "grid_cache_misses": int(grid_cache_misses),
            "grid_cache_hit_rate": float(grid_cache_hit_rate),
            "grid_dims": list(ils_res.get("grid_dims", [])),
            "grid_n_lig_types": int(ils_res.get("grid_n_lig_types", 0)),
            "conformer_count": 1,
            "polished_basin_count": int(all_evaluated_count),
            "provider_batch": dict(provider_batch_info),
            "gpu_timings_ms": dict(ils_res.get("gpu_timings_ms", {})),
            "provider_backend": str(ils_res.get("backend", "hip_ils")),
        },
        **(
            {"rescorer_r2": rescorer_r2_summary}
            if rescorer_r2_enabled
            else {}
        ),
        **(
            {"rescorer_r3": rescorer_r3_summary}
            if rescorer_r3_model is not None
            else {}
        ),
        **(
            {
                "rescorer_model": resolved_rescorer_model,
                "rescorer_r4": rescorer_r4_summary,
                **{
                    name: rescorer_r4_summary.get(name)
                    for name in R4_RESCORER_FIELDS
                },
            }
            if rescorer_r4_summary is not None
            else {}
        ),
        "ranking": ranking,
        "counts": {
            "receptor_atoms": orig_receptor_count,
            "protonated_receptor_atoms": receptor.atom_count,
            "scoring_receptor_atoms": receptor.atom_count,
            "scoring_receptor_residues": len(receptor.residues),
            "ligand_atoms": orig_ligand_count,
            "protonated_ligand_atoms": ligand.atom_count,
            "ligand_bonds": len(ligand_original.bonds),
            "protonated_ligand_bonds": len(ligand.bonds),
            "rotor_count": int(nested_topology.n_rot),
            "scored_candidates": int(all_evaluated_count),
            "conformers_selected": 1,
            "scoring_failures": 0,
            "ranked_candidates": len(ranking),
            "refined_candidates": sum(
                1 for p in ranking if p["refined"]
            ),
            "evaluated_candidates": int(all_evaluated_count),
            "valid_poses": sum(
                1 for p in ranking if p["validity"].get("valid")
            ),
        },
        "timings_sec": timings,
        "elapsed_sec": time.perf_counter() - started,
        "outputs": {
            "summary": "summary.json",
            "top_poses_json": "top_poses.json",
            "top_poses_pdb": "top_poses.pdb",
            "top_poses_sdf": (
                "top_poses.sdf" if sdf_path is not None else None
            ),
            **(
                {"rescorer_r4_summary_csv": "rescorer_r4_summary.csv"}
                if rescorer_r4_csv_path is not None
                else {}
            ),
        },
    }
    if sdf_path is None:
        summary["sdf_export_error"] = sdf_error or "SDF export failed"
    _write_json(out_path / "summary.json", summary)
    receipt = {
        "run_id": run_id,
        "status": "ok",
        "inputs_sha256": inputs_sha256,
        "outputs": {
            key: value
            for key, value in summary["outputs"].items()
            if isinstance(value, str)
        },
        "elapsed_sec": time.perf_counter() - started,
        "error": None,
    }
    if rescorer_r4_summary is not None:
        receipt["rescorer_model"] = "r4"
        receipt["rescorer_r4"] = rescorer_r4_summary
        receipt.update(
            {
                name: rescorer_r4_summary.get(name)
                for name in R4_RESCORER_FIELDS
            }
        )
    _write_json(out_path / "receipt.json", receipt)
    return summary


def _finalize_hip_ils_streaming_case(
    context: Mapping[str, Any],
    compact: Mapping[str, Any],
    *,
    top_k: int,
    refine: bool,
    max_conformers: int,
) -> dict[str, Any]:
    """Write truthful compact-result job artifacts for streamed VS batches.

    The w3 streamer deliberately keeps compact score/pose descriptors without
    full coordinates.  When raw provider results are unavailable (e.g. a
    checkpointed/resumed compact entry or mocked streamer), this helper writes
    score metadata only and records ``geometry_available=False`` instead of
    fabricating pose coordinates.
    """

    out_path = Path(context["out_path"])
    run_id = str(context["run_id"])
    started = float(context["started"])
    inputs_sha256 = dict(context["inputs_sha256"])
    top_k_rows = compact.get("top_k")
    if not isinstance(top_k_rows, (list, tuple)):
        top_k_rows = []
    ranking: list[dict[str, Any]] = []
    for index, compact_pose in enumerate(
        top_k_rows[: max(1, int(top_k))], start=1
    ):
        if not isinstance(compact_pose, Mapping):
            continue
        score = compact_pose.get(
            "total_score", compact_pose.get("grid_energy")
        )
        if not isinstance(score, (int, float)) or isinstance(score, bool):
            score = 0.0
        fields = _vs_compact_r4_fields(
            {"top_k": [compact_pose]}
        )
        ranking.append(
            {
                "rank": index,
                "candidate_id": str(
                    compact_pose.get(
                        "candidate_id",
                        f"stream_{index:03d}",
                    )
                ),
                "score": float(score),
                "score_terms": dict(
                    compact_pose.get("score_terms", {}) or {}
                ),
                "refined": bool(refine),
                "validity": {"valid": None, "streaming_compact_only": True},
                "streaming_compact_only": True,
                "geometry_available": False,
                "coordinates_sha256": compact_pose.get(
                    "coordinates_sha256"
                ),
                "translation": list(
                    compact_pose.get("translation", []) or []
                ),
                "quaternion": list(
                    compact_pose.get("quaternion", []) or []
                ),
                "torsions": list(
                    compact_pose.get("torsions", []) or []
                ),
                **fields,
            }
        )
    summary: dict[str, Any] = {
        "run_id": run_id,
        "status": "ok",
        "engine_version": ENGINE_VERSION,
        "claim_safe": False,
        "claim_safe_reason": CLAIM_SAFE_REASON,
        "receptor_path": str(Path(context["receptor_file"]).resolve()),
        "ligand_path": str(Path(context["ligand_file"]).resolve()),
        "inputs_sha256": inputs_sha256,
        "pocket": dict(context["pocket_definition"]),
        "top_k": int(top_k),
        "refine": bool(refine),
        "max_conformers": int(max_conformers),
        "search_backend": "hip_ils",
        "streaming_compact_only": True,
        "geometry_available": False,
        "geometry_unavailable_reason": (
            "vs_streamer_compact_result_without_coordinates; "
            "no pose geometry fabricated"
        ),
        "result_sha256": compact.get("result_sha256"),
        "ranking": ranking,
        "counts": {
            "ranked_candidates": len(ranking),
            "evaluated_candidates": len(ranking),
            "valid_poses": 0,
            "geometry_available": False,
        },
        "timings_sec": dict(context.get("timings", {})),
        "elapsed_sec": max(0.0, time.perf_counter() - started),
        "outputs": {
            "summary": "summary.json",
            "top_poses_json": "top_poses.json",
            "top_poses_sdf": None,
        },
    }
    _write_json(out_path / "top_poses.json", {
        "run_id": run_id,
        "claim_safe": False,
        "streaming_compact_only": True,
        "geometry_available": False,
        "poses": [
            {
                "rank": index + 1,
                "case_id": compact.get("case_id"),
                **(
                    dict(compact_pose)
                    if isinstance(compact_pose, Mapping)
                    else {}
                ),
            }
            for index, compact_pose in enumerate(top_k_rows[: max(1, int(top_k))])
        ],
    })
    receipt = {
        "run_id": run_id,
        "status": "ok",
        "inputs_sha256": inputs_sha256,
        "outputs": {"summary": "summary.json", "top_poses_json": "top_poses.json"},
        "elapsed_sec": summary["elapsed_sec"],
        "error": None,
        "streaming_compact_only": True,
        "geometry_available": False,
    }
    _write_json(out_path / "summary.json", summary)
    _write_json(out_path / "receipt.json", receipt)
    return summary


def run_hip_ils_docking_batch_pipeline(
    receptor_path: str | Path,
    jobs: Sequence[Mapping[str, Any]],
    *,
    pocket: Mapping[str, Any] | str | Path | None = None,
    top_k: int = 5,
    refine: bool = True,
    max_conformers: int = DEFAULT_MAX_CONFORMERS,
    scorer_version: str = "v2",
    scorer_v2_config: Any | None = None,
    search_engine: str | None = "ils",
    ils_exhaustiveness: int = 16,
    ils_mc_steps: int = 0,
    ils_n_polish: int = 32,
    ils_thread_count: int | None = None,
    ils_grid_spacing: float = 0.30,
    rescorer_r2_enabled: bool = False,
    rescorer_r2_model: Any | None = None,
    rescorer_r3_model: Any | None = None,
    rescorer_model: str | None = None,
    receptor_cleaning: str | bool | None = "strict",
    receptor_altloc_policy: str | None = None,
    receptor_connectivity_policy: str | None = None,
    grid_precision: str = "f32",
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
    flex_residues: Sequence[str] | None = None,
    guided_seeds: bool = False,
    post_relax: bool = False,
    search_backend: str = "hip_ils",
    vs_streaming: bool = False,
    top_percent: float = 10.0,
    checkpoint_path: str | os.PathLike[str] | None = None,
    vs_batch_size: int = 64,
    vs_resume: bool = True,
    vs_hits_csv_path: str | os.PathLike[str] | None = None,
    enrichment_ready_path: str | os.PathLike[str] | None = None,
    vs_max_new_batches: int | None = None,
    vs_store_top_pose_coords: bool = False,
    vs_engine_build_sha256: str | None = None,
) -> dict[str, Any]:
    """Run a real multi-ligand GPU HIP ILS batch via one batch entrypoint call.

    All ligands share one receptor/pocket/scorer configuration so the provider
    executes one wave-split batch launch per <=max_batch_workgroups chunk.
    Each job gets its normal summary/pose artifacts written into its own dir.
    """

    if not jobs:
        return {"results": [], "provider_summary": {}}
    if vs_streaming:
        if (
            isinstance(top_percent, bool)
            or not isinstance(top_percent, (int, float))
            or not math.isfinite(float(top_percent))
            or not (0.0 < float(top_percent) <= 100.0)
        ):
            raise ValueError("top_percent must be a finite number in (0, 100]")
        if (
            isinstance(vs_batch_size, bool)
            or not isinstance(vs_batch_size, int)
            or not (1 <= vs_batch_size <= 256)
        ):
            raise ValueError("vs_batch_size must be an integer in [1, 256]")
        if vs_max_new_batches is not None and (
            isinstance(vs_max_new_batches, bool)
            or not isinstance(vs_max_new_batches, int)
            or vs_max_new_batches < 1
        ):
            raise ValueError("vs_max_new_batches must be a positive integer")
        if not isinstance(vs_store_top_pose_coords, bool):
            raise ValueError("vs_store_top_pose_coords must be a bool")
        try:
            streamer_module = importlib.import_module(
                "betelgeuze_engine_v2.docking.vs_batch_streamer"
            )
        except Exception as exc:  # noqa: BLE001 - fail closed
            raise DockingPipelineError(
                "hip_ils_unavailable: vs_batch_streamer module is "
                f"unavailable: {type(exc).__name__}: {exc}; fail-closed",
                error_code="hip_ils_unavailable",
            ) from exc
        if not callable(
            getattr(streamer_module, "stream_vs_batch", None)
        ):
            raise DockingPipelineError(
                "hip_ils_unavailable: vs_batch_streamer.stream_vs_batch is "
                "missing; fail-closed",
                error_code="hip_ils_unavailable",
            )
    if rescorer_model is not None and rescorer_model not in R4_RESCORER_CHOICES:
        raise ValueError("rescorer_model must be 'r35' or 'r4'")
    resolved_rescorer_model = "r4" if rescorer_model == "r4" else None
    r4_weights_sha256: str | None = None
    r4_feature_schema_version: str | None = None
    r4_weights_path: Path | None = None
    if resolved_rescorer_model == "r4":
        if scorer_version != "v2":
            raise DockingPipelineError(
                "rescorer_unavailable: R4-PoseVS requires "
                "scorer_version='v2'; fail-closed; no silent r35 fallback",
                error_code="rescorer_unavailable",
            )
        _load_r4_rescorer_runtime()
        (
            r4_weights_sha256,
            r4_feature_schema_version,
            r4_weights_path,
        ) = vs_rescorer_checkpoint_identity("r4")
    if str(search_backend) != "hip_ils":
        raise DockingPipelineError(
            "hip_ils_unavailable: run_hip_ils_docking_batch_pipeline requires "
            "search_backend='hip_ils'; fail-closed",
            error_code="hip_ils_unavailable",
        )
    if metal_coordination or keep_binding_waters or flex_residues is not None:
        unsupported = [
            name
            for name, enabled in (
                ("metal_coordination", metal_coordination),
                ("keep_binding_waters", keep_binding_waters),
                ("flex_residues", flex_residues is not None),
            )
            if enabled
        ]
        raise DockingPipelineError(
            "hip_ils_unsupported_physics: search_backend='hip_ils' does not "
            f"support {', '.join(unsupported)}; fail-closed (no silent ignore "
            "and no CPU fallback)",
            error_code="hip_ils_unsupported_physics",
        )
    if guided_seeds or post_relax:
        raise DockingPipelineError(
            "hip_ils_unsupported_physics: HIP ILS direct batch entrypoint does "
            "not support guided_seeds/post_relax; fail-closed",
            error_code="hip_ils_unsupported_physics",
        )
    if scorer_version != "v2":
        raise DockingPipelineError(
            "hip_ils_unavailable: search_backend='hip_ils' requires "
            "scorer_version='v2'; fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    if search_engine not in (None, "ils"):
        raise DockingPipelineError(
            "hip_ils_unavailable: search_backend='hip_ils' requires "
            "search_engine='ils'; fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    if not isinstance(grid_precision, str) or grid_precision not in GRID_PRECISION_CHOICES:
        raise ValueError("grid_precision must be 'f64' or 'f32'")
    if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1:
        raise ValueError("top_k must be a positive integer")
    if not isinstance(refine, bool):
        raise ValueError("refine must be a bool")
    if not isinstance(max_conformers, int) or isinstance(max_conformers, bool):
        raise ValueError("max_conformers must be a positive integer")

    _provider_module, batch_runner, provider_probe = (
        _load_hip_ils_batch_provider()
    )
    # The provider contract caps a single batch launch at 4096 workgroups.
    # Chunk the request by requested exhaustiveness so every provider call is
    # one <=4096 workgroup GPU batch launch.
    max_batch_workgroups = 4096
    max_batch_ligands = int(
        provider_probe.get("max_batch_ligands", 256) or 256
    )
    if max_batch_ligands <= 0 or max_batch_ligands > 256:
        max_batch_ligands = 256
    eff_threads = _hip_batch_elapsed_threads(ils_thread_count)
    (
        receptor_cleaning_mode,
        resolved_altloc_policy,
        resolved_connectivity_policy,
    ) = _resolve_receptor_cleaning(
        receptor_cleaning,
        receptor_altloc_policy,
        receptor_connectivity_policy,
    )
    receptor_file = Path(receptor_path)
    receptor_original = _load_structure(
        receptor_file,
        "receptor",
        backend="numpy",
        altloc_policy=resolved_altloc_policy,
        connectivity_policy=resolved_connectivity_policy,
    )
    receptor_sha256 = _sha256_file(receptor_file)
    config_cls = _scorer_v2_config_class()
    v2_cfg = (
        scorer_v2_config
        if isinstance(scorer_v2_config, config_cls)
        else config_cls()
    )
    v2_cfg = _apply_scorer_v2_option_flags(
        v2_cfg,
        metal_coordination=False,
        keep_binding_waters=False,
    )
    want_ils = search_engine == "ils" or (
        search_engine is None
        and v2_cfg.hbond_mode == "nondirectional"
        and v2_cfg.w_elec == 0.0
    )
    if not want_ils:
        raise DockingPipelineError(
            "hip_ils_unavailable: search_backend='hip_ils' requires the "
            "flagship v2 ILS scorer configuration; fail-closed; no CPU fallback",
            error_code="hip_ils_unavailable",
        )
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Session
    from betelgeuze_engine_v2.docking.p0_validity.stereochemistry import (
        derive_stereochemistry_reference,
    )
    from betelgeuze_engine_v2.docking.torsion_tree import (
        detect_nested_rotatable_bonds,
    )

    job_paths: list[dict[str, Any]] = []
    first_ligand_original = None
    shared_pocket_definition: dict[str, Any] | None = None
    for index, job in enumerate(jobs):
        job_id = str(job["job_id"])
        out_dir = Path(job["out_dir"])
        ligand_path = Path(job["ligand_path"])
        ligand_original = _load_structure(
            ligand_path, "ligand", backend="numpy"
        )
        orig_coords = ligand_original.coordinates_np[0].copy()
        orig_elements = [atom.element for atom in ligand_original.atoms]
        if shared_pocket_definition is None:
            shared_pocket_definition = _parse_pocket(
                pocket, orig_coords, orig_elements
            )
            first_ligand_original = ligand_original
        job_paths.append(
            {
                "job_id": job_id,
                "out_dir": out_dir,
                "ligand_path": ligand_path,
                "ligand_original": ligand_original,
                "orig_coords": orig_coords,
                "orig_elements": orig_elements,
            }
        )
    assert shared_pocket_definition is not None
    pocket_definition = shared_pocket_definition

    records: list[dict[str, Any]] = []
    prepared_cases: list[dict[str, Any]] = []
    prepared_indices: list[int] = []
    for index, info in enumerate(job_paths):
        job_id = str(info["job_id"])
        out_dir = Path(info["out_dir"])
        ligand_path = Path(info["ligand_path"])
        started = time.perf_counter()
        run_id = (
            f"dock-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-"
            f"{uuid4().hex[:8]}"
        )
        inputs_sha256 = {
            "receptor": receptor_sha256,
            "ligand": (
                _sha256_file(ligand_path) if ligand_path.is_file() else None
            ),
        }
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            ligand_original = info["ligand_original"]
            orig_coords = info["orig_coords"]
            orig_elements = info["orig_elements"]
            orig_ligand_count = ligand_original.atom_count
            orig_ligand_bond_pairs = tuple(
                (bond.atom_i, bond.atom_j) for bond in ligand_original.bonds
            )
            phase = time.perf_counter()
            receptor, ligand, charge_metadata = prepare_scoring_systems(
                receptor_original,
                ligand_original,
                pocket=pocket_definition,
            )
            timings: dict[str, float] = {"load": 0.0}
            receptor, receptor_crop = crop_receptor_to_pocket(
                receptor,
                pocket_definition,
                pair_cutoff_angstrom=MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
                margin_angstrom=4.0,
            )
            timings["prepare"] = time.perf_counter() - phase
            nested_topology = detect_nested_rotatable_bonds(ligand)
            scorer_v2_session = ScorerV2Session(
                receptor,
                ligand,
                pocket_definition["center"],
                pocket_definition["size"],
                rotors=nested_topology.as_p0_rotors_for_rigid_groups(),
                config=v2_cfg,
            )
            ligand_coordinates = ligand.coordinates_np[0].copy()
            ref_profile = None
            try:
                ref_profile = derive_stereochemistry_reference(
                    ligand_original, orig_coords
                )
            except Exception:
                ref_profile = None
            raw_protonation = dict(charge_metadata.get("protonation", {}) or {})
            protonation_summary = {
                **raw_protonation,
                "receptor_added_h": int(
                    raw_protonation.get(
                        "receptor_added_h",
                        max(0, receptor.atom_count - receptor_original.atom_count),
                    )
                ),
                "receptor_total_h": int(
                    raw_protonation.get(
                        "receptor_total_h",
                        sum(
                            1
                            for atom in receptor.atoms
                            if str(atom.element).upper() == "H"
                        ),
                    )
                ),
                "receptor_donors": int(
                    raw_protonation.get("receptor_donors", 0)
                ),
                "receptor_orig_atom_count": receptor_original.atom_count,
                "ligand_added_h": int(
                    raw_protonation.get(
                        "ligand_added_h",
                        max(0, ligand.atom_count - orig_ligand_count),
                    )
                ),
                "ligand_total_atoms": int(
                    raw_protonation.get("ligand_total_atoms", ligand.atom_count)
                ),
                "ligand_total_h": int(
                    raw_protonation.get(
                        "ligand_total_h",
                        sum(
                            1
                            for atom in ligand.atoms
                            if str(atom.element).upper() == "H"
                        ),
                    )
                ),
                "ligand_orig_atom_count": orig_ligand_count,
                "ligand_donors": int(
                    raw_protonation.get("ligand_donors", 0)
                ),
                "used_rdkit": bool(
                    raw_protonation.get(
                        "used_rdkit", charge_metadata.get("rdkit_used", False)
                    )
                ),
                "method_id": str(raw_protonation.get("method_id", "") or ""),
                "ligand_method_id": str(
                    charge_metadata.get("ligand_method_id", "") or ""
                ),
                "receptor_method_id": str(
                    charge_metadata.get("receptor_method_id", "") or ""
                ),
            }
            case = {
                "case_id": job_id,
                "scorer_v2_session": scorer_v2_session,
                "polish_ctx": scorer_v2_session._native,
                "ref_coords": ligand_coordinates,
                "heavy_mask": list(nested_topology.heavy_mask),
                "bonds": list(nested_topology.bonds),
                "rotatable_bonds": list(nested_topology.rotatable_bonds),
            }
            context = {
                "job_id": job_id,
                "out_path": out_dir,
                "run_id": run_id,
                "started": started,
                "inputs_sha256": inputs_sha256,
                "receptor_file": receptor_file,
                "ligand_file": ligand_path,
                "receptor_original": receptor_original,
                "ligand_original": ligand_original,
                "receptor": receptor,
                "ligand": ligand,
                "receptor_crop": receptor_crop,
                "pocket_definition": pocket_definition,
                "nested_topology": nested_topology,
                "scorer_v2_session": scorer_v2_session,
                "orig_receptor_count": receptor_original.atom_count,
                "orig_ligand_count": orig_ligand_count,
                "orig_ligand_coordinates": orig_coords,
                "orig_ligand_elements": orig_elements,
                "orig_ligand_bond_pairs": orig_ligand_bond_pairs,
                "ref_profile": ref_profile,
                "protonation_summary": protonation_summary,
                "timings": timings,
            }
            records.append(
                {
                    "job_id": job_id,
                    "status": "prepared",
                    "out_dir": out_dir,
                    "run_id": run_id,
                    "started": started,
                    "inputs_sha256": inputs_sha256,
                    "context": context,
                }
            )
            prepared_indices.append(len(records) - 1)
            prepared_cases.append(case)
        except Exception as exc:
            failed = _failed_result(
                out_dir,
                run_id,
                started,
                inputs_sha256,
                f"{type(exc).__name__}: {exc}",
                error_code=getattr(exc, "error_code", None),
            )
            records.append(
                {
                    "job_id": job_id,
                    "status": "failed",
                    "out_dir": out_dir,
                    "error": f"{type(exc).__name__}: {exc}",
                    "error_code": getattr(exc, "error_code", None),
                    "summary": failed,
                }
            )

    stream_result: dict[str, Any] | None = None
    stream_checkpoint_hashes: dict[str, Any] = {}
    if vs_streaming:
        provider_cases_all = [
            {
                "case_id": str(records[record_index]["job_id"]),
                "scorer_v2_session": records[record_index]["context"][
                    "scorer_v2_session"
                ],
                "polish_ctx": records[record_index]["context"][
                    "scorer_v2_session"
                ]._native,
                "ref_coords": records[record_index]["context"]["ligand"]
                .coordinates_np[0]
                .copy(),
                "heavy_mask": list(
                    records[record_index]["context"][
                        "nested_topology"
                    ].heavy_mask
                ),
                "bonds": list(
                    records[record_index]["context"][
                        "nested_topology"
                    ].bonds
                ),
                "rotatable_bonds": list(
                    records[record_index]["context"][
                        "nested_topology"
                    ].rotatable_bonds
                ),
            }
            for record_index in prepared_indices
        ]
        raw_results: dict[str, dict[str, Any]] = {}
        raw_dir = (
            vs_raw_sidecar_dir(checkpoint_path)
            if checkpoint_path is not None
            else None
        )
        raw_manifest_sha256: str | None = None
        if raw_dir is not None and raw_dir.exists():
            if not vs_resume:
                try:
                    if raw_dir.is_dir():
                        shutil.rmtree(raw_dir)
                    else:
                        raw_dir.unlink()
                except OSError as exc:
                    raise DockingPipelineError(
                        f"checkpoint_corrupted: unable to reset raw sidecars for non-resumed run: {exc}",
                        error_code="checkpoint_corrupted",
                    ) from exc
            else:
                try:
                    raw_results, raw_manifest_sha256 = vs_load_raw_sidecars(
                        raw_dir, checkpoint_path=checkpoint_path
                    )
                except Exception as exc:  # noqa: BLE001 - fail closed raw mismatch
                    code = (
                        vs_checkpoint_error_code(exc)
                        or "checkpoint_corrupted"
                    )
                    raise DockingPipelineError(
                        f"{code}: raw sidecar integrity failure: {exc}",
                        error_code=code,
                    ) from exc
        ligand_manifest_pairs: list[tuple[str, str]] = []
        for record_index in prepared_indices:
            record = records[record_index]
            case_id = str(record.get("job_id") or "")
            digest = (record.get("inputs_sha256") or {}).get("ligand")
            if not isinstance(digest, str) or not re.fullmatch(
                r"[0-9a-f]{64}", digest
            ):
                ligand_file = Path(
                    str(record["context"]["ligand_file"])
                )
                if not ligand_file.is_file():
                    raise DockingPipelineError(
                        "hip_ils_unavailable: ligand content hash missing "
                        f"for case {case_id}; fail-closed",
                        error_code="hip_ils_unavailable",
                    )
                digest = vs_sha256_file(ligand_file)
            ligand_manifest_pairs.append((case_id, digest))
        ligand_manifest_sha256 = vs_ligand_manifest_sha256(
            ligand_manifest_pairs
        )
        pocket_center = [
            float(value)
            for value in pocket_definition.get("center", [])
        ]
        pocket_size = [
            float(value)
            for value in pocket_definition.get("size", [])
        ]
        stream_pocket = {
            "center": pocket_center,
            "size": pocket_size,
        }
        pocket_sha256 = vs_canonical_pocket_sha256(stream_pocket)
        engine_build_sha256 = vs_compute_engine_build_sha256(
            vs_engine_build_sha256,
            streamer_module=streamer_module,
        )
        stream_checkpoint_hashes = {
            "checkpoint_schema_id": VS_CHECKPOINT_SCHEMA_ID,
            "checkpoint_format_version": VS_CHECKPOINT_FORMAT_VERSION,
            "receptor_sha256": receptor_sha256,
            "ligand_manifest_sha256": ligand_manifest_sha256,
            "pocket_sha256": pocket_sha256,
            "engine_build_sha256": engine_build_sha256,
            "rescorer_weights_sha256": r4_weights_sha256,
            "feature_schema_version": r4_feature_schema_version,
            "store_top_pose_coords": bool(vs_store_top_pose_coords),
            "raw_sidecar_manifest_sha256": raw_manifest_sha256,
        }

        provider_module = importlib.import_module(HIP_ILS_PROVIDER_MODULE)
        original_execute = getattr(
            provider_module, "execute_prepared_hip_ils", None
        )

        def _capture_execute(prepared: Any, **kwargs: Any) -> Any:
            output = original_execute(prepared, **kwargs)
            metas = getattr(prepared, "ligand_meta", None) or []
            results = (
                output.get("results", [])
                if isinstance(output, Mapping)
                else []
            )
            new_entries: list[dict[str, Any]] = []
            for meta, result_item in zip(metas, results):
                case_id = str(
                    meta.get("case_id") if isinstance(meta, Mapping) else ""
                )
                if not case_id or not isinstance(result_item, Mapping):
                    continue
                safe_result = _vs_json_safe_value(dict(result_item))
                raw_results[case_id] = safe_result
                if raw_dir is not None:
                    try:
                        _sidecar, entry = vs_write_raw_sidecar(
                            raw_dir,
                            case_id,
                            safe_result,
                            checkpoint_path=checkpoint_path,
                        )
                        new_entries.append(entry)
                    except Exception as exc:  # noqa: BLE001 - fail closed
                        code = (
                            vs_checkpoint_error_code(exc)
                            or "checkpoint_corrupted"
                        )
                        raise DockingPipelineError(
                            f"{code}: raw sidecar write failure: {exc}",
                            error_code=code,
                        ) from exc
            if raw_dir is not None and new_entries:
                try:
                    vs_update_raw_manifest(
                        raw_dir,
                        checkpoint_path=checkpoint_path,
                        new_entries=new_entries,
                    )
                except Exception as exc:  # noqa: BLE001 - fail closed
                    code = (
                        vs_checkpoint_error_code(exc)
                        or "checkpoint_corrupted"
                    )
                    raise DockingPipelineError(
                        f"{code}: raw sidecar manifest failure: {exc}",
                        error_code=code,
                    ) from exc
            return output

        def _stream_filtered_kwargs(
            callable_obj: Any,
            values: Mapping[str, Any],
        ) -> dict[str, Any]:
            return {
                key: value
                for key, value in values.items()
                if _callable_accepts_keyword(callable_obj, key)
            }

        stream_kwargs: dict[str, Any] = {
            "batch_size": int(vs_batch_size),
            "exhaustiveness": int(ils_exhaustiveness),
            "mc_steps": int(ils_mc_steps),
            "n_polish": int(ils_n_polish),
            "cluster_rmsd": 1.0,
            "master_seed": int(SEARCH_SEED),
            "grid_spacing": float(ils_grid_spacing),
            "grid_margin": 3.0,
            "grid_precision": str(grid_precision),
            "thread_count": int(eff_threads),
            "checkpoint_path": checkpoint_path,
            "resume": bool(vs_resume),
            "max_new_batches": vs_max_new_batches,
            "store_top_k": max(1, int(top_k)),
            "receptor_sha256": receptor_sha256,
            "receptor_path": str(receptor_file),
            "pocket": stream_pocket,
            "pocket_sha256": pocket_sha256,
            "ligand_manifest_sha256": ligand_manifest_sha256,
            "engine_build_sha256": engine_build_sha256,
            "store_top_pose_coords": bool(vs_store_top_pose_coords),
        }
        if r4_weights_path is not None:
            stream_kwargs["rescorer_r4_weights_path"] = str(
                r4_weights_path
            )
            stream_kwargs["feature_schema_version"] = (
                r4_feature_schema_version
            )
        streamer_callable = getattr(
            streamer_module, "stream_vs_batch", None
        )
        try:
            with _VS_STREAM_PROVIDER_LOCK:
                if callable(original_execute):
                    setattr(
                        provider_module,
                        "execute_prepared_hip_ils",
                        _capture_execute,
                    )
                try:
                    stream_result = streamer_callable(
                        provider_cases_all,
                        **_stream_filtered_kwargs(
                            streamer_callable, stream_kwargs
                        ),
                    )
                finally:
                    if callable(original_execute):
                        setattr(
                            provider_module,
                            "execute_prepared_hip_ils",
                            original_execute,
                        )
        except Exception as exc:  # noqa: BLE001 - fail closed
            code = vs_checkpoint_error_code(exc)
            if code is not None:
                raise DockingPipelineError(
                    f"{code}: VS batch streamer checkpoint error: {exc}",
                    error_code=code,
                ) from exc
            raise DockingPipelineError(
                "hip_ils_unavailable: VS batch streamer failed: "
                f"{type(exc).__name__}: {exc}; fail-closed; no CPU fallback",
                error_code="hip_ils_unavailable",
            ) from exc
        if not isinstance(stream_result, Mapping):
            raise DockingPipelineError(
                "hip_ils_unavailable: VS batch streamer returned a "
                "non-mapping result; fail-closed",
                error_code="hip_ils_unavailable",
            )
        if raw_dir is not None and raw_dir.is_dir():
            try:
                validated_raw, raw_manifest_sha256 = (
                    vs_load_raw_sidecars(
                        raw_dir,
                        checkpoint_path=checkpoint_path,
                        expected_signature_sha256=stream_result.get(
                            "signature_sha256"
                        ),
                    )
                )
            except Exception as exc:  # noqa: BLE001 - fail closed
                code = (
                    vs_checkpoint_error_code(exc)
                    or "checkpoint_corrupted"
                )
                raise DockingPipelineError(
                    f"{code}: raw sidecar verification failure: {exc}",
                    error_code=code,
                ) from exc
            if validated_raw:
                raw_results = validated_raw
            stream_checkpoint_hashes[
                "raw_sidecar_manifest_sha256"
            ] = raw_manifest_sha256
        stream_by_case = {
            str(record.get("case_id")): dict(record)
            for record in stream_result.get("results", [])
            if isinstance(record, Mapping)
        }
        for record_index in prepared_indices:
            record = records[record_index]
            case_id = str(record.get("job_id") or "")
            if case_id in raw_results:
                record["status"] = "provider_ok"
                record["result"] = raw_results[case_id]
            elif case_id in stream_by_case:
                record["status"] = "streaming_compact"
                record["streaming_result"] = stream_by_case[case_id]
            else:
                record["status"] = "provider_failed"
                record[
                    "error"
                ] = (
                    "hip_ils_invalid_result: VS streamer result missing "
                    f"case {case_id}"
                )
                record["error_code"] = "hip_ils_invalid_result"
        prepared_indices_for_loop: list[int] = []
    else:
        prepared_indices_for_loop = list(prepared_indices)

    exhaustiveness_for_chunking = max(1, int(ils_exhaustiveness))
    chunk_size = max(
        1,
        min(
            max_batch_ligands,
            max_batch_workgroups // exhaustiveness_for_chunking,
        ),
    )
    batch_runner_kwargs_template: dict[str, Any] = {
        "master_seed": int(SEARCH_SEED),
        "exhaustiveness": int(ils_exhaustiveness),
        "mc_steps": int(ils_mc_steps),
        "grid_spacing": float(ils_grid_spacing),
        "grid_margin": 3.0,
        "n_polish": int(ils_n_polish),
        "cluster_rmsd": 1.0,
        "thread_count": int(eff_threads),
        "mc_bfgs_iters": 30,
        "polish_bfgs_iters": 120 if refine else 1,
        "grid_precision": str(grid_precision),
        "use_grid_cache": True,
        "polish": True,
        "metal_coordination": False,
        "keep_binding_waters": False,
    }
    batch_entrypoint_calls = 0
    chunk_count = 0
    total_workgroups = 0
    for chunk_start in range(0, len(prepared_indices_for_loop), chunk_size):
        chunk_record_indices = prepared_indices[
            chunk_start : chunk_start + chunk_size
        ]
        # Build provider cases from contexts (kept separate to avoid retaining
        # provider-specific case dicts in contexts).
        provider_cases = [
            {
                "case_id": str(records[record_index]["job_id"]),
                "scorer_v2_session": records[record_index]["context"][
                    "scorer_v2_session"
                ],
                "polish_ctx": records[record_index]["context"][
                    "scorer_v2_session"
                ]._native,
                "ref_coords": records[record_index]["context"]["ligand"]
                .coordinates_np[0]
                .copy(),
                "heavy_mask": list(
                    records[record_index]["context"][
                        "nested_topology"
                    ].heavy_mask
                ),
                "bonds": list(
                    records[record_index]["context"][
                        "nested_topology"
                    ].bonds
                ),
                "rotatable_bonds": list(
                    records[record_index]["context"][
                        "nested_topology"
                    ].rotatable_bonds
                ),
            }
            for record_index in chunk_record_indices
        ]
        runner_kwargs = {
            key: value
            for key, value in batch_runner_kwargs_template.items()
            if _callable_accepts_keyword(batch_runner, key)
        }
        try:
            chunk_results = batch_runner(provider_cases, **runner_kwargs)
        except Exception as exc:  # noqa: BLE001 - fail closed, no CPU fallback
            error_code = str(
                getattr(exc, "code", None)
                or getattr(exc, "fail_closed_code", None)
                or "hip_ils_unavailable"
            )
            error_message = (
                "hip_ils_unavailable: HIP ILS batch entrypoint failed: "
                f"{type(exc).__name__}: {exc}; fail-closed; no CPU fallback"
            )
            for record_index in chunk_record_indices:
                records[record_index]["status"] = "provider_failed"
                records[record_index]["error"] = error_message
                records[record_index]["error_code"] = error_code
            continue
        if not isinstance(chunk_results, (list, tuple)) or len(
            chunk_results
        ) != len(chunk_record_indices):
            for record_index in chunk_record_indices:
                records[record_index]["status"] = "provider_failed"
                records[record_index][
                    "error"
                ] = "hip_ils_invalid_result: HIP ILS batch entrypoint returned an invalid result sequence"
                records[record_index]["error_code"] = "hip_ils_invalid_result"
            continue
        batch_entrypoint_calls += 1
        chunk_count += 1
        for record_index, result in zip(
            chunk_record_indices, chunk_results
        ):
            if not isinstance(result, Mapping):
                records[record_index]["status"] = "provider_failed"
                records[record_index][
                    "error"
                ] = "hip_ils_invalid_result: HIP ILS batch result is not a mapping"
                records[record_index]["error_code"] = "hip_ils_invalid_result"
                continue
            if not isinstance(result.get("poses"), (list, tuple)):
                records[record_index]["status"] = "provider_failed"
                records[record_index][
                    "error"
                ] = "hip_ils_invalid_result: HIP ILS batch result missing poses"
                records[record_index]["error_code"] = "hip_ils_invalid_result"
                continue
            records[record_index]["status"] = "provider_ok"
            records[record_index]["result"] = result
            total_workgroups += int(
                result.get("exhaustiveness") or int(ils_exhaustiveness)
            )
    stream_meta: dict[str, Any] | None = None
    provider_batch_info = {
        "entrypoint": "run_hip_ils_docking_batch",
        "batch_entrypoint": "run_hip_ils_docking_batch",
        "case_count": len(prepared_indices),
        "chunk_count": int(chunk_count),
        "launch_count": int(batch_entrypoint_calls),
        "batch_entrypoint_calls": int(batch_entrypoint_calls),
        "max_batch_workgroups": int(max_batch_workgroups),
        "max_batch_ligands": int(max_batch_ligands),
        "chunk_size": int(chunk_size),
        "requested_exhaustiveness": int(ils_exhaustiveness),
        "total_workgroups": int(total_workgroups),
        "grid_precision": str(grid_precision),
    }
    if vs_streaming:
        assert stream_result is not None
        executed_batches = int(
            stream_result.get("batches_executed_this_call", 0) or 0
        )
        completed_batches = int(
            stream_result.get("batches_completed", 0) or 0
        )
        resumed_batches = max(0, completed_batches - executed_batches)
        stream_meta = write_vs_streaming_artifacts(
            stream_result.get("results", []) or [],
            vs_hits_csv_path=vs_hits_csv_path,
            enrichment_ready_path=enrichment_ready_path,
            top_percent=float(top_percent),
            checkpoint_path=checkpoint_path,
            checkpoint_sha256=stream_result.get("checkpoint_sha256"),
            batches_total=stream_result.get("total_batches"),
            batches_executed=executed_batches,
            batches_resumed=resumed_batches,
            n_cases=stream_result.get("n_cases"),
            n_completed=stream_result.get("n_completed"),
            completed=bool(stream_result.get("completed")),
            results_sha256=stream_result.get("results_sha256"),
            extra_metadata={
                "signature_sha256": stream_result.get("signature_sha256"),
                "streamer_schema_id": stream_result.get("schema_id"),
                "effective_batch_size": stream_result.get(
                    "effective_batch_size"
                ),
                **stream_checkpoint_hashes,
            },
        )
        provider_batch_info.update(
            {
                "entrypoint": "stream_vs_batch",
                "batch_entrypoint": "stream_vs_batch",
                "launch_count": int(executed_batches),
                "batch_entrypoint_calls": int(executed_batches),
                "chunk_count": int(completed_batches),
                "chunk_size": int(
                    stream_result.get(
                        "effective_batch_size", vs_batch_size
                    )
                ),
                "total_workgroups": int(
                    stream_result.get("max_wave_workgroups", 0) or 0
                ),
                "streaming": True,
                "batches_total": stream_meta["batches_total"],
                "batches_executed": executed_batches,
                "batches_resumed": resumed_batches,
                "counts": dict(stream_meta["counts"]),
                "hits": list(stream_meta["hits"]),
                "checkpoint_path": stream_meta["checkpoint_path"],
                "checkpoint_sha256": stream_meta["checkpoint_sha256"],
                **stream_checkpoint_hashes,
                "vs_streaming": stream_meta,
            }
        )
        import shutil as _shutil

        for record_index in prepared_indices:
            out_dir = Path(records[record_index]["out_dir"])
            if not out_dir.is_dir():
                continue
            for source_path, target_name in (
                (vs_hits_csv_path, VS_HITS_CSV_FILENAME),
                (enrichment_ready_path, ENRICHMENT_READY_JSON_FILENAME),
            ):
                if source_path is None:
                    continue
                source = Path(source_path)
                if source.is_file():
                    _shutil.copy2(source, out_dir / target_name)
    final_results: list[dict[str, Any]] = []
    for record in records:
        status = str(record.get("status") or "")
        job_id = str(record.get("job_id") or "")
        if status == "streaming_compact":
            try:
                summary = _finalize_hip_ils_streaming_case(
                    record["context"],
                    record.get("streaming_result", {}),
                    top_k=top_k,
                    refine=refine,
                    max_conformers=max_conformers,
                )
                final_results.append(
                    {
                        "job_id": job_id,
                        "status": "ok",
                        "summary": summary,
                        "error": None,
                        "error_code": None,
                    }
                )
            except Exception as exc:  # noqa: BLE001 - per-job failure
                error_message = f"{type(exc).__name__}: {exc}"
                error_code = getattr(exc, "error_code", None)
                failed = _failed_result(
                    Path(record["out_dir"]),
                    str(record["run_id"]),
                    float(record["started"]),
                    dict(record["inputs_sha256"]),
                    error_message,
                    error_code=error_code,
                )
                final_results.append(
                    {
                        "job_id": job_id,
                        "status": "failed",
                        "summary": failed,
                        "error": error_message,
                        "error_code": error_code,
                    }
                )
            continue
        if status == "provider_ok":
            try:
                summary = _finalize_hip_ils_batch_case(
                    record["context"],
                    record["result"],
                    top_k=top_k,
                    refine=refine,
                    max_conformers=max_conformers,
                    rescorer_r2_enabled=rescorer_r2_enabled,
                    rescorer_r2_model=rescorer_r2_model,
                    rescorer_r3_model=rescorer_r3_model,
                    rescorer_model=resolved_rescorer_model,
                    receptor_cleaning_mode=receptor_cleaning_mode,
                    resolved_altloc_policy=resolved_altloc_policy,
                    resolved_connectivity_policy=resolved_connectivity_policy,
                    ils_exhaustiveness=ils_exhaustiveness,
                    ils_mc_steps=ils_mc_steps,
                    ils_n_polish=ils_n_polish,
                    eff_threads=eff_threads,
                    ils_grid_spacing=ils_grid_spacing,
                    grid_precision=grid_precision,
                    provider_batch_info=provider_batch_info,
                )
                final_results.append(
                    {
                        "job_id": job_id,
                        "status": "ok",
                        "summary": summary,
                        "error": None,
                        "error_code": None,
                    }
                )
                continue
            except Exception as exc:  # noqa: BLE001 - per-job failure
                error_message = f"{type(exc).__name__}: {exc}"
                error_code = getattr(exc, "error_code", None)
                failed = _failed_result(
                    Path(record["out_dir"]),
                    str(record["run_id"]),
                    float(record["started"]),
                    dict(record["inputs_sha256"]),
                    error_message,
                    error_code=error_code,
                )
                final_results.append(
                    {
                        "job_id": job_id,
                        "status": "failed",
                        "summary": failed,
                        "error": error_message,
                        "error_code": error_code,
                    }
                )
                continue
        if status == "failed":
            final_results.append(
                {
                    "job_id": job_id,
                    "status": "failed",
                    "summary": record.get("summary"),
                    "error": str(record.get("error") or "job preparation failed"),
                    "error_code": record.get("error_code"),
                }
            )
            continue
        error_message = str(
            record.get("error") or "HIP ILS batch entrypoint failed"
        )
        error_code = record.get("error_code") or "hip_ils_unavailable"
        if "context" in record:
            failed = _failed_result(
                Path(record["out_dir"]),
                str(record["run_id"]),
                float(record["started"]),
                dict(record["inputs_sha256"]),
                error_message,
                error_code=error_code,
            )
        else:
            failed = record.get("summary")
        final_results.append(
            {
                "job_id": job_id,
                "status": "failed",
                "summary": failed,
                "error": error_message,
                "error_code": error_code,
            }
        )
    return {
        "results": final_results,
        "provider_summary": provider_batch_info,
        **(
            {"vs_streaming": stream_meta}
            if stream_meta is not None
            else {}
        ),
    }
