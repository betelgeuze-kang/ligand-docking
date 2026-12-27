"""Guard the scope of the historical bounds and W1 yield projections."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md"
EVIDENCE = (
    ROOT
    / "benchmarks/docking_search_v2/evidence"
    / "step11_stage2_w1_protocol_v2_feasibility.json"
)


def test_2024_bounds_are_limited_to_the_audited_baseline_and_fixed_rules():
    section = PROTOCOL.read_text().split("### 2.2 ")[1].split("## 3.")[0]
    assert "temporal expansion beyond 2024 is mathematically required" not in section
    assert "fixed audited 2025+ pool" in section
    assert "fixed 2024 sensitivity pool" in section
    assert "evaluated selection policies" in section
    assert "clustering and attribution rules fixed" in section
    assert "65 novel clusters represented by 106 entries" in section
    for baseline in (66, 68):
        assert f"{baseline} + 65 = {baseline + 65} < 150" in section


def test_w1_expectation_is_not_a_limit_on_realized_yield():
    evidence = json.loads(EVIDENCE.read_text())
    snapshot = evidence["window_results"]["2021_2026_snapshot"]
    strict = snapshot["per_variant"]["strict_current_g4_scope"]["per_rule"]["span_b"]
    median = strict["exact_yield_distribution_by_rho"]["empirical_median"]
    row = next(r for r in median["rho_sensitivity"] if r["rho"] == 0)
    assert row["expected_k"] < 150
    assert row["prob_ge_150"] > 0

    policy = PROTOCOL.read_text().split("### 4.1 Policy")[1].split("#### 4.1.1")[0]
    assert "metadata/sequence-level upper bounds only" not in policy
    assert "conditional model projections" in policy
    assert "not upper bounds on realized yield" in policy
    assert "shared entry pass probability" in policy
    assert "independent cluster survival events" in policy
    assert "parameter uncertainty" in policy
