"""Step 12 Phase 2 W3: ROCm HIP-ILS PR #665 algorithmic sync and parity tests.

Pure-Python contract tests run without a GPU. Live GPU parity and R4 streaming
E2E tests skip cleanly when the explicit gfx1030 HIP ILS provider is unavailable.
"""
from __future__ import annotations

import inspect
import math
from pathlib import Path
import re
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import hip_ils_provider as provider  # noqa: E402

HIP_SOURCE = ROOT / "native" / "src" / "hip" / "hip_ils_provider.hip"
GPU_AVAILABLE = provider.is_available()
GPU_SKIP = pytest.mark.skipif(
    not GPU_AVAILABLE,
    reason="hip_ils gfx1030 provider unavailable (fail-closed; no CPU fallback)",
)


def _expected_exhaustiveness(requested: int, mc_steps: int) -> int:
    if mc_steps == 0 and requested >= 12:
        return max(requested, 24)
    return requested


def _expected_mc_steps(mc_steps: int, n_rot: int, n_heavy: int) -> int:
    if mc_steps > 0:
        return mc_steps
    if n_rot <= 2:
        return max(420, min(680, 420 + 45 * n_rot + 4 * n_heavy))
    if n_rot <= 5:
        return max(580, min(960, 500 + 65 * n_rot + 5 * n_heavy))
    return max(900, min(1800, 560 + 95 * n_rot + 5 * n_heavy))


def _atom(index: int, element: str):
    from betelgeuze_engine_v2.molecular.models import Atom, atomic_number_for_element

    return Atom(
        index=index,
        name=f"{element}{index}",
        element=element,
        atomic_number=atomic_number_for_element(element),
        residue_index=0,
        partial_charge_e=0.0,
    )


def _all_atom_system(
    system_id: str,
    coordinates: np.ndarray,
    elements: list[str],
    bonds: list[tuple[int, int]],
    *,
    residue_name: str,
    entity_type: str,
    hetero: bool,
):
    import torch
    from betelgeuze_engine_v2.molecular.models import (
        AllAtomSystem,
        Bond,
        Chain,
        Residue,
        StructureProvenance,
    )

    coords = np.asarray(coordinates, dtype=np.float64)
    atoms = tuple(_atom(index, element) for index, element in enumerate(elements))
    bond_records = tuple(
        Bond(index=index, atom_i=min(a, b), atom_j=max(a, b), order=1.0)
        for index, (a, b) in enumerate(bonds)
    )
    residue = Residue(
        index=0,
        name=residue_name,
        chain_index=0,
        sequence_number=1,
        atom_indices=tuple(range(len(atoms))),
        entity_type=entity_type,
        hetero=hetero,
    )
    chain = Chain(index=0, chain_id="A", residue_indices=(0,))
    return AllAtomSystem(
        system_id=system_id,
        atoms=atoms,
        bonds=bond_records,
        residues=(residue,),
        chains=(chain,),
        coordinates=torch.as_tensor(np.expand_dims(coords, axis=0), dtype=torch.float64),
        provenance=StructureProvenance(
            source_format="synthetic", source_id=system_id
        ),
    )


def _chain_ligand_system(n_heavy: int):
    coords = np.asarray(
        [
            [
                1.25 * index,
                0.55 * math.sin(1.1 * index),
                0.35 * math.cos(0.7 * index),
            ]
            for index in range(n_heavy)
        ],
        dtype=np.float64,
    )
    bonds = [(index, index + 1) for index in range(n_heavy - 1)]
    return _all_atom_system(
        f"sync_lig_{n_heavy}",
        coords,
        ["C"] * n_heavy,
        bonds,
        residue_name="LIG",
        entity_type="ligand",
        hetero=True,
    )


def _pocket_receptor(ligand_coords: np.ndarray, *, seed: int = 123, n_atoms: int = 14):
    rng = np.random.default_rng(seed)
    elements_cycle = ["C", "C", "N", "O", "C", "S"]
    center = ligand_coords.mean(axis=0)
    receptor_coords = []
    elements = []
    for index in range(n_atoms):
        for _ in range(80):
            direction = rng.normal(size=3)
            direction /= np.linalg.norm(direction)
            position = center + rng.uniform(4.0, 5.5) * direction
            if float(np.min(np.linalg.norm(ligand_coords - position[None, :], axis=1))) >= 3.0:
                break
        else:
            position = center + np.asarray([4.0, 0.0, 0.0])
        receptor_coords.append(position)
        elements.append(elements_cycle[index % len(elements_cycle)])
    return _all_atom_system(
        f"sync_rec_{seed}",
        np.asarray(receptor_coords, dtype=np.float64),
        elements,
        [],
        residue_name="ALA",
        entity_type="polymer",
        hetero=False,
    )


