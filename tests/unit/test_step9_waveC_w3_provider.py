"""Step 9 Wave C W3: provider contract, Rust batch polish API, ABI, speedup invariants.

CPU-only and zero-torch safe; device parity lives in test_step9_waveC_w3_parity.py.
"""
from __future__ import annotations

import ctypes
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import hip_ils_provider as provider  # noqa: E402

HEADER = ROOT / "native" / "src" / "hip" / "hip_ils_provider.h"
RUST_SRC = ROOT / "rust_engine_v2" / "src" / "ils_search.rs"
BENCH = ROOT / "benchmarks" / "docking_search_v2" / "wave9_waveC_gpu_ils_benchmark.py"


def test_zero_torch_import_and_claim_flags():
    probe = subprocess.run(
        [sys.executable, "-B", "-c",
         "import sys; import betelgeuze_engine_v2.docking.hip_ils_provider; "
         "assert 'torch' not in sys.modules"],
        cwd=str(ROOT), capture_output=True, text=True, check=False, timeout=60,
    )
    assert probe.returncode == 0, probe.stderr
    assert provider.CLAIM_FLAGS == {
        "claim_safe": False, "calibrated": False,
        "scientifically_validated": False, "scientific_validity_green": False,
        "product_qualified": False,
    }


def test_probe_declares_flex_residues_unsupported(monkeypatch):
    monkeypatch.delenv(provider.LIBRARY_ENV_VAR, raising=False)
    status = provider.probe()
    assert status["available"] is False and status["fail_closed"] is True
    assert status["flex_residues_supported"] is False
    assert status["metal_coordination_supported"] is False
    assert status["keep_binding_waters_supported"] is False
    assert status["fallback_to_cpu"] is False
    assert status["max_batch_workgroups"] == 4096


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"metal_coordination": True}, "metal_coordination"),
        ({"keep_binding_waters": True}, "keep_binding_waters"),
        ({"flex_residues": [{"residue": "A:ALA10", "chi": 1}]}, "flex_residues"),
        ({"metal_coordination": True, "flex_residues": []}, "metal_coordination"),
        ({"keep_binding_waters": True, "flex_residues": {}}, "keep_binding_waters"),
    ],
)
def test_physics_combos_fail_closed(kwargs, expected):
    with pytest.raises(ValueError, match="hip_ils_unsupported_physics") as exc:
        provider.prepare_hip_ils_batch([{}], **kwargs)
    assert expected in str(exc.value)


def test_flex_residues_none_is_accepted_and_signatures_stable():
    import inspect
    for fn in (provider.run_hip_ils_docking, provider.run_hip_ils_docking_batch):
        sig = inspect.signature(fn)
        assert "flex_residues" in sig.parameters
        assert sig.parameters["flex_residues"].default is None
    # flex_residues=None must not raise the physics guard; validation proceeds to session check
    with pytest.raises(ValueError, match="scorer_v2_session is required"):
        provider.prepare_hip_ils_batch([{"scorer_v2_session": None}], flex_residues=None)
    for name in (
        "run_hip_ils_docking", "run_hip_ils_docking_batch",
        "prepare_hip_ils_batch", "execute_prepared_hip_ils",
        "build_hip_grid_session_raw", "HipReceptorGridSession",
    ):
        assert hasattr(provider, name)


def test_abi_v3_and_schedule_diagnostics_contract():
    assert provider.ABI_VERSION == 3
    assert provider.MAX_BATCH_WORKGROUPS == 4096
    header = HEADER.read_text(encoding="utf-8")
    assert "#define BG_HIP_ABI_VERSION 3u" in header
    assert "bg_hip_ils_get_last_schedule_stats" in header
    assert "bg_hip_ils_query_kernel_occupancy" in header
    for cls in (provider._GridParams, provider._LigandSoa, provider._BatchParams, provider._BatchResult):
        assert ctypes.sizeof(cls) > 16
    assert ctypes.sizeof(provider._GridParams) == 200
    assert ctypes.sizeof(provider._LigandSoa) == 248


def test_rust_polish_batch_api_and_unit_test_present():
    src = RUST_SRC.read_text(encoding="utf-8")
    assert "fn polish_basins_batch_parallel" in src
    assert "contexts_and_basins" in src
    assert "py.allow_threads" in src
    assert "get_or_create_thread_pool(thread_count)" in src
    assert "select_polish_candidate_indices" in src
    assert "parallel_polish_core_is_bit_deterministic" in src
    assert "polish_selection_is_deterministic_with_tie_break" in src
    provider_src = (ROOT / "betelgeuze_engine_v2" / "docking" / "hip_ils_provider.py").read_text(encoding="utf-8")
    assert "polish_basins_batch_parallel" in provider_src
    assert "single native PyO3 call" in provider_src.lower() or "Single native PyO3 call" in provider_src


def test_provider_batch_polish_wrapper_is_single_native_call():
    src = (ROOT / "betelgeuze_engine_v2" / "docking" / "hip_ils_provider.py").read_text(encoding="utf-8")
    body = src[src.index("def _polish_selected_basins("): src.index("def _pose_public_dict(")]
    assert "polish_fn(" in body
    assert "payload" in body and "pb.native_tree" in body
    assert "_polish_one_basin(" not in body
    assert "thread_count=int(pb.thread_count)" in body


def test_speedup_arithmetic_invariants_wave_c():
    spec = importlib.util.spec_from_file_location("wave9_waveC_speed_mod", BENCH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod._speedup(100.0, 25.0) == pytest.approx(4.0)
    assert mod._speedup(25.0, 100.0) == pytest.approx(0.25)
    assert mod._speedup(0.0, 10.0) == 0.0
    assert mod._breakeven(100.0, 10.0, 2.0) == pytest.approx(12.5)
    assert mod._breakeven(100.0, 2.0, 2.0) is None
    assert mod.FLAGSHIP["exhaustiveness"] == 16 and mod.FLAGSHIP["n_polish"] == 32
    assert mod.FAST_E4_P8["exhaustiveness"] == 4 and mod.FAST_E4_P8["n_polish"] == 8
    assert mod.HIGH_E64["exhaustiveness"] == 64
    assert mod.VRAM_LIMIT_BYTES == int(12.8 * 1024 ** 3)
    assert len(mod.COHORT_10) == 10
