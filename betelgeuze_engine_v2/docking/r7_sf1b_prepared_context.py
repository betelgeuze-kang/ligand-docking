"""SF-1B prepared-artifact -> AllAtomSystem and authenticated common context.

This module consumes SF-1A prepared records (in-memory or persisted
preparation artifacts) and produces the SF-1B context objects:

* AllAtomSystem conversion for prepared ligand and common receptor,
* authenticated common context artifact (digest-bound, no scores),
* candidate proposal identity binding,
* worker-request serialization dry-run validation.

No scorer call, no NativeScorerV1 import, no DockingProposal fingerprint is
created in SF-1A.  In SF-1B the proposal fingerprint is created once per bound
set and bound per candidate together with the authenticated context digest.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

import torch

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.molecular.models import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
)
from betelgeuze_engine_v2.molecular.serialization import canonical_system_sha256

CONTEXT_CONTRACT = "r7-sf1b-prepared-context/1.1.0"
CONVERSION_CONTRACT = "r7-sf1b-prepared-all-atom-conversion/1.0.0"
PROPOSAL_BINDING_CONTRACT = "r7-sf1b-candidate-proposal-binding/1.0.0"
DRY_RUN_CONTRACT = "r7-sf1b-worker-serialization-dry-run/1.0.0"
SF1B_APPROVAL_STATUS = "HOLD"

INVALID_CONTEXT_INPUT = "SF1B_CONTEXT_INPUT_INVALID"
CONVERSION_MISMATCH = "SF1B_CONVERSION_MISMATCH"
BINDING_MISMATCH = "SF1B_BINDING_MISMATCH"
SERIALIZATION_INVALID = "SF1B_WORKER_SERIALIZATION_INVALID"

_FORBIDDEN_REQUEST_KEYS = frozenset(
    {
        "score",
        "scores",
        "total_score",
        "parent_score",
        "inherited_score",
        "native_score",
        "score_terms",
        "terms",
    }
)


class SF1BContextError(ValueError):
    """Fail-closed SF-1B preparation context error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _sha(value: object) -> str:
    return prep._canonical_sha256(value)


_BOND_ORDER_NAMES = {1.0: "SINGLE", 1.5: "AROMATIC", 2.0: "DOUBLE", 3.0: "TRIPLE"}


def _system_positions(system: AllAtomSystem) -> tuple[tuple[float, float, float], ...]:
    if system.model_count < 1:
        raise SF1BContextError(CONVERSION_MISMATCH, "system has no coordinate model")
    rows = system.coordinates[0].detach().cpu().tolist()
    if len(rows) != len(system.atoms):
        raise SF1BContextError(CONVERSION_MISMATCH, "system coordinate count mismatch")
    positions: list[tuple[float, float, float]] = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            raise SF1BContextError(CONVERSION_MISMATCH, "system coordinate row invalid")
        values = (float(row[0]), float(row[1]), float(row[2]))
        if not all(math.isfinite(value) for value in values):
            raise SF1BContextError(CONVERSION_MISMATCH, "system coordinate non-finite")
        positions.append(values)
    return tuple(positions)


def _system_topology_sha256(system: AllAtomSystem) -> str:
    atoms = []
    for position, atom in enumerate(system.atoms):
        if int(atom.index) != position:
            raise SF1BContextError(
                CONVERSION_MISMATCH, "system atom index order is not canonical"
            )
        atoms.append(
            {
                "index": int(atom.index),
                "element": str(atom.element).upper(),
                "formal_charge": int(atom.formal_charge),
            }
        )
    bonds = []
    atom_count = len(atoms)
    for bond in system.bonds:
        begin = int(bond.atom_i)
        end = int(bond.atom_j)
        if begin == end or not (0 <= begin < atom_count) or not (0 <= end < atom_count):
            raise SF1BContextError(CONVERSION_MISMATCH, "system bond indices invalid")
        order = float(bond.order)
        name = _BOND_ORDER_NAMES.get(order)
        if name is None:
            raise SF1BContextError(
                CONVERSION_MISMATCH, f"unsupported system bond order {order}"
            )
        bonds.append(
            {
                "begin": min(begin, end),
                "end": max(begin, end),
                "order": name,
                "aromatic": bool(bond.aromatic),
            }
        )
    bonds.sort(key=lambda row: (row["begin"], row["end"]))
    return prep._canonical_sha256(
        {"contract": prep.TOPOLOGY_CONTRACT, "atoms": atoms, "bonds": bonds}
    )


