"""Opt-in selective flexible sidechain validation, kinematics, and joint refinement.

Wave C Task #5B (``flex_residues=None`` default off).

Supported selection format: ``"CHAIN:RESSEQ"`` (for example ``"A:123"``), at
most ``MAX_FLEX_RESIDUES = 4`` unique standard amino-acid residues present in
the receptor.  Backbone atoms N/CA/C/O (and OXT) are fixed.  Sidechain
rotations are proper rigid-subtree rotations about standard chi1..chi4 bonds,
so covalent bond lengths, bond angles, ring geometry and chirality are
preserved structurally.

Fail-closed rules:
* non-string/non-sequence requests, malformed keys, duplicate keys, >4
  residues, missing residues, non-polymer/unknown residue names, and
  GLY/ALA/PRO (no acyclic chi sidechain torsion) raise ``ValueError`` whose
  message contains ``flex_residues_invalid``;
* missing required chi atoms, unresolved chi bonds, cyclic chi bonds, or
  missing sidechain heavy atoms raise ``flex_residues_invalid``.

Public integration API (for w2 pipeline wiring):
* :func:`validate_flex_residues(receptor, flex_residues) -> dict`
* :func:`flex_residue_summary(receptor, flex_residues) -> dict`
* :func:`joint_refine_poses(receptor, ligand, poses, flex_residues,
  pocket_center, pocket_size, *, config=None, rotors=(), iterations_budget=8,
  initial_step_size=0.15, max_displacement_angstrom=0.5) -> dict`

``ScorerV2Session.joint_refine_poses(poses, **kwargs)`` delegates to the same
function using the session's prepared receptor/ligand/config.  The intended
pipeline hook point is after the ILS search / exact polish top-k poses are
available (w2 pipeline), before final ranking/export.
"""

from __future__ import annotations

from collections import deque
from dataclasses import replace
import importlib
import math
import os
import re
import time
from typing import Any, Mapping, Sequence

import numpy as np

FLEX_SIDECHAINS_SCHEMA_ID = (
    "betelgeuze.engine_v2_flex_sidechains/1.0.0"
)
MAX_FLEX_RESIDUES = 4
BACKBONE_ATOM_NAMES = frozenset({"N", "CA", "C", "O", "OXT"})
HYDROGEN_ELEMENTS = frozenset({"H", "D"})
FAIL_CLOSED_RESIDUE_NAMES = frozenset({"GLY", "ALA", "PRO"})
TOKEN_RE = re.compile(r"^([A-Za-z0-9]+):(-?\d+)$")

# Standard sidechain chi definitions (atom names: a-b-c-d; rotation bond b-c).
CHI_DEFINITIONS: dict[str, tuple[tuple[str, str, str, str], ...]] = {
    "ARG": (
        ("N", "CA", "CB", "CG"),
        ("CA", "CB", "CG", "CD"),
        ("CB", "CG", "CD", "NE"),
        ("CG", "CD", "NE", "CZ"),
    ),
    "ASN": (("N", "CA", "CB", "CG"), ("CA", "CB", "CG", "OD1")),
    "ASP": (("N", "CA", "CB", "CG"), ("CA", "CB", "CG", "OD1")),
    "CYS": (("N", "CA", "CB", "SG"),),
    "GLN": (
        ("N", "CA", "CB", "CG"),
        ("CA", "CB", "CG", "CD"),
        ("CB", "CG", "CD", "OE1"),
    ),
    "GLU": (
        ("N", "CA", "CB", "CG"),
        ("CA", "CB", "CG", "CD"),
        ("CB", "CG", "CD", "OE1"),
    ),
    "HIS": (("N", "CA", "CB", "CG"), ("CA", "CB", "CG", "ND1")),
    "ILE": (("N", "CA", "CB", "CG1"), ("CA", "CB", "CG1", "CD1")),
    "LEU": (("N", "CA", "CB", "CG"), ("CA", "CB", "CG", "CD1")),
    "LYS": (
        ("N", "CA", "CB", "CG"),
        ("CA", "CB", "CG", "CD"),
        ("CB", "CG", "CD", "CE"),
        ("CG", "CD", "CE", "NZ"),
    ),
    "MET": (
        ("N", "CA", "CB", "CG"),
        ("CA", "CB", "CG", "SD"),
        ("CB", "CG", "SD", "CE"),
    ),
    "PHE": (("N", "CA", "CB", "CG"), ("CA", "CB", "CG", "CD1")),
    "SER": (("N", "CA", "CB", "OG"),),
    "THR": (("N", "CA", "CB", "OG1"),),
    "TRP": (("N", "CA", "CB", "CG"), ("CA", "CB", "CG", "CD1")),
    "TYR": (("N", "CA", "CB", "CG"), ("CA", "CB", "CG", "CD1")),
    "VAL": (("N", "CA", "CB", "CG1"),),
}
SUPPORTED_RESIDUE_NAMES = frozenset(CHI_DEFINITIONS)
_SCORING_SIDECHAIN_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_SCORING_SIDECHAIN",
    "BETELGEUZE_DISABLE_RUST_SCORING",
    "BETELGEUZE_DISABLE_RUST",
)


def _native_scoring_sidechain_function(name: str):
    """Return an installed native scoring/sidechain kernel, or None."""
    for env_name in _SCORING_SIDECHAIN_ENV_VARS:
        value = os.environ.get(env_name)
        if value is not None and value.strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }:
            return None
    try:
        package = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    module = getattr(package, "betelgeuze_engine_v2_native", package)
    for candidate in (module, package):
        function = getattr(candidate, name, None)
        if callable(function):
            return function
    return None


def _invalid(detail: str) -> ValueError:
    return ValueError(f"flex_residues_invalid: {detail}")


def normalize_flex_residue_tokens(
    flex_residues: Sequence[str] | None,
) -> tuple[str, ...] | None:
    """Validate format/count/uniqueness and return canonical sorted-order keys."""
    if flex_residues is None:
        return None
    if isinstance(flex_residues, (str, bytes)) or not isinstance(
        flex_residues, Sequence
    ):
        raise _invalid("flex_residues must be a sequence of CHAIN:RESSEQ strings")
    entries = list(flex_residues)
    if len(entries) == 0:
        return None
    if len(entries) > MAX_FLEX_RESIDUES:
        raise _invalid(
            f"at most {MAX_FLEX_RESIDUES} flexible residues are supported"
        )
    normalized: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, str):
            raise _invalid("each flexible residue key must be a string")
        token = entry.strip()
        match = TOKEN_RE.fullmatch(token)
        if match is None:
            raise _invalid(
                f"malformed residue key {entry!r}; expected CHAIN:RESSEQ"
            )
        chain, raw_resseq = match.group(1), match.group(2)
        key = f"{chain}:{int(raw_resseq)}"
        if key in seen:
            raise _invalid(f"duplicate flexible residue key {key!r}")
        seen.add(key)
        normalized.append(key)
    return tuple(normalized)


def _dihedral_degrees(
    p0: np.ndarray, p1: np.ndarray, p2: np.ndarray, p3: np.ndarray
) -> float:
    b0 = p0 - p1
    b1 = p2 - p1
    b2 = p3 - p2
    b1_norm = float(np.linalg.norm(b1))
    if b1_norm <= 1.0e-12:
        return 0.0
    b1_unit = b1 / b1_norm
    v = b0 - float(np.dot(b0, b1_unit)) * b1_unit
    w = b2 - float(np.dot(b2, b1_unit)) * b1_unit
    x = float(np.dot(v, w))
    y = float(np.dot(np.cross(b1_unit, v), w))
    return float(math.degrees(math.atan2(y, x)))


def _rotate_points_about_axis(
    points: np.ndarray,
    origin: np.ndarray,
    axis_unit: np.ndarray,
    angle_rad: float,
) -> np.ndarray:
    if points.size == 0 or abs(angle_rad) <= 1.0e-15:
        return points.copy()
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)
    relative = points - origin[None, :]
    cross = np.cross(axis_unit[None, :], relative)
    dot = np.sum(relative * axis_unit[None, :], axis=1, keepdims=True)
    rotated = (
        relative * cos_a
        + cross * sin_a
        + axis_unit[None, :] * dot * (1.0 - cos_a)
    )
    return rotated + origin[None, :]


def _residue_adjacency(
    receptor: Any,
    residue: Any,
    coordinates: np.ndarray,
    atom_indices: Sequence[int],
) -> dict[int, set[int]]:
    """Infer intra-residue all-atom adjacency (heavy bonds + H attachments)."""
    adj: dict[int, set[int]] = {int(index): set() for index in atom_indices}
    heavy: list[int] = []
    hydrogens: list[int] = []
    for index in atom_indices:
        elem = str(receptor.atoms[int(index)].element).upper()
        if elem in HYDROGEN_ELEMENTS:
            hydrogens.append(int(index))
        else:
            heavy.append(int(index))
    for a in range(len(heavy)):
        ia = heavy[a]
        ea = str(receptor.atoms[ia].element).upper()
        for b in range(a + 1, len(heavy)):
            ib = heavy[b]
            eb = str(receptor.atoms[ib].element).upper()
            cutoff = (
                2.15
                if (
                    ea in {"S", "SE", "P", "CL", "BR", "I"}
                    or eb in {"S", "SE", "P", "CL", "BR", "I"}
                )
                else 1.92
            )
            dx = coordinates[ia, 0] - coordinates[ib, 0]
            dy = coordinates[ia, 1] - coordinates[ib, 1]
            dz = coordinates[ia, 2] - coordinates[ib, 2]
            d2 = dx * dx + dy * dy + dz * dz
            if 0.16 <= d2 <= cutoff * cutoff:
                adj[ia].add(ib)
                adj[ib].add(ia)
    for ih in hydrogens:
        best: int | None = None
        best_d2 = 1.35 * 1.35
        for ihv in heavy:
            dx = coordinates[ih, 0] - coordinates[ihv, 0]
            dy = coordinates[ih, 1] - coordinates[ihv, 1]
            dz = coordinates[ih, 2] - coordinates[ihv, 2]
            d2 = dx * dx + dy * dy + dz * dz
            if d2 <= best_d2:
                best_d2 = d2
                best = ihv
        if best is not None:
            adj[ih].add(best)
            adj[best].add(ih)
    return adj


