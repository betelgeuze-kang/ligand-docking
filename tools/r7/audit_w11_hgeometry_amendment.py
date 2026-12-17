#!/usr/bin/env python3
"""Read-only Wave 12 amendment audit for the Wave 11 H-geometry evidence gap.

The original Wave 11 SF-1A audit remains FAIL.  This tool does not rewrite it,
does not edit the original SF-1A run, and does not add a retroactive PASS.  It
verifies that the original evidence is unchanged and that the Wave 11 audit
FAIL is preserved, then performs a separate post-hoc independent H-geometry
recalculation from the stored topology/coordinates for the amendment record.

Exit codes:
  0  PASS (original unchanged, Wave 11 FAIL preserved, recalculation recorded)
  2  invalid input (missing directory or manifest)
  3  audit failure (original evidence changed or expected FAIL not preserved)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]

ORIGINAL_RUN_DEFAULT = "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
WAVE11_AUDIT_DIR_DEFAULT = "r7-evidence/independent-review/wave11-sf1a"

ORIGINAL_MANIFEST_SHA256 = (
    "2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3"
)
WAVE11_MANIFEST_SHA256 = (
    "a08036ae3fc2cd4b03280a29b0ba55e454bb80ddefd102d0878cb3ff9b503d23"
)
WAVE11_FILE_DIGESTS = {
    "FILE-SHA.tsv": WAVE11_MANIFEST_SHA256,
    "README.md": "fb78d291effe9bd828129b12182d07d814f4c8ba67f31b88fe867da7830319ee",
    "audit.json": "e2a34851246fb92d845c9be7da3866b64d6bd8d5babacc38a88dd5d90ec3ce9b",
    "audit-stdout.json": "e2a34851246fb92d845c9be7da3866b64d6bd8d5babacc38a88dd5d90ec3ce9b",
    "audit-summary.txt": "31909c418b9e2b59713ffcd1f42bb9ce64aa3bd7b96a19c6b710615b911e5625",
    "pytest-wave11.txt": "d7253109236e278acada478da5f7c5c31f8b4c3116ef1c3c079670eda612b25b",
    "ruff-wave11.txt": "5b18764a3ac409af2bbfec2a8c1d4dd48a0c2e610932de4b08d75f5429a6fc46",
}
EXPECTED_CANDIDATES = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
EXPECTED_WARNING = "SF1BC_NO_EXPLICIT_COUNTERS"
EXPECTED_FAILURE_COUNT = 4
EXPECTED_ORIGINAL_EVALUATOR_CALLS = 104
H_GEOMETRY_CONTRACT = "hydrogen-geometry/1.0.0"
BOND_TOLERANCE = 0.10
ANGLE_TOLERANCE = 12.0
MIN_HH_CONTACT = 1.20
REFERENCE_XH = {6: 1.09, 7: 1.01, 8: 0.96, 9: 0.92, 15: 1.42, 16: 1.34, 17: 1.27}
REFERENCE_ANGLE = 109.47
AMENDMENT_CONTRACT = "r7-w11-hgeometry-evidence-amendment/1.0.0"
AUDIT_CONTRACT = "r7-w11-hgeometry-amendment-audit/1.0.0"


class InvalidInput(RuntimeError):
    """The amendment audit cannot read its required inputs."""


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_json(path: Path) -> Any:
    if not path.is_file():
        raise InvalidInput(f"required JSON file is missing: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InvalidInput(f"cannot read JSON {path}: {exc}") from exc


def _find_geometry_reports(value: Any) -> list[dict[str, Any]]:
    reports: list[dict[str, Any]] = []
    if isinstance(value, dict):
        candidate = value.get("hydrogen_geometry")
        if isinstance(candidate, dict):
            reports.append(candidate)
        if (
            value.get("contract") == H_GEOMETRY_CONTRACT
            and "accepted" in value
            and "violation_count" in value
        ):
            reports.append(value)
        for child in value.values():
            reports.extend(_find_geometry_reports(child))
    elif isinstance(value, list):
        for child in value:
            reports.extend(_find_geometry_reports(child))
    return reports


def _recompute_h_geometry(
    topology: dict[str, Any], coordinates: np.ndarray
) -> dict[str, Any]:
    atoms = topology.get("atoms", [])
    bonds = topology.get("bonds", [])
    if not isinstance(atoms, list) or not isinstance(bonds, list):
        raise InvalidInput("topology atoms/bonds must be lists")
    if not isinstance(coordinates, np.ndarray) or coordinates.shape != (len(atoms), 3):
        raise InvalidInput("coordinates shape does not match topology atom count")
    atom_count = len(atoms)
    neighbors: list[set[int]] = [set() for _ in range(atom_count)]
    bonded_pairs: set[tuple[int, int]] = set()
    for bond in bonds:
        if not isinstance(bond, dict):
            continue
        begin = bond.get("begin")
        end = bond.get("end")
        if not isinstance(begin, int) or not isinstance(end, int):
            continue
        if 0 <= begin < atom_count and 0 <= end < atom_count:
            neighbors[begin].add(end)
            neighbors[end].add(begin)
            bonded_pairs.add((min(begin, end), max(begin, end)))
    hydrogen_indices = [int(atom["index"]) for atom in atoms if atom.get("atomic_number") == 1]
    heavy_indices = [int(atom["index"]) for atom in atoms if atom.get("atomic_number") != 1]
    heavy_set = set(heavy_indices)
    violations: list[str] = []
    max_bond_deviation = 0.0
    h_children: dict[int, list[int]] = {index: [] for index in heavy_indices}
    for hydrogen in hydrogen_indices:
        adjacency = neighbors[hydrogen]
        if len(adjacency) != 1:
            violations.append(f"H{hydrogen}: expected one bond, found {len(adjacency)}")
            continue
        parent = next(iter(adjacency))
        if parent not in heavy_set:
            violations.append(f"H{hydrogen}: parent {parent} is not heavy")
            continue
        if atoms[hydrogen].get("hydrogen_parent_index") != parent:
            violations.append(f"H{hydrogen}: declared parent does not match bond")
        reference = REFERENCE_XH.get(int(atoms[parent]["atomic_number"]))
        if reference is None:
            violations.append(f"H{hydrogen}: no reference X-H length")
            continue
        distance = float(np.linalg.norm(coordinates[hydrogen] - coordinates[parent]))
        deviation = abs(distance - reference)
        max_bond_deviation = max(max_bond_deviation, deviation)
        if deviation > BOND_TOLERANCE:
            violations.append(f"H{hydrogen}: bond deviation {deviation:.4f}")
        h_children[parent].append(hydrogen)
    for heavy, children in h_children.items():
        if not 2 <= len(children) <= 4:
            continue
        for left_index in range(len(children)):
            for right_index in range(left_index + 1, len(children)):
                left = children[left_index]
                right = children[right_index]
                vector_left = coordinates[left] - coordinates[heavy]
                vector_right = coordinates[right] - coordinates[heavy]
                norm_left = float(np.linalg.norm(vector_left))
                norm_right = float(np.linalg.norm(vector_right))
                if norm_left == 0.0 or norm_right == 0.0:
                    violations.append(f"Heavy {heavy}: zero-length H vector")
                    continue
                cosine = float(
                    np.dot(vector_left, vector_right) / (norm_left * norm_right)
                )
                angle = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
                if abs(angle - REFERENCE_ANGLE) > ANGLE_TOLERANCE:
                    violations.append(f"Heavy {heavy}: H-X-H angle {angle:.3f}")
    min_hh_contact: float | None = None
    for left_index in range(len(hydrogen_indices)):
        for right_index in range(left_index + 1, len(hydrogen_indices)):
            left = hydrogen_indices[left_index]
            right = hydrogen_indices[right_index]
            if (min(left, right), max(left, right)) in bonded_pairs:
                continue
            distance = float(np.linalg.norm(coordinates[left] - coordinates[right]))
            min_hh_contact = (
                distance if min_hh_contact is None else min(min_hh_contact, distance)
            )
            if distance < MIN_HH_CONTACT:
                violations.append(f"H{left}-H{right}: contact {distance:.4f}")
    return {
        "violation_count": len(violations),
        "violations": violations,
        "hydrogen_count": len(hydrogen_indices),
        "heavy_atom_count": len(heavy_indices),
        "maximum_bond_length_deviation_angstrom": max_bond_deviation,
        "minimum_hydrogen_contact_angstrom": min_hh_contact,
        "accepted": not violations,
    }


def verify_original_run(run_dir: Path) -> dict[str, Any]:
    manifest_path = run_dir / "artifact_manifest.json"
    if not manifest_path.is_file():
        raise InvalidInput(f"original artifact manifest missing: {manifest_path}")
    manifest = _load_json(manifest_path)
    manifest_sha = _sha256_file(manifest_path)
    failures: list[dict[str, str]] = []
    if manifest_sha != ORIGINAL_MANIFEST_SHA256:
        failures.append(
            {
                "code": "ORIGINAL_MANIFEST_CHANGED",
                "message": "original SF-1A artifact_manifest.json SHA-256 differs from pin",
            }
        )
    file_digests = manifest.get("file_digests")
    if not isinstance(file_digests, dict):
        raise InvalidInput("original artifact manifest has no file_digests mapping")
    expected_files = set(file_digests) | {"artifact_manifest.json"}
    actual_files = {
        str(path.relative_to(run_dir)).replace("\\", "/")
        for path in run_dir.rglob("*")
        if path.is_file()
    }
    if actual_files != expected_files:
        failures.append(
            {
                "code": "ORIGINAL_FILE_SET_CHANGED",
                "message": "original SF-1A run file set differs from its manifest",
                "added": sorted(actual_files - expected_files),
                "removed": sorted(expected_files - actual_files),
            }
        )
    file_rows: list[dict[str, Any]] = []
    for relative in sorted(file_digests):
        path = run_dir / relative
        if not path.is_file():
            failures.append(
                {
                    "code": "ORIGINAL_FILE_MISSING",
                    "message": f"original artifact file is missing: {relative}",
                }
            )
            continue
        actual_sha = _sha256_file(path)
        expected_sha = file_digests[relative]
        if isinstance(expected_sha, dict):
            expected_sha = expected_sha.get("sha256")
        if actual_sha != expected_sha:
            failures.append(
                {
                    "code": "ORIGINAL_FILE_CHANGED",
                    "message": f"original artifact file SHA-256 differs from manifest: {relative}",
                }
            )
        file_rows.append(
            {
                "path": relative,
                "sha256": actual_sha,
                "manifest_sha256": expected_sha,
                "unchanged": actual_sha == expected_sha,
            }
        )
    result = _load_json(run_dir / "result.json")
    result_body = result.get("result", result)
    if isinstance(result_body, dict):
        if result_body.get("evaluator_calls_before") != EXPECTED_ORIGINAL_EVALUATOR_CALLS:
            failures.append(
                {
                    "code": "ORIGINAL_EVALUATOR_COUNT_CHANGED",
                    "message": "original evaluator_calls_before differs from 104",
                }
            )
        if result_body.get("evaluator_calls_after") != EXPECTED_ORIGINAL_EVALUATOR_CALLS:
            failures.append(
                {
                    "code": "ORIGINAL_EVALUATOR_COUNT_CHANGED",
                    "message": "original evaluator_calls_after differs from 104",
                }
            )
    evidence_absence: dict[str, dict[str, bool]] = {}
    recalculation: dict[str, Any] = {}
    if manifest.get("status") != "COMPLETED" or manifest.get("complete") is not True:
        failures.append(
            {
                "code": "ORIGINAL_RUN_STATUS_CHANGED",
                "message": "original SF-1A manifest status/complete changed",
            }
        )
    for candidate_id in EXPECTED_CANDIDATES:
        ligand_dir = run_dir / "ligands" / candidate_id
        record = _load_json(ligand_dir / "record.json")
        source = record.get("source_record", {})
        locations: dict[str, Any] = {
            "ligand_record": record,
            "ligand_source_record": source,
            "result_candidate_row": _candidate_row(result_body, candidate_id),
            "candidate_arrays": _load_json(
                run_dir / "candidate_arrays" / f"{candidate_id}.json"
            ),
            "progress_candidate_row": _candidate_row(
                _load_json(run_dir / "progress.json"), candidate_id
            ),
        }
        present = {
            name: bool(_find_geometry_reports(payload))
            for name, payload in locations.items()
        }
        evidence_absence[candidate_id] = present
        if any(present.values()):
            failures.append(
                {
                    "code": "ORIGINAL_EVIDENCE_ADDED",
                    "message": (
                        f"original SF-1A run now contains H-geometry evidence for "
                        f"{candidate_id} (must stay a separate amendment)"
                    ),
                    "locations": present,
                }
            )
        topology = _load_json(ligand_dir / "topology.json")
        coordinates = np.load(ligand_dir / "coordinates.npy")
        geometry = _recompute_h_geometry(topology, coordinates)
        recalculation[candidate_id] = {
            "topology_sha256": _sha256_file(ligand_dir / "topology.json"),
            "coordinates_file_sha256": _sha256_file(ligand_dir / "coordinates.npy"),
            "hydrogen_count": geometry["hydrogen_count"],
            "heavy_atom_count": geometry["heavy_atom_count"],
            "violation_count": geometry["violation_count"],
            "violations": geometry["violations"],
            "maximum_bond_length_deviation_angstrom": geometry[
                "maximum_bond_length_deviation_angstrom"
            ],
            "minimum_hydrogen_contact_angstrom": geometry[
                "minimum_hydrogen_contact_angstrom"
            ],
            "accepted": geometry["accepted"],
        }
    return {
        "run_dir": _display_path(run_dir),
        "manifest_sha256": manifest_sha,
        "manifest_pinned_sha256": ORIGINAL_MANIFEST_SHA256,
        "manifest_unchanged": manifest_sha == ORIGINAL_MANIFEST_SHA256,
        "files": file_rows,
        "files_verified": sum(1 for row in file_rows if row["unchanged"]),
        "files_total": len(file_digests),
        "failure_ledger_digest_sha256": manifest.get("failure_ledger_digest_sha256"),
        "result_sha256": manifest.get("result_sha256"),
        "result_file_sha256": manifest.get("result_file_sha256"),
        "approval_file_sha256": manifest.get("approval_file_sha256"),
        "claim_receipt_file_sha256": manifest.get("claim_receipt_file_sha256"),
        "h_geometry_evidence_locations": evidence_absence,
        "h_geometry_evidence_absent": all(
            not any(locations.values()) for locations in evidence_absence.values()
        ),
        "post_hoc_recalculation": recalculation,
        "failures": failures,
    }


def _candidate_row(payload: Any, candidate_id: str) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        return None
    for row in candidates:
        if isinstance(row, dict) and row.get("candidate_id") == candidate_id:
            return row
    return None


def verify_wave11_audit(wave11_dir: Path) -> dict[str, Any]:
    failures: list[dict[str, Any]] = []
    actual_files = {
        str(path.relative_to(wave11_dir)).replace("\\", "/")
        for path in wave11_dir.rglob("*")
        if path.is_file()
    }
    expected_files = set(WAVE11_FILE_DIGESTS)
    if actual_files != expected_files:
        failures.append(
            {
                "code": "WAVE11_FILE_SET_CHANGED",
                "message": "Wave 11 audit bundle file set changed; amendment must be separate",
                "added": sorted(actual_files - expected_files),
                "removed": sorted(expected_files - actual_files),
            }
        )
    for relative, expected_sha in sorted(WAVE11_FILE_DIGESTS.items()):
        path = wave11_dir / relative
        if not path.is_file():
            failures.append(
                {
                    "code": "WAVE11_FILE_MISSING",
                    "message": f"Wave 11 audit file missing: {relative}",
                }
            )
            continue
        actual_sha = _sha256_file(path)
        if actual_sha != expected_sha:
            failures.append(
                {
                    "code": "WAVE11_FILE_CHANGED",
                    "message": f"Wave 11 audit file changed: {relative}",
                }
            )
    audit = _load_json(wave11_dir / "audit.json")
    if audit.get("status") != "FAIL" or audit.get("exit_code") != 3:
        failures.append(
            {
                "code": "WAVE11_FAIL_NOT_PRESERVED",
                "message": "Wave 11 audit status/exit_code is no longer FAIL/3",
            }
        )
    audit_failures = audit.get("failures", [])
    missing = [
        failure
        for failure in audit_failures
        if isinstance(failure, dict)
        and failure.get("code") == "HYDROGEN_GEOMETRY_EVIDENCE_MISSING"
    ]
    if len(missing) != EXPECTED_FAILURE_COUNT:
        failures.append(
            {
                "code": "WAVE11_FAILURES_CHANGED",
                "message": "Wave 11 audit does not contain the original four H-geometry failures",
            }
        )
    for candidate_id in EXPECTED_CANDIDATES:
        if not any(
            isinstance(failure, dict)
            and failure.get("code") == "HYDROGEN_GEOMETRY_EVIDENCE_MISSING"
            and str(failure.get("message", "")).startswith(f"{candidate_id}:")
            for failure in audit_failures
        ):
            failures.append(
                {
                    "code": "WAVE11_FAILURE_CANDIDATE_MISSING",
                    "message": f"Wave 11 failure lacks candidate {candidate_id}",
                }
            )
    warnings = audit.get("warnings", [])
    if not any(
        isinstance(warning, dict) and warning.get("code") == EXPECTED_WARNING
        for warning in warnings
    ):
        failures.append(
            {
                "code": "WAVE11_WARNING_CHANGED",
                "message": "Wave 11 SF1BC_NO_EXPLICIT_COUNTERS warning is missing",
            }
        )
    return {
        "dir": _display_path(wave11_dir),
        "manifest_sha256": WAVE11_MANIFEST_SHA256,
        "files_verified": sum(
            1
            for relative in WAVE11_FILE_DIGESTS
            if (wave11_dir / relative).is_file()
            and _sha256_file(wave11_dir / relative) == WAVE11_FILE_DIGESTS[relative]
        ),
        "files_total": len(WAVE11_FILE_DIGESTS),
        "status": audit.get("status"),
        "exit_code": audit.get("exit_code"),
        "failure_codes": [
            failure.get("code") for failure in audit_failures if isinstance(failure, dict)
        ],
        "warning_codes": [
            warning.get("code") for warning in warnings if isinstance(warning, dict)
        ],
        "failures": failures,
    }


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def run_amendment(
    original_run: str | Path = ORIGINAL_RUN_DEFAULT,
    wave11_dir: str | Path = WAVE11_AUDIT_DIR_DEFAULT,
) -> dict[str, Any]:
    original_path = Path(original_run)
    if not original_path.is_absolute():
        original_path = REPO_ROOT / original_path
    wave11_path = Path(wave11_dir)
    if not wave11_path.is_absolute():
        wave11_path = REPO_ROOT / wave11_path
    if not original_path.is_dir():
        raise InvalidInput(f"original run directory is missing: {original_path}")
    if not wave11_path.is_dir():
        raise InvalidInput(f"Wave 11 audit directory is missing: {wave11_path}")
    original = verify_original_run(original_path)
    wave11 = verify_wave11_audit(wave11_path)
    failures = original["failures"] + wave11["failures"]
    recalculation_ok = all(
        metrics["violation_count"] == 0
        and metrics["accepted"] is True
        and metrics["hydrogen_count"] == 19
        and metrics["heavy_atom_count"] == 18
        for metrics in original["post_hoc_recalculation"].values()
    )
    if not recalculation_ok:
        failures.append(
            {
                "code": "H_GEOMETRY_RECALCULATION_VIOLATIONS",
                "message": "post-hoc H-geometry recalculation found violations",
            }
        )
    status = "PASS" if not failures else "FAIL"
    return {
        "audit_contract": AUDIT_CONTRACT,
        "amendment_contract": AMENDMENT_CONTRACT,
        "status": status,
        "exit_code": 0 if status == "PASS" else 3,
        "original_run": original,
        "wave11_audit": wave11,
        "post_hoc_recalculation": {
            "contract": H_GEOMETRY_CONTRACT,
            "basis": "stored SF-1A topology and coordinates only; no scorer, no CASF",
            "thresholds": {
                "bond_length_tolerance_angstrom": BOND_TOLERANCE,
                "angle_tolerance_degrees": ANGLE_TOLERANCE,
                "minimum_hydrogen_contact_angstrom": MIN_HH_CONTACT,
            },
            "candidates": original["post_hoc_recalculation"],
        },
        "policy": {
            "sf1a_rerun": False,
            "retroactive_pass": False,
            "original_evidence_modified": False,
            "original_receipt_changed": False,
            "wave11_fail_preserved": True,
            "amendment_separate_from_original": True,
        },
        "future_requirements": [
            "persist per-candidate hydrogen-geometry/1.0.0 status and verdict in SF-1A artifacts",
            "include hydrogen_count, heavy_atom_count, violation_count, accepted and metric fields",
            "persist explicit sf1b_called/sf1c_called counters (false) in result/claim evidence",
            "keep the Wave 11 FAIL evidence unchanged; any recalculation is a separate amendment",
        ],
        "failures": failures,
    }


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--original-run", default=ORIGINAL_RUN_DEFAULT)
    parser.add_argument("--wave11-dir", default=WAVE11_AUDIT_DIR_DEFAULT)
    parser.add_argument("--json-out")
    args = parser.parse_args(argv)
    try:
        report = run_amendment(args.original_run, args.wave11_dir)
    except InvalidInput as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return 2
    if args.json_out:
        out = Path(args.json_out)
        if not out.is_absolute():
            out = Path.cwd() / out
        forbidden = [
            path
            for path in (
                Path(args.original_run),
                Path(args.wave11_dir),
            )
            if out.resolve().is_relative_to(path.resolve())
        ]
        if forbidden:
            print(
                "invalid input: --json-out must not write inside original or Wave 11 evidence",
                file=sys.stderr,
            )
            return 2
        _write_json_atomic(out, report)
    print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False))
    return int(report["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
