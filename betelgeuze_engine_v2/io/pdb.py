"""Bounded single-model PDB parser for the Engine v2 canonical state.

This parser deliberately supports a narrow, auditable subset. It does not infer
missing elements, bonds, hydrogens, protonation, alternate conformers, or
chemistry validation.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
import hashlib
import math
from typing import Any, Literal

import numpy as np

from betelgeuze_engine_v2._numpy_molecular import (
    _ATOMIC_NUMBER_BY_SYMBOL,
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    UnitCell,
    atomic_number_for_element,
    require_valid_all_atom_system,
)
from betelgeuze_engine_v2._array_backend import FrozenDictCompat, lazy_import_torch


PDB_PARSER_NAME = "betelgeuze_engine_v2.strict_pdb"
PDB_PARSER_VERSION = "1.1.0"
PDBAltlocPolicy = Literal["reject", "first", "highest_occupancy"]


class PDBParseError(ValueError):
    """Input is outside the supported strict PDB subset."""


@dataclass(frozen=True)
class PDBParserLimits:
    max_bytes: int = 8 * 1024 * 1024
    max_lines: int = 200_000
    max_atoms: int = 100_000
    max_bonds: int = 400_000

    def __post_init__(self) -> None:
        if min(self.max_bytes, self.max_lines, self.max_atoms, self.max_bonds) < 1:
            raise ValueError("all PDB parser limits must be positive")


_ALLOWED_IGNORED_RECORDS = {
    "",
    "HEADER",
    "TITLE",
    "COMPND",
    "SOURCE",
    "KEYWDS",
    "EXPDTA",
    "AUTHOR",
    "REVDAT",
    "JRNL",
    "REMARK",
    "SEQRES",
    "DBREF",
    "DBREF1",
    "DBREF2",
    "HELIX",
    "SHEET",
    "SSBOND",
    "LINK",
    "CISPEP",
    "SITE",
    "HET",
    "HETNAM",
    "HETSYN",
    "FORMUL",
    "MODRES",
    "TER",
    "MASTER",
    "END",
}


def _source_bytes(source: str | bytes, limits: PDBParserLimits) -> tuple[bytes, str]:
    if isinstance(source, str):
        raw = source.encode("utf-8")
    elif isinstance(source, bytes):
        raw = source
    else:
        raise TypeError("PDB source must be str or bytes")
    if len(raw) > limits.max_bytes:
        raise PDBParseError("PDB input exceeds max_bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PDBParseError("PDB input must be UTF-8 text") from exc
    return raw, text


def _float_field(line: str, start: int, end: int, *, name: str, optional: bool = False) -> float | None:
    text = line[start:end].strip()
    if not text and optional:
        return None
    try:
        value = float(text)
    except ValueError as exc:
        raise PDBParseError(f"invalid {name}: {text!r}") from exc
    if not math.isfinite(value):
        raise PDBParseError(f"non-finite {name}")
    return value


def _int_field(line: str, start: int, end: int, *, name: str) -> int:
    text = line[start:end].strip()
    try:
        return int(text)
    except ValueError as exc:
        raise PDBParseError(f"invalid {name}: {text!r}") from exc


def _formal_charge(text: str) -> int:
    value = text.strip()
    if not value or value in {"0", "0+", "0-", "+0", "-0"}:
        return 0
    if len(value) != 2 or value[0] not in "123456789" or value[1] not in "+-":
        raise PDBParseError(f"unsupported PDB formal charge {value!r}")
    magnitude = int(value[0])
    return magnitude if value[1] == "+" else -magnitude


def _plan_pdb_altlocs(
    lines: list[str],
    altloc_policy: PDBAltlocPolicy,
) -> tuple[set[int], dict[str, Any]]:
    """Deterministically select one PDB altloc row per atom identity."""

    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    source_order = 0
    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip("\r\n")
        if len(line) < 80:
            line = line.ljust(80)
        rec_raw = line[0:6]
        if rec_raw == "ATOM  ":
            record = "ATOM"
        elif rec_raw == "HETATM":
            record = "HETATM"
        else:
            continue
        serial_s = line[6:11].strip()
        if not serial_s:
            continue
        try:
            serial = int(serial_s)
        except ValueError:
            continue
        if serial < 1:
            continue
        atom_name = line[12:16].strip()
        altloc = line[16:17].strip()
        residue_name = line[17:20].strip().upper()
        chain_id = line[21:22].strip()
        seq_s = line[22:26].strip()
        if not seq_s:
            continue
        try:
            sequence_number = int(seq_s)
        except ValueError:
            continue
        if not atom_name or not residue_name:
            continue
        insertion_code = line[26:27].strip()
        occupancy: float | None = None
        occ_s = line[54:60].strip()
        if occ_s:
            try:
                value = float(occ_s)
                if math.isfinite(value):
                    occupancy = value
            except ValueError:
                occupancy = None
        entity_type = "polymer" if record == "ATOM" else "non_polymer"
        key = (
            chain_id,
            sequence_number,
            insertion_code,
            residue_name,
            entity_type,
            atom_name,
        )
        groups.setdefault(key, []).append(
            {
                "serial": serial,
                "atom_name": atom_name,
                "altloc": altloc,
                "occupancy": occupancy,
                "chain_id": chain_id,
                "sequence_number": sequence_number,
                "insertion_code": insertion_code,
                "residue_name": residue_name,
                "entity_type": entity_type,
                "source_order": source_order,
                "source_line": line_number,
            }
        )
        source_order += 1

    chosen_by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    for key, group in groups.items():
        blank_candidates = [row for row in group if not row["altloc"]]
        candidates = blank_candidates or group
        if altloc_policy == "first":
            chosen = min(candidates, key=lambda row: row["source_order"])
        else:
            chosen = min(
                candidates,
                key=lambda row: (
                    -(
                        row["occupancy"]
                        if row["occupancy"] is not None
                        else 1.0
                    ),
                    row["altloc"],
                    row["source_order"],
                ),
            )
        chosen_by_key[key] = chosen

    selected_orders = {
        row["source_order"] for row in chosen_by_key.values()
    }
    skipped_rows = [
        row
        for group in groups.values()
        for row in group
        if row["source_order"] not in selected_orders
    ]
    skipped_rows.sort(key=lambda row: row["source_order"])
    skipped_serials = {row["serial"] for row in skipped_rows}
    alternate_group_keys = [
        key
        for key, group in groups.items()
        if len(group) > 1 or any(row["altloc"] for row in group)
    ]
    selected_atoms_audit: list[dict[str, Any]] = []
    blank_preferred_count = 0
    for key in alternate_group_keys:
        group = groups[key]
        chosen = chosen_by_key[key]
        if any(not row["altloc"] for row in group) and any(
            row["altloc"] for row in group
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
                "candidate_altlocs": [row["altloc"] for row in group],
                "source_line": chosen["source_line"],
            }
        )
    skipped_atoms_audit = [
        {
            "serial": row["serial"],
            "altloc": row["altloc"],
            "occupancy": row["occupancy"],
            "atom_name": row["atom_name"],
            "selected_serial": chosen_by_key[
                (
                    row["chain_id"],
                    row["sequence_number"],
                    row["insertion_code"],
                    row["residue_name"],
                    row["entity_type"],
                    row["atom_name"],
                )
            ]["serial"],
            "source_line": row["source_line"],
        }
        for row in skipped_rows
    ]
    audit = {
        "policy": altloc_policy,
        "alternate_group_count": len(alternate_group_keys),
        "resolved_group_count": sum(
            1 for key in alternate_group_keys if len(groups[key]) > 1
        ),
        "preferred_blank_altloc_count": blank_preferred_count,
        "skipped_atom_count": len(skipped_rows),
        "skipped_serials": [row["serial"] for row in skipped_rows],
        "selected_atoms": selected_atoms_audit,
        "skipped_atoms": skipped_atoms_audit,
    }
    return skipped_serials, audit


def parse_pdb(
    source: str | bytes,
    *,
    source_id: str = "",
    limits: PDBParserLimits | None = None,
    dtype: Any = None,
    device: Any = "cpu",
    backend: Literal["torch", "numpy"] = "torch",
    unit_cell_policy: Literal["preserve_orthorhombic", "ignore"] = (
        "preserve_orthorhombic"
    ),
    zero_occupancy_policy: Literal["preserve", "exclude", "reject"] = "preserve",
    out_of_range_occupancy_policy: Literal["clamp", "exclude", "reject"] = "clamp",
    altloc_policy: PDBAltlocPolicy = "reject",
    keep_binding_waters: bool = False,
) -> AllAtomSystem:
    """Parse one explicit PDB coordinate model without chemistry inference.

    Occupancy is an explicit, auditable ingestion policy:

    * ``zero_occupancy_policy`` controls atoms with occupancy == 0.0:
      ``"preserve"`` (default; matches smina and PoseBusters/RDKit PDB loading),
      ``"exclude"`` (drop those atoms and their CONECT edges), or ``"reject"``.
    * ``out_of_range_occupancy_policy`` controls malformed occupancies outside
      [0, 1]: ``"clamp"`` (default; clamp to 1.0 while recording the original
      value and indices), ``"exclude"``, or ``"reject"``.

    Every affected atom count, final index, source ordinal, serial, and
    original value is recorded in system.metadata["occupancy_audit"].
    """

    parser_limits = limits or PDBParserLimits()
    if unit_cell_policy not in {"preserve_orthorhombic", "ignore"}:
        raise ValueError("unsupported PDB unit_cell_policy")
    if zero_occupancy_policy not in {"preserve", "exclude", "reject"}:
        raise ValueError("unsupported zero_occupancy_policy")
    if out_of_range_occupancy_policy not in {"clamp", "exclude", "reject"}:
        raise ValueError("unsupported out_of_range_occupancy_policy")
    if altloc_policy not in {"reject", "first", "highest_occupancy"}:
        raise ValueError("unsupported PDB altloc_policy")
    if not isinstance(keep_binding_waters, bool):
        raise ValueError("keep_binding_waters must be a bool")
    if backend not in {"torch", "numpy"}:
        raise ValueError("unsupported coordinate backend")
    if backend == "torch":
        torch = lazy_import_torch()
        from betelgeuze_engine_v2.molecular import (
            AllAtomSystem as _AllAtomSystem,
            Atom as _Atom,
            Bond as _Bond,
            Chain as _Chain,
            Residue as _Residue,
            StructureProvenance as _StructureProvenance,
            UnitCell as _UnitCell,
            require_valid_all_atom_system as _require_valid_all_atom_system,
        )
        from betelgeuze_engine_v2.stack_round3_list_compat import FrozenDict

        resolved_dtype = torch.float64 if dtype is None else dtype
        resolved_device = "cpu" if device is None else device
        if resolved_dtype not in (torch.float32, torch.float64):
            raise TypeError("strict PDB parser supports float32 or float64 coordinates")
        meta_factory = FrozenDict
    else:
        _AllAtomSystem = AllAtomSystem
        _Atom = Atom
        _Bond = Bond
        _Chain = Chain
        _Residue = Residue
        _StructureProvenance = StructureProvenance
        _UnitCell = UnitCell
        _require_valid_all_atom_system = require_valid_all_atom_system
        resolved_dtype = np.float64 if dtype is None else np.dtype(dtype)
        resolved_device = None
        if resolved_dtype not in (np.dtype(np.float32), np.dtype(np.float64)):
            raise TypeError("strict PDB parser supports float32 or float64 coordinates")
        meta_factory = FrozenDictCompat
    raw, text = _source_bytes(source, parser_limits)
    lines = text.splitlines()
    if len(lines) > parser_limits.max_lines:
        raise PDBParseError("PDB input exceeds max_lines")

    atomic_num_get = _ATOMIC_NUMBER_BY_SYMBOL.get
    isfinite = math.isfinite
    atoms: list[Atom] = []
    coordinates: list[tuple[float, float, float]] = []
    serial_to_index: dict[int, int] = {}
    excluded_serials: set[int] = set()
    excluded_atom_serials: list[int] = []
    zero_occupancy_atom_indices: list[int] = []
    zero_occupancy_source_ordinals: list[int] = []
    zero_occupancy_serials: list[int] = []
    out_of_range_atom_indices: list[int] = []
    out_of_range_source_ordinals: list[int] = []
    out_of_range_serials: list[int] = []
    out_of_range_original_occupancies: list[float] = []
    clamped_atom_indices: list[int] = []
    clamped_serials: list[int] = []
    source_atom_ordinal = 0
    chain_order: list[str] = []
    chain_residue_indices: dict[str, list[int]] = {}
    residue_keys: dict[tuple[str, int, str, str, str], int] = {}
    residue_rows: list[dict[str, Any]] = []
    conect_serial_pairs: set[tuple[int, int]] = set()
    ignored = Counter()
    model_count = 0
    atom_records_started = False
    atom_records_ended = False
    cell: UnitCell | None = None
    altloc_skipped_serials: set[int] = set()
    altloc_audit: dict[str, Any] | None = None
    if altloc_policy != "reject":
        altloc_skipped_serials, altloc_audit = _plan_pdb_altlocs(
            lines, altloc_policy
        )

    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip("\r\n")
        if len(line) < 80:
            line = line.ljust(80)
        rec_raw = line[0:6]
        if rec_raw == "ATOM  ":
            record = "ATOM"
        elif rec_raw == "HETATM":
            record = "HETATM"
        else:
            record = rec_raw.strip().upper()

        if record == "ATOM" or record == "HETATM":
            if atom_records_ended:
                raise PDBParseError("coordinates after ENDMDL are not supported")
            atom_records_started = True
            if len(atoms) >= parser_limits.max_atoms:
                raise PDBParseError("PDB atom count exceeds max_atoms")
            serial_s = line[6:11].strip()
            if not serial_s:
                raise PDBParseError("missing required PDB integer field: atom serial")
            try:
                serial = int(serial_s)
            except ValueError as exc:
                raise PDBParseError(f"invalid PDB integer field atom serial: {serial_s!r}") from exc
            if serial < 1 or serial in serial_to_index:
                raise PDBParseError("PDB atom serials must be unique positive integers")
            atom_name = line[12:16].strip()
            altloc = line[16:17].strip()
            if altloc and altloc_policy == "reject":
                raise PDBParseError("alternate locations are not supported; resolve altloc before parsing")
            residue_name = line[17:20].strip().upper()
            chain_id = line[21:22].strip()
            seq_s = line[22:26].strip()
            if not seq_s:
                raise PDBParseError("missing required PDB integer field: residue sequence number")
            try:
                sequence_number = int(seq_s)
            except ValueError as exc:
                raise PDBParseError(f"invalid PDB integer field residue sequence number: {seq_s!r}") from exc
            insertion_code = line[26:27].strip()
            element = line[76:78].strip()
            atomic_number = atomic_num_get(element)
            if atomic_number is None:
                atomic_number = atomic_number_for_element(element)
            if not atom_name or not residue_name:
                raise PDBParseError("atom and residue names are required")
            if atomic_number == 0:
                raise PDBParseError(
                    "PDB element columns 77-78 must contain a supported explicit element"
                )
            try:
                x = float(line[30:38])
                y = float(line[38:46])
                z = float(line[46:54])
            except ValueError as exc:
                raise PDBParseError("invalid PDB float coordinate") from exc
            if not (isfinite(x) and isfinite(y) and isfinite(z)):
                raise PDBParseError("non-finite PDB float coordinate")
            occ_s = line[54:60].strip()
            if occ_s:
                try:
                    occupancy: float | None = float(occ_s)
                except ValueError as exc:
                    raise PDBParseError(f"invalid PDB float field occupancy: {occ_s!r}") from exc
                if not isfinite(occupancy):
                    raise PDBParseError("non-finite PDB float field: occupancy")
            else:
                occupancy = None
            bf_s = line[60:66].strip()
            if bf_s:
                try:
                    b_factor: float | None = float(bf_s)
                except ValueError as exc:
                    raise PDBParseError(f"invalid PDB float field B-factor: {bf_s!r}") from exc
                if not isfinite(b_factor):
                    raise PDBParseError("non-finite PDB float field: B-factor")
            else:
                b_factor = None
            current_source_ordinal = source_atom_ordinal
            source_atom_ordinal += 1
            original_occupancy = occupancy
            if serial in altloc_skipped_serials:
                continue
            occupancy_policy_applied = "not_applicable"
            if occupancy is not None and occupancy == 0.0:
                if zero_occupancy_policy == "reject":
                    raise PDBParseError(
                        f"zero occupancy atom rejected at source ordinal "
                        f"{current_source_ordinal} (serial {serial})"
                    )
                if zero_occupancy_policy == "exclude":
                    excluded_serials.add(serial)
                    excluded_atom_serials.append(serial)
                    continue
                zero_occupancy_atom_indices.append(len(atoms))
                zero_occupancy_source_ordinals.append(current_source_ordinal)
                zero_occupancy_serials.append(serial)
                occupancy_policy_applied = "zero_occupancy_preserved"
            elif occupancy is not None and (occupancy < 0.0 or occupancy > 1.0):
                if out_of_range_occupancy_policy == "reject":
                    raise PDBParseError(
                        f"out-of-range occupancy {occupancy!r} rejected at "
                        f"source ordinal {current_source_ordinal} (serial {serial})"
                    )
                if out_of_range_occupancy_policy == "exclude":
                    excluded_serials.add(serial)
                    excluded_atom_serials.append(serial)
                    continue
                out_of_range_atom_indices.append(len(atoms))
                out_of_range_source_ordinals.append(current_source_ordinal)
                out_of_range_serials.append(serial)
                out_of_range_original_occupancies.append(occupancy)
                clamped_atom_indices.append(len(atoms))
                clamped_serials.append(serial)
                occupancy = 1.0
                occupancy_policy_applied = "out_of_range_clamped_to_1.0"
            entity_type = "polymer" if record == "ATOM" else "non_polymer"
            residue_key = (chain_id, sequence_number, insertion_code, residue_name, entity_type)
            residue_index = residue_keys.get(residue_key)
            if residue_index is None:
                residue_index = len(residue_rows)
                residue_keys[residue_key] = residue_index
                residue_rows.append(
                    {
                        "name": residue_name,
                        "chain_id": chain_id,
                        "sequence_number": sequence_number,
                        "insertion_code": insertion_code,
                        "entity_type": entity_type,
                        "hetero": record == "HETATM",
                        "atom_indices": [],
                    }
                )
                if chain_id not in chain_residue_indices:
                    chain_order.append(chain_id)
                    chain_residue_indices[chain_id] = []
                chain_residue_indices[chain_id].append(residue_index)
            atom_index = len(atoms)
            residue_rows[residue_index]["atom_indices"].append(atom_index)
            serial_to_index[serial] = atom_index
            atom_meta = meta_factory(
                {
                    "occupancy_original": original_occupancy,
                    "occupancy_policy_applied": occupancy_policy_applied,
                    "pdb_record": record,
                    "source_atom_ordinal": current_source_ordinal,
                    "source_line": line_number,
                }
            )
            orig_occ_json = "null" if original_occupancy is None else f'{{"$float_hex":"{original_occupancy.hex()}"}}'
            orig_occ_int = "N" if original_occupancy is None else original_occupancy.hex()
            object.__setattr__(atom_meta, "_bgz_immut", True)
            object.__setattr__(
                atom_meta,
                "_bgz_canon_json",
                f'{{"occupancy_original":{orig_occ_json},"occupancy_policy_applied":"{occupancy_policy_applied}",'
                f'"pdb_record":"{record}","source_atom_ordinal":{current_source_ordinal},"source_line":{line_number}}}',
            )
            object.__setattr__(
                atom_meta,
                "_bgz_int_tok",
                f"occupancy_original={orig_occ_int}|occupancy_policy_applied={occupancy_policy_applied}|"
                f"pdb_record={record}|source_atom_ordinal={current_source_ordinal}|source_line={line_number}",
            )
            fc_raw = line[78:80]
            fc = 0 if (fc_raw == "  " or not fc_raw.strip()) else _formal_charge(fc_raw)
            atoms.append(
                _Atom(
                    index=atom_index,
                    name=atom_name,
                    element=element,
                    atomic_number=atomic_number,
                    residue_index=residue_index,
                    formal_charge=fc,
                    serial=serial,
                    altloc=altloc,
                    occupancy=occupancy,
                    b_factor=b_factor,
                    metadata=atom_meta,
                )
            )
            coordinates.append((x, y, z))
            continue

        if record == "MODEL":
            model_count += 1
            if model_count > 1:
                raise PDBParseError("multiple PDB MODEL blocks are not supported")
            if atom_records_started:
                raise PDBParseError("MODEL record must precede coordinates")
            continue
        if record == "ENDMDL":
            atom_records_ended = True
            continue

        if record == "CONECT":
            fields = raw_line[6:].split()
            if not fields:
                raise PDBParseError("empty CONECT record")
            try:
                center = int(fields[0])
                targets = [int(value) for value in fields[1:]]
            except ValueError as exc:
                raise PDBParseError("CONECT records must contain integer serials") from exc
            if center in excluded_serials or center in altloc_skipped_serials:
                continue
            for target in targets:
                if center == target:
                    raise PDBParseError("self CONECT records are not supported")
                if target in excluded_serials or target in altloc_skipped_serials:
                    continue
                conect_serial_pairs.add(tuple(sorted((center, target))))
                if len(conect_serial_pairs) > parser_limits.max_bonds:
                    raise PDBParseError("PDB bond count exceeds max_bonds")
            continue

        if record == "CRYST1":
            if unit_cell_policy == "ignore":
                ignored["CRYST1"] += 1
                continue
            if cell is not None:
                raise PDBParseError("multiple CRYST1 records are not supported")
            a = _float_field(line, 6, 15, name="cell a")
            b = _float_field(line, 15, 24, name="cell b")
            c = _float_field(line, 24, 33, name="cell c")
            alpha = _float_field(line, 33, 40, name="cell alpha")
            beta = _float_field(line, 40, 47, name="cell beta")
            gamma = _float_field(line, 47, 54, name="cell gamma")
            assert None not in (a, b, c, alpha, beta, gamma)
            if not all(abs(float(angle) - 90.0) <= 1e-3 for angle in (alpha, beta, gamma)):
                raise PDBParseError("strict PDB parser supports orthorhombic CRYST1 cells only")
            cell = (
                _UnitCell.orthorhombic(
                    (float(a), float(b), float(c)),
                    dtype=resolved_dtype,
                    device=resolved_device,
                )
                if backend == "torch"
                else _UnitCell.orthorhombic(
                    (float(a), float(b), float(c)),
                    dtype=resolved_dtype,
                    device=resolved_device,
                    backend=backend,
                )
            )
            continue

        if record in _ALLOWED_IGNORED_RECORDS:
            ignored[record or "BLANK"] += 1
            continue
        raise PDBParseError(f"unsupported PDB record {record!r} at line {line_number}")

    if not atoms:
        raise PDBParseError("PDB input contains no ATOM/HETATM records")

    bonds: list[Bond] = []
    for serial_i, serial_j in sorted(conect_serial_pairs):
        if serial_i not in serial_to_index or serial_j not in serial_to_index:
            raise PDBParseError("CONECT references an atom serial outside the parsed model")
        atom_i, atom_j = sorted((serial_to_index[serial_i], serial_to_index[serial_j]))
        bonds.append(
            _Bond(
                index=len(bonds),
                atom_i=atom_i,
                atom_j=atom_j,
                order=1.0,
                source="pdb_conect",
            )
        )

    chain_index_by_id = {chain_id: index for index, chain_id in enumerate(chain_order)}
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
    system = _AllAtomSystem(
        system_id=str(source_id or f"pdb-{source_sha256[:12]}"),
        atoms=tuple(atoms),
        bonds=tuple(bonds),
        residues=residues,
        chains=chains,
        coordinates=(
            torch.tensor([coordinates], dtype=resolved_dtype, device=resolved_device)
            if backend == "torch"
            else np.asarray([coordinates], dtype=resolved_dtype)
        ),
        provenance=_StructureProvenance(
            source_format="pdb",
            source_id=str(source_id),
            source_sha256=source_sha256,
            parser_name=PDB_PARSER_NAME,
            parser_version=PDB_PARSER_VERSION,
            operations=("strict_pdb_parse",),
            source_digest_verified=True,
            transformation_chain_verified=True,
            chemistry_validated=False,
            metadata={
                "atom_count": len(atoms),
                "bond_count": len(bonds),
                "ignored_record_counts": dict(sorted(ignored.items())),
                "unit_cell_policy": unit_cell_policy,
                "limitations": [
                    "single_model_only",
                    "alternate_locations_rejected",
                    "elements_must_be_explicit",
                    "no_bond_inference",
                    "no_hydrogen_or_protonation_inference",
                ],
            },
        ),
        cell=cell,
        metadata={
            "parser_claim_grade": "bounded_strict_ingest_only",
            **(
                {"binding_water_preservation": binding_water_metadata}
                if binding_water_metadata is not None
                else {}
            ),
            "zero_occupancy_policy": zero_occupancy_policy,
            "out_of_range_occupancy_policy": out_of_range_occupancy_policy,
            "zero_occupancy_atom_count": len(zero_occupancy_atom_indices),
            "zero_occupancy_atom_indices": tuple(zero_occupancy_atom_indices),
            "zero_occupancy_source_ordinals": tuple(zero_occupancy_source_ordinals),
            "zero_occupancy_serials": tuple(zero_occupancy_serials),
            "out_of_range_occupancy_atom_count": len(out_of_range_atom_indices),
            "out_of_range_occupancy_atom_indices": tuple(out_of_range_atom_indices),
            "out_of_range_occupancy_source_ordinals": tuple(out_of_range_source_ordinals),
            "out_of_range_occupancy_serials": tuple(out_of_range_serials),
            "out_of_range_occupancy_original_occupancies": tuple(
                out_of_range_original_occupancies
            ),
            "clamped_occupancy_atom_indices": tuple(clamped_atom_indices),
            "excluded_occupancy_serials": tuple(excluded_atom_serials),
            "occupancy_audit": {
                "zero_occupancy_policy": zero_occupancy_policy,
                "out_of_range_occupancy_policy": out_of_range_occupancy_policy,
                "zero_occupancy_atom_count": len(zero_occupancy_atom_indices),
                "zero_occupancy_atom_indices": zero_occupancy_atom_indices,
                "zero_occupancy_source_ordinals": zero_occupancy_source_ordinals,
                "zero_occupancy_serials": zero_occupancy_serials,
                "out_of_range_occupancy_atom_count": len(out_of_range_atom_indices),
                "out_of_range_occupancy_atom_indices": out_of_range_atom_indices,
                "out_of_range_occupancy_source_ordinals": out_of_range_source_ordinals,
                "out_of_range_occupancy_serials": out_of_range_serials,
                "out_of_range_occupancy_original_occupancies": (
                    out_of_range_original_occupancies
                ),
                "clamped_occupancy_atom_indices": clamped_atom_indices,
                "excluded_atom_count": len(excluded_atom_serials),
                "excluded_occupancy_serials": excluded_atom_serials,
                "chemically_validated": False,
                "claim_safe": False,
            },
        },
    )
    if altloc_policy != "reject" and altloc_audit is not None:
        provenance_metadata = dict(system.provenance.metadata)
        provenance_metadata["altloc_policy"] = altloc_policy
        provenance_metadata["altloc_audit"] = altloc_audit
        limitations = [
            (
                "alternate_locations_resolved_by_policy"
                if item == "alternate_locations_rejected"
                else item
            )
            for item in provenance_metadata.get("limitations", ())
        ]
        provenance_metadata["limitations"] = limitations
        system_metadata = dict(system.metadata)
        system_metadata["altloc_policy"] = altloc_policy
        system_metadata["altloc_audit"] = altloc_audit
        system = replace(
            system,
            provenance=replace(
                system.provenance,
                operations=(
                    *system.provenance.operations,
                    "resolve_pdb_altloc",
                ),
                metadata=provenance_metadata,
            ),
            metadata=system_metadata,
        )
    _require_valid_all_atom_system(system)
    return system


__all__ = [
    "PDB_PARSER_NAME",
    "PDB_PARSER_VERSION",
    "PDBParseError",
    "PDBParserLimits",
    "PDBAltlocPolicy",
    "parse_pdb",
]