def _component_without_edge(
    adj: Mapping[int, set[int]],
    start: int,
    cut_a: int,
    cut_b: int,
) -> set[int]:
    visited: set[int] = {int(start)}
    queue = deque([int(start)])
    while queue:
        node = queue.popleft()
        for nb in sorted(adj.get(node, ())):
            if (node == cut_a and nb == cut_b) or (
                node == cut_b and nb == cut_a
            ):
                continue
            if nb not in visited:
                visited.add(int(nb))
                queue.append(int(nb))
    return visited


def validate_flex_residues(
    receptor: Any,
    flex_residues: Sequence[str] | None,
) -> dict[str, Any]:
    """Validate flexible residue selection against a prepared receptor.

    Returns a deterministic JSON-serializable summary including per-residue
    sidechain atom indices, chi definitions, moving heavy-atom indices, initial
    chi angles, and geometry-validation reference metadata.
    """
    normalized = normalize_flex_residue_tokens(flex_residues)
    if normalized is None:
        return {
            "schema_id": FLEX_SIDECHAINS_SCHEMA_ID,
            "enabled": False,
            "max_flex_residues": MAX_FLEX_RESIDUES,
            "requested": [],
            "residues": [],
        }
    coordinates = np.asarray(receptor.coordinates_np[0], dtype=np.float64)
    residues_out: list[dict[str, Any]] = []
    for key in normalized:
        chain_id, resseq_text = key.split(":", 1)
        resseq = int(resseq_text)
        matches = []
        for residue in receptor.residues:
            chain_index = int(residue.chain_index)
            if chain_index < 0 or chain_index >= len(receptor.chains):
                continue
            chain = receptor.chains[chain_index]
            if str(chain.chain_id) != chain_id:
                continue
            if int(residue.sequence_number) != resseq:
                continue
            insertion = str(getattr(residue, "insertion_code", "") or "")
            if insertion != "":
                continue
            matches.append(residue)
        if len(matches) != 1:
            raise _invalid(
                f"residue {key!r} does not resolve uniquely in receptor"
            )
        residue = matches[0]
        res_name = str(residue.name).strip().upper()
        if res_name in FAIL_CLOSED_RESIDUE_NAMES:
            raise _invalid(
                f"residue {key} ({res_name}) has no supported acyclic "
                "sidechain chi torsion"
            )
        if res_name not in CHI_DEFINITIONS:
            raise _invalid(
                f"residue {key} ({res_name}) is not a supported standard "
                "amino acid"
            )
        if str(residue.entity_type).strip().lower() != "polymer":
            raise _invalid(f"residue {key} is not a polymer protein residue")
        atom_indices = [int(v) for v in residue.atom_indices]
        if not atom_indices:
            raise _invalid(f"residue {key} has no atoms")
        if not np.all(np.isfinite(coordinates[atom_indices])):
            raise _invalid(f"residue {key} has non-finite coordinates")
        by_name: dict[str, int] = {}
        for index in atom_indices:
            atom_name = str(receptor.atoms[index].name).strip().upper()
            if atom_name in by_name:
                raise _invalid(
                    f"residue {key} has duplicate atom name {atom_name!r}"
                )
            by_name[atom_name] = int(index)
        required_atom_names: set[str] = set()
        for quartet in CHI_DEFINITIONS[res_name]:
            required_atom_names.update(quartet)
        missing_names = sorted(required_atom_names.difference(by_name))
        if missing_names:
            raise _invalid(
                f"residue {key} is missing required chi atoms {missing_names}"
            )
        adj = _residue_adjacency(
            receptor, residue, coordinates, atom_indices
        )
        sidechain_heavy_indices = sorted(
            int(index)
            for index in atom_indices
            if str(receptor.atoms[index].element).upper()
            not in HYDROGEN_ELEMENTS
            and str(receptor.atoms[index].name).strip().upper()
            not in BACKBONE_ATOM_NAMES
        )
        if not sidechain_heavy_indices:
            raise _invalid(f"residue {key} has no sidechain heavy atoms")
        sidechain_all_atoms: list[int] = []
        for index in atom_indices:
            name = str(receptor.atoms[index].name).strip().upper()
            if name in BACKBONE_ATOM_NAMES:
                continue
            if str(receptor.atoms[index].element).upper() in HYDROGEN_ELEMENTS:
                neighbors = adj.get(index, set())
                if not neighbors:
                    continue
                parent = min(neighbors)
                if (
                    str(receptor.atoms[parent].name).strip().upper()
                    in BACKBONE_ATOM_NAMES
                ):
                    continue
            sidechain_all_atoms.append(int(index))
        sidechain_all_atoms.sort()
        chi_entries: list[dict[str, Any]] = []
        for chi_index, quartet in enumerate(CHI_DEFINITIONS[res_name], start=1):
            a = by_name[quartet[0]]
            b = by_name[quartet[1]]
            c = by_name[quartet[2]]
            d = by_name[quartet[3]]
            if c not in adj.get(b, set()) or b not in adj.get(c, set()):
                raise _invalid(
                    f"residue {key} chi{chi_index} bond {quartet[1]}-"
                    f"{quartet[2]} is not resolved in residue adjacency"
                )
            moving_all = _component_without_edge(adj, c, b, c)
            if b in moving_all:
                raise _invalid(
                    f"residue {key} chi{chi_index} bond {quartet[1]}-"
                    f"{quartet[2]} is cyclic"
                )
            backbone_in_moving = [
                int(index)
                for index in moving_all
                if str(receptor.atoms[index].name).strip().upper()
                in BACKBONE_ATOM_NAMES
            ]
            if backbone_in_moving:
                raise _invalid(
                    f"residue {key} chi{chi_index} would move backbone atoms"
                )
            moving_all_sorted = sorted(int(index) for index in moving_all)
            moving_heavy_sorted = [
                int(index)
                for index in moving_all_sorted
                if str(receptor.atoms[index].element).upper()
                not in HYDROGEN_ELEMENTS
            ]
            if not moving_heavy_sorted:
                raise _invalid(
                    f"residue {key} chi{chi_index} has no moving heavy atoms"
                )
            chi_entries.append(
                {
                    "chi_index": int(chi_index),
                    "name": f"chi{chi_index}",
                    "atom_names": list(quartet),
                    "atom_indices": [int(a), int(b), int(c), int(d)],
                    "moving_atom_indices": moving_all_sorted,
                    "moving_heavy_atom_indices": moving_heavy_sorted,
                    "initial_deg": _dihedral_degrees(
                        coordinates[a],
                        coordinates[b],
                        coordinates[c],
                        coordinates[d],
                    ),
                }
            )
        heavy_bonds: list[tuple[int, int]] = []
        heavy_set = {
            int(index)
            for index in atom_indices
            if str(receptor.atoms[index].element).upper()
            not in HYDROGEN_ELEMENTS
        }
        for ia in sorted(adj):
            if ia not in heavy_set:
                continue
            for ib in sorted(adj[ia]):
                if ib in heavy_set and ia < ib:
                    heavy_bonds.append((int(ia), int(ib)))
        angle_triples: list[tuple[int, int, int]] = []
        for center in sorted(adj):
            if str(receptor.atoms[center].element).upper() in HYDROGEN_ELEMENTS:
                continue
            neighbors = sorted(
                int(nb)
                for nb in adj[center]
                if str(receptor.atoms[nb].element).upper()
                not in HYDROGEN_ELEMENTS
            )
            for i in range(len(neighbors)):
                for j in range(i + 1, len(neighbors)):
                    angle_triples.append(
                        (neighbors[i], int(center), neighbors[j])
                    )
        chirality_quads: list[tuple[int, int, int, int]] = []
        if all(name in by_name for name in ("N", "CA", "C", "CB")):
            chirality_quads.append(
                (
                    int(by_name["N"]),
                    int(by_name["CA"]),
                    int(by_name["C"]),
                    int(by_name["CB"]),
                )
            )
        residues_out.append(
            {
                "key": key,
                "chain_id": chain_id,
                "sequence_number": int(resseq),
                "residue_name": res_name,
                "residue_index": int(residue.index),
                "backbone_atom_indices": [
                    int(by_name[name])
                    for name in ("N", "CA", "C", "O")
                    if name in by_name
                ],
                "sidechain_heavy_atom_indices": sidechain_heavy_indices,
                "sidechain_all_atom_indices": sidechain_all_atoms,
                "chi_count": len(chi_entries),
                "chi_definitions": chi_entries,
                "heavy_bond_pairs": heavy_bonds,
                "heavy_angle_triples": angle_triples,
                "chirality_quads": chirality_quads,
            }
        )
    return {
        "schema_id": FLEX_SIDECHAINS_SCHEMA_ID,
        "enabled": True,
        "max_flex_residues": MAX_FLEX_RESIDUES,
        "requested": list(normalized),
        "residues": residues_out,
    }


def flex_residue_summary(
    receptor: Any,
    flex_residues: Sequence[str] | None,
) -> dict[str, Any]:
    """Return the validated flexible sidechain summary (see validate)."""
    return validate_flex_residues(receptor, flex_residues)


