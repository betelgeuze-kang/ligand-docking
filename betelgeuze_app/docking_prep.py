"""Ligand topology and partial-charge preparation adapter.

This module is a product-side preparation helper.  It is deliberately honest:

* distance-based bond inference is an unvalidated geometric heuristic for
  PDB-derived ligands that lack connectivity (or carry incomplete ``CONECT``);
* RDKit sanitization/Gasteiger charges are optional and used only when the
  optional dependency is importable and succeeds;
* every metadata record keeps ``chemically_validated=False``,
  ``scientifically_validated=False`` and ``claim_safe=False``.

Nothing here mutates its inputs or weakens the Engine v2 authority contracts.
"""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import math
from typing import Any, Mapping, Sequence

from betelgeuze_engine_v2._numpy_molecular import AllAtomSystem, Bond, molecular_types_for
from betelgeuze_engine_v2._array_backend import clone_like

BOND_INFERENCE_METHOD_ID = (
    "betelgeuze.app.docking_prep.covalent_radius_distance_bond_inference/1.0.0"
)
PROXY_CHARGE_METHOD_ID = "unvalidated_element_residue_proxy"
RDKIT_GASTEIGER_METHOD_BASE_ID = "rdkit_gasteiger_12_iter_conserved"
RDKIT_GASTEIGER_ITERATIONS = 12

# Covalent radii in Angstrom (Cordero et al. common subset plus common ions),
# frozen software inputs rather than a chemistry validation claim.
_COVALENT_RADII_ANGSTROM = {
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
    "K": 2.03,
    "Ca": 1.76,
    "Mn": 1.39,
    "Fe": 1.32,
    "Co": 1.26,
    "Ni": 1.24,
    "Cu": 1.32,
    "Zn": 1.22,
}
_DEFAULT_COVALENT_RADIUS_ANGSTROM = 1.50
_BOND_DISTANCE_SCALE = 1.25
_MIN_BOND_DISTANCE_ANGSTROM = 0.40
_MAX_BOND_DISTANCE_ANGSTROM = 3.20
_MAX_BRIDGE_DISTANCE_ANGSTROM = 3.50

_ELEMENT_BASELINE_CHARGE = {
    "C": 0.0,
    "N": -0.10,
    "O": -0.20,
    "S": -0.04,
    "P": 0.10,
    "F": -0.05,
    "Cl": -0.05,
    "Br": -0.05,
    "I": -0.05,
}
_H_POLAR_ELEMENTS = frozenset({"N", "O", "S", "F"})


def _canonical_sha256(value: object) -> str:
    encoded = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _coordinates(system: AllAtomSystem) -> list[tuple[float, float, float]]:
    model = system.coordinates[0]
    rows = model.tolist()
    result: list[tuple[float, float, float]] = []
    for row in rows:
        values = (float(row[0]), float(row[1]), float(row[2]))
        if not all(math.isfinite(value) for value in values):
            raise ValueError("ligand coordinates must be finite")
        result.append(values)
    if len(result) != system.atom_count:
        raise ValueError("ligand coordinate atom count does not match topology")
    return result


def _validate_existing_bonds(
    system: AllAtomSystem,
) -> tuple[Bond, ...]:
    seen: set[tuple[int, int]] = set()
    bonds: list[Bond] = []
    for bond in system.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if (
            not 0 <= first < system.atom_count
            or not 0 <= second < system.atom_count
        ):
            raise ValueError("existing ligand bond references an unknown atom")
        if first == second:
            raise ValueError("existing ligand bond connects an atom to itself")
        pair = tuple(sorted((first, second)))
        if pair in seen:
            raise ValueError("existing ligand bonds contain a duplicate pair")
        seen.add(pair)
        bonds.append(bond)
    return tuple(bonds)


