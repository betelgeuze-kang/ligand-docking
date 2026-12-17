"""Synthetic-only tests for the SHA-bound R7 CASF two-molecule loader."""

from __future__ import annotations

import hashlib
import pickle

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_casf_loader as loader_module
from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking.r7_1gpk_casf_loader import (
    RealCASFLoader,
    write_synthetic_casf_pickle,
)

CANDIDATE = "1gpk_159"
SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _ligand() -> Chem.Mol:
    molecule = Chem.AddHs(Chem.MolFromSmiles(SMILES))
    assert AllChem.EmbedMolecule(molecule, randomSeed=20261215) == 0
    return molecule


@pytest.fixture(scope="module")
def ligand() -> Chem.Mol:
    return _ligand()


@pytest.fixture(scope="module")
def pocket() -> Chem.Mol:
    molecule = Chem.MolFromSmiles("CCO")
    assert AllChem.EmbedMolecule(molecule, randomSeed=7) == 0
    return molecule


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_raw(path, payload) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pickle.dumps(payload, protocol=4))
    return _sha(path)


def _write_valid(tmp_path, ligand, pocket, candidate=CANDIDATE):
    path = write_synthetic_casf_pickle(tmp_path, candidate, ligand, pocket)
    return path, _sha(path)


def _code(exc_info) -> str:
    return exc_info.value.code


def test_loader_reads_pinned_tuple_and_preserves_atom_order(tmp_path, ligand, pocket):
    path, expected = _write_valid(tmp_path, ligand, pocket)
    result = RealCASFLoader(tmp_path).load(
        candidate_id=CANDIDATE, expected_sha256=expected
    )

    assert path.name == CANDIDATE
    assert result.candidate_id == CANDIDATE
    assert result.file_sha256 == expected
    assert result.ligand_molecule.GetNumAtoms() == 37
    assert result.pocket_molecule.GetNumAtoms() == 3

    expected_symbols = [atom.GetSymbol() for atom in ligand.GetAtoms()]
    actual_symbols = [atom.GetSymbol() for atom in result.ligand_molecule.GetAtoms()]
    assert actual_symbols == expected_symbols
    expected_conf = ligand.GetConformer()
    actual_conf = result.ligand_molecule.GetConformer()
    for index in range(ligand.GetNumAtoms()):
        expected_point = expected_conf.GetAtomPosition(index)
        actual_point = actual_conf.GetAtomPosition(index)
        assert actual_point.x == pytest.approx(expected_point.x, abs=1e-6)
        assert actual_point.y == pytest.approx(expected_point.y, abs=1e-6)
        assert actual_point.z == pytest.approx(expected_point.z, abs=1e-6)


def test_constructor_map_is_bound_to_each_candidate(tmp_path, ligand, pocket):
    _, expected = _write_valid(tmp_path, ligand, pocket)
    loader = RealCASFLoader(
        tmp_path, expected_sha256_by_candidate={CANDIDATE: expected}
    )
    result = loader.load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert result.file_sha256 == expected
    assert loader.candidate_path(CANDIDATE) == tmp_path / CANDIDATE


def test_missing_map_entry_fails_closed(tmp_path, ligand, pocket):
    _, expected = _write_valid(tmp_path, ligand, pocket)
    loader = RealCASFLoader(
        tmp_path, expected_sha256_by_candidate={"1gpk_182": expected}
    )
    with pytest.raises(prep.PreparationError) as exc_info:
        loader.load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.CASF_FILE_SHA_MISMATCH


def test_map_pin_disagreement_fails_closed(tmp_path, ligand, pocket):
    _, expected = _write_valid(tmp_path, ligand, pocket)
    other = "0" * 64
    loader = RealCASFLoader(tmp_path, expected_sha256_by_candidate={CANDIDATE: other})
    with pytest.raises(prep.PreparationError) as exc_info:
        loader.load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.CASF_FILE_SHA_MISMATCH


def test_tampered_file_sha_is_rejected_before_unpickling(tmp_path, ligand, pocket):
    path, expected = _write_valid(tmp_path, ligand, pocket)
    path.write_bytes(path.read_bytes() + b"tampered")
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.CASF_FILE_SHA_MISMATCH


