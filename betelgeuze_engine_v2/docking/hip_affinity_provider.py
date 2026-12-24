"""Fail-closed Python provider for the HIP ScorerV2 + 3D Affinity Grid batch lane.

This module is intentionally lightweight and imports no PyTorch code.  It
reports native provider availability by probing versioned C ABI symbols in an
optional native shared library; in CPU-only or uncompiled environments it
returns the fail-closed ``fail_closed_stub`` status and never selects a CPU
fallback.  All metadata keeps ``claim_safe=False``,
``calibrated=False`` and ``scientifically_validated=False``: these are
research/geometric diagnostics only, not a validated binding-affinity claim.

Query payload shape for :meth:`HipScorerV2AffinityGridBatchProvider.score_batch`
-------------------------------------------------------------------------------
``queries`` is a mapping with ``"receptor"`` and ``"ligands"`` entries::

    {
      "receptor": {
        "positions": [[x, y, z], ...],          # or "position_x"/"position_y"/"position_z"
        "radius": [float, ...],                # optional default 1.90
        "vdw": [float, ...],                   # optional default 1.70
        "charge": [float, ...],                # optional default 0.0
        "hydrophobic": [bool|int, ...],        # optional
        "donor": [bool|int, ...],              # optional
        "acceptor": [bool|int, ...],           # optional
        "metal": [bool|int, ...],              # optional
      },
      "ligands": [
        {
          "positions": [[x, y, z], ...],       # 1..512 heavy atoms
          "radius": [...], "vdw": [...], "charge": [...],
          "hydrophobic": [...], "donor": [...], "acceptor": [...],
          "internal_pairs": [[i, j], ...],     # optional heavy-atom index pairs
          "internal_rep_only_pairs": [[i, j, r_core], ...],  # optional core guard pairs
        },
        ...                                     # 1..256 ligand queries
      ],
      "box": {"center": [x, y, z], "half": [hx, hy, hz]},  # optional defaults
      "scorer": {                               # optional ScorerV2Config fields
        "r_on": 6.5, "r_cut": 8.0, "w_g1": -0.035579, ...
      },
    }

``score_batch`` returns a list of per-ligand row dictionaries in input order,
each with ``index``, ``status``, ``total_score``, ``score_terms`` (dict of the
eight scorer_v2 terms), ``grid_interaction_energy`` and ``grid_box_energy``.
The input objects are never mutated.  Unavailable providers raise
:class:`HipBackendUnavailableError` before reading or copying query data.
"""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

HIP_AFFINITY_PROVIDER_SCHEMA_ID = "betelgeuze.engine_v2.hip_affinity_provider/1.0.0"
HIP_BACKENDS = ("hip_safe", "hip_fast")
HIP_PROVIDER_FAIL_CLOSED_CODE = "hip_backend_unavailable"
HIP_PROVIDER_REQUIRED_BUILD_OPTION = "BG_ENABLE_HIP=ON"
HIP_SCORER_ID = "scorer_v2"
HIP_AFFINITY_GRID_ID = "3d_affinity_grid"
HIP_SAFE_PARITY_BASIS = "binary64"
HIP_FAST_DISPATCH = "multi_ligand_batch"
HIP_PROVIDER_ABI_VERSION = 1
HIP_PROVIDER_BACKEND_STATUS_AVAILABLE = "available"
HIP_PROVIDER_BACKEND_STATUS_FAIL_CLOSED = "fail_closed_stub"
HIP_SCORER_V2_TERM_COUNT = 8
HIP_SCORER_V2_TERM_NAMES = (
    "gauss1",
    "gauss2",
    "repulsion",
    "hydrophobic",
    "hbond",
    "elec",
    "internal",
    "box_wall",
)
_MAX_BATCH = 256
_MAX_RECEPTOR_ATOMS = 4096
_MAX_LIGAND_ATOMS = 512
_MAX_INTERNAL_PAIRS = 4096
_ERROR_CAPACITY = 256
_PROBE_SYMBOLS = {
    "hip_safe": "bg_hip_safe_scorer_v2_affinity_grid_provider_is_available_v1",
    "hip_fast": "bg_hip_fast_scorer_v2_affinity_grid_provider_is_available_v1",
}
_LANE_SYMBOLS = {
    "hip_safe": {
        "create": "bg_hip_safe_scorer_v2_affinity_grid_create",
        "destroy": "bg_hip_safe_scorer_v2_affinity_grid_destroy",
        "score_batch": "bg_hip_safe_scorer_v2_affinity_grid_score_batch",
    },
    "hip_fast": {
        "create": "bg_hip_fast_scorer_v2_affinity_grid_create",
        "destroy": "bg_hip_fast_scorer_v2_affinity_grid_destroy",
        "score_batch": "bg_hip_fast_scorer_v2_affinity_grid_score_batch",
    },
}
_LIBRARY_ENV_VARS = (
    "BETELGEUZE_NATIVE_ENGINE_LIBRARY",
    "BETELGEUZE_HIP_PROVIDER_LIBRARY",
    "BG_HIP_PROVIDER_LIBRARY",
    "BETELGEUZE_ENGINE_NATIVE_LIBRARY",
)
_DEFAULT_BOX_CENTER = (0.0, 0.0, 0.0)
_DEFAULT_BOX_HALF = (20.0, 20.0, 20.0)
_DEFAULT_SCORER_PARAMS = {
    "r_on": 6.5,
    "r_cut": 8.0,
    "w_g1": -0.035579,
    "w_g2": -0.005156,
    "w_rep": 0.840245,
    "w_hyd": -0.035069,
    "w_hb": -0.587439,
    "w_elec": 0.0,
    "w_box": 1.0,
    "w_core": 80.0,
    "core_vdw_ratio": 0.77,
    "soft_rep_scale": 0.25,
    "grid_spacing": 0.30,
    "grid_margin": 3.0,
}
_STATUS_CODE_BACKEND_UNAVAILABLE = 4
_STATUS_CODE_INVALID_ARGUMENT = 1


