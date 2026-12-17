#!/usr/bin/env python3
"""R7-1A-3B coordinate-correspondence contract (design + synthetic scope).

This module defines the contracts that the real CASF coordinate verification
must follow. It is deliberately dependency-free: PDB residues are parsed from
text, ligand correspondence is decided from element composition, and coordinate
checks are exposed as contracts so the real run can apply them under the same
accounting.

Statuses are explicit; ambiguity is never resolved by picking a candidate.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

CONTRACT = "r7-1a3b-correspondence/1.0.0"
WATER_RESIDUES = frozenset({"HOH", "WAT", "H2O"})


def _canon(element: str) -> str:
    """Canonical element symbol: PDB uses 'CL', RDKit uses 'Cl'."""
    return element.strip().upper()
# Small-molecule crystallisation additives that are not the pose ligand.
ADDITIVE_RESIDUES = frozenset({"SO4", "TRS", "EDO", "PEG", "GOL", "DMS", "CL", "NA", "MG", "CA", "ZN"})

MATCHED_UNIQUE = "MATCHED_UNIQUE"
AMBIGUOUS = "AMBIGUOUS"
NO_MATCH = "NO_MATCH"
SUBSET_CONSISTENT = "SUBSET_CONSISTENT"
NOT_SUBSET = "NOT_SUBSET"
REQUIRES_COORDINATES = "REQUIRES_COORDINATES"


@dataclass(frozen=True)
class PdbResidue:
    name: str
    chain: str
    seq: str
    ins: str
    atom_names: tuple[str, ...]
    elements: tuple[str, ...]

    @property
    def key(self) -> str:
        return f"{self.name}:{self.chain}:{self.seq}{self.ins}"

    def element_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for element in self.elements:
            counts[_canon(element)] = counts.get(_canon(element), 0) + 1
        return counts


@dataclass(frozen=True)
class LigandCorrespondence:
    status: str
    matched: tuple[str, ...] = ()
    candidates: tuple[str, ...] = ()
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "matched": list(self.matched),
            "candidates": list(self.candidates),
            "reason": self.reason,
        }


@dataclass
class SubsetContract:
    status: str
    checks: list[str] = field(default_factory=list)


def parse_residues(pdb_text: str, *, record: str = "HETATM", exclude: frozenset[str] = WATER_RESIDUES) -> tuple[PdbResidue, ...]:
    """Group PDB records by residue, preserving atom order."""
    grouped: dict[tuple[str, str, str, str], list[tuple[str, str]]] = {}
    for line in pdb_text.splitlines():
        if not line.startswith(record):
            continue
        name = line[17:20].strip()
        if name in exclude:
            continue
        chain = line[21]
        seq = line[22:26].strip()
        ins = line[26]
        atom = line[12:16].strip()
        element = line[76:78].strip() or atom[:1]
        grouped.setdefault((name, chain, seq, ins), []).append((atom, element))
    residues = []
    for (name, chain, seq, ins), atoms in grouped.items():
        residues.append(
            PdbResidue(
                name=name,
                chain=chain,
                seq=seq,
                ins=ins,
                atom_names=tuple(a for a, _ in atoms),
                elements=tuple(e for _, e in atoms),
            )
        )
    return tuple(residues)


def match_ligand(
    heavy_counts: dict[str, int],
    residues: tuple[PdbResidue, ...],
    *,
    exclude_additives: bool = False,
) -> LigandCorrespondence:
    """Match a ligand's heavy-atom composition against PDB HETATM residues."""
    wanted = {_canon(element): count for element, count in heavy_counts.items() if _canon(element) != "H" and count > 0}
    candidates = []
    for residue in residues:
        if exclude_additives and residue.name in ADDITIVE_RESIDUES:
            continue
        counts = residue.element_counts()
        counts.pop("H", None)
        if counts == wanted:
            candidates.append(residue.key)
    if not candidates:
        return LigandCorrespondence(NO_MATCH, reason="no HETATM residue matches the heavy-atom composition")
    if len(candidates) == 1:
        return LigandCorrespondence(MATCHED_UNIQUE, matched=(candidates[0],), candidates=tuple(candidates))
    return LigandCorrespondence(
        AMBIGUOUS,
        candidates=tuple(sorted(candidates)),
        reason="multiple residues match; selection deferred to coordinate evidence",
    )


