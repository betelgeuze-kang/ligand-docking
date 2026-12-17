"""Independent Wave-10 QA fixtures: synthetic molecules and records only.

Every molecule used by the Wave-10 independent tests is built in memory from
synthetic SMILES or explicitly assigned synthetic PDB residue metadata.  No
real CASF file is opened, no scorer is imported, and no docking/minimization
search is run.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b
from betelgeuze_engine_v2.molecular.models import AllAtomSystem, StructureProvenance

REPO_ROOT = Path(__file__).resolve().parents[2]
CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
SYNTHETIC_SHA = "a" * 64


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def embed_ligand(smiles: str, seed: int) -> Any:
    molecule = Chem.AddHs(Chem.MolFromSmiles(smiles))
    assert molecule is not None
    assert AllChem.EmbedMolecule(molecule, randomSeed=seed) == 0
    AllChem.MMFFOptimizeMolecule(molecule)
    return molecule


def make_candidate_record(
    candidate_id: str, molecule: Any, *, casf_sha: str | None = None
) -> prep.CASFCandidateRecord:
    hydrogens = sum(1 for atom in molecule.GetAtoms() if atom.GetAtomicNum() == 1)
    heavies = molecule.GetNumAtoms() - hydrogens
    return prep.CASFCandidateRecord(
        candidate_id=candidate_id,
        target_id="1gpk",
        molecule=molecule,
        rev7_mapping_sha256=prep.APPROVED_REV7_MAPPING_SHAS[candidate_id],
        casf_file_sha256=(
            prep.FROZEN_CASF_FILE_SHA256[candidate_id] if casf_sha is None else casf_sha
        ),
        rev7_proposal_sha256=None,
        expected_heavy_atom_count=heavies,
        expected_hydrogen_atom_count=hydrogens,
        expected_total_atom_count=molecule.GetNumAtoms(),
        expected_heavy_atom_order=tuple(
            atom.GetSymbol() for atom in molecule.GetAtoms() if atom.GetAtomicNum() > 1
        ),
        expected_element_counts=tuple(
            sorted(
                {
                    symbol: sum(
                        1 for atom in molecule.GetAtoms() if atom.GetSymbol() == symbol
                    )
                    for symbol in {atom.GetSymbol() for atom in molecule.GetAtoms()}
                }.items()
            )
        ),
        expected_net_charge=sum(atom.GetFormalCharge() for atom in molecule.GetAtoms()),
    )


def make_residue_molecule() -> Any:
    """Small synthetic peptide-like molecule carrying PDB residue metadata."""

    molecule = Chem.MolFromSmiles("NCC(=O)NC")
    assert molecule is not None
    molecule = Chem.AddHs(molecule)
    assert AllChem.EmbedMolecule(molecule, randomSeed=7) == 0
    AllChem.MMFFOptimizeMolecule(molecule)
    # Attach synthetic PDB-style residue metadata to every atom (no real PDB).
    heavy_layout = [
        ("GLY", "A", 1, " N  "),
        ("GLY", "A", 1, " CA "),
        ("GLY", "A", 1, " C  "),
        ("GLY", "A", 1, " O  "),
        ("ALA", "A", 2, " N  "),
        ("ALA", "A", 2, " CA "),
        ("ALA", "A", 2, " C  "),
        ("ALA", "A", 2, " O  "),
        ("ALA", "A", 2, " CB "),
    ]
    layout = []
    for index in range(molecule.GetNumAtoms()):
        if index < len(heavy_layout):
            layout.append(heavy_layout[index])
        else:
            layout.append(("ALA", "A", 2, f" H{index - len(heavy_layout) + 1:<2}"))
    for atom, (residue_name, chain_id, residue_number, atom_name) in zip(
        molecule.GetAtoms(), layout
    ):
        info = Chem.AtomPDBResidueInfo()
        info.SetResidueName(residue_name)
        info.SetChainId(chain_id)
        info.SetResidueNumber(residue_number)
        info.SetInsertionCode(" ")
        info.SetName(atom_name)
        atom.SetMonomerInfo(info)
    return molecule


def make_receptor_record(seed_shift: float = 0.0) -> prep.ReceptorRecord:
    molecule = make_residue_molecule()
    if seed_shift:
        conformer = molecule.GetConformer(0)
        for index in range(molecule.GetNumAtoms()):
            point = conformer.GetAtomPosition(index)
            conformer.SetAtomPosition(
                index,
                (point.x + seed_shift, point.y, point.z),
            )
    return prep.prepare_common_receptor(
        prep.ReceptorInput(
            target_id="1gpk",
            molecule=molecule,
            pocket_atom_indices=(0, 1, 2, 3),
        )
    )


def make_prepared_inputs() -> dict[str, Any]:
    """Prepare 4 synthetic ligands + synthetic receptor common target."""

    prepared_records = {
        candidate_id: prep.prepare_ligand(
            make_candidate_record(
                candidate_id, embed_ligand(LIGAND_SMILES, 17 + 2 * offset)
            )
        )
        for offset, candidate_id in enumerate(CANDIDATE_IDS)
    }
    receptor_record = make_receptor_record()
    reference = prep.default_1gpk_reference()
    common_target = prep.build_common_target(receptor_record, reference)
    bound = prep.bind_candidates(
        tuple(prepared_records[cid] for cid in CANDIDATE_IDS),
        common_target=common_target,
        candidate_set=prep.default_approved_candidate_set(),
    )
    ligand_systems = {
        candidate_id: sf1b.prepared_ligand_to_all_atom_system(record)
        for candidate_id, record in prepared_records.items()
    }
    receptor_system = sf1b.receptor_to_all_atom_system(receptor_record)
    reference_system, reference_sha = make_reference_system(reference, seed=31)
    return {
        "prepared_records": prepared_records,
        "receptor_record": receptor_record,
        "reference_record": reference,
        "common_target": common_target,
        "bound": bound,
        "ligand_systems": ligand_systems,
        "receptor_system": receptor_system,
        "reference_system": reference_system,
        "reference_sha": reference_sha,
    }


def make_reference_system(
    reference: prep.ReferenceLigandRecord, *, seed: int = 31
) -> tuple[AllAtomSystem, str]:
    molecule = Chem.AddHs(Chem.MolFromSmiles("C" * 18))
    # Reference ligand is heavy-atom only in the SF-1A contract.
    molecule = Chem.RemoveHs(molecule)
    assert molecule.GetNumAtoms() == reference.atom_count
    assert AllChem.EmbedMolecule(molecule, randomSeed=seed) == 0
    conformer = molecule.GetConformer(0)
    positions = tuple(
        (
            float(conformer.GetAtomPosition(i).x),
            float(conformer.GetAtomPosition(i).y),
            float(conformer.GetAtomPosition(i).z),
        )
        for i in range(molecule.GetNumAtoms())
    )
    reference_sha = prep._coordinates_digest(positions)
    system = sf1b.rdkit_molecule_to_all_atom_system(
        molecule,
        system_id="synthetic-reference",
        provenance=StructureProvenance(
            source_format="synthetic_reference",
            source_id=reference.ligand_key,
            source_sha256=reference_sha,
            source_digest_verified=True,
        ),
        residue_name="REF",
        chain_id="A",
        hetero=True,
    )
    return system, reference_sha


def system_payload(system: AllAtomSystem) -> dict[str, Any]:
    """Extract serializable identity fields from an AllAtomSystem.

    ``AllAtomSystem`` carries torch tensors, so dataclass equality is not
    usable directly.  Each field is compared explicitly by tests.
    """

    return {
        "system_id": system.system_id,
        "atoms": [
            (
                atom.index,
                atom.name,
                atom.element,
                atom.atomic_number,
                atom.residue_index,
                atom.formal_charge,
                atom.aromatic,
            )
            for atom in system.atoms
        ],
        # Bond enumeration order is representation detail; the canonical
        # topology is the sorted endpoint/order set (same convention as the
        # SF-1B topology digest).
        "bonds": sorted(
            [
                (
                    bond.atom_i,
                    bond.atom_j,
                    bond.order,
                    bond.aromatic,
                    bond.source,
                )
                for bond in system.bonds
            ]
        ),
        "coordinates": system.coordinates.detach().cpu().tolist(),
        "provenance": dataclasses.asdict(system.provenance),
    }


def recompute_artifact_internal_digests(
    artifact_dir: Path,
    *,
    molecule_kind: str,
    molecule_id: str,
    update_identity: bool = True,
) -> dict[str, Any]:
    """Recompute Agent-A artifact digests after an intentional file tamper.

    This is used ONLY to build tamper fixtures and to show that semantic
    checks still reject.  It never edits product code.  It deliberately does
    not update ``source_record`` digests, ``result.json`` or the manifest;
    those are independent bindings the tests expect the product to enforce.
    """

    topology_path = artifact_dir / "topology.json"
    coordinates_path = artifact_dir / "coordinates.npy"
    record_path = artifact_dir / "record.json"
    import numpy as np

    topology = json.loads(topology_path.read_text(encoding="utf-8"))
    topology_bytes = canonical_json_bytes(topology)
    topology_path.write_bytes(topology_bytes)
    coordinates = np.load(coordinates_path, allow_pickle=False)
    coordinates_bytes = np.ascontiguousarray(coordinates, dtype="<f8").tobytes()
    topology_sha = sha256_bytes(topology_bytes)
    coordinates_sha = sha256_bytes(coordinates_bytes)
    charges = [int(atom["formal_charge"]) for atom in topology["atoms"]]
    charge_sha = sha256_bytes(
        canonical_json_bytes(
            {
                "contract": topology["contract"],
                "formal_charges": charges,
                "total_formal_charge": sum(charges),
            }
        )
    )
    if molecule_kind == "ligand":
        residue_payload = {
            "contract": topology["contract"],
            "molecule_kind": molecule_kind,
            "atoms": [],
        }
    else:
        residue_payload = {
            "contract": topology["contract"],
            "molecule_kind": molecule_kind,
            "atoms": [
                {"index": atom["index"], **(atom["residue_identity"] or {})}
                for atom in topology["atoms"]
            ],
        }
    residue_sha = sha256_bytes(canonical_json_bytes(residue_payload))
    atoms = topology["atoms"]
    record = json.loads(record_path.read_text(encoding="utf-8"))
    digests = {
        "topology_sha256": topology_sha,
        "coordinates_sha256": coordinates_sha,
        "charge_sha256": charge_sha,
        "residue_identity_sha256": residue_sha,
    }
    if update_identity:
        identity_payload = {
            "bond_count": topology["bond_count"],
            "atom_count": topology["atom_count"],
            "heavy_atom_count": record["heavy_atom_count"],
            "explicit_hydrogen_count": record["explicit_hydrogen_count"],
            "contract": topology["contract"],
            "molecule_kind": molecule_kind,
            "id": molecule_id,
            **digests,
        }
        digests["identity_sha256"] = sha256_bytes(
            canonical_json_bytes(identity_payload)
        )
    record["digests"] = digests
    record["atom_count"] = topology["atom_count"]
    record["bond_count"] = topology["bond_count"]
    record["heavy_atom_count"] = sum(1 for atom in atoms if atom["atomic_number"] > 1)
    record["explicit_hydrogen_count"] = sum(
        1 for atom in atoms if atom["atomic_number"] == 1
    )
    record_path.write_bytes(canonical_json_bytes(record))
    return {
        "topology_sha256": topology_sha,
        "coordinates_sha256": coordinates_sha,
        "charge_sha256": charge_sha,
        "residue_identity_sha256": residue_sha,
        "identity_sha256": digests.get("identity_sha256"),
        "file_sha256": {
            "topology.json": sha256_file(topology_path),
            "coordinates.npy": sha256_file(coordinates_path),
            "record.json": sha256_file(record_path),
        },
    }
