"""Independent Wave 3 QA: execution control, denominators and pin recomputation.

All tables are synthetic.  No CASF input is read, no pickle is deserialized, no
scorer is imported and no coordinates are prepared, minimised or docked.
"""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract
from betelgeuze_engine_v2.docking import r7_selection_rules as rules
from betelgeuze_engine_v2.docking.frozen_input_verifier import (
    EXPECTED_TARGETS,
    ManifestRow,
)
from betelgeuze_engine_v2.docking.isolated_pickle_loader import (
    PayloadFormatMismatchError,
)
from tools.r7 import audit_r7_wave3_execution as execution_audit
from tools.r7 import run_coordinate_correspondence as runner

REPO_ROOT = Path(__file__).resolve().parents[2]
LIGAND_ELEMENTS = ("C", "C", "O")
LIGAND_COORDS = ((0.0, 0.0, 0.0), (1.5, 0.0, 0.0), (2.7, 0.0, 0.0))
PROTEIN_ELEMENTS = ("N", "N", "N")
TARGETS = tuple(sorted(EXPECTED_TARGETS))
CURRENT_CONTRACT = rules.CORRESPONDENCE_CONTRACT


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


def _synthetic_pdb_paths(tmp_path: Path, targets) -> tuple[dict[str, Path], str]:
    pdb_dir = tmp_path / "complexes"
    pdb_dir.mkdir(exist_ok=True)
    pdb_text = _pdb()
    paths: dict[str, Path] = {}
    for target in sorted(set(targets)):
        path = pdb_dir / f"{target}_complex.pdb"
        path.write_text(pdb_text, encoding="utf-8")
        paths[target] = path
    freeze = tmp_path / "complex-freeze.json"
    freeze.write_text("{}", encoding="utf-8")
    return paths, hashlib.sha256(freeze.read_bytes()).hexdigest()


def _patch_synthetic_pins(monkeypatch, complex_paths: dict[str, Path], freeze_sha: str):
    approved = {
        target: hashlib.sha256(path.read_bytes()).hexdigest()
        for target, path in complex_paths.items()
    }
    pins = {
        "complex_sha256_by_target": approved,
        "freeze_sha256": freeze_sha,
        "frame_evidence_contract": contract.FRAME_EVIDENCE_CONTRACT,
        "required_kind": contract.FRAME_KIND_FROZEN_COMPLEX,
    }
    monkeypatch.setattr(runner, "APPROVED_COMPLEX_SHA256", approved)
    monkeypatch.setattr(runner, "APPROVED_FREEZE_SHA256", freeze_sha)
    monkeypatch.setattr(rules, "APPROVED_COMPLEX_SHA256", approved)
    monkeypatch.setattr(rules, "APPROVED_FREEZE_SHA256", freeze_sha)
    monkeypatch.setattr(rules, "APPROVED_FRAME_PINS", pins)


def _run_batch(
    tmp_path: Path,
    monkeypatch,
    *,
    rows,
    loader,
    run_id: str = "wave3-run",
    budget_seconds: float = 60.0,
    out_dir: Path | None = None,
    clock=lambda: 0.0,
):
    complex_paths, freeze_sha = _synthetic_pdb_paths(tmp_path, [row.target for row in rows])
    _patch_synthetic_pins(monkeypatch, complex_paths, freeze_sha)
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    manifest = tmp_path / "manifest.tsv"
    manifest.write_text("", encoding="utf-8")
    out = out_dir or (tmp_path / "out")
    monkeypatch.setattr(
        runner,
        "validate_inputs",
        lambda *args, **kwargs: {
            "rows": list(rows),
            "block": {"complex_freeze_sha256": freeze_sha},
            "complex_by_target": dict(complex_paths),
        },
    )
    record = runner.run_coordinate_batch(
        manifest_path=manifest,
        data_dir=data_dir,
        out_dir=out,
        run_id=run_id,
        user_site="/nonexistent-synthetic-site",
        complex_freeze_path=tmp_path / "complex-freeze.json",
        budget_seconds=budget_seconds,
        loader=loader,
        clock=clock,
    )
    return record, out


