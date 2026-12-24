"""Unit tests for Track A VS enrichment metric functions and subset loading."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import textwrap

import pytest

from benchmarks.docking_search_v2 import vs_enrichment_eval as vse


ROOT = Path(__file__).resolve().parents[2]


def _rows_with_active_scores(active_score_fn, n_total=100, n_active=10):
    rows = []
    for index in range(n_total):
        rows.append(
            {
                "ligand_id": f"L{index:03d}",
                "score": active_score_fn(index),
                "is_binder": index < n_active,
            }
        )
    return rows


def test_perfect_and_inverted_rankings_metrics() -> None:
    perfect = _rows_with_active_scores(lambda i: float(i))
    metrics = vse.compute_metrics(perfect)
    assert metrics["n_total"] == 100
    assert metrics["n_active"] == 10
    assert metrics["n_inactive"] == 90
    assert metrics["ef1"] == pytest.approx(10.0)
    assert metrics["ef5"] == pytest.approx(10.0)
    assert metrics["roc_auc"] == pytest.approx(1.0)
    assert metrics["pr_auc"] == pytest.approx(1.0)
    assert metrics["bedroc_80_5"] > 0.99
    assert metrics["top1_is_binder"] is True
    # Inverted: actives get worst (largest) scores.
    inverted = _rows_with_active_scores(lambda i: float(-i))
    inv = vse.compute_metrics(inverted)
    assert inv["ef1"] == 0.0
    assert inv["ef5"] == 0.0
    assert inv["roc_auc"] == pytest.approx(0.0)
    assert inv["bedroc_80_5"] < 0.01
    assert inv["pr_auc"] < 0.1
    assert inv["top1_is_binder"] is False


def test_random_and_edge_case_metrics() -> None:
    rng = random.Random(12345)
    rows = [
        {
            "ligand_id": f"R{i}",
            "score": rng.random(),
            "is_binder": i < 100,
        }
        for i in range(1000)
    ]
    rng.shuffle(rows)
    metrics = vse.compute_metrics(rows)
    assert 0.1 < metrics["roc_auc"] < 0.9
    assert 0.04 < metrics["pr_auc"] < 0.3
    assert 0.0 <= metrics["bedroc_80_5"] <= 1.0
    assert metrics["ef1"] >= 0.0
    assert metrics["ef5"] >= 0.0
    # All-active and no-active edge cases.
    all_active = [
        {"ligand_id": str(i), "score": float(i), "is_binder": True}
        for i in range(5)
    ]
    all_metrics = vse.compute_metrics(all_active)
    assert all_metrics["roc_auc"] == 1.0
    assert all_metrics["pr_auc"] == 1.0
    assert all_metrics["bedroc_80_5"] == 1.0
    assert all_metrics["ef1"] == pytest.approx(1.0)
    none_active = [
        {"ligand_id": str(i), "score": float(i), "is_binder": False}
        for i in range(5)
    ]
    none_metrics = vse.compute_metrics(none_active)
    assert none_metrics["roc_auc"] == 0.0
    assert none_metrics["pr_auc"] == 0.0
    assert none_metrics["bedroc_80_5"] == 0.0
    assert none_metrics["ef1"] == 0.0
    empty = vse.compute_metrics([])
    assert empty["n_total"] == 0
    assert empty["top1_ligand_id"] is None
    assert empty["ef1"] == 0.0
    with pytest.raises(ValueError):
        vse.enrichment_factor([{"is_binder": True}], 0.0)


def test_rank_ties_unscored_rows_bedroc_and_ef_boundaries() -> None:
    rows = [
        {"ligand_id": "b", "score": 1.0, "is_binder": True},
        {"ligand_id": "a", "score": 1.0, "is_binder": False},
        {"ligand_id": "c", "score": None, "is_binder": True},
        {"ligand_id": "d", "score": float("nan"), "is_binder": False},
        {"ligand_id": "e", "score": -2.0, "is_binder": False},
    ]
    ranked = vse.rank_rows(rows)
    assert [row["ligand_id"] for row in ranked] == ["e", "a", "b", "c", "d"]
    metrics = vse.compute_metrics(rows)
    assert metrics["n_scored"] == 3
    assert metrics["n_failed_or_unscored"] == 2
    # n=20 -> EF1/EF5 top1; perfect top active gives 20/2 = 10x.
    perfect20 = _rows_with_active_scores(
        lambda i: float(i), n_total=20, n_active=2
    )
    m20 = vse.compute_metrics(perfect20)
    assert m20["ef1"] == pytest.approx(10.0)
    assert m20["ef5"] == pytest.approx(10.0)
    # BEDROC alpha validation and known RDKit-equivalent median ordering.
    assert vse.bedroc(perfect20, alpha=80.5) == pytest.approx(1.0, abs=1e-6)
    with pytest.raises(ValueError):
        vse.bedroc(perfect20, alpha=0.0)


def test_load_target_subset_deterministic_actives_and_decoy_cap(tmp_path: Path) -> None:
    for target in vse.TARGET_ORDER:
        target_dir = tmp_path / target
        target_dir.mkdir()
        (target_dir / "receptor.pdb").write_text("ATOM      1  C   ALA A   1       0.000   0.000   0.000  1.00  0.00           C\nEND\n")
        (target_dir / "pocket.json").write_text(
            json.dumps(
                {
                    "center": [1.0, 2.0, 3.0],
                    "size": [10.0, 11.0, 12.0],
                    "source": "test",
                }
            )
        )
        lines = ["ligand_id\tsmiles\tis_binder"]
        for index in range(3):
            lines.append(f"active_{target}_{index}\tCCN\t1")
        for index in range(8):
            lines.append(f"decoy_{target}_{index}\tCCO\t0")
        (target_dir / "ligands.tsv").write_text("\n".join(lines) + "\n")
    cases, provenance = vse.load_target_subset(tmp_path, decoys_per_target=3)
    assert len(cases) == len(vse.TARGET_ORDER) * (3 + 3)
    assert provenance["selected_actives_total"] == 15
    assert provenance["selected_decoys_total"] == 15
    assert provenance["selected_compounds_total"] == 30
    assert provenance["decoys_per_target"] == 3
    assert "prevalence_inflation_warning" in provenance
    for target in vse.TARGET_ORDER:
        target_entry = provenance["targets"][target]
        assert target_entry["selected_actives"] == 3
        assert target_entry["selected_decoys"] == 3
        assert len(target_entry["receptor_pdb_sha256"]) == 64
        assert len(target_entry["ligands_tsv_sha256"]) == 64
        selected = [case for case in cases if case["target"] == target]
        assert [case["ligand_id"] for case in selected[:3]] == [
            f"active_{target}_{i}" for i in range(3)
        ]
        assert [case["ligand_id"] for case in selected[3:]] == [
            f"decoy_{target}_{i}" for i in range(3)
        ]
        assert all(case["pocket"]["center"] == [1.0, 2.0, 3.0] for case in selected)
    with pytest.raises(ValueError):
        vse.load_target_subset(tmp_path, decoys_per_target=-1)


def test_engine_target_report_pooled_and_zero_torch_import(
    tmp_path: Path,
) -> None:
    cases = [
        {"target": "ESR1_ago", "ligand_id": "a", "is_binder": True},
        {"target": "ESR1_ago", "ligand_id": "b", "is_binder": False},
        {"target": "ESR1_ant", "ligand_id": "c", "is_binder": True},
        {"target": "ESR1_ant", "ligand_id": "d", "is_binder": False},
        {"target": "MTORC1", "ligand_id": "e", "is_binder": False},
        {"target": "PPARG", "ligand_id": "f", "is_binder": False},
        {"target": "TP53", "ligand_id": "g", "is_binder": False},
    ]
    results = {
        ("ESR1_ago", "a"): {"status": "ok", "score": -9.0, "wall_sec": 1.0},
        ("ESR1_ago", "b"): {"status": "ok", "score": -5.0, "wall_sec": 1.0},
        ("ESR1_ant", "c"): {"status": "ok", "score": -8.0, "wall_sec": 2.0},
        ("ESR1_ant", "d"): {"status": "failed", "score": None, "wall_sec": 0.5},
        ("MTORC1", "e"): {"status": "ok", "score": -4.0, "wall_sec": 1.5},
        ("PPARG", "f"): {"status": "ok", "score": -3.0, "wall_sec": 1.5},
        ("TP53", "g"): {"status": "ok", "score": -2.0, "wall_sec": 1.5},
    }
    by_target, pooled = vse._engine_target_report(cases, results)
    assert by_target["ESR1_ago"]["n_total"] == 2
    assert by_target["ESR1_ago"]["n_active"] == 1
    assert by_target["ESR1_ago"]["ef1"] == pytest.approx(2.0)
    assert by_target["ESR1_ant"]["status_counts"] == {"failed": 1, "ok": 1}
    assert by_target["ESR1_ant"]["failures"][0]["ligand_id"] == "d"
    assert pooled["n_total"] == 7
    assert pooled["n_active"] == 2
    assert pooled["n_scored"] == 6
    assert pooled["n_failed_or_unscored"] == 1
    assert pooled["status_counts"] == {"failed": 1, "ok": 6}
    assert pooled["mean_wall_sec"] == pytest.approx((1 + 1 + 2 + 0.5 + 1.5 * 3) / 7)
    probe = textwrap.dedent(
        """
        import sys
        sys.modules["torch"] = None
        import benchmarks.docking_search_v2.vs_enrichment_eval as v
        assert sys.modules.get("torch") is None
        assert "tools" not in sys.modules
        print(v.SCHEMA_ID)
        """
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == vse.SCHEMA_ID
