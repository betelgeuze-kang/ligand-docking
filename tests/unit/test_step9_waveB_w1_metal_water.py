"""Step 9 Wave B W1 tests: metal coordination + binding-site water potentials.

Covers:
- smooth finite metal chelation optimum/repulsion/derivatives
- deterministic binding-water identification (pocket radius + >=2 H-bonds)
- PDB/mmCIF raw water preservation metadata and bit3/bit4 flag layout
- water bridge favorable vs displacement finite penalty
- Python/Rust exact parity, finite-difference gradients, f64/f32 grid paths
- grid-cache fingerprint option isolation and zero-torch runtime import
"""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap

import numpy as np
import pytest
import torch

from betelgeuze_engine_v2.docking import scorer_v2 as sv
from betelgeuze_engine_v2.docking.scorer_v2 import (
    ScorerV2Config,
    ScorerV2Session,
    derive_scorer_v2_typing,
    identify_binding_waters,
    python_reference_score_and_grad,
)
from betelgeuze_engine_v2.io import parse_mmcif_receptor, parse_pdb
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


def _atom(index: int, name: str, element: str, residue_index: int, charge: int = 0) -> Atom:
    return Atom(
        index=index,
        name=name,
        element=element,
        atomic_number=atomic_number_for_element(element),
        residue_index=residue_index,
        formal_charge=charge,
        partial_charge_e=0.0,
    )


def _system(
    atom_specs: list[tuple[str, str, tuple[float, float, float], int]],
    residues_spec: list[tuple[str, tuple[int, ...], str, bool]],
    bonds_spec: list[tuple[int, int, float]] = (),
) -> AllAtomSystem:
    atoms = [
        _atom(idx, name, elem, res_idx)
        for idx, (name, elem, xyz, res_idx) in enumerate(atom_specs)
    ]
    coords = [xyz for (_, _, xyz, _) in atom_specs]
    bonds = [
        Bond(index=bi, atom_i=min(a, b), atom_j=max(a, b), order=order)
        for bi, (a, b, order) in enumerate(bonds_spec)
    ]
    residues = []
    for index, (name, atom_indices, entity_type, hetero) in enumerate(residues_spec):
        residues.append(
            Residue(
                index=index,
                name=name,
                chain_index=0,
                sequence_number=index + 1,
                atom_indices=tuple(atom_indices),
                entity_type=entity_type,
                hetero=hetero,
            )
        )
    chain = Chain(index=0, chain_id="A", residue_indices=tuple(range(len(residues))))
    return AllAtomSystem(
        system_id="synthetic-waveB",
        atoms=tuple(atoms),
        bonds=tuple(bonds),
        residues=tuple(residues),
        chains=(chain,),
        coordinates=torch.tensor([coords], dtype=torch.float64),
        provenance=StructureProvenance(source_format="synthetic", source_id="synthetic-waveB"),
    )


def _metal_water_session(*, metal: bool, keep_water: bool):
    # Receptor: Zn metal at origin; water O at (6, 0, 0) H-bonded to polar
    # atoms from two distinct protein residues (ALA and GLY) and buried by >=8
    # protein heavy atoms; a second non-qualifying water far away.
    rec = _system(
        [
            ("ZN", "Zn", (0.0, 0.0, 0.0), 0),
            ("N", "N", (9.0, 0.0, 0.0), 1),
            ("O", "O", (3.0, 0.0, 0.0), 1),
            ("CA", "C", (8.0, 0.0, 0.0), 1),
            ("C", "C", (8.0, 0.0, 1.0), 1),
            ("CB", "C", (8.0, 1.0, 0.0), 1),
            ("N", "N", (6.0, 3.0, 0.0), 2),
            ("O", "O", (6.0, -3.0, 0.0), 2),
            ("CA", "C", (6.0, 2.0, 0.0), 2),
            ("C", "C", (6.0, -2.0, 0.0), 2),
            ("OW", "O", (6.0, 0.0, 0.0), 3),
            ("OW2", "O", (60.0, 0.0, 0.0), 4),
        ],
        [
            ("ZN", (0,), "non_polymer", True),
            ("ALA", (1, 2, 3, 4, 5), "polymer", False),
            ("GLY", (6, 7, 8, 9), "polymer", False),
            ("HOH", (10,), "non_polymer", True),
            ("WAT", (11,), "non_polymer", True),
        ],
    )
    lig = _system(
        [
            ("O1", "O", (2.15, 0.0, 0.0), 0),
            ("C1", "C", (3.45, 0.0, 0.0), 0),
        ],
        [("LIG", (0, 1), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0)],
    )
    cfg = ScorerV2Config(
        metal_coordination=metal,
        keep_binding_waters=keep_water,
        w_box=0.0,
    )
    session = ScorerV2Session(
        rec, lig, (6.0, 0.0, 0.0), (24.0, 24.0, 24.0), config=cfg
    )
    return rec, lig, session, cfg