def _make_case(n_heavy: int) -> dict:
    from betelgeuze_engine_v2.docking.scorer_v2 import (
        ScorerV2Config,
        ScorerV2Session,
    )
    from betelgeuze_engine_v2.docking.torsion_tree import (
        detect_nested_rotatable_bonds,
    )

    ligand = _chain_ligand_system(n_heavy)
    coords = np.asarray(ligand.coordinates[0].numpy(), dtype=np.float64)
    receptor = _pocket_receptor(coords)
    topo = detect_nested_rotatable_bonds(ligand)
    center = [float(v) for v in coords.mean(axis=0)]
    size = [18.0, 18.0, 18.0]
    session = ScorerV2Session(
        receptor,
        ligand,
        center,
        size,
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    ref = np.ascontiguousarray(coords, dtype=np.float64)
    return {
        "case_id": f"sync_{n_heavy}",
        "scorer_v2_session": session,
        "ref_coords": ref,
        "heavy_mask": list(topo.heavy_mask),
        "bonds": list(topo.bonds),
        "rotatable_bonds": list(topo.rotatable_bonds),
        "pocket": {"center": center, "size": size},
        "n_rot": int(topo.n_rot),
        "n_heavy": int(len(topo.heavy_mask)),
    }


def _run_cpu_ils(case: dict, **overrides):
    import betelgeuze_engine_v2_native as native

    kwargs = dict(
        master_seed=1234,
        exhaustiveness=4,
        mc_steps=4,
        n_polish=2,
        cluster_rmsd=1.0,
        thread_count=4,
        mc_bfgs_iters=5,
        polish_bfgs_iters=10,
        grid_spacing=0.5,
        grid_margin=2.0,
        grid_precision="f32",
    )
    kwargs.update(overrides)
    return native.run_rust_ils_docking(
        case["scorer_v2_session"]._native,
        case["ref_coords"],
        case["heavy_mask"],
        case["bonds"],
        case["rotatable_bonds"],
        **kwargs,
    )


def _run_gpu_ils(case: dict, **overrides):
    kwargs = dict(
        master_seed=1234,
        exhaustiveness=4,
        mc_steps=4,
        n_polish=2,
        cluster_rmsd=1.0,
        thread_count=4,
        mc_bfgs_iters=5,
        polish_bfgs_iters=10,
        grid_spacing=0.5,
        grid_margin=2.0,
        grid_precision="f32",
    )
    kwargs.update(overrides)
    return provider.run_hip_ils_docking(
        case["scorer_v2_session"]._native,
        case["ref_coords"],
        case["heavy_mask"],
        case["bonds"],
        case["rotatable_bonds"],
        scorer_v2_session=case["scorer_v2_session"],
        **kwargs,
    )


def test_effective_schedule_matches_pr665_exhaustive_grid():
    sig = inspect.signature(provider._effective_exhaustiveness)
    assert list(sig.parameters) == ["requested", "mc_steps", "n_rot"]
    assert sig.parameters["n_rot"].default == 0
    for n_rot in (0, 1, 2, 3, 5, 6, 10, 20):
        for n_heavy in (5, 15, 30, 60):
            for requested in (4, 8, 11, 12, 16, 24, 32):
                for mc_steps in (0, 50, 200):
                    expected_e = _expected_exhaustiveness(requested, mc_steps)
                    assert provider._effective_exhaustiveness(requested, mc_steps, n_rot) == expected_e
                    assert provider._effective_exhaustiveness(requested, mc_steps) == expected_e
                    assert provider._effective_mc_steps(mc_steps, n_rot, n_heavy) == _expected_mc_steps(
                        mc_steps, n_rot, n_heavy
                    )


def test_hip_source_defines_pr665_low_rotor_constants_and_branches():
    src = HIP_SOURCE.read_text(encoding="utf-8")
    expected_constants = {
        "kLowRotorConcertedProb": "0.25",
        "kLowRotorFineLocalProb": "0.15",
        "kLowRotorConcertedTranslation": "1.2",
        "kLowRotorFineLocalTranslation": "0.5",
        "kLowRotorConcertedMaxAngle": "0.8",
        "kLowRotorFineLocalMaxAngle": "0.35",
    }
    for name, value in expected_constants.items():
        pattern = rf"constexpr\s+double\s+{re.escape(name)}\s*=\s*{re.escape(value)}\s*;"
        assert re.search(pattern, src), f"missing {name} = {value}"
    assert src.count("void mutate_state_device(") == 1
    assert src.count("mutate_state_device(lv") >= 2
    assert "const double low_rotor_draw = rng.next_f64();" in src
    assert "if (n_rot < 6) {" in src
    assert "if (low_rotor_draw < kLowRotorConcertedProb)" in src
    assert "kLowRotorConcertedProb + kLowRotorFineLocalProb" in src
    assert "n_rot >= 6 && rng.next_f64() < 0.15" in src
    assert "rng.random_unit_vec3(axis);" in src
    assert "quat_exp(domega, qexp);" in src


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"metal_coordination": True}, "metal_coordination"),
        ({"keep_binding_waters": True}, "keep_binding_waters"),
        ({"flex_residues": [{"residue": "A:ALA10", "chi": 1}]}, "flex_residues"),
    ],
)
def test_unsupported_physics_contracts_remain_fail_closed(kwargs, expected):
    with pytest.raises(ValueError, match="hip_ils_unsupported_physics") as exc:
        provider.prepare_hip_ils_batch([{}], **kwargs)
    assert expected in str(exc.value)


