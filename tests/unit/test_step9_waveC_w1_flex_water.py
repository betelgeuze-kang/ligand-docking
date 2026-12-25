"""Step 9 Wave C W1 tests: water v2 rebalance + selective flexible sidechains.

Covers:
- water v2 stricter filtering (<=3.2 A, >=2 distinct protein residues, burial,
  max 3/hard cap 4, deterministic ranking), parser metadata policy;
- bounded two-scale water energies (bridge <=0.5/water; displacement <=3/water),
  C1 gradients, Python/Rust exact parity, FD gradients, grid f64/f32 path;
- flex_residues validation errors (``flex_residues_invalid``), fail-closed
  GLY/ALA/PRO, summary/chi counts, config defaults;
- hybrid grid exclusion of flex sidechain atoms + dynamic ligand-flex kernel;
- joint ligand 6-DOF/torsions + sidechain chi optimization with analytic
  gradients, bond/angle/chirality preservation;
- metal proximal stratification fixture logic;
- default-off bit-exact gate on 1gpk/1h23/3ag9 vs 879a198a0 baseline native;
- zero-torch runtime import.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import numpy as np
import pytest

from betelgeuze_engine_v2.docking import flex_sidechains as fx
from betelgeuze_engine_v2.docking import scorer_v2 as sv
from betelgeuze_engine_v2.docking.scorer_v2 import (
    ScorerV2Config,
    ScorerV2Session,
    derive_scorer_v2_typing,
    identify_binding_waters,
    python_reference_score_and_grad,
)
from betelgeuze_engine_v2.io.pdb import parse_pdb as parse_pdb_impl
from betelgeuze_engine_v2.molecular.models import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    atomic_number_for_element,
)

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_SCRIPT = (
    ROOT / "benchmarks" / "docking_search_v2" / "wave9_waveC_flex_water_ab.py"
)
BASELINE_SITES_PORTABLE = (
    Path("/tmp/step9_waveB_w1_site_portable"),
    Path("/tmp/step9_waveC_w1_baseline_879_portable"),
)
BASELINE_SITES_AVX2 = (
    Path("/tmp/step9_waveB_w1_site_avx2"),
    Path("/tmp/step9_waveC_w1_baseline_879_avx2"),
)


def _atom(index: int, name: str, element: str, residue_index: int) -> Atom:
    return Atom(
        index=index,
        name=name,
        element=element,
        atomic_number=atomic_number_for_element(element),
        residue_index=residue_index,
        formal_charge=0,
        partial_charge_e=0.0,
    )


def _system_np(
    atom_specs: list[tuple[str, str, tuple[float, float, float], int]],
    residue_specs: list[tuple[str, tuple[int, ...], int, str, str]],
    bonds_spec: list[tuple[int, int, float]] = (),
) -> AllAtomSystem:
    atoms = [
        _atom(idx, name, elem, res_idx)
        for idx, (name, elem, _xyz, res_idx) in enumerate(atom_specs)
    ]
    coords = np.asarray(
        [xyz for (_name, _elem, xyz, _res_idx) in atom_specs],
        dtype=np.float64,
    )[None, :, :]
    bonds = [
        Bond(index=bi, atom_i=min(a, b), atom_j=max(a, b), order=order)
        for bi, (a, b, order) in enumerate(bonds_spec)
    ]
    residues = []
    for index, (name, atom_indices, seq, chain_id, entity_type) in enumerate(
        residue_specs
    ):
        residues.append(
            Residue(
                index=index,
                name=name,
                chain_index=0,
                sequence_number=seq,
                atom_indices=tuple(atom_indices),
                entity_type=entity_type,
                hetero=entity_type != "polymer",
            )
        )
    chain_ids = sorted({spec[3] for spec in residue_specs})
    chains = []
    for chain_index, chain_id in enumerate(chain_ids):
        res_indices = tuple(
            index
            for index, spec in enumerate(residue_specs)
            if spec[3] == chain_id
        )
        chains.append(
            Chain(
                index=chain_index,
                chain_id=chain_id,
                residue_indices=res_indices,
            )
        )
    # Single chain is sufficient for tests; fix chain_index mapping if multiple.
    if len(chains) > 1:
        residues = []
        for index, (name, atom_indices, seq, chain_id, entity_type) in enumerate(
            residue_specs
        ):
            chain_index = chain_ids.index(chain_id)
            residues.append(
                Residue(
                    index=index,
                    name=name,
                    chain_index=chain_index,
                    sequence_number=seq,
                    atom_indices=tuple(atom_indices),
                    entity_type=entity_type,
                    hetero=entity_type != "polymer",
                )
            )
    return AllAtomSystem(
        system_id="synthetic-waveC",
        atoms=tuple(atoms),
        bonds=tuple(bonds),
        residues=tuple(residues),
        chains=tuple(chains),
        coordinates=coords,
        provenance=StructureProvenance(
            source_format="synthetic", source_id="synthetic-waveC"
        ),
    )


def _water_v2_system() -> AllAtomSystem:
    # Protein residues ALA (res0) + GLY (res1) bury origin with 9 heavy atoms
    # and provide polar contacts from two distinct residues.  Four qualifying
    # waters cluster near origin; one far water is outside pocket radius.
    specs: list[tuple[str, str, tuple[float, float, float], int]] = [
        ("N0", "N", (2.8, 0.0, 0.0), 0),
        ("O0", "O", (-2.8, 0.0, 0.0), 0),
        ("CA0", "C", (2.0, 1.5, 0.0), 0),
        ("C0", "C", (-2.0, 1.5, 0.0), 0),
        ("CB0", "C", (2.0, -1.5, 0.0), 0),
        ("N1", "N", (0.0, 2.9, 0.0), 1),
        ("O1", "O", (0.0, -2.9, 0.0), 1),
        ("CA1", "C", (1.0, 2.0, 0.0), 1),
        ("C1", "C", (-1.0, 2.0, 0.0), 1),
    ]
    residues: list[tuple[str, tuple[int, ...], int, str, str]] = [
        ("ALA", (0, 1, 2, 3, 4), 1, "A", "polymer"),
        ("GLY", (5, 6, 7, 8), 2, "A", "polymer"),
    ]
    water_positions = [
        (0.0, 0.0, 0.0),
        (0.4, 0.0, 0.0),
        (-0.4, 0.0, 0.0),
        (0.0, 0.4, 0.0),
    ]
    for i, xyz in enumerate(water_positions):
        idx = len(specs)
        specs.append((f"OW{i}", "O", xyz, 2 + i))
        residues.append(("HOH", (idx,), 10 + i, "A", "non_polymer"))
    far_idx = len(specs)
    specs.append(("OW_FAR", "O", (40.0, 0.0, 0.0), len(residues)))
    residues.append(("WAT", (far_idx,), 99, "A", "non_polymer"))
    return _system_np(specs, residues)


def _water_contact_session() -> tuple[AllAtomSystem, AllAtomSystem, ScorerV2Session]:
    # One qualifying water at origin with multi-atom ligand donor/acceptor
    # contacts; used to test per-water bridge/displacement bounds and parity.
    rec = _system_np(
        [
            ("N0", "N", (2.8, 0.0, 0.0), 0),
            ("O0", "O", (-2.8, 0.0, 0.0), 0),
            ("CA0", "C", (2.0, 1.5, 0.0), 0),
            ("C0", "C", (-2.0, 1.5, 0.0), 0),
            ("CB0", "C", (2.0, -1.5, 0.0), 0),
            ("N1", "N", (0.0, 2.9, 0.0), 1),
            ("O1", "O", (0.0, -2.9, 0.0), 1),
            ("CA1", "C", (1.0, 2.0, 0.0), 1),
            ("C1", "C", (-1.0, 2.0, 0.0), 1),
            ("OW", "O", (0.0, 0.0, 0.0), 2),
        ],
        [
            ("ALA", (0, 1, 2, 3, 4), 1, "A", "polymer"),
            ("GLY", (5, 6, 7, 8), 2, "A", "polymer"),
            ("HOH", (9,), 3, "A", "non_polymer"),
        ],
    )
    # Ligand with three hbond-capable O atoms bridging the same water plus
    # carbon anchors far enough to avoid fusion.
    lig_specs = [
        ("Oa", "O", (2.85, 0.0, 0.0), 0),
        ("Ob", "O", (-2.85, 0.0, 0.0), 0),
        ("Oc", "O", (0.0, 2.85, 0.0), 0),
        ("Ca", "C", (4.3, 0.0, 0.0), 0),
        ("Cb", "C", (-4.3, 0.0, 0.0), 0),
        ("Cc", "C", (0.0, 4.3, 0.0), 0),
    ]
    lig = _system_np(
        lig_specs,
        [("LIG", (0, 1, 2, 3, 4, 5), 1, "A", "non_polymer")],
        bonds_spec=[
            (0, 3, 1.0),
            (1, 4, 1.0),
            (2, 5, 1.0),
        ],
    )
    cfg = ScorerV2Config(keep_binding_waters=True, w_box=0.0)
    session = ScorerV2Session(rec, lig, (0.0, 0.0, 0.0), (30.0, 30.0, 30.0), config=cfg)
    return rec, lig, session


def _flex_synthetic_system() -> tuple[AllAtomSystem, AllAtomSystem]:
    # ALA res1 + ASP res2 (chain A): ASP has chi1 N-CA-CB-CG and chi2
    # CA-CB-CG-OD1.  Ligand carbonyl-like O/C clashes with OD1 initially.
    rec = _system_np(
        [
            ("N", "N", (0.0, 0.0, 0.0), 0),
            ("CA", "C", (1.45, 0.0, 0.0), 0),
            ("C", "C", (2.0, 1.4, 0.0), 0),
            ("O", "O", (2.9, 1.6, 0.0), 0),
            ("CB", "C", (1.8, -1.2, 0.5), 0),
            ("N", "N", (3.3, 1.3, 0.0), 1),
            ("CA", "C", (4.3, 2.5, 0.0), 1),
            ("C", "C", (5.7, 2.0, 0.0), 1),
            ("O", "O", (6.3, 2.9, 0.0), 1),
            ("CB", "C", (4.2, 4.0, 0.0), 1),
            ("CG", "C", (4.9, 5.2, 0.0), 1),
            ("OD1", "O", (4.2, 6.3, 0.0), 1),
            ("OD2", "O", (6.2, 5.1, 0.0), 1),
        ],
        [
            ("ALA", (0, 1, 2, 3, 4), 1, "A", "polymer"),
            ("ASP", (5, 6, 7, 8, 9, 10, 11, 12), 2, "A", "polymer"),
        ],
    )
    lig = _system_np(
        [
            ("O1", "O", (4.4, 6.6, 0.2), 0),
            ("C1", "C", (5.2, 7.8, 0.2), 0),
        ],
        [("LIG", (0, 1), 1, "A", "non_polymer")],
        bonds_spec=[(0, 1, 1.0)],
    )
    return rec, lig


def _fd_gradient_session(session: ScorerV2Session, coords: np.ndarray) -> np.ndarray:
    eps = 1.0e-6
    grad = np.zeros_like(coords)
    for atom in range(coords.shape[0]):
        for axis in range(3):
            plus = coords.copy()
            minus = coords.copy()
            plus[atom, axis] += eps
            minus[atom, axis] -= eps
            e_plus, _ = session.score_and_grad(plus)
            e_minus, _ = session.score_and_grad(minus)
            grad[atom, axis] = (e_plus - e_minus) / (2.0 * eps)
    return grad


def test_water_v2_filter_criteria_ranking_cap_and_parser_policy() -> None:
    rec = _water_v2_system()
    info = identify_binding_waters(
        rec, pocket_center=(0.0, 0.0, 0.0), pocket_size=(20.0, 20.0, 20.0)
    )
    assert info["candidate_water_count"] == 5
    assert info["qualifying_water_count"] == 4
    assert info["selected_water_count"] == 3
    assert info["hbond_distance_cutoff_angstrom"] == 3.2
    assert info["min_distinct_protein_residues"] == 2
    assert info["burial_shell_angstrom"] == 6.0
    assert info["min_protein_heavy_atoms"] == 8
    assert info["hard_max_waters"] == 4
    assert info["max_waters"] == 3
    # closest-to-pocket-center tie order: OW0..OW3 (indices 9,10,11,12)
    assert info["selected_atom_indices"] == [9, 10, 11]
    by_index = {entry["atom_index"]: entry for entry in info["candidates"]}
    assert by_index[13]["in_pocket"] is False
    assert by_index[9]["receptor_hbond_residue_count"] >= 2
    assert by_index[9]["burial_heavy_atom_count"] >= 8
    # hard cap: max_waters=4 allowed, >4 rejected, 0 rejected
    info4 = identify_binding_waters(
        rec,
        pocket_center=(0.0, 0.0, 0.0),
        pocket_size=(20.0, 20.0, 20.0),
        max_waters=4,
    )
    assert info4["selected_water_count"] == 4
    with pytest.raises(ValueError):
        identify_binding_waters(
            rec,
            pocket_center=(0.0, 0.0, 0.0),
            pocket_size=(20.0, 20.0, 20.0),
            max_waters=5,
        )
    with pytest.raises(ValueError):
        identify_binding_waters(
            rec,
            pocket_center=(0.0, 0.0, 0.0),
            pocket_size=(20.0, 20.0, 20.0),
            max_waters=0,
        )
    # stricter H-bond cutoff: 3.2 A excludes waters at 3.3 A
    pdb_text = textwrap.dedent(
        """\
        ATOM      1  N   ALA A   1       2.800   0.000   0.000  1.00  0.00           N
        ATOM      2  CA  ALA A   1       3.500   1.000   0.000  1.00  0.00           C
        ATOM      3  C   ALA A   1       4.800   1.000   0.000  1.00  0.00           C
        ATOM      4  CB  ALA A   1       2.800  -1.500   0.000  1.00  0.00           C
        ATOM      5  N   GLY A   2       6.100   0.000   0.000  1.00  0.00           N
        ATOM      6  CA  GLY A   2       7.500   0.000   0.000  1.00  0.00           C
        ATOM      7  C   GLY A   2       8.100   1.300   0.000  1.00  0.00           C
        HETATM    8  O   HOH A   3      20.000   0.000   0.000  1.00  0.00           O
        """
    )
    parsed = parse_pdb_impl(
        pdb_text, backend="numpy", keep_binding_waters=True
    )
    policy = parsed.metadata["binding_water_preservation"]["selection_policy"]
    assert policy["max_binding_waters"] == 3
    assert policy["hard_max_binding_waters"] == 4
    assert policy["hbond_distance_cutoff_angstrom"] == 3.2
    assert policy["min_distinct_protein_residues"] == 2
    assert policy["min_protein_heavy_atoms"] == 8
    assert policy["tag_bit"] == 0x10
    default = parse_pdb_impl(pdb_text, backend="numpy")
    assert "binding_water_preservation" not in default.metadata


def test_water_v2_per_water_bounds_parity_gradients_and_grid() -> None:
    # Low-level bounds
    assert sv.water_bridge_saturation_energy_and_deriv(0.0)[0] == 0.0
    bridge_cap, _ = sv.water_bridge_saturation_energy_and_deriv(1.0e8)
    assert bridge_cap == pytest.approx(-sv.WATER_BRIDGE_CAP_KCAL, abs=1e-12)
    disp_cap, _ = sv.water_displacement_saturation_energy_and_deriv(1.0e8)
    assert disp_cap == pytest.approx(sv.WATER_DISPLACE_CAP_KCAL, abs=1e-12)

    rec, lig, session = _water_contact_session()
    assert sum(session.typing.rec_heavy_binding_water) == 1
    coords = np.asarray(lig.coordinates_np[0], dtype=np.float64)
    terms = session.score_terms(coords)
    assert -sv.WATER_BRIDGE_CAP_KCAL - 1e-12 <= terms["water_bridge"] <= 0.0
    assert terms["water_bridge"] < -0.45  # multi-contact saturates near cap
    assert 0.0 <= terms["water_displacement"] <= sv.WATER_DISPLACE_CAP_KCAL
    # Front-end exact parity and FD gradient
    py_terms, py_grad = python_reference_score_and_grad(
        session.typing,
        coords,
        session.box_center,
        session.box_half,
        session.config,
    )
    val, grad = session.score_and_grad(coords)
    assert abs(val - py_terms["total_score"]) < 1.0e-12
    for key in (
        "gauss1",
        "gauss2",
        "repulsion",
        "hydrophobic",
        "hbond",
        "elec",
        "internal",
        "box_wall",
        "water_bridge",
        "water_displacement",
        "total_score",
    ):
        assert abs(float(terms[key]) - float(py_terms[key])) < 1.0e-12
    assert float(np.max(np.abs(grad - py_grad))) < 1.0e-12
    fd = _fd_gradient_session(session, coords)
    assert float(np.max(np.abs(grad - fd))) < 2.0e-5

    # Overlap state is finite and capped <=3.0 per water; bridge <=0.5 per water
    overlap = coords.copy()
    overlap[0] = [0.0, 0.0, 0.0]
    overlap_terms = session.score_terms(overlap)
    assert math.isfinite(overlap_terms["total_score"])
    assert 0.0 < overlap_terms["water_displacement"] <= sv.WATER_DISPLACE_CAP_KCAL + 1e-9
    assert -sv.WATER_BRIDGE_CAP_KCAL - 1e-9 <= overlap_terms["water_bridge"] <= 0.0

    # Grid f64/f32 path includes dynamic v2 water terms and is finite
    import betelgeuze_engine_v2_native as native

    for precision in ("f64", "f32"):
        grid = native.NativeAffinityGrid(
            session._native,
            spacing=0.30,
            margin=3.0,
            grid_precision=precision,
        )
        energy, gg = grid.eval_total_and_grad(session._native, coords)
        assert math.isfinite(float(energy))
        assert bool(np.all(np.isfinite(gg)))
    # Exact grid f64/f32 agreement should be close while water dynamic term is exact
    grid_e = {}
    for precision in ("f64", "f32"):
        grid = native.NativeAffinityGrid(
            session._native,
            spacing=0.30,
            margin=3.0,
            grid_precision=precision,
        )
        grid_e[precision] = float(
            grid.eval_total_and_grad(session._native, coords)[0]
        )
    assert abs(grid_e["f64"] - grid_e["f32"]) < 5.0e-2


def test_flex_validation_errors_summary_and_config_defaults() -> None:
    rec, _lig = _flex_synthetic_system()
    default_cfg = ScorerV2Config()
    assert default_cfg.flex_residues is None
    summary = fx.validate_flex_residues(rec, ["A:2"])
    assert summary["enabled"] is True
    assert len(summary["residues"]) == 1
    entry = summary["residues"][0]
    assert entry["key"] == "A:2"
    assert entry["residue_name"] == "ASP"
    assert entry["chi_count"] == 2
    assert entry["sidechain_heavy_atom_indices"] == [9, 10, 11, 12]
    assert all(
        idx not in entry["sidechain_heavy_atom_indices"]
        for idx in entry["backbone_atom_indices"]
    )
    assert fx.flex_residue_summary(rec, ["A:2"])["requested"] == ["A:2"]
    # invalid format / cap / duplicates / missing / fail-closed residues
    bad_requests = [
        ["bad"],
        ["A:2", "A:2"],
        ["A:2", "A:1", "B:1", "B:2", "B:3"],
        ["A:999"],
        ["A:1"],  # ALA fail-closed
        [""],
    ]
    for bad in bad_requests:
        with pytest.raises(ValueError, match="flex_residues_invalid"):
            fx.validate_flex_residues(rec, bad)
    with pytest.raises(ValueError, match="flex_residues_invalid"):
        ScorerV2Config(flex_residues=["bad"])
    with pytest.raises(ValueError, match="flex_residues_invalid"):
        ScorerV2Config(
            flex_residues=["A:1", "A:2", "A:3", "A:4", "A:5"]
        )
    # config accepts canonical valid keys and stores tuple
    cfg = ScorerV2Config(flex_residues=["A:2"])
    assert cfg.flex_residues == ("A:2",)
    # session without flex rejects joint refine
    session_rigid = ScorerV2Session(
        rec, _lig, (4.0, 5.0, 0.0), (30.0, 30.0, 30.0)
    )
    with pytest.raises(ValueError, match="flex_residues_invalid"):
        session_rigid.joint_refine_poses([{"coordinates": [[0, 0, 0], [1, 0, 0]]}])


def test_hybrid_grid_excludes_flex_atoms_and_dynamic_joint_gradients() -> None:
    rec, lig = _flex_synthetic_system()
    cfg = ScorerV2Config(flex_residues=["A:2"], w_box=0.0)
    session = ScorerV2Session(
        rec, lig, (4.0, 5.0, 0.0), (30.0, 30.0, 30.0), config=cfg
    )
    native = session._native
    assert native.flex_enabled is True
    assert native.flex_residues == ["A:2"]
    flex_flags = native.rec_heavy_flexible_sidechain_flags
    assert sum(flex_flags) == 4
    model = fx.build_flex_sidechain_model(
        rec,
        lig,
        ["A:2"],
        (4.0, 5.0, 0.0),
        (30.0, 30.0, 30.0),
        config=cfg,
    )
    background = model["background_context"]
    background_cfg = model["background_config"]
    assert background.flex_enabled is False
    coords = np.asarray(lig.coordinates_np[0], dtype=np.float64)
    assert coords.shape == (2, 3)
    import betelgeuze_engine_v2_native as native_mod

    grid_flex = native_mod.NativeAffinityGrid(
        native, spacing=0.4, margin=3.0, grid_precision="f64"
    )
    grid_bg = native_mod.NativeAffinityGrid(
        background, spacing=0.4, margin=3.0, grid_precision="f64"
    )
    e_flex_near, g_flex_near = grid_flex.eval_total_and_grad(native, coords)
    e_bg, _ = grid_bg.eval_total_and_grad(background, coords)
    assert math.isfinite(float(e_flex_near))
    assert np.all(np.isfinite(g_flex_near))
    # Ligand is near flex sidechain OD1 (atom 11): dynamic flex kernel must add energy
    assert abs(float(e_flex_near) - float(e_bg)) > 1.0e-3
    # Move ligand far (> r_cut) from flex sidechain -> dynamic flex term zero and
    # the background static grid energy should match the flex-enabled static grid.
    far_coords = np.array([[40.0, 40.0, 40.0], [41.0, 40.0, 40.0]])
    e_flex_far, _ = grid_flex.eval_total_and_grad(native, far_coords)
    e_bg_far, _ = grid_bg.eval_total_and_grad(background, far_coords)
    assert abs(float(e_flex_far) - float(e_bg_far)) < 1.0e-9

    # Analytic gradients of the joint native flex evaluator (ligand + flex coords)
    evaluator = model["evaluator"]
    flex_coords = np.asarray(
        model["layout"]["initial_flex_coords"], dtype=np.float64
    ).copy()
    energy0, flat_lig_grad, flat_flex_grad = evaluator.eval(coords, flex_coords)
    lig_grad = np.asarray(flat_lig_grad, dtype=np.float64).reshape(coords.shape)
    flex_grad = np.asarray(flat_flex_grad, dtype=np.float64).reshape(
        flex_coords.shape
    )
    # Move ligand to a non-overlapping interaction distance for FD check.
    coords_ok = coords.copy()
    coords_ok[0] = [4.4, 6.6, 2.2]
    coords_ok[1] = [5.2, 7.8, 2.2]
    e0, flg, ffg = evaluator.eval(coords_ok, flex_coords)
    flg = np.asarray(flg).reshape(coords_ok.shape)
    ffg = np.asarray(ffg).reshape(flex_coords.shape)
    eps = 1.0e-6
    max_err = 0.0
    for atom in range(coords_ok.shape[0]):
        for axis in range(3):
            plus = coords_ok.copy()
            minus = coords_ok.copy()
            plus[atom, axis] += eps
            minus[atom, axis] -= eps
            ep = evaluator.eval(plus, flex_coords)[0]
            em = evaluator.eval(minus, flex_coords)[0]
            fd = (ep - em) / (2.0 * eps)
            max_err = max(max_err, abs(fd - flg[atom, axis]))
    for atom in range(flex_coords.shape[0]):
        for axis in range(3):
            plus = flex_coords.copy()
            minus = flex_coords.copy()
            plus[atom, axis] += eps
            minus[atom, axis] -= eps
            ep = evaluator.eval(coords_ok, plus)[0]
            em = evaluator.eval(coords_ok, minus)[0]
            fd = (ep - em) / (2.0 * eps)
            max_err = max(max_err, abs(fd - ffg[atom, axis]))
    assert max_err < 5.0e-5


def test_joint_chi_pose_optimization_preserves_geometry_and_chirality() -> None:
    rec, lig = _flex_synthetic_system()
    cfg = ScorerV2Config(flex_residues=["A:2"], w_box=0.0)
    session = ScorerV2Session(
        rec,
        lig,
        (4.0, 5.0, 0.0),
        (30.0, 30.0, 30.0),
        config=cfg,
        rotors=(),
    )
    coords = np.asarray(lig.coordinates_np[0], dtype=np.float64)
    result = session.joint_refine_poses(
        [{"candidate_id": "pose0", "coordinates": coords.tolist()}],
        iterations_budget=4,
        initial_step_size=0.1,
        max_displacement_angstrom=0.4,
    )
    assert result["claim_safe"] is False
    assert result["calibrated"] is False
    assert result["scientifically_validated"] is False
    assert result["flex_residues"] == ["A:2"]
    pose = result["poses"][0]
    assert pose["candidate_id"] == "pose0"
    assert pose["refined_score"] <= pose["initial_score"] + 1.0e-9
    assert pose["initial_score"] != pose["refined_score"]
    refined_coords = np.asarray(pose["coordinates"], dtype=np.float64)
    assert refined_coords.shape == coords.shape
    assert np.all(np.isfinite(refined_coords))
    assert pose["flex_chi_final_deg"]["A:2"]
    assert len(pose["flex_chi_final_deg"]["A:2"]) == 2
    geom = result["geometry_validation"]
    assert geom["max_bond_length_deviation_angstrom"] < 1.0e-6
    assert geom["max_bond_angle_deviation_degrees"] < 1.0e-4
    assert geom["max_chirality_signed_volume_deviation_angstrom3"] < 1.0e-6
    assert len(pose["flex_coordinates"]) == 4
    assert result["flex_atom_indices"] == [9, 10, 11, 12]
    assert "final_deg" not in pose  # metadata is per-residue mapping


def test_metal_proximal_stratification_fixture_logic() -> None:
    assert BENCHMARK_SCRIPT.is_file(), "Wave C benchmark script must exist"
    spec = importlib.util.spec_from_file_location(
        "wave9_waveC_flex_water_ab", BENCHMARK_SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    records = [
        {"case_id": "a", "metal_ligand_min_distance_angstrom": 2.1},
        {"case_id": "b", "metal_ligand_min_distance_angstrom": 4.0},
        {"case_id": "c", "metal_ligand_min_distance_angstrom": 4.01},
        {"case_id": "d", "metal_ligand_min_distance_angstrom": None},
    ]
    result = module.stratify_metal_proximity(records, threshold_angstrom=4.0)
    assert result["threshold_angstrom"] == 4.0
    assert result["proximal_case_ids"] == ["a", "b"]
    assert result["remote_case_ids"] == ["c", "d"]
    assert result["proximal_count"] == 2
    assert result["remote_count"] == 2


def _baseline_site(arch_profile: str) -> Path | None:
    candidates = (
        BASELINE_SITES_AVX2
        if "avx2" in str(arch_profile).lower()
        or "v3" in str(arch_profile).lower()
        else BASELINE_SITES_PORTABLE
    )
    for candidate in candidates:
        if (
            candidate / "betelgeuze_engine_v2_native" / "__init__.py"
        ).is_file():
            return candidate
    return None


def test_default_off_bit_exact_vs_879_baseline(tmp_path: Path) -> None:
    import betelgeuze_engine_v2_native as new_native

    try:
        arch_profile = str(new_native.build_info().get("arch_profile", "portable"))
    except Exception:
        arch_profile = "portable"
    baseline_site = _baseline_site(arch_profile)
    if baseline_site is None:
        pytest.skip(
            f"Wave C baseline native site not available for arch {arch_profile}"
        )
    new_site = Path(new_native.__file__).resolve().parents[1]
    cases = {
        "1gpk": {
            "receptor": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1gpk/1gpk_receptor.pdb",
            "ligand": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1gpk/1gpk_smiles_init_ligand.sdf",
            "pocket": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1gpk/1gpk_pocket.json",
        },
        "1h23": {
            "receptor": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1h23/1h23_receptor.pdb",
            "ligand": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1h23/1h23_smiles_init_ligand.sdf",
            "pocket": "/home/betelgeuze/.gemini/antigravity/brain/"
            "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
            "step5_parity_cases/1h23/1h23_pocket.json",
        },
        "3ag9": {
            "receptor": "/tmp/betelgeuze_casf85/cases/3ag9/3ag9_receptor.pdb",
            "ligand": "/tmp/betelgeuze_casf85/cases/3ag9/3ag9_smiles_init_ligand.sdf",
            "pocket": "/tmp/betelgeuze_casf85/cases/3ag9/3ag9_pocket.json",
        },
    }
    # Resolve 3ag9 via manifest when present, else skip gracefully.
    manifest_path = Path("/tmp/betelgeuze_casf85/manifest.json")
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        by_id = {
            str(item.get("case_id") or item.get("pdb_id")): item
            for item in manifest.get("cases", [])
        }
        if "3ag9" in by_id:
            cases["3ag9"] = {
                "receptor": by_id["3ag9"]["receptor_pdb"],
                "ligand": by_id["3ag9"]["init_sdf"],
                "pocket": by_id["3ag9"]["pocket_json"],
            }
    for spec in cases.values():
        if any(not Path(v).is_file() for v in spec.values()):
            pytest.skip("default-off parity inputs unavailable")
    probe = tmp_path / "probe.py"
    probe.write_text(
        textwrap.dedent(
            """
            import json
            import sys
            import numpy as np
            from pathlib import Path
            import betelgeuze_engine_v2_native as native
            from betelgeuze_app import docking_pipeline as dp
            from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
            from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds
            cases = json.loads(Path(sys.argv[1]).read_text())
            out = {"native_file": native.__file__, "cases": {}}
            for name, spec in sorted(cases.items()):
                rec0 = dp._load_structure(Path(spec["receptor"]), "receptor", backend="numpy")
                lig0 = dp._load_structure(Path(spec["ligand"]), "ligand", backend="numpy")
                pdef = dp._parse_pocket(spec["pocket"], lig0.coordinates_np[0], [a.element for a in lig0.atoms])
                recf, lig, _ = dp.prepare_scoring_systems(rec0, lig0, pocket=pdef)
                rec, _ = dp.crop_receptor_to_pocket(recf, pdef, pair_cutoff_angstrom=8.0, margin_angstrom=4.0)
                rotors = dp.detect_ligand_rotors(lig)
                cfg = ScorerV2Config()
                sess = ScorerV2Session(rec, lig, pdef["center"], pdef["size"], rotors=rotors, config=cfg)
                coords = np.asarray(lig.coordinates_np[0], dtype=np.float64)
                terms = sess.score_terms(coords)
                value, grad = sess.score_and_grad(coords)
                entry = {"terms": {k: float(v) for k, v in terms.items()}, "value": float(value), "grad": np.asarray(grad).tolist(), "grid": {}, "ils": {}}
                topo = detect_nested_rotatable_bonds(lig)
                ref = np.ascontiguousarray(coords)
                for precision in ("f64", "f32"):
                    grid = native.NativeAffinityGrid(sess._native, spacing=0.30, margin=3.0, grid_precision=precision)
                    energy, ggrid = grid.eval_total_and_grad(sess._native, coords)
                    entry["grid"][precision] = {"energy": float(energy), "grad": np.asarray(ggrid).tolist()}
                    ils = native.run_rust_ils_docking(sess._native, ref, list(topo.heavy_mask), list(topo.bonds), list(topo.rotatable_bonds), master_seed=7, exhaustiveness=4, mc_steps=10, n_polish=4, thread_count=2, grid_precision=precision)
                    entry["ils"][precision] = {"scores": [float(p["total_score"]) for p in ils["poses"]], "coord_sums": [float(np.sum(np.asarray(p["coordinates"]) ** 2)) for p in ils["poses"]]}
                out["cases"][name] = entry
            Path(sys.argv[2]).write_text(json.dumps(out, sort_keys=True))
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )
    cases_path = tmp_path / "cases.json"
    cases_path.write_text(json.dumps(cases), encoding="utf-8")
    outputs = {}
    for label, site in (("baseline", baseline_site), ("new", new_site)):
        out_path = tmp_path / f"{label}.json"
        env = {
            **os.environ,
            "PYTHONPATH": f"{site}:{ROOT}",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.run(
            [sys.executable, "-B", str(probe), str(cases_path), str(out_path)],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )
        assert proc.returncode == 0, f"{label} probe failed:\n{proc.stderr}"
        outputs[label] = json.loads(out_path.read_text(encoding="utf-8"))
    for name in ("1gpk", "1h23", "3ag9"):
        new_case = outputs["new"]["cases"][name]
        base_case = outputs["baseline"]["cases"][name]
        assert set(new_case["terms"]) == set(base_case["terms"])
        for key, new_val in new_case["terms"].items():
            assert abs(float(new_val) - float(base_case["terms"][key])) == 0.0
        assert new_case["value"] == base_case["value"]
        assert float(
            np.max(
                np.abs(
                    np.asarray(new_case["grad"])
                    - np.asarray(base_case["grad"])
                )
            )
        ) == 0.0
        for precision in ("f64", "f32"):
            grid_new = new_case["grid"][precision]
            grid_base = base_case["grid"][precision]
            assert grid_new["energy"] == grid_base["energy"]
            assert float(
                np.max(
                    np.abs(
                        np.asarray(grid_new["grad"])
                        - np.asarray(grid_base["grad"])
                    )
                )
            ) == 0.0
            assert new_case["ils"][precision]["scores"] == base_case["ils"][precision]["scores"]
            assert new_case["ils"][precision]["coord_sums"] == base_case["ils"][precision]["coord_sums"]


def test_zero_torch_runtime_import() -> None:
    code = (
        "import sys\n"
        "import betelgeuze_engine_v2.docking.scorer_v2\n"
        "import betelgeuze_engine_v2.docking.flex_sidechains\n"
        "import betelgeuze_app.docking_pipeline\n"
        "assert 'torch' not in sys.modules, 'torch imported by product runtime'\n"
        "print('zero_torch_ok')\n"
    )
    env = {
        **os.environ,
        "PYTHONPATH": os.environ.get(
            "PYTHONPATH", f"{ROOT}"
        ),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "zero_torch_ok" in proc.stdout
