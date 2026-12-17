"""R7-SF-1A molecule artifact: topology/coordinate serialization for ligand and receptor.

This module is the only owner of the per-molecule artifact layout used by
SF-1A -> SF-1B hand-off:

* ``topology.json``  — atom-ordered graph, atom typing/stereo/isotope flags,
  explicit-H parent mapping, bond order/aromaticity/stereo, and (for receptors)
  per-atom residue identity.
* ``coordinates.npy`` — ``float64`` C-order ``(n, 3)`` coordinates in the same
  atom order, unit angstrom, written and read with ``allow_pickle=False``.
* ``record.json`` — contract, molecule kind/id, counts, content digests, units,
  and optional caller-owned ``source_record`` payload.

Round-trip contract
-------------------
Writing and reading is chemistry-preserving and non-destructive:

* No RDKit sanitization or property re-derivation is performed on read; the
  reconstructed ``Mol`` receives exactly the recorded atoms, bonds, flags and
  coordinates.  The writer only *reads* an already-built RDKit molecule and
  refuses missing conformers, non-finite coordinates, unsupported bond types,
  or an inconsistent explicit-H parent graph (every explicit H must have
  exactly one heavy-atom neighbour, which is its parent).
* Coordinates are stored as little-endian IEEE-754 ``float64`` values and are
  compared/digested byte-for-byte, so a valid round-trip is bit-identical.
* Ligand residue labels are intentionally not part of the ligand artifact: the
  ligand ``residue_identity_sha256`` is the digest of the fixed empty payload
  ``{"atoms": [], "contract": ..., "molecule_kind": "ligand"}``.  Receptor
  atoms must each carry PDB residue identity; the digest covers every atom's
  ``(residue_name, chain_id, residue_number, insertion_code, atom_name)`` in
  atom order and the identity is restored on read.

No real CASF/PDB/SDF file is opened, no scorer/native extension is imported, and
no docking, minimization or production path is touched by this module.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

__all__ = [
    "MOLECULE_ARTIFACT_CONTRACT",
    "MoleculeArtifactError",
    "TOPOLOGY_FILE",
    "COORDINATES_FILE",
    "RECORD_FILE",
    "ARTIFACT_FILES",
    "write_ligand_artifact",
    "write_receptor_artifact",
    "read_ligand_artifact",
    "read_receptor_artifact",
    "verify_ligand_artifact",
    "verify_receptor_artifact",
    "artifact_digest_from_molecule",
    # error codes (stable strings)
    "ARTIFACT_CONTRACT_MISMATCH",
    "ARTIFACT_COORDINATES_INVALID",
    "ARTIFACT_DIGEST_MISMATCH",
    "ARTIFACT_DIRECTORY_INVALID",
    "ARTIFACT_EXPECTED_DIGEST_MISMATCH",
    "ARTIFACT_FILE_MISSING",
    "ARTIFACT_FILE_MALFORMED",
    "ARTIFACT_H_PARENT_INVALID",
    "ARTIFACT_ID_MISMATCH",
    "ARTIFACT_INVALID_MOLECULE",
    "ARTIFACT_KIND_MISMATCH",
    "ARTIFACT_NONFINITE_COORDINATE",
    "ARTIFACT_RECORD_INVALID",
    "ARTIFACT_SOURCE_RECORD_INVALID",
    "ARTIFACT_TOPOLOGY_INVALID",
    "ARTIFACT_UNSUPPORTED_VALUE",
    "RDKIT_UNAVAILABLE",
]

MOLECULE_ARTIFACT_CONTRACT = "r7-sf1a-molecule-artifact/1.0.0"

TOPOLOGY_FILE = "topology.json"
COORDINATES_FILE = "coordinates.npy"
RECORD_FILE = "record.json"
ARTIFACT_FILES = (TOPOLOGY_FILE, COORDINATES_FILE, RECORD_FILE)

LIGAND_KIND = "ligand"
RECEPTOR_KIND = "receptor"

UNITS = {
    "length": "angstrom",
    "coordinates_dtype": "float64",
    "coordinates_order": "C",
}

# Stable error codes (fail-closed; callers may match on these).
ARTIFACT_CONTRACT_MISMATCH = "ARTIFACT_CONTRACT_MISMATCH"
ARTIFACT_COORDINATES_INVALID = "ARTIFACT_COORDINATES_INVALID"
ARTIFACT_DIGEST_MISMATCH = "ARTIFACT_DIGEST_MISMATCH"
ARTIFACT_DIRECTORY_INVALID = "ARTIFACT_DIRECTORY_INVALID"
ARTIFACT_EXPECTED_DIGEST_MISMATCH = "ARTIFACT_EXPECTED_DIGEST_MISMATCH"
ARTIFACT_FILE_MISSING = "ARTIFACT_FILE_MISSING"
ARTIFACT_FILE_MALFORMED = "ARTIFACT_FILE_MALFORMED"
ARTIFACT_H_PARENT_INVALID = "ARTIFACT_H_PARENT_INVALID"
ARTIFACT_ID_MISMATCH = "ARTIFACT_ID_MISMATCH"
ARTIFACT_INVALID_MOLECULE = "ARTIFACT_INVALID_MOLECULE"
ARTIFACT_KIND_MISMATCH = "ARTIFACT_KIND_MISMATCH"
ARTIFACT_NONFINITE_COORDINATE = "ARTIFACT_NONFINITE_COORDINATE"
ARTIFACT_RECORD_INVALID = "ARTIFACT_RECORD_INVALID"
ARTIFACT_SOURCE_RECORD_INVALID = "ARTIFACT_SOURCE_RECORD_INVALID"
ARTIFACT_TOPOLOGY_INVALID = "ARTIFACT_TOPOLOGY_INVALID"
ARTIFACT_UNSUPPORTED_VALUE = "ARTIFACT_UNSUPPORTED_VALUE"
RDKIT_UNAVAILABLE = "RDKIT_UNAVAILABLE"

_RECORD_CORE_KEYS = frozenset(
    {
        "contract",
        "molecule_kind",
        "id",
        "atom_count",
        "bond_count",
        "heavy_atom_count",
        "explicit_hydrogen_count",
        "digests",
        "units",
    }
)
_DIGEST_KEYS = frozenset(
    {
        "topology_sha256",
        "coordinates_sha256",
        "charge_sha256",
        "identity_sha256",
        "residue_identity_sha256",
    }
)
_TOPOLOGY_KEYS = frozenset(
    {"contract", "molecule_kind", "atom_count", "bond_count", "atoms", "bonds"}
)
_ATOM_KEYS = frozenset(
    {
        "index",
        "atomic_number",
        "formal_charge",
        "aromatic",
        "hybridization",
        "chiral_tag",
        "isotope",
        "no_implicit",
        "num_explicit_hs",
        "radical_electrons",
        "hydrogen_parent_index",
        "residue_identity",
    }
)
_BOND_KEYS = frozenset(
    {"begin", "end", "order", "aromatic", "stereo", "stereo_atoms"}
)
_RESIDUE_KEYS = frozenset(
    {"residue_name", "chain_id", "residue_number", "insertion_code", "atom_name"}
)
_HEX = frozenset("0123456789abcdef")


class MoleculeArtifactError(ValueError):
    """Fail-closed molecule artifact error with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


