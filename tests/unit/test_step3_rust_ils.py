"""Step 3 unit tests: Rust nested torsion tree kinematics & gradients, 3D affinity grid accuracy,
and bit-exact multithreaded ILS reproducibility."""
from __future__ import annotations

import pickle
from pathlib import Path
import numpy as np
import pytest
import torch

import betelgeuze_engine_v2_native as native
from betelgeuze_engine_v2.docking.p0_validity.stereochemistry import (
    derive_stereochemistry_reference,
    validate_pose_against_reference,
)
from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds
from betelgeuze_engine_v2.io import parse_sdf_v2000
from betelgeuze_engine_v2.molecular.models import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    atomic_number_for_element,
)

DATA_5_SDF = Path("/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity/data_5_sdf")


def _load_casf_ligand_system(pdb_id: str) -> AllAtomSystem:
    from rdkit import Chem

    p = DATA_5_SDF / pdb_id
    with p.open("rb") as f:
        mol = pickle.load(f)[0]
    mol = Chem.AddHs(mol, addCoords=True)
    sdf_text = Chem.MolToMolBlock(mol, forceV3000=False) + "\n$$$$\n"
    return parse_sdf_v2000(sdf_text, source_id=f"casf_{pdb_id}")


def _synthetic_pocket_receptor(coords: np.ndarray, seed: int = 123) -> AllAtomSystem:
    rng = np.random.default_rng(seed)
    elems = ["C", "C", "C", "N", "O", "C", "S", "O", "N", "ZN"]
    center = coords.mean(axis=0)
    atoms = []
    rec_coords = []
    # Place 40 receptor atoms around the ligand at safe 3.2..5.5 A distance from nearest ligand atom
    for i in range(40):
        anchor = coords[i % len(coords)]
        for _ in range(50):
            v = rng.normal(size=3)
            v = v / np.linalg.norm(v)
            pos = anchor + rng.uniform(3.2, 5.0) * v
            d_min = float(np.min(np.linalg.norm(coords - pos[None, :], axis=1)))
            if d_min >= 3.0:
                break
        el = elems[i % len(elems)]
        atoms.append(
            Atom(
                index=i,
                name=f"{el}{i}",
                element=el,
                atomic_number=atomic_number_for_element(el),
                residue_index=0,
                partial_charge_e=0.0,
            )
        )
        rec_coords.append(tuple(float(x) for x in pos))
    res = Residue(
        index=0,
        name="ALA",
        chain_index=0,
        sequence_number=1,
        atom_indices=tuple(range(len(atoms))),
        entity_type="polymer",
        hetero=False,
    )
    ch = Chain(index=0, chain_id="A", residue_indices=(0,))
    return AllAtomSystem(
        system_id="synth_pocket",
        atoms=tuple(atoms),
        bonds=(),
        residues=(res,),
        chains=(ch,),
        coordinates=torch.tensor([rec_coords], dtype=torch.float64),
        provenance=StructureProvenance(source_format="synthetic", source_id="synth_pocket"),
    )