class HipBackendUnavailableError(RuntimeError):
    """Fail-closed error raised when the HIP provider cannot execute a batch."""

    def __init__(
        self,
        message: str | None = None,
        *,
        backend: str | None = None,
        device_ordinal: Any = 0,
        status: Mapping[str, Any] | None = None,
        code: str = HIP_PROVIDER_FAIL_CLOSED_CODE,
    ) -> None:
        self.code = str(code)
        self.fail_closed_code = self.code
        self.backend = backend
        self.device_ordinal = device_ordinal
        self.status = dict(status) if isinstance(status, Mapping) else {}
        self.fallback_to_cpu = False
        self.backend_status = (
            str(self.status.get("backend_status", HIP_PROVIDER_BACKEND_STATUS_FAIL_CLOSED))
            if self.status
            else HIP_PROVIDER_BACKEND_STATUS_FAIL_CLOSED
        )
        self.detail = (
            str(self.status.get("reason", "")).strip()
            if self.status
            else ""
        )
        if message is None:
            status_label = self.backend_status
            reason = (
                str(self.status.get("reason", "")).strip()
                if self.status
                else ""
            )
            if not reason:
                reason = "HIP ScorerV2 3D affinity grid provider is unavailable"
            message = (
                f"{self.code}: backend={backend or 'unknown'} "
                f"device_ordinal={device_ordinal} status={status_label} "
                f"reason={reason}; fallback_to_cpu=False"
            )
        self.reason = (
            str(self.status.get("reason", "")).strip()
            if self.status
            else None
        )
        super().__init__(str(message))


def _validate_device_ordinal(device_ordinal: Any) -> int:
    if isinstance(device_ordinal, bool) or not isinstance(device_ordinal, int):
        raise TypeError("device_ordinal must be an int")
    if device_ordinal < 0:
        raise ValueError("device_ordinal must be >= 0")
    if device_ordinal > 2_147_483_647:
        raise ValueError("device_ordinal exceeds int32 range")
    return device_ordinal


def _candidate_native_libraries() -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()

    def add(path: str) -> None:
        if path and path not in seen:
            seen.add(path)
            candidates.append(path)

    for variable in _LIBRARY_ENV_VARS:
        raw = os.environ.get(variable, "").strip()
        if raw:
            add(raw)
    try:
        root = Path(__file__).resolve().parents[2]
    except (IndexError, OSError):
        root = Path.cwd()
    for relative in (
        "native/build/libbetelgeuze_engine.so",
        "native/build/Release/libbetelgeuze_engine.so",
        "build/native/libbetelgeuze_engine.so",
        "libbetelgeuze_engine.so",
        "native/build/libbetelgeuze_engine.dylib",
        "native/build/libbetelgeuze_engine.dll",
    ):
        path = root / relative
        try:
            if path.is_file():
                add(str(path))
        except OSError:
            continue
    return candidates


def _probe_lane(
    library: ctypes.CDLL,
    lane: str,
    device_ordinal: int,
) -> tuple[bool, int | None, bool, str]:
    symbol = _PROBE_SYMBOLS[lane]
    try:
        function = getattr(library, symbol)
    except AttributeError:
        return (
            False,
            None,
            False,
            f"{lane} native provider probe symbol {symbol} is not present",
        )
    try:
        function.argtypes = [
            ctypes.c_int32,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.POINTER(ctypes.c_char),
            ctypes.c_size_t,
        ]
        function.restype = ctypes.c_int32
        available = ctypes.c_uint8(0)
        error_buffer = ctypes.create_string_buffer(_ERROR_CAPACITY)
        error_pointer = ctypes.cast(error_buffer, ctypes.POINTER(ctypes.c_char))
        raw_status = int(
            function(
                ctypes.c_int32(device_ordinal),
                ctypes.byref(available),
                error_pointer,
                ctypes.c_size_t(_ERROR_CAPACITY),
            )
        )
        detail = error_buffer.value.decode("utf-8", errors="replace").strip()
        if raw_status == 0 and bool(available.value):
            return True, raw_status, True, detail or f"{lane} provider available"
        if not detail:
            detail = (
                f"{lane} probe returned status={raw_status} "
                f"available={int(available.value)}"
            )
        return False, raw_status, True, detail
    except Exception as exc:  # pragma: no cover - defensive ABI boundary
        return False, None, True, f"{lane} probe failed: {type(exc).__name__}: {exc}"