def _geometry_deviation_metrics(
    receptor: Any,
    summary: Mapping[str, Any],
    flex_atom_indices: Sequence[int],
    initial_coords: np.ndarray,
    final_coords: np.ndarray,
) -> dict[str, float]:
    flex_map = {
        int(global_index): local
        for local, global_index in enumerate(flex_atom_indices)
    }
    initial_full = np.asarray(receptor.coordinates_np[0], dtype=np.float64)
    initial_full = initial_full.copy()
    final_full = initial_full.copy()
    for local, global_index in enumerate(flex_atom_indices):
        initial_full[int(global_index)] = initial_coords[local]
        final_full[int(global_index)] = final_coords[local]
    max_bond = 0.0
    max_angle = 0.0
    max_chirality = 0.0
    for residue in summary["residues"]:
        for ia, ib in residue["heavy_bond_pairs"]:
            if ia not in flex_map and ib not in flex_map:
                continue
            d0 = float(np.linalg.norm(initial_full[ia] - initial_full[ib]))
            d1 = float(np.linalg.norm(final_full[ia] - final_full[ib]))
            max_bond = max(max_bond, abs(d1 - d0))
        for ia, ib, ic in residue["heavy_angle_triples"]:
            if ia not in flex_map and ib not in flex_map and ic not in flex_map:
                continue
            v0a = initial_full[ia] - initial_full[ib]
            v0c = initial_full[ic] - initial_full[ib]
            v1a = final_full[ia] - final_full[ib]
            v1c = final_full[ic] - final_full[ib]
            n0 = np.linalg.norm(v0a) * np.linalg.norm(v0c)
            n1 = np.linalg.norm(v1a) * np.linalg.norm(v1c)
            if n0 <= 1.0e-12 or n1 <= 1.0e-12:
                continue
            cos0 = float(np.clip(np.dot(v0a, v0c) / n0, -1.0, 1.0))
            cos1 = float(np.clip(np.dot(v1a, v1c) / n1, -1.0, 1.0))
            a0 = math.degrees(math.acos(cos0))
            a1 = math.degrees(math.acos(cos1))
            max_angle = max(max_angle, abs(a1 - a0))
        for a, b, c, d in residue["chirality_quads"]:
            v0 = initial_full[b] - initial_full[a]
            v1 = initial_full[c] - initial_full[a]
            v2 = initial_full[d] - initial_full[a]
            s0 = float(np.dot(v0, np.cross(v1, v2)))
            w0 = final_full[b] - final_full[a]
            w1 = final_full[c] - final_full[a]
            w2 = final_full[d] - final_full[a]
            s1 = float(np.dot(w0, np.cross(w1, w2)))
            max_chirality = max(max_chirality, abs(s1 - s0))
    return {
        "max_bond_length_deviation_angstrom": float(max_bond),
        "max_bond_angle_deviation_degrees": float(max_angle),
        "max_chirality_signed_volume_deviation_angstrom3": float(
            max_chirality
        ),
    }


def _geometry_deviation_metrics_batch(
    receptor: Any,
    summary: Mapping[str, Any],
    flex_atom_indices: Sequence[int],
    initial_coords: np.ndarray,
    final_coords_batch: np.ndarray,
) -> list[dict[str, float]]:
    """Batch geometry/chirality deviation metrics with native Rayon fallback."""
    final_batch = np.ascontiguousarray(final_coords_batch, dtype=np.float64)
    if final_batch.ndim != 3 or final_batch.shape[2] != 3:
        raise ValueError("final_coords_batch must have shape [P,F,3]")
    if final_batch.shape[0] == 0:
        return []
    initial = np.ascontiguousarray(initial_coords, dtype=np.float64)
    if initial.shape != final_batch.shape[1:]:
        raise ValueError("initial and final flex coordinate shapes differ")
    function = _native_scoring_sidechain_function("flex_geometry_deviation_batch")
    if function is not None:
        try:
            flex_indices = [int(value) for value in flex_atom_indices]
            flex_map = set(flex_indices)
            bonds: list[tuple[int, int]] = []
            triples: list[tuple[int, int, int]] = []
            quads: list[tuple[int, int, int, int]] = []
            for residue in summary["residues"]:
                for ia, ib in residue["heavy_bond_pairs"]:
                    if int(ia) in flex_map or int(ib) in flex_map:
                        bonds.append((int(ia), int(ib)))
                for ia, ib, ic in residue["heavy_angle_triples"]:
                    if (
                        int(ia) in flex_map
                        or int(ib) in flex_map
                        or int(ic) in flex_map
                    ):
                        triples.append((int(ia), int(ib), int(ic)))
                for a, b, c, d in residue["chirality_quads"]:
                    quads.append((int(a), int(b), int(c), int(d)))
            receptor_coords = np.ascontiguousarray(
                np.asarray(receptor.coordinates_np[0], dtype=np.float64)
            )
            result = function(
                final_batch,
                initial,
                np.asarray(flex_indices, dtype=np.int64),
                receptor_coords,
                np.asarray(bonds, dtype=np.int64).reshape(-1, 2),
                np.asarray(triples, dtype=np.int64).reshape(-1, 3),
                np.asarray(quads, dtype=np.int64).reshape(-1, 4),
            )
            bond_values = np.asarray(result[0], dtype=np.float64)
            angle_values = np.asarray(result[1], dtype=np.float64)
            chirality_values = np.asarray(result[2], dtype=np.float64)
            return [
                {
                    "max_bond_length_deviation_angstrom": float(
                        bond_values[index]
                    ),
                    "max_bond_angle_deviation_degrees": float(
                        angle_values[index]
                    ),
                    "max_chirality_signed_volume_deviation_angstrom3": float(
                        chirality_values[index]
                    ),
                }
                for index in range(final_batch.shape[0])
            ]
        except Exception:
            pass
    return [
        _geometry_deviation_metrics(
            receptor,
            summary,
            flex_atom_indices,
            initial,
            final_batch[index],
        )
        for index in range(final_batch.shape[0])
    ]


def _collect_flex_layout(
    receptor: Any,
    summary: Mapping[str, Any],
) -> dict[str, Any]:
    flex_atom_indices: list[int] = []
    flex_residue_group: list[int] = []
    per_residue_chi: list[dict[str, Any]] = []
    for group_id, residue_entry in enumerate(summary["residues"]):
        local_atoms = list(residue_entry["sidechain_heavy_atom_indices"])
        start = len(flex_atom_indices)
        flex_atom_indices.extend(int(v) for v in local_atoms)
        flex_residue_group.extend(
            [int(residue_entry["residue_index"])] * len(local_atoms)
        )
        global_to_local = {
            int(global_index): start + offset
            for offset, global_index in enumerate(local_atoms)
        }
        chi_list = []
        for chi in residue_entry["chi_definitions"]:
            a, b, c, d = [int(v) for v in chi["atom_indices"]]
            moving_heavy = [
                global_to_local[int(v)]
                for v in chi["moving_heavy_atom_indices"]
                if int(v) in global_to_local
            ]
            chi_list.append(
                {
                    "chi_index": int(chi["chi_index"]),
                    "name": chi["name"],
                    "atom_indices": [a, b, c, d],
                    "axis_b_global": int(b),
                    "axis_c_global": int(c),
                    "axis_b_local": global_to_local.get(int(b)),
                    "axis_c_local": global_to_local.get(int(c)),
                    "moving_local_indices": moving_heavy,
                    "initial_deg": float(chi["initial_deg"]),
                }
            )
        per_residue_chi.append(
            {
                "key": residue_entry["key"],
                "residue_name": residue_entry["residue_name"],
                "group_id": int(group_id),
                "chi": chi_list,
                "global_to_flex": global_to_local,
            }
        )
    full_coords = np.asarray(receptor.coordinates_np[0], dtype=np.float64)
    flex_coords = np.ascontiguousarray(
        full_coords[np.asarray(flex_atom_indices, dtype=np.intp)],
        dtype=np.float64,
    )
    return {
        "flex_atom_indices": flex_atom_indices,
        "flex_residue_group": flex_residue_group,
        "per_residue_chi": per_residue_chi,
        "initial_flex_coords": flex_coords,
        "fixed_receptor_coords": full_coords,
        "global_to_flex": {
            int(global_index): local_index
            for local_index, global_index in enumerate(flex_atom_indices)
        },
    }


def _resolve_flex_global_coords(
    flex_coords: np.ndarray,
    layout: Mapping[str, Any],
    global_index: int,
) -> np.ndarray:
    local = layout["global_to_flex"].get(int(global_index))
    if local is not None:
        return flex_coords[int(local)]
    return np.asarray(
        layout["fixed_receptor_coords"][int(global_index)], dtype=np.float64
    )


def _apply_flex_chi_step(
    flex_coords: np.ndarray,
    layout: Mapping[str, Any],
    q_side_step: np.ndarray,
) -> np.ndarray:
    updated = flex_coords.copy()
    chi_flat: list[dict[str, Any]] = []
    for residue_chi in layout["per_residue_chi"]:
        for chi in residue_chi["chi"]:
            chi_flat.append(chi)
    for index, chi in enumerate(chi_flat):
        if index >= len(q_side_step):
            break
        q_step = float(q_side_step[index])
        moving = chi["moving_local_indices"]
        if not moving or abs(q_step) <= 1.0e-15:
            continue
        b_point = _resolve_flex_global_coords(
            updated, layout, int(chi["axis_b_global"])
        )
        c_point = _resolve_flex_global_coords(
            updated, layout, int(chi["axis_c_global"])
        )
        axis_vector = c_point - b_point
        axis_norm = float(np.linalg.norm(axis_vector))
        if axis_norm <= 1.0e-12:
            continue
        # Lever arm is computed during projection; q step is already in
        # Angstrom-equivalent units, convert using current lever.
        relative_moving = updated[moving] - b_point
        axis_unit = axis_vector / axis_norm
        perpendicular = relative_moving - np.outer(
            relative_moving @ axis_unit, axis_unit
        )
        lever = max(
            float(
                np.sqrt(
                    np.mean(np.sum(perpendicular * perpendicular, axis=1))
                )
            ),
            0.5,
        )
        angle = q_step / lever
        updated[moving] = _rotate_points_about_axis(
            updated[moving], b_point, axis_unit, angle
        )
    return updated


