"""Independent R7 QA: complex-level context integrity (receptor/reference/frame).

Self-contained synthetic fixtures only: no CASF input, no pickle loading, no
scoring.  These tests treat the correspondence row as an evidence carrier and
ask whether a row whose receptor context or reference frame changed can still
reach the selection rule's PRIMARY verdict.
"""

from __future__ import annotations

import hashlib

import pytest

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract
from betelgeuze_engine_v2.docking import r7_selection_rules as rules
from betelgeuze_engine_v2.docking.ligand_reference_connectivity import (
    parse_conect_bonds,
)
from betelgeuze_engine_v2.docking.ligand_residue_correspondence import (
    parse_protein_atoms,
    parse_residue_coords,
    parse_residues,
)
from tools.r7.run_coordinate_correspondence import evaluate_row

LIGAND_ELEMENTS = ("C", "C", "O")
LIGAND_COORDS = ((0.0, 0.0, 0.0), (1.5, 0.0, 0.0), (2.7, 0.0, 0.0))
PROTEIN_ELEMENTS = ("N", "N", "N")
FRAME_FREEZE = "b" * 64


def _atom(record: str, serial: int, element: str, xyz, *, resseq: int = 1) -> str:
    x, y, z = xyz
    return (
        f"{record:<6s}{serial:>5d} {element:>4s} LIG A{resseq:>4d}    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}{1.00:>6.2f}{0.00:>6.2f}"
        f"          {element:>2s}"
    )


def _pdb(
    *,
    ligand_residue_elements=LIGAND_ELEMENTS,
    ligand_residue_coords=LIGAND_COORDS,
    protein_elements=PROTEIN_ELEMENTS,
    protein_coords=LIGAND_COORDS,
    copies: int = 1,
) -> str:
    lines: list[str] = []
    serial = 1
    for copy in range(copies):
        base = serial
        for element, xyz in zip(ligand_residue_elements, ligand_residue_coords):
            lines.append(
                _atom("HETATM", serial, element, xyz, resseq=copy + 1)
            )
            serial += 1
        if len(ligand_residue_elements) == 3:
            for i, j in ((0, 1), (1, 2)):
                lines.append(f"CONECT{base + i:>5d}{base + j:>5d}")
    for element, xyz in zip(protein_elements, protein_coords):
        lines.append(_atom("ATOM", serial, element, xyz))
        serial += 1
    return "\n".join(lines) + "\n"


def _meta() -> dict:
    return {
        "shape": "mol_pair",
        "elements": [
            {
                "elements": list(LIGAND_ELEMENTS),
                "coords": [list(xyz) for xyz in LIGAND_COORDS],
                "bonds": [[0, 1], [1, 2]],
            },
            {
                "elements": list(PROTEIN_ELEMENTS),
                "coords": [list(xyz) for xyz in LIGAND_COORDS],
                "bonds": [],
            },
        ],
    }


def _synthetic_frame() -> dict:
    return contract.make_frame_evidence(
        kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id="qa-context-fixture",
    )


def _frozen_frame(raw: bytes) -> dict:
    return contract.make_frame_evidence(
        kind=contract.FRAME_KIND_FROZEN_COMPLEX,
        source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
        coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
        complex_sha256=hashlib.sha256(raw).hexdigest(),
        freeze_sha256=FRAME_FREEZE,
    )


def _complex_data(pdb_text: str, *, frame: str = "synthetic") -> dict:
    data = {
        "residues": parse_residues(pdb_text),
        "residue_coords": parse_residue_coords(pdb_text),
        "residue_bonds": parse_conect_bonds(pdb_text),
        "protein": parse_protein_atoms(pdb_text),
    }
    if frame == "synthetic":
        data["frame_evidence"] = _synthetic_frame()
    elif frame == "frozen":
        data["frame_evidence"] = _frozen_frame(pdb_text.encode("utf-8"))
    return data


def _candidate_row(row: dict) -> dict:
    candidate = dict(row)
    candidate.update(
        role="numbered_candidate", target="1abc", file="1abc_ligand.pdb"
    )
    return candidate


def _decide(row: dict) -> rules.Eligibility:
    return rules.decide(_candidate_row(row))


# 1. Baseline: valid synthetic context reaches PRIMARY. -----------------------