# ---------------------------------------------------------------------------
# RDKit / primitive validation helpers
# ---------------------------------------------------------------------------


def _rdkit_chem() -> Any:
    try:
        from rdkit import Chem
    except Exception as exc:  # pragma: no cover - environment without RDKit
        raise MoleculeArtifactError(
            RDKIT_UNAVAILABLE, f"RDKit is unavailable: {exc}"
        ) from exc
    return Chem


def _canonical_json(payload: object) -> str:
    try:
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise MoleculeArtifactError(
            ARTIFACT_UNSUPPORTED_VALUE, f"payload is not canonical JSON: {exc}"
        ) from exc


def _canonical_sha256(payload: object) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_lower_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in _HEX for character in value)
    )


def _require_sha256(value: object, name: str, *, code: str) -> str:
    if not _is_lower_sha256(value):
        raise MoleculeArtifactError(
            code, f"{name} must be 64 lowercase hex characters"
        )
    assert isinstance(value, str)
    return value


def _require_int(value: object, name: str, *, code: str) -> int:
    if type(value) is not int:
        raise MoleculeArtifactError(code, f"{name} must be an integer")
    return value


def _require_bool(value: object, name: str, *, code: str) -> bool:
    if type(value) is not bool:
        raise MoleculeArtifactError(code, f"{name} must be a boolean")
    return value


def _require_text(value: object, name: str, *, code: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MoleculeArtifactError(code, f"{name} must be a non-empty string")
    if any(character in value for character in ("\x00", "\n", "\r")):
        raise MoleculeArtifactError(code, f"{name} contains a control character")
    return value


def _require_id(value: object, name: str) -> str:
    return _require_text(value, name, code=ARTIFACT_ID_MISMATCH)


def _exact_keys(
    payload: object, expected: frozenset[str], name: str, *, code: str
) -> Mapping[str, Any]:
    if not isinstance(payload, dict):
        raise MoleculeArtifactError(code, f"{name} must be a JSON object")
    keys = set(payload)
    if keys != expected:
        missing = sorted(expected - keys)
        extra = sorted(keys - expected)
        raise MoleculeArtifactError(
            code, f"{name} fields do not match contract (missing={missing}, extra={extra})"
        )
    return payload


def _reject_json_constant(value: str) -> Any:
    raise MoleculeArtifactError(
        ARTIFACT_FILE_MALFORMED, f"JSON constant {value!r} is not allowed"
    )


def _reject_duplicate_keys(pairs: Sequence[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise MoleculeArtifactError(
                ARTIFACT_FILE_MALFORMED, f"duplicate JSON key {key!r}"
            )
        result[key] = value
    return result


def _loads_strict_json(raw: bytes, name: str, *, code: str) -> Any:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MoleculeArtifactError(code, f"{name} is not UTF-8: {exc}") from exc
    try:
        return json.loads(
            text,
            parse_constant=_reject_json_constant,
            object_pairs_hook=_reject_duplicate_keys,
        )
    except MoleculeArtifactError as exc:
        if exc.code == ARTIFACT_FILE_MALFORMED:
            raise MoleculeArtifactError(code, f"{name} is malformed: {exc.message}") from exc
        raise
    except json.JSONDecodeError as exc:
        raise MoleculeArtifactError(code, f"{name} is malformed: {exc}") from exc


def _atom_digest_rows(formal_charges: Sequence[int]) -> dict[str, Any]:
    return {
        "contract": MOLECULE_ARTIFACT_CONTRACT,
        "formal_charges": [int(charge) for charge in formal_charges],
        "total_formal_charge": int(sum(formal_charges)),
    }


def _residue_digest_payload(
    molecule_kind: str, rows: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    return {
        "contract": MOLECULE_ARTIFACT_CONTRACT,
        "molecule_kind": molecule_kind,
        "atoms": [dict(row) for row in rows],
    }


def _identity_payload(
    *,
    molecule_kind: str,
    molecule_id: str,
    atom_count: int,
    bond_count: int,
    heavy_atom_count: int,
    explicit_hydrogen_count: int,
    digests: Mapping[str, str],
) -> dict[str, Any]:
    return {
        "contract": MOLECULE_ARTIFACT_CONTRACT,
        "molecule_kind": molecule_kind,
        "id": molecule_id,
        "atom_count": atom_count,
        "bond_count": bond_count,
        "heavy_atom_count": heavy_atom_count,
        "explicit_hydrogen_count": explicit_hydrogen_count,
        "topology_sha256": digests["topology_sha256"],
        "coordinates_sha256": digests["coordinates_sha256"],
        "charge_sha256": digests["charge_sha256"],
        "residue_identity_sha256": digests["residue_identity_sha256"],
    }


def _coordinates_bytes(array: np.ndarray) -> bytes:
    return np.ascontiguousarray(array, dtype=np.float64).astype(
        "<f8", copy=False
    ).tobytes(order="C")


def _coordinates_digest(array: np.ndarray) -> str:
    return hashlib.sha256(_coordinates_bytes(array)).hexdigest()


# ---------------------------------------------------------------------------
# RDKit enum / atom extraction
# ---------------------------------------------------------------------------


def _require_enum(enum_container: Any, name: object, *, what: str) -> Any:
    if not isinstance(name, str) or not name:
        raise MoleculeArtifactError(
            ARTIFACT_TOPOLOGY_INVALID, f"{what} name must be a string"
        )
    value = getattr(enum_container, name, None)
    if value is None:
        raise MoleculeArtifactError(
            ARTIFACT_TOPOLOGY_INVALID, f"unsupported {what} {name!r}"
        )
    return value


def _residue_identity_from_atom(
    molecule_kind: str, atom: Any, index: int
) -> dict[str, Any] | None:
    if molecule_kind == LIGAND_KIND:
        return None
    info = atom.GetPDBResidueInfo()
    if info is None:
        raise MoleculeArtifactError(
            ARTIFACT_TOPOLOGY_INVALID,
            f"receptor atom {index} has no PDB residue identity",
        )
    return {
        "residue_name": str(info.GetResidueName()),
        "chain_id": str(info.GetChainId()),
        "residue_number": int(info.GetResidueNumber()),
        "insertion_code": str(info.GetInsertionCode()),
        "atom_name": str(info.GetName()),
    }


def _build_topology_payload(
    molecule: Any, *, molecule_kind: str
) -> tuple[dict[str, Any], int, int, int, int]:
    Chem = _rdkit_chem()
    if not isinstance(molecule, Chem.Mol):
        raise MoleculeArtifactError(
            ARTIFACT_INVALID_MOLECULE, "molecule must be an RDKit Mol"
        )
    atom_count = int(molecule.GetNumAtoms())
    if atom_count < 1:
        raise MoleculeArtifactError(
            ARTIFACT_INVALID_MOLECULE, "molecule has no atoms"
        )
    if molecule_kind not in (LIGAND_KIND, RECEPTOR_KIND):
        raise MoleculeArtifactError(
            ARTIFACT_KIND_MISMATCH, f"unsupported molecule kind {molecule_kind!r}"
        )

    atoms: list[dict[str, Any]] = []
    heavy_count = 0
    hydrogen_count = 0
    for index, atom in enumerate(molecule.GetAtoms()):
        atomic_number = int(atom.GetAtomicNum())
        if atomic_number < 1:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID,
                f"atom {index} has non-positive atomic number {atomic_number}",
            )
        formal_charge = int(atom.GetFormalCharge())
        isotope = int(atom.GetIsotope())
        num_explicit_hs = int(atom.GetNumExplicitHs())
        radical_electrons = int(atom.GetNumRadicalElectrons())
        for name, value in (
            ("isotope", isotope),
            ("num_explicit_hs", num_explicit_hs),
            ("radical_electrons", radical_electrons),
        ):
            if value < 0:
                raise MoleculeArtifactError(
                    ARTIFACT_TOPOLOGY_INVALID,
                    f"atom {index} has negative {name}",
                )
        if atomic_number == 1:
            hydrogen_count += 1
            neighbors = list(atom.GetNeighbors())
            if len(neighbors) != 1 or int(neighbors[0].GetAtomicNum()) <= 1:
                raise MoleculeArtifactError(
                    ARTIFACT_H_PARENT_INVALID,
                    f"explicit hydrogen {index} must have exactly one heavy-atom parent",
                )
            hydrogen_parent_index: int | None = int(neighbors[0].GetIdx())
        else:
            heavy_count += 1
            hydrogen_parent_index = None
        atoms.append(
            {
                "index": index,
                "atomic_number": atomic_number,
                "formal_charge": formal_charge,
                "aromatic": bool(atom.GetIsAromatic()),
                "hybridization": str(atom.GetHybridization()),
                "chiral_tag": str(atom.GetChiralTag()),
                "isotope": isotope,
                "no_implicit": bool(atom.GetNoImplicit()),
                "num_explicit_hs": num_explicit_hs,
                "radical_electrons": radical_electrons,
                "hydrogen_parent_index": hydrogen_parent_index,
                "residue_identity": _residue_identity_from_atom(
                    molecule_kind, atom, index
                ),
            }
        )

    bonds: list[dict[str, Any]] = []
    seen_pairs: set[tuple[int, int]] = set()
    for bond in molecule.GetBonds():
        begin = int(bond.GetBeginAtomIdx())
        end = int(bond.GetEndAtomIdx())
        if begin == end or begin < 0 or end < 0 or begin >= atom_count or end >= atom_count:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID, "bond endpoints are out of range"
            )
        if begin > end:
            begin, end = end, begin
        if (begin, end) in seen_pairs:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID, "duplicate bond between the same atoms"
            )
        seen_pairs.add((begin, end))
        stereo_atoms = [int(index) for index in bond.GetStereoAtoms()]
        if len(stereo_atoms) not in (0, 2) or any(
            index < 0 or index >= atom_count for index in stereo_atoms
        ):
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID, "bond stereo atoms are invalid"
            )
        bonds.append(
            {
                "begin": begin,
                "end": end,
                "order": str(bond.GetBondType()),
                "aromatic": bool(bond.GetIsAromatic()),
                "stereo": str(bond.GetStereo()),
                "stereo_atoms": stereo_atoms,
            }
        )
    bonds.sort(key=lambda row: (row["begin"], row["end"]))
    topology = {
        "contract": MOLECULE_ARTIFACT_CONTRACT,
        "molecule_kind": molecule_kind,
        "atom_count": atom_count,
        "bond_count": len(bonds),
        "atoms": atoms,
        "bonds": bonds,
    }
    return topology, atom_count, len(bonds), heavy_count, hydrogen_count