def _fd_gradient(session: ScorerV2Session, coords: np.ndarray, eps: float = 1.0e-6) -> np.ndarray:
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


def test_metal_coordination_potential_optimum_repulsion_and_finite_derivatives() -> None:
    energies = {r: sv.metal_coordination_pair_energy_and_deriv(r) for r in (0.0, 0.4, 0.8, 1.2, 1.5, 1.95, 2.15, 2.35, 2.8, 3.5, 4.0, 4.5, 5.0, 6.0)}
    for r, (energy, deriv) in energies.items():
        assert math.isfinite(energy) and math.isfinite(deriv)
    # optimum near 2.15 A within 1.95-2.35 A and finite bounded energy
    assert energies[2.15][0] == pytest.approx(-2.5, abs=1e-12)
    assert energies[2.15][1] == pytest.approx(0.0, abs=1e-12)
    assert energies[1.95][0] == pytest.approx(energies[2.35][0], abs=1e-12)
    assert energies[1.95][0] > energies[2.15][0]
    # short-range bounded repulsive wall rises below the well
    assert energies[0.8][0] > 8.0
    assert energies[0.0][0] > 10.0
    assert energies[1.5][0] > 0.0
    # finite cutoff saturation
    assert energies[5.0] == (0.0, 0.0)
    assert energies[6.0] == (0.0, 0.0)
    # analytic derivatives match central finite differences away from piecewise curvature
    for r in (0.4, 0.8, 1.2, 1.6, 2.15, 2.6, 3.2, 4.2):
        eps = 1.0e-7
        e_plus, _ = sv.metal_coordination_pair_energy_and_deriv(r + eps)
        e_minus, _ = sv.metal_coordination_pair_energy_and_deriv(r - eps)
        _, deriv = sv.metal_coordination_pair_energy_and_deriv(r)
        assert abs((e_plus - e_minus) / (2.0 * eps) - deriv) < 2.0e-5
    # C1 continuity at repulsive-wall boundary and cutoff boundary
    for r in (1.95, 4.0, 5.0):
        eps = 1.0e-9
        e_left, d_left = sv.metal_coordination_pair_energy_and_deriv(max(0.0, r - eps))
        e_right, d_right = sv.metal_coordination_pair_energy_and_deriv(r + eps)
        assert abs(e_left - e_right) < 1.0e-6
        assert abs(d_left - d_right) < 1.0e-4


