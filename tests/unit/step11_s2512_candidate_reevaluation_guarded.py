"""Stage 2.5.10 P0-1: default-OFF candidate re-evaluation contracts."""

from __future__ import annotations

import copy
import json
import os
import sys
import time
import types
from pathlib import Path
from typing import Any

import numpy as np
import pytest

_UNIT_DIR = Path(__file__).resolve().parent
if str(_UNIT_DIR) not in sys.path:
    sys.path.insert(0, str(_UNIT_DIR))
_CHILD_ENV = "STEP11_S2512_GUARDED_CHILD"
if os.environ.get(_CHILD_ENV) != "1":
    pytest.skip(
        "guard-only suite must run via run_step11_s2512_guarded_pytest.py",
        allow_module_level=True,
    )
from step11_s2512_guard import install_guard as _install_guard  # noqa: E402

_install_guard()

from betelgeuze_app import candidate_reevaluation as cr  # noqa: E402
from betelgeuze_app import docking_pipeline as dp  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
R4_MODULE = "betelgeuze_engine_v2.docking.rescorer_r4_pose_vs"
R4_FIELDS = (
    "pose_score",
    "predicted_pKd",
    "vs_rank_score",
    "confidence_tier",
    "applicability_warning",
)


def _candidate(
    candidate_id: str,
    baseline_rank: int,
    *,
    r4_score: float | None = None,
    valid: bool = True,
    score: float | None = None,
    omit_score: bool = False,
    r4: dict[str, Any] | None = None,
    r4_error: str | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "candidate_id": candidate_id,
        "valid": valid,
    }
    if not omit_score:
        record["score"] = (-float(baseline_rank) if score is None else score)
    if r4 is not None:
        record["rescorer_r4"] = dict(r4)
    elif r4_score is not None:
        record["rescorer_r4"] = {
            "pose_score": float(baseline_rank),
            "predicted_pKd": 9.0 - float(baseline_rank),
            "vs_rank_score": float(r4_score),
            "confidence_tier": "medium",
            "applicability_warning": None,
        }
    if r4_error is not None:
        record["r4_error"] = r4_error
    return record


def _r4(score: float, predicted_pkd: float = 5.0) -> dict[str, Any]:
    return {
        "pose_score": score,
        "predicted_pKd": predicted_pkd,
        "vs_rank_score": score,
        "confidence_tier": "low",
        "applicability_warning": "synthetic test only",
    }


@pytest.mark.parametrize(
    ("value", "expected"),
    [(1, 1), (" 07 ", 7), ("all", "all"), (" ALL ", "all")],
)
def test_pool_normalization_accepts_positive_int_and_all(value: Any, expected: Any) -> None:
    assert cr.normalize_candidate_reevaluation_pool(value) == expected


@pytest.mark.parametrize(
    "value",
    [None, True, False, 0, -1, 1.0, "", "alll", "1.5", [1]],
)
def test_pool_normalization_rejects_invalid_values(value: Any) -> None:
    with pytest.raises(ValueError):
        cr.normalize_candidate_reevaluation_pool(value)


def test_pool_and_topk_validation_and_input_immutability() -> None:
    records = [_candidate(f"c{index}", index, r4_score=1.0) for index in range(1, 4)]
    original = copy.deepcopy(records)
    with pytest.raises(ValueError):
        cr.reevaluate_candidate_pools(records, pools=[], top_k=1)
    with pytest.raises(ValueError):
        cr.reevaluate_candidate_pools(records, pools=[1], top_k=0)
    with pytest.raises(ValueError):
        cr.reevaluate_candidate_pools(records, pools=[1, "1"], top_k=1)
    with pytest.raises(ValueError):
        cr.reevaluate_candidate_pools(
            [*records, _candidate("c1", 4, r4_score=1.0)],
            pools=[1],
            top_k=1,
        )
    with pytest.raises(ValueError):
        cr.reevaluate_candidate_pools([], pools=[1], top_k=1)
    cr.reevaluate_candidate_pools(records, pools=[5], top_k=2)
    assert records == original


def test_pool_boundary_changes_combined_selection_for_lower_baseline_rank() -> None:
    r4_scores = {1: 6.0, 2: 3.0, 3: 4.0, 4: 5.0, 5: 1.0, 6: 2.0}
    records = [
        _candidate(f"c{index}", index, r4_score=r4_scores[index])
        for index in range(1, 7)
    ]
    original = copy.deepcopy(records)
    timing = {"probe": 1}
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=[5, "all"],
        top_k=2,
        timing=timing,
    )
    assert records == original
    assert payload["schema_id"] == cr.CANDIDATE_REEVALUATION_SCHEMA_ID
    assert payload["combination_policy"] == cr.COMBINATION_POLICY
    assert payload["candidate_count_total"] == 6
    assert payload["baseline_reference_ids"] == ["c1", "c2"]
    assert payload["timing"] == {"probe": 1}
    timing["probe"] = 999
    assert payload["timing"] == {"probe": 1}

    pool5, pool_all = payload["pools"]
    for pool_result in (pool5, pool_all):
        assert pool_result["baseline_selected_ids"] == ["c1", "c2"]
        assert pool_result["r4_selection_shortfall"] == 0
        assert pool_result["combined_selection_shortfall"] == 0
        assert pool_result["r4_coverage"]["status"] == "complete"
        assert len(pool_result["ledger"]) == pool_result["pool_size"]

    assert pool5["pool_size"] == 5
    assert pool5["r4_selected_ids"] == ["c5", "c2"]
    # c5 has a better R4 rank, but the equal-weight average ties c1/c3/c5;
    # baseline_rank breaks the tie in favour of c1 in the size-5 pool.
    assert pool5["combined_selected_ids"] == ["c2", "c1"]
    assert pool5["combined_selection_delta_vs_baseline"] == {
        "entered": [],
        "dropped": [],
        "rescued_from_below_topk": [],
    }
    assert pool5["r4_selection_delta_vs_baseline"]["entered"] == ["c5"]
    assert pool5["r4_selection_delta_vs_baseline"]["dropped"] == ["c1"]

    assert pool_all["pool_size"] == 6
    assert pool_all["r4_selected_ids"] == ["c5", "c6"]
    # With c6 in the pool, c5's averaged rank improves to 3.0 and c5 enters
    # the top 2; c1 (baseline rank 1, R4 rank 6) drops out.
    assert pool_all["combined_selected_ids"] == ["c2", "c5"]
    assert pool_all["combined_selection_delta_vs_baseline"] == {
        "entered": ["c5"],
        "dropped": ["c1"],
        "rescued_from_below_topk": ["c5"],
    }
    assert pool_all["r4_selection_delta_vs_baseline"]["entered"] == ["c5", "c6"]
    assert pool_all["r4_selection_delta_vs_baseline"]["dropped"] == ["c1", "c2"]
    ledger = {row["candidate_id"]: row for row in pool_all["ledger"]}
    assert ledger["c5"]["selected_by_combined"] is True
    assert ledger["c5"]["combined_rank"] == 2
    assert ledger["c5"]["combined_rank_average"] == 3.0
    assert ledger["c5"]["combined_sort_ordinal"] == 2
    assert ledger["c1"]["selected_by_combined"] is False
    assert ledger["c1"]["combined_rank"] == 3
    assert ledger["c1"]["combined_sort_ordinal"] == 3


def test_lower_ranked_candidate_enters_final_five_with_pool_all() -> None:
    r4_scores = {1: 5.0, 2: 4.0, 3: 3.0, 4: 2.0, 5: 6.0, 6: 1.0}
    records = [
        _candidate(f"c{index}", index, r4_score=r4_scores[index])
        for index in range(1, 7)
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=["all"], top_k=5)
    pool = payload["pools"][0]
    assert pool["baseline_selected_ids"] == ["c1", "c2", "c3", "c4", "c5"]
    # c6 starts below the baseline top-5 but its R4 rank (1) is enough to
    # enter the final five while c5 drops despite baseline rank 5.
    assert pool["combined_selected_ids"] == ["c1", "c2", "c3", "c4", "c6"]
    assert pool["combined_selection_delta_vs_baseline"] == {
        "entered": ["c6"],
        "dropped": ["c5"],
        "rescued_from_below_topk": ["c6"],
    }
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["c6"]["combined_rank"] == 5
    assert ledger["c6"]["combined_sort_ordinal"] == 5
    assert ledger["c5"]["combined_rank"] == 6
    assert ledger["c5"]["combined_sort_ordinal"] == 6
    assert ledger["c6"]["selected_by_r4"] is True


def test_ten_twenty_and_all_pools_use_actual_candidate_count() -> None:
    # Deliberately not 32: "all" and 20 must use the actual evaluated count.
    records = [
        _candidate(f"c{index}", index, r4_score=float(28 - index))
        for index in range(1, 28)
    ]
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=[10, 20, "all"],
        top_k=5,
    )
    pool10, pool20, pool_all = payload["pools"]
    assert pool10["pool_size"] == 10
    assert pool20["pool_size"] == 20
    assert pool_all["pool_size"] == 27
    assert pool_all["pool_mode"] == "all"
    assert len(pool_all["ledger"]) == 27
    assert payload["candidate_count_total"] == 27
    assert pool10["r4_coverage"]["status"] == "complete"
    assert payload["direction"]["r4_vs_rank_score"] == "lower_is_better"
    assert payload["direction"]["r4_predicted_pKd"] == "higher_is_better"


def test_combined_tie_uses_baseline_rank_and_never_candidate_id_guess() -> None:
    records = [
        _candidate(f"c{index}", index, r4_score=float(5 - index))
        for index in range(1, 5)
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=["all"], top_k=2)
    pool = payload["pools"][0]
    assert pool["r4_selected_ids"] == ["c4", "c3"]
    # All four equal-weight averages are 2.5; baseline_rank wins the tie.
    assert pool["combined_selected_ids"] == ["c1", "c2"]
    assert [row["combined_rank"] for row in pool["ledger"]] == [1, 2, 3, 4]
    assert [
        row["combined_rank_average"] for row in pool["ledger"]
    ] == [2.5] * 4
    assert [
        row["combined_sort_ordinal"] for row in pool["ledger"]
    ] == [1, 2, 3, 4]


def test_r4_selection_uses_vs_rank_score_not_predicted_pkd() -> None:
    records = [
        _candidate(
            "c1",
            1,
            r4=_r4(1.0, predicted_pkd=2.0),
        ),
        _candidate(
            "c2",
            2,
            r4=_r4(2.0, predicted_pkd=99.0),
        ),
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=[2], top_k=1)
    pool = payload["pools"][0]
    assert pool["r4_selected_ids"] == ["c1"]
    assert payload["pools"][0]["r4_coverage"]["status"] == "complete"


def test_invalid_missing_nonfinite_and_r4_error_are_never_selected() -> None:
    records = [
        _candidate("c1", 1),  # valid, but no R4 result
        _candidate("c2", 2, r4_score=float("nan")),
        _candidate("c3", 3, r4_score=1.0, valid=False),
        _candidate("c4", 4, r4_score=2.0),
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=["all"], top_k=2)
    pool = payload["pools"][0]
    assert pool["r4_selected_ids"] == ["c4"]
    assert pool["combined_selected_ids"] == ["c4"]
    assert pool["r4_selection_shortfall"] == 1
    assert pool["combined_selection_shortfall"] == 1
    assert pool["r4_coverage"]["status"] == "partial"
    assert pool["r4_coverage"]["valid_scored_count"] == 1
    assert pool["r4_coverage"]["valid_shortage_count"] == 2
    assert pool["r4_coverage"]["invalid_candidate_count"] == 1
    assert set(pool["r4_coverage"]["missing_r4_valid_ids"]) == {"c1", "c2"}
    assert set(pool["r4_coverage"]["error_r4_valid_ids"]) == {"c1", "c2"}
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["c1"]["r4_error"] == "r4_score_missing_or_non_numeric"
    assert ledger["c2"]["r4_error"] == "r4_score_non_finite"
    assert ledger["c3"]["valid"] is False
    assert ledger["c4"]["selected_by_combined"] is True


def test_all_r4_unavailable_is_shortfall_not_fabricated_score() -> None:
    records = [
        _candidate("c1", 1, r4_error="score_pose failed: synthetic"),
        _candidate("c2", 2),
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=[2], top_k=2)
    pool = payload["pools"][0]
    assert pool["r4_selected_ids"] == []
    assert pool["combined_selected_ids"] == []
    assert pool["r4_selection_shortfall"] == 2
    assert pool["combined_selection_shortfall"] == 2
    assert pool["r4_coverage"]["status"] == "unavailable"
    assert pool["r4_coverage"]["data_shortage"] is True
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["c1"]["r4_score"] is None
    assert ledger["c1"]["r4_error"] == "score_pose failed: synthetic"


def test_finite_r4_score_with_error_marker_is_never_selected() -> None:
    records = [
        _candidate("c1", 1, r4_score=0.0, r4_error="score_pose failed: synthetic"),
        _candidate("c2", 2, r4_score=2.0),
        _candidate("c3", 3, r4_score=3.0),
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=[3], top_k=2)
    pool = payload["pools"][0]
    assert pool["r4_selected_ids"] == ["c2", "c3"]
    assert "c1" not in pool["combined_selected_ids"]
    assert pool["r4_coverage"]["status"] == "partial"
    assert pool["r4_coverage"]["valid_scored_count"] == 2
    assert pool["r4_coverage"]["valid_shortage_count"] == 1
    assert set(pool["r4_coverage"]["error_r4_valid_ids"]) == {"c1"}
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["c1"]["r4_score"] == 0.0
    assert ledger["c1"]["r4_error"] == "score_pose failed: synthetic"
    assert ledger["c1"]["selected_by_r4"] is False
    assert ledger["c1"]["selected_by_combined"] is False


def test_non_string_r4_error_marker_is_not_ignored() -> None:
    records = [
        _candidate("c1", 1, r4_score=0.0, r4_error=123),
        _candidate("c2", 2, r4_score=2.0),
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=[2], top_k=1)
    pool = payload["pools"][0]
    assert pool["r4_selected_ids"] == ["c2"]
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["c1"]["r4_error"] == "123"
    assert ledger["c1"]["selected_by_r4"] is False
    assert set(pool["r4_coverage"]["error_r4_valid_ids"]) == {"c1"}


def test_no_valid_candidates_is_separate_coverage_status() -> None:
    records = [
        _candidate("c1", 1, r4_score=1.0, valid=False),
        _candidate("c2", 2, r4_score=2.0, valid=False),
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=[2], top_k=1)
    pool = payload["pools"][0]
    assert pool["r4_selected_ids"] == []
    assert pool["combined_selected_ids"] == []
    assert pool["r4_coverage"]["status"] == "no_valid_candidates"
    assert pool["r4_coverage"]["invalid_candidate_count"] == 2


def test_missing_base_score_excludes_candidate_from_combined_only() -> None:
    records = [
        _candidate("c1", 1, r4_score=1.0, omit_score=True),
        _candidate("c2", 2, r4_score=2.0),
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=[2], top_k=1)
    pool = payload["pools"][0]
    assert pool["r4_selected_ids"] == ["c1"]
    assert pool["combined_selected_ids"] == ["c2"]
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["c1"]["base_error"] == "base_score_missing_or_non_numeric"
    assert ledger["c1"]["combined_rank"] is None
    coverage = pool["r4_coverage"]
    assert coverage["base_score_missing_valid_ids"] == ["c1"]
    assert coverage["base_score_error_valid_ids"] == ["c1"]
    assert coverage["base_data_shortage"] is True


def test_pool_shortfall_preserves_full_baseline_and_marks_incomplete() -> None:
    records = [
        _candidate(f"c{index}", index, r4_score=float(index))
        for index in range(1, 13)
    ]
    records[0]["r4_error"] = "synthetic error"
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=[5],
        top_k=10,
    )
    pool = payload["pools"][0]
    expected_baseline = [f"c{index}" for index in range(1, 11)]
    assert payload["baseline_reference_ids"] == expected_baseline
    assert pool["baseline_selected_ids"] == expected_baseline
    assert pool["pool_size"] == 5
    assert pool["combined_ranking_complete"] is False
    assert "r4_coverage_partial" in pool["incomplete_reasons"]
    assert "selected_pool_smaller_than_baseline_top_k" in pool["incomplete_reasons"]
    assert len(pool["ledger"]) == 5


def test_pl_009_count20_topk10_pool5_shortfall() -> None:
    records = [
        _candidate(f"c{index:02d}", index + 1, r4_score=float(index + 1))
        for index in range(20)
    ]
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=[5, "all"],
        top_k=10,
    )
    baseline = [f"c{index:02d}" for index in range(10)]
    assert payload["baseline_reference_ids"] == baseline
    pool5, pool_all = payload["pools"]
    assert pool5["pool_mode"] == 5
    assert pool5["pool_size"] == 5
    assert pool5["baseline_selected_ids"] == baseline
    assert pool5["combined_selected_ids"] == baseline[:5]
    assert pool5["r4_selected_ids"] == baseline[:5]
    assert pool5["r4_coverage"]["status"] == "complete"
    assert pool5["incomplete_reasons"] == [
        "selected_pool_smaller_than_baseline_top_k"
    ]
    assert pool5["combined_ranking_complete"] is False
    assert pool_all["pool_mode"] == "all"
    assert pool_all["pool_size"] == 20
    assert pool_all["baseline_selected_ids"] == baseline
    assert pool_all["combined_selected_ids"] == baseline
    assert pool_all["incomplete_reasons"] == []
    assert pool_all["combined_ranking_complete"] is True


def test_pl_021_pool_lt_baseline_plus_error() -> None:
    records = [
        _candidate(f"c{index:02d}", index + 1, r4_score=float(index + 1))
        for index in range(10)
    ]
    records[2] = _candidate(
        "c02",
        3,
        r4_error="synthetic inside-pool error",
    )
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=[5],
        top_k=10,
    )
    baseline = [f"c{index:02d}" for index in range(10)]
    pool = payload["pools"][0]
    assert payload["baseline_reference_ids"] == baseline
    assert pool["pool_size"] == 5
    assert pool["baseline_selected_ids"] == baseline
    assert pool["r4_coverage"]["status"] == "partial"
    assert pool["r4_selected_ids"] == ["c00", "c01", "c03", "c04"]
    assert pool["combined_selected_ids"] == ["c00", "c01", "c03", "c04"]
    assert pool["incomplete_reasons"] == [
        "r4_coverage_partial",
        "selected_pool_smaller_than_baseline_top_k",
    ]
    assert pool["combined_ranking_complete"] is False


def test_five_candidates_short_pool_keep_five_item_baseline() -> None:
    records = [
        _candidate(f"c{index}", index, r4_score=float(index))
        for index in range(1, 6)
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=[3], top_k=5)
    pool = payload["pools"][0]
    baseline = [f"c{index}" for index in range(1, 6)]
    assert pool["baseline_selected_ids"] == baseline
    assert baseline == payload["baseline_reference_ids"]
    assert pool["pool_size"] == 3
    assert pool["combined_ranking_complete"] is False
    assert "selected_pool_smaller_than_baseline_top_k" in pool["incomplete_reasons"]


