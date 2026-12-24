"""Step 7 Track A SMILES/pH7.4 preparation tests (zero-torch RDKit only)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import numpy as np
import pytest
from rdkit import Chem

from betelgeuze_engine_v2.io import parse_sdf_v2000
from betelgeuze_engine_v2.io.smiles_prep import (
    PKA_APPROXIMATION_NOTE,
    SmilesPreparationError,
    prepare_ligand_from_smiles,
    validate_smiles_prep_payload,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR = FIXTURES / "asg_heavy.pdb"
PROBE_ENV = {
    **os.environ,
    "OMP_NUM_THREADS": "2",
    "OPENBLAS_NUM_THREADS": "2",
    "MKL_NUM_THREADS": "2",
    "RAYON_NUM_THREADS": "2",
    "PYTHONDONTWRITEBYTECODE": "1",
}


def _rule_ids(result: dict) -> list[str]:
    return [str(rule["rule_id"]) for rule in result["protonation_rules_applied"]]


def test_zero_torch_import_and_prepare_with_strict_sdf() -> None:
    probe = textwrap.dedent(
        """
        import json, sys
        from pathlib import Path
        sys.modules["torch"] = None
        from betelgeuze_engine_v2.io.smiles_prep import (
            prepare_ligand_from_smiles,
        )
        from betelgeuze_engine_v2.io import parse_sdf_v2000
        from rdkit import Chem
        result = prepare_ligand_from_smiles(
            "CCO", ph=7.4, protonation_policy="ph74_heuristic", seed=2026
        )
        assert sys.modules.get("torch") is None
        assert result["status"] == "ok", result
        assert result["sdf_text"].split("M  END")[1].strip() == "$$$$"
        assert "{" not in result["sdf_text"].split("M  END")[1]
        assert ">" not in result["sdf_text"].split("M  END")[1]
        system = parse_sdf_v2000(result["sdf_text"], backend="numpy")
        mol = Chem.MolFromMolBlock(
            result["sdf_text"].split("$$$$")[0],
            removeHs=False,
            sanitize=True,
        )
        assert system.atom_count == mol.GetNumAtoms()
        assert sum(1 for a in mol.GetAtoms() if a.GetAtomicNum() == 1) == 6
        print(json.dumps({
            "status": result["status"],
            "strict_atoms": system.atom_count,
            "rdkit_atoms": mol.GetNumAtoms(),
            "torch_entry": sys.modules.get("torch"),
        }))
        """
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env=PROBE_ENV,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["status"] == "ok"
    assert info["torch_entry"] is None
    assert info["strict_atoms"] == info["rdkit_atoms"] == 9


def test_payload_contract_flags_determinism_and_sdf_reparse() -> None:
    result = prepare_ligand_from_smiles(
        "C[C@H](N)C(=O)O",
        ph=7.4,
        protonation_policy="ph74_heuristic",
        seed=2026,
    )
    required = {
        "status",
        "error_code",
        "error",
        "input_smiles",
        "canonical_smiles",
        "prepared_smiles",
        "protonation_policy",
        "ph",
        "protonation_applied",
        "protonation_rules_applied",
        "formal_charge",
        "stereochemistry_status",
        "stereo_warnings",
        "salt_stripped",
        "salt_fragment_removed",
        "tautomer_normalized",
        "conformer_method",
        "sdf_text",
        "sdf_filename",
        "heavy_atoms",
        "rotatable_bonds",
        "seed",
        "fingerprint_sha256",
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "pka_approximation_note",
    }
    assert required.issubset(result)
    assert result["status"] == "ok"
    assert result["error_code"] is None and result["error"] is None
    assert result["claim_safe"] is False
    assert result["calibrated"] is False
    assert result["scientifically_validated"] is False
    assert result["pka_approximation_note"] == PKA_APPROXIMATION_NOTE
    assert result["sdf_filename"] == "prepared_ligand.sdf"
    assert result["ph"] == pytest.approx(7.4)
    assert result["seed"] == 2026
    assert result["formal_charge"] == 0
    assert result["heavy_atoms"] == 6
    assert result["rotatable_bonds"] >= 1
    assert len(result["fingerprint_sha256"]) == 64
    validate_smiles_prep_payload(result)
    assert json.loads(json.dumps(result))["status"] == "ok"
    # Pure V2000 record: no SD data fields after M  END.
    after_end = result["sdf_text"].split("M  END", 1)[1]
    assert after_end.strip() == "$$$$"
    assert ">  <" not in result["sdf_text"]
    # RDKit reparse with explicit Hs and 3D finite coordinates.
    mol = Chem.MolFromMolBlock(
        result["sdf_text"].split("$$$$")[0], removeHs=False, sanitize=True
    )
    assert mol is not None
    assert mol.GetNumAtoms() == result["heavy_atoms"] + sum(
        1 for atom in mol.GetAtoms() if atom.GetAtomicNum() == 1
    )
    assert sum(1 for atom in mol.GetAtoms() if atom.GetAtomicNum() == 1) > 0
    assert Chem.GetFormalCharge(mol) == result["formal_charge"]
    conformer = mol.GetConformer()
    coordinates = np.asarray(
        [
            list(conformer.GetAtomPosition(index))
            for index in range(mol.GetNumAtoms())
        ],
        dtype=np.float64,
    )
    assert bool(np.isfinite(coordinates).all())
    assert float(np.ptp(coordinates, axis=0).max()) > 0.1
    # Strict parser compatibility (pure V2000, explicit H, formal charge).
    system = parse_sdf_v2000(result["sdf_text"], backend="numpy")
    assert system.atom_count == mol.GetNumAtoms()
    assert sum(atom.formal_charge for atom in system.atoms) == result["formal_charge"]
    # Deterministic repeated calls.
    repeated = prepare_ligand_from_smiles(
        "C[C@H](N)C(=O)O",
        ph=7.4,
        protonation_policy="ph74_heuristic",
        seed=2026,
    )
    assert repeated["sdf_text"] == result["sdf_text"]
    assert repeated["fingerprint_sha256"] == result["fingerprint_sha256"]
    assert repeated["prepared_smiles"] == result["prepared_smiles"]
    assert repeated["protonation_rules_applied"] == result["protonation_rules_applied"]


def test_ph74_heuristic_rules_cover_required_chemistries() -> None:
    # Carboxylic acid -> carboxylate
    aspirin = prepare_ligand_from_smiles(
        "CC(=O)Oc1ccccc1C(=O)O",
        protonation_policy="ph74_heuristic",
    )
    assert aspirin["status"] == "ok"
    assert aspirin["formal_charge"] == -1
    assert aspirin["protonation_applied"] is True
    assert "carboxylic_acid_deprotonation" in _rule_ids(aspirin)
    assert any(
        rule["rule_id"] == "carboxylic_acid_deprotonation"
        and rule["charge_delta"] == -1
        and rule["atom_indices"]
        and rule["smarts"]
        for rule in aspirin["protonation_rules_applied"]
    )
    # Aliphatic amine -> ammonium
    amine = prepare_ligand_from_smiles("CCN", protonation_policy="ph74_heuristic")
    assert amine["formal_charge"] == 1
    assert "aliphatic_amine_protonation" in _rule_ids(amine)
    assert any(
        rule["charge_delta"] == 1 for rule in amine["protonation_rules_applied"]
    )
    # Amidine / guanidine -> protonated
    guanidine = prepare_ligand_from_smiles(
        "NC(=N)N", protonation_policy="ph74_heuristic"
    )
    assert guanidine["formal_charge"] == 1
    assert "amidine_guanidine_protonation" in _rule_ids(guanidine)
    # Phosphate / phosphonate deprotonation
    phosphate = prepare_ligand_from_smiles(
        "OP(=O)(O)O", protonation_policy="ph74_heuristic"
    )
    assert phosphate["formal_charge"] == -2
    assert "phosphate_phosphonate_deprotonation" in _rule_ids(phosphate)
    # Sulfonylurea acidic N-H -> deprotonated; sulfonamide remains neutral
    sulfonylurea = prepare_ligand_from_smiles(
        "CS(=O)(=O)NC(=O)N", protonation_policy="ph74_heuristic"
    )
    assert sulfonylurea["formal_charge"] == -1
    assert "sulfonylurea_deprotonation" in _rule_ids(sulfonylurea)
    sulfonamide = prepare_ligand_from_smiles(
        "CS(=O)(=O)N", protonation_policy="ph74_heuristic"
    )
    assert sulfonamide["formal_charge"] == 0
    # Aromatic pyridine/imidazole rules are recorded; neutral at pH 7.4 policy.
    pyridine = prepare_ligand_from_smiles(
        "c1ccncc1", protonation_policy="ph74_heuristic"
    )
    imidazole = prepare_ligand_from_smiles(
        "c1cn[nH]c1", protonation_policy="ph74_heuristic"
    )
    assert pyridine["formal_charge"] == 0
    assert imidazole["formal_charge"] == 0
    assert "pyridine_ph74_neutral_policy" in _rule_ids(pyridine)
    assert "imidazole_ph74_neutral_policy" in _rule_ids(imidazole)
    assert pyridine["protonation_applied"] is False
    assert imidazole["protonation_applied"] is False
    # Phenol/thiol remain neutral (not justified as deprotonated at pH 7.4).
    phenol = prepare_ligand_from_smiles(
        "Oc1ccccc1", protonation_policy="ph74_heuristic"
    )
    thiol = prepare_ligand_from_smiles(
        "Sc1ccccc1", protonation_policy="ph74_heuristic"
    )
    assert phenol["formal_charge"] == 0
    assert thiol["formal_charge"] == 0
    for result in (
        aspirin,
        amine,
        guanidine,
        phosphate,
        sulfonylurea,
        sulfonamide,
        pyridine,
        imidazole,
        phenol,
        thiol,
    ):
        validate_smiles_prep_payload(result)
        assert result["claim_safe"] is False


def test_off_preserves_input_ionization_and_salt_strip_and_tautomer() -> None:
    carboxylate_off = prepare_ligand_from_smiles(
        "CC(=O)[O-]", protonation_policy="off"
    )
    assert carboxylate_off["status"] == "ok"
    assert carboxylate_off["formal_charge"] == -1
    assert carboxylate_off["protonation_applied"] is False
    assert carboxylate_off["protonation_rules_applied"] == []
    assert carboxylate_off["canonical_smiles"] == carboxylate_off["prepared_smiles"]
    ammonium_off = prepare_ligand_from_smiles(
        "CC[NH3+]", protonation_policy="off"
    )
    assert ammonium_off["formal_charge"] == 1
    assert ammonium_off["protonation_rules_applied"] == []
    # Salt stripping: largest organic fragment, deterministic removed fragment.
    salt = prepare_ligand_from_smiles(
        "CC(=O)[O-].[Na+]", protonation_policy="off"
    )
    assert salt["status"] == "ok"
    assert salt["salt_stripped"] is True
    assert salt["salt_fragment_removed"] is not None
    assert "Na" in salt["salt_fragment_removed"]
    assert salt["formal_charge"] == 0
    multi = prepare_ligand_from_smiles(
        "c1ccccc1.[Cl-].[Na+]", protonation_policy="off"
    )
    assert multi["status"] == "ok"
    assert multi["salt_stripped"] is True
    assert "." in multi["salt_fragment_removed"]
    # Deterministic tautomer canonicalization: keto/enol converge.
    keto = prepare_ligand_from_smiles("CC(=O)C", protonation_policy="off")
    enol = prepare_ligand_from_smiles("C=C(O)C", protonation_policy="off")
    assert keto["status"] == enol["status"] == "ok"
    assert keto["prepared_smiles"] == enol["prepared_smiles"]
    assert keto["canonical_smiles"] == enol["canonical_smiles"]
    assert enol["tautomer_normalized"] is True


def test_stereochemistry_warning_and_specified_preservation() -> None:
    unspecified = prepare_ligand_from_smiles(
        "CC(N)C(=O)O", protonation_policy="ph74_heuristic"
    )
    assert unspecified["status"] == "ok"
    assert unspecified["stereochemistry_status"] == "unspecified_warning"
    assert unspecified["stereo_warnings"]
    specified = prepare_ligand_from_smiles(
        "C[C@H](N)C(=O)O", protonation_policy="ph74_heuristic"
    )
    assert specified["status"] == "ok"
    assert specified["stereochemistry_status"] == "specified"
    assert specified["stereo_warnings"] == []
    # Unspecified double bond stereo also warns; specified double bond does not.
    unspecified_alkene = prepare_ligand_from_smiles(
        "CC=CC", protonation_policy="off"
    )
    specified_alkene = prepare_ligand_from_smiles(
        "C/C=C/C", protonation_policy="off"
    )
    assert unspecified_alkene["stereochemistry_status"] == "unspecified_warning"
    assert unspecified_alkene["stereo_warnings"]
    assert specified_alkene["stereochemistry_status"] == "specified"
    assert specified_alkene["stereo_warnings"] == []
    achiral = prepare_ligand_from_smiles("CCO", protonation_policy="off")
    assert achiral["stereochemistry_status"] == "no_stereo_centers"
    assert achiral["stereo_warnings"] == []


def test_invalid_inputs_fail_closed_with_stable_codes() -> None:
    invalid_smiles = prepare_ligand_from_smiles(
        "this is not a smiles", protonation_policy="off"
    )
    assert invalid_smiles["status"] == "failed"
    assert invalid_smiles["error_code"] == "rdkit_parse_failed"
    assert invalid_smiles["sdf_text"] is None
    assert invalid_smiles["claim_safe"] is False
    assert invalid_smiles["calibrated"] is False
    assert invalid_smiles["scientifically_validated"] is False
    empty = prepare_ligand_from_smiles("   ", protonation_policy="off")
    assert empty["status"] == "failed"
    assert empty["error_code"] == "empty_smiles"
    inorganic_salt = prepare_ligand_from_smiles(
        "[Na+].[Cl-]", protonation_policy="off"
    )
    assert inorganic_salt["status"] == "failed"
    assert inorganic_salt["error_code"] == "salt_strip_failed"
    with pytest.raises(ValueError):
        prepare_ligand_from_smiles(123)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        prepare_ligand_from_smiles("CCO", protonation_policy="invalid")
    with pytest.raises(ValueError):
        prepare_ligand_from_smiles("CCO", ph=-0.1)
    with pytest.raises(ValueError):
        prepare_ligand_from_smiles("CCO", ph=float("nan"))
    with pytest.raises(ValueError):
        prepare_ligand_from_smiles("CCO", seed=-1)
    assert issubclass(SmilesPreparationError, ValueError)


def test_prepared_sdf_runs_through_pipeline_under_blocked_torch(
    tmp_path: Path,
) -> None:
    probe = textwrap.dedent(
        """
        import sys, json
        from pathlib import Path
        sys.modules["torch"] = None
        from betelgeuze_engine_v2.io.smiles_prep import (
            prepare_ligand_from_smiles,
        )
        from betelgeuze_app.docking_pipeline import run_docking_pipeline
        from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config
        receptor, out_root = map(Path, sys.argv[1:3])
        prep = prepare_ligand_from_smiles(
            "CCO", ph=7.4, protonation_policy="ph74_heuristic", seed=2026
        )
        assert prep["status"] == "ok", prep
        assert sys.modules.get("torch") is None
        ligand_sdf = out_root / "prepared_ligand.sdf"
        ligand_sdf.write_text(prep["sdf_text"], encoding="utf-8")
        result = run_docking_pipeline(
            receptor,
            ligand_sdf,
            out_root / "dock_out",
            pocket={"center": [0.0, 0.0, 0.0], "size": [10.0, 10.0, 10.0]},
            top_k=2,
            refine=False,
            scorer_version="v2",
            scorer_v2_config=ScorerV2Config(),
            search_engine="ils",
            ils_exhaustiveness=4,
            ils_mc_steps=0,
            ils_n_polish=8,
            ils_thread_count=4,
            ils_grid_spacing=0.30,
            rescorer_r2_enabled=True,
            rescorer_r2_model="default",
            rescorer_r3_model="r35",
        )
        assert sys.modules.get("torch") is None, "torch imported in pipeline"
        assert result["status"] == "ok", result.get("error")
        assert result["claim_safe"] is False
        assert Path(result["top_poses_sdf_path"]).is_file()
        print(json.dumps({
            "status": result["status"],
            "torch_entry": sys.modules.get("torch"),
            "top_poses_sdf": str(result["top_poses_sdf_path"]),
        }))
        """
    )
    out_root = tmp_path / "p3_integration"
    out_root.mkdir()
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            probe,
            str(RECEPTOR),
            str(out_root),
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
    assert info["torch_entry"] is None
    assert Path(info["top_poses_sdf"]).is_file()
