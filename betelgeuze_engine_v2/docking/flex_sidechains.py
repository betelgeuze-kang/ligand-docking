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
import math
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
        geometry = _geometry_deviation_metrics(
            receptor,
            summary,
            flex_atom_indices,
            initial_flex_coords,
            current_flex,
        )
        aggregate_bond = max(
            aggregate_bond, geometry["max_bond_length_deviation_angstrom"]
        )
        aggregate_angle = max(
            aggregate_angle, geometry["max_bond_angle_deviation_degrees"]
        )
        aggregate_chirality = max(
            aggregate_chirality,
            geometry["max_chirality_signed_volume_deviation_angstrom3"],
        )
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
        refined["geometry_validation"] = geometry
        refined_poses.append(refined)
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
    "joint_refine_poses",
    "normalize_flex_residue_tokens",
    "validate_flex_residues",
]
