#!/usr/bin/env python3
"""Build the Wave 13 corrected SF-1B approval package (static only).

This package supersedes the Wave 12 draft with the same approval id. It fixes
the three contract identifiers from the single registry source and separates
the baseline JSON hash from the baseline file-manifest hash. It never loads
CASF inputs, constructs a scorer, or runs molecular preparation. The Wave 12
package is read only and remains immutable.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking.r7_sf1b_contract_registry import (  # noqa: E402
    SF1B_APPROVAL_CONTRACTS,
)

PACKAGE = ROOT / "r7-evidence/r7-sf1b-wave13-approval"
BASELINE_DIR = ROOT / "r7-evidence/r7-sf1b-wave13-baseline"
BASELINE = BASELINE_DIR / "baseline.json"
BASELINE_FILE_MANIFEST = BASELINE_DIR / "FILE-SHA.tsv"
SUPERSEDED_PACKAGE = ROOT / "r7-evidence/r7-sf1b-wave12-approval"
SUPERSEDED_REQUEST = SUPERSEDED_PACKAGE / "approval-request.json"
SF1A_RUN = ROOT / "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
SF1A_EVIDENCE = ROOT / "r7-evidence/r7-sf1a-1gpk-001"
READINESS_TOOL = ROOT / "tools/r7/check_sf1b_readiness.py"

SOURCE_FILES = (
    "tools/r7/run_sf1b_prepared_reentry.py",
    "tools/r7/check_sf1b_readiness.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_contract_registry.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_worker.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_molecule_artifact.py",
    "docs/r7/R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md",
    "docs/r7/R7-SF-1B-EXECUTION-REQUEST.md",
)

VERIFICATION_FILES = (
    "tools/r7/build_sf1b_wave13_package.py",
    "tools/r7/verify_sf1b_approval_contracts.py",
    "tests/unit/test_r7_wave13_approval_correction.py",
)

EVIDENCE_FILES = (
    "approval.json",
    "approval-meta.json",
    "approval-correction-check.json",
    "claim.json",
    "cli-run.log",
    "FILE-SHA.tsv",
)

README = """# SF-1B Wave 13 승인 패키지 (PENDING_APPROVAL)

이 디렉터리는 **승인 초안**이며 승인서가 아니다. 사용자 명시 승인 전에는
SF-1B 재진입을 실행하지 않는다. 이 패키지는 Wave 12 승인 초안을 대체하는
개정판이며, Wave 12 증거 파일은 수정하지 않았다.

## Wave 12 심의 지적사항 정정

| 필드 | Wave 12 | Wave 13 (실제 구현 계약) |
| --- | --- | --- |
| `context_conversion` | `r7-sf1b-context-conversion/1.0.0` | `r7-sf1b-prepared-all-atom-conversion/1.0.0` |
| `proposal_binding` | `r7-sf1b-prep-proposal-binding/1.0.0` | `r7-sf1b-candidate-proposal-binding/1.0.0` |
| `worker_serialization_dry_run` | `r7-native-scorer-worker-request/1.0.0` | `r7-sf1b-worker-serialization-dry-run/1.0.0` |

- 모든 계약 ID는 `betelgeuze_engine_v2/docking/r7_sf1b_contract_registry.py`의
  단일 출처에서 생성한다.
- `baseline_json_sha256`은 `baseline.json`을, `baseline_file_manifest_sha256`은
  `FILE-SHA.tsv`를 각각 가리킨다.
- `approval-request.json` ↔ `readiness.json` ↔ 실제 소스 계약의 3자 대조와
  개별 변조 거절 테스트가 추가되었다.

## 파일

| 파일 | 내용 |
| --- | --- |
| `approval-request.json` | 승인 요청 본문 (`status=PENDING_APPROVAL`, `approval_id=r7-sf1b-1gpk-001`) |
| `source-pins.json` | Wave 13 현재 실행 소스 SHA와 baseline SHA 대조, 생성기·검증기·테스트 SHA |
| `baseline-pins.json` | `baseline.json`과 `FILE-SHA.tsv`의 분리된 전체 SHA |
| `artifact-pins.json` | SF-1A 산출물 SHA, manifest 계약·run_identity·후보 digests |
| `readiness.json` | `tools/r7/check_sf1b_readiness.py` 실행 결과 |
| `FILE-SHA.tsv` | 본 패키지 파일 SHA 매니페스트 |

