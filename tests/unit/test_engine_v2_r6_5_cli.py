"""R6-5 CLI tests: opt-in defaults, joint report, geometry refusal."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.joint_hydrogen_cli import CLI_CONTRACT, main


def _spec(tmp_path: Path, **overrides) -> Path:
    ligand = {
        "atomic_numbers": [6, 1],
        "bonds": [[0, 1]],
        "poses": [
            {
                "pose_id": "pose-1",
                "coordinates": [[0.0, 0.0, 0.0], [1.40, 0.0, 0.0]],
                "score": -7.25,
            }
        ],
    }
    ligand.update(overrides.get("ligand", {}))
    spec = {
        "ligand": ligand,
        "receptor": {
            "coordinates": [
                [2.60, 0.90, 0.0],
                [1.51, 0.90, 0.0],
                [9.0, 9.0, 0.0],
                [10.09, 9.0, 0.0],
            ],
            "atomic_numbers": [6, 1, 6, 1],
            "bonds": [[0, 1], [2, 3]],
            "contact_atom_indices": [0, 1, 2, 3],
        },
    }
    spec.update(overrides.get("spec", {}))
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def _run(tmp_path: Path, *extra: str) -> tuple[int, dict]:
    out = tmp_path / "report.json"
    stream = io.StringIO()
    code = main(["--input", str(_spec(tmp_path)), "--out", str(out), *extra], stdout=stream)
    payload = json.loads(out.read_text(encoding="utf-8")) if out.exists() else json.loads(
        stream.getvalue()
    )
    return code, payload


def test_defaults_keep_the_legacy_disabled_path(tmp_path: Path) -> None:
    code, payload = _run(tmp_path)

    assert code == 0
    assert payload["contract"] == CLI_CONTRACT
    assert payload["policy"] == "disabled"
    assert payload["hydrogen_geometry_policy"] == "legacy"
    assert payload["production_default"] is True
    candidate = payload["candidates"][0]
    assert candidate["original"]["score"] == -7.25
    assert candidate["original"]["coordinates_sha256"].startswith("sha256:")
    assert candidate["relaxed"] is None
    assert candidate["successor"] is None
    assert payload["summary"]["successor_count"] == 0


def test_joint_policy_reports_every_section_and_a_not_scored_successor(tmp_path: Path) -> None:
    code, payload = _run(tmp_path, "--policy", "joint_hydrogen")

    assert code == 0
    assert payload["policy"] == "joint_hydrogen"
    assert payload["production_default"] is False
    candidate = payload["candidates"][0]
    assert candidate["pocket_hydrogens"]["selected_count"] == 1
    assert candidate["relaxed"] is not None
    assert candidate["relaxed"]["maximum_ligand_displacement_angstrom"] > 0.0
    assert candidate["geometry_guard"]["passed"] is True
    successor = candidate["successor"]
    assert successor["score_status"] == "NOT_SCORED"
    assert successor["inherited_score"] is False
    receipt_digest = successor["context_identity"]["stage_receipt_sha256"]
    assert receipt_digest.startswith("sha256:")
    assert len(receipt_digest) == 71 and all(
        character in "0123456789abcdef" for character in receipt_digest[7:]
    )
    assert candidate["provenance"]["input_file_sha256"].startswith("sha256:")
    assert payload["summary"]["successor_count"] == 1


def test_reject_invalid_geometry_refuses_before_relaxation(tmp_path: Path) -> None:
    # Two hydrogens on the same carbon end up 0.19 A apart.
    spec = _spec(
        tmp_path,
        ligand={
            "atomic_numbers": [6, 1, 1],
            "bonds": [[0, 1], [0, 2]],
            "poses": [
                {
                    "pose_id": "broken",
                    "coordinates": [[0.0, 0.0, 0.0], [1.09, 0.0, 0.0], [0.90, 0.0, 0.0]],
                    "score": None,
                }
            ],
        },
    )
    out = tmp_path / "report.json"
    code = main(
        [
            "--input",
            str(spec),
            "--hydrogen-geometry-policy",
            "reject_invalid",
            "--policy",
            "joint_hydrogen",
            "--out",
            str(out),
        ],
        stdout=io.StringIO(),
    )

    assert code == 2
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert "hydrogens" in payload["error"]


def test_unknown_policy_is_a_usage_error(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--input", str(_spec(tmp_path)), "--policy", "bogus"], stdout=io.StringIO())
    assert excinfo.value.code == 2