def _sidechain_projected_gradient(
    flex_coords: np.ndarray,
    flex_grad: np.ndarray,
    layout: Mapping[str, Any],
) -> tuple[np.ndarray, list[float]]:
    parts: list[float] = []
    levers: list[float] = []
    for residue_chi in layout["per_residue_chi"]:
        for chi in residue_chi["chi"]:
            moving = chi["moving_local_indices"]
            if not moving:
                parts.append(0.0)
                levers.append(1.0)
                continue
            b_point = _resolve_flex_global_coords(
                flex_coords, layout, int(chi["axis_b_global"])
            )
            c_point = _resolve_flex_global_coords(
                flex_coords, layout, int(chi["axis_c_global"])
            )
            axis_vector = c_point - b_point
            axis_norm = float(np.linalg.norm(axis_vector))
            if axis_norm <= 1.0e-12:
                parts.append(0.0)
                levers.append(1.0)
                continue
            axis_unit = axis_vector / axis_norm
            relative_moving = flex_coords[moving] - b_point
            perpendicular = relative_moving - np.outer(
                relative_moving @ axis_unit, axis_unit
            )
            lever = max(
                float(
                    np.sqrt(
                        np.mean(
                            np.sum(perpendicular * perpendicular, axis=1)
                        )
                    )
                ),
                0.5,
            )
            velocity = np.cross(axis_unit[None, :], relative_moving)
            g_torsion = float(
                np.sum(flex_grad[moving] * velocity)
            )
            levers.append(float(lever))
            parts.append(float(g_torsion / lever))
    return np.asarray(parts, dtype=np.float64), levers


def _current_chi_degrees(
    flex_coords: np.ndarray,
    layout: Mapping[str, Any],
) -> dict[str, list[float]]:
    result: dict[str, list[float]] = {}
    for residue_chi in layout["per_residue_chi"]:
        values: list[float] = []
        for chi in residue_chi["chi"]:
            a, b, c, d = [int(v) for v in chi["atom_indices"]]
            points = [
                _resolve_flex_global_coords(flex_coords, layout, global_index)
                for global_index in (a, b, c, d)
            ]
            values.append(
                _dihedral_degrees(
                    points[0], points[1], points[2], points[3]
                )
            )
        result[str(residue_chi["key"])] = values
    return result


def build_flex_sidechain_model(
    receptor: Any,
    ligand: Any,
    flex_residues: Sequence[str] | None,
    pocket_center: Sequence[float],
    pocket_size: Sequence[float],
    *,
    config: Any | None = None,
    rotors: Sequence[Any] = (),
) -> dict[str, Any]:
    """Build the background context + native flex evaluator for one complex."""
    from betelgeuze_engine_v2.docking import scorer_v2
    from betelgeuze_engine_v2.docking import post_relax
    import betelgeuze_engine_v2_native as native

    if config is None:
        config = scorer_v2.ScorerV2Config()
        if flex_residues is not None:
            config = scorer_v2.ScorerV2Config(flex_residues=flex_residues)
    normalized = normalize_flex_residue_tokens(
        flex_residues if flex_residues is not None else config.flex_residues
    )
    if normalized is None:
        raise _invalid("flex_residues must be provided to build a flex model")
    summary = validate_flex_residues(receptor, normalized)
    layout = _collect_flex_layout(receptor, summary)
    flex_atom_indices = list(layout["flex_atom_indices"])
    box_center = tuple(float(v) for v in pocket_center)
    box_half = tuple(0.5 * float(v) for v in pocket_size)
    pocket_size_tuple = tuple(float(v) for v in pocket_size)
    background_config = replace(config, flex_residues=None)
    background_typing = scorer_v2.derive_scorer_v2_typing(
        receptor,
        ligand,
        rotors=rotors,
        metal_coordination=bool(background_config.metal_coordination),
        keep_binding_waters=bool(background_config.keep_binding_waters),
        pocket_center=box_center,
        pocket_size=pocket_size_tuple,
        flex_residues=None,
        exclude_receptor_atom_indices=flex_atom_indices,
    )
    background_context = scorer_v2.build_native_scorer_context(
        background_typing,
        background_config,
        box_center,
        box_half,
        include_flex=False,
        native_module=native,
    )
    full_typing = scorer_v2.derive_scorer_v2_typing(
        receptor,
        ligand,
        rotors=rotors,
        metal_coordination=bool(config.metal_coordination),
        keep_binding_waters=bool(config.keep_binding_waters),
        pocket_center=box_center,
        pocket_size=pocket_size_tuple,
        flex_residues=normalized,
    )
    full_rec_map = {
        int(global_index): hi
        for hi, global_index in enumerate(full_typing.rec_heavy_indices)
    }
    flex_radii: list[float] = []
    flex_vdw: list[float] = []
    flex_hyd: list[bool] = []
    flex_donor: list[bool] = []
    flex_acceptor: list[bool] = []
    for global_index in flex_atom_indices:
        hi = full_rec_map.get(int(global_index))
        if hi is None:
            raise _invalid(
                "flexible sidechain atom is absent from full scorer typing"
            )
        flex_radii.append(float(full_typing.rec_heavy_radii[hi]))
        flex_vdw.append(float(full_typing.rec_heavy_vdw[hi]))
        flex_hyd.append(bool(full_typing.rec_heavy_hyd[hi]))
        flex_donor.append(bool(full_typing.rec_heavy_donor[hi]))
        flex_acceptor.append(bool(full_typing.rec_heavy_acceptor[hi]))
    # Static protein background heavy atoms for flexible-sidechain clashes.
    bg_coords: list[list[float]] = []
    bg_radii: list[float] = []
    bg_vdw: list[float] = []
    bg_residue_ids: list[int] = []
    if background_typing.rec_heavy_coords.size:
        bg_all_coords = np.asarray(
            background_typing.rec_heavy_coords, dtype=np.float64
        )
        for rj, global_index in enumerate(background_typing.rec_heavy_indices):
            if background_typing.rec_heavy_metal[rj]:
                continue
            if (
                background_config.keep_binding_waters
                and background_typing.rec_heavy_binding_water[rj]
            ):
                continue
            atom = receptor.atoms[int(global_index)]
            residue = receptor.residues[int(atom.residue_index)]
            bg_coords.append(
                [float(v) for v in bg_all_coords[rj]]
            )
            bg_radii.append(float(background_typing.rec_heavy_radii[rj]))
            bg_vdw.append(float(background_typing.rec_heavy_vdw[rj]))
            bg_residue_ids.append(int(residue.index))
    bg_array = (
        np.asarray(bg_coords, dtype=np.float64).reshape(-1, 3)
        if bg_coords
        else np.zeros((0, 3), dtype=np.float64)
    )
    evaluator = native.NativeFlexSidechainEvaluator(
        int(background_typing.n_lig_total),
        [int(v) for v in background_typing.lig_heavy_indices],
        [float(v) for v in background_typing.lig_heavy_radii],
        [float(v) for v in background_typing.lig_heavy_vdw],
        [bool(v) for v in background_typing.lig_heavy_hyd],
        [bool(v) for v in background_typing.lig_heavy_donor],
        [bool(v) for v in background_typing.lig_heavy_acceptor],
        flex_radii,
        flex_vdw,
        flex_hyd,
        flex_donor,
        flex_acceptor,
        [int(v) for v in layout["flex_residue_group"]],
        [int(v) for v in flex_atom_indices],
        bg_array,
        bg_radii,
        bg_vdw,
        bg_residue_ids,
        float(config.r_on),
        float(config.r_cut),
        float(config.w_g1),
        float(config.w_g2),
        float(config.w_rep),
        float(config.w_hyd),
        float(config.w_hb),
        float(config.soft_rep_scale),
        float(config.core_vdw_ratio),
        float(config.w_core),
    )
    ligand_elements = [str(atom.element) for atom in ligand.atoms]
    ligand_bonds = [
        {
            "atom_i": int(bond.atom_i),
            "atom_j": int(bond.atom_j),
            "order": float(bond.order),
        }
        for bond in ligand.bonds
    ]
    topology = post_relax.normalize_ligand_topology(
        int(ligand.atom_count),
        ligand_elements,
        ligand_bonds=ligand_bonds,
    )
    ligand_rotors = (
        post_relax.detect_rotatable_bonds_for_relaxation(topology)
        if topology is not None
        else []
    )
    torsion_batch = (
        post_relax._build_torsion_batch(ligand_rotors, int(ligand.atom_count))
        if ligand_rotors
        else None
    )
    return {
        "summary": summary,
        "layout": layout,
        "flex_atom_indices": flex_atom_indices,
        "flex_residue_group": list(layout["flex_residue_group"]),
        "background_config": background_config,
        "background_typing": background_typing,
        "background_context": background_context,
        "full_typing": full_typing,
        "evaluator": evaluator,
        "ligand_rotors": ligand_rotors,
        "torsion_batch": torsion_batch,
        "post_relax_module": post_relax,
        "config": config,
    }


