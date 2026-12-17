"""R7-1B REV6: frame-evidence separation, fail-closed selection and enumeration.

These tests are static: every ligand is a synthetic in-memory fixture. No CASF
input is loaded, no molecule is deserialised, and no scorer is called.

P0-1: correspondence success must not grant ``SHARED_COMPLEX_FRAME``; only
explicit, validated reference-frame provenance may.
P0-2: ``PRIMARY`` requires the frame evidence *and* the exact correspondence
status constant, contract equality and a PASS numbered-candidate role.
P0-3: enumeration evidence (``exhaustive``/``visited``/``total``/RMSDs) is
validated strictly; malformed values fail closed to ``UNIQUENESS_UNVERIFIED``.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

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
from tools.r7 import run_coordinate_correspondence as runner
from tools.r7.run_coordinate_correspondence import (
    COMPLEX_CONTRACT,
    ROW_COLUMNS,
    RUN_CONTRACT,
    _RowWriter,
    evaluate_row,
)
from tools.r7 import verify_rev6_contract


# ---------------------------------------------------------------------------
# Synthetic fixtures and row helpers
# ---------------------------------------------------------------------------


def _atom_line(record, serial, name, element, xyz):
    x, y, z = xyz
    atom_name = f" {name:<3s}"[:4]
    return (
        f"{record:<6s}{serial:>5d} {atom_name} LIG A   1    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}{1.00:>6.2f}{0.00:>6.2f}          "
        f"{element:>2s}"
    )


def _ligand_pdb(elements, coords):
    lines = [
        _atom_line("HETATM", serial, element, element, xyz)
        for serial, (element, xyz) in enumerate(zip(elements, coords), start=1)
    ]
    for index in range(len(elements) - 1):
        a, b = index + 1, index + 2
        lines.append(f"CONECT{a:>5d}{b:>5d}")
        lines.append(f"CONECT{b:>5d}{a:>5d}")
    return "\n".join(lines) + "\n"


def _protein_pdb(elements, coords):
    return (
        "\n".join(
            _atom_line("ATOM", serial, element, element, xyz)
            for serial, (element, xyz) in enumerate(zip(elements, coords), start=101)
        )
        + "\n"
    )


def _carboxylate(carbons=14, symmetric=False):
    elements = ["C"] * carbons + ["O", "O"]
    coords = [(float(index), 0.0, 0.0) for index in range(carbons)]
    coords.append((float(carbons - 1), 1.0, 0.0))
    coords.append(
        (float(carbons - 1), -1.0, 0.0)
        if symmetric
        else (float(carbons - 3), -1.2, 0.4)
    )
    return elements, coords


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


def _complex_data(elements, coords, *, with_bonds=True, evidence=True):
    pdb_text = _ligand_pdb(elements, coords) + _protein_pdb(elements, coords)
    data = {
        "residues": parse_residues(pdb_text),
        "residue_coords": parse_residue_coords(pdb_text),
        "residue_bonds": parse_conect_bonds(pdb_text) if with_bonds else {},
        "protein": parse_protein_atoms(pdb_text),
    }
    if evidence:
        data["frame_evidence"] = contract.make_frame_evidence(
            kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
            source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
            fixture_id="synthetic-rev6-fixture",
        )
    return data


def _synthetic_evidence(**overrides):
    values = contract.make_frame_evidence(
        kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id="synthetic-rev6-fixture",
    )
    values.update(overrides)
    return values


def _row(**overrides):
    base = {
        "target": "1gpk",
        "file": "1gpk",
        "role": "numbered_candidate",
        "status": "PASS",
        "ligand_status": "MATCHED_UNIQUE",
        "copy_status": "NOT_APPLICABLE",
        "pocket_status": "SUBSET_VERIFIED",
        "metric_contract": rules.CORRESPONDENCE_CONTRACT,
        "correspondence_status": "UNIQUE_MAPPING",
        "mapping_gap_angstrom": "0.0500",
        "docking_rmsd_to_reference": "0.3000",
        "best": "0.100000",
        "second": "",
        "gap": "",
        "visited": "1",
        "total": "1",
        "exhaustive": "true",
        **_synthetic_evidence(),
    }
    base.update(overrides)
    return base


def _roundtrip(tmp_path: Path, row: dict[str, str]) -> dict[str, str]:
    path = tmp_path / "rev6.rows.tsv"
    writer = _RowWriter(path)
    writer.write(row)
    writer.close()
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        assert list(reader.fieldnames or []) == list(ROW_COLUMNS)
        return next(reader)


# ---------------------------------------------------------------------------
# 1. Contract identity and wiring
# ---------------------------------------------------------------------------


def test_rev6_contract_ids_are_reported_once():
    assert contract.CONTRACT_ID == "r7-1b7-correspondence/1.0.0"
    assert rules.CONTRACT_ID == "r7-1b7-selection-rules/1.0.0"
    assert RUN_CONTRACT == "r7-1b7-run/3.1.0"
    assert contract.FRAME_EVIDENCE_CONTRACT == "r7-1b6-frame-evidence/1.0.0"
    # The selection rules import the correspondence constant instead of
    # duplicating the string.
    assert rules.CORRESPONDENCE_CONTRACT == contract.CONTRACT_ID
    assert rules.SHARED_REFERENCE_FRAME == contract.SHARED_COMPLEX_FRAME
    assert COMPLEX_CONTRACT == contract.CONTRACT_ID
    assert runner.FRAME_EVIDENCE_CONTRACT == contract.FRAME_EVIDENCE_CONTRACT


def test_row_columns_carry_frame_evidence():
    assert set(contract.FRAME_EVIDENCE_COLUMNS) <= set(ROW_COLUMNS)
    assert ROW_COLUMNS.index("reference_frame_status") < min(
        ROW_COLUMNS.index(column) for column in contract.FRAME_EVIDENCE_COLUMNS
    )


# ---------------------------------------------------------------------------
# 2. P0-1: correspondence success never grants a shared frame
# ---------------------------------------------------------------------------


def test_resolved_correspondence_without_frame_evidence_is_not_shared():
    elements, coords = _carboxylate(14, symmetric=False)
    row = evaluate_row(_meta(elements, coords), _complex_data(elements, coords, evidence=False))
    assert row["correspondence_status"] == contract.UNIQUE_MAPPING
    assert row["reference_frame_status"] == contract.FRAME_EVIDENCE_MISSING
    assert all(row[column] == "" for column in contract.FRAME_EVIDENCE_COLUMNS)
    outcome = rules.decide({"target": "t", "file": "f", "role": "numbered_candidate", **row})
    assert outcome.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert not outcome.primary


def test_runner_grants_shared_frame_only_with_declared_evidence():
    elements, coords = _carboxylate(14, symmetric=False)
    row = evaluate_row(_meta(elements, coords), _complex_data(elements, coords))
    assert row["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
    outcome = rules.decide({"target": "t", "file": "f", "role": "numbered_candidate", **row})
    assert outcome.eligibility == rules.PRIMARY
    assert outcome.primary


def test_frame_evidence_missing_and_blank_are_fail_closed():
    assert contract.validate_frame_evidence({}).status == contract.FRAME_EVIDENCE_MISSING
    blank = {column: "" for column in contract.FRAME_EVIDENCE_COLUMNS}
    blank["reference_frame_status"] = contract.SHARED_COMPLEX_FRAME
    assert contract.validate_frame_evidence(blank).status == contract.FRAME_EVIDENCE_MISSING


def test_frame_evidence_contradictory_kind_source_is_rejected():
    evidence = _synthetic_evidence(frame_evidence_kind=contract.FRAME_KIND_FROZEN_COMPLEX)
    verdict = contract.validate_frame_evidence(evidence)
    assert verdict.status == contract.FRAME_EVIDENCE_CONTRADICTORY
    assert not verdict.ok


def test_frame_evidence_tampered_digest_is_rejected():
    evidence = _synthetic_evidence()
    evidence["frame_evidence_sha256"] = "0" * 64
    verdict = contract.validate_frame_evidence(evidence)
    assert verdict.status == contract.FRAME_EVIDENCE_CONTRADICTORY


def test_legacy_assumed_shared_status_is_not_evidence():
    evidence = _synthetic_evidence(reference_frame_status="ASSUMED_SHARED")
    assert contract.validate_frame_evidence(evidence).status == contract.FRAME_EVIDENCE_INVALID


def test_frozen_provenance_is_required_and_compared():
    frozen = contract.make_frame_evidence(
        kind=contract.FRAME_KIND_FROZEN_COMPLEX,
        source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
        coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
        complex_sha256="a" * 64,
        freeze_sha256="b" * 64,
    )
    assert (
        contract.validate_frame_evidence(
            frozen,
            expected_complex_sha256="a" * 64,
            expected_freeze_sha256="b" * 64,
        ).status
        == contract.SHARED_COMPLEX_FRAME
    )
    assert (
        contract.validate_frame_evidence(
            frozen, expected_complex_sha256="c" * 64
        ).status
        == contract.FRAME_EVIDENCE_MISMATCH
    )
    no_provenance = dict(frozen)
    assert (
        contract.validate_frame_evidence(no_provenance).status
        == contract.SHARED_COMPLEX_FRAME
    )
    no_provenance["frame_complex_sha256"] = ""
    assert (
        contract.validate_frame_evidence(no_provenance).status
        == contract.FRAME_EVIDENCE_MISSING
    )


def test_frame_evidence_alone_does_not_make_an_alias_or_failed_row_primary():
    alias = rules.decide(_row(role="ligand_alias"))
    assert alias.eligibility == rules.EXCLUDED_REFERENCE_ALIAS
    failed = rules.decide(_row(status="FAILED"))
    assert failed.eligibility == rules.EXCLUDED_NO_EVIDENCE


# ---------------------------------------------------------------------------
# 3. P0-2: PRIMARY requires the full conjunction
# ---------------------------------------------------------------------------


def test_primary_requires_evidence_status_contract_and_role():
    assert rules.decide(_row()).eligibility == rules.PRIMARY

    no_evidence = _row()
    for column in (*contract.FRAME_EVIDENCE_COLUMNS, "reference_frame_status"):
        no_evidence.pop(column, None)
    missing = rules.decide(no_evidence)
    assert missing.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in missing.flags
    assert not missing.primary

    tampered = _row(frame_evidence_sha256="f" * 64)
    assert rules.decide(tampered).eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE

    # Exact status constants only.
    for status in ("UNIQUE", "unique_mapping", "", "RESOLVED"):
        outcome = rules.decide(_row(correspondence_status=status))
        assert outcome.eligibility == rules.EXCLUDED_MISSING_CORRESPONDENCE_STATUS
        assert not outcome.primary

    # Contract equality, not prefix/suffix matching.
    for metric in (
        "r7-1b5-correspondence/1.0.0",
        "r7-1b6-correspondence/1.0.0 ",
        "r7-1b6-correspondence/1.0.0x",
        "",
    ):
        assert rules.decide(_row(metric_contract=metric)).eligibility != rules.PRIMARY


# ---------------------------------------------------------------------------
# 4. P0-3: malformed enumeration evidence fails closed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exhaustive",
    ["", "false", "TRUE", "True", "yes", "1", " true", "true ", "true\t"],
)
def test_malformed_exhaustive_never_claims_uniqueness(exhaustive):
    outcome = rules.decide(_row(exhaustive=exhaustive))
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in outcome.flags
    assert not outcome.primary


@pytest.mark.parametrize(
    "overrides",
    [
        {"visited": "abc"},
        {"visited": "-1"},
        {"visited": "1.0"},
        {"visited": "0"},
        {"visited": ""},
        {"total": "abc"},
        {"total": ""},
        {"total": "0"},
        {"total": "5"},
        {"total": "3"},
        {"visited": "13", "total": "12"},
        {"visited": "2", "total": "12"},
        {"best": ""},
        {"best": "abc"},
        {"best": "-0.100000"},
        {"second": "abc"},
        {"second": "-0.500000"},
        {"gap": "-0.500000"},
        {"second": "0.050000", "best": "0.100000"},
    ],
)
def test_malformed_numeric_evidence_never_claims_uniqueness(overrides):
    outcome = rules.decide(_row(**overrides))
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in outcome.flags
    assert not outcome.primary


def test_visited_total_inconsistency_is_unverified_with_reason():
    # The reviewer-mandated message, matching the independent selection tests.
    outcome = rules.decide(_row(visited="2", total="3"))
    assert outcome.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert rules.FLAG_UNIQUENESS_EVIDENCE_INVALID in outcome.flags
    assert "visited (2) != total (3)" in outcome.reason

    # 29-atom asymmetric carboxylate: unique among admissible views, but only
    # 2 of 12 total permutations were examined, so the row fails closed.
    filtered = rules.decide(_row(visited="2", total="12"))
    assert filtered.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert "visited (2) != total (12)" in filtered.reason
    assert not filtered.primary


def test_literal_true_with_valid_counts_is_the_only_uniqueness_path():
    assert rules.decide(_row(exhaustive="true", visited="1", total="1")).eligibility == rules.PRIMARY


# ---------------------------------------------------------------------------
# 5. Runner TSV writer -> reader -> decide() round-trip with frame columns
# ---------------------------------------------------------------------------


def test_tsv_roundtrip_preserves_frame_evidence_and_primary(tmp_path):
    elements, coords = _carboxylate(14, symmetric=False)
    row = evaluate_row(_meta(elements, coords), _complex_data(elements, coords))
    complete = {"target": "t", "file": "f", "role": "numbered_candidate", **row}
    read_row = _roundtrip(tmp_path, complete)
    assert read_row["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
    for column in contract.FRAME_EVIDENCE_COLUMNS:
        assert read_row[column] == complete[column]
    assert rules.decide(read_row).eligibility == rules.PRIMARY


def test_tsv_roundtrip_without_frame_evidence_is_excluded(tmp_path):
    elements, coords = _carboxylate(14, symmetric=False)
    row = evaluate_row(
        _meta(elements, coords), _complex_data(elements, coords, evidence=False)
    )
    complete = {"target": "t", "file": "f", "role": "numbered_candidate", **row}
    read_row = _roundtrip(tmp_path, complete)
    assert read_row["reference_frame_status"] == contract.FRAME_EVIDENCE_MISSING
    assert rules.decide(read_row).eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE



# ---------------------------------------------------------------------------
# 5b. F1: receptor-pocket evidence is required for PASS / PRIMARY
# ---------------------------------------------------------------------------


def _partial_pocket_complex(elements, coords, keep):
    data = _complex_data(elements, coords)
    pdb_text = _ligand_pdb(elements, coords) + _protein_pdb(
        elements[:keep], coords[:keep]
    )
    data["protein"] = parse_protein_atoms(pdb_text)
    return data


def test_partial_pocket_subset_is_not_pass_and_not_primary():
    elements, coords = _carboxylate(14, symmetric=False)
    meta = _meta(elements, coords)
    row = evaluate_row(meta, _partial_pocket_complex(elements, coords, 10))
    assert row["pocket_status"] == "PARTIAL_SUBSET"
    assert row["status"] != "PASS"
    assert row["detail"].startswith("pocket PARTIAL_SUBSET")
    decision = rules.decide(row)
    assert decision.eligibility == rules.EXCLUDED_POCKET_EVIDENCE
    assert decision.primary is False
    assert rules.FLAG_POCKET_EVIDENCE_INVALID in decision.flags
    # Even a tampered row that claims PASS cannot bypass the selection gate.
    tampered = dict(row, status="PASS")
    assert rules.decide(tampered).eligibility == rules.EXCLUDED_POCKET_EVIDENCE


def test_corrupt_pocket_status_never_sets_pass(monkeypatch):
    elements, coords = _carboxylate(14, symmetric=False)
    for status in ("PARTIAL_SUBSET", "FORBIDDEN_STATUS", "", "subset_verified"):
        monkeypatch.setattr(
            runner,
            "pocket_overlap",
            lambda *args, _status=status, **kwargs: {
                "status": _status,
                "matched": 8,
                "total": 16,
                "fraction": 0.5,
            },
        )
        row = evaluate_row(_meta(elements, coords), _complex_data(elements, coords))
        assert row["pocket_status"] == status
        assert row["status"] == "FAILED"
        assert row["detail"].startswith(f"pocket {status}")


@pytest.mark.parametrize(
    "pocket_status",
    [
        "PARTIAL_SUBSET",
        "NOT_SUBSET",
        "SUBSET_VERIFIED ",
        "subset_verified",
        "SHARED_COMPLEX_FRAME",
        "CORRUPT",
    ],
)
def test_selection_primary_requires_verified_pocket_evidence(pocket_status):
    outcome = rules.decide(_row(pocket_status=pocket_status))
    assert outcome.eligibility == rules.EXCLUDED_POCKET_EVIDENCE
    assert outcome.primary is False
    assert rules.FLAG_POCKET_EVIDENCE_INVALID in outcome.flags
    assert "pocket status" in outcome.reason


def test_selection_primary_rejects_missing_or_blank_pocket_status():
    missing = _row()
    missing.pop("pocket_status")
    for row in (
        missing,
        _row(pocket_status=""),
        _row(pocket_status=None),
        _row(pocket_status="UNKNOWN"),
    ):
        outcome = rules.decide(row)
        assert outcome.eligibility == rules.EXCLUDED_POCKET_EVIDENCE
        assert outcome.primary is False
        assert rules.FLAG_POCKET_EVIDENCE_INVALID in outcome.flags


def test_selection_verified_pocket_status_with_evidence_is_primary():
    outcome = rules.decide(_row(pocket_status="SUBSET_VERIFIED"))
    assert outcome.eligibility == rules.PRIMARY
    assert outcome.primary is True
    assert rules.FLAG_POCKET_EVIDENCE_INVALID not in outcome.flags



# ---------------------------------------------------------------------------
# 6. --preflight-only still reports every contract
# ---------------------------------------------------------------------------


def test_preflight_only_reports_rev6_contracts(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(runner, "preflight", lambda *args, **kwargs: {"freeze": "ok"})
    code = runner.main([
        "--manifest", str(tmp_path / "m.tsv"),
        "--data-dir", str(tmp_path),
        "--complex-freeze", str(tmp_path / "c.json"),
        "--out-dir", str(tmp_path),
        "--user-site", str(tmp_path),
        "--preflight-only",
    ])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "PREFLIGHT_OK"
    assert payload["contracts"] == {
        "run": "r7-1b7-run/3.1.0",
        "correspondence": "r7-1b7-correspondence/1.0.0",
        "selection": "r7-1b7-selection-rules/1.0.0",
        "complex_freeze": "r7-1a3b-correspondence/1.0.0",
        "frame_evidence": "r7-1b6-frame-evidence/1.0.0",
    }
    assert not list(tmp_path.glob("*claim*"))


# ---------------------------------------------------------------------------
# 7. Static verification tool
# ---------------------------------------------------------------------------


def test_static_verification_tool_reports_verified(tmp_path):
    code = verify_rev6_contract.main(["--out-dir", str(tmp_path)])
    assert code == 0
    report = json.loads((tmp_path / "verification.json").read_text())
    assert report["verdict"] == "VERIFIED"
    assert report["summary"]["failed"] == 0
    assert report["tsv_roundtrip"]["passed"] is True
    assert report["frame_evidence_contract"] == contract.FRAME_EVIDENCE_CONTRACT
    assert (tmp_path / "verification.md").is_file()
    cases = {case["case"] for case in report["cases"]}
    for case in (
        "synthetic-carboxylate-16-symmetric",
        "synthetic-carboxylate-16-asymmetric",
        "synthetic-carboxylate-29-symmetric",
        "synthetic-carboxylate-29-asymmetric",
        "atom_order_permutation",
        "rigid_translation_rotation",
        "budget_exhaustion",
        "element_only_perfection",
        "frame_evidence_missing",
        "frame_evidence_blank",
        "frame_evidence_contradictory_kind_source",
        "pocket_status_verified",
        "pocket_status_partial_subset",
        "pocket_status_missing",
        "exhaustive_empty",
        "visited_not_numeric",
        "visited_below_total_2_of_12",
    ):
        assert case in cases
