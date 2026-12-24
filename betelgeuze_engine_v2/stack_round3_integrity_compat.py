"""Keep molecular object integrity separate from canonical validity.

Engine v2 intentionally permits construction of some contract-invalid systems
so that the validation layer can return structured diagnostics. The initial
round-3 integrity digest used canonical serialization during construction and
therefore rejected non-finite metadata too early. This installer replaces that
step with an exact structural mutation digest that can represent invalid values,
while public canonical SHA functions still enforce canonical validity.

Integrity metadata is retained in a weak external registry rather than adding a
private key to ``AllAtomSystem.__dict__``. Existing code that reconstructs a
system from its public dataclass state therefore remains compatible.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import fields, is_dataclass
import hashlib
import json
import math
import sys
import threading
from typing import Any, Mapping
import weakref

import numpy as np

from betelgeuze_engine_v2.stack_round3_molecular import (
    MolecularIntegrityError,
    _deep_freeze,
)
from betelgeuze_engine_v2._array_backend import (
    clone_like,
    is_floating_array,
    is_tensor_like,
    tensor_dtype_name,
)


STACK_ROUND3_INTEGRITY_COMPAT_SCHEMA_ID = (
    "betelgeuze.engine_v2_stack_round3_integrity_compat/1.0.0"
)

_INTEGRITY_LOCK = threading.RLock()
# Maps id(system) -> (weakref, full_digest, coords_digest, cell_digest, topo_immutable, refs_tuple)
_INTEGRITY_REGISTRY: dict[int, tuple[Any, ...]] = {}
_CANONICAL_SHA_CACHE_LOCK = threading.RLock()
_CANONICAL_SHA_CACHE: OrderedDict[tuple[str, str], str] = OrderedDict()
_CANONICAL_SHA_CACHE_MAX = 128
_FAST_META_JSON = json.JSONEncoder(
    ensure_ascii=False,
    allow_nan=False,
    sort_keys=True,
    separators=(",", ":"),
).encode


def _tensor_bytes_digest(tensor: Any) -> str:
    h = hashlib.sha256()
    if isinstance(tensor, np.ndarray):
        t = np.ascontiguousarray(tensor)
        arr = t
    else:
        t = tensor.detach().to(device="cpu").contiguous()
        arr = t.numpy()
    dtype_name = tensor_dtype_name(tensor)
    shape_str = ",".join(str(int(s)) for s in tensor.shape)
    h.update(f"T:{dtype_name}:({shape_str}):".encode("ascii"))
    if is_floating_array(tensor):
        if arr.size and bool(np.isnan(arr).any()):
            arr = arr.copy()
            arr[arr != arr] = float("nan")
        h.update(arr.tobytes())
    else:
        h.update(arr.tobytes())
    return h.hexdigest()


def _cell_digest(cell: Any) -> str:
    if cell is None:
        return "NONE"
    h = hashlib.sha256()
    h.update(_tensor_bytes_digest(cell.vectors).encode("ascii"))
    h.update(repr(cell.periodic).encode("ascii"))
    return h.hexdigest()


def _is_deeply_immutable_value(value: Any, frozen_dict_type: type | None, frozen_list_type: type | None) -> bool:
    t = type(value)
    if value is None or t is str or t is int or t is float or t is bool:
        return True
    if frozen_dict_type is not None and t is frozen_dict_type:
        cached = getattr(value, "_bgz_immut", None)
        if cached is not None:
            return bool(cached)
        res = all(
            _is_deeply_immutable_value(k, frozen_dict_type, frozen_list_type)
            and _is_deeply_immutable_value(v, frozen_dict_type, frozen_list_type)
            for k, v in value.items()
        )
        try:
            object.__setattr__(value, "_bgz_immut", res)
        except Exception:
            pass
        return res
    if t is tuple:
        return all(_is_deeply_immutable_value(x, frozen_dict_type, frozen_list_type) for x in value)
    if frozen_list_type is not None and t is frozen_list_type:
        cached = getattr(value, "_bgz_immut", None)
        if cached is not None:
            return bool(cached)
        res = all(_is_deeply_immutable_value(x, frozen_dict_type, frozen_list_type) for x in value)
        try:
            object.__setattr__(value, "_bgz_immut", res)
        except Exception:
            pass
        return res
    return False


def _system_topology_is_deeply_immutable(system: Any) -> bool:
    from betelgeuze_engine_v2.stack_round3_list_compat import FrozenDict, FrozenList
    if not _is_deeply_immutable_value(system.metadata, FrozenDict, FrozenList):
        return False
    prov = system.provenance
    if not _is_deeply_immutable_value(prov.metadata, FrozenDict, FrozenList):
        return False
    for atom in system.atoms:
        meta = atom.metadata
        if meta:
            cached = getattr(meta, "_bgz_immut", None)
            if cached is True:
                continue
            if cached is False or not _is_deeply_immutable_value(meta, FrozenDict, FrozenList):
                return False
    for bond in system.bonds:
        meta = bond.metadata
        if meta:
            cached = getattr(meta, "_bgz_immut", None)
            if cached is True:
                continue
            if cached is False or not _is_deeply_immutable_value(meta, FrozenDict, FrozenList):
                return False
    for res in system.residues:
        meta = res.metadata
        if meta:
            cached = getattr(meta, "_bgz_immut", None)
            if cached is True:
                continue
            if cached is False or not _is_deeply_immutable_value(meta, FrozenDict, FrozenList):
                return False
    for ch in system.chains:
        meta = ch.metadata
        if meta:
            cached = getattr(meta, "_bgz_immut", None)
            if cached is True:
                continue
            if cached is False or not _is_deeply_immutable_value(meta, FrozenDict, FrozenList):
                return False
    return True


def _stream_identity_value(hasher: Any, value: Any) -> None:
    """Hash arbitrary structural state directly without building JSON dicts.

    Preserves exact sensitivity to types, field order, NaN/Inf/-0.0/+0.0,
    tensor dtype/shape/bytes, dataclass fields, mappings, and sequences.
    """
    upd = hasher.update
    if value is None:
        upd(b"N;")
        return
    t = type(value)
    if t is str:
        b = value.encode("utf-8", "surrogatepass")
        upd(f"S{len(b)}:".encode("ascii"))
        upd(b)
        upd(b";")
        return
    if t is bool:
        upd(b"B1;" if value else b"B0;")
        return
    if t is int:
        upd(f"I{value};".encode("ascii"))
        return
    if t is float:
        if math.isnan(value):
            upd(b"Fnan;")
        elif math.isinf(value):
            upd(b"F+inf;" if value > 0 else b"F-inf;")
        else:
            upd(f"F{value.hex()};".encode("ascii"))
        return
    if is_tensor_like(value):
        if isinstance(value, np.ndarray):
            tensor = np.ascontiguousarray(value)
            arr = tensor
        else:
            tensor = value.detach().to(device="cpu").contiguous()
            arr = tensor.numpy()
        dtype_name = tensor_dtype_name(value)
        shape_str = ",".join(str(int(s)) for s in value.shape)
        upd(f"T:{dtype_name}:({shape_str}):".encode("ascii"))
        if is_floating_array(value):
            if arr.size and bool(np.isnan(arr).any()):
                arr = arr.copy()
                arr[arr != arr] = float("nan")
            upd(arr.tobytes())
        else:
            upd(arr.tobytes())
        upd(b";")
        return
    if isinstance(value, (tuple, list)):
        upd(f"L{len(value)}[".encode("ascii"))
        for item in value:
            _stream_identity_value(hasher, item)
        upd(b"]")
        return
    if isinstance(value, Mapping):
        upd(f"M{len(value)}{{".encode("ascii"))
        for key, item in sorted(value.items(), key=lambda row: str(row[0])):
            ks = str(key).encode("utf-8", "surrogatepass")
            upd(f"{len(ks)}:".encode("ascii"))
            upd(ks)
            upd(b"=")
            _stream_identity_value(hasher, item)
        upd(b"}")
        return
    if is_dataclass(value):
        upd(f"D:{t.__name__}{{".encode("ascii"))
        for field in fields(value):
            upd(field.name.encode("ascii"))
            upd(b"=")
            _stream_identity_value(hasher, getattr(value, field.name))
        upd(b"}")
        return
    rep = repr(value).encode("utf-8", "surrogatepass")
    upd(f"R{len(rep)}:".encode("ascii"))
    upd(rep)
    upd(b";")


def _opt_float_tok(val: float | None) -> str:
    if val is None:
        return "N"
    if math.isnan(val):
        return "nan"
    if math.isinf(val):
        return "+inf" if val > 0 else "-inf"
    return val.hex()


def _stream_atom(hasher: Any, atom: Any) -> None:
    upd = hasher.update
    upd(
        f"A:{atom.index}|{atom.name}|{atom.element}|{atom.atomic_number}|"
        f"{atom.residue_index}|{atom.formal_charge}|{_opt_float_tok(atom.partial_charge_e)}|"
        f"{_opt_float_tok(atom.mass_da)}|{atom.isotope_mass_number}|{atom.serial}|"
        f"{atom.altloc}|{_opt_float_tok(atom.occupancy)}|{_opt_float_tok(atom.b_factor)}|"
        f"{1 if atom.aromatic else 0}|{atom.stereo}|".encode("utf-8")
    )
    meta = atom.metadata
    if meta:
        _stream_identity_value(hasher, meta)
    upd(b";")


def _stream_bond(hasher: Any, bond: Any) -> None:
    hasher.update(
        f"B:{bond.index}|{bond.atom_i}|{bond.atom_j}|{_opt_float_tok(bond.order)}|"
        f"{1 if bond.aromatic else 0}|{bond.stereo}|{bond.source}|".encode("utf-8")
    )
    meta = bond.metadata
    if meta:
        _stream_identity_value(hasher, meta)
    hasher.update(b";")


def _stream_residue(hasher: Any, res: Any) -> None:
    hasher.update(
        f"Res:{res.index}|{res.name}|{res.chain_index}|{res.sequence_number}|"
        f"{res.atom_indices}|{res.insertion_code}|{res.entity_type}|"
        f"{1 if res.hetero else 0}|".encode("utf-8")
    )
    meta = res.metadata
    if meta:
        _stream_identity_value(hasher, meta)
    hasher.update(b";")


def _stream_chain(hasher: Any, ch: Any) -> None:
    hasher.update(
        f"Ch:{ch.index}|{ch.chain_id}|{ch.residue_indices}|{ch.entity_id}|".encode("utf-8")
    )
    meta = ch.metadata
    if meta:
        _stream_identity_value(hasher, meta)
    hasher.update(b";")


def _fast_meta_token(meta: Any) -> str | None:
    if not meta:
        return ""
    is_frozen = getattr(type(meta), "_BETELGEUZE_FROZEN", False)
    if is_frozen:
        cached = getattr(meta, "_bgz_int_tok", None)
        if cached is not None:
            return cached
    try:
        if len(meta) <= 16:
            fast_parts: list[str] | None = []
            for k, v in sorted(meta.items()):
                if type(k) is not str:
                    fast_parts = None
                    break
                if v is None:
                    vs = "N"
                else:
                    vt = type(v)
                    if vt is str:
                        vs = v
                    elif vt is int:
                        vs = str(v)
                    elif vt is bool:
                        vs = "T" if v else "F"
                    elif vt is float:
                        vs = v.hex() if math.isfinite(v) else f"f:{v}"
                    else:
                        fast_parts = None
                        break
                fast_parts.append(f"{k}={vs}")
            if fast_parts is not None:
                tok = "|".join(fast_parts)
            else:
                tok = _FAST_META_JSON(dict(meta))
        else:
            tok = _FAST_META_JSON(dict(meta))
    except (TypeError, ValueError):
        return None
    if is_frozen:
        try:
            object.__setattr__(meta, "_bgz_int_tok", tok)
        except Exception:
            pass
    return tok


def _atom_int_str(atom: Any) -> str | None:
    cached = getattr(atom, "_bgz_int_str", None)
    if cached is not None:
        return cached
    ms = _fast_meta_token(atom.metadata)
    if ms is None:
        return None
    pc = atom.partial_charge_e
    md = atom.mass_da
    occ = atom.occupancy
    bf = atom.b_factor
    s = (
        f"A:{atom.index}|{atom.name}|{atom.element}|{atom.atomic_number}|"
        f"{atom.residue_index}|{atom.formal_charge}|"
        f"{'N' if pc is None else _opt_float_tok(pc)}|"
        f"{'N' if md is None else _opt_float_tok(md)}|{atom.isotope_mass_number}|{atom.serial}|"
        f"{atom.altloc}|{'N' if occ is None else _opt_float_tok(occ)}|"
        f"{'N' if bf is None else _opt_float_tok(bf)}|"
        f"{1 if atom.aromatic else 0}|{atom.stereo}|{ms};"
    )
    if getattr(type(atom.metadata), "_BETELGEUZE_FROZEN", False):
        try:
            object.__setattr__(atom, "_bgz_int_str", s)
        except Exception:
            pass
    return s


def _raw_system_integrity_sha256(system: object) -> str:
    hasher = hashlib.sha256()
    parts: list[str] = [
        "betelgeuze.engine_v2_molecular_object_integrity/1.1.0|",
        str(system.schema_id), "|", str(system.system_id), "|", str(system.coordinate_unit),
    ]
    append = parts.append
    atoms = system.atoms
    append(f"|ATOMS:{len(atoms)}[")
    for atom in atoms:
        as_ = _atom_int_str(atom)
        if as_ is not None:
            append(as_)
        else:
            hasher.update("".join(parts).encode("utf-8", "surrogatepass"))
            parts.clear()
            _stream_atom(hasher, atom)
    append("]")
    bonds = system.bonds
    append(f"|BONDS:{len(bonds)}[")
    for bond in bonds:
        ms = _fast_meta_token(bond.metadata)
        if ms is not None:
            append(
                f"B:{bond.index}|{bond.atom_i}|{bond.atom_j}|{_opt_float_tok(bond.order)}|"
                f"{1 if bond.aromatic else 0}|{bond.stereo}|{bond.source}|{ms};"
            )
        else:
            hasher.update("".join(parts).encode("utf-8", "surrogatepass"))
            parts.clear()
            _stream_bond(hasher, bond)
    append("]")
    residues = system.residues
    append(f"|RESIDUES:{len(residues)}[")
    for res in residues:
        ms = _fast_meta_token(res.metadata)
        if ms is not None:
            append(
                f"Res:{res.index}|{res.name}|{res.chain_index}|{res.sequence_number}|"
                f"{res.atom_indices}|{res.insertion_code}|{res.entity_type}|"
                f"{1 if res.hetero else 0}|{ms};"
            )
        else:
            hasher.update("".join(parts).encode("utf-8", "surrogatepass"))
            parts.clear()
            _stream_residue(hasher, res)
    append("]")
    chains = system.chains
    append(f"|CHAINS:{len(chains)}[")
    for ch in chains:
        ms = _fast_meta_token(ch.metadata)
        if ms is not None:
            append(
                f"Ch:{ch.index}|{ch.chain_id}|{ch.residue_indices}|{ch.entity_id}|{ms};"
            )
        else:
            hasher.update("".join(parts).encode("utf-8", "surrogatepass"))
            parts.clear()
            _stream_chain(hasher, ch)
    append("]")
    hasher.update("".join(parts).encode("utf-8", "surrogatepass"))
    _stream_identity_value(hasher, system.coordinates)
    _stream_identity_value(hasher, system.provenance)
    _stream_identity_value(hasher, system.cell)
    _stream_identity_value(hasher, system.metadata)
    return hasher.hexdigest()


def _register_integrity(system: Any, digest: str) -> None:
    identity = id(system)

    def remove(reference: weakref.ReferenceType[object]) -> None:
        with _INTEGRITY_LOCK:
            current = _INTEGRITY_REGISTRY.get(identity)
            if current is not None and current[0] is reference:
                _INTEGRITY_REGISTRY.pop(identity, None)

    reference = weakref.ref(system, remove)
    coords_dig = _tensor_bytes_digest(system.coordinates)
    cell_dig = _cell_digest(system.cell)
    topo_immut = _system_topology_is_deeply_immutable(system)
    refs = (
        system.schema_id,
        system.system_id,
        system.coordinate_unit,
        system.atoms,
        system.bonds,
        system.residues,
        system.chains,
        system.provenance,
        system.metadata,
    )
    with _INTEGRITY_LOCK:
        _INTEGRITY_REGISTRY[identity] = (
            reference,
            digest,
            coords_dig,
            cell_dig,
            topo_immut,
            refs,
        )


def _registered_entry(system: object) -> tuple[Any, ...]:
    with _INTEGRITY_LOCK:
        current = _INTEGRITY_REGISTRY.get(id(system))
        if current is None or current[0]() is not system:
            raise MolecularIntegrityError(
                "molecular system predates the integrity contract"
            )
        return current


def _registered_integrity(system: object) -> str:
    return str(_registered_entry(system)[1])


def install_stack_round3_integrity_compat() -> str:
    marker = "_betelgeuze_stack_round3_integrity_compat_sha256"
    existing = getattr(sys, marker, None)
    if isinstance(existing, str):
        return existing

    from betelgeuze_engine_v2 import molecular as molecular_package
    from betelgeuze_engine_v2.molecular import models, serialization

    def system_post_init(self) -> None:
        if not is_tensor_like(self.coordinates):
            raise TypeError("coordinates must be a torch.Tensor or numpy.ndarray")
        if int(self.coordinates.ndim) != 3 or tuple(self.coordinates.shape)[-1] != 3:
            raise ValueError("coordinates must have shape [M, N, 3]")
        if not is_floating_array(self.coordinates):
            raise TypeError("coordinates must use a floating dtype")
        object.__setattr__(self, "system_id", str(self.system_id))
        object.__setattr__(self, "atoms", tuple(self.atoms))
        object.__setattr__(self, "bonds", tuple(self.bonds))
        object.__setattr__(self, "residues", tuple(self.residues))
        object.__setattr__(self, "chains", tuple(self.chains))
        object.__setattr__(
            self,
            "coordinates",
            clone_like(self.coordinates),
        )
        object.__setattr__(
            self,
            "coordinate_unit",
            str(self.coordinate_unit).lower(),
        )
        object.__setattr__(
            self,
            "metadata",
            _deep_freeze(dict(self.metadata)),
        )
        _register_integrity(self, _raw_system_integrity_sha256(self))

    def assert_integrity(self) -> None:
        _, expected, coords_dig, cell_dig, topo_immut, refs = _registered_entry(self)
        if topo_immut:
            (
                schema_id,
                system_id,
                coord_unit,
                atoms,
                bonds,
                residues,
                chains,
                provenance,
                metadata,
            ) = refs
            if (
                self.schema_id == schema_id
                and self.system_id == system_id
                and self.coordinate_unit == coord_unit
                and self.atoms is atoms
                and self.bonds is bonds
                and self.residues is residues
                and self.chains is chains
                and self.provenance is provenance
                and self.metadata is metadata
                and _tensor_bytes_digest(self.coordinates) == coords_dig
                and _cell_digest(self.cell) == cell_dig
            ):
                return
        observed = _raw_system_integrity_sha256(self)
        if observed != expected:
            raise MolecularIntegrityError(
                "molecular system changed after construction"
            )

    def integrity_sha256(self) -> str:
        assert_integrity(self)
        return _registered_integrity(self)

    current_system_sha256 = serialization.canonical_system_sha256
    current_topology_sha256 = serialization.canonical_topology_sha256
    current_coordinates_sha256 = serialization.canonical_coordinates_sha256

    def _cached_canonical_sha(kind: str, system, digest_fn) -> str:
        cache_key: tuple[str, str] | None = None
        if hasattr(system, "assert_integrity"):
            system.assert_integrity()
            cache_key = (kind, _registered_integrity(system))
            with _CANONICAL_SHA_CACHE_LOCK:
                cached = _CANONICAL_SHA_CACHE.get(cache_key)
                if cached is not None:
                    _CANONICAL_SHA_CACHE.move_to_end(cache_key)
                    return cached
        digest = digest_fn(system)
        if cache_key is not None:
            with _CANONICAL_SHA_CACHE_LOCK:
                _CANONICAL_SHA_CACHE[cache_key] = digest
                while len(_CANONICAL_SHA_CACHE) > _CANONICAL_SHA_CACHE_MAX:
                    _CANONICAL_SHA_CACHE.popitem(last=False)
        return digest

    from betelgeuze_engine_v2._numpy_molecular import serialization as fast_serialization

    def _run_fast_sha(fn, s) -> str:
        try:
            return fn(s)
        except fast_serialization.CanonicalSerializationError as exc:
            raise serialization.CanonicalSerializationError(str(exc)) from exc

    def canonical_system_sha256(system) -> str:
        return _cached_canonical_sha(
            "system",
            system,
            lambda s: _run_fast_sha(
                lambda x: hashlib.sha256(fast_serialization._fast_system_json_bytes(x)).hexdigest(),
                s,
            ),
        )

    def canonical_topology_sha256(system) -> str:
        return _cached_canonical_sha(
            "topology",
            system,
            lambda s: _run_fast_sha(
                lambda x: hashlib.sha256(
                    fast_serialization._fast_topology_json_str(x).encode("utf-8")
                ).hexdigest(),
                s,
            ),
        )

    def canonical_coordinates_sha256(system) -> str:
        return _cached_canonical_sha(
            "coordinates",
            system,
            lambda s: _run_fast_sha(
                lambda x: hashlib.sha256(
                    fast_serialization._fast_coordinates_json_str(x).encode("utf-8")
                ).hexdigest(),
                s,
            ),
        )

    from betelgeuze_engine_v2._array_backend import to_numpy as _to_numpy_coords

    def coordinates_np(self):
        return _to_numpy_coords(self.coordinates)

    models.AllAtomSystem.__post_init__ = system_post_init
    models.AllAtomSystem.assert_integrity = assert_integrity
    models.AllAtomSystem.integrity_sha256 = property(integrity_sha256)
    if not hasattr(models.AllAtomSystem, "coordinates_np"):
        models.AllAtomSystem.coordinates_np = property(coordinates_np)
    serialization.canonical_system_sha256 = canonical_system_sha256
    serialization.canonical_topology_sha256 = canonical_topology_sha256
    serialization.canonical_coordinates_sha256 = canonical_coordinates_sha256
    molecular_package.canonical_system_sha256 = canonical_system_sha256
    molecular_package.canonical_topology_sha256 = canonical_topology_sha256
    molecular_package.canonical_coordinates_sha256 = canonical_coordinates_sha256
    for loaded in tuple(sys.modules.values()):
        if loaded is None:
            continue
        if getattr(loaded, "canonical_system_sha256", None) is current_system_sha256:
            setattr(loaded, "canonical_system_sha256", canonical_system_sha256)
        if getattr(loaded, "canonical_topology_sha256", None) is current_topology_sha256:
            setattr(loaded, "canonical_topology_sha256", canonical_topology_sha256)
        if getattr(loaded, "canonical_coordinates_sha256", None) is current_coordinates_sha256:
            setattr(loaded, "canonical_coordinates_sha256", canonical_coordinates_sha256)

    receipt = hashlib.sha256(
        json.dumps(
            {
                "schema_id": STACK_ROUND3_INTEGRITY_COMPAT_SCHEMA_ID,
                "object_integrity_separate_from_canonical_validity": True,
                "invalid_systems_reach_structured_validation": True,
                "post_construction_mutation_rejected": True,
                "recursive_metadata_immutability_preserved": True,
                "integrity_metadata_external_to_dataclass_state": True,
                "chemistry_validated": False,
                "scientifically_validated": False,
                "claim_safe": False,
            },
            ensure_ascii=True,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
    ).hexdigest()
    setattr(sys, marker, receipt)
    return receipt


__all__ = [
    "STACK_ROUND3_INTEGRITY_COMPAT_SCHEMA_ID",
    "install_stack_round3_integrity_compat",
]
