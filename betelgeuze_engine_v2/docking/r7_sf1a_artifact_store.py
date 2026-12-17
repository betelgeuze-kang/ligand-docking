"""SF-1A artifact store: complete reconstruction + fail-closed manifest.

This module persists the complete SF-1A preparation records (receptor, pinned
reference ligand, and every prepared candidate ligand) under one run directory
using the molecule artifact serializer from
``r7_sf1a_molecule_artifact``.  It also writes a deterministic
``artifact_manifest.json`` that binds every run file and every molecule digest,
and exposes a loader that reconstructs all records without touching the
original CASF files.

The store is intentionally strict: a partial/failed candidate is recorded in
``failure_ledger.json`` and the manifest is published with ``complete=false``;
``load_sf1a_run`` rejects that manifest instead of presenting a valid-looking
complete run.  All writes are canonical JSON (no pickle) and atomic.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import MISSING, dataclass, fields
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import r7_1gpk_preparation as prep
from . import r7_sf1a_molecule_artifact as molecule_artifact

SF1A_ARTIFACT_STORE_CONTRACT = "r7-sf1a-artifact-store/1.0.0"
SF1A_ARTIFACT_MANIFEST_CONTRACT = "r7-sf1a-artifact-manifest/1.0.0"
SF1A_REFERENCE_RECORD_CONTRACT = "r7-sf1a-reference-record/1.0.0"
SF1A_RUNNER_CONTRACT = "r7-sf1a-preparation-runner/1.0.0"

MANIFEST_FILENAME = "artifact_manifest.json"
APPROVAL_FILENAME = "approval.json"
CLAIM_RECEIPT_FILENAME = "claim_receipt.json"
RESULT_FILENAME = "result.json"
FAILURE_LEDGER_FILENAME = "failure_ledger.json"

ARTIFACT_MANIFEST_MISSING = "ARTIFACT_MANIFEST_MISSING"
ARTIFACT_MANIFEST_INVALID = "ARTIFACT_MANIFEST_INVALID"
ARTIFACT_MANIFEST_INCOMPLETE = "ARTIFACT_MANIFEST_INCOMPLETE"
ARTIFACT_VERIFY_FAILED = "ARTIFACT_VERIFY_FAILED"
ARTIFACT_STORE_FAILED = "ARTIFACT_STORE_FAILED"
CANDIDATE_ARTIFACT_PERSISTENCE_FAILED = "CANDIDATE_ARTIFACT_PERSISTENCE_FAILED"

CANDIDATE_STATUSES = ("COMPLETED", "FAILED", "NOT_RUN")
RUN_STATUSES = ("COMPLETED", "PARTIAL", "FAILED", "ABORTED")

_ARTIFACT_MAPPING_KEYS = frozenset(
    {
        "contract",
        "topology_sha256",
        "coordinates_sha256",
        "charge_sha256",
        "identity_sha256",
        "atom_count",
        "bond_count",
        "heavy_atom_count",
        "explicit_hydrogen_count",
        "residue_identity_sha256",
        "file_sha256",
    }
)
_ARTIFACT_FILE_KEYS = frozenset(
    {
        molecule_artifact.TOPOLOGY_FILE,
        molecule_artifact.COORDINATES_FILE,
        molecule_artifact.RECORD_FILE,
    }
)
_SHA_KEYS = (
    "topology_sha256",
    "coordinates_sha256",
    "charge_sha256",
    "identity_sha256",
    "residue_identity_sha256",
)
_COUNT_KEYS = (
    "atom_count",
    "bond_count",
    "heavy_atom_count",
    "explicit_hydrogen_count",
)
_MANIFEST_KEYS = frozenset(
    {
        "contract",
        "store_contract",
        "run_identity",
        "status",
        "complete",
        "required_candidate_ids",
        "candidates",
        "candidate_statuses",
        "receptor",
        "reference",
        "molecule_digests",
        "approval_file_sha256",
        "claim_receipt_file_sha256",
        "result_file_sha256",
        "failure_ledger_file_sha256",
        "result_sha256",
        "failure_ledger_digest_sha256",
        "file_digests",
        "artifact_files",
        "counts",
    }
)
_RUN_IDENTITY_KEYS = frozenset(
    {
        "approval_id",
        "approval_sha256",
        "approval_nonce",
        "target_id",
        "preparation_policy",
        "candidate_ids",
        "claim_sha256",
    }
)
_CANDIDATE_MANIFEST_KEYS = frozenset(
    {
        "candidate_id",
        "status",
        "failure",
        "failure_recorded_in_failure_ledger",
        "artifact_directory",
        "artifact",
    }
)
_RECEPTOR_MANIFEST_KEYS = frozenset({"target_id", "artifact_directory", "artifact"})
_REFERENCE_MANIFEST_KEYS = frozenset(
    {"ligand_key", "artifact_directory", "artifact", "record"}
)
_MANIFEST_COUNT_KEYS = frozenset(
    {
        "required_candidates",
        "completed_candidates",
        "failed_candidates",
        "not_run_candidates",
        "artifact_files",
    }
)
_ASSESSMENT_COUNT_KEYS = _MANIFEST_COUNT_KEYS - {"artifact_files"}
_FAILURE_REQUIRED_KEYS = frozenset({"candidate_id", "error_code", "message", "stage"})
_FAILURE_ALLOWED_KEYS = _FAILURE_REQUIRED_KEYS | {"contract", "status"}
_CLAIM_RECEIPT_KEYS = frozenset(
    {"claim_path", "approval_id", "claim_sha256", "approval_sha256", "approval_nonce"}
)
_LEDGER_REQUIRED_KEYS = frozenset(
    {
        "contract",
        "kind",
        "approval_id",
        "attempted_count",
        "completed_count",
        "failed_count",
        "not_run_count",
        "candidate_count",
        "failures",
        "candidate_statuses",
        "ledger_sha256",
    }
)
_REFERENCE_RECORD_KEYS = frozenset(
    {
        "target_id",
        "ligand_key",
        "mapping_sha256",
        "atom_count",
        "coordinate_frame",
        "frame_complex_sha256",
        "frame_freeze_sha256",
        "frame_evidence_contract",
    }
)
_REFERENCE_SOURCE_KEYS = frozenset(
    {
        "contract",
        "record",
        "reference_coordinate_sha256",
        "reference_atom_count",
        "reference_atom_order",
    }
)


# ---------------------------------------------------------------------------
# Primitive validation / canonical serialization
# ---------------------------------------------------------------------------


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _canonical_json_bytes(payload: object) -> bytes:
    try:
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"payload is not canonical-JSON serializable: {exc}",
        ) from exc


def _canonical_sha256(payload: object) -> str:
    return hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"unsupported JSON constant: {value}")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _loads_strict_json(raw: bytes, what: str) -> Any:
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, f"{what} is not strict canonical JSON: {exc}"
        ) from exc


def _read_file_bytes(path: Path, what: str, *, code: str) -> bytes:
    if path.is_symlink():
        raise prep.PreparationError(code, f"{what} must not be a symlink")
    if not path.is_file():
        raise prep.PreparationError(code, f"{what} is missing")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise prep.PreparationError(code, f"{what} could not be read: {exc}") from exc


def _load_strict_file(path: Path, what: str, *, code: str) -> tuple[bytes, Any]:
    raw = _read_file_bytes(path, what, code=code)
    return raw, _loads_strict_json(raw, what)


def _exact_keys(
    mapping: Mapping[str, Any], keys: frozenset[str], what: str, *, code: str
) -> dict[str, Any]:
    if not isinstance(mapping, Mapping):
        raise prep.PreparationError(code, f"{what} must be a JSON object")
    present = set(mapping)
    if present != keys:
        missing = sorted(keys - present)
        unexpected = sorted(present - keys)
        raise prep.PreparationError(
            code,
            f"{what} keys mismatch (missing={missing}, unexpected={unexpected})",
        )
    return dict(mapping)


def _require_text(value: object, what: str, *, code: str) -> str:
    if not isinstance(value, str) or not value:
        raise prep.PreparationError(code, f"{what} must be non-empty text")
    return value


def _require_sha256(value: object, what: str, *, code: str) -> str:
    if not _is_sha256(value):
        raise prep.PreparationError(
            code, f"{what} must be a 64-character lowercase sha256"
        )
    return str(value)


def _require_int(value: object, what: str, *, code: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise prep.PreparationError(code, f"{what} must be an integer >= {minimum}")
    return value


def _require_bool(value: object, what: str, *, code: str) -> bool:
    if type(value) is not bool:
        raise prep.PreparationError(code, f"{what} must be a boolean")
    return value


def _artifact_error(
    operation: str, exc: BaseException, *, candidate_id: str | None = None
) -> prep.PreparationError:
    if isinstance(exc, prep.PreparationError):
        if candidate_id is not None and exc.candidate_id is None:
            return prep.PreparationError(
                exc.code, exc.message, candidate_id=candidate_id
            )
        return exc
    if isinstance(exc, molecule_artifact.MoleculeArtifactError):
        return prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            f"{operation}: {exc.code}: {exc.message}",
            candidate_id=candidate_id,
        )
    return prep.PreparationError(
        ARTIFACT_STORE_FAILED,
        f"{operation}: {type(exc).__name__}: {exc}",
        candidate_id=candidate_id,
    )


def _validate_artifact_mapping(
    value: object, what: str, *, candidate_id: str | None = None
) -> dict[str, Any]:
    mapping = _exact_keys(
        value,
        _ARTIFACT_MAPPING_KEYS,
        what,
        code=ARTIFACT_MANIFEST_INVALID,
    )
    if mapping["contract"] != molecule_artifact.MOLECULE_ARTIFACT_CONTRACT:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"{what} has an unexpected artifact contract",
            candidate_id=candidate_id,
        )
    for key in _SHA_KEYS:
        if not _is_sha256(mapping[key]):
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"{what}.{key} must be a lowercase sha256",
                candidate_id=candidate_id,
            )
    for key in _COUNT_KEYS:
        if type(mapping[key]) is not int or mapping[key] < 0:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"{what}.{key} must be a non-negative integer",
                candidate_id=candidate_id,
            )
    files = _exact_keys(
        mapping["file_sha256"],
        _ARTIFACT_FILE_KEYS,
        f"{what}.file_sha256",
        code=ARTIFACT_MANIFEST_INVALID,
    )
    for name, digest in files.items():
        if not _is_sha256(digest):
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"{what}.file_sha256[{name}] must be a lowercase sha256",
                candidate_id=candidate_id,
            )
    result = dict(mapping)
    result["file_sha256"] = dict(files)
    return result


# ---------------------------------------------------------------------------
# Record <-> artifact source_record conversion
# ---------------------------------------------------------------------------


def _receptor_molecule_for_artifact(record: prep.ReceptorRecord) -> Any:
    """Return the receptor molecule with deterministic residue metadata.

    Synthetic QA receptors may carry atoms without PDB residue information.  The
    molecule artifact contract records residue identity per atom, so missing
    metadata is filled on a copy (never on the caller's molecule) with a
    deterministic synthetic residue.  Real receptor records already carry PDB
    information and are written unchanged.
    """

    molecule = record.molecule
    needs_fallback = any(atom.GetMonomerInfo() is None for atom in molecule.GetAtoms())
    if not needs_fallback:
        return molecule
    Chem = prep._rdkit_chem()
    cloned = Chem.Mol(molecule)
    for atom in cloned.GetAtoms():
        if atom.GetMonomerInfo() is not None:
            continue
        info = Chem.AtomPDBResidueInfo()
        info.SetName(f"{atom.GetSymbol()}{atom.GetIdx() + 1}")
        info.SetResidueName("UNK")
        info.SetChainId("A")
        info.SetResidueNumber(1)
        info.SetInsertionCode("")
        info.SetOccupancy(1.0)
        info.SetTempFactor(0.0)
        info.SetIsHeteroAtom(False)
        atom.SetMonomerInfo(info)
    return cloned


def _receptor_record_from_source(source: object, molecule: Any) -> prep.ReceptorRecord:
    record_fields = {
        field
        for field in (
            "contract",
            "target_id",
            "receptor_system_sha256",
            "receptor_topology_sha256",
            "receptor_coordinates_sha256",
            "receptor_atom_count",
            "receptor_heavy_atom_count",
            "receptor_atom_order",
            "receptor_element_counts",
            "pocket_atom_indices",
            "pocket_atom_count",
            "pocket_definition_sha256",
            "pocket_universe",
            "sanitization_policy",
        )
    }
    checked = _exact_keys(
        source,
        record_fields,
        "receptor source_record",
        code=ARTIFACT_STORE_FAILED,
    )
    try:
        checked["receptor_atom_order"] = prep._normalize_element_order(
            checked["receptor_atom_order"], "receptor_atom_order"
        )
        checked["receptor_element_counts"] = prep._normalize_element_counts(
            checked["receptor_element_counts"]
        )
        pocket = checked["pocket_atom_indices"]
        if not isinstance(pocket, list) or any(
            type(item) is not int for item in pocket
        ):
            raise prep.PreparationError(
                ARTIFACT_STORE_FAILED,
                "receptor pocket_atom_indices must be an integer list",
            )
        checked["pocket_atom_indices"] = tuple(pocket)
        record = prep.ReceptorRecord(molecule=molecule, **checked)
        prep.verify_receptor_record(record)
        if record.to_dict() != dict(source):
            raise prep.PreparationError(
                ARTIFACT_STORE_FAILED,
                "receptor source_record is not canonical",
            )
    except prep.PreparationError:
        raise
    except Exception as exc:
        raise _artifact_error("receptor record reconstruction failed", exc) from exc
    return record


def _prepared_ligand_record_from_source(
    source: object, molecule: Any, *, candidate_id: str
) -> prep.PreparedLigandRecord:
    try:
        if not isinstance(source, Mapping):
            raise prep.PreparationError(
                ARTIFACT_STORE_FAILED,
                "ligand source_record must be a JSON object",
            )
        record = prep.PreparedLigandRecord.from_dict(source, molecule=molecule)
        prep.verify_prepared_ligand(record)
        if record.candidate_id != candidate_id:
            raise prep.PreparationError(
                ARTIFACT_STORE_FAILED,
                "ligand source_record candidate_id does not match artifact id",
            )
        return record
    except prep.PreparationError as exc:
        raise _artifact_error(
            "prepared ligand record reconstruction failed",
            exc,
            candidate_id=candidate_id,
        ) from exc
    except Exception as exc:
        raise _artifact_error(
            "prepared ligand record reconstruction failed",
            exc,
            candidate_id=candidate_id,
        ) from exc


def _reference_record_from_source(
    source: object, molecule: Any
) -> prep.ReferenceLigandRecord:
    envelope = _exact_keys(
        source,
        _REFERENCE_SOURCE_KEYS,
        "reference source_record",
        code=ARTIFACT_STORE_FAILED,
    )
    if envelope["contract"] != SF1A_REFERENCE_RECORD_CONTRACT:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "reference source_record has an unexpected contract",
        )
    record_payload = _exact_keys(
        envelope["record"],
        _REFERENCE_RECORD_KEYS,
        "reference record",
        code=ARTIFACT_STORE_FAILED,
    )
    try:
        record = prep.ReferenceLigandRecord(**record_payload)
        prep._validate_reference(record)
    except prep.PreparationError:
        raise
    except Exception as exc:
        raise _artifact_error("reference record reconstruction failed", exc) from exc
    atom_count = molecule.GetNumAtoms()
    if (
        _require_int(
            envelope["reference_atom_count"],
            "reference_atom_count",
            code=ARTIFACT_STORE_FAILED,
            minimum=1,
        )
        != atom_count
    ):
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "reference atom count does not match artifact molecule",
        )
    if atom_count != record.atom_count:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "reference atom count does not match pinned record",
        )
    order = prep._atom_element_order(molecule)
    expected_order = envelope["reference_atom_order"]
    if not isinstance(expected_order, list) or expected_order != list(order):
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "reference atom order does not match artifact molecule",
        )
    if any(element == "H" for element in order):
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "reference ligand must remain heavy-atom only",
        )
    digest = prep._coordinates_digest(prep._positions(molecule))
    if digest != envelope["reference_coordinate_sha256"]:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "reference coordinate digest does not match source record",
        )
    return record


def _read_source_record_json(directory: str | Path) -> dict[str, Any]:
    root = Path(directory)
    record_path = root / molecule_artifact.RECORD_FILE
    _, payload = _load_strict_file(
        record_path,
        "molecule record.json",
        code=ARTIFACT_STORE_FAILED,
    )
    if not isinstance(payload, dict):
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED, "molecule record.json must be an object"
        )
    source = payload.get("source_record")
    source_sha = payload.get("source_record_sha256")
    if not isinstance(source, Mapping) or not _is_sha256(source_sha):
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "molecule record.json is missing the SF-1A source_record",
        )
    if _canonical_sha256(source) != source_sha:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "molecule record.json source_record digest mismatch",
        )
    return dict(source)


# ---------------------------------------------------------------------------
# Public writers / readers for SF-1A records
# ---------------------------------------------------------------------------


def write_ligand_artifact_with_record(
    directory: str | Path, record: prep.PreparedLigandRecord
) -> dict[str, Any]:
    """Persist a PreparedLigandRecord (all fields + molecule) atomically."""

    candidate_id = getattr(record, "candidate_id", None)
    if not isinstance(record, prep.PreparedLigandRecord):
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "record must be a PreparedLigandRecord",
        )
    try:
        prep.verify_prepared_ligand(record)
    except Exception as exc:
        raise _artifact_error(
            "prepared ligand verification failed",
            exc,
            candidate_id=candidate_id if isinstance(candidate_id, str) else None,
        ) from exc
    try:
        mapping = molecule_artifact.write_ligand_artifact(
            directory,
            record.molecule,
            candidate_id=record.candidate_id,
            source_record=record.to_dict(),
        )
    except BaseException as exc:
        raise _artifact_error(
            "prepared ligand artifact write failed",
            exc,
            candidate_id=record.candidate_id,
        ) from exc
    return _validate_artifact_mapping(
        mapping,
        f"ligand artifact mapping for {record.candidate_id}",
        candidate_id=record.candidate_id,
    )


def write_receptor_artifact_with_record(
    directory: str | Path, record: prep.ReceptorRecord
) -> dict[str, Any]:
    """Persist a ReceptorRecord (all fields + molecule) atomically."""

    if not isinstance(record, prep.ReceptorRecord):
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED, "record must be a ReceptorRecord"
        )
    try:
        prep.verify_receptor_record(record)
    except Exception as exc:
        raise _artifact_error("receptor verification failed", exc) from exc
    try:
        artifact_molecule = _receptor_molecule_for_artifact(record)
        mapping = molecule_artifact.write_receptor_artifact(
            directory,
            artifact_molecule,
            target_id=record.target_id,
            source_record=record.to_dict(),
        )
    except BaseException as exc:
        raise _artifact_error("receptor artifact write failed", exc) from exc
    return _validate_artifact_mapping(
        mapping, f"receptor artifact mapping for {record.target_id}"
    )


def write_reference_artifact(
    directory: str | Path,
    molecule: Any,
    record: prep.ReferenceLigandRecord,
) -> dict[str, Any]:
    """Persist the pinned reference ligand + its record atomically."""

    if not isinstance(record, prep.ReferenceLigandRecord):
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "reference record must be a ReferenceLigandRecord",
        )
    try:
        prep._validate_reference(record)
    except Exception as exc:
        raise _artifact_error("reference verification failed", exc) from exc
    try:
        atom_count = molecule.GetNumAtoms()
        order = prep._atom_element_order(molecule)
        if atom_count != record.atom_count or len(order) != atom_count:
            raise prep.PreparationError(
                ARTIFACT_STORE_FAILED,
                "reference molecule atom count does not match pinned record",
            )
        if any(element == "H" for element in order):
            raise prep.PreparationError(
                ARTIFACT_STORE_FAILED,
                "reference molecule must remain heavy-atom only",
            )
        heavy_count = sum(1 for element in order if element != "H")
        if heavy_count != record.atom_count:
            raise prep.PreparationError(
                ARTIFACT_STORE_FAILED,
                "reference heavy-atom count does not match pinned record",
            )
        coordinate_sha = prep._coordinates_digest(prep._positions(molecule))
        source = {
            "contract": SF1A_REFERENCE_RECORD_CONTRACT,
            "record": record.to_dict(),
            "reference_coordinate_sha256": coordinate_sha,
            "reference_atom_count": atom_count,
            "reference_atom_order": list(order),
        }
        mapping = molecule_artifact.write_ligand_artifact(
            directory,
            molecule,
            candidate_id=record.ligand_key,
            source_record=source,
        )
    except BaseException as exc:
        raise _artifact_error("reference artifact write failed", exc) from exc
    return _validate_artifact_mapping(
        mapping, f"reference artifact mapping for {record.ligand_key}"
    )


def read_prepared_ligand_record(
    directory: str | Path, *, candidate_id: str
) -> tuple[prep.PreparedLigandRecord, dict[str, Any]]:
    """Reconstruct a PreparedLigandRecord and its validated artifact mapping."""

    try:
        molecule, mapping = molecule_artifact.read_ligand_artifact(
            directory, candidate_id=candidate_id
        )
    except BaseException as exc:
        raise _artifact_error(
            "prepared ligand artifact read failed",
            exc,
            candidate_id=candidate_id,
        ) from exc
    source = _read_source_record_json(directory)
    record = _prepared_ligand_record_from_source(
        source, molecule, candidate_id=candidate_id
    )
    return record, _validate_artifact_mapping(
        mapping,
        f"ligand artifact mapping for {candidate_id}",
        candidate_id=candidate_id,
    )


# Alias kept for callers that used the planning name.
read_requested_ligand_record = read_prepared_ligand_record


def read_receptor_record(
    directory: str | Path, *, target_id: str = prep.TARGET_ID
) -> tuple[prep.ReceptorRecord, dict[str, Any]]:
    """Reconstruct a ReceptorRecord and its validated artifact mapping."""

    try:
        molecule, mapping = molecule_artifact.read_receptor_artifact(
            directory, target_id=target_id
        )
    except BaseException as exc:
        raise _artifact_error("receptor artifact read failed", exc) from exc
    source = _read_source_record_json(directory)
    record = _receptor_record_from_source(source, molecule)
    if record.target_id != target_id:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "receptor source_record target_id does not match artifact id",
        )
    return record, _validate_artifact_mapping(
        mapping, f"receptor artifact mapping for {target_id}"
    )


def read_reference_record(
    directory: str | Path,
) -> tuple[prep.ReferenceLigandRecord, Any, dict[str, Any]]:
    """Reconstruct the pinned reference record, its molecule, and mapping."""

    try:
        molecule, mapping = molecule_artifact.read_ligand_artifact(
            directory, candidate_id=prep.REFERENCE_LIGAND_KEY
        )
    except BaseException as exc:
        raise _artifact_error("reference artifact read failed", exc) from exc
    source = _read_source_record_json(directory)
    record = _reference_record_from_source(source, molecule)
    return (
        record,
        molecule,
        _validate_artifact_mapping(
            mapping, f"reference artifact mapping for {record.ligand_key}"
        ),
    )


# ---------------------------------------------------------------------------
# Completeness assessment / result.json artifact reference
# ---------------------------------------------------------------------------


def _normalize_failure(
    value: object, what: str, *, code: str = ARTIFACT_MANIFEST_INVALID
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise prep.PreparationError(code, f"{what} must be a JSON object")
    keys = set(value)
    if not _FAILURE_REQUIRED_KEYS <= keys or not keys <= _FAILURE_ALLOWED_KEYS:
        raise prep.PreparationError(
            code,
            f"{what} keys are invalid (must contain candidate_id/error_code/"
            "message/stage)",
        )
    for key in ("candidate_id", "error_code", "message", "stage"):
        _require_text(value[key], f"{what}.{key}", code=code)
    if "contract" in value and not isinstance(value["contract"], str):
        raise prep.PreparationError(code, f"{what}.contract must be text")
    if "status" in value and value["status"] != "FAILED":
        raise prep.PreparationError(code, f"{what}.status must be FAILED")
    return dict(value)


def _normalize_candidate_entries(
    required_candidate_ids: Sequence[str],
    candidate_entries: object,
    failure_ledger: Sequence[Mapping[str, Any]],
) -> tuple[list[str], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    if isinstance(required_candidate_ids, str) or not required_candidate_ids:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "required_candidate_ids must be a non-empty sequence",
        )
    required = list(required_candidate_ids)
    if any(not isinstance(item, str) or not item for item in required):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "required_candidate_ids must be non-empty strings",
        )
    if len(set(required)) != len(required):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "required_candidate_ids must be unique"
        )

    if isinstance(candidate_entries, Mapping):
        if "candidate_id" in candidate_entries and isinstance(
            candidate_entries.get("candidate_id"), str
        ):
            entries_raw: list[object] = [candidate_entries]
        else:
            entries_raw = []
            for key, value in candidate_entries.items():
                if not isinstance(value, Mapping):
                    raise prep.PreparationError(
                        ARTIFACT_MANIFEST_INVALID,
                        f"candidate entry {key!r} must be an object",
                    )
                entry = dict(value)
                entry.setdefault("candidate_id", key)
                entries_raw.append(entry)
    elif isinstance(candidate_entries, Sequence):
        entries_raw = list(candidate_entries)
    else:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "candidate_entries must be a sequence or mapping",
        )

    entries: dict[str, dict[str, Any]] = {}
    for raw_entry in entries_raw:
        if not isinstance(raw_entry, Mapping):
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID, "candidate entry must be an object"
            )
        candidate_id = raw_entry.get("candidate_id")
        if not isinstance(candidate_id, str) or candidate_id not in required:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                "candidate entry id is not an approved candidate",
            )
        if candidate_id in entries:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"duplicate candidate entry: {candidate_id}",
            )
        status = raw_entry.get("status")
        if status not in CANDIDATE_STATUSES:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"candidate {candidate_id} has an invalid status",
            )
        failure = raw_entry.get("failure")
        if failure is not None:
            failure = _normalize_failure(failure, f"candidate {candidate_id} failure")
            if failure["candidate_id"] != candidate_id:
                raise prep.PreparationError(
                    ARTIFACT_MANIFEST_INVALID,
                    f"candidate {candidate_id} failure id mismatch",
                )
        entries[candidate_id] = {
            "candidate_id": candidate_id,
            "status": status,
            "failure": failure,
        }
    for candidate_id in required:
        entries.setdefault(
            candidate_id,
            {"candidate_id": candidate_id, "status": "NOT_RUN", "failure": None},
        )

    ledger_by_id: dict[str, dict[str, Any]] = {}
    for raw_failure in failure_ledger:
        failure = _normalize_failure(raw_failure, "failure ledger entry")
        candidate_id = failure["candidate_id"]
        if candidate_id not in required:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                "failure ledger contains a non-approved candidate",
            )
        if candidate_id in ledger_by_id:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"duplicate failure ledger entry: {candidate_id}",
            )
        ledger_by_id[candidate_id] = failure
    return required, entries, ledger_by_id


def assess_run_completeness(
    *,
    status: str,
    required_candidate_ids: Sequence[str],
    candidate_entries: object,
    failures: Sequence[Mapping[str, Any]],
    ligand_artifacts: Mapping[str, Mapping[str, Any] | None],
    receptor_artifact: Mapping[str, Any] | None,
    receptor_target_id: str | None,
    reference_artifact: Mapping[str, Any] | None,
    reference_record: prep.ReferenceLigandRecord | None,
) -> dict[str, Any]:
    """Compute deterministic completeness for an SF-1A run's artifacts."""

    if status not in RUN_STATUSES:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, f"invalid run status: {status}"
        )
    if not isinstance(failures, Sequence) or isinstance(failures, (str, bytes)):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "failures must be a sequence"
        )
    required, entries, ledger_by_id = _normalize_candidate_entries(
        required_candidate_ids, candidate_entries, failures
    )
    if not isinstance(ligand_artifacts, Mapping):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "ligand_artifacts must be a mapping"
        )
    extra_ligand_ids = sorted(set(ligand_artifacts) - set(required))
    if extra_ligand_ids:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"ligand_artifacts has unexpected candidates: {extra_ligand_ids}",
        )

    reasons: list[str] = []
    if status != "COMPLETED":
        reasons.append(f"run_status_not_completed:{status}")

    normalized_entries: list[dict[str, Any]] = []
    for candidate_id in required:
        entry = entries[candidate_id]
        entry_status = entry["status"]
        entry_failure = entry["failure"]
        ledger_failure = ledger_by_id.get(candidate_id)
        if entry_status == "FAILED":
            if entry_failure is None and ledger_failure is not None:
                entry_failure = ledger_failure
            failure_recorded = (
                entry_failure is not None
                and ledger_failure is not None
                and ledger_failure == entry_failure
            )
            if entry_failure is None:
                reasons.append(f"failed_candidate_missing_failure:{candidate_id}")
            elif ledger_failure is None:
                reasons.append(f"failed_candidate_not_in_failure_ledger:{candidate_id}")
            elif ledger_failure != entry_failure:
                reasons.append(
                    f"failed_candidate_failure_ledger_mismatch:{candidate_id}"
                )
            reasons.append(f"failed_candidate:{candidate_id}")
        else:
            failure_recorded = False
            if entry_failure is not None:
                reasons.append(f"non_failed_candidate_has_failure:{candidate_id}")
                entry_failure = None
            if ledger_failure is not None:
                reasons.append(
                    f"failure_ledger_entry_without_failed_status:{candidate_id}"
                )
            if entry_status == "NOT_RUN":
                reasons.append(f"candidate_not_run:{candidate_id}")

        artifact_value = ligand_artifacts.get(candidate_id)
        artifact: dict[str, Any] | None = None
        if artifact_value is not None:
            validated = _validate_artifact_mapping(
                artifact_value,
                f"ligand artifact mapping for {candidate_id}",
                candidate_id=candidate_id,
            )
            if entry_status == "COMPLETED":
                artifact = validated
            else:
                reasons.append(f"artifact_for_non_completed_candidate:{candidate_id}")
        elif entry_status == "COMPLETED":
            reasons.append(f"completed_candidate_missing_artifact:{candidate_id}")

        normalized_entries.append(
            {
                "candidate_id": candidate_id,
                "status": entry_status,
                "failure": entry_failure,
                "failure_recorded_in_failure_ledger": failure_recorded,
                "artifact_directory": (
                    f"ligands/{candidate_id}" if artifact is not None else None
                ),
                "artifact": artifact,
            }
        )

    extra_ledger_ids = sorted(
        set(ledger_by_id)
        - {cid for cid in required if entries[cid]["status"] == "FAILED"}
    )
    for candidate_id in extra_ledger_ids:
        reason = f"failure_ledger_entry_without_failed_status:{candidate_id}"
        if reason not in reasons:
            reasons.append(reason)

    receptor_mapping: dict[str, Any] | None = None
    if receptor_artifact is not None:
        receptor_mapping = _validate_artifact_mapping(
            receptor_artifact, "receptor artifact mapping"
        )
        if not isinstance(receptor_target_id, str) or not receptor_target_id:
            reasons.append("invalid_receptor_target_id")
    else:
        reasons.append("missing_receptor_artifact")

    reference_mapping: dict[str, Any] | None = None
    if reference_artifact is not None:
        reference_mapping = _validate_artifact_mapping(
            reference_artifact, "reference artifact mapping"
        )
        if reference_record is None:
            reasons.append("missing_reference_record")
        elif not isinstance(reference_record, prep.ReferenceLigandRecord):
            reasons.append("invalid_reference_record")
        else:
            try:
                prep._validate_reference(reference_record)
            except prep.PreparationError:
                reasons.append("invalid_reference_record")
    else:
        reasons.append("missing_reference_artifact")
        if reference_record is None:
            reasons.append("missing_reference_record")

    candidate_statuses = {
        entry["candidate_id"]: entry["status"] for entry in normalized_entries
    }
    completed = sum(1 for entry in normalized_entries if entry["status"] == "COMPLETED")
    failed = sum(1 for entry in normalized_entries if entry["status"] == "FAILED")
    not_run = sum(1 for entry in normalized_entries if entry["status"] == "NOT_RUN")
    counts = {
        "required_candidates": len(required),
        "completed_candidates": completed,
        "failed_candidates": failed,
        "not_run_candidates": not_run,
    }
    molecule_digests = {
        "receptor": receptor_mapping,
        "reference": reference_mapping,
        "ligands": {
            entry["candidate_id"]: entry["artifact"]
            for entry in normalized_entries
            if entry["artifact"] is not None
        },
    }
    complete = status == "COMPLETED" and not reasons
    return {
        "complete": complete,
        "status": status,
        "candidate_statuses": candidate_statuses,
        "candidate_entries": normalized_entries,
        "counts": counts,
        "failures": [ledger_by_id[cid] for cid in ledger_by_id],
        "failure_count": len(ledger_by_id),
        "reasons": reasons,
        "molecule_digests": molecule_digests,
    }


