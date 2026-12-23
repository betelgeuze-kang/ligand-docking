"""Step 1 P0.1/P0.2 regression tests: stereochemistry preservation and strict I/O."""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
import torch

from betelgeuze_app import docking_conformers
from betelgeuze_app.docking_conformers import generate_ligand_conformers
from betelgeuze_engine_v2.docking.p0_validity.stereochemistry import (
    canonical_isomeric_smiles_from_system,
    check_stereochemistry_3d,
)
from betelgeuze_engine_v2.io import (
    PDBParseError,
    SDFParseError,
    parse_pdb,
    parse_sdf_v2000,
    sdf_v2000_string,
)

MANIFEST = Path("/tmp/betelgeuze_diag_casf50/manifest.json")
CHIRAL_IDS = (
    "3fv1", "3g0w", "2j7h", "1eby", "1g2k",
    "1h22", "1h23", "1nc3", "1ps3",
)
CODE3_IDS = ("3n86", "1k1i", "1lpg", "1o3f", "1o5b", "1owh", "1oyt", "1p1n")


def _cases() -> dict[str, dict]:
    if not MANIFEST.is_file():
        pytest.skip("Step 1 diagnostic manifest unavailable")
    return {c["pdb_id"]: c for c in json.loads(MANIFEST.read_text())["cases"]}


def _sdf(atom_lines: list[str], bond_lines: list[str], parity: list[int] | None = None) -> str:
    lines = ["mol", "  test", "", f"{len(atom_lines):3d}{len(bond_lines):3d}  0  0  0  0            999 V2000"]
    for index, (line, parity_code) in enumerate(zip(atom_lines, parity or [0] * len(atom_lines))):
        lines.append(line[:39] + f"{parity_code:3d}" + line[42:])
    lines.extend(bond_lines)
    return "\n".join(lines + ["M  END", "$$$$", ""])


def _atom(x: float, y: float, z: float, element: str, charge_code: int = 0) -> str:
    return (
        f"{x:10.4f}{y:10.4f}{z:10.4f} {element:<3}{0:2d}{charge_code:3d}"
        "  0  0  0  0  0  0  0  0  0  0  0  0"
    )


@pytest.mark.parametrize("case_id", CHIRAL_IDS)
def test_conformers_preserve_canonical_3d_isomeric_smiles_for_chiral_cases(case_id: str) -> None:
    case = _cases()[case_id]
    ligand = parse_sdf_v2000(Path(case["init_sdf"]).read_text(), source_id=case_id)
    input_coordinates = ligand.coordinates[0].to(torch.float64).clone()
    reference = canonical_isomeric_smiles_from_system(ligand, input_coordinates)
    conformers, metadata = generate_ligand_conformers(
        ligand, max_conformers=4, seed=7, rmsd_threshold=0.5
    )
    assert len(conformers) >= 2
    assert torch.equal(conformers[0], input_coordinates)
    validation = metadata["stereochemistry_validation"]
    assert metadata["stereochemistry_fail_closed"] is False
    assert validation["fail_closed"] is False
    assert validation["reference_isomeric_smiles"] == reference
    assert validation["all_selected_match_reference"] is True
    for conformer in conformers:
        assert conformer.shape == input_coordinates.shape
        assert torch.isfinite(conformer).all()
        assert check_stereochemistry_3d(ligand, input_coordinates, conformer)["matches"] is True
    # A mirrored pose is rejected by the same gate.
    mirrored = input_coordinates.clone()
    mirrored[:, 0] *= -1.0
    assert check_stereochemistry_3d(ligand, input_coordinates, mirrored)["matches"] is False


def test_conformer_stereo_fail_closed_never_emits_inverted_pose() -> None:
    case = _cases()["1nc3"]
    ligand = parse_sdf_v2000(Path(case["init_sdf"]).read_text(), source_id="1nc3")
    input_coordinates = ligand.coordinates[0].to(torch.float64).clone()

    def reject_non_input(profile, coordinates, *, chem=None):
        same = torch.equal(torch.as_tensor(coordinates, dtype=torch.float64), input_coordinates)
        return {
            "checked": True,
            "matches": bool(same),
            "reference_isomeric_smiles": profile["reference_isomeric_smiles"],
            "pose_isomeric_smiles": profile["reference_isomeric_smiles"] if same else "INVERTED",
            "method": "test_stub",
        }

    with mock.patch.object(docking_conformers, "validate_pose_against_reference", reject_non_input):
        conformers, metadata = generate_ligand_conformers(
            ligand, max_conformers=4, seed=7, rmsd_threshold=0.5
        )
    assert len(conformers) == 1
    assert torch.equal(conformers[0], input_coordinates)
    assert metadata["stereochemistry_fail_closed"] is True
    assert metadata["stereochemistry_rejected_count"] > 0
    assert "3d_stereochemistry_validation" in metadata["fallback_reason"]


