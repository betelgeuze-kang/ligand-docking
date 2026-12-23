"""Step 1 P0.3 regression tests: stereochemistry and PoseBusters min-distance gates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import torch

from betelgeuze_app.docking_pipeline import _evaluated_sort_key
from betelgeuze_engine_v2.docking.p0_validity import diagnose_pose
from betelgeuze_engine_v2.io import parse_sdf_v2000

MANIFEST = Path("/tmp/betelgeuze_diag_casf50/manifest.json")


def _case(case_id: str) -> dict:
    if not MANIFEST.is_file():
        pytest.skip("Step 1 diagnostic manifest unavailable")
    cases = {c["pdb_id"]: c for c in json.loads(MANIFEST.read_text())["cases"]}
    return cases[case_id]


def _carbon_chain_sdf() -> str:
    lines = [
        "chain", "  test", "",
        "  3  2  0  0  0  0            999 V2000",
        "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
        "    1.5000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
        "    2.5000    1.2000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
        "  1  2  1  0", "  2  3  1  0", "M  END", "$$$$", "",
    ]
    return "\n".join(lines)


def test_stereochemistry_mismatch_marks_pose_invalid_with_explicit_reason() -> None:
    case = _case("1nc3")
    ligand = parse_sdf_v2000(Path(case["init_sdf"]).read_text(), source_id="1nc3")
    coordinates = ligand.coordinates[0].to(torch.float64).clone()
    receptor_coordinates = torch.tensor([[100.0, 100.0, 100.0]], dtype=torch.float64)
    bond_pairs = tuple((bond.atom_i, bond.atom_j) for bond in ligand.bonds)
    elements = [atom.element for atom in ligand.atoms]

    valid = diagnose_pose(
        coordinates,
        elements,
        receptor_coordinates,
        ["C"],
        bond_pairs=bond_pairs,
        reference_ligand_system=ligand,
        reference_ligand_coordinates=coordinates,
    )
    assert valid.stereochemistry_checked is True
    assert valid.stereochemistry_matches is True
    assert valid.checks["stereochemistry_preserved"] is True
    assert valid.valid is True
    assert "stereochemistry_mismatch" not in valid.blockers

    mirrored = coordinates.clone()
    mirrored[:, 0] *= -1.0
    invalid = diagnose_pose(
        mirrored,
        elements,
        receptor_coordinates,
        ["C"],
        bond_pairs=bond_pairs,
        reference_ligand_system=ligand,
        reference_ligand_coordinates=coordinates,
    )
    assert invalid.stereochemistry_checked is True
    assert invalid.stereochemistry_matches is False
    assert invalid.checks["stereochemistry_preserved"] is False
    assert "stereochemistry_mismatch" in invalid.blockers
    assert invalid.valid is False


def test_posebusters_minimum_distance_to_protein_ratio_formula_and_cutoff() -> None:
    ligand = parse_sdf_v2000(_carbon_chain_sdf(), source_id="chain")
    coordinates = ligand.coordinates[0].to(torch.float64)
    bond_pairs = ((0, 1), (1, 2))
    elements = [atom.element for atom in ligand.atoms]
    # PoseBusters redock config: vdw radii C=1.70; sum=3.40; cutoff ratio=0.75.
    # Receptor atom placed 2.54/2.56 A from ligand atom 2 at index 2 gives ratios
    # 0.74705... (<0.75) and 0.75294... (>=0.75).
    for distance, expected_pass in ((2.54, False), (2.56, True)):
        receptor = torch.tensor([[2.5 + distance, 1.2, 0.0]], dtype=torch.float64)
        diagnostic = diagnose_pose(
            coordinates,
            elements,
            receptor,
            ["C"],
            bond_pairs=bond_pairs,
            reference_ligand_system=ligand,
            reference_ligand_coordinates=coordinates,
        )
        assert diagnostic.posebusters_minimum_distance_checked is True
        assert diagnostic.posebusters_minimum_distance_ratio == pytest.approx(
            distance / 3.4, abs=1e-9
        )
        assert diagnostic.posebusters_minimum_distance_passed is expected_pass
        assert diagnostic.checks["minimum_distance_to_protein"] is expected_pass
        if expected_pass:
            assert "minimum_distance_to_protein" not in diagnostic.blockers
            assert diagnostic.valid is True
        else:
            assert "minimum_distance_to_protein" in diagnostic.blockers
            assert diagnostic.valid is False


def test_validity_first_sort_preserves_scorer_order_within_valid_group() -> None:
    items = [
        {"candidate_id": "invalid-best", "score": 0.0, "validity": {"valid": False}},
        {"candidate_id": "valid-worse", "score": -2.0, "validity": {"valid": True}},
        {"candidate_id": "valid-better", "score": -5.0, "validity": {"valid": True}},
        {"candidate_id": "invalid-next", "score": 1.0, "validity": {"valid": False}},
    ]
    ordered = sorted(items, key=_evaluated_sort_key)
    assert [item["candidate_id"] for item in ordered] == [
        "valid-better",
        "valid-worse",
        "invalid-best",
        "invalid-next",
    ]

def test_posebusters_unknown_element_radius_fails_closed() -> None:
    ligand = parse_sdf_v2000(_carbon_chain_sdf(), source_id="chain")
    coordinates = ligand.coordinates[0].to(torch.float64)
    with pytest.raises(ValueError, match="unsupported element"):
        diagnose_pose(
            coordinates,
            [atom.element for atom in ligand.atoms],
            torch.tensor([[10.0, 0.0, 0.0]], dtype=torch.float64),
            ["XX"],
            bond_pairs=((0, 1), (1, 2)),
            reference_ligand_system=ligand,
            reference_ligand_coordinates=coordinates,
        )


def test_posebusters_ignore_types_allows_metal_coordination_and_blocks_protein_clash() -> None:
    # 3-atom ligand (O-C-C) so internal nonbonded pair (0,2) is evaluated cleanly.
    sdf = "\n".join([
        "co_lig", "  test", "",
        "  3  2  0  0  0  0            999 V2000",
        "    0.0000    0.0000    0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0",
        "    1.4000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
        "    2.4000    1.2000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
        "  1  2  1  0", "  2  3  1  0", "M  END", "$$$$", "",
    ])
    ligand = parse_sdf_v2000(sdf, source_id="co_lig")
    lig_coords = ligand.coordinates[0].to(torch.float64)
    lig_elements = [atom.element for atom in ligand.atoms]

    # Case 1: ZN metal ion at 2.0 A from ligand O (vdW ratio 2.0/(1.55+2.10)=0.548 < 0.75),
    # plus water O at 2.0 A, cofactor O at 2.0 A, and protein C at 4.0 A.
    # PoseBusters ignore_types=[hydrogens, organic_cofactors, inorganic_cofactors, waters]
    # excludes ZN, water, and cofactor, so minimum_distance_to_protein and valid must PASS.
    rec_coords_coord = torch.tensor(
        [
            [-2.0, 0.0, 0.0],   # ZN inorganic cofactor coordination bond
            [0.0, 2.0, 0.0],    # water O
            [0.0, -2.0, 0.0],   # organic cofactor O
            [0.0, 0.0, 4.0],    # protein C (safe distance)
        ],
        dtype=torch.float64,
    )
    diag_metal = diagnose_pose(
        lig_coords,
        lig_elements,
        rec_coords_coord,
        ["ZN", "O", "O", "C"],
        receptor_roles=["receptor", "water", "cofactor", "receptor"],
        bond_pairs=((0, 1), (1, 2)),
        reference_ligand_system=ligand,
        reference_ligand_coordinates=lig_coords,
    )
    assert diag_metal.posebusters_minimum_distance_checked is True
    assert diag_metal.posebusters_minimum_distance_passed is True
    assert diag_metal.posebusters_receptor_atom_count == 1
    assert diag_metal.checks["minimum_distance_to_protein"] is True
    assert "minimum_distance_to_protein" not in diag_metal.blockers
    assert diag_metal.valid is True

    # Case 2: Protein heavy atom O at 2.0 A from ligand O (vdW ratio 2.0/3.10=0.645 < 0.75)
    # must be rejected as a non-bonded steric clash.
    rec_coords_clash = torch.tensor(
        [
            [-2.0, 0.0, 0.0],   # protein O clash (ratio < 0.75)
            [0.0, 0.0, 4.0],    # protein C
        ],
        dtype=torch.float64,
    )
    diag_clash = diagnose_pose(
        lig_coords,
        lig_elements,
        rec_coords_clash,
        ["O", "C"],
        receptor_roles=["receptor", "receptor"],
        bond_pairs=((0, 1), (1, 2)),
        reference_ligand_system=ligand,
        reference_ligand_coordinates=lig_coords,
    )
    assert diag_clash.posebusters_minimum_distance_checked is True
    assert diag_clash.posebusters_minimum_distance_passed is False
    assert diag_clash.posebusters_minimum_distance_ratio < 0.75
    assert diag_clash.checks["minimum_distance_to_protein"] is False
    assert "minimum_distance_to_protein" in diag_clash.blockers
    assert diag_clash.valid is False


def test_p0_validity_caches_are_content_hashed_not_id_keyed() -> None:
    import gc
    from betelgeuze_engine_v2.docking.p0_validity import diagnostics, stereochemistry

    ligand = parse_sdf_v2000(_carbon_chain_sdf(), source_id="chain")
    lig_coords = ligand.coordinates[0].to(torch.float64)
    lig_elems = [atom.element for atom in ligand.atoms]

    # Clear caches, run one clashing receptor, drop it so Python can reuse its
    # address, then allocate a non-clashing receptor and verify zero stale hits
    # and strictly content-hash (SHA-256) keys.
    diagnostics._RECEPTOR_PREP_CACHE.clear()
    diagnostics._RECEPTOR_CELL_CACHE.clear()
    stereochemistry._REFERENCE_PROFILE_CACHE.clear()

    rec_clash = torch.tensor([[2.5 + 2.0, 1.2, 0.0]], dtype=torch.float64)
    d1 = diagnose_pose(
        lig_coords,
        lig_elems,
        rec_clash,
        ["C"],
        bond_pairs=((0, 1), (1, 2)),
        reference_ligand_system=ligand,
        reference_ligand_coordinates=lig_coords,
    )
    assert d1.valid is False
    assert "minimum_distance_to_protein" in d1.blockers

    # Verify cache keys are 64-char hex SHA-256 digests, never int object id()s.
    for key in diagnostics._RECEPTOR_PREP_CACHE:
        assert isinstance(key[0], str) and len(key[0]) == 64
    for key in diagnostics._RECEPTOR_CELL_CACHE:
        assert isinstance(key[0], str) and len(key[0]) == 64
    for key in stereochemistry._REFERENCE_PROFILE_CACHE:
        assert isinstance(key[0], str) and len(key[0]) == 64
        assert isinstance(key[1], str) and len(key[1]) == 64

    del rec_clash
    gc.collect()

    rec_safe = torch.tensor([[2.5 + 4.0, 1.2, 0.0]], dtype=torch.float64)
    d2 = diagnose_pose(
        lig_coords,
        lig_elems,
        rec_safe,
        ["C"],
        bond_pairs=((0, 1), (1, 2)),
        reference_ligand_system=ligand,
        reference_ligand_coordinates=lig_coords,
    )
    assert d2.valid is True
    assert d2.posebusters_minimum_distance_passed is True
    assert len(diagnostics._RECEPTOR_PREP_CACHE) >= 2


def test_modified_amino_acid_hetatm_treated_as_receptor_not_cofactor() -> None:
    from betelgeuze_app.docking_pipeline import _receptor_validity_roles
    from betelgeuze_engine_v2.io import parse_pdb

    # MSE (selenomethionine), SEP (phosphoserine), TPO (phosphothreonine),
    # PTR (phosphotyrosine) appear as HETATM in RCSB PDB files but are polymer
    # residues under PoseBusters protein.py (not cofactors), while HOH is water
    # and ATP is an organic cofactor.
    pdb_text = "\n".join([
        "ATOM      1  CA  ALA A   1      10.000  10.000  10.000  1.00 20.00           C",
        "HETATM    2  CA  MSE A   2       4.500   1.200   0.000  1.00 20.00           C",
        "HETATM    3  P   SEP A   3      12.000  10.000  10.000  1.00 20.00           P",
        "HETATM    4  OG1 TPO A   4      14.000  10.000  10.000  1.00 20.00           O",
        "HETATM    5  OH  PTR A   5      16.000  10.000  10.000  1.00 20.00           O",
        "HETATM    6  O   HOH A 101      18.000  10.000  10.000  1.00 20.00           O",
        "HETATM    7  PG  ATP A 201      20.000  10.000  10.000  1.00 20.00           P",
        "END",
    ]) + "\n"
    receptor = parse_pdb(pdb_text, source_id="mod_aa_test")
    roles = _receptor_validity_roles(receptor)
    assert roles == ("receptor", "receptor", "receptor", "receptor", "receptor", "water", "cofactor")

    # Verify MSE HETATM atom at 2.0 A from ligand C (ratio 2.0/3.4 = 0.588 < 0.75)
    # is caught as a real protein steric clash (NOT skipped as cofactor).
    ligand = parse_sdf_v2000(_carbon_chain_sdf(), source_id="chain")
    lig_coords = ligand.coordinates[0].to(torch.float64)
    diag = diagnose_pose(
        lig_coords,
        [atom.element for atom in ligand.atoms],
        receptor.coordinates[0].to(torch.float64),
        [atom.element for atom in receptor.atoms],
        receptor_roles=roles,
        bond_pairs=((0, 1), (1, 2)),
        reference_ligand_system=ligand,
        reference_ligand_coordinates=lig_coords,
    )
    assert diag.posebusters_minimum_distance_passed is False
    assert "minimum_distance_to_protein" in diag.blockers
    assert diag.valid is False


