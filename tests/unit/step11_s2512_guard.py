"""Pure-synthetic guard for Stage 2.5.12 pipeline tests.

The guard must be installed before ``betelgeuze_app.docking_pipeline`` or any
``betelgeuze_engine_v2`` module is imported.  It deliberately removes every
real execution surface needed by these tests:

* pre-registers a pure-Python fake ``betelgeuze_engine_v2_native`` module;
* replaces ``ScorerV2Session`` with a deterministic synthetic session;
* replaces the R2 extractor/model entry points with synthetic values;
* refuses a filesystem import of the real R4 module (tests may still inject an
  explicit fake module into ``sys.modules``);
* blocks subprocess and network APIs.

No real native ILS call, model/weight load, or R4 import is performed here.
"""

from __future__ import annotations

import importlib
import importlib.abc
import os
import socket
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import numpy as np


_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

GUARD_MARKER = "step11_s2512_synthetic_guard"
NATIVE_MODULE = "betelgeuze_engine_v2_native"
R4_MODULE = "betelgeuze_engine_v2.docking.rescorer_r4_pose_vs"
_TRACE_STAGES = (
    "search_initial",
    "search_mc",
    "search_cluster",
    "search_polish",
)


class GuardViolation(RuntimeError):
    """Raised when a test attempts a forbidden external execution surface."""


class _GuardState:
    installed = False
    query_count = 0
    synthetic_count = 32
    total_native_calls = 0
    native_calls: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    blocked_lifetime_count = 0


STATE = _GuardState()


def _record_block(kind: str, detail: Any) -> None:
    STATE.blocked_lifetime_count += 1
    STATE.blocked.append({"kind": kind, "detail": str(detail)[:300]})


def _blocked(*, kind: str):
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        _record_block(kind, args[1:] or sorted(kwargs))
        raise GuardViolation(f"blocked_{kind}: real execution is forbidden")

    return wrapper


class _BlockedR4Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname: str, path: Any = None, target: Any = None):
        if fullname == R4_MODULE:
            _record_block("import", fullname)
            raise ImportError(
                "blocked_r4_import: real R4 must not be loaded in synthetic tests"
            )
        if fullname == NATIVE_MODULE:
            _record_block("import", fullname)
            raise ImportError(
                "blocked_native_import: real native binding must not be loaded "
                "in synthetic tests"
            )
        return None


class _FakeNativeContext:
    """Minimal native scorer context used only by the synthetic session."""

    def score_terms(self, coords: Any, **kwargs: Any) -> dict[str, float]:
        return {
            "internal": 0.25,
            "receptor_ligand": 0.75,
            "total": 1.0,
        }


def _synthetic_poses(count: int) -> list[dict[str, Any]]:
    """Return deterministic poses with a strict base-score ordering."""

    # Coordinates are supplied by the caller's fake response factory below.
    # The ``run_rust_ils_docking`` implementation fills in real coordinate
    # arrays after validating the reference conformer.
    poses: list[dict[str, Any]] = []
    for index in range(count):
        score = float(index + 1)
        poses.append(
            {
                "total_score": score,
                "grid_energy": score,
                "coordinates": None,
                "score_terms": {
                    "internal": 0.25,
                    "receptor_ligand": score,
                    "total": score,
                },
                "polish_evals": 0,
                "translation": [0.0, 0.0, 0.0],
                "quaternion": [1.0, 0.0, 0.0, 0.0],
                "worker_id": index + 1,
                "step_id": index + 1,
            }
        )
    return poses