def test_identify_binding_waters_pocket_radius_hbond_and_typing_flags() -> None:
    # Water at origin forms H-bonds (<=3.2 A) to polar atoms from two
    # distinct protein residues and is buried by >=8 protein heavy atoms;
    # another water is outside the pocket radius; another has only one
    # receptor polar partner (plus insufficient burial/distinct residues).
    rec = _system(
        [
            ("N1", "N", (3.0, 0.0, 0.0), 0),
            ("O1", "O", (-3.0, 0.0, 0.0), 0),
            ("N2", "N", (10.0, 0.0, 0.0), 0),
            ("OW_A", "O", (0.0, 0.0, 0.0), 1),
            ("OW_OUT", "O", (24.0, 0.0, 0.0), 2),
            ("OW_ONE", "O", (10.0, 0.0, 0.0), 3),  # coincident with N2 only (1 contact)
            ("CA1", "C", (2.0, 1.5, 0.0), 0),
            ("C1", "C", (1.5, -1.5, 0.0), 0),
            ("CB1", "C", (0.5, 2.2, 0.0), 0),
            ("C2", "C", (0.5, -2.2, 0.0), 0),
            ("N3", "N", (0.0, 3.0, 0.0), 4),
            ("CA3", "C", (1.5, 3.2, 0.0), 4),
            ("C3", "C", (-1.5, 3.2, 0.0), 4),
            ("O3", "O", (0.0, 4.2, 0.0), 4),
        ],
        [
            ("ALA", (0, 1, 6, 7, 8, 9), "polymer", False),
            ("HOH", (3,), "non_polymer", True),
            ("WAT", (4,), "non_polymer", True),
            ("DOD", (5,), "non_polymer", True),
            ("GLY", (10, 11, 12, 13), "polymer", False),
        ],
    )
    info = identify_binding_waters(
        rec,
        pocket_center=(0.0, 0.0, 0.0),
        pocket_size=(20.0, 20.0, 20.0),
    )
    assert info["candidate_water_count"] == 3
    assert info["selected_water_count"] == 1
    selected = info["selected"][0]
    assert selected["atom_index"] == 3
    assert selected["residue_name"] == "HOH"
    assert selected["receptor_hbond_count"] >= 2
    assert selected["in_pocket"] is True
    by_index = {entry["atom_index"]: entry for entry in info["candidates"]}
    assert by_index[4]["in_pocket"] is False and by_index[4]["qualifies"] is False
    assert by_index[5]["receptor_hbond_count"] == 1 and by_index[5]["qualifies"] is False

    typing_off = derive_scorer_v2_typing(
        rec,
        _system([("C1", "C", (0.0, 6.0, 0.0), 0)], [("LIG", (0,), "non_polymer", True)]),
        keep_binding_waters=False,
        pocket_center=(0.0, 0.0, 0.0),
        pocket_size=(20.0, 20.0, 20.0),
    )
    assert len(typing_off.rec_heavy_binding_water) == len(typing_off.rec_heavy_indices)
    assert sum(typing_off.rec_heavy_binding_water) == 0

    typing_on = derive_scorer_v2_typing(
        rec,
        _system([("C1", "C", (0.0, 6.0, 0.0), 0)], [("LIG", (0,), "non_polymer", True)]),
        keep_binding_waters=True,
        pocket_center=(0.0, 0.0, 0.0),
        pocket_size=(20.0, 20.0, 20.0),
    )
    retained = [
        typing_on.rec_heavy_indices[i]
        for i, flag in enumerate(typing_on.rec_heavy_binding_water)
        if flag
    ]
    assert retained == [3]
    # Water atoms are tagged bit4=0x10 and never metal/donor/acceptor in generic flags.
    session = ScorerV2Session(
        rec,
        _system([("C1", "C", (0.0, 6.0, 0.0), 0)], [("LIG", (0,), "non_polymer", True)]),
        (0.0, 0.0, 0.0),
        (20.0, 20.0, 20.0),
        config=ScorerV2Config(keep_binding_waters=True, w_box=0.0),
    )
    flags = session._native.receptor_flags
    water_entries = [
        flags[i]
        for i, flag in enumerate(session.typing.rec_heavy_binding_water)
        if flag
    ]
    assert len(water_entries) == 1
    assert water_entries[0] & 0x10 == 0x10
    assert water_entries[0] & (0x01 | 0x02 | 0x04 | 0x08) == 0


