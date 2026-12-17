#!/usr/bin/env python3
"""Compute the Wave 10 SF-1A approval-pin bundle (static, read-only).

Extends the Wave 9 pin set with the artifact-store / molecule-serialization /
SF-1B reentry sources introduced by the prepared-artifact handoff, and hashes
the frozen input manifests and policy documents quoted by approval draft REV3.
This never opens CASF pickle files, never imports RDKit and never invokes a
scorer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

CONTRACT = "r7-sf1a-approval-pins-w10/1.0.0"
CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")

SOURCE_FILES = {
    "loader_source_sha256": "betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py",
    "loader_identity_source_sha256": "betelgeuze_engine_v2/docking/loader_identity.py",
    "isolated_loader_source_sha256": "betelgeuze_engine_v2/docking/isolated_pickle_loader.py",
    "provider_source_sha256": "betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py",
    "preparation_source_sha256": "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "runner_source_sha256": "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
    "preparation_worker_source_sha256": "betelgeuze_engine_v2/docking/r7_1gpk_preparation_worker.py",
    "cli_source_sha256": "tools/r7/run_sf1a_preparation.py",
    "reference_mapping_artifact_builder_sha256": (
        "tools/r7/build_sf1a_reference_mapping_artifact.py"
    ),
    "supervisor_source_sha256": (
        "betelgeuze_engine_v2/docking/scorer_resource_supervisor.py"
    ),
    "artifact_store_source_sha256": (
        "betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py"
    ),
    "molecule_artifact_source_sha256": (
        "betelgeuze_engine_v2/docking/r7_sf1a_molecule_artifact.py"
    ),
    "prepared_context_source_sha256": (
        "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py"
    ),
    "prepared_run_source_sha256": (
        "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py"
    ),
    "sf1b_reentry_cli_source_sha256": "tools/r7/run_sf1b_prepared_reentry.py",
}

POLICY_FILES = {
    "policy_document_sha256": "docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md",
    "preparation_contract_sha256": "docs/r7/R7-1GPK-PREPARATION-CONTRACT.md",
    "request_document_sha256": "docs/r7/R7-SF-1A-INPUT-PREPARATION-REQUEST.md",
    "molecule_serialization_document_sha256": (
        "docs/r7/R7-SF-1A-MOLECULE-SERIALIZATION.md"
    ),
    "artifact_store_document_sha256": "docs/r7/R7-SF-1A-ARTIFACT-STORE.md",
    "prepared_context_document_sha256": (
        "docs/r7/R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md"
    ),
    "approval_draft_document_sha256": (
        "docs/r7/R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md"
    ),
    "field_audit_document_sha256": "docs/r7/R7-SF1A-SF1B-FIELD-AUDIT.md",
    "wave10_report_document_sha256": (
        "docs/r7/R7-SF-1A-WAVE10-PREPARED-HANDOFF-REPORT.md"
    ),
}

REFERENCE_ARTIFACT = (
    "r7-evidence/r7-1gpk-loader-w9/sf1a-reference-mapping-artifact.json"
)
REFERENCE_MAPPING_ARTIFACT_SHA256 = (
    "e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e"
)

INPUT_FILES = {
    "input_manifest_sha256": "docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv",
    "input_files_sha256_tsv_sha256": "docs/r7/R7-0-INPUT-FILES.sha256.tsv",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_pins(repo_root: Path) -> dict[str, Any]:
    repo_root = Path(repo_root)
    pins: dict[str, Any] = {"contract": CONTRACT, "status": "PENDING_APPROVAL / HOLD"}
    missing: list[str] = []
    for key, rel in {**SOURCE_FILES, **POLICY_FILES, **INPUT_FILES}.items():
        path = repo_root / rel
        if path.is_file():
            pins[key] = _sha256(path)
            pins[f"{key}_path"] = rel
        else:
            pins[key] = None
            pins[f"{key}_path"] = rel
            missing.append(rel)

    frozen: dict[str, dict[str, str]] = {}
    for candidate in CANDIDATE_IDS:
        frozen[candidate] = {"candidate_id": candidate, "filename": candidate}
    pins["frozen_candidate_filenames"] = frozen
    artifact = repo_root / REFERENCE_ARTIFACT
    if artifact.is_file():
        pins["reference_mapping_artifact_file"] = REFERENCE_ARTIFACT
        pins["reference_mapping_artifact_file_sha256"] = _sha256(artifact)
        pins["reference_mapping_artifact_sha256_matches_pin"] = (
            pins["reference_mapping_artifact_file_sha256"]
            == REFERENCE_MAPPING_ARTIFACT_SHA256
        )
    else:
        pins["reference_mapping_artifact_file"] = REFERENCE_ARTIFACT
        pins["reference_mapping_artifact_file_sha256"] = None
        pins["reference_mapping_artifact_sha256_matches_pin"] = False
        missing.append(REFERENCE_ARTIFACT)
    pins["reference_identity"] = {
        "rev7_reference_mapping_sha256": (
            "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645"
        ),
        "reference_mapping_artifact_sha256": REFERENCE_MAPPING_ARTIFACT_SHA256,
        "reference_coordinates_sha256": "TBD_DEFERRED_TO_PREPARATION",
        "frame_complex_sha256": (
            "e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08"
        ),
        "frame_freeze_sha256": (
            "a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30"
        ),
    }
    pins["missing_files"] = missing
    pins["complete"] = not missing
    return pins


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=".", help="worktree root")
    parser.add_argument("--json-out", required=True)
    args = parser.parse_args(argv)
    pins = build_pins(Path(args.repo_root))
    out = Path(args.json_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(pins, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {"complete": pins["complete"], "missing_files": pins["missing_files"]}
        )
    )
    return 0 if pins["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