def _fake_run_rust_ils_docking(
    scorer_ctx: Any,
    ref_coords: Any,
    heavy_mask: Any = None,
    bonds: Any = None,
    rotatable_bonds: Any = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Pure fake native response; never delegates to a real implementation."""

    coords = np.asarray(ref_coords, dtype=np.float64)
    if coords.ndim != 2 or coords.shape[1] != 3:
        raise GuardViolation("synthetic reference coordinates must be N x 3")
    # Keep the synthetic poses away from the receptor so their geometry is a
    # valid, clash-free pose under the real geometric validity check.  This is
    # still a synthetic coordinate set, not a docking result.
    coords = coords + np.array([100.0, 100.0, 100.0], dtype=np.float64)
    count = max(1, int(STATE.synthetic_count))
    poses = _synthetic_poses(count)
    for pose in poses:
        pose["coordinates"] = coords.tolist()
    trace = kwargs.get("trace")
    result: dict[str, Any] = {
        "poses": poses,
        "grid_cache_hit": False,
        "grid_precision": str(kwargs.get("grid_precision", "")),
        "grid_build_ms": 0.0,
        "ils_mc_bfgs_ms": 0.0,
        "exact_polish_ms": 0.0,
        "total_mc_evals": 0,
        "grid_dims": [0, 0, 0, 0, 0, 0],
        "grid_n_lig_types": 0,
        "mc_steps_per_worker": int(kwargs.get("mc_steps", 0) or 0),
        "guided_seed_count": len(kwargs.get("guided_seeds") or []),
        "trace": [],
        "trace_stage_counts": {stage: [0, 0] for stage in _TRACE_STAGES},
        "trace_truncated": False,
    }
    STATE.total_native_calls += 1
    STATE.native_calls.append(
        {
            "count": count,
            "trace_requested": bool(trace),
            "scorer_is_fake": isinstance(scorer_ctx, _FakeNativeContext),
            "kwargs": sorted(kwargs),
        }
    )
    return result


class _FakeScorerSession:
    """Deterministic replacement for the native-backed ScorerV2Session."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._native = _FakeNativeContext()
        self.config = kwargs.get("config")
        self.receptor = args[0] if args else None
        self.ligand = args[1] if len(args) > 1 else None

    def flex_residue_summary(self) -> dict[str, Any]:
        return {"enabled": False, "residue_count": 0}

    def build_objective(self, *, soft_core: bool = False) -> None:
        return None

    def score_terms(self, coords: Any, **kwargs: Any) -> dict[str, float]:
        return self._native.score_terms(coords, **kwargs)

    def score_batch(self, coords_batch: Any, **kwargs: Any) -> list[dict[str, float]]:
        return [self._native.score_terms(coords, **kwargs) for coords in coords_batch]


def _fake_native_module() -> types.ModuleType:
    module = types.ModuleType(NATIVE_MODULE)
    module.__dict__["__synthetic_guard__"] = GUARD_MARKER
    module.__dict__["run_rust_ils_docking"] = _fake_run_rust_ils_docking
    module.__dict__["NativeScorerV2Context"] = _FakeNativeContext
    module.__dict__["_fake_run_rust_ils_docking"] = _fake_run_rust_ils_docking
    return module


class _FakeR2Context:
    pass


def _fake_r2_from_prepared(
    cls: type,
    receptor: Any,
    ligand: Any,
    session: Any,
    **kwargs: Any,
) -> _FakeR2Context:
    return _FakeR2Context()


def _fake_r2_raw_features(
    ctx: Any,
    coords: Any,
    score_terms: Any,
) -> dict[str, float]:
    return {"E_int_repulsive_only": 0.0, "synthetic": 1.0}


def _fake_r2_normalize(raw: list[dict[str, Any]], valid_flags: list[bool]) -> np.ndarray:
    return np.zeros((len(raw), 23), dtype=np.float64)


def _fake_r2_model_loader(model: Any) -> None:
    return None


def _patch_r2() -> None:
    module = importlib.import_module("betelgeuze_engine_v2.docking.rescorer_r2")
    names = tuple(f"synthetic_r2_feature_{i:02d}" for i in range(23))
    module.FEATURE_NAMES = names  # type: ignore[attr-defined]
    module.R2ComplexContext = type(  # type: ignore[attr-defined]
        "SyntheticR2ComplexContext",
        (_FakeR2Context,),
        {"from_prepared": classmethod(_fake_r2_from_prepared)},
    )
    module.compute_pose_raw_features = _fake_r2_raw_features  # type: ignore[attr-defined]
    module.normalize_complex_features = _fake_r2_normalize  # type: ignore[attr-defined]
    module.load_rescorer_r2_model = _fake_r2_model_loader  # type: ignore[attr-defined]


def _patch_scorer_session() -> None:
    module = importlib.import_module("betelgeuze_engine_v2.docking.scorer_v2")
    module.ScorerV2Session = _FakeScorerSession  # type: ignore[attr-defined]


def _patch_external_execution() -> None:
    subprocess.Popen = _blocked(kind="subprocess")  # type: ignore[assignment]
    os.system = _blocked(kind="os_system")  # type: ignore[assignment]
    for name in ("popen", "spawnl", "spawnle", "spawnlp", "spawnlpe",
                 "spawnv", "spawnve", "spawnvp", "spawnvpe"):
        if hasattr(os, name):
            setattr(os, name, _blocked(kind=f"os_{name}"))
    socket.create_connection = _blocked(kind="network")  # type: ignore[assignment]
    socket.socket.connect = _blocked(kind="network")  # type: ignore[assignment]
    socket.socket.connect_ex = _blocked(kind="network")  # type: ignore[assignment]
    try:
        import urllib.request

        urllib.request.urlopen = _blocked(kind="network_http")  # type: ignore[assignment]
    except Exception:
        pass


def _preload_numpy_testing_without_subprocess() -> None:
    """Load numpy.testing without running its optional ``lscpu`` probe.

    scipy imports ``numpy.testing`` on first use, whose module initialization
    probes ``lscpu`` through ``subprocess.run``.  Deny just that setup probe so
    it neither executes a real subprocess nor pollutes the guard's lifetime
    blocked evidence before the tests start.
    """

    original_run = subprocess.run

    def _deny_setup_subprocess(*args: Any, **kwargs: Any) -> Any:
        raise OSError("guard setup forbids subprocess probes")

    subprocess.run = _deny_setup_subprocess  # type: ignore[assignment]
    try:
        import numpy.testing  # noqa: F401
    finally:
        subprocess.run = original_run  # type: ignore[assignment]


def install_guard() -> types.ModuleType:
    """Install all guards idempotently and return the synthetic native module."""

    if STATE.installed:
        return sys.modules[NATIVE_MODULE]
    _preload_numpy_testing_without_subprocess()
    _patch_external_execution()
    module = _fake_native_module()
    sys.modules[NATIVE_MODULE] = module
    finder = _BlockedR4Finder()
    sys.meta_path.insert(0, finder)
    # Importing these after the fake native module exists is safe: no native
    # extension or R4 file can be resolved.
    _patch_scorer_session()
    _patch_r2()
    STATE.installed = True
    return module


def set_synthetic_count(count: int) -> None:
    """Set the number of deterministic fake poses returned by the next call."""

    if int(count) < 1:
        raise ValueError("synthetic count must be positive")
    STATE.synthetic_count = int(count)


def reset_call_log() -> None:
    """Clear the per-run call list while retaining lifetime blocked evidence."""

    STATE.native_calls.clear()


def guard_snapshot() -> dict[str, Any]:
    return {
        "marker": GUARD_MARKER,
        "installed": STATE.installed,
        "native_module_is_fake": bool(
            getattr(sys.modules.get(NATIVE_MODULE), "__synthetic_guard__", None)
            == GUARD_MARKER
        ),
        "native_call_count": len(STATE.native_calls),
        "total_native_calls": STATE.total_native_calls,
        "native_calls": list(STATE.native_calls),
        "blocked_count": len(STATE.blocked),
        "blocked_lifetime_count": STATE.blocked_lifetime_count,
        "blocked": list(STATE.blocked),
        "synthetic_count": STATE.synthetic_count,
    }
