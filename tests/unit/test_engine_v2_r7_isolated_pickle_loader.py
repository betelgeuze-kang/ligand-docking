"""R7-1A-2 REV2: tuple-aware inspection, isolation and identity binding (synthetic)."""

from __future__ import annotations

import hashlib
import os
import pickle
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.isolated_pickle_loader import (
    DEFAULT_MAX_BYTES,
    DEFAULT_MEMORY_BYTES,
    REAL_INPUT_ALLOWLIST,
    IsolatedPickleError,
    IsolationUnavailableError,
    PayloadDigestMismatchError,
    PayloadFormatMismatchError,
    load_frozen_candidate,
    load_pickle_metadata,
    os_isolation_available,
    probe_allocation,
    probe_environment,
    probe_import,
    probe_os_isolation,
)
from betelgeuze_engine_v2.docking.loader_identity import (
    PINNED,
    LoaderIdentity,
    LoaderIdentityError,
    assert_pinned,
    current_identity,
    runtime_identity,
)

USER_SITE = str(Path.home() / ".local/lib/python3.10/site-packages")
INSPECTOR = Path("betelgeuze_engine_v2/docking/rdkit_object_inspector.py").resolve()


def _write(tmp_path: Path, name: str, payload: bytes) -> tuple[Path, str]:
    path = tmp_path / name
    path.write_bytes(payload)
    return path, hashlib.sha256(payload).hexdigest()


def _mol(smiles: str, seed: int):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    AllChem.EmbedMolecule(mol, randomSeed=seed)
    return mol


def _load(path: Path, sha: str, *, allowed=None, inspect: bool = True):
    return load_pickle_metadata(
        path,
        expected_sha256=sha,
        allowed=allowed or REAL_INPUT_ALLOWLIST,
        extra_paths=(USER_SITE,),
        inspect_file=INSPECTOR if inspect else None,
    )


def test_loader_returns_metadata_for_a_plain_pickle(tmp_path: Path) -> None:
    path, sha = _write(tmp_path, "candidate", pickle.dumps({"pose": [1.0, 2.0], "name": "x"}))
    meta = load_pickle_metadata(path, expected_sha256=sha)
    assert meta["type"] == "dict"
    assert meta["len"] == 2
    assert meta["payload_sha256"] == sha


def test_loader_binds_consumed_bytes_to_frozen_sha(tmp_path: Path) -> None:
    payload = pickle.dumps({"a": 1})
    path, sha = _write(tmp_path, "candidate", payload)
    path.write_bytes(payload[:-1] + b"\x00")
    with pytest.raises(PayloadDigestMismatchError):
        load_pickle_metadata(path, expected_sha256=sha)


def test_frozen_sha_is_required(tmp_path: Path) -> None:
    path, _ = _write(tmp_path, "candidate", pickle.dumps([1]))
    with pytest.raises(IsolatedPickleError, match="expected_sha256"):
        load_pickle_metadata(path)


def test_loader_rejects_disallowed_global(tmp_path: Path) -> None:
    class Evil:
        def __reduce__(self):
            return (os.system, ("true",))

    path, sha = _write(tmp_path, "evil", pickle.dumps(Evil()))
    with pytest.raises(IsolatedPickleError, match="disallowed global"):
        load_pickle_metadata(path, expected_sha256=sha)


