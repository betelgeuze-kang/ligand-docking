"""Step 12 Phase 5: metal_coordination v3 neutral thiol S-H typing & cap/depth balance tests."""
from __future__ import annotations

import math
from pathlib import Path
import sys

import numpy as np
import pytest
import torch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import scorer_v2 as sv  # noqa: E402
from betelgeuze_engine_v2.molecular.models import (  # noqa: E402
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    atomic_number_for_element,
)


def _make_system(
    atom_specs: list[tuple[str, str, tuple[float, float, float], int, int]],
    residues_spec: list[tuple[str, tuple[int, ...], str, bool]],
    bonds_spec: list[tuple[int, int, float]] = (),
) -> AllAtomSystem:
    atoms = [
        Atom(
            index=idx,
            name=name,
            element=elem,
            atomic_number=atomic_number_for_element(elem),
            residue_index=res_idx,
            formal_charge=charge,
            partial_charge_e=0.0,
        )
        for idx, (name, elem, _xyz, res_idx, charge) in enumerate(atom_specs)
    ]
    coords = [xyz for (_name, _elem, xyz, _res_idx, _charge) in atom_specs]
    bonds = [
        Bond(index=bi, atom_i=min(a, b), atom_j=max(a, b), order=order)
        for bi, (a, b, order) in enumerate(bonds_spec)
    ]
    residues = [
        Residue(
            index=idx,
            name=name,
            chain_index=0,
            sequence_number=idx + 1,
            atom_indices=tuple(atom_indices),
            entity_type=entity_type,
            hetero=hetero,
        )
        for idx, (name, atom_indices, entity_type, hetero) in enumerate(
            residues_spec
        )
    ]
    chain = Chain(
        index=0, chain_id="A", residue_indices=tuple(range(len(residues)))
    )
    return AllAtomSystem(
        system_id="synthetic-metal-v3",
        atoms=tuple(atoms),
        bonds=tuple(bonds),
        residues=tuple(residues),
        chains=(chain,),
        coordinates=torch.tensor([coords], dtype=torch.float64),
        provenance=StructureProvenance(
            source_format="synthetic", source_id="synthetic-metal-v3"
        ),
    )


def _zn_receptor(coords: list[tuple[float, float, float]]) -> AllAtomSystem:
    atom_specs = [
        (f"ZN{i}", "Zn", xyz, i, 2) for i, xyz in enumerate(coords)
    ]
    residues = [
        ("ZN", (i,), "non_polymer", True) for i in range(len(coords))
    ]
    return _make_system(atom_specs, residues)


