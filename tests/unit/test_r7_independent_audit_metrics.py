"""Unit tests for the independent R7 evaluation-metrics audit tool (synthetic tables)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.r7 import audit_r7_metrics as metrics


def _write_tsv(path: Path, header, rows) -> Path:
    lines = ["\t".join(header)]
    for row in rows:
        lines.append("\t".join(str(cell) for cell in row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _rank_table(tmp_path: Path, rows, header=("target", "candidate_id", "rank", "native_rmsd")):
    return _write_tsv(tmp_path / "ranks.tsv", list(header), rows)


# ---------------------------------------------------------------------------
# Top-k accuracy
# ---------------------------------------------------------------------------


def test_top1_and_top5_hit_semantics():
    rows = [
        {"target": "T1", "candidate_id": "c1", "rank": 1, "native_rmsd": 5.0},
        {"target": "T1", "candidate_id": "c2", "rank": 2, "native_rmsd": 1.0},
        {"target": "T2", "candidate_id": "c3", "rank": 1, "native_rmsd": 0.5},
        {"target": "T3", "candidate_id": "c4", "rank": 1, "native_rmsd": 9.0},
    ]
    report = metrics.topk_accuracy(rows, ks=[1, 5])
    assert report["topk"]["top_1"] == {
        "k": 1,
        "hits": 1,
        "evaluated_targets": 3,
        "accuracy": pytest.approx(1 / 3),
        "hit_targets": ["T2"],
    }
    assert report["topk"]["top_5"]["hits"] == 2
    assert report["topk"]["top_5"]["hit_targets"] == ["T1", "T2"]
    assert report["evaluated_targets"] == ["T1", "T2", "T3"]
    assert report["complete"] is True


def test_threshold_is_inclusive_and_configurable():
    rows = [{"target": "T", "candidate_id": "c", "rank": 1, "native_rmsd": 2.0}]
    assert metrics.topk_accuracy(rows)["topk"]["top_1"]["hits"] == 1
    assert metrics.topk_accuracy(rows, threshold=1.99)["topk"]["top_1"]["hits"] == 0


def test_ranking_order_uses_rank_then_proposal_then_candidate():
    rows = [
        {"target": "T", "candidate_id": "z", "rank": 1, "native_rmsd": 9.0, "proposal_index": 1},
        {"target": "T", "candidate_id": "a", "rank": 1, "native_rmsd": 1.0, "proposal_index": 0},
        {"target": "T", "candidate_id": "b", "rank": 2, "native_rmsd": 0.1},
    ]
    report = metrics.topk_accuracy(rows, ks=[1])
    assert report["targets"]["T"]["top_k_candidates"]["top_1"] == ["a"]
    assert report["targets"]["T"]["hits"]["top_1"] is True
    assert report["targets"]["T"]["best_native_rmsd"] == 0.1


def test_duplicate_candidate_is_a_hard_error():
    rows = [
        {"target": "T", "candidate_id": "c", "rank": 1, "native_rmsd": 1.0},
        {"target": "T", "candidate_id": "c", "rank": 2, "native_rmsd": 1.0},
    ]
    with pytest.raises(metrics.MetricsAuditError, match="duplicate"):
        metrics.topk_accuracy(rows)


def test_declared_denominator_preserves_missing_targets():
    rows = [{"target": "T1", "candidate_id": "c", "rank": 1, "native_rmsd": 0.5}]
    report = metrics.topk_accuracy(rows, denominator=["T1", "T2"])
    assert report["missing_targets"] == ["T2"]
    assert report["evaluated_targets"] == ["T1"]
    assert report["complete"] is False
    assert report["topk"]["top_1"]["evaluated_targets"] == 1


def test_candidate_outside_declared_denominator_is_a_crossing_error():
    rows = [{"target": "OTHER", "candidate_id": "c", "rank": 1, "native_rmsd": 0.5}]
    with pytest.raises(metrics.MetricsAuditError, match="outside the declared denominator"):
        metrics.topk_accuracy(rows, denominator=["T1"])
    with pytest.raises(metrics.MetricsAuditError, match="no evaluated targets"):
        metrics.topk_accuracy(rows, denominator=["T1"], strict_denominator=False)
    mixed = rows + [{"target": "T1", "candidate_id": "c2", "rank": 1, "native_rmsd": 0.5}]
    report = metrics.topk_accuracy(mixed, denominator=["T1"], strict_denominator=False)
    assert report["extra_targets"] == ["OTHER"]
    assert report["evaluated_targets"] == ["T1"]


def test_empty_declared_denominator_and_blank_target_are_errors():
    rows = [{"target": "T", "candidate_id": "c", "rank": 1, "native_rmsd": 0.5}]
    with pytest.raises(metrics.MetricsAuditError, match="empty"):
        metrics.topk_accuracy(rows, denominator=[])
    with pytest.raises(metrics.MetricsAuditError, match="blank"):
        metrics.topk_accuracy(rows, denominator=["T", " "])
    with pytest.raises(metrics.MetricsAuditError, match="duplicate target"):
        metrics.topk_accuracy(rows, denominator=["T", "T"])


@pytest.mark.parametrize("bad_ks", [[], [0], [-1]])
def test_invalid_top_k_values_are_rejected(bad_ks):
    rows = [{"target": "T", "candidate_id": "c", "rank": 1, "native_rmsd": 0.5}]
    with pytest.raises(metrics.MetricsAuditError):
        metrics.topk_accuracy(rows, ks=bad_ks)


@pytest.mark.parametrize("bad_threshold", [0.0, -1.0, float("nan"), float("inf")])
def test_invalid_thresholds_are_rejected(bad_threshold):
    rows = [{"target": "T", "candidate_id": "c", "rank": 1, "native_rmsd": 0.5}]
    with pytest.raises(metrics.MetricsAuditError):
        metrics.topk_accuracy(rows, threshold=bad_threshold)


@pytest.mark.parametrize(
    "overrides",
    [
        {"target": ""},
        {"candidate_id": ""},
        {"rank": ""},
        {"rank": "0"},
        {"rank": "1.5"},
        {"native_rmsd": ""},
        {"native_rmsd": "-0.1"},
        {"native_rmsd": "nan"},
        {"status": "FAILED"},
        {"proposal_index": "-1"},
    ],
)
def test_malformed_rank_rows_never_become_silent_misses(overrides):
    row = {"target": "T", "candidate_id": "c", "rank": 1, "native_rmsd": 1.0, **overrides}
    with pytest.raises(metrics.MetricsAuditError):
        metrics.topk_accuracy([row])


# ---------------------------------------------------------------------------
# RMSD summary
# ---------------------------------------------------------------------------


def test_rmsd_summary_known_values():
    report = metrics.rmsd_summary([4.0, 1.0, 2.0, 3.0])
    assert report["n"] == 4
    assert report["min"] == 1.0
    assert report["max"] == 4.0
    assert report["mean"] == pytest.approx(2.5)
    assert report["median"] == pytest.approx(2.5)
    assert report["p90"] == 4.0
    assert report["stdev"] == pytest.approx(1.290994, rel=1e-5)


def test_rmsd_summary_single_and_empty():
    assert metrics.rmsd_summary([])["n"] == 0
    single = metrics.rmsd_summary([0.0])
    assert single["n"] == 1
    assert single["stdev"] == 0.0


def test_rmsd_summary_does_not_drop_malformed_values():
    for bad in (float("nan"), float("inf"), -1.0, "x"):
        with pytest.raises(metrics.MetricsAuditError):
            metrics.rmsd_summary([1.0, bad])


# ---------------------------------------------------------------------------
# Inversion rate
# ---------------------------------------------------------------------------


def _ranking(rows):
    return [{"target": t, "candidate_id": c, "rank": r} for t, c, r in rows]


def test_inversion_rate_counts_pairwise_inversions():
    original = _ranking([("T", "a", 1), ("T", "b", 2), ("T", "c", 3)])
    # Successor order is b, c, a, so (a, b) and (a, c) are inverted pairs.
    successor = _ranking([("T", "a", 3), ("T", "b", 1), ("T", "c", 2)])
    report = metrics.inversion_rate_between(original, successor)
    assert report["pairs"] == 3
    assert report["inversions"] == 2
    assert report["inversion_rate"] == pytest.approx(2 / 3)
    assert report["top1_selection_changes"] == 1
    assert report["top1_selection_change_rate"] == pytest.approx(1.0)
    assert report["targets"]["T"]["original_top1_successor_rank"] == 3
    assert report["targets"]["T"]["pairs"] == 3


def test_inversion_rate_reversal():
    original = _ranking([("T", "a", 1), ("T", "b", 2), ("T", "c", 3)])
    reversed_ranking = _ranking([("T", "a", 3), ("T", "b", 2), ("T", "c", 1)])
    report = metrics.inversion_rate_between(original, reversed_ranking)
    assert report["pairs"] == 3
    assert report["inversions"] == 3  # order a,b,c -> c,b,a inverts all three pairs
    assert report["inversion_rate"] == pytest.approx(1.0)
    assert report["targets"]["T"]["inversion_rate"] == pytest.approx(1.0)


def test_inversion_rate_single_candidate_has_zero_pairs():
    original = _ranking([("T", "a", 1), ("U", "b", 1)])
    successor = _ranking([("T", "a", 1), ("U", "b", 1)])
    report = metrics.inversion_rate_between(original, successor)
    assert report["pairs"] == 0
    assert report["inversions"] == 0
    assert report["inversion_rate"] == pytest.approx(0.0)
    assert report["targets"]["T"]["pairs"] == 0


def test_inversion_rate_rejects_denominator_changes():
    original = _ranking([("T", "a", 1), ("T", "b", 2)])
    successor = _ranking([("T", "a", 1)])
    with pytest.raises(metrics.MetricsAuditError, match="candidate sets differ"):
        metrics.inversion_rate_between(original, successor)
    with pytest.raises(metrics.MetricsAuditError, match="target sets differ"):
        metrics.inversion_rate_between(original, _ranking([("U", "a", 1), ("U", "b", 2)]))


def test_inversion_rate_rejects_duplicate_ranks_and_candidates():
    with pytest.raises(metrics.MetricsAuditError, match="duplicate ranks"):
        metrics.inversion_rate_between(
            _ranking([("T", "a", 1), ("T", "b", 1)]),
            _ranking([("T", "a", 1), ("T", "b", 2)]),
        )
    with pytest.raises(metrics.MetricsAuditError, match="duplicate candidate"):
        metrics.inversion_rate_between(
            _ranking([("T", "a", 1), ("T", "a", 2)]),
            _ranking([("T", "a", 1), ("T", "b", 2)]),
        )


def test_inversion_rate_rejects_non_contiguous_ranks():
    with pytest.raises(metrics.MetricsAuditError, match="permutation"):
        metrics.inversion_rate_between(
            _ranking([("T", "a", 1), ("T", "b", 3)]),
            _ranking([("T", "a", 1), ("T", "b", 2)]),
        )


# ---------------------------------------------------------------------------
# Denominator accounting
# ---------------------------------------------------------------------------


def _denominator_record(**overrides):
    record = {
        "attempted": 10,
        "scored": 8,
        "failed": 2,
        "ineligible": 3,
        "not_attempted": 1,
    }
    record.update(overrides)
    return record


def test_denominator_report_consistent():
    report = metrics.denominator_report({"T1": _denominator_record()})
    assert report["consistent"] is True
    assert report["targets"]["T1"]["total"] == 14
    assert report["aggregate"]["total"] == 14
    assert report["violations"] == []


def test_denominator_accounting_violations_are_reported_not_clamped():
    bad = _denominator_record(scored=7)  # attempted 10 != 7 + 2
    report = metrics.denominator_report({"T1": bad, "T2": _denominator_record()})
    assert report["consistent"] is False
    assert "T1: attempted != scored + failed" in report["violations"]
    assert report["aggregate"]["attempted"] == 20
    assert report["aggregate"]["scored"] == 15


def test_denominator_total_mismatch_and_missing_bucket():
    report = metrics.denominator_report(
        {"T1": _denominator_record(total=99)}
    )
    assert "T1: total != attempted + ineligible + not_attempted" in report["violations"]
    with pytest.raises(metrics.MetricsAuditError, match="missing denominator bucket"):
        metrics.denominator_report({"T1": {"attempted": 1, "scored": 1}})


def test_denominator_negative_and_duplicate_targets_are_errors():
    with pytest.raises(metrics.MetricsAuditError, match=">= 0"):
        metrics.denominator_report({"T1": _denominator_record(scored=-1)})
    with pytest.raises(metrics.MetricsAuditError, match="duplicate denominator record"):
        metrics.denominator_report(
            [{"target": "T1", **_denominator_record()}, {"target": "T1", **_denominator_record()}]
        )


# ---------------------------------------------------------------------------
# Readers and CLI
# ---------------------------------------------------------------------------


def test_read_rank_table_accepts_scored_rows(tmp_path):
    path = _rank_table(
        tmp_path,
        [("T", "c1", 1, 0.5), ("T", "c2", 2, 1.5)],
    )
    rows = metrics.read_rank_table(path)
    assert [row["candidate_id"] for row in rows] == ["c1", "c2"]


@pytest.mark.parametrize(
    "header, rows",
    [
        (("target", "candidate_id"), [("T", "c")]),
        (("target", "candidate_id", "rank", "native_rmsd"), []),
    ],
)
def test_read_rank_table_rejects_bad_tables(tmp_path, header, rows):
    path = _write_tsv(tmp_path / "bad.tsv", list(header), rows)
    with pytest.raises(metrics.MetricsAuditError):
        metrics.read_rank_table(path)


def test_read_denominator_targets_skips_comments_and_rejects_duplicates(tmp_path):
    path = tmp_path / "targets.txt"
    path.write_text("# comment\nT1\n\nT2\textra\tcells\n", encoding="utf-8")
    assert metrics.read_denominator_targets(path) == ["T1", "T2"]
    path.write_text("T1\nT1\n", encoding="utf-8")
    with pytest.raises(metrics.MetricsAuditError, match="duplicate"):
        metrics.read_denominator_targets(path)


def test_cli_requires_both_inversion_tables(tmp_path):
    ranks = _rank_table(tmp_path, [("T", "c", 1, 0.5)])
    assert metrics.main(["--ranks", str(ranks), "--inversions-original", str(ranks)]) == 2


def test_cli_reports_incomplete_denominator_as_failure(tmp_path, capsys):
    ranks = _rank_table(tmp_path, [("T1", "c", 1, 0.5)])
    targets = tmp_path / "targets.txt"
    targets.write_text("T1\nT2\n", encoding="utf-8")
    out = tmp_path / "report.json"
    code = metrics.main(
        ["--ranks", str(ranks), "--denominator", str(targets), "--json-out", str(out)]
    )
    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 2
    assert report["audit_ok"] is False
    assert report["ranks"]["topk"]["missing_targets"] == ["T2"]
    assert json.loads(capsys.readouterr().out)["contract"] == metrics.AUDIT_CONTRACT


def test_cli_allow_missing_targets_returns_success(tmp_path):
    ranks = _rank_table(tmp_path, [("T1", "c", 1, 0.5)])
    targets = tmp_path / "targets.txt"
    targets.write_text("T1\nT2\n", encoding="utf-8")
    assert (
        metrics.main(
            [
                "--ranks",
                str(ranks),
                "--denominator",
                str(targets),
                "--allow-missing-targets",
            ]
        )
        == 0
    )


def test_cli_full_report_with_inversions_and_denominators(tmp_path):
    ranks = _rank_table(
        tmp_path, [("T", "a", 1, 0.5), ("T", "b", 2, 1.0)]
    )
    original = _write_tsv(
        tmp_path / "orig.tsv", ["target", "candidate_id", "rank"], [("T", "a", 1), ("T", "b", 2)]
    )
    successor = _write_tsv(
        tmp_path / "succ.tsv", ["target", "candidate_id", "rank"], [("T", "b", 1), ("T", "a", 2)]
    )
    denominators = _write_tsv(
        tmp_path / "den.tsv",
        ["target", "attempted", "scored", "failed", "ineligible", "not_attempted"],
        [("T", 2, 2, 0, 0, 0)],
    )
    out = tmp_path / "report.json"
    assert (
        metrics.main(
            [
                "--ranks",
                str(ranks),
                "--inversions-original",
                str(original),
                "--inversions-successor",
                str(successor),
                "--denominators",
                str(denominators),
                "--json-out",
                str(out),
            ]
        )
        == 0
    )
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["inversions"]["top1_selection_changes"] == 1
    assert report["denominators"]["consistent"] is True
    assert report["audit_ok"] is True
