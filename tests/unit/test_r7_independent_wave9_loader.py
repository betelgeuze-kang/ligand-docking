"""Independent QA (Wave 9): extensionless CASF loading, bwrap and RDKit identity.

Synthetic/static only: these tests never read real CASF data, never call a
scorer and never modify the host RDKit installation or bwrap.
"""

from __future__ import annotations

import hashlib
import pickle
from pathlib import Path

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import isolated_pickle_loader as iso
from betelgeuze_engine_v2.docking import loader_identity
from betelgeuze_engine_v2.docking import r7_1gpk_casf_loader as casf
from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner

CANDIDATE = "1gpk_159"
FROZEN_FILENAME = "1gpk_159"
SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _molecule(smiles: str, seed: int) -> Chem.Mol:
    molecule = Chem.AddHs(Chem.MolFromSmiles(smiles))
    assert AllChem.EmbedMolecule(molecule, randomSeed=seed) == 0
    return molecule


@pytest.fixture(scope="module")
def ligand() -> Chem.Mol:
    return _molecule(SMILES, 0x9E3779B9 % (2**31 - 1))


@pytest.fixture(scope="module")
def pocket() -> Chem.Mol:
    return _molecule("CCO", 29)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_extensionless(
    directory: Path, ligand: Chem.Mol, pocket: Chem.Mol
) -> tuple[Path, str]:
    path = casf.write_synthetic_casf_pickle(directory, CANDIDATE, ligand, pocket)
    assert path.name == FROZEN_FILENAME
    return path, _sha(path)


def _write_pickle_only(
    directory: Path, ligand: Chem.Mol, pocket: Chem.Mol
) -> tuple[Path, str]:
    path = directory / f"{CANDIDATE}.pickle"
    path.write_bytes(pickle.dumps((ligand, pocket), protocol=4))
    return path, _sha(path)


def test_extensionless_frozen_candidate_loads_through_real_isolation(
    tmp_path: Path, ligand: Chem.Mol, pocket: Chem.Mol
) -> None:
    path, digest = _write_extensionless(tmp_path, ligand, pocket)
    assert path.name == FROZEN_FILENAME
    assert casf.FROZEN_CANDIDATE_FILENAMES[CANDIDATE] == FROZEN_FILENAME
    assert iso.os_isolation_available(), (
        "bwrap is expected to be available for this audit"
    )

    loader = casf.RealCASFLoader(
        tmp_path,
        expected_sha256_by_candidate={CANDIDATE: digest},
        expected_filename_by_candidate=dict(casf.FROZEN_CANDIDATE_FILENAMES),
    )
    result = loader.load(candidate_id=CANDIDATE, expected_sha256=digest)

    assert result.candidate_id == CANDIDATE
    assert result.file_sha256 == digest
    assert result.ligand_molecule.GetNumAtoms() == 37
    assert result.pocket_molecule.GetNumAtoms() == 9
    assert (
        loader.runtime_identity["rdkit_init_sha256"]
        == loader_identity.PINNED["rdkit_init_sha256"]
    )
    assert (
        loader.runtime_identity["rdkit_rdchem_so_sha256"]
        == loader_identity.PINNED["rdkit_rdchem_so_sha256"]
    )
    assert (
        loader.runtime_identity["inspector_sha256"]
        == loader_identity.PINNED["inspector_sha256"]
    )


def test_pickle_only_fixture_is_rejected_as_frozen_path_mismatch(
    tmp_path: Path, ligand: Chem.Mol, pocket: Chem.Mol
) -> None:
    _legacy_path, digest = _write_pickle_only(tmp_path, ligand, pocket)

    with pytest.raises(prep.PreparationError) as info:
        casf.prevalidate_candidate_file_binding(
            CANDIDATE, filename=f"{CANDIDATE}.pickle", sha256=digest
        )
    assert info.value.code == prep.INVALID_FIELD
    assert "extensionless" in str(info.value)

    with pytest.raises(prep.PreparationError) as init_info:
        casf.RealCASFLoader(
            tmp_path,
            expected_sha256_by_candidate={CANDIDATE: digest},
            expected_filename_by_candidate={CANDIDATE: f"{CANDIDATE}.pickle"},
        )
    assert init_info.value.code == runner.CASF_TUPLE_INVALID

    loader = casf.RealCASFLoader(
        tmp_path, expected_sha256_by_candidate={CANDIDATE: digest}
    )
    assert loader.candidate_path(CANDIDATE).name == FROZEN_FILENAME
    with pytest.raises(prep.PreparationError) as info:
        loader.load(candidate_id=CANDIDATE, expected_sha256=digest)
    assert info.value.code == runner.CASF_TUPLE_INVALID
    assert "a .pickle-only file is rejected" in str(info.value)


