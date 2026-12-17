"""R7-1B REV4: reference connectivity and runner<->contract binding tests."""

from __future__ import annotations

from pathlib import Path
import csv

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract
from betelgeuze_engine_v2.docking import r7_selection_rules as rules
from tools.r7.run_coordinate_correspondence import (
    COMPLEX_CONTRACT,
    COMPLEX_FREEZE_CONTRACT,
    ROW_COLUMNS,
    _RowWriter,
    _heavy_bonds,
    evaluate_row,
)
from betelgeuze_engine_v2.docking.ligand_reference_connectivity import (
    parse_conect_bonds,
)
from betelgeuze_engine_v2.docking.ligand_residue_correspondence import (
    parse_protein_atoms,
    parse_residue_coords,
    parse_residues,
)


def _atom_line(record: str, serial: int, name: str, element: str, xyz) -> str:
    x, y, z = xyz
    atom_name = f" {name:<3s}"[:4]
    return (
        f"{record:<6s}{serial:>5d} {atom_name} LIG A   1    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}{1.00:>6.2f}{0.00:>6.2f}          "
        f"{element:>2s}"
    )


def _ligand_pdb(elements, coords) -> str:
    lines = []
    for serial, (element, xyz) in enumerate(zip(elements, coords), start=1):
        lines.append(_atom_line("HETATM", serial, element, element, xyz))
    for index in range(len(elements) - 1):
        a, b = index + 1, index + 2
        lines.append(f"CONECT{a:>5d}{b:>5d}")
        lines.append(f"CONECT{b:>5d}{a:>5d}")
    return "\n".join(lines) + "\n"


def _protein_pdb(coords, elements) -> str:
    lines = []
    for serial, (element, xyz) in enumerate(zip(elements, coords), start=101):
        lines.append(_atom_line("ATOM", serial, element, element, xyz))
    return "\n".join(lines) + "\n"


def _carboxylate(carbons=14, symmetric=False):
    elements = ["C"] * carbons + ["O", "O"]
    coords = [(float(i), 0.0, 0.0) for i in range(carbons)]
    coords.append((float(carbons - 1), 1.0, 0.0))
    coords.append(
        (float(carbons - 1), -1.0, 0.0)
        if symmetric
        else (float(carbons - 3), -1.2, 0.4)
    )
    return elements, coords


def _complex_data(elements, coords, *, with_bonds=True):
    pocket_elements = elements
    pdb_text = _ligand_pdb(elements, coords) + _protein_pdb(coords, pocket_elements)
    return {
        "residues": parse_residues(pdb_text),
        "residue_coords": parse_residue_coords(pdb_text),
        "residue_bonds": parse_conect_bonds(pdb_text) if with_bonds else {},
        "protein": parse_protein_atoms(pdb_text),
        "frame_evidence": contract.make_frame_evidence(
            kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
            source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
            fixture_id="synthetic-runner-fixture",
        ),
    }, pdb_text


def _meta(elements, coords):
    return {
        "shape": "mol_pair",
        "elements": [
            {
                "atoms": len(elements),
                "heavy_atoms": len(elements),
                "elements": list(elements),
                "coords": [list(xyz) for xyz in coords],
                "bonds": [[i, i + 1] for i in range(len(elements) - 1)],
                "has_hydrogens": False,
            },
            {
                "atoms": len(elements),
                "heavy_atoms": len(elements),
                "elements": list(elements),
                "coords": [list(xyz) for xyz in coords],
                "bonds": [],
                "has_hydrogens": False,
            },
        ],
    }


def test_conect_bonds_align_with_residue_atom_order():
    atoms = [
        ("C", (0.0, 0.0, 0.0)),
        ("C", (1.0, 0.0, 0.0)),
        ("O", (1.0, 1.0, 0.0)),
        ("O", (1.0, -1.0, 0.0)),
        ("H", (2.0, 0.0, 0.0)),
    ]
    lines = [
        _atom_line("HETATM", index + 1, element, element, xyz)
        for index, (element, xyz) in enumerate(atoms)
    ]
    lines += [
        "CONECT    1    2",
        "CONECT    2    1    3",
        "CONECT    2    4",
        "CONECT    3    2",
        "CONECT    5    1",  # hydrogen bonds are dropped
    ]
    pdb_text = "\n".join(lines) + "\n"
    bonds = parse_conect_bonds(pdb_text)
    key = next(iter(bonds))
    assert bonds[key] == ((0, 1), (1, 2), (1, 3))
    assert parse_residue_coords(pdb_text)[key][0] == ("C", "C", "O", "O", "H")


def test_residue_without_conect_has_no_bond_graph():
    elements, coords = _carboxylate(2)
    pdb = "\n".join(_atom_line("HETATM", i + 1, e, e, xyz) for i, (e, xyz) in enumerate(zip(elements, coords)))
    assert parse_conect_bonds(pdb + "\n") == {}


