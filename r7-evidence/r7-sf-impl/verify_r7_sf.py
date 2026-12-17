#!/usr/bin/env python3
"""Small synthetic verification for the R7-SF external scoring path.

Runs the R7-SF unit suite, writes its log, and emits a deterministic verification
JSON from synthetic fixtures only.  It never imports or calls NativeScorerV1 and
never reads a CASF/receptor input file.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.unit.r7_sf_fixtures import (  # noqa: E402
    SHA_F,
    mock_scorer,
    pose_input,
    scoring_context,
)

from betelgeuze_engine_v2.docking.external_pose_adapter import (  # noqa: E402
    ADAPTER_CONTRACT,
    SUCCESSOR,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (  # noqa: E402
    BATCH_CONTRACT,
    COST_MODEL_ID,
    SEAM_CONTRACT,
    build_external_scoring_batch,
    score_external_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (  # noqa: E402
    EXTERNAL_SCORING_CONTEXT_CONTRACT,
)
from betelgeuze_engine_v2.docking.successor_score_record import (  # noqa: E402
    SUCCESSOR_SCORE_RECORD_CONTRACT,
    SuccessorScoreRecord,
    SuccessorScoreRecordError,
)

HERE = Path(__file__).resolve().parent
MODULE_NAMES = (
    "external_pose_adapter.py",
    "external_scoring_context.py",
    "external_scoring_batch.py",
    "successor_score_record.py",
)
TEST_PATHS = (
    "tests/unit/test_r7_sf_adapter.py",
    "tests/unit/test_r7_sf_context.py",
    "tests/unit/test_r7_sf_batch.py",
    "tests/unit/test_r7_sf_successor_record.py",
)


def _run_tests() -> dict[str, object]:
    command = [
        sys.executable,
        "-m",
        "pytest",
        *TEST_PATHS,
        "-q",
    ]
    completed = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    output = completed.stdout + completed.stderr
    (HERE / "tests.log").write_text(
        "$ " + " ".join(command) + "\n\n" + output,
        encoding="utf-8",
    )
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return {
        "command": " ".join(command[1:]),
        "returncode": completed.returncode,
        "summary": lines[-1] if lines else "",
    }


def _source_safety() -> dict[str, object]:
    package = ROOT / "betelgeuze_engine_v2" / "docking"
    forbidden_imports: list[str] = []
    forbidden_names: list[str] = []
    for name in MODULE_NAMES:
        tree = ast.parse((package / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if "scorer" in module or "scorer" in [a.name for a in node.names]:
                    forbidden_imports.append(f"{name}: from {module}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if "scorer" in alias.name:
                        forbidden_imports.append(f"{name}: import {alias.name}")
            elif isinstance(node, ast.Name) and node.id in {
                "NativeScorerV1",
                "ChemistryPoseScorerV1",
            }:
                forbidden_names.append(f"{name}: {node.id}")
    return {
        "new_modules": list(MODULE_NAMES),
        "scorer_imports_in_new_modules": forbidden_imports,
        "real_scorer_symbol_references_in_new_modules": forbidden_names,
        "real_scorer_calls": 0,
        "casf_inputs_read": 0,
    }


def _smoke() -> dict[str, object]:
    context = scoring_context()
    original = pose_input(context, candidate_id="verify-original")
    successor = pose_input(
        context,
        candidate_id="verify-successor",
        source_kind=SUCCESSOR,
        source_receipt_sha256=SHA_F,
    )
    batch = build_external_scoring_batch(context, (original, successor))
    result = score_external_batch(batch, scorer=mock_scorer(context))
    result.assert_denominator()
    successor_row = result.rows[1]
    record = SuccessorScoreRecord.from_scoring_row(
        successor_row, target_id=context.target_id
    )
    not_scored = SuccessorScoreRecord.not_scored(
        target_id=context.target_id,
        candidate_id="verify-successor-not-scored",
        source_search_receipt_sha256=SHA_F,
        source_coordinate_evidence_sha256=successor_row.coordinate_evidence_sha256,
        context_fingerprint_sha256=context.fingerprint_sha256,
    )
    rejected_original = False
    try:
        SuccessorScoreRecord.from_scoring_row(
            result.rows[0], target_id=context.target_id
        )
    except SuccessorScoreRecordError as exc:
        rejected_original = exc.code == "ORIGINAL_SCORE_INHERITANCE"
    return {
        "context_fingerprint_sha256": context.fingerprint_sha256,
        "batch_summary": result.summary(),
        "batch_result_sha256": result.result_sha256,
        "cost_estimate": batch.estimate_cost().to_dict(),
        "scored_successor": {
            "score_status": record.score_status,
            "score": record.score,
            "original_score_inherited": record.original_score_inherited,
            "scorer_receipt_sha256": record.scorer_receipt_sha256,
            "record_sha256": record.record_sha256,
        },
        "unscored_successor": {
            "score_status": not_scored.score_status,
            "score": not_scored.score,
            "original_score_inherited": not_scored.original_score_inherited,
            "record_sha256": not_scored.record_sha256,
        },
        "original_row_rejected_by_successor_record": rejected_original,
    }


def main() -> int:
    tests = _run_tests()
    verification = {
        "schema_id": "betelgeuze.r7_sf_external_scoring_verification/1.0.0",
        "contracts": {
            "adapter": ADAPTER_CONTRACT,
            "context": EXTERNAL_SCORING_CONTEXT_CONTRACT,
            "batch": BATCH_CONTRACT,
            "scorer_seam": SEAM_CONTRACT,
            "successor_score_record": SUCCESSOR_SCORE_RECORD_CONTRACT,
            "cost_model": COST_MODEL_ID,
        },
        "tests": tests,
        "safety": _source_safety(),
        "smoke": _smoke(),
        "scope": {
            "synthetic_fixtures_only": True,
            "real_scorer_used": False,
            "production_activation": False,
            "timing_claim": False,
        },
    }
    (HERE / "verification.json").write_text(
        json.dumps(verification, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(verification["tests"], sort_keys=True))
    return int(tests["returncode"])


if __name__ == "__main__":
    raise SystemExit(main())