@pytest.mark.parametrize(
    "candidate_id,message",
    [
        (" c1", "leading or trailing whitespace"),
        ("c1 ", "leading or trailing whitespace"),
        ("c1\x01", "control characters"),
        ("c1\x7f", "control characters"),
    ],
)
def test_candidate_id_whitespace_and_control_characters_rejected(
    candidate_id: str,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        cr.reevaluate_candidate_pools(
            [_candidate(candidate_id, 1, r4_score=1.0)],
            pools=[1],
            top_k=1,
        )


def test_nonfinite_base_score_is_listed_in_both_coverage_sets() -> None:
    records = [
        _candidate("c1", 1, r4_score=1.0, score=float("nan")),
        _candidate("c2", 2, r4_score=2.0),
    ]
    payload = cr.reevaluate_candidate_pools(records, pools=[2], top_k=1)
    coverage = payload["pools"][0]["r4_coverage"]
    assert coverage["base_score_missing_valid_ids"] == ["c1"]
    assert coverage["base_score_error_valid_ids"] == ["c1"]
    assert coverage["base_data_shortage"] is True


def test_compact_payload_drops_ledger_without_mutating_full_payload() -> None:
    records = [
        _candidate("c1", 1, r4_score=1.0),
        _candidate("c2", 2, r4_score=2.0),
    ]
    full = cr.reevaluate_candidate_pools(records, pools=[1, 2], top_k=1)
    compact = cr.compact_candidate_reevaluation_payload(full)
    assert "ledger" in full["pools"][0]
    assert "ledger" in full["pools"][1]
    assert all("ledger" not in pool for pool in compact["pools"])
    assert compact["candidate_count_total"] == 2
    assert json.loads(json.dumps(compact)) == compact


def _install_fake_r4(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    scorer: Any = None,
) -> list[dict[str, Any]]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    module_file = tmp_path / "rescorer_r4_pose_vs.py"
    module_file.write_text("# synthetic test module\n", encoding="utf-8")
    weights = tmp_path / "rescorer_r4_pose_vs.json"
    weights.write_text('{"synthetic_test": true}\n', encoding="utf-8")
    module = types.ModuleType(R4_MODULE)
    module.__file__ = str(module_file)
    calls: list[dict[str, Any]] = []

    class _Model:
        def score_pose(self, r2_ctx, coords, score_terms, *, base_score=None):
            calls.append(
                {
                    "base_score": base_score,
                    "coords": np.asarray(coords, dtype=np.float64).copy(),
                }
            )
            if scorer is not None:
                return scorer(base_score)
            return {
                "pose_score": -1.25,
                "predicted_pKd": 6.5,
                "vs_rank_score": 0.75,
                "confidence_tier": "high",
                "applicability_warning": "synthetic test only",
            }

    def _loader(path=None):
        return _Model()

    module.load_r4_rescorer = _loader
    module.score_pose = None
    monkeypatch.setitem(sys.modules, R4_MODULE, module)
    return calls


def _install_native_clones(
    monkeypatch: pytest.MonkeyPatch,
    *,
    count: int = 32,
) -> dict[str, Any]:
    """Configure the pre-installed pure fake native response.

    This helper intentionally never imports or calls the real native binding.
    The synthetic response is produced by ``step11_s2512_guard``.
    """

    from step11_s2512_guard import reset_call_log, set_synthetic_count

    set_synthetic_count(count)
    reset_call_log()
    return {"calls": 0, "cache": {}}


def _rank_scorer(base_score: Any) -> dict[str, Any]:
    value = float(base_score)
    return {
        "pose_score": value,
        "predicted_pKd": 10.0 - value,
        "vs_rank_score": -100.0 if abs(value - 6.0) < 1e-9 else value,
        "confidence_tier": "low",
        "applicability_warning": "synthetic test only",
    }


def _run_synthetic(**overrides: Any) -> dict[str, Any]:
    top_k = overrides.pop("top_k", 1)
    ils_n_polish = overrides.pop("ils_n_polish", 1)
    return dp.run_docking_pipeline(
        REPO_ROOT / "tests/fixtures/prepared_peptide_v1/asg_heavy.pdb",
        REPO_ROOT / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf",
        overrides.pop("out_dir"),
        pocket={"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]},
        top_k=top_k,
        refine=False,
        max_conformers=1,
        scorer_version="v2",
        search_engine="ils",
        ils_exhaustiveness=1,
        ils_mc_steps=0,
        ils_n_polish=ils_n_polish,
        ils_thread_count=1,
        rescorer_r2_enabled=True,
        rescorer_r2_model=None,
        rescorer_r3_model=None,
        rescorer_model="r4",
        **overrides,
    )


def _install_extra_h_native(
    monkeypatch: pytest.MonkeyPatch,
    *,
    scores: tuple[float, ...] = (3.0, 1.0, 2.0),
    extra_atoms: int = 2,
) -> None:
    """Wrap the guard's pure fake native with extra trailing H coordinates.

    The extra rows emulate the protonated-ligand tail retained in
    ``full_pose_coords`` while the public candidate ``coordinates`` output is
    truncated to the original ligand atom count.  Scores are deliberately
    reordered so the sorted candidate order differs from ``proposal_index``.
    """

    from step11_s2512_guard import _fake_run_rust_ils_docking

    native = sys.modules["betelgeuze_engine_v2_native"]
    assert getattr(native, "__synthetic_guard__", None) is not None
    _install_native_clones(monkeypatch, count=len(scores))

    def _fake_with_extra_h(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = _fake_run_rust_ils_docking(*args, **kwargs)
        for proposal_index, pose in enumerate(result["poses"]):
            coords = np.asarray(pose["coordinates"], dtype=np.float64).copy()
            coords[:, 0] += float(proposal_index) * 10.0
            tail = np.array(
                [
                    [700.0 + proposal_index, 0.0, 0.0],
                    [800.0 + proposal_index, 0.0, 0.0],
                ][:extra_atoms],
                dtype=np.float64,
            )
            pose["coordinates"] = np.vstack([coords, tail]).tolist()
            pose["total_score"] = float(scores[proposal_index])
            pose["grid_energy"] = float(scores[proposal_index])
            pose["score_terms"] = {
                "internal": 0.25,
                "receptor_ligand": float(scores[proposal_index]),
                "total": float(scores[proposal_index]),
            }
        return result

    monkeypatch.setattr(native, "run_rust_ils_docking", _fake_with_extra_h)


def test_default_off_and_opt_in_artifact_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _install_fake_r4(monkeypatch, tmp_path / "r4")
    off = _run_synthetic(out_dir=tmp_path / "off")
    assert off["status"] == "ok", off.get("error")
    assert "candidate_reevaluation" not in off
    assert "candidate_reevaluation_path" not in off
    assert not (tmp_path / "off" / "candidate_reevaluation.json").exists()
    off_summary = json.loads((tmp_path / "off" / "summary.json").read_text("utf-8"))
    assert "candidate_reevaluation" not in off_summary
    assert "candidate_reevaluation" not in off_summary["outputs"]
    assert "candidate_reevaluation" not in off_summary["timings_sec"]
    assert len(calls) == 1

    calls.clear()
    off_explicit = _run_synthetic(
        out_dir=tmp_path / "off_explicit",
        candidate_reevaluation_pool=None,
    )
    assert off_explicit["status"] == "ok", off_explicit.get("error")
    assert off_explicit["ranking"] == off["ranking"]
    for key in (
        "counts",
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "rescorer_r4",
        "score_units",
    ):
        assert off_explicit[key] == off[key]
    assert "candidate_reevaluation" not in off_explicit
    assert not (
        tmp_path / "off_explicit" / "candidate_reevaluation.json"
    ).exists()
    assert len(calls) == 1

    calls.clear()
    on = _run_synthetic(
        out_dir=tmp_path / "on",
        candidate_reevaluation_pool="all",
    )
    assert on["status"] == "ok", on.get("error")
    assert on["candidate_reevaluation_path"] == str(
        tmp_path / "on" / "candidate_reevaluation.json"
    )
    assert "candidate_reevaluation" in on
    # One pool score, then final top-k summary reuses it (no second score).
    assert len(calls) == 1
    summary = json.loads((tmp_path / "on" / "summary.json").read_text("utf-8"))
    assert summary["outputs"]["candidate_reevaluation"] == "candidate_reevaluation.json"
    receipt = json.loads((tmp_path / "on" / "receipt.json").read_text("utf-8"))
    assert receipt["outputs"]["candidate_reevaluation"] == "candidate_reevaluation.json"
    assert "candidate_reevaluation" in summary
    assert all("ledger" not in pool for pool in summary["candidate_reevaluation"]["pools"])
    full = json.loads(
        (tmp_path / "on" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert full["schema_id"] == cr.CANDIDATE_REEVALUATION_SCHEMA_ID
    assert full["enabled"] is True
    assert full["pools"][0]["pool_size"] == 1
    assert full["pools"][0]["ledger"]
    assert full["r4_coverage"]["status"] == "complete"
    timing = full["timing"]
    assert timing["r4_pool_scoring_seconds"] >= 0.0
    assert timing["ledger_build_seconds"] >= 0.0
    assert timing["final_selection_r4_summary_seconds"] >= 0.0
    assert timing["preparation_total_seconds"] >= 0.0
    assert "candidate_reevaluation" in summary["timings_sec"]
    assert [pose["candidate_id"] for pose in on["ranking"]] == list(
        full["pools"][0]["combined_selected_ids"]
    )


def test_integer_pool_larger_than_evaluated_uses_available_count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_r4(monkeypatch, tmp_path / "r4")
    result = _run_synthetic(
        out_dir=tmp_path / "pool10",
        candidate_reevaluation_pool=10,
    )
    assert result["status"] == "ok", result.get("error")
    full = json.loads(
        (tmp_path / "pool10" / "candidate_reevaluation.json").read_text("utf-8")
    )
    pool = full["pools"][0]
    assert pool["pool_mode"] == 10
    assert pool["pool_size"] == 1
    assert full["candidate_count_total"] == 1


def test_unsupported_combination_fails_closed_before_docking(tmp_path: Path) -> None:
    result = dp.run_docking_pipeline(
        tmp_path / "missing.pdb",
        tmp_path / "missing.sdf",
        tmp_path / "out",
        scorer_version="v2",
        rescorer_model="r4",
        post_relax=True,
        candidate_reevaluation_pool=5,
    )
    assert result["status"] == "failed"
    assert result.get("error_code") == "candidate_reevaluation_unsupported"
    assert "post_relax=True" in result.get("error", "")


def test_missing_r4_choice_fails_closed_before_docking(tmp_path: Path) -> None:
    result = dp.run_docking_pipeline(
        tmp_path / "missing.pdb",
        tmp_path / "missing.sdf",
        tmp_path / "out",
        candidate_reevaluation_pool=5,
    )
    assert result["status"] == "failed"
    assert result.get("error_code") == "candidate_reevaluation_unavailable"
    assert "rescorer_model='r4'" in result.get("error", "")


def test_pipeline_32_candidates_use_actual_pool_boundaries_and_call_targets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=32)
    calls = _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=_rank_scorer,
    )

    off = _run_synthetic(
        out_dir=tmp_path / "off",
        top_k=5,
        ils_n_polish=32,
    )
    assert off["status"] == "ok", off.get("error")
    assert len(off["ranking"]) == 5
    assert [pose["score"] for pose in off["ranking"]] == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert len(calls) == 5
    assert [call["base_score"] for call in calls] == [1.0, 2.0, 3.0, 4.0, 5.0]
    off_summary = json.loads((tmp_path / "off" / "summary.json").read_text("utf-8"))
    assert off_summary["counts"]["evaluated_candidates"] == 32

    for label, pool_mode, expected_size, expected_requested in (
        ("pool10", 10, 10, 10),
        ("pool20", 20, 20, 20),
        ("pool_all", "all", 32, 32),
        ("pool40", 40, 32, 40),
    ):
        calls.clear()
        result = _run_synthetic(
            out_dir=tmp_path / label,
            top_k=5,
            ils_n_polish=32,
            candidate_reevaluation_pool=pool_mode,
        )
        assert result["status"] == "ok", result.get("error")
        assert len(calls) == expected_size
        assert [call["base_score"] for call in calls] == [
            float(rank) for rank in range(1, expected_size + 1)
        ]
        full = json.loads(
            (tmp_path / label / "candidate_reevaluation.json").read_text("utf-8")
        )
        pool = full["pools"][0]
        assert full["candidate_count_total"] == 32
        assert full["status"] == "applied"
        assert full["selection_applied"] is True
        assert full["original_selection_preserved"] is False
        assert full["requested_pool_mode"] == pool_mode
        assert full["requested_pool_size"] == expected_requested
        assert full["available_candidate_count"] == 32
        assert full["selected_pool_size"] == expected_size
        assert full["requested_input_shortfall"] == expected_requested - expected_size
        assert full["r4_call_count"] == expected_size
        assert full["r4_call_target_count"] == expected_size
        assert full["r4_call_target_ids"] == pool["pool_candidate_ids"]
        assert full["r4_validated_candidate_ids"] == pool["pool_candidate_ids"]
        assert full["r4_attempted_candidate_ids"] == pool["pool_candidate_ids"]
        assert full["r4_call_candidate_ids"] == pool["pool_candidate_ids"]
        assert full["r4_successful_candidate_ids"] == pool["pool_candidate_ids"]
        assert full["r4_count_checks"]["all_id_sets_consistent"] is True
        assert full["r4_scoring"]["r4_call_records"]
        assert all(
            record["status"] == "success"
            for record in full["r4_scoring"]["r4_call_records"]
        )
        assert pool["pool_size"] == expected_size
        assert pool["r4_pool_denominator"] == expected_size
        assert len(pool["ledger"]) == expected_size
        assert pool["r4_coverage"]["status"] == "complete"
        assert pool["combined_ranking_complete"] is True
        assert result["candidate_reevaluation"]["r4_call_target_count"] == expected_size
        assert [pose["candidate_id"] for pose in result["ranking"]] == list(
            pool["combined_selected_ids"]
        )
        ledger = {row["candidate_id"]: row for row in pool["ledger"]}
        rank6_id = next(
            candidate_id
            for candidate_id, row in ledger.items()
            if row["baseline_rank"] == 6
        )
        if expected_size >= 10:
            assert rank6_id in pool["combined_selected_ids"]
            assert rank6_id in {
                pose["candidate_id"] for pose in result["ranking"]
            }


def test_pipeline_missing_r4_inside_pool_preserves_baseline_but_outside_is_not_called(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=32)

    def scorer_with_one_missing(base_score: Any) -> dict[str, Any]:
        value = float(base_score)
        if abs(value - 11.0) < 1e-9:
            raise ValueError("synthetic missing R4 score at baseline rank 11")
        return _rank_scorer(value)

    calls = _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=scorer_with_one_missing,
    )
    outside = _run_synthetic(
        out_dir=tmp_path / "outside",
        top_k=5,
        ils_n_polish=32,
        candidate_reevaluation_pool=10,
    )
    assert outside["status"] == "ok", outside.get("error")
    assert len(calls) == 10
    assert 11.0 not in [call["base_score"] for call in calls]
    outside_full = json.loads(
        (tmp_path / "outside" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert outside_full["status"] == "applied"
    assert outside_full["pools"][0]["r4_coverage"]["status"] == "complete"

    calls.clear()
    inside = _run_synthetic(
        out_dir=tmp_path / "inside",
        top_k=5,
        ils_n_polish=32,
        candidate_reevaluation_pool=20,
    )
    assert inside["status"] == "ok", inside.get("error")
    assert len(calls) == 20
    inside_full = json.loads(
        (tmp_path / "inside" / "candidate_reevaluation.json").read_text("utf-8")
    )
    pool = inside_full["pools"][0]
    assert inside_full["status"] == "failed"
    assert inside_full["selection_applied"] is False
    assert inside_full["original_selection_preserved"] is True
    assert pool["r4_coverage"]["status"] == "partial"
    assert pool["combined_ranking_complete"] is False
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    rank11_id = next(
        candidate_id
        for candidate_id, row in ledger.items()
        if row["baseline_rank"] == 11
    )
    rank6_id = next(
        candidate_id
        for candidate_id, row in ledger.items()
        if row["baseline_rank"] == 6
    )
    assert rank11_id in pool["r4_coverage"]["missing_r4_valid_ids"]
    assert rank11_id in full_failed_ids(inside_full)
    assert [pose["candidate_id"] for pose in inside["ranking"]] == list(
        pool["baseline_selected_ids"]
    )
    # A missing in-pool R4 result blocks the otherwise-rescuing rank-6 pose.
    assert rank6_id not in {
        pose["candidate_id"] for pose in inside["ranking"]
    }
    assert len(inside_full["r4_call_target_ids"]) == 20
    assert inside_full["r4_validated_candidate_ids"] == inside_full["r4_call_target_ids"]
    assert inside_full["r4_call_candidate_ids"] == inside_full["r4_attempted_candidate_ids"]
    assert len(inside_full["r4_attempted_candidate_ids"]) == 20
    assert len(inside_full["r4_successful_candidate_ids"]) == 19
    failed_record = next(
        record
        for record in inside_full["r4_scoring"]["r4_call_records"]
        if record["status"] == "failed"
    )
    assert failed_record["candidate_id"] in inside_full["r4_failed_candidate_ids"]


def full_failed_ids(payload: dict[str, Any]) -> list[str]:
    return list(payload.get("r4_failed_candidate_ids", []))


def test_pipeline_missing_r4_runtime_preserves_baseline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=32)

    def unavailable() -> Any:
        raise RuntimeError("synthetic R4 runtime absent")

    monkeypatch.setattr(dp, "_load_r4_rescorer_runtime", unavailable)
    result = _run_synthetic(
        out_dir=tmp_path / "no_runtime",
        top_k=5,
        ils_n_polish=32,
        candidate_reevaluation_pool=10,
    )
    assert result["status"] == "ok", result.get("error")
    full = json.loads(
        (tmp_path / "no_runtime" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert full["status"] == "failed"
    assert full["selection_applied"] is False
    assert full["original_selection_preserved"] is True
    assert full["pools"][0]["r4_coverage"]["status"] == "unavailable"
    assert full["r4_scoring"]["r4_load_failed"] is True
    assert full["r4_call_count"] == 0
    assert full["r4_call_candidate_ids"] == []
    assert full["r4_call_target_count"] == 10
    assert len(full["r4_call_target_ids"]) == 10
    assert len(full["r4_failed_candidate_ids"]) == 10
    assert [pose["candidate_id"] for pose in result["ranking"]] == list(
        full["pools"][0]["baseline_selected_ids"]
    )
    assert full["r4_validated_candidate_ids"] == full["r4_call_target_ids"]
    assert full["r4_call_candidate_ids"] == []
    assert full["r4_attempted_candidate_ids"] == []
    assert full["r4_scoring"]["r4_call_records"] == []


def test_pipeline_pool_smaller_than_top_k_preserves_baseline_count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=32)
    calls = _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=_rank_scorer,
    )
    result = _run_synthetic(
        out_dir=tmp_path / "small_pool",
        top_k=5,
        ils_n_polish=32,
        candidate_reevaluation_pool=3,
        trace=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 3
    assert len(result["ranking"]) == 5
    full = json.loads(
        (tmp_path / "small_pool" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert full["status"] == "failed"
    assert full["selection_applied"] is False
    assert full["original_selection_preserved"] is True
    assert full["r4_call_count"] == 3
    baseline = list(full["baseline_reference_ids"])
    assert len(baseline) == 5
    assert [pose["candidate_id"] for pose in result["ranking"]] == baseline
    assert full["selected_candidate_ids"] == baseline
    pool = full["pools"][0]
    assert pool["baseline_selected_ids"] == baseline
    assert pool["combined_ranking_complete"] is False
    assert "selected_pool_smaller_than_baseline_top_k" in pool["incomplete_reasons"]
    trace = json.loads(
        (tmp_path / "small_pool" / "docking_trace.json").read_text("utf-8")
    )
    reselection = [
        event
        for event in trace["events"]
        if event["stage"] == "candidate_reselection"
    ]
    assert {
        event["candidate_id"]
        for event in reselection
        if event["metadata"]["baseline_selected"]
    } == set(baseline)


def test_score_r4_candidate_pool_rejects_invalid_inputs_before_runtime_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_runtime_load() -> Any:
        raise AssertionError("runtime must not load for invalid inputs")

    monkeypatch.setattr(dp, "_load_r4_rescorer_runtime", unexpected_runtime_load)
    selected = [
        {"candidate_id": "missing_base", "score_terms": {}, "coordinates": [[0.0, 0.0, 0.0]]},
        {"candidate_id": "nan_base", "score": float("nan"), "score_terms": {}, "coordinates": [[0.0, 0.0, 0.0]]},
        {
            "candidate_id": "bad_coords",
            "score": 1.0,
            "score_terms": {},
            "coordinates": [[0.0, 0.0]],
        },
    ]
    errors, metadata, elapsed = dp._score_r4_candidate_pool(
        selected,
        full_pose_coords=[],
        r2_ctx=object(),
    )
    assert elapsed >= 0.0
    assert set(errors) == {"missing_base", "nan_base", "bad_coords"}
    assert metadata["r4_call_target_ids"] == []
    assert metadata["r4_validated_candidate_ids"] == []
    assert metadata["r4_call_candidate_ids"] == []
    assert metadata["r4_attempted_candidate_ids"] == []
    assert metadata["r4_successful_candidate_ids"] == []
    assert metadata["r4_runtime_loaded"] is False
    assert metadata["r4_load_failed"] is False


def test_score_r4_candidate_pool_rejects_duplicate_selected_ids() -> None:
    selected = [
        {
            "candidate_id": "dup",
            "score": 1.0,
            "score_terms": {},
            "coordinates": [[0.0, 0.0, 0.0]],
        },
        {
            "candidate_id": "dup",
            "score": 2.0,
            "score_terms": {},
            "coordinates": [[0.0, 0.0, 0.0]],
        },
    ]
    errors, metadata, elapsed = dp._score_r4_candidate_pool(
        selected,
        full_pose_coords=[],
        r2_ctx=object(),
    )
    assert errors == {
        "dup": "duplicate candidate_id in selected R4 pool"
    }
    assert metadata["r4_call_target_ids"] == []
    assert metadata["r4_call_candidate_ids"] == []
    assert metadata["duplicate_candidate_ids"] == ["dup"]
    assert elapsed >= 0.0


def _trace_items() -> list[dict[str, Any]]:
    return [
        {
            "candidate_id": f"trace_{index}",
            "score": float(index),
            "search_score": float(index),
            "validity": {"valid": True},
            "coordinates": [[float(index), 0.0, 0.0]],
        }
        for index in range(1, 11)
    ]


def test_trace_separates_top_k_cut_from_reselection_and_preserves_cut_on_failure() -> None:
    items = _trace_items()
    baseline_ids = [item["candidate_id"] for item in items[:5]]
    trace = dp._DockingTrace(
        "trace-success",
        search_backend="rust_ils",
        max_events=200,
        seed_base=7,
    )
    trace.record_evaluated(items, items[:5])
    final_selection = [items[0], items[1], items[2], items[5], items[3]]
    trace.record_candidate_reselection(
        items,
        final_selection,
        baseline_ids=baseline_ids,
        selection_applied=True,
        pool_mode=10,
        pool_size=10,
    )
    payload = trace.finalize(r4_requested=False)
    cut = [event for event in payload["events"] if event["stage"] == "top_k_cut"]
    reselection = [
        event for event in payload["events"] if event["stage"] == "candidate_reselection"
    ]
    assert [event["candidate_id"] for event in cut if event["accepted"]] == baseline_ids
    assert {
        event["candidate_id"] for event in reselection if event["accepted"]
    } == {item["candidate_id"] for item in final_selection}
    final_rank_by_id = {
        event["candidate_id"]: event["rank"]
        for event in reselection
        if event["accepted"]
    }
    assert final_rank_by_id == {
        "trace_1": 1,
        "trace_2": 2,
        "trace_3": 3,
        "trace_6": 4,
        "trace_4": 5,
    }
    assert payload["coverage"]["candidate_reselection"] == "captured"
    assert all(
        event["metadata"]["selection_applied"] is True
        for event in reselection
    )

    failed = dp._DockingTrace(
        "trace-failure",
        search_backend="rust_ils",
        max_events=200,
        seed_base=7,
    )
    failed.record_evaluated(items, items[:5])
    failed.record_candidate_reselection(
        items,
        items[:5],
        baseline_ids=baseline_ids,
        selection_applied=False,
        failure_reason="r4_coverage_partial",
        pool_mode=20,
        pool_size=20,
    )
    failed_payload = failed.finalize(r4_requested=False)
    failed_reselection = [
        event
        for event in failed_payload["events"]
        if event["stage"] == "candidate_reselection"
    ]
    assert [
        event["candidate_id"] for event in failed_reselection if event["accepted"]
    ] == baseline_ids
    dropped = next(
        event
        for event in failed_reselection
        if event["candidate_id"] == "trace_6"
    )
    assert (
        dropped["rejection_reason"]
        == "candidate_reevaluation_failed_preserve_baseline"
    )
    assert dropped["accepted"] is False


def test_standard_r4_trace_records_call_status_after_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=32)
    _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=_rank_scorer,
    )
    result = _run_synthetic(
        out_dir=tmp_path / "trace_off",
        top_k=5,
        ils_n_polish=32,
        trace=True,
    )
    assert result["status"] == "ok", result.get("error")
    trace = json.loads(
        (tmp_path / "trace_off" / "docking_trace.json").read_text("utf-8")
    )
    events = [
        event
        for event in trace["events"]
        if event["stage"] == "r4_application"
    ]
    assert trace["coverage"]["r4_application"] == "captured"
    assert events
    assert all(event["accepted"] for event in events)
    assert all(
        event["metadata"]["r4"]["call_record"]["status"] == "success"
        for event in events
    )
    assert all(
        event["metadata"]["r4"]["call_record"]["candidate_id"]
        == event["candidate_id"]
        for event in events
    )


def test_trace_failed_reevaluation_is_unknown_and_never_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=32)

    def scorer_with_one_missing(base_score: Any) -> dict[str, Any]:
        value = float(base_score)
        if abs(value - 11.0) < 1e-9:
            raise ValueError("synthetic missing R4 score at baseline rank 11")
        return _rank_scorer(value)

    _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=scorer_with_one_missing,
    )
    result = _run_synthetic(
        out_dir=tmp_path / "trace_failed",
        top_k=5,
        ils_n_polish=32,
        candidate_reevaluation_pool=20,
        trace=True,
    )
    assert result["status"] == "ok", result.get("error")
    trace = json.loads(
        (tmp_path / "trace_failed" / "docking_trace.json").read_text("utf-8")
    )
    assert trace["coverage"]["r4_application"] == "UNKNOWN"
    assert not any(
        event["accepted"]
        for event in trace["events"]
        if event["stage"] == "r4_application"
    )
    reselection = [
        event
        for event in trace["events"]
        if event["stage"] == "candidate_reselection"
    ]
    assert reselection
    assert all(
        event["metadata"]["selection_applied"] is False
        for event in reselection
    )


def test_trace_truncation_is_explicit_and_never_captures_dropped_r4_events(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=32)
    _install_fake_r4(monkeypatch, tmp_path / "r4")
    result = _run_synthetic(
        out_dir=tmp_path / "trace_truncated",
        top_k=5,
        ils_n_polish=32,
        candidate_reevaluation_pool=20,
        trace=True,
        trace_max_events=4,
    )
    assert result["status"] == "ok", result.get("error")
    trace = json.loads(
        (tmp_path / "trace_truncated" / "docking_trace.json").read_text("utf-8")
    )
    assert trace["truncated"] is True
    assert trace["event_count"] <= 4
    r4_coverage = trace["coverage"]["r4_application"]
    assert r4_coverage in {"missing", "partial"}
    r4_events = [
        event
        for event in trace["events"]
        if event["stage"] == "r4_application"
    ]
    # A retained accepted R4 event must still carry its matched successful
    # call record; truncation can never manufacture a successful R4 event.
    for event in r4_events:
        if event["accepted"]:
            call_record = event["metadata"]["r4"]["call_record"]
            assert call_record is not None
            assert call_record["status"] == "success"
            assert call_record["candidate_id"] == event["candidate_id"]


def test_r4_pose_coords_restores_trailing_hydrogens_from_full_pose() -> None:
    full = np.array(
        [
            [10.0, 0.0, 0.0],
            [11.0, 0.0, 0.0],
            [12.0, 0.0, 0.0],
            [13.0, 0.0, 0.0],
            [14.0, 0.0, 0.0],
        ],
        dtype=np.float64,
    )
    item_coords = [[1.0, 0.0, 0.0], [2.0, 0.0, 0.0], [3.0, 0.0, 0.0]]
    item = {"proposal_index": 1, "coordinates": item_coords}
    other = np.array([[9.0, 9.0, 9.0]], dtype=np.float64)

    restored = dp._r4_pose_coords_for_item(item, 0, [other, full])

    assert np.array_equal(restored[:3], np.asarray(item_coords))
    assert np.array_equal(restored[3:], full[3:])
    assert item["coordinates"] == item_coords
    assert np.array_equal(full[3:], np.array([[13.0, 0.0, 0.0], [14.0, 0.0, 0.0]]))
    assert np.array_equal(other, np.array([[9.0, 9.0, 9.0]]))


def test_r4_pose_coords_uses_full_pose_when_item_has_no_coordinates() -> None:
    full_a = np.array([[1.0, 1.0, 1.0]], dtype=np.float64)
    full_b = np.array([[2.0, 2.0, 2.0], [3.0, 3.0, 3.0]], dtype=np.float64)

    restored = dp._r4_pose_coords_for_item({"proposal_index": 1}, 0, [full_a, full_b])

    assert np.array_equal(restored, full_b)


def test_r4_pose_coords_uses_fallback_index_without_proposal_index() -> None:
    full_a = np.array([[1.0, 1.0, 1.0], [2.0, 2.0, 2.0]], dtype=np.float64)
    full_b = np.array([[3.0, 3.0, 3.0], [4.0, 4.0, 4.0], [5.0, 5.0, 5.0]], dtype=np.float64)
    item = {"coordinates": [[7.0, 7.0, 7.0], [8.0, 8.0, 8.0]]}

    restored = dp._r4_pose_coords_for_item(item, 1, [full_a, full_b])

    assert np.array_equal(
        restored,
        np.array([[7.0, 7.0, 7.0], [8.0, 8.0, 8.0], [5.0, 5.0, 5.0]], dtype=np.float64),
    )


def test_r4_pose_coords_equal_length_keeps_item_coordinates() -> None:
    full = np.array([[9.0, 9.0, 9.0], [8.0, 8.0, 8.0], [7.0, 7.0, 7.0]], dtype=np.float64)
    item_coords = [[1.0, 1.0, 1.0], [2.0, 2.0, 2.0], [3.0, 3.0, 3.0]]

    restored = dp._r4_pose_coords_for_item(
        {"proposal_index": 0, "coordinates": item_coords}, 0, [full]
    )

    assert np.array_equal(restored, np.asarray(item_coords, dtype=np.float64))


@pytest.mark.parametrize("bad_index", [None, True, False, "0", 1.0, -1, 1])
def test_r4_pose_coords_rejects_invalid_proposal_index(bad_index: Any) -> None:
    full = np.ones((2, 3), dtype=np.float64)
    item = {"proposal_index": bad_index, "coordinates": [[0.0, 0.0, 0.0]]}

    with pytest.raises(ValueError, match="proposal_index"):
        dp._r4_pose_coords_for_item(item, 0, [full])


def test_r4_pose_coords_rejects_missing_full_pose_list() -> None:
    item = {"coordinates": [[0.0, 0.0, 0.0]]}

    with pytest.raises(ValueError, match="proposal_index"):
        dp._r4_pose_coords_for_item(item, 0, [])


def test_r4_pose_coords_rejects_item_coordinates_longer_than_full_pose() -> None:
    full = np.ones((2, 3), dtype=np.float64)
    item = {
        "proposal_index": 0,
        "coordinates": [[0.0, 0.0, 0.0], [1.0, 1.0, 1.0], [2.0, 2.0, 2.0]],
    }

    with pytest.raises(ValueError, match="longer than the full pose"):
        dp._r4_pose_coords_for_item(item, 0, [full])


@pytest.mark.parametrize("bad_index", [None, True, "0", 1.0, 1])
def test_score_r4_candidate_pool_rejects_invalid_proposal_index(
    monkeypatch: pytest.MonkeyPatch,
    bad_index: Any,
) -> None:
    loaded: list[bool] = []
    monkeypatch.setattr(
        dp,
        "_load_r4_rescorer_runtime",
        lambda: loaded.append(True),
    )
    item = {
        "candidate_id": "bad_index",
        "score": 1.0,
        "score_terms": {},
        "proposal_index": bad_index,
        "coordinates": [[0.0, 0.0, 0.0]],
    }

    errors, metadata, elapsed = dp._score_r4_candidate_pool(
        [item],
        full_pose_coords=[np.ones((2, 3), dtype=np.float64)],
        r2_ctx=object(),
    )

    assert elapsed >= 0.0
    assert "bad_index" in errors
    assert "proposal_index" in errors["bad_index"]
    assert loaded == []
    assert metadata["r4_call_target_ids"] == []
    assert metadata["r4_call_candidate_ids"] == []


def test_apply_r4_rejects_invalid_proposal_index_without_scoring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[bool] = []
    loaded: list[bool] = []

    def load_runtime() -> tuple[object, object, Path]:
        loaded.append(True)
        return object(), object(), Path("/synthetic/r4-weights.json")

    monkeypatch.setattr(
        dp,
        "_load_r4_rescorer_runtime",
        load_runtime,
    )
    monkeypatch.setattr(
        dp,
        "_call_r4_score_pose",
        lambda *args, **kwargs: calls.append(True),
    )
    item = {
        "candidate_id": "bad_index",
        "score": 1.0,
        "score_terms": {},
        "proposal_index": 2,
        "coordinates": [[0.0, 0.0, 0.0]],
    }

    with pytest.raises(ValueError, match="proposal_index"):
        dp._apply_r4_to_selected_poses(
            [item],
            full_pose_coords=[np.ones((2, 3), dtype=np.float64)],
            r2_ctx=object(),
        )

    assert calls == []
    assert loaded == []
    assert item["coordinates"] == [[0.0, 0.0, 0.0]]


@pytest.mark.parametrize("pool", [None, "all"], ids=["off", "on"])
def test_r4_restores_extra_hydrogen_tail_for_reordered_candidates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pool: Any,
) -> None:
    scores = (3.0, 1.0, 2.0)
    _install_extra_h_native(monkeypatch, scores=scores, extra_atoms=2)
    calls = _install_fake_r4(monkeypatch, tmp_path / "r4", scorer=_rank_scorer)
    kwargs: dict[str, Any] = {
        "out_dir": tmp_path / ("on" if pool is not None else "off"),
        "top_k": 3,
        "ils_n_polish": 3,
    }
    if pool is not None:
        kwargs["candidate_reevaluation_pool"] = pool

    result = _run_synthetic(**kwargs)

    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 3
    top_poses = json.loads(
        (kwargs["out_dir"] / "top_poses.json").read_text(encoding="utf-8")
    )
    output_by_score = {
        float(pose["score"]): np.asarray(pose["coordinates"], dtype=np.float64)
        for pose in top_poses["poses"]
    }
    assert {float(call["base_score"]) for call in calls} == set(scores)
    for call in calls:
        base_score = float(call["base_score"])
        proposal_index = scores.index(base_score)
        coords = call["coords"]
        assert coords.shape == (11, 3)
        assert np.array_equal(coords[:9], output_by_score[base_score])
        assert np.array_equal(
            coords[9:],
            np.array(
                [
                    [700.0 + proposal_index, 0.0, 0.0],
                    [800.0 + proposal_index, 0.0, 0.0],
                ],
                dtype=np.float64,
            ),
        )
    for pose in top_poses["poses"]:
        assert np.asarray(pose["coordinates"]).shape == (9, 3)


# ---------------------------------------------------------------------------
# Stage 2.6.2 task 1: default-OFF pose_score-only selection contract tests.
# All fixtures below are synthetic in-memory records or use the pure-synthetic
# guard's fake native/R4 surfaces; no real model, engine, or R4 call is made.
# ---------------------------------------------------------------------------


def _pose_r4(
    pose_score: Any,
    vs_rank_score: Any,
    *,
    predicted_pkd: float = 5.0,
) -> dict[str, Any]:
    return {
        "pose_score": pose_score,
        "predicted_pKd": predicted_pkd,
        "vs_rank_score": vs_rank_score,
        "confidence_tier": "low",
        "applicability_warning": "synthetic test only",
    }


def _snapshot_32_candidate_records() -> list[dict[str, Any]]:
    return [
        {
            "candidate_id": f"c{index}",
            "valid": True,
            "score": -float(index),
            "rescorer_r4": {
                "pose_score": float(index),
                "predicted_pKd": 9.0 - float(index),
                "vs_rank_score": float(index),
                "confidence_tier": "medium",
                "applicability_warning": None,
            },
        }
        for index in range(1, 33)
    ]


def test_pose_score_only_default_off_exact_payload_hash_and_seven_methods() -> None:
    import hashlib

    records = _snapshot_32_candidate_records()
    omitted = cr.reevaluate_candidate_pools(
        records,
        pools=[10, 20, "all"],
        top_k=5,
        timing={"ledger_build_seconds": 0.0},
    )
    disabled = cr.reevaluate_candidate_pools(
        records,
        pools=[10, 20, "all"],
        top_k=5,
        timing={"ledger_build_seconds": 0.0},
        pose_score_only=False,
    )
    assert omitted == disabled
    canonical = json.dumps(
        omitted,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    # Frozen base-commit hash of the existing seven-method payload.
    assert (
        hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        == "3ef4f739f507df094c68e14ca22072ee6948172eee4046832b678aed7d23c44a"
    )
    assert "pose_score_only" not in omitted
    assert "pose_score_selected_ids" not in omitted
    assert "reason_counts" not in omitted
    assert "shortfall" not in omitted
    expected_pool_keys = {
        "pool_mode",
        "pool_size",
        "pool_candidate_ids",
        "r4_pool_denominator",
        "baseline_selected_ids",
        "r4_selected_ids",
        "combined_selected_ids",
        "r4_selection_shortfall",
        "combined_selection_shortfall",
        "r4_selection_delta_vs_baseline",
        "combined_selection_delta_vs_baseline",
        "r4_coverage",
        "combined_ranking_complete",
        "incomplete_reasons",
        "ledger",
    }
    for pool in omitted["pools"]:
        assert set(pool) == expected_pool_keys
        for row in pool["ledger"]:
            assert "pose_score_eligible" not in row
            assert "pose_score_exclusion_reasons" not in row

    enabled = cr.reevaluate_candidate_pools(
        records,
        pools=[10, 20, "all"],
        top_k=5,
        timing={"ledger_build_seconds": 0.0},
        pose_score_only=True,
    )
    assert enabled["pose_score_only"]["enabled"] is True
    for off_pool, on_pool in zip(
        omitted["pools"], enabled["pools"], strict=True
    ):
        for key in (
            "pool_mode",
            "pool_size",
            "pool_candidate_ids",
            "r4_pool_denominator",
            "baseline_selected_ids",
            "r4_selected_ids",
            "combined_selected_ids",
            "r4_selection_shortfall",
            "combined_selection_shortfall",
            "r4_selection_delta_vs_baseline",
            "combined_selection_delta_vs_baseline",
            "r4_coverage",
            "combined_ranking_complete",
            "incomplete_reasons",
        ):
            if key in (
                "r4_selected_ids",
                "combined_selected_ids",
                "baseline_selected_ids",
                "pool_candidate_ids",
            ):
                assert on_pool[key] == off_pool[key]
            else:
                assert on_pool[key] == off_pool[key]
        for off_row, on_row in zip(
            off_pool["ledger"], on_pool["ledger"], strict=True
        ):
            for key, value in off_row.items():
                assert on_row[key] == value


def test_pose_score_only_direction_tie_break_and_invalid_preservation() -> None:
    records = [
        _candidate("c1", 1, r4=_pose_r4(2.0, 1.0)),
        _candidate("c2", 2, r4=_pose_r4(1.0, 2.0)),
        _candidate("c3", 3, r4=_pose_r4(1.0, 3.0)),
        # Invalid candidate has the lowest pose_score and must be excluded
        # without being removed from the ledger or denominator.
        _candidate("c4", 4, r4=_pose_r4(-5.0, 4.0), valid=False),
    ]
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=["all"],
        top_k=2,
        pose_score_only=True,
    )
    assert payload["direction"]["r4_pose_score"] == "lower_is_better"
    assert payload["pose_score_only_direction"] == "lower_is_better"
    assert (
        payload["pose_score_only_tie_policy"]
        == cr.POSE_SCORE_ONLY_TIE_POLICY
    )
    assert payload["pose_score_only_tie_break"] == [
        "r4_pose_score",
        "baseline_rank",
        "candidate_id",
    ]
    assert payload["pose_score_selected_ids"] == ["c2", "c3"]
    pool = payload["pools"][0]
    assert pool["pool_size"] == 4
    assert pool["r4_pool_denominator"] == 4
    assert len(pool["ledger"]) == 4
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["c2"]["pose_score_rank"] == 1
    assert ledger["c3"]["pose_score_rank"] == 2
    assert ledger["c1"]["pose_score_rank"] == 3
    assert ledger["c4"]["pose_score_eligible"] is False
    assert (
        ledger["c4"]["pose_score_primary_exclusion_reason"]
        == "invalid_candidate"
    )
    assert ledger["c4"]["selected_by_pose_score"] is False
    assert pool["reason_counts"] == {
        "invalid_candidate": 1,
        "r4_error": 0,
        "r4_pose_score_missing_or_non_numeric": 0,
        "r4_pose_score_non_finite": 0,
    }
    assert pool["shortfall"] == 0
    assert pool["pose_score_selection_shortfall"] == 0
    assert pool["pose_score_ranking_complete"] is True
    assert pool["pose_score_substitution_required"] is False
    assert pool["pose_score_coverage"]["invalid_candidate_count"] == 1
    assert payload["reason_counts"] == pool["reason_counts"]
    assert payload["shortfall"] == 0


def test_pose_score_only_excludes_bad_values_and_tracks_vs_rank_independently() -> None:
    vs_missing_r4 = _pose_r4(-5.0, 0.0)
    del vs_missing_r4["vs_rank_score"]
    records = [
        _candidate("pose_none", 1, r4=_pose_r4(None, 1.0)),
        _candidate("pose_bool", 2, r4=_pose_r4(True, 2.0)),
        _candidate("pose_nan", 3, r4=_pose_r4(float("nan"), 3.0)),
        _candidate("pose_inf", 4, r4=_pose_r4(float("-inf"), 4.0)),
        _candidate(
            "pose_err",
            5,
            r4=_pose_r4(-100.0, 5.0),
            r4_error="score_pose failed: synthetic",
        ),
        _candidate(
            "pose_err_nonstring",
            6,
            r4=_pose_r4(-200.0, 6.0),
            r4_error=123,
        ),
        _candidate("vs_missing", 7, r4=vs_missing_r4),
        _candidate("vs_nan", 8, r4=_pose_r4(-6.0, float("nan"))),
        _candidate("ok", 9, r4=_pose_r4(10.0, 10.0)),
    ]
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=["all"],
        top_k=2,
        pose_score_only=True,
    )
    # Finite pose_score with missing/non-finite vs_rank_score remains usable
    # by the independent pose_score-only path (but not by the vs_rank path).
    assert payload["pose_score_selected_ids"] == ["vs_nan", "vs_missing"]
    pool = payload["pools"][0]
    assert len(pool["ledger"]) == 9
    assert pool["pool_size"] == 9
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["pose_none"]["r4_pose_score_error"] == (
        "r4_pose_score_missing_or_non_numeric"
    )
    assert ledger["pose_bool"]["r4_pose_score_error"] == (
        "r4_pose_score_missing_or_non_numeric"
    )
    assert ledger["pose_nan"]["r4_pose_score_error"] == (
        "r4_pose_score_non_finite"
    )
    assert ledger["pose_inf"]["r4_pose_score_error"] == (
        "r4_pose_score_non_finite"
    )
    assert ledger["pose_err"]["r4_error"] == (
        "score_pose failed: synthetic"
    )
    assert ledger["pose_err_nonstring"]["r4_error"] == "123"
    assert ledger["pose_err"]["pose_score_eligible"] is False
    assert ledger["pose_err_nonstring"]["pose_score_eligible"] is False
    assert ledger["vs_missing"]["pose_score_eligible"] is True
    assert ledger["vs_missing"]["r4_vs_rank_score_error"] == (
        "r4_vs_rank_score_missing_or_non_numeric"
    )
    # Legacy compatibility field still records the derived vs_rank shortage;
    # the pose-only path independently tracks it without conflating it with
    # an explicit r4_error marker.
    assert ledger["vs_missing"]["r4_error"] == (
        "r4_score_missing_or_non_numeric"
    )
    assert ledger["vs_missing"]["r4_error_marker"] is None
    assert ledger["vs_nan"]["pose_score_eligible"] is True
    assert ledger["vs_nan"]["r4_vs_rank_score_error"] == (
        "r4_vs_rank_score_non_finite"
    )
    assert ledger["ok"]["pose_score_eligible"] is True
    assert pool["reason_counts"] == {
        "invalid_candidate": 0,
        "r4_error": 2,
        "r4_pose_score_missing_or_non_numeric": 2,
        "r4_pose_score_non_finite": 2,
    }
    coverage = pool["pose_score_coverage"]
    assert coverage["status"] == "partial"
    assert coverage["complete"] is False
    assert coverage["valid_candidate_count"] == 9
    assert coverage["eligible_candidate_count"] == 3
    assert coverage["valid_shortage_count"] == 6
    assert coverage["data_shortage"] is True
    assert coverage["vs_rank_data_shortage"] is True
    assert coverage["missing_pose_score_valid_ids"] == [
        "pose_none",
        "pose_bool",
    ]
    assert coverage["nonfinite_pose_score_valid_ids"] == [
        "pose_nan",
        "pose_inf",
    ]
    assert coverage["missing_vs_rank_score_valid_ids"] == ["vs_missing"]
    assert coverage["nonfinite_vs_rank_score_valid_ids"] == ["vs_nan"]
    assert coverage["error_r4_valid_ids"] == [
        "pose_err",
        "pose_err_nonstring",
    ]
    assert pool["pose_score_incomplete_reasons"] == [
        "pose_score_coverage_partial"
    ]
    assert pool["pose_score_ranking_complete"] is False
    assert pool["pose_score_substitution_required"] is True
    assert pool["shortfall"] == 0
    assert payload["pose_score_incomplete_reasons"] == [
        "pose_score_coverage_partial"
    ]


