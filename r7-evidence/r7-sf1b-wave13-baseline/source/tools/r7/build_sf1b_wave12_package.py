#!/usr/bin/env python3
"""Build the Wave 12 SF-1B execution-control approval package (static only).

The package is a PENDING_APPROVAL proposal for a single SF-1B prepared-artifact
reentry. It never loads CASF inputs, never constructs a scorer, and never runs
molecular preparation. It only records SHA-256 identities of the frozen source
closure and of the stored SF-1A artifact.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "r7-evidence/r7-sf1b-wave12-approval"
BASELINE = ROOT / "r7-evidence/r7-sf1b-wave12-baseline/baseline.json"
SF1A_RUN = ROOT / "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
SF1A_EVIDENCE = ROOT / "r7-evidence/r7-sf1a-1gpk-001"

SOURCE_FILES = (
    "tools/r7/run_sf1b_prepared_reentry.py",
    "tools/r7/check_sf1b_readiness.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_worker.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_molecule_artifact.py",
    "docs/r7/R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md",
    "docs/r7/R7-SF-1B-EXECUTION-REQUEST.md",
)

EVIDENCE_FILES = (
    "approval.json",
    "approval-meta.json",
    "approval-correction-check.json",
    "claim.json",
    "cli-run.log",
    "FILE-SHA.tsv",
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(name: str, payload: dict) -> None:
    (PACKAGE / name).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    PACKAGE.mkdir(parents=True, exist_ok=True)
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    baseline_files = baseline["files"]

    sources = {}
    for relative in SOURCE_FILES:
        current = ROOT / relative
        old = baseline_files.get(relative, {}).get("sha256")
        sources[relative] = {
            "current_sha256": _sha(current) if current.exists() else None,
            "baseline_sha256": old,
            "changed_since_baseline": (
                (_sha(current) if current.exists() else None) != old
            ),
        }
    _write_json(
        "source-pins.json",
        {
            "contract": "r7-sf1b-wave12-approval-source-pins/1.0.0",
            "baseline_manifest_sha256": _sha(BASELINE),
            "baseline_snapshot_note": (
                "Baseline snapshot r7-evidence/r7-sf1b-wave12-baseline was taken "
                "before Wave 12 edits; it preserves the Wave 11 source state."
            ),
            "execution_source_mode": (
                "pins refer to the current Wave 12 worktree; the baseline columns "
                "exist for diff/audit only"
            ),
            "sources": sources,
        },
    )

    manifest = json.loads((SF1A_RUN / "artifact_manifest.json").read_text("utf-8"))
    evidence_files = {}
    for name in EVIDENCE_FILES:
        path = SF1A_EVIDENCE / name
        evidence_files[name] = {
            "exists": path.exists(),
            "sha256": _sha(path) if path.exists() else None,
        }
    run_files = {}
    for name in (
        "approval.json",
        "claim_receipt.json",
        "failure_ledger.json",
        "progress.json",
        "receptor_reference.json",
        "result.json",
        "artifact_manifest.json",
    ):
        path = SF1A_RUN / name
        run_files[name] = {
            "exists": path.exists(),
            "sha256": _sha(path) if path.exists() else None,
        }
    _write_json(
        "artifact-pins.json",
        {
            "contract": "r7-sf1b-wave12-approval-artifact-pins/1.0.0",
            "sf1a_run_dir": "r7-evidence/r7-sf1a-1gpk-001/sf1a-run",
            "artifact_manifest_sha256": _sha(SF1A_RUN / "artifact_manifest.json"),
            "artifact_manifest_contract": manifest.get("contract"),
            "artifact_manifest_status": manifest.get("status"),
            "artifact_manifest_complete": manifest.get("complete"),
            "artifact_manifest_counts": manifest.get("counts"),
            "run_identity": manifest.get("run_identity"),
            "candidate_statuses": manifest.get("candidate_statuses"),
            "ligand_digests": {
                cid: info
                for cid, info in manifest.get("molecule_digests", {})
                .get("ligands", {})
                .items()
            },
            "run_files": run_files,
            "evidence_files": evidence_files,
            "no_casf_access": True,
        },
    )

    _write_json(
        "approval-request.json",
        {
            "contract": "r7-sf1b-wave12-approval-request/1.0.0",
            "status": "PENDING_APPROVAL",
            "approval_id": "r7-sf1b-1gpk-001",
            "scope": (
                "single SF-1B prepared-artifact reentry from the stored SF-1A "
                "artifact; context + candidate proposal identities + native "
                "worker dry-run payload only"
            ),
            "target_id": "1gpk",
            "candidate_ids": [
                "1gpk_159",
                "1gpk_182",
                "1gpk_194",
                "1gpk_231",
            ],
            "input_run_dir": "r7-evidence/r7-sf1a-1gpk-001/sf1a-run",
            "input_mode": "stored SF-1A artifact only; no CASF/PDB/SDF access",
            "max_reentries": 1,
            "output_path": "r7-evidence/r7-sf1b-1gpk-001/reentry.json",
            "output_must_not_exist": True,
            "command": [
                "python3",
                "tools/r7/run_sf1b_prepared_reentry.py",
                "--run-dir",
                "r7-evidence/r7-sf1a-1gpk-001/sf1a-run",
                "--out",
                "r7-evidence/r7-sf1b-1gpk-001/reentry.json",
                "--expected-target",
                "1gpk",
                "--expected-candidates",
                "1gpk_159,1gpk_182,1gpk_194,1gpk_231",
            ],
            "contracts": {
                "sf1b_context": "r7-sf1b-prepared-context/1.1.0",
                "context_conversion": "r7-sf1b-context-conversion/1.0.0",
                "proposal_binding": "r7-sf1b-prep-proposal-binding/1.0.0",
                "worker_serialization_dry_run": "r7-native-scorer-worker-request/1.0.0",
                "prepared_run_context": "r7-sf1b-prepared-run-context/1.0.0",
                "reentry_cli": "r7-sf1b-reentry/1.0.0",
            },
            "evaluator_calls_expected": 0,
            "cumulative_evaluator_calls": 104,
            "forbidden": [
                "CASF input loading",
                "SF-1A re-preparation",
                "NativeScorerV1 or ChemistryPoseScorerV1 calls",
                "minimization or docking",
                "retry or backfill",
                "production activation",
                "changes to SF-1A evidence",
            ],
            "blocking_note": (
                "SF-1B to SF-1C compatibility review is BLOCKED (11 blockers); "
                "this approval, if granted, covers SF-1B reentry only and is not "
                "an SF-1C scoring approval."
            ),
            "source_pins_file": "source-pins.json",
            "artifact_pins_file": "artifact-pins.json",
            "readiness_file": "readiness.json",
            "baseline_manifest_sha256": _sha(BASELINE),
            "readiness_status": "READY (static check, no molecular payload opened)",
        },
    )
    print("wrote approval package:", sorted(p.name for p in PACKAGE.iterdir()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