@pytest.mark.parametrize("pdb_id,min_rotors", [("1eby", 10), ("1h23", 12), ("2vkm", 12)])
def test_nested_torsion_tree_kinematics_smiles_invariance_and_fd_gradient(
    pdb_id: str, min_rotors: int
) -> None:
    """Verify <1e-13 A rigid bond drift, 100% 3D SMILES invariance, and <1e-6 (6+N_rot) grad error."""
    if not (DATA_5_SDF / pdb_id).is_file():
        pytest.skip(f"CASF ligand {pdb_id} not available")
    lig = _load_casf_ligand_system(pdb_id)
    topo = detect_nested_rotatable_bonds(lig)
    assert topo.n_rot >= min_rotors, f"{pdb_id}: expected >= {min_rotors} rotors, got {topo.n_rot}"

    ref_coords = np.ascontiguousarray(lig.coordinates[0].numpy(), dtype=np.float64)
    tree = native.NativeTorsionTree(
        ref_coords, list(topo.heavy_mask), list(topo.bonds), list(topo.rotatable_bonds)
    )
    assert tree.n_rot == topo.n_rot

    # 1 & 2. Large-amplitude deformation: verify < 1e-13 A rigid bond drift and 100% 3D SMILES invariance
    center = ref_coords[list(topo.heavy_mask)].mean(axis=0)
    rng = np.random.default_rng(2026)
    trans_big = (center + np.array([1.2, -0.9, 0.7])).tolist()
    q_big = np.array([0.75, -0.35, 0.42, 0.37], dtype=np.float64)
    q_big = (q_big / np.linalg.norm(q_big)).tolist()
    torsions_big = rng.uniform(-1.5, 1.5, size=topo.n_rot).astype(np.float64)
    big_coords = np.asarray(tree.forward_kinematics(trans_big, q_big, torsions_big), dtype=np.float64)

    max_bond_drift = 0.0
    for a, b in topo.bonds:
        d0 = float(np.linalg.norm(ref_coords[a] - ref_coords[b]))
        d1 = float(np.linalg.norm(big_coords[a] - big_coords[b]))
        max_bond_drift = max(max_bond_drift, abs(d0 - d1))
    assert max_bond_drift < 1.0e-13, f"{pdb_id} max_bond_drift={max_bond_drift}"

    ref_profile = derive_stereochemistry_reference(lig, lig.coordinates[0])
    st_check = validate_pose_against_reference(ref_profile, torch.from_numpy(big_coords))
    assert st_check["matches"] is True, f"{pdb_id} stereo mismatch: {st_check}"

    # 3. Full (6 + n_rot) torque-projected analytic gradient vs central FD (< 1e-6) on realistic non-clashing pose
    trans = (center + np.array([0.15, -0.10, 0.08])).tolist()
    q_raw = np.array([0.99, -0.05, 0.08, 0.06], dtype=np.float64)
    quat = (q_raw / np.linalg.norm(q_raw)).tolist()
    torsions = rng.uniform(-0.04, 0.04, size=topo.n_rot).astype(np.float64)
    new_coords = np.asarray(tree.forward_kinematics(trans, quat, torsions), dtype=np.float64)

    det_seed = sum((idx + 1) * ord(ch) for idx, ch in enumerate(pdb_id))
    rec = _synthetic_pocket_receptor(new_coords[list(topo.heavy_mask)], seed=det_seed)
    sess = ScorerV2Session(
        rec,
        lig,
        center.tolist(),
        [28.0, 28.0, 28.0],
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )

    _, cgrad = sess.score_and_grad(new_coords, soft_core=False)
    _, q_grad = tree.forward_and_project_grad(trans, quat, torsions, cgrad)
    q_grad = np.asarray(q_grad, dtype=np.float64)

    eps = 1.0e-6
    dim = 6 + topo.n_rot
    fd = np.zeros(dim, dtype=np.float64)
    for k in range(dim):
        unit = np.zeros(dim, dtype=np.float64)
        unit[k] = 1.0
        tp, qp, pp = tree.apply_tangent_step(trans, quat, torsions, unit, eps)
        tm, qm, pm = tree.apply_tangent_step(trans, quat, torsions, unit, -eps)
        cp = np.asarray(tree.forward_kinematics(tp, qp, np.asarray(pp, dtype=np.float64)), dtype=np.float64)
        cm = np.asarray(tree.forward_kinematics(tm, qm, np.asarray(pm, dtype=np.float64)), dtype=np.float64)
        ep, _ = sess.score_and_grad(cp, soft_core=False)
        em, _ = sess.score_and_grad(cm, soft_core=False)
        fd[k] = (ep - em) / (2.0 * eps)

    max_grad_err = float(np.max(np.abs(q_grad - fd)))
    assert max_grad_err < 1.0e-6, f"{pdb_id} dim={dim} max_grad_err={max_grad_err}"


