"""Unit tests for Wave 10B w1 R4-PoseVS runtime, schema, forward parity, OOD, anti-leakage."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH) not in sys.path:
    sys.path.insert(0, str(BENCH))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import (  # noqa: E402
    FEATURE_INDEX,
    FEATURE_NAMES,
    N_FEATURES,
    R4PoseVSRescorer,
    _clash_wall,
    extract_pose_feature_vectors,
    load_r4_rescorer,
    pair_feature_vector_from_arrays,
)

MODEL_PATH = ROOT / "betelgeuze_engine_v2" / "docking" / "rescorer_r4_pose_vs.json"


def test_schema_json_contract() -> None:
    payload = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    assert payload["schema_id"] == "betelgeuze.rescorer_r4_pose_vs/1.0.0"
    assert payload["version"] == "1.0.0"
    for flag in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    ):
        assert payload[flag] is False
    assert tuple(payload["feature_names"]) == FEATURE_NAMES
    assert len(FEATURE_NAMES) == N_FEATURES
    pc = payload["pair_channels"]
    assert pc["n_channels"] == 16
    assert len(pc["r_centers"]) == 16
    assert pc["sigma"] == 0.5
    assert pc["r_cutoff"] == 6.5
    cg = payload["clash_guard"]
    assert cg == {"ratio_low": 0.75, "ratio_high": 0.80, "wall_weight": 1.0}
    ph = payload["pose_head"]
    assert ph["anchor"] == "b0" and ph["alpha_max"] == 3.0
    assert len(ph["members"]) >= 3
    for m in ph["members"]:
        assert set(m["mlp"]) == {"w1", "b1", "w2", "b2", "w3", "b3"}
        assert len(m["mlp"]["w1"]) == N_FEATURES
        assert len(m["feature_mean"]) == N_FEATURES
        assert len(m["feature_std"]) == N_FEATURES
        assert len(m["linear_w"]) == N_FEATURES
        for arr in (
            m["mlp"]["w1"], m["mlp"]["w2"], m["linear_w"], m["feature_mean"], m["feature_std"]
        ):
            assert all(math.isfinite(float(v)) for v in np.asarray(arr).reshape(-1))
    vh = payload["vs_affinity_head"]
    assert len(vh["members"]) >= 3
    assert vh["confidence_thresholds"] == {"high_max_std": 0.5, "medium_max_std": 1.2}
    assert "pkd_scale" not in vh and "pkd_bias" not in vh
    for m in vh["members"]:
        assert set(m) >= {"seed", "mlp", "linear_w", "linear_b", "feature_mean", "feature_std", "pkd_scale", "pkd_bias"}
        assert math.isfinite(float(m["pkd_scale"]))
        assert math.isfinite(float(m["pkd_bias"]))
    rescorer = load_r4_rescorer(MODEL_PATH)
    assert isinstance(rescorer, R4PoseVSRescorer)


def test_zero_torch_runtime_import_and_load() -> None:
    code = (
        "import sys; sys.modules['torch']=None; "
        "from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import load_r4_rescorer, N_FEATURES; "
        "m=load_r4_rescorer(); print(N_FEATURES, len(m.pose_members), len(m.vs_members)); "
        "assert 'torch' not in sys.modules or sys.modules['torch'] is None"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        env={**__import__("os").environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(ROOT)},
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().splitlines()[-1] == f"{N_FEATURES} 3 3"


def _manual_forward(payload: dict, pose_x: np.ndarray, vs_x: np.ndarray) -> tuple[float, float, float, float, float]:
    def member_forward(m: dict, x: np.ndarray) -> float:
        mean = np.asarray(m["feature_mean"], dtype=np.float64)
        std = np.maximum(np.asarray(m["feature_std"], dtype=np.float64), 1e-6)
        z = (x - mean) / std
        mlp = m["mlp"]
        h1 = np.tanh(z @ np.asarray(mlp["w1"], dtype=np.float64) + np.asarray(mlp["b1"], dtype=np.float64))
        h2 = np.tanh(h1 @ np.asarray(mlp["w2"], dtype=np.float64) + np.asarray(mlp["b2"], dtype=np.float64))
        out = (h2 @ np.asarray(mlp["w3"], dtype=np.float64)).reshape(-1)[0]
        out += float(np.asarray(mlp["b3"], dtype=np.float64).reshape(-1)[0])
        out += float(z @ np.asarray(m["linear_w"], dtype=np.float64))
        out += float(m["linear_b"])
        return float(out)

    ph = payload["pose_head"]
    pose_raw = [member_forward(m, pose_x) for m in ph["members"]]
    raw_mean = float(np.mean(pose_raw))
    pose_std = float(np.std(pose_raw))
    alpha = float(ph["alpha_max"])
    ratio = float(pose_x[FEATURE_INDEX["clash_min_distance_ratio"]])
    wall = _clash_wall(ratio)
    anchor = float(pose_x[FEATURE_INDEX["anchor_base_score"]])
    pose_score = anchor + alpha * math.tanh(raw_mean / alpha) + wall
    vh = payload["vs_affinity_head"]
    vs_raw = [member_forward(m, vs_x) for m in vh["members"]]
    pkd_members = [
        float(m["pkd_bias"]) + float(m["pkd_scale"]) * v
        for m, v in zip(vh["members"], vs_raw)
    ]
    pkd = float(np.mean(pkd_members))
    vs_rank = -pkd
    std = float(max(np.std(pkd_members), pose_std))
    return pose_score, pkd, vs_rank, std, wall


def test_forward_parity_and_output_contract() -> None:
    payload = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    rescorer = R4PoseVSRescorer(payload)
    pose_x = np.linspace(-1.0, 1.0, N_FEATURES)
    pose_x[FEATURE_INDEX["clash_min_distance_ratio"]] = 0.78
    pose_x[FEATURE_INDEX["lig_heavy_atoms"]] = 24
    pose_x[FEATURE_INDEX["lig_rotatable_bonds"]] = 5
    pose_x[FEATURE_INDEX["anchor_base_score"]] = -8.5
    vs_x = pose_x.copy()
    out = rescorer.predict_from_feature_vectors(pose_x[None, :], vs_x[None, :])
    assert len(out) == 1
    assert set(out[0]) == {
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
    }
    pscore, pkd, vsrank, std, _wall = _manual_forward(payload, pose_x, vs_x)
    assert out[0]["pose_score"] == pytest.approx(pscore, abs=1e-12)
    assert out[0]["predicted_pKd"] == pytest.approx(pkd, abs=1e-12)
    assert out[0]["vs_rank_score"] == pytest.approx(vsrank, abs=1e-12)
    assert out[0]["vs_rank_score"] == pytest.approx(-out[0]["predicted_pKd"], abs=1e-12)
    expected_tier = "high" if std <= 0.5 else "medium" if std <= 1.2 else "low"
    assert out[0]["confidence_tier"] == expected_tier
    assert out[0]["applicability_warning"] is not None
    assert "clash_min_ratio" in out[0]["applicability_warning"]


def test_ensemble_confidence_and_ood_warning_paths() -> None:
    payload = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    rescorer = R4PoseVSRescorer(payload)
    x = np.zeros(N_FEATURES, dtype=float)
    x[FEATURE_INDEX["lig_heavy_atoms"]] = 24
    x[FEATURE_INDEX["lig_rotatable_bonds"]] = 5
    x[FEATURE_INDEX["clash_min_distance_ratio"]] = 0.9
    clean = rescorer.predict_from_feature_vectors(x[None, :], x[None, :])[0]
    assert clean["applicability_warning"] is None
    assert clean["confidence_tier"] == "high"
    # Low clash ratio / fragment / high-rotor OOD warnings
    low_clash = x.copy()
    low_clash[FEATURE_INDEX["clash_min_distance_ratio"]] = 0.70
    out = rescorer.predict_from_feature_vectors(low_clash[None, :], low_clash[None, :])[0]
    assert "clash_min_ratio" in out["applicability_warning"]
    tiny = x.copy()
    tiny[FEATURE_INDEX["lig_heavy_atoms"]] = 5
    assert "extreme_heavy_atoms" in rescorer.predict_from_feature_vectors(tiny[None, :], tiny[None, :])[0]["applicability_warning"]
    rotor = x.copy()
    rotor[FEATURE_INDEX["lig_rotatable_bonds"]] = 40
    assert "extreme_rotatable_bonds" in rescorer.predict_from_feature_vectors(rotor[None, :], rotor[None, :])[0]["applicability_warning"]
    # High ensemble disagreement -> low confidence tier + warning
    mod = copy.deepcopy(payload)
    m0 = mod["vs_affinity_head"]["members"][0]
    m0["mlp"]["w1"] = (np.asarray(m0["mlp"]["w1"]) * 0.0).tolist()
    m0["mlp"]["b1"] = [float(v) + 50.0 for v in m0["mlp"]["b1"]]
    m0["linear_w"] = (np.asarray(m0["linear_w"]) * 0.0).tolist()
    m0["linear_b"] = 50.0
    mod["vs_affinity_head"]["members"][1]["mlp"]["w1"] = (np.asarray(mod["vs_affinity_head"]["members"][1]["mlp"]["w1"]) * 0.0).tolist()
    mod["vs_affinity_head"]["members"][1]["mlp"]["b1"] = [float(v) - 50.0 for v in mod["vs_affinity_head"]["members"][1]["mlp"]["b1"]]
    mod["vs_affinity_head"]["members"][1]["linear_w"] = (np.asarray(mod["vs_affinity_head"]["members"][1]["linear_w"]) * 0.0).tolist()
    mod["vs_affinity_head"]["members"][1]["linear_b"] = -50.0
    mod_res = R4PoseVSRescorer(mod)
    disagree = mod_res.predict_from_feature_vectors(x[None, :], x[None, :])[0]
    assert disagree["confidence_tier"] == "low"
    assert "ensemble_std" in disagree["applicability_warning"]


def test_clash_wall_positive_and_boundary() -> None:
    assert _clash_wall(0.90) == 0.0
    assert _clash_wall(0.80) == 0.0
    assert _clash_wall(0.70) == 1.0
    assert _clash_wall(0.75) == pytest.approx(1.0)
    assert _clash_wall(0.78) == pytest.approx(0.4)
    assert _clash_wall(0.74) == 1.0
    vals = [_clash_wall(x) for x in (0.60, 0.70, 0.75, 0.78, 0.80, 0.90)]
    assert all(v >= 0.0 for v in vals)
    assert vals[0] >= vals[3] >= vals[-1]


def test_pair_feature_vector_deterministic() -> None:
    r = np.asarray([2.0, 3.0, 5.0, 5.8], dtype=float)
    s = np.asarray([-0.3, 0.5, 1.0, 1.5], dtype=float)
    elec = np.asarray([0.0, 1.0, -2.0, 0.0], dtype=float)
    dirs = np.tile(np.asarray([0.5, 0.0, -0.3, 0.2, 0.1]), (4, 1))
    lt = np.asarray([0, 0, 2, 7], dtype=np.int64)
    rt = np.asarray([0, 2, 2, 8], dtype=np.int64)
    v = pair_feature_vector_from_arrays(
        r, s, elec, dirs, lt, rt, n_heavy=10, rotatable_bonds=4, anchor_base_score=-7.5,
        baseline_r35_delta=0.6,
    )
    assert v.shape == (N_FEATURES,)
    assert np.all(np.isfinite(v))
    assert v[FEATURE_INDEX["baseline_r35_delta"]] == pytest.approx(0.6)
    assert v[FEATURE_INDEX["anchor_base_score"]] == pytest.approx(-7.5)
    assert v[FEATURE_INDEX["lig_heavy_atoms"]] == pytest.approx(10.0)
    assert v[FEATURE_INDEX["fragment_le15"]] == pytest.approx(1.0)
    ratio_expected = min(r / (r - s))
    assert v[FEATURE_INDEX["clash_min_distance_ratio"]] == pytest.approx(ratio_expected)
    v2 = pair_feature_vector_from_arrays(
        r, s, elec, dirs, lt, rt, n_heavy=10, rotatable_bonds=4, anchor_base_score=-7.5,
        baseline_r35_delta=0.6,
    )
    assert np.array_equal(v, v2)
    empty = pair_feature_vector_from_arrays(
        np.zeros(0), np.zeros(0), np.zeros(0), np.zeros((0, 5)), np.zeros(0, dtype=int),
        np.zeros(0, dtype=int), n_heavy=8, rotatable_bonds=8, anchor_base_score=0.0,
    )
    assert empty[FEATURE_INDEX["clash_min_distance_ratio"]] == pytest.approx(2.0)
    assert empty[FEATURE_INDEX["high_rotor_ge8"]] == pytest.approx(1.0)


def test_ransac_antileakage_exclusion_guard() -> None:
    import step10_waveB_train_r4 as train

    ex = train.collect_exclusions()
    assert len(ex["casf2016_core_pdb_ids"]) == 285
    assert len(ex["lit_pcba_target_receptor_pdbs"]) >= 129
    assert len(ex["union_eval_exclusion_ids"]) >= 285
    for name in ("casf85_r35", "pb120_r35", "pb_unseen_r35", "sealed_r3_r35"):
        assert ex["cohort_pdb_ids"][name]
        assert "sealed_r4" not in ex["sources"][name]["path"].lower()
    assert "sealed_r4" not in ex["sources"]["casf2016_list"].lower()


def test_core5_posed_models_validate_shapes_and_determinism() -> None:
    rescorer = load_r4_rescorer()
    x = np.zeros((4, N_FEATURES), dtype=float)
    x[:, FEATURE_INDEX["clash_min_distance_ratio"]] = [0.7, 0.78, 0.85, 1.0]
    x[:, FEATURE_INDEX["lig_heavy_atoms"]] = [12, 20, 40, 60]
    x[:, FEATURE_INDEX["lig_rotatable_bonds"]] = [2, 5, 9, 12]
    out1 = rescorer.predict_from_feature_vectors(x, x)
    out2 = rescorer.predict_from_feature_vectors(x, x)
    assert out1 == out2
    assert [o["confidence_tier"] for o in out1][0] in {"high", "medium", "low"}
    assert out1[0]["applicability_warning"] is not None
    assert "clash_min_ratio" in out1[0]["applicability_warning"]
    assert "clash_min_ratio" not in (out1[2]["applicability_warning"] or "")


def test_score_pose_integration_1gpk(tmp_path: Path) -> None:
    from rdkit import RDLogger

    RDLogger.DisableLog("rdApp.*")
    from step10_waveA_common import (
        CASF_ROOT,
        pocket_from_heavy_coords,
        mol_heavy_coords,
        parse_pdb_receptor_clean,
        prepare_scoring_context,
        read_pickle_mol,
        write_all_atom_pdb,
        write_sdf_mol,
    )
    from betelgeuze_engine_v2.docking.rescorer_r2 import R2ComplexContext

    raw = CASF_ROOT / "1gpk" / "1gpk_complex.pdb"
    parsed, _ = parse_pdb_receptor_clean(raw.read_text(errors="ignore"), keep_metals=True)
    rec = tmp_path / "rec.pdb"
    write_all_atom_pdb(parsed, rec)
    mol = read_pickle_mol(CASF_ROOT / "data_5_sdf" / "1gpk_ligand")
    lig = tmp_path / "lig.sdf"
    write_sdf_mol(mol, lig)
    pocket = pocket_from_heavy_coords(mol_heavy_coords(mol), padding=8.0, min_size=18.0)
    rec_crop, ligp, session, _rot, _pdef = prepare_scoring_context(rec, lig, pocket)
    coords = np.asarray(ligp.coordinates_np[0], dtype=np.float64)
    terms = session.score_terms(coords)
    r2_ctx = R2ComplexContext.from_prepared(
        rec_crop, ligp, session, ligand_reference_coordinates=coords
    )
    rescorer = load_r4_rescorer()
    out = rescorer.score_pose(r2_ctx, coords, terms, base_score=float(terms["total_score"]))
    assert set(out) == {
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
    }
    assert math.isfinite(out["pose_score"])
    assert math.isfinite(out["predicted_pKd"])
    assert math.isfinite(out["vs_rank_score"])
    assert out["vs_rank_score"] == pytest.approx(-out["predicted_pKd"], abs=1e-12)
    assert out["confidence_tier"] in {"high", "medium", "low"}
    vec = extract_pose_feature_vectors(r2_ctx, [coords], base_scores=[float(terms["total_score"])])
    assert vec.shape == (1, N_FEATURES)
    assert np.all(np.isfinite(vec))
    batch = rescorer.score_poses_batch(r2_ctx, [coords, coords], [terms, terms])
    assert len(batch) == 2
    assert batch[0] == batch[1]


def test_real_default_model_load_35d_and_predictions() -> None:
    payload = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    vh = payload["vs_affinity_head"]
    assert "pkd_scale" not in vh and "pkd_bias" not in vh
    assert all(
        "pkd_scale" in m and "pkd_bias" in m for m in vh["members"]
    )
    rescorer = load_r4_rescorer()  # default real JSON
    rng = np.random.default_rng(1234)
    x = rng.normal(size=(8, N_FEATURES))
    x[:, FEATURE_INDEX["clash_min_distance_ratio"]] = [0.70, 0.78, 0.85, 0.95, 0.65, 0.79, 0.9, 1.0]
    x[:, FEATURE_INDEX["lig_heavy_atoms"]] = [10, 20, 30, 40, 50, 60, 70, 25]
    x[:, FEATURE_INDEX["lig_rotatable_bonds"]] = [2, 5, 8, 10, 12, 15, 20, 4]
    out = rescorer.predict_from_feature_vectors(x, x)
    assert len(out) == 8
    for row in out:
        assert set(row) == {
            "pose_score",
            "predicted_pKd",
            "vs_rank_score",
            "confidence_tier",
            "applicability_warning",
        }
        assert math.isfinite(row["pose_score"])
        assert math.isfinite(row["predicted_pKd"])
        assert math.isfinite(row["vs_rank_score"])
        assert row["confidence_tier"] in {"high", "medium", "low"}
        assert row["applicability_warning"] is None or isinstance(
            row["applicability_warning"], str
        )
    assert out[0]["applicability_warning"] is not None
    assert "clash_min_ratio" in out[0]["applicability_warning"]


def test_per_member_pkd_scale_bias_and_missing_field_failure() -> None:
    payload = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    vh = payload["vs_affinity_head"]
    assert "pkd_scale" not in vh and "pkd_bias" not in vh
    for idx, m in enumerate(vh["members"]):
        m["pkd_scale"] = 0.5 + 0.25 * idx
        m["pkd_bias"] = 1.5 * (idx + 1)
    mod = R4PoseVSRescorer(payload)
    rng = np.random.default_rng(99)
    x = rng.normal(size=(2, N_FEATURES))
    x[:, FEATURE_INDEX["clash_min_distance_ratio"]] = 0.9
    x[:, FEATURE_INDEX["lig_heavy_atoms"]] = 25
    x[:, FEATURE_INDEX["lig_rotatable_bonds"]] = 4
    out = mod.predict_from_feature_vectors(x, x)
    _ps, pkd, vsrank, _std, _wall = _manual_forward(payload, x[0], x[0])
    assert out[0]["predicted_pKd"] == pytest.approx(pkd, abs=1e-12)
    assert out[0]["vs_rank_score"] == pytest.approx(vsrank, abs=1e-12)
    bad = copy.deepcopy(payload)
    del bad["vs_affinity_head"]["members"][0]["pkd_scale"]
    with pytest.raises(ValueError, match="missing pkd_scale"):
        R4PoseVSRescorer(bad)
    bad2 = copy.deepcopy(payload)
    del bad2["vs_affinity_head"]["members"][1]["pkd_bias"]
    with pytest.raises(ValueError, match="missing pkd_bias"):
        R4PoseVSRescorer(bad2)


def test_stage269_r4_pose_vs_internal_components_synthetic_only() -> None:
    import hashlib
    import struct

    from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import (
        SCHEMA_ID,
        VERSION,
        R4PoseVSRescorer,
    )

    hidden = 2

    def _member(index: int, base: float, *, pkd: bool = False) -> dict:
        member = {
            "seed": 100 + index,
            "feature_mean": [0.0] * N_FEATURES,
            "feature_std": [1.0] * N_FEATURES,
            "mlp": {
                "w1": [[0.0] * hidden for _ in range(N_FEATURES)],
                "b1": [0.1 * (j + 1) + 0.01 * index for j in range(hidden)],
                "w2": [[0.0] * hidden for _ in range(hidden)],
                "b2": [0.2 * (j + 1) + 0.01 * index for j in range(hidden)],
                "w3": [[0.5 + 0.1 * j] for j in range(hidden)],
                "b3": [float(base)],
            },
            "linear_w": [
                0.01 * (i + 1) * (1.0 + 0.1 * index)
                for i in range(N_FEATURES)
            ],
            "linear_b": float(base) * 0.25,
        }
        if pkd:
            member["pkd_scale"] = 0.8 + 0.2 * index
            member["pkd_bias"] = 1.0 + float(index)
        return member

    payload = {
        "schema_id": SCHEMA_ID,
        "version": VERSION,
        "feature_names": list(FEATURE_NAMES),
        "pair_channels": {
            "n_channels": 16,
            "r_centers": np.linspace(1.5, 6.5, 16).tolist(),
            "sigma": 0.5,
            "r_cutoff": 6.5,
        },
        "clash_guard": {
            "ratio_low": 0.75,
            "ratio_high": 0.80,
            "wall_weight": 1.0,
        },
        "pose_head": {
            "anchor": "b0",
            "alpha_max": 3.0,
            "members": [
                _member(0, -0.2),
                _member(1, 0.0),
                _member(2, 0.3),
            ],
        },
        "vs_affinity_head": {
            "confidence_thresholds": {
                "high_max_std": 0.5,
                "medium_max_std": 1.2,
            },
            "members": [
                _member(0, -0.2, pkd=True),
                _member(1, 0.0, pkd=True),
                _member(2, 0.3, pkd=True),
            ],
        },
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    rescorer = R4PoseVSRescorer(payload)
    pose_x = np.linspace(-0.5, 0.5, N_FEATURES)
    pose_x[FEATURE_INDEX["clash_min_distance_ratio"]] = 0.77
    pose_x[FEATURE_INDEX["lig_heavy_atoms"]] = 24.0
    pose_x[FEATURE_INDEX["lig_rotatable_bonds"]] = 5.0
    pose_x[FEATURE_INDEX["anchor_base_score"]] = -2.5
    pose_x[FEATURE_INDEX["baseline_r35_delta"]] = 0.125
    vs_x = pose_x.copy()
    core_only = rescorer.predict_from_feature_vectors(
        pose_x[None, :], vs_x[None, :], include_internal_components=False
    )
    assert len(core_only) == 1
    assert set(core_only[0]) == {
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
    }
    assert "raw_pose" not in core_only[0]
    full = rescorer.predict_from_feature_vectors(
        pose_x[None, :], vs_x[None, :], include_internal_components=True
    )
    assert len(full) == 1
    expect_keys = {
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
        "raw_pose",
        "bounded",
        "wall",
        "clash_min_distance_ratio",
        "anchor_base_score",
        "baseline_r35_delta",
        "r4_feature_vector_sha256",
        "pose_member_std",
        "vs_member_std",
    }
    assert len(expect_keys) == 14
    assert set(full[0]) == expect_keys
    row = full[0]
    assert abs(
        (row["anchor_base_score"] + row["bounded"] + row["wall"])
        - row["pose_score"]
    ) <= 1.0e-12
    alpha_max = float(payload["pose_head"]["alpha_max"])
    assert abs(
        row["bounded"] - alpha_max * math.tanh(row["raw_pose"] / alpha_max)
    ) <= 1.0e-12
    expected_hash = hashlib.sha256(
        struct.pack("<35d", *[float(v) for v in pose_x])
    ).hexdigest()
    assert row["r4_feature_vector_sha256"] == expected_hash
    assert row["clash_min_distance_ratio"] == pytest.approx(0.77)
    assert row["wall"] >= 0.0
    assert row["pose_member_std"] >= 0.0
    assert row["vs_member_std"] >= 0.0
    assert row["anchor_base_score"] == pytest.approx(-2.5)
    assert row["baseline_r35_delta"] == pytest.approx(0.125)
    with pytest.raises(ValueError):
        rescorer.predict_from_feature_vectors(
            pose_x[None, :], vs_x[None, :], include_internal_components="yes"
        )