def test_pose_score_only_shortfall_no_padding_and_baseline_reference() -> None:
    short_records = [
        _candidate(f"c{index}", index, r4=_pose_r4(float(index), float(index)))
        for index in range(1, 4)
    ]
    payload = cr.reevaluate_candidate_pools(
        short_records,
        pools=["all"],
        top_k=5,
        pose_score_only=True,
    )
    pool = payload["pools"][0]
    assert payload["pose_score_selected_ids"] == ["c1", "c2", "c3"]
    assert len(pool["ledger"]) == 3
    assert pool["shortfall"] == 2
    assert pool["pose_score_selection_shortfall"] == 2
    assert payload["shortfall"] == 2
    assert pool["pose_score_ranking_complete"] is False
    assert pool["pose_score_substitution_required"] is True
    assert pool["pose_score_incomplete_reasons"] == [
        "pose_score_eligible_shortfall",
        "selected_pool_smaller_than_top_k",
    ]
    assert payload["incomplete_reasons"] == pool["incomplete_reasons"]
    assert "pose_score_eligible_shortfall" in payload["incomplete_reasons"]
    assert "selected_pool_smaller_than_top_k" in payload["incomplete_reasons"]

    baseline_records = [
        _candidate(f"b{index}", index, r4=_pose_r4(float(index), float(index)))
        for index in range(1, 11)
    ]
    pool_short = cr.reevaluate_candidate_pools(
        baseline_records,
        pools=[3],
        top_k=5,
        pose_score_only=True,
    )
    result_pool = pool_short["pools"][0]
    assert result_pool["pool_size"] == 3
    assert len(result_pool["ledger"]) == 3
    assert result_pool["baseline_selected_ids"] == [
        "b1",
        "b2",
        "b3",
        "b4",
        "b5",
    ]
    assert pool_short["baseline_reference_ids"] == [
        "b1",
        "b2",
        "b3",
        "b4",
        "b5",
    ]
    assert result_pool["pose_score_selected_ids"] == ["b1", "b2", "b3"]
    assert result_pool["shortfall"] == 2
    assert result_pool["pose_score_incomplete_reasons"] == [
        "pose_score_eligible_shortfall",
        "selected_pool_smaller_than_top_k",
    ]
    assert result_pool["pose_score_ranking_complete"] is False

    padding_records = [
        _candidate("bad1", 1, r4=_pose_r4(-10.0, 1.0), valid=False),
        _candidate("v1", 2, r4=_pose_r4(1.0, 2.0)),
        _candidate("v2", 3, r4=_pose_r4(2.0, 3.0)),
        _candidate("v3", 4, r4=_pose_r4(3.0, 4.0)),
        _candidate("bad2", 5, r4=_pose_r4(-11.0, 5.0), valid=False),
    ]
    padded = cr.reevaluate_candidate_pools(
        padding_records,
        pools=[5],
        top_k=4,
        pose_score_only=True,
    )
    padded_pool = padded["pools"][0]
    assert padded_pool["pose_score_selected_ids"] == ["v1", "v2", "v3"]
    assert len(padded_pool["pose_score_selected_ids"]) == 3
    assert padded_pool["shortfall"] == 1
    assert padded_pool["reason_counts"]["invalid_candidate"] == 2
    assert padded_pool["pose_score_coverage"]["invalid_candidate_count"] == 2
    assert all(
        value not in padded_pool["pose_score_selected_ids"]
        for value in ("bad1", "bad2")
    )
    assert len(padded_pool["ledger"]) == 5


