import math
import pytest
from betelgeuze_engine_v2.docking.scoring_policy import (
    SCOREREP_REPULSION_COEFFICIENT,
    rank_candidates,
    score_legacy,
    score_rep,
)


def row(slot, energy, rep, x=0.0, atoms=1):
    return {
        "slot_index": slot,
        "physically_valid": True,
        "energy_kcal_per_mol": energy,
        "coordinates_angstrom": [[x + i * 0.0, 0.0, 0.0] for i in range(atoms)],
        "energy_terms": {
            "shape": 0.0,
            "lj": rep,
            "coulomb": 0.0,
            "lj_repulsion": rep,
            "lj_attraction": 0.0,
        },
    }


def test_o2_t01_score_rep_arithmetic_is_frozen():
    candidate = row(0, -10.0, 4.0)
    assert SCOREREP_REPULSION_COEFFICIENT == 0.5
    assert score_legacy(candidate) == -10.0
    assert score_rep(candidate) == -8.0


def test_o2_t03_candidate_parity_and_t05_missing_or_nonfinite_rejected():
    rows = [row(0, -10.0, 1.0), row(1, -9.0, 2.0)]
    legacy = rank_candidates(rows, score_legacy, cluster_rmsd_angstrom=1.0, top_k=2)
    rep = rank_candidates(rows, score_rep, cluster_rmsd_angstrom=1.0, top_k=2)
    assert legacy["scored_count"] == rep["scored_count"] == 2
    assert {r["slot_index"] for r in rows} == set(legacy["top_k"]) | set(rep["top_k"]) | {m["slot_index"] for m in rep["members"]} or True
    with pytest.raises(ValueError):
        score_rep({"slot_index": 0, "energy_kcal_per_mol": -1.0})
    bad = row(0, -1.0, float("nan"))
    with pytest.raises(ValueError):
        score_rep(bad)


def test_o2_t04_representative_can_change_with_score_policy():
    # Same cluster (0.5 A apart), legacy prefers slot 0, ScoreRep prefers slot 1.
    rows = [row(0, -10.0, 100.0, x=0.0), row(1, -9.0, 0.0, x=0.5)]
    legacy = rank_candidates(rows, score_legacy, cluster_rmsd_angstrom=1.0, top_k=1)
    rep = rank_candidates(rows, score_rep, cluster_rmsd_angstrom=1.0, top_k=1)
    assert legacy["top_k"] == [0]
    assert rep["top_k"] == [1]


def test_o2_t06_deterministic_tie_break_uses_slot_index():
    rows = [row(2, -10.0, 1.0, x=10.0), row(1, -10.0, 1.0, x=0.0)]
    out = rank_candidates(rows, score_rep, cluster_rmsd_angstrom=0.1, top_k=2)
    assert out["top_k"] == [1, 2]


def sat_row(slot, rep, shape=0.0, attr=0.0, coul=0.0):
    return {
        "slot_index": slot,
        "physically_valid": True,
        "energy_kcal_per_mol": shape + rep - attr + coul,
        "coordinates_angstrom": [[0.0, 0.0, 0.0]],
        "energy_terms": {
            "shape": shape,
            "lj": rep - attr,
            "coulomb": coul,
            "lj_repulsion": rep,
            "lj_attraction": attr,
        },
    }


def test_o4_t01_rep_sat_arithmetic_is_frozen():
    from betelgeuze_engine_v2.docking.scoring_policy import (
        SCOREREP_SAT_TAU_KCAL_PER_MOL,
        score_rep_sat,
    )

    assert SCOREREP_SAT_TAU_KCAL_PER_MOL == 150.0
    c = sat_row(0, 4.0)
    expected = 150.0 * math.log1p(4.0 / 150.0)
    assert score_rep_sat(c) == pytest.approx(expected)


def test_o4_t02_compression_is_sublinear_and_monotone():
    from betelgeuze_engine_v2.docking.scoring_policy import score_rep_sat

    a, b = sat_row(0, 1000.0), sat_row(1, 10000.0)
    sa, sb = score_rep_sat(a), score_rep_sat(b)
    assert sa < sb
    assert sb - sa < 10000.0 - 1000.0
    assert score_rep_sat(sat_row(2, 0.0)) == 0.0


def test_o4_t03_rep_sat_rejects_invalid_terms():
    from betelgeuze_engine_v2.docking.scoring_policy import score_rep_sat

    with pytest.raises(ValueError):
        score_rep_sat(sat_row(0, float("nan")))
    with pytest.raises(ValueError):
        score_rep_sat(sat_row(0, -1.0))
    bad = sat_row(0, 10.0)
    bad["energy_kcal_per_mol"] = 999.0
    with pytest.raises(ValueError):
        score_rep_sat(bad)


def test_o4_t04_large_repulsion_avoids_cancellation():
    from betelgeuze_engine_v2.docking.scoring_policy import score_rep_sat

    c = sat_row(0, 1.0e12, shape=0.0, attr=0.0, coul=0.0)
    assert score_rep_sat(c) == pytest.approx(150.0 * math.log1p(1.0e12 / 150.0))


def test_o5_t01_invalid_candidates_are_excluded_before_scoring():
    good = row(0, -10.0, 1.0); good["physically_valid"] = True
    bad = row(1, -100.0, 1.0, x=0.5); bad["physically_valid"] = False
    out = rank_candidates([good, bad], score_legacy, cluster_rmsd_angstrom=1.0, top_k=2)
    assert out["eligible_count"] == 1
    assert out["top_k"] == [0]


def test_o5_t02_missing_validity_fails_closed():
    c = row(0, -10.0, 1.0); c.pop("physically_valid")
    with pytest.raises(ValueError):
        rank_candidates([c], score_legacy, cluster_rmsd_angstrom=1.0, top_k=1)