def build_result_artifact_reference(
    *,
    status: str,
    required_candidate_ids: Sequence[str],
    candidate_entries: object,
    failures: Sequence[Mapping[str, Any]],
    ligand_artifacts: Mapping[str, Mapping[str, Any] | None],
    receptor_artifact: Mapping[str, Any] | None,
    receptor_target_id: str | None,
    reference_artifact: Mapping[str, Any] | None,
    reference_record: prep.ReferenceLigandRecord | None,
) -> dict[str, Any]:
    """Small opt-in extension for ``result.json`` pointing at the manifest."""

    assessment = assess_run_completeness(
        status=status,
        required_candidate_ids=required_candidate_ids,
        candidate_entries=candidate_entries,
        failures=failures,
        ligand_artifacts=ligand_artifacts,
        receptor_artifact=receptor_artifact,
        receptor_target_id=receptor_target_id,
        reference_artifact=reference_artifact,
        reference_record=reference_record,
    )
    reference_key = None
    if reference_artifact is not None and isinstance(
        reference_record, prep.ReferenceLigandRecord
    ):
        reference_key = reference_record.ligand_key
    return {
        "store_contract": SF1A_ARTIFACT_STORE_CONTRACT,
        "artifact_manifest": MANIFEST_FILENAME,
        "artifact_manifest_contract": SF1A_ARTIFACT_MANIFEST_CONTRACT,
        "complete": assessment["complete"],
        "status": assessment["status"],
        "candidate_statuses": dict(assessment["candidate_statuses"]),
        "counts": dict(assessment["counts"]),
        "molecule_digests": assessment["molecule_digests"],
        "receptor_target_id": (
            receptor_target_id if receptor_artifact is not None else None
        ),
        "reference_ligand_key": reference_key,
    }


