"""Unit tests for the independent R7 evidence validator (synthetic bundles)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import r7_correspondence_contract as correspondence
from betelgeuze_engine_v2.docking import r7_selection_rules as rules
from tools.r7 import validate_r7_evidence as validator


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_manifest(path: Path, entries, header="sha256\tfiles") -> Path:
    lines = [header]
    for relative in entries:
        candidate = path.parent / relative
        digest = (
            _sha(candidate)
            if candidate.is_file() and not candidate.is_symlink()
            else "0" * 64
        )
        lines.append(f"{digest}\t{relative}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Manifest parsing
# ---------------------------------------------------------------------------


def test_valid_manifest_verifies(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    (tmp_path / "sub" / "b.tsv").write_text("beta", encoding="utf-8")
    manifest = _write_manifest(tmp_path / "FILE-SHA.tsv", ["a.txt", "sub/b.tsv"])
    report = validator.verify_manifest(manifest, root=tmp_path)
    assert report["ok"] is True
    assert report["checked"] == 2
    assert report["ok_count"] == 2
    assert report["status"] == "PASS"
    assert report["manifest"]["rows"] == 2


def test_missing_file_is_a_failure(tmp_path):
    manifest = _write_manifest(tmp_path / "FILE-SHA.tsv", ["gone.txt"])
    report = validator.verify_manifest(manifest, root=tmp_path)
    assert report["ok"] is False
    assert report["failures"][0]["status"] == "MISSING"
    assert report["status_counts"] == {"MISSING": 1}


def test_tampered_file_is_a_hash_mismatch(tmp_path):
    target = tmp_path / "a.txt"
    target.write_text("alpha", encoding="utf-8")
    manifest = _write_manifest(tmp_path / "FILE-SHA.tsv", ["a.txt"])
    target.write_text("tampered", encoding="utf-8")
    report = validator.verify_manifest(manifest, root=tmp_path)
    failure = report["failures"][0]
    assert failure["status"] == "HASH_MISMATCH"
    assert failure["expected_sha256"] != failure["actual_sha256"]


def test_symlink_and_directory_entries_are_rejected(tmp_path):
    real = tmp_path / "real.txt"
    real.write_text("x", encoding="utf-8")
    (tmp_path / "link.txt").symlink_to(real)
    (tmp_path / "dir").mkdir()
    manifest = _write_manifest(tmp_path / "FILE-SHA.tsv", ["link.txt", "dir"])
    report = validator.verify_manifest(manifest, root=tmp_path)
    statuses = {failure["path"]: failure["status"] for failure in report["failures"]}
    assert statuses["link.txt"] == "SYMLINK"
    assert statuses["dir"] == "NOT_REGULAR"


@pytest.mark.parametrize(
    "raw_path",
    ["../escape.txt", "/etc/passwd", "a\\b.txt", "./a.txt", "a//b.txt", ""],
)
def test_unsafe_manifest_paths_are_rejected(tmp_path, raw_path):
    manifest = tmp_path / "FILE-SHA.tsv"
    manifest.write_text(f"{'0' * 64}\t{raw_path}\n", encoding="utf-8")
    with pytest.raises(validator.EvidenceValidationError):
        validator.parse_manifest(manifest)


@pytest.mark.parametrize(
    "line",
    [
        f"{'A' * 64}\ta.txt",  # uppercase digest
        "abc\ta.txt",  # short digest
        f"{'0' * 64}\ta.txt\textra",
        "",
        f"{'0' * 64}\ta.txt\n{'0' * 64}\ta.txt",
    ],
)
def test_malformed_manifest_lines_are_rejected(tmp_path, line):
    manifest = tmp_path / "FILE-SHA.tsv"
    manifest.write_text(f"sha256\tfiles\n{line}\n", encoding="utf-8")
    with pytest.raises(validator.EvidenceValidationError):
        validator.parse_manifest(manifest)


def test_wrong_header_and_empty_manifest_are_rejected(tmp_path):
    manifest = tmp_path / "FILE-SHA.tsv"
    manifest.write_text("sha256\tpaths\n" + "0" * 64 + "\ta.txt\n", encoding="utf-8")
    with pytest.raises(validator.EvidenceValidationError, match="header"):
        validator.parse_manifest(manifest)
    manifest.write_text("sha256\tfiles\n", encoding="utf-8")
    with pytest.raises(validator.EvidenceValidationError, match="no file entries"):
        validator.parse_manifest(manifest)
    manifest.write_text("", encoding="utf-8")
    with pytest.raises(validator.EvidenceValidationError, match="empty"):
        validator.parse_manifest(manifest)


def test_duplicate_digests_are_reported_not_hidden(tmp_path):
    (tmp_path / "a.txt").write_text("same", encoding="utf-8")
    (tmp_path / "b.txt").write_text("same", encoding="utf-8")
    manifest = _write_manifest(tmp_path / "FILE-SHA.tsv", ["a.txt", "b.txt"])
    parsed = validator.parse_manifest(manifest)
    digest = _sha(tmp_path / "a.txt")
    assert parsed["duplicate_digests"] == {digest: ["a.txt", "b.txt"]}


def test_verify_rejects_non_directory_root(tmp_path):
    manifest = _write_manifest(tmp_path / "FILE-SHA.tsv", ["a.txt"])
    with pytest.raises(validator.EvidenceValidationError, match="root is not a directory"):
        validator.verify_manifest(manifest, root=tmp_path / "missing")


# ---------------------------------------------------------------------------
# Reproducibility
# ---------------------------------------------------------------------------


def _valid_row() -> dict[str, str]:
    row = {
        "file": "ligand_a.sdf",
        "target": "1abc",
        "role": "numbered_candidate",
        "status": "PASS",
        "metric_contract": rules.CORRESPONDENCE_CONTRACT,
        "correspondence_status": correspondence.UNIQUE_MAPPING,
        "visited": "1",
        "total": "1",
        "exhaustive": "true",
        "best": "0.0",
        "second": "",
        "gap": "",
        "docking_rmsd_to_reference": "0.2",
        "mapping_sha256": "0" * 64,
        "ligand_status": "MATCHED_UNIQUE",
    }
    row.update(
        correspondence.make_frame_evidence(
            kind=correspondence.FRAME_KIND_SYNTHETIC_FIXTURE,
            source=correspondence.FRAME_SOURCE_SYNTHETIC_FIXTURE,
            fixture_id="fixture-1",
        )
    )
    return row


def _write_rows_tsv(path: Path, rows) -> Path:
    columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    lines = ["\t".join(columns)]
    for row in rows:
        cells = []
        for column in columns:
            value = row.get(column, "")
            if isinstance(value, (list, tuple)):
                value = ";".join(value)
            cells.append(str(value))
        lines.append("\t".join(cells))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _make_bundle(tmp_path: Path) -> Path:
    directory = tmp_path / "evidence"
    directory.mkdir()
    rows = [_valid_row()]
    rows_path = _write_rows_tsv(directory / "rows.tsv", rows)
    outcomes, summary = rules.evaluate_rows(rows)
    stored_summary = summary.as_dict()
    stored_summary["source"] = {
        "rows": "rows.tsv",
        "rows_sha256": _sha(rows_path),
        "rows_count": len(rows),
    }
    (directory / "summary.json").write_text(
        json.dumps(stored_summary, indent=2, sort_keys=True), encoding="utf-8"
    )
    eligibility = []
    for outcome in outcomes:
        entry = outcome.as_dict()
        entry["flags"] = ";".join(entry["flags"])
        eligibility.append(entry)
    _write_rows_tsv(directory / "eligibility.rows.tsv", eligibility)
    return directory


def test_reproducibility_matches_for_untampered_bundle(tmp_path):
    directory = _make_bundle(tmp_path)
    report = validator.reproduce_evidence(directory)
    assert report["status"] == "MATCH"
    assert report["checks"]["summary"]["status"] == "MATCH"
    assert report["checks"]["eligibility_rows"]["status"] == "MATCH"
    assert report["checks"]["summary"]["source_sha_matches"] is True
    assert report["checks"]["summary"]["source_count_matches"] is True


def test_tampered_summary_field_is_reported(tmp_path):
    directory = _make_bundle(tmp_path)
    stored = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    stored["primary"] = int(stored.get("primary", 0)) + 1
    (directory / "summary.json").write_text(json.dumps(stored), encoding="utf-8")
    report = validator.reproduce_summary(directory)
    assert report["status"] == "MISMATCH"
    assert report["mismatch_count"] >= 1


def test_tampered_source_digest_is_reported(tmp_path):
    directory = _make_bundle(tmp_path)
    stored = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    stored["source"]["rows_sha256"] = "f" * 64
    (directory / "summary.json").write_text(json.dumps(stored), encoding="utf-8")
    report = validator.reproduce_summary(directory)
    assert report["status"] == "MISMATCH"
    assert report["source_sha_matches"] is False


def test_reproduction_uses_pins_only_for_real_population_tables():
    from betelgeuze_engine_v2.docking import r7_selection_rules as rules

    assert (
        validator._reproduction_pins([{"target": "1gpk"}, {"target": "2xb8"}])
        == rules.APPROVED_FRAME_PINS
    )
    assert validator._reproduction_pins([{"target": "synthetic"}]) is None
    assert validator._reproduction_pins([{"target": "1gpk"}, {"target": "9xyz"}]) is None
    assert validator._reproduction_pins([{"target": ""}]) is None


def test_tampered_eligibility_row_is_reported(tmp_path):
    directory = _make_bundle(tmp_path)
    path = directory / "eligibility.rows.tsv"
    lines = path.read_text(encoding="utf-8").splitlines()
    cells = lines[1].split("\t")
    cells[3] = "LEGACY_DIAGNOSTIC"
    lines[1] = "\t".join(cells)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report = validator.reproduce_eligibility_rows(directory)
    assert report["status"] == "MISMATCH"
    assert any(mismatch["field"] == "eligibility" for mismatch in report["mismatches"])


def test_missing_artifacts_are_absent_not_passing(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert validator.reproduce_summary(empty)["status"] == "ABSENT"
    assert validator.reproduce_eligibility_rows(empty)["status"] == "ABSENT"
    with pytest.raises(validator.EvidenceValidationError, match="no summary.json"):
        validator.reproduce_evidence(empty)


def test_missing_source_rows_is_an_error(tmp_path):
    directory = _make_bundle(tmp_path)
    stored = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    stored["source"]["rows"] = "does-not-exist.tsv"
    (directory / "summary.json").write_text(json.dumps(stored), encoding="utf-8")
    assert validator.reproduce_summary(directory)["status"] == "ERROR"


def test_malformed_summary_json_is_an_error(tmp_path):
    directory = tmp_path / "bad"
    directory.mkdir()
    (directory / "summary.json").write_text("{", encoding="utf-8")
    assert validator.reproduce_summary(directory)["status"] == "ERROR"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_pass_writes_json(tmp_path, capsys):
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    manifest = _write_manifest(tmp_path / "FILE-SHA.tsv", ["a.txt"])
    out = tmp_path / "report.json"
    assert validator.main(["--manifest", str(manifest), "--root", str(tmp_path), "--json-out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["audit_ok"] is True
    assert json.loads(capsys.readouterr().out)["contract"] == validator.VALIDATOR_CONTRACT


def test_cli_hash_failure_returns_two(tmp_path):
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    manifest = _write_manifest(tmp_path / "FILE-SHA.tsv", ["a.txt"])
    (tmp_path / "a.txt").write_text("b", encoding="utf-8")
    assert validator.main(["--manifest", str(manifest), "--root", str(tmp_path)]) == 2


def test_cli_reproduce_match_and_mismatch(tmp_path):
    directory = _make_bundle(tmp_path)
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    manifest = _write_manifest(tmp_path / "FILE-SHA.tsv", ["a.txt"])
    assert (
        validator.main(
            [
                "--manifest",
                str(manifest),
                "--root",
                str(tmp_path),
                "--reproduce-dir",
                str(directory),
            ]
        )
        == 0
    )
    stored = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    stored["source"]["rows_sha256"] = "f" * 64
    (directory / "summary.json").write_text(json.dumps(stored), encoding="utf-8")
    assert (
        validator.main(
            [
                "--manifest",
                str(manifest),
                "--root",
                str(tmp_path),
                "--reproduce-dir",
                str(directory),
            ]
        )
        == 2
    )


# ---------------------------------------------------------------------------
# Legacy '# path<TAB>sha256<TAB>bytes' manifests (pre-R7-1B5 evidence)
# ---------------------------------------------------------------------------


def _write_legacy_manifest(path: Path, rows) -> Path:
    lines = ["# path\tsha256\tbytes"]
    for relative, digest, size in rows:
        lines.append(f"{relative}\t{digest}\t{size}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_legacy_manifest_verifies_with_size_check(tmp_path):
    target = tmp_path / "a.txt"
    target.write_text("alpha", encoding="utf-8")
    manifest = _write_legacy_manifest(
        tmp_path / "FILE-SHA.tsv", [("a.txt", _sha(target), target.stat().st_size)]
    )
    parsed = validator.parse_manifest(manifest)
    assert parsed["header"] == "# path\tsha256\tbytes"
    assert parsed["entries"][0]["size_bytes"] == 5
    report = validator.verify_manifest(manifest, root=tmp_path)
    assert report["ok"] is True
    assert report["checked"] == 1


def test_legacy_manifest_size_mismatch_is_reported(tmp_path):
    target = tmp_path / "a.txt"
    target.write_text("alpha", encoding="utf-8")
    manifest = _write_legacy_manifest(
        tmp_path / "FILE-SHA.tsv",
        [("a.txt", _sha(target), target.stat().st_size + 1)],
    )
    report = validator.verify_manifest(manifest, root=tmp_path)
    assert report["ok"] is False
    assert report["failures"][0]["status"] == "SIZE_MISMATCH"
    assert report["failures"][0]["expected_size_bytes"] == 6
    assert report["failures"][0]["actual_size_bytes"] == 5


@pytest.mark.parametrize("size", ["5x", "-1", "1.0", "", " 5"])
def test_legacy_manifest_rejects_malformed_size(tmp_path, size):
    target = tmp_path / "a.txt"
    target.write_text("alpha", encoding="utf-8")
    manifest = tmp_path / "FILE-SHA.tsv"
    manifest.write_text(
        "# path\tsha256\tbytes\n"
        f"a.txt\t{_sha(target)}\t{size}\n",
        encoding="utf-8",
    )
    with pytest.raises(validator.EvidenceValidationError):
        validator.parse_manifest(manifest)


def test_legacy_manifest_requires_three_fields(tmp_path):
    manifest = tmp_path / "FILE-SHA.tsv"
    manifest.write_text(
        "# path\tsha256\tbytes\na.txt\t" + "a" * 64 + "\n", encoding="utf-8"
    )
    with pytest.raises(validator.EvidenceValidationError, match="expected 3"):
        validator.parse_manifest(manifest)
