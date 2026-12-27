"""Offline checks for the Option A extension and committed audit."""

import hashlib
import json
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).resolve().parents[2] / "benchmarks/docking_search_v2"
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import step11_stage2_option_a as audit  # noqa: E402


def test_option_a_preserves_frozen_year_tables():
    import step11_stage2_protocol_v2_feasibility as w1

    m = audit.engine()
    assert w1.YEAR_RANGE == tuple(range(2021, 2027))
    assert m.YEAR_RANGE == tuple(range(2015, 2027))
    assert m.PERSIST_ROOT != w1.PERSIST_ROOT
    assert m.MAX_MMSEQS_THREADS == w1.MAX_MMSEQS_THREADS == 2
    for y in audit.EXTRA:
        assert y not in w1.YEAR_WINDOWS
        assert m.YEAR_WINDOWS[y]["from"] == f"{y}-01-01T00:00:00Z"
        assert m.YEAR_WINDOWS[y]["to"] == f"{y}-12-31T23:59:59Z"
        with pytest.raises(ValueError):
            m.extract_release_year_strict(
                f"{y + 1}-01-01T00:00:00Z", allowed_years=(y,)
            )


def test_added_entry_can_bridge_two_components():
    m = audit.engine()
    rows = [
        {"pdb_id": "a", "year": 2022, "sequences": ["x"]},
        {"pdb_id": "b", "year": 2023, "sequences": ["y"]},
        {"pdb_id": "c", "year": 2018, "sequences": ["x", "y"]},
        {"pdb_id": "d", "year": 2026, "sequences": ["z"]},
    ]
    result = m.cumulative_window_clusters(
        rows, {}, windows=audit.windows(), rules=("span_b",)
    )
    assert result["2021_2025_calendar"]["per_rule"]["span_b"]["n_clusters"] == 2
    assert result["2018_2025_calendar"]["per_rule"]["span_b"]["n_clusters"] == 1
    assert result["2018_2026_snapshot"]["per_rule"]["span_b"]["n_clusters"] == 2


def test_pair_statistic_excludes_unaudited_entries():
    groups = [{"members": ["a", "b", "c"]}, {"members": ["d", "e"]}]
    result = audit.historical_pairs(groups, set("abde"), set("abc"))
    assert result["unordered_pairs"] == 2
    assert result["pair_weighted_rho"] == 1.0
    assert result["entries"] == 4
    with pytest.raises(ValueError):
        audit.historical_pairs(groups, set("ad"), {"a"})


def test_option_a_report_scope_and_denominators():
    data = json.loads(audit.OUTPUT.read_text())
    assert (
        data["source_sha256"]
        == hashlib.sha256(Path(audit.__file__).read_bytes()).hexdigest()
    )
    assert data["w1_source_sha256"] == hashlib.sha256(audit.W1.read_bytes()).hexdigest()
    assert (
        data["baseline_sha256"]
        == hashlib.sha256(audit.BASELINE.read_bytes()).hexdigest()
    )
    assert data["reference_scope"] == "strict_current_g4_scope"
    assert data["rule"] == "span_b"
    assert not data["stage2_training_authorized"]
    assert data["mmcif_downloads"] == 0
    guard = data["guard"]
    assert guard["G4_STATUS"] == guard["G6_STATUS"] == "BLOCKED"
    assert not any(guard["claim_flags"].values())
    assert guard["locked_v1_absent"] and not guard["vault_sealed"]
    assert set(data["windows"]) == set(audit.windows())
    assert sum(data["sources"][str(y)]["raw"] for y in audit.EXTRA) == 39424
    assert (
        sum(
            data["annual_funnel"][str(y)]["prefilter_passing_entries"]
            for y in audit.EXTRA
        )
        == 7421
    )
    for name, years in audit.windows().items():
        row = data["windows"][name]
        assert row["years"] == list(years)
        assert (2026 in years) == name.endswith("snapshot")
        assert row["entries"] == sum(
            data["annual_funnel"][str(y)]["per_rule"]["span_b"][
                "novel_prefilter_passing_entries"
            ]
            for y in years
        )
        hist = row["size_histogram"]
        assert row["entries"] == sum(int(k) * v for k, v in hist.items())
        assert row["clusters"] == sum(hist.values())
        for scenario, grid in row["scenarios"].items():
            p = data["rates"][scenario]["p_entry"]
            expected = sum((1 - (1 - p) ** int(k)) * v for k, v in hist.items())
            assert grid["0.0"]["expected_k"] == pytest.approx(expected)
            assert grid["1.0"]["expected_k"] == pytest.approx(p * row["clusters"])
            prev = float("inf")
            for rho in ["0.0", "0.25", "0.5", "0.75", "1.0"]:
                r = grid[rho]
                assert r["expected_k"] <= prev
                prev = r["expected_k"]
                assert (
                    0
                    <= r["prob_ge_150"]
                    <= r["prob_ge_120"]
                    <= r["prob_ge_100"]
                    <= 1 + 1e-12
                )


def test_reproduce_w1_component_ids_and_full_membership():
    # Digests of the two original W1 cluster lists, including ordered members.
    windows = json.loads(audit.OUTPUT.read_text())["windows"]
    for name, sha in {
        "2021_2025_calendar": "08b1408a2ca2bf4c44e611217e1dd2dc7553fc7dc0677f8a6e20bbaf247cb0e0",
        "2021_2026_snapshot": "d86f87be1ec2dd8b0f53a4d7f820ef38b5ccc88f009a69ecea3465b42362314a",
    }.items():
        assert windows[name]["component_sha256"] == sha


def test_historical_rho_scenario_against_independent_recurrence():
    data = json.loads(audit.OUTPUT.read_text())
    h = data["historical_selected_2800_intersection"]
    assert (h["entries"], h["passed"], h["groups"], h["unordered_pairs"]) == (
        483,
        162,
        125,
        3370,
    )
    rho = h["pair_weighted_rho"]
    p = data["rates"]["empirical_median"]["p_entry"]
    concentration = (1 - rho) / rho
    for item in data["windows"].values():
        pmf = [1.0]
        for size, count in item["size_histogram"].items():
            none = 1.0
            for k in range(int(size)):
                none *= ((1 - p) * concentration + k) / (concentration + k)
            for _ in range(count):
                pmf = [
                    a * none + b * (1 - none) for a, b in zip(pmf + [0.0], [0.0] + pmf)
                ]
        expected = item["historical_rho_sensitivity"]
        assert sum(i * x for i, x in enumerate(pmf)) == pytest.approx(
            expected["expected_k"]
        )
        assert sum(pmf[150:]) == pytest.approx(expected["prob_ge_150"], abs=1e-13)


def test_report_reproduces_from_json_and_keeps_all_scenarios():
    data = json.loads(audit.OUTPUT.read_text())
    assert audit.markdown(data) == audit.OUTPUT.with_suffix(".md").read_text()
    assert data["reference_screen"]["candidates_screened"] == 16544
    for row in data["windows"].values():
        grid = row["historical_rho_by_scenario"]
        assert grid["empirical_median"] == row["historical_rho_sensitivity"]
        probabilities = [
            grid[key]["prob_ge_150"]
            for key in ("conservative", "empirical_median", "optimistic")
        ]
        assert probabilities == sorted(probabilities)
        assert 0 <= min(probabilities) <= max(probabilities) <= 1
