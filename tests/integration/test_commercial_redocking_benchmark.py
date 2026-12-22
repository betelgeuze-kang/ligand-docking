"""Integration tests for the redocking benchmark harness and CLI."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from betelgeuze_app.cli import main as cli_main
from betelgeuze_app.contracts import FacadeError
from betelgeuze_app.redocking_benchmark import run_redocking_benchmark
from betelgeuze_engine_v2.io import parse_pdb

REPO_ROOT = Path(__file__).resolve().parents[2]
RECEPTOR_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"


def _pdb_atom(
    record: str,
    serial: int,
    name: str,
    resname: str,
    chain: str,
    resseq: int,
    xyz: tuple[float, float, float],
    element: str,
    altloc: str = " ",
) -> str:
    name_field = f" {name:<3}" if len(name) < 4 else name[:4]
    elem = f"{element:>2}" if element else "  "
    x, y, z = xyz
    return (
        f"{record:<6}{serial:>5} {name_field}{altloc}{resname:>3} "
        f"{chain}{resseq:>4}    {x:8.3f}{y:8.3f}{z:8.3f}"
        f"{1.0:6.2f}{0.0:6.2f}          {elem}  "
    )


def _receptor_lines() -> list[str]:
    lines = [
        line.ljust(80)
        for line in RECEPTOR_FIXTURE.read_text(encoding="utf-8").splitlines()
        if line.startswith("ATOM")
    ]
    assert len(lines) == 16
    # Deliberate real-PDB quirks: duplicate serial, missing element, altloc A/B.
    lines[2] = lines[2][:6] + f"{2:>5}" + lines[2][11:]
    lines[3] = lines[3][:76] + "  " + lines[3][78:]
    lines[1] = lines[1][:16] + "A" + lines[1][17:]
    altloc_b = _pdb_atom(
        "ATOM", 17, "CA", "ALA", "A", 1, (-2.708, 0.575, -0.738), "C", altloc="B"
    )
    return [*lines, altloc_b]


def _make_dataset(tmp_path: Path) -> Path:
    dataset = tmp_path / "dataset"
    ok_dir = dataset / "a_ok"
    fail_dir = dataset / "b_fail"
    ok_dir.mkdir(parents=True)
    fail_dir.mkdir(parents=True)
    cryst1 = "CRYST1  100.000  100.000  100.000  90.00  90.00 120.00 P 1           1"
    receptor = _receptor_lines()
    ligand = [
        # Heavy-atom ethanol-like ligand; O1 intentionally omits the element field.
        _pdb_atom("HETATM", 101, "C1", "ETA", "A", 901, (-0.9116, 0.2459, -0.1138), "C"),
        _pdb_atom("HETATM", 102, "C2", "ETA", "A", 901, (0.4401, -0.4092, -0.2655), "C"),
        _pdb_atom("HETATM", 103, "O1", "ETA", "A", 901, (1.3686, 0.5218, 0.2253), ""),
        _pdb_atom("HETATM", 950, "O", "HOH", "A", 1, (8.0, 8.0, 8.0), "O"),
        _pdb_atom("HETATM", 951, "NA", "NA", "A", 2, (9.0, 9.0, 9.0), "NA"),
        "CONECT  101  102",
        "CONECT  102  101  103",
        "CONECT  103  102",
    ]
    ok_complex = "\n".join([cryst1, *receptor, *ligand, "END"]) + "\n"
    (ok_dir / "a_ok_complex.pdb").write_text(ok_complex, encoding="utf-8")
    fail_complex = "\n".join(
        [
            cryst1,
            *receptor,
            _pdb_atom("HETATM", 950, "O", "HOH", "A", 1, (8.0, 8.0, 8.0), "O"),
            "END",
        ]
    ) + "\n"
    (fail_dir / "b_fail_complex.pdb").write_text(fail_complex, encoding="utf-8")
    return dataset


def _ligand_rows(path: Path) -> list[tuple[str, str, float, float, float]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(("ATOM", "HETATM")):
            rows.append(
                (
                    line[12:16].strip(),
                    line[76:78].strip(),
                    float(line[30:38]),
                    float(line[38:46]),
                    float(line[46:54]),
                )
            )
    return rows


def _heavy_rmsd_inplace(
    first: list[tuple[str, str, float, float, float]],
    second: list[tuple[str, str, float, float, float]],
) -> float:
    assert len(first) == len(second)
    squared = 0.0
    count = 0
    for a, b in zip(first, second):
        if a[1].upper() == "H" or b[1].upper() == "H":
            continue
        squared += sum((a[i] - b[i]) ** 2 for i in (2, 3, 4))
        count += 1
    return math.sqrt(squared / count)


def test_extraction_anti_leakage_and_crystal_rmsd(tmp_path: Path) -> None:
    dataset = _make_dataset(tmp_path)
    out_dir = tmp_path / "out"
    result = run_redocking_benchmark(
        dataset, out_dir, max_cases=1, top_k=1, seed=7, refine=False
    )
    assert result["claim_safe"] is False
    assert result["scientific_validity_green"] is False
    assert result["initial_rmsd_min_angstrom"] == 2.0
    assert "in-place" in result["metric_definition"]
    assert result["anti_leakage"]["initial_rmsd_min_angstrom"] == 2.0
    assert len(result["cases"]) == 1
    row = result["cases"][0]
    assert row["case_id"] == "a_ok"
    assert row["status"] == "ok", row["error"]
    assert row["ligand_resname"] == "ETA"
    assert row["ligand_atom_count"] == 3 and row["ligand_heavy_atom_count"] == 3
    assert row["ligand_bond_source"] == "pdb_conect"
    assert row["ligand_bond_count"] == 2

    case_dir = out_dir / "a_ok"
    for name in (
        "receptor.pdb",
        "crystal_ligand.pdb",
        "input_ligand.pdb",
        "pocket.json",
    ):
        assert (case_dir / name).is_file()
    assert (out_dir / "benchmark_summary.json").is_file()
    assert (out_dir / "benchmark_report.md").is_file()

    receptor_text = (case_dir / "receptor.pdb").read_text(encoding="utf-8")
    assert "CRYST1" not in receptor_text
    assert receptor_text.splitlines()[-2:] == ["TER", "END"]
    receptor = parse_pdb(receptor_text, source_id="receptor.pdb")
    assert receptor.atom_count == 16
    crystal_text = (case_dir / "crystal_ligand.pdb").read_text(encoding="utf-8")
    crystal = parse_pdb(
        crystal_text,
        source_id="crystal.pdb",
    )
    input_ligand = parse_pdb(
        (case_dir / "input_ligand.pdb").read_text(encoding="utf-8"),
        source_id="input.pdb",
    )
    assert crystal.atom_count == 3 and len(crystal.bonds) == 2
    assert input_ligand.atom_count == 3 and len(input_ligand.bonds) == 2
    assert [atom.element for atom in crystal.atoms] == ["C", "C", "O"]
    assert crystal.chains[0].chain_id == "L"
    assert sum(1 for line in crystal_text.splitlines() if line.startswith("CONECT")) == 3

    crystal_rows = _ligand_rows(case_dir / "crystal_ligand.pdb")
    input_rows = _ligand_rows(case_dir / "input_ligand.pdb")
    assert [item[0] for item in crystal_rows] == ["C1", "C2", "O1"]
    assert [item[0] for item in input_rows] == ["C1", "C2", "O1"]
    assert crystal_rows != input_rows
    initial_rmsd = _heavy_rmsd_inplace(crystal_rows, input_rows)
    assert initial_rmsd >= 2.0
    assert row["initial_rmsd_angstrom"] == pytest.approx(initial_rmsd, abs=1e-9)
    assert row["all_atoms_inside_pocket"] is True
    pocket_payload = json.loads((case_dir / "pocket.json").read_text(encoding="utf-8"))
    assert row["pocket"]["center"] == pocket_payload["center"]
    assert row["pocket"]["size"] == pocket_payload["size"]
    assert all(size >= 14.0 for size in row["pocket"]["size"])

    poses = json.loads((case_dir / "top_poses.json").read_text(encoding="utf-8"))
    pose_rows = [
        (
            atom["name"],
            atom["element"],
            *[float(v) for v in xyz],
        )
        for atom, xyz in zip(poses["ligand_atoms"], poses["poses"][0]["coordinates"])
    ]
    expected_crystal_rmsd = _heavy_rmsd_inplace(crystal_rows, pose_rows)
    expected_input_rmsd = _heavy_rmsd_inplace(input_rows, pose_rows)
    assert row["top1_rmsd_angstrom"] == pytest.approx(expected_crystal_rmsd, abs=1e-9)
    assert row["best_topk_rmsd_angstrom"] == pytest.approx(expected_crystal_rmsd, abs=1e-9)
    assert row["top1_rmsd_angstrom"] == pytest.approx(row["best_topk_rmsd_angstrom"], abs=1e-9)
    assert abs(expected_crystal_rmsd - expected_input_rmsd) > 1e-6
    assert row["top1_valid"] in (True, False)
    assert type(row["hbond_count"]) is int and row["hbond_count"] >= 0
    assert type(row["rotor_count"]) is int and row["rotor_count"] >= 0

    summary = result["summary"]
    for key in (
        "success_rate_2a_top1",
        "success_rate_2a_topk",
        "median_top1_rmsd",
        "valid_rate",
        "completed_cases",
        "failed_cases",
    ):
        assert key in summary
    assert summary["completed_cases"] == 1 and summary["failed_cases"] == 0
    assert summary["median_top1_rmsd"] == pytest.approx(row["top1_rmsd_angstrom"])
    report = (out_dir / "benchmark_report.md").read_text(encoding="utf-8")
    assert "a_ok" in report and "claim_safe" in report
    assert "| Case |" in report and "Initial RMSD" in report


def test_benchmark_cli_reports_failures_honestly_and_help(tmp_path: Path, capsys) -> None:
    dataset = _make_dataset(tmp_path)
    out_dir = tmp_path / "cli_out"
    code = cli_main(
        [
            "benchmark",
            "--dataset-dir",
            str(dataset),
            "--out-dir",
            str(out_dir),
            "--max-cases",
            "2",
            "--top-k",
            "1",
            "--seed",
            "7",
            "--no-refine",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert [row["case_id"] for row in payload["cases"]] == ["a_ok", "b_fail"]
    assert payload["cases"][0]["status"] == "ok"
    failed = payload["cases"][1]
    assert failed["status"] == "failed"
    assert failed["error"] and "no candidate organic ligand" in failed["error"]
    assert payload["summary"]["total_cases"] == 2
    assert payload["summary"]["completed_cases"] == 1
    assert payload["summary"]["failed_cases"] == 1
    assert payload["claim_safe"] is False
    assert payload["scientific_validity_green"] is False
    assert payload["refine"] is False
    assert payload["top_k"] == 1
    assert payload["max_cases"] == 2
    assert payload["seed"] == 7
    report = (out_dir / "benchmark_report.md").read_text(encoding="utf-8")
    assert "b_fail" in report and "no candidate organic ligand" in report
    assert json.loads((out_dir / "benchmark_summary.json").read_text(encoding="utf-8")) == payload

    with pytest.raises(SystemExit) as help_exit:
        cli_main(["--help"])
    assert help_exit.value.code == 0
    assert "benchmark" in capsys.readouterr().out
    with pytest.raises(SystemExit) as benchmark_help:
        cli_main(["benchmark", "--help"])
    assert benchmark_help.value.code == 0
    benchmark_help_text = capsys.readouterr().out
    assert "--dataset-dir" in benchmark_help_text and "--no-refine" in benchmark_help_text

    missing = tmp_path / "missing_dataset"
    assert (
        cli_main(
            ["benchmark", "--dataset-dir", str(missing), "--out-dir", str(tmp_path / "o")]
        )
        == 2
    )
    error = json.loads(capsys.readouterr().err)
    assert error["code"] == "benchmark_dataset_not_found"
    empty = tmp_path / "empty_dataset"
    empty.mkdir()
    with pytest.raises(FacadeError, match="no '\\*_complex.pdb' files found"):
        run_redocking_benchmark(empty, tmp_path / "o2")
