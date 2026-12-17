"""Wave 9 independent QA: full CLI path on synthetic fixtures only.

No real CASF input is created or opened. Every fixture lives under tmp_path.
"""

from __future__ import annotations

import json
import os
import resource
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_worker as worker

from .test_r7_independent_wave9_fixtures import (
    CANDIDATE_IDS,
    SPY_SITECUSTOMIZE,
    error_json,
    full_cli_args,
    run_cli,
    spy_env,
    spy_lines,
    write_full_approval,
    write_runtime_spy,
    write_synthetic_fixtures,
)


def _expected_applied_limits() -> tuple[int, int]:
    host_soft, host_hard = resource.getrlimit(resource.RLIMIT_AS)
    expected_soft = runner.ADDRESS_SPACE_LIMIT_BYTES
    if host_soft != resource.RLIM_INFINITY:
        expected_soft = min(expected_soft, host_soft)
    if host_hard != resource.RLIM_INFINITY:
        expected_soft = min(expected_soft, host_hard)
    return expected_soft, host_hard


def test_extensionless_synthetic_run_completes_with_recorded_limits(tmp_path):
    fixtures = write_synthetic_fixtures(tmp_path)
    assert sorted(path.name for path in fixtures["inputs"].iterdir()) == sorted(
        CANDIDATE_IDS
    )
    approval, digest = write_full_approval(tmp_path, fixtures)
    environment = {**os.environ, worker.SYNTHETIC_DELAY_ENV: "0"}
    completed = run_cli(
        *full_cli_args(tmp_path, approval, digest, fixtures),
        env=environment,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    summary = json.loads(completed.stdout)
    assert summary["status"] == "COMPLETED"
    assert summary["candidate_count"] == 4
    assert summary["completed_count"] == 4
    assert summary["failed_count"] == 0
    assert summary["not_run_count"] == 0
    assert summary["abort_code"] is None
    assert summary["scorer_called"] is False
    assert summary["scorer_status"] == runner.RUNNER_SCORER_STATUS
    assert summary["evaluator_calls_before"] == prep.EVALUATOR_GLOBAL_CALLS_AT_AUTHORING
    assert summary["evaluator_calls_after"] == prep.EVALUATOR_GLOBAL_CALLS_AT_AUTHORING
    assert summary["address_space_limit_bytes"] == runner.ADDRESS_SPACE_LIMIT_BYTES
    assert summary["address_space_limit_kind"] == "RLIMIT_AS"
    assert summary["observed_memory_kind"] == runner.OBSERVED_MEMORY_KIND
    assert summary["address_space_limit_enforced"] is True
    expected_soft, host_hard = _expected_applied_limits()
    assert summary["applied_soft_limit_bytes"] == expected_soft
    assert summary["applied_hard_limit_bytes"] == host_hard
    assert summary["wall_time_limit_seconds"] == 300
    assert summary["preparation_binding_sha256"] is not None
    assert len(summary["preparation_binding_sha256"]) == 64
    assert summary["preparation_policy"] == "r7-sf1a-preserve-explicit-h/1.0.0"
    assert summary["result_keys"]
    assert "claim_receipt" in summary["result_keys"]
    assert summary["candidate_statuses"] == {
        candidate_id: {
            "status": "COMPLETED",
            "status_detail": "completed",
            "failure_code": None,
        }
        for candidate_id in CANDIDATE_IDS
    }

    output = tmp_path / "out"
    wrapper = json.loads((output / "result.json").read_text())
    assert wrapper["kind"] == "preparation-run-result"
    assert wrapper.get("terminated_by_supervisor", False) is False
    assert wrapper["result_sha256"] == summary["result_sha256"]
    assert wrapper["result_sha256"] == runner._canonical_sha256(wrapper["result"])
    assert (
        wrapper["preparation_binding_sha256"] == summary["preparation_binding_sha256"]
    )
    assert wrapper["result"]["status"] == "COMPLETED"
    assert wrapper["result"]["claim_receipt"]["claim_path"] == str(
        tmp_path / "claim.json"
    )
    progress, progress_error = worker._load_progress(output)
    assert progress_error is None
    assert progress is not None
    assert progress["phase"] == "finalizing"
    assert [row["status"] for row in progress["candidates"]] == ["COMPLETED"] * 4
    assert progress["completed_count"] == 4
    assert progress["abort_code"] is None
    for candidate_id in CANDIDATE_IDS:
        array_path = output / "candidate_arrays" / f"{candidate_id}.json"
        assert array_path.is_file()
        array = json.loads(array_path.read_text())
        assert array["candidate_id"] == candidate_id
        assert len(array["raw_coordinates"]) == 37
        assert len(array["prepared_coordinates"]) == 37
        assert len(array["raw_atom_order"]) == 37
        assert len(array["prepared_atom_order"]) == 37
        assert len(array["heavy_atom_indices"]) == 18
        assert array["raw_coordinates"] == array["prepared_coordinates"]
        assert array["raw_atom_order"] == array["prepared_atom_order"]
        record = array["prepared_record"]
        assert record["atom_count"] == 37
        assert record["explicit_hydrogens_preserved"] is True
        assert record["coordinate_order_preserved"] is True
        assert (
            record["prepared_coordinate_sha256"] == array["prepared_coordinate_sha256"]
        )
    claim = json.loads((tmp_path / "claim.json").read_text())
    assert claim["consumed"] is True
    assert claim["claim_sha256"] == wrapper["result"]["claim_receipt"]["claim_sha256"]
    assert not (output / "supervisor_failure.json").exists()
    ledger = json.loads((output / "failure_ledger.json").read_text())
    assert ledger["attempted_count"] == 4
    assert ledger["completed_count"] == 4
    assert ledger["failed_count"] == 0
    assert ledger["not_run_count"] == 0
    assert ledger["failures"] == []
    assert ledger["no_automatic_regeneration"] is True
    assert [row["status"] for row in ledger["candidate_statuses"]] == ["COMPLETED"] * 4


def test_pickle_only_synthetic_fixture_is_rejected(tmp_path):
    fixtures = write_synthetic_fixtures(tmp_path, extensionless=False)
    approval, digest = write_full_approval(tmp_path, fixtures)
    environment = {**os.environ, worker.SYNTHETIC_DELAY_ENV: "0"}
    completed = run_cli(
        *full_cli_args(tmp_path, approval, digest, fixtures),
        env=environment,
        timeout=120,
    )
    result = error_json(completed)
    assert all(path.suffix == ".pickle" for path in fixtures["inputs"].iterdir())
    assert completed.returncode == 0
    assert result["status"] == "ABORTED"
    assert result["abort_code"] == "CASF_TUPLE_INVALID"
    assert result["attempted_count"] == 1
    assert result["completed_count"] == 0
    assert result["failed_count"] == 1
    assert result["not_run_count"] == 3
    statuses = result["candidate_statuses"]
    assert statuses["1gpk_159"]["status"] == "FAILED"
    assert statuses["1gpk_159"]["failure_code"] == "CASF_TUPLE_INVALID"
    for candidate_id in CANDIDATE_IDS[1:]:
        assert statuses[candidate_id]["status"] == "NOT_RUN"
    wrapper = json.loads((tmp_path / "out" / "result.json").read_text())
    assert wrapper["result"]["status"] == "ABORTED"
    assert wrapper["result"]["preparation_binding_sha256"] is None
    assert sorted(path.name for path in fixtures["inputs"].iterdir()) == sorted(
        f"{candidate_id}.pickle" for candidate_id in CANDIDATE_IDS
    )


def test_claim_reuse_refused_without_overwriting_first_run(tmp_path):
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    environment = {**os.environ, worker.SYNTHETIC_DELAY_ENV: "0"}
    first = run_cli(
        *full_cli_args(tmp_path, approval, digest, fixtures),
        env=environment,
    )
    assert first.returncode == 0, first.stderr
    first_result = (tmp_path / "out" / "result.json").read_bytes()
    first_claim = (tmp_path / "claim.json").read_bytes()
    second = run_cli(
        *full_cli_args(
            tmp_path,
            approval,
            digest,
            fixtures,
            output=tmp_path / "out2",
        ),
        env=environment,
    )
    result = error_json(second)
    assert second.returncode == 3
    assert result["error_code"] == "CLAIM_ALREADY_CONSUMED"
    assert not (tmp_path / "out2").exists()
    assert (tmp_path / "out" / "result.json").read_bytes() == first_result
    assert (tmp_path / "claim.json").read_bytes() == first_claim


def test_non_empty_output_dir_refused_before_claim(tmp_path):
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    output = tmp_path / "out"
    output.mkdir()
    sentinel = output / "result.json"
    sentinel.write_text('{"sentinel": true}\n')
    environment = {**os.environ, worker.SYNTHETIC_DELAY_ENV: "0"}
    completed = run_cli(
        *full_cli_args(
            tmp_path,
            approval,
            digest,
            fixtures,
            output=output,
        ),
        env=environment,
    )
    result = error_json(completed)
    assert completed.returncode == 4
    assert result["error_code"] == "OUTPUT_DIR_NOT_EMPTY"
    assert sentinel.read_text() == '{"sentinel": true}\n'
    assert not (tmp_path / "claim.json").exists()


def test_wall_seconds_above_300_refused_before_any_input(tmp_path):
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    environment = {**os.environ, worker.SYNTHETIC_DELAY_ENV: "0"}
    completed = run_cli(
        *full_cli_args(
            tmp_path,
            approval,
            digest,
            fixtures,
            extra=("--wall-seconds", "301"),
        ),
        env=environment,
    )
    assert completed.returncode == 2
    assert "wall-seconds" in completed.stderr
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()


def test_wall_limit_kills_process_group_and_preserves_partial_evidence(tmp_path):
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    environment = {**os.environ, worker.SYNTHETIC_DELAY_ENV: "10"}
    completed = run_cli(
        *full_cli_args(
            tmp_path,
            approval,
            digest,
            fixtures,
            extra=("--wall-seconds", "2"),
        ),
        env=environment,
        timeout=60,
    )
    result = error_json(completed)
    assert completed.returncode == 6
    assert result["error_code"] == "WALL_TIME_LIMIT_EXCEEDED"
    output = tmp_path / "out"

    progress, progress_error = worker._load_progress(output)
    assert progress_error is None
    assert progress is not None
    assert progress["phase"] == "claimed"
    assert [row["status"] for row in progress["candidates"]] == ["NOT_RUN"] * 4
    assert progress["abort_code"] is None
    assert not (output / "result.json").exists()

    ledger = json.loads((output / "failure_ledger.json").read_text())
    assert ledger["terminated_by_supervisor"] is True
    assert ledger["supervisor_status"] == "timeout"
    assert ledger["abort_code"] == "WALL_TIME_LIMIT_EXCEEDED"
    assert ledger["not_run_count"] == 4
    assert ledger["candidate_count"] == 4
    assert [row["status"] for row in ledger["candidate_statuses"]] == ["NOT_RUN"] * 4
    assert ledger["no_automatic_retry"] is True
    assert ledger["no_automatic_regeneration"] is True
    assert ledger["supervisor_progress_trusted"] is True
    assert ledger["supervisor_wall_limit_seconds"] == 2

    supervisor_failure = json.loads((output / "supervisor_failure.json").read_text())
    supervision = supervisor_failure["supervisor"]
    assert supervision["status"] == "timeout"
    assert supervision["attempts"] == 1
    assert supervision["retry_allowed"] is False
    assert supervision["killed"] is True
    assert supervision["wall_limit_seconds"] == 2
    assert 1.5 <= supervision["wall_seconds"] < 15
    worker_pid = supervision.get("worker_pid")
    assert isinstance(worker_pid, int)
    with pytest.raises(ProcessLookupError):
        os.kill(worker_pid, 0)

    assert (tmp_path / "claim.json").is_file()
    assert "COMPLETED" not in (output / "progress.json").read_text()


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "300.0001"])
def test_wall_seconds_invalid_values_refused(tmp_path, value):
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    completed = run_cli(
        *full_cli_args(
            tmp_path,
            approval,
            digest,
            fixtures,
            extra=("--wall-seconds", value),
        )
    )
    assert completed.returncode == 2
    assert "--wall-seconds" in completed.stderr or "wall-seconds" in completed.stderr
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()


