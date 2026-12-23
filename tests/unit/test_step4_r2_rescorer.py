"""Step 4 Round 2 tests: 23-feature SE(3) rescorer contract, sign-constrained
models, pure NumPy/GBDT inference, and pipeline integration."""

from __future__ import annotations

import dataclasses
import json
import math
import tempfile
from pathlib import Path

import numpy as np
import pytest
import torch
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_app.docking_pipeline import (
    _load_structure,
    _parse_pocket,
    run_docking_pipeline,
)
from betelgeuze_app.docking_scoring import (
    MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
    crop_receptor_to_pocket,
    prepare_scoring_systems,
)
from betelgeuze_engine_v2.docking.rescorer_r2 import (
    FEATURE_INDEX,
    FEATURE_NAMES,
    FORBIDDEN_FEATURE_NAMES,
    N_FEATURES,
    SIGN_BY_NAME,
    SIGN_CONSTRAINTS,
    GBDTRescorerR2,
    LinearRescorerR2,
    R2ComplexContext,
    compute_pose_raw_features,
    load_rescorer_r2_model,
    normalize_complex_features,
    validate_sign_constraints,
)
from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds


def _build_synthetic_complex(td: Path):
    mol = Chem.AddHs(Chem.MolFromSmiles("NCCc1ccc(O)cc1"))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    AllChem.UFFOptimizeMolecule(mol)
    conformer = mol.GetConformer()
    lig_xyz = np.array(
        [list(conformer.GetAtomPosition(i)) for i in range(mol.GetNumAtoms())],
        dtype=np.float64,
    )
    lig_sdf = td / "ligand.sdf"
    writer = Chem.SDWriter(str(lig_sdf))
    writer.write(mol)
    writer.close()
    center = lig_xyz[
        [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() > 1]
    ].mean(axis=0)
    residues = {
        "SER": [
            ("N", "N", -2.5, -1.0, 0.0),
            ("CA", "C", -1.6, -0.2, 0.0),
            ("C", "C", -0.3, -0.9, 0.0),
            ("O", "O", -0.2, -2.1, 0.0),
            ("CB", "C", -1.9, 1.2, 0.0),
            ("OG", "O", -1.0, 2.0, 0.0),
        ],
        "ASP": [
            ("N", "N", 2.5, -1.0, 0.0),
            ("CA", "C", 1.6, -0.2, 0.0),
            ("C", "C", 0.3, -0.9, 0.0),
            ("O", "O", 0.2, -2.1, 0.0),
            ("CB", "C", 1.9, 1.2, 0.0),
            ("CG", "C", 2.5, 2.0, 0.0),
            ("OD1", "O", 3.6, 1.8, 0.0),
            ("OD2", "O", 2.0, 2.9, 0.0),
        ],
        "PHE": [
            ("N", "N", 0.0, 4.0, 0.0),
            ("CA", "C", 0.5, 3.0, 0.0),
            ("C", "C", 0.0, 2.0, 0.0),
            ("O", "O", -1.0, 2.0, 0.0),
            ("CB", "C", 1.9, 3.1, 0.0),
            ("CG", "C", 2.5, 4.2, 0.0),
            ("CD1", "C", 3.7, 4.3, 0.0),
            ("CD2", "C", 1.9, 5.3, 0.0),
            ("CE1", "C", 4.2, 5.4, 0.0),
            ("CE2", "C", 2.4, 6.4, 0.0),
            ("CZ", "C", 3.6, 6.5, 0.0),
        ],
    }
    lines = []
    serial = 1
    for rid, (rname, atoms) in enumerate(residues.items(), start=1):
        for name, elem, dx, dy, dz in atoms:
            xyz = center + np.array([dx, dy, dz]) * 1.6
            nm = name if len(name) == 4 else f" {name:<3}"
            lines.append(
                f"ATOM  {serial:>5} {nm} {rname:>3} A{rid:>4}    "
                f"{xyz[0]:8.3f}{xyz[1]:8.3f}{xyz[2]:8.3f}{1.0:6.2f}{0.0:6.2f}"
                f"          {elem:>2}"
            )
            serial += 1
    lines.extend(["TER", "END"])
    rec_pdb = td / "receptor.pdb"
    rec_pdb.write_text("\n".join(lines) + "\n")

    receptor = _load_structure(rec_pdb, "receptor")
    ligand = _load_structure(lig_sdf, "ligand")
    orig_ligand = ligand.coordinates[0].to(torch.float64)
    pocket = _parse_pocket(
        None, orig_ligand, [atom.element for atom in ligand.atoms]
    )
    prepared_rec, prepared_lig, _ = prepare_scoring_systems(
        receptor, ligand, pocket=pocket
    )
    prepared_rec, _ = crop_receptor_to_pocket(
        prepared_rec,
        pocket,
        pair_cutoff_angstrom=MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
        margin_angstrom=4.0,
    )
    topo = detect_nested_rotatable_bonds(prepared_lig)
    session = ScorerV2Session(
        prepared_rec,
        prepared_lig,
        pocket["center"],
        pocket["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    ctx = R2ComplexContext.from_prepared(
        prepared_rec,
        prepared_lig,
        session,
        ligand_reference_coordinates=prepared_lig.coordinates[0],
    )
    pose = np.asarray(
        prepared_lig.coordinates[0].detach().cpu().numpy(), dtype=np.float64
    )
    terms = session.score_terms(pose, soft_core=False)
    return {
        "receptor_pdb": rec_pdb,
        "ligand_sdf": lig_sdf,
        "pocket": pocket,
        "ctx": ctx,
        "pose": pose,
        "terms": terms,
    }


def _transform_context(ctx: R2ComplexContext, R: np.ndarray, t: np.ndarray):
    def tf(points: np.ndarray) -> np.ndarray:
        return points @ R.T + t

    rings = tuple(
        {
            **rr,
            "centroid": tf(np.asarray(rr["centroid"])),
            "normal": np.asarray(rr["normal"]) @ R.T,
        }
        for rr in ctx.rec_aromatic_rings
    )
    charged = (
        tf(ctx.rec_charged_xyz)
        if ctx.rec_charged_xyz.size
        else ctx.rec_charged_xyz
    )
    return dataclasses.replace(
        ctx,
        rec_heavy_coords=tf(ctx.rec_heavy_coords),
        rec_all_coords=tf(ctx.rec_all_coords),
        rec_charged_xyz=charged,
        rec_donor_dirs=ctx.rec_donor_dirs @ R.T,
        rec_aromatic_rings=rings,
    )


def test_feature_contract_sign_constraints_and_forbidden_features() -> None:
    assert N_FEATURES == 23
    assert len(FEATURE_NAMES) == 23
    assert len(SIGN_CONSTRAINTS) == 23
    assert tuple(FEATURE_NAMES) == (
        "scorer_v2_gauss1",
        "scorer_v2_gauss2",
        "scorer_v2_repulsion",
        "scorer_v2_hydrophobic",
        "scorer_v2_hbond",
        "directional_hbond_strength",
        "elec_4r_clipped",
        "salt_bridge_count",
        "buried_lig_heavy_fraction",
        "mmff_sp_rel_log1p",
        "mmff_sp_rel_cap15",
        "E_int_repulsive_only",
        "buried_unsatisfied_polar_frac",
        "pi_pi_tshape_count",
        "halogen_bond_count",
        "hyd_hyd_shell_0",
        "hyd_hyd_shell_1",
        "hyd_hyd_shell_2",
        "hyd_hyd_shell_3",
        "polar_attr_shell_0",
        "polar_attr_shell_1",
        "polar_attr_shell_2",
        "polar_attr_shell_3",
    )
    for forbidden in FORBIDDEN_FEATURE_NAMES:
        assert all(forbidden not in name for name in FEATURE_NAMES)
        assert all("zscore" not in name for name in FEATURE_NAMES)
    assert SIGN_BY_NAME["scorer_v2_repulsion"] == 1
    assert SIGN_BY_NAME["directional_hbond_strength"] == -1
    assert SIGN_BY_NAME["mmff_sp_rel_log1p"] == 1
    assert SIGN_BY_NAME["mmff_sp_rel_cap15"] == 1
    assert SIGN_BY_NAME["E_int_repulsive_only"] == 1
    assert SIGN_BY_NAME["buried_unsatisfied_polar_frac"] == 1
    assert SIGN_BY_NAME["salt_bridge_count"] == -1
    assert SIGN_BY_NAME["buried_lig_heavy_fraction"] == -1


def test_linear_sign_constraint_validation_and_gbdt_traversal() -> None:
    # benefit feature (-1 constraint) with positive weight must fail
    bad_benefit = [0.0] * N_FEATURES
    bad_benefit[FEATURE_INDEX["directional_hbond_strength"]] = 1.0
    with pytest.raises(ValueError):
        LinearRescorerR2(FEATURE_NAMES, bad_benefit)
    # penalty feature with negative weight must fail
    bad_weights = [0.0] * N_FEATURES
    bad_weights[FEATURE_INDEX["scorer_v2_repulsion"]] = -1.0
    with pytest.raises(ValueError):
        validate_sign_constraints(bad_weights, SIGN_CONSTRAINTS)
    good_weights = [0.0] * N_FEATURES
    good_weights[FEATURE_INDEX["scorer_v2_repulsion"]] = 0.25
    good_weights[FEATURE_INDEX["directional_hbond_strength"]] = -0.5
    model = LinearRescorerR2(FEATURE_NAMES, good_weights, intercept=0.1)
    x = np.zeros((2, N_FEATURES), dtype=np.float64)
    x[0, FEATURE_INDEX["scorer_v2_repulsion"]] = 2.0
    x[1, FEATURE_INDEX["directional_hbond_strength"]] = 2.0
    pred = model.predict(x)
    assert pred[0] == pytest.approx(0.1 + 0.5)
    assert pred[1] == pytest.approx(0.1 - 1.0)
    # pure Python shallow-tree GBDT traversal
    payload = {
        "model_type": "gbdt_r2",
        "feature_names": list(FEATURE_NAMES),
        "monotone_constraints": list(SIGN_CONSTRAINTS),
        "members": [
            {
                "seed": 7,
                "trees": [
                    {
                        "root": 0,
                        "feature": [0, -1, -1],
                        "threshold": [0.0, 0.0, 0.0],
                        "left": [1, -1, -1],
                        "right": [2, -1, -1],
                        "value": [0.0, -2.0, 3.0],
                    }
                ],
            }
        ],
    }
    gbdt = GBDTRescorerR2(payload)
    xx = np.zeros((2, N_FEATURES), dtype=np.float64)
    xx[0, 0] = -1.0
    xx[1, 0] = 1.0
    out = gbdt.predict(xx)
    assert out.tolist() == [-2.0, 3.0]
    loaded = load_rescorer_r2_model(payload)
    assert isinstance(loaded, GBDTRescorerR2)


def test_se3_invariance_of_all_23_features_and_delta_e() -> None:
    with tempfile.TemporaryDirectory(prefix="step4_r2_se3_") as td:
        comp = _build_synthetic_complex(Path(td))
        ctx = comp["ctx"]
        pose = comp["pose"]
        pose_b = pose + np.array([0.4, -0.2, 0.1], dtype=np.float64)
        angle = 0.77
        c, s = math.cos(angle), math.sin(angle)
        a2 = 0.31 * angle
        c2, s2 = math.cos(a2), math.sin(a2)
        Rx = np.array([[1.0, 0.0, 0.0], [0.0, c2, -s2], [0.0, s2, c2]])
        Rz = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
        R = Rz @ Rx
        t = np.array([12.3, -4.2, 7.7], dtype=np.float64)
        moved_ctx = _transform_context(ctx, R, t)
        raw_a = compute_pose_raw_features(ctx, pose, comp["terms"])
        raw_b = compute_pose_raw_features(ctx, pose_b, comp["terms"])
        raw_a_m = compute_pose_raw_features(
            moved_ctx, pose @ R.T + t, comp["terms"]
        )
        raw_b_m = compute_pose_raw_features(
            moved_ctx, pose_b @ R.T + t, comp["terms"]
        )
        for name in FEATURE_NAMES:
            if name.startswith("mmff_sp_rel_"):
                continue
            key = "mmff_sp_energy" if name == "mmff_sp_rel_log1p" else name
            assert abs(float(raw_a[key]) - float(raw_a_m[key])) < 1.0e-10, name
            assert abs(float(raw_b[key]) - float(raw_b_m[key])) < 1.0e-10, name
        mat = normalize_complex_features([raw_a, raw_b], [True, True])
        mat_m = normalize_complex_features(
            [raw_a_m, raw_b_m], [True, True]
        )
        assert mat.shape == (2, 23)
        assert float(np.max(np.abs(mat - mat_m))) < 1.0e-10
        # median-centering contract (except mmff pool-min relative features)
        for name in FEATURE_NAMES:
            if name.startswith("mmff_sp_rel_"):
                continue
            j = FEATURE_INDEX[name]
            assert abs(float(np.median(mat[:, j]))) < 1.0e-12, name
        weights = np.zeros(N_FEATURES, dtype=np.float64)
        for i, sign in enumerate(SIGN_CONSTRAINTS):
            weights[i] = 0.05 if sign >= 0 else -0.05
        model = LinearRescorerR2(FEATURE_NAMES, weights.tolist(), intercept=0.0)
        delta = model.predict(mat)
        delta_m = model.predict(mat_m)
        assert float(np.max(np.abs(delta - delta_m))) < 1.0e-10
        # also check an inference-time tree model on transformed features
        tree_payload = {
            "model_type": "gbdt_r2",
            "feature_names": list(FEATURE_NAMES),
            "monotone_constraints": list(SIGN_CONSTRAINTS),
            "members": [
                {
                    "seed": 7,
                    "trees": [
                        {
                            "root": 0,
                            "feature": [FEATURE_INDEX["scorer_v2_repulsion"], -1, -1],
                            "threshold": [0.0, 0.0, 0.0],
                            "left": [1, -1, -1],
                            "right": [2, -1, -1],
                            "value": [0.0, -0.3, 0.7],
                        }
                    ],
                }
            ],
        }
        gbdt = GBDTRescorerR2(tree_payload)
        gd = gbdt.predict(mat)
        gd_m = gbdt.predict(mat_m)
        assert float(np.max(np.abs(gd - gd_m))) < 1.0e-10


def test_normalization_mmff_pool_min_and_median_center() -> None:
    raws = [
        {
            "scorer_v2_gauss1": -1.0,
            "scorer_v2_gauss2": 0.0,
            "scorer_v2_repulsion": 0.5,
            "scorer_v2_hydrophobic": -2.0,
            "scorer_v2_hbond": -3.0,
            "directional_hbond_strength": 1.0,
            "elec_4r_clipped": 2.0,
            "salt_bridge_count": 1.0,
            "buried_lig_heavy_fraction": 0.8,
            "mmff_sp_energy": 10.0,
            "E_int_repulsive_only": 0.2,
            "buried_unsatisfied_polar_frac": 0.1,
            "pi_pi_tshape_count": 0.0,
            "halogen_bond_count": 0.0,
            "hyd_hyd_shell_0": 0.1,
            "hyd_hyd_shell_1": 0.2,
            "hyd_hyd_shell_2": 0.3,
            "hyd_hyd_shell_3": 0.4,
            "polar_attr_shell_0": 0.0,
            "polar_attr_shell_1": 0.1,
            "polar_attr_shell_2": 0.2,
            "polar_attr_shell_3": 0.3,
        },
        {
            "scorer_v2_gauss1": -3.0,
            "scorer_v2_gauss2": 1.0,
            "scorer_v2_repulsion": 2.5,
            "scorer_v2_hydrophobic": 0.0,
            "scorer_v2_hbond": -1.0,
            "directional_hbond_strength": 0.0,
            "elec_4r_clipped": 6.0,
            "salt_bridge_count": 3.0,
            "buried_lig_heavy_fraction": 0.2,
            "mmff_sp_energy": 40.0,
            "E_int_repulsive_only": 1.2,
            "buried_unsatisfied_polar_frac": 0.5,
            "pi_pi_tshape_count": 2.0,
            "halogen_bond_count": 1.0,
            "hyd_hyd_shell_0": 0.0,
            "hyd_hyd_shell_1": 0.0,
            "hyd_hyd_shell_2": 0.0,
            "hyd_hyd_shell_3": 0.0,
            "polar_attr_shell_0": 0.0,
            "polar_attr_shell_1": 0.0,
            "polar_attr_shell_2": 0.0,
            "polar_attr_shell_3": 0.0,
        },
    ]
    mat = normalize_complex_features(raws, [True, False])
    # valid pool median uses only pose 0 -> pose0 centered 0, pose1 relative
    assert mat[0, FEATURE_INDEX["scorer_v2_gauss1"]] == pytest.approx(0.0)
    assert mat[1, FEATURE_INDEX["scorer_v2_gauss1"]] == pytest.approx(-2.0)
    # mmff pool-min relative over valid pool: pose0=0, pose1 log1p(30)
    assert mat[0, FEATURE_INDEX["mmff_sp_rel_log1p"]] == pytest.approx(0.0)
    assert mat[1, FEATURE_INDEX["mmff_sp_rel_log1p"]] == pytest.approx(
        math.log1p(30.0)
    )
    assert mat[1, FEATURE_INDEX["mmff_sp_rel_cap15"]] == pytest.approx(15.0)


def test_pipeline_integration_with_frozen_linear_model() -> None:
    with tempfile.TemporaryDirectory(prefix="step4_r2_pipe_") as td:
        td_path = Path(td)
        comp = _build_synthetic_complex(td_path)
        weights = [0.0] * N_FEATURES
        weights[FEATURE_INDEX["scorer_v2_repulsion"]] = 0.01
        model = LinearRescorerR2(FEATURE_NAMES, weights, intercept=0.0)
        out_dir = td_path / "run"
        result = run_docking_pipeline(
            comp["receptor_pdb"],
            comp["ligand_sdf"],
            out_dir,
            pocket=comp["pocket"],
            top_k=5,
            refine=False,
            scorer_version="v2",
            scorer_v2_config=ScorerV2Config(),
            search_engine="ils",
            ils_exhaustiveness=4,
            ils_mc_steps=0,
            ils_n_polish=4,
            ils_thread_count=1,
            ils_grid_spacing=0.30,
            rescorer_r2_enabled=True,
            rescorer_r2_model=model,
        )
        assert result.get("status") == "ok"
        payload = json.loads(Path(result["top_poses_json_path"]).read_text())
        poses = payload["all_polished_poses"]
        assert len(poses) >= 1
        for pose in poses:
            assert len(pose["rescorer_r2_features"]) == 23
            assert math.isfinite(float(pose["rescore_delta"]))
            assert float(pose["rescore_score"]) == pytest.approx(
                float(pose["score"]) + float(pose["rescore_delta"])
            )
        summary = result.get("rescorer_r2")
        assert summary is not None
        assert summary["feature_dim"] == 23
        assert summary["model_applied"] is True
        assert summary["claim_safe"] is False
        # valid-first ordering: invalid poses never precede valid ones
        seen_invalid = False
        for pose in poses:
            valid = bool(pose["validity"].get("valid"))
            if not valid:
                seen_invalid = True
            elif seen_invalid:
                raise AssertionError("valid pose ranked after an invalid pose")


def test_bundled_v040_default_linear_model_and_pipeline_default_keyword() -> None:
    from betelgeuze_engine_v2.docking.rescorer_r2 import (
        DEFAULT_RESCORER_R2_MODEL_PATH,
        load_default_rescorer_r2_model,
    )

    assert DEFAULT_RESCORER_R2_MODEL_PATH.is_file()
    raw = json.loads(DEFAULT_RESCORER_R2_MODEL_PATH.read_text(encoding="utf-8"))
    assert raw["claim_safe"] is False
    assert raw["calibrated"] is False
    assert raw["scientifically_validated"] is False
    assert raw["scientific_validity_green"] is False
    assert raw["product_qualified"] is False
    assert raw["physical_sign_violations"] == 0
    model = load_default_rescorer_r2_model()
    assert isinstance(model, LinearRescorerR2)
    assert model.weights.shape == (N_FEATURES,)
    validate_sign_constraints(model.weights, SIGN_CONSTRAINTS)
    loaded_kw = load_rescorer_r2_model("default")
    assert isinstance(loaded_kw, LinearRescorerR2)
    assert np.array_equal(loaded_kw.weights, model.weights)

    with tempfile.TemporaryDirectory(prefix="step4_r2_bundled_") as td:
        td_path = Path(td)
        comp = _build_synthetic_complex(td_path)
        result = run_docking_pipeline(
            comp["receptor_pdb"],
            comp["ligand_sdf"],
            td_path / "run",
            pocket=comp["pocket"],
            top_k=3,
            refine=False,
            scorer_version="v2",
            scorer_v2_config=ScorerV2Config(),
            search_engine="ils",
            ils_exhaustiveness=4,
            ils_mc_steps=0,
            ils_n_polish=4,
            ils_thread_count=1,
            ils_grid_spacing=0.30,
            rescorer_r2_enabled=True,
            rescorer_r2_model="default",
        )
        assert result.get("status") == "ok"
        assert result["rescorer_r2"]["model_applied"] is True
        assert result["rescorer_r2"]["claim_safe"] is False


def test_fast_feature_extraction_matches_bruteforce_reference() -> None:
    from betelgeuze_engine_v2.docking.rescorer_r2 import _mmff_single_point

    with tempfile.TemporaryDirectory(prefix="step4_r2_parity_") as td:
        comp = _build_synthetic_complex(Path(td))
        ctx = comp["ctx"]
        pose = comp["pose"]
        raw = compute_pose_raw_features(ctx, pose, comp["terms"])
        # Compare cached ForceField vs fresh ForceField rebuild
        ctx_no_ff = dataclasses.replace(ctx, rdkit_ff=None)
        mmff_ref = _mmff_single_point(ctx_no_ff, pose)
        assert abs(raw["mmff_sp_energy"] - mmff_ref) < 1.0e-12
        # Compare bounding-box cropped electrostatics vs full brute-force pairs
        ql, qr = ctx.lig_charges, ctx.rec_all_charges
        sl, sr = np.nonzero(ql != 0.0)[0], np.nonzero(qr != 0.0)[0]
        if sl.size and sr.size:
            lp, rp = pose[sl], ctx.rec_all_coords[sr]
            d2 = np.sum((lp[:, None, :] - rp[None, :, :]) ** 2, axis=-1)
            msk = d2 < 64.0
            elec_ref = float(
                np.sum(
                    (332.0637 / 4.0)
                    * (ql[sl][:, None] * qr[sr][None, :])[msk]
                    / (d2[msk] + 1.0)
                )
            )
            elec_ref = max(-15.0, min(15.0, elec_ref))
        else:
            elec_ref = 0.0
        assert abs(raw["elec_4r_clipped"] - elec_ref) < 1.0e-11


def test_lightweight_ring_conformers_deterministic_without_wallclock_cutoff() -> None:
    from betelgeuze_app.docking_conformers import (
        generate_lightweight_ring_conformers,
    )

    mol = Chem.AddHs(Chem.MolFromSmiles("C1CCCCC1NCC(=O)O"))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    AllChem.UFFOptimizeMolecule(mol)
    with tempfile.TemporaryDirectory(prefix="step4_r2_ring_det_") as td:
        sdf = Path(td) / "ring.sdf"
        w = Chem.SDWriter(str(sdf))
        w.write(mol)
        w.close()
        lig = _load_structure(sdf, "ligand")
        coords = lig.coordinates[0].to(torch.float64)
        c1, m1 = generate_lightweight_ring_conformers(
            lig, coords, max_conformers=3, seed=7, max_attempts=2
        )
        c2, m2 = generate_lightweight_ring_conformers(
            lig, coords, max_conformers=3, seed=7, max_attempts=2
        )
        assert m1["timed_out"] is False
        assert m2["timed_out"] is False
        assert len(c1) == len(c2) >= 1
        for a, b in zip(c1, c2):
            assert torch.equal(a, b)