def test_parser_water_preservation_metadata_default_off_and_on() -> None:
    pdb_text = (
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C  \n"
        "ATOM      2  N   ALA A   1       1.400   0.000   0.000  1.00  0.00           N  \n"
        "HETATM    3  O   HOH A   2       3.000   0.000   0.000  1.00  0.00           O  \n"
        "HETATM    4 ZN    ZN A   3       6.000   0.000   0.000  1.00  0.00          ZN  \n"
        "END\n"
    )
    public = parse_pdb(pdb_text, backend="numpy")
    assert public.atom_count == 4  # raw public parser retains water + metal atoms
    default = parse_pdb_impl(pdb_text, backend="numpy")
    enabled = parse_pdb_impl(pdb_text, backend="numpy", keep_binding_waters=True)
    assert default.atom_count == enabled.atom_count == 4
    assert "binding_water_preservation" not in default.metadata
    wp = enabled.metadata["binding_water_preservation"]
    assert wp["enabled"] is True
    assert wp["water_residue_count"] == 1
    assert wp["water_atom_count"] == 1
    assert wp["water_atom_indices"] == [2]

    mmcif_text = (
        "data_test\n"
        "loop_\n"
        "_atom_site.group_PDB\n"
        "_atom_site.id\n"
        "_atom_site.type_symbol\n"
        "_atom_site.label_atom_id\n"
        "_atom_site.label_comp_id\n"
        "_atom_site.label_asym_id\n"
        "_atom_site.label_seq_id\n"
        "_atom_site.Cartn_x\n"
        "_atom_site.Cartn_y\n"
        "_atom_site.Cartn_z\n"
        "ATOM 1 C CA ALA A 1 0.0 0.0 0.0\n"
        "ATOM 2 N N ALA A 1 1.4 0.0 0.0\n"
        "HETATM 3 O O HOH A 2 3.0 0.0 0.0\n"
        "HETATM 4 ZN ZN ZN A 3 6.0 0.0 0.0\n"
    )
    mm_default = parse_mmcif_receptor(mmcif_text, backend="numpy")
    mm_enabled = parse_mmcif_receptor(
        mmcif_text, backend="numpy", keep_binding_waters=True
    )
    assert mm_default.atom_count == mm_enabled.atom_count == 4
    assert "binding_water_preservation" not in mm_default.metadata
    mm_wp = mm_enabled.metadata["binding_water_preservation"]
    assert mm_wp["water_residue_count"] == 1
    assert mm_wp["water_atom_count"] == 1
    assert mm_wp["water_atom_indices"] == [2]


def test_water_bridge_favorable_and_displacement_penalty_finite() -> None:
    # v2 two-scale bounded potentials: per-water bridge cap 0.5 kcal/mol,
    # finite displacement cap 3.0 kcal/mol.
    weight_pos, d_weight_pos = sv.water_bridge_contact_weight_and_deriv(2.85)
    assert weight_pos == pytest.approx(1.0, abs=1e-12)
    assert d_weight_pos == pytest.approx(0.0, abs=1e-12)
    assert sv.water_bridge_contact_weight_and_deriv(3.2) == (0.0, 0.0)
    assert sv.water_bridge_contact_weight_and_deriv(4.0) == (0.0, 0.0)
    bridge_pos, d_bridge_pos = sv.water_bridge_saturation_energy_and_deriv(
        sv.WATER_BRIDGE_CONTACT_DEPTH_KCAL * weight_pos
    )
    assert -sv.WATER_BRIDGE_CAP_KCAL <= bridge_pos < 0.0
    assert d_bridge_pos < 0.0
    bridge_cap, d_bridge_cap = sv.water_bridge_saturation_energy_and_deriv(1.0e6)
    assert bridge_cap == pytest.approx(-sv.WATER_BRIDGE_CAP_KCAL, abs=1e-12)
    assert abs(d_bridge_cap) < 1e-12

    d_weight0, dd0 = sv.water_displacement_contact_weight_and_deriv(0.0, 3.10)
    assert d_weight0 == pytest.approx(1.0, abs=1e-12)
    disp0, d_disp0 = sv.water_displacement_saturation_energy_and_deriv(d_weight0)
    assert 0.0 < disp0 <= sv.WATER_DISPLACE_CAP_KCAL + 1e-12
    assert math.isfinite(disp0) and math.isfinite(d_disp0)
    disp_cap, d_disp_cap = sv.water_displacement_saturation_energy_and_deriv(1.0e6)
    assert disp_cap == pytest.approx(sv.WATER_DISPLACE_CAP_KCAL, abs=1e-12)
    assert abs(d_disp_cap) < 1e-12
    shrink = [
        sv.water_displacement_saturation_energy_and_deriv(
            sv.water_displacement_contact_weight_and_deriv(r, 3.10)[0]
        )[0]
        for r in (2.6, 2.2, 1.8, 1.4, 1.0, 0.5, 0.0)
    ]
    assert all(math.isfinite(v) and 0.0 <= v <= sv.WATER_DISPLACE_CAP_KCAL + 1e-12 for v in shrink)
    assert shrink[0] <= shrink[2] <= shrink[-1]
    for r in (0.5, 1.5, 2.2, 2.85, 3.1, 3.19):
        eps = 1.0e-7
        w_plus, _ = sv.water_bridge_contact_weight_and_deriv(r + eps)
        w_minus, _ = sv.water_bridge_contact_weight_and_deriv(r - eps)
        _, dw = sv.water_bridge_contact_weight_and_deriv(r)
        assert abs((w_plus - w_minus) / (2 * eps) - dw) < 1.0e-4
        p_plus, _ = sv.water_displacement_contact_weight_and_deriv(r + eps, 3.10)
        p_minus, _ = sv.water_displacement_contact_weight_and_deriv(r - eps, 3.10)
        _, dp = sv.water_displacement_contact_weight_and_deriv(r, 3.10)
        assert abs((p_plus - p_minus) / (2 * eps) - dp) < 1.0e-4

    # End-to-end scorer: per-water bridge cap; overlap penalty finite.
    rec, lig, base_session, _ = _metal_water_session(metal=False, keep_water=True)
    assert sum(base_session.typing.rec_heavy_binding_water) == 1
    coords_bridge = np.array([[6.0, 2.85, 0.0], [6.0, 3.85, 0.0]])
    terms_bridge = base_session.score_terms(coords_bridge)
    assert -sv.WATER_BRIDGE_CAP_KCAL <= terms_bridge["water_bridge"] < 0.0
    assert terms_bridge["water_displacement"] == pytest.approx(0.0, abs=1e-12)
    coords_overlap = np.array([[6.0, 0.0, 0.0], [6.0, 10.0, 0.0]])
    terms_overlap = base_session.score_terms(coords_overlap)
    assert math.isfinite(terms_overlap["total_score"])
    assert math.isfinite(terms_overlap["water_displacement"])
    assert 0.0 < terms_overlap["water_displacement"] <= sv.WATER_DISPLACE_CAP_KCAL + 1e-9

