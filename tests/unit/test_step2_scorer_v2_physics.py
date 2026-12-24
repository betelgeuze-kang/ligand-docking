"""Step 2 (P1a) unit tests: Rust native scorer_v2 math, analytic grad, C^1 continuity, metal coord."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
import torch

from betelgeuze_app import docking_pipeline as dp
from betelgeuze_engine_v2.docking.scorer_v2 import (
    ScorerV2Config,
    ScorerV2Session,
    derive_scorer_v2_typing,
    python_reference_score_and_grad,
    scorer_v2_heavy_radius,
)
from betelgeuze_engine_v2.molecular.models import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
)


def _mini_system(
    atoms_spec: list[tuple[str, str, tuple[float, float, float], float, int]],
    bonds_spec: list[tuple[int, int, float]] = (),
    *,
    res_name: str = "LIG",
    system_id: str = "mini",
) -> AllAtomSystem:
    from betelgeuze_engine_v2.molecular.models import atomic_number_for_element

    atoms = []
    coords = []
    for idx, (name, elem, xyz, q, fc) in enumerate(atoms_spec):
        atoms.append(
            Atom(
                index=idx,
                name=name,
                element=elem,
                atomic_number=atomic_number_for_element(elem),
                residue_index=0,
                formal_charge=fc,
                partial_charge_e=q,
            )
        )
        coords.append(xyz)
    bonds = [
        Bond(index=bi, atom_i=min(a, b), atom_j=max(a, b), order=order)
        for bi, (a, b, order) in enumerate(bonds_spec)
    ]
    res = Residue(
        index=0,
        name=res_name,
        chain_index=0,
        sequence_number=1,
        atom_indices=tuple(range(len(atoms))),
        entity_type="polymer" if res_name != "LIG" else "non_polymer",
        hetero=(res_name == "LIG"),
    )
    ch = Chain(index=0, chain_id="A", residue_indices=(0,))
    return AllAtomSystem(
        system_id=system_id,
        atoms=tuple(atoms),
        bonds=tuple(bonds),
        residues=(res,),
        chains=(ch,),
        coordinates=torch.tensor([coords], dtype=torch.float64),
        provenance=StructureProvenance(source_format="synthetic", source_id=system_id),
    )


def _central_fd_grad(session: ScorerV2Session, coords: np.ndarray, *, soft_core: bool = False, eps: float = 1.0e-6) -> np.ndarray:
    grad = np.zeros_like(coords, dtype=np.float64)
    for i in range(coords.shape[0]):
        for d in range(3):
            p = coords.copy()
            m = coords.copy()
            p[i, d] += eps
            m[i, d] -= eps
            ep, _ = session.score_and_grad(p, soft_core=soft_core)
            em, _ = session.score_and_grad(m, soft_core=soft_core)
            grad[i, d] = (ep - em) / (2.0 * eps)
    return grad


def test_unknown_element_fails_closed() -> None:
    assert scorer_v2_heavy_radius("C") == 1.90
    assert scorer_v2_heavy_radius("Zn") == 1.20
    with pytest.raises(ValueError, match="unsupported heavy element"):
        scorer_v2_heavy_radius("Xe")
    with pytest.raises(ValueError, match="unsupported heavy element"):
        scorer_v2_heavy_radius("U")


@pytest.mark.parametrize("hbond_mode", ["nondirectional", "directional"])
@pytest.mark.parametrize("w_elec", [0.0, 0.05])
@pytest.mark.parametrize("soft_core", [False, True])
def test_rust_vs_python_parity_and_analytic_gradient_fd(
    hbond_mode: str,
    w_elec: float,
    soft_core: bool,
) -> None:
    # Receptor: hydrophobic C, carbonyl O acceptor, donor N-H, Zn metal
    rec = _mini_system(
        [
            ("CB", "C", (0.0, 0.0, 0.0), 0.05, 0),
            ("O", "O", (3.5, 0.5, 0.0), -0.45, 0),
            ("N", "N", (-2.5, 1.5, 0.0), -0.35, 0),
            ("H", "H", (-1.5, 1.5, 0.0), 0.35, 0),
            ("ZN", "Zn", (0.0, -3.5, 0.0), 0.40, 2),
        ],
        bonds_spec=[(2, 3, 1.0)],
        res_name="ALA",
        system_id="rec_test",
    )
    # Ligand: 6-atom chain with polar O-H donor, acceptor O, hydrophobic C, rotatable central bond
    lig = _mini_system(
        [
            ("C1", "C", (0.4, 2.8, 0.2), -0.10, 0),
            ("C2", "C", (1.6, 2.3, 0.1), 0.05, 0),
            ("C3", "C", (2.6, 3.1, -0.3), 0.05, 0),
            ("C4", "C", (3.8, 2.5, -0.1), 0.10, 0),
            ("O5", "O", (1.2, 0.6, 0.1), -0.40, 0),
            ("H5", "H", (2.0, 0.55, 0.05), 0.30, 0),
            ("O6", "O", (-0.1, -1.35, 0.0), -0.35, 0),
        ],
        bonds_spec=[
            (0, 1, 1.0),
            (1, 2, 1.0),
            (2, 3, 1.0),
            (3, 4, 1.0),
            (4, 5, 1.0),
            (0, 6, 1.0),
        ],
        res_name="LIG",
        system_id="lig_test",
    )
    from betelgeuze_engine_v2.docking.p0_refinement import P0TorsionRotor

    rotors = (P0TorsionRotor(axis_atom_a=1, axis_atom_b=2, moving_atoms=(3, 4, 5)),)
    cfg = ScorerV2Config(hbond_mode=hbond_mode, w_elec=w_elec, w_box=1.0)
    # Place box tight enough on one side so E_box activates on at least 1 atom too!
    center = (0.0, 0.0, 0.0)
    size = (6.0, 6.0, 6.0)
    sess = ScorerV2Session(rec, lig, center, size, rotors=rotors, config=cfg)

    # Verify strictly upper-triangular internal pairs (no double count!)
    for a, b in sess.typing.internal_pairs:
        assert a < b
    assert len(sess.typing.internal_pairs) == len(set(sess.typing.internal_pairs))
    assert len(sess.typing.internal_pairs) >= 1

    coords = lig.coordinates[0].numpy().copy()
    rust_terms = sess.score_terms(coords, soft_core=soft_core)
    rust_val, rust_grad = sess.score_and_grad(coords, soft_core=soft_core)
    py_terms, py_grad = python_reference_score_and_grad(
        sess.typing, coords, center, tuple(0.5 * x for x in size), cfg, soft_core=soft_core
    )

    # 1. Rust vs Python energy parity < 1e-12
    assert abs(rust_val - py_terms["total_score"]) < 1.0e-12
    for key in ("gauss1", "gauss2", "repulsion", "hydrophobic", "hbond", "elec", "internal", "box_wall", "total_score"):
        assert abs(rust_terms[key] - py_terms[key]) < 1.0e-12, f"term={key}"
    # 2. Rust vs Python gradient parity < 1e-12
    assert float(np.max(np.abs(rust_grad - py_grad))) < 1.0e-12
    # 3. Rust analytic gradient vs central finite-diff (Delta = 1e-6 A) < 1e-6
    fd_grad = _central_fd_grad(sess, coords, soft_core=soft_core, eps=1.0e-6)
    max_fd_err = float(np.max(np.abs(rust_grad - fd_grad)))
    assert max_fd_err < 1.0e-6, f"max_fd_err={max_fd_err} ({hbond_mode}, w_elec={w_elec}, soft={soft_core})"

    # 4. Batch scoring matches single-pose score
    batch = np.stack([coords, coords + 0.15], axis=0)
    b_scores = sess.score_batch(batch, soft_core=soft_core)
    v1, _ = sess.score_and_grad(batch[1], soft_core=soft_core)
    assert abs(float(b_scores[0]) - rust_val) < 1.0e-12
    assert abs(float(b_scores[1]) - v1) < 1.0e-12


def test_c1_boundary_continuity_at_d0_and_cutoff() -> None:
    # Single C-C pair: R_C + R_C = 3.80 A -> d=0 at r=3.80 A; switching at r=6.50 A and r=8.00 A
    rec = _mini_system([("C1", "C", (0.0, 0.0, 0.0), 0.0, 0)], res_name="ALA")
    lig = _mini_system([("C1", "C", (3.80, 0.0, 0.0), 0.0, 0)], res_name="LIG")
    cfg = ScorerV2Config(w_box=0.0)
    sess = ScorerV2Session(rec, lig, (0.0, 0.0, 0.0), (40.0, 40.0, 40.0), config=cfg)

    # Single C-C pair: r_core=0.77*3.40=2.618 A, d=0 at r=3.80 A, switching at r=6.50 A and r=8.00 A
    eps = 1.0e-8
    for r_boundary in (2.618, 3.80, 6.50, 8.00):
        c_l = np.array([[r_boundary - eps, 0.0, 0.0]])
        c_0 = np.array([[r_boundary, 0.0, 0.0]])
        c_r = np.array([[r_boundary + eps, 0.0, 0.0]])
        e_l, g_l = sess.score_and_grad(c_l)
        e_0, g_0 = sess.score_and_grad(c_0)
        e_r, g_r = sess.score_and_grad(c_r)
        # Value continuity
        assert abs(e_l - e_0) < 1.0e-5
        assert abs(e_r - e_0) < 1.0e-5
        # Left & right derivative continuity (C^1)
        assert abs(g_l[0, 0] - g_0[0, 0]) < 1.0e-4, f"r={r_boundary} g_l={g_l[0,0]} g_0={g_0[0,0]}"
        assert abs(g_r[0, 0] - g_0[0, 0]) < 1.0e-4, f"r={r_boundary} g_r={g_r[0,0]} g_0={g_0[0,0]}"
        if r_boundary == 8.00:
            assert e_0 == 0.0 and g_0[0, 0] == 0.0


def test_metal_coordination_and_zero_inside_box_wall() -> None:
    rec = _mini_system([("ZN", "Zn", (0.0, 0.0, 0.0), 0.0, 2)], res_name="ZN")
    lig = _mini_system([("O1", "O", (2.25, 0.0, 0.0), 0.0, 0)], res_name="LIG")
    cfg = ScorerV2Config(w_box=1.0)
    sess = ScorerV2Session(rec, lig, (0.0, 0.0, 0.0), (20.0, 20.0, 20.0), config=cfg)
    terms = sess.score_terms(np.array([[2.25, 0.0, 0.0]]))
    # Metal-O coordination at 2.25 A: favorable hbond attraction, zero box wall inside box, no non-metal clash
    assert terms["hbond"] < -0.5
    assert terms["total_score"] < 0.0
    assert terms["box_wall"] == 0.0
    assert terms["clash_count"] == 0
    # Outside box (x = 12.0 > half 10.0 -> excess = 2.0 -> box_wall = 4.0)
    terms_out = sess.score_terms(np.array([[12.0, 0.0, 0.0]]))
    assert abs(terms_out["box_wall"] - 4.0) < 1.0e-12


def test_real_1gpk_rust_python_parity() -> None:
    manifest_path = Path("/tmp/betelgeuze_diag_casf50/manifest.json")
    if not manifest_path.is_file():
        pytest.skip("CASF-50 diagnostic manifest not present")
    cases = json.loads(manifest_path.read_text())["cases"]
    c = [x for x in cases if x["pdb_id"] == "1gpk"][0]
    rec0 = dp._load_structure(Path(c["receptor_pdb"]), "receptor")
    lig0 = dp._load_structure(Path(c["init_sdf"]), "ligand")
    pdef = dp._parse_pocket(c["pocket_json"], lig0.coordinates[0].to(torch.float64), [a.element for a in lig0.atoms])
    rec_full, lig, _ = dp.prepare_scoring_systems(rec0, lig0, pocket=pdef)
    rec, _ = dp.crop_receptor_to_pocket(rec_full, pdef, pair_cutoff_angstrom=8.0, margin_angstrom=4.0)
    rotors = dp.detect_ligand_rotors(lig)
    for mode in ("nondirectional", "directional"):
        cfg = ScorerV2Config(hbond_mode=mode)
        sess = ScorerV2Session(rec, lig, pdef["center"], pdef["size"], rotors=rotors, config=cfg)
        coords = lig.coordinates[0].numpy().copy()
        r_val, r_grad = sess.score_and_grad(coords)
        py_terms, py_grad = python_reference_score_and_grad(
            sess.typing, coords, pdef["center"], tuple(0.5 * x for x in pdef["size"]), cfg
        )
        assert abs(r_val - py_terms["total_score"]) < 1.0e-11
        assert float(np.max(np.abs(r_grad - py_grad))) < 1.0e-11