def _molecule_coordinates(molecule: Any, atom_count: int) -> np.ndarray:
    if molecule.GetNumConformers() < 1:
        raise MoleculeArtifactError(
            ARTIFACT_COORDINATES_INVALID,
            "molecule carries no conformer; coordinates are required",
        )
    conformer = molecule.GetConformer(0)
    rows: list[list[float]] = []
    for index in range(atom_count):
        point = conformer.GetAtomPosition(index)
        xyz = [float(point.x), float(point.y), float(point.z)]
        if not all(math.isfinite(value) for value in xyz):
            raise MoleculeArtifactError(
                ARTIFACT_NONFINITE_COORDINATE,
                f"atom {index} has a non-finite coordinate",
            )
        rows.append(xyz)
    array = np.asarray(rows, dtype=np.float64)
    if array.shape != (atom_count, 3):
        raise MoleculeArtifactError(
            ARTIFACT_COORDINATES_INVALID, "coordinates shape does not match atoms"
        )
    return np.ascontiguousarray(array, dtype=np.float64)


# ---------------------------------------------------------------------------
# Topology validation
# ---------------------------------------------------------------------------


def _validate_residue_identity(
    value: object, *, molecule_kind: str, index: int
) -> dict[str, Any] | None:
    if molecule_kind == LIGAND_KIND:
        if value is not None:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID,
                f"ligand atom {index} must not carry residue identity",
            )
        return None
    if not isinstance(value, dict) or set(value) != _RESIDUE_KEYS:
        raise MoleculeArtifactError(
            ARTIFACT_TOPOLOGY_INVALID,
            f"receptor atom {index} residue identity is malformed",
        )
    return {
        "residue_name": _require_text(
            value["residue_name"],
            f"atom {index} residue_name",
            code=ARTIFACT_TOPOLOGY_INVALID,
        ),
        "chain_id": _require_string(
            value["chain_id"],
            f"atom {index} chain_id",
            code=ARTIFACT_TOPOLOGY_INVALID,
        ),
        "residue_number": _require_int(
            value["residue_number"],
            f"atom {index} residue_number",
            code=ARTIFACT_TOPOLOGY_INVALID,
        ),
        "insertion_code": _require_string(
            value["insertion_code"],
            f"atom {index} insertion_code",
            code=ARTIFACT_TOPOLOGY_INVALID,
        ),
        "atom_name": _require_text(
            value["atom_name"],
            f"atom {index} atom_name",
            code=ARTIFACT_TOPOLOGY_INVALID,
        ),
    }