# ---------------------------------------------------------------------------
# File scanning / atomic writes
# ---------------------------------------------------------------------------


def _run_root(run_dir: str | Path) -> Path:
    try:
        root = Path(run_dir)
    except TypeError as exc:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "run_dir must be path-like"
        ) from exc
    if root.is_symlink():
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "run_dir must not be a symlink"
        )
    if not root.is_dir():
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_MISSING, f"run_dir is not a directory: {root}"
        )
    return root


def _collect_run_files(root: Path) -> dict[str, dict[str, Any]]:
    files: dict[str, dict[str, Any]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        base = Path(dirpath)
        for dirname in dirnames:
            child = base / dirname
            if child.is_symlink():
                raise prep.PreparationError(
                    ARTIFACT_MANIFEST_INVALID,
                    f"run directory contains a symlink directory: {dirname}",
                )
        for filename in filenames:
            path = base / filename
            if path.is_symlink():
                raise prep.PreparationError(
                    ARTIFACT_MANIFEST_INVALID,
                    f"run directory contains a symlink file: {path.name}",
                )
            if not path.is_file():
                raise prep.PreparationError(
                    ARTIFACT_MANIFEST_INVALID,
                    f"run directory contains a non-regular file: {path.name}",
                )
            relative = path.relative_to(root).as_posix()
            if relative == MANIFEST_FILENAME:
                continue
            try:
                raw = path.read_bytes()
            except OSError as exc:
                raise prep.PreparationError(
                    ARTIFACT_MANIFEST_INVALID,
                    f"run file could not be read: {relative}: {exc}",
                ) from exc
            files[relative] = {
                "path": relative,
                "sha256": _sha256_bytes(raw),
                "size": len(raw),
            }
    return files


def _write_new_file_exclusive(path: Path, payload: bytes) -> None:
    descriptor: int | None = None
    temporary: str | None = None
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = None
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    except FileExistsError as exc:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            f"refusing to overwrite existing {path.name}",
        ) from exc
    except OSError as exc:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            f"{path.name} could not be written: {exc}",
        ) from exc
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Manifest construction
# ---------------------------------------------------------------------------


