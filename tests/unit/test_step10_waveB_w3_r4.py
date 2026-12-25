"""Wave 10B R4-PoseVS Rust native inference parity and schema tests."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import betelgeuze_engine_v2_native as native  # noqa: E402


def _weights():
    rng = np.random.default_rng(7)

    def member(seed, n_in=3, h1=4, h2=3, vs=False):
        m = {
            "seed": int(seed),
            "mlp": {
                "w1": rng.normal(0, 0.2, (n_in, h1)).tolist(),
                "b1": rng.normal(0, 0.1, h1).tolist(),
                "w2": rng.normal(0, 0.2, (h1, h2)).tolist(),
                "b2": rng.normal(0, 0.1, h2).tolist(),
                "w3": rng.normal(0, 0.2, (h2, 1)).tolist(),
                "b3": rng.normal(0, 0.1, 1).tolist(),
            },
            "linear_w": rng.normal(0, 0.1, n_in).tolist(),
            "linear_b": float(rng.normal(0, 0.05)),
            "feature_mean": [0.1, -0.2, 0.3],
            "feature_std": [1.2, 0.8, 1.5],
        }
        if vs:
            m["pkd_scale"] = 0.7
            m["pkd_bias"] = 5.1
        return m

    return {
        "schema_id": "betelgeuze.rescorer_r4_pose_vs/1.0.0",
        "version": "1.0.0",
        "claim_safe": False,
        "feature_names": ["f0", "f1", "f2"],
        "pair_channels": {
            "n_channels": 2,
            "r_centers": [2.5, 4.0],
            "sigma": 0.5,
            "r_cutoff": 6.0,
        },
        "clash_guard": {"ratio_low": 0.75, "ratio_high": 0.80, "wall_weight": 1.0},
        "pose_head": {
            "anchor": "b0",
            "alpha_max": 3.0,
            "b0": -8.0,
            "members": [member(1), member(2)],
        },
        "vs_affinity_head": {
            "members": [member(3, vs=True), member(4, vs=True)],
            "confidence_thresholds": {"high_max_std": 0.5, "medium_max_std": 1.2},
        },
    }


def _np_member(m, x):
    x = np.asarray(x, dtype=np.float64)
    mean = np.asarray(m["feature_mean"])
    std = np.asarray(m["feature_std"])
    z = (x - mean) / np.where(np.abs(std) > 1e-12, std, 1.0)
    a1 = np.tanh(z @ np.asarray(m["mlp"]["w1"]) + np.asarray(m["mlp"]["b1"]))
    a2 = np.tanh(a1 @ np.asarray(m["mlp"]["w2"]) + np.asarray(m["mlp"]["b2"]))
    out = a2 @ np.asarray(m["mlp"]["w3"]) + np.asarray(m["mlp"]["b3"])
    return float(np.dot(m["linear_w"], z) + m["linear_b"] + out[0])


def _np_ref(w, poses):
    out = []
    for p in poses:
        pf = np.asarray(p["pose_features"], dtype=np.float64)
        vf = np.asarray(p["vs_features"], dtype=np.float64)
        b0 = float(p.get("b0", w["pose_head"].get("b0", 0.0)))
        alpha = float(w["pose_head"]["alpha_max"])
        pvals = [
            b0 + min(alpha, max(-alpha, _np_member(m, pf)))
            for m in w["pose_head"]["members"]
        ]
        pose_score = float(np.mean(pvals))
        ratio = p.get("clash_ratio")
        if ratio is not None:
            low = w["clash_guard"]["ratio_low"]
            high = w["clash_guard"]["ratio_high"]
            ww = w["clash_guard"]["wall_weight"]
            if ratio < high:
                u = min(1.0, max(0.0, (high - ratio) / (high - low)))
                pose_score += ww * (u * u * (3.0 - 2.0 * u))
            if ratio < low:
                t = (low - ratio) / low
                pose_score += ww * t * t
        vvals = [
            m["pkd_scale"] * _np_member(m, vf) + m["pkd_bias"]
            for m in w["vs_affinity_head"]["members"]
        ]
        pkd = float(np.mean(vvals))
        std = float(np.sqrt(np.mean([(v - pkd) ** 2 for v in vvals])))
        thr = w["vs_affinity_head"]["confidence_thresholds"]
        tier = (
            "high"
            if std <= thr["high_max_std"]
            else ("medium" if std <= thr["medium_max_std"] else "low")
        )
        warns = []
        if p.get("heavy_atom_count", 0) > 60:
            warns.append("heavy_atom_count>60")
        if p.get("rotor_count", 0) > 12:
            warns.append("rotor_count>12")
        if ratio is not None and ratio < 0.80:
            warns.append("clash_ratio<0.80")
        if std > thr["medium_max_std"]:
            warns.append("high_ensemble_disagreement")
        out.append(
            {
                "pose_score": pose_score,
                "predicted_pKd": pkd,
                "vs_rank_score": -pkd,
                "confidence_tier": tier,
                "applicability_warning": ("; ".join(warns) if warns else None),
            }
        )
    return out


def test_r4_native_matches_numpy_reference_dict_and_path(tmp_path):
    w = _weights()
    poses = [
        {
            "pose_features": [0.5, -0.3, 1.2],
            "vs_features": [0.5, -0.3, 1.2],
            "clash_ratio": 0.92,
            "heavy_atom_count": 30,
            "rotor_count": 5,
        },
        {
            "pose_features": [-1.0, 0.4, 0.2],
            "vs_features": [-1.0, 0.4, 0.2],
            "clash_ratio": 0.72,
            "heavy_atom_count": 70,
            "rotor_count": 15,
        },
        {
            "pose_features": [2.0, 1.5, -0.5],
            "vs_features": [2.0, 1.5, -0.5],
            "clash_ratio": 0.86,
        },
    ]
    got = native.score_r4_pose_vs_batch(w, poses)
    ref = _np_ref(w, poses)
    assert len(got) == len(ref)
    for g, r in zip(got, ref):
        assert set(g.keys()) == {
            "pose_score",
            "predicted_pKd",
            "vs_rank_score",
            "confidence_tier",
            "applicability_warning",
        }
        assert abs(float(g["pose_score"]) - r["pose_score"]) <= 1.0e-6
        assert abs(float(g["predicted_pKd"]) - r["predicted_pKd"]) <= 1.0e-6
        assert abs(float(g["vs_rank_score"]) + float(g["predicted_pKd"])) <= 1.0e-12
        assert g["confidence_tier"] == r["confidence_tier"]
        assert g["applicability_warning"] == r["applicability_warning"]
    assert (
        got[1]["applicability_warning"] is not None
        and "clash_ratio<0.80" in got[1]["applicability_warning"]
    )
    path = tmp_path / "weights.json"
    path.write_text(json.dumps(w))
    got_path = native.score_r4_pose_vs_batch(str(path), poses)
    assert got_path == got


def test_r4_rejects_bad_schema():
    with pytest.raises(ValueError, match="schema_id"):
        native.score_r4_pose_vs_batch({"schema_id": "wrong"}, [])
