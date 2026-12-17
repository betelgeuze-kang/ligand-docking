"""Independent Wave 5 QA: accounting invariants over the stored REV7 rows.

Read-only test.  It never writes the evidence file and never loads molecules.
It checks the frozen REV7 truth AND the shape of the counter fix contract,
whichever is present in a given rows file:

* legacy 35-column file (the stored REV7 artifact): frozen eligibility reading
  (visited == total, literal exhaustive == "true") and the known legacy
  over-claim (231 rows claim exhaustive == "true" while visited < total);
* fixed file (40 columns = 35 + enumeration_total, enumeration_visited,
  graph_valid_count, graph_rejected_count, rmsd_evaluated_count): typed
  counter invariants required by the R7 correspondence contract.
"""

from __future__ import annotations

import collections
import csv
import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ROWS_PATH = ROOT / "r7-evidence" / "r7-1a3b-rev7" / "run-r7-1a3b-rev7-001.rows.tsv"

PRIMARY = "PRIMARY"
SENS = "SENSITIVITY_MAPPING_AMBIGUOUS"
COPY = "COPY_EQUIVALENCE_UNVERIFIED"
UNIQUENESS = "UNIQUENESS_UNVERIFIED"
ALIAS = "EXCLUDED_REFERENCE_ALIAS"
ELIGIBILITIES = (PRIMARY, SENS, COPY, UNIQUENESS, ALIAS)

NEW_COLUMNS = (
    "enumeration_total",
    "enumeration_visited",
    "graph_valid_count",
    "graph_rejected_count",
    "rmsd_evaluated_count",
)


def _load_rows(path: Path = ROWS_PATH):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        return list(reader), list(reader.fieldnames or ())


@pytest.fixture(scope="module")
def legacy_rows():
    rows, header = _load_rows()
    if not ROWS_PATH.is_file():
        pytest.skip("stored REV7 rows file is not present")
    if any(column in header for column in NEW_COLUMNS):
        pytest.skip("stored file carries the fixed counters; covered by the fixed-file tests")
    return rows, header


@pytest.fixture(scope="module")
def all_rows():
    if not ROWS_PATH.is_file():
        pytest.skip("stored REV7 rows file is not present")
    rows, header = _load_rows()
    return rows, header


def test_stored_rev7_file_is_present_and_stable(all_rows):
    rows, header = all_rows
    before = hashlib.sha256(ROWS_PATH.read_bytes()).hexdigest()
    assert len(rows) == 370
    assert len(header) in (35, 40), f"unexpected column count {len(header)}"
    if len(header) == 35:
        assert not any(column in header for column in NEW_COLUMNS)
    else:
        assert all(column in header for column in NEW_COLUMNS)
    # reading is side-effect free: the digest is unchanged after loading
    assert hashlib.sha256(ROWS_PATH.read_bytes()).hexdigest() == before


def test_eligibility_classes_partition_all_rows(all_rows):
    rows, _ = all_rows
    counts = collections.Counter(row["eligibility"] for row in rows)
    assert set(counts) <= set(ELIGIBILITIES)
    assert counts == {
        PRIMARY: 135,
        SENS: 126,
        COPY: 71,
        UNIQUENESS: 28,
        ALIAS: 10,
    }
    assert sum(counts.values()) == len(rows) == 370


def test_status_partition_and_failed_breakdown(all_rows):
    rows, _ = all_rows
    status = collections.Counter(row["status"] for row in rows)
    assert status == {"PASS": 227, "AMBIGUOUS": 73, "FAILED": 70}
    failed = collections.Counter(
        row["eligibility"] for row in rows if row["status"] == "FAILED"
    )
    assert failed == {SENS: 47, UNIQUENESS: 21, ALIAS: 2}
    assert sum(failed.values()) == status["FAILED"] == 70
    # no PRIMARY row failed: the primary denominator is never a failure artifact
    assert failed.get(PRIMARY, 0) == 0


def test_primary_denominators_are_per_target(all_rows):
    rows, _ = all_rows
    primary_by_target = collections.Counter(
        row["target"] for row in rows if row["eligibility"] == PRIMARY
    )
    # the ONLY eligible targets in REV7; report them separately, never pooled
    assert primary_by_target == {"1gpk": 64, "3b27": 71}
    all_by_target = collections.Counter(row["target"] for row in rows)
    assert all_by_target == {"1gpk": 66, "3b27": 73, "3uo4": 87, "4ivc": 73, "2xb8": 71}
    assert primary_by_target["1gpk"] < all_by_target["1gpk"]
    assert primary_by_target["3b27"] < all_by_target["3b27"]
    # 3 targets have zero PRIMARY rows; aggregating over targets would be misleading
    assert sum(primary_by_target.values()) == 135


def test_primary_rows_have_complete_enumeration(legacy_rows):
    rows, _ = legacy_rows
    primary = [row for row in rows if row["eligibility"] == PRIMARY]
    assert len(primary) == 135
    assert all(int(row["visited"]) == int(row["total"]) for row in primary)
    assert all(int(row["total"]) > 0 for row in primary)
    assert all(row["exhaustive"] == "true" for row in primary)
    assert all(row["role"] == "numbered_candidate" for row in primary)