def _normalize_claim_receipt(value: object) -> dict[str, Any]:
    if hasattr(value, "to_dict"):
        payload = value.to_dict()
    else:
        payload = value
    checked = _exact_keys(
        payload,
        _CLAIM_RECEIPT_KEYS,
        "claim receipt",
        code=ARTIFACT_MANIFEST_INVALID,
    )
    _require_text(checked["claim_path"], "claim_path", code=ARTIFACT_MANIFEST_INVALID)
    _require_text(
        checked["approval_id"], "claim approval_id", code=ARTIFACT_MANIFEST_INVALID
    )
    _require_sha256(
        checked["claim_sha256"], "claim_sha256", code=ARTIFACT_MANIFEST_INVALID
    )
    _require_sha256(
        checked["approval_sha256"],
        "claim approval_sha256",
        code=ARTIFACT_MANIFEST_INVALID,
    )
    _require_text(
        checked["approval_nonce"],
        "claim approval_nonce",
        code=ARTIFACT_MANIFEST_INVALID,
    )
    return checked


def _claim_body_sha256(claim: Mapping[str, Any]) -> str:
    return _canonical_sha256(
        {
            "contract": SF1A_RUNNER_CONTRACT,
            "kind": "single-use-claim",
            "approval_id": claim["approval_id"],
            "approval_sha256": claim["approval_sha256"],
            "approval_nonce": claim["approval_nonce"],
            "consumed": True,
        }
    )


def _normalize_approval(approval: object) -> tuple[dict[str, Any], dict[str, Any]]:
    if not hasattr(approval, "to_dict"):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "approval must expose to_dict()"
        )
    payload = approval.to_dict()
    if not isinstance(payload, Mapping):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "approval.to_dict() must return an object"
        )
    required = {
        "approval_id",
        "target_id",
        "preparation_policy",
        "candidate_ids",
        "approval_nonce",
    }
    if not required <= set(payload):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "approval payload is missing fields"
        )
    for key in ("approval_id", "target_id", "preparation_policy", "approval_nonce"):
        _require_text(payload[key], f"approval {key}", code=ARTIFACT_MANIFEST_INVALID)
    candidate_ids = payload["candidate_ids"]
    if (
        not isinstance(candidate_ids, list)
        or not candidate_ids
        or any(not isinstance(item, str) or not item for item in candidate_ids)
        or len(set(candidate_ids)) != len(candidate_ids)
    ):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "approval candidate_ids are invalid"
        )
    return dict(payload), {
        "approval_id": payload["approval_id"],
        "target_id": payload["target_id"],
        "preparation_policy": payload["preparation_policy"],
        "candidate_ids": list(candidate_ids),
        "approval_nonce": payload["approval_nonce"],
    }


def _validate_receptor_manifest(
    value: object, required_ids: Sequence[str]
) -> dict[str, Any] | None:
    if value is None:
        return None
    checked = _exact_keys(
        value,
        _RECEPTOR_MANIFEST_KEYS,
        "manifest receptor",
        code=ARTIFACT_MANIFEST_INVALID,
    )
    _require_text(
        checked["target_id"], "receptor target_id", code=ARTIFACT_MANIFEST_INVALID
    )
    if checked["artifact_directory"] != "receptor":
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "receptor artifact_directory must be 'receptor'",
        )
    return {
        "target_id": checked["target_id"],
        "artifact_directory": "receptor",
        "artifact": _validate_artifact_mapping(
            checked["artifact"], "manifest receptor artifact"
        ),
    }


def _validate_reference_manifest(
    value: object, expected_target_id: str
) -> dict[str, Any] | None:
    if value is None:
        return None
    checked = _exact_keys(
        value,
        _REFERENCE_MANIFEST_KEYS,
        "manifest reference",
        code=ARTIFACT_MANIFEST_INVALID,
    )
    _require_text(
        checked["ligand_key"],
        "reference ligand_key",
        code=ARTIFACT_MANIFEST_INVALID,
    )
    if checked["artifact_directory"] != "reference":
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "reference artifact_directory must be 'reference'",
        )
    record_payload = _exact_keys(
        checked["record"],
        _REFERENCE_RECORD_KEYS,
        "manifest reference record",
        code=ARTIFACT_MANIFEST_INVALID,
    )
    try:
        record = prep.ReferenceLigandRecord(**record_payload)
        prep._validate_reference(record)
    except prep.PreparationError as exc:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"manifest reference record is invalid: {exc}",
        ) from exc
    except Exception as exc:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"manifest reference record is invalid: {exc}",
        ) from exc
    if record.ligand_key != checked["ligand_key"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "manifest reference ligand_key does not match record",
        )
    if record.target_id != expected_target_id:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "manifest reference target_id does not match run target",
        )
    return {
        "ligand_key": checked["ligand_key"],
        "artifact_directory": "reference",
        "artifact": _validate_artifact_mapping(
            checked["artifact"], "manifest reference artifact"
        ),
        "record": record_payload,
    }


def write_artifact_manifest(
    run_dir: str | Path,
    *,
    approval: object,
    claim_receipt: object,
    status: str,
    candidate_entries: object,
    failures: Sequence[Mapping[str, Any]],
    ligand_artifacts: Mapping[str, Mapping[str, Any] | None],
    receptor_artifact: Mapping[str, Any] | None,
    receptor_target_id: str | None,
    reference_artifact: Mapping[str, Any] | None,
    reference_record: prep.ReferenceLigandRecord | None,
) -> dict[str, Any]:
    """Write the deterministic, atomic SF-1A artifact manifest."""

    root = _run_root(run_dir)
    approval_payload, approval_identity = _normalize_approval(approval)
    claim_payload = _normalize_claim_receipt(claim_receipt)
    if claim_payload["approval_id"] != approval_identity["approval_id"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "claim receipt approval_id does not match approval",
        )
    if claim_payload["approval_nonce"] != approval_identity["approval_nonce"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "claim receipt approval_nonce does not match approval",
        )
    if _claim_body_sha256(claim_payload) != claim_payload["claim_sha256"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "claim receipt claim_sha256 does not match its body",
        )
    if status not in RUN_STATUSES:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, f"invalid run status: {status}"
        )
    if receptor_artifact is None:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "receptor artifact is required"
        )
    receptor_mapping = _validate_artifact_mapping(
        receptor_artifact, "receptor artifact mapping"
    )
    if receptor_target_id != approval_identity["target_id"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "receptor target_id does not match approval target_id",
        )
    if reference_artifact is None:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "reference artifact is required"
        )
    reference_mapping = _validate_artifact_mapping(
        reference_artifact, "reference artifact mapping"
    )
    if not isinstance(reference_record, prep.ReferenceLigandRecord):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "reference record is required for the manifest",
        )
    try:
        prep._validate_reference(reference_record)
    except prep.PreparationError as exc:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, f"reference record is invalid: {exc}"
        ) from exc
    if reference_record.target_id != approval_identity["target_id"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "reference target_id does not match approval target_id",
        )

    assessment = assess_run_completeness(
        status=status,
        required_candidate_ids=approval_identity["candidate_ids"],
        candidate_entries=candidate_entries,
        failures=failures,
        ligand_artifacts=ligand_artifacts,
        receptor_artifact=receptor_mapping,
        receptor_target_id=receptor_target_id,
        reference_artifact=reference_mapping,
        reference_record=reference_record,
    )
    if status == "COMPLETED" and not assessment["complete"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "refusing to publish a COMPLETED run with incomplete artifacts",
        )
    for entry in assessment["candidate_entries"]:
        candidate_id = entry["candidate_id"]
        if entry["status"] == "FAILED":
            if (
                entry["failure"] is None
                or not entry["failure_recorded_in_failure_ledger"]
            ):
                raise prep.PreparationError(
                    ARTIFACT_MANIFEST_INVALID,
                    f"failed candidate {candidate_id} is not recorded in the "
                    "failure ledger",
                    candidate_id=candidate_id,
                )
        if entry["status"] == "COMPLETED" and entry["artifact"] is None:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"completed candidate {candidate_id} has no artifact",
                candidate_id=candidate_id,
            )

    required_ids = list(approval_identity["candidate_ids"])
    # The runner must already have persisted these files.  Read them now so the
    # resulting manifest is bound to the exact bytes on disk.
    approval_path = root / APPROVAL_FILENAME
    _, approval_file = _load_strict_file(
        approval_path, "approval.json", code=ARTIFACT_MANIFEST_INVALID
    )
    if approval_file != approval_payload:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "approval.json does not match the supplied approval",
        )
    claim_path = root / CLAIM_RECEIPT_FILENAME
    _, claim_file = _load_strict_file(
        claim_path, "claim_receipt.json", code=ARTIFACT_MANIFEST_INVALID
    )
    if claim_file != claim_payload:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "claim_receipt.json does not match the supplied claim receipt",
        )
    result_path = root / RESULT_FILENAME
    _, result_wrapper = _load_strict_file(
        result_path, "result.json", code=ARTIFACT_MANIFEST_INVALID
    )
    if not isinstance(result_wrapper, dict):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json must be an object"
        )
    if result_wrapper.get("kind") != "preparation-run-result":
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json kind mismatch"
        )
    result_body = result_wrapper.get("result")
    if not isinstance(result_body, dict):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json result body is missing"
        )
    if result_wrapper.get("result_sha256") != _canonical_sha256(result_body):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json result_sha256 mismatch"
        )
    if result_body.get("contract") != SF1A_RUNNER_CONTRACT:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json contract mismatch"
        )
    if result_body.get("approval_id") != approval_identity["approval_id"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json approval_id mismatch"
        )
    if result_body.get("status") != status:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json status mismatch"
        )
    if result_body.get("preparation_policy") != approval_identity["preparation_policy"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json preparation_policy mismatch"
        )
    if result_body.get("claim_receipt") != claim_payload:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "result.json claim_receipt does not match claim_receipt.json",
        )
    if result_body.get("candidate_count") != len(required_ids):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json candidate_count mismatch"
        )
    if (
        result_body.get("completed_count")
        != assessment["counts"]["completed_candidates"]
        or result_body.get("failed_count") != assessment["counts"]["failed_candidates"]
        or result_body.get("not_run_count")
        != assessment["counts"]["not_run_candidates"]
    ):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json candidate counts mismatch"
        )
    if result_wrapper.get("preparation_binding_sha256") != result_body.get(
        "preparation_binding_sha256"
    ):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "result.json preparation_binding_sha256 mismatch",
        )

    expected_artifact_block = build_result_artifact_reference(
        status=status,
        required_candidate_ids=required_ids,
        candidate_entries=candidate_entries,
        failures=failures,
        ligand_artifacts=ligand_artifacts,
        receptor_artifact=receptor_mapping,
        receptor_target_id=receptor_target_id,
        reference_artifact=reference_mapping,
        reference_record=reference_record,
    )
    if result_wrapper.get("artifacts") != expected_artifact_block:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "result.json artifacts reference does not match the run state",
        )

    result_rows = result_body.get("candidates")
    if not isinstance(result_rows, list):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json candidates is missing"
        )
    result_status_by_id: dict[str, object] = {}
    for row in result_rows:
        if not isinstance(row, Mapping):
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID, "result.json candidate row is invalid"
            )
        candidate_id = row.get("candidate_id")
        if not isinstance(candidate_id, str) or candidate_id in result_status_by_id:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID, "result.json candidate rows are invalid"
            )
        result_status_by_id[candidate_id] = row.get("status")
    if set(result_status_by_id) != set(required_ids):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "result.json candidate rows do not cover approved candidates",
        )
    for candidate_id in required_ids:
        if (
            result_status_by_id[candidate_id]
            != assessment["candidate_statuses"][candidate_id]
        ):
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                "result.json candidate status does not match manifest",
            )

    ledger_path = root / FAILURE_LEDGER_FILENAME
    _, ledger_file = _load_strict_file(
        ledger_path, "failure_ledger.json", code=ARTIFACT_MANIFEST_INVALID
    )
    if not isinstance(ledger_file, dict):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "failure_ledger.json must be an object"
        )
    missing_ledger_keys = sorted(_LEDGER_REQUIRED_KEYS - set(ledger_file))
    if missing_ledger_keys:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"failure_ledger.json is missing keys: {missing_ledger_keys}",
        )
    ledger_digest = ledger_file.get("ledger_sha256")
    ledger_without_digest = {
        key: value for key, value in ledger_file.items() if key != "ledger_sha256"
    }
    if (
        not _is_sha256(ledger_digest)
        or _canonical_sha256(ledger_without_digest) != ledger_digest
    ):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "failure_ledger.json ledger_sha256 mismatch"
        )
    if ledger_file.get("contract") != SF1A_RUNNER_CONTRACT:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "failure_ledger.json contract mismatch"
        )
    if ledger_file.get("kind") != "failure-accounting":
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "failure_ledger.json kind mismatch"
        )
    if ledger_file.get("approval_id") != approval_identity["approval_id"]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "failure_ledger.json approval_id mismatch",
        )
    ledger_failures = ledger_file.get("failures")
    if ledger_failures != [dict(item) for item in failures]:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "failure_ledger.json failures do not match the run failures",
        )
    ledger_rows = ledger_file.get("candidate_statuses")
    if not isinstance(ledger_rows, list):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "failure_ledger.json candidate_statuses is invalid",
        )
    ledger_status_by_id: dict[str, str] = {}
    ledger_failure_by_id: dict[str, object] = {}
    for row in ledger_rows:
        if not isinstance(row, Mapping):
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                "failure_ledger.json candidate status row is invalid",
            )
        candidate_id = row.get("candidate_id")
        if not isinstance(candidate_id, str) or candidate_id in ledger_status_by_id:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                "failure_ledger.json candidate status row id is invalid",
            )
        ledger_status_by_id[candidate_id] = row.get("status")
        ledger_failure_by_id[candidate_id] = row.get("failure")
    if set(ledger_status_by_id) != set(required_ids):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "failure_ledger.json does not cover approved candidates",
        )
    for entry in assessment["candidate_entries"]:
        candidate_id = entry["candidate_id"]
        if ledger_status_by_id[candidate_id] != entry["status"]:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                "failure_ledger.json candidate status does not match manifest",
                candidate_id=candidate_id,
            )
        if ledger_failure_by_id[candidate_id] != entry["failure"]:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                "failure_ledger.json candidate failure does not match manifest",
                candidate_id=candidate_id,
            )
    if (
        ledger_file.get("completed_count")
        != assessment["counts"]["completed_candidates"]
        or ledger_file.get("failed_count") != assessment["counts"]["failed_candidates"]
        or ledger_file.get("not_run_count")
        != assessment["counts"]["not_run_candidates"]
        or ledger_file.get("candidate_count") != len(required_ids)
        or ledger_file.get("attempted_count")
        != assessment["counts"]["completed_candidates"]
        + assessment["counts"]["failed_candidates"]
    ):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            "failure_ledger.json counts do not match the run state",
        )

    candidate_payloads: dict[str, dict[str, Any]] = {}
    for entry in assessment["candidate_entries"]:
        candidate_id = entry["candidate_id"]
        if entry["status"] == "COMPLETED" and entry["artifact"] is None:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"completed candidate {candidate_id} has no artifact",
            )
        if (
            entry["status"] == "FAILED"
            and not entry["failure_recorded_in_failure_ledger"]
        ):
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"failed candidate {candidate_id} is not recorded in the "
                "failure ledger",
            )
        candidate_payloads[candidate_id] = {
            "candidate_id": candidate_id,
            "status": entry["status"],
            "failure": entry["failure"],
            "failure_recorded_in_failure_ledger": entry[
                "failure_recorded_in_failure_ledger"
            ],
            "artifact_directory": entry["artifact_directory"],
            "artifact": entry["artifact"],
        }

    run_identity = {
        "approval_id": approval_identity["approval_id"],
        "approval_sha256": claim_payload["approval_sha256"],
        "approval_nonce": approval_identity["approval_nonce"],
        "target_id": approval_identity["target_id"],
        "preparation_policy": approval_identity["preparation_policy"],
        "candidate_ids": required_ids,
        "claim_sha256": claim_payload["claim_sha256"],
    }
    reference_payload = {
        "ligand_key": reference_record.ligand_key,
        "artifact_directory": "reference",
        "artifact": reference_mapping,
        "record": reference_record.to_dict(),
    }
    receptor_payload = {
        "target_id": receptor_target_id,
        "artifact_directory": "receptor",
        "artifact": receptor_mapping,
    }
    status_by_id = dict(assessment["candidate_statuses"])
    counts = {
        **assessment["counts"],
        "artifact_files": 0,
    }
    molecule_digests = assessment["molecule_digests"]

    # Scan every run file after all root artifacts exist.  The manifest is not
    # written yet, so it is naturally absent from this scan.
    files = _collect_run_files(root)
    required_root_files = {
        APPROVAL_FILENAME,
        CLAIM_RECEIPT_FILENAME,
        RESULT_FILENAME,
        FAILURE_LEDGER_FILENAME,
    }
    missing_root = sorted(required_root_files - set(files))
    if missing_root:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"run directory is missing required files: {missing_root}",
        )
    artifact_list = [files[path] for path in sorted(files)]
    file_digests = {
        path: {"sha256": files[path]["sha256"], "size": files[path]["size"]}
        for path in sorted(files)
    }
    counts["artifact_files"] = len(artifact_list)
    manifest: dict[str, Any] = {
        "contract": SF1A_ARTIFACT_MANIFEST_CONTRACT,
        "store_contract": SF1A_ARTIFACT_STORE_CONTRACT,
        "run_identity": run_identity,
        "status": status,
        "complete": assessment["complete"],
        "required_candidate_ids": required_ids,
        "candidates": candidate_payloads,
        "candidate_statuses": status_by_id,
        "receptor": receptor_payload,
        "reference": reference_payload,
        "molecule_digests": molecule_digests,
        "approval_file_sha256": files[APPROVAL_FILENAME]["sha256"],
        "claim_receipt_file_sha256": files[CLAIM_RECEIPT_FILENAME]["sha256"],
        "result_file_sha256": files[RESULT_FILENAME]["sha256"],
        "failure_ledger_file_sha256": files[FAILURE_LEDGER_FILENAME]["sha256"],
        "result_sha256": result_wrapper["result_sha256"],
        "failure_ledger_digest_sha256": ledger_digest,
        "file_digests": file_digests,
        "artifact_files": artifact_list,
        "counts": counts,
    }
    manifest_path = root / MANIFEST_FILENAME
    if manifest_path.exists() or manifest_path.is_symlink():
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            "refusing to overwrite an existing artifact_manifest.json",
        )
    payload = _canonical_json_bytes(manifest) + b"\n"
    _write_new_file_exclusive(manifest_path, payload)
    try:
        verify_artifact_manifest(root)
    except BaseException:
        try:
            manifest_path.unlink()
        except OSError:
            pass
        raise
    return manifest


