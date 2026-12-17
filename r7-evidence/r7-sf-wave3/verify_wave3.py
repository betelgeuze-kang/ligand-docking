#!/usr/bin/env python3
"""Synthetic Wave 3 verification for the R7-SF approval-gated runner.

SF-0 is executed only with the deterministic mock seam.  SF-1 is a dry-run: the
real scorer class is inspected through reviewed interface facts, but it is never
constructed and no scorer call is attempted.  No CASF file is opened and no
scoring physics is evaluated.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from betelgeuze_engine_v2.docking.external_scorer_connector import (  # noqa: E402
    RealScorerCallBlockedError,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (  # noqa: E402
    ExternalScoringRunner,
    ScoringRunApproval,
    attempt_real_scorer_call,
)
from tests.unit.r7_sf_wave2_fixtures import (  # noqa: E402
    real_scorer_context,
    real_scorer_facts,
)
from tests.unit.r7_sf_wave3_fixtures import (  # noqa: E402
    NOW,
    batch_for,
    make_approval,
    make_binding,
    make_mock_scorer,
    synthetic_facts,
    wave3_context,
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_sf0() -> dict:
    context = wave3_context()
    facts = synthetic_facts(context)
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-0", approval_id="ev-sf0")
    scorer = make_mock_scorer(context, binding)
    runner = ExternalScoringRunner(
        context=context,
        binding=binding,
        facts=facts,
        scorer=scorer,
    )

    result = runner.run_sf0(approval, batch, now=NOW)
    summary = result.summary()
    assert summary["requested"] == 4
    assert summary["pass"] == 4
    assert summary["scored"] == 4
    assert summary["not_run"] == 0
    assert summary["call_attempted"] == 4
    assert summary["real_scorer_called"] == 0
    assert summary["denominator_preserved"] is True
    assert result.authorization_status == "APPROVED_FOR_SYNTHETIC_MOCK_ONLY"
    assert result.real_scorer_call_approved is False
    assert len(result.call_entries) == 4
    assert all(entry.status == "SUCCEEDED" for entry in result.call_entries)
    assert all(entry.real_scorer_called is False for entry in result.call_entries)
    assert all(row.call_attempted for row in result.rows)
    assert all(row.scorer_receipt_sha256 is not None for row in result.rows)

    return {
        "approval": approval.to_dict(),
        "approval_digest_sha256": approval.approval_digest_sha256,
        "binding": binding.to_dict(),
        "context": {
            "target_id": context.target_id,
            "fingerprint_sha256": context.fingerprint_sha256,
            "scorer_id": context.scorer_id,
            "scorer_version": context.scorer_version,
            "scorer_config_sha256": context.scorer_config_sha256,
        },
        "seam_contract": scorer.external_scorer_seam,
        "summary": summary,
        "authorization_status": result.authorization_status,
        "real_scorer_call_approved": result.real_scorer_call_approved,
        "result_sha256": result.result_sha256,
        "rows": [
            {
                "candidate_id": row.candidate_id,
                "source_kind": row.source_kind,
                "proposal_index": row.proposal_index,
                "row_status": row.row_status,
                "score_status": row.score_status,
                "stage": row.stage,
                "score": row.score,
                "call_ledger_id": row.call_ledger_id,
                "call_attempted": row.call_attempted,
                "scorer_receipt_sha256": row.scorer_receipt_sha256,
            }
            for row in result.rows
        ],
        "ledger_entries": [entry.to_dict() for entry in result.call_entries],
        "used_approvals": [
            consumption.to_dict() for consumption in runner.ledger.used_approvals
        ],
    }


def _run_sf1() -> dict:
    context = real_scorer_context()
    facts = real_scorer_facts()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-1", approval_id="ev-sf1")
    runner = ExternalScoringRunner(
        context=context,
        binding=binding,
        facts=facts,
    )

    result = runner.prepare_sf1(approval, batch, now=NOW)
    summary = result.summary()
    assert summary["requested"] == 4
    assert summary["planned"] == 4
    assert summary["not_run"] == 4
    assert summary["not_scored"] == 4
    assert summary["call_attempted"] == 0
    assert summary["real_scorer_called"] == 0
    assert summary["denominator_preserved"] is True
    assert result.authorization_status == "PREPARATION_ONLY"
    assert result.real_scorer_call_approved is False
    assert len(result.planned_requests) == 4
    assert result.call_entries == ()
    assert runner.ledger.entries_for_approval(
        approval.approval_digest_sha256
    ) == ()
    assert all(row.stage == "PLAN" for row in result.rows)
    assert all(row.call_attempted is False for row in result.rows)
    assert all(row.score is None for row in result.rows)

    requests = []
    for request in result.planned_requests:
        plan = request.call_plan
        assert plan.interface_module == facts.module
        assert plan.interface_qualname == facts.qualname
        assert plan.score_parameters == facts.score_parameters
        assert request.authorization_status == "NOT_APPROVED_FOR_REAL_CALL"
        assert request.real_scorer_call_approved is False
        assert request.call_attempted is False
        assert request.real_scorer_called is False
        requests.append(
            {
                "candidate_id": request.candidate_id,
                "source_kind": request.source_kind,
                "source_receipt_sha256": request.source_receipt_sha256,
                "proposal_index": request.proposal_index,
                "proposal_fingerprint_sha256": (
                    request.proposal.fingerprint_sha256
                ),
                "coordinate_fingerprint_sha256": (
                    request.proposal.coordinate_fingerprint_sha256
                ),
                "proposal_shape": list(request.proposal.coordinates.shape),
                "torsion_shape": list(request.proposal.torsion_angles.shape),
                "call_plan_sha256": plan.call_plan_sha256,
                "request_sha256": request.request_sha256,
                "authorization_status": request.authorization_status,
                "call_attempted": request.call_attempted,
                "real_scorer_called": request.real_scorer_called,
            }
        )

    try:
        attempt_real_scorer_call(result.planned_requests[0])
    except RealScorerCallBlockedError as exc:
        blocked = {
            "raised": True,
            "code": exc.code,
            "message": str(exc),
            "call_plan_sha256": exc.call_plan_sha256,
            "call_attempted": exc.call_attempted,
            "real_scorer_called": exc.real_scorer_called,
        }
    else:  # pragma: no cover - the guard must always raise
        raise AssertionError("real scorer call guard did not raise")

    return {
        "approval": approval.to_dict(),
        "approval_digest_sha256": approval.approval_digest_sha256,
        "binding": binding.to_dict(),
        "context": {
            "target_id": context.target_id,
            "fingerprint_sha256": context.fingerprint_sha256,
            "scorer_id": context.scorer_id,
            "scorer_version": context.scorer_version,
            "scorer_config_sha256": context.scorer_config_sha256,
        },
        "interface_facts": facts.to_dict(),
        "summary": summary,
        "authorization_status": result.authorization_status,
        "real_scorer_call_approved": result.real_scorer_call_approved,
        "result_sha256": result.result_sha256,
        "planned_calls": requests,
        "ledger_entries": [],
        "used_approvals": [
            consumption.to_dict() for consumption in runner.ledger.used_approvals
        ],
        "call_guard": blocked,
    }


def main() -> int:
    sf0 = _run_sf0()
    sf1 = _run_sf1()

    module_paths = [
        "betelgeuze_engine_v2/docking/external_scoring_runner.py",
        "betelgeuze_engine_v2/docking/external_target_context_contract.py",
    ]
    payload = {
        "schema": "r7-sf-wave3-runner-verification/1.0.0",
        "purpose": "approval-gated synthetic mock run and blocked SF-1 dry-run",
        "scope": {
            "sf0": "synthetic/mock, zero real scorer calls",
            "sf1": "preparation only, call guard blocked",
        },
        "contracts": {
            "runner": "r7-sf-external-scoring-runner/1.0.0",
            "approval": "r7-sf-external-scoring-run-approval/1.0.0",
            "call_ledger": "r7-sf-external-scoring-call-ledger/1.0.0",
            "receipt": "r7-sf-external-scoring-run-receipt/1.0.0",
            "request": "r7-sf-external-scoring-real-request/1.0.0",
            "report": "r7-sf-external-scoring-run-report/1.0.0",
            "target_context": "r7-sf-external-target-context/1.0.0",
        },
        "modules": {
            path: _sha256_file(REPO_ROOT / path) for path in module_paths
        },
        "boundaries": {
            "real_scorer_instantiated": False,
            "real_scorer_called": False,
            "casf_loaded": False,
            "minimization_or_docking_run": False,
            "production_activation": False,
            "physics_verified": False,
        },
        "sf0": sf0,
        "sf1": sf1,
    }

    output = Path(__file__).resolve().parent / "dry-run-verification.json"
    output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(
        "WAVE3_VERIFY_OK "
        f"sf0_pass={sf0['summary']['pass']} "
        f"sf0_real_calls={sf0['summary']['real_scorer_called']} "
        f"sf1_planned={sf1['summary']['planned']} "
        f"sf1_call_attempted={sf1['summary']['call_attempted']} "
        f"sf1_real_calls={sf1['summary']['real_scorer_called']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
