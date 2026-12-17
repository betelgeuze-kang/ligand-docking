#!/usr/bin/env python3
"""Independent, read-only audit of stored R7 SF-1A preparation artifacts.

This module intentionally does not import the product preparation runner or
artifact store.  It reads only the saved output directory passed on the command
line and validates the frozen JSON/NPY contract with its own static checks.

Exit codes:
  0  PASS
  2  invalid input (missing run directory, missing/corrupt artifact_manifest.json)
  3  audit failure (manifest, hash, candidate, chemistry, geometry or binding
     invariant violated)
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

FIXED_CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
TARGET_ID = "1gpk"

MANIFEST_CONTRACT = "r7-sf1a-artifact-manifest/1.0.0"
STORE_CONTRACT = "r7-sf1a-artifact-store/1.0.0"
RUNNER_CONTRACT = "r7-sf1a-preparation-runner/1.0.0"
APPROVAL_CONTRACT = "r7-sf1a-execution-approval/1.0.0"
PREPARATION_BINDING_CONTRACT = "r7-sf1a-preparation-binding/1.0.0"
MOLECULE_ARTIFACT_CONTRACT = "r7-sf1a-molecule-artifact/1.0.0"
INPUT_PREPARATION_CONTRACT = "r7-sf1a-input-preparation/2.0.0"
REFERENCE_RECORD_CONTRACT = "r7-sf1a-reference-record/1.0.0"
RECEPTOR_FINGERPRINT_CONTRACT = "r7-sf1a-receptor-fingerprint/1.0.0"
POCKET_CONTRACT = "r7-sf1a-pocket-definition/1.0.0"
CHARGE_CONTRACT = "r7-sf1a-formal-charge/1.0.0"
CHARGE_MODEL = "formal-charge/1.0.0"
HYDROGEN_PARENT_MAP_CONTRACT = "r7-sf1a-hydrogen-parent-map/1.0.0"
HYDROGEN_GEOMETRY_CONTRACT = "hydrogen-geometry/1.0.0"
SANITIZATION_POLICY = "rdkit-sanitize-fail-closed/1.0.0"
SUPPORTED_PREPARATION_POLICIES = (
    "r7-sf1a-preserve-explicit-h/1.0.0",
    "r7-sf1a-rebuild-h-from-heavy/1.0.0",
)
EXPECTED_APPROVAL_POLICY = "r7-sf1a-preserve-explicit-h/1.0.0"

EXPECTED_ATOM_COUNT = 37
EXPECTED_HEAVY_ATOM_COUNT = 18
EXPECTED_HYDROGEN_COUNT = 19
EXPECTED_COMPOSITION = {"C": 15, "H": 19, "N": 2, "O": 1}
EXPECTED_FORMAL_CHARGE = 1
EXPECTED_REFERENCE_ATOM_COUNT = 18
EXPECTED_EVALUATOR_CALLS = 104

H_GEOMETRY_BOND_TOLERANCE = 0.10
H_GEOMETRY_ANGLE_TOLERANCE = 12.0
H_GEOMETRY_MIN_HH_CONTACT = 1.20
H_GEOMETRY_REFERENCE_XH = {6: 1.09, 7: 1.01, 8: 0.96, 9: 0.92, 15: 1.42, 16: 1.34, 17: 1.27}
H_GEOMETRY_REFERENCE_ANGLE = 109.47

ELEMENT_SYMBOLS = {
    1: "H",
    5: "B",
    6: "C",
    7: "N",
    8: "O",
    9: "F",
    14: "Si",
    15: "P",
    16: "S",
    17: "Cl",
    35: "Br",
    53: "I",
}
ALLOWED_BOND_ORDERS = {"SINGLE", "DOUBLE", "TRIPLE", "AROMATIC", "QUADRUPLE"}
GEOMETRY_REPORT_KEYS = (
    "accepted",
    "violation_count",
    "hydrogen_count",
    "heavy_atom_count",
)


class InvalidInput(Exception):
    """Raised when the caller did not pass a usable SF-1A run directory."""


def _canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")


def _digest_json(payload: Any) -> str:
    return hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _element_symbol(atomic_number: int) -> str:
    return ELEMENT_SYMBOLS.get(int(atomic_number), f"Z{int(atomic_number)}")


def _safe_child(run_dir: Path, relative: str) -> Path | None:
    try:
        candidate = (run_dir / relative).resolve()
        root = run_dir.resolve()
        if candidate == root or root not in candidate.parents:
            return None
        return candidate
    except (OSError, RuntimeError):
        return None


class Audit:
    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir.resolve()
        self.failures: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []
        self.stats: dict[str, Any] = {}
        self.manifest: dict[str, Any] = {}

    def fail(self, code: str, message: str, path: str | None = None) -> None:
        item: dict[str, Any] = {"code": code, "message": message}
        if path is not None:
            item["path"] = path
        self.failures.append(item)

    def warn(self, code: str, message: str, path: str | None = None) -> None:
        item: dict[str, Any] = {"code": code, "message": message}
        if path is not None:
            item["path"] = path
        self.warnings.append(item)

    def require(
        self,
        condition: bool,
        code: str,
        message: str,
        path: str | None = None,
    ) -> bool:
        if not condition:
            self.fail(code, message, path)
        return bool(condition)

    def report(self) -> dict[str, Any]:
        status = "PASS" if not self.failures else "FAIL"
        return {
            "tool": "tools/r7/audit_sf1a_run_artifacts.py",
            "audit_contract": "r7-wave11-independent-sf1a-audit/1.0.0",
            "run_dir": str(self.run_dir),
            "status": status,
            "exit_code": 0 if status == "PASS" else 3,
            "failures": self.failures,
            "warnings": self.warnings,
            "summary": self.stats,
        }

    def read_json(self, relative: str, code: str) -> Any | None:
        path = self.run_dir / relative
        if not path.is_file():
            self.fail(code, f"required saved artifact is missing: {relative}", relative)
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self.fail(code, f"cannot parse saved JSON {relative}: {exc}", relative)
            return None


def _audit_manifest(audit: Audit) -> dict[str, Any]:
    manifest = audit.manifest
    file_digests = manifest.get("file_digests")
    if not isinstance(file_digests, dict):
        file_digests = {}
        audit.fail("MANIFEST_FILE_DIGESTS_MISSING", "manifest file_digests is not a mapping")

    audit.require(
        manifest.get("contract") == MANIFEST_CONTRACT,
        "MANIFEST_CONTRACT",
        f"manifest contract is not {MANIFEST_CONTRACT}",
    )
    audit.require(
        manifest.get("store_contract") == STORE_CONTRACT,
        "MANIFEST_STORE_CONTRACT",
        f"manifest store_contract is not {STORE_CONTRACT}",
    )
    audit.require(
        manifest.get("complete") is True,
        "MANIFEST_INCOMPLETE",
        "artifact_manifest.json does not declare complete=true",
    )
    audit.require(
        manifest.get("status") == "COMPLETED",
        "MANIFEST_STATUS",
        "artifact_manifest.json status is not COMPLETED",
    )

    required_ids = manifest.get("required_candidate_ids")
    audit.require(
        required_ids == list(FIXED_CANDIDATE_IDS),
        "MANIFEST_REQUIRED_CANDIDATES",
        f"manifest required_candidate_ids must be exactly {list(FIXED_CANDIDATE_IDS)}",
    )
    candidates = manifest.get("candidates")
    if not isinstance(candidates, dict):
        candidates = {}
        audit.fail("MANIFEST_CANDIDATES_MISSING", "manifest candidates is not a mapping")
    audit.require(
        set(candidates) == set(FIXED_CANDIDATE_IDS),
        "MANIFEST_CANDIDATE_SET",
        f"manifest candidates must be exactly {list(FIXED_CANDIDATE_IDS)}",
    )

    statuses = manifest.get("candidate_statuses")
    if not isinstance(statuses, dict):
        audit.fail("MANIFEST_CANDIDATE_STATUSES", "manifest candidate_statuses is not a mapping")
        statuses = {}
    for candidate_id in FIXED_CANDIDATE_IDS:
        audit.require(
            statuses.get(candidate_id) == "COMPLETED",
            "MANIFEST_CANDIDATE_STATUS",
            f"{candidate_id}: manifest candidate_statuses is not COMPLETED",
        )
        entry = candidates.get(candidate_id)
        if not isinstance(entry, dict):
            audit.fail("MANIFEST_CANDIDATE_ENTRY", f"{candidate_id}: missing candidate entry")
            continue
        audit.require(
            entry.get("candidate_id") == candidate_id,
            "MANIFEST_CANDIDATE_ID",
            f"{candidate_id}: candidate entry candidate_id mismatch",
        )
        audit.require(
            entry.get("status") == "COMPLETED",
            "MANIFEST_CANDIDATE_STATUS",
            f"{candidate_id}: candidate entry status is not COMPLETED",
        )
        audit.require(
            entry.get("failure") is None,
            "MANIFEST_CANDIDATE_FAILURE",
            f"{candidate_id}: candidate entry has a failure",
        )
        audit.require(
            entry.get("failure_recorded_in_failure_ledger") is False,
            "MANIFEST_CANDIDATE_FAILURE_LEDGER",
            f"{candidate_id}: candidate reports a failure-ledger record",
        )
        audit.require(
            entry.get("artifact_directory") == f"ligands/{candidate_id}",
            "MANIFEST_CANDIDATE_DIRECTORY",
            f"{candidate_id}: candidate artifact_directory mismatch",
        )

    counts = manifest.get("counts")
    if not isinstance(counts, dict):
        audit.fail("MANIFEST_COUNTS", "manifest counts is not a mapping")
        counts = {}
    audit.require(
        counts.get("artifact_files") == len(file_digests),
        "MANIFEST_ARTIFACT_COUNT",
        "manifest counts.artifact_files does not equal the number of file_digests",
    )
    audit.require(
        counts.get("required_candidates") == len(FIXED_CANDIDATE_IDS),
        "MANIFEST_REQUIRED_COUNT",
        "manifest counts.required_candidates is not 4",
    )
    audit.require(
        counts.get("completed_candidates") == len(FIXED_CANDIDATE_IDS),
        "MANIFEST_COMPLETED_COUNT",
        "manifest counts.completed_candidates is not 4",
    )
    audit.require(
        counts.get("failed_candidates") == 0,
        "MANIFEST_FAILED_COUNT",
        "manifest counts.failed_candidates is not 0",
    )
    audit.require(
        counts.get("not_run_candidates") == 0,
        "MANIFEST_NOT_RUN_COUNT",
        "manifest counts.not_run_candidates is not 0",
    )

    artifact_files = manifest.get("artifact_files")
    if not isinstance(artifact_files, list):
        audit.fail("MANIFEST_ARTIFACT_FILES", "manifest artifact_files is not a list")
        artifact_files = []
    listed_pairs: set[tuple[str, str, int]] = set()
    for entry in artifact_files:
        if not isinstance(entry, dict):
            audit.fail("MANIFEST_ARTIFACT_FILES", "manifest artifact_files entry is not an object")
            continue
        path_value = entry.get("path")
        sha_value = entry.get("sha256")
        size_value = entry.get("size")
        if not isinstance(path_value, str) or not isinstance(sha_value, str):
            audit.fail("MANIFEST_ARTIFACT_FILES", "manifest artifact_files entry lacks path/sha256")
            continue
        listed_pairs.add((path_value, sha_value, int(size_value) if isinstance(size_value, int) else -1))
    digest_pairs = {
        (
            str(rel),
            str(meta.get("sha256")) if isinstance(meta, dict) else "",
            int(meta.get("size")) if isinstance(meta, dict) and isinstance(meta.get("size"), int) else -1,
        )
        for rel, meta in file_digests.items()
        if isinstance(meta, dict)
    }
    audit.require(
        listed_pairs == digest_pairs,
        "MANIFEST_ARTIFACT_FILES_MISMATCH",
        "manifest artifact_files does not match file_digests",
    )

    verified = 0
    for relative, meta in sorted(file_digests.items()):
        if not isinstance(relative, str) or not isinstance(meta, dict):
            audit.fail("MANIFEST_FILE_DIGESTS", "file_digests has a malformed entry")
            continue
        if relative == "artifact_manifest.json":
            audit.fail("MANIFEST_SELF_LISTED", "artifact_manifest.json must not list itself")
            continue
        safe_path = _safe_child(audit.run_dir, relative)
        if safe_path is None:
            audit.fail("UNSAFE_ARTIFACT_PATH", f"unsafe artifact path: {relative}", relative)
            continue
        declared_sha = meta.get("sha256")
        declared_size = meta.get("size")
        if not isinstance(declared_sha, str) or not isinstance(declared_size, int):
            audit.fail("MANIFEST_FILE_DIGESTS", f"file_digests entry malformed: {relative}", relative)
            continue
        if not safe_path.is_file():
            audit.fail("MISSING_ARTIFACT", f"listed artifact is missing: {relative}", relative)
            continue
        actual_sha = _sha256_file(safe_path)
        actual_size = safe_path.stat().st_size
        if actual_sha != declared_sha or actual_size != declared_size:
            audit.fail(
                "MANIFEST_FILE_SHA_MISMATCH",
                f"listed artifact digest/size mismatch: {relative}",
                relative,
            )
        else:
            verified += 1
    audit.stats["artifact_files_listed"] = len(file_digests)
    audit.stats["artifact_files_verified"] = verified

    # Required layout files must be listed, not merely present.
    required_paths = [
        "approval.json",
        "claim_receipt.json",
        "failure_ledger.json",
        "result.json",
        "receptor/topology.json",
        "receptor/record.json",
        "receptor/coordinates.npy",
        "reference/topology.json",
        "reference/record.json",
        "reference/coordinates.npy",
    ]
    for candidate_id in FIXED_CANDIDATE_IDS:
        required_paths.extend(
            f"ligands/{candidate_id}/{name}"
            for name in ("topology.json", "record.json", "coordinates.npy")
        )
    for relative in required_paths:
        audit.require(
            relative in file_digests,
            "ARTIFACT_NOT_LISTED",
            f"required layout file is not listed in the manifest: {relative}",
            relative,
        )

    for field, relative in (
        ("approval_file_sha256", "approval.json"),
        ("result_file_sha256", "result.json"),
        ("claim_receipt_file_sha256", "claim_receipt.json"),
        ("failure_ledger_file_sha256", "failure_ledger.json"),
    ):
        meta = file_digests.get(relative)
        declared = meta.get("sha256") if isinstance(meta, dict) else None
        actual = _sha256_file(audit.run_dir / relative) if (audit.run_dir / relative).is_file() else None
        audit.require(
            isinstance(declared, str) and declared == actual and manifest.get(field) == declared,
            "MANIFEST_FIELD_DIGEST",
            f"manifest {field} does not match the saved {relative} digest",
            relative,
        )

    # Unexpected files inside the fixed artifact directories are not allowed;
    # extra run-level files (for example reviewer notes) only produce a warning.
    expected_inside = {
        "receptor": {"topology.json", "record.json", "coordinates.npy"},
        "reference": {"topology.json", "record.json", "coordinates.npy"},
    }
    for candidate_id in FIXED_CANDIDATE_IDS:
        expected_inside[f"ligands/{candidate_id}"] = {
            "topology.json",
            "record.json",
            "coordinates.npy",
        }
    for directory, expected_names in expected_inside.items():
        directory_path = audit.run_dir / directory
        if not directory_path.is_dir():
            continue
        actual_names = {path.name for path in directory_path.iterdir() if path.is_file()}
        extra = sorted(actual_names - expected_names)
        if extra:
            audit.fail(
                "UNEXPECTED_ARTIFACT_FILE",
                f"unexpected file(s) inside {directory}: {extra}",
                directory,
            )

    all_actual = {
        path.relative_to(audit.run_dir).as_posix()
        for path in audit.run_dir.rglob("*")
        if path.is_file()
    }
    all_actual.discard("artifact_manifest.json")
    unexpected = sorted(all_actual - set(file_digests))
    if unexpected:
        audit.warn(
            "UNLISTED_RUN_FILE",
            f"files present but not listed in the manifest: {unexpected}",
        )

    return file_digests


def _audit_approval(audit: Audit, approval: Any, claim: Any) -> None:
    if not isinstance(approval, dict):
        audit.fail("APPROVAL_MISSING", "approval.json is not an object")
        return
    audit.require(
        approval.get("contract") == APPROVAL_CONTRACT,
        "APPROVAL_CONTRACT",
        f"approval contract is not {APPROVAL_CONTRACT}",
    )
    audit.require(
        approval.get("status") == "APPROVED",
        "APPROVAL_STATUS",
        "approval status is not APPROVED",
    )
    audit.require(
        approval.get("target_id") == TARGET_ID,
        "APPROVAL_TARGET",
        f"approval target_id is not {TARGET_ID}",
    )
    audit.require(
        approval.get("candidate_ids") == list(FIXED_CANDIDATE_IDS),
        "APPROVAL_CANDIDATES",
        "approval candidate_ids are not the fixed four candidates",
    )
    audit.require(
        approval.get("preparation_policy") == EXPECTED_APPROVAL_POLICY,
        "APPROVAL_POLICY",
        "approval preparation_policy is not the pinned preserve-explicit-H policy",
    )
    audit.require(
        approval.get("preparation_policy") in SUPPORTED_PREPARATION_POLICIES,
        "APPROVAL_POLICY_SUPPORTED",
        "approval preparation_policy is unsupported",
    )
    audit.require(
        approval.get("evaluator_calls_allowed") == 0,
        "APPROVAL_EVALUATOR_ALLOWED",
        "approval must allow zero evaluator calls",
    )
    audit.require(
        approval.get("evaluator_global_calls_before") == EXPECTED_EVALUATOR_CALLS,
        "APPROVAL_EVALUATOR_BEFORE",
        f"approval evaluator_global_calls_before must be {EXPECTED_EVALUATOR_CALLS}",
    )
    for map_name in ("casf_file_sha256_by_candidate", "rev7_mapping_sha256_by_candidate"):
        mapping = approval.get(map_name)
        if not isinstance(mapping, dict):
            audit.fail("APPROVAL_PIN_MAP", f"approval {map_name} is not a mapping")
            continue
        audit.require(
            set(mapping) == set(FIXED_CANDIDATE_IDS),
            "APPROVAL_PIN_MAP",
            f"approval {map_name} does not have the fixed candidate set",
        )
        for candidate_id, value in mapping.items():
            audit.require(
                isinstance(value, str) and bool(value),
                "APPROVAL_PIN_VALUE",
                f"approval {map_name}[{candidate_id}] is empty",
            )

    approval_sha = _digest_json(approval)
    audit.stats["approval_sha256"] = approval_sha
    run_identity = audit.manifest.get("run_identity")
    if isinstance(run_identity, dict):
        audit.require(
            run_identity.get("approval_sha256") == approval_sha,
            "APPROVAL_SHA",
            "manifest run_identity.approval_sha256 does not match approval.json",
        )
        audit.require(
            run_identity.get("approval_id") == approval.get("approval_id"),
            "APPROVAL_ID",
            "manifest run_identity.approval_id does not match approval.json",
        )
        audit.require(
            run_identity.get("approval_nonce") == approval.get("approval_nonce"),
            "APPROVAL_NONCE",
            "manifest run_identity.approval_nonce does not match approval.json",
        )
        audit.require(
            run_identity.get("target_id") == TARGET_ID,
            "APPROVAL_RUN_TARGET",
            "manifest run_identity.target_id is not 1gpk",
        )
        audit.require(
            run_identity.get("candidate_ids") == list(FIXED_CANDIDATE_IDS),
            "APPROVAL_RUN_CANDIDATES",
            "manifest run_identity.candidate_ids do not match the fixed four candidates",
        )
        audit.require(
            run_identity.get("preparation_policy") == approval.get("preparation_policy"),
            "APPROVAL_RUN_POLICY",
            "manifest run_identity.preparation_policy drifts from approval.json",
        )
    else:
        audit.fail("MANIFEST_RUN_IDENTITY", "manifest run_identity is not a mapping")

    if not isinstance(claim, dict):
        audit.fail("CLAIM_MISSING", "claim_receipt.json is not an object")
        return
    audit.require(
        claim.get("approval_id") == approval.get("approval_id"),
        "CLAIM_APPROVAL_ID",
        "claim receipt approval_id does not match approval.json",
    )
    audit.require(
        claim.get("approval_nonce") == approval.get("approval_nonce"),
        "CLAIM_APPROVAL_NONCE",
        "claim receipt approval_nonce does not match approval.json",
    )
    audit.require(
        claim.get("approval_sha256") == approval_sha,
        "CLAIM_APPROVAL_SHA",
        "claim receipt approval_sha256 does not match approval.json",
    )
    audit.require(
        claim.get("claim_path") == approval.get("claim_path"),
        "CLAIM_PATH",
        "claim receipt claim_path does not match approval.json",
    )
    expected_claim_sha = _digest_json(
        {
            "contract": RUNNER_CONTRACT,
            "kind": "single-use-claim",
            "approval_id": approval.get("approval_id"),
            "approval_sha256": approval_sha,
            "approval_nonce": approval.get("approval_nonce"),
            "consumed": True,
        }
    )
    audit.require(
        claim.get("claim_sha256") == expected_claim_sha,
        "CLAIM_SHA",
        "claim receipt claim_sha256 does not match its canonical payload",
    )
    if isinstance(run_identity, dict):
        audit.require(
            run_identity.get("claim_sha256") == expected_claim_sha,
            "MANIFEST_CLAIM_SHA",
            "manifest run_identity.claim_sha256 does not match the claim receipt",
        )
    audit.stats["claim_sha256"] = expected_claim_sha


def _residue_identity_digest(record: dict[str, Any], topology: dict[str, Any]) -> str:
    atoms = []
    for atom in topology.get("atoms", []):
        residue = atom.get("residue_identity")
        if residue is not None:
            atoms.append({"index": atom.get("index"), **residue})
    return _digest_json(
        {
            "contract": record.get("contract"),
            "molecule_kind": record.get("molecule_kind"),
            "atoms": atoms,
        }
    )


def _coordinates_digest(array: np.ndarray) -> str:
    contiguous = np.ascontiguousarray(array, dtype=np.float64).astype("<f8", copy=False)
    return hashlib.sha256(contiguous.tobytes(order="C")).hexdigest()


def _record_charge_digest(formal_charges: list[int]) -> str:
    values = [int(value) for value in formal_charges]
    return _digest_json(
        {
            "contract": MOLECULE_ARTIFACT_CONTRACT,
            "formal_charges": values,
            "total_formal_charge": sum(values),
        }
    )


def _source_charge_digest(formal_charges: list[int]) -> str:
    values = [int(value) for value in formal_charges]
    return _digest_json(
        {
            "contract": CHARGE_CONTRACT,
            "charge_model": CHARGE_MODEL,
            "formal_charges": values,
            "total_formal_charge": sum(values),
        }
    )


def _identity_digest(record: dict[str, Any]) -> str:
    digests = record.get("digests") if isinstance(record.get("digests"), dict) else {}
    return _digest_json(
        {
            "contract": record.get("contract"),
            "molecule_kind": record.get("molecule_kind"),
            "id": record.get("id"),
            "atom_count": record.get("atom_count"),
            "bond_count": record.get("bond_count"),
            "heavy_atom_count": record.get("heavy_atom_count"),
            "explicit_hydrogen_count": record.get("explicit_hydrogen_count"),
            "topology_sha256": digests.get("topology_sha256"),
            "coordinates_sha256": digests.get("coordinates_sha256"),
            "charge_sha256": digests.get("charge_sha256"),
            "residue_identity_sha256": digests.get("residue_identity_sha256"),
        }
    )


def _load_coordinates(audit: Audit, relative: str) -> np.ndarray | None:
    path = audit.run_dir / relative
    if not path.is_file():
        return None
    try:
        array = np.load(path, allow_pickle=False)
    except (OSError, ValueError) as exc:
        audit.fail("COORDINATES_UNREADABLE", f"cannot load {relative}: {exc}", relative)
        return None
    if array.dtype != np.dtype(np.float64):
        audit.fail(
            "COORDINATES_DTYPE",
            f"{relative}: dtype is {array.dtype}, expected float64",
            relative,
        )
    if array.ndim != 2 or array.shape[1] != 3:
        audit.fail("COORDINATES_SHAPE", f"{relative}: shape is {array.shape}, expected (N, 3)", relative)
        return None
    if not bool(np.isfinite(array).all()):
        audit.fail("COORDINATES_NONFINITE", f"{relative}: coordinates contain NaN/Inf", relative)
    return array


def _validate_topology_bonds(
    audit: Audit, topology: dict[str, Any], label: str
) -> list[tuple[int, int]]:
    atoms = topology.get("atoms")
    bonds = topology.get("bonds")
    if not isinstance(atoms, list) or not isinstance(bonds, list):
        audit.fail("TOPOLOGY_STRUCTURE", f"{label}: atoms/bonds are not lists")
        return []
    atom_count = len(atoms)
    audit.require(
        topology.get("atom_count") == atom_count,
        "TOPOLOGY_ATOM_COUNT",
        f"{label}: topology atom_count does not match atoms",
    )
    audit.require(
        topology.get("bond_count") == len(bonds),
        "TOPOLOGY_BOND_COUNT",
        f"{label}: topology bond_count does not match bonds",
    )
    seen_pairs: set[tuple[int, int]] = set()
    adjacency: list[list[int]] = [[] for _ in range(atom_count)]
    for atom_index, atom in enumerate(atoms):
        if not isinstance(atom, dict):
            audit.fail("TOPOLOGY_ATOM_STRUCTURE", f"{label}: atom {atom_index} is not an object")
            continue
        audit.require(
            atom.get("index") == atom_index,
            "TOPOLOGY_ATOM_INDEX",
            f"{label}: atom index {atom.get('index')} is not {atom_index}",
        )
        audit.require(
            isinstance(atom.get("atomic_number"), int),
            "TOPOLOGY_ATOM_ELEMENT",
            f"{label}: atom {atom_index} has no integer atomic_number",
        )
        audit.require(
            isinstance(atom.get("formal_charge"), int),
            "TOPOLOGY_ATOM_CHARGE",
            f"{label}: atom {atom_index} has no integer formal_charge",
        )
        hybridization = atom.get("hybridization")
        audit.require(
            isinstance(hybridization, str) and bool(hybridization),
            "TOPOLOGY_ATOM_HYBRIDIZATION",
            f"{label}: atom {atom_index} has no hybridization policy value",
        )
    for bond_index, bond in enumerate(bonds):
        if not isinstance(bond, dict):
            audit.fail("TOPOLOGY_BOND_STRUCTURE", f"{label}: bond {bond_index} is not an object")
            continue
        begin = bond.get("begin")
        end = bond.get("end")
        if not isinstance(begin, int) or not isinstance(end, int):
            audit.fail("TOPOLOGY_BOND_INDICES", f"{label}: bond {bond_index} has non-integer indices")
            continue
        if not (0 <= begin < atom_count and 0 <= end < atom_count) or begin == end:
            audit.fail(
                "TOPOLOGY_BOND_INDICES",
                f"{label}: bond {bond_index} has invalid atom indices ({begin}, {end})",
            )
            continue
        pair = (min(begin, end), max(begin, end))
        if pair in seen_pairs:
            audit.fail("TOPOLOGY_DUPLICATE_BOND", f"{label}: duplicate bond {pair}")
        seen_pairs.add(pair)
        audit.require(
            bond.get("order") in ALLOWED_BOND_ORDERS,
            "TOPOLOGY_BOND_ORDER",
            f"{label}: bond {bond_index} has unexpected order {bond.get('order')!r}",
        )
        adjacency[begin].append(end)
        adjacency[end].append(begin)
    return adjacency


def _recompute_h_geometry(
    topology: dict[str, Any], coordinates: np.ndarray
) -> dict[str, Any]:
    atoms = topology.get("atoms", [])
    bonds = topology.get("bonds", [])
    n_atoms = len(atoms)
    neighbors: list[set[int]] = [set() for _ in range(n_atoms)]
    bonded_pairs: set[tuple[int, int]] = set()
    for bond in bonds:
        if not isinstance(bond, dict):
            continue
        begin = bond.get("begin")
        end = bond.get("end")
        if not isinstance(begin, int) or not isinstance(end, int):
            continue
        if 0 <= begin < n_atoms and 0 <= end < n_atoms:
            neighbors[begin].add(end)
            neighbors[end].add(begin)
            bonded_pairs.add((min(begin, end), max(begin, end)))

    h_indices = [int(a["index"]) for a in atoms if a.get("atomic_number") == 1]
    heavy_indices = [int(a["index"]) for a in atoms if a.get("atomic_number") != 1]
    heavy_set = set(heavy_indices)
    violations: list[str] = []
    max_bond_deviation = 0.0
    h_children: dict[int, list[int]] = {idx: [] for idx in heavy_indices}

    for hydrogen in h_indices:
        adjacency = neighbors[hydrogen] if hydrogen < len(neighbors) else set()
        if len(adjacency) != 1:
            violations.append(f"H{hydrogen}: expected exactly one bond, found {len(adjacency)}")
            continue
        parent = next(iter(adjacency))
        if parent not in heavy_set:
            violations.append(f"H{hydrogen}: parent {parent} is not a heavy atom")
            continue
        declared_parent = atoms[hydrogen].get("hydrogen_parent_index")
        if declared_parent != parent:
            violations.append(
                f"H{hydrogen}: declared parent {declared_parent} != bonded parent {parent}"
            )
        reference = H_GEOMETRY_REFERENCE_XH.get(int(atoms[parent]["atomic_number"]))
        if reference is None:
            violations.append(
                f"H{hydrogen}: no reference X-H length for parent atomic number "
                f"{atoms[parent]['atomic_number']}"
            )
            continue
        distance = float(np.linalg.norm(coordinates[hydrogen] - coordinates[parent]))
        deviation = abs(distance - reference)
        max_bond_deviation = max(max_bond_deviation, deviation)
        if deviation > H_GEOMETRY_BOND_TOLERANCE:
            violations.append(
                f"H{hydrogen}: X-H length {distance:.4f} deviates from {reference:.2f} "
                f"by {deviation:.4f}"
            )
        h_children[parent].append(hydrogen)

    for heavy, children in h_children.items():
        if len(children) < 2 or len(children) > 4:
            continue
        for left_index in range(len(children)):
            for right_index in range(left_index + 1, len(children)):
                left = children[left_index]
                right = children[right_index]
                v1 = coordinates[left] - coordinates[heavy]
                v2 = coordinates[right] - coordinates[heavy]
                norm1 = float(np.linalg.norm(v1))
                norm2 = float(np.linalg.norm(v2))
                if norm1 == 0.0 or norm2 == 0.0:
                    violations.append(f"Heavy {heavy}: zero-length H vector")
                    continue
                cosine = float(np.dot(v1, v2) / (norm1 * norm2))
                angle = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
                if abs(angle - H_GEOMETRY_REFERENCE_ANGLE) > H_GEOMETRY_ANGLE_TOLERANCE:
                    violations.append(
                        f"Heavy {heavy}: H-X-H angle {angle:.3f} deviates from "
                        f"{H_GEOMETRY_REFERENCE_ANGLE}"
                    )

    min_hh_contact: float | None = None
    for left_index in range(len(h_indices)):
        for right_index in range(left_index + 1, len(h_indices)):
            left = h_indices[left_index]
            right = h_indices[right_index]
            if (min(left, right), max(left, right)) in bonded_pairs:
                continue
            distance = float(np.linalg.norm(coordinates[left] - coordinates[right]))
            min_hh_contact = distance if min_hh_contact is None else min(min_hh_contact, distance)
            if distance < H_GEOMETRY_MIN_HH_CONTACT:
                violations.append(
                    f"H{left}-H{right}: nonbonded contact {distance:.4f} < "
                    f"{H_GEOMETRY_MIN_HH_CONTACT:.2f}"
                )

    return {
        "violations": violations,
        "violation_count": len(violations),
        "hydrogen_count": len(h_indices),
        "heavy_atom_count": len(heavy_indices),
        "maximum_bond_length_deviation_angstrom": max_bond_deviation,
        "minimum_hydrogen_contact_angstrom": min_hh_contact,
        "accepted": not violations,
    }


def _find_geometry_reports(value: Any) -> list[dict[str, Any]]:
    reports: list[dict[str, Any]] = []
    if isinstance(value, dict):
        candidate = value.get("hydrogen_geometry")
        if isinstance(candidate, dict):
            reports.append(candidate)
        if (
            value.get("contract") == HYDROGEN_GEOMETRY_CONTRACT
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


def _audit_molecule_artifact(
    audit: Audit,
    relative_dir: str,
    *,
    molecule_kind: str,
    expected_id: str | None,
    file_digests: dict[str, Any],
) -> dict[str, Any] | None:
    label = relative_dir
    topology_relative = f"{relative_dir}/topology.json"
    record_relative = f"{relative_dir}/record.json"
    coordinates_relative = f"{relative_dir}/coordinates.npy"

    topology = audit.read_json(topology_relative, "ARTIFACT_JSON_INVALID")
    record = audit.read_json(record_relative, "ARTIFACT_JSON_INVALID")
    coordinates = _load_coordinates(audit, coordinates_relative)
    if not isinstance(topology, dict) or not isinstance(record, dict) or coordinates is None:
        return None
    if topology.get("molecule_kind") != molecule_kind:
        audit.fail(
            "ARTIFACT_KIND",
            f"{label}: topology molecule_kind is {topology.get('molecule_kind')!r}",
            topology_relative,
        )
    if record.get("molecule_kind") != molecule_kind:
        audit.fail(
            "ARTIFACT_KIND",
            f"{label}: record molecule_kind is {record.get('molecule_kind')!r}",
            record_relative,
        )
    audit.require(
        topology.get("contract") == MOLECULE_ARTIFACT_CONTRACT,
        "ARTIFACT_TOPOLOGY_CONTRACT",
        f"{label}: topology contract is not {MOLECULE_ARTIFACT_CONTRACT}",
        topology_relative,
    )
    audit.require(
        record.get("contract") == MOLECULE_ARTIFACT_CONTRACT,
        "ARTIFACT_RECORD_CONTRACT",
        f"{label}: record contract is not {MOLECULE_ARTIFACT_CONTRACT}",
        record_relative,
    )
    if expected_id is not None:
        audit.require(
            record.get("id") == expected_id,
            "ARTIFACT_ID",
            f"{label}: record id {record.get('id')!r} is not {expected_id!r}",
            record_relative,
        )

    atoms = topology.get("atoms")
    if not isinstance(atoms, list):
        return None
    atom_count = len(atoms)
    audit.require(
        topology.get("atom_count") == atom_count and record.get("atom_count") == atom_count,
        "ARTIFACT_ATOM_COUNT",
        f"{label}: atom counts do not agree with topology atoms",
    )
    audit.require(
        coordinates.shape == (atom_count, 3),
        "COORDINATES_ATOM_COUNT",
        f"{label}: coordinates shape {coordinates.shape} does not match {atom_count} atoms",
        coordinates_relative,
    )
    bond_count = len(topology.get("bonds", [])) if isinstance(topology.get("bonds"), list) else -1
    audit.require(
        topology.get("bond_count") == bond_count and record.get("bond_count") == bond_count,
        "ARTIFACT_BOND_COUNT",
        f"{label}: bond counts do not agree with topology bonds",
    )

    adjacency = _validate_topology_bonds(audit, topology, label)

    elements = [_element_symbol(atom.get("atomic_number") if isinstance(atom, dict) else -1) for atom in atoms]
    heavy_indices = [
        index for index, atom in enumerate(atoms) if isinstance(atom, dict) and atom.get("atomic_number") != 1
    ]
    hydrogen_indices = [
        index for index, atom in enumerate(atoms) if isinstance(atom, dict) and atom.get("atomic_number") == 1
    ]
    audit.require(
        record.get("heavy_atom_count") == len(heavy_indices),
        "ARTIFACT_HEAVY_COUNT",
        f"{label}: record heavy_atom_count does not match topology",
    )
    audit.require(
        record.get("explicit_hydrogen_count") == len(hydrogen_indices),
        "ARTIFACT_HYDROGEN_COUNT",
        f"{label}: record explicit_hydrogen_count does not match topology",
    )

    digests = record.get("digests")
    if not isinstance(digests, dict):
        audit.fail("ARTIFACT_DIGESTS", f"{label}: record digests is not a mapping", record_relative)
        digests = {}
    topology_sha = _sha256_file(audit.run_dir / topology_relative) if (audit.run_dir / topology_relative).is_file() else None
    coordinates_sha = _sha256_file(audit.run_dir / coordinates_relative) if (audit.run_dir / coordinates_relative).is_file() else None
    audit.require(
        digests.get("topology_sha256") == topology_sha,
        "ARTIFACT_TOPOLOGY_SHA",
        f"{label}: record topology digest does not match topology.json",
        record_relative,
    )
    audit.require(
        digests.get("coordinates_sha256") == _coordinates_digest(coordinates),
        "ARTIFACT_COORDINATES_SHA",
        f"{label}: record coordinates digest does not match the float64 coordinate bytes",
        record_relative,
    )
    formal_charges = [int(atom.get("formal_charge", 0)) for atom in atoms if isinstance(atom, dict)]
    audit.require(
        digests.get("charge_sha256") == _record_charge_digest(formal_charges),
        "ARTIFACT_CHARGE_SHA",
        f"{label}: record charge digest does not match topology formal charges",
        record_relative,
    )
    audit.require(
        digests.get("residue_identity_sha256") == _residue_identity_digest(record, topology),
        "ARTIFACT_RESIDUE_SHA",
        f"{label}: record residue-identity digest does not match topology",
        record_relative,
    )
    audit.require(
        digests.get("identity_sha256") == _identity_digest(record),
        "ARTIFACT_IDENTITY_SHA",
        f"{label}: record identity digest does not match record fields",
        record_relative,
    )

    source = record.get("source_record")
    if not isinstance(source, dict):
        audit.fail("SOURCE_RECORD_MISSING", f"{label}: record source_record is not an object", record_relative)
        source = {}
    audit.require(
        record.get("source_record_sha256") == _digest_json(source),
        "SOURCE_RECORD_SHA",
        f"{label}: record source_record_sha256 is inconsistent",
        record_relative,
    )
    units = record.get("units")
    expected_units = {
        "coordinates_dtype": "float64",
        "coordinates_order": "C",
        "coordinates_shape": [atom_count, 3],
        "length": "angstrom",
    }
    audit.require(
        units == expected_units,
        "ARTIFACT_UNITS",
        f"{label}: record units metadata does not match the coordinates contract",
        record_relative,
    )

    return {
        "label": label,
        "topology": topology,
        "record": record,
        "coordinates": coordinates,
        "source": source,
        "elements": elements,
        "heavy_indices": heavy_indices,
        "hydrogen_indices": hydrogen_indices,
        "adjacency": adjacency,
        "atom_count": atom_count,
        "bond_count": bond_count,
        "topology_relative": topology_relative,
        "record_relative": record_relative,
        "coordinates_relative": coordinates_relative,
        "topology_sha": topology_sha,
        "coordinates_sha": coordinates_sha,
    }


def _audit_receptor_source(audit: Audit, receptor: dict[str, Any]) -> None:
    source = receptor["source"]
    label = "receptor"
    audit.require(
        source.get("contract") == INPUT_PREPARATION_CONTRACT,
        "RECEPTOR_SOURCE_CONTRACT",
        f"{label}: source contract is not {INPUT_PREPARATION_CONTRACT}",
    )
    audit.require(
        source.get("target_id") == TARGET_ID,
        "RECEPTOR_TARGET",
        f"{label}: source target_id is not {TARGET_ID}",
    )
    audit.require(
        source.get("sanitization_policy") == SANITIZATION_POLICY,
        "RECEPTOR_SANITIZATION",
        f"{label}: sanitization_policy is not {SANITIZATION_POLICY}",
    )
    indices = source.get("pocket_atom_indices")
    pocket_ok = isinstance(indices, list) and all(
        isinstance(index, int) and not isinstance(index, bool) for index in indices
    )
    if not pocket_ok:
        audit.fail("RECEPTOR_POCKET_INDICES", f"{label}: pocket_atom_indices is not an integer list")
        indices = []
    audit.require(
        len(indices) == len(set(indices)) and indices == sorted(indices),
        "RECEPTOR_POCKET_INDICES",
        f"{label}: pocket_atom_indices must be unique and sorted",
    )
    audit.require(
        all(0 <= index < receptor["atom_count"] for index in indices),
        "RECEPTOR_POCKET_INDICES",
        f"{label}: pocket_atom_indices out of range",
    )
    audit.require(
        source.get("pocket_universe") == "ATOM",
        "RECEPTOR_POCKET_UNIVERSE",
        f"{label}: pocket_universe is not ATOM",
    )
    audit.require(
        source.get("pocket_atom_count") == len(indices),
        "RECEPTOR_POCKET_COUNT",
        f"{label}: pocket_atom_count does not match pocket_atom_indices",
    )
    audit.require(
        source.get("receptor_atom_count") == receptor["atom_count"],
        "RECEPTOR_ATOM_COUNT",
        f"{label}: receptor_atom_count does not match topology",
    )
    audit.require(
        source.get("receptor_heavy_atom_count") == len(receptor["heavy_indices"]),
        "RECEPTOR_HEAVY_COUNT",
        f"{label}: receptor_heavy_atom_count does not match topology",
    )
    audit.require(
        source.get("receptor_atom_order") == receptor["elements"],
        "RECEPTOR_ATOM_ORDER",
        f"{label}: receptor_atom_order does not match topology",
    )
    expected_counts = sorted(
        [[symbol, receptor["elements"].count(symbol)] for symbol in set(receptor["elements"])]
    )
    audit.require(
        source.get("receptor_element_counts") == expected_counts,
        "RECEPTOR_ELEMENT_COUNTS",
        f"{label}: receptor_element_counts does not match topology",
    )
    audit.require(
        isinstance(source.get("receptor_topology_sha256"), str)
        and bool(source.get("receptor_topology_sha256")),
        "RECEPTOR_TOPOLOGY_PIN",
        f"{label}: receptor_topology_sha256 is missing",
    )
    audit.require(
        isinstance(source.get("receptor_coordinates_sha256"), str)
        and bool(source.get("receptor_coordinates_sha256")),
        "RECEPTOR_COORDINATES_PIN",
        f"{label}: receptor_coordinates_sha256 is missing",
    )
    expected_system_sha = _digest_json(
        {
            "contract": RECEPTOR_FINGERPRINT_CONTRACT,
            "target_id": source.get("target_id"),
            "receptor_topology_sha256": source.get("receptor_topology_sha256"),
            "receptor_coordinates_sha256": source.get("receptor_coordinates_sha256"),
            "receptor_atom_count": source.get("receptor_atom_count"),
            "receptor_heavy_atom_count": source.get("receptor_heavy_atom_count"),
        }
    )
    audit.require(
        source.get("receptor_system_sha256") == expected_system_sha,
        "RECEPTOR_SYSTEM_SHA",
        f"{label}: receptor_system_sha256 does not match its canonical payload",
    )
    expected_pocket_sha = _digest_json(
        {
            "contract": POCKET_CONTRACT,
            "target_id": source.get("target_id"),
            "pocket_universe": source.get("pocket_universe"),
            "pocket_atom_indices": indices,
            "receptor_system_sha256": source.get("receptor_system_sha256"),
        }
    )
    audit.require(
        source.get("pocket_definition_sha256") == expected_pocket_sha,
        "RECEPTOR_POCKET_SHA",
        f"{label}: pocket_definition_sha256 does not match its canonical payload",
    )


def _audit_reference_source(audit: Audit, reference: dict[str, Any], approval: dict[str, Any]) -> None:
    source = reference["source"]
    label = "reference"
    audit.require(
        source.get("contract") == REFERENCE_RECORD_CONTRACT,
        "REFERENCE_SOURCE_CONTRACT",
        f"{label}: source contract is not {REFERENCE_RECORD_CONTRACT}",
    )
    record = source.get("record")
    if not isinstance(record, dict):
        audit.fail("REFERENCE_FRAME_RECORD", f"{label}: source record is not an object")
        record = {}
    audit.require(
        record.get("target_id") == TARGET_ID,
        "REFERENCE_TARGET",
        f"{label}: frame target_id is not {TARGET_ID}",
    )
    audit.require(
        record.get("coordinate_frame") == "CARTESIAN_FROZEN_COMPLEX",
        "REFERENCE_FRAME",
        f"{label}: coordinate_frame is not CARTESIAN_FROZEN_COMPLEX",
    )
    audit.require(
        record.get("frame_evidence_contract") == "r7-1b6-frame-evidence/1.0.0",
        "REFERENCE_FRAME_EVIDENCE",
        f"{label}: frame_evidence_contract mismatch",
    )
    audit.require(
        record.get("frame_complex_sha256") == approval.get("frame_complex_sha256"),
        "REFERENCE_FRAME_COMPLEX_SHA",
        f"{label}: frame_complex_sha256 does not match approval",
    )
    audit.require(
        record.get("frame_freeze_sha256") == approval.get("frame_freeze_sha256"),
        "REFERENCE_FRAME_FREEZE_SHA",
        f"{label}: frame_freeze_sha256 does not match approval",
    )
    audit.require(
        record.get("mapping_sha256") == approval.get("reference_mapping_sha256"),
        "REFERENCE_MAPPING_SHA",
        f"{label}: mapping_sha256 does not match approval",
    )
    audit.require(
        record.get("ligand_key") == reference["record"].get("id"),
        "REFERENCE_LIGAND_KEY",
        f"{label}: ligand_key does not match the reference record id",
    )
    audit.require(
        record.get("atom_count") == EXPECTED_REFERENCE_ATOM_COUNT,
        "REFERENCE_ATOM_COUNT",
        f"{label}: reference atom_count is not {EXPECTED_REFERENCE_ATOM_COUNT}",
    )
    audit.require(
        source.get("reference_atom_count") == reference["atom_count"],
        "REFERENCE_SOURCE_COUNT",
        f"{label}: reference_atom_count does not match topology",
    )
    audit.require(
        source.get("reference_atom_order") == reference["elements"],
        "REFERENCE_ATOM_ORDER",
        f"{label}: reference_atom_order does not match topology",
    )
    audit.require(
        isinstance(source.get("reference_coordinate_sha256"), str)
        and bool(source.get("reference_coordinate_sha256")),
        "REFERENCE_COORDINATE_PIN",
        f"{label}: reference_coordinate_sha256 is missing",
    )


def _iter_key_values(value: Any, path: str = ""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield path, key, child
            yield from _iter_key_values(child, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _iter_key_values(child, f"{path}[{index}]")


def _audit_sf1b_calls(audit: Audit, documents: dict[str, Any]) -> None:
    explicit: list[tuple[str, Any]] = []
    markers: list[str] = []
    for name, document in documents.items():
        for key_path, key, value in _iter_key_values(document, name):
            lowered = str(key).lower()
            if lowered in {"sf1b_called", "sf1c_called", "sf1b_invoked", "sf1c_invoked"}:
                explicit.append((f"{key_path}.{key}", value))
            if "r7-sf1b" in str(value).lower() or "r7-sf1c" in str(value).lower():
                markers.append(f"{key_path}.{key}={value!r}")
    for key_path, value in explicit:
        audit.require(
            value in (False, 0, None),
            "SF1BC_CALLED",
            f"{key_path} indicates an SF-1B/C call: {value!r}",
        )
    for marker in markers:
        audit.fail("SF1BC_CONTRACT_MARKER", f"SF-1B/C contract marker in saved output: {marker}")
    if not explicit and not markers:
        audit.warn(
            "SF1BC_NO_EXPLICIT_COUNTERS",
            "no explicit sf1b_called/sf1c_called fields found; reliance on scorer_called=false "
            "and unchanged evaluator counters",
        )
    audit.stats["sf1b_called"] = 0
    audit.stats["sf1c_called"] = 0


def _audit_sf1bc_call_counters(audit: Audit, documents: dict[str, Any]) -> list[Any]:
    values: list[Any] = []
    for document in documents.values():
        for _key_path, key, value in _iter_key_values(document):
            lowered = str(key).lower()
            if lowered in {"sf1b_called", "sf1c_called", "sf1b_invoked", "sf1c_invoked"}:
                values.append(value)
    return values


def _audit_candidate_arrays(
    audit: Audit,
    candidate_id: str,
    artifact: dict[str, Any],
    result_row: dict[str, Any],
    approval: dict[str, Any],
    source: dict[str, Any],
) -> bool:
    relative = f"candidate_arrays/{candidate_id}.json"
    path = audit.run_dir / relative
    if not path.is_file():
        return False
    payload = audit.read_json(relative, "CANDIDATE_ARRAY_INVALID")
    if not isinstance(payload, dict):
        return False
    label = relative
    audit.require(
        payload.get("contract") == RUNNER_CONTRACT,
        "CANDIDATE_ARRAY_CONTRACT",
        f"{label}: contract is not {RUNNER_CONTRACT}",
        relative,
    )
    audit.require(
        payload.get("kind") == "candidate-coordinate-evidence",
        "CANDIDATE_ARRAY_KIND",
        f"{label}: kind is not candidate-coordinate-evidence",
        relative,
    )
    audit.require(
        payload.get("candidate_id") == candidate_id,
        "CANDIDATE_ARRAY_ID",
        f"{label}: candidate_id mismatch",
        relative,
    )
    audit.require(
        payload.get("preparation_policy") == approval.get("preparation_policy"),
        "CANDIDATE_ARRAY_POLICY",
        f"{label}: preparation_policy drifts from approval",
        relative,
    )
    audit.require(
        payload.get("casf_file_sha256") == source.get("casf_file_sha256"),
        "CANDIDATE_ARRAY_CASF_PIN",
        f"{label}: casf_file_sha256 drifts from the candidate record",
        relative,
    )
    audit.require(
        payload.get("rev7_mapping_sha256") == source.get("rev7_mapping_sha256"),
        "CANDIDATE_ARRAY_REV7_PIN",
        f"{label}: rev7_mapping_sha256 drifts from the candidate record",
        relative,
    )
    audit.require(
        payload.get("prepared_ligand_sha256") == source.get("source_record_sha256")
        or payload.get("prepared_ligand_sha256") == _digest_json(source),
        "CANDIDATE_ARRAY_PREPARED_LIGAND",
        f"{label}: prepared_ligand_sha256 does not match source_record_sha256",
        relative,
    )
    audit.require(
        payload.get("prepared_ligand_sha256") == artifact["record"].get("source_record_sha256"),
        "CANDIDATE_ARRAY_PREPARED_LIGAND_RECORD",
        f"{label}: prepared_ligand_sha256 does not match the record binding",
        relative,
    )
    for key, expected in (
        ("raw_coordinate_sha256", source.get("source_coordinate_sha256")),
        ("prepared_coordinate_sha256", source.get("prepared_coordinate_sha256")),
    ):
        audit.require(
            payload.get(key) == expected,
            "CANDIDATE_ARRAY_COORDINATE_PIN",
            f"{label}: {key} does not match the candidate source record",
            relative,
        )
    audit.require(
        payload.get("prepared_atom_order") == source.get("atom_order"),
        "CANDIDATE_ARRAY_ATOM_ORDER",
        f"{label}: prepared_atom_order does not match the source atom order",
        relative,
    )
    audit.require(
        payload.get("raw_atom_order") == source.get("source_atom_order"),
        "CANDIDATE_ARRAY_ATOM_ORDER",
        f"{label}: raw_atom_order does not match the source atom order",
        relative,
    )
    audit.require(
        payload.get("heavy_atom_indices") == source.get("heavy_atom_indices"),
        "CANDIDATE_ARRAY_HEAVY_INDICES",
        f"{label}: heavy_atom_indices mismatch",
        relative,
    )
    audit.require(
        payload.get("hydrogen_parent_map") == source.get("hydrogen_parent_map"),
        "CANDIDATE_ARRAY_H_PARENT_MAP",
        f"{label}: hydrogen_parent_map mismatch",
        relative,
    )
    audit.require(
        payload.get("hydrogen_parent_map_sha256")
        == _digest_json(
            {
                "contract": HYDROGEN_PARENT_MAP_CONTRACT,
                "pairs": payload.get("hydrogen_parent_map"),
            }
        ),
        "CANDIDATE_ARRAY_H_PARENT_SHA",
        f"{label}: hydrogen_parent_map_sha256 does not match its payload",
        relative,
    )
    prepared = payload.get("prepared_coordinates")
    raw = payload.get("raw_coordinates")
    for key, value in (("prepared_coordinates", prepared), ("raw_coordinates", raw)):
        if isinstance(value, list):
            try:
                array = np.asarray(value, dtype=np.float64)
            except (TypeError, ValueError):
                audit.fail("CANDIDATE_ARRAY_COORDINATES", f"{label}: {key} is not numeric", relative)
                continue
            if array.shape != artifact["coordinates"].shape or not bool(
                np.array_equal(array, artifact["coordinates"])
            ):
                audit.fail(
                    "CANDIDATE_ARRAY_COORDINATES",
                    f"{label}: {key} does not equal coordinates.npy",
                    relative,
                )
        else:
            audit.fail("CANDIDATE_ARRAY_COORDINATES", f"{label}: {key} is not a list", relative)
    audit.require(
        payload.get("prepared_record") == source,
        "CANDIDATE_ARRAY_PREPARED_RECORD",
        f"{label}: prepared_record does not equal the saved source_record",
        relative,
    )
    without_evidence = {key: value for key, value in payload.items() if key != "evidence_sha256"}
    audit.require(
        payload.get("evidence_sha256") == _digest_json(without_evidence),
        "CANDIDATE_ARRAY_EVIDENCE_SHA",
        f"{label}: evidence_sha256 does not match its payload",
        relative,
    )
    audit.require(
        result_row.get("prepared_ligand_sha256") == payload.get("prepared_ligand_sha256"),
        "CANDIDATE_ARRAY_RESULT_BINDING",
        f"{label}: prepared_ligand_sha256 drifts from the result row",
        relative,
    )
    return True


def _audit_receptor_reference(
    audit: Audit,
    receptor: dict[str, Any],
    reference: dict[str, Any],
    approval: dict[str, Any],
) -> None:
    relative = "receptor_reference.json"
    path = audit.run_dir / relative
    if not path.is_file():
        return
    payload = audit.read_json(relative, "RECEPTOR_REFERENCE_INVALID")
    if not isinstance(payload, dict):
        return
    label = relative
    audit.require(
        payload.get("contract") == RUNNER_CONTRACT,
        "RECEPTOR_REFERENCE_CONTRACT",
        f"{label}: contract is not {RUNNER_CONTRACT}",
        relative,
    )
    audit.require(
        payload.get("kind") == "receptor-reference-coordinate-evidence",
        "RECEPTOR_REFERENCE_KIND",
        f"{label}: kind mismatch",
        relative,
    )
    audit.require(
        payload.get("candidate_id") is None,
        "RECEPTOR_REFERENCE_CANDIDATE",
        f"{label}: candidate_id must be null",
        relative,
    )
    receptor_source = receptor["source"]
    reference_source = reference["source"]
    audit.require(
        payload.get("pocket_atom_indices") == receptor_source.get("pocket_atom_indices"),
        "RECEPTOR_REFERENCE_POCKET",
        f"{label}: pocket_atom_indices mismatch",
        relative,
    )
    audit.require(
        payload.get("pocket_definition_sha256") == receptor_source.get("pocket_definition_sha256"),
        "RECEPTOR_REFERENCE_POCKET_SHA",
        f"{label}: pocket_definition_sha256 mismatch",
        relative,
    )
    audit.require(
        payload.get("receptor_system_sha256") == receptor_source.get("receptor_system_sha256"),
        "RECEPTOR_REFERENCE_SYSTEM_SHA",
        f"{label}: receptor_system_sha256 mismatch",
        relative,
    )
    audit.require(
        payload.get("receptor_atom_count") == receptor["atom_count"],
        "RECEPTOR_REFERENCE_RECEPTOR_COUNT",
        f"{label}: receptor_atom_count mismatch",
        relative,
    )
    audit.require(
        payload.get("receptor_atom_order") == receptor["elements"],
        "RECEPTOR_REFERENCE_RECEPTOR_ORDER",
        f"{label}: receptor_atom_order mismatch",
        relative,
    )
    audit.require(
        payload.get("reference_atom_count") == reference["atom_count"],
        "RECEPTOR_REFERENCE_REFERENCE_COUNT",
        f"{label}: reference_atom_count mismatch",
        relative,
    )
    audit.require(
        payload.get("reference_atom_order") == reference["elements"],
        "RECEPTOR_REFERENCE_REFERENCE_ORDER",
        f"{label}: reference_atom_order mismatch",
        relative,
    )
    for key, expected in (
        ("raw_coordinate_sha256", receptor_source.get("receptor_coordinates_sha256")),
        ("prepared_coordinate_sha256", receptor_source.get("receptor_coordinates_sha256")),
        ("reference_coordinate_sha256", reference_source.get("reference_coordinate_sha256")),
        ("reference_mapping_sha256", approval.get("reference_mapping_sha256")),
    ):
        audit.require(
            payload.get(key) == expected,
            "RECEPTOR_REFERENCE_BINDING",
            f"{label}: {key} drifts from the reference binding",
            relative,
        )
    for key, array_expected in (
        ("raw_coordinates", receptor["coordinates"]),
        ("prepared_coordinates", receptor["coordinates"]),
        ("reference_coordinates", reference["coordinates"]),
    ):
        value = payload.get(key)
        if isinstance(value, list):
            try:
                array = np.asarray(value, dtype=np.float64)
            except (TypeError, ValueError):
                audit.fail("RECEPTOR_REFERENCE_COORDINATES", f"{label}: {key} is not numeric", relative)
                continue
            if array.shape != array_expected.shape or not bool(np.array_equal(array, array_expected)):
                audit.fail(
                    "RECEPTOR_REFERENCE_COORDINATES",
                    f"{label}: {key} does not equal the saved coordinates",
                    relative,
                )
        else:
            audit.fail("RECEPTOR_REFERENCE_COORDINATES", f"{label}: {key} is not a list", relative)
    without_evidence = {key: value for key, value in payload.items() if key != "evidence_sha256"}
    audit.require(
        payload.get("evidence_sha256") == _digest_json(without_evidence),
        "RECEPTOR_REFERENCE_EVIDENCE_SHA",
        f"{label}: evidence_sha256 does not match its payload",
        relative,
    )


def _audit_progress(
    audit: Audit,
    approval: dict[str, Any],
    claim: Any,
    result_rows: dict[str, dict[str, Any]],
    result_body: dict[str, Any] | None,
) -> None:
    relative = "progress.json"
    path = audit.run_dir / relative
    if not path.is_file():
        return
    payload = audit.read_json(relative, "PROGRESS_INVALID")
    if not isinstance(payload, dict):
        return
    label = relative
    without_digest = {key: value for key, value in payload.items() if key != "progress_sha256"}
    audit.require(
        payload.get("progress_sha256") == _digest_json(without_digest),
        "PROGRESS_SELF_SHA",
        f"{label}: progress_sha256 does not match its payload",
        relative,
    )
    audit.require(
        payload.get("contract") == RUNNER_CONTRACT,
        "PROGRESS_CONTRACT",
        f"{label}: contract is not {RUNNER_CONTRACT}",
        relative,
    )
    audit.require(
        payload.get("kind") == "preparation-run-progress",
        "PROGRESS_KIND",
        f"{label}: kind mismatch",
        relative,
    )
    audit.require(
        payload.get("approval_id") == approval.get("approval_id"),
        "PROGRESS_APPROVAL_ID",
        f"{label}: approval_id mismatch",
        relative,
    )
    audit.require(
        payload.get("preparation_policy") == approval.get("preparation_policy"),
        "PROGRESS_POLICY",
        f"{label}: preparation_policy mismatch",
        relative,
    )
    audit.require(
        payload.get("candidate_ids") == list(FIXED_CANDIDATE_IDS),
        "PROGRESS_CANDIDATE_IDS",
        f"{label}: candidate_ids mismatch",
        relative,
    )
    audit.require(
        payload.get("claim_receipt") == claim,
        "PROGRESS_CLAIM",
        f"{label}: claim_receipt does not match claim_receipt.json",
        relative,
    )
    rows = payload.get("candidates")
    if isinstance(rows, list):
        progress_rows = {
            row.get("candidate_id"): row for row in rows if isinstance(row, dict)
        }
        for candidate_id in FIXED_CANDIDATE_IDS:
            row = progress_rows.get(candidate_id)
            result_row = result_rows.get(candidate_id)
            if row is None or result_row is None:
                continue
            audit.require(
                row.get("prepared_ligand_sha256") == result_row.get("prepared_ligand_sha256")
                and row.get("prepared_coordinate_sha256")
                == result_row.get("prepared_coordinate_sha256")
                and row.get("raw_coordinate_sha256") == result_row.get("raw_coordinate_sha256"),
                "PROGRESS_ROW_BINDING",
                f"{label}: progress row for {candidate_id} drifts from the result row",
                relative,
            )
    else:
        audit.fail("PROGRESS_ROWS", f"{label}: candidates is not a list", relative)
    if result_body is not None:
        for key in (
            "attempted_count",
            "candidate_count",
            "completed_count",
            "failed_count",
            "not_run_count",
            "receptor_coordinates_sha256",
            "receptor_system_sha256",
            "reference_coordinates_sha256",
            "reference_mapping_sha256",
        ):
            audit.require(
                payload.get(key) == result_body.get(key),
                "PROGRESS_RESULT_BINDING",
                f"{label}: {key} drifts from result.json",
                relative,
            )


def _audit_failure_ledger(
    audit: Audit,
    approval: dict[str, Any],
    result_body: dict[str, Any] | None,
) -> None:
    ledger = audit.read_json("failure_ledger.json", "FAILURE_LEDGER_INVALID")
    if not isinstance(ledger, dict):
        return
    without_digest = {key: value for key, value in ledger.items() if key != "ledger_sha256"}
    audit.require(
        ledger.get("ledger_sha256") == _digest_json(without_digest),
        "FAILURE_LEDGER_SELF_SHA",
        "failure ledger ledger_sha256 does not match its payload",
    )
    audit.require(
        ledger.get("contract") == RUNNER_CONTRACT,
        "FAILURE_LEDGER_CONTRACT",
        f"failure ledger contract is not {RUNNER_CONTRACT}",
    )
    audit.require(
        ledger.get("kind") == "failure-accounting",
        "FAILURE_LEDGER_KIND",
        "failure ledger kind is not failure-accounting",
    )
    audit.require(
        ledger.get("approval_id") == approval.get("approval_id"),
        "FAILURE_LEDGER_APPROVAL",
        "failure ledger approval_id mismatch",
    )
    audit.require(
        ledger.get("no_automatic_regeneration") is True,
        "FAILURE_LEDGER_REGENERATION",
        "failure ledger must forbid automatic regeneration",
    )
    audit.require(
        ledger.get("failures") == [],
        "FAILURE_LEDGER_FAILURES",
        "failure ledger failures is not empty",
    )
    for key in ("candidate_count", "attempted_count", "completed_count"):
        audit.require(
            ledger.get(key) == len(FIXED_CANDIDATE_IDS),
            "FAILURE_LEDGER_COUNTS",
            f"failure ledger {key} is not 4",
        )
    for key in ("failed_count", "not_run_count"):
        audit.require(
            ledger.get(key) == 0,
            "FAILURE_LEDGER_COUNTS",
            f"failure ledger {key} is not 0",
        )
    statuses = ledger.get("candidate_statuses")
    if isinstance(statuses, dict):
        for candidate_id in FIXED_CANDIDATE_IDS:
            audit.require(
                statuses.get(candidate_id) == "COMPLETED",
                "FAILURE_LEDGER_CANDIDATE_STATUS",
                f"failure ledger {candidate_id} is not COMPLETED",
            )
    elif isinstance(statuses, list):
        by_id = {
            row.get("candidate_id"): row for row in statuses if isinstance(row, dict)
        }
        for candidate_id in FIXED_CANDIDATE_IDS:
            row = by_id.get(candidate_id)
            audit.require(
                isinstance(row, dict)
                and row.get("status") == "COMPLETED"
                and row.get("failure") is None,
                "FAILURE_LEDGER_CANDIDATE_STATUS",
                f"failure ledger {candidate_id} is not COMPLETED/no-failure",
            )
    else:
        audit.fail("FAILURE_LEDGER_CANDIDATE_STATUS", "failure ledger candidate_statuses malformed")
    if result_body is not None:
        for key in ("completed_count", "failed_count", "not_run_count", "attempted_count", "candidate_count"):
            audit.require(
                ledger.get(key) == result_body.get(key),
                "FAILURE_LEDGER_RESULT_BINDING",
                f"failure ledger {key} drifts from result.json",
            )
        audit.require(
            ledger.get("abort_code") == result_body.get("abort_code"),
            "FAILURE_LEDGER_ABORT",
            "failure ledger abort_code drifts from result.json",
        )
    audit.stats["failure_ledger_digest"] = ledger.get("ledger_sha256")


def _audit_result(
    audit: Audit,
    approval: dict[str, Any],
    claim: Any,
) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
    wrapper = audit.read_json("result.json", "RESULT_INVALID")
    if not isinstance(wrapper, dict):
        return None, {}
    label = "result.json"
    audit.require(
        wrapper.get("contract") == RUNNER_CONTRACT,
        "RESULT_CONTRACT",
        f"{label}: contract is not {RUNNER_CONTRACT}",
        label,
    )
    audit.require(
        wrapper.get("kind") == "preparation-run-result",
        "RESULT_KIND",
        f"{label}: kind is not preparation-run-result",
        label,
    )
    audit.require(
        wrapper.get("scorer_status") == "BLOCKED",
        "RESULT_SCORER_STATUS",
        f"{label}: wrapper scorer_status is not BLOCKED",
        label,
    )
    body = wrapper.get("result")
    if not isinstance(body, dict):
        audit.fail("RESULT_BODY", f"{label}: result body is not an object", label)
        return None, {}
    audit.require(
        wrapper.get("result_sha256") == _digest_json(body),
        "RESULT_SHA",
        f"{label}: wrapper result_sha256 does not match the result body",
        label,
    )
    audit.require(
        body.get("contract") == RUNNER_CONTRACT,
        "RESULT_BODY_CONTRACT",
        f"{label}: result body contract is not {RUNNER_CONTRACT}",
        label,
    )
    audit.require(
        body.get("status") == "COMPLETED",
        "RESULT_STATUS",
        f"{label}: result status is not COMPLETED",
        label,
    )
    audit.require(
        body.get("abort_code") is None and body.get("abort_message") is None,
        "RESULT_ABORT",
        f"{label}: completed result carries an abort",
        label,
    )
    audit.require(
        body.get("approval_id") == approval.get("approval_id"),
        "RESULT_APPROVAL",
        f"{label}: approval_id mismatch",
        label,
    )
    audit.require(
        body.get("preparation_policy") == approval.get("preparation_policy"),
        "RESULT_POLICY",
        f"{label}: preparation_policy drifts from approval",
        label,
    )
    audit.require(
        body.get("evaluator_calls_before") == EXPECTED_EVALUATOR_CALLS,
        "EVALUATOR_BEFORE",
        f"{label}: evaluator_calls_before is not {EXPECTED_EVALUATOR_CALLS}",
        label,
    )
    audit.require(
        body.get("evaluator_calls_after") == body.get("evaluator_calls_before"),
        "EVALUATOR_CHANGED",
        f"{label}: evaluator_calls_after differs from evaluator_calls_before",
        label,
    )
    audit.require(
        body.get("evaluator_calls_after") == EXPECTED_EVALUATOR_CALLS,
        "EVALUATOR_AFTER",
        f"{label}: evaluator_calls_after is not {EXPECTED_EVALUATOR_CALLS}",
        label,
    )
    audit.require(
        body.get("scorer_called") is False,
        "SCORER_CALLED",
        f"{label}: scorer_called must be false",
        label,
    )
    audit.require(
        body.get("scorer_status") == "BLOCKED",
        "RESULT_SCORER_BODY_STATUS",
        f"{label}: body scorer_status is not BLOCKED",
        label,
    )
    audit.require(
        body.get("failures") == [],
        "RESULT_FAILURES",
        f"{label}: result failures is not empty",
        label,
    )
    audit.require(
        body.get("claim_receipt") == claim,
        "RESULT_CLAIM",
        f"{label}: claim_receipt does not match claim_receipt.json",
        label,
    )
    counts = (
        body.get("candidate_count"),
        body.get("attempted_count"),
        body.get("completed_count"),
        body.get("failed_count"),
        body.get("not_run_count"),
    )
    audit.require(
        counts == (4, 4, 4, 0, 0),
        "RESULT_COUNTS",
        f"{label}: candidate/attempted/completed/failed/not-run counts are {counts}",
        label,
    )
    rows = body.get("candidates")
    result_rows: dict[str, dict[str, Any]] = {}
    if not isinstance(rows, list):
        audit.fail("RESULT_CANDIDATES", f"{label}: candidates is not a list", label)
        rows = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("candidate_id"), str):
            result_rows[row["candidate_id"]] = row
    audit.require(
        set(result_rows) == set(FIXED_CANDIDATE_IDS) and len(rows) == len(FIXED_CANDIDATE_IDS),
        "RESULT_CANDIDATE_SET",
        f"{label}: candidate rows are not exactly the fixed four",
        label,
    )
    for candidate_id in FIXED_CANDIDATE_IDS:
        row = result_rows.get(candidate_id)
        if row is None:
            continue
        audit.require(
            row.get("contract") == RUNNER_CONTRACT,
            "RESULT_ROW_CONTRACT",
            f"{label}: {candidate_id} row contract mismatch",
            label,
        )
        audit.require(
            row.get("status") == "COMPLETED",
            "RESULT_ROW_STATUS",
            f"{label}: {candidate_id} row status is not COMPLETED",
            label,
        )
        audit.require(
            row.get("failure") is None,
            "RESULT_ROW_FAILURE",
            f"{label}: {candidate_id} row has a failure",
            label,
        )
        audit.require(
            row.get("reload_verified") is True,
            "RESULT_ROW_RELOAD",
            f"{label}: {candidate_id} row is not reload_verified",
            label,
        )
        audit.require(
            row.get("preparation_policy") == approval.get("preparation_policy"),
            "RESULT_ROW_POLICY",
            f"{label}: {candidate_id} row preparation_policy drift",
            label,
        )
        audit.require(
            isinstance(row.get("pocket_diagnostics"), dict) and bool(row.get("pocket_diagnostics")),
            "RESULT_ROW_POCKET_DIAGNOSTICS",
            f"{label}: {candidate_id} row lacks pocket diagnostics",
            label,
        )

    artifacts = wrapper.get("artifacts")
    manifest = audit.manifest
    if isinstance(artifacts, dict):
        audit.require(
            artifacts.get("artifact_manifest") == "artifact_manifest.json",
            "RESULT_ARTIFACT_MANIFEST",
            f"{label}: artifacts.artifact_manifest mismatch",
        )
        audit.require(
            artifacts.get("artifact_manifest_contract") == MANIFEST_CONTRACT,
            "RESULT_ARTIFACT_MANIFEST_CONTRACT",
            f"{label}: artifacts.artifact_manifest_contract mismatch",
        )
        audit.require(
            artifacts.get("store_contract") == STORE_CONTRACT,
            "RESULT_ARTIFACT_STORE_CONTRACT",
            f"{label}: artifacts.store_contract mismatch",
        )
        audit.require(
            artifacts.get("complete") is True,
            "RESULT_ARTIFACT_COMPLETE",
            f"{label}: artifacts.complete is not true",
        )
        result_counts = artifacts.get("counts")
        manifest_counts = manifest.get("counts") if isinstance(manifest.get("counts"), dict) else {}
        audit.require(
            isinstance(result_counts, dict)
            and set(result_counts) <= set(manifest_counts)
            and all(
                result_counts.get(key) == manifest_counts.get(key)
                for key in (
                    "completed_candidates",
                    "failed_candidates",
                    "not_run_candidates",
                    "required_candidates",
                )
            ),
            "RESULT_ARTIFACT_COUNTS",
            f"{label}: artifacts.counts drifts from manifest",
        )
        audit.require(
            artifacts.get("candidate_statuses") == manifest.get("candidate_statuses"),
            "RESULT_ARTIFACT_STATUSES",
            f"{label}: artifacts.candidate_statuses drifts from manifest",
        )
        audit.require(
            artifacts.get("molecule_digests") == manifest.get("molecule_digests"),
            "RESULT_ARTIFACT_DIGESTS",
            f"{label}: artifacts.molecule_digests drifts from manifest",
        )
        audit.require(
            artifacts.get("receptor_target_id") == TARGET_ID,
            "RESULT_ARTIFACT_RECEPTOR_TARGET",
            f"{label}: artifacts.receptor_target_id mismatch",
        )
    else:
        audit.fail("RESULT_ARTIFACTS", f"{label}: artifacts is not an object", label)

    audit.stats["evaluator_calls_before"] = body.get("evaluator_calls_before")
    audit.stats["evaluator_calls_after"] = body.get("evaluator_calls_after")
    audit.stats["scorer_called"] = body.get("scorer_called")
    return body, result_rows


def _audit_candidate_binding(
    audit: Audit,
    candidate_id: str,
    artifact: dict[str, Any],
    row: dict[str, Any] | None,
    approval: dict[str, Any],
) -> None:
    source = artifact["source"]
    record = artifact["record"]
    topology = artifact["topology"]
    label = f"candidates/{candidate_id}"
    if row is None:
        return
    audit.require(
        row.get("casf_file_sha256") == approval.get("casf_file_sha256_by_candidate", {}).get(candidate_id),
        "APPROVAL_CASF_PIN",
        f"{label}: result casf_file_sha256 does not match the approval pin",
    )
    audit.require(
        row.get("rev7_mapping_sha256")
        == approval.get("rev7_mapping_sha256_by_candidate", {}).get(candidate_id),
        "APPROVAL_REV7_PIN",
        f"{label}: result rev7_mapping_sha256 does not match the approval pin",
    )
    audit.require(
        source.get("casf_file_sha256") == row.get("casf_file_sha256"),
        "CANDIDATE_CASF_PIN",
        f"{label}: source casf_file_sha256 drifts from the result row",
    )
    audit.require(
        source.get("rev7_mapping_sha256") == row.get("rev7_mapping_sha256"),
        "CANDIDATE_REV7_PIN",
        f"{label}: source rev7_mapping_sha256 drifts from the result row",
    )
    audit.require(
        row.get("raw_coordinate_sha256") == source.get("source_coordinate_sha256"),
        "CANDIDATE_RAW_COORDINATE_PIN",
        f"{label}: result raw_coordinate_sha256 drifts from the source record",
    )
    audit.require(
        row.get("prepared_coordinate_sha256") == source.get("prepared_coordinate_sha256"),
        "CANDIDATE_PREPARED_COORDINATE_PIN",
        f"{label}: result prepared_coordinate_sha256 drifts from the source record",
    )
    audit.require(
        row.get("prepared_ligand_sha256") == record.get("source_record_sha256"),
        "CANDIDATE_PREPARED_LIGAND_PIN",
        f"{label}: result prepared_ligand_sha256 drifts from the record",
    )
    audit.require(
        row.get("raw_atom_order") == source.get("atom_order"),
        "CANDIDATE_RAW_ATOM_ORDER",
        f"{label}: result raw_atom_order drifts from the source record",
    )
    audit.require(
        row.get("prepared_atom_order") == source.get("atom_order"),
        "CANDIDATE_PREPARED_ATOM_ORDER",
        f"{label}: result prepared_atom_order drifts from the source record",
    )
    audit.require(
        row.get("hydrogen_parent_map") == source.get("hydrogen_parent_map"),
        "CANDIDATE_H_PARENT_MAP",
        f"{label}: result hydrogen_parent_map drifts from the source record",
    )
    for key, value in (
        ("raw_coordinates", artifact["coordinates"]),
        ("prepared_coordinates", artifact["coordinates"]),
    ):
        coordinates = row.get(key)
        if isinstance(coordinates, list):
            try:
                array = np.asarray(coordinates, dtype=np.float64)
            except (TypeError, ValueError):
                audit.fail("CANDIDATE_ROW_COORDINATES", f"{label}: {key} is not numeric")
                continue
            if array.shape != value.shape or not bool(np.array_equal(array, value)):
                audit.fail(
                    "CANDIDATE_ROW_COORDINATES",
                    f"{label}: {key} does not equal coordinates.npy",
                )
        else:
            audit.fail("CANDIDATE_ROW_COORDINATES", f"{label}: {key} is missing/not a list")

    # Chemistry contract, independent of the product's preparation code.
    atoms = topology.get("atoms", [])
    elements = artifact["elements"]
    heavy_indices = artifact["heavy_indices"]
    hydrogen_indices = artifact["hydrogen_indices"]
    audit.require(
        artifact["atom_count"] == EXPECTED_ATOM_COUNT,
        "CANDIDATE_ATOM_COUNT",
        f"{label}: atom count is {artifact['atom_count']}, expected {EXPECTED_ATOM_COUNT}",
    )
    audit.require(
        len(heavy_indices) == EXPECTED_HEAVY_ATOM_COUNT,
        "CANDIDATE_HEAVY_COUNT",
        f"{label}: heavy atom count is {len(heavy_indices)}, expected {EXPECTED_HEAVY_ATOM_COUNT}",
    )
    audit.require(
        len(hydrogen_indices) == EXPECTED_HYDROGEN_COUNT,
        "CANDIDATE_HYDROGEN_COUNT",
        f"{label}: hydrogen count is {len(hydrogen_indices)}, expected {EXPECTED_HYDROGEN_COUNT}",
    )
    composition = {
        symbol: elements.count(symbol)
        for symbol in ("C", "H", "N", "O")
    }
    audit.require(
        composition == EXPECTED_COMPOSITION,
        "CANDIDATE_COMPOSITION",
        f"{label}: composition is {composition}, expected {EXPECTED_COMPOSITION}",
    )
    audit.require(
        set(elements) <= set(EXPECTED_COMPOSITION),
        "CANDIDATE_ELEMENTS",
        f"{label}: unexpected element set {sorted(set(elements))}",
    )
    formal_charges = [int(atom.get("formal_charge", 0)) for atom in atoms]
    total_charge = sum(formal_charges)
    audit.require(
        total_charge == EXPECTED_FORMAL_CHARGE,
        "CANDIDATE_FORMAL_CHARGE",
        f"{label}: total formal charge is {total_charge}, expected {EXPECTED_FORMAL_CHARGE}",
    )
    audit.require(
        source.get("total_formal_charge") == EXPECTED_FORMAL_CHARGE,
        "CANDIDATE_SOURCE_FORMAL_CHARGE",
        f"{label}: source total_formal_charge is {source.get('total_formal_charge')}",
    )
    audit.require(
        source.get("expected_net_charge") == EXPECTED_FORMAL_CHARGE,
        "CANDIDATE_EXPECTED_CHARGE",
        f"{label}: expected_net_charge is {source.get('expected_net_charge')}",
    )
    audit.require(
        source.get("formal_charges") == formal_charges,
        "CANDIDATE_SOURCE_CHARGE_LIST",
        f"{label}: source formal_charges drift from the topology",
    )
    audit.require(
        source.get("charge_sha256") == _source_charge_digest(formal_charges),
        "CANDIDATE_SOURCE_CHARGE_SHA",
        f"{label}: source charge_sha256 does not match the formal charges",
    )
    audit.require(
        source.get("source_hydrogen_count") == len(hydrogen_indices)
        and source.get("hydrogen_count") == len(hydrogen_indices)
        and source.get("expected_hydrogen_atom_count") == len(hydrogen_indices),
        "CANDIDATE_SOURCE_HYDROGEN_COUNT",
        f"{label}: source hydrogen count fields are inconsistent",
    )
    audit.require(
        source.get("atom_count") == artifact["atom_count"]
        and source.get("source_atom_count") == artifact["atom_count"]
        and source.get("expected_total_atom_count") == artifact["atom_count"],
        "CANDIDATE_SOURCE_ATOM_COUNT",
        f"{label}: source atom count fields are inconsistent",
    )
    audit.require(
        source.get("heavy_atom_count") == len(heavy_indices)
        and source.get("expected_heavy_atom_count") == len(heavy_indices),
        "CANDIDATE_SOURCE_HEAVY_COUNT",
        f"{label}: source heavy-atom count fields are inconsistent",
    )
    audit.require(
        source.get("atom_order") == elements,
        "CANDIDATE_ATOM_ORDER",
        f"{label}: source atom_order does not match topology element order",
    )
    audit.require(
        source.get("source_atom_order") == elements,
        "CANDIDATE_SOURCE_ATOM_ORDER",
        f"{label}: source source_atom_order does not match topology element order",
    )
    audit.require(
        source.get("heavy_atom_indices") == heavy_indices,
        "CANDIDATE_HEAVY_INDICES",
        f"{label}: source heavy_atom_indices do not match topology",
    )
    heavy_order = [elements[index] for index in heavy_indices]
    audit.require(
        source.get("heavy_atom_order") == heavy_order,
        "CANDIDATE_HEAVY_ORDER",
        f"{label}: source heavy_atom_order does not match topology",
    )
    audit.require(
        source.get("expected_heavy_atom_order") == heavy_order,
        "CANDIDATE_EXPECTED_HEAVY_ORDER",
        f"{label}: expected_heavy_atom_order does not match topology",
    )
    expected_element_counts = sorted([[symbol, elements.count(symbol)] for symbol in set(elements)])
    audit.require(
        source.get("expected_element_counts") == expected_element_counts,
        "CANDIDATE_ELEMENT_COUNTS",
        f"{label}: expected_element_counts does not match topology",
    )
    audit.require(
        source.get("preparation_policy") == approval.get("preparation_policy"),
        "CANDIDATE_PREPARATION_POLICY",
        f"{label}: source preparation_policy drifts from approval",
    )
    audit.require(
        source.get("sanitization_policy") == SANITIZATION_POLICY,
        "CANDIDATE_SANITIZATION_POLICY",
        f"{label}: sanitization_policy is not {SANITIZATION_POLICY}",
    )
    audit.require(
        isinstance(source.get("hydrogen_policy"), str) and bool(source.get("hydrogen_policy")),
        "CANDIDATE_HYDROGEN_POLICY",
        f"{label}: hydrogen_policy is missing",
    )
    audit.require(
        source.get("contract") == INPUT_PREPARATION_CONTRACT,
        "CANDIDATE_SOURCE_CONTRACT",
        f"{label}: source contract is not {INPUT_PREPARATION_CONTRACT}",
    )
    audit.require(
        source.get("candidate_id") == candidate_id,
        "CANDIDATE_SOURCE_ID",
        f"{label}: source candidate_id mismatch",
    )
    audit.require(
        source.get("target_id") == TARGET_ID,
        "CANDIDATE_SOURCE_TARGET",
        f"{label}: source target_id mismatch",
    )

    # Hydrogen-parent mapping and topology consistency.
    h_parent_map: list[list[int]] = []
    adjacency = artifact["adjacency"]
    bond_order_by_pair: dict[tuple[int, int], str] = {}
    for bond in topology.get("bonds", []):
        if isinstance(bond, dict) and isinstance(bond.get("begin"), int) and isinstance(bond.get("end"), int):
            bond_order_by_pair[
                (min(bond["begin"], bond["end"]), max(bond["begin"], bond["end"]))
            ] = bond.get("order")
    for hydrogen in hydrogen_indices:
        atom = atoms[hydrogen]
        neighbors = sorted(adjacency[hydrogen]) if hydrogen < len(adjacency) else []
        parent = atom.get("hydrogen_parent_index")
        if len(neighbors) != 1 or not isinstance(parent, int) or parent not in heavy_indices:
            audit.fail(
                "CANDIDATE_H_PARENT_INVALID",
                f"{label}: hydrogen {hydrogen} does not have exactly one heavy parent",
            )
            continue
        if neighbors[0] != parent:
            audit.fail(
                "CANDIDATE_H_PARENT_MISMATCH",
                f"{label}: hydrogen {hydrogen} declares parent {parent} but is bonded to "
                f"{neighbors[0]}",
            )
            continue
        if bond_order_by_pair.get((min(hydrogen, parent), max(hydrogen, parent))) != "SINGLE":
            audit.fail(
                "CANDIDATE_H_BOND_ORDER",
                f"{label}: hydrogen {hydrogen} to parent {parent} is not a single bond",
            )
        h_parent_map.append([hydrogen, parent])
    for heavy in heavy_indices:
        if atoms[heavy].get("hydrogen_parent_index") is not None:
            audit.fail(
                "CANDIDATE_H_PARENT_INVALID",
                f"{label}: heavy atom {heavy} has a hydrogen_parent_index",
            )
    h_parent_map.sort()
    audit.require(
        source.get("hydrogen_parent_map") == h_parent_map,
        "CANDIDATE_SOURCE_H_PARENT_MAP",
        f"{label}: source hydrogen_parent_map does not match topology bonds",
    )
    expected_map_sha = _digest_json(
        {"contract": HYDROGEN_PARENT_MAP_CONTRACT, "pairs": h_parent_map}
    )
    audit.require(
        source.get("hydrogen_parent_map_sha256") == expected_map_sha,
        "CANDIDATE_H_PARENT_MAP_SHA",
        f"{label}: hydrogen_parent_map_sha256 does not match topology bonds",
    )

    geometry = _recompute_h_geometry(topology, artifact["coordinates"])
    audit.stats.setdefault("h_geometry", {})[candidate_id] = {
        "violation_count": geometry["violation_count"],
        "hydrogen_count": geometry["hydrogen_count"],
        "heavy_atom_count": geometry["heavy_atom_count"],
        "maximum_bond_length_deviation_angstrom": geometry[
            "maximum_bond_length_deviation_angstrom"
        ],
        "minimum_hydrogen_contact_angstrom": geometry["minimum_hydrogen_contact_angstrom"],
    }
    if geometry["violations"]:
        audit.fail(
            "CANDIDATE_H_GEOMETRY_INVALID",
            f"{label}: independent H-geometry recomputation found "
            f"{geometry['violation_count']} violations: {geometry['violations'][:3]}",
        )


def _audit_geometry_evidence(
    audit: Audit,
    candidate_id: str,
    artifact: dict[str, Any],
    row: dict[str, Any] | None,
    array_payload: Any | None,
    progress_row: dict[str, Any] | None,
) -> None:
    contexts: list[tuple[str, Any]] = [
        (f"ligands/{candidate_id}/record.json", artifact["record"]),
        (f"ligands/{candidate_id}/record.json#source_record", artifact["source"]),
    ]
    if row is not None:
        contexts.append(("result.json candidate row", row))
    if array_payload is not None:
        contexts.append((f"candidate_arrays/{candidate_id}.json", array_payload))
    if progress_row is not None:
        contexts.append(("progress.json candidate row", progress_row))
    reports: list[tuple[str, dict[str, Any]]] = []
    for origin, payload in contexts:
        for report in _find_geometry_reports(payload):
            reports.append((origin, report))
    if not reports:
        audit.fail(
            "HYDROGEN_GEOMETRY_EVIDENCE_MISSING",
            f"{candidate_id}: no persisted hydrogen-geometry/1.0.0 status found in candidate "
            "record, source_record, result row, candidate arrays or progress",
        )
        return
    for origin, report in reports:
        audit.require(
            report.get("contract") == HYDROGEN_GEOMETRY_CONTRACT,
            "HYDROGEN_GEOMETRY_EVIDENCE_MALFORMED",
            f"{candidate_id}: {origin} geometry report contract is not "
            f"{HYDROGEN_GEOMETRY_CONTRACT}",
        )
        audit.require(
            report.get("accepted") is True,
            "HYDROGEN_GEOMETRY_NOT_ACCEPTED",
            f"{candidate_id}: {origin} geometry report is not accepted",
        )
        audit.require(
            report.get("violation_count") == 0,
            "HYDROGEN_GEOMETRY_VIOLATIONS",
            f"{candidate_id}: {origin} geometry report has "
            f"{report.get('violation_count')} violations",
        )
        audit.require(
            report.get("hydrogen_count") == EXPECTED_HYDROGEN_COUNT
            and report.get("heavy_atom_count") == EXPECTED_HEAVY_ATOM_COUNT,
            "HYDROGEN_GEOMETRY_EVIDENCE_COUNTS",
            f"{candidate_id}: {origin} geometry report counts are not 19 H / 18 heavy",
        )
        for key in (
            "bond_length_violations",
            "angle_violations",
            "contact_violations",
            "topology_violations",
        ):
            if key in report:
                audit.require(
                    report.get(key) == [],
                    "HYDROGEN_GEOMETRY_VIOLATION_LIST",
                    f"{candidate_id}: {origin} geometry report {key} is not empty",
                )


def _artifact_mapping(artifact: dict[str, Any], file_digests: dict[str, Any]) -> dict[str, Any]:
    record = artifact["record"]
    digests = record.get("digests", {})
    directory = artifact["label"]
    file_hashes = {}
    for name in ("topology.json", "record.json", "coordinates.npy"):
        relative = f"{directory}/{name}"
        meta = file_digests.get(relative)
        file_hashes[name] = meta.get("sha256") if isinstance(meta, dict) else None
    return {
        "contract": record.get("contract"),
        "atom_count": record.get("atom_count"),
        "bond_count": record.get("bond_count"),
        "heavy_atom_count": record.get("heavy_atom_count"),
        "explicit_hydrogen_count": record.get("explicit_hydrogen_count"),
        "topology_sha256": digests.get("topology_sha256"),
        "coordinates_sha256": digests.get("coordinates_sha256"),
        "charge_sha256": digests.get("charge_sha256"),
        "identity_sha256": digests.get("identity_sha256"),
        "residue_identity_sha256": digests.get("residue_identity_sha256"),
        "file_sha256": file_hashes,
    }


def _audit_manifest_digests(
    audit: Audit,
    artifacts: dict[str, Any],
    receptor: dict[str, Any],
    reference: dict[str, Any],
    file_digests: dict[str, Any],
) -> None:
    manifest = audit.manifest
    molecule_digests = manifest.get("molecule_digests")
    if not isinstance(molecule_digests, dict):
        audit.fail("MANIFEST_MOLECULE_DIGESTS", "manifest molecule_digests is not a mapping")
        return
    receptor_mapping = _artifact_mapping(receptor, file_digests)
    reference_mapping = _artifact_mapping(reference, file_digests)
    audit.require(
        molecule_digests.get("receptor") == receptor_mapping,
        "MANIFEST_RECEPTOR_DIGEST_MAP",
        "manifest molecule_digests.receptor does not match the saved receptor artifact",
    )
    audit.require(
        molecule_digests.get("reference") == reference_mapping,
        "MANIFEST_REFERENCE_DIGEST_MAP",
        "manifest molecule_digests.reference does not match the saved reference artifact",
    )
    ligand_digests = molecule_digests.get("ligands")
    if not isinstance(ligand_digests, dict):
        audit.fail("MANIFEST_LIGAND_DIGESTS", "manifest molecule_digests.ligands is not a mapping")
        ligand_digests = {}
    audit.require(
        set(ligand_digests) == set(FIXED_CANDIDATE_IDS),
        "MANIFEST_LIGAND_DIGESTS",
        "manifest molecule_digests.ligands does not have the fixed candidate set",
    )
    candidates = manifest.get("candidates")
    if not isinstance(candidates, dict):
        candidates = {}
    for candidate_id in FIXED_CANDIDATE_IDS:
        artifact = artifacts.get(candidate_id)
        if artifact is None:
            continue
        expected = _artifact_mapping(artifact, file_digests)
        audit.require(
            ligand_digests.get(candidate_id) == expected,
            "MANIFEST_LIGAND_DIGEST_MAP",
            f"{candidate_id}: manifest ligand digest mapping does not match saved files",
        )
        entry = candidates.get(candidate_id)
        if isinstance(entry, dict):
            audit.require(
                set(entry.get("artifact", {})) == set(expected),
                "MANIFEST_CANDIDATE_ARTIFACT_KEYS",
                f"{candidate_id}: candidate artifact mapping has unexpected keys",
            )
            audit.require(
                entry.get("artifact") == expected,
                "MANIFEST_CANDIDATE_ARTIFACT_MAP",
                f"{candidate_id}: manifest candidate artifact mapping does not match saved files",
            )
    receptor_entry = manifest.get("receptor")
    if isinstance(receptor_entry, dict):
        audit.require(
            receptor_entry.get("artifact") == receptor_mapping,
            "MANIFEST_RECEPTOR_ENTRY",
            "manifest receptor entry does not match the saved receptor artifact",
        )
        audit.require(
            receptor_entry.get("artifact_directory") == "receptor",
            "MANIFEST_RECEPTOR_DIRECTORY",
            "manifest receptor artifact_directory mismatch",
        )
        audit.require(
            receptor_entry.get("target_id") == TARGET_ID,
            "MANIFEST_RECEPTOR_TARGET",
            "manifest receptor target_id mismatch",
        )
    reference_entry = manifest.get("reference")
    if isinstance(reference_entry, dict):
        audit.require(
            reference_entry.get("artifact") == reference_mapping,
            "MANIFEST_REFERENCE_ENTRY",
            "manifest reference entry does not match the saved reference artifact",
        )
        audit.require(
            reference_entry.get("artifact_directory") == "reference",
            "MANIFEST_REFERENCE_DIRECTORY",
            "manifest reference artifact_directory mismatch",
        )
        audit.require(
            reference_entry.get("ligand_key") == reference.get("record", {}).get("id"),
            "MANIFEST_REFERENCE_KEY",
            "manifest reference ligand_key does not match the reference record",
        )
        audit.require(
            reference_entry.get("record") == reference.get("source", {}).get("record"),
            "MANIFEST_REFERENCE_RECORD",
            "manifest reference frame record does not match the saved source record",
        )

    result_sha = manifest.get("result_sha256")
    # The wrapper result_sha256 is checked against the result body below; the
    # manifest stores the same canonical digest.
    if result_sha is None:
        audit.fail("MANIFEST_RESULT_SHA", "manifest result_sha256 is missing")


def _audit_binding(
    audit: Audit,
    approval: dict[str, Any],
    receptor: dict[str, Any],
    reference: dict[str, Any],
    rows: dict[str, dict[str, Any]],
    result_body: dict[str, Any] | None,
) -> None:
    if result_body is None:
        return
    receptor_source = receptor["source"]
    reference_source = reference["source"]
    candidate_rows = []
    for candidate_id in FIXED_CANDIDATE_IDS:
        row = rows.get(candidate_id)
        if row is None:
            return
        candidate_rows.append(
            {
                key: row.get(key)
                for key in (
                    "candidate_id",
                    "status",
                    "casf_file_sha256",
                    "rev7_mapping_sha256",
                    "raw_coordinate_sha256",
                    "prepared_coordinate_sha256",
                    "prepared_ligand_sha256",
                    "hydrogen_parent_map",
                )
            }
        )
    expected = _digest_json(
        {
            "contract": PREPARATION_BINDING_CONTRACT,
            "kind": "sf1a-preparation-binding",
            "approval_id": approval.get("approval_id"),
            "preparation_policy": approval.get("preparation_policy"),
            "receptor_system_sha256": receptor_source.get("receptor_system_sha256"),
            "receptor_coordinates_sha256": receptor_source.get("receptor_coordinates_sha256"),
            "reference_coordinates_sha256": reference_source.get("reference_coordinate_sha256"),
            "reference_mapping_sha256": approval.get("reference_mapping_sha256"),
            "candidates": candidate_rows,
        }
    )
    audit.require(
        result_body.get("preparation_binding_sha256") == expected,
        "PREPARATION_BINDING_SHA",
        "preparation_binding_sha256 does not match its canonical payload",
    )
    wrapper = audit.read_json("result.json", "RESULT_INVALID")
    if isinstance(wrapper, dict):
        audit.require(
            wrapper.get("preparation_binding_sha256") == expected,
            "RESULT_WRAPPER_BINDING_SHA",
            "result wrapper preparation_binding_sha256 does not match its canonical payload",
        )
    audit.require(
        result_body.get("receptor_system_sha256") == receptor_source.get("receptor_system_sha256"),
        "RECEPTOR_SYSTEM_BINDING",
        "result receptor_system_sha256 does not match the receptor source record",
    )
    audit.require(
        result_body.get("receptor_coordinates_sha256")
        == receptor_source.get("receptor_coordinates_sha256"),
        "RECEPTOR_COORDINATES_BINDING",
        "result receptor_coordinates_sha256 does not match the receptor source record",
    )
    audit.require(
        result_body.get("reference_coordinates_sha256")
        == reference_source.get("reference_coordinate_sha256"),
        "REFERENCE_COORDINATES_BINDING",
        "result reference_coordinates_sha256 does not match the reference source record",
    )
    audit.require(
        result_body.get("reference_mapping_sha256") == approval.get("reference_mapping_sha256"),
        "REFERENCE_MAPPING_BINDING",
        "result reference_mapping_sha256 does not match approval",
    )


def _audit_result_rows_common(
    audit: Audit,
    rows: dict[str, dict[str, Any]],
    receptor: dict[str, Any],
    reference: dict[str, Any],
    approval: dict[str, Any],
) -> None:
    receptor_source = receptor["source"]
    reference_source = reference["source"]
    for candidate_id in FIXED_CANDIDATE_IDS:
        row = rows.get(candidate_id)
        if row is None:
            continue
        audit.require(
            row.get("receptor_coordinates_sha256")
            == receptor_source.get("receptor_coordinates_sha256"),
            "CANDIDATE_RECEPTOR_COORDINATES_BINDING",
            f"{candidate_id}: result receptor coordinates drift from the common receptor",
        )
        audit.require(
            row.get("reference_coordinates_sha256")
            == reference_source.get("reference_coordinate_sha256"),
            "CANDIDATE_REFERENCE_COORDINATES_BINDING",
            f"{candidate_id}: result reference coordinates drift from the common reference",
        )
        audit.require(
            row.get("reference_mapping_sha256") == approval.get("reference_mapping_sha256"),
            "CANDIDATE_REFERENCE_MAPPING_BINDING",
            f"{candidate_id}: result reference mapping drifts from approval",
        )


def _audit_common_target(
    audit: Audit,
    receptor: dict[str, Any],
    reference: dict[str, Any],
    approval: dict[str, Any],
    result_body: dict[str, Any] | None,
) -> None:
    receptor_source = receptor["source"]
    reference_source = reference["source"]
    if isinstance(result_body, dict):
        audit.require(
            result_body.get("receptor_system_sha256") == receptor_source.get("receptor_system_sha256"),
            "RESULT_RECEPTOR_SYSTEM",
            "result receptor_system_sha256 does not match the common receptor",
        )
        audit.require(
            result_body.get("receptor_coordinates_sha256")
            == receptor_source.get("receptor_coordinates_sha256"),
            "RESULT_RECEPTOR_COORDINATES",
            "result receptor_coordinates_sha256 does not match the common receptor",
        )
        audit.require(
            result_body.get("reference_coordinates_sha256")
            == reference_source.get("reference_coordinate_sha256"),
            "RESULT_REFERENCE_COORDINATES",
            "result reference_coordinates_sha256 does not match the common reference",
        )
    audit.require(
        approval.get("reference_mapping_sha256")
        == reference_source.get("record", {}).get("mapping_sha256"),
        "COMMON_REFERENCE_MAPPING",
        "approval reference_mapping_sha256 does not match the reference frame record",
    )


def audit_sf1a_run(run_dir: Path) -> dict[str, Any]:
    run_dir = Path(run_dir).expanduser()
    if not run_dir.exists() or not run_dir.is_dir():
        raise InvalidInput(f"run directory does not exist or is not a directory: {run_dir}")
    manifest_path = run_dir / "artifact_manifest.json"
    if not manifest_path.is_file():
        raise InvalidInput(f"artifact_manifest.json is missing under {run_dir}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidInput(f"artifact_manifest.json is not valid JSON: {exc}") from exc
    if not isinstance(manifest, dict):
        raise InvalidInput("artifact_manifest.json is not a JSON object")

    audit = Audit(run_dir)
    audit.manifest = manifest
    file_digests = _audit_manifest(audit)

    approval = audit.read_json("approval.json", "APPROVAL_INVALID")
    claim = audit.read_json("claim_receipt.json", "CLAIM_INVALID")
    _audit_approval(audit, approval, claim if isinstance(claim, dict) else (claim or {}))
    approval_dict = approval if isinstance(approval, dict) else {}

    result_body, rows = _audit_result(audit, approval_dict, claim)
    _audit_failure_ledger(audit, approval_dict, result_body)

    receptor = _audit_molecule_artifact(
        audit,
        "receptor",
        molecule_kind="receptor",
        expected_id=TARGET_ID,
        file_digests=file_digests,
    )
    reference = _audit_molecule_artifact(
        audit,
        "reference",
        molecule_kind="ligand",
        expected_id=None,
        file_digests=file_digests,
    )
    if receptor is None or reference is None:
        return audit.report()

    _audit_receptor_source(audit, receptor)
    _audit_reference_source(audit, reference, approval_dict)
    audit.require(
        reference.get("record", {}).get("id") == reference.get("source", {}).get("record", {}).get("ligand_key"),
        "REFERENCE_ID_KEY",
        "reference record id does not match the frame ligand_key",
    )
    audit.require(
        reference["record"].get("bond_count") == 0,
        "REFERENCE_NO_BONDS",
        "reference topology must have zero bonds",
    )
    audit.require(
        reference["record"].get("heavy_atom_count") == EXPECTED_REFERENCE_ATOM_COUNT,
        "REFERENCE_HEAVY_COUNT",
        "reference heavy atom count is not 18",
    )
    audit.require(
        reference["record"].get("explicit_hydrogen_count") == 0,
        "REFERENCE_EXPLICIT_H",
        "reference must not contain explicit hydrogens",
    )

    artifacts: dict[str, Any] = {}
    for candidate_id in FIXED_CANDIDATE_IDS:
        artifact = _audit_molecule_artifact(
            audit,
            f"ligands/{candidate_id}",
            molecule_kind="ligand",
            expected_id=candidate_id,
            file_digests=file_digests,
        )
        if artifact is not None:
            artifacts[candidate_id] = artifact

    if len(artifacts) == len(FIXED_CANDIDATE_IDS):
        _audit_manifest_digests(audit, artifacts, receptor, reference, file_digests)

    for candidate_id in FIXED_CANDIDATE_IDS:
        artifact = artifacts.get(candidate_id)
        if artifact is None:
            continue
        _audit_candidate_binding(audit, candidate_id, artifact, rows.get(candidate_id), approval_dict)

    _audit_result_rows_common(audit, rows, receptor, reference, approval_dict)
    _audit_common_target(audit, receptor, reference, approval_dict, result_body)
    _audit_binding(audit, approval_dict, receptor, reference, rows, result_body)
    _audit_receptor_reference(audit, receptor, reference, approval_dict)
    _audit_progress(audit, approval_dict, claim, rows, result_body)

    # Optional candidate coordinate evidence and per-candidate geometry status.
    array_payloads: dict[str, Any] = {}
    for candidate_id in FIXED_CANDIDATE_IDS:
        artifact = artifacts.get(candidate_id)
        if artifact is None:
            continue
        array_relative = f"candidate_arrays/{candidate_id}.json"
        array_path = audit.run_dir / array_relative
        array_payload = None
        if array_path.is_file():
            array_payload = audit.read_json(array_relative, "CANDIDATE_ARRAY_INVALID")
            array_payloads[candidate_id] = array_payload
            if isinstance(array_payload, dict):
                _audit_candidate_arrays(
                    audit,
                    candidate_id,
                    artifact,
                    rows.get(candidate_id, {}),
                    approval_dict,
                    artifact["source"],
                )
        if not array_path.is_file():
            audit.warn(
                "CANDIDATE_ARRAYS_ABSENT",
                f"{candidate_id}: optional candidate_arrays evidence file is absent",
            )
    progress_row_by_id: dict[str, dict[str, Any]] = {}
    progress_path = audit.run_dir / "progress.json"
    if progress_path.is_file():
        progress_payload = audit.read_json("progress.json", "PROGRESS_INVALID")
        if isinstance(progress_payload, dict) and isinstance(progress_payload.get("candidates"), list):
            progress_row_by_id = {
                row.get("candidate_id"): row
                for row in progress_payload["candidates"]
                if isinstance(row, dict)
            }
    for candidate_id in FIXED_CANDIDATE_IDS:
        artifact = artifacts.get(candidate_id)
        if artifact is None:
            continue
        _audit_geometry_evidence(
            audit,
            candidate_id,
            artifact,
            rows.get(candidate_id),
            array_payloads.get(candidate_id),
            progress_row_by_id.get(candidate_id),
        )

    # SF-1B/C call evidence is checked over every saved JSON artifact.
    documents: dict[str, Any] = {}
    for relative in ("approval.json", "result.json", "artifact_manifest.json", "claim_receipt.json",
                     "failure_ledger.json", "progress.json", "receptor_reference.json"):
        path = audit.run_dir / relative
        if path.is_file():
            payload = audit.read_json(relative, "JSON_INVALID")
            if payload is not None:
                documents[relative] = payload
    for directory in ("receptor", "reference", *[f"ligands/{cid}" for cid in FIXED_CANDIDATE_IDS]):
        for name in ("record.json", "topology.json"):
            relative = f"{directory}/{name}"
            if (audit.run_dir / relative).is_file():
                payload = audit.read_json(relative, "JSON_INVALID")
                if payload is not None:
                    documents[relative] = payload
    for candidate_id in FIXED_CANDIDATE_IDS:
        relative = f"candidate_arrays/{candidate_id}.json"
        if (audit.run_dir / relative).is_file():
            payload = audit.read_json(relative, "JSON_INVALID")
            if payload is not None:
                documents[relative] = payload
    _audit_sf1b_calls(audit, documents)
    explicit_calls = _audit_sf1bc_call_counters(audit, documents)
    audit.stats["explicit_sf1bc_fields"] = len(explicit_calls)

    audit.stats["candidate_ids"] = list(FIXED_CANDIDATE_IDS)
    audit.stats["manifest_complete"] = manifest.get("complete")
    audit.stats["candidates"] = {
        candidate_id: {
            "artifact_loaded": candidate_id in artifacts,
            "atom_count": artifacts[candidate_id]["atom_count"] if candidate_id in artifacts else None,
            "bond_count": artifacts[candidate_id]["bond_count"] if candidate_id in artifacts else None,
            "h_geometry": audit.stats.get("h_geometry", {}).get(candidate_id),
        }
        for candidate_id in FIXED_CANDIDATE_IDS
    }
    audit.stats["receptor"] = {
        "atom_count": receptor["atom_count"],
        "bond_count": receptor["bond_count"],
        "pocket_atom_count": receptor["source"].get("pocket_atom_count"),
        "pocket_definition_sha256": receptor["source"].get("pocket_definition_sha256"),
        "receptor_system_sha256": receptor["source"].get("receptor_system_sha256"),
    }
    audit.stats["reference"] = {
        "atom_count": reference["atom_count"],
        "bond_count": reference["bond_count"],
        "mapping_sha256": reference["source"].get("record", {}).get("mapping_sha256"),
    }
    return audit.report()


def _invalid_report(run_dir: Path, message: str) -> dict[str, Any]:
    return {
        "tool": "tools/r7/audit_sf1a_run_artifacts.py",
        "audit_contract": "r7-wave11-independent-sf1a-audit/1.0.0",
        "run_dir": str(run_dir),
        "status": "INVALID_INPUT",
        "exit_code": 2,
        "failures": [{"code": "INVALID_INPUT", "message": message}],
        "warnings": [],
        "summary": {},
    }


def _human_summary(report: dict[str, Any]) -> str:
    lines = [
        f"SF-1A independent artifact audit: {report['status']}",
        f"run_dir: {report['run_dir']}",
    ]
    summary = report.get("summary") or {}
    if summary:
        lines.append(
            "manifest_complete={manifest_complete!r} artifact_files_verified={verified}/{total} "
            "evaluator_before={before} evaluator_after={after} sf1b={sf1b} sf1c={sf1c}".format(
                manifest_complete=summary.get("manifest_complete"),
                verified=summary.get("artifact_files_verified", "?"),
                total=summary.get("artifact_files_listed", "?"),
                before=summary.get("evaluator_calls_before"),
                after=summary.get("evaluator_calls_after"),
                sf1b=summary.get("sf1b_called"),
                sf1c=summary.get("sf1c_called"),
            )
        )
    failures = report.get("failures") or []
    if failures:
        lines.append(f"failures ({len(failures)}):")
        for failure in failures:
            path = f" [{failure['path']}]" if failure.get("path") else ""
            lines.append(f"  - {failure['code']}{path}: {failure['message']}")
    warnings = report.get("warnings") or []
    if warnings:
        lines.append(f"warnings ({len(warnings)}):")
        for warning in warnings:
            lines.append(f"  - {warning['code']}: {warning['message']}")
    if report["status"] == "PASS":
        lines.append("result: PASS (no audit failures)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="SF-1A run output directory")
    parser.add_argument("--json-out", type=Path, default=None, help="write the JSON report to this path")
    args = parser.parse_args(argv)

    try:
        report = audit_sf1a_run(args.run_dir)
    except InvalidInput as exc:
        report = _invalid_report(args.run_dir, str(exc))

    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(_human_summary(report), file=sys.stderr)
    return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