def _require_string(value: object, name: str, *, code: str) -> str:
    if not isinstance(value, str):
        raise MoleculeArtifactError(code, f"{name} must be a string")
    return value


def _validate_topology(
    topology: object, *, molecule_kind: str
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    int,
    int,
    int,
    int,
    list[dict[str, Any]],
]:
    checked = _exact_keys(
        topology, _TOPOLOGY_KEYS, "topology", code=ARTIFACT_TOPOLOGY_INVALID
    )
    if checked["contract"] != MOLECULE_ARTIFACT_CONTRACT:
        raise MoleculeArtifactError(
            ARTIFACT_CONTRACT_MISMATCH,
            f"topology contract is {checked['contract']!r}",
        )
    if checked["molecule_kind"] != molecule_kind:
        raise MoleculeArtifactError(
            ARTIFACT_KIND_MISMATCH,
            f"topology molecule_kind is {checked['molecule_kind']!r}",
        )
    atom_count = _require_int(
        checked["atom_count"], "topology atom_count", code=ARTIFACT_TOPOLOGY_INVALID
    )
    bond_count = _require_int(
        checked["bond_count"], "topology bond_count", code=ARTIFACT_TOPOLOGY_INVALID
    )
    raw_atoms = checked["atoms"]
    raw_bonds = checked["bonds"]
    if not isinstance(raw_atoms, list) or atom_count < 1 or len(raw_atoms) != atom_count:
        raise MoleculeArtifactError(
            ARTIFACT_TOPOLOGY_INVALID, "topology atom list does not match atom_count"
        )
    if not isinstance(raw_bonds, list) or len(raw_bonds) != bond_count:
        raise MoleculeArtifactError(
            ARTIFACT_TOPOLOGY_INVALID, "topology bond list does not match bond_count"
        )

    atoms: list[dict[str, Any]] = []
    heavy_count = 0
    hydrogen_count = 0
    for position, raw_atom in enumerate(raw_atoms):
        atom = _exact_keys(
            raw_atom, _ATOM_KEYS, f"topology atom {position}", code=ARTIFACT_TOPOLOGY_INVALID
        )
        index = _require_int(
            atom["index"], f"atom {position} index", code=ARTIFACT_TOPOLOGY_INVALID
        )
        if index != position:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID,
                f"atom order mismatch: position {position} has index {index}",
            )
        atomic_number = _require_int(
            atom["atomic_number"],
            f"atom {position} atomic_number",
            code=ARTIFACT_TOPOLOGY_INVALID,
        )
        if atomic_number < 1:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID,
                f"atom {position} has non-positive atomic number",
            )
        if atomic_number == 1:
            hydrogen_count += 1
        else:
            heavy_count += 1
        formal_charge = _require_int(
            atom["formal_charge"],
            f"atom {position} formal_charge",
            code=ARTIFACT_TOPOLOGY_INVALID,
        )
        isotope = _require_int(
            atom["isotope"], f"atom {position} isotope", code=ARTIFACT_TOPOLOGY_INVALID
        )
        num_explicit_hs = _require_int(
            atom["num_explicit_hs"],
            f"atom {position} num_explicit_hs",
            code=ARTIFACT_TOPOLOGY_INVALID,
        )
        radical_electrons = _require_int(
            atom["radical_electrons"],
            f"atom {position} radical_electrons",
            code=ARTIFACT_TOPOLOGY_INVALID,
        )
        if min(isotope, num_explicit_hs, radical_electrons) < 0:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID, f"atom {position} has a negative counter"
            )
        aromatic = _require_bool(
            atom["aromatic"], f"atom {position} aromatic", code=ARTIFACT_TOPOLOGY_INVALID
        )
        no_implicit = _require_bool(
            atom["no_implicit"],
            f"atom {position} no_implicit",
            code=ARTIFACT_TOPOLOGY_INVALID,
        )
        hybridization = _require_text(
            atom["hybridization"],
            f"atom {position} hybridization",
            code=ARTIFACT_TOPOLOGY_INVALID,
        )
        chiral_tag = _require_text(
            atom["chiral_tag"],
            f"atom {position} chiral_tag",
            code=ARTIFACT_TOPOLOGY_INVALID,
        )
        parent = atom["hydrogen_parent_index"]
        if atomic_number == 1:
            if type(parent) is not int or parent < 0 or parent >= atom_count:
                raise MoleculeArtifactError(
                    ARTIFACT_H_PARENT_INVALID,
                    f"hydrogen atom {position} has invalid parent {parent!r}",
                )
        elif parent is not None:
            raise MoleculeArtifactError(
                ARTIFACT_H_PARENT_INVALID,
                f"heavy atom {position} must not have a hydrogen parent",
            )
        residue_identity = _validate_residue_identity(
            atom["residue_identity"], molecule_kind=molecule_kind, index=position
        )
        atoms.append(
            {
                "index": index,
                "atomic_number": atomic_number,
                "formal_charge": formal_charge,
                "aromatic": aromatic,
                "hybridization": hybridization,
                "chiral_tag": chiral_tag,
                "isotope": isotope,
                "no_implicit": no_implicit,
                "num_explicit_hs": num_explicit_hs,
                "radical_electrons": radical_electrons,
                "hydrogen_parent_index": parent,
                "residue_identity": residue_identity,
            }
        )

    bonds: list[dict[str, Any]] = []
    seen_pairs: set[tuple[int, int]] = set()
    previous_pair: tuple[int, int] | None = None
    for position, raw_bond in enumerate(raw_bonds):
        bond = _exact_keys(
            raw_bond, _BOND_KEYS, f"topology bond {position}", code=ARTIFACT_TOPOLOGY_INVALID
        )
        begin = _require_int(
            bond["begin"], f"bond {position} begin", code=ARTIFACT_TOPOLOGY_INVALID
        )
        end = _require_int(
            bond["end"], f"bond {position} end", code=ARTIFACT_TOPOLOGY_INVALID
        )
        if not (0 <= begin < end < atom_count):
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID,
                f"bond {position} endpoints are invalid: ({begin}, {end})",
            )
        pair = (begin, end)
        if pair in seen_pairs:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID, f"duplicate bond {pair}"
            )
        seen_pairs.add(pair)
        if previous_pair is not None and pair <= previous_pair:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID, "bonds are not in canonical sorted order"
            )
        previous_pair = pair
        order = _require_text(
            bond["order"], f"bond {position} order", code=ARTIFACT_TOPOLOGY_INVALID
        )
        aromatic = _require_bool(
            bond["aromatic"], f"bond {position} aromatic", code=ARTIFACT_TOPOLOGY_INVALID
        )
        stereo = _require_text(
            bond["stereo"], f"bond {position} stereo", code=ARTIFACT_TOPOLOGY_INVALID
        )
        stereo_atoms = bond["stereo_atoms"]
        if not isinstance(stereo_atoms, list) or any(
            type(value) is not int for value in stereo_atoms
        ):
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID,
                f"bond {position} stereo_atoms must be an integer list",
            )
        if len(stereo_atoms) not in (0, 2) or any(
            value < 0 or value >= atom_count for value in stereo_atoms
        ):
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID,
                f"bond {position} stereo_atoms are invalid",
            )
        bonds.append(
            {
                "begin": begin,
                "end": end,
                "order": order,
                "aromatic": aromatic,
                "stereo": stereo,
                "stereo_atoms": list(stereo_atoms),
            }
        )

    # Validate H-parent consistency against the explicit bond graph.
    incident: list[list[int]] = [[] for _ in range(atom_count)]
    for bond in bonds:
        incident[bond["begin"]].append(bond["end"])
        incident[bond["end"]].append(bond["begin"])
    for atom in atoms:
        if atom["atomic_number"] != 1:
            continue
        index = atom["index"]
        parent = atom["hydrogen_parent_index"]
        if parent is None or atoms[parent]["atomic_number"] <= 1:
            raise MoleculeArtifactError(
                ARTIFACT_H_PARENT_INVALID,
                f"hydrogen {index} parent {parent!r} is not a heavy atom",
            )
        if incident[index] != [parent]:
            raise MoleculeArtifactError(
                ARTIFACT_H_PARENT_INVALID,
                f"hydrogen {index} bond graph does not match its parent {parent}",
            )
        if parent not in incident[index]:
            raise MoleculeArtifactError(
                ARTIFACT_H_PARENT_INVALID,
                f"hydrogen {index} is not bonded to its parent {parent}",
            )

    residue_rows = [
        {"index": atom["index"], **atom["residue_identity"]}
        for atom in atoms
        if atom["residue_identity"] is not None
    ]
    return atoms, bonds, atom_count, bond_count, heavy_count, hydrogen_count, residue_rows