def test_provider_fail_closed_env_unset_missing_and_invalid(monkeypatch, tmp_path):
    monkeypatch.delenv(provider.LIBRARY_ENV_VAR, raising=False)
    status = provider.probe()
    assert status["available"] is False
    assert status["fail_closed"] is True
    assert status["fallback_to_cpu"] is False
    assert status["error_code"] == "hip_ils_provider_library_unset"
    with pytest.raises(provider.HipIlsUnavailableError):
        provider._require_library()

    missing = tmp_path / "missing_provider.so"
    monkeypatch.setenv(provider.LIBRARY_ENV_VAR, str(missing))
    status = provider.probe()
    assert status["available"] is False
    assert status["fail_closed"] is True
    assert status["error_code"] == "hip_ils_provider_library_missing"
    with pytest.raises(provider.HipIlsUnavailableError):
        provider._require_library()

    invalid = tmp_path / "not_a_shared_library.so"
    invalid.write_text("not an ELF shared object", encoding="utf-8")
    monkeypatch.setenv(provider.LIBRARY_ENV_VAR, str(invalid))
    status = provider.probe()
    assert status["available"] is False
    assert status["fail_closed"] is True
    assert status["error_code"] == "hip_ils_provider_library_invalid"
    with pytest.raises(provider.HipIlsUnavailableError):
        provider._require_library()


def test_grid_cache_is_ordered_dict_for_lru_hits(monkeypatch):
    from collections import OrderedDict

    assert isinstance(provider._GRID_CACHE, OrderedDict)
    assert hasattr(provider._GRID_CACHE, "move_to_end")

    closed: list[bytes] = []

    class _FakeGrid:
        def __init__(self, key: bytes):
            self.key = key
            self.palette_radii = np.asarray([1.7], dtype=np.float64)
            self.palette_flags = np.asarray([1], dtype=np.uint32)

        def close(self) -> None:
            closed.append(self.key)

    class _FakePrepared:
        def __init__(self, key: bytes):
            self._key = key
            self.palette_radii = np.asarray([1.7], dtype=np.float64)
            self.palette_flags = np.asarray([1], dtype=np.uint32)
            self.box_center = np.asarray([[0.0, 0.0, 0.0]], dtype=np.float64)
            self.box_half = np.asarray([[5.0, 5.0, 5.0]], dtype=np.float64)
            self.rec_coords = np.zeros((1, 3), dtype=np.float64)
            self.rec_radii = np.asarray([1.7], dtype=np.float64)
            self.rec_vdw = np.asarray([1.7], dtype=np.float64)
            self.rec_flags = np.asarray([1], dtype=np.uint32)
            self.config_values = {
                "r_on": 6.0, "r_cut": 8.0, "w_g1": -0.035579, "w_g2": -0.005156,
                "w_rep": 0.840245, "w_hyd": -0.035069, "w_hb": -0.587439,
                "soft_rep_scale": 1.0, "core_vdw_ratio": 0.7, "w_core": 0.0,
            }

        def grid_cache_key(self, spacing: float, margin: float) -> bytes:
            return self._key

    local_cache: OrderedDict[bytes, _FakeGrid] = OrderedDict()
    monkeypatch.setattr(provider, "_GRID_CACHE", local_cache)
    monkeypatch.setattr(
        provider,
        "build_hip_grid_session_raw",
        lambda **kw: _FakeGrid(kw["key"]),
    )

    for key in (b"k0", b"k1", b"k2", b"k3"):
        grid, hit = provider._grid_session_for_prepared(_FakePrepared(key), 0.3, 3.0)
        assert hit is False
        assert grid.key == key

    # Touch k0 so it moves to MRU; k1 becomes LRU and must be evicted next.
    grid_hit, hit = provider._grid_session_for_prepared(_FakePrepared(b"k0"), 0.3, 3.0)
    assert hit is True
    assert grid_hit.key == b"k0"
    assert list(local_cache.keys()) == [b"k1", b"k2", b"k3", b"k0"]

    grid_new, hit = provider._grid_session_for_prepared(_FakePrepared(b"k4"), 0.3, 3.0)
    assert hit is False
    assert grid_new.key == b"k4"
    assert closed == [b"k1"]
    assert list(local_cache.keys()) == [b"k2", b"k3", b"k0", b"k4"]