def _read_table(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    return list(rows[0].keys()) if rows else [], rows


# ---------------------------------------------------------------------------
# 370-row eligibility / evaluation denominator trace
# ---------------------------------------------------------------------------


def _frozen_row(target: str, file_name: str, role: str = "numbered_candidate") -> dict[str, str]:
    frame = contract.make_frame_evidence(
        kind=contract.FRAME_KIND_FROZEN_COMPLEX,
        source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
        coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
        complex_sha256=rules.APPROVED_COMPLEX_SHA256[target],
        freeze_sha256=rules.APPROVED_FREEZE_SHA256,
    )
    row = {column: "" for column in runner.ROW_COLUMNS}
    row.update(
        {
            "target": target,
            "file": file_name,
            "role": role,
            "status": "PASS",
            "detail": "",
            "ligand_status": "MATCHED_UNIQUE",
            "ligand_key": "LIG:A:1",
            "metric_contract": CURRENT_CONTRACT,
            "aligned_conformer_rmsd": "0.100000",
            "docking_rmsd_to_reference": "0.100000",
            "reference_frame_status": rules.SHARED_REFERENCE_FRAME,
            "best": "0.100000",
            "second": "",
            "gap": "",
            "visited": "1",
            "total": "1",
            "exhaustive": "true",
            "candidates": "LIG:A:1",
            "pocket_status": rules.POCKET_SUBSET_VERIFIED,
            "pocket_fraction": "1.0000",
            "unit_status": "PLAUSIBLE_ANGSTROM",
            "mapping_sha256": "0" * 64,
            "atoms": "3",
            "correspondence_status": contract.UNIQUE_MAPPING,
            "graph_scope": "ELEMENT_CONNECTIVITY_PRESERVING",
            "copy_status": "NOT_APPLICABLE",
        }
    )
    row.update(frame)
    return row


def _synthetic_370_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    numbered_counts = {target: EXPECTED_TARGETS[target][0] for target in TARGETS}
    for target in TARGETS:
        for index in range(numbered_counts[target]):
            row = _frozen_row(target, f"{target}_num_{index:04d}.pkl")
            row["mapping_sha256"] = hashlib.sha256(
                f"{target}:{index}".encode()
            ).hexdigest()
            variant = len(rows) % 12
            if variant == 1:
                row["metric_contract"] = "r7-1b5-correspondence/1.0.0"
            elif variant == 2:
                row["copy_status"] = "AMBIGUOUS"
            elif variant == 3:
                row["correspondence_status"] = contract.UNIQUENESS_UNVERIFIED
            elif variant == 4:
                row["correspondence_status"] = contract.ELEMENT_ONLY_MAPPING
            elif variant == 5:
                row["correspondence_status"] = contract.AMBIGUOUS_MAPPING
            elif variant == 6:
                row["correspondence_status"] = ""
            elif variant == 7:
                row["status"] = "NOT_RUN"
                row["detail"] = "synthetic not run"
            elif variant == 8:
                row["status"] = "FORMAT_MISMATCH"
                row["detail"] = "synthetic format mismatch"
            elif variant == 9:
                row["ligand_status"] = "AMBIGUOUS"
            elif variant == 10:
                row.update(
                    contract.make_frame_evidence(
                        kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
                        source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
                        fixture_id="wave3-synthetic-fixture",
                    )
                )
            elif variant == 11:
                other = TARGETS[(TARGETS.index(target) + 1) % len(TARGETS)]
                row.update(
                    contract.make_frame_evidence(
                        kind=contract.FRAME_KIND_FROZEN_COMPLEX,
                        source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
                        coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
                        complex_sha256=rules.APPROVED_COMPLEX_SHA256[other],
                        freeze_sha256=rules.APPROVED_FREEZE_SHA256,
                    )
                )
            rows.append(row)
    # 10 alias rows: 2 per target, so the total is 370.
    for target in TARGETS:
        for index in range(2):
            rows.append(
                _frozen_row(target, f"{target}_alias_{index:02d}.pkl", role="ligand_alias")
            )
    assert len(rows) == 370
    return rows


def test_370_row_eligibility_trace_preserves_denominator_and_reports_rates(tmp_path):
    rows = _synthetic_370_rows()
    outcomes, summary = rules.evaluate_rows(
        rows, approved_pins=rules.APPROVED_FRAME_PINS
    )
    assert len(outcomes) == 370
    by_file = {outcome.file: outcome for outcome in outcomes}
    for row in rows:
        row["eligibility"] = by_file[row["file"]].eligibility

    table = tmp_path / "run-370.rows.tsv"
    with table.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(runner.ROW_COLUMNS), delimiter="\t", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)

    report = execution_audit.audit_rows(
        rows, expected_rows=370, source_path=table
    )
    assert report["audit_ok"] is True
    assert report["status"] == "MATCH"
    assert report["mismatch_count"] == 0
    assert report["total_rows"] == 370
    assert report["denominator"]["denominator_preserved"] is True
    assert report["denominator"]["status_rows"] == 370
    assert report["denominator"]["eligibility_bucket_rows"] == 370
    assert sum(report["recorded_eligibility_counts"].values()) == 370
    assert sum(report["recomputed_eligibility_counts"].values()) == 370
    assert sum(report["eligibility_summary"]["exclusions"].values()) + (
        summary.primary
        + summary.sensitivity_mapping_ambiguous
        + summary.sensitivity_element_only
        + summary.uniqueness_unverified
        + summary.copy_equivalence_unverified
        + summary.legacy_diagnostic
    ) == 370
    for token in (
        rules.PRIMARY,
        rules.LEGACY_DIAGNOSTIC,
        rules.COPY_EQUIVALENCE_UNVERIFIED,
        rules.UNIQUENESS_UNVERIFIED,
        rules.EXCLUDED_NOT_RUN,
        rules.EXCLUDED_FORMAT_MISMATCH,
        rules.EXCLUDED_REFERENCE_ALIAS,
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
    ):
        assert token in report["recomputed_eligibility_counts"], token
        assert report["recomputed_eligibility_counts"][token] > 0, token
    assert report["primary_eligibility_rate"] == pytest.approx(
        report["primary_count"] / 370
    )
    assert report["eligibility_rates"][rules.PRIMARY] == pytest.approx(
        report["primary_count"] / 370
    )
    assert report["row_column_count"] == len(runner.ROW_COLUMNS)
    assert len(report["row_columns"]) == len(runner.ROW_COLUMNS)


