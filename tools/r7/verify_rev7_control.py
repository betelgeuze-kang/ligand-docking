#!/usr/bin/env python3
"""Static verification of the R7-1B REV7 execution-control contracts.

Synthetic fixtures only: no real CASF input is loaded, no pickle is
deserialised, no scorer/minimisation/docking runs. Verifies:

* P0-1: successful preflight is recorded in a per-run sidecar before the
  single-use claim; failed preflight writes only a ``.preflight-failure.json``
  sidecar and no result/claim/rows files; an existing artifact for a run id
  refuses reuse before any validation, loader call or write; existing files
  are never overwritten;
* P0-2: ``derive_selection_rules --mode real`` recomputes with the approved
  frozen-complex pins, compares every row's eligibility and contract columns
  with the runner output, checks the result JSON summary, and refuses to write
  population outputs on mismatch; legacy/synthetic modes are separate and
  never apply real pins;
* P1: every failure row (budget exhausted, NOT_RUN, FORMAT_MISMATCH, FAILED)
  carries the full 35-column contract including ``metric_contract`` and
  ``eligibility``; TSV cells are escaped so one row is always one line;
* batch control: 370-row synthetic reload, KeyboardInterrupt interruption
  leaves claim + partial rows and retry is refused unchanged, remaining-time
  timeout aborts as budget exhaustion, failure rows and denominator accounting
  identify exactly once.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import io
import json
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract  # noqa: E402
from betelgeuze_engine_v2.docking import r7_selection_rules as rules  # noqa: E402
from tools.r7 import derive_selection_rules as derive  # noqa: E402
from tools.r7 import run_coordinate_correspondence as runner  # noqa: E402
from tools.r7 import verify_rev7_contract as v7  # noqa: E402

VERIFICATION_CONTRACT = "r7-1b7-execution-control-verification/1.0.0"
DEFAULT_OUT_DIR = ROOT / "r7-evidence" / "r7-1b7-exec"
MANIFEST_SHA256 = "182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _build_inputs(
    workdir: Path,
    *,
    targets: tuple[str, ...] | None = None,
    row_targets: list[str] | None = None,
    roles: list[str] | None = None,
    out_dir: Path | None = None,
) -> dict:
    workdir.mkdir(parents=True, exist_ok=True)
    elements, coords = v7._carboxylate(14, symmetric=False)
    pdb_text = v7._ligand_pdb(elements, coords) + v7._protein_pdb(elements, coords)
    if row_targets is None:
        row_targets = list(targets or ("1gpk",))
    if targets is None:
        targets = tuple(dict.fromkeys(row_targets))
    if roles is None:
        roles = ["numbered_candidate"] * len(row_targets)
    complex_sha: dict[str, str] = {}
    artifacts: dict[str, dict] = {}
    paths: dict[str, Path] = {}
    for target in targets:
        path = workdir / f"{target}_synthetic-complex.pdb"
        path.write_text(pdb_text, encoding="utf-8")
        digest = _sha(path.read_bytes())
        complex_sha[target] = digest
        artifacts[str(path)] = {"sha256": digest, "bytes": path.stat().st_size}
        paths[target] = path
    freeze_path = workdir / "complex-freeze.json"
    freeze_bytes = (
        json.dumps(
            {"contract": "r7-1a3b-correspondence/1.0.0", "artifacts": artifacts},
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()
    freeze_path.write_bytes(freeze_bytes)
    freeze_sha = _sha(freeze_bytes)
    rows = [
        types.SimpleNamespace(
            target=target,
            file_name=f"{target}_ligand_{index}.pkl",
            role=roles[index] if index < len(roles) else "numbered_candidate",
            sha256=hashlib.sha256(f"{target}:{index}".encode()).hexdigest(),
        )
        for index, target in enumerate(row_targets)
    ]
    manifest_path = workdir / "manifest.tsv"
    manifest_path.write_text("synthetic manifest\n", encoding="utf-8")
    manifest_sha = _sha(manifest_path.read_bytes())
    pins = {
        "complex_sha256_by_target": dict(complex_sha),
        "freeze_sha256": freeze_sha,
        "frame_evidence_contract": contract.FRAME_EVIDENCE_CONTRACT,
        "required_kind": contract.FRAME_KIND_FROZEN_COMPLEX,
    }
    return {
        "workdir": workdir,
        "out_dir": out_dir or (workdir / "out"),
        "meta": v7._meta(elements, coords),
        "rows": rows,
        "targets": tuple(targets),
        "complex_sha256_by_target": complex_sha,
        "complex_paths": paths,
        "freeze_path": freeze_path,
        "freeze_sha256": freeze_sha,
        "manifest_path": manifest_path,
        "manifest_sha256": manifest_sha,
        "pins": pins,
    }


@contextlib.contextmanager
def _env(inputs: dict):
    approved_complex = inputs["complex_sha256_by_target"]
    approved_freeze = inputs["freeze_sha256"]
    pins = inputs["pins"]
    identity = v7._DummyIdentity()
    approved_runtime = {
        "rdkit_file": "synthetic-rdkit",
        "rdkit_sha256": "e" * 64,
        "rdkit_rdchem_file": "synthetic-rdchem",
        "rdkit_rdchem_sha256": "f" * 64,
    }
    with contextlib.ExitStack() as stack:
        stack.enter_context(
            v7._patched(
                runner,
                APPROVED_COMPLEX_SHA256=approved_complex,
                APPROVED_FREEZE_SHA256=approved_freeze,
                APPROVED_TARGETS=frozenset(approved_complex),
                APPROVED_FRAME_PINS=pins,
                EXPECTED_ROWS=len(inputs["rows"]),
                load_frozen_manifest=lambda path: tuple(inputs["rows"]),
                verify_default_identity=lambda: identity,
                assert_runtime_matches=lambda user_site: dict(approved_runtime),
                os_isolation_available=lambda: True,
                verify_coordinate_inspector_pin=lambda *a, **k: {
                    "inspector_path": str(runner.INSPECTOR_PATH),
                    "inspector_sha256": "d" * 64,
                },
            )
        )
        stack.enter_context(
            v7._patched(
                rules,
                APPROVED_COMPLEX_SHA256=approved_complex,
                APPROVED_FREEZE_SHA256=approved_freeze,
                APPROVED_TARGETS=frozenset(approved_complex),
                APPROVED_FRAME_PINS=pins,
            )
        )
        yield


class _FakeLoader:
    def __init__(self, meta: dict, plan: dict | None = None) -> None:
        self.meta = meta
        self.plan = plan or {}
        self.calls: list[tuple[str, float]] = []

    def __call__(self, path, *, expected_sha256, user_site, timeout_seconds):
        name = Path(path).name
        self.calls.append((name, timeout_seconds))
        action = self.plan.get(name)
        if action is None:
            return self.meta
        if callable(action):
            return action()
        raise action


class _Clock:
    def __init__(self, values, default: float = 10.0) -> None:
        self.values = list(values)
        self.default = default

    def __call__(self) -> float:
        if self.values:
            return self.values.pop(0)
        return self.default


def _rows_by_name(inputs: dict) -> dict[str, types.SimpleNamespace]:
    return {row.file_name: row for row in inputs["rows"]}


def _run_batch(inputs: dict, *, run_id: str, loader=None, **kwargs) -> dict:
    loader = loader or _FakeLoader(inputs["meta"])
    with _env(inputs):
        return runner.run_coordinate_batch(
            manifest_path=inputs["manifest_path"],
            data_dir=inputs["workdir"],
            out_dir=inputs["out_dir"],
            run_id=run_id,
            user_site="synthetic",
            complex_freeze_path=inputs["freeze_path"],
            expected_manifest_sha=inputs["manifest_sha256"],
            loader=loader,
            **kwargs,
        )


def _files(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.iterdir()) if directory.exists() else []


def _manifest_artifacts(directory: Path, run_id: str) -> list[str]:
    return sorted(_files(directory))


def _rows_file_ok(path: Path, expected_rows: int) -> tuple[bool, dict]:
    try:
        rows = runner.load_rows_tsv(path)
    except Exception as exc:  # noqa: BLE001
        return False, {"error": f"{type(exc).__name__}: {exc}"}
    raw_lines = path.read_text(encoding="utf-8").splitlines()
    info = {
        "rows": len(rows),
        "columns": len(runner.ROW_COLUMNS),
        "raw_lines": len(raw_lines),
        "header_fields": len(raw_lines[0].split("\t")) if raw_lines else 0,
    }
    ok = (
        len(rows) == expected_rows
        and len(raw_lines) == expected_rows + 1
        and all(len(line.split("\t")) == len(runner.ROW_COLUMNS) for line in raw_lines)
    )
    return ok, info


def _write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    writer = runner._RowWriter(path)
    try:
        for row in rows:
            writer.write(row)
    finally:
        writer.close()


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    return runner.load_rows_tsv(path)


def _write_pins(path: Path, pins: dict) -> Path:
    path.write_text(json.dumps(pins, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _synthetic_row(overrides: dict[str, str] | None = None) -> dict[str, str]:
    row = {column: "" for column in runner.ROW_COLUMNS}
    row.update(v7._base_row())
    row.update(overrides or {})
    return row


def _bounded_cases(root: Path) -> list[dict]:
    cases: list[dict] = []

    def run_case(name, description, callback, expected=""):
        try:
            passed, observed = callback()
        except Exception as exc:  # noqa: BLE001
            passed, observed = False, {"exception": f"{type(exc).__name__}: {exc}"}
        cases.append(v7._case(name, description, passed, observed, expected))

    # ------------------------------------------------------------------
    # P0-1 artifact protection / preflight sidecars
    # ------------------------------------------------------------------
    def preflight_failure_only_sidecar():
        base = root / "preflight-failure"
        inputs = _build_inputs(base / "inputs", row_targets=["1gpk", "2xb8"], out_dir=base / "out")
        loader = _FakeLoader(inputs["meta"])
        inputs["freeze_path"].write_text(
            inputs["freeze_path"].read_text() + " \n", encoding="utf-8"
        )
        record = _run_batch(inputs, run_id="bad-preflight", loader=loader)
        files = _files(inputs["out_dir"])
        sidecar = inputs["out_dir"] / "run-bad-preflight.preflight-failure.json"
        doc = json.loads(sidecar.read_text()) if sidecar.exists() else {}
        ok = (
            record["status"] == "ABORTED_PREFLIGHT"
            and "complex freeze SHA256" in str(record.get("abort_reason", ""))
            and files == ["run-bad-preflight.preflight-failure.json"]
            and doc.get("status") == "ABORTED_PREFLIGHT"
            and doc.get("stage") == "preflight"
            and doc.get("contract") == runner.RUN_CONTRACT
            and doc.get("selection_contract") == runner.SELECTION_CONTRACT
            and loader.calls == []
        )
        return ok, {"status": record["status"], "files": files, "calls": loader.calls}

    run_case(
        "preflight-failure-only-sidecar",
        "a failed preflight writes only a preflight-failure sidecar; no claim/result/rows and no loader call",
        preflight_failure_only_sidecar,
    )

    def reuse_guard_all_suffixes():
        results = {}
        for index, suffix in enumerate(runner.RUN_ARTIFACT_SUFFIXES):
            base = root / f"reuse-guard-{index}"
            inputs = _build_inputs(base / "inputs", row_targets=["1gpk"], out_dir=base / "out")
            inputs["out_dir"].mkdir(parents=True, exist_ok=True)
            run_id = f"guard-{index}"
            artifact = inputs["out_dir"] / f"run-{run_id}{suffix}"
            artifact.write_text(f"existing-{suffix}\n", encoding="utf-8")
            before = artifact.read_bytes()
            loader = _FakeLoader(inputs["meta"])
            raised = ""
            with _env(inputs):
                try:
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
                except runner.ClaimError as exc:
                    raised = str(exc)
            results[suffix] = {
                "raised": bool(raised),
                "calls": loader.calls,
                "files": _files(inputs["out_dir"]),
                "unchanged": artifact.read_bytes() == before,
            }
        ok = all(
            item["raised"]
            and not item["calls"]
            and item["files"] == [f"run-guard-{i}{suffix}"]
            and item["unchanged"]
            for i, (suffix, item) in enumerate(results.items())
        )
        return ok, results

    run_case(
        "run-id-reuse-blocks-all-artifacts",
        "any existing claim/result/rows/preflight artifact refuses the run id before validation, with no writes",
        reuse_guard_all_suffixes,
    )

    def completed_reuse_untouched():
        base = root / "reuse-completed"
        inputs = _build_inputs(base / "inputs", row_targets=["1gpk", "2xb8"], out_dir=base / "out")
        first_loader = _FakeLoader(inputs["meta"])
        record = _run_batch(inputs, run_id="once", loader=first_loader)
        before = {path.name: path.read_bytes() for path in inputs["out_dir"].iterdir()}
        second_loader = _FakeLoader(inputs["meta"])
        raised = ""
        with _env(inputs):
            try:
                runner.run_coordinate_batch(
                    manifest_path=inputs["manifest_path"],
                    data_dir=inputs["workdir"],
                    out_dir=inputs["out_dir"],
                    run_id="once",
                    user_site="synthetic",
                    complex_freeze_path=inputs["freeze_path"],
                    expected_manifest_sha=inputs["manifest_sha256"],
                    loader=second_loader,
                )
            except runner.ClaimError as exc:
                raised = str(exc)
        after = {path.name: path.read_bytes() for path in inputs["out_dir"].iterdir()}
        ok = (
            record["status"] == "COMPLETED"
            and bool(raised)
            and second_loader.calls == []
            and before == after
        )
        return ok, {
            "first_status": record["status"],
            "raised": bool(raised),
            "second_calls": second_loader.calls,
            "unchanged": before == after,
        }

    run_case(
        "completed-run-reuse-untouched",
        "a completed run id cannot be reused; all existing artifacts stay byte-identical and no loader runs",
        completed_reuse_untouched,
    )

    def failed_preflight_reuse_untouched():
        base = root / "reuse-failed-preflight"
        inputs = _build_inputs(base / "inputs", row_targets=["1gpk"], out_dir=base / "out")
        original = inputs["freeze_path"].read_bytes()
        inputs["freeze_path"].write_text(
            inputs["freeze_path"].read_text() + " \n", encoding="utf-8"
        )
        record = _run_batch(inputs, run_id="fail-once")
        sidecar = inputs["out_dir"] / "run-fail-once.preflight-failure.json"
        before = sidecar.read_bytes() if sidecar.exists() else b""
        inputs["freeze_path"].write_bytes(original)
        loader = _FakeLoader(inputs["meta"])
        raised = ""
        with _env(inputs):
            try:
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
            except runner.ClaimError as exc:
                raised = str(exc)
        after = sidecar.read_bytes() if sidecar.exists() else b""
        ok = (
            record["status"] == "ABORTED_PREFLIGHT"
            and bool(raised)
            and loader.calls == []
            and before == after
            and _files(inputs["out_dir"]) == ["run-fail-once.preflight-failure.json"]
        )
        return ok, {
            "status": record["status"],
            "raised": bool(raised),
            "files": _files(inputs["out_dir"]),
            "unchanged": before == after,
        }

    run_case(
        "failed-preflight-run-id-not-reusable",
        "an aborted preflight run id stays refused/unchanged even after the input is fixed",
        failed_preflight_reuse_untouched,
    )

    def preflight_result_before_claim():
        base = root / "preflight-before-claim"
        inputs = _build_inputs(base / "inputs", row_targets=["1gpk"], out_dir=base / "out")
        loader = _FakeLoader(inputs["meta"])
        observed = {}
        original_claim = runner.claim_run

        def wrapped_claim(out_dir, run_id):
            directory = Path(out_dir)
            observed["preflight_exists"] = (
                directory / f"run-{run_id}{runner.PREFLIGHT_RESULT_SUFFIX}"
            ).exists()
            observed["claim_exists"] = (directory / f"run-{run_id}.claim").exists()
            return original_claim(out_dir, run_id)

        with _env(inputs), v7._patched(runner, claim_run=wrapped_claim):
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
        ok = (
            record["status"] == "COMPLETED"
            and observed.get("preflight_exists") is True
            and observed.get("claim_exists") is False
            and preflight_doc.get("status") == "PREFLIGHT_OK"
            and preflight_doc.get("contract") == runner.RUN_CONTRACT
            and preflight_doc.get("selection_contract") == runner.SELECTION_CONTRACT
            and preflight_doc.get("total_rows") == 1
        )
        return ok, {"observed": observed, "preflight_contract": preflight_doc.get("contract")}

    run_case(
        "preflight-result-before-claim",
        "the PREFLIGHT_OK sidecar exists before claim_run is invoked",
        preflight_result_before_claim,
    )

    def sidecar_no_overwrite():
        base = root / "sidecar-no-overwrite"
        base.mkdir(parents=True, exist_ok=True)
        result = base / "run-x.preflight.json"
        result.write_text("old-result\n", encoding="utf-8")
        result_raised = ""
        try:
            runner._write_preflight_result(base, "x", {"new": True})
        except runner.ClaimError as exc:
            result_raised = str(exc)
        failure = base / "run-x.preflight-failure.json"
        failure.write_text("old-failure\n", encoding="utf-8")
        runner._write_preflight_failure(base, "x", {"new": True})
        ok = (
            bool(result_raised)
            and result.read_text() == "old-result\n"
            and failure.read_text() == "old-failure\n"
        )
        return ok, {
            "result_raised": bool(result_raised),
            "result": result.read_text(),
            "failure": failure.read_text(),
        }

    run_case(
        "preflight-sidecars-never-overwritten",
        "preflight result/failure sidecars use exclusive creation and preserve existing bytes",
        sidecar_no_overwrite,
    )

    # ------------------------------------------------------------------
    # P1 row contract / TSV escaping
    # ------------------------------------------------------------------
    def tsv_escape_roundtrip():
        original = "a\tb\nc\rd\\e; trailing\\"
        escaped = runner.escape_tsv_cell(original)
        recovered = runner.unescape_tsv_cell(escaped)
        malformed = []
        for value in ("bad\\x", "trailing\\"):
            try:
                runner.unescape_tsv_cell(value)
            except ValueError:
                malformed.append(value)
        ok = (
            recovered == original
            and "\t" not in escaped
            and "\n" not in escaped
            and "\r" not in escaped
            and escaped != original
            and len(malformed) == 2
            and runner.escape_tsv_cell("plain") == "plain"
            and runner.unescape_tsv_cell(runner.escape_tsv_cell("line1\nline2")) == "line1\nline2"
        )
        return ok, {"escaped": escaped, "recovered_matches": recovered == original,
                    "malformed_rejected": malformed}

    run_case(
        "tsv-escape-roundtrip",
        "tabs/newlines/CR/backslashes are escaped and strictly inverted; malformed escapes reject",
        tsv_escape_roundtrip,
    )

    def tsv_reader_rejects_malformed():
        directory = root / "tsv-malformed"
        directory.mkdir(parents=True, exist_ok=True)
        header = "\t".join(runner.ROW_COLUMNS)
        bad_cases = {}
        for label, text in {
            "wrong-header": "a\tb\n",
            "wrong-fields": header + "\n" + "\t".join(["x"] * (len(runner.ROW_COLUMNS) - 1)) + "\n",
            "bad-escape": header + "\n" + "\t".join(["bad\\x"] + [""] * (len(runner.ROW_COLUMNS) - 1)) + "\n",
            "empty": "",
        }.items():
            path = directory / f"{label}.tsv"
            path.write_text(text, encoding="utf-8")
            try:
                runner.load_rows_tsv(path)
            except ValueError:
                bad_cases[label] = "rejected"
            else:
                bad_cases[label] = "accepted"
        ok = all(value == "rejected" for value in bad_cases.values())
        return ok, bad_cases

    run_case(
        "tsv-reader-rejects-malformed",
        "the TSV reader rejects wrong header, wrong field count, bad escapes and empty files",
        tsv_reader_rejects_malformed,
    )

    def tsv_writer_escapes():
        directory = root / "tsv-writer"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "rows.tsv"
        row = _synthetic_row({
            "target": "1gpk",
            "file": "f1",
            "role": "numbered_candidate",
            "status": "FAILED",
            "detail": "bad\tformat\nline\\end",
        })
        _write_rows(path, [row])
        raw = path.read_text(encoding="utf-8")
        loaded = runner.load_rows_tsv(path)
        physical = raw.splitlines()
        ok = (
            len(physical) == 2
            and all(len(line.split("\t")) == len(runner.ROW_COLUMNS) for line in physical)
            and loaded[0]["detail"] == "bad\tformat\nline\\end"
        )
        return ok, {"physical_lines": len(physical), "detail": loaded[0]["detail"]}

    run_case(
        "tsv-writer-escapes-row-cells",
        "the writer emits exactly one physical line per row and round-trips tabs/newlines/backslashes",
        tsv_writer_escapes,
    )

    def failure_row_helper():
        observed = {}
        for status in ("FAILED", "FORMAT_MISMATCH", "NOT_RUN"):
            row = runner.make_failure_row("1gpk", "f.pkl", "numbered_candidate", status, "detail\tx")
            observed[status] = {
                "keys_ok": tuple(row) == runner.ROW_COLUMNS,
                "metric_contract": row["metric_contract"],
                "eligibility": row["eligibility"],
            }
        alias = runner.make_failure_row("1gpk", "a.pkl", "ligand_alias", "NOT_RUN", "alias")
        expected = {
            "FAILED": "EXCLUDED_MISSING_CORRESPONDENCE_STATUS",
            "FORMAT_MISMATCH": "EXCLUDED_FORMAT_MISMATCH",
            "NOT_RUN": "EXCLUDED_NOT_RUN",
        }
        ok = all(
            item["keys_ok"]
            and item["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
            and item["eligibility"] == expected[status]
            for status, item in observed.items()
        ) and alias["eligibility"] == "EXCLUDED_REFERENCE_ALIAS"
        return ok, {"numbered": observed, "alias_eligibility": alias["eligibility"]}

    run_case(
        "failure-row-helper-full-contract",
        "every failure row carries 35 columns, metric_contract and the rule-derived eligibility",
        failure_row_helper,
    )

    def batch_failure_rows_and_escape():
        base = root / "failure-rows"
        targets = ("1gpk", "2xb8", "3b27")
        row_targets = ["1gpk", "1gpk", "1gpk", "2xb8", "2xb8", "3b27"]
        inputs = _build_inputs(
            base / "inputs", targets=targets, row_targets=row_targets, out_dir=base / "out"
        )
        names = [row.file_name for row in inputs["rows"]]
        plan = {
            names[1]: runner.PayloadFormatMismatchError("bad\tformat\nline\\x"),
            names[3]: RuntimeError("boom\tbad\nline\\"),
            names[5]: runner.IsolatedPickleError("corrupt payload"),
        }
        loader = _FakeLoader(inputs["meta"], plan)
        record = _run_batch(inputs, run_id="mixed", loader=loader)
        rows_path = inputs["out_dir"] / "run-mixed.rows.tsv"
        rows_ok, info = _rows_file_ok(rows_path, 6)
        rows = runner.load_rows_tsv(rows_path)
        statuses = [row["status"] for row in rows]
        expected_rows = {
            1: ("FORMAT_MISMATCH", "EXCLUDED_FORMAT_MISMATCH"),
            2: ("NOT_RUN", "EXCLUDED_NOT_RUN"),
            3: ("FAILED", "EXCLUDED_MISSING_CORRESPONDENCE_STATUS"),
            5: ("FAILED", "EXCLUDED_MISSING_CORRESPONDENCE_STATUS"),
        }
        per_row_ok = all(
            row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
            and row["eligibility"] == expected_eligibility
            and row["status"] == expected_status
            for index, (expected_status, expected_eligibility) in expected_rows.items()
            for row in [rows[index]]
        )
        detail_ok = (
            rows[1]["detail"] == "bad\tformat\nline\\x"
            and rows[3]["detail"] == "RuntimeError: boom\tbad\nline\\"
        )
        ok = (
            rows_ok
            and per_row_ok
            and detail_ok
            and statuses == ["PASS", "FORMAT_MISMATCH", "NOT_RUN", "FAILED", "PASS", "FAILED"]
            and record["status"] == "COMPLETED_WITH_FAILURES"
            and record["pass"] == 2
            and record["failed"] == 2
            and record["format_mismatch"] == 1
            and record["not_run"] == 1
            and record["denominator"]["ok"]
            and record["denominator"]["accounted_rows"] == 6
            and record["eligibility"]
            == {"EXCLUDED_FORMAT_MISMATCH": 1, "EXCLUDED_MISSING_CORRESPONDENCE_STATUS": 2,
                "EXCLUDED_NOT_RUN": 1, "PRIMARY": 2}
        )
        return ok, {
            "rows_ok": rows_ok, "info": info, "statuses": statuses,
            "record_status": record["status"], "eligibility": record.get("eligibility"),
            "detail_ok": detail_ok,
        }

    run_case(
        "batch-failure-rows-tsv-contract",
        "FORMAT_MISMATCH/NOT_RUN/FAILED rows have full contract columns, escaped detail and exact counts",
        batch_failure_rows_and_escape,
    )

    def batch_missing_input_integrity():
        base = root / "missing-input"
        inputs = _build_inputs(
            base / "inputs", targets=("1gpk", "2xb8"),
            row_targets=["1gpk", "1gpk", "2xb8"], out_dir=base / "out",
        )
        names = [row.file_name for row in inputs["rows"]]
        loader = _FakeLoader(inputs["meta"], {names[1]: FileNotFoundError("gone.pkl")})
        record = _run_batch(inputs, run_id="integrity", loader=loader)
        rows = runner.load_rows_tsv(inputs["out_dir"] / "run-integrity.rows.tsv")
        ok = (
            record["status"] == "ABORTED_INTEGRITY"
            and [row["status"] for row in rows] == ["PASS", "FAILED", "NOT_RUN"]
            and rows[1]["detail"].startswith("missing input:")
            and rows[1]["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
            and rows[1]["eligibility"] == "EXCLUDED_MISSING_CORRESPONDENCE_STATUS"
            and rows[2]["eligibility"] == "EXCLUDED_NOT_RUN"
            and record["denominator"]["ok"]
            and record["denominator"]["accounted_rows"] == 3
        )
        return ok, {"status": record["status"], "rows": [row["status"] for row in rows],
                    "denominator": record.get("denominator")}

    run_case(
        "batch-missing-input-integrity",
        "a missing input row FAILED and all remaining rows NOT_RUN keep full contract columns and accounting",
        batch_missing_input_integrity,
    )

    def batch_budget_exhausted():
        base = root / "budget"
        inputs = _build_inputs(
            base / "inputs", targets=("1gpk", "2xb8"),
            row_targets=["1gpk", "1gpk", "2xb8"], out_dir=base / "out",
        )
        clock = _Clock([0.0, 10.0], default=10.0)
        loader = _FakeLoader(inputs["meta"])
        record = _run_batch(
            inputs, run_id="budget", loader=loader, budget_seconds=5.0, clock=clock
        )
        rows = runner.load_rows_tsv(inputs["out_dir"] / "run-budget.rows.tsv")
        ok = (
            record["status"] == "ABORTED_BUDGET"
            and loader.calls == []
            and [row["status"] for row in rows] == ["NOT_RUN", "NOT_RUN", "NOT_RUN"]
            and all(
                row["detail"] == "budget exhausted"
                and row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
                and row["eligibility"] == "EXCLUDED_NOT_RUN"
                for row in rows
            )
            and record["denominator"]["ok"]
            and record["not_run"] == 3
        )
        return ok, {"status": record["status"], "rows": [row["status"] for row in rows],
                    "denominator": record.get("denominator")}

    run_case(
        "batch-budget-exhausted-not-run-contract",
        "budget exhaustion writes every remaining row as NOT_RUN with metric_contract and eligibility",
        batch_budget_exhausted,
    )

    def batch_remaining_time_timeout():
        base = root / "timeout"
        inputs = _build_inputs(
            base / "inputs", targets=("1gpk", "2xb8"),
            row_targets=["1gpk", "2xb8"], out_dir=base / "out",
        )
        names = [row.file_name for row in inputs["rows"]]
        clock = _Clock([0.0, 1.0], default=2.0)
        loader = _FakeLoader(
            inputs["meta"],
            {names[0]: runner.IsolatedPickleError("isolated child timed out after 29.0s")},
        )
        record = _run_batch(
            inputs, run_id="timeout", loader=loader, budget_seconds=30.0, clock=clock
        )
        rows = runner.load_rows_tsv(inputs["out_dir"] / "run-timeout.rows.tsv")
        ok = (
            record["status"] == "ABORTED_BUDGET"
            and "remaining-time timeout" in str(record.get("abort_reason", ""))
            and [row["status"] for row in rows] == ["NOT_RUN", "NOT_RUN"]
            and all(
                row["eligibility"] == "EXCLUDED_NOT_RUN"
                and row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
                for row in rows
            )
            and record["denominator"]["ok"]
        )
        return ok, {"status": record["status"], "reason": record.get("abort_reason"),
                    "rows": [row["status"] for row in rows]}

    run_case(
        "batch-remaining-time-timeout-budget",
        "a remaining-time child timeout aborts as budget exhaustion with NOT_RUN full-contract rows",
        batch_remaining_time_timeout,
    )

    def batch_keyboard_interrupt():
        base = root / "interrupt"
        inputs = _build_inputs(
            base / "inputs", targets=("1gpk",),
            row_targets=["1gpk", "1gpk", "1gpk"], out_dir=base / "out",
        )
        names = [row.file_name for row in inputs["rows"]]
        loader = _FakeLoader(inputs["meta"], {names[1]: KeyboardInterrupt()})
        raised = False
        with _env(inputs):
            try:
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
            except KeyboardInterrupt:
                raised = True
        out = inputs["out_dir"]
        files = _files(out)
        rows_path = out / "run-interrupted.rows.tsv"
        rows = runner.load_rows_tsv(rows_path) if rows_path.exists() else []
        record = json.loads((out / "run-interrupted.json").read_text())
        before = {path.name: path.read_bytes() for path in out.iterdir()}
        retry_loader = _FakeLoader(inputs["meta"])
        retry_raised = False
        with _env(inputs):
            try:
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
            except runner.ClaimError:
                retry_raised = True
        after = {path.name: path.read_bytes() for path in out.iterdir()}
        ok = (
            raised
            and record["status"] == "RUNNING"
            and len(rows) == 1
            and rows[0]["status"] == "PASS"
            and rows[0]["eligibility"] == "PRIMARY"
            and "run-interrupted.claim" in files
            and retry_raised
            and retry_loader.calls == []
            and before == after
        )
        return ok, {"raised": raised, "files": files, "rows": len(rows),
                    "record_status": record["status"], "retry_refused": retry_raised,
                    "unchanged": before == after}

    run_case(
        "batch-interruption-preserves-partial-and-refuses-retry",
        "KeyboardInterrupt leaves the claim + flushed partial rows; a retry with the same run id is refused unchanged",
        batch_keyboard_interrupt,
    )

    def batch_370_rows():
        base = root / "rows-370"
        targets = ("1gpk", "2xb8", "3b27", "3uo4", "4ivc")
        row_targets = [targets[index % len(targets)] for index in range(370)]
        inputs = _build_inputs(
            base / "inputs", targets=targets, row_targets=row_targets, out_dir=base / "out"
        )
        loader = _FakeLoader(inputs["meta"])
        record = _run_batch(inputs, run_id="full370", loader=loader)
        rows_path = inputs["out_dir"] / "run-full370.rows.tsv"
        rows_ok, info = _rows_file_ok(rows_path, 370)
        rows = runner.load_rows_tsv(rows_path)
        ok = (
            rows_ok
            and record["status"] == "COMPLETED"
            and record["total_rows"] == 370
            and record["pass"] == 370
            and record["eligibility"] == {"PRIMARY": 370}
            and record["denominator"]["ok"]
            and record["denominator"]["accounted_rows"] == 370
            and all(
                row["status"] == "PASS"
                and row["eligibility"] == "PRIMARY"
                and row["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
                for row in rows
            )
        )
        return ok, {
            "rows_ok": rows_ok, "info": info, "status": record["status"],
            "total_rows": record["total_rows"], "pass": record["pass"],
            "denominator": record["denominator"],
        }

    run_case(
        "batch-370-row-roundtrip",
        "a synthetic 370-row batch reloads 370 validated rows with PRIMARY eligibility and exact denominator",
        batch_370_rows,
    )

    def batch_defaults_and_preflight_contracts():
        base = root / "defaults"
        inputs = _build_inputs(base / "inputs", row_targets=["1gpk"], out_dir=base / "out")
        loader = _FakeLoader(inputs["meta"])
        record = _run_batch(inputs, run_id="defaults", loader=loader)
        preflight_doc = json.loads(
            (inputs["out_dir"] / "run-defaults.preflight.json").read_text()
        )
        ok = (
            runner.DEFAULT_BUDGET_SECONDS == 900.0
            and runner.PER_FILE_TIMEOUT_S == 30.0
            and record["budget_seconds"] == 900.0
            and preflight_doc["run_id"] == "defaults"
            and preflight_doc["status"] == "PREFLIGHT_OK"
            and preflight_doc["correspondence_contract"] == runner.COMPLEX_CONTRACT
            and preflight_doc["selection_contract"] == runner.SELECTION_CONTRACT
            and preflight_doc["frame_evidence_contract"] == runner.FRAME_EVIDENCE_CONTRACT
            and preflight_doc["complex_freeze_contract"] == runner.COMPLEX_FREEZE_CONTRACT
        )
        return ok, {
            "budget_default": runner.DEFAULT_BUDGET_SECONDS,
            "per_file": runner.PER_FILE_TIMEOUT_S,
            "preflight_contract": preflight_doc.get("contract"),
            "selection_contract": preflight_doc.get("selection_contract"),
        }

    run_case(
        "batch-defaults-and-preflight-sidecar-contracts",
        "default budget is 900 s (30 s per-file cap) and the preflight sidecar reports all contracts",
        batch_defaults_and_preflight_contracts,
    )

    # ------------------------------------------------------------------
    # P0-2 derive recomputation / separation of modes
    # ------------------------------------------------------------------
    def derive_real_matches_runner():
        base = root / "derive-real-good"
        inputs = _build_inputs(
            base / "inputs", targets=("1gpk", "2xb8"),
            row_targets=["1gpk", "2xb8", "1gpk"], out_dir=base / "run"
        )
        loader = _FakeLoader(inputs["meta"])
        record = _run_batch(inputs, run_id="derive-good", loader=loader)
        rows_path = inputs["out_dir"] / "run-derive-good.rows.tsv"
        result_path = inputs["out_dir"] / "run-derive-good.json"
        pins_path = _write_pins(base / "pins.json", inputs["pins"])
        derive_out = base / "derive"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = derive.main([
                "--rows", str(rows_path), "--out-dir", str(derive_out),
                "--mode", "real", "--approved-pins", str(pins_path),
                "--result-json", str(result_path),
            ])
        summary = json.loads((derive_out / "summary.json").read_text())
        ok = (
            code == 0
            and record["status"] == "COMPLETED"
            and not (derive_out / "mismatch.json").exists()
            and summary["mode"] == "real"
            and summary["approved_pins"]["applied"] is True
            and summary["approved_pins"]["source"] == "file"
            and summary["runner_record"]["provided"] is True
            and summary["runner_record"]["ok"] is True
            and summary["eligibility_counts"] == {"PRIMARY": 3}
            and summary["denominator"]["ok"] is True
            and "status\": \"OK" in buffer.getvalue()
        )
        return ok, {
            "code": code, "mode": summary.get("mode"),
            "approved_pins": summary.get("approved_pins"),
            "eligibility_counts": summary.get("eligibility_counts"),
            "runner_record": summary.get("runner_record"),
            "files": _files(derive_out),
        }

    run_case(
        "derive-real-mode-matches-runner",
        "mode real recomputes with explicit approved pins, checks the runner result JSON and writes only on success",
        derive_real_matches_runner,
    )

    def derive_real_default_pins_reject_synthetic():
        base = root / "derive-default-pins"
        inputs = _build_inputs(base / "inputs", row_targets=["1gpk"], out_dir=base / "run")
        loader = _FakeLoader(inputs["meta"])
        _run_batch(inputs, run_id="default-pins", loader=loader)
        rows_path = inputs["out_dir"] / "run-default-pins.rows.tsv"
        result_path = inputs["out_dir"] / "run-default-pins.json"
        derive_out = base / "derive"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = derive.main([
                "--rows", str(rows_path), "--out-dir", str(derive_out),
                "--mode", "real", "--result-json", str(result_path),
            ])
        mismatch = json.loads((derive_out / "mismatch.json").read_text()) if (derive_out / "mismatch.json").exists() else {}
        kinds = {item.get("kind") for item in mismatch.get("mismatches", [])}
        files = _files(derive_out)
        ok = (
            code == derive.MISMATCH_EXIT
            and "eligibility_mismatch" in kinds
            and files == ["mismatch.json"]
            and not (derive_out / "eligibility.rows.tsv").exists()
            and not (derive_out / "summary.json").exists()
            and "MISMATCH" in buffer.getvalue()
        )
        return ok, {"code": code, "kinds": sorted(kinds), "files": files}

    run_case(
        "derive-real-default-pins-reject-synthetic-runner",
        "mode real without --approved-pins uses the approved frozen pins and refuses synthetic recorded eligibility",
        derive_real_default_pins_reject_synthetic,
    )

    def derive_real_tamper_eligibility():
        base = root / "derive-tamper-eligibility"
        inputs = _build_inputs(
            base / "inputs", targets=("1gpk",), row_targets=["1gpk", "1gpk"],
            out_dir=base / "run",
        )
        loader = _FakeLoader(inputs["meta"])
        _run_batch(inputs, run_id="tamper", loader=loader)
        rows = runner.load_rows_tsv(inputs["out_dir"] / "run-tamper.rows.tsv")
        tampered = [dict(row) for row in rows]
        tampered[0]["eligibility"] = "LEGACY_DIAGNOSTIC"
        tampered_path = base / "tampered.rows.tsv"
        _write_rows(tampered_path, tampered)
        pins_path = _write_pins(base / "pins.json", inputs["pins"])
        derive_out = base / "derive"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = derive.main([
                "--rows", str(tampered_path), "--out-dir", str(derive_out),
                "--mode", "real", "--approved-pins", str(pins_path),
                "--result-json", str(inputs["out_dir"] / "run-tamper.json"),
            ])
        mismatch = json.loads((derive_out / "mismatch.json").read_text()) if (derive_out / "mismatch.json").exists() else {}
        kinds = {item.get("kind") for item in mismatch.get("mismatches", [])}
        ok = (
            code == derive.MISMATCH_EXIT
            and "eligibility_mismatch" in kinds
            and _files(derive_out) == ["mismatch.json"]
            and not (derive_out / "eligibility.rows.tsv").exists()
        )
        return ok, {"code": code, "kinds": sorted(kinds), "files": _files(derive_out)}

    run_case(
        "derive-real-detects-tampered-eligibility",
        "a tampered row eligibility is refused with an eligibility_mismatch and no population outputs are written",
        derive_real_tamper_eligibility,
    )

    def derive_real_tamper_contract_column():
        base = root / "derive-tamper-contract"
        inputs = _build_inputs(
            base / "inputs", targets=("1gpk",), row_targets=["1gpk"], out_dir=base / "run"
        )
        loader = _FakeLoader(inputs["meta"])
        _run_batch(inputs, run_id="contract", loader=loader)
        rows = runner.load_rows_tsv(inputs["out_dir"] / "run-contract.rows.tsv")
        rows[0]["metric_contract"] = "r7-1b6-correspondence/1.0.0"
        rows_path = base / "tampered.rows.tsv"
        _write_rows(rows_path, rows)
        pins_path = _write_pins(base / "pins.json", inputs["pins"])
        derive_out = base / "derive"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = derive.main([
                "--rows", str(rows_path), "--out-dir", str(derive_out),
                "--mode", "real", "--approved-pins", str(pins_path),
            ])
        mismatch = json.loads((derive_out / "mismatch.json").read_text()) if (derive_out / "mismatch.json").exists() else {}
        kinds = {item.get("kind") for item in mismatch.get("mismatches", [])}
        ok = (
            code == derive.MISMATCH_EXIT
            and "metric_contract_mismatch" in kinds
            and _files(derive_out) == ["mismatch.json"]
        )
        return ok, {"code": code, "kinds": sorted(kinds), "files": _files(derive_out)}

    run_case(
        "derive-real-detects-contract-column-tamper",
        "a tampered metric_contract column is refused with a metric_contract_mismatch and no population outputs",
        derive_real_tamper_contract_column,
    )

    def derive_real_result_json_mismatch():
        base = root / "derive-result-mismatch"
        inputs = _build_inputs(
            base / "inputs", targets=("1gpk",), row_targets=["1gpk", "1gpk"],
            out_dir=base / "run",
        )
        loader = _FakeLoader(inputs["meta"])
        _run_batch(inputs, run_id="result-mismatch", loader=loader)
        result = json.loads((inputs["out_dir"] / "run-result-mismatch.json").read_text())
        result["total_rows"] = 1
        bad_result = base / "bad-result.json"
        bad_result.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        pins_path = _write_pins(base / "pins.json", inputs["pins"])
        derive_out = base / "derive"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = derive.main([
                "--rows", str(inputs["out_dir"] / "run-result-mismatch.rows.tsv"),
                "--out-dir", str(derive_out), "--mode", "real",
                "--approved-pins", str(pins_path), "--result-json", str(bad_result),
            ])
        mismatch = json.loads((derive_out / "mismatch.json").read_text()) if (derive_out / "mismatch.json").exists() else {}
        kinds = {item.get("kind") for item in mismatch.get("mismatches", [])}
        ok = (
            code == derive.MISMATCH_EXIT
            and "result_json_total_rows" in kinds
            and _files(derive_out) == ["mismatch.json"]
        )
        return ok, {"code": code, "kinds": sorted(kinds), "files": _files(derive_out)}

    run_case(
        "derive-real-result-json-summary-mismatch",
        "a result JSON whose total_rows disagrees with recomputation is refused without population outputs",
        derive_real_result_json_mismatch,
    )

    def derive_real_malformed_pins():
        base = root / "derive-malformed-pins"
        inputs = _build_inputs(
            base / "inputs", targets=("1gpk",), row_targets=["1gpk"], out_dir=base / "run"
        )
        loader = _FakeLoader(inputs["meta"])
        _run_batch(inputs, run_id="pins", loader=loader)
        bad_pins = dict(inputs["pins"])
        bad_pins.pop("freeze_sha256")
        pins_path = _write_pins(base / "bad-pins.json", bad_pins)
        derive_out = base / "derive"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = derive.main([
                "--rows", str(inputs["out_dir"] / "run-pins.rows.tsv"),
                "--out-dir", str(derive_out), "--mode", "real",
                "--approved-pins", str(pins_path),
            ])
        mismatch = json.loads((derive_out / "mismatch.json").read_text()) if (derive_out / "mismatch.json").exists() else {}
        kinds = {item.get("kind") for item in mismatch.get("mismatches", [])}
        ok = (
            code == derive.MISMATCH_EXIT
            and "approved_pins_invalid" in kinds
            and _files(derive_out) == ["mismatch.json"]
        )
        return ok, {"code": code, "kinds": sorted(kinds), "files": _files(derive_out)}

    run_case(
        "derive-real-malformed-pins-rejected",
        "a missing freeze_sha256 in the explicit pin table is refused before recomputation",
        derive_real_malformed_pins,
    )

    def derive_modes_separate():
        base = root / "derive-modes"
        base.mkdir(parents=True, exist_ok=True)
        # Legacy rows: old correspondence contract, recorded eligibility blank.
        legacy_rows = []
        for index in range(2):
            legacy_rows.append(
                _synthetic_row({
                    "target": "1gpk",
                    "file": f"legacy-{index}",
                    "role": "numbered_candidate",
                    "status": "PASS",
                    "metric_contract": "r7-1b6-correspondence/1.0.0",
                    "correspondence_status": "UNIQUE_MAPPING",
                    "eligibility": "",
                })
            )
        legacy_path = base / "legacy.rows.tsv"
        _write_rows(legacy_path, legacy_rows)
        legacy_out = base / "legacy-out"
        legacy_buffer = io.StringIO()
        with contextlib.redirect_stdout(legacy_buffer):
            legacy_code = derive.main([
                "--rows", str(legacy_path), "--out-dir", str(legacy_out), "--mode", "legacy",
            ])
        legacy_summary = json.loads((legacy_out / "summary.json").read_text())

        # Synthetic row: valid synthetic frame evidence, unpinned PRIMARY.
        synthetic_row = _synthetic_row({
            "target": "1gpk",
            "file": "synthetic-0",
            "role": "numbered_candidate",
            "status": "PASS",
            "metric_contract": rules.CORRESPONDENCE_CONTRACT,
            "correspondence_status": "UNIQUE_MAPPING",
            "reference_frame_status": contract.SHARED_COMPLEX_FRAME,
            "eligibility": "",
        })
        evidence = v7._synthetic_evidence("fixture-rev7-control")
        synthetic_row.update(evidence)
        synthetic_path = base / "synthetic.rows.tsv"
        _write_rows(synthetic_path, [synthetic_row])
        synthetic_out = base / "synthetic-out"
        synthetic_buffer = io.StringIO()
        with contextlib.redirect_stdout(synthetic_buffer):
            synthetic_code = derive.main([
                "--rows", str(synthetic_path), "--out-dir", str(synthetic_out),
                "--mode", "synthetic",
            ])
        synthetic_summary = json.loads((synthetic_out / "summary.json").read_text())

        # Synthetic rows must be refused by mode real with pins.
        pins = {
            "complex_sha256_by_target": {"1gpk": "1" * 64},
            "freeze_sha256": "2" * 64,
            "frame_evidence_contract": contract.FRAME_EVIDENCE_CONTRACT,
            "required_kind": contract.FRAME_KIND_FROZEN_COMPLEX,
        }
        pins_path = _write_pins(base / "pins.json", pins)
        real_out = base / "real-out"
        real_buffer = io.StringIO()
        with contextlib.redirect_stdout(real_buffer):
            real_code = derive.main([
                "--rows", str(synthetic_path), "--out-dir", str(real_out),
                "--mode", "real", "--approved-pins", str(pins_path),
            ])
        real_files = _files(real_out)
        ok = (
            legacy_code == 0
            and legacy_summary["mode"] == "legacy"
            and legacy_summary["approved_pins"]["applied"] is False
            and legacy_summary["legacy_diagnostic"] == 2
            and legacy_summary["eligibility_counts"] == {"LEGACY_DIAGNOSTIC": 2}
            and legacy_summary["denominator"]["ok"]
            and synthetic_code == 0
            and synthetic_summary["mode"] == "synthetic"
            and synthetic_summary["approved_pins"]["applied"] is False
            and synthetic_summary["primary"] == 1
            and synthetic_summary["eligibility_counts"] == {"PRIMARY": 1}
            and synthetic_summary["denominator"]["ok"]
            and real_code == derive.MISMATCH_EXIT
            and real_files == ["mismatch.json"]
        )
        return ok, {
            "legacy_code": legacy_code,
            "legacy_counts": legacy_summary.get("eligibility_counts"),
            "synthetic_code": synthetic_code,
            "synthetic_counts": synthetic_summary.get("eligibility_counts"),
            "real_code": real_code,
            "real_files": real_files,
        }

    run_case(
        "derive-modes-legacy-synthetic-separate",
        "legacy and synthetic modes are unpinned and separate; real mode with pins refuses unpinned synthetic PRIMARY rows",
        derive_modes_separate,
    )

    def derive_denominator_identity():
        counts = {"PRIMARY": 2, "EXCLUDED_NOT_RUN": 1}
        good = rules.eligibility_denominator(counts, 3)
        unknown = rules.eligibility_denominator({"PRIMARY": 1, "MYSTERY": 1}, 2)
        short = rules.eligibility_denominator({"PRIMARY": 1}, 2)
        negative = rules.eligibility_denominator({"PRIMARY": -1}, 0)
        outcome_rows = [_synthetic_row({
            "target": "1gpk", "file": f"d-{index}", "role": "numbered_candidate",
            "status": "PASS", "metric_contract": rules.CORRESPONDENCE_CONTRACT,
            "correspondence_status": "UNIQUE_MAPPING",
        }) for index in range(2)]
        _, summary = rules.evaluate_rows(outcome_rows)
        denominator = summary.denominator()
        ok = (
            good["ok"] is True
            and good["accounted_rows"] == 3
            and unknown["ok"] is False
            and "MYSTERY" in unknown["unexpected_eligibilities"]
            and short["ok"] is False
            and short["unaccounted_rows"] == 1
            and negative["ok"] is False
            and negative["negative_counts"] == ["PRIMARY"]
            and denominator["ok"] is True
            and summary.eligibility_counts() == {"EXCLUDED_REFERENCE_FRAME_EVIDENCE": 2}
        )
        return ok, {"good": good, "unknown": unknown, "short": short,
                    "negative": negative, "summary_denominator": denominator}

    run_case(
        "denominator-identity-rejects-gaps-unknown-negative",
        "the eligibility denominator helper accounts exactly once and rejects unknown, short and negative counts",
        derive_denominator_identity,
    )

    def docs_match_control_contract():
        contract_doc = (ROOT / "docs" / "r7" / "R7-1B-REV7-CONTRACT.md").read_text(
            encoding="utf-8"
        )
        request_doc = (
            ROOT / "docs" / "r7" / "R7-1A3B-REV7-EXECUTION-REQUEST.md"
        ).read_text(encoding="utf-8")
        needles_contract = [
            runner.RUN_CONTRACT, "preflight-failure", "denominator",
            runner.POLICY_NEEDLE if hasattr(runner, "POLICY_NEEDLE") else "900",
        ]
        needles_request = [
            "--budget-seconds 900", "--preflight-only", "preflight-failure", "run-id",
            "--mode real", "--result-json", "denominator",
        ]
        ok = (
            all(needle in contract_doc for needle in needles_contract)
            and all(needle in request_doc for needle in needles_request)
        )
        return ok, {
            "contract_missing": [n for n in needles_contract if n not in contract_doc],
            "request_missing": [n for n in needles_request if n not in request_doc],
        }

    run_case(
        "docs-state-control-contract",
        "REV7 contract/execution-request docs state the new runner contract, sidecars, 900 s budget, modes and denominator rules",
        docs_match_control_contract,
    )

    return cases


def _sha256_file(path: Path) -> str:
    return _sha(path.read_bytes())


def _release_manifest(repo: Path) -> list[dict]:
    paths = [
        "betelgeuze_engine_v2/docking/r7_correspondence_contract.py",
        "betelgeuze_engine_v2/docking/r7_selection_rules.py",
        "betelgeuze_engine_v2/docking/loader_identity.py",
        "betelgeuze_engine_v2/docking/isolated_pickle_loader.py",
        "tools/r7/run_coordinate_correspondence.py",
        "tools/r7/derive_selection_rules.py",
        "tools/r7/verify_rev7_contract.py",
        "tools/r7/verify_rev7_control.py",
        "tests/unit/test_r7_1b7_contract.py",
        "tests/unit/test_r7_1b7_control.py",
        "docs/r7/R7-1B-REV7-CONTRACT.md",
        "docs/r7/R7-1A3B-REV7-EXECUTION-REQUEST.md",
    ]
    return [
        {"path": rel, "sha256": _sha256_file(repo / rel)}
        for rel in paths
        if (repo / rel).is_file()
    ]


def build_report(repo: Path) -> dict:
    report = {
        "verification_contract": VERIFICATION_CONTRACT,
        "runner_contract": runner.RUN_CONTRACT,
        "correspondence_contract": runner.COMPLEX_CONTRACT,
        "selection_contract": runner.SELECTION_CONTRACT,
        "frame_evidence_contract": runner.FRAME_EVIDENCE_CONTRACT,
        "complex_freeze_contract": runner.COMPLEX_FREEZE_CONTRACT,
        "complex_freeze_sha256": runner.APPROVED_FREEZE_SHA256,
        "approved_targets": sorted(runner.APPROVED_TARGETS),
        "default_budget_seconds": runner.DEFAULT_BUDGET_SECONDS,
        "per_file_timeout_seconds": runner.PER_FILE_TIMEOUT_S,
        "frozen_manifest_sha256": MANIFEST_SHA256,
        "expected_rows": 370,
        "cases": [],
        "release_manifest": _release_manifest(repo),
        "truth_boundary": [
            "synthetic fixtures only",
            "no CASF input loaded or deserialised",
            "no NativeScorerV1 / scoring / docking / minimisation",
            "static provenance files hashed are listed in release_manifest",
        ],
    }
    with tempfile.TemporaryDirectory(prefix=".rev7-control-verify-") as tmp:
        cases = _bounded_cases(Path(tmp))
    report["cases"] = cases
    passed = sum(1 for case in cases if case["passed"])
    report["summary"] = {
        "total": len(cases),
        "passed": passed,
        "failed": len(cases) - passed,
    }
    report["verdict"] = "VERIFIED" if passed == len(cases) else "FAILED"
    return report


def _markdown(report: dict) -> str:
    lines = [
        "# R7-1B REV7 execution-control static verification",
        "",
        f"- verification contract: `{report['verification_contract']}`",
        f"- verdict: **{report['verdict']}** ({report['summary']['passed']}/{report['summary']['total']})",
        f"- runner contract: `{report['runner_contract']}`",
        f"- correspondence contract: `{report['correspondence_contract']}`",
        f"- selection contract: `{report['selection_contract']}`",
        f"- frame evidence contract: `{report['frame_evidence_contract']}`",
        f"- complex freeze contract: `{report['complex_freeze_contract']}`",
        f"- complex freeze sha256: `{report['complex_freeze_sha256']}`",
        f"- approved targets: `{', '.join(report['approved_targets'])}`",
        f"- default budget: `{report['default_budget_seconds']}` s; per-file cap: `{report['per_file_timeout_seconds']}` s",
        f"- frozen manifest sha256: `{report['frozen_manifest_sha256']}` ({report['expected_rows']} rows)",
        "",
        "Every case is built from in-memory synthetic fixtures. No CASF input is",
        "loaded or deserialised and no scorer/docking/minimisation runs.",
        "",
        "## Cases",
        "",
    ]
    for case in report["cases"]:
        lines += [
            f"### {'PASS' if case['passed'] else 'FAIL'} `{case['case']}`",
            "",
            case["description"],
            "",
            f"- expected: {case['expected']}",
            f"- observed: `{json.dumps(case['observed'], sort_keys=True)}`",
            "",
        ]
    lines += ["## Release manifest hashes", "", "| file | sha256 |", "| --- | --- |"]
    for entry in report["release_manifest"]:
        lines.append(f"| `{entry['path']}` | `{entry['sha256']}` |")
    lines += ["", "## Truth boundary", ""]
    lines += [f"- {item}" for item in report["truth_boundary"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args(argv)
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    report = build_report(ROOT)
    (out_dir / "verification.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out_dir / "verification.md").write_text(_markdown(report), encoding="utf-8")
    print(
        json.dumps(
            {"verdict": report["verdict"], "summary": report["summary"],
             "out_dir": str(out_dir)},
            sort_keys=True,
        )
    )
    return 0 if report["verdict"] == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
