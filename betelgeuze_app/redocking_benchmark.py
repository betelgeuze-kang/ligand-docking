"""Redocking benchmark harness for the commercial docking pipeline.

This module is a thin benchmark harness around ``run_docking_pipeline``.  It
extracts receptors and crystal ligands from real ``*_complex.pdb`` cases,
computes a ligand-derived pocket box, generates a deterministically perturbed
input ligand (anti-leakage), runs the docking pipeline, and reports honest
in-place heavy-atom RMSDs, pose validity, interaction counts, and failures.

No scientific validity or production-readiness claim is made:
``claim_safe`` and ``scientific_validity_green`` are always ``False``.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import inspect
import json
import math
from pathlib import Path
import pickle
import random
import statistics
import time
from typing import Any, Callable, Mapping, Sequence

from .contracts import FacadeError

INITIAL_RMSD_MIN_ANGSTROM = 2.0
POCKET_PADDING_ANGSTROM = 10.0
MIN_POCKET_SIZE_ANGSTROM = 14.0
WATER_RESNAMES = frozenset({"HOH", "WAT", "DOD"})
METRIC_DEFINITION = (
    "heavy-atom in-place RMSD in angstroms (no superposition/alignment): "
    "sqrt(mean_i ||pose_i - crystal_i||^2) over ligand atoms with element != H"
)
SYMMETRY_METRIC_DEFINITION = (
    "minimum heavy-atom in-place RMSD over element- and connectivity-preserving "
    "heavy-atom graph automorphisms (no superposition/alignment); identity is "
    "always included, so symmetry RMSD <= strict RMSD; bond orders are ignored"
)
_CRYSTALLIZATION_ADDITIVES = frozenset(
    """
    BOG NAG GOL SO4 ACT IMD TRS DMS EDO PEG PG4 MPD PO4 CL NA K MG CA ZN
    FMT CIT TAR MES HEP EPE BME DTT ACE NH4 BR IOD LI CS RB SR BA MN FE CO
    NI CU CD HG PB AU AG PT AL SI PGE P6G 1PE 2PE PEO PE4 PE5 PE6 PE7 PE8
    EOH MOH IPA ACN DMSO DMF SUL SCN NO3 AZI TLA MLI FLC UNX UNL HED
    """.split()
)
_COMPANION_SDF_TOLERANCE_ANGSTROM = 0.5
_MAX_SYMMETRY_SEARCH_STATES = 200_000
_MAX_INITIAL_TORSION_ROTORS = 64

_KNOWN_ELEMENTS = frozenset(
    """
    H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni
    Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe
    Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg
    Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg
    Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og
    """.split()
)
_TWO_LETTER_ELEMENTS = frozenset(symbol for symbol in _KNOWN_ELEMENTS if len(symbol) == 2)
_COVALENT_RADII = {
    "H": 0.31,
    "B": 0.84,
    "C": 0.76,
    "N": 0.71,
    "O": 0.66,
    "F": 0.57,
    "Si": 1.11,
    "P": 1.07,
    "S": 1.05,
    "Cl": 1.02,
    "Se": 1.20,
    "Br": 1.20,
    "I": 1.39,
    "Na": 1.66,
    "Mg": 1.41,
    "Al": 1.21,
    "K": 2.03,
    "Ca": 1.76,
    "Mn": 1.39,
    "Fe": 1.32,
    "Co": 1.26,
    "Ni": 1.24,
    "Cu": 1.32,
    "Zn": 1.22,
    "As": 1.19,
    "Ag": 1.45,
    "Cd": 1.44,
    "Sn": 1.39,
    "Hg": 1.32,
    "Pb": 1.46,
}


@dataclass(frozen=True)
class _PdbAtom:
    record: str
    source_serial: int | None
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
    line_index: int


@dataclass(frozen=True)
class _Ligand:
    resname: str
    chain: str
    resseq: int
    icode: str
    atoms: tuple[_PdbAtom, ...]
    heavy_indices: tuple[int, ...]
    bonds: frozenset[tuple[int, int]]
    bond_source: str
    selection_method: str


@dataclass(frozen=True)
class _InitialTorsionRotor:
    axis_atom_a: int
    axis_atom_b: int
    moving_atoms: tuple[int, ...]


def _canonical_element(symbol: str) -> str:
    text = str(symbol or "").strip()
    if not text:
        return ""
    return text[0].upper() + (text[1:].lower() if len(text) > 1 else "")


def _infer_element(record: str, name_field: str, explicit: str) -> str:
    raw = str(explicit or "").strip()
    if raw:
        if raw.upper() == "D":
            return "H"
        canonical = _canonical_element(raw)
        if canonical in _KNOWN_ELEMENTS:
            return canonical
    field = str(name_field or "").ljust(4)[:4]
    stripped = field.strip()
    if not stripped:
        raise ValueError("cannot infer element for atom with empty atom name")
    if stripped[0].isdigit():
        return "H"
    letters = "".join(char for char in stripped if char.isalpha())
    if not letters:
        raise ValueError(f"cannot infer element from atom name {stripped!r}")
    if record == "HETATM" and len(letters) >= 2:
        two_letter = _canonical_element(letters[:2])
        if two_letter in _TWO_LETTER_ELEMENTS and (
            field[0] != " " or (len(stripped) <= 2 and stripped.isupper())
        ):
            return two_letter
    element = _canonical_element(letters[0])
    if element not in _KNOWN_ELEMENTS:
        raise ValueError(f"unsupported element inferred from atom name {stripped!r}")
    return element


def _parse_complex_pdb(
    path: Path,
) -> tuple[list[_PdbAtom], list[_PdbAtom], list[str]]:
    try:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ValueError(f"unable to read complex PDB {path}: {exc}") from exc
    atom_atoms: list[_PdbAtom] = []
    het_atoms: list[_PdbAtom] = []
    conect_lines: list[str] = []
    model_seen = False
    for line_index, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.rstrip("\r\n")
        record = line[:6].strip().upper()
        if record == "MODEL":
            if model_seen:
                break
            model_seen = True
            continue
        if record in {"ATOM", "HETATM"}:
            if len(line) < 54:
                raise ValueError(
                    f"{path}:{line_index}: truncated {record} record "
                    f"(len={len(line)})"
                )
            padded = line.ljust(80)
            try:
                serial_text = padded[6:11].strip()
                source_serial = int(serial_text) if serial_text else None
                resseq = int(padded[22:26].strip())
                x = float(padded[30:38])
                y = float(padded[38:46])
                z = float(padded[46:54])
            except ValueError as exc:
                raise ValueError(
                    f"{path}:{line_index}: malformed {record} serial/residue/coordinates"
                ) from exc
            if not all(math.isfinite(value) for value in (x, y, z)):
                raise ValueError(f"{path}:{line_index}: non-finite coordinates")
            name_field = padded[12:16]
            name = name_field.strip()
            resname = padded[17:20].strip().upper()
            if not name or not resname:
                raise ValueError(
                    f"{path}:{line_index}: missing atom or residue name"
                )
            occupancy = _parse_optional_float(padded[54:60], 1.0)
            bfactor = _parse_optional_float(padded[60:66], 0.0)
            element = _infer_element(record, name_field, padded[76:78])
            atom = _PdbAtom(
                record=record,
                source_serial=source_serial,
                name=name,
                altloc=padded[16:17].strip(),
                resname=resname,
                chain=padded[21:22].strip(),
                resseq=resseq,
                icode=padded[26:27].strip(),
                x=x,
                y=y,
                z=z,
                occupancy=occupancy,
                bfactor=bfactor,
                element=element,
                line_index=line_index,
            )
            if record == "ATOM":
                atom_atoms.append(atom)
            else:
                het_atoms.append(atom)
        elif record == "CONECT":
            conect_lines.append(line)
    return atom_atoms, het_atoms, conect_lines


def _parse_optional_float(text: str, default: float) -> float:
    stripped = str(text or "").strip()
    if not stripped:
        return default
    try:
        value = float(stripped)
    except ValueError:
        return default
    return value if math.isfinite(value) else default


def _select_altloc(atoms: Sequence[_PdbAtom]) -> list[_PdbAtom]:
    grouped: dict[tuple[Any, ...], list[_PdbAtom]] = {}
    order: list[tuple[Any, ...]] = []
    for atom in atoms:
        key = (
            atom.chain,
            atom.resseq,
            atom.icode,
            atom.resname,
            atom.name,
        )
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(atom)

    def _rank(atom: _PdbAtom) -> tuple[int, str, int]:
        if atom.altloc == "":
            return (0, "", atom.line_index)
        if atom.altloc.upper() == "A":
            return (1, atom.altloc, atom.line_index)
        return (2, atom.altloc, atom.line_index)

    selected = [min(grouped[key], key=_rank) for key in order]
    selected.sort(key=lambda atom: atom.line_index)
    return selected


def _is_connected(atom_count: int, bonds: frozenset[tuple[int, int]]) -> bool:
    if atom_count <= 1:
        return True
    adjacency: list[set[int]] = [set() for _ in range(atom_count)]
    for i, j in bonds:
        if 0 <= i < atom_count and 0 <= j < atom_count and i != j:
            adjacency[i].add(j)
            adjacency[j].add(i)
    seen = {0}
    stack = [0]
    while stack:
        node = stack.pop()
        for neighbor in adjacency[node]:
            if neighbor not in seen:
                seen.add(neighbor)
                stack.append(neighbor)
    return len(seen) == atom_count


def _infer_bonds(atoms: Sequence[_PdbAtom]) -> frozenset[tuple[int, int]]:
    count = len(atoms)
    bonds: set[tuple[int, int]] = set()
    for i in range(count):
        radius_i = _COVALENT_RADII.get(atoms[i].element, 1.50)
        for j in range(i + 1, count):
            radius_j = _COVALENT_RADII.get(atoms[j].element, 1.50)
            distance = math.dist(
                (atoms[i].x, atoms[i].y, atoms[i].z),
                (atoms[j].x, atoms[j].y, atoms[j].z),
            )
            if 0.40 < distance <= radius_i + radius_j + 0.45:
                bonds.add((i, j))
    # Guarantee a connected graph by bridging the nearest atom pair between
    # disconnected components.  This keeps Engine v2's scorer/torsion view
    # connected even for malformed or multi-fragment ligand records.
    components = _bond_components(count, frozenset(bonds))
    while len(components) > 1:
        best_pair: tuple[int, int] | None = None
        best_distance = math.inf
        for first_index, first in enumerate(components):
            for second in components[first_index + 1 :]:
                for i in first:
                    for j in second:
                        a, b = (i, j) if i < j else (j, i)
                        distance = math.dist(
                            (atoms[a].x, atoms[a].y, atoms[a].z),
                            (atoms[b].x, atoms[b].y, atoms[b].z),
                        )
                        if distance < best_distance or (
                            distance == best_distance
                            and (best_pair is None or (a, b) < best_pair)
                        ):
                            best_distance = distance
                            best_pair = (a, b)
        if best_pair is None:
            break
        bonds.add(best_pair)
        components = _bond_components(count, frozenset(bonds))
    return frozenset(bonds)


def _bond_components(
    atom_count: int, bonds: frozenset[tuple[int, int]]
) -> list[list[int]]:
    adjacency: list[set[int]] = [set() for _ in range(atom_count)]
    for i, j in bonds:
        adjacency[i].add(j)
        adjacency[j].add(i)
    seen: set[int] = set()
    components: list[list[int]] = []
    for start in range(atom_count):
        if start in seen:
            continue
        component: list[int] = []
        stack = [start]
        seen.add(start)
        while stack:
            node = stack.pop()
            component.append(node)
            for neighbor in adjacency[node]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    stack.append(neighbor)
        components.append(sorted(component))
    return components


def _find_companion_ligand_path(
    complex_path: Path, case_id: str
) -> Path | None:
    base = complex_path.name
    if base.endswith("_complex.pdb"):
        base = base[: -len("_complex.pdb")]
    else:
        base = complex_path.stem
    names = [f"{base}_ligand"]
    if case_id != base:
        names.append(f"{case_id}_ligand")
    roots = [
        complex_path.parent.parent / "data_5_sdf",
        complex_path.parent / "data_5_sdf",
    ]
    for root in roots:
        for name in names:
            candidate = root / name
            if candidate.is_file():
                return candidate
    return None


def _load_companion_ligand_heavy_coordinates(
    ligand_path: Path | None,
) -> list[tuple[str, float, float, float]] | None:
    """Load the first RDKit Mol from a companion CASF ligand pickle, if usable."""
    if ligand_path is None:
        return None
    try:
        payload = pickle.loads(ligand_path.read_bytes())
        from rdkit import Chem  # optional dependency

        mol = payload[0] if isinstance(payload, tuple) and payload else payload
        if not isinstance(mol, Chem.Mol) or mol.GetNumConformers() < 1:
            return None
        conformer = mol.GetConformer()
        coordinates: list[tuple[str, float, float, float]] = []
        for atom in mol.GetAtoms():
            if atom.GetAtomicNum() == 1:
                continue
            position = conformer.GetAtomPosition(atom.GetIdx())
            coordinates.append(
                (
                    _canonical_element(atom.GetSymbol()),
                    float(position.x),
                    float(position.y),
                    float(position.z),
                )
            )
        return coordinates or None
    except Exception:
        # Companion SDF is an optional accuracy aid; failure falls back safely.
        return None


def _candidate_sort_key(
    item: tuple[tuple[Any, ...], list[_PdbAtom], int],
) -> tuple[Any, ...]:
    return (
        -item[2],
        str(item[0][1]),
        int(item[0][2]),
        str(item[0][3]),
        str(item[0][0]),
    )


def _select_ligand(
    het_atoms: Sequence[_PdbAtom],
    conect_lines: Sequence[str],
    *,
    companion_ligand_path: Path | None = None,
) -> _Ligand:
    resolved = _select_altloc(het_atoms)
    grouped: dict[tuple[Any, ...], list[_PdbAtom]] = {}
    for atom in resolved:
        key = (atom.resname, atom.chain, atom.resseq, atom.icode)
        grouped.setdefault(key, []).append(atom)
    candidates: list[tuple[tuple[Any, ...], list[_PdbAtom], int]] = []
    for key, group in grouped.items():
        resname, _chain, _resseq, _icode = key
        if resname in WATER_RESNAMES:
            continue
        heavy_count = sum(1 for atom in group if atom.element.upper() != "H")
        if heavy_count <= 1:
            continue
        candidates.append((key, group, heavy_count))
    if not candidates:
        raise ValueError(
            "no candidate organic ligand HETATM residue found "
            "(excluded water and groups with <= 1 heavy atom)"
        )
    candidates.sort(key=_candidate_sort_key)

    selection_method = "largest_non_additive_hetatm_group"
    reference = _load_companion_ligand_heavy_coordinates(companion_ligand_path)
    matched: list[tuple[tuple[Any, ...], list[_PdbAtom], int]] = []
    if reference is not None:
        reference_elements = sorted(element for element, *_ in reference)
        for item in candidates:
            key, group, heavy_count = item
            if heavy_count != len(reference):
                continue
            heavy_group = [
                atom for atom in group if atom.element.upper() != "H"
            ]
            if sorted(atom.element for atom in heavy_group) != reference_elements:
                continue
            if all(
                min(
                    math.dist(
                        (atom.x, atom.y, atom.z),
                        (ref_x, ref_y, ref_z),
                    )
                    for _element, ref_x, ref_y, ref_z in reference
                )
                <= _COMPANION_SDF_TOLERANCE_ANGSTROM
                for atom in heavy_group
            ):
                matched.append(item)
    if matched:
        matched.sort(key=_candidate_sort_key)
        candidates = matched
        selection_method = "companion_sdf_coordinate_match"
    else:
        non_additives = [
            item for item in candidates if str(item[0][0]) not in _CRYSTALLIZATION_ADDITIVES
        ]
        if non_additives:
            candidates = non_additives
        else:
            selection_method = "fallback_largest_hetatm_group"
    key, chosen_atoms, _heavy_count = candidates[0]
    atoms = tuple(sorted(chosen_atoms, key=lambda atom: atom.line_index))
    heavy_indices = tuple(
        index for index, atom in enumerate(atoms) if atom.element.upper() != "H"
    )

    serial_map: dict[int, int] = {}
    source_serials = [atom.source_serial for atom in atoms]
    if all(serial is not None for serial in source_serials) and len(
        set(source_serials)
    ) == len(source_serials):
        serial_map = {
            int(serial): index  # type: ignore[arg-type]
            for index, serial in enumerate(source_serials)
        }
    pairs: set[tuple[int, int]] = set()
    if serial_map:
        for line in conect_lines:
            fields = line[6:].split()
            if not fields:
                continue
            try:
                values = [int(field) for field in fields]
            except ValueError:
                continue
            if not values:
                continue
            center = values[0]
            if center not in serial_map:
                continue
            for target in values[1:]:
                if target in serial_map and target != center:
                    i, j = serial_map[center], serial_map[target]
                    if i > j:
                        i, j = j, i
                    pairs.add((i, j))
    if pairs and _is_connected(len(atoms), frozenset(pairs)):
        bonds = frozenset(pairs)
        bond_source = "pdb_conect"
    else:
        bonds = _infer_bonds(atoms)
        bond_source = "inferred_distance"
    return _Ligand(
        resname=str(key[0]),
        chain=str(key[1]),
        resseq=int(key[2]),
        icode=str(key[3]),
        atoms=atoms,
        heavy_indices=heavy_indices,
        bonds=bonds,
        bond_source=bond_source,
        selection_method=selection_method,
    )


def _format_atom_line(
    *,
    record: str,
    serial: int,
    atom_name: str,
    resname: str,
    chain: str,
    resseq: int,
    icode: str,
    coordinates: tuple[float, float, float],
    occupancy: float,
    bfactor: float,
    element: str,
) -> str:
    name = str(atom_name).strip()
    if len(name) >= 4:
        name_field = name[:4]
    else:
        name_field = f" {name:<3}"
    x, y, z = (float(value) for value in coordinates)
    occ = max(-999.99, min(999.99, float(occupancy)))
    bfac = max(-999.99, min(999.99, float(bfactor)))
    chain_field = chain[:1] if chain else " "
    icode_field = icode[:1] if icode else " "
    return (
        f"{record:<6}{int(serial):>5} {name_field}{' '}"
        f"{str(resname)[:3]:>3} {chain_field}"
        f"{int(resseq):>4}{icode_field}   "
        f"{x:8.3f}{y:8.3f}{z:8.3f}{occ:6.2f}{bfac:6.2f}"
        f"          {_canonical_element(element):>2}  "
    )


def _write_receptor(path: Path, atoms: Sequence[_PdbAtom]) -> None:
    lines: list[str] = []
    for serial, atom in enumerate(atoms, start=1):
        lines.append(
            _format_atom_line(
                record="ATOM",
                serial=serial,
                atom_name=atom.name,
                resname=atom.resname,
                chain=atom.chain,
                resseq=atom.resseq,
                icode=atom.icode,
                coordinates=(atom.x, atom.y, atom.z),
                occupancy=atom.occupancy,
                bfactor=atom.bfactor,
                element=atom.element,
            )
        )
    lines.extend(["TER", "END"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _conect_lines(atom_count: int, bonds: frozenset[tuple[int, int]]) -> list[str]:
    neighbors: dict[int, list[int]] = {index: [] for index in range(atom_count)}
    for i, j in bonds:
        neighbors[i].append(j + 1)
        neighbors[j].append(i + 1)
    lines: list[str] = []
    for index in range(atom_count):
        targets = sorted(neighbors[index])
        for start in range(0, len(targets), 4):
            chunk = targets[start : start + 4]
            lines.append(
                f"CONECT{index + 1:>5}" + "".join(f"{target:>5}" for target in chunk)
            )
    return lines


def _write_ligand_pdb(
    path: Path,
    ligand: _Ligand,
    coordinates: Sequence[tuple[float, float, float]],
) -> None:
    if len(coordinates) != len(ligand.atoms):
        raise ValueError(
            f"ligand coordinate count mismatch: {len(coordinates)} != {len(ligand.atoms)}"
        )
    resseq = ligand.resseq if 1 <= ligand.resseq <= 9999 else 1
    lines: list[str] = []
    for serial, (atom, xyz) in enumerate(zip(ligand.atoms, coordinates), start=1):
        lines.append(
            _format_atom_line(
                record="HETATM",
                serial=serial,
                atom_name=atom.name,
                resname=ligand.resname,
                chain="L",
                resseq=resseq,
                icode=ligand.icode,
                coordinates=xyz,
                occupancy=atom.occupancy,
                bfactor=atom.bfactor,
                element=atom.element,
            )
        )
    lines.append("TER")
    lines.extend(_conect_lines(len(ligand.atoms), ligand.bonds))
    lines.append("END")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _pocket_from_ligand(ligand: _Ligand) -> dict[str, Any]:
    heavy_coordinates = [
        (ligand.atoms[index].x, ligand.atoms[index].y, ligand.atoms[index].z)
        for index in ligand.heavy_indices
    ]
    if not heavy_coordinates:
        raise ValueError("selected ligand has no heavy atoms")
    minima = [min(xyz[axis] for xyz in heavy_coordinates) for axis in range(3)]
    maxima = [max(xyz[axis] for xyz in heavy_coordinates) for axis in range(3)]
    extent = [maxima[axis] - minima[axis] for axis in range(3)]
    center = [0.5 * (minima[axis] + maxima[axis]) for axis in range(3)]
    size = [
        max(extent[axis] + POCKET_PADDING_ANGSTROM, MIN_POCKET_SIZE_ANGSTROM)
        for axis in range(3)
    ]
    return {
        "center": center,
        "size": size,
        "extent": extent,
        "padding_angstrom": POCKET_PADDING_ANGSTROM,
        "min_size_angstrom": MIN_POCKET_SIZE_ANGSTROM,
        "box_low": [center[axis] - 0.5 * size[axis] for axis in range(3)],
        "box_high": [center[axis] + 0.5 * size[axis] for axis in range(3)],
        "source": "crystal_ligand_heavy_atom_bbox_center_plus_padding",
    }


def _case_rng(seed: int, case_id: str) -> random.Random:
    digest = hashlib.sha256(f"{int(seed)}:{case_id}".encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:16], "big"))


def _random_rotation(rng: random.Random) -> tuple[tuple[float, float, float], ...]:
    # Uniform random rotation from a unit quaternion (Shoemake).
    u1, u2, u3 = rng.random(), rng.random(), rng.random()
    sqrt_u1 = math.sqrt(max(0.0, 1.0 - u1))
    sqrt_u2 = math.sqrt(max(0.0, u1))
    qx = sqrt_u1 * math.sin(2.0 * math.pi * u2)
    qy = sqrt_u1 * math.cos(2.0 * math.pi * u2)
    qz = sqrt_u2 * math.sin(2.0 * math.pi * u3)
    qw = sqrt_u2 * math.cos(2.0 * math.pi * u3)
    return (
        (
            1.0 - 2.0 * (qy * qy + qz * qz),
            2.0 * (qx * qy - qz * qw),
            2.0 * (qx * qz + qy * qw),
        ),
        (
            2.0 * (qx * qy + qz * qw),
            1.0 - 2.0 * (qx * qx + qz * qz),
            2.0 * (qy * qz - qx * qw),
        ),
        (
            2.0 * (qx * qz - qy * qw),
            2.0 * (qy * qz + qx * qw),
            1.0 - 2.0 * (qx * qx + qy * qy),
        ),
    )


def _random_unit_vector(rng: random.Random) -> tuple[float, float, float]:
    x, y, z = rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0)
    norm = math.sqrt(x * x + y * y + z * z)
    if norm < 1e-12:
        return (1.0, 0.0, 0.0)
    return (x / norm, y / norm, z / norm)


def _rotate(
    rotation: tuple[tuple[float, float, float], ...],
    vector: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        rotation[0][0] * vector[0]
        + rotation[0][1] * vector[1]
        + rotation[0][2] * vector[2],
        rotation[1][0] * vector[0]
        + rotation[1][1] * vector[1]
        + rotation[1][2] * vector[2],
        rotation[2][0] * vector[0]
        + rotation[2][1] * vector[1]
        + rotation[2][2] * vector[2],
    )


class _SymmetryMatcher:
    """Pure-Python heavy-atom graph automorphism matcher (no alignment)."""

    def __init__(
        self,
        elements: Sequence[str],
        bonds: Sequence[tuple[int, int]],
    ) -> None:
        self.elements = tuple(_canonical_element(element) for element in elements)
        self.atom_count = len(self.elements)
        if self.atom_count == 0:
            raise ValueError("symmetry matcher requires at least one heavy atom")
        adjacency: list[set[int]] = [set() for _ in range(self.atom_count)]
        for i, j in bonds:
            if not (0 <= i < self.atom_count and 0 <= j < self.atom_count) or i == j:
                continue
            adjacency[i].add(j)
            adjacency[j].add(i)
        self.adjacency = tuple(frozenset(row) for row in adjacency)
        # Weisfeiler-Lehman color refinement gives invariant candidate classes.
        colors: list[Any] = list(self.elements)
        for _ in range(self.atom_count):
            signatures = [
                (
                    colors[index],
                    tuple(sorted(colors[neighbor] for neighbor in adjacency[index])),
                )
                for index in range(self.atom_count)
            ]
            rank = {
                signature: position
                for position, signature in enumerate(sorted(set(signatures)))
            }
            refined = [rank[signature] for signature in signatures]
            if refined == colors:
                break
            colors = refined
        classes: dict[Any, list[int]] = {}
        for index, color in enumerate(colors):
            classes.setdefault(color, []).append(index)
        self.candidate_classes = tuple(
            tuple(classes[colors[index]]) for index in range(self.atom_count)
        )
        self.order = tuple(
            sorted(
                range(self.atom_count),
                key=lambda index: (
                    len(self.candidate_classes[index]),
                    -len(adjacency[index]),
                    self.elements[index],
                    index,
                ),
            )
        )
        self.trivial = all(
            len(self.candidate_classes[index]) == 1
            for index in range(self.atom_count)
        )

    def rmsd(
        self,
        coordinates: Sequence[Sequence[float]],
        reference: Sequence[Sequence[float]],
    ) -> float:
        count = self.atom_count
        if len(coordinates) != count or len(reference) != count:
            raise ValueError(
                f"symmetry RMSD atom count mismatch: {len(coordinates)} vs "
                f"{len(reference)} (expected {count})"
            )
        best = 0.0
        for pose_xyz, reference_xyz in zip(coordinates, reference):
            best += sum(
                (float(pose_xyz[axis]) - float(reference_xyz[axis])) ** 2
                for axis in range(3)
            )
        if self.trivial or best == 0.0:
            return math.sqrt(best / count)
        mapping = [-1] * count
        used = [False] * count
        states = 0
        stopped = False

        def _search(depth: int, partial: float) -> None:
            nonlocal best, states, stopped
            if stopped or partial >= best:
                return
            if depth == count:
                best = partial
                return
            node = self.order[depth]
            pose_xyz = coordinates[node]
            for target in self.candidate_classes[node]:
                if stopped or states >= _MAX_SYMMETRY_SEARCH_STATES:
                    stopped = True
                    return
                if used[target]:
                    continue
                states += 1
                consistent = True
                for neighbor in self.adjacency[node]:
                    mapped_neighbor = mapping[neighbor]
                    if mapped_neighbor != -1 and mapped_neighbor not in self.adjacency[target]:
                        consistent = False
                        break
                if not consistent:
                    continue
                reference_xyz = reference[target]
                squared = sum(
                    (float(pose_xyz[axis]) - float(reference_xyz[axis])) ** 2
                    for axis in range(3)
                )
                next_partial = partial + squared
                if next_partial >= best:
                    continue
                mapping[node] = target
                used[target] = True
                _search(depth + 1, next_partial)
                used[target] = False
                mapping[node] = -1
                if stopped:
                    return

        _search(0, 0.0)
        return math.sqrt(best / count)


def _symmetry_matcher_for_ligand(ligand: _Ligand) -> _SymmetryMatcher:
    local_index = {
        global_index: local
        for local, global_index in enumerate(ligand.heavy_indices)
    }
    elements = [
        _canonical_element(ligand.atoms[index].element)
        for index in ligand.heavy_indices
    ]
    heavy_bonds = [
        (local_index[i], local_index[j])
        for i, j in ligand.bonds
        if i in local_index and j in local_index
    ]
    return _SymmetryMatcher(elements, heavy_bonds)


def _heavy_rmsd_inplace(
    coordinates: Sequence[Sequence[float]],
    reference: Sequence[Sequence[float]],
) -> float:
    if len(coordinates) != len(reference) or not reference:
        raise ValueError(
            f"RMSD atom count mismatch or empty: {len(coordinates)} vs {len(reference)}"
        )
    squared_sum = 0.0
    for pose_xyz, reference_xyz in zip(coordinates, reference):
        squared_sum += sum(
            (float(pose_xyz[axis]) - float(reference_xyz[axis])) ** 2
            for axis in range(3)
        )
    return math.sqrt(squared_sum / len(reference))


def _inside_box(
    coordinates: Sequence[Sequence[float]],
    center: Sequence[float],
    size: Sequence[float],
    epsilon: float = 1e-9,
) -> bool:
    for xyz in coordinates:
        for axis in range(3):
            low = center[axis] - 0.5 * size[axis] - epsilon
            high = center[axis] + 0.5 * size[axis] + epsilon
            if not (low <= float(xyz[axis]) <= high):
                return False
    return True


def _rotor_path_exists_without_edge(
    adjacency: Sequence[set[int]], first: int, second: int
) -> bool:
    if first == second:
        return True
    visited = {first}
    stack = [first]
    while stack:
        node = stack.pop()
        for neighbor in adjacency[node]:
            if (node == first and neighbor == second) or (
                node == second and neighbor == first
            ):
                continue
            if neighbor == second:
                return True
            if neighbor not in visited:
                visited.add(neighbor)
                stack.append(neighbor)
    return False


def _rotor_component_without_edge(
    adjacency: Sequence[set[int]], start: int, first: int, second: int
) -> frozenset[int]:
    visited = {start}
    stack = [start]
    while stack:
        node = stack.pop()
        for neighbor in adjacency[node]:
            if (node == first and neighbor == second) or (
                node == second and neighbor == first
            ):
                continue
            if neighbor not in visited:
                visited.add(neighbor)
                stack.append(neighbor)
    return frozenset(visited)


def _detect_initial_torsion_rotors(
    ligand: _Ligand,
) -> tuple[_InitialTorsionRotor, ...]:
    """Locally detect P0-compatible acyclic heavy-atom rotatable bonds."""
    atom_count = len(ligand.atoms)
    adjacency: list[set[int]] = [set() for _ in range(atom_count)]
    for first, second in ligand.bonds:
        if 0 <= first < atom_count and 0 <= second < atom_count and first != second:
            adjacency[first].add(second)
            adjacency[second].add(first)
    is_heavy = [atom.element.upper() != "H" for atom in ligand.atoms]
    heavy_degree = [
        sum(1 for neighbor in adjacency[index] if is_heavy[neighbor])
        for index in range(atom_count)
    ]
    normalized_bonds = sorted(
        {
            (min(first, second), max(first, second))
            for first, second in ligand.bonds
            if first != second
        }
    )
    candidates: list[_InitialTorsionRotor] = []
    for first, second in normalized_bonds:
        if not (is_heavy[first] and is_heavy[second]):
            continue
        if heavy_degree[first] < 2 or heavy_degree[second] < 2:
            continue
        if _rotor_path_exists_without_edge(adjacency, first, second):
            continue
        first_side = _rotor_component_without_edge(adjacency, first, first, second)
        second_side = _rotor_component_without_edge(adjacency, second, first, second)
        if len(first_side) < len(second_side):
            moving_side, pivot, other = first_side, first, second
        elif len(second_side) < len(first_side):
            moving_side, pivot, other = second_side, second, first
        elif tuple(sorted(first_side)) <= tuple(sorted(second_side)):
            moving_side, pivot, other = first_side, first, second
        else:
            moving_side, pivot, other = second_side, second, first
        moving_atoms = tuple(
            sorted(index for index in moving_side if index != pivot)
        )
        if not moving_atoms:
            continue
        if pivot in moving_atoms or other in moving_atoms:
            continue
        candidates.append(
            _InitialTorsionRotor(
                axis_atom_a=other,
                axis_atom_b=pivot,
                moving_atoms=moving_atoms,
            )
        )
    selected: list[_InitialTorsionRotor] = []
    moving_union: set[int] = set()
    axis_union: set[int] = set()
    for candidate in candidates:
        if len(selected) >= _MAX_INITIAL_TORSION_ROTORS:
            break
        moving_set = set(candidate.moving_atoms)
        if not moving_set or moving_set & moving_union:
            continue
        if (
            candidate.axis_atom_a in moving_union
            or candidate.axis_atom_b in moving_union
        ):
            continue
        if moving_set & axis_union:
            continue
        if (
            candidate.axis_atom_a in moving_set
            or candidate.axis_atom_b in moving_set
        ):
            continue
        selected.append(candidate)
        moving_union.update(moving_set)
        axis_union.update((candidate.axis_atom_a, candidate.axis_atom_b))
    return tuple(selected)


def _rotate_point_around_axis(
    point: Sequence[float],
    axis_a: Sequence[float],
    axis_b: Sequence[float],
    angle_deg: float,
) -> tuple[float, float, float]:
    dx = float(axis_b[0]) - float(axis_a[0])
    dy = float(axis_b[1]) - float(axis_a[1])
    dz = float(axis_b[2]) - float(axis_a[2])
    norm = math.sqrt(dx * dx + dy * dy + dz * dz)
    if norm < 1e-12:
        return float(point[0]), float(point[1]), float(point[2])
    ux, uy, uz = dx / norm, dy / norm, dz / norm
    px = float(point[0]) - float(axis_a[0])
    py = float(point[1]) - float(axis_a[1])
    pz = float(point[2]) - float(axis_a[2])
    radians = math.radians(angle_deg)
    cosine, sine = math.cos(radians), math.sin(radians)
    dot = px * ux + py * uy + pz * uz
    cross_x = uy * pz - uz * py
    cross_y = uz * px - ux * pz
    cross_z = ux * py - uy * px
    return (
        float(axis_a[0]) + px * cosine + cross_x * sine + ux * dot * (1.0 - cosine),
        float(axis_a[1]) + py * cosine + cross_y * sine + uy * dot * (1.0 - cosine),
        float(axis_a[2]) + pz * cosine + cross_z * sine + uz * dot * (1.0 - cosine),
    )


def _apply_torsion_perturbations(
    coordinates: Sequence[tuple[float, float, float]],
    rotors: Sequence[_InitialTorsionRotor],
    rng: random.Random,
) -> tuple[list[tuple[float, float, float]], list[float]]:
    if not rotors:
        return list(coordinates), []
    working = [(float(xyz[0]), float(xyz[1]), float(xyz[2])) for xyz in coordinates]
    angles: list[float] = []
    for rotor in rotors:
        sign = -1.0 if rng.random() < 0.5 else 1.0
        angle = round(sign * rng.uniform(60.0, 180.0), 3)
        angles.append(angle)
        axis_a = working[rotor.axis_atom_a]
        axis_b = working[rotor.axis_atom_b]
        for index in rotor.moving_atoms:
            working[index] = _rotate_point_around_axis(
                working[index], axis_a, axis_b, angle
            )
    rounded = [
        (round(xyz[0], 3), round(xyz[1], 3), round(xyz[2], 3))
        for xyz in working
    ]
    return rounded, angles


def _perturb_ligand(
    all_coordinates: Sequence[tuple[float, float, float]],
    heavy_indices: Sequence[int],
    center: Sequence[float],
    size: Sequence[float],
    rng: random.Random,
    *,
    minimum_rmsd: float,
    rotors: Sequence[_InitialTorsionRotor] = (),
    torsion_rng: random.Random | None = None,
) -> tuple[
    list[tuple[float, float, float]],
    float,
    bool,
    bool,
    list[float],
]:
    if rotors and torsion_rng is None:
        raise ValueError("torsion_rng is required when rotors are provided")
    heavy_coordinates = [all_coordinates[index] for index in heavy_indices]
    if not heavy_coordinates:
        raise ValueError("cannot perturb ligand without heavy atoms")
    pivot = (float(center[0]), float(center[1]), float(center[2]))
    target_rmsd = float(minimum_rmsd) + 0.05
    fallback: (
        tuple[list[tuple[float, float, float]], float, bool, list[float]] | None
    ) = None
    for _attempt in range(128):
        rotation = _random_rotation(rng)
        residuals = []
        for xyz in heavy_coordinates:
            relative = (xyz[0] - pivot[0], xyz[1] - pivot[1], xyz[2] - pivot[2])
            rotated = _rotate(rotation, relative)
            residuals.append(
                (
                    rotated[0] - relative[0],
                    rotated[1] - relative[1],
                    rotated[2] - relative[2],
                )
            )
        dbar = tuple(
            sum(residual[axis] for residual in residuals) / len(residuals)
            for axis in range(3)
        )
        variance = sum(
            sum((residual[axis] - dbar[axis]) ** 2 for axis in range(3))
            for residual in residuals
        ) / len(residuals)
        direction = _random_unit_vector(rng)
        magnitude = rng.uniform(1.0, 3.0)
        if variance < target_rmsd * target_rmsd:
            required = math.sqrt(max(0.0, target_rmsd * target_rmsd - variance))
            magnitude = max(magnitude, required)
        u = (
            direction[0] * magnitude,
            direction[1] * magnitude,
            direction[2] * magnitude,
        )
        translation = (
            u[0] - dbar[0],
            u[1] - dbar[1],
            u[2] - dbar[2],
        )
        transformed: list[tuple[float, float, float]] = []
        for xyz in all_coordinates:
            relative = (xyz[0] - pivot[0], xyz[1] - pivot[1], xyz[2] - pivot[2])
            rotated = _rotate(rotation, relative)
            transformed.append(
                (
                    round(rotated[0] + pivot[0] + translation[0], 3),
                    round(rotated[1] + pivot[1] + translation[1], 3),
                    round(rotated[2] + pivot[2] + translation[2], 3),
                )
            )
        torsion_applied = False
        torsion_angles: list[float] = []
        if rotors:
            assert torsion_rng is not None
            transformed, torsion_angles = _apply_torsion_perturbations(
                transformed, rotors, torsion_rng
            )
            torsion_applied = True
        heavy_transformed = [transformed[index] for index in heavy_indices]
        initial_rmsd = _heavy_rmsd_inplace(
            heavy_transformed, heavy_coordinates
        )
        if initial_rmsd < minimum_rmsd:
            continue
        centroid = tuple(
            sum(point[axis] for point in heavy_transformed) / len(heavy_transformed)
            for axis in range(3)
        )
        centroid_inside = _inside_box([centroid], center, size)
        if not centroid_inside:
            continue
        all_inside = _inside_box(transformed, center, size)
        if all_inside:
            return transformed, initial_rmsd, True, torsion_applied, torsion_angles
        if fallback is None:
            fallback = (
                transformed,
                initial_rmsd,
                torsion_applied,
                torsion_angles,
            )
    if fallback is not None:
        return fallback[0], fallback[1], False, fallback[2], fallback[3]
    raise ValueError(
        "unable to generate anti-leakage ligand perturbation with "
        f"in-place heavy-atom RMSD >= {minimum_rmsd} A inside the pocket box"
    )


def _extract_validity(ranking_entry: Mapping[str, Any]) -> bool | None:
    validity = ranking_entry.get("validity")
    if isinstance(validity, Mapping) and "valid" in validity:
        value = validity.get("valid")
        if value is None:
            return None
        return bool(value)
    return None


def _extract_interactions(
    ranking_entry: Mapping[str, Any],
) -> tuple[int | None, Any]:
    hbond_value: Any = None
    key_residues: Any = None
    interactions = ranking_entry.get("interactions")
    if isinstance(interactions, Mapping):
        if "hbond_count" in interactions:
            hbond_value = interactions.get("hbond_count")
        if "key_residues" in interactions:
            key_residues = interactions.get("key_residues")
    if hbond_value is None:
        score_terms = ranking_entry.get("score_terms")
        if isinstance(score_terms, Mapping) and "hbond_count" in score_terms:
            hbond_value = score_terms.get("hbond_count")
    if hbond_value is None and "hbond_count" in ranking_entry:
        hbond_value = ranking_entry.get("hbond_count")
    hbond_count: int | None
    if hbond_value is None:
        hbond_count = None
    else:
        try:
            hbond_count = int(hbond_value)
        except (TypeError, ValueError):
            hbond_count = None
    if key_residues is not None:
        if isinstance(key_residues, (list, tuple)):
            key_residues = [str(item) for item in key_residues]
        else:
            key_residues = str(key_residues)
    return hbond_count, key_residues


def _extract_rotor_count(
    ranking_entry: Mapping[str, Any], pipeline_result: Mapping[str, Any]
) -> int | None:
    candidates: list[Any] = [ranking_entry.get("rotor_count")]
    refinement = ranking_entry.get("refinement")
    if isinstance(refinement, Mapping):
        candidates.append(refinement.get("rotor_count"))
    candidates.append(pipeline_result.get("rotor_count"))
    counts = pipeline_result.get("counts")
    if isinstance(counts, Mapping):
        candidates.append(counts.get("rotor_count"))
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            return int(candidate)
        except (TypeError, ValueError):
            continue
    return None


def _supports_keyword(func: Callable[..., Any], keyword: str) -> bool:
    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    for parameter in parameters.values():
        if parameter.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if parameter.name == keyword and parameter.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            return True
    return False


def _extract_scorer_backend(
    pipeline_result: Mapping[str, Any],
    case_summary: Mapping[str, Any],
) -> str | None:
    sources: list[Mapping[str, Any]] = []
    nested_summary = pipeline_result.get("summary")
    if isinstance(nested_summary, Mapping):
        sources.append(nested_summary)
    sources.extend((pipeline_result, case_summary))

    # Prefer the explicit active-backend field, then general backend fields and
    # finally the scoring charge-assignment / case-summary fallbacks.
    for source in sources:
        scoring = source.get("scoring")
        if isinstance(scoring, Mapping):
            value = _nonempty_string(scoring.get("scorer_backend_active"))
            if value is not None:
                return value
    for source in sources:
        value = _nonempty_string(source.get("scorer_backend_active"))
        if value is not None:
            return value
    for source in sources:
        value = _nonempty_string(source.get("scorer_backend"))
        if value is not None:
            return value
    for source in sources:
        scoring = source.get("scoring")
        if not isinstance(scoring, Mapping):
            continue
        value = _nonempty_string(scoring.get("scorer_backend"))
        if value is not None:
            return value
    for source in sources:
        scoring = source.get("scoring")
        if not isinstance(scoring, Mapping):
            continue
        charge = scoring.get("charge_assignment")
        if isinstance(charge, Mapping):
            value = _nonempty_string(charge.get("scorer_backend_active"))
            if value is None:
                value = _nonempty_string(charge.get("scorer_backend"))
            if value is not None:
                return value
    return None


def _valid_conformer_count(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 1 else None


def _extract_conformer_count(
    pipeline_result: Mapping[str, Any],
    case_summary: Mapping[str, Any],
) -> int | None:
    sources: list[Mapping[str, Any]] = []
    nested_summary = pipeline_result.get("summary")
    if isinstance(nested_summary, Mapping):
        sources.append(nested_summary)
    sources.extend((pipeline_result, case_summary))
    for source in sources:
        direct = _valid_conformer_count(source.get("conformer_count"))
        if direct is not None:
            return direct
        direct = _valid_conformer_count(source.get("selected_conformer_count"))
        if direct is not None:
            return direct
        conformers = source.get("conformers")
        if isinstance(conformers, (list, tuple)):
            count = _valid_conformer_count(len(conformers))
            if count is not None:
                return count
        if isinstance(conformers, Mapping):
            selected = conformers.get("selected")
            if isinstance(selected, (list, tuple)):
                selected_count = _valid_conformer_count(len(selected))
            elif isinstance(selected, Mapping):
                selected_count = _valid_conformer_count(
                    selected.get("conformer_count")
                    or selected.get("selected_conformer_count")
                    or selected.get("count")
                )
            else:
                selected_count = _valid_conformer_count(selected)
            if selected_count is not None:
                return selected_count
            for key in (
                "conformer_count",
                "selected_conformer_count",
                "count",
                "retained_conformer_count",
            ):
                count = _valid_conformer_count(conformers.get(key))
                if count is not None:
                    return count
        selected_list = source.get("conformers_selected")
        if isinstance(selected_list, (list, tuple)):
            count = _valid_conformer_count(len(selected_list))
            if count is not None:
                return count
    return None


def _finite_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _read_json_mapping(path: Path) -> Mapping[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, Mapping) else {}


def _nonempty_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text if text else None


def _valid_added_h(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not number.is_integer() or number < 0:
        return None
    return int(number)


def _extract_ligand_added_h(
    pipeline_result: Mapping[str, Any],
    case_summary: Mapping[str, Any],
) -> int | None:
    candidates: list[Any] = []
    protonation = pipeline_result.get("protonation")
    if isinstance(protonation, Mapping):
        candidates.append(protonation.get("ligand_added_h"))
    summary_protonation = case_summary.get("protonation")
    if isinstance(summary_protonation, Mapping):
        candidates.append(summary_protonation.get("ligand_added_h"))
    for source in (pipeline_result, case_summary):
        scoring = source.get("scoring")
        if not isinstance(scoring, Mapping):
            continue
        charge = scoring.get("charge_assignment")
        if not isinstance(charge, Mapping):
            continue
        for key in ("ligand_protonation_info", "protonation"):
            container = charge.get(key)
            if isinstance(container, Mapping):
                candidates.append(container.get("ligand_added_h"))
        ligand = charge.get("ligand")
        if isinstance(ligand, Mapping):
            ligand_protonation = ligand.get("protonation")
            if isinstance(ligand_protonation, Mapping):
                candidates.append(ligand_protonation.get("ligand_added_h"))
            candidates.append(ligand.get("ligand_added_h"))
    for candidate in candidates:
        valid = _valid_added_h(candidate)
        if valid is not None:
            return valid
    return None


def _extract_bond_order_method(
    pipeline_result: Mapping[str, Any],
    case_summary: Mapping[str, Any],
) -> str | None:
    candidates: list[Any] = []

    def _add_protonation(mapping: Mapping[str, Any] | None) -> None:
        if isinstance(mapping, Mapping):
            candidates.append(mapping.get("bond_order_method"))
            candidates.append(mapping.get("ligand_bond_order_method"))

    _add_protonation(pipeline_result.get("protonation"))
    _add_protonation(case_summary.get("protonation"))
    for source in (pipeline_result, case_summary):
        scoring = source.get("scoring")
        if not isinstance(scoring, Mapping):
            continue
        charge = scoring.get("charge_assignment")
        if not isinstance(charge, Mapping):
            continue
        _add_protonation(charge.get("ligand_protonation_info"))
        ligand = charge.get("ligand")
        if isinstance(ligand, Mapping):
            candidates.append(ligand.get("bond_order_method"))
            candidates.append(ligand.get("ligand_bond_order_method"))
            _add_protonation(ligand.get("protonation"))
        _add_protonation(charge.get("protonation"))
    for container in (
        case_summary.get("ligand_protonation_info"),
        case_summary,
    ):
        if isinstance(container, Mapping):
            candidates.append(container.get("bond_order_method"))
            candidates.append(container.get("ligand_bond_order_method"))
    for candidate in candidates:
        text = _nonempty_string(candidate)
        if text is not None:
            return text
    return None


_TOP1_SCORE_TERM_KEYS = (
    ("top1_hbond_term", "directional_hbond"),
    ("top1_elec_term", "electrostatics"),
    ("top1_vdw_term", "typed_vdw"),
)


def _extract_top1_score_terms(
    ranking_entry: Mapping[str, Any],
) -> dict[str, float | None]:
    score_terms = ranking_entry.get("score_terms")
    if not isinstance(score_terms, Mapping):
        score_terms = {}
    return {
        field: _finite_float(score_terms.get(term_key))
        for field, term_key in _TOP1_SCORE_TERM_KEYS
    }


def _compute_pose_rmsds(
    pose_payload: Mapping[str, Any],
    ligand: _Ligand,
    crystal_coordinates: Sequence[tuple[float, float, float]],
) -> dict[str, float]:
    poses = pose_payload.get("poses")
    if not isinstance(poses, list) or not poses:
        raise ValueError("top_poses.json contains no poses")
    ligand_atoms = pose_payload.get("ligand_atoms")
    if not isinstance(ligand_atoms, list):
        raise ValueError("top_poses.json is missing ligand_atoms metadata")
    if len(ligand_atoms) != len(ligand.atoms):
        raise ValueError(
            "top_poses.json ligand atom count mismatch with crystal ligand: "
            f"{len(ligand_atoms)} != {len(ligand.atoms)}"
        )
    for index, (meta, atom) in enumerate(zip(ligand_atoms, ligand.atoms)):
        if not isinstance(meta, Mapping):
            raise ValueError(f"top_poses.json ligand_atoms[{index}] is not an object")
        pose_element = _canonical_element(str(meta.get("element", "")))
        crystal_element = _canonical_element(atom.element)
        if pose_element != crystal_element:
            raise ValueError(
                f"top_poses.json ligand element mismatch at atom {index}: "
                f"{pose_element!r} != {crystal_element!r}"
            )
    heavy_indices = list(ligand.heavy_indices)
    if not heavy_indices:
        raise ValueError("crystal ligand has no heavy atoms for RMSD calculation")
    crystal_heavy = [crystal_coordinates[index] for index in heavy_indices]
    symmetry_matcher = _symmetry_matcher_for_ligand(ligand)
    top1_rmsd: float | None = None
    top1_symmetry_rmsd: float | None = None
    rmsd_by_pose: list[tuple[int, float, float, float | None]] = []
    for position, pose in enumerate(poses):
        if not isinstance(pose, Mapping):
            raise ValueError(f"top_poses.json poses[{position}] is not an object")
        coordinates = pose.get("coordinates")
        if not isinstance(coordinates, list) or len(coordinates) != len(ligand.atoms):
            raise ValueError(
                f"top_poses.json poses[{position}] coordinate count mismatch: "
                f"{None if not isinstance(coordinates, list) else len(coordinates)} "
                f"!= {len(ligand.atoms)}"
            )
        for atom_index, xyz in enumerate(coordinates):
            if not isinstance(xyz, (list, tuple)) or len(xyz) != 3:
                raise ValueError(
                    f"top_poses.json poses[{position}] atom {atom_index} is not xyz"
                )
            if not all(math.isfinite(float(value)) for value in xyz):
                raise ValueError(
                    f"top_poses.json poses[{position}] atom {atom_index} is non-finite"
                )
        heavy_pose = [coordinates[index] for index in heavy_indices]
        rmsd = _heavy_rmsd_inplace(heavy_pose, crystal_heavy)
        symmetry_rmsd = symmetry_matcher.rmsd(heavy_pose, crystal_heavy)
        raw_rank = pose.get("rank")
        rank = (
            int(raw_rank)
            if isinstance(raw_rank, int)
            and not isinstance(raw_rank, bool)
            and raw_rank >= 1
            else position + 1
        )
        score = _finite_float(pose.get("score"))
        rmsd_by_pose.append(
            (rank, rmsd, symmetry_rmsd, score)
        )
        if rank == 1 or (top1_rmsd is None and position == 0):
            top1_rmsd = rmsd
            top1_symmetry_rmsd = symmetry_rmsd
    if top1_rmsd is None:
        top1_rmsd = rmsd_by_pose[0][1]
        top1_symmetry_rmsd = rmsd_by_pose[0][2]
    best_rank, best_rmsd, _best_sym, best_score = min(
        rmsd_by_pose, key=lambda item: (item[1], item[0])
    )
    best_symmetry_rmsd = min(entry[2] for entry in rmsd_by_pose)
    if top1_symmetry_rmsd is None:
        top1_symmetry_rmsd = best_symmetry_rmsd
    return {
        "top1_rmsd_angstrom": top1_rmsd,
        "best_topk_rmsd_angstrom": best_rmsd,
        "best_rmsd_rank": best_rank,
        "best_rmsd_score": best_score,
        "symmetry_top1_rmsd_angstrom": top1_symmetry_rmsd,
        "symmetry_best_topk_rmsd_angstrom": best_symmetry_rmsd,
        "pose_count": len(poses),
    }


def _run_case(
    complex_path: Path,
    case_id: str,
    out_path: Path,
    *,
    top_k: int,
    seed: int,
    refine: bool,
    max_conformers: int = 8,
    pipeline_fn: Callable[..., Mapping[str, Any]],
) -> dict[str, Any]:
    started = time.perf_counter()
    case_dir = out_path / case_id
    row: dict[str, Any] = {
        "case_id": case_id,
        "complex_pdb": str(complex_path),
        "status": "failed",
        "error": None,
        "elapsed_sec": 0.0,
        "pocket": None,
        "initial_rmsd_angstrom": None,
        "all_atoms_inside_pocket": None,
        "top1_rmsd_angstrom": None,
        "best_topk_rmsd_angstrom": None,
        "symmetry_rmsd_angstrom": None,
        "symmetry_top1_rmsd_angstrom": None,
        "symmetry_best_topk_rmsd_angstrom": None,
        "pose_count": None,
        "top1_valid": None,
        "hbond_count": None,
        "key_residues": None,
        "top1_search_score": None,
        "top1_score": None,
        "top1_hbond_term": None,
        "top1_elec_term": None,
        "top1_vdw_term": None,
        "best_rmsd_rank": None,
        "best_rmsd_score": None,
        "rotor_count": None,
        "pipeline_status": None,
        "pipeline_elapsed_sec": None,
        "ligand_resname": None,
        "ligand_chain": None,
        "ligand_resseq": None,
        "ligand_atom_count": None,
        "ligand_heavy_atom_count": None,
        "ligand_bond_count": None,
        "ligand_bond_source": None,
        "ligand_selection_method": None,
        "initial_torsion_perturbation_applied": False,
        "initial_torsion_rotor_count": 0,
        "initial_torsion_angles_deg": [],
        "ligand_added_h": None,
        "bond_order_method": None,
        "scorer_backend": None,
        "conformer_count": None,
    }
    try:
        case_dir.mkdir(parents=True, exist_ok=True)
        atom_atoms, het_atoms, conect_lines = _parse_complex_pdb(complex_path)
        receptor_atoms = _select_altloc(atom_atoms)
        if not receptor_atoms:
            raise ValueError("no protein ATOM records found in complex PDB")
        ligand = _select_ligand(
            het_atoms,
            conect_lines,
            companion_ligand_path=_find_companion_ligand_path(
                complex_path, case_id
            ),
        )
        receptor_path = case_dir / "receptor.pdb"
        crystal_path = case_dir / "crystal_ligand.pdb"
        input_path = case_dir / "input_ligand.pdb"
        pocket_path = case_dir / "pocket.json"
        _write_receptor(receptor_path, receptor_atoms)
        pocket = _pocket_from_ligand(ligand)
        crystal_coordinates = [
            (atom.x, atom.y, atom.z) for atom in ligand.atoms
        ]
        _write_ligand_pdb(crystal_path, ligand, crystal_coordinates)
        heavy_coordinates = [
            crystal_coordinates[index] for index in ligand.heavy_indices
        ]
        rng = _case_rng(seed, case_id)
        torsion_rng = _case_rng(seed, f"{case_id}:torsion")
        rotors = _detect_initial_torsion_rotors(ligand)
        (
            transformed,
            initial_rmsd,
            all_inside,
            torsion_applied,
            torsion_angles,
        ) = _perturb_ligand(
            crystal_coordinates,
            ligand.heavy_indices,
            pocket["center"],
            pocket["size"],
            rng,
            minimum_rmsd=INITIAL_RMSD_MIN_ANGSTROM,
            rotors=rotors,
            torsion_rng=torsion_rng,
        )
        _write_ligand_pdb(input_path, ligand, transformed)
        pocket_payload = {
            **pocket,
            "case_id": case_id,
            "crystal_ligand_heavy_atom_centroid": [
                statistics.fmean(point[axis] for point in heavy_coordinates)
                for axis in range(3)
            ],
        }
        pocket_path.write_text(
            json.dumps(pocket_payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        row.update(
            {
                "pocket": {
                    "center": list(pocket["center"]),
                    "size": list(pocket["size"]),
                },
                "initial_rmsd_angstrom": initial_rmsd,
                "all_atoms_inside_pocket": all_inside,
                "ligand_resname": ligand.resname,
                "ligand_chain": ligand.chain,
                "ligand_resseq": ligand.resseq,
                "ligand_atom_count": len(ligand.atoms),
                "ligand_heavy_atom_count": len(ligand.heavy_indices),
                "ligand_bond_count": len(ligand.bonds),
                "ligand_bond_source": ligand.bond_source,
                "ligand_selection_method": ligand.selection_method,
                "initial_torsion_perturbation_applied": torsion_applied,
                "initial_torsion_rotor_count": len(rotors),
                "initial_torsion_angles_deg": torsion_angles,
            }
        )
        pipeline_kwargs: dict[str, Any] = {
            "pocket": {
                "center": list(pocket["center"]),
                "size": list(pocket["size"]),
            },
            "top_k": top_k,
            "refine": refine,
        }
        if _supports_keyword(pipeline_fn, "max_conformers"):
            pipeline_kwargs["max_conformers"] = max_conformers
        pipeline_result = pipeline_fn(
            receptor_path,
            input_path,
            case_dir,
            **pipeline_kwargs,
        )
        if not isinstance(pipeline_result, Mapping):
            raise ValueError("run_docking_pipeline did not return a mapping")
        row["pipeline_status"] = pipeline_result.get("status")
        row["pipeline_elapsed_sec"] = _finite_float(
            pipeline_result.get("elapsed_sec")
        )
        case_summary = _read_json_mapping(case_dir / "summary.json")
        row["ligand_added_h"] = _extract_ligand_added_h(
            pipeline_result, case_summary
        )
        row["bond_order_method"] = _extract_bond_order_method(
            pipeline_result, case_summary
        )
        row["scorer_backend"] = _extract_scorer_backend(
            pipeline_result, case_summary
        )
        row["conformer_count"] = _extract_conformer_count(
            pipeline_result, case_summary
        )
        if pipeline_result.get("status") != "ok":
            row["status"] = "failed"
            row["error"] = str(
                pipeline_result.get("error")
                or f"pipeline returned status {pipeline_result.get('status')!r}"
            )
            return row
        top_poses_path = Path(
            str(
                pipeline_result.get("top_poses_json_path")
                or (case_dir / "top_poses.json")
            )
        )
        if not top_poses_path.is_file():
            raise FileNotFoundError(f"pipeline top_poses.json not found: {top_poses_path}")
        try:
            pose_payload = json.loads(top_poses_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"unable to read pipeline top_poses.json {top_poses_path}: {exc}"
            ) from exc
        if not isinstance(pose_payload, Mapping):
            raise ValueError("top_poses.json must decode to a JSON object")
        rmsd_metrics = _compute_pose_rmsds(
            pose_payload, ligand, crystal_coordinates
        )
        ranking = pipeline_result.get("ranking")
        if (
            not isinstance(ranking, list)
            or not ranking
            or not isinstance(ranking[0], Mapping)
        ):
            ranking = []
            if isinstance(case_summary.get("ranking"), list):
                ranking = case_summary["ranking"]
        ranking_entry: Mapping[str, Any] = {}
        if ranking and isinstance(ranking[0], Mapping):
            ranking_entry = ranking[0]
        hbond_count, key_residues = _extract_interactions(ranking_entry)
        top1_score_terms = _extract_top1_score_terms(ranking_entry)
        row.update(
            {
                "top1_rmsd_angstrom": rmsd_metrics["top1_rmsd_angstrom"],
                "best_topk_rmsd_angstrom": rmsd_metrics["best_topk_rmsd_angstrom"],
                "best_rmsd_rank": rmsd_metrics["best_rmsd_rank"],
                "best_rmsd_score": rmsd_metrics["best_rmsd_score"],
                "symmetry_rmsd_angstrom": rmsd_metrics[
                    "symmetry_top1_rmsd_angstrom"
                ],
                "symmetry_top1_rmsd_angstrom": rmsd_metrics[
                    "symmetry_top1_rmsd_angstrom"
                ],
                "symmetry_best_topk_rmsd_angstrom": rmsd_metrics[
                    "symmetry_best_topk_rmsd_angstrom"
                ],
                "pose_count": rmsd_metrics["pose_count"],
                "top1_valid": _extract_validity(ranking_entry),
                "hbond_count": hbond_count,
                "key_residues": key_residues,
                "top1_search_score": _finite_float(
                    ranking_entry.get("search_score")
                ),
                "top1_score": _finite_float(ranking_entry.get("score")),
                **top1_score_terms,
                "rotor_count": _extract_rotor_count(ranking_entry, pipeline_result),
                "status": "ok",
                "error": None,
            }
        )
    except Exception as exc:  # per-case failure is reported, never silently skipped
        row["status"] = "failed"
        row["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        row["elapsed_sec"] = time.perf_counter() - started
    return row


def _aggregate_summary(cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    completed = [row for row in cases if row.get("status") == "ok"]
    failed = [row for row in cases if row.get("status") != "ok"]
    top1_values = [
        float(row["top1_rmsd_angstrom"])
        for row in completed
        if row.get("top1_rmsd_angstrom") is not None
    ]
    best_values = [
        float(row["best_topk_rmsd_angstrom"])
        for row in completed
        if row.get("best_topk_rmsd_angstrom") is not None
    ]
    symmetry_top1_values = [
        float(row["symmetry_top1_rmsd_angstrom"])
        for row in completed
        if row.get("symmetry_top1_rmsd_angstrom") is not None
    ]
    symmetry_best_values = [
        float(row["symmetry_best_topk_rmsd_angstrom"])
        for row in completed
        if row.get("symmetry_best_topk_rmsd_angstrom") is not None
    ]
    success_top1 = sum(
        1
        for row in completed
        if row.get("top1_rmsd_angstrom") is not None
        and float(row["top1_rmsd_angstrom"]) <= 2.0
    )
    success_topk = sum(
        1
        for row in completed
        if row.get("best_topk_rmsd_angstrom") is not None
        and float(row["best_topk_rmsd_angstrom"]) <= 2.0
    )
    success_symmetry_top1 = sum(
        1
        for row in completed
        if row.get("symmetry_top1_rmsd_angstrom") is not None
        and float(row["symmetry_top1_rmsd_angstrom"]) <= 2.0
    )
    success_symmetry_topk = sum(
        1
        for row in completed
        if row.get("symmetry_best_topk_rmsd_angstrom") is not None
        and float(row["symmetry_best_topk_rmsd_angstrom"]) <= 2.0
    )
    completed_count = len(completed)
    valid_count = sum(1 for row in completed if row.get("top1_valid") is True)
    nonzero_hbond_cases = sum(
        1
        for row in completed
        if (hbond_term := _finite_float(row.get("top1_hbond_term"))) is not None
        and abs(hbond_term) > 1e-9
    )
    nonzero_elec_cases = sum(
        1
        for row in completed
        if (elec_term := _finite_float(row.get("top1_elec_term"))) is not None
        and abs(elec_term) > 1e-9
    )
    elapsed_values: list[float] = []
    for row in cases:
        elapsed = _finite_float(row.get("elapsed_sec"))
        if elapsed is not None:
            elapsed_values.append(elapsed)
    return {
        "total_cases": len(cases),
        "completed_cases": completed_count,
        "failed_cases": len(failed),
        "success_cases_2a_top1": success_top1,
        "success_rate_2a_top1": (
            success_top1 / completed_count if completed_count else 0.0
        ),
        "success_cases_2a_topk": success_topk,
        "success_rate_2a_topk": (
            success_topk / completed_count if completed_count else 0.0
        ),
        "median_top1_rmsd": (
            statistics.median(top1_values) if top1_values else None
        ),
        "median_best_topk_rmsd": (
            statistics.median(best_values) if best_values else None
        ),
        "success_cases_2a_top1_symmetry": success_symmetry_top1,
        "success_rate_2a_top1_symmetry": (
            success_symmetry_top1 / completed_count if completed_count else 0.0
        ),
        "success_cases_2a_topk_symmetry": success_symmetry_topk,
        "success_rate_2a_topk_symmetry": (
            success_symmetry_topk / completed_count if completed_count else 0.0
        ),
        "median_symmetry_top1_rmsd": (
            statistics.median(symmetry_top1_values)
            if symmetry_top1_values
            else None
        ),
        "median_symmetry_best_topk_rmsd": (
            statistics.median(symmetry_best_values)
            if symmetry_best_values
            else None
        ),
        "valid_rate": (valid_count / completed_count if completed_count else 0.0),
        "nonzero_hbond_cases": nonzero_hbond_cases,
        "nonzero_elec_cases": nonzero_elec_cases,
        "nonzero_hbond_rate": (
            nonzero_hbond_cases / completed_count if completed_count else 0.0
        ),
        "nonzero_elec_rate": (
            nonzero_elec_cases / completed_count if completed_count else 0.0
        ),
        "mean_elapsed_sec": (
            statistics.fmean(elapsed_values) if elapsed_values else 0.0
        ),
        "median_elapsed_sec": (
            statistics.median(elapsed_values) if elapsed_values else None
        ),
        "completed_definition": (
            "number of cases with status == 'ok' and a computed top-1 in-place "
            "heavy-atom RMSD against the crystal ligand"
        ),
    }


def _format_number(value: Any, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def _format_bool(value: Any) -> str:
    if value is None:
        return "n/a"
    return "true" if bool(value) else "false"


def _md_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def _format_score_transition(row: Mapping[str, Any]) -> str:
    search = _format_number(row.get("top1_search_score"), 4)
    final = _format_number(row.get("top1_score"), 4)
    if search == "n/a" and final == "n/a":
        return "n/a"
    return f"{search}→{final}"


def _render_report(payload: Mapping[str, Any]) -> str:
    summary = payload["summary"]
    lines: list[str] = [
        "# Redocking benchmark report",
        "",
        "Research prototype benchmark harness. **No scientific validity or "
        "production-readiness claim is made.**",
        "",
        f"- Dataset: `{payload['dataset_dir']}`",
        f"- Output directory: `{payload['out_dir']}`",
        f"- `refine`: {payload['refine']}",
        f"- `top_k`: {payload['top_k']}",
        f"- `max_conformers`: {payload.get('max_conformers', 'n/a')}",
        f"- `seed`: {payload['seed']}",
        f"- `max_cases`: {payload['max_cases']}",
        f"- `claim_safe`: {payload['claim_safe']} (always false)",
        f"- `scientific_validity_green`: {payload['scientific_validity_green']} "
        "(always false)",
        "",
        "## Metric definition",
        "",
        str(payload["metric_definition"]),
        "",
        "Symmetry-aware secondary metric: "
        + str(payload.get("symmetry_metric_definition", "")),
        "",
        "## Anti-leakage",
        "",
        str(payload["anti_leakage"]["description"]),
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "| --- | --- |",
    ]
    summary_keys = (
        "total_cases",
        "completed_cases",
        "failed_cases",
        "success_cases_2a_top1",
        "success_rate_2a_top1",
        "success_cases_2a_topk",
        "success_rate_2a_topk",
        "median_top1_rmsd",
        "median_best_topk_rmsd",
        "success_cases_2a_top1_symmetry",
        "success_rate_2a_top1_symmetry",
        "success_cases_2a_topk_symmetry",
        "success_rate_2a_topk_symmetry",
        "median_symmetry_top1_rmsd",
        "median_symmetry_best_topk_rmsd",
        "valid_rate",
        "nonzero_hbond_cases",
        "nonzero_elec_cases",
        "nonzero_hbond_rate",
        "nonzero_elec_rate",
        "mean_elapsed_sec",
        "median_elapsed_sec",
    )
    for key in summary_keys:
        value = summary.get(key)
        if isinstance(value, float):
            if key.endswith(("rate", "rmsd")):
                rendered = f"{value:.4f}"
            elif key.endswith("_sec"):
                rendered = f"{value:.6f}"
            else:
                rendered = f"{value}"
        else:
            rendered = "n/a" if value is None else str(value)
        lines.append(f"| `{key}` | {rendered} |")
    lines.extend(
        [
            "",
            "`completed_cases` counts cases with `status == \"ok\"` and a computed "
            "RMSD against the crystal ligand; success and validity rates use that "
            "denominator for both strict and symmetry-aware metrics.",
            "",
            "## Cases",
            "",
            "| Case | Initial RMSD (A) | ligand_added_h | bond_order_method | "
            "scorer_backend | conformer_count | "
            "Strict Top-1 (A) | Sym Top-1 (A) | "
            "Best-of-5 (A/strict) | Best-Rank | Best-Score | "
            "Score(search→final) | top1_hb | top1_elec | top1_vdw | Valid | H-bonds | "
            "Elapsed (s) | Status | Error |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | "
            "--- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in payload["cases"]:
        lines.append(
            "| "
            + " | ".join(
                [
                    _md_cell(row.get("case_id")),
                    _format_number(row.get("initial_rmsd_angstrom")),
                    (
                        "n/a"
                        if row.get("ligand_added_h") is None
                        else str(row.get("ligand_added_h"))
                    ),
                    _md_cell(row.get("bond_order_method") or "n/a"),
                    _md_cell(row.get("scorer_backend") or "n/a"),
                    (
                        "n/a"
                        if row.get("conformer_count") is None
                        else str(row.get("conformer_count"))
                    ),
                    _format_number(row.get("top1_rmsd_angstrom")),
                    _format_number(row.get("symmetry_top1_rmsd_angstrom")),
                    _format_number(row.get("best_topk_rmsd_angstrom")),
                    (
                        "n/a"
                        if row.get("best_rmsd_rank") is None
                        else str(row.get("best_rmsd_rank"))
                    ),
                    _format_number(row.get("best_rmsd_score"), 4),
                    _format_score_transition(row),
                    _format_number(row.get("top1_hbond_term"), 4),
                    _format_number(row.get("top1_elec_term"), 4),
                    _format_number(row.get("top1_vdw_term"), 4),
                    _format_bool(row.get("top1_valid")),
                    (
                        "n/a"
                        if row.get("hbond_count") is None
                        else str(row.get("hbond_count"))
                    ),
                    _format_number(row.get("elapsed_sec")),
                    _md_cell(row.get("status")),
                    _md_cell(row.get("error") or ""),
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "## Ligand selection and initial torsion perturbation",
            "",
            "| Case | Ligand resname | Selection method | Rotors | "
            "Torsion applied | Angles (deg) |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in payload["cases"]:
        angles = row.get("initial_torsion_angles_deg") or []
        lines.append(
            "| "
            + " | ".join(
                [
                    _md_cell(row.get("case_id")),
                    _md_cell(row.get("ligand_resname") or "n/a"),
                    _md_cell(row.get("ligand_selection_method") or "n/a"),
                    str(row.get("initial_torsion_rotor_count", 0)),
                    _format_bool(
                        row.get("initial_torsion_perturbation_applied", False)
                    ),
                    (
                        ", ".join(_format_number(angle, 3) for angle in angles)
                        if angles
                        else "n/a"
                    ),
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "## Honest notes and limitations",
            "",
            "- Failed cases are listed and counted above; they are never silently "
            "skipped.",
            "- `claim_safe` and `scientific_validity_green` are always `False`: the "
            "current pipeline score is an uncalibrated chemistry-aware scorer_v1 "
            "pose-ordering score with unvalidated proxy partial charges, and "
            "validity is a geometric diagnostic, not a scientific validity or "
            "PoseBusters/production gate.",
            "- The strict RMSD metric remains primary: heavy-atom in-place "
            "(receptor frame) with no superposition and no symmetry-aware atom "
            "matching; atom order is validated against the crystal ligand.",
            "- Symmetry-aware RMSD is a secondary graph-based metric: minimum "
            "in-place heavy-atom RMSD over element/connectivity-preserving graph "
            "automorphisms with no alignment, bond orders ignored, identity "
            "always included, and a bounded deterministic backtracking search "
            "(so highly symmetric ligands may not reach the global minimum).",
            "- The input ligand is generated deterministically from the crystal "
            "ligand by a per-case random rotation and translation plus nonzero "
            "initial torsion perturbations on acyclic rotatable heavy-atom bonds "
            "(when any exist), with initial in-place heavy-atom RMSD >= 2.0 A; "
            "crystal coordinates are never passed to the pipeline.",
            "- Ligand selection prefers the companion CASF `data_5_sdf/<case>_ligand` "
            "coordinate match when available, otherwise excludes common "
            "crystallization additives/detergents and falls back to the largest "
            "non-water, non-monatomic HETATM group.",
            "- H-bond count and key residues are read from pipeline ranking "
            "interaction/score-term fields when present; `n/a` means the current "
            "pipeline version did not report them.",
            "- `scorer_backend` is extracted from pipeline scoring metadata "
            "(`scorer_backend_active` / `scorer_backend`, with charge-assignment "
            "and case-summary fallbacks), and `conformer_count` is extracted from "
            "pipeline conformer-selection metadata; `n/a` means the pipeline "
            "version did not report the field and no conformer-generation or "
            "backend-adequacy claim is implied.",
            "- `ligand_added_h` and `bond_order_method` are read from pipeline "
            "result / case `summary.json` protonation metadata when present "
            "(pipeline `protonation` first, then nested scoring charge-assignment / "
            "ligand protonation info and case-summary fallbacks); `n/a` means the "
            "metadata was absent or invalid (e.g. non-integer/negative added-H "
            "count) and no claim about protonation state is implied.",
            "- `elapsed_sec` and the report timing fields measure full per-case "
            "wall-clock harness time from case start through ligand extraction, "
            "input perturbation, docking pipeline execution, and pose/RMSD "
            "post-processing; `mean_elapsed_sec` is the arithmetic mean over all "
            "cases with finite `elapsed_sec` (0.0 if none) and "
            "`median_elapsed_sec` is the median (n/a if none). Timing is "
            "single-run wall clock and is not a controlled performance benchmark.",
            "- Per-case `Best-Rank`, `Best-Score`, `top1_hb`, `top1_elec`, and "
            "`top1_vdw` are uncalibrated scorer_v1 diagnostic fields reported for "
            "debugging only; nonzero score terms are not evidence of scientific "
            "validity or pose accuracy. `top1_*` terms come from ranking rank 1, "
            "while `Best-Rank`/`Best-Score` identify the top-k pose with minimum "
            "strict in-place heavy-atom RMSD (ties break toward the lowest rank).",
            "- This harness is a pure benchmark wrapper and makes no meta-contract, "
            "receipt, ledger, or document-hash reconciliation claims.",
        ]
    )
    failed_ids = [
        str(row.get("case_id")) for row in payload["cases"] if row.get("status") != "ok"
    ]
    if failed_ids:
        lines.append(f"- Failed cases in this run: {', '.join(failed_ids)}.")
    lines.append("")
    return "\n".join(lines)


def run_redocking_benchmark(
    dataset_dir: str | Path,
    out_dir: str | Path,
    *,
    max_cases: int | None = 5,
    top_k: int = 5,
    seed: int = 7,
    refine: bool = True,
    max_conformers: int = 8,
) -> dict[str, Any]:
    """Run the redocking benchmark over ``*_complex.pdb`` cases.

    The returned summary (also written to ``benchmark_summary.json`` and
    ``benchmark_report.md``) always reports ``claim_safe=False`` and
    ``scientific_validity_green=False``.
    """
    dataset_path = Path(dataset_dir)
    out_path = Path(out_dir)
    if max_cases is not None and (
        not isinstance(max_cases, int)
        or isinstance(max_cases, bool)
        or max_cases < 1
    ):
        raise ValueError("max_cases must be a positive integer or None")
    if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1:
        raise ValueError("top_k must be a positive integer")
    if (
        not isinstance(max_conformers, int)
        or isinstance(max_conformers, bool)
        or not 1 <= max_conformers <= 16
    ):
        raise ValueError("max_conformers must be an integer between 1 and 16")
    if not dataset_path.exists():
        raise FacadeError(
            "benchmark_dataset_not_found",
            f"benchmark dataset directory not found: {dataset_path}",
            category="invalid_request",
        )
    if not dataset_path.is_dir():
        raise FacadeError(
            "benchmark_dataset_not_a_directory",
            f"benchmark dataset path is not a directory: {dataset_path}",
            category="invalid_request",
        )
    try:
        discovered = [
            path
            for path in dataset_path.rglob("*_complex.pdb")
            if path.is_file()
        ]
    except OSError as exc:
        raise FacadeError(
            "benchmark_dataset_unreadable",
            f"unable to scan benchmark dataset directory {dataset_path}: {exc}",
            category="invalid_request",
        ) from exc

    def _base_case_id(path: Path) -> str:
        name = path.name
        if name.endswith("_complex.pdb"):
            base = name[: -len("_complex.pdb")]
            if base:
                return base
        return path.stem

    discovered.sort(
        key=lambda path: (
            _base_case_id(path),
            str(path.relative_to(dataset_path)),
        )
    )
    if not discovered:
        raise FacadeError(
            "benchmark_dataset_empty",
            f"no '*_complex.pdb' files found under {dataset_path}",
            category="invalid_request",
        )
    if max_cases is not None:
        discovered = discovered[:max_cases]

    case_ids: list[str] = []
    seen_ids: set[str] = set()
    for path in discovered:
        case_id = _base_case_id(path)
        if case_id in seen_ids:
            relative_parent = path.parent.relative_to(dataset_path)
            suffix = "__".join(part for part in relative_parent.parts if part)
            candidate = f"{case_id}__{suffix}" if suffix else f"{case_id}__root"
            counter = 2
            while candidate in seen_ids:
                candidate = f"{case_id}__{suffix or 'root'}_{counter}"
                counter += 1
            case_id = candidate
        seen_ids.add(case_id)
        case_ids.append(case_id)

    try:
        from betelgeuze_app.docking_pipeline import (
            run_docking_pipeline as _pipeline_fn,
        )
    except ImportError as exc:
        raise FacadeError(
            "docking_pipeline_unavailable",
            f"unable to import betelgeuze_app.docking_pipeline: {exc}",
            category="dependency_unavailable",
        ) from exc

    try:
        out_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise FacadeError(
            "benchmark_output_unusable",
            f"unable to create benchmark output directory {out_path}: {exc}",
            category="io_error",
        ) from exc

    cases = [
        _run_case(
            complex_path,
            case_id,
            out_path,
            top_k=top_k,
            seed=seed,
            refine=refine,
            max_conformers=max_conformers,
            pipeline_fn=_pipeline_fn,
        )
        for complex_path, case_id in zip(discovered, case_ids)
    ]
    summary = _aggregate_summary(cases)
    payload: dict[str, Any] = {
        "dataset_dir": str(dataset_path),
        "out_dir": str(out_path),
        "refine": bool(refine),
        "top_k": int(top_k),
        "max_conformers": int(max_conformers),
        "seed": int(seed),
        "max_cases": max_cases,
        "claim_safe": False,
        "scientific_validity_green": False,
        "metric_definition": METRIC_DEFINITION,
        "symmetry_metric_definition": SYMMETRY_METRIC_DEFINITION,
        "initial_rmsd_min_angstrom": INITIAL_RMSD_MIN_ANGSTROM,
        "anti_leakage": {
            "description": (
                "input_ligand.pdb is generated from crystal_ligand.pdb by a "
                "deterministic per-case random 3D rotation and translation, "
                "followed (when acyclic rotatable heavy-atom bonds exist) by "
                "deterministic nonzero torsion perturbations around those bonds; "
                "crystal coordinates are never passed to the pipeline, and the "
                "initial in-place heavy-atom RMSD must be >= 2.0 A"
            ),
            "initial_rmsd_min_angstrom": INITIAL_RMSD_MIN_ANGSTROM,
            "max_conformers": int(max_conformers),
            "metric": "heavy-atom in-place RMSD (no alignment)",
            "perturbation": (
                "per-case RNG derived from sha256(seed:case_id); random "
                "unit-quaternion rotation plus random translation, resampled/"
                "adjusted until initial heavy-atom in-place RMSD >= 2.0 A and "
                "at least the ligand heavy-atom centroid is inside the pocket "
                "(all atoms inside when achievable)"
            ),
            "torsion_perturbation": (
                "acyclic single non-terminal heavy-atom bonds (P0-style rotor "
                "criteria, ring bonds excluded) are rotated by deterministic "
                "nonzero per-case angles in +/-[60, 180] degrees after rigid "
                "perturbation, with the same atom order/serials/CONECT; "
                "initial in-place heavy-atom RMSD >= 2.0 A is enforced on the "
                "final written 3-decimal coordinates"
            ),
        },
        "cases": cases,
        "summary": summary,
    }
    summary_path = out_path / "benchmark_summary.json"
    report_path = out_path / "benchmark_report.md"
    try:
        summary_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        report_path.write_text(_render_report(payload), encoding="utf-8")
    except OSError as exc:
        raise FacadeError(
            "benchmark_output_write_failed",
            f"unable to write benchmark summary/report in {out_path}: {exc}",
            category="io_error",
        ) from exc
    return payload


__all__ = ["run_redocking_benchmark"]
