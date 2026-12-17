"""Independent Wave 3 QA: success rates and context/config-comparable pairs."""

from __future__ import annotations

import json

import pytest

from tools.r7 import audit_r7_performance as performance

CONTEXT_X = "a" * 64
CONTEXT_Y = "b" * 64
CONFIG_1 = "c" * 64
CONFIG_2 = "d" * 64


def _rank_row(target, candidate, rank, **extra):
    row = {"target": target, "candidate_id": candidate, "rank": rank}
    row.update(extra)
    return row


def test_per_target_success_rates_keep_zero_valid_and_all_fail_targets():
    rows = [
        _rank_row("T1", "a", 1, native_rmsd=0.5),
        _rank_row("T1", "b", 2, native_rmsd=3.0),
        _rank_row("T2", "c", 1, native_rmsd=2.5),
    ]
    report = performance.performance_report(
        rows, ks=(1, 5), declared_targets=["T1", "T2", "T3"]
    )
    rates = report["per_target_success_rates"]
    assert set(rates) == {"T1", "T2", "T3"}
    assert rates["T1"] == {
        "candidates": 2,
        "successful_candidates": 1,
        "candidate_success_rate": 0.5,
        "topk_hits": {"top_1": True, "top_5": True},
        "all_fail": False,
        "zero_valid_candidates": False,
    }
    assert rates["T2"]["candidate_success_rate"] == 0.0
    assert rates["T2"]["all_fail"] is True
    assert rates["T2"]["topk_hits"] == {"top_1": False, "top_5": False}
    assert rates["T3"]["candidate_success_rate"] is None
    assert rates["T3"]["zero_valid_candidates"] is True
    assert rates["T3"]["all_fail"] is False
    # Existing denominators stay intact.
    assert report["target_count"] == 3
    assert report["topk"]["top_1"]["macro_accuracy"] == pytest.approx(1 / 3)
    assert report["candidate_micro"] == {
        "successful_candidates": 1,
        "evaluated_candidates": 3,
        "accuracy": pytest.approx(1 / 3),
    }