def _system_charge_sha256(system: AllAtomSystem) -> str:
    return prep._charge_sha256([int(atom.formal_charge) for atom in system.atoms])


def _verify_system_identity(
    system: AllAtomSystem,
    *,
    label: str,
    expected_atom_count: int,
    expected_atom_order: Sequence[str],
    expected_topology_sha256: str,
    expected_coordinate_sha256: str,
    expected_formal_charges: Sequence[int],
    expected_source_id: str,
    expected_charge_sha256: str | None = None,
) -> None:
    if system.atom_count != expected_atom_count:
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} atom count mismatch"
        )
    elements = tuple(str(atom.element).upper() for atom in system.atoms)
    if elements != tuple(expected_atom_order):
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} atom order mismatch"
        )
    charges = tuple(int(atom.formal_charge) for atom in system.atoms)
    if charges != tuple(expected_formal_charges):
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} formal charge mismatch"
        )
    if (
        expected_charge_sha256 is not None
        and _system_charge_sha256(system) != expected_charge_sha256
    ):
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} charge digest mismatch"
        )
    if _system_topology_sha256(system) != expected_topology_sha256:
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} topology digest mismatch"
        )
    if prep._coordinates_digest(_system_positions(system)) != expected_coordinate_sha256:
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} coordinate digest mismatch"
        )
    if system.coordinate_unit != "angstrom":
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} coordinate unit mismatch"
        )
    provenance = system.provenance
    if provenance.source_id != expected_source_id:
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} provenance source_id mismatch"
        )
    if provenance.source_sha256 != expected_coordinate_sha256:
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} provenance source digest mismatch"
        )
    if system.metadata.get("conversion_contract") != CONVERSION_CONTRACT:
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} conversion contract mismatch"
        )


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SF1BContextError(INVALID_CONTEXT_INPUT, f"{name} must be text")
    return value


def _positions(molecule: Any) -> tuple[tuple[float, float, float], ...]:
    if molecule.GetNumConformers() < 1:
        raise SF1BContextError(CONVERSION_MISMATCH, "molecule has no conformer")
    conf = molecule.GetConformer(0)
    return tuple(
        (
            float(conf.GetAtomPosition(index).x),
            float(conf.GetAtomPosition(index).y),
            float(conf.GetAtomPosition(index).z),
        )
        for index in range(molecule.GetNumAtoms())
    )


def _residue_key(atom: Any) -> tuple[str, int, str, str]:
    info = atom.GetPDBResidueInfo()
    if info is not None:
        return (
            str(info.GetChainId()),
            int(info.GetResidueNumber()),
            str(info.GetInsertionCode()).strip(),
            str(info.GetResidueName()).strip() or "UNK",
        )
    return ("L", 1, "", "LIG")


def _atom_name(atom: Any, element: str, index: int) -> str:
    info = atom.GetPDBResidueInfo()
    name = str(info.GetName()).strip() if info is not None else ""
    return name or f"{element}{index + 1}"