def _probe_native_provider(device_ordinal: int) -> dict[str, Any]:
    default_reason = (
        f"{HIP_PROVIDER_FAIL_CLOSED_CODE}: fail-closed stub active; no compiled "
        "HIP ScorerV2 3D affinity grid provider is available (build with "
        f"{HIP_PROVIDER_REQUIRED_BUILD_OPTION} and a visible qualified ROCm "
        "device); CPU fallback is disabled"
    )
    candidates = _candidate_native_libraries()
    attempted = False
    symbols_present = False
    last_detail = ""
    last_path = ""
    last_safe_status: int | None = None
    last_fast_status: int | None = None
    for path in candidates:
        attempted = True
        last_path = path
        try:
            library = ctypes.CDLL(path)
        except OSError as exc:
            last_detail = f"native library load failed for {path}: {exc}"
            continue
        safe_ok, safe_status, safe_symbol, safe_detail = _probe_lane(
            library, "hip_safe", device_ordinal
        )
        fast_ok, fast_status, fast_symbol, fast_detail = _probe_lane(
            library, "hip_fast", device_ordinal
        )
        last_safe_status = safe_status
        last_fast_status = fast_status
        symbols_present = symbols_present or safe_symbol or fast_symbol
        if safe_ok or fast_ok:
            available_lanes = [
                lane for lane, ok in (("hip_safe", safe_ok), ("hip_fast", fast_ok)) if ok
            ]
            return {
                "hip_safe_available": bool(safe_ok),
                "hip_fast_available": bool(fast_ok),
                "hip_safe_probe_status": safe_status,
                "hip_fast_probe_status": fast_status,
                "native_probe_attempted": True,
                "native_provider_symbols_present": True,
                "native_library_path": path,
                "reason": (
                    "HIP ScorerV2 3D affinity grid provider available via "
                    + ", ".join(available_lanes)
                    + f" on device ordinal {device_ordinal}"
                ),
            }
        details = [detail for detail in (safe_detail, fast_detail) if detail]
        if details:
            last_detail = "; ".join(details)
        if safe_symbol or fast_symbol:
            # A loaded native library with fail-closed stub symbols is
            # authoritative in this environment; do not search further.
            break
    if attempted and symbols_present:
        reason = (
            f"{HIP_PROVIDER_FAIL_CLOSED_CODE}: fail-closed stub active; "
            f"{last_detail or 'HIP provider symbols report unavailable'}; "
            "CPU fallback is disabled"
        )
    elif attempted and last_detail:
        reason = (
            f"{HIP_PROVIDER_FAIL_CLOSED_CODE}: fail-closed stub active; "
            f"{last_detail}; CPU fallback is disabled"
        )
    else:
        reason = default_reason
    return {
        "hip_safe_available": False,
        "hip_fast_available": False,
        "hip_safe_probe_status": last_safe_status,
        "hip_fast_probe_status": last_fast_status,
        "native_probe_attempted": attempted,
        "native_provider_symbols_present": bool(symbols_present),
        "native_library_path": last_path,
        "reason": reason,
    }


def hip_provider_status(device_ordinal: int = 0) -> dict[str, Any]:
    """Return JSON-safe fail-closed HIP ScorerV2 affinity-grid status."""

    ordinal = _validate_device_ordinal(device_ordinal)
    probe = _probe_native_provider(ordinal)
    hip_safe_available = bool(probe["hip_safe_available"])
    hip_fast_available = bool(probe["hip_fast_available"])
    available = bool(hip_safe_available or hip_fast_available)
    reason = str(probe.get("reason") or "").strip()
    if available:
        backend_status = HIP_PROVIDER_BACKEND_STATUS_AVAILABLE
        fail_closed = False
        error_code: str | None = None
    else:
        backend_status = HIP_PROVIDER_BACKEND_STATUS_FAIL_CLOSED
        fail_closed = True
        error_code = HIP_PROVIDER_FAIL_CLOSED_CODE
        if not reason:
            reason = (
                f"{HIP_PROVIDER_FAIL_CLOSED_CODE}: fail-closed stub active; "
                "CPU fallback is disabled"
            )
    status: dict[str, Any] = {
        "schema_id": HIP_AFFINITY_PROVIDER_SCHEMA_ID,
        "available": available,
        "hip_safe_available": hip_safe_available,
        "hip_fast_available": hip_fast_available,
        "backend_status": backend_status,
        "fail_closed": fail_closed,
        "fallback_to_cpu": False,
        "error_code": error_code,
        "reason": reason,
        "required_build_option": HIP_PROVIDER_REQUIRED_BUILD_OPTION,
        "device_ordinal": ordinal,
        "scorer": HIP_SCORER_ID,
        "affinity_grid": HIP_AFFINITY_GRID_ID,
        "batch": True,
        "hip_safe_parity_basis": HIP_SAFE_PARITY_BASIS,
        "hip_fast_dispatch": HIP_FAST_DISPATCH,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "provider_abi_version": HIP_PROVIDER_ABI_VERSION,
        "native_probe_attempted": bool(probe["native_probe_attempted"]),
        "native_provider_symbols_present": bool(
            probe["native_provider_symbols_present"]
        ),
        "native_library_path": str(probe["native_library_path"]),
        "hip_safe_probe_status": probe["hip_safe_probe_status"],
        "hip_fast_probe_status": probe["hip_fast_probe_status"],
    }
    return status


def hip_batch_available(device_ordinal: int = 0) -> bool:
    """Return whether the HIP batch provider is available (never CPU fallback)."""

    return bool(hip_provider_status(device_ordinal)["available"])


def _status_for_backend(base_status: Mapping[str, Any], backend: str) -> dict[str, Any]:
    status = dict(base_status)
    lane_key = f"{backend}_available"
    lane_available = bool(status.get(lane_key, False))
    status["requested_backend"] = backend
    status["backend_available"] = lane_available
    if lane_available:
        status["available"] = True
        status["backend_status"] = HIP_PROVIDER_BACKEND_STATUS_AVAILABLE
        status["fail_closed"] = False
        status["error_code"] = None
    else:
        status["available"] = False
        status["backend_status"] = HIP_PROVIDER_BACKEND_STATUS_FAIL_CLOSED
        status["fail_closed"] = True
        status["fallback_to_cpu"] = False
        status["error_code"] = HIP_PROVIDER_FAIL_CLOSED_CODE
        if not str(status.get("reason", "")).strip():
            status["reason"] = (
                f"{HIP_PROVIDER_FAIL_CLOSED_CODE}: requested backend {backend} "
                "is unavailable; CPU fallback is disabled"
            )
    return status