def test_python_rust_parity_enabled_options_gradients_and_flag_layout() -> None:
    for metal, keep in ((False, False), (True, False), (False, True), (True, True)):
        rec, lig, session, cfg = _metal_water_session(metal=metal, keep_water=keep)
        coords = np.ascontiguousarray(lig.coordinates[0].numpy(), dtype=np.float64)
        terms = session.score_terms(coords)
        val, grad = session.score_and_grad(coords)
        py_terms, py_grad = python_reference_score_and_grad(
            session.typing,
            coords,
            session.box_center,
            session.box_half,
            cfg,
        )
        assert abs(val - py_terms["total_score"]) < 1.0e-12
        for key in ("gauss1", "gauss2", "repulsion", "hydrophobic", "hbond", "elec", "internal", "box_wall", "total_score"):
            assert abs(float(terms[key]) - float(py_terms[key])) < 1.0e-12
        if metal or keep:
            for key in ("metal_coordination", "water_bridge", "water_displacement"):
                assert key in terms
                assert abs(float(terms[key]) - float(py_terms[key])) < 1.0e-12
        else:
            assert not any(k in terms for k in ("metal_coordination", "water_bridge", "water_displacement"))
        assert float(np.max(np.abs(grad - py_grad))) < 1.0e-12
        fd = _fd_gradient(session, coords, eps=1.0e-6)
        assert float(np.max(np.abs(grad - fd))) < 2.0e-5
        if metal:
            assert session._native.metal_coordination_enabled is True
            assert terms["metal_coordination"] < -0.5
            # Zn bit3 flag present
            assert any(flag & 0x08 for flag in session._native.receptor_flags)
            # ligand O (coordinating) true, C false
            assert list(session.typing.lig_heavy_metal_coordinating) == [True, False]
        if keep:
            flags = session._native.receptor_flags
            assert sum(1 for flag in flags if flag & 0x10) == 1
            assert session.typing.rec_heavy_binding_water.count(True) == 1
    # Default config flags are off.
    default_cfg = ScorerV2Config()
    assert default_cfg.metal_coordination is False
    assert default_cfg.keep_binding_waters is False