def joint_refine_poses(
    receptor: Any,
    ligand: Any,
    poses: Sequence[Mapping[str, Any]],
    flex_residues: Sequence[str] | None,
    pocket_center: Sequence[float],
    pocket_size: Sequence[float],
    *,
    config: Any | None = None,
    rotors: Sequence[Any] = (),
    iterations_budget: int = 8,
    initial_step_size: float = 0.15,
    max_displacement_angstrom: float = 0.5,
) -> dict[str, Any]:
    """Jointly refine ligand 6-DOF + torsions and sidechain chi1..chi4.

    ``poses`` entries must each contain a full ligand ``"coordinates"`` array
    shaped ``(ligand.atom_count, 3)``.  Returns refreshed pose dictionaries
    (original keys preserved, ``coordinates`` replaced, plus refined score,
    chi metadata and per-pose flex coordinates), per-pose and aggregate
    geometry/chirality validation, and timing metadata.  This function is
    deterministic and zero-torch.
    """
    started = time.perf_counter()
    if not isinstance(iterations_budget, int) or iterations_budget < 0:
        raise ValueError("iterations_budget must be a non-negative integer")
    if (
        not isinstance(initial_step_size, (int, float))
        or isinstance(initial_step_size, bool)
        or not math.isfinite(float(initial_step_size))
        or float(initial_step_size) <= 0.0
    ):
        raise ValueError("initial_step_size must be finite and positive")
    if (
        not isinstance(max_displacement_angstrom, (int, float))
        or isinstance(max_displacement_angstrom, bool)
        or not math.isfinite(float(max_displacement_angstrom))
        or float(max_displacement_angstrom) <= 0.0
    ):
        raise ValueError("max_displacement_angstrom must be finite and positive")
    model = build_flex_sidechain_model(
        receptor,
        ligand,
        flex_residues,
        pocket_center,
        pocket_size,
        config=config,
        rotors=rotors,
    )
    background_context = model["background_context"]
    evaluator = model["evaluator"]
    layout = model["layout"]
    summary = model["summary"]
    flex_atom_indices = model["flex_atom_indices"]
    ligand_rotors = model["ligand_rotors"]
    torsion_batch = model["torsion_batch"]
    post_relax = model["post_relax_module"]
    initial_flex_coords = np.asarray(
        layout["initial_flex_coords"], dtype=np.float64
    ).copy()
    initial_chi = _current_chi_degrees(initial_flex_coords, layout)
    n_lig = int(ligand.atom_count)

    def evaluate_state(
        lig_coords: np.ndarray, flex_coords: np.ndarray
    ) -> tuple[float, np.ndarray, np.ndarray]:
        bg_value, bg_grad = background_context.score_and_grad(
            lig_coords, False
        )
        bg_grad = np.asarray(bg_grad, dtype=np.float64)
        flex_energy, flat_lig_grad, flat_flex_grad = evaluator.eval(
            np.ascontiguousarray(lig_coords, dtype=np.float64),
            np.ascontiguousarray(flex_coords, dtype=np.float64),
        )
        flex_lig_grad = np.asarray(flat_lig_grad, dtype=np.float64).reshape(
            n_lig, 3
        )
        flex_grad = np.asarray(flat_flex_grad, dtype=np.float64).reshape(
            initial_flex_coords.shape[0], 3
        )
        total = float(bg_value) + float(flex_energy)
        return total, bg_grad + flex_lig_grad, flex_grad

    refined_poses: list[dict[str, Any]] = []
    aggregate_bond = 0.0
    aggregate_angle = 0.0
    aggregate_chirality = 0.0
    max_chi_delta = 0.0
    final_flex_coords_list: list[np.ndarray] = []
    for pose_index, pose in enumerate(poses):
        if not isinstance(pose, Mapping):
            raise ValueError("each pose must be a mapping with coordinates")
        if "coordinates" not in pose:
            raise ValueError("pose is missing coordinates")
        lig_initial = np.asarray(pose["coordinates"], dtype=np.float64).copy()
        if lig_initial.ndim != 2 or lig_initial.shape != (n_lig, 3):
            raise ValueError(
                "pose coordinates shape does not match ligand.atom_count"
            )
        if not np.all(np.isfinite(lig_initial)):
            raise ValueError("pose coordinates contain non-finite values")
        flex_initial = initial_flex_coords.copy()
        energy, lig_grad, flex_grad = evaluate_state(
            lig_initial, flex_initial
        )
        initial_energy = float(energy)
        current_lig = lig_initial.copy()
        current_flex = flex_initial.copy()
        iterations_run = 0
        accepted_updates = 0
        max_ligand_atom_move = 0.0
        initial_lig_ref = current_lig.copy()
        for iteration in range(int(iterations_budget)):
            iterations_run += 1
            try:
                q_lig, pivot, rotation_lever, torsion_levers = (
                    post_relax._project_gradient_to_internal_coordinates(
                        current_lig,
                        lig_grad,
                        ligand_rotors,
                        torsion_batch=torsion_batch,
                    )
                )
            except Exception:
                break
            q_side, _side_levers = _sidechain_projected_gradient(
                current_flex, flex_grad, layout
            )
            q_grad = np.concatenate(
                [
                    np.asarray(q_lig, dtype=np.float64),
                    np.asarray(q_side, dtype=np.float64),
                ]
            )
            grad_norm = float(np.linalg.norm(q_grad))
            if not math.isfinite(grad_norm) or grad_norm <= 1.0e-10:
                break
            direction = -q_grad / grad_norm
            step = min(
                float(initial_step_size), float(max_displacement_angstrom)
            )
            accepted = False
            for _line_search in range(8):
                direction_lig = direction[: len(q_lig)]
                direction_side = direction[len(q_lig) :]
                try:
                    proposal_lig = (
                        post_relax._apply_internal_coordinate_step(
                            current_lig,
                            direction_lig,
                            step,
                            pivot=pivot,
                            rotation_lever=rotation_lever,
                            torsion_levers=torsion_levers,
                            rotatable_specs=ligand_rotors,
                        )
                    )
                except Exception:
                    step *= 0.5
                    continue
                proposal_flex = _apply_flex_chi_step(
                    current_flex,
                    layout,
                    direction_side * step,
                )
                try:
                    proposal_energy, proposal_lig_grad, proposal_flex_grad = (
                        evaluate_state(proposal_lig, proposal_flex)
                    )
                except Exception:
                    step *= 0.5
                    continue
                if (
                    math.isfinite(proposal_energy)
                    and proposal_energy < energy - 1.0e-9
                ):
                    current_lig = proposal_lig
                    current_flex = proposal_flex
                    energy = proposal_energy
                    lig_grad = proposal_lig_grad
                    flex_grad = proposal_flex_grad
                    accepted = True
                    accepted_updates += 1
                    max_ligand_atom_move = max(
                        max_ligand_atom_move,
                        float(
                            np.max(
                                np.linalg.norm(
                                    current_lig - initial_lig_ref, axis=1
                                )
                            )
                        ),
                    )
                    break
                step *= 0.5
                if step <= 1.0e-5:
                    break
            if not accepted:
                break
        final_chi = _current_chi_degrees(current_flex, layout)
        pose_chi_delta: dict[str, list[float]] = {}
        for key, final_values in final_chi.items():
            initial_values = initial_chi.get(key, [])
            deltas = [
                float(((f - i + 180.0) % 360.0) - 180.0)
                for f, i in zip(final_values, initial_values)
            ]
            pose_chi_delta[key] = deltas
            if deltas:
                max_chi_delta = max(max_chi_delta, max(abs(v) for v in deltas))
        refined = dict(pose)
        refined["coordinates"] = [
            [float(v) for v in row] for row in current_lig.tolist()
        ]
        refined["initial_score"] = float(initial_energy)
        refined["refined_score"] = float(energy)
        refined["refine_iterations"] = int(iterations_run)
        refined["refine_accepted_updates"] = int(accepted_updates)
        refined["refine_max_ligand_atom_displacement_angstrom"] = float(
            max_ligand_atom_move
        )
        refined["flex_chi_initial_deg"] = initial_chi
        refined["flex_chi_final_deg"] = final_chi
        refined["flex_chi_delta_deg"] = pose_chi_delta
        refined["flex_coordinates"] = [
            [float(v) for v in row] for row in current_flex.tolist()
        ]
        refined_poses.append(refined)
        final_flex_coords_list.append(current_flex)
    if refined_poses:
        geometries = _geometry_deviation_metrics_batch(
            receptor,
            summary,
            flex_atom_indices,
            initial_flex_coords,
            np.asarray(final_flex_coords_list, dtype=np.float64),
        )
        for refined, geometry in zip(refined_poses, geometries, strict=True):
            refined["geometry_validation"] = geometry
            aggregate_bond = max(
                aggregate_bond,
                geometry["max_bond_length_deviation_angstrom"],
            )
            aggregate_angle = max(
                aggregate_angle,
                geometry["max_bond_angle_deviation_degrees"],
            )
            aggregate_chirality = max(
                aggregate_chirality,
                geometry["max_chirality_signed_volume_deviation_angstrom3"],
            )
    elapsed = time.perf_counter() - started
    return {
        "schema_id": FLEX_SIDECHAINS_SCHEMA_ID,
        "flex_residues": str_list(summary["requested"]),
        "flex_residue_summary": summary,
        "flex_atom_indices": [int(v) for v in flex_atom_indices],
        "poses": refined_poses,
        "geometry_validation": {
            "max_bond_length_deviation_angstrom": float(aggregate_bond),
            "max_bond_angle_deviation_degrees": float(aggregate_angle),
            "max_chirality_signed_volume_deviation_angstrom3": float(
                aggregate_chirality
            ),
            "max_abs_chi_change_degrees": float(max_chi_delta),
        },
        "timings_sec": {
            "total": float(elapsed),
            "per_pose": float(elapsed / len(poses)) if poses else 0.0,
        },
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }



FLEX_ILS_SCHEMA_ID = "betelgeuze.engine_v2_flex_ils/1.0.0"


def _backbone_phi_psi_degrees(
    receptor: Any, residue_index: int
) -> tuple[float, float]:
    """Compute phi/psi from receptor backbone N/CA/C coordinates (degrees)."""
    ro = receptor.residues[int(residue_index)]
    chain_index = int(ro.chain_index)
    chain_residues = [
        r for r in receptor.residues if int(r.chain_index) == chain_index
    ]
    chain_residues.sort(key=lambda r: (int(r.sequence_number), int(r.index)))
    pos = None
    for i, r in enumerate(chain_residues):
        if int(r.index) == int(residue_index):
            pos = i
            break
    if pos is None:
        return (-60.0, -45.0)
    coords = np.asarray(receptor.coordinates_np[0], dtype=np.float64)

    def atom_index(res: Any, name: str) -> int | None:
        target = name.strip().upper()
        for atom in receptor.atoms:
            if int(atom.residue_index) != int(res.index):
                continue
            if str(atom.name).strip().upper() == target:
                return int(atom.index)
        return None

    cur = chain_residues[pos]
    n_cur = atom_index(cur, "N")
    ca_cur = atom_index(cur, "CA")
    c_cur = atom_index(cur, "C")
    phi = -60.0
    psi = -45.0
    if pos > 0 and n_cur is not None and ca_cur is not None and c_cur is not None:
        c_prev = atom_index(chain_residues[pos - 1], "C")
        if c_prev is not None:
            phi = _dihedral_degrees(
                coords[c_prev], coords[n_cur], coords[ca_cur], coords[c_cur]
            )
    if (
        pos + 1 < len(chain_residues)
        and n_cur is not None
        and ca_cur is not None
        and c_cur is not None
    ):
        n_next = atom_index(chain_residues[pos + 1], "N")
        if n_next is not None:
            psi = _dihedral_degrees(
                coords[n_cur], coords[ca_cur], coords[c_cur], coords[n_next]
            )
    return (float(phi), float(psi))