`tools/r7/build_sf1b_wave13_package.py`는 패키지 밖에서 이 디렉터리를
생성하며, 분자 입력을 열지 않는다.
"""


def _sha_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha(path: Path) -> str:
    return _sha_bytes(path.read_bytes())


def _write_json(name: str, payload: dict) -> None:
    (PACKAGE / name).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_text(name: str, text: str) -> None:
    (PACKAGE / name).write_text(text, encoding="utf-8")


def _load_readiness() -> dict:
    spec = importlib.util.spec_from_file_location(
        "r7_wave13_readiness_builder", READINESS_TOOL
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load readiness tool")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check_sf1b_readiness()


def _write_manifest() -> None:
    rows = ["sha256\tfiles"]
    for name in sorted(
        (
            "README.md",
            "approval-request.json",
            "artifact-pins.json",
            "baseline-pins.json",
            "readiness.json",
            "source-pins.json",
        )
    ):
        rows.append(f"{_sha(PACKAGE / name)}\tr7-evidence/r7-sf1b-wave13-approval/{name}")
    _write_text("FILE-SHA.tsv", "\n".join(rows) + "\n")


def build_package(package: Path, *, replace: bool = False) -> None:
    global PACKAGE
    if package.exists():
        if not replace:
            raise FileExistsError(f"approval package already exists: {package}")
        shutil.rmtree(package)
    stage = Path(
        tempfile.mkdtemp(prefix=".wave13-approval.", dir=package.parent)
    )
    old_package = PACKAGE
    PACKAGE = stage
    try:
        _build_into(package)
        if package.exists():
            raise FileExistsError(f"approval package already exists: {package}")
        os.rename(stage, package)
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    finally:
        PACKAGE = old_package


def _build_into(package: Path) -> None:
    del package
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    baseline_files = baseline["files"]

    readiness = _load_readiness()
    if readiness.get("status") != "READY" or not readiness.get("ready"):
        raise RuntimeError(
            "readiness must be READY before building an execution approval "
            f"package: {readiness.get('status')} / {readiness.get('reasons')}"
        )
    _write_json("readiness.json", readiness)

    sources = {}
    for relative in SOURCE_FILES:
        current = ROOT / relative
        old = baseline_files.get(relative, {}).get("sha256")
        current_sha = _sha(current) if current.exists() else None
        sources[relative] = {
            "current_sha256": current_sha,
            "baseline_sha256": old,
            "changed_since_baseline": current_sha != old,
        }
    verification_tools = {}
    for relative in VERIFICATION_FILES:
        current = ROOT / relative
        verification_tools[relative] = {
            "current_sha256": _sha(current) if current.exists() else None,
        }
    missing = sorted(
        [path for path, info in sources.items() if info["current_sha256"] is None]
        + [
            path
            for path, info in verification_tools.items()
            if info["current_sha256"] is None
        ]
    )
    if missing:
        raise RuntimeError(f"source closure is incomplete: {missing}")

    _write_json(
        "source-pins.json",
        {
            "contract": "r7-sf1b-wave13-approval-source-pins/1.0.0",
            "baseline_json_sha256": _sha(BASELINE),
            "baseline_file_manifest_sha256": _sha(BASELINE_FILE_MANIFEST),
            "baseline_pins_file": "baseline-pins.json",
            "baseline_snapshot_note": (
                "Baseline snapshot r7-evidence/r7-sf1b-wave13-baseline was "
                "taken before Wave 13 edits; it preserves the Wave 12 return "
                "state without modifying Wave 12 evidence."
            ),
            "execution_source_mode": (
                "pins refer to the current Wave 13 worktree; baseline columns "
                "exist for diff/audit only"
            ),
            "sources": sources,
            "verification_tools": verification_tools,
        },
    )

    _write_json(
        "baseline-pins.json",
        {
            "contract": "r7-sf1b-wave13-baseline-pins/1.0.0",
            "baseline_json": {
                "path": "r7-evidence/r7-sf1b-wave13-baseline/baseline.json",
                "sha256": _sha(BASELINE),
                "bytes": BASELINE.stat().st_size,
            },
            "baseline_file_manifest": {
                "path": "r7-evidence/r7-sf1b-wave13-baseline/FILE-SHA.tsv",
                "sha256": _sha(BASELINE_FILE_MANIFEST),
                "bytes": BASELINE_FILE_MANIFEST.stat().st_size,
            },
            "baseline_source_file_count": len(baseline_files),
            "note": (
                "The two hashes cover different artifacts and must never be "
                "reported under the ambiguous old name baseline_manifest_sha256."
            ),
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
            "contract": "r7-sf1b-wave13-approval-artifact-pins/1.0.0",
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

    superseded_sha = _sha(SUPERSEDED_REQUEST) if SUPERSEDED_REQUEST.exists() else None
    _write_json(
        "approval-request.json",
        {
            "contract": "r7-sf1b-wave13-approval-request/1.0.0",
            "approval_revision": 2,
            "status": "PENDING_APPROVAL",
            "approval_id": "r7-sf1b-1gpk-001",
            "supersedes": {
                "package": "r7-evidence/r7-sf1b-wave12-approval",
                "approval_request_sha256": superseded_sha,
                "reason": (
                    "Wave 12 committee: three approval contract identifiers "
                    "did not match implementation; baseline SHA name was "
                    "ambiguous. Wave 12 evidence remains unchanged."
                ),
            },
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
            "contracts": dict(SF1B_APPROVAL_CONTRACTS),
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
                "SF-1C scoring or model execution",
            ],
            "blocking_note": (
                "SF-1B to SF-1C compatibility is still blocked (11 blockers). "
                "This approval, if granted, covers SF-1B reentry only and is "
                "not an SF-1C scoring approval. SF-1B execution remains HOLD "
                "and SF-1C execution remains NOT_AUTHORIZED until separately "
                "approved."
            ),
            "source_pins_file": "source-pins.json",
            "artifact_pins_file": "artifact-pins.json",
            "baseline_pins_file": "baseline-pins.json",
            "readiness_file": "readiness.json",
            "baseline_json_sha256": _sha(BASELINE),
            "baseline_file_manifest_sha256": _sha(BASELINE_FILE_MANIFEST),
            "readiness_status": (
                "READY (static check, no molecular payload opened)"
                if readiness.get("ready")
                else f"{readiness.get('status')} (must not execute)"
            ),
        },
    )
    _write_text("README.md", README)
    _write_manifest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", type=Path, default=PACKAGE)
    parser.add_argument(
        "--replace",
        action="store_true",
        help="replace an existing development copy (never use on accepted evidence)",
    )
    args = parser.parse_args(argv)
    build_package(args.package, replace=args.replace)
    print("wrote approval package:", sorted(p.name for p in args.package.iterdir()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
