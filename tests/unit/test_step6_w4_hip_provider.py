"""Step 6 Wave 4 tests: fail-closed HIP ScorerV2 + 3D Affinity Grid provider."""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap

import pytest

from betelgeuze_engine_v2.docking import hip_affinity_provider as hip_provider

ROOT = Path(__file__).resolve().parents[2]
STUB_SOURCE = ROOT / "native" / "src" / "hip" / "scorer_v2_affinity_stub.cpp"
HIP_SOURCE = ROOT / "native" / "src" / "hip" / "docking_scorer_v2_affinity.hip"
PROVIDER_HEADER = ROOT / "native" / "src" / "hip" / "provider.h"
PROVIDER_HIP = ROOT / "native" / "src" / "hip" / "provider.hip"
BACKEND_HIP = ROOT / "native" / "src" / "hip" / "backend.hip"
CMAKE_LISTS = ROOT / "native" / "CMakeLists.txt"
README = ROOT / "native" / "src" / "hip" / "README.md"

REQUIRED_STATUS_KEYS = {
    "schema_id",
    "available",
    "hip_safe_available",
    "hip_fast_available",
    "backend_status",
    "fail_closed",
    "fallback_to_cpu",
    "error_code",
    "reason",
    "required_build_option",
    "device_ordinal",
    "scorer",
    "affinity_grid",
    "batch",
    "hip_safe_parity_basis",
    "hip_fast_dispatch",
    "claim_safe",
    "calibrated",
    "scientifically_validated",
}


def _clear_library_env(monkeypatch) -> None:
    for variable in (
        "BETELGEUZE_NATIVE_ENGINE_LIBRARY",
        "BETELGEUZE_HIP_PROVIDER_LIBRARY",
        "BG_HIP_PROVIDER_LIBRARY",
        "BETELGEUZE_ENGINE_NATIVE_LIBRARY",
    ):
        monkeypatch.delenv(variable, raising=False)


def test_hip_provider_exports_constants_exception_and_aliases():
    assert isinstance(hip_provider.HIP_AFFINITY_PROVIDER_SCHEMA_ID, str)
    assert hip_provider.HIP_AFFINITY_PROVIDER_SCHEMA_ID
    assert hip_provider.HIP_BACKENDS == ("hip_safe", "hip_fast")
    assert hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE == "hip_backend_unavailable"
    assert issubclass(hip_provider.HipBackendUnavailableError, RuntimeError)
    assert hip_provider.HipAffinityBatchProvider is hip_provider.HipScorerV2AffinityGridBatchProvider
    assert hip_provider.probe_hip_provider is hip_provider.hip_provider_status
    error = hip_provider.HipBackendUnavailableError(
        backend="hip_safe",
        device_ordinal=0,
        status=hip_provider.hip_provider_status(0),
    )
    assert error.code == hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE
    assert error.fail_closed_code == hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE
    assert error.backend == "hip_safe"
    assert error.fallback_to_cpu is False
    assert "hip_backend_unavailable" in str(error)
    assert "hip_safe" in str(error)
    assert "fail_closed_stub" in str(error)