def _connected_components(
    atom_count: int,
    pairs: Sequence[tuple[int, int]],
) -> list[tuple[int, ...]]:
    adjacency: list[set[int]] = [set() for _ in range(atom_count)]
    for first, second in pairs:
        adjacency[first].add(second)
        adjacency[second].add(first)
    seen: set[int] = set()
    components: list[tuple[int, ...]] = []
    for start in range(atom_count):
        if start in seen:
            continue
        stack = [start]
        seen.add(start)
        component: list[int] = []
        while stack:
            node = stack.pop()
            component.append(node)
            for neighbour in adjacency[node]:
                if neighbour not in seen:
                    seen.add(neighbour)
                    stack.append(neighbour)
        components.append(tuple(sorted(component)))
    return components


def _covalent_threshold(first_element: str, second_element: str) -> float:
    radius_first = _COVALENT_RADII_ANGSTROM.get(
        str(first_element).strip().capitalize(),
        _DEFAULT_COVALENT_RADIUS_ANGSTROM,
    )
    radius_second = _COVALENT_RADII_ANGSTROM.get(
        str(second_element).strip().capitalize(),
        _DEFAULT_COVALENT_RADIUS_ANGSTROM,
    )
    threshold = _BOND_DISTANCE_SCALE * (radius_first + radius_second)
    return min(
        _MAX_BOND_DISTANCE_ANGSTROM,
        max(_MIN_BOND_DISTANCE_ANGSTROM, threshold),
    )


def _updated_system(
    system: AllAtomSystem,
    *,
    atoms: tuple[object, ...] | None = None,
    bonds: tuple[Bond, ...] | None = None,
    updates: Mapping[str, Any],
    operation: str,
) -> AllAtomSystem:
    """Return a cloned system with updated metadata/provenance."""

    metadata = {**dict(system.metadata), **dict(updates)}
    provenance_metadata = {
        **dict(system.provenance.metadata),
        **dict(updates),
    }
    return replace(
        system,
        atoms=system.atoms if atoms is None else atoms,
        bonds=system.bonds if bonds is None else bonds,
        coordinates=clone_like(system.coordinates),
        provenance=replace(
            system.provenance,
            operations=(*system.provenance.operations, operation),
            transformation_chain_verified=False,
            chemistry_validated=False,
            scientifically_validated=False,
            product_qualified=False,
            metadata=provenance_metadata,
        ),
        metadata=metadata,
    )


def _element_is_hydrogen(element: str) -> bool:
    return str(element).strip().upper() in {"H", "D"}


def _bond_inference_metadata(
    *,
    bond_source: str,
    inferred_count: int,
    bond_count: int,
    components_before: int,
    components_after: int,
) -> dict[str, Any]:
    return {
        "method_id": BOND_INFERENCE_METHOD_ID,
        "bond_source": bond_source,
        "inferred_bond_count": inferred_count,
        "bond_count": bond_count,
        "disconnected_components_before": components_before,
        "disconnected_components_after": components_after,
        "chemically_validated": False,
        "scientifically_validated": False,
        "claim_safe": False,
        "description": (
            "unvalidated covalent-radius distance bond inference for "
            "PDB-derived ligands; existing bonds are preserved"
        ),
    }


def _bond_inference_updates(
    *,
    bond_source: str,
    inferred_count: int,
    bond_count: int,
) -> dict[str, Any]:
    return {
        "bond_inference_method_id": BOND_INFERENCE_METHOD_ID,
        "bond_source": bond_source,
        "inferred_bond_count": inferred_count,
        "bond_count": bond_count,
        "bond_inference_chemically_validated": False,
    }


