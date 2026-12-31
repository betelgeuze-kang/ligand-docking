"""Tests for Stage 2.5 W3 early-candidate independent preflight."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO / "benchmarks/docking_search_v2/step11_stage2_5_w3_early_candidates.py"
EVIDENCE_JSON = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w3/early_candidates_audit.json"
EVIDENCE_MD = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w3/early_candidates_audit.md"
ROSTER_TSV = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w3/early_candidates_293.tsv"
STAGE2_3_ROOT = Path.home() / ".betelgeuze/benchmarks/step11_stage2_protocol_v2/stage2_3_early"


def _load_module():
    name = "test_step11_stage2_5_w3_early_candidates_mod"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def mod():
    return _load_module()


def _require_cached_stage2_3():
    if not (STAGE2_3_ROOT / "analysis/overlap.json").is_file():
        pytest.skip("Stage 2.3 early metadata cache is not available")


def _require_evidence():
    if not EVIDENCE_JSON.is_file():
        pytest.skip("Stage 2.5 W3 evidence has not been generated")


def test_module_imports_cleanly_with_torch_blocked():
    code = (
        "import importlib.util, sys\n"
        "sys.modules['torch'] = None\n"
        f"spec = importlib.util.spec_from_file_location('m', {str(MODULE_PATH)!r})\n"
        "m = importlib.util.module_from_spec(spec)\n"
        "sys.modules['m'] = m\n"
        "spec.loader.exec_module(m)\n"
        "assert 'torch' not in m.__dict__\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_input_provenance_tamper_fails_closed(mod, tmp_path):
    tampered = tmp_path / "option_a_tampered.fasta"
    tampered.write_text(
        mod._OPTION_A_FASTA.read_text(encoding="utf-8") + "\n",
        encoding="utf-8",
    )
    paths = mod.EnginePaths(
        evidence_dir=tmp_path / "evidence",
        work_root=tmp_path / "work",
        option_a_fasta=tampered,
    )
    with pytest.raises(RuntimeError, match="frozen input SHA mismatch.*option_a_fasta"):
        mod.verify_inputs(paths)


def test_missing_frozen_input_fails_closed(mod, tmp_path):
    paths = mod.EnginePaths(
        evidence_dir=tmp_path / "evidence",
        work_root=tmp_path / "work",
        stage2_3_root=tmp_path / "missing_stage2_3",
    )
    with pytest.raises(RuntimeError, match="frozen input missing"):
        mod.verify_inputs(paths)


def test_global_pairwise_rule_integer_boundaries(mod):
    assert mod._global_covered(15, 50, 62, 62) is True
    assert mod._global_covered(14, 50, 62, 62) is False
    assert mod._global_covered(15, 49, 62, 62) is False
    assert mod._global_covered(15, 50, 63, 62) is False
    assert mod._global_covered(15, 50, 62, 63) is False


def test_global_pairwise_missing_or_tampered_row_fails_closed(mod, tmp_path):
    cache = tmp_path / "gp"
    q1_hash = mod.sha256_text("A" * 60)
    q2_hash = mod.sha256_text("C" * 60)
    queries = {q1_hash: "A" * 60, q2_hash: "C" * 60}
    targets = {
        mod.sha256_text("A" * 60): "A" * 60,
        mod.sha256_text("G" * 60): "G" * 60,
    }
    rows, meta = mod.run_global_pairwise_matrix(queries, targets, cache, workers=1)
    assert len(rows) == 2 and meta["rows_count"] == 2
    assert max(pair[0] for pair in rows[q1_hash]) == 60

    row_path = cache / f"{q1_hash}.row.json"
    payload = json.loads(row_path.read_text(encoding="utf-8"))
    payload["data"][0][0] = 1
    row_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(RuntimeError, match="global row ledger digest mismatch"):
        mod.run_global_pairwise_matrix(queries, targets, cache, workers=1)


def test_global_pairwise_ledger_missing_row_fails_closed(mod, tmp_path):
    cache = tmp_path / "gp_missing"
    q1_hash = mod.sha256_text("A" * 60)
    q2_hash = mod.sha256_text("C" * 60)
    queries = {q1_hash: "A" * 60, q2_hash: "C" * 60}
    targets = {
        mod.sha256_text("A" * 60): "A" * 60,
        mod.sha256_text("G" * 60): "G" * 60,
    }
    mod.run_global_pairwise_matrix(queries, targets, cache, workers=1)
    (cache / f"{q2_hash}.row.json").unlink()
    with pytest.raises(RuntimeError, match="missing global row"):
        mod.run_global_pairwise_matrix(queries, targets, cache, workers=1)


def test_short_reference_fragment_matching_is_separate(mod):
    candidate = {"q1": "CCCC" + "A" * 20 + "GG", "q2": "TTTT" + "A" * 10 + "CC"}
    refs = {"r_short": "A" * 20, "r_micro": "A" * 10}
    short_hits, micro_hits, meta = mod._short_reference_matches(candidate, refs)
    assert short_hits == {"q1": ["r_short"]}
    assert micro_hits["q1"] == ["r_micro"]
    assert micro_hits["q2"] == ["r_micro"]
    assert meta == {"short_ref_count_15_49": 1, "micro_ref_count_lt15": 1}


def test_roster_293_and_4hp7_unknown_contract(mod, tmp_path):
    from tests.unit._vault_test_fixtures import make_isolated_pre_sealing_vault

    _require_cached_stage2_3()
    paths = mod.EnginePaths(vault_root=make_isolated_pre_sealing_vault(tmp_path))
    mod.verify_inputs(paths)
    context = mod._load_candidate_universe(paths)
    assert len(context["roster"]) == 293
    assert context["roster_by_year"][2014].__len__() == 83
    assert context["roster_by_year"][2013].__len__() == 79
    assert context["roster_by_year"][2012].__len__() == 47
    assert context["roster_by_year"][2011].__len__() == 47
    assert context["roster_by_year"][2010].__len__() == 37
    assert set(context["roster"]).isdisjoint(context["baseline_ids"])
    assert set(context["roster"]).isdisjoint(context["pb_pass_ids"])
    unknown = mod.verify_4hp7_unknown(context)
    assert unknown["status"] == "UNKNOWN_NO_POLYMER_SEQUENCE"
    assert unknown["included_in_293_roster"] is False
    assert unknown["denominator_preserved"] is True


def test_w2_missing_receipt_blocks_new_criterion(mod, tmp_path):
    paths = mod.EnginePaths(
        evidence_dir=tmp_path / "evidence",
        work_root=tmp_path / "work",
        w2_stage2_5_receipt=tmp_path / "missing_w2_receipt.json",
    )
    gate = mod.build_w2_gate(paths)
    assert gate["status"] == "BLOCKED_MISSING_W2_CONTROLS_AND_POCKET_VERIFICATION"
    assert gate["receipt_present"] is False
    assert gate["new_criterion_application_authorized"] is False


def test_r41_readiness_reports_blockers(mod):
    _require_cached_stage2_3()
    paths = mod.EnginePaths(
        evidence_dir=Path("/tmp/stage2_5_w3_test_evidence"),
        work_root=Path("/tmp/stage2_5_w3_test_work"),
        w2_stage2_5_receipt=Path("/tmp/does_not_exist_w2_receipt.json"),
    )
    context = mod._load_candidate_universe(paths)
    gate = mod.build_w2_gate(paths)
    coordinate = {
        "coordinate_verification_status": "UNKNOWN_COORDINATES_NOT_CACHED",
        "new_candidates_with_local_coordinate_file_count": 0,
    }
    exposure = {"exposed_293_count": 0}
    readiness = mod.build_r41_readiness(context, gate, coordinate, exposure)
    assert readiness["r41_entry_ready"] is False
    ids = {blocker["id"] for blocker in readiness["blockers"]}
    assert "LOCK1_NOT_FROZEN_OR_SEALED" in ids
    assert "G4_TIER_A_STRICT_BLOCKED" in ids
    assert "G6_SEALED_R5_LOCK1_BLOCKED" in ids
    assert "W2_CONTROLS_AND_POCKETS_NOT_APPROVED" in ids
    assert readiness["STAGE2_TRAINING_AUTHORIZED"] is False
    assert readiness["primary_v2_2_K"] == 101


def test_evidence_under_2mib_and_non_sealing():
    _require_evidence()
    payload = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    assert EVIDENCE_JSON.stat().st_size < 2 * 1024 * 1024
    assert payload["G4_STATUS"] == "BLOCKED"
    assert payload["G6_STATUS"] == "BLOCKED"
    assert payload["STAGE2_TRAINING_AUTHORIZED"] is False
    assert payload["locked_v1_exists"] is False
    assert payload["vault_sealed"] is False
    assert all(value is False for value in payload["claim_flags"].values())
    assert payload["diagnostic_summary"]["final_new_eligible_count"] is None
    assert payload["diagnostic_summary"]["new_criterion_application_authorized"] is False
    assert payload["w2_controls_and_pockets_gate"]["new_criterion_application_authorized"] is False
    assert payload["roster"]["total"] == 293
    assert payload["unknown_4hp7_verification"]["included_in_293_roster"] is False
    assert "4HP7" not in payload["roster"]["by_year"]["2013"]
    assert payload["coordinate_audit"]["new_candidates_with_local_coordinate_file_count"] == 0
    assert payload["coordinate_audit"]["coordinate_verification_status"] == "UNKNOWN_COORDINATES_NOT_CACHED"
    assert payload["sequence_audit"]["global_pairwise"]["queries"] == 213
    assert payload["sequence_audit"]["global_pairwise"]["targets"] == 4775
    assert payload["sequence_audit"]["global_pairwise"]["pairs_evaluated"] == 1_017_075
    assert EVIDENCE_MD.is_file() and EVIDENCE_MD.stat().st_size > 500
    assert ROSTER_TSV.is_file()
    lines = ROSTER_TSV.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 294
    assert lines[0].split("\t")[0] == "pdb_id"
