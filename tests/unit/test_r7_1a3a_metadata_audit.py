"""R7-1A-3A frozen-metadata audit tests (no pickle access)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.r7.audit_frozen_metadata import audit, main

MANIFEST_HEADER = "# target\tfile\tsha256\tbytes\theader8\tsha_group\tduplicate_of\trole\n"


def _element(atoms: int, heavy: int, bonds: int, has_h: bool, elements: dict) -> dict:
    return {
        "atoms": atoms,
        "heavy_atoms": heavy,
        "bonds": bonds,
        "has_hydrogens": has_h,
        "elements": elements,
        "conformers": 1,
        "all_conformers_3d": True,
        "coords_finite": True,
        "coords_shape_ok": True,
    }


def _meta(mol0: dict, mol1: dict) -> str:
    return json.dumps({"shape": "mol_pair", "elements": [mol0, mol1]})


def _manifest(tmp_path, rows: list[tuple[str, str, str]]) -> Path:
    lines = [MANIFEST_HEADER]
    for target, name, role in rows:
        lines.append(f"{target}\t{name}\t{'a' * 64}\t100\t8004953e\tg1\t-\t{role}\n")
    path = tmp_path / "manifest.tsv"
    path.write_text("".join(lines), encoding="utf-8")
    return path


def _rows_tsv(tmp_path, entries: list[tuple[str, str, dict]]) -> Path:
    header = "target\tfile\tsha256\theader8\tmetadata_json\tstatus\n"
    lines = [header]
    for target, name, meta in entries:
        lines.append(f"{target}\t{name}\t{'a' * 64}\t8004953e\t{_meta(**meta)}\tPASS\n")
    path = tmp_path / "rows.tsv"
    path.write_text("".join(lines), encoding="utf-8")
    return path


def test_aggregate_composition_and_connectivity(tmp_path):
    ligand = _element(25, 16, 26, True, {"C": 10, "Cl": 1, "H": 9, "N": 4, "S": 1})
    pocket_connected = _element(97, 97, 110, False, {"C": 64, "N": 16, "O": 17})
    pocket_fragmented = _element(100, 100, 90, False, {"C": 66, "N": 15, "O": 19})
    manifest = _manifest(
        tmp_path,
        [("3b27", "3b27_1", "numbered_candidate"), ("3b27", "3b27_2", "numbered_candidate")],
    )
    rows = _rows_tsv(
        tmp_path,
        [
            ("3b27", "3b27_1", {"mol0": ligand, "mol1": pocket_connected}),
            ("3b27", "3b27_2", {"mol0": ligand, "mol1": pocket_fragmented}),
        ],
    )
    summary, out = audit(manifest, rows)
    assert summary["rows"] == 2
    assert summary["aggregate"]["mol0_below_spanning_all"] == 0
    assert summary["aggregate"]["numbered_mol1_below"] == 1
    assert summary["aggregate"]["numbered_mol1_below_pct"] == 50.0
    assert summary["aggregate"]["mol0_has_h"] == 2
    assert summary["aggregate"]["mol1_has_h"] == 0
    assert summary["targets"]["3b27"]["mol0_invariant"] is True
    assert summary["targets"]["3b27"]["mol1_unique_signatures"] == 2
    assert summary["aggregate"]["all_elements"] == ["C", "Cl", "H", "N", "O", "S"]
    assert out[1]["mol1"]["fragment_lower_bound"] == 10
    assert out[0]["mol1"]["below_spanning_bound"] is False


def test_missing_execution_row_is_rejected(tmp_path):
    manifest = _manifest(tmp_path, [("3b27", "3b27_1", "numbered_candidate")])
    rows = _rows_tsv(tmp_path, [])
    with pytest.raises(ValueError, match="without execution metadata"):
        audit(manifest, rows)


def test_non_pair_shape_is_rejected(tmp_path):
    manifest = _manifest(tmp_path, [("3b27", "3b27_1", "numbered_candidate")])
    rows = _rows_tsv(tmp_path, [])
    header = rows.read_text().splitlines()[0]
    body = json.dumps({"shape": "mol", "elements": [{"atoms": 1}]})
    rows.write_text(f"{header}\n3b27\t3b27_1\t{'a' * 64}\t8004953e\t{body}\tPASS\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected metadata shape"):
        audit(manifest, rows)


def test_cli_writes_evidence_files(tmp_path):
    ligand = _element(25, 16, 26, True, {"C": 10, "H": 9, "N": 4, "O": 1})
    pocket = _element(90, 90, 80, False, {"C": 60, "N": 14, "O": 16})
    manifest = _manifest(tmp_path, [("1gpk", "1gpk_1", "numbered_candidate")])
    rows = _rows_tsv(tmp_path, [("1gpk", "1gpk_1", {"mol0": ligand, "mol1": pocket})])
    code = main(["--manifest", str(manifest), "--rows", str(rows), "--out-dir", str(tmp_path / "out")])
    assert code == 0
    summary = json.loads((tmp_path / "out" / "role-audit-summary.json").read_text())
    assert summary["contract"] == "r7-1a3a-metadata-audit/1.0.0"
    assert summary["targets"]["1gpk"]["mol1_below_spanning_numbered"] == 1
