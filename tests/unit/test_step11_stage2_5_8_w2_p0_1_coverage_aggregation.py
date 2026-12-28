from __future__ import annotations

import copy
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks/docking_search_v2"))

import step11_stage2_5_8_w2_p0_1_coverage_aggregation as agg  # noqa: E402


@pytest.fixture(scope="module")
def bundle() -> dict:
    return agg.load_upstream_bundle()


@pytest.fixture(scope="module")
def aggregation(bundle: dict) -> dict:
    return agg.aggregate_position_ledger(
        copy.deepcopy(bundle["pair_rows"]),
        copy.deepcopy(bundle["ledger_rows"]),
    )


def test_frozen_upstream_sources_are_verified(bundle: dict) -> None:
    assert bundle["source_infos"][agg.UPSTREAM_POSITION_LEDGER]["sha256"] == (
        agg.UPSTREAM_POSITION_LEDGER_SHA256
    )
    assert bundle["source_infos"][agg.UPSTREAM_PAIR_RESULTS]["sha256"] == (
        agg.UPSTREAM_PAIR_RESULTS_SHA256
    )
    assert len(bundle["pair_rows"]) == 8
    assert len(bundle["ledger_rows"]) == 88
    assert all(
        info["upstream_manifest_entry_verified"]
        for info in bundle["source_infos"].values()
    )


def test_dynamic_reaggregation_restores_a03_weak_subtotal(
    aggregation: dict,
) -> None:
    rows = aggregation["pair_rows"]
    assert [row["pair_id"] for row in rows] == list(agg.EXPECTED_PAIR_IDS)
    by_pair = {row["pair_id"]: row for row in rows}
    a03 = by_pair["M56_A03"]
    assert a03["DOMAIN_ALIGNED_NO_POCKET_OVERLAP"] == 20
    assert a03["PARTIAL_DOMAIN_POCKET_OVERLAP"] == 12
    assert a03["WEAK_DOMAIN_NO_POCKET_SUPPORT"] == 18
    assert sum(a03[category] for category in agg.POSITION_CATEGORIES) == 50
    assert a03["total_positions"] == 50
    assert a03["named_positions_all_categories"] == 50
    assert a03["legacy_named_positions_without_weak"] == 32
    assert a03["unrepresented_positions"] == 0
    assert all(
        row["named_positions_all_categories"] == row["total_positions"]
        for row in rows
    )
    assert all(row["unrepresented_positions"] == 0 for row in rows)
    totals = aggregation["totals"]
    assert totals["pair_count"] == 8
    assert totals["total_positions"] == 88
    assert totals["named_positions_all_categories"] == 88
    assert totals["legacy_named_positions_without_weak"] == 70
    assert totals["category_counts"] == {
        "SUPPORTED_DOMAIN_POCKET_OVERLAP": 26,
        "PARTIAL_DOMAIN_POCKET_OVERLAP": 14,
        "DOMAIN_ALIGNED_NO_POCKET_OVERLAP": 21,
        "INDETERMINATE_WEAK_DOMAIN_POCKET": 8,
        "WEAK_DOMAIN_NO_POCKET_SUPPORT": 18,
        "NO_DOMAIN_HIT": 1,
    }
    assert totals["gate_pass_count"] == 6
    assert totals["label_match_count"] == 4
    assert totals["gate_pass_and_label_match_count"] == 4
    assert totals["failed_gate_pair_ids"] == ["M56_A02", "M56_N01"]
    assert totals["label_mismatch_pair_ids"] == [
        "M56_A02",
        "M56_N01",
        "M56_P01",
        "M56_P02",
    ]
    assert aggregation["dedicated_column_checks"]["m56_a03"] == {
        "DOMAIN_ALIGNED_NO_POCKET_OVERLAP": 20,
        "PARTIAL_DOMAIN_POCKET_OVERLAP": 12,
        "WEAK_DOMAIN_NO_POCKET_SUPPORT": 18,
        "sum": 50,
        "total_positions": 50,
    }


def test_missing_ledger_row_or_pair_is_rejected(bundle: dict) -> None:
    pair_rows = copy.deepcopy(bundle["pair_rows"])
    ledger = copy.deepcopy(bundle["ledger_rows"])
    weak_index = next(
        index
        for index, row in enumerate(ledger)
        if row["pair_id"] == "M56_A03"
        and row["position_primary_call"] == "WEAK_DOMAIN_NO_POCKET_SUPPORT"
    )
    without_row = ledger[:weak_index] + ledger[weak_index + 1 :]
    with pytest.raises(agg.CoverageAggregationError, match="denominator mismatch"):
        agg.aggregate_position_ledger(pair_rows, without_row)
    without_a03 = [row for row in ledger if row["pair_id"] != "M56_A03"]
    with pytest.raises(agg.CoverageAggregationError, match="missing from position ledger"):
        agg.aggregate_position_ledger(pair_rows, without_a03)