def test_heavy_bonds_are_renumbered_into_the_heavy_index_space():
    mol = {
        "bonds": [[0, 1], [1, 2], [2, 3]],
    }
    # atoms 0=C,1=H,2=C,3=O -> heavy atoms [0,2,3] -> local [0,1,2]
    assert _heavy_bonds(mol, [0, 2, 3]) == ((1, 2),)


def test_evaluate_row_uses_the_graph_contract():
    elements, coords = _carboxylate(14, symmetric=False)
    meta = _meta(elements, coords)
    complex_data, _ = _complex_data(elements, coords)
    row = evaluate_row(meta, complex_data)
    assert row["status"] == "PASS"
    assert row["correspondence_status"] == "UNIQUE_MAPPING"
    assert row["graph_scope"] == "ELEMENT_CONNECTIVITY_PRESERVING"
    assert row["metric_contract"] == "r7-1b7-correspondence/1.0.0"
    assert row["reference_frame_status"] == "SHARED_COMPLEX_FRAME"
    assert float(row["docking_rmsd_to_reference"]) < 1e-6
    assert row["pocket_status"] == "SUBSET_VERIFIED"
    assert row["exhaustive"] == "true"


def test_evaluate_row_without_reference_bonds_reports_element_only():
    elements, coords = _carboxylate(14, symmetric=False)
    meta = _meta(elements, coords)
    complex_data, _ = _complex_data(elements, coords, with_bonds=False)
    row = evaluate_row(meta, complex_data)
    assert row["status"] == "PASS"
    assert row["correspondence_status"] == "ELEMENT_ONLY_MAPPING"
    assert row["graph_scope"] == "ELEMENTS_ONLY"


def test_evaluate_row_rejects_non_isomorphic_ligand():
    pose_elements = ["C"] * 6
    pose_coords = [(float(i), float(i % 2), 0.0) for i in range(6)]
    ring_bonds = [[i, (i + 1) % 6] for i in range(6)]
    meta = {
        "shape": "mol_pair",
        "elements": [
            {
                "atoms": 6,
                "heavy_atoms": 6,
                "elements": pose_elements,
                "coords": [list(xyz) for xyz in pose_coords],
                "bonds": ring_bonds,
                "has_hydrogens": False,
            },
            {
                "atoms": 6,
                "heavy_atoms": 6,
                "elements": pose_elements,
                "coords": [list(xyz) for xyz in pose_coords],
                "bonds": [],
                "has_hydrogens": False,
            },
        ],
    }
    ref_text = "".join(
        [
            _ligand_pdb(pose_elements, pose_coords),
            "CONECT    1    2\nCONECT    2    3\nCONECT    3    1\n",
            "CONECT    4    5\nCONECT    5    6\nCONECT    6    4\n",
            _protein_pdb(pose_coords, pose_elements),
        ]
    )
    complex_data = {
        "residues": parse_residues(ref_text),
        "residue_coords": parse_residue_coords(ref_text),
        "residue_bonds": parse_conect_bonds(ref_text),
        "protein": parse_protein_atoms(ref_text),
    }
    row = evaluate_row(meta, complex_data)
    assert row["status"] == "FAILED"
    assert "valid atom mapping" in row["detail"]


def _two_copy_pdb(elements, coords):
    lines = []
    serial = 1
    for chain in ("A", "B"):
        for element, xyz in zip(elements, coords):
            x, y, z = xyz
            atom_name = f" {element:<3s}"[:4]
            lines.append(
                f"HETATM{serial:>5d} {atom_name} LIG {chain}   1    "
                f"{x:>8.3f}{y:>8.3f}{z:>8.3f}{1.00:>6.2f}{0.00:>6.2f}          {element:>2s}"
            )
            serial += 1
    count = len(elements)
    for offset in (0, count):
        for index in range(count - 1):
            a, b = offset + index + 1, offset + index + 2
            lines.append(f"CONECT{a:>5d}{b:>5d}")
            lines.append(f"CONECT{b:>5d}{a:>5d}")
    return "\n".join(lines) + "\n"


def _complex_from_text(pdb_text):
    return {
        "residues": parse_residues(pdb_text),
        "residue_coords": parse_residue_coords(pdb_text),
        "residue_bonds": parse_conect_bonds(pdb_text),
        "protein": parse_protein_atoms(pdb_text),
    }


def _tsv_roundtrip(tmp_path, row):
    row = {"target": "synthetic", "file": "synthetic", "role": "numbered_candidate", **row}
    path = tmp_path / "rows.tsv"
    writer = _RowWriter(path)
    try:
        writer.write(row)
    finally:
        writer.close()
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    assert list(rows[0]) == list(ROW_COLUMNS)
    return rules.decide(rows[0])


def test_tsv_roundtrip_reaches_primary(tmp_path):
    elements, coords = _carboxylate(14, symmetric=False)
    row = evaluate_row(_meta(elements, coords), _complex_data(elements, coords)[0])
    outcome = _tsv_roundtrip(tmp_path, row)
    assert outcome.eligibility == rules.PRIMARY
    assert outcome.primary
    assert outcome.metric_contract == COMPLEX_CONTRACT


