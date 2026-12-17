#!/usr/bin/env python3
"""Wave 12 independent, read-only audit of the SF-1B prepared-reentry path.

The audit has four layers:

1. Stored SF-1A artifact manifest and file integrity (independent reader).
2. Candidate chemistry / topology / hydrogen-parent / reference binding.
3. SF-1B static preconditions derived from the stored run and approval.
4. Pure SF-1B reentry rebuild (``build_reentry``), followed by independent
   recomputation of the authenticated-context digest, the candidate proposal
   identities and the native-worker dry-run digest.  Nothing is written into
   the audited run directory, no real CASF input is opened and no native
   scorer is imported or called.

Exit codes:
  0  PASS (no audit failures)
  2  invalid input (missing run directory, missing/unparseable manifest)
  3  audit failure

Only standard-library plus numpy are imported for the structural layers.  The
RDKit/product modules are imported lazily for the pure reentry layer.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import struct
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

AUDIT_CONTRACT = "r7-wave12-independent-sf1b-audit/1.0.0"
TOOL_NAME = "tools/r7/audit_sf1b_reentry_w12.py"

TARGET_ID = "1gpk"
FIXED_CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
EXPECTED_ATOM_COUNT = 37
EXPECTED_HEAVY_ATOM_COUNT = 18
EXPECTED_HYDROGEN_COUNT = 19
EXPECTED_FORMAL_CHARGE = 1
EXPECTED_COMPOSITION = {"C": 15, "H": 19, "N": 2, "O": 1}
EXPECTED_REFERENCE_COMPOSITION = {"C": 15, "N": 2, "O": 1}
EXPECTED_BOND_COUNT = 39
EXPECTED_REFERENCE_ATOM_COUNT = 18
EXPECTED_REFERENCE_BOND_COUNT = 0
EXPECTED_REFERENCE_FORMAL_CHARGE = 0
EXPECTED_RECEPTOR_ATOM_COUNT = 4162
EXPECTED_RECEPTOR_BOND_COUNT = 4286
EXPECTED_EVALUATOR_CALLS = 104
EXPECTED_REFERENCE_LIGAND_KEY = "HUP:A:1540 "
EXPECTED_REFERENCE_MAPPING_SHA256 = (
    "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645"
)
EXPECTED_REFERENCE_COORDINATES_SHA256 = (
    "76e9be5eee08fbe61c86aa7cfa4460c275222b5e306c821a3a49342b863e8de1"
)
EXPECTED_RECEPTOR_SYSTEM_SHA256 = (
    "fea26ee06e884946ae41ffaecb12be4971a8921d58b37b54ff4e8b797cc9b619"
)
EXPECTED_RECEPTOR_COORDINATES_SHA256 = (
    "feece6a5033b78550e1e99c235adfbbb66925b8f4670604a6518e79b108d15d6"
)
EXPECTED_POCKET_DEFINITION_SHA256 = (
    "5c7a5ed3ebf4fd07de889de13da84fab7890391ed8d3970ab369d3f0141bb7cf"
)
EXPECTED_PREPARATION_POLICY = "r7-sf1a-preserve-explicit-h/1.0.0"

MANIFEST_CONTRACT = "r7-sf1a-artifact-manifest/1.0.0"
STORE_CONTRACT = "r7-sf1a-artifact-store/1.0.0"
RUNNER_CONTRACT = "r7-sf1a-preparation-runner/1.0.0"
MOLECULE_ARTIFACT_CONTRACT = "r7-sf1a-molecule-artifact/1.0.0"
REFERENCE_RECORD_CONTRACT = "r7-sf1a-reference-record/1.0.0"
TOPOLOGY_CONTRACT = "r7-sf1a-ligand-topology/1.0.0"
CHARGE_CONTRACT = "r7-sf1a-formal-charge/1.0.0"
CHARGE_MODEL = "formal-charge/1.0.0"
HYDROGEN_PARENT_MAP_CONTRACT = "r7-sf1a-hydrogen-parent-map/1.0.0"
REENTRY_CONTRACT = "r7-sf1b-reentry/1.0.0"
CONTEXT_CONTRACT = "r7-sf1b-prepared-context/1.1.0"
PROPOSAL_BINDING_CONTRACT = "r7-sf1b-candidate-proposal-binding/1.0.0"
DRY_RUN_CONTRACT = "r7-sf1b-worker-serialization-dry-run/1.0.0"
NATIVE_WORKER_REQUEST_CONTRACT = "r7-sf1b-native-worker-request/1.0.0"

CASF_FILE_SHA256 = {
    "1gpk_159": "4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad",
    "1gpk_182": "c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038",
    "1gpk_194": "7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72",
    "1gpk_231": "747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe",
}
REV7_MAPPING_SHA256 = {
    "1gpk_159": "2f009ea8af34219c9432a2ee965617600e84b811f276c7b6b1ff93d2570dd0b4",
    "1gpk_182": "82edaf39883b51890b53bbd56277a23d1dc50b5b8309e72130ce2663bde0424f",
    "1gpk_194": "3163bc79687c292fbe78c81b216a458c9b220fe51b77131d827f6ba8c72a4967",
    "1gpk_231": "e626e7a6dd364b67f36471b072cf16600658fd3f074e2f1d86a275bf4edb402e",
}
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
FORBIDDEN_SCORE_FIELDS = {
    "score",
    "scores",
    "docking_score",
    "docking_scores",
    "native_score",
    "native_scores",
    "binding_energy",
    "binding_energies",
    "affinity",
    "affinities",
    "pose_energy",
}


class InvalidInput(Exception):
    """The caller did not provide a usable SF-1A run directory."""


# ---------------------------------------------------------------------------
# Generic helpers (independent of the product code)
# ---------------------------------------------------------------------------


def _canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def _canonical_sha256(payload: Any) -> str:
    return hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _reject_constant(value: str) -> Any:
    raise ValueError(f"non-finite JSON constant {value!r}")


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _loads_strict(raw: bytes, what: str) -> Any:
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, ValueError, TypeError) as exc:
        raise InvalidInput(f"{what} is not strict JSON: {exc}") from exc


def _safe_relative_path(text: object) -> str | None:
    if not isinstance(text, str) or not text:
        return None
    if "\x00" in text or "\n" in text or "\r" in text or "\\" in text:
        return None
    if text.startswith("/"):
        return None
    parts = PurePosixPath(text).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        return None
    return PurePosixPath(*parts).as_posix()


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _coordinate_digest(positions: Iterable[Sequence[float]]) -> str:
    payload = b"r7-sf1a-coordinates/1.0.0\x00" + b"".join(
        struct.pack(">ddd", float(x), float(y), float(z)) for x, y, z in positions
    )
    return hashlib.sha256(payload).hexdigest()


def _add_failure(
    failures: list[dict[str, Any]],
    code: str,
    message: str,
    **details: Any,
) -> None:
    item: dict[str, Any] = {"code": code, "message": message}
    if details:
        item["details"] = details
    failures.append(item)


def _add_warning(warnings: list[dict[str, Any]], code: str, message: str) -> None:
    warnings.append({"code": code, "message": message})


def _load_json_file(path: Path) -> tuple[bytes | None, Any, str | None]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, None, f"cannot read: {exc}"
    try:
        payload = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, ValueError, TypeError) as exc:
        return raw, None, f"invalid JSON: {exc}"
    return raw, payload, None


def _load_coordinates(path: Path) -> tuple[Any, str | None]:
    try:
        array = np.load(path, allow_pickle=False)
    except (OSError, ValueError) as exc:
        return None, f"cannot load npy: {exc}"
    if not isinstance(array, np.ndarray):
        return None, "npy payload is not an array"
    return array, None


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


# ---------------------------------------------------------------------------
# Layer 1: manifest / file integrity
# ---------------------------------------------------------------------------


def audit_manifest(
    root: Path,
    expected_manifest_sha256: str | None,
) -> tuple[dict[str, Any] | None, dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    failures: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    manifest_path = root / "artifact_manifest.json"
    try:
        raw = manifest_path.read_bytes()
    except OSError as exc:
        raise InvalidInput(f"artifact_manifest.json is missing or unreadable: {exc}") from exc
    manifest = _loads_strict(raw, "artifact_manifest.json")
    if not isinstance(manifest, dict):
        raise InvalidInput("artifact_manifest.json must be a JSON object")
    manifest_sha = _sha256_bytes(raw)

    pin_status: str | None = None
    if expected_manifest_sha256 is not None:
        if manifest_sha != expected_manifest_sha256:
            _add_failure(
                failures,
                "MANIFEST_SHA_MISMATCH",
                "stored artifact manifest digest does not match the pinned digest",
                expected_sha256=expected_manifest_sha256,
                actual_sha256=manifest_sha,
            )
            pin_status = "MISMATCH"
        else:
            pin_status = "MATCH"
    else:
        _add_warning(
            warnings,
            "SF1B_MANIFEST_SHA_NOT_PINNED",
            "no --expected-manifest-sha256 was supplied; static SF-1A manifest "
            "identity could not be pinned",
        )
        pin_status = "NOT_PINNED"

    if manifest.get("contract") != MANIFEST_CONTRACT:
        _add_failure(
            failures,
            "MANIFEST_CONTRACT_MISMATCH",
            f"manifest contract must be {MANIFEST_CONTRACT}",
            actual=manifest.get("contract"),
        )
    if manifest.get("store_contract") != STORE_CONTRACT:
        _add_failure(
            failures,
            "MANIFEST_CONTRACT_MISMATCH",
            f"manifest store_contract must be {STORE_CONTRACT}",
            actual=manifest.get("store_contract"),
        )
    if manifest.get("complete") is not True:
        _add_failure(failures, "MANIFEST_INCOMPLETE", "manifest complete is not true")
    if manifest.get("status") != "COMPLETED":
        _add_failure(
            failures,
            "MANIFEST_STATUS_MISMATCH",
            "manifest status must be COMPLETED",
            actual=manifest.get("status"),
        )
    if manifest.get("required_candidate_ids") != list(FIXED_CANDIDATE_IDS):
        _add_failure(
            failures,
            "MANIFEST_CANDIDATE_ORDER_MISMATCH",
            "manifest candidate order differs from the frozen order",
            actual=manifest.get("required_candidate_ids"),
        )
    candidate_statuses = manifest.get("candidate_statuses")
    expected_statuses = {cid: "COMPLETED" for cid in FIXED_CANDIDATE_IDS}
    if candidate_statuses != expected_statuses:
        _add_failure(
            failures,
            "MANIFEST_CANDIDATE_ORDER_MISMATCH",
            "manifest candidate statuses are missing, reordered or not COMPLETED",
        )
    elif list(candidate_statuses) != list(FIXED_CANDIDATE_IDS):
        _add_failure(
            failures,
            "MANIFEST_CANDIDATE_ORDER_MISMATCH",
            "manifest candidate status mapping order differs from the frozen order",
        )
    counts = manifest.get("counts")
    expected_counts = {
        "artifact_files": 28,
        "completed_candidates": 4,
        "failed_candidates": 0,
        "not_run_candidates": 0,
        "required_candidates": 4,
    }
    if not isinstance(counts, dict) or any(
        counts.get(key) != value for key, value in expected_counts.items()
    ):
        _add_failure(
            failures,
            "MANIFEST_COUNTS_MISMATCH",
            "manifest counts differ from a complete four-candidate run",
            actual=counts if isinstance(counts, dict) else None,
        )

    entries = manifest.get("artifact_files")
    listed: dict[str, dict[str, Any]] = {}
    if not isinstance(entries, list) or not entries:
        _add_failure(
            failures,
            "MANIFEST_ARTIFACT_LIST_INVALID",
            "manifest artifact_files must be a non-empty list",
        )
        entries = []
    for position, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            _add_failure(
                failures,
                "MANIFEST_ARTIFACT_LIST_INVALID",
                f"artifact_files[{position}] is not an object",
            )
            continue
        relative = _safe_relative_path(entry.get("path"))
        if relative is None:
            _add_failure(
                failures,
                "ARTIFACT_FILE_UNSAFE",
                f"artifact_files[{position}] has an unsafe path",
                path=entry.get("path"),
            )
            continue
        if relative in listed:
            _add_failure(
                failures,
                "MANIFEST_ARTIFACT_LIST_INVALID",
                f"duplicate artifact_files entry for {relative}",
            )
            continue
        listed[relative] = entry
    paths_in_order = [entry.get("path") for entry in entries if isinstance(entry, Mapping)]
    if paths_in_order != sorted(str(item) for item in paths_in_order):
        _add_failure(
            failures,
            "MANIFEST_ARTIFACT_LIST_INVALID",
            "artifact_files is not sorted by path",
        )

    actual_files: dict[str, dict[str, Any]] = {}
    root_resolved = root.resolve()
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        if path.is_symlink():
            _add_failure(
                failures,
                "ARTIFACT_FILE_UNSAFE",
                f"symlink found in run directory: {path.name}",
            )
            continue
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        resolved = path.resolve()
        if root_resolved not in resolved.parents:
            _add_failure(
                failures,
                "ARTIFACT_FILE_UNSAFE",
                f"artifact escapes the run directory: {relative}",
            )
            continue
        try:
            actual = path.read_bytes()
        except OSError as exc:
            _add_failure(
                failures,
                "ARTIFACT_FILE_MISSING",
                f"cannot read artifact file {relative}: {exc}",
            )
            continue
        actual_files[relative] = {
            "sha256": _sha256_bytes(actual),
            "size": len(actual),
        }

    allowed = set(listed) | {"artifact_manifest.json"}
    for relative in sorted(set(listed) - set(actual_files)):
        _add_failure(
            failures,
            "ARTIFACT_FILE_MISSING",
            f"manifest lists a missing artifact file: {relative}",
            path=relative,
        )
    for relative in sorted(set(actual_files) - allowed):
        _add_failure(
            failures,
            "ARTIFACT_FILE_EXTRA",
            f"run directory contains a file not listed in the manifest: {relative}",
            path=relative,
        )
    for relative, entry in listed.items():
        actual = actual_files.get(relative)
        if actual is None:
            continue
        expected_sha = entry.get("sha256")
        expected_size = entry.get("size")
        if not _is_sha256(expected_sha):
            _add_failure(
                failures,
                "MANIFEST_ARTIFACT_LIST_INVALID",
                f"artifact file entry has an invalid sha256: {relative}",
            )
            continue
        if actual["sha256"] != expected_sha:
            _add_failure(
                failures,
                "ARTIFACT_FILE_DIGEST_MISMATCH",
                f"artifact file digest mismatch: {relative}",
                path=relative,
                expected_sha256=expected_sha,
                actual_sha256=actual["sha256"],
            )
        if actual["size"] != expected_size:
            _add_failure(
                failures,
                "ARTIFACT_FILE_SIZE_MISMATCH",
                f"artifact file size mismatch: {relative}",
                path=relative,
                expected_size=expected_size,
                actual_size=actual["size"],
            )

    file_digests = manifest.get("file_digests")
    expected_file_digests = {
        path: {"sha256": item["sha256"], "size": item["size"]}
        for path, item in actual_files.items()
        if path != "artifact_manifest.json"
    }
    if file_digests != expected_file_digests:
        _add_failure(
            failures,
            "FILE_DIGESTS_INCONSISTENT",
            "manifest file_digests does not equal the actual artifact file set",
        )

    reference_pins = {
        "result.json": "result_file_sha256",
        "approval.json": "approval_file_sha256",
        "claim_receipt.json": "claim_receipt_file_sha256",
        "failure_ledger.json": "failure_ledger_file_sha256",
    }
    for filename, field in reference_pins.items():
        actual = actual_files.get(filename)
        expected = manifest.get(field)
        if actual is None:
            _add_failure(
                failures,
                "ARTIFACT_FILE_MISSING",
                f"required run file missing: {filename}",
            )
            continue
        if expected != actual["sha256"]:
            _add_failure(
                failures,
                "MANIFEST_REFERENCE_SHA_MISMATCH",
                f"manifest {field} does not match {filename}",
                expected=expected,
                actual=actual["sha256"],
            )

    ledger_path = root / "failure_ledger.json"
    if ledger_path.is_file():
        _, ledger, ledger_error = _load_json_file(ledger_path)
        if ledger_error is not None or not isinstance(ledger, dict):
            _add_failure(
                failures,
                "LEDGER_INVALID",
                f"failure_ledger.json is not valid: {ledger_error or 'not an object'}",
            )
        elif manifest.get("failure_ledger_digest_sha256") != ledger.get("ledger_sha256"):
            _add_failure(
                failures,
                "LEDGER_DIGEST_MISMATCH",
                "manifest failure_ledger_digest_sha256 differs from ledger_sha256",
            )

    info = {
        "sha256": manifest_sha,
        "expected_sha256": expected_manifest_sha256,
        "pin_status": pin_status,
        "contract": manifest.get("contract"),
        "store_contract": manifest.get("store_contract"),
        "complete": manifest.get("complete"),
        "status": manifest.get("status"),
        "required_candidate_ids": manifest.get("required_candidate_ids"),
        "candidate_statuses": manifest.get("candidate_statuses"),
        "counts": manifest.get("counts"),
        "artifact_files_listed": len(listed),
        "artifact_files_verified": sum(
            1
            for relative, entry in listed.items()
            if relative in actual_files
            and entry.get("sha256") == actual_files[relative]["sha256"]
            and entry.get("size") == actual_files[relative]["size"]
        ),
        "actual_file_count": len(actual_files),
    }
    return manifest, info, failures, warnings


# ---------------------------------------------------------------------------
# Layer 2: candidate / receptor / reference chemistry and bindings
# ---------------------------------------------------------------------------


def _load_molecule_parts(
    directory: Path,
    label: str,
    failures: list[dict[str, Any]],
) -> tuple[bytes | None, Any, bytes | None, Any, np.ndarray | None]:
    record_raw, record, error = _load_json_file(directory / "record.json")
    if error is not None or not isinstance(record, dict):
        _add_failure(
            failures,
            "MOLECULE_RECORD_INVALID",
            f"{label}: record.json is not valid: {error or 'not an object'}",
        )
        record = None
    topology_raw, topology, error = _load_json_file(directory / "topology.json")
    if error is not None or not isinstance(topology, dict):
        _add_failure(
            failures,
            "MOLECULE_TOPOLOGY_INVALID",
            f"{label}: topology.json is not valid: {error or 'not an object'}",
        )
        topology = None
    coordinates, error = _load_coordinates(directory / "coordinates.npy")
    if error is not None:
        _add_failure(
            failures,
            "MOLECULE_COORDINATES_INVALID",
            f"{label}: coordinates.npy is not valid: {error}",
        )
    return record_raw, record, topology_raw, topology, coordinates


def _topology_basic_checks(
    topology: Mapping[str, Any],
    label: str,
    failures: list[dict[str, Any]],
    *,
    expected_atoms: int,
    expected_bonds: int | None,
    chemistry: bool = True,
) -> dict[str, Any]:
    atoms = topology.get("atoms")
    bonds = topology.get("bonds")
    if not isinstance(atoms, list) or not isinstance(bonds, list):
        _add_failure(
            failures,
            "MOLECULE_TOPOLOGY_INVALID",
            f"{label}: topology atoms/bonds must be lists",
        )
        return {}
    if topology.get("contract") != MOLECULE_ARTIFACT_CONTRACT:
        _add_failure(
            failures,
            "MOLECULE_TOPOLOGY_INVALID",
            f"{label}: topology contract must be {MOLECULE_ARTIFACT_CONTRACT}",
        )
    if len(atoms) != expected_atoms or topology.get("atom_count") != expected_atoms:
        _add_failure(
            failures,
            "LIGAND_ATOM_COUNT_MISMATCH",
            f"{label}: topology atom count mismatch",
            actual=len(atoms),
            expected=expected_atoms,
        )
    if topology.get("bond_count") != len(bonds):
        _add_failure(
            failures,
            "MOLECULE_TOPOLOGY_INVALID",
            f"{label}: topology bond_count does not equal len(bonds)",
        )
    if expected_bonds is not None and len(bonds) != expected_bonds:
        _add_failure(
            failures,
            "MOLECULE_TOPOLOGY_INVALID",
            f"{label}: topology bond count mismatch",
            actual=len(bonds),
            expected=expected_bonds,
        )
    indices: list[int] = []
    element_counts: dict[str, int] = {}
    charge_total = 0
    hydrogen_count = 0
    hydrogen_parents: list[list[int]] = []
    topology_valid = True
    for position, atom in enumerate(atoms):
        if not isinstance(atom, Mapping):
            _add_failure(
                failures,
                "MOLECULE_TOPOLOGY_INVALID",
                f"{label}: atom row {position} is not an object",
            )
            topology_valid = False
            continue
        index = atom.get("index")
        atomic_number = atom.get("atomic_number")
        formal_charge = atom.get("formal_charge")
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or index != position
            or not isinstance(atomic_number, int)
            or isinstance(atomic_number, bool)
            or not isinstance(formal_charge, int)
            or isinstance(formal_charge, bool)
        ):
            _add_failure(
                failures,
                "MOLECULE_TOPOLOGY_INVALID",
                f"{label}: atom row {position} has invalid index/element/charge",
            )
            topology_valid = False
            continue
        indices.append(index)
        symbol = ELEMENT_SYMBOLS.get(atomic_number, f"Z{atomic_number}")
        element_counts[symbol] = element_counts.get(symbol, 0) + 1
        charge_total += formal_charge
        if atomic_number == 1:
            hydrogen_count += 1
            parent = atom.get("hydrogen_parent_index")
            if not isinstance(parent, int) or isinstance(parent, bool) or parent < 0:
                _add_failure(
                    failures,
                    "LIGAND_H_PARENT_MAP_INVALID",
                    f"{label}: hydrogen atom {index} has no valid parent index",
                )
                topology_valid = False
            else:
                hydrogen_parents.append([index, parent])
    if indices != list(range(len(atoms))):
        _add_failure(
            failures,
            "MOLECULE_TOPOLOGY_INVALID",
            f"{label}: topology atom indices are not contiguous and ordered",
        )
    for position, bond in enumerate(bonds):
        if not isinstance(bond, Mapping):
            _add_failure(
                failures,
                "MOLECULE_TOPOLOGY_INVALID",
                f"{label}: bond row {position} is not an object",
            )
            topology_valid = False
            continue
        begin = bond.get("begin")
        end = bond.get("end")
        order = bond.get("order")
        if (
            not isinstance(begin, int)
            or isinstance(begin, bool)
            or not isinstance(end, int)
            or isinstance(end, bool)
            or not (0 <= begin < len(atoms))
            or not (0 <= end < len(atoms))
            or begin == end
        ):
            _add_failure(
                failures,
                "LIGAND_TOPOLOGY_BOND_ORDER_INVALID",
                f"{label}: bond row {position} has invalid atom endpoints",
            )
            topology_valid = False
        if order not in ALLOWED_BOND_ORDERS:
            _add_failure(
                failures,
                "LIGAND_TOPOLOGY_BOND_ORDER_INVALID",
                f"{label}: bond row {position} has an invalid order",
                order=order,
            )
            topology_valid = False
    if chemistry and topology_valid and element_counts != dict(EXPECTED_COMPOSITION):
        _add_failure(
            failures,
            "CANDIDATE_COMPOSITION_MISMATCH",
            f"{label}: element composition differs from C15H19N2O",
            actual=element_counts,
        )
    if chemistry and topology_valid and charge_total != EXPECTED_FORMAL_CHARGE:
        _add_failure(
            failures,
            "CANDIDATE_FORMAL_CHARGE_MISMATCH",
            f"{label}: total formal charge differs from +1",
            actual=charge_total,
        )
    if chemistry and expected_atoms == EXPECTED_ATOM_COUNT:
        if hydrogen_count != EXPECTED_HYDROGEN_COUNT:
            _add_failure(
                failures,
                "CANDIDATE_HYDROGEN_COUNT_MISMATCH",
                f"{label}: hydrogen count differs from 19",
                actual=hydrogen_count,
            )
        if len(atoms) - hydrogen_count != EXPECTED_HEAVY_ATOM_COUNT:
            _add_failure(
                failures,
                "CANDIDATE_HEAVY_COUNT_MISMATCH",
                f"{label}: heavy atom count differs from 18",
                actual=len(atoms) - hydrogen_count,
            )
    return {
        "atom_count": len(atoms),
        "bond_count": len(bonds),
        "hydrogen_count": hydrogen_count,
        "heavy_atom_count": len(atoms) - hydrogen_count,
        "total_formal_charge": charge_total,
        "element_counts": element_counts,
        "hydrogen_parent_map": hydrogen_parents,
        "topology_valid": topology_valid,
    }


def _array_coordinate_digest(positions: np.ndarray) -> str:
    raw = np.ascontiguousarray(positions, dtype="<f8").tobytes(order="C")
    return _sha256_bytes(raw)


def _independent_artifact_digests(
    topology: Mapping[str, Any],
    positions: np.ndarray | None,
    record: Mapping[str, Any],
) -> dict[str, str] | None:
    """Recompute ligand/receptor/reference artifact digests without product code.

    ``topology_sha256`` in the artifact record is the SHA-256 of the canonical
    ``topology.json`` bytes and is checked against the file elsewhere.  The
    remaining digests are pure functions of the stored topology rows, the
    coordinate array and the recorded counts, following the documented
    ``r7-sf1a-molecule-artifact/1.0.0`` payload shapes.
    """

    atoms = topology.get("atoms")
    if not isinstance(atoms, list) or positions is None:
        return None
    try:
        charges = [int(atom["formal_charge"]) for atom in atoms]
        residue_rows = [
            {"index": atom["index"], **atom["residue_identity"]}
            for atom in atoms
            if atom.get("residue_identity") is not None
        ]
        molecule_kind = record.get("molecule_kind")
        molecule_id = record.get("id")
        counts = {
            "atom_count": record.get("atom_count"),
            "bond_count": record.get("bond_count"),
            "heavy_atom_count": record.get("heavy_atom_count"),
            "explicit_hydrogen_count": record.get("explicit_hydrogen_count"),
        }
        digests = record.get("digests")
        if not isinstance(digests, Mapping):
            return None
        if not isinstance(molecule_kind, str) or not isinstance(molecule_id, str):
            return None
        if any(not isinstance(value, int) for value in counts.values()):
            return None
        for name in (
            "topology_sha256",
            "coordinates_sha256",
            "charge_sha256",
            "residue_identity_sha256",
        ):
            if not _is_sha256(digests.get(name)):
                return None
        charge_sha = _canonical_sha256(
            {
                "contract": MOLECULE_ARTIFACT_CONTRACT,
                "formal_charges": charges,
                "total_formal_charge": sum(charges),
            }
        )
        residue_sha = _canonical_sha256(
            {
                "contract": MOLECULE_ARTIFACT_CONTRACT,
                "molecule_kind": molecule_kind,
                "atoms": residue_rows,
            }
        )
        coordinates_sha = _array_coordinate_digest(positions)
        identity_sha = _canonical_sha256(
            {
                "contract": MOLECULE_ARTIFACT_CONTRACT,
                "molecule_kind": molecule_kind,
                "id": molecule_id,
                **counts,
                "topology_sha256": digests["topology_sha256"],
                "coordinates_sha256": digests["coordinates_sha256"],
                "charge_sha256": digests["charge_sha256"],
                "residue_identity_sha256": digests["residue_identity_sha256"],
            }
        )
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "coordinates_sha256": coordinates_sha,
        "charge_sha256": charge_sha,
        "residue_identity_sha256": residue_sha,
        "identity_sha256": identity_sha,
    }


def _coordinates_checks(
    coordinates: Any,
    label: str,
    failures: list[dict[str, Any]],
    *,
    expected_atoms: int,
) -> np.ndarray | None:
    if coordinates is None:
        return None
    if not isinstance(coordinates, np.ndarray):
        _add_failure(
            failures,
            "MOLECULE_COORDINATES_INVALID",
            f"{label}: coordinates payload is not an array",
        )
        return None
    if coordinates.shape != (expected_atoms, 3):
        _add_failure(
            failures,
            "LIGAND_COORDINATES_SHAPE_MISMATCH",
            f"{label}: coordinates shape mismatch",
            actual=list(coordinates.shape),
            expected=[expected_atoms, 3],
        )
        return None
    if coordinates.dtype != np.dtype("<f8"):
        _add_failure(
            failures,
            "MOLECULE_COORDINATES_INVALID",
            f"{label}: coordinates dtype must be <f8",
            actual=str(coordinates.dtype),
        )
    if not coordinates.flags["C_CONTIGUOUS"]:
        _add_failure(
            failures,
            "MOLECULE_COORDINATES_INVALID",
            f"{label}: coordinates must be C-contiguous",
        )
    if not np.all(np.isfinite(coordinates.astype(np.float64))):
        _add_failure(
            failures,
            "MOLECULE_COORDINATES_INVALID",
            f"{label}: coordinates contain non-finite values",
        )
        return None
    return np.ascontiguousarray(coordinates, dtype=np.float64)


def _audit_ligands(
    root: Path,
    manifest: Mapping[str, Any],
    failures: list[dict[str, Any]],
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    arrays_dir = root / "candidate_arrays"
    for cid in FIXED_CANDIDATE_IDS:
        directory = root / "ligands" / cid
        label = f"ligand {cid}"
        record_key = f"ligands/{cid}/record.json"
        topology_key = f"ligands/{cid}/topology.json"
        coordinates_key = f"ligands/{cid}/coordinates.npy"
        _record_raw, record, _topology_raw, topology, coordinates = _load_molecule_parts(
            directory, label, failures
        )
        md = manifest.get("molecule_digests", {}).get("ligands", {}).get(cid, {})
        info: dict[str, Any] = {"candidate_id": cid}
        if record is None or topology is None:
            result[cid] = info
            continue
        if record.get("molecule_kind") != "ligand" or record.get("id") != cid:
            _add_failure(
                failures,
                "CANDIDATE_ID_MISMATCH",
                f"{label}: record id/kind mismatch",
                actual_id=record.get("id"),
                actual_kind=record.get("molecule_kind"),
            )
        atom_count = record.get("atom_count")
        heavy_count = record.get("heavy_atom_count")
        hydrogen_count = record.get("explicit_hydrogen_count")
        for field, expected, code in (
            ("atom_count", EXPECTED_ATOM_COUNT, "CANDIDATE_ATOM_COUNT_MISMATCH"),
            ("heavy_atom_count", EXPECTED_HEAVY_ATOM_COUNT, "CANDIDATE_HEAVY_COUNT_MISMATCH"),
            (
                "explicit_hydrogen_count",
                EXPECTED_HYDROGEN_COUNT,
                "CANDIDATE_HYDROGEN_COUNT_MISMATCH",
            ),
        ):
            actual = record.get(field)
            if actual != expected:
                _add_failure(
                    failures,
                    code,
                    f"{label}: record {field} differs from {expected}",
                    actual=actual,
                )
        if (
            atom_count != EXPECTED_ATOM_COUNT
            or heavy_count != EXPECTED_HEAVY_ATOM_COUNT
            or hydrogen_count != EXPECTED_HYDROGEN_COUNT
        ):
            _add_failure(
                failures,
                "CANDIDATE_COUNTS_INCONSISTENT",
                f"{label}: record atom/heavy/hydrogen counts are inconsistent",
            )
        digests = record.get("digests")
        if not isinstance(digests, Mapping):
            _add_failure(
                failures,
                "MOLECULE_RECORD_INVALID",
                f"{label}: record.digests is missing",
            )
            digests = {}
        source = record.get("source_record")
        source_sha = record.get("source_record_sha256")
        if not isinstance(source, Mapping):
            _add_failure(
                failures,
                "MOLECULE_RECORD_INVALID",
                f"{label}: record.source_record is missing",
            )
            source = {}
        elif _canonical_sha256(source) != source_sha:
            _add_failure(
                failures,
                "LIGAND_SOURCE_RECORD_DIGEST_MISMATCH",
                f"{label}: source_record_sha256 does not match the source record",
            )
        if source.get("candidate_id") != cid:
            _add_failure(
                failures,
                "CANDIDATE_ID_MISMATCH",
                f"{label}: source_record candidate_id mismatch",
            )
        if (
            source.get("target_id") != TARGET_ID
            or source.get("preparation_policy") != EXPECTED_PREPARATION_POLICY
        ):
            _add_failure(
                failures,
                "CANDIDATE_SOURCE_PIN_MISMATCH",
                f"{label}: source_record target/policy mismatch",
            )
        if (
            source.get("atom_count") != EXPECTED_ATOM_COUNT
            or source.get("heavy_atom_count") != EXPECTED_HEAVY_ATOM_COUNT
            or source.get("hydrogen_count") != EXPECTED_HYDROGEN_COUNT
            or source.get("total_formal_charge") != EXPECTED_FORMAL_CHARGE
        ):
            _add_failure(
                failures,
                "CANDIDATE_SOURCE_PIN_MISMATCH",
                f"{label}: source_record counts/net charge mismatch",
            )
        if source.get("casf_file_sha256") != CASF_FILE_SHA256[cid]:
            _add_failure(
                failures,
                "CANDIDATE_SOURCE_PIN_MISMATCH",
                f"{label}: source_record casf_file_sha256 differs from the frozen pin",
            )
        if source.get("rev7_mapping_sha256") != REV7_MAPPING_SHA256[cid]:
            _add_failure(
                failures,
                "CANDIDATE_SOURCE_PIN_MISMATCH",
                f"{label}: source_record rev7_mapping_sha256 differs from the pin",
            )
        if source.get("rev7_proposal_sha256") is not None:
            _add_failure(
                failures,
                "CANDIDATE_SOURCE_PIN_MISMATCH",
                f"{label}: source_record must not carry a rev7 proposal at SF-1A",
            )

        topology_info = _topology_basic_checks(
            topology,
            label,
            failures,
            expected_atoms=EXPECTED_ATOM_COUNT,
            expected_bonds=EXPECTED_BOND_COUNT,
        )
        hydrogen_map = source.get("hydrogen_parent_map")
        if hydrogen_map != topology_info.get("hydrogen_parent_map"):
            _add_failure(
                failures,
                "LIGAND_H_PARENT_TOPOLOGY_MISMATCH",
                f"{label}: hydrogen_parent_map differs from the topology",
            )
        if source.get("hydrogen_parent_map") is not None:
            expected_map_sha = _canonical_sha256(
                {
                    "contract": HYDROGEN_PARENT_MAP_CONTRACT,
                    "pairs": [
                        [int(hydrogen), int(parent)]
                        for hydrogen, parent in source["hydrogen_parent_map"]
                    ],
                }
            )
            if source.get("hydrogen_parent_map_sha256") != expected_map_sha:
                _add_failure(
                    failures,
                    "LIGAND_H_PARENT_MAP_DIGEST_MISMATCH",
                    f"{label}: hydrogen_parent_map_sha256 does not match the map",
                )
        else:
            _add_failure(
                failures,
                "LIGAND_H_PARENT_MAP_INVALID",
                f"{label}: source_record hydrogen_parent_map is missing",
            )

        topology_sha_file = md.get("topology_sha256")
        if (
            digests.get("topology_sha256") != topology_sha_file
            or source.get("topology_sha256") == digests.get("topology_sha256")
        ):
            _add_failure(
                failures,
                "LIGAND_TOPOLOGY_DIGEST_MISMATCH",
                f"{label}: record/manifest topology digest consistency failed",
            )
        if _is_sha256(topology_sha_file):
            actual_topology_sha = _sha256_file(directory / "topology.json")
            if actual_topology_sha != topology_sha_file:
                _add_failure(
                    failures,
                    "LIGAND_TOPOLOGY_DIGEST_MISMATCH",
                    f"{label}: topology.json file digest differs from record/manifest",
                    expected_sha256=topology_sha_file,
                    actual_sha256=actual_topology_sha,
                )
        if topology_info:
            atoms = topology.get("atoms")
            bonds = topology.get("bonds")
            if isinstance(atoms, list) and isinstance(bonds, list):
                reduced_atoms = [
                    {
                        "index": atom["index"],
                        "element": ELEMENT_SYMBOLS.get(atom["atomic_number"], "?"),
                        "formal_charge": int(atom["formal_charge"]),
                    }
                    for atom in atoms
                    if isinstance(atom, Mapping)
                ]
                reduced_bonds = sorted(
                    (
                        {
                            "begin": min(bond["begin"], bond["end"]),
                            "end": max(bond["begin"], bond["end"]),
                            "order": bond["order"],
                            "aromatic": bool(bond["aromatic"]),
                        }
                        for bond in bonds
                        if isinstance(bond, Mapping)
                    ),
                    key=lambda row: (row["begin"], row["end"]),
                )
                expected_source_topology = _canonical_sha256(
                    {
                        "contract": TOPOLOGY_CONTRACT,
                        "atoms": reduced_atoms,
                        "bonds": reduced_bonds,
                    }
                )
                if source.get("topology_sha256") != expected_source_topology:
                    _add_failure(
                        failures,
                        "LIGAND_SOURCE_TOPOLOGY_DIGEST_MISMATCH",
                        f"{label}: source_record topology_sha256 differs from the "
                        "topology artifact",
                    )

        formal_charges = source.get("formal_charges")
        if isinstance(formal_charges, list):
            expected_source_charge_sha = _canonical_sha256(
                {
                    "contract": CHARGE_CONTRACT,
                    "charge_model": CHARGE_MODEL,
                    "formal_charges": [int(value) for value in formal_charges],
                    "total_formal_charge": sum(int(value) for value in formal_charges),
                }
            )
            if source.get("charge_sha256") != expected_source_charge_sha:
                _add_failure(
                    failures,
                    "CANDIDATE_SOURCE_CHARGE_SHA_MISMATCH",
                    f"{label}: source_record charge_sha256 does not match its "
                    "formal charges",
                )
        else:
            _add_failure(
                failures,
                "CANDIDATE_FORMAL_CHARGE_MISMATCH",
                f"{label}: source_record formal_charges is missing",
            )

        positions = _coordinates_checks(
            coordinates, label, failures, expected_atoms=EXPECTED_ATOM_COUNT
        )
        if positions is not None:
            if (
                digests.get("coordinates_sha256") != md.get("coordinates_sha256")
                or md.get("coordinates_sha256")
                != _array_coordinate_digest(positions)
            ):
                _add_failure(
                    failures,
                    "LIGAND_COORDINATES_DIGEST_MISMATCH",
                    f"{label}: coordinate array digest differs from record/manifest",
                )
            actual_prep_sha = _coordinate_digest(positions.tolist())
            if source.get("prepared_coordinate_sha256") != actual_prep_sha:
                _add_failure(
                    failures,
                    "LIGAND_COORDINATES_SOURCE_DIGEST_MISMATCH",
                    f"{label}: source_record prepared_coordinate_sha256 does not "
                    "match the stored coordinates",
                )
            recomputed = _independent_artifact_digests(
                topology, positions, record
            )
            if recomputed is None:
                _add_failure(
                    failures,
                    "LIGAND_ARTIFACT_DIGEST_MISMATCH",
                    f"{label}: artifact digests could not be independently "
                    "recomputed",
                )
            else:
                for name, expected_sha in recomputed.items():
                    if digests.get(name) != expected_sha:
                        _add_failure(
                            failures,
                            "LIGAND_ARTIFACT_DIGEST_MISMATCH",
                            f"{label}: record digest {name} differs from the "
                            "independent recomputation",
                            digest=name,
                        )
        if (
            digests.get("topology_sha256") != md.get("topology_sha256")
            or digests.get("coordinates_sha256") != md.get("coordinates_sha256")
            or digests.get("charge_sha256") != md.get("charge_sha256")
            or digests.get("identity_sha256") != md.get("identity_sha256")
            or digests.get("residue_identity_sha256") != md.get("residue_identity_sha256")
            or md.get("atom_count") != EXPECTED_ATOM_COUNT
            or md.get("heavy_atom_count") != EXPECTED_HEAVY_ATOM_COUNT
            or md.get("explicit_hydrogen_count") != EXPECTED_HYDROGEN_COUNT
        ):
            if not any(
                item["code"] in {
                    "LIGAND_TOPOLOGY_DIGEST_MISMATCH",
                    "CANDIDATE_ATOM_COUNT_MISMATCH",
                    "CANDIDATE_HEAVY_COUNT_MISMATCH",
                    "CANDIDATE_HYDROGEN_COUNT_MISMATCH",
                }
                for item in failures
            ):
                _add_failure(
                    failures,
                    "MOLECULE_MANIFEST_DIGEST_MISMATCH",
                    f"{label}: record digests differ from manifest molecule digests",
                )
        for name, path_key in (
            ("record.json", record_key),
            ("topology.json", topology_key),
            ("coordinates.npy", coordinates_key),
        ):
            actual_file_sha = _sha256_file(directory / name)
            if md.get("file_sha256", {}).get(name) != actual_file_sha:
                _add_failure(
                    failures,
                    "MOLECULE_FILE_DIGEST_MISMATCH",
                    f"{label}: {name} differs from manifest molecule file_sha256",
                    path=path_key,
                )
        manifest_file_entry = manifest.get("file_digests", {}).get(record_key, {})
        if manifest_file_entry.get("sha256") != _sha256_file(directory / "record.json"):
            _add_failure(
                failures,
                "MOLECULE_FILE_DIGEST_MISMATCH",
                f"{label}: record.json differs from manifest file_digests",
            )

        array_raw, array, array_error = _load_json_file(arrays_dir / f"{cid}.json")
        if array_error is not None or not isinstance(array, dict):
            _add_failure(
                failures,
                "CANDIDATE_ARRAYS_INVALID",
                f"{label}: candidate arrays evidence is missing or invalid: "
                f"{array_error or 'not an object'}",
            )
        else:
            if array.get("candidate_id") != cid:
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_BINDING_MISMATCH",
                    f"{label}: candidate arrays candidate_id mismatch",
                )
            if array.get("contract") != RUNNER_CONTRACT:
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_BINDING_MISMATCH",
                    f"{label}: candidate arrays contract mismatch",
                )
            if array.get("prepared_record") != source:
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_SOURCE_RECORD_MISMATCH",
                    f"{label}: candidate arrays prepared_record differs from record",
                )
            if array.get("prepared_ligand_sha256") != source_sha:
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_BINDING_MISMATCH",
                    f"{label}: candidate arrays prepared_ligand_sha256 mismatch",
                )
            if array.get("hydrogen_parent_map") != source.get("hydrogen_parent_map"):
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_BINDING_MISMATCH",
                    f"{label}: candidate arrays hydrogen_parent_map mismatch",
                )
            if array.get("hydrogen_parent_map_sha256") != source.get(
                "hydrogen_parent_map_sha256"
            ):
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_BINDING_MISMATCH",
                    f"{label}: candidate arrays hydrogen_parent_map_sha256 mismatch",
                )
            if array.get("heavy_atom_indices") != source.get("heavy_atom_indices"):
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_BINDING_MISMATCH",
                    f"{label}: candidate arrays heavy_atom_indices mismatch",
                )
            if array.get("prepared_atom_order") != source.get("atom_order"):
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_BINDING_MISMATCH",
                    f"{label}: candidate arrays prepared_atom_order mismatch",
                )
            if array.get("raw_atom_order") != source.get("source_atom_order"):
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_BINDING_MISMATCH",
                    f"{label}: candidate arrays raw_atom_order mismatch",
                )
            prepared_sha = array.get("prepared_coordinate_sha256")
            if positions is not None and prepared_sha != source.get(
                "prepared_coordinate_sha256"
            ):
                _add_failure(
                    failures,
                    "CANDIDATE_ARRAYS_BINDING_MISMATCH",
                    f"{label}: candidate arrays prepared coordinate digest mismatch",
                )
            prepared_coordinates = array.get("prepared_coordinates")
            if positions is not None and prepared_coordinates is not None:
                try:
                    parsed = np.asarray(prepared_coordinates, dtype=np.float64)
                    if parsed.shape != positions.shape or not np.array_equal(
                        parsed, positions
                    ):
                        _add_failure(
                            failures,
                            "CANDIDATE_ARRAYS_COORDINATES_MISMATCH",
                            f"{label}: candidate arrays prepared_coordinates differ "
                            "from coordinates.npy",
                        )
                except (TypeError, ValueError):
                    _add_failure(
                        failures,
                        "CANDIDATE_ARRAYS_COORDINATES_MISMATCH",
                        f"{label}: candidate arrays prepared_coordinates are invalid",
                    )
            raw_coordinates = array.get("raw_coordinates")
            if raw_coordinates is not None:
                try:
                    parsed_raw = np.asarray(raw_coordinates, dtype=np.float64)
                    raw_sha = _coordinate_digest(parsed_raw.tolist())
                    if array.get("raw_coordinate_sha256") != raw_sha:
                        _add_failure(
                            failures,
                            "CANDIDATE_ARRAYS_COORDINATES_MISMATCH",
                            f"{label}: candidate arrays raw coordinate digest mismatch",
                        )
                except (TypeError, ValueError):
                    _add_failure(
                        failures,
                        "CANDIDATE_ARRAYS_COORDINATES_MISMATCH",
                        f"{label}: candidate arrays raw_coordinates are invalid",
                    )
            if array.get("casf_file_sha256") != CASF_FILE_SHA256[cid]:
                _add_failure(
                    failures,
                    "CANDIDATE_SOURCE_PIN_MISMATCH",
                    f"{label}: candidate arrays casf_file_sha256 differs from pin",
                )
            if array.get("rev7_mapping_sha256") != REV7_MAPPING_SHA256[cid]:
                _add_failure(
                    failures,
                    "CANDIDATE_SOURCE_PIN_MISMATCH",
                    f"{label}: candidate arrays rev7_mapping_sha256 differs from pin",
                )
            if array.get("preparation_policy") != EXPECTED_PREPARATION_POLICY:
                _add_failure(
                    failures,
                    "CANDIDATE_SOURCE_PIN_MISMATCH",
                    f"{label}: candidate arrays preparation policy mismatch",
                )

        info.update(
            {
                "atom_count": atom_count,
                "heavy_atom_count": heavy_count,
                "hydrogen_count": hydrogen_count,
                "total_formal_charge": source.get("total_formal_charge"),
                "topology_sha256": digests.get("topology_sha256"),
                "coordinates_sha256": digests.get("coordinates_sha256"),
                "prepared_coordinate_sha256": source.get("prepared_coordinate_sha256"),
                "hydrogen_parent_map_sha256": source.get("hydrogen_parent_map_sha256"),
                "casf_file_sha256": source.get("casf_file_sha256"),
                "rev7_mapping_sha256": source.get("rev7_mapping_sha256"),
                "source_record_sha256": source_sha,
            }
        )
        result[cid] = info
    return result


def _audit_receptor_and_reference(
    root: Path,
    manifest: Mapping[str, Any],
    failures: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    receptor_info: dict[str, Any] = {}
    reference_info: dict[str, Any] = {}
    _rr, receptor, _rt, receptor_topology, receptor_coordinates = _load_molecule_parts(
        root / "receptor", "receptor", failures
    )
    if receptor is not None and receptor_topology is not None:
        md = manifest.get("molecule_digests", {}).get("receptor", {})
        if receptor.get("molecule_kind") != "receptor" or receptor.get("id") != TARGET_ID:
            _add_failure(
                failures,
                "RECEPTOR_RECORD_INVALID",
                "receptor record id/molecule_kind mismatch",
            )
        if (
            receptor.get("atom_count") != EXPECTED_RECEPTOR_ATOM_COUNT
            or receptor.get("heavy_atom_count") != EXPECTED_RECEPTOR_ATOM_COUNT
            or receptor.get("explicit_hydrogen_count") != 0
        ):
            _add_failure(
                failures,
                "RECEPTOR_ATOM_COUNT_MISMATCH",
                "receptor atom count must be 4162 all-heavy atoms",
                actual=receptor.get("atom_count"),
            )
        source = receptor.get("source_record", {})
        if not isinstance(source, Mapping):
            source = {}
        if _canonical_sha256(source) != receptor.get("source_record_sha256"):
            _add_failure(
                failures,
                "RECEPTOR_SOURCE_RECORD_DIGEST_MISMATCH",
                "receptor source_record_sha256 does not match the source record",
            )
        if (
            source.get("target_id") != TARGET_ID
            or source.get("receptor_system_sha256") != EXPECTED_RECEPTOR_SYSTEM_SHA256
            or source.get("receptor_coordinates_sha256")
            != EXPECTED_RECEPTOR_COORDINATES_SHA256
            or source.get("pocket_definition_sha256")
            != EXPECTED_POCKET_DEFINITION_SHA256
        ):
            _add_failure(
                failures,
                "RECEPTOR_BINDING_MISMATCH",
                "receptor source binding pins differ from the approved run",
            )
        digests = receptor.get("digests", {})
        if digests.get("coordinates_sha256") != md.get("coordinates_sha256"):
            _add_failure(
                failures,
                "RECEPTOR_COORDINATES_DIGEST_MISMATCH",
                "receptor record/manifest coordinate digest mismatch",
            )
        positions = _coordinates_checks(
            receptor_coordinates,
            "receptor",
            failures,
            expected_atoms=EXPECTED_RECEPTOR_ATOM_COUNT,
        )
        if positions is not None:
            if _array_coordinate_digest(positions) != digests.get("coordinates_sha256"):
                _add_failure(
                    failures,
                    "RECEPTOR_COORDINATES_DIGEST_MISMATCH",
                    "receptor coordinate array digest differs from record",
                )
            if _coordinate_digest(positions.tolist()) != source.get(
                "receptor_coordinates_sha256"
            ):
                _add_failure(
                    failures,
                    "RECEPTOR_COORDINATES_DIGEST_MISMATCH",
                    "receptor source_record coordinate digest differs from the array",
                )
            recomputed = _independent_artifact_digests(
                receptor_topology, positions, receptor
            )
            if recomputed is None:
                _add_failure(
                    failures,
                    "RECEPTOR_ARTIFACT_DIGEST_MISMATCH",
                    "receptor artifact digests could not be independently recomputed",
                )
            else:
                for name, expected_sha in recomputed.items():
                    if digests.get(name) != expected_sha:
                        _add_failure(
                            failures,
                            "RECEPTOR_ARTIFACT_DIGEST_MISMATCH",
                            f"receptor record digest {name} differs from the "
                            "independent recomputation",
                            digest=name,
                        )
        topology_info = _topology_basic_checks(
            receptor_topology,
            "receptor",
            failures,
            expected_atoms=EXPECTED_RECEPTOR_ATOM_COUNT,
            expected_bonds=EXPECTED_RECEPTOR_BOND_COUNT,
            chemistry=False,
        )
        if (
            _sha256_file(root / "receptor" / "topology.json")
            != md.get("topology_sha256")
            or digests.get("topology_sha256") != md.get("topology_sha256")
        ):
            _add_failure(
                failures,
                "RECEPTOR_TOPOLOGY_DIGEST_MISMATCH",
                "receptor topology digest mismatch",
            )
        receptor_info = {
            "atom_count": receptor.get("atom_count"),
            "heavy_atom_count": receptor.get("heavy_atom_count"),
            "bond_count": topology_info.get("bond_count"),
            "system_sha256": source.get("receptor_system_sha256"),
            "coordinates_sha256": source.get("receptor_coordinates_sha256"),
            "pocket_definition_sha256": source.get("pocket_definition_sha256"),
        }

    _fr, reference, _ft, reference_topology, reference_coordinates = _load_molecule_parts(
        root / "reference", "reference", failures
    )
    if reference is not None and reference_topology is not None:
        md = manifest.get("molecule_digests", {}).get("reference", {})
        if (
            reference.get("id") != EXPECTED_REFERENCE_LIGAND_KEY
            or reference.get("molecule_kind") != "ligand"
        ):
            _add_failure(
                failures,
                "REFERENCE_RECORD_INVALID",
                "reference record ligand key/kind mismatch",
            )
        if (
            reference.get("atom_count") != EXPECTED_REFERENCE_ATOM_COUNT
            or reference.get("heavy_atom_count") != EXPECTED_REFERENCE_ATOM_COUNT
            or reference.get("explicit_hydrogen_count") != 0
        ):
            _add_failure(
                failures,
                "REFERENCE_ATOM_COUNT_MISMATCH",
                "reference atom count must be 18 heavy atoms",
                actual=reference.get("atom_count"),
            )
        source = reference.get("source_record", {})
        if not isinstance(source, Mapping):
            source = {}
        if _canonical_sha256(source) != reference.get("source_record_sha256"):
            _add_failure(
                failures,
                "REFERENCE_SOURCE_RECORD_DIGEST_MISMATCH",
                "reference source_record_sha256 does not match the source record",
            )
        if (
            source.get("reference_atom_count") != EXPECTED_REFERENCE_ATOM_COUNT
            or source.get("reference_coordinate_sha256")
            != EXPECTED_REFERENCE_COORDINATES_SHA256
        ):
            _add_failure(
                failures,
                "REFERENCE_BINDING_MISMATCH",
                "reference source_record atom count/coordinate digest mismatch",
            )
        reference_atoms = reference_topology.get("atoms")
        if isinstance(reference_atoms, list):
            derived_order = [
                ELEMENT_SYMBOLS.get(atom.get("atomic_number"))
                for atom in reference_atoms
                if isinstance(atom, Mapping)
            ]
            if source.get("reference_atom_order") != derived_order:
                _add_failure(
                    failures,
                    "REFERENCE_BINDING_MISMATCH",
                    "reference source_record atom order differs from the topology",
                )
            if (
                isinstance(source.get("record"), Mapping)
                and source["record"].get("mapping_sha256")
                != EXPECTED_REFERENCE_MAPPING_SHA256
            ):
                _add_failure(
                    failures,
                    "REFERENCE_BINDING_MISMATCH",
                    "reference source_record mapping digest differs from the pin",
                )
        reference_topology_info = _topology_basic_checks(
            reference_topology,
            "reference",
            failures,
            expected_atoms=EXPECTED_REFERENCE_ATOM_COUNT,
            expected_bonds=EXPECTED_REFERENCE_BOND_COUNT,
            chemistry=False,
        )
        if reference_topology_info:
            element_counts = reference_topology_info.get("element_counts", {})
            if element_counts != dict(EXPECTED_REFERENCE_COMPOSITION):
                _add_failure(
                    failures,
                    "REFERENCE_BINDING_MISMATCH",
                    "reference heavy composition differs from C15N2O",
                    actual=element_counts,
                )
            if reference_topology_info.get("hydrogen_count") != 0:
                _add_failure(
                    failures,
                    "REFERENCE_BINDING_MISMATCH",
                    "reference artifact must be the 18-heavy-atom representation",
                    actual=reference_topology_info.get("hydrogen_count"),
                )
            if (
                reference_topology_info.get("total_formal_charge")
                != EXPECTED_REFERENCE_FORMAL_CHARGE
            ):
                _add_failure(
                    failures,
                    "REFERENCE_BINDING_MISMATCH",
                    "reference heavy-atom net formal charge differs from 0",
                )
        digests = reference.get("digests", {})
        if digests.get("coordinates_sha256") != md.get("coordinates_sha256"):
            _add_failure(
                failures,
                "REFERENCE_COORDINATES_DIGEST_MISMATCH",
                "reference record/manifest coordinate digest mismatch",
            )
        positions = _coordinates_checks(
            reference_coordinates,
            "reference",
            failures,
            expected_atoms=EXPECTED_REFERENCE_ATOM_COUNT,
        )
        if positions is not None:
            if _array_coordinate_digest(positions) != digests.get("coordinates_sha256"):
                _add_failure(
                    failures,
                    "REFERENCE_COORDINATES_DIGEST_MISMATCH",
                    "reference coordinate array digest differs from record",
                )
            if _coordinate_digest(positions.tolist()) != EXPECTED_REFERENCE_COORDINATES_SHA256:
                _add_failure(
                    failures,
                    "REFERENCE_COORDINATES_DIGEST_MISMATCH",
                    "reference coordinate digest differs from the pinned digest",
                )
            recomputed = _independent_artifact_digests(
                reference_topology, positions, reference
            )
            if recomputed is None:
                _add_failure(
                    failures,
                    "REFERENCE_ARTIFACT_DIGEST_MISMATCH",
                    "reference artifact digests could not be independently recomputed",
                )
            else:
                for name, expected_sha in recomputed.items():
                    if digests.get(name) != expected_sha:
                        _add_failure(
                            failures,
                            "REFERENCE_ARTIFACT_DIGEST_MISMATCH",
                            f"reference record digest {name} differs from the "
                            "independent recomputation",
                            digest=name,
                        )
        reference_manifest_entry = manifest.get("reference", {})
        record_entry = (
            reference_manifest_entry.get("record", {})
            if isinstance(reference_manifest_entry, Mapping)
            else {}
        )
        if (
            reference_manifest_entry.get("ligand_key") != EXPECTED_REFERENCE_LIGAND_KEY
            or not isinstance(record_entry, Mapping)
            or record_entry.get("mapping_sha256") != EXPECTED_REFERENCE_MAPPING_SHA256
        ):
            _add_failure(
                failures,
                "REFERENCE_MAPPING_MISMATCH",
                "reference manifest key/mapping digest mismatch",
            )
        reference_info = {
            "ligand_key": reference.get("id"),
            "atom_count": reference.get("atom_count"),
            "heavy_atom_count": reference.get("heavy_atom_count"),
            "coordinates_sha256": reference.get("digests", {}).get("coordinates_sha256"),
        }
    return receptor_info, reference_info


def _audit_result(
    root: Path,
    manifest: Mapping[str, Any],
    manifest_sha: str,
    ligand_info: Mapping[str, Any],
    failures: list[dict[str, Any]],
) -> dict[str, Any]:
    info: dict[str, Any] = {}
    raw, wrapper, error = _load_json_file(root / "result.json")
    if error is not None or not isinstance(wrapper, dict):
        _add_failure(
            failures,
            "RESULT_WRAPPER_INVALID",
            f"result.json is not valid: {error or 'not an object'}",
        )
        return info
    if wrapper.get("contract") != RUNNER_CONTRACT or wrapper.get("kind") != "preparation-run-result":
        _add_failure(
            failures,
            "RESULT_CONTRACT_MISMATCH",
            "result.json contract/kind mismatch",
        )
    body = wrapper.get("result")
    if not isinstance(body, dict):
        _add_failure(
            failures,
            "RESULT_BODY_INVALID",
            "result.json result body is not an object",
        )
        return info
    if wrapper.get("result_sha256") != _canonical_sha256(body):
        _add_failure(
            failures,
            "RESULT_SHA256_MISMATCH",
            "result.json result_sha256 does not match the canonical result body",
        )
    if manifest.get("result_sha256") != wrapper.get("result_sha256"):
        _add_failure(
            failures,
            "RESULT_SHA256_MISMATCH",
            "manifest result_sha256 differs from result.json",
        )
    if raw is not None and manifest.get("result_file_sha256") != _sha256_bytes(raw):
        _add_failure(
            failures,
            "RESULT_SHA256_MISMATCH",
            "manifest result_file_sha256 differs from result.json bytes",
        )
    if wrapper.get("scorer_status") != "BLOCKED":
        _add_failure(
            failures,
            "RESULT_SCORER_STATE",
            "result.json scorer_status must be BLOCKED",
            actual=wrapper.get("scorer_status"),
        )
    if wrapper.get("preparation_binding_sha256") != body.get(
        "preparation_binding_sha256"
    ):
        _add_failure(
            failures,
            "RESULT_CONTRACT_MISMATCH",
            "result.json preparation_binding_sha256 differs from the result body",
        )
    expected_counts = {
        "candidate_count": 4,
        "attempted_count": 4,
        "completed_count": 4,
        "failed_count": 0,
        "not_run_count": 0,
    }
    for field, expected in expected_counts.items():
        if body.get(field) != expected:
            _add_failure(
                failures,
                "RESULT_COUNTS_MISMATCH",
                f"result body {field} differs from {expected}",
                actual=body.get(field),
            )
    if body.get("status") != "COMPLETED":
        _add_failure(
            failures,
            "RESULT_STATUS_MISMATCH",
            "result body status must be COMPLETED",
            actual=body.get("status"),
        )
    if body.get("preparation_policy") != EXPECTED_PREPARATION_POLICY:
        _add_failure(
            failures,
            "RESULT_CONTRACT_MISMATCH",
            "result body preparation_policy mismatch",
        )
    if body.get("scorer_called") is not False or body.get("scorer_status") != "BLOCKED":
        _add_failure(
            failures,
            "RESULT_SCORER_STATE",
            "result body must record scorer_called=false and scorer_status=BLOCKED",
        )
    if (
        body.get("evaluator_calls_before") != EXPECTED_EVALUATOR_CALLS
        or body.get("evaluator_calls_after") != EXPECTED_EVALUATOR_CALLS
    ):
        _add_failure(
            failures,
            "RESULT_EVALUATOR_CALLS_CHANGED",
            "result evaluator calls differ from the frozen 104/104 counters",
            before=body.get("evaluator_calls_before"),
            after=body.get("evaluator_calls_after"),
        )
    failures_list = body.get("failures")
    if failures_list != []:
        _add_failure(
            failures,
            "RESULT_CONTRACT_MISMATCH",
            "result body failures must be empty for a complete run",
            actual=failures_list,
        )
    artifacts = wrapper.get("artifacts")
    if not isinstance(artifacts, Mapping):
        _add_failure(
            failures,
            "RESULT_CONTRACT_MISMATCH",
            "result.json artifacts reference is missing",
        )
    else:
        if (
            artifacts.get("artifact_manifest_contract") != MANIFEST_CONTRACT
            or artifacts.get("complete") is not True
            or artifacts.get("status") != "COMPLETED"
            or artifacts.get("counts", {}).get("required_candidates") != 4
            or artifacts.get("counts", {}).get("completed_candidates") != 4
            or artifacts.get("counts", {}).get("failed_candidates") != 0
            or artifacts.get("counts", {}).get("not_run_candidates") != 0
            or artifacts.get("candidate_statuses")
            != {cid: "COMPLETED" for cid in FIXED_CANDIDATE_IDS}
        ):
            _add_failure(
                failures,
                "RESULT_CONTRACT_MISMATCH",
                "result.json artifacts reference differs from a complete run",
            )
        if artifacts.get("molecule_digests") != manifest.get("molecule_digests"):
            _add_failure(
                failures,
                "RESULT_CONTRACT_MISMATCH",
                "result.json artifacts molecule_digests differ from the manifest",
            )
        if artifacts.get("receptor_target_id") != TARGET_ID:
            _add_failure(
                failures,
                "RESULT_CONTRACT_MISMATCH",
                "result.json artifacts receptor_target_id mismatch",
            )
        if artifacts.get("reference_ligand_key") != EXPECTED_REFERENCE_LIGAND_KEY:
            _add_failure(
                failures,
                "RESULT_CONTRACT_MISMATCH",
                "result.json artifacts reference_ligand_key mismatch",
            )

    claim_raw, claim, claim_error = _load_json_file(root / "claim_receipt.json")
    if claim_error is not None or not isinstance(claim, dict):
        _add_failure(
            failures,
            "RESULT_CLAIM_MISMATCH",
            f"claim_receipt.json is not valid: {claim_error or 'not an object'}",
        )
    else:
        if body.get("claim_receipt") != claim:
            _add_failure(
                failures,
                "RESULT_CLAIM_MISMATCH",
                "result body claim_receipt differs from claim_receipt.json",
            )
        approval_path = root / "approval.json"
        approval_raw, approval_doc, _approval_error = _load_json_file(approval_path)
        if approval_path.is_file() and isinstance(approval_doc, dict):
            if claim.get("approval_sha256") != _canonical_sha256(approval_doc):
                _add_failure(
                    failures,
                    "RESULT_CLAIM_MISMATCH",
                    "claim approval_sha256 differs from the canonical approval digest",
                )
            if claim.get("approval_nonce") != approval_doc.get("approval_nonce"):
                _add_failure(
                    failures,
                    "RESULT_CLAIM_MISMATCH",
                    "claim approval_nonce differs from approval.json",
                )
            if claim.get("approval_id") != approval_doc.get("approval_id"):
                _add_failure(
                    failures,
                    "RESULT_CLAIM_MISMATCH",
                    "claim approval_id differs from approval.json",
                )
        if approval_raw is not None and manifest.get("approval_file_sha256") != _sha256_bytes(
            approval_raw
        ):
            _add_failure(
                failures,
                "MOLECULE_FILE_DIGEST_MISMATCH",
                "manifest approval_file_sha256 differs from approval.json",
            )
        if claim.get("claim_sha256") != manifest.get("run_identity", {}).get(
            "claim_sha256"
        ):
            _add_failure(
                failures,
                "RESULT_CLAIM_MISMATCH",
                "claim claim_sha256 differs from the manifest run_identity",
            )
        if claim_raw is not None and manifest.get("claim_receipt_file_sha256") != _sha256_bytes(
            claim_raw
        ):
            _add_failure(
                failures,
                "RESULT_CLAIM_MISMATCH",
                "manifest claim_receipt_file_sha256 differs from claim_receipt.json",
            )

    actual_ids = []
    rows = body.get("candidates")
    if not isinstance(rows, list):
        _add_failure(
            failures,
            "RESULT_CANDIDATE_ORDER_MISMATCH",
            "result body candidates must be a list",
        )
        rows = []
    for row in rows:
        if isinstance(row, Mapping):
            actual_ids.append(row.get("candidate_id"))
    if tuple(actual_ids) != FIXED_CANDIDATE_IDS:
        _add_failure(
            failures,
            "RESULT_CANDIDATE_ORDER_MISMATCH",
            "result candidate order differs from the frozen order",
            actual=actual_ids,
        )
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        cid = row.get("candidate_id")
        if cid not in ligand_info:
            continue
        info.setdefault("candidate_rows", {})[cid] = {
            "status": row.get("status"),
            "failure": row.get("failure"),
            "casf_file_sha256": row.get("casf_file_sha256"),
            "rev7_mapping_sha256": row.get("rev7_mapping_sha256"),
            "prepared_ligand_sha256": row.get("prepared_ligand_sha256"),
            "prepared_coordinate_sha256": row.get("prepared_coordinate_sha256"),
            "hydrogen_parent_map": row.get("hydrogen_parent_map"),
            "prepared_atom_order": row.get("prepared_atom_order"),
            "raw_atom_order": row.get("raw_atom_order"),
            "raw_coordinate_sha256": row.get("raw_coordinate_sha256"),
            "receptor_coordinates_sha256": row.get("receptor_coordinates_sha256"),
            "reference_coordinates_sha256": row.get("reference_coordinates_sha256"),
            "reference_mapping_sha256": row.get("reference_mapping_sha256"),
        }
        expected = ligand_info[cid]
        if row.get("status") != "COMPLETED" or row.get("failure") is not None:
            _add_failure(
                failures,
                "RESULT_CANDIDATE_ROW_MISMATCH",
                f"result candidate {cid} is not COMPLETED with no failure",
            )
        comparisons = (
            ("casf_file_sha256", expected.get("casf_file_sha256")),
            ("rev7_mapping_sha256", expected.get("rev7_mapping_sha256")),
            ("prepared_ligand_sha256", expected.get("source_record_sha256")),
            ("prepared_coordinate_sha256", expected.get("prepared_coordinate_sha256")),
            ("hydrogen_parent_map_sha256", expected.get("hydrogen_parent_map_sha256")),
        )
        for field, expected_value in comparisons:
            actual_value = row.get(field)
            if field == "hydrogen_parent_map_sha256":
                actual_value = _canonical_sha256(
                    {
                        "contract": HYDROGEN_PARENT_MAP_CONTRACT,
                        "pairs": [
                            [int(hydrogen), int(parent)]
                            for hydrogen, parent in row.get("hydrogen_parent_map", [])
                        ],
                    }
                )
            if actual_value != expected_value:
                _add_failure(
                    failures,
                    "RESULT_CANDIDATE_ROW_MISMATCH",
                    f"result candidate {cid} {field} differs from the stored artifact",
                )
        if (
            row.get("receptor_coordinates_sha256") != EXPECTED_RECEPTOR_COORDINATES_SHA256
            or row.get("reference_coordinates_sha256")
            != EXPECTED_REFERENCE_COORDINATES_SHA256
            or row.get("reference_mapping_sha256") != EXPECTED_REFERENCE_MAPPING_SHA256
        ):
            _add_failure(
                failures,
                "RESULT_CANDIDATE_ROW_MISMATCH",
                f"result candidate {cid} receptor/reference binding digests mismatch",
            )
        raw_size = 0
        if ligand_info[cid].get("atom_count") != EXPECTED_ATOM_COUNT:
            raw_size += 1
        del raw_size
    if (
        body.get("receptor_coordinates_sha256") != EXPECTED_RECEPTOR_COORDINATES_SHA256
        or body.get("receptor_system_sha256") != EXPECTED_RECEPTOR_SYSTEM_SHA256
        or body.get("reference_coordinates_sha256")
        != EXPECTED_REFERENCE_COORDINATES_SHA256
        or body.get("reference_mapping_sha256") != EXPECTED_REFERENCE_MAPPING_SHA256
    ):
        _add_failure(
            failures,
            "RESULT_CANDIDATE_ROW_MISMATCH",
            "result body receptor/reference binding digests mismatch",
        )
    info.update(
        {
            "status": body.get("status"),
            "scorer_called": body.get("scorer_called"),
            "evaluator_calls_before": body.get("evaluator_calls_before"),
            "evaluator_calls_after": body.get("evaluator_calls_after"),
            "result_sha256": wrapper.get("result_sha256"),
            "manifest_sha256": manifest_sha,
            "candidate_ids": actual_ids,
        }
    )
    return info


def _audit_progress_and_receptor_reference(
    root: Path,
    failures: list[dict[str, Any]],
) -> None:
    _raw, progress, error = _load_json_file(root / "progress.json")
    if error is not None or not isinstance(progress, dict):
        _add_failure(
            failures,
            "PROGRESS_BINDING_MISMATCH",
            f"progress.json is not valid: {error or 'not an object'}",
        )
    else:
        if progress.get("candidate_ids") != list(FIXED_CANDIDATE_IDS):
            _add_failure(
                failures,
                "PROGRESS_BINDING_MISMATCH",
                "progress.json candidate order differs from the frozen order",
            )
        if (
            progress.get("receptor_coordinates_sha256")
            != EXPECTED_RECEPTOR_COORDINATES_SHA256
            or progress.get("receptor_system_sha256") != EXPECTED_RECEPTOR_SYSTEM_SHA256
            or progress.get("reference_coordinates_sha256")
            != EXPECTED_REFERENCE_COORDINATES_SHA256
            or progress.get("reference_mapping_sha256") != EXPECTED_REFERENCE_MAPPING_SHA256
        ):
            _add_failure(
                failures,
                "PROGRESS_BINDING_MISMATCH",
                "progress.json receptor/reference binding digests mismatch",
            )
        statuses = progress.get("candidates")
        if isinstance(statuses, list):
            ids = [
                row.get("candidate_id")
                for row in statuses
                if isinstance(row, Mapping)
            ]
            if ids != list(FIXED_CANDIDATE_IDS):
                _add_failure(
                    failures,
                    "PROGRESS_BINDING_MISMATCH",
                    "progress.json candidate rows are reordered or incomplete",
                )
            for row in statuses:
                if isinstance(row, Mapping) and row.get("status") != "COMPLETED":
                    _add_failure(
                        failures,
                        "PROGRESS_BINDING_MISMATCH",
                        f"progress.json candidate {row.get('candidate_id')} is not COMPLETED",
                    )
    _raw, reference_binding, error = _load_json_file(root / "receptor_reference.json")
    if error is not None or not isinstance(reference_binding, dict):
        _add_failure(
            failures,
            "PROGRESS_BINDING_MISMATCH",
            f"receptor_reference.json is not valid: {error or 'not an object'}",
        )
    else:
        if (
            reference_binding.get("receptor_atom_count") != EXPECTED_RECEPTOR_ATOM_COUNT
            or reference_binding.get("reference_atom_count")
            != EXPECTED_REFERENCE_ATOM_COUNT
        ):
            _add_failure(
                failures,
                "PROGRESS_BINDING_MISMATCH",
                "receptor_reference.json atom counts mismatch",
            )
        if (
            reference_binding.get("receptor_system_sha256")
            != EXPECTED_RECEPTOR_SYSTEM_SHA256
            or reference_binding.get("prepared_coordinate_sha256")
            != EXPECTED_RECEPTOR_COORDINATES_SHA256
            or reference_binding.get("reference_coordinate_sha256")
            != EXPECTED_REFERENCE_COORDINATES_SHA256
            or reference_binding.get("reference_mapping_sha256")
            != EXPECTED_REFERENCE_MAPPING_SHA256
            or reference_binding.get("pocket_definition_sha256")
            != EXPECTED_POCKET_DEFINITION_SHA256
        ):
            _add_failure(
                failures,
                "PROGRESS_BINDING_MISMATCH",
                "receptor_reference.json binding digests mismatch",
            )


# ---------------------------------------------------------------------------
# Layer 3: SF-1B preconditions
# ---------------------------------------------------------------------------


def _audit_preconditions(
    root: Path,
    manifest: Mapping[str, Any],
    manifest_info: Mapping[str, Any],
    ligand_info: Mapping[str, Any],
    receptor_info: Mapping[str, Any],
    reference_info: Mapping[str, Any],
    result_info: Mapping[str, Any],
    failures: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    approval_path = root / "approval.json"
    _raw, approval, approval_error = _load_json_file(approval_path)
    checks: dict[str, bool] = {}
    if isinstance(approval, dict) and approval_error is None:
        checks["approval_present"] = True
        checks["approval_approved"] = approval.get("status") == "APPROVED"
        checks["approval_id_matches"] = (
            approval.get("approval_id")
            == manifest.get("run_identity", {}).get("approval_id")
            == result_info.get("approval_id", approval.get("approval_id"))
        )
        checks["approval_candidate_order"] = approval.get("candidate_ids") == list(
            FIXED_CANDIDATE_IDS
        )
        checks["approval_preparation_policy"] = (
            approval.get("preparation_policy") == EXPECTED_PREPARATION_POLICY
        )
        checks["approval_reference_mapping_pin"] = (
            approval.get("reference_mapping_sha256")
            == EXPECTED_REFERENCE_MAPPING_SHA256
        )
        checks["approval_evaluator_baseline"] = (
            approval.get("evaluator_global_calls_before") == EXPECTED_EVALUATOR_CALLS
        )
        checks["approval_casf_pins"] = approval.get("casf_file_sha256_by_candidate") == CASF_FILE_SHA256
        checks["approval_rev7_pins"] = (
            approval.get("rev7_mapping_sha256_by_candidate") == REV7_MAPPING_SHA256
        )
        if approval.get("status") != "APPROVED":
            _add_failure(
                failures,
                "SF1B_PRECONDITION_MISMATCH",
                "approval.json status is not APPROVED",
                check="approval_approved",
            )
    else:
        _add_failure(
            failures,
            "SF1B_PRECONDITION_MISMATCH",
            f"approval.json is missing or invalid: {approval_error or 'not an object'}",
            check="approval_present",
        )
        for key in (
            "approval_present",
            "approval_approved",
            "approval_id_matches",
            "approval_candidate_order",
            "approval_preparation_policy",
            "approval_reference_mapping_pin",
            "approval_evaluator_baseline",
            "approval_casf_pins",
            "approval_rev7_pins",
        ):
            checks[key] = False

    checks["manifest_complete"] = (
        manifest_info.get("complete") is True
        and manifest_info.get("status") == "COMPLETED"
    )
    checks["candidate_order_fixed"] = (
        manifest.get("required_candidate_ids") == list(FIXED_CANDIDATE_IDS)
        and tuple(manifest_info.get("required_candidate_ids") or ())
        == FIXED_CANDIDATE_IDS
        and tuple(result_info.get("candidate_ids") or ()) == FIXED_CANDIDATE_IDS
    )
    checks["candidate_counts_complete"] = (
        manifest_info.get("counts", {}).get("required_candidates") == 4
        and manifest_info.get("counts", {}).get("completed_candidates") == 4
        and manifest_info.get("counts", {}).get("failed_candidates") == 0
        and manifest_info.get("counts", {}).get("not_run_candidates") == 0
    )
    checks["candidate_atom_counts"] = all(
        ligand_info.get(cid, {}).get("atom_count") == EXPECTED_ATOM_COUNT
        and ligand_info.get(cid, {}).get("heavy_atom_count")
        == EXPECTED_HEAVY_ATOM_COUNT
        and ligand_info.get(cid, {}).get("hydrogen_count")
        == EXPECTED_HYDROGEN_COUNT
        and ligand_info.get(cid, {}).get("total_formal_charge")
        == EXPECTED_FORMAL_CHARGE
        for cid in FIXED_CANDIDATE_IDS
    )
    checks["reference_binding"] = (
        reference_info.get("atom_count") == EXPECTED_REFERENCE_ATOM_COUNT
        and reference_info.get("heavy_atom_count") == EXPECTED_REFERENCE_ATOM_COUNT
        and reference_info.get("ligand_key") == EXPECTED_REFERENCE_LIGAND_KEY
    )
    checks["receptor_binding"] = (
        receptor_info.get("atom_count") == EXPECTED_RECEPTOR_ATOM_COUNT
        and receptor_info.get("system_sha256") == EXPECTED_RECEPTOR_SYSTEM_SHA256
        and receptor_info.get("coordinates_sha256")
        == EXPECTED_RECEPTOR_COORDINATES_SHA256
    )
    checks["preparation_policy"] = (
        manifest.get("run_identity", {}).get("preparation_policy")
        == EXPECTED_PREPARATION_POLICY
    )
    checks["approval_reference"] = (
        manifest.get("approval_file_sha256") is not None
        and isinstance(approval, dict)
        and manifest.get("approval_file_sha256") == _sha256_file(approval_path)
        and manifest.get("run_identity", {}).get("approval_sha256")
        == _canonical_sha256(approval)
    )
    checks["claim_reference"] = manifest.get("claim_receipt_file_sha256") is not None
    checks["failure_ledger_reference"] = (
        manifest.get("failure_ledger_file_sha256") is not None
        and manifest.get("failure_ledger_digest_sha256") is not None
    )
    checks["result_reference"] = manifest.get("result_file_sha256") is not None
    checks["scorer_called_false"] = (
        result_info.get("scorer_called") is False
    )
    checks["evaluator_calls_unchanged"] = (
        result_info.get("evaluator_calls_before") == EXPECTED_EVALUATOR_CALLS
        and result_info.get("evaluator_calls_after") == EXPECTED_EVALUATOR_CALLS
    )
    pin_status = manifest_info.get("pin_status")
    if pin_status == "MATCH":
        checks["static_manifest_sha_pinned"] = True
    elif pin_status == "MISMATCH":
        checks["static_manifest_sha_pinned"] = False
    else:
        checks["static_manifest_sha_pinned"] = True

    explicit_fields = any(
        key in json.dumps(manifest) or key in json.dumps(result_info)
        for key in ("sf1b_called", "sf1c_called")
    )
    checks["explicit_sf1bc_counters_present"] = explicit_fields
    if not explicit_fields:
        _add_warning(
            warnings,
            "SF1BC_NO_EXPLICIT_COUNTERS",
            "no explicit sf1b_called/sf1c_called fields found; reliance on "
            "scorer_called=false and unchanged evaluator counters",
        )

    if checks["candidate_counts_complete"] is False:
        _add_failure(
            failures,
            "SF1B_PRECONDITION_MISMATCH",
            "manifest candidate counts are not a complete four-candidate run",
            check="candidate_counts_complete",
        )
    if not checks["candidate_atom_counts"]:
        _add_failure(
            failures,
            "SF1B_PRECONDITION_MISMATCH",
            "stored ligand atom counts/net charge do not satisfy SF-1B preconditions",
            check="candidate_atom_counts",
        )
    if not checks["reference_binding"]:
        _add_failure(
            failures,
            "SF1B_PRECONDITION_MISMATCH",
            "reference ligand artifact does not satisfy SF-1B preconditions",
            check="reference_binding",
        )
    if not checks["manifest_complete"]:
        _add_failure(
            failures,
            "SF1B_PRECONDITION_MISMATCH",
            "artifact manifest is not complete",
            check="manifest_complete",
        )
    if not checks["candidate_order_fixed"]:
        _add_failure(
            failures,
            "SF1B_PRECONDITION_MISMATCH",
            "candidate order is not the frozen order",
            check="candidate_order_fixed",
        )
    if not checks["preparation_policy"]:
        _add_failure(
            failures,
            "SF1B_PRECONDITION_MISMATCH",
            "preparation policy is not preserve-explicit-h",
            check="preparation_policy",
        )
    if pin_status == "MISMATCH":
        _add_failure(
            failures,
            "SF1B_PRECONDITION_MISMATCH",
            "static SF-1A manifest digest does not match the pinned Wave 11 digest",
            check="static_manifest_sha_pinned",
        )

    ready = all(
        checks[name]
        for name in (
            "approval_present",
            "approval_approved",
            "approval_id_matches",
            "approval_candidate_order",
            "approval_preparation_policy",
            "approval_reference_mapping_pin",
            "approval_evaluator_baseline",
            "approval_casf_pins",
            "approval_rev7_pins",
            "manifest_complete",
            "candidate_order_fixed",
            "candidate_counts_complete",
            "candidate_atom_counts",
            "reference_binding",
            "receptor_binding",
            "preparation_policy",
            "approval_reference",
            "claim_reference",
            "failure_ledger_reference",
            "result_reference",
            "scorer_called_false",
            "evaluator_calls_unchanged",
            "static_manifest_sha_pinned",
        )
    )
    checks["ready"] = ready
    checks["explicit_sf1bc_counters_present"] = explicit_fields
    return {
        "ready": ready,
        "checks": checks,
        "approval_id": approval.get("approval_id") if isinstance(approval, dict) else None,
    }


# ---------------------------------------------------------------------------
# Layer 4: pure reentry rebuild and independent identity recomputation
# ---------------------------------------------------------------------------


def _import_reentry_modules() -> tuple[Any, Any, Any]:
    from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
    from betelgeuze_engine_v2.docking import r7_sf1a_artifact_store as store

    cli_path = REPO_ROOT / "tools" / "r7" / "run_sf1b_prepared_reentry.py"
    spec = importlib.util.spec_from_file_location("sf1b_reentry_w12_cli", cli_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {cli_path}")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    return prep, store, cli


def _walk_forbidden_keys(payload: Any, prefix: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            location = f"{prefix}/{key}"
            if isinstance(key, str) and key.lower() in FORBIDDEN_SCORE_FIELDS:
                hits.append(location)
            hits.extend(_walk_forbidden_keys(value, location))
    elif isinstance(payload, list):
        for index, value in enumerate(payload):
            hits.extend(_walk_forbidden_keys(value, f"{prefix}[{index}]"))
    return hits


def audit_reentry(
    root: Path,
    manifest_sha256: str,
    failures: list[dict[str, Any]],
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "performed": False,
        "native_scorer_calls": 0,
        "real_casf_loaded": False,
        "context_artifact_sha256": None,
        "proposal_identities": [],
        "worker_request_sha256": None,
        "reentry_payload_sha256": None,
        "independent_checks": {},
    }
    try:
        prep, store, cli = _import_reentry_modules()
    except Exception as exc:  # pragma: no cover - guarded for environment breakage
        _add_failure(
            failures,
            "SF1B_REENTRY_IMPORT_FAILED",
            f"cannot import pure SF-1B reentry modules: {type(exc).__name__}: {exc}",
        )
        return info
    try:
        payload = cli.build_reentry(str(root))
    except Exception as exc:
        _add_failure(
            failures,
            "SF1B_REENTRY_BUILD_FAILED",
            f"pure SF-1B reentry rebuild failed: {type(exc).__name__}: {exc}",
        )
        return info
    try:
        second = cli.build_reentry(str(root))
    except Exception as exc:
        _add_failure(
            failures,
            "SF1B_REENTRY_BUILD_FAILED",
            f"second pure SF-1B reentry rebuild failed: {type(exc).__name__}: {exc}",
        )
        return info
    info["performed"] = True
    if _canonical_sha256(payload) != _canonical_sha256(second):
        _add_failure(
            failures,
            "SF1B_REENTRY_UNSTABLE",
            "two consecutive pure reentry rebuilds produced different payloads",
        )
    if not isinstance(payload, dict):
        _add_failure(
            failures,
            "SF1B_REENTRY_CONTRACT_MISMATCH",
            "reentry payload is not an object",
        )
        return info
    info["reentry_payload_sha256"] = _canonical_sha256(payload)
    if (
        payload.get("contract") != REENTRY_CONTRACT
        or payload.get("target_id") != TARGET_ID
        or payload.get("status") != "PREPARED_CONTEXT_ONLY"
    ):
        _add_failure(
            failures,
            "SF1B_REENTRY_CONTRACT_MISMATCH",
            "reentry payload contract/target/status mismatch",
        )
    if payload.get("scorer_called") is not False or payload.get("evaluator_calls") != 0:
        _add_failure(
            failures,
            "SF1B_REENTRY_CONTRACT_MISMATCH",
            "reentry payload must record scorer_called=false/evaluator_calls=0",
        )
    if payload.get("source_manifest_sha256") != manifest_sha256:
        _add_failure(
            failures,
            "SF1B_REENTRY_CONTRACT_MISMATCH",
            "reentry source_manifest_sha256 differs from the audited manifest",
        )
    forbidden = _walk_forbidden_keys(payload)
    if forbidden:
        _add_failure(
            failures,
            "SF1B_REENTRY_FORBIDDEN_FIELD",
            "reentry payload contains scoring fields",
            fields=forbidden,
        )

    context = payload.get("context")
    if not isinstance(context, dict):
        _add_failure(
            failures,
            "SF1B_REENTRY_CONTEXT_MISMATCH",
            "reentry payload context is not an object",
        )
        return info
    info["context_artifact_sha256"] = context.get("artifact_sha256")
    if context.get("contract") != CONTEXT_CONTRACT:
        _add_failure(
            failures,
            "SF1B_REENTRY_CONTEXT_MISMATCH",
            "reentry context contract mismatch",
        )
    expected_artifact = {
        "contract": context.get("contract"),
        "target_id": context.get("target_id"),
        "receptor_system_id": (
            f"sf1b-receptor-{context.get('target_id')}-"
            f"{str(context.get('receptor_system_sha256'))[:16]}"
        ),
        "receptor_coordinates_sha256": context.get("receptor_coordinates_sha256"),
        "pocket_definition_sha256": context.get("pocket_definition_sha256"),
        "reference_sha256": context.get("reference_sha256"),
        "reference_coordinates_sha256": context.get("reference_coordinates_sha256"),
        "reference_identity_sha256": context.get("reference_identity_sha256"),
        "common_target_sha256": context.get("common_target_sha256"),
        "bound_set_digest_sha256": context.get("bound_set_digest_sha256"),
        "candidate_bindings": context.get("candidate_bindings"),
        "receptor_identity_sha256": context.get("receptor_identity_sha256"),
        "ligand_system_sha256": context.get("ligand_system_sha256"),
    }
    recomputed_artifact_sha = _canonical_sha256(expected_artifact)
    context_ok = recomputed_artifact_sha == context.get("artifact_sha256")
    info["independent_checks"]["context_artifact_sha256"] = context_ok
    if not context_ok:
        _add_failure(
            failures,
            "SF1B_REENTRY_CONTEXT_MISMATCH",
            "recomputed authenticated-context artifact digest differs from the payload",
            expected_sha256=context.get("artifact_sha256"),
            actual_sha256=recomputed_artifact_sha,
        )

    try:
        loaded = store.load_sf1a_run(root)
        fingerprint = prep.docking_proposal_fingerprint(loaded.bound)
    except Exception as exc:
        _add_failure(
            failures,
            "SF1B_REENTRY_BUILD_FAILED",
            f"independent reload for proposal identities failed: "
            f"{type(exc).__name__}: {exc}",
        )
        return info
    recomputed_identities: list[list[str]] = []
    for candidate, binding in zip(
        loaded.bound.candidates, loaded.bound.bindings, strict=True
    ):
        body = {
            "contract": PROPOSAL_BINDING_CONTRACT,
            "candidate_id": candidate.candidate_id,
            "docking_proposal_fingerprint_sha256": fingerprint,
            "authenticated_context_sha256": context.get("artifact_sha256"),
            "topology_sha256": candidate.topology_sha256,
            "charge_sha256": candidate.charge_sha256,
            "prepared_ligand_sha256": candidate.prepared_coordinate_sha256,
            "atom_count": binding.atom_count,
            "heavy_atom_count": binding.heavy_atom_count,
        }
        recomputed_identities.append([candidate.candidate_id, _canonical_sha256(body)])
    payload_identities = payload.get("proposal_identities")
    info["proposal_identities"] = payload_identities
    info["independent_checks"]["proposal_identities"] = (
        payload_identities == recomputed_identities
    )
    if payload_identities != recomputed_identities:
        _add_failure(
            failures,
            "SF1B_REENTRY_PROPOSAL_IDENTITY_MISMATCH",
            "proposal identities are not reproducible from the stored artifacts",
            expected=recomputed_identities,
            actual=payload_identities,
        )
    if isinstance(payload_identities, list) and [
        item[0] for item in payload_identities if isinstance(item, list) and len(item) == 2
    ] != list(FIXED_CANDIDATE_IDS):
        _add_failure(
            failures,
            "SF1B_REENTRY_PROPOSAL_IDENTITY_MISMATCH",
            "proposal identity candidate order differs from the frozen order",
        )

    worker = payload.get("worker_dry_run")
    if not isinstance(worker, dict):
        _add_failure(
            failures,
            "SF1B_REENTRY_WORKER_MISMATCH",
            "worker_dry_run is not an object",
        )
        return info
    native_payload = {
        "contract": NATIVE_WORKER_REQUEST_CONTRACT,
        "target_id": context.get("target_id"),
        "context": context,
        "candidates": [
            {
                "candidate_id": item[0],
                "proposal_identity_sha256": item[1],
            }
            for item in (payload_identities or [])
            if isinstance(item, list) and len(item) == 2
        ],
        "bound_set_digest_sha256": context.get("bound_set_digest_sha256"),
        "scorer_called": False,
        "evaluator_calls": 0,
    }
    recomputed_request_sha = _canonical_sha256(native_payload)
    recomputed_serialized = json.dumps(
        native_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    info["worker_request_sha256"] = worker.get("request_sha256")
    worker_checks = {
        "contract": worker.get("contract") == DRY_RUN_CONTRACT,
        "candidate_ids": worker.get("candidate_ids") == list(FIXED_CANDIDATE_IDS),
        "request_sha256": worker.get("request_sha256") == recomputed_request_sha,
        "serialized_bytes": worker.get("serialized_bytes")
        == len(recomputed_serialized.encode("utf-8")),
        "scorer_called": worker.get("scorer_called") is False,
        "evaluator_calls": worker.get("evaluator_calls") == 0,
    }
    info["independent_checks"]["worker_dry_run"] = worker_checks
    if not all(worker_checks.values()):
        _add_failure(
            failures,
            "SF1B_REENTRY_WORKER_MISMATCH",
            "worker_dry_run is not reproducible from its source payload",
            checks=worker_checks,
        )
    expected_digests = {
        "receptor_system_sha256": context.get("receptor_system_sha256"),
        "receptor_coordinates_sha256": context.get("receptor_coordinates_sha256"),
        "reference_coordinates_sha256": context.get("reference_coordinates_sha256"),
        "reference_mapping_sha256": EXPECTED_REFERENCE_MAPPING_SHA256,
    }
    if payload.get("artifact_digests") != expected_digests:
        _add_failure(
            failures,
            "SF1B_REENTRY_ARTIFACT_DIGEST_MISMATCH",
            "reentry artifact_digests differ from the audited context",
            expected=expected_digests,
            actual=payload.get("artifact_digests"),
        )
    return info


def _compare_stored_reentry(
    stored: Any,
    recomputed: Mapping[str, Any] | None,
    failures: list[dict[str, Any]],
) -> None:
    if not isinstance(stored, Mapping):
        _add_failure(
            failures,
            "SF1B_STORED_OUTPUT_MISMATCH",
            "stored reentry output is not a JSON object",
        )
        return
    forbidden = _walk_forbidden_keys(stored)
    if forbidden:
        _add_failure(
            failures,
            "SF1B_STORED_OUTPUT_MISMATCH",
            "stored reentry output contains scoring fields",
            fields=forbidden,
        )
    if recomputed is None:
        _add_failure(
            failures,
            "SF1B_STORED_OUTPUT_MISMATCH",
            "cannot compare stored reentry output: recomputation failed",
        )
        return
    for field in (
        "contract",
        "target_id",
        "source_manifest_sha256",
        "status",
        "scorer_called",
        "evaluator_calls",
        "context",
        "proposal_identities",
        "worker_dry_run",
        "artifact_digests",
    ):
        if stored.get(field) != recomputed.get(field):
            _add_failure(
                failures,
                "SF1B_STORED_OUTPUT_MISMATCH",
                f"stored reentry output field {field} differs from recomputation",
                field=field,
            )


# ---------------------------------------------------------------------------
# Driver and CLI
# ---------------------------------------------------------------------------


def run_audit(
    run_dir: str | Path,
    *,
    expected_manifest_sha256: str | None = None,
    reentry_json: str | Path | None = None,
    perform_reentry_rebuild: bool = True,
) -> dict[str, Any]:
    root = Path(run_dir)
    if not root.is_dir():
        raise InvalidInput(f"run directory does not exist: {root}")
    manifest, manifest_info, failures, warnings = audit_manifest(
        root, expected_manifest_sha256
    )
    receptors = _audit_receptor_and_reference(root, manifest or {}, failures)
    receptor_info, reference_info = receptors
    ligand_info = _audit_ligands(root, manifest or {}, failures)
    result_info = _audit_result(
        root, manifest or {}, manifest_info.get("sha256", ""), ligand_info, failures
    )
    _audit_progress_and_receptor_reference(root, failures)
    preconditions = _audit_preconditions(
        root,
        manifest or {},
        manifest_info,
        ligand_info,
        receptor_info,
        reference_info,
        result_info,
        failures,
        warnings,
    )
    recomputed: dict[str, Any] | None = None
    if perform_reentry_rebuild:
        reentry_info = audit_reentry(root, manifest_info.get("sha256", ""), failures)
    else:
        reentry_info = {
            "performed": False,
            "native_scorer_calls": 0,
            "real_casf_loaded": False,
            "skipped": "disabled by caller",
        }
    if reentry_json is not None:
        stored_raw, stored, error = _load_json_file(Path(reentry_json))
        del stored_raw
        if error is not None:
            _add_failure(
                failures,
                "SF1B_STORED_OUTPUT_MISMATCH",
                f"stored reentry output cannot be read: {error}",
            )
        else:
            if perform_reentry_rebuild:
                try:
                    _prep, _store, cli = _import_reentry_modules()
                    recomputed = cli.build_reentry(str(root))
                except Exception:
                    recomputed = None
            _compare_stored_reentry(stored, recomputed, failures)

    status = "PASS" if not failures else "FAIL"
    output = {
        "audit_contract": AUDIT_CONTRACT,
        "tool": TOOL_NAME,
        "run_dir": _display_path(root),
        "status": status,
        "exit_code": 0 if status == "PASS" else 3,
        "manifest": manifest_info,
        "summary": {
            "candidate_order": list(FIXED_CANDIDATE_IDS),
            "candidates": ligand_info,
            "receptor": receptor_info,
            "reference": reference_info,
            "result": result_info,
            "sf1b_preconditions": preconditions,
            "reentry": reentry_info,
            "safety": {
                "native_scorer_calls": 0,
                "real_casf_loaded": False,
                "docking_or_minimization": False,
                "writes_into_run_dir": False,
            },
        },
        "failures": failures,
        "warnings": warnings,
    }
    return output


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-dir", required=True, help="stored SF-1A run directory")
    parser.add_argument(
        "--expected-manifest-sha256",
        default=None,
        help="pinned SHA-256 of artifact_manifest.json (Wave 11 static pin)",
    )
    parser.add_argument(
        "--reentry-json",
        default=None,
        help="optional stored SF-1B reentry payload to compare with recomputation",
    )
    parser.add_argument("--json-out", default=None, help="write audit JSON to this path")
    parser.add_argument(
        "--skip-reentry-rebuild",
        action="store_true",
        help="skip the pure SF-1B reentry rebuild layer",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress the human-readable summary on stderr",
    )
    args = parser.parse_args(argv)
    try:
        output = run_audit(
            args.run_dir,
            expected_manifest_sha256=args.expected_manifest_sha256,
            reentry_json=args.reentry_json,
            perform_reentry_rebuild=not args.skip_reentry_rebuild,
        )
    except InvalidInput as exc:
        print(f"INVALID_INPUT: {exc}", file=sys.stderr)
        return 2
    if args.json_out:
        _write_json_atomic(Path(args.json_out), output)
    if not args.quiet:
        counts = len(output["failures"])
        print(
            f"SF-1B Wave 12 audit: {output['status']} "
            f"(failures={counts}, warnings={len(output['warnings'])}, "
            f"candidates={len(output['summary']['candidates'])}, "
            f"manifest_sha256={output['manifest'].get('sha256')})",
            file=sys.stderr,
        )
        for failure in output["failures"]:
            print(f"  FAIL {failure['code']}: {failure['message']}", file=sys.stderr)
        for warning in output["warnings"]:
            print(f"  WARN {warning['code']}: {warning['message']}", file=sys.stderr)
    return int(output["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
