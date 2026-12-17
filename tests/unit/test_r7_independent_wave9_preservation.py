"""Independent QA (Wave 9): 37-atom explicit-H preservation through preparation.

Synthetic-only: the 37-atom molecule is generated in memory; no real CASF data
is read.
"""

from __future__ import annotations

import collections
import hashlib
import pickle
import struct
from pathlib import Path
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_casf_loader as casf
from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep

CANDIDATE_ID = "1gpk_qa_37"
SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _molecule(smiles: str, seed: int) -> Chem.Mol:
    molecule = Chem.AddHs(Chem.MolFromSmiles(smiles))
    assert AllChem.EmbedMolecule(molecule, randomSeed=seed) == 0
    return molecule


@pytest.fixture(scope="module")
def ligand() -> Chem.Mol:
    molecule = _molecule(SMILES, 0xC0FFEE % (2**31 - 1))
    assert molecule.GetNumAtoms() == 37
    return molecule


def _record(molecule: Any) -> prep.CASFCandidateRecord:
    heavy = [
        atom.GetSymbol() for atom in molecule.GetAtoms() if atom.GetAtomicNum() > 1
    ]
    counts = collections.Counter(atom.GetSymbol() for atom in molecule.GetAtoms())
    return prep.CASFCandidateRecord(
        candidate_id=CANDIDATE_ID,
        target_id=prep.TARGET_ID,
        molecule=molecule,
        rev7_mapping_sha256="a" * 64,
        casf_file_sha256="b" * 64,
        expected_heavy_atom_count=18,
        expected_hydrogen_atom_count=19,
        expected_total_atom_count=37,
        expected_heavy_atom_order=tuple(heavy),
        expected_element_counts=tuple(sorted(counts.items())),
        expected_net_charge=1,
    )


def _atom_bits(molecule: Any) -> tuple[bytes, ...]:
    conformer = molecule.GetConformer()
    return tuple(
        struct.pack(">ddd", position.x, position.y, position.z)
        for position in (
            conformer.GetAtomPosition(index) for index in range(molecule.GetNumAtoms())
        )
    )


def _symbols(molecule: Any) -> tuple[str, ...]:
    return tuple(atom.GetSymbol() for atom in molecule.GetAtoms())


def _charges(molecule: Any) -> tuple[int, ...]:
    return tuple(atom.GetFormalCharge() for atom in molecule.GetAtoms())


def _neighbor_map(molecule: Any) -> tuple[tuple[int, ...], ...]:
    return tuple(
        tuple(sorted(neighbor.GetIdx() for neighbor in atom.GetNeighbors()))
        for atom in molecule.GetAtoms()
    )


def test_prepare_ligand_preserves_explicit_h_bit_identically(ligand: Chem.Mol) -> None:
    prepared = prep.prepare_ligand(_record(ligand), policy=prep.PRESERVE_EXPLICIT_H)

    assert prepared.molecule.GetNumAtoms() == 37
    assert prepared.atom_count == 37
    assert prepared.heavy_atom_count == 18
    assert prepared.hydrogen_count == 19
    assert _symbols(prepared.molecule) == _symbols(ligand)
    assert _charges(prepared.molecule) == _charges(ligand)
    assert _neighbor_map(prepared.molecule) == _neighbor_map(ligand)
    assert _atom_bits(prepared.molecule) == _atom_bits(ligand)
    assert prepared.heavy_atom_order == tuple(
        atom.GetSymbol() for atom in ligand.GetAtoms() if atom.GetAtomicNum() > 1
    )


def test_extensionless_loader_then_prepare_ligand_is_bit_identical(
    tmp_path: Path, ligand: Chem.Mol
) -> None:
    pocket = _molecule("CCO", 29)
    path = casf.write_synthetic_casf_pickle(
        tmp_path, CANDIDATE_ID, ligand, pocket, filename="1gpk_qa_37"
    )
    assert path.name == "1gpk_qa_37"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    loaded = casf.RealCASFLoader(
        tmp_path, expected_sha256_by_candidate={CANDIDATE_ID: digest}
    ).load(candidate_id=CANDIDATE_ID, expected_sha256=digest)
    # RDKit's pickle (Mol binary) stores conformer coordinates at float32
    # precision, so the reference is the molecule as unpickled, not the
    # pre-pickle in-memory object.
    unpickled_reference = pickle.loads(pickle.dumps((ligand, pocket), protocol=4))[0]
    assert _atom_bits(loaded.ligand_molecule) == _atom_bits(unpickled_reference)
    assert _symbols(loaded.ligand_molecule) == _symbols(unpickled_reference)

    prepared = prep.prepare_ligand(
        _record(loaded.ligand_molecule), policy=prep.PRESERVE_EXPLICIT_H
    )
    assert _atom_bits(prepared.molecule) == _atom_bits(loaded.ligand_molecule)
    assert _symbols(prepared.molecule) == _symbols(unpickled_reference)
    assert _neighbor_map(prepared.molecule) == _neighbor_map(unpickled_reference)


def test_default_policy_is_preserve_explicit_h() -> None:
    assert prep.DEFAULT_PREPARATION_POLICY == prep.PRESERVE_EXPLICIT_H
    assert prep.PRESERVE_EXPLICIT_H == "r7-sf1a-preserve-explicit-h/1.0.0"
