"""Step 9 Wave B W3 real-device parity tests (skip cleanly without gfx1030 provider).

Requires BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY pointing to a built real HIP ILS
provider library and a visible qualified gfx1030 GPU; otherwise all tests in
this module are skipped.  Never imports torch.
"""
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

from betelgeuze_engine_v2.docking import hip_ils_provider as provider

PARITY_SCRIPT = ROOT / "benchmarks" / "docking_search_v2" / "wave9_waveB_gpu_ils_parity.py"
_AVAILABLE = provider.is_available()
pytestmark = pytest.mark.skipif(
    not _AVAILABLE,
    reason="hip_ils gfx1030 provider unavailable (fail-closed; no CPU fallback)",
)


def _load_parity_module():
    spec = importlib.util.spec_from_file_location("wave9_waveB_parity_test_helper", PARITY_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_synthetic_rec_flags_bit3_bit4_grid_parity():
    parity = _load_parity_module()
    result = parity._synthetic_rec_flags_parity(provider)
    assert result["rec_flags_roundtrip_exact"] is True
    assert result["bit3_metal_count"] == 1
    assert result["bit4_binding_water_count"] == 1
    assert result["n_sample_points"] >= 100
    assert result["max_abs_delta_e"] <= 1.0e-4


def test_real_1a30_grid_smooth_parity():
    parity = _load_parity_module()
    case = parity._case_1a30()
    result = parity._grid_smooth_parity(provider, case, sample_count=120)
    assert result["n_sample_points"] >= 80
    assert result["max_abs_delta_e"] <= 1.0e-4


def test_fixed_pose_energy_gradient_parity_and_determinism():
    parity = _load_parity_module()
    case = parity._case_1a30()
    result = parity._fixed_pose_parity(provider, case)
    assert result["gate_le_1e_3_same_state"] is True
    assert result["max_abs_delta_e_same_state"] <= 1.0e-3
    assert result["max_abs_delta_e_at_gpu_fk_coords"] <= 1.0e-3
    assert result["max_fk_coord_diff"] <= 1.0e-5
    assert all(r["deterministic_repeat"] for r in result["states"])
    assert all(r["fd_abs_diff"] <= 0.05 for r in result["states"])


def test_batch_vs_single_wrapper_and_search_determinism():
    parity = _load_parity_module()
    case = parity._case_1a30()
    result = parity._abi_determinism_and_wrapper(provider, case)
    assert result["batch_vs_single_wrapper_bit_identical"] is True
    assert result["repeat_deterministic_bit_identical"] is True
    assert result["num_basins"] >= 1
    assert result["total_workgroups"] == 2


def test_probe_zero_torch_subprocess():
    env = dict(os.environ)
    code = (
        "from betelgeuze_engine_v2.docking import hip_ils_provider as p;"
        "import sys; s=p.probe(); assert s['available'] is True;"
        "assert 'torch' not in sys.modules; print('OK')"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env,
                         capture_output=True, text=True, timeout=60, check=True)
    assert out.stdout.strip() == "OK"