def pocket_subset_contract(
    pocket_counts: dict[str, int],
    receptor_counts: dict[str, int],
    *,
    receptor_atom_order: tuple[str, ...] | None = None,
    pocket_atom_order: tuple[str, ...] | None = None,
) -> SubsetContract:
    """Metadata-only subset contract for Mol1 vs the common receptor."""
    checks = ["element multiset subset"]
    receptor_canon = {_canon(element): count for element, count in receptor_counts.items()}
    for element, count in pocket_counts.items():
        if receptor_canon.get(_canon(element), 0) < count:
            return SubsetContract(NOT_SUBSET, checks + [f"{element}: receptor lacks {count} atoms"])
    status = SUBSET_CONSISTENT
    if receptor_atom_order is None or pocket_atom_order is None:
        checks.append("atom identity requires coordinates (REQUIRES_COORDINATES)")
        status = SUBSET_CONSISTENT
    return SubsetContract(status, checks)


def atom_order_contract(left: tuple[str, ...], right: tuple[str, ...]) -> str:
    if left == right:
        return "ORDER_EQUAL"
    if sorted(left) == sorted(right):
        return "PERMUTATION_REQUIRED"
    return "ORDER_MISMATCH"


def unit_plausibility(coords: list[tuple[float, float, float]]) -> dict:
    """Heuristic unit check: nearest-neighbour distances around 1-2 Angstrom."""
    distances = []
    for i, a in enumerate(coords):
        best = math.inf
        for j, b in enumerate(coords):
            if i == j:
                continue
            d = math.dist(a, b)
            if d < best:
                best = d
        if math.isfinite(best):
            distances.append(best)
    if not distances:
        return {"status": "INSUFFICIENT_ATOMS"}
    distances.sort()
    median = distances[len(distances) // 2]
    if 0.9 <= median <= 2.2:
        status = "PLAUSIBLE_ANGSTROM"
    elif 0.09 <= median <= 0.22:
        status = "NANOMETER_SUSPECT"
    else:
        status = "OUT_OF_RANGE"
    return {"status": status, "median_nearest_distance": median, "atoms": len(coords)}



def kabsch_rmsd(pose_xyz, ref_xyz) -> float:
    """Optimal rigid-body RMSD between two equal-length coordinate arrays."""
    a = np.asarray(pose_xyz, dtype=float)
    b = np.asarray(ref_xyz, dtype=float)
    a_centered = a - a.mean(axis=0)
    b_centered = b - b.mean(axis=0)
    u, _s, vt = np.linalg.svd(a_centered.T @ b_centered)
    d = np.sign(np.linalg.det(vt.T @ u.T))
    rotation = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    aligned = a_centered @ rotation.T
    return float(np.sqrt(((aligned - b_centered) ** 2).sum(axis=1).mean()))


def _element_groups(elements: tuple[str, ...]) -> dict[str, list[int]]:
    groups: dict[str, list[int]] = {}
    for index, element in enumerate(elements):
        groups.setdefault(_canon(element), []).append(index)
    return groups


def _assign(pose_elements, pose_xyz, ref_elements, ref_xyz) -> dict:
    pose_groups = _element_groups(pose_elements)
    ref_groups = _element_groups(ref_elements)
    if set(pose_groups) != set(ref_groups):
        return {"status": "ELEMENT_MISMATCH"}
    if len(pose_elements) != len(ref_elements):
        return {"status": "ATOM_COUNT_MISMATCH"}
    mapping: dict[int, int] = {}
    for element, pose_indices in pose_groups.items():
        ref_indices = ref_groups[element]
        if len(pose_indices) != len(ref_indices):
            return {"status": "ELEMENT_COUNT_MISMATCH", "element": element}
        p = np.asarray([pose_xyz[i] for i in pose_indices])
        r = np.asarray([ref_xyz[j] for j in ref_indices])
        cost = np.linalg.norm(p[:, None, :] - r[None, :, :], axis=2)
        rows, cols = linear_sum_assignment(cost)
        for row, col in zip(rows, cols):
            mapping[pose_indices[row]] = ref_indices[col]
    ordered = sorted(mapping)
    rmsd = kabsch_rmsd([pose_xyz[i] for i in ordered], [ref_xyz[i] for i in ordered])
    # Second-best estimate: best improvement obtainable by a single swap of two mapped atoms.
    second = rmsd
    for i in ordered:
        for j in ordered:
            if i >= j or _canon(pose_elements[i]) != _canon(pose_elements[j]):
                continue
            swapped = dict(mapping)
            swapped[i], swapped[j] = mapping[j], mapping[i]
            candidate = kabsch_rmsd(
                [pose_xyz[k] for k in ordered], [ref_xyz[swapped[k]] for k in ordered]
            )
            if candidate < second:
                second = candidate
    if second == rmsd:
        second = math.inf
    return {"status": "ASSIGNED", "rmsd": rmsd, "second_rmsd": second,
            "mapping": {str(k): v for k, v in mapping.items()}, "atoms": len(ordered)}


def assign_and_score(pose_elements, pose_xyz, ref_elements, ref_xyz) -> dict:
    """Public contract wrapper: ligand↔residue atom correspondence scoring."""
    return _assign(pose_elements, pose_xyz, ref_elements, ref_xyz)


def frame_status(rmsd: float, second_rmsd: float = math.inf) -> str:
    if not math.isfinite(rmsd):
        return "FRAME_UNKNOWN"
    if math.isfinite(second_rmsd) and abs(second_rmsd - rmsd) < 0.25:
        return "MAPPING_AMBIGUOUS"
    if rmsd <= 1.0:
        return "FRAME_CONSISTENT"
    if rmsd <= 3.0:
        return "FRAME_MARGINAL"
    return "FRAME_INCONSISTENT"


def pocket_overlap(
    mol1_elements: tuple[str, ...],
    mol1_xyz: list[tuple[float, float, float]],
    protein_elements: tuple[str, ...],
    protein_xyz: list[tuple[float, float, float]],
    *,
    tolerance: float = 0.5,
) -> dict:
    """Fraction of Mol1 atoms that coincide with protein atoms of the same element."""
    matched = 0
    protein = np.asarray(protein_xyz, dtype=float).reshape(-1, 3)
    protein_canon = [_canon(element) for element in protein_elements]
    by_element: dict[str, np.ndarray] = {}
    for index, symbol in enumerate(protein_canon):
        by_element.setdefault(symbol, []).append(index)
    grouped = {symbol: protein[np.asarray(indices, dtype=int)] for symbol, indices in by_element.items()}
    for element, xyz in zip(mol1_elements, mol1_xyz):
        candidates = grouped.get(_canon(element))
        if candidates is None or candidates.size == 0:
            continue
        point = np.asarray(xyz, dtype=float)
        if float(np.min(np.linalg.norm(candidates - point, axis=1))) <= tolerance:
            matched += 1
    total = len(mol1_elements)
    fraction = matched / total if total else 0.0
    if fraction >= 0.99:
        status = "SUBSET_VERIFIED"
    elif fraction >= 0.5:
        status = "PARTIAL_SUBSET"
    else:
        status = "NOT_SUBSET"
    return {"status": status, "matched": matched, "total": total, "fraction": round(fraction, 6)}


def parse_residue_coords(pdb_text: str, *, exclude: frozenset[str] = WATER_RESIDUES) -> dict[str, tuple[tuple[str, ...], list[tuple[float, float, float]]]]:
    """Map residue key -> (elements, coordinates) for HETATM records."""
    grouped: dict[str, list[tuple[str, tuple[float, float, float]]]] = {}
    for line in pdb_text.splitlines():
        if not line.startswith("HETATM"):
            continue
        name = line[17:20].strip()
        if name in exclude:
            continue
        key = f"{name}:{line[21]}:{line[22:26].strip()}{line[26]}"
        element = line[76:78].strip() or line[12:16].strip()[:1]
        grouped.setdefault(key, []).append((element, (float(line[30:38]), float(line[38:46]), float(line[46:54]))))
    return {key: (tuple(e for e, _ in atoms), [c for _, c in atoms]) for key, atoms in grouped.items()}


def parse_protein_atoms(pdb_text: str) -> tuple[tuple[str, ...], list[tuple[float, float, float]]]:
    elements: list[str] = []
    coords: list[tuple[float, float, float]] = []
    for line in pdb_text.splitlines():
        if not line.startswith("ATOM"):
            continue
        element = line[76:78].strip() or line[12:16].strip()[:1]
        elements.append(element)
        coords.append((float(line[30:38]), float(line[38:46]), float(line[46:54])))
    return tuple(elements), coords


def freeze_complex_pdbs(paths: list[Path], out_path: Path) -> dict:
    """Freeze SHA256 and residue composition of the complex PDBs (no coordinates)."""
    entries = {}
    for path in sorted(paths):
        data = path.read_bytes()
        residues = parse_residues(data.decode("utf-8", errors="replace"))
        entries[str(path)] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
            "residues": [
                {"key": r.key, "atoms": len(r.elements), "element_counts": r.element_counts()} for r in residues
            ],
        }
    manifest = {"contract": CONTRACT, "generator": "GENERATOR_UNVERIFIED", "artifacts": entries}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest
