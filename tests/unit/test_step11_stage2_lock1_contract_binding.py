"""Regression tests for Stage 2.0.2 contract-bound count classification."""

import hashlib
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH) not in sys.path:
    sys.path.insert(0, str(BENCH))

import step11_sealed_r5_protocol_v2_contract as protocol  # noqa: E402


def _contract():
    return json.loads(
        (BENCH / "evidence/step11_stage2_sealed_r5_protocol_v2_contract.json")
        .read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("changes", [
    {"target": 110}, {"hard_min": 90}, {"target": 150.0}, {"hard_min": True},
])
def test_count_gate_rejects_unregistered_thresholds(changes):
    with pytest.raises(ValueError, match="conflicts"):
        protocol.classify_lock1_cluster_count_status(110, **changes)


@pytest.mark.parametrize("field,value", [
    ("target_independent_clusters", 110),
    ("target_independent_clusters", 160),
    ("hard_min_independent_clusters", 99),
    ("hard_min_independent_clusters", 101),
])
def test_rehashed_threshold_drift_cannot_override_state_machine(field, value):
    draft = _contract()
    draft["cohort_diversity_contract"][field] = value
    draft["protocol_sha256"] = protocol.compute_protocol_v2_digest(draft)
    with pytest.raises(ValueError, match=field):
        protocol.classify_lock1_cluster_count_status(110, contract=draft)


def test_count_gate_validates_supplied_contract_and_records_its_digest():
    draft = _contract()
    for n, passed in [(99, False), (100, False), (149, False), (150, True)]:
        result = protocol.classify_lock1_cluster_count_status(n, contract=draft)
        assert result["protocol_sha256"] == draft["protocol_sha256"]
        assert result["cluster_count_gate_passed"] is passed
        assert result["lock1_sealing_allowed"] is False
    draft["protocol_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="digest"):
        protocol.classify_lock1_cluster_count_status(150, contract=draft)
    with pytest.raises(ValueError):
        protocol.classify_lock1_cluster_count_status(150, contract=None)


def test_stage2_summary_binds_current_files_and_draft():
    summary = json.loads(
        (BENCH / "evidence/step11_stage2_protocol_v2_summary.json")
        .read_text(encoding="utf-8")
    )
    receipts = summary["artifacts_provenance"]
    for record in receipts.values():
        data = (ROOT / record["path"]).read_bytes()
        assert len(data) == record["bytes"], record["path"]
        assert hashlib.sha256(data).hexdigest() == record["sha256"], record["path"]
    assert receipts["w2_contract_json"]["protocol_sha256"] == _contract()["protocol_sha256"]
    assert not any(summary["claim_flags"].values())
    assert summary["G4_STATUS"] == summary["G6_STATUS"] == "BLOCKED"
    assert summary["STAGE2_TRAINING_AUTHORIZED"] is False
