"""Wave 9 independent QA: non-``--synthetic-qa`` CLI boundary refusals.

Synthetic/static only. No real CASF data, no scorer, no minimization.
None of these tests creates real input files; every path handed to the CLI
under the non-QA boundary is absent, so a successful input read is impossible.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep

from .test_r7_independent_wave9_fixtures import (
    approval_payload,
    cli_args,
    error_json,
    run_cli,
    write_approval,
)


def _payload(tmp_path: Path, **overrides):
    claim = overrides.pop("claim_path", tmp_path / "claim.json")
    frozen = {
        "casf_file_sha256_by_candidate": dict(prep.FROZEN_CASF_FILE_SHA256),
        "rev7_mapping_sha256_by_candidate": dict(prep.APPROVED_REV7_MAPPING_SHAS),
        "frame_complex_sha256": prep.FRAME_COMPLEX_SHA256,
        "frame_freeze_sha256": prep.FRAME_FREEZE_SHA256,
        "reference_mapping_sha256": prep.REFERENCE_MAPPING_SHA256,
        "reference_mapping_artifact_sha256": prep.REFERENCE_MAPPING_ARTIFACT_SHA256,
    }
    frozen.update(overrides)
    return approval_payload(tmp_path, claim_path=claim, **frozen)


def test_nonqa_swapped_mapping_identities_refused(tmp_path):
    payload = _payload(tmp_path)
    payload["reference_mapping_artifact_sha256"] = prep.REFERENCE_MAPPING_SHA256
    completed = _run(tmp_path, payload)
    result = error_json(completed)
    assert completed.returncode != 0
    assert result["error_code"] == "REFERENCE_MAPPING_SHA_MISMATCH"
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()


def test_nonqa_rev7_digest_as_artifact_refused(tmp_path):
    payload = _payload(tmp_path)
    payload["reference_mapping_artifact_sha256"] = prep.REFERENCE_MAPPING_SHA256
    completed = _run(tmp_path, payload)
    result = error_json(completed)
    assert completed.returncode != 0
    assert result["error_code"] == "REFERENCE_MAPPING_SHA_MISMATCH"


def _run(tmp_path: Path, payload: dict, *, approval_sha: str | None = None):
    approval = tmp_path / "approval.json"
    digest = write_approval(approval, payload)
    args = cli_args(
        tmp_path,
        approval,
        approval_sha if approval_sha is not None else digest,
        synthetic_qa=False,
        json_mode=True,
    )
    return run_cli(*args)


@pytest.mark.parametrize(
    ("overrides", "expected_code"),
    [
        ({"status": "PENDING"}, "APPROVAL_NOT_APPROVED"),
        ({"status": "REJECTED"}, "APPROVAL_NOT_APPROVED"),
        ({"expires_at": "2020-01-02T00:00:00Z"}, "APPROVAL_EXPIRED"),
        (
            {"issued_at": "2099-01-01T00:00:00Z", "expires_at": "2099-01-02T00:00:00Z"},
            "APPROVAL_INVALID",
        ),
        ({"rev7_rows_sha256": "0" * 64}, "REV7_ROWS_SHA_MISMATCH"),
        ({"evaluator_global_calls_before": 103}, "EVALUATOR_BUDGET_MISMATCH"),
        ({"wall_time_limit_seconds": 60}, "APPROVAL_INVALID"),
        ({"address_space_limit_bytes": 2 * 1024 * 1024 * 1024}, "APPROVAL_INVALID"),
        (
            {"preparation_policy": "r7-sf1a-preserve-explicit-h/0.0.0"},
            "PREPARATION_POLICY_INVALID",
        ),
    ],
)
def test_nonqa_approval_gate_refuses_before_any_input_read(
    tmp_path, overrides, expected_code
):
    payload = _payload(tmp_path, **overrides)
    completed = _run(tmp_path, payload)
    result = error_json(completed)
    assert completed.returncode != 0
    assert result["error_code"] == expected_code
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()
    for name in ("claim.json", "out"):
        assert f"OPEN {tmp_path / name}" not in completed.stderr


def test_nonqa_missing_approval_file_refused(tmp_path):
    approval = tmp_path / "does-not-exist.json"
    args = cli_args(
        tmp_path,
        approval,
        "0" * 64,
        synthetic_qa=False,
        json_mode=True,
    )
    completed = run_cli(*args)
    result = error_json(completed)
    assert completed.returncode != 0
    assert result["error_code"] == "APPROVAL_INVALID"
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()


def test_nonqa_wrong_approval_sha_refused(tmp_path):
    payload = _payload(tmp_path)
    completed = _run(tmp_path, payload, approval_sha="f" * 64)
    result = error_json(completed)
    assert completed.returncode != 0
    assert result["error_code"] == "APPROVAL_INVALID"
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()


def test_nonqa_empty_claim_path_in_approval_refused(tmp_path):
    payload = _payload(tmp_path, claim_path="")
    completed = _run(tmp_path, payload)
    result = error_json(completed)
    assert completed.returncode != 0
    assert result["error_code"] == "APPROVAL_INVALID"
    assert not (tmp_path / "out").exists()


def test_nonqa_claim_path_disagrees_with_approval_refused(tmp_path):
    payload = _payload(tmp_path)
    approval = tmp_path / "approval.json"
    digest = write_approval(approval, payload)
    args = cli_args(
        tmp_path,
        approval,
        digest,
        claim=tmp_path / "other-claim.json",
        synthetic_qa=False,
        json_mode=True,
    )
    completed = run_cli(*args)
    result = error_json(completed)
    assert completed.returncode != 0
    assert result["error_code"] == "APPROVAL_INVALID"
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "other-claim.json").exists()
    assert not (tmp_path / "out").exists()


def test_nonqa_missing_approval_flag_refused(tmp_path):
    approval = tmp_path / "approval.json"
    write_approval(approval, _payload(tmp_path))
    args = cli_args(
        tmp_path,
        approval,
        "0" * 64,
        synthetic_qa=False,
        json_mode=True,
    )
    index = args.index("--approval")
    del args[index : index + 2]
    completed = run_cli(*args)
    assert completed.returncode != 0
    assert "--approval" in completed.stderr
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()


def test_nonqa_input_paths_are_never_opened(tmp_path):
    """The approval gate must fire before any input path is opened."""

    from .test_r7_independent_wave9_fixtures import spy_env, write_runtime_spy

    payload = approval_payload(tmp_path, claim_path=tmp_path / "claim.json")
    approval = tmp_path / "approval.json"
    digest = write_approval(approval, payload)
    args = cli_args(
        tmp_path,
        approval,
        digest,
        synthetic_qa=False,
        json_mode=True,
    )
    spy_dir, log = write_runtime_spy(tmp_path)
    environment = spy_env(spy_dir, log, guarded_dirs=(tmp_path,))
    completed = run_cli(*args, env=environment)
    assert completed.stdout.strip(), f"stderr={completed.stderr!r}"
    result = json.loads(completed.stdout)
    assert completed.returncode != 0
    assert result["error_code"] == "FRAME_COMPLEX_SHA_MISMATCH"
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()
    if log.exists():
        log_text = log.read_text()
        for name in (
            "claim.json",
            "out",
            "inputs",
            "complex.pdb",
            "frame-freeze.json",
            "reference-mapping.json",
        ):
            assert f"OPEN {tmp_path / name}" not in log_text