# ---------------------------------------------------------------------------
# Molecule reconstruction
# ---------------------------------------------------------------------------


def _molecule_from_topology(
    atoms: Sequence[Mapping[str, Any]],
    bonds: Sequence[Mapping[str, Any]],
    *,
    molecule_kind: str,
    coordinates: np.ndarray,
) -> Any:
    Chem = _rdkit_chem()
    rw = Chem.RWMol()
    for atom in atoms:
        rd_atom = Chem.Atom(int(atom["atomic_number"]))
        rd_atom.SetFormalCharge(int(atom["formal_charge"]))
        rd_atom.SetIsAromatic(bool(atom["aromatic"]))
        rd_atom.SetIsotope(int(atom["isotope"]))
        rd_atom.SetNoImplicit(bool(atom["no_implicit"]))
        rd_atom.SetNumExplicitHs(int(atom["num_explicit_hs"]))
        rd_atom.SetNumRadicalElectrons(int(atom["radical_electrons"]))
        rd_atom.SetChiralTag(
            _require_enum(
                Chem.ChiralType, atom["chiral_tag"], what="chiral tag"
            )
        )
        rd_atom.SetHybridization(
            _require_enum(
                Chem.HybridizationType, atom["hybridization"], what="hybridization"
            )
        )
        rw.AddAtom(rd_atom)

    for atom in atoms:
        if atom["residue_identity"] is None:
            continue
        if molecule_kind != RECEPTOR_KIND:
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID,
                "ligand atom must not carry residue identity",
            )
        identity = atom["residue_identity"]
        info = Chem.AtomPDBResidueInfo()
        info.SetResidueName(identity["residue_name"])
        info.SetChainId(identity["chain_id"])
        info.SetResidueNumber(int(identity["residue_number"]))
        info.SetInsertionCode(identity["insertion_code"])
        info.SetName(identity["atom_name"])
        rw.GetAtomWithIdx(int(atom["index"])).SetPDBResidueInfo(info)

    for bond in bonds:
        bond_type = _require_enum(
            Chem.BondType, bond["order"], what="bond type"
        )
        stereo = _require_enum(
            Chem.BondStereo, bond["stereo"], what="bond stereo"
        )
        rw.AddBond(int(bond["begin"]), int(bond["end"]), bond_type)
        rd_bond = rw.GetBondBetweenAtoms(int(bond["begin"]), int(bond["end"]))
        if rd_bond is None:  # pragma: no cover - AddBond just created it
            raise MoleculeArtifactError(
                ARTIFACT_TOPOLOGY_INVALID, "bond reconstruction failed"
            )
        rd_bond.SetIsAromatic(bool(bond["aromatic"]))
        rd_bond.SetStereo(stereo)
        stereo_atoms = bond["stereo_atoms"]
        if len(stereo_atoms) == 2:
            rd_bond.SetStereoAtoms(int(stereo_atoms[0]), int(stereo_atoms[1]))

    molecule = rw.GetMol()
    # Property cache only (explicit/implicit valence bookkeeping required by
    # RDKit accessors such as GetTotalValence).  This does not sanitize the
    # molecule, perceive aromaticity/rings, or alter the recorded chemistry.
    molecule.UpdatePropertyCache(strict=False)
    conformer = Chem.Conformer(len(atoms))
    conformer.Set3D(True)
    for index in range(len(atoms)):
        x = float(coordinates[index, 0])
        y = float(coordinates[index, 1])
        z = float(coordinates[index, 2])
        conformer.SetAtomPosition(index, (x, y, z))
    molecule.AddConformer(conformer, assignId=True)
    return molecule


def _artifact_mapping(
    *,
    digests: Mapping[str, str],
    atom_count: int,
    bond_count: int,
    heavy_atom_count: int,
    explicit_hydrogen_count: int,
    file_sha256: Mapping[str, str],
) -> dict[str, Any]:
    return {
        "contract": MOLECULE_ARTIFACT_CONTRACT,
        "topology_sha256": digests["topology_sha256"],
        "coordinates_sha256": digests["coordinates_sha256"],
        "charge_sha256": digests["charge_sha256"],
        "identity_sha256": digests["identity_sha256"],
        "atom_count": atom_count,
        "bond_count": bond_count,
        "heavy_atom_count": heavy_atom_count,
        "explicit_hydrogen_count": explicit_hydrogen_count,
        "residue_identity_sha256": digests["residue_identity_sha256"],
        "file_sha256": {
            TOPOLOGY_FILE: file_sha256[TOPOLOGY_FILE],
            COORDINATES_FILE: file_sha256[COORDINATES_FILE],
            RECORD_FILE: file_sha256[RECORD_FILE],
        },
    }


# ---------------------------------------------------------------------------
# Public verification / reading
# ---------------------------------------------------------------------------


