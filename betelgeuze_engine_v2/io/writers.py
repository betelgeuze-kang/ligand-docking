"""Strict bounded writers matching the Engine v2 ingest subsets."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
import os
from pathlib import Path
import tempfile
from typing import Any

import numpy as np

from betelgeuze_engine_v2._numpy_molecular import AllAtomSystem, require_valid_all_atom_system
from betelgeuze_engine_v2._array_backend import to_numpy


class MolecularWriteError(ValueError):
    """A molecular system cannot be represented by the requested strict format."""


@dataclass(frozen=True)
class WriterReceipt:
    format: str
    atom_count: int
    bond_count: int
    model_index: int
    limitations: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "format": self.format,
            "atom_count": int(self.atom_count),
            "bond_count": int(self.bond_count),
            "model_index": int(self.model_index),
            "limitations": list(self.limitations),
        }


def _model_coordinates(system: AllAtomSystem, model_index: int) -> np.ndarray:
    require_valid_all_atom_system(system)
    index = int(model_index)
    if index < 0 or index >= system.model_count:
        raise MolecularWriteError("model_index is outside the coordinate ensemble")
    coordinates = to_numpy(system.coordinates, dtype=np.float64)[index]
    if not bool(np.isfinite(coordinates).all()):
        raise MolecularWriteError("coordinates must be finite")
    return coordinates


def _pdb_charge(value: int) -> str:
    charge = int(value)
    if charge == 0:
        return "  "
    if abs(charge) > 9:
        raise MolecularWriteError("PDB formal charge magnitude must be <= 9")
    return f"{abs(charge)}{'+' if charge > 0 else '-'}"


def _pdb_coordinate(value: float) -> str:
    number = float(value)
    if not math.isfinite(number) or number <= -1000.0 or number >= 10000.0:
        raise MolecularWriteError("coordinate is outside the PDB 8.3 field range")
    return f"{number:8.3f}"


def pdb_string(
    system: AllAtomSystem,
    *,
    model_index: int = 0,
) -> tuple[str, WriterReceipt]:
    """Serialize one model to the strict PDB subset consumed by :func:`parse_pdb`."""

    coordinates = _model_coordinates(system, model_index)
    if system.atom_count > 99_999:
        raise MolecularWriteError("PDB writer supports at most 99,999 atoms")
    if any(abs(float(bond.order) - 1.0) > 1.0e-12 or bond.aromatic for bond in system.bonds):
        raise MolecularWriteError(
            "strict PDB writer cannot preserve non-single or aromatic bond orders; use SDF or canonical JSON"
        )

    lines: list[str] = []
    if system.cell is not None:
        lengths = to_numpy(system.cell.orthorhombic_lengths(), dtype=np.float64)
        if not all(bool(flag) for flag in system.cell.periodic):
            raise MolecularWriteError("PDB CRYST1 output requires all three axes to be periodic")
        if bool((lengths <= 0).any()) or bool((lengths >= 10_000.0).any()):
            raise MolecularWriteError("unit-cell lengths are outside the PDB CRYST1 range")
        lines.append(
            f"CRYST1{float(lengths[0]):9.3f}{float(lengths[1]):9.3f}{float(lengths[2]):9.3f}"
            f"{90.0:7.2f}{90.0:7.2f}{90.0:7.2f} P 1           1"
        )

    serial_by_index: dict[int, int] = {}
    for atom in system.atoms:
        residue = system.residues[atom.residue_index]
        chain = system.chains[residue.chain_index]
        serial = atom.serial if atom.serial is not None else atom.index + 1
        if serial < 1 or serial > 99_999 or serial in serial_by_index.values():
            serial = atom.index + 1
        if serial > 99_999:
            raise MolecularWriteError("PDB atom serial exceeds five digits")
        serial_by_index[atom.index] = serial
        if len(atom.name) > 4 or not atom.name:
            raise MolecularWriteError("PDB atom names must contain 1-4 characters")
        if len(residue.name) > 3 or not residue.name:
            raise MolecularWriteError("PDB residue names must contain 1-3 characters")
        if len(chain.chain_id) > 1:
            raise MolecularWriteError("strict PDB writer supports one-character chain IDs")
        if len(residue.insertion_code) > 1:
            raise MolecularWriteError("PDB insertion codes must contain at most one character")
        if residue.sequence_number < -999 or residue.sequence_number > 9_999:
            raise MolecularWriteError("PDB residue sequence number is outside the four-column range")
        occupancy = 1.0 if atom.occupancy is None else float(atom.occupancy)
        b_factor = 0.0 if atom.b_factor is None else float(atom.b_factor)
        if not 0.0 <= occupancy <= 1.0:
            raise MolecularWriteError("PDB occupancy must be in [0,1]")
        if not math.isfinite(b_factor) or b_factor < 0.0 or b_factor >= 1_000.0:
            raise MolecularWriteError("PDB B-factor must be finite and in [0,1000)")
        x, y, z = (float(value) for value in coordinates[atom.index].tolist())
        record = "HETATM" if residue.hetero or residue.entity_type != "polymer" else "ATOM"
        line = (
            f"{record:<6}{serial:5d} {atom.name:<4}{'':1}{residue.name:>3} {chain.chain_id:1}"
            f"{residue.sequence_number:4d}{residue.insertion_code:1}   "
            f"{_pdb_coordinate(x)}{_pdb_coordinate(y)}{_pdb_coordinate(z)}"
            f"{occupancy:6.2f}{b_factor:6.2f}          {atom.element:>2}{_pdb_charge(atom.formal_charge)}"
        )
        lines.append(line)

    adjacency: dict[int, list[int]] = {atom.index: [] for atom in system.atoms}
    for bond in system.bonds:
        adjacency[bond.atom_i].append(bond.atom_j)
        adjacency[bond.atom_j].append(bond.atom_i)
    for atom_index in sorted(adjacency):
        targets = sorted(adjacency[atom_index])
        for offset in range(0, len(targets), 4):
            chunk = targets[offset : offset + 4]
            lines.append(
                "CONECT"
                + f"{serial_by_index[atom_index]:5d}"
                + "".join(f"{serial_by_index[target]:5d}" for target in chunk)
            )
    lines.append("END")
    text = "\n".join(lines) + "\n"
    return text, WriterReceipt(
        format="pdb_strict_v1",
        atom_count=system.atom_count,
        bond_count=len(system.bonds),
        model_index=int(model_index),
        limitations=(
            "single_coordinate_model",
            "orthorhombic_cell_only",
            "single_bond_connectivity_only",
            "no_link_or_ssbond_records",
        ),
    )


_SDF_STEREO_CODE = {
    "none": 0,
    "up": 1,
    "cis_trans_either": 3,
    "either": 4,
    "down": 6,
}


def _sdf_charge_code(formal_charge: int) -> int:
    reverse = {0: 0, 3: 1, 2: 2, 1: 3, -1: 5, -2: 6, -3: 7}
    return reverse.get(int(formal_charge), 0)


def sdf_v2000_string(
    system: AllAtomSystem,
    *,
    model_index: int = 0,
    title: str | None = None,
) -> tuple[str, WriterReceipt]:
    """Serialize one connected molecular state to strict single-record SDF V2000."""

    coordinates = _model_coordinates(system, model_index)
    if system.cell is not None:
        raise MolecularWriteError("SDF V2000 writer does not encode periodic unit cells")
    if system.atom_count > 999 or len(system.bonds) > 999:
        raise MolecularWriteError("SDF V2000 counts fields support at most 999 atoms and bonds")
    if any(len(atom.element) > 3 or not atom.element for atom in system.atoms):
        raise MolecularWriteError("SDF atoms require explicit 1-3 character elements")

    lines = [str(title or system.system_id)[:80], "EngineV2", "strict V2000 export"]
    lines.append(f"{system.atom_count:3d}{len(system.bonds):3d}  0  0  0  0            999 V2000")
    charge_overrides: list[tuple[int, int]] = []
    isotope_overrides: list[tuple[int, int]] = []
    for atom in system.atoms:
        x, y, z = (float(value) for value in coordinates[atom.index].tolist())
        if any(not math.isfinite(value) or value <= -10_000.0 or value >= 100_000.0 for value in (x, y, z)):
            raise MolecularWriteError("coordinate is outside the SDF V2000 10.4 field range")
        charge_code = _sdf_charge_code(atom.formal_charge)
        if charge_code == 0 and atom.formal_charge != 0:
            charge_overrides.append((atom.index + 1, atom.formal_charge))
        if atom.isotope_mass_number is not None:
            isotope_overrides.append((atom.index + 1, atom.isotope_mass_number))
        raw_parity = atom.metadata.get("molfile_atom_parity_code", 0)
        try:
            parity_code = int(raw_parity)
        except (TypeError, ValueError):
            parity_code = 0
        if parity_code not in {0, 1, 2, 3}:
            parity_code = 0
        lines.append(
            f"{x:10.4f}{y:10.4f}{z:10.4f} {atom.element:<3}{0:2d}{charge_code:3d}"
            f"{parity_code:3d}  0  0  0  0  0  0  0  0  0  0  0"
        )
    for bond in system.bonds:
        if bond.aromatic or abs(bond.order - 1.5) <= 1.0e-12:
            bond_type = 4
        elif any(abs(bond.order - value) <= 1.0e-12 for value in (1.0, 2.0, 3.0)):
            bond_type = int(round(bond.order))
        else:
            raise MolecularWriteError("SDF V2000 supports bond orders 1, 2, 3, or aromatic 1.5")
        stored_code = bond.metadata.get("molfile_bond_stereo_code")
        if type(stored_code) is int and stored_code in {0, 1, 3, 4, 6}:
            stereo_code = stored_code
        else:
            stereo_code = _SDF_STEREO_CODE.get(bond.stereo)
        if stereo_code is None:
            raise MolecularWriteError(f"unsupported SDF bond stereo {bond.stereo!r}")
        lines.append(
            f"{bond.atom_i + 1:3d}{bond.atom_j + 1:3d}{bond_type:3d}{stereo_code:3d}  0  0  0"
        )

    def append_pairs(label: str, pairs: list[tuple[int, int]]) -> None:
        for offset in range(0, len(pairs), 8):
            chunk = pairs[offset : offset + 8]
            lines.append(
                f"M  {label}{len(chunk):3d}"
                + "".join(f"{atom_number:4d}{value:4d}" for atom_number, value in chunk)
            )

    append_pairs("CHG", charge_overrides)
    append_pairs("ISO", isotope_overrides)
    lines.extend(["M  END", "$$$$"])
    text = "\n".join(lines) + "\n"
    return text, WriterReceipt(
        format="sdf_v2000_strict_v1",
        atom_count=system.atom_count,
        bond_count=len(system.bonds),
        model_index=int(model_index),
        limitations=(
            "single_molecule_record",
            "single_coordinate_model",
            "no_periodic_cell",
            "no_data_fields",
            "no_sanitization_or_aromaticity_perception",
        ),
    )


def _sd_tag_name(raw_name: Any) -> str:
    if not isinstance(raw_name, str):
        raise MolecularWriteError("SD data tag names must be strings")
    name = raw_name.strip()
    if (
        not name
        or name != raw_name
        or any(char in name for char in ("\r", "\n", "<", ">"))
    ):
        raise MolecularWriteError(f"invalid SD data tag name: {raw_name!r}")
    return name


def _sd_value_text(value: Any) -> str:
    if value is None:
        return "NA"
    if isinstance(value, (bool, np.bool_)):
        return "true" if bool(value) else "false"
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if not math.isfinite(number):
            raise MolecularWriteError("SD data values must be finite floats")
        return repr(number)
    if isinstance(value, str):
        return (
            value.replace("\\", "\\\\")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )
    raise MolecularWriteError(
        "SD data values must be str, bool, int, finite float or None, "
        f"got {type(value).__name__}"
    )


def _normalize_sd_properties(
    properties: Mapping[str, Any] | Sequence[tuple[str, Any]] | None,
) -> tuple[tuple[str, str], ...]:
    if properties is None:
        return ()
    if isinstance(properties, Mapping):
        raw_pairs = list(properties.items())
    elif isinstance(properties, Sequence) and not isinstance(
        properties, (str, bytes, bytearray)
    ):
        raw_pairs = []
        for item in properties:
            if (
                not isinstance(item, (tuple, list))
                or len(item) != 2
            ):
                raise MolecularWriteError(
                    "SD properties sequence must contain (tag, value) pairs"
                )
            raw_pairs.append((item[0], item[1]))
    else:
        raise MolecularWriteError(
            "SD properties must be a mapping or sequence of (tag, value) pairs"
        )
    normalized: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw_name, raw_value in raw_pairs:
        name = _sd_tag_name(raw_name)
        if name in seen:
            raise MolecularWriteError(f"duplicate SD data tag: {name!r}")
        seen.add(name)
        normalized.append((name, _sd_value_text(raw_value)))
    return tuple(normalized)


def sdf_v2000_record_with_properties(
    system: AllAtomSystem,
    *,
    model_index: int = 0,
    title: str | None = None,
    properties: Mapping[str, Any] | Sequence[tuple[str, Any]] | None = None,
) -> tuple[str, WriterReceipt]:
    """Serialize one strict SDF V2000 record with optional SD data fields.

    The molfile block is produced by :func:`sdf_v2000_string` unchanged.  When
    ``properties`` is non-empty, each property is emitted as one ``>  <TAG>``
    line, one value line and one standard SD blank separator line between
    ``M  END`` and the terminating ``$$$$``, in the caller-provided tag order
    (duplicate tags are rejected).  Values are made single-line
    deterministically: booleans become ``true``/``false``, finite floats use
    round-trip ``repr``, ``None`` becomes ``NA``, and string
    backslashes/CR/LF are escaped as ``\\\\``, ``\\r`` and ``\\n``.

    These data fields are a flat export convention only.  The bounded Engine
    v2 strict SDF ingest parser rejects data fields after ``M  END``; use an
    SD-aware reader (for example RDKit ``SDMolSupplier``) to consume them.
    """

    base_text, base_receipt = sdf_v2000_string(
        system, model_index=model_index, title=title
    )
    normalized = _normalize_sd_properties(properties)
    if not normalized:
        return base_text, base_receipt
    terminator = "M  END\n$$$$\n"
    if not base_text.endswith(terminator):
        raise MolecularWriteError("strict SDF V2000 record has an unexpected terminator")
    property_blocks: list[str] = []
    for name, value in normalized:
        property_blocks.append(f">  <{name}>\n{value}\n\n")
    text = (
        base_text[: -len("$$$$\n")]
        + "".join(property_blocks)
        + "$$$$\n"
    )
    receipt = WriterReceipt(
        format="sdf_v2000_sd_record_v1",
        atom_count=base_receipt.atom_count,
        bond_count=base_receipt.bond_count,
        model_index=base_receipt.model_index,
        limitations=(
            "single_molecule_record_with_sd_data_fields",
            "single_coordinate_model",
            "no_periodic_cell",
            "no_sanitization_or_aromaticity_perception",
            "sd_data_fields_single_line_escaped",
            "sd_data_fields_not_parsed_by_strict_engine_v2_sdf_parser",
        ),
    )
    return text, receipt


def _pose_system_with_coordinates(
    system: AllAtomSystem, coordinates: Any
) -> AllAtomSystem:
    pose_coordinates = to_numpy(coordinates, dtype=np.float64)
    if pose_coordinates.ndim == 3:
        if pose_coordinates.shape[0] != 1:
            raise MolecularWriteError(
                "each pose must contain exactly one coordinate model"
            )
        pose_coordinates = pose_coordinates[0]
    if pose_coordinates.ndim != 2 or pose_coordinates.shape[1] != 3:
        raise MolecularWriteError(
            "pose coordinates must have shape [N, 3] or [1, N, 3]"
        )
    if int(pose_coordinates.shape[0]) != int(system.atom_count):
        raise MolecularWriteError(
            f"pose coordinates contain {pose_coordinates.shape[0]} atoms but "
            f"topology contains {system.atom_count}"
        )
    if not bool(np.isfinite(pose_coordinates).all()):
        raise MolecularWriteError("pose coordinates must be finite")
    return AllAtomSystem(
        system_id=system.system_id,
        atoms=system.atoms,
        bonds=system.bonds,
        residues=system.residues,
        chains=system.chains,
        coordinates=np.ascontiguousarray(
            pose_coordinates, dtype=np.float64
        )[None, :, :],
        provenance=system.provenance,
        cell=system.cell,
        coordinate_unit=system.coordinate_unit,
        metadata=dict(system.metadata),
        schema_id=system.schema_id,
    )


def write_multi_pose_sdf(
    path: str | Path,
    system: AllAtomSystem,
    coordinates: Sequence[Any],
    *,
    titles: str | Sequence[str | None] | None = None,
    properties: Sequence[
        Mapping[str, Any] | Sequence[tuple[str, Any]] | None
    ]
    | None = None,
) -> tuple[WriterReceipt, ...]:
    """Write one SDF V2000 record per pose to ``path`` atomically.

    ``system`` supplies the topology (atom/bond/residue/chain metadata,
    including aromaticity, formal charge and stereo parity/stereo codes).
    Each entry of ``coordinates`` replaces the coordinate model for one
    record, in the provided order, and must have shape ``[N, 3]`` (or
    ``[1, N, 3]``).  ``titles`` and ``properties`` align 1:1 with the pose
    sequence; a single string title applies to every record.  Tag order,
    escaping and missing-value conventions are those of
    :func:`sdf_v2000_record_with_properties`.  The complete file is rendered
    in memory before an atomic same-directory replacement, so a validation or
    I/O failure never leaves a partial SDF file.  Returns the per-record
    receipts.
    """

    pose_coordinates = list(coordinates)
    if not pose_coordinates:
        raise MolecularWriteError(
            "write_multi_pose_sdf requires at least one pose coordinate array"
        )
    if properties is None:
        pose_properties: list[Any] = [None] * len(pose_coordinates)
    else:
        pose_properties = list(properties)
        if len(pose_properties) != len(pose_coordinates):
            raise MolecularWriteError(
                "properties must align 1:1 with pose coordinates"
            )
    if titles is None:
        pose_titles: list[str | None] = [None] * len(pose_coordinates)
    elif isinstance(titles, str):
        pose_titles = [titles] * len(pose_coordinates)
    else:
        pose_titles = list(titles)
        if len(pose_titles) != len(pose_coordinates):
            raise MolecularWriteError(
                "titles must align 1:1 with pose coordinates"
            )
    records: list[str] = []
    receipts: list[WriterReceipt] = []
    for pose_coords, title, pose_props in zip(
        pose_coordinates, pose_titles, pose_properties
    ):
        pose_system = _pose_system_with_coordinates(system, pose_coords)
        record_text, receipt = sdf_v2000_record_with_properties(
            pose_system,
            model_index=0,
            title=title,
            properties=pose_props,
        )
        records.append(record_text)
        receipts.append(receipt)

    output_path = Path(path)
    file_text = "".join(records)
    temporary_path: str | None = None
    try:
        descriptor, temporary_path = tempfile.mkstemp(
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            dir=str(output_path.parent),
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(file_text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, output_path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass
    return tuple(receipts)


__all__ = [
    "MolecularWriteError",
    "WriterReceipt",
    "pdb_string",
    "sdf_v2000_record_with_properties",
    "sdf_v2000_string",
    "write_multi_pose_sdf",
]
