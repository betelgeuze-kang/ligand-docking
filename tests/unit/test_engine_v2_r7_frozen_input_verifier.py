"""R7-1A frozen input verifier: manifest identity and refusal behaviour."""

from __future__ import annotations

from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.frozen_input_verifier import (
    EXPECTED_TARGETS,
    FROZEN_MANIFEST_SHA256,
    FrozenInputError,
    load_frozen_manifest,
    verify_frozen_inputs,
)

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv"


def test_frozen_manifest_identity() -> None:
    rows = load_frozen_manifest(MANIFEST)
    assert len(rows) == 370
    assert sum(1 for r in rows if r.role == "numbered_candidate") == 360
    assert sum(1 for r in rows if r.role == "ligand_alias") == 10
    assert {
        target: (
            sum(1 for r in rows if r.target == target and r.role == "numbered_candidate"),
            len(
                {
                    r.sha256
                    for r in rows
                    if r.target == target and r.role == "numbered_candidate"
                }
            ),
        )
        for target in EXPECTED_TARGETS
    } == EXPECTED_TARGETS


def test_frozen_manifest_groups_are_recomputed() -> None:
    rows = load_frozen_manifest(MANIFEST)
    groups: dict[str, list[str]] = {}
    for row in rows:
        groups.setdefault(row.sha256, []).append(row.file_name)
    duplicates = {sha: names for sha, names in groups.items() if len(names) > 1}
    assert len(duplicates) == 7
    paired = [sorted(names) for names in duplicates.values()]
    assert ["3uo4_822", "3uo4_950"] in paired
    assert ["3uo4_737", "3uo4_831"] in paired
    assert all(len(names) == 2 for names in duplicates.values())


def test_manifest_sha_is_pinned(tmp_path: Path) -> None:
    fake = tmp_path / "manifest.tsv"
    lines = MANIFEST.read_text().splitlines()
    parts = lines[0].split("\t")
    parts[2] = "0" * 64
    lines[0] = "\t".join(parts)
    fake.write_text("\n".join(lines) + "\n")
    assert FROZEN_MANIFEST_SHA256 != "0" * 64
    with pytest.raises(FrozenInputError, match="changed after the freeze"):
        load_frozen_manifest(fake)


def test_verify_reports_missing_bytes(tmp_path: Path) -> None:
    report = verify_frozen_inputs(tmp_path, MANIFEST)
    assert report["rows"] == 370
    missing = [m for m in report["mismatches"] if m["reason"] == "missing"]
    assert len(missing) == 370
    assert {m["file"] for m in report["mismatches"]} >= {"<groups>"}
    assert report["denominators"] == EXPECTED_TARGETS


def test_verify_report_is_json_serialisable(tmp_path: Path) -> None:
    import json

    report = verify_frozen_inputs(tmp_path, MANIFEST)
    json.dumps(report)