@GPU_SKIP
@pytest.mark.parametrize("n_heavy, expected_n_rot", [(3, 0), (10, 7)])
@pytest.mark.parametrize("adaptive", [False, True], ids=["explicit_mc", "adaptive_mc"])
def test_cpu_gpu_ils_parity_low_and_high_rotor(n_heavy, expected_n_rot, adaptive):
    case = _make_case(n_heavy)
    assert case["n_rot"] == expected_n_rot
    if adaptive:
        settings = dict(exhaustiveness=16, mc_steps=0)
    else:
        settings = dict(exhaustiveness=4, mc_steps=4)
    cpu = _run_cpu_ils(case, **settings)
    gpu_a = _run_gpu_ils(case, **settings)
    gpu_b = _run_gpu_ils(case, **settings)
    for result in (cpu, gpu_a, gpu_b):
        assert result["poses"]
        assert math.isfinite(float(result["poses"][0]["total_score"]))
        assert np.isfinite(
            np.asarray(result["poses"][0]["coordinates"], dtype=np.float64)
        ).all()
    expected_e = _expected_exhaustiveness(
        settings["exhaustiveness"], settings["mc_steps"]
    )
    expected_mc = _expected_mc_steps(
        settings["mc_steps"], case["n_rot"], case["n_heavy"]
    )
    assert cpu["exhaustiveness"] == expected_e
    assert gpu_a["exhaustiveness"] == expected_e
    assert gpu_b["exhaustiveness"] == expected_e
    assert cpu["mc_steps_per_worker"] == expected_mc
    assert gpu_a["mc_steps_per_worker"] == expected_mc
    assert gpu_b["mc_steps_per_worker"] == expected_mc
    top_a = gpu_a["poses"][0]
    top_b = gpu_b["poses"][0]
    assert float(top_a["total_score"]) == float(top_b["total_score"])
    assert np.array_equal(
        np.asarray(top_a["coordinates"], dtype=np.float64),
        np.asarray(top_b["coordinates"], dtype=np.float64),
    )
    cpu_e = min(float(p["total_score"]) for p in cpu["poses"])
    gpu_e = min(float(p["total_score"]) for p in gpu_a["poses"])
    # Short 4-step high-rotor (n_rot=7) runs can branch into distinct BFGS basins
    # under f32 trilinear rounding; converged adaptive runs and low-rotor runs
    # match within <= 0.10 kcal/mol.
    tolerance = 0.10 if (adaptive or expected_n_rot < 6) else 0.50
    assert abs(gpu_e - cpu_e) <= tolerance, (n_heavy, adaptive, cpu_e, gpu_e)


@GPU_SKIP
def test_real_gpu_store_top_pose_coords_and_r4_streaming_e2e(tmp_path):
    from betelgeuze_engine_v2.docking import vs_batch_streamer as streamer
    from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import (
        DEFAULT_R4_MODEL_PATH,
    )

    case = _make_case(3)
    pocket = case["pocket"]
    stream_cases = [
        {
            "case_id": "sync_low_0",
            "scorer_v2_session": case["scorer_v2_session"],
            "ref_coords": case["ref_coords"],
            "heavy_mask": case["heavy_mask"],
            "bonds": case["bonds"],
            "rotatable_bonds": case["rotatable_bonds"],
            "pocket": pocket,
        }
    ]
    out = streamer.stream_vs_batch(
        stream_cases,
        checkpoint_path=tmp_path / "gpu_r4.jsonl",
        output_jsonl=tmp_path / "gpu_r4.out.jsonl",
        batch_size=1,
        exhaustiveness=2,
        mc_steps=1,
        n_polish=1,
        master_seed=7,
        thread_count=1,
        grid_spacing=0.5,
        grid_margin=2.0,
        grid_precision="f32",
        resume=False,
        pocket=pocket,
        store_top_pose_coords=True,
        rescorer_r4_weights_path=str(DEFAULT_R4_MODEL_PATH),
        vram_probe_hook=lambda: 1.0,
    )
    assert out["completed"] is True
    assert out["n_completed"] == 1
    assert out["header"]["store_top_pose_coords"] is True
    assert out["rescorer_r4"]["enabled"] is True
    result = out["results"][0]
    assert result["status"] == "ok"
    top = result["top_k"][0]
    assert "coordinates" in top
    coords = np.asarray(top["coordinates"], dtype=np.float64)
    assert coords.shape[1] == 3 and np.isfinite(coords).all()
    assert "rescorer_r4" in top
    assert set(top["rescorer_r4"]) == {
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
    }
    for key in ("pose_score", "predicted_pKd", "vs_rank_score"):
        assert math.isfinite(float(top["rescorer_r4"][key]))
    assert out["claim_safe"] is False