def test_legacy_exhaustive_overclaim_is_measured(legacy_rows):
    """The O1 defect: legacy ``exhaustive`` is true even when visited < total."""

    rows, _ = legacy_rows
    assert collections.Counter(row["exhaustive"] for row in rows) == {"true": 370}
    short = [row for row in rows if int(row["visited"]) < int(row["total"])]
    full = [row for row in rows if int(row["visited"]) == int(row["total"])]
    assert len(short) == 231
    assert len(full) == 139
    # every over-claiming row is a non-PRIMARY row; no fixed row claims exhaustion
    assert not any(row["eligibility"] == PRIMARY for row in short)
    # ALIAS rows can have visited == total without being PRIMARY (excluded first)
    alias_full = [
        row
        for row in rows
        if row["eligibility"] == ALIAS and int(row["visited"]) == int(row["total"])
    ]
    assert len(alias_full) == 4
    # legacy column ``visited`` is the graph-valid alias, so it can be < total
    assert all(int(row["visited"]) >= 0 for row in rows)


def test_legacy_failed_rows_show_incomplete_enumeration(legacy_rows):
    rows, _ = legacy_rows
    failed = [row for row in rows if row["status"] == "FAILED"]
    assert len(failed) == 70
    assert all(int(row["visited"]) < int(row["total"]) for row in failed)
    # failures always stay out of the PRIMARY denominator
    assert not any(row["eligibility"] == PRIMARY for row in failed)


def test_uniqueness_class_is_never_exhaustive_in_legacy_reading(legacy_rows):
    rows, _ = legacy_rows
    uni = [row for row in rows if row["eligibility"] == UNIQUENESS]
    assert len(uni) == 28
    assert all(int(row["visited"]) < int(row["total"]) for row in uni)
    # the frozen legacy reading of eligibility is unchanged by the counter fix
    assert all(row["exhaustive"] == "true" for row in uni)


def test_2xb8_primary_denominator_is_empty(legacy_rows):
    rows, _ = legacy_rows
    rows_2xb8 = [row for row in rows if row["target"] == "2xb8"]
    assert len(rows_2xb8) == 71
    assert not any(row["eligibility"] == PRIMARY for row in rows_2xb8)
    passing = [row for row in rows_2xb8 if row["status"] == "PASS"]
    assert len(passing) == 1
    assert passing[0]["file"] == "2xb8_776"
    assert passing[0]["eligibility"] == SENS


def test_primary_denominator_totals_never_include_failed_rows(all_rows):
    rows, _ = all_rows
    eligible = [row for row in rows if row["eligibility"] in (PRIMARY, SENS, COPY, UNIQUENESS)]
    assert len(eligible) == 360
    excluded = [row for row in rows if row["eligibility"] == ALIAS]
    assert len(excluded) == 10
    # aliases are excluded first: 6 pass / 2 ambiguous / 2 failed, none becomes
    # PRIMARY even when visited == total
    assert collections.Counter(row["status"] for row in excluded) == {
        "PASS": 6,
        "AMBIGUOUS": 2,
        "FAILED": 2,
    }


# --- fixed (40-column) contract checks, only when a fixed file is supplied ----

def test_fixed_file_counter_invariants(tmp_path):
    """Apply Agent A's fixed counter contract to a fixed 40-column rows file.

    The stored REV7 artifact is legacy (35 columns).  If the stored file already
    carries the new columns, check it directly; otherwise skip and let the
    dedicated contract tests cover the invariant implementation.
    """

    rows, header = _load_rows()
    if not any(column in header for column in NEW_COLUMNS):
        pytest.skip("stored REV7 rows file is legacy 35-column format")
    assert all(column in header for column in NEW_COLUMNS)
    for index, row in enumerate(rows, start=2):
        total = int(row["enumeration_total"])
        visited = int(row["enumeration_visited"])
        valid = int(row["graph_valid_count"])
        rejected = int(row["graph_rejected_count"])
        rmsd = int(row["rmsd_evaluated_count"])
        exhaustive = row["exhaustive"] == "true"
        assert visited == valid + rejected, f"row {index}: visited != valid + rejected"
        assert total >= visited, f"row {index}: total < visited"
        assert rmsd <= valid, f"row {index}: rmsd > valid"
        if total > 0:
            assert exhaustive == (visited == total), f"row {index}: exhaustive wrong"
        else:
            assert (visited, valid, rejected, rmsd) == (0, 0, 0, 0), (
                f"row {index}: empty enumeration must be all-zero"
            )
            assert exhaustive is False
        assert int(row["visited"]) == valid
        assert int(row["total"]) == total


def test_correspondence_contract_exposes_new_counters():
    """The fix must expose the six counters in the correspondence contract."""

    from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract

    result_type = getattr(contract, "CorrespondenceResult", None)
    assert result_type is not None
    missing = [
        name
        for name in (
            "enumeration_total",
            "enumeration_visited",
            "graph_valid_count",
            "graph_rejected_count",
            "rmsd_evaluated_count",
        )
        if name not in getattr(result_type, "__dataclass_fields__", {})
    ]
    if missing:
        pytest.skip(
            "NOT_YET_PRESENT: Agent A counter fix not landed; missing " + ", ".join(missing)
        )
    # every new counter must be an int field defaulting to 0 or a real count
    for name in (
        "enumeration_total",
        "enumeration_visited",
        "graph_valid_count",
        "graph_rejected_count",
        "rmsd_evaluated_count",
    ):
        field = result_type.__dataclass_fields__[name]
        assert field.type in ("int", int), f"{name} must be typed int"
