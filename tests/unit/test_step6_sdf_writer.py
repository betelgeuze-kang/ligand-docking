"""Step 6 Wave 1 tests: top_poses.sdf contract, fail-closed export, zero-torch."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
from typing import Any

import numpy as np
import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

import betelgeuze_app.docking_pipeline as docking_pipeline
from betelgeuze_engine_v2._numpy_molecular import (
    AllAtomSystem,
    Atom,
    Chain,
    Residue,
    StructureProvenance,
)
from betelgeuze_engine_v2.io import MolecularWriteError, parse_sdf_v2000
from betelgeuze_engine_v2.io.writers import (
    sdf_v2000_record_with_properties,
    sdf_v2000_string,
    write_multi_pose_sdf,
)

ROOT = Path(__file__).resolve().parents[2]
RECEPTOR = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"
LIGAND = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "ethanol_explicit.sdf"

FAST_FLAGSHIP_KWARGS: dict[str, Any] = {
    "top_k": 2,
    "refine": True,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 4,
    "ils_mc_steps": 0,
    "ils_n_polish": 8,
    "ils_thread_count": 4,
    "ils_grid_spacing": 0.40,
    "rescorer_r2_enabled": True,
    "rescorer_r2_model": "default",
    "rescorer_r3_model": "r35",
}

REQUIRED_SDF_TAGS = {
    "BETELGEUZE_RANK",
    "BETELGEUZE_CANDIDATE_ID",
    "BETELGEUZE_SCORE_V2",
    "BETELGEUZE_RESCORE_R2",
    "BETELGEUZE_RESCORE_R35",
    "BETELGEUZE_PB_VALID",
    "BETELGEUZE_ENGINE_VERSION",
    "BETELGEUZE_CLAIM_SAFE",
}
MISSING_RESCORE = "NA"
PROBE_ENV = {
    **os.environ,
    "OMP_NUM_THREADS": "4",
    "OPENBLAS_NUM_THREADS": "4",
    "MKL_NUM_THREADS": "4",
    "RAYON_NUM_THREADS": "4",
    "PYTHONDONTWRITEBYTECODE": "1",
}


def _expected_tags(
    entry: dict[str, Any], *, rank: int, engine_version: str
) -> dict[str, str]:
    validity = entry.get("validity")
    valid = isinstance(validity, dict) and validity.get("valid") is True

    def rescore(key: str) -> str:
        value = entry.get(key)
        if value is None:
            return MISSING_RESCORE
        return repr(float(value))

    return {
        "BETELGEUZE_RANK": str(int(rank)),
        "BETELGEUZE_CANDIDATE_ID": str(entry["candidate_id"]),
        "BETELGEUZE_SCORE_V2": repr(float(entry["score"])),
        "BETELGEUZE_RESCORE_R2": rescore("rescore_score"),
        "BETELGEUZE_RESCORE_R35": rescore("rescorer_r3_score"),
        "BETELGEUZE_PB_VALID": "true" if valid else "false",
        "BETELGEUZE_ENGINE_VERSION": engine_version,
        "BETELGEUZE_CLAIM_SAFE": "false",
    }


def _mol_coordinates(mol: Any) -> np.ndarray:
    conformer = mol.GetConformer()
    return np.asarray(
        [
            list(conformer.GetAtomPosition(index))
            for index in range(mol.GetNumAtoms())
        ],
        dtype=np.float64,
    )


def test_cli_flagship_zero_torch_sdf_tags_rdkit_reparse_and_baseline(
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "flagship"
    baseline_dir = tmp_path / "baseline"
    probe = textwrap.dedent(
        """
        import contextlib, io, json, sys
        from pathlib import Path

        sys.modules["torch"] = None

        receptor, ligand, out_main, out_base = map(Path, sys.argv[1:5])
        from betelgeuze_app.cli import main

        cli_buffer = io.StringIO()
        with contextlib.redirect_stdout(cli_buffer):
            return_code = main([
                "dock",
                "--receptor", str(receptor),
                "--ligand", str(ligand),
                "--out-dir", str(out_main),
                "--preset", "beta-r35",
                "--top-k", "2",
                "--refine",
                "--ils-exhaustiveness", "4",
                "--ils-n-polish", "8",
                "--ils-thread-count", "4",
                "--ils-grid-spacing", "0.40",
            ])
        assert return_code == 0, return_code
        assert sys.modules.get("torch") is None, "torch import attempted"
        cli_result = json.loads(cli_buffer.getvalue())
        assert cli_result["status"] == "ok", cli_result.get("error")
        assert cli_result["claim_safe"] is False
        assert cli_result["outputs"]["top_poses_sdf"] == "top_poses.sdf"
        assert cli_result["receipt"]["outputs"]["top_poses_sdf"] == "top_poses.sdf"
        assert cli_result["top_poses_sdf_path"] == str(out_main / "top_poses.sdf")
        assert (out_main / "top_poses.sdf").is_file()
        assert "sdf_export_error" not in cli_result

        import betelgeuze_app.docking_pipeline as pipeline

        assert sys.modules.get("torch") is None, "pipeline import attempted torch"

        def no_sdf_export(path, ligand_system, ranked_poses):
            return None, None

        pipeline._write_top_poses_sdf = no_sdf_export
        baseline_result = pipeline.run_docking_pipeline(
            receptor, ligand, out_base,
            top_k=2, refine=True,
            scorer_version="v2", search_engine="ils",
            ils_exhaustiveness=4, ils_mc_steps=0, ils_n_polish=8,
            ils_thread_count=4, ils_grid_spacing=0.40,
            rescorer_r2_enabled=True, rescorer_r2_model="default",
            rescorer_r3_model="r35",
        )
        assert baseline_result["status"] == "ok", baseline_result.get("error")
        assert sys.modules.get("torch") is None
        assert not (out_base / "top_poses.sdf").exists()

        main_summary = json.loads((out_main / "summary.json").read_text())
        base_summary = json.loads((out_base / "summary.json").read_text())
        ignored_summary = {
            "run_id", "elapsed_sec", "timings_sec", "overhead_sec",
            "outputs", "sdf_export_error",
        }

        def scrub_summary(value):
            if isinstance(value, dict):
                return {
                    key: scrub_summary(item)
                    for key, item in value.items()
                    if key not in ignored_summary
                }
            if isinstance(value, list):
                return [scrub_summary(item) for item in value]
            return value

        assert scrub_summary(main_summary) == scrub_summary(base_summary)
        old_output_keys = ("summary", "top_poses_json", "top_poses_pdb")
        assert {
            key: main_summary["outputs"][key] for key in old_output_keys
        } == {
            key: base_summary["outputs"][key] for key in old_output_keys
        }

        main_poses = json.loads((out_main / "top_poses.json").read_text())
        base_poses = json.loads((out_base / "top_poses.json").read_text())
        main_poses.pop("run_id")
        base_poses.pop("run_id")
        assert main_poses == base_poses
        assert (out_main / "top_poses.pdb").read_bytes() == (
            out_base / "top_poses.pdb"
        ).read_bytes()

        main_receipt = json.loads((out_main / "receipt.json").read_text())
        base_receipt = json.loads((out_base / "receipt.json").read_text())
        assert {
            key: main_receipt[key]
            for key in ("status", "inputs_sha256", "error")
        } == {
            key: base_receipt[key]
            for key in ("status", "inputs_sha256", "error")
        }
        assert {
            key: main_receipt["outputs"][key] for key in old_output_keys
        } == base_receipt["outputs"]
        assert main_receipt["outputs"]["top_poses_sdf"] == "top_poses.sdf"

        print(json.dumps({
            "status": cli_result["status"],
            "sdf_path": cli_result["top_poses_sdf_path"],
            "baseline_equal": True,
            "torch_entry_is_none": sys.modules.get("torch") is None,
            "ranking_count": len(main_summary["ranking"]),
        }))
        """
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            probe,
            str(RECEPTOR),
            str(LIGAND),
            str(out_dir),
            str(baseline_dir),
        ],
        cwd=str(ROOT),
        env=PROBE_ENV,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["status"] == "ok"
    assert info["torch_entry_is_none"] is True
    assert info["baseline_equal"] is True
    assert info["ranking_count"] >= 1
    assert info["sdf_path"] == str(out_dir / "top_poses.sdf")

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    receipt = json.loads((out_dir / "receipt.json").read_text(encoding="utf-8"))
    pose_payload = json.loads(
        (out_dir / "top_poses.json").read_text(encoding="utf-8")
    )
    ranking = summary["ranking"]
    poses = pose_payload["poses"]
    assert summary["claim_safe"] is False
    assert pose_payload["claim_safe"] is False
    assert summary["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    assert receipt["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    for relative in receipt["outputs"].values():
        assert isinstance(relative, str)
        assert (out_dir / relative).is_file()
    assert len(ranking) == len(poses) == summary["counts"]["ranked_candidates"]

    input_mol = Chem.SDMolSupplier(str(LIGAND), removeHs=False)[0]
    mols = list(
        Chem.SDMolSupplier(str(out_dir / "top_poses.sdf"), removeHs=False)
    )
    assert len(mols) == len(ranking) == 2
    assert all(mol is not None for mol in mols)
    expected_elements = [atom.GetSymbol() for atom in input_mol.GetAtoms()]
    expected_bonds = [
        (
            *sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())),
            bond.GetBondType(),
            bond.GetIsAromatic(),
        )
        for bond in input_mol.GetBonds()
    ]
    for index, (mol, entry, pose) in enumerate(
        zip(mols, ranking, poses), start=1
    ):
        assert pose["candidate_id"] == entry["candidate_id"]
        assert set(mol.GetPropNames()) == REQUIRED_SDF_TAGS
        expected_tags = _expected_tags(
            entry, rank=index, engine_version=summary["engine_version"]
        )
        for tag, expected in expected_tags.items():
            assert mol.GetProp(tag) == expected
        assert mol.GetProp("BETELGEUZE_CLAIM_SAFE") == "false"
        assert mol.GetProp("BETELGEUZE_RANK") == str(entry["rank"]) == str(index)
        assert float(mol.GetProp("BETELGEUZE_SCORE_V2")) == float(entry["score"])
        assert float(mol.GetProp("BETELGEUZE_RESCORE_R2")) == float(
            entry["rescore_score"]
        )
        assert float(mol.GetProp("BETELGEUZE_RESCORE_R35")) == float(
            entry["rescorer_r3_score"]
        )
        assert mol.GetNumAtoms() == len(pose["coordinates"])
        assert [atom.GetSymbol() for atom in mol.GetAtoms()] == expected_elements
        observed_bonds = [
            (
                *sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())),
                bond.GetBondType(),
                bond.GetIsAromatic(),
            )
            for bond in mol.GetBonds()
        ]
        assert observed_bonds == expected_bonds
        expected_coords = np.asarray(pose["coordinates"], dtype=np.float64)
        observed_coords = _mol_coordinates(mol)
        assert observed_coords.shape == expected_coords.shape
        assert float(np.max(np.abs(observed_coords - expected_coords))) < 1.0e-3


def test_sdf_preserves_chirality_aromaticity_and_formal_charges(
    tmp_path: Path,
) -> None:
    ligand_path = tmp_path / "zwitterion_chiral_aromatic.sdf"
    source_mol = Chem.AddHs(
        Chem.MolFromSmiles("[NH3+][C@@H](Cc1ccccc1)C(=O)[O-]")
    )
    assert AllChem.EmbedMolecule(source_mol, randomSeed=7) == 0
    AllChem.UFFOptimizeMolecule(source_mol)
    writer = Chem.SDWriter(str(ligand_path))
    writer.write(source_mol)
    writer.close()

    out_dir = tmp_path / "docked"
    result = docking_pipeline.run_docking_pipeline(
        RECEPTOR, ligand_path, out_dir, **FAST_FLAGSHIP_KWARGS
    )
    assert result["status"] == "ok", result.get("error")
    assert result["top_poses_sdf_path"] == str(out_dir / "top_poses.sdf")
    assert result["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    assert result["receipt"]["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    assert "sdf_export_error" not in result

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    pose_payload = json.loads(
        (out_dir / "top_poses.json").read_text(encoding="utf-8")
    )
    input_mol = Chem.SDMolSupplier(str(ligand_path), removeHs=False)[0]
    input_smiles = Chem.MolToSmiles(Chem.RemoveHs(input_mol))
    input_charges = [atom.GetFormalCharge() for atom in input_mol.GetAtoms()]
    input_chiral = [str(atom.GetChiralTag()) for atom in input_mol.GetAtoms()]
    input_bonds = [
        (
            *sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())),
            bond.GetBondType(),
            bond.GetIsAromatic(),
        )
        for bond in input_mol.GetBonds()
    ]
    assert any(charge != 0 for charge in input_charges)
    assert any(bond[3] for bond in input_bonds)
    assert any(tag != "CHI_UNSPECIFIED" for tag in input_chiral)

    mols = list(
        Chem.SDMolSupplier(str(out_dir / "top_poses.sdf"), removeHs=False)
    )
    ranking = summary["ranking"]
    assert len(mols) == len(ranking) >= 1
    for rank, (mol, entry, pose) in enumerate(
        zip(mols, ranking, pose_payload["poses"]), start=1
    ):
        assert mol is not None
        assert Chem.MolToSmiles(Chem.RemoveHs(mol)) == input_smiles
        assert [atom.GetFormalCharge() for atom in mol.GetAtoms()] == input_charges
        assert [str(atom.GetChiralTag()) for atom in mol.GetAtoms()] == input_chiral
        observed_bonds = [
            (
                *sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())),
                bond.GetBondType(),
                bond.GetIsAromatic(),
            )
            for bond in mol.GetBonds()
        ]
        assert observed_bonds == input_bonds
        assert set(mol.GetPropNames()) == REQUIRED_SDF_TAGS
        expected_tags = _expected_tags(
            entry, rank=rank, engine_version=summary["engine_version"]
        )
        for tag, expected in expected_tags.items():
            assert mol.GetProp(tag) == expected
        expected_coords = np.asarray(pose["coordinates"], dtype=np.float64)
        assert float(
            np.max(np.abs(_mol_coordinates(mol) - expected_coords))
        ) < 1.0e-3


def test_legacy_v1_path_produces_sdf_with_na_rescore_tags(tmp_path: Path) -> None:
    out_dir = tmp_path / "legacy"
    result = docking_pipeline.run_docking_pipeline(
        RECEPTOR,
        LIGAND,
        out_dir,
        top_k=1,
        refine=False,
        scorer_version="v1",
    )
    assert result["status"] == "ok", result.get("error")
    assert result["claim_safe"] is False
    assert result["top_poses_sdf_path"] == str(out_dir / "top_poses.sdf")
    assert result["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    assert result["receipt"]["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    assert "sdf_export_error" not in result

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    receipt = json.loads((out_dir / "receipt.json").read_text(encoding="utf-8"))
    pose_payload = json.loads(
        (out_dir / "top_poses.json").read_text(encoding="utf-8")
    )
    assert receipt["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    for relative in receipt["outputs"].values():
        assert isinstance(relative, str)
        assert (out_dir / relative).is_file()
    ranking = summary["ranking"]
    assert len(ranking) == 1
    mols = list(
        Chem.SDMolSupplier(str(out_dir / "top_poses.sdf"), removeHs=False)
    )
    assert len(mols) == 1 and mols[0] is not None
    mol = mols[0]
    entry = ranking[0]
    pose = pose_payload["poses"][0]
    expected_tags = _expected_tags(
        entry, rank=1, engine_version=summary["engine_version"]
    )
    assert expected_tags["BETELGEUZE_RESCORE_R2"] == MISSING_RESCORE
    assert expected_tags["BETELGEUZE_RESCORE_R35"] == MISSING_RESCORE
    assert set(mol.GetPropNames()) == REQUIRED_SDF_TAGS
    for tag, expected in expected_tags.items():
        assert mol.GetProp(tag) == expected
    assert mol.GetProp("BETELGEUZE_RESCORE_R2") == MISSING_RESCORE
    assert mol.GetProp("BETELGEUZE_RESCORE_R35") == MISSING_RESCORE
    assert mol.GetProp("BETELGEUZE_CLAIM_SAFE") == "false"
    assert mol.GetProp("BETELGEUZE_CANDIDATE_ID") == entry["candidate_id"]
    assert float(mol.GetProp("BETELGEUZE_SCORE_V2")) == float(entry["score"])
    assert mol.GetProp("BETELGEUZE_PB_VALID") == (
        "true" if entry["validity"].get("valid") is True else "false"
    )
    expected_coords = np.asarray(pose["coordinates"], dtype=np.float64)
    assert expected_coords.shape == _mol_coordinates(mol).shape
    assert float(
        np.max(np.abs(_mol_coordinates(mol) - expected_coords))
    ) < 1.0e-3


def _crafted_system(atom_count: int) -> AllAtomSystem:
    atoms = tuple(
        Atom(
            index=index,
            name=f"C{index + 1}",
            element="C",
            atomic_number=6,
            residue_index=0,
        )
        for index in range(atom_count)
    )
    return AllAtomSystem(
        system_id="crafted-v2000-limit",
        atoms=atoms,
        bonds=(),
        residues=(
            Residue(
                index=0,
                name="LIG",
                chain_index=0,
                sequence_number=1,
                atom_indices=tuple(range(atom_count)),
                entity_type="non_polymer",
                hetero=True,
            ),
        ),
        chains=(Chain(index=0, chain_id="L", residue_indices=(0,)),),
        coordinates=np.zeros((1, atom_count, 3), dtype=np.float64),
        provenance=StructureProvenance(source_format="synthetic"),
    )


def test_v2000_limit_fail_closed_writer_and_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    oversized = _crafted_system(1000)
    target = tmp_path / "oversized.sdf"
    with pytest.raises(MolecularWriteError, match="999"):
        sdf_v2000_string(oversized)
    with pytest.raises(MolecularWriteError, match="999"):
        sdf_v2000_record_with_properties(
            oversized, properties={"BETELGEUZE_RANK": 1}
        )
    with pytest.raises(MolecularWriteError, match="999"):
        write_multi_pose_sdf(
            target,
            oversized,
            [np.zeros((1000, 3), dtype=np.float64)],
            properties=[{"BETELGEUZE_RANK": 1}],
        )
    assert not target.exists()
    assert not list(tmp_path.glob(f".{target.name}.*"))

    out_dir = tmp_path / "pipeline_fail_closed"
    out_dir.mkdir()
    stale_sdf = out_dir / "top_poses.sdf"
    stale_sdf.write_text("stale partial output\n", encoding="utf-8")

    def raise_v2000_limit(*args: Any, **kwargs: Any) -> Any:
        raise MolecularWriteError(
            "SDF V2000 counts fields support at most 999 atoms and bonds"
        )

    monkeypatch.setattr(
        docking_pipeline, "write_multi_pose_sdf", raise_v2000_limit
    )
    result = docking_pipeline.run_docking_pipeline(
        RECEPTOR, LIGAND, out_dir, **FAST_FLAGSHIP_KWARGS
    )
    assert result["status"] == "ok", result.get("error")
    assert result["claim_safe"] is False
    assert result["top_poses_sdf_path"] is None
    assert result["outputs"]["top_poses_sdf"] is None
    assert "sdf_export_error" in result
    assert "MolecularWriteError" in result["sdf_export_error"]
    assert "999" in result["sdf_export_error"]
    assert not stale_sdf.exists()
    assert not list(out_dir.glob(".top_poses.sdf.*"))

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    receipt = json.loads((out_dir / "receipt.json").read_text(encoding="utf-8"))
    poses = json.loads((out_dir / "top_poses.json").read_text(encoding="utf-8"))
    assert summary["status"] == "ok"
    assert summary["outputs"]["top_poses_sdf"] is None
    assert summary["sdf_export_error"] == result["sdf_export_error"]
    assert summary["outputs"]["summary"] == "summary.json"
    assert summary["outputs"]["top_poses_json"] == "top_poses.json"
    assert summary["outputs"]["top_poses_pdb"] == "top_poses.pdb"
    assert summary["ranking"]
    assert len(poses["poses"]) == len(summary["ranking"]) == 2
    assert set(receipt) == {
        "run_id",
        "status",
        "inputs_sha256",
        "outputs",
        "elapsed_sec",
        "error",
    }
    assert receipt["status"] == "ok"
    assert "top_poses_sdf" not in receipt["outputs"]
    assert all(isinstance(value, str) for value in receipt["outputs"].values())
    for relative in receipt["outputs"].values():
        assert (out_dir / relative).is_file()
    assert result["receipt"] == receipt
    for name in (
        "summary.json",
        "top_poses.json",
        "top_poses.pdb",
        "receipt.json",
    ):
        assert (out_dir / name).is_file()
        assert (out_dir / name).stat().st_size > 0


def test_sdf_writer_helpers_backward_compat_escaping_and_multi_pose(
    tmp_path: Path,
) -> None:
    system = parse_sdf_v2000(
        LIGAND.read_text(encoding="utf-8"),
        source_id="ethanol_explicit",
        backend="numpy",
    )
    base_text, base_receipt = sdf_v2000_string(system)
    assert base_receipt.format == "sdf_v2000_strict_v1"
    assert base_receipt.limitations == (
        "single_molecule_record",
        "single_coordinate_model",
        "no_periodic_cell",
        "no_data_fields",
        "no_sanitization_or_aromaticity_perception",
    )
    assert base_text.endswith("M  END\n$$$$\n")

    for empty_properties in (None, {}):
        record, receipt = sdf_v2000_record_with_properties(
            system, properties=empty_properties
        )
        assert record == base_text
        assert receipt == base_receipt

    properties = [
        ("Z_TAG", "line1\nline2\\tail"),
        ("A_TAG", True),
        ("B_TAG", False),
        ("N_TAG", None),
        ("F_TAG", 1.2345678901234567),
        ("I_TAG", 7),
    ]
    record, receipt = sdf_v2000_record_with_properties(
        system, title="tagged", properties=properties
    )
    assert receipt.format == "sdf_v2000_sd_record_v1"
    assert receipt.atom_count == base_receipt.atom_count
    assert receipt.bond_count == base_receipt.bond_count
    assert receipt.model_index == 0
    assert "no_periodic_cell" in receipt.limitations
    assert "sd_data_fields_not_parsed_by_strict_engine_v2_sdf_parser" in (
        receipt.limitations
    )
    assert record.index("M  END") < record.index(">  <Z_TAG>")
    assert record.index(">  <I_TAG>") < record.index("$$$$")
    assert (
        record.index(">  <Z_TAG>")
        < record.index(">  <A_TAG>")
        < record.index(">  <B_TAG>")
        < record.index(">  <N_TAG>")
        < record.index(">  <F_TAG>")
        < record.index(">  <I_TAG>")
    )
    assert ">  <Z_TAG>\nline1\\nline2\\\\tail\n\n" in record
    assert ">  <A_TAG>\ntrue\n\n" in record
    assert ">  <B_TAG>\nfalse\n\n" in record
    assert ">  <N_TAG>\nNA\n\n" in record
    assert ">  <F_TAG>\n1.2345678901234567\n\n" in record
    assert ">  <I_TAG>\n7\n\n" in record
    tagged_path = tmp_path / "tagged.sdf"
    tagged_path.write_text(record, encoding="utf-8")
    parsed = list(Chem.SDMolSupplier(str(tagged_path), removeHs=False))
    assert len(parsed) == 1 and parsed[0] is not None
    parsed_props = {name: parsed[0].GetProp(name) for name in parsed[0].GetPropNames()}
    assert parsed_props == {
        "Z_TAG": "line1\\nline2\\\\tail",
        "A_TAG": "true",
        "B_TAG": "false",
        "N_TAG": "NA",
        "F_TAG": "1.2345678901234567",
        "I_TAG": "7",
    }

    with pytest.raises(MolecularWriteError):
        sdf_v2000_record_with_properties(
            system, properties={"BAD\nTAG": "value"}
        )
    with pytest.raises(MolecularWriteError):
        sdf_v2000_record_with_properties(
            system, properties=[("A_TAG", 1), ("A_TAG", 2)]
        )
    with pytest.raises(MolecularWriteError):
        sdf_v2000_record_with_properties(
            system, properties={"F_TAG": float("nan")}
        )

    base_coords = system.coordinates_np[0].copy()
    multi_path = tmp_path / "multi_pose.sdf"
    receipts = write_multi_pose_sdf(
        multi_path,
        system,
        [base_coords, base_coords + np.array([1.0, 0.0, 0.0])],
        titles=["pose-a", "pose-b"],
        properties=[
            {"BETELGEUZE_RANK": 1, "BETELGEUZE_CLAIM_SAFE": False},
            {"BETELGEUZE_RANK": 2, "BETELGEUZE_CLAIM_SAFE": False},
        ],
    )
    assert len(receipts) == 2
    assert all(
        receipt.format == "sdf_v2000_sd_record_v1" for receipt in receipts
    )
    assert not list(tmp_path.glob(f".{multi_path.name}.*"))
    multi_mols = list(Chem.SDMolSupplier(str(multi_path), removeHs=False))
    assert len(multi_mols) == 2
    assert all(mol is not None for mol in multi_mols)
    for index, mol in enumerate(multi_mols):
        assert mol.GetProp("BETELGEUZE_RANK") == str(index + 1)
        assert mol.GetProp("BETELGEUZE_CLAIM_SAFE") == "false"
        expected = base_coords + np.array([float(index), 0.0, 0.0])
        assert float(
            np.max(np.abs(_mol_coordinates(mol) - expected))
        ) < 1.0e-3