def test_tampered_row_blocks_freeze_with_nonzero_exit(tmp_path):
    rows = _synthetic_370_rows()
    outcomes, _ = rules.evaluate_rows(rows, approved_pins=rules.APPROVED_FRAME_PINS)
    by_file = {outcome.file: outcome for outcome in outcomes}
    for row in rows:
        row["eligibility"] = by_file[row["file"]].eligibility
    rows[0]["status"] = "PASS"
    rows[0]["eligibility"] = rules.PRIMARY
    # Force a mismatch by changing a field that drives re-evaluation.
    rows[0]["pocket_status"] = "PARTIAL_SUBSET"
    table = tmp_path / "tampered.rows.tsv"
    with table.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(runner.ROW_COLUMNS), delimiter="\t", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)
    freeze = tmp_path / "frozen-population.json"
    json_path = tmp_path / "audit.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "r7" / "audit_r7_wave3_execution.py"),
            "--rows",
            str(table),
            "--expected-rows",
            "370",
            "--json-out",
            str(json_path),
            "--freeze-out",
            str(freeze),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 2
    assert "MISMATCH" in completed.stdout
    assert not freeze.exists()
    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["status"] == "MISMATCH"
    assert report["audit_ok"] is False
    assert report["mismatches"][0]["file"] == rows[0]["file"]
    assert report["freeze_written"] is False

    # The same table without tampering writes the freeze artifact only on match.
    rows[0]["pocket_status"] = rules.POCKET_SUBSET_VERIFIED
    ok_table = tmp_path / "ok.rows.tsv"
    with ok_table.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(runner.ROW_COLUMNS), delimiter="\t", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)
    completed = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "r7" / "audit_r7_wave3_execution.py"),
            "--rows",
            str(ok_table),
            "--expected-rows",
            "370",
            "--freeze-out",
            str(freeze),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0
    assert freeze.is_file()
    frozen = json.loads(freeze.read_text(encoding="utf-8"))
    assert frozen["status"] == "MATCH"
    assert frozen["total_rows"] == 370