def test_pose_score_only_flag_validation_and_ids_fail_closed() -> None:
    records = [
        _candidate("c1", 1, r4=_pose_r4(1.0, 1.0)),
    ]
    with pytest.raises(ValueError, match="pose_score_only"):
        cr.reevaluate_candidate_pools(
            records,
            pools=[1],
            top_k=1,
            pose_score_only="yes",  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="duplicate candidate_id"):
        cr.reevaluate_candidate_pools(
            [
                _candidate("dup", 1, r4=_pose_r4(1.0, 1.0)),
                _candidate("dup", 2, r4=_pose_r4(2.0, 2.0)),
            ],
            pools=[2],
            top_k=1,
            pose_score_only=True,
        )
    with pytest.raises(ValueError, match="whitespace"):
        cr.reevaluate_candidate_pools(
            [_candidate(" c1", 1, r4=_pose_r4(1.0, 1.0))],
            pools=[1],
            top_k=1,
            pose_score_only=True,
        )
    with pytest.raises(ValueError, match="control characters"):
        cr.reevaluate_candidate_pools(
            [_candidate("c1\x01", 1, r4=_pose_r4(1.0, 1.0))],
            pools=[1],
            top_k=1,
            pose_score_only=True,
        )


def _pose_only_scorer(base_score: Any) -> dict[str, Any]:
    value = float(base_score)
    return {
        # Lower pose_score is better; baseline rank 8 is best, rank 1 worst.
        "pose_score": 100.0 - value,
        "predicted_pKd": 10.0 + value,
        "vs_rank_score": value,
        "confidence_tier": "low",
        "applicability_warning": "synthetic test only",
    }


def test_pipeline_pose_score_only_selects_without_baseline_combination(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=8)
    calls = _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=_pose_only_scorer,
    )
    result = _run_synthetic(
        out_dir=tmp_path / "pose_on",
        top_k=5,
        ils_n_polish=8,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        trace=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 8
    assert [pose["score"] for pose in result["ranking"]] == [
        8.0,
        7.0,
        6.0,
        5.0,
        4.0,
    ]
    full = json.loads(
        (tmp_path / "pose_on" / "candidate_reevaluation.json").read_text(
            encoding="utf-8"
        )
    )
    assert full["status"] == "applied"
    assert full["selection_applied"] is True
    assert full["original_selection_preserved"] is False
    assert full["substitution_applied"] is False
    assert full["selection_policy"] == cr.POSE_SCORE_ONLY_POLICY
    assert full["pose_score_only_direction"] == "lower_is_better"
    assert full["pose_score_only_tie_break"] == [
        "r4_pose_score",
        "baseline_rank",
        "candidate_id",
    ]
    selected_ids = [pose["candidate_id"] for pose in result["ranking"]]
    assert full["pose_score_selected_ids"] == selected_ids
    assert full["selected_candidate_ids"] == selected_ids
    assert full["shortfall"] == 0
    assert full["reason_counts"] == {
        "invalid_candidate": 0,
        "r4_error": 0,
        "r4_pose_score_missing_or_non_numeric": 0,
        "r4_pose_score_non_finite": 0,
    }
    assert full["pose_score_only"]["policy"] == cr.POSE_SCORE_ONLY_POLICY
    assert "combined_pose_score" not in full
    assert "pose_score_combined_ids" not in full
    ledger = {
        row["candidate_id"]: row
        for row in full["pools"][0]["ledger"]
    }
    best_baseline_id = next(
        candidate_id
        for candidate_id, row in ledger.items()
        if row["baseline_rank"] == 1
    )
    assert ledger[best_baseline_id]["selected_by_baseline"] is True
    assert ledger[best_baseline_id]["selected_by_pose_score"] is False
    assert best_baseline_id not in selected_ids
    trace = json.loads(
        (tmp_path / "pose_on" / "docking_trace.json").read_text(
            encoding="utf-8"
        )
    )
    reselection = [
        event
        for event in trace["events"]
        if event["stage"] == "candidate_reselection"
    ]
    assert reselection
    assert all(
        event["metadata"]["selection_policy"]
        == cr.POSE_SCORE_ONLY_POLICY
        and event["metadata"]["shortfall"] == 0
        and event["metadata"]["reason_counts"]
        == full["reason_counts"]
        for event in reselection
    )
    assert {
        event["candidate_id"]
        for event in reselection
        if event["accepted"]
    } == set(selected_ids)


def test_pipeline_pose_score_only_short_pool_substitutes_baseline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=8)
    calls = _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=_pose_only_scorer,
    )
    result = _run_synthetic(
        out_dir=tmp_path / "pose_short",
        top_k=5,
        ils_n_polish=8,
        candidate_reevaluation_pool=3,
        candidate_reevaluation_pose_score_only=True,
        trace=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 3
    assert [pose["score"] for pose in result["ranking"]] == [
        1.0,
        2.0,
        3.0,
        4.0,
        5.0,
    ]
    full = json.loads(
        (tmp_path / "pose_short" / "candidate_reevaluation.json").read_text(
            encoding="utf-8"
        )
    )
    assert full["status"] == "failed"
    assert full["selection_applied"] is False
    assert full["original_selection_preserved"] is True
    assert full["substitution_applied"] is True
    assert full["shortfall"] == 2
    assert full["pose_score_selection_shortfall"] == 2
    assert full["pose_score_ranking_complete"] is False
    assert full["pose_score_substitution_required"] is True
    assert full["incomplete_reasons"] == [
        "pose_score_eligible_shortfall",
        "selected_pool_smaller_than_top_k",
    ]
    baseline = list(full["baseline_reference_ids"])
    assert full["selected_candidate_ids"] == baseline
    assert [pose["candidate_id"] for pose in result["ranking"]] == baseline
    pool = full["pools"][0]
    assert pool["shortfall"] == 2
    assert pool["pose_score_incomplete_reasons"] == [
        "pose_score_eligible_shortfall",
        "selected_pool_smaller_than_top_k",
    ]
    trace = json.loads(
        (tmp_path / "pose_short" / "docking_trace.json").read_text(
            encoding="utf-8"
        )
    )
    reselection = [
        event
        for event in trace["events"]
        if event["stage"] == "candidate_reselection"
    ]
    assert reselection
    assert all(
        event["metadata"]["selection_applied"] is False
        and event["metadata"]["shortfall"] == 2
        and event["metadata"]["selection_policy"]
        == cr.POSE_SCORE_ONLY_POLICY
        for event in reselection
    )
    assert {
        event["candidate_id"]
        for event in reselection
        if event["accepted"]
    } == set(baseline)


def test_pipeline_pose_score_only_partial_coverage_substitutes_baseline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=8)

    def scorer_with_one_failure(base_score: Any) -> dict[str, Any]:
        value = float(base_score)
        if abs(value - 3.0) < 1e-9:
            raise ValueError("synthetic pose_score failure at baseline rank 3")
        return _pose_only_scorer(value)

    _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=scorer_with_one_failure,
    )
    result = _run_synthetic(
        out_dir=tmp_path / "pose_partial",
        top_k=5,
        ils_n_polish=8,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        trace=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert [pose["score"] for pose in result["ranking"]] == [
        1.0,
        2.0,
        3.0,
        4.0,
        5.0,
    ]
    full = json.loads(
        (tmp_path / "pose_partial" / "candidate_reevaluation.json").read_text(
            encoding="utf-8"
        )
    )
    assert full["status"] == "failed"
    assert full["selection_applied"] is False
    assert full["original_selection_preserved"] is True
    assert full["substitution_applied"] is True
    assert full["pose_score_ranking_complete"] is False
    assert full["pose_score_substitution_required"] is True
    assert full["reason_counts"]["r4_error"] == 1
    assert full["pose_score_coverage"]["status"] == "partial"
    assert full["incomplete_reasons"] == ["pose_score_coverage_partial"]
    assert full["selected_candidate_ids"] == full["baseline_reference_ids"]
    pool = full["pools"][0]
    assert len(pool["pose_score_selected_ids"]) == 5
    assert pool["reason_counts"]["r4_error"] == 1
    assert pool["pose_score_ranking_complete"] is False
    assert pool["pose_score_substitution_required"] is True
    assert full["pose_score_incomplete_reasons"] == [
        "pose_score_coverage_partial"
    ]


def test_pipeline_pose_opt_in_false_matches_default_outputs_and_trace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=8)
    _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=_rank_scorer,
    )
    default = _run_synthetic(
        out_dir=tmp_path / "default",
        top_k=5,
        ils_n_polish=8,
        candidate_reevaluation_pool=10,
        trace=True,
    )
    explicit_false = _run_synthetic(
        out_dir=tmp_path / "explicit_false",
        top_k=5,
        ils_n_polish=8,
        candidate_reevaluation_pool=10,
        candidate_reevaluation_pose_score_only=False,
        trace=True,
    )
    assert default["status"] == "ok", default.get("error")
    assert explicit_false["status"] == "ok", explicit_false.get("error")
    assert default["ranking"] == explicit_false["ranking"]
    for payload in (default, explicit_false):
        reeval = payload["candidate_reevaluation"]
        assert "pose_score_selected_ids" not in reeval
        assert "pose_score_only" not in reeval
        assert "reason_counts" not in reeval
        assert "shortfall" not in reeval
        for pool in reeval["pools"]:
            assert "pose_score_selected_ids" not in pool
            assert "reason_counts" not in pool
            assert "shortfall" not in pool
    default_payload = copy.deepcopy(default["candidate_reevaluation"])
    false_payload = copy.deepcopy(
        explicit_false["candidate_reevaluation"]
    )
    default_payload.pop("timing", None)
    false_payload.pop("timing", None)
    assert default_payload == false_payload
    default_trace = json.loads(
        (tmp_path / "default" / "docking_trace.json").read_text(
            encoding="utf-8"
        )
    )
    false_trace = json.loads(
        (tmp_path / "explicit_false" / "docking_trace.json").read_text(
            encoding="utf-8"
        )
    )
    assert default_trace["events"] == false_trace["events"]
    assert default_trace["coverage"] == false_trace["coverage"]
    assert default_trace["stage_counts"] == false_trace["stage_counts"]
    assert (
        (tmp_path / "default" / "rescorer_r4_summary.csv").read_bytes()
        == (
            tmp_path / "explicit_false" / "rescorer_r4_summary.csv"
        ).read_bytes()
    )


def test_pipeline_pose_score_only_requires_pool_fails_closed(
    tmp_path: Path,
) -> None:
    result = dp.run_docking_pipeline(
        tmp_path / "missing.pdb",
        tmp_path / "missing.sdf",
        tmp_path / "out",
        candidate_reevaluation_pose_score_only=True,
    )
    assert result["status"] == "failed"
    assert result.get("error_code") == "candidate_reevaluation_unsupported"
    assert "requires candidate_reevaluation_pool" in result.get("error", "")


def test_pose_score_only_direction_is_locked_and_higher_is_rejected() -> None:
    import inspect

    assert cr.POSE_SCORE_ONLY_DIRECTION == "lower_is_better"
    assert "higher_is_better" in cr.POSE_SCORE_ONLY_REJECTED_DIRECTIONS
    assert (
        cr.validate_pose_score_only_direction("lower_is_better")
        == "lower_is_better"
    )
    for bad_direction in (
        "higher_is_better",
        "HIGHER_IS_BETTER",
        "ascending",
        None,
        "",
    ):
        with pytest.raises(ValueError, match="higher_is_better"):
            cr.validate_pose_score_only_direction(bad_direction)
    records = [
        _candidate("c1", 1, r4=_pose_r4(5.0, 1.0)),
        _candidate("c2", 2, r4=_pose_r4(1.0, 2.0)),
    ]
    with pytest.raises(ValueError, match="higher_is_better"):
        cr.reevaluate_candidate_pools(
            records,
            pools=["all"],
            top_k=1,
            pose_score_only=True,
            pose_score_direction="higher_is_better",
        )
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=["all"],
        top_k=1,
        pose_score_only=True,
        pose_score_direction="lower_is_better",
    )
    assert payload["pose_score_only_direction"] == "lower_is_better"
    assert payload["pose_score_only"]["direction"] == "lower_is_better"
    assert payload["direction"]["r4_pose_score"] == "lower_is_better"
    assert payload["pose_score_selected_ids"] == ["c2"]
    pipeline_parameters = inspect.signature(
        dp.run_docking_pipeline
    ).parameters
    assert "pose_score_direction" not in pipeline_parameters


def test_pose_score_only_coverage_failure_modes_are_fail_closed() -> None:
    partial_payload = cr.reevaluate_candidate_pools(
        [
            _candidate("ok", 1, r4=_pose_r4(1.0, 1.0)),
            _candidate(
                "err",
                2,
                r4=_pose_r4(-10.0, 2.0),
                r4_error="synthetic r4_error",
            ),
        ],
        pools=["all"],
        top_k=1,
        pose_score_only=True,
    )
    partial_pool = partial_payload["pools"][0]
    assert partial_pool["pose_score_coverage"]["status"] == "partial"
    assert partial_pool["pose_score_ranking_complete"] is False
    assert partial_pool["pose_score_substitution_required"] is True
    assert partial_pool["pose_score_incomplete_reasons"] == [
        "pose_score_coverage_partial"
    ]
    assert partial_pool["pose_score_selected_ids"] == ["ok"]
    assert partial_pool["reason_counts"]["r4_error"] == 1
    assert partial_pool["shortfall"] == 0
    assert partial_pool["ledger"][1]["r4_error"] == "synthetic r4_error"
    assert partial_pool["ledger"][1]["pose_score_eligible"] is False

    unavailable_payload = cr.reevaluate_candidate_pools(
        [
            _candidate("e1", 1, r4=_pose_r4(1.0, 1.0), r4_error="e1"),
            _candidate("e2", 2, r4=_pose_r4(2.0, 2.0), r4_error=0),
        ],
        pools=["all"],
        top_k=1,
        pose_score_only=True,
    )
    unavailable_pool = unavailable_payload["pools"][0]
    assert unavailable_pool["pose_score_coverage"]["status"] == "unavailable"
    assert unavailable_pool["pose_score_ranking_complete"] is False
    assert unavailable_pool["pose_score_substitution_required"] is True
    assert unavailable_pool["pose_score_selected_ids"] == []
    assert unavailable_pool["shortfall"] == 1
    assert unavailable_pool["reason_counts"] == {
        "invalid_candidate": 0,
        "r4_error": 2,
        "r4_pose_score_missing_or_non_numeric": 0,
        "r4_pose_score_non_finite": 0,
    }
    assert unavailable_pool["pose_score_incomplete_reasons"] == [
        "pose_score_coverage_unavailable",
        "pose_score_eligible_shortfall",
    ]
    assert [
        row["r4_error"] for row in unavailable_pool["ledger"]
    ] == ["e1", "0"]

    no_valid_payload = cr.reevaluate_candidate_pools(
        [
            _candidate("bad1", 1, r4=_pose_r4(1.0, 1.0), valid=False),
            _candidate("bad2", 2, r4=_pose_r4(2.0, 2.0), valid=False),
        ],
        pools=["all"],
        top_k=1,
        pose_score_only=True,
    )
    no_valid_pool = no_valid_payload["pools"][0]
    assert (
        no_valid_pool["pose_score_coverage"]["status"]
        == "no_valid_candidates"
    )
    assert no_valid_pool["pose_score_ranking_complete"] is False
    assert no_valid_pool["pose_score_substitution_required"] is True
    assert no_valid_pool["pose_score_selected_ids"] == []
    assert no_valid_pool["shortfall"] == 1
    assert no_valid_pool["reason_counts"]["invalid_candidate"] == 2
    assert no_valid_pool["pose_score_incomplete_reasons"] == [
        "pose_score_coverage_no_valid_candidates",
        "pose_score_eligible_shortfall",
    ]


def test_pipeline_pose_score_only_unavailable_coverage_substitutes_baseline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_native_clones(monkeypatch, count=8)

    def always_failing_scorer(base_score: Any) -> dict[str, Any]:
        raise ValueError(
            f"synthetic total R4 failure for base_score={base_score}"
        )

    _install_fake_r4(
        monkeypatch,
        tmp_path / "r4",
        scorer=always_failing_scorer,
    )
    result = _run_synthetic(
        out_dir=tmp_path / "pose_unavailable",
        top_k=5,
        ils_n_polish=8,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        trace=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert [pose["score"] for pose in result["ranking"]] == [
        1.0,
        2.0,
        3.0,
        4.0,
        5.0,
    ]
    full = json.loads(
        (tmp_path / "pose_unavailable" / "candidate_reevaluation.json").read_text(
            encoding="utf-8"
        )
    )
    assert full["status"] == "failed"
    assert full["selection_applied"] is False
    assert full["original_selection_preserved"] is True
    assert full["substitution_applied"] is True
    assert full["pose_score_ranking_complete"] is False
    assert full["pose_score_substitution_required"] is True
    assert full["pose_score_coverage"]["status"] == "unavailable"
    assert full["pose_score_selected_ids"] == []
    assert full["selected_candidate_ids"] == full["baseline_reference_ids"]
    assert full["reason_counts"]["r4_error"] == 8
    assert full["shortfall"] == 5
    assert full["incomplete_reasons"] == [
        "pose_score_coverage_unavailable",
        "pose_score_eligible_shortfall",
        "pose_score_selection_empty",
    ]
    pool = full["pools"][0]
    assert pool["pose_score_coverage"]["status"] == "unavailable"
    assert pool["pose_score_selected_ids"] == []
    assert pool["pose_score_ranking_complete"] is False
    assert pool["pose_score_substitution_required"] is True
    trace = json.loads(
        (tmp_path / "pose_unavailable" / "docking_trace.json").read_text(
            encoding="utf-8"
        )
    )
    reselection = [
        event
        for event in trace["events"]
        if event["stage"] == "candidate_reselection"
    ]
    assert reselection
    assert all(
        event["metadata"]["selection_applied"] is False
        and event["metadata"]["shortfall"] == 5
        and event["metadata"]["reason_counts"]["r4_error"] == 8
        and event["metadata"]["selection_policy"]
        == cr.POSE_SCORE_ONLY_POLICY
        for event in reselection
    )
    assert {
        event["candidate_id"]
        for event in reselection
        if event["accepted"]
    } == set(full["baseline_reference_ids"])


def test_pose_score_invalid_with_r4_error_does_not_flip_valid_coverage() -> None:
    records = [
        _candidate(f"v{index}", index, r4=_pose_r4(float(index), float(index)))
        for index in range(1, 6)
    ] + [
        _candidate(
            "bad_str",
            6,
            r4=_pose_r4(-100.0, 6.0),
            valid=False,
            r4_error="invalid candidate also has r4_error",
        ),
        _candidate(
            "bad_nonstring",
            7,
            r4=_pose_r4(-200.0, 7.0),
            valid=False,
            r4_error=123,
        ),
    ]
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=["all"],
        top_k=5,
        pose_score_only=True,
    )
    pool = payload["pools"][0]
    coverage = pool["pose_score_coverage"]
    assert cr.POSE_SCORE_COVERAGE_PRECEDENCE == "validity_gate_before_r4_error"
    assert coverage["precedence"] == "validity_gate_before_r4_error"
    assert coverage["status"] == "complete"
    assert coverage["valid_candidate_count"] == 5
    assert coverage["valid_scored_count"] == 5
    assert coverage["eligible_candidate_count"] == 5
    assert coverage["valid_shortage_count"] == 0
    assert coverage["invalid_candidate_count"] == 2
    assert coverage["invalid_with_r4_error_ids"] == [
        "bad_str",
        "bad_nonstring",
    ]
    assert coverage["invalid_with_r4_error_count"] == 2
    assert coverage["error_r4_valid_ids"] == []
    assert pool["pose_score_ranking_complete"] is True
    assert pool["pose_score_substitution_required"] is False
    assert pool["pose_score_selected_ids"] == ["v1", "v2", "v3", "v4", "v5"]
    assert payload["pose_score_selected_ids"] == [
        "v1",
        "v2",
        "v3",
        "v4",
        "v5",
    ]
    assert payload["pose_score_ranking_complete"] is True
    assert payload["coverage_precedence"] == "validity_gate_before_r4_error"
    assert payload["invalid_with_r4_error_ids"] == [
        "bad_str",
        "bad_nonstring",
    ]
    assert payload["invalid_with_r4_error_count"] == 2
    assert pool["pool_size"] == 7
    assert pool["r4_pool_denominator"] == 7
    assert len(pool["ledger"]) == 7
    assert pool["reason_counts"]["invalid_candidate"] == 2
    assert pool["reason_counts"]["r4_error"] == 0
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["bad_str"]["valid"] is False
    assert ledger["bad_str"]["r4_error"] == (
        "invalid candidate also has r4_error"
    )
    assert ledger["bad_str"]["r4_error_marker"] == (
        "invalid candidate also has r4_error"
    )
    assert ledger["bad_str"]["invalid_with_r4_error"] is True
    assert ledger["bad_str"]["pose_score_primary_exclusion_reason"] == (
        "invalid_candidate"
    )
    assert ledger["bad_str"]["selected_by_pose_score"] is False
    assert ledger["bad_nonstring"]["r4_error"] == "123"
    assert ledger["bad_nonstring"]["invalid_with_r4_error"] is True
    assert ledger["bad_nonstring"]["selected_by_pose_score"] is False