def _artifact_paths(directory: str | Path) -> tuple[Path, Path, Path, Path]:
    try:
        root = Path(directory)
    except TypeError as exc:
        raise MoleculeArtifactError(
            ARTIFACT_DIRECTORY_INVALID, "artifact directory is not path-like"
        ) from exc
    if not root.exists() or not root.is_dir():
        raise MoleculeArtifactError(
            ARTIFACT_DIRECTORY_INVALID, f"artifact directory is missing: {root}"
        )
    if root.is_symlink():
        raise MoleculeArtifactError(
            ARTIFACT_DIRECTORY_INVALID, "artifact directory must not be a symlink"
        )
    paths: list[Path] = []
    for name in ARTIFACT_FILES:
        path = root / name
        if not path.exists():
            raise MoleculeArtifactError(
                ARTIFACT_FILE_MISSING, f"missing artifact file {name}"
            )
        if path.is_symlink() or not path.is_file():
            raise MoleculeArtifactError(
                ARTIFACT_FILE_MALFORMED, f"artifact file is not a regular file: {name}"
            )
        paths.append(path)
    return root, paths[0], paths[1], paths[2]


def _verify_artifact(
    directory: str | Path, *, molecule_kind: str, molecule_id: str
) -> tuple[Any, dict[str, Any]]:
    _require_id(molecule_id, "molecule id")
    _, topology_path, coordinates_path, record_path = _artifact_paths(directory)

    record_bytes = record_path.read_bytes()
    topology_bytes = topology_path.read_bytes()
    record = _loads_strict_json(
        record_bytes, RECORD_FILE, code=ARTIFACT_RECORD_INVALID
    )
    if not isinstance(record, dict):
        raise MoleculeArtifactError(
            ARTIFACT_RECORD_INVALID, "record.json must be a JSON object"
        )
    missing = _RECORD_CORE_KEYS - set(record)
    if missing:
        raise MoleculeArtifactError(
            ARTIFACT_RECORD_INVALID,
            f"record.json is missing core fields: {sorted(missing)}",
        )
    if record["contract"] != MOLECULE_ARTIFACT_CONTRACT:
        raise MoleculeArtifactError(
            ARTIFACT_CONTRACT_MISMATCH,
            f"record contract is {record['contract']!r}",
        )
    if record["molecule_kind"] != molecule_kind:
        raise MoleculeArtifactError(
            ARTIFACT_KIND_MISMATCH,
            f"record molecule_kind is {record['molecule_kind']!r}, expected {molecule_kind!r}",
        )
    if record["id"] != molecule_id:
        raise MoleculeArtifactError(
            ARTIFACT_ID_MISMATCH,
            f"record id is {record['id']!r}, expected {molecule_id!r}",
        )
    if (
        "source_record" in record
        or "source_record_sha256" in record
    ):
        if "source_record" not in record or "source_record_sha256" not in record:
            raise MoleculeArtifactError(
                ARTIFACT_SOURCE_RECORD_INVALID,
                "source_record and source_record_sha256 must be present together",
            )
        source_record = record["source_record"]
        if not isinstance(source_record, dict):
            raise MoleculeArtifactError(
                ARTIFACT_SOURCE_RECORD_INVALID, "source_record must be a JSON object"
            )
        source_sha = _require_sha256(
            record["source_record_sha256"],
            "source_record_sha256",
            code=ARTIFACT_SOURCE_RECORD_INVALID,
        )
        if _canonical_sha256(source_record) != source_sha:
            raise MoleculeArtifactError(
                ARTIFACT_SOURCE_RECORD_INVALID,
                "source_record_sha256 does not match source_record",
            )

    atom_count = _require_int(
        record["atom_count"], "record atom_count", code=ARTIFACT_RECORD_INVALID
    )
    bond_count = _require_int(
        record["bond_count"], "record bond_count", code=ARTIFACT_RECORD_INVALID
    )
    heavy_atom_count = _require_int(
        record["heavy_atom_count"],
        "record heavy_atom_count",
        code=ARTIFACT_RECORD_INVALID,
    )
    explicit_hydrogen_count = _require_int(
        record["explicit_hydrogen_count"],
        "record explicit_hydrogen_count",
        code=ARTIFACT_RECORD_INVALID,
    )
    if min(atom_count, bond_count, heavy_atom_count, explicit_hydrogen_count) < 0:
        raise MoleculeArtifactError(
            ARTIFACT_RECORD_INVALID, "record counts must be non-negative"
        )
    digests = record["digests"]
    if not isinstance(digests, dict) or set(digests) != _DIGEST_KEYS:
        raise MoleculeArtifactError(
            ARTIFACT_RECORD_INVALID, "record digests are malformed"
        )
    for key in _DIGEST_KEYS:
        _require_sha256(digests[key], f"record digests.{key}", code=ARTIFACT_RECORD_INVALID)
    units = record["units"]
    expected_units = {
        "length": UNITS["length"],
        "coordinates_dtype": UNITS["coordinates_dtype"],
        "coordinates_order": UNITS["coordinates_order"],
        "coordinates_shape": [atom_count, 3],
    }
    if not isinstance(units, dict) or units != expected_units:
        raise MoleculeArtifactError(
            ARTIFACT_RECORD_INVALID,
            "record units do not match contract",
        )

    topology = _loads_strict_json(
        topology_bytes, TOPOLOGY_FILE, code=ARTIFACT_TOPOLOGY_INVALID
    )
    (
        atoms,
        bonds,
        topology_atom_count,
        topology_bond_count,
        topology_heavy_count,
        topology_hydrogen_count,
        residue_rows,
    ) = _validate_topology(topology, molecule_kind=molecule_kind)
    if topology["contract"] != record["contract"]:
        raise MoleculeArtifactError(
            ARTIFACT_CONTRACT_MISMATCH, "topology and record contracts differ"
        )
    if topology["molecule_kind"] != record["molecule_kind"]:
        raise MoleculeArtifactError(
            ARTIFACT_KIND_MISMATCH, "topology and record molecule kinds differ"
        )
    if (
        topology_atom_count != atom_count
        or topology_bond_count != bond_count
        or topology_heavy_count != heavy_atom_count
        or topology_hydrogen_count != explicit_hydrogen_count
        or topology_heavy_count + topology_hydrogen_count != atom_count
    ):
        raise MoleculeArtifactError(
            ARTIFACT_TOPOLOGY_INVALID,
            "record counts do not match topology content",
        )

    computed_topology_sha = _canonical_sha256(topology)
    if computed_topology_sha != digests["topology_sha256"]:
        raise MoleculeArtifactError(
            ARTIFACT_DIGEST_MISMATCH,
            "topology digest mismatch (atom order or topology changed)",
        )
    formal_charges = [int(atom["formal_charge"]) for atom in atoms]
    computed_charge_sha = _canonical_sha256(_atom_digest_rows(formal_charges))
    if computed_charge_sha != digests["charge_sha256"]:
        raise MoleculeArtifactError(
            ARTIFACT_DIGEST_MISMATCH, "formal charge digest mismatch"
        )
    computed_residue_sha = _canonical_sha256(
        _residue_digest_payload(molecule_kind, residue_rows)
    )
    if computed_residue_sha != digests["residue_identity_sha256"]:
        raise MoleculeArtifactError(
            ARTIFACT_DIGEST_MISMATCH, "residue identity digest mismatch"
        )

    try:
        with coordinates_path.open("rb") as handle:
            coordinates = np.load(handle, allow_pickle=False)
    except MoleculeArtifactError:
        raise
    except Exception as exc:
        raise MoleculeArtifactError(
            ARTIFACT_COORDINATES_INVALID,
            f"coordinates.npy cannot be loaded without pickle: {exc}",
        ) from exc
    if not isinstance(coordinates, np.ndarray):
        raise MoleculeArtifactError(
            ARTIFACT_COORDINATES_INVALID, "coordinates.npy does not hold an array"
        )
    if coordinates.dtype != np.dtype(np.float64):
        raise MoleculeArtifactError(
            ARTIFACT_COORDINATES_INVALID,
            f"coordinates dtype is {coordinates.dtype}, expected float64",
        )
    if coordinates.ndim != 2 or coordinates.shape != (atom_count, 3):
        raise MoleculeArtifactError(
            ARTIFACT_COORDINATES_INVALID,
            f"coordinates shape is {coordinates.shape}, expected {(atom_count, 3)}",
        )
    if not coordinates.flags.c_contiguous:
        raise MoleculeArtifactError(
            ARTIFACT_COORDINATES_INVALID, "coordinates must be C-contiguous"
        )
    if not bool(np.isfinite(coordinates).all()):
        raise MoleculeArtifactError(
            ARTIFACT_NONFINITE_COORDINATE,
            "coordinates contain a non-finite value",
        )
    computed_coordinates_sha = _coordinates_digest(coordinates)
    if computed_coordinates_sha != digests["coordinates_sha256"]:
        raise MoleculeArtifactError(
            ARTIFACT_DIGEST_MISMATCH, "coordinate digest mismatch"
        )

    computed_identity_sha = _canonical_sha256(
        _identity_payload(
            molecule_kind=molecule_kind,
            molecule_id=molecule_id,
            atom_count=atom_count,
            bond_count=bond_count,
            heavy_atom_count=heavy_atom_count,
            explicit_hydrogen_count=explicit_hydrogen_count,
            digests=digests,
        )
    )
    if computed_identity_sha != digests["identity_sha256"]:
        raise MoleculeArtifactError(
            ARTIFACT_DIGEST_MISMATCH, "identity digest mismatch"
        )

    molecule = _molecule_from_topology(
        atoms,
        bonds,
        molecule_kind=molecule_kind,
        coordinates=coordinates,
    )
    file_sha256 = {
        TOPOLOGY_FILE: _sha256_bytes(topology_bytes),
        COORDINATES_FILE: _sha256_file(coordinates_path),
        RECORD_FILE: _sha256_bytes(record_bytes),
    }
    mapping = _artifact_mapping(
        digests=digests,
        atom_count=atom_count,
        bond_count=bond_count,
        heavy_atom_count=heavy_atom_count,
        explicit_hydrogen_count=explicit_hydrogen_count,
        file_sha256=file_sha256,
    )
    return molecule, mapping