def infer_ligand_bonds(
    ligand: AllAtomSystem,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Return a cloned system with a connected, deterministic bond graph.

    Existing bonds are preserved in their original order and keep their bond
    orders, aromatic flags, stereo markers and metadata.  A non-empty existing
    connected bond graph is returned unchanged without distance fabrication.
    Missing bonds are added only from covalent-radius distance criteria (or, if
    needed, one nearest-pair bridge per remaining disconnected component).
    Inferred bonds are always plain single bonds and are explicitly marked as
    inferred.  Hydrogen-hydrogen bonds are never inferred, and a hydrogen is
    never given more than one bond.
    """

    if not isinstance(ligand, AllAtomSystem):
        raise TypeError("ligand must be an AllAtomSystem")
    if ligand.atom_count < 1:
        raise ValueError("ligand system must contain at least one atom")
    existing_bonds = _validate_existing_bonds(ligand)
    existing_pairs = {
        tuple(sorted((int(bond.atom_i), int(bond.atom_j))))
        for bond in existing_bonds
    }
    coordinates = _coordinates(ligand)
    components_before = len(
        _connected_components(ligand.atom_count, tuple(existing_pairs))
    )

    if existing_bonds and components_before == 1:
        renumbered_existing = tuple(
            replace(bond, index=index)
            for index, bond in enumerate(existing_bonds)
        )
        metadata = _bond_inference_metadata(
            bond_source="existing",
            inferred_count=0,
            bond_count=len(renumbered_existing),
            components_before=components_before,
            components_after=components_before,
        )
        updated = _updated_system(
            ligand,
            bonds=renumbered_existing,
            updates=_bond_inference_updates(
                bond_source="existing",
                inferred_count=0,
                bond_count=len(renumbered_existing),
            ),
            operation=BOND_INFERENCE_METHOD_ID,
        )
        return updated, metadata

    degree = [0] * ligand.atom_count
    for first, second in existing_pairs:
        degree[first] += 1
        degree[second] += 1

    inferred_pairs: set[tuple[int, int]] = set()
    # Heavy-atom pairs follow the original covalent-radius distance rule.
    for first in range(ligand.atom_count):
        first_element = ligand.atoms[first].element
        if _element_is_hydrogen(first_element):
            continue
        first_coordinate = coordinates[first]
        for second in range(first + 1, ligand.atom_count):
            second_element = ligand.atoms[second].element
            if _element_is_hydrogen(second_element):
                continue
            pair = (first, second)
            if pair in existing_pairs:
                continue
            second_coordinate = coordinates[second]
            distance = math.dist(first_coordinate, second_coordinate)
            threshold = _covalent_threshold(first_element, second_element)
            if _MIN_BOND_DISTANCE_ANGSTROM < distance <= threshold:
                inferred_pairs.add(pair)
                degree[first] += 1
                degree[second] += 1

    # An unbonded hydrogen gets at most one bond, to its nearest non-hydrogen
    # heavy atom within the covalent threshold.  Never infer H-H or add a
    # second bond to a hydrogen that already has a bond.
    for hydrogen in range(ligand.atom_count):
        hydrogen_element = ligand.atoms[hydrogen].element
        if not _element_is_hydrogen(hydrogen_element):
            continue
        if degree[hydrogen] >= 1:
            continue
        hydrogen_coordinate = coordinates[hydrogen]
        best_pair: tuple[int, int] | None = None
        best_distance = math.inf
        for other in range(ligand.atom_count):
            if other == hydrogen:
                continue
            other_element = ligand.atoms[other].element
            if _element_is_hydrogen(other_element):
                continue
            pair = tuple(sorted((hydrogen, other)))
            if pair in existing_pairs or pair in inferred_pairs:
                continue
            distance = math.dist(hydrogen_coordinate, coordinates[other])
            threshold = _covalent_threshold(hydrogen_element, other_element)
            if _MIN_BOND_DISTANCE_ANGSTROM < distance <= threshold:
                if distance < best_distance or (
                    distance == best_distance
                    and (best_pair is None or pair < best_pair)
                ):
                    best_distance = distance
                    best_pair = pair
        if best_pair is not None:
            inferred_pairs.add(best_pair)
            degree[best_pair[0]] += 1
            degree[best_pair[1]] += 1

    # If distance candidates did not connect every component, bridge the
    # closest remaining component pair (bounded to avoid absurd connections).
    all_pairs = set(existing_pairs) | inferred_pairs
    components = _connected_components(ligand.atom_count, tuple(all_pairs))
    while len(components) > 1:
        best_pair: tuple[int, int] | None = None
        best_distance = math.inf
        for first_index, first_component in enumerate(components):
            for second_component in components[first_index + 1 :]:
                for first in first_component:
                    for second in second_component:
                        pair = tuple(sorted((first, second)))
                        if pair in all_pairs:
                            continue
                        first_is_h = _element_is_hydrogen(
                            ligand.atoms[pair[0]].element
                        )
                        second_is_h = _element_is_hydrogen(
                            ligand.atoms[pair[1]].element
                        )
                        if first_is_h and second_is_h:
                            continue
                        if first_is_h and degree[pair[0]] >= 1:
                            continue
                        if second_is_h and degree[pair[1]] >= 1:
                            continue
                        distance = math.dist(
                            coordinates[pair[0]],
                            coordinates[pair[1]],
                        )
                        if distance < best_distance or (
                            distance == best_distance
                            and (best_pair is None or pair < best_pair)
                        ):
                            best_distance = distance
                            best_pair = pair
        if best_pair is None or best_distance > _MAX_BRIDGE_DISTANCE_ANGSTROM:
            raise ValueError(
                "cannot infer a connected ligand bond graph: disconnected "
                f"components remain with nearest atom distance "
                f"{best_distance:.3f} A (> {_MAX_BRIDGE_DISTANCE_ANGSTROM:.2f} A)"
            )
        inferred_pairs.add(best_pair)
        all_pairs.add(best_pair)
        degree[best_pair[0]] += 1
        degree[best_pair[1]] += 1
        components = _connected_components(ligand.atom_count, tuple(all_pairs))

    components_after = len(
        _connected_components(ligand.atom_count, tuple(all_pairs))
    )
    if components_after != 1:
        raise ValueError("inferred ligand bond graph is not connected")

    # Preserve existing bonds in input order; append inferred bonds sorted.
    bonds: list[Bond] = []
    for bond in existing_bonds:
        bonds.append(bond)
    bond_cls = molecular_types_for(ligand).Bond
    for first, second in sorted(inferred_pairs):
        bonds.append(
            bond_cls(
                index=len(bonds),
                atom_i=int(first),
                atom_j=int(second),
                order=1.0,
                aromatic=False,
                stereo="none",
                source="inferred_distance",
                metadata={
                    "bond_inference_method_id": BOND_INFERENCE_METHOD_ID,
                    "scientifically_validated": False,
                    "claim_safe": False,
                },
            )
        )
    renumbered = tuple(
        replace(bond, index=index) for index, bond in enumerate(bonds)
    )
    inferred_count = len(inferred_pairs)
    if inferred_count == 0:
        bond_source = "existing"
    elif not existing_bonds:
        bond_source = "inferred"
    else:
        bond_source = "existing_plus_inferred"
    metadata = _bond_inference_metadata(
        bond_source=bond_source,
        inferred_count=inferred_count,
        bond_count=len(renumbered),
        components_before=components_before,
        components_after=components_after,
    )
    updated = _updated_system(
        ligand,
        bonds=renumbered,
        updates=_bond_inference_updates(
            bond_source=bond_source,
            inferred_count=inferred_count,
            bond_count=len(renumbered),
        ),
        operation=BOND_INFERENCE_METHOD_ID,
    )
    return updated, metadata


def _load_rdkit() -> tuple[Any, Any, str]:
    from rdkit import Chem, rdBase  # type: ignore[import-not-found]
    from rdkit.Chem import AllChem  # type: ignore[import-not-found]

    return Chem, AllChem, str(getattr(rdBase, "rdkitVersion", "") or "")


def rdkit_available() -> bool:
    """Return whether the optional RDKit chemistry backend can be imported."""

    try:
        _load_rdkit()
    except Exception:
        return False
    return True


def _conserve_charges(
    raw_charges: Sequence[float],
    formal_charges: Sequence[int],
) -> tuple[float, ...]:
    if len(raw_charges) != len(formal_charges) or not raw_charges:
        raise ValueError("partial charge values are incomplete")
    target = float(sum(int(value) for value in formal_charges))
    charges = [float(value) for value in raw_charges]
    if any(not math.isfinite(value) for value in charges):
        raise ValueError("partial charge assignment produced non-finite values")
    residual = target - math.fsum(charges)
    correction_index = max(
        range(len(charges)),
        key=lambda index: (abs(charges[index]), -index),
    )
    charges[correction_index] += residual
    rounding = target - math.fsum(charges)
    charges[correction_index] += rounding
    if any(not math.isfinite(value) for value in charges):
        raise ValueError("partial charge assignment produced non-finite values")
    observed = math.fsum(charges)
    if not math.isclose(observed, target, rel_tol=0.0, abs_tol=1.0e-8):
        raise ValueError("partial charges do not conserve formal charge")
    return tuple(charges)


def _proxy_ligand_charges(
    system: AllAtomSystem,
) -> tuple[tuple[float, ...], tuple[int, ...], int]:
    formal_charges = [int(atom.formal_charge) for atom in system.atoms]
    adjacency: list[set[int]] = [set() for _ in range(system.atom_count)]
    for bond in system.bonds:
        first, second = int(bond.atom_i), int(bond.atom_j)
        if not (
            0 <= first < system.atom_count
            and 0 <= second < system.atom_count
        ):
            raise ValueError("ligand bond references an unknown atom")
        adjacency[first].add(second)
        adjacency[second].add(first)
    raw: list[float] = []
    for index, atom in enumerate(system.atoms):
        element = atom.element
        if element == "H":
            base = (
                0.10
                if any(
                    system.atoms[neighbour].element in _H_POLAR_ELEMENTS
                    for neighbour in adjacency[index]
                )
                else 0.0
            )
        else:
            base = float(_ELEMENT_BASELINE_CHARGE.get(element, 0.0))
        raw.append(base + float(atom.formal_charge))
    target = float(sum(formal_charges))
    residual = target - math.fsum(raw)
    delta = residual / len(raw)
    charges = [value + delta for value in raw]
    rounding = target - math.fsum(charges)
    correction_index = max(
        range(len(charges)),
        key=lambda index: (abs(charges[index]), -index),
    )
    charges[correction_index] += rounding
    if any(not math.isfinite(value) for value in charges):
        raise ValueError("proxy partial charge assignment produced non-finite values")
    observed = math.fsum(charges)
    if not math.isclose(observed, target, rel_tol=0.0, abs_tol=1.0e-8):
        raise ValueError("proxy partial charges do not conserve formal charge")
    return tuple(charges), tuple(formal_charges), 0


def _build_charged_system(
    system: AllAtomSystem,
    *,
    charges: Sequence[float],
    formal_charges: Sequence[int],
    method_id: str,
    extra_metadata: Mapping[str, Any],
    extra_atom_metadata: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[AllAtomSystem, str]:
    assignment_sha256 = _canonical_sha256(
        {
            "method_id": method_id,
            "role": "ligand",
            "formal_charges": [int(value) for value in formal_charges],
            "partial_charge_binary64_hex": [
                float(value).hex() for value in charges
            ],
        }
    )
    atoms: list[object] = []
    for index, (atom, charge, formal_charge) in enumerate(
        zip(system.atoms, charges, formal_charges, strict=True)
    ):
        atom_metadata = {
            **dict(atom.metadata),
            "partial_charge_method_id": method_id,
            "partial_charge_assignment_sha256": assignment_sha256,
            "partial_charge_scientifically_validated": False,
        }
        if extra_atom_metadata is not None:
            atom_metadata.update(dict(extra_atom_metadata[index]))
        atoms.append(
            replace(
                atom,
                formal_charge=int(formal_charge),
                partial_charge_e=float(charge),
                metadata=atom_metadata,
            )
        )
    updates = {
        "partial_charge_method_id": method_id,
        "partial_charge_assignment_sha256": assignment_sha256,
        "partial_charge_scientifically_validated": False,
        **dict(extra_metadata),
    }
    updated = _updated_system(
        system,
        atoms=tuple(atoms),
        updates=updates,
        operation=method_id,
    )
    return updated, assignment_sha256


def _rdkit_prepare(
    system: AllAtomSystem,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    Chem, AllChem, rdkit_version = _load_rdkit()
    coordinates = _coordinates(system)
    molecule = Chem.RWMol()
    conformer = Chem.Conformer(system.atom_count)
    for index, atom in enumerate(system.atoms):
        rd_atom = Chem.Atom(int(atom.atomic_number))
        rd_atom.SetFormalCharge(int(atom.formal_charge))
        rd_atom.SetIsAromatic(bool(atom.aromatic))
        molecule.AddAtom(rd_atom)
        x, y, z = coordinates[index]
        conformer.SetAtomPosition(index, (x, y, z))
    molecule.AddConformer(conformer, assignId=True)
    for bond in system.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if bool(bond.aromatic):
            bond_type = Chem.BondType.AROMATIC
        elif math.isclose(float(bond.order), 1.0, rel_tol=0.0, abs_tol=1.0e-6):
            bond_type = Chem.BondType.SINGLE
        elif math.isclose(float(bond.order), 2.0, rel_tol=0.0, abs_tol=1.0e-6):
            bond_type = Chem.BondType.DOUBLE
        elif math.isclose(float(bond.order), 3.0, rel_tol=0.0, abs_tol=1.0e-6):
            bond_type = Chem.BondType.TRIPLE
        elif math.isclose(float(bond.order), 1.5, rel_tol=0.0, abs_tol=1.0e-6):
            bond_type = Chem.BondType.AROMATIC
        else:
            raise ValueError(
                f"unsupported ligand bond order {bond.order!r} for RDKit"
            )
        molecule.AddBond(first, second, bond_type)
        if bool(bond.aromatic):
            rd_bond = molecule.GetBondBetweenAtoms(first, second)
            if rd_bond is not None:
                rd_bond.SetIsAromatic(True)
    mol = molecule.GetMol()
    Chem.SanitizeMol(mol)

    if mol.GetNumAtoms() != system.atom_count:
        raise ValueError("RDKit sanitization changed ligand atom count")
    rdkit_atoms = list(mol.GetAtoms())
    rdkit_bonds: dict[tuple[int, int], tuple[float, bool]] = {}
    for rd_bond in mol.GetBonds():
        first = int(rd_bond.GetBeginAtomIdx())
        second = int(rd_bond.GetEndAtomIdx())
        pair = tuple(sorted((first, second)))
        bond_type = rd_bond.GetBondType()
        if bond_type == Chem.BondType.SINGLE:
            order = 1.0
        elif bond_type == Chem.BondType.DOUBLE:
            order = 2.0
        elif bond_type == Chem.BondType.TRIPLE:
            order = 3.0
        elif bond_type == Chem.BondType.AROMATIC:
            order = 1.5
        else:
            order = float(rd_bond.GetBondTypeAsDouble())
            if not math.isfinite(order) or order <= 0.0:
                raise ValueError("RDKit produced an unsupported bond order")
        rdkit_bonds[pair] = (order, bool(rd_bond.GetIsAromatic()))
    existing_pairs = {
        tuple(sorted((int(bond.atom_i), int(bond.atom_j))))
        for bond in system.bonds
    }
    if set(rdkit_bonds) != existing_pairs:
        raise ValueError("RDKit sanitization changed the ligand bond graph")

    AllChem.ComputeGasteigerCharges(
        mol,
        nIter=RDKIT_GASTEIGER_ITERATIONS,
        throwOnParamFailure=True,
    )
    raw_charges: list[float] = []
    gasteiger_charges: list[float] = []
    gasteiger_h_charges: list[float] = []
    for rd_atom in rdkit_atoms:
        charge_value = float(rd_atom.GetProp("_GasteigerCharge"))
        hydrogen_charge_value = float(rd_atom.GetProp("_GasteigerHCharge"))
        if not (
            math.isfinite(charge_value)
            and math.isfinite(hydrogen_charge_value)
        ):
            raise ValueError("RDKit Gasteiger produced non-finite charges")
        gasteiger_charges.append(charge_value)
        gasteiger_h_charges.append(hydrogen_charge_value)
        raw_charges.append(charge_value + hydrogen_charge_value)

    formal_charges = [int(atom.formal_charge) for atom in system.atoms]
    charges = _conserve_charges(raw_charges, formal_charges)
    method_id = f"{RDKIT_GASTEIGER_METHOD_BASE_ID}/{rdkit_version}"

    new_bonds: list[Bond] = []
    changed_bond_orders = 0
    for bond in system.bonds:
        pair = tuple(sorted((int(bond.atom_i), int(bond.atom_j))))
        order, aromatic = rdkit_bonds[pair]
        if not math.isclose(float(bond.order), order, abs_tol=1.0e-6) or bool(
            bond.aromatic
        ) != aromatic:
            changed_bond_orders += 1
        new_bonds.append(
            replace(
                bond,
                order=float(order),
                aromatic=bool(aromatic),
                metadata={
                    **dict(bond.metadata),
                    "bond_order_source": "rdkit_sanitize",
                    "aromaticity_source": "rdkit_sanitize",
                },
            )
        )

    atoms: list[object] = []
    atom_extra: list[dict[str, Any]] = []
    for index, (atom, rd_atom) in enumerate(
        zip(system.atoms, rdkit_atoms, strict=True)
    ):
        if int(rd_atom.GetAtomicNum()) != int(atom.atomic_number):
            raise ValueError("RDKit sanitization changed ligand atom identity")
        aromatic = bool(rd_atom.GetIsAromatic())
        atoms.append(
            replace(
                atom,
                aromatic=aromatic,
                metadata={
                    **dict(atom.metadata),
                    "aromaticity_source": "rdkit_sanitize",
                    "_GasteigerCharge": float(gasteiger_charges[index]),
                    "_GasteigerHCharge": float(gasteiger_h_charges[index]),
                },
            )
        )
        atom_extra.append(
            {
                "aromaticity_source": "rdkit_sanitize",
                "_GasteigerCharge": float(gasteiger_charges[index]),
                "_GasteigerHCharge": float(gasteiger_h_charges[index]),
            }
        )

    # Rebuild the system with RDKit bond orders/aromaticity first, then attach
    # charges while preserving the same provenance operation list.
    perceived = replace(
        system,
        atoms=tuple(atoms),
        bonds=tuple(new_bonds),
        coordinates=clone_like(system.coordinates),
    )
    extra_metadata = {
        "used_rdkit": True,
        "rdkit_version": rdkit_version,
        "rdkit_sanitized": True,
        "rdkit_gasteiger_iterations": RDKIT_GASTEIGER_ITERATIONS,
        "bond_order_source": "rdkit_sanitize",
        "aromaticity_source": "rdkit_sanitize",
        "rdkit_changed_bond_order_count": changed_bond_orders,
        "fallback_reason": "",
    }
    charged, assignment_sha256 = _build_charged_system(
        perceived,
        charges=charges,
        formal_charges=formal_charges,
        method_id=method_id,
        extra_metadata=extra_metadata,
        extra_atom_metadata=atom_extra,
    )
    info = {
        "method_id": method_id,
        "role": "ligand",
        "atom_count": system.atom_count,
        "residue_rule_count": 0,
        "formal_charge_total": int(sum(formal_charges)),
        "partial_charge_sum": float(math.fsum(charges)),
        "partial_charge_assignment_sha256": assignment_sha256,
        "used_rdkit": True,
        "rdkit_version": rdkit_version,
        "rdkit_sanitized": True,
        "rdkit_gasteiger_iterations": RDKIT_GASTEIGER_ITERATIONS,
        "bond_order_source": "rdkit_sanitize",
        "aromaticity_source": "rdkit_sanitize",
        "rdkit_changed_bond_order_count": changed_bond_orders,
        "fallback_reason": "",
        "scientifically_validated": False,
        "claim_safe": False,
        "description": (
            "unvalidated RDKit-sanitized Gasteiger 12-iteration partial "
            "charges with residual formal-charge conservation; not a "
            "calibrated force field and not a scientific validation claim"
        ),
    }
    return charged, info


def prepare_ligand_chemistry(
    ligand: AllAtomSystem,
    *,
    bond_info: Mapping[str, Any] | None = None,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Prepare ligand topology and complete finite partial charges.

    The optional RDKit path is attempted first (sanitize + Gasteiger charges).
    Any missing dependency, sanitization error or charge failure falls back
    deterministically to the pure-Python element-aware proxy charges.  Input
    systems are never mutated.
    """

    if not isinstance(ligand, AllAtomSystem):
        raise TypeError("ligand must be an AllAtomSystem")
    if bond_info is None:
        prepared, inferred_info = infer_ligand_bonds(ligand)
        bond_info = inferred_info
    else:
        prepared = ligand
        if any(atom.index != index for index, atom in enumerate(prepared.atoms)):
            raise ValueError("ligand atom indices must be contiguous from zero")
    try:
        charged, info = _rdkit_prepare(prepared)
    except Exception as exc:  # optional dependency fails closed to fallback
        reason = f"{type(exc).__name__}: {exc}"
        charges, formal_charges, residue_rule_count = _proxy_ligand_charges(
            prepared
        )
        method_id = PROXY_CHARGE_METHOD_ID
        charged, assignment_sha256 = _build_charged_system(
            prepared,
            charges=charges,
            formal_charges=formal_charges,
            method_id=method_id,
            extra_metadata={
                "used_rdkit": False,
                "rdkit_version": "",
                "rdkit_sanitized": False,
                "rdkit_gasteiger_iterations": RDKIT_GASTEIGER_ITERATIONS,
                "bond_order_source": "input_or_inferred_single_preserved",
                "aromaticity_source": "input_preserved",
                "fallback_reason": reason,
            },
        )
        info = {
            "method_id": method_id,
            "role": "ligand",
            "atom_count": prepared.atom_count,
            "residue_rule_count": residue_rule_count,
            "formal_charge_total": int(sum(formal_charges)),
            "partial_charge_sum": float(math.fsum(charges)),
            "partial_charge_assignment_sha256": assignment_sha256,
            "used_rdkit": False,
            "rdkit_version": "",
            "rdkit_sanitized": False,
            "rdkit_gasteiger_iterations": RDKIT_GASTEIGER_ITERATIONS,
            "bond_order_source": "input_or_inferred_single_preserved",
            "aromaticity_source": "input_preserved",
            "fallback_reason": reason,
            "scientifically_validated": False,
            "claim_safe": False,
            "description": (
                "unvalidated deterministic element-aware proxy partial "
                "charges for ligand; RDKit path unavailable or failed; not "
                "a calibrated force field and not a chemistry validation claim"
            ),
        }
    info = {
        **info,
        "bond_inference": dict(bond_info),
        "chemically_validated": False,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    return charged, info


__all__ = [
    "BOND_INFERENCE_METHOD_ID",
    "PROXY_CHARGE_METHOD_ID",
    "RDKIT_GASTEIGER_METHOD_BASE_ID",
    "infer_ligand_bonds",
    "prepare_ligand_chemistry",
    "rdkit_available",
]


_OPTIONAL_PROTONATION_EXPORTS = frozenset(
    {
        "add_ligand_hydrogens",
        "add_receptor_polar_hydrogens",
        "assign_protonated_polar_charges",
        "perceive_ligand_bond_orders",
        "protonate_docking_systems",
    }
)


def __getattr__(name: str) -> Any:
    """Lazily expose the optional Stage 7 protonation helpers.

    Existing ligand preparation defaults are intentionally unchanged; callers
    that need explicit-H protonation may import it from this module or from
    ``betelgeuze_app.docking_protonation`` directly.
    """

    if name in _OPTIONAL_PROTONATION_EXPORTS:
        from . import docking_protonation

        return getattr(docking_protonation, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
