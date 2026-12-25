"""Step 9 Wave C W3 real-device parity tests (skip cleanly without gfx1030 provider)."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import hip_ils_provider as provider  # noqa: E402

PARITY_SCRIPT = ROOT / "benchmarks" / "docking_search_v2" / "wave9_waveC_gpu_ils_parity.py"
_AVAILABLE = provider.is_available()
pytestmark = pytest.mark.skipif(
    not _AVAILABLE, reason="hip_ils gfx1030 provider unavailable (fail-closed; no CPU fallback)"
)


def _load_parity_module():
    spec = importlib.util.spec_from_file_location("wave9_waveC_parity_test_helper", PARITY_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_wave_c_grid_fixed_pose_and_wrapper_parity():
    parity = _load_parity_module()
    case = parity._case_1a30()
    grid = parity._grid_smooth_parity(provider, case, sample_count=120)
    assert grid["max_abs_delta_e"] <= 1.0e-4
    synthetic = parity._synthetic_rec_flags_parity(provider)
    assert synthetic["rec_flags_roundtrip_exact"] is True
    assert synthetic["bit3_metal_count"] == 1 and synthetic["bit4_binding_water_count"] == 1
    assert synthetic["max_abs_delta_e"] <= 1.0e-4
    fixed = parity._fixed_pose_parity(provider, case)
    assert fixed["max_abs_delta_e_same_state"] <= 1.0e-3
    assert fixed["max_abs_delta_e_at_gpu_fk_coords"] <= 1.0e-3
    assert fixed["max_fk_coord_diff"] <= 1.0e-5
    assert all(r["deterministic_repeat"] for r in fixed["states"])
    abi = parity._abi_determinism_and_wrapper(provider, case)
    assert abi["batch_vs_single_wrapper_bit_identical"] is True
    assert abi["repeat_deterministic_bit_identical"] is True


def test_wave_c_packed_search_and_parallel_polish_determinism():
    parity = _load_parity_module()
    case = parity._case_1a30()
    res = parity._wave_c_packed_and_polish_determinism(provider, case)
    assert res["packed_search_repeat_bit_identical"] is True
    assert res["parallel_polish_repeat_bit_identical"] is True
    assert res["polish_pose_count"] >= 1
    assert res["total_workgroups"] >= 4
    assert res["pack_factor"] == 1  # follow-up: slow packed sub-warp path disabled; 1-walker/WG floor


def test_wave_c_probe_zero_torch_subprocess():
    env = dict(os.environ)
    code = (
        "from betelgeuze_engine_v2.docking import hip_ils_provider as p;"
        "import sys; s=p.probe(); assert s['available'] is True;"
        "assert s['flex_residues_supported'] is False;"
        "assert 'torch' not in sys.modules; print('OK')"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env,
                         capture_output=True, text=True, timeout=60, check=True)
    assert out.stdout.strip() == "OK"
