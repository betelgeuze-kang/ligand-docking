"""Synthetic tests for the SF-1B prepared-run hand-off integration."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_run as run
from betelgeuze_engine_v2.molecular.models import AllAtomSystem, StructureProvenance

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _embed(smiles: str, seed: int, *, hydrogens: bool) -> Any:
    molecule = Chem.MolFromSmiles(smiles)
    assert molecule is not None
    if hydrogens:
        molecule = Chem.AddHs(molecule)
    assert AllChem.EmbedMolecule(molecule, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(molecule)
    return molecule


def _record(candidate_id: str, molecule: Any) -> prep.CASFCandidateRecord:
    hydrogens = sum(1 for atom in molecule.GetAtoms() if atom.GetAtomicNum() == 1)
    heavies = molecule.GetNumAtoms() - hydrogens
    return prep.CASFCandidateRecord(
        candidate_id=candidate_id,
        target_id="1gpk",
        molecule=molecule,
        rev7_mapping_sha256=prep.APPROVED_REV7_MAPPING_SHAS[candidate_id],
        casf_file_sha256=prep.FROZEN_CASF_FILE_SHA256[candidate_id],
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


@pytest.fixture(scope="module")
def inputs() -> dict[str, Any]:
    prepared = tuple(
        prep.prepare_ligand(_record(cid, _embed(SYNTHETIC_LIGAND_SMILES, 200 + i, hydrogens=True)))
        for i, cid in enumerate(prep.APPROVED_CANDIDATE_IDS)
    )
    receptor_record = prep.prepare_common_receptor(
        prep.ReceptorInput(
            target_id="1gpk",
            molecule=_embed("CCO", 11, hydrogens=False),
            pocket_atom_indices=(0, 1),
        )
    )
    common = prep.build_common_target(receptor_record, prep.default_1gpk_reference())
    bound = prep.bind_candidates(
        prepared,
        common_target=common,
        candidate_set=prep.default_approved_candidate_set(),
    )
    ligand_systems = {
        record.candidate_id: sf1b.prepared_ligand_to_all_atom_system(record)
        for record in prepared
    }
    receptor_system = sf1b.receptor_to_all_atom_system(receptor_record)
    reference = prep.default_1gpk_reference()
    ref_molecule = _embed("C" * 18, 31, hydrogens=False)
    assert ref_molecule.GetNumAtoms() == reference.atom_count
    conformer = ref_molecule.GetConformer(0)
    positions = tuple(
        (
            float(conformer.GetAtomPosition(i).x),
            float(conformer.GetAtomPosition(i).y),
            float(conformer.GetAtomPosition(i).z),
        )
        for i in range(ref_molecule.GetNumAtoms())
    )
    ref_sha = prep._coordinates_digest(positions)
    reference_system = sf1b.rdkit_molecule_to_all_atom_system(
        ref_molecule,
        system_id="synthetic-reference",
        provenance=StructureProvenance(
            source_format="synthetic_reference",
            source_id=reference.ligand_key,
            source_sha256=ref_sha,
            source_digest_verified=True,
        ),
        residue_name="REF",
        chain_id="A",
        hetero=True,
    )
    return {
        "bound": bound,
        "receptor_system": receptor_system,
        "ligand_systems": ligand_systems,
        "reference_system": reference_system,
        "reference_sha": ref_sha,
    }


def test_prepared_run_context_builds_worker_dry_run(inputs: dict[str, Any]) -> None:
    result = run.build_prepared_run_context(
        bound=inputs["bound"],
        receptor_system=inputs["receptor_system"],
        ligand_systems=inputs["ligand_systems"],
        reference_system=inputs["reference_system"],
        reference_coordinates_sha256=inputs["reference_sha"],
    )
    assert result.contract == run.PREPARED_RUN_CONTEXT_CONTRACT
    assert result.worker_dry_run["contract"] == sf1b.DRY_RUN_CONTRACT
    assert result.worker_dry_run["scorer_called"] is False
    assert result.worker_dry_run["evaluator_calls"] == 0
    assert result.context.bound_set_digest_sha256 == inputs["bound"].digest_sha256
    assert [cid for cid, _ in result.proposal_identities] == [
        candidate.candidate_id for candidate in inputs["bound"].candidates
    ]
    # The serialized payload contains context and identities but no score field.
    serialized = result.to_dict()
    assert serialized["worker_dry_run"]["candidate_ids"] == [
        cid for cid, _ in result.proposal_identities
    ]
    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        run.build_prepared_run_context(
            bound=inputs["bound"],
            receptor_system=inputs["receptor_system"],
            ligand_systems=inputs["ligand_systems"],
            reference_system=inputs["reference_system"],
            reference_coordinates_sha256="0" * 64,
        )
    assert excinfo.value.code == sf1b.CONVERSION_MISMATCH


def test_prepared_run_context_rejects_wrong_expected_candidates(
    inputs: dict[str, Any],
) -> None:
    with pytest.raises(sf1b.SF1BContextError):
        run.build_prepared_run_context(
            bound=inputs["bound"],
            receptor_system=inputs["receptor_system"],
            ligand_systems=inputs["ligand_systems"],
            reference_system=inputs["reference_system"],
            reference_coordinates_sha256=inputs["reference_sha"],
            expected_candidates=("not-a-candidate",),
        )


def test_prepared_run_context_rejects_tampered_ligand_system(inputs: dict[str, Any]) -> None:
    tampered = dict(inputs["ligand_systems"])
    first = next(iter(tampered))
    system = tampered[first]
    assert isinstance(system, AllAtomSystem)
    tampered[first] = dataclasses.replace(system, atoms=system.atoms[:-1])
    with pytest.raises(sf1b.SF1BContextError):
        run.build_prepared_run_context(
            bound=inputs["bound"],
            receptor_system=inputs["receptor_system"],
            ligand_systems=tampered,
            reference_system=inputs["reference_system"],
            reference_coordinates_sha256=inputs["reference_sha"],
        )
