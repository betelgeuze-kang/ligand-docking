"""Independent R7 QA: runner failure accounting and denominator preservation.

Synthetic manifest rows and in-memory loader stubs only: no CASF inputs, no
pickle deserialization, no scoring.  The runner is driven through its public
``run_coordinate_batch`` seam with the frozen manifest/preflight/complex-index
helpers replaced so that every field of the accounting record can be checked.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.frozen_input_verifier import ManifestRow
from betelgeuze_engine_v2.docking.isolated_pickle_loader import (
    PayloadFormatMismatchError,
)
from tools.r7 import run_coordinate_correspondence as runner

LIGAND_ELEMENTS = ("C", "C", "O")
LIGAND_COORDS = ((0.0, 0.0, 0.0), (1.5, 0.0, 0.0), (2.7, 0.0, 0.0))
PROTEIN_ELEMENTS = ("N", "N", "N")
RUN_ID = "qa-run"


def _atom(record: str, serial: int, element: str, xyz) -> str:
    x, y, z = xyz
    return (
        f"{record:<6s}{serial:>5d} {element:>4s} LIG A   1    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}{1.00:>6.2f}{0.00:>6.2f}"
        f"          {element:>2s}"
    )


def _pdb() -> str:
    lines = [
        _atom("HETATM", index, element, xyz)
        for index, (element, xyz) in enumerate(
            zip(LIGAND_ELEMENTS, LIGAND_COORDS), start=1
        )
    ]
    lines += ["CONECT    1    2", "CONECT    2    1    3", "CONECT    3    2"]
    lines += [
        _atom("ATOM", 100 + index, element, xyz)
        for index, (element, xyz) in enumerate(
            zip(PROTEIN_ELEMENTS, LIGAND_COORDS), start=1
        )
    ]
    return "\n".join(lines) + "\n"


def _meta() -> dict:
    return {
        "shape": "mol_pair",
        "elements": [
            {
                "elements": list(LIGAND_ELEMENTS),
                "coords": [list(xyz) for xyz in LIGAND_COORDS],
                "bonds": [[0, 1], [1, 2]],
            },
            {
                "elements": list(PROTEIN_ELEMENTS),
                "coords": [list(xyz) for xyz in LIGAND_COORDS],
                "bonds": [],
            },
        ],
    }


def _row(target: str, file_name: str, role: str = "numbered_candidate") -> ManifestRow:
    return ManifestRow(
        target=target,
        file_name=file_name,
        sha256="0" * 64,
        size_bytes=1,
        header8_hex="",
        sha_group="",
        duplicate_of="",
        role=role,
    )


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    rows: list[ManifestRow],
    loader,
    budget_seconds: float = 600.0,
    run_id: str = RUN_ID,
) -> tuple[dict, Path]:
    pdb_dir = tmp_path / "complexes"
    pdb_dir.mkdir(exist_ok=True)
    pdb_text = _pdb()
    complex_paths: dict[str, Path] = {}
    for target in sorted({row.target for row in rows}):
        path = pdb_dir / f"{target}_complex.pdb"
        path.write_text(pdb_text, encoding="utf-8")
        complex_paths[target] = path
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    manifest = tmp_path / "manifest.tsv"
    manifest.write_text("", encoding="utf-8")
    out_dir = tmp_path / "out"
    monkeypatch.setattr(
        runner,
        "validate_inputs",
        lambda *args, **kwargs: {
            "rows": list(rows),
            "block": {"complex_freeze_sha256": "a" * 64},
            "complex_by_target": dict(complex_paths),
        },
    )
    record = runner.run_coordinate_batch(
        manifest_path=manifest,
        data_dir=data_dir,
        out_dir=out_dir,
        run_id=run_id,
        user_site="/nonexistent-synthetic-site",
        complex_freeze_path=tmp_path / "complex-freeze.json",
        budget_seconds=budget_seconds,
        loader=loader,
    )
    return record, out_dir


def _tsv_statuses(out_dir: Path, run_id: str = RUN_ID) -> list[str]:
    lines = (out_dir / f"run-{run_id}.rows.tsv").read_text(
        encoding="utf-8"
    ).splitlines()
    header = lines[0].split("\t")
    assert header[:4] == ["target", "file", "role", "status"]
    return [line.split("\t")[header.index("status")] for line in lines[1:]]


def test_partial_failure_preserves_the_denominator(tmp_path, monkeypatch):
    rows = [
        _row("1abc", "1abc_a.pdb"),
        _row("1abc", "1abc_b.pdb"),
        _row("1abc", "1abc_c.pdb"),
    ]

    def loader(path, **kwargs):
        if path.name == "1abc_b.pdb":
            raise RuntimeError("synthetic boom")
        return _meta()

    record, out_dir = _run(tmp_path, monkeypatch, rows=rows, loader=loader)
    assert record["total_rows"] == 3
    assert record["pass"] == 2
    assert record["failed"] == 1
    assert record["ambiguous"] == 0
    assert record["format_mismatch"] == 0
    assert record["not_run"] == 0
    assert record["status"] == "COMPLETED_WITH_FAILURES"
    accounted = (
        record["pass"]
        + record["failed"]
        + record["ambiguous"]
        + record["format_mismatch"]
        + record["not_run"]
    )
    assert accounted == record["total_rows"]
    assert _tsv_statuses(out_dir) == ["PASS", "FAILED", "PASS"]
    tsv = (out_dir / f"run-{RUN_ID}.rows.tsv").read_text(encoding="utf-8")
    assert "RuntimeError: synthetic boom" in tsv
    # The final record JSON agrees with the returned record.
    stored = json.loads(
        (out_dir / f"run-{RUN_ID}.json").read_text(encoding="utf-8")
    )
    assert stored == json.loads(json.dumps(record))


def test_format_mismatch_halts_only_the_affected_target(tmp_path, monkeypatch):
    rows = [
        _row("1abc", "1abc_a.pdb"),
        _row("1abc", "1abc_b.pdb"),
        _row("1abc", "1abc_c.pdb"),
        _row("2def", "2def_a.pdb"),
    ]

    def loader(path, **kwargs):
        if path.name == "1abc_b.pdb":
            raise PayloadFormatMismatchError("synthetic format mismatch")
        return _meta()

    record, out_dir = _run(tmp_path, monkeypatch, rows=rows, loader=loader)
    assert record["pass"] == 2
    assert record["format_mismatch"] == 1
    assert record["not_run"] == 1
    assert record["failed"] == 0
    assert record["status"] == "COMPLETED_WITH_FAILURES"
    assert _tsv_statuses(out_dir) == [
        "PASS",
        "FORMAT_MISMATCH",
        "NOT_RUN",
        "PASS",
    ]
    tsv_lines = (out_dir / f"run-{RUN_ID}.rows.tsv").read_text(
        encoding="utf-8"
    ).splitlines()
    header = tsv_lines[0].split("\t")
    status = header.index("status")
    detail = header.index("detail")
    assert tsv_lines[3].split("\t")[status] == "NOT_RUN"
    assert "target halted after format mismatch" in tsv_lines[3].split("\t")[detail]
    assert record["targets"]["1abc"] == {
        "pass": 1,
        "format_mismatch": 1,
        "not_run": 1,
    }
    assert record["targets"]["2def"] == {"pass": 1}


def test_missing_input_aborts_integrity_and_marks_the_tail_not_run(
    tmp_path, monkeypatch
):
    rows = [
        _row("1abc", "1abc_a.pdb"),
        _row("1abc", "1abc_b.pdb"),
        _row("1abc", "1abc_c.pdb"),
        _row("2def", "2def_a.pdb"),
    ]

    def loader(path, **kwargs):
        if path.name == "1abc_b.pdb":
            raise FileNotFoundError("synthetic missing payload")
        return _meta()

    record, out_dir = _run(tmp_path, monkeypatch, rows=rows, loader=loader)
    assert record["status"] == "ABORTED_INTEGRITY"
    assert "missing input" in record["abort_reason"]
    assert record["pass"] == 1
    assert record["failed"] == 1
    assert record["not_run"] == 2
    assert record["format_mismatch"] == 0
    assert record["ambiguous"] == 0
    assert _tsv_statuses(out_dir) == ["PASS", "FAILED", "NOT_RUN", "NOT_RUN"]


def test_zero_budget_marks_every_row_not_run(tmp_path, monkeypatch):
    rows = [
        _row("1abc", "1abc_a.pdb"),
        _row("1abc", "1abc_b.pdb"),
    ]

    def loader(path, **kwargs):
        raise AssertionError("the loader must not be called when budget is exhausted")

    record, out_dir = _run(
        tmp_path, monkeypatch, rows=rows, loader=loader, budget_seconds=0.0
    )
    assert record["status"] == "ABORTED_BUDGET"
    assert record["total_rows"] == 2
    assert record["not_run"] == 2
    assert record["pass"] == 0
    assert record["failed"] == 0
    assert _tsv_statuses(out_dir) == ["NOT_RUN", "NOT_RUN"]


def test_duplicate_run_id_is_refused_before_any_work(tmp_path, monkeypatch):
    rows = [_row("1abc", "1abc_a.pdb")]
    first, out_dir = _run(
        tmp_path, monkeypatch, rows=rows, loader=lambda path, **kwargs: _meta()
    )
    assert first["status"] == "COMPLETED"
    before = {
        name: (out_dir / name).read_text(encoding="utf-8")
        for name in (f"run-{RUN_ID}.rows.tsv", f"run-{RUN_ID}.json")
    }

    def forbidden_loader(path, **kwargs):
        raise AssertionError("a duplicate claim must not deserialize any payload")

    # REV7 runs the shared input validation before the single-use claim.  Feed the
    # same synthetic validation result so only the claim gate is exercised.
    monkeypatch.setattr(
        runner,
        "validate_inputs",
        lambda *args, **kwargs: {
            "rows": list(rows),
            "block": {"complex_freeze_sha256": "a" * 64},
            "complex_by_target": {
                "1abc": tmp_path / "complexes" / "1abc_complex.pdb"
            },
        },
    )
    with pytest.raises(runner.ClaimError):
        runner.run_coordinate_batch(
            manifest_path=tmp_path / "manifest.tsv",
            data_dir=tmp_path / "data",
            out_dir=out_dir,
            run_id=RUN_ID,
            user_site="/nonexistent-synthetic-site",
            complex_freeze_path=tmp_path / "complex-freeze.json",
            budget_seconds=1.0,
            loader=forbidden_loader,
        )
    after = {
        name: (out_dir / name).read_text(encoding="utf-8")
        for name in (f"run-{RUN_ID}.rows.tsv", f"run-{RUN_ID}.json")
    }
    assert before == after
    assert (out_dir / f"run-{RUN_ID}.claim").exists()


def test_row_save_failure_propagates_and_leaves_no_completed_record(
    tmp_path, monkeypatch
):
    rows = [
        _row("1abc", "1abc_a.pdb"),
        _row("1abc", "1abc_b.pdb"),
    ]
    real_writer = runner._RowWriter

    class _FailingWriter:
        def __init__(self, path):
            self._inner = real_writer(path)
            self._writes = 0

        def write(self, row):
            self._writes += 1
            if self._writes == 2:
                raise OSError("synthetic disk full")
            self._inner.write(row)

        def close(self):
            self._inner.close()

    monkeypatch.setattr(runner, "_RowWriter", _FailingWriter)
    with pytest.raises(OSError, match="synthetic disk full"):
        _run(
            tmp_path,
            monkeypatch,
            rows=rows,
            loader=lambda path, **kwargs: _meta(),
        )
    out_dir = tmp_path / "out"
    stored = json.loads(
        (out_dir / f"run-{RUN_ID}.json").read_text(encoding="utf-8")
    )
    # The last durable record is the per-row RUNNING snapshot, never COMPLETED.
    assert stored["status"] == "RUNNING"
    assert stored["pass"] == 1
    assert stored["total_rows"] == 2
    lines = (out_dir / f"run-{RUN_ID}.rows.tsv").read_text(
        encoding="utf-8"
    ).splitlines()
    assert len(lines) == 2
    assert lines[1].split("\t")[3] == "PASS"
    # The claim stays in place: a rerun cannot silently overwrite the torn run.
    with pytest.raises(runner.ClaimError):
        runner.claim_run(out_dir, RUN_ID)


def test_preflight_failure_happens_before_the_single_use_claim(
    tmp_path, monkeypatch
):
    """Wave 3: shared validation runs before claim_run; failure writes only a sidecar."""

    def refuse(*args, **kwargs):
        raise runner.PreflightError("synthetic manifest target mismatch")

    def forbidden_loader(*args, **kwargs):
        raise AssertionError("no payload may be read after a failed preflight")

    monkeypatch.setattr(runner, "validate_inputs", refuse)
    out_dir = tmp_path / "out"
    record = runner.run_coordinate_batch(
        manifest_path=tmp_path / "manifest.tsv",
        data_dir=tmp_path / "data",
        out_dir=out_dir,
        run_id="qa-preflight-failure",
        user_site="/nonexistent-synthetic-site",
        complex_freeze_path=tmp_path / "complex-freeze.json",
        loader=forbidden_loader,
    )
    assert record["status"] == "ABORTED_PREFLIGHT"
    assert "PreflightError: synthetic manifest target mismatch" in record["abort_reason"]
    assert record["total_rows"] == 0
    assert not (out_dir / "run-qa-preflight-failure.claim").exists()
    assert not (out_dir / "run-qa-preflight-failure.json").exists()
    assert not (out_dir / "run-qa-preflight-failure.rows.tsv").exists()
    stored = json.loads(
        (out_dir / "run-qa-preflight-failure.preflight-failure.json").read_text(
            encoding="utf-8"
        )
    )
    assert stored["status"] == "ABORTED_PREFLIGHT"
    assert "synthetic manifest target mismatch" in stored["reason"]
    assert list(out_dir.iterdir()) == [
        out_dir / "run-qa-preflight-failure.preflight-failure.json"
    ]
