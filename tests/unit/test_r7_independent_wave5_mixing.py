"""Independent Wave 5 QA: real/synthetic mixing barriers and import isolation.

Synthetic only.  No native extension, no real scorer, no CASF data.

Wave 6 contract revision (lead-approved 2026-12-15): the entry default factory
is fail-closed and the adapter owns the production factory; run-stopping
failures publish a partial result and re-raise.  See
``docs/r7/R7-INDEPENDENT-QA-WAVE6.md``.
"""

from __future__ import annotations

import ast
import copy
import subprocess
import sys
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    Sf1ContextError,
    Sf1ScoredRow,
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    PersistentScoringCallLedger,
)
from tests.unit.r7_sf_fixtures import SHA_F
from tests.unit.test_r7_independent_wave5_approval import _Harness

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKING = REPO_ROOT / "betelgeuze_engine_v2" / "docking"
ISOLATED_MODULES = (
    DOCKING / "external_real_scorer_entry.py",
    DOCKING / "external_scoring_runner.py",
    DOCKING / "external_scoring_context.py",
    DOCKING / "external_scoring_batch.py",
    DOCKING / "external_pose_adapter.py",
    DOCKING / "external_real_scorer_inputs.py",
    DOCKING / "external_scorer_connector.py",
)


def _resign(payload: dict) -> dict:
    body = {key: value for key, value in payload.items() if key != "result_sha256"}
    signed = copy.deepcopy(payload)
    signed["result_sha256"] = entry._digest(body, domain=entry.SF1_RESULT_DIGEST_DOMAIN)
    return signed


def _legit_payload(tmp_path: Path) -> dict:
    harness = _Harness(tmp_path)
    return harness.run(ledger_root=tmp_path / "mixing-ledger").to_dict()


def _partial_payload(root: Path) -> dict:
    """Load and verify the partial result published when the run stops."""
    ledger = PersistentScoringCallLedger(root)
    claim = ledger.used_approvals[0]
    loaded = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    verify_sf1_result_payload(loaded)
    return loaded


# ---------------------------------------------------------------------------
# Import isolation: no eager native import
# ---------------------------------------------------------------------------