def _check_expected_digest(
    mapping: Mapping[str, Any], key: str, expected: object
) -> None:
    if expected is None:
        return
    expected_sha = _require_sha256(
        expected, f"expected_{key}", code=ARTIFACT_EXPECTED_DIGEST_MISMATCH
    )
    if mapping[key] != expected_sha:
        raise MoleculeArtifactError(
            ARTIFACT_EXPECTED_DIGEST_MISMATCH,
            f"artifact {key} does not match the expected digest",
        )


def verify_ligand_artifact(
    directory: str | Path,
    *,
    candidate_id: str,
    expected_topology_sha256: str | None = None,
    expected_coordinates_sha256: str | None = None,
    expected_charge_sha256: str | None = None,
) -> dict[str, Any]:
    """Validate a ligand artifact and return its exact digest mapping."""

    _, mapping = _verify_artifact(
        directory, molecule_kind=LIGAND_KIND, molecule_id=candidate_id
    )
    _check_expected_digest(mapping, "topology_sha256", expected_topology_sha256)
    _check_expected_digest(mapping, "coordinates_sha256", expected_coordinates_sha256)
    _check_expected_digest(mapping, "charge_sha256", expected_charge_sha256)
    return mapping


def verify_receptor_artifact(
    directory: str | Path,
    *,
    target_id: str,
    expected_topology_sha256: str | None = None,
    expected_coordinates_sha256: str | None = None,
    expected_charge_sha256: str | None = None,
) -> dict[str, Any]:
    """Validate a receptor artifact and return its exact digest mapping."""

    _, mapping = _verify_artifact(
        directory, molecule_kind=RECEPTOR_KIND, molecule_id=target_id
    )
    _check_expected_digest(mapping, "topology_sha256", expected_topology_sha256)
    _check_expected_digest(mapping, "coordinates_sha256", expected_coordinates_sha256)
    _check_expected_digest(mapping, "charge_sha256", expected_charge_sha256)
    return mapping


def read_ligand_artifact(
    directory: str | Path, *, candidate_id: str
) -> tuple[Any, dict[str, Any]]:
    """Reconstruct the ligand Mol and validated mapping from an artifact."""

    return _verify_artifact(
        directory, molecule_kind=LIGAND_KIND, molecule_id=candidate_id
    )


def read_receptor_artifact(
    directory: str | Path, *, target_id: str
) -> tuple[Any, dict[str, Any]]:
    """Reconstruct the receptor Mol and validated mapping from an artifact."""

    return _verify_artifact(
        directory, molecule_kind=RECEPTOR_KIND, molecule_id=target_id
    )


# ---------------------------------------------------------------------------
# Public writing
# ---------------------------------------------------------------------------


def _atomic_write_bytes(directory: Path, name: str, payload: bytes) -> None:
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{name}.", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, directory / name)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _atomic_save_coordinates(
    directory: Path, name: str, coordinates: np.ndarray
) -> None:
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{name}.", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            np.save(handle, coordinates, allow_pickle=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, directory / name)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _normalize_source_record(source_record: object) -> tuple[dict[str, Any], str] | None:
    if source_record is None:
        return None
    if not isinstance(source_record, Mapping):
        raise MoleculeArtifactError(
            ARTIFACT_SOURCE_RECORD_INVALID,
            "source_record must be a JSON object mapping",
        )
    canonical = _canonical_json(dict(source_record))
    payload = _loads_strict_json(
        canonical.encode("utf-8"),
        "source_record",
        code=ARTIFACT_SOURCE_RECORD_INVALID,
    )
    if not isinstance(payload, dict):
        raise MoleculeArtifactError(
            ARTIFACT_SOURCE_RECORD_INVALID, "source_record must be a JSON object"
        )
    return payload, _sha256_bytes(canonical.encode("utf-8"))