def _rdkit_residue_identity_rows(molecule: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, atom in enumerate(molecule.GetAtoms()):
        chain, sequence, insertion, residue = _residue_key(atom)
        rows.append(
            {
                "index": index,
                "chain": chain,
                "sequence": sequence,
                "insertion": insertion,
                "residue": residue,
                "atom_name": _atom_name(atom, str(atom.GetSymbol()), index),
            }
        )
    return rows


def _system_residue_identity_rows(system: AllAtomSystem) -> list[dict[str, Any]]:
    chains = {int(chain.index): chain for chain in system.chains}
    residues = {int(residue.index): residue for residue in system.residues}
    rows: list[dict[str, Any]] = []
    for atom in system.atoms:
        residue = residues.get(int(atom.residue_index))
        if residue is None:
            raise SF1BContextError(CONVERSION_MISMATCH, "system atom residue missing")
        chain = chains.get(int(residue.chain_index))
        if chain is None:
            raise SF1BContextError(CONVERSION_MISMATCH, "system residue chain missing")
        rows.append(
            {
                "index": int(atom.index),
                "chain": str(chain.chain_id),
                "sequence": int(residue.sequence_number),
                "insertion": str(residue.insertion_code).strip(),
                "residue": str(residue.name).strip() or "UNK",
                "atom_name": str(atom.name).strip(),
            }
        )
    return rows


def rdkit_molecule_to_all_atom_system(
    molecule: Any,
    *,
    system_id: str,
    provenance: StructureProvenance,
    residue_name: str = "LIG",
    chain_id: str = "L",
    hetero: bool = True,
) -> AllAtomSystem:
    """Convert one RDKit Mol (with conformer) to canonical AllAtomSystem.

    Atom order is preserved 1:1 with the RDKit molecule.  Residue grouping
    follows PDB residue info when present, otherwise one residue is used.
    """

    _text(system_id, "system_id")
    if not isinstance(provenance, StructureProvenance):
        raise SF1BContextError(INVALID_CONTEXT_INPUT, "provenance must be StructureProvenance")
    n_atoms = int(molecule.GetNumAtoms())
    if n_atoms < 1:
        raise SF1BContextError(CONVERSION_MISMATCH, "molecule has no atoms")
    positions = _positions(molecule)
    atoms: list[Atom] = []
    residue_order: list[tuple[str, int, str, str]] = []
    residue_atoms: dict[tuple[str, int, str, str], list[int]] = {}
    residue_has_pdb: dict[tuple[str, int, str, str], bool] = {}
    atom_residue_index: list[int] = []
    for index, atom in enumerate(molecule.GetAtoms()):
        key = _residue_key(atom)
        if key not in residue_atoms:
            residue_order.append(key)
            residue_atoms[key] = []
            residue_has_pdb[key] = False
        residue_has_pdb[key] = residue_has_pdb[key] or (
            atom.GetPDBResidueInfo() is not None
        )
        residue_index = residue_order.index(key)
        residue_atoms[key].append(index)
        atom_residue_index.append(residue_index)
        element = atom.GetSymbol()
        atoms.append(
            Atom(
                index=index,
                name=_atom_name(atom, element, index),
                element=element,
                atomic_number=int(atom.GetAtomicNum()),
                residue_index=residue_index,
                formal_charge=int(atom.GetFormalCharge()),
                aromatic=bool(atom.GetIsAromatic()),
            )
        )
    residues: list[Residue] = []
    chain_residues: dict[str, list[int]] = {}
    for index, key in enumerate(residue_order):
        chain, sequence, insertion, name = key
        residues.append(
            Residue(
                index=index,
                name=name if residue_has_pdb[key] else residue_name,
                chain_index=0,
                sequence_number=sequence,
                atom_indices=tuple(residue_atoms[key]),
                insertion_code=insertion,
                entity_type="non-polymer" if hetero else "polymer",
                hetero=hetero,
            )
        )
        chain_residues.setdefault(chain, []).append(index)
    chains = tuple(
        Chain(index=index, chain_id=chain, residue_indices=tuple(indices))
        for index, (chain, indices) in enumerate(chain_residues.items())
    )
    bonds: list[Bond] = []
    for index, bond in enumerate(molecule.GetBonds()):
        first, second = sorted(
            (int(bond.GetBeginAtomIdx()), int(bond.GetEndAtomIdx()))
        )
        bonds.append(
            Bond(
                index=index,
                atom_i=first,
                atom_j=second,
                order=float(bond.GetBondTypeAsDouble()),
                aromatic=bool(bond.GetIsAromatic()),
                source="r7_sf1b_prepared_conversion",
            )
        )
    coordinates = torch.tensor(
        [positions], dtype=torch.float64, device="cpu"
    )
    return AllAtomSystem(
        system_id=system_id,
        atoms=tuple(atoms),
        bonds=tuple(bonds),
        residues=tuple(residues),
        chains=chains,
        coordinates=coordinates,
        provenance=provenance,
        coordinate_unit="angstrom",
        metadata={"conversion_contract": CONVERSION_CONTRACT},
    )


def prepared_ligand_to_all_atom_system(
    record: prep.PreparedLigandRecord,
) -> AllAtomSystem:
    """Validate one SF-1A prepared ligand record and convert it."""

    if not isinstance(record, prep.PreparedLigandRecord):
        raise SF1BContextError(INVALID_CONTEXT_INPUT, "record must be PreparedLigandRecord")
    prep.verify_prepared_ligand(record)
    molecule = record.molecule
    if int(molecule.GetNumAtoms()) != record.atom_count:
        raise SF1BContextError(CONVERSION_MISMATCH, "prepared atom count mismatch")
    element_order = tuple(
        str(atom.GetSymbol()).upper() for atom in molecule.GetAtoms()
    )
    if element_order != tuple(record.atom_order):
        raise SF1BContextError(CONVERSION_MISMATCH, "prepared atom order mismatch")
    positions = _positions(molecule)
    if prep._coordinates_digest(positions) != record.prepared_coordinate_sha256:
        raise SF1BContextError(CONVERSION_MISMATCH, "prepared coordinate digest mismatch")
    provenance = StructureProvenance(
        source_format="sf1a_prepared_ligand",
        source_id=record.candidate_id,
        source_sha256=record.prepared_coordinate_sha256,
        parser_name="r7_sf1b_prepared_context",
        parser_version=prep.PREPARATION_CONTRACT,
        operations=("sf1a_prepared_artifact_to_all_atom_system",),
        parent_sha256=(record.topology_sha256, record.casf_file_sha256),
        source_digest_verified=True,
        transformation_chain_verified=True,
        chemistry_validated=False,
        scientifically_validated=False,
        product_qualified=False,
        metadata={
            "preparation_contract": prep.PREPARATION_CONTRACT,
            "conversion_contract": CONVERSION_CONTRACT,
        },
    )
    return rdkit_molecule_to_all_atom_system(
        molecule,
        system_id=f"sf1b-ligand-{record.candidate_id}-{record.topology_sha256[:16]}",
        provenance=provenance,
        residue_name="LIG",
        chain_id="L",
        hetero=True,
    )


def receptor_to_all_atom_system(record: prep.ReceptorRecord) -> AllAtomSystem:
    """Validate one SF-1A receptor record and convert it."""

    if not isinstance(record, prep.ReceptorRecord):
        raise SF1BContextError(INVALID_CONTEXT_INPUT, "record must be ReceptorRecord")
    prep.verify_receptor_record(record)
    molecule = record.molecule
    if int(molecule.GetNumAtoms()) != record.receptor_atom_count:
        raise SF1BContextError(CONVERSION_MISMATCH, "receptor atom count mismatch")
    positions = _positions(molecule)
    if prep._coordinates_digest(positions) != record.receptor_coordinates_sha256:
        raise SF1BContextError(CONVERSION_MISMATCH, "receptor coordinate digest mismatch")
    provenance = StructureProvenance(
        source_format="sf1a_prepared_receptor",
        source_id=record.target_id,
        source_sha256=record.receptor_coordinates_sha256,
        parser_name="r7_sf1b_prepared_context",
        parser_version=prep.PREPARATION_CONTRACT,
        operations=("sf1a_prepared_receptor_to_all_atom_system",),
        parent_sha256=(record.receptor_topology_sha256, record.receptor_system_sha256),
        source_digest_verified=True,
        transformation_chain_verified=True,
    )
    return rdkit_molecule_to_all_atom_system(
        molecule,
        system_id=f"sf1b-receptor-{record.target_id}-{record.receptor_system_sha256[:16]}",
        provenance=provenance,
        residue_name="REC",
        chain_id="R",
        hetero=False,
    )


@dataclass(frozen=True, slots=True)
class AuthenticatedContext:
    """Digest-bound SF-1B common context (no scores, no proposal fingerprint)."""

    contract: str
    target_id: str
    receptor_system_sha256: str
    receptor_coordinates_sha256: str
    pocket_definition_sha256: str
    reference_sha256: str
    common_target_sha256: str
    bound_set_digest_sha256: str
    candidate_bindings: tuple[tuple[str, str, str], ...]
    receptor_identity_sha256: str
    ligand_system_sha256: tuple[tuple[str, str], ...]
    reference_coordinates_sha256: str
    reference_identity_sha256: str
    artifact_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "receptor_system_sha256": self.receptor_system_sha256,
            "receptor_coordinates_sha256": self.receptor_coordinates_sha256,
            "pocket_definition_sha256": self.pocket_definition_sha256,
            "reference_sha256": self.reference_sha256,
            "reference_coordinates_sha256": self.reference_coordinates_sha256,
            "reference_identity_sha256": self.reference_identity_sha256,
            "common_target_sha256": self.common_target_sha256,
            "bound_set_digest_sha256": self.bound_set_digest_sha256,
            "candidate_bindings": [
                [cid, topology, charge]
                for cid, topology, charge in self.candidate_bindings
            ],
            "receptor_identity_sha256": self.receptor_identity_sha256,
            "ligand_system_sha256": [
                [cid, sha] for cid, sha in self.ligand_system_sha256
            ],
            "artifact_sha256": self.artifact_sha256,
        }


