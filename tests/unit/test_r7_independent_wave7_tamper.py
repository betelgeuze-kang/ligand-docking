"""Independent Wave-7 QA: frozen-SHA bindings and tamper rejection.

Synthetic 37-atom ligand only (C15H19N2O+, 18 heavy + 19 H); no real CASF file
is read, no scorer is constructed or called.
"""

from __future__ import annotations

import dataclasses

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep

EXPLICIT_H_SMILES = "CC1=CC=CCC1C(=O)NCC2=CC=C(C)[NH+]=C2"
EXPECTED_ELEMENT_COUNTS = (("C", 15), ("H", 19), ("N", 2), ("O", 1))

EXPECTED_CASF_SHA = {
    "1gpk_ligand": "48613c7f493e0a8d575d7545009b7fdae577ee568aece4aee9f1a277b111f72d",
    "1gpk_159": "4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad",
    "1gpk_182": "c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038",
    "1gpk_194": "7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72",
    "1gpk_231": "747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe",
}
EXPECTED_REV7_ROWS_SHA = (
    "0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a"
)
APPROVED_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")


def _explicit_h_mol() -> Chem.Mol:
    mol = Chem.AddHs(Chem.MolFromSmiles(EXPLICIT_H_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=0xC0FFEE) == 0
    Chem.SanitizeMol(mol)
    assert mol.GetNumAtoms() == 37
    return mol


def _heavy_order(mol: Chem.Mol) -> tuple[str, ...]:
    return tuple(atom.GetSymbol() for atom in mol.GetAtoms() if atom.GetAtomicNum() > 1)


def _record(**overrides: object) -> prep.CASFCandidateRecord:
    mol = _explicit_h_mol()
    values: dict[str, object] = {
        "candidate_id": "1gpk_159",
        "target_id": "1gpk",
        "molecule": mol,
        "rev7_mapping_sha256": prep.APPROVED_REV7_MAPPING_SHAS["1gpk_159"],
        "casf_file_sha256": prep.FROZEN_CASF_FILE_SHA256["1gpk_159"],
        "expected_heavy_atom_count": 18,
        "expected_hydrogen_atom_count": 19,
        "expected_total_atom_count": 37,
        "expected_heavy_atom_order": _heavy_order(mol),
        "expected_element_counts": EXPECTED_ELEMENT_COUNTS,
        "expected_net_charge": 1,
    }
    values.update(overrides)
    return prep.CASFCandidateRecord(**values)  # type: ignore[arg-type]


def _prepared() -> prep.PreparedLigandRecord:
    return prep.prepare_ligand(_record())


def _expect(prepared: prep.PreparedLigandRecord, expected_code: str) -> None:
    with pytest.raises(prep.PreparationError) as info:
        prep.verify_prepared_ligand(prepared)
    assert info.value.code == expected_code


# ---------------------------------------------------------------------------
# Frozen SHA anchors and candidate set
# ---------------------------------------------------------------------------


def test_frozen_casf_sha_anchors_and_rev7_rows_sha_are_exact() -> None:
    assert prep.FROZEN_CASF_FILE_SHA256 == EXPECTED_CASF_SHA
    assert prep.REFERENCE_CASF_FILE_SHA256 == EXPECTED_CASF_SHA["1gpk_ligand"]
    assert prep.REV7_ROWS_SHA256 == EXPECTED_REV7_ROWS_SHA
    assert dict(prep.FROZEN_CASF_FILE_SHA256)["1gpk_159"].startswith("4039eeb7e307f573")
    assert prep.APPROVED_CANDIDATE_IDS == APPROVED_IDS
    assert set(prep.APPROVED_REV7_MAPPING_SHAS) == set(APPROVED_IDS)
    for candidate_id in APPROVED_IDS:
        digest = prep.APPROVED_REV7_MAPPING_SHAS[candidate_id]
        assert len(digest) == 64
        assert set(digest) <= set("0123456789abcdef")
    for name in (
        "CANDIDATE_SET_SHA256",
        "SELECTION_SHA256",
        "SELECTION_FILE_SHA256",
        "POPULATION_ROWS_SHA256",
        "FRAME_COMPLEX_SHA256",
        "FRAME_FREEZE_SHA256",
        "REFERENCE_MAPPING_SHA256",
    ):
        value = getattr(prep, name)
        assert isinstance(value, str) and len(value) == 64
        assert set(value) <= set("0123456789abcdef")


def test_expected_37_atom_composition_constants() -> None:
    assert prep.EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT == 18
    assert prep.EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT == 19
    assert prep.EXPECTED_CANDIDATE_ATOM_COUNT == 37
    assert prep.EXPECTED_CANDIDATE_ELEMENT_COUNTS == EXPECTED_ELEMENT_COUNTS
    assert prep.EXPECTED_NET_CHARGE == 1


def test_record_construction_rejects_casf_sha_tamper() -> None:
    with pytest.raises(prep.PreparationError) as info:
        _record(casf_file_sha256="f" * 64)
    assert info.value.code == prep.CASF_FILE_SHA_MISMATCH


def test_record_construction_rejects_mapping_sha_tamper() -> None:
    with pytest.raises(prep.PreparationError) as info:
        _record(rev7_mapping_sha256="f" * 64)
    assert info.value.code == prep.REV7_MAPPING_SHA_MISMATCH


def test_record_construction_rejects_chemistry_metadata_tamper() -> None:
    with pytest.raises(prep.PreparationError) as info:
        _record(expected_net_charge=0)
    assert info.value.code == prep.CHARGE_MISMATCH
    with pytest.raises(prep.PreparationError) as info:
        _record(expected_element_counts=(("C", 15), ("H", 18), ("N", 2), ("O", 1)))
    assert info.value.code == prep.ELEMENT_COMPOSITION_MISMATCH
    with pytest.raises(prep.PreparationError) as info:
        _record(expected_total_atom_count=36)
    assert info.value.code == prep.ATOM_COUNT_MISMATCH


# ---------------------------------------------------------------------------
# Prepared-ligand tamper rejection
# ---------------------------------------------------------------------------


def test_coordinate_tamper_rejected() -> None:
    original = _prepared()
    heavy = Chem.Mol(original.molecule)
    heavy_conf = heavy.GetConformer(0)
    position = heavy_conf.GetAtomPosition(0)
    heavy_conf.SetAtomPosition(0, (position.x + 0.01, position.y, position.z))
    _expect(
        dataclasses.replace(original, molecule=heavy),
        prep.HEAVY_ATOM_COORDINATE_CHANGED,
    )

    hydrogens = Chem.Mol(original.molecule)
    hydrogen_index = next(
        atom.GetIdx() for atom in hydrogens.GetAtoms() if atom.GetAtomicNum() == 1
    )
    hydrogen_conf = hydrogens.GetConformer(0)
    hydrogen_position = hydrogen_conf.GetAtomPosition(hydrogen_index)
    hydrogen_conf.SetAtomPosition(
        hydrogen_index,
        (
            hydrogen_position.x + 0.001,
            hydrogen_position.y,
            hydrogen_position.z,
        ),
    )
    _expect(
        dataclasses.replace(original, molecule=hydrogens),
        prep.SOURCE_COORDINATE_CHANGED,
    )


def test_atom_order_tamper_rejected() -> None:
    original = _prepared()
    reversed_mol = Chem.RenumberAtoms(original.molecule, list(reversed(range(37))))
    _expect(
        dataclasses.replace(original, molecule=reversed_mol),
        prep.ATOM_ORDER_MISMATCH,
    )
    tampered_order = dataclasses.replace(
        original, atom_order=tuple(reversed(original.atom_order))
    )
    _expect(tampered_order, prep.ATOM_ORDER_MISMATCH)


def test_element_tamper_rejected() -> None:
    original = _prepared()
    changed = Chem.Mol(original.molecule)
    hydrogen_index = next(
        atom.GetIdx() for atom in changed.GetAtoms() if atom.GetAtomicNum() == 1
    )
    changed.GetAtomWithIdx(hydrogen_index).SetAtomicNum(9)  # H -> F
    try:
        Chem.SanitizeMol(changed)
    except Exception:
        pass
    with pytest.raises(prep.PreparationError) as info:
        prep.verify_prepared_ligand(dataclasses.replace(original, molecule=changed))
    assert info.value.code in (
        prep.ATOM_ORDER_MISMATCH,
        prep.ELEMENT_COMPOSITION_MISMATCH,
        prep.SANITIZATION_FAILED,
    )

    declared = dataclasses.replace(
        original,
        expected_element_counts=(("C", 15), ("H", 18), ("N", 2), ("O", 1), ("F", 1)),
    )
    _expect(declared, prep.ELEMENT_COMPOSITION_MISMATCH)


def test_bond_graph_tamper_rejected() -> None:
    original = _prepared()
    broken = Chem.Mol(original.molecule)
    target_bond = None
    for bond in broken.GetBonds():
        if (
            bond.GetBondType() == Chem.BondType.DOUBLE
            and bond.GetBeginAtom().GetAtomicNum() == 6
            and bond.GetEndAtom().GetAtomicNum() == 6
        ):
            target_bond = bond
            break
    assert target_bond is not None
    target_bond.SetBondType(Chem.BondType.SINGLE)
    _expect(dataclasses.replace(original, molecule=broken), prep.TOPOLOGY_MISMATCH)


def test_charge_tamper_rejected() -> None:
    original = _prepared()
    _expect(
        dataclasses.replace(original, expected_net_charge=0),
        prep.CHARGE_MISMATCH,
    )
    _expect(
        dataclasses.replace(original, formal_charges=(0,) * 37),
        prep.CHARGE_MISMATCH,
    )
    charged = Chem.Mol(original.molecule)
    charged.GetAtomWithIdx(0).SetFormalCharge(1)
    with pytest.raises(prep.PreparationError) as info:
        prep.verify_prepared_ligand(dataclasses.replace(original, molecule=charged))
    assert info.value.code in (prep.CHARGE_MISMATCH, prep.RADICAL_UNSUPPORTED)
    _expect(
        dataclasses.replace(original, total_formal_charge=0),
        prep.CHARGE_MISMATCH,
    )


def test_hydrogen_parent_map_tamper_rejected() -> None:
    original = _prepared()
    pairs = [list(pair) for pair in original.hydrogen_parent_map]
    pairs[0][1] = (pairs[0][1] + 1) % 18
    bad_map = tuple((hydrogen, parent) for hydrogen, parent in pairs)
    _expect(
        dataclasses.replace(original, hydrogen_parent_map=bad_map),
        prep.HYDROGEN_PARENT_MAP_INVALID,
    )
    _expect(
        dataclasses.replace(
            original, hydrogen_parent_map=original.hydrogen_parent_map[:-1]
        ),
        prep.HYDROGEN_PARENT_MAP_INVALID,
    )
    _expect(
        dataclasses.replace(original, hydrogen_parent_map_sha256="f" * 64),
        prep.HYDROGEN_PARENT_MAP_INVALID,
    )
    # A map key must be a hydrogen index, not a heavy index.
    heavy_key = (0, 1) + tuple(original.hydrogen_parent_map[1:])
    _expect(
        dataclasses.replace(original, hydrogen_parent_map=heavy_key),
        prep.HYDROGEN_PARENT_MAP_INVALID,
    )


def test_policy_metadata_tamper_rejected() -> None:
    original = _prepared()
    _expect(
        dataclasses.replace(original, hydrogen_policy=prep.REBUILD_H_FROM_HEAVY),
        prep.INVALID_FIELD,
    )
    _expect(
        dataclasses.replace(original, preparation_policy=prep.REBUILD_H_FROM_HEAVY),
        prep.INVALID_FIELD,
    )
    _expect(
        dataclasses.replace(original, explicit_hydrogens_preserved=False),
        prep.INVALID_FIELD,
    )
    _expect(
        dataclasses.replace(original, coordinate_order_preserved=False),
        prep.INVALID_FIELD,
    )
    _expect(
        dataclasses.replace(original, prepared_coordinate_sha256="0" * 64),
        prep.SOURCE_COORDINATE_CHANGED,
    )
