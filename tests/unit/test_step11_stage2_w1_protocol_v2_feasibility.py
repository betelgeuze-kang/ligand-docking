"""Step 11 Stage 2.0 W1 multi-year Protocol v2 feasibility tests."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = (
    ROOT
    / "benchmarks/docking_search_v2/step11_stage2_protocol_v2_feasibility.py"
)
EVIDENCE_JSON = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_w1_protocol_v2_feasibility.json"
)
EVIDENCE_MD = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_w1_protocol_v2_feasibility.md"
)
LOCAL_CACHE_PATHS = (
    Path(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/"
        "g6_diversity/analysis/sequence_universe_2025.json"
    ),
    Path(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/"
        "g6_diversity/analysis/metadata_2024_sensitivity.json"
    ),
    Path(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/"
        "analysis/part_b_g4_scope_sets.json"
    ),
)
MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
CLAIM_KEYS = {
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
}


def _load_module():
    pkg_dir = ROOT / "benchmarks/docking_search_v2"
    if str(pkg_dir) not in sys.path:
        sys.path.insert(0, str(pkg_dir))
    spec = importlib.util.spec_from_file_location(
        "step11_stage2_w1_protocol_v2_test", MODULE_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_zero_torch_import_and_constants():
    before = sys.modules.get("torch", "__absent__")
    sys.modules["torch"] = None
    try:
        module = _load_module()
        assert module.SCHEMA_ID == (
            "betelgeuze.step11_stage2_w1_protocol_v2_feasibility/1.0.0"
        )
        assert module.STAGE == (
            "STEP11_STAGE2_PROTOCOL_V2_FEASIBILITY_AUDIT"
        )
        assert module.CACHE_SCHEMA_VERSION == "v2_provenance_bound"
        assert module.MAX_HTTP_WORKERS == 2
        assert module.MAX_MMSEQS_THREADS == 2
        assert module.MAX_EVIDENCE_BYTES == 2 * 1024 * 1024
        assert module.G4_STATUS == "BLOCKED"
        assert module.G6_STATUS == "BLOCKED"
        assert module.STAGE2_TRAINING_AUTHORIZED is False
        assert module.ALL_CLAIM_FLAGS_FALSE == {
            key: False for key in CLAIM_KEYS
        }
        assert set(module.FROZEN_CACHE_PATHS) == {
            "sequence_universe_2025",
            "cluster_2025_analysis",
            "metadata_2024_sensitivity",
            "cluster_2024_sensitivity",
            "protected_reference_sequences",
            "part_b_g4_scope_sets",
            "part_b_unified_analysis",
        }
        assert module.RULE_ORDER == ("span_b", "span_a", "local_strict")
        assert sys.modules.get("torch") is None
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "import torch" not in source
        assert "torch." not in source
    finally:
        if before == "__absent__":
            sys.modules.pop("torch", None)
        else:
            sys.modules["torch"] = before


def test_hit_matches_rule_predicates_fail_closed():
    module = _load_module()
    weak = {
        "fident": 0.29,
        "query_span_coverage": 0.9,
        "target_span_coverage": 0.9,
    }
    assert not any(
        module.hit_matches_rule(weak, rule) for rule in module.RULE_ORDER
    )
    one_side = {
        "fident": 0.30,
        "query_span_coverage": 0.85,
        "target_span_coverage": 0.5,
    }
    assert module.hit_matches_rule(one_side, module.RULE_SPAN_B) is False
    assert module.hit_matches_rule(one_side, module.RULE_SPAN_A) is True
    assert module.hit_matches_rule(one_side, module.RULE_LOCAL) is True
    both_span = {
        "fident": 0.30,
        "query_span_coverage": 0.80,
        "target_span_coverage": 0.80,
    }
    assert all(
        module.hit_matches_rule(both_span, rule)
        for rule in module.RULE_ORDER
    )
    missing_span = {
        "fident": 0.9,
        "query_span_coverage": None,
        "target_span_coverage": 0.95,
    }
    assert module.hit_matches_rule(missing_span, module.RULE_SPAN_B) is False
    assert module.hit_matches_rule(missing_span, module.RULE_SPAN_A) is False
    assert module.hit_matches_rule(missing_span, module.RULE_LOCAL) is True
    bad_cov = {
        "fident": 0.9,
        "query_span_coverage": 1.2,
        "target_span_coverage": 1.0,
    }
    assert module.hit_matches_rule(bad_cov, module.RULE_SPAN_B) is False
    assert module.hit_matches_rule(bad_cov, module.RULE_SPAN_A) is False
    with pytest.raises(ValueError):
        module.hit_matches_rule(both_span, "unknown")


def test_cumulative_windows_never_double_count_shared_clusters():
    module = _load_module()
    entries = [
        {"pdb_id": "A", "year": 2024, "sequences": ["s1"]},
        {"pdb_id": "B", "year": 2025, "sequences": ["s2"]},
        {"pdb_id": "C", "year": 2023, "sequences": ["s3"]},
        {"pdb_id": "D", "year": 2022, "sequences": ["s4"]},
        {"pdb_id": "E", "year": 2025, "sequences": ["s5"]},
    ]
    edges = [("s1", "s2"), ("s3", "s4")]
    windows = {
        "2025_only": (2025,),
        "2024_2025": (2024, 2025),
        "2023_2025": (2023, 2024, 2025),
        "2022_2025": (2022, 2023, 2024, 2025),
    }
    result = module.cumulative_window_clusters(
        entries,
        {"span_b": edges},
        windows=windows,
        rules=("span_b",),
    )
    assert result["2025_only"]["n_entries"] == 2
    assert result["2025_only"]["per_rule"]["span_b"]["n_clusters"] == 2
    # A (2024) and B (2025) merge into one cluster, not two.
    merged = result["2024_2025"]["per_rule"]["span_b"]
    assert merged["n_entries"] == 3
    assert merged["n_clusters"] == 2
    assert merged["cluster_size_histogram"] == {"1": 1, "2": 1}
    # C adds one singleton; D later merges with C instead of adding a third.
    three = result["2023_2025"]["per_rule"]["span_b"]
    assert three["n_entries"] == 4
    assert three["n_clusters"] == 3
    assert three["cluster_size_histogram"] == {"1": 2, "2": 1}
    four = result["2022_2025"]["per_rule"]["span_b"]
    assert four["n_entries"] == 5
    assert four["n_clusters"] == 3
    assert four["cluster_size_histogram"] == {"1": 1, "2": 2}
    assert four["singleton_cluster_count"] == 1


def test_cluster_success_probability_and_yield_math():
    module = _load_module()
    assert module.cluster_success_probability(0, 0.2) == 0.0
    assert module.cluster_success_probability(1, 0.2) == pytest.approx(0.2)
    assert module.cluster_success_probability(2, 0.2) == pytest.approx(0.36)
    assert module.cluster_success_probability(3, 0.1) == pytest.approx(0.271)
    assert module.cluster_success_probability(5, 0.0) == 0.0
    assert module.cluster_success_probability(5, 1.0) == 1.0
    with pytest.raises(ValueError):
        module.cluster_success_probability(-1, 0.2)
    with pytest.raises(ValueError):
        module.cluster_success_probability(1, 1.2)
    with pytest.raises(ValueError):
        module.cluster_success_probability(1, float("nan"))
    projection = module.project_cluster_yield([1, 2, 3], 0.1)
    assert projection["n_clusters"] == 3
    assert projection["n_entries"] == 6
    assert projection["expected_realized_clusters"] == pytest.approx(0.561)
    assert projection["naive_entry_sum_upper_bound"] == pytest.approx(0.6)
    by_k = {row["k_entries"]: row for row in projection["by_k"]}
    assert by_k[1]["n_clusters"] == 1
    assert by_k[2]["expected_realized_clusters"] == pytest.approx(0.19)
    assert by_k[3]["expected_realized_clusters"] == pytest.approx(0.271)
    with pytest.raises(ValueError):
        module.project_cluster_yield([1, 0], 0.2)
    assert module.entry_probability_from_components(
        0.3, 0.9, 0.8
    ) == pytest.approx(0.216)
    with pytest.raises(ValueError):
        module.entry_probability_from_components(1.1, 0.9, 0.8)


def test_extract_release_year_strict_rejects_missing_malformed_out_of_range():
    module = _load_module()
    assert module.extract_release_year_strict("2025-01-01") == 2025
    assert (
        module.extract_release_year_strict("2025-12-31T23:59:59Z") == 2025
    )
    # 13XL was previously mislabeled 2025; true release year is 2026.
    assert (
        module.extract_release_year_strict("2026-03-18T00:00:00Z") == 2026
    )
    assert (
        module.extract_release_year_strict(
            "2026-03-18T00:00:00Z", allowed_years=(2025, 2026)
        )
        == 2026
    )
    with pytest.raises(ValueError):
        module.extract_release_year_strict(
            "2026-03-18T00:00:00Z", allowed_years=(2025,)
        )
    for bad in (
        None,
        "",
        "   ",
        "not-a-date",
        "2025/01/01",
        "2025-1-1",
        "2025-13-01",
        "2025-02-30",
        "2025-01-01garbage",
        "1800-01-01",
        "2205-01-01",
    ):
        with pytest.raises(ValueError):
            module.extract_release_year_strict(bad)


def test_year_contamination_fails_closed_and_2026_routed_to_snapshot():
    module = _load_module()
    entry_2026 = {
        "pdb_id": "13XL",
        "initial_release_date": "2026-03-18T00:00:00Z",
    }
    # Injected into a 2025-only declared bucket -> fail closed.
    with pytest.raises(ValueError, match="year_contamination"):
        module.partition_records_by_true_release_year(
            [entry_2026], declared_year=2025
        )
    # Routed strictly to true 2026 when both post-2025 years are allowed.
    routed = module.partition_records_by_true_release_year(
        [
            {"pdb_id": "A", "initial_release_date": "2025-06-01"},
            entry_2026,
        ],
        allowed_years=(2025, 2026),
    )
    assert [row["pdb_id"] for row in routed[2025]] == ["A"]
    assert [row["pdb_id"] for row in routed[2026]] == ["13XL"]
    with pytest.raises(ValueError):
        module.partition_records_by_true_release_year(
            [entry_2026], allowed_years=(2025,)
        )
    # A 2026 entry must never enter a calendar-bounded cumulative window.
    entries = [
        {"pdb_id": "A", "year": 2025, "sequences": ["s1"]},
        {"pdb_id": "B", "year": 2026, "sequences": ["s2"]},
    ]
    result = module.cumulative_window_clusters(
        entries,
        {"span_b": [("s1", "s2")]},
        windows=module.WINDOW_YEARS,
        rules=("span_b",),
    )
    calendar_only_2025 = result["2025_calendar_only"]["per_rule"]["span_b"]
    assert calendar_only_2025["n_entries"] == 1
    assert calendar_only_2025["components"][0]["members"] == ["A"]
    calendar_2021_2025 = result["2021_2025_calendar"]["per_rule"]["span_b"]
    assert calendar_2021_2025["n_entries"] == 1
    assert calendar_2021_2025["components"][0]["members"] == ["A"]
    snapshot_2026 = result["2026_snapshot_only"]["per_rule"]["span_b"]
    assert snapshot_2026["n_entries"] == 1
    assert snapshot_2026["components"][0]["members"] == ["B"]
    snapshot_2025_2026 = result["2025_2026_snapshot"]["per_rule"]["span_b"]
    assert snapshot_2025_2026["n_entries"] == 2
    assert snapshot_2025_2026["n_clusters"] == 1
    # Fail-closed validation rejects a leaked 2026 member in a calendar window.
    with pytest.raises(RuntimeError, match="calendar_window_year_leak"):
        module.validate_calendar_window_members(
            {
                "strict_current_g4_scope": {
                    "2025_calendar_only": {
                        "span_b": [
                            {
                                "cluster_id": "cl_x",
                                "size": 2,
                                "members": ["A", "B"],
                            }
                        ]
                    }
                }
            },
            {"A": 2025, "B": 2026},
        )


def test_cluster_survival_prob_betabinomial_boundaries_and_monotonicity():
    module = _load_module()
    for k in (1, 2, 3, 7, 25):
        assert module.cluster_survival_prob_betabinomial(
            k, 0.3, 0.0
        ) == pytest.approx(1.0 - 0.7**k)
        assert module.cluster_survival_prob_betabinomial(
            k, 0.3, 1.0
        ) == pytest.approx(0.3)
    # k == 1 equals p for all rho (single-entry cluster).
    for rho in module.RHOS:
        assert module.cluster_survival_prob_betabinomial(
            1, 0.2, rho
        ) == pytest.approx(0.2)
    # Strictly monotone non-increasing in rho for k >= 2.
    for k in (2, 5, 20):
        vals = [
            module.cluster_survival_prob_betabinomial(k, 0.2, rho)
            for rho in module.RHOS
        ]
        assert all(
            vals[i] >= vals[i + 1] - 1e-12
            for i in range(len(vals) - 1)
        )
        assert vals[0] > vals[-1]
    # Beta-Binomial closed form spot checks.
    assert module.cluster_survival_prob_betabinomial(
        2, 0.2, 0.5
    ) == pytest.approx(0.28)
    assert module.cluster_survival_prob_betabinomial(
        1, 0.0, 0.5
    ) == 0.0
    assert module.cluster_survival_prob_betabinomial(
        5, 1.0, 0.5
    ) == 1.0
    for kwargs in (
        {"k": 0, "p_entry": 0.2, "rho": 0.5},
        {"k": -1, "p_entry": 0.2, "rho": 0.5},
        {"k": 1.5, "p_entry": 0.2, "rho": 0.5},
        {"k": 2, "p_entry": -0.1, "rho": 0.5},
        {"k": 2, "p_entry": 1.1, "rho": 0.5},
        {"k": 2, "p_entry": float("nan"), "rho": 0.5},
        {"k": 2, "p_entry": 0.2, "rho": -0.1},
        {"k": 2, "p_entry": 0.2, "rho": 1.1},
        {"k": 2, "p_entry": 0.2, "rho": float("nan")},
    ):
        with pytest.raises(ValueError):
            module.cluster_survival_prob_betabinomial(**kwargs)


def test_exact_poisson_binomial_summary_exact_moments_and_tails():
    module = _load_module()
    probs = [0.1, 0.2, 0.3, 0.4, 0.5]
    summary = module.exact_poisson_binomial_summary(probs)
    pmf = summary["pmf"]
    assert len(pmf) == len(probs) + 1
    assert sum(pmf) == pytest.approx(1.0, abs=1e-12)
    assert summary["pmf_sum"] == pytest.approx(1.0, abs=1e-12)
    assert summary["expected_k"] == pytest.approx(sum(probs), abs=1e-12)
    variance = sum(q * (1.0 - q) for q in probs)
    assert summary["variance_k"] == pytest.approx(variance, abs=1e-12)
    assert summary["std_k"] == pytest.approx(
        variance**0.5, abs=1e-12
    )
    # Exact small-case PMF: two Bernoulli(0.5) -> [0.25, 0.5, 0.25].
    small = module.exact_poisson_binomial_summary([0.5, 0.5])
    assert small["pmf"] == pytest.approx([0.25, 0.5, 0.25])
    assert small["pi_95"] == [0, 2]
    assert small["median_k"] == 1
    assert small["prob_ge_100"] == 0.0
    # Degenerate probabilities.
    deg = module.exact_poisson_binomial_summary([0.0, 1.0])
    assert sum(deg["pmf"]) == pytest.approx(1.0)
    assert deg["expected_k"] == pytest.approx(1.0)
    assert deg["variance_k"] == pytest.approx(0.0)
    # Nonzero tails monotone: P(K>=100) >= P(K>=120) >= P(K>=150).
    larger = [0.55] * 190
    tail = module.exact_poisson_binomial_summary(larger)
    assert sum(tail["pmf"]) == pytest.approx(1.0, abs=1e-12)
    assert tail["prob_ge_100"] > 0.0
    assert (
        tail["prob_ge_100"]
        >= tail["prob_ge_120"]
        >= tail["prob_ge_150"]
    )
    assert tail["pi_95"][0] <= tail["median_k"] <= tail["pi_95"][1]
    for bad in ([-0.1], [1.1], [float("nan")], [True]):
        with pytest.raises(ValueError):
            module.exact_poisson_binomial_summary(bad)
def test_provenance_bound_cache_keys_and_invalidation(tmp_path, monkeypatch):
    module = _load_module()
    query_payload = module.query_payload_for_year(2023)
    other_payload = module.query_payload_for_year(2022)
    assert module.build_search_cache_key(
        query_payload
    ) != module.build_search_cache_key(other_payload)
    assert module.search_payload_canonical_sha256(
        query_payload
    ) != module.search_payload_canonical_sha256(other_payload)
    base_prov = module.build_graphql_provenance(
        "query-a", "fields-a", ["B", "A"], 100
    )
    same_order = module.build_graphql_provenance(
        "query-a", "fields-a", ["A", "B"], 100
    )
    assert base_prov["cache_key"] == same_order["cache_key"]
    assert module.build_graphql_provenance(
        "query-b", "fields-a", ["A", "B"], 100
    )["cache_key"] != base_prov["cache_key"]
    assert module.build_graphql_provenance(
        "query-a", "fields-b", ["A", "B"], 100
    )["cache_key"] != base_prov["cache_key"]
    assert module.build_graphql_provenance(
        "query-a", "fields-a", ["A", "C"], 100
    )["cache_key"] != base_prov["cache_key"]
    assert module.build_graphql_provenance(
        "query-a", "fields-a", ["A", "B"], 50
    )["cache_key"] != base_prov["cache_key"]

    calls = []

    def fake_http(url, payload, **kwargs):
        calls.append((url, payload))
        aliases = re.findall(
            r'e(\d+): entry\(entry_id: "([^"]+)"\)', payload["query"]
        )
        data = {
            f"e{index}": {
                "rcsb_id": pdb_id,
                "call_number": len(calls),
            }
            for index, pdb_id in aliases
        }
        body = json.dumps({"data": data}).encode("utf-8")
        return {
            "status_code": 200,
            "content_bytes": body,
            "content_sha256": module._sha256_bytes(body),
            "json": json.loads(body),
            "attempts": 1,
            "elapsed_sec": 0.0,
        }

    monkeypatch.setattr(module, "http_post_json", fake_http)
    base_dir = tmp_path / "year"
    first = module.fetch_graphql_pages_verified(
        ["A", "B"],
        fields="fields-a",
        base_dir=base_dir,
        binding_query_sha256="query-a",
        batch_size=100,
        label="test",
        max_workers=1,
    )
    assert first["cache_reused"] is False
    assert len(calls) == 1
    assert first["entries"]["A"]["call_number"] == 1
    second = module.fetch_graphql_pages_verified(
        ["A", "B"],
        fields="fields-a",
        base_dir=base_dir,
        binding_query_sha256="query-a",
        batch_size=100,
        label="test",
        max_workers=1,
    )
    assert second["cache_reused"] is True
    assert len(calls) == 1
    # Changed field spec -> new provenance key and fresh fetch, never reuse.
    changed = module.fetch_graphql_pages_verified(
        ["A", "B"],
        fields="fields-b",
        base_dir=base_dir,
        binding_query_sha256="query-a",
        batch_size=100,
        label="test",
        max_workers=1,
    )
    assert changed["cache_reused"] is False
    assert len(calls) == 2
    assert changed["entries"]["A"]["call_number"] == 2
    assert changed["entries"]["A"]["call_number"] != first["entries"]["A"][
        "call_number"
    ]
    # Tampered page invalidates the old cache and forces a refetch.
    page_path = Path(first["page_dir"]) / "page_0000.json"
    page_path.write_text(
        page_path.read_text(encoding="utf-8") + " ", encoding="utf-8"
    )
    provenance = module.build_graphql_provenance(
        "query-a", "fields-a", ["A", "B"], 100
    )
    assert (
        module.validate_graphql_cache(first["page_dir"], provenance) is None
    )
    refetched = module.fetch_graphql_pages_verified(
        ["A", "B"],
        fields="fields-a",
        base_dir=base_dir,
        binding_query_sha256="query-a",
        batch_size=100,
        label="test",
        max_workers=1,
    )
    assert refetched["cache_reused"] is False
    assert len(calls) == 3


def test_search_cache_query_binding_invalidation(tmp_path, monkeypatch):
    module = _load_module()
    calls = []

    def fake_http(url, payload, **kwargs):
        calls.append(payload)
        body = json.dumps(
            {
                "total_count": 2,
                "result_set": [
                    {"identifier": "A"},
                    {"identifier": "B"},
                ],
            }
        ).encode("utf-8")
        return {
            "status_code": 200,
            "content_bytes": body,
            "content_sha256": module._sha256_bytes(body),
            "json": json.loads(body),
            "attempts": 1,
            "elapsed_sec": 0.0,
        }

    monkeypatch.setattr(module, "http_post_json", fake_http)
    payload_2023 = module.query_payload_for_year(2023)
    search_dir = tmp_path / "search_cache"
    first = module.fetch_rcsb_search_ids(
        payload_2023, search_dir=search_dir, label="2023"
    )
    assert first["cache_reused"] is False
    assert first["n_unique_ids"] == 2
    assert len(calls) == 1
    second = module.fetch_rcsb_search_ids(
        payload_2023, search_dir=search_dir, label="2023"
    )
    assert second["cache_reused"] is True
    assert len(calls) == 1
    payload_2022 = module.query_payload_for_year(2022)
    changed = module.fetch_rcsb_search_ids(
        payload_2022, search_dir=search_dir, label="2022"
    )
    assert changed["cache_reused"] is False
    assert len(calls) == 2
    assert changed["cache_key"] != first["cache_key"]


def test_mmseqs_cache_provenance_matches_params_and_fasta():
    module = _load_module()
    provenance = {
        "schema_version": "v2_provenance_bound",
        "label": "test",
        "mmseqs_release": "15-6f452",
        "mmseqs_binary": "/bin/mmseqs",
        "mmseqs_binary_sha256": "abc",
        "query_fasta": "/tmp/q.fasta",
        "query_fasta_sha256": "q1",
        "query_seq_count": 3,
        "target_fasta": "/tmp/t.fasta",
        "target_fasta_sha256": "t1",
        "target_seq_count": 4,
        "params": ["--min-seq-id", "0.25"],
        "format_output": "query,target",
        "threads": 2,
    }
    cached = {**provenance, "output_sha256": "out"}
    assert module.mmseqs_cache_provenance_matches(cached, provenance)
    assert not module.mmseqs_cache_provenance_matches(
        {**cached, "query_fasta_sha256": "changed"}, provenance
    )
    assert not module.mmseqs_cache_provenance_matches(
        {**cached, "params": ["--min-seq-id", "0.30"]}, provenance
    )
    assert not module.mmseqs_cache_provenance_matches(
        {**cached, "mmseqs_binary_sha256": "different"}, provenance
    )
    assert not module.mmseqs_cache_provenance_matches(
        {**cached, "target_fasta_sha256": "changed"}, provenance
    )


def test_fail_closed_empty_fasta_guard(tmp_path, monkeypatch):
    module = _load_module()
    with pytest.raises(ValueError):
        module.write_fasta_strict(tmp_path / "empty.fasta", [])
    with pytest.raises(ValueError):
        module.write_fasta_strict(tmp_path / "blank.fasta", [("A", "   ")])
    with pytest.raises(ValueError):
        module.write_fasta_strict(
            tmp_path / "dup.fasta", [("A", "AAA"), ("A", "BBB")]
        )
    empty_file = tmp_path / "zero.fasta"
    empty_file.write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError, match="FAIL_CLOSED_FASTA_GUARD"):
        module.assert_fasta_nonempty(empty_file)
    blank_file = tmp_path / "blank_only.fasta"
    blank_file.write_text("\n\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="FAIL_CLOSED_FASTA_GUARD"):
        module.assert_fasta_nonempty(blank_file)
    ok = module.write_fasta_strict(
        tmp_path / "ok.fasta", [("A", "ACDE"), ("B", "FGHI")]
    )
    assert module.assert_fasta_nonempty(ok["path"]) == 2
    assert module.read_fasta_sequences(ok["path"]) == {
        "A": "ACDE",
        "B": "FGHI",
    }
    # Empty query FASTA must fail before any subprocess invocation.
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("subprocess should not run")
        ),
    )
    with pytest.raises(RuntimeError, match="FAIL_CLOSED_FASTA_GUARD"):
        module.run_mmseqs_easysearch(
            empty_file,
            ok["path"],
            tmp_path / "out.tsv",
            tmp_path / "tmp",
            meta_path=tmp_path / "meta.json",
            label="guard_test",
        )


def test_prefilter_window_gate_pure_and_ligand_equivalence():
    module = _load_module()
    valid = {
        "refine": [{"ls_R_factor_R_free": 0.20}],
        "rcsb_entry_info": {"resolution_combined": [2.0]},
        "rcsb_accession_info": {
            "initial_release_date": "2022-05-01T00:00:00Z"
        },
    }
    gate = module._gate_rfree_resolution_window(
        valid, "2022-01-01T00:00:00Z", "2022-12-31T23:59:59Z"
    )
    assert gate["gate_reject_reason"] is None
    assert gate["r_free"] == 0.20
    assert gate["resolution"] == 2.0
    assert (
        module._gate_rfree_resolution_window(
            {**valid, "refine": [{"ls_R_factor_R_free": 0.281}]},
            "2022-01-01T00:00:00Z",
            "2022-12-31T23:59:59Z",
        )["gate_reject_reason"]
        == "rfree_fail"
    )
    assert (
        module._gate_rfree_resolution_window(
            {
                **valid,
                "rcsb_entry_info": {"resolution_combined": [2.51]},
            },
            "2022-01-01T00:00:00Z",
            "2022-12-31T23:59:59Z",
        )["gate_reject_reason"]
        == "resolution_fail"
    )
    assert (
        module._gate_rfree_resolution_window(
            {
                **valid,
                "rcsb_accession_info": {
                    "initial_release_date": "2021-12-31T00:00:00Z"
                },
            },
            "2022-01-01T00:00:00Z",
            "2022-12-31T23:59:59Z",
        )["gate_reject_reason"]
        == "temporal_fail"
    )
    pytest.importorskip("rdkit")
    entry = {
        "rcsb_accession_info": {
            "initial_release_date": "2024-06-01T00:00:00Z"
        },
        "rcsb_entry_info": {
            "resolution_combined": [2.0],
            "nonpolymer_entity_count": 1,
        },
        "refine": [{"ls_R_factor_R_free": 0.20}],
        "nonpolymer_entities": [
            {
                "nonpolymer_comp": {
                    "chem_comp": {
                        "id": "XTR",
                        "name": "aspirin",
                        "formula": "C9H8O4",
                        "formula_weight": 180.16,
                        "type": "non-polymer",
                    },
                    "rcsb_chem_comp_descriptor": {
                        "SMILES": "CC(=O)Oc1ccccc1C(=O)O",
                        "InChI": "",
                        "InChIKey": "BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
                    },
                }
            }
        ],
    }
    result = module.prefilter_entry_for_window(
        "TEST",
        entry,
        "2024-01-01T00:00:00Z",
        "2024-12-31T23:59:59Z",
    )
    assert result["has_passing_ligand"] is True
    assert result["chosen_ligand"]["ccd"] == "XTR"
    frozen = module._load_stage1_4().stage1_prefilter_2024_entry(
        "TEST", entry
    )
    assert result["has_passing_ligand"] == frozen["has_passing_ligand"]
    assert result["chosen_ligand"]["ccd"] == frozen["chosen_ligand"]["ccd"]
    assert result["chosen_ligand"]["smiles"] == frozen["chosen_ligand"][
        "smiles"
    ]


def test_non_sealing_guard_fail_closed(tmp_path):
    module = _load_module()
    clean = module.verify_non_sealing_guard(
        tmp_path / "no_vault", [module._action("read_frozen_caches")]
    )
    assert clean["locked_v1_exists"] is False
    assert clean["vault_sealed"] is False
    assert clean["vault_writes_performed"] is False
    assert clean["claim_flags"] == {
        key: False for key in CLAIM_KEYS
    }
    assert clean["G4_STATUS"] == "BLOCKED"
    assert clean["G6_STATUS"] == "BLOCKED"
    assert clean["stage2_training_authorized"] is False
    assert clean["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    with pytest.raises(RuntimeError):
        module.verify_non_sealing_guard(
            tmp_path / "no_vault",
            [module._action("docking_run")],
        )
    with pytest.raises(RuntimeError):
        module.verify_non_sealing_guard(
            tmp_path / "no_vault",
            [module._action("gpu_job_compute")],
        )
    locked_vault = tmp_path / "vault"
    (locked_vault / "locked_v1").mkdir(parents=True)
    with pytest.raises(RuntimeError):
        module.verify_non_sealing_guard(
            locked_vault, [module._action("read_frozen_caches")]
        )


def test_evidence_artifact_safety_and_consistency():
    assert EVIDENCE_JSON.is_file()
    assert EVIDENCE_MD.is_file()
    raw = EVIDENCE_JSON.read_bytes()
    assert len(raw) < MAX_EVIDENCE_BYTES
    evidence = json.loads(raw.decode("utf-8"))
    assert evidence["schema_id"] == (
        "betelgeuze.step11_stage2_w1_protocol_v2_feasibility/1.0.0"
    )
    assert evidence["stage"] == (
        "STEP11_STAGE2_PROTOCOL_V2_FEASIBILITY_AUDIT"
    )
    assert evidence["label"] == "PROPOSED_V2_MULTIYEAR_FEASIBILITY_ONLY"
    assert evidence["applied_to_stage1"] is False
    assert evidence["locked_v1_exists"] is False
    assert evidence["vault_sealed"] is False
    assert evidence["stage2_training_authorized"] is False
    assert evidence["G4_STATUS"] == "BLOCKED"
    assert evidence["G6_STATUS"] == "BLOCKED"
    assert set(evidence["claim_flags"]) == CLAIM_KEYS
    assert all(value is False for value in evidence["claim_flags"].values())
    assert evidence["zero_torch_runtime"] is True
    assert evidence["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    guards = evidence["guards"]
    assert guards["frozen_caches_unchanged"] is True
    assert guards["metadata_only"] is True
    assert guards["mmcif_downloads"] == 0
    assert guards["vault_writes_performed"] is False
    provenance = evidence["provenance"]
    required_frozen = {
        "sequence_universe_2025",
        "cluster_2025_analysis",
        "metadata_2024_sensitivity",
        "cluster_2024_sensitivity",
        "protected_reference_sequences",
        "part_b_g4_scope_sets",
        "part_b_unified_analysis",
    }
    assert required_frozen <= set(provenance["frozen_caches"])
    for row in provenance["frozen_caches"].values():
        assert row["unchanged"] is True
        assert len(row["sha256_before"]) == 64
        assert row["sha256_before"] == row["sha256_after"]
    assert provenance["prefilter_2025_verification"][
        "rules_match_cached_stage1_prefilter"
    ] is True
    assert all(
        provenance["prefilter_2024_validation"]["checks"].values()
    )
    for year in ("2023", "2022", "2021"):
        fetched = provenance["fetched_metadata"][year]
        assert fetched["search_provenance"]["total_count"] == fetched[
            "counts"
        ]["search_total_count"]
        assert fetched["graphql_provenance"]["schema_version"] == (
            "v2_provenance_bound"
        )
        assert fetched["counts"]["missing_entries_metadata_count"] == 0
        assert len(
            fetched["search_provenance"]["binding_query_sha256"]
        ) == 64
        assert len(fetched["graphql_provenance"]["fields_sha256"]) == 64
        assert len(fetched["graphql_provenance"]["ids_sha256"]) == 64
    mm = provenance["mmseqs2_reference_search"]
    assert mm["mmseqs_release"] == "15-6f452"
    assert mm["mmseqs_binary_sha256"] == (
        "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
    )
    assert mm["threads"] == 2
    assert mm["query_seq_count"] > 0
    assert mm["target_seq_count"] == 5982
    assert len(mm["query_fasta_sha256"]) == 64
    assert len(mm["target_fasta_sha256"]) == 64
    assert mm["params"] == [
        "--min-seq-id",
        "0.25",
        "-c",
        "0.0",
        "--cov-mode",
        "0",
        "-s",
        "7.5",
        "--max-seqs",
        "5000",
        "-e",
        "10",
    ]
    assert provenance["mmseqs2_self_search"]["query_seq_count"] > 0
    assert provenance["mmseqs2_self_search"]["target_fasta_sha256"] == (
        provenance["mmseqs2_self_search"]["query_fasta_sha256"]
    )
    # Calendar-bounded + snapshot-inclusive windows, both scopes/rules.
    expected_windows = [
        "2025_calendar_only",
        "2024_2025_calendar",
        "2023_2025_calendar",
        "2022_2025_calendar",
        "2021_2025_calendar",
        "2026_snapshot_only",
        "2025_2026_snapshot",
        "2024_2026_snapshot",
        "2023_2026_snapshot",
        "2022_2026_snapshot",
        "2021_2026_snapshot",
    ]
    for window in expected_windows:
        assert window in evidence["window_results"]
        wmeta = evidence["window_results"][window]
        is_calendar = window.endswith("_calendar") or "_calendar_" in window
        assert wmeta["window_kind"] == (
            "calendar_bounded" if is_calendar else "snapshot_inclusive"
        )
        assert wmeta["calendar_bounded"] is is_calendar
        assert wmeta["snapshot_inclusive"] is not is_calendar
        assert wmeta["includes_2026"] is (not is_calendar)
        assert (2026 in wmeta["years"]) is (not is_calendar)
        for scope in (
            "strict_current_g4_scope",
            "verified_g4_scope",
        ):
            per_rule = evidence["window_results"][window][
                "per_variant"
            ][scope]["per_rule"]
            for rule in ("span_b", "span_a", "local_strict"):
                entry = per_rule[rule]
                clusters = entry["clusters"]
                assert clusters["n_clusters"] == sum(
                    int(value)
                    for value in clusters[
                        "cluster_size_histogram"
                    ].values()
                )
                assert clusters["n_entries"] == sum(
                    int(key) * int(value)
                    for key, value in clusters[
                        "cluster_size_histogram"
                    ].items()
                )
                assert entry["funnel"][
                    "novel_prefilter_passing_entries"
                ] == clusters["n_entries"]
                for scenario in (
                    "conservative",
                    "empirical_median",
                    "optimistic",
                ):
                    assert scenario in entry[
                        "projected_realized_clusters"
                    ]
                    sens = entry["exact_yield_distribution_by_rho"][
                        scenario
                    ]
                    rhos = [
                        float(row["rho"])
                        for row in sens["rho_sensitivity"]
                    ]
                    assert rhos == [0.0, 0.25, 0.5, 0.75, 1.0]
                    for row in sens["rho_sensitivity"]:
                        assert (
                            row["prob_ge_100"]
                            >= row["prob_ge_120"]
                            >= row["prob_ge_150"]
                        )
                if is_calendar:
                    top = clusters.get("top_clusters") or []
                    for cluster in top:
                        preview = set(cluster.get("members_preview") or [])
                        assert not (
                            preview
                            & {"13XL", "13XM", "13XS", "13XU"}
                        )
    assert len(expected_windows) == 11
    unaudited = evidence["unaudited_327_quantification"]
    assert unaudited["unaudited_327_count"] == 327
    assert unaudited["prefilter_366_count"] == 366
    assert unaudited["audited_baseline_union_count"] == 1124
    for rule in ("span_b", "span_a", "local_strict"):
        assert rule in unaudited["per_rule"]
        assert (
            "strict_current_g4_scope"
            in unaudited["per_rule"][rule]["scopes"]
        )
    strict_be_321 = unaudited["per_rule"]["span_b"]["scopes"][
        "strict_current_g4_scope"
    ]
    assert strict_be_321["u327_entries_in_components"] == 327
    assert (
        strict_be_321["novel_clusters_beyond_baseline_and_reference"]
        == 0
    )
    rec = evidence["recommendation"]
    assert rec["governing_scope"] == "strict_current_g4_scope"
    assert rec["target_independent_clusters"] == 150
    assert rec["hard_min_independent_clusters"] == 100
    assert rec["selected_cutoff_for_150"] is None
    assert rec["selected_cutoff"] == "2021-01-01T00:00:00Z"
    assert (
        rec[
            "minimum_cutoff_100_hard_min_20pct_margin_empirical_median"
        ]
        == "2021-01-01T00:00:00Z"
    )
    assert rec["audited_v1_strict_span_b_clusters"] == 66
    assert rec["audited_v1_strict_union_clusters"] == 68
    assert rec["selected_window"] == "2021_2026_snapshot"
    emergency_span = rec["window_table_strict_span_b"][
        "2022_2026_snapshot"
    ][
        "projected_realized_clusters_strict_span_b"
    ]
    assert emergency_span["empirical_median"] < 150.0
    markdown = EVIDENCE_MD.read_text(encoding="utf-8")
    assert rec["verdict"] in markdown
    assert "Unaudited 327 / 366" in markdown
    assert "locked_v1_exists=false" in markdown


def test_committed_evidence_year_split_tail_probabilities_and_wording():
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    snap = evidence["data_snapshot_metadata"]
    raw = snap["raw_counts_by_true_release_year"]
    pre = snap["prefilter_passing_counts_by_true_release_year"]
    assert raw == {
        "2021": 6284,
        "2022": 6938,
        "2023": 6817,
        "2024": 6426,
        "2025": 7151,
        "2026": 6995,
    }
    assert pre == {
        "2021": 1303,
        "2022": 1628,
        "2023": 1513,
        "2024": 1513,
        "2025": 1465,
        "2026": 1701,
    }
    assert snap["post_2025_raw_total"] == 14146
    assert snap["post_2025_prefilter_total"] == 3166
    assert snap["pct_2026_of_post2025_prefilter"] == pytest.approx(
        53.7271, abs=1e-4
    )
    snapshot_max = snap["snapshot_max_initial_release_date"]
    assert isinstance(snapshot_max, str)
    assert snapshot_max.startswith("2026-")
    assert "2026" in snap["snapshot_freeze_note"]
    assert snapshot_max in snap["snapshot_freeze_note"]
    assert "partial-year" in snap["snapshot_freeze_note"]
    assert all(
        row["all_dates_match_declared_calendar_year"]
        for row in snap["year_contamination_checks"].values()
        if "all_dates_match_declared_calendar_year" in row
    )
    assert evidence["calendar_window_validation"][
        "no_2026_entries_in_calendar_windows"
    ] is True
    assert evidence["intra_cluster_correlation_rho_grid"] == [
        0.0,
        0.25,
        0.5,
        0.75,
        1.0,
    ]
    # No 2026 PDB in any *_calendar window preview or years list.
    known_2026 = {"13XL", "13XM", "13XS", "13XU"}
    for window, wmeta in evidence["window_results"].items():
        if wmeta["window_kind"] != "calendar_bounded":
            continue
        assert 2026 not in wmeta["years"]
        for scope in ("strict_current_g4_scope", "verified_g4_scope"):
            clusters = wmeta["per_variant"][scope]["per_rule"][
                "span_b"
            ]["clusters"]
            for cluster in clusters.get("top_clusters") or []:
                assert not (
                    set(cluster["members_preview"]) & known_2026
                )
    # 2025 vs 2026 split is visible in per-year funnel and contribution.
    funnel_2025 = evidence["per_year_funnel"]["strict_current_g4_scope"][
        "2025"
    ]
    funnel_2026 = evidence["per_year_funnel"]["strict_current_g4_scope"][
        "2026"
    ]
    assert funnel_2025["prefilter_passing_entries"] == 1465
    assert funnel_2026["prefilter_passing_entries"] == 1701
    contrib = evidence["per_year_cluster_contribution"][
        "strict_current_g4_scope"
    ]["span_b"]
    assert set(contrib) == {
        "2021",
        "2022",
        "2023",
        "2024",
        "2025",
        "2026",
    }
    assert contrib["2026"]["snapshot_marginal_n_clusters_added"] == (
        contrib["2026"]["standalone_n_clusters"]
    )
    assert contrib["2026"]["calendar_marginal_n_clusters_added"] is None
    # Exact tail probability grid for the two headline windows.
    for window in ("2021_2025_calendar", "2021_2026_snapshot"):
        for scope in (
            "strict_current_g4_scope",
            "verified_g4_scope",
        ):
            entry = evidence["window_results"][window][
                "per_variant"
            ][scope]["per_rule"]["span_b"]
            sens = entry["exact_yield_distribution_by_rho"]
            for scenario in (
                "conservative",
                "empirical_median",
                "optimistic",
            ):
                rows = sens[scenario]["rho_sensitivity"]
                assert [row["rho"] for row in rows] == [
                    0.0,
                    0.25,
                    0.5,
                    0.75,
                    1.0,
                ]
                by_rho = {row["rho"]: row for row in rows}
                # rho=0 E[K] matches the legacy expectation projection.
                assert by_rho[0.0]["expected_k"] == pytest.approx(
                    entry["projected_realized_clusters"][scenario][
                        "expected_realized_clusters"
                    ],
                    abs=1e-4,
                )
                # High correlation cannot increase E[K] (k>=1 clusters).
                assert (
                    by_rho[0.0]["expected_k"]
                    >= by_rho[0.5]["expected_k"]
                    >= by_rho[1.0]["expected_k"]
                )
                for row in rows:
                    assert 0.0 <= row["prob_ge_150"] <= row["prob_ge_120"]
                    assert row["prob_ge_120"] <= row["prob_ge_100"] <= 1.0
                    assert (
                        row["pi_95"][0]
                        <= row["median_k"]
                        <= row["pi_95"][1]
                    )
    # Wording: expectations are not unattainability proofs; rho>=0.50 caveat.
    rec = evidence["recommendation"]
    assert rec["expectation_is_not_proof_of_unattainability"] is True
    assert "NOT guaranteed" in rec["reliability_note"]
    assert "rho >= 0.50" in rec["reliability_note"]
    assert "150" in rec["reliability_note"]
    assert "mathematically prove" not in rec["verdict"].lower()
    assert "impossible" not in rec["verdict"].lower()
    markdown = EVIDENCE_MD.read_text(encoding="utf-8")
    assert "snapshot_max_initial_release_date" in markdown
    assert "7151" in markdown and "6995" in markdown
    assert "1465" in markdown and "1701" in markdown
    assert "rho >= 0.50" in markdown
    assert "NOT guaranteed" in markdown


def test_local_frozen_caches_load_and_hash_verify_when_present():
    if not all(path.is_file() for path in LOCAL_CACHE_PATHS):
        pytest.skip("local frozen Stage-1.4/1.5 caches are absent in CI")
    module = _load_module()
    bundle = module.load_frozen_bundle([])
    assert bundle["prefilter_2025_verification"][
        "rules_match_cached_stage1_prefilter"
    ] is True
    assert all(
        bundle["prefilter_2024_validation"]["checks"].values()
    )
    assert all(
        row["matches_recorded"]
        for row in bundle["frozen_hash_checks"].values()
    )
    assert len(bundle["sets"]["unaudited_327_ids"]) == 327
    candidates = module.build_candidate_universe(bundle)
    assert len(candidates[2026]) == 1701
    assert len(candidates[2025]) == 1465
    assert len(candidates[2024]) == 1513
    assert len(candidates[2023]) == 1513
    assert len(candidates[2022]) == 1628
    assert len(candidates[2021]) == 1303
    ids_2025 = {row["pdb_id"] for row in candidates[2025]}
    ids_2026 = {row["pdb_id"] for row in candidates[2026]}
    assert "13XL" in ids_2026 and "13XL" not in ids_2025
    entry_13xl = next(
        row for row in candidates[2026] if row["pdb_id"] == "13XL"
    )
    assert entry_13xl["year"] == 2026
    assert entry_13xl["initial_release_date"].startswith("2026-03-18")
    snapshot = module.compute_data_snapshot_metadata(bundle)
    assert snapshot["raw_counts_by_true_release_year"]["2025"] == 7151
    assert snapshot["raw_counts_by_true_release_year"]["2026"] == 6995
    assert (
        snapshot["prefilter_passing_counts_by_true_release_year"]["2025"]
        == 1465
    )
    assert (
        snapshot["prefilter_passing_counts_by_true_release_year"]["2026"]
        == 1701
    )
    assert snapshot["pct_2026_of_post2025_prefilter"] == pytest.approx(
        53.7271, abs=1e-4
    )
    assert snapshot["snapshot_max_initial_release_date"].startswith("2026-")
    # Cross-check committed evidence calendar previews against true 2026 IDs.
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    all_candidate_ids = {
        str(row["pdb_id"])
        for rows in candidates.values()
        for row in rows
    }
    assert (ids_2025 | ids_2026) <= all_candidate_ids
    for window, wmeta in evidence["window_results"].items():
        if wmeta["window_kind"] != "calendar_bounded":
            continue
        for variant in (
            "strict_current_g4_scope",
            "verified_g4_scope",
        ):
            clusters = wmeta["per_variant"][variant]["per_rule"][
                "span_b"
            ]["clusters"]
            for cluster in clusters.get("top_clusters") or []:
                assert not (
                    set(cluster["members_preview"]) & ids_2026
                )