def _write_artifact(
    directory: str | Path,
    molecule: Any,
    *,
    molecule_kind: str,
    molecule_id: str,
    source_record: object,
) -> dict[str, Any]:
    _require_id(molecule_id, "molecule id")
    normalized_source = _normalize_source_record(source_record)
    topology, atom_count, bond_count, heavy_count, hydrogen_count = (
        _build_topology_payload(molecule, molecule_kind=molecule_kind)
    )
    coordinates = _molecule_coordinates(molecule, atom_count)
    topology_sha = _canonical_sha256(topology)
    coordinates_sha = _coordinates_digest(coordinates)
    charges = [int(atom["formal_charge"]) for atom in topology["atoms"]]
    charge_sha = _canonical_sha256(_atom_digest_rows(charges))
    residue_rows = [
        {"index": atom["index"], **atom["residue_identity"]}
        for atom in topology["atoms"]
        if atom["residue_identity"] is not None
    ]
    residue_sha = _canonical_sha256(
        _residue_digest_payload(molecule_kind, residue_rows)
    )
    digests = {
        "topology_sha256": topology_sha,
        "coordinates_sha256": coordinates_sha,
        "charge_sha256": charge_sha,
        "residue_identity_sha256": residue_sha,
    }
    identity_sha = _canonical_sha256(
        _identity_payload(
            molecule_kind=molecule_kind,
            molecule_id=molecule_id,
            atom_count=atom_count,
            bond_count=bond_count,
            heavy_atom_count=heavy_count,
            explicit_hydrogen_count=hydrogen_count,
            digests={**digests, "identity_sha256": ""},
        )
    )
    digests["identity_sha256"] = identity_sha
    record: dict[str, Any] = {
        "contract": MOLECULE_ARTIFACT_CONTRACT,
        "molecule_kind": molecule_kind,
        "id": molecule_id,
        "atom_count": atom_count,
        "bond_count": bond_count,
        "heavy_atom_count": heavy_count,
        "explicit_hydrogen_count": hydrogen_count,
        "digests": {
            "topology_sha256": topology_sha,
            "coordinates_sha256": coordinates_sha,
            "charge_sha256": charge_sha,
            "identity_sha256": identity_sha,
            "residue_identity_sha256": residue_sha,
        },
        "units": {
            "length": UNITS["length"],
            "coordinates_dtype": UNITS["coordinates_dtype"],
            "coordinates_order": UNITS["coordinates_order"],
            "coordinates_shape": [atom_count, 3],
        },
    }
    if normalized_source is not None:
        source_payload, source_sha = normalized_source
        record["source_record"] = source_payload
        record["source_record_sha256"] = source_sha

    try:
        root = Path(directory)
    except TypeError as exc:
        raise MoleculeArtifactError(
            ARTIFACT_DIRECTORY_INVALID, "artifact directory is not path-like"
        ) from exc
    if root.exists() and not root.is_dir():
        raise MoleculeArtifactError(
            ARTIFACT_DIRECTORY_INVALID, f"artifact path is not a directory: {root}"
        )
    if root.is_symlink():
        raise MoleculeArtifactError(
            ARTIFACT_DIRECTORY_INVALID, "artifact directory must not be a symlink"
        )
    root.mkdir(parents=True, exist_ok=True)

    _atomic_write_bytes(
        root, TOPOLOGY_FILE, _canonical_json(topology).encode("utf-8")
    )
    _atomic_save_coordinates(root, COORDINATES_FILE, coordinates)
    _atomic_write_bytes(root, RECORD_FILE, _canonical_json(record).encode("utf-8"))
    if molecule_kind == LIGAND_KIND:
        return verify_ligand_artifact(root, candidate_id=molecule_id)
    return verify_receptor_artifact(root, target_id=molecule_id)


def write_ligand_artifact(
    directory: str | Path,
    molecule: Any,
    *,
    candidate_id: str,
    source_record: object = None,
) -> dict[str, Any]:
    """Serialize a ligand molecule into the R7-SF-1A molecule artifact layout."""

    return _write_artifact(
        directory,
        molecule,
        molecule_kind=LIGAND_KIND,
        molecule_id=candidate_id,
        source_record=source_record,
    )


def write_receptor_artifact(
    directory: str | Path,
    molecule: Any,
    *,
    target_id: str,
    source_record: object = None,
) -> dict[str, Any]:
    """Serialize a receptor molecule into the R7-SF-1A molecule artifact layout."""

    return _write_artifact(
        directory,
        molecule,
        molecule_kind=RECEPTOR_KIND,
        molecule_id=target_id,
        source_record=source_record,
    )


def artifact_digest_from_molecule(
    molecule: Any, *, molecule_kind: str, molecule_id: str
) -> dict[str, Any]:
    """Compute the artifact mapping for an in-memory molecule without writing files.

    This mirrors the writer's content digests except ``file_sha256``, which only
    exists for persisted artifacts.  It is useful for pre-write identity checks.
    """

    _require_id(molecule_id, "molecule id")
    topology, atom_count, bond_count, heavy_count, hydrogen_count = (
        _build_topology_payload(molecule, molecule_kind=molecule_kind)
    )
    coordinates = _molecule_coordinates(molecule, atom_count)
    digests = {
        "topology_sha256": _canonical_sha256(topology),
        "coordinates_sha256": _coordinates_digest(coordinates),
        "charge_sha256": _canonical_sha256(
            _atom_digest_rows([int(atom["formal_charge"]) for atom in topology["atoms"]])
        ),
    }
    residue_rows = [
        {"index": atom["index"], **atom["residue_identity"]}
        for atom in topology["atoms"]
        if atom["residue_identity"] is not None
    ]
    digests["residue_identity_sha256"] = _canonical_sha256(
        _residue_digest_payload(molecule_kind, residue_rows)
    )
    digests["identity_sha256"] = _canonical_sha256(
        _identity_payload(
            molecule_kind=molecule_kind,
            molecule_id=molecule_id,
            atom_count=atom_count,
            bond_count=bond_count,
            heavy_atom_count=heavy_count,
            explicit_hydrogen_count=hydrogen_count,
            digests=digests,
        )
    )
    return {
        "contract": MOLECULE_ARTIFACT_CONTRACT,
        "topology_sha256": digests["topology_sha256"],
        "coordinates_sha256": digests["coordinates_sha256"],
        "charge_sha256": digests["charge_sha256"],
        "identity_sha256": digests["identity_sha256"],
        "residue_identity_sha256": digests["residue_identity_sha256"],
        "atom_count": atom_count,
        "bond_count": bond_count,
        "heavy_atom_count": heavy_count,
        "explicit_hydrogen_count": hydrogen_count,
    }
