"""Wave 9 MAIN tests for the SF-1A -> SF-1B field-coverage audit."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = REPO_ROOT / "tools" / "r7" / "audit_sf1a_sf1b_field_coverage.py"


def _load_tool() -> Any:
    spec = importlib.util.spec_from_file_location("audit_sf1a_sf1b", TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = _load_tool()


def _record_payload(cls: Any) -> dict[str, Any]:
    return {field.name: "x" for field in dataclasses.fields(cls) if field.name != "molecule"}


def _write_output(
    tmp_path: Path,
    *,
    ligand_molecule_block: bool = False,
    receptor_complete: bool = False,
    receptor_molecule_block: bool = False,
) -> Path:
    out = tmp_path / "sf1a-out"
    candidates = out / "candidate_arrays"
    candidates.mkdir(parents=True, exist_ok=True)
    candidate = {
        "contract": "r7-1gpk-preparation-runner/1.0.0",
        "kind": "candidate-coordinate-evidence",
        "candidate_id": "1gpk_159",
        "prepared_record": _record_payload(prep.PreparedLigandRecord),
    }
    if ligand_molecule_block:
        candidate["molecule_mol_block"] = "MOLBLOCK"
    (candidates / "1gpk_159.json").write_text(json.dumps(candidate), encoding="utf-8")

    receptor: dict[str, Any] = {
        "contract": "r7-1gpk-preparation-runner/1.0.0",
        "kind": "receptor-reference-coordinate-evidence",
        "receptor_system_sha256": "0" * 64,
    }
    if receptor_complete:
        receptor.update(_record_payload(prep.ReceptorRecord))
        receptor.update(_record_payload(prep.ReferenceLigandRecord))
    if receptor_molecule_block:
        receptor["molecule_mol_block"] = "RECEPTOR_BLOCK"
    (out / "receptor_reference.json").write_text(json.dumps(receptor), encoding="utf-8")

    (out / "result.json").write_text(
        json.dumps(
            {
                "contract": "r7-1gpk-preparation-runner/1.0.0",
                "kind": "preparation-run-result",
                "result": {"status": "COMPLETED"},
            }
        ),
        encoding="utf-8",
    )
    return out


def test_audit_reports_missing_molecule_serialization(tmp_path: Path) -> None:
    report = tool.audit_sf1a_output(_write_output(tmp_path))
    assert report["sf1b_consumable_without_casf"] is False
    candidate = report["candidate_artifacts"][0]
    assert candidate["prepared_record_missing_fields"] == ["molecule"]
    assert candidate["molecule_serialization_keys_present"] == []
    assert candidate["molecule_reconstructable_without_casf"] is False
    joined = "\n".join(report["gaps"])
    assert "ligand molecule/topology serialization is absent" in joined
    assert "receptor molecule/topology serialization is absent" in joined


def test_audit_reports_receptor_and_reference_field_gaps(tmp_path: Path) -> None:
    report = tool.audit_sf1a_output(_write_output(tmp_path))
    missing_receptor = set(report["receptor_missing_fields"])
    assert {"molecule", "receptor_topology_sha256", "pocket_universe"} <= missing_receptor
    assert "frame_complex_sha256" in report["reference_ligand_missing_fields"]
    assert "frame_freeze_sha256" in report["reference_ligand_missing_fields"]
    assert "sf1b_required_receptor_fields" in report


def test_audit_passes_when_molecule_and_records_are_complete(tmp_path: Path) -> None:
    out = _write_output(
        tmp_path, ligand_molecule_block=True, receptor_complete=True, receptor_molecule_block=True
    )
    report = tool.audit_sf1a_output(out)
    assert report["sf1b_consumable_without_casf"] is True
    assert report["gaps"] == []


def test_audit_detects_incomplete_candidate_record(tmp_path: Path) -> None:
    out = _write_output(tmp_path)
    path = out / "candidate_arrays" / "1gpk_159.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["prepared_record"].pop("topology_sha256")
    path.write_text(json.dumps(payload), encoding="utf-8")
    report = tool.audit_sf1a_output(out)
    assert report["sf1b_consumable_without_casf"] is False
    assert report["candidate_artifacts"][0]["prepared_record_missing_fields"] == [
        "molecule",
        "topology_sha256",
    ]
    assert any("prepared_record lacks: topology_sha256" in gap for gap in report["gaps"])


def test_cli_exit_codes_and_json_output(tmp_path: Path) -> None:
    out = _write_output(tmp_path)
    report_path = tmp_path / "report.json"
    assert tool.main(["--output-dir", str(out), "--json-out", str(report_path)]) == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["contract"] == tool.CONTRACT
    complete = _write_output(
        tmp_path, ligand_molecule_block=True, receptor_complete=True, receptor_molecule_block=True
    )
    complete_out = tmp_path / "sf1a-out-complete"
    import shutil

    shutil.copytree(complete, complete_out)
    assert tool.main(["--output-dir", str(complete_out)]) == 0


def test_missing_result_file_is_reported(tmp_path: Path) -> None:
    out = _write_output(tmp_path)
    (out / "result.json").unlink()
    report = tool.audit_sf1a_output(out)
    assert "result.json missing" in report["gaps"]
    assert report["result_present"] is False