def _build_rdkit_mol_from_system(ligand: Any, coordinates: np.ndarray) -> Any | None:
    """Build a sanitized RDKit molecule from an AllAtomSystem ligand + coordinates."""
    try:
        from rdkit import Chem

        editable = Chem.RWMol()
        conf = Chem.Conformer(int(ligand.atom_count))
        for index, atom in enumerate(ligand.atoms):
            symbol = str(atom.element).strip()
            symbol = symbol[0].upper() + symbol[1:].lower()
            rd_atom = Chem.Atom(symbol)
            rd_atom.SetFormalCharge(int(getattr(atom, "formal_charge", 0) or 0))
            editable.AddAtom(rd_atom)
            conf.SetAtomPosition(
                index,
                (
                    float(coordinates[index, 0]),
                    float(coordinates[index, 1]),
                    float(coordinates[index, 2]),
                ),
            )
        editable.AddConformer(conf, assignId=True)
        for bond in ligand.bonds:
            i, j = int(bond.atom_i), int(bond.atom_j)
            order = float(bond.order)
            aromatic = bool(getattr(bond, "aromatic", False))
            if aromatic or abs(order - 1.5) < 1.0e-6:
                bt = Chem.BondType.AROMATIC
            elif abs(order - 1.0) < 1.0e-6:
                bt = Chem.BondType.SINGLE
            elif abs(order - 2.0) < 1.0e-6:
                bt = Chem.BondType.DOUBLE
            elif abs(order - 3.0) < 1.0e-6:
                bt = Chem.BondType.TRIPLE
            else:
                return None
            editable.AddBond(i, j, bt)
            if bt == Chem.BondType.AROMATIC:
                editable.GetAtomWithIdx(i).SetIsAromatic(True)
                editable.GetAtomWithIdx(j).SetIsAromatic(True)
        mol = editable.GetMol()
        Chem.SanitizeMol(mol)
        return mol
    except Exception:
        return None


def _mmff_position_restrained_cleanup(
    coordinates: np.ndarray,
    ligand: Any,
    *,
    template_sdf: str | None = None,
    position_force_constant: float = 10.0,
    max_iters: int = 200,
) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Restrained MMFF94 ligand relaxation used as a chemical-validity cleanup.

    It removes internal MMFF strain/clashes flagged by PoseBusters while keeping
    the ligand close to the Flex-in-ILS joint BFGS pose (position restraints).
    Deterministic, zero-torch, ligand-only; sidechain coordinates are untouched.
    """
    coords = np.ascontiguousarray(coordinates, dtype=np.float64)
    mol = None
    if template_sdf is not None:
        try:
            from rdkit import Chem

            mol = Chem.SDMolSupplier(str(template_sdf), removeHs=False, sanitize=True)[0]
            if mol is not None and mol.GetNumAtoms() == coords.shape[0]:
                conf = mol.GetConformer()
                for idx in range(mol.GetNumAtoms()):
                    conf.SetAtomPosition(
                        idx,
                        (
                            float(coords[idx, 0]),
                            float(coords[idx, 1]),
                            float(coords[idx, 2]),
                        ),
                    )
            else:
                mol = None
        except Exception:
            mol = None
    if mol is None:
        mol = _build_rdkit_mol_from_system(ligand, coords)
    if mol is None:
        return None, {"applied": False, "reason": "rdkit_mol_build_failed"}
    try:
        from rdkit.Chem import AllChem

        has_mmff = bool(AllChem.MMFFHasAllMoleculeParams(mol))
        if has_mmff:
            props = AllChem.MMFFGetMoleculeProperties(mol)
            ff = AllChem.MMFFGetMoleculeForceField(mol, props)
        else:
            ff = AllChem.UFFGetMoleculeForceField(mol)
        if ff is None:
            return None, {"applied": False, "reason": "forcefield_unavailable"}
        for idx in range(mol.GetNumAtoms()):
            if has_mmff:
                ff.MMFFAddPositionConstraint(idx, 0.0, float(position_force_constant))
            else:
                ff.UFFAddPositionConstraint(idx, 0.0, float(position_force_constant))
        ff.Initialize()
        steps = max(1, int(max_iters) // 20)
        for _ in range(steps):
            ff.Minimize(maxIts=20)
        conf = mol.GetConformer()
        new_coords = np.asarray(conf.GetPositions(), dtype=np.float64)
        if not np.isfinite(new_coords).all():
            return None, {"applied": False, "reason": "non_finite"}
        disp = np.linalg.norm(new_coords - coords, axis=1)
        try:
            mmff_energy = float(ff.CalcEnergy())
        except Exception:
            mmff_energy = None
        return new_coords, {
            "applied": True,
            "forcefield": "MMFF94" if has_mmff else "UFF",
            "position_force_constant": float(position_force_constant),
            "max_displacement_angstrom": float(np.max(disp)),
            "mean_displacement_angstrom": float(np.mean(disp)),
            "internal_forcefield_energy": mmff_energy,
        }
    except Exception as exc:  # pragma: no cover - defensive fail-open metadata
        return None, {"applied": False, "reason": f"cleanup_exception:{type(exc).__name__}"}


_VDW_RADII_APPROX = {
    "H": 1.20, "D": 1.20, "C": 1.70, "N": 1.55, "O": 1.52, "F": 1.47,
    "P": 1.80, "S": 1.80, "CL": 1.75, "BR": 1.85, "I": 1.98, "B": 1.92,
}


def _mmff_energy_at_coords(
    coordinates: np.ndarray,
    ligand: Any,
    template_sdf: str | None = None,
) -> float | None:
    """Return ligand MMFF94/UFF internal energy for a coordinate set (None on failure)."""
    coords = np.ascontiguousarray(coordinates, dtype=np.float64)
    mol = None
    if template_sdf is not None:
        try:
            from rdkit import Chem

            mol = Chem.SDMolSupplier(str(template_sdf), removeHs=False, sanitize=True)[0]
            if mol is not None and mol.GetNumAtoms() == coords.shape[0]:
                conf = mol.GetConformer()
                for idx in range(mol.GetNumAtoms()):
                    conf.SetAtomPosition(
                        idx, (float(coords[idx, 0]), float(coords[idx, 1]), float(coords[idx, 2]))
                    )
            else:
                mol = None
        except Exception:
            mol = None
    if mol is None:
        mol = _build_rdkit_mol_from_system(ligand, coords)
    if mol is None:
        return None
    try:
        from rdkit.Chem import AllChem

        if bool(AllChem.MMFFHasAllMoleculeParams(mol)):
            props = AllChem.MMFFGetMoleculeProperties(mol)
            ff = AllChem.MMFFGetMoleculeForceField(mol, props)
        else:
            ff = AllChem.UFFGetMoleculeForceField(mol)
        if ff is None:
            return None
        ff.Initialize()
        val = float(ff.CalcEnergy())
        return val if math.isfinite(val) else None
    except Exception:
        return None


def _ligand_protein_clearance(
    lig_coords: np.ndarray,
    ligand: Any,
    receptor: Any,
    receptor_coords: np.ndarray,
) -> float:
    """Minimum ligand-heavy/receptor-heavy vdw-normalized distance (PB clash proxy)."""
    lcoords = np.asarray(lig_coords, dtype=np.float64)
    rcoords = np.asarray(receptor_coords, dtype=np.float64)
    l_idx = [i for i, a in enumerate(ligand.atoms) if str(a.element).strip().upper() not in ("H", "D")]
    r_idx = [i for i, a in enumerate(receptor.atoms) if str(a.element).strip().upper() not in ("H", "D")]
    if not l_idx or not r_idx:
        return 1.0e9
    lp = lcoords[np.asarray(l_idx, dtype=np.intp)]
    rp = rcoords[np.asarray(r_idx, dtype=np.intp)]
    lr = np.asarray(
        [_VDW_RADII_APPROX.get(str(ligand.atoms[i].element).strip().upper(), 1.70) for i in l_idx],
        dtype=np.float64,
    )
    rr = np.asarray(
        [_VDW_RADII_APPROX.get(str(receptor.atoms[i].element).strip().upper(), 1.70) for i in r_idx],
        dtype=np.float64,
    )
    # vectorized squared distances
    d2 = np.sum((lp[:, None, :] - rp[None, :, :]) ** 2, axis=2)
    d = np.sqrt(np.maximum(d2, 0.0))
    ratio = d / (lr[:, None] + rr[None, :])
    return float(np.min(ratio))


def _flex_rotamer_batch_clash_energy_python(
    ligand_coordinates_batch: np.ndarray,
    flex_coordinates_batch: np.ndarray,
    fixed_receptor_coordinates: np.ndarray,
    flex_atom_indices: Sequence[int],
    ligand_radii: np.ndarray,
    flex_radii: np.ndarray,
    fixed_radii: np.ndarray,
    *,
    clash_ratio: float,
    contact_cutoff: float,
    repulsive_scale: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    ligands = np.asarray(ligand_coordinates_batch, dtype=np.float64)
    flex_batch = np.asarray(flex_coordinates_batch, dtype=np.float64)
    fixed = np.asarray(fixed_receptor_coordinates, dtype=np.float64)
    l_radii = np.asarray(ligand_radii, dtype=np.float64)
    f_radii = np.asarray(flex_radii, dtype=np.float64)
    r_radii = np.asarray(fixed_radii, dtype=np.float64)
    if (
        ligands.ndim != 3
        or flex_batch.ndim != 3
        or fixed.ndim != 2
        or fixed.shape[1] != 3
        or ligands.shape[0] != flex_batch.shape[0]
        or ligands.shape[2] != 3
        or flex_batch.shape[2] != 3
        or ligands.shape[1] != l_radii.size
        or flex_batch.shape[1] != f_radii.size
        or fixed.shape[0] != r_radii.size
        or len(flex_atom_indices) != f_radii.size
    ):
        raise ValueError("flex rotamer batch shape mismatch")
    if not (
        np.isfinite(ligands).all()
        and np.isfinite(flex_batch).all()
        and np.isfinite(fixed).all()
        and np.isfinite(l_radii).all()
        and np.isfinite(f_radii).all()
        and np.isfinite(r_radii).all()
    ):
        raise ValueError("flex rotamer batch arrays must be finite")
    min_out: list[float] = []
    clash_out: list[int] = []
    energy_out: list[float] = []
    contact_out: list[int] = []
    for pose_index in range(ligands.shape[0]):
        minimum = float("inf")
        clashes = 0
        contacts = 0
        energy = 0.0
        for fi in range(flex_batch.shape[1]):
            flex_atom = flex_batch[pose_index, fi]
            flex_radius = float(f_radii[fi])
            for li in range(ligands.shape[1]):
                delta = flex_atom - ligands[pose_index, li]
                distance = float(np.sqrt(np.dot(delta, delta)))
                if distance < minimum:
                    minimum = distance
                sigma = flex_radius + float(l_radii[li])
                if distance < clash_ratio * sigma:
                    clashes += 1
                if distance < contact_cutoff:
                    contacts += 1
                    energy += repulsive_scale * (
                        sigma / max(distance, 1.0e-8)
                    ) ** 6
            for ri in range(fixed.shape[0]):
                delta = flex_atom - fixed[ri]
                distance = float(np.sqrt(np.dot(delta, delta)))
                if distance < minimum:
                    minimum = distance
                sigma = flex_radius + float(r_radii[ri])
                if distance < clash_ratio * sigma:
                    clashes += 1
                if distance < contact_cutoff:
                    contacts += 1
                    energy += repulsive_scale * (
                        sigma / max(distance, 1.0e-8)
                    ) ** 6
        if not math.isfinite(minimum):
            minimum = 1.0e9
        min_out.append(minimum)
        clash_out.append(clashes)
        energy_out.append(energy)
        contact_out.append(contacts)
    return (
        np.asarray(min_out, dtype=np.float64),
        np.asarray(clash_out, dtype=np.int64),
        np.asarray(energy_out, dtype=np.float64),
        np.asarray(contact_out, dtype=np.int64),
    )


def flex_rotamer_batch_clash_energy(
    ligand_coordinates_batch: np.ndarray,
    flex_coordinates_batch: np.ndarray,
    fixed_receptor_coordinates: np.ndarray,
    flex_atom_indices: Sequence[int],
    ligand_radii: np.ndarray,
    flex_radii: np.ndarray,
    fixed_radii: np.ndarray,
    *,
    clash_ratio: float = 0.8,
    contact_cutoff: float = 4.5,
    repulsive_scale: float = 1.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Evaluate rotamer batch minimum distance/clashes/contacts/repulsion."""
    ligands = np.ascontiguousarray(ligand_coordinates_batch, dtype=np.float64)
    flex_batch = np.ascontiguousarray(flex_coordinates_batch, dtype=np.float64)
    fixed = np.ascontiguousarray(fixed_receptor_coordinates, dtype=np.float64)
    indices = np.ascontiguousarray(flex_atom_indices, dtype=np.int64)
    l_radii = np.ascontiguousarray(ligand_radii, dtype=np.float64)
    f_radii = np.ascontiguousarray(flex_radii, dtype=np.float64)
    r_radii = np.ascontiguousarray(fixed_radii, dtype=np.float64)
    function = _native_scoring_sidechain_function(
        "flex_rotamer_batch_clash_energy"
    )
    if function is not None:
        try:
            result = function(
                ligands,
                flex_batch,
                fixed,
                indices,
                l_radii,
                f_radii,
                r_radii,
                float(clash_ratio),
                float(contact_cutoff),
                float(repulsive_scale),
            )
            return (
                np.asarray(result[0], dtype=np.float64),
                np.asarray(result[1], dtype=np.int64),
                np.asarray(result[2], dtype=np.float64),
                np.asarray(result[3], dtype=np.int64),
            )
        except Exception:
            pass
    return _flex_rotamer_batch_clash_energy_python(
        ligands,
        flex_batch,
        fixed,
        [int(value) for value in indices],
        l_radii,
        f_radii,
        r_radii,
        clash_ratio=float(clash_ratio),
        contact_cutoff=float(contact_cutoff),
        repulsive_scale=float(repulsive_scale),
    )


