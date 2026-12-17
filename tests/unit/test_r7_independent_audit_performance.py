"""Unit tests for the Wave 2 independent performance-audit tool (synthetic tables)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.r7 import audit_r7_performance as performance


def _write_tsv(path: Path, header, rows) -> Path:
    lines = ["\t".join(header)]
    for row in rows:
        lines.append("\t".join(str(cell) for cell in row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _rank_table(
    tmp_path: Path,
    rows,
    header=("target", "candidate_id", "rank", "native_rmsd", "proposal_index"),
) -> Path:
    return _write_tsv(tmp_path / "ranks.tsv", header, rows)


def _row(target: str, candidate: str, rank: int, rmsd: float, proposal=None):
    return {
        "target": target,
        "candidate_id": candidate,
        "rank": rank,
        "native_rmsd": rmsd,
        "proposal_index": proposal,
    }


# ---------------------------------------------------------------------------
# Top-k semantics: macro over targets, micro over candidates
# ---------------------------------------------------------------------------


def test_top1_top5_macro_and_candidate_micro_with_all_fail_target():
    rows = [
        _row("T1", "c1", 1, 5.0),
        _row("T1", "c2", 2, 1.0),
        _row("T1", "c3", 3, 9.0),
        _row("T2", "d1", 1, 0.5),
        _row("T2", "d2", 2, 3.0),
        _row("T3", "e1", 1, 9.0),
        _row("T3", "e2", 2, 8.0),
    ]
    report = performance.performance_report(
        rows, ks=[1, 5], threshold=2.0, declared_targets=["T1", "T2", "T3"]
    )
    assert report["complete"] is True
    assert report["target_count"] == 3
    assert report["evaluated_candidates"] == 7

    top1 = report["topk"]["top_1"]
    assert top1["hits"] == 1
    assert top1["hit_targets"] == ["T2"]
    assert top1["denominator_targets"] == 3
    assert top1["macro_accuracy"] == pytest.approx(1 / 3)
    assert top1["slot_hits"] == 1
    assert top1["evaluated_slots"] == 3
    assert top1["slot_micro_accuracy"] == pytest.approx(1 / 3)

    top5 = report["topk"]["top_5"]
    assert top5["hits"] == 2
    assert top5["hit_targets"] == ["T1", "T2"]
    assert top5["macro_accuracy"] == pytest.approx(2 / 3)
    assert top5["slot_hits"] == 2
    assert top5["evaluated_slots"] == 7
    assert top5["slot_micro_accuracy"] == pytest.approx(2 / 7)

    micro = report["candidate_micro"]
    assert micro == {
        "successful_candidates": 2,
        "evaluated_candidates": 7,
        "accuracy": pytest.approx(2 / 7),
    }
    assert report["all_fail_targets"] == ["T3"]
    assert report["zero_valid_candidate_targets"] == []
    assert report["targets"]["T3"]["all_fail"] is True
    assert report["targets"]["T3"]["hits"] == {"top_1": False, "top_5": False}

    rmsd = report["rmsd_summary"]
    assert rmsd["n"] == 7
    assert rmsd["min"] == pytest.approx(0.5)
    assert rmsd["max"] == pytest.approx(9.0)
    assert rmsd["mean"] == pytest.approx(35.5 / 7)


def test_threshold_is_inclusive_and_configurable():
    rows = [_row("T", "c", 1, 2.0)]
    assert performance.performance_report(rows, threshold=2.0)["topk"]["top_1"][
        "hits"
    ] == 1
    assert performance.performance_report(rows, threshold=1.99)["topk"]["top_1"][
        "hits"
    ] == 0


# ---------------------------------------------------------------------------
# Tie-breaking: rank, proposal_index, candidate_id - never native RMSD
# ---------------------------------------------------------------------------


def test_rank_ties_use_proposal_index_not_native_rmsd():
    rows = [
        _row("T", "best_rmsd_but_later_proposal", 1, 0.1, 2),
        _row("T", "worst_rmsd_but_first_proposal", 1, 9.0, 1),
        _row("T", "next_rank", 2, 0.5, 0),
    ]
    report = performance.performance_report(rows, ks=[1, 2, 3])
    target = report["targets"]["T"]
    assert target["ordered_candidates"] == [
        "worst_rmsd_but_first_proposal",
        "best_rmsd_but_later_proposal",
        "next_rank",
    ]
    assert target["top_k_candidates"]["top_1"] == ["worst_rmsd_but_first_proposal"]
    assert target["hits"]["top_1"] is False
    assert target["hits"]["top_2"] is True
    assert target["hits"]["top_3"] is True
    assert target["tied_rank_groups"] == [{"rank": 1, "candidates": 2}]
    assert report["ties"]["targets_with_tied_ranks"] == ["T"]
    assert report["ties"]["tied_rank_group_count"] == 1
    assert report["ties"]["policy"] == performance.TIE_BREAK_POLICY
    # Candidate micro is independent of rank order: two of three pass.
    assert report["candidate_micro"]["accuracy"] == pytest.approx(2 / 3)


def test_missing_proposal_index_sorts_after_present_then_candidate_id():
    rows = [
        _row("T", "b_missing", 1, 0.1, None),
        _row("T", "a_proposed", 1, 9.0, 5),
        _row("T", "c_proposed", 1, 9.0, 5),
    ]
    report = performance.performance_report(rows, ks=[1])
    assert report["targets"]["T"]["ordered_candidates"] == [
        "a_proposed",
        "c_proposed",
        "b_missing",
    ]
    assert report["targets"]["T"]["hits"]["top_1"] is False


# ---------------------------------------------------------------------------
# All-fail and zero-valid-candidate targets preserve the denominator
# ---------------------------------------------------------------------------


def test_missing_declared_target_is_reported_as_zero_valid_not_dropped():
    rows = [_row("T1", "c1", 1, 0.5)]
    report = performance.performance_report(
        rows, ks=[1, 5], declared_targets=["T1", "T2"]
    )
    assert report["target_count"] == 2
    assert report["declared_targets"] == ["T1", "T2"]
    assert report["evaluated_targets"] == ["T1"]
    assert report["missing_targets"] == ["T2"]
    assert report["zero_candidate_targets"] == ["T2"]
    assert report["zero_valid_candidate_targets"] == ["T2"]
    assert report["complete"] is False
    assert report["evaluated_candidates"] == 1
    assert report["topk"]["top_1"]["hits"] == 1
    assert report["topk"]["top_1"]["denominator_targets"] == 2
    assert report["topk"]["top_1"]["macro_accuracy"] == pytest.approx(0.5)
    assert report["candidate_micro"]["accuracy"] == pytest.approx(1.0)
    assert report["targets"]["T2"] == {
        "candidates": 0,
        "ordered_candidates": [],
        "top_k_candidates": {"top_1": [], "top_5": []},
        "hits": {"top_1": False, "top_5": False},
        "successful_candidates": 0,
        "best_native_rmsd": None,
        "all_fail": False,
        "zero_valid_candidates": True,
        "tied_rank_groups": [],
    }


def test_empty_rows_with_declared_targets_has_zero_candidates_and_no_division_error():
    report = performance.performance_report([], ks=[1, 5], declared_targets=["T2"])
    assert report["target_count"] == 1
    assert report["evaluated_candidates"] == 0
    assert report["topk"]["top_1"]["macro_accuracy"] == pytest.approx(0.0)
    assert report["topk"]["top_5"]["macro_accuracy"] == pytest.approx(0.0)
    assert report["candidate_micro"] == {
        "successful_candidates": 0,
        "evaluated_candidates": 0,
        "accuracy": None,
    }
    assert report["rmsd_summary"]["n"] == 0
    assert report["rmsd_summary"]["min"] is None
    assert report["zero_valid_candidate_targets"] == ["T2"]
    assert report["missing_targets"] == ["T2"]
    assert report["complete"] is False


def test_all_fail_target_keeps_denominator_and_is_complete():
    report = performance.performance_report(
        [_row("T", "c", 1, 3.0)], declared_targets=["T"]
    )
    assert report["complete"] is True
    assert report["all_fail_targets"] == ["T"]
    assert report["zero_valid_candidate_targets"] == []
    assert report["topk"]["top_1"]["macro_accuracy"] == pytest.approx(0.0)
    assert report["candidate_micro"]["accuracy"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Malformed / duplicate / extra inputs are hard errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rows, kwargs, match",
    [
        (
            [_row("T", "c", 1, 1.0), _row("T", "c", 2, 1.0)],
            {},
            "duplicate ranked row",
        ),
        ([_row("", "c", 1, 1.0)], {}, "target is blank"),
        ([_row("T", "  ", 1, 1.0)], {}, "candidate_id is blank"),
        ([_row("T", "c", 0, 1.0)], {}, "rank must be >= 1"),
        ([_row("T", "c", 1.5, 1.0)], {}, "rank must be an integer"),
        ([_row("T", "c", 1, -0.1)], {}, "finite and non-negative"),
        ([_row("T", "c", 1, float("nan"))], {}, "finite and non-negative"),
        ([_row("T", "c", 1, float("inf"))], {}, "finite and non-negative"),
        ([_row("T", "c", 1, "abc")], {}, "native_rmsd is not a number"),
        ([_row("T", "c", 1, 1.0, -1)], {}, "proposal_index must be >= 0"),
        (
            [dict(_row("T", "c", 1, 1.0), status="FAILED")],
            {},
            "not a ranked SCORED candidate row",
        ),
        ([_row("T", "c", 1, 1.0)], {"declared_targets": ["OTHER"]}, "outside"),
        ([], {}, "no ranked candidates"),
        ([_row("T", "c", 1, 1.0)], {"declared_targets": ["T", "T"]}, "duplicate declared"),
        ([_row("T", "c", 1, 1.0)], {"ks": [0]}, "k must be a positive integer"),
        ([_row("T", "c", 1, 1.0)], {"ks": [1, 1]}, "duplicate values"),
        ([_row("T", "c", 1, 1.0)], {"threshold": -1.0}, "finite non-negative"),
        ([_row("T", "c", 1, 1.0)], {"threshold": float("nan")}, "finite non-negative"),
    ],
)
def test_invalid_performance_inputs_fail_closed(rows, kwargs, match):
    with pytest.raises(performance.PerformanceAuditError, match=match):
        performance.performance_report(rows, **kwargs)


# ---------------------------------------------------------------------------
# Pairwise inversions with deterministic tie handling
# ---------------------------------------------------------------------------


def test_inversion_uses_proposal_ties_and_never_native_rmsd():
    original = [
        _row("T", "A", 1, 0.1, 2),
        _row("T", "B", 1, 9.0, 1),
        _row("T", "C", 2, 0.5, 0),
    ]
    successor = [
        _row("T", "A", 1, 0.1, 1),
        _row("T", "B", 1, 9.0, 2),
        _row("T", "C", 2, 0.5, 0),
    ]
    report = performance.inversion_report(original, successor)
    target = report["targets"]["T"]
    assert target["candidates"] == 3
    assert target["pairs"] == 3
    assert target["inversions"] == 1
    assert target["inversion_rate"] == pytest.approx(1 / 3)
    assert target["original_top1"] == "B"
    assert target["successor_top1"] == "A"
    assert target["top1_selection_changed"] is True
    assert report["pairs"] == 3
    assert report["inversions"] == 1
    assert report["inversion_rate"] == pytest.approx(1 / 3)
    assert report["top1_selection_changes"] == 1
    assert report["top1_selection_change_rate"] == pytest.approx(1.0)
    assert report["ties"]["original_tied_rank_group_count"] == 1
    assert report["ties"]["successor_tied_rank_group_count"] == 1
    assert report["complete"] is True


def test_inversion_ignores_native_rmsd_values_entirely():
    original = [
        _row("T", "A", 1, 1.0),
        _row("T", "B", 2, 2.0),
    ]
    successor = [
        _row("T", "A", 2, 0.0001),
        _row("T", "B", 1, 99.0),
    ]
    report = performance.inversion_report(original, successor)
    assert report["targets"]["T"]["inversions"] == 1
    assert report["targets"]["T"]["pairs"] == 1
    assert report["targets"]["T"]["inversion_rate"] == pytest.approx(1.0)
    assert report["targets"]["T"]["original_top1"] == "A"
    assert report["targets"]["T"]["successor_top1"] == "B"


def test_inversion_zero_candidate_declared_target_has_undefined_rate():
    report = performance.inversion_report([], [], declared_targets=["T"])
    assert report["target_count"] == 1
    assert report["targets"]["T"]["candidates"] == 0
    assert report["targets"]["T"]["pairs"] == 0
    assert report["targets"]["T"]["inversion_rate"] is None
    assert report["targets"]["T"]["top1_selection_changed"] is None
    assert report["pairs"] == 0
    assert report["inversion_rate"] is None
    assert report["top1_selection_change_rate"] is None
    assert report["zero_candidate_targets"] == ["T"]
    assert report["complete"] is False


def test_inversion_candidate_or_target_mismatch_is_hard_error():
    with pytest.raises(performance.PerformanceAuditError, match="candidate sets differ"):
        performance.inversion_report(
            [_row("T", "A", 1, 1.0)],
            [_row("T", "B", 1, 1.0)],
        )
    with pytest.raises(performance.PerformanceAuditError, match="target sets differ"):
        performance.inversion_report(
            [_row("T1", "A", 1, 1.0)],
            [_row("T2", "A", 1, 1.0)],
        )
    with pytest.raises(performance.PerformanceAuditError, match="duplicate original"):
        performance.inversion_report(
            [_row("T", "A", 1, 1.0), _row("T", "A", 2, 2.0)],
            [_row("T", "A", 1, 1.0)],
        )


# ---------------------------------------------------------------------------
# Static population cost summary (R7-SF feasibility planning numbers)
# ---------------------------------------------------------------------------


def _static_plan_rows():
    return [
        {"target": "1gpk", "numbered_candidates": 64},
        {"target": "2xb8", "numbered_candidates": 69},
        {"target": "3b27", "numbered_candidates": 71},
        {"target": "3uo4", "numbered_candidates": 85},
        {"target": "4ivc", "numbered_candidates": 71},
    ]


def test_population_cost_summary_reports_cap_overflow():
    report = performance.population_cost_summary(_static_plan_rows())
    assert report["target_count"] == 5
    assert report["default_call_cap"] == 64
    assert report["total_candidates"] == 360
    assert report["total_scorer_calls_under_cap"] == 320
    assert report["total_overflow"] == 40
    assert report["targets_over_cap"] == ["2xb8", "3b27", "3uo4", "4ivc"]
    assert report["targets_within_cap"] == ["1gpk"]
    assert report["targets"]["3uo4"] == {
        "target": "3uo4",
        "numbered_candidates": 85,
        "call_cap": 64,
        "scorer_calls_under_cap": 64,
        "overflow": 21,
        "within_cap": False,
    }


def test_population_cost_per_row_cap_and_validation():
    report = performance.population_cost_summary(
        [
            {"target": "T1", "numbered_candidates": 70, "call_cap": 70},
            {"target": "T2", "numbered_candidates": 0},
        ],
        default_call_cap=64,
        declared_targets=["T1", "T2"],
    )
    assert report["targets"]["T1"]["within_cap"] is True
    assert report["targets"]["T1"]["scorer_calls_under_cap"] == 70
    assert report["targets"]["T2"]["overflow"] == 0
    assert report["total_candidates"] == 70
    assert report["total_scorer_calls_under_cap"] == 70
    with pytest.raises(performance.PerformanceAuditError, match="duplicate target"):
        performance.population_cost_summary(
            [
                {"target": "T", "numbered_candidates": 1},
                {"target": "T", "numbered_candidates": 2},
            ]
        )
    with pytest.raises(performance.PerformanceAuditError, match="missing declared"):
        performance.population_cost_summary(
            [{"target": "T", "numbered_candidates": 1}],
            declared_targets=["T", "U"],
        )
    with pytest.raises(performance.PerformanceAuditError, match="outside"):
        performance.population_cost_summary(
            [
                {"target": "T", "numbered_candidates": 1},
                {"target": "U", "numbered_candidates": 1},
            ],
            declared_targets=["U"],
        )


# ---------------------------------------------------------------------------
# TSV reader and CLI smoke tests
# ---------------------------------------------------------------------------


def test_read_performance_table_allows_header_only_and_rejects_bad_rows(tmp_path):
    empty = _write_tsv(tmp_path / "empty.tsv", ["target", "candidate_id", "rank", "native_rmsd"], [])
    assert performance.read_performance_table(empty) == []
    bad_status = _write_tsv(
        tmp_path / "bad.tsv",
        ["target", "candidate_id", "rank", "native_rmsd", "status"],
        [["T", "c", 1, 1.0, "FAILED"]],
    )
    with pytest.raises(performance.PerformanceAuditError, match="not a ranked SCORED"):
        performance.read_performance_table(bad_status)
    wide = tmp_path / "wide.tsv"
    wide.write_text("target\tcandidate_id\trank\nT\tc\t1\textra\n", encoding="utf-8")
    with pytest.raises(performance.PerformanceAuditError, match="expected 3 columns"):
        performance.read_performance_table(wide)
    dup = tmp_path / "dup.tsv"
    dup.write_text("target\ttarget\trank\nT\tT\t1\n", encoding="utf-8")
    with pytest.raises(performance.PerformanceAuditError, match="duplicate column"):
        performance.read_performance_table(dup)


def test_cli_end_to_end_and_missing_target_gate(tmp_path, capsys):
    ranks = _rank_table(
        tmp_path,
        [
            ["T1", "c1", 1, 1.0, 0],
            ["T1", "c2", 2, 3.0, 1],
            ["T2", "d1", 1, 0.5, 0],
        ],
    )
    targets = tmp_path / "targets.txt"
    targets.write_text("# declared denominator\nT1\nT2\nT3\n", encoding="utf-8")
    denominators = _write_tsv(
        tmp_path / "denominators.tsv",
        ["target", "attempted", "scored", "failed", "ineligible", "not_attempted"],
        [
            ["T1", 2, 1, 1, 0, 0],
            ["T2", 1, 1, 0, 0, 0],
            ["T3", 0, 0, 0, 0, 0],
        ],
    )
    original = _write_tsv(
        tmp_path / "original.tsv",
        ["target", "candidate_id", "rank", "proposal_index"],
        [["T1", "A", 1, 1], ["T1", "B", 1, 2], ["T2", "D", 1, 0]],
    )
    successor = _write_tsv(
        tmp_path / "successor.tsv",
        ["target", "candidate_id", "rank", "proposal_index"],
        [["T1", "A", 1, 2], ["T1", "B", 1, 1], ["T2", "D", 1, 0]],
    )
    stderr = capsys.readouterr()
    assert stderr.out == "" and stderr.err == ""

    args = [
        "--ranks",
        str(ranks),
        "--ks",
        "1,5",
        "--targets",
        str(targets),
        "--denominators",
        str(denominators),
        "--inversions-original",
        str(original),
        "--inversions-successor",
        str(successor),
    ]
    # Without --allow-missing-targets, T3 (declared, zero ranked candidates) fails.
    assert performance.main(args) == 2
    denied = json.loads(capsys.readouterr().out)
    assert denied["audit_ok"] is False
    assert denied["performance"]["missing_targets"] == ["T3"]
    assert denied["performance"]["zero_valid_candidate_targets"] == ["T3"]
    assert denied["performance"]["topk"]["top_5"]["macro_accuracy"] == pytest.approx(2 / 3)
    assert denied["inversions"]["targets"]["T1"]["inversions"] == 1
    assert denied["denominators"]["consistent"] is True

    assert performance.main(args + ["--allow-missing-targets"]) == 0
    accepted = json.loads(capsys.readouterr().out)
    assert accepted["contract"] == performance.PERFORMANCE_CONTRACT
    assert accepted["audit_ok"] is True
    assert accepted["inputs"]["ranks"]["rows"] == 3
    assert accepted["inputs"]["inversions"]["original"]["path"].endswith("original.tsv")


def test_cli_population_cost_and_error_handling(tmp_path, capsys):
    ranks = _rank_table(tmp_path, [["1gpk", "c", 1, 0.5, 0]])
    targets = tmp_path / "targets.txt"
    targets.write_text("1gpk\n2xb8\n3b27\n3uo4\n4ivc\n", encoding="utf-8")
    population = _write_tsv(
        tmp_path / "population.tsv",
        ["target", "numbered_candidates"],
        [
            ["1gpk", 64],
            ["2xb8", 69],
            ["3b27", 71],
            ["3uo4", 85],
            ["4ivc", 71],
        ],
    )
    args = [
        "--ranks",
        str(ranks),
        "--targets",
        str(targets),
        "--population",
        str(population),
        "--call-cap",
        "64",
        "--allow-missing-targets",
    ]
    assert performance.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["population_cost"]["total_candidates"] == 360
    assert report["population_cost"]["total_overflow"] == 40
    assert report["population_cost"]["targets_over_cap"] == [
        "2xb8",
        "3b27",
        "3uo4",
        "4ivc",
    ]
    assert report["audit_ok"] is True

    # One ranked target with no declared denominator is complete and accepted.
    assert performance.main(["--ranks", str(ranks)]) == 0
    accepted_single = json.loads(capsys.readouterr().out)
    assert accepted_single["audit_ok"] is True
    assert accepted_single["performance"]["missing_targets"] == []

    # The five-target static table declares targets that the rank table lacks.
    assert (
        performance.main(
            [
                "--ranks",
                str(ranks),
                "--targets",
                str(targets),
                "--population",
                str(population),
            ]
        )
        == 2
    )
    failed = json.loads(capsys.readouterr().out)
    assert failed["audit_ok"] is False
    assert failed["performance"]["missing_targets"] == ["2xb8", "3b27", "3uo4", "4ivc"]

    # An empty rank table without a declared target denominator is an error.
    empty = _write_tsv(
        tmp_path / "empty.tsv",
        ["target", "candidate_id", "rank", "native_rmsd"],
        [],
    )
    assert performance.main(["--ranks", str(empty)]) == 2
    captured = capsys.readouterr()
    assert "ERROR" in captured.err

    # One inversion flag without the other is an error.
    assert (
        performance.main(
            ["--ranks", str(ranks), "--targets", str(targets),
             "--inversions-original", str(ranks)]
        )
        == 2
    )
    assert "must be supplied together" in capsys.readouterr().err


def test_cli_population_only_without_ranks(tmp_path, capsys):
    targets = tmp_path / "population-targets.txt"
    targets.write_text("1gpk\n2xb8\n3b27\n3uo4\n4ivc\n", encoding="utf-8")
    population = _write_tsv(
        tmp_path / "population.tsv",
        ["target", "numbered_candidates"],
        [
            ["1gpk", 64],
            ["2xb8", 69],
            ["3b27", 71],
            ["3uo4", 85],
            ["4ivc", 71],
        ],
    )
    args = [
        "--targets",
        str(targets),
        "--population",
        str(population),
        "--call-cap",
        "64",
    ]
    assert performance.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["performance"] is None
    assert report["inputs"] == {
        "population": {
            "path": str(population),
            "sha256": report["inputs"]["population"]["sha256"],
        }
    }
    assert report["population_cost"]["total_candidates"] == 360
    assert report["population_cost"]["total_overflow"] == 40
    assert report["population_cost"]["targets_over_cap"] == [
        "2xb8",
        "3b27",
        "3uo4",
        "4ivc",
    ]
    assert report["audit_ok"] is True

    # Neither ranks nor population, or inversion without ranks, is an error.
    assert performance.main(["--targets", str(targets)]) == 2
    assert "ERROR" in capsys.readouterr().err
    assert (
        performance.main(
            ["--population", str(population), "--inversions-original", str(population)]
        )
        == 2
    )
    assert "requires --ranks" in capsys.readouterr().err
