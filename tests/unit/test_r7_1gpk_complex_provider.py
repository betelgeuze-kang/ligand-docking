"""Synthetic-only tests for the SHA-bound R7 frozen-complex provider."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_complex_provider as provider_module
from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking.r7_1gpk_complex_provider import (
    FrozenPDBComplexProvider,
)

SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
HUP_KEY = "HUP:A:1540 "


@dataclass
class Fixture:
    root: Path
    complex_path: Path
    freeze_path: Path
    mapping_path: Path
    complex_sha: str
    freeze_sha: str
    mapping_sha: str


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pdb_line(
    serial: int,
    record: str,
    name: str,
    resname: str,
    chain: str,
    resseq: int,
    x: float,
    y: float,
    z: float,
    element: str,
    *,
    altloc: str = " ",
    icode: str = " ",
    occupancy: float = 1.0,
    bfactor: float = 20.0,
) -> str:
    return (
        f"{record:<6}{serial:5d} {name:>4}{altloc}{resname:>3} {chain}"
        f"{resseq:4d}{icode}   {x:8.3f}{y:8.3f}{z:8.3f}"
        f"{occupancy:6.2f}{bfactor:6.2f}          {element:>2}  "
    )


def _heavy_reference_records() -> tuple[
    list[tuple[str, float, float, float]], dict[str, int]
]:
    molecule = Chem.AddHs(Chem.MolFromSmiles(SMILES))
    assert AllChem.EmbedMolecule(molecule, randomSeed=20261215) == 0
    conformer = molecule.GetConformer()
    counters: dict[str, int] = {}
    records = []
    for atom in molecule.GetAtoms():
        if atom.GetSymbol() == "H":
            continue
        element = atom.GetSymbol()
        counters[element] = counters.get(element, 0) + 1
        point = conformer.GetAtomPosition(atom.GetIdx())
        records.append((f"{element}{counters[element]}", point.x, point.y, point.z))
    assert len(records) == 18
    assert counters == {"C": 15, "N": 2, "O": 1}
    return records, counters


def _build_pdb() -> str:
    reference, _ = _heavy_reference_records()
    lines = [
        _pdb_line(
            1,
            "ATOM",
            "CA",
            "ALA",
            "A",
            10,
            1.0,
            2.0,
            3.0,
            "C",
            altloc="A",
            occupancy=0.4,
        ),
        _pdb_line(
            2,
            "ATOM",
            "CA",
            "ALA",
            "A",
            10,
            4.0,
            5.0,
            6.0,
            "C",
            altloc="B",
            occupancy=0.6,
        ),
        _pdb_line(3, "ATOM", "N", "ALA", "A", 10, 7.0, 8.0, 9.0, "N"),
        _pdb_line(4, "ATOM", "O", "ALA", "A", 10, 10.0, 11.0, 12.0, "O"),
        _pdb_line(5, "ATOM", "H1", "ALA", "A", 10, 13.0, 14.0, 15.0, "H"),
        _pdb_line(6, "ATOM", "CB", "GLY", "A", 11, 16.0, 17.0, 18.0, "C", icode="A"),
        _pdb_line(7, "HETATM", "C1", "NAG", "B", 1, 20.0, 20.0, 20.0, "C"),
        _pdb_line(8, "HETATM", "O1", "NAG", "B", 1, 21.0, 20.0, 20.0, "O"),
        _pdb_line(9, "HETATM", "O", "HOH", "W", 1, 30.0, 30.0, 30.0, "O"),
    ]
    serial = 10
    for name, x, y, z in reference:
        lines.append(
            _pdb_line(serial, "HETATM", name, "HUP", "A", 1540, x, y, z, name[0])
        )
        serial += 1
    return "\n".join(lines) + "\nEND\n"


def _write_fixture(tmp_path: Path) -> Fixture:
    root = tmp_path / "synthetic"
    root.mkdir()
    complex_path = root / "1gpk_complex.pdb"
    freeze_path = root / "frame-freeze.json"
    mapping_path = root / "reference-mapping.json"
    complex_text = _build_pdb()
    complex_path.write_text(complex_text, encoding="utf-8")
    complex_sha = _sha(complex_path)
    freeze = {
        "contract": "r7-1a3b-correspondence/1.0.0",
        "artifacts": {
            str(complex_path): {
                "sha256": complex_sha,
                "bytes": len(complex_text.encode("utf-8")),
                "residues": [
                    {
                        "key": HUP_KEY,
                        "atoms": 18,
                        "element_counts": {"C": 15, "N": 2, "O": 1},
                    },
                    {
                        "key": "NAG:B:1 ",
                        "atoms": 2,
                        "element_counts": {"C": 1, "O": 1},
                    },
                ],
            }
        },
    }
    freeze_path.write_text(json.dumps(freeze), encoding="utf-8")
    freeze_sha = _sha(freeze_path)
    mapping = {
        "contract": "r7-sf1a-reference-mapping-artifact/1.0.0",
        "target_id": "1gpk",
        "rev7_mapping_contract": "r7-1b7-correspondence/1.0.0",
        "rev7_reference_mapping_sha256": prep.REFERENCE_MAPPING_SHA256,
        "reference_ligand_key": HUP_KEY,
        "reference_heavy_atom_count": 18,
        "reference_heavy_element_counts": {"C": 15, "N": 2, "O": 1},
        "reference_coordinate_frame": "CARTESIAN_FROZEN_COMPLEX",
        "frame_evidence_contract": "r7-1b6-frame-evidence/1.0.0",
        "frame_complex_sha256": complex_sha,
        "frame_freeze_sha256": freeze_sha,
        "reference_coordinates_sha256": None,
        "reference_coordinates_status": "PENDING_COORDINATE_BINDING",
        "source_evidence": {
            "rev7_rows": {
                "path": prep.REV7_ROWS_PATH,
                "sha256": prep.REV7_ROWS_SHA256,
            },
            "rev7_eligibility_rows": {
                "path": prep.POPULATION_ROWS_PATH,
                "sha256": prep.POPULATION_ROWS_SHA256,
            },
        },
    }
    mapping_path.write_text(json.dumps(mapping), encoding="utf-8")
    return Fixture(
        root=root,
        complex_path=complex_path,
        freeze_path=freeze_path,
        mapping_path=mapping_path,
        complex_sha=complex_sha,
        freeze_sha=freeze_sha,
        mapping_sha=_sha(mapping_path),
    )


def _provider(fixture: Fixture) -> FrozenPDBComplexProvider:
    return FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=fixture.complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=fixture.freeze_sha,
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=fixture.mapping_sha,
    )


def _code(exc_info) -> str:
    return exc_info.value.code


def test_provider_builds_receptor_reference_and_pocket(tmp_path):
    fixture = _write_fixture(tmp_path)
    provider = _provider(fixture)
    result = provider.load()

    assert result.complex_file_sha256 == fixture.complex_sha
    assert result.frame_freeze_sha256 == fixture.freeze_sha
    assert result.reference_mapping_sha256 == prep.REFERENCE_MAPPING_SHA256
    assert result.receptor_molecule.GetNumAtoms() == 4
    assert result.reference_molecule.GetNumAtoms() == 18
    assert result.pocket_atom_indices == (0, 1, 2, 3)
    assert result.reference_molecule.GetNumConformers() == 1
    reference_symbols = [
        atom.GetSymbol() for atom in result.reference_molecule.GetAtoms()
    ]
    assert len(reference_symbols) == 18
    assert reference_symbols.count("C") == 15
    assert reference_symbols.count("N") == 2
    assert reference_symbols.count("O") == 1

    assert provider.report["pocket_definition"] == "all_receptor_atoms"
    assert provider.report["reference_ligand_key"] == HUP_KEY
    assert provider.report["reference_residue_key"] == HUP_KEY
    assert provider.report["reference_residue"]["key"] == HUP_KEY
    assert provider.report["reference_residue"]["atoms"] == 18
    assert provider.report["excluded_receptor_hydrogen_atom_count"] == 1
    assert provider.report["excluded_hetero_atom_count"] == 2
    assert provider.report["excluded_water_atom_count"] == 1
    assert provider.report["discarded_altloc_atom_count"] == 1
    assert provider.report["pocket_atom_count"] == 4
    assert provider.report["excluded_atom_count"] == 4
    assert provider.excluded_residues == provider.report["excluded_residues"]
    assert provider.excluded_residues[0]["key"] == "NAG:B:1 "
    assert provider.excluded_residues[1]["key"] == "HOH:W:1 "


def test_altloc_highest_occupancy_wins_and_atom_order_is_preserved(tmp_path):
    fixture = _write_fixture(tmp_path)
    provider = _provider(fixture)
    result = provider.load()
    receptor = result.receptor_molecule
    conformer = receptor.GetConformer()

    # CA altloc B has the higher occupancy; its x coordinate must survive.
    first = conformer.GetAtomPosition(0)
    assert first.x == pytest.approx(4.0)
    names = []
    for atom in receptor.GetAtoms():
        info = atom.GetPDBResidueInfo()
        names.append(info.GetName().strip() if info is not None else "")
    assert names == ["CA", "N", "O", "CB"]
    # Insertion code "A" is preserved on the GLY residue.
    gly = receptor.GetAtomWithIdx(3).GetPDBResidueInfo()
    assert gly.GetInsertionCode().strip() == "A"


def test_provider_is_deterministic_across_loads(tmp_path):
    fixture = _write_fixture(tmp_path)
    provider = _provider(fixture)
    first = provider.load()
    first_report = json.dumps(provider.report, sort_keys=True)
    first_symbols = [a.GetSymbol() for a in first.receptor_molecule.GetAtoms()]
    second = provider.load()
    second_report = json.dumps(provider.report, sort_keys=True)
    second_symbols = [a.GetSymbol() for a in second.receptor_molecule.GetAtoms()]
    assert first_symbols == second_symbols
    assert first_report == second_report
    assert first.pocket_atom_indices == second.pocket_atom_indices


def test_complex_sha_mismatch_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256="0" * 64,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=fixture.freeze_sha,
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=fixture.mapping_sha,
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.FRAME_COMPLEX_SHA_MISMATCH


def test_frame_freeze_sha_mismatch_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=fixture.complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256="0" * 64,
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=fixture.mapping_sha,
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.FRAME_FREEZE_SHA_MISMATCH


def test_reference_mapping_sha_mismatch_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=fixture.complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=fixture.freeze_sha,
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256="f" * 64,
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_malformed_frame_freeze_json_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    fixture.freeze_path.write_text("{not json", encoding="utf-8")
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=fixture.complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=_sha(fixture.freeze_path),
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=fixture.mapping_sha,
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.FRAME_FREEZE_SHA_MISMATCH


def test_wrong_frame_freeze_contract_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    data = json.loads(fixture.freeze_path.read_text(encoding="utf-8"))
    data["contract"] = "wrong-contract"
    fixture.freeze_path.write_text(json.dumps(data), encoding="utf-8")
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=fixture.complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=_sha(fixture.freeze_path),
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=fixture.mapping_sha,
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.FRAME_FREEZE_SHA_MISMATCH


def test_frame_freeze_does_not_anchor_the_complex(tmp_path):
    fixture = _write_fixture(tmp_path)
    data = json.loads(fixture.freeze_path.read_text(encoding="utf-8"))
    artifact = next(iter(data["artifacts"].values()))
    artifact["sha256"] = "0" * 64
    fixture.freeze_path.write_text(json.dumps(data), encoding="utf-8")
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=fixture.complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=_sha(fixture.freeze_path),
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=fixture.mapping_sha,
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.FRAME_FREEZE_SHA_MISMATCH


def test_mapping_anchor_mismatch_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    data = json.loads(fixture.mapping_path.read_text(encoding="utf-8"))
    data["frame_complex_sha256"] = "0" * 64
    fixture.mapping_path.write_text(json.dumps(data), encoding="utf-8")
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=fixture.complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=fixture.freeze_sha,
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=_sha(fixture.mapping_path),
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_mapping_reference_key_mismatch_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    data = json.loads(fixture.mapping_path.read_text(encoding="utf-8"))
    data["reference_ligand_key"] = "HUP:A:999 "
    fixture.mapping_path.write_text(json.dumps(data), encoding="utf-8")
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=fixture.complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=fixture.freeze_sha,
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=_sha(fixture.mapping_path),
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_missing_reference_ligand_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    lines = [
        line
        for line in fixture.complex_path.read_text(encoding="utf-8").splitlines()
        if " HUP " not in line
    ]
    fixture.complex_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    complex_sha = _sha(fixture.complex_path)
    data = json.loads(fixture.freeze_path.read_text(encoding="utf-8"))
    artifact = next(iter(data["artifacts"].values()))
    artifact["sha256"] = complex_sha
    artifact["bytes"] = len(fixture.complex_path.read_bytes())
    fixture.freeze_path.write_text(json.dumps(data), encoding="utf-8")
    mapping = json.loads(fixture.mapping_path.read_text(encoding="utf-8"))
    mapping["frame_complex_sha256"] = complex_sha
    mapping["frame_freeze_sha256"] = _sha(fixture.freeze_path)
    fixture.mapping_path.write_text(json.dumps(mapping), encoding="utf-8")
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=_sha(fixture.freeze_path),
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=_sha(fixture.mapping_path),
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_malformed_complex_pdb_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    fixture.complex_path.write_text("NOT A PDB\n", encoding="utf-8")
    complex_sha = _sha(fixture.complex_path)
    data = json.loads(fixture.freeze_path.read_text(encoding="utf-8"))
    artifact = next(iter(data["artifacts"].values()))
    artifact["sha256"] = complex_sha
    artifact["bytes"] = len(fixture.complex_path.read_bytes())
    fixture.freeze_path.write_text(json.dumps(data), encoding="utf-8")
    mapping = json.loads(fixture.mapping_path.read_text(encoding="utf-8"))
    mapping["frame_complex_sha256"] = complex_sha
    mapping["frame_freeze_sha256"] = _sha(fixture.freeze_path)
    fixture.mapping_path.write_text(json.dumps(mapping), encoding="utf-8")
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=_sha(fixture.freeze_path),
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=_sha(fixture.mapping_path),
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.FRAME_COMPLEX_SHA_MISMATCH


def test_missing_complex_file_fails_closed(tmp_path):
    fixture = _write_fixture(tmp_path)
    fixture.complex_path.unlink()
    with pytest.raises(prep.PreparationError) as exc_info:
        _provider(fixture).load()
    assert _code(exc_info) == runner.FRAME_COMPLEX_SHA_MISMATCH


def test_frame_freeze_bytes_must_match_complex_size(tmp_path):
    fixture = _write_fixture(tmp_path)
    data = json.loads(fixture.freeze_path.read_text(encoding="utf-8"))
    artifact = next(iter(data["artifacts"].values()))
    artifact["bytes"] = 1
    fixture.freeze_path.write_text(json.dumps(data), encoding="utf-8")
    provider = FrozenPDBComplexProvider(
        fixture.complex_path,
        expected_complex_sha256=fixture.complex_sha,
        frame_freeze_path=fixture.freeze_path,
        expected_frame_freeze_sha256=_sha(fixture.freeze_path),
        reference_mapping_path=fixture.mapping_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=fixture.mapping_sha,
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider.load()
    assert _code(exc_info) == runner.FRAME_FREEZE_SHA_MISMATCH


def test_provider_report_does_not_include_real_paths_as_atoms(tmp_path):
    fixture = _write_fixture(tmp_path)
    provider = _provider(fixture)
    provider.load()
    assert provider.last_report is provider.report
    assert provider.report["receptor_atom_count"] == 4
    assert provider.report["reference_atom_count"] == 18
    assert provider.report["pocket_atom_indices"] == [0, 1, 2, 3]
    assert provider_module.POCKET_DEFINITION == "all_receptor_atoms"


def test_synthetic_end_to_end_runner_uses_loader_and_provider(tmp_path):
    """Wire the real loader/provider into SF1APreparationRunner on synthetic data."""

    from betelgeuze_engine_v2.docking.r7_1gpk_casf_loader import (
        RealCASFLoader,
        write_synthetic_casf_pickle,
    )

    fixture = _write_fixture(tmp_path)
    ligand = Chem.AddHs(Chem.MolFromSmiles(SMILES))
    assert AllChem.EmbedMolecule(ligand, randomSeed=20261215) == 0
    pocket = Chem.MolFromSmiles("CCO")
    assert AllChem.EmbedMolecule(pocket, randomSeed=7) == 0
    candidate_dir = tmp_path / "casf"
    expected_by_candidate = {}
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        path = write_synthetic_casf_pickle(candidate_dir, candidate_id, ligand, pocket)
        expected_by_candidate[candidate_id] = _sha(path)

    repository_root = Path(__file__).resolve().parents[2]
    source_paths = {
        "loader_source_sha256": repository_root
        / "betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py",
        "provider_source_sha256": repository_root
        / "betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py",
        "runner_source_sha256": repository_root
        / "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
        "policy_document_sha256": repository_root
        / "docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md",
    }
    source_hashes = {field: _sha(path) for field, path in source_paths.items()}
    claim_path = tmp_path / "claim.json"
    approval = runner.SF1AApprovalArtifact(
        approval_id="sf1a-approval-synthetic-w8-e2e",
        status="APPROVED",
        approval_message_id="msg-synthetic-w8-e2e",
        approval_nonce="nonce-synthetic-w8-e2e",
        claim_path=str(claim_path),
        issued_at="2020-01-01T00:00:00Z",
        expires_at="2099-01-01T00:00:00Z",
        casf_file_sha256_by_candidate=expected_by_candidate,
        rev7_mapping_sha256_by_candidate={
            candidate_id: fixture.mapping_sha
            for candidate_id in prep.APPROVED_CANDIDATE_IDS
        },
        frame_complex_sha256=fixture.complex_sha,
        frame_freeze_sha256=fixture.freeze_sha,
        reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        **source_hashes,
    )
    candidate_set = runner.build_candidate_set_for_approval(approval, synthetic_qa=True)
    provider = _provider(fixture)
    loader = RealCASFLoader(
        candidate_dir, expected_sha256_by_candidate=expected_by_candidate
    )
    inputs = runner.SF1ABindingInputs(
        candidate_set=candidate_set,
        casf_loader=loader,
        complex_provider=provider,
    )
    output_dir = tmp_path / "runner-out"
    preparation_runner = runner.SF1APreparationRunner(
        approval,
        binding_inputs=inputs,
        claim_path=claim_path,
        output_dir=output_dir,
        synthetic_qa=True,
        source_paths=source_paths,
    )
    gate = preparation_runner.preflight()
    assert gate.ready, gate.refusals
    result = preparation_runner.run()

    assert result.status == "COMPLETED"
    assert result.attempted_count == 4
    assert result.completed_count == 4
    assert result.failed_count == 0
    assert [record.candidate_id for record in result.candidates] == list(
        prep.APPROVED_CANDIDATE_IDS
    )
    for record in result.candidates:
        candidate_id = record.candidate_id
        assert record.status == "COMPLETED"
        assert record.casf_file_sha256 == expected_by_candidate[candidate_id]
        assert record.reference_mapping_sha256 == prep.REFERENCE_MAPPING_SHA256
        assert record.raw_atom_order is not None
        assert len(record.raw_atom_order) == 37
        assert record.reference_coordinates_sha256
        assert record.pocket_diagnostics is not None
        assert record.pocket_diagnostics["role"] == "pocket_diagnostics_only"
        assert record.pocket_diagnostics["atom_count"] == 3
    assert result.preparation_policy == prep.PRESERVE_EXPLICIT_H
    assert (output_dir / "candidate_arrays").is_dir()