def flex_ils_dock(
    receptor: Any,
    ligand: Any,
    flex_residues: Sequence[str] | None,
    pocket_center: Sequence[float],
    pocket_size: Sequence[float],
    *,
    config: Any | None = None,
    rotors: Sequence[Any] = (),
    n_walkers: int = 12,
    mc_steps: int = 8,
    mc_bfgs_iters: int = 10,
    n_polish: int = 8,
    rotamer_top_k: int = 3,
    master_seed: int = 7,
    cluster_rmsd: float = 1.0,
    thread_count: int = 1,
    seed_poses: Sequence[Mapping[str, Any]] | None = None,
    ligand_seed_exhaustiveness: int = 8,
    ligand_seed_mc_steps: int = 30,
    ligand_seed_n_polish: int = 8,
    ligand_seed_thread_count: int = 4,
    chemistry_cleanup: bool = False,
    chemistry_cleanup_position_force_constant: float = 10.0,
    chemistry_cleanup_max_iters: int = 200,
    chemistry_cleanup_template_sdf: str | None = None,
) -> dict[str, Any]:
    """Flex-in-ILS: rotor-aware joint ligand/sidechain search and BFGS polish.

    The native Rust kernel in ``ils_search.rs`` runs deterministic walkers with
    backbone-dependent rotamer seeding from ``rotamer_library.rs``, combined
    ligand pose/torsion + discrete rotamer jump + continuous chi MC proposals,
    and joint BFGS over ligand 6-DOF/torsions + sidechain chi1..chi4 using the
    hybrid background scorer (flex sidechain atoms excluded from static grid)
    and exact f64 dynamic flex pair terms.  Default-off paths are untouched.
    """
    started = time.perf_counter()
    import betelgeuze_engine_v2_native as native
    from betelgeuze_engine_v2.docking.torsion_tree import (
        detect_nested_rotatable_bonds,
    )

    model = build_flex_sidechain_model(
        receptor,
        ligand,
        flex_residues,
        pocket_center,
        pocket_size,
        config=config,
        rotors=rotors,
    )
    layout = model["layout"]
    summary = model["summary"]
    flex_atom_indices = model["flex_atom_indices"]
    background_context = model["background_context"]
    evaluator = model["evaluator"]
    topology = detect_nested_rotatable_bonds(ligand)
    ref_np = np.ascontiguousarray(ligand.coordinates_np[0], dtype=np.float64)

    chi_moving: list[list[int]] = []
    chi_axis_b_local: list[int] = []
    chi_axis_b_fixed: list[list[float]] = []
    chi_axis_c_local: list[int] = []
    chi_axis_c_fixed: list[list[float]] = []
    chi_initial_deg: list[float] = []
    residue_specs: list[tuple[str, float, float, int, int]] = []
    global_to_flex = layout["global_to_flex"]
    fixed_coords = np.asarray(layout["fixed_receptor_coords"], dtype=np.float64)
    chi_offset = 0
    for residue_chi in layout["per_residue_chi"]:
        res_name = str(residue_chi["residue_name"])
        res_index = None
        key_parts = str(residue_chi["key"]).split(":")
        key_chain = key_parts[0] if len(key_parts) == 2 else ""
        key_seq = int(key_parts[1]) if len(key_parts) == 2 else None
        for residue in receptor.residues:
            chain_id = str(receptor.chains[int(residue.chain_index)].chain_id)
            if (
                str(residue.name).strip().upper() == res_name
                and (key_seq is None or int(residue.sequence_number) == key_seq)
                and (not key_chain or chain_id == key_chain)
            ):
                res_index = int(residue.index)
                break
        if res_index is None:
            res_index = 0
        phi, psi = _backbone_phi_psi_degrees(receptor, res_index)
        n_res_chi = len(residue_chi["chi"])
        residue_specs.append((res_name, phi, psi, chi_offset, n_res_chi))
        for chi in residue_chi["chi"]:
            chi_moving.append([int(v) for v in chi["moving_local_indices"]])
            b_local = chi.get("axis_b_local")
            c_local = chi.get("axis_c_local")
            if b_local is None:
                chi_axis_b_local.append(-1)
                chi_axis_b_fixed.append(
                    [float(v) for v in fixed_coords[int(chi["axis_b_global"])]]
                )
            else:
                chi_axis_b_local.append(int(b_local))
                chi_axis_b_fixed.append([0.0, 0.0, 0.0])
            if c_local is None:
                chi_axis_c_local.append(-1)
                chi_axis_c_fixed.append(
                    [float(v) for v in fixed_coords[int(chi["axis_c_global"])]]
                )
            else:
                chi_axis_c_local.append(int(c_local))
                chi_axis_c_fixed.append([0.0, 0.0, 0.0])
            chi_initial_deg.append(float(chi["initial_deg"]))
        chi_offset += n_res_chi
    if chi_offset != len(chi_initial_deg):
        raise _invalid("flex chi layout inconsistent")
    _ = global_to_flex
    seed_timing: dict[str, Any] = {"performed": False}
    seed_pose_source = seed_poses
    if not seed_pose_source and int(ligand_seed_exhaustiveness) > 0:
        seed_started = time.perf_counter()
        presearch = native.run_rust_ils_docking(
            background_context,
            ref_np,
            list(topology.heavy_mask),
            list(topology.bonds),
            list(topology.rotatable_bonds),
            master_seed=int(master_seed),
            exhaustiveness=int(ligand_seed_exhaustiveness),
            mc_steps=int(ligand_seed_mc_steps),
            n_polish=int(ligand_seed_n_polish),
            thread_count=max(1, min(7, int(ligand_seed_thread_count))),
            grid_precision="f32",
        )
        seed_pose_source = list(presearch.get("poses", []))
        seed_timing = {
            "performed": True,
            "wall_sec": float(time.perf_counter() - seed_started),
            "exhaustiveness": int(ligand_seed_exhaustiveness),
            "mc_steps": int(ligand_seed_mc_steps),
            "n_polish": int(ligand_seed_n_polish),
            "n_seed_poses": len(seed_pose_source),
            "presearch_ils_mc_bfgs_ms": presearch.get("ils_mc_bfgs_ms"),
            "presearch_exact_polish_ms": presearch.get("exact_polish_ms"),
            "presearch_total_mc_evals": presearch.get("total_mc_evals"),
        }
    seed_states = None
    if seed_pose_source:
        seed_states = []
        for pose in seed_pose_source:
            translation = [float(v) for v in pose.get("translation", [0.0, 0.0, 0.0])]
            quaternion = [float(v) for v in pose.get("quaternion", [1.0, 0.0, 0.0, 0.0])]
            torsions = [float(v) for v in pose.get("torsions", [])]
            if len(translation) == 3 and len(quaternion) == 4 and len(torsions) == len(topology.rotatable_bonds):
                seed_states.append((translation, quaternion, torsions))
    initial_flex = np.ascontiguousarray(model["layout"]["initial_flex_coords"], dtype=np.float64)
    box_center = [float(v) for v in pocket_center]
    box_half = [0.5 * float(v) for v in pocket_size]
    raw_poses = native.run_flex_ils_docking(
        background_context,
        ref_np,
        list(topology.heavy_mask),
        list(topology.bonds),
        list(topology.rotatable_bonds),
        evaluator,
        initial_flex,
        chi_moving,
        chi_axis_b_local,
        chi_axis_b_fixed,
        chi_axis_c_local,
        chi_axis_c_fixed,
        chi_initial_deg,
        residue_specs,
        box_center,
        box_half,
        n_walkers=int(n_walkers),
        mc_steps=int(mc_steps),
        mc_bfgs_iters=int(mc_bfgs_iters),
        n_polish=int(n_polish),
        rotamer_top_k=int(rotamer_top_k),
        master_seed=int(master_seed),
        cluster_rmsd=float(cluster_rmsd),
        thread_count=int(thread_count),
        seed_states=seed_states,
    )
    poses: list[dict[str, Any]] = []
    aggregate_bond = 0.0
    aggregate_angle = 0.0
    aggregate_chirality = 0.0
    final_flex_list: list[np.ndarray] = []
    for pose in raw_poses:
        coords_raw = np.asarray(pose["coordinates"], dtype=np.float64)
        flex_coords = np.asarray(pose["flex_coordinates"], dtype=np.float64)
        cleanup_meta: dict[str, Any] = {"applied": False}
        if chemistry_cleanup:
            # Choose among raw + restrained-MMFF candidates deterministically:
            # prefer candidates preserving protein clearance (>=0.78 vdw ratio)
            # and select lowest ligand internal force-field energy.
            full_for_clear = fixed_coords.copy()
            if flex_atom_indices:
                full_for_clear[np.asarray(flex_atom_indices, dtype=np.intp)] = flex_coords
            raw_energy = _mmff_energy_at_coords(
                coords_raw, ligand, template_sdf=chemistry_cleanup_template_sdf
            )
            candidates: list[tuple[float, int, np.ndarray, dict[str, Any]]] = []
            raw_clear = _ligand_protein_clearance(coords_raw, ligand, receptor, full_for_clear)
            candidates.append(
                (
                    float(raw_energy) if raw_energy is not None else 1.0e30,
                    0,
                    coords_raw,
                    {"applied": False, "internal_forcefield_energy": raw_energy,
                     "protein_clearance_vdw_ratio": raw_clear},
                )
            )
            base_k = max(1.0e-3, float(chemistry_cleanup_position_force_constant))
            for variant_idx, mult in enumerate((1.0, 2.0, 4.0, 8.0), start=1):
                k_val = base_k * mult
                cleaned, meta = _mmff_position_restrained_cleanup(
                    np.asarray(pose["coordinates"], dtype=np.float64),
                    ligand,
                    template_sdf=chemistry_cleanup_template_sdf,
                    position_force_constant=float(k_val),
                    max_iters=int(chemistry_cleanup_max_iters),
                )
                if cleaned is None:
                    continue
                clear = _ligand_protein_clearance(cleaned, ligand, receptor, full_for_clear)
                meta["protein_clearance_vdw_ratio"] = clear
                energy_val = meta.get("internal_forcefield_energy")
                candidates.append(
                    (
                        float(energy_val) if energy_val is not None else 1.0e30,
                        variant_idx,
                        cleaned,
                        meta,
                    )
                )
            clearance_floor = max(0.78, min(float(raw_clear) - 0.04, 0.90))
            safe = [
                c
                for c in candidates
                if c[3].get("protein_clearance_vdw_ratio", 0.0) >= clearance_floor
            ]
            pool = safe if safe else [candidates[0]]
            pool.sort(key=lambda item: (item[0], item[1]))
            _energy, _vidx, chosen_coords, cleanup_meta = pool[0]
            if not np.array_equal(chosen_coords, coords_raw):
                coords_raw = chosen_coords
                pose["coordinates"] = coords_raw
                bg_val, _bg_grad = background_context.score_and_grad(
                    np.ascontiguousarray(coords_raw, dtype=np.float64), False
                )
                flex_e_new = float(
                    evaluator.eval(
                        np.ascontiguousarray(coords_raw, dtype=np.float64),
                        np.ascontiguousarray(flex_coords, dtype=np.float64),
                    )[0]
                )
                total_new = float(bg_val) + flex_e_new
                pose["background_score"] = float(bg_val)
                pose["flex_energy"] = flex_e_new
                pose["total_score"] = total_new
                terms_new = dict(pose.get("score_terms", {}) or {})
                terms_new["total_score"] = total_new
                terms_new["flex"] = flex_e_new
                pose["score_terms"] = terms_new
        pose["chemistry_cleanup"] = cleanup_meta
        full_coords = fixed_coords.copy()
        if flex_atom_indices:
            full_coords[np.asarray(flex_atom_indices, dtype=np.intp)] = flex_coords
        pdict = dict(pose)
        pdict["coordinates"] = np.asarray(coords_raw, dtype=np.float64)
        pdict["flex_coordinates"] = flex_coords
        pdict["refined_receptor_coordinates"] = full_coords
        final_chi = [float(v) for v in pose.get("chi_deg", [])]
        pdict["chi_deg"] = final_chi
        pdict["chi_delta_deg"] = [
            float(((f - i + 180.0) % 360.0) - 180.0)
            for f, i in zip(final_chi, chi_initial_deg)
        ]
        poses.append(pdict)
        final_flex_list.append(flex_coords)
    if poses:
        geometries = _geometry_deviation_metrics_batch(
            receptor,
            summary,
            flex_atom_indices,
            initial_flex,
            np.asarray(final_flex_list, dtype=np.float64),
        )
        for pdict, geometry in zip(poses, geometries, strict=True):
            pdict["geometry_validation"] = geometry
            aggregate_bond = max(
                aggregate_bond,
                geometry["max_bond_length_deviation_angstrom"],
            )
            aggregate_angle = max(
                aggregate_angle,
                geometry["max_bond_angle_deviation_degrees"],
            )
            aggregate_chirality = max(
                aggregate_chirality,
                geometry["max_chirality_signed_volume_deviation_angstrom3"],
            )
    poses.sort(key=lambda item: (float(item["total_score"]), int(item.get("index", 0))))
    elapsed = time.perf_counter() - started
    lib_info = native.flex_rotamer_library_info()
    return {
        "schema_id": FLEX_ILS_SCHEMA_ID,
        "flex_residues": summary,
        "poses": poses,
        "geometry_validation": {
            "max_bond_length_deviation_angstrom": float(aggregate_bond),
            "max_bond_angle_deviation_degrees": float(aggregate_angle),
            "max_chirality_signed_volume_deviation_angstrom3": float(aggregate_chirality),
        },
        "initial_chi_deg": [float(v) for v in chi_initial_deg],
        "rotamer_library": {str(k): lib_info[k] for k in lib_info},
        "timings_sec": {
            "total": float(elapsed),
            "per_pose": float(elapsed / len(poses)) if poses else 0.0,
            "ligand_seed_presearch": seed_timing,
        },
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }


def flex_rotamer_library_info() -> dict[str, Any]:
    """Return native compact rotamer table provenance/hash metadata."""
    import betelgeuze_engine_v2_native as native

    info = native.flex_rotamer_library_info()
    return {str(k): info[k] for k in info}

def str_list(values: Sequence[str]) -> list[str]:
    return [str(value) for value in values]


__all__ = [
    "BACKBONE_ATOM_NAMES",
    "CHI_DEFINITIONS",
    "FAIL_CLOSED_RESIDUE_NAMES",
    "FLEX_SIDECHAINS_SCHEMA_ID",
    "MAX_FLEX_RESIDUES",
    "SUPPORTED_RESIDUE_NAMES",
    "build_flex_sidechain_model",
    "flex_residue_summary",
    "flex_rotamer_batch_clash_energy",
    "flex_ils_dock",
    "flex_rotamer_library_info",
    "joint_refine_poses",
    "normalize_flex_residue_tokens",
    "validate_flex_residues",
]