def test_neutral_thiol_and_thiolate_sulfur_metal_coordination_typing() -> None:
    rec = _zn_receptor([(0.0, 0.0, 0.0)])

    # 1. Neutral thiol R-SH (C-S-H, formal_charge=0) -> metal coordinating True
    thiol = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("C1", "C", (3.95, 0.0, 0.0), 0, 0),
            ("H1", "H", (2.15, 1.34, 0.0), 0, 0),
        ],
        [("LIG", (0, 1, 2), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0), (0, 2, 1.0)],
    )
    t_thiol = sv.derive_scorer_v2_typing(rec, thiol, metal_coordination=True)
    assert t_thiol.lig_heavy_metal_coordinating == (True, False)

    # 2. H2S (0 heavy neighbors, 2 attached H, formal_charge=0) -> True
    h2s = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("H1", "H", (2.15, 1.34, 0.0), 0, 0),
            ("H2", "H", (2.15, -1.34, 0.0), 0, 0),
        ],
        [("LIG", (0, 1, 2), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0), (0, 2, 1.0)],
    )
    t_h2s = sv.derive_scorer_v2_typing(rec, h2s, metal_coordination=True)
    assert t_h2s.lig_heavy_metal_coordinating == (True,)

    # 3. Anionic thiolate R-S(-) -> True
    thiolate = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, -1),
            ("C1", "C", (3.95, 0.0, 0.0), 0, 0),
        ],
        [("LIG", (0, 1), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0)],
    )
    t_thiolate = sv.derive_scorer_v2_typing(
        rec, thiolate, metal_coordination=True
    )
    assert t_thiolate.lig_heavy_metal_coordinating == (True, False)

    # 4. Protonated thiol [R-SH2]+ -> False (positive formal charge excluded)
    prot_thiol = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, +1),
            ("C1", "C", (3.95, 0.0, 0.0), 0, 0),
            ("H1", "H", (2.15, 1.34, 0.0), 0, 0),
            ("H2", "H", (2.15, -1.34, 0.0), 0, 0),
        ],
        [("LIG", (0, 1, 2, 3), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0), (0, 2, 1.0), (0, 3, 1.0)],
    )
    t_prot = sv.derive_scorer_v2_typing(
        rec, prot_thiol, metal_coordination=True
    )
    assert t_prot.lig_heavy_metal_coordinating == (False, False)

    # 5. Thioether R-S-R (2 heavy neighbors, 0 H) -> False
    thioether = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("C1", "C", (3.95, 0.0, 0.0), 0, 0),
            ("C2", "C", (2.15, 1.80, 0.0), 0, 0),
        ],
        [("LIG", (0, 1, 2), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0), (0, 2, 1.0)],
    )
    t_ether = sv.derive_scorer_v2_typing(
        rec, thioether, metal_coordination=True
    )
    assert t_ether.lig_heavy_metal_coordinating == (False, False, False)

    # 6. Sulfonamide R-SO2-NH2 (S has 4 heavy neighbors) -> S is False
    sulfonamide = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("O1", "O", (2.15, 1.45, 0.0), 0, 0),
            ("O2", "O", (2.15, -1.45, 0.0), 0, 0),
            ("N1", "N", (3.75, 0.0, 0.5), 0, 0),
            ("C1", "C", (3.75, 0.0, -0.8), 0, 0),
        ],
        [("LIG", (0, 1, 2, 3, 4), "non_polymer", True)],
        bonds_spec=[(0, 1, 2.0), (0, 2, 2.0), (0, 3, 1.0), (0, 4, 1.0)],
    )
    t_sulf = sv.derive_scorer_v2_typing(
        rec, sulfonamide, metal_coordination=True
    )
    assert t_sulf.lig_heavy_metal_coordinating[0] is False

    # 7. Sulfoxide R2S=O (3 heavy neighbors) -> S is False
    sulfoxide = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("O1", "O", (2.15, 1.50, 0.0), 0, 0),
            ("C1", "C", (3.75, 0.0, 0.8), 0, 0),
            ("C2", "C", (3.75, 0.0, -0.8), 0, 0),
        ],
        [("LIG", (0, 1, 2, 3), "non_polymer", True)],
        bonds_spec=[(0, 1, 2.0), (0, 2, 1.0), (0, 3, 1.0)],
    )
    t_sulfox = sv.derive_scorer_v2_typing(
        rec, sulfoxide, metal_coordination=True
    )
    assert t_sulfox.lig_heavy_metal_coordinating[0] is False

    # 8. Sulfinate R-S(=O)-O(-) (3 heavy neighbors) -> S is False, O atoms True
    sulfinate = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("O1", "O", (2.15, 1.50, 0.0), 0, 0),
            ("O2", "O", (2.15, -1.50, 0.0), 0, -1),
            ("C1", "C", (3.85, 0.0, 0.0), 0, 0),
        ],
        [("LIG", (0, 1, 2, 3), "non_polymer", True)],
        bonds_spec=[(0, 1, 2.0), (0, 2, 1.0), (0, 3, 1.0)],
    )
    t_sulfin = sv.derive_scorer_v2_typing(
        rec, sulfinate, metal_coordination=True
    )
    assert t_sulfin.lig_heavy_metal_coordinating == (False, True, True, False)

    # 9. Thiocarbonyl / thioamide C(=S)-N (1 heavy neighbor, C=S order 2.0) -> S is True
    thioamide = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("C1", "C", (3.80, 0.0, 0.0), 0, 0),
            ("N1", "N", (4.50, 1.15, 0.0), 0, 0),
        ],
        [("LIG", (0, 1, 2), "non_polymer", True)],
        bonds_spec=[(0, 1, 2.0), (1, 2, 1.0)],
    )
    t_thioamide = sv.derive_scorer_v2_typing(
        rec, thioamide, metal_coordination=True
    )
    assert t_thioamide.lig_heavy_metal_coordinating[0] is True

    # 10. Disulfide R-S-S-R (2 heavy neighbors, 0 H) -> both S are False
    disulfide = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("S2", "S", (4.20, 0.0, 0.0), 0, 0),
            ("C1", "C", (2.15, 1.80, 0.0), 0, 0),
            ("C2", "C", (4.20, -1.80, 0.0), 0, 0),
        ],
        [("LIG", (0, 1, 2, 3), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0), (0, 2, 1.0), (1, 3, 1.0)],
    )
    t_disulf = sv.derive_scorer_v2_typing(
        rec, disulfide, metal_coordination=True
    )
    assert t_disulf.lig_heavy_metal_coordinating == (
        False,
        False,
        False,
        False,
    )

    # 11. Heavy-only thiol without explicit H -> False (explicit H required)
    heavy_only_thiol = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("C1", "C", (3.95, 0.0, 0.0), 0, 0),
        ],
        [("LIG", (0, 1), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0)],
    )
    t_heavy = sv.derive_scorer_v2_typing(
        rec, heavy_only_thiol, metal_coordination=True
    )
    assert t_heavy.lig_heavy_metal_coordinating == (False, False)


