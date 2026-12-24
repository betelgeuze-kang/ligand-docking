"""Step 4 Round 3 tests: SE(3)-invariant 3D pairwise residual potential.

Covers:
  - SE(3) invariance of pair features and DeltaE_pair_NN (< 1e-10)
  - PyTorch GPU vs pure CPU production inference parity (< 1e-5)
  - parameter cap <= 50,000 per ensemble member
  - bounded residual |DeltaE| <= 5.0 kcal/mol
  - pipeline integration valid_first ordering and claim_safe=False
"""

from __future__ import annotations

import dataclasses
import json
import math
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
from betelgeuze_engine_v2.docking.rescorer_r2 import R2ComplexContext
from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
    ALPHA_MAX_DEFAULT,
    N_LIG_TYPES,
    N_REC_TYPES,
    PAIR_CUTOFF,
    RBF_CENTERS,
    RBF_SIGMA,
    PairNNComplexContext,
    PairNNRescorerR3,
    bounded_residual,
    build_pair_context,
    extract_pair_geometry,
    load_default_rescorer_r3_model,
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
    center = lig_xyz[[a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() > 1]].mean(axis=0)
    residues = {
        "SER": [
            ("N", "N", -2.5, -1.0, 0.0), ("CA", "C", -1.6, -0.2, 0.0),
            ("C", "C", -0.3, -0.9, 0.0), ("O", "O", -0.2, -2.1, 0.0),
            ("CB", "C", -1.9, 1.2, 0.0), ("OG", "O", -1.0, 2.0, 0.0),
        ],
        "ASP": [
            ("N", "N", 2.5, -1.0, 0.0), ("CA", "C", 1.6, -0.2, 0.0),
            ("C", "C", 0.3, -0.9, 0.0), ("O", "O", 0.2, -2.1, 0.0),
            ("CB", "C", 1.9, 1.2, 0.0), ("CG", "C", 2.5, 2.0, 0.0),
            ("OD1", "O", 3.6, 1.8, 0.0), ("OD2", "O", 2.0, 2.9, 0.0),
        ],
        "PHE": [
            ("N", "N", 0.0, 4.0, 0.0), ("CA", "C", 0.5, 3.0, 0.0),
            ("C", "C", 0.0, 2.0, 0.0), ("O", "O", -1.0, 2.0, 0.0),
            ("CB", "C", 1.9, 3.1, 0.0), ("CG", "C", 2.5, 4.2, 0.0),
            ("CD1", "C", 3.7, 4.3, 0.0), ("CD2", "C", 1.9, 5.3, 0.0),
            ("CE1", "C", 4.2, 5.4, 0.0), ("CE2", "C", 2.4, 6.4, 0.0),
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
    pocket = _parse_pocket(None, orig_ligand, [atom.element for atom in ligand.atoms])
    prepared_rec, prepared_lig, _ = prepare_scoring_systems(receptor, ligand, pocket=pocket)
    prepared_rec, _ = crop_receptor_to_pocket(
        prepared_rec, pocket,
        pair_cutoff_angstrom=MAX_SCORER_PAIR_CUTOFF_ANGSTROM, margin_angstrom=4.0,
    )
    topo = detect_nested_rotatable_bonds(prepared_lig)
    session = ScorerV2Session(
        prepared_rec, prepared_lig, pocket["center"], pocket["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(), config=ScorerV2Config(),
    )
    ctx = R2ComplexContext.from_prepared(
        prepared_rec, prepared_lig, session,
        ligand_reference_coordinates=prepared_lig.coordinates[0],
    )
    pose = np.asarray(prepared_lig.coordinates[0].detach().cpu().numpy(), dtype=np.float64)
    return {
        "receptor_pdb": rec_pdb, "ligand_sdf": lig_sdf, "pocket": pocket,
        "ctx": ctx, "pose": pose,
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
    charged = tf(ctx.rec_charged_xyz) if ctx.rec_charged_xyz.size else ctx.rec_charged_xyz
    return dataclasses.replace(
        ctx,
        rec_heavy_coords=tf(ctx.rec_heavy_coords),
        rec_all_coords=tf(ctx.rec_all_coords),
        rec_charged_xyz=charged,
        rec_donor_dirs=ctx.rec_donor_dirs @ R.T,
        rec_aromatic_rings=rings,
    )


def _synthetic_geometry(n_poses=3, n_pairs=7, seed=7):
    rng = np.random.RandomState(seed)
    out = []
    for _ in range(n_poses):
        r = rng.uniform(1.5, 5.9, size=n_pairs).astype(np.float64)
        fc = 0.5 * (1.0 + np.cos(np.pi * r / PAIR_CUTOFF))
        out.append({
            "lig_type": rng.randint(0, N_LIG_TYPES, size=n_pairs).astype(np.int64),
            "rec_type": rng.randint(0, N_REC_TYPES, size=n_pairs).astype(np.int64),
            "r": r,
            "s": rng.uniform(-1.5, 3.0, size=n_pairs),
            "elec": rng.uniform(-1.0, 1.0, size=n_pairs),
            "fc": fc,
            "dirs": rng.uniform(-1.0, 1.0, size=(n_pairs, 5)),
            "n_heavy": 12,
        })
    return out


def _torch_member_from_payload(member: dict, device: torch.device):
    import torch.nn as nn
    import torch.nn.functional as F

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.d_emb = int(member["d_emb"])
            self.lig_emb = nn.Embedding(N_LIG_TYPES, self.d_emb)
            self.rec_emb = nn.Embedding(N_REC_TYPES, self.d_emb)
            h1, h2 = int(member["hidden"][0]), int(member["hidden"][1])
            d_in = 2 * self.d_emb + 23
            self.w1 = nn.Linear(d_in, h1)
            self.w2 = nn.Linear(h1, h2)
            self.w3 = nn.Linear(h2, 1)
            with torch.no_grad():
                self.lig_emb.weight.copy_(torch.tensor(member["lig_emb"]))
                self.rec_emb.weight.copy_(torch.tensor(member["rec_emb"]))
                self.w1.weight.copy_(torch.tensor(member["w1"]))
                self.w1.bias.copy_(torch.tensor(member["b1"]))
                self.w2.weight.copy_(torch.tensor(member["w2"]))
                self.w2.bias.copy_(torch.tensor(member["b2"]))
                self.w3.weight.copy_(torch.tensor(member["w3"]))
                self.w3.bias.copy_(torch.tensor(member["b3"]))

        def pair_out(self, feat, fc, lt, rt):
            x = torch.cat([self.lig_emb(lt), self.rec_emb(rt), feat], dim=1)
            h = F.silu(self.w1(x))
            h = F.silu(self.w2(h))
            out = self.w3(h)[:, 0]
            return out * fc

    net = Net().to(device).eval()
    return net


def _torch_ensemble_delta(model: PairNNRescorerR3, geoms, device):
    nets = [_torch_member_from_payload(m, device) for m in model.payload["members"]]
    centers = torch.tensor(RBF_CENTERS, dtype=torch.float32, device=device)
    feats, fcs, lts, rts, ptr = [], [], [], [], [0]
    for g in geoms:
        r = torch.tensor(g["r"], dtype=torch.float32, device=device)
        fc = torch.tensor(g["fc"], dtype=torch.float32, device=device)
        feat = torch.cat([
            torch.exp(-0.5 * ((r[:, None] - centers[None, :]) / RBF_SIGMA) ** 2) * fc[:, None],
            torch.tensor(g["s"], dtype=torch.float32, device=device)[:, None],
            torch.tensor(g["elec"], dtype=torch.float32, device=device)[:, None],
            torch.tensor(g["dirs"], dtype=torch.float32, device=device),
        ], dim=1)
        feats.append(feat); fcs.append(fc)
        lts.append(torch.tensor(g["lig_type"], dtype=torch.long, device=device))
        rts.append(torch.tensor(g["rec_type"], dtype=torch.long, device=device))
        ptr.append(ptr[-1] + len(g["r"]))
    feat = torch.cat(feats); fc = torch.cat(fcs); lt = torch.cat(lts); rt = torch.cat(rts)
    ptr_t = torch.tensor(ptr, dtype=torch.long, device=device)
    raw_avg = torch.zeros(len(geoms), dtype=torch.float32, device=device)
    for net in nets:
        with torch.no_grad():
            po = net.pair_out(feat, fc, lt, rt)
            # segment sum per pose
            pid = torch.repeat_interleave(
                torch.arange(len(geoms), dtype=torch.long, device=device),
                ptr_t[1:] - ptr_t[:-1],
            )
            raw = torch.zeros(len(geoms), dtype=torch.float32, device=device)
            raw.index_add_(0, pid, po)
            if model.normalization == "sqrt_n_heavy":
                raw = raw / math.sqrt(float(geoms[0]["n_heavy"]))
            raw_avg = raw_avg + raw
    raw_avg = raw_avg / len(nets)
    return (model.alpha_max * torch.tanh(raw_avg / model.alpha_max)).detach().cpu().numpy()


def test_parameter_cap_and_architecture() -> None:
    model = load_default_rescorer_r3_model()
    counts = model.member_param_counts
    assert model.n_members == 3
    assert counts == [3753, 3753, 3753]
    assert all(c <= 50000 for c in counts)
    assert model.alpha_max == pytest.approx(5.0)
    assert model.d_emb == 8
    assert tuple(model.hidden) == (48, 32)


def test_se3_invariance_of_pair_features_and_delta_e() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        info = _build_synthetic_complex(Path(td))
        ctx = info["ctx"]
        pctx = build_pair_context(ctx)
        pose = info["pose"]
        g0 = extract_pair_geometry(ctx, pctx, pose)
        angles = np.array([0.41, -1.07, 2.33])
        Rx = np.array([[1, 0, 0], [0, math.cos(angles[0]), -math.sin(angles[0])], [0, math.sin(angles[0]), math.cos(angles[0])]])
        Ry = np.array([[math.cos(angles[1]), 0, math.sin(angles[1])], [0, 1, 0], [-math.sin(angles[1]), 0, math.cos(angles[1])]])
        Rz = np.array([[math.cos(angles[2]), -math.sin(angles[2]), 0], [math.sin(angles[2]), math.cos(angles[2]), 0], [0, 0, 1]])
        R = Rz @ Ry @ Rx
        assert abs(np.linalg.det(R) - 1.0) < 1e-12
        t = np.array([7.3, -4.1, 2.2])
        ctx2 = _transform_context(ctx, R, t)
        pctx2 = build_pair_context(ctx2)
        pose2 = pose @ R.T + t
        g2 = extract_pair_geometry(ctx2, pctx2, pose2)
        model = load_default_rescorer_r3_model()
        de0 = model.predict_geometry([g0])[0]
        de2 = model.predict_geometry([g2])[0]
        assert abs(float(de0) - float(de2)) < 1e-10
        # all shared geometric features invariant
        for key in ("r", "s", "elec", "fc", "dirs"):
            if g0[key].shape == g2[key].shape:
                assert np.max(np.abs(g0[key] - g2[key])) < 1e-10
        assert np.array_equal(g0["lig_type"], g2["lig_type"])
        assert np.array_equal(g0["rec_type"], g2["rec_type"])


def test_gpu_vs_cpu_inference_parity() -> None:
    model = load_default_rescorer_r3_model()
    geoms = _synthetic_geometry(n_poses=4, n_pairs=37, seed=17)
    cpu_delta = model.predict_geometry(geoms)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    gpu_delta = _torch_ensemble_delta(model, geoms, device)
    assert cpu_delta.shape == gpu_delta.shape
    assert float(np.max(np.abs(cpu_delta - gpu_delta))) < 1e-5


def test_bounded_residual_and_inference_bounds() -> None:
    model = load_default_rescorer_r3_model()
    vals = np.array([-1e6, -100.0, 0.0, 100.0, 1e6], dtype=np.float64)
    out = bounded_residual(vals, ALPHA_MAX_DEFAULT)
    assert np.all(np.isfinite(out))
    assert float(np.max(np.abs(out))) <= ALPHA_MAX_DEFAULT + 1e-12
    # extreme pair geometry must remain bounded
    g = {
        "lig_type": np.zeros(200, dtype=np.int64),
        "rec_type": np.zeros(200, dtype=np.int64),
        "r": np.full(200, 0.1, dtype=np.float64),
        "s": np.full(200, -3.0, dtype=np.float64),
        "elec": np.full(200, 1e6, dtype=np.float64),
        "fc": np.ones(200, dtype=np.float64),
        "dirs": np.ones((200, 5), dtype=np.float64),
        "n_heavy": 10,
    }
    delta = model.predict_geometry([g])
    assert np.all(np.isfinite(delta))
    assert float(np.max(np.abs(delta))) <= model.alpha_max + 1e-9


def test_pipeline_integration_valid_first_and_claim_safe_false() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        info = _build_synthetic_complex(Path(td))
        model_path = Path(__file__).resolve().parents[2] / "betelgeuze_engine_v2" / "docking" / "rescorer_r3_pair_nn_ensemble.json"
        result = run_docking_pipeline(
            info["receptor_pdb"], info["ligand_sdf"], Path(td) / "out",
            pocket=info["pocket"], top_k=3, refine=True,
            scorer_version="v2", scorer_v2_config=ScorerV2Config(),
            search_engine="ils", ils_exhaustiveness=2, ils_mc_steps=0,
            ils_n_polish=4, ils_thread_count=2, ils_grid_spacing=0.40,
            rescorer_r2_enabled=True, rescorer_r2_model="default",
            rescorer_r3_model=str(model_path),
        )
        assert result["status"] == "ok"
        assert result["claim_safe"] is False
        r3 = result.get("rescorer_r3")
        assert r3 is not None and r3["enabled"] is True
        assert r3["claim_safe"] is False
        assert r3["n_members"] == 3
        assert all(p <= 50000 for p in r3["params_per_member"])
        tp = json.loads(Path(result["top_poses_json_path"]).read_text())
        assert tp["claim_safe"] is False
        allp = tp["all_polished_poses"]
        seen_invalid = False
        for p in allp:
            valid = bool(p["validity"]["valid"])
            if not valid:
                seen_invalid = True
            else:
                assert not seen_invalid, "valid_first ordering violated"
            assert "rescorer_r3_delta" in p
            assert "rescorer_r3_score" in p
            assert abs(float(p["rescorer_r3_delta"])) <= 5.0 + 1e-9
            assert abs(float(p["rescorer_r3_score"]) - (float(p["rescore_score"]) + float(p["rescorer_r3_delta"]))) < 1e-6


def test_r35_mc_b0_contract_se3_invariance_and_bounds() -> None:
    import tempfile
    from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
        DEFAULT_RESCORER_R35_MODEL_PATH,
        MultiChannelPairPoseRescorerR35,
        load_default_rescorer_r35_model,
        load_rescorer_r3_model,
    )

    assert DEFAULT_RESCORER_R35_MODEL_PATH.is_file()
    raw = json.loads(DEFAULT_RESCORER_R35_MODEL_PATH.read_text(encoding="utf-8"))
    assert raw["claim_safe"] is False
    assert raw["calibrated"] is False
    assert raw["scientifically_validated"] is False
    assert raw["scientific_validity_green"] is False
    assert raw["product_qualified"] is False
    model = load_default_rescorer_r35_model()
    assert isinstance(model, MultiChannelPairPoseRescorerR35)
    assert model.anchor == "b0"
    assert model.n_members == 3
    assert all(p <= 50000 for p in model.member_param_counts)
    assert isinstance(load_rescorer_r3_model("r35"), MultiChannelPairPoseRescorerR35)

    with tempfile.TemporaryDirectory() as td:
        info = _build_synthetic_complex(Path(td))
        ctx = info["ctx"]
        pctx = build_pair_context(ctx)
        pose = info["pose"]
        g0 = extract_pair_geometry(ctx, pctx, pose)
        ang = 0.83
        c, s = math.cos(ang), math.sin(ang)
        R = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
        t = np.array([-7.5, 4.2, 9.1], dtype=np.float64)
        moved_ctx = _transform_context(ctx, R, t)
        moved_pctx = build_pair_context(moved_ctx)
        g1 = extract_pair_geometry(moved_ctx, moved_pctx, pose @ R.T + t)
        r2f = np.zeros((1, 23), dtype=np.float32)
        d0 = model.predict_geometry([g0], r2_features=r2f)
        d1 = model.predict_geometry([g1], r2_features=r2f)
        assert float(np.max(np.abs(d0 - d1))) < 1e-6
        assert float(np.max(np.abs(d0))) <= model.alpha_max + 1e-9


def test_pipeline_r35_pose_index_alignment_no_scramble() -> None:
    import tempfile
    from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
        load_default_rescorer_r35_model,
    )

    with tempfile.TemporaryDirectory() as td:
        info = _build_synthetic_complex(Path(td))
        result = run_docking_pipeline(
            info["receptor_pdb"], info["ligand_sdf"], Path(td) / "out_r35",
            pocket=info["pocket"], top_k=3, refine=True,
            scorer_version="v2", scorer_v2_config=ScorerV2Config(),
            search_engine="ils", ils_exhaustiveness=4, ils_mc_steps=0,
            ils_n_polish=8, ils_thread_count=2, ils_grid_spacing=0.35,
            rescorer_r2_enabled=True, rescorer_r2_model="default",
            rescorer_r3_model="r35",
        )
        assert result["status"] == "ok"
        assert result["claim_safe"] is False
        tp = json.loads(Path(result["top_poses_json_path"]).read_text())
        allp = tp["all_polished_poses"]
        assert len(allp) >= 2
        ctx = info["ctx"]
        pctx = build_pair_context(ctx)
        model = load_default_rescorer_r35_model()
        # Recompute R3.5 deltas directly from each returned pose's own coordinates & r2 features
        # to prove 1:1 pose index alignment after 4R-Linear sorting (guards against zip scramble).
        re_geoms = [
            extract_pair_geometry(ctx, pctx, np.asarray(p["coordinates"], dtype=np.float64))
            for p in allp
        ]
        re_r2 = np.asarray([p["rescorer_r2_features"] for p in allp], dtype=np.float32)
        re_deltas = model.predict_geometry(re_geoms, r2_features=re_r2)
        for p, rd in zip(allp, re_deltas):
            assert abs(float(p["rescorer_r3_delta"]) - float(rd)) < 1e-4, (
                f"pose index scramble detected on {p['candidate_id']}: "
                f"pipeline={p['rescorer_r3_delta']} vs recomputed={rd}"
            )
            assert abs(
                float(p["rescorer_r3_score"]) - (float(p["score"]) + float(p["rescorer_r3_delta"]))
            ) < 1e-6


def test_pipeline_r2_features_index_alignment_all_polished_poses() -> None:
    """Gate 1A: every returned pose's R2 23-D features must be recomputable
    independently from that pose's own coordinates after evaluated.sort()."""
    import tempfile
    from betelgeuze_engine_v2.docking.rescorer_r2 import (
        compute_pose_raw_features,
        normalize_complex_features,
    )
    from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
        load_default_rescorer_r35_model,
    )

    with tempfile.TemporaryDirectory() as td:
        info = _build_synthetic_complex(Path(td))
        result = run_docking_pipeline(
            info["receptor_pdb"], info["ligand_sdf"], Path(td) / "out_r2_index",
            pocket=info["pocket"], top_k=3, refine=True,
            scorer_version="v2", scorer_v2_config=ScorerV2Config(),
            search_engine="ils", ils_exhaustiveness=4, ils_mc_steps=0,
            ils_n_polish=8, ils_thread_count=2, ils_grid_spacing=0.35,
            rescorer_r2_enabled=True, rescorer_r2_model="default",
            rescorer_r3_model="r35",
        )
        assert result["status"] == "ok"
        assert result["claim_safe"] is False
        tp = json.loads(Path(result["top_poses_json_path"]).read_text())
        allp = tp["all_polished_poses"]
        assert len(allp) >= 2

        # Rebuild the exact prepared complex / scorer session / R2 context used
        # by run_docking_pipeline, independently from the same input files.
        receptor = _load_structure(info["receptor_pdb"], "receptor")
        ligand = _load_structure(info["ligand_sdf"], "ligand")
        orig_coords = ligand.coordinates[0].to(torch.float64)
        pocket_definition = _parse_pocket(
            info["pocket"], orig_coords, [a.element for a in ligand.atoms]
        )
        prepared_rec, prepared_lig, _ = prepare_scoring_systems(
            receptor, ligand, pocket=pocket_definition
        )
        prepared_rec, _ = crop_receptor_to_pocket(
            prepared_rec, pocket_definition,
            pair_cutoff_angstrom=MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
            margin_angstrom=4.0,
        )
        topo = detect_nested_rotatable_bonds(prepared_lig)
        session = ScorerV2Session(
            prepared_rec, prepared_lig,
            pocket_definition["center"], pocket_definition["size"],
            rotors=topo.as_p0_rotors_for_rigid_groups(),
            config=ScorerV2Config(),
        )
        ctx = R2ComplexContext.from_prepared(
            prepared_rec, prepared_lig, session,
            ligand_reference_coordinates=prepared_lig.coordinates[0],
        )

        raw_feats = []
        valid_flags = []
        geoms = []
        pctx = build_pair_context(ctx)
        for p in allp:
            coords = np.asarray(p["coordinates"], dtype=np.float64)
            terms = session.score_terms(coords)
            raw_feats.append(compute_pose_raw_features(ctx, coords, terms))
            valid_flags.append(bool(p["validity"]["valid"]))
            geoms.append(extract_pair_geometry(ctx, pctx, coords))
        recomputed = normalize_complex_features(raw_feats, valid_flags)
        model = load_default_rescorer_r35_model()
        recomputed_deltas = model.predict_geometry(
            geoms, r2_features=np.asarray(recomputed, dtype=np.float32)
        )
        for p, row, delta in zip(allp, recomputed, recomputed_deltas):
            stored = np.asarray(p["rescorer_r2_features"], dtype=np.float64)
            assert stored.shape == (23,)
            max_diff = float(np.max(np.abs(stored - row)))
            assert max_diff < 1e-6, (
                f"r2 feature index mismatch on {p['candidate_id']}: {max_diff}"
            )
            assert abs(float(p["rescorer_r3_delta"]) - float(delta)) < 1e-4, (
                f"r3 delta mismatch from recomputed r2 features on {p['candidate_id']}"
            )
            assert abs(
                float(p["rescorer_r3_score"])
                - (float(p["score"]) + float(p["rescorer_r3_delta"]))
            ) < 1e-6
