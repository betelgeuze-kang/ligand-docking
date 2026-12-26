"""Step 11 Stage 1 G6 Sealed-R5 Lock-1 preregistration/evidence/tests."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
EVIDENCE_JSON = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage1_w3_g6_sealed_r5_lock1.json"
)
EVIDENCE_MD = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage1_w3_g6_sealed_r5_lock1.md"
)
DOC_PATH = ROOT / "docs/protocols/SEALED_R5_PREREGISTRATION.md"
BUILDER_PATH = ROOT / "benchmarks/docking_search_v2/step11_g6_sealed_r5_builder.py"
VAULT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")


def _load_builder():
    spec = importlib.util.spec_from_file_location(
        "step11_g6_builder_test", BUILDER_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _evidence():
    assert EVIDENCE_JSON.is_file() and EVIDENCE_MD.is_file()
    return json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))


def test_preregistration_schema_temporal_and_zero_runs():
    ev = _evidence()
    doc = DOC_PATH.read_text(encoding="utf-8")
    assert ev["schema_id"] == "betelgeuze.step11_stage1_w3_g6_sealed_r5_lock1/1.0.0"
    assert ev["base_sha"] == "275e69427abb6fb401c1e25d3d39376db6dab5ec"
    assert ev["status"] == "BLOCKED"
    assert ev["locked_v1_exists"] is False
    assert ev["claim_flags"] == {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    assert ev["runs"]["docking_runs_executed"] == 0
    assert ev["runs"]["model_inferences_executed"] == 0
    assert ev["runs"]["rmsd_evaluations_executed"] == 0
    assert ev["temporal_cutoff"] == "2025-01-01T00:00:00Z"
    assert ev["temporal_cutoff"] >= "2025-01-01T00:00:00Z"
    assert "2025-01-01" in doc and "LOCK-1" in doc.upper() or "Lock-1" in doc
    assert "BLOCKED" in doc
    assert "Lock-2" in doc and "historical_holdout_reassessment" in doc
    assert "Stage 2" in doc
    # Contract funnel arithmetic and hard-min blocking.
    funnel = ev["funnel"]
    assert funnel["rcsb_search_total_entries"] == 14146
    assert funnel["structural_filter"]["candidate_entries"] == 2800
    assert funnel["structural_filter"]["struct_pass"] == 837
    assert funnel["posebusters_crystal_self_check"]["pass"] == 772
    assert ev["clean_counts"]["hard_min_required"] == 100
    assert ev["clean_counts"]["target_n"] == 150
    assert (
        max(
            ev["clean_counts"][k]
            for k in (
                "mmseqs2_default_fident_strict_after_LIT",
                "mmseqs2_seq_id_mode_shorter_after_LIT",
                "global_pairwise_verified_after_LIT",
            )
        )
        < 100
    )
    assert ev["posebusters"]["version"] == "0.3.1"
    assert ev["posebusters"]["configs"] == ["dock", "redock"]
    assert ev["posebusters"]["docking_or_inference_used"] is False


def test_builder_zero_torch_and_contract_constants(monkeypatch):
    # Import must not require or execute any Torch/model code.
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    b = _load_builder()
    assert b.BASE_COMMIT == "275e69427abb6fb401c1e25d3d39376db6dab5ec"
    assert b.TEMPORAL_CUTOFF == "2025-01-01T00:00:00Z"
    assert b.MMSEQS_RELEASE == "15-6f452"
    assert b.MMSEQS_FULL_CHAIN_IDENTITY_MAX_EXCLUSIVE == 0.30
    assert b.MMSEQS_BINDING_SITE_IDENTITY_MAX_EXCLUSIVE == 0.40
    assert b.MORGAN_RADIUS == 2 and b.MORGAN_NBITS == 2048
    assert b.MORGAN_TANIMOTO_MAX_EXCLUSIVE == 0.85
    assert b.HARD_MIN_N == 100 and b.TARGET_N == 150
    assert b.eligibility_verdict(99) == "BLOCKED_HARD_MIN_NOT_MET"
    assert b.eligibility_verdict(100) != "BLOCKED_HARD_MIN_NOT_MET"
    req = b.rcsb_search_request()
    nodes = req["query"]["nodes"]
    assert any(
        n["parameters"]["attribute"] == "rcsb_accession_info.initial_release_date"
        and n["parameters"]["value"] == "2025-01-01T00:00:00Z"
        for n in nodes
    )
    assert any(
        n["parameters"]["attribute"] == "exptl.method"
        and n["parameters"]["value"] == "X-RAY DIFFRACTION"
        for n in nodes
    )
    assert all(v is False for v in b.ALL_CLAIM_FLAGS_FALSE.values())
    assert b.ZERO_RUN_COUNTS["docking_runs_executed"] == 0
    assert "<" not in str(b.PRIOR_COHORTS) or isinstance(b.PRIOR_COHORTS, tuple)
    src = BUILDER_PATH.read_text(encoding="utf-8")
    assert "import torch" not in src


def test_zero_overlap_against_prior_manifests_and_g4_pool():
    ev = _evidence()
    assert ev["leakage"]["pdb_id_overlap_with_prior_all_and_g4_pool_count"] == 46
    assert ev["clean_candidate_pdb_ids"]
    assert all(ev["leakage"]["clean_prior_pdb_id_overlap"] == 0 for _ in [0])
    clean_ids = {x.lower() for x in ev["clean_candidate_pdb_ids"]}
    # Verify against persistent w1 G4 pool and any locally available prior manifests.
    g4 = Path("/tmp/step11_stage1/g4_exclusion_pool.json")
    if g4.is_file():
        pool = json.loads(g4.read_text(encoding="utf-8"))
        assert clean_ids.isdisjoint({x.lower() for x in pool.get("pdb_ids", [])})
    prev = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/prior_cohorts.json")
    if prev.is_file():
        d = json.loads(prev.read_text(encoding="utf-8"))
        for cohort in d["cohorts"].values():
            assert clean_ids.isdisjoint({x.lower() for x in cohort["pdb_ids_lower"]})
    # Embedded per-cohort zero overlap proof in evidence.
    for cohort, count in ev["leakage"]["clean_overlap_by_cohort"].items():
        assert count == 0, cohort


def test_locked_vault_integrity_or_skip_if_blocked_without_vault():
    ev = _evidence()
    locked = VAULT / "locked_v1"
    if not locked.exists():
        assert ev["locked_v1_exists"] is False
        assert ev["sealed_r5_manifest_sha256"] is None
        pytest.skip("locked_v1 absent as expected for BLOCKED Stage-1 hard-min failure")
    b = _load_builder()
    assert locked.is_dir()
    assert b.vault_permission_contract_ok(locked)
    manifest = VAULT / "work" / "sealed_r5_manifest.json"
    assert manifest.is_file()
    assert (
        ev["sealed_r5_manifest_sha256"]
        == __import__("hashlib").sha256(manifest.read_bytes()).hexdigest()
    )
