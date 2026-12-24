"""W2 commercial API auth, rate/quota ledger, payload limit, and metrics tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.commercial_app import create_app

ROOT = Path(__file__).resolve().parents[2]
RECEPTOR_PDB = (
    "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n"
    "END\n"
)
LIGAND_SDF = (
    "ligand\n"
    "  test\n"
    "\n"
    "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "M  END\n"
)
TOP_POSES_SDF = (
    "top pose\n"
    "  test\n"
    "\n"
    "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "M  END\n"
    "$$$$\n"
)
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
}


@pytest.fixture(autouse=True)
def _deterministic_product_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "120")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "5000")
    monkeypatch.delenv("PRODUCT_API_MAX_PAYLOAD_BYTES", raising=False)
    monkeypatch.setenv("PRODUCT_API_METRICS_ENABLED", "1")


def _executor(*, fail: bool = False):
    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        if fail:
            raise RuntimeError("executor exploded")
        summary = {
            "status": "succeeded",
            "claim_safe": False,
            "ranking": [{"rank": 1, "score": -7.5}],
        }
        (out_dir / "summary.json").write_text(
            json.dumps(summary),
            encoding="utf-8",
        )
        (out_dir / "top_poses.sdf").write_text(TOP_POSES_SDF, encoding="utf-8")
        return summary

    return executor


def _payload() -> dict[str, object]:
    return {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
        "ligand": {"filename": "ligand.sdf", "content": LIGAND_SDF},
    }


def _wait_terminal(client: TestClient, job_id: str, timeout: float = 10.0) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}")
        assert response.status_code == 200
        payload = response.json()
        if payload["progress"]["terminal"]:
            return payload
        time.sleep(0.02)
    raise AssertionError("job did not reach a terminal state")


def _metric_value(
    text: str,
    metric: str,
    *,
    labels: dict[str, str] | None = None,
) -> float:
    total = 0.0
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if not (line.startswith(f"{metric}{{") or line.startswith(f"{metric} ")):
            continue
        if labels and not all(
            f'{key}="{value}"' in line for key, value in labels.items()
        ):
            continue
        total += float(line.rsplit(" ", 1)[1])
    return total


def _assert_security_headers(response) -> None:
    for header, value in SECURITY_HEADERS.items():
        assert response.headers[header] == value, header


def test_rate_limit_exceeded_returns_429_and_blocked_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "2")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    app = create_app(work_dir=tmp_path, executor=_executor())
    with TestClient(app) as client:
        # Liveness never consumes the API rate budget.
        for _ in range(3):
            assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/docking/jobs").status_code == 200
        assert client.get("/api/v1/docking/jobs").status_code == 200
        blocked = client.get("/api/v1/docking/jobs")
        assert blocked.status_code == 429
        body = blocked.json()
        assert body["blocked_code"] == "rate_limited"
        assert body["detail"]
        _assert_security_headers(blocked)
        # Static viewer requests are not API-accounted or blocked.
        for _ in range(3):
            assert client.get("/api/v1/health").status_code == 200
            assert client.get("/").status_code == 200
        assert (tmp_path / "security.sqlite3").is_file()

        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        assert 'blocked_code="rate_limited"' in metrics.text
        assert 'code="rate_limited"' in metrics.text
        assert (
            _metric_value(
                metrics.text,
                "betelgeuze_product_blocked_requests_total",
                labels={"code": "rate_limited"},
            )
            >= 1.0
        )
        assert (
            _metric_value(
                metrics.text,
                "betelgeuze_product_http_requests_total",
                labels={"status_code": "429", "blocked_code": "rate_limited"},
            )
            >= 1.0
        )


def test_tenant_daily_quota_exceeded_returns_429(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "1")
    app = create_app(work_dir=tmp_path, executor=_executor())
    with TestClient(app) as client:
        first = client.get(
            "/api/v1/docking/jobs",
            headers={"Authorization": "Bearer tenant-alpha-secret"},
        )
        assert first.status_code == 200
        blocked = client.get(
            "/api/v1/docking/jobs",
            headers={"Authorization": "Bearer tenant-alpha-secret"},
        )
        assert blocked.status_code == 429
        body = blocked.json()
        assert body["blocked_code"] == "tenant_quota_exceeded"
        assert body["detail"]
        _assert_security_headers(blocked)

        # A different credential is a different tenant with its own quota.
        other = client.get(
            "/api/v1/docking/jobs",
            headers={"X-API-Key": "tenant-beta-secret"},
        )
        assert other.status_code == 200
        # Health checks do not consume quota even when quota is exhausted.
        for _ in range(3):
            assert (
                client.get(
                    "/api/v1/health",
                    headers={"Authorization": "Bearer tenant-alpha-secret"},
                ).status_code
                == 200
            )

        assert (tmp_path / "security.sqlite3").is_file()
        ledger_bytes = b"".join(
            path.read_bytes() for path in tmp_path.glob("security.sqlite3*")
        )
        assert b"tenant-alpha-secret" not in ledger_bytes
        assert b"tenant-beta-secret" not in ledger_bytes


def test_streamed_payload_over_limit_returns_413_without_content_length(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    monkeypatch.setenv("PRODUCT_API_MAX_PAYLOAD_BYTES", "512")
    app = create_app(work_dir=tmp_path, executor=_executor())
    with TestClient(app) as client:
        def oversized_chunks():
            yield b'{"receptor":'
            yield b"x" * 400
            yield b"y" * 400
            yield b"}"

        response = client.post(
            "/api/v1/docking/jobs",
            content=oversized_chunks(),
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413
        assert response.json()["detail"]
        _assert_security_headers(response)

        # A declared oversized Content-Length is rejected before body replay.
        declared = client.post(
            "/api/v1/docking/jobs",
            content=b"{" + b" " * 600 + b"}",
            headers={"Content-Type": "application/json"},
        )
        assert declared.status_code == 413

        # A valid streamed body below the limit is replayed intact for Pydantic.
        body = json.dumps(_payload()).encode("utf-8")
        assert len(body) <= 512

        def valid_chunks():
            for index in range(0, len(body), 64):
                yield body[index : index + 64]

        accepted = client.post(
            "/api/v1/docking/jobs",
            content=valid_chunks(),
            headers={"Content-Type": "application/json"},
        )
        assert accepted.status_code == 202, accepted.text
        job = _wait_terminal(client, accepted.json()["job_id"])
        assert job["status"] == "succeeded"


def test_auth_required_and_metrics_protection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "1")
    monkeypatch.setenv("PRODUCT_API_TOKEN", "super-secret-product-token")
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    app = create_app(work_dir=tmp_path, executor=_executor())
    with TestClient(app) as client:
        # Liveness and static viewer remain reachable without credentials.
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/").status_code == 200

        missing = client.get("/api/v1/docking/jobs")
        assert missing.status_code == 401
        assert missing.headers["www-authenticate"] == "Bearer"
        _assert_security_headers(missing)
        assert missing.json()["detail"]
        wrong = client.get(
            "/api/v1/docking/jobs",
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert wrong.status_code == 401
        wrong_key = client.get(
            "/api/v1/docking/jobs",
            headers={"X-API-Key": "wrong-token"},
        )
        assert wrong_key.status_code == 401

        bearer = {"Authorization": "Bearer super-secret-product-token"}
        api_key = {"X-API-Key": "super-secret-product-token"}
        assert client.get("/api/v1/docking/jobs", headers=bearer).status_code == 200
        assert client.get("/api/v1/docking/jobs", headers=api_key).status_code == 200

        # /metrics follows the same auth check when auth is active.
        metrics_missing = client.get("/metrics")
        assert metrics_missing.status_code == 401
        assert metrics_missing.headers["www-authenticate"] == "Bearer"
        _assert_security_headers(metrics_missing)
        assert client.get("/metrics", headers={"X-API-Key": "wrong"}).status_code == 401
        metrics = client.get("/metrics", headers=bearer)
        assert metrics.status_code == 200
        assert metrics.headers["content-type"].startswith("text/plain")
        assert client.get("/metrics", headers=api_key).status_code == 200
        assert "super-secret-product-token" not in metrics.text
        assert "betelgeuze_product_http_requests_total" in metrics.text
        assert "betelgeuze_product_blocked_requests_total" in metrics.text
        assert (
            _metric_value(
                metrics.text,
                "betelgeuze_product_blocked_requests_total",
                labels={"code": "auth_required"},
            )
            >= 1.0
        )
        assert (
            _metric_value(
                metrics.text,
                "betelgeuze_product_http_requests_total",
                labels={"status_code": "401", "blocked_code": "auth_required"},
            )
            >= 1.0
        )
        # /metrics must stay out of the exact OpenAPI product surface.
        openapi = client.get("/openapi.json", headers=bearer).json()
        assert "/metrics" not in openapi["paths"]


def test_auth_required_without_token_fails_closed_503(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "1")
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    app = create_app(work_dir=tmp_path, executor=_executor())
    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
        for headers in (
            {},
            {"Authorization": "Bearer anything"},
            {"X-API-Key": "anything"},
        ):
            response = client.get("/api/v1/docking/jobs", headers=headers)
            assert response.status_code == 503
            assert response.json()["detail"]
            _assert_security_headers(response)
        protected_metrics = client.get("/metrics")
        assert protected_metrics.status_code == 503
        assert client.get("/").status_code == 200


def test_metrics_enabled_and_counters_increase_after_jobs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_METRICS_ENABLED", "1")
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    monkeypatch.setenv("PRODUCT_API_MAX_PAYLOAD_BYTES", "4096")
    app = create_app(work_dir=tmp_path, executor=_executor())
    with TestClient(app) as client:
        before = client.get("/metrics")
        assert before.status_code == 200
        assert before.headers["content-type"].startswith("text/plain")
        base_http = _metric_value(
            before.text,
            "betelgeuze_product_http_requests_total",
        )
        base_blocked = _metric_value(
            before.text,
            "betelgeuze_product_blocked_requests_total",
        )
        base_jobs = _metric_value(
            before.text,
            "betelgeuze_commercial_docking_jobs_total",
        )
        base_succeeded = _metric_value(
            before.text,
            "betelgeuze_commercial_docking_jobs_total",
            labels={"status": "succeeded"},
        )

        accepted = client.post("/api/v1/docking/jobs", json=_payload())
        assert accepted.status_code == 202, accepted.text
        job = _wait_terminal(client, accepted.json()["job_id"])
        assert job["status"] == "succeeded"

        oversized = client.post(
            "/api/v1/docking/jobs",
            content=b"{" + b" " * 5000 + b"}",
            headers={"Content-Type": "application/json"},
        )
        assert oversized.status_code == 413

        after = client.get("/metrics")
        assert after.status_code == 200
        text = after.text
        for metric_name in (
            "betelgeuze_product_http_requests_total",
            "betelgeuze_product_blocked_requests_total",
            "betelgeuze_commercial_docking_jobs_total",
        ):
            assert metric_name in text
        assert (
            _metric_value(text, "betelgeuze_product_http_requests_total")
            > base_http
        )
        assert (
            _metric_value(text, "betelgeuze_product_blocked_requests_total")
            > base_blocked
        )
        assert (
            _metric_value(text, "betelgeuze_commercial_docking_jobs_total")
            > base_jobs
        )
        assert (
            _metric_value(
                text,
                "betelgeuze_commercial_docking_jobs_total",
                labels={"status": "succeeded"},
            )
            == base_succeeded + 1.0
        )
        assert 'blocked_code="payload_too_large"' in text
        assert 'code="payload_too_large"' in text


def test_failed_and_cancelled_jobs_increment_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")

    fail_app = create_app(work_dir=tmp_path / "fail", executor=_executor(fail=True))
    with TestClient(fail_app) as client:
        before = client.get("/metrics").text
        base_failed = _metric_value(
            before,
            "betelgeuze_commercial_docking_jobs_total",
            labels={"status": "failed"},
        )
        accepted = client.post("/api/v1/docking/jobs", json=_payload())
        assert accepted.status_code == 202
        job = _wait_terminal(client, accepted.json()["job_id"])
        assert job["status"] == "failed"
        after = client.get("/metrics").text
        assert (
            _metric_value(
                after,
                "betelgeuze_commercial_docking_jobs_total",
                labels={"status": "failed"},
            )
            == base_failed + 1.0
        )

    started, release = threading.Event(), threading.Event()

    def blocking_executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        started.set()
        release.wait(timeout=10)
        return {"status": "succeeded", "ranking": []}

    cancel_app = create_app(
        work_dir=tmp_path / "cancel",
        executor=blocking_executor,
    )
    try:
        with TestClient(cancel_app) as client:
            before = client.get("/metrics").text
            base_cancelled = _metric_value(
                before,
                "betelgeuze_commercial_docking_jobs_total",
                labels={"status": "cancelled"},
            )
            accepted = client.post("/api/v1/docking/jobs", json=_payload())
            assert accepted.status_code == 202
            job_id = accepted.json()["job_id"]
            assert started.wait(timeout=5)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if (
                    client.get(f"/api/v1/docking/jobs/{job_id}").json()["status"]
                    == "running"
                ):
                    break
                time.sleep(0.01)
            cancel = client.post(f"/api/v1/docking/jobs/{job_id}/cancel")
            assert cancel.status_code == 200
            assert cancel.json()["status"] == "cancelled"
            release.set()
            after = client.get("/metrics").text
            assert (
                _metric_value(
                    after,
                    "betelgeuze_commercial_docking_jobs_total",
                    labels={"status": "cancelled"},
                )
                == base_cancelled + 1.0
            )
    finally:
        release.set()


def test_metrics_disabled_returns_404(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_METRICS_ENABLED", "0")
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    app = create_app(work_dir=tmp_path, executor=_executor())
    with TestClient(app) as client:
        response = client.get("/metrics")
        assert response.status_code == 404
        _assert_security_headers(response)


def test_top_poses_sdf_served_with_sdf_media_type_and_attachment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    app = create_app(work_dir=tmp_path, executor=_executor())
    with TestClient(app) as client:
        accepted = client.post("/api/v1/docking/jobs", json=_payload())
        assert accepted.status_code == 202
        job_id = accepted.json()["job_id"]
        job = _wait_terminal(client, job_id)
        assert "top_poses.sdf" in job["artifacts"]
        artifact = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf"
        )
        assert artifact.status_code == 200
        assert (
            artifact.headers["content-type"].split(";")[0].strip()
            == "chemical/x-mdl-sdfile"
        )
        assert (
            artifact.headers["content-disposition"]
            == 'attachment; filename="top_poses.sdf"'
        )
        assert artifact.text == TOP_POSES_SDF


def test_commercial_app_process_does_not_import_torch(tmp_path: Path) -> None:
    script = """
    import json
    import sys
    import time
    from pathlib import Path

    from fastapi.testclient import TestClient

    from api.commercial_app import create_app

    RECEPTOR = (
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\\n"
        "END\\n"
    )
    LIGAND = (
        "ligand\\n  test\\n\\n"
        "  1  0  0  0  0  0  0  0  0  0999 V2000\\nM  END\\n"
    )

    def executor(receptor_path, ligand_path, out_dir, pocket):
        summary = {"status": "succeeded", "claim_safe": False, "ranking": []}
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    work = Path(sys.argv[1])
    with TestClient(create_app(work_dir=work, executor=executor)) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/metrics").status_code == 200
        submitted = client.post(
            "/api/v1/docking/jobs",
            json={
                "receptor": {"filename": "receptor.pdb", "content": RECEPTOR},
                "ligand": {"filename": "ligand.sdf", "content": LIGAND},
            },
        )
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = client.get(f"/api/v1/docking/jobs/{job_id}").json()
            if job["progress"]["terminal"]:
                assert job["status"] == "succeeded"
                break
            time.sleep(0.02)
        else:
            raise AssertionError("job did not finish")
    assert "torch" not in sys.modules, "torch imported by commercial API process"
    print(json.dumps({"torch_imported": "torch" in sys.modules, "status": "ok"}))
    """
    env = dict(os.environ)
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        str(ROOT) + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
    )
    env["PRODUCT_API_RATE_LIMIT_PER_MINUTE"] = "0"
    env["PRODUCT_API_TENANT_DAILY_QUOTA"] = "0"
    env["PRODUCT_API_AUTH_REQUIRED"] = "0"
    env["PRODUCT_API_METRICS_ENABLED"] = "1"
    env.pop("PRODUCT_API_MAX_PAYLOAD_BYTES", None)
    env.pop("PRODUCT_API_TOKEN", None)
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            textwrap.dedent(script),
            str(tmp_path / "process-work"),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result == {"torch_imported": False, "status": "ok"}
