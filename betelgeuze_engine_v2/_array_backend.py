"""Torch-neutral array helpers for the NumPy-first v2 inference runtime.

This module must never import ``torch`` at module import time.  Helpers use
duck typing and tensor methods only when a caller already supplied a torch
tensor; legacy torch paths import torch lazily inside their own branches.
"""

from __future__ import annotations

import copy
from typing import Any

import numpy as np


def is_torch_tensor(value: Any) -> bool:
    """Return True for an already-constructed torch.Tensor without importing torch."""
    cls = type(value)
    return (
        cls.__module__.split(".")[0] == "torch"
        and hasattr(value, "detach")
        and hasattr(value, "dtype")
        and hasattr(value, "shape")
    )


def is_tensor_like(value: Any) -> bool:
    return isinstance(value, np.ndarray) or is_torch_tensor(value)


def is_floating_array(value: Any) -> bool:
    if isinstance(value, np.ndarray):
        return bool(np.issubdtype(value.dtype, np.floating))
    if is_torch_tensor(value):
        return bool(value.is_floating_point())
    return False


def to_numpy(value: Any, *, dtype: Any = np.float64) -> np.ndarray:
    """Convert ndarray/torch.Tensor/sequence to a contiguous NumPy float64 array."""
    if isinstance(value, np.ndarray):
        return np.ascontiguousarray(value, dtype=dtype)
    if is_torch_tensor(value):
        detached = value.detach()
        if hasattr(detached, "cpu"):
            detached = detached.cpu()
        arr = detached.numpy()
        return np.ascontiguousarray(arr, dtype=dtype)
    return np.ascontiguousarray(np.asarray(value, dtype=dtype))


def clone_like(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return np.array(value, dtype=value.dtype, copy=True, order="C")
    if is_torch_tensor(value):
        return value.detach().clone().contiguous()
    return copy.deepcopy(value)


def array_like(numpy_array: Any, template: Any) -> Any:
    """Return a NumPy result in the same array backend as ``template``."""
    arr = np.ascontiguousarray(numpy_array)
    if isinstance(template, np.ndarray):
        return np.ascontiguousarray(arr, dtype=template.dtype)
    if is_torch_tensor(template):
        return template.detach().new_tensor(
            arr, dtype=template.dtype, device=template.device
        )
    return arr


def lazy_import_torch():
    """Import torch only inside legacy/v1 or explicit torch-input branches."""
    import torch
    return torch


class FrozenDictCompat(dict):
    """Torch-free read-only metadata mapping compatible with FrozenDict caching."""

    _BETELGEUZE_FROZEN = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        object.__setattr__(self, "_bgz_immut", True)

    def __hash__(self):  # pragma: no cover - mapping is rarely hashed directly
        return hash(tuple(sorted(self.items())))


def tensor_dtype_name(value: Any) -> str:
    if isinstance(value, np.ndarray):
        dtype = value.dtype
        if np.issubdtype(dtype, np.bool_):
            return "bool"
        if np.issubdtype(dtype, np.floating):
            return str(dtype).replace("float", "float")
        if np.issubdtype(dtype, np.integer):
            return "int64"
        return str(dtype)
    return str(getattr(value, "dtype", "")).removeprefix("torch.")


def finite_all(value: Any) -> bool:
    if isinstance(value, np.ndarray):
        return bool(np.isfinite(value).all())
    if is_torch_tensor(value):
        return bool(value.detach().isfinite().all().item()) if hasattr(value, "isfinite") else bool(np.isfinite(to_numpy(value)).all())
    return bool(np.isfinite(np.asarray(value)).all())