def test_extensionless_file_wins_over_ignored_pickle_sibling(
    tmp_path: Path, ligand: Chem.Mol, pocket: Chem.Mol
) -> None:
    path, digest = _write_extensionless(tmp_path, ligand, pocket)
    (tmp_path / f"{CANDIDATE}.pickle").write_bytes(b"not-a-pickle-and-never-read")

    loader = casf.RealCASFLoader(
        tmp_path, expected_sha256_by_candidate={CANDIDATE: digest}
    )
    result = loader.load(candidate_id=CANDIDATE, expected_sha256=digest)

    assert path.name == FROZEN_FILENAME
    assert result.ligand_molecule.GetNumAtoms() == 37


def test_different_rdkit_runtime_identity_is_rejected_before_read(
    tmp_path: Path, ligand: Chem.Mol, pocket: Chem.Mol, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_site = tmp_path / "fake_site"
    (fake_site / "rdkit" / "Chem").mkdir(parents=True)
    (fake_site / "rdkit" / "__init__.py").write_text(
        "# not the pinned rdkit\n", encoding="utf-8"
    )
    (fake_site / "rdkit" / "Chem" / "rdchem.so").write_bytes(
        b"not the pinned native module"
    )

    with pytest.raises(loader_identity.LoaderIdentityError):
        loader_identity.assert_runtime_matches(fake_site)

    inputs = tmp_path / "inputs"
    inputs.mkdir()
    target, digest = _write_extensionless(inputs, ligand, pocket)
    original_read_bytes = Path.read_bytes

    def guarded_read_bytes(self: Path) -> bytes:
        if self == target:
            raise AssertionError("candidate bytes were read before the identity check")
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)
    loader = casf.RealCASFLoader(
        inputs, expected_sha256_by_candidate={CANDIDATE: digest}, user_site=fake_site
    )
    with pytest.raises(prep.PreparationError) as info:
        loader.load(candidate_id=CANDIDATE, expected_sha256=digest)
    assert info.value.code == runner.CASF_TUPLE_INVALID
    assert "pinned RDKit runtime identity check failed" in str(info.value)
    assert loader.runtime_identity == {}


def test_bwrap_unavailable_is_rejected_before_reading_input(
    tmp_path: Path, ligand: Chem.Mol, pocket: Chem.Mol, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    target, digest = _write_extensionless(inputs, ligand, pocket)
    original_read_bytes = Path.read_bytes

    def guarded_read_bytes(self: Path) -> bytes:
        if self == target:
            raise AssertionError(
                "candidate bytes were read although bwrap was unavailable"
            )
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)
    monkeypatch.setattr(iso, "os_isolation_available", lambda: False)
    monkeypatch.delenv("PATH", raising=False)

    loader = casf.RealCASFLoader(
        inputs, expected_sha256_by_candidate={CANDIDATE: digest}
    )
    with pytest.raises(prep.PreparationError) as info:
        loader.load(candidate_id=CANDIDATE, expected_sha256=digest)
    assert info.value.code == runner.CASF_TUPLE_INVALID
    assert "OS-level isolation (bwrap) is unavailable" in str(info.value)
    assert loader.runtime_identity == {}


def test_bwrap_unavailable_also_refuses_missing_input_with_isolation_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(iso, "os_isolation_available", lambda: False)
    loader = casf.RealCASFLoader(tmp_path / "does-not-exist")
    with pytest.raises(prep.PreparationError) as info:
        loader.load(candidate_id=CANDIDATE, expected_sha256="0" * 64)
    assert info.value.code == runner.CASF_TUPLE_INVALID
    assert "OS-level isolation (bwrap) is unavailable" in str(info.value)