# ---------------------------------------------------------------------------
# Manifest verification
# ---------------------------------------------------------------------------


def _expected_complete(
    status: str,
    candidate_payloads: Mapping[str, Mapping[str, Any]],
    receptor: Mapping[str, Any] | None,
    reference: Mapping[str, Any] | None,
) -> bool:
    if status != "COMPLETED" or receptor is None or reference is None:
        return False
    return all(
        entry["status"] == "COMPLETED" and entry.get("artifact") is not None
        for entry in candidate_payloads.values()
    )


def _validate_manifest_shape(manifest: dict[str, Any]) -> None:
    code = ARTIFACT_MANIFEST_INVALID
    if manifest.get("contract") != SF1A_ARTIFACT_MANIFEST_CONTRACT:
        raise prep.PreparationError(code, "artifact manifest contract mismatch")
    if manifest.get("store_contract") != SF1A_ARTIFACT_STORE_CONTRACT:
        raise prep.PreparationError(code, "artifact manifest store_contract mismatch")
    missing = sorted(_MANIFEST_KEYS - set(manifest))
    extra = sorted(set(manifest) - _MANIFEST_KEYS)
    if missing or extra:
        raise prep.PreparationError(
            code,
            f"artifact manifest keys mismatch (missing={missing}, extra={extra})",
        )
    run_identity = _exact_keys(
        manifest["run_identity"], _RUN_IDENTITY_KEYS, "run_identity", code=code
    )
    for key in (
        "approval_id",
        "approval_nonce",
        "target_id",
        "preparation_policy",
    ):
        _require_text(run_identity[key], f"run_identity.{key}", code=code)
    _require_sha256(
        run_identity["approval_sha256"], "run_identity.approval_sha256", code=code
    )
    _require_sha256(
        run_identity["claim_sha256"], "run_identity.claim_sha256", code=code
    )
    identity_ids = run_identity["candidate_ids"]
    if (
        not isinstance(identity_ids, list)
        or not identity_ids
        or any(not isinstance(item, str) or not item for item in identity_ids)
        or len(set(identity_ids)) != len(identity_ids)
    ):
        raise prep.PreparationError(code, "run_identity.candidate_ids is invalid")
    if manifest["status"] not in RUN_STATUSES:
        raise prep.PreparationError(code, "artifact manifest status is invalid")
    _require_bool(manifest["complete"], "manifest complete", code=code)
    required_ids = manifest["required_candidate_ids"]
    if required_ids != identity_ids or len(required_ids) != len(identity_ids):
        raise prep.PreparationError(
            code,
            "manifest required_candidate_ids do not match run_identity",
        )

    candidates_raw = manifest["candidates"]
    if not isinstance(candidates_raw, dict):
        raise prep.PreparationError(code, "manifest candidates must be an object")
    if set(candidates_raw) != set(required_ids):
        raise prep.PreparationError(
            code, "manifest candidates do not cover required candidates"
        )
    candidate_payloads: dict[str, dict[str, Any]] = {}
    for candidate_id in required_ids:
        entry = _exact_keys(
            candidates_raw[candidate_id],
            _CANDIDATE_MANIFEST_KEYS,
            f"manifest candidate {candidate_id}",
            code=code,
        )
        if entry["candidate_id"] != candidate_id:
            raise prep.PreparationError(
                code, f"manifest candidate id mismatch: {candidate_id}"
            )
        status = entry["status"]
        if status not in CANDIDATE_STATUSES:
            raise prep.PreparationError(
                code, f"manifest candidate {candidate_id} status is invalid"
            )
        _require_bool(
            entry["failure_recorded_in_failure_ledger"],
            f"manifest candidate {candidate_id} failure_recorded_in_failure_ledger",
            code=code,
        )
        failure = entry["failure"]
        if failure is not None:
            failure = _normalize_failure(
                failure, f"manifest candidate {candidate_id} failure", code=code
            )
            if failure["candidate_id"] != candidate_id:
                raise prep.PreparationError(
                    code,
                    f"manifest candidate {candidate_id} failure id mismatch",
                )
        artifact = entry["artifact"]
        if artifact is not None:
            artifact = _validate_artifact_mapping(
                artifact,
                f"manifest candidate {candidate_id} artifact",
                candidate_id=candidate_id,
            )
        artifact_directory = entry["artifact_directory"]
        if status == "COMPLETED":
            if failure is not None or entry["failure_recorded_in_failure_ledger"]:
                raise prep.PreparationError(
                    code,
                    f"completed candidate {candidate_id} has failure metadata",
                )
            if artifact_directory != f"ligands/{candidate_id}" or artifact is None:
                raise prep.PreparationError(
                    code,
                    f"completed candidate {candidate_id} has no artifact",
                )
        elif status == "FAILED":
            if failure is None or not entry["failure_recorded_in_failure_ledger"]:
                raise prep.PreparationError(
                    code,
                    f"failed candidate {candidate_id} lacks failure accounting",
                )
            if artifact_directory is not None or artifact is not None:
                raise prep.PreparationError(
                    code,
                    f"failed candidate {candidate_id} must not publish an artifact",
                )
        else:
            if failure is not None or entry["failure_recorded_in_failure_ledger"]:
                raise prep.PreparationError(
                    code,
                    f"not-run candidate {candidate_id} has failure metadata",
                )
            if artifact_directory is not None or artifact is not None:
                raise prep.PreparationError(
                    code,
                    f"not-run candidate {candidate_id} must not publish an artifact",
                )
        candidate_payloads[candidate_id] = {
            "candidate_id": candidate_id,
            "status": status,
            "failure": failure,
            "failure_recorded_in_failure_ledger": entry[
                "failure_recorded_in_failure_ledger"
            ],
            "artifact_directory": artifact_directory,
            "artifact": artifact,
        }

    candidate_statuses_raw = manifest["candidate_statuses"]
    if not isinstance(candidate_statuses_raw, dict):
        raise prep.PreparationError(code, "manifest candidate_statuses is invalid")
    if set(candidate_statuses_raw) != set(required_ids):
        raise prep.PreparationError(
            code, "manifest candidate_statuses do not cover required candidates"
        )
    for candidate_id in required_ids:
        if (
            candidate_statuses_raw[candidate_id]
            != candidate_payloads[candidate_id]["status"]
        ):
            raise prep.PreparationError(
                code,
                f"manifest candidate_statuses mismatch for {candidate_id}",
            )

    receptor_raw = manifest["receptor"]
    receptor_payload = None
    if receptor_raw is not None:
        receptor_payload = _exact_keys(
            receptor_raw, _RECEPTOR_MANIFEST_KEYS, "manifest receptor", code=code
        )
        _require_text(
            receptor_payload["target_id"], "manifest receptor target_id", code=code
        )
        if receptor_payload["artifact_directory"] != "receptor":
            raise prep.PreparationError(
                code, "manifest receptor artifact_directory is invalid"
            )
        receptor_payload["artifact"] = _validate_artifact_mapping(
            receptor_payload["artifact"], "manifest receptor artifact"
        )

    reference_raw = manifest["reference"]
    reference_payload = None
    reference_record = None
    if reference_raw is not None:
        reference_payload = _exact_keys(
            reference_raw, _REFERENCE_MANIFEST_KEYS, "manifest reference", code=code
        )
        _require_text(
            reference_payload["ligand_key"],
            "manifest reference ligand_key",
            code=code,
        )
        if reference_payload["artifact_directory"] != "reference":
            raise prep.PreparationError(
                code, "manifest reference artifact_directory is invalid"
            )
        reference_payload["artifact"] = _validate_artifact_mapping(
            reference_payload["artifact"], "manifest reference artifact"
        )
        record_payload = _exact_keys(
            reference_payload["record"],
            _REFERENCE_RECORD_KEYS,
            "manifest reference record",
            code=code,
        )
        try:
            reference_record = prep.ReferenceLigandRecord(**record_payload)
            prep._validate_reference(reference_record)
        except prep.PreparationError as exc:
            raise prep.PreparationError(
                code, f"manifest reference record is invalid: {exc}"
            ) from exc
        except Exception as exc:
            raise prep.PreparationError(
                code, f"manifest reference record is invalid: {exc}"
            ) from exc
        if reference_record.ligand_key != reference_payload["ligand_key"]:
            raise prep.PreparationError(code, "manifest reference ligand_key mismatch")
        if reference_record.target_id != run_identity["target_id"]:
            raise prep.PreparationError(code, "manifest reference target_id mismatch")
        reference_payload["record"] = record_payload

    if receptor_payload is not None:
        if receptor_payload["target_id"] != run_identity["target_id"]:
            raise prep.PreparationError(code, "manifest receptor target_id mismatch")

    molecule_digests = _exact_keys(
        manifest["molecule_digests"],
        frozenset({"receptor", "reference", "ligands"}),
        "manifest molecule_digests",
        code=code,
    )
    expected_ligands = {
        candidate_id: entry["artifact"]
        for candidate_id, entry in candidate_payloads.items()
        if entry["status"] == "COMPLETED"
    }
    if molecule_digests["receptor"] != (
        receptor_payload["artifact"] if receptor_payload is not None else None
    ):
        raise prep.PreparationError(code, "manifest molecule_digests receptor mismatch")
    if molecule_digests["reference"] != (
        reference_payload["artifact"] if reference_payload is not None else None
    ):
        raise prep.PreparationError(
            code, "manifest molecule_digests reference mismatch"
        )
    ligands = molecule_digests["ligands"]
    if not isinstance(ligands, dict):
        raise prep.PreparationError(code, "manifest molecule_digests ligands invalid")
    if set(ligands) != set(expected_ligands):
        raise prep.PreparationError(
            code, "manifest molecule_digests ligands do not match completed candidates"
        )
    for candidate_id, expected in expected_ligands.items():
        if (
            _validate_artifact_mapping(
                ligands[candidate_id],
                f"manifest molecule_digests ligand {candidate_id}",
                candidate_id=candidate_id,
            )
            != expected
        ):
            raise prep.PreparationError(
                code,
                f"manifest molecule_digests ligand mismatch: {candidate_id}",
            )

    counts = _exact_keys(
        manifest["counts"], _MANIFEST_COUNT_KEYS, "manifest counts", code=code
    )
    for key in _MANIFEST_COUNT_KEYS:
        _require_int(counts[key], f"manifest counts.{key}", code=code)
    recomputed_counts = {
        "required_candidates": len(required_ids),
        "completed_candidates": sum(
            1 for entry in candidate_payloads.values() if entry["status"] == "COMPLETED"
        ),
        "failed_candidates": sum(
            1 for entry in candidate_payloads.values() if entry["status"] == "FAILED"
        ),
        "not_run_candidates": sum(
            1 for entry in candidate_payloads.values() if entry["status"] == "NOT_RUN"
        ),
    }
    for key, value in recomputed_counts.items():
        if counts[key] != value:
            raise prep.PreparationError(code, f"manifest counts mismatch for {key}")

    for key in (
        "approval_file_sha256",
        "claim_receipt_file_sha256",
        "result_file_sha256",
        "failure_ledger_file_sha256",
        "result_sha256",
        "failure_ledger_digest_sha256",
    ):
        _require_sha256(manifest[key], f"manifest {key}", code=code)

    file_digests = manifest["file_digests"]
    if not isinstance(file_digests, dict):
        raise prep.PreparationError(code, "manifest file_digests is invalid")
    artifact_files = manifest["artifact_files"]
    if not isinstance(artifact_files, list):
        raise prep.PreparationError(code, "manifest artifact_files is invalid")
    paths: list[str] = []
    for item in artifact_files:
        entry = _exact_keys(
            item,
            frozenset({"path", "sha256", "size"}),
            "manifest artifact file",
            code=code,
        )
        path = entry["path"]
        if not isinstance(path, str) or not path or path.startswith("/"):
            raise prep.PreparationError(code, "manifest artifact path is invalid")
        if path == MANIFEST_FILENAME or path.startswith("../") or "/../" in path:
            raise prep.PreparationError(code, "manifest artifact path is invalid")
        if not _is_sha256(entry["sha256"]):
            raise prep.PreparationError(code, "manifest artifact sha256 is invalid")
        _require_int(entry["size"], "manifest artifact size", code=code)
        paths.append(path)
    if paths != sorted(paths) or len(paths) != len(set(paths)):
        raise prep.PreparationError(
            code, "manifest artifact_files must be sorted and unique"
        )
    if set(file_digests) != set(paths):
        raise prep.PreparationError(
            code, "manifest file_digests keys do not match artifact_files"
        )
    for item in artifact_files:
        digest_entry = _exact_keys(
            file_digests[item["path"]],
            frozenset({"sha256", "size"}),
            f"manifest file_digests[{item['path']}]",
            code=code,
        )
        if (
            digest_entry["sha256"] != item["sha256"]
            or digest_entry["size"] != item["size"]
        ):
            raise prep.PreparationError(
                code,
                f"manifest file_digests disagree with artifact_files: {item['path']}",
            )
    if counts["artifact_files"] != len(artifact_files):
        raise prep.PreparationError(code, "manifest counts.artifact_files mismatch")
    for filename, manifest_key in (
        (APPROVAL_FILENAME, "approval_file_sha256"),
        (CLAIM_RECEIPT_FILENAME, "claim_receipt_file_sha256"),
        (RESULT_FILENAME, "result_file_sha256"),
        (FAILURE_LEDGER_FILENAME, "failure_ledger_file_sha256"),
    ):
        if filename not in file_digests:
            raise prep.PreparationError(
                code, f"manifest file_digests is missing {filename}"
            )
        if file_digests[filename]["sha256"] != manifest[manifest_key]:
            raise prep.PreparationError(code, f"manifest {manifest_key} mismatch")

    expected_complete = _expected_complete(
        manifest["status"], candidate_payloads, receptor_payload, reference_payload
    )
    if manifest["complete"] is not expected_complete:
        raise prep.PreparationError(
            code, "manifest complete flag does not match run state"
        )
    if expected_complete:
        for entry in candidate_payloads.values():
            if entry["failure"] is not None or not entry["artifact"]:
                raise prep.PreparationError(
                    code, "complete manifest has a candidate without artifact"
                )
        if receptor_payload is None or reference_payload is None:
            raise prep.PreparationError(
                code, "complete manifest lacks receptor/reference"
            )