def test_hip_provider_status_cpu_only_is_fail_closed_and_json_safe(monkeypatch):
    _clear_library_env(monkeypatch)
    monkeypatch.setattr(hip_provider, "_candidate_native_libraries", lambda: [])
    status = hip_provider.hip_provider_status()
    assert REQUIRED_STATUS_KEYS <= set(status)
    assert status["schema_id"] == hip_provider.HIP_AFFINITY_PROVIDER_SCHEMA_ID
    assert status["available"] is False
    assert status["hip_safe_available"] is False
    assert status["hip_fast_available"] is False
    assert status["backend_status"] == "fail_closed_stub"
    assert status["fail_closed"] is True
    assert status["fallback_to_cpu"] is False
    assert status["error_code"] == hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE
    assert isinstance(status["reason"], str) and status["reason"]
    assert hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE in status["reason"]
    assert "BG_ENABLE_HIP=ON" in status["reason"]
    assert status["required_build_option"] == "BG_ENABLE_HIP=ON"
    assert status["device_ordinal"] == 0
    assert status["scorer"] == "scorer_v2"
    assert status["affinity_grid"] == "3d_affinity_grid"
    assert status["batch"] is True
    assert status["hip_safe_parity_basis"] == "binary64"
    assert status["hip_fast_dispatch"] == "multi_ligand_batch"
    assert status["claim_safe"] is False
    assert status["calibrated"] is False
    assert status["scientifically_validated"] is False
    assert json.loads(json.dumps(status)) == status
    assert hip_provider.hip_provider_status(2)["device_ordinal"] == 2
    assert hip_provider.hip_provider_status(2)["available"] is False
    assert hip_provider.hip_batch_available() is False
    assert hip_provider.hip_batch_available(2) is False
    assert hip_provider.probe_hip_provider() == status

    with pytest.raises(TypeError):
        hip_provider.hip_provider_status(True)
    with pytest.raises(TypeError):
        hip_provider.hip_provider_status("0")
    with pytest.raises(ValueError):
        hip_provider.hip_provider_status(-1)


def test_hip_provider_both_backends_fail_closed_without_fallback(monkeypatch):
    _clear_library_env(monkeypatch)
    monkeypatch.setattr(hip_provider, "_candidate_native_libraries", lambda: [])
    payload = {
        "receptor": {
            "positions": [[0.0, 0.0, 0.0], [3.0, 0.0, 0.0]],
            "radius": [1.9, 1.9],
            "vdw": [1.7, 1.7],
            "charge": [0.0, 0.0],
            "hydrophobic": [True, False],
            "donor": [False, True],
            "acceptor": [True, False],
            "metal": [False, False],
        },
        "ligands": [
            {
                "positions": [[4.0, 0.0, 0.0], [5.0, 0.0, 0.0]],
                "radius": [1.9, 1.9],
                "vdw": [1.7, 1.7],
                "charge": [0.0, 0.0],
                "hydrophobic": [True, False],
                "donor": [False, True],
                "acceptor": [True, False],
                "internal_pairs": [[0, 1]],
            }
        ],
        "box": {"center": [0.0, 0.0, 0.0], "half": [20.0, 20.0, 20.0]},
    }
    snapshot = copy.deepcopy(payload)
    for backend in hip_provider.HIP_BACKENDS:
        provider = hip_provider.HipScorerV2AffinityGridBatchProvider(
            backend=backend, device_ordinal=0
        )
        assert provider.backend == backend
        assert provider.device_ordinal == 0
        status = provider.status()
        assert REQUIRED_STATUS_KEYS <= set(status)
        assert status["available"] is False
        assert status["backend_available"] is False
        assert status["requested_backend"] == backend
        assert status["backend_status"] == "fail_closed_stub"
        assert status["fail_closed"] is True
        assert status["fallback_to_cpu"] is False
        assert status["error_code"] == hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE
        assert status["claim_safe"] is False
        assert status["calibrated"] is False
        assert status["scientifically_validated"] is False
        assert json.loads(json.dumps(status)) == status
        with pytest.raises(hip_provider.HipBackendUnavailableError) as excinfo:
            provider.score_batch(payload)
        error = excinfo.value
        assert error.code == hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE
        assert error.backend == backend
        assert error.fallback_to_cpu is False
        assert error.backend_status == "fail_closed_stub"
        assert isinstance(error.status, dict)
        assert error.status["claim_safe"] is False
        assert "hip_backend_unavailable" in str(error)
        assert backend in str(error)
        assert "fail_closed_stub" in str(error)
        assert payload == snapshot, "score_batch mutated its input before failing closed"
        assert hip_provider.hip_batch_available(0) is False

    with pytest.raises(ValueError):
        hip_provider.HipScorerV2AffinityGridBatchProvider(backend="hip_unknown")
    with pytest.raises(ValueError):
        hip_provider.HipScorerV2AffinityGridBatchProvider(backend=None)
    with pytest.raises(TypeError):
        hip_provider.HipScorerV2AffinityGridBatchProvider(device_ordinal=True)
    with pytest.raises(ValueError):
        hip_provider.HipScorerV2AffinityGridBatchProvider(device_ordinal=-1)


