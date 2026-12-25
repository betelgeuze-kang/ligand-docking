"""Bounded strict mmCIF receptor parser for the Engine v2 canonical state.

The parser consumes one coordinate model from the ``_atom_site`` loop of a
single mmCIF data block via :mod:`betelgeuze_engine_v2.molecular.mmcif_syntax`.
It supports the repository's minimal ``mini_protein.cif`` fixture columns and
standard PDBx/RCSB columns (auth fallbacks, altloc, occupancy, B-factor,
formal charge and insertion code).  It never infers bonds, hydrogens,
protonation or chemistry validation; ``_struct_conn`` connectivity is rejected
by default or explicitly recorded without fabricating canonical bonds.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import importlib.util
import math
from pathlib import Path
import sys
from typing import Any, Literal, Mapping

import numpy as np

from betelgeuze_engine_v2._numpy_molecular import (
    _ATOMIC_NUMBER_BY_SYMBOL,
    AllAtomSystem,
    Atom,
    Chain,
    Residue,
    StructureProvenance,
    atomic_number_for_element,
    require_valid_all_atom_system,
)
from betelgeuze_engine_v2._array_backend import FrozenDictCompat, lazy_import_torch
MMCIF_RECEPTOR_PARSER_NAME = "betelgeuze_engine_v2.strict_mmcif_receptor"
MMCIF_RECEPTOR_PARSER_VERSION = "1.0.0"


class MMCIFParseError(ValueError):
    """Input is outside the supported bounded mmCIF receptor subset."""


# Both spellings are exported so callers can use either natural error name.
MMCIFReceptorParseError = MMCIFParseError


@dataclass(frozen=True)
class MMCIFReceptorParserLimits:
    max_bytes: int = 8 * 1024 * 1024
    max_atoms: int = 100_000
    max_residues: int = 100_000

    def __post_init__(self) -> None:
        if min(self.max_atoms, self.max_residues, self.max_bytes) < 1:
            raise ValueError("all mmCIF receptor parser limits must be positive")


_MISSING_MARKERS = frozenset({".", "?"})
_ALTLOC_POLICIES = frozenset({"reject", "first", "highest_occupancy"})
_CONNECTIVITY_POLICIES = frozenset(
    {"reject_unrepresented", "record_unrepresented"}
)


_MMCIF_SYNTAX_MODULE: Any = None


def _load_mmcif_syntax() -> Any:
    """Load the shared CIF lexer without executing the torch-importing package init."""

    global _MMCIF_SYNTAX_MODULE
    canonical_name = "betelgeuze_engine_v2.molecular.mmcif_syntax"
    existing = sys.modules.get(canonical_name)
    if existing is not None:
        return existing
    if _MMCIF_SYNTAX_MODULE is not None:
        return _MMCIF_SYNTAX_MODULE
    module_name = "betelgeuze_engine_v2._mmcif_syntax_lexer"
    syntax_path = (
        Path(__file__).resolve().parents[1] / "molecular" / "mmcif_syntax.py"
    )
    spec = importlib.util.spec_from_file_location(module_name, syntax_path)
    if spec is None or spec.loader is None:
        raise MMCIFParseError("unable to load betelgeuze_engine_v2.molecular.mmcif_syntax")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    _MMCIF_SYNTAX_MODULE = module
    return module


def _source_text(
    source: str | bytes, limits: MMCIFReceptorParserLimits
) -> tuple[bytes, str]:
    if isinstance(source, str):
        raw = source.encode("utf-8")
    elif isinstance(source, bytes):
        raw = source
    else:
        raise TypeError("mmCIF receptor source must be str or bytes")
    if len(raw) > limits.max_bytes:
        raise MMCIFParseError("mmCIF input exceeds max_bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MMCIFParseError("mmCIF input must be UTF-8 text") from exc
    return raw, text


def _is_missing(token: Any) -> bool:
    if token is None:
        return True
    if token.quoted:
        return False
    return token.value.strip() in _MISSING_MARKERS


def _optional_text(token: Any) -> str | None:
    if _is_missing(token):
        return None
    assert token is not None
    value = token.value.strip()
    return value or None


def _required_text(
    token: Any,
    *,
    field_name: str,
    row_number: int,
) -> str:
    value = _optional_text(token)
    if value is None:
        raise MMCIFParseError(
            f"missing required mmCIF field {field_name} in _atom_site row {row_number}"
        )
    return value


def _required_int(
    token: Any,
    *,
    field_name: str,
    row_number: int,
) -> int:
    text = _required_text(token, field_name=field_name, row_number=row_number)
    try:
        value = int(text)
    except ValueError as exc:
        raise MMCIFParseError(
            f"invalid integer mmCIF field {field_name}={text!r} in row {row_number}"
        ) from exc
    return value


def _required_float(
    token: Any,
    *,
    field_name: str,
    row_number: int,
) -> float:
    text = _required_text(token, field_name=field_name, row_number=row_number)
    try:
        value = float(text)
    except ValueError as exc:
        raise MMCIFParseError(
            f"invalid float mmCIF field {field_name}={text!r} in row {row_number}"
        ) from exc
    if not math.isfinite(value):
        raise MMCIFParseError(
            f"non-finite mmCIF field {field_name}={text!r} in row {row_number}"
        )
    return value


def _optional_float(
    token: Any,
    *,
    field_name: str,
    row_number: int,
) -> float | None:
    if _is_missing(token):
        return None
    assert token is not None
    text = token.value.strip()
    try:
        value = float(text)
    except ValueError as exc:
        raise MMCIFParseError(
            f"invalid float mmCIF field {field_name}={text!r} in row {row_number}"
        ) from exc
    if not math.isfinite(value):
        raise MMCIFParseError(
            f"non-finite mmCIF field {field_name}={text!r} in row {row_number}"
        )
    return value


def _optional_formal_charge(
    token: Any,
    *,
    field_name: str,
    row_number: int,
) -> int:
    if _is_missing(token):
        return 0
    assert token is not None
    text = token.value.strip()
    try:
        return int(text)
    except ValueError as exc:
        raise MMCIFParseError(
            f"invalid formal charge mmCIF field {field_name}={text!r} "
            f"in row {row_number}"
        ) from exc


def _atomic_number(element: str, *, row_number: int) -> int:
    number = _ATOMIC_NUMBER_BY_SYMBOL.get(element)
    if number is None:
        number = atomic_number_for_element(element)
    if number == 0:
        raise MMCIFParseError(
            f"unsupported or missing element {element!r} in _atom_site row {row_number}"
        )
    return number


def _pick_text(
    row: tuple[Any, ...],
    primary: int | None,
    fallback: int | None,
    *,
    field_name: str,
    row_number: int,
) -> str:
    primary_token = row[primary] if primary is not None else None
    if not _is_missing(primary_token):
        return _required_text(
            primary_token, field_name=field_name, row_number=row_number
        )
    fallback_token = row[fallback] if fallback is not None else None
    if not _is_missing(fallback_token):
        return _required_text(
            fallback_token, field_name=field_name, row_number=row_number
        )
    raise MMCIFParseError(
        f"missing required mmCIF field {field_name} in _atom_site row {row_number}"
    )


def _pick_int(
    row: tuple[Any, ...],
    primary: int | None,
    fallback: int | None,
    *,
    field_name: str,
    row_number: int,
) -> int:
    primary_token = row[primary] if primary is not None else None
    if not _is_missing(primary_token):
        return _required_int(
            primary_token, field_name=field_name, row_number=row_number
        )
    fallback_token = row[fallback] if fallback is not None else None
    if not _is_missing(fallback_token):
        return _required_int(
            fallback_token, field_name=field_name, row_number=row_number
        )
    raise MMCIFParseError(
        f"missing required mmCIF field {field_name} in _atom_site row {row_number}"
    )


def _struct_conn_counts(loops: tuple[Any, ...]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for loop in loops:
        categories = {
            tag.split(".", 1)[0] for tag in loop.tags if "." in tag
        }
        if "_struct_conn" in categories:
            counts["struct_conn"] += len(loop.rows)
    return dict(sorted(counts.items()))


def parse_mmcif_receptor(
    text: str | bytes,
    *,
    source_id: str = "",
    limits: MMCIFReceptorParserLimits | None = None,
    dtype: Any = None,
    device: Any = "cpu",
    backend: Literal["numpy", "torch"] = "numpy",
    altloc_policy: Literal[
        "reject", "first", "highest_occupancy"
    ] = "reject",
    connectivity_policy: Literal[
        "reject_unrepresented", "record_unrepresented"
    ] = "reject_unrepresented",
    model_number: int | None = None,
    keep_binding_waters: bool = False,
) -> AllAtomSystem:
    """Parse one bounded mmCIF coordinate model into a canonical system.

    Canonical identity uses ``label_*`` fields with ``auth_*`` fallback
    (``label_atom_id``/``auth_atom_id``, ``label_comp_id``/``auth_comp_id``,
    ``label_asym_id``/``auth_asym_id`` and ``label_seq_id``/``auth_seq_id``).
    Missing mmCIF markers (``.``/``?``) select the fallback.  ``label_alt_id``
    is resolved under ``altloc_policy`` by
    ``(chain, residue key, atom name)``, always preferring a blank altloc;
    ``reject`` (default) fails closed on any non-blank altloc.  ``first`` picks
    the earliest source row, ``highest_occupancy`` picks the largest occupancy
    then lexicographically smallest altloc then source order.  Selected atoms
    retain their chosen altloc label.

    All rows must belong to one model unless ``model_number`` explicitly
    selects a model.  ``_struct_conn`` records are rejected by default; with
    ``connectivity_policy="record_unrepresented"`` their count is recorded in
    metadata without fabricating bonds.  The parser never makes chemistry or
    scientific validation claims.
    """

    parser_limits = limits or MMCIFReceptorParserLimits()
    if altloc_policy not in _ALTLOC_POLICIES:
        raise ValueError("unsupported mmCIF altloc_policy")
    if connectivity_policy not in _CONNECTIVITY_POLICIES:
        raise ValueError("unsupported mmCIF connectivity_policy")
    if backend not in {"numpy", "torch"}:
        raise ValueError("unsupported coordinate backend")
    if not isinstance(keep_binding_waters, bool):
        raise ValueError("keep_binding_waters must be a bool")
    if model_number is not None:
        if (
            not isinstance(model_number, int)
            or isinstance(model_number, bool)
            or model_number < 1
        ):
            raise ValueError("model_number must be a positive integer or None")
    if backend == "torch":
        torch = lazy_import_torch()
        from betelgeuze_engine_v2.molecular import (
            AllAtomSystem as _AllAtomSystem,
            Atom as _Atom,
            Chain as _Chain,
            Residue as _Residue,
            StructureProvenance as _StructureProvenance,
            require_valid_all_atom_system as _require_valid_all_atom_system,
        )
        from betelgeuze_engine_v2.stack_round3_list_compat import FrozenDict

        resolved_dtype = torch.float64 if dtype is None else dtype
        resolved_device = "cpu" if device is None else device
        if resolved_dtype not in (torch.float32, torch.float64):
            raise TypeError("mmCIF receptor parser supports float32 or float64 coordinates")
        meta_factory = FrozenDict
    else:
        _AllAtomSystem = AllAtomSystem
        _Atom = Atom
        _Chain = Chain
        _Residue = Residue
        _StructureProvenance = StructureProvenance
        _require_valid_all_atom_system = require_valid_all_atom_system
        resolved_dtype = np.float64 if dtype is None else np.dtype(dtype)
        resolved_device = None
        if resolved_dtype not in (np.dtype(np.float32), np.dtype(np.float64)):
            raise TypeError("mmCIF receptor parser supports float32 or float64 coordinates")
        meta_factory = FrozenDictCompat

    raw, source_text = _source_text(text, parser_limits)
    syntax = _load_mmcif_syntax()
    try:
        block = syntax.parse_cif_block(source_text)
    except syntax.CifSyntaxError as exc:
        if getattr(exc, "code", "") == "empty_loop":
            raise MMCIFParseError(
                f"mmCIF _atom_site loop is empty or malformed: {exc}"
            ) from exc
        raise MMCIFParseError(f"invalid mmCIF syntax: {exc}") from exc

    atom_site_loops = [
        loop
        for loop in block.loops
        if any(tag.startswith("_atom_site.") for tag in loop.tags)
    ]
    if not atom_site_loops:
        raise MMCIFParseError("mmCIF input contains no _atom_site loop")
    if len(atom_site_loops) > 1:
        raise MMCIFParseError("multiple _atom_site loops are not supported")
    atom_loop = atom_site_loops[0]
    if any(not tag.startswith("_atom_site.") for tag in atom_loop.tags):
        raise MMCIFParseError(
            "the _atom_site loop must contain only _atom_site data names"
        )
    if any(tag.startswith("_atom_site.") for tag in block.scalar_values):
        raise MMCIFParseError(
            "scalar _atom_site fields are not supported; use the _atom_site loop"
        )
    if not atom_loop.rows:
        raise MMCIFParseError("mmCIF _atom_site loop is empty")
    if len(atom_loop.rows) > parser_limits.max_atoms:
        raise MMCIFParseError("mmCIF atom count exceeds max_atoms")

    index_by_tag = {tag: index for index, tag in enumerate(atom_loop.tags)}
    group_index = index_by_tag.get("_atom_site.group_pdb")
    id_index = index_by_tag.get("_atom_site.id")
    element_index = index_by_tag.get("_atom_site.type_symbol")
    x_index = index_by_tag.get("_atom_site.cartn_x")
    y_index = index_by_tag.get("_atom_site.cartn_y")
    z_index = index_by_tag.get("_atom_site.cartn_z")
    missing_columns = [
        name
        for name, index in (
            ("_atom_site.group_pdb", group_index),
            ("_atom_site.id", id_index),
            ("_atom_site.type_symbol", element_index),
            ("_atom_site.cartn_x", x_index),
            ("_atom_site.cartn_y", y_index),
            ("_atom_site.cartn_z", z_index),
        )
        if index is None
    ]
    if missing_columns:
        raise MMCIFParseError(
            "missing required _atom_site columns: " + ", ".join(missing_columns)
        )
    assert (
        group_index is not None
        and id_index is not None
        and element_index is not None
        and x_index is not None
        and y_index is not None
        and z_index is not None
    )
    label_atom_index = index_by_tag.get("_atom_site.label_atom_id")
    auth_atom_index = index_by_tag.get("_atom_site.auth_atom_id")
    label_comp_index = index_by_tag.get("_atom_site.label_comp_id")
    auth_comp_index = index_by_tag.get("_atom_site.auth_comp_id")
    label_asym_index = index_by_tag.get("_atom_site.label_asym_id")
    auth_asym_index = index_by_tag.get("_atom_site.auth_asym_id")
    label_seq_index = index_by_tag.get("_atom_site.label_seq_id")
    auth_seq_index = index_by_tag.get("_atom_site.auth_seq_id")
    if label_atom_index is None and auth_atom_index is None:
        raise MMCIFParseError(
            "missing required _atom_site columns: label_atom_id or auth_atom_id"
        )
    if label_comp_index is None and auth_comp_index is None:
        raise MMCIFParseError(
            "missing required _atom_site columns: label_comp_id or auth_comp_id"
        )
    if label_asym_index is None and auth_asym_index is None:
        raise MMCIFParseError(
            "missing required _atom_site columns: label_asym_id or auth_asym_id"
        )
    if label_seq_index is None and auth_seq_index is None:
        raise MMCIFParseError(
            "missing required _atom_site columns: label_seq_id or auth_seq_id"
        )
    altloc_index = index_by_tag.get("_atom_site.label_alt_id")
    occupancy_index = index_by_tag.get("_atom_site.occupancy")
    b_factor_index = index_by_tag.get("_atom_site.b_iso_or_equiv")
    insertion_index = index_by_tag.get("_atom_site.pdbx_pdb_ins_code")
    pdbx_charge_index = index_by_tag.get("_atom_site.pdbx_formal_charge")
    legacy_charge_index = index_by_tag.get("_atom_site.charge")
    model_index = index_by_tag.get("_atom_site.pdbx_pdb_model_num")

    struct_conn_counts = _struct_conn_counts(block.loops)
    if struct_conn_counts and connectivity_policy == "reject_unrepresented":
        details = ", ".join(
            f"{name}={count}" for name, count in struct_conn_counts.items()
        )
        raise MMCIFParseError(
            "mmCIF connectivity records (_struct_conn) cannot be represented by "
            f"the bounded receptor parser: {details}; use "
            "connectivity_policy='record_unrepresented'"
        )

    records: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for row_number, row in enumerate(atom_loop.rows, start=1):
        record_type = _required_text(
            row[group_index],
            field_name="_atom_site.group_PDB",
            row_number=row_number,
        ).upper()
        if record_type not in {"ATOM", "HETATM"}:
            raise MMCIFParseError(
                f"unsupported _atom_site.group_PDB {record_type!r} in row {row_number}"
            )
        serial = _required_int(
            row[id_index],
            field_name="_atom_site.id",
            row_number=row_number,
        )
        if serial < 1:
            raise MMCIFParseError(
                f"_atom_site.id must be a positive integer in row {row_number}"
            )
        if serial in seen_ids:
            raise MMCIFParseError(
                f"duplicate _atom_site.id {serial} in row {row_number}"
            )
        seen_ids.add(serial)
        element = _required_text(
            row[element_index],
            field_name="_atom_site.type_symbol",
            row_number=row_number,
        )
        atomic_number = _atomic_number(element, row_number=row_number)
        atom_name = _pick_text(
            row,
            label_atom_index,
            auth_atom_index,
            field_name="_atom_site.label_atom_id/auth_atom_id",
            row_number=row_number,
        )
        residue_name = _pick_text(
            row,
            label_comp_index,
            auth_comp_index,
            field_name="_atom_site.label_comp_id/auth_comp_id",
            row_number=row_number,
        ).upper()
        chain_id = _pick_text(
            row,
            label_asym_index,
            auth_asym_index,
            field_name="_atom_site.label_asym_id/auth_asym_id",
            row_number=row_number,
        )
        sequence_number = _pick_int(
            row,
            label_seq_index,
            auth_seq_index,
            field_name="_atom_site.label_seq_id/auth_seq_id",
            row_number=row_number,
        )
        x = _required_float(
            row[x_index],
            field_name="_atom_site.Cartn_x",
            row_number=row_number,
        )
        y = _required_float(
            row[y_index],
            field_name="_atom_site.Cartn_y",
            row_number=row_number,
        )
        z = _required_float(
            row[z_index],
            field_name="_atom_site.Cartn_z",
            row_number=row_number,
        )
        altloc = (
            _optional_text(row[altloc_index])
            if altloc_index is not None
            else None
        ) or ""
        occupancy = (
            _optional_float(
                row[occupancy_index],
                field_name="_atom_site.occupancy",
                row_number=row_number,
            )
            if occupancy_index is not None
            else None
        )
        if occupancy is not None and not 0.0 <= occupancy <= 1.0:
            raise MMCIFParseError(
                f"_atom_site.occupancy must be in [0, 1] in row {row_number}"
            )
        b_factor = (
            _optional_float(
                row[b_factor_index],
                field_name="_atom_site.B_iso_or_equiv",
                row_number=row_number,
            )
            if b_factor_index is not None
            else None
        )
        insertion_code = (
            _optional_text(row[insertion_index])
            if insertion_index is not None
            else None
        ) or ""
        if len(insertion_code) > 1:
            raise MMCIFParseError(
                "_atom_site.pdbx_PDB_ins_code must be at most one character "
                f"in row {row_number}"
            )
        primary_charge_token = (
            row[pdbx_charge_index] if pdbx_charge_index is not None else None
        )
        if not _is_missing(primary_charge_token):
            formal_charge = _optional_formal_charge(
                primary_charge_token,
                field_name="_atom_site.pdbx_formal_charge",
                row_number=row_number,
            )
        elif legacy_charge_index is not None and not _is_missing(
            row[legacy_charge_index]
        ):
            formal_charge = _optional_formal_charge(
                row[legacy_charge_index],
                field_name="_atom_site.charge",
                row_number=row_number,
            )
        else:
            formal_charge = 0
        if model_index is not None:
            row_model = _required_int(
                row[model_index],
                field_name="_atom_site.pdbx_PDB_model_num",
                row_number=row_number,
            )
            if row_model < 1:
                raise MMCIFParseError(
                    "_atom_site.pdbx_PDB_model_num must be positive "
                    f"in row {row_number}"
                )
        else:
            row_model = 1
        entity_type = "polymer" if record_type == "ATOM" else "non_polymer"
        records.append(
            {
                "source_index": row_number - 1,
                "row_number": row_number,
                "record_type": record_type,
                "serial": serial,
                "element": element,
                "atomic_number": atomic_number,
                "atom_name": atom_name,
                "residue_name": residue_name,
                "chain_id": chain_id,
                "sequence_number": sequence_number,
                "insertion_code": insertion_code,
                "coordinates": (x, y, z),
                "altloc": altloc,
                "occupancy": occupancy,
                "b_factor": b_factor,
                "formal_charge": formal_charge,
                "model_num": row_model,
                "entity_type": entity_type,
            }
        )

    all_models = sorted({record["model_num"] for record in records})
    if model_number is None:
        if len(all_models) > 1:
            raise MMCIFParseError(
                "multiple mmCIF models are not supported by default: "
                + ", ".join(str(value) for value in all_models)
            )
        selected_model = all_models[0]
        model_records = records
        model_selection = "single_model_required"
    else:
        selected_model = int(model_number)
        model_records = [
            record for record in records if record["model_num"] == selected_model
        ]
        if not model_records:
            raise MMCIFParseError(
                f"model_number {selected_model} is not present in _atom_site"
            )
        model_selection = f"explicit_model_{selected_model}"

    def altloc_key(record: Mapping[str, Any]) -> tuple[Any, ...]:
        return (
            record["chain_id"],
            record["sequence_number"],
            record["insertion_code"],
            record["residue_name"],
            record["entity_type"],
            record["atom_name"],
        )

    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for record in model_records:
        groups.setdefault(altloc_key(record), []).append(record)

    if altloc_policy == "reject":
        for record in model_records:
            if record["altloc"]:
                raise MMCIFParseError(
                    "alternate locations (label_alt_id) are not supported with "
                    f"altloc_policy='reject' (row {record['row_number']}, "
                    f"altloc={record['altloc']!r})"
                )
        chosen_by_key = {key: group[0] for key, group in groups.items()}
    else:
        chosen_by_key = {}
        for key, group in groups.items():
            blank_candidates = [
                record for record in group if not record["altloc"]
            ]
            candidates = blank_candidates or group
            if altloc_policy == "first":
                chosen = min(
                    candidates, key=lambda record: record["source_index"]
                )
            else:
                chosen = min(
                    candidates,
                    key=lambda record: (
                        -(
                            record["occupancy"]
                            if record["occupancy"] is not None
                            else 1.0
                        ),
                        record["altloc"],
                        record["source_index"],
                    ),
                )
            chosen_by_key[key] = chosen

    selected_indices = {
        record["source_index"] for record in chosen_by_key.values()
    }
    selected_records = [
        record
        for record in model_records
        if record["source_index"] in selected_indices
    ]
    skipped_records = [
        record
        for record in model_records
        if record["source_index"] not in selected_indices
    ]

    alternate_group_keys = [
        key
        for key, group in groups.items()
        if len(group) > 1 or any(record["altloc"] for record in group)
    ]
    selected_atoms_audit: list[dict[str, Any]] = []
    blank_preferred_count = 0
    for key in alternate_group_keys:
        group = groups[key]
        chosen = chosen_by_key[key]
        if any(not record["altloc"] for record in group) and any(
            record["altloc"] for record in group
        ):
            if not chosen["altloc"]:
                blank_preferred_count += 1
        selected_atoms_audit.append(
            {
                "chain_id": chosen["chain_id"],
                "residue_name": chosen["residue_name"],
                "sequence_number": chosen["sequence_number"],
                "insertion_code": chosen["insertion_code"],
                "atom_name": chosen["atom_name"],
                "selected_serial": chosen["serial"],
                "selected_altloc": chosen["altloc"],
                "selected_occupancy": chosen["occupancy"],
                "candidate_count": len(group),
                "candidate_altlocs": [
                    record["altloc"] for record in group
                ],
            }
        )
    skipped_atoms_audit = [
        {
            "serial": record["serial"],
            "altloc": record["altloc"],
            "occupancy": record["occupancy"],
            "atom_name": record["atom_name"],
            "selected_serial": chosen_by_key[altloc_key(record)]["serial"],
        }
        for record in skipped_records
    ]
    altloc_audit = {
        "policy": altloc_policy,
        "alternate_group_count": len(alternate_group_keys),
        "resolved_group_count": sum(
            1 for key in alternate_group_keys if len(groups[key]) > 1
        ),
        "preferred_blank_altloc_count": blank_preferred_count,
        "skipped_atom_count": len(skipped_records),
        "skipped_serials": [record["serial"] for record in skipped_records],
        "selected_atoms": selected_atoms_audit,
        "skipped_atoms": skipped_atoms_audit,
    }

    atoms: list[Any] = []
    coordinates: list[tuple[float, float, float]] = []
    residue_keys: dict[tuple[Any, ...], int] = {}
    residue_rows: list[dict[str, Any]] = []
    chain_order: list[str] = []
    chain_residue_indices: dict[str, list[int]] = {}
    for record in selected_records:
        residue_key = (
            record["chain_id"],
            record["sequence_number"],
            record["insertion_code"],
            record["residue_name"],
            record["entity_type"],
        )
        residue_index = residue_keys.get(residue_key)
        if residue_index is None:
            residue_index = len(residue_rows)
            residue_keys[residue_key] = residue_index
            residue_rows.append(
                {
                    "name": record["residue_name"],
                    "chain_id": record["chain_id"],
                    "sequence_number": record["sequence_number"],
                    "insertion_code": record["insertion_code"],
                    "entity_type": record["entity_type"],
                    "hetero": record["record_type"] == "HETATM",
                    "atom_indices": [],
                }
            )
            if record["chain_id"] not in chain_residue_indices:
                chain_order.append(record["chain_id"])
                chain_residue_indices[record["chain_id"]] = []
            chain_residue_indices[record["chain_id"]].append(residue_index)
        atom_index = len(atoms)
        residue_rows[residue_index]["atom_indices"].append(atom_index)
        atom_metadata = meta_factory(
            {
                "mmcif_group_pdb": record["record_type"],
                "mmcif_id": record["serial"],
                "mmcif_label_atom_id": record["atom_name"],
                "mmcif_label_comp_id": record["residue_name"],
                "mmcif_label_asym_id": record["chain_id"],
                "mmcif_label_seq_id": record["sequence_number"],
                "mmcif_insertion_code": record["insertion_code"],
                "mmcif_label_alt_id": record["altloc"],
                "mmcif_occupancy": record["occupancy"],
                "mmcif_b_iso_or_equiv": record["b_factor"],
                "mmcif_formal_charge": record["formal_charge"],
                "mmcif_pdbx_pdb_model_num": record["model_num"],
                "source_row": record["row_number"],
                "source_atom_ordinal": record["source_index"],
            }
        )
        atoms.append(
            _Atom(
                index=atom_index,
                name=record["atom_name"],
                element=record["element"],
                atomic_number=record["atomic_number"],
                residue_index=residue_index,
                formal_charge=record["formal_charge"],
                serial=record["serial"],
                altloc=record["altloc"],
                occupancy=record["occupancy"],
                b_factor=record["b_factor"],
                metadata=atom_metadata,
            )
        )
        coordinates.append(record["coordinates"])

    if len(residue_rows) > parser_limits.max_residues:
        raise MMCIFParseError("mmCIF residue count exceeds max_residues")

    chain_index_by_id = {
        chain_id: index for index, chain_id in enumerate(chain_order)
    }
    residues = tuple(
        _Residue(
            index=index,
            name=row["name"],
            chain_index=chain_index_by_id[row["chain_id"]],
            sequence_number=row["sequence_number"],
            atom_indices=tuple(row["atom_indices"]),
            insertion_code=row["insertion_code"],
            entity_type=row["entity_type"],
            hetero=row["hetero"],
        )
        for index, row in enumerate(residue_rows)
    )
    chains = tuple(
        _Chain(
            index=chain_index_by_id[chain_id],
            chain_id=chain_id,
            residue_indices=tuple(chain_residue_indices[chain_id]),
        )
        for chain_id in chain_order
    )
    binding_water_metadata: dict[str, Any] | None = None
    if keep_binding_waters:
        water_residues = [
            residue
            for residue in residues
            if str(residue.name).strip().upper()
            in {"HOH", "WAT", "DOD", "H2O"}
        ]
        water_atom_indices = [
            int(atom_index)
            for residue in water_residues
            for atom_index in residue.atom_indices
        ]
        binding_water_metadata = {
            "enabled": True,
            "water_residue_names": ["DOD", "H2O", "HOH", "WAT"],
            "water_residue_count": len(water_residues),
            "water_atom_count": len(water_atom_indices),
            "water_residue_indices": [
                int(residue.index) for residue in water_residues
            ],
            "water_atom_indices": water_atom_indices,
            "selection_policy": {
                "version": "v2",
                "max_binding_waters": 3,
                "hard_max_binding_waters": 4,
                "hbond_distance_cutoff_angstrom": 3.2,
                "min_distinct_protein_residues": 2,
                "burial_shell_angstrom": 6.0,
                "min_protein_heavy_atoms": 8,
                "tag_bit": 0x10,
                "selection_stage": "scorer_v2_typing",
            },
        }

    source_sha256 = hashlib.sha256(raw).hexdigest()
    connectivity_audit = {
        "policy": connectivity_policy,
        "struct_conn_record_counts": dict(struct_conn_counts),
        "struct_conn_record_count": int(sum(struct_conn_counts.values())),
        "bonds_fabricated_from_struct_conn": False,
    }
    provenance_metadata: dict[str, Any] = {
        "atom_count": len(atoms),
        "bond_count": 0,
        "model_number": selected_model,
        "model_selection": model_selection,
        "altloc_policy": altloc_policy,
        "altloc_audit": altloc_audit,
        "connectivity_policy": connectivity_policy,
        "connectivity_audit": connectivity_audit,
        "limitations": [
            "single_model_only_by_default",
            "no_bond_inference",
            "no_hydrogen_or_protonation_inference",
            "no_chemistry_validation",
        ],
    }
    system_metadata: dict[str, Any] = {
        "parser_claim_grade": "bounded_strict_ingest_only",
        "claim_safe": False,
        "source_format": "mmcif",
        "model_number": selected_model,
        "model_selection": model_selection,
        "altloc_policy": altloc_policy,
        "altloc_audit": altloc_audit,
        "connectivity_policy": connectivity_policy,
        "connectivity_audit": connectivity_audit,
    }
    if binding_water_metadata is not None:
        system_metadata["binding_water_preservation"] = binding_water_metadata
    operations: list[str] = ["strict_mmcif_parse"]
    if altloc_policy != "reject":
        operations.append(f"resolve_mmcif_altloc_{altloc_policy}")
    if struct_conn_counts:
        provenance_metadata.update(
            {
                "unrepresented_connectivity_policy": connectivity_policy,
                "unrepresented_connectivity_record_counts": dict(
                    struct_conn_counts
                ),
                "unrepresented_connectivity_present": True,
            }
        )
        system_metadata["connectivity_claim_blocker"] = (
            "mmcif_struct_conn_not_materialized"
        )
        system_metadata["unrepresented_connectivity_policy"] = connectivity_policy
        system_metadata["unrepresented_connectivity_record_counts"] = dict(
            struct_conn_counts
        )
        if connectivity_policy == "record_unrepresented":
            operations.append("record_unrepresented_mmcif_connectivity")
    system = _AllAtomSystem(
        system_id=str(source_id or f"mmcif-{source_sha256[:12]}"),
        atoms=tuple(atoms),
        bonds=(),
        residues=residues,
        chains=chains,
        coordinates=(
            torch.tensor(
                [coordinates], dtype=resolved_dtype, device=resolved_device
            )
            if backend == "torch"
            else np.asarray([coordinates], dtype=resolved_dtype)
        ),
        provenance=_StructureProvenance(
            source_format="mmcif",
            source_id=str(source_id),
            source_sha256=source_sha256,
            parser_name=MMCIF_RECEPTOR_PARSER_NAME,
            parser_version=MMCIF_RECEPTOR_PARSER_VERSION,
            operations=tuple(operations),
            source_digest_verified=True,
            transformation_chain_verified=True,
            chemistry_validated=False,
            scientifically_validated=False,
            product_qualified=False,
            metadata=provenance_metadata,
        ),
        metadata=system_metadata,
    )
    _require_valid_all_atom_system(system)
    return system


__all__ = [
    "MMCIFParseError",
    "MMCIFReceptorParseError",
    "MMCIFReceptorParserLimits",
    "MMCIF_RECEPTOR_PARSER_NAME",
    "MMCIF_RECEPTOR_PARSER_VERSION",
    "parse_mmcif_receptor",
]
