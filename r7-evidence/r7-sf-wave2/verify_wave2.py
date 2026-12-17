#!/usr/bin/env python3
"""Synthetic Wave 2 dry-run verification for the R7-SF external scorer bridge.

This script uses the unit-test synthetic fixtures only.  It ingests an original
candidate, a successor candidate, and a candidate with deliberately malformed
geometry, builds the shared batch, plans every candidate, accounts for the one
adapter failure, and verifies that the call guard always blocks.  It imports the
real scorer class only for lazy interface introspection and never constructs or
calls a scorer.  No CASF file is opened.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from betelgeuze_engine_v2.docking.external_candidate_ingestion import (  # noqa: E402
    ORIGINAL_POSE,
    SUCCESSOR,
    ingest_external_candidate,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (  # noqa: E402
    build_external_scoring_batch,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (  # noqa: E402
    RealScorerCallBlockedError,
    build_real_scorer_call_plan,
    dry_run_external_scorer_batch,
    request_real_scorer_call,
    verify_real_scorer_binding,
)
from tests.unit.r7_sf_fixtures import (  # noqa: E402
    METHANOL_COORDINATES,
    SHA_F,
)
from tests.unit.r7_sf_wave2_fixtures import (  # noqa: E402
    candidate_source,
    connector_binding,
    decoded_candidate,
    real_scorer_context,
    real_scorer_facts,
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    facts = real_scorer_facts()
    context = real_scorer_context()
    binding = connector_binding(context)
    checked = verify_real_scorer_binding(context, binding, facts=facts)
    assert checked == facts

    sources = {
        "original": candidate_source(
            file_name="1abc_1", sha256="9" * 64
        ),
        "successor": candidate_source(
            file_name="1abc_2", sha256="8" * 64
        ),
        "broken": candidate_source(
            file_name="1abc_3", sha256="7" * 64
        ),
    }

    original = ingest_external_candidate(
        sources["original"],
        decoder=lambda source: decoded_candidate(
            source, context, candidate_id="original-1"
        ),
        source_kind=ORIGINAL_POSE,
        context=context,
        proposal_index=0,
    )
    successor = ingest_external_candidate(
        sources["successor"],
        decoder=lambda source: decoded_candidate(
            source, context, candidate_id="successor-1"
        ),
        source_kind=SUCCESSOR,
        context=context,
        search_receipt_sha256=SHA_F,
        proposal_index=1,
    )
    broken_coordinates = tuple(
        (2.0 * x, 2.0 * y, 2.0 * z) for x, y, z in METHANOL_COORDINATES
    )
    broken = ingest_external_candidate(
        sources["broken"],
        decoder=lambda source: decoded_candidate(
            source,
            context,
            candidate_id="broken-1",
            coordinates=broken_coordinates,
        ),
        source_kind=ORIGINAL_POSE,
        context=context,
        proposal_index=2,
    )

    batch = build_external_scoring_batch(
        context, (original, successor, broken)
    )
    dry_run = dry_run_external_scorer_batch(
        batch, binding=binding, facts=facts
    )
    summary = dry_run.summary()
    assert summary == {
        "requested": 3,
        "planned": 2,
        "failed": 1,
        "call_attempted": 0,
        "real_scorer_called": 0,
    }, summary

    plan = build_real_scorer_call_plan(
        original, context=context, binding=binding, facts=facts
    )
    assert plan.real_scorer_call_approved is False
    assert plan.authorization_status == "NOT_APPROVED"
    assert plan.real_scorer_called is False
    assert plan.call_attempted is False
    try:
        request_real_scorer_call(
            original, context=context, binding=binding, facts=facts
        )
    except RealScorerCallBlockedError as exc:
        blocked = {
            "raised": True,
            "code": exc.code,
            "message": str(exc),
            "call_plan_sha256": exc.call_plan_sha256,
            "call_attempted": exc.call_attempted,
            "real_scorer_called": exc.real_scorer_called,
        }
    else:  # pragma: no cover - guard must always raise
        raise AssertionError("real scorer call guard did not raise")

    rows = dry_run.rows
    failed_rows = [
        {
            "candidate_id": row.candidate_id,
            "row_status": row.row_status,
            "error_code": row.error_code,
            "error_message": row.error_message,
        }
        for row in rows
        if row.row_status != "PLANNED"
    ]
    assert len(failed_rows) == 1
    assert failed_rows[0]["candidate_id"] == "broken-1"
    assert dry_run.cost_estimate.requested_candidate_count == len(rows)

    module_paths = [
        "betelgeuze_engine_v2/docking/external_pose_adapter.py",
        "betelgeuze_engine_v2/docking/external_scoring_context.py",
        "betelgeuze_engine_v2/docking/external_scoring_batch.py",
        "betelgeuze_engine_v2/docking/successor_score_record.py",
        "betelgeuze_engine_v2/docking/external_candidate_ingestion.py",
        "betelgeuze_engine_v2/docking/external_scorer_connector.py",
    ]
    payload = {
        "schema": "r7-sf-wave2-dry-run-verification/1.0.0",
        "purpose": "synthetic dry-run and interface verification; no scoring approval",
        "contracts": {
            "ingestion": "r7-sf-external-candidate-ingestion/1.0.0",
            "connector": "r7-sf-external-scorer-connector/1.0.0",
            "dry_run": "r7-sf-external-scorer-dry-run/1.0.0",
            "interface_facts": "r7-sf-chemistry-pose-scorer-v1-interface-facts/1.0.0",
        },
        "context": {
            "target_id": context.target_id,
            "fingerprint_sha256": context.fingerprint_sha256,
            "contract": context.contract,
        },
        "interface_facts": facts.to_dict(),
        "binding": binding.to_dict(),
        "ingestion": [
            {
                "role": "original",
                "candidate_id": original.candidate_id,
                "source_kind": original.source_kind,
                "source_sha256": sources["original"].sha256,
                "source_receipt_sha256": original.source_receipt_sha256,
                "candidate_identity_sha256": original.candidate_identity_sha256,
                "context_fingerprint_sha256": original.context_fingerprint_sha256,
            },
            {
                "role": "successor",
                "candidate_id": successor.candidate_id,
                "source_kind": successor.source_kind,
                "source_sha256": sources["successor"].sha256,
                "source_receipt_sha256": successor.source_receipt_sha256,
                "candidate_identity_sha256": successor.candidate_identity_sha256,
                "context_fingerprint_sha256": successor.context_fingerprint_sha256,
            },
            {
                "role": "broken",
                "candidate_id": broken.candidate_id,
                "source_kind": broken.source_kind,
                "source_sha256": sources["broken"].sha256,
                "source_receipt_sha256": broken.source_receipt_sha256,
                "candidate_identity_sha256": broken.candidate_identity_sha256,
                "context_fingerprint_sha256": broken.context_fingerprint_sha256,
            },
        ],
        "dry_run": dry_run.to_dict(),
        "dry_run_result_sha256": dry_run.result_sha256,
        "denominator": summary,
        "failed_rows": failed_rows,
        "call_guard": blocked,
        "call_plan": {
            "call_plan_sha256": plan.call_plan_sha256,
            "real_scorer_call_approved": plan.real_scorer_call_approved,
            "authorization_status": plan.authorization_status,
            "real_scorer_called": plan.real_scorer_called,
            "call_attempted": plan.call_attempted,
        },
        "cost_model_id": dry_run.cost_estimate.model_id,
        "safety": {
            "real_scorer_invoked": False,
            "real_receptor_or_ligand_system_loaded": False,
            "casf_file_opened": False,
            "mock_scorer_invoked": False,
            "real_scorer_module_imported_for_interface_introspection_only": True,
        },
        "not_verified": [
            "real scorer physics and score comparability",
            "real AuthenticatedDockingProblem / validity context / all-atom systems",
            "real decoder or CASF input loading",
            "production activation",
        ],
        "source_sha256": {
            path: _sha256_file(REPO_ROOT / path) for path in module_paths
        },
    }
    output = Path(__file__).resolve().with_name("dry-run-verification.json")
    output.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, sort_keys=True))
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