def test_sdf_v2000_stereo_codes_roundtrip_and_wedge_hash_preserved() -> None:
    atom_lines = [
        _atom(0.0, 0.0, 0.0, "C"),
        _atom(1.5, 0.0, 0.0, "C"),
        _atom(2.2, 1.2, 0.0, "C"),
        _atom(3.7, 1.2, 0.0, "C"),
    ]
    bond_lines = [
        f"{1:3d}{2:3d}{1:3d}{1:3d}  0  0  0",  # up wedge
        f"{2:3d}{3:3d}{2:3d}{3:3d}  0  0  0",  # cis/trans either
        f"{3:3d}{4:3d}{1:3d}{6:3d}  0  0  0",  # hash
        f"{4:3d}{1:3d}{1:3d}{4:3d}  0  0  0",  # either single
        f"{2:3d}{4:3d}{1:3d}{0:3d}  0  0  0",  # none
    ]
    system = parse_sdf_v2000(
        _sdf(atom_lines, bond_lines, parity=[1, 2, 0, 0]), source_id="stereo-codes"
    )
    assert [bond.metadata["molfile_bond_stereo_code"] for bond in system.bonds] == [1, 3, 6, 4, 0]
    assert [bond.stereo for bond in system.bonds] == ["up", "either", "down", "either", "none"]
    assert [atom.metadata["molfile_atom_parity_code"] for atom in system.atoms] == [1, 2, 0, 0]
    text, _receipt = sdf_v2000_string(system, title="roundtrip")
    again = parse_sdf_v2000(text, source_id="roundtrip")
    assert [bond.metadata["molfile_bond_stereo_code"] for bond in again.bonds] == [1, 3, 6, 4, 0]
    assert [atom.metadata["molfile_atom_parity_code"] for atom in again.atoms] == [1, 2, 0, 0]
    with pytest.raises(SDFParseError, match="stereo"):
        parse_sdf_v2000(_sdf(atom_lines[:2], [f"{1:3d}{2:3d}{1:3d}{2:3d}  0  0  0"]), source_id="bad")


def test_legacy_code3_sdf_crash_cases_parse_cleanly() -> None:
    cases = _cases()
    for case_id in CODE3_IDS:
        system = parse_sdf_v2000(Path(cases[case_id]["init_sdf"]).read_text(), source_id=case_id)
        assert system.atom_count > 0
        assert any(bond.metadata.get("molfile_bond_stereo_code") == 3 for bond in system.bonds)


def test_pdb_occupancy_policy_preserve_exclude_reject_and_1c5z_audit() -> None:
    case = _cases()["1c5z"]
    text = Path(case["receptor_pdb"]).read_text()
    preserved = parse_pdb(text, source_id="1c5z", zero_occupancy_policy="preserve")
    audit = preserved.metadata["occupancy_audit"]
    # Empirical audit of 1c5z: atoms[60..64] have malformed occupancy 1.16;
    # true occupancy==0.0 atoms are indices 265-268 and 637-639.
    assert audit["zero_occupancy_atom_count"] == 7
    assert audit["zero_occupancy_atom_indices"] == [265, 266, 267, 268, 637, 638, 639]
    assert audit["out_of_range_occupancy_atom_indices"] == [60, 61, 62, 63, 64]
    assert audit["out_of_range_occupancy_original_occupancies"] == [1.16] * 5
    assert audit["clamped_occupancy_atom_indices"] == [60, 61, 62, 63, 64]
    assert preserved.atom_count == 2002
    assert preserved.atoms[60].occupancy == 1.0
    assert preserved.atoms[60].metadata["occupancy_original"] == 1.16
    assert preserved.atoms[265].occupancy == 0.0
    assert preserved.atoms[265].metadata["occupancy_policy_applied"] == "zero_occupancy_preserved"

    excluded = parse_pdb(text, source_id="1c5z", zero_occupancy_policy="exclude")
    assert excluded.atom_count == 2002 - 7
    assert excluded.metadata["occupancy_audit"]["excluded_atom_count"] == 7
    with pytest.raises(PDBParseError, match="zero occupancy"):
        parse_pdb(text, zero_occupancy_policy="reject")
    with pytest.raises(PDBParseError, match="out-of-range occupancy"):
        parse_pdb(text, out_of_range_occupancy_policy="reject")
