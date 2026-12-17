"""Wave 9 MAIN tests for the SF-1A approval-pin builder."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = REPO_ROOT / "tools" / "r7" / "freeze_sf1a_wave9_pins.py"


def _load() -> object:
    spec = importlib.util.spec_from_file_location("freeze_sf1a_wave9_pins", TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = _load()


def _make_repo(root: Path) -> Path:
    rels = (
        list(tool.SOURCE_FILES.values())
        + list(tool.POLICY_FILES.values())
        + list(tool.INPUT_FILES.values())
    )
    for rel in rels:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"content of {rel}\n", encoding="utf-8")
    artifact = root / tool.REFERENCE_ARTIFACT
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text("{}\n", encoding="utf-8")
    return root


def test_pins_complete_and_identity_split(tmp_path: Path) -> None:
    pins = tool.build_pins(_make_repo(tmp_path))
    assert pins["complete"] is True
    assert pins["missing_files"] == []
    for key in (
        list(tool.SOURCE_FILES) + list(tool.POLICY_FILES) + list(tool.INPUT_FILES)
    ):
        assert len(pins[key]) == 64
    identity = pins["reference_identity"]
    assert identity["rev7_reference_mapping_sha256"].startswith("5ccb0142")
    assert (
        identity["reference_mapping_artifact_sha256"]
        == "e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e"
    )
    assert identity["reference_coordinates_sha256"] == "TBD_DEFERRED_TO_PREPARATION"
    assert set(pins["frozen_candidate_filenames"]) == {
        "1gpk_159",
        "1gpk_182",
        "1gpk_194",
        "1gpk_231",
    }
    assert all(
        entry["filename"] == entry["candidate_id"]
        for entry in pins["frozen_candidate_filenames"].values()
    )


def test_pins_report_missing_files(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    (root / "tools/r7/run_sf1a_preparation.py").unlink()
    pins = tool.build_pins(root)
    assert pins["complete"] is False
    assert "tools/r7/run_sf1a_preparation.py" in pins["missing_files"]


def test_cli_writes_json(tmp_path: Path) -> None:
    root = _make_repo(tmp_path / "repo")
    out = tmp_path / "pins.json"
    assert tool.main(["--repo-root", str(root), "--json-out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["contract"] == tool.CONTRACT
    assert data["status"] == "PENDING_APPROVAL / HOLD"