def test_grid_f64_f32_paths_and_ils_support_for_enabled_options() -> None:
    isolation = pytest.importorskip("betelgeuze_engine_v2_native")
    for metal, keep in ((True, False), (False, True), (True, True)):
        rec, lig, session, _ = _metal_water_session(metal=metal, keep_water=keep)
        coords = np.ascontiguousarray(lig.coordinates[0].numpy(), dtype=np.float64)
        exact, _ = session.score_and_grad(coords)
        grid_energies = {}
        for precision in ("f64", "f32"):
            grid = isolation.NativeAffinityGrid(
                session._native,
                spacing=0.30,
                margin=3.0,
                grid_precision=precision,
            )
            energy, grad = grid.eval_total_and_grad(session._native, coords)
            assert math.isfinite(float(energy))
            assert bool(np.isfinite(grad).all())
            grid_energies[precision] = float(energy)
        assert abs(grid_energies["f64"] - grid_energies["f32"]) < 1.0e-2
        # ILS grid search works for f64 and f32 and returns finite enabled score terms.
        from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

        topo = detect_nested_rotatable_bonds(lig)
        ref = np.ascontiguousarray(lig.coordinates[0].numpy(), dtype=np.float64)
        results = {}
        for precision in ("f64", "f32"):
            result = isolation.run_rust_ils_docking(
                session._native,
                ref,
                list(topo.heavy_mask),
                list(topo.bonds),
                list(topo.rotatable_bonds),
                master_seed=7,
                exhaustiveness=2,
                mc_steps=4,
                n_polish=2,
                thread_count=1,
                grid_precision=precision,
            )
            assert len(result["poses"]) >= 1
            pose = result["poses"][0]
            assert math.isfinite(float(pose["total_score"]))
            assert "metal_coordination" in pose["score_terms"]
            assert "water_bridge" in pose["score_terms"]
            assert "water_displacement" in pose["score_terms"]
            results[precision] = result
        assert len(results["f64"]["poses"]) == len(results["f32"]["poses"])


def test_grid_cache_fingerprint_isolation_and_zero_torch_import() -> None:
    isolation = pytest.importorskip("betelgeuze_engine_v2_native")
    rec, lig, base, _ = _metal_water_session(metal=False, keep_water=False)
    _, _, metal, _ = _metal_water_session(metal=True, keep_water=False)
    _, _, water, _ = _metal_water_session(metal=False, keep_water=True)
    fps = {
        base._native.receptor_grid_fingerprint_hex,
        metal._native.receptor_grid_fingerprint_hex,
        water._native.receptor_grid_fingerprint_hex,
    }
    assert len(fps) == 3
    cache = isolation.NativeReceptorGridCache(
        base._native,
        spacing=0.30,
        margin=3.0,
        grid_precision="f64",
        thread_count=1,
        prebuild_palette=False,
    )
    from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

    topo = detect_nested_rotatable_bonds(lig)
    ref = np.ascontiguousarray(lig.coordinates[0].numpy(), dtype=np.float64)
    # Matching context works via cache.
    ok = isolation.run_rust_ils_docking(
        base._native,
        ref,
        list(topo.heavy_mask),
        list(topo.bonds),
        list(topo.rotatable_bonds),
        master_seed=7,
        exhaustiveness=1,
        mc_steps=2,
        n_polish=1,
        thread_count=1,
        receptor_grid_cache=cache,
    )
    assert isinstance(ok["grid_cache_hit"], (bool, int))
    # Cross-option cache reuse fails closed.
    with pytest.raises(ValueError, match="receptor_grid_cache mismatch"):
        isolation.run_rust_ils_docking(
            metal._native,
            ref,
            list(topo.heavy_mask),
            list(topo.bonds),
            list(topo.rotatable_bonds),
            master_seed=7,
            exhaustiveness=1,
            mc_steps=2,
            n_polish=1,
            thread_count=1,
            receptor_grid_cache=cache,
        )

    probe = textwrap.dedent("""
    import sys
    import inspect
    import numpy as np
    sys.modules["torch"] = None
    from betelgeuze_engine_v2.docking import scorer_v2 as sv
    import betelgeuze_engine_v2_native as native
    assert sys.modules.get("torch") is None
    sig = inspect.signature(native.NativeScorerV2Context)
    assert "metal_coordination" in sig.parameters
    assert "keep_binding_waters" in sig.parameters
    e, d = sv.metal_coordination_pair_energy_and_deriv(2.15)
    assert np.isfinite(e) and np.isfinite(d)
    print("ok")
    """)
    native_parent = str(Path(isolation.__file__).resolve().parents[1])
    env = {
        **os.environ,
        "PYTHONPATH": f"{native_parent}:{ROOT}",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().splitlines()[-1] == "ok"