def test_neutral_thiol_python_rust_exact_parity_and_default_off_invariance() -> None:
    rec = _zn_receptor([(0.0, 0.0, 0.0)])
    thiol = _make_system(
        [
            ("S1", "S", (2.15, 0.0, 0.0), 0, 0),
            ("C1", "C", (3.95, 0.1, 0.0), 0, 0),
            ("H1", "H", (2.15, 1.34, 0.0), 0, 0),
        ],
        [("LIG", (0, 1, 2), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0), (0, 2, 1.0)],
    )
    coords = np.asarray(thiol.coordinates_np[0], dtype=np.float64)

    # Default metal_coordination=False: metal term absent and identical to off baseline
    cfg_off = sv.ScorerV2Config(metal_coordination=False, w_box=0.0)
    sess_off = sv.ScorerV2Session(
        rec, thiol, (0.0, 0.0, 0.0), (24.0, 24.0, 24.0), config=cfg_off
    )
    terms_off = sess_off.score_terms(coords)
    assert "metal_coordination" not in terms_off

    # metal_coordination=True: neutral thiol coordinates Zn with exact Python/Rust parity
    cfg_on = sv.ScorerV2Config(metal_coordination=True, w_box=0.0)
    sess_on = sv.ScorerV2Session(
        rec, thiol, (0.0, 0.0, 0.0), (24.0, 24.0, 24.0), config=cfg_on
    )
    terms_on = sess_on.score_terms(coords)
    e_rust, g_rust = sess_on.score_and_grad(coords)
    bd_py, g_py = sv.python_reference_score_and_grad(
        sess_on.typing,
        coords,
        (0.0, 0.0, 0.0),
        (12.0, 12.0, 12.0),
        cfg_on,
    )
    assert terms_on["metal_coordination"] < -1.2
    assert abs(float(e_rust) - float(bd_py["total_score"])) < 1.0e-10
    assert abs(float(terms_on["metal_coordination"]) - float(bd_py["metal_coordination"])) < 1.0e-10
    assert float(np.max(np.abs(np.asarray(g_rust) - np.asarray(g_py)))) < 1.0e-9

    # Finite-difference gradient check on thiol heavy atoms
    eps = 1.0e-6
    g_arr = np.asarray(g_rust, dtype=np.float64)
    for atom_idx in (0, 1):
        for axis in range(3):
            cp = coords.copy()
            cm = coords.copy()
            cp[atom_idx, axis] += eps
            cm[atom_idx, axis] -= eps
            ep, _ = sess_on.score_and_grad(cp)
            em, _ = sess_on.score_and_grad(cm)
            fd = (float(ep) - float(em)) / (2.0 * eps)
            assert abs(fd - float(g_arr[atom_idx, axis])) < 1.0e-4


def test_metal_v3_constants_and_two_metal_desaturation() -> None:
    assert sv.METAL_COORDINATION_V2_DEPTH_KCAL == pytest.approx(1.5, abs=1e-12)
    assert sv.METAL_COORDINATION_V2_CAP_PER_METAL_KCAL == pytest.approx(
        2.5, abs=1e-12
    )
    assert sv.METAL_COORDINATION_V2_CAP_TOTAL_KCAL == pytest.approx(
        3.0, abs=1e-12
    )

    # Single donor at optimal distance stays strictly within (-1.9, -1.2)
    cap_m = sv.METAL_COORDINATION_V2_CAP_PER_METAL_KCAL
    cap_t = sv.METAL_COORDINATION_V2_CAP_TOTAL_KCAL
    depth = sv.METAL_COORDINATION_V2_DEPTH_KCAL
    single_m = -cap_m * math.tanh(depth / cap_m)
    single_e = -cap_t * math.tanh(-single_m / cap_t)
    assert -1.9 < single_e < -1.2

    # Two-metal balanced bidentate pose (2 donors on each Zn) separates cleanly
    # from asymmetric 1+2 donor decoy under v3 caps vs v2 double-cap saturation.
    def _sat(raw_per_metal: list[float]) -> float:
        s = sum(-cap_m * math.tanh(-a / cap_m) for a in raw_per_metal)
        return -cap_t * math.tanh(-s / cap_t)

    e_balanced = _sat([-2.0 * depth, -2.0 * depth])
    e_asym = _sat([-1.0 * depth, -2.0 * depth])
    assert -3.0 < e_balanced < e_asym < -2.0
    assert (e_asym - e_balanced) > 0.20

    # Context fingerprint isolates metal_coordination=False from True
    rec = _zn_receptor([(0.0, 0.0, 0.0)])
    lig = _make_system(
        [("O1", "O", (2.15, 0.0, 0.0), 0, 0), ("C1", "C", (3.55, 0.0, 0.0), 0, 0)],
        [("LIG", (0, 1), "non_polymer", True)],
        bonds_spec=[(0, 1, 1.0)],
    )
    sess_off = sv.ScorerV2Session(
        rec, lig, (0.0, 0.0, 0.0), (24.0, 24.0, 24.0),
        config=sv.ScorerV2Config(metal_coordination=False, w_box=0.0),
    )
    sess_on = sv.ScorerV2Session(
        rec, lig, (0.0, 0.0, 0.0), (24.0, 24.0, 24.0),
        config=sv.ScorerV2Config(metal_coordination=True, w_box=0.0),
    )
    assert (
        sess_off._native.receptor_grid_fingerprint_hex
        != sess_on._native.receptor_grid_fingerprint_hex
    )
