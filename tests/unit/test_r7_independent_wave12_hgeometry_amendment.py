"""Tests for the Wave 12 H-geometry evidence-missing amendment audit.

The tests read the preserved Wave 11 evidence in read-only mode (or copies in
tmp_path) and exercise the independent post-hoc recalculation.  No CASF input
is loaded and no scorer is called.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
ORIGINAL_RUN = REPO_ROOT / "r7-evidence" / "r7-sf1a-1gpk-001" / "sf1a-run"
WAVE11_DIR = REPO_ROOT / "r7-evidence" / "independent-review" / "wave11-sf1a"


def _load_amendment_tool() -> Any:
    path = REPO_ROOT / "tools" / "r7" / "audit_w11_hgeometry_amendment.py"
    spec = importlib.util.spec_from_file_location("w12_hgeometry_amendment", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


amendment = _load_amendment_tool()

requires_original = pytest.mark.skipif(
    not ORIGINAL_RUN.is_dir() or not WAVE11_DIR.is_dir(),
    reason="preserved Wave 11 evidence is not present",
)


@requires_original
def test_amendment_preserves_original_fail_and_records_recalculation() -> None:
    report = amendment.run_amendment(ORIGINAL_RUN, WAVE11_DIR)
    assert report["status"] == "PASS", report["failures"]
    assert report["exit_code"] == 0
    original = report["original_run"]
    assert original["manifest_unchanged"] is True
    assert original["manifest_sha256"] == amendment.ORIGINAL_MANIFEST_SHA256
    assert original["files_verified"] == original["files_total"] == 28
    assert original["h_geometry_evidence_absent"] is True
    for candidate_id in amendment.EXPECTED_CANDIDATES:
        locations = original["h_geometry_evidence_locations"][candidate_id]
        assert set(locations) == {
            "ligand_record",
            "ligand_source_record",
            "result_candidate_row",
            "candidate_arrays",
            "progress_candidate_row",
        }
        assert not any(locations.values())

    wave11 = report["wave11_audit"]
    assert wave11["status"] == "FAIL"
    assert wave11["exit_code"] == 3
    assert wave11["failure_codes"] == ["HYDROGEN_GEOMETRY_EVIDENCE_MISSING"] * 4
    assert wave11["warning_codes"] == ["SF1BC_NO_EXPLICIT_COUNTERS"]
    assert wave11["files_verified"] == wave11["files_total"] == 7

    candidates = report["post_hoc_recalculation"]["candidates"]
    assert sorted(candidates) == sorted(amendment.EXPECTED_CANDIDATES)
    for metrics in candidates.values():
        assert metrics["hydrogen_count"] == 19
        assert metrics["heavy_atom_count"] == 18
        assert metrics["violation_count"] == 0
        assert metrics["violations"] == []
        assert metrics["accepted"] is True
        assert 0.02 < metrics["maximum_bond_length_deviation_angstrom"] < 0.021
        assert 1.5 < metrics["minimum_hydrogen_contact_angstrom"] < 1.7
    policy = report["policy"]
    assert policy["sf1a_rerun"] is False
    assert policy["retroactive_pass"] is False
    assert policy["original_evidence_modified"] is False
    assert policy["original_receipt_changed"] is False
    assert policy["wave11_fail_preserved"] is True
    assert policy["amendment_separate_from_original"] is True


@requires_original
def test_amendment_detects_modified_wave11_bundle(tmp_path: Path) -> None:
    copied = tmp_path / "wave11-sf1a"
    shutil.copytree(WAVE11_DIR, copied)
    audit_path = copied / "audit.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    audit["status"] = "PASS"
    audit["exit_code"] = 0
    audit["failures"] = []
    audit_path.write_text(json.dumps(audit), encoding="utf-8")
    (copied / "amendment-inside-original.json").write_text("{}", encoding="utf-8")

    verified = amendment.verify_wave11_audit(copied)
    codes = {failure["code"] for failure in verified["failures"]}
    assert "WAVE11_FILE_CHANGED" in codes
    assert "WAVE11_FILE_SET_CHANGED" in codes
    assert "WAVE11_FAIL_NOT_PRESERVED" in codes
    assert "WAVE11_FAILURES_CHANGED" in codes
    assert "WAVE11_FAILURE_CANDIDATE_MISSING" in codes


@requires_original
def test_amendment_detects_modified_original_run(tmp_path: Path) -> None:
    copied = tmp_path / "sf1a-run"
    shutil.copytree(ORIGINAL_RUN, copied)
    coordinates_path = copied / "receptor" / "coordinates.npy"
    coordinates = np.load(coordinates_path)
    coordinates[0, 0] = np.nextafter(coordinates[0, 0], np.inf)
    np.save(coordinates_path, coordinates)

    verified = amendment.verify_original_run(copied)
    codes = {failure["code"] for failure in verified["failures"]}
    assert "ORIGINAL_FILE_CHANGED" in codes
    assert verified["files_verified"] == 27
    assert verified["h_geometry_evidence_absent"] is True


def test_h_geometry_recompute_flags_bond_deviation() -> None:
    topology = {
        "atoms": [
            {"index": 0, "atomic_number": 8, "hydrogen_parent_index": None},
            {"index": 1, "atomic_number": 1, "hydrogen_parent_index": 0},
        ],
        "bonds": [{"begin": 0, "end": 1, "order": "SINGLE"}],
    }
    bad_coordinates = np.array([[0.0, 0.0, 0.0], [2.0, 0.0, 0.0]], dtype=np.float64)
    bad = amendment._recompute_h_geometry(topology, bad_coordinates)
    assert bad["accepted"] is False
    assert bad["violation_count"] == 1
    assert bad["maximum_bond_length_deviation_angstrom"] == pytest.approx(1.04)

    good_coordinates = np.array([[0.0, 0.0, 0.0], [0.96, 0.0, 0.0]], dtype=np.float64)
    good = amendment._recompute_h_geometry(topology, good_coordinates)
    assert good["accepted"] is True
    assert good["violation_count"] == 0
    assert good["maximum_bond_length_deviation_angstrom"] == pytest.approx(0.0)