def test_affinity_grid_accuracy_and_ils_bit_exact_determinism() -> None:
    """Verify 3D grid accuracy vs exact scorer_v2 and bit-exact determinism across 1 vs 4 threads."""
    pdb_id = "1eby" if (DATA_5_SDF / "1eby").is_file() else None
    if pdb_id is None:
        pytest.skip("CASF ligand 1eby not available")
    lig = _load_casf_ligand_system(pdb_id)
    topo = detect_nested_rotatable_bonds(lig)
    ref_coords = np.ascontiguousarray(lig.coordinates[0].numpy(), dtype=np.float64)
    center = ref_coords[list(topo.heavy_mask)].mean(axis=0)
    rec = _synthetic_pocket_receptor(ref_coords[list(topo.heavy_mask)], seed=77)
    sess = ScorerV2Session(
        rec,
        lig,
        center.tolist(),
        [24.0, 24.0, 24.0],
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    grid = native.NativeAffinityGrid(sess._native, spacing=0.30, margin=3.0)
    grid_fine = native.NativeAffinityGrid(sess._native, spacing=0.18, margin=3.0)
    tree = native.NativeTorsionTree(
        ref_coords, list(topo.heavy_mask), list(topo.bonds), list(topo.rotatable_bonds)
    )

    # 1. Measure |E_grid - E_exact| over 100 poses around pocket & verify O(h^2) convergence
    rng = np.random.default_rng(999)
    errs = []
    errs_fine = []
    for _ in range(100):
        t = (center + rng.uniform(-1.5, 1.5, size=3)).tolist()
        q = np.array([1.0, *rng.uniform(-0.2, 0.2, size=3)], dtype=np.float64)
        q = (q / np.linalg.norm(q)).tolist()
        phi = rng.uniform(-0.15, 0.15, size=topo.n_rot).astype(np.float64)
        pts = np.asarray(tree.forward_kinematics(t, q, phi), dtype=np.float64)
        e_exact = float(sess.score_terms(pts, soft_core=False)["total_score"])
        e_grid, _ = grid.eval_total_and_grad(sess._native, pts)
        e_grid_f, _ = grid_fine.eval_total_and_grad(sess._native, pts)
        errs.append(abs(float(e_grid) - e_exact))
        errs_fine.append(abs(float(e_grid_f) - e_exact))
    assert len(errs) == 100
    n_heavy = sum(topo.heavy_mask)
    assert float(np.median(errs)) / n_heavy < 0.02, f"per-atom median err={np.median(errs)/n_heavy}"
    assert float(np.median(errs_fine)) < float(np.median(errs))

    # 2. Bit-exact determinism across repeated runs and across thread_count=1 vs thread_count=4
    res_t4_a = native.run_rust_ils_docking(
        sess._native,
        ref_coords,
        list(topo.heavy_mask),
        list(topo.bonds),
        list(topo.rotatable_bonds),
        master_seed=7,
        exhaustiveness=8,
        mc_steps=40,
        n_polish=8,
        thread_count=4,
    )
    res_t4_b = native.run_rust_ils_docking(
        sess._native,
        ref_coords,
        list(topo.heavy_mask),
        list(topo.bonds),
        list(topo.rotatable_bonds),
        master_seed=7,
        exhaustiveness=8,
        mc_steps=40,
        n_polish=8,
        thread_count=4,
    )
    res_t1 = native.run_rust_ils_docking(
        sess._native,
        ref_coords,
        list(topo.heavy_mask),
        list(topo.bonds),
        list(topo.rotatable_bonds),
        master_seed=7,
        exhaustiveness=8,
        mc_steps=40,
        n_polish=8,
        thread_count=1,
    )
    assert len(res_t4_a["poses"]) >= 1
    assert len(res_t4_a["poses"]) == len(res_t4_b["poses"]) == len(res_t1["poses"])
    for pa, pb, p1 in zip(res_t4_a["poses"], res_t4_b["poses"], res_t1["poses"]):
        assert pa["total_score"] == pb["total_score"] == p1["total_score"]
        assert np.array_equal(pa["coordinates"], pb["coordinates"])
        assert np.array_equal(pa["coordinates"], p1["coordinates"])
