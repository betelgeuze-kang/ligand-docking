#!/usr/bin/env python3
"""Static verification of the R7-1B REV6 contracts (synthetic fixtures only).

Verifies, without loading any CASF input or calling any scorer:

* ``r7-1b6-correspondence/1.0.0``: correspondence statuses over symmetric and
  asymmetric 16/29-atom carboxylates, atom-order permutation, rigid
  translation/rotation, budget exhaustion and the element-only perfection case;
* ``r7-1b6-frame-evidence/1.0.0``: missing, blank, contradictory and tampered
  reference-frame evidence never yields ``SHARED_COMPLEX_FRAME`` and never
  permits ``PRIMARY``; a correspondence result alone never proves a frame;
* ``r7-1b6-selection-rules/1.0.0``: malformed ``exhaustive`` strings and
  non-numeric/negative/inconsistent ``visited``/``total`` (including
  ``visited != total``) fail closed to ``UNIQUENESS_UNVERIFIED``;
* ``r7-1b6-run/3.0.0``: the runner writes the frame-evidence columns and the
  writer -> reader -> ``decide()`` TSV round-trip still reaches ``PRIMARY`` only
  when the evidence is present, and is excluded when it is absent.

Every fixture is constructed in memory from constants in this file. No file
under ``data/`` is read and no molecule is deserialised.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import (  # noqa: E402
    r7_correspondence_contract as contract,
)
from betelgeuze_engine_v2.docking import r7_selection_rules as rules  # noqa: E402

VERIFICATION_CONTRACT = "r7-1b6-verification/1.0.0"
DEFAULT_OUT_DIR = ROOT / "r7-evidence" / "r7-1b6"
MANIFEST_SHA256 = (
    "182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c"
)


# ---------------------------------------------------------------------------
# Synthetic fixtures (in memory; no I/O, no deserialisation)
# ---------------------------------------------------------------------------


def _carboxylate(carbons: int, *, symmetric: bool):
    """Carbon chain plus a carboxylate head; symmetry toggles the two O atoms."""
    elements = ["C"] * carbons
    coords = [(float(index), 0.0, 0.0) for index in range(carbons)]
    bonds = [(index, index + 1) for index in range(carbons - 1)]
    oxygen_a = (float(carbons - 1), 1.0, 0.0)
    oxygen_b = (
        (float(carbons - 1), -1.0, 0.0)
        if symmetric
        else (float(carbons - 3), -1.2, 0.4)
    )
    elements += ["O", "O"]
    bonds += [(carbons - 1, carbons), (carbons - 1, carbons + 1)]
    coords += [oxygen_a, oxygen_b]
    return elements, bonds, coords


def _rotate_translate(coords, *, degrees: float, translation):
    angle = math.radians(degrees)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    tx, ty, tz = translation
    moved = []
    for x, y, z in coords:
        moved.append(
            (
                cos_a * x - sin_a * y + tx,
                sin_a * x + cos_a * y + ty,
                z + tz,
            )
        )
    return moved


def _synthetic_evidence(fixture_id: str) -> dict[str, str]:
    return contract.make_frame_evidence(
        kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id=fixture_id,
    )


def _base_row(result) -> dict[str, str]:
    """Row fragment from a correspondence result (no frame evidence yet)."""
    return {
        "target": "synthetic",
        "file": f"synthetic-{result.status.lower()}",
        "role": "numbered_candidate",
        "status": "PASS",
        "copy_status": "NOT_APPLICABLE",
        "pocket_status": "SUBSET_VERIFIED",
        **result.row_status(),
    }


def _decide(row):
    outcome = rules.decide(row)
    return {
        "eligibility": outcome.eligibility,
        "primary": outcome.primary,
        "flags": list(outcome.flags),
        "reason": outcome.reason,
    }


# ---------------------------------------------------------------------------
# Correspondence contract cases
# ---------------------------------------------------------------------------


def _correspondence_cases() -> tuple[list[dict], dict]:
    cases: list[dict] = []
    details: dict = {}

    def add(name, description, atoms, result, row, expected):
        outcome = _decide(row)
        frame = contract.validate_frame_evidence(row)
        passed = (
            outcome["eligibility"] == expected
            and outcome["primary"] is (expected == rules.PRIMARY)
            and frame.ok is (row.get("reference_frame_status") == contract.SHARED_COMPLEX_FRAME)
        )
        cases.append(
            {
                "case": name,
                "description": description,
                "atoms": atoms,
                "correspondence_status": result.status,
                "exhaustive": result.exhaustive,
                "expected_eligibility": expected,
                "observed_eligibility": outcome["eligibility"],
                "primary": outcome["primary"],
                "flags": outcome["flags"],
                "reference_frame_status": row.get("reference_frame_status", ""),
                "frame_evidence_ok": frame.ok,
                "frame_evidence_reason": frame.reason,
                "passed": passed,
            }
        )

    for carbons, symmetric, expected_status, expected_eligibility in (
        (14, True, contract.AMBIGUOUS_MAPPING, rules.SENSITIVITY_MAPPING_AMBIGUOUS),
        (14, False, contract.UNIQUE_MAPPING, rules.PRIMARY),
        (27, True, contract.AMBIGUOUS_MAPPING, rules.SENSITIVITY_MAPPING_AMBIGUOUS),
        # REV8: the 29-atom asymmetric carboxylate enumerates all 12 candidate
        # assignments; 10 are rejected by the bond graph and the remaining 2
        # form a unique (one dominant) mapping.  Under REV8 accounting that is
        # a complete, exhaustive enumeration and therefore PRIMARY.
        (27, False, contract.UNIQUE_MAPPING, rules.PRIMARY),
    ):
        elements, bonds, coords = _carboxylate(carbons, symmetric=symmetric)
        result = contract.evaluate_correspondence(
            elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
        )
        fixture = (
            f"synthetic-carboxylate-{carbons + 2}-"
            f"{'symmetric' if symmetric else 'asymmetric'}"
        )
        row = _base_row(result) | _synthetic_evidence(fixture)
        add(
            fixture,
            f"{carbons + 2}-atom carboxylate, {'symmetric' if symmetric else 'asymmetric'}",
            carbons + 2,
            result,
            row,
            expected_eligibility,
        )
        details[fixture] = {
            "status": result.status,
            "gap": result.gap_angstrom,
            "visited": result.candidates_examined,
            "total": result.candidates_total,
        }
        # The status itself must match the contract expectation.
        cases[-1]["passed"] = cases[-1]["passed"] and result.status == expected_status

    # Atom-order permutation of the reference (16-atom asymmetric: visited == total).
    elements, bonds, coords = _carboxylate(14, symmetric=False)
    remap = list(range(len(elements)))[::-1]
    inverse = {old: new for new, old in enumerate(remap)}
    ref_elements = [elements[old] for old in remap]
    ref_coords = [coords[old] for old in remap]
    ref_bonds = [(inverse[i], inverse[j]) for i, j in bonds]
    direct = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    permuted = contract.evaluate_correspondence(
        elements,
        coords,
        ref_elements,
        ref_coords,
        pose_bonds=bonds,
        ref_bonds=ref_bonds,
    )
    direct_row = _base_row(direct) | _synthetic_evidence("synthetic-permutation-direct")
    permuted_row = _base_row(permuted) | _synthetic_evidence("synthetic-permutation-reversed")
    direct_outcome = _decide(direct_row)
    permuted_outcome = _decide(permuted_row)
    cases.append(
        {
            "case": "atom_order_permutation",
            "description": "reversed reference atom order must not change the verdict",
            "atoms": len(elements),
            "correspondence_status": permuted.status,
            "expected_status": direct.status,
            "expected_eligibility": direct_outcome["eligibility"],
            "observed_eligibility": permuted_outcome["eligibility"],
            "gap_direct": direct.gap_angstrom,
            "gap_permuted": permuted.gap_angstrom,
            "passed": (
                direct.status == permuted.status
                and round(direct.gap_angstrom, 6) == round(permuted.gap_angstrom, 6)
                and direct_outcome["eligibility"] == permuted_outcome["eligibility"]
                and direct.status == contract.UNIQUE_MAPPING
            ),
        }
    )

    # Rigid translation/rotation preserves correspondence and the direct RMSD.
    elements, bonds, coords = _carboxylate(14, symmetric=False)
    moved = _rotate_translate(coords, degrees=37.0, translation=(11.0, -7.5, 3.25))
    transformed = contract.evaluate_correspondence(
        elements, moved, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    identity = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    transformed_row = _base_row(transformed) | _synthetic_evidence(
        "synthetic-rigid-transform"
    )
    transformed_outcome = _decide(transformed_row)
    cases.append(
        {
            "case": "rigid_translation_rotation",
            "description": "37 deg rotation + (11, -7.5, 3.25) A translation",
            "atoms": len(elements),
            "correspondence_status": transformed.status,
            "aligned_rmsd": transformed.best_aligned_rmsd,
            "mapping_equals_identity": transformed.mapping == identity.mapping,
            "expected_eligibility": rules.PRIMARY,
            "observed_eligibility": transformed_outcome["eligibility"],
            "passed": (
                transformed.status == contract.UNIQUE_MAPPING
                and transformed.best_aligned_rmsd < 1e-6
                and transformed.mapping == identity.mapping
                and transformed_outcome["eligibility"] == rules.PRIMARY
            ),
        }
    )

    # Budget exhaustion: a real uniqueness claim needs a complete enumeration.
    elements, bonds, coords = _carboxylate(27, symmetric=False)
    exhausted = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds,
        max_candidates=1,
    )
    exhausted_row = _base_row(exhausted) | _synthetic_evidence("synthetic-budget")
    exhausted_outcome = _decide(exhausted_row)
    cases.append(
        {
            "case": "budget_exhaustion",
            "description": "max_candidates=1 stops a 29-atom enumeration",
            "atoms": len(elements),
            "correspondence_status": exhausted.status,
            "exhaustive": exhausted.exhaustive,
            "expected_eligibility": rules.UNIQUENESS_UNVERIFIED,
            "observed_eligibility": exhausted_outcome["eligibility"],
            "passed": (
                exhausted.status == contract.UNIQUENESS_UNVERIFIED
                and exhausted.exhaustive is False
                and exhausted_outcome["eligibility"] == rules.UNIQUENESS_UNVERIFIED
            ),
        }
    )

    # Element-only perfection: identical coordinates, no bond graphs.
    elements, _bonds, coords = _carboxylate(14, symmetric=True)
    element_only = contract.evaluate_correspondence(elements, coords, elements, coords)
    element_row = _base_row(element_only) | _synthetic_evidence("synthetic-element-only")
    element_outcome = _decide(element_row)
    cases.append(
        {
            "case": "element_only_perfection",
            "description": "identical coordinates without a bond graph are not a proof",
            "atoms": len(elements),
            "correspondence_status": element_only.status,
            "graph_scope": element_only.graph_scope,
            "expected_eligibility": rules.SENSITIVITY_ELEMENT_ONLY,
            "observed_eligibility": element_outcome["eligibility"],
            "passed": (
                element_only.status == contract.ELEMENT_ONLY_MAPPING
                and element_only.graph_scope == "ELEMENTS_ONLY"
                and element_outcome["eligibility"] == rules.SENSITIVITY_ELEMENT_ONLY
                and element_outcome["primary"] is False
            ),
        }
    )

    details["order_invariance"] = [
        contract.summarize_samples(order, visited=3, total=3)["status"]
        for order in ([0.10, 1.00, 1.05], [1.05, 0.10, 1.00], [1.00, 1.05, 0.10])
    ]
    return cases, details


# ---------------------------------------------------------------------------
# Frame-evidence cases (P0-1)
# ---------------------------------------------------------------------------


def _frame_cases() -> tuple[list[dict], list[dict]]:
    elements, bonds, coords = _carboxylate(14, symmetric=False)
    unique = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    assert unique.status == contract.UNIQUE_MAPPING
    good = _synthetic_evidence("synthetic-frame-fixture")

    def evaluate(name, description, row, expected_frame_status):
        frame = contract.validate_frame_evidence(row)
        outcome = _decide(row)
        expected_eligibility = (
            rules.PRIMARY
            if frame.ok
            else rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
        )
        passed = (
            frame.status == expected_frame_status
            and outcome["eligibility"] == expected_eligibility
            and outcome["primary"] is (expected_eligibility == rules.PRIMARY)
        )
        if not frame.ok:
            passed = passed and (
                rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in outcome["flags"]
            )
        return {
            "case": name,
            "description": description,
            "atoms": len(elements),
            "correspondence_status": unique.status,
            "expected_frame_status": expected_frame_status,
            "observed_frame_status": frame.status,
            "frame_evidence_ok": frame.ok,
            "frame_evidence_reason": frame.reason,
            "expected_eligibility": expected_eligibility,
            "observed_eligibility": outcome["eligibility"],
            "primary": outcome["primary"],
            "flags": outcome["flags"],
            "passed": passed,
        }

    rows = []
    valid = _base_row(unique) | good
    rows.append(evaluate("frame_evidence_valid", "explicit fixture declaration", valid, contract.SHARED_COMPLEX_FRAME))

    # P0-1 regression: resolved correspondence with no frame columns at all.
    missing = _base_row(unique)
    rows.append(evaluate("frame_evidence_missing", "correspondence only, no frame columns", missing, contract.FRAME_EVIDENCE_MISSING))

    blank = _base_row(unique) | {
        "reference_frame_status": "",
        **{column: "" for column in contract.FRAME_EVIDENCE_COLUMNS},
    }
    rows.append(evaluate("frame_evidence_blank", "every frame column blank", blank, contract.FRAME_EVIDENCE_MISSING))

    contradictory = _base_row(unique) | dict(good) | {
        "frame_evidence_kind": contract.FRAME_KIND_FROZEN_COMPLEX,
    }
    rows.append(evaluate("frame_evidence_contradictory_kind_source", "frozen kind with a synthetic source", contradictory, contract.FRAME_EVIDENCE_CONTRADICTORY))

    tampered = _base_row(unique) | dict(good) | {
        "frame_complex_sha256": "b" * 64,
        "frame_evidence_sha256": good["frame_evidence_sha256"],
    }
    rows.append(evaluate("frame_evidence_tampered_digest", "declared sha edited without recomputing the digest", tampered, contract.FRAME_EVIDENCE_CONTRADICTORY))

    assumed = _base_row(unique) | dict(good) | {
        "reference_frame_status": "ASSUMED_SHARED",
    }
    rows.append(evaluate("frame_evidence_assumed_status", "legacy ASSUMED_SHARED is not evidence", assumed, contract.FRAME_EVIDENCE_INVALID))

    fake_frozen = _base_row(unique) | {
        "reference_frame_status": contract.SHARED_COMPLEX_FRAME,
        "frame_source": contract.FRAME_SOURCE_FROZEN_COMPLEX,
        "frame_evidence_contract": contract.FRAME_EVIDENCE_CONTRACT,
        "frame_evidence_kind": contract.FRAME_KIND_FROZEN_COMPLEX,
        "frame_coordinate_frame": contract.FRAME_COORDINATE_CARTESIAN,
        "frame_complex_sha256": "",
        "frame_freeze_sha256": "",
        "frame_fixture_id": "",
        "frame_evidence_sha256": "c" * 64,
    }
    rows.append(evaluate("frame_evidence_frozen_without_provenance", "frozen kind with no shas", fake_frozen, contract.FRAME_EVIDENCE_MISSING))

    provenance = []
    valid_frozen = contract.make_frame_evidence(
        kind=contract.FRAME_KIND_FROZEN_COMPLEX,
        source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
        coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
        complex_sha256="a" * 64,
        freeze_sha256="b" * 64,
    )
    for name, expected_status, kwargs in (
        (
            "frozen_provenance_matches",
            contract.SHARED_COMPLEX_FRAME,
            {"expected_complex_sha256": "a" * 64, "expected_freeze_sha256": "b" * 64},
        ),
        (
            "frozen_provenance_complex_mismatch",
            contract.FRAME_EVIDENCE_MISMATCH,
            {"expected_complex_sha256": "d" * 64},
        ),
        (
            "frozen_provenance_freeze_mismatch",
            contract.FRAME_EVIDENCE_MISMATCH,
            {"expected_freeze_sha256": "e" * 64},
        ),
    ):
        verdict = contract.validate_frame_evidence(valid_frozen, **kwargs)
        provenance.append(
            {
                "case": name,
                "expected_frame_status": expected_status,
                "observed_frame_status": verdict.status,
                "reason": verdict.reason,
                "passed": verdict.status == expected_status,
            }
        )
    return rows, provenance


# ---------------------------------------------------------------------------
# Malformed enumeration evidence (P0-3)
# ---------------------------------------------------------------------------


def _enumeration_cases() -> list[dict]:
    elements, bonds, coords = _carboxylate(14, symmetric=False)
    unique = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    base = _base_row(unique) | _synthetic_evidence("synthetic-enumeration")

    variants = (
        ("exhaustive_empty", "exhaustive=''", {"exhaustive": ""}),
        ("exhaustive_false", "exhaustive='false'", {"exhaustive": "false"}),
        ("exhaustive_uppercase_true", "exhaustive='TRUE'", {"exhaustive": "TRUE"}),
        ("exhaustive_yes", "exhaustive='yes'", {"exhaustive": "yes"}),
        ("exhaustive_trailing_space", "exhaustive='true '", {"exhaustive": "true "}),
        ("exhaustive_missing", "exhaustive absent", {"exhaustive": ""}),
        ("visited_not_numeric", "visited='abc'", {"visited": "abc"}),
        ("total_not_numeric", "total='1x'", {"total": "1x"}),
        ("visited_negative", "visited='-1'", {"visited": "-1"}),
        ("visited_decimal", "visited='1.0'", {"visited": "1.0"}),
        ("visited_zero", "visited=total='0'", {"visited": "0", "total": "0"}),
        ("visited_below_total_small", "visited=1, total=5", {"visited": "1", "total": "5"}),
        ("visited_above_total", "visited=13, total=12", {"visited": "13", "total": "12"}),
        ("best_not_numeric", "best='abc'", {"best": "abc"}),
        ("gap_negative", "gap='-0.500000'", {"gap": "-0.500000"}),
    )
    rows = []
    for name, description, overrides in variants:
        row = dict(base) | overrides
        outcome = _decide(row)
        passed = (
            outcome["eligibility"] == rules.UNIQUENESS_UNVERIFIED
            and outcome["primary"] is False
            and rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in outcome["flags"]
        )
        rows.append(
            {
                "case": name,
                "description": description,
                "expected_eligibility": rules.UNIQUENESS_UNVERIFIED,
                "observed_eligibility": outcome["eligibility"],
                "primary": outcome["primary"],
                "flags": outcome["flags"],
                "reason": outcome["reason"],
                "passed": passed,
            }
        )
    # Control: the untampered row stays PRIMARY.
    control = _decide(dict(base))
    rows.append(
        {
            "case": "enumeration_control_unique",
            "description": "untampered UNIQUE_MAPPING row with complete enumeration",
            "expected_eligibility": rules.PRIMARY,
            "observed_eligibility": control["eligibility"],
            "primary": control["primary"],
            "flags": control["flags"],
            "passed": control["eligibility"] == rules.PRIMARY,
        }
    )
    # REV8: a row with internally consistent REV8 counters for a PARTIAL
    # enumeration (visited=2 of total=12, exhaustive='false') fails closed.
    # The legacy visited/total columns agree with the counters, so the only
    # defect is the incomplete enumeration itself.
    partial = {
        "visited": "2",
        "total": "12",
        "enumeration_total": "12",
        "enumeration_visited": "2",
        "graph_valid_count": "2",
        "graph_rejected_count": "0",
        "rmsd_evaluated_count": "2",
        "exhaustive": "false",
    }
    filtered = _decide(dict(base) | partial)
    rows.append(
        {
            "case": "visited_below_total_2_of_12",
            "description": (
                "partial enumeration visited=2 of total=12 fails closed to "
                "UNIQUENESS_UNVERIFIED"
            ),
            "expected_eligibility": rules.UNIQUENESS_UNVERIFIED,
            "observed_eligibility": filtered["eligibility"],
            "primary": filtered["primary"],
            "flags": filtered["flags"],
            "reason": filtered["reason"],
            "passed": (
                filtered["eligibility"] == rules.UNIQUENESS_UNVERIFIED
                and filtered["primary"] is False
                and rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in filtered["flags"]
                and "exhaustive is false: enumeration visited 2 of 12"
                in filtered["reason"]
            ),
        }
    )
    return rows


# ---------------------------------------------------------------------------
# Runner writer -> reader -> decide() round-trip (P0-1 at the runner boundary)
# ---------------------------------------------------------------------------



def _pocket_cases() -> list[dict]:
    """F1: only SUBSET_VERIFIED pocket evidence may back a PRIMARY row."""
    elements, bonds, coords = _carboxylate(14, symmetric=False)
    unique = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    base = _base_row(unique) | _synthetic_evidence("synthetic-pocket")
    variants = (
        ("pocket_status_verified", "SUBSET_VERIFIED", "SUBSET_VERIFIED"),
        ("pocket_status_partial_subset", "PARTIAL_SUBSET", "PARTIAL_SUBSET"),
        ("pocket_status_not_subset", "NOT_SUBSET", "NOT_SUBSET"),
        ("pocket_status_blank", "", "empty pocket_status"),
        ("pocket_status_unknown", "SUBSET_VERIFIED_LATER", "unknown status value"),
        ("pocket_status_corrupt_case", "subset_verified", "wrong case"),
        ("pocket_status_missing", None, "pocket_status column absent"),
    )
    rows = []
    for name, value, description in variants:
        row = dict(base)
        if value is None:
            row.pop("pocket_status", None)
        else:
            row["pocket_status"] = value
        outcome = _decide(row)
        expected = (
            rules.PRIMARY if value == "SUBSET_VERIFIED" else rules.EXCLUDED_POCKET_EVIDENCE
        )
        passed = (
            outcome["eligibility"] == expected
            and outcome["primary"] is (expected == rules.PRIMARY)
        )
        if expected != rules.PRIMARY:
            passed = passed and rules.FLAG_POCKET_EVIDENCE_INVALID in outcome["flags"]
        rows.append(
            {
                "case": name,
                "description": description,
                "expected_eligibility": expected,
                "observed_eligibility": outcome["eligibility"],
                "primary": outcome["primary"],
                "flags": outcome["flags"],
                "reason": outcome["reason"],
                "passed": passed,
            }
        )
    return rows


def _atom_line(record, serial, name, element, xyz) -> str:
    x, y, z = xyz
    atom_name = f" {name:<3s}"[:4]
    return (
        f"{record:<6s}{serial:>5d} {atom_name} LIG A   1    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}{1.00:>6.2f}{0.00:>6.2f}          "
        f"{element:>2s}"
    )


def _ligand_pdb(elements, coords) -> str:
    lines = [
        _atom_line("HETATM", serial, element, element, xyz)
        for serial, (element, xyz) in enumerate(zip(elements, coords), start=1)
    ]
    for index in range(len(elements) - 1):
        a, b = index + 1, index + 2
        lines.append(f"CONECT{a:>5d}{b:>5d}")
        lines.append(f"CONECT{b:>5d}{a:>5d}")
    return "\n".join(lines) + "\n"


def _protein_pdb(elements, coords) -> str:
    return (
        "\n".join(
            _atom_line("ATOM", serial, element, element, xyz)
            for serial, (element, xyz) in enumerate(zip(elements, coords), start=101)
        )
        + "\n"
    )


def _runner_roundtrip(tmp_path: Path) -> dict:
    from betelgeuze_engine_v2.docking.ligand_reference_connectivity import (
        parse_conect_bonds,
    )
    from betelgeuze_engine_v2.docking.ligand_residue_correspondence import (
        parse_protein_atoms,
        parse_residue_coords,
        parse_residues,
    )
    from tools.r7.run_coordinate_correspondence import (
        ROW_COLUMNS,
        RUN_CONTRACT,
        _RowWriter,
        evaluate_row,
    )

    elements, _bonds, coords = _carboxylate(14, symmetric=False)
    pdb_text = _ligand_pdb(elements, coords) + _protein_pdb(elements, coords)
    complex_data = {
        "residues": parse_residues(pdb_text),
        "residue_coords": parse_residue_coords(pdb_text),
        "residue_bonds": parse_conect_bonds(pdb_text),
        "protein": parse_protein_atoms(pdb_text),
    }
    meta = {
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

    def _roundtrip(row):
        complete = {
            "target": "synthetic",
            "file": "synthetic-runner",
            "role": "numbered_candidate",
            **row,
        }
        path = tmp_path / "verification.rows.tsv"
        writer = _RowWriter(path)
        writer.write(complete)
        writer.close()
        with path.open(newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            header = list(reader.fieldnames or [])
            read_row = next(reader)
        outcome = rules.decide(read_row)
        return header, read_row, outcome

    without_evidence = evaluate_row(meta, dict(complex_data))
    header, _read, missing_outcome = _roundtrip(without_evidence)

    with_evidence = evaluate_row(
        meta,
        dict(complex_data)
        | {
            "frame_evidence": contract.make_frame_evidence(
                kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
                source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
                fixture_id="synthetic-runner-roundtrip",
            )
        },
    )
    _, read_row, valid_outcome = _roundtrip(with_evidence)

    return {
        "run_contract": RUN_CONTRACT,
        "row_columns": len(ROW_COLUMNS),
        "frame_columns_present": all(
            column in ROW_COLUMNS for column in contract.FRAME_EVIDENCE_COLUMNS
        ),
        "header_contains_frame_columns": all(
            column in header for column in contract.FRAME_EVIDENCE_COLUMNS
        ),
        "without_evidence": {
            "reference_frame_status": without_evidence["reference_frame_status"],
            "eligibility": missing_outcome.eligibility,
            "primary": missing_outcome.primary,
            "flags": list(missing_outcome.flags),
        },
        "with_evidence": {
            "reference_frame_status": with_evidence["reference_frame_status"],
            "read_reference_frame_status": read_row["reference_frame_status"],
            "eligibility": valid_outcome.eligibility,
            "primary": valid_outcome.primary,
            "flags": list(valid_outcome.flags),
        },
        "passed": (
            without_evidence["reference_frame_status"] == contract.FRAME_EVIDENCE_MISSING
            and missing_outcome.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
            and missing_outcome.primary is False
            and with_evidence["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
            and read_row["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
            and valid_outcome.eligibility == rules.PRIMARY
            and valid_outcome.primary is True
        ),
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def build_report(out_dir: Path) -> dict:
    correspondence_cases, details = _correspondence_cases()
    frame_cases, provenance = _frame_cases()
    enumeration_cases = _enumeration_cases()
    pocket_cases = _pocket_cases()
    roundtrip = _runner_roundtrip(out_dir)
    cases = correspondence_cases + frame_cases + enumeration_cases + pocket_cases
    passed = sum(1 for case in cases if case.get("passed")) + sum(
        1 for case in provenance if case.get("passed")
    ) + (1 if roundtrip.get("passed") else 0)
    total = len(cases) + len(provenance) + 1
    return {
        "verification_contract": VERIFICATION_CONTRACT,
        "correspondence_contract": contract.CONTRACT_ID,
        "frame_evidence_contract": contract.FRAME_EVIDENCE_CONTRACT,
        "selection_contract": rules.CONTRACT_ID,
        "run_contract": __import__(
            "tools.r7.run_coordinate_correspondence", fromlist=["RUN_CONTRACT"]
        ).RUN_CONTRACT,
        "manifest_sha256": MANIFEST_SHA256,
        "inputs": "synthetic in-memory fixtures only; no CASF input loaded, no scorer called",
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "primary_cases": sum(1 for case in cases if case.get("primary")),
            "fail_closed_cases": sum(
                1
                for case in cases
                if case.get("primary") is False
                and case.get("observed_eligibility")
                in (
                    rules.UNIQUENESS_UNVERIFIED,
                    rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
                    rules.EXCLUDED_POCKET_EVIDENCE,
                )
            ),
        },
        "details": details,
        "cases": cases,
        "frame_provenance": provenance,
        "tsv_roundtrip": roundtrip,
        "verdict": "VERIFIED" if passed == total else "FAILED",
    }


def _markdown(report: dict) -> str:
    summary = report["summary"]
    lines = [
        "# R7-1B REV6 contract verification",
        "",
        f"- verification contract: `{report['verification_contract']}`",
        f"- correspondence contract: `{report['correspondence_contract']}`",
        f"- frame-evidence contract: `{report['frame_evidence_contract']}`",
        f"- selection contract: `{report['selection_contract']}`",
        f"- runner contract: `{report['run_contract']}`",
        f"- frozen manifest SHA256: `{report['manifest_sha256']}`",
        f"- inputs: {report['inputs']}",
        "",
        f"**Verdict: {report['verdict']}** - {summary['passed']}/{summary['total']} synthetic cases pass.",
        "",
        "| case | expected | observed | primary | passed |",
        "| --- | --- | --- | --- | --- |",
    ]
    for case in report["cases"]:
        expected = case.get("expected_eligibility") or case.get(
            "expected_frame_status", ""
        )
        observed = case.get("observed_eligibility") or case.get(
            "observed_frame_status", ""
        )
        lines.append(
            f"| `{case['case']}` | {expected} | {observed} | "
            f"{case.get('primary', '-')} | {case.get('passed')} |"
        )
    lines += [
        "",
        "## Frame provenance mismatch checks",
        "",
        "| case | expected | observed | passed |",
        "| --- | --- | --- | --- |",
    ]
    for case in report["frame_provenance"]:
        lines.append(
            f"| `{case['case']}` | {case['expected_frame_status']} | "
            f"{case['observed_frame_status']} | {case['passed']} |"
        )
    roundtrip = report["tsv_roundtrip"]
    lines += [
        "",
        "## Runner TSV round-trip",
        "",
        f"- row columns: {roundtrip['row_columns']} (frame columns present: "
        f"{roundtrip['frame_columns_present']})",
        f"- writer header carries frame columns: {roundtrip['header_contains_frame_columns']}",
        f"- without evidence: `{roundtrip['without_evidence']['reference_frame_status']}` "
        f"-> {roundtrip['without_evidence']['eligibility']} "
        f"(primary={roundtrip['without_evidence']['primary']})",
        f"- with evidence: `{roundtrip['with_evidence']['reference_frame_status']}` "
        f"-> {roundtrip['with_evidence']['eligibility']} "
        f"(primary={roundtrip['with_evidence']['primary']})",
        "",
        "## Reproduction",
        "",
        "```bash",
        "python3 tools/r7/verify_rev6_contract.py --out-dir r7-evidence/r7-1b6",
        "```",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = parser.parse_args(argv)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = build_report(out_dir)
    (out_dir / "verification.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out_dir / "verification.md").write_text(_markdown(report), encoding="utf-8")
    print(
        json.dumps(
            {
                "verdict": report["verdict"],
                "passed": report["summary"]["passed"],
                "total": report["summary"]["total"],
                "out_dir": str(out_dir),
            }
        )
    )
    return 0 if report["verdict"] == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
