"""Step8 P1 adversarial tests: pH-aware approximate-pKa SMILES preparation."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

from betelgeuze_engine_v2.io import parse_sdf_v2000
from betelgeuze_engine_v2.io.smiles_prep import (
    PKA_ESTIMATES,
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


def _rules(result: dict) -> list[dict]:
    return list(result["protonation_rules_applied"])


def test_pka_ph_aware_aspirin_and_ethylamine_regressions() -> None:
    aspirin = "CC(=O)Oc1ccccc1C(=O)O"
    low = prepare_ligand_from_smiles(
        aspirin, ph=2.0, protonation_policy="ph74_heuristic"
    )
    mid = prepare_ligand_from_smiles(
        aspirin, ph=7.4, protonation_policy="ph74_heuristic"
    )
    high = prepare_ligand_from_smiles(
        aspirin, ph=12.0, protonation_policy="ph74_heuristic"
    )
    for result in (low, mid, high):
        assert result["status"] == "ok", result
        validate_smiles_prep_payload(result)
        assert result["claim_safe"] is False
        assert result["calibrated"] is False
        assert result["scientifically_validated"] is False
    assert low["formal_charge"] == 0
    assert low["protonation_applied"] is False
    assert "carboxylic_acid_deprotonation" not in [
        rule["rule_id"] for rule in _rules(low)
    ]
    for result in (mid, high):
        assert result["formal_charge"] == -1
        assert result["protonation_applied"] is True
        rule = next(
            rule
            for rule in _rules(result)
            if rule["rule_id"] == "carboxylic_acid_deprotonation"
        )
        assert rule["charge_delta"] == -1
        assert rule["pka_estimate"] == pytest.approx(PKA_ESTIMATES["carboxylic_acid"])
        assert rule["ph"] == pytest.approx(result["ph"])
        assert "pH 7.4" not in rule["description"]
        assert f"{result['ph']:.2f}" in rule["description"]
    # Over-protonated carboxylate at pH 2 protonates back to neutral acid.
    anionic_aspirin = prepare_ligand_from_smiles(
        "CC(=O)Oc1ccccc1C(=O)[O-]",
        ph=2.0,
        protonation_policy="ph74_heuristic",
    )
    assert anionic_aspirin["formal_charge"] == 0
    assert anionic_aspirin["protonation_applied"] is True
    assert any(
        rule["rule_id"] == "carboxylic_acid_protonation"
        for rule in _rules(anionic_aspirin)
    )

    amine_low = prepare_ligand_from_smiles(
        "CCN", ph=2.0, protonation_policy="ph74_heuristic"
    )
    amine_mid = prepare_ligand_from_smiles(
        "CCN", ph=7.4, protonation_policy="ph74_heuristic"
    )
    amine_high = prepare_ligand_from_smiles(
        "CCN", ph=12.0, protonation_policy="ph74_heuristic"
    )
    for result in (amine_low, amine_mid):
        assert result["formal_charge"] == 1
        assert result["protonation_applied"] is True
        rule = next(
            rule
            for rule in _rules(result)
            if rule["rule_id"] == "aliphatic_amine_protonation"
        )
        assert rule["charge_delta"] == 1
        assert rule["pka_estimate"] == pytest.approx(PKA_ESTIMATES["aliphatic_amine"])
        assert rule["ph"] == pytest.approx(result["ph"])
        assert "pH 7.4" not in rule["description"]
        assert f"{result['ph']:.2f}" in rule["description"]
    assert amine_high["formal_charge"] == 0
    assert amine_high["protonation_applied"] is False
    assert amine_high["prepared_smiles"] == "CCN"
    # Pre-protonated ammonium at pH 12 deprotonates to neutral amine.
    ammonium = prepare_ligand_from_smiles(
        "CC[NH3+]", ph=12.0, protonation_policy="ph74_heuristic"
    )
    assert ammonium["formal_charge"] == 0
    assert ammonium["protonation_applied"] is True
    assert any(
        rule["rule_id"] == "aliphatic_amine_deprotonation"
        for rule in _rules(ammonium)
    )
    # Pre-protonated ammonium at pH 7.4 remains protonated.
    ammonium_mid = prepare_ligand_from_smiles(
        "CC[NH3+]", ph=7.4, protonation_policy="ph74_heuristic"
    )
    assert ammonium_mid["formal_charge"] == 1
    assert ammonium_mid["protonation_applied"] is False


def test_pka_ph_aware_additional_groups_and_reverse_states() -> None:
    # Guanidine / amidine pKa ~12.5.
    guanidine_low = prepare_ligand_from_smiles(
        "NC(=N)N", ph=7.4, protonation_policy="ph74_heuristic"
    )
    guanidine_high = prepare_ligand_from_smiles(
        "NC(=N)N", ph=13.0, protonation_policy="ph74_heuristic"
    )
    assert guanidine_low["formal_charge"] == 1
    assert "amidine_guanidine_protonation" in [
        rule["rule_id"] for rule in _rules(guanidine_low)
    ]
    assert guanidine_high["formal_charge"] == 0
    protonated_guanidine = prepare_ligand_from_smiles(
        "NC(N)=[NH2+]", ph=13.0, protonation_policy="ph74_heuristic"
    )
    assert protonated_guanidine["formal_charge"] == 0
    assert "amidine_guanidine_deprotonation" in [
        rule["rule_id"] for rule in _rules(protonated_guanidine)
    ]
    # Phosphate/phosphonate stepwise pKa 2.1/7.2 (max -2).
    for ph, expected_charge, expected_rule in (
        (2.0, 0, None),
        (3.0, -1, "phosphate_phosphonate_deprotonation"),
        (7.4, -2, "phosphate_phosphonate_deprotonation"),
        (12.0, -2, "phosphate_phosphonate_deprotonation"),
    ):
        result = prepare_ligand_from_smiles(
            "OP(=O)(O)O", ph=ph, protonation_policy="ph74_heuristic"
        )
        assert result["formal_charge"] == expected_charge
        if expected_rule is None:
            assert result["protonation_applied"] is False
        else:
            assert expected_rule in [rule["rule_id"] for rule in _rules(result)]
    fully_anionic_phosphate = prepare_ligand_from_smiles(
        "OP(=O)([O-])[O-]", ph=2.0, protonation_policy="ph74_heuristic"
    )
    assert fully_anionic_phosphate["formal_charge"] == 0
    assert "phosphate_phosphonate_protonation" in [
        rule["rule_id"] for rule in _rules(fully_anionic_phosphate)
    ]
    # Sulfonylurea pKa ~5.5; sulfonamide ~10 (optional implementation).
    for result in (
        prepare_ligand_from_smiles(
            "CS(=O)(=O)NC(=O)N", ph=7.4, protonation_policy="ph74_heuristic"
        ),
    ):
        assert result["formal_charge"] == -1
        assert "sulfonylurea_deprotonation" in [
            rule["rule_id"] for rule in _rules(result)
        ]
    neutral_sulfonylurea = prepare_ligand_from_smiles(
        "CS(=O)(=O)NC(=O)N", ph=4.0, protonation_policy="ph74_heuristic"
    )
    assert neutral_sulfonylurea["formal_charge"] == 0
    sulfonamide_mid = prepare_ligand_from_smiles(
        "CS(=O)(=O)N", ph=7.4, protonation_policy="ph74_heuristic"
    )
    sulfonamide_high = prepare_ligand_from_smiles(
        "CS(=O)(=O)N", ph=12.0, protonation_policy="ph74_heuristic"
    )
    assert sulfonamide_mid["formal_charge"] == 0
    assert sulfonamide_high["formal_charge"] == -1
    assert "sulfonamide_deprotonation" in [
        rule["rule_id"] for rule in _rules(sulfonamide_high)
    ]
    # Pyridine/imidazole pKa ~5.2/~6.95.
    pyridine_low = prepare_ligand_from_smiles(
        "c1ccncc1", ph=2.0, protonation_policy="ph74_heuristic"
    )
    pyridine_mid = prepare_ligand_from_smiles(
        "c1ccncc1", ph=7.4, protonation_policy="ph74_heuristic"
    )
    imidazole_low = prepare_ligand_from_smiles(
        "c1cn[nH]c1", ph=2.0, protonation_policy="ph74_heuristic"
    )
    imidazole_mid = prepare_ligand_from_smiles(
        "c1cn[nH]c1", ph=7.4, protonation_policy="ph74_heuristic"
    )
    assert pyridine_low["formal_charge"] == 1
    assert "pyridine_protonation" in [
        rule["rule_id"] for rule in _rules(pyridine_low)
    ]
    assert pyridine_mid["formal_charge"] == 0
    assert "pyridine_ph74_neutral_policy" in [
        rule["rule_id"] for rule in _rules(pyridine_mid)
    ]
    assert imidazole_low["formal_charge"] == 1
    assert "imidazole_protonation" in [
        rule["rule_id"] for rule in _rules(imidazole_low)
    ]
    assert imidazole_mid["formal_charge"] == 0
    assert "imidazole_ph74_neutral_policy" in [
        rule["rule_id"] for rule in _rules(imidazole_mid)
    ]
    protonated_pyridine = prepare_ligand_from_smiles(
        "c1cc[nH+]cc1", ph=7.4, protonation_policy="ph74_heuristic"
    )
    assert protonated_pyridine["formal_charge"] == 0
    assert "pyridine_deprotonation" in [
        rule["rule_id"] for rule in _rules(protonated_pyridine)
    ]
    # Phenol/thiol optional pKa ~10.
    for smiles, rule_id in (
        ("Oc1ccccc1", "phenol_deprotonation"),
        ("Sc1ccccc1", "thiol_deprotonation"),
    ):
        mid = prepare_ligand_from_smiles(
            smiles, ph=7.4, protonation_policy="ph74_heuristic"
        )
        high = prepare_ligand_from_smiles(
            smiles, ph=12.0, protonation_policy="ph74_heuristic"
        )
        assert mid["formal_charge"] == 0
        assert high["formal_charge"] == -1
        assert rule_id in [rule["rule_id"] for rule in _rules(high)]
    for result in (
        pyridine_low,
        pyridine_mid,
        imidazole_low,
        imidazole_mid,
        sulfonamide_high,
        guanidine_low,
    ):
        for rule in _rules(result):
            assert "pH 7.4" not in rule["description"]


def test_ph_arguments_any_finite_range_determinism_off_and_errors() -> None:
    for ph in (0.0, 2.0, 2.5, 7.4, 12.0, 14.0):
        result = prepare_ligand_from_smiles(
            "CCN", ph=ph, protonation_policy="ph74_heuristic"
        )
        assert result["status"] == "ok", result
        assert result["ph"] == pytest.approx(ph)
        assert result["protonation_policy"] == "ph74_heuristic"
        validate_smiles_prep_payload(result)
        parse_sdf_v2000(result["sdf_text"], backend="numpy")
    # Determinism at low pH (charged) and high pH (neutral), including SDF.
    low_a = prepare_ligand_from_smiles(
        "CCN", ph=2.0, protonation_policy="ph74_heuristic", seed=2026
    )
    low_b = prepare_ligand_from_smiles(
        "CCN", ph=2.0, protonation_policy="ph74_heuristic", seed=2026
    )
    high_a = prepare_ligand_from_smiles(
        "CCN", ph=12.0, protonation_policy="ph74_heuristic", seed=2026
    )
    high_b = prepare_ligand_from_smiles(
        "CCN", ph=12.0, protonation_policy="ph74_heuristic", seed=2026
    )
    assert low_a["sdf_text"] == low_b["sdf_text"]
    assert low_a["fingerprint_sha256"] == low_b["fingerprint_sha256"]
    assert high_a["sdf_text"] == high_b["sdf_text"]
    assert high_a["fingerprint_sha256"] == high_b["fingerprint_sha256"]
    assert low_a["formal_charge"] == 1
    assert high_a["formal_charge"] == 0
    assert low_a["sdf_text"] != high_a["sdf_text"]
    # Off policy ignores pH but echoes it and applies no transformations.
    off = prepare_ligand_from_smiles(
        "CC[NH3+]", ph=2.0, protonation_policy="off"
    )
    assert off["status"] == "ok"
    assert off["ph"] == 2.0
    assert off["formal_charge"] == 1
    assert off["protonation_applied"] is False
    assert off["protonation_rules_applied"] == []
    off_high = prepare_ligand_from_smiles(
        "CC[NH3+]", ph=12.0, protonation_policy="off"
    )
    assert off_high["formal_charge"] == 1
    assert off_high["protonation_rules_applied"] == []
    # Invalid args ValueError; invalid SMILES fail closed stable codes.
    for bad_ph in (-0.01, 14.01, float("nan"), float("inf"), "7.4", True):
        with pytest.raises(ValueError, match="ph must be a finite number in \\[0, 14\\]"):
            prepare_ligand_from_smiles("CCO", ph=bad_ph)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unsupported protonation_policy"):
        prepare_ligand_from_smiles("CCO", protonation_policy="invalid")
    bad = prepare_ligand_from_smiles(
        "not a smiles", ph=2.0, protonation_policy="ph74_heuristic"
    )
    assert bad["status"] == "failed"
    assert bad["error_code"] == "rdkit_parse_failed"
    empty = prepare_ligand_from_smiles(
        "   ", ph=12.0, protonation_policy="ph74_heuristic"
    )
    assert empty["status"] == "failed"
    assert empty["error_code"] == "empty_smiles"


def test_cli_ph_aware_smiles_regression_values(tmp_path: Path) -> None:
    script = textwrap.dedent(
        """
        import io, json, sys
        sys.modules["torch"] = None
        from betelgeuze_app.cli import _run_dock
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        rc = _run_dock(sys.argv[1:])
        sys.stdout = old
        print(json.dumps({
            "rc": rc,
            "payload": json.loads(buf.getvalue()),
            "torch_entry": repr(sys.modules.get("torch")),
        }))
        """
    )
    cases = (
        ("CC(=O)Oc1ccccc1C(=O)O", "2.0", 0, False, None),
        ("CC(=O)Oc1ccccc1C(=O)O", "7.4", -1, True, "carboxylic_acid_deprotonation"),
        ("CC(=O)Oc1ccccc1C(=O)O", "12.0", -1, True, "carboxylic_acid_deprotonation"),
        ("CCN", "2.0", 1, True, "aliphatic_amine_protonation"),
        ("CCN", "7.4", 1, True, "aliphatic_amine_protonation"),
        ("CCN", "12.0", 0, False, None),
    )
    for index, (smiles, ph, expected_charge, applied, rule_id) in enumerate(cases):
        out_dir = tmp_path / f"cli_{index}_{ph.replace('.', '_')}"
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                script,
                "--receptor",
                str(RECEPTOR),
                "--smiles",
                smiles,
                "--ph",
                ph,
                "--protonation-policy",
                "ph74_heuristic",
                "--out-dir",
                str(out_dir),
                "--top-k",
                "1",
                "--no-refine",
                "--conformers",
                "1",
                "--ils-exhaustiveness",
                "2",
                "--ils-n-polish",
                "4",
                "--ils-thread-count",
                "1",
            ],
            cwd=ROOT,
            env=PROBE_ENV,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert completed.returncode == 0, completed.stderr[-2000:]
        result = json.loads(completed.stdout.strip().splitlines()[-1])
        assert result["rc"] == 0
        assert result["torch_entry"] == "None"
        payload = result["payload"]
        assert payload["status"] == "ok", payload
        assert payload["claim_safe"] is False
        preparation = payload["preparation"]
        assert preparation["status"] == "ok"
        assert preparation["ph"] == pytest.approx(float(ph))
        assert preparation["protonation_policy"] == "ph74_heuristic"
        assert preparation["formal_charge"] == expected_charge
        assert preparation["protonation_applied"] is applied
        assert preparation["claim_safe"] is False
        rules = preparation["protonation_rules_applied"]
        if rule_id is not None:
            rule = next(rule for rule in rules if rule["rule_id"] == rule_id)
            assert rule["ph"] == pytest.approx(float(ph))
            assert "pH 7.4" not in rule["description"]
        prepared = out_dir / "prepared_ligand.sdf"
        assert prepared.is_file()
        parse_sdf_v2000(prepared.read_text(encoding="utf-8"), backend="numpy")


def test_cli_help_describes_ph_aware_approximate_pka_heuristic() -> None:
    from betelgeuze_app.cli import _dock_parser

    help_text = _dock_parser().format_help()
    assert "--ph" in help_text
    assert "ph74_heuristic" in help_text
    assert "pH-aware" in help_text
    assert "approximate-pKa" in help_text
    assert "bounded pH 7.4 heuristic" not in help_text


def test_heterocycle_and_polybasic_ph_truth_table() -> None:
    """Regression guard against poly-nitrogen heterocycle over-protonation
    (tetrazole/triazole/adenine/caffeine/pyrimidine) and proximal diamine
    second-pKa depression (piperazine) + aniline + tetrazole deprotonation.
    """
    truth_table = (
        ("tetrazole", "c1nn[nH]n1", {2.0: 0, 5.0: -1, 7.4: -1, 12.0: -1}),
        ("losartan_core", "Cc1ccccc1-c1nn[nH]n1", {2.0: 0, 5.0: -1, 7.4: -1, 12.0: -1}),
        ("tetrazolate_input", "c1nn[n-]n1", {2.0: 0, 5.0: -1, 7.4: -1, 12.0: -1}),
        ("124_triazole", "c1nc[nH]n1", {2.0: 0, 5.0: 0, 7.4: 0, 12.0: 0}),
        ("adenine", "Nc1ncnc2[nH]cnc12", {2.0: 1, 5.0: 0, 7.4: 0, 12.0: 0}),
        ("caffeine", "Cn1c(=O)c2c(ncn2C)n(C)c1=O", {2.0: 0, 5.0: 0, 7.4: 0, 12.0: 0}),
        ("pyrimidine", "c1cncnc1", {2.0: 0, 5.0: 0, 7.4: 0, 12.0: 0}),
        ("imidazole", "c1c[nH]cn1", {2.0: 1, 5.0: 1, 7.4: 0, 12.0: 0}),
        ("pyrazole", "c1cn[nH]c1", {2.0: 1, 5.0: 0, 7.4: 0, 12.0: 0}),
        ("piperazine", "C1CNCCN1", {2.0: 2, 5.0: 2, 7.4: 1, 12.0: 0}),
        ("piperazine_dication_input", "C1C[NH2+]CC[NH2+]1", {2.0: 2, 5.0: 2, 7.4: 1, 12.0: 0}),
        ("aniline", "Nc1ccccc1", {2.0: 1, 5.0: 0, 7.4: 0, 12.0: 0}),
        ("anilinium_input", "[NH3+]c1ccccc1", {2.0: 1, 5.0: 0, 7.4: 0, 12.0: 0}),
        ("glycine", "NCC(=O)O", {2.0: 1, 5.0: 0, 7.4: 0, 12.0: -1}),
    )
    for label, smiles, expected_by_ph in truth_table:
        for ph, expected_charge in expected_by_ph.items():
            result = prepare_ligand_from_smiles(
                smiles, ph=ph, protonation_policy="ph74_heuristic", seed=2026
            )
            assert result["status"] == "ok", f"{label} @ pH {ph}: {result}"
            assert result["formal_charge"] == expected_charge, (
                f"{label} @ pH {ph}: got {result['formal_charge']} "
                f"({result['prepared_smiles']}), expected {expected_charge}"
            )
            validate_smiles_prep_payload(result)
            parse_sdf_v2000(result["sdf_text"], backend="numpy")
            assert result["claim_safe"] is False
            for rule in _rules(result):
                assert "pH 7.4" not in rule["description"]