class _CContext(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("receptor_atom_count", ctypes.c_size_t),
        ("receptor_x", ctypes.POINTER(ctypes.c_double)),
        ("receptor_y", ctypes.POINTER(ctypes.c_double)),
        ("receptor_z", ctypes.POINTER(ctypes.c_double)),
        ("receptor_radius", ctypes.POINTER(ctypes.c_double)),
        ("receptor_vdw", ctypes.POINTER(ctypes.c_double)),
        ("receptor_charge", ctypes.POINTER(ctypes.c_double)),
        ("receptor_hydrophobic", ctypes.POINTER(ctypes.c_uint8)),
        ("receptor_donor", ctypes.POINTER(ctypes.c_uint8)),
        ("receptor_acceptor", ctypes.POINTER(ctypes.c_uint8)),
        ("receptor_metal", ctypes.POINTER(ctypes.c_uint8)),
        ("box_center", ctypes.c_double * 3),
        ("box_half", ctypes.c_double * 3),
        ("grid_spacing", ctypes.c_double),
        ("grid_margin", ctypes.c_double),
        ("r_on", ctypes.c_double),
        ("r_cut", ctypes.c_double),
        ("w_g1", ctypes.c_double),
        ("w_g2", ctypes.c_double),
        ("w_rep", ctypes.c_double),
        ("w_hyd", ctypes.c_double),
        ("w_hb", ctypes.c_double),
        ("w_elec", ctypes.c_double),
        ("w_box", ctypes.c_double),
        ("w_core", ctypes.c_double),
        ("core_vdw_ratio", ctypes.c_double),
        ("soft_rep_scale", ctypes.c_double),
        ("reserved", ctypes.c_uint64 * 4),
    ]


class _CLigandQuery(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("atom_count", ctypes.c_size_t),
        ("position_x", ctypes.POINTER(ctypes.c_double)),
        ("position_y", ctypes.POINTER(ctypes.c_double)),
        ("position_z", ctypes.POINTER(ctypes.c_double)),
        ("radius", ctypes.POINTER(ctypes.c_double)),
        ("vdw", ctypes.POINTER(ctypes.c_double)),
        ("charge", ctypes.POINTER(ctypes.c_double)),
        ("hydrophobic", ctypes.POINTER(ctypes.c_uint8)),
        ("donor", ctypes.POINTER(ctypes.c_uint8)),
        ("acceptor", ctypes.POINTER(ctypes.c_uint8)),
        ("internal_pair_count", ctypes.c_size_t),
        ("internal_pair_i", ctypes.POINTER(ctypes.c_size_t)),
        ("internal_pair_j", ctypes.POINTER(ctypes.c_size_t)),
        ("internal_rep_only_pair_count", ctypes.c_size_t),
        ("internal_rep_only_pair_i", ctypes.POINTER(ctypes.c_size_t)),
        ("internal_rep_only_pair_j", ctypes.POINTER(ctypes.c_size_t)),
        ("internal_rep_only_pair_r_core", ctypes.POINTER(ctypes.c_double)),
        ("reserved", ctypes.c_uint64 * 4),
    ]


class _CBatch(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("query_count", ctypes.c_size_t),
        ("queries", ctypes.POINTER(_CLigandQuery)),
        ("reserved", ctypes.c_uint64 * 4),
    ]


class _CRow(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("status", ctypes.c_int32),
        ("reserved0", ctypes.c_uint32),
        ("total_score", ctypes.c_double),
        ("score_terms", ctypes.c_double * HIP_SCORER_V2_TERM_COUNT),
        ("grid_interaction_energy", ctypes.c_double),
        ("grid_box_energy", ctypes.c_double),
        ("reserved", ctypes.c_uint64 * 4),
    ]


class _COutput(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("capacity", ctypes.c_size_t),
        ("evaluated_count", ctypes.c_size_t),
        ("rows", ctypes.POINTER(_CRow)),
        ("reserved", ctypes.c_uint64 * 4),
    ]


