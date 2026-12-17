"""Independent Wave 4 tests for tools/r7/audit_r7_rev7_population.py.

All fixtures here are synthetic rows built from the public REV7 contract
constants; no CASF input, coordinate file or scorer is loaded. The audit tool
must recompute eligibility, denominator, per-target breakdowns and
distributions from the stored rows, and reject tampered copies.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.r7 import audit_r7_rev7_population as audit_tool  # noqa: E402

APPROVED_COMPLEX = audit_tool.APPROVED_COMPLEX_SHA256
FREEZE = audit_tool.APPROVED_FREEZE_SHA256
CORR = audit_tool.CORRESPONDENCE_CONTRACT
FRAME = audit_tool.FRAME_EVIDENCE_CONTRACT
FRAME_SHA = "a" * 64
MAPPING_SHA = "c" * 64


def _base_row(target: str, file_name: str, **overrides: str) -> dict[str, str]:
    row = {column: "" for column in audit_tool.ROW_COLUMNS}
    row.update(
        {
            "target": target,
            "file": file_name,
            "role": "numbered_candidate",
            "status": "PASS",
            "detail": "",
            "ligand_status": "MATCHED_UNIQUE",
            "ligand_key": "LIG:A:1",
            "metric_contract": CORR,
            "aligned_conformer_rmsd": "0.500000",
            "docking_rmsd_to_reference": "1.500000",
            "reference_frame_status": "SHARED_COMPLEX_FRAME",
            "frame_source": "FROZEN_COMPLEX_PDB",
            "frame_evidence_contract": FRAME,
            "frame_evidence_kind": "FROZEN_COMPLEX_FREEZE",
            "frame_coordinate_frame": "CARTESIAN_FROZEN_COMPLEX",
            "frame_complex_sha256": APPROVED_COMPLEX[target],
            "frame_freeze_sha256": FREEZE,
            "frame_fixture_id": "",
            "frame_evidence_sha256": FRAME_SHA,
            "best": "0.500000",
            "second": "0.800000",
            "gap": "0.300000",
            "visited": "2",
            "total": "2",
            "exhaustive": "true",
            "candidates": "CAND:A:0",
            "pocket_status": "SUBSET_VERIFIED",
            "pocket_fraction": "1.0000",
            "unit_status": "PLAUSIBLE_ANGSTROM",
            "mapping_sha256": MAPPING_SHA,
            "atoms": "20",
            "correspondence_status": "UNIQUE_MAPPING",
            "graph_scope": "ELEMENT_CONNECTIVITY_PRESERVING",
            "copy_status": "NOT_APPLICABLE",
            "eligibility": "PRIMARY",
        }
    )
    row.update(overrides)
    return row


def _alias_row(target: str, file_name: str) -> dict[str, str]:
    return _base_row(
        target,
        file_name,
        role="ligand_alias",
        status="PASS",
        detail="",
        ligand_status="MATCHED_UNIQUE",
        aligned_conformer_rmsd="0.000000",
        docking_rmsd_to_reference="0.000000",
        best="0.000000",
        second="",
        gap="",
        visited="1",
        total="1",
        exhaustive="true",
        pocket_status="SUBSET_VERIFIED",
        pocket_fraction="1.0000",
        correspondence_status="UNIQUE_MAPPING",
        copy_status="NOT_APPLICABLE",
        eligibility="EXCLUDED_REFERENCE_ALIAS",
    )


def _sensitivity_row(target: str, file_name: str, *, failed: bool = False) -> dict[str, str]:
    if failed:
        row = _base_row(
            target,
            file_name,
            status="FAILED",
            detail="pocket PARTIAL_SUBSET (80.00% matched)",
            aligned_conformer_rmsd="0.700000",
            docking_rmsd_to_reference="2.500000",
            best="0.700000",
            second="0.900000",
            gap="0.200000",
            visited="2",
            total="4",
            pocket_status="PARTIAL_SUBSET",
            pocket_fraction="0.8000",
            correspondence_status="AMBIGUOUS_MAPPING",
            eligibility="SENSITIVITY_MAPPING_AMBIGUOUS",
        )
        return row
    return _base_row(
        target,
        file_name,
        status="PASS",
        detail="",
        aligned_conformer_rmsd="0.700000",
        docking_rmsd_to_reference="2.500000",
        best="0.700000",
        second="0.900000",
        gap="0.200000",
        visited="2",
        total="4",
        pocket_status="SUBSET_VERIFIED",
        pocket_fraction="1.0000",
        correspondence_status="AMBIGUOUS_MAPPING",
        eligibility="SENSITIVITY_MAPPING_AMBIGUOUS",
    )


def _unverified_row(target: str, file_name: str) -> dict[str, str]:
    return _base_row(
        target,
        file_name,
        status="FAILED",
        detail="pocket PARTIAL_SUBSET (85.00% matched)",
        aligned_conformer_rmsd="0.600000",
        docking_rmsd_to_reference="1.200000",
        best="0.600000",
        second="0.800000",
        gap="0.200000",
        visited="4",
        total="8",
        exhaustive="true",
        pocket_status="PARTIAL_SUBSET",
        pocket_fraction="0.8500",
        correspondence_status="UNIQUE_MAPPING",
        eligibility="UNIQUENESS_UNVERIFIED",
    )


def _copy_row(target: str, file_name: str) -> dict[str, str]:
    return _base_row(
        target,
        file_name,
        status="AMBIGUOUS",
        detail="multiple residues match; selection deferred to coordinate evidence",
        ligand_status="AMBIGUOUS",
        aligned_conformer_rmsd="0.400000",
        docking_rmsd_to_reference="1.100000",
        best="0.400000",
        second="0.600000",
        gap="0.200000",
        visited="2",
        total="4",
        exhaustive="true",
        pocket_status="SUBSET_VERIFIED",
        pocket_fraction="1.0000",
        correspondence_status="UNIQUE_MAPPING",
        copy_status="AMBIGUOUS",
        eligibility="COPY_EQUIVALENCE_UNVERIFIED",
    )


def synthetic_rows() -> list[dict[str, str]]:
    rows = [
        _alias_row("1gpk", "1gpk_alias"),
        _base_row("1gpk", "1gpk_1"),
        _base_row("1gpk", "1gpk_2"),
        _alias_row("2xb8", "2xb8_alias"),
        _sensitivity_row("2xb8", "2xb8_1", failed=True),
        _unverified_row("2xb8", "2xb8_2"),
        _alias_row("3b27", "3b27_alias"),
        _base_row("3b27", "3b27_1"),
        _base_row("3b27", "3b27_2"),
        _alias_row("3uo4", "3uo4_alias"),
        _base_row("3uo4", "3uo4_1"),
        _sensitivity_row("3uo4", "3uo4_2", failed=False),
        _alias_row("4ivc", "4ivc_alias"),
        _copy_row("4ivc", "4ivc_1"),
        _copy_row("4ivc", "4ivc_2"),
    ]
    return rows


def _write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=list(audit_tool.ROW_COLUMNS),
            delimiter="\t",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)


def _run_record(rows: list[dict[str, str]]) -> dict:
    eligibility = Counter(row["eligibility"] for row in rows)
    status = Counter(row["status"] for row in rows)
    targets: dict[str, dict[str, int]] = {}
    for target in audit_tool.APPROVED_TARGETS:
        sub = [row for row in rows if row["target"] == target]
        counts = {
            "pass": sum(1 for row in sub if row["status"] == "PASS"),
            "ambiguous": sum(1 for row in sub if row["status"] == "AMBIGUOUS"),
            "failed": sum(1 for row in sub if row["status"] == "FAILED"),
        }
        targets[target] = {key: value for key, value in counts.items() if value}
    total = len(rows)
    return {
        "contract": audit_tool.RUN_CONTRACT,
        "selection_contract": audit_tool.SELECTION_CONTRACT,
        "correspondence_contract": CORR,
        "frame_evidence_contract": FRAME,
        "complex_freeze_contract": audit_tool.APPROVED_COMPLEX_FREEZE_CONTRACT,
        "approved_freeze_sha256": FREEZE,
        "complex_freeze_sha256": FREEZE,
        "approved_targets": list(audit_tool.APPROVED_TARGETS),
        "manifest_sha256": audit_tool.APPROVED_MANIFEST_SHA256,
        "total_rows": total,
        "eligibility": {
            key: value for key, value in sorted(eligibility.items()) if value
        },
        "denominator": {
            "total_rows": total,
            "accounted_rows": total,
            "unaccounted_rows": 0,
            "unexpected_eligibilities": [],
            "negative_counts": [],
            "ok": True,
        },
        "pass": status.get("PASS", 0),
        "ambiguous": status.get("AMBIGUOUS", 0),
        "failed": status.get("FAILED", 0),
        "format_mismatch": status.get("FORMAT_MISMATCH", 0),
        "not_run": status.get("NOT_RUN", 0),
        "targets": targets,
        "status": "COMPLETED_WITH_FAILURES",
        "run_id": "synthetic-rev7-001",
        "complexes": 5,
    }


def _fixture(tmp_path: Path) -> tuple[Path, Path, list[dict[str, str]]]:
    rows = synthetic_rows()
    rows_path = tmp_path / "rows.tsv"
    _write_rows(rows_path, rows)
    run_path = tmp_path / "run.json"
    run_path.write_text(
        json.dumps(_run_record(rows), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return rows_path, run_path, rows


def _audit(rows_path: Path, run_path: Path | None = None, **kwargs):
    return audit_tool.audit(
        rows_path,
        run_json_path=run_path,
        expected_total_rows=kwargs.pop("expected_total_rows", 15),
        expected_4ivc_copy_equivalence=kwargs.pop(
            "expected_4ivc_copy_equivalence", 2
        ),
        **kwargs,
    )


def _mutated_rows(
    base: list[dict[str, str]], file_name: str, **changes: str
) -> list[dict[str, str]]:
    rows = [dict(row) for row in base]
    for row in rows:
        if row["file"] == file_name:
            row.update(changes)
            break
    else:  # pragma: no cover - fixture bug
        raise AssertionError(f"missing fixture row {file_name}")
    return rows


def test_synthetic_population_passes_every_independent_check(tmp_path):
    rows_path, run_path, rows = _fixture(tmp_path)
    report = _audit(rows_path, run_path)

    assert report["audit_ok"] is True
    assert report["findings"] == []
    assert all(value is True for key, value in report["checks"].items() if key != "run_record_consistency")
    assert report["checks"]["run_record_consistency"] is True
    assert report["summary"]["total_rows"] == 15
    assert report["summary"]["eligibility_counts"] == {
        "COPY_EQUIVALENCE_UNVERIFIED": 2,
        "EXCLUDED_REFERENCE_ALIAS": 5,
        "PRIMARY": 5,
        "SENSITIVITY_MAPPING_AMBIGUOUS": 2,
        "UNIQUENESS_UNVERIFIED": 1,
    }
    assert report["summary"]["eligibility_sum"] == 15
    assert report["summary"]["denominator"]["ok"] is True
    assert report["summary"]["legacy_diagnostic"] == 0
    assert report["summary"]["four_ivc"] == {
        "rows": 3,
        "numbered_rows": 2,
        "copy_equivalence_unverified": 2,
        "expected_copy_equivalence": 2,
        "numbered_buckets": {"COPY_EQUIVALENCE_UNVERIFIED": 2},
        "ok": True,
    }
    assert report["primary_checks"]["checked"] == 5
    assert report["primary_checks"]["violation_count"] == 0
    assert report["tamper_checks"]["eligibility_mismatch_count"] == 0
    assert report["tamper_checks"]["coordinate_violation_count"] == 0
    assert report["tamper_checks"]["status_violation_count"] == 0
    assert report["tamper_checks"]["contract_violation_count"] == 0
    assert report["tamper_checks"]["frame_violation_count"] == 0
    assert report["rows"]["header"] == list(audit_tool.ROW_COLUMNS)
    assert report["summary"]["target_counts"] == {
        "1gpk": 3,
        "2xb8": 3,
        "3b27": 3,
        "3uo4": 3,
        "4ivc": 3,
    }

    per_target = report["per_target"]
    assert per_target["1gpk"] == {
        **per_target["1gpk"],
        "original": 3,
        "unique": 2,
        "aliases": 1,
        "primary": 2,
        "sensitivity": 0,
        "unverified": 0,
        "excluded": 0,
        "legacy": 0,
        "failed": 0,
        "pass": 3,
        "ambiguous": 0,
        "eligibility": {"PRIMARY": 2},
        "funnel_ok": True,
    }
    assert per_target["2xb8"]["original"] == 3
    assert per_target["2xb8"]["unique"] == 2
    assert per_target["2xb8"]["sensitivity"] == 1
    assert per_target["2xb8"]["unverified"] == 1
    assert per_target["2xb8"]["primary"] == 0
    assert per_target["2xb8"]["failed"] == 2
    assert per_target["2xb8"]["funnel_ok"] is True
    assert per_target["3b27"]["primary"] == 2
    assert per_target["3uo4"]["primary"] == 1
    assert per_target["3uo4"]["sensitivity"] == 1
    assert per_target["3uo4"]["funnel_ok"] is True
    assert per_target["4ivc"]["unverified"] == 2
    assert per_target["4ivc"]["original"] == 3
    assert per_target["4ivc"]["unique"] == 2
    assert per_target["4ivc"]["funnel_ok"] is True
    assert rows  # synthetic fixture is non-empty


def test_distributions_computed_from_stored_rows(tmp_path):
    rows_path, run_path, _ = _fixture(tmp_path)
    report = _audit(rows_path, run_path)
    distributions = report["distributions"]

    assert distributions["graph_scope"] == {
        "ELEMENT_CONNECTIVITY_PRESERVING": 15
    }
    assert distributions["role"] == {"ligand_alias": 5, "numbered_candidate": 10}
    assert distributions["status"] == {"AMBIGUOUS": 2, "FAILED": 2, "PASS": 11}

    gap = distributions["mapping_gap"]
    assert gap["rows_with_gap"] == 10
    assert gap["rows_without_gap"] == 5
    assert gap["stats"]["count"] == 10
    assert gap["stats"]["min"] == 0.2
    assert gap["stats"]["max"] == 0.3
    assert gap["stats"]["median"] == 0.25
    assert gap["lt_0_25"] == 5
    assert gap["lt_0_5"] == 10
    assert gap["ge_0_25"] == 5
    assert gap["by_target"]["1gpk"]["count"] == 2
    assert gap["by_target"]["1gpk"]["lt_0_25"] == 0
    assert gap["by_target"]["2xb8"]["lt_0_25"] == 2

    docking = distributions["docking_rmsd_to_reference"]
    assert docking["rows_with_value"] == 15
    assert docking["stats"]["count"] == 15
    assert docking["stats"]["max"] == 2.5
    assert docking["gt_1_0"] == 10
    assert docking["gt_2_0"] == 2
    assert docking["gt_5_0"] == 0
    assert docking["zero"] == 5
    assert docking["primary"]["gt_1_0"] == 5
    assert docking["by_target"]["2xb8"]["max"] == 2.5

    aligned = distributions["aligned_conformer_rmsd"]
    assert aligned["rows_with_value"] == 15
    assert aligned["stats"]["max"] == 0.7
    assert aligned["gt_1_0"] == 0
    assert aligned["gt_2_0"] == 0
    assert aligned["zero"] == 5
    assert aligned["by_target"]["4ivc"]["max"] == 0.4

    pocket = distributions["pocket_subset"]
    assert pocket["status_counts"] == {
        "PARTIAL_SUBSET": 2,
        "SUBSET_VERIFIED": 13,
    }
    assert pocket["rows_with_fraction"] == 15
    assert pocket["fraction_stats"]["min"] == 0.8
    assert pocket["fraction_stats"]["max"] == 1.0
    assert pocket["fraction_eq_1"] == 13
    assert pocket["fraction_lt_1"] == 2
    assert pocket["by_target"]["2xb8"]["status_counts"] == {
        "PARTIAL_SUBSET": 2,
        "SUBSET_VERIFIED": 1,
    }


def test_cli_writes_json_and_exit_codes(tmp_path, capsys):
    rows_path, run_path, _ = _fixture(tmp_path)
    out_path = tmp_path / "audit.json"
    code = audit_tool.main(
        [
            "--rows",
            str(rows_path),
            "--run-json",
            str(run_path),
            "--json-out",
            str(out_path),
            "--expected-total-rows",
            "15",
            "--expected-4ivc-copy-equivalence",
            "2",
        ]
    )
    assert code == 0
    stdout = json.loads(capsys.readouterr().out)
    assert stdout["audit_ok"] is True
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    assert saved["audit_ok"] is True
    assert saved["rows"]["sha256"] == audit_tool._sha256_file(rows_path)

    tampered = _mutated_rows(
        synthetic_rows(), "1gpk_1", aligned_conformer_rmsd="0.900000"
    )
    _write_rows(rows_path, tampered)
    code = audit_tool.main(
        [
            "--rows",
            str(rows_path),
            "--expected-total-rows",
            "15",
            "--expected-4ivc-copy-equivalence",
            "2",
        ]
    )
    assert code == 1
    stdout = json.loads(capsys.readouterr().out)
    assert stdout["audit_ok"] is False
    assert "COORDINATE_FIELD_INVALID" in stdout["finding_kinds"]


@pytest.mark.parametrize(
    ("file_name", "changes", "expected_kind"),
    [
        (
            "1gpk_1",
            {"aligned_conformer_rmsd": "0.900000"},
            "COORDINATE_FIELD_INVALID",
        ),
        (
            "1gpk_1",
            {"docking_rmsd_to_reference": "-1.000000"},
            "COORDINATE_FIELD_INVALID",
        ),
        (
            "1gpk_1",
            {"gap": "0.100000"},
            "COORDINATE_FIELD_INVALID",
        ),
        (
            "1gpk_1",
            {"best": "0.700000"},
            "COORDINATE_FIELD_INVALID",
        ),
        (
            "1gpk_1",
            {"pocket_fraction": "0.5000"},
            "COORDINATE_FIELD_INVALID",
        ),
        (
            "1gpk_1",
            {"visited": "3"},
            "COORDINATE_FIELD_INVALID",
        ),
        (
            "1gpk_1",
            {"graph_scope": "UNKNOWN_SCOPE"},
            "UNKNOWN_GRAPH_SCOPE",
        ),
        (
            "1gpk_1",
            {"status": "FAILED"},
            "PRIMARY_ROW_INVARIANT",
        ),
        (
            "2xb8_2",
            {"status": "PASS"},
            "STATUS_INCONSISTENT",
        ),
        (
            "1gpk_1",
            {"eligibility": "SENSITIVITY_MAPPING_AMBIGUOUS"},
            "ELIGIBILITY_MISMATCH",
        ),
        (
            "1gpk_1",
            {"metric_contract": "r7-1b6-correspondence/1.0.0"},
            "CONTRACT_VIOLATION",
        ),
        (
            "1gpk_1",
            {"frame_evidence_contract": "r7-1b5-frame-evidence/1.0.0"},
            "CONTRACT_VIOLATION",
        ),
        (
            "1gpk_1",
            {"frame_complex_sha256": "0" * 64},
            "FRAME_PIN_EVIDENCE",
        ),
        (
            "1gpk_1",
            {"frame_freeze_sha256": "f" * 64},
            "FRAME_PIN_EVIDENCE",
        ),
        (
            "1gpk_1",
            {"exhaustive": "TRUE"},
            "PRIMARY_ROW_INVARIANT",
        ),
        (
            "1gpk_1",
            {"pocket_status": "PARTIAL_SUBSET", "pocket_fraction": "0.9000"},
            "PRIMARY_ROW_INVARIANT",
        ),
        (
            "4ivc_1",
            {"eligibility": "UNIQUENESS_UNVERIFIED"},
            "FOUR_IVC_COPY_EQUIVALENCE",
        ),
        (
            "1gpk_1",
            {"eligibility": "LEGACY_DIAGNOSTIC"},
            "LEGACY_DIAGNOSTIC_PRESENT",
        ),
    ],
)
def test_tampered_row_is_rejected(tmp_path, file_name, changes, expected_kind):
    rows_path = tmp_path / "rows.tsv"
    rows = _mutated_rows(synthetic_rows(), file_name, **changes)
    _write_rows(rows_path, rows)
    report = _audit(rows_path, None)
    assert report["audit_ok"] is False
    assert expected_kind in report["finding_kinds"]


def test_removed_row_and_duplicate_file_are_rejected(tmp_path):
    rows_path = tmp_path / "rows.tsv"
    rows = synthetic_rows()
    _write_rows(rows_path, rows[:-1])
    report = _audit(rows_path, None)
    assert report["audit_ok"] is False
    assert "ROW_COUNT_MISMATCH" in report["finding_kinds"]

    duplicate = _mutated_rows(synthetic_rows(), "1gpk_2", file="1gpk_1")
    _write_rows(rows_path, duplicate)
    report = _audit(rows_path, None)
    assert report["audit_ok"] is False
    assert "DUPLICATE_OR_EMPTY_FILE" in report["finding_kinds"]


def test_wrong_expected_population_size_fails(tmp_path):
    rows_path, run_path, _ = _fixture(tmp_path)
    report = _audit(rows_path, run_path, expected_total_rows=370)
    assert report["audit_ok"] is False
    assert "ROW_COUNT_MISMATCH" in report["finding_kinds"]
    report = _audit(rows_path, run_path, expected_4ivc_copy_equivalence=3)
    assert report["audit_ok"] is False
    assert "FOUR_IVC_COPY_EQUIVALENCE" in report["finding_kinds"]


def test_header_schema_tamper_is_rejected(tmp_path):
    rows_path, _, _ = _fixture(tmp_path)
    text = rows_path.read_text(encoding="utf-8")
    text = text.replace("\teligibility\n", "\teligibility_renamed\n", 1)
    schema_path = tmp_path / "schema.tsv"
    schema_path.write_text(text, encoding="utf-8")
    report = _audit(schema_path, None)
    assert report["audit_ok"] is False
    assert "SCHEMA" in report["finding_kinds"]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("contract", "r7-1b7-run/3.0.0"),
        ("selection_contract", "r7-1b6-selection-rules/1.0.0"),
        ("correspondence_contract", "r7-1b6-correspondence/1.0.0"),
        ("frame_evidence_contract", "r7-1b5-frame-evidence/1.0.0"),
        ("complex_freeze_contract", "r7-1a3b-correspondence/0.9.0"),
        ("approved_freeze_sha256", "0" * 64),
        ("complex_freeze_sha256", "0" * 64),
        ("approved_targets", ["1gpk", "2xb8", "3b27", "3uo4"]),
        ("manifest_sha256", "0" * 64),
        ("total_rows", 14),
        ("eligibility", {"PRIMARY": 15}),
        ("failed", 0),
        ("targets", {"1gpk": {"pass": 3}}),
        ("status", "RUNNING"),
    ],
)
def test_tampered_run_record_is_rejected(tmp_path, key, value):
    rows_path, run_path, rows = _fixture(tmp_path)
    record = _run_record(rows)
    record[key] = value
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(json.dumps(record), encoding="utf-8")
    report = _audit(rows_path, tampered_path)
    assert report["audit_ok"] is False
    assert "RUN_RECORD_MISMATCH" in report["finding_kinds"]


def test_run_record_omitted_is_allowed_but_required_for_selection_contract(tmp_path):
    rows_path, _, _ = _fixture(tmp_path)
    report = _audit(rows_path, None)
    assert report["audit_ok"] is True
    assert report["checks"]["run_record_consistency"] is None
    assert report["run_record"] == {"provided": False}

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    report = _audit(rows_path, bad_json)
    assert report["audit_ok"] is False
    assert "RUN_RECORD_UNREADABLE" in report["finding_kinds"]


def test_missing_rows_file_exits_2(tmp_path, capsys):
    code = audit_tool.main(["--rows", str(tmp_path / "missing.tsv")])
    assert code == 2
    assert json.loads(capsys.readouterr().out)["audit_ok"] is False


def test_tool_has_no_casf_or_scorer_imports():
    source = Path(audit_tool.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "rdkit",
        "CASF",
        "casf",
        "betelgeuze_engine_v2",
        "subprocess",
        "urllib",
        "requests",
    ):
        if forbidden == "CASF":
            # The docstring mentions CASF only to state it is never loaded.
            assert "never reloads CASF" in source
            continue
        assert forbidden not in source