def test_comparable_inversions_restrict_pairs_to_same_context_config_target():
    original = [
        _rank_row("T1", "a", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T1", "b", 2, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T1", "c", 3, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T2", "d", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T2", "e", 2, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T3", "f", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T3", "g", 2, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T4", "h", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T5", "i", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
    ]
    successor = [
        _rank_row("T1", "a", 3, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T1", "b", 2, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T1", "c", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T2", "d", 2, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T2", "f", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T3", "f", 2, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T3", "g", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1),
        _rank_row("T4", "h", 1, context_fingerprint_sha256=CONTEXT_Y, scorer_config_sha256=CONFIG_1),
        _rank_row("T5", "i", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_2),
    ]
    report = performance.comparable_inversion_report(original, successor)
    assert report["target_count"] == 5
    assert report["comparable_candidates"] == 6
    assert report["excluded_candidates"] == 4
    assert report["excluded_candidate_reasons"] == {
        "missing_original": 1,
        "missing_successor": 1,
        "context_mismatch": 1,
        "config_mismatch": 1,
    }
    assert report["pair_denominator"] == 4
    assert report["pairs"] == 4
    assert report["inversions"] == 4
    assert report["inversion_rate"] == pytest.approx(1.0)
    assert report["top1_selection_changes"] == 2
    assert report["top1_selection_change_rate"] == pytest.approx(2 / 3)
    assert report["evaluated_targets"] == ["T1", "T2", "T3"]
    assert report["zero_comparable_targets"] == ["T4", "T5"]
    assert report["targets"]["T1"]["pair_denominator"] == 3
    assert report["targets"]["T1"]["inversions"] == 3
    assert report["targets"]["T1"]["comparable_candidate_ids"] == ["a", "b", "c"]
    assert report["targets"]["T2"]["pair_denominator"] == 0
    assert report["targets"]["T2"]["inversion_rate"] is None
    assert report["targets"]["T2"]["excluded"] == {
        "missing_original": ["f"],
        "missing_successor": ["e"],
        "context_mismatch": [],
        "config_mismatch": [],
        "excluded_candidates": 2,
    }
    assert report["targets"]["T3"]["pair_denominator"] == 1
    assert report["targets"]["T3"]["inversions"] == 1
    assert report["targets"]["T4"]["excluded"]["context_mismatch"] == ["h"]
    assert report["targets"]["T5"]["excluded"]["config_mismatch"] == ["i"]
    # Native RMSD is not part of the comparability or ordering contract.
    assert report["tie_break_policy"] == performance.TIE_BREAK_POLICY


def test_comparable_inversions_require_context_config_and_reject_duplicates():
    base = _rank_row(
        "T1", "a", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1
    )
    with pytest.raises(performance.PerformanceAuditError, match="context_fingerprint_sha256"):
        performance.comparable_inversion_report(
            [dict(base, context_fingerprint_sha256="")], [dict(base)]
        )
    with pytest.raises(performance.PerformanceAuditError, match="scorer_config_sha256"):
        performance.comparable_inversion_report(
            [dict(base, scorer_config_sha256="")], [dict(base)]
        )
    with pytest.raises(performance.PerformanceAuditError, match="64 lowercase"):
        performance.comparable_inversion_report(
            [dict(base, context_fingerprint_sha256="Z" * 64)], [dict(base)]
        )
    with pytest.raises(performance.PerformanceAuditError, match="duplicate original"):
        performance.comparable_inversion_report([base, dict(base)], [dict(base)])
    with pytest.raises(performance.PerformanceAuditError, match="outside the declared"):
        performance.comparable_inversion_report(
            [base], [dict(base)], declared_targets=["OTHER"]
        )


def test_comparable_inversions_declared_zero_candidate_target_is_retained():
    base = _rank_row(
        "T1", "a", 1, context_fingerprint_sha256=CONTEXT_X, scorer_config_sha256=CONFIG_1
    )
    report = performance.comparable_inversion_report(
        [base], [dict(base)], declared_targets=["T1", "T2"]
    )
    assert report["target_count"] == 2
    assert report["zero_comparable_targets"] == ["T2"]
    assert report["targets"]["T2"]["pair_denominator"] == 0
    assert report["targets"]["T2"]["inversion_rate"] is None
    assert report["pair_denominator"] == 0
    assert report["inversion_rate"] is None
    assert report["complete"] is False


def test_comparable_inversion_cli_reports_pair_denominator(tmp_path, capsys):
    ranks = tmp_path / "ranks.tsv"
    ranks.write_text(
        "target\tcandidate_id\trank\tnative_rmsd\n"
        "T1\ta\t1\t0.4\nT1\tb\t2\t2.5\nT1\tc\t3\t3.0\n",
        encoding="utf-8",
    )
    header = (
        "target\tcandidate_id\trank\tcontext_fingerprint_sha256\t"
        "scorer_config_sha256\n"
    )
    original = tmp_path / "original.tsv"
    original.write_text(
        header
        + f"T1\ta\t1\t{CONTEXT_X}\t{CONFIG_1}\n"
        + f"T1\tb\t2\t{CONTEXT_X}\t{CONFIG_1}\n"
        + f"T1\tc\t3\t{CONTEXT_X}\t{CONFIG_1}\n",
        encoding="utf-8",
    )
    successor = tmp_path / "successor.tsv"
    successor.write_text(
        header
        + f"T1\ta\t3\t{CONTEXT_X}\t{CONFIG_1}\n"
        + f"T1\tb\t1\t{CONTEXT_X}\t{CONFIG_1}\n"
        + f"T1\tc\t2\t{CONTEXT_X}\t{CONFIG_1}\n",
        encoding="utf-8",
    )
    out = tmp_path / "out.json"
    target_file = tmp_path / "targets.txt"
    target_file.write_text("T1\n", encoding="utf-8")
    code = performance.main(
        [
            "--ranks",
            str(ranks),
            "--comparable-inversions-original",
            str(original),
            "--comparable-inversions-successor",
            str(successor),
            "--targets",
            str(target_file),
            "--json-out",
            str(out),
        ]
    )
    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["contract"] == performance.PERFORMANCE_CONTRACT
    comparable = report["comparable_inversions"]
    assert comparable["pair_denominator"] == 3
    assert comparable["inversions"] == 2
    assert comparable["inversion_rate"] == pytest.approx(2 / 3)
    assert comparable["targets"]["T1"]["top1_selection_changed"] is True
    assert report["inputs"]["comparable_inversions"]["original"]["path"] == str(original)
    captured = capsys.readouterr()
    assert '"comparable_inversions"' in captured.out