def _verify_manifest_contents(root: Path, manifest: dict[str, Any]) -> None:
    code = ARTIFACT_MANIFEST_INVALID
    actual_files = _collect_run_files(root)
    expected_files = {
        item["path"]: {"sha256": item["sha256"], "size": item["size"]}
        for item in manifest["artifact_files"]
    }
    if set(actual_files) != set(expected_files):
        missing = sorted(set(expected_files) - set(actual_files))
        extra = sorted(set(actual_files) - set(expected_files))
        raise prep.PreparationError(
            code,
            f"run files do not match manifest (missing={missing}, extra={extra})",
        )
    for path, expected in expected_files.items():
        actual = actual_files[path]
        if actual["sha256"] != expected["sha256"] or actual["size"] != expected["size"]:
            raise prep.PreparationError(code, f"run file digest mismatch: {path}")

    approval_payload = _loads_strict_json(
        _read_file_bytes(root / APPROVAL_FILENAME, "approval.json", code=code),
        "approval.json",
    )
    if not isinstance(approval_payload, dict):
        raise prep.PreparationError(code, "approval.json must be an object")
    run_identity = manifest["run_identity"]
    required_ids = manifest["required_candidate_ids"]
    for key in ("approval_id", "target_id", "preparation_policy", "approval_nonce"):
        if approval_payload.get(key) != run_identity[key]:
            raise prep.PreparationError(
                code, f"approval.json {key} does not match manifest"
            )
    if approval_payload.get("candidate_ids") != required_ids:
        raise prep.PreparationError(
            code, "approval.json candidate_ids do not match manifest"
        )

    claim_payload = _loads_strict_json(
        _read_file_bytes(
            root / CLAIM_RECEIPT_FILENAME, "claim_receipt.json", code=code
        ),
        "claim_receipt.json",
    )
    claim_checked = _exact_keys(
        claim_payload, _CLAIM_RECEIPT_KEYS, "claim_receipt.json", code=code
    )
    _require_text(claim_checked["claim_path"], "claim_receipt.claim_path", code=code)
    _require_text(claim_checked["approval_id"], "claim_receipt.approval_id", code=code)
    _require_sha256(
        claim_checked["claim_sha256"], "claim_receipt.claim_sha256", code=code
    )
    _require_sha256(
        claim_checked["approval_sha256"],
        "claim_receipt.approval_sha256",
        code=code,
    )
    _require_text(
        claim_checked["approval_nonce"], "claim_receipt.approval_nonce", code=code
    )
    if (
        claim_checked["approval_id"] != run_identity["approval_id"]
        or claim_checked["approval_nonce"] != run_identity["approval_nonce"]
        or claim_checked["claim_sha256"] != run_identity["claim_sha256"]
        or claim_checked["approval_sha256"] != run_identity["approval_sha256"]
    ):
        raise prep.PreparationError(
            code, "claim_receipt.json does not match manifest run_identity"
        )
    if _claim_body_sha256(claim_checked) != claim_checked["claim_sha256"]:
        raise prep.PreparationError(
            code, "claim_receipt.json claim_sha256 does not match body"
        )

    ledger_payload = _loads_strict_json(
        _read_file_bytes(
            root / FAILURE_LEDGER_FILENAME, "failure_ledger.json", code=code
        ),
        "failure_ledger.json",
    )
    if not isinstance(ledger_payload, dict):
        raise prep.PreparationError(code, "failure_ledger.json must be an object")
    missing_ledger_keys = sorted(_LEDGER_REQUIRED_KEYS - set(ledger_payload))
    if missing_ledger_keys:
        raise prep.PreparationError(
            code,
            f"failure_ledger.json is missing keys: {missing_ledger_keys}",
        )
    ledger_without_digest = {
        key: value for key, value in ledger_payload.items() if key != "ledger_sha256"
    }
    if (
        not _is_sha256(ledger_payload.get("ledger_sha256"))
        or _canonical_sha256(ledger_without_digest) != ledger_payload["ledger_sha256"]
    ):
        raise prep.PreparationError(code, "failure_ledger.json ledger_sha256 mismatch")
    if (
        ledger_payload.get("contract") != SF1A_RUNNER_CONTRACT
        or ledger_payload.get("kind") != "failure-accounting"
        or ledger_payload.get("approval_id") != run_identity["approval_id"]
    ):
        raise prep.PreparationError(code, "failure_ledger.json metadata mismatch")
    if ledger_payload["ledger_sha256"] != manifest["failure_ledger_digest_sha256"]:
        raise prep.PreparationError(
            code, "manifest failure_ledger_digest_sha256 mismatch"
        )

    ledger_rows = ledger_payload.get("candidate_statuses")
    if not isinstance(ledger_rows, list):
        raise prep.PreparationError(code, "failure_ledger.json rows invalid")
    ledger_status_by_id: dict[str, str] = {}
    ledger_failure_by_id: dict[str, object] = {}
    for row in ledger_rows:
        if not isinstance(row, Mapping):
            raise prep.PreparationError(code, "failure_ledger.json row invalid")
        candidate_id = row.get("candidate_id")
        if not isinstance(candidate_id, str) or candidate_id in ledger_status_by_id:
            raise prep.PreparationError(code, "failure_ledger.json row id invalid")
        ledger_status_by_id[candidate_id] = row.get("status")
        ledger_failure_by_id[candidate_id] = row.get("failure")
    if set(ledger_status_by_id) != set(required_ids):
        raise prep.PreparationError(
            code, "failure_ledger.json does not cover approved candidates"
        )
    for candidate_id in required_ids:
        entry = manifest["candidates"][candidate_id]
        if (
            ledger_status_by_id[candidate_id] != entry["status"]
            or ledger_failure_by_id[candidate_id] != entry["failure"]
        ):
            raise prep.PreparationError(
                code,
                f"failure_ledger.json candidate mismatch: {candidate_id}",
            )
    counts = manifest["counts"]
    if (
        ledger_payload.get("completed_count") != counts["completed_candidates"]
        or ledger_payload.get("failed_count") != counts["failed_candidates"]
        or ledger_payload.get("not_run_count") != counts["not_run_candidates"]
        or ledger_payload.get("candidate_count") != counts["required_candidates"]
        or ledger_payload.get("attempted_count")
        != counts["completed_candidates"] + counts["failed_candidates"]
    ):
        raise prep.PreparationError(
            code, "failure_ledger.json counts do not match manifest"
        )

    ledger_failures_by_id: dict[str, dict[str, Any]] = {}
    ledger_failures = ledger_payload.get("failures")
    if not isinstance(ledger_failures, list):
        raise prep.PreparationError(code, "failure_ledger.json failures invalid")
    for item in ledger_failures:
        failure = _normalize_failure(item, "failure_ledger failures entry", code=code)
        candidate_id = failure["candidate_id"]
        if candidate_id in ledger_failures_by_id:
            raise prep.PreparationError(
                code, "failure_ledger.json duplicate failure entry"
            )
        ledger_failures_by_id[candidate_id] = failure
    for candidate_id in required_ids:
        entry = manifest["candidates"][candidate_id]
        if entry["status"] == "FAILED":
            if ledger_failures_by_id.get(candidate_id) != entry["failure"]:
                raise prep.PreparationError(
                    code,
                    f"failure_ledger.json lacks failed candidate record: {candidate_id}",
                )
        elif candidate_id in ledger_failures_by_id:
            raise prep.PreparationError(
                code,
                f"failure_ledger.json contains non-failed candidate: {candidate_id}",
            )
    if set(ledger_failures_by_id) != {
        candidate_id
        for candidate_id in required_ids
        if manifest["candidates"][candidate_id]["status"] == "FAILED"
    }:
        raise prep.PreparationError(
            code, "failure_ledger.json failures do not match failed candidates"
        )

    result_payload = _loads_strict_json(
        _read_file_bytes(root / RESULT_FILENAME, "result.json", code=code),
        "result.json",
    )
    if not isinstance(result_payload, dict):
        raise prep.PreparationError(code, "result.json must be an object")
    if result_payload.get("kind") != "preparation-run-result":
        raise prep.PreparationError(code, "result.json kind mismatch")
    result_body = result_payload.get("result")
    if not isinstance(result_body, dict):
        raise prep.PreparationError(code, "result.json result body missing")
    if result_payload.get("result_sha256") != _canonical_sha256(result_body):
        raise prep.PreparationError(code, "result.json result_sha256 mismatch")
    if result_payload.get("result_sha256") != manifest["result_sha256"]:
        raise prep.PreparationError(code, "manifest result_sha256 mismatch")
    if (
        result_body.get("contract") != SF1A_RUNNER_CONTRACT
        or result_body.get("approval_id") != run_identity["approval_id"]
        or result_body.get("status") != manifest["status"]
        or result_body.get("preparation_policy") != run_identity["preparation_policy"]
    ):
        raise prep.PreparationError(code, "result.json metadata mismatch")
    result_rows = result_body.get("candidates")
    if not isinstance(result_rows, list):
        raise prep.PreparationError(code, "result.json candidates missing")
    result_status_by_id: dict[str, object] = {}
    for row in result_rows:
        if not isinstance(row, Mapping):
            raise prep.PreparationError(code, "result.json candidate row invalid")
        candidate_id = row.get("candidate_id")
        if not isinstance(candidate_id, str) or candidate_id in result_status_by_id:
            raise prep.PreparationError(code, "result.json candidate row id invalid")
        result_status_by_id[candidate_id] = row.get("status")
    if set(result_status_by_id) != set(required_ids):
        raise prep.PreparationError(
            code, "result.json candidate rows do not cover required candidates"
        )
    for candidate_id in required_ids:
        if (
            result_status_by_id[candidate_id]
            != manifest["candidate_statuses"][candidate_id]
        ):
            raise prep.PreparationError(
                code, f"result.json candidate status mismatch: {candidate_id}"
            )
    if (
        result_body.get("candidate_count") != counts["required_candidates"]
        or result_body.get("completed_count") != counts["completed_candidates"]
        or result_body.get("failed_count") != counts["failed_candidates"]
        or result_body.get("not_run_count") != counts["not_run_candidates"]
    ):
        raise prep.PreparationError(code, "result.json counts mismatch")
    if result_body.get("failures") != ledger_payload.get("failures"):
        raise prep.PreparationError(
            code, "result.json failures do not match failure_ledger.json"
        )
    if result_body.get("claim_receipt") != claim_checked:
        raise prep.PreparationError(
            code, "result.json claim_receipt does not match claim_receipt.json"
        )
    if result_payload.get("preparation_binding_sha256") != result_body.get(
        "preparation_binding_sha256"
    ):
        raise prep.PreparationError(
            code, "result.json preparation_binding_sha256 mismatch"
        )
    expected_artifacts = {
        "store_contract": SF1A_ARTIFACT_STORE_CONTRACT,
        "artifact_manifest": MANIFEST_FILENAME,
        "artifact_manifest_contract": SF1A_ARTIFACT_MANIFEST_CONTRACT,
        "complete": manifest["complete"],
        "status": manifest["status"],
        "candidate_statuses": dict(manifest["candidate_statuses"]),
        "counts": {
            key: counts[key]
            for key in (
                "required_candidates",
                "completed_candidates",
                "failed_candidates",
                "not_run_candidates",
            )
        },
        "molecule_digests": manifest["molecule_digests"],
        "receptor_target_id": (
            manifest["receptor"]["target_id"]
            if manifest["receptor"] is not None
            else None
        ),
        "reference_ligand_key": (
            manifest["reference"]["ligand_key"]
            if manifest["reference"] is not None
            else None
        ),
    }
    if result_payload.get("artifacts") != expected_artifacts:
        raise prep.PreparationError(
            code, "result.json artifacts reference does not match manifest"
        )


