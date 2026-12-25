"""Step 9 Wave B W3 HIP ILS provider fail-closed / ABI / invariants tests.

CPU-only and zero-torch safe: these tests never require a ROCm device.
Parity/device tests live in test_step9_waveB_w3_parity.py and skip cleanly
when the explicit provider library/device is unavailable.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import hip_ils_provider as provider

HEADER = ROOT / "native" / "src" / "hip" / "hip_ils_provider.h"
STUB_SRC = ROOT / "native" / "src" / "hip" / "hip_ils_provider_stub.cpp"
ENV_VAR = provider.LIBRARY_ENV_VAR


def _write_shared_stub(tmp_path: Path) -> Path:
    gxx = shutil.which("g++") or shutil.which("c++")
    if gxx is None:
        pytest.skip("no C++ compiler available to build fail-closed stub shared library")
    out = tmp_path / "libbetelgeuze_hip_ils_provider_stub.so"
    cmd = [
        gxx, "-std=c++17", "-O2", "-fPIC", "-shared", "-ffp-contract=off",
        "-fno-fast-math", f"-I{HEADER.parent}", str(STUB_SRC), "-o", str(out),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return out


def test_provider_module_imports_without_torch():
    # Verify in a clean interpreter too: pytest sessions may already have
    # imported torch through optional test modules/plugins.
    probe = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import sys; import betelgeuze_engine_v2.docking.hip_ils_provider; "
            "assert 'torch' not in sys.modules",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert probe.returncode == 0, probe.stderr
    src = (ROOT / "betelgeuze_engine_v2" / "docking" / "hip_ils_provider.py").read_text(encoding="utf-8")
    assert "import torch" not in src
    assert "from torch" not in src
    assert provider.CLAIM_FLAGS == {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }


def test_abi_constants_and_struct_layout_match_header():
    assert provider.ABI_VERSION == 3
    assert provider.MAX_BATCH_WORKGROUPS == 4096
    assert provider.MAX_WALKERS_PER_LIGAND == 256
    assert provider.MAX_LOCAL_ARCHIVE == 20
    assert provider.QUALIFIED_GPU_ARCH == "gfx1030"
    assert provider.QUALIFIED_ROCM_RELEASE == "6.0.2"
    assert provider.BACKEND == "hip_ils"
    header_text = HEADER.read_text(encoding="utf-8")
    for macro, value in (
        ("BG_HIP_ABI_VERSION", "3u"),
        ("BG_HIP_GRID_MAX_DIMS", "512u"),
        ("BG_HIP_ILS_MAX_WALKERS", "256u"),
        ("BG_HIP_ILS_MAX_WALKERS_PER_LIGAND", "256u"),
        ("BG_HIP_ILS_MAX_BATCH_WORKGROUPS", "4096u"),
        ("BG_HIP_ILS_MAX_LOCAL_ARCHIVE", "20u"),
        ("BG_HIP_REC_FLAG_HYDROPHOBIC", "0x01u"),
        ("BG_HIP_REC_FLAG_DONOR", "0x02u"),
        ("BG_HIP_REC_FLAG_ACCEPTOR", "0x04u"),
        ("BG_HIP_REC_FLAG_METAL", "0x08u"),
        ("BG_HIP_REC_FLAG_BINDING_WATER", "0x10u"),
    ):
        assert f"#define {macro} {value}" in header_text
    # ctypes structs must have positive, stable sizes and ABI v3 fields first
    for cls in (provider._GridParams, provider._LigandSoa, provider._BatchParams, provider._BatchResult):
        obj = cls()
        assert ctypes.sizeof(cls) > 16
        assert obj.struct_size == 0  # unset until marshalled
    assert provider._GridParams().abi_version == 0
    # Expected x86-64 C layout sizes in the native header (guards accidental field changes)
    assert ctypes.sizeof(provider._GridParams) == 200
    assert ctypes.sizeof(provider._LigandSoa) == 248


def test_probe_fail_closed_when_env_unset(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    status = provider.probe()
    assert status["available"] is False
    assert status["fail_closed"] is True
    assert status["backend_status"] == "fail_closed_stub"
    assert status["error_code"] == "hip_ils_provider_library_unset"
    assert status["fallback_to_cpu"] is False
    assert status["max_batch_workgroups"] == 4096
    assert status["max_walkers_per_ligand"] == 256
    assert status["claim_safe"] is False
    assert status["calibrated"] is False
    assert status["scientifically_validated"] is False
    assert provider.is_available() is False
    with pytest.raises(provider.HipIlsUnavailableError):
        provider.run_hip_ils_docking(None, None, None, None, None)
    with pytest.raises(provider.HipIlsUnavailableError):
        provider.run_hip_ils_docking_batch([])


def test_probe_fail_closed_when_library_path_missing(monkeypatch, tmp_path):
    missing = tmp_path / "does-not-exist.so"
    monkeypatch.setenv(ENV_VAR, str(missing))
    status = provider.probe()
    assert status["available"] is False
    assert status["fail_closed"] is True
    assert status["backend_status"] == "fail_closed_stub"
    assert status["error_code"] == "hip_ils_provider_library_missing"
    assert status["library_path"] == str(missing)
    assert status["fallback_to_cpu"] is False


def test_probe_fail_closed_when_library_invalid(monkeypatch, tmp_path):
    bad = tmp_path / "libbad.so"
    bad.write_bytes(b"not an ELF shared library")
    monkeypatch.setenv(ENV_VAR, str(bad))
    status = provider.probe()
    assert status["available"] is False
    assert status["fail_closed"] is True
    assert status["error_code"] == "hip_ils_provider_library_invalid"


def test_stub_library_fail_closed(monkeypatch, tmp_path):
    stub = _write_shared_stub(tmp_path)
    # the freshly compiled stub produced by test source is deterministic enough for local load
    monkeypatch.setenv(ENV_VAR, str(stub))
    status = provider.probe()
    assert status["available"] is False
    assert status["fail_closed"] is True
    assert status["backend_status"] == "fail_closed_stub"
    assert status["error_code"] == "hip_ils_provider_unavailable"
    assert "fail-closed stub" in (status["error"] or "")
    assert status["fallback_to_cpu"] is False
    assert status["library_sha256"] == hashlib.sha256(stub.read_bytes()).hexdigest()
    with pytest.raises(provider.HipIlsUnavailableError):
        provider.run_hip_ils_docking(None, None, None, None, None)
    with pytest.raises(provider.HipIlsUnavailableError):
        provider.run_hip_ils_docking_batch([{"scorer_v2_session": None}])


def test_run_requires_scorer_v2_session(monkeypatch):
    # availability is checked first; if a real available library is configured, the
    # missing-session contract must raise a clear ValueError without dispatch.
    if not provider.is_available():
        pytest.skip("hip_ils provider unavailable on this host")
    with pytest.raises(ValueError, match="scorer_v2_session is required"):
        provider.run_hip_ils_docking(None, np.zeros((1, 3)), [True], [], [], scorer_v2_session=None)


def test_rec_flags_bit_layout_metadata():
    # synthetic typing-like object with one metal (bit3) and one generic atom
    typing = SimpleNamespace(
        rec_heavy_indices=(0, 1),
        rec_heavy_hyd=(True, False),
        rec_heavy_donor=(False, True),
        rec_heavy_acceptor=(False, True),
        rec_heavy_metal=(False, True),
    )
    flags = provider._ligand_flags(typing)
    assert flags.dtype == np.uint8
    assert int(flags[0]) == 0x01
    assert int(flags[1]) == 0x02 | 0x04 | 0x08
    # bit4 binding-water is reserved metadata and zero from default-off typing
    assert (int(flags[0]) & 0x10) == 0 and (int(flags[1]) & 0x10) == 0
    # public grid metadata roundtrip uses the same bitmap even without GPU device
    # (native stub/unavailable path is tested above; the constant mapping is asserted here)
    assert provider._GridParams._fields_[5][0] == "rec_flags"


def test_speedup_arithmetic_invariants():
    import importlib.util
    path = ROOT / "benchmarks" / "docking_search_v2" / "wave9_waveB_gpu_ils_benchmark.py"
    spec = importlib.util.spec_from_file_location("wave9_waveB_speed_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # Formula is always cpu / gpu and never inverted
    assert mod._speedup(100.0, 25.0) == pytest.approx(4.0)
    assert mod._speedup(25.0, 100.0) == pytest.approx(0.25)
    assert mod._speedup(0.0, 10.0) == 0.0
    assert mod._breakeven(100.0, 10.0, 2.0) == pytest.approx(12.5)
    assert mod._breakeven(100.0, 2.0, 2.0) is None
    assert mod._breakeven(100.0, 1.0, 2.0) is None
    # Workload settings are explicit and conservative budgets
    assert mod.FLAGSHIP["exhaustiveness"] == 16 and mod.FLAGSHIP["n_polish"] == 32
    assert mod.HIGH_E64["exhaustiveness"] == 64
    assert mod.FAST_E4_P8["exhaustiveness"] == 4 and mod.FAST_E4_P8["n_polish"] == 8
    assert len(mod.COHORT_10) == 10
    assert {"1gpk", "1h23", "3ag9"}.issubset(set(mod.COHORT_10))
    assert mod.VRAM_LIMIT_BYTES == int(12.8 * 1024 ** 3)


def test_hip_ils_rejects_unsupported_metal_and_water_physics_fail_closed(tmp_path):
    """Adversarial regression guard: hip_ils must fail closed (never silently
    ignore) when metal_coordination=True or keep_binding_waters=True is requested.
    """
    from fastapi.testclient import TestClient

    from api.commercial_app import create_app
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_engine_v2.docking import hip_ils_provider as mod

    info = mod.probe()
    assert info["metal_coordination_supported"] is False
    assert info["keep_binding_waters_supported"] is False

    # 1. Provider prepare_hip_ils_batch rejects metal_coordination=True / keep_binding_waters=True
    for flag_name in ("metal_coordination", "keep_binding_waters"):
        with pytest.raises(ValueError, match="hip_ils_unsupported_physics"):
            mod.prepare_hip_ils_batch(
                [{"scorer_v2_session": object()}],
                **{flag_name: True},
            )

    # 2. Pipeline run_docking_pipeline fails closed with hip_ils_unsupported_physics
    fixture_dir = ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
    receptor = fixture_dir / "asg_heavy.pdb"
    ligand = fixture_dir / "ethanol_explicit.sdf"
    pocket = {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}
    for flag_name in ("metal_coordination", "keep_binding_waters"):
        res = dp.run_docking_pipeline(
            receptor,
            ligand,
            tmp_path / f"pipe-{flag_name}",
            pocket=pocket,
            scorer_version="v2",
            search_engine="ils",
            search_backend="hip_ils",
            top_k=1,
            refine=False,
            max_conformers=1,
            **{flag_name: True},
        )
        assert res["status"] == "failed"
        assert res["error_code"] == "hip_ils_unsupported_physics"
        assert flag_name in str(res["error"])

    # 3. Commercial API rejects with HTTP 400 hip_ils_unsupported_physics
    with TestClient(create_app(work_dir=tmp_path / "api")) as client:
        for flag_name in ("metal_coordination", "keep_binding_waters"):
            resp = client.post(
                "/api/v1/docking/jobs",
                json={
                    "receptor": {
                        "filename": "asg_heavy.pdb",
                        "content": receptor.read_text(encoding="utf-8"),
                    },
                    "ligand_smiles": "CCO",
                    "search_backend": "hip_ils",
                    flag_name: True,
                },
            )
            assert resp.status_code == 400, resp.text
            assert "hip_ils_unsupported_physics" in resp.text
            assert flag_name in resp.text