def _molecule_has_pdb_residue_info(molecule: Any) -> bool:
    return any(atom.GetPDBResidueInfo() is not None for atom in molecule.GetAtoms())


def _verify_residue_identity(
    system: AllAtomSystem, molecule: Any, *, label: str
) -> None:
    """Compare residue/chain/atom identity when the molecule carries PDB info."""

    if not _molecule_has_pdb_residue_info(molecule):
        return
    if _system_residue_identity_rows(system) != _rdkit_residue_identity_rows(molecule):
        raise SF1BContextError(
            CONVERSION_MISMATCH, f"{label} residue/chain/atom identity mismatch"
        )


def build_authenticated_context(
    *,
    bound: prep.BoundPreparationSet,
    receptor_system: AllAtomSystem,
    ligand_systems: Mapping[str, AllAtomSystem],
    reference_system: AllAtomSystem,
    reference_coordinates_sha256: str,
) -> AuthenticatedContext:
    """Build the SF-1B common context artifact from a bound preparation set.

    Every supplied system is re-verified against the bound preparation records:
    atom order/element identity, formal charges, topology digest, float64
    coordinate digest, provenance source identity and residue identity.  A system
    with the same atom count but different provenance is rejected.
    """

    if not isinstance(bound, prep.BoundPreparationSet):
        raise SF1BContextError(INVALID_CONTEXT_INPUT, "bound must be BoundPreparationSet")
    if bound.contract != prep.BOUND_SET_CONTRACT or bound.target_id != prep.TARGET_ID:
        raise SF1BContextError(BINDING_MISMATCH, "bound set contract/target mismatch")
    try:
        prep.verify_common_target(bound.common_target)
        prep.docking_proposal_fingerprint(bound)
    except prep.PreparationError as exc:
        raise SF1BContextError(
            BINDING_MISMATCH, f"bound preparation set invalid: {exc}"
        ) from exc
    if not isinstance(receptor_system, AllAtomSystem):
        raise SF1BContextError(INVALID_CONTEXT_INPUT, "receptor_system must be AllAtomSystem")
    if not isinstance(reference_system, AllAtomSystem):
        raise SF1BContextError(INVALID_CONTEXT_INPUT, "reference_system must be AllAtomSystem")
    candidate_ids = tuple(candidate.candidate_id for candidate in bound.candidates)
    if set(ligand_systems) != set(candidate_ids):
        raise SF1BContextError(
            BINDING_MISMATCH, "ligand_systems keys do not match bound candidates"
        )

    receptor = bound.common_target.receptor
    _verify_system_identity(
        receptor_system,
        label="receptor",
        expected_atom_count=receptor.receptor_atom_count,
        expected_atom_order=receptor.receptor_atom_order,
        expected_topology_sha256=receptor.receptor_topology_sha256,
        expected_coordinate_sha256=receptor.receptor_coordinates_sha256,
        expected_formal_charges=prep._formal_charges(receptor.molecule),
        expected_source_id=receptor.target_id,
    )
    _verify_residue_identity(receptor_system, receptor.molecule, label="receptor")
    receptor_identity_sha = canonical_system_sha256(receptor_system)

    reference = bound.common_target.reference
    if int(reference_system.atom_count) != int(reference.atom_count):
        raise SF1BContextError(
            CONVERSION_MISMATCH, "reference system atom count differs from bound reference"
        )
    if reference_system.coordinate_unit != "angstrom":
        raise SF1BContextError(CONVERSION_MISMATCH, "reference coordinate unit mismatch")
    if reference_system.provenance.source_id != reference.ligand_key:
        raise SF1BContextError(
            BINDING_MISMATCH, "reference system provenance ligand_key mismatch"
        )
    if reference_system.provenance.source_sha256 != reference_coordinates_sha256:
        raise SF1BContextError(
            CONVERSION_MISMATCH, "reference provenance coordinate digest mismatch"
        )
    reference_positions = _system_positions(reference_system)
    actual_reference_coordinates_sha256 = prep._coordinates_digest(reference_positions)
    if actual_reference_coordinates_sha256 != reference_coordinates_sha256:
        raise SF1BContextError(
            CONVERSION_MISMATCH, "reference coordinate digest mismatch"
        )
    reference_identity_sha = canonical_system_sha256(reference_system)

    bindings: list[tuple[str, str, str]] = []
    ligand_identity: list[tuple[str, str]] = []
    for candidate, binding in zip(bound.candidates, bound.bindings, strict=True):
        if candidate.candidate_id != binding.candidate_id:
            raise SF1BContextError(BINDING_MISMATCH, "candidate/binding id mismatch")
        system = ligand_systems.get(candidate.candidate_id)
        if not isinstance(system, AllAtomSystem):
            raise SF1BContextError(
                BINDING_MISMATCH,
                f"missing ligand system for {candidate.candidate_id}",
            )
        _verify_system_identity(
            system,
            label=f"ligand {candidate.candidate_id}",
            expected_atom_count=candidate.atom_count,
            expected_atom_order=candidate.atom_order,
            expected_topology_sha256=candidate.topology_sha256,
            expected_coordinate_sha256=candidate.prepared_coordinate_sha256,
            expected_formal_charges=candidate.formal_charges,
            expected_source_id=candidate.candidate_id,
            expected_charge_sha256=candidate.charge_sha256,
        )
        bindings.append(
            (candidate.candidate_id, binding.topology_sha256, binding.charge_sha256)
        )
        ligand_identity.append(
            (candidate.candidate_id, canonical_system_sha256(system))
        )
    artifact = {
        "contract": CONTEXT_CONTRACT,
        "target_id": bound.target_id,
        "receptor_system_id": receptor_system.system_id,
        "receptor_coordinates_sha256": bound.common_target.receptor.receptor_coordinates_sha256,
        "pocket_definition_sha256": bound.common_target.receptor.pocket_definition_sha256,
        "reference_sha256": bound.common_target.reference_sha256,
        "reference_coordinates_sha256": reference_coordinates_sha256,
        "reference_identity_sha256": reference_identity_sha,
        "common_target_sha256": bound.common_target.target_contract_sha256,
        "bound_set_digest_sha256": bound.digest_sha256,
        "candidate_bindings": [list(item) for item in bindings],
        "receptor_identity_sha256": receptor_identity_sha,
        "ligand_system_sha256": [list(item) for item in ligand_identity],
    }
    artifact_sha = _sha(artifact)
    return AuthenticatedContext(
        contract=CONTEXT_CONTRACT,
        target_id=bound.target_id,
        receptor_system_sha256=bound.common_target.receptor.receptor_system_sha256,
        receptor_coordinates_sha256=bound.common_target.receptor.receptor_coordinates_sha256,
        pocket_definition_sha256=bound.common_target.receptor.pocket_definition_sha256,
        reference_sha256=bound.common_target.reference_sha256,
        common_target_sha256=bound.common_target.target_contract_sha256,
        bound_set_digest_sha256=bound.digest_sha256,
        candidate_bindings=tuple(bindings),
        receptor_identity_sha256=receptor_identity_sha,
        ligand_system_sha256=tuple(ligand_identity),
        reference_coordinates_sha256=reference_coordinates_sha256,
        reference_identity_sha256=reference_identity_sha,
        artifact_sha256=artifact_sha,
    )


