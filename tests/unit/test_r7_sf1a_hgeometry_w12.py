"""Wave 12 synthetic tests: persisted H-geometry evidence and SF-1B/1C counters."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem
from rdkit.Geometry import Point3D

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking import r7_sf1a_artifact_store as store

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _embed_ligand(seed: int = 17) -> Any:
    mol = Chem.AddHs(Chem.MolFromSmiles(SYNTHETIC_LIGAND_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _embed_molecule(smiles: str, seed: int) -> Any:
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


@pytest.fixture(scope="module")
def ligand() -> Any:
    return _embed_ligand()


@pytest.fixture(scope="module")
def receptor() -> Any:
    return _embed_molecule("CCO", 23)


@pytest.fixture(scope="module")
def reference(ligand: Any) -> Any:
    ref = Chem.RemoveHs(ligand)
    assert ref.GetNumAtoms() == 18
    return ref


class SyntheticCASFLoader:
    def __init__(self, ligand_mol: Any) -> None:
        self.ligand = ligand_mol
        self.calls: list[str] = []

    def load(self, *, candidate_id: str, expected_sha256: str) -> Any:
        self.calls.append(candidate_id)
        return runner.CASFTwoMolTuple(
            candidate_id=candidate_id,
            file_sha256=expected_sha256,
            ligand_molecule=Chem.Mol(self.ligand),
            pocket_molecule=_embed_molecule("CCO", 29),
        )


class SyntheticComplexProvider:
    def __init__(self, receptor_mol: Any, reference_mol: Any) -> None:
        self.receptor = receptor_mol
        self.reference = reference_mol
        self.calls = 0

    def load(self) -> Any:
        self.calls += 1
        return runner.FrozenComplexInput(
            complex_file_sha256=prep.FRAME_COMPLEX_SHA256,
            frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
            reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
            receptor_molecule=Chem.Mol(self.receptor),
            pocket_atom_indices=(0, 1),
            reference_molecule=Chem.Mol(self.reference),
        )


def _source_paths(tmp_path: Path) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for field_name in runner.SOURCE_BINDING_FIELDS:
        path = tmp_path / f"synthetic-{field_name}.txt"
        path.write_text(f"synthetic source for {field_name}\n", encoding="utf-8")
        paths[field_name] = path
    return paths


def _make_approval(
    tmp_path: Path, source_paths: dict[str, Path]
) -> runner.SF1AApprovalArtifact:
    kwargs: dict[str, Any] = {
        "approval_id": "sf1a-approval-w12-synthetic",
        "status": "APPROVED",
        "approval_message_id": "msg-w12-synthetic-1",
        "approval_nonce": "nonce-w12-synthetic-single-use-1",
        "claim_path": str(tmp_path / "claim.json"),
        "issued_at": "2020-01-01T00:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    for field_name in runner.SOURCE_BINDING_FIELDS:
        kwargs[field_name] = hashlib.sha256(
            source_paths[field_name].read_bytes()
        ).hexdigest()
    return runner.SF1AApprovalArtifact(**kwargs)


def _candidate_record(candidate_id: str, molecule: Any) -> prep.CASFCandidateRecord:
    hydrogens = sum(1 for atom in molecule.GetAtoms() if atom.GetAtomicNum() == 1)
    heavies = molecule.GetNumAtoms() - hydrogens
    counts: dict[str, int] = {}
    for atom in molecule.GetAtoms():
        counts[atom.GetSymbol()] = counts.get(atom.GetSymbol(), 0) + 1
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
        expected_element_counts=tuple(sorted(counts.items())),
        expected_net_charge=sum(atom.GetFormalCharge() for atom in molecule.GetAtoms()),
    )


def _run_synthetic(
    tmp_path: Path, ligand: Any, receptor: Any, reference: Any
) -> tuple[Path, runner.PreparationRunResult]:
    source_paths = _source_paths(tmp_path)
    approval = _make_approval(tmp_path, source_paths)
    binding = runner.SF1ABindingInputs(
        candidate_set=runner.build_candidate_set_for_approval(approval),
        casf_loader=SyntheticCASFLoader(ligand),
        complex_provider=SyntheticComplexProvider(receptor, reference),
    )
    output_dir = tmp_path / "out"
    runner.SF1APreparationRunner(
        approval,
        binding_inputs=binding,
        claim_path=tmp_path / "claim.json",
        output_dir=output_dir,
        source_paths=source_paths,
    ).run()
    return output_dir, store.load_sf1a_run(output_dir).result


def test_prepare_ligand_persists_actual_hydrogen_geometry_report(
    ligand: Any,
) -> None:
    record = _candidate_record(prep.APPROVED_CANDIDATE_IDS[0], ligand)
    prepared = prep.prepare_ligand(record)
    evidence = prepared.hydrogen_geometry
    actual = prep.hydrogen_geometry_evidence(
        prep.validate_prepared_hydrogen_geometry(prepared.molecule)
    )

    assert evidence == actual
    assert evidence["contract"] == "hydrogen-geometry/1.0.0"
    assert evidence["contract"] == prep.HYDROGEN_GEOMETRY_CONTRACT
    assert evidence["status"] == "PASS"
    assert evidence["accepted"] is True
    assert evidence["violation_count"] == 0
    assert evidence["hydrogen_count"] == 19
    assert evidence["heavy_atom_count"] == 18
    assert evidence["bond_length_violations"] == []
    assert evidence["contact_violations"] == []
    assert prepared.to_dict()["hydrogen_geometry"] == evidence
    roundtrip = prep.PreparedLigandRecord.from_dict(
        prepared.to_dict(), molecule=Chem.Mol(prepared.molecule)
    )
    assert roundtrip.to_dict() == prepared.to_dict()
    assert roundtrip.hydrogen_geometry == evidence
    prep.verify_prepared_ligand(prepared)

    tampered = dataclasses.replace(
        prepared,
        hydrogen_geometry={**evidence, "violation_count": 1},
    )
    with pytest.raises(prep.PreparationError) as info:
        prep.verify_prepared_ligand(tampered)
    assert info.value.code == prep.HYDROGEN_GEOMETRY_INVALID


def test_prepare_ligand_failure_preserves_gate_failure_status(ligand: Any) -> None:
    broken = _embed_ligand()
    hydrogen = next(
        atom.GetIdx() for atom in broken.GetAtoms() if atom.GetAtomicNum() == 1
    )
    broken.GetConformer(0).SetAtomPosition(hydrogen, Point3D(50.0, 50.0, 50.0))
    record = _candidate_record(prep.APPROVED_CANDIDATE_IDS[0], broken)

    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record)
    evidence = info.value.hydrogen_geometry
    assert info.value.code == prep.HYDROGEN_GEOMETRY_INVALID
    assert evidence is not None
    assert evidence["contract"] == "hydrogen-geometry/1.0.0"
    assert evidence["status"] == "FAIL"
    assert evidence["accepted"] is False
    assert evidence["violation_count"] > 0
    assert evidence["bond_length_violations"]
    direct = prep.hydrogen_geometry_evidence(prep.validate_hydrogen_geometry(broken))
    assert evidence == direct

    with pytest.raises(prep.PreparationError) as gate_info:
        prep.validate_prepared_hydrogen_geometry(broken, candidate_id="1gpk_159")
    assert gate_info.value.code == prep.HYDROGEN_GEOMETRY_INVALID
    assert gate_info.value.hydrogen_geometry == evidence


def test_old_prepared_record_without_evidence_remains_valid_and_loadable(
    ligand: Any,
) -> None:
    record = _candidate_record(prep.APPROVED_CANDIDATE_IDS[0], ligand)
    prepared = prep.prepare_ligand(record)
    old_payload = prepared.to_dict()
    old_payload.pop("hydrogen_geometry")
    old_record = prep.PreparedLigandRecord.from_dict(
        old_payload, molecule=Chem.Mol(prepared.molecule)
    )

    assert old_record.hydrogen_geometry is None
    assert "hydrogen_geometry" not in old_record.to_dict()
    assert old_record.to_dict() == old_payload
    assert old_record.contract == "r7-sf1a-input-preparation/2.0.0"
    prep.verify_prepared_ligand(old_record)


def test_runner_persists_evidence_counters_progress_and_old_result_compatibility(
    tmp_path: Path, ligand: Any, receptor: Any, reference: Any
) -> None:
    output_dir, result = _run_synthetic(tmp_path, ligand, receptor, reference)
    assert result.status == "COMPLETED"
    assert len(result.hydrogen_geometry or ()) == len(prep.APPROVED_CANDIDATE_IDS)
    for entry in result.hydrogen_geometry or ():
        assert entry["contract"] == "hydrogen-geometry/1.0.0"
        assert entry["status"] == "PASS"
        assert entry["accepted"] is True
        assert entry["violation_count"] == 0
        assert entry["candidate_id"] in prep.APPROVED_CANDIDATE_IDS
    assert result.hydrogen_geometry_status == {
        "contract": "hydrogen-geometry/1.0.0",
        "status": "PASS",
        "accepted": True,
        "violation_count": 0,
        "candidate_count": 4,
        "reported_candidate_count": 4,
        "candidates": [
            {
                "candidate_id": candidate_id,
                "status": "PASS",
                "accepted": True,
                "violation_count": 0,
            }
            for candidate_id in prep.APPROVED_CANDIDATE_IDS
        ],
    }
    assert result.sf1b_called is False
    assert result.sf1c_called is False
    assert result.sf1b_calls == 0
    assert result.sf1c_calls == 0
    assert result.native_scorer_calls == 0
    for row in result.candidates:
        assert row.status == "COMPLETED"
        assert row.hydrogen_geometry is not None
        assert row.hydrogen_geometry["status"] == "PASS"
        assert row.hydrogen_geometry["contract"] == "hydrogen-geometry/1.0.0"

    wrapper = json.loads((output_dir / "result.json").read_text(encoding="utf-8"))
    result_body = wrapper["result"]
    for key, value in {
        "sf1b_called": False,
        "sf1c_called": False,
        "sf1b_calls": 0,
        "sf1c_calls": 0,
        "native_scorer_calls": 0,
    }.items():
        assert result_body[key] == value
    assert result_body["hydrogen_geometry_status"]["status"] == "PASS"
    assert len(result_body["hydrogen_geometry"]) == 4

    progress = json.loads((output_dir / "progress.json").read_text(encoding="utf-8"))
    assert progress["hydrogen_geometry_status"]["status"] == "PASS"
    assert len(progress["hydrogen_geometry"]) == 4
    assert progress["sf1b_called"] is False
    assert progress["sf1c_called"] is False
    assert progress["sf1b_calls"] == 0
    assert progress["sf1c_calls"] == 0
    assert progress["native_scorer_calls"] == 0
    for row in progress["candidates"]:
        assert row["hydrogen_geometry"]["status"] == "PASS"

    assert store.verify_artifact_manifest(output_dir)["valid"] is True
    loaded = store.load_sf1a_run(output_dir)
    assert loaded.complete is True
    assert loaded.result.to_dict() == result.to_dict()
    for prepared in loaded.ligand_records.values():
        assert prepared.hydrogen_geometry is not None
        assert prepared.hydrogen_geometry["status"] == "PASS"
        prep.verify_prepared_ligand(prepared)

    # Simulate a Wave 11 result body: additive fields absent must reconstruct
    # with dataclass defaults instead of failing ARTIFACT_MANIFEST_INVALID.
    old_wrapper = json.loads(json.dumps(wrapper))
    old_body = old_wrapper["result"]
    for key in (
        "hydrogen_geometry",
        "hydrogen_geometry_status",
        "sf1b_called",
        "sf1c_called",
        "sf1b_calls",
        "sf1c_calls",
        "native_scorer_calls",
    ):
        old_body.pop(key)
    for row in old_body["candidates"]:
        row.pop("hydrogen_geometry")
    old_result, _ = store._reconstruct_result(old_wrapper)
    assert old_result.hydrogen_geometry is None
    assert old_result.hydrogen_geometry_status is None
    assert old_result.sf1b_called is False
    assert old_result.sf1c_called is False
    assert old_result.sf1b_calls == 0
    assert old_result.sf1c_calls == 0
    assert old_result.native_scorer_calls == 0
    assert all(row.hydrogen_geometry is None for row in old_result.candidates)
