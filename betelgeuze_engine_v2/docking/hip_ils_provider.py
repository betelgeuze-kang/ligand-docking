"""ROCm gfx1030 GPU-resident ILS provider (zero-torch, fail-closed).

This module is the Python boundary for the Wave B HIP ILS kernels in
``native/src/hip/hip_ils_provider.{h,hip}``.  It imports no PyTorch code and
never falls back to CPU search: when the explicit shared library path
``BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY`` is unset/invalid, when the library is
the fail-closed stub, or when no qualified gfx1030 HIP device is visible,
``probe()`` reports ``available=False`` / ``fail_closed=True`` and execution
raises :class:`HipIlsUnavailableError`.

The provider implements the ADR-0002 Revision 3 ABI v3 plus diagnostic
helpers for parity testing.  GPU Stage 2 searches on the flattened TorsionTree
SoA in f64 geometry with f32 trilinear grid lookup / f32 FastInternalTable and
CPU-precomputed pairwise tables, then the selected basins are polished with
the authoritative CPU exact f64 native ScorerV2 BFGS (Rust native bindings).
"""
from __future__ import annotations

import ctypes
from collections import OrderedDict
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import time
from typing import Any, Mapping, Sequence

import numpy as np

SCHEMA_ID = "betelgeuze.step9_waveB_hip_ils_provider/1.0.0"
BACKEND = "hip_ils"
ABI_VERSION = 3
LIBRARY_ENV_VAR = "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY"
QUALIFIED_GPU_ARCH = "gfx1030"
QUALIFIED_ROCM_RELEASE = "6.0.2"
MAX_BATCH_WORKGROUPS = 4096
MAX_WALKERS_PER_LIGAND = 256
MAX_BATCH_LIGANDS = 256
MAX_ATOMS = 256
MAX_NODES = 256
MAX_ROTORS = 64
MAX_LOCAL_ARCHIVE = 20
MAX_N_POLISH = 256
GRID_MAX_DIMS = 512
INT_TABLE_DR = 0.005
PAULI_CELL_SIZE = 3.2
BOX_WALL_WEIGHT = 1.0
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
REQUIRED_SYMBOLS = (
    "bg_hip_grid_build",
    "bg_hip_grid_destroy",
    "bg_hip_grid_get_metadata",
    "bg_hip_grid_copy_channel_f32",
    "bg_hip_grid_copy_rec_flags",
    "bg_hip_ils_search",
    "bg_hip_ils_search_batch",
    "bg_hip_ils_batch_result_destroy",
    "bg_hip_ils_eval_fixed_pose",
    "bg_hip_ils_get_last_stats",
    "bg_hip_ils_provider_is_available_v1",
)


_LAST_POLISH_PROFILE: dict[str, Any] | None = None

class HipIlsUnavailableError(RuntimeError):
    """Fail-closed GPU ILS provider unavailable error (no CPU fallback)."""

    def __init__(self, message: str | None = None, *, status: Mapping[str, Any] | None = None) -> None:
        self.code = "hip_ils_unavailable"
        self.fail_closed_code = self.code
        self.fallback_to_cpu = False
        self.status = dict(status) if isinstance(status, Mapping) else {}
        self.backend_status = str(self.status.get("backend_status", "fail_closed_stub"))
        if message is None:
            message = self.status.get("error") or "hip_ils provider unavailable (fail-closed; no CPU fallback)"
        super().__init__(str(message))


# ---------------------------------------------------------------------------
# ctypes ABI mirrors of native/src/hip/hip_ils_provider.h
# ---------------------------------------------------------------------------
class _GridParams(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("rec_coords", ctypes.POINTER(ctypes.c_float)),
        ("rec_radii", ctypes.POINTER(ctypes.c_float)),
        ("rec_vdw", ctypes.POINTER(ctypes.c_float)),
        ("rec_flags", ctypes.POINTER(ctypes.c_uint8)),
        ("n_rec", ctypes.c_uint32),
        ("origin", ctypes.c_double * 3),
        ("dims", ctypes.c_uint32 * 3),
        ("spacing", ctypes.c_double),
        ("r_on", ctypes.c_double),
        ("r_cut", ctypes.c_double),
        ("w_g1", ctypes.c_double),
        ("w_g2", ctypes.c_double),
        ("w_rep", ctypes.c_double),
        ("w_hyd", ctypes.c_double),
        ("w_hb", ctypes.c_double),
        ("soft_rep_scale", ctypes.c_double),
        ("core_vdw_ratio", ctypes.c_double),
        ("w_core", ctypes.c_double),
        ("lig_type_radii", ctypes.POINTER(ctypes.c_float)),
        ("lig_type_flags", ctypes.POINTER(ctypes.c_uint8)),
        ("n_lt", ctypes.c_uint32),
    ]