def test_duplicate_position_and_site_combination_are_rejected(bundle: dict) -> None:
    pair_rows = copy.deepcopy(bundle["pair_rows"])
    ledger = copy.deepcopy(bundle["ledger_rows"])
    with pytest.raises(agg.CoverageAggregationError, match="duplicate pair_position_id"):
        agg.aggregate_position_ledger(pair_rows, ledger + [copy.deepcopy(ledger[0])])
    duplicate_combination = copy.deepcopy(ledger[0])
    duplicate_combination["pair_position_id"] = "M56_A01:UNIQUE_DUP_SITE_COMBO"
    with pytest.raises(agg.CoverageAggregationError, match="duplicate site combination"):
        agg.aggregate_position_ledger(pair_rows, ledger + [duplicate_combination])


def test_new_unknown_or_unrepresented_call_is_rejected(bundle: dict) -> None:
    pair_rows = copy.deepcopy(bundle["pair_rows"])
    for bad_call, expected_error in (
        ("NEW_UNCLASSIFIED_CALL", "unclassified/new position call"),
        ("NONCONTACT_CANDIDATE_CHAIN", "allowed but unrepresented position call"),
        ("", "unclassified/new position call"),
    ):
        ledger = copy.deepcopy(bundle["ledger_rows"])
        ledger[0]["position_primary_call"] = bad_call
        ledger[0]["position_observed_call"] = bad_call
        ledger[0]["recomputed_call"] = bad_call
        with pytest.raises(agg.CoverageAggregationError, match=expected_error):
            agg.aggregate_position_ledger(pair_rows, ledger)


def test_denominator_and_pair_metadata_tamper_is_rejected(bundle: dict) -> None:
    ledger = copy.deepcopy(bundle["ledger_rows"])
    pair_rows = copy.deepcopy(bundle["pair_rows"])
    pair_rows[0]["position_count"] = "3"
    with pytest.raises(agg.CoverageAggregationError, match="denominator mismatch"):
        agg.aggregate_position_ledger(pair_rows, ledger)
    pair_rows = copy.deepcopy(bundle["pair_rows"])
    with pytest.raises(agg.CoverageAggregationError, match="pair row denominator mismatch"):
        agg.aggregate_position_ledger(pair_rows[:7], ledger)
    pair_rows = copy.deepcopy(bundle["pair_rows"])
    a02 = next(row for row in pair_rows if row["pair_id"] == "M56_A02")
    a02["gate_pass"] = "True"
    a02["gate_pass_and_label_match"] = "False"
    with pytest.raises(agg.CoverageAggregationError, match="gate pass denominator mismatch"):
        agg.aggregate_position_ledger(pair_rows, ledger)


def test_inconsistent_position_call_columns_are_rejected(bundle: dict) -> None:
    pair_rows = copy.deepcopy(bundle["pair_rows"])
    ledger = copy.deepcopy(bundle["ledger_rows"])
    original = ledger[0]["position_primary_call"]
    alternate = (
        "PARTIAL_DOMAIN_POCKET_OVERLAP"
        if original != "PARTIAL_DOMAIN_POCKET_OVERLAP"
        else "NO_DOMAIN_HIT"
    )
    ledger[0]["recomputed_call"] = alternate
    with pytest.raises(agg.CoverageAggregationError, match="position call columns inconsistent"):
        agg.aggregate_position_ledger(pair_rows, ledger)


def test_central_coverage_is_crosscheck_only_and_not_a_source(
    aggregation: dict,
) -> None:
    central_path = agg.DEFAULT_CENTRAL_COVERAGE
    if not central_path.is_file():
        pytest.skip("central coverage.csv unavailable in this checkout")
    rows = list(csv.DictReader(central_path.open(encoding="utf-8", newline="")))
    crosscheck = agg.crosscheck_central_coverage(
        aggregation["pair_rows"],
        rows,
        central_sha256=agg.sha256_file(central_path),
    )
    assert crosscheck["used_as_aggregation_source"] is False
    assert crosscheck["all_match"] is True
    assert crosscheck["pair_count_compared"] == 8
    assert crosscheck["differences"] == []
    tampered = [dict(row) for row in rows]
    tampered[0]["total"] = "999"
    mismatch = agg.crosscheck_central_coverage(
        aggregation["pair_rows"],
        tampered,
        central_sha256=agg.sha256_file(central_path),
    )
    assert mismatch["all_match"] is False
    assert mismatch["differences"]
    # Cross-check must not mutate or replace the ledger-derived aggregation.
    assert aggregation["totals"]["total_positions"] == 88
    assert aggregation["pair_rows"][0]["total_positions"] == 2


