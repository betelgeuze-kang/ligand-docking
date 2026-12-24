"""Canonical serialization and SHA-256 identities for Engine v2 molecular state."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import fields, is_dataclass
import hashlib
import json
from json.encoder import encode_basestring_ascii as _json_str
import math
import os
from pathlib import Path
import threading
from typing import Any, Mapping

import numpy as np

from .models import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    UnitCell,
)
from betelgeuze_engine_v2._array_backend import (
    is_tensor_like,
    is_torch_tensor,
    lazy_import_torch,
    tensor_dtype_name,
)

CANONICAL_SYSTEM_JSON_SCHEMA_ID = "betelgeuze.engine_v2_canonical_system/1.0.0"


class CanonicalSerializationError(ValueError):
    """Raised when a value cannot be represented without ambiguity."""


def _float_token(value: float, *, path: str) -> dict[str, str]:
    number = float(value)
    if not math.isfinite(number):
        raise CanonicalSerializationError(f"non-finite float at {path}")
    return {"$float_hex": number.hex()}


def _canonical_atom(atom: Atom, *, path: str) -> dict[str, Any]:
    pc = atom.partial_charge_e
    md = atom.mass_da
    occ = atom.occupancy
    bf = atom.b_factor
    meta = atom.metadata
    return {
        "index": atom.index,
        "name": atom.name,
        "element": atom.element,
        "atomic_number": atom.atomic_number,
        "residue_index": atom.residue_index,
        "formal_charge": atom.formal_charge,
        "partial_charge_e": None if pc is None else _float_token(pc, path=f"{path}.partial_charge_e"),
        "mass_da": None if md is None else _float_token(md, path=f"{path}.mass_da"),
        "isotope_mass_number": atom.isotope_mass_number,
        "serial": atom.serial,
        "altloc": atom.altloc,
        "occupancy": None if occ is None else _float_token(occ, path=f"{path}.occupancy"),
        "b_factor": None if bf is None else _float_token(bf, path=f"{path}.b_factor"),
        "aromatic": atom.aromatic,
        "stereo": atom.stereo,
        "metadata": {} if not meta else canonical_json_value(meta, path=f"{path}.metadata"),
    }


def _canonical_bond(bond: Bond, *, path: str) -> dict[str, Any]:
    meta = bond.metadata
    return {
        "index": bond.index,
        "atom_i": bond.atom_i,
        "atom_j": bond.atom_j,
        "order": _float_token(bond.order, path=f"{path}.order"),
        "aromatic": bond.aromatic,
        "stereo": bond.stereo,
        "source": bond.source,
        "metadata": {} if not meta else canonical_json_value(meta, path=f"{path}.metadata"),
    }


def _canonical_residue(res: Residue, *, path: str) -> dict[str, Any]:
    meta = res.metadata
    return {
        "index": res.index,
        "name": res.name,
        "chain_index": res.chain_index,
        "sequence_number": res.sequence_number,
        "atom_indices": list(res.atom_indices),
        "insertion_code": res.insertion_code,
        "entity_type": res.entity_type,
        "hetero": res.hetero,
        "metadata": {} if not meta else canonical_json_value(meta, path=f"{path}.metadata"),
    }


def _canonical_chain(ch: Chain, *, path: str) -> dict[str, Any]:
    meta = ch.metadata
    return {
        "index": ch.index,
        "chain_id": ch.chain_id,
        "residue_indices": list(ch.residue_indices),
        "entity_id": ch.entity_id,
        "metadata": {} if not meta else canonical_json_value(meta, path=f"{path}.metadata"),
    }


def canonical_json_value(value: Any, *, path: str = "$") -> Any:
    """Return a JSON-safe value with deterministic ordering and float encoding."""

    if value is None or isinstance(value, (bool, int, str)):
        return value
    t = type(value)
    if t is Atom:
        return _canonical_atom(value, path=path)
    if t is Bond:
        return _canonical_bond(value, path=path)
    if t is Residue:
        return _canonical_residue(value, path=path)
    if t is Chain:
        return _canonical_chain(value, path=path)
    if t is float or isinstance(value, float):
        return _float_token(value, path=path)
    if isinstance(value, Path):
        return {"$path": value.as_posix()}
    if is_tensor_like(value):
        if isinstance(value, np.ndarray):
            arr = np.ascontiguousarray(value)
            raw_vals = arr.reshape(-1).tolist()
            kind = arr.dtype.kind
            dtype_name = tensor_dtype_name(arr)
        else:
            detached = value.detach().cpu()
            raw_vals = detached.reshape(-1).tolist()
            kind = "b" if str(getattr(value, "dtype", "")) == "torch.bool" else (
                "f" if hasattr(value, "is_floating_point") and value.is_floating_point() else "i"
            )
            dtype_name = tensor_dtype_name(value)
        if kind == "b":
            data = [bool(item) for item in raw_vals]
        elif kind == "f":
            if not all(math.isfinite(float(item)) for item in raw_vals):
                for index, item in enumerate(raw_vals):
                    if not math.isfinite(float(item)):
                        raise CanonicalSerializationError(
                            f"non-finite float at {path}.values[{index}]"
                        )
            data = [{"$float_hex": float(item).hex()} for item in raw_vals]
        else:
            data = [int(item) for item in raw_vals]
        return {
            "$tensor": {
                "dtype": dtype_name,
                "shape": [int(size) for size in value.shape],
                "values": data,
            }
        }
    if is_dataclass(value):
        return {
            field.name: canonical_json_value(
                getattr(value, field.name),
                path=f"{path}.{field.name}",
            )
            for field in fields(value)
        }
    if isinstance(value, Mapping):
        normalized: dict[str, Any] = {}
        for key in sorted(value, key=lambda item: str(item)):
            text = str(key)
            if text in normalized:
                raise CanonicalSerializationError(
                    f"mapping keys collide after string conversion at {path}: {text!r}"
                )
            normalized[text] = canonical_json_value(value[key], path=f"{path}.{text}")
        return normalized
    if isinstance(value, (tuple, list)):
        if value:
            first_t = type(value[0])
            if first_t is Atom:
                return [_canonical_atom(item, path=f"{path}[{i}]") for i, item in enumerate(value)]
            if first_t is Bond:
                return [_canonical_bond(item, path=f"{path}[{i}]") for i, item in enumerate(value)]
            if first_t is Residue:
                return [_canonical_residue(item, path=f"{path}[{i}]") for i, item in enumerate(value)]
            if first_t is Chain:
                return [_canonical_chain(item, path=f"{path}[{i}]") for i, item in enumerate(value)]
        return [
            canonical_json_value(item, path=f"{path}[{index}]")
            for index, item in enumerate(value)
        ]
    raise CanonicalSerializationError(
        f"unsupported canonical value at {path}: {type(value).__name__}"
    )


def _flat_val_json(v: Any, *, path: str) -> str | None:
    if v is None:
        return "null"
    t = type(v)
    if t is str:
        return _json_str(v)
    if t is bool:
        return "true" if v else "false"
    if t is int:
        return str(v)
    if t is float:
        if not math.isfinite(v):
            raise CanonicalSerializationError(f"non-finite float at {path}")
        return f'{{"$float_hex":"{v.hex()}"}}'
    return None


def _canonical_meta_json_str(meta: Any, *, path: str) -> str:
    if not meta:
        return "{}"
    is_frozen = getattr(type(meta), "_BETELGEUZE_FROZEN", False)
    if is_frozen:
        cached = getattr(meta, "_bgz_canon_json", None)
        if cached is not None:
            return cached
    fast_parts: list[str] | None = []
    if len(meta) <= 16:
        try:
            items = sorted(meta.items())
        except TypeError:
            items = None
        if items is not None:
            for k, v in items:
                if type(k) is not str:
                    fast_parts = None
                    break
                if v is None:
                    vs = "null"
                else:
                    vt = type(v)
                    if vt is str:
                        vs = _json_str(v)
                    elif vt is bool:
                        vs = "true" if v else "false"
                    elif vt is int:
                        vs = str(v)
                    elif vt is float:
                        if not math.isfinite(v):
                            raise CanonicalSerializationError(f"non-finite float at {path}.{k}")
                        vs = f'{{"$float_hex":"{v.hex()}"}}'
                    else:
                        fast_parts = None
                        break
                fast_parts.append(f"{_json_str(k)}:{vs}")
        else:
            fast_parts = None
    else:
        fast_parts = None
    if fast_parts is not None:
        s = "{" + ",".join(fast_parts) + "}"
    else:
        s = json.dumps(
            canonical_json_value(meta, path=path),
            ensure_ascii=True,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    if is_frozen:
        try:
            object.__setattr__(meta, "_bgz_canon_json", s)
        except Exception:
            pass
    return s


def _opt_float_json(value: float | None, *, path: str) -> str:
    if value is None:
        return "null"
    number = float(value)
    if not math.isfinite(number):
        raise CanonicalSerializationError(f"non-finite float at {path}")
    return f'{{"$float_hex":"{number.hex()}"}}'


def _atom_json_str(atom: Atom, *, path: str) -> str:
    cached = getattr(atom, "_bgz_canon_json", None)
    if cached is not None:
        return cached
    bf = atom.b_factor
    md = atom.mass_da
    occ = atom.occupancy
    pc = atom.partial_charge_e
    iso = atom.isotope_mass_number
    ser_n = atom.serial
    isfinite = math.isfinite
    if bf is None:
        bf_s = "null"
    else:
        if not isfinite(bf):
            raise CanonicalSerializationError(f"non-finite float at {path}.b_factor")
        bf_s = f'{{"$float_hex":"{bf.hex()}"}}'
    if md is None:
        md_s = "null"
    else:
        if not isfinite(md):
            raise CanonicalSerializationError(f"non-finite float at {path}.mass_da")
        md_s = f'{{"$float_hex":"{md.hex()}"}}'
    if occ is None:
        occ_s = "null"
    else:
        if not isfinite(occ):
            raise CanonicalSerializationError(f"non-finite float at {path}.occupancy")
        occ_s = f'{{"$float_hex":"{occ.hex()}"}}'
    if pc is None:
        pc_s = "null"
    else:
        if not isfinite(pc):
            raise CanonicalSerializationError(f"non-finite float at {path}.partial_charge_e")
        pc_s = f'{{"$float_hex":"{pc.hex()}"}}'
    s = (
        f'{{"altloc":{_json_str(atom.altloc)},"aromatic":{"true" if atom.aromatic else "false"},'
        f'"atomic_number":{atom.atomic_number},"b_factor":{bf_s},'
        f'"element":{_json_str(atom.element)},"formal_charge":{atom.formal_charge},'
        f'"index":{atom.index},"isotope_mass_number":{"null" if iso is None else iso},'
        f'"mass_da":{md_s},"metadata":{_canonical_meta_json_str(atom.metadata, path=f"{path}.metadata")},'
        f'"name":{_json_str(atom.name)},"occupancy":{occ_s},'
        f'"partial_charge_e":{pc_s},"residue_index":{atom.residue_index},'
        f'"serial":{"null" if ser_n is None else ser_n},"stereo":{_json_str(atom.stereo)}}}'
    )
    if getattr(type(atom.metadata), "_BETELGEUZE_FROZEN", False):
        try:
            object.__setattr__(atom, "_bgz_canon_json", s)
        except Exception:
            pass
    return s


def _bond_json_str(bond: Bond, *, path: str) -> str:
    return (
        '{"aromatic":' + ("true" if bond.aromatic else "false")
        + ',"atom_i":' + str(bond.atom_i)
        + ',"atom_j":' + str(bond.atom_j)
        + ',"index":' + str(bond.index)
        + ',"metadata":' + _canonical_meta_json_str(bond.metadata, path=f"{path}.metadata")
        + ',"order":' + _opt_float_json(bond.order, path=f"{path}.order")
        + ',"source":' + _json_str(bond.source)
        + ',"stereo":' + _json_str(bond.stereo)
        + '}'
    )


def _residue_json_str(res: Residue, *, path: str) -> str:
    return (
        '{"atom_indices":[' + ",".join(str(i) for i in res.atom_indices) + ']'
        + ',"chain_index":' + str(res.chain_index)
        + ',"entity_type":' + _json_str(res.entity_type)
        + ',"hetero":' + ("true" if res.hetero else "false")
        + ',"index":' + str(res.index)
        + ',"insertion_code":' + _json_str(res.insertion_code)
        + ',"metadata":' + _canonical_meta_json_str(res.metadata, path=f"{path}.metadata")
        + ',"name":' + _json_str(res.name)
        + ',"sequence_number":' + str(res.sequence_number)
        + '}'
    )


def _chain_json_str(ch: Chain, *, path: str) -> str:
    return (
        '{"chain_id":' + _json_str(ch.chain_id)
        + ',"entity_id":' + _json_str(ch.entity_id)
        + ',"index":' + str(ch.index)
        + ',"metadata":' + _canonical_meta_json_str(ch.metadata, path=f"{path}.metadata")
        + ',"residue_indices":[' + ",".join(str(i) for i in ch.residue_indices) + ']'
        + '}'
    )


_TENSOR_JSON_LOCK = threading.RLock()
_TENSOR_JSON_CACHE: OrderedDict[tuple[str, tuple[int, ...], str], str] = OrderedDict()
_TENSOR_JSON_CACHE_MAX = 32


def _tensor_json_str(value: Any, *, path: str) -> str:
    dtype_s = tensor_dtype_name(value)
    shape_t = tuple(int(s) for s in value.shape)
    if isinstance(value, np.ndarray):
        t_cpu_np = np.ascontiguousarray(value)
        raw_vals = t_cpu_np.reshape(-1).tolist()
        raw_bytes = t_cpu_np.tobytes()
        kind = t_cpu_np.dtype.kind
    else:
        t_cpu = value.detach().cpu().contiguous()
        raw_vals = t_cpu.reshape(-1).tolist()
        raw_bytes = t_cpu.numpy().tobytes()
        kind = "b" if str(getattr(value, "dtype", "")) == "torch.bool" else (
            "f" if hasattr(value, "is_floating_point") and value.is_floating_point() else "i"
        )
    if kind == "f" and not all(math.isfinite(float(item)) for item in raw_vals):
        for index, item in enumerate(raw_vals):
            if not math.isfinite(float(item)):
                raise CanonicalSerializationError(
                    f"non-finite float at {path}.values[{index}]"
                )
    byte_key = (dtype_s, shape_t, hashlib.sha256(raw_bytes).hexdigest())
    with _TENSOR_JSON_LOCK:
        cached = _TENSOR_JSON_CACHE.get(byte_key)
        if cached is not None:
            _TENSOR_JSON_CACHE.move_to_end(byte_key)
            return cached
    shape_s = ",".join(str(s) for s in shape_t)
    if kind == "i":
        vals_s = ",".join(str(x) for x in raw_vals)
    elif kind == "b":
        vals_s = ",".join("true" if x else "false" for x in raw_vals)
    else:
        vals_s = ",".join(f'{{"$float_hex":"{float(item).hex()}"}}' for item in raw_vals)
    res = f'{{"$tensor":{{"dtype":{_json_str(dtype_s)},"shape":[{shape_s}],"values":[{vals_s}]}}}}'
    with _TENSOR_JSON_LOCK:
        _TENSOR_JSON_CACHE[byte_key] = res
        while len(_TENSOR_JSON_CACHE) > _TENSOR_JSON_CACHE_MAX:
            _TENSOR_JSON_CACHE.popitem(last=False)
    return res


def _fast_topology_json_str(system: AllAtomSystem, *, path: str = "$") -> str:
    atoms_s = ",".join(_atom_json_str(a, path=f"{path}.atoms[{i}]") for i, a in enumerate(system.atoms))
    bonds_s = ",".join(_bond_json_str(b, path=f"{path}.bonds[{i}]") for i, b in enumerate(system.bonds))
    chains_s = ",".join(_chain_json_str(c, path=f"{path}.chains[{i}]") for i, c in enumerate(system.chains))
    residues_s = ",".join(_residue_json_str(r, path=f"{path}.residues[{i}]") for i, r in enumerate(system.residues))
    cell_per = "null" if system.cell is None else "[" + ",".join("true" if b else "false" for b in system.cell.periodic) + "]"
    meta_s = _canonical_meta_json_str(system.metadata, path=f"{path}.metadata")
    prov = system.provenance
    source_s = (
        '{"format":' + _json_str(prov.source_format)
        + ',"id":' + _json_str(prov.source_id)
        + ',"parser_name":' + _json_str(prov.parser_name)
        + ',"parser_version":' + _json_str(prov.parser_version)
        + ',"sha256":' + _json_str(prov.source_sha256)
        + '}'
    )
    return (
        '{"atoms":[' + atoms_s + ']'
        + ',"bonds":[' + bonds_s + ']'
        + ',"cell_periodic":' + cell_per
        + ',"chains":[' + chains_s + ']'
        + ',"coordinate_unit":' + _json_str(system.coordinate_unit)
        + ',"metadata":' + meta_s
        + ',"residues":[' + residues_s + ']'
        + ',"schema_id":' + _json_str(system.schema_id)
        + ',"source":' + source_s
        + ',"system_id":' + _json_str(system.system_id)
        + '}'
    )


def _fast_coordinates_json_str(system: AllAtomSystem, *, path: str = "$") -> str:
    cell_per = "null" if system.cell is None else "[" + ",".join("true" if b else "false" for b in system.cell.periodic) + "]"
    cell_vec = "null" if system.cell is None else _tensor_json_str(system.cell.vectors, path=f"{path}.cell_vectors")
    coords_s = _tensor_json_str(system.coordinates, path=f"{path}.coordinates")
    return (
        '{"cell_periodic":' + cell_per
        + ',"cell_vectors":' + cell_vec
        + ',"coordinate_unit":' + _json_str(system.coordinate_unit)
        + ',"coordinates":' + coords_s
        + '}'
    )


def _fast_system_json_bytes(system: AllAtomSystem) -> bytes:
    coords_s = _fast_coordinates_json_str(system, path="$.coordinates")
    prov_s = json.dumps(
        canonical_json_value(system.provenance, path="$.provenance"),
        ensure_ascii=True,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    topo_s = _fast_topology_json_str(system, path="$.topology")
    return (
        '{"coordinates":' + coords_s
        + ',"provenance":' + prov_s
        + ',"topology":' + topo_s
        + '}'
    ).encode("utf-8")


def canonical_json_bytes(value: Any) -> bytes:
    normalized = canonical_json_value(value)
    return json.dumps(
        normalized,
        ensure_ascii=True,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def sha256_canonical(value: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def canonical_topology_payload(system: AllAtomSystem) -> dict[str, Any]:
    """Return the coordinate-independent topology and provenance-source payload."""

    return {
        "schema_id": system.schema_id,
        "system_id": system.system_id,
        "coordinate_unit": system.coordinate_unit,
        "atoms": system.atoms,
        "bonds": system.bonds,
        "residues": system.residues,
        "chains": system.chains,
        "cell_periodic": None if system.cell is None else system.cell.periodic,
        "metadata": system.metadata,
        "source": {
            "format": system.provenance.source_format,
            "id": system.provenance.source_id,
            "sha256": system.provenance.source_sha256,
            "parser_name": system.provenance.parser_name,
            "parser_version": system.provenance.parser_version,
        },
    }


def canonical_coordinates_payload(system: AllAtomSystem) -> dict[str, Any]:
    return {
        "coordinate_unit": system.coordinate_unit,
        "coordinates": system.coordinates,
        "cell_vectors": None if system.cell is None else system.cell.vectors,
        "cell_periodic": None if system.cell is None else system.cell.periodic,
    }


def canonical_system_payload(system: AllAtomSystem) -> dict[str, Any]:
    return {
        "topology": canonical_topology_payload(system),
        "coordinates": canonical_coordinates_payload(system),
        "provenance": system.provenance,
    }


def canonical_topology_sha256(system: AllAtomSystem) -> str:
    return hashlib.sha256(_fast_topology_json_str(system).encode("utf-8")).hexdigest()


def canonical_coordinates_sha256(system: AllAtomSystem) -> str:
    return hashlib.sha256(_fast_coordinates_json_str(system).encode("utf-8")).hexdigest()


def canonical_system_sha256(system: AllAtomSystem) -> str:
    return hashlib.sha256(_fast_system_json_bytes(system)).hexdigest()


def canonical_system_document(system: AllAtomSystem) -> dict[str, Any]:
    """Return a self-verifying canonical JSON document for one molecular system."""

    payload = canonical_system_payload(system)
    return {
        "schema_id": CANONICAL_SYSTEM_JSON_SCHEMA_ID,
        "system_sha256": sha256_canonical(payload),
        "system": payload,
    }


def canonical_system_json_bytes(system: AllAtomSystem) -> bytes:
    return canonical_json_bytes(canonical_system_document(system))


def _torch_dtype(name: str):
    torch = lazy_import_torch()
    value = getattr(torch, str(name), None)
    if not isinstance(value, torch.dtype):
        raise CanonicalSerializationError(f"unsupported tensor dtype {name!r}")
    return value


def _decode_canonical_value(value: Any, *, path: str = "$") -> Any:
    if isinstance(value, list):
        return [_decode_canonical_value(item, path=f"{path}[{index}]") for index, item in enumerate(value)]
    if not isinstance(value, dict):
        return value
    if set(value) == {"$float_hex"}:
        try:
            number = float.fromhex(str(value["$float_hex"]))
        except (TypeError, ValueError) as exc:
            raise CanonicalSerializationError(f"invalid hexadecimal float at {path}") from exc
        if not math.isfinite(number):
            raise CanonicalSerializationError(f"non-finite decoded float at {path}")
        return number
    if set(value) == {"$path"}:
        return str(value["$path"])
    if set(value) == {"$tensor"}:
        tensor_payload = value["$tensor"]
        if not isinstance(tensor_payload, dict):
            raise CanonicalSerializationError(f"invalid tensor payload at {path}")
        try:
            dtype_name = str(tensor_payload["dtype"])
            shape = tuple(int(size) for size in tensor_payload["shape"])
            raw_values = tensor_payload["values"]
        except (KeyError, TypeError, ValueError) as exc:
            raise CanonicalSerializationError(f"invalid tensor metadata at {path}") from exc
        if any(size < 0 for size in shape) or not isinstance(raw_values, list):
            raise CanonicalSerializationError(f"invalid tensor shape or values at {path}")
        decoded_values = [
            _decode_canonical_value(item, path=f"{path}.values[{index}]")
            for index, item in enumerate(raw_values)
        ]
        expected = math.prod(shape)
        if len(decoded_values) != expected:
            raise CanonicalSerializationError(
                f"tensor value count mismatch at {path}: expected {expected}, got {len(decoded_values)}"
            )
        try:
            dtype = _torch_dtype(dtype_name)
            torch = lazy_import_torch()
            return torch.tensor(decoded_values, dtype=dtype).reshape(shape)
        except (TypeError, RuntimeError, ValueError) as exc:
            raise CanonicalSerializationError(f"invalid tensor values at {path}") from exc
    return {
        str(key): _decode_canonical_value(item, path=f"{path}.{key}")
        for key, item in value.items()
    }


def _require_mapping(value: Any, *, path: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise CanonicalSerializationError(f"expected mapping at {path}")
    return value


def _construct_system(payload: Mapping[str, Any], *, device: Any) -> AllAtomSystem:
    topology = _require_mapping(payload.get("topology"), path="$.system.topology")
    coordinate_payload = _require_mapping(payload.get("coordinates"), path="$.system.coordinates")
    provenance_payload = _require_mapping(payload.get("provenance"), path="$.system.provenance")

    coordinates = coordinate_payload.get("coordinates")
    if coordinates is None or not is_torch_tensor(coordinates):
        raise CanonicalSerializationError("canonical system coordinates are not a tensor")
    coordinates = coordinates.to(device=device)
    cell_vectors = coordinate_payload.get("cell_vectors")
    periodic = coordinate_payload.get("cell_periodic")
    cell = None
    if cell_vectors is not None:
        if not is_torch_tensor(cell_vectors):
            raise CanonicalSerializationError("canonical cell vectors are not a tensor")
        if not isinstance(periodic, list) or len(periodic) != 3:
            raise CanonicalSerializationError("canonical cell periodic flags are missing")
        periodic_flags = (bool(periodic[0]), bool(periodic[1]), bool(periodic[2]))
        cell = UnitCell(
            vectors=cell_vectors.to(device=device, dtype=coordinates.dtype),
            periodic=periodic_flags,
        )

    atoms = tuple(Atom(**dict(row)) for row in topology.get("atoms", ()))
    bonds = tuple(Bond(**dict(row)) for row in topology.get("bonds", ()))
    residues = tuple(
        Residue(
            **{
                **dict(row),
                "atom_indices": tuple(row.get("atom_indices", ())),
            }
        )
        for row in topology.get("residues", ())
    )
    chains = tuple(
        Chain(
            **{
                **dict(row),
                "residue_indices": tuple(row.get("residue_indices", ())),
            }
        )
        for row in topology.get("chains", ())
    )
    provenance = StructureProvenance(
        **{
            **dict(provenance_payload),
            "operations": tuple(provenance_payload.get("operations", ())),
            "parent_sha256": tuple(provenance_payload.get("parent_sha256", ())),
        }
    )
    return AllAtomSystem(
        system_id=str(topology.get("system_id", "")),
        atoms=atoms,
        bonds=bonds,
        residues=residues,
        chains=chains,
        coordinates=coordinates,
        provenance=provenance,
        cell=cell,
        coordinate_unit=str(topology.get("coordinate_unit", "angstrom")),
        metadata=dict(topology.get("metadata", {})),
        schema_id=str(topology.get("schema_id", "")),
    )


def all_atom_system_from_canonical_json(
    source: str | bytes,
    *,
    device: Any = "cpu",
) -> AllAtomSystem:
    """Load and verify one canonical Engine v2 system JSON document."""

    raw = source.encode("utf-8") if isinstance(source, str) else source
    if not isinstance(raw, bytes):
        raise TypeError("canonical system source must be str or bytes")
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CanonicalSerializationError("canonical system document must be UTF-8 JSON") from exc
    decoded = _decode_canonical_value(document)
    mapping = _require_mapping(decoded, path="$")
    if mapping.get("schema_id") != CANONICAL_SYSTEM_JSON_SCHEMA_ID:
        raise CanonicalSerializationError("unsupported canonical system JSON schema")
    payload = _require_mapping(mapping.get("system"), path="$.system")
    expected_digest = str(mapping.get("system_sha256", ""))
    actual_digest = sha256_canonical(payload)
    if expected_digest != actual_digest:
        raise CanonicalSerializationError("canonical system SHA-256 mismatch")
    system = _construct_system(payload, device=device)
    if canonical_system_sha256(system) != expected_digest:
        raise CanonicalSerializationError("reconstructed system identity does not match document")
    return system


def write_canonical_system_json(system: AllAtomSystem, path: str | Path) -> Path:
    """Atomically write one canonical system document."""

    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp-{os.getpid()}")
    temporary.write_bytes(canonical_system_json_bytes(system) + b"\n")
    os.replace(temporary, output)
    return output


__all__ = [
    "CANONICAL_SYSTEM_JSON_SCHEMA_ID",
    "CanonicalSerializationError",
    "all_atom_system_from_canonical_json",
    "canonical_coordinates_payload",
    "canonical_coordinates_sha256",
    "canonical_json_bytes",
    "canonical_json_value",
    "canonical_system_document",
    "canonical_system_json_bytes",
    "canonical_system_payload",
    "canonical_system_sha256",
    "canonical_topology_payload",
    "canonical_topology_sha256",
    "sha256_canonical",
    "write_canonical_system_json",
]