def candidate_proposal_identities(
    *,
    bound: prep.BoundPreparationSet,
    context: AuthenticatedContext,
) -> dict[str, str]:
    """Create each candidate's SF-1B proposal identity.

    The bound-set ``docking_proposal_fingerprint`` is created here for the first
    time (never in SF-1A).  Each candidate receives a stable identity binding
    the fingerprint, context digest, candidate id and topology/charge digests.
    """

    if not isinstance(context, AuthenticatedContext):
        raise SF1BContextError(INVALID_CONTEXT_INPUT, "context must be AuthenticatedContext")
    if context.bound_set_digest_sha256 != bound.digest_sha256:
        raise SF1BContextError(BINDING_MISMATCH, "context/bound set digest mismatch")
    fingerprint = prep.docking_proposal_fingerprint(bound)
    identities: dict[str, str] = {}
    for candidate, binding, (cid, topology, charge) in zip(
        bound.candidates, bound.bindings, context.candidate_bindings, strict=True
    ):
        if candidate.candidate_id != cid:
            raise SF1BContextError(BINDING_MISMATCH, "candidate order mismatch")
        identities[candidate.candidate_id] = _sha(
            {
                "contract": PROPOSAL_BINDING_CONTRACT,
                "candidate_id": candidate.candidate_id,
                "docking_proposal_fingerprint_sha256": fingerprint,
                "authenticated_context_sha256": context.artifact_sha256,
                "topology_sha256": topology,
                "charge_sha256": charge,
                "prepared_ligand_sha256": candidate.prepared_coordinate_sha256,
                "atom_count": binding.atom_count,
                "heavy_atom_count": binding.heavy_atom_count,
            }
        )
    if tuple(identities) != tuple(item[0] for item in context.candidate_bindings):
        raise SF1BContextError(BINDING_MISMATCH, "candidate identity order mismatch")
    return identities