def test_api_hip_batch_feature_declares_grid_scoring_only_scope():
    from api import commercial_app

    feature = commercial_app._hip_batch_feature()
    assert feature["scope"] == "grid_scoring_only"
    assert feature["accelerates_docking_search"] is False
    assert feature["accelerates_ils_search"] is False
    assert feature["accelerates_conformer_generation"] is False
    assert feature["claim_safe"] is False
    assert feature["calibrated"] is False
    assert feature["scientifically_validated"] is False
    detail = feature["detail"].lower()
    assert "scorerv2 3d affinity-grid" in detail
    assert "grid-scoring-only" in detail
    assert "does not accelerate docking search" in detail
    assert "ils search" in detail
    assert "conformer generation" in detail
    if not feature["available"]:
        assert "fail-closed" in detail
        assert "no cpu fallback" in detail


def test_hip_provider_import_and_calls_without_torch():
    probe = textwrap.dedent(
        """
        import json, sys
        sys.modules["torch"] = None
        from betelgeuze_engine_v2.docking import hip_affinity_provider as h
        assert sys.modules.get("torch") is None
        status = h.hip_provider_status()
        assert status["available"] is False
        assert status["backend_status"] == "fail_closed_stub"
        assert h.hip_batch_available() is False
        provider = h.HipScorerV2AffinityGridBatchProvider("hip_fast")
        assert provider.status()["available"] is False
        try:
            provider.score_batch({"receptor": {}, "ligands": []})
        except h.HipBackendUnavailableError as error:
            assert error.code == h.HIP_PROVIDER_FAIL_CLOSED_CODE
        else:
            raise AssertionError("score_batch did not fail closed")
        assert sys.modules.get("torch") is None, "torch was imported"
        print(json.dumps({"torch_absent": True, "status": status["backend_status"]}))
        """
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert completed.returncode == 0, f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    output = json.loads(completed.stdout.strip().splitlines()[-1])
    assert output == {"torch_absent": True, "status": "fail_closed_stub"}


def test_native_provider_and_cmake_contracts_present():
    header = PROVIDER_HEADER.read_text(encoding="utf-8")
    for token in (
        "BG_HIP_SCORER_V2_AFFINITY_GRID_PROVIDER_ABI_VERSION",
        "bg_hip_scorer_v2_affinity_grid_context_v1",
        "bg_hip_scorer_v2_affinity_grid_ligand_query_v1",
        "bg_hip_scorer_v2_affinity_grid_batch_v1",
        "bg_hip_scorer_v2_affinity_grid_row_v1",
        "bg_hip_scorer_v2_affinity_grid_output_v1",
        "bg_hip_safe_scorer_v2_affinity_grid_provider_is_available_v1",
        "bg_hip_fast_scorer_v2_affinity_grid_provider_is_available_v1",
        "bg_hip_safe_scorer_v2_affinity_grid_create",
        "bg_hip_safe_scorer_v2_affinity_grid_destroy",
        "bg_hip_safe_scorer_v2_affinity_grid_score_batch",
        "bg_hip_fast_scorer_v2_affinity_grid_create",
        "bg_hip_fast_scorer_v2_affinity_grid_destroy",
        "bg_hip_fast_scorer_v2_affinity_grid_score_batch",
    ):
        assert token in header, token
    for removed_or_legacy in (
        "bg_hip_safe_provider_is_available_v1",
        "bg_hip_safe_docking_scorer_v1_create",
        "bg_hip_fast_docking_scorer_v1_create",
    ):
        assert removed_or_legacy in header

    stub = STUB_SOURCE.read_text(encoding="utf-8")
    for token in (
        "bg_hip_safe_scorer_v2_affinity_grid_provider_is_available_v1",
        "bg_hip_fast_scorer_v2_affinity_grid_provider_is_available_v1",
        "bg_hip_safe_scorer_v2_affinity_grid_create",
        "bg_hip_safe_scorer_v2_affinity_grid_destroy",
        "bg_hip_safe_scorer_v2_affinity_grid_score_batch",
        "bg_hip_fast_scorer_v2_affinity_grid_create",
        "bg_hip_fast_scorer_v2_affinity_grid_destroy",
        "bg_hip_fast_scorer_v2_affinity_grid_score_batch",
        "BG_STATUS_BACKEND_UNAVAILABLE",
        "hip_backend_unavailable",
        "CPU fallback is disabled",
    ):
        assert token in stub, token

    hip_source = HIP_SOURCE.read_text(encoding="utf-8")
    for token in (
        "__global__",
        "hipLaunchKernelGGL",
        "hipDeviceSynchronize",
        "hipMemcpy",
        "BG_SCORER_V2_AFFINITY_FAST_BATCH",
        "BG_SCORER_V2_AFFINITY_CREATE",
        "BG_SCORER_V2_AFFINITY_SCORE_BATCH",
        "affinity_v2_affinity_grid_kernel",
        "grid_interaction_energy",
    ):
        assert token in hip_source, token

    provider_hip = PROVIDER_HIP.read_text(encoding="utf-8")
    backend_hip = BACKEND_HIP.read_text(encoding="utf-8")
    assert '#include "docking_scorer_v2_affinity.hip"' in provider_hip
    assert '#include "docking_scorer_v2_affinity.hip"' in backend_hip
    assert 'BG_SCORER_V2_AFFINITY_LANE "hip_safe"' in provider_hip
    assert 'BG_SCORER_V2_AFFINITY_LANE "hip_fast"' in backend_hip
    assert "bg_hip_safe_scorer_v2_affinity_grid_create" in provider_hip
    assert "bg_hip_fast_scorer_v2_affinity_grid_create" in backend_hip

    cmake = CMAKE_LISTS.read_text(encoding="utf-8")
    assert 'if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/src/dynamics/post_relax.cpp")' in cmake
    assert "target_sources(betelgeuze_engine PRIVATE src/dynamics/post_relax.cpp)" in cmake
    assert "src/hip/scorer_v2_affinity_stub.cpp" in cmake
    assert "src/hip/docking_scorer_v2_affinity.hip" in cmake

    readme = README.read_text(encoding="utf-8")
    for token in (
        "ScorerV2 + 3D affinity-grid batch provider",
        "BG_HIP_SCORER_V2_AFFINITY_GRID_PROVIDER_ABI_VERSION",
        "hip_safe",
        "hip_fast",
        "binary64",
        "rust_cpu",
        "BG_ENABLE_HIP=ON",
        "fail-closed stub",
        "no CPU fallback",
        "claim_safe=False",
        "calibrated=False",
        "scientifically_validated=False",
    ):
        assert token in readme, token


def test_stub_compiles_and_fails_closed_in_cpp_harness(tmp_path):
    compiler = shutil.which("g++")
    if not compiler:
        pytest.skip("g++ is not available")
    syntax = subprocess.run(
        [
            compiler,
            "-std=c++17",
            "-fsyntax-only",
            "-Wall",
            "-Wextra",
            "-Wpedantic",
            "-Wconversion",
            "-Wsign-conversion",
            "-Werror",
            f"-I{ROOT / 'include'}",
            f"-I{ROOT / 'native' / 'src' / 'hip'}",
            str(STUB_SOURCE),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr

    harness = tmp_path / "stub_harness.cpp"
    harness.write_text(
        textwrap.dedent(
            r"""
            #include "provider.h"
            #include <cstdint>
            #include <cstdio>
            #include <cstring>

            int main() {
                char error[BG_HIP_SAFE_ERROR_CAPACITY] = {};
                uint8_t available = UINT8_C(1);
                int32_t probe = bg_hip_safe_scorer_v2_affinity_grid_provider_is_available_v1(
                    0, &available, error, sizeof(error));
                if (probe != BG_STATUS_BACKEND_UNAVAILABLE || available != UINT8_C(0)) return 1;
                if (std::strstr(error, "hip_backend_unavailable") == nullptr) return 2;
                if (std::strstr(error, "hip_safe") == nullptr) return 3;

                available = UINT8_C(1);
                error[0] = '\0';
                probe = bg_hip_fast_scorer_v2_affinity_grid_provider_is_available_v1(
                    0, &available, error, sizeof(error));
                if (probe != BG_STATUS_BACKEND_UNAVAILABLE || available != UINT8_C(0)) return 4;
                if (std::strstr(error, "hip_fast") == nullptr) return 5;

                bg_hip_scorer_v2_affinity_grid_context_v1 context{};
                context.struct_size = sizeof(context);
                context.abi_version = BG_HIP_SCORER_V2_AFFINITY_GRID_PROVIDER_ABI_VERSION;
                void *state = reinterpret_cast<void *>(static_cast<uintptr_t>(1));
                error[0] = '\0';
                int32_t create = bg_hip_safe_scorer_v2_affinity_grid_create(
                    0, &context, &state, error, sizeof(error));
                if (create != BG_STATUS_BACKEND_UNAVAILABLE || state != nullptr) return 6;
                create = bg_hip_fast_scorer_v2_affinity_grid_create(
                    0, &context, &state, error, sizeof(error));
                if (create != BG_STATUS_BACKEND_UNAVAILABLE || state != nullptr) return 7;

                bg_hip_scorer_v2_affinity_grid_batch_v1 batch{};
                batch.struct_size = sizeof(batch);
                batch.abi_version = BG_HIP_SCORER_V2_AFFINITY_GRID_PROVIDER_ABI_VERSION;
                bg_hip_scorer_v2_affinity_grid_output_v1 output{};
                output.struct_size = sizeof(output);
                output.abi_version = BG_HIP_SCORER_V2_AFFINITY_GRID_PROVIDER_ABI_VERSION;
                int32_t score = bg_hip_safe_scorer_v2_affinity_grid_score_batch(
                    &context, &batch, &output, error, sizeof(error));
                if (score != BG_STATUS_BACKEND_UNAVAILABLE) return 8;
                score = bg_hip_fast_scorer_v2_affinity_grid_score_batch(
                    &context, &batch, &output, error, sizeof(error));
                if (score != BG_STATUS_BACKEND_UNAVAILABLE) return 9;
                score = bg_hip_safe_scorer_v2_affinity_grid_score_batch(
                    nullptr, &batch, &output, error, sizeof(error));
                if (score != BG_STATUS_INVALID_ARGUMENT) return 10;
                probe = bg_hip_safe_scorer_v2_affinity_grid_provider_is_available_v1(
                    -1, &available, error, sizeof(error));
                if (probe != BG_STATUS_INVALID_ARGUMENT) return 11;
                probe = bg_hip_safe_scorer_v2_affinity_grid_provider_is_available_v1(
                    0, nullptr, error, sizeof(error));
                if (probe != BG_STATUS_INVALID_ARGUMENT) return 12;
                bg_hip_safe_scorer_v2_affinity_grid_destroy(nullptr);
                bg_hip_safe_scorer_v2_affinity_grid_destroy(&context);
                bg_hip_fast_scorer_v2_affinity_grid_destroy(nullptr);
                std::printf("stub-ok\n");
                return 0;
            }
            """
        ),
        encoding="utf-8",
    )
    executable = tmp_path / "stub_harness"
    built = subprocess.run(
        [
            compiler,
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-Wpedantic",
            "-Wconversion",
            "-Wsign-conversion",
            "-Werror",
            f"-I{ROOT / 'include'}",
            f"-I{ROOT / 'native' / 'src' / 'hip'}",
            str(STUB_SOURCE),
            str(harness),
            "-o",
            str(executable),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False)
    assert run.returncode == 0, f"stdout={run.stdout} stderr={run.stderr}"
    assert "stub-ok" in run.stdout


def test_python_probe_detects_native_stub_fail_closed(tmp_path, monkeypatch):
    compiler = shutil.which("g++")
    if not compiler:
        pytest.skip("g++ is not available")
    library_path = tmp_path / "libbetelgeuze_hip_stub.so"
    built = subprocess.run(
        [
            compiler,
            "-std=c++17",
            "-shared",
            "-fPIC",
            f"-I{ROOT / 'include'}",
            f"-I{ROOT / 'native' / 'src' / 'hip'}",
            str(STUB_SOURCE),
            "-o",
            str(library_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    _clear_library_env(monkeypatch)
    monkeypatch.setenv("BETELGEUZE_NATIVE_ENGINE_LIBRARY", str(library_path))
    status = hip_provider.hip_provider_status(0)
    assert status["available"] is False
    assert status["hip_safe_available"] is False
    assert status["hip_fast_available"] is False
    assert status["backend_status"] == "fail_closed_stub"
    assert status["fail_closed"] is True
    assert status["fallback_to_cpu"] is False
    assert status["error_code"] == hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE
    assert status["native_probe_attempted"] is True
    assert status["native_provider_symbols_present"] is True
    assert status["native_library_path"] == str(library_path)
    assert status["hip_safe_probe_status"] == 4
    assert status["hip_fast_probe_status"] == 4
    assert "hip_backend_unavailable" in status["reason"]
    assert "fail-closed stub" in status["reason"]
    assert "CPU fallback is disabled" in status["reason"]
    assert hip_provider.hip_batch_available(0) is False
    provider = hip_provider.HipScorerV2AffinityGridBatchProvider("hip_safe")
    with pytest.raises(hip_provider.HipBackendUnavailableError) as excinfo:
        provider.score_batch({"receptor": {}, "ligands": []})
    assert "hip_backend_unavailable" in str(excinfo.value)
    assert "CPU fallback is disabled" in excinfo.value.status["reason"]


def test_hip_safe_vs_rust_cpu_parity_harness_skipped_when_unavailable():
    status = hip_provider.hip_provider_status(0)
    if not (status["available"] and status["hip_safe_available"]):
        pytest.skip(
            "HIP hip_safe provider unavailable; fail-closed stub active: "
            + str(status.get("reason", ""))
        )
    # Real-device parity lane: compare binary64 hip_safe against the independent
    # Rust/Python scorer_v2 reference.  This branch only executes on a qualified
    # HIP machine and is intentionally torch-free.
    import numpy as np

    from betelgeuze_engine_v2._numpy_molecular import (
        AllAtomSystem,
        Atom,
        Bond,
        Chain,
        Residue,
        StructureProvenance,
        atomic_number_for_element,
    )
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session

    def make_system(positions, name, res_name):
        atoms = tuple(
            Atom(
                index=index,
                name=f"C{index + 1}",
                element="C",
                atomic_number=atomic_number_for_element("C"),
                residue_index=0,
                partial_charge_e=0.0,
            )
            for index in range(len(positions))
        )
        residue = Residue(
            index=0,
            name=res_name,
            chain_index=0,
            sequence_number=1,
            atom_indices=tuple(range(len(atoms))),
            entity_type="non_polymer" if res_name == "LIG" else "polymer",
            hetero=res_name == "LIG",
        )
        chain = Chain(index=0, chain_id="A", residue_indices=(0,))
        system = AllAtomSystem(
            system_id=name,
            atoms=atoms,
            bonds=(),
            residues=(residue,),
            chains=(chain,),
            coordinates=np.asarray([positions], dtype=np.float64),
            provenance=StructureProvenance(source_format="synthetic", source_id=name),
        )
        return system
    receptor_system = make_system([[0.0, 0.0, 0.0]], "parity_rec", "ALA")
    ligand_system = make_system([[4.0, 0.0, 0.0]], "parity_lig", "LIG")
    config = ScorerV2Config()
    session = ScorerV2Session(
        receptor_system,
        ligand_system,
        (0.0, 0.0, 0.0),
        (40.0, 40.0, 40.0),
        config=config,
    )
    typing = session.typing
    receptor_heavy = np.asarray(typing.rec_heavy_coords, dtype=np.float64)
    ref_coords = np.asarray(ligand_system.coordinates[0], dtype=np.float64)
    payload = {
        "receptor": {
            "positions": receptor_heavy.tolist(),
            "radius": list(typing.rec_heavy_radii),
            "vdw": list(typing.rec_heavy_vdw),
            "charge": list(typing.rec_all_charges),
            "hydrophobic": list(typing.rec_heavy_hyd),
            "donor": list(typing.rec_heavy_donor),
            "acceptor": list(typing.rec_heavy_acceptor),
            "metal": list(typing.rec_heavy_metal),
        },
        "ligands": [
            {
                "positions": ref_coords.tolist(),
                "radius": list(typing.lig_heavy_radii),
                "vdw": list(typing.lig_heavy_vdw),
                "charge": [typing.lig_charges[i] for i in typing.lig_heavy_indices],
                "hydrophobic": list(typing.lig_heavy_hyd),
                "donor": list(typing.lig_heavy_donor),
                "acceptor": list(typing.lig_heavy_acceptor),
                "internal_pairs": [list(pair) for pair in typing.internal_pairs],
            }
        ],
        "box": {"center": [0.0, 0.0, 20.0], "half": [20.0, 20.0, 20.0]},
        "scorer": {
            "r_on": config.r_on,
            "r_cut": config.r_cut,
            "w_g1": config.w_g1,
            "w_g2": config.w_g2,
            "w_rep": config.w_rep,
            "w_hyd": config.w_hyd,
            "w_hb": config.w_hb,
            "w_elec": config.w_elec,
            "w_box": 0.0,
            "w_core": config.w_core,
            "core_vdw_ratio": config.core_vdw_ratio,
            "soft_rep_scale": config.soft_rep_scale,
        },
    }
    provider_safe = hip_provider.HipScorerV2AffinityGridBatchProvider("hip_safe")
    rows = provider_safe.score_batch(payload)
    assert len(rows) == 1 and rows[0]["status"] == 0
    reference = session.score_terms(ref_coords, soft_core=False)
    assert math.isclose(
        rows[0]["total_score"], float(reference["total_score"]), rel_tol=1e-9, abs_tol=1e-9
    )
    for name in hip_provider.HIP_SCORER_V2_TERM_NAMES:
        assert math.isclose(
            rows[0]["score_terms"][name],
            float(reference[name]),
            rel_tol=1e-9,
            abs_tol=1e-9,
        )
    if hip_provider.hip_provider_status(0)["hip_fast_available"]:
        provider_fast = hip_provider.HipScorerV2AffinityGridBatchProvider("hip_fast")
        fast_rows = provider_fast.score_batch(payload)
        assert len(fast_rows) == 1
        assert math.isclose(
            fast_rows[0]["total_score"],
            rows[0]["total_score"],
            rel_tol=1e-9,
            abs_tol=1e-9,
        )