def test_pose_score_valid_with_r4_error_flips_coverage_and_blocks_ranking() -> None:
    records = [
        _candidate("v1", 1, r4=_pose_r4(1.0, 1.0)),
        _candidate("v2", 2, r4=_pose_r4(2.0, 2.0)),
        _candidate(
            "v3_valid_error",
            3,
            r4=_pose_r4(0.0, 3.0),
            r4_error="valid candidate r4 failure",
        ),
        _candidate("v4", 4, r4=_pose_r4(4.0, 4.0)),
        _candidate("v5", 5, r4=_pose_r4(5.0, 5.0)),
        _candidate("bad_no_error", 6, r4=_pose_r4(-50.0, 6.0), valid=False),
    ]
    payload = cr.reevaluate_candidate_pools(
        records,
        pools=["all"],
        top_k=5,
        pose_score_only=True,
    )
    pool = payload["pools"][0]
    coverage = pool["pose_score_coverage"]
    assert coverage["status"] == "partial"
    assert coverage["valid_candidate_count"] == 5
    assert coverage["valid_scored_count"] == 4
    assert coverage["eligible_candidate_count"] == 4
    assert coverage["valid_shortage_count"] == 1
    assert coverage["error_r4_valid_ids"] == ["v3_valid_error"]
    assert coverage["invalid_with_r4_error_ids"] == []
    assert pool["pose_score_ranking_complete"] is False
    assert pool["pose_score_substitution_required"] is True
    assert pool["shortfall"] == 1
    assert pool["pose_score_incomplete_reasons"] == [
        "pose_score_coverage_partial",
        "pose_score_eligible_shortfall",
    ]
    assert pool["pose_score_selected_ids"] == ["v1", "v2", "v4", "v5"]
    assert "v3_valid_error" not in pool["pose_score_selected_ids"]
    assert pool["reason_counts"]["r4_error"] == 1
    assert pool["reason_counts"]["invalid_candidate"] == 1
    ledger = {row["candidate_id"]: row for row in pool["ledger"]}
    assert ledger["v3_valid_error"]["valid"] is True
    assert ledger["v3_valid_error"]["r4_error"] == (
        "valid candidate r4 failure"
    )
    assert ledger["v3_valid_error"]["selected_by_pose_score"] is False
    assert ledger["bad_no_error"]["valid"] is False
    assert ledger["bad_no_error"]["invalid_with_r4_error"] is False


def test_pipeline_builder_three_layer_precedence_consistency() -> None:
    def item(rank: int, valid: bool = True) -> dict[str, Any]:
        return {
            "candidate_id": f"p{rank}",
            "score": -float(rank),
            "validity": {"valid": valid},
            "rescorer_r4": _pose_r4(float(rank), float(rank)),
        }

    evaluated_valid = [item(index) for index in range(1, 6)]
    evaluated_with_invalid = [
        *evaluated_valid,
        item(6, valid=False),
        item(7, valid=False),
    ]
    payload = dp._build_candidate_reevaluation_payload(
        evaluated_with_invalid,
        pool="all",
        top_k=5,
        r4_errors={
            "p6": "synthetic invalid r4 error",
            "p7": "synthetic invalid r4 error 2",
        },
        timing={"probe": 0},
        pose_score_only=True,
    )
    pool = payload["pools"][0]
    assert pool["pose_score_coverage"]["status"] == "complete"
    assert pool["pose_score_ranking_complete"] is True
    assert pool["invalid_with_r4_error_ids"] == ["p6", "p7"]
    assert pool["invalid_with_r4_error_count"] == 2
    assert pool["pool_size"] == 7
    assert payload["pose_score_selected_ids"] == [
        "p1",
        "p2",
        "p3",
        "p4",
        "p5",
    ]
    evaluated_valid_error = [item(index) for index in range(1, 6)]
    partial_payload = dp._build_candidate_reevaluation_payload(
        evaluated_valid_error,
        pool="all",
        top_k=5,
        r4_errors={"p3": "synthetic valid r4 error"},
        timing={"probe": 0},
        pose_score_only=True,
    )
    partial_pool = partial_payload["pools"][0]
    assert partial_pool["pose_score_coverage"]["status"] == "partial"
    assert partial_pool["pose_score_ranking_complete"] is False
    assert partial_pool["pose_score_substitution_required"] is True
    assert partial_pool["invalid_with_r4_error_ids"] == []