def test_package_imports_do_not_load_native_extension():
    script = r"""
import json, sys
import betelgeuze_engine_v2.docking.external_real_scorer_entry
import betelgeuze_engine_v2.docking.external_scoring_runner
import betelgeuze_engine_v2.docking.external_scoring_context
import betelgeuze_engine_v2.docking.external_scoring_batch
import betelgeuze_engine_v2.docking.external_pose_adapter
import betelgeuze_engine_v2.docking.external_real_scorer_inputs
import betelgeuze_engine_v2.docking.external_scorer_connector
bad = sorted(
    name for name in sys.modules
    if name == "betelgeuze_engine_v2_native"
    or name.startswith("betelgeuze_engine_v2_native.")
    or name.split(".")[0] in {"rdkit", "openmm", "MDAnalysis"}
)
print(json.dumps({"forbidden": bad, "torch_loaded": "torch" in sys.modules}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    import json

    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["forbidden"] == []
    # Observation (F9, informational): the package import chain pulls in torch,
    # which is heavy but not the native extension and not a scorer call.
    assert isinstance(result["torch_loaded"], bool)


def test_entry_has_no_module_level_native_import_or_bypass():
    source = ISOLATED_MODULES[0].read_text(encoding="utf-8")
    tree = ast.parse(source)

    module_level_imports = []
    module_level_calls = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = (
                [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
            )
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module == "betelgeuze_engine_v2_native"
            ):
                pytest.fail("entry module imports the native extension at module level")
            module_level_imports.extend(names)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            module_level_calls.append(ast.unparse(node.value))
    assert not any("native" in name for name in module_level_imports)
    assert module_level_calls == []

    native_functions = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_default_scorer_factory":
            native_functions.append(node)
    assert len(native_functions) == 1
    factory_body = ast.unparse(native_functions[0])
    # Wave 6: the entry default factory is fail-closed only.  Building the real
    # scorer is owned by external_real_scorer_adapter (which carries the pins);
    # the entry itself must not reach the native extension on any path.
    assert "betelgeuze_engine_v2_native" not in factory_body
    assert "RealScorerCallBlockedError" in factory_body
    # Wave 6: the entry module carries no native-extension reference anywhere;
    # the production factory with pinned native checks lives in the adapter.
    native_occurrences = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and "betelgeuze_engine_v2_native" in node.value
    ]
    assert native_occurrences == []
    adapter_tree = ast.parse(
        (DOCKING / "external_real_scorer_adapter.py").read_text(encoding="utf-8")
    )
    assert any(
        isinstance(node, ast.FunctionDef)
        and node.name == "build_production_scorer_factory"
        for node in ast.walk(adapter_tree)
    )


# ---------------------------------------------------------------------------
# Row-level mixing contract (construction)
# ---------------------------------------------------------------------------


def _row(**overrides) -> Sf1ScoredRow:
    base = dict(
        candidate_id="original-1",
        proposal_index=0,
        source_kind="ORIGINAL_POSE",
        source_receipt_sha256=None,
        proposal_fingerprint_sha256="1" * 64,
        coordinate_evidence_sha256="2" * 64,
        context_fingerprint_sha256="3" * 64,
        score_status="NOT_SCORED",
        row_status="FAILED",
        score=None,
        score_binary64_hex=None,
        error_code="SCORER_RAISED",
        error_message="RuntimeError: synthetic",
        call_sequence=1,
        call_attempted=True,
        real_scorer_called=False,
    )
    base.update(overrides)
    return Sf1ScoredRow(**base)


def test_scored_row_cannot_carry_error_or_lack_score():
    with pytest.raises(ValueError):
        _row(score_status="SCORED", row_status="SCORED", score=None)
    with pytest.raises(ValueError):
        _row(
            score_status="SCORED",
            row_status="SCORED",
            score=1.0,
            score_binary64_hex=None,
        )
    with pytest.raises(ValueError):
        _row(
            score_status="SCORED",
            row_status="SCORED",
            score=1.0,
            score_binary64_hex="3ff0000000000000",
            error_code="SCORER_RAISED",
        )
    with pytest.raises(ValueError):
        _row(
            score_status="SCORED",
            row_status="FAILED",
            score=1.0,
            score_binary64_hex="3ff0000000000000",
        )


def test_unscored_row_cannot_carry_a_score():
    with pytest.raises(ValueError):
        _row(score=1.0)
    with pytest.raises(ValueError):
        _row(score_binary64_hex="3ff0000000000000")
    with pytest.raises(ValueError):
        _row(error_code=None)


def test_row_status_and_contract_are_closed_sets():
    with pytest.raises(ValueError):
        _row(score_status="SKIPPED")
    with pytest.raises(ValueError):
        _row(row_status="SKIPPED")
    with pytest.raises(ValueError):
        _row(contract="unknown/1")


# ---------------------------------------------------------------------------
# Published result mixing
# ---------------------------------------------------------------------------


def test_consistent_mock_result_verifies(tmp_path):
    payload = _legit_payload(tmp_path)
    verified = verify_sf1_result_payload(payload)
    assert verified["summary"]["real_scorer_called"] == 0
    assert all(row["real_scorer_called"] is False for row in verified["rows"])
    assert all(row["score_status"] == "SCORED" for row in verified["rows"])


def test_verifier_rejects_unscored_row_with_score_even_if_resigned(tmp_path):
    # F6 regression: re-signed rows are re-validated against Sf1ScoredRow.(tmp_path):
    payload = _legit_payload(tmp_path)
    mixed = copy.deepcopy(payload)
    mixed["rows"][0]["score_status"] = "NOT_SCORED"
    mixed["rows"][0]["row_status"] = "FAILED"
    mixed["rows"][0]["score"] = 1.5
    mixed["rows"][0]["error_code"] = "SCORER_RAISED"
    mixed["summary"]["scored"] = 3
    mixed["summary"]["failed"] = 1
    mixed = _resign(mixed)
    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(mixed)


def test_verifier_rejects_mixed_row_status_even_if_resigned(tmp_path):
    # F6 regression: row status/score mixing is rejected even when re-signed.(tmp_path):
    payload = _legit_payload(tmp_path)
    mixed = copy.deepcopy(payload)
    mixed["rows"][0]["score_status"] = "NOT_SCORED"
    mixed["rows"][0]["row_status"] = "FAILED"
    mixed["summary"]["scored"] = 3
    mixed["summary"]["failed"] = 1
    mixed = _resign(mixed)
    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(mixed)


def test_verifier_rejects_row_real_scorer_flag_even_if_resigned(tmp_path):
    # F6 regression: per-row real_scorer_called=true is rejected.(tmp_path):
    payload = _legit_payload(tmp_path)
    mixed = copy.deepcopy(payload)
    mixed["rows"][0]["real_scorer_called"] = True
    mixed = _resign(mixed)
    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(mixed)


def test_verifier_rejects_duplicate_candidate_rows_even_if_resigned(tmp_path):
    # F6 regression: duplicate candidate_id rows are rejected.(tmp_path):
    payload = _legit_payload(tmp_path)
    mixed = copy.deepcopy(payload)
    mixed["rows"][1] = copy.deepcopy(mixed["rows"][0])
    mixed = _resign(mixed)
    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(mixed)


# ---------------------------------------------------------------------------
# Successor results are never inherited from predecessor rows
# ---------------------------------------------------------------------------


def test_successor_failure_does_not_inherit_a_score(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "successor-ledger"

    def factory(request):
        del request
        harness.factory_calls += 1

        def scorer(pose, context):
            del context
            harness.scorer_calls += 1
            if pose.candidate_id == "successor-1":
                raise RuntimeError("synthetic successor failure")
            return entry.ScoreResult(42.0)

        return scorer

    with pytest.raises(RuntimeError, match="synthetic successor failure"):
        harness.run(ledger_root=root, scorer_factory=factory)
    # Wave 6 stops on the first failed call; successor-2 is never attempted.
    assert harness.factory_calls == 1
    assert harness.scorer_calls == 3
    partial = _partial_payload(root)
    rows = partial["rows"]
    assert [row["candidate_id"] for row in rows] == [
        "original-1",
        "original-2",
        "successor-1",
    ]
    assert [row["source_kind"] for row in rows] == [
        "ORIGINAL_POSE",
        "ORIGINAL_POSE",
        "SUCCESSOR",
    ]
    failed = rows[2]
    assert failed["score"] is None
    assert failed["score_binary64_hex"] is None
    assert failed["score_status"] == "NOT_SCORED"
    assert failed["row_status"] == "FAILED"
    assert failed["error_code"] == "SCORER_RAISED"
    assert failed["call_attempted"] is True
    assert failed["call_sequence"] == 3
    assert failed["source_receipt_sha256"] == SHA_F
    # the predecessor rows scored; the successor does not inherit either score
    assert rows[0]["score"] == 42.0
    assert rows[1]["score"] == 42.0
    assert partial["summary"]["requested_candidates"] == 4
    assert partial["summary"]["attempted"] == 3
    assert partial["summary"]["scored"] == 2
    assert partial["summary"]["failed"] == 1
    assert partial["summary"]["not_run"] == 1
    assert partial["summary"]["denominator_preserved"] is True
    assert partial["summary"]["failure_reasons"] == {"SCORER_RAISED": 1}
    assert partial["call_accounting"]["calls_started"] == 3
    assert partial["call_accounting"]["calls_completed"] == 2
    assert partial["call_accounting"]["calls_failed"] == 1


def test_successor_row_is_not_scored_and_run_stops_on_first_successor_failure(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "successor2-ledger"

    def factory(request):
        del request

        def scorer(pose, context):
            del context
            if pose.source_kind == "SUCCESSOR":
                raise RuntimeError("synthetic successor failure")
            return entry.ScoreResult(-7.25)

        return scorer

    with pytest.raises(RuntimeError):
        harness.run(ledger_root=root, scorer_factory=factory)
    partial = _partial_payload(root)
    rows = partial["rows"]
    assert [row["score"] for row in rows[:2]] == [-7.25, -7.25]
    assert [row["score"] for row in rows[2:]] == [None]
    assert [row["row_status"] for row in rows[2:]] == ["FAILED"]
    assert partial["summary"]["scored"] == 2
    assert partial["summary"]["failed"] == 1
    assert partial["summary"]["attempted"] == 3
    assert partial["summary"]["not_run"] == 1
    assert partial["summary"]["denominator_preserved"] is True
    verified = verify_sf1_result_payload(partial)
    assert [row["score"] for row in verified["rows"][2:]] == [None]


# ---------------------------------------------------------------------------
# Non-finite score never leaks into a scored row
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_score", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_score_is_accounted_as_failure(tmp_path, bad_score):
    harness = _Harness(tmp_path)
    root = tmp_path / "nan-ledger"

    def factory(request):
        del request

        def scorer(pose, context):
            del context, pose
            return entry.ScoreResult(bad_score)

        return scorer

    with pytest.raises(entry.Sf1ScorerError) as exc:
        harness.run(ledger_root=root, scorer_factory=factory)
    assert exc.value.code == "SCORER_CONTRACT_VIOLATION"
    partial = _partial_payload(root)
    assert partial["summary"]["requested_candidates"] == 4
    assert partial["summary"]["attempted"] == 1
    assert partial["summary"]["scored"] == 0
    assert partial["summary"]["failed"] == 1
    assert partial["summary"]["not_run"] == 3
    assert len(partial["rows"]) == 1
    row = partial["rows"][0]
    assert row["score"] is None
    assert row["score_status"] == "NOT_SCORED"
    assert row["row_status"] == "FAILED"
    assert row["real_scorer_called"] is False
    assert row["call_attempted"] is True


def test_boolean_or_numeric_contract_score_is_rejected(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "fake-ledger"

    def factory(request):
        del request

        def scorer(pose, context):
            del context, pose

            class FakeResult:
                score = 1.0

            return FakeResult()

        return scorer

    with pytest.raises(entry.Sf1ScorerError) as exc:
        harness.run(ledger_root=root, scorer_factory=factory)
    assert exc.value.code == "SCORE_CONTRACT_VIOLATION"
    partial = _partial_payload(root)
    assert partial["summary"]["requested_candidates"] == 4
    assert partial["summary"]["attempted"] == 1
    assert partial["summary"]["scored"] == 0
    assert partial["summary"]["failed"] == 1
    assert partial["summary"]["not_run"] == 3
    assert len(partial["rows"]) == 1
    assert partial["rows"][0]["error_code"] == "SCORE_CONTRACT_VIOLATION"
    assert partial["rows"][0]["score"] is None
    assert partial["call_accounting"]["calls_contract_violations"] == 1
