"""Step 10 Wave 10C G5 regression tests: native preload, readiness, and Checkpoint v2 consolidation."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from api.commercial_app import create_app
from betelgeuze_app import docking_pipeline as dp
from betelgeuze_engine_v2.docking import vs_batch_streamer as vs


def _synthetic_native_env(tmp_path: Path) -> tuple[dict[str, str], Path]:
    marker = tmp_path / "import-count"
    (tmp_path / "betelgeuze_engine_v2_native.py").write_text(
        "from pathlib import Path\n"
        f"marker = Path({str(marker)!r})\n"
        "count = int(marker.read_text()) + 1 if marker.exists() else 1\n"
        "marker.write_text(str(count))\n"
        "raise OSError('synthetic qualified HIP preload failure')\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join((str(tmp_path), str(Path.cwd())))
    return env, marker


def test_g5_native_preload_oserror_fatal_and_zero_torch(tmp_path: Path) -> None:
    env, marker = _synthetic_native_env(tmp_path)
    proc = subprocess.run(
        [sys.executable, "-c", "import betelgeuze_engine_v2"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "synthetic qualified HIP preload failure" in proc.stderr
    assert marker.read_text(encoding="utf-8") == "1"

    # Normal import stays Zero-Torch.
    normal = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.modules['torch'] = None; import betelgeuze_engine_v2; print('ok')",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert normal.returncode == 0, normal.stderr
    assert normal.stdout.strip() == "ok"


def test_g5_doctor_fails_closed_on_native_preload_oserror(tmp_path: Path) -> None:
    env, _ = _synthetic_native_env(tmp_path)
    proc = subprocess.run(
        [sys.executable, "-m", "betelgeuze_product.docking_cli", "doctor", "--json"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["healthy"] is False
    checks = {item["check"]: item for item in payload["checks"]}
    assert "native_rust_cpu_preload" in checks
    assert checks["native_rust_cpu_preload"]["status"] == "fail"
    assert "synthetic qualified HIP preload failure" in checks["native_rust_cpu_preload"]["detail"]


def test_g5_api_health_returns_503_degraded_on_native_preload_oserror(tmp_path: Path) -> None:
    env, _ = _synthetic_native_env(tmp_path)
    probe_script = (
        "import json\n"
        "from fastapi.testclient import TestClient\n"
        "from api.commercial_app import create_app\n"
        "client = TestClient(create_app())\n"
        "resp = client.get('/api/v1/health')\n"
        "print(json.dumps({'status_code': resp.status_code, 'body': resp.json()}))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe_script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["status_code"] == 503
    body = result["body"]
    assert body["status"] == "degraded"
    assert body["ready"] is False
    assert body["executor_available"] is False
    assert body["native_rust_cpu"] is False
    assert body["native_rust_cpu_status"] == "error"
    assert "synthetic qualified HIP preload failure" in (body["native_rust_cpu_error"] or "")


def test_g5_api_health_ok_in_normal_runtime() -> None:
    client = TestClient(create_app())
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["ready"] is True
    assert body["executor_available"] is True
    assert body["native_rust_cpu_error"] is None
    assert body["claim_safe"] is False


def test_checkpoint_v2_single_source_of_truth() -> None:
    assert issubclass(dp.VsCheckpointContractError, vs.CheckpointError)
    assert dp.VS_CHECKPOINT_SCHEMA_ID == vs.CHECKPOINT_SCHEMA_ID
    assert dp.VS_CHECKPOINT_FORMAT_VERSION == vs.CHECKPOINT_FORMAT_VERSION
    assert dp.VS_CHECKPOINT_REQUIRED_HEADER_FIELDS == vs.HEADER_REQUIRED_FIELDS
    assert dp.VS_CHECKPOINT_ERROR_CODES == vs.CHECKPOINT_ERROR_CODES

    pocket = {"center": [1.25, -2.5, 3.75], "size": [20.0, 20.0, 20.0]}
    assert dp.vs_canonical_pocket_sha256(pocket) == vs.canonical_pocket_sha256(pocket)

    pairs = [("lig_1", "a" * 64), ("lig_2", "b" * 64)]
    cases = [
        {"case_id": "lig_1", "ligand_content_sha256": "a" * 64},
        {"case_id": "lig_2", "ligand_content_sha256": "b" * 64},
    ]
    assert dp.vs_ligand_manifest_sha256(pairs) == vs.ligand_manifest_sha256(cases)
    assert dp.vs_compute_engine_build_sha256() == vs.compute_engine_build_sha256()