def _finite_float(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise TypeError(f"{name} must be a finite number, not bool")
    try:
        converted = float(value)
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{name} must be a finite number") from exc
    if converted != converted or converted in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be finite")
    return converted


def _read_sequence(value: Any, name: str) -> list[Any]:
    if isinstance(value, (str, bytes, bytearray)) or isinstance(value, Mapping):
        raise TypeError(f"{name} must be a sequence")
    try:
        return list(value)
    except TypeError as exc:
        raise TypeError(f"{name} must be a sequence") from exc


def _read_xyz(mapping: Mapping[str, Any], name: str) -> tuple[list[float], list[float], list[float]]:
    if not isinstance(mapping, Mapping):
        raise TypeError(f"{name} must be a mapping")
    if all(key in mapping for key in ("position_x", "position_y", "position_z")):
        xs = [_finite_float(v, f"{name}.position_x") for v in _read_sequence(mapping["position_x"], f"{name}.position_x")]
        ys = [_finite_float(v, f"{name}.position_y") for v in _read_sequence(mapping["position_y"], f"{name}.position_y")]
        zs = [_finite_float(v, f"{name}.position_z") for v in _read_sequence(mapping["position_z"], f"{name}.position_z")]
        if not xs or len(xs) != len(ys) or len(xs) != len(zs):
            raise ValueError(f"{name} position_x/y/z lengths must match and be non-empty")
        return xs, ys, zs
    if "positions" not in mapping:
        raise ValueError(f"{name} must provide positions or position_x/y/z")
    rows = _read_sequence(mapping["positions"], f"{name}.positions")
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for index, row in enumerate(rows):
        coords = _read_sequence(row, f"{name}.positions[{index}]")
        if len(coords) != 3:
            raise ValueError(f"{name}.positions[{index}] must contain 3 coordinates")
        xs.append(_finite_float(coords[0], f"{name}.positions[{index}][0]"))
        ys.append(_finite_float(coords[1], f"{name}.positions[{index}][1]"))
        zs.append(_finite_float(coords[2], f"{name}.positions[{index}][2]"))
    if not xs:
        raise ValueError(f"{name}.positions must not be empty")
    return xs, ys, zs


def _read_float_list(mapping: Mapping[str, Any], key: str, count: int, default: float, name: str) -> list[float]:
    if key not in mapping or mapping[key] is None:
        return [default] * count
    values = _read_sequence(mapping[key], f"{name}.{key}")
    if len(values) != count:
        raise ValueError(f"{name}.{key} length mismatch")
    return [_finite_float(value, f"{name}.{key}[{idx}]") for idx, value in enumerate(values)]


def _read_flag_list(mapping: Mapping[str, Any], key: str, count: int, name: str) -> list[int]:
    if key not in mapping or mapping[key] is None:
        return [0] * count
    values = _read_sequence(mapping[key], f"{name}.{key}")
    if len(values) != count:
        raise ValueError(f"{name}.{key} length mismatch")
    flags: list[int] = []
    for value in values:
        if isinstance(value, bool):
            flags.append(1 if value else 0)
        else:
            numeric = _finite_float(value, f"{name}.{key}")
            if numeric not in (0.0, 1.0):
                raise ValueError(f"{name}.{key} must contain bool or 0/1 values")
            flags.append(int(numeric))
    return flags


def _normalize_query_payload(queries: Any) -> dict[str, Any]:
    if not isinstance(queries, Mapping):
        raise TypeError("queries must be a mapping with receptor and ligands entries")
    if "receptor" not in queries or "ligands" not in queries:
        raise ValueError("queries must contain receptor and ligands entries")
    receptor = queries["receptor"]
    rx, ry, rz = _read_xyz(receptor, "receptor")
    receptor_count = len(rx)
    if receptor_count > _MAX_RECEPTOR_ATOMS:
        raise ValueError(f"receptor atom count exceeds {_MAX_RECEPTOR_ATOMS}")
    normalized_receptor = {
        "position_x": rx,
        "position_y": ry,
        "position_z": rz,
        "radius": _read_float_list(receptor, "radius", receptor_count, 1.90, "receptor"),
        "vdw": _read_float_list(receptor, "vdw", receptor_count, 1.70, "receptor"),
        "charge": _read_float_list(receptor, "charge", receptor_count, 0.0, "receptor"),
        "hydrophobic": _read_flag_list(receptor, "hydrophobic", receptor_count, "receptor"),
        "donor": _read_flag_list(receptor, "donor", receptor_count, "receptor"),
        "acceptor": _read_flag_list(receptor, "acceptor", receptor_count, "receptor"),
        "metal": _read_flag_list(receptor, "metal", receptor_count, "receptor"),
    }
    ligand_values = _read_sequence(queries["ligands"], "ligands")
    if not (1 <= len(ligand_values) <= _MAX_BATCH):
        raise ValueError(f"ligands count must be within [1, {_MAX_BATCH}]")
    normalized_ligands: list[dict[str, Any]] = []
    for ligand_index, ligand in enumerate(ligand_values):
        name = f"ligands[{ligand_index}]"
        lx, ly, lz = _read_xyz(ligand, name)
        atom_count = len(lx)
        if atom_count > _MAX_LIGAND_ATOMS:
            raise ValueError(f"{name} atom count exceeds {_MAX_LIGAND_ATOMS}")
        pairs_raw = ligand.get("internal_pairs", ()) if isinstance(ligand, Mapping) else ()
        pairs = _read_sequence(pairs_raw, f"{name}.internal_pairs")
        if len(pairs) > _MAX_INTERNAL_PAIRS:
            raise ValueError(f"{name}.internal_pairs exceeds {_MAX_INTERNAL_PAIRS}")
        pair_i: list[int] = []
        pair_j: list[int] = []
        for pair_index, pair in enumerate(pairs):
            pair_values = _read_sequence(pair, f"{name}.internal_pairs[{pair_index}]")
            if len(pair_values) != 2:
                raise ValueError(f"{name}.internal_pairs[{pair_index}] must contain 2 indices")
            i_val = int(_finite_float(pair_values[0], f"{name}.internal_pairs[{pair_index}][0]"))
            j_val = int(_finite_float(pair_values[1], f"{name}.internal_pairs[{pair_index}][1]"))
            if i_val < 0 or j_val < 0 or i_val >= atom_count or j_val >= atom_count or i_val == j_val:
                raise ValueError(f"{name}.internal_pairs[{pair_index}] indices are out of range")
            pair_i.append(i_val)
            pair_j.append(j_val)
        rep_pairs_raw = ligand.get("internal_rep_only_pairs", ()) if isinstance(ligand, Mapping) else ()
        rep_pairs = _read_sequence(rep_pairs_raw, f"{name}.internal_rep_only_pairs")
        if len(rep_pairs) > _MAX_INTERNAL_PAIRS:
            raise ValueError(f"{name}.internal_rep_only_pairs exceeds {_MAX_INTERNAL_PAIRS}")
        rep_pair_i: list[int] = []
        rep_pair_j: list[int] = []
        rep_pair_r_core: list[float] = []
        for pair_index, pair in enumerate(rep_pairs):
            pair_values = _read_sequence(pair, f"{name}.internal_rep_only_pairs[{pair_index}]")
            if len(pair_values) != 3:
                raise ValueError(
                    f"{name}.internal_rep_only_pairs[{pair_index}] must contain 3 values"
                )
            i_val = int(_finite_float(pair_values[0], f"{name}.internal_rep_only_pairs[{pair_index}][0]"))
            j_val = int(_finite_float(pair_values[1], f"{name}.internal_rep_only_pairs[{pair_index}][1]"))
            r_core = _finite_float(pair_values[2], f"{name}.internal_rep_only_pairs[{pair_index}][2]")
            if (
                i_val < 0
                or j_val < 0
                or i_val >= atom_count
                or j_val >= atom_count
                or i_val == j_val
                or r_core <= 0.0
            ):
                raise ValueError(
                    f"{name}.internal_rep_only_pairs[{pair_index}] values are out of range"
                )
            rep_pair_i.append(i_val)
            rep_pair_j.append(j_val)
            rep_pair_r_core.append(r_core)
        normalized_ligands.append(
            {
                "position_x": lx,
                "position_y": ly,
                "position_z": lz,
                "radius": _read_float_list(ligand, "radius", atom_count, 1.90, name),
                "vdw": _read_float_list(ligand, "vdw", atom_count, 1.70, name),
                "charge": _read_float_list(ligand, "charge", atom_count, 0.0, name),
                "hydrophobic": _read_flag_list(ligand, "hydrophobic", atom_count, name),
                "donor": _read_flag_list(ligand, "donor", atom_count, name),
                "acceptor": _read_flag_list(ligand, "acceptor", atom_count, name),
                "internal_pair_i": pair_i,
                "internal_pair_j": pair_j,
                "internal_rep_only_pair_i": rep_pair_i,
                "internal_rep_only_pair_j": rep_pair_j,
                "internal_rep_only_pair_r_core": rep_pair_r_core,
            }
        )
    box = queries.get("box")
    if box is None:
        box_center = list(_DEFAULT_BOX_CENTER)
        box_half = list(_DEFAULT_BOX_HALF)
    else:
        if not isinstance(box, Mapping):
            raise TypeError("queries.box must be a mapping")
        center_values = _read_sequence(box.get("center", _DEFAULT_BOX_CENTER), "box.center")
        half_values = _read_sequence(box.get("half", _DEFAULT_BOX_HALF), "box.half")
        if len(center_values) != 3 or len(half_values) != 3:
            raise ValueError("box.center and box.half must contain 3 values")
        box_center = [_finite_float(v, "box.center") for v in center_values]
        box_half = [_finite_float(v, "box.half") for v in half_values]
    if any(value <= 0.0 for value in box_half):
        raise ValueError("box.half values must be positive")
    scorer_input = queries.get("scorer") or {}
    if not isinstance(scorer_input, Mapping):
        raise TypeError("queries.scorer must be a mapping")
    scorer_params = dict(_DEFAULT_SCORER_PARAMS)
    for key in _DEFAULT_SCORER_PARAMS:
        if key in scorer_input:
            scorer_params[key] = _finite_float(scorer_input[key], f"scorer.{key}")
    if not (0.0 < scorer_params["r_on"] < scorer_params["r_cut"]):
        raise ValueError("scorer must satisfy 0 < r_on < r_cut")
    if not (0.0 < scorer_params["soft_rep_scale"] <= 1.0):
        raise ValueError("scorer.soft_rep_scale must be in (0, 1]")
    if scorer_params["grid_spacing"] <= 0.0 or scorer_params["grid_margin"] < 0.0:
        raise ValueError("scorer grid spacing must be positive and margin non-negative")
    return {
        "receptor": normalized_receptor,
        "ligands": normalized_ligands,
        "box_center": box_center,
        "box_half": box_half,
        "scorer": scorer_params,
    }


def _ctypes_double_array(values: Sequence[float]) -> tuple[Any, Any]:
    array = (ctypes.c_double * len(values))(*values)
    return array, ctypes.cast(array, ctypes.POINTER(ctypes.c_double))


def _ctypes_uint8_array(values: Sequence[int]) -> tuple[Any, Any]:
    array = (ctypes.c_uint8 * len(values))(*values)
    return array, ctypes.cast(array, ctypes.POINTER(ctypes.c_uint8))


def _ctypes_size_array(values: Sequence[int]) -> tuple[Any, Any]:
    array = (ctypes.c_size_t * len(values))(*values)
    return array, ctypes.cast(array, ctypes.POINTER(ctypes.c_size_t))


def _load_available_lane_library(lane: str, device_ordinal: int) -> ctypes.CDLL | None:
    for path in _candidate_native_libraries():
        try:
            library = ctypes.CDLL(path)
        except OSError:
            continue
        available, _, _, _ = _probe_lane(library, lane, device_ordinal)
        if available:
            return library
    return None


def _native_error_message(error_buffer: Any, status_code: int, fallback: str) -> str:
    detail = error_buffer.value.decode("utf-8", errors="replace").strip()
    if detail:
        return f"{HIP_PROVIDER_FAIL_CLOSED_CODE}: native status={status_code}: {detail}"
    return f"{HIP_PROVIDER_FAIL_CLOSED_CODE}: native status={status_code}: {fallback}"


def _score_batch_native(
    provider: "HipScorerV2AffinityGridBatchProvider",
    normalized: Mapping[str, Any],
    base_status: Mapping[str, Any],
) -> list[dict[str, Any]]:
    lane = provider.backend
    symbols = _LANE_SYMBOLS[lane]
    library = _load_available_lane_library(lane, provider.device_ordinal)
    if library is None:
        status = dict(base_status)
        status["available"] = False
        status["backend_available"] = False
        status["backend_status"] = HIP_PROVIDER_BACKEND_STATUS_FAIL_CLOSED
        status["fail_closed"] = True
        status["error_code"] = HIP_PROVIDER_FAIL_CLOSED_CODE
        raise HipBackendUnavailableError(
            None,
            backend=lane,
            device_ordinal=provider.device_ordinal,
            status=status,
        )
    try:
        create_fn = getattr(library, symbols["create"])
        destroy_fn = getattr(library, symbols["destroy"])
        score_fn = getattr(library, symbols["score_batch"])
    except AttributeError as exc:
        status = dict(base_status)
        status["available"] = False
        status["backend_available"] = False
        status["backend_status"] = HIP_PROVIDER_BACKEND_STATUS_FAIL_CLOSED
        status["fail_closed"] = True
        status["error_code"] = HIP_PROVIDER_FAIL_CLOSED_CODE
        raise HipBackendUnavailableError(
            None,
            backend=lane,
            device_ordinal=provider.device_ordinal,
            status=status,
        ) from exc
    create_fn.argtypes = [
        ctypes.c_int32,
        ctypes.POINTER(_CContext),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_char),
        ctypes.c_size_t,
    ]
    create_fn.restype = ctypes.c_int32
    destroy_fn.argtypes = [ctypes.c_void_p]
    destroy_fn.restype = None
    score_fn.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_CBatch),
        ctypes.POINTER(_COutput),
        ctypes.POINTER(ctypes.c_char),
        ctypes.c_size_t,
    ]
    score_fn.restype = ctypes.c_int32

    keepalive: list[Any] = []
    receptor = normalized["receptor"]
    receptor_count = len(receptor["position_x"])
    rx_arr, rx_ptr = _ctypes_double_array(receptor["position_x"])
    ry_arr, ry_ptr = _ctypes_double_array(receptor["position_y"])
    rz_arr, rz_ptr = _ctypes_double_array(receptor["position_z"])
    rr_arr, rr_ptr = _ctypes_double_array(receptor["radius"])
    rv_arr, rv_ptr = _ctypes_double_array(receptor["vdw"])
    rq_arr, rq_ptr = _ctypes_double_array(receptor["charge"])
    rh_arr, rh_ptr = _ctypes_uint8_array(receptor["hydrophobic"])
    rd_arr, rd_ptr = _ctypes_uint8_array(receptor["donor"])
    ra_arr, ra_ptr = _ctypes_uint8_array(receptor["acceptor"])
    rm_arr, rm_ptr = _ctypes_uint8_array(receptor["metal"])
    keepalive.extend(
        [rx_arr, ry_arr, rz_arr, rr_arr, rv_arr, rq_arr,
         rh_arr, rd_arr, ra_arr, rm_arr]
    )
    context = _CContext()
    context.struct_size = ctypes.sizeof(_CContext)
    context.abi_version = HIP_PROVIDER_ABI_VERSION
    context.receptor_atom_count = receptor_count
    context.receptor_x = rx_ptr
    context.receptor_y = ry_ptr
    context.receptor_z = rz_ptr
    context.receptor_radius = rr_ptr
    context.receptor_vdw = rv_ptr
    context.receptor_charge = rq_ptr
    context.receptor_hydrophobic = rh_ptr
    context.receptor_donor = rd_ptr
    context.receptor_acceptor = ra_ptr
    context.receptor_metal = rm_ptr
    for axis in range(3):
        context.box_center[axis] = normalized["box_center"][axis]
        context.box_half[axis] = normalized["box_half"][axis]
    scorer = normalized["scorer"]
    context.grid_spacing = scorer["grid_spacing"]
    context.grid_margin = scorer["grid_margin"]
    context.r_on = scorer["r_on"]
    context.r_cut = scorer["r_cut"]
    context.w_g1 = scorer["w_g1"]
    context.w_g2 = scorer["w_g2"]
    context.w_rep = scorer["w_rep"]
    context.w_hyd = scorer["w_hyd"]
    context.w_hb = scorer["w_hb"]
    context.w_elec = scorer["w_elec"]
    context.w_box = scorer["w_box"]
    context.w_core = scorer["w_core"]
    context.core_vdw_ratio = scorer["core_vdw_ratio"]
    context.soft_rep_scale = scorer["soft_rep_scale"]

    ligands = normalized["ligands"]
    query_array = (_CLigandQuery * len(ligands))()
    for ligand_index, ligand in enumerate(ligands):
        qx_arr, qx_ptr = _ctypes_double_array(ligand["position_x"])
        qy_arr, qy_ptr = _ctypes_double_array(ligand["position_y"])
        qz_arr, qz_ptr = _ctypes_double_array(ligand["position_z"])
        qr_arr, qr_ptr = _ctypes_double_array(ligand["radius"])
        qv_arr, qv_ptr = _ctypes_double_array(ligand["vdw"])
        qq_arr, qq_ptr = _ctypes_double_array(ligand["charge"])
        qh_arr, qh_ptr = _ctypes_uint8_array(ligand["hydrophobic"])
        qd_arr, qd_ptr = _ctypes_uint8_array(ligand["donor"])
        qa_arr, qa_ptr = _ctypes_uint8_array(ligand["acceptor"])
        keepalive.extend(
            [qx_arr, qy_arr, qz_arr, qr_arr, qv_arr, qq_arr,
             qh_arr, qd_arr, qa_arr]
        )
        if ligand["internal_pair_i"]:
            pi_arr, pi_ptr = _ctypes_size_array(ligand["internal_pair_i"])
            pj_arr, pj_ptr = _ctypes_size_array(ligand["internal_pair_j"])
            keepalive.extend([pi_arr, pj_arr])
        else:
            pi_ptr = None
            pj_ptr = None
        if ligand["internal_rep_only_pair_i"]:
            rpi_arr, rpi_ptr = _ctypes_size_array(ligand["internal_rep_only_pair_i"])
            rpj_arr, rpj_ptr = _ctypes_size_array(ligand["internal_rep_only_pair_j"])
            rpr_arr, rpr_ptr = _ctypes_double_array(
                ligand["internal_rep_only_pair_r_core"]
            )
            keepalive.extend([rpi_arr, rpj_arr, rpr_arr])
        else:
            rpi_ptr = None
            rpj_ptr = None
            rpr_ptr = None
        query = query_array[ligand_index]
        query.struct_size = ctypes.sizeof(_CLigandQuery)
        query.abi_version = HIP_PROVIDER_ABI_VERSION
        query.atom_count = len(ligand["position_x"])
        query.position_x = qx_ptr
        query.position_y = qy_ptr
        query.position_z = qz_ptr
        query.radius = qr_ptr
        query.vdw = qv_ptr
        query.charge = qq_ptr
        query.hydrophobic = qh_ptr
        query.donor = qd_ptr
        query.acceptor = qa_ptr
        query.internal_pair_count = len(ligand["internal_pair_i"])
        query.internal_pair_i = pi_ptr
        query.internal_pair_j = pj_ptr
        query.internal_rep_only_pair_count = len(ligand["internal_rep_only_pair_i"])
        query.internal_rep_only_pair_i = rpi_ptr
        query.internal_rep_only_pair_j = rpj_ptr
        query.internal_rep_only_pair_r_core = rpr_ptr
    batch = _CBatch()
    batch.struct_size = ctypes.sizeof(_CBatch)
    batch.abi_version = HIP_PROVIDER_ABI_VERSION
    batch.query_count = len(ligands)
    batch.queries = ctypes.cast(query_array, ctypes.POINTER(_CLigandQuery))
    rows = (_CRow * len(ligands))()
    for row in rows:
        row.struct_size = ctypes.sizeof(_CRow)
        row.abi_version = HIP_PROVIDER_ABI_VERSION
    output = _COutput()
    output.struct_size = ctypes.sizeof(_COutput)
    output.abi_version = HIP_PROVIDER_ABI_VERSION
    output.capacity = len(ligands)
    output.evaluated_count = 0
    output.rows = ctypes.cast(rows, ctypes.POINTER(_CRow))

    error_buffer = ctypes.create_string_buffer(_ERROR_CAPACITY)
    error_pointer = ctypes.cast(error_buffer, ctypes.POINTER(ctypes.c_char))
    state = ctypes.c_void_p()
    create_status = int(
        create_fn(
            ctypes.c_int32(provider.device_ordinal),
            ctypes.byref(context),
            ctypes.byref(state),
            error_pointer,
            ctypes.c_size_t(_ERROR_CAPACITY),
        )
    )
    if create_status != 0:
        detail = error_buffer.value.decode("utf-8", errors="replace").strip()
        if create_status == _STATUS_CODE_BACKEND_UNAVAILABLE:
            status = dict(base_status)
            status["available"] = False
            status["backend_available"] = False
            status["backend_status"] = HIP_PROVIDER_BACKEND_STATUS_FAIL_CLOSED
            status["fail_closed"] = True
            status["error_code"] = HIP_PROVIDER_FAIL_CLOSED_CODE
            status["reason"] = (
                f"{HIP_PROVIDER_FAIL_CLOSED_CODE}: native create failed: "
                f"{detail or 'backend unavailable'}; CPU fallback is disabled"
            )
            raise HipBackendUnavailableError(
                None,
                backend=lane,
                device_ordinal=provider.device_ordinal,
                status=status,
            )
        if create_status == _STATUS_CODE_INVALID_ARGUMENT:
            raise ValueError(detail or "native provider rejected query payload")
        raise RuntimeError(
            _native_error_message(error_buffer, create_status, "native create failed")
        )
    try:
        score_status = int(
            score_fn(
                state,
                ctypes.byref(batch),
                ctypes.byref(output),
                error_pointer,
                ctypes.c_size_t(_ERROR_CAPACITY),
            )
        )
        if score_status != 0:
            detail = error_buffer.value.decode("utf-8", errors="replace").strip()
            if score_status == _STATUS_CODE_BACKEND_UNAVAILABLE:
                status = dict(base_status)
                status["available"] = False
                status["backend_available"] = False
                status["backend_status"] = HIP_PROVIDER_BACKEND_STATUS_FAIL_CLOSED
                status["fail_closed"] = True
                status["error_code"] = HIP_PROVIDER_FAIL_CLOSED_CODE
                status["reason"] = (
                    f"{HIP_PROVIDER_FAIL_CLOSED_CODE}: native score_batch failed: "
                    f"{detail or 'backend unavailable'}; CPU fallback is disabled"
                )
                raise HipBackendUnavailableError(
                    None,
                    backend=lane,
                    device_ordinal=provider.device_ordinal,
                    status=status,
                )
            if score_status == _STATUS_CODE_INVALID_ARGUMENT:
                raise ValueError(detail or "native provider rejected score batch")
            raise RuntimeError(
                _native_error_message(error_buffer, score_status, "native score batch failed")
            )
    finally:
        if state.value:
            destroy_fn(state)
    evaluated = int(output.evaluated_count)
    result_rows: list[dict[str, Any]] = []
    for index in range(evaluated):
        row = rows[index]
        result_rows.append(
            {
                "index": index,
                "status": int(row.status),
                "total_score": float(row.total_score),
                "score_terms": {
                    name: float(row.score_terms[term_index])
                    for term_index, name in enumerate(HIP_SCORER_V2_TERM_NAMES)
                },
                "grid_interaction_energy": float(row.grid_interaction_energy),
                "grid_box_energy": float(row.grid_box_energy),
            }
        )
    return result_rows


