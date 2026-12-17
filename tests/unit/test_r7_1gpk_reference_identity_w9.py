"""Wave 9 P0 regression tests: filename binding, split SHAs, loader isolation.

Synthetic/static only. No real CASF files, no docking/scoring/minimisation.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import pickle
from pathlib import Path

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import isolated_pickle_loader as iso
from betelgeuze_engine_v2.docking import loader_identity
from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking.r7_1gpk_casf_loader import (
    FROZEN_CANDIDATE_BINDINGS,
    FROZEN_CANDIDATE_FILENAMES,
    FROZEN_CANDIDATE_SHA256,
    RealCASFLoader,
    frozen_candidate_bindings,
    prevalidate_candidate_file_binding,
    write_synthetic_casf_pickle,
)
from betelgeuze_engine_v2.docking.r7_1gpk_complex_provider import (
    FrozenPDBComplexProvider,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_PATH = REPO_ROOT / prep.REFERENCE_MAPPING_ARTIFACT_PATH
SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ligand() -> Chem.Mol:
    molecule = Chem.AddHs(Chem.MolFromSmiles(SMILES))
    assert AllChem.EmbedMolecule(molecule, randomSeed=20261215) == 0
    return molecule


def _pocket() -> Chem.Mol:
    molecule = Chem.MolFromSmiles("CCO")
    assert AllChem.EmbedMolecule(molecule, randomSeed=7) == 0
    return molecule


def _code(exc_info) -> str:
    return exc_info.value.code


def _load_builder_module():
    path = REPO_ROOT / "tools/r7/build_sf1a_reference_mapping_artifact.py"
    spec = importlib.util.spec_from_file_location(
        "build_sf1a_reference_mapping_artifact", path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- P0-1: frozen extensionless filenames and candidate binding -------------


def test_frozen_filename_map_is_extensionless_and_exact():
    assert FROZEN_CANDIDATE_FILENAMES == {
        "1gpk_159": "1gpk_159",
        "1gpk_182": "1gpk_182",
        "1gpk_194": "1gpk_194",
        "1gpk_231": "1gpk_231",
    }
    assert FROZEN_CANDIDATE_FILENAMES == prep.FROZEN_CASF_CANDIDATE_FILENAMES
    assert FROZEN_CANDIDATE_SHA256 == {
        candidate_id: prep.FROZEN_CASF_FILE_SHA256[candidate_id]
        for candidate_id in prep.APPROVED_CANDIDATE_IDS
    }
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        binding = FROZEN_CANDIDATE_BINDINGS[candidate_id]
        assert binding["candidate_id"] == candidate_id
        assert binding["filename"] == candidate_id
        assert not binding["filename"].endswith(".pickle")
        assert binding["sha256"] == prep.FROZEN_CASF_FILE_SHA256[candidate_id]
        assert binding == prep.frozen_casf_candidate_bindings()[candidate_id]
    assert frozen_candidate_bindings() == FROZEN_CANDIDATE_BINDINGS


def test_prevalidation_contract_binds_candidate_id_filename_and_sha():
    valid = prevalidate_candidate_file_binding(
        "1gpk_159",
        filename="1gpk_159",
        sha256=prep.FROZEN_CASF_FILE_SHA256["1gpk_159"],
    )
    assert valid == {
        "candidate_id": "1gpk_159",
        "filename": "1gpk_159",
        "sha256": prep.FROZEN_CASF_FILE_SHA256["1gpk_159"],
    }
    with pytest.raises(prep.PreparationError) as exc_info:
        prevalidate_candidate_file_binding(
            "1gpk_159",
            filename="1gpk_159.pickle",
            sha256=prep.FROZEN_CASF_FILE_SHA256["1gpk_159"],
        )
    assert _code(exc_info) == prep.INVALID_FIELD
    with pytest.raises(prep.PreparationError) as exc_info:
        prevalidate_candidate_file_binding(
            "1gpk_159",
            filename="1gpk_182",
            sha256=prep.FROZEN_CASF_FILE_SHA256["1gpk_159"],
        )
    assert _code(exc_info) == prep.INVALID_FIELD
    with pytest.raises(prep.PreparationError) as exc_info:
        prevalidate_candidate_file_binding(
            "1gpk_159",
            filename="1gpk_159",
            sha256=prep.FROZEN_CASF_FILE_SHA256["1gpk_182"],
        )
    assert _code(exc_info) == runner.CASF_FILE_SHA_MISMATCH
    with pytest.raises(prep.PreparationError) as exc_info:
        prevalidate_candidate_file_binding(
            "1gpk_999",
            filename="1gpk_999",
            sha256="a" * 64,
        )
    assert _code(exc_info) == prep.CANDIDATE_NOT_APPROVED


def test_loader_path_and_fixture_use_extensionless_frozen_filename(tmp_path):
    ligand = _ligand()
    pocket = _pocket()
    path = write_synthetic_casf_pickle(tmp_path, "1gpk_159", ligand, pocket)
    assert path.name == "1gpk_159"
    assert not path.name.endswith(".pickle")
    loader = RealCASFLoader(tmp_path)
    assert loader.candidate_path("1gpk_159") == tmp_path / "1gpk_159"
    result = loader.load(candidate_id="1gpk_159", expected_sha256=_sha(path))
    assert result.file_sha256 == _sha(path)


def test_pickle_only_file_is_rejected_not_auto_extended(tmp_path):
    ligand = _ligand()
    pocket = _pocket()
    legacy = tmp_path / "1gpk_159.pickle"
    legacy.write_bytes(pickle.dumps((ligand, pocket), protocol=4))
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(
            candidate_id="1gpk_159", expected_sha256=_sha(legacy)
        )
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID
    assert ".pickle" in str(exc_info.value)


def test_filename_map_must_match_candidate_and_frozen_name(tmp_path):
    ligand = _ligand()
    pocket = _pocket()
    write_synthetic_casf_pickle(tmp_path, "1gpk_159", ligand, pocket)
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(
            tmp_path, expected_filename_by_candidate={"1gpk_159": "1gpk_182"}
        )
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(
            tmp_path, expected_filename_by_candidate={"1gpk_159": "1gpk_159.pickle"}
        )
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID
    other_path = write_synthetic_casf_pickle(tmp_path, "1gpk_182", ligand, pocket)
    loader = RealCASFLoader(
        tmp_path, expected_filename_by_candidate={"1gpk_159": "1gpk_159"}
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        loader.load(candidate_id="1gpk_182", expected_sha256=_sha(other_path))
    assert _code(exc_info) == runner.CASF_FILE_SHA_MISMATCH
    with pytest.raises(prep.PreparationError) as exc_info:
        write_synthetic_casf_pickle(
            tmp_path, "1gpk_159", ligand, pocket, filename="other-name"
        )
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID


def test_synthetic_override_filename_is_extensionless_only(tmp_path):
    ligand = _ligand()
    pocket = _pocket()
    path = write_synthetic_casf_pickle(
        tmp_path, "synthetic_1", ligand, pocket, filename="synthetic_1"
    )
    assert path == tmp_path / "synthetic_1"
    with pytest.raises(prep.PreparationError) as exc_info:
        write_synthetic_casf_pickle(
            tmp_path, "synthetic_1", ligand, pocket, filename="synthetic_1.pickle"
        )
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID


# --- P0-2: split reference-mapping identities -------------------------------


def test_reference_mapping_artifact_is_metadata_only_and_pinned():
    assert ARTIFACT_PATH.is_file()
    assert _sha(ARTIFACT_PATH) == prep.REFERENCE_MAPPING_ARTIFACT_SHA256
    assert prep.REFERENCE_MAPPING_SHA256 == (
        "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645"
    )
    assert prep.REFERENCE_MAPPING_ARTIFACT_SHA256 != prep.REFERENCE_MAPPING_SHA256
    artifact = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    assert artifact["contract"] == "r7-sf1a-reference-mapping-artifact/1.0.0"
    assert artifact["target_id"] == "1gpk"
    assert artifact["rev7_reference_mapping_sha256"] == prep.REFERENCE_MAPPING_SHA256
    assert artifact["rev7_mapping_contract"] == "r7-1b7-correspondence/1.0.0"
    assert artifact["reference_coordinates_sha256"] is None
    assert artifact["reference_coordinates_status"] == "PENDING_COORDINATE_BINDING"
    assert artifact["reference_ligand_key"] == prep.REFERENCE_LIGAND_KEY
    assert artifact["reference_heavy_atom_count"] == 18
    assert artifact["reference_heavy_element_counts"] == {"C": 15, "N": 2, "O": 1}
    assert artifact["reference_coordinate_frame"] == prep.REFERENCE_COORDINATE_FRAME
    assert artifact["frame_complex_sha256"] == prep.FRAME_COMPLEX_SHA256
    assert artifact["frame_freeze_sha256"] == prep.FRAME_FREEZE_SHA256
    assert artifact["source_evidence"]["rev7_rows"] == {
        "path": prep.REV7_ROWS_PATH,
        "sha256": prep.REV7_ROWS_SHA256,
    }
    assert artifact["source_evidence"]["rev7_eligibility_rows"] == {
        "path": prep.POPULATION_ROWS_PATH,
        "sha256": prep.POPULATION_ROWS_SHA256,
    }


def test_artifact_generator_is_deterministic_and_matches_frozen_file():
    builder = _load_builder_module()
    artifact = builder.build_artifact()
    payload = builder.artifact_bytes(artifact)
    assert payload == ARTIFACT_PATH.read_bytes()
    assert hashlib.sha256(payload).hexdigest() == prep.REFERENCE_MAPPING_ARTIFACT_SHA256
    assert builder.artifact_bytes(builder.build_artifact()) == payload


def test_provider_default_pins_and_swap_of_two_shas_fail_closed(tmp_path):
    provider = FrozenPDBComplexProvider(
        tmp_path / "unused.pdb",
        expected_complex_sha256=prep.FRAME_COMPLEX_SHA256,
        frame_freeze_path=tmp_path / "unused-freeze.json",
        expected_frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
        reference_mapping_path=ARTIFACT_PATH,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
    )
    assert (
        provider._expected_reference_mapping_artifact_sha256
        == prep.REFERENCE_MAPPING_ARTIFACT_SHA256
    )
    provider._validate_reference_mapping(
        ARTIFACT_PATH.read_bytes(),
        expected_complex_sha=prep.FRAME_COMPLEX_SHA256,
        expected_frame_freeze_sha=prep.FRAME_FREEZE_SHA256,
        expected_rev7_sha=prep.REFERENCE_MAPPING_SHA256,
    )

    with pytest.raises(prep.PreparationError) as exc_info:
        FrozenPDBComplexProvider(
            tmp_path / "unused.pdb",
            expected_complex_sha256=prep.FRAME_COMPLEX_SHA256,
            frame_freeze_path=tmp_path / "unused-freeze.json",
            expected_frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
            reference_mapping_path=ARTIFACT_PATH,
            expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_ARTIFACT_SHA256,
        )
    assert _code(exc_info) == runner.REFERENCE_MAPPING_SHA_MISMATCH
    with pytest.raises(prep.PreparationError) as exc_info:
        FrozenPDBComplexProvider(
            tmp_path / "unused.pdb",
            expected_complex_sha256=prep.FRAME_COMPLEX_SHA256,
            frame_freeze_path=tmp_path / "unused-freeze.json",
            expected_frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
            reference_mapping_path=ARTIFACT_PATH,
            expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
            expected_reference_mapping_artifact_sha256=prep.REFERENCE_MAPPING_SHA256,
        )
    assert _code(exc_info) == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_artifact_embedded_rev7_digest_tamper_fails_closed(tmp_path):
    artifact = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    artifact["rev7_reference_mapping_sha256"] = prep.REFERENCE_MAPPING_ARTIFACT_SHA256
    tampered_path = tmp_path / "tampered-artifact.json"
    tampered_path.write_bytes(
        (json.dumps(artifact, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    provider = FrozenPDBComplexProvider(
        tmp_path / "unused.pdb",
        expected_complex_sha256=prep.FRAME_COMPLEX_SHA256,
        frame_freeze_path=tmp_path / "unused-freeze.json",
        expected_frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
        reference_mapping_path=tampered_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=_sha(tampered_path),
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider._validate_reference_mapping(
            tampered_path.read_bytes(),
            expected_complex_sha=prep.FRAME_COMPLEX_SHA256,
            expected_frame_freeze_sha=prep.FRAME_FREEZE_SHA256,
            expected_rev7_sha=prep.REFERENCE_MAPPING_SHA256,
        )
    assert _code(exc_info) == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_legacy_conflated_contract_is_rejected(tmp_path):
    artifact = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    artifact["contract"] = "r7-sf1a-reference-mapping/1.0.0"
    legacy_path = tmp_path / "legacy.json"
    legacy_path.write_bytes(
        (json.dumps(artifact, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    provider = FrozenPDBComplexProvider(
        tmp_path / "unused.pdb",
        expected_complex_sha256=prep.FRAME_COMPLEX_SHA256,
        frame_freeze_path=tmp_path / "unused-freeze.json",
        expected_frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
        reference_mapping_path=legacy_path,
        expected_reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
        expected_reference_mapping_artifact_sha256=_sha(legacy_path),
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        provider._validate_reference_mapping(
            legacy_path.read_bytes(),
            expected_complex_sha=prep.FRAME_COMPLEX_SHA256,
            expected_frame_freeze_sha=prep.FRAME_FREEZE_SHA256,
            expected_rev7_sha=prep.REFERENCE_MAPPING_SHA256,
        )
    assert _code(exc_info) == runner.REFERENCE_MAPPING_SHA_MISMATCH


# --- P0-3: loader isolation and RDKit runtime identity ----------------------


def test_missing_bwrap_fails_before_reading_candidate_bytes(tmp_path, monkeypatch):
    ligand = _ligand()
    pocket = _pocket()
    path = write_synthetic_casf_pickle(tmp_path, "1gpk_159", ligand, pocket)
    loader = RealCASFLoader(tmp_path)
    checked = {"called": False}

    def boom(*args, **kwargs):
        checked["called"] = True
        raise AssertionError("must not inspect candidate before isolation")

    monkeypatch.setattr(
        loader, "_assert_single_file_inside_input_dir", boom, raising=True
    )
    monkeypatch.setattr(iso, "os_isolation_available", lambda: False)
    with pytest.raises(prep.PreparationError) as exc_info:
        loader.load(candidate_id="1gpk_159", expected_sha256=_sha(path))
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID
    assert "bwrap" in str(exc_info.value)
    assert checked["called"] is False


def test_bwrap_child_runtime_mismatch_fails_closed(tmp_path, monkeypatch):
    ligand = _ligand()
    pocket = _pocket()
    path = write_synthetic_casf_pickle(tmp_path, "1gpk_159", ligand, pocket)
    loader = RealCASFLoader(tmp_path)

    def fake_child(*args, **kwargs):
        return json.dumps(
            {
                "payload_sha256": _sha(path),
                "runtime": {
                    "rdkit_sha256": "0" * 64,
                    "rdkit_rdchem_sha256": "0" * 64,
                    "rdkit_file": str(tmp_path / "rdkit" / "__init__.py"),
                    "rdkit_rdchem_file": str(tmp_path / "rdkit" / "Chem" / "rdchem.so"),
                },
            }
        )

    monkeypatch.setattr(iso, "_run_child", fake_child)
    with pytest.raises(prep.PreparationError) as exc_info:
        loader.load(candidate_id="1gpk_159", expected_sha256=_sha(path))
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID
    assert "rdkit" in str(exc_info.value).lower()
    assert (
        loader.runtime_identity["rdkit_init_sha256"]
        == loader_identity.PINNED["rdkit_init_sha256"]
    )


def test_real_bwrap_child_reports_verified_runtime(tmp_path):
    ligand = _ligand()
    pocket = _pocket()
    path = write_synthetic_casf_pickle(tmp_path, "1gpk_159", ligand, pocket)
    loader = RealCASFLoader(tmp_path)
    result = loader.load(candidate_id="1gpk_159", expected_sha256=_sha(path))
    assert result.file_sha256 == _sha(path)
    assert (
        loader.runtime_identity["rdkit_init_sha256"]
        == loader_identity.PINNED["rdkit_init_sha256"]
    )
    assert (
        loader.runtime_identity["rdkit_rdchem_so_sha256"]
        == loader_identity.PINNED["rdkit_rdchem_so_sha256"]
    )
