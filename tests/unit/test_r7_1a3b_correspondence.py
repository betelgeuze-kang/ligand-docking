"""R7-1A-3B correspondence contract tests (design + synthetic scope)."""

from __future__ import annotations

import json
from pathlib import Path

from betelgeuze_engine_v2.docking.ligand_residue_correspondence import (
    AMBIGUOUS,
    CONTRACT,
    MATCHED_UNIQUE,
    NO_MATCH,
    NOT_SUBSET,
    SUBSET_CONSISTENT,
    atom_order_contract,
    freeze_complex_pdbs,
    match_ligand,
    parse_residues,
    pocket_subset_contract,
    unit_plausibility,
)


def _het(name: str, chain: str, seq: str, atoms: list[tuple[str, str]]) -> str:
    lines = []
    for i, (atom, element) in enumerate(atoms, start=1):
        lines.append(
            f"HETATM{i:5d} {atom:<4s} {name:>3s} {chain}{seq:>4s}    "
            f"{0.0:8.3f}{0.0:8.3f}{0.0:8.3f}{1.00:6.2f}{20.00:6.2f}          {element:>2s}"
        )
    return "\n".join(lines)


HUP = _het("HUP", "A", "1540", [(f"C{i}", "C") for i in range(15)] + [("N1", "N"), ("N2", "N"), ("O1", "O")])
J6A = _het("1J6", "A", "1201", [(f"C{i}", "C") for i in range(18)] + [(f"N{i}", "N") for i in range(5)] + [("O1", "O")])
J6B = _het("1J6", "B", "1201", [(f"C{i}", "C") for i in range(18)] + [(f"N{i}", "N") for i in range(5)] + [("O1", "O")])
WATER = _het("HOH", "A", "2001", [("O", "O")])


def test_unique_ligand_match_ignores_water():
    residues = parse_residues(HUP + "\n" + WATER)
    result = match_ligand({"C": 15, "N": 2, "O": 1}, residues)
    assert result.status == MATCHED_UNIQUE
    assert result.matched == ("HUP:A:1540 ",)
    assert "HOH" not in "".join(result.matched)


def test_multiple_identical_residues_are_ambiguous_not_guessed():
    residues = parse_residues(J6A + "\n" + J6B)
    result = match_ligand({"C": 18, "N": 5, "O": 1}, residues)
    assert result.status == AMBIGUOUS
    assert result.matched == ()
    assert result.candidates == ("1J6:A:1201 ", "1J6:B:1201 ")


def test_composition_mismatch_is_no_match():
    residues = parse_residues(HUP)
    assert match_ligand({"C": 15, "N": 2, "O": 2}, residues).status == NO_MATCH


def test_pocket_subset_contract():
    ok = pocket_subset_contract({"C": 110, "N": 22, "O": 28}, {"C": 400, "N": 90, "O": 120, "S": 5})
    assert ok.status == SUBSET_CONSISTENT
    bad = pocket_subset_contract({"C": 500}, {"C": 400})
    assert bad.status == NOT_SUBSET


def test_atom_order_contract():
    assert atom_order_contract(("C", "N", "O"), ("C", "N", "O")) == "ORDER_EQUAL"
    assert atom_order_contract(("C", "N", "O"), ("N", "C", "O")) == "PERMUTATION_REQUIRED"
    assert atom_order_contract(("C", "N"), ("C", "O")) == "ORDER_MISMATCH"


def test_unit_plausibility_angstrom_vs_nanometer():
    angstrom = [(0.0, 0.0, 0.0), (1.5, 0.0, 0.0), (1.5, 1.4, 0.0), (0.0, 1.4, 0.0)]
    nanometre = [(x * 0.1, y * 0.1, z * 0.1) for x, y, z in angstrom]
    assert unit_plausibility(angstrom)["status"] == "PLAUSIBLE_ANGSTROM"
    assert unit_plausibility(nanometre)["status"] == "NANOMETER_SUSPECT"


def test_freeze_records_sha_and_composition(tmp_path: Path):
    pdb = tmp_path / "x_complex.pdb"
    pdb.write_text(HUP + "\n")
    out = tmp_path / "freeze.json"
    manifest = freeze_complex_pdbs([pdb], out)
    assert manifest["contract"] == CONTRACT
    assert manifest["generator"] == "GENERATOR_UNVERIFIED"
    entry = manifest["artifacts"][str(pdb)]
    assert entry["sha256"] == __import__("hashlib").sha256(pdb.read_bytes()).hexdigest()
    assert entry["residues"][0]["key"] == "HUP:A:1540 "
    assert json.loads(out.read_text()) == manifest


def test_chlorine_symbol_case_is_canonicalized():
    residue = parse_residues(_het("B2T", "A", "1", [("C1", "C"), ("CL1", "CL")]))
    assert match_ligand({"C": 1, "Cl": 1}, residue).status == MATCHED_UNIQUE


def test_assign_and_score_public_wrapper_matches_private_assignment() -> None:
    from betelgeuze_engine_v2.docking.ligand_residue_correspondence import _assign, assign_and_score

    elements = ("C", "C", "O")
    pose = [(0.0, 0.0, 0.0), (1.3, 0.0, 0.0), (2.2, 0.0, 0.0)]
    ref = [(0.1, 0.0, 0.0), (1.4, 0.0, 0.0), (2.3, 0.0, 0.0)]
    assert assign_and_score(elements, pose, elements, ref) == _assign(elements, pose, elements, ref)


def test_pocket_overlap_matches_brute_force_definition() -> None:
    import math

    from betelgeuze_engine_v2.docking.ligand_residue_correspondence import pocket_overlap

    pocket_elements = ("C", "N", "O", "C")
    pocket_xyz = [(0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (9.9, 0.0, 0.0), (2.0, 2.0, 0.0)]
    protein_elements = ("C", "N", "S", "O", "C", "N")
    protein_xyz = [(0.1, 0.0, 0.0), (5.4, 0.0, 0.0), (2.0, 2.0, 2.0),
                   (9.8, 0.0, 0.0), (30.0, 0.0, 0.0), (5.9, 0.0, 0.0)]
    brute = 0
    for element, point in zip(pocket_elements, pocket_xyz):
        best = min(
            (math.dist(point, other) for other_element, other in zip(protein_elements, protein_xyz)
             if other_element == element),
            default=math.inf,
        )
        if best <= 0.5:
            brute += 1
    result = pocket_overlap(pocket_elements, pocket_xyz, protein_elements, protein_xyz)
    assert result["matched"] == brute == 3
    assert result["status"] == "PARTIAL_SUBSET"
