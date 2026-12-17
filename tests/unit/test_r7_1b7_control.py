"""REV7 execution-control contract tests (synthetic fixtures only)."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract
from betelgeuze_engine_v2.docking import r7_selection_rules as rules
from tools.r7 import derive_selection_rules as derive
from tools.r7 import run_coordinate_correspondence as runner
from tools.r7 import verify_rev7_contract as v7
from tools.r7 import verify_rev7_control as control

ROOT = Path(__file__).resolve().parents[2]


def _inputs(tmp_path: Path, **kwargs) -> dict:
    return control._build_inputs(tmp_path / "inputs", **kwargs)


def _write_pins(path: Path, pins: dict) -> Path:
    path.write_text(json.dumps(pins, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _tampered_copy(tmp_path: Path, rows: list[dict], **changes) -> Path:
    changed = [dict(row) for row in rows]
    changed[0].update(changes)
    path = tmp_path / "tampered.rows.tsv"
    control._write_rows(path, changed)
    return path


# --------------------------------------------------------------------
# constants / --preflight-only
# --------------------------------------------------------------------
def test_rev7_control_contract_ids_columns_and_defaults():
    assert runner.RUN_CONTRACT == "r7-1b7-run/3.1.0"
    assert runner.COMPLEX_CONTRACT == "r7-1b7-correspondence/1.0.0"
    assert runner.SELECTION_CONTRACT == "r7-1b7-selection-rules/1.0.0"
    assert runner.FRAME_EVIDENCE_CONTRACT == "r7-1b6-frame-evidence/1.0.0"
    assert runner.COMPLEX_FREEZE_CONTRACT == "r7-1a3b-correspondence/1.0.0"
    assert runner.COUNTER_CONTRACT == "r7-1b8-enumeration-counters/1.0.0"
    assert runner.DEFAULT_BUDGET_SECONDS == 900.0
    assert runner.PER_FILE_TIMEOUT_S == 30.0
    # REV8: the 35 REV7 columns are preserved as a prefix, followed by the
    # five enumeration-accounting columns.
    assert len(runner.ROW_COLUMNS) == 40
    assert runner.ROW_COLUMNS[:-5] == runner.LEGACY_ROW_COLUMNS
    assert runner.LEGACY_ROW_COLUMNS[-1] == "eligibility"
    assert runner.ROW_COLUMNS[-5:] == contract.COUNTER_COLUMNS
    assert runner.ROW_COLUMNS[-1] == "rmsd_evaluated_count"
    assert runner.RUN_ARTIFACT_SUFFIXES == (
        ".claim", ".json", ".rows.tsv", ".preflight.json", ".preflight-failure.json",
    )
    assert runner.PREFLIGHT_RESULT_SUFFIX == ".preflight.json"
    assert runner.PREFLIGHT_FAILURE_SUFFIX == ".preflight-failure.json"


def test_preflight_only_reports_three_contracts_and_failure(monkeypatch):
    calls = {}

    def fake_preflight(manifest, freeze, user_site, *, expected_manifest_sha=None):
        calls["args"] = (manifest, freeze, user_site, expected_manifest_sha)
        return {
            "identity": {"inspector_sha256": "d" * 64},
            "complexes": 5,
            "complex_freeze_sha256": "a" * 64,
            "approved_freeze_sha256": "a" * 64,
            "approved_targets": ["1gpk", "2xb8", "3b27", "3uo4", "4ivc"],
            "frame_evidence_contract": contract.FRAME_EVIDENCE_CONTRACT,
        }

    monkeypatch.setattr(runner, "preflight", fake_preflight)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = runner.main([
            "--manifest", "m", "--data-dir", "d", "--complex-freeze", "f",
            "--out-dir", "o", "--user-site", "u", "--preflight-only",
        ])
    payload = json.loads(buffer.getvalue())
    assert code == 0
    assert payload["status"] == "PREFLIGHT_OK"
    assert payload["contracts"] == {
        "run": "r7-1b7-run/3.1.0",
        "correspondence": "r7-1b7-correspondence/1.0.0",
        "selection": "r7-1b7-selection-rules/1.0.0",
        "complex_freeze": "r7-1a3b-correspondence/1.0.0",
        "frame_evidence": "r7-1b6-frame-evidence/1.0.0",
    }
    assert calls["args"][3] == runner.FROZEN_MANIFEST_SHA256

    def failing_preflight(*args, **kwargs):
        raise runner.PreflightError("bad freeze")

    monkeypatch.setattr(runner, "preflight", failing_preflight)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = runner.main([
            "--manifest", "m", "--data-dir", "d", "--complex-freeze", "f",
            "--out-dir", "o", "--user-site", "u", "--preflight-only",
        ])
    assert code == 2
    assert json.loads(buffer.getvalue())["status"] == "ABORTED_PREFLIGHT"


# --------------------------------------------------------------------
# P0-1 artifact protection / sidecars
# --------------------------------------------------------------------
@pytest.mark.parametrize("suffix", runner.RUN_ARTIFACT_SUFFIXES)
def test_run_id_existing_artifact_refused_before_validation(tmp_path, suffix):
    inputs = _inputs(tmp_path, row_targets=["1gpk"])
    inputs["out_dir"].mkdir(parents=True, exist_ok=True)
    original = inputs["freeze_path"].read_bytes()
    inputs["freeze_path"].write_text(inputs["freeze_path"].read_text() + " \n", encoding="utf-8")
    artifact = inputs["out_dir"] / f"run-{suffix}.x"
    artifact = inputs["out_dir"] / f"run-{suffix}{suffix}"
    # use a fixed run id, artifact named for that run id and this suffix
    run_id = "fixed"
    artifact = inputs["out_dir"] / f"run-{run_id}{suffix}"
    artifact.write_bytes(b"existing\n")
    loader = control._FakeLoader(inputs["meta"])
    with control._env(inputs):
        with pytest.raises(runner.ClaimError):
            runner.run_coordinate_batch(
                manifest_path=inputs["manifest_path"],
                data_dir=inputs["workdir"],
                out_dir=inputs["out_dir"],
                run_id=run_id,
                user_site="synthetic",
                complex_freeze_path=inputs["freeze_path"],
                expected_manifest_sha=inputs["manifest_sha256"],
                loader=loader,
            )
    assert loader.calls == []
    assert artifact.read_bytes() == b"existing\n"
    assert sorted(p.name for p in inputs["out_dir"].iterdir()) == [artifact.name]
    inputs["freeze_path"].write_bytes(original)


def test_preflight_failure_writes_only_failure_sidecar(tmp_path):
    inputs = _inputs(tmp_path, row_targets=["1gpk", "2xb8"])
    inputs["freeze_path"].write_text(inputs["freeze_path"].read_text() + " \n", encoding="utf-8")
    loader = control._FakeLoader(inputs["meta"])
    record = control._run_batch(inputs, run_id="bad", loader=loader)
    out = inputs["out_dir"]
    files = sorted(p.name for p in out.iterdir())
    sidecar = out / "run-bad.preflight-failure.json"
    doc = json.loads(sidecar.read_text())
    assert record["status"] == "ABORTED_PREFLIGHT"
    assert "complex freeze SHA256" in record["abort_reason"]
    assert files == ["run-bad.preflight-failure.json"]
    assert doc["status"] == "ABORTED_PREFLIGHT"
    assert doc["stage"] == "preflight"
    assert doc["contract"] == runner.RUN_CONTRACT
    assert doc["selection_contract"] == runner.SELECTION_CONTRACT
    assert doc["manifest_sha256"] == inputs["manifest_sha256"]
    assert doc["budget_seconds"] == 900.0
    assert loader.calls == []


def test_failed_preflight_run_id_still_refused_after_input_fixed(tmp_path):
    inputs = _inputs(tmp_path, row_targets=["1gpk"])
    original = inputs["freeze_path"].read_bytes()
    inputs["freeze_path"].write_text(inputs["freeze_path"].read_text() + " \n", encoding="utf-8")
    assert control._run_batch(inputs, run_id="fail-once")["status"] == "ABORTED_PREFLIGHT"
    sidecar = inputs["out_dir"] / "run-fail-once.preflight-failure.json"
    before = sidecar.read_bytes()
    inputs["freeze_path"].write_bytes(original)
    loader = control._FakeLoader(inputs["meta"])
    with control._env(inputs):
        with pytest.raises(runner.ClaimError):
            runner.run_coordinate_batch(
                manifest_path=inputs["manifest_path"],
                data_dir=inputs["workdir"],
                out_dir=inputs["out_dir"],
                run_id="fail-once",
                user_site="synthetic",
                complex_freeze_path=inputs["freeze_path"],
                expected_manifest_sha=inputs["manifest_sha256"],
                loader=loader,
            )
    assert sidecar.read_bytes() == before
    assert loader.calls == []
    assert sorted(p.name for p in inputs["out_dir"].iterdir()) == [sidecar.name]


def test_success_writes_preflight_sidecar_before_claim(tmp_path):
    inputs = _inputs(tmp_path, row_targets=["1gpk"], out_dir=tmp_path / "out")
    loader = control._FakeLoader(inputs["meta"])
    observed = {}
    original_claim = runner.claim_run

    def wrapped(out_dir, run_id):
        directory = Path(out_dir)
        observed["preflight"] = (directory / f"run-{run_id}.preflight.json").exists()
        observed["claim"] = (directory / f"run-{run_id}.claim").exists()
        return original_claim(out_dir, run_id)

    with control._env(inputs), v7._patched(runner, claim_run=wrapped):
        record = runner.run_coordinate_batch(
            manifest_path=inputs["manifest_path"],
            data_dir=inputs["workdir"],
            out_dir=inputs["out_dir"],
            run_id="ordered",
            user_site="synthetic",
            complex_freeze_path=inputs["freeze_path"],
            expected_manifest_sha=inputs["manifest_sha256"],
            loader=loader,
        )
    preflight_doc = json.loads(
        (inputs["out_dir"] / "run-ordered.preflight.json").read_text()
    )
    assert record["status"] == "COMPLETED"
    assert observed == {"preflight": True, "claim": False}
    assert record["preflight_result"] == "run-ordered.preflight.json"
    assert preflight_doc["status"] == "PREFLIGHT_OK"
    assert preflight_doc["contract"] == runner.RUN_CONTRACT
    assert preflight_doc["selection_contract"] == runner.SELECTION_CONTRACT
    assert preflight_doc["total_rows"] == 1
    assert preflight_doc["run_id"] == "ordered"
    assert record["budget_seconds"] == 900.0
    assert record["eligibility"] == {"PRIMARY": 1}
    assert record["denominator"]["ok"] is True
    assert record["denominator"]["accounted_rows"] == 1


def test_completed_run_id_reuse_refused_unchanged(tmp_path):
    inputs = _inputs(tmp_path, row_targets=["1gpk", "2xb8"])
    assert control._run_batch(inputs, run_id="once")["status"] == "COMPLETED"
    before = {p.name: p.read_bytes() for p in inputs["out_dir"].iterdir()}
    loader = control._FakeLoader(inputs["meta"])
    with control._env(inputs):
        with pytest.raises(runner.ClaimError):
            runner.run_coordinate_batch(
                manifest_path=inputs["manifest_path"],
                data_dir=inputs["workdir"],
                out_dir=inputs["out_dir"],
                run_id="once",
                user_site="synthetic",
                complex_freeze_path=inputs["freeze_path"],
                expected_manifest_sha=inputs["manifest_sha256"],
                loader=loader,
            )
    after = {p.name: p.read_bytes() for p in inputs["out_dir"].iterdir()}
    assert loader.calls == []
    assert before == after


def test_preflight_sidecar_writers_never_overwrite(tmp_path):
    directory = tmp_path / "sidecars"
    directory.mkdir()
    result = directory / "run-x.preflight.json"
    result.write_text("old-result\n")
    with pytest.raises(runner.ClaimError):
        runner._write_preflight_result(directory, "x", {"new": True})
    failure = directory / "run-x.preflight-failure.json"
    failure.write_text("old-failure\n")
    runner._write_preflight_failure(directory, "x", {"new": True})
    assert result.read_text() == "old-result\n"
    assert failure.read_text() == "old-failure\n"


# --------------------------------------------------------------------
# TSV contract
# --------------------------------------------------------------------
def test_tsv_escape_roundtrip_and_strict_reader(tmp_path):
    original = "a\tb\nc\rd\\e; trailing\\"
    escaped = runner.escape_tsv_cell(original)
    assert "\t" not in escaped and "\n" not in escaped and "\r" not in escaped
    assert escaped != original
    assert runner.unescape_tsv_cell(escaped) == original
    assert runner.escape_tsv_cell("plain") == "plain"
    assert runner.unescape_tsv_cell("a\\nb\\tc\\rd\\\\e") == "a\nb\tc\rd\\e"
    for malformed in ("bad\\x", "trailing\\"):
        with pytest.raises(ValueError):
            runner.unescape_tsv_cell(malformed)

    path = tmp_path / "rows.tsv"
    row = control._synthetic_row({
        "target": "1gpk", "file": "f1", "role": "numbered_candidate",
        "status": "FAILED", "detail": "bad\tformat\nline\\end",
    })
    control._write_rows(path, [row])
    raw = path.read_text()
    lines = raw.splitlines()
    assert len(lines) == 2
    assert all(len(line.split("\t")) == len(runner.ROW_COLUMNS) for line in lines)
    assert runner.load_rows_tsv(path)[0]["detail"] == "bad\tformat\nline\\end"

    header = "\t".join(runner.ROW_COLUMNS)
    bad_texts = {
        "wrong-header": "a\tb\n",
        "wrong-fields": header + "\n" + "\t".join(["x"] * 39) + "\n",
        "bad-escape": header + "\n" + "\t".join(["bad\\x"] + [""] * 39) + "\n",
        "empty": "",
    }
    for label, text in bad_texts.items():
        bad = tmp_path / f"{label}.tsv"
        bad.write_text(text)
        with pytest.raises(ValueError):
            runner.load_rows_tsv(bad)


def test_make_failure_row_full_contract_and_alias():
    expected = {
        "FAILED": "EXCLUDED_MISSING_CORRESPONDENCE_STATUS",
        "FORMAT_MISMATCH": "EXCLUDED_FORMAT_MISMATCH",
        "NOT_RUN": "EXCLUDED_NOT_RUN",
    }
    for status, eligibility in expected.items():
        row = runner.make_failure_row("1gpk", "f.pkl", "numbered_candidate", status, "d\tx")
        assert tuple(row) == runner.ROW_COLUMNS
        assert len(row) == 40
        # REV8: a failure row never invents enumeration counters.
        assert all(row[column] == "" for column in contract.COUNTER_COLUMNS)
        assert row["status"] == status
        assert row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
        assert row["eligibility"] == eligibility
        assert row["detail"] == "d\tx"
        assert row["correspondence_status"] == ""
    alias = runner.make_failure_row("1gpk", "a.pkl", "ligand_alias", "NOT_RUN", "a")
    assert alias["eligibility"] == "EXCLUDED_REFERENCE_ALIAS"
    assert alias["role"] == "ligand_alias"


# --------------------------------------------------------------------
# batch failure rows / budgets / interruption / 370-row round trip
# --------------------------------------------------------------------
def test_batch_failure_rows_contract_and_counts(tmp_path):
    inputs = _inputs(
        tmp_path, targets=("1gpk", "2xb8", "3b27"),
        row_targets=["1gpk", "1gpk", "1gpk", "2xb8", "2xb8", "3b27"],
    )
    names = [row.file_name for row in inputs["rows"]]
    plan = {
        names[1]: runner.PayloadFormatMismatchError("bad\tformat\nline\\x"),
        names[3]: RuntimeError("boom\tbad\nline\\"),
        names[5]: runner.IsolatedPickleError("corrupt payload"),
    }
    loader = control._FakeLoader(inputs["meta"], plan)
    record = control._run_batch(inputs, run_id="mixed", loader=loader)
    rows_path = inputs["out_dir"] / "run-mixed.rows.tsv"
    raw_lines = rows_path.read_text().splitlines()
    rows = runner.load_rows_tsv(rows_path)
    assert len(raw_lines) == 7
    assert all(len(line.split("\t")) == 40 for line in raw_lines)
    assert [row["status"] for row in rows] == [
        "PASS", "FORMAT_MISMATCH", "NOT_RUN", "FAILED", "PASS", "FAILED",
    ]
    assert rows[1]["detail"] == "bad\tformat\nline\\x"
    assert rows[3]["detail"] == "RuntimeError: boom\tbad\nline\\"
    expected_eligibility = [
        "PRIMARY", "EXCLUDED_FORMAT_MISMATCH", "EXCLUDED_NOT_RUN",
        "EXCLUDED_MISSING_CORRESPONDENCE_STATUS", "PRIMARY",
        "EXCLUDED_MISSING_CORRESPONDENCE_STATUS",
    ]
    assert [row["eligibility"] for row in rows] == expected_eligibility
    assert all(row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT for row in rows)
    assert all(len(row) == 40 for row in rows)
    assert record["status"] == "COMPLETED_WITH_FAILURES"
    assert (record["pass"], record["failed"], record["format_mismatch"], record["not_run"]) == (2, 2, 1, 1)
    assert record["eligibility"] == {
        "PRIMARY": 2, "EXCLUDED_FORMAT_MISMATCH": 1, "EXCLUDED_NOT_RUN": 1,
        "EXCLUDED_MISSING_CORRESPONDENCE_STATUS": 2,
    }
    assert record["denominator"]["ok"] is True
    assert record["denominator"]["accounted_rows"] == 6


def test_batch_missing_input_integrity_keeps_contract(tmp_path):
    inputs = _inputs(tmp_path, targets=("1gpk", "2xb8"), row_targets=["1gpk", "1gpk", "2xb8"])
    names = [row.file_name for row in inputs["rows"]]
    loader = control._FakeLoader(inputs["meta"], {names[1]: FileNotFoundError("gone.pkl")})
    record = control._run_batch(inputs, run_id="integrity", loader=loader)
    rows = runner.load_rows_tsv(inputs["out_dir"] / "run-integrity.rows.tsv")
    assert record["status"] == "ABORTED_INTEGRITY"
    assert [row["status"] for row in rows] == ["PASS", "FAILED", "NOT_RUN"]
    assert rows[1]["detail"].startswith("missing input:")
    assert rows[1]["eligibility"] == "EXCLUDED_MISSING_CORRESPONDENCE_STATUS"
    assert rows[2]["eligibility"] == "EXCLUDED_NOT_RUN"
    assert all(row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT for row in rows)
    assert record["denominator"]["ok"] is True
    assert record["denominator"]["accounted_rows"] == 3


def test_batch_budget_exhaustion_marks_all_not_run(tmp_path):
    inputs = _inputs(tmp_path, targets=("1gpk", "2xb8"), row_targets=["1gpk", "1gpk", "2xb8"])
    clock = control._Clock([0.0, 10.0], default=10.0)
    loader = control._FakeLoader(inputs["meta"])
    record = control._run_batch(
        inputs, run_id="budget", loader=loader, budget_seconds=5.0, clock=clock
    )
    rows = runner.load_rows_tsv(inputs["out_dir"] / "run-budget.rows.tsv")
    assert record["status"] == "ABORTED_BUDGET"
    assert loader.calls == []
    assert [row["status"] for row in rows] == ["NOT_RUN", "NOT_RUN", "NOT_RUN"]
    for row in rows:
        assert row["detail"] == "budget exhausted"
        assert row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
        assert row["eligibility"] == "EXCLUDED_NOT_RUN"
        assert len(row) == 40
    assert record["not_run"] == 3
    assert record["denominator"]["ok"] is True
    assert record["denominator"]["accounted_rows"] == 3


def test_batch_remaining_time_timeout_is_budget_abort(tmp_path):
    inputs = _inputs(tmp_path, targets=("1gpk", "2xb8"), row_targets=["1gpk", "2xb8"])
    names = [row.file_name for row in inputs["rows"]]
    clock = control._Clock([0.0, 1.0], default=2.0)
    loader = control._FakeLoader(
        inputs["meta"],
        {names[0]: runner.IsolatedPickleError("isolated child timed out after 29.0s")},
    )
    record = control._run_batch(
        inputs, run_id="timeout", loader=loader, budget_seconds=30.0, clock=clock
    )
    rows = runner.load_rows_tsv(inputs["out_dir"] / "run-timeout.rows.tsv")
    assert record["status"] == "ABORTED_BUDGET"
    assert "remaining-time timeout" in record["abort_reason"]
    assert [row["status"] for row in rows] == ["NOT_RUN", "NOT_RUN"]
    assert all(
        row["eligibility"] == "EXCLUDED_NOT_RUN"
        and row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
        for row in rows
    )
    assert record["denominator"]["ok"] is True


def test_batch_keyboard_interrupt_preserves_partial_and_refuses_retry(tmp_path):
    inputs = _inputs(tmp_path, row_targets=["1gpk", "1gpk", "1gpk"])
    names = [row.file_name for row in inputs["rows"]]
    loader = control._FakeLoader(inputs["meta"], {names[1]: KeyboardInterrupt()})
    with control._env(inputs):
        with pytest.raises(KeyboardInterrupt):
            runner.run_coordinate_batch(
                manifest_path=inputs["manifest_path"],
                data_dir=inputs["workdir"],
                out_dir=inputs["out_dir"],
                run_id="interrupted",
                user_site="synthetic",
                complex_freeze_path=inputs["freeze_path"],
                expected_manifest_sha=inputs["manifest_sha256"],
                loader=loader,
            )
    out = inputs["out_dir"]
    files = sorted(p.name for p in out.iterdir())
    rows = runner.load_rows_tsv(out / "run-interrupted.rows.tsv")
    record = json.loads((out / "run-interrupted.json").read_text())
    assert record["status"] == "RUNNING"
    assert len(rows) == 1
    assert rows[0]["status"] == "PASS"
    assert rows[0]["eligibility"] == "PRIMARY"
    assert "run-interrupted.claim" in files
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    retry_loader = control._FakeLoader(inputs["meta"])
    with control._env(inputs):
        with pytest.raises(runner.ClaimError):
            runner.run_coordinate_batch(
                manifest_path=inputs["manifest_path"],
                data_dir=inputs["workdir"],
                out_dir=out,
                run_id="interrupted",
                user_site="synthetic",
                complex_freeze_path=inputs["freeze_path"],
                expected_manifest_sha=inputs["manifest_sha256"],
                loader=retry_loader,
            )
    after = {p.name: p.read_bytes() for p in out.iterdir()}
    assert retry_loader.calls == []
    assert before == after


def test_batch_370_rows_roundtrip(tmp_path):
    targets = ("1gpk", "2xb8", "3b27", "3uo4", "4ivc")
    row_targets = [targets[index % len(targets)] for index in range(370)]
    inputs = _inputs(tmp_path, targets=targets, row_targets=row_targets)
    loader = control._FakeLoader(inputs["meta"])
    record = control._run_batch(inputs, run_id="full370", loader=loader)
    rows_path = inputs["out_dir"] / "run-full370.rows.tsv"
    raw_lines = rows_path.read_text().splitlines()
    rows = runner.load_rows_tsv(rows_path)
    assert len(raw_lines) == 371
    assert all(len(line.split("\t")) == 40 for line in raw_lines)
    assert len(rows) == 370
    assert all(
        row["status"] == "PASS"
        and row["eligibility"] == "PRIMARY"
        and row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
        for row in rows
    )
    assert record["status"] == "COMPLETED"
    assert record["total_rows"] == 370
    assert record["pass"] == 370
    assert record["eligibility"] == {"PRIMARY": 370}
    assert record["denominator"]["ok"] is True
    assert record["denominator"]["accounted_rows"] == 370


# --------------------------------------------------------------------
# P0-2 derive selection rules
# --------------------------------------------------------------------
def _batch_rows(tmp_path, *, targets=("1gpk",), row_targets=None, run_id="base"):
    inputs = _inputs(tmp_path, targets=targets, row_targets=row_targets or list(targets))
    loader = control._FakeLoader(inputs["meta"])
    record = control._run_batch(inputs, run_id=run_id, loader=loader)
    rows_path = inputs["out_dir"] / f"run-{run_id}.rows.tsv"
    result_path = inputs["out_dir"] / f"run-{run_id}.json"
    return inputs, record, rows_path, result_path


def _derive_main(args: list[str]) -> tuple[int, str]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = derive.main(args)
    return code, buffer.getvalue()


def test_derive_real_matches_runner_and_writes_population(tmp_path):
    inputs, record, rows_path, result_path = _batch_rows(
        tmp_path, targets=("1gpk", "2xb8"), row_targets=["1gpk", "2xb8", "1gpk"]
    )
    pins_path = _write_pins(tmp_path / "pins.json", inputs["pins"])
    out = tmp_path / "derive"
    code, stdout = _derive_main([
        "--rows", str(rows_path), "--out-dir", str(out), "--mode", "real",
        "--approved-pins", str(pins_path), "--result-json", str(result_path),
    ])
    summary = json.loads((out / "summary.json").read_text())
    assert record["status"] == "COMPLETED"
    assert code == 0
    assert '"status": "OK"' in stdout
    assert summary["mode"] == "real"
    assert summary["approved_pins"]["applied"] is True
    assert summary["approved_pins"]["source"] == "file"
    assert summary["runner_record"]["provided"] is True
    assert summary["runner_record"]["ok"] is True
    assert summary["eligibility_counts"] == {"PRIMARY": 3}
    assert summary["denominator"]["ok"] is True
    assert not (out / "mismatch.json").exists()
    assert (out / "eligibility.rows.tsv").exists()
    assert (out / "summary.md").exists()
    assert (out / "legacy-audit.json").exists()


def test_derive_real_default_pins_reject_synthetic_runner(tmp_path):
    inputs, _, rows_path, result_path = _batch_rows(tmp_path, row_targets=["1gpk"])
    out = tmp_path / "derive"
    code, stdout = _derive_main([
        "--rows", str(rows_path), "--out-dir", str(out), "--mode", "real",
        "--result-json", str(result_path),
    ])
    mismatch = json.loads((out / "mismatch.json").read_text())
    kinds = {item["kind"] for item in mismatch["mismatches"]}
    assert code == derive.MISMATCH_EXIT
    assert "eligibility_mismatch" in kinds
    assert "MISMATCH" in stdout
    assert sorted(p.name for p in out.iterdir()) == ["mismatch.json"]
    assert not (out / "eligibility.rows.tsv").exists()
    assert not (out / "summary.json").exists()


@pytest.mark.parametrize(
    ("changes", "expected_kind"),
    [
        ({"eligibility": "LEGACY_DIAGNOSTIC"}, "eligibility_mismatch"),
        ({"metric_contract": "r7-1b6-correspondence/1.0.0"}, "metric_contract_mismatch"),
        ({"correspondence_status": "AMBIGUOUS"}, "eligibility_mismatch"),
        ({"frame_evidence_contract": "r7-1b5-frame-evidence/9.9.9"}, "frame_evidence_contract_mismatch"),
    ],
)
def test_derive_real_refuses_tampered_columns(tmp_path, changes, expected_kind):
    inputs, _, rows_path, result_path = _batch_rows(tmp_path, row_targets=["1gpk"])
    rows = runner.load_rows_tsv(rows_path)
    tampered = _tampered_copy(tmp_path, rows, **changes)
    pins_path = _write_pins(tmp_path / "pins.json", inputs["pins"])
    out = tmp_path / "derive"
    code, _ = _derive_main([
        "--rows", str(tampered), "--out-dir", str(out), "--mode", "real",
        "--approved-pins", str(pins_path), "--result-json", str(result_path),
    ])
    mismatch = json.loads((out / "mismatch.json").read_text())
    kinds = {item["kind"] for item in mismatch["mismatches"]}
    assert code == derive.MISMATCH_EXIT
    assert expected_kind in kinds
    assert sorted(p.name for p in out.iterdir()) == ["mismatch.json"]


def test_derive_real_refuses_result_json_mismatch_and_malformed_pins(tmp_path):
    inputs, _, rows_path, result_path = _batch_rows(tmp_path, row_targets=["1gpk"])
    pins_path = _write_pins(tmp_path / "pins.json", inputs["pins"])
    result = json.loads(result_path.read_text())
    result["total_rows"] = 999
    bad_result = tmp_path / "bad-result.json"
    bad_result.write_text(json.dumps(result, indent=2) + "\n")
    out = tmp_path / "derive-result"
    code, _ = _derive_main([
        "--rows", str(rows_path), "--out-dir", str(out), "--mode", "real",
        "--approved-pins", str(pins_path), "--result-json", str(bad_result),
    ])
    kinds = {item["kind"] for item in json.loads((out / "mismatch.json").read_text())["mismatches"]}
    assert code == derive.MISMATCH_EXIT
    assert "result_json_total_rows" in kinds
    assert sorted(p.name for p in out.iterdir()) == ["mismatch.json"]

    bad_pins = dict(inputs["pins"])
    bad_pins.pop("freeze_sha256")
    bad_pins_path = _write_pins(tmp_path / "bad-pins.json", bad_pins)
    out2 = tmp_path / "derive-pins"
    code2, _ = _derive_main([
        "--rows", str(rows_path), "--out-dir", str(out2), "--mode", "real",
        "--approved-pins", str(bad_pins_path),
    ])
    kinds2 = {item["kind"] for item in json.loads((out2 / "mismatch.json").read_text())["mismatches"]}
    assert code2 == derive.MISMATCH_EXIT
    assert "approved_pins_invalid" in kinds2
    assert sorted(p.name for p in out2.iterdir()) == ["mismatch.json"]


def test_derive_modes_are_separate_and_unpinned(tmp_path):
    # legacy rows: old correspondence contract, recorded eligibility blank
    legacy_rows = [
        control._synthetic_row({
            "target": "1gpk", "file": f"legacy-{i}", "role": "numbered_candidate",
            "status": "PASS", "metric_contract": "r7-1b6-correspondence/1.0.0",
            "correspondence_status": "UNIQUE_MAPPING", "eligibility": "",
        })
        for i in range(2)
    ]
    legacy_path = tmp_path / "legacy.rows.tsv"
    control._write_rows(legacy_path, legacy_rows)
    legacy_out = tmp_path / "legacy-out"
    code, _ = _derive_main([
        "--rows", str(legacy_path), "--out-dir", str(legacy_out), "--mode", "legacy",
    ])
    legacy_summary = json.loads((legacy_out / "summary.json").read_text())
    assert code == 0
    assert legacy_summary["mode"] == "legacy"
    assert legacy_summary["approved_pins"]["applied"] is False
    assert legacy_summary["legacy_diagnostic"] == 2
    assert legacy_summary["eligibility_counts"] == {"LEGACY_DIAGNOSTIC": 2}
    assert legacy_summary["denominator"]["ok"] is True

    # synthetic row: valid synthetic frame evidence, unpinned PRIMARY
    synthetic = control._synthetic_row({
        "target": "1gpk", "file": "synthetic-0", "role": "numbered_candidate",
        "status": "PASS", "metric_contract": rules.CORRESPONDENCE_CONTRACT,
        "correspondence_status": "UNIQUE_MAPPING",
        "reference_frame_status": contract.SHARED_COMPLEX_FRAME, "eligibility": "",
    })
    synthetic.update(v7._synthetic_evidence("fixture-control"))
    synthetic_path = tmp_path / "synthetic.rows.tsv"
    control._write_rows(synthetic_path, [synthetic])
    synthetic_out = tmp_path / "synthetic-out"
    code, _ = _derive_main([
        "--rows", str(synthetic_path), "--out-dir", str(synthetic_out), "--mode", "synthetic",
    ])
    summary = json.loads((synthetic_out / "summary.json").read_text())
    assert code == 0
    assert summary["mode"] == "synthetic"
    assert summary["approved_pins"]["applied"] is False
    assert summary["primary"] == 1
    assert summary["eligibility_counts"] == {"PRIMARY": 1}
    assert summary["denominator"]["ok"] is True

    # real mode with pins refuses unpinned synthetic PRIMARY rows
    pins_path = _write_pins(tmp_path / "pins.json", {
        "complex_sha256_by_target": {"1gpk": "1" * 64},
        "freeze_sha256": "2" * 64,
        "frame_evidence_contract": contract.FRAME_EVIDENCE_CONTRACT,
        "required_kind": contract.FRAME_KIND_FROZEN_COMPLEX,
    })
    real_out = tmp_path / "real-out"
    code, _ = _derive_main([
        "--rows", str(synthetic_path), "--out-dir", str(real_out), "--mode", "real",
        "--approved-pins", str(pins_path),
    ])
    assert code == derive.MISMATCH_EXIT
    assert sorted(p.name for p in real_out.iterdir()) == ["mismatch.json"]
    # legacy/synthetic modes reject --approved-pins / --result-json
    with pytest.raises(SystemExit):
        derive.main([
            "--rows", str(legacy_path), "--out-dir", str(tmp_path / "bad-mode"),
            "--mode", "legacy", "--approved-pins", str(pins_path),
        ])
    with pytest.raises(SystemExit):
        derive.main([
            "--rows", str(legacy_path), "--out-dir", str(tmp_path / "bad-mode2"),
            "--mode", "synthetic", "--result-json", str(tmp_path / "x.json"),
        ])


def test_denominator_identity_rejects_unknown_short_and_negative():
    good = rules.eligibility_denominator({"PRIMARY": 2, "EXCLUDED_NOT_RUN": 1}, 3)
    unknown = rules.eligibility_denominator({"PRIMARY": 1, "MYSTERY": 1}, 2)
    short = rules.eligibility_denominator({"PRIMARY": 1}, 2)
    negative = rules.eligibility_denominator({"PRIMARY": -1}, 0)
    non_int = rules.eligibility_denominator({"PRIMARY": True}, 1)
    assert good["ok"] is True and good["accounted_rows"] == 3
    assert good["unaccounted_rows"] == 0
    assert unknown["ok"] is False
    assert "MYSTERY" in unknown["unexpected_eligibilities"]
    assert short["ok"] is False and short["unaccounted_rows"] == 1
    assert negative["ok"] is False and negative["negative_counts"] == ["PRIMARY"]
    assert non_int["ok"] is False
    assert set(rules.COUNTED_ELIGIBILITIES) | set(rules.EXCLUDED_ELIGIBILITIES)
    assert set(rules.COUNTED_ELIGIBILITIES).isdisjoint(rules.EXCLUDED_ELIGIBILITIES)

    rows = [
        control._synthetic_row({
            "target": "1gpk", "file": f"d-{i}", "role": "numbered_candidate",
            "status": "PASS", "metric_contract": rules.CORRESPONDENCE_CONTRACT,
            "correspondence_status": "UNIQUE_MAPPING",
        })
        for i in range(2)
    ]
    _, summary = rules.evaluate_rows(rows)
    assert summary.eligibility_counts() == {"EXCLUDED_REFERENCE_FRAME_EVIDENCE": 2}
    assert summary.denominator()["ok"] is True
    assert "eligibility_counts" in summary.as_dict()
    assert "denominator" in summary.as_dict()


# --------------------------------------------------------------------
# static verification tool / docs
# --------------------------------------------------------------------
def test_control_verification_tool_verifies_all_cases(tmp_path):
    out = tmp_path / "evidence"
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = control.main(["--out-dir", str(out)])
    payload = json.loads((out / "verification.json").read_text())
    assert code == 0
    assert payload["verdict"] == "VERIFIED"
    assert payload["summary"]["total"] == payload["summary"]["passed"] >= 20
    names = {case["case"] for case in payload["cases"]}
    assert {
        "preflight-failure-only-sidecar",
        "run-id-reuse-blocks-all-artifacts",
        "completed-run-reuse-untouched",
        "preflight-result-before-claim",
        "tsv-escape-roundtrip",
        "batch-370-row-roundtrip",
        "batch-interruption-preserves-partial-and-refuses-retry",
        "derive-real-mode-matches-runner",
        "derive-real-default-pins-reject-synthetic-runner",
        "derive-real-detects-tampered-eligibility",
        "denominator-identity-rejects-gaps-unknown-negative",
    } <= names
    assert payload["runner_contract"] == "r7-1b7-run/3.1.0"
    assert payload["selection_contract"] == "r7-1b7-selection-rules/1.0.0"
    assert payload["correspondence_contract"] == "r7-1b7-correspondence/1.0.0"
    assert payload["default_budget_seconds"] == 900.0
    assert payload["frozen_manifest_sha256"] == (
        "182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c"
    )
    md = (out / "verification.md").read_text()
    assert "VERIFIED" in md
    assert "r7-1b7-execution-control-verification/1.0.0" in md


def test_docs_state_rev7_execution_control_contract():
    contract_doc = (ROOT / "docs/r7/R7-1B-REV7-CONTRACT.md").read_text(encoding="utf-8")
    request_doc = (ROOT / "docs/r7/R7-1A3B-REV7-EXECUTION-REQUEST.md").read_text(
        encoding="utf-8"
    )
    for needle in (
        "r7-1b7-run/3.1.0", "r7-1b7-execution-control-verification/1.0.0",
        "preflight-failure", "denominator", "--mode real", "900",
    ):
        assert needle in contract_doc
    for needle in (
        "r7-1b7-run/3.1.0", "--budget-seconds 900", "--preflight-only",
        "preflight-failure", "run-id", "--mode real", "--result-json",
        "denominator", "182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c",
    ):
        assert needle in request_doc
    assert "r7-1b7-run/3.0.0" not in contract_doc
    assert "r7-1b7-run/3.0.0" not in request_doc