class _LigandSoa(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("num_ligands", ctypes.c_uint32),
        ("total_atoms", ctypes.c_uint32),
        ("total_heavy_atoms", ctypes.c_uint32),
        ("total_nodes", ctypes.c_uint32),
        ("total_internal_pairs", ctypes.c_uint32),
        ("total_internal_table_entries", ctypes.c_uint32),
        ("internal_table_n_bins", ctypes.c_uint32),
        ("internal_table_inv_dr", ctypes.c_float),
        ("internal_table_r_cut_sq", ctypes.c_float),
        ("total_pair_14", ctypes.c_uint32),
        ("ligand_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("heavy_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("node_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("internal_pair_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("pair_14_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("heavy_coords_init", ctypes.POINTER(ctypes.c_float)),
        ("heavy_mask", ctypes.POINTER(ctypes.c_uint8)),
        ("lig_heavy_vdw", ctypes.POINTER(ctypes.c_float)),
        ("lig_type_of_heavy", ctypes.POINTER(ctypes.c_uint16)),
        ("node_parent", ctypes.POINTER(ctypes.c_uint32)),
        ("node_axis_atom_a", ctypes.POINTER(ctypes.c_uint32)),
        ("node_axis_atom_b", ctypes.POINTER(ctypes.c_uint32)),
        ("node_atom_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("node_atom_indices", ctypes.POINTER(ctypes.c_uint32)),
        ("node_dfs_order", ctypes.POINTER(ctypes.c_uint32)),
        ("atom_to_node", ctypes.POINTER(ctypes.c_uint32)),
        ("num_rotatable_bonds", ctypes.POINTER(ctypes.c_uint32)),
        ("internal_pair_i", ctypes.POINTER(ctypes.c_uint32)),
        ("internal_pair_j", ctypes.POINTER(ctypes.c_uint32)),
        ("internal_pair_table_base", ctypes.POINTER(ctypes.c_uint32)),
        ("internal_table_e", ctypes.POINTER(ctypes.c_float)),
        ("internal_table_de_dr", ctypes.POINTER(ctypes.c_float)),
        ("pair_14_i", ctypes.POINTER(ctypes.c_uint32)),
        ("pair_14_j", ctypes.POINTER(ctypes.c_uint32)),
        ("pair_14_r_core", ctypes.POINTER(ctypes.c_float)),
    ]


class _BatchParams(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("grid", ctypes.c_void_p),
        ("ligand", ctypes.POINTER(_LigandSoa)),
        ("box_center", ctypes.POINTER(ctypes.c_float)),
        ("box_half", ctypes.POINTER(ctypes.c_float)),
        ("master_seed", ctypes.c_uint64),
        ("total_workgroups", ctypes.c_uint32),
        ("per_ligand_exhaustiveness", ctypes.POINTER(ctypes.c_uint32)),
        ("per_ligand_mc_steps", ctypes.POINTER(ctypes.c_uint32)),
        ("walker_ligand_id", ctypes.POINTER(ctypes.c_uint32)),
        ("walker_local_id", ctypes.POINTER(ctypes.c_uint32)),
        ("mc_bfgs_iters", ctypes.c_uint32),
        ("n_polish", ctypes.c_uint32),
        ("cluster_rmsd_milli", ctypes.c_uint32),
        ("local_archive_cap", ctypes.c_uint32),
        ("guided_seeds", ctypes.POINTER(ctypes.c_float)),
        ("guided_seed_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("num_guided_seeds", ctypes.c_uint32),
    ]


class _BatchResult(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("num_ligands", ctypes.c_uint32),
        ("num_basins_total", ctypes.c_uint32),
        ("ligand_basin_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("basin_atom_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("basin_coords", ctypes.POINTER(ctypes.c_float)),
        ("basin_translation", ctypes.POINTER(ctypes.c_float)),
        ("basin_quaternion", ctypes.POINTER(ctypes.c_float)),
        ("basin_torsion_offsets", ctypes.POINTER(ctypes.c_uint32)),
        ("basin_torsions", ctypes.POINTER(ctypes.c_float)),
        ("basin_grid_energy", ctypes.POINTER(ctypes.c_float)),
        ("basin_worker_id", ctypes.POINTER(ctypes.c_uint32)),
        ("basin_step_id", ctypes.POINTER(ctypes.c_uint32)),
        ("kernel_ms", ctypes.c_float),
    ]


def _ptr(arr: np.ndarray, ctype: Any) -> Any:
    return arr.ctypes.data_as(ctypes.POINTER(ctype))


def _err_text(buf: ctypes.Array) -> str:
    try:
        return bytes(buf).split(b"\x00", 1)[0].decode("utf-8", "replace")
    except Exception:
        return ""


class _LoadedLibrary:
    def __init__(self, path: str, digest: str, lib: ctypes.CDLL) -> None:
        self.path = path
        self.sha256 = digest
        self.lib = lib


_LIB_CACHE: dict[str, tuple[Any, _LoadedLibrary | None, str, str]] = {}


def _resolve_library() -> tuple[_LoadedLibrary | None, str | None, str, str]:
    path_env = os.environ.get(LIBRARY_ENV_VAR)
    if not path_env:
        return None, "hip_ils_provider_library_unset", "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY is not set", ""
    path = str(Path(path_env).expanduser())
    if not Path(path).is_file():
        return None, "hip_ils_provider_library_missing", f"library path does not exist: {path}", path
    try:
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except Exception as exc:
        return None, "hip_ils_provider_library_invalid", f"unable to read library: {type(exc).__name__}: {exc}", path
    cached = _LIB_CACHE.get(path)
    if cached is not None and cached[0] == (os.path.getmtime(path), os.path.getsize(path), digest):
        return cached[1], None if cached[1] is not None else cached[2], cached[3], path
    try:
        lib = ctypes.CDLL(path, mode=ctypes.RTLD_LOCAL)
        missing = [name for name in REQUIRED_SYMBOLS if not hasattr(lib, name)]
        if missing:
            return None, "hip_ils_provider_library_invalid", f"library missing symbols: {missing}", path
        _configure_library(lib)
        loaded = _LoadedLibrary(path, digest, lib)
        _LIB_CACHE[path] = ((os.path.getmtime(path), os.path.getsize(path), digest), loaded, "", path)
        return loaded, None, "", path
    except OSError as exc:
        _LIB_CACHE[path] = ((os.path.getmtime(path), os.path.getsize(path), digest), None,
                            "hip_ils_provider_library_invalid", path)
        return None, "hip_ils_provider_library_invalid", f"ctypes.CDLL failed: {exc}", path


def _configure_library(lib: ctypes.CDLL) -> None:
    lib.bg_hip_grid_build.argtypes = [
        ctypes.POINTER(_GridParams),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_uint64),
        ctypes.POINTER(ctypes.c_float),
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.bg_hip_grid_build.restype = ctypes.c_int32
    lib.bg_hip_grid_destroy.argtypes = [ctypes.c_void_p]
    lib.bg_hip_grid_destroy.restype = None
    lib.bg_hip_grid_get_metadata.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint64),
    ]
    lib.bg_hip_grid_get_metadata.restype = ctypes.c_int32
    lib.bg_hip_grid_copy_channel_f32.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_float),
        ctypes.c_size_t,
    ]
    lib.bg_hip_grid_copy_channel_f32.restype = ctypes.c_int32
    lib.bg_hip_grid_copy_rec_flags.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_size_t,
    ]
    lib.bg_hip_grid_copy_rec_flags.restype = ctypes.c_int32
    lib.bg_hip_ils_search_batch.argtypes = [
        ctypes.POINTER(_BatchParams),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.bg_hip_ils_search_batch.restype = ctypes.c_int32
    lib.bg_hip_ils_search.argtypes = [
        ctypes.POINTER(_BatchParams),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.bg_hip_ils_search.restype = ctypes.c_int32
    lib.bg_hip_ils_batch_result_destroy.argtypes = [ctypes.c_void_p]
    lib.bg_hip_ils_batch_result_destroy.restype = None
    lib.bg_hip_ils_eval_fixed_pose.argtypes = [
        ctypes.POINTER(_BatchParams),
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.bg_hip_ils_eval_fixed_pose.restype = ctypes.c_int32
    lib.bg_hip_ils_get_last_stats.argtypes = [
        ctypes.POINTER(ctypes.c_uint64),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    lib.bg_hip_ils_get_last_stats.restype = None
    lib.bg_hip_ils_provider_is_available_v1.argtypes = [
        ctypes.c_int32,
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.bg_hip_ils_provider_is_available_v1.restype = ctypes.c_int32


def _base_probe_dict(library_path: str | None = None, library_sha256: str | None = None) -> dict[str, Any]:
    return {
        "schema_id": SCHEMA_ID,
        "backend": BACKEND,
        "abi_version": ABI_VERSION,
        "available": False,
        "fail_closed": True,
        "backend_status": "fail_closed_stub",
        "error_code": None,
        "error": "",
        "library_path": library_path,
        "library_sha256": library_sha256,
        "device_name": None,
        "gpu_arch": None,
        "qualified_gpu_arch": QUALIFIED_GPU_ARCH,
        "qualified_rocm_release": QUALIFIED_ROCM_RELEASE,
        "max_batch_workgroups": MAX_BATCH_WORKGROUPS,
        "max_walkers_per_ligand": MAX_WALKERS_PER_LIGAND,
        "max_walkers": MAX_WALKERS_PER_LIGAND,
        "max_batch_ligands": MAX_BATCH_LIGANDS,
        "max_atoms": MAX_ATOMS,
        "max_nodes": MAX_NODES,
        "max_rotors": MAX_ROTORS,
        "max_local_archive": MAX_LOCAL_ARCHIVE,
        "max_n_polish": MAX_N_POLISH,
        "fallback_to_cpu": False,
        "metal_coordination_supported": False,
        "keep_binding_waters_supported": False,
        "flex_residues_supported": False,
        "requires_rocm": QUALIFIED_ROCM_RELEASE,
        "numpy_only": True,
        "torch_imported": False,
        **CLAIM_FLAGS,
    }


def probe(device_ordinal: int = 0) -> dict[str, Any]:
    """Probe the HIP ILS provider without importing torch or executing search."""
    loaded, code, error, path = _resolve_library()
    info = _base_probe_dict(path if path else None, loaded.sha256 if loaded else None)
    if loaded is None:
        info.update({
            "available": False,
            "fail_closed": True,
            "backend_status": "fail_closed_stub",
            "error_code": code or "hip_ils_provider_unavailable",
            "error": error or "libbetelgeuze_hip_ils_provider unavailable",
            "fallback_to_cpu": False,
        })
        return info
    avail = ctypes.c_uint8(0)
    name_buf = ctypes.create_string_buffer(256)
    arch_buf = ctypes.create_string_buffer(128)
    err_buf = ctypes.create_string_buffer(256)
    try:
        status = loaded.lib.bg_hip_ils_provider_is_available_v1(
            int(device_ordinal), ctypes.byref(avail), name_buf, len(name_buf),
            arch_buf, len(arch_buf), err_buf, len(err_buf),
        )
    except Exception as exc:
        info.update({
            "available": False,
            "fail_closed": True,
            "backend_status": "fail_closed_stub",
            "error_code": "hip_ils_provider_probe_exception",
            "error": f"{type(exc).__name__}: {exc}",
        })
        return info
    device_name = name_buf.value.decode("utf-8", "replace") or None
    gpu_arch = arch_buf.value.decode("utf-8", "replace") or None
    error_text = _err_text(err_buf)
    if status == 0 and int(avail.value) == 1:
        info.update({
            "available": True,
            "fail_closed": False,
            "backend_status": "available",
            "error_code": None,
            "error": "",
            "device_name": device_name,
            "gpu_arch": gpu_arch,
        })
    else:
        info.update({
            "available": False,
            "fail_closed": True,
            "backend_status": "fail_closed_stub",
            "error_code": "hip_ils_provider_unavailable",
            "error": error_text or f"HIP ILS provider unavailable (status={status}, available={int(avail.value)})",
            "device_name": device_name,
            "gpu_arch": gpu_arch,
        })
    return info


def is_available(device_ordinal: int = 0) -> bool:
    return bool(probe(device_ordinal).get("available", False))


def _require_library() -> tuple[_LoadedLibrary, dict[str, Any]]:
    status = probe()
    if not status.get("available", False):
        raise HipIlsUnavailableError(status=status)
    loaded, code, error, path = _resolve_library()
    if loaded is None:
        raise HipIlsUnavailableError(error, status=status)
    return loaded, status


# ---------------------------------------------------------------------------
# Deterministic TorsionTree flatten builder (1:1 mirror of Rust TorsionTree::build)
# ---------------------------------------------------------------------------
def _build_torsion_tree(
    ref_coords: Sequence[Sequence[float]],
    heavy_mask: Sequence[Any],
    bonds: Sequence[Sequence[int]],
    rotatable_bonds: Sequence[Sequence[int]],
) -> dict[str, Any]:
    ref = np.ascontiguousarray(ref_coords, dtype=np.float64)
    if ref.ndim != 2 or ref.shape[1] != 3:
        raise ValueError("ref_coords must have shape (n_atoms, 3)")
    n_atoms = int(ref.shape[0])
    if n_atoms == 0:
        raise ValueError("ligand must contain at least one atom")
    mask = [bool(x) for x in heavy_mask]
    if len(mask) != n_atoms:
        raise ValueError("heavy_mask length mismatch")
    heavy_indices = [i for i, flag in enumerate(mask) if flag]
    if not heavy_indices:
        heavy_indices = list(range(n_atoms))
    origin = ref[heavy_indices].mean(axis=0)
    ref_local = ref - origin
    inv_h = 1.0 / float(len(heavy_indices))
    r2_sum = float(np.sum(ref_local[heavy_indices] ** 2))
    gyration_radius = max(1.0, math.sqrt(r2_sum * inv_h))

    rot_set = set()
    for pair in rotatable_bonds:
        if len(pair) != 2:
            raise ValueError("rotatable bond must have 2 atoms")
        a, b = int(pair[0]), int(pair[1])
        if a >= n_atoms or b >= n_atoms or a == b:
            raise ValueError(f"invalid rotatable bond ({a}, {b})")
        rot_set.add((a, b) if a < b else (b, a))
    rot_list = sorted(rot_set)

    rigid_adj: list[list[int]] = [[] for _ in range(n_atoms)]
    for pair in bonds:
        if len(pair) != 2:
            raise ValueError("bond must have 2 atoms")
        a, b = int(pair[0]), int(pair[1])
        if a >= n_atoms or b >= n_atoms or a == b:
            raise ValueError(f"invalid bond ({a}, {b})")
        key = (a, b) if a < b else (b, a)
        if key not in rot_set:
            rigid_adj[a].append(b)
            rigid_adj[b].append(a)

    frag_of_atom = [-1] * n_atoms
    frag_atoms: list[list[int]] = []
    from collections import deque

    for start in range(n_atoms):
        if frag_of_atom[start] != -1:
            continue
        fid = len(frag_atoms)
        comp: list[int] = []
        q = deque([start])
        frag_of_atom[start] = fid
        while q:
            u = q.popleft()
            comp.append(u)
            for v in rigid_adj[u]:
                if frag_of_atom[v] == -1:
                    frag_of_atom[v] = fid
                    q.append(v)
        comp.sort()
        frag_atoms.append(comp)
    n_frags = len(frag_atoms)
    frag_adj: list[list[tuple[int, int, int]]] = [[] for _ in range(n_frags)]
    for a, b in rot_list:
        fa, fb = frag_of_atom[a], frag_of_atom[b]
        if fa == fb:
            raise ValueError(f"rotatable bond ({a}, {b}) lies inside a rigid ring/component")
        frag_adj[fa].append((fb, a, b))
        frag_adj[fb].append((fa, b, a))
    for edges in frag_adj:
        edges.sort()

    frag_heavy = [sum(1 for i in atoms if mask[i]) for atoms in frag_atoms]

    def _max_depth(start_f: int) -> int:
        dist = [-1] * n_frags
        dist[start_f] = 0
        dq = deque([start_f])
        max_d = 0
        while dq:
            u = dq.popleft()
            d = dist[u]
            if d > max_d:
                max_d = d
            for v, _, _ in frag_adj[u]:
                if dist[v] == -1:
                    dist[v] = d + 1
                    dq.append(v)
        return max_d

    root_frag = 0
    best_key = (0, 1 << 60, 1 << 60)
    for f in range(n_frags):
        h_cnt = frag_heavy[f]
        depth = _max_depth(f)
        min_atom = frag_atoms[f][0]
        better = (
            f == 0
            or (h_cnt > best_key[0])
            or (h_cnt == best_key[0] and depth < best_key[1])
            or (h_cnt == best_key[0] and depth == best_key[1] and min_atom < best_key[2])
        )
        if better:
            root_frag = f
            best_key = (h_cnt, depth, min_atom)

    nodes: list[dict[str, Any]] = []
    visited = [False] * n_frags
    stack: list[tuple[int, int | None, int, int]] = [(root_frag, None, 0, 0)]
    parent_frag_of: list[int | None] = [None] * n_frags
    while stack:
        frag, parent_node, axis_a, axis_b = stack.pop()
        if visited[frag]:
            raise ValueError("cycle detected in rotatable bond tree")
        visited[frag] = True
        node_idx = len(nodes)
        own_atoms = list(frag_atoms[frag])
        nodes.append({
            "parent": parent_node,
            "axis_a": axis_a,
            "axis_b": axis_b,
            "own_atoms": own_atoms,
            "own_heavy": [i for i in own_atoms if mask[i]],
        })
        p_frag = parent_frag_of[frag]
        for child_f, a_atom, b_atom in reversed(frag_adj[frag]):
            if p_frag is not None and child_f == p_frag:
                continue
            if visited[child_f]:
                raise ValueError("cycle detected in rotatable bond tree")
            parent_frag_of[child_f] = frag
            stack.append((child_f, node_idx, a_atom, b_atom))
    for f in range(n_frags):
        if not visited[f]:
            for idx in frag_atoms[f]:
                nodes[0]["own_atoms"].append(idx)
                if mask[idx]:
                    nodes[0]["own_heavy"].append(idx)
    nodes[0]["own_atoms"].sort()
    nodes[0]["own_heavy"].sort()
    for u in range(1, len(nodes)):
        a_atom = nodes[u]["axis_a"]
        b_atom = nodes[u]["axis_b"]
        if float(np.linalg.norm(ref_local[a_atom] - ref_local[b_atom])) <= 1.0e-12:
            raise ValueError(f"degenerate reference torsion axis at node {u}")
    return {
        "nodes": nodes,
        "heavy_indices": heavy_indices,
        "root_origin": origin,
        "ref_local": ref_local,
        "gyration_radius": float(gyration_radius),
        "n_rot": len(nodes) - 1,
    }


def _switch_and_deriv(r: float, r_on: float, r_cut: float) -> tuple[float, float]:
    if r <= r_on:
        return 1.0, 0.0
    if r >= r_cut:
        return 0.0, 0.0
    inv_span = 1.0 / (r_cut - r_on)
    t = (r - r_on) * inv_span
    s = 1.0 - t * t * (3.0 - 2.0 * t)
    ds = -6.0 * t * (1.0 - t) * inv_span
    return s, ds


def _smoothstep_down(d: float, lo: float, hi: float) -> tuple[float, float]:
    if d <= lo:
        return 1.0, 0.0
    if d >= hi:
        return 0.0, 0.0
    inv_span = 1.0 / (hi - lo)
    u = (d - lo) * inv_span
    val = 1.0 - u * u * (3.0 - 2.0 * u)
    dval = -6.0 * u * (1.0 - u) * inv_span
    return val, dval


def _pair_base_terms(d: float, is_hyd: bool, is_hb: bool, config: Any) -> tuple[float, float]:
    g1 = math.exp(-4.0 * d * d)
    dg1 = -8.0 * d * g1
    z2 = (d - 3.0) * 0.5
    g2 = math.exp(-z2 * z2)
    dg2 = -z2 * g2
    if d < 0.0:
        rep, drep = d * d, 2.0 * d
    else:
        rep, drep = 0.0, 0.0
    if is_hyd:
        hyd, dhyd = _smoothstep_down(d, 0.5, 1.5)
    else:
        hyd, dhyd = 0.0, 0.0
    if is_hb:
        hb, dhb = _smoothstep_down(d, -0.7, 0.0)
    else:
        hb, dhb = 0.0, 0.0
    e_g1 = float(config.w_g1) * g1
    e_g2 = float(config.w_g2) * g2
    e_rep = float(config.w_rep) * rep
    e_hyd = float(config.w_hyd) * hyd
    e_hb = float(config.w_hb) * hb
    f_tot = e_g1 + e_g2 + e_rep + e_hyd + e_hb
    df_dd = (float(config.w_g1) * dg1 + float(config.w_g2) * dg2 +
             float(config.w_rep) * drep + float(config.w_hyd) * dhyd +
             float(config.w_hb) * dhb)
    return f_tot, df_dd


def _build_fast_internal_table(typing: Any, config: Any) -> dict[str, Any]:
    r_cut = float(config.r_cut)
    r_on = float(config.r_on)
    n_bins = int(math.ceil(r_cut / INT_TABLE_DR)) + 2
    pairs = []
    type_map: dict[tuple[Any, ...], int] = {}
    type_keys: list[tuple[Any, ...]] = []
    for hi, hk in typing.internal_pairs:
        hi, hk = int(hi), int(hk)
        li = int(typing.lig_heavy_indices[hi])
        lk = int(typing.lig_heavy_indices[hk])
        r_sum = float(typing.lig_heavy_radii[hi]) + float(typing.lig_heavy_radii[hk])
        r_core = float(config.core_vdw_ratio) * (
            float(typing.lig_heavy_vdw[hi]) + float(typing.lig_heavy_vdw[hk])
        )
        is_hyd = bool(typing.lig_heavy_hyd[hi] and typing.lig_heavy_hyd[hk])
        is_hb = bool(
            (typing.lig_heavy_donor[hi] and typing.lig_heavy_acceptor[hk])
            or (typing.lig_heavy_acceptor[hi] and typing.lig_heavy_donor[hk])
        )
        key = (struct.pack("<d", r_sum), struct.pack("<d", r_core), is_hyd, is_hb)
        tid = type_map.get(key)
        if tid is None:
            tid = len(type_keys)
            type_map[key] = tid
            type_keys.append(key)
        pairs.append((li, lk, tid * n_bins))
    table_e = np.zeros(len(type_keys) * n_bins, dtype=np.float32)
    table_de = np.zeros(len(type_keys) * n_bins, dtype=np.float32)
    w_core = float(config.w_core)
    for tid, key in enumerate(type_keys):
        r_sum = struct.unpack("<d", key[0])[0]
        r_core = struct.unpack("<d", key[1])[0]
        is_hyd = bool(key[2])
        is_hb = bool(key[3])
        base = tid * n_bins
        for bin_idx in range(n_bins):
            r = bin_idx * INT_TABLE_DR
            if r >= r_cut:
                continue
            d = r - r_sum
            s, ds = _switch_and_deriv(r, r_on, r_cut)
            f_tot, df_dd = _pair_base_terms(d, is_hyd, is_hb, config)
            if w_core > 0.0 and r < r_core:
                pen = r_core - r
                f_tot += w_core * pen * pen
                df_dd += -2.0 * w_core * pen
            table_e[base + bin_idx] = np.float32(s * f_tot)
            table_de[base + bin_idx] = np.float32(ds * f_tot + s * df_dd)
    return {
        "pairs": pairs,
        "table_e": table_e,
        "table_de": table_de,
        "n_bins": n_bins,
        "inv_dr": np.float32(1.0 / INT_TABLE_DR),
        "r_cut_sq": np.float32(r_cut * r_cut),
        "n_types": len(type_keys),
    }


def _ligand_type_palette(typing: Any, base_id: int, union_map: dict[tuple[Any, ...], int],
                         union_radii: list[float], union_flags: list[int]) -> tuple[int, list[int]]:
    del base_id  # gids are global union indices; parameter retained for API compatibility
    type_ids: list[int] = []
    for hi in range(len(typing.lig_heavy_indices)):
        radius = float(np.float32(float(typing.lig_heavy_radii[hi])))
        hyd = bool(typing.lig_heavy_hyd[hi])
        donor = bool(typing.lig_heavy_donor[hi])
        acceptor = bool(typing.lig_heavy_acceptor[hi])
        key = (struct.pack("<f", radius), hyd, donor, acceptor)
        gid = union_map.get(key)
        if gid is None:
            gid = len(union_radii)
            union_map[key] = gid
            union_radii.append(radius)
            flags = (1 if hyd else 0) | (2 if donor else 0) | (4 if acceptor else 0)
            union_flags.append(flags)
        type_ids.append(gid)
    return len(union_radii), type_ids


def _ligand_flags(typing: Any) -> np.ndarray:
    n = len(typing.rec_heavy_indices)
    flags = np.zeros(n, dtype=np.uint8)
    for i in range(n):
        if typing.rec_heavy_hyd[i]:
            flags[i] |= 0x01
        if typing.rec_heavy_donor[i]:
            flags[i] |= 0x02
        if typing.rec_heavy_acceptor[i]:
            flags[i] |= 0x04
        if typing.rec_heavy_metal[i]:
            flags[i] |= 0x08
    return flags


# ---------------------------------------------------------------------------
# Raw/prepared receptor grid construction
# ---------------------------------------------------------------------------
class HipReceptorGridSession:
    """Owns one GPU-receptor affinity grid + Pauli CSR handle."""

    def __init__(self, loaded: _LoadedLibrary, ptr: int, meta: dict[str, Any]) -> None:
        self._loaded = loaded
        self._ptr = int(ptr)
        self.metadata = dict(meta)
        self.build_ms = float(meta.get("build_ms", 0.0))
        self.grid_bytes = int(meta.get("grid_bytes", 0))
        self.palette_radii = np.asarray(meta.get("palette_radii", []), dtype=np.float32)
        self.palette_flags = np.asarray(meta.get("palette_flags", []), dtype=np.uint8)
        self.key = meta.get("key")

    @property
    def ptr(self) -> int:
        if not self._ptr:
            raise RuntimeError("grid session is closed")
        return self._ptr

    @property
    def dims(self) -> tuple[int, int, int]:
        d = self.metadata["dims"]
        return (int(d[0]), int(d[1]), int(d[2]))

    @property
    def origin(self) -> tuple[float, float, float]:
        o = self.metadata["origin"]
        return (float(o[0]), float(o[1]), float(o[2]))

    @property
    def spacing(self) -> float:
        return float(self.metadata["spacing"])

    @property
    def n_lt(self) -> int:
        return int(self.metadata["n_lt"])

    @property
    def n_rec(self) -> int:
        return int(self.metadata["n_rec"])

    @property
    def n_pauli_atoms(self) -> int:
        return int(self.metadata["n_pauli_atoms"])

    def close(self) -> None:
        if self._ptr:
            self._loaded.lib.bg_hip_grid_destroy(ctypes.c_void_p(self._ptr))
            self._ptr = 0

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def __enter__(self) -> "HipReceptorGridSession":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def copy_channel(self, lig_type: int) -> np.ndarray:
        nx, ny, nz = self.dims
        count = nx * ny * nz
        out = np.zeros(count, dtype=np.float32)
        status = self._loaded.lib.bg_hip_grid_copy_channel_f32(
            ctypes.c_void_p(self.ptr), int(lig_type),
            _ptr(out, ctypes.c_float), ctypes.c_size_t(count),
        )
        if status != 0:
            raise RuntimeError(f"bg_hip_grid_copy_channel_f32 failed status={status}")
        return out.reshape((nz, ny, nx))

    def copy_rec_flags(self) -> np.ndarray:
        n_rec = self.n_rec
        out = np.zeros(max(1, n_rec), dtype=np.uint8)
        status = self._loaded.lib.bg_hip_grid_copy_rec_flags(
            ctypes.c_void_p(self.ptr), _ptr(out, ctypes.c_uint8), ctypes.c_size_t(max(1, n_rec)),
        )
        if status != 0:
            raise RuntimeError(f"bg_hip_grid_copy_rec_flags failed status={status}")
        return out[:n_rec].copy()


def _check_status(status: int, error: str, what: str) -> None:
    if status == 0:
        return
    msg = f"{what} failed (status={status}): {error}".strip()
    if status == 1:
        raise HipIlsUnavailableError(msg)
    if status == 2:
        raise ValueError(msg)
    if status == 3:
        raise MemoryError(msg)
    raise RuntimeError(msg)


def build_hip_grid_session_raw(
    *,
    rec_coords: Any,
    rec_radii: Any,
    rec_vdw: Any,
    rec_flags: Any,
    lig_type_radii: Any,
    lig_type_flags: Any,
    origin: Sequence[float],
    dims: Sequence[int],
    spacing: float,
    r_on: float,
    r_cut: float,
    w_g1: float,
    w_g2: float,
    w_rep: float,
    w_hyd: float,
    w_hb: float,
    soft_rep_scale: float = 0.25,
    core_vdw_ratio: float = 0.77,
    w_core: float = 80.0,
    key: Any = None,
) -> HipReceptorGridSession:
    loaded, _status = _require_library()
    coords = np.ascontiguousarray(rec_coords, dtype=np.float32)
    if coords.ndim == 1:
        coords = coords.reshape(-1, 3)
    if coords.ndim != 2 or coords.shape[1] != 3:
        raise ValueError("rec_coords must have shape (n_rec, 3)")
    n_rec = int(coords.shape[0])
    radii = np.ascontiguousarray(rec_radii, dtype=np.float32).reshape(-1)
    vdw = np.ascontiguousarray(rec_vdw, dtype=np.float32).reshape(-1)
    rflags = np.ascontiguousarray(rec_flags, dtype=np.uint8).reshape(-1)
    if radii.size != n_rec or vdw.size != n_rec or rflags.size != n_rec:
        raise ValueError("rec array lengths mismatch")
    lradii = np.ascontiguousarray(lig_type_radii, dtype=np.float32).reshape(-1)
    lflags = np.ascontiguousarray(lig_type_flags, dtype=np.uint8).reshape(-1)
    if lradii.size == 0 or lradii.size != lflags.size:
        raise ValueError("lig_type palette empty or length mismatch")
    origin_a = np.asarray(origin, dtype=np.float64).reshape(3)
    dims_a = np.asarray(dims, dtype=np.uint32).reshape(3)
    flat_coords = np.ascontiguousarray(coords.reshape(-1))
    gp = _GridParams()
    gp.struct_size = ctypes.sizeof(_GridParams)
    gp.abi_version = ABI_VERSION
    gp.rec_coords = _ptr(flat_coords, ctypes.c_float)
    gp.rec_radii = _ptr(radii, ctypes.c_float)
    gp.rec_vdw = _ptr(vdw, ctypes.c_float)
    gp.rec_flags = _ptr(rflags, ctypes.c_uint8)
    gp.n_rec = n_rec
    for i in range(3):
        gp.origin[i] = float(origin_a[i])
        gp.dims[i] = int(dims_a[i])
    gp.spacing = float(spacing)
    gp.r_on = float(r_on)
    gp.r_cut = float(r_cut)
    gp.w_g1 = float(w_g1)
    gp.w_g2 = float(w_g2)
    gp.w_rep = float(w_rep)
    gp.w_hyd = float(w_hyd)
    gp.w_hb = float(w_hb)
    gp.soft_rep_scale = float(soft_rep_scale)
    gp.core_vdw_ratio = float(core_vdw_ratio)
    gp.w_core = float(w_core)
    gp.lig_type_radii = _ptr(lradii, ctypes.c_float)
    gp.lig_type_flags = _ptr(lflags, ctypes.c_uint8)
    gp.n_lt = int(lradii.size)
    grid_ptr = ctypes.c_void_p(0)
    grid_bytes = ctypes.c_uint64(0)
    build_ms = ctypes.c_float(0.0)
    err = ctypes.create_string_buffer(256)
    status = loaded.lib.bg_hip_grid_build(
        ctypes.byref(gp), ctypes.byref(grid_ptr), ctypes.byref(grid_bytes),
        ctypes.byref(build_ms), err, len(err),
    )
    _check_status(int(status), _err_text(err), "bg_hip_grid_build")
    ptr = int(grid_ptr.value or 0)
    if not ptr:
        raise RuntimeError("bg_hip_grid_build returned null grid handle")
    dims_c = (ctypes.c_uint32 * 3)()
    origin_c = (ctypes.c_double * 3)()
    sp_c = ctypes.c_double(0.0)
    nlt_c = ctypes.c_uint32(0)
    nrec_c = ctypes.c_uint32(0)
    npauli_c = ctypes.c_uint32(0)
    gb_c = ctypes.c_uint64(0)
    mstatus = loaded.lib.bg_hip_grid_get_metadata(
        ctypes.c_void_p(ptr), dims_c, origin_c, ctypes.byref(sp_c),
        ctypes.byref(nlt_c), ctypes.byref(nrec_c), ctypes.byref(npauli_c), ctypes.byref(gb_c),
    )
    _check_status(int(mstatus), "", "bg_hip_grid_get_metadata")
    meta = {
        "dims": [int(dims_c[i]) for i in range(3)],
        "origin": [float(origin_c[i]) for i in range(3)],
        "spacing": float(sp_c.value),
        "n_lt": int(nlt_c.value),
        "n_rec": int(nrec_c.value),
        "n_pauli_atoms": int(npauli_c.value),
        "grid_bytes": int(gb_c.value),
        "build_ms": float(build_ms.value),
        "palette_radii": lradii.copy(),
        "palette_flags": lflags.copy(),
        "key": key,
    }
    return HipReceptorGridSession(loaded, ptr, meta)


def _grid_geometry(box_center: Sequence[float], box_half: Sequence[float],
                   spacing: float, margin: float) -> tuple[list[float], list[int]]:
    if not (spacing > 0.05 and spacing <= 2.0):
        raise ValueError("grid_spacing must be in (0.05, 2.0]")
    if margin < 0.0:
        raise ValueError("grid_margin must be non-negative")
    origin = []
    dims = []
    for axis in range(3):
        half = float(box_half[axis]) + float(margin)
        lo = float(box_center[axis]) - half
        span = 2.0 * half
        n = int(math.ceil(span / float(spacing))) + 1
        if n < 2:
            n = 2
        if n > GRID_MAX_DIMS:
            raise ValueError(f"grid dim {n} exceeds max {GRID_MAX_DIMS}")
        origin.append(lo)
        dims.append(n)
    return origin, dims


def _config_hex(config: Any) -> dict[str, float]:
    vals = {
        "r_on": float(config.r_on), "r_cut": float(config.r_cut),
        "w_g1": float(config.w_g1), "w_g2": float(config.w_g2),
        "w_rep": float(config.w_rep), "w_hyd": float(config.w_hyd),
        "w_hb": float(config.w_hb), "w_elec": float(config.w_elec),
        "w_box": float(config.w_box),
        "soft_rep_scale": float(config.soft_rep_scale),
        "core_vdw_ratio": float(config.core_vdw_ratio),
        "w_core": float(config.w_core),
    }
    if abs(vals["w_elec"]) > 0.0:
        raise ValueError("hip_ils GPU grid supports scorer_v2 w_elec == 0 (V2-Base-ND)")
    if abs(vals["w_box"] - BOX_WALL_WEIGHT) > 1.0e-12:
        raise ValueError("hip_ils GPU search currently supports scorer_v2 w_box == 1.0 only")
    if str(getattr(config, "hbond_mode", "nondirectional")) != "nondirectional":
        raise ValueError("hip_ils GPU grid supports hbond_mode='nondirectional' only")
    return vals


def _grid_session_for_prepared(
    prepared: "_PreparedBatch",
    spacing: float,
    margin: float,
    *,
    use_cache: bool = True,
) -> tuple[HipReceptorGridSession, bool]:
    key = prepared.grid_cache_key(spacing, margin)
    if use_cache:
        cached = _GRID_CACHE.get(key)
        if cached is not None:
            same_palette = (
                cached.palette_radii.shape == prepared.palette_radii.shape
                and cached.palette_flags.shape == prepared.palette_flags.shape
                and np.array_equal(cached.palette_radii, prepared.palette_radii)
                and np.array_equal(cached.palette_flags, prepared.palette_flags)
            )
            if same_palette:
                _GRID_CACHE.move_to_end(key)
                return cached, True
        for old_key in list(_GRID_CACHE.keys()):
            if len(_GRID_CACHE) >= 4:
                try:
                    _GRID_CACHE.pop(old_key).close()
                except Exception:
                    _GRID_CACHE.pop(old_key, None)
            else:
                break
    origin, dims = _grid_geometry(prepared.box_center[0], prepared.box_half[0], spacing, margin)
    cfg = prepared.config_values
    grid = build_hip_grid_session_raw(
        rec_coords=prepared.rec_coords,
        rec_radii=prepared.rec_radii,
        rec_vdw=prepared.rec_vdw,
        rec_flags=prepared.rec_flags,
        lig_type_radii=prepared.palette_radii,
        lig_type_flags=prepared.palette_flags,
        origin=origin,
        dims=dims,
        spacing=spacing,
        r_on=cfg["r_on"],
        r_cut=cfg["r_cut"],
        w_g1=cfg["w_g1"],
        w_g2=cfg["w_g2"],
        w_rep=cfg["w_rep"],
        w_hyd=cfg["w_hyd"],
        w_hb=cfg["w_hb"],
        soft_rep_scale=cfg["soft_rep_scale"],
        core_vdw_ratio=cfg["core_vdw_ratio"],
        w_core=cfg["w_core"],
        key=key,
    )
    if use_cache:
        _GRID_CACHE[key] = grid
    return grid, False


_GRID_CACHE: "OrderedDict[bytes, HipReceptorGridSession]" = {}


def clear_grid_cache() -> None:
    """Release all cached GPU receptor grids (VRAM hygiene / cold benchmarks)."""
    for grid in list(_GRID_CACHE.values()):
        try:
            grid.close()
        except Exception:
            pass
    _GRID_CACHE.clear()


# ---------------------------------------------------------------------------
# Prepared ligand batch (flattened TorsionTree SoA + FastInternalTable)
# ---------------------------------------------------------------------------
def _import_native() -> Any:
    import betelgeuze_engine_v2_native as native
    return native


def _effective_exhaustiveness(requested: int, mc_steps: int, n_rot: int) -> int:
    if mc_steps == 0 and requested >= 12 and n_rot >= 6:
        return max(requested, 24)
    return requested


def _effective_mc_steps(mc_steps: int, n_rot: int, n_heavy: int) -> int:
    if mc_steps > 0:
        return mc_steps
    if n_rot <= 2:
        v = 160 + 25 * n_rot + 2 * n_heavy
        return max(160, min(320, v))
    if n_rot <= 5:
        v = 220 + 50 * n_rot + 3 * n_heavy
        return max(320, min(700, v))
    v = 300 + 85 * n_rot + 4 * n_heavy
    return max(800, min(1500, v))


def _parse_guided_seed_list(seeds: Any, label: str) -> list[list[float]]:
    if seeds is None:
        return []
    out: list[list[float]] = []
    for idx, raw in enumerate(list(seeds)):
        comps = list(raw)
        if len(comps) != 7:
            raise ValueError(f"{label}[{idx}] must contain exactly 7 numbers")
        vals = [float(x) for x in comps]
        if not all(math.isfinite(x) for x in vals):
            raise ValueError(f"{label}[{idx}] values must be finite")
        if any(abs(x) > 100000.0 for x in vals[:3]):
            raise ValueError(f"{label}[{idx}] translation must satisfy |t| <= 100000")
        q = vals[3:7]
        norm = math.sqrt(sum(x * x for x in q))
        if not math.isfinite(norm) or norm <= 1.0e-12:
            raise ValueError(f"{label}[{idx}] quaternion must have finite non-zero norm")
        qn = [x / norm for x in q]
        out.append(vals[:3] + qn)
    if len(out) > 64:
        raise ValueError(f"{label} length must be <= 64")
    return out


class _PreparedBatch:
    """Precomputed flattened batch arrays + per-ligand native references."""

    def __init__(self) -> None:
        self.cases: list[dict[str, Any]] = []
        self.arrays: dict[str, np.ndarray] = {}
        self.ligand_meta: list[dict[str, Any]] = []
        self.palette_radii = np.zeros(0, dtype=np.float32)
        self.palette_flags = np.zeros(0, dtype=np.uint8)
        self.rec_coords = np.zeros((0, 3), dtype=np.float32)
        self.rec_radii = np.zeros(0, dtype=np.float32)
        self.rec_vdw = np.zeros(0, dtype=np.float32)
        self.rec_flags = np.zeros(0, dtype=np.uint8)
        self.config_values: dict[str, float] = {}
        self.box_center = np.zeros((1, 3), dtype=np.float32)
        self.box_half = np.zeros((1, 3), dtype=np.float32)
        self.per_ligand_exhaustiveness = np.zeros(1, dtype=np.uint32)
        self.per_ligand_mc_steps = np.zeros(1, dtype=np.uint32)
        self.walker_ligand_id = np.zeros(1, dtype=np.uint32)
        self.walker_local_id = np.zeros(1, dtype=np.uint32)
        self.total_workgroups = 0
        self.master_seed = 7
        self.exhaustiveness_requested = 16
        self.mc_steps_requested = 0
        self.n_polish = 32
        self.candidate_n_polish = 64
        self.cluster_rmsd_milli = 1000
        self.mc_bfgs_iters = 30
        self.polish_bfgs_iters = 120
        self.thread_count = 4
        self.grid_spacing = 0.30
        self.grid_margin = 3.0
        self.grid_precision = "f32"
        self.local_archive_cap = MAX_LOCAL_ARCHIVE
        self.guided_seed_offsets = np.zeros(1, dtype=np.uint32)
        self.guided_seeds = np.zeros(0, dtype=np.float32)
        self.num_guided_seeds = 0
        self.metal_coordination = False
        self.keep_binding_waters = False
        self._native_trees: dict[int, Any] = {}
        self._grid_key_parts: bytes = b""

    @property
    def num_ligands(self) -> int:
        return len(self.ligand_meta)

    def grid_cache_key(self, spacing: float, margin: float) -> bytes:
        h = hashlib.sha256()
        h.update(self._grid_key_parts)
        h.update(np.ascontiguousarray(self.palette_radii, dtype="<f4").tobytes())
        h.update(np.ascontiguousarray(self.palette_flags, dtype="<u1").tobytes())
        h.update(struct.pack("<dd", float(spacing), float(margin)))
        h.update(json.dumps(self.config_values, sort_keys=True, allow_nan=False).encode("ascii"))
        h.update(repr(self.grid_precision).encode("ascii"))
        return h.digest()

    def native_tree(self, ligand_index: int) -> Any:
        tree = self._native_trees.get(ligand_index)
        if tree is None:
            native = _import_native()
            meta = self.ligand_meta[ligand_index]
            tree = native.NativeTorsionTree(
                meta["ref_coords"], meta["heavy_mask"], meta["bonds"], meta["rotatable_bonds"]
            )
            self._native_trees[ligand_index] = tree
        return tree


def _session_receptor_arrays(session: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, Any, Any, Any]:
    typing = session.typing
    rec_coords = np.ascontiguousarray(typing.rec_heavy_coords, dtype=np.float32)
    if rec_coords.ndim != 2 or rec_coords.shape[1] != 3:
        raise ValueError("scorer_v2_session.typing.rec_heavy_coords must be (n_rec, 3)")
    rec_radii = np.ascontiguousarray(typing.rec_heavy_radii, dtype=np.float32)
    rec_vdw = np.ascontiguousarray(typing.rec_heavy_vdw, dtype=np.float32)
    rec_flags = np.ascontiguousarray(_ligand_flags(typing), dtype=np.uint8)
    if rec_radii.size != rec_coords.shape[0] or rec_vdw.size != rec_coords.shape[0] or rec_flags.size != rec_coords.shape[0]:
        raise ValueError("receptor typing array lengths mismatch")
    return rec_coords, rec_radii, rec_vdw, rec_flags, typing.rec_heavy_hyd, typing.rec_heavy_donor, typing.rec_heavy_acceptor


def _same_receptor(a: Any, b: Any) -> bool:
    ta, tb = a.typing, b.typing
    if not np.array_equal(ta.rec_heavy_coords, tb.rec_heavy_coords):
        return False
    for name in ("rec_heavy_radii", "rec_heavy_vdw", "rec_heavy_hyd", "rec_heavy_donor", "rec_heavy_acceptor", "rec_heavy_metal"):
        if getattr(ta, name) != getattr(tb, name):
            return False
    if tuple(a.box_center) != tuple(b.box_center) or tuple(a.box_half) != tuple(b.box_half):
        return False
    ca, cb = _config_hex(a.config), _config_hex(b.config)
    return ca == cb


def prepare_hip_ils_batch(
    cases: Sequence[Mapping[str, Any]],
    *,
    master_seed: int = 7,
    exhaustiveness: int = 16,
    mc_steps: int = 0,
    n_polish: int = 32,
    cluster_rmsd: float = 1.0,
    thread_count: int = 4,
    mc_bfgs_iters: int = 30,
    polish_bfgs_iters: int = 120,
    guided_seeds: Any = None,
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
    flex_residues: Any = None,
    grid_spacing: float = 0.30,
    grid_margin: float = 3.0,
    grid_precision: str = "f32",
) -> _PreparedBatch:
    """Validate inputs and flatten the batch into the ADR v3 SoA layout."""
    if not cases:
        raise ValueError("cases must be non-empty")
    if len(cases) > MAX_BATCH_LIGANDS:
        raise ValueError(f"len(cases) cannot exceed {MAX_BATCH_LIGANDS}")
    if str(grid_precision).lower() not in {"f32", "fp32", "float32"}:
        raise ValueError("hip_ils GPU provider supports grid_precision='f32' only")
    if bool(metal_coordination) or bool(keep_binding_waters) or flex_residues is not None:
        unsupported = [
            name
            for name, flag in (
                ("metal_coordination", bool(metal_coordination)),
                ("keep_binding_waters", bool(keep_binding_waters)),
                ("flex_residues", flex_residues is not None),
            )
            if flag
        ]
        raise ValueError(
            "hip_ils_unsupported_physics: GPU-resident HIP ILS kernels do not "
            f"yet implement {', '.join(unsupported)}; fail-closed (no silent "
            "ignore and no CPU fallback)"
        )
    requested_e = int(exhaustiveness)
    if requested_e < 1 or requested_e > MAX_WALKERS_PER_LIGAND:
        raise ValueError(f"exhaustiveness must be in [1, {MAX_WALKERS_PER_LIGAND}]")
    requested_mc = int(mc_steps)
    if requested_mc < 0:
        raise ValueError("mc_steps must be >= 0")
    polish_n = int(n_polish)
    if polish_n < 1 or polish_n > MAX_N_POLISH:
        raise ValueError(f"n_polish must be in [1, {MAX_N_POLISH}]")
    polish_bfgs = int(polish_bfgs_iters)
    mc_iters = int(mc_bfgs_iters)
    if mc_iters < 1 or polish_bfgs < 1:
        raise ValueError("BFGS iteration limits must be positive")
    if not math.isfinite(float(cluster_rmsd)) or float(cluster_rmsd) < 0.0:
        raise ValueError("cluster_rmsd must be finite and non-negative")
    cluster_milli = int(round(float(cluster_rmsd) * 1000.0))
    if cluster_milli < 0 or cluster_milli > 0xFFFFFFFF:
        raise ValueError("cluster_rmsd out of range")
    if not math.isfinite(float(grid_spacing)) or not math.isfinite(float(grid_margin)):
        raise ValueError("grid_spacing/grid_margin must be finite")
    seed_u64 = int(master_seed) & 0xFFFFFFFFFFFFFFFF

    first_session = cases[0]["scorer_v2_session"]
    if first_session is None or not hasattr(first_session, "typing") or not hasattr(first_session, "_native"):
        raise ValueError("scorer_v2_session is required and must expose typing/_native")
    cfg_vals = _config_hex(first_session.config)
    _, _ = _grid_geometry(first_session.box_center, first_session.box_half, grid_spacing, grid_margin)
    rec_coords, rec_radii, rec_vdw, rec_flags, _, _, _ = _session_receptor_arrays(first_session)

    pb = _PreparedBatch()
    pb.master_seed = seed_u64
    pb.exhaustiveness_requested = requested_e
    pb.mc_steps_requested = requested_mc
    pb.n_polish = polish_n
    pb.candidate_n_polish = min(MAX_N_POLISH, max(polish_n, min(64, 2 * polish_n)))
    pb.cluster_rmsd_milli = cluster_milli
    pb.mc_bfgs_iters = mc_iters
    pb.polish_bfgs_iters = polish_bfgs
    pb.thread_count = int(thread_count)
    pb.grid_spacing = float(grid_spacing)
    pb.grid_margin = float(grid_margin)
    pb.grid_precision = "f32"
    pb.metal_coordination = bool(metal_coordination)
    pb.keep_binding_waters = bool(keep_binding_waters)
    pb.config_values = cfg_vals
    pb.rec_coords = rec_coords
    pb.rec_radii = rec_radii
    pb.rec_vdw = rec_vdw
    pb.rec_flags = rec_flags
    pb.cases = [dict(c) for c in cases]

    # receptor fingerprint bytes for grid cache key
    kh = hashlib.sha256()
    kh.update(np.ascontiguousarray(rec_coords, dtype="<f4").tobytes())
    kh.update(np.ascontiguousarray(rec_radii, dtype="<f4").tobytes())
    kh.update(np.ascontiguousarray(rec_vdw, dtype="<f4").tobytes())
    kh.update(np.ascontiguousarray(rec_flags, dtype="<u1").tobytes())
    kh.update(np.asarray(first_session.box_center, dtype="<f8").tobytes())
    kh.update(np.asarray(first_session.box_half, dtype="<f8").tobytes())
    kh.update(json.dumps(cfg_vals, sort_keys=True).encode("ascii"))
    pb._grid_key_parts = kh.digest()

    ligand_offsets = [0]
    heavy_offsets = [0]
    node_offsets = [0]
    internal_pair_offsets = [0]
    pair14_offsets = [0]
    heavy_coords_init_chunks: list[np.ndarray] = []
    heavy_mask_chunks: list[np.ndarray] = []
    lig_vdw_chunks: list[np.ndarray] = []
    lig_type_chunks: list[np.ndarray] = []
    node_parent: list[int] = []
    node_axis_a: list[int] = []
    node_axis_b: list[int] = []
    node_atom_offsets: list[int] = [0]
    node_atom_indices: list[int] = []
    node_dfs_order: list[int] = []
    atom_to_node: list[int] = []
    num_rot_list: list[int] = []
    ip_i: list[int] = []
    ip_j: list[int] = []
    ip_base: list[int] = []
    table_e_chunks: list[np.ndarray] = []
    table_de_chunks: list[np.ndarray] = []
    p14_i: list[int] = []
    p14_j: list[int] = []
    p14_rc: list[float] = []
    union_radii: list[float] = []
    union_flags: list[int] = []
    union_map: dict[tuple[Any, ...], int] = {}
    box_center_rows: list[list[float]] = []
    box_half_rows: list[list[float]] = []
    per_e: list[int] = []
    per_mc: list[int] = []
    n_bins_global: int | None = None
    inv_dr_global: np.float32 | None = None
    r_cut_sq_global: np.float32 | None = None
    total_node_atoms = 0
    total_table_entries = 0

    # Normalize guided seeds input (single ligand: [seed,...]; multi: per-ligand lists)
    if guided_seeds is None:
        per_lig_guided: list[list[list[float]]] = [[] for _ in cases]
    elif len(cases) == 1:
        per_lig_guided = [_parse_guided_seed_list(guided_seeds, "guided_seeds")]
    else:
        raw = list(guided_seeds)
        if len(raw) != len(cases):
            raise ValueError("batch guided_seeds must be a per-ligand sequence (len == num_ligands)")
        per_lig_guided = []
        for li, item in enumerate(raw):
            per_lig_guided.append(_parse_guided_seed_list(item, f"guided_seeds[{li}]"))

    for li, case in enumerate(cases):
        session = case["scorer_v2_session"]
        if session is None or not hasattr(session, "typing") or not hasattr(session, "_native"):
            raise ValueError(f"cases[{li}].scorer_v2_session is required")
        if li > 0 and not _same_receptor(first_session, session):
            raise ValueError("hip_ils batch requires identical receptor/box/scorer config for all ligands")
        typing = session.typing
        ref_coords = np.ascontiguousarray(case["ref_coords"], dtype=np.float64)
        if ref_coords.ndim != 2 or ref_coords.shape[1] != 3:
            raise ValueError(f"cases[{li}].ref_coords must have shape (n_atoms, 3)")
        n_atoms = int(ref_coords.shape[0])
        if n_atoms > MAX_ATOMS:
            raise ValueError(f"ligand {li} exceeds max atoms {MAX_ATOMS}")
        if int(typing.n_lig_total) != n_atoms:
            raise ValueError(f"cases[{li}] ref_coords n_atoms != typing.n_lig_total")
        heavy_mask_list = [bool(x) for x in case["heavy_mask"]]
        if len(heavy_mask_list) != n_atoms:
            raise ValueError(f"cases[{li}].heavy_mask length mismatch")
        tree = _build_torsion_tree(
            ref_coords, heavy_mask_list, case["bonds"], case["rotatable_bonds"]
        )
        if list(tree["heavy_indices"]) != list(int(x) for x in typing.lig_heavy_indices):
            raise ValueError(f"cases[{li}] heavy_mask/tree heavy indices do not match typing.lig_heavy_indices")
        n_rot = int(tree["n_rot"])
        if n_rot > MAX_ROTORS:
            raise ValueError(f"ligand {li} n_rot={n_rot} exceeds max {MAX_ROTORS}")
        n_heavy = len(tree["heavy_indices"])
        pal_n, type_ids = _ligand_type_palette(typing, 0, union_map, union_radii, union_flags)
        if len(type_ids) != n_heavy:
            raise ValueError(f"cases[{li}] lig type palette count mismatch")
        if len(union_radii) > 256:
            raise ValueError("batch ligand type palette exceeds 256")

        atom_base = ligand_offsets[-1]
        tree_nodes = tree["nodes"]
        node_base = node_offsets[-1]
        n_nodes = len(tree_nodes)
        if n_nodes != n_rot + 1:
            raise ValueError("internal tree node count mismatch")
        local_atom_to_node = [0xFFFFFFFF] * n_atoms
        for u, node in enumerate(tree_nodes):
            gnode = node_base + u
            parent = node["parent"]
            node_parent.append(0xFFFFFFFF if parent is None else node_base + int(parent))
            if u == 0:
                node_axis_a.append(atom_base)
                node_axis_b.append(atom_base)
            else:
                node_axis_a.append(atom_base + int(node["axis_a"]))
                node_axis_b.append(atom_base + int(node["axis_b"]))
            node_dfs_order.append(gnode)
            for atom_local in node["own_atoms"]:
                ga = atom_base + int(atom_local)
                node_atom_indices.append(ga)
                if local_atom_to_node[int(atom_local)] != 0xFFFFFFFF:
                    raise ValueError(f"cases[{li}] atom assigned to multiple torsion nodes")
                local_atom_to_node[int(atom_local)] = gnode
            node_atom_offsets.append(node_atom_offsets[-1] + len(node["own_atoms"]))
        if any(v == 0xFFFFFFFF for v in local_atom_to_node):
            raise ValueError(f"cases[{li}] atoms missing from torsion node cover")
        atom_to_node.extend(local_atom_to_node)
        node_offsets.append(node_base + n_nodes)
        total_node_atoms = node_atom_offsets[-1]
        num_rot_list.append(n_rot)

        # Flattened ligand arrays
        hc = np.ascontiguousarray(ref_coords.astype(np.float32).reshape(-1), dtype=np.float32)
        heavy_coords_init_chunks.append(hc)
        hm = np.ascontiguousarray(np.asarray(heavy_mask_list, dtype=np.uint8))
        heavy_mask_chunks.append(hm)
        vdw_arr = np.ascontiguousarray(np.asarray(typing.lig_heavy_vdw, dtype=np.float32))
        lig_vdw_chunks.append(vdw_arr)
        lig_type_chunks.append(np.ascontiguousarray(np.asarray(type_ids, dtype=np.uint16)))
        heavy_offsets.append(heavy_offsets[-1] + n_heavy)
        ligand_offsets.append(atom_base + n_atoms)

        # Internal pairs + FastInternalTable
        fit = _build_fast_internal_table(typing, session.config)
        n_bins = int(fit["n_bins"])
        if n_bins_global is None:
            n_bins_global = n_bins
            inv_dr_global = np.float32(fit["inv_dr"])
            r_cut_sq_global = np.float32(fit["r_cut_sq"])
        elif n_bins != n_bins_global:
            raise ValueError("inconsistent internal table n_bins across ligands")
        te = np.ascontiguousarray(fit["table_e"], dtype=np.float32)
        tde = np.ascontiguousarray(fit["table_de"], dtype=np.float32)
        table_e_chunks.append(te)
        table_de_chunks.append(tde)
        for li_atom, lk_atom, local_base in fit["pairs"]:
            ip_i.append(atom_base + int(li_atom))
            ip_j.append(atom_base + int(lk_atom))
            ip_base.append(total_table_entries + int(local_base))
        internal_pair_offsets.append(internal_pair_offsets[-1] + len(fit["pairs"]))
        total_table_entries += int(te.size)

        # Pair14 pure-repulsive heavy-only guards
        n14 = 0
        for pair in typing.internal_rep_only_pairs:
            a, b, r_core = int(pair[0]), int(pair[1]), float(pair[2])
            if heavy_mask_list[a] and heavy_mask_list[b]:
                p14_i.append(atom_base + a)
                p14_j.append(atom_base + b)
                p14_rc.append(float(np.float32(r_core)))
                n14 += 1
        pair14_offsets.append(pair14_offsets[-1] + n14)

        eff_e = _effective_exhaustiveness(requested_e, requested_mc, n_rot)
        eff_mc = _effective_mc_steps(requested_mc, n_rot, n_heavy)
        per_e.append(eff_e)
        per_mc.append(eff_mc)
        bc = list(session.box_center)
        bh = list(session.box_half)
        box_center_rows.append([float(bc[0]), float(bc[1]), float(bc[2])])
        box_half_rows.append([float(bh[0]), float(bh[1]), float(bh[2])])

        pb.ligand_meta.append({
            "index": li,
            "case_id": case.get("case_id", f"ligand_{li}"),
            "n_atoms": n_atoms,
            "n_heavy": n_heavy,
            "n_nodes": n_nodes,
            "n_rot": n_rot,
            "n_rot_requested": int(case.get("n_rot", n_rot)),
            "atom_base": atom_base,
            "node_base": node_base,
            "heavy_base": heavy_offsets[-2],
            "session": session,
            "ref_coords": ref_coords,
            "heavy_mask": heavy_mask_list,
            "bonds": [tuple(int(x) for x in b) for b in case["bonds"]],
            "rotatable_bonds": [tuple(int(x) for x in b) for b in case["rotatable_bonds"]],
            "effective_exhaustiveness": eff_e,
            "effective_mc_steps": eff_mc,
            "guided_seeds": per_lig_guided[li],
            "n_guided": len(per_lig_guided[li]),
        })

    # Build walker scheduling arrays (grouped by ligand; deterministic local ids)
    walker_l: list[int] = []
    walker_w: list[int] = []
    for li in range(len(cases)):
        e_l = per_e[li]
        for w in range(e_l):
            walker_l.append(li)
            walker_w.append(w)
    if not (1 <= len(walker_l) <= MAX_BATCH_WORKGROUPS * 16):
        raise ValueError("total workgroups out of supported range")
    # Guided seeds flatten (offsets per ligand)
    guided_offsets = [0]
    guided_seed_rows: list[list[float]] = []
    for li in range(len(cases)):
        for seed in per_lig_guided[li]:
            guided_seed_rows.append(seed)
            guided_offsets.append(len(guided_seed_rows))

    def _to_np(chunks: list[np.ndarray], dtype: Any) -> np.ndarray:
        if not chunks:
            return np.zeros(1, dtype=dtype)
        return np.ascontiguousarray(np.concatenate([np.asarray(c, dtype=dtype).reshape(-1) for c in chunks]))

    def _list_np(vals: list[int], dtype: Any) -> np.ndarray:
        return np.asarray(vals if vals else [0], dtype=dtype)

    arrays: dict[str, np.ndarray] = {
        "ligand_offsets": np.asarray(ligand_offsets, dtype=np.uint32),
        "heavy_offsets": np.asarray(heavy_offsets, dtype=np.uint32),
        "node_offsets": np.asarray(node_offsets, dtype=np.uint32),
        "internal_pair_offsets": np.asarray(internal_pair_offsets, dtype=np.uint32),
        "pair_14_offsets": np.asarray(pair14_offsets, dtype=np.uint32),
        "heavy_coords_init": _to_np(heavy_coords_init_chunks, np.float32),
        "heavy_mask": _to_np(heavy_mask_chunks, np.uint8),
        "lig_heavy_vdw": _to_np(lig_vdw_chunks, np.float32),
        "lig_type_of_heavy": _to_np(lig_type_chunks, np.uint16),
        "node_parent": _list_np(node_parent, np.uint32),
        "node_axis_atom_a": _list_np(node_axis_a, np.uint32),
        "node_axis_atom_b": _list_np(node_axis_b, np.uint32),
        "node_atom_offsets": np.asarray(node_atom_offsets, dtype=np.uint32),
        "node_atom_indices": _list_np(node_atom_indices, np.uint32),
        "node_dfs_order": _list_np(node_dfs_order, np.uint32),
        "atom_to_node": _list_np(atom_to_node, np.uint32),
        "num_rotatable_bonds": np.asarray(num_rot_list, dtype=np.uint32),
        "internal_pair_i": _list_np(ip_i, np.uint32),
        "internal_pair_j": _list_np(ip_j, np.uint32),
        "internal_pair_table_base": _list_np(ip_base, np.uint32),
        "internal_table_e": _to_np(table_e_chunks, np.float32),
        "internal_table_de_dr": _to_np(table_de_chunks, np.float32),
        "pair_14_i": _list_np(p14_i, np.uint32),
        "pair_14_j": _list_np(p14_j, np.uint32),
        "pair_14_r_core": _to_np([np.asarray(p14_rc, dtype=np.float32)], np.float32),
        "per_ligand_exhaustiveness": np.asarray(per_e, dtype=np.uint32),
        "per_ligand_mc_steps": np.asarray(per_mc, dtype=np.uint32),
        "walker_ligand_id": np.asarray(walker_l, dtype=np.uint32),
        "walker_local_id": np.asarray(walker_w, dtype=np.uint32),
        "box_center": np.asarray(box_center_rows, dtype=np.float32).reshape(-1),
        "box_half": np.asarray(box_half_rows, dtype=np.float32).reshape(-1),
        "guided_seed_offsets": np.asarray(guided_offsets, dtype=np.uint32),
        "guided_seeds": _to_np([np.asarray(guided_seed_rows, dtype=np.float32).reshape(-1)], np.float32) if guided_seed_rows else np.zeros(1, dtype=np.float32),
    }
    # Keep dummy length-1 arrays for empty pair/table lists; total fields are authoritative.
    if not ip_i:
        arrays["internal_pair_i"] = np.zeros(1, dtype=np.uint32)
        arrays["internal_pair_j"] = np.zeros(1, dtype=np.uint32)
        arrays["internal_pair_table_base"] = np.zeros(1, dtype=np.uint32)
        arrays["internal_table_e"] = np.zeros(1, dtype=np.float32)
        arrays["internal_table_de_dr"] = np.zeros(1, dtype=np.float32)
    if not p14_i:
        arrays["pair_14_i"] = np.zeros(1, dtype=np.uint32)
        arrays["pair_14_j"] = np.zeros(1, dtype=np.uint32)
        arrays["pair_14_r_core"] = np.zeros(1, dtype=np.float32)
    if not node_atom_indices:
        arrays["node_atom_indices"] = np.zeros(1, dtype=np.uint32)
    if not node_parent:
        arrays["node_parent"] = np.zeros(1, dtype=np.uint32)
        arrays["node_axis_atom_a"] = np.zeros(1, dtype=np.uint32)
        arrays["node_axis_atom_b"] = np.zeros(1, dtype=np.uint32)
        arrays["node_dfs_order"] = np.zeros(1, dtype=np.uint32)
    if not atom_to_node:
        arrays["atom_to_node"] = np.zeros(1, dtype=np.uint32)
    pb.arrays = arrays
    pb.palette_radii = np.ascontiguousarray(np.asarray(union_radii, dtype=np.float32))
    pb.palette_flags = np.ascontiguousarray(np.asarray(union_flags, dtype=np.uint8))
    pb.box_center = np.asarray(box_center_rows, dtype=np.float32)
    pb.box_half = np.asarray(box_half_rows, dtype=np.float32)
    pb.per_ligand_exhaustiveness = arrays["per_ligand_exhaustiveness"]
    pb.per_ligand_mc_steps = arrays["per_ligand_mc_steps"]
    pb.walker_ligand_id = arrays["walker_ligand_id"]
    pb.walker_local_id = arrays["walker_local_id"]
    pb.total_workgroups = len(walker_l)
    pb.guided_seed_offsets = arrays["guided_seed_offsets"]
    pb.guided_seeds = arrays["guided_seeds"]
    pb.num_guided_seeds = len(guided_seed_rows)
    pb._counts = {
        "total_atoms": int(ligand_offsets[-1]),
        "total_heavy_atoms": int(heavy_offsets[-1]),
        "total_nodes": int(node_offsets[-1]),
        "total_internal_pairs": len(ip_i),
        "total_internal_table_entries": int(total_table_entries),
        "internal_table_n_bins": int(n_bins_global or 0),
        "internal_table_inv_dr": float(inv_dr_global or np.float32(1.0 / INT_TABLE_DR)),
        "internal_table_r_cut_sq": float(r_cut_sq_global or np.float32(64.0)),
        "total_pair_14": len(p14_i),
        "total_node_atom_entries": int(total_node_atoms),
    }
    if pb._counts["internal_table_n_bins"] <= 0:
        raise ValueError("internal pair table has zero bins")
    return pb


def _make_ligand_soa(pb: _PreparedBatch) -> _LigandSoa:
    a = pb.arrays
    lg = _LigandSoa()
    lg.struct_size = ctypes.sizeof(_LigandSoa)
    lg.abi_version = ABI_VERSION
    lg.num_ligands = pb.num_ligands
    c = pb._counts
    lg.total_atoms = c["total_atoms"]
    lg.total_heavy_atoms = c["total_heavy_atoms"]
    lg.total_nodes = c["total_nodes"]
    lg.total_internal_pairs = c["total_internal_pairs"]
    lg.total_internal_table_entries = c["total_internal_table_entries"]
    lg.internal_table_n_bins = c["internal_table_n_bins"]
    lg.internal_table_inv_dr = c["internal_table_inv_dr"]
    lg.internal_table_r_cut_sq = c["internal_table_r_cut_sq"]
    lg.total_pair_14 = c["total_pair_14"]
    lg.ligand_offsets = _ptr(a["ligand_offsets"], ctypes.c_uint32)
    lg.heavy_offsets = _ptr(a["heavy_offsets"], ctypes.c_uint32)
    lg.node_offsets = _ptr(a["node_offsets"], ctypes.c_uint32)
    lg.internal_pair_offsets = _ptr(a["internal_pair_offsets"], ctypes.c_uint32)
    lg.pair_14_offsets = _ptr(a["pair_14_offsets"], ctypes.c_uint32)
    lg.heavy_coords_init = _ptr(a["heavy_coords_init"], ctypes.c_float)
    lg.heavy_mask = _ptr(a["heavy_mask"], ctypes.c_uint8)
    lg.lig_heavy_vdw = _ptr(a["lig_heavy_vdw"], ctypes.c_float)
    lg.lig_type_of_heavy = _ptr(a["lig_type_of_heavy"], ctypes.c_uint16)
    lg.node_parent = _ptr(a["node_parent"], ctypes.c_uint32)
    lg.node_axis_atom_a = _ptr(a["node_axis_atom_a"], ctypes.c_uint32)
    lg.node_axis_atom_b = _ptr(a["node_axis_atom_b"], ctypes.c_uint32)
    lg.node_atom_offsets = _ptr(a["node_atom_offsets"], ctypes.c_uint32)
    lg.node_atom_indices = _ptr(a["node_atom_indices"], ctypes.c_uint32)
    lg.node_dfs_order = _ptr(a["node_dfs_order"], ctypes.c_uint32)
    lg.atom_to_node = _ptr(a["atom_to_node"], ctypes.c_uint32)
    lg.num_rotatable_bonds = _ptr(a["num_rotatable_bonds"], ctypes.c_uint32)
    lg.internal_pair_i = _ptr(a["internal_pair_i"], ctypes.c_uint32)
    lg.internal_pair_j = _ptr(a["internal_pair_j"], ctypes.c_uint32)
    lg.internal_pair_table_base = _ptr(a["internal_pair_table_base"], ctypes.c_uint32)
    lg.internal_table_e = _ptr(a["internal_table_e"], ctypes.c_float)
    lg.internal_table_de_dr = _ptr(a["internal_table_de_dr"], ctypes.c_float)
    lg.pair_14_i = _ptr(a["pair_14_i"], ctypes.c_uint32)
    lg.pair_14_j = _ptr(a["pair_14_j"], ctypes.c_uint32)
    lg.pair_14_r_core = _ptr(a["pair_14_r_core"], ctypes.c_float)
    return lg


def _make_batch_params(pb: _PreparedBatch, grid: HipReceptorGridSession, lig_soa: _LigandSoa) -> _BatchParams:
    a = pb.arrays
    p = _BatchParams()
    p.struct_size = ctypes.sizeof(_BatchParams)
    p.abi_version = ABI_VERSION
    p.grid = ctypes.c_void_p(grid.ptr)
    p.ligand = ctypes.pointer(lig_soa)
    p.box_center = _ptr(a["box_center"], ctypes.c_float)
    p.box_half = _ptr(a["box_half"], ctypes.c_float)
    p.master_seed = pb.master_seed
    p.total_workgroups = pb.total_workgroups
    p.per_ligand_exhaustiveness = _ptr(a["per_ligand_exhaustiveness"], ctypes.c_uint32)
    p.per_ligand_mc_steps = _ptr(a["per_ligand_mc_steps"], ctypes.c_uint32)
    p.walker_ligand_id = _ptr(a["walker_ligand_id"], ctypes.c_uint32)
    p.walker_local_id = _ptr(a["walker_local_id"], ctypes.c_uint32)
    p.mc_bfgs_iters = pb.mc_bfgs_iters
    p.n_polish = pb.candidate_n_polish
    p.cluster_rmsd_milli = pb.cluster_rmsd_milli
    p.local_archive_cap = pb.local_archive_cap
    if pb.num_guided_seeds > 0:
        p.guided_seeds = _ptr(a["guided_seeds"], ctypes.c_float)
        p.guided_seed_offsets = _ptr(a["guided_seed_offsets"], ctypes.c_uint32)
        p.num_guided_seeds = pb.num_guided_seeds
    else:
        p.guided_seeds = ctypes.POINTER(ctypes.c_float)()
        p.guided_seed_offsets = ctypes.POINTER(ctypes.c_uint32)()
        p.num_guided_seeds = 0
    return p


def _get_last_schedule_stats(lib: ctypes.CDLL) -> dict[str, Any]:
    if not hasattr(lib, "bg_hip_ils_get_last_schedule_stats"):
        return {"pack_factor": 1, "packed_blocks": 0, "single_blocks": 0, "launch_blocks": 0}
    fn = lib.bg_hip_ils_get_last_schedule_stats
    fn.argtypes = [ctypes.POINTER(ctypes.c_uint32)] * 4
    fn.restype = None
    pf = ctypes.c_uint32(1)
    pb = ctypes.c_uint32(0)
    sb = ctypes.c_uint32(0)
    lb = ctypes.c_uint32(0)
    fn(ctypes.byref(pf), ctypes.byref(pb), ctypes.byref(sb), ctypes.byref(lb))
    return {"pack_factor": int(pf.value), "packed_blocks": int(pb.value),
            "single_blocks": int(sb.value), "launch_blocks": int(lb.value)}


def _get_last_stats(lib: ctypes.CDLL) -> dict[str, Any]:
    total_evals = ctypes.c_uint64(0)
    h2d = ctypes.c_double(0.0)
    search = ctypes.c_double(0.0)
    merge = ctypes.c_double(0.0)
    d2h = ctypes.c_double(0.0)
    host = ctypes.c_double(0.0)
    launches = ctypes.c_uint32(0)
    twg = ctypes.c_uint32(0)
    lib.bg_hip_ils_get_last_stats(
        ctypes.byref(total_evals), ctypes.byref(h2d), ctypes.byref(search),
        ctypes.byref(merge), ctypes.byref(d2h), ctypes.byref(host),
        ctypes.byref(launches), ctypes.byref(twg),
    )
    return {
        "total_mc_evals": int(total_evals.value),
        "h2d_ms": float(h2d.value),
        "search_kernel_ms": float(search.value),
        "merge_ms": float(merge.value),
        "d2h_ms": float(d2h.value),
        "host_compaction_ms": float(host.value),
        "launch_count": int(launches.value),
        "total_workgroups": int(twg.value),
    }


def _extract_result(raw_ptr: Any, num_ligands: int) -> dict[str, Any]:
    res = ctypes.cast(raw_ptr, ctypes.POINTER(_BatchResult)).contents
    if res.num_ligands != num_ligands:
        raise RuntimeError("native result num_ligands mismatch")
    nb = int(res.num_basins_total)
    lig_offsets = np.ctypeslib.as_array(res.ligand_basin_offsets, shape=(num_ligands + 1,)).astype(np.uint32).copy()
    atom_offsets = np.ctypeslib.as_array(res.basin_atom_offsets, shape=(nb + 1,)).astype(np.uint32).copy()
    tors_offsets = np.ctypeslib.as_array(res.basin_torsion_offsets, shape=(nb + 1,)).astype(np.uint32).copy()
    total_atoms = int(atom_offsets[-1])
    total_tors = int(tors_offsets[-1])
    coords = np.ctypeslib.as_array(res.basin_coords, shape=(max(1, total_atoms * 3),)).astype(np.float64).copy()
    trans = np.ctypeslib.as_array(res.basin_translation, shape=(max(1, nb * 3),)).astype(np.float64).copy()
    quat = np.ctypeslib.as_array(res.basin_quaternion, shape=(max(1, nb * 4),)).astype(np.float64).copy()
    tors = np.ctypeslib.as_array(res.basin_torsions, shape=(max(1, total_tors),)).astype(np.float64).copy()
    energi = np.ctypeslib.as_array(res.basin_grid_energy, shape=(max(1, nb),)).astype(np.float64).copy()
    worker = np.ctypeslib.as_array(res.basin_worker_id, shape=(max(1, nb),)).astype(np.uint32).copy()
    step = np.ctypeslib.as_array(res.basin_step_id, shape=(max(1, nb),)).astype(np.uint32).copy()
    return {
        "num_ligands": num_ligands,
        "num_basins_total": nb,
        "ligand_basin_offsets": lig_offsets,
        "basin_atom_offsets": atom_offsets,
        "basin_torsion_offsets": tors_offsets,
        "basin_coords": coords[: total_atoms * 3].reshape(total_atoms, 3),
        "basin_translation": trans[: nb * 3].reshape(nb, 3),
        "basin_quaternion": quat[: nb * 4].reshape(nb, 4),
        "basin_torsions": tors[:total_tors],
        "basin_grid_energy": energi[:nb],
        "basin_worker_id": worker[:nb],
        "basin_step_id": step[:nb],
        "kernel_ms": float(res.kernel_ms),
    }


def invoke_search_abi_for_test(
    pb: _PreparedBatch,
    grid: HipReceptorGridSession,
    *,
    single_wrapper: bool = False,
) -> dict[str, Any]:
    """Raw C ABI search invocation (no CPU polish) for parity/equivalence tests."""
    loaded, _ = _require_library()
    lig_soa = _make_ligand_soa(pb)
    params = _make_batch_params(pb, grid, lig_soa)
    out_ptr = ctypes.c_void_p(0)
    err = ctypes.create_string_buffer(256)
    t0 = time.perf_counter()
    if single_wrapper:
        status = loaded.lib.bg_hip_ils_search(
            ctypes.byref(params), ctypes.byref(out_ptr), err, len(err)
        )
    else:
        status = loaded.lib.bg_hip_ils_search_batch(
            ctypes.byref(params), ctypes.byref(out_ptr), err, len(err)
        )
    wall_ms = (time.perf_counter() - t0) * 1000.0
    _check_status(int(status), _err_text(err), "bg_hip_ils_search")
    try:
        raw = _extract_result(out_ptr, pb.num_ligands)
    finally:
        if out_ptr.value:
            loaded.lib.bg_hip_ils_batch_result_destroy(out_ptr)
    stats = _get_last_stats(loaded.lib)
    stats.update(_get_last_schedule_stats(loaded.lib))
    return {
        "raw": raw,
        "stats": stats,
        "call_wall_ms": wall_ms,
        "grid_build_ms": float(grid.build_ms),
        "grid_metadata": dict(grid.metadata),
    }


# ---------------------------------------------------------------------------
# Authoritative CPU exact f64 scorer_v2 BFGS polish (Rust native bindings)
# ---------------------------------------------------------------------------
def _normalize_quat_vec(q: Sequence[float]) -> list[float]:
    arr = [float(x) for x in q]
    if len(arr) != 4:
        raise ValueError("quaternion must have 4 components")
    n = math.sqrt(sum(x * x for x in arr))
    if not math.isfinite(n) or n <= 1.0e-15:
        return [1.0, 0.0, 0.0, 0.0]
    return [x / n for x in arr]


def _apply_tangent_native(tree: Any, trans: Sequence[float], quat: Sequence[float],
                          tors: Sequence[float], delta: np.ndarray, alpha: float) -> tuple[list[float], list[float], list[float]]:
    t_arr = np.ascontiguousarray(trans, dtype=np.float64)
    q_arr = np.ascontiguousarray(quat, dtype=np.float64)
    p_arr = np.ascontiguousarray(tors, dtype=np.float64)
    d_arr = np.ascontiguousarray(delta, dtype=np.float64)
    nt, nq, np_ = tree.apply_tangent_step(t_arr, q_arr, p_arr, d_arr, float(alpha))
    return [float(x) for x in nt], [float(x) for x in nq], [float(x) for x in np_]


def _polish_one_basin(
    tree: Any,
    ctx: Any,
    translation: Sequence[float],
    quaternion: Sequence[float],
    torsions: Sequence[float],
    *,
    max_iters: int,
    grad_tol: float = 1.0e-5,
) -> dict[str, Any]:
    n_rot = int(len(torsions))
    d = 6 + n_rot
    trans = [float(x) for x in translation]
    quat = _normalize_quat_vec(quaternion)
    tors = [float(x) for x in torsions]
    h_inv = np.eye(d, dtype=np.float64)
    calls = 0

    def eval_exact(t: list[float], q: list[float], p: list[float]) -> tuple[float, np.ndarray, np.ndarray]:
        nonlocal calls
        calls += 1
        t_arr = np.ascontiguousarray(t, dtype=np.float64)
        q_arr = np.ascontiguousarray(q, dtype=np.float64)
        p_arr = np.ascontiguousarray(p, dtype=np.float64)
        coords = tree.forward_kinematics(t_arr, q_arr, p_arr)
        val, grad = ctx.score_and_grad(np.ascontiguousarray(coords, dtype=np.float64), False)
        coords2, qgrad = tree.forward_and_project_grad(
            t_arr, q_arr, p_arr, np.ascontiguousarray(grad, dtype=np.float64)
        )
        return float(val), np.asarray(qgrad, dtype=np.float64), np.asarray(coords2, dtype=np.float64)

    f, qgrad, coords = eval_exact(trans, quat, tors)
    evals = 1
    if not math.isfinite(f):
        breakdown = dict(ctx.score_terms(np.ascontiguousarray(coords, dtype=np.float64), False))
        return {
            "coordinates": np.ascontiguousarray(coords, dtype=np.float64),
            "translation": trans, "quaternion": quat, "torsions": tors,
            "polish_evals": evals, "score_terms": breakdown,
            "total_score": float(breakdown["total_score"]),
        }
    g = qgrad.copy()
    for _iter in range(int(max_iters)):
        if float(np.max(np.abs(g))) < grad_tol:
            break
        p_vec = -(h_inv @ g)
        dg = float(np.dot(g, p_vec))
        if not math.isfinite(dg) or dg >= 0.0:
            h_inv = np.eye(d, dtype=np.float64)
            p_vec = -g
            dg = float(np.dot(g, p_vec))
            if dg >= 0.0:
                break
        trans_norm = float(np.linalg.norm(p_vec[0:3]))
        rot_norm = float(np.linalg.norm(p_vec[3:6]))
        tors_max = float(np.max(np.abs(p_vec[6:]))) if n_rot > 0 else 0.0
        max_ratio = max(trans_norm / 2.0, rot_norm / 1.0, tors_max / 1.0)
        alpha = 1.0 / max_ratio if max_ratio > 1.0 else 1.0
        accepted = False
        f_new = f
        g_new = g
        for _ls in range(10):
            cand_t, cand_q, cand_p = _apply_tangent_native(tree, trans, quat, tors, p_vec, alpha)
            fc, qg_new, c_new = eval_exact(cand_t, cand_q, cand_p)
            evals += 1
            if math.isfinite(fc) and fc <= f + 1.0e-4 * alpha * dg:
                trans, quat, tors = cand_t, cand_q, cand_p
                coords = c_new
                f_new = fc
                g_new = qg_new
                accepted = True
                break
            alpha *= 0.5
        if not accepted:
            h_inv = np.eye(d, dtype=np.float64)
            p_vec = -g
            tn = float(np.linalg.norm(p_vec[0:3]))
            rn = float(np.linalg.norm(p_vec[3:6]))
            tm = float(np.max(np.abs(p_vec[6:]))) if n_rot > 0 else 0.0
            mr = max(tn / 1.0, rn / 0.5, tm / 0.5)
            a_sd = 1.0 / mr if mr > 1.0 else 1.0
            for _ls in range(5):
                cand_t, cand_q, cand_p = _apply_tangent_native(tree, trans, quat, tors, p_vec, a_sd)
                fc, qg_new, c_new = eval_exact(cand_t, cand_q, cand_p)
                evals += 1
                if math.isfinite(fc) and fc < f:
                    trans, quat, tors = cand_t, cand_q, cand_p
                    coords = c_new
                    f_new = fc
                    g_new = qg_new
                    alpha = a_sd
                    accepted = True
                    break
                a_sd *= 0.5
            if not accepted:
                break
        s_vec = alpha * p_vec
        y_vec = g_new - g
        sy = float(np.dot(s_vec, y_vec))
        if sy > 1.0e-12:
            rho = 1.0 / sy
            hy = h_inv @ y_vec
            yhy = float(np.dot(y_vec, hy))
            h_inv = (
                h_inv
                + ((sy + yhy) * rho * rho) * np.outer(s_vec, s_vec)
                - rho * (np.outer(hy, s_vec) + np.outer(s_vec, hy))
            )
        df = abs(f - f_new)
        f = f_new
        g = g_new
        if df < 1.0e-9:
            break
    coords = tree.forward_kinematics(
        np.ascontiguousarray(trans, dtype=np.float64),
        np.ascontiguousarray(quat, dtype=np.float64),
        np.ascontiguousarray(tors, dtype=np.float64),
    )
    breakdown = dict(ctx.score_terms(np.ascontiguousarray(coords, dtype=np.float64), False))
    return {
        "coordinates": np.ascontiguousarray(coords, dtype=np.float64),
        "translation": trans,
        "quaternion": quat,
        "torsions": tors,
        "polish_evals": int(evals),
        "score_terms": breakdown,
        "total_score": float(breakdown["total_score"]),
    }


def _polish_selected_basins(pb: _PreparedBatch, raw: dict[str, Any]) -> tuple[list[list[dict[str, Any]]], list[float]]:
    """Single native PyO3 call: parallel exact pre-screen + BFGS polish for all ligands.

    Calls ``betelgeuze_engine_v2_native.polish_basins_batch_parallel`` once with the
    per-ligand native scorer contexts, native TorsionTrees, and C-ABI candidate basins.
    The native function releases the GIL and parallelizes both exact single-point
    pre-screening and top-``n_polish`` exact f64 BFGS polish across the globally cached
    Rayon pool.  Exact single-point score selection and final pose ordering are
    deterministic.  When multiple ligands are polished in this one parallel batch call,
    the per-ligand ``exact_polish_ms`` is the amortized mean share of the shared wall
    time so that summing per-ligand values equals the measured parallel wall time.
    """
    t0 = time.perf_counter()
    import os as _os
    _profile_enabled = _os.environ.get("BETELGEUZE_HIP_ILS_POLISH_PROFILE", "0") == "1"
    native = _import_native()
    polish_fn = getattr(native, "polish_basins_batch_parallel", None)
    if polish_fn is None:
        raise RuntimeError(
            "native module is missing polish_basins_batch_parallel; rebuild the "
            "Wave C native extension (isolated /tmp build) before running GPU ILS polish"
        )
    lig_offsets = raw["ligand_basin_offsets"]
    tors_offsets = raw["basin_torsion_offsets"]
    payload: list[dict[str, Any]] = []
    all_trans = raw["basin_translation"].tolist()
    all_quat = raw["basin_quaternion"].tolist()
    all_tors = raw["basin_torsions"].tolist()
    all_ge = raw["basin_grid_energy"].tolist()
    all_worker = raw["basin_worker_id"].tolist()
    all_step = raw["basin_step_id"].tolist()
    tors_offsets_list = tors_offsets.tolist()
    for li, meta in enumerate(pb.ligand_meta):
        ctx = meta.get("polish_ctx")
        if ctx is None:
            ctx = meta["session"]._native
        ctx = getattr(ctx, "_native", ctx)
        n_rot = int(meta["n_rot"])
        o0 = int(lig_offsets[li])
        o1 = int(lig_offsets[li + 1])
        candidates: list[tuple[list[float], list[float], list[float], float, int, int]] = []
        for bi in range(o0, o1):
            ts = int(tors_offsets_list[bi])
            candidates.append((
                all_trans[bi],
                all_quat[bi],
                all_tors[ts: ts + n_rot],
                float(all_ge[bi]),
                int(all_worker[bi]),
                int(all_step[bi]),
            ))
        payload.append({
            "scorer_ctx": ctx,
            "tree": pb.native_tree(li),
            "candidates": candidates,
        })
    payload_build_ms = (time.perf_counter() - t0) * 1000.0
    native_call_ms = 0.0
    if _profile_enabled:
        native_call_t0 = time.perf_counter()
        polished, native_diag = polish_fn(
            payload,
            n_polish=int(pb.n_polish),
            polish_bfgs_iters=int(pb.polish_bfgs_iters),
            thread_count=int(pb.thread_count),
            profile=True,
        )
        native_call_ms = (time.perf_counter() - native_call_t0) * 1000.0
        exact_phase = native.profile_exact_eval_phases(payload, samples=200)
        global _LAST_POLISH_PROFILE
        _LAST_POLISH_PROFILE = {
            "n_ligands": int(pb.num_ligands),
            "payload_build_ms": float(payload_build_ms),
            "native_call_ms": float(native_call_ms),
            "native_diag": {str(k): native_diag[k] for k in native_diag},
            "exact_eval_phases": {str(k): exact_phase[k] for k in exact_phase},
            "python_tail_ms": None,
        }
    else:
        polished = polish_fn(
            payload,
            n_polish=int(pb.n_polish),
            polish_bfgs_iters=int(pb.polish_bfgs_iters),
            thread_count=int(pb.thread_count),
        )
    if len(polished) != pb.num_ligands:
        raise RuntimeError(
            f"polish_basins_batch_parallel returned {len(polished)} ligands for {pb.num_ligands}"
        )
    # Native Rust already returns contiguous float64 numpy coordinates, Python lists and
    # builtin numeric fields; avoid redundant per-pose conversions/copies under the GIL.
    poses_by_ligand: list[list[dict[str, Any]]] = [list(poses) for poses in polished]
    total_ms = (time.perf_counter() - t0) * 1000.0
    if _profile_enabled:
        _LAST_POLISH_PROFILE["provider_total_ms"] = float(total_ms)
        _LAST_POLISH_PROFILE["python_tail_ms"] = float(max(0.0, total_ms - payload_build_ms - native_call_ms))
    # execute_prepared_hip_ils sums cpu_polish_ms_per_ligand into total_cpu_polish_ms;
    # amortize the single parallel native batch wall time across ligands so the sum
    # equals the measured wall time exactly (per-ligand value is the mean share).
    n_lig = max(1, pb.num_ligands)
    polish_ms_by_ligand = [float(total_ms) / float(n_lig)] * pb.num_ligands
    return poses_by_ligand, polish_ms_by_ligand


def _pose_public_dict(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "index": int(p["index"]),
        "coordinates": np.ascontiguousarray(p["coordinates"], dtype=np.float64),
        "translation": [float(x) for x in p["translation"]],
        "quaternion": [float(x) for x in p["quaternion"]],
        "torsions": [float(x) for x in p["torsions"]],
        "grid_energy": float(p["grid_energy"]),
        "worker_id": int(p["worker_id"]),
        "step_id": int(p["step_id"]),
        "polish_evals": int(p["polish_evals"]),
        "score_terms": dict(p["score_terms"]),
        "total_score": float(p["total_score"]),
    }


def search_prepared_hip_ils(
    pb: _PreparedBatch,
    *,
    grid: HipReceptorGridSession | None = None,
    use_grid_cache: bool = False,
    single_wrapper: bool = False,
) -> dict[str, Any]:
    """GPU search stage only (for deterministic async pipeline overlap)."""
    loaded, _probe_status = _require_library()
    grid_owned = False
    grid_cache_hit = False
    if grid is None:
        grid, grid_cache_hit = _grid_session_for_prepared(
            pb, pb.grid_spacing, pb.grid_margin, use_cache=use_grid_cache
        )
        grid_owned = not grid_cache_hit
    grid_build_ms = 0.0 if grid_cache_hit else float(grid.build_ms)
    invocation = invoke_search_abi_for_test(pb, grid, single_wrapper=single_wrapper)
    return {
        "grid": grid,
        "grid_owned": bool(grid_owned),
        "grid_cache_hit": bool(grid_cache_hit),
        "grid_build_ms": float(grid_build_ms),
        "raw": invocation["raw"],
        "stats": invocation["stats"],
        "search_call_ms": float(invocation["call_wall_ms"]),
    }


def finalize_prepared_hip_ils(
    pb: _PreparedBatch,
    search_state: dict[str, Any],
    *,
    polish: bool = True,
) -> dict[str, Any]:
    """CPU exact-polish + public result assembly from a search_prepared_hip_ils state."""
    t_start = time.perf_counter()
    grid = search_state["grid"]
    grid_owned = bool(search_state["grid_owned"])
    grid_cache_hit = bool(search_state["grid_cache_hit"])
    grid_build_ms = float(search_state["grid_build_ms"])
    raw = search_state["raw"]
    stats = search_state["stats"]
    search_call_ms = float(search_state["search_call_ms"])
    poses_by_ligand: list[list[dict[str, Any]]] = [[] for _ in range(pb.num_ligands)]
    polish_ms_by_ligand = [0.0] * pb.num_ligands
    if polish:
        poses_by_ligand, polish_ms_by_ligand = _polish_selected_basins(pb, raw)
    total_polish_ms = float(sum(polish_ms_by_ligand))
    grid_dims = [int(x) for x in grid.metadata["dims"]]
    results: list[dict[str, Any]] = []
    for li, meta in enumerate(pb.ligand_meta):
        guided_count = min(int(meta.get("n_guided", 0)), int(meta["effective_exhaustiveness"]))
        res: dict[str, Any] = {
            "grid_build_ms": float(grid_build_ms),
            "grid_cache_hit": bool(grid_cache_hit),
            "grid_precision": "f32",
            "ils_mc_bfgs_ms": float(stats["search_kernel_ms"] + stats["merge_ms"]),
            "exact_polish_ms": float(polish_ms_by_ligand[li]),
            "grid_dims": grid_dims,
            "grid_n_lig_types": int(grid.n_lt),
            "n_rot": int(meta["n_rot"]),
            "exhaustiveness": int(meta["effective_exhaustiveness"]),
            "mc_steps_per_worker": int(meta["effective_mc_steps"]),
            "total_mc_evals": int(stats["total_mc_evals"]) if pb.num_ligands == 1 else None,
            "thread_count": int(pb.thread_count),
            "poses": [_pose_public_dict(p) for p in poses_by_ligand[li]],
            "backend": BACKEND,
            "gpu_timings_ms": {
                "grid_build_ms": float(grid_build_ms),
                "h2d_ms": float(stats["h2d_ms"]),
                "search_kernel_ms": float(stats["search_kernel_ms"]),
                "merge_ms": float(stats["merge_ms"]),
                "d2h_ms": float(stats["d2h_ms"]),
                "host_compaction_ms": float(stats["host_compaction_ms"]),
                "search_batch_call_ms": float(search_call_ms),
                "cpu_polish_ms": float(polish_ms_by_ligand[li]),
                "gpu_e2e_ms": float(grid_build_ms + search_call_ms + polish_ms_by_ligand[li]),
                "launch_count": int(stats["launch_count"]),
                "total_workgroups": int(stats["total_workgroups"]),
                "pack_factor": int(stats.get("pack_factor", 1)),
                "packed_blocks": int(stats.get("packed_blocks", 0)),
                "single_blocks": int(stats.get("single_blocks", 0)),
                "launch_blocks": int(stats.get("launch_blocks", 0)),
                "grid_bytes": int(grid.grid_bytes),
            },
            **CLAIM_FLAGS,
        }
        if guided_count > 0:
            res["guided_seed_count"] = int(guided_count)
            res["guided_seed_worker_ids"] = list(range(guided_count))
        results.append(res)
    summary = {
        "schema_id": SCHEMA_ID,
        "backend": BACKEND,
        "num_ligands": pb.num_ligands,
        "total_workgroups": int(pb.total_workgroups),
        "grid_build_ms": float(grid_build_ms),
        "grid_cache_hit": bool(grid_cache_hit),
        "grid_dims": grid_dims,
        "grid_n_lig_types": int(grid.n_lt),
        "grid_bytes": int(grid.grid_bytes),
        "search_batch_call_ms": float(search_call_ms),
        "h2d_ms": float(stats["h2d_ms"]),
        "search_kernel_ms": float(stats["search_kernel_ms"]),
        "merge_ms": float(stats["merge_ms"]),
        "d2h_ms": float(stats["d2h_ms"]),
        "host_compaction_ms": float(stats["host_compaction_ms"]),
        "total_cpu_polish_ms": total_polish_ms,
        "cpu_polish_ms_per_ligand": polish_ms_by_ligand,
        "gpu_e2e_ms": float(grid_build_ms + search_call_ms + total_polish_ms),
        "search_plus_grid_ms": float(grid_build_ms + search_call_ms),
        "total_mc_evals": int(stats["total_mc_evals"]),
        "launch_count": int(stats["launch_count"]),
        "pack_factor": int(stats.get("pack_factor", 1)),
        "packed_blocks": int(stats.get("packed_blocks", 0)),
        "single_blocks": int(stats.get("single_blocks", 0)),
        "launch_blocks": int(stats.get("launch_blocks", 0)),
        "raw_num_basins_total": int(raw["num_basins_total"]),
        "wall_ms": float((time.perf_counter() - t_start) * 1000.0),
        "grid_metadata": dict(grid.metadata),
        "claim_flags": dict(CLAIM_FLAGS),
        "torch_imported": False,
    }
    if grid_owned:
        grid.close()
    return {"results": results, "summary": summary, "raw": raw}


def execute_prepared_hip_ils(
    pb: _PreparedBatch,
    *,
    grid: HipReceptorGridSession | None = None,
    use_grid_cache: bool = False,
    polish: bool = True,
    single_wrapper: bool = False,
) -> dict[str, Any]:
    """Run GPU Stage 2 (+ optional exact polish) for a prepared batch.

    Returns per-ligand public result dicts plus a batch summary with timing
    breakdown and raw native result.  Public single-ligand runs include grid
    build on cache miss and exact polish in their reported timings.
    """
    t_start = time.perf_counter()
    loaded, _probe_status = _require_library()
    grid_owned = False
    grid_cache_hit = False
    if grid is None:
        grid, grid_cache_hit = _grid_session_for_prepared(
            pb, pb.grid_spacing, pb.grid_margin, use_cache=use_grid_cache
        )
        grid_owned = not grid_cache_hit
    grid_build_ms = 0.0 if grid_cache_hit else float(grid.build_ms)
    invocation = invoke_search_abi_for_test(pb, grid, single_wrapper=single_wrapper)
    raw = invocation["raw"]
    stats = invocation["stats"]
    search_call_ms = float(invocation["call_wall_ms"])

    poses_by_ligand: list[list[dict[str, Any]]] = [[] for _ in range(pb.num_ligands)]
    polish_ms_by_ligand = [0.0] * pb.num_ligands
    if polish:
        poses_by_ligand, polish_ms_by_ligand = _polish_selected_basins(pb, raw)
    total_polish_ms = float(sum(polish_ms_by_ligand))

    grid_dims = [int(x) for x in grid.metadata["dims"]]
    results: list[dict[str, Any]] = []
    for li, meta in enumerate(pb.ligand_meta):
        guided_count = min(int(meta.get("n_guided", 0)), int(meta["effective_exhaustiveness"]))
        res: dict[str, Any] = {
            "grid_build_ms": float(grid_build_ms),
            "grid_cache_hit": bool(grid_cache_hit),
            "grid_precision": "f32",
            "ils_mc_bfgs_ms": float(stats["search_kernel_ms"] + stats["merge_ms"]),
            "exact_polish_ms": float(polish_ms_by_ligand[li]),
            "grid_dims": grid_dims,
            "grid_n_lig_types": int(grid.n_lt),
            "n_rot": int(meta["n_rot"]),
            "exhaustiveness": int(meta["effective_exhaustiveness"]),
            "mc_steps_per_worker": int(meta["effective_mc_steps"]),
            "total_mc_evals": int(stats["total_mc_evals"]) if pb.num_ligands == 1 else None,
            "thread_count": int(pb.thread_count),
            "poses": [_pose_public_dict(p) for p in poses_by_ligand[li]],
            "backend": BACKEND,
            "gpu_timings_ms": {
                "grid_build_ms": float(grid_build_ms),
                "h2d_ms": float(stats["h2d_ms"]),
                "search_kernel_ms": float(stats["search_kernel_ms"]),
                "merge_ms": float(stats["merge_ms"]),
                "d2h_ms": float(stats["d2h_ms"]),
                "host_compaction_ms": float(stats["host_compaction_ms"]),
                "search_batch_call_ms": float(search_call_ms),
                "cpu_polish_ms": float(polish_ms_by_ligand[li]),
                "gpu_e2e_ms": float(grid_build_ms + search_call_ms + polish_ms_by_ligand[li]),
                "launch_count": int(stats["launch_count"]),
                "total_workgroups": int(stats["total_workgroups"]),
                "pack_factor": int(stats.get("pack_factor", 1)),
                "packed_blocks": int(stats.get("packed_blocks", 0)),
                "single_blocks": int(stats.get("single_blocks", 0)),
                "launch_blocks": int(stats.get("launch_blocks", 0)),
                "grid_bytes": int(grid.grid_bytes),
            },
            **CLAIM_FLAGS,
        }
        if guided_count > 0:
            res["guided_seed_count"] = int(guided_count)
            res["guided_seed_worker_ids"] = list(range(guided_count))
        results.append(res)

    summary = {
        "schema_id": SCHEMA_ID,
        "backend": BACKEND,
        "num_ligands": pb.num_ligands,
        "total_workgroups": int(pb.total_workgroups),
        "grid_build_ms": float(grid_build_ms),
        "grid_cache_hit": bool(grid_cache_hit),
        "grid_dims": grid_dims,
        "grid_n_lig_types": int(grid.n_lt),
        "grid_bytes": int(grid.grid_bytes),
        "search_batch_call_ms": float(search_call_ms),
        "h2d_ms": float(stats["h2d_ms"]),
        "search_kernel_ms": float(stats["search_kernel_ms"]),
        "merge_ms": float(stats["merge_ms"]),
        "d2h_ms": float(stats["d2h_ms"]),
        "host_compaction_ms": float(stats["host_compaction_ms"]),
        "total_cpu_polish_ms": total_polish_ms,
        "cpu_polish_ms_per_ligand": polish_ms_by_ligand,
        "gpu_e2e_ms": float(grid_build_ms + search_call_ms + total_polish_ms),
        "search_plus_grid_ms": float(grid_build_ms + search_call_ms),
        "total_mc_evals": int(stats["total_mc_evals"]),
        "launch_count": int(stats["launch_count"]),
        "pack_factor": int(stats.get("pack_factor", 1)),
        "packed_blocks": int(stats.get("packed_blocks", 0)),
        "single_blocks": int(stats.get("single_blocks", 0)),
        "launch_blocks": int(stats.get("launch_blocks", 0)),
        "raw_num_basins_total": int(raw["num_basins_total"]),
        "wall_ms": float((time.perf_counter() - t_start) * 1000.0),
        "grid_metadata": dict(grid.metadata),
        "claim_flags": dict(CLAIM_FLAGS),
        "torch_imported": False,
    }
    if grid_owned:
        # Grid not cached (use_grid_cache=False): caller owns explicit grid; keep alive until result consumer done? close now
        grid.close()
    return {"results": results, "summary": summary, "raw": raw}


def _case_from_run_args(
    scorer_ctx: Any,
    scorer_v2_session: Any,
    ref_coords: Any,
    heavy_mask: Any,
    bonds: Any,
    rotatable_bonds: Any,
    *,
    case_id: str | None = None,
) -> dict[str, Any]:
    if scorer_v2_session is None:
        raise ValueError(
            "scorer_v2_session is required for hip_ils provider (flattened typing + CPU exact polish)"
        )
    if scorer_ctx is None:
        scorer_ctx = getattr(scorer_v2_session, "_native", None)
    scorer_ctx = getattr(scorer_ctx, "_native", scorer_ctx)
    if scorer_ctx is None:
        raise ValueError("scorer_ctx or scorer_v2_session._native is required for exact CPU polish")
    return {
        "case_id": case_id or "ligand_0",
        "scorer_v2_session": scorer_v2_session,
        "polish_ctx": scorer_ctx,
        "ref_coords": ref_coords,
        "heavy_mask": heavy_mask,
        "bonds": bonds,
        "rotatable_bonds": rotatable_bonds,
    }


def run_hip_ils_docking(
    scorer_ctx: Any,
    ref_coords: Any,
    heavy_mask: Any,
    bonds: Any,
    rotatable_bonds: Any,
    *,
    scorer_v2_session: Any = None,
    master_seed: int = 7,
    exhaustiveness: int = 16,
    mc_steps: int = 0,
    grid_spacing: float = 0.30,
    grid_margin: float = 3.0,
    n_polish: int = 32,
    cluster_rmsd: float = 1.0,
    thread_count: int = 4,
    mc_bfgs_iters: int = 30,
    polish_bfgs_iters: int = 120,
    guided_seeds: Any = None,
    grid_precision: str = "f32",
    receptor_grid_cache: Any = None,
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
    flex_residues: Any = None,
) -> dict[str, Any]:
    """Drop-in GPU ILS entry point mirroring native ``run_rust_ils_docking``."""
    _require_library()
    case = _case_from_run_args(
        scorer_ctx, scorer_v2_session, ref_coords, heavy_mask, bonds, rotatable_bonds
    )
    pb = prepare_hip_ils_batch(
        [case],
        master_seed=master_seed,
        exhaustiveness=exhaustiveness,
        mc_steps=mc_steps,
        n_polish=n_polish,
        cluster_rmsd=cluster_rmsd,
        thread_count=thread_count,
        mc_bfgs_iters=mc_bfgs_iters,
        polish_bfgs_iters=polish_bfgs_iters,
        guided_seeds=guided_seeds,
        metal_coordination=metal_coordination,
        keep_binding_waters=keep_binding_waters,
        flex_residues=flex_residues,
        grid_spacing=grid_spacing,
        grid_margin=grid_margin,
        grid_precision=grid_precision,
    )
    explicit_grid = receptor_grid_cache if isinstance(receptor_grid_cache, HipReceptorGridSession) else None
    grid, cache_hit = (explicit_grid, False) if explicit_grid is not None else _grid_session_for_prepared(
        pb, grid_spacing, grid_margin, use_cache=True
    )
    out = execute_prepared_hip_ils(pb, grid=grid, use_grid_cache=True, polish=True)
    res = out["results"][0]
    if cache_hit:
        res["grid_cache_hit"] = True
        res["grid_build_ms"] = 0.0
        res["gpu_timings_ms"]["grid_build_ms"] = 0.0
        res["gpu_timings_ms"]["gpu_e2e_ms"] = float(
            res["gpu_timings_ms"]["search_batch_call_ms"] + res["gpu_timings_ms"]["cpu_polish_ms"]
        )
    return res


def run_hip_ils_docking_batch(
    cases: Sequence[Mapping[str, Any]],
    *,
    master_seed: int = 7,
    exhaustiveness: int = 16,
    mc_steps: int = 0,
    grid_spacing: float = 0.30,
    grid_margin: float = 3.0,
    n_polish: int = 32,
    cluster_rmsd: float = 1.0,
    thread_count: int = 4,
    mc_bfgs_iters: int = 30,
    polish_bfgs_iters: int = 120,
    guided_seeds: Any = None,
    grid_precision: str = "f32",
    grid_session: HipReceptorGridSession | None = None,
    use_grid_cache: bool = True,
    polish: bool = True,
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
    flex_residues: Any = None,
) -> list[dict[str, Any]]:
    """Batch entry point: one grid build + one wave-split search launch."""
    _require_library()
    norm_cases = []
    for idx, case in enumerate(cases):
        if "scorer_v2_session" not in case:
            raise ValueError(f"cases[{idx}] missing scorer_v2_session")
        c = dict(case)
        sess = c["scorer_v2_session"]
        c.setdefault("polish_ctx", getattr(sess, "_native", None))
        c.setdefault("case_id", f"ligand_{idx}")
        norm_cases.append(c)
    pb = prepare_hip_ils_batch(
        norm_cases,
        master_seed=master_seed,
        exhaustiveness=exhaustiveness,
        mc_steps=mc_steps,
        n_polish=n_polish,
        cluster_rmsd=cluster_rmsd,
        thread_count=thread_count,
        mc_bfgs_iters=mc_bfgs_iters,
        polish_bfgs_iters=polish_bfgs_iters,
        guided_seeds=guided_seeds,
        metal_coordination=metal_coordination,
        keep_binding_waters=keep_binding_waters,
        flex_residues=flex_residues,
        grid_spacing=grid_spacing,
        grid_margin=grid_margin,
        grid_precision=grid_precision,
    )
    return execute_prepared_hip_ils(
        pb, grid=grid_session, use_grid_cache=use_grid_cache, polish=polish
    )["results"]


def build_grid_for_prepared(
    pb: _PreparedBatch,
    *,
    spacing: float | None = None,
    margin: float | None = None,
    use_cache: bool = False,
) -> tuple[HipReceptorGridSession, bool]:
    """Build/reuse the GPU grid for a prepared batch and return (session, cache_hit)."""
    return _grid_session_for_prepared(
        pb,
        pb.grid_spacing if spacing is None else float(spacing),
        pb.grid_margin if margin is None else float(margin),
        use_cache=use_cache,
    )


def eval_fixed_pose_hip(
    scorer_ctx: Any,
    ref_coords: Any,
    heavy_mask: Any,
    bonds: Any,
    rotatable_bonds: Any,
    translation: Sequence[float],
    quaternion: Sequence[float],
    torsions: Sequence[float],
    *,
    scorer_v2_session: Any = None,
    grid_spacing: float = 0.30,
    grid_margin: float = 3.0,
    grid_precision: str = "f32",
    grid_session: HipReceptorGridSession | None = None,
    use_grid_cache: bool = False,
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
    flex_residues: Any = None,
) -> dict[str, Any]:
    """Diagnostic GPU fixed-pose FK + energy/gradient evaluation (f32 grid/table)."""
    loaded, _ = _require_library()
    case = _case_from_run_args(
        scorer_ctx, scorer_v2_session, ref_coords, heavy_mask, bonds, rotatable_bonds
    )
    pb = prepare_hip_ils_batch(
        [case],
        master_seed=7, exhaustiveness=1, mc_steps=1, n_polish=1,
        grid_spacing=grid_spacing, grid_margin=grid_margin,
        grid_precision=grid_precision,
        metal_coordination=metal_coordination,
        keep_binding_waters=keep_binding_waters,
        flex_residues=flex_residues,
    )
    meta = pb.ligand_meta[0]
    n_rot = int(meta["n_rot"])
    n_atoms = int(meta["n_atoms"])
    t_arr = np.ascontiguousarray(translation, dtype=np.float64).reshape(3)
    q_arr = np.ascontiguousarray(quaternion, dtype=np.float64).reshape(4)
    if len(list(torsions)) != n_rot:
        raise ValueError(f"torsions length {len(list(torsions))} != n_rot {n_rot}")
    tors_vals = [float(x) for x in torsions]
    tors_arr = np.ascontiguousarray(tors_vals if n_rot > 0 else [0.0], dtype=np.float64)
    if grid_session is None:
        if use_grid_cache:
            grid, _ = _grid_session_for_prepared(pb, grid_spacing, grid_margin, use_cache=True)
        else:
            grid = build_hip_grid_session_raw(
                rec_coords=pb.rec_coords, rec_radii=pb.rec_radii, rec_vdw=pb.rec_vdw,
                rec_flags=pb.rec_flags, lig_type_radii=pb.palette_radii,
                lig_type_flags=pb.palette_flags,
                origin=_grid_geometry(pb.box_center[0], pb.box_half[0], grid_spacing, grid_margin)[0],
                dims=_grid_geometry(pb.box_center[0], pb.box_half[0], grid_spacing, grid_margin)[1],
                spacing=grid_spacing,
                r_on=pb.config_values["r_on"], r_cut=pb.config_values["r_cut"],
                w_g1=pb.config_values["w_g1"], w_g2=pb.config_values["w_g2"],
                w_rep=pb.config_values["w_rep"], w_hyd=pb.config_values["w_hyd"],
                w_hb=pb.config_values["w_hb"], soft_rep_scale=pb.config_values["soft_rep_scale"],
                core_vdw_ratio=pb.config_values["core_vdw_ratio"], w_core=pb.config_values["w_core"],
            )
        own_grid = not use_grid_cache
    else:
        grid = grid_session
        own_grid = False
    lig_soa = _make_ligand_soa(pb)
    params = _make_batch_params(pb, grid, lig_soa)
    en = ctypes.c_double(0.0)
    grad_arr = np.zeros(max(1, 6 + n_rot), dtype=np.float64)
    coord_arr = np.zeros(max(1, n_atoms * 3), dtype=np.float64)
    natoms_c = ctypes.c_uint32(0)
    err = ctypes.create_string_buffer(256)
    status = loaded.lib.bg_hip_ils_eval_fixed_pose(
        ctypes.byref(params), ctypes.c_uint32(0),
        _ptr(t_arr, ctypes.c_double), _ptr(q_arr, ctypes.c_double),
        _ptr(tors_arr, ctypes.c_double) if n_rot > 0 else ctypes.POINTER(ctypes.c_double)(),
        ctypes.byref(en), _ptr(grad_arr, ctypes.c_double),
        _ptr(coord_arr, ctypes.c_double), ctypes.byref(natoms_c), err, len(err),
    )
    _check_status(int(status), _err_text(err), "bg_hip_ils_eval_fixed_pose")
    result = {
        "energy": float(en.value),
        "grad_q": grad_arr[: 6 + n_rot].copy(),
        "coordinates": coord_arr[: n_atoms * 3].reshape(n_atoms, 3).copy(),
        "n_atoms": int(natoms_c.value),
        "n_rot": n_rot,
        "grid_dims": [int(x) for x in grid.metadata["dims"]],
        "grid_n_lig_types": int(grid.n_lt),
        "grid_build_ms": float(grid.build_ms),
        "grid_metadata": dict(grid.metadata),
    }
    if own_grid:
        grid.close()
    return result