def test_far_pose_is_kept_and_flagged(tmp_path):
    elements, coords = _carboxylate(14, symmetric=False)
    shifted = [(x + 5.0, y, z) for x, y, z in coords]
    meta = _meta(elements, coords)
    meta["elements"][0]["coords"] = [list(xyz) for xyz in shifted]
    row = evaluate_row(meta, _complex_data(elements, coords)[0])
    assert row["status"] == "PASS"
    assert row["reference_frame_status"] == "SHARED_COMPLEX_FRAME"
    assert abs(float(row["docking_rmsd_to_reference"]) - 5.0) < 0.01
    assert float(row["aligned_conformer_rmsd"]) < 1e-3
    outcome = _tsv_roundtrip(tmp_path, row)
    assert outcome.eligibility == rules.PRIMARY
    assert rules.FLAG_FRAME_OFFSET in outcome.flags


def test_multicopy_ligand_is_never_resolved_by_coordinates(tmp_path):
    elements, coords = _carboxylate(14, symmetric=False)
    pdb_text = _two_copy_pdb(elements, coords) + _protein_pdb(coords, elements)
    row = evaluate_row(_meta(elements, coords), _complex_from_text(pdb_text))
    assert row["status"] == "AMBIGUOUS"
    assert row["ligand_status"] == "AMBIGUOUS"
    assert row["ligand_key"] == ""
    assert row["copy_status"] == "AMBIGUOUS"
    outcome = _tsv_roundtrip(tmp_path, row)
    assert outcome.eligibility == rules.COPY_EQUIVALENCE_UNVERIFIED
    assert not outcome.primary


def test_element_only_roundtrip_is_sensitivity(tmp_path):
    elements, coords = _carboxylate(14, symmetric=False)
    complex_data, _ = _complex_data(elements, coords, with_bonds=False)
    row = evaluate_row(_meta(elements, coords), complex_data)
    assert row["correspondence_status"] == "ELEMENT_ONLY_MAPPING"
    assert row["graph_scope"] == "ELEMENTS_ONLY"
    outcome = _tsv_roundtrip(tmp_path, row)
    assert outcome.eligibility == rules.SENSITIVITY_ELEMENT_ONLY
    assert not outcome.primary


def test_freeze_and_calculation_contracts_are_separate():
    assert COMPLEX_FREEZE_CONTRACT == "r7-1a3b-correspondence/1.0.0"
    assert COMPLEX_CONTRACT == "r7-1b7-correspondence/1.0.0"
    assert COMPLEX_FREEZE_CONTRACT != COMPLEX_CONTRACT
    freeze = Path("r7-evidence/r7-1a3b/complex-freeze.json")
    if freeze.is_file():
        import json

        assert json.loads(freeze.read_text())["contract"] == COMPLEX_FREEZE_CONTRACT


def test_visited_above_total_is_an_internal_error():
    import pytest

    with pytest.raises(ValueError, match="visited exceeds total"):
        contract.summarize_samples((0.10,), visited=2, total=1)
    complete = contract.summarize_samples((0.10, 0.60), visited=2, total=2)
    assert complete["exhaustive"] is True
    partial = contract.summarize_samples((0.10,), visited=1, total=2)
    assert partial["exhaustive"] is False
    assert partial["status"] == contract.UNIQUENESS_UNVERIFIED


def test_preflight_only_reports_contracts(monkeypatch, capsys, tmp_path):
    import json

    from tools.r7 import run_coordinate_correspondence as runner

    monkeypatch.setattr(runner, "preflight", lambda *a, **k: {"freeze": "ok"})
    code = runner.main([
        "--manifest", str(tmp_path / "m.tsv"),
        "--data-dir", str(tmp_path),
        "--complex-freeze", str(tmp_path / "c.json"),
        "--out-dir", str(tmp_path),
        "--user-site", str(tmp_path),
        "--preflight-only",
    ])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "PREFLIGHT_OK"
    assert out["contracts"]["complex_freeze"] == "r7-1a3b-correspondence/1.0.0"
    assert out["contracts"]["correspondence"] == "r7-1b7-correspondence/1.0.0"
    assert out["contracts"]["frame_evidence"] == "r7-1b6-frame-evidence/1.0.0"


def test_preflight_only_aborts_without_claim(monkeypatch, capsys, tmp_path):
    import json

    from tools.r7 import run_coordinate_correspondence as runner

    def _fail(*a, **k):
        raise runner.PreflightError("bad freeze")

    monkeypatch.setattr(runner, "preflight", _fail)
    code = runner.main([
        "--manifest", str(tmp_path / "m.tsv"),
        "--data-dir", str(tmp_path),
        "--complex-freeze", str(tmp_path / "c.json"),
        "--out-dir", str(tmp_path),
        "--user-site", str(tmp_path),
        "--preflight-only",
    ])
    assert code == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ABORTED_PREFLIGHT"
    assert not list(tmp_path.glob("*claim*"))