def test_dedicated_tsv_column_and_writer_verification(tmp_path: Path) -> None:
    central = agg.DEFAULT_CENTRAL_COVERAGE
    result = agg.write_artifacts(
        tmp_path,
        central_coverage=central if central.is_file() else None,
    )
    assert result["status"] == "AUDIT_WRITTEN"
    tsv_path = tmp_path / agg.COVERAGE_TSV
    header = tsv_path.read_text(encoding="utf-8").splitlines()[0].split("\t")
    assert "WEAK_DOMAIN_NO_POCKET_SUPPORT" in header
    rows = list(csv.DictReader(tsv_path.open(encoding="utf-8"), delimiter="\t"))
    assert len(rows) == 8
    a03 = next(row for row in rows if row["pair_id"] == "M56_A03")
    assert a03["WEAK_DOMAIN_NO_POCKET_SUPPORT"] == "18"
    assert a03["PARTIAL_DOMAIN_POCKET_OVERLAP"] == "12"
    assert a03["DOMAIN_ALIGNED_NO_POCKET_OVERLAP"] == "20"
    assert a03["total_positions"] == "50"
    summary = json.loads((tmp_path / agg.SUMMARY_JSON).read_text(encoding="utf-8"))
    assert summary["headline"]["gate_pass_count"] == 6
    assert summary["headline"]["label_match_count"] == 4
    assert summary["headline"]["gate_pass_and_label_match_count"] == 4
    verified = agg.verify_artifacts(
        tmp_path,
        central_coverage=central if central.is_file() else None,
    )
    assert verified["status"] == "VERIFIED_EVIDENCE_AND_REAGGREGATION"
    assert verified["files_verified"] == 4
    # Tampering with a committed byte must fail manifest verification.
    tsv_path.write_text(
        tsv_path.read_text(encoding="utf-8").replace("M56_A03", "M56_A0X", 1),
        encoding="utf-8",
    )
    with pytest.raises(agg.CoverageAggregationError, match="manifest (byte|sha) mismatch"):
        agg.verify_artifacts(
            tmp_path,
            central_coverage=central if central.is_file() else None,
        )


def test_committed_evidence_verifies_without_network_or_central_file() -> None:
    for name in (*agg.OUTPUT_FILES, agg.MANIFEST_JSON):
        assert (agg.EVIDENCE_DIR / name).is_file(), f"missing committed evidence: {name}"
    result = agg.verify_artifacts(
        agg.EVIDENCE_DIR,
        central_coverage=None,
    )
    assert result["status"] == "VERIFIED_EVIDENCE_AND_REAGGREGATION"
    assert result["files_verified"] == 4
    assert result["pair_count"] == 8
    assert result["position_count"] == 88
    assert result["m56_a03_weak_count"] == 18
    assert result["gate_pass"] == 6
    assert result["label_match"] == 4
    assert result["joint_success"] == 4
    summary = json.loads(
        (agg.EVIDENCE_DIR / agg.SUMMARY_JSON).read_text(encoding="utf-8")
    )
    assert summary["input_integrity_guard"]["central_coverage_used_as_source"] is False
    assert summary["input_integrity_guard"]["ledger_guard"]["ledger_rows"] == 88
    assert summary["dedicated_weak_column"]["m56_a03"][
        "WEAK_DOMAIN_NO_POCKET_SUPPORT"
    ] == 18
    report = (agg.EVIDENCE_DIR / agg.REPORT_MD).read_text(encoding="utf-8")
    assert "WEAK_DOMAIN_NO_POCKET_SUPPORT" in report
    assert "20 + 12 + 18 = 50" in report
    assert "6/8" in report and "4/8" in report


def test_zero_torch_import() -> None:
    code = (
        "import sys; sys.modules['torch'] = None; "
        "sys.path.insert(0, 'benchmarks/docking_search_v2'); "
        "import step11_stage2_5_8_w2_p0_1_coverage_aggregation as a; "
        "print(a.TASK_ID)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert proc.stdout.strip() == agg.TASK_ID