def _verify_molecule_artifacts(root: Path, manifest: dict[str, Any]) -> None:
    receptor_payload = manifest["receptor"]
    if receptor_payload is not None:
        mapping = receptor_payload["artifact"]
        try:
            actual = molecule_artifact.verify_receptor_artifact(
                root / "receptor",
                target_id=receptor_payload["target_id"],
                expected_topology_sha256=mapping["topology_sha256"],
                expected_coordinates_sha256=mapping["coordinates_sha256"],
                expected_charge_sha256=mapping["charge_sha256"],
            )
        except BaseException as exc:
            raise prep.PreparationError(
                ARTIFACT_VERIFY_FAILED,
                f"receptor artifact verification failed: {exc}",
            ) from exc
        if actual != mapping:
            raise prep.PreparationError(
                ARTIFACT_VERIFY_FAILED,
                "receptor artifact mapping does not match manifest",
            )
    reference_payload = manifest["reference"]
    if reference_payload is not None:
        mapping = reference_payload["artifact"]
        try:
            actual = molecule_artifact.verify_ligand_artifact(
                root / "reference",
                candidate_id=reference_payload["ligand_key"],
                expected_topology_sha256=mapping["topology_sha256"],
                expected_coordinates_sha256=mapping["coordinates_sha256"],
                expected_charge_sha256=mapping["charge_sha256"],
            )
        except BaseException as exc:
            raise prep.PreparationError(
                ARTIFACT_VERIFY_FAILED,
                f"reference artifact verification failed: {exc}",
            ) from exc
        if actual != mapping:
            raise prep.PreparationError(
                ARTIFACT_VERIFY_FAILED,
                "reference artifact mapping does not match manifest",
            )
    for candidate_id, entry in manifest["candidates"].items():
        if entry["artifact"] is None:
            continue
        mapping = entry["artifact"]
        try:
            actual = molecule_artifact.verify_ligand_artifact(
                root / "ligands" / candidate_id,
                candidate_id=candidate_id,
                expected_topology_sha256=mapping["topology_sha256"],
                expected_coordinates_sha256=mapping["coordinates_sha256"],
                expected_charge_sha256=mapping["charge_sha256"],
            )
        except BaseException as exc:
            raise prep.PreparationError(
                ARTIFACT_VERIFY_FAILED,
                f"ligand artifact verification failed for {candidate_id}: {exc}",
                candidate_id=candidate_id,
            ) from exc
        if actual != mapping:
            raise prep.PreparationError(
                ARTIFACT_VERIFY_FAILED,
                f"ligand artifact mapping does not match manifest: {candidate_id}",
                candidate_id=candidate_id,
            )


def verify_artifact_manifest(run_dir: str | Path) -> dict[str, Any]:
    """Verify every file, digest, ledger entry and molecule artifact."""

    root = _run_root(run_dir)
    manifest_path = root / MANIFEST_FILENAME
    if manifest_path.is_symlink():
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "artifact_manifest.json must not be a symlink"
        )
    if not manifest_path.is_file():
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_MISSING, "artifact_manifest.json is missing"
        )
    raw = _read_file_bytes(
        manifest_path, "artifact_manifest.json", code=ARTIFACT_MANIFEST_INVALID
    )
    manifest_payload = _loads_strict_json(raw, "artifact_manifest.json")
    if not isinstance(manifest_payload, dict):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "artifact_manifest.json must be an object"
        )
    manifest = manifest_payload
    _validate_manifest_shape(manifest)
    _verify_manifest_contents(root, manifest)
    _verify_molecule_artifacts(root, manifest)
    failures = [
        entry["failure"]
        for entry in manifest["candidates"].values()
        if entry["status"] == "FAILED"
    ]
    return {
        "valid": True,
        "contract": manifest["contract"],
        "store_contract": manifest["store_contract"],
        "complete": manifest["complete"],
        "status": manifest["status"],
        "artifact_manifest_file": MANIFEST_FILENAME,
        "artifact_manifest_sha256": _sha256_bytes(raw),
        "artifact_manifest_size": len(raw),
        "artifact_file_count": len(manifest["artifact_files"]),
        "candidate_statuses": dict(manifest["candidate_statuses"]),
        "failure_count": len(failures),
        "failures": failures,
        "required_candidate_ids": list(manifest["required_candidate_ids"]),
        "run_identity": dict(manifest["run_identity"]),
        "molecule_digests": manifest["molecule_digests"],
        "counts": dict(manifest["counts"]),
    }