def test_parent_pickle_load_is_never_called(tmp_path, ligand, pocket, monkeypatch):
    _, expected = _write_valid(tmp_path, ligand, pocket)

    def boom(*args, **kwargs):
        raise AssertionError("parent must not unpickle")

    monkeypatch.setattr(loader_module.pickle, "load", boom)
    result = RealCASFLoader(tmp_path).load(
        candidate_id=CANDIDATE, expected_sha256=expected
    )
    assert result.ligand_molecule.GetNumAtoms() == 37


def test_list_payload_is_not_a_two_tuple(tmp_path, ligand, pocket):
    path = tmp_path / CANDIDATE
    expected = _write_raw(path, [ligand, pocket])
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID


def test_three_tuple_payload_is_rejected(tmp_path, ligand, pocket):
    path = tmp_path / CANDIDATE
    expected = _write_raw(path, (ligand, pocket, ligand))
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID


def test_swapped_roles_fail_ligand_role(tmp_path, ligand, pocket):
    path, expected = _write_valid(tmp_path, pocket, ligand)
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.LIGAND_ROLE_INVALID


def test_non_molecule_pocket_fails_pocket_role(tmp_path, ligand):
    path = tmp_path / CANDIDATE
    expected = _write_raw(path, (ligand, "not-a-molecule"))
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.POCKET_ROLE_INVALID


def test_empty_pocket_fails_pocket_role(tmp_path, ligand):
    path = tmp_path / CANDIDATE
    expected = _write_raw(path, (ligand, Chem.Mol()))
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.POCKET_ROLE_INVALID


def test_empty_ligand_fails_ligand_role(tmp_path, pocket):
    path = tmp_path / CANDIDATE
    expected = _write_raw(path, (Chem.Mol(), pocket))
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.LIGAND_ROLE_INVALID


def test_ligand_without_conformer_fails_ligand_role(tmp_path, pocket):
    molecule = Chem.AddHs(Chem.MolFromSmiles(SMILES))
    assert molecule.GetNumAtoms() == 37
    path = tmp_path / CANDIDATE
    expected = _write_raw(path, (molecule, pocket))
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.LIGAND_ROLE_INVALID


def test_pocket_without_conformer_is_allowed(tmp_path, ligand):
    pocket = Chem.MolFromSmiles("CCO")
    assert pocket.GetNumConformers() == 0
    path = tmp_path / CANDIDATE
    expected = _write_raw(path, (ligand, pocket))
    result = RealCASFLoader(tmp_path).load(
        candidate_id=CANDIDATE, expected_sha256=expected
    )
    assert result.pocket_molecule.GetNumAtoms() == 3


def test_path_traversal_candidate_is_rejected_before_file_access(tmp_path):
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(
            candidate_id="../escape", expected_sha256="a" * 64
        )
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID


def test_symlinked_candidate_is_rejected(tmp_path, ligand, pocket):
    real_dir = tmp_path / "real"
    path, expected = _write_valid(real_dir, ligand, pocket, candidate="1gpk_182")
    link = tmp_path / CANDIDATE
    try:
        link.symlink_to(path)
    except OSError:
        pytest.skip("symlinks are not available on this platform")
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256=expected)
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID


def test_missing_candidate_file_fails_closed(tmp_path):
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256="b" * 64)
    assert _code(exc_info) == runner.CASF_TUPLE_INVALID


def test_invalid_expected_sha_format_fails_closed(tmp_path):
    with pytest.raises(prep.PreparationError) as exc_info:
        RealCASFLoader(tmp_path).load(candidate_id=CANDIDATE, expected_sha256="nope")
    assert _code(exc_info) == runner.CASF_FILE_SHA_MISMATCH


def test_synthetic_helper_creates_exact_filename(tmp_path, ligand, pocket):
    path = write_synthetic_casf_pickle(tmp_path, CANDIDATE, ligand, pocket)
    assert path == tmp_path / CANDIDATE
    assert path.is_file()


def test_all_four_candidate_ids_use_independent_pins(tmp_path, ligand, pocket):
    expected_by_id = {}
    for candidate in prep.APPROVED_CANDIDATE_IDS:
        _, expected_by_id[candidate] = _write_valid(
            tmp_path, ligand, pocket, candidate=candidate
        )
    loader = RealCASFLoader(tmp_path, expected_sha256_by_candidate=expected_by_id)
    for candidate, expected in expected_by_id.items():
        result = loader.load(candidate_id=candidate, expected_sha256=expected)
        assert result.candidate_id == candidate
        assert result.file_sha256 == expected