# ---------------------------------------------------------------------------
# Derive tool pin use and denominator preservation
# ---------------------------------------------------------------------------


def test_derive_selection_rules_uses_approved_pins_and_keeps_all_rows(tmp_path):
    rows = []
    for index, target in enumerate(TARGETS):
        row = {
            "target": target,
            "file": f"{target}_unique.pkl",
            "role": "numbered_candidate",
            "status": "PASS",
            "detail": "",
            "ligand_status": "MATCHED_UNIQUE",
            "metric_contract": CURRENT_CONTRACT,
            "aligned_conformer_rmsd": "0.1",
            "docking_rmsd_to_reference": "0.1",
            "reference_frame_status": rules.SHARED_REFERENCE_FRAME,
            "best": "0.1",
            "second": "",
            "gap": "",
            "visited": "1",
            "total": "1",
            "exhaustive": "true",
            "candidates": "LIG:A:1",
            "pocket_status": rules.POCKET_SUBSET_VERIFIED,
            "pocket_fraction": "1.0",
            "unit_status": "PLAUSIBLE_ANGSTROM",
            "mapping_sha256": ("%064x" % (index + 1))[:64],
            "atoms": "3",
            "correspondence_status": contract.UNIQUE_MAPPING,
            "graph_scope": "ELEMENT_CONNECTIVITY_PRESERVING",
            "copy_status": "NOT_APPLICABLE",
        }
        row.update(
            contract.make_frame_evidence(
                kind=contract.FRAME_KIND_FROZEN_COMPLEX,
                source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
                coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
                complex_sha256=rules.APPROVED_COMPLEX_SHA256[target],
                freeze_sha256=rules.APPROVED_FREEZE_SHA256,
            )
        )
        rows.append(row)
    # Synthetic fixture and cross-target frames must not become PRIMARY.
    synthetic = dict(rows[0], file="synthetic.pkl")
    synthetic.update(
        contract.make_frame_evidence(
            kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
            source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
            fixture_id="qa-synthetic",
        )
    )
    rows.append(synthetic)
    foreign = dict(rows[0], file="foreign.pkl")
    foreign.update(
        contract.make_frame_evidence(
            kind=contract.FRAME_KIND_FROZEN_COMPLEX,
            source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
            coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
            complex_sha256=rules.APPROVED_COMPLEX_SHA256[TARGETS[1]],
            freeze_sha256=rules.APPROVED_FREEZE_SHA256,
        )
    )
    rows.append(foreign)
    # A not-run row must stay in the denominator.  Legacy rows are tested
    # below: real mode refuses them rather than silently mixing populations.
    not_run = dict(rows[0], file="notrun.pkl", status="NOT_RUN")
    rows.append(not_run)
    for row in rows:
        row["eligibility"] = rules.decide_with_pins(row).eligibility

    input_path = tmp_path / "rows.tsv"
    fieldnames = list(dict.fromkeys([key for row in rows for key in row]))
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    out_dir = tmp_path / "derived"
    completed = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "r7" / "derive_selection_rules.py"),
            "--rows",
            str(input_path),
            "--out-dir",
            str(out_dir),
            "--mode",
            "real",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    derived = list(
        csv.DictReader(
            (out_dir / "eligibility.rows.tsv").open("r", encoding="utf-8", newline=""),
            delimiter="\t",
        )
    )
    assert len(derived) == len(rows)
    by_file = {row["file"]: row["eligibility"] for row in derived}
    assert by_file["1gpk_unique.pkl"] == rules.PRIMARY
    assert by_file["synthetic.pkl"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert by_file["foreign.pkl"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert by_file["notrun.pkl"] == rules.EXCLUDED_NOT_RUN
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["total_rows"] == len(rows)
    assert summary["approved_pins"]["applied"] is True
    total = (
        summary["primary"]
        + summary["sensitivity_mapping_ambiguous"]
        + summary["sensitivity_element_only"]
        + summary["uniqueness_unverified"]
        + summary["copy_equivalence_unverified"]
        + summary["legacy_diagnostic"]
        + sum(summary["exclusions"].values())
    )
    assert total == summary["total_rows"]

    # Real-mode recomputation refuses a legacy-contract row and writes no
    # population output (mismatch.json only).
    legacy = dict(rows[0], file="legacy.pkl", metric_contract="r7-1b5-correspondence/1.0.0")
    legacy["eligibility"] = rules.LEGACY_DIAGNOSTIC
    legacy_path = tmp_path / "legacy-rows.tsv"
    with legacy_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerow(legacy)
    refused_out = tmp_path / "refused"
    refused = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "r7" / "derive_selection_rules.py"),
            "--rows",
            str(legacy_path),
            "--out-dir",
            str(refused_out),
            "--mode",
            "real",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert refused.returncode == 4
    assert not (refused_out / "summary.json").exists()
    assert not (refused_out / "eligibility.rows.tsv").exists()
    mismatch = json.loads((refused_out / "mismatch.json").read_text(encoding="utf-8"))
    assert mismatch["status"] == "MISMATCH"
    assert any(item["kind"] == "metric_contract_mismatch" for item in mismatch["mismatches"])


# ---------------------------------------------------------------------------
# Runner execution control: escaping, failure-row completion, run-id identity
# ---------------------------------------------------------------------------


def test_runner_tsv_escape_and_failure_row_contract_completion(tmp_path, monkeypatch):
    rows = [
        _row("1gpk", "1gpk_a.pdb"),
        _row("1gpk", "1gpk_b.pdb"),
        _row("1gpk", "1gpk_c.pdb"),
        _row("2xb8", "2xb8_a.pdb"),
        _row("2xb8", "2xb8_b.pdb"),
    ]

    def loader(path, **kwargs):
        if path.name == "1gpk_b.pdb":
            raise RuntimeError("synthetic\tboom\nsecond line")
        if path.name == "2xb8_a.pdb":
            raise PayloadFormatMismatchError("synthetic format mismatch")
        return _meta()

    record, out_dir = _run_batch(tmp_path, monkeypatch, rows=rows, loader=loader)
    assert record["total_rows"] == 5
    assert record["pass"] + record["failed"] + record["format_mismatch"] + record["not_run"] == 5
    table = out_dir / "run-wave3-run.rows.tsv"
    with table.open("r", encoding="utf-8", newline="") as handle:
        parsed = list(csv.reader(handle, delimiter="\t"))
    header = parsed[0]
    assert len(header) == len(runner.ROW_COLUMNS)
    assert all(len(line) == len(runner.ROW_COLUMNS) for line in parsed), [
        len(line) for line in parsed
    ]
    header_index = {name: index for index, name in enumerate(header)}
    for line in parsed[1:]:
        assert line[header_index["eligibility"]], line
        assert line[header_index["metric_contract"]] == CURRENT_CONTRACT, line
    failed = [line for line in parsed[1:] if line[header_index["status"]] == "FAILED"]
    assert failed and "boom" in failed[0][header_index["detail"]]
    assert all(
        "\n" not in field for line in parsed[1:] for field in line
    )


def test_same_run_id_reentry_and_bad_preflight_preserve_completed_artifacts(
    tmp_path, monkeypatch
):
    rows = [_row("1gpk", "1gpk_a.pdb")]
    record, out_dir = _run_batch(
        tmp_path, monkeypatch, rows=rows, loader=lambda path, **kwargs: _meta()
    )
    assert record["status"] == "COMPLETED"
    before = {
        path.relative_to(out_dir).as_posix(): path.read_bytes()
        for path in out_dir.iterdir()
        if path.is_file()
    }

    def refuse(*args, **kwargs):
        raise runner.PreflightError("synthetic bad preflight")

    monkeypatch.setattr(runner, "validate_inputs", refuse)
    # A preflight failure for an already-completed run-id must not overwrite the
    # completed record/rows: the single-use check refuses it before validation.
    with pytest.raises(runner.ClaimError):
        runner.run_coordinate_batch(
            manifest_path=tmp_path / "manifest.tsv",
            data_dir=tmp_path / "data",
            out_dir=out_dir,
            run_id="wave3-run",
            user_site="/nonexistent-synthetic-site",
            complex_freeze_path=tmp_path / "complex-freeze.json",
            loader=lambda path, **kwargs: (_ for _ in ()).throw(
                AssertionError("bad preflight must not read payload")
            ),
        )
    after = {
        path.relative_to(out_dir).as_posix(): path.read_bytes()
        for path in out_dir.iterdir()
        if path.is_file()
    }
    assert after == before
    stored = json.loads((out_dir / "run-wave3-run.json").read_text(encoding="utf-8"))
    assert stored["status"] == "COMPLETED"

    # A fresh (unused) run-id with a bad preflight writes only the failure
    # sidecar: no claim, no result JSON, no rows TSV.
    fresh_out = tmp_path / "bad-preflight-out"
    failure = runner.run_coordinate_batch(
        manifest_path=tmp_path / "manifest.tsv",
        data_dir=tmp_path / "data",
        out_dir=fresh_out,
        run_id="wave3-bad-preflight",
        user_site="/nonexistent-synthetic-site",
        complex_freeze_path=tmp_path / "complex-freeze.json",
        loader=lambda path, **kwargs: (_ for _ in ()).throw(
            AssertionError("bad preflight must not read payload")
        ),
    )
    assert failure["status"] == "ABORTED_PREFLIGHT"
    assert not (fresh_out / "run-wave3-bad-preflight.claim").exists()
    assert not (fresh_out / "run-wave3-bad-preflight.json").exists()
    assert not (fresh_out / "run-wave3-bad-preflight.rows.tsv").exists()
    sidecar = json.loads(
        (fresh_out / "run-wave3-bad-preflight.preflight-failure.json").read_text(
            encoding="utf-8"
        )
    )
    assert sidecar["status"] == "ABORTED_PREFLIGHT"
    assert "synthetic bad preflight" in sidecar["reason"]


def test_concurrent_same_run_id_second_attempt_is_refused(tmp_path, monkeypatch):
    rows = [_row("1gpk", "1gpk_a.pdb")]
    started = threading.Event()
    release = threading.Event()
    errors: list[BaseException] = []
    records: list[dict] = []

    def slow_loader(path, **kwargs):
        started.set()
        release.wait(timeout=5.0)
        return _meta()

    def first():
        try:
            records.append(
                _run_batch(
                    tmp_path,
                    monkeypatch,
                    rows=rows,
                    loader=slow_loader,
                    run_id="wave3-concurrent",
                )[0]
            )
        except BaseException as exc:  # pragma: no cover - test failure path
            errors.append(exc)

    thread = threading.Thread(target=first)
    thread.start()
    assert started.wait(timeout=5.0)
    with pytest.raises(runner.ClaimError):
        _run_batch(
            tmp_path,
            monkeypatch,
            rows=rows,
            loader=lambda path, **kwargs: _meta(),
            run_id="wave3-concurrent",
        )
    release.set()
    thread.join(timeout=10.0)
    assert not thread.is_alive()
    assert not errors
    assert records and records[0]["status"] == "COMPLETED"


def test_default_budget_is_the_wave3_900_second_budget():
    assert runner.DEFAULT_BUDGET_SECONDS == 900.0


def test_runner_rejects_missing_pin_on_real_target_row():
    # Existing REV7 tests cover synthetic/foreign frame rejection; add the
    # unpinned-target case so a missing target pin is fail-closed too.
    from betelgeuze_engine_v2.docking.ligand_reference_connectivity import (
        parse_conect_bonds,
    )
    from betelgeuze_engine_v2.docking.ligand_residue_correspondence import (
        parse_protein_atoms,
        parse_residue_coords,
        parse_residues,
    )

    pdb = _pdb()
    complex_data = {
        "residues": parse_residues(pdb),
        "residue_coords": parse_residue_coords(pdb),
        "residue_bonds": parse_conect_bonds(pdb),
        "protein": parse_protein_atoms(pdb),
        "frame_evidence": contract.make_frame_evidence(
            kind=contract.FRAME_KIND_FROZEN_COMPLEX,
            source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
            coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
            complex_sha256=rules.APPROVED_COMPLEX_SHA256["1gpk"],
            freeze_sha256=rules.APPROVED_FREEZE_SHA256,
        ),
    }
    row = runner.evaluate_row(
        _meta(),
        complex_data,
        target="9xyz",
        role="numbered_candidate",
        file_name="9xyz_a.pdb",
    )
    assert row["eligibility"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
