"""Wave 10B follow-up R4-PoseVS Rust parity against authoritative w1 NumPy runtime + real JSON."""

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
from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import (  # noqa: E402
    DEFAULT_R4_MODEL_PATH,
    R4PoseVSRescorer,
)


def _realistic_rows(n=32, seed=17):
    rng = np.random.default_rng(seed)
    pf = rng.normal(0.0, 1.0, size=(n, 35))
    # pair RBF non-negative, clash ratio in realistic range, counts integer-like
    pf[:, :16] = np.abs(pf[:, :16]) * 0.1
    pf[:, 16] = rng.uniform(0.65, 1.2, size=n)
    pf[:, 26] = rng.integers(14, 45, size=n)
    pf[:, 27] = rng.integers(0, 12, size=n)
    pf[:, 33] = rng.normal(-6.0, 2.0, size=n)
    vf = pf.copy()
    # explicit OOD rows: extreme heavy, too many rotors, clash<0.80, high std
    pf[0, 26] = 5.0
    vf[0, 26] = 5.0
    pf[1, 26] = 95.0
    vf[1, 26] = 95.0
    pf[2, 27] = 34.0
    vf[2, 27] = 34.0
    pf[3, 16] = 0.70
    vf[3, 16] = 0.70
    pf[4, 16] = 0.78
    vf[4, 16] = 0.78
    pf[5, 16] = 0.82
    vf[5, 16] = 0.82
    pf[6, 33] = 0.0
    vf[6, 33] = 0.0
    return pf, vf


def test_r4_native_matches_w1_numpy_reference_real_json():
    rescorer = R4PoseVSRescorer.from_json(DEFAULT_R4_MODEL_PATH)
    pf, vf = _realistic_rows()
    ref = rescorer.predict_from_feature_vectors(pf, vf)
    poses = [
        {"pose_features": pf[i].tolist(), "vs_features": vf[i].tolist()}
        for i in range(len(pf))
    ]
    got = native.score_r4_pose_vs_batch(str(DEFAULT_R4_MODEL_PATH), poses)
    assert len(got) == len(ref)
    max_pose = max(
        abs(float(g["pose_score"]) - r["pose_score"]) for g, r in zip(got, ref)
    )
    max_pkd = max(
        abs(float(g["predicted_pKd"]) - r["predicted_pKd"]) for g, r in zip(got, ref)
    )
    max_rank = max(
        abs(float(g["vs_rank_score"]) - r["vs_rank_score"]) for g, r in zip(got, ref)
    )
    assert max_pose <= 1.0e-6 and max_pkd <= 1.0e-6 and max_rank <= 1.0e-6, (
        max_pose,
        max_pkd,
        max_rank,
    )
    for g, r in zip(got, ref):
        assert set(g.keys()) == {
            "pose_score",
            "predicted_pKd",
            "vs_rank_score",
            "confidence_tier",
            "applicability_warning",
        }
        assert g["confidence_tier"] == r["confidence_tier"], (g, r)
        assert g["applicability_warning"] == r["applicability_warning"], (g, r)
    # Dict input path and JSON path must agree.
    payload = json.loads(Path(DEFAULT_R4_MODEL_PATH).read_text())
    got_dict = native.score_r4_pose_vs_batch(payload, poses[:8])
    assert got_dict == got[:8]
    # Ensure warning formats cover OOD conditions.
    warns = [g["applicability_warning"] for g in got if g["applicability_warning"]]
    assert any("extreme_heavy_atoms=5" in w for w in warns)
    assert any("extreme_rotatable_bonds=34" in w for w in warns)
    assert any("clash_min_ratio=" in w and "<0.8" in w for w in warns)


def test_r4_rejects_bad_schema_and_short_features():
    with pytest.raises(ValueError, match="schema_id"):
        native.score_r4_pose_vs_batch({"schema_id": "wrong"}, [])
    payload = json.loads(Path(DEFAULT_R4_MODEL_PATH).read_text())
    with pytest.raises(ValueError):
        native.score_r4_pose_vs_batch(
            payload, [{"pose_features": [0.0] * 5, "vs_features": [0.0] * 5}]
        )
