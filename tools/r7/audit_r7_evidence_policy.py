#!/usr/bin/env python3
"""Independent R7 evidence archive-policy audit (read-only).

Wave 2 policy ``docs/r7/R7-EVIDENCE-ARCHIVE-POLICY.md`` says past evidence
bundles are **not re-pinned**: their manifests and outputs stay untouched even
when current source no longer matches them.  New Wave evidence bundles must
publish new manifests.  This tool checks that classification:

* ``r7-evidence/archive-status.json`` names the policy and classifies every
  historical bundle with a known status;
* every classified bundle still has a parseable, verifiable ``FILE-SHA.tsv``
  (historical drift is allowed and reported, not "fixed");
* every bundle classified ``CURRENT_VERIFIED`` still verifies (no silent drift);
* current Wave directories, when present, have a valid manifest.  A current
  Wave directory that does not exist yet is reported as *pending* unless
  ``--require-current`` is given.

The tool never writes into any evidence directory and never imports scoring or
CASF loading code.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.r7 import validate_r7_evidence as evidence_validator  # noqa: E402

POLICY_CONTRACT = "r7-independent-evidence-policy/1.0.0"
EXPECTED_POLICY = "past-evidence-not-re-pinned"
POLICY_DOC_TABLE_STATUSES = (
    "CURRENT_VERIFIED",
    "HISTORICAL_SOURCE_DRIFT",
    "HISTORICAL_REPRODUCTION_UNVERIFIED",
)
#: Wave 1 kept-immutable marker used by ``archive-status.json`` for ``r7-1b6``.
LEGACY_IMMUTABLE_STATUSES = ("CURRENT_VERIFIED_PRE_WAVE2",)
KNOWN_STATUSES = POLICY_DOC_TABLE_STATUSES + LEGACY_IMMUTABLE_STATUSES
CURRENT_WAVE_DIRS = (
    "r7-evidence/r7-1gpk-loader-w9",
    "r7-evidence/r7-1gpk-runner-w9",
    "r7-evidence/independent-review/wave9",
    "r7-evidence/r7-parallel-integration-w9",
)
MANIFEST_NAME = "FILE-SHA.tsv"


class EvidencePolicyError(ValueError):
    """Raised when the policy/status input itself cannot be audited."""


def _normalize_bundle_path(raw: str, *, where: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise EvidencePolicyError(f"{where}: bundle path must be a non-empty string")
    path = PurePosixPath(raw)
    if path.is_absolute():
        raise EvidencePolicyError(f"{where}: bundle path must be relative: {raw!r}")
    parts = path.parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise EvidencePolicyError(
            f"{where}: bundle path must not contain '.' or '..': {raw!r}"
        )
    return path.as_posix()


def _manifest_report(root: Path, bundle: str) -> dict[str, Any]:
    manifest_path = root / bundle / MANIFEST_NAME
    if not manifest_path.is_file():
        return {
            "manifest": str(manifest_path),
            "present": False,
            "ok": False,
            "status": "MISSING_MANIFEST",
            "failures": [],
            "status_counts": {},
        }
    try:
        report = evidence_validator.verify_manifest(manifest_path, root=root)
    except (evidence_validator.EvidenceValidationError, OSError, ValueError) as exc:
        return {
            "manifest": str(manifest_path),
            "present": True,
            "ok": False,
            "status": "INVALID_MANIFEST",
            "error": str(exc),
            "failures": [],
            "status_counts": {},
        }
    return {
        "manifest": str(manifest_path),
        "present": True,
        "ok": bool(report["ok"]),
        "status": report["status"],
        "failures": report["failures"],
        "status_counts": report["status_counts"],
        "checked": report["checked"],
        "ok_count": report["ok_count"],
    }


def audit_policy(
    status_path: str | Path = "r7-evidence/archive-status.json",
    *,
    root: str | Path = ".",
    current_wave_dirs: Sequence[str] = CURRENT_WAVE_DIRS,
    require_current: bool = False,
) -> dict[str, Any]:
    """Audit an archive-status file and the manifests it classifies."""
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise EvidencePolicyError(f"root is not a directory: {root_path}")
    status_file = Path(status_path)
    if not status_file.is_absolute():
        status_file = root_path / status_file
    try:
        status = json.loads(status_file.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise EvidencePolicyError(f"status file is missing: {status_file}") from exc
    except json.JSONDecodeError as exc:
        raise EvidencePolicyError(f"status file is not valid JSON: {status_file}: {exc}") from exc
    if not isinstance(status, dict):
        raise EvidencePolicyError("archive status must be a JSON object")
    bundles = status.get("bundles")
    if not isinstance(bundles, dict):
        raise EvidencePolicyError("archive status must contain a 'bundles' object")

    violations: list[dict[str, Any]] = []
    bundle_results: dict[str, Any] = {}
    if status.get("policy") != EXPECTED_POLICY:
        violations.append(
            {
                "code": "POLICY_ID_MISMATCH",
                "path": str(status_file),
                "detail": f"expected policy {EXPECTED_POLICY!r}, got {status.get('policy')!r}",
            }
        )

    for raw_bundle, entry in sorted(bundles.items()):
        try:
            bundle = _normalize_bundle_path(raw_bundle, where="archive status")
        except EvidencePolicyError as exc:
            violations.append({"code": "UNSAFE_BUNDLE_PATH", "path": raw_bundle, "detail": str(exc)})
            continue
        record = entry if isinstance(entry, dict) else {}
        bundle_status = record.get("status")
        manifest = _manifest_report(root_path, bundle)
        known = bundle_status in KNOWN_STATUSES
        if not known:
            violations.append(
                {
                    "code": "UNKNOWN_STATUS",
                    "path": bundle,
                    "detail": f"unknown archive status {bundle_status!r}",
                }
            )
        if not (root_path / bundle).is_dir():
            violations.append(
                {
                    "code": "MISSING_BUNDLE_DIRECTORY",
                    "path": bundle,
                    "detail": "archive-status names a bundle directory that does not exist",
                }
            )
        if not manifest["present"]:
            violations.append(
                {
                    "code": "MISSING_MANIFEST",
                    "path": bundle,
                    "detail": f"{bundle}/{MANIFEST_NAME} is missing",
                }
            )
        elif bundle_status == "CURRENT_VERIFIED" and not manifest["ok"]:
            violations.append(
                {
                    "code": "CURRENT_MANIFEST_DRIFT",
                    "path": bundle,
                    "detail": "bundle is classified CURRENT_VERIFIED but its manifest does not verify",
                }
            )
        if bundle_status in LEGACY_IMMUTABLE_STATUSES:
            note = "status token is outside the policy table (legacy Wave 1 immutable marker)"
        else:
            note = None
        bundle_results[bundle] = {
            "status": bundle_status,
            "known_status": known,
            "policy_table_status": bundle_status in POLICY_DOC_TABLE_STATUSES,
            "note": note,
            "manifest": manifest,
        }

    current_wave: dict[str, Any] = {}
    pending: list[str] = []
    for raw_bundle in current_wave_dirs:
        bundle = _normalize_bundle_path(raw_bundle, where="current Wave list")
        directory = root_path / bundle
        if not directory.is_dir():
            pending.append(bundle)
            if require_current:
                violations.append(
                    {
                        "code": "MISSING_CURRENT_WAVE_BUNDLE",
                        "path": bundle,
                        "detail": "current Wave bundle does not exist",
                    }
                )
            current_wave[bundle] = {"present": False, "manifest": None, "ok": None}
            continue
        manifest = _manifest_report(root_path, bundle)
        if not manifest["present"]:
            violations.append(
                {
                    "code": "MISSING_CURRENT_WAVE_MANIFEST",
                    "path": bundle,
                    "detail": f"current Wave bundle has no {MANIFEST_NAME}",
                }
            )
        elif not manifest["ok"]:
            violations.append(
                {
                    "code": "CURRENT_WAVE_MANIFEST_FAILED",
                    "path": bundle,
                    "detail": "current Wave bundle manifest does not verify",
                }
            )
        current_wave[bundle] = {"present": True, "ok": manifest["ok"], "manifest": manifest}

    return {
        "contract": POLICY_CONTRACT,
        "policy": status.get("policy"),
        "expected_policy": EXPECTED_POLICY,
        "root": str(root_path),
        "status_path": str(status_file),
        "audit_ok": not violations,
        "violations": violations,
        "bundles": bundle_results,
        "current_wave": current_wave,
        "pending_current_wave": pending,
        "require_current": bool(require_current),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--status-json",
        default="r7-evidence/archive-status.json",
        help="archive status JSON (default: r7-evidence/archive-status.json)",
    )
    parser.add_argument("--root", default=".", help="repository root (default: .)")
    parser.add_argument(
        "--require-current",
        action="store_true",
        help="treat absent current-Wave bundles as violations instead of pending",
    )
    parser.add_argument(
        "--current-wave-dir",
        action="append",
        dest="current_wave_dirs",
        help="override the current-Wave bundle list (repeatable)",
    )
    parser.add_argument("--json-out", help="write the audit report as JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        report = audit_policy(
            args.status_json,
            root=args.root,
            current_wave_dirs=(
                tuple(args.current_wave_dirs)
                if args.current_wave_dirs
                else CURRENT_WAVE_DIRS
            ),
            require_current=args.require_current,
        )
    except (EvidencePolicyError, OSError, ValueError) as exc:
        print(f"audit_r7_evidence_policy: ERROR: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["audit_ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