# ---------------------------------------------------------------------------
# Full reconstruction loader
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LoadedSF1ARun:
    """Fully reconstructed SF-1A run; consumes the manifest, never CASF."""

    run_dir: str
    manifest: dict[str, Any]
    manifest_sha256: str
    verification: dict[str, Any]
    approval: Any
    claim_receipt: Any
    result: Any
    result_payload: dict[str, Any]
    failure_ledger: dict[str, Any]
    receptor_record: prep.ReceptorRecord
    reference_record: prep.ReferenceLigandRecord
    reference_molecule: Any
    reference_coordinate_sha256: str
    ligand_records: dict[str, prep.PreparedLigandRecord]
    ligand_molecules: dict[str, Any]
    candidate_set: Any
    common_target: prep.CommonTargetRecord
    bound: prep.BoundPreparationSet
    complete: bool
    status: str
    synthetic_qa: bool
    artifacts: dict[str, Any]


def _reconstruct_claim_receipt(claim_payload: Mapping[str, Any]) -> Any:
    try:
        from . import r7_1gpk_preparation_runner as runner
    except Exception as exc:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            f"runner could not be imported for claim reconstruction: {exc}",
        ) from exc
    checked = _exact_keys(
        claim_payload,
        _CLAIM_RECEIPT_KEYS,
        "claim receipt",
        code=ARTIFACT_MANIFEST_INVALID,
    )
    try:
        return runner.SingleUseClaimReceipt(**checked)
    except Exception as exc:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"claim receipt could not be reconstructed: {exc}",
        ) from exc


def _reconstruct_result(
    result_payload: Mapping[str, Any],
) -> tuple[Any, dict[str, Any]]:
    try:
        from . import r7_1gpk_preparation_runner as runner
    except Exception as exc:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            f"runner could not be imported for result reconstruction: {exc}",
        ) from exc
    result_body = result_payload.get("result")
    if not isinstance(result_body, dict):
        raise prep.PreparationError(ARTIFACT_MANIFEST_INVALID, "result body is invalid")
    result_body = dict(result_body)
    failure_payloads = result_body.get("failures")
    if not isinstance(failure_payloads, list):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result failures are invalid"
        )
    failures: list[Any] = []
    for payload in failure_payloads:
        checked = _normalize_failure(payload, "result failure")
        failures.append(
            runner.CandidateFailure(
                candidate_id=checked["candidate_id"],
                error_code=checked["error_code"],
                message=checked["message"],
                stage=checked["stage"],
            )
        )
    candidate_payloads = result_body.get("candidates")
    if not isinstance(candidate_payloads, list):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result candidates are invalid"
        )
    candidate_rows: list[Any] = []
    for payload in candidate_payloads:
        if not isinstance(payload, Mapping):
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID, "result candidate row is invalid"
            )
        row = dict(payload)
        row.pop("contract", None)
        failure = row.get("failure")
        if failure is not None:
            checked_failure = _normalize_failure(failure, "result candidate failure")
            row["failure"] = runner.CandidateFailure(
                candidate_id=checked_failure["candidate_id"],
                error_code=checked_failure["error_code"],
                message=checked_failure["message"],
                stage=checked_failure["stage"],
            )
        # JSON serializes coordinate tuples as lists; CandidateExecutionRecord
        # accepts the list forms directly in its frozen dataclass fields.
        try:
            candidate_rows.append(runner.CandidateExecutionRecord(**row))
        except Exception as exc:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INVALID,
                f"result candidate row could not be reconstructed: {exc}",
            ) from exc
    result_body["failures"] = tuple(failures)
    result_body["candidates"] = tuple(candidate_rows)
    claim_payload = result_body.get("claim_receipt")
    if isinstance(claim_payload, Mapping):
        result_body["claim_receipt"] = _reconstruct_claim_receipt(claim_payload)
    # Ignore extra non-dataclass keys (for example resource_metrics) so the
    # reconstructed result keeps the exact declared schema.
    declared = fields(runner.PreparationRunResult)
    allowed = {field.name for field in declared}
    required = {
        field.name
        for field in declared
        if field.default is MISSING and field.default_factory is MISSING
    }
    filtered = {key: value for key, value in result_body.items() if key in allowed}
    missing = sorted(required - set(filtered))
    if missing:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"result body is missing fields: {missing}",
        )
    try:
        result = runner.PreparationRunResult(**filtered)
    except Exception as exc:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"result could not be reconstructed: {exc}",
        ) from exc
    return result, dict(result_payload)


def load_sf1a_run(run_dir: str | Path) -> LoadedSF1ARun:
    """Load and reconstruct an SF-1A run; rejects incomplete manifests."""

    root = _run_root(run_dir)
    verification = verify_artifact_manifest(root)
    manifest_path = root / MANIFEST_FILENAME
    raw = _read_file_bytes(
        manifest_path, "artifact_manifest.json", code=ARTIFACT_MANIFEST_INVALID
    )
    manifest = _loads_strict_json(raw, "artifact_manifest.json")
    if not isinstance(manifest, dict):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "artifact_manifest.json must be an object"
        )
    if not verification["complete"]:
        failures = list(verification["failures"])
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INCOMPLETE,
            "SF-1A run manifest is incomplete "
            f"(status={verification['status']}, "
            f"candidate_statuses={verification['candidate_statuses']}, "
            f"failures={[item.get('error_code') for item in failures]})",
        )

    try:
        from . import r7_1gpk_preparation_runner as runner
    except Exception as exc:
        raise prep.PreparationError(
            ARTIFACT_STORE_FAILED,
            f"runner could not be imported for SF-1B reconstruction: {exc}",
        ) from exc

    approval_payload = _loads_strict_json(
        _read_file_bytes(
            root / APPROVAL_FILENAME, "approval.json", code=ARTIFACT_MANIFEST_INVALID
        ),
        "approval.json",
    )
    try:
        approval = runner.SF1AApprovalArtifact.from_dict(approval_payload)
    except Exception as exc:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID,
            f"approval.json could not be reconstructed: {exc}",
        ) from exc
    claim_payload = _loads_strict_json(
        _read_file_bytes(
            root / CLAIM_RECEIPT_FILENAME,
            "claim_receipt.json",
            code=ARTIFACT_MANIFEST_INVALID,
        ),
        "claim_receipt.json",
    )
    claim_receipt = _reconstruct_claim_receipt(claim_payload)
    result_wrapper = _loads_strict_json(
        _read_file_bytes(
            root / RESULT_FILENAME, "result.json", code=ARTIFACT_MANIFEST_INVALID
        ),
        "result.json",
    )
    if not isinstance(result_wrapper, dict):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "result.json must be an object"
        )
    result, result_payload = _reconstruct_result(result_wrapper)
    ledger_payload = _loads_strict_json(
        _read_file_bytes(
            root / FAILURE_LEDGER_FILENAME,
            "failure_ledger.json",
            code=ARTIFACT_MANIFEST_INVALID,
        ),
        "failure_ledger.json",
    )
    if not isinstance(ledger_payload, dict):
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INVALID, "failure_ledger.json must be an object"
        )

    receptor_payload = manifest["receptor"]
    if receptor_payload is None or manifest["reference"] is None:
        raise prep.PreparationError(
            ARTIFACT_MANIFEST_INCOMPLETE,
            "SF-1A manifest lacks receptor or reference artifact",
        )
    receptor_record, _ = read_receptor_record(
        root / receptor_payload["artifact_directory"],
        target_id=receptor_payload["target_id"],
    )
    reference_record, reference_molecule, _ = read_reference_record(
        root / manifest["reference"]["artifact_directory"]
    )
    reference_coordinate_sha256 = prep._coordinates_digest(
        prep._positions(reference_molecule)
    )
    ligand_records: dict[str, prep.PreparedLigandRecord] = {}
    ligand_molecules: dict[str, Any] = {}
    for candidate_id in manifest["required_candidate_ids"]:
        entry = manifest["candidates"][candidate_id]
        if entry["status"] != "COMPLETED" or entry["artifact"] is None:
            raise prep.PreparationError(
                ARTIFACT_MANIFEST_INCOMPLETE,
                f"candidate is not reconstructable: {candidate_id}",
                candidate_id=candidate_id,
            )
        record, _ = read_prepared_ligand_record(
            root / entry["artifact_directory"], candidate_id=candidate_id
        )
        ligand_records[candidate_id] = record
        ligand_molecules[candidate_id] = record.molecule

    if (
        receptor_record.receptor_system_sha256 != result.receptor_system_sha256
        or receptor_record.receptor_coordinates_sha256
        != result.receptor_coordinates_sha256
        or reference_coordinate_sha256 != result.reference_coordinates_sha256
        or reference_record.mapping_sha256 != result.reference_mapping_sha256
    ):
        raise prep.PreparationError(
            ARTIFACT_VERIFY_FAILED,
            "reconstructed receptor/reference digests do not match result.json",
        )

    synthetic_needed = any(
        approval.casf_file_sha256_by_candidate.get(candidate_id)
        != prep.FROZEN_CASF_FILE_SHA256.get(candidate_id)
        or approval.rev7_mapping_sha256_by_candidate.get(candidate_id)
        != prep.APPROVED_REV7_MAPPING_SHAS.get(candidate_id)
        for candidate_id in prep.APPROVED_CANDIDATE_IDS
    )
    with runner._synthetic_anchor_scope(approval, enabled=synthetic_needed):
        candidate_set = runner.build_candidate_set_for_approval(
            approval, synthetic_qa=synthetic_needed
        )
        common_target = prep.build_common_target(receptor_record, reference_record)
        ordered_records = tuple(
            ligand_records[candidate_id] for candidate_id in approval.candidate_ids
        )
        bound = prep.bind_candidates(
            ordered_records,
            common_target=common_target,
            candidate_set=candidate_set,
        )

    return LoadedSF1ARun(
        run_dir=str(root),
        manifest=manifest,
        manifest_sha256=_sha256_bytes(raw),
        verification=verification,
        approval=approval,
        claim_receipt=claim_receipt,
        result=result,
        result_payload=result_payload,
        failure_ledger=ledger_payload,
        receptor_record=receptor_record,
        reference_record=reference_record,
        reference_molecule=reference_molecule,
        reference_coordinate_sha256=reference_coordinate_sha256,
        ligand_records=ligand_records,
        ligand_molecules=ligand_molecules,
        candidate_set=candidate_set,
        common_target=common_target,
        bound=bound,
        complete=True,
        status=manifest["status"],
        synthetic_qa=synthetic_needed,
        artifacts=result_wrapper.get("artifacts", {}),
    )


__all__ = [
    "SF1A_ARTIFACT_STORE_CONTRACT",
    "SF1A_ARTIFACT_MANIFEST_CONTRACT",
    "SF1A_REFERENCE_RECORD_CONTRACT",
    "SF1A_RUNNER_CONTRACT",
    "MANIFEST_FILENAME",
    "ARTIFACT_MANIFEST_MISSING",
    "ARTIFACT_MANIFEST_INVALID",
    "ARTIFACT_MANIFEST_INCOMPLETE",
    "ARTIFACT_VERIFY_FAILED",
    "ARTIFACT_STORE_FAILED",
    "CANDIDATE_ARTIFACT_PERSISTENCE_FAILED",
    "LoadedSF1ARun",
    "write_ligand_artifact_with_record",
    "write_receptor_artifact_with_record",
    "write_reference_artifact",
    "read_prepared_ligand_record",
    "read_requested_ligand_record",
    "read_receptor_record",
    "read_reference_record",
    "assess_run_completeness",
    "build_result_artifact_reference",
    "write_artifact_manifest",
    "verify_artifact_manifest",
    "load_sf1a_run",
]
