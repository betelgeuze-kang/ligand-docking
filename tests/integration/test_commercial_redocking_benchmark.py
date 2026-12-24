"""Integration tests for the redocking benchmark harness and CLI."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from betelgeuze_app.cli import main as cli_main
from betelgeuze_app.contracts import FacadeError
from betelgeuze_app.redocking_benchmark import _SymmetryMatcher, run_redocking_benchmark
from betelgeuze_engine_v2.io import parse_pdb

REPO_ROOT = Path(__file__).resolve().parents[2]
RECEPTOR_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"
_CRYSTAL_XYZ = ((-0.9116, 0.2459, -0.1138), (0.4401, -0.4092, -0.2655), (1.3686, 0.5218, 0.2253))

def _pdb_atom(record: str, serial: int, name: str, resname: str, chain: str,
              resseq: int, xyz: tuple[float, float, float], element: str, altloc: str = " ") -> str:
    name_field = f" {name:<3}" if len(name) < 4 else name[:4]; x, y, z = xyz
    return (f"{record:<6}{serial:>5} {name_field}{altloc}{resname:>3} {chain}{resseq:>4}    "
            f"{x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{0.0:6.2f}          {element if element else '':>2}  ")

def _receptor_lines() -> list[str]:
    lines = [line.ljust(80) for line in RECEPTOR_FIXTURE.read_text(encoding="utf-8").splitlines() if line.startswith("ATOM")]
    assert len(lines) == 16
    # Deliberate real-PDB quirks: duplicate serial, missing element, altloc A/B.
    lines[2] = lines[2][:6] + f"{2:>5}" + lines[2][11:]; lines[3] = lines[3][:76] + "  " + lines[3][78:]
    lines[1] = lines[1][:16] + "A" + lines[1][17:]
    return [*lines, _pdb_atom("ATOM", 17, "CA", "ALA", "A", 1, (-2.708, 0.575, -0.738), "C", altloc="B")]

def _write_case(dataset: Path, case_id: str, ligand: list[str]) -> Path:
    case_dir = dataset / case_id; case_dir.mkdir(parents=True, exist_ok=True)
    cryst1 = "CRYST1  100.000  100.000  100.000  90.00  90.00 120.00 P 1           1"
    text = "\n".join([cryst1, *_receptor_lines(), *ligand, "END"]) + "\n"
    (case_dir / f"{case_id}_complex.pdb").write_text(text, encoding="utf-8")
    return dataset

def _eta_ligand() -> list[str]:
    # Heavy-atom ethanol-like ligand; O1 intentionally omits the element field.
    return [
        _pdb_atom("HETATM", 101, "C1", "ETA", "A", 901, _CRYSTAL_XYZ[0], "C"),
        _pdb_atom("HETATM", 102, "C2", "ETA", "A", 901, _CRYSTAL_XYZ[1], "C"),
        _pdb_atom("HETATM", 103, "O1", "ETA", "A", 901, _CRYSTAL_XYZ[2], ""),
        _pdb_atom("HETATM", 950, "O", "HOH", "A", 1, (8.0, 8.0, 8.0), "O"), _pdb_atom("HETATM", 951, "NA", "NA", "A", 2, (9.0, 9.0, 9.0), "NA"),
        "CONECT  101  102", "CONECT  102  101  103", "CONECT  103  102",
    ]

def _make_dataset(tmp_path: Path) -> Path:
    dataset = tmp_path / "dataset"; _write_case(dataset, "a_ok", _eta_ligand())
    return _write_case(dataset, "b_fail", [_pdb_atom("HETATM", 950, "O", "HOH", "A", 1, (8.0, 8.0, 8.0), "O")])

def _ligand_rows(path: Path) -> list[tuple[str, str, float, float, float]]:
    return [(line[12:16].strip(), line[76:78].strip(), float(line[30:38]), float(line[38:46]), float(line[46:54])) for line in path.read_text(encoding="utf-8").splitlines() if line.startswith(("ATOM", "HETATM"))]

def _heavy_rmsd_inplace(first: list[tuple[str, str, float, float, float]],
                        second: list[tuple[str, str, float, float, float]]) -> float:
    assert len(first) == len(second); pairs = [(a, b) for a, b in zip(first, second) if a[1].upper() != "H" and b[1].upper() != "H"]
    return math.sqrt(sum(sum((a[i] - b[i]) ** 2 for i in (2, 3, 4)) for a, b in pairs) / len(pairs))

def test_extraction_anti_leakage_and_crystal_rmsd(tmp_path: Path) -> None:
    dataset, out_dir = _make_dataset(tmp_path), tmp_path / "out"
    result = run_redocking_benchmark(dataset, out_dir, max_cases=1, top_k=1, seed=7, refine=False)
    assert result["claim_safe"] is False and result["scientific_validity_green"] is False
    assert result["initial_rmsd_min_angstrom"] == 2.0 and "in-place" in result["metric_definition"]
    assert result["anti_leakage"]["initial_rmsd_min_angstrom"] == 2.0 and len(result["cases"]) == 1
    row = result["cases"][0]
    assert row["case_id"] == "a_ok" and row["status"] == "ok", row["error"]
    assert row["ligand_resname"] == "ETA" and row["ligand_bond_source"] == "pdb_conect"
    assert (row["ligand_atom_count"], row["ligand_heavy_atom_count"], row["ligand_bond_count"]) == (3, 3, 2)
    assert row["initial_torsion_perturbation_applied"] is False and row["initial_torsion_rotor_count"] == 0
    assert row["symmetry_rmsd_angstrom"] <= row["top1_rmsd_angstrom"] + 1e-9
    case_dir = out_dir / "a_ok"
    assert all((case_dir / name).is_file() for name in ("receptor.pdb", "crystal_ligand.pdb", "input_ligand.pdb", "pocket.json"))
    assert (out_dir / "benchmark_summary.json").is_file() and (out_dir / "benchmark_report.md").is_file()
    receptor_text = (case_dir / "receptor.pdb").read_text(encoding="utf-8")
    assert "CRYST1" not in receptor_text and receptor_text.splitlines()[-2:] == ["TER", "END"]
    assert parse_pdb(receptor_text, source_id="receptor.pdb").atom_count == 16
    crystal_text = (case_dir / "crystal_ligand.pdb").read_text(encoding="utf-8"); crystal = parse_pdb(crystal_text, source_id="crystal.pdb")
    input_ligand = parse_pdb((case_dir / "input_ligand.pdb").read_text(encoding="utf-8"), source_id="input.pdb")
    assert (crystal.atom_count, len(crystal.bonds), input_ligand.atom_count, len(input_ligand.bonds)) == (3, 2, 3, 2)
    assert [atom.element for atom in crystal.atoms] == ["C", "C", "O"]
    assert crystal.chains[0].chain_id == "L" and sum(1 for line in crystal_text.splitlines() if line.startswith("CONECT")) == 3
    crystal_rows = _ligand_rows(case_dir / "crystal_ligand.pdb"); input_rows = _ligand_rows(case_dir / "input_ligand.pdb")
    assert [item[0] for item in crystal_rows] == [item[0] for item in input_rows] == ["C1", "C2", "O1"]
    assert crystal_rows != input_rows
    initial_rmsd = _heavy_rmsd_inplace(crystal_rows, input_rows)
    assert initial_rmsd >= 2.0 and row["initial_rmsd_angstrom"] == pytest.approx(initial_rmsd, abs=1e-9)
    assert row["all_atoms_inside_pocket"] is True
    pocket_payload = json.loads((case_dir / "pocket.json").read_text(encoding="utf-8"))
    assert (row["pocket"]["center"], row["pocket"]["size"]) == (pocket_payload["center"], pocket_payload["size"])
    assert all(size >= 14.0 for size in row["pocket"]["size"])
    poses = json.loads((case_dir / "top_poses.json").read_text(encoding="utf-8"))
    pose_rows = [(atom["name"], atom["element"], *[float(v) for v in xyz]) for atom, xyz in
                 zip(poses["ligand_atoms"], poses["poses"][0]["coordinates"])]
    expected_crystal_rmsd = _heavy_rmsd_inplace(crystal_rows, pose_rows); expected_input_rmsd = _heavy_rmsd_inplace(input_rows, pose_rows)
    assert row["top1_rmsd_angstrom"] == pytest.approx(expected_crystal_rmsd, abs=1e-9) and row["best_topk_rmsd_angstrom"] == pytest.approx(expected_crystal_rmsd, abs=1e-9)
    assert row["top1_rmsd_angstrom"] == pytest.approx(row["best_topk_rmsd_angstrom"], abs=1e-9)
    assert abs(expected_crystal_rmsd - expected_input_rmsd) > 1e-6
    assert row["top1_valid"] in (True, False)
    assert type(row["hbond_count"]) is int and row["hbond_count"] >= 0 and type(row["rotor_count"]) is int and row["rotor_count"] >= 0
    summary = result["summary"]
    assert all(key in summary for key in ("success_rate_2a_top1", "success_rate_2a_topk", "median_top1_rmsd", "valid_rate", "completed_cases", "failed_cases"))
    assert summary["completed_cases"] == 1 and summary["failed_cases"] == 0
    assert summary["median_top1_rmsd"] == pytest.approx(row["top1_rmsd_angstrom"])
    assert summary["mean_elapsed_sec"] == pytest.approx(row["elapsed_sec"]) and summary["median_elapsed_sec"] == pytest.approx(row["elapsed_sec"])
    report = (out_dir / "benchmark_report.md").read_text(encoding="utf-8")
    assert "a_ok" in report and "claim_safe" in report and "ligand_added_h" in report and "bond_order_method" in report
    assert "| Case |" in report and "Initial RMSD" in report

def test_symmetry_aware_rmsd_and_report_fields(tmp_path: Path) -> None:
    crystal = [(-1.2, 0.0, 0.0), (0.0, 0.0, 0.0), (1.2, 0.2, 0.0)]
    swapped = [crystal[2], crystal[1], crystal[0]]
    strict = math.sqrt(sum(sum((a[i] - b[i]) ** 2 for i in range(3))
                           for a, b in zip(swapped, crystal)) / len(crystal))
    matcher = _SymmetryMatcher(["O", "C", "O"], [(0, 1), (1, 2)])
    assert strict > 0.5 and matcher.rmsd(swapped, crystal) == pytest.approx(0.0, abs=1e-12)
    assert matcher.rmsd(swapped, crystal) <= strict
    assert matcher.rmsd([(x + 0.1, y, z) for x, y, z in crystal], crystal) == pytest.approx(0.1, abs=1e-9)
    ligand = [
        _pdb_atom("HETATM", 101, "O1", "LIG", "A", 901, crystal[0], "O"), _pdb_atom("HETATM", 102, "C1", "LIG", "A", 901, crystal[1], "C"),
        _pdb_atom("HETATM", 103, "O2", "LIG", "A", 901, crystal[2], "O"),
        "CONECT  101  102", "CONECT  102  101  103", "CONECT  103  102",
    ]
    dataset = _write_case(tmp_path / "sym_ds", "sym", ligand)
    out_dir = tmp_path / "sym_out"
    result = run_redocking_benchmark(dataset, out_dir, max_cases=1, top_k=1, seed=7, refine=False)
    row = result["cases"][0]
    assert row["status"] == "ok", row["error"]
    assert row["symmetry_rmsd_angstrom"] == pytest.approx(row["symmetry_top1_rmsd_angstrom"]) and row["symmetry_top1_rmsd_angstrom"] <= row["top1_rmsd_angstrom"] + 1e-9
    assert row["symmetry_best_topk_rmsd_angstrom"] <= row["best_topk_rmsd_angstrom"] + 1e-9
    assert all(k in result["summary"] for k in ("success_rate_2a_top1_symmetry", "success_rate_2a_topk_symmetry",
                                                "median_symmetry_top1_rmsd", "median_symmetry_best_topk_rmsd"))
    report = (out_dir / "benchmark_report.md").read_text(encoding="utf-8")
    assert "Sym Top-1 (A)" in report and "Score(search→final)" in report and "success_rate_2a_top1_symmetry" in report

def test_initial_torsion_perturbation_deterministic(tmp_path: Path) -> None:
    ligand = [
        _pdb_atom("HETATM", 201, "C1", "BUT", "A", 901, (-1.5, 0.0, 0.0), "C"), _pdb_atom("HETATM", 202, "C2", "BUT", "A", 901, (-0.5, 1.0, 0.0), "C"),
        _pdb_atom("HETATM", 203, "C3", "BUT", "A", 901, (0.5, -0.5, 0.2), "C"), _pdb_atom("HETATM", 204, "C4", "BUT", "A", 901, (1.6, 0.4, -0.1), "C"),
        "CONECT  201  202", "CONECT  202  201  203", "CONECT  203  202  204", "CONECT  204  203",
    ]
    dataset = _write_case(tmp_path / "but_ds", "but", ligand)
    runs = [run_redocking_benchmark(dataset, tmp_path / f"but{i}", max_cases=1, top_k=1, seed=s, refine=False)
            for i, s in enumerate((11, 11, 12))]
    rows = [payload["cases"][0] for payload in runs]
    for row in rows:
        assert row["status"] == "ok", row["error"]
        assert row["initial_torsion_perturbation_applied"] is True and row["initial_torsion_rotor_count"] >= 1
        assert row["initial_rmsd_angstrom"] >= 2.0 and len(row["initial_torsion_angles_deg"]) == row["initial_torsion_rotor_count"]
        assert all(60.0 <= abs(angle) <= 180.0 and angle != 0.0 for angle in row["initial_torsion_angles_deg"])
    assert rows[0]["initial_torsion_angles_deg"] == rows[1]["initial_torsion_angles_deg"]
    input_texts = [(tmp_path / f"but{i}" / "but" / "input_ligand.pdb").read_text(encoding="utf-8") for i in (0, 1)]
    assert input_texts[0] == input_texts[1]
    assert rows[0]["initial_torsion_angles_deg"] != rows[2]["initial_torsion_angles_deg"]

def test_ligand_selection_skips_crystallization_additives(tmp_path: Path) -> None:
    ligand = [
        _pdb_atom("HETATM", 301, "C1", "BOG", "A", 701, (0.0, 0.0, 0.0), "C"), _pdb_atom("HETATM", 302, "C2", "BOG", "A", 701, (1.4, 0.0, 0.0), "C"),
        _pdb_atom("HETATM", 303, "C3", "BOG", "A", 701, (2.8, 0.0, 0.0), "C"), _pdb_atom("HETATM", 304, "C4", "BOG", "A", 701, (4.2, 0.0, 0.0), "C"),
        _pdb_atom("HETATM", 305, "C1", "LEU", "A", 702, (0.0, 3.0, 0.0), "C"), _pdb_atom("HETATM", 306, "C2", "LEU", "A", 702, (1.4, 3.0, 0.0), "C"),
        _pdb_atom("HETATM", 307, "C3", "LEU", "A", 702, (2.1, 4.2, 0.0), "C"),
        "CONECT  305  306", "CONECT  306  305  307", "CONECT  307  306",
    ]
    dataset = _write_case(tmp_path / "sel_ds", "sel", ligand)
    result = run_redocking_benchmark(dataset, tmp_path / "sel_out", max_cases=1, top_k=1, seed=7, refine=False)
    row = result["cases"][0]
    assert row["status"] == "ok", row["error"]
    assert row["ligand_resname"] == "LEU" and row["ligand_selection_method"] == "largest_non_additive_hetatm_group"

def test_benchmark_cli_reports_failures_honestly_and_help(tmp_path: Path, capsys) -> None:
    dataset, out_dir = _make_dataset(tmp_path), tmp_path / "cli_out"
    cli_args = ["benchmark", "--dataset-dir", str(dataset), "--out-dir", str(out_dir),
                "--max-cases", "2", "--top-k", "1", "--seed", "7", "--no-refine"]
    assert cli_main(cli_args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [row["case_id"] for row in payload["cases"]] == ["a_ok", "b_fail"] and payload["cases"][0]["status"] == "ok"
    failed = payload["cases"][1]
    assert failed["status"] == "failed" and failed["error"] and "no candidate organic ligand" in failed["error"]
    assert failed["ligand_added_h"] is None and failed["bond_order_method"] is None
    summary = payload["summary"]
    assert (summary["total_cases"], summary["completed_cases"], summary["failed_cases"]) == (2, 1, 1)
    assert payload["claim_safe"] is False and payload["scientific_validity_green"] is False
    assert (payload["refine"], payload["top_k"], payload["max_cases"], payload["seed"]) == (False, 1, 2, 7)
    report = (out_dir / "benchmark_report.md").read_text(encoding="utf-8")
    assert "b_fail" in report and "no candidate organic ligand" in report
    assert json.loads((out_dir / "benchmark_summary.json").read_text(encoding="utf-8")) == payload
    with pytest.raises(SystemExit) as help_exit: cli_main(["--help"])
    assert help_exit.value.code == 0 and "benchmark" in capsys.readouterr().out
    with pytest.raises(SystemExit) as benchmark_help: cli_main(["benchmark", "--help"])
    assert benchmark_help.value.code == 0
    benchmark_help_text = capsys.readouterr().out
    assert "--dataset-dir" in benchmark_help_text and "--no-refine" in benchmark_help_text
    missing = tmp_path / "missing_dataset"; assert cli_main(["benchmark", "--dataset-dir", str(missing), "--out-dir", str(tmp_path / "o")]) == 2
    assert json.loads(capsys.readouterr().err)["code"] == "benchmark_dataset_not_found"
    empty = tmp_path / "empty_dataset"; empty.mkdir()
    with pytest.raises(FacadeError, match="no '\\*_complex.pdb' files found"):
        run_redocking_benchmark(empty, tmp_path / "o2")

def test_score_terms_diagnostics_best_pose_and_report(tmp_path: Path, monkeypatch) -> None:
    import betelgeuze_app.docking_pipeline as docking_pipeline

    cases = {
        "a_diag": ((5.0, 1.0, 0.0), (1.0, -1.0, -7.5), {"directional_hbond": -0.75, "electrostatics": 0.0, "typed_vdw": 4.25, "hbond_count": 2}, True),
        "b_diag": ((3.0, 0.0, 0.0), (2.0, -4.5, -6.0), {"directional_hbond": 0.0, "electrostatics": 0.25, "hbond_count": 0}, False),
    }

    def fake_pipeline(receptor_path, input_path, case_dir, *, pocket, top_k, refine):
        case_dir = Path(case_dir)
        shifts, scores, terms, valid = cases[case_dir.name]
        poses = [{"rank": i + 1, "score": scores[i], "coordinates": [[x + shifts[i], y, z] for x, y, z in _CRYSTAL_XYZ]} for i in range(3)]
        ranking = [{"rank": 1, "score": scores[0], "search_score": 2.0, "score_terms": terms,
                    "validity": {"valid": valid}, "interactions": {"hbond_count": terms["hbond_count"]}}]
        payload = {"ligand_atoms": [{"element": e} for e in ("C", "C", "O")], "poses": poses}
        (case_dir / "top_poses.json").write_text(json.dumps(payload), encoding="utf-8")
        return {"status": "ok", "ranking": ranking, "elapsed_sec": 0.01}

    monkeypatch.setattr(docking_pipeline, "run_docking_pipeline", fake_pipeline)
    dataset = tmp_path / "diag_ds"
    for case_id in cases:
        _write_case(dataset, case_id, _eta_ligand())
    out_dir = tmp_path / "diag_out"
    result = run_redocking_benchmark(dataset, out_dir, max_cases=2, top_k=3, seed=7, refine=False)
    row_a, row_b = result["cases"]
    assert row_a["status"] == "ok" and row_b["status"] == "ok"
    assert (row_a["ligand_added_h"], row_a["bond_order_method"], row_b["ligand_added_h"], row_b["bond_order_method"]) == (None, None, None, None)
    assert (row_a["top1_hbond_term"], row_a["top1_elec_term"], row_a["top1_vdw_term"]) == (
        pytest.approx(-0.75), pytest.approx(0.0), pytest.approx(4.25))
    assert row_a["best_rmsd_rank"] == 3 and row_a["best_rmsd_score"] == pytest.approx(-7.5)
    assert row_a["top1_rmsd_angstrom"] == pytest.approx(5.0, abs=1e-3) and row_a["best_topk_rmsd_angstrom"] == pytest.approx(0.0, abs=1e-3)
    # b_diag: ranks 2 and 3 tie at RMSD 0; lowest rank wins despite higher score than rank 3.
    assert (row_b["top1_hbond_term"], row_b["top1_elec_term"], row_b["top1_vdw_term"]) == (
        pytest.approx(0.0), pytest.approx(0.25), None)
    assert row_b["best_rmsd_rank"] == 2 and row_b["best_rmsd_score"] == pytest.approx(-4.5)
    summary = result["summary"]
    assert summary["nonzero_hbond_cases"] == 1 and summary["nonzero_elec_cases"] == 1 and summary["completed_cases"] == 2
    assert summary["mean_elapsed_sec"] == pytest.approx(sum(row["elapsed_sec"] for row in result["cases"]) / 2) and summary["median_elapsed_sec"] == pytest.approx(sum(row["elapsed_sec"] for row in result["cases"]) / 2)
    report = (out_dir / "benchmark_report.md").read_text(encoding="utf-8")
    assert all(label in report for label in ("Best-Rank", "Best-Score", "top1_hb", "top1_elec", "top1_vdw",
                                             "nonzero_hbond_cases", "nonzero_elec_cases", "mean_elapsed_sec", "median_elapsed_sec"))
    line_a = next(line for line in report.splitlines() if line.startswith("| a_diag |")); line_b = next(line for line in report.splitlines() if line.startswith("| b_diag |"))
    assert "| n/a | n/a |" in line_a and "| 3 | -7.5000 |" in line_a and "| -0.7500 | 0.0000 | 4.2500 |" in line_a
    assert "| 2 | -4.5000 |" in line_b and "| 0.0000 | 0.2500 | n/a |" in line_b

def test_protonation_metadata_fallbacks_and_timing_summary(tmp_path: Path, monkeypatch) -> None:
    import betelgeuze_app.docking_pipeline as docking_pipeline

    metadata = {
        "a_meta": {"protonation": {"ligand_added_h": 2, "bond_order_method": "rdkit_bond_orders"}},
        "b_meta": {"scoring": {"charge_assignment": {"ligand_protonation_info": {"ligand_added_h": 0},
                                                     "ligand": {"bond_order_method": "distance_bond_orders"}}}},
        "c_meta": {}, "d_bad": {"protonation": {"ligand_added_h": -1, "bond_order_method": "   "}}, "e_failed": {},
    }

    def fake_pipeline(receptor_path, input_path, case_dir, *, pocket, top_k, refine):
        case_dir = Path(case_dir)
        if case_dir.name == "e_failed":
            (case_dir / "summary.json").write_text(json.dumps({
                "protonation": {"ligand_added_h": 1, "bond_order_method": "summary_fallback"}}), encoding="utf-8")
            return {"status": "failed", "error": "fake failure", "elapsed_sec": 0.02}
        payload = {"ligand_atoms": [{"element": e} for e in ("C", "C", "O")],
                   "poses": [{"rank": 1, "score": 1.0, "coordinates": [list(xyz) for xyz in _CRYSTAL_XYZ]}]}
        (case_dir / "top_poses.json").write_text(json.dumps(payload), encoding="utf-8")
        ranking = [{"rank": 1, "score": 1.0, "search_score": 2.0, "score_terms": {}}]
        return {"status": "ok", "ranking": ranking, "elapsed_sec": 0.01, **metadata[case_dir.name]}

    monkeypatch.setattr(docking_pipeline, "run_docking_pipeline", fake_pipeline)
    dataset = tmp_path / "meta_ds"
    for case_id in metadata: _write_case(dataset, case_id, _eta_ligand())
    out_dir = tmp_path / "meta_out"
    result = run_redocking_benchmark(dataset, out_dir, max_cases=5, top_k=1, seed=7, refine=False)
    rows = {row["case_id"]: row for row in result["cases"]}
    assert [row["case_id"] for row in result["cases"]] == sorted(metadata) == list(metadata)
    assert rows["a_meta"]["status"] == "ok" and rows["b_meta"]["status"] == "ok" and rows["e_failed"]["status"] == "failed" and rows["e_failed"]["ligand_added_h"] == 1
    assert (rows["a_meta"]["ligand_added_h"], rows["a_meta"]["bond_order_method"]) == (2, "rdkit_bond_orders")
    assert (rows["b_meta"]["ligand_added_h"], rows["b_meta"]["bond_order_method"]) == (0, "distance_bond_orders")
    assert (rows["c_meta"]["bond_order_method"], rows["d_bad"]["bond_order_method"]) == (None, None)
    assert (rows["d_bad"]["ligand_added_h"], rows["e_failed"]["bond_order_method"]) == (None, "summary_fallback")
    elapsed = [row["elapsed_sec"] for row in result["cases"]]
    summary = result["summary"]
    assert all(math.isfinite(value) and value >= 0.0 for value in elapsed)
    assert summary["mean_elapsed_sec"] == pytest.approx(sum(elapsed) / len(elapsed)) and summary["median_elapsed_sec"] == pytest.approx(sorted(elapsed)[2])
    report = (out_dir / "benchmark_report.md").read_text(encoding="utf-8")
    assert "ligand_added_h" in report and "bond_order_method" in report and "mean_elapsed_sec" in report and "median_elapsed_sec" in report
    line_a = next(line for line in report.splitlines() if line.startswith("| a_meta |"))
    line_b = next(line for line in report.splitlines() if line.startswith("| b_meta |"))
    line_e = next(line for line in report.splitlines() if line.startswith("| e_failed |"))
    assert "| 2 | rdkit_bond_orders |" in line_a
    assert "| 0 | distance_bond_orders |" in line_b
    assert "| 1 | summary_fallback |" in line_e
