"""Unit tests for Step 10 Wave 10A w1 helpers, metrics, and evidence invariants."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import step10_waveA_common as common  # noqa: E402
import step10_waveA_casf2016_baseline as casf_baseline  # noqa: E402
import step10_waveA_lit_pcba_uncapped as lit  # noqa: E402
import step10_waveA_ranking_gap_audit as gap_audit  # noqa: E402

EVIDENCE = ROOT / "benchmarks" / "docking_search_v2" / "evidence"


def test_sha256_text_known_vector() -> None:
    assert common.sha256_text("abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_pearson_spearman_kendall_and_calibration() -> None:
    x = [1.0, 2.0, 3.0, 4.0]
    y = [2.0, 4.0, 6.0, 8.0]
    assert common.pearson_r(x, y) == pytest.approx(1.0)
    assert common.spearman_r(x, y) == pytest.approx(1.0)
    assert common.kendall_tau_b(x, y) == pytest.approx(1.0)
    assert common.pearson_r([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]) is None
    calib = common.linear_calibration_metrics(x, y)
    assert calib["n"] == 4
    assert calib["slope"] == pytest.approx(2.0)
    assert calib["intercept"] == pytest.approx(0.0)
    assert calib["rmse"] == pytest.approx(0.0)
    assert calib["sd"] == pytest.approx(0.0)
    # Tie-aware average ranks
    assert common.rankdata([10.0, 20.0, 20.0, 30.0]).tolist() == [1.0, 2.5, 2.5, 4.0]
    assert common.kendall_tau_b([1.0, 2.0], [2.0, 1.0]) == pytest.approx(-1.0)


def test_mcnemar_exact_and_rate_stats() -> None:
    result = common.mcnemar_exact_test(
        [True, True, False, False],
        [False, True, True, False],
    )
    assert result["n_paired"] == 4
    assert result["discordant_first_only"] == 1
    assert result["discordant_second_only"] == 1
    assert result["p_value"] == pytest.approx(1.0)
    block = common.rate_block(3, 4)
    assert block["pct"] == pytest.approx(75.0)
    stats = common.stats_block([1.0, 2.0, 3.0, 4.0])
    assert stats["n"] == 4
    assert stats["median"] == pytest.approx(2.5)
    assert stats["mean"] == pytest.approx(2.5)


def test_vs_enrichment_metric_definitions() -> None:
    rows = [
        {"ligand_id": "a", "is_binder": 1, "score": -10.0},
        {"ligand_id": "b", "is_binder": 0, "score": -9.0},
        {"ligand_id": "c", "is_binder": 0, "score": -8.0},
        {"ligand_id": "d", "is_binder": 0, "score": -7.0},
    ]
    metrics = lit.compute_metrics(rows)
    assert metrics["n_total"] == 4
    assert metrics["n_active"] == 1
    assert metrics["ef1"] == pytest.approx(4.0)
    assert metrics["ef5"] == pytest.approx(4.0)
    assert metrics["roc_auc"] == pytest.approx(1.0)
    assert metrics["pr_auc"] == pytest.approx(1.0)
    assert metrics["bedroc_80_5"] == pytest.approx(1.0)
    assert metrics["top1_is_binder"] is True
    reverse = [
        {"ligand_id": "a", "is_binder": 0, "score": -10.0},
        {"ligand_id": "b", "is_binder": 0, "score": -9.0},
        {"ligand_id": "c", "is_binder": 0, "score": -8.0},
        {"ligand_id": "d", "is_binder": 1, "score": -7.0},
    ]
    rev = lit.compute_metrics(reverse)
    assert rev["ef1"] == pytest.approx(0.0)
    assert rev["roc_auc"] == pytest.approx(0.0)
    assert rev["pr_auc"] == pytest.approx(0.25)
    # Ties broken by ligand_id ascending deterministically
    tied = [
        {"ligand_id": "z", "is_binder": 1, "score": -5.0},
        {"ligand_id": "a", "is_binder": 0, "score": -5.0},
    ]
    tied_metrics = lit.compute_metrics(tied)
    assert tied_metrics["top1_ligand_id"] == "a"
    assert tied_metrics["ef1"] == pytest.approx(0.0)


def test_propensity_and_rigid_transform_determinism() -> None:
    coords = [
        {"receptor_pdb": "/nonexistent/receptor.pdb", "crystal_sdf": "/nonexistent/x.sdf"}
    ]
    features = gap_audit._case_struct_features(coords[0])
    assert features["structure_available"] is False
    assert features["metal_pocket"] is None
    assert features["polar_or_water_pocket"] is None
    assert features["hydrophobic_aromatic_misorientation"] is None


def test_metal_and_polar_feature_definition(tmp_path: Path) -> None:
    Chem, _, _ = common.load_rdkit()
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("CCCC"))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    conf = mol.GetConformer()
    # Translate molecule so heavy atoms are around origin
    coords = conf.GetPositions()
    center = coords.mean(axis=0)
    for idx in range(mol.GetNumAtoms()):
        pos = conf.GetAtomPosition(idx)
        conf.SetAtomPosition(
            idx,
            (
                float(pos.x - center[0]),
                float(pos.y - center[1]),
                float(pos.z - center[2]),
            ),
        )
    crystal = tmp_path / "crystal.sdf"
    writer = Chem.SDWriter(str(crystal))
    writer.write(mol)
    writer.close()
    receptor = tmp_path / "receptor.pdb"
    lines = [
        "ATOM      1  CB  ALA A   1       0.000   0.000   4.000  1.00  0.00           C",
        "ATOM      2  OG  SER A   2       0.000   3.000   0.000  1.00  0.00           O",
        "HETATM    3 ZN    ZN A 301       0.000   0.000   2.000  1.00  0.00          ZN",
        "END",
    ]
    receptor.write_text("\n".join(lines) + "\n", encoding="utf-8")
    features = gap_audit._case_struct_features(
        {"receptor_pdb": str(receptor), "crystal_sdf": str(crystal)}
    )
    assert features["structure_available"] is True
    assert features["metal_pocket"] is True
    assert features["metal_ligand_min_distance_angstrom"] <= 4.0


def test_pocket_and_ranking_report_structure() -> None:
    # Simple all-same-distance coords produce stable pocket vectors
    heavy = __import__("numpy").asarray(
        [[0.0, 0.0, 0.0], [2.0, 4.0, 6.0]], dtype=float
    )
    pocket = common.pocket_from_heavy_coords(heavy, padding=8.0, min_size=18.0)
    assert pocket["center"] == [1.0, 2.0, 3.0]
    assert pocket["size"] == [18.0, 20.0, 22.0]
    score_rows = {
        "a": {"affinity": 5.0, "B0": -8.0, "R3.5-MC-B0": -8.0, "smina": -9.0},
        "b": {"affinity": 7.0, "B0": -10.0, "R3.5-MC-B0": -10.0, "smina": -11.0},
        "c": {"affinity": 6.0, "B0": -9.0, "R3.5-MC-B0": -9.0, "smina": -10.0},
    }
    groups = [{"members": ["a", "b", "c"], "size": 3}]
    ranking = casf_baseline._ranking_power(score_rows, groups)
    assert "methods" in ranking
    assert ranking["methods"]["B0"]["n_groups"] == 1
    assert ranking["methods"]["B0"]["groups"][0]["spearman_rho"] == pytest.approx(1.0)


@pytest.mark.parametrize(
    "name",
    [
        "step10_waveA_vs_casf2016_baseline.json",
        "step10_waveA_ranking_gap_audit.json",
        "step10_waveA_metal_proximal_30.json",
        "step10_waveA_lit_pcba_uncapped.json",
    ],
)
def test_evidence_files_have_false_claims_and_schema(name: str) -> None:
    path = EVIDENCE / name
    assert path.is_file(), f"missing evidence file: {path}"
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["schema_id"].startswith("betelgeuze.step10_waveA_")
    for flag in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    ):
        assert report[flag] is False
    md = path.with_suffix(".md")
    assert md.is_file()
    assert "False" in md.read_text(encoding="utf-8")


def test_wave10A_evidence_invariants() -> None:
    casf = json.loads(
        (EVIDENCE / "step10_waveA_vs_casf2016_baseline.json").read_text(
            encoding="utf-8"
        )
    )
    assert casf["dataset"]["affinity_values_count"] == 285
    assert casf["dataset"]["receptor_complex_pdb_count_available_locally"] == 25
    assert casf["dataset"]["missing_receptor_pdb_count"] == 260
    assert casf["scoring_power"]["n"] == 25
    for method in ("B0", "R3.5-MC-B0", "smina"):
        assert casf["scoring_power"]["methods"][method]["n"] == 25
    assert casf["ranking_power"]["n_groups_ge2"] >= 4
    assert casf["docking_coverage"]["n_ok"] == 25
    for method in ("B0", "R3.5-MC-B0", "smina"):
        assert casf["docking_power"][method]["n_ok"] == 25
    assert casf["sealed_reference"]["casf85_A0"]["top1_success"] == 45

    audit = json.loads(
        (EVIDENCE / "step10_waveA_ranking_gap_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert audit["cohorts"]["Drug-like-398"]["n_cases"] == 398
    assert audit["cohorts"]["CASF-85"]["n_cases"] == 85
    assert audit["cohorts"]["Source C-87"]["n_cases"] == 87
    assert audit["cohorts"]["CASF-85"]["n_ranking_gap_failures"] == 25
    assert audit["cohorts"]["Source C-87"]["n_ranking_gap_failures"] == 34

    metal = json.loads(
        (EVIDENCE / "step10_waveA_metal_proximal_30.json").read_text(
            encoding="utf-8"
        )
    )
    assert metal["coverage"]["selected_cases"] == 32
    assert metal["coverage"]["paired_cases"] >= 30
    assert metal["coverage"]["arm_failures"]
    assert metal["paired"]["pb_chem_valid_top1_zero_regressions_gate"] is False
    assert metal["paired"]["pb_chem_valid_top1_regressions"] == 3

    lit_report = json.loads(
        (EVIDENCE / "step10_waveA_lit_pcba_uncapped.json").read_text(
            encoding="utf-8"
        )
    )
    assert lit_report["dataset_provenance"]["n_smiles_matched"] == 4980
    assert lit_report["dataset_provenance"]["n_active"] == 100
    assert lit_report["dataset_provenance"]["n_decoy"] == 4880
    assert lit_report["smina_paired_subset"]["smina_metrics"]["n_total"] == 200
    assert (
        lit_report["smina_paired_subset"]["smina_metrics"]["n_scored"] == 200
    )
    assert lit_report["r35_full_decoy"]["n_rows"] == 4980
    assert lit_report["r35_full_decoy"]["metrics"]["n_scored"] >= 4979
    assert len(lit_report["local_cache_receptor_context"]["non_runnable_targets"]) == 14