def test_loader_does_not_execute_the_payload(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"

    class Evil:
        def __reduce__(self):
            return (os.system, (f"touch {marker}",))

    path, sha = _write(tmp_path, "evil-exec", pickle.dumps(Evil()))
    with pytest.raises(IsolatedPickleError):
        load_pickle_metadata(path, expected_sha256=sha)
    assert not marker.exists()


def test_loader_rejects_oversized_or_empty_payload(tmp_path: Path) -> None:
    empty, empty_sha = _write(tmp_path, "empty", b"")
    with pytest.raises(IsolatedPickleError, match="allowed range"):
        load_pickle_metadata(empty, expected_sha256=empty_sha)
    big, big_sha = _write(tmp_path, "big", b"\x80\x04" + b"0" * 100)
    with pytest.raises(IsolatedPickleError, match="allowed range"):
        load_pickle_metadata(big, expected_sha256=big_sha, max_bytes=8)


def test_single_mol_is_inspected(tmp_path: Path) -> None:
    mol = _mol("CCO", 7)
    path, sha = _write(tmp_path, "mol", pickle.dumps(mol))
    meta = _load(path, sha)
    assert meta["shape"] == "single_mol"
    assert meta["roles"] == ["UNVERIFIED"]
    element = meta["elements"][0]
    assert element["atoms"] == mol.GetNumAtoms()
    assert element["bonds"] == mol.GetNumBonds()
    assert element["has_hydrogens"] is True
    assert element["coords_finite"] is True
    assert element["coords_shape_ok"] is True
    assert element["all_conformers_3d"] is True
    assert element["conformer_meta"][0]["bbox"]["min"][0] <= element["conformer_meta"][0]["bbox"]["max"][0]


def test_two_mol_tuple_records_both_elements(tmp_path: Path) -> None:
    pair = (_mol("CCO", 7), _mol("c1ccccc1", 11))
    path, sha = _write(tmp_path, "pair", pickle.dumps(pair))
    meta = _load(path, sha)
    assert meta["shape"] == "mol_pair"
    assert len(meta["elements"]) == 2
    assert meta["roles"] == ["UNVERIFIED", "UNVERIFIED"]
    first, second = meta["elements"]
    assert first["atoms"] != second["atoms"]
    assert first["elements"] != second["elements"]
    assert all(element["coords_finite"] for element in meta["elements"])


def test_tuple_of_wrong_length_is_rejected(tmp_path: Path) -> None:
    path, sha = _write(
        tmp_path, "triple", pickle.dumps((_mol("CCO", 3), _mol("CO", 3), _mol("C", 3)))
    )
    with pytest.raises(IsolatedPickleError, match="2-element tuple"):
        _load(path, sha)


def test_tuple_with_non_mol_element_is_rejected(tmp_path: Path) -> None:
    path, sha = _write(tmp_path, "mixed", pickle.dumps((_mol("CCO", 3), {"not": "mol"})))
    with pytest.raises(IsolatedPickleError, match="2-element tuple"):
        _load(path, sha)


def test_real_allowlist_is_the_single_source() -> None:
    assert REAL_INPUT_ALLOWLIST["rdkit.Chem.rdchem"] == ("Mol",)
    assert "builtins" in REAL_INPUT_ALLOWLIST


def test_identity_pins_match_the_audited_runtime() -> None:
    identity = current_identity()
    assert_pinned(identity)
    assert identity.inspector_sha256 == PINNED["inspector_sha256"]
    wrong = LoaderIdentity(
        inspector_path=identity.inspector_path,
        inspector_sha256="0" * 64,
        rdkit_init_sha256=identity.rdkit_init_sha256,
        rdkit_rdchem_so_sha256=identity.rdkit_rdchem_so_sha256,
    )
    with pytest.raises(LoaderIdentityError, match="inspector_sha256"):
        assert_pinned(wrong)


def test_os_isolation_probe_blocks_writes_and_network() -> None:
    if not os_isolation_available():
        pytest.skip("bubblewrap unavailable in this environment")
    probe = probe_os_isolation()
    assert probe["available"] is True
    stdout = str(probe["stdout"])
    assert "allowed" not in stdout
    assert "denied" in stdout


def test_missing_os_isolation_fails_before_reading(tmp_path: Path, monkeypatch) -> None:
    import betelgeuze_engine_v2.docking.isolated_pickle_loader as loader

    monkeypatch.setattr(loader.shutil, "which", lambda name: None)
    loader._ISOLATION_CACHE.clear()
    with pytest.raises(IsolationUnavailableError):
        load_frozen_candidate(tmp_path / "missing", expected_sha256="0" * 64, user_site=USER_SITE)
    loader._ISOLATION_CACHE.clear()


def test_child_environment_guards_are_active() -> None:
    probe = probe_environment()
    assert probe["network"] == "blocked"
    assert probe["writes"] == "blocked"
    limits = probe["limits"]
    assert limits["as"] == [DEFAULT_MEMORY_BYTES, DEFAULT_MEMORY_BYTES]
    assert limits["cpu"][0] == 120
    assert limits["nofile"] == [64, 64]


def test_memory_limit_is_enforced_for_the_child() -> None:
    result = probe_allocation(256 * 1024 * 1024, memory_bytes=64 * 1024 * 1024)
    assert result["allocated"] is False
    assert result["error"] == "MemoryError"


def test_rdkit_runtime_is_visible_only_with_the_audited_path() -> None:
    with pytest.raises(IsolatedPickleError, match="No module named"):
        probe_import("rdkit")
    info = probe_import("rdkit", extra_paths=(USER_SITE,))
    assert info["version"] == "2022.09.5"
    assert DEFAULT_MAX_BYTES == 16 * 1024 * 1024


def test_real_entry_point_loads_a_two_mol_tuple(tmp_path: Path) -> None:
    if not os_isolation_available():
        raise AssertionError("OS isolation is unavailable; the real entry point cannot be verified")
    pair = (_mol("CCO", 7), _mol("c1ccccc1", 11))
    path, sha = _write(tmp_path, "pair", pickle.dumps(pair))
    meta = load_frozen_candidate(path, expected_sha256=sha, user_site=USER_SITE)
    assert meta["shape"] == "mol_pair"
    assert len(meta["elements"]) == 2
    assert meta["roles"] == ["UNVERIFIED", "UNVERIFIED"]
    identity = meta["identity"]
    assert identity["rdkit_init_sha256"] == PINNED["rdkit_init_sha256"]
    runtime = meta["runtime"]
    assert runtime["rdkit_sha256"] == PINNED["rdkit_init_sha256"]
    assert runtime["rdkit_rdchem_sha256"] == PINNED["rdkit_rdchem_so_sha256"]
    assert runtime["rdkit_file"].startswith(str(Path(USER_SITE).resolve()))


def test_real_entry_point_rejects_a_tampered_payload(tmp_path: Path) -> None:
    path, sha = _write(tmp_path, "pair", pickle.dumps((_mol("CCO", 3), _mol("CO", 3))))
    path.write_bytes(path.read_bytes()[:-1] + b"\x00")
    with pytest.raises(PayloadDigestMismatchError):
        load_frozen_candidate(path, expected_sha256=sha, user_site=USER_SITE)


def test_real_entry_point_rejects_a_wrong_runtime_identity(tmp_path: Path, monkeypatch) -> None:
    import betelgeuze_engine_v2.docking.isolated_pickle_loader as loader

    def _reject(user_site):
        raise LoaderIdentityError("runtime identity does not match the pinned audit")

    monkeypatch.setattr(loader, "assert_runtime_matches", _reject)
    with pytest.raises(LoaderIdentityError):
        load_frozen_candidate(tmp_path / "never-opened", expected_sha256="0" * 64, user_site=USER_SITE)


def test_pinned_runtime_files_exist_and_match_pins() -> None:
    identity = runtime_identity(USER_SITE)
    assert identity["rdkit_init_sha256"] == PINNED["rdkit_init_sha256"]
    assert identity["rdkit_rdchem_so_sha256"] == PINNED["rdkit_rdchem_so_sha256"]


def test_tuple_contract_violation_is_classified_through_the_real_child(tmp_path: Path) -> None:
    """A 3-tuple must surface as a format mismatch, not a generic loader error."""

    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("CCO"))
    AllChem.EmbedMolecule(mol, randomSeed=3)
    payload = pickle.dumps((mol, mol, mol))
    path, sha = _write(tmp_path, "triple", payload)
    with pytest.raises(PayloadFormatMismatchError) as caught:
        load_frozen_candidate(path, expected_sha256=sha, user_site=USER_SITE)
    assert "tuple[3]" in str(caught.value)


def test_real_entry_point_accepts_a_remaining_time_timeout(tmp_path: Path) -> None:
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("CCO"))
    AllChem.EmbedMolecule(mol, randomSeed=5)
    path, sha = _write(tmp_path, "pair", pickle.dumps((mol, mol)))
    meta = load_frozen_candidate(
        path, expected_sha256=sha, user_site=USER_SITE, timeout_seconds=30.0
    )
    assert meta["shape"] == "mol_pair"
