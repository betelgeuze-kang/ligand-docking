"""Stage 2.5.10 P0-1: default-OFF candidate re-evaluation contracts."""

from __future__ import annotations

import copy
import json
import os
import sys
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
