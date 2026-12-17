"""Deterministic frozen-complex provider for the R7 SF-1A preparation runner.

This module turns a SHA-pinned synthetic/approved 1gpk complex PDB into the
``FrozenComplexInput`` expected by the runner.  It is deliberately independent
of any real CASF path: the caller names every file, and every file's raw bytes
must match a caller-supplied SHA-256 before parsing.

Receptor policy (``docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md``):

* only ``ATOM`` records (protein polymer) are receptor atoms;
* receptor hydrogens are excluded (the frozen policy is heavy-atom-only);
* the first PDB model only is used;
* alternate locations are resolved by highest occupancy, then the smallest
  alternate-location label (``A`` before ``B``); duplicates are rejected;
* insertion codes and PDB atom order are preserved;
* ``HETATM`` residues (cofactors, waters, and the reference ligand) are not
  receptor atoms and are recorded in a deterministic exclusion report.

The reference molecule is the ``HUP:A:1540 `` HETATM residue, 18 heavy atoms,
coordinates taken unchanged from the frozen complex.  The pocket is the entire
receptor atom universe (``pocket_definition="all_receptor_atoms"``): the frozen
policy defines no distance cutoff, and Mol1 is diagnostics-only in the runner.

No docking, scoring, minimisation or chemistry sanitisation happens here.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import r7_1gpk_preparation as prep
from . import r7_1gpk_preparation_runner as runner

__all__ = ["FrozenPDBComplexProvider"]

FRAME_FREEZE_CONTRACT = "r7-1a3b-correspondence/1.0.0"
#: New distinct reference-mapping artifact contract.  The legacy
#: ``r7-sf1a-reference-mapping/1.0.0`` object conflated the REV7 result digest
#: with the artifact byte SHA and is rejected.
REFERENCE_MAPPING_ARTIFACT_CONTRACT = prep.REFERENCE_MAPPING_ARTIFACT_CONTRACT
REFERENCE_MAPPING_CONTRACT = REFERENCE_MAPPING_ARTIFACT_CONTRACT
REFERENCE_REV7_MAPPING_CONTRACT = "r7-1b7-correspondence/1.0.0"
REFERENCE_COORDINATES_STATUS = prep.REFERENCE_COORDINATES_STATUS
REFERENCE_HEAVY_ELEMENT_COUNTS = {"C": 15, "N": 2, "O": 1}
REFERENCE_HEAVY_ATOM_COUNT = prep.REFERENCE_LIGAND_ATOM_COUNT
POCKET_DEFINITION = "all_receptor_atoms"
WATER_RESIDUE_NAMES = frozenset({"HOH", "WAT", "DOD", "H2O", "SOL"})
_MAX_PDB_LINE_LENGTH = 80


@dataclass(frozen=True, slots=True)
class _PdbAtom:
    record: str
    serial: int
    name: str
    altloc: str
    resname: str
    chain: str
    resseq: int
    icode: str
    x: float
    y: float
    z: float
    occupancy: float
    bfactor: float
    element: str
    charge: str
    order: int

    @property
    def residue_key(self) -> str:
        # The frozen evidence convention keeps the insertion-code column, so a
        # blank iCode is a trailing space (``HUP:A:1540 `` / ``NAG:B:1 ``).
        return (
            f"{self.resname}:{self.chain}:{self.resseq}"
            f"{self.icode if self.icode else ' '}"
        )

    @property
    def atom_key(self) -> tuple[str, int, str, str, str]:
        return (self.chain, self.resseq, self.icode, self.resname, self.name)

    @property
    def is_hydrogen(self) -> bool:
        return self.element == "H"

    @property
    def is_water(self) -> bool:
        return self.resname.upper() in WATER_RESIDUE_NAMES

    @property
    def is_reference(self) -> bool:
        return (
            self.resname.upper() == "HUP"
            and self.chain == "A"
            and self.resseq == 1540
            and not self.icode.strip()
        )


def _error(code: str, message: str) -> prep.PreparationError:
    return prep.PreparationError(code, message)


def _element_from_line(line: str, name: str) -> str:
    explicit = line[76:78].strip().upper() if len(line) >= 78 else ""
    if explicit:
        if explicit in {"D", "2H"}:
            return "H"
        return explicit
    stripped = name.lstrip("0123456789")
    if not stripped:
        raise _error(
            runner.FRAME_COMPLEX_SHA_MISMATCH,
            "ATOM/HETATM record has no inferable element",
        )
    if stripped[0].upper() == "H":
        return "H"
    return stripped[0].upper()


def _parse_float(
    line: str, start: int, end: int, *, field: str, default: float | None = None
) -> float:
    raw = line[start:end].strip() if len(line) > start else ""
    if not raw and default is not None:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise _error(
            runner.FRAME_COMPLEX_SHA_MISMATCH,
            f"ATOM/HETATM field {field} is not numeric",
        ) from exc
    if not math.isfinite(value):
        raise _error(
            runner.FRAME_COMPLEX_SHA_MISMATCH,
            f"ATOM/HETATM field {field} is not finite",
        )
    return value


def _parse_pdb_atoms(text: str) -> tuple[_PdbAtom, ...]:
    """Parse the first PDB model into an ordered, validated atom tuple."""

    if not isinstance(text, str) or not text.strip():
        raise _error(
            runner.FRAME_COMPLEX_SHA_MISMATCH,
            "complex PDB is empty",
        )
    atoms: list[_PdbAtom] = []
    started_model = False
    finished_model = False
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r\n")
        record = line[:6].strip().upper()
        if record == "MODEL":
            if started_model:
                finished_model = True
                break
            started_model = True
            continue
        if record == "ENDMDL":
            if started_model:
                finished_model = True
                break
            continue
        if finished_model or record not in {"ATOM", "HETATM"}:
            continue
        if len(line) < 54:
            raise _error(
                runner.FRAME_COMPLEX_SHA_MISMATCH,
                "ATOM/HETATM record is shorter than the fixed PDB columns",
            )
        name = line[12:16].strip()
        if not name or len(name) > 4:
            raise _error(
                runner.FRAME_COMPLEX_SHA_MISMATCH,
                "ATOM/HETATM atom name is malformed",
            )
        try:
            serial = int(line[6:11].strip() or "0")
            resseq = int(line[22:26].strip())
        except ValueError as exc:
            raise _error(
                runner.FRAME_COMPLEX_SHA_MISMATCH,
                "ATOM/HETATM serial or residue sequence is malformed",
            ) from exc
        resname = line[17:20].strip().upper()
        if not resname:
            raise _error(
                runner.FRAME_COMPLEX_SHA_MISMATCH,
                "ATOM/HETATM residue name is missing",
            )
        atoms.append(
            _PdbAtom(
                record="ATOM" if record == "ATOM" else "HETATM",
                serial=serial,
                name=name,
                altloc=line[16:17].strip(),
                resname=resname,
                chain=line[21:22].strip(),
                resseq=resseq,
                icode=line[26:27].strip(),
                x=_parse_float(line, 30, 38, field="x"),
                y=_parse_float(line, 38, 46, field="y"),
                z=_parse_float(line, 46, 54, field="z"),
                occupancy=_parse_float(line, 54, 60, field="occupancy", default=1.0),
                bfactor=_parse_float(line, 60, 66, field="bfactor", default=0.0),
                element=_element_from_line(line, name),
                charge=line[78:80].strip() if len(line) >= 80 else "",
                order=len(atoms),
            )
        )
    if not atoms:
        raise _error(
            runner.FRAME_COMPLEX_SHA_MISMATCH,
            "complex PDB contains no ATOM/HETATM records",
        )
    return tuple(atoms)


def _select_alternate_locations(
    atoms: tuple[_PdbAtom, ...] | list[_PdbAtom], *, code: str, context: str
) -> tuple[tuple[_PdbAtom, ...], int]:
    """Keep the policy-winning alternate location for every atom identity."""

    selected: dict[tuple[str, int, str, str, str], _PdbAtom] = {}
    discarded = 0
    for atom in atoms:
        key = atom.atom_key
        incumbent = selected.get(key)
        if incumbent is None:
            selected[key] = atom
            continue
        if atom.altloc == incumbent.altloc:
            raise _error(
                code,
                f"{context} contains duplicate atom {atom.resname}:{atom.chain}:"
                f"{atom.resseq}{atom.icode}:{atom.name} altloc {atom.altloc!r}",
            )
        discarded += 1
        if (-atom.occupancy, atom.altloc) < (
            -incumbent.occupancy,
            incumbent.altloc,
        ):
            selected[key] = atom
    ordered = tuple(sorted(selected.values(), key=lambda item: item.order))
    return ordered, discarded


def _format_pdb_line(atom: _PdbAtom) -> str:
    if len(atom.name) > 4 or len(atom.altloc) > 1 or len(atom.icode) > 1:
        raise _error(
            runner.FRAME_COMPLEX_SHA_MISMATCH,
            "selected PDB atom cannot be formatted in fixed columns",
        )
    # Alternate locations were already resolved by the policy.  Emitting the
    # winning altloc label would make RDKit perform its own altloc selection
    # and discard e.g. a lone ``B`` record, so the resolved atom is written
    # with a blank altloc column and the original order is retained.
    line = (
        f"{atom.record:<6}{atom.serial:>5d} {atom.name:>4} "
        f"{atom.resname:>3} {atom.chain:1}{atom.resseq:>4d}{atom.icode:1}   "
        f"{atom.x:8.3f}{atom.y:8.3f}{atom.z:8.3f}"
        f"{atom.occupancy:6.2f}{atom.bfactor:6.2f}          "
        f"{atom.element:>2}{atom.charge:>2}"
    )
    return line[:_MAX_PDB_LINE_LENGTH]


def _build_molecule(
    atoms: tuple[_PdbAtom, ...],
    *,
    context: str,
    code: str,
    proximity_bonding: bool,
) -> Any:
    if not atoms:
        raise _error(code, f"{context} has no atoms")
    block = "\n".join(_format_pdb_line(atom) for atom in atoms) + "\n"
    Chemistry = prep._rdkit_chem()
    try:
        molecule = Chemistry.MolFromPDBBlock(
            block,
            sanitize=False,
            removeHs=False,
            proximityBonding=proximity_bonding,
        )
    except Exception as exc:
        raise _error(code, f"{context} PDB could not be parsed: {exc}") from exc
    if molecule is None:
        raise _error(code, f"{context} PDB parsed to no molecule")
    if molecule.GetNumAtoms() != len(atoms):
        raise _error(
            code,
            f"{context} atom count changed during RDKit parsing "
            f"({molecule.GetNumAtoms()} != {len(atoms)})",
        )
    if molecule.GetNumConformers() < 1:
        raise _error(code, f"{context} has no conformer")
    conformer = molecule.GetConformer()
    if conformer.GetNumAtoms() != len(atoms):
        raise _error(
            code,
            f"{context} conformer atom count does not match the atom records",
        )
    for index, atom in enumerate(atoms):
        rd_atom = molecule.GetAtomWithIdx(index)
        if rd_atom.GetSymbol().upper() != atom.element:
            raise _error(
                code,
                f"{context} atom order changed at index {index}: "
                f"{rd_atom.GetSymbol()!r} != {atom.element!r}",
            )
        point = conformer.GetAtomPosition(index)
        if (
            abs(point.x - atom.x) > 1e-6
            or abs(point.y - atom.y) > 1e-6
            or abs(point.z - atom.z) > 1e-6
        ):
            raise _error(
                code,
                f"{context} coordinate changed at atom index {index}",
            )
    return molecule


def _element_counts(atoms: tuple[_PdbAtom, ...]) -> dict[str, int]:
    counts = Counter(atom.element for atom in atoms)
    return dict(sorted(counts.items()))


def _residue_record(atom: _PdbAtom, atoms: tuple[_PdbAtom, ...]) -> dict[str, Any]:
    return {
        "key": atom.residue_key,
        "atoms": len(atoms),
        "element_counts": _element_counts(atoms),
    }


class FrozenPDBComplexProvider:
    """Concrete ``FrozenComplexProvider`` for a SHA-pinned frozen complex PDB."""

    def __init__(
        self,
        complex_pdb_path: str | Path,
        *,
        expected_complex_sha256: str,
        frame_freeze_path: str | Path,
        expected_frame_freeze_sha256: str,
        reference_mapping_path: str | Path,
        expected_reference_mapping_sha256: str,
        expected_reference_mapping_artifact_sha256: str | None = None,
    ) -> None:
        self._complex_pdb_path = Path(complex_pdb_path)
        self._frame_freeze_path = Path(frame_freeze_path)
        self._reference_mapping_path = Path(reference_mapping_path)
        self._expected_complex_sha256 = expected_complex_sha256
        self._expected_frame_freeze_sha256 = expected_frame_freeze_sha256
        # The legacy keyword carries the REV7 atom-correspondence result digest
        # (5ccb0142...); the artifact byte SHA is a separate identity.
        self._expected_reference_mapping_sha256 = prep._require_sha256(
            expected_reference_mapping_sha256,
            "expected REV7 reference-mapping digest",
            code=runner.REFERENCE_MAPPING_SHA_MISMATCH,
        )
        if self._expected_reference_mapping_sha256 != prep.REFERENCE_MAPPING_SHA256:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "expected_reference_mapping_sha256 must be the pinned REV7 "
                f"reference-mapping digest {prep.REFERENCE_MAPPING_SHA256!r}; "
                "the JSON artifact byte SHA is a separate pin",
            )
        artifact_pin = (
            prep.REFERENCE_MAPPING_ARTIFACT_SHA256
            if expected_reference_mapping_artifact_sha256 is None
            else expected_reference_mapping_artifact_sha256
        )
        self._expected_reference_mapping_artifact_sha256 = prep._require_sha256(
            artifact_pin,
            "expected reference-mapping artifact SHA-256",
            code=runner.REFERENCE_MAPPING_SHA_MISMATCH,
        )
        if (
            self._expected_reference_mapping_artifact_sha256
            == self._expected_reference_mapping_sha256
        ):
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping artifact SHA and REV7 digest must be distinct "
                "identities",
            )
        self.report: dict[str, Any] = {}
        self.last_report: dict[str, Any] = self.report
        self.excluded_residues: list[dict[str, Any]] = []

    def load(self) -> Any:
        """Verify the three file SHA pins, then return a ``FrozenComplexInput``."""

        complex_raw, complex_sha = self._read_pinned(
            self._complex_pdb_path,
            self._expected_complex_sha256,
            "complex PDB",
            runner.FRAME_COMPLEX_SHA_MISMATCH,
        )
        freeze_raw, freeze_sha = self._read_pinned(
            self._frame_freeze_path,
            self._expected_frame_freeze_sha256,
            "frame-freeze JSON",
            runner.FRAME_FREEZE_SHA_MISMATCH,
        )
        mapping_raw, mapping_artifact_sha = self._read_pinned(
            self._reference_mapping_path,
            self._expected_reference_mapping_artifact_sha256,
            "reference-mapping artifact JSON",
            runner.REFERENCE_MAPPING_SHA_MISMATCH,
        )
        self._validate_frame_freeze(
            freeze_raw,
            expected_complex_sha=complex_sha,
            complex_size=len(complex_raw),
            complex_path=self._complex_pdb_path,
        )
        self._validate_reference_mapping(
            mapping_raw,
            expected_complex_sha=complex_sha,
            expected_frame_freeze_sha=freeze_sha,
            expected_rev7_sha=self._expected_reference_mapping_sha256,
        )
        try:
            text = complex_raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _error(
                runner.FRAME_COMPLEX_SHA_MISMATCH,
                "complex PDB is not valid UTF-8 text",
            ) from exc
        atoms = _parse_pdb_atoms(text)
        atom_records = [atom for atom in atoms if atom.record == "ATOM"]
        if not atom_records:
            raise _error(
                runner.FRAME_COMPLEX_SHA_MISMATCH,
                "complex PDB contains no ATOM receptor records",
            )
        hetero_records = [atom for atom in atoms if atom.record == "HETATM"]
        selected_atom_records, discarded_atom_altlocs = _select_alternate_locations(
            atom_records,
            code=runner.FRAME_COMPLEX_SHA_MISMATCH,
            context="receptor ATOM records",
        )
        selected_hetero_records, discarded_hetero_altlocs = _select_alternate_locations(
            hetero_records,
            code=runner.FRAME_COMPLEX_SHA_MISMATCH,
            context="HETATM records",
        )
        receptor_atoms = tuple(
            atom for atom in selected_atom_records if not atom.is_hydrogen
        )
        receptor_hydrogens = tuple(
            atom for atom in selected_atom_records if atom.is_hydrogen
        )
        if not receptor_atoms:
            raise _error(
                runner.FRAME_COMPLEX_SHA_MISMATCH,
                "complex PDB has no receptor heavy atoms",
            )

        reference_atoms_all = tuple(
            atom for atom in selected_hetero_records if atom.is_reference
        )
        reference_atoms = tuple(
            atom for atom in reference_atoms_all if not atom.is_hydrogen
        )
        if not reference_atoms_all:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                f"complex PDB does not contain reference residue "
                f"{prep.REFERENCE_LIGAND_KEY!r}",
            )
        if len(reference_atoms) != REFERENCE_HEAVY_ATOM_COUNT:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                f"reference residue has {len(reference_atoms)} heavy atoms, "
                f"expected {REFERENCE_HEAVY_ATOM_COUNT}",
            )
        reference_counts = _element_counts(reference_atoms)
        if reference_counts != REFERENCE_HEAVY_ELEMENT_COUNTS:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                f"reference residue heavy-element counts are {reference_counts}, "
                f"expected {REFERENCE_HEAVY_ELEMENT_COUNTS}",
            )

        reference_residue_atoms: dict[str, list[_PdbAtom]] = {}
        water_residue_atoms: dict[str, list[_PdbAtom]] = {}
        hetero_residue_atoms: dict[str, list[_PdbAtom]] = {}
        for atom in selected_hetero_records:
            if atom.is_reference:
                reference_residue_atoms.setdefault(atom.residue_key, []).append(atom)
            elif atom.is_water:
                water_residue_atoms.setdefault(atom.residue_key, []).append(atom)
            else:
                hetero_residue_atoms.setdefault(atom.residue_key, []).append(atom)

        excluded_hetero = tuple(
            _residue_record(group[0], tuple(group))
            for _, group in sorted(hetero_residue_atoms.items())
        )
        excluded_water = tuple(
            _residue_record(group[0], tuple(group))
            for _, group in sorted(water_residue_atoms.items())
        )
        reference_groups = sorted(reference_residue_atoms.items())
        if len(reference_groups) != 1:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference residue appears more than once in the complex",
            )
        reference_key, reference_group = reference_groups[0]
        reference_record = _residue_record(reference_group[0], tuple(reference_group))

        receptor = _build_molecule(
            receptor_atoms,
            context="receptor",
            code=runner.FRAME_COMPLEX_SHA_MISMATCH,
            proximity_bonding=True,
        )
        reference = _build_molecule(
            reference_atoms,
            context="reference ligand",
            code=runner.REFERENCE_MAPPING_SHA_MISMATCH,
            proximity_bonding=False,
        )
        pocket_indices = tuple(range(receptor.GetNumAtoms()))
        excluded_hetero_atom_count = sum(record["atoms"] for record in excluded_hetero)
        excluded_water_atom_count = sum(record["atoms"] for record in excluded_water)
        report: dict[str, Any] = {
            "complex_file_sha256": complex_sha,
            "complex_bytes": len(complex_raw),
            "frame_freeze_sha256": freeze_sha,
            "frame_complex_sha256": complex_sha,
            "reference_mapping_sha256": self._expected_reference_mapping_sha256,
            "rev7_reference_mapping_sha256": self._expected_reference_mapping_sha256,
            "reference_mapping_artifact_sha256": mapping_artifact_sha,
            "reference_coordinates_sha256": None,
            "reference_coordinates_status": REFERENCE_COORDINATES_STATUS,
            "source_atom_count": len(atoms),
            "selected_atom_count": len(selected_atom_records),
            "selected_hetero_atom_count": len(selected_hetero_records),
            "receptor_atom_count": receptor.GetNumAtoms(),
            "receptor_heavy_atom_count": receptor.GetNumAtoms(),
            "reference_atom_count": reference.GetNumAtoms(),
            "pocket_atom_count": len(pocket_indices),
            "pocket_atom_indices": list(pocket_indices),
            "pocket_definition": POCKET_DEFINITION,
            "reference_ligand_key": prep.REFERENCE_LIGAND_KEY,
            "reference_residue_key": reference_key,
            "reference_residue": reference_record,
            "excluded_residues": list(excluded_hetero) + list(excluded_water),
            "excluded_hetero_residues": list(excluded_hetero),
            "excluded_water_residues": list(excluded_water),
            "excluded_hetero_atom_count": excluded_hetero_atom_count,
            "excluded_water_atom_count": excluded_water_atom_count,
            "excluded_receptor_hydrogen_atom_count": len(receptor_hydrogens),
            "excluded_atom_count": (
                excluded_hetero_atom_count
                + excluded_water_atom_count
                + len(receptor_hydrogens)
            ),
            "excluded_residue_count": len(excluded_hetero) + len(excluded_water),
            "discarded_altloc_atom_count": (
                discarded_atom_altlocs + discarded_hetero_altlocs
            ),
        }
        self.report = report
        self.last_report = report
        self.excluded_residues = list(excluded_hetero) + list(excluded_water)
        return runner.FrozenComplexInput(
            complex_file_sha256=complex_sha,
            frame_freeze_sha256=freeze_sha,
            reference_mapping_sha256=self._expected_reference_mapping_sha256,
            receptor_molecule=receptor,
            pocket_atom_indices=pocket_indices,
            reference_molecule=reference,
        )

    def _read_pinned(
        self,
        path: Path,
        expected_sha256: str,
        label: str,
        code: str,
    ) -> tuple[bytes, str]:
        pin = prep._require_sha256(
            expected_sha256, f"expected {label} SHA-256", code=code
        )
        try:
            if not path.is_file():
                raise FileNotFoundError(f"not a regular file: {path}")
            raw = path.read_bytes()
        except OSError as exc:
            raise _error(code, f"{label} is missing or unreadable: {exc}") from exc
        actual = hashlib.sha256(raw).hexdigest()
        if actual != pin:
            raise _error(
                code,
                f"{label} SHA-256 does not match the expected frozen value",
            )
        return raw, actual

    def _validate_frame_freeze(
        self,
        raw: bytes,
        *,
        expected_complex_sha: str,
        complex_size: int,
        complex_path: Path,
    ) -> None:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _error(
                runner.FRAME_FREEZE_SHA_MISMATCH,
                "frame-freeze JSON is not valid UTF-8 JSON",
            ) from exc
        if not isinstance(data, dict):
            raise _error(
                runner.FRAME_FREEZE_SHA_MISMATCH,
                "frame-freeze JSON must be an object",
            )
        if data.get("contract") != FRAME_FREEZE_CONTRACT:
            raise _error(
                runner.FRAME_FREEZE_SHA_MISMATCH,
                f"frame-freeze contract must be {FRAME_FREEZE_CONTRACT!r}",
            )
        artifacts = data.get("artifacts")
        if not isinstance(artifacts, dict) or not artifacts:
            raise _error(
                runner.FRAME_FREEZE_SHA_MISMATCH,
                "frame-freeze JSON must contain a non-empty artifacts object",
            )
        for key, entry in artifacts.items():
            if not isinstance(key, str) or not isinstance(entry, dict):
                raise _error(
                    runner.FRAME_FREEZE_SHA_MISMATCH,
                    "frame-freeze artifact entries must be path-to-object",
                )
            prep._require_sha256(
                entry.get("sha256"),
                f"frame-freeze artifact {key!r} sha256",
                code=runner.FRAME_FREEZE_SHA_MISMATCH,
            )
            size = entry.get("bytes")
            if size is not None and (
                not isinstance(size, int) or isinstance(size, bool) or size < 0
            ):
                raise _error(
                    runner.FRAME_FREEZE_SHA_MISMATCH,
                    f"frame-freeze artifact {key!r} bytes must be a non-negative int",
                )
            residues = entry.get("residues")
            if residues is not None:
                self._validate_freeze_residues(residues, artifact_key=key)

        exact_paths = {
            str(complex_path),
            str(complex_path.resolve()),
        }
        selected = sorted(set(artifacts).intersection(exact_paths))
        if not selected:
            by_name = sorted(
                key for key in artifacts if Path(key).name == complex_path.name
            )
            selected = by_name
        if not selected:
            target = complex_path.name.split("_", 1)[0]
            selected = sorted(
                key for key in artifacts if Path(key).name.split("_", 1)[0] == target
            )
        if not selected and len(artifacts) == 1:
            selected = [next(iter(artifacts))]
        if len(selected) != 1:
            raise _error(
                runner.FRAME_FREEZE_SHA_MISMATCH,
                "frame-freeze JSON does not identify exactly one complex artifact",
            )
        entry = artifacts[selected[0]]
        if entry["sha256"] != expected_complex_sha:
            raise _error(
                runner.FRAME_FREEZE_SHA_MISMATCH,
                "frame-freeze complex artifact SHA does not match the complex pin",
            )
        if entry.get("bytes") is not None and entry["bytes"] != complex_size:
            raise _error(
                runner.FRAME_FREEZE_SHA_MISMATCH,
                "frame-freeze complex artifact byte size does not match the file",
            )

    def _validate_freeze_residues(self, residues: Any, *, artifact_key: str) -> None:
        if not isinstance(residues, list):
            raise _error(
                runner.FRAME_FREEZE_SHA_MISMATCH,
                f"frame-freeze artifact {artifact_key!r} residues must be a list",
            )
        for residue in residues:
            if not isinstance(residue, dict):
                raise _error(
                    runner.FRAME_FREEZE_SHA_MISMATCH,
                    "frame-freeze residue entries must be objects",
                )
            key = residue.get("key")
            atoms = residue.get("atoms")
            counts = residue.get("element_counts")
            if (
                not isinstance(key, str)
                or not isinstance(atoms, int)
                or isinstance(atoms, bool)
                or atoms < 0
                or not isinstance(counts, dict)
                or any(
                    not isinstance(element, str)
                    or not isinstance(count, int)
                    or isinstance(count, bool)
                    or count < 0
                    for element, count in counts.items()
                )
            ):
                raise _error(
                    runner.FRAME_FREEZE_SHA_MISMATCH,
                    "frame-freeze residue entry is malformed",
                )
            if key.strip() == prep.REFERENCE_LIGAND_KEY.strip():
                if (
                    atoms != REFERENCE_HEAVY_ATOM_COUNT
                    or counts != REFERENCE_HEAVY_ELEMENT_COUNTS
                ):
                    raise _error(
                        runner.FRAME_FREEZE_SHA_MISMATCH,
                        "frame-freeze HUP residue does not match 18/C15N2O",
                    )

    def _validate_reference_sources(self, sources: Any) -> None:
        if not isinstance(sources, dict):
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping artifact source_evidence must be an object",
            )
        expected = {
            "rev7_rows": (prep.REV7_ROWS_PATH, prep.REV7_ROWS_SHA256),
            "rev7_eligibility_rows": (
                prep.POPULATION_ROWS_PATH,
                prep.POPULATION_ROWS_SHA256,
            ),
        }
        for key, (path, sha256) in expected.items():
            entry = sources.get(key)
            if (
                not isinstance(entry, dict)
                or entry.get("path") != path
                or entry.get("sha256") != sha256
            ):
                raise _error(
                    runner.REFERENCE_MAPPING_SHA_MISMATCH,
                    f"reference-mapping artifact source_evidence.{key} is not the "
                    "frozen evidence path/SHA",
                )

    def _validate_reference_mapping(
        self,
        raw: bytes,
        *,
        expected_complex_sha: str,
        expected_frame_freeze_sha: str,
        expected_rev7_sha: str,
    ) -> None:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping JSON is not valid UTF-8 JSON",
            ) from exc
        if not isinstance(data, dict):
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping JSON must be an object",
            )
        if data.get("contract") != REFERENCE_MAPPING_CONTRACT:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                f"reference-mapping contract must be {REFERENCE_MAPPING_CONTRACT!r}",
            )
        if data.get("rev7_mapping_contract") != REFERENCE_REV7_MAPPING_CONTRACT:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping artifact rev7_mapping_contract must be "
                f"{REFERENCE_REV7_MAPPING_CONTRACT!r}",
            )
        embedded_rev7 = data.get("rev7_reference_mapping_sha256")
        if not isinstance(embedded_rev7, str) or embedded_rev7 != expected_rev7_sha:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping artifact rev7_reference_mapping_sha256 does not "
                "match the pinned REV7 digest",
            )
        if embedded_rev7 != prep.REFERENCE_MAPPING_SHA256:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping artifact rev7_reference_mapping_sha256 is not the "
                "frozen REV7 reference-mapping digest",
            )
        if data.get("target_id") != prep.TARGET_ID:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                f"reference-mapping target_id must be {prep.TARGET_ID!r}",
            )
        reference_key = data.get("reference_ligand_key")
        if (
            not isinstance(reference_key, str)
            or reference_key.strip() != prep.REFERENCE_LIGAND_KEY.strip()
        ):
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                f"reference-mapping reference_ligand_key must be "
                f"{prep.REFERENCE_LIGAND_KEY!r}",
            )
        atom_count = data.get("reference_heavy_atom_count")
        if (
            not isinstance(atom_count, int)
            or isinstance(atom_count, bool)
            or atom_count != REFERENCE_HEAVY_ATOM_COUNT
        ):
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping reference_heavy_atom_count must be 18",
            )
        counts = data.get("reference_heavy_element_counts")
        if (
            not isinstance(counts, dict)
            or any(
                not isinstance(element, str)
                or not isinstance(count, int)
                or isinstance(count, bool)
                for element, count in counts.items()
            )
            or counts != REFERENCE_HEAVY_ELEMENT_COUNTS
        ):
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping reference_heavy_element_counts must be C15N2O",
            )
        if data.get("reference_coordinate_frame") != prep.REFERENCE_COORDINATE_FRAME:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping reference_coordinate_frame is not "
                "CARTESIAN_FROZEN_COMPLEX",
            )
        if data.get("frame_evidence_contract") != prep.REFERENCE_FRAME_CONTRACT:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping frame_evidence_contract is not the 1b6 contract",
            )
        if data.get("frame_complex_sha256") != expected_complex_sha:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping frame_complex_sha256 does not match the complex",
            )
        if data.get("frame_freeze_sha256") != expected_frame_freeze_sha:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping frame_freeze_sha256 does not match the freeze file",
            )
        if (
            "reference_coordinates_sha256" not in data
            or data.get("reference_coordinates_sha256") is not None
        ):
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping reference_coordinates_sha256 must remain null "
                "until coordinates are bound at approved preparation time",
            )
        if data.get("reference_coordinates_status") != REFERENCE_COORDINATES_STATUS:
            raise _error(
                runner.REFERENCE_MAPPING_SHA_MISMATCH,
                "reference-mapping reference_coordinates_status must be "
                f"{REFERENCE_COORDINATES_STATUS!r}",
            )
        self._validate_reference_sources(data.get("source_evidence"))