def _reject_forbidden_keys(value: object, path: str = "$") -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if str(key).lower() in _FORBIDDEN_REQUEST_KEYS:
                raise SF1BContextError(
                    SERIALIZATION_INVALID,
                    f"scoring field is forbidden in SF-1B worker request: {path}.{key}",
                )
            _reject_forbidden_keys(child, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _reject_forbidden_keys(child, f"{path}[{index}]")
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise SF1BContextError(
                SERIALIZATION_INVALID, f"non-finite number at {path}"
            )


def dry_run_worker_serialization(
    payload_builder: Callable[[], Mapping[str, Any]],
    *,
    expected_candidates: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Serialize and validate a worker request without invoking any scorer.

    ``payload_builder`` is called once and must return a strict-JSON mapping
    with the SF-1B dry-run contract.  No scoring fields may be present.
    """

    if not callable(payload_builder):
        raise SF1BContextError(INVALID_CONTEXT_INPUT, "payload_builder must be callable")
    payload = payload_builder()
    if not isinstance(payload, Mapping):
        raise SF1BContextError(SERIALIZATION_INVALID, "payload must be a mapping")
    _reject_forbidden_keys(payload)
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    roundtrip = json.loads(text)
    if roundtrip != dict(payload):
        raise SF1BContextError(SERIALIZATION_INVALID, "payload JSON roundtrip mismatch")
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise SF1BContextError(SERIALIZATION_INVALID, "payload must list candidates")
    ids = []
    for row in candidates:
        if not isinstance(row, Mapping):
            raise SF1BContextError(SERIALIZATION_INVALID, "candidate row must be a mapping")
        cid = row.get("candidate_id")
        if not isinstance(cid, str) or not cid.strip():
            raise SF1BContextError(SERIALIZATION_INVALID, "candidate_id required")
        proposal = row.get("proposal_identity_sha256")
        if not isinstance(proposal, str) or len(proposal) != 64:
            raise SF1BContextError(
                SERIALIZATION_INVALID, f"proposal identity missing for {cid}"
            )
        ids.append(cid)
    if len(set(ids)) != len(ids):
        raise SF1BContextError(SERIALIZATION_INVALID, "duplicate candidate ids")
    if expected_candidates is not None and tuple(ids) != tuple(expected_candidates):
        raise SF1BContextError(
            SERIALIZATION_INVALID, "candidate set/order mismatch in worker request"
        )
    return {
        "contract": DRY_RUN_CONTRACT,
        "candidate_ids": ids,
        "request_sha256": prep._canonical_sha256(roundtrip),
        "serialized_bytes": len(text.encode("utf-8")),
        "scorer_called": False,
        "evaluator_calls": 0,
    }


__all__ = [
    "CONTEXT_CONTRACT",
    "CONVERSION_CONTRACT",
    "PROPOSAL_BINDING_CONTRACT",
    "DRY_RUN_CONTRACT",
    "SF1B_APPROVAL_STATUS",
    "SF1BContextError",
    "AuthenticatedContext",
    "rdkit_molecule_to_all_atom_system",
    "prepared_ligand_to_all_atom_system",
    "receptor_to_all_atom_system",
    "build_authenticated_context",
    "candidate_proposal_identities",
    "dry_run_worker_serialization",
]