def test_frozen_complex_frame_reaches_primary():
    row = evaluate_row(_meta(), _complex_data(_pdb(), frame="frozen"))
    assert row["status"] == "PASS"
    assert row["ligand_status"] == "MATCHED_UNIQUE"
    assert row["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
    assert row["metric_contract"] == contract.CONTRACT_ID
    assert _decide(row).eligibility == rules.PRIMARY


# 2. Candidate-specific receptor mixing. --------------------------------------


def test_candidate_receptor_mixing_fails_pocket_context():
    """A row whose receptor is not the ligand's own complex must fail."""
    shifted = tuple((x, y + 5.0, z) for x, y, z in LIGAND_COORDS)
    row = evaluate_row(
        _meta(), _complex_data(_pdb(protein_coords=shifted))
    )
    assert row["status"] == "FAILED"
    assert row["pocket_status"] == "NOT_SUBSET"
    assert row["detail"].startswith("pocket NOT_SUBSET")
    # The frame-evidence verdict is independent of the pocket verdict.
    assert row["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
    assert _decide(row).eligibility != rules.PRIMARY


def test_finding_f1_partial_receptor_subset_must_not_be_primary():
    """FINDING F1 (independent QA): a partially mixed receptor is still PRIMARY.

    One of three receptor atoms belongs to a different structure (2/3 matched),
    yet the runner marks the row PASS and the selection rules turn it into
    PRIMARY because neither layer checks pocket_status beyond NOT_SUBSET.
    This test states the fail-closed expectation and currently fails.
    """
    partial = LIGAND_COORDS[:2]
    row = evaluate_row(
        _meta(),
        _complex_data(
            _pdb(
                protein_coords=partial,
                protein_elements=PROTEIN_ELEMENTS[:2],
            )
        ),
    )
    assert row["pocket_status"] == "PARTIAL_SUBSET"
    assert row["status"] != "PASS"
    assert _decide(row).eligibility != rules.PRIMARY


# 3. Reference coordinate change detection. ----------------------------------


def test_reference_residue_shift_changes_docking_rmsd_but_not_alignment():
    shifted = tuple((x + 3.0, y, z) for x, y, z in LIGAND_COORDS)
    row = evaluate_row(
        _meta(),
        _complex_data(_pdb(ligand_residue_coords=shifted)),
    )
    assert row["status"] == "PASS"
    assert row["aligned_conformer_rmsd"] == "0.000000"
    assert row["docking_rmsd_to_reference"] == "3.000000"
    decision = _decide(row)
    assert decision.eligibility == rules.PRIMARY
    assert "FRAME_OFFSET_DIAGNOSTIC" in decision.flags


def test_frozen_frame_evidence_binds_complex_and_freeze_digests():
    pdb = _pdb()
    row = evaluate_row(_meta(), _complex_data(pdb, frame="frozen"))
    raw = pdb.encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    assert (
        contract.validate_frame_evidence(
            row,
            expected_complex_sha256=digest,
            expected_freeze_sha256=FRAME_FREEZE,
        ).status
        == contract.SHARED_COMPLEX_FRAME
    )
    assert (
        contract.validate_frame_evidence(
            row, expected_complex_sha256="a" * 64
        ).status
        == contract.FRAME_EVIDENCE_MISMATCH
    )
    assert (
        contract.validate_frame_evidence(
            row, expected_freeze_sha256="c" * 64
        ).status
        == contract.FRAME_EVIDENCE_MISMATCH
    )
    # The stored evidence is bound to the original complex bytes: when the
    # reference file changes, the old row no longer matches the expected digest.
    changed = _pdb(
        ligand_residue_coords=tuple(
            (x + 3.0, y, z) for x, y, z in LIGAND_COORDS
        )
    )
    new_digest = hashlib.sha256(changed.encode("utf-8")).hexdigest()
    assert new_digest != digest
    assert (
        contract.validate_frame_evidence(
            row, expected_complex_sha256=new_digest
        ).status
        == contract.FRAME_EVIDENCE_MISMATCH
    )


# 4. Missing / tampered frame evidence is fail-closed. -----------------------


def test_missing_frame_evidence_never_grants_primary():
    row = evaluate_row(_meta(), _complex_data(_pdb(), frame="none"))
    assert row["status"] == "PASS"
    assert row["reference_frame_status"] == contract.FRAME_EVIDENCE_MISSING
    decision = _decide(row)
    assert decision.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in decision.flags


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("frame_evidence_sha256", "0" * 64),
        ("frame_evidence_kind", contract.FRAME_KIND_FROZEN_COMPLEX),
        ("frame_source", contract.FRAME_SOURCE_FROZEN_COMPLEX),
        ("frame_coordinate_frame", "OTHER_FRAME"),
        ("frame_fixture_id", "other-fixture"),
        ("frame_complex_sha256", "d" * 64),
        ("frame_freeze_sha256", "e" * 64),
    ],
)
def test_frame_evidence_field_tampering_is_rejected(column, value):
    row = evaluate_row(_meta(), _complex_data(_pdb()))
    row[column] = value
    assert (
        contract.validate_frame_evidence(row).status
        != contract.SHARED_COMPLEX_FRAME
    )
    assert (
        _decide(row).eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    )


def test_extra_frame_evidence_column_does_not_rescue_a_tampered_row():
    row = evaluate_row(_meta(), _complex_data(_pdb()))
    row["frame_evidence_kind"] = contract.FRAME_KIND_FROZEN_COMPLEX
    row["frame_complex_sha256"] = "f" * 64
    row["frame_freeze_sha256"] = "e" * 64
    # Supplying more evidence cannot make the old frame digest consistent.
    assert (
        contract.validate_frame_evidence(row).status
        == contract.FRAME_EVIDENCE_CONTRADICTORY
    )
    assert (
        _decide(row).eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    )


# 5. Ligand / reference identity outside the frame evidence. ------------------


def test_ligand_reference_element_mismatch_fails_correspondence():
    row = evaluate_row(
        _meta(),
        _complex_data(_pdb(ligand_residue_elements=("C", "C", "N"))),
    )
    assert row["status"] == "FAILED"
    assert row["ligand_status"] == "NO_MATCH"
    assert _decide(row).eligibility != rules.PRIMARY


def test_two_identical_ligand_copies_are_ambiguous_and_never_primary():
    row = evaluate_row(_meta(), _complex_data(_pdb(copies=2)))
    assert row["status"] == "AMBIGUOUS"
    assert row["ligand_status"] == "AMBIGUOUS"
    assert row["copy_status"] == "AMBIGUOUS"
    assert row["ligand_key"] == ""
    assert _decide(row).eligibility != rules.PRIMARY


def test_frozen_declaration_without_provenance_is_refused():
    with pytest.raises(Exception):
        contract.make_frame_evidence(
            kind=contract.FRAME_KIND_FROZEN_COMPLEX,
            source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
            coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
        )