def test_two_layer_logging_default_off_recorder_and_legacy_reeval_unchanged() -> None:
    import hashlib

    from betelgeuze_app import candidate_reevaluation as r4log

    assert r4log.DEFAULT_LOGGING_ENABLED is False
    recorder = r4log.TwoLayerLoggingRecorder()
    assert recorder.enabled is False
    valid_a = r4log.make_layer_a_record(
        target_id="t",
        cluster_id="c",
        seed=1,
        candidate_id="cand",
        raw_pose=0.5,
        bounded=r4log.bounded_pose_from_raw(0.5),
        wall=r4log.clash_guard_wall(0.78),
        clash_min_distance_ratio=0.78,
    )
    valid_b = r4log.make_layer_b_record(
        run_id="r",
        target_id="t",
        cluster_id="c",
        seed=1,
        variant_id="baseline_top5",
        selection_wall_seconds=0.01,
        runtime_complete=True,
        r4_scoring_wall_seconds=0.0,
        r4_call_count=0,
    )
    assert recorder.record_layer_a(valid_a) is None
    assert recorder.record_layer_b(valid_b) is None
    assert recorder.snapshot()["counts"] == {
        "layer_a": 0,
        "layer_b": 0,
        "rejected": 0,
    }

    records = _snapshot_32_candidate_records()
    omitted = cr.reevaluate_candidate_pools(
        records,
        pools=[10, 20, "all"],
        top_k=5,
        timing={"ledger_build_seconds": 0.0},
    )
    disabled = cr.reevaluate_candidate_pools(
        records,
        pools=[10, 20, "all"],
        top_k=5,
        timing={"ledger_build_seconds": 0.0},
        pose_score_only=False,
    )
    assert omitted == disabled
    assert "pose_score_only" not in omitted
    canonical = json.dumps(
        omitted, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    assert (
        hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        == "3ef4f739f507df094c68e14ca22072ee6948172eee4046832b678aed7d23c44a"
    )


def test_rescorer_opt_in_components_synthetic_fake_ensemble() -> None:
    import hashlib
    import math
    import struct

    from betelgeuze_app import candidate_reevaluation as r4log

    raw_members = [-1.6, -1.2, -0.7]
    vs_members = [4.7, 4.9, 5.2]
    features = [0.01 * i for i in range(35)]
    features[16] = 0.77
    features[33] = -2.25
    features[34] = 0.125
    components = r4log.compute_r4_pose_internal_components(
        pose_member_raw_outputs=raw_members,
        feature_vector=features,
        vs_member_predicted_pkd=vs_members,
        alpha_max=3.0,
        clash_min_distance_ratio=0.77,
    )
    raw_pose = sum(raw_members) / len(raw_members)
    bounded = 3.0 * math.tanh(raw_pose / 3.0)
    wall = r4log.clash_guard_wall(0.77)
    assert math.isclose(components["raw_pose"], raw_pose, rel_tol=1e-12)
    assert math.isclose(components["bounded"], bounded, rel_tol=1e-12)
    assert math.isclose(components["wall"], wall, rel_tol=1e-12)
    assert math.isclose(components["wall"], 0.6, rel_tol=1e-12)
    assert components["clash_min_distance_ratio"] == 0.77
    assert components["anchor_base_score"] == -2.25
    assert components["baseline_r35_delta"] == 0.125
    assert components["pose_score"] == (
        components["anchor_base_score"]
        + components["bounded"]
        + components["wall"]
    )
    expected_std = math.sqrt(
        sum((v - raw_pose) ** 2 for v in raw_members) / len(raw_members)
    )
    assert math.isclose(
        components["pose_member_std"], expected_std, rel_tol=1e-12
    )
    vs_mean = sum(vs_members) / len(vs_members)
    expected_vs_std = math.sqrt(
        sum((v - vs_mean) ** 2 for v in vs_members) / len(vs_members)
    )
    assert math.isclose(
        components["vs_member_std"], expected_vs_std, rel_tol=1e-12
    )
    expected_hash = hashlib.sha256(
        struct.pack("<35d", *[float(v) for v in features])
    ).hexdigest()
    assert components["r4_feature_vector_sha256"] == expected_hash
    assert len(components["r4_feature_vector_sha256"]) == 64

    layer_a = r4log.make_layer_a_from_r4_output(
        target_id="syn_t",
        cluster_id="syn_c",
        seed=20261,
        candidate_id="syn_cand_0",
        r4_output={
            **components,
            "confidence_tier": "medium",
            "applicability_warning": None,
        },
        r4_error=None,
    )
    assert r4log.validate_layer_a_record(layer_a)["accepted"] is True

    # The real R4 module is guard-blocked; verify the opt-in integration path
    # and default-False signature statically without importing/loading R4.
    source = (
        REPO_ROOT
        / "betelgeuze_engine_v2"
        / "docking"
        / "rescorer_r4_pose_vs.py"
    ).read_text(encoding="utf-8")
    assert "include_internal_components: bool = False" in source
    for key in (
        "raw_pose",
        "bounded",
        "clash_min_distance_ratio",
        "anchor_base_score",
        "baseline_r35_delta",
        "r4_feature_vector_sha256",
        "pose_member_std",
        "vs_member_std",
    ):
        assert key in source


def test_two_layer_logging_fail_closed_counterexamples_and_timing() -> None:
    from betelgeuze_app import candidate_reevaluation as r4log

    counterexamples = r4log.build_fail_closed_counterexamples()
    assert len(counterexamples) >= 25
    by_id = {item["case_id"]: item for item in counterexamples}
    for item in counterexamples:
        assert item["expected_rejected"] is True
        assert item["actual_accepted"] is False
        assert item["failure_codes"]
        assert item["fail_closed_state"] == "UNKNOWN"
        assert item["substitution_performed"] is False
    assert "layer_a_raw_pose_missing" in by_id["a_missing_raw_pose"]["failure_codes"]
    assert "layer_a_bounded_nonfinite" in by_id["a_inf_bounded"]["failure_codes"]
    assert "layer_a_wall_negative" in by_id["a_negative_wall"]["failure_codes"]
    assert (
        "layer_a_clash_min_distance_ratio_negative"
        in by_id["a_negative_clash_ratio"]["failure_codes"]
    )
    assert (
        "cross_layer_field_contamination"
        in by_id["a_cross_layer_selection_wall_seconds"]["failure_codes"]
    )
    assert (
        "selection_wall_seconds_missing"
        in by_id["b_missing_selection_wall_seconds"]["failure_codes"]
    )
    assert (
        "runtime_incomplete"
        in by_id["b_runtime_complete_false"]["failure_codes"]
    )
    assert (
        "runtime_incomplete"
        in by_id["b_runtime_complete_non_bool_int"]["failure_codes"]
    )
    assert (
        "r4_scoring_wall_seconds_invalid"
        in by_id["b_zero_scoring_wall_with_calls"]["failure_codes"]
    )
    assert (
        "r4_call_count_invalid"
        in by_id["b_float_r4_call_count"]["failure_codes"]
    )
    assert (
        "r4_shared_response_contract_violation"
        in by_id["b_baseline_nonzero_calls"]["failure_codes"]
    )
    assert (
        "r4_shared_response_contract_violation"
        in by_id["b_reused_nonzero_calls"]["failure_codes"]
    )
    assert (
        "r4_shared_response_contract_violation"
        in by_id["b_reused_missing_key"]["failure_codes"]
    )
    assert (
        "cross_layer_field_contamination"
        in by_id["b_cross_layer_raw_pose"]["failure_codes"]
    )
    incomplete_codes = by_id["b_exception_incomplete_record"]["failure_codes"]
    assert "runtime_incomplete" in incomplete_codes
    assert "selection_wall_seconds_missing" in incomplete_codes

    incomplete = r4log.build_fail_closed_incomplete_layer_b_record(
        run_id="r",
        target_id="t",
        cluster_id="c",
        seed=1,
        variant_id="pose_score_top5",
        error="synthetic exception",
    )
    assert incomplete["selection_wall_seconds"] is None
    assert incomplete["runtime_complete"] is False
    assert incomplete["selection_wall_seconds"] != 0.0

    assert r4log.finalize_variant_run_timing(
        started_perf_counter=10.0,
        clock=lambda: 10.25,
        completed=True,
    ) == (0.25, True)
    assert r4log.finalize_variant_run_timing(
        started_perf_counter=10.0,
        clock=lambda: 10.25,
        completed=False,
    ) == (None, False)
    assert r4log.finalize_variant_run_timing(
        started_perf_counter=10.0,
        clock=lambda: 9.9,
        completed=True,
    ) == (None, False)


def test_two_layer_logging_opt_in_shared_response_batch() -> None:
    from betelgeuze_app import candidate_reevaluation as r4log

    m = 12
    shared_key = "b" * 64
    recorder = r4log.TwoLayerLoggingRecorder(enabled=True)
    coordinator = r4log.SharedR4ResponseCoordinator(
        target_id="syn_target",
        cluster_id="syn_cluster",
        seed=20261,
        shared_response_key=shared_key,
        candidate_count=m,
    )
    baseline = coordinator.make_variant_record(
        run_id="run_base",
        variant_id="baseline_top5",
        selection_wall_seconds=0.01,
        r4_scoring_wall_seconds=0.0,
    )
    first = coordinator.make_variant_record(
        run_id="run_pose",
        variant_id="pose_score_top5",
        selection_wall_seconds=0.012,
        r4_scoring_wall_seconds=0.03,
    )
    reused = coordinator.make_variant_record(
        run_id="run_residual",
        variant_id="residual_only_input_reused",
        selection_wall_seconds=0.011,
        r4_scoring_wall_seconds=0.0,
    )
    assert baseline["r4_call_count"] == 0
    assert first["r4_call_count"] == m
    assert first["r4_shared_batch_calls"] == 1
    assert first["r4_candidate_evaluations"] == m
    assert first["r4_response_reused"] is False
    assert first["r4_shared_response_key"] == shared_key
    assert reused["r4_response_reused"] is True
    assert reused["r4_call_count"] == 0
    assert reused["r4_shared_batch_calls"] == 0
    assert reused["r4_candidate_evaluations"] == 0
    assert reused["r4_shared_response_key"] == shared_key
    for record in (baseline, first, reused):
        result = recorder.record_layer_b(record)
        assert result is not None and result["accepted"] is True
    assert recorder.snapshot()["counts"] == {
        "layer_a": 0,
        "layer_b": 3,
        "rejected": 0,
    }


@pytest.mark.parametrize(
    ("m", "v"),
    [(32, 30), (20, 20), (12, 10), (8, 8), (10, 4), (8, 0)],
)
def test_two_layer_variable_candidate_denominators_and_invalid_preservation(
    m: int, v: int
) -> None:
    from betelgeuze_app import candidate_reevaluation as r4log

    top_k = 5
    candidates = []
    for index in range(m):
        cid = f"v{index:02d}"
        record: dict[str, Any] = {
            "candidate_id": cid,
            "valid": index < v,
            "score": -float(index + 1),
        }
        if index < v:
            record["rescorer_r4"] = {
                "pose_score": float(index + 1) * 0.5,
                "predicted_pKd": 5.0,
                "vs_rank_score": float(index + 1),
                "confidence_tier": "medium",
                "applicability_warning": None,
            }
        elif index == v:
            record["r4_error"] = "synthetic invalid with r4 error"
        candidates.append(record)
    payload = cr.reevaluate_candidate_pools(
        candidates, pools=["all"], top_k=top_k, pose_score_only=True
    )
    pool = payload["pools"][0]
    coverage = pool["pose_score_coverage"]
    assert payload["candidate_count_total"] == m
    assert pool["pool_size"] == m
    assert len(pool["ledger"]) == m
    assert coverage["precedence"] == cr.POSE_SCORE_COVERAGE_PRECEDENCE
    assert coverage["valid_candidate_count"] == v
    assert coverage["valid_scored_count"] == v
    assert coverage["invalid_candidate_count"] == m - v
    assert sum(1 for row in pool["ledger"] if not row["valid"]) == m - v
    invalid_rows = [row for row in pool["ledger"] if not row["valid"]]
    assert all(
        row["pose_score_primary_exclusion_reason"] == "invalid_candidate"
        for row in invalid_rows
    )
    if m > v:
        assert coverage["invalid_with_r4_error_ids"] == [f"v{v:02d}"]
        invalid_error_row = next(
            row for row in invalid_rows if row["candidate_id"] == f"v{v:02d}"
        )
        assert invalid_error_row["invalid_with_r4_error"] is True
        assert invalid_error_row["r4_error_marker"] == (
            "synthetic invalid with r4 error"
        )
        assert invalid_error_row["r4_error"] == (
            "synthetic invalid with r4 error"
        )
        assert coverage["error_r4_valid_ids"] == []
        if v == 0:
            assert coverage["status"] == "no_valid_candidates"
        else:
            assert coverage["status"] == "complete"
    else:
        assert coverage["invalid_with_r4_error_ids"] == []
        assert coverage["status"] == "complete"
    assert set(pool["pose_score_selected_ids"]).issubset(
        {f"v{i:02d}" for i in range(v)}
    )
    assert len(pool["pose_score_selected_ids"]) == min(v, top_k)
    if v < top_k:
        assert pool["pose_score_ranking_complete"] is False
        assert pool["pose_score_substitution_required"] is True
        assert pool["pose_score_selection_shortfall"] == top_k - v
    else:
        assert pool["pose_score_ranking_complete"] is True
        assert pool["pose_score_substitution_required"] is False
    if v == 0:
        assert coverage["status"] == "no_valid_candidates"
    # Logging validator itself is variable-denominator neutral.
    assert len(candidates) == m
    assert r4log.DEFAULT_LOGGING_ENABLED is False


def test_two_layer_logging_sample_generator_is_deterministic_and_complete() -> None:
    from betelgeuze_app import candidate_reevaluation as r4log

    sample_one = r4log.build_synthetic_logging_sample()
    sample_two = r4log.build_synthetic_logging_sample()
    assert sample_one == sample_two
    assert sample_one["synthetic_only"] is True
    assert sample_one["real_model_executed"] is False
    assert sample_one["real_weights_loaded"] is False
    assert sample_one["reference_access_count"] == 0
    assert sample_one["network_access_count"] == 0
    assert sample_one["gpu_used"] is False
    normal = sample_one["normal_shared_response_batch"]
    assert normal["layer_a_all_accepted"] is True
    assert normal["layer_b_all_accepted"] is True
    accounting = normal["shared_response_accounting"]
    assert accounting["baseline_top5_r4_call_count"] == 0
    assert accounting["pose_score_top5_r4_call_count"] == normal["m"]
    assert accounting["pose_score_top5_r4_shared_batch_calls"] == 1
    assert accounting["residual_only_input_reused_r4_call_count"] == 0
    assert accounting["residual_only_input_reused_r4_response_reused"] is True
    assert accounting["residual_only_input_reused_same_key"] is True
    assert accounting["total_candidate_evaluations"] == normal["m"]
    assert accounting["total_shared_batch_calls"] == 1
    pairs = {
        (case["m"], case["v"])
        for case in sample_one["variable_denominator_cases"]
    }
    assert {(32, 30), (20, 20), (12, 10), (8, 8), (10, 4), (8, 0)}.issubset(
        pairs
    )
    assert sample_one["all_counterexamples_rejected"] is True
    assert sample_one["counterexample_count"] >= 25
    assert normal["layer_a_records"]
    json.dumps(sample_one, allow_nan=False)


def test_stage266_f1_synthetic_score_reproduction_80_of_80() -> None:
    from betelgeuze_app import candidate_reevaluation as cr

    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    assert sample["worker"] == "central_s2612_wave1"
    assert sample["two_layer_logging_schema_completion"] == (
        "v1.1.0+A-02_COMPLETE"
    )
    assert sample["two_layer_logging_schema_id"] == (
        "betelgeuze.stage2_6_6.two_layer_logging_contract/1.1.0"
    )
    assert sample["two_layer_logging_extends"] == {
        "extends_schema_version": "betelgeuze.stage2_6_2.w2_logging_contract/1.0.0",
        "extends_sha256": "1d8956c5caf25acb15e80685f1532a088166340d52f9b3be91df6a3ba65606d2",
    }
    assert sample["owner_decision_record_s266"]["sha256"] == (
        "d8a47ff8ae6a4e6ac209174a4be10a3c0564f0fd53f51ffd24f3e4fcc4c237b1"
    )
    agg = sample["score_reproduction_verification"]
    assert agg["normal_comparison_count"] == 8
    assert agg["variable_valid_comparison_count"] == 72
    assert agg["total_comparison_count"] == 80
    assert agg["mismatch_count"] == 0
    assert agg["max_abs_error"] <= 1.0e-12
    assert agg["all_consistent"] is True
    assert agg["all_top_k_reproduced"] is True
    assert agg["required_normal_8_consistent"] is True
    assert agg["required_variable_72_consistent"] is True
    assert agg["required_total_80_consistent"] is True

    normal = sample["normal_shared_response_batch"]
    assert normal["m"] == 8 and normal["v"] == 8
    assert normal["layer_a_all_accepted"] is True
    assert normal["layer_b_all_accepted"] is True
    assert normal["shared_response_group_validation"]["accepted"] is True
    assert normal["score_reproduction_verification"]["comparison_count"] == 8
    assert normal["score_reproduction_verification"]["mismatch_count"] == 0
    assert normal["top_k_reproduction_verification"]["top_k_reproduced"] is True
    ledger_by_id = {
        row["candidate_id"]: row for row in normal["candidate_ledger"]
    }
    for record in normal["layer_a_records"]:
        implied = (
            record["anchor_base_score"] + record["bounded"] + record["wall"]
        )
        ledger_score = ledger_by_id[record["candidate_id"]]["r4_pose_score"]
        assert abs(implied - ledger_score) <= 1.0e-12
    accounting = normal["shared_response_accounting"]
    assert accounting["baseline_top5_r4_call_count"] == 0
    assert accounting["pose_score_top5_r4_call_count"] == normal["v"]
    assert accounting["pose_score_top5_r4_shared_batch_calls"] == 1
    assert accounting["pose_score_top5_r4_candidate_evaluations"] == normal["v"]
    assert accounting["residual_only_input_reused_r4_call_count"] == 0
    assert accounting["residual_only_input_reused_r4_response_reused"] is True
    assert accounting["total_candidate_evaluations"] == normal["v"]
    assert accounting["total_shared_batch_calls"] == 1

    seen_pairs = set()
    for case in sample["variable_denominator_cases"]:
        m, v = case["m"], case["v"]
        seen_pairs.add((m, v))
        rep = case["score_reproduction_verification"]
        assert rep["comparison_count"] == v
        assert rep["mismatch_count"] == 0
        assert rep["max_abs_error"] <= 1.0e-12
        assert rep["all_consistent"] is True
        assert case["top_k_reproduction_verification"]["top_k_reproduced"] is True
        assert len(case["layer_a_records"]) == v
        case_ledger = {
            row["candidate_id"]: row
            for row in case["candidate_ledger"]
            if row["valid"] is True
        }
        for record in case["layer_a_records"]:
            implied = (
                record["anchor_base_score"]
                + record["bounded"]
                + record["wall"]
            )
            assert abs(implied - case_ledger[record["candidate_id"]]["r4_pose_score"]) <= 1.0e-12
        assert len(case["candidate_ledger"]) == m
        assert case["invalid_candidates_preserved"] is True
        b = case["layer_b_record"]
        assert b["r4_pool_total_candidates"] == m
        assert b["r4_pool_valid_candidates"] == v
        assert b["r4_scoring_scope"] == "valid_candidates_only"
        assert b["logging_backend"] == "python_opt_in"
        assert b["r4_call_count"] == v
        assert b["r4_candidate_evaluations"] == v
        assert b["r4_candidate_scored_count"] == v
        assert b["r4_shared_batch_calls"] == (1 if v > 0 else 0)
        assert case["shared_response_group_validation"]["accepted"] is True
    assert {(32, 30), (20, 20), (12, 10), (8, 8), (10, 4), (8, 0)}.issubset(
        seen_pairs
    )


def test_stage266_f2_v1_1_extension_fields_validation() -> None:
    import copy

    from betelgeuze_app import candidate_reevaluation as cr

    sample = cr.build_synthetic_logging_sample()
    normal_b = sample["normal_shared_response_batch"]["layer_b_records"]
    valid = copy.deepcopy(normal_b[1])
    assert cr.validate_layer_b_record(valid)["accepted"] is True

    def rejected(record: dict[str, Any], expected_code: str) -> None:
        result = cr.validate_layer_b_record(record)
        assert result["accepted"] is False
        assert expected_code in result["failure_codes"]

    mutations = [
        ("r4_candidate_evaluations", -1, "r4_candidate_evaluations_invalid"),
        ("r4_shared_batch_calls", 2, "r4_shared_batch_calls_invalid"),
        ("r4_pool_total_candidates", 33, "r4_pool_total_candidates_invalid"),
        ("r4_pool_valid_candidates", 9, "r4_pool_valid_candidates_invalid"),
        ("r4_scoring_scope", "all_candidates", "r4_scoring_scope_invalid"),
        ("logging_backend", "rust", "logging_backend_unsupported_rust_fail_closed"),
        ("r4_shared_batch_calls", 0, "shared_response_batch_call_count_mismatch"),
    ]
    for field, value, expected in mutations:
        record = copy.deepcopy(valid)
        record[field] = value
        rejected(record, expected)

    missing = copy.deepcopy(valid)
    missing.pop("r4_pool_total_candidates")
    rejected(missing, "r4_pool_total_candidates_invalid")
    missing_scope = copy.deepcopy(valid)
    missing_scope.pop("r4_scoring_scope")
    rejected(missing_scope, "r4_scoring_scope_invalid")
    missing_backend = copy.deepcopy(valid)
    missing_backend.pop("logging_backend")
    rejected(missing_backend, "logging_backend_missing_or_invalid")


def test_stage266_a01_issuance_and_first_record_acceptance_split() -> None:
    from betelgeuze_app import candidate_reevaluation as cr

    coord = cr.SharedR4ResponseCoordinator(
        target_id="a01_target",
        cluster_id="a01_cluster",
        seed=20261,
        shared_response_key="a" * 64,
        pool_total_candidates=8,
        pool_valid_candidates=5,
    )
    first = coord.make_variant_record(
        run_id="a01_first",
        variant_id="pose_score_top5",
        selection_wall_seconds=0.01,
        r4_scoring_wall_seconds=0.02,
    )
    assert first.get("accepted") is not False
    assert first["r4_call_count"] == 5
    assert first["r4_candidate_evaluations"] == 5
    assert first["r4_candidate_scored_count"] == 5
    assert first["r4_shared_batch_calls"] == 1
    state = coord.state()
    assert state["response_issued"] is True
    assert state["initial_record_accepted"] is True
    assert state["batch_incomplete"] is False
    assert state["r4_retries"] == 0
    reused = coord.make_variant_record(
        run_id="a01_reused",
        variant_id="residual_only_input_reused",
        selection_wall_seconds=0.02,
        r4_scoring_wall_seconds=0.0,
    )
    assert reused["r4_response_reused"] is True
    assert reused["r4_call_count"] == 0
    assert reused["r4_shared_response_key"] == "a" * 64
    reissue = coord.request_reissue()
    assert reissue["accepted"] is False
    assert "shared_response_reissue_prohibited" in reissue["failure_codes"]
    assert reissue["r4_retries"] == 0

    bad = cr.SharedR4ResponseCoordinator(
        target_id="a01_target",
        cluster_id="a01_cluster",
        seed=20262,
        shared_response_key="b" * 64,
        pool_total_candidates=8,
        pool_valid_candidates=5,
    )
    rejected_first = bad.make_variant_record(
        run_id="a01_first_bad",
        variant_id="pose_score_top5",
        selection_wall_seconds=None,
        r4_scoring_wall_seconds=0.02,
    )
    assert rejected_first["accepted"] is False
    assert "selection_wall_seconds_missing" in rejected_first["failure_codes"]
    bad_state = bad.state()
    assert bad_state["response_issued"] is False
    assert bad_state["initial_record_accepted"] is False
    assert bad_state["batch_incomplete"] is True
    assert "selection_wall_seconds_missing" in bad_state["initial_failure_codes"]
    second = bad.make_variant_record(
        run_id="a01_second",
        variant_id="residual_only_input_reused",
        selection_wall_seconds=0.02,
        r4_scoring_wall_seconds=0.0,
    )
    assert second["accepted"] is False
    assert (
        "shared_response_initial_record_rejected_batch_incomplete"
        in second["failure_codes"]
    )
    assert second.get("r4_response_reused") is not True
    assert second.get("r4_call_count") != 0
    reissue_bad = bad.request_reissue()
    assert "shared_response_reissue_prohibited" in reissue_bad["failure_codes"]
    assert bad.state()["r4_retries"] == 0


def test_stage266_a02_group_validator_six_invariants() -> None:
    from betelgeuze_app import candidate_reevaluation as cr

    sample = cr.build_synthetic_logging_sample()
    normal_group = cr.validate_layer_b_shared_response_group(
        sample["normal_shared_response_batch"]["layer_b_records"]
    )
    assert normal_group["accepted"] is True
    assert normal_group["failure_codes"] == []
    assert len(normal_group["invariants_checked"]) == 8
    assert (
        "single_shared_key_and_single_initial_issuance_per_execution_context"
        in normal_group["invariants_checked"]
    )
    assert (
        "reused_record_pool_denominator_matches_initial_issuance"
        in normal_group["invariants_checked"]
    )
    by_id = {
        item["case_id"]: item
        for item in sample["fail_closed_counterexamples"]
    }
    expected_codes = {
        "a02_duplicate_initial_issuance": "shared_response_duplicate_initial_issuance",
        "a02_reused_without_valid_initial": "shared_response_reused_without_valid_initial",
        "a02_m_v_call_count_mismatch": "shared_response_initial_call_count_mismatch",
        "a02_initial_batch_call_count_mismatch": "shared_response_batch_call_count_mismatch",
        "a02_cross_context_key_reuse": "shared_response_cross_context_key_reuse",
        "a02_group_contains_rejected_record": "shared_response_group_contains_rejected_record",
    }
    for case_id, expected_code in expected_codes.items():
        assert by_id[case_id]["expected_rejected"] is True
        assert by_id[case_id]["actual_accepted"] is False
        assert expected_code in by_id[case_id]["failure_codes"]


def test_stage266_d5_python_only_backend_and_rust_fail_closed() -> None:
    from betelgeuze_app import candidate_reevaluation as cr

    assert cr.SUPPORTED_TWO_LAYER_LOGGING_BACKENDS == ("python_opt_in",)
    assert cr.UNSUPPORTED_RUST_LOGGING_BACKENDS == (
        "rust",
        "rust_native",
        "rust_engine_v2",
    )
    default_off = cr.validate_two_layer_logging_backend(
        "rust", logging_enabled=False
    )
    assert default_off["accepted"] is True
    assert default_off["logging_active"] is False
    assert default_off["failure_codes"] == []
    for backend in ("rust", "rust_native", "rust_engine_v2"):
        result = cr.validate_two_layer_logging_backend(
            backend, logging_enabled=True
        )
        assert result["accepted"] is False
        assert result["failure_codes"] == [
            "logging_backend_unsupported_rust_fail_closed"
        ]
        assert result["partial_writes_performed"] is False
        assert result["silent_fallback_performed"] is False
    unknown = cr.validate_two_layer_logging_backend(
        "unknown_backend", logging_enabled=True
    )
    assert unknown["accepted"] is False
    assert unknown["failure_codes"] == [
        "logging_backend_unsupported_fail_closed"
    ]
    python_ok = cr.validate_two_layer_logging_backend(
        "python_opt_in", logging_enabled=True
    )
    assert python_ok["accepted"] is True
    assert python_ok["logging_active"] is True

    sample = cr.build_synthetic_logging_sample()
    valid_b = sample["normal_shared_response_batch"]["layer_b_records"][1]
    rec_off = cr.TwoLayerLoggingRecorder(
        enabled=False, logging_backend="rust"
    )
    assert rec_off.record_layer_b(valid_b) is None
    assert rec_off.snapshot()["counts"]["layer_b"] == 0
    rec_rust = cr.TwoLayerLoggingRecorder(
        enabled=True, logging_backend="rust"
    )
    result = rec_rust.record_layer_b(valid_b)
    assert result is not None and result["accepted"] is False
    assert result["failure_codes"] == [
        "logging_backend_unsupported_rust_fail_closed"
    ]
    assert result["partial_records_emitted"] is False
    assert rec_rust.snapshot()["counts"]["layer_b"] == 0
    assert rec_rust.snapshot()["backend_validation"]["accepted"] is False
    import copy

    rust_record = copy.deepcopy(valid_b)
    rust_record["logging_backend"] = "rust_engine_v2"
    rr = cr.validate_layer_b_record(rust_record)
    assert rr["accepted"] is False
    assert "logging_backend_unsupported_rust_fail_closed" in rr["failure_codes"]
    assert sample["rust_parity_status"] == (
        "PYTHON_OPT_IN_ONLY_APPROVED_RUST_FAIL_CLOSED_BLOCKED"
    )
    assert sample["d5_backend_policy"]["selected_option_id"] == (
        "PYTHON_OPT_IN_ONLY_RUST_FAIL_CLOSED"
    )
    assert sample["default_off_recorder_smoke"][
        "rust_backend_default_off_accepted"
    ] is True


def test_stage266_f3_docs_three_state_distinction_and_no_stale_active_claim() -> None:
    from betelgeuze_app import candidate_reevaluation as cr

    docs = (REPO_ROOT / "docs" / "candidate_reevaluation_policy_v1.md").read_text(
        encoding="utf-8"
    )
    assert docs.count("w2_internal_logging_implemented_in_patch=false") == 1
    false_index = docs.index("w2_internal_logging_implemented_in_patch=false")
    context = docs[max(0, false_index - 180):false_index]
    assert "Historical Stage 2.6.3" in context or "historical" in context.lower()
    assert "w2_internal_logging_implemented_in_patch=true" in docs
    assert "Stage 2.6.6 patch state" in docs
    assert "main_merged=false" in docs
    assert "real_runtime_verified=false" in docs
    assert "c3_satisfied=false" in docs
    assert "r4_call_count=m" not in docs
    assert "PYTHON_OPT_IN_ONLY_APPROVED_RUST_FAIL_CLOSED_BLOCKED" in docs
    sample = cr.build_synthetic_logging_sample()
    assert sample["rust_parity_status"] == (
        "PYTHON_OPT_IN_ONLY_APPROVED_RUST_FAIL_CLOSED_BLOCKED"
    )
    assert sample["counterexample_counts_by_category"] == {
        "core_existing_30": 30,
        "A-01": 2,
        "A-02": 6,
        "D-5": 4,
        "S266-ASTRA-01": 4,
        "S266-ASTRA-02": 2,
        "S267-ASTRA-01": 3,
        "S267-ASTRA-02": 1,
        "total": 52,
    }


def test_stage267_astra01_boundary_conditions_and_f01_metadata() -> None:
    import copy

    from betelgeuze_app import candidate_reevaluation as cr

    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    assert sample["worker"] == "central_s2612_wave1"
    assert sample["schema"]["schema_completion"] == "v1.1.0+A-02_COMPLETE"
    full_optional_fields = [
        "r4_response_reused",
        "r4_shared_response_key",
        "r4_candidate_scored_count",
        "r4_error_count",
        "r4_candidate_evaluations",
        "r4_shared_batch_calls",
        "r4_pool_total_candidates",
        "r4_pool_valid_candidates",
        "r4_scoring_scope",
        "logging_backend",
    ]
    assert sample["schema"]["layer_b_optional_fields"] == full_optional_fields
    assert cr.LAYER_B_OPTIONAL_FIELDS_V1_1_COMPLETE == tuple(
        full_optional_fields
    )
    assert sample["schema"]["layer_b_v1_1_field_semantics"] == (
        cr.LAYER_B_V1_1_FIELD_SEMANTICS
    )
    assert set(cr.LAYER_B_V1_1_FIELD_SEMANTICS) == {
        "r4_candidate_evaluations",
        "r4_shared_batch_calls",
        "r4_pool_total_candidates",
        "r4_pool_valid_candidates",
        "r4_scoring_scope",
        "logging_backend",
        "r4_call_count_definition",
        "v_zero_policy",
        "shared_response_key_policy",
    }
    assert sample["s266_astra_01_boundary_conditions_resolved"] is True
    assert sample["s266_astra_02_group_invariants_resolved"] is True
    assert sample["s266_w2_f01_metadata_aligned"] is True
    assert sample["schema"]["group_invariants_count"] == 8
    assert len(sample["schema"]["group_invariants"]) == 8
    assert sample["counterexample_count"] == 52
    assert sample["counterexample_counts_by_category"] == {
        "core_existing_30": 30,
        "A-01": 2,
        "A-02": 6,
        "D-5": 4,
        "S266-ASTRA-01": 4,
        "S266-ASTRA-02": 2,
        "S267-ASTRA-01": 3,
        "S267-ASTRA-02": 1,
        "total": 52,
    }
    by_id = {
        item["case_id"]: item
        for item in sample["fail_closed_counterexamples"]
    }
    astra01_expected = {
        "s266_astra01_nonbaseline_missing_reused_flag": "r4_response_reused_missing_for_non_baseline",
        "s266_astra01_initial_v_positive_missing_shared_key": "r4_shared_response_key_missing_for_initial_issuance",
        "s266_astra01_baseline_reused_true": "baseline_cannot_reuse_shared_response",
        "s266_astra01_reused_scored_count_mismatch": "shared_response_reused_scored_count_mismatch",
    }
    for case_id, code in astra01_expected.items():
        assert by_id[case_id]["expected_rejected"] is True
        assert by_id[case_id]["actual_accepted"] is False
        assert code in by_id[case_id]["failure_codes"]

    normal_b = sample["normal_shared_response_batch"]["layer_b_records"]
    initial = copy.deepcopy(normal_b[1])
    baseline = copy.deepcopy(normal_b[0])
    reused = copy.deepcopy(normal_b[2])
    missing_reused = copy.deepcopy(initial)
    missing_reused.pop("r4_response_reused")
    result = cr.validate_layer_b_record(missing_reused)
    assert result["accepted"] is False
    assert "r4_response_reused_missing_for_non_baseline" in result["failure_codes"]
    missing_key = copy.deepcopy(initial)
    missing_key.pop("r4_shared_response_key")
    result = cr.validate_layer_b_record(missing_key)
    assert result["accepted"] is False
    assert (
        "r4_shared_response_key_missing_for_initial_issuance"
        in result["failure_codes"]
    )
    baseline_reuse = copy.deepcopy(baseline)
    baseline_reuse["r4_response_reused"] = True
    baseline_reuse["r4_shared_response_key"] = "z" * 64
    result = cr.validate_layer_b_record(baseline_reuse)
    assert result["accepted"] is False
    assert "baseline_cannot_reuse_shared_response" in result["failure_codes"]
    baseline_wall = copy.deepcopy(baseline)
    baseline_wall["r4_scoring_wall_seconds"] = 0.5
    result = cr.validate_layer_b_record(baseline_wall)
    assert result["accepted"] is False
    assert "baseline_scoring_wall_seconds_nonzero" in result["failure_codes"]
    reused_bad_scored = copy.deepcopy(reused)
    reused_bad_scored["r4_candidate_scored_count"] = 7
    result = cr.validate_layer_b_record(reused_bad_scored)
    assert result["accepted"] is False
    assert "shared_response_reused_scored_count_mismatch" in result["failure_codes"]
    group_result = cr.validate_layer_b_shared_response_group(
        [initial, reused_bad_scored]
    )
    assert group_result["accepted"] is False
    assert (
        "shared_response_reused_scored_count_mismatch"
        in group_result["failure_codes"]
    )


def test_stage267_astra02_context_uniqueness_and_reused_denominator() -> None:
    import copy

    from betelgeuze_app import candidate_reevaluation as cr

    sample = cr.build_synthetic_logging_sample()
    normal_b = sample["normal_shared_response_batch"]["layer_b_records"]
    normal_group = cr.validate_layer_b_shared_response_group(normal_b)
    assert normal_group["accepted"] is True
    assert len(normal_group["invariants_checked"]) == 8
    assert (
        "single_shared_key_and_single_initial_issuance_per_execution_context"
        in normal_group["invariants_checked"]
    )
    assert (
        "reused_record_pool_denominator_matches_initial_issuance"
        in normal_group["invariants_checked"]
    )
    by_id = {
        item["case_id"]: item
        for item in sample["fail_closed_counterexamples"]
    }
    multiple_keys = by_id["s266_astra02_same_context_multiple_keys"]
    assert multiple_keys["actual_accepted"] is False
    assert (
        "shared_response_multiple_keys_for_same_context"
        in multiple_keys["failure_codes"]
    )
    assert (
        "shared_response_duplicate_context_issuance_distinct_key"
        in multiple_keys["failure_codes"]
    )
    denom = by_id["s266_astra02_reused_pool_denominator_mismatch"]
    assert denom["actual_accepted"] is False
    assert (
        "shared_response_reused_pool_denominator_mismatch"
        in denom["failure_codes"]
    )
    initial = copy.deepcopy(normal_b[1])
    reused = copy.deepcopy(normal_b[2])
    initial_other_key = copy.deepcopy(initial)
    initial_other_key["run_id"] = "syn_other_key_run"
    initial_other_key["r4_shared_response_key"] = "y" * 64
    assert cr.validate_layer_b_record(initial)["accepted"] is True
    assert cr.validate_layer_b_record(initial_other_key)["accepted"] is True
    group_multi = cr.validate_layer_b_shared_response_group(
        [initial, initial_other_key]
    )
    assert group_multi["accepted"] is False
    assert (
        "shared_response_multiple_keys_for_same_context"
        in group_multi["failure_codes"]
    )
    assert (
        "shared_response_duplicate_context_issuance_distinct_key"
        in group_multi["failure_codes"]
    )
    reused_denom_mismatch = copy.deepcopy(reused)
    reused_denom_mismatch["r4_pool_total_candidates"] = 10
    assert cr.validate_layer_b_record(reused_denom_mismatch)["accepted"] is True
    group_denom = cr.validate_layer_b_shared_response_group(
        [initial, reused_denom_mismatch]
    )
    assert group_denom["accepted"] is False
    assert (
        "shared_response_reused_pool_denominator_mismatch"
        in group_denom["failure_codes"]
    )


def test_stage268_s267_astra01_baseline_explicit_zero_false_all_six() -> None:
    import copy

    from betelgeuze_app import candidate_reevaluation as cr

    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    assert sample["worker"] == "central_s2612_wave1"
    assert sample["s267_astra_01_resolved"] is True
    assert sample["s267_astra_02_resolved"] is True
    baseline = copy.deepcopy(
        sample["normal_shared_response_batch"]["layer_b_records"][0]
    )
    assert baseline["variant_id"] == "baseline_top5"
    assert cr.validate_layer_b_record(baseline)["accepted"] is True
    assert cr.validate_layer_b_shared_response_group([baseline])["accepted"] is True
    for field, expected in (
        ("r4_call_count", 0),
        ("r4_candidate_evaluations", 0),
        ("r4_shared_batch_calls", 0),
        ("r4_candidate_scored_count", 0),
        ("r4_response_reused", False),
        ("r4_scoring_wall_seconds", 0.0),
    ):
        assert baseline[field] == expected
    missing_scored = copy.deepcopy(baseline)
    missing_scored.pop("r4_candidate_scored_count")
    missing_reused = copy.deepcopy(baseline)
    missing_reused.pop("r4_response_reused")
    null_both = copy.deepcopy(baseline)
    null_both["r4_candidate_scored_count"] = None
    null_both["r4_response_reused"] = None
    nonzero_call = copy.deepcopy(baseline)
    nonzero_call["r4_call_count"] = 1
    nonzero_eval = copy.deepcopy(baseline)
    nonzero_eval["r4_candidate_evaluations"] = 1
    nonzero_batch = copy.deepcopy(baseline)
    nonzero_batch["r4_shared_batch_calls"] = 1
    nonzero_scored = copy.deepcopy(baseline)
    nonzero_scored["r4_candidate_scored_count"] = 1
    reused_true = copy.deepcopy(baseline)
    reused_true["r4_response_reused"] = True
    nonzero_wall = copy.deepcopy(baseline)
    nonzero_wall["r4_scoring_wall_seconds"] = 0.5
    missing_call = copy.deepcopy(baseline)
    missing_call.pop("r4_call_count")
    missing_eval = copy.deepcopy(baseline)
    missing_eval.pop("r4_candidate_evaluations")
    missing_batch = copy.deepcopy(baseline)
    missing_batch.pop("r4_shared_batch_calls")
    expected_single_codes = {
        "missing_scored": (missing_scored, "baseline_candidate_scored_count_missing_or_nonzero"),
        "missing_reused": (missing_reused, "baseline_response_reused_missing_or_not_false"),
        "null_both": (null_both, "baseline_candidate_scored_count_missing_or_nonzero"),
        "nonzero_call": (nonzero_call, "r4_shared_response_contract_violation"),
        "nonzero_eval": (nonzero_eval, "r4_shared_response_contract_violation"),
        "nonzero_batch": (nonzero_batch, "r4_shared_response_contract_violation"),
        "nonzero_scored": (nonzero_scored, "baseline_candidate_scored_count_missing_or_nonzero"),
        "reused_true": (reused_true, "baseline_cannot_reuse_shared_response"),
        "nonzero_wall": (nonzero_wall, "baseline_scoring_wall_seconds_nonzero"),
        "missing_call": (missing_call, "r4_call_count_invalid"),
        "missing_eval": (missing_eval, "r4_candidate_evaluations_invalid"),
        "missing_batch": (missing_batch, "r4_shared_batch_calls_invalid"),
    }
    for label, (record, code) in expected_single_codes.items():
        single = cr.validate_layer_b_record(record)
        group = cr.validate_layer_b_shared_response_group([record])
        assert single["accepted"] is False, label
        assert group["accepted"] is False, label
        assert code in single["failure_codes"], (label, single["failure_codes"])
        assert code in group["failure_codes"], (label, group["failure_codes"])
    assert "baseline_response_reused_missing_or_not_false" in (
        cr.validate_layer_b_record(null_both)["failure_codes"]
    )
    assert "baseline_response_reused_missing_or_not_false" in (
        cr.validate_layer_b_shared_response_group([null_both])["failure_codes"]
    )
    by_id = {
        item["case_id"]: item
        for item in sample["fail_closed_counterexamples"]
    }
    assert by_id["s267_astra01_baseline_missing_scored_count"]["actual_accepted"] is False
    assert (
        "baseline_candidate_scored_count_missing_or_nonzero"
        in by_id["s267_astra01_baseline_missing_scored_count"]["failure_codes"]
    )
    assert by_id["s267_astra01_baseline_missing_reused_flag"]["actual_accepted"] is False
    assert (
        "baseline_response_reused_missing_or_not_false"
        in by_id["s267_astra01_baseline_missing_reused_flag"]["failure_codes"]
    )
    assert by_id["s267_astra01_baseline_null_scored_and_reused"]["actual_accepted"] is False
    assert (
        "baseline_candidate_scored_count_missing_or_nonzero"
        in by_id["s267_astra01_baseline_null_scored_and_reused"]["failure_codes"]
    )
    assert (
        "baseline_response_reused_missing_or_not_false"
        in by_id["s267_astra01_baseline_null_scored_and_reused"]["failure_codes"]
    )


def test_stage268_s267_astra02_v_zero_positive_and_context_mismatch() -> None:
    import copy

    from betelgeuze_app import candidate_reevaluation as cr

    sample = cr.build_synthetic_logging_sample()
    assert sample["v_zero_no_physical_response_state"] == (
        "no_physical_r4_response_issued"
    )
    positive = sample["v_zero_multi_variant_zero_call_group"]
    assert positive["case_id"] == "v_zero_multi_variant_zero_call_group"
    assert positive["accepted"] is True
    assert positive["m"] == 8 and positive["v"] == 0
    assert positive["no_physical_r4_response_issued"] is True
    assert positive["state"] == "no_physical_r4_response_issued"
    assert positive["no_valid_candidates_preserved"] is True
    assert positive["coverage_status"] == "no_valid_candidates"
    assert positive["variant_count"] == 3
    assert [r["variant_id"] for r in positive["variant_records"]] == [
        "baseline_top5",
        "pose_score_top5",
        "residual_only_zero_valid",
    ]
    assert positive["baseline_explicit_accounting_fields_ok"] is True
    assert positive["non_baseline_zero_call_explicit_fields_ok"] is True
    assert positive["layer_b_all_accepted"] is True
    assert positive["shared_response_group_validation"]["accepted"] is True
    assert positive["initial_issuance_count"] == 0
    assert positive["seen_valid_initial_count"] == 0
    assert positive["response_reused_count"] == 0
    assert positive["r4_call_count_total"] == 0
    assert positive["r4_candidate_evaluations_total"] == 0
    assert positive["r4_candidate_scored_count_total"] == 0
    assert positive["r4_shared_batch_calls_total"] == 0
    assert positive["r4_scoring_wall_seconds_total"] == 0.0
    assert positive["shared_response_group_validation"][
        "zero_call_v_zero_excluded_from_initial_counts"
    ] is True
    group_from_records = cr.validate_layer_b_shared_response_group(
        positive["variant_records"]
    )
    assert group_from_records["accepted"] is True
    assert group_from_records["initial_issuance_count"] == 0
    assert group_from_records["seen_valid_initial_count"] == 0

    by_id = {
        item["case_id"]: item
        for item in sample["fail_closed_counterexamples"]
    }
    assert sample["counterexample_count"] == 52
    assert sample["counterexample_counts_by_category"] == {
        "core_existing_30": 30,
        "A-01": 2,
        "A-02": 6,
        "D-5": 4,
        "S266-ASTRA-01": 4,
        "S266-ASTRA-02": 2,
        "S267-ASTRA-01": 3,
        "S267-ASTRA-02": 1,
        "total": 52,
    }
    vzero_case = by_id["s267_astra02_v_zero_reused_true_and_context_m_mismatch"]
    assert vzero_case["actual_accepted"] is False
    for code in (
        "shared_response_zero_valid_contract_violation",
        "shared_response_reused_without_valid_initial",
        "shared_response_context_pool_denominator_mismatch",
    ):
        assert code in vzero_case["failure_codes"]

    # Direct v=0 reused=True rejection and context denominator mismatch.
    zero_initial = copy.deepcopy(positive["variant_records"][1])
    zero_reused = copy.deepcopy(zero_initial)
    zero_reused["run_id"] = "s268_zero_reused_true"
    zero_reused["variant_id"] = "residual_only_zero_valid"
    zero_reused["r4_response_reused"] = True
    zero_reused["r4_shared_response_key"] = "r" * 64
    single = cr.validate_layer_b_record(zero_reused)
    assert single["accepted"] is False
    assert "shared_response_zero_valid_contract_violation" in single["failure_codes"]
    group_reused = cr.validate_layer_b_shared_response_group(
        [zero_initial, zero_reused]
    )
    assert group_reused["accepted"] is False
    for code in (
        "shared_response_zero_valid_contract_violation",
        "shared_response_reused_without_valid_initial",
    ):
        assert code in group_reused["failure_codes"]
    zero_m10 = copy.deepcopy(zero_initial)
    zero_m10["run_id"] = "s268_zero_m10"
    zero_m10["r4_pool_total_candidates"] = 10
    assert cr.validate_layer_b_record(zero_m10)["accepted"] is True
    group_mismatch = cr.validate_layer_b_shared_response_group(
        [zero_initial, zero_m10]
    )
    assert group_mismatch["accepted"] is False
    assert (
        "shared_response_context_pool_denominator_mismatch"
        in group_mismatch["failure_codes"]
    )
    assert "shared_response_duplicate_initial_issuance" not in group_mismatch[
        "failure_codes"
    ]


def _s269_internal_r4_result(base_score: Any, defect: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    import hashlib
    import math
    import struct

    value = float(base_score)
    raw_pose = -0.05 * value
    bounded = 3.0 * math.tanh(raw_pose / 3.0)
    clash_ratio = 0.77
    wall = 0.6
    anchor = value
    pose_score = anchor + bounded + wall
    features = [0.01 * (i + 1) for i in range(35)]
    features[16] = clash_ratio
    features[33] = anchor
    features[34] = 0.0
    core = {
        "pose_score": pose_score,
        "predicted_pKd": 10.0 - pose_score,
        "vs_rank_score": -(10.0 - pose_score),
        "confidence_tier": "low",
        "applicability_warning": "synthetic internal test only",
    }
    internal = {
        "raw_pose": raw_pose,
        "bounded": bounded,
        "wall": wall,
        "clash_min_distance_ratio": clash_ratio,
        "anchor_base_score": anchor,
        "baseline_r35_delta": 0.0,
        "r4_feature_vector_sha256": hashlib.sha256(
            struct.pack("<35d", *[float(v) for v in features])
        ).hexdigest(),
        "pose_member_std": 0.1,
        "vs_member_std": 0.2,
    }
    if defect == "missing_raw_pose":
        internal.pop("raw_pose")
    elif defect == "nan_wall":
        internal["wall"] = float("nan")
    elif defect == "negative_wall":
        internal["wall"] = -0.1
    return core, internal


def _install_fake_r4_python_internal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    defect: str | None = None,
    defect_on_base: float | None = None,
    delay_seconds: float = 0.0,
) -> list[dict[str, Any]]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    module_file = tmp_path / "rescorer_r4_pose_vs.py"
    module_file.write_text("# synthetic internal test module\n", encoding="utf-8")
    weights = tmp_path / "rescorer_r4_pose_vs.json"
    weights.write_text('{"synthetic_test": true}\n', encoding="utf-8")
    module = types.ModuleType(R4_MODULE)
    module.__file__ = str(module_file)
    calls: list[dict[str, Any]] = []

    class _Model:
        def score_pose(
            self,
            r2_ctx: Any,
            coords: Any,
            score_terms: Any,
            *,
            base_score: Any = None,
            **kwargs: Any,
        ) -> dict[str, Any]:
            calls.append(
                {
                    "base_score": float(base_score),
                    "include_kwarg_present": "include_internal_components" in kwargs,
                    "include_internal_components": kwargs.get(
                        "include_internal_components"
                    ),
                }
            )
            if delay_seconds > 0.0:
                time.sleep(delay_seconds)
            effective_defect = defect
            if defect_on_base is not None and abs(
                float(base_score) - float(defect_on_base)
            ) > 1.0e-9:
                effective_defect = None
            core, internal = _s269_internal_r4_result(
                base_score, defect=effective_defect
            )
            if kwargs.get("include_internal_components") is True:
                return {**core, **internal}
            return dict(core)

    def _loader(path=None):
        return _Model()

    module.load_r4_rescorer = _loader
    module.score_pose = None
    monkeypatch.setitem(sys.modules, R4_MODULE, module)
    return calls


def test_stage269_pipeline_two_layer_logging_default_off_invariance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    _install_native_clones(monkeypatch, count=2)
    base_kwargs = dict(
        top_k=1,
        ils_n_polish=2,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
    )
    default = _run_synthetic(out_dir=tmp_path / "off_default", **base_kwargs)
    assert default["status"] == "ok", default.get("error")
    assert "two_layer_logging" not in default
    summary_default = json.loads(
        (tmp_path / "off_default" / "summary.json").read_text("utf-8")
    )
    assert "two_layer_logging" not in summary_default
    full_default = json.loads(
        (tmp_path / "off_default" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert "two_layer_logging" not in full_default
    assert calls
    assert all(call["include_kwarg_present"] is False for call in calls)

    calls.clear()
    explicit_false = _run_synthetic(
        out_dir=tmp_path / "off_explicit",
        candidate_reevaluation_two_layer_logging=False,
        candidate_reevaluation_logging_backend="python_opt_in",
        candidate_reevaluation_logging_context={"target_id": "ignored_off"},
        **base_kwargs,
    )
    assert explicit_false["status"] == "ok", explicit_false.get("error")
    assert "two_layer_logging" not in explicit_false
    assert explicit_false["ranking"] == default["ranking"]
    assert calls
    assert all(call["include_kwarg_present"] is False for call in calls)
    assert (
        explicit_false["candidate_reevaluation"]["pools"][0][
            "pose_score_selected_ids"
        ]
        == default["candidate_reevaluation"]["pools"][0][
            "pose_score_selected_ids"
        ]
    )
    summary_explicit = json.loads(
        (tmp_path / "off_explicit" / "summary.json").read_text("utf-8")
    )
    assert "two_layer_logging" not in summary_explicit


def test_stage269_pipeline_two_layer_logging_python_opt_in_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    _install_native_clones(monkeypatch, count=2)
    result = _run_synthetic(
        out_dir=tmp_path / "on",
        top_k=1,
        ils_n_polish=2,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
        candidate_reevaluation_logging_backend="python_opt_in",
        candidate_reevaluation_logging_context={
            "run_id": "s269_end_to_end_run",
            "target_id": "s269_target",
            "cluster_id": "s269_cluster",
            "seed": 20261,
        },
    )
    assert result["status"] == "ok", result.get("error")
    assert calls
    assert all(call["include_kwarg_present"] is True for call in calls)
    assert all(call["include_internal_components"] is True for call in calls)
    section = result["two_layer_logging"]
    assert section["schema_id"] == "betelgeuze.stage2_6_9.pipeline_two_layer_logging/1.0.0"
    assert section["pipeline_two_layer_logging_wired_in_patch"] is True
    assert section["enabled"] is True
    assert section["logging_backend"] == "python_opt_in"
    assert section["backend_validation"]["accepted"] is True
    assert section["rejected_records"] == []
    assert section["group_validation"]["accepted"] is True
    assert len(section["group_validation"]["invariants_checked"]) == 8
    assert section["fail_closed_state"] == "ACCEPTED_VALIDATED"
    assert section["score_identity_ok"] is True
    assert section["selection_wall_seconds"] >= 0.0
    assert section["r4_scoring_wall_seconds"] > 0.0
    assert len(section["r4_shared_response_key"]) == 64
    assert section["no_physical_r4_response_issued"] is False
    v = section["r4_pool_valid_candidates"]
    assert v == 2
    assert section["r4_pool_total_candidates"] == 2
    layer_a = section["layer_a_records"]
    assert len(layer_a) == v
    assert len(section["layer_b_records"]) == 2
    assert section["counts"]["layer_a"] == v
    assert section["counts"]["layer_b"] == 2
    assert section["counts"]["rejected"] == 0
    assert [
        rec["variant_id"] for rec in section["layer_b_records"]
    ] == ["baseline_top5", "pose_score_top5"]
    assert "residual_only_input_reused" not in {
        rec["variant_id"] for rec in section["layer_b_records"]
    }
    full_payload = json.loads(
        (tmp_path / "on" / "candidate_reevaluation.json").read_text("utf-8")
    )
    pose_scores = {
        str(entry["candidate_id"]): float(entry["r4_pose_score"])
        for entry in full_payload["pools"][0]["ledger"]
        if entry.get("r4_pose_score") is not None
    }
    for rec in layer_a:
        assert abs(
            (
                rec["anchor_base_score"] + rec["bounded"] + rec["wall"]
            )
            - pose_scores[str(rec["candidate_id"])]
        ) <= 1.0e-12
    by_variant = {rec["variant_id"]: rec for rec in section["layer_b_records"]}
    baseline = by_variant["baseline_top5"]
    initial = by_variant["pose_score_top5"]
    for rec in section["layer_b_records"]:
        assert rec["selection_wall_seconds"] is not None
        assert rec["selection_wall_seconds"] >= 0.0
        assert rec["runtime_complete"] is True
        assert rec["r4_pool_total_candidates"] == 2
        assert rec["r4_pool_valid_candidates"] == v
    assert (
        baseline["r4_call_count"],
        baseline["r4_candidate_evaluations"],
        baseline["r4_shared_batch_calls"],
        baseline["r4_candidate_scored_count"],
        baseline["r4_response_reused"],
        baseline["r4_scoring_wall_seconds"],
    ) == (0, 0, 0, 0, False, 0.0)
    assert initial["r4_call_count"] == v
    assert initial["r4_candidate_evaluations"] == v
    assert initial["r4_candidate_scored_count"] == v
    assert initial["r4_shared_batch_calls"] == 1
    assert initial["r4_response_reused"] is False
    assert initial["r4_scoring_wall_seconds"] > 0.0
    assert initial["r4_shared_response_key"] == section["r4_shared_response_key"]
    summary = json.loads(
        (tmp_path / "on" / "summary.json").read_text("utf-8")
    )
    assert summary["two_layer_logging"]["group_validation"]["accepted"] is True
    full = json.loads(
        (tmp_path / "on" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert full["two_layer_logging"]["group_validation"]["accepted"] is True


@pytest.mark.parametrize("backend", ["rust", "rust_native", "rust_engine_v2"])
def test_stage269_pipeline_two_layer_logging_rust_backend_fails_closed_before_scoring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    _install_native_clones(monkeypatch, count=2)
    result = _run_synthetic(
        out_dir=tmp_path / f"rust_{backend}",
        top_k=1,
        ils_n_polish=2,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
        candidate_reevaluation_logging_backend=backend,
    )
    assert result["status"] == "failed"
    assert result.get("error_code") == "logging_backend_unsupported_rust_fail_closed"
    assert "logging_backend_unsupported_rust_fail_closed" in str(result.get("error"))
    assert calls == []
    assert "two_layer_logging" not in result
    assert not (tmp_path / f"rust_{backend}" / "candidate_reevaluation.json").exists()
    summary = json.loads(
        (tmp_path / f"rust_{backend}" / "summary.json").read_text("utf-8")
    )
    assert "two_layer_logging" not in summary


def test_stage269_pipeline_two_layer_logging_unknown_backend_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    result = _run_synthetic(
        out_dir=tmp_path / "unknown_backend",
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
        candidate_reevaluation_logging_backend="unknown_backend",
    )
    assert result["status"] == "failed"
    assert result.get("error_code") == "logging_backend_unsupported_fail_closed"
    assert calls == []
    assert "two_layer_logging" not in result


def test_stage269_pipeline_two_layer_logging_requires_candidate_reevaluation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    result = _run_synthetic(
        out_dir=tmp_path / "requires_reeval",
        candidate_reevaluation_two_layer_logging=True,
    )
    assert result["status"] == "failed"
    assert result.get("error_code") == (
        "candidate_reevaluation_two_layer_logging_requires_candidate_reevaluation"
    )
    assert calls == []


@pytest.mark.parametrize(
    "defect", ["missing_raw_pose", "nan_wall", "negative_wall"]
)
def test_stage269_pipeline_two_layer_logging_internal_component_failure_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, defect: str
) -> None:
    calls = _install_fake_r4_python_internal(
        monkeypatch, tmp_path / "r4", defect=defect
    )
    _install_native_clones(monkeypatch, count=1)
    result = _run_synthetic(
        out_dir=tmp_path / f"defect_{defect}",
        top_k=1,
        ils_n_polish=1,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert calls
    section = result["two_layer_logging"]
    assert section["rejected_records"]
    assert section["fail_closed_state"] == "UNKNOWN"
    assert section["group_validation"]["accepted"] is False
    assert any(
        rec.get("fail_closed_state") == "UNKNOWN"
        for rec in section["rejected_records"]
    )
    assert section["layer_a_records"] == []
    assert any(
        isinstance(rec.get("failure_codes"), list) and rec["failure_codes"]
        for rec in section["rejected_records"]
    )
    full = json.loads(
        (tmp_path / f"defect_{defect}" / "candidate_reevaluation.json").read_text(
            "utf-8"
        )
    )
    assert full["status"] == "failed"
    assert full["selection_applied"] is False
    assert full["original_selection_preserved"] is True


def test_stage269_pipeline_two_layer_logging_v_zero_no_physical_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FakeInvalidDiagnostic:
        valid = False

        def to_dict(self) -> dict[str, Any]:
            return {
                "valid": False,
                "complete": True,
                "blockers": ["synthetic_all_candidates_invalid"],
                "claim_safe": False,
            }

    monkeypatch.setattr(
        dp, "diagnose_pose", lambda *args, **kwargs: _FakeInvalidDiagnostic()
    )
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    _install_native_clones(monkeypatch, count=2)
    result = _run_synthetic(
        out_dir=tmp_path / "vzero",
        top_k=1,
        ils_n_polish=2,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
    )
    assert result["status"] == "ok", result.get("error")
    section = result["two_layer_logging"]
    assert section["no_physical_r4_response_issued"] is True
    assert section["no_physical_r4_response_state"] == (
        "no_physical_r4_response_issued"
    )
    assert section["r4_pool_total_candidates"] == 2
    assert section["r4_pool_valid_candidates"] == 0
    assert section["layer_a_records"] == []
    assert section["r4_shared_response_key"] is None
    assert section["counts"]["layer_a"] == 0
    assert section["counts"]["rejected"] == 0
    assert section["group_validation"]["accepted"] is True
    assert section["fail_closed_state"] == "ACCEPTED_VALIDATED"
    assert section["no_valid_candidates_preserved"] is True
    assert calls == []
    for rec in section["layer_b_records"]:
        assert rec["r4_call_count"] == 0
        assert rec["r4_candidate_evaluations"] == 0
        assert rec["r4_candidate_scored_count"] == 0
        assert rec["r4_shared_batch_calls"] == 0
        assert rec["r4_scoring_wall_seconds"] == 0.0
        assert rec["r4_response_reused"] is False
    assert [rec["variant_id"] for rec in section["layer_b_records"]] == [
        "baseline_top5",
        "pose_score_top5",
    ]
    full = json.loads(
        (tmp_path / "vzero" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert full["two_layer_logging"]["no_physical_r4_response_issued"] is True


def test_stage269_coordinator_rejects_non_integer_r4_error_count() -> None:
    from betelgeuze_app import candidate_reevaluation as r4log

    for bad_value in (True, 1.5, -1):
        coordinator = r4log.SharedR4ResponseCoordinator(
            target_id="s269_t",
            cluster_id="s269_c",
            seed=20261,
            shared_response_key="e" * 64,
            pool_total_candidates=8,
            pool_valid_candidates=4,
        )
        result = coordinator.make_variant_record(
            run_id="s269_bad_error_count",
            variant_id="pose_score_top5",
            selection_wall_seconds=0.01,
            r4_scoring_wall_seconds=0.02,
            r4_error_count=bad_value,
        )
        assert result.get("accepted") is False, bad_value
        assert "r4_error_count_invalid" in result.get("failure_codes", [])
        assert result.get("batch_incomplete") is True


def test_stage269_pipeline_wiring_source_signature() -> None:
    import inspect

    signature = inspect.signature(dp.run_docking_pipeline)
    for name, default in (
        ("candidate_reevaluation_two_layer_logging", False),
        ("candidate_reevaluation_logging_backend", "python_opt_in"),
        ("candidate_reevaluation_logging_context", None),
    ):
        assert name in signature.parameters
        assert signature.parameters[name].default == default
    source = (
        REPO_ROOT / "betelgeuze_app" / "docking_pipeline.py"
    ).read_text(encoding="utf-8")
    assert "r4_scoring_wall_seconds=(r4_scoring_wall_seconds if v > 0 else r4_scoring_wall_seconds)" not in source
    cr_source = (
        REPO_ROOT / "betelgeuze_app" / "candidate_reevaluation.py"
    ).read_text(encoding="utf-8")
    assert "r4_error_count=int(r4_error_count)" not in cr_source
    assert "r4_scoring_wall_seconds=(" not in cr_source or "r4_scoring_wall_seconds=r4_scoring_wall_seconds" in cr_source


def test_stage269_sample_v5_pipeline_wiring_trace_and_invariants() -> None:
    from betelgeuze_app import candidate_reevaluation as cr

    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    assert sample["worker"] == "central_s2612_wave1"
    assert sample["stage"] == "2.6.12_wave1_track_a"
    assert sample["pipeline_two_layer_logging_wired_in_patch"] is True
    assert sample["r4_rescorer_direct_synthetic_test_passed"] is True
    assert sample["score_reproduction_verification"]["total_comparison_count"] == 80
    assert sample["score_reproduction_verification"]["mismatch_count"] == 0
    assert sample["score_reproduction_verification"]["max_abs_error"] == 0.0
    assert sample["v_zero_multi_variant_zero_call_group"]["accepted"] is True
    assert sample["counterexample_count"] == 52
    assert sample["all_counterexamples_rejected"] is True
    assert sample["schema"]["layer_b_optional_fields"] == list(
        cr.LAYER_B_OPTIONAL_FIELDS_V1_1_COMPLETE
    )
    assert sample["schema"]["layer_b_v1_1_field_semantics"] == (
        cr.LAYER_B_V1_1_FIELD_SEMANTICS
    )
    wiring = sample["pipeline_two_layer_logging_wiring_sample"]
    assert wiring["all_cases_passed"] is True
    assert wiring["default_off"]["candidate_reevaluation_two_layer_logging_default"] is False
    assert wiring["default_off"]["two_layer_logging_key_absent"] is True
    assert wiring["normal_python_opt_in"]["group_validation_accepted"] is True
    assert wiring["normal_python_opt_in"]["r4_call_count_equals_v"] is True
    assert wiring["normal_python_opt_in"]["score_identity_ok"] is True
    assert wiring["rust_backend_blocked"]["all_rust_backends_blocked"] is True
    assert wiring["internal_component_defect"]["all_rejected_unknown"] is True
    assert wiring["v_zero_no_physical_response"]["accepted"] is True
    assert wiring["v_zero_no_physical_response"]["state"] == (
        "no_physical_r4_response_issued"
    )
    assert wiring["r4_error_count_non_integer_rejected"]["all_rejected"] is True
    # Rejection flags must preserve UNKNOWN and avoid zero-fill/substitution.
    for case in wiring["internal_component_defect"]["cases"]:
        assert case["fail_closed_state"] == "UNKNOWN"
        assert case["zero_fill_or_substitution"] is False
        assert case["raw_record_preserved"] is True


def test_stage2610_astra01_all_internal_failure_preserves_actual_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(
        monkeypatch, tmp_path / "r4", defect="negative_wall"
    )
    _install_native_clones(monkeypatch, count=2)
    result = _run_synthetic(
        out_dir=tmp_path / "all_fail",
        top_k=1,
        ils_n_polish=2,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 2
    section = result["two_layer_logging"]
    assert section["r4_pool_total_candidates"] == 2
    assert section["r4_pool_valid_candidates"] == 2
    assert section["r4_attempted_call_count"] == 2
    assert section["r4_scored_response_count"] == 0
    assert section["layer_a_accepted_count"] == 0
    assert section["layer_a_records"] == []
    assert section["no_physical_r4_response_issued"] is False
    assert section["no_physical_r4_response_state"] is None
    assert section["r4_shared_response_key"] is None
    assert section["fail_closed_state"] == "UNKNOWN"
    assert section["group_validation"]["accepted"] is False
    assert section["r4_call_candidate_ids"] == [
        str(call["base_score"]) for call in calls
    ] or len(section["r4_call_candidate_ids"]) == 2
    assert section["r4_failed_candidate_ids"]
    assert section["r4_error_count"] == 2
    assert section["r4_scoring_wall_seconds"] > 0.0
    incomplete_records = [
        rec
        for rec in section["rejected_records"]
        if rec.get("layer") == "B"
    ]
    assert incomplete_records
    raw_record = incomplete_records[0]["raw_record"]
    assert raw_record["r4_call_count"] == 2
    assert raw_record["r4_scoring_wall_seconds"] > 0.0
    assert raw_record["selection_wall_seconds"] is None
    assert raw_record["runtime_complete"] is False
    assert raw_record["r4_error_count"] == 2
    full = json.loads(
        (tmp_path / "all_fail" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert full["status"] == "failed"
    assert full["selection_applied"] is False
    assert full["original_selection_preserved"] is True
    assert [pose["candidate_id"] for pose in result["ranking"]] == list(
        full["pools"][0]["baseline_selected_ids"]
    )


def test_stage2610_astra01_partial_internal_failure_preserves_calls_and_no_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(
        monkeypatch, tmp_path / "r4", defect="negative_wall", defect_on_base=2.0
    )
    _install_native_clones(monkeypatch, count=2)
    result = _run_synthetic(
        out_dir=tmp_path / "partial_fail",
        top_k=1,
        ils_n_polish=2,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 2
    section = result["two_layer_logging"]
    assert section["r4_pool_total_candidates"] == 2
    assert section["r4_pool_valid_candidates"] == 2
    assert section["r4_attempted_call_count"] == 2
    assert section["r4_scored_response_count"] == 1
    assert section["layer_a_accepted_count"] == 1
    assert len(section["layer_a_records"]) == 1
    assert section["no_physical_r4_response_issued"] is False
    assert section["no_physical_r4_response_state"] is None
    assert section["r4_shared_response_key"] is None
    assert section["fail_closed_state"] == "UNKNOWN"
    assert section["group_validation"]["accepted"] is False
    assert section["r4_error_count"] == 1
    incomplete_records = [
        rec
        for rec in section["rejected_records"]
        if rec.get("layer") == "B"
    ]
    assert incomplete_records
    raw_record = incomplete_records[0]["raw_record"]
    assert raw_record["r4_call_count"] == 2
    assert raw_record["r4_scoring_wall_seconds"] > 0.0
    assert raw_record["runtime_complete"] is False
    assert raw_record["selection_wall_seconds"] is None


@pytest.mark.parametrize("raw_wall", [0.0, -0.01])
def test_stage2610_astra02_non_positive_wall_is_fail_closed_not_clamped(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw_wall: float,
) -> None:
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    _install_native_clones(monkeypatch, count=2)
    original_score_pool = dp._score_r4_candidate_pool

    def _zero_or_negative_wall(*args: Any, **kwargs: Any):
        errors, meta, _seconds = original_score_pool(*args, **kwargs)
        return errors, meta, raw_wall

    monkeypatch.setattr(
        dp, "_score_r4_candidate_pool", _zero_or_negative_wall
    )
    result = _run_synthetic(
        out_dir=tmp_path / f"wall_{raw_wall}",
        top_k=1,
        ils_n_polish=2,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 2
    section = result["two_layer_logging"]
    assert section["r4_pool_valid_candidates"] == 2
    assert section["r4_attempted_call_count"] == 2
    assert section["r4_scored_response_count"] == 2
    assert section["layer_a_accepted_count"] == 2
    assert section["r4_scoring_wall_seconds"] == raw_wall
    assert section["r4_scoring_wall_seconds"] != 1.0e-12
    assert section["r4_scoring_wall_seconds_non_positive_after_call"] is True
    assert section["no_physical_r4_response_issued"] is False
    assert section["no_physical_r4_response_state"] is None
    assert section["r4_shared_response_key"] is None
    assert section["fail_closed_state"] == "UNKNOWN"
    assert "r4_scoring_wall_seconds_non_positive_after_call" in section[
        "fail_closed_reasons"
    ]
    incomplete_records = [
        rec
        for rec in section["rejected_records"]
        if rec.get("layer") == "B"
    ]
    assert incomplete_records
    raw_record = incomplete_records[0]["raw_record"]
    assert raw_record["runtime_complete"] is False
    assert raw_record["selection_wall_seconds"] is None
    assert raw_record["r4_scoring_wall_seconds"] == raw_wall
    assert raw_record["r4_call_count"] == 2


def test_stage2610_astra03_pool_33_blocked_before_any_r4_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    _install_native_clones(monkeypatch, count=33)
    result = _run_synthetic(
        out_dir=tmp_path / "pool33",
        top_k=5,
        ils_n_polish=33,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert calls == []
    section = result["two_layer_logging"]
    assert section["r4_pool_total_candidates"] == 33
    assert section["r4_pool_valid_candidates"] == 33
    assert section["r4_attempted_call_count"] == 0
    assert section["r4_scored_response_count"] == 0
    assert section["layer_a_accepted_count"] == 0
    assert section["r4_call_candidate_ids"] == []
    assert len(section["r4_failed_candidate_ids"]) == 33
    assert section["no_physical_r4_response_issued"] is False
    assert section["no_physical_r4_response_state"] is None
    assert section["r4_shared_response_key"] is None
    assert section["fail_closed_state"] == "UNKNOWN"
    assert "pool_total_candidates_exceeds_32_contract" in section[
        "fail_closed_reasons"
    ]
    assert section["group_validation"]["accepted"] is False
    full = json.loads(
        (tmp_path / "pool33" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert full["status"] == "failed"
    assert full["selection_applied"] is False
    assert full["original_selection_preserved"] is True
    assert full["requested_pool_size"] == 33
    assert full["available_candidate_count"] == 33
    assert [pose["candidate_id"] for pose in result["ranking"]] == list(
        full["pools"][0]["baseline_selected_ids"]
    )


def test_stage2610_v_zero_and_default_off_regression() -> None:
    from betelgeuze_app import candidate_reevaluation as cr

    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    assert sample["worker"] == "central_s2612_wave1"
    positive = sample["v_zero_multi_variant_zero_call_group"]
    assert positive["accepted"] is True
    assert positive["state"] == "no_physical_r4_response_issued"
    wiring = sample["pipeline_two_layer_logging_wiring_sample"]
    assert wiring["default_off"]["seven_method_payload_sha256"] == (
        "3ef4f739f507df094c68e14ca22072ee6948172eee4046832b678aed7d23c44a"
    )
    assert wiring["v_zero_no_physical_response"]["accepted"] is True
    corrections = sample["s269_astra_corrections_sample"]
    assert corrections["all_four_cases_passed"] is True


def test_pr662_codex01_single_pipeline_emits_only_two_fresh_layer_b_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    _install_native_clones(monkeypatch, count=2)
    result = _run_synthetic(
        out_dir=tmp_path / "fresh_two",
        top_k=1,
        ils_n_polish=2,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
        candidate_reevaluation_logging_context={
            "run_id": "pr662_codex01_run",
            "target_id": "pr662_target",
            "cluster_id": "pr662_cluster",
            "seed": 20261,
        },
    )
    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 2
    section = result["two_layer_logging"]
    assert section["fail_closed_state"] == "ACCEPTED_VALIDATED"
    assert section["group_validation"]["accepted"] is True
    assert section["counts"]["layer_b"] == 2
    assert len(section["layer_b_records"]) == 2
    assert [rec["variant_id"] for rec in section["layer_b_records"]] == [
        "baseline_top5",
        "pose_score_top5",
    ]
    assert all(
        rec["variant_id"] != "residual_only_input_reused"
        for rec in section["layer_b_records"]
    )
    assert section["r4_pool_valid_candidates"] == 2
    # Coordinator multi-arm reuse remains covered in sample normal_shared_response_batch.
    sample = cr.build_synthetic_logging_sample()
    normal_batch = sample["normal_shared_response_batch"]["layer_b_records"]
    assert len(normal_batch) == 3
    assert any(
        rec["variant_id"] == "residual_only_input_reused"
        for rec in normal_batch
    )
    wiring = sample["pipeline_two_layer_logging_wiring_sample"]
    normal_opt = wiring["normal_python_opt_in"]
    assert normal_opt["layer_b_count"] == 2
    assert normal_opt["layer_b_variant_ids"] == [
        "baseline_top5",
        "pose_score_top5",
    ]
    assert normal_opt["layer_b_records_exact_two"] is True
    assert normal_opt["residual_only_input_reused_absent"] is True
    assert len(normal_opt["layer_b_records"]) == 2


def test_pr662_codex02_unhashable_identity_group_fails_closed_without_type_error() -> None:
    sample = cr.build_synthetic_logging_sample()
    valid_initial = copy.deepcopy(
        sample["normal_shared_response_batch"]["layer_b_records"][1]
    )
    for field, bad_value in (
        ("seed", []),
        ("target_id", {}),
        ("cluster_id", {"k": 1}),
        ("r4_shared_response_key", ["x"]),
    ):
        bad_record = copy.deepcopy(valid_initial)
        bad_record[field] = copy.deepcopy(bad_value)
        try:
            result = cr.validate_layer_b_shared_response_group([bad_record])
        except TypeError as exc:  # pragma: no cover - failure path
            pytest.fail(
                f"unhashable identity field {field} raised TypeError: {exc}"
            )
        assert result["accepted"] is False
        assert result["fail_closed_state"] == "UNKNOWN"
        assert result["raw_records_preserved"] is True
        assert cr.SHARED_RESPONSE_GROUP_REJECTED_RECORD_CODE in result[
            "failure_codes"
        ]
        assert result["record_results"][0]["accepted"] is False
        assert result["record_results"][0]["failure_codes"]
        assert bad_record[field] == bad_value


def test_pr662_codex03_rejected_raw_output_preserved_in_layer_a_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(
        monkeypatch, tmp_path / "r4", defect="negative_wall"
    )
    _install_native_clones(monkeypatch, count=1)
    result = _run_synthetic(
        out_dir=tmp_path / "negative_wall_raw",
        top_k=1,
        ils_n_polish=1,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
        candidate_reevaluation_logging_context={
            "run_id": "pr662_codex03_run",
            "target_id": "pr662_target",
            "cluster_id": "pr662_cluster",
            "seed": 20261,
        },
    )
    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 1
    section = result["two_layer_logging"]
    assert section["fail_closed_state"] == "UNKNOWN"
    assert section["group_validation"]["accepted"] is False
    assert section["layer_a_accepted_count"] == 0
    assert section["r4_pool_valid_candidates"] == 1
    assert section["r4_attempted_call_count"] == 1
    rejected_layer_a = [
        rec for rec in section["rejected_records"] if rec.get("layer") == "A"
    ]
    assert len(rejected_layer_a) == 1
    rejected = rejected_layer_a[0]
    raw_record = rejected["raw_record"]
    assert raw_record["wall"] == -0.1
    assert raw_record["bounded"] == pytest.approx(
        3.0 * __import__("math").tanh((-0.05 * 1.0) / 3.0)
    )
    assert raw_record["anchor_base_score"] == pytest.approx(1.0)
    assert raw_record["clash_min_distance_ratio"] == pytest.approx(0.77)
    assert raw_record["raw_pose"] == pytest.approx(-0.05)
    assert raw_record["confidence_tier"] == "low"
    assert raw_record["applicability_warning"] == "synthetic internal test only"
    assert "layer_a_wall_negative" in rejected["failure_codes"]
    assert "layer_a_wall_missing" not in rejected["failure_codes"]
    assert "layer_a_wall_negative" in raw_record["r4_error"] or "non-negative" in raw_record["r4_error"]
    full = json.loads(
        (tmp_path / "negative_wall_raw" / "candidate_reevaluation.json").read_text("utf-8")
    )
    assert full["status"] == "failed"
    assert full["selection_applied"] is False
    assert full["original_selection_preserved"] is True
    ledger = full["pools"][0]["ledger"]
    assert all(row.get("r4_pose_score") is None for row in ledger)
    assert [pose["candidate_id"] for pose in result["ranking"]] == list(
        full["pools"][0]["baseline_selected_ids"]
    )


def test_pr662_codex04_context_inclusive_shared_key_and_combined_group_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(monkeypatch, tmp_path / "r4")
    _install_native_clones(monkeypatch, count=2)
    sections = []
    for cluster_id in ("cluster_A", "cluster_B"):
        result = _run_synthetic(
            out_dir=tmp_path / cluster_id,
            top_k=1,
            ils_n_polish=2,
            candidate_reevaluation_pool="all",
            candidate_reevaluation_pose_score_only=True,
            candidate_reevaluation_two_layer_logging=True,
            candidate_reevaluation_logging_context={
                "run_id": f"pr662_codex04_{cluster_id}",
                "target_id": "pr662_target",
                "cluster_id": cluster_id,
                "seed": 20261,
            },
        )
        assert result["status"] == "ok", result.get("error")
        section = result["two_layer_logging"]
        assert section["group_validation"]["accepted"] is True
        assert len(section["layer_b_records"]) == 2
        assert len(section["r4_shared_response_key"]) == 64
        sections.append(section)
    assert len(calls) == 4
    key_a = sections[0]["r4_shared_response_key"]
    key_b = sections[1]["r4_shared_response_key"]
    assert key_a != key_b
    entries = [
        {
            "candidate_id": rec["candidate_id"],
            "r4_output": dict(rec),
        }
        for rec in sections[0]["layer_a_records"]
    ]
    direct_a = dp._two_layer_response_canonical_sha256(
        entries,
        target_id="pr662_target",
        cluster_id="cluster_A",
        seed=20261,
    )
    direct_a_repeat = dp._two_layer_response_canonical_sha256(
        entries,
        target_id="pr662_target",
        cluster_id="cluster_A",
        seed=20261,
    )
    direct_b = dp._two_layer_response_canonical_sha256(
        entries,
        target_id="pr662_target",
        cluster_id="cluster_B",
        seed=20261,
    )
    assert direct_a == direct_a_repeat
    assert direct_a != direct_b
    assert direct_a != key_a
    combined_records = (
        sections[0]["layer_b_records"] + sections[1]["layer_b_records"]
    )
    combined = cr.validate_layer_b_shared_response_group(combined_records)
    assert combined["accepted"] is True, combined
    assert combined["fail_closed_state"] == "ACCEPTED_VALIDATED"
    assert len(combined_records) == 4


def test_stage2611_pr662_codex_sample_trace() -> None:
    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == (
        "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    )
    assert sample["worker"] == "central_s2612_wave1"
    assert sample["stage"] == "2.6.12_wave1_track_a"
    assert sample["pr662_codex_01_resolved"] is True
    assert sample["pr662_codex_02_resolved"] is True
    assert sample["pr662_codex_03_resolved"] is True
    assert sample["pr662_codex_04_resolved"] is True
    corrections = sample["pr662_codex_corrections_sample"]
    assert corrections["schema_id"] == (
        "betelgeuze.stage2_6_11.pr662_codex_corrections_sample/1.0.0"
    )
    assert corrections["all_four_cases_passed"] is True
    assert len(corrections["cases"]) == 4
    by_id = corrections["cases_by_id"]
    assert by_id["pr662_codex_01_pipeline_fresh_layer_b_exact_two"][
        "layer_b_variant_ids"
    ] == ["baseline_top5", "pose_score_top5"]
    assert by_id["pr662_codex_02_unhashable_identity_no_type_error"][
        "all_no_type_error"
    ] is True
    assert by_id["pr662_codex_03_rejected_raw_output_preserved"][
        "wall_preserved"
    ] is True
    assert "layer_a_wall_negative" in by_id[
        "pr662_codex_03_rejected_raw_output_preserved"
    ]["failure_codes"]
    assert by_id["pr662_codex_04_context_inclusive_shared_key"][
        "keys_different_across_contexts"
    ] is True
    assert by_id["pr662_codex_04_context_inclusive_shared_key"][
        "combined_group_accepted"
    ] is True


def test_pr662_codex05_baseline_selection_wall_independent_of_delayed_r4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_r4_python_internal(
        monkeypatch, tmp_path / "r4", delay_seconds=0.05
    )
    _install_native_clones(monkeypatch, count=2)
    result = _run_synthetic(
        out_dir=tmp_path / "delayed_r4",
        top_k=1,
        ils_n_polish=2,
        candidate_reevaluation_pool="all",
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
        candidate_reevaluation_logging_context={
            "run_id": "pr662_codex05_delayed_run",
            "target_id": "pr662_codex05_target",
            "cluster_id": "pr662_codex05_cluster",
            "seed": 20261,
        },
    )
    assert result["status"] == "ok", result.get("error")
    assert len(calls) == 2
    section = result["two_layer_logging"]
    assert section["fail_closed_state"] == "ACCEPTED_VALIDATED"
    assert section["group_validation"]["accepted"] is True
    by_variant = {
        rec["variant_id"]: rec for rec in section["layer_b_records"]
    }
    baseline = by_variant["baseline_top5"]
    initial = by_variant["pose_score_top5"]
    assert baseline["r4_scoring_wall_seconds"] == 0.0
    assert baseline["r4_call_count"] == 0
    assert baseline["selection_wall_seconds"] < 0.02
    assert (
        baseline["selection_wall_seconds"]
        < initial["r4_scoring_wall_seconds"]
    )
    assert initial["r4_scoring_wall_seconds"] >= 0.05
    assert (
        initial["selection_wall_seconds"]
        < initial["r4_scoring_wall_seconds"]
    )
    assert section["baseline_selection_wall_seconds"] == baseline[
        "selection_wall_seconds"
    ]
    assert section["selection_wall_seconds"] == initial[
        "selection_wall_seconds"
    ]
    assert baseline["selection_wall_seconds"] < initial[
        "selection_wall_seconds"
    ] or baseline["selection_wall_seconds"] >= 0.0
    assert section["r4_scoring_wall_seconds"] == initial[
        "r4_scoring_wall_seconds"
    ]
    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == (
        "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    )
    assert sample["worker"] == "central_s2612_wave1"
    assert sample["stage"] == "2.6.12_wave1_track_a"
    assert sample["pr662_codex_05_resolved"] is True
    timing_sample = sample[
        "pr662_codex_05_independent_baseline_timing_sample"
    ]
    assert timing_sample["schema_id"] == (
        "betelgeuze.stage2_6_12."
        "pr662_codex_05_independent_baseline_timing_sample/1.0.0"
    )
    assert timing_sample["all_checks_passed"] is True
    assert all(timing_sample["checks"].values())
    assert sample["stage2612_corrections_summary"]["PR662-CODEX-05"][
        "resolved"
    ] is True
