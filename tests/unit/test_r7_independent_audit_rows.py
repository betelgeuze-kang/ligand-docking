"""Unit tests for the independent R7 row-table audit tool (synthetic tables)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.r7 import audit_r7_rows as audit


B7 = "r7-1b7-correspondence/1.0.0"
B6 = "r7-1b6-correspondence/1.0.0"
B5 = "r7-1b5-correspondence/1.0.0"
SHA = "a" * 64


def _write_tsv(path: Path, header, rows) -> Path:
    lines = ["\t".join(header)]
    for row in rows:
        lines.append("\t".join(str(cell) for cell in row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _runner_header():
    return list(audit.RUNNER_COLUMNS) + [
        "docking_rmsd_to_reference",
        "frame_source",
        "frame_evidence_contract",
        "frame_evidence_kind",
        "frame_coordinate_frame",
        "frame_complex_sha256",
        "frame_freeze_sha256",
        "frame_fixture_id",
        "frame_evidence_sha256",
    ]


def _runner_row(**overrides):
    row = {
        "target": "1abc",
        "file": "1abc_lig",
        "role": "numbered_candidate",
        "status": "PASS",
        "ligand_status": "MATCHED_UNIQUE",
        "ligand_key": "1abc:1",
        "metric_contract": B7,
        "correspondence_status": "UNIQUE_MAPPING",
        "exhaustive": "true",
        "visited": "1",
        "total": "1",
        "reference_frame_status": "SHARED_COMPLEX_FRAME",
        "mapping_sha256": SHA,
        "copy_status": "",
        "docking_rmsd_to_reference": "0.5",
        "frame_source": "SYNTHETIC_FIXTURE",
        "frame_evidence_contract": "r7-1b6-frame-evidence/1.0.0",
        "frame_evidence_kind": "SYNTHETIC_FIXTURE",
        "frame_coordinate_frame": "CARTESIAN_FROZEN_COMPLEX",
        "frame_complex_sha256": "",
        "frame_freeze_sha256": "",
        "frame_fixture_id": "fixture-1",
        "frame_evidence_sha256": "b" * 64,
    }
    row.update(overrides)
    return row


def _runner_table(tmp_path: Path, rows) -> Path:
    header = _runner_header()
    return _write_tsv(
        tmp_path / "run.rows.tsv", header, [[row.get(column, "") for column in header] for row in rows]
    )


def _codes(report) -> set[str]:
    return {violation["code"] for violation in report["violations"]}


def test_valid_rev7_runner_table_passes(tmp_path):
    path = _runner_table(tmp_path, [_runner_row()])
    report = audit.audit_table(path)
    assert report["audit_ok"] is True
    assert report["violations"] == []
    assert report["diagnostics"]["rows"] == 1
    assert report["diagnostics"]["by_contract"] == {B7: 1}


def test_malformed_exhaustive_strings_are_rejected(tmp_path):
    path = _runner_table(tmp_path, [_runner_row(exhaustive="True")])
    codes = _codes(audit.audit_table(path))
    assert "MALFORMED_EXHAUSTIVE" in codes
    assert "EXHAUSTIVE_NOT_TRUE" in codes


def test_unique_claim_with_incomplete_enumeration_is_rejected(tmp_path):
    path = _runner_table(tmp_path, [_runner_row(visited="2", total="3")])
    codes = _codes(audit.audit_table(path))
    assert "EXHAUSTIVE_COUNT_MISMATCH" in codes


def test_rev6_ambiguous_row_may_have_fewer_views_than_assignments(tmp_path):
    path = _runner_table(
        tmp_path,
        [
            _runner_row(
                status="AMBIGUOUS",
                ligand_status="AMBIGUOUS",
                ligand_key="",
                copy_status="AMBIGUOUS",
                correspondence_status="AMBIGUOUS_MAPPING",
                visited="12",
                total="720",
            )
        ],
    )
    report = audit.audit_table(path)
    assert report["audit_ok"] is True
    assert report["diagnostics"]["exhaustive_views_below_total"] == 1


def test_rev5_counter_semantics_require_exact_equality(tmp_path):
    path = _runner_table(tmp_path, [_runner_row(metric_contract=B5, visited="2", total="3")])
    codes = _codes(audit.audit_table(path))
    assert "EXHAUSTIVE_COUNT_MISMATCH" in codes


def test_duplicate_file_rows_are_never_silently_merged(tmp_path):
    path = _runner_table(tmp_path, [_runner_row(), _runner_row()])
    report = audit.audit_table(path)
    assert "DUPLICATE_FILE_ROW" in _codes(report)
    assert report["diagnostics"]["duplicate_file_rows"] == 1


def test_target_file_prefix_mismatch_is_rejected(tmp_path):
    path = _runner_table(tmp_path, [_runner_row(file="2xyz_lig")])
    assert "TARGET_FILE_MISMATCH" in _codes(audit.audit_table(path))


@pytest.mark.parametrize(
    "overrides, code",
    [
        ({"role": "receptor"}, "UNKNOWN_ROLE"),
        ({"status": "OK"}, "UNKNOWN_STATUS"),
        ({"metric_contract": "r7-x-correspondence/1.0.0"}, "UNKNOWN_METRIC_CONTRACT"),
        ({"correspondence_status": "MAYBE"}, "UNKNOWN_CORRESPONDENCE_STATUS"),
        ({"ligand_status": "MAYBE"}, "UNKNOWN_LIGAND_STATUS"),
        ({"copy_status": "MAYBE"}, "UNKNOWN_COPY_STATUS"),
        ({"mapping_sha256": "abc"}, "MALFORMED_MAPPING_SHA"),
        ({"reference_frame_status": "NOPE"}, "UNKNOWN_FRAME_STATUS"),
    ],
)
def test_unknown_vocabulary_tokens_are_rejected(tmp_path, overrides, code):
    path = _runner_table(tmp_path, [_runner_row(**overrides)])
    assert code in _codes(audit.audit_table(path))


def test_missing_correspondence_status_is_rejected(tmp_path):
    path = _runner_table(tmp_path, [_runner_row(correspondence_status="")])
    assert "MISSING_CORRESPONDENCE_STATUS" in _codes(audit.audit_table(path))


def test_alias_pass_row_is_rejected(tmp_path):
    path = _runner_table(tmp_path, [_runner_row(role="ligand_alias", status="PASS")])
    assert "ALIAS_ROW_PASS" in _codes(audit.audit_table(path))


def test_pass_unique_row_needs_verified_shared_frame(tmp_path):
    path = _runner_table(
        tmp_path,
        [
            _runner_row(
                reference_frame_status="FRAME_EVIDENCE_MISSING",
                frame_source="",
                frame_evidence_contract="",
                frame_evidence_kind="",
                frame_coordinate_frame="",
                frame_fixture_id="",
                frame_evidence_sha256="",
            )
        ],
    )
    assert "FRAME_EVIDENCE_MISSING_FOR_PASS" in _codes(audit.audit_table(path))


def test_rev6_shared_frame_requires_complete_provenance(tmp_path):
    cases = [
        {"frame_evidence_sha256": ""},
        {"frame_evidence_sha256": "XYZ"},
        {"frame_evidence_contract": "r7-1b5-frame-evidence/1.0.0"},
        {"frame_evidence_kind": "SOMETHING"},
        {"frame_source": "FROZEN_COMPLEX_PDB"},
        {"frame_coordinate_frame": "SCREEN"},
        {"frame_fixture_id": "bad id"},
        {"frame_kind": None},
    ]
    path = _runner_table(
        tmp_path, [_runner_row(**case | {"file": f"1abc_lig{index}"}) for index, case in enumerate(cases)]
    )
    assert "FRAME_EVIDENCE_INCOMPLETE" in _codes(audit.audit_table(path))


def test_rev6_frozen_frame_requires_sha_and_forbids_fixture(tmp_path):
    path = _runner_table(
        tmp_path,
        [
            _runner_row(
                frame_evidence_kind="FROZEN_COMPLEX_FREEZE",
                frame_source="FROZEN_COMPLEX_PDB",
                frame_complex_sha256="",
                frame_freeze_sha256="",
                frame_fixture_id="fixture-1",
            )
        ],
    )
    assert "FRAME_EVIDENCE_INCOMPLETE" in _codes(audit.audit_table(path))


def test_mapping_digest_groups_are_reported(tmp_path):
    path = _runner_table(
        tmp_path,
        [
            _runner_row(file="1abc_lig1", target="1abc"),
            _runner_row(file="1abc_lig2", target="1abc"),
        ],
    )
    diagnostics = audit.audit_table(path)["diagnostics"]
    assert diagnostics["mapping_sha_groups"] == {SHA: ["1abc_lig1", "1abc_lig2"]}


# ---------------------------------------------------------------------------
# Eligibility tables
# ---------------------------------------------------------------------------


def _eligibility_header():
    return list(audit.ELIGIBILITY_COLUMNS)


def _eligibility_row(**overrides):
    row = {
        "target": "1abc",
        "file": "1abc_lig",
        "role": "numbered_candidate",
        "eligibility": "PRIMARY",
        "metric_contract": B7,
        "correspondence_status": "UNIQUE_MAPPING",
        "frame_offset_angstrom": "0.5",
        "mapping_gap_angstrom": "",
        "mapping_sha256": SHA,
        "copy_status": "",
        "flags": "",
        "reason": "ok",
    }
    row.update(overrides)
    return row


def _eligibility_table(tmp_path: Path, rows) -> Path:
    header = _eligibility_header()
    return _write_tsv(
        tmp_path / "eligibility.rows.tsv", header,
        [[row.get(column, "") for column in header] for row in rows],
    )


def test_valid_eligibility_table_passes(tmp_path):
    path = _eligibility_table(tmp_path, [_eligibility_row()])
    report = audit.audit_table(path)
    assert report["audit_ok"] is True
    assert report["diagnostics"]["primary_rows"] == 1


def test_primary_without_current_contract_is_rejected(tmp_path):
    path = _eligibility_table(tmp_path, [_eligibility_row(metric_contract=B5)])
    assert "PRIMARY_WITH_UNVERIFIED_EVIDENCE" in _codes(audit.audit_table(path))


def test_primary_with_previous_rev6_contract_is_rejected(tmp_path):
    path = _eligibility_table(tmp_path, [_eligibility_row(metric_contract=B6)])
    assert "PRIMARY_WITH_UNVERIFIED_EVIDENCE" in _codes(audit.audit_table(path))


def test_primary_with_unverified_flag_is_rejected(tmp_path):
    path = _eligibility_table(
        tmp_path, [_eligibility_row(flags="UNIQUENESS_UNVERIFIED")]
    )
    assert "PRIMARY_WITH_UNVERIFIED_EVIDENCE" in _codes(audit.audit_table(path))


def test_primary_with_large_offset_is_rejected(tmp_path):
    path = _eligibility_table(
        tmp_path, [_eligibility_row(frame_offset_angstrom="2.0")]
    )
    assert "PRIMARY_WITH_UNVERIFIED_EVIDENCE" in _codes(audit.audit_table(path))


def test_primary_requires_unique_mapping(tmp_path):
    path = _eligibility_table(
        tmp_path, [_eligibility_row(correspondence_status="AMBIGUOUS_MAPPING")]
    )
    assert "PRIMARY_WITH_UNVERIFIED_EVIDENCE" in _codes(audit.audit_table(path))


def test_alias_rows_must_be_excluded(tmp_path):
    path = _eligibility_table(
        tmp_path,
        [
            _eligibility_row(role="ligand_alias", eligibility="PRIMARY"),
            _eligibility_row(
                file="1abc_alias",
                role="numbered_candidate",
                eligibility="EXCLUDED_REFERENCE_ALIAS",
            ),
        ],
    )
    codes = _codes(audit.audit_table(path))
    assert "ALIAS_NOT_EXCLUDED" in codes
    assert "ALIAS_ROLE_MISMATCH" in codes


def test_copy_contradictions_are_rejected(tmp_path):
    path = _eligibility_table(
        tmp_path,
        [
            _eligibility_row(
                eligibility="COPY_EQUIVALENCE_UNVERIFIED", copy_status="AMBIGUOUS"
            ),
            _eligibility_row(
                file="1abc_lig2",
                eligibility="PRIMARY",
                copy_status="EQUIVALENT",
            ),
        ],
    )
    assert "COPY_STATUS_CONTRADICTION" in _codes(audit.audit_table(path))


def test_current_contract_cannot_yield_legacy_diagnostic(tmp_path):
    path = _eligibility_table(
        tmp_path, [_eligibility_row(eligibility="LEGACY_DIAGNOSTIC")]
    )
    assert "CONTRACT_ELIGIBILITY_CONTRADICTION" in _codes(audit.audit_table(path))


def test_unknown_eligibility_is_rejected(tmp_path):
    path = _eligibility_table(tmp_path, [_eligibility_row(eligibility="MAYBE")])
    assert "UNKNOWN_ELIGIBILITY" in _codes(audit.audit_table(path))


# ---------------------------------------------------------------------------
# Table-level parsing and CLI
# ---------------------------------------------------------------------------


def test_runner_table_missing_required_columns_is_an_error(tmp_path):
    path = _write_tsv(tmp_path / "bad.tsv", ["target", "file"], [["1abc", "1abc_lig"]])
    with pytest.raises(audit.RowsAuditError):
        audit.audit_table(path)


def test_empty_table_is_an_error(tmp_path):
    path = _write_tsv(tmp_path / "empty.tsv", list(audit.RUNNER_COLUMNS), [])
    with pytest.raises(audit.RowsAuditError):
        audit.audit_table(path)


def test_duplicate_header_is_an_error(tmp_path):
    path = _write_tsv(
        tmp_path / "dup.tsv", ["target", "target"], [["1abc", "1abc"]]
    )
    with pytest.raises(audit.RowsAuditError):
        audit.audit_table(path)


def test_cli_writes_json_and_returns_zero_on_success(tmp_path, capsys):
    path = _runner_table(tmp_path, [_runner_row()])
    output = tmp_path / "report.json"
    code = audit.main(["--rows", str(path), "--json-out", str(output)])
    assert code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["audit_ok"] is True
    assert json.loads(capsys.readouterr().out)["violation_count"] == 0


def test_cli_returns_two_on_violations(tmp_path):
    path = _runner_table(tmp_path, [_runner_row(exhaustive="TRUE")])
    assert audit.main(["--rows", str(path)]) == 2


def test_runner_not_applicable_copy_status_is_accepted(tmp_path):
    # The runner emits NOT_APPLICABLE for rows whose ligand is not a copy set.
    path = _runner_table(tmp_path, [_runner_row(copy_status="NOT_APPLICABLE")])
    report = audit.audit_table(path)
    assert "UNKNOWN_COPY_STATUS" not in _codes(report)


def test_synthetic_target_may_use_non_prefixed_fixture_name(tmp_path):
    # Synthetic verification rows are not real CASF files and need not follow
    # the <target>_<candidate> naming convention.
    path = _runner_table(
        tmp_path, [_runner_row(target="synthetic", file="synthetic-runner")]
    )
    report = audit.audit_table(path)
    assert "TARGET_FILE_MISMATCH" not in _codes(report)