class HipScorerV2AffinityGridBatchProvider:
    """Fail-closed batch provider wrapper for scorer_v2 + 3D affinity grid."""

    def __init__(self, backend: str = "hip_safe", device_ordinal: int = 0) -> None:
        if not isinstance(backend, str) or backend not in HIP_BACKENDS:
            raise ValueError(
                f"backend must be one of {HIP_BACKENDS}, got {backend!r}"
            )
        ordinal = _validate_device_ordinal(device_ordinal)
        self.backend = backend
        self.device_ordinal = ordinal

    def status(self) -> dict[str, Any]:
        return _status_for_backend(
            hip_provider_status(self.device_ordinal), self.backend
        )

    def score_batch(self, queries: Any) -> list[dict[str, Any]]:
        """Score a batch only when the real HIP provider is available.

        Unavailable providers raise :class:`HipBackendUnavailableError`
        before reading ``queries`` and never mutate the input or fall back to
        CPU scoring.
        """

        base_status = hip_provider_status(self.device_ordinal)
        status = _status_for_backend(base_status, self.backend)
        if not bool(status.get("available", False)):
            raise HipBackendUnavailableError(
                None,
                backend=self.backend,
                device_ordinal=self.device_ordinal,
                status=status,
            )
        normalized = _normalize_query_payload(queries)
        return _score_batch_native(self, normalized, base_status)


HipAffinityBatchProvider = HipScorerV2AffinityGridBatchProvider
probe_hip_provider = hip_provider_status

__all__ = [
    "HIP_AFFINITY_PROVIDER_SCHEMA_ID",
    "HIP_BACKENDS",
    "HIP_PROVIDER_FAIL_CLOSED_CODE",
    "HIP_PROVIDER_REQUIRED_BUILD_OPTION",
    "HipAffinityBatchProvider",
    "HipBackendUnavailableError",
    "HipScorerV2AffinityGridBatchProvider",
    "hip_batch_available",
    "hip_provider_status",
    "probe_hip_provider",
]