def test_synthetic_delay_env_is_ignored_without_synthetic_qa():
    args = type("Args", (), {"synthetic_qa": False})()
    assert worker.synthetic_delay_hook(args) is None
    args.synthetic_qa = True
    os.environ[worker.SYNTHETIC_DELAY_ENV] = "not-a-number"
    try:
        with pytest.raises(worker.CliError) as excinfo:
            worker.synthetic_delay_hook(args)
    finally:
        os.environ.pop(worker.SYNTHETIC_DELAY_ENV, None)
    assert excinfo.value.code == "SYNTHETIC_DELAY_INVALID"


def test_successful_preparation_has_zero_sf1b_sf1c_or_scorer_calls(tmp_path):
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    spy_dir, spy_log = write_runtime_spy(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    environment = spy_env(
        spy_dir,
        spy_log,
        guarded_dirs=(tmp_path, repo_root / "data", repo_root / "casp17"),
        extra={worker.SYNTHETIC_DELAY_ENV: "0"},
    )
    completed = run_cli(
        *full_cli_args(tmp_path, approval, digest, fixtures),
        env=environment,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    lines = spy_lines(spy_log)
    calls = [line for line in lines if line.startswith("CALL ")]
    imports = [line for line in lines if line.startswith("IMPORT ")]
    assert calls == []
    assert imports == []
    real_input_opens = [
        line
        for line in lines
        if line.startswith("OPEN ") and ("/data/" in line or "/casp17/" in line)
    ]
    assert real_input_opens == []
    # The spy must have observed the synthetic preparation itself, proving that
    # the zero-call observation is not a broken/inert hook.
    assert any(
        line.startswith("OPEN ") and str(fixtures["inputs"]) in line for line in lines
    )


def test_address_space_limit_application_failure_refuses_before_input_load(tmp_path):
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    spy_dir, spy_log = write_runtime_spy(tmp_path)
    failure_tail = """
import resource as _qa_resource

_qa_original_setrlimit = _qa_resource.setrlimit


def _qa_fail_setrlimit(resource_id, limits):
    if resource_id == _qa_resource.RLIMIT_AS:
        raise OSError(1, "synthetic RLIMIT_AS application failure")
    return _qa_original_setrlimit(resource_id, limits)


_qa_resource.setrlimit = _qa_fail_setrlimit
"""
    (spy_dir / "sitecustomize.py").write_text(
        SPY_SITECUSTOMIZE + failure_tail, encoding="utf-8"
    )
    environment = spy_env(
        spy_dir,
        spy_log,
        guarded_dirs=(tmp_path,),
        extra={worker.SYNTHETIC_DELAY_ENV: "0"},
    )
    completed = run_cli(
        *full_cli_args(tmp_path, approval, digest, fixtures),
        env=environment,
        timeout=120,
    )
    assert completed.returncode == 8, (completed.stdout, completed.stderr)
    payload = error_json(completed)
    assert payload["status"] == "REJECTED"
    assert payload["error_code"] == "ADDRESS_SPACE_LIMIT_UNAVAILABLE"
    assert payload["exit_code"] == 8
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()
    opened_inputs = [
        line
        for line in spy_lines(spy_log)
        if line.startswith("OPEN ") and str(fixtures["inputs"]) in line
    ]
    assert opened_inputs == []
